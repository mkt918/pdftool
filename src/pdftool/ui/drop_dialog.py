"""PDF・画像を、すでに開いている文書の上へドロップしたときに「どうするか」を選ぶダイアログ。

ボタンは上に 1 つ・中央に 3 つ・下に 1 つ。
    上:   別タブで開く
    中央: 頭に挿入 / 該当場所に挿入 / 後ろに挿入
    下:   キャンセル
Enter で押される既定のボタンは「別タブで開く」（何も考えずに押しても、勝手に結合されないように）。
"""

from __future__ import annotations

from enum import Enum

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class DropChoice(Enum):
    NEW_TAB = "new_tab"     # 別タブで開く
    HEAD = "head"           # 先頭に挿入
    AT = "at"               # ドロップした場所に挿入
    TAIL = "tail"           # 末尾に挿入


def describe_position(at: int | None, page_count: int) -> str:
    """「該当場所」が指す位置を言葉にする。at は「元リストの at 番目の直前」。"""
    if at is None:
        return "この場所には挿入できません（ページ一覧の上にドロップしてください）"
    if at >= page_count:
        return f"最後のページ（{page_count} ページ目）の後ろ"
    return f"{at + 1} ページ目の前"


class DropChoiceDialog(QDialog):
    def __init__(self, n_files: int, at: int | None, page_count: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("ドロップした PDF をどうしますか")
        self.choice: DropChoice | None = None
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(QLabel(f"{n_files} 個のファイルをドロップしました。どうしますか？"))

        def button(text: str, choice: DropChoice) -> QPushButton:
            b = QPushButton(text)
            b.setMinimumHeight(34)
            b.clicked.connect(lambda: self._pick(choice))
            return b

        self.new_tab_btn = button("別タブで開く(&T)", DropChoice.NEW_TAB)
        self.new_tab_btn.setDefault(True)
        lay.addWidget(self.new_tab_btn)

        mid = QHBoxLayout()
        self.head_btn = button("頭に挿入(&H)", DropChoice.HEAD)
        self.at_btn = button("該当場所に挿入(&P)", DropChoice.AT)
        self.tail_btn = button("後ろに挿入(&E)", DropChoice.TAIL)
        for b in (self.head_btn, self.at_btn, self.tail_btn):
            mid.addWidget(b)
        lay.addLayout(mid)
        self.at_btn.setEnabled(at is not None)
        note = QLabel("該当場所: " + describe_position(at, page_count))
        note.setStyleSheet("color: #666;")
        note.setWordWrap(True)
        lay.addWidget(note)

        self.cancel_btn = QPushButton("キャンセル")
        self.cancel_btn.setMinimumHeight(34)
        self.cancel_btn.clicked.connect(self.reject)
        lay.addWidget(self.cancel_btn)
        self.setMinimumWidth(420)

    def _pick(self, choice: DropChoice) -> None:
        self.choice = choice
        self.accept()

    @classmethod
    def ask(cls, parent: QWidget | None, n_files: int, at: int | None, page_count: int) -> DropChoice | None:
        dlg = cls(n_files, at, page_count, parent)
        return dlg.choice if dlg.exec() == QDialog.DialogCode.Accepted else None
