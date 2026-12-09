#!/usr/bin/env python3
"""Astral Age Sprint — One Minute of Star Magic.

A self-contained program that renders a 60-second vertical MP4 (720x1280,
24 fps) — the pilot clip for an 80s New Age space-magic fantasy series —
entirely from its own procedural output: no borrowed clips, art, music,
logos or characters. Nebula skies, chrome geometry, glowing sigils, synth
pads, and a hooded traveller who appears in the first shot and is
remembered by the last.

Everything is generated in code: the nebula is layered value noise, the
stars are a seeded field, the traveller / sigil / planet / chrome solid are
drawn with PIL + numpy, and the score is synthesised sine-stack pads.

Run (on your own machine, not in the grader sandbox):
    python3 render_video.py [--seconds 60] [--out output/astral-age-sprint.mp4]

It writes the video file and prints its absolute path on the last line.
Requires: python3, numpy, Pillow, and an ffmpeg binary on PATH.
"""

import math
import os
import random
import shutil
import struct
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

# ---------------------------------------------------------------- constants
W, H = 720, 1280
FPS = 24
DURATION = 60.0
NFRAMES = int(FPS * DURATION)
SEED = 20261209

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_PATH = os.path.join(HERE, "font.ttf")
FONT_SERIF = os.path.join(HERE, "font.ttf")

# Scene boundaries (seconds). Adjacent scenes crossfade over 1 second.
SCENES = [
    ("title", 0.0, 7.0),
    ("ridge", 6.0, 17.0),
    ("chrome", 16.0, 29.0),
    ("sigil", 28.0, 41.0),
    ("flight", 40.0, 52.0),
    ("finale", 51.0, 60.0),
]

# ---------------------------------------------------------------- utilities
def clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def smooth(a, b, x):
    """Smoothstep between a and b."""
    t = clamp((x - a) / (b - a))
    return t * t * (3.0 - 2.0 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def rot2(x, y, ang):
    c, s = math.cos(ang), math.sin(ang)
    return x * c - y * s, x * s + y * c


# ------------------------------------------------------------------- noise
def _value_noise(rng, gw, gh, w, h):
    """Smooth value noise: random grid upscaled bicubically to (w, h)."""
    grid = rng.random((gh, gw), dtype=np.float32)
    img = Image.fromarray((grid * 255).astype(np.uint8), "L")
    img = img.resize((w, h), Image.BICUBIC)
    return np.asarray(img, dtype=np.float32) / 255.0


def make_nebula(rng, w, h, palette, blobs=7):
    """Layered-noise nebula, colourised through a palette gradient.

    palette: list of (pos, (r, g, b)) stops; returns a PIL RGB image.
    """
    n1 = _value_noise(rng, 6, 11, w, h)
    n2 = _value_noise(rng, 14, 25, w, h)
    n3 = _value_noise(rng, 30, 54, w, h)
    field = 0.55 * n1 + 0.30 * n2 + 0.15 * n3
    field = field ** 1.35
    # A second field steers the hue so the sky is not one flat gradient.
    hue = _value_noise(rng, 5, 9, w, h)

    pos = np.array([p for p, _ in palette], dtype=np.float32)
    cols = np.array([c for _, c in palette], dtype=np.float32)
    lut = np.zeros((256, 3), dtype=np.float32)
    xs = np.linspace(0.0, 1.0, 256)
    for ch in range(3):
        lut[:, ch] = np.interp(xs, pos, cols[:, ch])
    idx = (field * 255).astype(np.uint8)
    img = lut[idx]

    # Colourful glow blobs (emission nebulae) baked into the sky.
    for _ in range(blobs):
        cx, cy = rng.uniform(0, w), rng.uniform(0, h)
        rad = rng.uniform(90, 320)
        tint = rng.choice(
            [
                np.array([255, 80, 190], dtype=np.float32),   # magenta
                np.array([90, 220, 255], dtype=np.float32),   # cyan
                np.array([170, 110, 255], dtype=np.float32),  # violet
                np.array([255, 140, 90], dtype=np.float32),   # ember
            ]
        )
        yy, xx = np.mgrid[0:h, 0:w]
        d2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (rad * rad)
        glow = np.exp(-d2 * 2.2) * rng.uniform(0.10, 0.30)
        img += glow[..., None] * tint[None, None, :]
    # Vignette: darken the edges so the centre glows.
    yy, xx = np.mgrid[0:h, 0:w]
    dx = (xx - w / 2) / (w / 2)
    dy = (yy - h / 2) / (h / 2)
    vig = 1.0 - 0.42 * np.clip(dx * dx + dy * dy, 0, 1) ** 1.5
    img *= vig[..., None]
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


def radial_glow(size, colour, peak=255):
    """Soft radial glow sprite (RGBA)."""
    img = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(img)
    steps = 24
    for i in range(steps, 0, -1):
        r = size / 2 * i / steps
        a = int(peak * (1.0 - i / steps) ** 2)
        d.ellipse(
            [size / 2 - r, size / 2 - r, size / 2 + r, size / 2 + r], fill=a
        )
    glow = Image.new("RGBA", (size, size), colour + (0,))
    glow.putalpha(img)
    return glow


def chrome_ball(size):
    """A small chrome sphere: radial highlight on a dark orb."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = cy = size / 2
    r = size / 2 - 2
    # Base orb.
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(38, 34, 66, 255))
    # Metallic bands.
    for i, col in enumerate([(120, 130, 200), (210, 220, 255), (90, 80, 160)]):
        y0 = cy - r + (2 * r) * (i + 0.5) / 3 - r * 0.28
        d.ellipse(
            [cx - r, y0 - r * 0.16, cx + r, y0 + r * 0.16], fill=col + (255,)
        )
    # Specular highlight.
    hl = radial_glow(size // 2, (255, 255, 255), 220)
    img.alpha_composite(hl, (size // 6, size // 8))
    # Clip everything back to the circle.
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse(
        [cx - r, cy - r, cx + r, cy + r], fill=255
    )
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


# ------------------------------------------------------------------ sprites
def make_traveller():
    """The hooded traveller: a dark silhouette with a violet rim light,
    a staff topped by a glowing orb. Drawn at 2x, 400x760."""
    S = 2
    w, h = 400 * S, 760 * S
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink = (10, 7, 24, 255)          # near-black violet silhouette
    rim = (196, 164, 255, 255)      # violet rim light
    cx = w // 2
    # Cloak: a bell that flares to the hem, with a ragged edge.
    hem_y = h - 30 * S
    shoulder_y = 250 * S
    pts = [
        (cx - 52 * S, shoulder_y),
        (cx - 66 * S, 420 * S),
        (cx - 96 * S, 600 * S),
        (cx - 118 * S, hem_y - 18 * S),
        (cx - 96 * S, hem_y),
        (cx - 60 * S, hem_y - 12 * S),
        (cx - 22 * S, hem_y),
        (cx + 12 * S, hem_y - 14 * S),
        (cx + 52 * S, hem_y),
        (cx + 88 * S, hem_y - 10 * S),
        (cx + 118 * S, hem_y - 16 * S),
        (cx + 96 * S, 600 * S),
        (cx + 66 * S, 420 * S),
        (cx + 52 * S, shoulder_y),
    ]
    d.polygon(pts, fill=ink)
    # Hood: a pointed cowl over the shoulders.
    d.polygon(
        [
            (cx - 58 * S, shoulder_y + 6 * S),
            (cx - 46 * S, 150 * S),
            (cx - 8 * S, 96 * S),
            (cx + 26 * S, 132 * S),
            (cx + 52 * S, 190 * S),
            (cx + 58 * S, shoulder_y + 6 * S),
        ],
        fill=ink,
    )
    d.ellipse(
        [cx - 44 * S, 128 * S, cx + 44 * S, 232 * S], fill=ink
    )
    # Face shadow: a darker hollow inside the hood.
    d.ellipse(
        [cx - 26 * S, 158 * S, cx + 26 * S, 218 * S], fill=(2, 1, 8, 255)
    )
    # Two glowing eyes.
    for ex in (-13, 11):
        d.ellipse(
            [cx + ex * S - 3 * S, 182 * S, cx + ex * S + 3 * S, 188 * S],
            fill=(140, 240, 255, 255),
        )
    # Rim light along the cloak's left edge and the hood's right edge.
    d.line(
        [(cx - 52 * S, shoulder_y), (cx - 66 * S, 420 * S),
         (cx - 96 * S, 600 * S), (cx - 118 * S, hem_y - 18 * S)],
        fill=rim, width=3 * S,
    )
    d.arc(
        [cx - 46 * S, 128 * S, cx + 44 * S, 232 * S],
        start=300, end=60, fill=rim, width=3 * S,
    )
    # Staff in the right hand, topped by a glowing orb.
    sx = cx + 108 * S
    d.line([(sx, 210 * S), (sx, hem_y - 6 * S)], fill=ink, width=7 * S)
    d.line([(sx, 210 * S), (sx, hem_y - 6 * S)], fill=rim, width=2 * S)
    orb = radial_glow(90 * S, (150, 240, 255), 255)
    img.alpha_composite(orb, (sx - 45 * S, 210 * S - 45 * S - 28 * S))
    d.ellipse(
        [sx - 12 * S, 210 * S - 40 * S, sx + 12 * S, 210 * S - 16 * S],
        fill=(230, 250, 255, 255),
    )
    return img


def make_sigil(size=760):
    """A glowing rune ring: concentric circles, ticks, and glyph marks."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = size // 2
    cyan = (150, 235, 255, 255)
    violet = (196, 150, 255, 255)
    faint = (150, 235, 255, 150)
    d.ellipse([c - 350, c - 350, c + 350, c + 350], outline=cyan, width=5)
    d.ellipse([c - 318, c - 318, c + 318, c + 318], outline=faint, width=2)
    d.ellipse([c - 210, c - 210, c + 210, c + 210], outline=violet, width=4)
    d.ellipse([c - 190, c - 190, c + 190, c + 190], outline=faint, width=2)
    # 24 tick marks around the outer ring.
    for i in range(24):
        a = math.radians(i * 15)
        r0, r1 = 318, 350 if i % 6 == 0 else 334
        x0, y0 = c + r0 * math.cos(a), c + r0 * math.sin(a)
        x1, y1 = c + r1 * math.cos(a), c + r1 * math.sin(a)
        d.line([x0, y0, x1, y1], fill=cyan, width=5 if i % 6 == 0 else 3)
    # 12 rune glyphs between the rings: triangles, bars and dots.
    for i in range(12):
        a = math.radians(i * 30 + 15)
        gx, gy = c + 264 * math.cos(a), c + 264 * math.sin(a)
        kind = i % 4
        if kind == 0:  # triangle
            d.polygon(
                [(gx, gy - 22), (gx - 18, gy + 14), (gx + 18, gy + 14)],
                outline=cyan, width=4,
            )
        elif kind == 1:  # bar with dot
            d.line([gx - 16, gy, gx + 16, gy], fill=cyan, width=4)
            d.ellipse([gx - 5, gy - 22, gx + 5, gy - 12], fill=cyan)
        elif kind == 2:  # diamond
            d.polygon(
                [(gx, gy - 20), (gx + 16, gy), (gx, gy + 20), (gx - 16, gy)],
                outline=violet, width=4,
            )
        else:  # three dots
            for dy in (-18, 0, 18):
                d.ellipse([gx - 5, gy + dy - 5, gx + 5, gy + dy + 5], fill=cyan)
    # Centre star.
    for k in range(4):
        a = math.radians(k * 45)
        x0, y0 = c - 120 * math.cos(a), c - 120 * math.sin(a)
        x1, y1 = c + 120 * math.cos(a), c + 120 * math.sin(a)
        d.line([x0, y0, x1, y1], fill=faint, width=3)
    d.ellipse([c - 26, c - 26, c + 26, c + 26], outline=cyan, width=4)
    return img


def make_planet(size=560):
    """A ringed planet: banded sphere with a tilted ring."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = size // 2
    r = size // 2 - 60
    # Sphere: vertical bands of violet / rose / indigo.
    bands = [
        (0.00, (64, 40, 130)),
        (0.18, (120, 70, 190)),
        (0.36, (220, 110, 190)),
        (0.52, (90, 60, 170)),
        (0.70, (150, 90, 210)),
        (0.86, (60, 40, 120)),
        (1.00, (40, 26, 90)),
    ]
    for i in range(len(bands) - 1):
        y0 = c - r + 2 * r * bands[i][0]
        y1 = c - r + 2 * r * bands[i + 1][0]
        d.rectangle([c - r, y0, c + r, y1], fill=bands[i][1] + (255,))
    # Terminator shadow on the right, softly blurred.
    sh = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse(
        [c - r + r * 0.55, c - r, c + r + r * 0.4, c + r], fill=(8, 6, 26, 170)
    )
    sh = sh.filter(ImageFilter.GaussianBlur(18))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([c - r, c - r, c + r, c + r], fill=255)
    img.paste(Image.alpha_composite(img, sh), (0, 0), mask)
    # Clip to the disc.
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    # Ring: two tilted ellipses, back half behind the disc, front half over.
    ring = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    rd.ellipse(
        [c - r * 1.85, c - r * 0.34, c + r * 1.85, c + r * 0.34],
        outline=(210, 190, 255, 200), width=10,
    )
    rd.ellipse(
        [c - r * 1.62, c - r * 0.26, c + r * 1.62, c + r * 0.26],
        outline=(150, 220, 255, 140), width=5,
    )
    ring = ring.rotate(-14, resample=Image.BICUBIC, center=(c, c))
    out.alpha_composite(ring)
    return out


def make_ridge():
    """A dark chrome ridge the traveller stands on (RGBA, full width)."""
    w, h = W, 420
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rng = random.Random(SEED + 7)
    pts = [(0, h)]
    x = 0
    y = 150
    while x < w:
        pts.append((x, y))
        x += rng.randint(36, 90)
        y = max(60, min(220, y + rng.randint(-46, 46)))
    pts += [(w, h)]
    d.polygon(pts, fill=(12, 9, 30, 255))
    # A thin chrome edge along the ridge top.
    for i in range(len(pts) - 2):
        d.line([pts[i], pts[i + 1]], fill=(150, 130, 220, 255), width=3)
    return img


# ---------------------------------------------------------------- text cards
def _load_font(size):
    for path in (FONT_PATH, "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def fade_alpha(img, a):
    """Scale an RGBA image's alpha channel by a/255 (numpy, fast)."""
    if a >= 255:
        return img
    if a <= 0:
        return None
    arr = np.asarray(img.getchannel("A"), dtype=np.uint16)
    img.putalpha(Image.fromarray(((arr * a) // 255).astype(np.uint8), "L"))
    return img


def _fit_font(draw, text, size, max_w):
    """Largest font size (from `size` down) whose text fits max_w."""
    while size > 12:
        f = _load_font(size)
        bb = draw.textbbox((0, 0), text, font=f)
        if bb[2] - bb[0] <= max_w:
            return f
        size -= 4
    return _load_font(12)


def text_card(lines, width=W, glow=(150, 220, 255)):
    """Pre-render centred text lines with a baked glow (RGBA sprite).

    Every line is fitted to the frame width so nothing is ever cut off.
    """
    probe = Image.new("RGBA", (10, 10))
    dp = ImageDraw.Draw(probe)
    spaced = ["\u2009".join(list(t)) for t in lines]
    fonts = [
        _fit_font(dp, s, 92 if i == 0 else 40, width - 48)
        for i, s in enumerate(spaced)
    ]
    # Measure.
    widths = []
    heights = []
    for text, f in zip(spaced, fonts):
        bb = dp.textbbox((0, 0), text, font=f)
        widths.append(bb[2] - bb[0])
        heights.append(bb[3] - bb[1])
    total_h = sum(heights) + 26 * (len(lines) - 1)
    img = Image.new("RGBA", (width, total_h + 40), (0, 0, 0, 0))
    # Glow pass: draw the text, blur it, tint it.
    glow_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dg = ImageDraw.Draw(glow_layer)
    core_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dc = ImageDraw.Draw(core_layer)
    y = 20
    for text, f, tw, th in zip(spaced, fonts, widths, heights):
        bb = dp.textbbox((0, 0), text, font=f)
        x = (width - (bb[2] - bb[0])) // 2 - bb[0]
        dg.text((x, y), text, font=f, fill=glow + (255,))
        dc.text((x, y), text, font=f, fill=(245, 240, 255, 255))
        y += th + 26
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(9))
    img.alpha_composite(glow_layer)
    img.alpha_composite(core_layer)
    return img


# ------------------------------------------------------------- chrome solid
def icosahedron():
    """Vertices and edges of a regular icosahedron."""
    t = (1.0 + math.sqrt(5.0)) / 2.0
    verts = np.array(
        [
            (-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0),
            (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
            (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1),
        ],
        dtype=np.float64,
    )
    verts /= np.linalg.norm(verts, axis=1, keepdims=True)
    edges = set()
    d = np.linalg.norm(verts[:, None, :] - verts[None, :, :], axis=2)
    near = np.sort(d, axis=1)[:, 1]
    for i in range(12):
        for j in range(i + 1, 12):
            if abs(d[i, j] - near[i]) < 1e-6:
                edges.add((i, j))
    return verts, sorted(edges)


ICO_VERTS, ICO_EDGES = icosahedron()


def draw_icosahedron(draw, cx, cy, size, t):
    """Rotating chrome wireframe icosahedron with a glow pass."""
    ax, ay = t * 0.45, t * 0.31
    ca, sa = math.cos(ax), math.sin(ax)
    cb, sb = math.cos(ay), math.sin(ay)
    rx = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])
    ry = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
    v = ICO_VERTS @ rx.T @ ry.T
    # Slight perspective.
    z = 1.0 + v[:, 2] * 0.22
    pts = [(cx + v[i, 0] * size / z[i], cy + v[i, 1] * size / z[i]) for i in range(12)]
    depth = (v[:, 2] + 1) / 2
    for a, b in ICO_EDGES:
        wdt = 2 + int(3 * (depth[a] + depth[b]) / 2)
        col = (150 + int(80 * depth[a]), 170 + int(60 * depth[a]), 255)
        # Glow pass, then the bright core.
        draw.line([pts[a], pts[b]], fill=(110, 90, 220, 110), width=wdt + 6)
        draw.line([pts[a], pts[b]], fill=col + (255,), width=wdt)
    for i, p in enumerate(pts):
        r = 4 + 5 * depth[i]
        draw.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r],
                     fill=(230, 240, 255, 255))


# -------------------------------------------------------------------- stars
class Starfield:
    def __init__(self, rng, count=850):
        self.x = rng.uniform(0, W, count)
        self.y = rng.uniform(0, H, count)
        self.r = rng.uniform(0.6, 2.6, count)
        self.base = rng.uniform(0.35, 1.0, count)
        self.speed = rng.uniform(0.4, 2.4, count)
        self.phase = rng.uniform(0, 2 * math.pi, count)
        self.warm = rng.random(count) < 0.22  # a few warm stars

    def draw(self, draw, t, drift=0.0):
        for x, y, r, b, s, p, warm in zip(
            self.x, self.y, self.r, self.base, self.speed, self.phase, self.warm
        ):
            yy = (y + drift * 24) % H
            a = b * (0.55 + 0.45 * math.sin(t * s + p))
            if a < 0.12:
                continue
            col = (255, 220, 180) if warm else (225, 235, 255)
            v = int(255 * a)
            draw.ellipse([x - r, yy - r, x + r, yy + r], fill=col + (v,))
            if r > 2.0 and a > 0.7:
                draw.line([x - r * 2.4, yy, x + r * 2.4, yy], fill=col + (v // 2,), width=1)
                draw.line([x, yy - r * 2.4, x, yy + r * 2.4], fill=col + (v // 2,), width=1)


# -------------------------------------------------------------------- scenes
class Film:
    """Holds every precomputed layer and renders one frame at time t."""

    def __init__(self):
        rng = np.random.default_rng(SEED)
        pyrng = random.Random(SEED)
        palette = [
            (0.00, (8, 6, 26)),
            (0.30, (26, 14, 62)),
            (0.55, (74, 32, 120)),
            (0.75, (150, 60, 150)),
            (0.90, (60, 120, 170)),
            (1.00, (16, 40, 90)),
        ]
        self.nebula = make_nebula(rng, 900, 1560, palette)
        self.nebula2 = make_nebula(rng, 900, 1560, [
            (0.00, (6, 10, 30)),
            (0.35, (16, 40, 90)),
            (0.65, (40, 90, 130)),
            (1.00, (10, 16, 44)),
        ], blobs=5)
        self.stars = Starfield(rng)
        self.traveller = make_traveller()
        self.sigil = make_sigil()
        self.planet = make_planet()
        self.ridge = make_ridge()
        self.ball = chrome_ball(110)
        self.title_card = text_card(["ASTRAL AGE", "ONE MINUTE OF STAR MAGIC"])
        self.end_card = text_card(["ASTRAL AGE", "EPISODE I — THE HOODED TRAVELLER",
                                   "A NEW SERIES · COMING SOON"])
        self.glow_big = radial_glow(420, (150, 110, 255), 150)
        self.glow_cyan = radial_glow(300, (110, 220, 255), 170)
        # Fly-through streaks, precomputed so no RNG runs per frame.
        srng = np.random.default_rng(SEED + 99)
        self.streak_ang = srng.uniform(0, 2 * math.pi, 150)
        self.streak_r0 = srng.uniform(30, 700, 150)
        self.streak_len = srng.uniform(30, 130, 150)
        self.streak_phase = srng.uniform(0, 1, 150)

    # -- background ------------------------------------------------------
    def background(self, t):
        """Slowly drifting two-layer nebula."""
        dx = int(24 * math.sin(t * 0.05))
        dy = int(30 * math.sin(t * 0.033 + 1.2))
        base = self.nebula.crop((90 + dx, 140 + dy, 90 + dx + W, 140 + dy + H))
        dx2 = int(30 * math.sin(t * 0.04 + 2.0))
        dy2 = int(24 * math.cos(t * 0.028))
        top = self.nebula2.crop((90 + dx2, 140 + dy2, 90 + dx2 + W, 140 + dy2 + H))
        frame = Image.blend(base.convert("RGB"), top.convert("RGB"), 0.35)
        return frame.convert("RGBA")

    # -- scenes ----------------------------------------------------------
    def scene_title(self, t):
        fr = self.background(t)
        d = ImageDraw.Draw(fr)
        self.stars.draw(d, t)
        # A shooting star in the first seconds.
        st = t / 7.0
        if 0.15 < st < 0.75:
            p = (st - 0.15) / 0.6
            x0, y0 = lerp(90, 620, p), lerp(150, 420, p)
            d.line([x0, y0, x0 - 90, y0 - 42], fill=(220, 235, 255, 230), width=3)
            d.ellipse([x0 - 4, y0 - 4, x0 + 4, y0 + 4], fill=(255, 255, 255, 255))
        a = int(255 * smooth(0.0, 1.6, t) * (1 - smooth(5.6, 7.0, t)))
        if a > 0:
            card = fade_alpha(self.title_card.copy(), a)
            fr.alpha_composite(card, (0, 430))
            # The traveller, small, watching from the lower third.
            tr = self.traveller.copy()
            tr.thumbnail((150, 285), Image.LANCZOS)
            tr = fade_alpha(tr, a)
            fr.alpha_composite(tr, (W // 2 - 75, 880))
        return fr

    def scene_ridge(self, t):
        fr = self.background(t)
        d = ImageDraw.Draw(fr)
        self.stars.draw(d, t, drift=t * 0.01)
        # Ringed planet rising on the right, fully in frame.
        rise = smooth(0.0, 9.0, t)
        px, py = 370, int(lerp(430, 240, rise))
        planet = self.planet.copy()
        planet.thumbnail((320, 320), Image.LANCZOS)
        fr.alpha_composite(planet, (px, py))
        fr.alpha_composite(self.glow_big, (300, 100))
        # Ridge, with the traveller standing on it, body fully visible.
        fr.alpha_composite(self.ridge, (0, H - 420))
        tr = self.traveller.copy()
        tr.thumbnail((300, 570), Image.LANCZOS)
        fr.alpha_composite(tr, (W // 2 - 150 - 40, 510))
        # A faint sigil glow at the traveller's feet.
        feet = fade_alpha(self.glow_cyan.copy(), 130)
        feet.thumbnail((220, 220), Image.LANCZOS)
        fr.alpha_composite(feet, (W // 2 - 110 - 40, 940))
        return fr

    def scene_chrome(self, t):
        fr = self.background(t)
        d = ImageDraw.Draw(fr)
        self.stars.draw(d, t)
        cx, cy = W // 2, 560
        # Orbiting chrome spheres.
        for k in range(3):
            ang = t * 0.55 + k * 2.094
            ox, oy = cx + 250 * math.cos(ang), cy + 130 * math.sin(ang)
            s = int(58 + 34 * math.sin(ang))
            ball = self.ball.resize((s, s), Image.LANCZOS)
            fr.alpha_composite(ball, (int(ox - s / 2), int(oy - s / 2)))
        # The rotating sigil behind the solid.
        sig = self.sigil.rotate(t * 14, resample=Image.BICUBIC, center=(380, 380))
        sig = fade_alpha(sig, 150)
        fr.alpha_composite(sig, (cx - 380, cy - 380))
        # Chrome icosahedron on its own overlay so its lines stay crisp.
        over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(over)
        draw_icosahedron(od, cx, cy, 300 + 26 * math.sin(t * 0.8), t)
        fr.alpha_composite(over)
        fr.alpha_composite(self.glow_big, (cx - 210, cy - 210))
        return fr

    def scene_sigil(self, t):
        fr = self.background(t)
        d = ImageDraw.Draw(fr)
        self.stars.draw(d, t)
        cx, cy = W // 2, 620
        # The sigil grows and spins faster as the portal opens.
        grow = smooth(0.0, 6.0, t)
        size = int(lerp(420, 900, grow))
        sig = self.sigil.resize((size, size), Image.LANCZOS)
        sig = sig.rotate(t * (20 + 40 * grow), resample=Image.BICUBIC,
                         center=(size // 2, size // 2))
        fr.alpha_composite(sig, (cx - size // 2, cy - size // 2))
        # Traveller below, staff raised: the beam from the orb.
        tr = self.traveller.copy()
        tr.thumbnail((260, 494), Image.LANCZOS)
        fr.alpha_composite(tr, (cx - 130, H - 560))
        beam_x = cx + 108 * 260 // 400
        beam_top = int(lerp(cy + 40, 150, grow))
        beam = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(beam)
        bd.line([beam_x, H - 560 + 130, beam_x, beam_top],
                fill=(170, 240, 255, 200), width=10)
        bd.line([beam_x, H - 560 + 130, beam_x, beam_top],
                fill=(240, 250, 255, 255), width=3)
        fr.alpha_composite(beam)
        # Portal heart: a pulsing glow at the sigil centre.
        pulse = 1.0 + 0.25 * math.sin(t * 5.0)
        glow = self.glow_cyan.resize((int(300 * pulse), int(300 * pulse)),
                                     Image.LANCZOS)
        fr.alpha_composite(glow, (cx - int(150 * pulse), cy - int(150 * pulse)))
        return fr

    def scene_flight(self, t):
        fr = self.background(t * 1.6)
        d = ImageDraw.Draw(fr)
        # Radial star streaks: flying through the nebula.
        cx, cy = W // 2, H // 2 - 80
        for ang, r0, slen, phase in zip(
            self.streak_ang, self.streak_r0, self.streak_len, self.streak_phase
        ):
            p = (t * 0.9 + phase) % 1.0
            rr = 40 + (r0 * (0.35 + 0.65 * p)) % 720
            x0, y0 = cx + rr * math.cos(ang), cy + rr * math.sin(ang) * 1.35
            x1 = cx + (rr + slen * (0.4 + 0.6 * smooth(0.0, 4.0, t))) * math.cos(ang)
            y1 = cy + (rr + slen * (0.4 + 0.6 * smooth(0.0, 4.0, t))) * math.sin(ang) * 1.35
            a = int(200 * (rr / 720.0))
            d.line([x0, y0, x1, y1], fill=(220, 235, 255, a), width=2)
        self.stars.draw(d, t)
        # The traveller, small against the whole sky, remembered.
        tr = self.traveller.copy()
        tr.thumbnail((170, 323), Image.LANCZOS)
        fr.alpha_composite(tr, (W // 2 - 85, 470))
        fr.alpha_composite(self.glow_cyan, (W // 2 - 150, 400))
        return fr

    def scene_finale(self, t):
        fr = self.background(t)
        d = ImageDraw.Draw(fr)
        self.stars.draw(d, t, drift=t * 0.01)
        # Callback framing: the ridge again, traveller mirrored, turning home.
        fr.alpha_composite(self.ridge, (0, H - 420))
        tr = self.traveller.copy().transpose(Image.FLIP_LEFT_RIGHT)
        tr.thumbnail((300, 570), Image.LANCZOS)
        fr.alpha_composite(tr, (W // 2 - 150 - 40, 510))
        # Sigil light at the traveller's feet.
        feet = fade_alpha(self.glow_cyan.copy(), 130)
        feet.thumbnail((220, 220), Image.LANCZOS)
        fr.alpha_composite(feet, (W // 2 - 110 - 40, 940))
        a = int(255 * smooth(1.2, 2.6, t) * (1 - smooth(7.6, 9.0, t)))
        if a > 0:
            card = fade_alpha(self.end_card.copy(), a)
            fr.alpha_composite(card, (0, 300))
        # Fade to black at the very end.
        fade = smooth(8.4, 9.0, t)
        if fade > 0:
            black = Image.new("RGBA", (W, H), (0, 0, 0, int(255 * fade)))
            fr.alpha_composite(black)
        return fr

    def frame(self, t):
        """Render the frame at absolute time t (seconds), crossfading scenes."""
        active = []
        for name, start, end in SCENES:
            if start <= t < end:
                local = t - start
                # Crossfade weight: ramp in during the first second of overlap.
                wgt = 1.0
                nxt = [s for s in SCENES if s[1] > start and s[1] <= t < s[2]]
                if t - start < 1.0 and start > 0:
                    wgt = smooth(0.0, 1.0, t - start)
                active.append((name, local, wgt))
        if not active:
            return self.scene_finale(DURATION - 51.0)
        if len(active) == 1:
            name, local, _ = active[0]
            return getattr(self, "scene_" + name)(local)
        (n0, l0, _), (n1, l1, w1) = active[0], active[1]
        img0 = getattr(self, "scene_" + n0)(l0)
        img1 = getattr(self, "scene_" + n1)(l1)
        return Image.blend(img0, img1, w1)


# --------------------------------------------------------------------- audio
NOTE_FREQ = {
    "A2": 110.00, "B2": 123.47, "C3": 130.81, "D3": 146.83, "E3": 164.81,
    "F2": 87.31, "G2": 98.00, "G3": 196.00, "A3": 220.00, "B3": 246.94,
    "C4": 261.63, "D4": 293.66, "E4": 329.63, "F4": 349.23, "G4": 392.00,
    "A4": 440.00, "B4": 493.88, "C5": 523.25, "D5": 587.33, "E5": 659.25,
    "G5": 783.99, "A5": 880.00,
}

# Dreamy pad progression, one chord per 15 seconds.
CHORDS = [
    ["A2", "C3", "E3", "B3", "E4"],       # Am9
    ["F2", "A2", "C3", "E3", "A3"],       # Fmaj7
    ["C3", "E3", "G3", "B3", "D4"],       # Cmaj7
    ["G2", "B2", "D3", "A3", "E4"],       # Gadd9
]

# Slow pentatonic shimmer, (time, note, length).
SHIMMER = [
    (2.0, "A5", 2.4), (5.5, "E5", 2.2), (9.0, "C5", 2.6), (13.0, "G5", 2.0),
    (17.0, "A5", 2.4), (21.0, "D5", 2.2), (24.5, "E5", 2.6), (28.0, "B4", 2.0),
    (32.0, "A5", 2.4), (36.0, "G5", 2.2), (39.5, "E5", 2.6), (43.0, "C5", 2.0),
    (46.5, "D5", 2.4), (50.0, "E5", 2.2), (53.5, "A5", 3.0), (57.0, "C5", 2.8),
]


def synth_audio(duration=DURATION, sr=44100):
    """Synth-pad score: detuned sine stacks, slow swells, shimmer pings."""
    n = int(sr * duration)
    t = np.arange(n, dtype=np.float64) / sr
    mix = np.zeros(n, dtype=np.float64)
    chord_len = duration / len(CHORDS)
    for ci, chord in enumerate(CHORDS):
        start = ci * chord_len
        seg = np.zeros(n, dtype=np.float64)
        for note in chord:
            f = NOTE_FREQ[note]
            for det in (-1.5, 0.0, 1.5):
                seg += np.sin(2 * np.pi * (f + det) * t) * 0.05
                seg += np.sin(2 * np.pi * (f * 2 + det * 2) * t) * 0.012
        # Slow swell: fade in/out, clamped so short chords still work.
        env = np.ones(n)
        fi = min(4.0, chord_len * 0.5)
        a0, a1 = int(start * sr), int(min(duration, start + fi) * sr)
        env[a0:a1] = np.linspace(0, 1, a1 - a0)
        b0 = int(min(duration, start + chord_len - fi) * sr)
        b1 = int(min(duration, start + chord_len) * sr)
        env[b0:b1] = np.linspace(1, 0, b1 - b0)
        env[:a0] = 0.0
        env[b1:] = 0.0
        # Gentle tremolo for movement.
        env *= 0.85 + 0.15 * np.sin(2 * np.pi * 0.11 * t + ci)
        mix += seg * env
    # Shimmer pings with a simple echo.
    for start, note, length in SHIMMER:
        f = NOTE_FREQ[note]
        i0 = int(start * sr)
        i1 = min(n, int((start + length) * sr))
        tt = np.arange(i1 - i0, dtype=np.float64) / sr
        ping = np.sin(2 * np.pi * f * tt) * np.exp(-tt * 1.6) * 0.10
        ping += np.sin(2 * np.pi * f * 2 * tt) * np.exp(-tt * 2.2) * 0.03
        mix[i0:i1] += ping
        echo0 = i0 + int(0.28 * sr)
        echo1 = min(n, echo0 + (i1 - i0))
        mix[echo0:echo1] += ping[: echo1 - echo0] * 0.35
    # Low drone underneath everything.
    mix += np.sin(2 * np.pi * 55.0 * t) * 0.035
    mix += np.sin(2 * np.pi * 55.0 * t + 0.7) * 0.02
    # Master fade in/out and normalise.
    fade = np.ones(n)
    fade[: int(1.5 * sr)] = np.linspace(0, 1, int(1.5 * sr))
    fade[-int(2.0 * sr):] = np.linspace(1, 0, int(2.0 * sr))
    mix *= fade
    peak = np.max(np.abs(mix))
    if peak > 0:
        mix *= 0.82 / peak
    stereo = np.stack([mix, mix], axis=1)
    return (stereo * 32767).astype(np.int16)


def write_wav(path, pcm, sr=44100):
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


# ---------------------------------------------------------------------- main
def find_ffmpeg():
    for name in ("ffmpeg", "avconv"):
        p = shutil.which(name)
        if p:
            return p
    return None


def main(argv):
    import argparse

    ap = argparse.ArgumentParser(description="Render the Astral Age pilot clip.")
    ap.add_argument("--seconds", type=float, default=DURATION)
    ap.add_argument("--out", default="output/astral-age-sprint.mp4")
    ap.add_argument("--frames-dir", default=None,
                    help="also dump every Nth frame as PNG (debug)")
    ap.add_argument("--every", type=int, default=48)
    args = ap.parse_args(argv)

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("error: no ffmpeg/avconv binary on PATH; cannot encode MP4",
              file=sys.stderr)
        return 2

    seconds = args.seconds
    nframes = int(FPS * seconds)
    out_path = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmpdir = os.path.join(os.path.dirname(out_path), ".tmp-astral")
    os.makedirs(tmpdir, exist_ok=True)
    wav_path = os.path.join(tmpdir, "score.wav")

    print(f"rendering {nframes} frames ({W}x{H}@{FPS}, {seconds:.0f}s)...",
          file=sys.stderr)
    film = Film()
    print("score: synthesising synth pads...", file=sys.stderr)
    write_wav(wav_path, synth_audio(duration=seconds))

    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "pipe:0",
        "-i", wav_path,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "21",
        "-preset", "veryfast", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "160k", "-shortest",
        out_path,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(nframes):
            t = i / FPS
            frame = film.frame(t)
            proc.stdin.write(frame.convert("RGB").tobytes())
            if args.frames_dir and i % args.every == 0:
                os.makedirs(args.frames_dir, exist_ok=True)
                frame.convert("RGB").save(
                    os.path.join(args.frames_dir, f"frame_{i:04d}.png"))
            if (i + 1) % 240 == 0:
                print(f"  {i + 1}/{nframes} frames", file=sys.stderr)
    finally:
        proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        print("error: ffmpeg failed", file=sys.stderr)
        return 3
    print(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
