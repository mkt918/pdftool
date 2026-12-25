"""リボンのユーザー設定画面。左の「使える命令」から右の構成（クイックアクセス・タブ・グループ）へ追加し、
削除・並べ替え・名前の変更・初期状態に戻す、ができる。Office の「リボンのユーザー設定」を簡単にしたもの。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pdftool.ui.commands import CommandRegistry
from pdftool.ui.ribbon import SEPARATOR, default_layout, sanitize_layout

KIND_ROLE = Qt.ItemDataRole.UserRole          # "quick" / "tab" / "group" / "item"
ID_ROLE = Qt.ItemDataRole.UserRole + 1        # item のときの命令 id


class RibbonEditorDialog(QDialog):
    def __init__(self, registry: CommandRegistry, layout: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("リボンの編集")
        self.resize(760, 560)
        self.registry = registry
        outer = QVBoxLayout(self)
        outer.addWidget(QLabel("左の命令を選んで「追加 →」を押すと、右で選んだ場所に入ります。"
                               "「クイックアクセス」はリボンの上に常に出るボタンです。"))
        body = QHBoxLayout()
        outer.addLayout(body, 1)

        left = QVBoxLayout()
        left.addWidget(QLabel("使える命令"))
        self.command_list = QListWidget()
        for cmd in registry:
            it = QListWidgetItem(cmd.text)
            it.setData(ID_ROLE, cmd.id)
            self.command_list.addItem(it)
        sep_item = QListWidgetItem("│ 区切り線（上の行で使う）")
        sep_item.setData(ID_ROLE, SEPARATOR)
        self.command_list.addItem(sep_item)
        left.addWidget(self.command_list, 1)
        body.addLayout(left, 1)

        mid = QVBoxLayout()
        mid.addStretch(1)
        self.add_btn = QPushButton("追加 →")
        self.add_btn.clicked.connect(lambda: self.add_selected_command())
        mid.addWidget(self.add_btn)
        self.remove_btn = QPushButton("← 削除")
        self.remove_btn.clicked.connect(self.remove_selected)
        mid.addWidget(self.remove_btn)
        mid.addStretch(1)
        body.addLayout(mid)

        right = QVBoxLayout()
        right.addWidget(QLabel("リボンの構成"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        right.addWidget(self.tree, 1)
        row = QHBoxLayout()
        for text, slot in (("↑", lambda: self.move_selected(-1)), ("↓", lambda: self.move_selected(1)),
                           ("タブを追加", self._ask_add_tab), ("グループを追加", self._ask_add_group),
                           ("名前を変更", self._ask_rename)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        right.addLayout(row)
        self.reset_btn = QPushButton("初期状態に戻す")
        self.reset_btn.clicked.connect(self.reset_to_default)
        right.addWidget(self.reset_btn)
        body.addLayout(right, 2)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.load_layout(layout)

    # -- 木 <-> 辞書 -----------------------------------------------------------
    def _node(self, kind: str, text: str, cid: str | None = None) -> QTreeWidgetItem:
        it = QTreeWidgetItem([text])
        it.setData(0, KIND_ROLE, kind)
        if cid is not None:
            it.setData(0, ID_ROLE, cid)
        if kind in ("quick", "tab", "group"):
            it.setExpanded(True)
        return it

    def _item_node(self, cid: str) -> QTreeWidgetItem | None:
        if cid == SEPARATOR:
            return self._node("item", "│ 区切り線", cid)
        cmd = self.registry.get(cid)
        return self._node("item", cmd.text, cid) if cmd else None

    def load_layout(self, layout: dict) -> None:
        self.tree.clear()
        quick = self._node("quick", "クイックアクセス")
        self.tree.addTopLevelItem(quick)
        for cid in layout.get("quick", []):
            n = self._item_node(cid)
            if n:
                quick.addChild(n)
        for t in layout["tabs"]:
            tn = self._node("tab", t["title"])
            self.tree.addTopLevelItem(tn)
            for g in t["groups"]:
                gn = self._node("group", g["title"])
                tn.addChild(gn)
                for cid in g["items"]:
                    n = self._item_node(cid)
                    if n:
                        gn.addChild(n)
        self.tree.expandAll()

    def result_layout(self) -> dict:
        quick: list[str] = []
        tabs: list[dict] = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.data(0, KIND_ROLE) == "quick":
                quick = [top.child(j).data(0, ID_ROLE) for j in range(top.childCount())]
                continue
            groups = []
            for j in range(top.childCount()):
                g = top.child(j)
                groups.append({"title": g.text(0), "items": [g.child(k).data(0, ID_ROLE) for k in range(g.childCount())]})
            tabs.append({"title": top.text(0), "groups": groups})
        if not tabs:                             # タブが 1 つも無いリボンは作れない
            tabs = default_layout()["tabs"][:1]
        return {"quick": quick, "tabs": tabs}

    # -- 操作（ボタンから呼ぶ。テストからも直接呼べる） --------------------------------
    def current_node(self) -> QTreeWidgetItem | None:
        return self.tree.currentItem()

    def select_node(self, node: QTreeWidgetItem) -> None:
        self.tree.setCurrentItem(node)

    def find_node(self, kind: str, text: str) -> QTreeWidgetItem | None:
        it = self.tree.findItems(text, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive, 0)
        return next((n for n in it if n.data(0, KIND_ROLE) == kind), None)

    def add_command(self, cid: str) -> bool:
        """選んでいる場所に命令を入れる。入れられたら True。"""
        node = self.current_node()
        new = self._item_node(cid)
        if node is None or new is None:
            return False
        kind = node.data(0, KIND_ROLE)
        if kind == "item":
            parent = node.parent()
            parent.insertChild(parent.indexOfChild(node) + 1, new)
        elif kind in ("quick", "group"):
            node.addChild(new)
        else:                                    # タブ: 最後のグループへ（無ければ作る）
            if node.childCount() == 0:
                node.addChild(self._node("group", "新しいグループ"))
            node.child(node.childCount() - 1).addChild(new)
        self.tree.expandAll()
        self.tree.setCurrentItem(new)
        return True

    def add_selected_command(self) -> bool:
        it = self.command_list.currentItem()
        return bool(it) and self.add_command(it.data(ID_ROLE))

    def remove_selected(self) -> None:
        node = self.current_node()
        if node is None or node.data(0, KIND_ROLE) == "quick":
            return
        parent = node.parent()
        if parent is None:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(node))
        else:
            parent.removeChild(node)

    def move_selected(self, delta: int) -> None:
        node = self.current_node()
        if node is None or node.data(0, KIND_ROLE) == "quick":
            return
        parent = node.parent()
        if parent is None:
            i = self.tree.indexOfTopLevelItem(node)
            j = i + delta
            if j < 1 or j >= self.tree.topLevelItemCount():       # 先頭はクイックアクセス（動かさない）
                return
            self.tree.takeTopLevelItem(i)
            self.tree.insertTopLevelItem(j, node)
        else:
            i = parent.indexOfChild(node)
            j = i + delta
            if not 0 <= j < parent.childCount():
                return
            parent.takeChild(i)
            parent.insertChild(j, node)
        node.setExpanded(True)
        self.tree.setCurrentItem(node)

    def add_tab(self, title: str) -> QTreeWidgetItem:
        tn = self._node("tab", title or "新しいタブ")
        tn.addChild(self._node("group", "新しいグループ"))
        self.tree.addTopLevelItem(tn)
        self.tree.expandAll()
        self.tree.setCurrentItem(tn)
        return tn

    def add_group(self, title: str) -> QTreeWidgetItem | None:
        node = self.current_node()
        while node is not None and node.data(0, KIND_ROLE) not in ("tab",):
            node = node.parent()
        if node is None:
            return None
        gn = self._node("group", title or "新しいグループ")
        node.addChild(gn)
        self.tree.setCurrentItem(gn)
        return gn

    def rename_selected(self, text: str) -> None:
        node = self.current_node()
        if node is not None and node.data(0, KIND_ROLE) in ("tab", "group") and text.strip():
            node.setText(0, text.strip())

    def reset_to_default(self) -> None:
        known = set(self.registry.ids())
        self.load_layout(sanitize_layout(default_layout(), known) or default_layout())

    def _ask_add_tab(self) -> None:
        text, ok = QInputDialog.getText(self, "タブを追加", "タブの名前:")
        if ok:
            self.add_tab(text)

    def _ask_add_group(self) -> None:
        text, ok = QInputDialog.getText(self, "グループを追加", "グループの名前:")
        if ok:
            self.add_group(text)

    def _ask_rename(self) -> None:
        node = self.current_node()
        if node is None or node.data(0, KIND_ROLE) not in ("tab", "group"):
            return
        text, ok = QInputDialog.getText(self, "名前を変更", "新しい名前:", text=node.text(0))
        if ok:
            self.rename_selected(text)
