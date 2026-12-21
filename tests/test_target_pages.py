"""対象ページの選び方（全ページ／選択ページ／範囲指定）・全解除・上部固定のテスト。"""

from __future__ import annotations

from pathlib import Path

from conftest import make_blank_pdf
from pdftool.ui.main_window import MainWindow


def _open(win: MainWindow, tmp_path: Path, pages: int = 8):
    win.open_pdf(make_blank_pdf(tmp_path / "t.pdf", pages=pages))
    win.tabs.setCurrentWidget(win.page_edit)
    return win.page_edit.target_box


def test_select_none_button_and_action(win: MainWindow, tmp_path: Path):
    box = _open(win, tmp_path)
    win.select_all()
    assert win.view.selected_rows() == list(range(8))
    assert box.select_none_btn.isEnabled()
    box.select_none_btn.click()
    assert win.view.selected_rows() == []
    assert not box.select_none_btn.isEnabled()
    win.act_select_all.trigger()
    assert len(win.view.selected_rows()) == 8
    win.act_select_none.trigger()
    assert win.view.selected_rows() == []


def test_mode_follows_selection(win: MainWindow, tmp_path: Path):
    box = _open(win, tmp_path)
    assert box.mode == "all" and "全 8 ページ" in box.describe()
    win.view.select_rows([1, 2])
    assert box.mode == "selected" and "2 ページ" in box.describe()
    win.select_none()
    assert box.mode == "all"


def test_spec_mode_selects_thumbnails(win: MainWindow, tmp_path: Path):
    box = _open(win, tmp_path)
    box.combo.setCurrentIndex(box.combo.findData("spec"))
    assert box.spec_edit.isEnabled()
    box.spec_edit.setText("1-3,6")
    assert win.view.selected_rows() == [0, 1, 2, 5]
    assert box.mode == "spec"                               # 入力中は選択に引きずられて戻らない
    box.spec_edit.setText("1-99")
    assert win.view.selected_rows() == [0, 1, 2, 5]         # 誤りのときは選択を変えない
    assert box.label.text() and "対象" not in box.label.text()
    box.combo.setCurrentIndex(box.combo.findData("all"))
    assert win.view.selected_rows() == []


def test_edit_operations_follow_spec_target(win: MainWindow, tmp_path: Path):
    box = _open(win, tmp_path)
    box.combo.setCurrentIndex(box.combo.findData("spec"))
    box.spec_edit.setText("2,4")
    win._delete()
    assert len(win.page_list) == 6


def test_finish_uses_selected_pages_only(win: MainWindow, tmp_path: Path):
    _open(win, tmp_path)
    finish = win.finish_panel
    assert len(finish.target_refs()) == 8 and "全 8 ページ" in finish.target_label.text()
    win.view.select_rows([0, 3])
    assert [r.source_index for r in finish.target_refs()] == [0, 3]
    assert "選んだ 2 ページ" in finish.target_label.text()
    win.act_viewer.setChecked(True)                          # ビューア中は選択＝見ているページなので全ページ
    assert len(finish.target_refs()) == 8


def test_save_buttons_are_fixed_above_scroll_area(win: MainWindow, tmp_path: Path):
    from PySide6.QtWidgets import QScrollArea

    _open(win, tmp_path)
    pe, finish = win.page_edit, win.finish_panel
    area = pe.findChild(QScrollArea)
    for b in (finish.preview_btn, finish.run_btn, finish.cancel_btn):
        assert pe.isAncestorOf(b) and not area.isAncestorOf(b)
