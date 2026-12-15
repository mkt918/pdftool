"""サムネイルへの「変化の重ね表示」（ページ番号・透かし・ラベル・分割線・面付けの区切り）。

設定を動かすたびに、実際に保存したときの位置・大きさ・向きに近い見た目を、サムネイルへ直接描いて見せる。
文字は画面のフォントで描く近似（保存される PDF の文字と字体が少し違うことがある）。位置・大きさ・角度は
core/stamp.py の配置式と同じで、ページの実寸（pt）に対する比率で描く。GUI 専用（core からは使わない）。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap

from pdftool.core.stamp import TextStamp

SPLIT_COLOR = QColor(239, 68, 68)       # 分割線の赤
SHEET_COLOR = QColor(37, 99, 235)       # 面付けの青


def _copy(pm: QPixmap) -> tuple[QPixmap, QPainter]:
    out = QPixmap(pm)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    return out, p


def paint_stamps(pm: QPixmap, stamps: list[TextStamp], index: int, total: int, page_w_pt: float) -> QPixmap:
    """pm（見た目のページ全体）に、番号 index(0 始まり) のスタンプを重ねた新しい QPixmap を返す。"""
    if page_w_pt <= 0 or not stamps:
        return pm
    k = pm.width() / page_w_pt                  # 1pt あたりの px
    pw, ph = float(pm.width()), float(pm.height())
    out, p = _copy(pm)
    for st in stamps:
        if index < st.skip_first:
            continue
        text = st.text.replace("{n}", str(st.start + index - st.skip_first)).replace("{total}", str(total))
        font = QFont()
        font.setPixelSize(max(8, round(st.size_pt * k)))      # 小さすぎて見えないときは、読める大きさにする
        font.setBold(st.bold)
        fm = QFontMetricsF(font)
        lines = text.split("\n")
        w = max(fm.horizontalAdvance(ln or " ") for ln in lines)
        h = fm.height() * len(lines)
        pad = st.size_pt * k * 0.3 if st.border else 0.0
        bw, bh = w + 2 * pad, h + 2 * pad
        m = st.margin_pt * k
        hpos = "center" if st.position in ("center", "top-center", "bottom-center") else (
            "left" if st.position.endswith("left") else "right")
        vpos = "center" if st.position == "center" else st.position.split("-")[0]
        x = {"left": m, "center": (pw - bw) / 2, "right": pw - bw - m}[hpos]
        y = {"top": m, "bottom": ph - bh - m, "center": (ph - bh) / 2}[vpos]
        color = QColor(*st.color)
        color.setAlphaF(max(0.35, st.opacity))   # 薄い透かしも、設定中は見えるよう下限を設ける
        p.save()
        p.translate(x + bw / 2, y + bh / 2)
        p.rotate(-st.angle)                       # スタンプの角度は反時計回り
        p.setFont(font)
        p.setPen(QPen(color, max(1.0, st.size_pt * k * 0.08)))
        if st.border:
            p.drawRect(QRectF(-bw / 2, -bh / 2, bw, bh))
        p.drawText(QRectF(-w / 2, -h / 2, w, h), Qt.AlignmentFlag.AlignCenter, text)
        p.restore()
    p.end()
    return out


def paint_split_lines(pm: QPixmap, mode: str) -> QPixmap:
    """「半分に分ける」の分割線と、分けた後の並び順（1・2）を重ねる。"""
    out, p = _copy(pm)
    w, h = pm.width(), pm.height()
    pen = QPen(SPLIT_COLOR, 2, Qt.PenStyle.DashLine)
    p.setPen(pen)
    if mode == "tb":
        p.drawLine(QPointF(0, h / 2), QPointF(w, h / 2))
        halves = [QRectF(0, 0, w, h / 2), QRectF(0, h / 2, w, h / 2)]
    else:
        p.drawLine(QPointF(w / 2, 0), QPointF(w / 2, h))
        halves = [QRectF(0, 0, w / 2, h), QRectF(w / 2, 0, w / 2, h)]
        if mode == "rl":
            halves.reverse()
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(10, round(min(halves[0].width(), halves[0].height()) * 0.35)))
    p.setFont(font)
    for n, rect in enumerate(halves, start=1):
        c = QColor(SPLIT_COLOR)
        c.setAlpha(190)
        p.setPen(c)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(n))
    p.end()
    return out


def paint_sheet_badge(pm: QPixmap, sheet: int, slot: int, per_sheet: int) -> QPixmap:
    """面付けで「何枚目の用紙の、何番目の位置に入るか」を、角の小さな札で示す。"""
    out, p = _copy(pm)
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(9, round(pm.width() * 0.09)))
    p.setFont(font)
    text = f"用紙{sheet}  {slot}/{per_sheet}"
    fm = QFontMetricsF(font)
    rect = QRectF(4, 4, fm.horizontalAdvance(text) + 10, fm.height() + 4)
    p.setPen(Qt.PenStyle.NoPen)
    bg = QColor(SHEET_COLOR)
    bg.setAlpha(220)
    p.setBrush(bg)
    p.drawRoundedRect(rect, 4, 4)
    p.setPen(QColor("white"))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return out
