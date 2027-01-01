"""Office 風のリボン。上にクイックアクセス（常に見えるボタン）、その下にタブ、タブごとにグループ分けしたボタンを並べる。

並び（レイアウト）は JSON にできる辞書で持ち、ユーザーが編集できる（ui/ribbon_editor.py）:
    {"quick": ["save", "undo", "redo"],
     "tabs": [{"title": "ホーム", "groups": [{"title": "ファイル", "items": ["open", "save"]}, ...]}, ...]}
知らない命令 id（更新で無くなった命令など）は読み込み時に捨て、全部だめなら初期配置に戻す。
"""

from __future__ import annotations

import copy
import json

from PySide6.QtCore import QSize, Qt, Signal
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
from pdftool.ui.icons import icon_for

SETTINGS_KEY = "ribbon_layout_v2"      # v1（表示タブのある旧配置）は読み捨てて、新しい初期配置から始める
SEPARATOR = "|"                        # 並びの中の縦線（命令ではない）
COLLAPSED_KEY = "ribbon_collapsed"
REVISION_KEY = "ribbon_layout_rev"     # 保存済みの並びに反映した初期配置の版
REVISION = 5                           # 3: 書き出しの 3 つをホームへ移し、書き足しに「挿入」を追加
                                       # 4: 設定の 3 つを右上のオプションへ移し、パネル表示ボタンを廃止
                                       # 5: ビューアの右に「履歴」を追加
_REMOVED_FROM_QUICK = ("thumb_size", "tab_position", "ribbon_customize", "side")   # side はボタンを廃止
_MOVED_TO_HOME = ("panel_export", "panel_compress", "panel_batch")
_INSERT_ITEMS = ("ins_text", "ins_shape", "ins_image")

DEFAULT_LAYOUT: dict = {
    # 1 行目は常に見える（どのタブを開いていても）。表示まわりの操作もここに置く
    "quick": ["save", "undo", "redo", "|", "viewer", "history"],
    "tabs": [
        {"title": "ホーム", "groups": [
            {"title": "ファイル", "items": ["open", "append", "save", "close_tab"]},
            {"title": "元に戻す", "items": ["undo", "redo"]},
            {"title": "選択", "items": ["select_all", "select_none"]},
            {"title": "ページ", "items": ["rot_l", "rot_r", "delete", "to_head", "to_tail"]},
            {"title": "書き出し", "items": ["panel_export", "panel_compress", "panel_batch"]},
        ]},
        {"title": "ページ編集", "groups": [
            {"title": "整える", "items": ["panel_pageedit", "insert_pdf", "halve", "split", "blank", "trim"]},
        ]},
        {"title": "書き足し", "groups": [
            {"title": "挿入", "items": ["ins_text", "ins_shape", "ins_image"]},
            {"title": "追加する", "items": ["stamp_number", "stamp_watermark", "stamp_label", "impose"]},
            {"title": "墨消し・書き込み", "items": ["redact", "ink"]},
            {"title": "保存", "items": ["finish_preview", "finish_save", "finish_cancel"]},
        ]},
        {"title": "マイタブ", "groups": [
            {"title": "お気に入り項目", "items": []},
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
            items = [i for i in g["items"] if isinstance(i, str) and (i in known or i == SEPARATOR)]
            groups.append({"title": g["title"], "items": items})
        tabs.append({"title": t["title"], "groups": groups})
    if not tabs:
        return None
    quick = data.get("quick", [])
    quick = [i for i in quick if isinstance(i, str) and (i in known or i == SEPARATOR)] if isinstance(quick, list) else []
    return {"quick": quick, "tabs": tabs}


def upgrade_layout(layout: dict, rev: int = 0) -> dict:
    """編集して保存してある並びに、rev より後の初期配置の変更を一度だけ反映する。"""
    layout = copy.deepcopy(layout)
    if rev < 4:
        quick = [i for i in layout.get("quick", []) if i not in _REMOVED_FROM_QUICK]
        # 抜いた跡の縦線（連続・端）を片づける
        quick = [i for n, i in enumerate(quick) if i != SEPARATOR or (n and quick[n - 1] != SEPARATOR)]
        while quick and quick[-1] == SEPARATOR:
            quick.pop()
        layout["quick"] = quick
    if rev < 5:
        quick = layout.get("quick", [])
        used = {i for t in layout["tabs"] for g in t["groups"] for i in g["items"]}
        if "history" not in quick and "history" not in used:
            at = quick.index("viewer") + 1 if "viewer" in quick else len(quick)
            layout["quick"] = [*quick[:at], "history", *quick[at:]]
    if rev >= 3:
        return layout
    tabs = {t["title"]: t for t in layout["tabs"]}
    home, old, extra = tabs.get("ホーム"), tabs.get("書き出し"), tabs.get("書き足し")
    used = {i for t in layout["tabs"] for g in t["groups"] for i in g["items"]}
    if home is not None and old is not None:
        moved = [i for g in old["groups"] for i in g["items"] if i in _MOVED_TO_HOME]
        in_home = {i for g in home["groups"] for i in g["items"]}
        add = [i for i in moved if i not in in_home]
        if add:
            home["groups"].append({"title": "書き出し", "items": add})
        if moved:
            for g in old["groups"]:
                g["items"] = [i for i in g["items"] if i not in _MOVED_TO_HOME]
            old["groups"] = [g for g in old["groups"] if any(i != SEPARATOR for i in g["items"])]
            if not old["groups"]:
                layout["tabs"].remove(old)
    missing = [i for i in _INSERT_ITEMS if i not in used]
    if extra is not None and missing:
        extra["groups"].insert(0, {"title": "挿入", "items": missing})
    return layout


def load_layout(settings, known: set[str]) -> dict:
    """設定から読む。無い・壊れている・使えないときは初期配置。"""
    raw = settings.value(SETTINGS_KEY, "")
    if raw:
        try:
            lay = sanitize_layout(json.loads(str(raw)), known)
        except (ValueError, TypeError):
            lay = None
        if lay is not None:
            rev = int(settings.value(REVISION_KEY, 0) or 0)
            if rev < REVISION:
                lay = sanitize_layout(upgrade_layout(lay, rev), known) or lay
                save_layout(settings, lay)
            return lay
    return sanitize_layout(default_layout(), known) or default_layout()


def save_layout(settings, layout: dict) -> None:
    settings.setValue(SETTINGS_KEY, json.dumps(layout, ensure_ascii=False))
    settings.setValue(REVISION_KEY, REVISION)


def reset_layout(settings) -> None:
    settings.remove(SETTINGS_KEY)


class _FullTabBar(QTabBar):
    """タブの文字が切れないよう、必要な幅を最小幅にする（幅が足りないときはウィンドウ側を広げる）。"""

    def minimumSizeHint(self):
        return self.sizeHint()


class RibbonBar(QWidget):
    """リボン本体。レイアウトを渡すと組み立てる。折りたたむとタブの行だけになる。"""

    collapsed_changed = Signal(bool)

    def __init__(self, registry: CommandRegistry, layout: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.registry = registry
        self.layout_data = layout
        self.setObjectName("ribbon")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 2, 6, 2)
        outer.setSpacing(0)
        # 1 行目: クイックアクセス
        self.quick_row = QHBoxLayout()
        self.quick_row.setSpacing(2)
        top = QHBoxLayout()
        top.addLayout(self.quick_row, 1)
        self.corner = QHBoxLayout()                 # 右上の固定の部品（オプション）。並びの作り直しでは消えない
        top.addLayout(self.corner)
        outer.addLayout(top)
        # 2 行目: タブ + 折りたたみ
        tab_row = QHBoxLayout()
        self.tab_bar = _FullTabBar()
        self.tab_bar.setObjectName("ribbonTabs")
        self.tab_bar.setUsesScrollButtons(False)
        self.tab_bar.setElideMode(Qt.TextElideMode.ElideNone)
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
    QUICK_ICON_ONLY = {"save", "undo", "redo"}      # 1 行目で、文字を出さずアイコンだけにする命令

    def _make_button(self, cid: str, quick: bool = False) -> QWidget | None:
        if cid == SEPARATOR:
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.VLine)
            sep.setObjectName("ribbonSep")
            return sep
        cmd = self.registry.get(cid)
        if cmd is None:
            return None
        if cmd.is_widget:
            box = QWidget()
            if quick:                              # 1 行目: 「サムネイル [大]」のように横に並べる
                v = QHBoxLayout(box)
                v.setContentsMargins(2, 0, 2, 0)
                v.setSpacing(4)
            else:
                v = QVBoxLayout(box)
                v.setContentsMargins(4, 2, 4, 2)
                v.setSpacing(0)
            cap = QLabel(cmd.text)
            cap.setObjectName("ribbonCaption")
            v.addWidget(cap)
            v.addWidget(cmd.widget)
            cmd.widget.show()
            self._widgets_in_use.append(cmd.widget)
            return box
        b = QToolButton()
        if cmd.action.icon().isNull():             # ボタンに直接付けると、命令の有効・無効が変わるたびに消える
            cmd.action.setIcon(icon_for(cid))
        b.setDefaultAction(cmd.action)
        if quick:
            b.setIconSize(QSize(20, 20))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if cid in self.QUICK_ICON_ONLY
                                 else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setStyleSheet("QToolButton { padding: 2px 6px; }")
        else:
            b.setIconSize(QSize(30, 30))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setMinimumWidth(62)
        if cmd.action.menu() is not None:          # 図形のように、押すと一覧が出るボタン
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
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
            w = self._make_button(cid, quick=True)
            if w is not None:
                self.quick_row.addWidget(w)
        self.quick_row.addStretch(1)
        for tab in layout["tabs"]:
            self.tab_bar.addTab(tab["title"])
            page = QWidget()
            page.setObjectName("ribbonPage")
            page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            row = QHBoxLayout(page)
            row.setContentsMargins(4, 4, 4, 2)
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
        if not group["items"]:                      # 空のグループでも、あることと入れ方が分かるように
            hint = QLabel("「リボンの編集」でボタンを追加")
            hint.setObjectName("ribbonHint")
            row.addWidget(hint)
        v.addLayout(row)
        cap = QLabel(group["title"])
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap.setObjectName("ribbonCaption")
        v.addWidget(cap)
        outer = QFrame()
        h = QHBoxLayout(outer)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(frame)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setObjectName("ribbonSep")
        h.addWidget(sep)
        return outer

    def set_corner(self, widget: QWidget) -> None:
        self.corner.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)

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
