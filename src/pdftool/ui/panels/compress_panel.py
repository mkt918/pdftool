"""圧縮パネル: 目標サイズ指定 / プリセットの2モードで、開いている PDF を圧縮する。

出力先は「元と同じフォルダ」に固定（PLAN.md §0 の確定事項）。
圧縮は常に元ファイル（ディスク上のオリジナル）を対象にする。編集中のページ操作
（回転・削除・並べ替え）は反映されない — 反映したい場合は先に保存してから圧縮する。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from pdftool.core.compress import (
    DEFAULT_MAX_TRIALS,
    CompressProgress,
    CompressResult,
    compress_preset,
    compress_to_target,
    format_size,
)
from pdftool.core.document import PdfDocument, PdfError
from pdftool.ui.compare_dialog import RENDER_DPI, CompareDialog
from pdftool.ui.panels.base import PanelBase
from pdftool.utils.tempfiles import origin_of
from pdftool.utils.worker import pil_to_qimage

if TYPE_CHECKING:
    from pdftool.ui.main_window import MainWindow


def _render_pair(src: Path, password: str | None, out: Path, row: int):
    """同じページの (圧縮前, 圧縮後) の画像（ワーカースレッドで呼ぶ）。"""
    with PdfDocument(src, password=password) as a, PdfDocument(out) as b:
        return (pil_to_qimage(a.render_page(row, dpi=RENDER_DPI)),
                pil_to_qimage(b.render_page(row, dpi=RENDER_DPI)))


class CompressPanel(PanelBase):
    title = "圧縮"

    def __init__(self, window: "MainWindow", parent=None):
        super().__init__(window, parent)
        self._worker = None
        self._last_output: Path | None = None
        self._compare_src: Path | None = None
        self._compare_sizes = ("", "")

        lay = QVBoxLayout(self)

        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setProperty("tone", "error")
        lay.addWidget(self.warning)
        self.note = QLabel()                    # 編集した文書では、圧縮の対象が画面の並びと違うことを知らせる
        self.note.setWordWrap(True)
        self.note.setProperty("tone", "warn")
        self.note.setVisible(False)
        lay.addWidget(self.note)
        self._seen_list = None
        self._opened_pages: tuple = ()

        mode_box = QGroupBox("方式")
        mode_lay = QVBoxLayout(mode_box)
        group = QButtonGroup(self)
        self.radio_target = QRadioButton("目標サイズを指定")
        self.radio_preset = QRadioButton("プリセット")
        self.radio_target.setChecked(True)
        group.addButton(self.radio_target)
        group.addButton(self.radio_preset)
        self.radio_target.toggled.connect(self._sync_mode)

        mode_lay.addWidget(self.radio_target)
        target_row = QHBoxLayout()
        self.target_spin = QDoubleSpinBox()
        self.target_spin.setRange(0.1, 500.0)
        self.target_spin.setValue(28.0)  # 例: 30MB制限のあるアップロード先を想定した既定値
        self.target_spin.setSuffix(" MB")
        target_row.addWidget(QLabel("目標:"))
        target_row.addWidget(self.target_spin)
        target_row.addStretch(1)
        mode_lay.addLayout(target_row)

        mode_lay.addWidget(self.radio_preset)
        preset_row = QHBoxLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("高品質", "high")
        self.preset_combo.addItem("標準", "standard")
        self.preset_combo.addItem("最小", "small")
        self.preset_combo.setCurrentIndex(1)
        preset_row.addWidget(self.preset_combo)
        preset_row.addStretch(1)
        mode_lay.addLayout(preset_row)
        lay.addWidget(mode_box)

        btn_row = QHBoxLayout()
        self.run_btn = QPushButton("圧縮を実行")
        self.run_btn.setProperty("role", "primary")
        self.run_btn.clicked.connect(self._run)
        btn_row.addWidget(self.run_btn)
        self.cancel_btn = QPushButton("キャンセル")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        btn_row.addWidget(self.cancel_btn)
        lay.addLayout(btn_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, DEFAULT_MAX_TRIALS)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

        self.compare_btn = QPushButton("圧縮前後を見比べる")
        self.compare_btn.setVisible(False)
        self.compare_btn.clicked.connect(self._compare)
        lay.addWidget(self.compare_btn)

        self.open_folder_btn = QPushButton("出力フォルダを開く")
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        lay.addWidget(self.open_folder_btn)

        lay.addStretch(1)
        self._sync_mode()
        self._update_gs_state()

    # -- 状態管理 -------------------------------------------------------
    def _sync_mode(self) -> None:
        is_target = self.radio_target.isChecked()
        self.target_spin.setEnabled(is_target and self.window_.gs_path is not None)
        self.preset_combo.setEnabled(not is_target and self.window_.gs_path is not None)

    def _update_gs_state(self) -> None:
        has_gs = self.window_.gs_path is not None
        self.warning.setText(
            "" if has_gs else "Ghostscript が見つかりません。README の手順でインストールしてください。"
        )
        for w in (self.radio_target, self.radio_preset):
            w.setEnabled(has_gs)
        self._sync_mode()
        self._update_run_enabled()

    def on_document_changed(self) -> None:
        self._update_gs_state()
        self._update_note()

    def _update_note(self) -> None:
        pl = self.window_.page_list
        if pl is not self._seen_list:                 # 開いた直後の並び（= 元のファイルのまま）を覚える
            self._seen_list = pl
            self._opened_pages = pl.pages if pl else ()
        edited = bool(pl) and pl.pages != self._opened_pages
        if edited:
            name = origin_of(pl[0].source_path).name
            self.note.setText(f"圧縮するのは「{name}」の元のファイルです。結合・回転・削除・並べ替えなどの編集は含まれません。"
                              "含めるには、先に「保存」して、保存したファイルを開いてから圧縮してください。")
        self.note.setVisible(edited)

    def _update_run_enabled(self) -> None:
        has_doc = self.window_.current_source() is not None
        has_gs = self.window_.gs_path is not None
        running = self._worker is not None
        self.run_btn.setEnabled(has_doc and has_gs and not running)

    def _set_running_ui(self, running: bool) -> None:
        """実行中は設定を変えても反映されない（開始時の値で走る）ので、触れないようにする。"""
        for w in (self.radio_target, self.radio_preset, self.target_spin, self.preset_combo):
            w.setEnabled(not running)
        if not running:
            self._update_gs_state()  # target/preset の排他状態を正しく戻す

    # -- 実行 -------------------------------------------------------------
    def _run(self) -> None:
        src = self.window_.current_source()
        if src is None:
            return
        # 圧縮は元のファイル全体が出力されるので、画面で削除したページの墨消しも対象にする
        whole = [r for r in self.window_.finish_panel.marked_refs() if r.source_path == src]
        if not self.window_.confirm_without_redactions(whole, "圧縮"):
            return
        self._set_running_ui(True)
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.open_folder_btn.setVisible(False)
        self.compare_btn.setVisible(False)
        self._compare_src = src
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_label.setText("圧縮を開始します…")

        if self.radio_target.isChecked():
            self._worker = self.window_.run_worker(
                compress_to_target, src, self.target_spin.value(),
                on_finished=self._on_finished, on_error=self._on_error,
                on_progress=self._on_progress, on_cancelled=self._on_cancelled,
            )
        else:
            self._worker = self.window_.run_worker(
                compress_preset, src, self.preset_combo.currentData(),
                on_finished=self._on_finished, on_error=self._on_error,
                on_progress=self._on_progress, on_cancelled=self._on_cancelled,
            )

    def _cancel(self) -> None:
        if self._worker:
            self._worker.cancel()
            self.status_label.setText("キャンセル中…")

    def _on_progress(self, p: CompressProgress) -> None:
        self.progress.setMaximum(p.max_trials)
        self.progress.setValue(p.trial)
        self.status_label.setText(p.message)

    def _reset_running_state(self) -> None:
        self._worker = None
        self.progress.setVisible(False)
        self.cancel_btn.setEnabled(False)
        self._set_running_ui(False)

    def _on_finished(self, result: CompressResult) -> None:
        self._reset_running_state()
        self._last_output = result.output_path
        self.open_folder_btn.setVisible(True)
        self.compare_btn.setVisible(True)
        self._compare_sizes = (format_size(result.original_size), format_size(result.output_size))
        msg = (
            f"完了: {format_size(result.original_size)} → {format_size(result.output_size)}"
            f"（{result.ratio:.0%}）/ {result.params.describe()} / {result.trials} 試行\n"
            f"出力: {result.output_path.name}"
        )
        if result.output_size >= result.original_size:
            msg += "\n※ 元のファイルより小さくなりませんでした。元のファイルをそのまま使ってください"
        if result.target_size is not None and not result.achieved:
            msg += "\n※ 目標サイズには届きませんでした（達成できた最小サイズです）"
        self.status_label.setText(msg)

    def _on_error(self, message: str, exc: object) -> None:
        self._reset_running_state()
        self.status_label.setText(f"エラー: {message}")

    def _on_cancelled(self, _partial=None) -> None:
        self._reset_running_state()
        self.status_label.setText("キャンセルしました")

    def _compare(self) -> None:
        """圧縮前と圧縮後の同じページを並べて見る（画質の確認）。"""
        src, out = self._compare_src, self._last_output
        if src is None or out is None:
            return
        password = self.window_.password_for(src)
        try:
            with PdfDocument(out) as doc:
                count = doc.page_count
        except PdfError as e:
            self.window_.show_error(e.message)
            return

        def request(row: int, on_ready) -> None:
            self.window_.run_worker(_render_pair, src, password, out, row, on_finished=on_ready, background=True)

        CompareDialog(count, request, *self._compare_sizes, parent=self.window_).show()

    def _open_output_folder(self) -> None:
        if self._last_output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_output.parent)))
