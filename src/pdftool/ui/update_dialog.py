"""自動更新の進み具合を見せるダイアログ（段階・ゲージ・速度・ひとこと解説）。

更新は「ダウンロード → 確認と展開 → 再起動して差し替え」の 3 段階。何をしているかを段階ごとに言葉で出し、
待っている間は解説（tips）を数秒おきに切り替える。ダウンロード中は中止できる。
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

STAGES = ("ダウンロード", "確認と展開", "再起動して差し替え")

TIPS = (
    "更新しても、開いている PDF や設定は消えません。原本のファイルにも触れません。",
    "ダウンロードしたファイルは、配布元が示すハッシュ値と照合して、壊れていないことを確かめています。",
    "新しい版は、いまのアプリのフォルダの中の一時フォルダ（_update）に展開してから差し替えます。",
    "差し替えに失敗したときは、自動で元の版に戻して起動し直します。",
    "更新の内容は、Release のページ（GitHub）で読めます。",
    "終わると自動で再起動します。このダイアログは閉じなくて大丈夫です。",
)


def format_size(n: float) -> str:
    return f"{n / (1024 * 1024):.1f} MB"


def stage_lines(current: int) -> str:
    """段階の一覧。済み ✓ / 今 ● / これから ○。"""
    marks = ["✓" if i < current else "●" if i == current else "○" for i in range(len(STAGES))]
    return "\n".join(f"{m}  {i + 1}. {s}" for i, (m, s) in enumerate(zip(marks, STAGES)))


class UpdateDialog(QDialog):
    cancel_requested = Signal()

    def __init__(self, version: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"v{version} に更新しています")
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self._t0 = time.monotonic()
        self._tip = 0
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        self.lbl_stage = QLabel()
        self.lbl_stage.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.lbl_stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        lay.addWidget(self.bar)
        self.lbl_detail = QLabel("接続しています…")
        lay.addWidget(self.lbl_detail)
        self.lbl_tip = QLabel(TIPS[0])
        self.lbl_tip.setWordWrap(True)
        self.lbl_tip.setStyleSheet("color: #555;")
        lay.addWidget(self.lbl_tip)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_cancel = QPushButton("中止")
        self.btn_cancel.clicked.connect(self._on_cancel)
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        self._set_stage(0)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._next_tip)
        self._timer.start(5000)

    # --- 進み具合 -------------------------------------------------------
    def _set_stage(self, i: int) -> None:
        self._stage = i
        self.lbl_stage.setText(stage_lines(i))

    def on_progress(self, p: object) -> None:
        """Worker の progress。(落とした量, 全体) か、段階名の文字列。"""
        if p == "extract":
            self._set_stage(1)
            self.bar.setRange(0, 0)                  # 長さが読めない処理は行き来する表示
            self.lbl_detail.setText("ダウンロードを確認し、新しい版を展開しています…")
            self.btn_cancel.setEnabled(False)
            return
        done, total = p                                 # type: ignore[misc]
        if total:
            self.bar.setRange(0, 100)
            self.bar.setValue(min(100, done * 100 // total))
        else:
            self.bar.setRange(0, 0)
        dt = max(time.monotonic() - self._t0, 0.001)
        speed = done / dt
        text = f"{format_size(done)}" + (f" / {format_size(total)}" if total else "")
        text += f"　{format_size(speed)}/秒"
        if total and speed > 0 and done < total:
            text += f"　あと約 {int((total - done) / speed) + 1} 秒"
        self.lbl_detail.setText(text)

    def show_restarting(self) -> None:
        self._set_stage(2)
        self._timer.stop()
        self.bar.setRange(0, 0)
        self.btn_cancel.setEnabled(False)
        self.lbl_detail.setText("アプリをいったん閉じて、新しい版に差し替えます。まもなく自動で起動します…")
        self.lbl_tip.setText("数秒かかります。画面が一度消えますが、そのままお待ちください。")

    # --- 内部 -----------------------------------------------------------
    def _next_tip(self) -> None:
        self._tip = (self._tip + 1) % len(TIPS)
        self.lbl_tip.setText(TIPS[self._tip])

    def _on_cancel(self) -> None:
        self.btn_cancel.setEnabled(False)
        self.lbl_detail.setText("中止しています…")
        self.cancel_requested.emit()

    def reject(self) -> None:                       # Esc で勝手に閉じない（中止は「中止」ボタンで）
        pass
