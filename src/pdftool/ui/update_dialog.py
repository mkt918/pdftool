"""自動更新の進み具合を見せるダイアログ（段階・ゲージ・速度・ひとこと解説）。

更新は「ダウンロード → 確認と展開 → 再起動して差し替え」の 3 段階。何をしているかを段階ごとに言葉で出す
（下の解説は、段階が変わるたびに「いま動いていること」へ差し替わる）。ダウンロード中は中止できる。
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

STAGES = ("ダウンロード", "確認と展開", "再起動して差し替え")

# 今アプリの裏で何が動いているかの説明（段階が変わるたびに差し替える。読み切れなくてよい）
NOW_CONNECT = "GitHub の Releases に接続して、新しい版のファイルを探しています。"
NOW_DOWNLOAD = "新しい版のファイルを GitHub から受信しています。受信した分は、配布元が示すハッシュ値（SHA256）と突き合わせます。"
NOW_EXTRACT = "受信が終わりました。ハッシュ値とサイズを確かめ、zip を、アプリのフォルダ内の一時フォルダ（_update）に展開しています。"
NOW_RESTART = ("いまのアプリを終了し、裏で動く小さなバッチが _internal と exe を新しい版に入れ替えます。"
               "失敗したときは元に戻して古い版を起動します。成功したら新しい版を起動します。")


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
        self._may_close = False
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        self.lbl_stage = QLabel()
        self.lbl_stage.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_stage.setMinimumHeight(self.fontMetrics().lineSpacing() * 3 + 6)   # 3 行目が切れないように
        lay.addWidget(self.lbl_stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        lay.addWidget(self.bar)
        self.lbl_detail = QLabel("接続しています…")
        lay.addWidget(self.lbl_detail)
        self.lbl_tip = QLabel(NOW_CONNECT)
        self.lbl_tip.setWordWrap(True)
        self.lbl_tip.setStyleSheet("color: #555;")
        self.lbl_tip.setMinimumHeight(self.fontMetrics().lineSpacing() * 4 + 6)     # 説明文は最大 4 行
        self.lbl_tip.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.lbl_tip)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_cancel = QPushButton("中止")
        self.btn_cancel.clicked.connect(self._on_cancel)
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        self._set_stage(0)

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
            self.lbl_tip.setText(NOW_EXTRACT)
            self.btn_cancel.setEnabled(False)
            return
        self.lbl_tip.setText(NOW_DOWNLOAD)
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
        self.bar.setRange(0, 0)
        self.btn_cancel.setEnabled(False)
        self.lbl_detail.setText("アプリをいったん閉じて、新しい版に差し替えます。まもなく自動で起動します…")
        self.lbl_tip.setText(NOW_RESTART)

    # --- 内部 -----------------------------------------------------------
    def _on_cancel(self) -> None:
        self.btn_cancel.setEnabled(False)
        self.lbl_detail.setText("中止しています…")
        self.cancel_requested.emit()

    def allow_close(self) -> None:
        """アプリの終了（QApplication.quit）を妨げないようにする。閉じられないダイアログが残ると終了が取り消される。"""
        self._may_close = True

    def reject(self) -> None:                       # Esc で勝手に閉じない（中止は「中止」ボタンで）
        if self._may_close:
            super().reject()
