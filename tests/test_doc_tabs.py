"""文書タブ（複数 PDF の同時オープン）のテスト。offscreen。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QTabBar

from conftest import make_blank_pdf
from pdftool.ui.main_window import MainWindow


def _open_two(win: MainWindow, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "a.pdf", pages=3)
    b = make_blank_pdf(tmp_path / "b.pdf", pages=5)
    assert win.open_tab(a) and win.open_tab(b)
    return a, b


def test_open_tab_adds_tabs_and_switches(win: MainWindow, tmp_path: Path):
    _open_two(win, tmp_path)
    assert win.doc_tabs.count() == 2 and win.doc_tabs.isHidden() is False
    assert len(win.page_list) == 5                       # 最後に開いた b が表示される
    win.doc_tabs.setCurrentIndex(0)
    assert len(win.page_list) == 3
    assert win.page_list.pages[0].source_path.name == "a.pdf"


def test_tabs_keep_edits_selection_separate(win: MainWindow, tmp_path: Path):
    _open_two(win, tmp_path)
    win.doc_tabs.setCurrentIndex(0)
    win.view.select_rows([1])
    win.model.remove_pages([1])
    assert len(win.page_list) == 2 and win.page_list.is_modified
    win.doc_tabs.setCurrentIndex(1)
    assert len(win.page_list) == 5 and not win.page_list.is_modified
    win.view.select_rows([0, 2])
    win.doc_tabs.setCurrentIndex(0)
    assert len(win.page_list) == 2
    assert win.page_list.can_undo                          # a の履歴は a のもの
    win.doc_tabs.setCurrentIndex(1)
    assert win.view.selected_rows() == [0, 2]              # b の選択が戻る
    assert not win.page_list.can_undo


def test_unsaved_is_per_tab_and_close_asks(win: MainWindow, tmp_path: Path, monkeypatch):
    _open_two(win, tmp_path)
    win.doc_tabs.setCurrentIndex(0)
    win.model.remove_pages([0])
    win.doc_tabs.setCurrentIndex(1)
    assert win.has_unsaved()                               # 別タブの未保存も数える
    assert "●" in win.doc_tabs.tabText(0) and "●" not in win.doc_tabs.tabText(1)
    asked: list[str] = []
    monkeypatch.setattr(win, "_confirm_discard", lambda action="閉じる": asked.append(action) or False)
    assert win.close_tab(0) is False and win.doc_tabs.count() == 2 and asked == ["閉じる"]
    assert win.close_tab(1) is True and win.doc_tabs.count() == 1     # 未保存でない b は聞かずに閉じる
    assert len(win.page_list) == 2                         # 残った a が表示される


def test_close_last_tab_clears_window(win: MainWindow, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "a.pdf", pages=2)
    win.open_tab(a)
    assert win.close_tab(0)
    assert win.page_list is None and win.doc_tabs.count() == 0 and win.doc_tabs.isHidden()


def test_ink_is_separate_per_tab(win: MainWindow, tmp_path: Path):
    _open_two(win, tmp_path)
    win.doc_tabs.setCurrentIndex(0)
    ref = win.page_list.pages[0]
    from pdftool.core.ink import PEN, Stroke
    win.viewer._strokes.setdefault(ref, []).append(Stroke(PEN, (0, 0, 0), 0.01, ((0.1, 0.1), (0.2, 0.2))))
    win.viewer.ink_dirty = True
    assert win.viewer.ink_count() == 1
    win.doc_tabs.setCurrentIndex(1)
    assert win.viewer.ink_count() == 0
    win.doc_tabs.setCurrentIndex(0)
    assert win.viewer.ink_count() == 1 and win.viewer.ink_dirty


def test_tab_position_setting(win: MainWindow, tmp_path: Path):
    win.set_doc_tab_position("left")
    assert win.doc_tabs.shape() == QTabBar.Shape.RoundedWest
    assert win.settings.value("doc_tab_position") == "left"
    assert win.tab_pos_combo.currentData() == "left"
    win.set_doc_tab_position("top")
    assert win.doc_tabs.shape() == QTabBar.Shape.RoundedNorth


def test_open_files_opens_each_in_own_tab(win: MainWindow, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "a.pdf", pages=1)
    b = make_blank_pdf(tmp_path / "b.pdf", pages=1)
    win.open_files([a, b])
    assert [s.display_name() for s in win.sessions] == ["a.pdf", "b.pdf"]
