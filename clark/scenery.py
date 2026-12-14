"""Backgrounds for videos, drawn in code (no internet or API key needed)."""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

KEYWORDS = (
    ("office", ("office", "work", "company", "meeting", "business", "desk", "career", "startup")),
    ("classroom", ("school", "class", "study", "teacher", "student", "learn", "exam", "college")),
    ("beach", ("beach", "sea", "ocean", "island", "holiday", "vacation", "summer", "travel")),
    ("park", ("park", "garden", "forest", "nature", "village", "farm", "hill", "morning walk", "yoga")),
    ("night", ("night", "space", "moon", "star", "dream", "sleep", "midnight")),
    ("street", ("street", "city", "town", "road", "market", "shop", "traffic", "festival", "bazaar")),
)


def pick(text: str) -> str:
    """Chooses the background that best matches what the client asked for."""
    lowered = (text or "").lower()
    for kind, words in KEYWORDS:
        if any(word in lowered for word in words):
            return kind
    return "street"


def _sky(draw, w, h, top, bottom, until):
    for y in range(until):
        t = y / max(1, until)
        draw.line([(0, y), (w, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))


def _windows(draw, x0, y0, x1, y1, lit=(255, 224, 140), dark=(70, 84, 120), gap=0.18, seed=0):
    cols, rows = max(1, round((x1 - x0) / 34)), max(1, round((y1 - y0) / 44))
    cw, rh = (x1 - x0) / cols, (y1 - y0) / rows
    for c in range(cols):
        for r in range(rows):
            colour = lit if (c * 7 + r * 13 + seed) % 5 < 2 else dark
            draw.rectangle((x0 + c * cw + cw * gap, y0 + r * rh + rh * gap,
                            x0 + (c + 1) * cw - cw * gap, y0 + (r + 1) * rh - rh * gap), fill=colour)


def _tree(draw, x, ground, s, trunk=(104, 72, 48), leaf=(52, 150, 84)):
    draw.rectangle((x - s * 0.06, ground - s * 0.5, x + s * 0.06, ground), fill=trunk)
    for dx, dy, r in ((0, -0.78, 0.34), (-0.22, -0.58, 0.28), (0.22, -0.58, 0.28)):
        draw.ellipse((x + (dx - r) * s, ground + (dy - r) * s, x + (dx + r) * s, ground + (dy + r) * s), fill=leaf)


def background(kind: str, w: int, h: int) -> Image.Image:
    image = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(image)
    floor = round(h * 0.74)
    if kind == "office":
        d.rectangle((0, 0, w, h), fill=(214, 224, 238))
        d.rectangle((0, floor, w, h), fill=(150, 120, 96))
        _sky(d, w, h, (150, 205, 255), (215, 238, 255), round(h * 0.5))
        d.rectangle((0, round(h * 0.5), w, floor), fill=(214, 224, 238))
        d.rectangle((w * 0.55, h * 0.12, w * 0.93, h * 0.52), fill=(240, 244, 250))     # window frame
        d.rectangle((w * 0.57, h * 0.14, w * 0.91, h * 0.50), fill=(160, 210, 255))
        _windows(d, w * 0.58, h * 0.30, w * 0.74, h * 0.50, dark=(110, 130, 175))
        _windows(d, w * 0.76, h * 0.24, w * 0.90, h * 0.50, dark=(96, 116, 165), seed=3)
        d.line((w * 0.74, h * 0.14, w * 0.74, h * 0.50), fill=(240, 244, 250), width=max(3, w // 160))
        d.ellipse((w * 0.14, h * 0.12, w * 0.26, h * 0.12 + w * 0.12), fill=(250, 250, 250), outline=(80, 90, 110), width=3)
        d.line((w * 0.20, h * 0.12 + w * 0.06, w * 0.20, h * 0.12 + w * 0.02), fill=(60, 70, 90), width=3)
        d.line((w * 0.20, h * 0.12 + w * 0.06, w * 0.23, h * 0.12 + w * 0.06), fill=(60, 70, 90), width=3)
        d.rectangle((w * 0.04, floor - h * 0.04, w * 0.96, floor + h * 0.015), fill=(120, 84, 60))   # long desk
        d.rectangle((w * 0.04, floor + h * 0.015, w * 0.96, floor + h * 0.05), fill=(96, 66, 48))
        d.rectangle((w * 0.80, floor - h * 0.09, w * 0.86, floor - h * 0.04), fill=(190, 96, 70))      # plant pot
        d.ellipse((w * 0.77, floor - h * 0.17, w * 0.89, floor - h * 0.08), fill=(56, 152, 88))
    elif kind == "classroom":
        d.rectangle((0, 0, w, h), fill=(236, 226, 196))
        d.rectangle((0, floor, w, h), fill=(168, 128, 92))
        d.rectangle((w * 0.10, h * 0.12, w * 0.90, h * 0.48), fill=(110, 78, 50))
        d.rectangle((w * 0.115, h * 0.135, w * 0.885, h * 0.465), fill=(44, 98, 76))
        d.line((w * 0.18, h * 0.22, w * 0.45, h * 0.22), fill=(240, 240, 240), width=max(3, w // 180))
        d.line((w * 0.18, h * 0.30, w * 0.38, h * 0.30), fill=(240, 240, 240), width=max(3, w // 180))
        d.ellipse((w * 0.62, h * 0.20, w * 0.74, h * 0.20 + w * 0.12), outline=(240, 240, 240), width=max(3, w // 180))
        for x in (0.10, 0.42, 0.74):
            d.rectangle((w * x, floor - h * 0.02, w * (x + 0.16), floor + h * 0.005), fill=(150, 104, 70))
            d.rectangle((w * (x + 0.01), floor + h * 0.005, w * (x + 0.03), floor + h * 0.07), fill=(110, 78, 50))
            d.rectangle((w * (x + 0.13), floor + h * 0.005, w * (x + 0.15), floor + h * 0.07), fill=(110, 78, 50))
    elif kind == "beach":
        _sky(d, w, h, (120, 195, 255), (255, 236, 200), round(h * 0.5))
        d.ellipse((w * 0.70, h * 0.12, w * 0.70 + w * 0.16, h * 0.12 + w * 0.16), fill=(255, 226, 120))
        d.rectangle((0, h * 0.5, w, h * 0.62), fill=(40, 150, 210))
        d.rectangle((0, h * 0.62, w, h * 0.66), fill=(90, 190, 230))
        d.rectangle((0, h * 0.66, w, h), fill=(240, 216, 160))
        for i in range(6):
            d.arc((w * (0.05 + i * 0.17), h * 0.57, w * (0.17 + i * 0.17), h * 0.63), 200, 340, fill=(230, 245, 255), width=3)
        d.polygon([(w * 0.10, h * 0.78), (w * 0.12, h * 0.78), (w * 0.15, h * 0.30), (w * 0.13, h * 0.30)], fill=(120, 84, 52))
        for ang in range(-60, 241, 50):
            x, y = w * 0.14, h * 0.30
            d.polygon([(x, y), (x + math.cos(math.radians(ang)) * w * 0.16, y + math.sin(math.radians(ang)) * w * 0.07 - w * 0.02),
                       (x + math.cos(math.radians(ang + 14)) * w * 0.15, y + math.sin(math.radians(ang + 14)) * w * 0.06)],
                      fill=(44, 150, 84))
    elif kind == "park":
        _sky(d, w, h, (140, 205, 255), (225, 245, 255), round(h * 0.55))
        d.ellipse((-w * 0.2, h * 0.46, w * 0.7, h * 0.95), fill=(120, 190, 110))
        d.ellipse((w * 0.3, h * 0.50, w * 1.3, h * 1.0), fill=(96, 172, 100))
        d.rectangle((0, floor - h * 0.04, w, h), fill=(86, 160, 92))
        d.polygon([(w * 0.35, h), (w * 0.65, h), (w * 0.55, floor - h * 0.04), (w * 0.45, floor - h * 0.04)], fill=(214, 190, 150))
        for x, s in ((0.10, 0.30), (0.88, 0.34), (0.30, 0.22), (0.72, 0.20)):
            _tree(d, w * x, floor - h * 0.03 if s < 0.25 else floor + h * 0.02, h * s)
        d.rectangle((w * 0.04, floor - h * 0.06, w * 0.22, floor - h * 0.045), fill=(150, 104, 70))
    elif kind == "night":
        _sky(d, w, h, (8, 12, 40), (52, 40, 110), round(h * 0.7))
        for i in range(70):
            x, y = (i * 7919) % w, (i * 104729) % round(h * 0.55)
            d.ellipse((x, y, x + 3, y + 3), fill=(255, 255, 230))
        d.ellipse((w * 0.68, h * 0.10, w * 0.68 + w * 0.15, h * 0.10 + w * 0.15), fill=(248, 244, 214))
        d.ellipse((w * 0.72, h * 0.095, w * 0.72 + w * 0.15, h * 0.095 + w * 0.15), fill=(18, 22, 60))
        x = 0
        n = 0
        while x < w:
            bw, bh = w * (0.10 + 0.04 * (n % 3)), h * (0.20 + 0.07 * ((n * 5) % 4))
            d.rectangle((x, floor - bh, x + bw, floor), fill=(22, 26, 56))
            _windows(d, x + bw * 0.1, floor - bh + h * 0.01, x + bw * 0.9, floor - h * 0.01, seed=n)
            x += bw
            n += 1
        d.rectangle((0, floor, w, h), fill=(30, 34, 70))
    else:   # street
        _sky(d, w, h, (130, 200, 255), (255, 232, 196), round(h * 0.55))
        x = 0
        n = 0
        palette = ((226, 160, 120), (172, 190, 224), (236, 206, 130), (160, 206, 180))
        while x < w:
            bw, bh = w * (0.16 + 0.03 * (n % 3)), h * (0.26 + 0.06 * ((n * 3) % 4))
            d.rectangle((x, floor - h * 0.04 - bh, x + bw, floor - h * 0.04), fill=palette[n % 4])
            _windows(d, x + bw * 0.1, floor - h * 0.04 - bh + h * 0.02, x + bw * 0.9, floor - h * 0.07, seed=n + 1)
            x += bw
            n += 1
        d.rectangle((0, floor - h * 0.04, w, floor + h * 0.02), fill=(196, 190, 180))        # pavement
        d.rectangle((0, floor + h * 0.02, w, h), fill=(78, 82, 94))                         # road
        for i in range(0, w, round(w * 0.14)):
            d.rectangle((i, floor + h * 0.10, i + w * 0.07, floor + h * 0.115), fill=(240, 236, 210))
        d.rectangle((w * 0.88, floor - h * 0.30, w * 0.895, floor - h * 0.03), fill=(60, 64, 76))   # lamp
        d.ellipse((w * 0.855, floor - h * 0.33, w * 0.92, floor - h * 0.28), fill=(255, 236, 160))
    return image
