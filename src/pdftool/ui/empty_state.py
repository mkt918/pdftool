"""何も開いていないときに、ページ一覧の中央に出す案内（開くボタン・ドロップの案内・最近のファイル）。

ページ一覧の viewport に重ねる。ドロップは受けないので、そのまま親（ページ一覧）に届く。
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

LIMIT = 5              # 最近のファイルを出す件数
WIDTH = 440


class EmptyState(QWidget):
    open_requested = Signal()
    file_chosen = Signal(object)        # Path

    def __init__(self, host: QWidget):
        super().__init__(host)
        self._host = host
        self.recent_buttons: list[QPushButton] = []

        outer = QHBoxLayout(self)
        outer.addStretch(1)
        box = QWidget()
        box.setFixedWidth(WIDTH)
        outer.addWidget(box)
        outer.addStretch(1)

        lay = QVBoxLayout(box)
        lay.setSpacing(8)
        lay.addStretch(1)
        title = QLabel("PDF や画像をここへドロップ")
        title.setProperty("role", "title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)
        row = QHBoxLayout()
        row.addStretch(1)
        self.open_btn = QPushButton("ファイルを開く（Ctrl+O）")
        self.open_btn.setProperty("role", "primary")
        self.open_btn.clicked.connect(self.open_requested)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.recent_title = QLabel("最近のファイル")
        self.recent_title.setProperty("tone", "muted")
        self.recent_title.setContentsMargins(0, 14, 0, 0)
        lay.addWidget(self.recent_title)
        self._list = QVBoxLayout()
        self._list.setSpacing(4)
        lay.addLayout(self._list)
        lay.addStretch(1)

        host.installEventFilter(self)
        self.setGeometry(host.rect())

    def set_recent(self, paths: list[Path]) -> None:
        """最近のファイル（新しい順）。いま無いファイルは出さない。"""
        for b in self.recent_buttons:
            self._list.removeWidget(b)
            b.hide()
            b.deleteLater()
        self.recent_buttons = []
        for path in [p for p in paths if os.path.isfile(p)][:LIMIT]:
            b = QPushButton()
            b.setProperty("role", "recent")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            name = b.fontMetrics().elidedText(path.name, Qt.TextElideMode.ElideMiddle, WIDTH - 40)
            b.setText(name.replace("&", "&&"))
            b.setToolTip(str(path))
            b.clicked.connect(lambda _=False, p=path: self.file_chosen.emit(p))
            self._list.addWidget(b)
            self.recent_buttons.append(b)
        self.recent_title.setVisible(bool(self.recent_buttons))

    def eventFilter(self, obj, e) -> bool:
        if obj is self._host and e.type() == QEvent.Type.Resize:
            self.setGeometry(self._host.rect())
        return False
