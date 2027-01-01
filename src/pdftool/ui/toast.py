"""画面の下中央に数秒だけ出す知らせ（トースト）。操作のボタンを付けられる。一度に出すのは 1 つ。"""

from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

DURATION_MS = 7000
MARGIN = 12
TEXT_WIDTH = 420


class Toast(QWidget):
    def __init__(self, window: QWidget):
        super().__init__(window)
        self.setObjectName("toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.tag = ""                       # 何の知らせか（"undo" は、次の編集で消す）
        self.buttons: list[QPushButton] = []

        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(14, 8, 8, 8)
        self._lay.setSpacing(8)
        self.label = QLabel()
        self._lay.addWidget(self.label)
        self.close_btn = QPushButton("✕")
        self.close_btn.setProperty("role", "toastClose")
        self.close_btn.setAccessibleName("知らせを閉じる")
        self.close_btn.clicked.connect(self.dismiss)
        self._lay.addWidget(self.close_btn)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        window.installEventFilter(self)
        self.hide()

    def show_message(self, text: str, actions: Sequence[tuple[str, Callable[[], object]]] = (),
                     tag: str = "", duration: int = DURATION_MS) -> None:
        self.dismiss()
        self.tag = tag
        self.label.setText(self.label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, TEXT_WIDTH))
        self.label.setToolTip(text)
        for label, slot in actions:
            b = QPushButton(label)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)       # マウスで押しても、ページ一覧の操作を奪わない
            b.clicked.connect(lambda _=False, s=slot: self._run(s))
            self._lay.insertWidget(self._lay.count() - 1, b)
            self.buttons.append(b)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._place()
        self.show()
        self.raise_()
        self._timer.start(duration)

    def dismiss(self) -> None:
        self._timer.stop()
        self.hide()
        self.tag = ""
        for b in self.buttons:
            self._lay.removeWidget(b)
            b.hide()
            b.deleteLater()
        self.buttons = []

    def _run(self, slot: Callable[[], object]) -> None:
        self.dismiss()
        slot()

    def _place(self) -> None:
        window = self.parentWidget()
        self._lay.activate()
        self.adjustSize()
        bar = window.statusBar() if hasattr(window, "statusBar") else None
        bottom = bar.geometry().top() if bar is not None and not bar.isHidden() else window.height()
        self.move(max(0, (window.width() - self.width()) // 2), bottom - self.height() - MARGIN)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.Resize and not self.isHidden():
            self._place()
        return False

    # マウスが乗っている間は消さない（ボタンを押そうとした瞬間に消えないように）
    def enterEvent(self, e) -> None:
        self._timer.stop()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if not self.isHidden():
            self._timer.start(DURATION_MS)
        super().leaveEvent(e)
