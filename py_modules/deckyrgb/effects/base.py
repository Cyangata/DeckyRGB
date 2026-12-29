"""Shared RGB math, HEX parsing, and perceptual gamma correction."""

from __future__ import annotations

import colorsys
from dataclasses import dataclass

from deckyrgb.constants import GAMMA_CORRECTION

RGB = tuple[int, int, int]

BLACK: RGB = (0, 0, 0)
WHITE: RGB = (255, 255, 255)


def hex_to_rgb(color_hex: str) -> RGB:
    """Convert a validated 6-character HEX string into an (R, G, B) tuple."""
    cleaned = color_hex.strip().lstrip("#")
    if len(cleaned) != 6:
        return (89, 189, 233)  # #59BDE9 safe fallback
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return (89, 189, 233)


def rgb_to_hex(color: RGB) -> str:
    """Convert an (R, G, B) tuple to uppercase 6-digit HEX."""
    r = max(0, min(255, int(color[0])))
    g = max(0, min(255, int(color[1])))
    b = max(0, min(255, int(color[2])))
    return f"{r:02X}{g:02X}{b:02X}"


def apply_gamma_intensity(color: RGB, intensity: float, gamma: float = GAMMA_CORRECTION) -> RGB:
    """Scale an RGB color by normalized intensity [0.0, 1.0] using perceptual gamma."""
    clamped = max(0.0, min(1.0, intensity))
    if clamped <= 0.0:
        return BLACK
    if clamped >= 1.0:
        return color
    factor = clamped**gamma
    return (
        max(0, min(255, int(round(color[0] * factor)))),
        max(0, min(255, int(round(color[1] * factor)))),
        max(0, min(255, int(round(color[2] * factor)))),
    )


def lerp_rgb(start: RGB, end: RGB, t: float) -> RGB:
    """Linearly interpolate between two RGB colors for t in [0.0, 1.0]."""
    clamped = max(0.0, min(1.0, t))
    return (
        int(round(start[0] + (end[0] - start[0]) * clamped)),
        int(round(start[1] + (end[1] - start[1]) * clamped)),
        int(round(start[2] + (end[2] - start[2]) * clamped)),
    )


def rainbow_frame(
    led_count: int,
    elapsed_s: float,
    cycle_s: float = 6.0,
    saturation: int = 100,
) -> list[RGB]:
    """Software rainbow with configurable saturation [0..100]."""
    count = max(1, led_count)
    sat = max(0, min(100, int(round(saturation)))) / 100.0
    base_hue = (elapsed_s / cycle_s) % 1.0
    result: list[RGB] = []
    for idx in range(count):
        hue = (base_hue + (idx / max(count, 6))) % 1.0
        r, g, b = colorsys.hsv_to_rgb(hue, sat, 1.0)
        result.append((int(round(r * 255)), int(round(g * 255)), int(round(b * 255))))
    return result


def scale_leds_brightness(leds: list[RGB], brightness_pct: int) -> list[RGB]:
    """Scale every LED linearly by brightness percentage in [0, 100]. 0% turns LEDs fully off."""
    pct = max(0, min(100, int(round(brightness_pct))))
    if not leds:
        return leds
    if pct <= 0:
        return [BLACK] * len(leds)
    if pct >= 100:
        return leds
    factor = pct / 100.0
    return [
        (
            max(0, min(255, int(round(r * factor)))),
            max(0, min(255, int(round(g * factor)))),
            max(0, min(255, int(round(b * factor)))),
        )
        for r, g, b in leds
    ]


@dataclass(frozen=True)
class EffectOutput:
    """Output frame produced by an effect renderer."""

    leds: list[RGB]
    requires_animation: bool = False
    thermal_error: bool = False
