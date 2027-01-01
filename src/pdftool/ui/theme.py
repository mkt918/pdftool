"""アプリ全体の見た目（Fusion + スタイルシート）。ダーク／ライトの 2 配色・青のアクセント・角丸。"""

from __future__ import annotations

import tempfile
from pathlib import Path
from string import Template

from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget

from pdftool.ui import titlebar

ACCENT = "#2563eb"                     # 紙の絵やサムネイルなど、配色に関係なく同じ色で描くところ

DARK, LIGHT = "dark", "light"
MODE_KEY = "theme_mode"                  # QSettings のキー
MODE_NAMES = {DARK: "ダーク", LIGHT: "ライト"}

PALETTES: dict[str, dict[str, str]] = {
    DARK: {
        "window": "#1e1f22", "card": "#2b2d31", "input": "#303236", "border": "#43464e", "line": "#3a3d44",
        "text": "#e6e7ea", "muted": "#a0a4ae", "disabled": "#6b6f78", "hover": "#3a3c42", "pressed": "#4b4e56",
        "accent": "#3b82f6", "accent_hover": "#2563eb", "accent_text": "#93c5fd", "accent_soft": "#1e3a5f",
        "ribbon": "#2b2d31", "ribbon_page": "#36383e", "ribbon_hover": "#4b4e56", "ribbon_line": "#55585f",
        "stage": "#141517", "scroll": "#50535b", "error": "#f87171", "ok": "#4ade80",
        "warn_bg": "#4a3a12", "warn_fg": "#fde68a", "tip_bg": "#f3f4f6", "tip_fg": "#111827",
    },
    LIGHT: {
        "window": "#e8eaef", "card": "#f6f7f9", "input": "#ffffff", "border": "#cbd0d9", "line": "#d8dbe2",
        "text": "#1f2937", "muted": "#5f6673", "disabled": "#a7adb8", "hover": "#dde3f0", "pressed": "#cfd8ee",
        "accent": "#2563eb", "accent_hover": "#1d4ed8", "accent_text": "#1d4ed8", "accent_soft": "#dbeafe",
        "ribbon": "#d9dce3", "ribbon_page": "#f6f7f9", "ribbon_hover": "#e3e8f4", "ribbon_line": "#cbd0d9",
        "stage": "#dcdfe5", "scroll": "#b9bec8", "error": "#b00000", "ok": "#076b07",
        "warn_bg": "#fef3c7", "warn_fg": "#92400e", "tip_bg": "#111827", "tip_fg": "#ffffff",
    },
}

_mode = DARK
_CROSS = [(9, 9), (23, 23), (23, 9), (9, 23)]     # 文書タブの ✕


def mode() -> str:
    return _mode


def color(name: str) -> str:
    """いまの配色の色（自分で描く部品用）。"""
    return PALETTES[_mode][name]


def saved_mode(settings: QSettings) -> str:
    value = settings.value(MODE_KEY, DARK)
    return value if value in PALETTES else DARK


def set_tone(widget: QWidget, tone: str) -> None:
    """文字の役割（muted / error / ok / warn / ""）を切り替える。色はスタイルシートが配色ごとに決める。"""
    widget.setProperty("tone", tone)
    widget.style().unpolish(widget)
    widget.style().polish(widget)

def _make_arrow(name: str, up: bool) -> str:
    """矢印アイコンを PNG で書き出してパスを返す（QSS の border 三角は Qt で描画されないため）。"""
    d = Path(tempfile.gettempdir()) / "pdftool_theme"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{name}.png"
    pm = QPixmap(20, 20)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#6b7280"))
    pts = [(4, 13), (16, 13), (10, 6)] if up else [(4, 7), (16, 7), (10, 14)]
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    p.end()
    pm.save(str(path), "PNG")
    return path.as_posix()


def _make_mark(name: str, points: list[tuple[int, int]], color_hex: str, joined: bool) -> str:
    """チェックの印・閉じる ✕ の絵を書き出してパスを返す。joined=False は点を 2 つずつ線で結ぶ。"""
    d = Path(tempfile.gettempdir()) / "pdftool_theme"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{name}.png"
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color_hex), 4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if joined:
        p.drawPolyline([QPointF(x, y) for x, y in points])
    else:
        for a, b in zip(points[::2], points[1::2]):
            p.drawLine(QPointF(*a), QPointF(*b))
    p.end()
    pm.save(str(path), "PNG")
    return path.as_posix()


def build_qss(mode_name: str) -> str:
    return Template(QSS_TEMPLATE).substitute(
        PALETTES[mode_name], arrow_up=_make_arrow("arrow_up", True), arrow_down=_make_arrow("arrow_down", False),
        check=_make_mark("check", [(6, 17), (13, 24), (26, 9)], "#ffffff", True),
        close=_make_mark(f"close_{mode_name}", _CROSS, PALETTES[mode_name]["muted"], False),
        close_hover=_make_mark(f"close_hover_{mode_name}", _CROSS, PALETTES[mode_name]["error"], False))


def _qpalette(c: dict[str, str]) -> QPalette:
    """スタイルシートが届かないところ（一覧の地・ツリー・スクロール域など）の色。"""
    pal = QPalette()
    role = QPalette.ColorRole
    for r, name in ((role.Window, "window"), (role.WindowText, "text"), (role.Base, "input"),
                    (role.AlternateBase, "card"), (role.Text, "text"), (role.Button, "card"),
                    (role.ButtonText, "text"), (role.Highlight, "accent"), (role.ToolTipBase, "tip_bg"),
                    (role.ToolTipText, "tip_fg"), (role.PlaceholderText, "muted"), (role.Link, "accent_text")):
        pal.setColor(r, QColor(c[name]))
    pal.setColor(role.HighlightedText, QColor("#ffffff"))
    for r in (role.WindowText, role.Text, role.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, r, QColor(c["disabled"]))
    return pal


QSS_TEMPLATE = """
QMainWindow, QDialog { background: $window; }
QWidget { color: $text; font-size: 13px; }
QLabel { background: transparent; }
/* 表・一覧・メニュー・確認ダイアログは、Windows が部品の種類ごとに別の書体を割り当てる
   （環境によっては等幅の書体になる）ので、この種類だけ書体を指定して揃える */
QAbstractItemView, QHeaderView, QMenu, QMessageBox, QMessageBox QLabel, QToolTip { font-family: "Yu Gothic UI"; }

QToolBar {
    background: $card; border: none; border-bottom: 1px solid $line;
    padding: 6px 8px; spacing: 4px;
}
QToolBar::separator { background: $line; width: 1px; margin: 4px 6px; }
QToolButton {
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 6px 10px; color: $text;
}
QToolButton:hover { background: $hover; }
QToolButton:pressed { background: $pressed; }
QToolButton:disabled { color: $disabled; }

#viewerBar QPushButton, #overflowPopup QPushButton { padding: 4px 8px; }
#overflowPopup { background: $card; border: 1px solid $border; border-radius: 8px; }
#inkTools QPushButton:checked { background: $accent_soft; color: $accent_text; border-color: $accent; font-weight: bold; }

QListView {
    background: $window; border: none; outline: none; padding: 8px;
}
QListView::item { color: $muted; }

QTabWidget::pane { background: transparent; border: none; border-top: 1px solid $line; top: -1px; }
QTabWidget > QWidget > QWidget { background: transparent; }
QTabBar::tab {
    background: transparent; color: $muted; padding: 8px 14px; margin-right: 2px;
    border: none; border-bottom: 2px solid transparent;
}
QTabBar::tab:hover { color: $text; }
QTabBar::tab:selected { color: $accent_text; border-bottom: 2px solid $accent; font-weight: bold; }

QPushButton {
    background: $input; border: 1px solid $border; border-radius: 8px; padding: 6px 14px;
}
QPushButton:hover { background: $hover; border-color: $muted; }
QPushButton:pressed { background: $pressed; }
QPushButton:default { background: $accent; color: #ffffff; border-color: $accent; }
QPushButton:default:hover { background: $accent_hover; }
QPushButton:disabled { background: $card; color: $disabled; border-color: $line; }
QPushButton:flat { border: none; background: transparent; color: $accent_text; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
    background: $input; border: 1px solid $border; border-radius: 6px; padding: 4px 8px;
    selection-background-color: $accent;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: $accent; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: url($arrow_down); width: 10px; height: 10px; margin-right: 8px; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {
    width: 20px; border: none; background: transparent; subcontrol-origin: border;
}
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-position: top right; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-position: bottom right; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url($arrow_up); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url($arrow_down); width: 10px; height: 10px; }
QComboBox QAbstractItemView {
    background: $input; border: 1px solid $border; selection-background-color: $accent_soft;
    selection-color: $text; outline: none;
}

QGroupBox {
    background: $card; border: 1px solid $line; border-radius: 10px;
    margin-top: 6px; padding: 30px 12px 12px 12px; font-weight: bold; color: $text;
}
QGroupBox::title {
    subcontrol-origin: padding; subcontrol-position: top left; left: 12px; top: 8px;
    padding: 0; background: transparent;
}
QGroupBox QLabel, QGroupBox QCheckBox, QGroupBox QRadioButton { font-weight: normal; }

QCheckBox, QRadioButton { spacing: 8px; background: transparent; }
QCheckBox::indicator, QRadioButton::indicator, QGroupBox::indicator {
    width: 16px; height: 16px; border: 2px solid $muted; background: $input;
}
QCheckBox::indicator, QGroupBox::indicator { border-radius: 5px; }
QRadioButton::indicator { border-radius: 10px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover, QGroupBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked, QGroupBox::indicator:checked { background: $accent; border-color: $accent; image: url($check); }
QRadioButton::indicator:checked {
    width: 10px; height: 10px; background: #ffffff; border: 5px solid $accent;
}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color: $border; background: $card; }

QSlider:horizontal { min-height: 22px; background: transparent; }
QSlider::groove:horizontal { height: 6px; background: $line; border-radius: 3px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 3px; }
QSlider::handle:horizontal {
    width: 16px; height: 16px; margin: -7px 0; border-radius: 10px; background: $input; border: 2px solid $accent;
}
QSlider::handle:horizontal:hover { background: $accent_soft; }
QSlider::groove:horizontal:disabled { background: $card; }
QSlider::sub-page:horizontal:disabled { background: $border; }
QSlider::handle:horizontal:disabled { border-color: $border; }
QProgressBar {
    background: $line; border: none; border-radius: 6px; text-align: center; height: 12px;
}
QProgressBar::chunk { background: $accent; border-radius: 6px; }

QMenu {
    background: $card; border: 1px solid $border; border-radius: 10px; padding: 6px;
}
QMenu::item { padding: 7px 24px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: $accent_soft; color: $text; }
QMenu::item:disabled { color: $disabled; }
QMenu::separator { height: 1px; background: $line; margin: 5px 8px; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: $scroll; border-radius: 4px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll; border-radius: 4px; min-width: 36px; }
QScrollBar::handle:horizontal:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QSplitter::handle { background: transparent; }
QStatusBar { background: $card; border-top: 1px solid $line; color: $muted; }
QToolTip {
    background: $tip_bg; color: $tip_fg; border: none; padding: 5px 8px; border-radius: 6px;
}

/* 役割ごとの文字色・線（部品側は色を直接持たず、ここで配色ごとに決める） */
QLabel[tone="muted"] { color: $muted; }
QLabel[tone="error"] { color: $error; }
QLabel[tone="ok"] { color: $ok; }
QLabel[tone="warn"] { color: $warn_fg; background: $warn_bg; border-radius: 6px; padding: 6px 8px; }
QLabel[role="title"] { font-size: 15px; font-weight: bold; color: $accent_text; }
QFrame[role="hline"] { color: $border; }
QFrame[role="vsep"] { background: $line; border: none; }
#stage { background: $stage; }

/* 画面ごとの実行ボタン（青で目立たせる。ダイアログの既定ボタンと同じ見た目） */
QPushButton[role="primary"] { background: $accent; color: #ffffff; border-color: $accent; }
QPushButton[role="primary"]:hover { background: $accent_hover; }
QPushButton[role="primary"]:disabled { background: $card; color: $disabled; border-color: $line; }

/* 履歴のドロワー（左から出るので、右側の角だけ丸める） */
#historyPanel {
    background: $card; border-right: 1px solid $border;
    border-top-right-radius: 10px; border-bottom-right-radius: 10px;
}
#historyPanel QPushButton { padding: 4px 10px; }
#historyPanel QPushButton:focus { border-color: $accent; }
#historyList { background: transparent; border: none; padding: 0; }
#historyList::item { color: $text; padding: 8px 10px; border: 1px solid transparent; border-radius: 8px; }
#historyList::item:hover { background: $hover; }
#historyList::item:selected { background: $accent_soft; border-color: $accent; color: $text; }

/* 何も開いていないときの「最近のファイル」 */
QPushButton[role="recent"] { text-align: left; padding: 6px 12px; }

/* 下に数秒出る知らせ */
#toast { background: $card; border: 1px solid $accent; border-radius: 10px; }
#toast QPushButton { padding: 4px 12px; }
#toast QPushButton[role="toastClose"] { background: transparent; border: none; padding: 4px 8px; }

/* 文書タブの ✕ */
QTabBar::close-button { image: url($close); subcontrol-position: right; width: 14px; height: 14px; }
QTabBar::close-button:hover { image: url($close_hover); }

/* リボン */
#ribbon { background: $ribbon; }
#ribbon QLabel { background: transparent; }
#ribbonPage { background: $ribbon_page; border-radius: 6px; }
#ribbon QToolButton { color: $text; background: transparent; padding: 4px 8px; border: 1px solid transparent; border-radius: 5px; }
#ribbon QToolButton:hover { background: $ribbon_hover; border-color: $ribbon_line; }
#ribbon QToolButton:pressed { background: $pressed; }
#ribbon QToolButton:checked { background: $accent_soft; border-color: $accent; }
#ribbon QToolButton:disabled { color: $disabled; }
#ribbon QToolButton#optionsButton::menu-indicator { image: none; width: 0; }
#ribbon QLabel#ribbonCaption { color: $muted; font-size: 11px; }
#ribbon QLabel#ribbonHint { color: $muted; padding: 18px 8px; }
#ribbon QFrame#ribbonSep { color: $ribbon_line; }
#ribbonTabs::tab { color: $muted; background: transparent; padding: 6px 14px; margin-right: 2px; border: none; border-bottom: 2px solid transparent; }
#ribbonTabs::tab:hover { color: $text; }
#ribbonTabs::tab:selected { color: $text; border-bottom: 2px solid $accent; }
"""


def set_mode(app: QApplication, mode_name: str) -> None:
    """配色を切り替えて、開いている窓（タイトルバーも）に反映する。"""
    global _mode
    _mode = mode_name if mode_name in PALETTES else DARK
    if hasattr(app.styleHints(), "setColorScheme"):
        # Windows 側の配色設定に左右されないよう、選んだ配色に固定する
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if _mode == DARK else Qt.ColorScheme.Light)
    app.setPalette(_qpalette(PALETTES[_mode]))
    app.setStyleSheet(build_qss(_mode))
    for w in app.topLevelWidgets():
        if w.isWindow() and w.isVisible():
            paint_titlebar(w)


def paint_titlebar(window) -> None:
    """窓（QWidget か QWindow）のタイトルバーを、いまの配色に合わせる（Windows のみ）。"""
    titlebar.apply(window, dark=_mode == DARK, caption=color("ribbon"), text=color("text"))


def apply_theme(app: QApplication, mode_name: str = DARK) -> None:
    app.setStyle("Fusion")
    font = app.font()
    # 書体はアプリのフォントで決める（スタイルシートの「* { font-family }」は全部品で書体を探し直すので、
    # 起動が 0.1〜0.2 秒遅くなる）。Yu Gothic UI は Windows 10 以降に必ずある
    font.setFamily("Yu Gothic UI")
    font.setPointSizeF(max(font.pointSizeF(), 9.5))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    set_mode(app, mode_name)
    # あとから開くダイアログのタイトルバーも同じ色にする
    app.focusWindowChanged.connect(lambda w: paint_titlebar(w) if w is not None else None)
