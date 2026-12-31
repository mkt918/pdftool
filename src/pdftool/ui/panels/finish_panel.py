"""仕上げパネル: ページ番号・透かし・ラベルの追加、墨消し、面付け（2in1/4in1）をして新しい PDF に保存する。

現在の並び・回転・トリミングを反映して、元の PDF は変えずに新規ファイルを作る。
出力先は元ファイルと同じ場所（日付_元名_stamped.pdf / _redacted.pdf / _2in1.pdf …）。
墨消しの範囲は PageRef ごとに持つ（ui/redact_dialog.py）。保存時に「何ページ目か」へ直して core に渡す。
プレビューは先頭ページ（スタンプを付ける最初のページ）を一時ファイルに作って表示する。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pdftool.core.compress import format_size
from pdftool.core.document import PdfDocument
from pdftool.core.impose import PAPER_SIZES_MM, PRESETS, ImposeSpec, impose_pages
from pdftool.core.ink import Stroke
from pdftool.core.pageops import PageRef, WriteProgress, write_pages
from pdftool.core.redact import Rect
from pdftool.core.stamp import (
    POSITION_LABELS,
    POSITIONS,
    TextStamp,
    label_stamp,
    page_number_stamp,
    watermark_stamp,
)
from pdftool.ui import overlay
from pdftool.ui.panels.base import PanelBase
from pdftool.ui.preview_dialog import PagePreviewDialog
from pdftool.ui.redact_dialog import RedactDialog
from pdftool.utils import naming, tempfiles
from pdftool.utils.worker import pil_to_qimage

if TYPE_CHECKING:
    from pdftool.ui.main_window import MainWindow

COLORS = {
    "グレー": (128, 128, 128),
    "赤": (200, 0, 0),
    "青": (0, 60, 200),
    "黒": (0, 0, 0),
}
NUMBER_FORMATS = ["{n}", "- {n} -", "{n} / {total}", "P.{n}", "第{n}ページ"]


# ---------------------------------------------------------------------------
# 出力の生成（ワーカースレッドから呼ぶ純粋な関数）
# ---------------------------------------------------------------------------
def build_output(
    refs: Sequence[PageRef],
    dest: Path,
    stamps: Sequence[TextStamp],
    impose: ImposeSpec | None,
    passwords: dict[Path, str] | None = None,
    redactions: dict[int, Sequence[Rect]] | None = None,
    inks: dict[int, Sequence[Stroke]] | None = None,
    progress=None,
    cancel=None,
) -> Path:
    if impose is not None:
        return impose_pages(refs, dest, impose, passwords, stamps=stamps or None, redactions=redactions or None,
                            inks=inks or None, progress=progress, cancel=cancel)
    return write_pages(refs, dest, passwords, stamps=stamps or None, redactions=redactions or None,
                       inks=inks or None, progress=progress, cancel=cancel)


def _page_of(ref: PageRef) -> tuple[Path, int]:
    """元のどのページか（回転・トリミングが違っても同じ）。"""
    return ref.source_path, ref.source_index


def marks_by_index(refs: Sequence[PageRef], marks: dict) -> dict:
    """PageRef ごとの指定（墨消しの範囲・書き込みの線）を、refs の何番目かへ直す。"""
    return {i: marks[r] for i, r in enumerate(refs) if marks.get(r)}


def render_preview(
    refs: Sequence[PageRef],
    stamps: Sequence[TextStamp],
    impose: ImposeSpec | None,
    passwords: dict[Path, str] | None = None,
    marks: dict[PageRef, Sequence[Rect]] | None = None,
    inks: dict[PageRef, Sequence[Stroke]] | None = None,
):
    """先頭の出力ページ（面付けなら先頭の 1 枚）を作ってレンダリングした QImage を返す。

    スタンプが無く墨消し・書き込みだけなら、その最初のページを見せる。
    """
    marks, inks = marks or {}, inks or {}
    skip = min((s.skip_first for s in stamps), default=0)
    if not stamps and (marks or inks):
        skip = next((i for i, r in enumerate(refs) if marks.get(r) or inks.get(r)), 0)
    per = impose.per_sheet if impose else 1
    if impose:
        skip -= skip % per                  # 面付けは用紙の区切りから
    sample = list(refs[skip: skip + per]) or list(refs[:per])
    shifted = [replace(s, skip_first=max(0, s.skip_first - skip)) for s in stamps]
    tmp = tempfiles.new_subdir() / "preview.pdf"
    out = build_output(sample, tmp, shifted, impose, passwords,
                       marks_by_index(sample, marks), marks_by_index(sample, inks))
    with PdfDocument(out) as doc:
        return pil_to_qimage(doc.render_page(0, dpi=90))


class FinishPanel(PanelBase):
    title = "仕上げ"
    marks_edited = Signal()     # 墨消しの範囲指定を利用者が直した（元に戻す履歴に積む合図）

    def __init__(self, window: "MainWindow", parent: QWidget | None = None, *, scroll: bool = True):
        super().__init__(window, parent)
        self._active = True       # このパネルのあるタブが表示中か（サムネイルへの重ね表示の出し入れに使う）
        self._worker = None
        self._last_output: Path | None = None
        self._saving_inks = False
        self._saved_inks: dict = {}            # いま保存している書き込み（保存中の書き足し・外れた線の判定用）
        self._marks: dict[PageRef, tuple[Rect, ...]] = {}
        self._saving_marks: dict = {}          # いま保存している墨消しの指定
        self._saved_marks: dict = {}           # 保存し終えた墨消しの指定（閉じるときの確認に使う）
        self._marks_undo: list[dict] = []      # 墨消しの指定を直す前の状態（元に戻す用）
        self._marks_redo: list[dict] = []

        lay = self._body_layout(scroll)

        intro = QLabel(
            "ページ番号・透かし・ラベルの追加や墨消し、2in1/4in1の面付けをして、新しい PDF として保存します。"
            "今の並び・回転・トリミングが反映され、元の PDF は変わりません。"
        )
        intro.setWordWrap(True)
        intro.setProperty("tone", "muted")
        self.intro = intro
        lay.addWidget(intro)
        self.target_label = QLabel()
        lay.addWidget(self.target_label)

        lay.addWidget(self._build_page_number())
        lay.addWidget(self._build_watermark())
        lay.addWidget(self._build_label())
        lay.addWidget(self._build_redact())
        lay.addWidget(self._build_ink())
        lay.addWidget(self._build_impose())

        btns = QHBoxLayout()
        self.preview_btn = QPushButton("プレビュー")
        self.preview_btn.setToolTip("先頭ページの仕上がりを確認します（ファイルは作りません）")
        self.preview_btn.clicked.connect(self._preview)
        btns.addWidget(self.preview_btn)
        self.run_btn = QPushButton("新しい PDF として保存")
        self.run_btn.setProperty("role", "primary")
        self.run_btn.clicked.connect(self._run)
        btns.addWidget(self.run_btn)
        lay.addLayout(btns)
        self.cancel_btn = QPushButton("キャンセル")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        lay.addWidget(self.cancel_btn)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)
        self.open_folder_btn = QPushButton("出力フォルダを開く")
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        lay.addWidget(self.open_folder_btn)
        lay.addStretch(1)
        self._connect_overlay()
        self._update_state()

    # -- サムネイルへの重ね表示（設定を動かすたびに、仕上がりの位置・大きさを見せる） -------------
    def _connect_overlay(self) -> None:
        for box in (self.num_box, self.wm_box, self.lb_box, self.im_box):
            box.toggled.connect(self._refresh_overlay)
        for w in (self.num_fmt, self.num_pos, self.wm_color, self.lb_pos, self.lb_color, self.im_layout):
            sig = getattr(w, "currentIndexChanged", None)
            sig.connect(self._refresh_overlay)
        self.num_fmt.editTextChanged.connect(self._refresh_overlay)
        for w in (self.num_size, self.num_start, self.num_skip, self.wm_size, self.wm_opacity,
                  self.wm_angle, self.lb_size):
            w.valueChanged.connect(self._refresh_overlay)
        for w in (self.wm_text, self.lb_text):
            w.textChanged.connect(self._refresh_overlay)
        self.lb_border.toggled.connect(self._refresh_overlay)

    def on_activated(self, active: bool) -> None:
        self._active = active
        self._refresh_overlay()

    def _refresh_overlay(self, *_args) -> None:
        model = self.window_.model
        if not self._active or self.window_.page_list is None:
            model.set_decorator("finish", None)
            return
        stamps = self._collect_stamps(lenient=True)      # 入力の途中（文字が空など）のスタンプは出さないだけ
        impose = self._collect_impose()
        if not stamps and impose is None:
            model.set_decorator("finish", None)
            return

        def decorate(row, ref, pm, width_pt):
            total = len(model.page_list)
            out = overlay.paint_stamps(pm, stamps, row, total, width_pt) if stamps else pm
            if impose is not None:
                out = overlay.paint_sheet_badge(out, row // impose.per_sheet + 1, row % impose.per_sheet + 1,
                                                impose.per_sheet)
            return out

        model.set_decorator("finish", decorate)

    # -- 構築 ---------------------------------------------------------------
    @staticmethod
    def _checkable_box(title: str, checked: bool) -> QGroupBox:
        box = QGroupBox(title)
        box.setCheckable(True)
        box.setChecked(checked)
        return box

    @staticmethod
    def _position_combo(positions: Sequence[str], default: str) -> QComboBox:
        c = QComboBox()
        for p in positions:
            c.addItem(POSITION_LABELS[p], p)
        c.setCurrentIndex(c.findData(default))
        return c

    @staticmethod
    def _color_combo(default: str) -> QComboBox:
        c = QComboBox()
        for name, rgb in COLORS.items():
            c.addItem(name, rgb)
        c.setCurrentIndex(c.findText(default))
        return c

    def _build_page_number(self) -> QGroupBox:
        self.num_box = self._checkable_box("ページ番号を入れる", False)
        f = QFormLayout(self.num_box)
        self.num_fmt = QComboBox()
        self.num_fmt.setEditable(True)
        self.num_fmt.addItems(NUMBER_FORMATS)
        self.num_fmt.setToolTip("{n} が番号、{total} が総ページ数。自由に書き換えられます")
        f.addRow("書式:", self.num_fmt)
        self.num_pos = self._position_combo([p for p in POSITIONS if p != "center"], "bottom-center")
        f.addRow("位置:", self.num_pos)
        self.num_size = QDoubleSpinBox()
        self.num_size.setRange(6, 48)
        self.num_size.setValue(10)
        self.num_size.setSuffix(" pt")
        f.addRow("大きさ:", self.num_size)
        self.num_start = QSpinBox()
        self.num_start.setRange(0, 9999)
        self.num_start.setValue(1)
        f.addRow("開始番号:", self.num_start)
        self.num_skip = QSpinBox()
        self.num_skip.setRange(0, 999)
        self.num_skip.setToolTip("表紙など、先頭の何ページには付けないか（その次のページが開始番号になります）")
        f.addRow("先頭の除外ページ数:", self.num_skip)
        return self.num_box

    def _build_watermark(self) -> QGroupBox:
        self.wm_box = self._checkable_box("透かしを入れる", False)
        f = QFormLayout(self.wm_box)
        self.wm_text = QLineEdit("社外秘")
        f.addRow("文字:", self.wm_text)
        self.wm_size = QDoubleSpinBox()
        self.wm_size.setRange(20, 300)
        self.wm_size.setValue(80)
        self.wm_size.setSuffix(" pt")
        f.addRow("大きさ:", self.wm_size)
        self.wm_opacity = QSpinBox()
        self.wm_opacity.setRange(3, 100)
        self.wm_opacity.setValue(15)
        self.wm_opacity.setSuffix(" %")
        self.wm_opacity.setToolTip("小さいほど薄くなります（本文が読めるよう 10〜20% 程度がおすすめ）")
        f.addRow("濃さ:", self.wm_opacity)
        self.wm_angle = QSpinBox()
        self.wm_angle.setRange(-90, 90)
        self.wm_angle.setValue(45)
        self.wm_angle.setSuffix(" °")
        f.addRow("角度:", self.wm_angle)
        self.wm_color = self._color_combo("グレー")
        f.addRow("色:", self.wm_color)
        return self.wm_box

    def _build_label(self) -> QGroupBox:
        self.lb_box = self._checkable_box("ラベル（スタンプ）を入れる", False)
        f = QFormLayout(self.lb_box)
        self.lb_text = QLineEdit("配布用")
        f.addRow("文字:", self.lb_text)
        self.lb_pos = self._position_combo(POSITIONS, "top-right")
        f.addRow("位置:", self.lb_pos)
        self.lb_size = QDoubleSpinBox()
        self.lb_size.setRange(6, 72)
        self.lb_size.setValue(14)
        self.lb_size.setSuffix(" pt")
        f.addRow("大きさ:", self.lb_size)
        self.lb_color = self._color_combo("赤")
        f.addRow("色:", self.lb_color)
        self.lb_border = QCheckBox("枠で囲む")
        self.lb_border.setChecked(True)
        f.addRow(self.lb_border)
        return self.lb_box

    def _build_redact(self) -> QGroupBox:
        self.rd_box = self._checkable_box("墨消し（黒塗り）", False)
        v = QVBoxLayout(self.rd_box)
        note = QLabel("墨消ししたページは画像に置き換わり、下の文字は完全に消えます"
                      "（そのページの文字は選択・検索できなくなります）。")
        note.setWordWrap(True)
        note.setProperty("tone", "muted")
        v.addWidget(note)
        self.rd_edit_btn = QPushButton("範囲を指定…")
        self.rd_edit_btn.clicked.connect(self._edit_redactions)
        v.addWidget(self.rd_edit_btn)
        self.rd_label = QLabel()
        v.addWidget(self.rd_label)
        return self.rd_box

    def _build_ink(self) -> QGroupBox:
        self.ink_box = self._checkable_box("書き込み（ペン・図形・文字・画像）を含める", False)
        v = QVBoxLayout(self.ink_box)
        note = QLabel("ビューアで書き込んだ線・図形・文字・画像を PDF に重ねます。下の文字は残ります"
                      "（蛍光ペンは文字が読めるように乗算で重ねます）。\n"
                      "保存した PDF では線が内容の一部になり、あとから消しゴムで消せません。原本は変わりません。"
                      "保存しない書き込みは、文書を閉じると消えます。")
        note.setWordWrap(True)
        note.setProperty("tone", "muted")
        v.addWidget(note)
        self.ink_label = QLabel()
        v.addWidget(self.ink_label)
        return self.ink_box

    def _build_impose(self) -> QGroupBox:
        self.im_box = self._checkable_box("面付け（1枚の用紙に複数ページ）", False)
        f = QFormLayout(self.im_box)
        self.im_layout = QComboBox()
        self.im_layout.addItem("2in1（横向き用紙に2ページ）", "2in1")
        self.im_layout.addItem("4in1（縦向き用紙に4ページ）", "4in1")
        f.addRow("レイアウト:", self.im_layout)
        self.im_paper = QComboBox()
        self.im_paper.addItems(list(PAPER_SIZES_MM))
        f.addRow("用紙:", self.im_paper)
        self.im_rtl = QCheckBox("右から左へ並べる（縦書き・右開きの資料）")
        f.addRow(self.im_rtl)
        self.im_border = QCheckBox("各ページの周りに細い枠線を引く")
        f.addRow(self.im_border)
        return self.im_box

    # -- 設定の取り出し ------------------------------------------------------
    def _collect_stamps(self, lenient: bool = False) -> list[TextStamp]:
        """lenient=True なら、入力の途中（文字が空など）のスタンプは飛ばす（重ね表示用）。保存時は ValueError。"""
        stamps: list[TextStamp] = []

        def need(text: str, message: str) -> bool:
            if text:
                return True
            if lenient:
                return False
            raise ValueError(message)

        if self.num_box.isChecked():
            fmt = self.num_fmt.currentText().strip()
            if need(fmt, "ページ番号の書式が空です（例: {n}）"):
                stamps.append(page_number_stamp(
                    fmt, self.num_pos.currentData(), self.num_size.value(),
                    start=self.num_start.value(), skip_first=self.num_skip.value(),
                ))
        if self.wm_box.isChecked():
            text = self.wm_text.text().strip()
            if need(text, "透かしの文字が空です"):
                stamps.append(watermark_stamp(
                    text, self.wm_size.value(), self.wm_opacity.value() / 100.0,
                    float(self.wm_angle.value()), self.wm_color.currentData(),
                ))
        if self.lb_box.isChecked():
            text = self.lb_text.text().strip()
            if need(text, "ラベルの文字が空です"):
                st = label_stamp(text, self.lb_pos.currentData(), self.lb_size.value(), self.lb_color.currentData())
                stamps.append(replace(st, border=self.lb_border.isChecked()))
        return stamps

    def _collect_impose(self) -> ImposeSpec | None:
        if not self.im_box.isChecked():
            return None
        base = PRESETS[self.im_layout.currentData()]
        return replace(
            base, paper=self.im_paper.currentText(),
            right_to_left=self.im_rtl.isChecked(), border=self.im_border.isChecked(),
        )

    def _current_marks(self) -> dict[PageRef, tuple[Rect, ...]]:
        """今のページにまだある指定だけ（回転などで外れたものは除く）。"""
        pl = self.window_.page_list
        live = set(pl.pages) if pl else set()
        return {r: v for r, v in self._marks.items() if r in live}

    def marked_refs(self) -> list[PageRef]:
        """墨消しを指定したページ（指定した時点の PageRef）。"""
        return [r for r, v in self._marks.items() if v]

    def unapplied_page_count(self, refs: Sequence[PageRef], applied=()) -> int:
        """refs を出力するとき、墨消しの指定が反映されないページの数。

        applied は今回の出力に反映する指定（PageRef）。回転・トリミングで外れた指定も、
        元のページが出力に含まれていれば、隠すつもりのページとして数える。
        """
        here = {_page_of(r) for r in refs}
        missed = {_page_of(r) for r, v in self._marks.items() if v and r not in applied}
        return len(here & missed)

    def has_unsaved_marks(self) -> bool:
        """今の文書にあるページの墨消しで、まだ保存していない指定がある。"""
        return self.unsaved_marks_in(self.window_.page_list, self._marks, self._saved_marks)

    @staticmethod
    def unsaved_marks_in(pl, marks: dict, saved: dict) -> bool:
        """pl のページにある墨消しの指定で、saved と違う（未保存の）ものがあるか。別タブの文書の確認にも使う。"""
        here = {_page_of(r) for r in pl.pages} if pl else set()
        return any(v and _page_of(r) in here and saved.get(r) != v for r, v in marks.items())

    def export_marks_state(self) -> tuple:
        """墨消しの指定の状態。文書タブを切り替えるときに退避する。"""
        return (dict(self._marks), dict(self._saved_marks), dict(self._saving_marks),
                list(self._marks_undo), list(self._marks_redo))

    def import_marks_state(self, state: tuple | None) -> None:
        """export_marks_state の内容に差し替える。None なら空にする。"""
        marks, saved, saving, undo, redo = state if state else ({}, {}, {}, [], [])
        self._marks, self._saved_marks, self._saving_marks = dict(marks), dict(saved), dict(saving)
        self._marks_undo, self._marks_redo = list(undo), list(redo)
        self.rd_box.setChecked(bool(self._marks))
        self._update_state()

    def clear_marks(self) -> None:
        """別の文書を開いたら、前の文書の指定は持ち越さない。"""
        self._marks, self._saved_marks, self._saving_marks = {}, {}, {}
        self._marks_undo, self._marks_redo = [], []
        self.rd_box.setChecked(False)
        self._update_state()

    def _collect_marks(self) -> dict[PageRef, tuple[Rect, ...]]:
        if not self.rd_box.isChecked():
            return {}
        marks = self._current_marks()
        if not marks:
            raise ValueError("墨消しの範囲が指定されていません（「範囲を指定…」から囲んでください）")
        return marks

    def _current_inks(self) -> dict[PageRef, tuple[Stroke, ...]]:
        """ビューアの書き込みのうち、今のページにまだあるもの（回転・トリミングで別ページになったものは除く）。"""
        pl = self.window_.page_list
        live = set(pl.pages) if pl else set()
        viewer = getattr(self.window_, "viewer", None)          # パネルはビューアより先に作られる
        return {r: v for r, v in viewer.ink_marks().items() if r in live} if viewer else {}

    def _collect_inks(self) -> dict[PageRef, tuple[Stroke, ...]]:
        if not self.ink_box.isChecked():
            return {}
        inks = self._current_inks()
        if not inks:
            raise ValueError("書き込みがありません（ビューアのペン・蛍光ペンか、リボンの「挿入」で書き込んでください）")
        return inks

    def current_edits(self, refs: Sequence[PageRef]) -> tuple[dict, dict]:
        """画像書き出しに反映する修正。(墨消しの指定, export_refs に渡す引数)。

        墨消しと書き込みは、この画面のチェックに関係なく今あるものをすべて使う（画面で見えている修正を
        落とさないため）。ページ番号・透かし・ラベルはチェックしたものだけ。面付けは含めない。
        """
        marks = self._current_marks()
        edits = {
            "stamps": self._collect_stamps() or None,
            "redactions": marks_by_index(refs, marks) or None,
            "inks": marks_by_index(refs, self._current_inks()) or None,
        }
        return marks, {k: v for k, v in edits.items() if v}

    def _settings(self):
        """(stamps, impose, marks, inks)。何も選ばれていない・値が不正なら ValueError。"""
        stamps = self._collect_stamps()
        impose = self._collect_impose()
        marks = self._collect_marks()
        inks = self._collect_inks()
        if not stamps and impose is None and not marks and not inks:
            raise ValueError(
                "ページ番号・透かし・ラベル・墨消し・書き込み・面付けのうち、どれかにチェックを入れてください"
            )
        return stamps, impose, marks, inks

    def _edit_redactions(self) -> None:
        pl = self.window_.page_list
        if not pl:
            return
        rows = self.window_.view.selected_rows()
        dlg = RedactDialog(list(pl.pages), self._current_marks(), self.window_.passwords_dict(),
                           row=rows[0] if rows else 0, parent=self.window_)
        if dlg.exec() == RedactDialog.DialogCode.Accepted:
            new = dlg.marks()
            if new != self._marks:
                self._marks_undo.append(dict(self._marks))
                self._marks_redo.clear()
                self._marks = new
                self.marks_edited.emit()
            if self._marks:
                self.rd_box.setChecked(True)
        self._update_state()

    def undo_marks(self) -> bool:
        """墨消しの範囲指定を、直前の状態へ戻す。"""
        if not self._marks_undo:
            return False
        self._marks_redo.append(self._marks)
        self._marks = self._marks_undo.pop()
        self._update_state()
        return True

    def redo_marks(self) -> bool:
        if not self._marks_redo:
            return False
        self._marks_undo.append(self._marks)
        self._marks = self._marks_redo.pop()
        self._update_state()
        return True

    # -- 状態 ---------------------------------------------------------------
    def on_document_changed(self) -> None:
        self._update_state()
        self._refresh_overlay()

    def on_ink_changed(self) -> None:
        self._update_state()

    def on_target_changed(self) -> None:
        self._update_state()

    def target_refs(self) -> list[PageRef]:
        """新しい PDF にするページ: サムネイルで選んだページ。未選択なら全ページ。

        ビューアで見ている間は選択が「見ているページ」になるだけなので、全ページを対象にする。
        """
        pl = self.window_.page_list
        if not pl:
            return []
        w = self.window_
        in_viewer = w.left_stack.currentWidget() is w.viewer
        rows = [] if in_viewer else w.view.selected_rows()
        return [pl[r] for r in rows] if rows else list(pl.pages)

    def _update_state(self) -> None:
        pl = self.window_.page_list
        has = bool(pl) and len(pl) > 0
        running = self._worker is not None
        n_target = len(self.target_refs()) if has else 0
        self.target_label.setText(
            ("対象: 全 %d ページ" % len(pl) if n_target == len(pl) else f"対象: 選んだ {n_target} ページ（全 {len(pl)} ページ中）")
            if has else "PDF を開くと使えます")
        self.run_btn.setEnabled(has and not running)
        self.preview_btn.setEnabled(has and not running)
        self.rd_edit_btn.setEnabled(has and not running)
        marks = self._current_marks()
        lost = len(self._marks) - len(marks)
        text = (f"{len(marks)} ページ・{sum(len(v) for v in marks.values())} か所を指定済み" if marks
                else "まだ指定していません")
        if lost:
            text += f"（回転・トリミング・削除で外れた指定が {lost} ページ分あります）"
        self.rd_label.setText(text)
        inks = self._current_inks()
        viewer = getattr(self.window_, "viewer", None)
        total = viewer.ink_count() if viewer else 0
        used = sum(len(v) for v in inks.values())
        itext = (f"{len(inks)} ページ・{used} 個の書き込みがあります" if inks else "書き込みはありません")
        if total > used:
            itext += f"（回転・トリミング・削除で外れた書き込みが {total - used} 個あります）"
        self.ink_label.setText(itext)

    def _set_running_ui(self, running: bool) -> None:
        for box in (self.num_box, self.wm_box, self.lb_box, self.rd_box, self.ink_box, self.im_box):
            box.setEnabled(not running)
        self.cancel_btn.setEnabled(running)

    # -- 実行 ---------------------------------------------------------------
    def _run(self) -> None:
        pl = self.window_.page_list
        if not pl:
            return
        self.window_.viewer.finish_editing()
        try:
            stamps, impose, marks, inks = self._settings()
        except ValueError as e:
            self.window_.show_error(str(e))
            return
        refs = self.target_refs()
        # 墨消しを指定したのに今回の出力に入らないページ（チェックを外した・回転で外れた）があれば確かめる
        if not self.window_.confirm_without_redactions(refs, "保存", applied=marks):
            return
        suffix = impose.label if impose else (
            "stamped" if stamps else "redacted" if marks else "annotated"
        )
        self._saving_marks = dict(marks)
        self._saving_inks = bool(inks)
        self._saved_inks = dict(inks)
        dest = naming.output_file(refs[0].source_path, suffix, ".pdf")
        passwords = self.window_.passwords_dict()

        self._set_running_ui(True)
        self.open_folder_btn.setVisible(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, len(refs))
        self.progress.setValue(0)
        self.status_label.setText("仕上げています…")
        self._worker = self.window_.run_worker(
            build_output, refs, dest, stamps, impose, passwords,
            marks_by_index(refs, marks), marks_by_index(refs, inks),
            on_finished=self._on_finished, on_error=self._on_error,
            on_progress=self._on_progress, on_cancelled=self._on_cancelled,
        )
        self._update_state()

    def _preview(self) -> None:
        pl = self.window_.page_list
        if not pl:
            return
        self.window_.viewer.finish_editing()
        try:
            stamps, impose, marks, inks = self._settings()
        except ValueError as e:
            self.window_.show_error(str(e))
            return
        refs = self.target_refs()
        self.status_label.setText("プレビューを作っています…")
        self.window_.run_worker(
            render_preview, refs, stamps, impose, self.window_.passwords_dict(), marks, inks,
            on_finished=self._show_preview,
            on_error=lambda msg, _e: self.status_label.setText(f"エラー: {msg}"),
        )

    def _show_preview(self, image) -> None:
        self.status_label.setText("")
        dlg = PagePreviewDialog(image, "プレビュー（先頭ページ）", self.window_)
        dlg.show()

    def _cancel(self) -> None:
        if self._worker:
            self._worker.cancel()
            self.status_label.setText("キャンセル中…")

    def _on_progress(self, p: WriteProgress) -> None:
        self.progress.setMaximum(max(1, p.total))
        self.progress.setValue(p.current)
        self.status_label.setText(p.message)

    def _reset_running_state(self) -> None:
        self._worker = None
        self.progress.setVisible(False)
        self._set_running_ui(False)
        self._update_state()

    def _on_finished(self, out: Path) -> None:
        self._saved_marks.update(self._saving_marks)
        self._reset_running_state()
        saved_inks = self._saving_inks
        text = f"保存しました: {out.name}（{format_size(out.stat().st_size)}）"
        complete = False
        if saved_inks:
            # 保存中に書き足した線や、回転・削除で外れた線があれば、未保存のままにする（閉じるときに確認が出る）
            complete = self.window_.viewer.ink_marks() == self._saved_inks
            if complete:
                self.window_.viewer.mark_ink_saved()     # 全部保存した（終了時の確認の対象から外す）
            self._saving_inks = False
            text += "\n書き込みを PDF に焼き込みました（この PDF では消せません）。原本は変更していません。"
            if not complete:
                text += "\n※この PDF に入っていない書き込みがあります（保存中に書き足した線、回転・削除で外れた線）。"
        self._last_output = out
        self.open_folder_btn.setVisible(True)
        self.status_label.setText(text)
        if saved_inks:
            self._notify_ink_saved(out, complete)
        else:
            self.window_.notify_saved(out)

    def _notify_ink_saved(self, out: Path, complete: bool = True) -> None:
        """書き込みを保存したことを、見逃さないようにダイアログでも知らせる（操作を止めない）。"""
        box = QMessageBox(QMessageBox.Icon.Information, "書き込みを保存しました",
                          f"書き込みを PDF に焼き込んで保存しました。\n\n保存先:\n{out}\n\n"
                          "・この PDF では、書き込みを消しゴムで消せません\n"
                          "・原本の PDF は変更していません\n"
                          + ("・ビューアの書き込みはそのまま残っています（保存済みの扱いです）" if complete else
                             "・この PDF に入っていない書き込みがあります（保存中に書き足した線、回転・削除で外れた線）。"
                             "未保存の扱いのままです"),
                          QMessageBox.StandardButton.Ok, self.window_)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _on_error(self, message: str, exc: object) -> None:
        self._reset_running_state()
        self.status_label.setText(f"エラー: {message}")

    def _on_cancelled(self, _partial=None) -> None:
        self._reset_running_state()
        self.status_label.setText("キャンセルしました")

    def _open_output_folder(self) -> None:
        if self._last_output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_output.parent)))
