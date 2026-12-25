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
from pdftool.ui.widgets import TargetPagesBox

if TYPE_CHECKING:
    from pdftool.ui.main_window import MainWindow


def _heading(title: str, note: str) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 8, 0, 2)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setProperty("role", "title")
    lay.addWidget(t)
    n = QLabel(note)
    n.setWordWrap(True)
    n.setProperty("tone", "muted")
    lay.addWidget(n)
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setProperty("role", "hline")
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
        lay.setContentsMargins(10, 0, 10, 4)      # 上の「対象ページ」の枠と左右をそろえる
        lay.setSpacing(4)
        row = QHBoxLayout()
        for b in (finish.preview_btn, finish.run_btn, finish.cancel_btn):
            row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(finish.progress)
        lay.addWidget(finish.status_label)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setProperty("role", "hline")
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
        holder = QWidget()                      # 他のパネルと左右の余白を揃える（枠そのものに余白を付けると見出しが重なる）
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(10, 0, 10, 0)
        hl.addWidget(self.target_box)
        outer.addWidget(holder)
        self.save_bar = self._build_save_bar(finish)
        outer.addWidget(self.save_bar)
        area = self.scroll = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(area)
        body = QWidget()
        area.setWidget(body)
        lay = QVBoxLayout(body)
        self.head1 = _heading(
            "① ページを整える",
            "並べ替え・分割・トリミングなど。押すとすぐサムネイルに反映され、Ctrl+Z で元に戻せます。")
        lay.addWidget(self.head1)
        lay.addWidget(pageops)
        self.head2 = _heading(
            "② 書き足して保存",
            "ページ番号・透かし・墨消し・面付けなど。設定を変えると、サムネイルに仕上がりが薄く表示されます。"
            "「新しい PDF として保存」で書き込みます。")
        lay.addWidget(self.head2)
        lay.addWidget(finish)
        lay.addStretch(1)
        finish.target_label.setVisible(False)    # 同じ内容が上の「対象ページ」に出るので重ねない

        # リボンで選んだ項目だけを出すための、項目ごとの部品の一覧
        po, fi = pageops, finish
        self._ops_sections = {"insert": [po.insert_box], "split": [po.split_box], "halve": [po.halve_box],
                              "blank": [po.blank_group], "trim": [po.trim_group]}
        self._finish_sections = {"number": [fi.num_box], "watermark": [fi.wm_box], "label": [fi.lb_box],
                                 "redact": [fi.rd_box], "ink": [fi.ink_box], "impose": [fi.im_box]}
        self._ops_sections["ops_all"] = [w for k in ("insert", "split", "halve", "blank", "trim")
                                         for w in self._ops_sections[k]]
        self._finish_sections["finish_all"] = [w for k in ("number", "watermark", "label", "redact", "ink", "impose")
                                               for w in self._finish_sections[k]]
        self.section: str | None = None

    def show_section(self, key: str | None) -> None:
        """リボンで選んだ項目の設定だけを出す。None なら全部（見出し付き）。

        ops_all / finish_all は、それぞれ「ページを整える」「書き足し」の項目をすべて出す。
        保存のボタン（プレビュー・新しい PDF として保存・キャンセル）は、書き足し系のときだけ出す。
        """
        self.section = key
        pageops, finish = self.pageops, self.finish
        every_ops = [w for k, v in self._ops_sections.items() if k != "ops_all" for w in v]
        every_fin = [w for k, v in self._finish_sections.items() if k != "finish_all" for w in v]
        if key is None:
            for w in every_ops + every_fin:
                w.setVisible(True)
            self.head1.setVisible(True)
            self.head2.setVisible(True)
            finish.intro.setVisible(True)
            self.save_bar.setVisible(True)
            return
        chosen = set(self._ops_sections.get(key, []) + self._finish_sections.get(key, []))
        for w in every_ops + every_fin:
            w.setVisible(w in chosen)
        is_finish = key in self._finish_sections
        self.head1.setVisible(False)
        self.head2.setVisible(False)
        finish.intro.setVisible(False)
        self.save_bar.setVisible(is_finish)
        self.scroll.verticalScrollBar().setValue(0)
