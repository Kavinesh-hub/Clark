"""The Clark ball: a sphere tiled with hexagons, with hexagon eyes (drawn with Pillow).

Used by the desktop app. The same look is drawn in the browser by web/app.js.
"""
from __future__ import annotations

import colorsys
import math
import random

from PIL import Image, ImageDraw, ImageFilter

HEX_SHAPE = [(0.25, 0.0), (0.75, 0.0), (1.0, 0.5), (0.75, 1.0), (0.25, 1.0), (0.0, 0.5)]
LIGHT = (-0.42, -0.5, 0.76)


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _project(x: float, y: float, radius: float) -> tuple[float, float, float, float, float]:
    """Bends a flat map point onto the front of a sphere (equal-area), seen head-on.

    Returns screen x, screen y and the surface direction (nx, ny, nz).
    """
    r = math.hypot(x, y)
    if r < 1e-9:
        return radius, radius, 0.0, 0.0, 1.0
    dx, dy = x / r, y / r
    r = min(r, 1.0)
    rho = r * math.sqrt(2) * math.sqrt(1 - r * r / 2)
    return (radius + radius * rho * dx * 0.995, radius + radius * rho * dy * 0.995,
            dx * rho, dy * rho, 1 - r * r)


def hex_ball(body: str = "#3a8bff", size: int = 300, cell: float = 0.118) -> Image.Image:
    """Returns an RGBA picture of the ball (transparent outside the circle)."""
    scale = 2                                   # draw big, then shrink for smooth edges
    big = size * scale
    radius = big / 2
    r8, g8, b8 = hex_to_rgb(body)
    hue, _light, sat = colorsys.rgb_to_hls(r8 / 255, g8 / 255, b8 / 255)
    image = Image.new("RGBA", (big, big), (11, 18, 48, 255))
    draw = ImageDraw.Draw(image)
    norm = math.sqrt(sum(c * c for c in LIGHT))
    for cx, cy in lattice(cell):
        _, _, nx, ny, nz = _project(cx, cy, radius)
        shade = max(0.0, (nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]) / norm)
        drift = max(0.0, min(1.0, (cx - cy + 1.4) / 2.8))      # colour drifts across the ball
        h = ((hue * 360 + 85 * drift - 35) % 360) / 360
        lightness = (30 + 40 * shade + 6 * (1 - math.hypot(cx, cy))) / 100
        saturation = (40 + 45 * max(sat, 0.15)) / 100
        fill = tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, lightness, saturation))
        points = cell_polygon(cx, cy, radius, cell)
        draw.polygon(list(zip(points[0::2], points[1::2])), fill=fill + (255,),
                     outline=(8, 12, 30, 255), width=scale)
    # a soft shine at the top left and a darker rim, so it looks round
    shine = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(shine).ellipse([radius * 0.38, radius * 0.22, radius * 0.95, radius * 0.72],
                                  fill=(255, 255, 255, 80))
    image = Image.alpha_composite(image, shine.filter(ImageFilter.GaussianBlur(radius * 0.12)))
    rim = Image.radial_gradient("L").resize((big, big))
    rim = rim.point(lambda v: 0 if v < 150 else int((v - 150) * 1.2))
    image = Image.alpha_composite(image, Image.merge("RGBA", (
        Image.new("L", (big, big), 0), Image.new("L", (big, big), 0), Image.new("L", (big, big), 20), rim)))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse([1, 1, big - 2, big - 2], fill=255)
    image.putalpha(mask)
    return image.resize((size, size), Image.LANCZOS)


def on_colour(image: Image.Image, background: str) -> Image.Image:
    """Puts the ball on a flat colour (used as the see-through colour of the desktop window)."""
    base = Image.new("RGBA", image.size, hex_to_rgb(background) + (255,))
    return Image.alpha_composite(base, image).convert("RGB")


CELL = 0.118


def lattice(cell: float = CELL, reach: float = 1.0):
    """Centres (x, y) of every hexagon tile on the flat map, same layout the ball is drawn with."""
    span = int(1.3 / (cell * 1.5)) + 2
    for q in range(-span, span + 1):
        for row in range(-span * 2, span * 2 + 1):
            cx, cy = 1.5 * cell * q, math.sqrt(3) * cell * (row + q / 2)
            if math.hypot(cx, cy) <= reach + cell:
                yield cx, cy


def cell_polygon(cx: float, cy: float, radius: float, cell: float = CELL) -> list[float]:
    """Corners of one tile, bent onto the ball, as [x1, y1, x2, y2, ...]."""
    points: list[float] = []
    for k in range(6):
        angle = math.pi / 3 * k
        px, py, *_ = _project(cx + cell * math.cos(angle), cy + cell * math.sin(angle), radius)
        points += [px, py]
    return points


_OFFSET_CACHE: dict = {}


def _eye_tiles(cell: float):
    if cell not in _OFFSET_CACHE:
        _OFFSET_CACHE[cell] = [c for c in lattice(cell) if math.hypot(c[0] + 6 * cell, c[1]) <= 1.0 + cell]
    return _OFFSET_CACHE[cell]


def eye_base(gaze: tuple[float, float] = (0.0, 0.0), cell: float = CELL) -> tuple[float, float]:
    """The tile where the left eye sits for this gaze (the right eye is a fixed 6 cells further right)."""
    gap = 6 * cell
    target = (-gap / 2 + gaze[0] * 0.15, -0.12 + gaze[1] * 0.2)
    return min(_eye_tiles(cell), key=lambda c: math.hypot(c[0] - target[0], c[1] - target[1]))


def eye_clusters(gaze: tuple[float, float] = (0.0, 0.0), cell: float = CELL,
                 base: tuple[float, float] | None = None) -> list[list[tuple[float, float]]]:
    """Each eye is seven touching tiles (one with six around it), which together make a round eye.

    The two eyes are one rigid pair on the lattice: exactly one tile of ball between them, so
    they move together and never touch. `base` lets the caller slide the pair between tiles.
    """
    step = math.sqrt(3) * cell
    offsets = [(0.0, 0.0), (0.0, step), (0.0, -step), (1.5 * cell, step / 2), (1.5 * cell, -step / 2),
               (-1.5 * cell, step / 2), (-1.5 * cell, -step / 2)]
    bx, by = base if base is not None else eye_base(gaze, cell)
    gap = 6 * cell
    return [[(x + ox, by + oy) for ox, oy in offsets] for x in (bx, bx + gap)]


class EyeMotion:
    """Slides the eyes from tile to tile instead of jumping, and eases blinks open and shut."""

    def __init__(self, speed: float = 30.0):
        self.speed = speed                 # higher is faster; 30 settles in about a tenth of a second
        self.pos: tuple[float, float] | None = None
        self.open = 1.0

    def step(self, gaze: tuple[float, float], openness: float, dt: float):
        target = eye_base(gaze)
        if self.pos is None:
            self.pos = target
        mix = 1 - math.exp(-self.speed * max(0.0, dt))
        x = self.pos[0] + (target[0] - self.pos[0]) * mix
        y = self.pos[1] + (target[1] - self.pos[1]) * mix
        if math.hypot(target[0] - x, target[1] - y) < 0.002:
            x, y = target
        self.pos = (x, y)
        blink = 1 - math.exp(-30.0 * max(0.0, dt))      # blinks are quicker than looks
        self.open += (openness - self.open) * blink
        return self.pos, self.open


def eye_polygons(size: float, gaze: tuple[float, float] = (0.0, 0.0), openness: float = 1.0,
                 grow: float = 1.0, base: tuple[float, float] | None = None) -> list[list[float]]:
    """The eyes as fourteen tile-shaped polygons (seven per eye, forming a circle) in pixels, for a ball of `size` pixels.

    gaze is -1..1 on each side; openness 1 is open, near 0 is a blink; grow > 1 swells them.
    """
    radius = size / 2
    polygons = []
    for group in eye_clusters(gaze, base=base):
        shapes = [cell_polygon(cx, cy, radius) for cx, cy in group]
        xs = [x for shape in shapes for x in shape[0::2]]
        ys = [y for shape in shapes for y in shape[1::2]]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        for shape in shapes:
            flat = [(mx + (x - mx) * grow, my + (y - my) * grow * max(0.06, openness))
                    for x, y in zip(shape[0::2], shape[1::2])]
            polygons.append([v for pair in flat for v in pair])
    return polygons


class Gaze:
    """Where the eyes look: at the mouse pointer, or here and there when nobody is pointing."""

    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.x = self.y = 0.0
        self.target = (0.0, 0.0)
        self.next_wander = 0.0
        self.next_blink = 2.0
        self.blink_until = 0.0
        self.last_pointer = None
        self.last_move = -99.0

    def step(self, now: float, pointer: tuple[float, float] | None, centre: tuple[float, float]):
        """Returns (gaze_x, gaze_y, openness). Call about 15 times a second."""
        if pointer is not None and pointer != self.last_pointer:
            self.last_pointer, self.last_move = pointer, now
        if pointer is not None and now - self.last_move < 2.5:
            self.target = (max(-1.0, min(1.0, (pointer[0] - centre[0]) / 300)),
                           max(-1.0, min(1.0, (pointer[1] - centre[1]) / 300)))
        elif now >= self.next_wander:
            self.target = (self.rng.uniform(-1, 1), self.rng.uniform(-0.7, 0.7))
            self.next_wander = now + self.rng.uniform(0.7, 2.0)
        self.x += (self.target[0] - self.x) * 0.7
        self.y += (self.target[1] - self.y) * 0.7
        if now >= self.next_blink:
            self.blink_until = now + 0.12
            self.next_blink = now + self.rng.uniform(2.5, 6.0)
        return self.x, self.y, (0.08 if now < self.blink_until else 1.0)
