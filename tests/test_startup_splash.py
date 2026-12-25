"""起動中画面の×（取りやめ）の目印。"""

import os
import tempfile

from pdftool import __main__ as entry


def test_cancel_flag_is_consumed_once(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert not entry._cancel_requested()
    (tmp_path / f"relier_cancel_{os.getppid()}").write_text("")
    assert entry._cancel_requested()
    assert not entry._cancel_requested()


def test_cancel_stops_before_the_window(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    (tmp_path / f"relier_cancel_{os.getppid()}").write_text("")
    assert entry.main([]) == 0
