# -*- mode: python ; coding: utf-8 -*-
#
# 1 ファイル版（onefile）の PyInstaller ビルド定義。配布の主はフォルダ形式の pdftool.spec。
# 1 ファイル版は起動のたびに一時フォルダへ展開するので起動が遅く、自動更新もできない
# （updater.is_onefile() で判定し、リリースページへ案内する）。持ち運び・お試し用。
# 中身（Analysis）は pdftool.spec と同じ。
# build.bat は先に scripts/bundle_ghostscript.py を実行して vendor/gs/ を用意する
# （実機にインストール済みの Ghostscript から必要な分だけコピーする）。
# 手動で作り直す場合は先に `python scripts/bundle_ghostscript.py` を実行してから:
#   .venv\Scripts\pyinstaller --noconfirm pdftool_onefile.spec
# pypdfium2 / pypdfium2_raw は pyinstaller-hooks-contrib に同梱フックがあるが、
# collect_all を明示しておくことでバージョン差異があっても安定して拾えるようにしている。
import base64
import io
import os
import sys
from pathlib import Path

from PIL import Image
from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []
tmp_ret = collect_all('pypdfium2_raw')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pypdfium2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
for _pkg in ('pikepdf', 'lxml'):   # 保存時の可逆な詰め直し（core/pdfpack.py）
    tmp_ret = collect_all(_pkg)
    datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

# 同梱 Ghostscript（vendor/gs。scripts/bundle_ghostscript.py が用意する）。_internal/gs/ に置かれる。
# 無ければ Ghostscript 抜きでビルドされ、実行時は外部インストールを検出するモードになる
# （gs_locator.find_ghostscript が sys._MEIPASS/gs/bin/... → PATH → Program Files の順で探す）。
_vendor_gs = Path('vendor/gs')
if _vendor_gs.is_dir():
    for _f in _vendor_gs.rglob('*'):
        if _f.is_file():
            # vendor/gs/bin/x.exe -> 展開先フォルダ 'gs/bin' に元のファイル名のまま置く
            datas.append((str(_f), str(_f.relative_to(_vendor_gs.parent).parent)))


# アプリのアイコン（scripts/make_icon.py で作る）。窓のアイコン用に同梱もする
datas.append(('assets/relier.png', 'assets'))


a = Analysis(
    ['src/pdftool/__main__.py'],
    pathex=['src'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# 起動中の画面。1 ファイル版は展開が終わるまで Python が動かないので、PyInstaller の起動役(bootloader)に
# 表示させる。絵は scripts/make_splash.py で作り、Tcl に埋め込む。ビルドする Python に tkinter と Pillow が要る。
#
# 進捗: 起動役はファイルを展開するたびにその名前を Tcl の status_text に入れるので、展開済みの大きさの
#       割合をゲージにする（展開が 0〜90%。残りは pdftool/__main__.py が "@95" のように知らせる）。
#       場面もこの割合に合わせて進み、最後に「Relier」の画面になる。
# ×:    画面を消して「取りやめ」の目印ファイルを置く。展開は途中で止めると一時フォルダが残るので最後まで
#       進み、直後に __main__.py が目印を見て終了する（一時フォルダは起動役が消す）。
# 画面を閉じるのは __main__.py（pyi_splash.close）。
sys.path.insert(0, 'scripts')
from make_splash import H, SCENES, W  # noqa: E402

# 下の Tcl は半角英数字だけで書く（PyInstaller は文字数をバイト数として書くので、日本語を入れると末尾が欠ける）。
#   _flag: 取りやめの目印ファイル（__main__.py と同じ場所・名前）
#   _animate: 1 つの場面は最低 0.6 秒見せてから、進み具合に合う場面へ切り替える。
#             場面の最後まで来たら、後ろの 1/3 を行き来して動きを保つ
_SPLASH_TCL = r'''
set _frames {@FRAMES@}
set _starts {@STARTS@}
set _lengths {@LENGTHS@}
array set _size {@SIZES@}
set _total @TOTAL@
set _done 0
set _progress 0.0
set _shown_progress 0.0
set _scene 0
set _tick 9
set _last -1

image create photo _anim
.root.canvas create image @CX@ @CY@ -image _anim
.root.canvas create rectangle 0 @BAR_TOP@ @W@ @H@ -fill "#2a2a31" -outline ""
.root.canvas create rectangle 0 @BAR_TOP@ 0 @H@ -fill "#ff4a2e" -outline "" -tag gauge
.root.canvas create text @CX@ @TEXT_Y@ -fill "#8a8a92" -font {Helvetica 9} -tag percent

set _tmp /tmp
foreach v {TMP TEMP TMPDIR} { if {[info exists env($v)] && $env($v) ne ""} { set _tmp $env($v) } }
set _flag [file join $_tmp "relier_cancel_[pid]"]
catch { file delete $_flag }

image create photo _close -data {@CLOSE@}
image create photo _close_hover -data {@CLOSE_HOVER@}
.root.canvas create image @CLOSE_X@ 22 -image _close -activeimage _close_hover -tag closebtn
.root.canvas bind closebtn <Enter> { .root.canvas configure -cursor hand2 }
.root.canvas bind closebtn <Leave> { .root.canvas configure -cursor {} }
.root.canvas bind closebtn <ButtonRelease-1> {
    catch { close [open $_flag w] }
    wm withdraw .
}

proc _on_status {args} {
    global status_text _size _total _done _progress
    if {[string index $status_text 0] eq "@"} {
        set p [expr {[string range $status_text 1 end] / 100.0}]
    } else {
        set name [string map {\\ /} $status_text]
        if {![info exists _size($name)]} return
        incr _done $_size($name)
        unset _size($name)
        set p [expr {0.9 * $_done / $_total}]
    }
    if {$p > $_progress} { set _progress $p }
}
set status_text ""
trace add variable status_text write _on_status

proc _animate {} {
    global _frames _starts _lengths _progress _shown_progress _scene _tick _last
    set count [llength $_starts]
    set want [expr {min($count - 1, int($_progress * $count))}]
    incr _tick
    if {$want > $_scene && $_tick >= 18} {
        set _scene $want
        set _tick 0
    }
    set len [lindex $_lengths $_scene]
    set i $_tick
    if {$i >= $len} {
        set span [expr {$len / 3}]
        set back [expr {($i - $len) % (2 * $span)}]
        if {$back >= $span} { set back [expr {2 * $span - 1 - $back}] }
        set i [expr {$len - 1 - $back}]
    }
    set n [expr {[lindex $_starts $_scene] + $i}]
    if {$n != $_last} {
        _anim configure -data [lindex $_frames $n]
        set _last $n
    }
    set _shown_progress [expr {$_shown_progress + ($_progress - $_shown_progress) * 0.2}]
    .root.canvas coords gauge 0 @BAR_TOP@ [expr {@W@ * $_shown_progress}] @H@
    .root.canvas itemconfigure percent -text "[expr {round($_shown_progress * 100)}]%"
    after 33 _animate
}
_animate
'''


def _png_base64(image):
    buf = io.BytesIO()
    image.save(buf, 'PNG')
    return base64.b64encode(buf.getvalue()).decode('ascii')


def _splash_animation():
    sheet = Image.open('assets/splash_frames.png').convert('RGB')
    frames = [_png_base64(sheet.crop((0, top, W, top + H))) for top in range(0, sheet.height, H)]
    lengths = [scene[1] for scene in SCENES]
    assert sum(lengths) == len(frames), 'scripts/make_splash.py を実行して画像を作り直してください'
    starts = [sum(lengths[:i]) for i in range(len(lengths))]
    sizes = {name.replace('\\', '/'): os.path.getsize(path)
             for name, path, _kind in [*a.binaries, *a.datas] if os.path.isfile(path)}
    values = {
        'FRAMES': ' '.join(frames),
        'STARTS': ' '.join(map(str, starts)),
        'LENGTHS': ' '.join(map(str, lengths)),
        'SIZES': ' '.join('{%s} %d' % item for item in sizes.items()),
        'TOTAL': max(1, sum(sizes.values())),
        'W': W, 'H': H, 'CX': W // 2, 'CY': H // 2, 'BAR_TOP': H - 5, 'TEXT_Y': H - 17, 'CLOSE_X': W - 22,
        'CLOSE': _png_base64(Image.open('assets/splash_close.png')),
        'CLOSE_HOVER': _png_base64(Image.open('assets/splash_close_hover.png')),
    }
    script = _SPLASH_TCL
    for key, value in values.items():
        script = script.replace('@%s@' % key, str(value))
    assert script.isascii(), 'Tcl に半角英数字以外が入っています（末尾が欠けて動かなくなる）'
    return script


class _AnimatedSplash(Splash):
    def generate_script(self):
        return super().generate_script() + "\n" + _splash_animation()


splash = _AnimatedSplash(
    'assets/splash.png',
    binaries=a.binaries,
    datas=a.datas,
    always_on_top=False,     # ほかの窓の操作を邪魔しない
)

# 出力: dist/Relier-onefile.exe（Release の添付名。v0.3.3 以前が探す PDFUtility.exe とは別名にする）
exe = EXE(
    pyz,
    a.scripts,
    splash,
    splash.binaries,
    a.binaries,
    a.datas,
    [],
    name='Relier-onefile',
    icon='assets/relier.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
