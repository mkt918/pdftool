"""リボン・命令台帳・リボンの編集のテスト。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QSettings

from conftest import make_blank_pdf
from pdftool.ui.main_window import MainWindow
from pdftool.ui.ribbon import DEFAULT_LAYOUT, SETTINGS_KEY, default_layout, load_layout, sanitize_layout
from pdftool.ui.ribbon_editor import RibbonEditorDialog


def test_default_layout_uses_only_registered_commands(win: MainWindow):
    known = set(win.commands.ids())
    used = {i for t in DEFAULT_LAYOUT["tabs"] for g in t["groups"] for i in g["items"]} | set(DEFAULT_LAYOUT["quick"])
    assert used <= known, used - known


def test_ribbon_shows_tabs_and_buttons(win: MainWindow):
    assert win.ribbon.tab_titles() == ["ホーム", "ページ編集", "書き足し", "書き出し", "表示", "マイタブ"]
    assert {"open", "save", "rot_l", "select_none"} <= set(win.ribbon.button_ids(0))
    assert win.ribbon.quick_ids() == ["save", "undo", "redo"]


def test_ribbon_buttons_follow_document_state(win: MainWindow, tmp_path: Path):
    assert not win.act_rot_l.isEnabled() and not win.commands.get("finish_save").action.isEnabled()
    win.open_pdf(make_blank_pdf(tmp_path / "r.pdf", pages=3))
    assert win.act_rot_l.isEnabled() and win.commands.get("finish_save").action.isEnabled()
    assert win.act_save.isEnabled()


def test_ribbon_buttons_run_commands(win: MainWindow, tmp_path: Path):
    win.open_pdf(make_blank_pdf(tmp_path / "r.pdf", pages=3))
    win.commands.get("select_all").action.trigger()
    assert len(win.view.selected_rows()) == 3
    win.commands.get("select_none").action.trigger()
    assert win.view.selected_rows() == []
    win.commands.get("stamp_number").action.trigger()
    assert win.finish_panel.num_box.isChecked() and win.tabs.currentWidget() is win.page_edit
    win.commands.get("panel_compress").action.trigger()
    assert win.tabs.currentWidget() is win.tabs.widget(1)


def test_ribbon_collapse_and_persist(win: MainWindow):
    win.ribbon.set_collapsed(True)
    assert win.ribbon.pages.isHidden() and win.settings.value("ribbon_collapsed") == "true"
    win.ribbon.set_collapsed(False)
    assert not win.ribbon.pages.isHidden()


def test_widget_commands_live_in_the_ribbon(win: MainWindow):
    assert win.ribbon.isAncestorOf(win.size_combo) and win.ribbon.isAncestorOf(win.tab_pos_combo)
    assert win.act_side.isCheckable()


def test_sanitize_drops_unknown_and_broken():
    known = {"open", "save"}
    lay = sanitize_layout({"quick": ["open", "gone"], "tabs": [
        {"title": "A", "groups": [{"title": "g", "items": ["save", "gone", 3]}]}, {"bad": 1}]}, known)
    assert lay == {"quick": ["open"], "tabs": [{"title": "A", "groups": [{"title": "g", "items": ["save"]}]}]}
    assert sanitize_layout({"tabs": []}, known) is None
    assert sanitize_layout("x", known) is None


def test_load_layout_recovers_from_broken_settings(tmp_path: Path, win: MainWindow):
    st = win.settings
    known = set(win.commands.ids())
    st.setValue(SETTINGS_KEY, "{broken json")
    assert load_layout(st, known)["tabs"][0]["title"] == "ホーム"
    st.setValue(SETTINGS_KEY, json.dumps({"tabs": [{"title": "X", "groups": []}]}))
    assert load_layout(st, known)["tabs"][0]["title"] == "X"


def test_editor_add_move_remove_rename_and_apply(win: MainWindow):
    dlg = RibbonEditorDialog(win.commands, win.ribbon.layout_data, win)
    dlg.select_node(dlg.find_node("group", "マイグループ"))
    assert dlg.add_command("rot_l") and dlg.add_command("rot_r")
    dlg.move_selected(-1)                                   # 右回転を左回転の前へ
    dlg.select_node(dlg.find_node("group", "マイグループ"))
    dlg.rename_selected("よく使う")
    dlg.select_node(dlg.find_node("quick", "クイックアクセス"))
    dlg.add_command("select_none")
    dlg.add_tab("練習")
    lay = dlg.result_layout()
    mine = next(t for t in lay["tabs"] if t["title"] == "マイタブ")
    assert mine["groups"][0] == {"title": "よく使う", "items": ["rot_r", "rot_l"]}
    assert lay["quick"][-1] == "select_none" and lay["tabs"][-1]["title"] == "練習"
    win.apply_ribbon_layout(lay)
    assert win.ribbon.tab_titles()[-1] == "練習"
    assert win.ribbon.button_ids(win.ribbon.tab_titles().index("マイタブ")) == ["rot_r", "rot_l"]
    assert win.ribbon.quick_ids()[-1] == "select_none"
    # 保存され、次の起動で読み直される
    assert load_layout(win.settings, set(win.commands.ids())) == lay


def test_editor_remove_and_reset(win: MainWindow):
    dlg = RibbonEditorDialog(win.commands, win.ribbon.layout_data, win)
    dlg.select_node(dlg.find_node("tab", "書き出し"))
    dlg.remove_selected()
    assert "書き出し" not in [t["title"] for t in dlg.result_layout()["tabs"]]
    dlg.reset_to_default()
    assert dlg.result_layout() == sanitize_layout(default_layout(), set(win.commands.ids()))
    win.apply_ribbon_layout(None)
    assert win.ribbon.tab_titles() == ["ホーム", "ページ編集", "書き足し", "書き出し", "表示", "マイタブ"]
    assert win.settings.value(SETTINGS_KEY, "") == ""


def test_editor_cannot_remove_quick_access_node(win: MainWindow):
    dlg = RibbonEditorDialog(win.commands, win.ribbon.layout_data, win)
    dlg.select_node(dlg.find_node("quick", "クイックアクセス"))
    dlg.remove_selected()
    assert dlg.find_node("quick", "クイックアクセス") is not None
