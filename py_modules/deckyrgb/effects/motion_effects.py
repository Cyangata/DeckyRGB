"""Additional smooth motion & organic lighting effects for DeckyRGB.

Includes:
- Spectrum Cycle: full-device unison HSV spectrum cycle.
- Chase: crisp smooth runner looping across the LED strip.
- Chase Fade: comet head with smooth fading trail looping across the strip.
- Random Flicker: deterministic, smooth per-LED organic flicker.
- Cyclop: 3-LED glowing eye sweeping back and forth from corner to corner.
- Light Thread (DeckyRGB exclusive): hybrid of Chase Fade & Fade — multiple
  soft, irregular luminous ribbons gliding and breathing across the strip.
"""

from __future__ import annotations

import colorsys
import math

from deckyrgb.constants import GAMMA_CORRECTION
from deckyrgb.effects.base import BLACK, RGB, EffectOutput, hex_to_rgb


def _clamp_speed(speed: int) -> int:
    return max(1, min(100, int(round(speed))))


def _map_speed_period(speed: int, slow_s: float, mid_s: float, fast_s: float) -> float:
    """Piecewise linear map: speed=1 -> slow_s, speed=50 -> mid_s, speed=100 -> fast_s."""
    sp = _clamp_speed(speed)
    if sp <= 50:
        return slow_s - ((sp - 1) / 49.0) * (slow_s - mid_s)
    return mid_s - ((sp - 50) / 50.0) * (mid_s - fast_s)


def _scale_with_floor(
    base: RGB,
    normalized: float,
    min_brightness_pct: int,
    max_brightness_pct: int = 100,
) -> RGB:
    """Apply perceptual gamma to normalized [0..1] between min_brightness_pct and max_brightness_pct."""
    v = max(0.0, min(1.0, normalized))
    max_pct = max(0, min(100, int(round(max_brightness_pct))))
    min_pct = min(max_pct, max(0, min(100, int(round(min_brightness_pct)))))
    floor_f = min_pct / 100.0
    ceil_f = max_pct / 100.0
    eff = floor_f + (ceil_f - floor_f) * (v**GAMMA_CORRECTION)
    if eff <= 0.0:
        return BLACK
    return (
        max(0, min(255, int(round(base[0] * eff)))),
        max(0, min(255, int(round(base[1] * eff)))),
        max(0, min(255, int(round(base[2] * eff)))),
    )


def _hash01(idx: int, step: int) -> float:
    """Fast deterministic pseudo-random float in [0.0, 1.0] for (led_index, time_step)."""
    n = ((idx + 1) * 374761393 + (step + 1) * 668265263) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    n = n ^ (n >> 16)
    return (n & 0xFFFFFF) / float(0xFFFFFF)


def render_spectrum_cycle(
    led_count: int,
    elapsed_s: float,
    speed: int = 50,
) -> EffectOutput:
    """Cycle all LEDs together smoothly through the full 360-degree HSV spectrum."""
    count = max(1, led_count)
    cycle_s = _map_speed_period(speed, slow_s=24.0, mid_s=8.0, fast_s=1.5)
    hue = (elapsed_s / cycle_s) % 1.0
    r, g, b = colorsys.hsv_to_rgb(hue, 1.0, 1.0)
    color: RGB = (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))
    return EffectOutput(leds=[color] * count, requires_animation=True)


def render_chase(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
    max_brightness_pct: int = 100,
) -> EffectOutput:
    """Crisp single-head runner gliding across the strip in a seamless loop."""
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    period_s = _map_speed_period(speed, slow_s=5.0, mid_s=1.6, fast_s=0.45)

    if count == 1:
        phase = (elapsed_s / period_s) % 1.0
        val = 1.0 if phase < 0.5 else 0.0
        return EffectOutput(
            leds=[_scale_with_floor(base, val, min_brightness_pct, max_brightness_pct)],
            requires_animation=True,
        )

    pos = ((elapsed_s / period_s) % 1.0) * count
    leds: list[RGB] = []
    for idx in range(count):
        dist = min((idx - pos) % count, (pos - idx) % count)
        intensity = max(0.0, 1.0 - (dist / 0.85))
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct, max_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_chase_fade(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
    max_brightness_pct: int = 100,
) -> EffectOutput:
    """Bright comet head with a smooth fading trail looping continuously along the strip."""
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    period_s = _map_speed_period(speed, slow_s=5.5, mid_s=1.8, fast_s=0.5)

    if count == 1:
        phase = (elapsed_s / period_s) % 1.0
        val = (phase / 0.15) if phase < 0.15 else max(0.0, 1.0 - ((phase - 0.15) / 0.85)) ** 1.6
        return EffectOutput(
            leds=[_scale_with_floor(base, val, min_brightness_pct, max_brightness_pct)],
            requires_animation=True,
        )

    pos = ((elapsed_s / period_s) % 1.0) * count
    tail_len = max(2.2, count * 0.50)
    leds: list[RGB] = []
    for idx in range(count):
        behind = (pos - idx) % count
        ahead = (idx - pos) % count
        if min(behind, ahead) <= 0.45:
            intensity = 1.0
        elif ahead < 0.85:
            intensity = max(0.0, 1.0 - ((ahead - 0.45) / 0.40))
        elif behind <= tail_len:
            # _scale_with_floor applies perceptual gamma (~2.2), giving a smooth exponential tail
            intensity = max(0.0, 1.0 - ((behind - 0.45) / max(0.5, tail_len - 0.45)))
        else:
            intensity = 0.0
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct, max_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_random_flicker(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
    max_brightness_pct: int = 100,
) -> EffectOutput:
    """Organic per-LED pseudo-random flicker with smooth cosine interpolation."""
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    sp = _clamp_speed(speed)
    rate_hz = 1.5 + ((sp - 1) / 49.0) * 5.0 if sp <= 50 else 6.5 + ((sp - 50) / 50.0) * 9.5

    leds: list[RGB] = []
    for idx in range(count):
        stagger = _hash01(idx, 99991)
        t = elapsed_s * rate_hz + stagger * 7.0
        step = int(math.floor(t))
        frac = t - step
        # Cosine smoothstep avoids harsh 1-frame jitter while staying lively
        blend = 0.5 * (1.0 - math.cos(math.pi * frac))
        v0 = _hash01(idx, step)
        v1 = _hash01(idx, step + 1)
        raw = v0 + (v1 - v0) * blend
        intensity = raw**1.35
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct, max_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_cyclop(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
    max_brightness_pct: int = 100,
) -> EffectOutput:
    """3-LED glowing eye sweeping back and forth from corner to corner in a loop."""
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    period_s = _map_speed_period(speed, slow_s=6.5, mid_s=2.2, fast_s=0.6)

    phase = (elapsed_s % period_s) / period_s
    # Smooth ping-pong [0.0 -> 1.0 -> 0.0]
    u = 0.5 * (1.0 - math.cos(2.0 * math.pi * phase))

    if count == 1:
        return EffectOutput(
            leds=[_scale_with_floor(base, u, min_brightness_pct, max_brightness_pct)],
            requires_animation=True,
        )

    if count == 2:
        center = u
        leds = [
            _scale_with_floor(base, max(0.0, 1.0 - abs(idx - center)), min_brightness_pct, max_brightness_pct)
            for idx in range(2)
        ]
        return EffectOutput(leds=leds, requires_animation=True)

    # For count >= 4, center sweeps [1.0 .. count - 2.0] so the 3 LEDs kiss both corners cleanly.
    # For count == 3, sweep [0.0 .. 2.0] so the eye visibly glides across the 3 LEDs.
    if count >= 4:
        center = 1.0 + u * float(count - 3)
    else:
        center = u * 2.0

    leds = []
    for idx in range(count):
        d = abs(idx - center)
        if d <= 0.55:
            intensity = 1.0
        elif d <= 1.25:
            # Side LEDs of the 3-LED eye remain clearly lit (0.65..1.0)
            intensity = 1.0 - ((d - 0.55) / 0.70) * 0.35
        elif d < 1.85:
            # Soft anti-aliased edge beyond the 3 LEDs
            intensity = 0.65 * (1.0 - (d - 1.25) / 0.60)
        else:
            intensity = 0.0
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct, max_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_light_thread(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
    max_brightness_pct: int = 100,
    wave_density: int = 50,
) -> EffectOutput:
    """Flamé (DeckyRGB exclusive): ultra-soft, gently irregular rolling waves of light.

    `wave_density` [0..100] controls how frequent and closely spaced the soft waves are
    (0% = wide slow swells, 50% = continuous multiple waves, 100% = dense rolling ripples).
    """
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    sp = _clamp_speed(speed)
    density = max(0, min(100, int(round(wave_density))))
    # Wave continuity multiplier: 0% -> 0.85x, 50% -> 2.15x (more frequent waves), 100% -> 3.80x
    density_scale = (
        0.85 + (density / 50.0) * 1.30
        if density <= 50
        else 2.15 + ((density - 50) / 50.0) * 1.65
    )

    rate = 0.25 + ((sp - 1) / 49.0) * 0.75 if sp <= 50 else 1.0 + ((sp - 50) / 50.0) * 1.4
    t = elapsed_s * rate

    if count == 1:
        f_mul = 0.65 + 0.70 * (density / 100.0)
        w = (
            0.55 * math.sin(2.0 * math.pi * (t * 0.28 * f_mul))
            + 0.28 * math.sin(2.0 * math.pi * (t * 0.45 * f_mul) + 1.3)
            + 0.17 * math.sin(2.0 * math.pi * (t * 0.18 * f_mul) + 2.7)
        )
        norm = max(0.0, min(1.0, (w + 1.0) * 0.5))
        soft = 0.36 + 0.64 * (0.5 * (1.0 - math.cos(math.pi * norm)))
        return EffectOutput(
            leds=[_scale_with_floor(base, soft, min_brightness_pct, max_brightness_pct)],
            requires_animation=True,
        )

    leds: list[RGB] = []
    span = max(float(count), 6.0)
    t_wave = t * (0.75 + 0.45 * (density / 100.0))
    for idx in range(count):
        x = idx / span
        # Three smooth waves with irrational ratios & configurable continuity density
        w1 = math.sin(2.0 * math.pi * (x * 1.25 * density_scale - t_wave * 0.30))
        w2 = math.sin(2.0 * math.pi * (x * 2.02 * density_scale - t_wave * 0.43) + 1.25)
        w3 = math.sin(2.0 * math.pi * (x * 0.72 * density_scale - t_wave * 0.19) + 2.85)
        combined = 0.54 * w1 + 0.29 * w2 + 0.17 * w3
        norm = max(0.0, min(1.0, (combined + 1.0) * 0.5))
        soft = 0.36 + 0.64 * (0.5 * (1.0 - math.cos(math.pi * norm)))
        leds.append(_scale_with_floor(base, soft, min_brightness_pct, max_brightness_pct))

    return EffectOutput(leds=leds, requires_animation=True)


# Official LGBTIQ+ 6-color Pride flag calibrated for pure RGB LED diodes
_PRIDE_STRIPE_COLORS: tuple[RGB, ...] = (
    (255, 0, 0),      # Red
    (255, 79, 0),     # Orange (#FF4F00)
    (255, 222, 33),   # Yellow (#FFDE21)
    (0, 255, 0),      # Green
    (0, 0, 255),      # Blue
    (127, 0, 255),    # Violet (#7F00FF)
)

# Trans Pride repeating 9-LED pattern: 3 sky-blue, 3 saturated pastel pink, 3 white
_TRANS_SKY_BLUE: RGB = (91, 206, 250)     # #5BCEFA
_TRANS_PASTEL_PINK: RGB = (255, 55, 140)  # #FF378C (saturated for clear LED contrast)
_TRANS_WHITE: RGB = (255, 255, 255)       # #FFFFFF
_TRANS_PRIDE_TAPE: tuple[RGB, ...] = (
    _TRANS_SKY_BLUE,
    _TRANS_SKY_BLUE,
    _TRANS_SKY_BLUE,
    _TRANS_PASTEL_PINK,
    _TRANS_PASTEL_PINK,
    _TRANS_PASTEL_PINK,
    _TRANS_WHITE,
    _TRANS_WHITE,
    _TRANS_WHITE,
)


def _sample_cyclic_palette(palette: tuple[RGB, ...], pos: float) -> RGB:
    """Smoothly sample a cyclic RGB palette at continuous floating-point index `pos`."""
    n = len(palette)
    wrapped = pos % n
    i0 = int(math.floor(wrapped)) % n
    i1 = (i0 + 1) % n
    frac = wrapped - math.floor(wrapped)
    # Cosine ease for silky transitions across stripe boundaries
    t = 0.5 * (1.0 - math.cos(math.pi * frac))
    r0, g0, b0 = palette[i0]
    r1, g1, b1 = palette[i1]
    return (
        max(0, min(255, int(round(r0 + (r1 - r0) * t)))),
        max(0, min(255, int(round(g0 + (g1 - g0) * t)))),
        max(0, min(255, int(round(b0 + (b1 - b0) * t)))),
    )


def render_pride(
    led_count: int,
    elapsed_s: float,
    speed: int = 50,
) -> EffectOutput:
    """LGBTIQ+ Pride flag colors gliding smoothly along the LED strip."""
    count = max(1, led_count)
    period_s = _map_speed_period(speed, slow_s=18.0, mid_s=6.0, fast_s=1.5)
    n = len(_PRIDE_STRIPE_COLORS)
    shift = (elapsed_s / period_s) * n

    if count == 1:
        return EffectOutput(
            leds=[_sample_cyclic_palette(_PRIDE_STRIPE_COLORS, shift)],
            requires_animation=True,
        )

    leds: list[RGB] = []
    # Spread the 6 pride stripes smoothly across the device (at least 1 LED per stripe on long strips)
    step = float(n) / float(max(count, n))
    for idx in range(count):
        pos = idx * step - shift
        leds.append(_sample_cyclic_palette(_PRIDE_STRIPE_COLORS, pos))
    return EffectOutput(leds=leds, requires_animation=True)


def render_trans_pride(
    led_count: int,
    elapsed_s: float,
    speed: int = 50,
) -> EffectOutput:
    """Trans Pride flag: 3 sky-blue, 3 pastel pink, 3 white LEDs moving smoothly along the strip."""
    count = max(1, led_count)
    sp = _clamp_speed(speed)
    # Travel speed in LEDs per second: speed=50 -> 2.4 LEDs/s, speed=1 -> 0.5, speed=100 -> 7.5
    leds_per_s = 0.5 + ((sp - 1) / 49.0) * 1.9 if sp <= 50 else 2.4 + ((sp - 50) / 50.0) * 5.1
    shift = elapsed_s * leds_per_s

    leds: list[RGB] = []
    for idx in range(count):
        pos = idx - shift
        leds.append(_sample_cyclic_palette(_TRANS_PRIDE_TAPE, pos))
    return EffectOutput(leds=leds, requires_animation=True)


def render_random_rainbow(
    led_count: int,
    elapsed_s: float,
    speed: int = 50,
    saturation: int = 100,
) -> EffectOutput:
    """Each LED smoothly shifts to random colors independently without ever darkening.

    Interpolates along the shortest hue arc in HSV space at constant V = 1.0 so LEDs
    stay continuously luminous at the user's chosen saturation and brightness.
    """
    count = max(1, led_count)
    sat = max(0, min(100, int(round(saturation)))) / 100.0
    sp = _clamp_speed(speed)
    rate_hz = 0.20 + ((sp - 1) / 49.0) * 0.70 if sp <= 50 else 0.90 + ((sp - 50) / 50.0) * 2.10

    leds: list[RGB] = []
    for idx in range(count):
        stagger = _hash01(idx, 77773)
        t = elapsed_s * rate_hz + stagger * 11.0
        step = int(math.floor(t))
        frac = t - step
        blend = 0.5 * (1.0 - math.cos(math.pi * frac))

        h0 = _hash01(idx, step * 17 + 3)
        h1 = _hash01(idx, (step + 1) * 17 + 3)
        # Shortest-arc angular hue interpolation on [0.0, 1.0)
        delta = (h1 - h0 + 0.5) % 1.0 - 0.5
        hue = (h0 + delta * blend) % 1.0

        r, g, b = colorsys.hsv_to_rgb(hue, sat, 1.0)
        leds.append((int(round(r * 255)), int(round(g * 255)), int(round(b * 255))))

    return EffectOutput(leds=leds, requires_animation=True)
