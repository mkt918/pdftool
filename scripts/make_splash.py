"""起動中画面の画像を作る（開発時に手で実行し、できた PNG をコミットする）。

    python scripts/make_splash.py <Cormorant Garamond SemiBold.ttf> <明朝の日本語フォント.ttc> [見本.gif]

出力:
    assets/splash.png         最初に出る静止画（480x240）
    assets/splash_frames.png  アニメーションの全コマを縦に並べた画像
コマの並び: 先頭 INTRO 枚が文字の登場（1 回だけ）、残り LOOP 枚を繰り返す。
枚数を変えたら pdftool_onefile.spec の _SPLASH_INTRO も合わせる。
書体: Cormorant Garamond と Noto Serif CJK（どちらも SIL Open Font License）。
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H, S = 480, 240, 3              # S 倍で描いて縮める（輪郭をなめらかにする）
INTRO, LOOP = 45, 75               # 30 コマ/秒
INK, IVORY, GOLD, LIGHT = (14, 21, 38), (222, 213, 193), (201, 168, 106), (255, 249, 232)
TITLE, RUBY = "Relier", "ルリエ"


def ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def layer(color, mask, alpha: float = 1.0) -> tuple:
    return Image.new("RGB", mask.size, color), mask.point(lambda v: int(v * alpha))


def paste(base: Image.Image, color, mask: Image.Image, alpha: float = 1.0) -> None:
    img, m = layer(color, mask, alpha)
    base.paste(img, (0, 0), m)


class Art:
    def __init__(self, latin: str, japanese: str):
        self.size = (W * S, H * S)
        self.title = ImageFont.truetype(latin, 92 * S)
        self.ruby = ImageFont.truetype(japanese, 25 * S, index=0)
        total = self.title.getlength(TITLE)
        x0 = (W * S - total) / 2
        self.letters = [(x0 + self.title.getlength(TITLE[:i]), ch) for i, ch in enumerate(TITLE)]
        self.full = self._title_mask([(1.0, 0.0)] * len(TITLE))
        rnd = random.Random(7)     # 漂う金の粉。LOOP コマで元の位置に戻る
        self.dust = [(rnd.uniform(40, 440), rnd.uniform(20, 215), rnd.uniform(3, 9), rnd.random(),
                      rnd.uniform(0.5, 1.2)) for _ in range(22)]

    def _title_mask(self, states) -> Image.Image:
        """states: 文字ごとの (濃さ, 下へのずれ px)。"""
        mask = Image.new("L", self.size, 0)
        for (x, ch), (a, dy) in zip(self.letters, states):
            if a <= 0:
                continue
            one = Image.new("L", self.size, 0)
            ImageDraw.Draw(one).text((x, (122 + dy) * S), ch, font=self.title, fill=int(255 * a), anchor="ls")
            mask = ImageChops.lighter(mask, one)
        return mask

    def _spaced(self, text: str, y: float, spacing: float) -> Image.Image:
        mask = Image.new("L", self.size, 0)
        d = ImageDraw.Draw(mask)
        widths = [self.ruby.getlength(c) for c in text]
        x = (W * S - sum(widths) - spacing * S * (len(text) - 1)) / 2
        for c, w in zip(text, widths):
            d.text((x, y * S), c, font=self.ruby, fill=255, anchor="lm")
            x += w + spacing * S
        return mask

    def frame(self, n: int) -> Image.Image:
        img = Image.new("RGB", self.size, INK)
        loop = (n - INTRO) / LOOP if n >= INTRO else None
        sec = n / 30

        # 文字が 1 つずつ下から浮かぶ
        states = []
        for i in range(len(TITLE)):
            t = ease((sec - 0.08 * i) / 0.65)
            states.append((t, 14 * (1 - t)))
        title = self.full if loop is not None else self._title_mask(states)

        # 光の帯が文字の上を横切る（繰り返しのたびに 1 回）
        sweep = None
        if loop is not None and loop < 0.55:
            cx = (60 + 390 * (loop / 0.55)) * S
            band = Image.new("L", self.size, 0)
            ImageDraw.Draw(band).line([(cx + 40 * S, 0), (cx - 40 * S, H * S)], fill=255, width=30 * S)
            sweep = band.filter(ImageFilter.GaussianBlur(11 * S))
            glow = ImageChops.multiply(title.filter(ImageFilter.GaussianBlur(7 * S)), sweep)
            paste(img, GOLD, glow, 0.9)
        paste(img, IVORY, title)
        if sweep is not None:
            paste(img, LIGHT, ImageChops.multiply(title, sweep))

        # 中央から左右へ伸びる金の線と、まん中の小さな菱形
        line = ease((sec - 0.65) / 0.7)
        if line > 0:
            m = Image.new("L", self.size, 0)
            d = ImageDraw.Draw(m)
            half = 112 * line
            d.line([((240 - half) * S, 152 * S), (232 * S, 152 * S)], fill=255, width=S)
            d.line([(248 * S, 152 * S), ((240 + half) * S, 152 * S)], fill=255, width=S)
            r = 3.5 * line
            d.polygon([(240 * S, (152 - r) * S), ((240 + r) * S, 152 * S), (240 * S, (152 + r) * S),
                       ((240 - r) * S, 152 * S)], fill=255)
            paste(img, GOLD, m)

        # ルリエ（字間を広げながら現れる）
        ruby = ease((sec - 0.85) / 0.65)
        if ruby > 0:
            paste(img, GOLD, self._spaced(RUBY, 186, 6 + 16 * ruby), ruby)

        # 金の粉（意味はない）
        phase = (n - INTRO) / LOOP
        m = Image.new("L", self.size, 0)
        d = ImageDraw.Draw(m)
        for x, y, amp, offset, r in self.dust:
            a = 2 * math.pi * (phase + offset)
            px, py = (x + amp * math.cos(a)) * S, (y + amp * math.sin(a)) * S
            v = int(150 * (0.5 + 0.5 * math.sin(a * 2)) * min(1.0, sec))
            d.ellipse([px - r * S, py - r * S, px + r * S, py + r * S], fill=v)
        paste(img, GOLD, m)

        return img.resize((W, H), Image.LANCZOS)


def main() -> None:
    art = Art(sys.argv[1], sys.argv[2])
    frames = [art.frame(n) for n in range(INTRO + LOOP)]
    sheet = Image.new("RGB", (W, H * len(frames)))
    for i, f in enumerate(frames):
        sheet.paste(f, (0, H * i))
    assets = Path(__file__).resolve().parents[1] / "assets"
    frames[0].save(assets / "splash.png", optimize=True)
    sheet.save(assets / "splash_frames.png", optimize=True)
    if len(sys.argv) > 3:          # 見本: 登場 1 回 + 繰り返し 2 回
        demo = frames + frames[INTRO:]
        demo[0].save(sys.argv[3], save_all=True, append_images=demo[1:], duration=33, loop=0)


if __name__ == "__main__":
    main()
