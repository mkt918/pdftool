"""元に戻す／やり直し: ページ編集・書き込み・墨消しの範囲指定を、した順に 1 本の履歴で戻す。"""

from __future__ import annotations

from pathlib import Path

from conftest import make_blank_pdf
from pdftool.core.ink import PEN, Stroke
from pdftool.ui.main_window import MainWindow


def _open(win: MainWindow, tmp_path: Path, pages: int = 4):
    win.open_pdf(make_blank_pdf(tmp_path / "h.pdf", pages=pages))


def _draw(win: MainWindow, row: int = 0):
    """ビューアに 1 本書く（画面操作の代わりに、書き込みの確定と同じ経路を呼ぶ）。"""
    ref = win.page_list.pages[row]

    class V:        # _PageView の代わり
        pass

    v = V()
    v.ref = ref
    win.viewer._on_stroke_done(v, Stroke(PEN, (0, 0, 0), 0.01, ((0.1, 0.1), (0.3, 0.3))))


def test_pages_and_ink_undo_in_reverse_order(win: MainWindow, tmp_path: Path):
    _open(win, tmp_path)
    assert not win.act_undo.isEnabled()
    win.model.remove_pages([0])                       # ① ページ編集
    _draw(win)                                        # ② 書き込み
    assert win.act_undo.isEnabled() and win.sessions_current.undo_kinds == ["pages", "ink"]
    assert win.undo() and win.viewer.ink_count() == 0 and len(win.page_list) == 3     # ② が戻る
    assert win.undo() and len(win.page_list) == 4                                       # ① が戻る
    assert not win.act_undo.isEnabled() and win.act_redo.isEnabled()
    assert win.redo() and len(win.page_list) == 3
    assert win.redo() and win.viewer.ink_count() == 1
    assert not win.act_redo.isEnabled()


def test_new_edit_clears_redo(win: MainWindow, tmp_path: Path):
    _open(win, tmp_path)
    win.model.remove_pages([0])
    win.undo()
    assert win.act_redo.isEnabled()
    win.model.rotate_pages([1], 90)
    assert not win.act_redo.isEnabled()


def test_viewer_own_undo_does_not_double_undo(win: MainWindow, tmp_path: Path):
    _open(win, tmp_path)
    win.model.remove_pages([0])
    _draw(win)
    win.viewer.undo_ink()                             # ビューアの「1つ戻す」
    assert win.sessions_current.undo_kinds == ["pages"]
    assert win.undo() and len(win.page_list) == 4     # 次の「元に戻す」はページ編集を戻す
    assert win.redo() and len(win.page_list) == 3
    assert win.redo() and win.viewer.ink_count() == 1  # 書き込みの分も、同じ「やり直し」で戻る


def test_marks_edit_is_in_history(win: MainWindow, tmp_path: Path):
    _open(win, tmp_path)
    fp = win.finish_panel
    ref = win.page_list.pages[0]
    old = dict(fp._marks)
    fp._marks_undo.append(old)
    fp._marks = {ref: ((0.1, 0.1, 0.4, 0.4),)}
    fp.marks_edited.emit()
    assert win.sessions_current.undo_kinds == ["marks"]
    assert win.undo() and fp._marks == {}
    assert win.redo() and ref in fp._marks


def test_history_is_per_tab(win: MainWindow, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "a.pdf", pages=3)
    b = make_blank_pdf(tmp_path / "b.pdf", pages=3)
    win.open_tab(a)
    win.model.remove_pages([0])
    win.open_tab(b)
    assert not win.act_undo.isEnabled()               # b にはまだ戻せるものが無い
    win.doc_tabs.setCurrentIndex(0)
    assert win.act_undo.isEnabled() and "ページの編集" in win.act_undo.toolTip()
    assert win.undo() and len(win.page_list) == 3
