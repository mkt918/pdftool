"""ドロップ時の選択ダイアログ（別タブ／頭／該当場所／後ろ／キャンセル）のテスト。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from conftest import make_blank_pdf
from pdftool.ui.drop_dialog import DropChoice, DropChoiceDialog, describe_position
from pdftool.ui.main_window import MainWindow
from test_ui_smoke import _center, _url_drop


def _setup(win: MainWindow, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "a.pdf", pages=3)
    b = make_blank_pdf(tmp_path / "b.pdf", pages=2)
    win.open_pdf(a)
    win.show()
    QApplication.processEvents()
    return a, b


def _names(win: MainWindow) -> list[str]:
    return [r.source_path.name for r in win.page_list.pages]


def _choose(win: MainWindow, choice, asked: list | None = None):
    def fake(n, at):
        if asked is not None:
            asked.append((n, at))
        return choice
    win._ask_drop_choice = fake


def test_choice_new_tab(win: MainWindow, tmp_path: Path):
    a, b = _setup(win, tmp_path)
    _choose(win, DropChoice.NEW_TAB)
    _url_drop(win.view, [b], _center(win.view, 1))
    assert [s.display_name() for s in win.sessions] == ["a.pdf", "b.pdf"]
    win.doc_tabs.setCurrentIndex(0)
    assert _names(win) == ["a.pdf"] * 3                    # a は結合されていない


def test_choice_head_at_tail(win: MainWindow, tmp_path: Path):
    a, b = _setup(win, tmp_path)
    asked: list = []
    _choose(win, DropChoice.HEAD, asked)
    _url_drop(win.view, [b], _center(win.view, 2))
    assert _names(win) == ["b.pdf"] * 2 + ["a.pdf"] * 3
    assert asked == [(1, asked[0][1])] and asked[0][1] is not None
    win.model.undo()
    _choose(win, DropChoice.TAIL)
    _url_drop(win.view, [b], _center(win.view, 0))
    assert _names(win) == ["a.pdf"] * 3 + ["b.pdf"] * 2
    win.model.undo()
    _choose(win, DropChoice.AT)
    from PySide6.QtCore import QPoint
    r1 = win.view.visualRect(win.view.model().index(1))
    _url_drop(win.view, [b], QPoint(r1.left() + 2, r1.center().y()))     # 2 ページ目の左半分 → その前
    assert _names(win) == ["a.pdf", "b.pdf", "b.pdf", "a.pdf", "a.pdf"]


def test_choice_cancel_changes_nothing(win: MainWindow, tmp_path: Path):
    a, b = _setup(win, tmp_path)
    _choose(win, None)
    _url_drop(win.view, [b], _center(win.view, 1))
    assert len(win.sessions) == 1 and _names(win) == ["a.pdf"] * 3
    assert not win.page_list.is_modified


def test_no_document_opens_without_asking(win: MainWindow, tmp_path: Path):
    b = make_blank_pdf(tmp_path / "b.pdf", pages=2)
    win._ask_drop_choice = lambda *_: (_ for _ in ()).throw(AssertionError("聞いてはいけない"))
    from PySide6.QtCore import QPoint
    _url_drop(win.view, [b], QPoint(10, 10))
    assert [s.display_name() for s in win.sessions] == ["b.pdf"]


def test_dialog_buttons_and_default(win: MainWindow):
    dlg = DropChoiceDialog(2, 3, 10, win)
    assert dlg.new_tab_btn.isDefault() and dlg.at_btn.isEnabled()
    labels = [b.text() for b in (dlg.new_tab_btn, dlg.head_btn, dlg.at_btn, dlg.tail_btn, dlg.cancel_btn)]
    assert labels[0].startswith("別タブ") and labels[1].startswith("頭") and labels[4] == "キャンセル"
    dlg.at_btn.click()
    assert dlg.choice is DropChoice.AT
    assert not DropChoiceDialog(1, None, 10, win).at_btn.isEnabled()      # 一覧の外では「該当場所」は選べない


def test_describe_position():
    assert describe_position(0, 5) == "1 ページ目の前"
    assert "後ろ" in describe_position(5, 5)
    assert "挿入できません" in describe_position(None, 5)
