"""表示の点検用: アプリの各画面を画像にする（データは架空。ウィンドウは画面に出さない）。

使い方（PowerShell。Windows の実描画で撮る）:
    $env:QT_QPA_PLATFORM = "windows"
    .venv/Scripts/python scripts/debug_screens.py 出力先フォルダ [dark]
150% 表示の確認は QT_SCALE_FACTOR=1.5 も設定する。dark は Windows がダークモードの状況。
"""

import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "tests"))

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
app = QApplication([])
tmp = Path(tempfile.mkdtemp())
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp))
if "dark" in sys.argv:
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
from pdftool.ui.theme import apply_theme

apply_theme(app)
from PIL import Image, ImageDraw, ImageFont
from conftest import wait_until
from pdftool.core.ink import Stroke
from pdftool.ui.main_window import MainWindow

font = ImageFont.truetype(r"C:\Windows\Fonts\YuGothM.ttc", 60)
imgs = []
for i in range(8):
    im = Image.new("RGB", (1000, 1414), "white")
    d = ImageDraw.Draw(im)
    d.text((80, 100), f"配布資料（架空）{i + 1} ページ", fill="black", font=font)
    for k in range(10):
        d.rectangle((80, 260 + k * 100, 920 - (k * 37) % 300, 290 + k * 100), fill=(150, 150, 150))
    imgs.append(im)
src = tmp / "進路説明会の配布資料_とても長いファイル名のテスト版_確認用.pdf"
imgs[0].save(src, save_all=True, append_images=imgs[1:], resolution=120)


def show(widget):
    widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    widget.show()
    app.processEvents()


def grab(widget, name):
    for _ in range(5):
        app.processEvents()
    widget.grab().save(str(out / f"{name}.png"))
    print(name, widget.width(), widget.height())


w = MainWindow()
w._confirm_discard = lambda *_: True
w.resize(1366, 728)
show(w)
grab(w, "00_empty")
w.open_pdf(src)
wait_until(lambda: not w.model._pending, 20)
for _ in range(30):
    wait_until(lambda: False, 0.05)
export, compress, pageops, finish, batch = w.panels
names = ["export", "compress", "pageops", "finish", "batch"]
w.view.select_rows([1, 2])
for i, n in enumerate(names):
    w.tabs.setCurrentIndex(i)
    grab(w, f"1{i}_{n}")
# スクロールの下側
from PySide6.QtWidgets import QScrollArea
for i, panel in ((2, pageops), (3, finish)):
    w.tabs.setCurrentIndex(i)
    for b in (finish.num_box, finish.wm_box, finish.lb_box):
        b.setChecked(True)
    area = panel.findChild(QScrollArea)
    bar = area.verticalScrollBar()
    app.processEvents()
    bar.setValue(bar.maximum() // 2)
    grab(w, f"2{i}_mid")
    bar.setValue(bar.maximum())
    grab(w, f"2{i}_bottom")
    hb = area.horizontalScrollBar()
    print("  horizontal scroll needed:", names[i], hb.maximum(), "panel width", panel.width(), "content", area.widget().minimumSizeHint().width())
# 小さい画面
w.resize(960, 600)
for i in (0, 3, 4):
    w.tabs.setCurrentIndex(i)
    grab(w, f"3{i}_small")
print("min size", w.minimumSizeHint().width(), w.minimumSizeHint().height())
# ビューア
w.resize(1366, 728)
w.tabs.setCurrentIndex(0)
w.act_viewer.setChecked(True)
vw = w.viewer
vw.step(1)
wait_until(lambda: vw.right.image_rect() is not None and vw.left.image_rect() is not None, 20)
vw.set_tool("pen")
vw._on_stroke_done(vw.right, Stroke("pen", (220, 38, 38), 0.006, ((0.1, 0.2), (0.7, 0.25))))
grab(w, "40_viewer")
vw.bar._open_popup()
if vw.bar._popup.isVisible():
    grab(vw.bar._popup, "41_viewer_popup")
vw.bar._popup.hide()
w.act_side.setChecked(False)
w.resize(1920, 1040)
grab(w, "42_viewer_wide")
w.act_side.setChecked(True)
w.act_viewer.setChecked(False)
# ダイアログ
from pdftool.ui.redact_dialog import RedactDialog

dlg = RedactDialog(list(w.page_list.pages), {w.page_list[0]: ((0.1, 0.05, 0.6, 0.12),)}, {}, row=0, parent=w)
dlg.resize(980, 700)
show(dlg)
grab(dlg, "50_redact")
dlg.close()
from PySide6.QtWidgets import QMessageBox

shown = []


def fake_exec(self):
    show(self)
    grab(self, f"6{len(shown)}_msgbox")
    shown.append(1)
    self.hide()
    return 0


QMessageBox.exec = fake_exec
MainWindow._confirm_discard(w, "閉じる")
finish._notify_ink_saved(tmp / "26-12-01_進路説明会_annotated.pdf")
for box in w.findChildren(QMessageBox):
    if box.isVisible() or box.windowTitle() == "書き込みを保存しました":
        box.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        box.show()
        grab(box, "62_inksaved")
        box.close()
        break
w._preview_page(0)
from pdftool.ui.preview_dialog import PagePreviewDialog
orig_show = PagePreviewDialog.show
PagePreviewDialog.show = lambda self: (self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True), orig_show(self))
wait_until(lambda: w.findChildren(PagePreviewDialog), 10)
for p in w.findChildren(PagePreviewDialog)[-1:]:
    grab(p, "70_preview")
    p.close()
# バッチの結果表
w.tabs.setCurrentIndex(4)
folder = tmp / "batch"
folder.mkdir()
(folder / "とても長い名前の配布資料_第3回_進路ガイダンス_最終版.pdf").write_bytes(src.read_bytes())
(folder / "壊れた.pdf").write_bytes(b"x")
batch.folder_edit.setText(str(folder))
batch.radio_export.setChecked(True)
batch.e_dpi_spin.setValue(40)
batch._run()
wait_until(lambda: batch._worker is None, 30)
grab(w, "80_batch_result")
w.thumb_worker.stop()
w.close()
print("done")
