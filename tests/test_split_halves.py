"""ページを半分に分ける（A3 見開き → A4 2 ページ）。"""

from pathlib import Path

from PySide6.QtCore import Qt

import pytest
from PIL import Image
from pypdf import PdfReader

from conftest import make_blank_pdf, wait_until
from pdftool.core.document import PdfDocument
from pdftool.core.pageops import PageList, split_crops


def _two_color_pdf(path: Path) -> Path:
    """左半分が赤・右半分が青の横長ページ 1 枚。"""
    img = Image.new("RGB", (400, 200), (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, 200, 200))
    img.save(path, resolution=72)
    return path


def _center_color(path: Path, index: int) -> tuple[int, int, int]:
    with PdfDocument(path) as doc:
        img = doc.render_page(index, dpi=36)
    return img.getpixel((img.width // 2, img.height // 2))


def test_split_crops_halves_visible_area():
    assert split_crops(None, 0, "lr") == [(0.0, 0.0, 0.5, 0.0), (0.5, 0.0, 0.0, 0.0)]
    assert split_crops(None, 0, "rl") == [(0.5, 0.0, 0.0, 0.0), (0.0, 0.0, 0.5, 0.0)]
    assert split_crops(None, 0, "tb") == [(0.0, 0.0, 0.0, 0.5), (0.0, 0.5, 0.0, 0.0)]
    # 既存のトリミング（左右 10%）があれば、残りの 80% を半分にする
    left, right = split_crops((0.1, 0.0, 0.1, 0.0), 0, "lr")
    assert left == pytest.approx((0.1, 0.0, 0.5, 0.0))
    assert right == pytest.approx((0.5, 0.0, 0.1, 0.0))


def test_split_crops_follow_rotation():
    # 90 度回したページの「見た目の左半分」は、回転前の下半分
    left, right = split_crops(None, 90, "lr")
    assert left == (0.0, 0.5, 0.0, 0.0) or left == pytest.approx((0.0, 0.5, 0.0, 0.0))
    assert right == pytest.approx((0.0, 0.0, 0.0, 0.5))


def test_split_pages_outputs_half_size_pages(tmp_path: Path):
    src = make_blank_pdf(tmp_path / "見開き.pdf", pages=2, width=1190.55, height=841.89)  # A3 横
    pl = PageList.from_pdf(src)
    assert pl.split_pages([0], "lr") == 1
    assert len(pl) == 3
    out = pl.save(tmp_path / "out.pdf")
    pages = PdfReader(str(out)).pages
    assert len(pages) == 3
    for p in pages[:2]:          # A4 縦 2 枚
        assert float(p.mediabox.width) == pytest.approx(595.27, abs=0.5)
        assert float(p.mediabox.height) == pytest.approx(841.89, abs=0.5)
    assert float(pages[2].mediabox.width) == pytest.approx(1190.55, abs=0.5)
    assert pl.undo() and len(pl) == 2


@pytest.mark.parametrize("mode, first, second", [("lr", "red", "blue"), ("rl", "blue", "red")])
def test_split_pages_reading_order(tmp_path: Path, mode, first, second):
    src = _two_color_pdf(tmp_path / "色.pdf")
    pl = PageList.from_pdf(src)
    pl.split_pages([0], mode)
    out = pl.save(tmp_path / f"{mode}.pdf")

    def name(rgb):
        return "red" if rgb[0] > 200 and rgb[2] < 60 else "blue" if rgb[2] > 200 and rgb[0] < 60 else str(rgb)

    assert [name(_center_color(out, 0)), name(_center_color(out, 1))] == [first, second]


def test_split_rejects_unknown_mode(tmp_path: Path):
    pl = PageList.from_pdf(make_blank_pdf(tmp_path / "a.pdf", pages=1))
    with pytest.raises(ValueError):
        pl.split_pages([0], "xx")


def test_panel_halve_all(win, tmp_path: Path):
    src = make_blank_pdf(tmp_path / "見開き.pdf", pages=2, width=1190.55, height=841.89)
    win.open_files([src])
    assert wait_until(lambda: win.page_list is not None and len(win.page_list) == 2)
    panel = win.panels[2]
    assert not panel.halve_all_btn.isEnabled()                # 既定は「なし」。方向を選ぶまで分けない
    panel.halve_mode.setCurrentIndex(1)
    panel.halve_all_btn.click()
    assert len(win.page_list) == 4
    assert win.model.rowCount() == 4
    assert "分けました" in panel.status_label.text()


# ---------------------------------------------------------------------------
# 分けた後のトリミング・解除（分けた範囲は base に覚え、その中で動く）
# ---------------------------------------------------------------------------
def test_reset_trim_after_split_keeps_halves(tmp_path: Path):
    from pdftool.core.trim import copy_trim

    src = _two_color_pdf(tmp_path / "色.pdf")
    pl = PageList.from_pdf(src)
    pl.split_pages([0], "lr")
    left, right = pl[0], pl[1]
    assert left.crop != right.crop
    # 余白トリミングを掛けて解除 → 分けた範囲に戻る（見開き全体や、同じページ 2 枚にならない）
    pl.set_crops({0: (0.1, 0.1, 0.6, 0.1), 1: (0.6, 0.1, 0.1, 0.1)})
    assert pl[0].trim is not None
    pl.set_crops({0: None, 1: None})
    assert pl[0].crop == left.crop and pl[1].crop == right.crop
    assert pl[0].crop != pl[1].crop


def test_trim_then_split_then_reset(tmp_path: Path):
    src = _two_color_pdf(tmp_path / "色.pdf")
    pl = PageList.from_pdf(src)
    pl.set_crops({0: (0.1, 0.0, 0.1, 0.0)})
    pl.split_pages([0], "lr")
    assert pl[0].crop == pytest.approx((0.1, 0.0, 0.5, 0.0))
    pl.set_crops({0: None, 1: None})
    assert pl[0].crop == pytest.approx((0.1, 0.0, 0.5, 0.0))     # 分けた範囲に戻る
    assert pl[1].crop == pytest.approx((0.5, 0.0, 0.1, 0.0))


def test_auto_and_manual_crop_after_split_stay_inside_half(tmp_path: Path):
    from pdftool.core.trim import auto_crops, manual_crops

    src = _two_color_pdf(tmp_path / "色.pdf")
    pl = PageList.from_pdf(src)
    pl.split_pages([0], "lr")
    refs = list(pl.pages)
    m = manual_crops(refs, [0, 1], left_mm=10)
    assert m[0][0] > 0 and m[0][2] == pytest.approx(0.5)          # 左半分のまま、左だけ削る
    assert m[1][0] > 0.5 and m[1][2] == 0.0
    a = auto_crops(refs, [0, 1], pad_mm=0)
    assert a[0][2] >= 0.5 - 1e-6 and a[1][0] >= 0.5 - 1e-6        # 半分の外へ広がらない
    pl.set_crops(m)
    assert len(pl) == 2 and pl[0].crop != pl[1].crop


def test_copy_trim_to_all_pages(tmp_path: Path):
    from pdftool.core.trim import copy_trim

    src = make_blank_pdf(tmp_path / "a.pdf", pages=3)
    pl = PageList.from_pdf(src)
    pl.set_crops({0: (0.1, 0.2, 0.3, 0.0)})
    pl.rotate([2], 90)
    out = copy_trim(list(pl.pages), 0, range(3))
    pl.set_crops(out)
    assert pl[1].crop == pytest.approx((0.1, 0.2, 0.3, 0.0))
    # 回転したページでも、見た目の同じ辺が切られる
    assert pl[2].trim is not None and len(pl) == 3
    from pdftool.core.document import rotate_crop
    assert rotate_crop(pl[2].crop, 90) == pytest.approx((0.1, 0.2, 0.3, 0.0))


def test_copy_trim_after_split_uses_each_half(tmp_path: Path):
    from pdftool.core.trim import copy_trim

    src = _two_color_pdf(tmp_path / "色.pdf")
    pl = PageList.from_pdf(src)
    pl.split_pages([0], "lr")
    pl.set_crops({0: (0.05, 0.1, 0.5 + 0.05, 0.1)})                 # 左半分の中で、周囲を少し削る
    pl.set_crops(copy_trim(list(pl.pages), 0, [0, 1]))
    assert pl[0].crop != pl[1].crop
    assert pl[1].crop[0] > 0.5                                       # 右半分の範囲内


def test_panel_copy_trim_to_all_and_mode_picture(win, tmp_path: Path):
    src = make_blank_pdf(tmp_path / "a.pdf", pages=3)
    win.open_files([src])
    assert wait_until(lambda: win.page_list is not None and len(win.page_list) == 3)
    panel = win.panels[2]
    g = panel.trim_group
    assert not g.copy_all_btn.isEnabled()                      # トリミング済みのページを選ぶまでは押せない
    win.model.set_crops({0: (0.1, 0.1, 0.1, 0.1)})
    win.view.select_rows([0])
    assert g.copy_all_btn.isEnabled()
    g.copy_all_btn.click()
    assert all(r.crop == pytest.approx((0.1, 0.1, 0.1, 0.1)) for r in win.page_list.pages)
    win.act_undo.trigger()
    assert [r.crop is None for r in win.page_list.pages] == [False, True, True]
    # 分け方の図: 3 通りとも描け、選択に合わせて切り替わる
    for i in range(panel.halve_mode.count()):
        panel.halve_mode.setCurrentIndex(i)
        assert not panel.halve_picture.pixmap().isNull()
        assert not panel.halve_mode.itemIcon(i).isNull()


# ---------------------------------------------------------------------------
# 統合（ページ編集タブ）とサムネイルへの重ね表示
# ---------------------------------------------------------------------------
def test_pageops_and_finish_are_one_tab(win, tmp_path: Path):
    titles = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert "ページ編集" in titles and "ページ操作" not in titles and "仕上げ" not in titles
    pageops, finish = win.panels[2], win.panels[3]
    assert win.tabs.indexOf(win.page_edit) >= 0
    win.show_panel(finish)                                    # 中のパネルを指定しても、そのタブが開く
    assert win.tabs.currentWidget() is win.page_edit
    assert pageops.isAncestorOf(pageops.halve_mode) and win.page_edit.isAncestorOf(finish)


def test_thumbnail_overlays_follow_settings_and_tab(win, tmp_path: Path):
    src = make_blank_pdf(tmp_path / "a.pdf", pages=3, width=1190.55, height=841.89)
    win.open_files([src])
    assert wait_until(lambda: win.page_list is not None and len(win.page_list) == 3)
    pageops, finish = win.panels[2], win.panels[3]
    win.show_panel(pageops)
    assert not win.model.has_decorator("halve")               # 「なし」の間は分割線を出さない
    pageops.halve_mode.setCurrentIndex(1)
    assert win.model.has_decorator("halve") and not win.model.has_decorator("finish")
    pageops.halve_preview_check.setChecked(False)
    assert not win.model.has_decorator("halve")
    pageops.halve_preview_check.setChecked(True)
    finish.num_box.setChecked(True)                           # ページ番号を入れる → 重ね表示が出る
    assert win.model.has_decorator("finish")
    pm = win.model.data(win.model.index(0), Qt.ItemDataRole.DecorationRole)
    assert not pm.isNull()
    finish.wm_box.setChecked(True)
    finish.wm_text.setText("")                                # 入力の途中でも落ちない（透かしだけ出さない）
    assert win.model.has_decorator("finish")
    win.tabs.setCurrentIndex(0)                               # 別のタブに移ると、重ね表示は消える
    assert not win.model.has_decorator("halve") and not win.model.has_decorator("finish")
    win.show_panel(finish)
    assert win.model.has_decorator("finish")


def test_overlay_painters_return_same_size(tmp_path: Path):
    from PySide6.QtGui import QPixmap

    from pdftool.core.stamp import label_stamp, page_number_stamp, watermark_stamp
    from pdftool.ui import overlay

    pm = QPixmap(240, 170)
    pm.fill(Qt.GlobalColor.white)
    st = [page_number_stamp("{n}/{total}"), watermark_stamp("X"), label_stamp("Y")]
    for out in (overlay.paint_stamps(pm, st, 1, 3, 1190.0), overlay.paint_split_lines(pm, "rl"),
                overlay.paint_split_lines(pm, "tb"), overlay.paint_sheet_badge(pm, 1, 2, 4)):
        assert out.size() == pm.size() and out.toImage() != pm.toImage()
    assert overlay.paint_stamps(pm, st, 0, 3, 0.0) is pm      # ページ幅が分からなければ何も描かない


# ---------------------------------------------------------------------------
# 「なし」を既定にした方向選択と、リボンのトグルボタン
# ---------------------------------------------------------------------------
def test_halve_mode_defaults_to_none(win, tmp_path: Path):
    src = make_blank_pdf(tmp_path / "a.pdf", pages=2, width=1190.55, height=841.89)
    win.open_files([src])
    assert wait_until(lambda: win.page_list is not None and len(win.page_list) == 2)
    panel = win.panels[2]
    assert panel.halve_mode.itemData(0) == "none" and panel.halve_mode.currentData() == "none"
    assert panel.halve_mode.itemText(0) == "なし"
    assert not panel.halve_all_btn.isEnabled() and not panel.halve_selected_btn.isEnabled()
    panel.halve_mode.setCurrentIndex(1)
    assert panel.halve_mode.currentData() == "lr"
    assert panel.halve_all_btn.isEnabled()


def test_ribbon_panel_buttons_toggle(win, tmp_path: Path):
    src = make_blank_pdf(tmp_path / "a.pdf", pages=2)
    win.open_files([src])
    assert wait_until(lambda: win.page_list is not None and len(win.page_list) == 2)
    a = win._toggle_cmds["halve"]
    b = win._toggle_cmds["trim"]
    assert a.isCheckable() and not a.isChecked()
    a.trigger()
    assert a.isChecked() and win.act_side.isChecked() and not b.isChecked()
    b.trigger()                                  # 別の項目を開くと、前のボタンは OFF
    assert b.isChecked() and not a.isChecked()
    b.trigger()                                  # もう一度押すと閉じる
    assert not b.isChecked() and not win.act_side.isChecked()
    a.trigger()
    win.act_side.setChecked(False)               # パネルを他の方法で隠しても OFF に戻る
    assert not a.isChecked()
    assert not win.commands.get("save").action.isCheckable()   # 即実行の命令はトグルにしない
