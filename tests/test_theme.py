"""配色（ダーク／ライト）と、右上のオプションのテスト。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from pdftool.ui import theme, titlebar
from pdftool.ui.main_window import MainWindow
from pdftool.ui.ribbon import SETTINGS_KEY, load_layout


@pytest.fixture(autouse=True)
def restore_theme():
    yield
    app = QApplication.instance()
    if app is not None:
        theme.set_mode(app, theme.DARK)
        app.setStyleSheet("")
        app.setPalette(app.style().standardPalette())


@pytest.mark.parametrize("mode", [theme.DARK, theme.LIGHT])
def test_stylesheet_has_no_unfilled_names(app, mode):
    assert "$" not in theme.build_qss(mode)


def test_default_is_dark_and_choice_is_saved(win: MainWindow):
    assert theme.saved_mode(win.settings) == theme.DARK
    win.set_theme_mode(theme.LIGHT)
    assert theme.saved_mode(win.settings) == theme.LIGHT and theme.mode() == theme.LIGHT
    win.set_theme_mode(theme.DARK)
    assert theme.saved_mode(win.settings) == theme.DARK


def test_options_button_holds_settings(win: MainWindow):
    menu = win.options_btn.menu()
    assert [a.text() for a in menu.actions() if a.text()] == [
        "配色", "サムネイルの大きさ", "文書タブの位置", "リボンを折りたたむ", "リボンの編集…"]
    subs = {a.text(): a.menu() for a in menu.actions() if a.menu()}
    next(a for a in subs["文書タブの位置"].actions() if a.text() == "左").trigger()
    assert win.settings.value("doc_tab_position") == "left"
    next(a for a in subs["配色"].actions() if a.text() == "ライト").trigger()
    assert theme.mode() == theme.LIGHT
    assert win.options_btn.isVisibleTo(win.ribbon)      # 並びを組み直しても歯車は残る


def test_saved_layout_moves_settings_into_options(win: MainWindow, tmp_path):
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    old = {"quick": ["save", "|", "viewer", "|", "thumb_size", "tab_position", "|", "ribbon_customize"],
           "tabs": [{"title": "書き足し", "groups": [{"title": "追加", "items": ["ink"]}]}]}
    settings.setValue(SETTINGS_KEY, json.dumps(old, ensure_ascii=False))
    settings.setValue("ribbon_layout_rev", 3)
    lay = load_layout(settings, set(win.commands.ids()))
    assert lay["quick"] == ["save", "|", "viewer", "history"]        # 「履歴」は足される
    assert lay["tabs"][0]["groups"] == old["tabs"][0]["groups"]      # 利用者が外した「挿入」は戻さない


def test_colorref_is_bgr():
    assert titlebar.colorref("#112233") == 0x332211
