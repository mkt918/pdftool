"""GitHub Actions（.github/workflows/release.yml）から使うリリース用の小道具。

PC の release.py と同じ成果物を作る（自動更新が見る資産名 Relier.zip と、v0.6.1 以前向けの旧名 PDFUtility.zip を同じ中身で作る）。
  bump VER        : 版番号の形（公開日の YY.MM.DD。同じ日の2回目からは -2 を足す）と、今の版より新しいことを確かめて __init__.py を書き換える
  package         : dist のアプリのフォルダを Relier.zip にまとめ（旧名の同一コピーも作る）、1 ファイル版の exe があるか確かめる
  notes VER IN OUT: 更新内容（IN）に、前の版からの変更の一覧（マージした PR とコミット）と
                    「ダウンロード」の案内を足して Release の本文（OUT）を作る
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from release import APP_DIR, ASSET, INIT, LEGACY_ASSET, ROOT, make_zip  # noqa: E402
from pdftool.utils.updater import ASSET_NAME, LEGACY_ASSET_NAME, ONEFILE_ASSET_NAME, parse_version  # noqa: E402

ONEFILE = "Relier-onefile.exe"     # pdftool_onefile.spec の出力名
REPO_URL = "https://github.com/mkt918/pdftool"
VERSION_FORM = re.compile(r"\d{2}\.(0[1-9]|1[0-2])\.(0[1-9]|[12]\d|3[01])(-([2-9]|[1-9]\d+))?")    # 例 26.12.25、同じ日の2回目は 26.12.25-2
_VERSION_COMMIT = re.compile(r"v\d+\.\d+\.\d+(-\d+)?")      # 以前の 0.x.y の版コミットも含む
_PR_SUFFIX = re.compile(r"\s*\(#(\d+)\)$")
_PR_MERGE = re.compile(r"Merge pull request #(\d+)")


def current_version() -> str:
    m = re.search(r'__version__ = "([^"]*)"', INIT.read_text(encoding="utf-8"))
    if not m:
        raise SystemExit("__init__.py に __version__ が見つかりません")
    return m.group(1)


def bump(ver: str) -> None:
    if not VERSION_FORM.fullmatch(ver):
        raise SystemExit(f"版番号は公開日の 26.12.25 の形（同じ日の2回目からは 26.12.25-2）で指定してください: {ver!r}")
    cur = current_version()
    if parse_version(ver) <= parse_version(cur):
        raise SystemExit(f"版番号 {ver} は今の版 {cur} より新しくありません")
    INIT.write_text(re.sub(r'__version__ = "[^"]*"', f'__version__ = "{ver}"', INIT.read_text(encoding="utf-8")),
                    encoding="utf-8")
    print(f"版番号を {cur} → {ver} にしました")


def package() -> None:
    if (ASSET, LEGACY_ASSET) != (ASSET_NAME, LEGACY_ASSET_NAME):     # 自動更新が探す名前とずれたら公開しない
        raise SystemExit(f"添付名 {ASSET}/{LEGACY_ASSET} が updater の {ASSET_NAME}/{LEGACY_ASSET_NAME} と一致しません")
    if not (APP_DIR / "_internal" / "gs" / "bin").is_dir():
        raise SystemExit("ビルド結果に Ghostscript が同梱されていません（_internal/gs/bin が無い）")
    if ONEFILE != ONEFILE_ASSET_NAME:
        raise SystemExit(f"1 ファイル版の名前 {ONEFILE} が updater の {ONEFILE_ASSET_NAME} と一致しません")
    asset = ROOT / "dist" / ASSET
    make_zip(APP_DIR, asset)
    legacy = ROOT / "dist" / LEGACY_ASSET
    shutil.copyfile(asset, legacy)
    onefile = ROOT / "dist" / ONEFILE
    if not onefile.is_file():
        raise SystemExit(f"1 ファイル版が見つかりません: {onefile}")
    for f in (asset, legacy, onefile):
        print(f"{f.name}: {f.stat().st_size:,} バイト")


def _mb(path: Path) -> int:
    return round(path.stat().st_size / (1024 * 1024))


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout


def previous_tag() -> str | None:
    """HEAD から辿れるいちばん新しい版タグ（v0.5.0 など）。無ければ None。"""
    try:
        return _git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", "HEAD").strip() or None
    except subprocess.CalledProcessError:
        return None


def changes_since(tag: str | None) -> tuple[list[tuple[str, int]], list[str]]:
    """前の版から main に入った変更を、(PR の題, 番号) の一覧と、PR を通さないコミットの題の一覧に分ける。

    main の一本道（--first-parent）だけを見る。版番号だけのコミット「vX.Y.Z」と、
    PR 以外のマージ（main の取り込みなど）は載せない。
    """
    rng = f"{tag}..HEAD" if tag else "HEAD"
    log = _git("log", "--first-parent", "--reverse", "--format=%s%x1f%b%x1e", rng)
    prs: list[tuple[str, int]] = []
    commits: list[str] = []
    for entry in log.split("\x1e"):
        if not entry.strip():
            continue
        subject, _, body = entry.strip("\n").partition("\x1f")
        subject = subject.strip()
        if _VERSION_COMMIT.fullmatch(subject):
            continue
        m = _PR_MERGE.match(subject)
        if m:                                           # 通常のマージ（題は本文の 1 行目）
            title = next((ln.strip() for ln in body.splitlines() if ln.strip()), subject)
            prs.append((title, int(m.group(1))))
        elif subject.startswith("Merge "):
            continue
        elif (m := _PR_SUFFIX.search(subject)):         # スカッシュマージ「題 (#12)」
            prs.append((subject[:m.start()].strip(), int(m.group(1))))
        else:
            commits.append(subject)
    return prs, commits


def changes_section(ver: str) -> str:
    tag = previous_tag()
    prs, commits = changes_since(tag)
    lines = [f"## 変更の一覧（{tag} から）" if tag else "## 変更の一覧"]
    if not prs and not commits:
        lines.append("- 記録なし")
    for title, num in prs:
        lines.append(f"- {title}（#{num}）")
    if commits:
        if prs:
            lines += ["", "PR を通さずに入れた変更:"]
        lines += [f"- {c}" for c in commits]
    if tag:
        lines += ["", f"すべての差分: {REPO_URL}/compare/{tag}...v{ver}"]
    return "\n".join(lines)


def notes(ver: str, src: Path, out: Path) -> None:
    body = src.read_text(encoding="utf-8").strip() if src.is_file() else ""
    body = (body or f"v{ver}") + "\n\n" + changes_section(ver)
    dist = ROOT / "dist"
    body += (
        "\n\n## ダウンロード\n"
        f"- {ASSET}（約{_mb(dist / ASSET)}MB・推奨）: 展開してフォルダ内の Relier.exe を起動。自動更新できます。\n"
        f"- {LEGACY_ASSET}: {ASSET} と同じ中身。v0.6.1 以前の自動更新用で、手でダウンロードする必要はありません。\n"
        f"- {ONEFILE}（約{_mb(dist / ONEFILE)}MB）: 1ファイル版。そのまま起動できますが起動が遅め（数秒）です。この名前（Relier-onefile.exe）の版からはこの版も自動更新できます。\n"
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
