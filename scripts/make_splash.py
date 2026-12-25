"""起動中画面のアニメーションを作る（開発時に手で実行し、できた PNG をコミットする）。

    python scripts/make_splash.py <Montserrat のフォルダ(m900.ttf m600.ttf m200.ttf)> [見本.gif]

出力:
    assets/splash.png         最初に出る静止画（640x360）
    assets/splash_frames.png  アニメーションの全コマ（30 コマ/秒）を縦に並べた画像
    assets/splash_close*.png  ×ボタン
場面は SCENES の順で、起動の進み具合に合わせて切り替わる（pdftool_onefile.spec）。書体: Montserrat（SIL Open Font License）。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

W, H, S = 640, 360, 2                       # S 倍で描いて縮める（輪郭をなめらかにする）
INK = (13, 13, 16)
PAPER = (238, 235, 228)
RED = (255, 74, 46)             # 差し色。画面全体には塗らない（目が疲れる）
SHADE = (38, 38, 45)
GREY = (112, 112, 120)


def clamp(t: float) -> float:
    return min(1.0, max(0.0, t))


def out(t: float) -> float:                 # 勢いよく出て、すっと止まる
    t = clamp(t)
    return 1.0 if t >= 1 else 1 - 2 ** (-10 * t)


def inout(t: float) -> float:
    t = clamp(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


class Canvas:
    """座標は 640x360 の大きさで指定する。"""

    def __init__(self, bg):
        self.img = Image.new("RGB", (W * S, H * S), bg)
        self.d = ImageDraw.Draw(self.img)

    def rect(self, x0, y0, x1, y1, color):
        if x1 * S - 1 >= x0 * S and y1 * S - 1 >= y0 * S:
            self.d.rectangle([x0 * S, y0 * S, x1 * S - 1, y1 * S - 1], fill=color)

    def line(self, x0, y0, x1, y1, color, width=1.0):
        self.d.line([x0 * S, y0 * S, x1 * S, y1 * S], fill=color, width=max(1, round(width * S)))

    def circle(self, x, y, r, color=None, outline=None, width=1.0):
        if r > 0:
            self.d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], fill=color,
                           outline=outline, width=max(1, round(width * S)))

    def arc(self, x, y, r, a0, a1, color, width=1.0):
        self.d.arc([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], a0, a1, fill=color,
                   width=max(1, round(width * S)))


class Art:
    def __init__(self, fonts: Path):
        self.dir = fonts
        self.cache: dict = {}

    def font(self, weight: int, size: float):
        key = (weight, round(size * S))
        if key not in self.cache:
            self.cache[key] = ImageFont.truetype(str(self.dir / f"m{weight}.ttf"), key[1])
        return self.cache[key]

    def width(self, s, weight, size, track=0.0):
        f = self.font(weight, size)
        return sum(f.getlength(c) for c in s) / S + track * (len(s) - 1)

    def text(self, c: Canvas, x, y, s, weight, size, color, track=0.0, anchor="m", stroke=0.0, clip=None):
        """y は大文字の中央。anchor: 'l' 左端 / 'm' 中央 / 'r' 右端。stroke>0 は輪郭だけ。clip=(上,下)。"""
        if size < 1:
            return
        f = self.font(weight, size)
        total = self.width(s, weight, size, track)
        x -= {"l": 0, "m": total / 2, "r": total}[anchor]
        base = (y + size * 0.35) * S
        mask = Image.new("L", c.img.size, 0)
        d = ImageDraw.Draw(mask)
        for ch in s:
            if stroke:
                w = max(1, round(stroke * S))
                d.text((x * S, base), ch, font=f, fill=255, anchor="ls", stroke_width=w, stroke_fill=255)
                d.text((x * S, base), ch, font=f, fill=0, anchor="ls")
            else:
                d.text((x * S, base), ch, font=f, fill=255, anchor="ls")
            x += f.getlength(ch) / S + track
        if clip:
            keep = Image.new("L", c.img.size, 0)
            ImageDraw.Draw(keep).rectangle([0, clip[0] * S, W * S, clip[1] * S], fill=255)
            mask = ImageChops.multiply(mask, keep)
        c.img.paste(color, (0, 0), mask)

    # -- どの場面にも置く細かい飾り ------------------------------------------------
    def chrome(self, c: Canvas, n: int, color):
        # 右上は×ボタン、下端は進捗ゲージを起動時に重ねるので空けておく
        for x, y, dx, dy in ((18, 18, 1, 1), (18, 342, 1, -1), (622, 342, -1, -1)):
            c.line(x, y, x + 12 * dx, y, color, 1.5)
            c.line(x, y, x, y + 12 * dy, color, 1.5)
        self.text(c, 38, 24, "RELIER", 600, 8, color, track=3, anchor="l")
        self.text(c, 38, 337, "PDF UTILITY", 600, 8, color, track=3, anchor="l")
        for i in range(12):               # 右下の小さな目盛りが順に伸び縮みする
            h = 3 + 6 * abs(math.sin(n * 0.18 + i * 0.7))
            c.rect(556 + i * 4, 340 - h, 558 + i * 4, 340, color)

    # -- 場面 ------------------------------------------------------------------
    def s_initial(self, c, t):           # 巨大な R が縮みながら定位置へ
        for i in range(9):
            x = 40 + i * 70
            c.line(x, 180 - 180 * out(t * 2 - i * 0.06), x, 180 + 180 * out(t * 2 - i * 0.06), (36, 36, 42))
        size = 520 - 290 * out(t * 1.6)
        self.text(c, 320, 180, "R", 900, size + 14 * t, PAPER)
        c.rect(196, 278, 196 + 248 * out(t * 2 - 0.4), 284, RED)
        r = 150 * out(t * 1.4)
        c.arc(320, 180, r, -90 + 200 * t, 40 + 300 * t, RED, 2)

    def s_drop(self, c, t):              # 文字が上下から交互に差し込まれる
        word, size = "Relier", 118
        x = 320 - self.width(word, 900, size) / 2
        for i, ch in enumerate(word):
            k = out(t * 2.4 - i * 0.13)
            dy = (1 - k) * (-150 if i % 2 == 0 else 150)
            self.text(c, x, 176 + dy, ch, 900, size, PAPER, anchor="l", clip=(96, 252))
            x += self.width(ch, 900, size)
        w = 210 * out(t * 2 - 0.5)
        c.rect(320 - w, 92, 320 + w, 94, GREY)
        c.rect(320 - w, 254, 320 + w, 256, GREY)
        c.rect(110 + 400 * inout(t), 264, 130 + 400 * inout(t), 270, RED)

    def s_split(self, c, t):             # 上下に割れた画面が左右からはまる
        a = out(t * 2.2)
        c.rect(640 - 640 * a, 180, 1280 - 640 * a, 360, PAPER)
        self.text(c, 320 - 420 * (1 - a) - 14 * t, 116, "RE", 900, 130, PAPER)
        self.text(c, 320 + 420 * (1 - a) + 14 * t, 244, "LIER", 900, 130, INK)
        c.rect(0, 177, 640 * out(t * 1.8), 183, RED)
        for i in range(5):
            c.circle(60 + i * 22, 116, 4 * out(t * 4 - i * 0.4), RED)
            c.circle(612 - i * 16, 244, 4 * out(t * 4 - i * 0.4), INK)

    def s_orbit(self, c, t):             # 同心円・弧・点が別々の速さで回る
        for i, (r, speed, span) in enumerate(((58, 620, 260), (82, -430, 140), (106, 300, 80), (134, -200, 200))):
            rr = r * out(t * 2.2 - i * 0.1)
            a = speed * t + i * 70
            c.arc(320, 180, rr, a, a + span, RED if i % 2 else PAPER, 3 if i < 2 else 1.5)
            c.circle(320 + rr * math.cos(math.radians(a)), 180 + rr * math.sin(math.radians(a)), 5, PAPER)
        for i in range(48):
            a = math.radians(i * 7.5 + 90 * t)
            r0, r1 = 154, 154 + (16 if i % 4 == 0 else 7) * out(t * 3 - i / 48)
            c.line(320 + r0 * math.cos(a), 180 + r0 * math.sin(a), 320 + r1 * math.cos(a), 180 + r1 * math.sin(a), GREY)
        self.text(c, 320, 180, "R", 900, 74 * out(t * 2.5), PAPER)

    def s_pages(self, c, t):             # 紙が次々に飛んできて束になる
        for i in range(7):
            k = out(t * 2.6 - i * 0.17)
            if k <= 0:
                continue
            x = 250 + i * 11 + (1 - k) * (520 if i % 2 else -520)
            y = 92 + i * 9
            c.rect(x - 3, y - 3, x + 113, y + 141, PAPER)
            c.rect(x, y, x + 110, y + 138, RED if i == 6 else INK)
            for j in range(6):
                c.rect(x + 14, y + 20 + j * 15, x + 14 + (82 if j % 3 else 58) * out(t * 3 - j * 0.1 - 0.5), y + 25 + j * 15,
                       INK if i == 6 else GREY)
        self.text(c, 44, 180, "BIND.", 900, 42, INK, anchor="l", clip=(155, 155 + 52 * out(t * 2 - 0.3)))
        self.text(c, 596, 180, "EDIT.", 900, 42, INK, anchor="r", clip=(155, 155 + 52 * out(t * 2 - 0.6)))

    def s_stripes(self, c, t):           # 縦の帯が時間差で降りて、大きな文字を切り出す
        self.text(c, 320 + 90 - 180 * inout(t), 180, "Relier", 900, 230, PAPER)
        for i in range(10):
            k = out(t * 2.2 - i * 0.07)
            c.rect(i * 64, 360 * k, i * 64 + 64, 360, SHADE)
            c.rect(i * 64 + 62, 0, i * 64 + 64, 360, INK)

    def s_cells(self, c, t):             # 6 つのマスが順にめくれて 1 文字ずつ出る
        for i, ch in enumerate("RELIER"):
            x = 50 + i * 90
            k = out(t * 3 - i * 0.22)
            h = 62 * k
            fill = RED if i == int(t * 6) % 6 else INK
            c.rect(x, 180 - h, x + 84, 180 + h, fill)
            if k > 0.35:
                self.text(c, x + 42, 180, ch, 900, 58, PAPER, clip=(180 - h, 180 + h))
            c.rect(x, 262, x + 84 * out(t * 2 - i * 0.12), 266, INK)
            self.text(c, x, 96, f"0{i + 1}", 600, 9, GREY, anchor="l", clip=(96 - 9 * k, 108))

    def s_lockup(self, c, t):            # 決めの画面
        k = out(t * 3)
        self.text(c, 320, 166 + 40 * (1 - k), "Relier", 900, 112 + 6 * t, PAPER, clip=(96, 222))
        w = 182 * out(t * 2.2 - 0.25)
        c.rect(320 - w, 232, 320 + w, 238, RED)
        track = 3 + 9 * out(t * 1.6 - 0.3)
        self.text(c, 320, 264, "PDF UTILITY", 200, 17, PAPER, track=track, clip=(250, 250 + 30 * out(t * 2.5 - 0.6)))
        for i, x in enumerate((96, 544)):
            c.circle(x, 166, 16 * out(t * 2.5 - 0.3), outline=PAPER, width=1.5)
            a = math.radians(360 * t * (1 if i else -1))
            c.circle(x + 16 * math.cos(a), 166 + 16 * math.sin(a), 3 * k, RED)


# (場面, コマ数, 背景, 飾りの色)
SCENES = (
    ("s_initial", 34, INK, GREY), ("s_drop", 42, INK, GREY),
    ("s_split", 32, INK, GREY), ("s_orbit", 38, INK, GREY), ("s_pages", 40, PAPER, INK),
    ("s_stripes", 32, INK, INK), ("s_cells", 40, PAPER, INK), ("s_lockup", 64, INK, GREY),
)
WIPE = 9      # 場面の頭で、前の場面を押しのけるコマ数


def render(art: Art) -> list[Image.Image]:
    frames: list[Image.Image] = []
    total = sum(s[1] for s in SCENES)
    prev = None
    n = 0
    for index, (name, length, bg, deco) in enumerate(SCENES):
        for i in range(length):
            c = Canvas(bg)
            getattr(art, name)(c, i / length)
            art.chrome(c, n, deco)
            img = c.img
            if i < WIPE:                 # 場面の切り替え: 向きを変えながら押し出す（最初の場面は最後の場面から）
                before = prev if prev is not None else last_frame(art)
                k = inout((i + 1) / (WIPE + 1))
                dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[index % 4]
                mixed = before.copy()
                mixed.paste(img, (round(dx * (1 - k) * W * S), round(dy * (1 - k) * H * S)))
                edge = ImageDraw.Draw(mixed)
                px, py = round(dx * (1 - k) * W * S), round(dy * (1 - k) * H * S)
                if dx:
                    ex = px if dx > 0 else px + W * S
                    edge.rectangle([ex - 5 * S, 0, ex + 5 * S, H * S], fill=RED)
                else:
                    ey = py if dy > 0 else py + H * S
                    edge.rectangle([0, ey - 5 * S, W * S, ey + 5 * S], fill=RED)
                img = mixed
            frames.append(img.resize((W, H), Image.LANCZOS))
            n += 1
        prev = c.img
    assert len(frames) == total
    return frames


def last_frame(art: Art) -> Image.Image:
    name, length, bg, deco = SCENES[-1]
    c = Canvas(bg)
    getattr(art, name)(c, (length - 1) / length)
    art.chrome(c, 0, deco)
    return c.img


def close_button(fill) -> Image.Image:
    """右上の×ボタン（背景が透けた丸）。"""
    k = 8
    img = Image.new("RGBA", (28 * k, 28 * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, 28 * k - 1, 28 * k - 1], fill=fill + (255,))
    for a, b in (((9, 9), (19, 19)), ((19, 9), (9, 19))):
        d.line([a[0] * k, a[1] * k, b[0] * k, b[1] * k], fill=PAPER + (255,), width=2 * k)
    return img.resize((28, 28), Image.LANCZOS)


def main() -> None:
    frames = render(Art(Path(sys.argv[1])))
    sheet = Image.new("RGB", (W, H * len(frames)))
    for i, f in enumerate(frames):
        sheet.paste(f, (0, H * i))
    assets = Path(__file__).resolve().parents[1] / "assets"
    Image.new("RGB", (W, H), INK).save(assets / "splash.png", optimize=True)
    sheet.save(assets / "splash_frames.png", optimize=True)
    close_button((58, 58, 66)).save(assets / "splash_close.png")
    close_button(RED).save(assets / "splash_close_hover.png")
    if len(sys.argv) > 2:
        frames[0].save(sys.argv[2], save_all=True, append_images=frames[1:], duration=33, loop=0)


if __name__ == "__main__":
    main()
