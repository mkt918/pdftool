"""空の状態・続きから再開・知らせ（保存／削除の元に戻す）・圧縮前後の比較。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from conftest import make_blank_pdf, make_image_pdf, wait_until
from pdftool.ui.compare_dialog import CompareDialog
from pdftool.ui.main_window import SESSION_KEY, MainWindow


def test_empty_state_shows_recent_files(win, tmp_path: Path):
    assert win.empty_state.isVisible() and not win.empty_state.recent_buttons
    a = make_blank_pdf(tmp_path / "一.pdf", pages=2)
    assert win.open_tab(a)
    assert not win.empty_state.isVisible()
    assert win.close_tab()
    assert win.empty_state.isVisible()
    assert [b.text() for b in win.empty_state.recent_buttons] == ["一.pdf"]
    win.empty_state.recent_buttons[0].click()
    assert len(win.page_list) == 2 and not win.empty_state.isVisible()


def test_empty_state_hides_missing_files(win, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "消える.pdf")
    assert win.open_tab(a)
    a.rename(tmp_path / "別名.pdf")
    assert win.close_tab()
    assert not win.empty_state.recent_buttons


def test_delete_shows_toast_that_undoes(win, tmp_path: Path):
    assert win.open_tab(make_blank_pdf(tmp_path / "一.pdf", pages=4))
    win.view.select_rows([0, 1])
    win._delete()
    assert len(win.page_list) == 2
    assert win.toast.isVisible() and "2 ページを削除しました" in win.toast.label.text()
    win.toast.buttons[0].click()
    assert len(win.page_list) == 4 and not win.toast.isVisible()


def test_delete_toast_goes_away_after_another_edit(win, tmp_path: Path):
    assert win.open_tab(make_blank_pdf(tmp_path / "一.pdf", pages=4))
    win.view.select_rows([0])
    win._delete()
    win.view.select_rows([0])
    win._rotate(90)                        # このあと「元に戻す」を押すと回転が戻るので、知らせは消す
    assert not win.toast.isVisible()


def test_save_shows_toast_with_open_actions(win, tmp_path: Path, monkeypatch):
    assert win.open_tab(make_blank_pdf(tmp_path / "一.pdf", pages=2))
    out = tmp_path / "保存先.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    win.save_dialog()
    assert wait_until(lambda: win.toast.isVisible())
    assert "保存しました" in win.toast.label.text()
    assert [b.text() for b in win.toast.buttons] == ["開く", "フォルダを開く"]
    assert win.sessions_current.saved_path == out
    win.toast.buttons[0].click()
    assert win.doc_tabs.count() == 2 and win.current_source() == out


def _new_window() -> MainWindow:
    w = MainWindow()
    w._confirm_discard = lambda *_: True
    w.resize(1000, 700)
    w.show()
    return w


def _names(w) -> list[str]:
    return [s.display_name() for s in w.sessions]


def test_restore_reopens_tabs_and_active_one(win, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "一.pdf", pages=2)
    b = make_blank_pdf(tmp_path / "二.pdf", pages=3)
    c = make_blank_pdf(tmp_path / "三.pdf", pages=1)
    for p in (a, b, c):
        assert win.open_tab(p)
    win.doc_tabs.setCurrentIndex(1)
    win.save_state()
    c.unlink()                              # 無くなったファイルは飛ばす
    w = _new_window()
    try:
        w.restore_tabs()
        assert _names(w) == ["一.pdf", "二.pdf"]
        assert w.sessions_current.display_name() == "二.pdf"
    finally:
        w.close()


def test_restore_with_argument_file_shows_it(win, tmp_path: Path):
    a = make_blank_pdf(tmp_path / "一.pdf")
    b = make_blank_pdf(tmp_path / "二.pdf")
    assert win.open_tab(a) and win.open_tab(b)
    win.save_state()
    w = _new_window()
    try:
        w.restore_tabs([a])                 # 前回もあったファイルは、二重に開かない
        assert _names(w) == ["二.pdf", "一.pdf"]
        assert w.sessions_current.display_name() == "一.pdf"
    finally:
        w.close()


def test_restore_skips_password_files_and_bad_data(win, tmp_path: Path, encrypted_pdf: Path):
    win.settings.setValue(SESSION_KEY, json.dumps({"files": [str(encrypted_pdf)], "active": 0}))
    win.restore_tabs()                      # パスワードは聞かずに飛ばす
    assert not win.sessions
    win.settings.setValue(SESSION_KEY, "壊れた")
    win.restore_tabs()
    assert not win.sessions


def test_restore_images(win, tmp_path: Path):
    img = tmp_path / "写真.png"
    QImage(40, 60, QImage.Format.Format_RGB32).save(str(img))
    win.settings.setValue(SESSION_KEY, json.dumps({"files": [str(img)], "active": 0}))
    win.restore_tabs()
    assert wait_until(lambda: len(win.sessions) == 1)
    assert not win._restoring


def test_compare_dialog_split_and_pages(win, tmp_path: Path):
    requested = []

    def request(row, on_ready):
        requested.append(row)
        before, after = QImage(1600, 2400, QImage.Format.Format_RGB32), QImage(1600, 2400, QImage.Format.Format_RGB32)
        before.fill(Qt.GlobalColor.red)
        after.fill(Qt.GlobalColor.blue)
        on_ready((before, after))

    d = CompareDialog(3, request, "10 MB", "2 MB", parent=win)
    d.show()
    shot = d.view.grab().toImage()
    r = d.view.target_rect()
    y = r.center().y()
    assert shot.pixelColor(r.left() + 10, y) == Qt.GlobalColor.red
    assert shot.pixelColor(r.right() - 10, y) == Qt.GlobalColor.blue
    QTest.keyClick(d, Qt.Key.Key_Right)
    assert d.view.split == pytest.approx(0.55)
    QTest.mouseClick(d.view, Qt.MouseButton.LeftButton, pos=r.topLeft())
    assert d.view.split == pytest.approx(0.0, abs=0.01)
    d.zoom_btn.click()
    assert d.view.minimumWidth() == 1600
    d.resize(300, 500)                      # 画像より狭くても、拡大中は境目が見える位置へ送る
    d.view.set_split(0.9)
    QApplication.processEvents()            # スクロールできる範囲が決まるのを待つ
    QTest.keyClick(d, Qt.Key.Key_Right)
    assert d.area.horizontalScrollBar().value() > 0
    d.next_btn.click()
    assert requested == [0, 1] and d.page_label.text() == "2 / 3"
    d.close()


@pytest.mark.skipif(not (shutil.which("gs") or shutil.which("gswin64c")), reason="Ghostscript が無い")
def test_compress_then_compare(win, tmp_path: Path):
    src = make_image_pdf(tmp_path / "資料.pdf", pages=2)
    assert win.open_tab(src)
    win.gs_path = Path(shutil.which("gs") or shutil.which("gswin64c"))
    panel = next(p for p in win.panels if type(p).__name__ == "CompressPanel")
    panel.on_document_changed()
    panel.radio_preset.setChecked(True)
    panel._run()
    assert wait_until(lambda: panel.compare_btn.isVisibleTo(panel), timeout=60)
    panel._compare()
    dialog = win.findChild(CompareDialog)
    assert wait_until(lambda: dialog.view.after is not None, timeout=30)
    assert dialog.view.before.size() == dialog.view.after.size()
    dialog.close()
