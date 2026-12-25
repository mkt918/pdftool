"""v0.4.5: 墨消しを含まない出力の確認、ツールバーの保存の別スレッド化、バッチの対象と件数の数え方。データはすべて架空。"""

import threading
from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog

import pdftool.core.compress as C
from conftest import make_blank_pdf, make_image_pdf, wait_until
from pdftool.core.batch import BatchCancelled, batch_compress, batch_export, list_pdfs
from pdftool.core.compress import MB
from pdftool.core.export import ExportOptions

FULL = ((0.0, 0.0, 1.0, 1.0),)


def fake_gs(monkeypatch):
    def fake_run(gs, src, dst, params, cancel=None):
        dst.write_bytes(b"x" * MB)
        return MB

    monkeypatch.setattr(C, "run_ghostscript", fake_run)
    monkeypatch.setattr(C, "find_ghostscript", lambda: Path("C:/fake/gs.exe"))


# ---------------------------------------------------------------------------
# バッチ: 前回の圧縮結果は圧縮の対象にしない
# ---------------------------------------------------------------------------
@pytest.fixture
def folder_with_outputs(tmp_path: Path) -> Path:
    d = tmp_path / "対象"
    d.mkdir()
    for name in ("a.pdf", "26-12-01_a_compressed.pdf", "26-12-01_a_compressed_2.pdf", "報告_compressed.pdf"):
        make_image_pdf(d / name, pages=1)
    return d


def test_batch_compress_skips_its_previous_outputs(monkeypatch, folder_with_outputs: Path):
    fake_gs(monkeypatch)
    for _ in range(2):                                               # 何度実行しても対象は増えない
        result = batch_compress(folder_with_outputs, target_mb=5.0)
        assert sorted(i.path.name for i in result.items) == ["a.pdf", "報告_compressed.pdf"]


def test_batch_export_still_includes_compressed_files(folder_with_outputs: Path):
    result = batch_export(folder_with_outputs, options=ExportOptions(dpi=30))
    assert len(result.items) == 4


def test_list_pdfs_can_be_cancelled(folder_with_outputs: Path):
    with pytest.raises(BatchCancelled):
        list_pdfs(folder_with_outputs, True, cancel=lambda: True)


def test_batch_panel_says_how_many_outputs_are_skipped(win, folder_with_outputs: Path):
    win.gs_path = Path("C:/fake/gs.exe")
    panel = win.panels[4]
    panel.folder_edit.setText(str(folder_with_outputs))
    assert wait_until(lambda: "2 件の PDF を圧縮します" in panel.folder_status_label.text())
    assert "前回の圧縮結果 2 件は対象外" in panel.folder_status_label.text()
    panel.radio_export.setChecked(True)
    assert "4 件の PDF を画像書き出しします" in panel.folder_status_label.text()
    assert "対象外" not in panel.folder_status_label.text()


def test_batch_panel_folder_with_only_outputs_cannot_run_compress(win, tmp_path: Path):
    make_image_pdf(tmp_path / "26-12-01_a_compressed.pdf", pages=1)
    win.gs_path = Path("C:/fake/gs.exe")
    panel = win.panels[4]
    panel.folder_edit.setText(str(tmp_path))
    assert wait_until(lambda: "対象外" in panel.folder_status_label.text())
    assert not panel.run_btn.isEnabled()


def test_batch_panel_counts_in_background_and_ignores_old_results(win, tmp_path: Path, monkeypatch):
    import pdftool.ui.panels.batch_panel as bp

    old, new = tmp_path / "古い", tmp_path / "新しい"
    old.mkdir()
    new.mkdir()
    for k in range(3):
        make_blank_pdf(old / f"{k}.pdf", pages=1)
    make_blank_pdf(new / "n.pdf", pages=1)
    release = threading.Event()
    threads = []

    def slow(folder, recursive=False, cancel=None):
        threads.append(threading.current_thread())
        release.wait(5)
        return list_pdfs(folder, recursive)                           # 中断を見ない遅い数え方でも、古い結果は捨てる

    monkeypatch.setattr(bp, "list_pdfs", slow)
    win.gs_path = Path("C:/fake/gs.exe")
    panel = win.panels[4]
    panel.folder_edit.setText(str(old))                               # ここで画面は待たされない
    assert "数えています" in panel.folder_status_label.text() and not panel.run_btn.isEnabled()
    panel.folder_edit.setText(str(new))
    release.set()
    assert wait_until(lambda: "1 件の PDF" in panel.folder_status_label.text())
    assert wait_until(lambda: not win._bg_workers)
    assert "1 件の PDF" in panel.folder_status_label.text() and panel.run_btn.isEnabled()
    assert threading.main_thread() not in threads


# ---------------------------------------------------------------------------
# ツールバーの保存は別スレッド
# ---------------------------------------------------------------------------
def _slow_save(monkeypatch, win, dest: Path):
    import pdftool.ui.main_window as mw

    real = mw.write_pages
    release = threading.Event()
    threads = []

    def slow(*a, **k):
        threads.append(threading.current_thread())
        release.wait(5)
        return real(*a, **k)

    monkeypatch.setattr(mw, "write_pages", slow)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(dest), "PDF"))
    return release, threads


def test_toolbar_save_runs_off_the_ui_thread(win, tmp_path: Path, monkeypatch):
    win.open_pdf(make_blank_pdf(tmp_path / "a.pdf", pages=3))
    win.model.rotate_pages([0], 90)
    release, threads = _slow_save(monkeypatch, win, tmp_path / "out.pdf")
    win.save_dialog()                                                 # 書き終わりを待たずに戻る
    assert not win.act_save.isEnabled() and win.has_unsaved()
    win.model.rotate_pages([1], 90)                                   # 保存中の編集
    assert not win.act_save.isEnabled()
    win.model.undo()
    release.set()
    assert wait_until(lambda: win.act_save.isEnabled())
    assert (tmp_path / "out.pdf").is_file() and not win.has_unsaved()
    assert "保存しました" in win.statusBar().currentMessage()
    assert threads and threading.main_thread() not in threads


def test_edits_made_while_saving_stay_unsaved(win, tmp_path: Path, monkeypatch):
    win.open_pdf(make_blank_pdf(tmp_path / "a.pdf", pages=3))
    win.model.rotate_pages([0], 90)
    release, _ = _slow_save(monkeypatch, win, tmp_path / "out.pdf")
    win.save_dialog()
    win.model.rotate_pages([1], 90)
    release.set()
    assert wait_until(lambda: win.act_save.isEnabled())
    assert win.has_unsaved() and "変更あり" in win.lbl_doc.text()


# ---------------------------------------------------------------------------
# 墨消しを含まない出力は、実行前に確かめる
# ---------------------------------------------------------------------------
@pytest.fixture
def marked(win, tmp_path: Path, monkeypatch):
    """4 ページの文書の 2 ページ目に墨消しを指定し、確認ダイアログは記録して答える。"""
    win.open_pdf(make_image_pdf(tmp_path / "資料.pdf", pages=4))
    finish = win.panels[3]
    finish._marks = {win.page_list[1]: FULL}
    finish._update_state()

    class Ask:
        answer = False
        calls: list = []

        def __call__(self, title, text, ok_label):
            self.calls.append((title, text, ok_label))
            return self.answer

    ask = Ask()
    ask.calls = []
    monkeypatch.setattr(win, "_confirm", ask)
    return ask


def _outputs(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in tmp_path.iterdir() if p.name != "資料.pdf" and p.suffix != ".ini" and p.name != "pdftool")


def test_toolbar_save_warns_that_redactions_are_not_included(win, marked, monkeypatch):
    dialogs = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: dialogs.append(1) or ("", ""))
    win.save_dialog()
    title, text, ok = marked.calls[-1]
    assert "墨消し" in title and "1 ページ" in text and ok == "含めずに保存"
    assert not dialogs                                                # 「戻る」なら保存先も聞かない
    marked.answer = True
    win.save_dialog()
    assert dialogs == [1]


def test_rotated_marked_page_still_warns(win, marked, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    win.model.rotate_pages([1], 90)                                   # 指定は外れるが、隠すつもりのページは残る
    win.save_dialog()
    assert marked.calls and marked.calls[-1][2] == "含めずに保存"


def test_deleted_marked_page_does_not_warn(win, marked, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    win.model.remove_pages([1])
    win.save_dialog()
    assert not marked.calls


def test_split_warns_only_when_a_marked_page_is_included(win, marked, tmp_path: Path):
    panel = win.panels[2]
    win.view.select_rows([1, 2])
    before = _outputs(tmp_path)
    panel._split_selected()
    panel._split_all()
    assert [c[2] for c in marked.calls] == ["含めずに分割", "含めずに分割"]
    assert _outputs(tmp_path) == before
    win.view.select_rows([0, 2])
    panel._split_selected()
    assert len(marked.calls) == 2
    assert wait_until(lambda: "書き出しました" in panel.status_label.text())


def test_image_export_warns(win, marked, tmp_path: Path):
    panel = win.panels[0]
    panel.edits_check.setChecked(False)          # 修正を反映しないときだけ確かめる
    win.view.select_rows([1])
    before = _outputs(tmp_path)
    panel._run()
    assert marked.calls[-1][2] == "含めずに書き出す" and panel._worker is None
    assert _outputs(tmp_path) == before
    marked.answer = True
    panel.dpi_spin.setValue(30)
    panel._run()
    assert wait_until(lambda: "完了" in panel.status_label.text())


def test_image_export_with_edits_does_not_warn(win, marked, tmp_path: Path):
    panel = win.panels[0]
    win.view.select_rows([1])
    panel.dpi_spin.setValue(30)
    panel._run()
    assert not marked.calls
    assert wait_until(lambda: "完了" in panel.status_label.text())


def test_compress_warns_even_if_the_marked_page_was_deleted(win, marked, monkeypatch):
    win.gs_path = Path("C:/fake/gs.exe")
    win.model.remove_pages([1])                                       # 圧縮は元のファイル全体が出力される
    panel = win.panels[1]
    panel._run()
    assert marked.calls[-1][2] == "含めずに圧縮" and panel._worker is None


def test_finish_save_without_the_redaction_box_warns(win, marked, tmp_path: Path):
    panel = win.panels[3]
    panel.num_box.setChecked(True)
    panel.rd_box.setChecked(False)
    before = _outputs(tmp_path)
    panel._run()
    assert marked.calls[-1][2] == "含めずに保存" and panel._worker is None
    assert _outputs(tmp_path) == before


def test_finish_save_with_all_redactions_does_not_warn_and_marks_them_saved(win, marked):
    panel = win.panels[3]
    panel.rd_box.setChecked(True)
    assert win.has_unsaved()                                          # 指定しただけの墨消しは未保存
    panel._run()
    assert wait_until(lambda: "保存しました" in panel.status_label.text())
    assert not marked.calls and not win.has_unsaved()
    panel._marks = {win.page_list[2]: FULL}                           # 指定を変えると、また未保存
    assert win.has_unsaved()


def test_redaction_on_one_half_of_a_split_page_does_not_warn(win, marked):
    win.model.split_pages([0], "lr")                                  # 1 ページ目を左右に分け、左だけ墨消し
    panel = win.panels[3]
    panel._marks = {win.page_list[0]: FULL}
    panel.rd_box.setChecked(True)
    panel._run()
    assert wait_until(lambda: "保存しました" in panel.status_label.text())
    assert not marked.calls


def test_opening_another_document_forgets_redactions(win, marked, tmp_path: Path):
    path = win.current_source()
    assert win.open_pdf(path)                                         # conftest は破棄の確認に「はい」と答える
    assert not win.panels[3]._marks and not win.has_unsaved()
    assert "まだ指定していません" in win.panels[3].rd_label.text()
