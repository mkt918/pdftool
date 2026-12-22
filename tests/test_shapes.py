"""図形・文字・画像の書き込み（core/shapes.py, ui/shape_tools.py）。"""

from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from conftest import make_blank_pdf, wait_until
from pdftool.core import shapes as S
from pdftool.core.document import PdfDocument
from pdftool.core.pageops import PageList, write_pages
from pdftool.core.stamp import StampError, _find_font_file

RED, BLUE, YELLOW = (220, 0, 0), (0, 0, 220), (250, 230, 0)


def _has_font() -> bool:
    try:
        _find_font_file()
        return True
    except StampError:
        return False


needs_font = pytest.mark.skipif(not _has_font(), reason="日本語フォントが無い")


def _render(tmp_path: Path, marks, name="out.pdf") -> Image.Image:
    refs = PageList.load_refs(make_blank_pdf(tmp_path / f"src_{name}", pages=1, width=400, height=400))
    out = write_pages(refs, tmp_path / name, inks={0: marks})
    with PdfDocument(out) as doc:
        return doc.render_page(0, dpi=72)


def _near(px, color, tol=40) -> bool:
    return all(abs(a - b) <= tol for a, b in zip(px, color))


@pytest.mark.parametrize("kind", [S.RECT, S.ROUND, S.ELLIPSE, S.TRIANGLE])
def test_closed_shapes_fill_and_outline(tmp_path: Path, kind):
    img = _render(tmp_path, [S.Shape(kind, (0.2, 0.2, 0.8, 0.8), line=RED, line_width=0.02, fill=YELLOW)])
    assert _near(img.getpixel((200, 240)), YELLOW)
    assert _near(img.getpixel((200, 320)), RED)              # 下の辺
    assert _near(img.getpixel((20, 20)), (255, 255, 255))


def test_lines_and_arrow(tmp_path: Path):
    img = _render(tmp_path, [S.Shape(S.LINE, (0.1, 0.25, 0.9, 0.25), line=BLUE, line_width=0.02),
                             S.Shape(S.ARROW, (0.9, 0.75, 0.1, 0.75), line=RED, line_width=0.02)])
    assert _near(img.getpixel((200, 100)), BLUE)
    assert _near(img.getpixel((200, 300)), RED)
    assert _near(img.getpixel((60, 308)), RED) and _near(img.getpixel((200, 310)), (255, 255, 255))   # 矢じりは左端


@pytest.mark.parametrize("fmt", ["PNG", "JPEG"])
def test_image_is_placed_and_shared(tmp_path: Path, fmt):
    src = tmp_path / f"pic.{fmt.lower()}"
    Image.new("RGB", (60, 40), BLUE).save(src, fmt)
    blob = S.load_image_blob(src)
    assert blob.jpeg == (fmt == "JPEG") and (blob.width, blob.height) == (60, 40)
    marks = [S.Shape(S.IMAGE, (0.1, 0.1, 0.4, 0.3), line=None, image=blob),
             S.Shape(S.IMAGE, (0.6, 0.6, 0.9, 0.8), line=RED, line_width=0.02, image=blob)]
    img = _render(tmp_path, marks)
    assert _near(img.getpixel((100, 80)), BLUE) and _near(img.getpixel((300, 280)), BLUE)
    assert _near(img.getpixel((240, 280)), RED)              # 画像の枠線


def test_transparent_image_keeps_background(tmp_path: Path):
    pic = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
    pic.paste((220, 0, 0, 255), (0, 0, 25, 50))
    img = _render(tmp_path, [S.Shape(S.IMAGE, (0.25, 0.25, 0.75, 0.75), line=None, image=S.load_image_blob(pic))])
    assert _near(img.getpixel((150, 200)), RED) and _near(img.getpixel((250, 200)), (255, 255, 255))


def test_large_image_is_reduced():
    blob = S.load_image_blob(Image.new("RGB", (6000, 3000), BLUE))
    assert (blob.width, blob.height) == (3000, 1500)


@needs_font
def test_text_is_drawn_and_wrapped(tmp_path: Path):
    sh = S.Shape(S.RECT, (0.1, 0.1, 0.5, 0.9), line=None, text="あいうえおかきくけこさしすせそ", text_size=0.08,
                 align="left", valign="top")
    assert S.text_height(sh, 160, 400) > 32 * 2              # 折り返している
    img = _render(tmp_path, [sh])
    dark = img.crop((40, 40, 200, 360)).convert("L").point(lambda v: 255 if v < 128 else 0).getbbox()
    assert dark and dark[3] > 64


def test_hit_test_outline_only_vs_filled():
    hollow = S.Shape(S.RECT, (0.2, 0.2, 0.8, 0.8))
    assert S.hit_test(hollow, 0.2, 0.5) and not S.hit_test(hollow, 0.5, 0.5)
    assert S.hit_test(S.Shape(S.RECT, (0.2, 0.2, 0.8, 0.8), fill=RED), 0.5, 0.5)
    assert not S.hit_test(S.Shape(S.ELLIPSE, (0.2, 0.2, 0.8, 0.8), fill=RED), 0.22, 0.22)
    assert S.hit_test(S.Shape(S.LINE, (0.1, 0.1, 0.9, 0.9)), 0.5, 0.5)


def test_box_is_normalized_but_line_keeps_direction():
    assert S.Shape(S.RECT, (0.8, 0.9, 0.2, 0.1)).box == (0.2, 0.1, 0.8, 0.9)
    assert S.Shape(S.ARROW, (0.8, 0.9, 0.2, 0.1)).box == (0.8, 0.9, 0.2, 0.1)


# ---------------------------------------------------------------------------
# 画面の操作
# ---------------------------------------------------------------------------
def _open(win, tmp_path: Path, pages: int = 3):
    win.open_pdf(make_blank_pdf(tmp_path / "図形.pdf", pages=pages))
    win.act_viewer.setChecked(True)
    vw = win.viewer
    vw.set_spread(False)
    win.resize(1200, 800)
    win.show()
    assert wait_until(lambda: vw.right.image_rect() is not None)
    return vw


def _pt(view, fx, fy) -> QPoint:
    r = view.image_rect()
    return QPoint(round(r.x() + fx * r.width()), round(r.y() + fy * r.height()))


def _drag(view, a, b, mod=Qt.KeyboardModifier.NoModifier):
    QTest.mousePress(view, Qt.MouseButton.LeftButton, mod, _pt(view, *a))
    QTest.mouseMove(view, _pt(view, *b))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, mod, _pt(view, *b))


def _only(vw) -> S.Shape:
    (marks,) = vw.ink_marks().values()
    (sh,) = marks
    return sh


def _place_rect(win, vw, a=(0.2, 0.2), b=(0.5, 0.4)):
    vw.start_place(S.RECT)
    _drag(vw.right, a, b)


def test_ribbon_insert_opens_viewer_and_places_a_shape(win, tmp_path: Path):
    win.open_pdf(make_blank_pdf(tmp_path / "r.pdf", pages=1))
    win.show()
    win._shape_menu.actions()[0].trigger()                   # 「四角」
    vw = win.viewer
    assert win.act_viewer.isChecked() and vw.tool == "shape"
    assert wait_until(lambda: vw.right.image_rect() is not None)
    _drag(vw.right, (0.2, 0.2), (0.5, 0.4))
    sh = _only(vw)
    assert sh.kind == S.RECT and sh.box == pytest.approx((0.2, 0.2, 0.5, 0.4), abs=0.02)
    assert vw.tool == "none" and vw.shapes.selected() == sh and vw.ink_dirty


def test_move_resize_style_and_undo(win, tmp_path: Path):
    vw = _open(win, tmp_path)
    _place_rect(win, vw)
    _drag(vw.right, (0.35, 0.3), (0.45, 0.4))                # 塗りがあるので中をつかんで動かせる
    assert _only(vw).box == pytest.approx((0.3, 0.3, 0.6, 0.5), abs=0.02)
    _drag(vw.right, (0.6, 0.5), (0.8, 0.7))                  # 右下のつまみ
    assert _only(vw).box == pytest.approx((0.3, 0.3, 0.8, 0.7), abs=0.02)
    vw.shapes.apply_style(fill=None, line=RED, width=8)
    sh = _only(vw)
    assert sh.fill is None and sh.line == RED and sh.line_width == pytest.approx(0.008)
    win.undo()
    assert _only(vw).line != RED
    win.redo()
    assert _only(vw).line == RED
    for _ in range(4):
        win.undo()
    assert vw.ink_count() == 0


def test_delete_key_removes_shape_not_page(win, tmp_path: Path):
    vw = _open(win, tmp_path)
    _place_rect(win, vw)
    win.activateWindow()
    vw.setFocus()
    QApplication.processEvents()
    QTest.keyClick(vw, Qt.Key.Key_Delete)
    assert vw.ink_count() == 0 and len(win.page_list) == 3
    _place_rect(win, vw)
    QTest.keyClick(vw, Qt.Key.Key_Right, Qt.KeyboardModifier.ControlModifier)    # ページは回転しない
    assert win.page_list.pages[0].rotation == 0 and _only(vw).box[0] > 0.2


def test_shortcut_override_is_taken_only_with_a_selection(win, tmp_path: Path):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    vw = _open(win, tmp_path)

    def taken() -> bool:
        e = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
        e.ignore()
        QApplication.sendEvent(vw, e)
        return e.isAccepted()

    assert not taken()
    _place_rect(win, vw)
    assert taken()


def test_copy_paste_and_order(win, tmp_path: Path):
    vw = _open(win, tmp_path)
    _place_rect(win, vw)
    vw.shapes.copy()
    assert vw.shapes.paste()
    a, b = next(iter(vw.ink_marks().values()))
    assert b.box[0] == pytest.approx(a.box[0] + 0.02)
    vw.shapes.reorder(front=False)
    assert next(iter(vw.ink_marks().values()))[0] == b


def test_eraser_leaves_shapes(win, tmp_path: Path):
    vw = _open(win, tmp_path)
    _place_rect(win, vw)
    vw.set_tool("eraser")
    _drag(vw.right, (0.2, 0.3), (0.3, 0.3))
    assert vw.ink_count() == 1


@needs_font
def test_text_box_typing(win, tmp_path: Path):
    vw = _open(win, tmp_path)
    vw.start_place("text")
    _drag(vw.right, (0.1, 0.1), (0.7, 0.14))
    assert vw.shapes.editing and vw.ink_count() == 0
    vw.shapes.editor.setPlainText("配布資料\n2 行目")
    vw.finish_editing()
    sh = _only(vw)
    assert sh.text == "配布資料\n2 行目" and sh.is_textbox and sh.box[3] - sh.box[1] > 0.02
    QTest.mouseDClick(vw.right, Qt.MouseButton.LeftButton, pos=_pt(vw.right, 0.3, 0.12))
    assert vw.shapes.editing
    vw.shapes.editor.setPlainText("")                        # 空にした「文字」枠は消える
    vw.finish_editing()
    assert vw.ink_count() == 0
    vw.start_place("text")
    _drag(vw.right, (0.1, 0.5), (0.7, 0.54))
    vw.finish_editing()                                      # 何も打たなければ残らない
    assert vw.ink_count() == 0


def test_image_insert_keeps_ratio(win, tmp_path: Path, monkeypatch):
    src = tmp_path / "写真.png"
    Image.new("RGB", (400, 200), BLUE).save(src)
    win.open_pdf(make_blank_pdf(tmp_path / "r.pdf", pages=1))
    win.show()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(src), ""))
    win.insert_image_dialog()
    vw = win.viewer
    assert wait_until(lambda: vw.ink_count() == 1)
    sh = _only(vw)
    r = vw.right.image_rect()
    w, h = (sh.box[2] - sh.box[0]) * r.width(), (sh.box[3] - sh.box[1]) * r.height()
    assert w / h == pytest.approx(2.0, rel=0.02)


def test_save_button_includes_marks(win, tmp_path: Path, monkeypatch):
    vw = _open(win, tmp_path)
    _place_rect(win, vw)
    vw.shapes.apply_style(fill=RED)
    out = tmp_path / "保存.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    win.save_dialog()
    assert wait_until(lambda: out.exists() and not win._saving)
    assert not vw.ink_dirty and not win.has_unsaved()
    with PdfDocument(out) as doc:
        img = doc.render_page(0, dpi=72)
    assert _near(img.getpixel((round(img.width * 0.35), round(img.height * 0.3))), RED)


def test_marks_follow_document_tabs(win, tmp_path: Path):
    vw = _open(win, tmp_path)
    _place_rect(win, vw)
    win.open_tab(make_blank_pdf(tmp_path / "別.pdf", pages=1))
    assert vw.ink_count() == 0 and vw.shapes.selected() is None
    win.doc_tabs.setCurrentIndex(0)
    assert vw.ink_count() == 1
