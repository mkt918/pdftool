"""Office 風のリボン。上にクイックアクセス（常に見えるボタン）、その下にタブ、タブごとにグループ分けしたボタンを並べる。

並び（レイアウト）は JSON にできる辞書で持ち、ユーザーが編集できる（ui/ribbon_editor.py）:
    {"quick": ["save", "undo", "redo"],
     "tabs": [{"title": "ホーム", "groups": [{"title": "ファイル", "items": ["open", "save"]}, ...]}, ...]}
知らない命令 id（更新で無くなった命令など）は読み込み時に捨て、全部だめなら初期配置に戻す。
"""

from __future__ import annotations

import copy
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from pdftool.ui.commands import CommandRegistry

SETTINGS_KEY = "ribbon_layout_v1"
COLLAPSED_KEY = "ribbon_collapsed"

DEFAULT_LAYOUT: dict = {
    "quick": ["save", "undo", "redo"],
    "tabs": [
        {"title": "ホーム", "groups": [
            {"title": "ファイル", "items": ["open", "append", "save", "close_tab"]},
            {"title": "元に戻す", "items": ["undo", "redo"]},
            {"title": "選択", "items": ["select_all", "select_none"]},
            {"title": "ページ", "items": ["rot_l", "rot_r", "delete", "to_head", "to_tail"]},
        ]},
        {"title": "ページ編集", "groups": [
            {"title": "整える", "items": ["panel_pageedit", "insert_pdf", "halve_selected", "halve_all"]},
            {"title": "分割", "items": ["split_selected", "split_all"]},
        ]},
        {"title": "書き足し", "groups": [
            {"title": "追加する", "items": ["stamp_number", "stamp_watermark", "stamp_label", "impose"]},
            {"title": "墨消し・書き込み", "items": ["redact", "ink"]},
            {"title": "保存", "items": ["finish_preview", "finish_save", "finish_cancel"]},
        ]},
        {"title": "書き出し", "groups": [
            {"title": "画像", "items": ["panel_export"]},
            {"title": "軽くする", "items": ["panel_compress"]},
            {"title": "まとめて", "items": ["panel_batch"]},
        ]},
        {"title": "表示", "groups": [
            {"title": "表示", "items": ["viewer", "side", "thumb_size", "tab_position"]},
            {"title": "リボン", "items": ["ribbon_collapse", "ribbon_customize"]},
        ]},
        {"title": "マイタブ", "groups": [
            {"title": "マイグループ", "items": []},
        ]},
    ],
}


def default_layout() -> dict:
    return copy.deepcopy(DEFAULT_LAYOUT)


def sanitize_layout(data, known: set[str]) -> dict | None:
    """読み込んだ辞書を検査して整える。使えない形なら None。知らない命令 id は捨てる。"""
    if not isinstance(data, dict) or not isinstance(data.get("tabs"), list):
        return None
    tabs = []
    for t in data["tabs"]:
        if not isinstance(t, dict) or not isinstance(t.get("title"), str) or not isinstance(t.get("groups"), list):
            continue
        groups = []
        for g in t["groups"]:
            if not isinstance(g, dict) or not isinstance(g.get("title"), str) or not isinstance(g.get("items"), list):
                continue
            items = [i for i in g["items"] if isinstance(i, str) and i in known]
            groups.append({"title": g["title"], "items": items})
        tabs.append({"title": t["title"], "groups": groups})
    if not tabs:
        return None
    quick = data.get("quick", [])
    quick = [i for i in quick if isinstance(i, str) and i in known] if isinstance(quick, list) else []
    return {"quick": quick, "tabs": tabs}


def load_layout(settings, known: set[str]) -> dict:
    """設定から読む。無い・壊れている・使えないときは初期配置。"""
    raw = settings.value(SETTINGS_KEY, "")
    if raw:
        try:
            lay = sanitize_layout(json.loads(str(raw)), known)
        except (ValueError, TypeError):
            lay = None
        if lay is not None:
            return lay
    return sanitize_layout(default_layout(), known) or default_layout()


def save_layout(settings, layout: dict) -> None:
    settings.setValue(SETTINGS_KEY, json.dumps(layout, ensure_ascii=False))


def reset_layout(settings) -> None:
    settings.remove(SETTINGS_KEY)


class RibbonBar(QWidget):
    """リボン本体。レイアウトを渡すと組み立てる。折りたたむとタブの行だけになる。"""

    collapsed_changed = Signal(bool)

    def __init__(self, registry: CommandRegistry, layout: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.registry = registry
        self.layout_data = layout
        self.setObjectName("ribbon")
        self.setStyleSheet(
            "#ribbon { background: #f3f4f6; }"
            "#ribbon QToolButton { padding: 4px 10px; min-height: 34px; border: 1px solid transparent; border-radius: 4px; }"
            "#ribbon QToolButton:hover { background: #e5e7eb; border-color: #d1d5db; }"
            "#ribbon QToolButton:checked { background: #dbeafe; border-color: #93c5fd; }"
            "#ribbon QToolButton:disabled { color: #9ca3af; }"
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 2, 6, 2)
        outer.setSpacing(0)
        # 1 行目: クイックアクセス
        self.quick_row = QHBoxLayout()
        self.quick_row.setSpacing(2)
        outer.addLayout(self.quick_row)
        # 2 行目: タブ + 折りたたみ
        tab_row = QHBoxLayout()
        self.tab_bar = QTabBar()
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setExpanding(False)
        tab_row.addWidget(self.tab_bar)
        tab_row.addStretch(1)
        self.collapse_btn = QToolButton()
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.setToolTip("リボンを折りたたむ／広げる")
        self.collapse_btn.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        tab_row.addWidget(self.collapse_btn)
        outer.addLayout(tab_row)
        # 3 行目: タブごとのボタン
        self.pages = QStackedWidget()
        outer.addWidget(self.pages)
        self.tab_bar.currentChanged.connect(self.pages.setCurrentIndex)
        self.tab_bar.tabBarDoubleClicked.connect(lambda _i: self.set_collapsed(not self.collapsed))
        self.tab_bar.tabBarClicked.connect(self._on_tab_clicked)
        self.collapsed = False
        self._widgets_in_use: list[QWidget] = []
        self.set_layout(layout)
        self._update_collapse_text()

    # -- 組み立て -------------------------------------------------------------
    def _make_button(self, cid: str) -> QWidget | None:
        cmd = self.registry.get(cid)
        if cmd is None:
            return None
        if cmd.is_widget:
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(4, 2, 4, 2)
            v.setSpacing(0)
            cap = QLabel(cmd.text)
            cap.setStyleSheet("color: #6b7280; font-size: 11px;")
            v.addWidget(cap)
            v.addWidget(cmd.widget)
            cmd.widget.show()
            self._widgets_in_use.append(cmd.widget)
            return box
        b = QToolButton()
        b.setDefaultAction(cmd.action)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        b.setToolTip(cmd.action.toolTip() or cmd.text)
        b.setProperty("commandId", cid)
        return b

    def _clear(self) -> None:
        # 部品（コンボボックスなど）は作り直しで一緒に消えないよう、先に取り外して保管する
        for w in self._widgets_in_use:
            w.setParent(None)
        self._widgets_in_use = []
        while self.quick_row.count():
            it = self.quick_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        while self.pages.count():
            w = self.pages.widget(0)
            self.pages.removeWidget(w)
            w.deleteLater()
        self.tab_bar.blockSignals(True)
        while self.tab_bar.count():
            self.tab_bar.removeTab(0)
        self.tab_bar.blockSignals(False)

    def set_layout(self, layout: dict) -> None:
        """レイアウトを差し替えて組み立て直す。選んでいたタブは、同じ名前があれば保つ。"""
        keep = self.tab_bar.tabText(self.tab_bar.currentIndex()) if self.tab_bar.count() else None
        self.layout_data = layout
        self._clear()
        for cid in layout.get("quick", []):
            w = self._make_button(cid)
            if w is not None:
                if isinstance(w, QToolButton):
                    w.setStyleSheet("QToolButton { min-height: 22px; padding: 1px 8px; }")   # 上の 1 行は低く
                self.quick_row.addWidget(w)
        self.quick_row.addStretch(1)
        for tab in layout["tabs"]:
            self.tab_bar.addTab(tab["title"])
            page = QWidget()
            row = QHBoxLayout(page)
            row.setContentsMargins(0, 2, 0, 2)
            row.setSpacing(0)
            for g in tab["groups"]:
                row.addWidget(self._make_group(g))
            row.addStretch(1)
            self.pages.addWidget(page)
        idx = next((i for i in range(self.tab_bar.count()) if self.tab_bar.tabText(i) == keep), 0)
        self.tab_bar.setCurrentIndex(idx)
        self.pages.setCurrentIndex(idx)
        self.pages.setVisible(not self.collapsed)

    def _make_group(self, group: dict) -> QWidget:
        frame = QFrame()
        v = QVBoxLayout(frame)
        v.setContentsMargins(6, 0, 6, 0)
        v.setSpacing(0)
        row = QHBoxLayout()
        row.setSpacing(2)
        for cid in group["items"]:
            w = self._make_button(cid)
            if w is not None:
                row.addWidget(w)
        v.addLayout(row)
        cap = QLabel(group["title"])
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap.setStyleSheet("color: #6b7280; font-size: 11px;")
        v.addWidget(cap)
        outer = QFrame()
        h = QHBoxLayout(outer)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(frame)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color: #d1d5db;")
        h.addWidget(sep)
        return outer

    # -- 折りたたみ -----------------------------------------------------------
    def set_collapsed(self, on: bool) -> None:
        self.collapsed = on
        self.pages.setVisible(not on)
        self._update_collapse_text()
        self.collapsed_changed.emit(on)

    def _on_tab_clicked(self, _i: int) -> None:
        if self.collapsed:                       # 折りたたみ中にタブを押したら、広げる
            self.set_collapsed(False)

    def _update_collapse_text(self) -> None:
        self.collapse_btn.setText("▼" if self.collapsed else "▲")

    # -- 調べる ---------------------------------------------------------------
    def tab_titles(self) -> list[str]:
        return [self.tab_bar.tabText(i) for i in range(self.tab_bar.count())]

    def button_ids(self, tab_index: int | None = None) -> list[str]:
        """リボン上のボタンの命令 id（クイックアクセスを除く。tab_index を省くと全タブ）。"""
        pages = [self.pages.widget(tab_index)] if tab_index is not None else [self.pages.widget(i) for i in range(self.pages.count())]
        out: list[str] = []
        for p in pages:
            out += [b.property("commandId") for b in p.findChildren(QToolButton) if b.property("commandId")]
        return out

    def quick_ids(self) -> list[str]:
        return [self.quick_row.itemAt(i).widget().property("commandId") for i in range(self.quick_row.count())
                if self.quick_row.itemAt(i).widget() is not None and self.quick_row.itemAt(i).widget().property("commandId")]
