"""総点検（2026-12-01）で見つけた不具合の再発防止。データはすべて架空。"""

from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String
from PIL import Image, ImageChops
from pypdf import PdfReader

from conftest import make_blank_pdf, make_image_pdf, wait_until
from pdftool.core.document import PdfDocument, PdfError
from pdftool.core.images import image_to_pdf
from pdftool.core.impose import PRESETS, impose_pages
from pdftool.core.ink import Stroke
from pdftool.core.pageops import PageList, PageRef, parse_page_spec, write_pages
from pdftool.core.stamp import page_number_stamp, watermark_stamp

FULL = ((0.0, 0.0, 1.0, 1.0),)
STROKE = Stroke("pen", (200, 0, 0), 0.004, ((0.1, 0.1), (0.5, 0.5)))


# ---------------------------------------------------------------------------
# 墨消し: 消したページの中身が、ファイルのどこにも残らない
# ---------------------------------------------------------------------------
def _contains(path: Path, word: str) -> bool:
    if word.encode() in path.read_bytes():
        return True
    with pikepdf.open(path) as pdf:
        for obj in pdf.objects:
            if isinstance(obj, pikepdf.Stream):
                if word.encode() in obj.read_bytes():
                    return True
            elif word in repr(obj):
                return True
    return False


def _two_pages():
    """1 ページ目が墨消しする秘密のページ、2 ページ目が残すページ。"""
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for text in ("TOPSECRET", "PUBLIC"):
        pdf.add_blank_page(page_size=(300, 300))
        page = pdf.pages[-1].obj
        page.Resources = Dictionary(Font=Dictionary(F1=font))
        page.Contents = pdf.make_stream(f"BT /F1 24 Tf 20 150 Td ({text}) Tj ET".encode())
    return pdf, pdf.pages[0].obj, pdf.pages[1].obj


def _form(pdf, body: bytes, **extra):
    return pdf.make_stream(body, Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 300, 300], **extra)


def _link(pdf, p1, p2):
    p2.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[0, 0, 50, 50],
                                                    A=Dictionary(S=Name.GoTo, D=Array([p1, Name.Fit]))))])


def _reply(pdf, p1, p2):
    first = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[0, 0, 20, 20],
                                         Contents=String("note"), P=p1))
    p1.Annots = Array([first])
    p2.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[0, 0, 20, 20],
                                                    Contents=String("reply"), IRT=first, P=p2))])


def _share(pdf, p1, p2, kind: str, name: str, value, draw: bytes):
    """1 ページ目だけが使う素材を、2 ページ共通の素材一覧に入れる。"""
    res = pdf.make_indirect(Dictionary({"/Font": p2.Resources.Font, kind: Dictionary({name: value})}))
    p1.Resources = res
    p2.Resources = res
    p1.Contents = pdf.make_stream(draw)


def _shared_form(pdf, p1, p2):
    _share(pdf, p1, p2, "/XObject", "/Sec", _form(pdf, b"BT (TOPSECRET) Tj ET"), b"/Sec Do")


def _inherited(pdf, p1, p2):
    res = pdf.make_indirect(Dictionary(Font=p2.Resources.Font,
                                       XObject=Dictionary(Sec=_form(pdf, b"BT (TOPSECRET) Tj ET"))))
    del p1.Resources
    del p2.Resources
    pdf.Root.Pages.Resources = res
    p1.Contents = pdf.make_stream(b"/Sec Do")


def _pattern(pdf, p1, p2):
    pat = pdf.make_stream(b"BT /F1 4 Tf (TOPSECRET) Tj ET", Type=Name.Pattern, PatternType=1, PaintType=1,
                          TilingType=1, BBox=[0, 0, 10, 10], XStep=10, YStep=10,
                          Resources=Dictionary(Font=p2.Resources.Font))
    _share(pdf, p1, p2, "/Pattern", "/Pt", pat, b"/Pattern cs /Pt scn 0 0 300 300 re f")


def _softmask(pdf, p1, p2):
    gs = Dictionary(Type=Name.ExtGState, SMask=Dictionary(S=Name.Alpha, G=_form(pdf, b"BT (TOPSECRET) Tj ET")))
    _share(pdf, p1, p2, "/ExtGState", "/G1", gs, b"/G1 gs 0 0 10 10 re f")


def _property(pdf, p1, p2):
    prop = pdf.make_indirect(Dictionary(ActualText=String("TOPSECRET")))
    _share(pdf, p1, p2, "/Properties", "/P1", prop, b"/Span /P1 BDC EMC")


def _nested(pdf, p1, p2):
    secret = _form(pdf, b"BT (TOPSECRET) Tj ET")
    common = _form(pdf, b"BT /F1 8 Tf (header) Tj ET",
                   Resources=Dictionary(Font=p2.Resources.Font, XObject=Dictionary(Sec=secret)))
    p1.Resources.XObject = Dictionary(Hdr=common, Sec=secret)
    p2.Resources = Dictionary(Font=p2.Resources.Font, XObject=Dictionary(Hdr=common))
    p1.Contents = pdf.make_stream(b"/Hdr Do /Sec Do")
    p2.Contents = pdf.make_stream(b"BT /F1 24 Tf 20 150 Td (PUBLIC) Tj ET /Hdr Do")


LEAKS = [_link, _reply, _shared_form, _inherited, _pattern, _softmask, _property, _nested]


@pytest.mark.parametrize("setup", LEAKS, ids=[f.__name__.strip("_") for f in LEAKS])
@pytest.mark.parametrize("impose", [False, True], ids=["save", "2in1"])
def test_redacted_content_is_nowhere_in_the_output(tmp_path: Path, setup, impose: bool):
    pdf, p1, p2 = _two_pages()
    setup(pdf, p1, p2)
    src = tmp_path / "秘密.pdf"
    pdf.save(src)
    refs = [PageRef(src, 0), PageRef(src, 1)]
    if impose:
        out = impose_pages(refs, tmp_path / "out.pdf", PRESETS["2in1"], redactions={0: FULL})
    else:
        out = write_pages(refs, tmp_path / "out.pdf", redactions={0: FULL})
    assert not _contains(out, "TOPSECRET")
    assert _contains(out, "PUBLIC")


def test_scrub_keeps_what_the_remaining_pages_draw(tmp_path: Path):
    """残すページは、画像・模様・ソフトマスク・スタンプ・書き込みを含めて見た目が変わらない。"""
    pdf, p1, p2 = _two_pages()
    font = p2.Resources.Font
    square = _form(pdf, b"0 0 1 rg 20 20 60 60 re f")                       # 自分の素材一覧を持たないフォーム
    uses_parent = _form(pdf, b"BT /F1 12 Tf 20 100 Td (FROM-PARENT) Tj ET")
    pat = pdf.make_stream(b"1 0 0 rg 0 0 5 5 re f", Type=Name.Pattern, PatternType=1, PaintType=1, TilingType=1,
                          BBox=[0, 0, 10, 10], XStep=10, YStep=10, Resources=Dictionary())
    mask = _form(pdf, b"0.5 g 0 0 300 300 re f", Group=Dictionary(S=Name.Transparency, CS=Name.DeviceGray))
    gs = Dictionary(Type=Name.ExtGState, SMask=Dictionary(S=Name.Luminosity, G=mask))
    p2.Resources = Dictionary(Font=font, XObject=Dictionary(Sq=square, Up=uses_parent),
                              Pattern=Dictionary(Pt=pat), ExtGState=Dictionary(G1=gs))
    p2.Contents = pdf.make_stream(
        b"BT /F1 24 Tf 20 150 Td (PUBLIC) Tj ET /Sq Do /Up Do "
        b"q /Pattern cs /Pt scn 150 20 100 100 re f Q q /G1 gs 0 1 0 rg 150 180 100 100 re f Q")
    src = tmp_path / "混在.pdf"
    pdf.save(src)
    refs = [PageRef(src, 0), PageRef(src, 1)]
    extra = dict(stamps=[page_number_stamp("{n}"), watermark_stamp("見本")], inks={1: (STROKE,)})
    plain = write_pages(refs, tmp_path / "plain.pdf", **extra)
    redacted = write_pages(refs, tmp_path / "redacted.pdf", redactions={0: FULL}, **extra)
    with PdfDocument(plain) as a, PdfDocument(redacted) as b:
        diff = ImageChops.difference(a.render_page(1, dpi=72), b.render_page(1, dpi=72))
    assert diff.getbbox() is None


def test_scrub_keeps_resources_used_by_type3_glyphs_and_handles_blank_pages(tmp_path: Path):
    pdf, p1, p2 = _two_pages()
    square = _form(pdf, b"0 0 1 rg 0 0 1000 1000 re f")
    glyph = pdf.make_stream(b"1000 0 d0 /Sq Do")
    type3 = pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type3, FontBBox=[0, 0, 1000, 1000], FontMatrix=[0.001, 0, 0, 0.001, 0, 0],
        CharProcs=Dictionary(a=glyph), Encoding=Dictionary(Type=Name.Encoding, Differences=Array([97, Name.a])),
        FirstChar=97, LastChar=97, Widths=[1000]))
    p2.Resources = Dictionary(Font=Dictionary(T3=type3), XObject=Dictionary(Sq=square))
    p2.Contents = pdf.make_stream(b"BT /T3 80 Tf 50 50 Td (a) Tj ET")
    pdf.add_blank_page(page_size=(300, 300))                        # 描画命令の無いページ
    src = tmp_path / "type3.pdf"
    pdf.save(src)
    refs = [PageRef(src, i) for i in range(3)]
    plain = write_pages(refs, tmp_path / "plain.pdf")
    redacted = write_pages(refs, tmp_path / "redacted.pdf", redactions={0: FULL})
    with PdfDocument(plain) as a, PdfDocument(redacted) as b:
        before = a.render_page(1, dpi=72)
        assert before.convert("L").getextrema()[0] < 200             # 字形が描けている
        assert ImageChops.difference(before, b.render_page(1, dpi=72)).getbbox() is None
        assert b.page_count == 3
    assert not _contains(redacted, "TOPSECRET")


# ---------------------------------------------------------------------------
# 暗号化 PDF
# ---------------------------------------------------------------------------
def _encrypted(tmp_path: Path, user: str, R: int) -> Path:
    plain = make_image_pdf(tmp_path / "元.pdf", pages=2)
    out = tmp_path / f"enc{R}{user}.pdf"
    with pikepdf.open(plain) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=user, owner="owner", R=R, aes=R >= 4, metadata=R >= 4))
    return out


@pytest.mark.parametrize("R", [3, 4, 6], ids=["RC4", "AES128", "AES256"])
def test_password_protected_pdf_can_be_saved(tmp_path: Path, R: int):
    src = _encrypted(tmp_path, "pw", R)
    out = PageList.from_pdf(src, "pw").save(tmp_path / "saved.pdf")
    reader = PdfReader(str(out))
    assert not reader.is_encrypted and len(reader.pages) == 2
    with PdfDocument(out) as saved, PdfDocument(tmp_path / "元.pdf") as original:
        assert ImageChops.difference(saved.render_page(1, dpi=40), original.render_page(1, dpi=40)).getbbox() is None


@pytest.mark.parametrize("R", [3, 6], ids=["RC4", "AES256"])
def test_permission_restricted_pdf_explains_why_it_cannot_be_saved(tmp_path: Path, R: int):
    src = _encrypted(tmp_path, "", R)
    pl = PageList.from_pdf(src)                                   # 開くのはパスワード無しでできる
    with pytest.raises(PdfError) as e:
        pl.save(tmp_path / "saved.pdf")
    assert "編集が制限されている" in e.value.message
    assert not list(tmp_path.glob("saved*"))


# ---------------------------------------------------------------------------
# 入力・画像・大きなページ
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("spec", ["１－３", "1～3", "1〜3", "1ー3", "1−3"])
def test_page_spec_accepts_japanese_input(spec: str):
    assert parse_page_spec(spec, 5) == [0, 1, 2]


@pytest.mark.parametrize("ext", ["png", "tif"])
def test_16bit_gray_image_does_not_turn_white(tmp_path: Path, ext: str):
    src = tmp_path / f"scan.{ext}"
    Image.new("I;16", (200, 100), 30000).save(src)
    with PdfDocument(image_to_pdf(src)) as doc:
        px = doc.render_page(0, dpi=20).convert("L")
    assert 100 < px.getpixel((px.width // 2, px.height // 2)) < 135


def test_long_large_watermark_is_drawn(tmp_path: Path):
    src = make_blank_pdf(tmp_path / "a.pdf", pages=1)
    out = write_pages([PageRef(src, 0)], tmp_path / "wm.pdf", stamps=[watermark_stamp("長い透かし" * 40, 300)])
    with PdfDocument(out) as doc:
        assert doc.render_page(0, dpi=30).convert("L").getextrema()[0] < 250


def test_huge_page_gives_a_japanese_message(tmp_path: Path):
    src = make_blank_pdf(tmp_path / "巨大.pdf", pages=1, width=14400, height=14400)
    with PdfDocument(src) as doc, pytest.raises(PdfError) as e:
        doc.render_page(0, dpi=200)
    assert "大きすぎて" in e.value.message


# ---------------------------------------------------------------------------
# 画面
# ---------------------------------------------------------------------------
def _viewer(win, tmp_path: Path, pages: int = 4):
    win.open_pdf(make_blank_pdf(tmp_path / "資料.pdf", pages=pages))
    win.act_viewer.setChecked(True)
    vw = win.viewer
    vw.set_spread(False)
    assert wait_until(lambda: vw.right.image_rect() is not None)
    return vw


def _finish_ink(win):
    panel = win.panels[3]
    panel.ink_box.setChecked(True)
    panel._notify_ink_saved = lambda *a: None
    panel._run()
    return panel


def test_lines_drawn_while_saving_stay_unsaved(win, tmp_path: Path):
    vw = _viewer(win, tmp_path)
    vw._on_stroke_done(vw.right, STROKE)
    panel = _finish_ink(win)
    vw._on_stroke_done(vw.right, Stroke("pen", (0, 0, 200), 0.004, ((0.2, 0.8), (0.6, 0.9))))
    assert wait_until(lambda: panel._worker is None)
    assert vw.ink_dirty and win.has_unsaved()
    assert "入っていない書き込み" in panel.status_label.text()


def test_lines_lost_by_rotation_stay_unsaved(win, tmp_path: Path):
    vw = _viewer(win, tmp_path)
    vw._on_stroke_done(vw.right, STROKE)
    win.model.rotate_pages([0], 90)                                 # この線は保存の対象から外れる
    vw.go(1)
    assert wait_until(lambda: vw.right.ref == win.page_list[1])
    vw._on_stroke_done(vw.right, STROKE)
    panel = _finish_ink(win)
    assert wait_until(lambda: panel._worker is None)
    assert vw.ink_dirty and "入っていない書き込み" in panel.status_label.text()


def test_saving_all_lines_marks_them_saved(win, tmp_path: Path):
    vw = _viewer(win, tmp_path)
    vw._on_stroke_done(vw.right, STROKE)
    panel = _finish_ink(win)
    assert wait_until(lambda: panel._worker is None)
    assert not vw.ink_dirty and "入っていない" not in panel.status_label.text()


def test_drawing_then_undoing_is_not_unsaved(win, tmp_path: Path):
    vw = _viewer(win, tmp_path)
    vw._on_stroke_done(vw.right, STROKE)
    vw.undo_ink()
    assert not win.has_unsaved()


def test_export_checks_survive_viewing_other_pages(win, tmp_path: Path):
    win.open_pdf(make_blank_pdf(tmp_path / "a.pdf", pages=10))
    win.tabs.setCurrentIndex(0)
    win.view.select_rows([1, 3, 8])
    win.act_viewer.setChecked(True)
    win.viewer.step(1)
    win.viewer.step(1)
    win.act_viewer.setChecked(False)
    assert win.view.selected_rows() == [1, 3, 8]


def test_double_click_on_an_unchecked_page_does_not_check_it(win, tmp_path: Path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    win.open_pdf(make_blank_pdf(tmp_path / "a.pdf", pages=6))
    win.tabs.setCurrentIndex(0)
    win.view.select_rows([1])
    vp = win.view.viewport()
    pos = win.view.visualRect(win.model.index(2)).center()
    mods = Qt.KeyboardModifier.NoModifier
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, mods, pos)      # 実際のダブルクリックは、まず 1 回目が届く
    QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, mods, pos)
    assert win.act_viewer.isChecked() and 2 in win.viewer.visible_rows()
    win.act_viewer.setChecked(False)
    assert win.view.selected_rows() == [1]


def test_save_failure_is_explained(win, tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    win.open_pdf(make_blank_pdf(tmp_path / "a.pdf", pages=1))
    block = tmp_path / "ファイル"
    block.write_text("x")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(block / "out.pdf"), "PDF"))
    shown = []
    monkeypatch.setattr(win, "show_error", lambda msg, *a: shown.append(msg))
    win.save_dialog()
    assert wait_until(lambda: shown)
    assert "保存できませんでした" in shown[0] and win.act_save.isEnabled()


def test_compress_panel_says_edits_are_not_included(win, tmp_path: Path):
    panel = win.panels[1]
    win.open_pdf(make_blank_pdf(tmp_path / "原本.pdf", pages=3))
    assert panel.note.isHidden()
    win.model.rotate_pages([0], 90)
    assert not panel.note.isHidden() and "原本.pdf" in panel.note.text() and "含まれません" in panel.note.text()
    win.model.undo()
    assert panel.note.isHidden()
    win.append_pdf(make_blank_pdf(tmp_path / "追加.pdf", pages=1))
    assert not panel.note.isHidden()


def test_compress_that_grows_the_file_is_reported(win, tmp_path: Path):
    from pdftool.core.compress import PRESETS as GS_PRESETS
    from pdftool.core.compress import CompressResult

    panel = win.panels[1]
    panel._on_finished(CompressResult(tmp_path / "x.pdf", 100, 500, None, True, 1, GS_PRESETS["high"]))
    assert "小さくなりませんでした" in panel.status_label.text()


def test_closing_while_busy_uses_clear_buttons(win, monkeypatch):
    from PySide6.QtGui import QCloseEvent

    asked = []
    monkeypatch.setattr(win, "_confirm", lambda title, text, ok: asked.append(ok) or False)
    win._workers.append(object())
    try:
        event = QCloseEvent()
        win.closeEvent(event)
    finally:
        win._workers.clear()
    assert asked == ["中断して終了"] and not event.isAccepted()


def test_window_can_shrink_and_side_panel_stays_readable(win):
    assert win.minimumSizeHint().height() <= 640                  # 拡大表示の小さい画面でも下が切れない
    assert win.tabs.minimumWidth() >= 400
