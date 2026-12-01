"""墨消し（黒塗り）。

GUI 非依存。PySide6 を import しないこと。

黒い四角を上に重ねるだけだと、下の文字は PDF に残っていてコピー・検索で読めてしまう。
そこで墨消しするページは、見た目どおり（回転・トリミング反映済み）に画像へレンダリングし、
黒塗りを描き込んでから、その画像 1 枚だけのページに置き換える。
元の文字・画像・注釈はそのページから完全に無くなる（代わりにそのページは文字選択・検索ができなくなる）。
墨消しの無いページは今まで通り元のまま書き出す。

ただし、残すページと墨消ししたページが素材（画像・図形・模様など）の一覧を共有していたり、
残すページのリンクが墨消し前のページを指していたりすると、中身がファイル内に残ってしまう。
そのため保存の最後に scrub() で、どのページも使っていない素材と、ページ一覧に無いページを取り除く。

範囲は「見た目のページ」に対する割合 (左, 上, 右, 下) で持つ（0〜1、左上が原点）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

from PIL import Image, ImageDraw
from pypdf import PageObject, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from pdftool.core.document import PdfDocument, PdfError

Rect = tuple[float, float, float, float]   # (左, 上, 右, 下) 見た目のページに対する割合

REDACT_DPI = 200.0
MIN_SIZE = 0.003                            # これより細い範囲は誤クリックとみなして捨てる


def normalize_rect(rect: Iterable[float]) -> Rect | None:
    """0〜1 に収め、左<右・上<下に並べ直す。小さすぎれば None。"""
    x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in rect)
    l, r = sorted((x0, x1))
    t, b = sorted((y0, y1))
    if r - l < MIN_SIZE or b - t < MIN_SIZE:
        return None
    return (l, t, r, b)


def normalize_rects(rects: Iterable[Iterable[float]]) -> tuple[Rect, ...]:
    out = []
    for r in rects:
        n = normalize_rect(r)
        if n is not None:
            out.append(n)
    return tuple(out)


def paint_redactions(img: Image.Image, rects: Sequence[Rect]) -> Image.Image:
    """img に黒塗りを描き込んで返す（img 自体を書き換える）。端の取りこぼしが無いよう外側へ丸める。"""
    d = ImageDraw.Draw(img)
    w, h = img.size
    for l, t, r, b in rects:
        d.rectangle((int(l * w), int(t * h), min(w, -int(-r * w)) - 1, min(h, -int(-b * h)) - 1), fill=(0, 0, 0))
    return img


def render_redacted(
    path: Path, index: int, rotation: int, crop, rects: Sequence[Rect],
    password: str | None = None, dpi: float = REDACT_DPI,
) -> Image.Image:
    """見た目どおりにレンダリングして黒塗りを描いた RGB 画像。"""
    with PdfDocument(path, password=password) as doc:
        img = doc.render_page(index, dpi=dpi, rotation=rotation, crop=crop)
    return paint_redactions(img.convert("RGB"), rects)


def _is_gray(img: Image.Image) -> bool:
    r, g, b = img.split()
    return r.tobytes() == g.tobytes() == b.tobytes()


def add_image_page(writer: PdfWriter, img: Image.Image, dpi: float = REDACT_DPI) -> PageObject:
    """img を 1 枚だけ貼ったページを writer に追加して返す（ページの大きさは img と dpi から決める）。"""
    w_pt, h_pt = img.width * 72.0 / dpi, img.height * 72.0 / dpi
    gray = _is_gray(img)
    data = img.convert("L").tobytes() if gray else img.tobytes()
    xobj = DecodedStreamObject()
    xobj.set_data(data)
    xobj.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(img.width),
        NameObject("/Height"): NumberObject(img.height),
        NameObject("/ColorSpace"): NameObject("/DeviceGray" if gray else "/DeviceRGB"),
        NameObject("/BitsPerComponent"): NumberObject(8),
    })
    ref = writer._add_object(xobj.flate_encode())
    page = writer.add_blank_page(width=w_pt, height=h_pt)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/PdfToolRedacted"): ref})}
    )
    cs = DecodedStreamObject()
    cs.set_data(f"q {w_pt:.3f} 0 0 {h_pt:.3f} 0 0 cm /PdfToolRedacted Do Q".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(cs)
    return page


# ---------------------------------------------------------------------------
# 後始末: 墨消し前の中身がファイル内に残らないようにする
# ---------------------------------------------------------------------------
_RESOURCE_KINDS = ("/XObject", "/Font", "/Pattern", "/ExtGState", "/Shading", "/Properties")


def _content_names(target) -> set[str]:
    """ページ／フォーム／模様の描画命令に出てくる名前（素材を名指しするもの）。"""
    import pikepdf

    found: set[str] = set()

    def walk(value) -> None:
        if isinstance(value, pikepdf.Name):
            found.add(str(value))
        elif isinstance(value, pikepdf.Array):
            for v in value:
                walk(v)
        elif isinstance(value, pikepdf.Dictionary):
            for v in value.values():
                walk(v)

    for instruction in pikepdf.parse_content_stream(target):
        for operand in getattr(instruction, "operands", ()):
            walk(operand)
    return found


def _child_streams(kind: str, entry):
    """素材が持つ描画命令（フォーム・模様・ソフトマスク・Type3 フォントの字形）。"""
    import pikepdf

    if kind == "/ExtGState":
        mask = entry.get("/SMask") if isinstance(entry, pikepdf.Dictionary) else None
        if isinstance(mask, pikepdf.Dictionary) and isinstance(mask.get("/G"), pikepdf.Stream):
            yield mask.get("/G")
    elif kind == "/Font":
        glyphs = entry.get("/CharProcs") if isinstance(entry, pikepdf.Dictionary) else None
        if glyphs is not None and "/Resources" not in entry:      # 自分の素材一覧を持たない Type3 はページの素材を使う
            for _name, glyph in glyphs.items():
                yield glyph
    elif isinstance(entry, pikepdf.Stream):
        if kind == "/Pattern" or (kind == "/XObject" and entry.get("/Subtype") == pikepdf.Name.Form):
            yield entry


def _used_resources(names: set[str], resources, done: set):
    """resources のうち names（と、素材を引き継ぐ子の描画命令）が使うものだけを持つ、新しい辞書を返す。"""
    import pikepdf

    used = set(names)
    grew = True
    while grew:                       # 自分の素材一覧を持たない子は、親の素材を使う。その名前も「使用中」
        grew = False
        for kind in ("/XObject", "/Pattern", "/ExtGState", "/Font"):
            table = resources.get(kind)
            if table is None:
                continue
            for key, entry in table.items():
                if key not in used:
                    continue
                for child in _child_streams(kind, entry):
                    if "/Resources" not in child:
                        more = _content_names(child) - used
                        if more:
                            used |= more
                            grew = True
    kept = pikepdf.Dictionary({k: v for k, v in resources.items()})
    for kind in _RESOURCE_KINDS:
        table = resources.get(kind)
        if table is None:
            continue
        kept[kind] = pikepdf.Dictionary({k: v for k, v in table.items() if k in used})
        for key, entry in kept[kind].items():
            for child in _child_streams(kind, entry):
                if "/Resources" in child and child.objgen not in done:
                    done.add(child.objgen)
                    child["/Resources"] = _used_resources(_content_names(child), child["/Resources"], done)
    return kept


def scrub(path: Path | str) -> None:
    """墨消しした PDF（path）から、使われていない素材と、ページ一覧に無いページを取り除いて書き直す。

    安全のため、途中で失敗したら例外にして、その出力は使わせない。
    """
    try:
        import pikepdf

        with pikepdf.open(path, allow_overwriting_input=True) as pdf:
            live = {page.obj.objgen for page in pdf.pages}
            nodes = []
            for obj in pdf.objects:
                if not isinstance(obj, pikepdf.Dictionary):
                    continue
                kind = obj.get("/Type")
                if kind == pikepdf.Name.Page and obj.objgen not in live:      # リンクなどに引きずられて残ったページ
                    for key in [k for k in obj.keys() if k != "/Type"]:
                        del obj[key]
                elif kind == pikepdf.Name.Pages:
                    nodes.append(obj)
            done: set = set()
            for page in pdf.pages:
                node = page.obj
                while node is not None and "/Resources" not in node:          # 親から引き継いだ素材一覧
                    node = node.get("/Parent")
                if node is None:
                    continue
                page.obj["/Resources"] = _used_resources(_content_names(page), node["/Resources"], done)
            for obj in nodes:
                if "/Resources" in obj:
                    del obj["/Resources"]
            pdf.save(path)
    except Exception as e:  # noqa: BLE001 — 中身が残るかもしれない出力は作らない
        raise PdfError(
            f"墨消しした PDF の後処理に失敗したため、保存を中止しました（{type(e).__name__}）", Path(path)
        ) from e
