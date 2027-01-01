"""開いたファイルの履歴を、リボンの下で左端から滑り出すパネル（ドロワー）で見せる。

ウィンドウ全体を覆う 1 枚の部品で、リボンより下の背景を暗くし、後ろの画面への操作（クリック・ホイール・キー・
ショートカット）をすべてここで止める。背景のクリック・✕・Esc で閉じる。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

MAX_WIDTH = 360
WIDTH_RATIO = 0.8
DURATION_MS = 200
BACKDROP_ALPHA = 140


class HistoryDrawer(QWidget):
    file_chosen = Signal(object)          # Path（存在するファイルを選んだとき。閉じてから出す）

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.is_open = False
        self._top = 0                     # リボンの下端（ここから下にパネルと暗幕を出す）
        self._progress = 0.0              # 0: 画面の外 〜 1: 出きった
        self._focus_before: QWidget | None = None

        self.panel = QWidget(self)
        self.panel.setObjectName("historyPanel")
        self.panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("履歴")
        title.setProperty("role", "title")
        head.addWidget(title, 1)
        self.close_btn = QPushButton("✕")
        self.close_btn.setToolTip("閉じる（Esc）")
        self.close_btn.setAccessibleName("履歴を閉じる")
        self.close_btn.setAutoDefault(True)          # Enter でも押せるように
        self.close_btn.clicked.connect(self.close_drawer)
        head.addWidget(self.close_btn)
        lay.addLayout(head)

        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setProperty("tone", "warn")
        lay.addWidget(self.message)

        self.empty = QLabel("まだ履歴はありません。\nPDF や画像を開くと、ここに並びます。")
        self.empty.setWordWrap(True)
        self.empty.setProperty("tone", "muted")
        lay.addWidget(self.empty)

        self.list = QListWidget()
        self.list.setObjectName("historyList")
        self.list.setAccessibleName("開いたファイルの履歴")
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setTabKeyNavigation(False)         # Tab は ✕ との行き来に使う
        self.list.setSpacing(2)
        self.list.itemClicked.connect(self._choose)
        self.list.itemActivated.connect(self._choose)        # Enter キー
        lay.addWidget(self.list, 1)
        lay.addStretch(0)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(DURATION_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_progress)
        self._anim.finished.connect(self._on_anim_finished)

        window.installEventFilter(self)   # ウィンドウの大きさに合わせる
        if window.menuWidget() is not None:
            window.menuWidget().installEventFilter(self)     # リボンの折りたたみにも合わせる
        self.hide()

    # -- 開閉 ---------------------------------------------------------------
    def open_drawer(self, entries: list[tuple[Path, str]]) -> None:
        self._fill(entries)
        if not self.is_open:
            self.is_open = True
            self._focus_before = QApplication.focusWidget()
            self._fit()
            self.show()
            self.raise_()
            self._animate(1.0)
        if self.list.count():
            self.list.setCurrentRow(0)
            self.list.setFocus()
        else:
            self.close_btn.setFocus()

    def close_drawer(self) -> None:
        if not self.is_open:
            return
        self.is_open = False
        before, self._focus_before = self._focus_before, None
        if before is not None and before.isVisible():
            before.setFocus()
        self._animate(0.0)

    def _animate(self, to: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(float(self._progress))
        self._anim.setEndValue(float(to))
        self._anim.start()

    def _on_anim_finished(self) -> None:
        if not self.is_open:
            self.hide()

    # -- 中身 ---------------------------------------------------------------
    def _fill(self, entries: list[tuple[Path, str]]) -> None:
        self.list.clear()
        self.message.hide()
        for path, at in entries:
            note = "" if path.is_file() else "（見つかりません）"
            item = QListWidgetItem(f"{path.name}{note}\n{at}　{path.parent}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.list.addItem(item)
        self.empty.setVisible(not entries)
        self.list.setVisible(bool(entries))

    def _choose(self, item: QListWidgetItem) -> None:
        if not self.is_open:              # クリックで 2 つのシグナルが続けて出ても、1 回だけ開く
            return
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        if not path.is_file():
            self.message.setText("このファイルは見つかりません。移動・削除されたか、ドライブがつながっていません。")
            self.message.show()
            return
        self.close_drawer()
        self.file_chosen.emit(path)

    # -- 位置と見た目 --------------------------------------------------------
    def _fit(self) -> None:
        window = self.parentWidget()
        self.setGeometry(window.rect())
        ribbon = window.menuWidget()
        self._top = ribbon.geometry().bottom() + 1 if ribbon is not None else 0
        self.panel.resize(min(int(self.width() * WIDTH_RATIO), MAX_WIDTH), self.height() - self._top)
        self._place()
        self.update()

    def _place(self) -> None:
        self.panel.move(QPoint(round(self.panel.width() * (self._progress - 1.0)), self._top))

    def _set_progress(self, value) -> None:
        self._progress = float(value)
        self._place()
        self.update()

    def paintEvent(self, e) -> None:
        QPainter(self).fillRect(self.rect().adjusted(0, self._top, 0, 0), QColor(0, 0, 0, round(BACKDROP_ALPHA * self._progress)))

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.Resize and self.is_open:
            self._fit()
        return False

    # -- 後ろの画面を操作させない ----------------------------------------------
    def mousePressEvent(self, e: QMouseEvent) -> None:
        e.accept()
        if not self.panel.geometry().contains(e.position().toPoint()):
            self.close_drawer()

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        e.accept()

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        e.accept()

    def wheelEvent(self, e) -> None:
        e.accept()

    def contextMenuEvent(self, e) -> None:
        e.accept()

    def event(self, e) -> bool:
        # ウィンドウのショートカット（Delete でページ削除など）を、開いている間は効かせない
        if e.type() == QEvent.Type.ShortcutOverride and self.is_open:
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        ctrl_h = e.key() == Qt.Key.Key_H and e.modifiers() == Qt.KeyboardModifier.ControlModifier
        if e.key() == Qt.Key.Key_Escape or ctrl_h:
            self.close_drawer()
        e.accept()

    def focusNextPrevChild(self, forward: bool) -> bool:
        """Tab の移動は、パネルの中だけで回す。"""
        ring = [w for w in (self.close_btn, self.list) if w.isVisible()]
        now = QApplication.focusWidget()
        i = ring.index(now) if now in ring else -1
        ring[(i + (1 if forward else -1)) % len(ring)].setFocus(Qt.FocusReason.TabFocusReason)
        return True
