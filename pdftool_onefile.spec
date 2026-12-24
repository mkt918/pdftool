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
from pathlib import Path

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
# 表示させる。バーの動きと経過秒数は、展開中も回る Tcl のタイマーで描く。
# 閉じるのは pdftool/__main__.py（pyi_splash.close）。ビルドする Python に tkinter が要る。
_SPLASH_ANIMATION = r'''
set _started [clock milliseconds]
set _bar_x 0
.root.canvas create rectangle 60 190 420 196 -fill "#e5e7eb" -outline ""
.root.canvas create rectangle 60 190 60 196 -fill "#2563eb" -outline "" -tag bar
.root.canvas create text 240 215 -fill "#6b7280" -anchor center -tag elapsed
proc _animate {} {
    global _started _bar_x
    set _bar_x [expr {($_bar_x + 5) % 450}]
    set left [expr {max(60, 60 + $_bar_x - 90)}]
    set right [expr {min(420, 60 + $_bar_x)}]
    .root.canvas coords bar $left 190 [expr {max($left, $right)}] 196
    .root.canvas itemconfigure elapsed -text "[expr {([clock milliseconds] - $_started) / 1000}] \u79d2"
    after 30 _animate
}
_animate
'''


class _AnimatedSplash(Splash):
    def generate_script(self):
        return super().generate_script() + "\n" + _SPLASH_ANIMATION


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
