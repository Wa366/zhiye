#!/usr/bin/env python3
r"""Generate the 知页 application icon assets.

Usage (from the project root):
    .venv\Scripts\python.exe packaging\make_icon.py

The generated files are committed under packaging/assets so that the build
does not need Pillow. This script is only run when changing the artwork.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
CREAM = (255, 247, 232, 255)
START = (214, 100, 75)
END = (167, 58, 39)
STROKE = 76

ASSETS = Path(__file__).resolve().parent / "assets"


def _mix(first, second, amount):
    return tuple(round(first[i] + (second[i] - first[i]) * amount) for i in range(3))


def _background():
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    pixels = canvas.load()
    for y in range(SIZE):
        for x in range(SIZE):
            amount = (x + y) / (2.0 * (SIZE - 1))
            red, green, blue = _mix(START, END, amount)
            pixels[x, y] = (red, green, blue, 255)
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle((40, 40, SIZE - 40, SIZE - 40), radius=220, fill=255)
    output = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    output.paste(canvas, (0, 0), mask)
    return output


def _bookmark_points():
    center_x = 512
    top = 190
    width = 500
    height = 640
    left = center_x - width / 2
    right = center_x + width / 2
    bottom = top + height
    radius = width * 0.16
    notch_y = bottom - height * 0.25
    points = [(left, bottom), (left, top + radius)]
    for degree in range(180, 271, 4):
        angle = math.radians(degree)
        points.append((left + radius + radius * math.cos(angle), top + radius + radius * math.sin(angle)))
    for degree in range(270, 361, 4):
        angle = math.radians(degree)
        points.append((right - radius + radius * math.cos(angle), top + radius + radius * math.sin(angle)))
    points.append((right, bottom))
    points.append((center_x, notch_y))
    return points


def _stroke_layer():
    """Sweep a round pen along the bookmark boundary for a clean outline."""
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    radius = STROKE / 2.0
    points = _bookmark_points()
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        steps = max(1, int(math.ceil(length / 1.5)))
        for step in range(steps + 1):
            t = step / steps
            x = x1 + dx * t
            y = y1 + dy * t
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=CREAM)
    return layer.rotate(-4.0, resample=Image.BICUBIC, center=(512, 512))


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = _background()
    icon.alpha_composite(_stroke_layer())
    icon.save(ASSETS / "zhiye-1024.png", optimize=True)
    icon.resize((256, 256), Image.LANCZOS).save(ASSETS / "zhiye-256.png", optimize=True)
    icon.resize((64, 64), Image.LANCZOS).save(ASSETS / "zhiye-64.png", optimize=True)
    icon.save(
        ASSETS / "zhiye.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("wrote", ASSETS / "zhiye.ico")
    print("wrote", ASSETS / "zhiye-64.png")
    print("wrote", ASSETS / "zhiye-256.png")
    print("wrote", ASSETS / "zhiye-1024.png")


if __name__ == "__main__":
    main()
