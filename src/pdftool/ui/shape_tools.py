"""ビューアの図形・文字・画像の操作（置く・選ぶ・動かす・大きさを変える・文字を入れる）。

- ShapeController: 選択中の図形とドラッグ中の状態を持ち、_PageView のマウス操作を受ける
- ShapeStyleBar: 枠線・塗り・文字の設定の行（ビューアのバーに、図形を扱うときだけ出る）

書き込みの実体はビューアが持つ（ViewerWidget.set_marks で差し替える＝「元に戻す」に 1 手積まれる）。
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass, replace

from PIL import Image
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QGuiApplication,
    QIcon,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QColorDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPlainTextEdit, QToolButton, QWidget

from pdftool.core import shapes as S
from pdftool.core.document import PdfError
from pdftool.core.shapes import Color, ImageBlob, Shape

CLIP_MARK = "relier-shape"       # 図形をコピーしたことを示す文字（中身はアプリ内に持つ）
TEXT = "text"                     # 置く道具としての「文字」（実体は枠線も塗りも無い四角）
HANDLE = 8                        # つまみの大きさ（px）
DRAG_MIN = 5                      # これより短いドラッグはクリック扱い（標準の大きさで置く）
MIN_FRAC = 0.01
WIDTHS = (1, 2, 3, 4, 6, 8, 12, 16)          # 太さ（ページ幅の 1/1000）
SIZES = (8, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 40, 48, 64, 80, 96)
PALETTE: tuple[tuple[str, Color], ...] = (
    ("黒", (17, 24, 39)), ("白", (255, 255, 255)), ("赤", (220, 38, 38)), ("青", (37, 99, 235)),
    ("緑", (22, 163, 74)), ("オレンジ", (245, 158, 11)), ("紫", (147, 51, 234)), ("灰", (156, 163, 175)),
    ("薄い黄", (254, 249, 195)), ("薄い青", (219, 234, 254)), ("薄い緑", (220, 252, 231)), ("薄い赤", (254, 226, 226)),
)
ALIGNS = (("left", "左"), ("center", "中"), ("right", "右"))


@dataclass
class ShapeStyle:
    """次に置く図形の設定（最後に使った値を引き継ぐ）。"""

    line: Color | None = (37, 99, 235)
    width: int = 3
    fill: Color | None = (219, 234, 254)
    text_color: Color = (17, 24, 39)
    size_pt: int = 14
    align: str = "center"


def qimage_to_pil(img: QImage) -> Image.Image:
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    return Image.frombytes("RGBA", (img.width(), img.height()), bytes(img.constBits()), "raw", "RGBA",
                           img.bytesPerLine())


def _pil_to_qimage(img: Image.Image) -> QImage:
    img = img.convert("RGBA")
    data = img.tobytes()
    return QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888).copy()


class _TextEditor(QPlainTextEdit):
    """ページの上で文字を打つ欄。外をクリックするか Esc（Ctrl+Enter）で確定する。"""

    done = Signal()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        ctrl = e.modifiers() & Qt.KeyboardModifier.ControlModifier
        if e.key() == Qt.Key.Key_Escape or (ctrl and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            self.done.emit()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e: QFocusEvent) -> None:
        super().focusOutEvent(e)
        if e.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
            self.done.emit()


class ShapeController(QObject):
    """viewer は ViewerWidget。ページは _PageView（view.ref / view.strokes / view.image_rect()）。"""

    changed = Signal()            # 選択・道具・設定が変わった（設定の行を作り直す合図）

    def __init__(self, viewer):
        super().__init__(viewer)
        self.viewer = viewer
        self.style = ShapeStyle()
        self.place: str | None = None          # これから置く種類（KINDS か TEXT）
        self.ref = None                        # 選択中の図形があるページ
        self.index = -1
        self._drag: dict | None = None
        self.editor: _TextEditor | None = None
        self._edit: dict | None = None         # {"view", "ref", "index"（新規は -1）, "shape"}
        self._pending_image: ImageBlob | None = None
        self._cache: OrderedDict = OrderedDict()

    # -- 選択 -------------------------------------------------------------------
    def selected(self) -> Shape | None:
        lst = self.viewer.marks_of(self.ref) if self.ref is not None else []
        if 0 <= self.index < len(lst) and isinstance(lst[self.index], Shape):
            return lst[self.index]
        return None

    @property
    def editing(self) -> bool:
        return self._edit is not None

    @property
    def active(self) -> bool:
        """設定の行を出すか。"""
        return self.place is not None or self.editing or self.selected() is not None

    def select(self, ref, index: int) -> None:
        self.ref, self.index = ref, index
        self._refresh()

    def deselect(self) -> None:
        if self.ref is not None:
            self.ref, self.index = None, -1
            self._drag = None
            self._refresh()

    def _refresh(self) -> None:
        for v in self.viewer.page_views():
            v.update()
        self.changed.emit()

    def cancel(self) -> None:
        """別の文書に差し替えるとき: 入力中の内容を捨てて、選択も外す。"""
        self._close_editor()
        self.place = None
        self.ref, self.index, self._drag = None, -1, None
        self._pending_image = None
        self.changed.emit()

    # -- 寸法 -------------------------------------------------------------------
    @staticmethod
    def _aspect(rect) -> float:
        return rect.height() / rect.width()

    def _frac(self, view, pos: QPointF, clamp: bool = True) -> tuple[float, float]:
        r = view.image_rect()
        x, y = (pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height()
        if clamp:
            x, y = min(1.0, max(0.0, x)), min(1.0, max(0.0, y))
        return x, y

    @staticmethod
    def _box_rect(shape: Shape, rect) -> QRectF:
        x0, y0, x1, y1 = shape.box
        return QRectF(QPointF(rect.x() + x0 * rect.width(), rect.y() + y0 * rect.height()),
                      QPointF(rect.x() + x1 * rect.width(), rect.y() + y1 * rect.height()))

    def handle_points(self, shape: Shape, rect) -> list[tuple[tuple[float, float], QPointF]]:
        """[(どの辺を動かすか (hx, hy), 位置)]。直線・矢印は両端の 2 点（hx が 0=始点, 1=終点）。"""
        b = self._box_rect(shape, rect)
        if shape.kind in S.LINE_KINDS:
            return [((0, 0), b.topLeft()), ((1, 1), b.bottomRight())]
        return [((hx, hy), QPointF(b.x() + b.width() * hx, b.y() + b.height() * hy))
                for hx in (0, 0.5, 1) for hy in (0, 0.5, 1) if (hx, hy) != (0.5, 0.5)]

    def _handle_at(self, view, pos: QPointF):
        sh = self.selected()
        if sh is None or view.ref != self.ref:
            return None
        for h, p in self.handle_points(sh, view.image_rect()):
            if abs(p.x() - pos.x()) <= HANDLE and abs(p.y() - pos.y()) <= HANDLE:
                return h
        return None

    def _shape_at(self, view, pos: QPointF) -> int:
        rect = view.image_rect()
        x, y = self._frac(view, pos, clamp=False)
        for k in range(len(view.strokes) - 1, -1, -1):          # 上に置いたものから
            m = view.strokes[k]
            if isinstance(m, Shape) and S.hit_test(m, x, y, self._aspect(rect), tol=5.0 / rect.width()):
                return k
        return -1

    # -- マウス（_PageView から） ---------------------------------------------------
    def press(self, view, pos: QPointF) -> bool:
        """受け取ったら True。False ならビューア側の動き（拡大中の移動など）に任せる。"""
        self.finish_editing()
        rect = view.image_rect()
        if rect is None or view.ref is None or not self.viewer.ink_visible:
            return False
        self.viewer.setFocus()
        x, y = self._frac(view, pos, clamp=False)
        inside = 0 <= x <= 1 and 0 <= y <= 1
        if self.place is not None:
            if inside:
                self._drag = {"mode": "place", "view": view, "start": (x, y), "pos": QPointF(pos), "shape": None}
            return True
        handle = self._handle_at(view, pos)
        if handle is not None:
            self._drag = {"mode": "resize", "view": view, "handle": handle, "orig": self.selected(),
                          "shape": self.selected()}
            return True
        k = self._shape_at(view, pos)
        if k < 0:
            self.deselect()
            return False
        self.select(view.ref, k)
        self._drag = {"mode": "move", "view": view, "start": (x, y), "orig": view.strokes[k], "shape": view.strokes[k]}
        return True

    def move(self, view, pos: QPointF, shift: bool = False) -> bool:
        d = self._drag
        if d is None or d["view"] is not view or view.image_rect() is None:
            return False
        if d["mode"] == "move":
            x, y = self._frac(view, pos, clamp=False)
            d["shape"] = self._moved(d["orig"], x - d["start"][0], y - d["start"][1])
        elif d["mode"] == "resize":
            d["shape"] = self._resized(d["orig"], d["handle"], view, pos, shift)
        else:
            far = math.hypot(pos.x() - d["pos"].x(), pos.y() - d["pos"].y()) >= DRAG_MIN
            d["shape"] = self._new_shape(view, d["start"], self._frac(view, pos), shift) if far else None
        view.update()
        return True

    def release(self, view, pos: QPointF, shift: bool = False) -> bool:
        d = self._drag
        if d is None or d["view"] is not view:
            return False
        self.move(view, pos, shift)
        self._drag = None
        if view.image_rect() is None:
            return True
        if d["mode"] == "place":
            self._finish_place(view, d["shape"], d["start"])
        elif d["shape"] != d["orig"]:
            shape = self._fit(d["shape"], view) if d["mode"] == "resize" else d["shape"]
            self._replace(view.ref, self.index, shape)
        view.update()
        return True

    def double_click(self, view, pos: QPointF) -> bool:
        if self.place is not None or view.image_rect() is None or not self.viewer.ink_visible:
            return False
        k = self._shape_at(view, pos)
        if k < 0 or view.strokes[k].kind not in S.TEXT_KINDS:
            return False
        self._drag = None
        self.select(view.ref, k)
        self._start_editing(view, k, view.strokes[k])
        return True

    def hover_cursor(self, view, pos: QPointF):
        """閲覧中にマウスを重ねたときの形。何も無ければ None。"""
        if view.image_rect() is None or not self.viewer.ink_visible:
            return None
        h = self._handle_at(view, pos)
        if h is not None:
            sh = self.selected()
            if sh.kind in S.LINE_KINDS:
                return Qt.CursorShape.CrossCursor
            if h[0] == 0.5:
                return Qt.CursorShape.SizeVerCursor
            if h[1] == 0.5:
                return Qt.CursorShape.SizeHorCursor
            return Qt.CursorShape.SizeFDiagCursor if h[0] == h[1] else Qt.CursorShape.SizeBDiagCursor
        return Qt.CursorShape.SizeAllCursor if self._shape_at(view, pos) >= 0 else None

    # -- 形の計算 -----------------------------------------------------------------
    @staticmethod
    def _moved(shape: Shape, dx: float, dy: float) -> Shape:
        """中心がページの外へ出ない範囲で動かす。"""
        x0, y0, x1, y1 = shape.box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return shape.moved(min(1 - cx, max(-cx, dx)), min(1 - cy, max(-cy, dy)))

    def _snap(self, shape_kind: str, a, b, rect) -> tuple[float, float]:
        """Shift: 直線・矢印は 45° 刻み、ほかは正方形・正円になる終点。"""
        dx, dy = (b[0] - a[0]) * rect.width(), (b[1] - a[1]) * rect.height()
        if shape_kind in S.LINE_KINDS:
            step = math.pi / 4
            ang = round(math.atan2(dy, dx) / step) * step
            length = math.hypot(dx, dy)
            dx, dy = length * math.cos(ang), length * math.sin(ang)
        else:
            side = max(abs(dx), abs(dy))
            dx, dy = math.copysign(side, dx), math.copysign(side, dy)
        return a[0] + dx / rect.width(), a[1] + dy / rect.height()

    def _resized(self, shape: Shape, handle, view, pos: QPointF, shift: bool) -> Shape:
        rect = view.image_rect()
        x, y = self._frac(view, pos)
        x0, y0, x1, y1 = shape.box
        if shape.kind in S.LINE_KINDS:
            start = handle == (0, 0)
            fixed = (x1, y1) if start else (x0, y0)
            if shift:
                x, y = self._snap(shape.kind, fixed, (x, y), rect)
            return replace(shape, box=(x, y, *fixed) if start else (*fixed, x, y))
        hx, hy = handle
        nx0, ny0 = x if hx == 0 else x0, y if hy == 0 else y0
        nx1, ny1 = x if hx == 1 else x1, y if hy == 1 else y1
        corner = hx != 0.5 and hy != 0.5
        is_image = shape.kind == S.IMAGE
        if corner and (is_image != shift):      # 画像は比率を保つ（Shift で自由）。図形は Shift で正方形
            fx, fy = (x1 if hx == 0 else x0), (y1 if hy == 0 else y0)
            w, h = abs(x - fx) * rect.width(), abs(y - fy) * rect.height()
            ratio = ((y1 - y0) * rect.height()) / max(1e-6, (x1 - x0) * rect.width()) if is_image else 1.0
            if h > w * ratio:
                w = h / ratio
            else:
                h = w * ratio
            x = fx + math.copysign(w / rect.width(), x - fx)
            y = fy + math.copysign(h / rect.height(), y - fy)
            nx0, nx1 = sorted((fx, x))
            ny0, ny1 = sorted((fy, y))
        if abs(nx1 - nx0) < MIN_FRAC or abs(ny1 - ny0) < MIN_FRAC:
            return shape
        return replace(shape, box=(nx0, ny0, nx1, ny1))

    def _new_shape(self, view, a, b, shift: bool = False) -> Shape:
        rect = view.image_rect()
        kind = self.place
        if shift:
            b = self._snap(S.RECT if kind == TEXT else kind, a, b, rect)
        st = self.style
        size = st.size_pt / self.viewer.page_width_pt(view.ref)
        box = (a[0], a[1], b[0], b[1])
        if kind == TEXT:
            return Shape(S.RECT, box, line=None, fill=None, line_width=st.width / 1000, text_color=st.text_color,
                         text_size=size, align="left", valign="top")
        line, fill = st.line, st.fill
        if kind in S.LINE_KINDS:
            line, fill = line or (17, 24, 39), None
        elif line is None and fill is None:
            line = (37, 99, 235)                 # 両方「なし」だと見えないので枠線を付ける
        return Shape(kind, box, line=line, fill=fill, line_width=st.width / 1000, text_color=st.text_color,
                     text_size=size, align=st.align)

    def _default_shape(self, view, at) -> Shape:
        """クリックだけで置くときの大きさ。"""
        ratio = view.image_rect().width() / view.image_rect().height()
        x, y = at
        if self.place in S.LINE_KINDS:
            return self._new_shape(view, (x, y), (x + 0.2, y))
        w = 0.35 if self.place == TEXT else 0.2
        h = (0.04 if self.place == TEXT else 0.14) * ratio
        return self._new_shape(view, (x, y), (x + w, y + h))

    def _fit(self, shape: Shape, view) -> Shape:
        """文字が枠からはみ出さない高さにする（「文字」の枠は中身の高さに合わせる）。"""
        if shape.kind not in S.TEXT_KINDS or not shape.text:
            return shape
        rect = view.image_rect()
        page_w = self.viewer.page_width_pt(view.ref)
        x0, y0, x1, y1 = shape.box
        try:
            need = S.text_height(shape, (x1 - x0) * page_w, page_w) / (page_w * self._aspect(rect))
        except PdfError:
            return shape
        if shape.is_textbox or need > y1 - y0:
            return replace(shape, box=(x0, y0, x1, y0 + need))
        return shape

    # -- 置く ---------------------------------------------------------------------
    def start_place(self, kind: str) -> None:
        self.finish_editing()
        self.deselect()
        self.place = kind
        self.changed.emit()

    def stop_place(self) -> None:
        if self.place is not None:
            self.place, self._drag = None, None
            self.changed.emit()

    def _finish_place(self, view, shape: Shape | None, start) -> None:
        if shape is None:
            shape = self._default_shape(view, start)
        kind = self.place
        self.viewer.end_place()                  # 置いたら閲覧に戻る
        if kind == TEXT:
            self._start_editing(view, -1, shape)
            return
        x0, y0, x1, y1 = shape.box
        if math.hypot(x1 - x0, y1 - y0) < MIN_FRAC:
            return
        self._append(view.ref, shape)

    def _append(self, ref, shape: Shape) -> None:
        lst = list(self.viewer.marks_of(ref))
        self.viewer.set_marks(ref, lst + [shape])
        self.select(ref, len(lst))

    def _replace(self, ref, index: int, shape: Shape) -> None:
        lst = list(self.viewer.marks_of(ref))
        if 0 <= index < len(lst):
            lst[index] = shape
            self.viewer.set_marks(ref, lst)
            self._refresh()

    # -- 画像・貼り付け ------------------------------------------------------------
    def insert_image(self, blob: ImageBlob) -> None:
        """今のページの中央に画像を置く。ページがまだ描けていなければ、描けたときに置く。"""
        self.finish_editing()
        view = self.viewer.target_view()
        if view is None:
            self._pending_image = blob
            return
        self._pending_image = None
        rect = view.image_rect()
        page_w = self.viewer.page_width_pt(view.ref)
        w = min(0.5, blob.width * 0.75 / page_w)             # 96dpi 相当より大きくはしない
        h = w * (blob.height / blob.width) / self._aspect(rect)
        if h > 0.8:
            w, h = w * 0.8 / h, 0.8
        self.viewer.end_place()
        self._append(view.ref, Shape(S.IMAGE, (0.5 - w / 2, 0.5 - h / 2, 0.5 + w / 2, 0.5 + h / 2),
                                     line=None, image=blob, line_width=self.style.width / 1000))

    def pages_loaded(self) -> None:
        if self._pending_image is not None:
            self.insert_image(self._pending_image)

    def copy(self) -> bool:
        sh = self.selected()
        if sh is None:
            return False
        self._clip = sh
        # QMimeData を Python 側で作って渡すと、終了時に異常終了することがあるので文字で印を置く
        QGuiApplication.clipboard().setText(CLIP_MARK)
        return True

    _clip: Shape | None = None

    def _own_shape_on_clipboard(self) -> bool:
        return self._clip is not None and QGuiApplication.clipboard().text() == CLIP_MARK

    def can_paste(self) -> bool:
        if self._own_shape_on_clipboard():
            return True
        mime = QGuiApplication.clipboard().mimeData()
        return mime is not None and mime.hasImage()

    def paste(self) -> bool:
        if not self.can_paste():
            return False
        if self._own_shape_on_clipboard():
            view = self.viewer.target_view()
            if view is None:
                return False
            shape = self._moved(self._clip, 0.02, 0.02)
            self._clip = shape
            self._append(view.ref, shape)
            return True
        image = QGuiApplication.clipboard().image()
        if image.isNull():
            return False
        self.insert_image(S.load_image_blob(qimage_to_pil(image)))
        return True

    # -- 選択中の操作 ---------------------------------------------------------------
    def delete(self) -> bool:
        if self.selected() is None:
            return False
        ref, k = self.ref, self.index
        lst = list(self.viewer.marks_of(ref))
        del lst[k]
        self.deselect()
        self.viewer.set_marks(ref, lst)
        return True

    def reorder(self, front: bool) -> None:
        sh = self.selected()
        if sh is None:
            return
        lst = list(self.viewer.marks_of(self.ref))
        del lst[self.index]
        lst.insert(len(lst) if front else 0, sh)
        self.index = len(lst) - 1 if front else 0
        self.viewer.set_marks(self.ref, lst)
        self._refresh()

    def nudge(self, dx: float, dy: float) -> None:
        sh = self.selected()
        if sh is not None:
            self._replace(self.ref, self.index, self._moved(sh, dx, dy))

    def build_menu(self, view, pos: QPointF) -> QMenu | None:
        if view.image_rect() is None or self.place is not None or not self.viewer.ink_visible:
            return None
        self.finish_editing()
        k = self._shape_at(view, pos)
        menu = QMenu(view)
        if k >= 0:
            self.select(view.ref, k)
            menu.addAction("コピー", self.copy)
            menu.addAction("最前面へ", lambda: self.reorder(True))
            menu.addAction("最背面へ", lambda: self.reorder(False))
            menu.addAction("削除", self.delete)
        if self.can_paste():
            menu.addAction("貼り付け", self.paste)
        return menu if menu.actions() else None

    # -- 設定 -----------------------------------------------------------------------
    def current(self) -> Shape | None:
        """設定の行が対象にしている図形（入力中のもの、無ければ選択中のもの）。"""
        return self._edit["shape"] if self._edit else self.selected()

    def apply_style(self, **changes) -> None:
        for k, v in changes.items():
            setattr(self.style, k, v)
        sh = self.current()
        if sh is None:
            self.changed.emit()
            return
        view = self._view_of(self._edit["ref"] if self._edit else self.ref)
        fields: dict = {}
        for k, v in changes.items():
            if k == "width":
                fields["line_width"] = v / 1000
            elif k == "size_pt":
                if view is not None:
                    fields["text_size"] = v / self.viewer.page_width_pt(view.ref)
            elif k == "line" and v is None and sh.kind in S.LINE_KINDS:
                continue
            elif k == "fill" and sh.kind in S.LINE_KINDS + (S.IMAGE,):
                continue
            else:
                fields[k] = v
        new = replace(sh, **fields)
        if self._edit:
            self._edit["shape"] = new
            self._style_editor()
            self.changed.emit()
            return
        if view is not None:
            new = self._fit(new, view)
        self._replace(self.ref, self.index, new)
        self.changed.emit()

    def _view_of(self, ref):
        return next((v for v in self.viewer.page_views() if v.ref == ref and v.image_rect() is not None), None)

    # -- 文字の入力 -----------------------------------------------------------------
    def _start_editing(self, view, index: int, shape: Shape) -> None:
        self._close_editor()
        self._edit = {"view": view, "ref": view.ref, "index": index, "shape": shape}
        ed = self.editor = _TextEditor(view)
        ed.setFrameShape(QFrame.Shape.NoFrame)
        ed.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ed.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ed.document().setDocumentMargin(2)
        ed.setPlainText(shape.text)
        ed.done.connect(self.finish_editing)
        ed.textChanged.connect(self.place_editor)
        self._style_editor()
        ed.show()
        ed.setFocus()
        ed.selectAll()
        view.update()
        self.changed.emit()

    def _style_editor(self) -> None:
        ed, sh = self.editor, self._edit["shape"]
        color = QColor(*sh.text_color)
        back = QColor(*sh.fill) if sh.fill is not None else QColor(255, 255, 255, 225)
        ed.setStyleSheet(
            f"QPlainTextEdit {{ color: {color.name()}; background: rgba({back.red()},{back.green()},{back.blue()},"
            f"{back.alpha()}); border: 1px dashed #2563eb; }}")
        self.place_editor()

    def place_editor(self) -> None:
        """入力欄を枠の位置に合わせる（拡大・縮小でも呼ぶ）。"""
        if self._edit is None:
            return
        view, sh = self._edit["view"], self._edit["shape"]
        rect = view.image_rect()
        if rect is None:
            return
        px = max(6, round(sh.text_size * rect.width()))
        font = QFont(self.editor.font())
        font.setPixelSize(px)
        self.editor.setFont(font)
        box = self._box_rect(sh, rect).toRect()
        lines = self.editor.toPlainText().count("\n") + 2
        self.editor.setGeometry(box.x(), box.y(), max(60, box.width()), max(box.height(), round(px * 1.4 * lines)))

    def _close_editor(self) -> None:
        ed, self.editor, self._edit = self.editor, None, None
        if ed is not None:
            ed.blockSignals(True)
            ed.hide()
            ed.deleteLater()

    def finish_editing(self) -> None:
        """入力中の文字を確定する（入力中でなければ何もしない）。"""
        if self._edit is None:
            return
        edit, text = self._edit, self.editor.toPlainText().rstrip()
        self._close_editor()
        view, ref, k = edit["view"], edit["ref"], edit["index"]
        sh = replace(edit["shape"], text=text if text.strip() else "")
        if not sh.text and sh.is_textbox:           # 文字の無い「文字」枠は残さない
            if k >= 0:
                self.select(ref, k)
                self.delete()
        else:
            if sh.text and view.ref == ref and view.image_rect() is not None:
                sh = self._fit(sh, view)
            if k < 0:
                self._append(ref, sh)
            else:
                self._replace(ref, k, sh)
        self._refresh()

    # -- 描画 -------------------------------------------------------------------
    def display_marks(self, view) -> list:
        """画面に出す書き込み。ドラッグ中・入力中の図形は途中の状態に差し替える。"""
        marks = list(view.strokes)
        d, e = self._drag, self._edit
        if d is not None and d["view"] is view and d["shape"] is not None:
            if d["mode"] == "place":
                marks.append(d["shape"])
            elif 0 <= self.index < len(marks):
                marks[self.index] = d["shape"]
        if e is not None and e["ref"] == view.ref:
            hidden = replace(e["shape"], text="")
            if e["index"] < 0:
                marks.append(hidden)
            elif e["index"] < len(marks):
                marks[e["index"]] = hidden
        return marks

    def _cached(self, key, make):
        img = self._cache.get(key)
        if img is None:
            img = self._cache[key] = make()
            while len(self._cache) > 40:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        return img

    def paint(self, p: QPainter, shape: Shape, rect, ref) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        lw = max(1.0, shape.line_width * rect.width())
        pen = QPen(QColor(*shape.line), lw) if shape.line is not None else QPen(Qt.PenStyle.NoPen)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        box = self._box_rect(shape, rect)
        if shape.kind in S.LINE_KINDS:
            a, b = box.topLeft(), box.bottomRight()
            end, head = (S.arrow_geometry((a.x(), a.y()), (b.x(), b.y()), lw, rect.width())
                         if shape.kind == S.ARROW else ((b.x(), b.y()), []))
            p.setPen(pen)
            p.drawLine(a, QPointF(*end))
            if head:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(*(shape.line or (0, 0, 0))))
                p.drawPolygon(QPolygonF([QPointF(*q) for q in head]))
            p.restore()
            return
        p.setPen(pen)
        p.setBrush(QColor(*shape.fill) if shape.fill is not None else Qt.BrushStyle.NoBrush)
        if shape.kind == S.IMAGE:
            blob = shape.image
            p.drawImage(box, self._cached(("img", blob.key), lambda: QImage.fromData(blob.data)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(box)
        else:
            path = QPainterPath()
            if shape.kind == S.ELLIPSE:
                path.addEllipse(box)
            elif shape.kind == S.ROUND:
                r = S.corner_radius(box.width(), box.height())
                path.addRoundedRect(box, r, r)
            elif shape.kind == S.TRIANGLE:
                path.addPolygon(QPolygonF([QPointF(box.center().x(), box.top()), box.bottomRight(), box.bottomLeft()]))
                path.closeSubpath()
            else:
                path.addRect(box)
            p.drawPath(path)
        if shape.text:
            self._paint_text(p, shape, box, ref)
        p.restore()

    def _paint_text(self, p: QPainter, shape: Shape, box: QRectF, ref) -> None:
        page_w = self.viewer.page_width_pt(ref)
        x0, y0, x1, y1 = shape.box
        w_pt = (x1 - x0) * page_w
        h_pt = w_pt * box.height() / max(1e-6, box.width())
        key = ("text", shape.text, shape.text_color, round(shape.text_size, 6), shape.align, shape.valign,
               round(w_pt, 1), round(h_pt, 1))
        try:
            img = self._cached(key, lambda: _pil_to_qimage(S.render_text(shape, w_pt, h_pt, page_w)))
        except PdfError:                              # 描画用のフォントが無いときは画面の文字で代用する
            font = QFont(p.font())
            font.setPixelSize(max(1, round(shape.text_size * box.width() / max(1e-6, x1 - x0))))
            p.setFont(font)
            p.setPen(QColor(*shape.text_color))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, shape.text)
            return
        dpr = p.device().devicePixelRatioF()           # 大きい画像をそのまま縮めると文字がぎざぎざになる
        w, h = max(1, round(box.width() * dpr)), max(1, round(box.height() * dpr))
        if w < img.width():
            img = self._cached((*key, w, h), lambda: img.scaled(
                w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
        p.drawImage(box, img)

    def paint_selection(self, p: QPainter, view, rect) -> None:
        if view.ref != self.ref or self.editing or self.place is not None:
            return
        sh = self.selected()
        if sh is None:
            return
        if self._drag is not None and self._drag["view"] is view and self._drag["shape"] is not None:
            sh = self._drag["shape"]
        p.save()
        if sh.kind not in S.LINE_KINDS:
            p.setPen(QPen(QColor("#2563eb"), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self._box_rect(sh, rect))
        p.setPen(QPen(QColor("#2563eb"), 1))
        p.setBrush(QColor("#ffffff"))
        for _h, pt in self.handle_points(sh, rect):
            p.drawRect(QRectF(pt.x() - HANDLE / 2, pt.y() - HANDLE / 2, HANDLE, HANDLE))
        p.restore()


def _color_icon(color: Color | None) -> QIcon:
    pm = QPixmap(16, 16)
    pm.fill(Qt.GlobalColor.white)
    p = QPainter(pm)
    if color is None:
        p.setPen(QPen(QColor("#dc2626"), 2))
        p.drawLine(2, 14, 14, 2)
    else:
        p.fillRect(1, 1, 14, 14, QColor(*color))
    p.setPen(QPen(QColor("#9ca3af")))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(0, 0, 15, 15)
    p.end()
    return QIcon(pm)


class ShapeStyleBar(QObject):
    """枠線（色・太さ）／塗り／文字（色・大きさ・そろえ）。ボタンはフォーカスを取らない（入力中でも使える）。"""

    def __init__(self, controller: ShapeController, parent: QObject | None = None):
        super().__init__(parent)
        self.controller = controller
        self.box = QWidget()
        lay = QHBoxLayout(self.box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)

        def button(tip: str) -> QToolButton:
            b = QToolButton()
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setToolTip(tip)
            b.setMenu(QMenu(b))
            lay.addWidget(b)
            return b

        self.line_btn = button("枠線・線の色")
        self.width_btn = button("線の太さ")
        self.fill_btn = button("図形の背景色（塗り）")
        self.text_btn = button("文字の色")
        self.size_btn = button("文字の大きさ（pt）")
        lay.addWidget(QLabel("そろえ"))
        self.align_btns: dict[str, QToolButton] = {}
        for key, label in ALIGNS:
            b = QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, k=key: controller.apply_style(align=k))
            lay.addWidget(b)
            self.align_btns[key] = b
        self._color_menu(self.line_btn, "line", True)
        self._color_menu(self.fill_btn, "fill", True)
        self._color_menu(self.text_btn, "text_color", False)
        for w in WIDTHS:
            self.width_btn.menu().addAction(str(w), lambda v=w: controller.apply_style(width=v))
        for s in SIZES:
            self.size_btn.menu().addAction(f"{s} pt", lambda v=s: controller.apply_style(size_pt=v))
        controller.changed.connect(self.refresh)
        self.refresh()

    def _color_menu(self, btn: QToolButton, key: str, allow_none: bool) -> None:
        menu = btn.menu()
        if allow_none:
            menu.addAction(_color_icon(None), "なし", lambda: self.controller.apply_style(**{key: None}))
        for name, c in PALETTE:
            menu.addAction(_color_icon(c), name, lambda v=c: self.controller.apply_style(**{key: v}))

        def custom() -> None:
            picked = QColorDialog.getColor(QColor(255, 255, 255), self.box, "色を選ぶ")
            if picked.isValid():
                self.controller.apply_style(**{key: (picked.red(), picked.green(), picked.blue())})

        menu.addAction("その他の色…", custom)

    def refresh(self) -> None:
        c = self.controller
        st, sh = c.style, c.current()
        line = sh.line if sh else st.line
        fill = sh.fill if sh else st.fill
        color = sh.text_color if sh else st.text_color
        width = round(sh.line_width * 1000) if sh else st.width
        align = sh.align if sh else st.align
        size = st.size_pt
        if sh is not None and c.viewer is not None:
            ref = c._edit["ref"] if c.editing else c.ref
            size = round(sh.text_size * c.viewer.page_width_pt(ref))
        for btn, label, col in ((self.line_btn, "枠線", line), (self.fill_btn, "塗り", fill),
                                (self.text_btn, "文字", color)):
            btn.setText(label)
            btn.setIcon(_color_icon(col))
        self.width_btn.setText(f"太さ {width}")
        self.size_btn.setText(f"{size} pt")
        for key, b in self.align_btns.items():
            b.setChecked(key == align)
