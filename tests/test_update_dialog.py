from pdftool.ui import update_dialog as ud


def test_stage_lines_marks():
    s = ud.stage_lines(1).splitlines()
    assert s[0].startswith("✓") and s[1].startswith("●") and s[2].startswith("○")


def test_dialog_progress_and_stages(app):
    d = ud.UpdateDialog("9.0.0")
    d.on_progress((50, 100))
    assert d.bar.value() == 50 and "MB" in d.lbl_detail.text()
    d.on_progress("extract")
    assert d.bar.maximum() == 0 and not d.btn_cancel.isEnabled()
    d.show_restarting()
    assert d.lbl_stage.text().splitlines()[2].startswith("●")
