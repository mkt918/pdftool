"""バッチパネル: フォルダ内の PDF をまとめて圧縮 or 画像書き出しする。

対応する操作は圧縮と画像書き出しの2つ（ページ操作はバッチ対象外）。
現在開いているドキュメントとは独立に、指定フォルダに対して動く。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pdftool.core.batch import (
    BatchProgress,
    BatchResult,
    batch_compress,
    batch_export,
    compress_targets,
    list_pdfs,
)
from pdftool.core.compress import format_size
from pdftool.core.export import ExportOptions
from pdftool.ui.panels.base import PanelBase
from pdftool.ui import theme

if TYPE_CHECKING:
    from pdftool.ui.main_window import MainWindow


class BatchPanel(PanelBase):
    title = "バッチ"

    def __init__(self, window: "MainWindow", parent=None):
        super().__init__(window, parent)
        self._worker = None
        self._target_folder: Path | None = None
        self._found: list[Path] | None = None      # 指定フォルダの PDF（None は数えている途中）
        self._counter = None                       # 数えているワーカー
        self._count_id = 0                         # 古い数え直しの結果を捨てるための番号

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()                 # 低い画面でも、部品がつぶれずウィンドウも小さくできるように
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)

        intro = QLabel(
            "現在開いている PDF とは関係なく、指定したフォルダの中身をまとめて処理します。"
        )
        intro.setWordWrap(True)
        intro.setProperty("tone", "muted")
        lay.addWidget(intro)

        folder_box = QGroupBox("① 対象フォルダ")
        folder_lay = QVBoxLayout(folder_box)
        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("処理するフォルダを選んでください")
        folder_row.addWidget(self.folder_edit)
        self.browse_btn = QPushButton("参照…")
        self.browse_btn.clicked.connect(self._browse)
        folder_row.addWidget(self.browse_btn)
        folder_lay.addLayout(folder_row)
        self.recursive_check = QCheckBox("サブフォルダも対象にする")
        folder_lay.addWidget(self.recursive_check)
        self.folder_status_label = QLabel()
        self.folder_status_label.setWordWrap(True)
        folder_lay.addWidget(self.folder_status_label)
        lay.addWidget(folder_box)

        mode_box = QGroupBox("② 処理内容")
        mode_lay = QVBoxLayout(mode_box)
        self.radio_compress = QRadioButton("圧縮")
        self.radio_export = QRadioButton("画像書き出し")
        self.radio_compress.setChecked(True)
        mode_lay.addWidget(self.radio_compress)
        mode_lay.addWidget(self.radio_export)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_compress_options())
        self.stack.addWidget(self._build_export_options())
        mode_lay.addWidget(self.stack)
        self.radio_compress.toggled.connect(lambda on: self.stack.setCurrentIndex(0 if on else 1))
        lay.addWidget(mode_box)

        btn_row = QHBoxLayout()
        self.run_btn = QPushButton("③ この内容で実行")
        self.run_btn.setProperty("role", "primary")
        self.run_btn.clicked.connect(self._run)
        btn_row.addWidget(self.run_btn)
        self.cancel_btn = QPushButton("キャンセル")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        btn_row.addWidget(self.cancel_btn)
        lay.addLayout(btn_row)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["ファイル名", "元サイズ", "後サイズ", "結果"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(180)
        lay.addWidget(self.table, 1)

        self.open_folder_btn = QPushButton("フォルダを開く")
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_target_folder)
        lay.addWidget(self.open_folder_btn)

        # 何が起きるか（対象件数・実行内容）を先に見せる。実行してから気づくより分かりやすいので。
        self.folder_edit.textChanged.connect(self._recount)
        self.recursive_check.toggled.connect(self._recount)
        for w in (self.radio_compress, self.radio_export, self.c_radio_target, self.c_radio_preset):
            w.toggled.connect(self._update_summary)
        self.c_target_spin.valueChanged.connect(self._update_summary)
        self.c_preset_combo.currentIndexChanged.connect(self._update_summary)
        self.e_dpi_spin.valueChanged.connect(self._update_summary)
        self.e_fmt_combo.currentIndexChanged.connect(self._update_summary)
        self._update_summary()

    # -- サブオプション -----------------------------------------------------
    def _build_compress_options(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.c_radio_target = QRadioButton("目標サイズ")
        self.c_radio_preset = QRadioButton("プリセット")
        self.c_radio_target.setChecked(True)
        lay.addWidget(self.c_radio_target)
        row1 = QHBoxLayout()
        self.c_target_spin = QDoubleSpinBox()
        self.c_target_spin.setRange(0.1, 500.0)
        self.c_target_spin.setValue(28.0)  # 例: 30MB制限のあるアップロード先を想定した既定値
        self.c_target_spin.setSuffix(" MB")
        row1.addWidget(QLabel("目標:"))
        row1.addWidget(self.c_target_spin)
        row1.addStretch(1)
        lay.addLayout(row1)
        lay.addWidget(self.c_radio_preset)
        row2 = QHBoxLayout()
        self.c_preset_combo = QComboBox()
        self.c_preset_combo.addItem("高品質", "high")
        self.c_preset_combo.addItem("標準", "standard")
        self.c_preset_combo.addItem("最小", "small")
        self.c_preset_combo.setCurrentIndex(1)
        row2.addWidget(self.c_preset_combo)
        row2.addStretch(1)
        lay.addLayout(row2)
        self.c_radio_target.toggled.connect(
            lambda on: (self.c_target_spin.setEnabled(on), self.c_preset_combo.setEnabled(not on))
        )
        return w

    def _build_export_options(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setContentsMargins(0, 0, 0, 0)
        self.e_dpi_spin = QSpinBox()
        self.e_dpi_spin.setRange(30, 600)
        self.e_dpi_spin.setValue(200)
        form.addRow("解像度(dpi):", self.e_dpi_spin)
        self.e_fmt_combo = QComboBox()
        self.e_fmt_combo.addItem("PNG", "png")
        self.e_fmt_combo.addItem("JPEG", "jpg")
        form.addRow("形式:", self.e_fmt_combo)
        return w

    def _browse(self) -> None:
        start = self.window_.settings.value("last_batch_dir", "")
        d = QFileDialog.getExistingDirectory(self, "処理するフォルダを選ぶ", start)
        if d:
            self.folder_edit.setText(d)  # -> _recount が textChanged 経由で呼ばれる
            self.window_.settings.setValue("last_batch_dir", d)

    def _recount(self, *_args) -> None:
        """指定フォルダの PDF を裏で数え直す（大きなフォルダでも画面を止めない）。"""
        if self._counter is not None:
            self._counter.cancel()
            self._counter = None
        self._count_id += 1
        self._found = None
        folder = self.folder_edit.text().strip()
        if folder and Path(folder).is_dir():
            number = self._count_id

            def done(pdfs, error: str = "") -> None:
                if number != self._count_id:
                    return
                self._counter = None
                self._found = pdfs
                self._update_summary()
                if error:
                    self._show_summary(f"⚠ フォルダを調べられません: {error}", "error", False)

            self._counter = self.window_.run_worker(
                list_pdfs, Path(folder), self.recursive_check.isChecked(),
                on_finished=done, on_error=lambda msg, _e: done([], msg), background=True,
            )
        self._update_summary()

    def _show_summary(self, text: str, tone: str, runnable: bool) -> None:
        self.folder_status_label.setText(text)
        theme.set_tone(self.folder_status_label, tone)
        self.run_btn.setEnabled(runnable)

    def _update_summary(self, *_args) -> None:
        """フォルダの状態と、実行すると何件・何をするかを実行前に一目でわかるようにする。"""
        if self._worker is not None:
            return  # 実行中は入力欄がロックされているのでそのまま
        folder = self.folder_edit.text().strip()
        if not folder:
            self._show_summary("フォルダを指定すると、対象件数がここに表示されます", "muted", False)
            return
        if not Path(folder).is_dir():
            self._show_summary("⚠ フォルダが見つかりません", "error", False)
            return
        if self._found is None:
            self._show_summary("PDF を数えています…", "muted", False)
            return
        if not self._found:
            self._show_summary("⚠ このフォルダに PDF が見つかりません", "error", False)
            return
        compressing = self.radio_compress.isChecked()
        pdfs = compress_targets(self._found) if compressing else self._found
        skipped = len(self._found) - len(pdfs)
        note = f"\n前回の圧縮結果 {skipped} 件は対象外です" if skipped else ""
        if not pdfs:
            self._show_summary(f"⚠ 圧縮する PDF がありません{note}", "error", False)
            return
        if compressing and self.window_.gs_path is None:
            self._show_summary(
                f"{len(pdfs)} 件の PDF が見つかりました（⚠ Ghostscript未検出のため圧縮はできません）{note}",
                "error", False)
            return

        if compressing:
            mode = "圧縮"
            detail = (
                f"目標 {self.c_target_spin.value():.0f}MB以下"
                if self.c_radio_target.isChecked()
                else f"プリセット「{self.c_preset_combo.currentText()}」"
            )
        else:
            mode = "画像書き出し"
            detail = f"{self.e_dpi_spin.value()}dpi・{self.e_fmt_combo.currentText()}"
        self._show_summary(f"✓ {len(pdfs)} 件の PDF を{mode}します（{detail}）{note}", "ok", True)

    # -- 実行 -------------------------------------------------------------
    def _run(self) -> None:
        folder = self.folder_edit.text().strip()
        if not folder:
            self.window_.show_error("フォルダを指定してください")
            return
        folder_path = Path(folder)
        if not folder_path.is_dir():
            self.window_.show_error(f"フォルダが見つかりません: {folder}")
            return
        if self.radio_compress.isChecked() and self.window_.gs_path is None:
            self.window_.show_error("Ghostscript が見つかりません。README の手順でインストールしてください。")
            return

        self.table.setRowCount(0)
        self.open_folder_btn.setVisible(False)
        self._set_running_ui(True)
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_label.setText("開始します…")
        self._target_folder = folder_path

        if self.radio_compress.isChecked():
            kwargs = (
                {"target_mb": self.c_target_spin.value()}
                if self.c_radio_target.isChecked()
                else {"preset": self.c_preset_combo.currentData()}
            )
            self._worker = self.window_.run_worker(
                batch_compress, folder_path,
                recursive=self.recursive_check.isChecked(), **kwargs,
                on_finished=self._on_finished, on_error=self._on_error,
                on_progress=self._on_progress, on_cancelled=self._on_cancelled,
            )
        else:
            options = ExportOptions(dpi=self.e_dpi_spin.value(), fmt=self.e_fmt_combo.currentData())
            self._worker = self.window_.run_worker(
                batch_export, folder_path, options=options,
                recursive=self.recursive_check.isChecked(),
                on_finished=self._on_finished, on_error=self._on_error,
                on_progress=self._on_progress, on_cancelled=self._on_cancelled,
            )

    def _cancel(self) -> None:
        if self._worker:
            self._worker.cancel()
            self.status_label.setText("キャンセル中…")

    def _on_progress(self, p: BatchProgress) -> None:
        self.progress.setMaximum(p.total)
        self.progress.setValue(p.index)
        self.status_label.setText(p.message)

    def _fill_table(self, result: BatchResult) -> None:
        self.table.setRowCount(len(result.items))
        for row, item in enumerate(result.items):
            self.table.setItem(row, 0, QTableWidgetItem(item.path.name))
            self.table.setItem(row, 1, QTableWidgetItem(format_size(item.original_size)))
            self.table.setItem(row, 2, QTableWidgetItem(
                format_size(item.output_size) if item.output_size is not None else "-"
            ))
            self.table.setItem(row, 3, QTableWidgetItem("OK" if item.ok else item.message))
            for col in (0, 3):                    # 列からはみ出した文は、マウスを乗せると全部読める
                cell = self.table.item(row, col)
                cell.setToolTip(cell.text())

    def _set_running_ui(self, running: bool) -> None:
        """実行中は設定を変えても反映されない（開始時の値で走る）ので、触れないようにする。"""
        for w in (
            self.folder_edit, self.browse_btn, self.recursive_check, self.radio_compress, self.radio_export,
            self.c_radio_target, self.c_radio_preset, self.c_target_spin, self.c_preset_combo,
            self.e_dpi_spin, self.e_fmt_combo,
        ):
            w.setEnabled(not running)
        if not running:
            self.c_target_spin.setEnabled(self.c_radio_target.isChecked())
            self.c_preset_combo.setEnabled(self.c_radio_preset.isChecked())

    def _reset_running_state(self) -> None:
        self._worker = None
        self.cancel_btn.setEnabled(False)
        self.progress.setVisible(False)
        self._set_running_ui(False)
        self._recount()  # 出力が増えているので数え直し、run_btn の有効/無効も現在の状態に合わせる

    def _on_finished(self, result: BatchResult) -> None:
        self._reset_running_state()
        self._fill_table(result)
        self.status_label.setText(
            f"完了: 成功 {result.ok_count} / 失敗 {result.fail_count}（全 {len(result.items)} 件）"
        )
        self.open_folder_btn.setVisible(True)

    def _on_error(self, message: str, exc: object) -> None:
        self._reset_running_state()
        self.status_label.setText(f"エラー: {message}")

    def _on_cancelled(self, partial: BatchResult | None = None) -> None:
        self._reset_running_state()
        if partial is not None and partial.items:
            self._fill_table(partial)
            self.status_label.setText(
                f"キャンセルしました（完了: 成功 {partial.ok_count} / 失敗 {partial.fail_count}）"
            )
            self.open_folder_btn.setVisible(True)
        else:
            self.status_label.setText("キャンセルしました")

    def _open_target_folder(self) -> None:
        if self._target_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._target_folder)))
