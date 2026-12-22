"""PDF の読み込み・ページ情報・レンダリング（pypdfium2）。

GUI 非依存。PySide6 を import しないこと。

スレッドに関する注意:
    pdfium はスレッドセーフではない。本モジュールは全 pdfium 呼び出しを
    モジュール共通の RLock で直列化するので、複数スレッドから同時に呼んでも
    壊れないが、並列には走らない。サムネイル生成はワーカー1本で回すこと。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

MAX_RENDER_PIXELS = 200_000_000     # これを超える大きさの画像は作れない（メモリ不足・描画の失敗になる）

# pdfium 呼び出しを直列化するロック（プロセス内で共通）
_PDFIUM_LOCK = threading.RLock()

# pdfium のエラーコード（pypdfium2.raw.FPDF_ERR_*）
_ERR_SUCCESS = 0
_ERR_FILE = 2
_ERR_FORMAT = 3
_ERR_PASSWORD = 4
_ERR_SECURITY = 5


# ---------------------------------------------------------------------------
# 例外
# ---------------------------------------------------------------------------
class PdfError(Exception):
    """PDF 処理の基底例外。message は日本語でユーザーに見せられる文。"""

    def __init__(self, message: str, path: Path | None = None):
        super().__init__(message)
        self.message = message
        self.path = path


class PdfNotFoundError(PdfError):
    """ファイルが存在しない。"""


class PdfEncryptedError(PdfError):
    """パスワード付き PDF（未指定または誤り）。"""


class PdfBrokenError(PdfError):
    """PDF として読み取れない（破損・非PDF）。"""


class PdfEmptyError(PdfError):
    """ページが 0 枚。"""


# ---------------------------------------------------------------------------
# トリミング（ページ余白）
# ---------------------------------------------------------------------------
# (左, 上, 右, 下) の余白。ページの幅/高さに対する割合 0..1。
# 「PDF 内の /Rotate を適用した、ユーザー回転(ref.rotation)前の見た目」を基準にする。
Crop = tuple[float, float, float, float]


def validate_crop(crop: Crop | None) -> Crop | None:
    """正規化して返す。余白が全部 0 なら None。不正値は ValueError。"""
    if crop is None:
        return None
    l, t, r, b = (float(x) for x in crop)
    if min(l, t, r, b) < 0:
        raise ValueError("トリミングの余白は 0 以上で指定してください")
    if l + r >= 0.98 or t + b >= 0.98:
        raise ValueError("トリミングしすぎです（ページがほとんど残りません）")
    if max(l, t, r, b) < 1e-6:
        return None
    return (l, t, r, b)


def compose_crop(outer: Crop | None, inner: Crop | None) -> Crop | None:
    """outer で切り取った範囲の中を、さらに inner（outer の範囲に対する割合）で切ったときの、ページ全体基準の余白。"""
    if outer is None:
        return validate_crop(inner)
    if inner is None:
        return validate_crop(outer)
    L, T, R, B = outer
    l, t, r, b = inner
    w, h = 1.0 - L - R, 1.0 - T - B
    return validate_crop((L + l * w, T + t * h, R + r * w, B + b * h))


def relative_crop(outer: Crop | None, crop: Crop | None) -> Crop | None:
    """compose_crop の逆。ページ全体基準の crop を、outer の範囲に対する割合に直す（はみ出しは 0 にする）。"""
    if outer is None:
        return validate_crop(crop)
    L, T, R, B = outer
    l, t, r, b = crop or (0.0, 0.0, 0.0, 0.0)
    w, h = 1.0 - L - R, 1.0 - T - B
    return validate_crop((max(0.0, (l - L) / w), max(0.0, (t - T) / h), max(0.0, (r - R) / w), max(0.0, (b - B) / h)))


def rotate_crop(crop: Crop, rotation: int) -> Crop:
    """crop を、時計回りに rotation 度(0/90/180/270)回したページ上の余白に直す。"""
    l, t, r, b = crop
    rot = rotation % 360
    if rot == 0:
        return crop
    if rot == 90:      # 上辺→右、左辺→上、下辺→左、右辺→下
        return (b, l, t, r)
    if rot == 180:
        return (r, b, l, t)
    if rot == 270:
        return (t, r, b, l)
    raise ValueError("rotation は 90 度単位で指定してください")


# ---------------------------------------------------------------------------
# データ型
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PageInfo:
    index: int          # 0 始まり
    width_pt: float     # ポイント（1/72 インチ）。/Rotate 適用後の見た目の幅
    height_pt: float
    rotation: int       # PDF 内に保存されている /Rotate（0/90/180/270）


@dataclass(frozen=True)
class PdfInfo:
    path: Path
    page_count: int
    file_size: int      # バイト
    encrypted: bool     # パスワードが必要か（probe 時点で開けなかった）


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------
def _translate_error(err: pdfium.PdfiumError, path: Path) -> PdfError:
    code = getattr(err, "err_code", None)
    if code in (_ERR_PASSWORD, _ERR_SECURITY):
        return PdfEncryptedError(f"パスワード付きの PDF です: {path.name}", path)
    if code == _ERR_FILE:
        return PdfBrokenError(f"ファイルを開けませんでした: {path.name}", path)
    if code == _ERR_SUCCESS:
        # pdfium はページ 0 枚の PDF を「Success」コード付きの失敗として返す
        return PdfEmptyError(f"ページが無い PDF です: {path.name}", path)
    # 新しい pdfium はページ 0 枚の PDF を「形式エラー」で返すため、pypdf で 0 ページか確かめる
    if _is_zero_page_pdf(path):
        return PdfEmptyError(f"ページが無い PDF です: {path.name}", path)
    return PdfBrokenError(f"PDF として読み取れません（破損の可能性）: {path.name}", path)


def _is_zero_page_pdf(path: Path) -> bool:
    try:
        from pypdf import PdfReader
        return len(PdfReader(str(path)).pages) == 0
    except Exception:
        return False


class PdfDocument:
    """1 つの PDF を開き、ページ情報の取得とレンダリングを行う。

    `with open_document(path) as doc:` の形で使うこと。
    """

    def __init__(self, path: Path | str, password: str | None = None):
        self.path = Path(path)
        if not self.path.is_file():
            raise PdfNotFoundError(f"ファイルが見つかりません: {self.path}", self.path)
        self.file_size = self.path.stat().st_size
        with _PDFIUM_LOCK:
            try:
                self._doc = pdfium.PdfDocument(str(self.path), password=password)
            except pdfium.PdfiumError as e:
                raise _translate_error(e, self.path) from e
            self.page_count = len(self._doc)
        if self.page_count == 0:
            self.close()
            raise PdfEmptyError(f"ページが無い PDF です: {self.path.name}", self.path)
        self._closed = False

    # -- ライフサイクル -----------------------------------------------------
    def close(self) -> None:
        if getattr(self, "_closed", True):
            return
        with _PDFIUM_LOCK:
            self._doc.close()
        self._closed = True

    def __enter__(self) -> "PdfDocument":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    # -- ページ情報 ---------------------------------------------------------
    def _check_index(self, index: int) -> None:
        if not 0 <= index < self.page_count:
            raise IndexError(f"ページ番号が範囲外です: {index} (0..{self.page_count - 1})")

    def page_info(self, index: int) -> PageInfo:
        self._check_index(index)
        with _PDFIUM_LOCK:
            page = self._doc[index]
            try:
                w, h = page.get_size()
                rot = page.get_rotation()
            finally:
                page.close()
        return PageInfo(index=index, width_pt=w, height_pt=h, rotation=rot)

    def all_page_info(self) -> list[PageInfo]:
        return [self.page_info(i) for i in range(self.page_count)]

    # -- レンダリング -------------------------------------------------------
    def _render(self, index: int, scale: float, rotation: int) -> Image.Image:
        if rotation % 90 != 0:
            raise ValueError("rotation は 90 度単位で指定してください")
        with _PDFIUM_LOCK:
            page = self._doc[index]
            try:
                w, h = page.get_size()
                if w * h * scale * scale > MAX_RENDER_PIXELS:
                    raise PdfError(
                        f"{index + 1} ページ目が大きすぎて、この解像度では画像にできません。解像度(dpi)を下げてください",
                        self.path)
                bitmap = page.render(scale=scale, rotation=rotation % 360)
                try:
                    img = bitmap.to_pil()
                finally:
                    bitmap.close()
            finally:
                page.close()
        # PIL 側で独立させる（pdfium のバッファ解放後も安全に使えるように）
        return img.copy()

    def render_page(
        self, index: int, *, dpi: float = 150.0, rotation: int = 0, crop: Crop | None = None
    ) -> Image.Image:
        """ページを指定 dpi でレンダリングする。

        rotation: 追加で回す角度（0/90/180/270）。PDF 内の /Rotate は自動適用済み。
        crop: トリミング余白（`Crop`）。回転前のページ基準で、描画後に切り取る。
        戻り値は RGB の PIL Image。
        """
        self._check_index(index)
        if dpi <= 0:
            raise ValueError("dpi は正の値を指定してください")
        img = self._render(index, scale=dpi / 72.0, rotation=rotation)
        return _apply_crop(img, crop, rotation)

    def render_thumbnail(
        self, index: int, *, width: int = 180, rotation: int = 0, crop: Crop | None = None
    ) -> Image.Image:
        """横幅 width px に収まるサムネイルをレンダリングする（縦長ページなら高さが超えることもある）。

        正確には「回転・トリミング後の横幅が width になる」スケールで描画する。
        """
        self._check_index(index)
        if width <= 0:
            raise ValueError("width は正の値を指定してください")
        info = self.page_info(index)
        base_w = info.height_pt if (rotation % 180) == 90 else info.width_pt
        kept = 1.0
        crop = validate_crop(crop)
        if crop:
            l, _t, r, _b = rotate_crop(crop, rotation)
            kept = max(0.05, 1.0 - l - r)
        scale = width / (base_w * kept) if base_w > 0 else 1.0
        img = self._render(index, scale=scale, rotation=rotation)
        return _apply_crop(img, crop, rotation)


def _apply_crop(img: Image.Image, crop: Crop | None, rotation: int) -> Image.Image:
    crop = validate_crop(crop)
    if crop is None:
        return img
    l, t, r, b = rotate_crop(crop, rotation)
    w, h = img.size
    box = (round(l * w), round(t * h), w - round(r * w), h - round(b * h))
    return img.crop(box)


def open_document(path: Path | str, password: str | None = None) -> PdfDocument:
    """PdfDocument を開く。失敗時は PdfError のサブクラスを送出する。"""
    return PdfDocument(path, password=password)


def probe(path: Path | str) -> PdfInfo:
    """開かずに軽く調べる。暗号化 PDF は encrypted=True, page_count=-1 で返す。

    存在しない・破損・0 ページは例外。
    """
    p = Path(path)
    try:
        with PdfDocument(p) as doc:
            return PdfInfo(path=p, page_count=doc.page_count, file_size=doc.file_size, encrypted=False)
    except PdfEncryptedError:
        return PdfInfo(path=p, page_count=-1, file_size=p.stat().st_size, encrypted=True)
