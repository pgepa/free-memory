"""Colors shared by the tray icon and the window."""

from __future__ import annotations

LEVEL_RGB = {
    "ok": (0.227, 0.761, 0.455),
    "warn": (0.961, 0.651, 0.137),
    "critical": (0.941, 0.275, 0.275),
}

LEVEL_HEX = {
    False: {
        "ok": "#1f8f4e",
        "warn": "#b85c00",
        "critical": "#c01c28",
    },
    True: {
        "ok": "#57e389",
        "warn": "#f5c211",
        "critical": "#ff8787",
    },
}

USED_RGB = (0.541, 0.553, 0.569)


def level_css(dark: bool) -> str:
    colors = LEVEL_HEX[dark]
    return f"""
    .level-ok {{ color: {colors["ok"]}; }}
    .level-warn {{ color: {colors["warn"]}; }}
    .level-critical {{ color: {colors["critical"]}; }}
    """
