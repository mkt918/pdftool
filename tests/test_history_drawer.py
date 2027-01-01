"""開いたファイルの履歴（utils/recent と、左から出るドロワー）。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from conftest import make_blank_pdf, wait_until
from pdftool.utils import recent


def test_add_moves_same_file_to_front_and_limits(tmp_path: Path):
    entries: list = []
    for i in range(recent.LIMIT + 5):
        entries = recent.add(entries, tmp_path / f"{i}.pdf", datetime(2026, 1, 1, 9, 0))
    assert len(entries) == recent.LIMIT
    again = recent.add(entries, tmp_path / "30.pdf", datetime(2026, 1, 2, 9, 0))
    assert [p.name for p, _ in again[:2]] == ["30.pdf", f"{recent.LIMIT + 4}.pdf"]
    assert len(again) == recent.LIMIT
    assert recent.loads(recent.dumps(again)) == again
    assert recent.loads("壊れた") == []


def _open_two(win, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "一.pdf", pages=2)
    b = make_blank_pdf(tmp_path / "二.pdf", pages=3)
    assert win.open_tab(a) and win.open_tab(b)
    return a, b


def _shown(win) -> bool:
    return win.history_drawer.isVisible()


def test_drawer_lists_newest_first_and_switches_to_open_tab(win, tmp_path: Path):
    a, b = _open_two(win, tmp_path)
    win._open_edit_viewer()                                      # リボンが出ている方のビューア
    quick = win.ribbon.quick_ids()
    assert quick[quick.index("viewer") + 1] == "history"         # リボンの「ビューア」の右
    win.act_history.trigger()
    d = win.history_drawer
    assert d.is_open and _shown(win)
    assert [d.list.item(i).text().split("\n")[0] for i in range(d.list.count())] == ["二.pdf", "一.pdf"]
    assert d.panel.width() == min(int(win.width() * 0.8), 360)
    assert wait_until(lambda: d.panel.x() == 0)                  # 左端から出きる
    assert d.panel.y() == win.ribbon.geometry().bottom() + 1     # リボンの下から
    d.list.setCurrentRow(1)
    QTest.keyClick(d.list, Qt.Key.Key_Return)                    # キーボードで開く
    assert not d.is_open
    assert win.doc_tabs.count() == 2                             # 開いているタブへ切り替えるだけ
    assert win.page_list.sources == [a]
    assert wait_until(lambda: not _shown(win))


def test_closed_tab_is_reopened_from_history(win, tmp_path: Path):
    a, b = _open_two(win, tmp_path)
    win.close_tab(0)
    win.show_history()
    d = win.history_drawer
    rect = d.list.visualItemRect(d.list.item(1))
    QTest.mouseClick(d.list.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert win.doc_tabs.count() == 2 and win.page_list.sources == [a]


def test_missing_file_stays_in_drawer(win, tmp_path: Path):
    a, _b = _open_two(win, tmp_path)
    win.close_tab(0)
    a.unlink()
    win.show_history()
    d = win.history_drawer
    assert "見つかりません" in d.list.item(1).text()
    d._choose(d.list.item(1))
    assert d.is_open and d.message.isVisible() and win.doc_tabs.count() == 1


def test_close_by_backdrop_button_escape_and_shortcuts_blocked(win, tmp_path: Path):
    _open_two(win, tmp_path)
    win.activateWindow()
    assert wait_until(win.isActiveWindow)
    d = win.history_drawer
    pages = len(win.page_list)
    win.view.select_rows([0])

    QTest.keyClick(win.view, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
    assert d.is_open
    for key in (Qt.Key.Key_Delete, Qt.Key.Key_Left):             # 後ろの画面には届かない
        QTest.keyClick(QApplication.focusWidget(), key)
    assert len(win.page_list) == pages and d.is_open

    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)   # Tab はパネル内で回る
    assert QApplication.focusWidget() is d.close_btn
    QTest.keyClick(d.close_btn, Qt.Key.Key_Tab)
    assert QApplication.focusWidget() is d.list

    QTest.keyClick(d.list, Qt.Key.Key_Escape)
    assert not d.is_open

    win.show_history()
    QTest.mouseClick(d, Qt.MouseButton.LeftButton, pos=QPoint(d.width() - 20, 200))
    assert not d.is_open

    win.show_history()
    d.close_btn.click()
    assert not d.is_open
    assert wait_until(lambda: not _shown(win))


def test_empty_history(win):
    win.show_history()
    d = win.history_drawer
    assert d.is_open and d.empty.isVisible() and not d.list.isVisible()
    QTest.keyClick(d.close_btn, Qt.Key.Key_Escape)
    assert not d.is_open
