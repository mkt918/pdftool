"""命令台帳: アプリの「押せるもの」を id で 1 か所に登録する。

リボン・クイックアクセスは、ここに登録された命令を id で並べるだけ。命令の中身（QAction）は
MainWindow が作って登録する。QAction のほか、サムネイルの大きさなどの「部品そのもの（QWidget）」も
命令として並べられる。
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget


@dataclass(eq=False)
class Command:
    id: str
    text: str                       # リボンのボタンに出す文字・編集画面の一覧に出す名前
    action: QAction | None = None   # ボタンにする命令
    widget: QWidget | None = None   # 部品そのものを並べる命令（コンボボックスなど）

    @property
    def is_widget(self) -> bool:
        return self.widget is not None


class CommandRegistry:
    def __init__(self) -> None:
        self._cmds: dict[str, Command] = {}

    def add_action(self, cid: str, action: QAction, text: str | None = None) -> Command:
        cmd = Command(cid, text or action.text(), action=action)
        self._cmds[cid] = cmd
        return cmd

    def add_widget(self, cid: str, text: str, widget: QWidget) -> Command:
        cmd = Command(cid, text, widget=widget)
        self._cmds[cid] = cmd
        return cmd

    def get(self, cid: str) -> Command | None:
        return self._cmds.get(cid)

    def ids(self) -> list[str]:
        return list(self._cmds)

    def __contains__(self, cid: str) -> bool:
        return cid in self._cmds

    def __iter__(self):
        return iter(self._cmds.values())
