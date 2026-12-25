"""ページの画像書き出し（連番PNG/JPEG）。

GUI 非依存。PySide6 を import しないこと。

資料貼り付け用途。既定 200dpi / PNG。
出力先は元PDFと同じ場所に作った専用サブフォルダ（`yy-mm-dd_元名_png/` など）。
ファイル名は `元名_p001.png` のゼロ埋め連番。

CLI:
    python -m pdftool.core.export 入力.pdf
    python -m pdftool.core.export 入力.pdf --pages 1-5,8 --dpi 200 --fmt jpg
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from PIL import Image

from pdftool.core.document import PdfDocument, PdfError
from pdftool.core.pageops import PageRef, WriteCancelled, parse_page_spec, write_pages
from pdftool.core.redact import Rect
from pdftool.core.shapes import Mark
from pdftool.core.stamp import TextStamp
from pdftool.utils import naming, tempfiles

_EXT_BY_FMT = {"png": ".png", "jpg": ".jpg", "jpeg": ".jpg"}
_PIL_FORMAT = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG"}


class ExportCancelled(Exception):
    """cancel コールバックにより中断された。それまでに書いたファイルは残る。"""


@dataclass(frozen=True)
class ExportOptions:
    dpi: int = 200
    fmt: str = "png"        # 'png' | 'jpg'
    jpeg_quality: int = 90  # jpg のときのみ使う

    def __post_init__(self):
        fmt = self.fmt.lower()
        if fmt not in _EXT_BY_FMT:
            raise ValueError(f"不明な画像形式です: {self.fmt}（png / jpg）")
        object.__setattr__(self, "fmt", fmt)
        if self.dpi <= 0:
            raise ValueError("dpi は正の値を指定してください")
        if not 1 <= self.jpeg_quality <= 100:
            raise ValueError("jpeg_quality は 1..100 で指定してください")

    @property
    def ext(self) -> str:
        return _EXT_BY_FMT[self.fmt]

    @property
    def pil_format(self) -> str:
        return _PIL_FORMAT[self.fmt]


@dataclass(frozen=True)
class ExportProgress:
    current: int    # 1 始まり
    total: int
    path: Path      # 今書いたファイル
    message: str


@dataclass
class ExportResult:
    output_dir: Path
    files: list[Path] = field(default_factory=list)


ProgressCallback = Callable[[ExportProgress], None]
CancelCheck = Callable[[], bool]


PNG_COMPRESS_LEVEL = 3             # 既定の 6 は保存が遅い（スキャンしたページで 2 倍以上）。大きさの差は数 % 程度
_MAX_PENDING_PIXELS = 60_000_000   # 保存待ちの画像の合計画素数の上限（メモリの使いすぎを防ぐ）


def _save_image(img: Image.Image, dest: Path, options: ExportOptions) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if options.fmt in ("jpg", "jpeg"):
        img.convert("RGB").save(dest, options.pil_format, quality=options.jpeg_quality)
    else:
        img.save(dest, options.pil_format, compress_level=PNG_COMPRESS_LEVEL)


class _ImageSaver:
    """画像の保存を別スレッドで並行して行う（時間の大半は圧縮）。描画は呼び出し側で 1 枚ずつ行う。

    完了の通知（progress）と files への追加は、頼んだ順に呼び出し側のスレッドで行う。
    with を抜けるときは、例外（中断を含む）でも保存中のファイルを書き終える。
    """

    def __init__(self, options: ExportOptions, total: int, files: list[Path], progress: ProgressCallback | None):
        self.options, self.total, self.files, self.progress = options, total, files, progress
        self.workers = min(4, os.cpu_count() or 1)
        self.pool = ThreadPoolExecutor(max_workers=self.workers)
        self.pending: deque = deque()          # (保存先, Future, 画素数)

    def __enter__(self) -> "_ImageSaver":
        return self

    def __exit__(self, exc_type, *_) -> None:
        try:
            if exc_type is None:
                while self.pending:
                    self._finish_oldest()
        finally:
            self.pool.shutdown(wait=True)

    def wait_for(self, dest: Path) -> None:
        """dest と同じ名前が保存待ちなら書き終える（unique_path が気づけるように）。"""
        while any(d == dest for d, _f, _n in self.pending):
            self._finish_oldest()

    def submit(self, img: Image.Image, dest: Path) -> None:
        pixels = img.width * img.height
        while self.pending and (len(self.pending) >= self.workers
                                or sum(n for _d, _f, n in self.pending) + pixels > _MAX_PENDING_PIXELS):
            self._finish_oldest()
        self.pending.append((dest, self.pool.submit(_save_image, img, dest, self.options), pixels))

    def _finish_oldest(self) -> None:
        dest, future, _pixels = self.pending.popleft()
        future.result()
        self.files.append(dest)
        if self.progress:
            i = len(self.files)
            self.progress(ExportProgress(i, self.total, dest, f"{i}/{self.total} ページ目を書き出しました: {dest.name}"))


def export_pages(
    src: Path | str,
    indices: Sequence[int] | None = None,
    *,
    options: ExportOptions = ExportOptions(),
    out_dir: Path | None = None,
    password: str | None = None,
    progress: ProgressCallback | None = None,
    cancel: CancelCheck | None = None,
) -> ExportResult:
    """ページを画像として書き出す。

    indices は 0 始まり。None なら全ページ。選択ページを書き出す場合でも
    ファイル名は「元のページ番号」を使う（例: 3, 7 ページを選ぶと _p003, _p007）。
    """
    src = Path(src)
    folder = naming.output_dir(src, options.fmt, out_dir, reuse_existing=True)
    files: list[Path] = []
    with PdfDocument(src, password=password) as doc:
        idx = list(indices) if indices is not None else list(range(doc.page_count))
        if not idx:
            raise ValueError("書き出すページがありません")
        with _ImageSaver(options, len(idx), files, progress) as saver:
            for page_index in idx:
                if cancel is not None and cancel():
                    raise ExportCancelled()
                if not 0 <= page_index < doc.page_count:
                    raise IndexError(f"ページ番号が範囲外です: {page_index}")
                img = doc.render_page(page_index, dpi=options.dpi)
                target = folder / naming.numbered_name(src, page_index + 1, options.ext)
                saver.wait_for(target)
                saver.submit(img, naming.unique_path(target))   # 同じフォルダに既にあれば _2…
    return ExportResult(output_dir=folder, files=files)


def export_refs(
    refs: Sequence[PageRef],
    base: Path | str,
    *,
    options: ExportOptions = ExportOptions(),
    out_dir: Path | None = None,
    passwords: dict[Path, str] | None = None,
    page_numbers: Sequence[int] | None = None,
    stamps: Sequence[TextStamp] | None = None,
    redactions: dict[int, Sequence[Rect]] | None = None,
    inks: dict[int, Sequence[Mark]] | None = None,
    progress: ProgressCallback | None = None,
    cancel: CancelCheck | None = None,
) -> ExportResult:
    """編集中の PageList（PageRef の列）から画像を書き出す。

    回転(ref.rotation)を反映して描画する。複数の元 PDF が混在していても良い（結合後の書き出しに対応）。
    ファイル名の番号は page_numbers（1 始まり。画面上の何ページ目か）を使う。
    例: 5, 8 ページ目だけ書き出すと _p005, _p008。省略時は refs の並び順で 1..n。

    stamps / redactions / inks は write_pages と同じ指定（redactions・inks のキーは refs の何番目か）。
    どれかがあれば、反映した一時 PDF を作ってから画像にし、一時 PDF は消す（利用者のフォルダに PDF は残らない）。
    """
    if not refs:
        raise ValueError("書き出すページがありません")
    numbers = list(page_numbers) if page_numbers is not None else list(range(1, len(refs) + 1))
    if len(numbers) != len(refs):
        raise ValueError("page_numbers の数がページ数と合いません")
    base = Path(base)
    passwords = passwords or {}
    temp_dir: Path | None = None
    files: list[Path] = []
    docs: dict[Path, PdfDocument] = {}
    try:
        if stamps or redactions or inks:
            temp_dir = tempfiles.new_subdir()
            try:
                edited = write_pages(refs, temp_dir / "edited.pdf", passwords, stamps=stamps,
                                     redactions=redactions, inks=inks, cancel=cancel,
                                     redact_dpi=options.dpi)   # 墨消しページも指定の解像度で作る
            except WriteCancelled as e:
                raise ExportCancelled() from e
            # 以降は一時 PDF の i ページ目を描く（回転・トリミングは反映済み。暗号化もされていない）
            refs = [PageRef(edited, i) for i in range(len(refs))]
            passwords = {}
        folder = naming.output_dir(base, options.fmt, out_dir, reuse_existing=True)
        with _ImageSaver(options, len(refs), files, progress) as saver:
            for ref, number in zip(refs, numbers):
                if cancel is not None and cancel():
                    raise ExportCancelled()
                doc = docs.get(ref.source_path)
                if doc is None:
                    doc = PdfDocument(ref.source_path, password=passwords.get(ref.source_path))
                    docs[ref.source_path] = doc
                img = doc.render_page(ref.source_index, dpi=options.dpi, rotation=ref.rotation, crop=ref.crop)
                target = folder / naming.numbered_name(base, number, options.ext)
                saver.wait_for(target)
                saver.submit(img, naming.unique_path(target))   # 同じフォルダに既にあれば _2…
    finally:
        for d in docs.values():
            d.close()
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return ExportResult(output_dir=folder, files=files)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PDF のページを画像として書き出す")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--pages", type=str, default=None, help="1-5,8,10-12 形式。省略で全ページ")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--fmt", choices=["png", "jpg"], default="png")
    ap.add_argument("--quality", type=int, default=90, help="jpg のときの品質 (1-100)")
    ap.add_argument("--out", type=Path, default=None, help="出力先フォルダ（既定: 元と同じ場所）")
    args = ap.parse_args(argv)

    def show(p: ExportProgress) -> None:
        print(p.message, flush=True)

    try:
        indices = None
        if args.pages:
            with PdfDocument(args.pdf) as doc:
                page_count = doc.page_count
            indices = parse_page_spec(args.pages, page_count)
        options = ExportOptions(dpi=args.dpi, fmt=args.fmt, jpeg_quality=args.quality)
        r = export_pages(args.pdf, indices, options=options, out_dir=args.out, progress=show)
    except (PdfError, ValueError) as e:
        msg = e.message if isinstance(e, PdfError) else str(e)
        print(f"エラー: {msg}", file=sys.stderr)
        return 1
    print(f"出力先: {r.output_dir}")
    print(f"{len(r.files)} 件書き出しました")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
