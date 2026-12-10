"""Tray and installer icons, drawn with Pillow (no image files to ship)."""
from __future__ import annotations

from pathlib import Path

COLORS = {
    "running": (52, 199, 89),    # green
    "paused": (142, 142, 147),   # grey
    "cpu": (255, 159, 10),       # amber
    "error": (255, 69, 58),      # red
    "brand": (10, 132, 255),     # blue (app icon)
}


def make_icon(state: str = "brand", size: int = 64):
    from PIL import Image, ImageDraw

    scale = 4  # draw big, then shrink for smooth edges
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = COLORS.get(state, COLORS["brand"])
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=color + (255,))
    # envelope
    m = int(s * 0.2)
    top, bottom = int(s * 0.3), int(s * 0.72)
    white = (255, 255, 255, 255)
    w = max(2, int(s * 0.055))
    d.rounded_rectangle([m, top, s - m, bottom], radius=int(s * 0.05), outline=white, width=w)
    d.line([(m + w, top + w), (s // 2, int(s * 0.53)), (s - m - w, top + w)], fill=white, width=w, joint="curve")
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path: str | Path) -> Path:
    path = Path(path)
    img = make_icon("brand", 256)
    img.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return path
