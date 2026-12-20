"""GitHub Actions（.github/workflows/release.yml）から使うリリース用の小道具。

PC の release.py と同じ成果物を作る（自動更新が見る資産名 PDFUtility.zip とその中身の形は変えない）。
  bump VER        : 版番号の形と、今の版より新しいことを確かめて __init__.py を書き換える
  package         : dist のアプリのフォルダを PDFUtility.zip にまとめ、1 ファイル版の exe があるか確かめる
  notes VER IN OUT: 更新内容（IN）に「ダウンロード」の案内を足して Release の本文（OUT）を作る
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from release import APP_DIR, ASSET, INIT, ROOT, make_zip  # noqa: E402
from pdftool.utils.updater import ASSET_NAME, parse_version  # noqa: E402

ONEFILE = "PDFUtility-onefile.exe"     # pdftool_onefile.spec の出力名


def current_version() -> str:
    m = re.search(r'__version__ = "([^"]*)"', INIT.read_text(encoding="utf-8"))
    if not m:
        raise SystemExit("__init__.py に __version__ が見つかりません")
    return m.group(1)


def bump(ver: str) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        raise SystemExit(f"版番号は 0.5.1 の形で指定してください: {ver!r}")
    cur = current_version()
    if parse_version(ver) <= parse_version(cur):
        raise SystemExit(f"版番号 {ver} は今の版 {cur} より新しくありません")
    INIT.write_text(re.sub(r'__version__ = "[^"]*"', f'__version__ = "{ver}"', INIT.read_text(encoding="utf-8")),
                    encoding="utf-8")
    print(f"版番号を {cur} → {ver} にしました")


def package() -> None:
    if ASSET != ASSET_NAME:          # 自動更新が探す名前とずれたら公開しない
        raise SystemExit(f"添付名 {ASSET} が updater の {ASSET_NAME} と一致しません")
    if not (APP_DIR / "_internal" / "gs" / "bin").is_dir():
        raise SystemExit("ビルド結果に Ghostscript が同梱されていません（_internal/gs/bin が無い）")
    asset = ROOT / "dist" / ASSET
    make_zip(APP_DIR, asset)
    onefile = ROOT / "dist" / ONEFILE
    if not onefile.is_file():
        raise SystemExit(f"1 ファイル版が見つかりません: {onefile}")
    for f in (asset, onefile):
        print(f"{f.name}: {f.stat().st_size:,} バイト")


def _mb(path: Path) -> int:
    return round(path.stat().st_size / (1024 * 1024))


def notes(ver: str, src: Path, out: Path) -> None:
    body = src.read_text(encoding="utf-8").strip() if src.is_file() else ""
    body = body or f"v{ver}"
    dist = ROOT / "dist"
    body += (
        "\n\n**ダウンロード**\n"
        f"- {ASSET}（約{_mb(dist / ASSET)}MB・推奨）: 展開してフォルダ内の PDFユーティリティ.exe を起動。自動更新できます。\n"
        f"- {ONEFILE}（約{_mb(dist / ONEFILE)}MB）: 1ファイル版。そのまま起動できますが起動が遅め（数秒）で、自動更新はできません。\n"
        "- 「Source code」はソースのみでアプリは入っていません。\n"
    )
    out.write_text(body, encoding="utf-8")
    print(body)


def main(argv: list[str]) -> int:
    if argv[:1] == ["bump"] and len(argv) == 2:
        bump(argv[1])
    elif argv == ["package"]:
        package()
    elif argv[:1] == ["notes"] and len(argv) == 4:
        notes(argv[1], Path(argv[2]), Path(argv[3]))
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
