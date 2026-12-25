"""ページ操作パネル。

削除・回転・並べ替え・保存はツールバー / サムネイル上のドラッグ操作で行う。
このパネルが担当するのは、ツールバーではやりにくい操作:
  - 範囲文字列（'1-5,8,10-12'）によるページ選択
  - 任意位置への PDF 挿入（末尾への結合はリボンの「結合…」で足りる）
  - 分割（選択ページ / 全ページを別ファイルへ書き出す）
  - ページを半分に分ける（A3 見開き → A4 2 ページ。編集状態の変更なので Undo できる）
  - 白紙ページの検出（見つけて選択するだけ。削除は確認してから）
  - 余白トリミング（自動 / 手動 mm）
項目が多いのでスクロールできるようにしてある。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pdftool.core.document import PdfEncryptedError, PdfError
from pdftool.core.pageops import SPLIT_MODES, parse_page_spec
from pdftool.ui import overlay
from pdftool.ui.panels.base import PanelBase
from pdftool.ui.panels.cleanup_groups import BlankPageGroup, TrimGroup
from pdftool.ui.theme import ACCENT

if TYPE_CHECKING:
    from pdftool.ui.main_window import MainWindow


HALVE_NONE = "none"      # 「半分に分ける」の方向を選んでいない状態（既定。この間は線も出さず、分けない）


def split_mode_pixmap(mode: str, width: int = 120) -> QPixmap:
    """「半分に分ける」の分け方を図にする。見開きを点線で 2 つに割り、読む順の番号と矢印を描く。"""
    tb = mode == "tb"
    height = round(width * (0.9 if tb else 0.62))
    ratio = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
    pm = QPixmap(round(width * ratio), round(height * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    m = max(2.0, width * 0.04)
    if tb:   # 縦長の用紙を上下に割る
        pw = (height - 2 * m) * 0.72
        page = QRectF((width - pw) / 2, m, pw, height - 2 * m)
        halves = [QRectF(page.left(), page.top(), page.width(), page.height() / 2),
                  QRectF(page.left(), page.center().y(), page.width(), page.height() / 2)]
    else:    # 横長の見開きを左右に割る
        page = QRectF(m, m, width - 2 * m, height - 2 * m)
        halves = [QRectF(page.left(), page.top(), page.width() / 2, page.height()),
                  QRectF(page.center().x(), page.top(), page.width() / 2, page.height())]
        if mode == "rl":
            halves.reverse()
    p.setPen(QPen(QColor("#6b7280"), max(1.0, width / 60)))
    p.setBrush(QColor("#ffffff"))
    p.drawRect(page)
    if mode == HALVE_NONE:       # 分けない: 用紙だけ描く
        p.end()
        return pm
    dash = QPen(QColor("#9ca3af"), max(1.0, width / 80), Qt.PenStyle.DashLine)
    p.setPen(dash)
    if tb:
        p.drawLine(QPointF(page.left(), page.center().y()), QPointF(page.right(), page.center().y()))
    else:
        p.drawLine(QPointF(page.center().x(), page.top()), QPointF(page.center().x(), page.bottom()))
    # 読む順の番号（1 を濃く、2 を薄く）
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(8, round(min(halves[0].width(), halves[0].height()) * 0.42)))
    p.setFont(font)
    for k, (rect, color) in enumerate(zip(halves, (ACCENT, "#93c5fd")), start=1):
        p.setPen(QColor(color))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(k))
    # 1 → 2 の矢印（番号の横・下を通る）
    a, b = halves[0].center(), halves[1].center()
    if tb:
        off = page.width() * 0.32
        a, b = QPointF(a.x() + off, a.y()), QPointF(b.x() + off, b.y())
    else:
        off = page.height() * 0.33
        a, b = QPointF(a.x(), a.y() + off), QPointF(b.x(), b.y() + off)
    pen = QPen(QColor(ACCENT), max(1.5, width / 45))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    path = QPainterPath(a)
    path.lineTo(b)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    head = max(3.0, width * 0.06)
    dx, dy = (b.x() - a.x()), (b.y() - a.y())
    length = max(1e-6, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / length, dy / length
    p.setBrush(QColor(ACCENT))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([
        b + QPointF(ux * head * 0.4, uy * head * 0.4),
        b - QPointF(ux * head, uy * head) + QPointF(-uy * head * 0.6, ux * head * 0.6),
        b - QPointF(ux * head, uy * head) - QPointF(-uy * head * 0.6, ux * head * 0.6),
    ]))
    p.end()
    return pm


class PageOpsPanel(PanelBase):
    title = "ページ操作"

    def __init__(self, window: "MainWindow", parent=None, *, scroll: bool = True):
        super().__init__(window, parent)
        self._split_running = False
        self._active = True       # このパネルのあるタブが表示中か（サムネイルへの重ね表示の出し入れに使う）

        lay = self._body_layout(scroll)

        select_box = QGroupBox("範囲指定で選択")
        select_lay = QHBoxLayout(select_box)
        self.spec_edit = QLineEdit()
        self.spec_edit.setPlaceholderText("例: 1-5,8,10-12")
        self.spec_edit.returnPressed.connect(self._select_by_spec)
        select_lay.addWidget(self.spec_edit)
        self.select_btn = QPushButton("選択")
        self.select_btn.clicked.connect(self._select_by_spec)
        select_lay.addWidget(self.select_btn)
        self.select_box = select_box
        lay.addWidget(select_box)
        # 「対象ページ」欄（ページ編集タブの上部）が同じ範囲指定を持つので、重ねて出さない（部品は残す）
        select_box.setVisible(False)

        insert_box = QGroupBox("挿入（結合）")
        insert_lay = QVBoxLayout(insert_box)
        self.insert_btn = QPushButton("選択ページの前に PDF を挿入…")
        self.insert_btn.setToolTip("末尾に結合するだけならリボンの「結合…」で十分です")
        self.insert_btn.clicked.connect(self._insert_pdf)
        insert_lay.addWidget(self.insert_btn)
        self.insert_box = insert_box
        lay.addWidget(insert_box)

        split_box = QGroupBox("分割")
        split_lay = QVBoxLayout(split_box)
        self.split_selected_btn = QPushButton("選択ページを別ファイルに書き出す")
        self.split_selected_btn.clicked.connect(self._split_selected)
        split_lay.addWidget(self.split_selected_btn)
        self.split_all_btn = QPushButton("全ページを1ページずつに分割")
        self.split_all_btn.clicked.connect(self._split_all)
        split_lay.addWidget(self.split_all_btn)
        self.split_box = split_box
        lay.addWidget(split_box)

        halve_box = QGroupBox("ページを半分に分ける（見開き→2ページ）")
        halve_lay = QVBoxLayout(halve_box)
        mode_row = QHBoxLayout()
        self.halve_picture = QLabel()      # 選んだ分け方の図（番号 = 分けた後の並び順）
        self.halve_picture.setToolTip("数字は、分けた後に並ぶ順番です")
        self.halve_picture.setFixedSize(96, round(96 * 0.9))
        self.halve_picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mode_row.addWidget(self.halve_picture)
        self.halve_mode = QComboBox()
        self.halve_mode.setIconSize(QSize(42, 30))
        self.halve_mode.addItem(QIcon(split_mode_pixmap(HALVE_NONE, 42)), "なし", HALVE_NONE)    # 既定
        for key, label in SPLIT_MODES.items():
            self.halve_mode.addItem(QIcon(split_mode_pixmap(key, 42)), label, key)
        self.halve_mode.setToolTip("分け方を選ぶと分割線が出ます。縦書き・右開きの見開きは「右→左」にすると読む順に並びます")
        self.halve_mode.currentIndexChanged.connect(self._update_halve_picture)
        self.halve_mode.currentIndexChanged.connect(self._refresh_overlay)
        self.halve_mode.currentIndexChanged.connect(lambda *_: self._update_enabled())
        mode_row.addWidget(self.halve_mode, 1)
        halve_lay.addLayout(mode_row)
        self._update_halve_picture()
        self.halve_preview_check = QCheckBox("分割線を、分ける対象のサムネイルに表示する")
        self.halve_preview_check.setToolTip("選んだ方向の分割線と、分けた後の並び順（1・2）を重ねて見せます。")
        self.halve_preview_check.setChecked(True)
        self.halve_preview_check.toggled.connect(self._refresh_overlay)
        halve_lay.addWidget(self.halve_preview_check)
        self.halve_selected_btn = QPushButton("選択ページを分ける")
        self.halve_selected_btn.setProperty("role", "primary")
        self.halve_selected_btn.clicked.connect(lambda: self._halve(selected=True))
        halve_lay.addWidget(self.halve_selected_btn)
        self.halve_all_btn = QPushButton("全ページを分ける")
        self.halve_all_btn.clicked.connect(lambda: self._halve(selected=False))
        halve_lay.addWidget(self.halve_all_btn)
        self.halve_box = halve_box
        lay.addWidget(halve_box)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

        self.blank_group = BlankPageGroup(window)
        lay.addWidget(self.blank_group)
        self.trim_group = TrimGroup(window)
        lay.addWidget(self.trim_group)

        lay.addStretch(1)
        self._update_enabled()

    # -- 状態管理 -------------------------------------------------------
    def on_document_changed(self) -> None:
        self._update_enabled()
        self.blank_group.refresh()
        self.trim_group.refresh()
        self._refresh_overlay()

    def on_selection_changed(self, rows: list[int]) -> None:
        self._update_enabled()
        self.blank_group.refresh()
        self.trim_group.refresh()
        self._refresh_overlay()

    def on_activated(self, active: bool) -> None:
        self._active = active
        self._refresh_overlay()

    def _refresh_overlay(self, *_args) -> None:
        """分ける対象（選択中のページ。選んでいなければ全ページ）に、分割線と分けた後の並び順を重ねる。"""
        model = self.window_.model
        pl = self.window_.page_list
        if not (self._active and pl is not None and len(pl) and self.halve_preview_check.isChecked()):
            model.set_decorator("halve", None)
            return
        rows = set(self.window_.view.selected_rows()) or set(range(len(pl)))
        mode = self.halve_mode.currentData()
        if mode == HALVE_NONE:
            model.set_decorator("halve", None)
            return
        model.set_decorator("halve", lambda row, ref, pm, _w: overlay.paint_split_lines(pm, mode) if row in rows else pm)

    def _update_enabled(self) -> None:
        pl = self.window_.page_list
        has_doc = bool(pl) and len(pl) > 0
        running = self._split_running
        self.select_btn.setEnabled(has_doc)
        self.insert_btn.setEnabled(has_doc and not running)
        self.split_all_btn.setEnabled(has_doc and not running)
        has_sel = bool(self.window_.view.selected_rows())
        self.split_selected_btn.setEnabled(has_doc and not running and has_sel)
        halve_on = self.halve_mode.currentData() != HALVE_NONE      # 「なし」の間は分けられない
        self.halve_all_btn.setEnabled(has_doc and halve_on)
        self.halve_selected_btn.setEnabled(has_doc and has_sel and halve_on)

    # -- 選択 -------------------------------------------------------------
    def _select_by_spec(self) -> None:
        pl = self.window_.page_list
        if pl is None:
            return
        try:
            rows = parse_page_spec(self.spec_edit.text(), len(pl))
        except ValueError as e:
            self.window_.show_error(str(e))
            return
        self.window_.view.select_rows(rows)
        self.status_label.setText(f"{len(rows)} ページを選択しました")

    # -- 挿入 -------------------------------------------------------------
    def _insert_pdf(self) -> None:
        pl = self.window_.page_list
        if pl is None:
            return
        start = self.window_.settings.value("last_dir", "")
        f, _ = QFileDialog.getOpenFileName(self, "挿入する PDF を選ぶ", start, "PDF (*.pdf)")
        if not f:
            return
        self.window_.settings.setValue("last_dir", str(Path(f).parent))
        path = Path(f)
        rows = self.window_.view.selected_rows()
        at = rows[0] if rows else 0
        password = None
        while True:
            try:
                n = self.window_.model.insert_pdf(path, at, password)
                break
            except PdfEncryptedError:
                password, ok = QInputDialog.getText(
                    self, "パスワード",
                    f"{path.name} はパスワード付きです。\nパスワードを入力してください:",
                    QLineEdit.EchoMode.Password,
                )
                if not ok or not password:
                    return
            except PdfError as e:
                self.window_.show_error(e.message)
                return
        self.window_.view.select_rows(range(at, at + n))
        self.status_label.setText(f"{n} ページを挿入しました")

    # -- 半分に分ける（PageRef のトリミングを変えるだけなので即時） ----------------
    def _update_halve_picture(self) -> None:
        self.halve_picture.setPixmap(split_mode_pixmap(self.halve_mode.currentData() or "lr", 96))

    def _halve(self, selected: bool) -> None:
        pl = self.window_.page_list
        if pl is None or len(pl) == 0 or self.halve_mode.currentData() == HALVE_NONE:
            return
        rows = self.window_.view.selected_rows() if selected else list(range(len(pl)))
        if not rows:
            return
        try:
            n = self.window_.model.split_pages(rows, self.halve_mode.currentData())
        except ValueError as e:
            self.window_.show_error(str(e))
            return
        self.status_label.setText(f"{n} ページを 2 つずつに分けました（元に戻すで取り消せます）")

    # -- 分割（重い可能性があるので別スレッド） -----------------------------
    def _split_selected(self) -> None:
        pl = self.window_.page_list
        rows = self.window_.view.selected_rows()
        if pl is None or not rows:
            return
        if not self.window_.confirm_without_redactions([pl[r] for r in rows], "分割"):
            return
        self._start_split(pl.export_subset, rows, on_done=lambda out: f"書き出しました: {out.name}")

    def _split_all(self) -> None:
        pl = self.window_.page_list
        if pl is None or len(pl) == 0:
            return
        if not self.window_.confirm_without_redactions(pl.pages, "分割"):
            return
        self._start_split(
            pl.export_split_all,
            on_done=lambda files: f"{len(files)} ファイルに分割しました: {files[0].parent}",
        )

    def _start_split(self, fn, *args, on_done) -> None:
        self._split_running = True
        self._update_enabled()
        self.status_label.setText("処理中…")

        def finished(result):
            self._split_running = False
            self._update_enabled()
            self.status_label.setText(on_done(result))

        def failed(message, exc):
            self._split_running = False
            self._update_enabled()
            self.status_label.setText(f"エラー: {message}")

        self.window_.run_worker(fn, *args, on_finished=finished, on_error=failed)
