import sys, os, time, tempfile
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
tmp=Path(tempfile.mkdtemp())
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp))
app=QApplication([])
import pypdf
from pdftool.ui.main_window import MainWindow
def pump(t=0.4):
    t0=time.time()
    while time.time()-t0<t: app.processEvents(); time.sleep(0.01)
from reportlab.pdfgen import canvas
a=tmp/"sample.pdf"; c=canvas.Canvas(str(a))
for i in range(4): c.setFont("Helvetica",40); c.drawString(100,700,f"Sample {i+1}"); c.showPage()
c.save()
w=MainWindow(); w._confirm_discard=lambda *_:True; w.resize(1260,900); w.show()
w.open_files([str(a)]); pump(1.5)
out=Path("/tmp/e2e_shots"); out.mkdir(exist_ok=True)
w.ribbon.tab_bar.setCurrentIndex(0)
for cid in ["panel_export","panel_compress","panel_batch"]:
    a_=w.commands.get(cid).action; a_.trigger(); pump(0.6); w.grab().save(str(out/f"{cid}.png"))
for i in (1,2):
    w.ribbon.tab_bar.setCurrentIndex(i); pump(0.3); w.grab().save(str(out/f"tab{i}.png"))
w.ribbon.tab_bar.setCurrentIndex(1)
w.commands.get("panel_pageedit").action.trigger(); pump(0.6); w.grab().save(str(out/"pageedit.png"))
w.act_viewer.setChecked(True); pump(1.2); w.grab().save(str(out/"viewer.png"))
w.thumb_worker.stop()
