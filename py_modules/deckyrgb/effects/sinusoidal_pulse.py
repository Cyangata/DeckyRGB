"""Continuous organic sinusoidal breathing effect (1986ms half-period)."""

from __future__ import annotations

import math

from deckyrgb.constants import SINUSOIDAL_FULL_PERIOD_S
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
) -> EffectOutput:
    """Render continuous sinusoidal breathing across all LEDs of a device.

    Used both when the user selects breathing mode and as the mandatory automatic
    fallback for single-LED devices (e.g., mouse logos) during Steam downloads.
    """
    count = max(1, led_count)
    base_color: RGB = hex_to_rgb(color_hex)
    intensity = sinusoidal_intensity(elapsed_s, full_period_s)
    scaled = apply_gamma_intensity(base_color, intensity)
    return EffectOutput(leds=[scaled] * count, requires_animation=True)
