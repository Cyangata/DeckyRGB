"""Thermal color curve renderer (20°C White -> 45°C Blue -> 65°C Yellow -> 85°C Red -> 95°C Blink).

Uses a 100%-saturated HSV hue arc above 45°C so Blue (#0000FF) -> Yellow (#FFD000) never washes
out through pastel white/grey around 55°C on physical RGB LED diodes.

Safety rule: if temperature is None, NaN, or <= 0°C, LEDs turn completely off (#000000)
and `thermal_error=True` is signalled so the UI displays a localized SteamOS toast.
"""

from __future__ import annotations

import colorsys
import math

from deckyrgb.constants import (
    DEFAULT_THERMAL_COLORS,
    THERMAL_COLD_WHITE_C,
    THERMAL_COOL_BLUE_C,
    THERMAL_CRITICAL_BLINK_C,
    THERMAL_HOT_RED_C,
    THERMAL_WARM_YELLOW_C,
)
from deckyrgb.effects.base import BLACK, RGB, WHITE, EffectOutput, hex_to_rgb, lerp_rgb

COOL_BLUE: RGB = (0, 0, 255)        # Pure diode Blue #0000FF at 45°C
WARM_YELLOW: RGB = (255, 208, 0)    # Rich Yellow #FFD000 at 65°C
HOT_RED: RGB = (255, 0, 0)          # Pure diode Red #FF0000 at 85°C
CRITICAL_RED: RGB = (255, 0, 0)     # Blinking Red #FF0000 at >= 95°C
CRITICAL_BLINK_HZ = 2.5

# Hue angles in degrees
_HUE_BLUE_DEG = 240.0
_HUE_YELLOW_DEG = 49.0   # 49° at S=1, V=1 -> (255, 208, 0) = WARM_YELLOW!
_HUE_RED_DEG = 0.0


def _hsv_deg_to_rgb(hue_deg: float, sat: float, val: float) -> RGB:
    r, g, b = colorsys.hsv_to_rgb((hue_deg % 360.0) / 360.0, max(0.0, min(1.0, sat)), max(0.0, min(1.0, val)))
    return (int(round(r * 255.0)), int(round(g * 255.0)), int(round(b * 255.0)))


def _is_default_palette(custom_colors: dict[str, str] | None) -> bool:
    if not custom_colors:
        return True
    for k, default_hex in DEFAULT_THERMAL_COLORS.items():
        if str(custom_colors.get(k, default_hex)).strip().lstrip("#").upper() != default_hex:
            return False
    return True


def evaluate_thermal_color(
    temp_c: float | None,
    elapsed_s: float,
    custom_colors: dict[str, str] | None = None,
) -> tuple[RGB, bool, bool]:
    """Return (rgb_color, requires_fast_animation, is_sensor_error)."""
    if temp_c is None or math.isnan(temp_c) or math.isinf(temp_c) or temp_c <= 0.0:
        return (BLACK, False, True)

    if not _is_default_palette(custom_colors):
        assert custom_colors is not None
        c_cold = hex_to_rgb(custom_colors.get("cold", DEFAULT_THERMAL_COLORS["cold"]))
        c_cool = hex_to_rgb(custom_colors.get("cool", DEFAULT_THERMAL_COLORS["cool"]))
        c_warm = hex_to_rgb(custom_colors.get("warm", DEFAULT_THERMAL_COLORS["warm"]))
        c_hot = hex_to_rgb(custom_colors.get("hot", DEFAULT_THERMAL_COLORS["hot"]))
        c_crit = hex_to_rgb(custom_colors.get("critical", DEFAULT_THERMAL_COLORS["critical"]))

        if temp_c >= THERMAL_CRITICAL_BLINK_C:
            blink_on = ((elapsed_s * CRITICAL_BLINK_HZ) % 1.0) < 0.5
            return (c_crit if blink_on else BLACK, True, False)
        if temp_c <= THERMAL_COLD_WHITE_C:
            return (c_cold, False, False)
        if temp_c <= THERMAL_COOL_BLUE_C:
            t = (temp_c - THERMAL_COLD_WHITE_C) / (THERMAL_COOL_BLUE_C - THERMAL_COLD_WHITE_C)
            return (lerp_rgb(c_cold, c_cool, t), False, False)
        if temp_c <= THERMAL_WARM_YELLOW_C:
            t = (temp_c - THERMAL_COOL_BLUE_C) / (THERMAL_WARM_YELLOW_C - THERMAL_COOL_BLUE_C)
            return (lerp_rgb(c_cool, c_warm, t), False, False)
        if temp_c <= THERMAL_HOT_RED_C:
            t = (temp_c - THERMAL_WARM_YELLOW_C) / (THERMAL_HOT_RED_C - THERMAL_WARM_YELLOW_C)
            return (lerp_rgb(c_warm, c_hot, t), False, False)
        return (c_hot, False, False)

    if temp_c >= THERMAL_CRITICAL_BLINK_C:
        blink_on = ((elapsed_s * CRITICAL_BLINK_HZ) % 1.0) < 0.5
        return (CRITICAL_RED if blink_on else BLACK, True, False)

    if temp_c <= THERMAL_COLD_WHITE_C:
        return (WHITE, False, False)

    # 20°C (White, S=0) -> 45°C (Pure Blue #0000FF, S=1, H=240°)
    if temp_c <= THERMAL_COOL_BLUE_C:
        t = (temp_c - THERMAL_COLD_WHITE_C) / (THERMAL_COOL_BLUE_C - THERMAL_COLD_WHITE_C)
        if t >= 1.0:
            return (COOL_BLUE, False, False)
        return (_hsv_deg_to_rgb(_HUE_BLUE_DEG, sat=t, val=1.0), False, False)

    # 45°C (Pure Blue #0000FF, H=240°) -> 65°C (Rich Yellow #FFD000, H=49°)
    # Travels along the 100%-saturated HSV rim so 55-63°C is vibrant and warm yellow by ~62-65°C.
    if temp_c <= THERMAL_WARM_YELLOW_C:
        t = (temp_c - THERMAL_COOL_BLUE_C) / (THERMAL_WARM_YELLOW_C - THERMAL_COOL_BLUE_C)
        if t >= 1.0:
            return (WARM_YELLOW, False, False)
        eased = t**0.75
        hue = _HUE_BLUE_DEG + (_HUE_YELLOW_DEG - _HUE_BLUE_DEG) * eased
        return (_hsv_deg_to_rgb(hue, sat=1.0, val=1.0), False, False)

    # 65°C (Yellow #FFD000, H=49°) -> 85°C (Pure Red #FF0000, H=0°)
    if temp_c <= THERMAL_HOT_RED_C:
        t = (temp_c - THERMAL_WARM_YELLOW_C) / (THERMAL_HOT_RED_C - THERMAL_WARM_YELLOW_C)
        if t >= 1.0:
            return (HOT_RED, False, False)
        hue = _HUE_YELLOW_DEG + (_HUE_RED_DEG - _HUE_YELLOW_DEG) * t
        return (_hsv_deg_to_rgb(hue, sat=1.0, val=1.0), False, False)

    # 85°C -> 95°C: Intense steady Pure Red (#FF0000)
    return (HOT_RED, False, False)


def render_thermal_frame(
    led_count: int,
    temp_c: float | None,
    elapsed_s: float,
    custom_colors: dict[str, str] | None = None,
) -> EffectOutput:
    """Render a full LED array for the current temperature reading."""
    count = max(1, led_count)
    color, fast_anim, is_error = evaluate_thermal_color(temp_c, elapsed_s, custom_colors=custom_colors)
    return EffectOutput(
        leds=[color] * count,
        requires_animation=fast_anim,
        thermal_error=is_error,
    )
