"""圧縮の前後を、境目を左右に動かして見比べるダイアログ。

左が圧縮前、右が圧縮後。境目はドラッグか ←→ キーで動かす。「拡大」にすると、文字のつぶれが分かる大きさになる
（はみ出した分はスクロールバー・ホイールで移動する）。ページの画像は `request(row, on_ready)` で別スレッドから取り寄せる。
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from pdftool.ui.theme import ACCENT

RENDER_DPI = 200                                  # 「拡大」の 1 ドット = この解像度の 1 画素
RequestFn = Callable[[int, Callable[[object], None]], None]      # on_ready((前の QImage, 後の QImage))
STEP = 0.05


class CompareView(QWidget):
    """2 枚の画像を重ね、split（0〜1）より左に前、右に後を描く。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.before: QImage | None = None
        self.after: QImage | None = None
        self.split = 0.5
        self.zoomed = False
        self.setMouseTracking(False)
        self.setCursor(Qt.CursorShape.SplitHCursor)

    def set_images(self, before: QImage | None, after: QImage | None) -> None:
        self.before, self.after = before, after
        self._sync_size()
        self.update()

    def set_zoomed(self, on: bool) -> None:
        self.zoomed = on
        self._sync_size()
        self.update()

    def set_split(self, value: float) -> None:
        self.split = min(1.0, max(0.0, value))
        self.update()

    def _sync_size(self) -> None:
        if self.zoomed and self.before is not None:
            self.setMinimumSize(self.before.size())
        else:
            self.setMinimumSize(QSize(200, 200))

    def target_rect(self) -> QRect:
        """画像を描く枠（全体表示なら、比率を保って中央に収める）。"""
        if self.before is None:
            return QRect()
        size = self.before.size()
        if not self.zoomed:
            size = size.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                     size.width(), size.height())

    def paintEvent(self, e) -> None:
        if self.before is None or self.after is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self.target_rect()
        x = r.left() + round(r.width() * self.split)
        p.setClipRect(QRect(r.left(), r.top(), x - r.left(), r.height()))
        p.drawImage(r, self.before)
        p.setClipRect(QRect(x, r.top(), r.left() + r.width() - x, r.height()))
        p.drawImage(r, self.after)
        p.setClipping(False)
        p.setPen(QPen(QColor(ACCENT), 3))
        p.drawLine(x, r.top(), x, r.top() + r.height())

    def _drag(self, x: float) -> None:
        r = self.target_rect()
        if r.width() > 0:
            self.set_split((x - r.left()) / r.width())

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag(e.position().x())

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._drag(e.position().x())


class CompareDialog(QDialog):
    def __init__(self, count: int, request: RequestFn, before_note: str, after_note: str,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("圧縮前後の比較")
        self._count = max(1, count)
        self._row = 0
        self._request = request
        self._alive = True
        self.finished.connect(lambda *_: setattr(self, "_alive", False))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)

        head = QHBoxLayout()
        head.addWidget(QLabel(f"← 圧縮前（{before_note}）"))
        head.addStretch(1)
        head.addWidget(QLabel(f"圧縮後（{after_note}） →"))
        lay.addLayout(head)

        self.view = CompareView()
        self.area = QScrollArea()
        self.area.setWidget(self.view)
        self.area.setWidgetResizable(True)
        lay.addWidget(self.area, 1)

        nav = QHBoxLayout()
        self.zoom_btn = QPushButton("拡大して見る")
        self.zoom_btn.setCheckable(True)
        self.zoom_btn.setAutoDefault(False)
        self.zoom_btn.toggled.connect(self._set_zoom)
        nav.addWidget(self.zoom_btn)
        nav.addStretch(1)
        self.prev_btn = QPushButton("＜ 前のページ")
        self.next_btn = QPushButton("次のページ ＞")
        self.page_label = QLabel()
        for b in (self.prev_btn, self.next_btn):
            b.setAutoDefault(False)
        self.prev_btn.clicked.connect(lambda: self.go(self._row - 1))
        self.next_btn.clicked.connect(lambda: self.go(self._row + 1))
        nav.addWidget(self.prev_btn)
        nav.addWidget(self.page_label)
        nav.addWidget(self.next_btn)
        nav.addStretch(1)
        hint = QLabel("境目はドラッグか ←→ で動かします")
        hint.setProperty("tone", "muted")
        nav.addWidget(hint)
        lay.addLayout(nav)
        # ←→ は境目の移動に使うので、ボタンやスクロールにフォーカスを渡さない
        for w in (self.zoom_btn, self.prev_btn, self.next_btn, self.area):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        screen = self.screen().availableGeometry()
        self.resize(min(900, screen.width()), min(900, screen.height() - 60))
        self.go(0)

    def go(self, row: int) -> None:
        row = min(self._count - 1, max(0, row))
        self._row = row
        self.page_label.setText(f"{row + 1} / {self._count}")
        self.prev_btn.setEnabled(row > 0)
        self.next_btn.setEnabled(row < self._count - 1)
        self.view.set_images(None, None)

        def ready(images) -> None:
            if self._alive and row == self._row:       # めくった後に届いた前のページは捨てる
                self.view.set_images(*images)

        self._request(row, ready)

    def _set_zoom(self, on: bool) -> None:
        self.zoom_btn.setText("全体を見る" if on else "拡大して見る")
        self.view.set_zoomed(on)
        if on:                                     # 大きさが決まってから、境目が見える位置へ動かす
            QTimer.singleShot(0, self._show_divider)

    def _show_divider(self) -> None:
        r = self.view.target_rect()
        bar = self.area.horizontalScrollBar()
        bar.setValue(r.left() + round(r.width() * self.view.split) - self.area.viewport().width() // 2)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        key = e.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.view.set_split(self.view.split + (STEP if key == Qt.Key.Key_Right else -STEP))
            if self.view.zoomed:
                self._show_divider()
        elif key == Qt.Key.Key_PageUp:
            self.go(self._row - 1)
        elif key == Qt.Key.Key_PageDown:
            self.go(self._row + 1)
        else:
            super().keyPressEvent(e)
