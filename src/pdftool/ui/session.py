"""文書タブ 1 枚ぶんの状態（編集セッション）。

画面のサムネイル一覧・ビューア・仕上げパネルは全タブで 1 組を共有し、タブを切り替えるときに
ここへ退避／ここから復元する。パネルは今まで通り `window.page_list` などを読めばよい。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pdftool.core.pageops import PageList


@dataclass(eq=False)
class DocumentSession:
    page_list: PageList
    selection: list[int] = field(default_factory=list)   # 退避中のサムネイル選択（行番号）
    ink: tuple | None = None                              # 退避中の書き込み（ViewerWidget.export_ink_state）
    marks: tuple | None = None                            # 退避中の墨消し指定（FinishPanel.export_marks_state）
    undo_kinds: list[str] = field(default_factory=list)   # 元に戻す履歴: 何を直したか（"pages" / "ink" / "marks"）の古い順
    redo_kinds: list[str] = field(default_factory=list)   # 戻した分（やり直し用）
    saved_path: Path | None = None                        # 最後に「保存」したファイル（次の起動で開き直す先）

    def display_name(self) -> str:
        """タブの見出し: 先頭のファイル名（結合していれば「ほか N 件」）。"""
        srcs = self.page_list.sources
        if not srcs:
            return "（空）"
        return srcs[0].name + (f" ほか {len(srcs) - 1} 件" if len(srcs) > 1 else "")
