"""LED download progress bar renderer for multi-LED devices (N >= 2)."""

from __future__ import annotations

import math

from deckyrgb.effects.base import BLACK, RGB, EffectOutput, apply_gamma_intensity, hex_to_rgb, scale_leds_brightness


def render_download_bar(
    led_count: int,
    progress_pct: float,
    color_hex: str,
    min_brightness_pct: int = 0,
    max_brightness_pct: int = 100,
) -> EffectOutput:
    """Render a proportional progress bar across N >= 2 addressable LEDs.

    Full LEDs light up at `max_brightness_pct`% of `color_hex`, the frontier LED
    smoothly illuminates proportionally between `min_brightness_pct`% and
    `max_brightness_pct`%, and remaining empty LEDs glow at `min_brightness_pct`%.
    """
    count = max(2, led_count)
    ratio = max(0.0, min(1.0, progress_pct / 100.0))
    base_color: RGB = hex_to_rgb(color_hex)
    max_pct = max(0, min(100, int(round(max_brightness_pct))))
    min_pct = min(max_pct, max(0, min(100, int(round(min_brightness_pct)))))

    full_color: RGB = BLACK if max_pct <= 0 else scale_leds_brightness([base_color], max_pct)[0]
    empty_color: RGB = BLACK if min_pct <= 0 else scale_leds_brightness([base_color], min_pct)[0]

    exact_lit = ratio * count
    full_leds = int(math.floor(exact_lit))
    fractional = exact_lit - full_leds

    floor_f = min_pct / 100.0
    ceil_f = max_pct / 100.0

    leds: list[RGB] = []
    for idx in range(count):
        if idx < full_leds:
            leds.append(full_color)
        elif idx == full_leds and fractional > 0.01:
            if min_pct <= 0 and max_pct >= 100:
                leds.append(apply_gamma_intensity(base_color, fractional))
            else:
                eff = floor_f + (ceil_f - floor_f) * (fractional**2.2)
                leds.append(
                    (
                        max(0, min(255, int(round(base_color[0] * eff)))),
                        max(0, min(255, int(round(base_color[1] * eff)))),
                        max(0, min(255, int(round(base_color[2] * eff)))),
                    )
                )
        else:
            leds.append(empty_color)

    return EffectOutput(leds=leds, requires_animation=False)
