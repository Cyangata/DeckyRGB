"""Continuous organic sinusoidal breathing effect (1986ms half-period)."""

from __future__ import annotations

import math

from deckyrgb.constants import GAMMA_CORRECTION, SINUSOIDAL_FULL_PERIOD_S
from deckyrgb.effects.base import RGB, EffectOutput, apply_gamma_intensity, hex_to_rgb


def sinusoidal_intensity(elapsed_s: float, full_period_s: float = SINUSOIDAL_FULL_PERIOD_S) -> float:
    """Compute normalized sinusoidal brightness in [0.0, 1.0].

    Starts smoothly at 0.0 (off) at elapsed_s == 0.0, peaks at 1.0 at half_period (1986ms),
    and returns smoothly to 0.0 at full_period (3972ms).
    """
    if full_period_s <= 0.0:
        return 1.0
    phase = (elapsed_s % full_period_s) / full_period_s
    return (1.0 - math.cos(2.0 * math.pi * phase)) * 0.5


def render_sinusoidal_pulse(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    full_period_s: float = SINUSOIDAL_FULL_PERIOD_S,
    min_brightness_pct: int = 0,
    max_brightness_pct: int = 100,
) -> EffectOutput:
    """Render continuous sinusoidal breathing across all LEDs of a device.

    Supports `min_brightness_pct` [0..100] and `max_brightness_pct` [0..100] so the
    breathing wave oscillates smoothly between `min`% and `max`%.
    """
    count = max(1, led_count)
    base_color: RGB = hex_to_rgb(color_hex)
    intensity = sinusoidal_intensity(elapsed_s, full_period_s)
    max_pct = max(0, min(100, int(round(max_brightness_pct))))
    min_pct = min(max_pct, max(0, min(100, int(round(min_brightness_pct)))))
    if min_pct <= 0 and max_pct >= 100:
        scaled = apply_gamma_intensity(base_color, intensity)
    else:
        floor_f = min_pct / 100.0
        ceil_f = max_pct / 100.0
        eff = floor_f + (ceil_f - floor_f) * (intensity**GAMMA_CORRECTION)
        scaled = (
            max(0, min(255, int(round(base_color[0] * eff)))),
            max(0, min(255, int(round(base_color[1] * eff)))),
            max(0, min(255, int(round(base_color[2] * eff)))),
        )
    return EffectOutput(leds=[scaled] * count, requires_animation=True)
