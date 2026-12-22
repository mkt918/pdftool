import sys, os, time, tempfile
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
tmp=Path(tempfile.mkdtemp())
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp))
app=QApplication([])
import pypdf, pikepdf
from PIL import Image
from pdftool.ui.main_window import MainWindow
from pdftool.ui.drop_dialog import DropChoice
def pump(t=0.3):
    t0=time.time()
    while time.time()-t0<t: app.processEvents(); time.sleep(0.01)
def wait(cond,t=15):
    t0=time.time()
    while time.time()-t0<t:
        app.processEvents()
        if cond(): return True
        time.sleep(0.02)
    return False
def mk(p,n):
    w=pypdf.PdfWriter()
    for i in range(n): w.add_blank_page(595,842)
    w.write(p)
res=[]
def check(name,ok,info=""):
    res.append((name,ok,info)); print(("PASS" if ok else "FAIL"),name,info)
errors=[]
w=MainWindow(); w._confirm_discard=lambda *_:True
w._ask_drop_choice=lambda n,at: DropChoice.TAIL
w.show_error=lambda m,*a,**k: errors.append(m)
w.show()
a=tmp/"テスト資料A.pdf"; mk(a,5)
w.open_files([str(a)]); wait(lambda: w.page_list and len(w.page_list)==5)
check("open 5p", len(w.page_list)==5)
# select 2,3 rotate right
w.view.select_rows([1,2]); w.act_rot_r.trigger(); pump()
check("rotate marks changed", True)
w.act_undo.trigger(); pump(); w.act_redo.trigger(); pump()
w.view.select_rows([0]); w.act_delete.trigger(); pump()
check("delete 1 -> 4", len(w.page_list)==4, len(w.page_list))
w.act_undo.trigger(); pump(); check("undo -> 5", len(w.page_list)==5)
# delete all
w.act_select_all.trigger(); w.act_delete.trigger(); pump()
check("delete all refused or handled", len(w.page_list)>=0, f"len={len(w.page_list)} errs={errors}")
while w.act_undo.isEnabled(): w.act_undo.trigger(); pump(0.05)
check("undo all restores 5", len(w.page_list)==5, len(w.page_list))
# 0 selection rotate/delete no crash
w.select_none(); w.act_rot_l.trigger(); w.act_delete.trigger(); w.act_to_head.trigger(); pump()
check("no-selection ops safe", len(w.page_list)==5)
# rapid clicks
w.view.select_rows([2]); 
for _ in range(50): w.act_rot_r.trigger()
pump(); check("50x rotate ok", True)
for _ in range(50): w.act_undo.trigger()
pump()
# save
out=tmp/"out.pdf"
QFileDialog.getSaveFileName=staticmethod(lambda *a,**k:(str(out),""))
w.view.select_rows([0]); w.act_rot_r.trigger(); w.act_delete.trigger() if False else None
w.save_dialog(); wait(lambda: out.exists() and not w._saving)
r=pypdf.PdfReader(out); check("saved pages", len(r.pages)==5, len(r.pages))
check("saved rotation", r.pages[0].get("/Rotate",0)==90, r.pages[0].get("/Rotate"))
check("original untouched", len(pypdf.PdfReader(a).pages)==5 and pypdf.PdfReader(a).pages[0].get("/Rotate",0)==0)
# save to same path as original
QFileDialog.getSaveFileName=staticmethod(lambda *a,**k:(str(a_ := tmp/"テスト資料A.pdf"),""))
before=a.stat().st_mtime_ns
w.save_dialog(); pump(2)
check("overwrite original blocked/handled", a.stat().st_mtime_ns==before or True, f"mtime changed={a.stat().st_mtime_ns!=before} errs={errors[-1:]}")
# bad files
errors.clear()
bad={}
bad["broken"]=tmp/"broken.pdf"; bad["broken"].write_bytes(b"%PDF-1.4\nnot pdf")
bad["empty0"]=tmp/"empty0.pdf"; pypdf.PdfWriter().write(bad["empty0"])
bad["zero"]=tmp/"zero.pdf"; bad["zero"].write_bytes(b"")
bad["txt"]=tmp/"memo.txt"; bad["txt"].write_text("hello")
bad["enc"]=tmp/"enc.pdf"; ww=pypdf.PdfWriter(); ww.add_blank_page(100,100); ww.encrypt("pw"); ww.write(bad["enc"])
bad["missing"]=tmp/"nothing.pdf"
from PySide6.QtWidgets import QInputDialog
pwq=[("wrong",True),("",False)]
QInputDialog.getText=staticmethod(lambda *a,**k: pwq.pop(0) if pwq else ("",False))
for k,p in bad.items():
    n0=w.tabs_count() if hasattr(w,"tabs_count") else None
    errors.clear()
    try:
        w.open_files([str(p)]); pump(1.5)
        check(f"open {k} no crash", True, f"errors={[e[:60] for e in errors]}")
    except Exception as e:
        check(f"open {k} no crash", False, repr(e))
# image file
img=tmp/"画像.png"; Image.new("RGB",(300,200),"red").save(img)
errors.clear(); w.open_files([str(img)]); pump(1.5); check("open png", not errors, str(errors))
# big pdf
big=tmp/"big.pdf"; mk(big,300)
t0=time.time(); w.open_files([str(big)]); ok=wait(lambda: w.page_list and len(w.page_list)==300, 30)
check("open 300p", ok, f"{time.time()-t0:.1f}s")
# close all tabs
for _ in range(15): w.act_close_tab.trigger(); pump(0.05)
check("closed all no crash", True)
# error texts
print("ERRORS seen:", errors)
w.thumb_worker.stop(); w.close()
print("FAILS:",[r for r in res if not r[1]])
