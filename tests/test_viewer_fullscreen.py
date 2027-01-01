"""ビューアの全画面表示（UI を隠す・✕と鉛筆・端まで表示）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pdftool.ui.ink_tools import NONE, PEN

from test_viewer_ink import _open_viewer as _open_edit


def _open_viewer(win, tmp_path: Path, **kw):
    vw = _open_edit(win, tmp_path, **kw)
    win.act_viewer.setChecked(False)
    win.act_viewer.setChecked(True)                 # 「ビューア」ボタンと同じ入口は全画面
    return vw


def _wait_images(vw) -> None:
    for _ in range(200):
        if vw.right._image is not None and (vw.left._empty or vw.left._image is not None):
            return
        QTest.qWait(20)
    raise AssertionError("ページが描画されない")


def test_viewer_opens_fullscreen_and_hides_ui(win, tmp_path: Path):
    vw = _open_viewer(win, tmp_path, pages=4, spread=True)
    panel_hidden = not win.act_side.isChecked()
    assert vw.immersive and win.isFullScreen()
    for part in (win.ribbon, win.statusBar(), win.side_panel, win.doc_tabs, vw.tool_row):
        assert part.isHidden()
    assert not vw.close_float.isHidden() and not vw.pencil_float.isHidden() and vw.pen_panel.isHidden()

    vw.close_float.click()
    assert not win.act_viewer.isChecked() and not vw.immersive and not win.isFullScreen()
    for part in (win.ribbon, win.statusBar(), win.doc_tabs):
        assert not part.isHidden()
    assert win.side_panel.isHidden() == panel_hidden   # 右パネルは開く前の状態に戻る


def test_fullscreen_pages_touch_in_the_middle(win, tmp_path: Path):
    vw = _open_viewer(win, tmp_path, pages=4, spread=True)
    vw.step(1)
    _wait_images(vw)
    left = vw.left.image_rect().translated(vw.left.pos())
    right = vw.right.image_rect().translated(vw.right.pos())
    assert right.left() - (left.right() + 1) == 0
    assert left.height() == vw.stage.height() or left.width() == vw.left.width()


def test_pencil_opens_pen_panel_and_changes_color(win, tmp_path: Path):
    vw = _open_viewer(win, tmp_path)
    vw.pencil_float.click()
    assert vw.tool == PEN and not vw.pen_panel.isHidden() and vw.pencil_float.isChecked()
    swatches = [vw.float_ink.swatch_box.layout().itemAt(i).widget()
                for i in range(vw.float_ink.swatch_box.layout().count())]
    swatches[2].click()
    assert vw._ink.color[PEN].name() == swatches[2].color.name()
    vw.pencil_float.click()
    assert vw.tool == NONE and vw.pen_panel.isHidden()


def test_escape_drops_pen_then_closes(win, tmp_path: Path):
    vw = _open_viewer(win, tmp_path)
    vw.pencil_float.click()
    QTest.keyClick(vw, Qt.Key.Key_Escape)
    assert vw.tool == NONE and win.act_viewer.isChecked() and vw.pen_panel.isHidden()
    QTest.keyClick(vw, Qt.Key.Key_Escape)
    assert not win.act_viewer.isChecked() and not win.isFullScreen()


def test_double_click_thumbnail_opens_that_page(win, tmp_path: Path):
    _open_viewer(win, tmp_path, pages=4)
    win.act_viewer.setChecked(False)
    win.view.page_activated.emit(2)
    assert win.viewer.immersive and win.viewer.visible_rows() == [2]


def test_insert_opens_viewer_with_tools(win, tmp_path: Path):
    _open_viewer(win, tmp_path)
    win.act_viewer.setChecked(False)
    win._start_insert("rect")
    assert win.act_viewer.isChecked() and not win.viewer.immersive and not win.viewer.tool_row.isHidden()
    win.viewer.full_btn.click()
    assert win.viewer.immersive and win.ribbon.isHidden()


def test_history_drawer_stays_closed_in_fullscreen(win, tmp_path: Path):
    _open_viewer(win, tmp_path)
    win.show_history()
    assert not win.history_drawer.is_open
