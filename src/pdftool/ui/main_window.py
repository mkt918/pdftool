"""メインウィンドウ。全体レイアウトとタブ切り替え、ファイルの開閉、ワーカーの起動口。

レイアウト:
    [ツールバー: 開く / 結合 / 保存 / 元に戻す / やり直し / 左回転 / 右回転 / 削除 / サムネ:小中大]
    [ サムネイルグリッド (左, 伸縮) | 機能タブ (右: 圧縮 / 画像書き出し / ページ操作 / バッチ) ]
    [ステータスバー: ファイル名・ページ数・選択数 | Ghostscript の状態]

スレッド境界:
    - サムネイル描画: ThumbnailWorker（常駐 QThread）。モデルが要求を積む
    - 圧縮・書き出しなど: run_worker() → QThreadPool。コールバックは主スレッドで呼ばれる
    - core の PageList は主スレッドだけが触る。ワーカーに渡すのは PageRef のタプルなど不変値
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QCoreApplication, QSettings, QSize, Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QDesktopServices, QDragEnterEvent, QDropEvent, QImage, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QHBoxLayout,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QBoxLayout,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QToolBar,
    QWidget,
)

from pdftool import __version__
from pdftool.core.compress import format_size
from pdftool.core.document import PdfDocument, PdfEncryptedError, PdfError
from pdftool.core.images import convert_images, is_image
from pdftool.core.pageops import PageList, write_pages
from pdftool.core.shapes import KIND_LABELS, load_image_blob
from pdftool.ui.commands import CommandRegistry
from pdftool.ui.ribbon import (
    COLLAPSED_KEY,
    RibbonBar,
    default_layout,
    load_layout,
    reset_layout,
    sanitize_layout,
    save_layout,
)
from pdftool.ui.ribbon_editor import RibbonEditorDialog
from pdftool.ui.update_dialog import UpdateDialog
from pdftool.ui.drop_dialog import DropChoice, DropChoiceDialog
from pdftool.ui.history_drawer import HistoryDrawer
from pdftool.ui.empty_state import EmptyState
from pdftool.ui.toast import Toast
from pdftool.ui.panels.base import PanelBase
from pdftool.ui.preview_dialog import PagePreviewDialog
from pdftool.ui.panels.batch_panel import BatchPanel
from pdftool.ui.panels.compress_panel import CompressPanel
from pdftool.ui.panels.export_panel import ExportPanel
from pdftool.ui.panels.finish_panel import FinishPanel
from pdftool.ui.panels.page_edit_panel import PageEditPanel
from pdftool.ui.panels.pageops_panel import PageOpsPanel
from pdftool.ui.session import DocumentSession
from pdftool.ui.viewer import ViewerWidget
from pdftool.ui.thumbnail_view import THUMB_SIZES, ThumbnailModel, ThumbnailView
from pdftool.utils import recent, tempfiles, updater
from pdftool.utils.gs_locator import find_ghostscript, ghostscript_version
from pdftool.utils.worker import ThumbnailWorker, Worker, pil_to_qimage
from pdftool.ui import theme
from pdftool.ui.icons import icon_for

APP_TITLE = f"Relier v{__version__}"      # 上部のタイトルバーに版番号を常に出す


GEOMETRY_KEY = "window_geometry"
SESSION_KEY = "last_session"


def _render_ref_image(ref, password: str | None, dpi: int = 110) -> QImage:
    """プレビュー用に 1 ページを描画する（ワーカースレッドで呼ぶ）。回転・トリミング反映。"""
    with PdfDocument(ref.source_path, password=password) as doc:
        return pil_to_qimage(doc.render_page(ref.source_index, dpi=dpi, rotation=ref.rotation, crop=ref.crop))


class MainWindow(QMainWindow):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(APP_TITLE)
        self.resize(1260, 900)
        self.setAcceptDrops(True)

        # --- 設定の永続化（サムネイルサイズ・最後に使ったフォルダなど） ---
        # 組織名/アプリ名を先に設定してから引数無しで作る。
        # QSettings(org, app) の2引数版は常に NativeFormat 固定で、テストで
        # setDefaultFormat(IniFormat) を当てても効かない（実レジストリを触ってしまう）ため。
        QCoreApplication.setOrganizationName("pdftool")
        QCoreApplication.setApplicationName("PDFUtility")
        self.settings = QSettings()

        # --- Ghostscript 検出（無ければ圧縮だけ無効化） ---
        # 版番号は表示用だけなので、gs を実際に起動して調べるのは裏で行う（起動を待たせない）
        self.gs_path: Path | None = find_ghostscript()
        self.gs_version: str | None = None

        # --- サムネイル基盤 ---
        self.thumb_worker = ThumbnailWorker(self)
        self.thumb_worker.start()
        self.model = ThumbnailModel(self.thumb_worker, self)
        self.view = ThumbnailView(self.model)
        self.view.page_activated.connect(self._open_viewer_at)
        self.view.selection_changed.connect(self._on_selection_changed)
        self.view.files_dropped.connect(self._on_drop_event)
        self.view.context_requested.connect(self._show_context_menu)
        self.model.page_list_changed.connect(self._on_document_changed)

        # --- 機能タブ ---
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(400)       # これより狭いと、パネルの文字やボタンが右で切れる
        self.panels: list[PanelBase] = []
        export, compress, pageops, finish, batch = (
            cls(self, **kw) for cls, kw in (
                (ExportPanel, {}), (CompressPanel, {}), (PageOpsPanel, {"scroll": False}),
                (FinishPanel, {"scroll": False}), (BatchPanel, {}),
            ))
        # ページ操作と仕上げは 1 つの「ページ編集」タブにまとめる（フックは panels の各パネルへ直接送る）
        self.page_edit = PageEditPanel(self, pageops, finish)
        for panel in (export, compress, pageops, finish, batch, self.page_edit):
            self.panels.append(panel)
        for tab in (export, compress, self.page_edit, batch):
            self.tabs.addTab(tab, tab.title)

        # 左: サムネイル一覧 / ビューア の切り替え
        self.viewer = ViewerWidget(self._request_viewer_image)
        self.viewer.row_changed.connect(self._on_viewer_rows)
        self.viewer.exit_requested.connect(lambda: self.act_viewer.setChecked(False))
        self.viewer.save_ink_requested.connect(self._save_ink)
        self.viewer.immersive_requested.connect(self._set_immersive)
        self.viewer.ink_changed.connect(lambda: [p.on_ink_changed() for p in self.panels])
        self.viewer.ink_edited.connect(lambda: self._record_edit("ink"))
        self.viewer.ink_undone.connect(self._on_viewer_ink_undone)
        self.model.page_edited.connect(lambda: self._record_edit("pages"))
        self.finish_panel.marks_edited.connect(lambda: self._record_edit("marks"))
        self.left_stack = QStackedWidget()
        self.left_stack.addWidget(self.view)
        self.left_stack.addWidget(self.viewer)

        # 文書タブ（複数の PDF を同時に開いて切り替える）。位置は設定で「上」か「左」
        self.sessions_current: DocumentSession | None = None
        self._switching = False
        self.doc_tabs = QTabBar()
        self.doc_tabs.setTabsClosable(True)
        self.doc_tabs.setMovable(True)
        self.doc_tabs.setDocumentMode(True)
        self.doc_tabs.setDrawBase(False)          # タブの右に出る明るい線を消す
        self.doc_tabs.setExpanding(False)
        self.doc_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.doc_tabs.setUsesScrollButtons(True)
        self.doc_tabs.setVisible(False)
        self.doc_tabs.currentChanged.connect(self._on_doc_tab_changed)
        self.doc_tabs.tabCloseRequested.connect(self.close_tab)
        self.left_box = QWidget()
        self.left_box_lay = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.left_box)
        self.left_box_lay.setContentsMargins(0, 0, 0, 0)
        self.left_box_lay.setSpacing(0)
        self.left_box_lay.addWidget(self.doc_tabs)
        self.left_box_lay.addWidget(self.left_stack, 1)
        self.doc_tab_position = "top"

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.left_box)
        # 右の機能パネル: タブの見出しは出さず、リボンで選んだ項目の設定だけを見せる（上に項目名と閉じるボタン）
        self.tabs.tabBar().hide()
        self.side_panel = QWidget()
        side_lay = QVBoxLayout(self.side_panel)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(8, 4, 4, 0)
        self.side_title = QLabel("")
        self.side_title.setProperty("role", "title")
        head.addWidget(self.side_title, 1)
        self.side_close_btn = QToolButton()
        self.side_close_btn.setText("✕")
        self.side_close_btn.setAutoRaise(True)
        self.side_close_btn.setToolTip("このパネルを閉じる（Ctrl+B）")
        self.side_close_btn.clicked.connect(lambda: self.act_side.setChecked(False))
        head.addWidget(self.side_close_btn)
        side_lay.addLayout(head)
        side_lay.addWidget(self.tabs, 1)
        splitter.addWidget(self.side_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        # 起動時は「サムネイル大」が横に 3 ページ並ぶ幅（1 セル = 画像幅 + 24、余白・スクロールバー分を足す）
        left_w = 3 * (THUMB_SIZES["大"] + 24 + 2 * self.view.spacing()) + 48
        splitter.setSizes([left_w, 400])
        self.setCentralWidget(splitter)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self._build_toolbar()
        self._build_statusbar()
        # 開いたファイルの履歴（左から出るドロワー）。ウィンドウ全体に重ねるので最後に作る
        self.history_drawer = HistoryDrawer(self)
        self.history_drawer.file_chosen.connect(self.open_recent)
        # 何も開いていないときの案内（ページ一覧に重ねる）と、下に数秒出す知らせ
        self.empty_state = EmptyState(self.view.viewport())
        self.empty_state.open_requested.connect(self.open_dialog)
        self.empty_state.file_chosen.connect(self.open_recent)
        self.toast = Toast(self)
        self._workers: list[Worker] = []   # 実行中ワーカーの参照保持（GC 防止）
        self._bg_workers: list[Worker] = []   # ビューアの先読み描画（終了確認の対象外）
        self._closing = False
        self._saving = False                 # ツールバーの「保存」を書き出している間
        self._restoring = False              # 前回のタブを開き直している間
        self._on_document_changed()
        self._on_tab_changed(self.tabs.currentIndex())
        self._fetch_gs_version()

    # ------------------------------------------------------------------
    # 構築
    # ------------------------------------------------------------------
    def show_panel(self, panel: PanelBase) -> None:
        """panel のあるタブを表示する（ページ操作・仕上げは「ページ編集」タブの中にある）。"""
        w: QWidget | None = panel
        while w is not None and self.tabs.indexOf(w) < 0:
            w = w.parentWidget()
        if w is not None:
            self.tabs.setCurrentWidget(w)

    def _build_toolbar(self) -> None:
        """命令（QAction・部品）を作って命令台帳に登録し、リボンを組み立てる。

        旧ツールバーの項目は、そのままリボンの「ホーム」「表示」などに並ぶ。属性名（act_open など）は変えていない。
        """
        self.commands = CommandRegistry()
        self._doc_commands: list[QAction] = []     # 文書を開いているときだけ押せる命令

        def act(cid: str, text: str, slot: Callable, shortcut: str | None = None, tip: str | None = None,
                needs_doc: bool = False) -> QAction:
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setStatusTip(tip)
                a.setToolTip(tip)
            a.triggered.connect(slot)
            self.commands.add_action(cid, a)
            if needs_doc:
                self._doc_commands.append(a)
            return a

        self._open_cmd: str | None = None          # 右パネルを開いているリボンの命令 id（トグルボタンの ON 表示用）
        self._toggle_cmds: dict[str, QAction] = {}

        def toggle(cid: str, text: str, opener: Callable, tip: str | None = None, closer: Callable | None = None,
                   needs_doc: bool = False) -> QAction:
            """右パネルを開く命令。押すと開いて ON、もう一度押すと閉じて OFF（クリックで即実行する命令には使わない）。"""
            def slot(checked: bool) -> None:
                if checked:
                    opener()
                    self._open_cmd = cid
                else:
                    if closer:
                        closer()
                    self.act_side.setChecked(False)
                self._sync_toggles()
            a = act(cid, text, lambda: None, None, tip, needs_doc)
            a.triggered.disconnect()
            a.setCheckable(True)
            a.triggered.connect(slot)
            self._toggle_cmds[cid] = a
            return a

        self.act_open = act("open", "開く", self.open_dialog, "Ctrl+O", "PDF・画像を新しいタブで開く")
        self.act_append = act("append", "結合…", self.append_dialog, None, "別の PDF を末尾に結合する")
        self.act_save = act("save", "保存", self.save_dialog, "Ctrl+S", "編集結果を新しい PDF として保存する")
        self.act_close_tab = act("close_tab", "タブを閉じる", self.close_current_tab, "Ctrl+W", "表示中の文書タブを閉じる")
        self.act_undo = act("undo", "元に戻す", self.undo, "Ctrl+Z")
        self.act_redo = act("redo", "やり直し", self.redo, "Ctrl+Y")
        self.act_rot_l = act("rot_l", "左回転", lambda: self._rotate(-90), "Ctrl+Left", "選択ページを左に 90° 回転")
        self.act_rot_r = act("rot_r", "右回転", lambda: self._rotate(90), "Ctrl+Right", "選択ページを右に 90° 回転")
        self.act_delete = act("delete", "削除", self._delete, "Delete", "選択ページを削除")
        self.act_select_all = act("select_all", "全選択", self.select_all, QKeySequence.StandardKey.SelectAll,
                                  "すべてのページを選択")
        self.act_select_none = act("select_none", "全解除", self.select_none, "Ctrl+Shift+A", "ページの選択をすべて外す")
        self.act_to_head = act("to_head", "先頭へ移動", lambda: self._move_selected_to(0), None, "選択ページを先頭へ")
        self.act_to_tail = act("to_tail", "末尾へ移動", lambda: self._move_selected_to(len(self.page_list)), None,
                               "選択ページを末尾へ")
        for a in (self.act_append, self.act_save, self.act_rot_l, self.act_rot_r, self.act_delete,
                  self.act_select_all, self.act_select_none, self.act_to_head, self.act_to_tail):
            self._doc_commands.append(a)
        self.act_to_head.setIconText("先頭へ")        # リボンの幅を抑える（メニューや説明は長い名前のまま）
        self.act_to_tail.setIconText("末尾へ")
        self.act_next_tab = QAction("次のタブ", self)
        self.act_next_tab.setShortcut(QKeySequence("Ctrl+Tab"))
        self.act_next_tab.triggered.connect(lambda: self.next_tab(1))
        self.act_prev_tab = QAction("前のタブ", self)
        self.act_prev_tab.setShortcut(QKeySequence("Ctrl+Shift+Tab"))
        self.act_prev_tab.triggered.connect(lambda: self.next_tab(-1))
        for a in (self.act_next_tab, self.act_prev_tab):
            self.addAction(a)

        # ページ編集・仕上げ・書き出しへの入口（右のパネルを開いて、その項目へ）
        pageops, finish = self.pageops_panel, self.finish_panel
        toggle("panel_pageedit", "ページ編集", lambda: self._open_section("ops_all", "ページ編集"),
               "ページ編集の項目をすべて出す／閉じる")
        act("insert_pdf", "PDF を挿入…", lambda: (self._open_section("insert", "PDF を挿入"), pageops._insert_pdf()),
            None, "選択ページの前に PDF を挿入する", needs_doc=True)
        toggle("halve", "半分に分ける", lambda: self._open_section("halve", "ページを半分に分ける"),
               "見開きなどを左右（上下）2 ページに分ける設定を開く／閉じる", needs_doc=True)
        toggle("split", "別ファイルに分割", lambda: self._open_section("split", "分割"),
               "選んだページを別の PDF にする・1 ページずつに分ける設定を開く／閉じる", needs_doc=True)
        toggle("blank", "白紙を探す", lambda: self._open_section("blank", "白紙ページの検出"),
               "白紙のページを探して選ぶ設定を開く／閉じる", needs_doc=True)
        toggle("trim", "トリミング", lambda: self._open_section("trim", "余白のトリミング"),
               "ページの余白を切り取る設定を開く／閉じる", needs_doc=True)
        toggle("stamp_number", "ページ番号", lambda: self._goto_finish_box("number", "ページ番号", finish.num_box),
               "ページ番号を入れる設定を開く（もう一度押すと閉じて、入れない設定に戻す）",
               closer=lambda: finish.num_box.setChecked(False), needs_doc=True)
        toggle("stamp_watermark", "透かし", lambda: self._goto_finish_box("watermark", "透かし", finish.wm_box),
               "透かし文字を入れる設定を開く（もう一度押すと閉じて、入れない設定に戻す）",
               closer=lambda: finish.wm_box.setChecked(False), needs_doc=True)
        toggle("stamp_label", "ラベル", lambda: self._goto_finish_box("label", "ラベル（スタンプ）", finish.lb_box),
               "ラベル（スタンプ）を入れる設定を開く（もう一度押すと閉じて、入れない設定に戻す）",
               closer=lambda: finish.lb_box.setChecked(False), needs_doc=True)
        toggle("impose", "面付け", lambda: self._goto_finish_box("impose", "面付け", finish.im_box),
               "2in1・4in1 の設定を開く（もう一度押すと閉じて、面付けしない設定に戻す）",
               closer=lambda: finish.im_box.setChecked(False), needs_doc=True)
        act("redact", "墨消し…", lambda: (self._open_section("redact", "墨消し"), finish._edit_redactions()), None,
            "黒塗りする範囲を指定する", needs_doc=True)
        toggle("ink", "書き込み", lambda: (self._open_section("ink", "書き込み"), self._open_edit_viewer()),
               "ビューアでペン・蛍光ペンを使う／やめる", needs_doc=True)
        act("finish_preview", "プレビュー", lambda: (self._open_section("finish_all", "書き足して保存"), finish._preview()),
            None, "仕上がりを確認する（ファイルは作りません）", needs_doc=True)
        act("finish_save", "新しい PDF として保存",
            lambda: (self._open_section("finish_all", "書き足して保存"), finish._run()), None,
            "ページ番号・墨消しなどを反映して新しい PDF にする", needs_doc=True)
        act("finish_cancel", "仕上げをキャンセル", lambda: finish._cancel(), None, None)
        act("ins_text", "文字", lambda: self._start_insert("text"), None,
            "ページの上に文字を置く（ビューアが開きます）", needs_doc=True)
        ins_shape = act("ins_shape", "図形", lambda: None, None, "四角・楕円・矢印などを置く（ビューアが開きます）",
                        needs_doc=True)
        self._shape_menu = QMenu(self)
        for kind, label in KIND_LABELS.items():
            self._shape_menu.addAction(label, lambda k=kind: self._start_insert(k))
        ins_shape.setMenu(self._shape_menu)
        act("ins_image", "画像…", self.insert_image_dialog, None, "画像ファイルをページに貼る（ビューアでは Ctrl+V でも貼れます）",
            needs_doc=True)
        toggle("panel_export", "画像書き出し", lambda: self._open_panel(self.tabs.widget(0), "画像書き出し"),
               "ページを PNG・JPEG に書き出す設定を開く／閉じる")
        toggle("panel_compress", "圧縮", lambda: self._open_panel(self.tabs.widget(1), "圧縮"),
               "PDF を軽くする設定を開く／閉じる")
        toggle("panel_batch", "バッチ", lambda: self._open_panel(self.tabs.widget(3), "バッチ処理"),
               "フォルダ内の PDF をまとめて処理する設定を開く／閉じる")

        self.act_viewer = QAction("ビューア", self)
        self.act_viewer.setCheckable(True)
        self.act_viewer.setStatusTip("ページを大きく表示する（見開き／1ページ）。Esc で一覧に戻る")
        self.act_viewer.setToolTip(self.act_viewer.statusTip())
        self.act_viewer.toggled.connect(self._set_viewer_mode)
        self.commands.add_action("viewer", self.act_viewer)
        self.act_history = act("history", "履歴", self.show_history, "Ctrl+H", "開いたファイルの履歴を出す（Ctrl+H）")
        # 右端のパネルの開閉状態。ボタンは置かず、リボンの各項目とパネルの ✕（Ctrl+B）で開け閉めする
        self.act_side = QAction("パネルの表示", self)
        self.act_side.setCheckable(True)
        self.act_side.setChecked(False)           # 起動時は隠す。リボンで該当の項目を押したときに開く
        self.act_side.setShortcut(QKeySequence("Ctrl+B"))
        self.act_side.toggled.connect(self._on_side_toggled)
        self.addAction(self.act_side)
        self.act_ribbon_collapse = act("ribbon_collapse", "リボンを折りたたむ", lambda: self.ribbon.set_collapsed(
            not self.ribbon.collapsed), None, "リボンを折りたたむ／広げる")
        self.act_ribbon_customize = act("ribbon_customize", "リボンの編集…", self.customize_ribbon, None,
                                        "ボタンの表示・並び順・自分用のタブを編集する")

        self.size_combo = QComboBox()
        for name in THUMB_SIZES:
            self.size_combo.addItem(name)
        saved_size = self.settings.value("thumb_size_v2", "大")      # 基準を「大」に変えたので別キーで保存
        self.size_combo.setCurrentText(saved_size if saved_size in THUMB_SIZES else "大")
        self.view.set_thumbnail_width(THUMB_SIZES[self.size_combo.currentText()])
        self.size_combo.currentTextChanged.connect(self._on_thumb_size_changed)
        self.commands.add_widget("thumb_size", "サムネイル", self.size_combo)
        self.tab_pos_combo = QComboBox()
        self.tab_pos_combo.addItem("上", "top")
        self.tab_pos_combo.addItem("左", "left")
        self.tab_pos_combo.setToolTip("複数の PDF を切り替えるタブを、ウィンドウの上か左に置きます")
        self.tab_pos_combo.currentIndexChanged.connect(
            lambda _i: self.set_doc_tab_position(self.tab_pos_combo.currentData()))
        self.commands.add_widget("tab_position", "文書タブの位置", self.tab_pos_combo)
        saved_pos = self.settings.value("doc_tab_position", "top")
        self.set_doc_tab_position(saved_pos if saved_pos in ("top", "left") else "top")
        self._on_side_toggled(False)
        for cmd in self.commands:                  # リボンから外した・折りたたんだときも、ショートカットは常に効く
            if cmd.action is not None:
                self.addAction(cmd.action)

        # リボン（設定に保存した並びがあればそれ、なければ初期配置）
        layout = load_layout(self.settings, set(self.commands.ids()))
        self.ribbon = RibbonBar(self.commands, layout)
        self.ribbon.set_collapsed(self.settings.value(COLLAPSED_KEY, "false") in (True, "true", "1"))
        self.ribbon.collapsed_changed.connect(lambda on: self.settings.setValue(COLLAPSED_KEY, "true" if on else "false"))
        self.options_btn = self._build_options_button()
        self.ribbon.set_corner(self.options_btn)
        self.setMenuWidget(self.ribbon)
        self._sync_min_width()

    def _build_options_button(self) -> QToolButton:
        """右上の歯車。表示や配色の設定をここにまとめる。"""
        menu = QMenu(self)

        def choices(title: str, items: list, current: Callable, pick: Callable) -> None:
            sub = menu.addMenu(title)
            group = QActionGroup(sub)
            for value, label in items:
                a = sub.addAction(label, lambda v=value: pick(v))
                a.setCheckable(True)
                a.setData(value)
                group.addAction(a)
            # 開くたびに、いまの値に印を合わせる（ほかの場所で変えても食い違わない）
            sub.aboutToShow.connect(lambda: [a.setChecked(a.data() == current()) for a in group.actions()])

        choices("配色", list(theme.MODE_NAMES.items()), theme.mode, self.set_theme_mode)
        choices("サムネイルの大きさ", [(n, n) for n in THUMB_SIZES], self.size_combo.currentText,
                self.size_combo.setCurrentText)
        choices("文書タブの位置", [("top", "上"), ("left", "左")], lambda: self.doc_tab_position,
                lambda v: self.tab_pos_combo.setCurrentIndex(self.tab_pos_combo.findData(v)))
        menu.addSeparator()
        menu.addAction(self.act_ribbon_collapse)
        menu.addAction(self.act_ribbon_customize)

        btn = QToolButton()
        btn.setObjectName("optionsButton")
        btn.setIcon(icon_for("options"))
        btn.setIconSize(QSize(20, 20))
        btn.setToolTip("オプション")
        btn.setAccessibleName("オプション")
        btn.setMenu(menu)
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return btn

    def set_theme_mode(self, mode: str) -> None:
        """ダーク／ライトを切り替えて保存する。"""
        self.settings.setValue(theme.MODE_KEY, mode)
        theme.set_mode(QApplication.instance(), mode)
        for cmd in self.commands:
            if cmd.action is not None and not cmd.action.icon().isNull():
                cmd.action.setIcon(icon_for(cmd.id))
        self.options_btn.setIcon(icon_for("options"))
        self.ribbon.set_layout(self.ribbon.layout_data)

    def _open_panel(self, panel: QWidget | None, title: str = "") -> None:
        """右の機能パネルを出して、その panel だけを見せる（タブの見出しは無い）。"""
        if panel is None:
            return
        self.side_title.setText(title or getattr(panel, "title", ""))
        self._open_cmd = None                      # どの命令で開いたかは、呼んだ側（トグルボタン）が後で決める
        self.act_side.setChecked(True)
        self.show_panel(panel)
        self._sync_toggles()

    def _open_section(self, key: str, title: str) -> None:
        """「ページ編集」パネルの中の、key の項目だけを出す（ops_all / finish_all は項目のまとまり）。"""
        self.page_edit.show_section(key)
        self._open_panel(self.page_edit, title)

    def _goto_finish_box(self, key: str, title: str, box) -> None:
        """仕上げの設定項目（ページ番号など）だけを出して、オンにする。"""
        self._open_section(key, title)
        box.setChecked(True)

    # ------------------------------------------------------------------
    # 図形・文字・画像の挿入
    # ------------------------------------------------------------------
    def _start_insert(self, kind: str) -> None:
        self._open_edit_viewer()
        if self.act_viewer.isChecked():
            self.viewer.start_place(kind)
            self.viewer.setFocus()

    def insert_image_dialog(self) -> None:
        if not self.page_list:
            return
        f, _ = QFileDialog.getOpenFileName(self, "貼り付ける画像を選ぶ", "",
                                           "画像 (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)")
        if f:
            self.insert_image_file(Path(f))

    def insert_image_file(self, path: Path) -> None:
        session = self.sessions_current

        def loaded(blob) -> None:
            if self.sessions_current is not session:       # 読み込み中にタブを替えた
                return
            self._open_edit_viewer()
            self.viewer.insert_image(blob)
            self.viewer.setFocus()

        self.run_worker(load_image_blob, path, on_finished=loaded,
                        on_error=lambda msg, _e: self.show_error(f"画像を読み込めませんでした: {path.name}\n{msg}"))

    def customize_ribbon(self) -> None:
        """リボンのユーザー設定画面を開く。OK でその場で組み直し、設定に保存する。"""
        dlg = RibbonEditorDialog(self.commands, self.ribbon.layout_data, self)
        if dlg.exec() == RibbonEditorDialog.DialogCode.Accepted:
            self.apply_ribbon_layout(dlg.result_layout())

    def apply_ribbon_layout(self, layout: dict | None) -> None:
        """layout を適用して保存する。None は初期配置に戻す。"""
        if layout is None:
            reset_layout(self.settings)
            layout = load_layout(self.settings, set(self.commands.ids()))
        else:
            layout = sanitize_layout(layout, set(self.commands.ids())) or default_layout()
            save_layout(self.settings, layout)
        self.ribbon.set_layout(layout)
        self._sync_min_width()

    def _sync_min_width(self) -> None:
        """リボンの全ボタンが収まる幅より窓を狭くさせない。
        setMenuWidget のリボンは窓の最小幅に効かず、狭めるとボタンの文字が「…」に切れたり重なったりするため。"""
        need = self.ribbon.pages.currentWidget().minimumSizeHint().width() if self.ribbon.pages.count() else 0
        widest = max((self.ribbon.pages.widget(i).minimumSizeHint().width() for i in range(self.ribbon.pages.count())), default=0)
        need = max(need, widest, self.ribbon.minimumSizeHint().width()) + 16
        screen = self.screen().availableGeometry().width() if self.screen() else need
        self.setMinimumWidth(min(need, screen))

    def _sync_toggles(self) -> None:
        """リボンのトグルボタンの ON/OFF を、いま右パネルに出ているものに合わせる（パネルを隠していれば全部 OFF）。"""
        shown = self.act_side.isChecked()
        for cid, a in self._toggle_cmds.items():
            a.blockSignals(True)
            a.setChecked(shown and cid == self._open_cmd)
            a.blockSignals(False)

    def _on_side_toggled(self, shown: bool) -> None:
        self.side_panel.setVisible(shown and not self.viewer.immersive)     # 全画面中は出さない（戻るときに出る）
        if not shown:
            self._open_cmd = None
        self._sync_toggles()
        if shown and not self.side_title.text():
            self.side_title.setText(getattr(self.tabs.currentWidget(), "title", ""))

    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        self.lbl_doc = QLabel("PDF を開いてください（ドラッグ&ドロップ可）")
        sb.addWidget(self.lbl_doc, 1)
        self.lbl_gs = QLabel()
        self.btn_update = QPushButton()
        self.btn_update.setVisible(False)
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.clicked.connect(self._start_update)
        self._update_info: updater.UpdateInfo | None = None
        self._viewer_start: int | None = None     # ダブルクリックで開くときのページ（None なら選択の先頭）
        self._viewer_edit = False                  # True: 全画面にせず、ツール行のあるビューアを開く（挿入・書き込みの入口）
        self._pre_immersive_state = Qt.WindowState.WindowNoState
        self._pre_immersive_hidden: list[QWidget] = []
        self._checks_before_viewer: set | None = None   # ビューアを開く前の、画像書き出し用のチェック
        sb.addPermanentWidget(self.btn_update)
        sb.addPermanentWidget(self.lbl_gs)
        self.gs_recheck_btn = QPushButton("再検出")
        self.gs_recheck_btn.setFlat(True)
        self.gs_recheck_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gs_recheck_btn.clicked.connect(self._recheck_ghostscript)
        sb.addPermanentWidget(self.gs_recheck_btn)
        self._update_gs_label()

    # ------------------------------------------------------------------
    # 自動更新（GitHub Releases）
    # ------------------------------------------------------------------
    def check_for_update(self) -> None:
        """起動時に裏で最新版を確認する。通信できなくても何も出さない。"""
        self.run_worker(updater.check_latest, on_finished=self._on_update_checked, on_error=lambda *_: None,
                        background=True)

    def _on_update_checked(self, info) -> None:
        if info is None:
            return
        self._update_info = info
        self.btn_update.setText(f"新しい版 v{info.version} に更新")
        self.btn_update.setVisible(True)

    def _start_update(self) -> None:
        info = self._update_info
        if info is None:
            return
        if not updater.is_frozen():
            QMessageBox.information(self, "更新", "開発実行中は自動更新できません（exe 版で使えます）。")
            return
        onefile = updater.is_onefile()
        if self.has_unsaved() and not self._confirm_discard("更新する"):
            return
        if not self._confirm("更新", f"v{info.version} をダウンロードして、アプリを再起動します。", "更新して再起動"):
            return
        exe = Path(sys.executable)
        self.btn_update.setEnabled(False)
        dlg = UpdateDialog(info.version, self)

        def restore_button() -> None:
            dlg.close()
            self.btn_update.setEnabled(True)
            self.btn_update.setText(f"新しい版 v{info.version} に更新")

        def finished(path) -> None:
            (updater.apply_onefile_and_restart if onefile else updater.apply_and_restart)(Path(path), exe)
            dlg.show_restarting()                    # 差し替えの段階を見せてから終了する
            dlg.allow_close()                        # 閉じられないダイアログが残ると quit() が取り消される
            self._force_quit = True
            QTimer.singleShot(1500, QApplication.quit)
            QTimer.singleShot(6000, lambda: os._exit(0))   # それでも終わらないとき、差し替えバッチが待ち続けないように

        def failed(msg: str, _e) -> None:
            restore_button()
            self.show_error(f"更新に失敗しました。\n{msg}")

        w = self.run_worker(updater.prepare_onefile_update if onefile else updater.prepare_update, info, exe.parent,
                            on_finished=finished, on_error=failed, on_progress=dlg.on_progress,
                            on_cancelled=lambda *_: restore_button())
        dlg.cancel_requested.connect(w.cancel)
        dlg.open()

    def _update_gs_label(self) -> None:
        if self.gs_path:
            self.lbl_gs.setText(f"Ghostscript {self.gs_version or ''}".strip())
            theme.set_tone(self.lbl_gs, "")
            self.lbl_gs.setToolTip(str(self.gs_path))
            self.gs_recheck_btn.setVisible(False)
        else:
            self.lbl_gs.setText("Ghostscript 未検出 — 圧縮機能は使えません")
            theme.set_tone(self.lbl_gs, "error")
            self.lbl_gs.setToolTip("README の手順でインストールしてください（winget または公式インストーラ）")
            self.gs_recheck_btn.setVisible(True)

    def _fetch_gs_version(self) -> None:
        if not self.gs_path:
            return
        path = self.gs_path

        def done(version) -> None:
            if self.gs_path == path:
                self.gs_version = version
                self._update_gs_label()

        self.run_worker(ghostscript_version, path, on_finished=done, on_error=lambda *_: None, background=True)

    def _recheck_ghostscript(self) -> None:
        """インストール後に再起動しなくても検出し直せるようにする。"""
        getattr(find_ghostscript, "cache_clear", lambda: None)()
        self.gs_path = find_ghostscript()
        self.gs_version = None
        self._update_gs_label()
        self._fetch_gs_version()
        for p in self.panels:
            p.on_document_changed()
        self.statusBar().showMessage(
            "Ghostscript を検出しました。" if self.gs_path else "Ghostscript が見つかりませんでした。", 5000
        )

    # ------------------------------------------------------------------
    # 状態
    # ------------------------------------------------------------------
    @property
    def page_list(self) -> PageList | None:
        return self.model.page_list

    def current_source(self) -> Path | None:
        pl = self.page_list
        return pl[0].source_path if pl and len(pl) else None

    def password_for(self, path: Path) -> str | None:
        """指定ファイルの、開くときに使ったパスワード（無ければ None）。"""
        return self.thumb_worker._passwords.get(path)

    def passwords_dict(self) -> dict[Path, str]:
        """現在把握している全ファイルのパスワード一覧（export_refs などに渡す用）。"""
        return dict(self.thumb_worker._passwords)

    def _on_document_changed(self) -> None:
        pl = self.page_list
        has = pl is not None and len(pl) > 0
        for a in self._doc_commands:
            a.setEnabled(has)
        if self._saving:                      # 保存が終わるまで、二重には保存しない
            self.act_save.setEnabled(False)
        self._update_history_actions()
        if has:
            srcs = pl.sources
            name = srcs[0].name + (f" ほか {len(srcs) - 1} 件" if len(srcs) > 1 else "")
            mod = "（変更あり）" if pl.is_modified else ""
            self.lbl_doc.setText(f"{name}  {len(pl)} ページ{mod}")
            self.setWindowTitle(f"{name} - {APP_TITLE}")
        else:
            self.lbl_doc.setText("PDF を開いてください（ドラッグ&ドロップ可）")
            self.setWindowTitle(APP_TITLE)
        self._refresh_tab_titles()
        self._sync_empty_state(has)
        if self.left_stack.currentWidget() is self.viewer:
            if has:
                self.viewer.set_refs(list(pl.pages))
            else:
                self.act_viewer.setChecked(False)
        for p in self.panels:
            p.on_document_changed()

    def _sync_empty_state(self, has: bool) -> None:
        empty = getattr(self, "empty_state", None)
        if empty is None:                  # 構築の途中
            return
        if not has:
            empty.set_recent([p for p, _ in self.recent_files()])
        empty.setVisible(not has)

    # ------------------------------------------------------------------
    # 元に戻す／やり直し（ページ編集・書き込み・墨消しの範囲指定を、した順に 1 本の履歴で戻す）
    # ------------------------------------------------------------------
    _KIND_LABEL = {"pages": "ページの編集", "ink": "書き込み", "marks": "墨消しの範囲指定"}

    def _dismiss_undo_toast(self) -> None:
        if getattr(self, "toast", None) is not None and self.toast.tag == "undo":
            self.toast.dismiss()

    def _record_edit(self, kind: str) -> None:
        """利用者の編集を履歴に積む（新しい編集をしたら、やり直しの分は消える）。"""
        self._dismiss_undo_toast()
        s = self.sessions_current
        if s is None:
            return
        s.undo_kinds.append(kind)
        s.redo_kinds.clear()
        self._update_history_actions()

    def _on_viewer_ink_undone(self) -> None:
        """ビューア自身の「1つ戻す」で書き込みを戻した。履歴の同じ分を戻した扱いにする（二重に戻さない）。"""
        s = self.sessions_current
        if s is None or self._history_busy:
            return
        if "ink" in s.undo_kinds:
            i = len(s.undo_kinds) - 1 - s.undo_kinds[::-1].index("ink")
            del s.undo_kinds[i]
            s.redo_kinds.append("ink")
        self._update_history_actions()

    _history_busy = False

    def _apply_history(self, kind: str, undo: bool) -> bool:
        self._history_busy = True
        try:
            if kind == "pages":
                return self.model.undo() if undo else self.model.redo()
            if kind == "ink":
                return self.viewer.undo_ink() if undo else self.viewer.redo_ink()
            if kind == "marks":
                return self.finish_panel.undo_marks() if undo else self.finish_panel.redo_marks()
            return False
        finally:
            self._history_busy = False

    def undo(self) -> bool:
        """直前の編集を 1 つ戻す。何を戻したかはステータスバーに出す。"""
        self._dismiss_undo_toast()
        s = self.sessions_current
        if s is None:
            return False
        if s.undo_kinds:
            kind = s.undo_kinds.pop()
            done = self._apply_history(kind, True)
            if done:
                s.redo_kinds.append(kind)
        else:                                  # 履歴に無い変更（念のため）はページ編集として戻す
            kind = "pages"
            done = self.model.undo()
        if done:
            self.statusBar().showMessage(f"元に戻しました（{self._KIND_LABEL[kind]}）", 4000)
        self._update_history_actions()
        return done

    def redo(self) -> bool:
        self._dismiss_undo_toast()
        s = self.sessions_current
        if s is None:
            return False
        if s.redo_kinds:
            kind = s.redo_kinds.pop()
            done = self._apply_history(kind, False)
            if done:
                s.undo_kinds.append(kind)
        else:
            kind = "pages"
            done = self.model.redo()
        if done:
            self.statusBar().showMessage(f"やり直しました（{self._KIND_LABEL[kind]}）", 4000)
        self._update_history_actions()
        return done

    def _update_history_actions(self) -> None:
        s = self.sessions_current
        pl = self.page_list
        can_undo = bool(s and (s.undo_kinds or (pl and pl.can_undo)))
        can_redo = bool(s and (s.redo_kinds or (pl and pl.can_redo)))
        self.act_undo.setEnabled(can_undo)
        self.act_redo.setEnabled(can_redo)
        nxt = s.undo_kinds[-1] if s and s.undo_kinds else ("pages" if can_undo else None)
        self.act_undo.setToolTip(f"元に戻す: {self._KIND_LABEL[nxt]}（Ctrl+Z）" if nxt else "元に戻せる操作はありません")
        nxt = s.redo_kinds[-1] if s and s.redo_kinds else ("pages" if can_redo else None)
        self.act_redo.setToolTip(f"やり直し: {self._KIND_LABEL[nxt]}（Ctrl+Y）" if nxt else "やり直せる操作はありません")

    def _on_selection_changed(self, rows: list[int]) -> None:
        pl = self.page_list
        if pl and len(pl):
            base = self.lbl_doc.text().split("  |")[0]
            self.lbl_doc.setText(base + (f"  |  {len(rows)} ページ選択" if rows else ""))
        for p in self.panels:
            p.on_selection_changed(rows)

    # ------------------------------------------------------------------
    # ファイル操作
    # ------------------------------------------------------------------
    def show_error(self, message: str, title: str = "エラー") -> None:
        QMessageBox.critical(self, title, message)

    def _ask_password(self, path: Path) -> str | None:
        pw, ok = QInputDialog.getText(
            self, "パスワード", f"{path.name} はパスワード付きです。\nパスワードを入力してください:",
            QLineEdit.EchoMode.Password,
        )
        return pw if ok and pw else None

    def _load_with_password(self, loader: Callable[[str | None], object], path: Path):
        """暗号化なら聞き直す。キャンセルで None。"""
        password: str | None = None
        while True:
            try:
                return loader(password), password
            except PdfEncryptedError:
                password = self._ask_password(path)
                if password is None:
                    return None, None
            except PdfError as e:
                self.show_error(e.message)
                return None, None

    # ------------------------------------------------------------------
    # 文書タブ（複数の PDF を同時に開く）
    # ------------------------------------------------------------------
    @property
    def sessions(self) -> list[DocumentSession]:
        """タブの並び順どおりのセッション一覧。"""
        return [self.doc_tabs.tabData(i) for i in range(self.doc_tabs.count())]

    def _session_at(self, index: int) -> DocumentSession | None:
        return self.doc_tabs.tabData(index) if 0 <= index < self.doc_tabs.count() else None

    def _tab_index_of(self, session: DocumentSession) -> int:
        return next((i for i in range(self.doc_tabs.count()) if self.doc_tabs.tabData(i) is session), -1)

    def set_doc_tab_position(self, position: str) -> None:
        """文書タブの位置。"top"（上）か "left"（左）。設定に保存する。"""
        left = position == "left"
        self.doc_tab_position = "left" if left else "top"
        self.left_box_lay.setDirection(QBoxLayout.Direction.LeftToRight if left else QBoxLayout.Direction.TopToBottom)
        self.doc_tabs.setShape(QTabBar.Shape.RoundedWest if left else QTabBar.Shape.RoundedNorth)
        self.settings.setValue("doc_tab_position", self.doc_tab_position)
        if hasattr(self, "tab_pos_combo") and self.tab_pos_combo.currentData() != self.doc_tab_position:
            self.tab_pos_combo.setCurrentIndex(self.tab_pos_combo.findData(self.doc_tab_position))

    def _stash_current(self) -> None:
        """いま表示中のセッションの、画面側に持っている状態を退避する。"""
        cur = self.sessions_current
        if cur is None:
            return
        cur.selection = self.view.selected_rows()
        cur.ink = self.viewer.export_ink_state()
        cur.marks = self.finish_panel.export_marks_state()

    def _activate_session(self, session: DocumentSession | None) -> None:
        """session を画面に出す（None なら何も開いていない状態）。"""
        if session is self.sessions_current and session is not None:
            return
        self._dismiss_undo_toast()
        self._stash_current()
        self.sessions_current = session
        if session is None:
            self.viewer.import_ink_state(None)
            self.finish_panel.import_marks_state(None)
            self.model.set_page_list(None)
            return
        self.viewer.import_ink_state(session.ink)
        self.finish_panel.import_marks_state(session.marks)
        self.model.set_page_list(session.page_list)
        if session.selection:
            self.view.select_rows([r for r in session.selection if r < len(session.page_list)])

    def _on_doc_tab_changed(self, index: int) -> None:
        if self._switching:
            return
        self._activate_session(self._session_at(index))

    def _add_session(self, pl: PageList) -> DocumentSession:
        """新しいタブを作って表示する。"""
        session = DocumentSession(pl)
        self._switching = True
        try:
            i = self.doc_tabs.addTab(session.display_name())
            self.doc_tabs.setTabData(i, session)
            self.doc_tabs.setCurrentIndex(i)
        finally:
            self._switching = False
        self.doc_tabs.setVisible(True)
        self._activate_session(session)
        return session

    def session_unsaved(self, session: DocumentSession | None) -> bool:
        """そのタブに、保存していないページ編集・書き込み・墨消しの指定があるか。"""
        if session is None:
            return False
        pl = session.page_list
        if session is self.sessions_current:
            ink = self.viewer.ink_dirty and self.viewer.ink_count() > 0
            return bool(pl.is_modified) or ink or self.finish_panel.has_unsaved_marks()
        strokes, _history, dirty, *_ = session.ink or ({}, [], False)
        ink = dirty and any(strokes.values())
        marks, saved, *_ = session.marks or ({}, {}, {})
        return bool(pl.is_modified) or ink or FinishPanel.unsaved_marks_in(pl, marks, saved)

    def _refresh_tab_titles(self) -> None:
        for i, s in enumerate(self.sessions):
            text = s.display_name() + ("  ●" if self.session_unsaved(s) else "")
            if self.doc_tabs.tabText(i) != text:
                self.doc_tabs.setTabText(i, text)
            self.doc_tabs.setTabToolTip(i, "\n".join(str(p) for p in s.page_list.sources))

    def close_tab(self, index: int | None = None) -> bool:
        """文書タブを閉じる（未保存なら確認）。閉じたら True。index 省略は表示中のタブ。"""
        self.viewer.finish_editing()
        if index is None:
            index = self.doc_tabs.currentIndex()
        session = self._session_at(index)
        if session is None:
            return False
        if self._workers:                      # 書き出し・保存などの途中。終わる前に文書を閉じると結果の行き先が無くなる
            self.statusBar().showMessage("処理の実行中はタブを閉じられません。終わってから閉じてください。", 6000)
            return False
        if self.session_unsaved(session) and not self._confirm_discard("閉じる"):
            return False
        was_current = session is self.sessions_current
        self._switching = True
        try:
            self.doc_tabs.removeTab(index)
        finally:
            self._switching = False
        if was_current:
            self.sessions_current = None            # 退避は不要（閉じるので）
            nxt = self._session_at(min(index, self.doc_tabs.count() - 1))
            if nxt is not None:
                self._switching = True
                self.doc_tabs.setCurrentIndex(self._tab_index_of(nxt))
                self._switching = False
            self._activate_session(nxt)
        if self.doc_tabs.count() == 0:
            self.doc_tabs.setVisible(False)
            self.thumb_worker.close_documents()
        self._refresh_tab_titles()
        return True

    def close_current_tab(self) -> None:
        self.close_tab()

    def next_tab(self, step: int = 1) -> None:
        n = self.doc_tabs.count()
        if n > 1:
            self.doc_tabs.setCurrentIndex((self.doc_tabs.currentIndex() + step) % n)

    # ------------------------------------------------------------------
    # 開いたファイルの履歴
    # ------------------------------------------------------------------
    def recent_files(self) -> list[tuple[Path, str]]:
        return recent.loads(self.settings.value(recent.KEY, ""))

    def _remember_file(self, path: Path) -> None:
        """開けたファイルを履歴の先頭へ。画像から作った一時 PDF は、元の画像の名前で残す。"""
        entries = recent.add(self.recent_files(), tempfiles.origin_of(path))
        self.settings.setValue(recent.KEY, recent.dumps(entries))

    def show_history(self) -> None:
        if self.viewer.immersive:              # 全画面表示中は、画面に何も重ねない
            return
        self.history_drawer.open_drawer(self.recent_files())

    def open_recent(self, path: Path) -> None:
        """履歴から開く。そのファイルだけのタブがあれば切り替え、なければ新しいタブで開く。"""
        key = os.path.normcase(os.path.abspath(path))
        for i, s in enumerate(self.sessions):
            sources = [os.path.normcase(os.path.abspath(tempfiles.origin_of(p))) for p in s.page_list.sources]
            if sources == [key]:
                self.doc_tabs.setCurrentIndex(i)
                self._remember_file(path)
                return
        self.open_files([path])

    # ------------------------------------------------------------------
    # 続きから再開（窓の大きさと位置、開いていたタブ）
    # ------------------------------------------------------------------
    def save_state(self) -> None:
        """終了時の状態を覚える。複数のファイルを結合したタブは、元の 1 ファイルに戻せないので覚えない。"""
        files, active = [], 0
        for s in self.sessions:
            sources = {tempfiles.origin_of(p) for p in s.page_list.sources}
            if s.saved_path is not None and s.saved_path.is_file():
                path = s.saved_path                  # 別名で保存したなら、できたほうを次に開く
            elif len(sources) == 1:
                path = sources.pop()
            else:
                continue
            if s is self.sessions_current:
                active = len(files)
            files.append(str(Path(path).absolute()))
        if not getattr(self.viewer, "immersive", False):     # 全画面表示中に閉じたら、その前の大きさを残す
            self.settings.setValue(GEOMETRY_KEY, self.saveGeometry())
        if self._restoring:          # 開き直している途中で閉じた: 前回の記録を残す
            return
        self.settings.setValue(SESSION_KEY, json.dumps({"files": files, "active": active}, ensure_ascii=False))

    def restore_window(self) -> None:
        geometry = self.settings.value(GEOMETRY_KEY)
        if geometry:
            self.restoreGeometry(geometry)
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowFullScreen)

    def restore_tabs(self, extra: list | None = None) -> None:
        """前回のタブを開き直し、続けて extra（起動引数のファイル）を開く。

        無くなった・開けない・パスワード付きのファイルは飛ばす（起動のたびにダイアログを出さない）。
        """
        try:
            data = json.loads(str(self.settings.value(SESSION_KEY, "") or "{}"))
            saved = [Path(p) for p in data.get("files", [])]
            active = int(data.get("active", 0))
        except (ValueError, TypeError, AttributeError):
            saved, active = [], 0
        extra = [Path(p) for p in (extra or [])]
        wanted = saved[active] if 0 <= active < len(saved) else None
        keys = {os.path.normcase(os.path.abspath(p)) for p in extra}
        previous = [p for p in saved if p.is_file() and os.path.normcase(os.path.abspath(p)) not in keys]

        def finish(converted: list) -> None:
            self._restoring = False
            current = None
            for original, path in zip(previous, converted):
                try:
                    pl = PageList.from_pdf(path, None)
                except PdfError:
                    continue
                session = self._add_session(pl)
                if original == wanted:
                    current = session
            if extra:
                self.open_files(extra)
            elif current is not None:
                self.doc_tabs.setCurrentIndex(self._tab_index_of(current))

        images = [p for p in previous if is_image(p)]
        if not images:
            finish(previous)
            return

        def failed(*_) -> None:                    # 画像が壊れていた: PDF だけでも戻す
            previous[:] = [p for p in previous if not is_image(p)]
            finish(previous)

        self._restoring = True
        self.run_worker(convert_images, previous, on_finished=finish, on_error=failed, background=True)

    def open_pdf(self, path: Path | str) -> bool:
        """表示中のタブの文書を path に置き換える（未保存なら確認）。何も開いていなければ新しいタブで開く。"""
        path = Path(path)
        if self.session_unsaved(self.sessions_current):
            if not self._confirm_discard("開く"):
                return False
        pl, password = self._load_with_password(lambda pw: PageList.from_pdf(path, pw), path)
        if pl is None:
            return False
        if password:
            self.model.set_password(path, password)
        self._remember_file(path)
        if self.sessions_current is None:
            self._add_session(pl)
            return True
        self.thumb_worker.close_documents()
        self.sessions_current.page_list = pl
        self.model.set_page_list(pl)
        self.viewer.clear_ink()          # 書き込みは文書ごと。前の文書の線は持ち越さない
        self.finish_panel.clear_marks()  # 墨消しの指定も同じ
        return True

    def open_tab(self, path: Path | str) -> bool:
        """path を新しいタブで開く。パスワード付きは聞く。開けたら True。"""
        path = Path(path)
        pl, password = self._load_with_password(lambda pw: PageList.from_pdf(path, pw), path)
        if pl is None:
            return False
        if password:
            self.model.set_password(path, password)
        self._remember_file(path)
        self._add_session(pl)
        return True

    def append_pdf(self, path: Path | str) -> bool:
        path = Path(path)
        if self.page_list is None:
            return self.open_pdf(path)
        n, password = self._load_with_password(lambda pw: self.model.append_pdf(path, pw), path)
        if n is not None:
            self._remember_file(path)
        return n is not None

    def insert_pdfs(self, paths: list[Path], at: int) -> int:
        """PDF を at 番目の直前へ順に結合する（ドロップ結合用）。結合したページ数を返す。

        パスワード付き・破損など読めないファイルはそこで止め、それまでの分は結合済みのまま残す。
        """
        pl = self.page_list
        if pl is None or len(pl) == 0:
            return 0
        start = at = max(0, min(at, len(pl)))
        for path in paths:
            n, _pw = self._load_with_password(lambda pw, p=path, a=at: self.model.insert_pdf(p, a, pw), path)
            if n is None:
                break
            self._remember_file(path)
            at += n
        total = at - start
        if total:
            self.view.select_rows(range(start, at))
            self.statusBar().showMessage(f"{total} ページを結合しました（{len(paths)} ファイル）", 6000)
        return total

    def _ask_drop_choice(self, n_files: int, at: int | None) -> DropChoice | None:
        """ドロップしたファイルをどうするか尋ねる（テストでは差し替える）。キャンセルは None。"""
        return DropChoiceDialog.ask(self, n_files, at, len(self.page_list))

    def _on_drop_event(self, paths: list, at: int | None, _shift: bool = False) -> None:
        """ドロップされたとき。文書を開いていれば、別タブで開くか・どこへ挿入するかを選ばせる。

        at は挿入線の位置（「at 番目の直前」）。ページ一覧の外へのドロップは None（「該当場所」は選べない）。
        """
        paths = [Path(p) for p in paths]
        if not paths:
            return
        pl = self.page_list
        if pl is None or len(pl) == 0:
            self._on_files_dropped(paths, 0, True)            # 何も開いていなければ、そのまま（1 ファイル 1 タブ）
            return
        choice = self._ask_drop_choice(len(paths), at)
        if choice is None:
            return
        if choice is DropChoice.NEW_TAB:
            self._on_files_dropped(paths, 0, True)
        else:
            pos = {DropChoice.HEAD: 0, DropChoice.TAIL: len(pl)}.get(choice, at if at is not None else len(pl))
            self._on_files_dropped(paths, pos, False)

    def _on_files_dropped(self, paths: list, at: int, replace: bool) -> None:
        """PDF・画像ファイルのドロップ/選択。文書を開いていれば結合、Shift 押下か未オープンなら開く。

        画像（JPG/PNG…）は一時 PDF に変換してから同じ流れに乗せる。変換は時間がかかりうるので別スレッド。
        """
        paths = [Path(p) for p in paths]
        if not paths:
            return
        if not any(is_image(p) for p in paths):
            self._merge_files(paths, at, replace)
            return
        self.statusBar().showMessage("画像を変換しています…")
        self.run_worker(
            convert_images, paths,
            on_finished=lambda converted: self._merge_files(converted, at, replace),
        )

    def _merge_files(self, paths: list[Path], at: int, replace: bool) -> None:
        self.statusBar().clearMessage()      # 「画像を変換しています…」が残ると文書情報が隠れる
        if self.page_list is None or len(self.page_list) == 0 or replace:
            for p in paths:                  # 1 ファイル 1 タブ（勝手に 1 つへ結合しない）
                self.open_tab(p)
        else:
            self.insert_pdfs(paths, at)

    def open_files(self, paths: list) -> None:
        """起動引数など: 先頭を開き、残りを末尾に結合する（PDF・画像どちらも可）。"""
        self._on_files_dropped(paths, 0, True)

    _FILE_FILTER = "PDF・画像 (*.pdf *.jpg *.jpeg *.png *.bmp *.gif *.tif *.tiff *.webp);;PDF (*.pdf);;画像 (*.jpg *.jpeg *.png *.bmp *.gif *.tif *.tiff *.webp)"

    def open_dialog(self) -> None:
        start = self.settings.value("last_dir", "")
        files, _ = QFileDialog.getOpenFileNames(self, "PDF・画像を開く", start, self._FILE_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self.open_files(files)         # 複数選ぶと 1 つ目を開き、残りを末尾に結合

    def append_dialog(self) -> None:
        start = self.settings.value("last_dir", "")
        files, _ = QFileDialog.getOpenFileNames(self, "結合する PDF・画像を選ぶ", start, self._FILE_FILTER)
        if not files:
            return
        self.settings.setValue("last_dir", str(Path(files[0]).parent))
        n = len(self.page_list) if self.page_list is not None else 0
        self._on_files_dropped(files, n, False)

    def notify_saved(self, out: Path) -> None:
        """保存できたことを知らせ、できたファイルやフォルダをすぐ開けるようにする。"""
        self.toast.show_message(f"保存しました: {out.name}", [
            ("開く", lambda: self.open_recent(out)),
            ("フォルダを開く", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(out.parent)))),
        ])

    def save_dialog(self) -> None:
        pl = self.page_list
        if not pl or self._saving:
            return
        self.viewer.finish_editing()
        pages = pl.pages                       # 書き始めた時点の並びを保存する（保存中の編集は未保存のまま）
        inks = self.finish_panel._current_inks()      # 書き込み（ペン・図形・文字・画像）も含めて保存する
        by_index = {i: inks[r] for i, r in enumerate(pages) if r in inks}
        if not self.confirm_without_redactions(pages, "保存"):
            return
        default = pl.default_output_path()
        f, _ = QFileDialog.getSaveFileName(self, "名前を付けて保存", str(default), "PDF (*.pdf)")
        if not f:
            return

        session = self.sessions_current

        def end() -> None:
            self._saving = False
            self._on_document_changed()

        def finished(out: Path) -> None:
            pl.mark_saved(pages)
            end()
            # 保存中に書き足した分や、回転・削除で外れた分があれば未保存のまま（閉じるときに確認する）
            if by_index and self.page_list is pl and self.viewer.ink_marks() == inks:
                self.viewer.mark_ink_saved()
            note = "。書き込みを PDF に焼き込みました" if by_index else ""
            self.statusBar().showMessage(f"保存しました: {out.name}（{format_size(out.stat().st_size)}）{note}", 8000)
            if session is not None:
                session.saved_path = out
            self.notify_saved(out)

        def failed(message: str, e: object) -> None:
            end()
            self.statusBar().clearMessage()
            if isinstance(e, PdfError):
                self.show_error(message)
            else:            # 保存先が書けない・使用中などは、理由を見せて作業を続けられるように
                self.show_error("保存できませんでした。保存先のフォルダに書き込めるか、同じ名前のファイルを"
                                f"他のアプリで開いていないか確認してください。\n\n{message}")

        def cancelled(_partial=None) -> None:
            end()
            self.statusBar().showMessage("保存を中断しました", 8000)

        self._saving = True
        self.act_save.setEnabled(False)
        self.statusBar().showMessage("保存しています…")
        self.run_worker(
            write_pages, pages, f, self.passwords_dict(), inks=by_index or None,
            on_finished=finished, on_error=failed, on_cancelled=cancelled,
            on_progress=lambda p: self.statusBar().showMessage(f"保存しています… {p.current}/{p.total}"),
        )

    @property
    def pageops_panel(self) -> PageOpsPanel:
        return next(p for p in self.panels if isinstance(p, PageOpsPanel))

    @property
    def finish_panel(self) -> FinishPanel:
        return next(p for p in self.panels if isinstance(p, FinishPanel))

    def confirm_without_redactions(self, refs, action: str, applied=()) -> bool:
        """墨消しを指定したページを、墨消し無しで出力しようとしていたら確かめる。続けてよければ True。

        refs は出力するページ、applied は今回の出力に反映する墨消しの指定（FinishPanel.unapplied_page_count）。
        """
        n = self.finish_panel.unapplied_page_count(refs, applied)
        return not n or self._confirm(
            "墨消しは含まれません",
            f"墨消しを指定したページが {n} ページ含まれています。\n"
            "このまま出力すると墨消しは反映されず、隠したい内容が読める状態になります。\n"
            "墨消しを反映するには、「仕上げ」タブから保存してください。\n"
            "画像にする場合は、「画像書き出し」で修正を反映するにチェックを入れてください。",
            f"含めずに{action}",
        )

    def has_unsaved(self) -> bool:
        """保存していないページ編集・書き込み（ペン・蛍光ペン）・墨消しの指定がある。"""
        # すべてのタブを見る。描いて全部戻したら、失うものは無い
        self.viewer.finish_editing()
        if any(self.session_unsaved(s) for s in self.sessions):
            return True
        ink = self.viewer.ink_dirty and self.viewer.ink_count() > 0
        edited = bool(self.page_list is not None and self.page_list.is_modified)
        return edited or ink or self.finish_panel.has_unsaved_marks()

    def _save_ink(self) -> None:
        """ビューアの「書き込みを保存…」: 仕上げタブを開き、書き込みを含める項目をオンにする。"""
        panel = next((p for p in self.panels if isinstance(p, FinishPanel)), None)
        if panel is None:
            return
        self._open_section("ink", "書き込みを含める")
        panel.ink_box.setChecked(True)

    def _confirm(self, title: str, text: str, ok_label: str) -> bool:
        """「ok_label」と「戻る」で尋ねる（Yes/No は、どちらが何をするか分かりにくい）。ok_label を押したら True。"""
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        ok = box.addButton(ok_label, QMessageBox.ButtonRole.AcceptRole)
        back = box.addButton("戻る", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(back)
        box.setEscapeButton(back)
        box.exec()
        return box.clickedButton() is ok

    def _confirm_discard(self, action: str = "閉じる") -> bool:
        """保存していない変更を捨てて action（閉じる／開く／更新する）してよいか尋ねる。捨てるなら True。

        ボタンは「破棄して○○」と「戻る」。Yes/No だとどちらが何をするか分かりにくいため。
        """
        box = QMessageBox(QMessageBox.Icon.Warning, "保存していない変更があります",
                          "保存していない変更（ページの編集・書き込み・墨消しの指定）があります。\n"
                          f"このまま{action}と、それらは失われます。", parent=self)
        discard = box.addButton(f"破棄して{action}", QMessageBox.ButtonRole.DestructiveRole)
        back = box.addButton("戻る", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(back)
        box.setEscapeButton(back)
        box.exec()
        return box.clickedButton() is discard

    # ------------------------------------------------------------------
    # ページ操作（ツールバー）
    # ------------------------------------------------------------------
    def _rotate(self, delta: int) -> None:
        rows = self.view.selected_rows()
        if rows:
            self.model.rotate_pages(rows, delta)
            self.view.select_rows(rows)

    def _delete(self) -> None:
        rows = self.view.selected_rows()
        if not rows:
            return
        try:
            self.model.remove_pages(rows)
        except ValueError as e:
            self.show_error(str(e))
            return
        self.toast.show_message(f"{len(rows)} ページを削除しました", [("元に戻す", self.undo)], tag="undo")

    def _show_context_menu(self, global_pos) -> None:
        self._build_context_menu().exec(global_pos)

    def _build_context_menu(self) -> QMenu:
        rows = self.view.selected_rows()
        menu = QMenu(self)
        if len(rows) == 1:
            menu.addAction("プレビュー", lambda: self._preview_page(rows[0]))
            menu.addSeparator()
        if rows:
            menu.addAction("左に回転", lambda: self._rotate(-90))
            menu.addAction("右に回転", lambda: self._rotate(90))
            menu.addSeparator()
            menu.addAction("先頭へ移動", lambda: self._move_selected_to(0))
            menu.addAction("末尾へ移動", lambda: self._move_selected_to(len(self.page_list)))
            menu.addSeparator()
            menu.addAction(f"{len(rows)} ページを削除", self._delete)
            menu.addSeparator()
        menu.addAction(self.act_select_all)
        menu.addAction(self.act_select_none)
        menu.addAction(self.act_undo)
        menu.addAction(self.act_redo)
        return menu

    def _move_selected_to(self, to: int) -> None:
        rows = self.view.selected_rows()
        if not rows:
            return
        self.model.move_pages(rows, to)
        at = to - sum(1 for r in rows if r < to)
        self.view.select_rows(range(at, at + len(rows)))

    def select_all(self) -> None:
        pl = self.page_list
        if pl:
            self.view.select_rows(range(len(pl)))

    def select_none(self) -> None:
        """選択をすべて外す（「全ページが対象」の状態に戻る）。"""
        self.view.select_rows([])

    _select_all = select_all

    def _on_thumb_size_changed(self, name: str) -> None:
        self.view.set_thumbnail_width(THUMB_SIZES[name])
        self.settings.setValue("thumb_size_v2", name)

    # ------------------------------------------------------------------
    # ビューアモード / チェックモード
    # ------------------------------------------------------------------
    def _request_viewer_image(self, ref, on_ready, dpi: int = 150) -> None:
        if self._closing:                # 終了処理の後は新しい描画を始めない（終了中の pdfium に触れて落ちるため）
            return
        self.run_worker(_render_ref_image, ref, self.passwords_dict().get(ref.source_path), dpi,
                        on_finished=on_ready, on_error=lambda *_: on_ready(None), background=True)

    def _set_viewer_mode(self, on: bool) -> None:
        pl = self.page_list
        if on and not (pl and len(pl)):
            self.act_viewer.blockSignals(True)
            self.act_viewer.setChecked(False)
            self.act_viewer.blockSignals(False)
            return
        self.size_combo.setEnabled(not on)
        if on:
            rows = self.view.selected_rows()
            # ビューア中は選択が「見ているページ」になる（回転・削除がそのページに効くように）。
            # 画像書き出しタブのチェックは覚えておき、一覧に戻るときに付け直す
            self._checks_before_viewer = {self._page_key(pl[r]) for r in rows} if self.view.check_mode else None
            start = self._viewer_start if self._viewer_start is not None else (rows[0] if rows else 0)
            self.viewer.set_refs(list(pl.pages), start)
            self.left_stack.setCurrentWidget(self.viewer)
            self._set_immersive(not self._viewer_edit)
            self.viewer.setFocus()
        else:
            self._set_immersive(False)
            rows = self.view.selected_rows()
            self.left_stack.setCurrentWidget(self.view)
            keys, self._checks_before_viewer = self._checks_before_viewer, None
            if keys is not None and self.view.check_mode and pl:
                self.view.select_rows([i for i, r in enumerate(pl.pages) if self._page_key(r) in keys])
            if rows:
                self.view.scrollTo(self.model.index(rows[0]))
            self.view.setFocus()

    def _open_edit_viewer(self) -> None:
        """挿入・書き込みの入口: 全画面ではなく、ツール行のあるビューアにする。"""
        if self.act_viewer.isChecked():
            self._set_immersive(False)
            return
        self._viewer_edit = True
        self.act_viewer.setChecked(True)
        self._viewer_edit = False

    def _set_immersive(self, on: bool) -> None:
        """ビューアの全画面: リボン・文書タブ・右パネル・ステータスバーを隠して、窓を画面いっぱいにする。"""
        if on == self.viewer.immersive:
            return
        self.viewer.set_immersive(on)
        if on:
            self._pre_immersive_state = self.windowState()
            parts = (self.ribbon, self.statusBar(), self.doc_tabs, self.side_panel)
            self._pre_immersive_hidden = [w for w in parts if not w.isHidden()]
            for w in self._pre_immersive_hidden:
                w.hide()
            self.showFullScreen()
        else:
            for w in self._pre_immersive_hidden:
                if w is not self.side_panel and w is not self.doc_tabs:
                    w.show()
            self._pre_immersive_hidden = []
            self.doc_tabs.setVisible(self.doc_tabs.count() > 0)
            self.side_panel.setVisible(self.act_side.isChecked())
            self.setWindowState(self._pre_immersive_state)
        self.viewer.setFocus()

    @staticmethod
    def _page_key(ref) -> tuple:
        """同じページかどうか（ビューアで回転しても同じページとみなす）。"""
        return ref.source_path, ref.source_index, ref.crop

    def _open_viewer_at(self, row: int) -> None:
        """サムネイルのダブルクリック: そのページからビューアで開く（Esc か「一覧に戻る」で戻る）。"""
        pl = self.page_list
        if not pl or not 0 <= row < len(pl):
            return
        self._viewer_start = row                 # 選択は変えない（画像書き出しタブのチェックを壊さないため）
        self.act_viewer.setChecked(True)
        self._viewer_start = None

    def _on_viewer_rows(self, rows: list) -> None:
        """ビューアで見ているページを一覧側の選択にも反映する（回転・削除などがそのページに効く）。"""
        if rows and self.left_stack.currentWidget() is self.viewer:
            self.view.select_rows(rows)

    def _on_tab_changed(self, index: int) -> None:
        # 画像書き出しタブでは、クリックしたページにチェックマークを付けて選択を保つ
        tab = self.tabs.widget(index)
        self.view.set_check_mode(isinstance(tab, ExportPanel))
        for p in self.panels:       # サムネイルへの重ね表示は、そのパネルのタブが表示中のときだけ出す
            w = p
            while w is not None and w is not tab:
                w = w.parentWidget()
            p.on_activated(w is tab)

    # ------------------------------------------------------------------
    # ワーカー起動口（パネルから使う）
    # ------------------------------------------------------------------
    def run_worker(
        self,
        fn: Callable,
        *args,
        on_finished: Callable[[object], None] | None = None,
        on_error: Callable[[str, object], None] | None = None,
        on_progress: Callable[[object], None] | None = None,
        on_cancelled: Callable[[], None] | None = None,
        background: bool = False,
        **kwargs,
    ) -> Worker:
        """fn を別スレッドで実行する。コールバックは主スレッドで呼ばれる。戻り値の Worker.cancel() で中断。

        background=True は裏の軽い処理（先読みの描画・更新の確認など）。「実行中の処理」に数えないので、
        閉じるときの確認ダイアログを出さない。
        """
        w = Worker(fn, *args, **kwargs)
        held = self._bg_workers if background else self._workers
        held.append(w)                     # シグナルの受け手が先に GC されないよう保持

        def _done(*_):
            if w in held:
                held.remove(w)

        if on_finished:
            w.signals.finished.connect(on_finished)
        w.signals.error.connect(on_error or (lambda msg, _e: self.show_error(msg)))
        if on_progress:
            w.signals.progress.connect(on_progress)
        if on_cancelled:
            w.signals.cancelled.connect(on_cancelled)
        for sig in (w.signals.finished, w.signals.error, w.signals.cancelled):
            sig.connect(_done)
        w.start()
        return w

    # ------------------------------------------------------------------
    # プレビュー（ダブルクリック）
    # ------------------------------------------------------------------
    def _preview_page(self, row: int) -> None:
        """ダブルクリックしたページを拡大表示する。下の ＜ ＞ で前後のページへ移動できる。

        開いた時点のページ構成のスナップショットを見る（見ている間に並べ替えても表示は変わらない）。
        回転・トリミングは反映して表示する。
        """
        pl = self.page_list
        if not pl or not 0 <= row < len(pl):
            return
        refs = list(pl.pages)
        passwords = self.passwords_dict()
        n = len(refs)

        def title_for(r: int) -> str:
            return f"{r + 1} / {n} ページ目 - {refs[r].source_path.name}"

        def request(r: int, on_ready) -> None:
            self.run_worker(_render_ref_image, refs[r], passwords.get(refs[r].source_path), on_finished=on_ready)

        def show(img: QImage) -> None:
            dlg = PagePreviewDialog(img, title_for(row), self, count=n, row=row, request=request, title_fn=title_for)
            dlg.show()

        self.run_worker(_render_ref_image, refs[row], passwords.get(refs[row].source_path), on_finished=show)

    # ------------------------------------------------------------------
    # D&D / 終了
    # ------------------------------------------------------------------
    @staticmethod
    def _is_droppable(local_file: str) -> bool:
        return local_file.lower().endswith(".pdf") or is_image(local_file)

    def dragEnterEvent(self, e: QDragEnterEvent) -> None:
        if any(self._is_droppable(u.toLocalFile()) for u in e.mimeData().urls()):
            # 必ず Copy を返す。提案された Move をそのまま返すと、エクスプローラーが元ファイルを削除する
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()

    def dropEvent(self, e: QDropEvent) -> None:
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if self._is_droppable(u.toLocalFile())]
        if not paths:
            return
        # サムネイル以外（余白・タブ等）へのドロップ。開いていれば選ばせる（挿入位置は「該当場所」なし）
        e.setDropAction(Qt.DropAction.CopyAction)     # Move を返すと元ファイルが消される
        e.accept()
        self.history_drawer.close_drawer()
        self._on_drop_event(paths, None)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._sync_min_width()       # スタイル適用後でないとボタンの実寸が出ないので、表示時にも測り直す

    def closeEvent(self, e: QCloseEvent) -> None:
        if getattr(self, "_force_quit", False):      # 更新による再起動（確認は済み）
            self.save_state()
            self._shutdown_threads()
            e.accept()
            return
        if self.has_unsaved() and not self._confirm_discard():
            e.ignore()
            return
        if self._workers:
            if not self._confirm("処理の実行中", f"実行中の処理が {len(self._workers)} 件あります。終了すると中断されます。",
                                 "中断して終了"):
                e.ignore()
                return
            for w in list(self._workers):
                w.cancel()
        self.save_state()
        self._shutdown_threads()
        super().closeEvent(e)

    def _shutdown_threads(self) -> None:
        """描画スレッドを止めてから終わる（動いたまま pdfium を片付けると異常終了することがある）。"""
        self._closing = True
        for w in list(self._workers) + list(self._bg_workers):
            w.cancel()
        self.thumb_worker.stop()
        QThreadPool.globalInstance().waitForDone(5000)
