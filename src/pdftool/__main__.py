"""エントリポイント: `python -m pdftool [PDF...]`（exe化後は PDFユーティリティ.exe [PDF...]）"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path


def _log_path() -> Path:
    return Path(tempfile.gettempdir()) / "pdftool_error.log"


def _cancel_requested() -> bool:
    """起動中画面の×が押されたか（1 ファイル版。pdftool_onefile.spec が目印ファイルを置く）。目印は消す。"""
    try:
        (Path(tempfile.gettempdir()) / f"relier_cancel_{os.getppid()}").unlink()
    except OSError:
        return False
    return True


def _splash_progress(percent: int) -> None:
    """起動中画面の進捗ゲージを進める。"""
    try:
        import pyi_splash

        pyi_splash.update_text(f"@{percent}")
    except Exception:  # noqa: BLE001 — 起動中画面が無い
        pass


def _icon_path() -> Path:
    """アプリのアイコン。exe では展開先、ソース実行ではリポジトリの assets/。"""
    base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parents[2]
    return Path(base) / "assets" / "relier.png"


def _close_splash() -> None:
    """1 ファイル版の起動中画面（pdftool_onefile.spec の Splash）を閉じる。それ以外では何もしない。"""
    try:
        import pyi_splash

        pyi_splash.close()
    except Exception:  # noqa: BLE001 — 起動中画面が無い（開発時・フォルダ版）
        pass


def _install_excepthook() -> None:
    """exe化(--windowed)するとコンソールが無く、素の例外は何も表示されず消えてしまう。
    ログファイルに書き出し、QApplication があればダイアログでも知らせる。"""

    def hook(exc_type, exc, tb) -> None:
        _close_splash()
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log_path = _log_path()
        try:
            log_path.write_text(text, encoding="utf-8")
        except OSError:
            pass
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox

            if QApplication.instance() is not None:
                QMessageBox.critical(
                    None, "予期しないエラー",
                    f"予期しないエラーが発生しました。アプリを再起動してください。\n\nログ: {log_path}",
                )
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    _install_excepthook()
    argv = list(sys.argv[1:] if argv is None else argv)
    if _cancel_requested():
        return 0
    _splash_progress(92)
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from pdftool.core.images import is_image
    from pdftool.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setOrganizationName("pdftool")
    app.setApplicationName("PDFUtility")      # 設定の保存先（MainWindow と同じ）
    app.setWindowIcon(QIcon(str(_icon_path())))
    from PySide6.QtCore import QSettings

    from pdftool.ui.theme import apply_theme, paint_titlebar, saved_mode

    apply_theme(app, saved_mode(QSettings()))
    _splash_progress(96)
    win = MainWindow()
    if _cancel_requested():
        win.close()
        return 0
    win.restore_window()         # 前回の大きさと位置
    _splash_progress(100)
    paint_titlebar(win)          # 表示する前に塗って、白いタイトルバーが一瞬出ないようにする
    win.show()
    app.processEvents()          # 画面を描いてから起動中の表示を消す
    _close_splash()
    from pdftool.utils import updater

    if updater.is_frozen():      # exe 版だけ、起動時に最新版を確認する
        win.check_for_update()
    files = [Path(a) for a in argv if a.lower().endswith(".pdf") or is_image(a)]
    win.restore_tabs(files)      # 前回のタブを開き直してから、指定されたファイルを開く
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
