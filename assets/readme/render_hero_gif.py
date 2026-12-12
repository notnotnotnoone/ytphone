"""Render hero.gif from Pillow (no rsvg, no screen takeover, no network).

Follows references/motion-production.md: calm ease-out entry, settled
hold with pixel-identical frames, short exit returning to first frame.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, DUR = 960, 300, 12, 4.8
N = int(W * 0 + FPS * DUR)  # 57 -> use 58 frames for clean loop math
N = 58
BG = (11, 13, 18)
FG = (244, 242, 237)
MUT = (164, 164, 162)
DIM = (69, 72, 80)
MINT = (0, 255, 163)
VIOLET = (124, 92, 255)
PINK = (255, 61, 129)
AMBER = (255, 176, 32)

PHASES = [
    ("FETCH", MINT, (60, 200)),
    ("DOWNLOAD", VIOLET, (250, 200)),
    ("PACK", PINK, (480, 200)),
    ("SERVE", AMBER, (650, 200)),
]
# reveal windows from hero-motion.json
WINDOWS = [(0.3, 0.9), (0.9, 1.5), (1.5, 2.1), (2.1, 2.7)]
EXIT = (4.1, 4.7)
QR_WINDOW = (2.7, 3.4)
HOLD = (3.4, 4.1)


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def alpha_at(t, start, end):
    if t < start:
        return 0.0
    if t >= HOLD[0] and t < HOLD[1]:
        return 1.0
    if t >= EXIT[0]:
        # exit back to first frame (all dim) for clean loop
        k = (t - EXIT[0]) / (EXIT[1] - EXIT[0])
        return 1.0 - ease(k)
    if t >= end:
        return 1.0
    return ease((t - start) / (end - start))


def blend(c1, c2, a):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * a) for i in range(3))


try:
    F_BIG = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 64)
    F_MED = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 26)
    F_MONO = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 20)
    F_SMALL = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 18)
except OSError:
    F_BIG = F_MED = F_MONO = F_SMALL = ImageFont.load_default()

out = Path(__file__).parent / "hero.gif"
frames = []
for i in range(N):
    t = i / FPS
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((48, 30), "ytphone", font=F_BIG, fill=FG)
    d.text((48, 105), "YouTube -> your phone, over Wi-Fi.", font=F_MED, fill=FG)
    d.text((48, 136), "No cables, no cloud, no app.", font=F_SMALL, fill=MUT)
    # phases
    for idx, (name, col, (x, y)) in enumerate(PHASES):
        a = alpha_at(t, *WINDOWS[idx])
        dot = blend(DIM, col, a)
        txt = blend(DIM, FG, a)
        d.ellipse([x, y, x + 18, y + 18], fill=dot)
        d.text((x + 26, y - 4), name, font=F_MONO, fill=txt)
        if idx < 3:
            d.text((x + 26 + len(name) * 12 + 8, y - 4), "-> ", font=F_MONO, fill=DIM)
    # QR grid fades in (deterministic pattern, not a real code)
    qa = alpha_at(t, *QR_WINDOW)
    if qa > 0:
        gx, gy, cell = 800, 60, 14
        pattern = [
            "10110101",
            "01101010",
            "11010101",
            "00101101",
            "10101011",
            "01011100",
            "11100011",
            "00011110",
        ]
        cols = [MINT, VIOLET, PINK, FG]
        for r, row in enumerate(pattern):
            for c, bit in enumerate(row):
                if bit == "1":
                    col = blend(BG, cols[(r + c) % 4], qa)
                    d.rectangle([gx + c * cell, gy + r * cell, gx + c * cell + cell - 2, gy + r * cell + cell - 2], fill=col)
        d.text((gx - 10, gy + 8 * cell + 10), "SCAN", font=F_MONO, fill=blend(DIM, FG, qa))
    # settled hold must be pixel-identical: freeze t in hold window
    frames.append(img)

# enforce pixel-identical hold: copy one hold frame over the whole hold range
hold_frame = frames[int(HOLD[0] * FPS)].copy()
for i in range(N):
    t = i / FPS
    if HOLD[0] <= t < HOLD[1]:
        frames[i] = hold_frame.copy()

frames[0].save(
    out, save_all=True, append_images=frames[1:],
    duration=int(1000 / FPS), loop=0, optimize=True, colors=192, dither=Image.Dither.NONE,
)
print(f"wrote {out} {out.stat().st_size/1024/1024:.2f}MB {N} frames {W}x{H} @ {FPS}fps")
# loop check: first vs last must be close (exit returns to start)
import math
a = frames[0].convert("L")
b = frames[-1].convert("L")
diff = sum(abs(x - y) for x, y in zip(a.tobytes(), b.tobytes())) / (W * H)
print(f"loop seam mean-gray diff: {diff:.2f} (want small; exit returns to dim start)")
