"""티켓 배경 그림을 만든다. 찢은 색종이를 겹친 부산 바다 세 장면.

이름.webp는 가수 뒤에, 이름-front.webp는 가수 앞(아래쪽 찢은 종이)에 놓인다.
다시 만들기: PYTHONPATH=lib python tools/make_art.py
"""
import sys
from pathlib import Path

import cv2
import numpy as np

W, H = 1460, 840
OUT = Path(__file__).resolve().parent.parent / "static" / "art"
Y, X = np.mgrid[0:H, 0:W].astype(np.float32)


def rgb(c):
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def noise(size, seed):
    """-1~1 사이 부드러운 무늬. size가 클수록 큰 얼룩."""
    r = np.random.default_rng(seed)
    small = r.random((int(H / size) + 4, int(W / size) + 4)).astype(np.float32)
    n = cv2.resize(small, None, fx=size, fy=size, interpolation=cv2.INTER_CUBIC)[int(size):int(size) + H, int(size):int(size) + W]
    return (n - 0.5) * 2


def cloud(seed, sizes=(420, 190, 80)):
    return sum(noise(s, seed + i) / 2 ** i for i, s in enumerate(sizes)) / 1.75


def grain(seed):
    r = np.random.default_rng(seed)
    fine = cv2.GaussianBlur(r.standard_normal((H, W)).astype(np.float32), (0, 0), 0.9)
    fiber = cv2.GaussianBlur(r.standard_normal((H, W)).astype(np.float32), (0, 0), sigmaX=5, sigmaY=0.8)
    return fine * 0.9 + fiber * 1.6


def step(d, soft=1.1):
    return np.clip(d / soft + 0.5, 0, 1)


def rough(seed, amp=1.0):
    return amp * (noise(120, seed) * 11 + noise(38, seed + 1) * 6 + noise(13, seed + 2) * 3 + noise(4, seed + 3) * 1.6)


def shadow(m, dy, dx, blur):
    return cv2.GaussianBlur(cv2.warpAffine(m.astype(np.float32), np.float32([[1, 0, dx], [0, 1, dy]]), (W, H), borderMode=cv2.BORDER_REPLICATE), (0, 0), blur)


class Sheet:
    def __init__(self, color, seed, alpha=False):
        self.seed = seed
        self.c = np.ones((H, W, 3), np.float32) * rgb(color)
        self.a = np.zeros((H, W), np.float32) if alpha else np.ones((H, W), np.float32)

    def mix(self, color, m):
        m = np.clip(m, 0, 1)[..., None]
        color = rgb(color) if isinstance(color, str) else color
        a = self.a[..., None]
        out = m + a * (1 - m)
        self.c = np.where(out > 1e-4, (color * m + self.c * a * (1 - m)) / np.maximum(out, 1e-4), self.c)
        self.a = out[..., 0]

    def paper(self, d, color, seed, rim="#f8f1e3", width=6.0, shade=0.20, amp=1.0, tone=0.05):
        """d > 0인 곳에 찢은 종이를 붙인다. 가장자리에 종이 속살이 보이고 아래로 옅은 그림자가 진다."""
        d = d + rough(seed, amp)
        edge = d + np.maximum(0, width * (1 + 0.9 * noise(26, seed + 7) + 0.5 * noise(7, seed + 8)))
        drop = shadow(step(edge), 7, 2, 9)
        self.mix("#1b1a22", drop * shade)
        self.mix(rgb(rim) * (1 + 0.03 * grain(seed + 5))[..., None], step(edge))
        t = cloud(seed + 11)[..., None] * tone
        self.mix(np.clip(rgb(color) + t + 0.012 * grain(seed + 6)[..., None], 0, 1), step(d))
        return d

    def cut(self, polys, color, seed, rim=None, shade=0.16, width=3):
        """가위로 오린 모양."""
        m = np.zeros((H, W), np.uint8)
        for p in polys:
            cv2.fillPoly(m, [np.round(np.array(p, np.float32) * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
        d = cv2.distanceTransform((m > 127).astype(np.uint8), cv2.DIST_L2, 5) - cv2.distanceTransform((m <= 127).astype(np.uint8), cv2.DIST_L2, 5)
        d = cv2.GaussianBlur(d, (0, 0), 1.2) + noise(16, seed) * 0.8
        if shade:
            self.mix("#1b1a22", shadow(step(d + (width if rim else 0)), 5, 2, 6) * shade)
        if rim:
            self.mix(rim, step(d + width + noise(9, seed + 2)))
        self.mix(np.clip(rgb(color) + 0.035 * cloud(seed + 3)[..., None], 0, 1), step(d))
        return d

    def dots(self, color, strength, pitch=11, angle=0.5):
        """strength(0~1)만큼 커지는 옅은 인쇄 망점."""
        u, v = X * np.cos(angle) + Y * np.sin(angle), -X * np.sin(angle) + Y * np.cos(angle)
        r = np.hypot((u % pitch) - pitch / 2, (v % pitch) - pitch / 2)
        self.mix(color, step(np.clip(strength, 0, 1) * pitch * 0.42 - r, 1.4) * 0.55 * (strength > 0.05))

    def save(self, name, alpha=False):
        g = grain(self.seed + 90)[..., None]
        worn = np.clip(noise(5, self.seed + 91) * noise(60, self.seed + 92) - 0.42, 0, 1)[..., None]  # 잉크가 덜 묻은 자리
        c = np.clip(self.c * (1 + 0.022 * g) + worn * 0.16, 0, 1)
        img = (c[..., ::-1] * 255).round().astype(np.uint8)
        if alpha:
            img = np.dstack([img, (self.a * 255).round().astype(np.uint8)])
        ok, data = cv2.imencode(".webp", img, [cv2.IMWRITE_WEBP_QUALITY, 86])
        data.tofile(OUT / f"{name}.webp")
        print(name, len(data) // 1024, "KB")


def wave(y, slope=0.0, amp=16, length=520, phase=0.0):
    return Y - (y + slope * (X - W / 2) + amp * np.sin(X / length * 2 * np.pi + phase))


def title_sheet(phase):
    """왼쪽은 제목 두 줄이 들어갈 만큼 높고, 가수가 서는 오른쪽은 낮은 앞 종이."""
    k = np.clip((X - 600) / 720, 0, 1)
    return Y - (516 + 0.06 * X + 188 * k * k * (3 - 2 * k) + 9 * np.sin(X / 610 * 2 * np.pi + phase))


def disc(x, y, r):
    return r - np.hypot(X - x, Y - y)


def gull(x, y, s):
    t = np.linspace(0, 1, 14)
    q = lambda a, b, c: [((1 - k) ** 2 * a[0] + 2 * k * (1 - k) * b[0] + k * k * c[0], (1 - k) ** 2 * a[1] + 2 * k * (1 - k) * b[1] + k * k * c[1]) for k in t]
    top = q((-30, -5), (-12, -20), (0, 0)) + q((0, 0), (12, -20), (30, -9))
    low = q((30, -9), (12, -12), (0, 6)) + q((0, 6), (-12, -12), (-30, -5))
    return [(x + s * a, y + s * b) for a, b in top + low]


def reeds(sheet, roots, color, seed):
    """바람에 눕는 갈대."""
    r, m = np.random.default_rng(seed), np.zeros((H, W), np.uint8)
    line = lambda pts, w: cv2.polylines(m, [np.round(np.array(pts) * 16).astype(np.int32)], False, 255, w, cv2.LINE_AA, 4)
    for x, y, tall, lean in roots:
        k = np.linspace(0, 1, 40)
        px, py = x + lean * k ** 2, y - tall * k
        line(np.stack([px, py], 1), 2)
        for i in range(22, 40):                       # 이삭
            for _ in range(5):
                long = (44 - i) * 1.7 * r.uniform(0.5, 1.1)
                a = np.arctan2(-tall / 40, 2 * lean * k[i] / 40) + r.uniform(0.15, 0.75) * np.sign(lean)
                line([(px[i], py[i]), (px[i] + long * np.cos(a), py[i] + long * np.sin(a) + 3)], 1)
        a, b = int(40 * r.uniform(0.2, 0.35)), r.uniform(70, 120)   # 잎
        q = np.linspace(0, 1, 20)
        line(np.stack([px[a] + b * q * np.sign(lean), py[a] - b * (1.7 * q - 1.15 * q * q)], 1), 2)
    sheet.mix(color, m.astype(np.float32) / 255 * 0.8)


def film():
    s = Sheet("#f0e3cc", 10)
    s.mix("#e6c9a6", 0.55 * np.clip(0.5 + cloud(12) + (X - 700) / 1800, 0, 1))
    s.paper(np.minimum(X - 560 - 0.16 * (Y - 300), 1500 - X), "#e3bd97", 20, tone=0.05)       # 노을 하늘
    s.dots("#c98f6c", np.clip((X - 760) / 900, 0, 0.62) * np.clip(1 - Y / 620, 0, 1) * (X > 580), 12)
    s.paper(disc(1085, 318, 236), "#cf8b69", 30, amp=0.45, width=5)                            # 해
    s.dots("#b06c50", np.clip((disc(1085, 318, 236) > 6) * (Y - 240) / 420, 0, 0.7), 11)
    s.paper(np.minimum(wave(505, 0.0, 10, 700, 1.0) + 74 * np.exp(-((X - 420) / 120) ** 2) + 44 * np.exp(-((X - 585) / 60) ** 2) + 26 * np.exp(-((X - 270) / 50) ** 2), 900 - Y), "#a9795f", 40, width=4, amp=0.6)
    s.paper(wave(556, -0.02, 12, 640, 0.3), "#c39a80", 50)
    s.paper(wave(640, 0.03, 15, 540, 2.0), "#a8806c", 60)
    s.cut([gull(560, 150, 1.0), gull(640, 210, 0.7), gull(470, 226, 0.6)], "#8a5f4a", 70, shade=0)
    reeds(s, [(40, 640, 500, 70), (84, 650, 420, 96), (10, 640, 380, 60), (130, 660, 330, 90)], "#a37a5e", 80)
    s.save("film")
    f = Sheet("#f6ecd9", 15, alpha=True)
    f.paper(title_sheet(0.6), "#f5ead6", 90, rim="#fffaf0", tone=0.03, shade=0.24)
    f.save("film-front", True)


def neon():
    s = Sheet("#4a4a7c", 110)
    k = np.clip(Y / 560 + 0.16 * cloud(112), 0, 1)[..., None]
    sky = np.where(k < 0.55, rgb("#3c3d6b") + (rgb("#77709f") - rgb("#3c3d6b")) * k / 0.55, rgb("#77709f") + (rgb("#d9a5a4") - rgb("#77709f")) * (k - 0.55) / 0.45)
    s.mix(sky, np.ones((H, W)))
    s.paper(disc(1105, 306, 226), "#dda3a0", 120, rim="#efd3cb", amp=0.45, width=5)             # 달
    s.dots("#b97f92", np.clip((disc(1105, 306, 226) > 6) * (Y - 200) / 420, 0, 0.7), 11)
    s.dots("#8d86b8", np.clip((620 - X) / 900, 0, 0.5) * np.clip(1 - Y / 420, 0, 1), 12)
    r = np.random.default_rng(130)                                                              # 바다 건너 도시
    x, city = -10, []
    while x < W:
        w, h = r.uniform(24, 62), r.uniform(26, 108)
        city.append([(x, 600), (x, 556 - h), (x + w, 556 - h), (x + w, 600)])
        x += w + r.uniform(0, 14)
    city.append([(-10, 600), (-10, 534), (W + 10, 534), (W + 10, 600)])
    s.cut(city, "#64608f", 131, shade=0)
    light = np.zeros((H, W), np.float32)
    for _ in range(130):
        cv2.circle(light, (int(r.uniform(0, W)), int(r.uniform(476, 552))), int(r.integers(1, 3)), float(r.uniform(0.3, 1)), -1, cv2.LINE_AA)
    s.mix("#ffe0b8", cv2.GaussianBlur(light, (0, 0), 1.0) * 0.9 + cv2.GaussianBlur(light, (0, 0), 7) * 1.6)
    ink = np.zeros((H, W), np.uint8)                                                            # 광안대교
    line = lambda pts, w: cv2.polylines(ink, [np.round(np.array(pts, np.float32) * 16).astype(np.int32)], False, 255, w, cv2.LINE_AA, 4)
    deck, tops = lambda x: 540 - 0.012 * x, {330: 232, 1130: 330}
    span = lambda x: 470 + (x - 730) ** 2 / 160000 * (tops[330] - 470 + (tops[1130] - tops[330]) * (x - 330) / 800)
    left = lambda x: tops[330] + (deck(x) - 14 - tops[330]) * (1 - ((x + 60) / 390) ** 2)
    for g, a, b in ((left, -60, 330), (span, 330, 1130)):
        xs = np.linspace(a, b, 80)
        line([(x, g(x)) for x in xs], 4)
        for x in np.arange(a + 20, b, 27):
            line([(x, g(x)), (x, deck(x))], 1)
    for x, t in tops.items():
        for q in (-13, 13):
            line([(x + q * 1.35, 610), (x + q * 0.8, t - 8)], 7)
        for y in (t + 28, t + 128, t + 226):
            line([(x - 14, y), (x + 14, y)], 6)
    line([(0, deck(0)), (W, deck(W))], 9)
    glow = ink.astype(np.float32) / 255
    s.mix("#f3c6bd", cv2.GaussianBlur(glow, (0, 0), 9) * 0.5)
    s.mix("#f0dcdc", glow * 0.86)
    s.paper(wave(588, 0.0, 8, 700, 0.4), "#56558a", 140, rim="#c5bcd8", width=4, amp=0.7)
    s.paper(wave(664, 0.03, 13, 560, 2.2), "#454577", 150, rim="#b3abcf", width=4)
    for i in range(46):                                                                         # 물에 비친 불빛
        x, y, w = r.uniform(0, W), r.uniform(604, 760), r.uniform(20, 90)
        m = np.exp(-((X - x) / w) ** 4 - ((Y - y) / 2.0) ** 2)
        s.mix("#eebfae" if i % 3 else "#c9c4ec", m * r.uniform(0.2, 0.5))
    s.save("neon")
    f = Sheet("#33345c", 115, alpha=True)
    f.paper(title_sheet(3.4), "#34355d", 190, rim="#d9d1e6", tone=0.04, shade=0.28)
    f.save("neon-front", True)


def camellia(sheet, x, y, r, seed, turn=0.0):
    """동백꽃 한 송이."""
    ell = lambda cx, cy, a, b, t: [(cx + a * np.cos(q) * np.cos(t) - b * np.sin(q) * np.sin(t), cy + a * np.cos(q) * np.sin(t) + b * np.sin(q) * np.cos(t)) for q in np.linspace(0, 2 * np.pi, 48)]
    for k, (t, color) in enumerate(((2.5, "#5d7f74"), (0.5, "#4d6f69"), (4.0, "#6c8d7e"))):
        t += turn
        c = (x + r * 1.25 * np.cos(t), y + r * 1.25 * np.sin(t))
        n = [(c[0] + r * 0.72 * u * np.cos(t) - v * np.sin(t), c[1] + r * 0.72 * u * np.sin(t) + v * np.cos(t)) for u, v in [(u, r * 0.34 * (1 - u * u) ** 0.8 * z) for z in (1, -1) for u in (np.linspace(-1, 1, 24) if z > 0 else np.linspace(1, -1, 24))]]
        sheet.cut([n], color, seed + k, rim="#f4ecdc", width=2.5)
    petals = ("#c9695a", "#bf5d50", "#d07568", "#c46355", "#bb5a4e")
    for k, color in enumerate(petals):
        t = turn + k * 2 * np.pi / 5
        sheet.cut([ell(x + r * 0.5 * np.cos(t), y + r * 0.5 * np.sin(t), r * 0.56, r * 0.5, t)], color, seed + 10 + k, rim="#dd9a8c" if k else "#f4ecdc", width=1.6, shade=0.13)
    sheet.cut([ell(x, y, r * 0.25, r * 0.25, 0)], "#e9c98a", seed + 30, shade=0.12)


def poster():
    s = Sheet("#dfe6e0", 210)
    s.mix("#bfd0cf", 0.7 * np.clip(0.5 + cloud(212) - (Y - 300) / 1400, 0, 1))
    s.paper(np.minimum(X - 610 + 0.2 * (Y - 300), 1500 - X), "#8fb0b1", 220, tone=0.05)
    s.dots("#6f9799", np.clip((X - 700) / 1000, 0, 0.6) * np.clip(1 - Y / 640, 0, 1), 12)
    s.paper(disc(1085, 318, 232), "#f0d9b8", 230, amp=0.45, width=5)                             # 아침 해
    s.dots("#dcb98f", np.clip((disc(1085, 318, 232) > 6) * (Y - 230) / 440, 0, 0.6), 11)
    beam = np.clip(1 - np.abs(Y - 214 + 0.10 * (X - 570)) / (10 + 0.17 * np.maximum(X - 570, 0)), 0, 1) ** 0.6 * (X > 570) * np.clip(1 - (X - 570) / 760, 0, 1)
    s.mix("#fff6e2", beam * 0.55)
    x = 548                                                                                     # 등대
    s.cut([[(x - 46, 600), (x - 28, 244), (x + 28, 244), (x + 46, 600)]], "#f3ede0", 240, rim="#fffaf0")
    for a, b in ((300, 356), (420, 482)):
        w = lambda y: 28 + 18 * (y - 244) / 356
        s.cut([[(x - w(a), a), (x + w(a), a), (x + w(b), b), (x - w(b), b)]], "#c66a59", 241 + a, shade=0)
    s.cut([[(x - 40, 246), (x - 40, 234), (x + 40, 234), (x + 40, 246)]], "#3f626a", 250)
    s.cut([[(x - 20, 234), (x - 20, 194), (x + 20, 194), (x + 20, 234)]], "#f6dfae", 251, shade=0)
    s.cut([[(x - 28, 196), (x, 160), (x + 28, 196)]], "#c66a59", 252, shade=0.1)
    s.paper(np.minimum(wave(566, 0.0, 6, 700, 0) + 34 * np.exp(-((X - 530) / 190) ** 4), 900 - Y), "#5d8187", 260, width=4, amp=0.8)
    s.paper(wave(604, -0.02, 15, 520, 0.8), "#79a0a3", 270)
    s.paper(wave(680, 0.03, 15, 470, 2.4), "#5b858b", 280)
    s.cut([gull(716, 118, 0.9), gull(794, 172, 0.62)], "#5d8187", 290, shade=0)
    s.save("poster")
    f = Sheet("#f4eee1", 215, alpha=True)
    f.paper(title_sheet(5.0), "#f3ecde", 295, rim="#fffcf5", tone=0.03, shade=0.24)
    camellia(f, 862, 764, 42, 300, 0.3)
    camellia(f, 946, 800, 29, 340, 1.4)
    f.save("poster-front", True)


if __name__ == "__main__":
    for name in sys.argv[1:] or ("film", "neon", "poster"):
        globals()[name]()
