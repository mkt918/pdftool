"""ページ編集タブ: 旧「ページ操作」と「仕上げ」を 1 画面にまとめたもの。

2 つに分けていたため「どちらで何をするのか」が分かりにくかった。1 つのスクロール画面に、
  ① ページを整える（並べ替え・分割・トリミングなど。すぐ反映され、元に戻せる）
  ② 書き足して保存（ページ番号・透かし・墨消し・面付けなど。新しい PDF を作る）
の順に並べる。中身は PageOpsPanel / FinishPanel をそのまま入れる（フックは MainWindow が直接それぞれへ送る）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from pdftool.ui.panels.base import PanelBase
from pdftool.ui.panels.finish_panel import FinishPanel
from pdftool.ui.panels.pageops_panel import PageOpsPanel
from pdftool.ui.theme import ACCENT
from pdftool.ui.widgets import TargetPagesBox

if TYPE_CHECKING:
    from pdftool.ui.main_window import MainWindow


def _heading(title: str, note: str) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 8, 0, 2)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setStyleSheet(f"font-size: 15px; font-weight: bold; color: {ACCENT};")
    lay.addWidget(t)
    n = QLabel(note)
    n.setWordWrap(True)
    n.setStyleSheet("color: #666;")
    lay.addWidget(n)
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet("color: #d1d5db;")
    lay.addWidget(line)
    return box


class PageEditPanel(PanelBase):
    title = "ページ編集"

    @staticmethod
    def _build_save_bar(finish: FinishPanel) -> QWidget:
        """「プレビュー」「新しい PDF として保存」「キャンセル」と進み具合を、上に固定して置く。

        ボタン自体は FinishPanel の持ち物（押したときの処理はそちら）。置き場所だけここへ移す。
        """
        bar = QWidget()
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(4)
        row = QHBoxLayout()
        for b in (finish.preview_btn, finish.run_btn, finish.cancel_btn):
            row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(finish.progress)
        lay.addWidget(finish.status_label)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: #d1d5db;")
        lay.addWidget(line)
        return bar

    def reveal(self, widget: QWidget) -> None:
        """widget が見えるところまでスクロールする。"""
        self.scroll.ensureWidgetVisible(widget)

    def on_document_changed(self) -> None:
        self.target_box.refresh()

    def on_selection_changed(self, rows: list[int]) -> None:
        self.target_box.on_selection_changed(rows)
        self.finish.on_target_changed()

    def __init__(self, window: "MainWindow", pageops: PageOpsPanel, finish: FinishPanel, parent=None):
        super().__init__(window, parent)
        self.pageops = pageops
        self.finish = finish
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # 上部に固定する部分（スクロールしても隠れない）: 対象ページの選び方と、保存まわりのボタン
        self.target_box = TargetPagesBox(window)
        outer.addWidget(self.target_box)
        outer.addWidget(self._build_save_bar(finish))
        area = self.scroll = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(area)
        body = QWidget()
        area.setWidget(body)
        lay = QVBoxLayout(body)
        lay.addWidget(_heading(
            "① ページを整える",
            "並べ替え・分割・トリミングなど。押すとすぐサムネイルに反映され、Ctrl+Z で元に戻せます。"))
        lay.addWidget(pageops)
        lay.addWidget(_heading(
            "② 書き足して保存",
            "ページ番号・透かし・墨消し・面付けなど。設定を変えると、サムネイルに仕上がりが薄く表示されます。"
            "「新しい PDF として保存」で書き込みます。"))
        lay.addWidget(finish)
        lay.addStretch(1)
