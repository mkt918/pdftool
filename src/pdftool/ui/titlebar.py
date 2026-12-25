"""Windows のタイトルバーの色を、アプリの配色に合わせる（DWM）。

窓の枠は Windows 標準のまま使う（スナップや最大化などの操作は変わらない）。
色の指定は Windows 11 以降。Windows 10 では暗い／明るいの切り替えだけが効く。
"""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtGui import QGuiApplication

_DARK_MODE = 20          # DWMWA_USE_IMMERSIVE_DARK_MODE
_BORDER_COLOR = 34       # DWMWA_BORDER_COLOR
_CAPTION_COLOR = 35      # DWMWA_CAPTION_COLOR
_TEXT_COLOR = 36         # DWMWA_TEXT_COLOR


def colorref(hex_color: str) -> int:
    """'#rrggbb' を Windows の COLORREF（0x00BBGGRR）にする。"""
    h = hex_color.lstrip("#")
    return int(h[0:2], 16) | int(h[2:4], 16) << 8 | int(h[4:6], 16) << 16


def apply(window, *, dark: bool, caption: str, text: str) -> None:
    """window（QWidget の窓か QWindow）のタイトルバーを塗る。Windows 以外では何もしない。"""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        dwm = ctypes.windll.dwmapi
        for attr, value in ((_DARK_MODE, int(dark)), (_CAPTION_COLOR, colorref(caption)),
                            (_TEXT_COLOR, colorref(text)), (_BORDER_COLOR, colorref(caption))):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except (OSError, AttributeError):      # 古い Windows では色を変えられないだけ
        pass
