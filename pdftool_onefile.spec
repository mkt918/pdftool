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
# 表示させる。コマは assets/splash_frames.png（scripts/make_splash.py で作る）を切り分けて Tcl に埋め込み、
# 展開中も回る Tcl のタイマーで順に出す。閉じるのは pdftool/__main__.py（pyi_splash.close）。
# ビルドする Python に tkinter と Pillow が要る。
_SPLASH_INTRO = 45      # 最初の 1 回だけ出すコマ数（make_splash.py の INTRO と同じ）。残りを繰り返す


def _splash_animation():
    sheet = Image.open('assets/splash_frames.png').convert('RGB')
    w, h = 480, 240
    frames = []
    for top in range(0, sheet.height, h):
        buf = io.BytesIO()
        sheet.crop((0, top, w, top + h)).save(buf, 'PNG')
        frames.append(base64.b64encode(buf.getvalue()).decode('ascii'))
    loop = len(frames) - _SPLASH_INTRO
    return r'''
set _frames {%s}
set _started [clock milliseconds]
.root.canvas create image 240 120 -tag anim
proc _animate {} {
    global _frames _started
    set n [expr {([clock milliseconds] - $_started) / 33}]
    if {$n >= %d} { set n [expr {%d + ($n - %d) %% %d}] }
    set name _frame$n
    if {$name ni [image names]} { image create photo $name -data [lindex $_frames $n] }
    .root.canvas itemconfigure anim -image $name
    after 33 _animate
}
_animate
''' % (' '.join(frames), len(frames), _SPLASH_INTRO, _SPLASH_INTRO, loop)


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
