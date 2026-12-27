"""LED download progress bar renderer for multi-LED devices (N >= 2)."""

from __future__ import annotations

import math

from deckyrgb.effects.base import BLACK, RGB, EffectOutput, apply_gamma_intensity, hex_to_rgb


def render_download_bar(led_count: int, progress_pct: float, color_hex: str) -> EffectOutput:
    """Render a proportional progress bar across N >= 2 addressable LEDs.

    Full LEDs light up at 100% of `color_hex`, the frontier LED smoothly illuminates
    proportionally to the fractional progress with gamma correction, and remaining LEDs stay off.
    """
    count = max(2, led_count)
    ratio = max(0.0, min(1.0, progress_pct / 100.0))
    base_color: RGB = hex_to_rgb(color_hex)

    exact_lit = ratio * count
    full_leds = int(math.floor(exact_lit))
    fractional = exact_lit - full_leds

    leds: list[RGB] = []
    for idx in range(count):
        if idx < full_leds:
            leds.append(base_color)
        elif idx == full_leds and fractional > 0.01:
            leds.append(apply_gamma_intensity(base_color, fractional))
        else:
            leds.append(BLACK)

    return EffectOutput(leds=leds, requires_animation=False)
