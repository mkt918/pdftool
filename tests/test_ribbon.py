"""リボン・命令台帳・リボンの編集のテスト。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QSettings

from conftest import make_blank_pdf
from pdftool.ui.main_window import MainWindow
from pdftool.ui.ribbon import DEFAULT_LAYOUT, SETTINGS_KEY, default_layout, load_layout, sanitize_layout, save_layout
from pdftool.ui.ribbon_editor import RibbonEditorDialog


def test_default_layout_uses_only_registered_commands(win: MainWindow):
    known = set(win.commands.ids())
    used = {i for t in DEFAULT_LAYOUT["tabs"] for g in t["groups"] for i in g["items"]} | set(DEFAULT_LAYOUT["quick"])
    assert used - {"|"} <= known, used - known


def test_ribbon_shows_tabs_and_buttons(win: MainWindow):
    assert win.ribbon.tab_titles() == ["ホーム", "ページ編集", "書き足し", "マイタブ"]
    assert {"open", "save", "rot_l", "select_none", "panel_export", "panel_compress", "panel_batch"} <= set(win.ribbon.button_ids(0))
    assert win.ribbon.quick_ids() == ["save", "undo", "redo", "viewer", "history"]
    assert "表示" not in win.ribbon.tab_titles()                 # 表示まわりは上の常時表示の行にある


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
    # 設定の部品は右上のオプションへ。命令としては残るので「リボンの編集」で並べ直せる
    assert {"thumb_size", "tab_position"} <= set(win.commands.ids())
    assert not win.ribbon.isAncestorOf(win.size_combo)
    win.apply_ribbon_layout({"quick": ["thumb_size"], "tabs": default_layout()["tabs"]})
    assert win.ribbon.isAncestorOf(win.size_combo)
    assert "side" not in win.commands.ids()          # 「パネルを表示」ボタンは置かない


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
    dlg.select_node(dlg.find_node("group", "お気に入り項目"))
    assert dlg.add_command("rot_l") and dlg.add_command("rot_r")
    dlg.move_selected(-1)                                   # 右回転を左回転の前へ
    dlg.select_node(dlg.find_node("group", "お気に入り項目"))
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
    dlg.select_node(dlg.find_node("tab", "ページ編集"))
    dlg.remove_selected()
    assert "ページ編集" not in [t["title"] for t in dlg.result_layout()["tabs"]]
    dlg.reset_to_default()
    assert dlg.result_layout() == sanitize_layout(default_layout(), set(win.commands.ids()))
    win.apply_ribbon_layout(None)
    assert win.ribbon.tab_titles() == ["ホーム", "ページ編集", "書き足し", "マイタブ"]
    assert win.settings.value(SETTINGS_KEY, "") == ""


def test_editor_cannot_remove_quick_access_node(win: MainWindow):
    dlg = RibbonEditorDialog(win.commands, win.ribbon.layout_data, win)
    dlg.select_node(dlg.find_node("quick", "クイックアクセス"))
    dlg.remove_selected()
    assert dlg.find_node("quick", "クイックアクセス") is not None


def test_every_default_command_has_an_icon(win: MainWindow):
    from pdftool.ui.icons import icon_for

    ids = {i for t in DEFAULT_LAYOUT["tabs"] for g in t["groups"] for i in g["items"]} | set(DEFAULT_LAYOUT["quick"])
    for cid in ids:
        cmd = win.commands.get(cid)
        if cmd is None or cmd.is_widget:
            continue
        assert not icon_for(cid).isNull(), cid
        assert not icon_for(cid).pixmap(32, 32).toImage().isNull()


def test_separator_survives_editing(win: MainWindow):
    dlg = RibbonEditorDialog(win.commands, win.ribbon.layout_data, win)
    assert dlg.result_layout()["quick"] == DEFAULT_LAYOUT["quick"]


def test_old_v1_layout_is_ignored(win: MainWindow):
    win.settings.setValue("ribbon_layout_v1", json.dumps({"tabs": [{"title": "旧", "groups": []}]}))
    assert load_layout(win.settings, set(win.commands.ids()))["tabs"][0]["title"] == "ホーム"


def test_side_panel_is_hidden_until_a_ribbon_item_opens_it(win: MainWindow, tmp_path: Path):
    from pdftool.ui.main_window import MainWindow as MW

    fresh = MW()                                              # 本番どおりの起動直後
    assert not fresh.act_side.isChecked() and fresh.side_panel.isHidden()
    fresh.thumb_worker.stop()
    win.act_side.setChecked(False)
    assert not win.tabs.isVisible()
    win.open_pdf(make_blank_pdf(tmp_path / "p.pdf", pages=2))
    assert not win.tabs.isVisible()                          # 文書を開いただけでは出ない
    win.commands.get("panel_export").action.trigger()
    assert win.tabs.isVisible() and win.tabs.currentWidget() is win.tabs.widget(0)
    win.commands.get("stamp_number").action.trigger()
    assert win.tabs.isVisible() and win.tabs.currentWidget() is win.page_edit


def test_right_panel_has_no_tab_headings_and_shows_only_the_chosen_item(win: MainWindow, tmp_path: Path):
    from PySide6.QtWidgets import QToolButton

    win.open_pdf(make_blank_pdf(tmp_path / "s.pdf", pages=3))
    win.show()
    assert win.tabs.tabBar().isHidden()
    win.commands.get("stamp_watermark").action.trigger()
    pe, fi = win.page_edit, win.finish_panel
    assert win.side_title.text() == "透かし" and fi.wm_box.isChecked()
    assert fi.wm_box.isVisible() and not fi.num_box.isVisible() and not fi.rd_box.isVisible()
    assert not win.pageops_panel.insert_box.isVisible()            # ページ編集の項目は出ない
    assert pe.save_bar.isVisible()                                 # 書き足し系は保存のボタンが要る
    win.commands.get("trim").action.trigger()
    assert win.side_title.text() == "余白のトリミング"
    assert win.pageops_panel.trim_group.isVisible() and not win.pageops_panel.blank_group.isVisible()
    assert not fi.wm_box.isVisible() and not pe.save_bar.isVisible()
    win.commands.get("panel_pageedit").action.trigger()
    assert win.pageops_panel.insert_box.isVisible() and win.pageops_panel.trim_group.isVisible()
    win.commands.get("panel_batch").action.trigger()
    assert win.tabs.currentWidget() is win.tabs.widget(3) and win.side_title.text() == "バッチ処理"
    win.side_close_btn.click()
    assert not win.side_panel.isVisible() and not win.act_side.isChecked()
    assert isinstance(win.side_close_btn, QToolButton)


def test_saved_layout_is_upgraded_once(win: MainWindow):
    """v0.7 までに編集して保存した並びにも、書き出しの移動と「挿入」を一度だけ反映する。"""
    known = set(win.commands.ids())
    old = {"quick": ["save"], "tabs": [
        {"title": "ホーム", "groups": [{"title": "ファイル", "items": ["open"]}]},
        {"title": "書き足し", "groups": [{"title": "追加する", "items": ["stamp_number"]}]},
        {"title": "書き出し", "groups": [{"title": "画像", "items": ["panel_export"]},
                                       {"title": "軽くする", "items": ["panel_compress"]}]},
        {"title": "マイタブ", "groups": [{"title": "お気に入り項目", "items": ["rot_l"]}]},
    ]}
    win.settings.setValue(SETTINGS_KEY, json.dumps(old, ensure_ascii=False))
    win.settings.remove("ribbon_layout_rev")
    lay = load_layout(win.settings, known)
    assert [t["title"] for t in lay["tabs"]] == ["ホーム", "書き足し", "マイタブ"]
    assert lay["tabs"][0]["groups"][-1] == {"title": "書き出し", "items": ["panel_export", "panel_compress"]}
    assert lay["tabs"][1]["groups"][0]["items"] == ["ins_text", "ins_shape", "ins_image"]
    lay["tabs"][1]["groups"].pop(0)                      # 利用者が「挿入」を外したら、次は足し直さない
    save_layout(win.settings, lay)
    assert load_layout(win.settings, known) == lay


def test_window_min_width_fits_ribbon(win):
    """リボンの全ボタンが収まる幅より窓を狭くできない（狭いとボタンの文字が「…」に切れたり重なる）。"""
    need = max(win.ribbon.pages.widget(i).minimumSizeHint().width() for i in range(win.ribbon.pages.count()))
    screen = win.screen().availableGeometry().width()
    assert win.minimumWidth() >= min(need, screen)
