"""リボンのボタンに付けるアイコン（SVG をコードの中に書き、QIcon にして使う）。

下の色はダーク配色用。ライト配色では、描くときに濃い色へ置き換える。32×32 の枠、線の太さ 2。
命令 id ごとに 1 つ（ICONS）。ファイルを持たないので、PyInstaller の同梱設定は要らない。
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from pdftool.ui import theme

INK = "#e5e7eb"          # 線の基本色（明るい灰色）
BLUE, GREEN, RED, AMBER, CYAN, VIOLET, PINK = "#60a5fa", "#4ade80", "#f87171", "#fbbf24", "#22d3ee", "#a78bfa", "#f472b6"

# ライト配色では、明るい地でも見える濃い色にする
_LIGHT_COLORS = {INK: "#4b5563", BLUE: "#2563eb", GREEN: "#15803d", RED: "#dc2626", AMBER: "#b45309",
                 CYAN: "#0e7490", VIOLET: "#7c3aed", PINK: "#db2777"}

_WRAP = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" fill="none" stroke-width="2" '
         'stroke-linecap="round" stroke-linejoin="round">{}</svg>')


def _doc(color: str = INK) -> str:
    """ページの輪郭（右上が折れた紙）。"""
    return (f'<path d="M8 3h11l6 6v20H8z" stroke="{color}"/><path d="M19 3v6h6" stroke="{color}"/>')


def _arrow_circle(color: str, flip: bool) -> str:
    """回転（円弧と矢じり）。flip=True で左回り。"""
    g = f'<g transform="translate(32 0) scale(-1 1)">{{}}</g>' if flip else "{}"
    body = (f'<path d="M25 16a9 9 0 1 1-3-6.7" stroke="{color}"/>'
            f'<path d="M25 5v6h-6" stroke="{color}"/>')
    return g.format(body)


ICONS: dict[str, str] = {
    "open": f'<path d="M3 9a2 2 0 0 1 2-2h7l3 3h12a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" stroke="{AMBER}" fill="{AMBER}" fill-opacity=".25"/>',
    "append": _doc() + f'<path d="M16 15v9M11.5 19.5h9" stroke="{GREEN}"/>',
    "save": (f'<path d="M5 5h18l4 4v18H5z" stroke="{BLUE}" fill="{BLUE}" fill-opacity=".2"/>'
             f'<path d="M10 5v7h11V5M10 27v-8h12v8" stroke="{BLUE}"/>'),
    "close_tab": f'<rect x="4" y="7" width="24" height="18" rx="3" stroke="{INK}"/><path d="M12 12l8 8M20 12l-8 8" stroke="{RED}"/>',
    "undo": f'<path d="M12 8L6 14l6 6" stroke="{CYAN}"/><path d="M6 14h13a7 7 0 0 1 0 14h-6" stroke="{CYAN}"/>',
    "redo": f'<path d="M20 8l6 6-6 6" stroke="{CYAN}"/><path d="M26 14H13a7 7 0 0 0 0 14h6" stroke="{CYAN}"/>',
    "select_all": (f'<rect x="4" y="4" width="24" height="24" rx="3" stroke="{BLUE}" stroke-dasharray="4 3"/>'
                   f'<path d="M10 16l4 4 8-9" stroke="{GREEN}"/>'),
    "select_none": (f'<rect x="4" y="4" width="24" height="24" rx="3" stroke="{INK}" stroke-dasharray="4 3"/>'
                    f'<path d="M11 11l10 10M21 11L11 21" stroke="{RED}"/>'),
    "rot_l": _arrow_circle(VIOLET, True),
    "rot_r": _arrow_circle(VIOLET, False),
    "delete": (f'<path d="M5 8h22M12 8V5h8v3M8 8l1 20h14l1-20" stroke="{RED}"/>'
               f'<path d="M13 13v11M19 13v11" stroke="{RED}"/>'),
    "to_head": f'<path d="M6 5h20" stroke="{INK}"/><path d="M16 27V11M9 17l7-7 7 7" stroke="{BLUE}"/>',
    "to_tail": f'<path d="M6 27h20" stroke="{INK}"/><path d="M16 5v16M9 15l7 7 7-7" stroke="{BLUE}"/>',
    "panel_pageedit": (_doc() + f'<path d="M14 24l9-9 3 3-9 9h-3z" stroke="{AMBER}" fill="{AMBER}" fill-opacity=".3"/>'),
    "insert_pdf": _doc() + f'<path d="M16 12v10M12 18l4 4 4-4" stroke="{GREEN}"/>',
    "halve": (_doc() + f'<path d="M16.5 3v26" stroke="{AMBER}" stroke-dasharray="3 2"/>'
                       f'<path d="M12 18l-3 3 3 3M21 18l3 3-3 3" stroke="{AMBER}"/>'),
    "split": _doc() + f'<path d="M15 21h12M23 16l5 5-5 5" stroke="{GREEN}"/>',
    "blank": f'<path d="M8 3h11l6 6v20H8z" stroke="{INK}" stroke-dasharray="3 3"/><path d="M19 3v6h6" stroke="{INK}"/><circle cx="21" cy="22" r="5" stroke="{CYAN}"/><path d="M25 26l3 3" stroke="{CYAN}"/>',
    "trim": f'<path d="M9 3v20h20M3 9h20v20" stroke="{AMBER}"/>',
    "stamp_number": _doc() + f'<path d="M13 19l3-3v9" stroke="{BLUE}"/>',
    "stamp_watermark": _doc() + f'<path d="M12 25l8-9" stroke="{PINK}"/><path d="M13 16h6l-3 9" stroke="{PINK}" opacity=".0"/><text x="9.5" y="22" font-size="9" fill="{PINK}" stroke="none" transform="rotate(-30 16 20)">ABC</text>',
    "stamp_label": f'<path d="M4 6h13l11 11-10 10L4 16z" stroke="{AMBER}" fill="{AMBER}" fill-opacity=".25"/><circle cx="10" cy="12" r="2" stroke="{AMBER}"/>',
    "impose": f'<rect x="4" y="4" width="10" height="10" rx="1" stroke="{VIOLET}"/><rect x="18" y="4" width="10" height="10" rx="1" stroke="{VIOLET}"/><rect x="4" y="18" width="10" height="10" rx="1" stroke="{VIOLET}"/><rect x="18" y="18" width="10" height="10" rx="1" stroke="{VIOLET}"/>',
    "redact": _doc() + f'<path d="M12 15h10M12 20h10M12 25h6" stroke="{INK}" opacity=".0"/><rect x="11" y="14" width="12" height="4" fill="#111827" stroke="{RED}"/><rect x="11" y="21" width="9" height="4" fill="#111827" stroke="{RED}"/>',
    "ink": f'<path d="M5 27l3-9L22 4l6 6-14 14z" stroke="{AMBER}" fill="{AMBER}" fill-opacity=".25"/><path d="M19 7l6 6M8 18l6 6" stroke="{AMBER}"/>',
    "ins_text": f'<rect x="4" y="6" width="24" height="20" rx="1" stroke="{INK}" stroke-dasharray="3 3"/><path d="M11 12h10M16 12v10" stroke="{BLUE}"/>',
    "ins_shape": f'<rect x="4" y="12" width="15" height="15" rx="1" stroke="{BLUE}" fill="{BLUE}" fill-opacity=".25"/><circle cx="21" cy="12" r="8" stroke="{AMBER}"/>',
    "ins_image": f'<rect x="4" y="6" width="24" height="20" rx="2" stroke="{INK}"/><circle cx="11" cy="13" r="2" stroke="{AMBER}"/><path d="M5 24l8-7 5 4 4-3 6 6" stroke="{GREEN}"/>',
    "finish_preview": f'<path d="M3 16s5-9 13-9 13 9 13 9-5 9-13 9S3 16 3 16z" stroke="{CYAN}"/><circle cx="16" cy="16" r="4" stroke="{CYAN}"/>',
    "finish_save": _doc() + f'<path d="M12 20l3 3 6-7" stroke="{GREEN}"/>',
    "finish_cancel": f'<circle cx="16" cy="16" r="12" stroke="{RED}"/><path d="M10.5 10.5l11 11" stroke="{RED}"/>',
    "panel_export": (f'<rect x="3" y="5" width="26" height="18" rx="2" stroke="{INK}"/><circle cx="10" cy="12" r="2" stroke="{AMBER}"/>'
                     f'<path d="M3 20l8-6 6 5 4-3 8 6M16 27v-1" stroke="{GREEN}"/>'),
    "panel_compress": (f'<path d="M5 5h22v22H5z" stroke="{INK}" opacity=".5"/><path d="M5 5l8 8M27 5l-8 8M5 27l8-8M27 27l-8-8" stroke="{BLUE}"/>'
                       f'<path d="M9 13h4V9M23 13h-4V9M9 19h4v4M23 19h-4v4" stroke="{BLUE}"/>'),
    "panel_batch": (f'<path d="M3 9a2 2 0 0 1 2-2h7l3 3h12a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" stroke="{INK}"/>'
                    f'<path d="M10 16h12M10 21h12" stroke="{VIOLET}"/>'),
    "viewer": f'<rect x="4" y="5" width="24" height="18" rx="2" stroke="{CYAN}"/><path d="M12 27h8M16 23v4" stroke="{CYAN}"/><path d="M12 14l3 3 5-6" stroke="{CYAN}" opacity=".0"/><circle cx="16" cy="14" r="4" stroke="{CYAN}"/>',
    "history": f'<circle cx="16" cy="16" r="11" stroke="{INK}"/><path d="M16 9v7l5 3" stroke="{BLUE}"/>',
    "ribbon_collapse": f'<rect x="4" y="5" width="24" height="7" rx="1" stroke="{INK}"/><path d="M11 22l5-5 5 5" stroke="{BLUE}"/>',
    "options": (f'<circle cx="16" cy="16" r="4" stroke="{INK}"/><path d="M13.5 4h5l.8 3.6 2.4 1.4 3.5-1.1 2.5 4.3'
                f'-2.7 2.5v2.6l2.7 2.5-2.5 4.3-3.5-1.1-2.4 1.4-.8 3.6h-5l-.8-3.6-2.4-1.4-3.5 1.1-2.5-4.3 2.7-2.5'
                f'v-2.6L4.300 12.2l2.5-4.3 3.5 1.100 2.4-1.400z" stroke="{INK}"/>'),
    "ribbon_customize": (f'<path d="M5 9h12M23 9h4M5 16h4M15 16h12M5 23h14M25 23h2" stroke="{INK}"/>'
                         f'<circle cx="20" cy="9" r="3" stroke="{AMBER}"/><circle cx="12" cy="16" r="3" stroke="{AMBER}"/><circle cx="22" cy="23" r="3" stroke="{AMBER}"/>'),
}


def icon_for(command_id: str, size: int = 32) -> QIcon:
    """命令 id のアイコン（いまの配色）。無い id は空のアイコン。"""
    return _render(command_id, size, theme.mode())


@lru_cache(maxsize=None)
def _render(command_id: str, size: int, mode: str) -> QIcon:
    body = ICONS.get(command_id)
    if body is None:
        return QIcon()
    svg = _WRAP.format(body)
    if mode == theme.LIGHT:
        for dark, light in _LIGHT_COLORS.items():
            svg = svg.replace(dark, light)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    icon = QIcon()
    for px in (size, size * 2):          # 高解像度の画面でもにじまないよう 2 倍も作る
        img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(p)
        p.end()
        icon.addPixmap(QPixmap.fromImage(img))
    return icon
