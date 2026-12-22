import sys, os, tempfile
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QToolButton
tmp=Path(tempfile.mkdtemp())
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp))
app=QApplication([])
from pdftool.ui.main_window import MainWindow
w=MainWindow(); w.resize(1260,900); w.show(); app.processEvents()
rb=w.ribbon
print("window min", w.minimumSizeHint(), "ribbon min", rb.minimumSizeHint())
for i in range(rb.pages.count()):
    pg=rb.pages.widget(i)
    need=sum(pg.layout().itemAt(j).widget().sizeHint().width() for j in range(pg.layout().count()) if pg.layout().itemAt(j).widget())
    print(i, rb.tab_titles()[i], "need~", need, "page min", pg.minimumSizeHint().width())
    for b in pg.findChildren(QToolButton):
        if b.defaultAction() is not None:
            fm=b.fontMetrics(); tw=fm.horizontalAdvance(b.text())
            if tw+16>62: print("   long label:", b.text(), tw)
w.thumb_worker.stop()
w.resize(600,500); app.processEvents(); print("after resize", w.width(), w.minimumWidth())
w._sync_min_width(); print("resync", w.minimumWidth(), rb.minimumSizeHint().width(), [rb.pages.widget(i).minimumSizeHint().width() for i in range(4)])
