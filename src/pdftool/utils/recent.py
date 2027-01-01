"""開いたファイルの履歴。新しい順の (パス, 開いた日時) を JSON 文字列にして持つ（保存先は呼ぶ側が決める）。"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

KEY = "recent_files"       # QSettings のキー
LIMIT = 50                 # 覚えておく件数


def loads(text: object) -> list[tuple[Path, str]]:
    """保存した文字列を読む。壊れていたら、読める分だけ返す。"""
    try:
        data = json.loads(str(text or "[]"))
        return [(Path(p), str(at)) for p, at in data if p]
    except (ValueError, TypeError):
        return []


def dumps(entries: list[tuple[Path, str]]) -> str:
    return json.dumps([[str(p), at] for p, at in entries], ensure_ascii=False)


def add(entries: list[tuple[Path, str]], path: Path | str, when: datetime | None = None) -> list[tuple[Path, str]]:
    """path を先頭に足した新しい一覧。同じファイルは 1 件にまとめ、LIMIT 件を超えた古い分は捨てる。"""
    path = Path(os.path.abspath(path))
    key = os.path.normcase(str(path))
    at = (when or datetime.now()).strftime("%Y-%m-%d %H:%M")
    rest = [e for e in entries if os.path.normcase(str(e[0])) != key]
    return [(path, at), *rest][:LIMIT]
