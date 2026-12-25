"""アプリのアイコンを作る（開発時に手で実行し、できたファイルをコミットする）。

    python scripts/make_icon.py <Montserrat Black の ttf> [見本.png]

出力: assets/relier.ico（16〜256px）と assets/relier.png。
起動中の画面と同じ色で、黒い角丸の地に「R」と、綴じた背（朱の帯と縫い目）。
小さい大きさは線がつぶれないよう、縫い目を省いて描く。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

INK, PAPER, RED = (13, 13, 16), (238, 235, 228), (255, 74, 46)
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def draw(size: int, font_path: str) -> Image.Image:
    s = 1024
    small = size <= 32
    art = Image.new("RGB", (s, s), INK)
    d = ImageDraw.Draw(art)
    spine = 250 if small else 232
    d.rectangle([0, 0, spine, s], fill=RED)
    if not small:                       # 綴じ糸の縫い目
        for y in (232, 512, 792):
            d.rounded_rectangle([spine - 62, y - 18, spine + 62, y + 18], radius=18, fill=PAPER)
    font = ImageFont.truetype(font_path, 700 if small else 640)
    d.text(((spine + s) / 2 + (6 if small else 14), s / 2), "R", font=font, fill=PAPER, anchor="mm")
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([20, 20, s - 21, s - 21], radius=210, fill=255)
    out = art.convert("RGBA")
    out.putalpha(mask)
    # 暗い背景の上でも輪郭が分かるよう、ごく薄い縁を付ける
    ring = Image.new("L", (s, s), 0)
    ImageDraw.Draw(ring).rounded_rectangle([20, 20, s - 21, s - 21], radius=210, outline=255, width=10)
    edge = Image.new("RGBA", (s, s), (120, 120, 130, 255))
    edge.putalpha(ImageChops.multiply(ring, ring.point(lambda v: v // 2)))
    out.alpha_composite(edge)
    return out.resize((size, size), Image.LANCZOS)


def main() -> None:
    images = [draw(n, sys.argv[1]) for n in SIZES]
    assets = Path(__file__).resolve().parents[1] / "assets"
    images[-1].save(assets / "relier.png", optimize=True)
    images[-1].save(assets / "relier.ico", sizes=[(n, n) for n in SIZES], append_images=images[:-1])
    if len(sys.argv) > 2:
        sheet = Image.new("RGB", (760, 340), (243, 244, 246))
        big = draw(280, sys.argv[1])
        sheet.paste(big, (30, 30), big)
        x = 360
        for row, bg in ((60, (243, 244, 246)), (200, (32, 32, 36))):
            ImageDraw.Draw(sheet).rectangle([340, row - 30, 740, row + 94], fill=bg)
            x = 360
            for n in (64, 48, 32, 24, 16):
                im = images[SIZES.index(n)]
                sheet.paste(im, (x, row + (64 - n) // 2), im)
                x += n + 26
        sheet.save(sys.argv[2])


if __name__ == "__main__":
    main()
