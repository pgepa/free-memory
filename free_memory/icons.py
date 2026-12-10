"""Tray icons drawn as a ring of available memory."""

from __future__ import annotations

import math
from pathlib import Path

import cairo

from free_memory.theme import LEVEL_RGB

CACHE = Path.home() / ".cache" / "free-memory" / "icons"


def panel_icon(fraction: float, level: str) -> str:
    """Return a PNG path the top bar can load without recoloring it."""
    fraction = max(0.0, min(1.0, fraction))
    percent = int(round(fraction * 100))
    CACHE.mkdir(parents=True, exist_ok=True)
    png = CACHE / f"mem-{level}-{percent:03d}.png"
    if not png.exists():
        _draw_ring(png, fraction, level, 128)
    return str(png)


def _draw_ring(path: Path, fraction: float, level: str, size: int) -> None:
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    context = cairo.Context(surface)
    context.set_source_rgba(0, 0, 0, 0)
    context.set_operator(cairo.OPERATOR_SOURCE)
    context.paint()
    context.set_operator(cairo.OPERATOR_OVER)

    center = size / 2
    radius = size * 0.34
    context.set_line_width(size * 0.11)
    context.set_line_cap(cairo.LINE_CAP_ROUND)
    context.arc(center, center, radius, 0, math.tau)
    context.set_source_rgba(0.78, 0.80, 0.84, 0.95)
    context.stroke()

    if fraction > 0.004:
        context.arc(
            center,
            center,
            radius,
            -math.pi / 2,
            -math.pi / 2 + math.tau * fraction,
        )
        red, green, blue = LEVEL_RGB[level]
        context.set_source_rgb(red, green, blue)
        context.stroke()

    surface.flush()
    surface.write_to_png(str(path))
