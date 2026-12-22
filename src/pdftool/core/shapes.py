"""図形・文字・画像の書き込み。

GUI 非依存。PySide6 を import しないこと。

手書きの線（core/ink.py の Stroke）と同じレイヤーに置き、保存するときだけページへ重ねる。
座標は「見た目のページ」に対する割合（左上が原点）、線の太さと文字の大きさはページの幅に対する割合。
図形・線・矢印はベクターで描く。文字は Pillow で画像にして重ねる（画面と保存後で改行位置がずれないように、
どちらも render_text() の結果を使う）。
"""

from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Sequence, Union

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pypdf import PageObject, PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    EncodedStreamObject,
    NameObject,
    NumberObject,
)

from pdftool.core.ink import Point, Stroke, stroke_ops
from pdftool.core.stamp import MAX_STAMP_PIXELS, PX_PER_PT, _find_font_file, _image_xobject

RECT, ROUND, ELLIPSE, TRIANGLE, LINE, ARROW, IMAGE = (
    "rect", "round", "ellipse", "triangle", "line", "arrow", "image")
KINDS = (RECT, ROUND, ELLIPSE, TRIANGLE, LINE, ARROW, IMAGE)
LINE_KINDS = (LINE, ARROW)
TEXT_KINDS = (RECT, ROUND, ELLIPSE, TRIANGLE)     # 中に文字を書けるもの
KIND_LABELS = {RECT: "四角", ROUND: "角丸四角", ELLIPSE: "楕円", TRIANGLE: "三角", LINE: "直線", ARROW: "矢印"}
MAX_IMAGE_EDGE = 3000
TEXT_PAD = 0.3          # 枠の内側の余白（文字の大きさに対する割合）
LINE_SPACING = 1.3      # 行の高さ（文字の大きさに対する割合）
_KAPPA = 0.5522847498

Color = tuple[int, int, int]


@dataclass(frozen=True)
class ImageBlob:
    """貼り込む画像（PNG か JPEG のバイト列）。同じ内容は key が同じになり、PDF 内で 1 つを共有する。"""

    key: str
    data: bytes = field(compare=False, repr=False)
    width: int = 0
    height: int = 0
    jpeg: bool = False


@dataclass(frozen=True)
class Shape:
    kind: str
    box: tuple[float, float, float, float]     # x0, y0, x1, y1。直線・矢印は始点→終点
    line: Color | None = (0, 0, 0)
    line_width: float = 0.003
    fill: Color | None = None
    text: str = ""
    text_color: Color = (0, 0, 0)
    text_size: float = 0.024
    align: str = "center"                      # left / center / right
    valign: str = "middle"                     # top / middle
    image: ImageBlob | None = None

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"不明な図形です: {self.kind}")
        if self.line_width <= 0 or self.text_size <= 0:
            raise ValueError("線の太さと文字の大きさは正の値にしてください")
        if self.kind == IMAGE and self.image is None:
            raise ValueError("画像がありません")
        x0, y0, x1, y1 = (float(v) for v in self.box)
        if self.kind not in LINE_KINDS:        # 四角い図形は左上→右下にそろえる
            x0, x1 = sorted((x0, x1))
            y0, y1 = sorted((y0, y1))
        object.__setattr__(self, "box", (x0, y0, x1, y1))

    def moved(self, dx: float, dy: float) -> "Shape":
        x0, y0, x1, y1 = self.box
        return replace(self, box=(x0 + dx, y0 + dy, x1 + dx, y1 + dy))

    @property
    def is_textbox(self) -> bool:
        """枠線も塗りも無い四角（「文字」で置いたもの）。"""
        return self.kind == RECT and self.line is None and self.fill is None


Mark = Union[Stroke, Shape]


# ---------------------------------------------------------------------------
# 画像
# ---------------------------------------------------------------------------
def load_image_blob(source: Path | str | Image.Image) -> ImageBlob:
    """画像ファイル（か PIL の画像）を読み込む。写真の向き（EXIF）を反映し、大きすぎるものは縮小する。"""
    if isinstance(source, Image.Image):
        img, fmt = source, source.format
    else:
        with Image.open(source) as opened:
            opened.load()
            fmt = opened.format
            img = ImageOps.exif_transpose(opened)
    jpeg = fmt == "JPEG"
    if img.mode in ("P", "LA", "PA") or "transparency" in img.info:
        img = img.convert("RGBA")
    elif img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGB")
    if max(img.size) > MAX_IMAGE_EDGE:
        img = img.copy()
        img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if jpeg:
        img.convert("RGB").save(buf, "JPEG", quality=90)
    else:
        img.save(buf, "PNG")
    data = buf.getvalue()
    return ImageBlob(hashlib.sha1(data).hexdigest(), data, img.width, img.height, jpeg)


# ---------------------------------------------------------------------------
# 文字
# ---------------------------------------------------------------------------
def _wrap(text: str, font, max_w: float) -> list[str]:
    """枠の幅で折り返す。日本語は 1 文字単位、英単語はなるべく空白で折る。"""
    out: list[str] = []
    for para in text.split("\n"):
        line = ""
        for ch in para:
            if line and font.getlength(line + ch) > max_w:
                cut = line.rfind(" ")
                if ch != " " and ch.isascii() and line[-1].isascii() and cut > 0:
                    out.append(line[:cut])
                    line = line[cut + 1:] + ch
                else:
                    out.append(line)
                    line = "" if ch == " " else ch
            else:
                line += ch
        out.append(line)
    return out


def _layout(shape: Shape, box_w_px: float, size_px: int):
    font = ImageFont.truetype(str(_find_font_file()), size_px)
    pad = size_px * TEXT_PAD
    return font, pad, _wrap(shape.text, font, max(1.0, box_w_px - pad * 2))


def text_height(shape: Shape, box_w_pt: float, page_w_pt: float) -> float:
    """文字を全部入れるのに必要な枠の高さ（pt）。"""
    size_px = max(1, round(shape.text_size * page_w_pt * PX_PER_PT))
    _font, pad, lines = _layout(shape, box_w_pt * PX_PER_PT, size_px)
    return (len(lines) * size_px * LINE_SPACING + pad * 2) / PX_PER_PT


def render_text(shape: Shape, box_w_pt: float, box_h_pt: float, page_w_pt: float,
                px_per_pt: float = PX_PER_PT) -> Image.Image:
    """枠の大きさの透明な画像に、shape の文字を描く。"""
    w_pt, h_pt = max(1.0, box_w_pt), max(1.0, box_h_pt)
    scale = min(px_per_pt, math.sqrt(MAX_STAMP_PIXELS / (w_pt * h_pt)))
    w, h = max(1, round(w_pt * scale)), max(1, round(h_pt * scale))
    size_px = max(1, round(shape.text_size * page_w_pt * scale))
    font, pad, lines = _layout(shape, w, size_px)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    line_h = size_px * LINE_SPACING
    y = pad if shape.valign == "top" else (h - line_h * len(lines)) / 2
    for ln in lines:
        lw = font.getlength(ln)
        x = {"left": pad, "right": w - pad - lw}.get(shape.align, (w - lw) / 2)
        d.text((x, y + size_px * 0.1), ln, font=font, fill=tuple(shape.text_color) + (255,))
        y += line_h
    return img


# ---------------------------------------------------------------------------
# 形（画面と PDF で共通。単位は呼ぶ側の座標）
# ---------------------------------------------------------------------------
def corner_radius(w: float, h: float) -> float:
    return min(abs(w), abs(h)) * 0.18


def arrow_geometry(a: Point, b: Point, width: float, page_w: float) -> tuple[Point, list[Point]]:
    """矢印の (軸の終点, 矢じりの 3 頂点)。"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length == 0:
        return b, [b, b, b]
    ux, uy = dx / length, dy / length
    head = min(length, max(width * 4.0, page_w * 0.015))
    base = (b[0] - ux * head, b[1] - uy * head)
    half = head * 0.5
    return base, [b, (base[0] - uy * half, base[1] + ux * half), (base[0] + uy * half, base[1] - ux * half)]


def outline(shape: Shape, aspect: float) -> list[Point]:
    """当たり判定用の輪郭（x は割合、y は幅を 1 とした値）。"""
    x0, y0, x1, y1 = shape.box
    y0, y1 = y0 * aspect, y1 * aspect
    if shape.kind == ELLIPSE:
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
        return [(cx + rx * math.cos(k * math.pi / 24), cy + ry * math.sin(k * math.pi / 24)) for k in range(48)]
    if shape.kind == TRIANGLE:
        return [((x0 + x1) / 2, y0), (x1, y1), (x0, y1)]
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _segment_distance(q: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    seg = dx * dx + dy * dy
    t = 0.0 if seg == 0 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / seg))
    return math.hypot(a[0] + t * dx - q[0], a[1] + t * dy - q[1])


def _inside(q: Point, poly: Sequence[Point]) -> bool:
    hit = False
    for (x0, y0), (x1, y1) in zip(poly, list(poly[1:]) + [poly[0]]):
        if (y0 > q[1]) != (y1 > q[1]) and q[0] < x0 + (q[1] - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def hit_test(shape: Shape, x: float, y: float, aspect: float = 1.0, tol: float = 0.008) -> bool:
    """点 (x, y) が shape に当たるか。塗りも文字も無い図形は、枠線の近くだけ当たる。"""
    q = (x, y * aspect)
    reach = tol + shape.line_width / 2
    if shape.kind in LINE_KINDS:
        x0, y0, x1, y1 = shape.box
        return _segment_distance(q, (x0, y0 * aspect), (x1, y1 * aspect)) <= reach
    poly = outline(shape, aspect)
    near = any(_segment_distance(q, a, b) <= reach for a, b in zip(poly, poly[1:] + poly[:1]))
    solid = shape.kind == IMAGE or shape.fill is not None or bool(shape.text) or shape.is_textbox
    return near or (solid and _inside(q, poly))


# ---------------------------------------------------------------------------
# PDF への描画
# ---------------------------------------------------------------------------
def _path_ops(kind: str, x: float, y: float, w: float, h: float) -> list[str]:
    """(x, y) は左下。閉じた図形の経路。"""
    f = lambda *v: " ".join(f"{n:.3f}" for n in v)     # noqa: E731
    if kind == ELLIPSE:
        cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2
        kx, ky = rx * _KAPPA, ry * _KAPPA
        return [f(cx + rx, cy) + " m",
                f(cx + rx, cy + ky, cx + kx, cy + ry, cx, cy + ry) + " c",
                f(cx - kx, cy + ry, cx - rx, cy + ky, cx - rx, cy) + " c",
                f(cx - rx, cy - ky, cx - kx, cy - ry, cx, cy - ry) + " c",
                f(cx + kx, cy - ry, cx + rx, cy - ky, cx + rx, cy) + " c", "h"]
    if kind == TRIANGLE:
        return [f(x + w / 2, y + h) + " m", f(x + w, y) + " l", f(x, y) + " l", "h"]
    if kind == ROUND:
        r = corner_radius(w, h)
        k = r * (1 - _KAPPA)
        return [f(x + r, y) + " m", f(x + w - r, y) + " l",
                f(x + w - k, y, x + w, y + k, x + w, y + r) + " c", f(x + w, y + h - r) + " l",
                f(x + w, y + h - k, x + w - k, y + h, x + w - r, y + h) + " c", f(x + r, y + h) + " l",
                f(x + k, y + h, x, y + h - k, x, y + h - r) + " c", f(x, y + r) + " l",
                f(x, y + k, x + k, y, x + r, y) + " c", "h"]
    return [f(x, y, w, h) + " re"]


def _rgb(c: Color) -> str:
    return " ".join(f"{v / 255.0:.4f}" for v in c)


def _blob_xobject(writer: PdfWriter, blob: ImageBlob):
    cache = writer.__dict__.setdefault("_relier_images", {})
    ref = cache.get(blob.key)
    if ref is None:
        if blob.jpeg:                              # JPEG はそのまま埋め込む（作り直すと大きくなる）
            obj = EncodedStreamObject()
            obj._data = blob.data
            obj.update({
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(blob.width),
                NameObject("/Height"): NumberObject(blob.height),
                NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                NameObject("/BitsPerComponent"): NumberObject(8),
                NameObject("/Filter"): NameObject("/DCTDecode"),
            })
            ref = writer._add_object(obj)
        else:
            with Image.open(io.BytesIO(blob.data)) as img:
                ref = _image_xobject(writer, img.convert("RGBA"))
        cache[blob.key] = ref
    return ref


def _shape_ops(writer: PdfWriter, shape: Shape, left: float, bottom: float, pw: float, ph: float,
               xobjects: DictionaryObject) -> list[str]:
    x0, y0, x1, y1 = shape.box
    lw = shape.line_width * pw
    ops = ["q"]
    if shape.kind in LINE_KINDS:
        color = shape.line or (0, 0, 0)
        a = (left + x0 * pw, bottom + (1 - y0) * ph)
        b = (left + x1 * pw, bottom + (1 - y1) * ph)
        end, head = arrow_geometry(a, b, lw, pw) if shape.kind == ARROW else (b, [])
        ops.append(f"{_rgb(color)} RG {_rgb(color)} rg {lw:.3f} w 1 J")
        ops.append(f"{a[0]:.3f} {a[1]:.3f} m {end[0]:.3f} {end[1]:.3f} l S")
        if head:
            ops.append(" ".join(f"{p[0]:.3f} {p[1]:.3f} {'m' if i == 0 else 'l'}" for i, p in enumerate(head)) + " h f")
        ops.append("Q")
        return ops
    x, y = left + x0 * pw, bottom + (1 - y1) * ph
    w, h = (x1 - x0) * pw, (y1 - y0) * ph

    def place(ref, name: str) -> None:
        xobjects[NameObject(name)] = ref
        ops.append(f"q {w:.3f} 0 0 {h:.3f} {x:.3f} {y:.3f} cm {name} Do Q")

    paint = None
    if shape.kind == IMAGE:
        place(_blob_xobject(writer, shape.image), f"/RelierImg{len(xobjects)}")
        if shape.line is not None:
            paint = "S"
    elif shape.line is not None or shape.fill is not None:
        paint = "B" if shape.line is not None and shape.fill is not None else ("S" if shape.line is not None else "f")
    if paint:
        if shape.fill is not None:
            ops.append(f"{_rgb(shape.fill)} rg")
        if shape.line is not None:
            ops.append(f"{_rgb(shape.line)} RG {lw:.3f} w 0 j")
        ops.extend(_path_ops(shape.kind, x, y, w, h))
        ops.append(paint)
    if shape.text.strip() and w > 0 and h > 0:
        place(_image_xobject(writer, render_text(shape, w, h, pw)), f"/RelierTxt{len(xobjects)}")
    ops.append("Q")
    return ops


def draw_marks(writer: PdfWriter, page: PageObject, marks: Sequence[Mark]) -> None:
    """page（回転 0 に焼き込み済み・mediabox が見た目）に、手書きの線と図形を置いた順に重ねる。"""
    if not marks:
        return
    mb = page.mediabox
    left, bottom = float(mb.left), float(mb.bottom)
    pw, ph = float(mb.width), float(mb.height)
    ops: list[str] = []
    xobjects = DictionaryObject()
    for m in marks:
        if isinstance(m, Stroke):
            ops.extend(stroke_ops([m], left, bottom, pw, ph))
        else:
            ops.extend(_shape_ops(writer, m, left, bottom, pw, ph, xobjects))
    mul = DictionaryObject({
        NameObject("/Type"): NameObject("/ExtGState"),
        NameObject("/BM"): NameObject("/Multiply"),
        NameObject("/CA"): NumberObject(1),
    })
    overlay = PageObject.create_blank_page(None, pw, ph)
    overlay.mediabox = mb
    overlay[NameObject("/Resources")] = DictionaryObject({
        NameObject("/ExtGState"): DictionaryObject({NameObject("/PdfToolMul"): writer._add_object(mul)}),
        NameObject("/XObject"): xobjects,
    })
    cs = DecodedStreamObject()
    cs.set_data("\n".join(ops).encode("ascii"))
    overlay[NameObject("/Contents")] = writer._add_object(cs)
    page.merge_page(overlay)
