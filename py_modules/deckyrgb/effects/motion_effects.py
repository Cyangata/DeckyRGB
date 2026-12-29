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


def _scale_with_floor(base: RGB, normalized: float, min_brightness_pct: int) -> RGB:
    """Apply perceptual gamma to normalized [0..1] above a min_brightness_pct [0..100] floor."""
    v = max(0.0, min(1.0, normalized))
    min_pct = max(0, min(100, int(round(min_brightness_pct))))
    floor_f = min_pct / 100.0
    eff = floor_f + (1.0 - floor_f) * (v**GAMMA_CORRECTION)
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
) -> EffectOutput:
    """Crisp single-head runner gliding across the strip in a seamless loop."""
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    period_s = _map_speed_period(speed, slow_s=5.0, mid_s=1.6, fast_s=0.45)

    if count == 1:
        phase = (elapsed_s / period_s) % 1.0
        val = 1.0 if phase < 0.5 else 0.0
        return EffectOutput(
            leds=[_scale_with_floor(base, val, min_brightness_pct)],
            requires_animation=True,
        )

    pos = ((elapsed_s / period_s) % 1.0) * count
    leds: list[RGB] = []
    for idx in range(count):
        dist = min((idx - pos) % count, (pos - idx) % count)
        intensity = max(0.0, 1.0 - (dist / 0.85))
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_chase_fade(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
) -> EffectOutput:
    """Bright comet head with a smooth fading trail looping continuously along the strip."""
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    period_s = _map_speed_period(speed, slow_s=5.5, mid_s=1.8, fast_s=0.5)

    if count == 1:
        phase = (elapsed_s / period_s) % 1.0
        val = (phase / 0.15) if phase < 0.15 else max(0.0, 1.0 - ((phase - 0.15) / 0.85)) ** 1.6
        return EffectOutput(
            leds=[_scale_with_floor(base, val, min_brightness_pct)],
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
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_random_flicker(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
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
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_cyclop(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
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
            leds=[_scale_with_floor(base, u, min_brightness_pct)],
            requires_animation=True,
        )

    if count == 2:
        center = u
        leds = [
            _scale_with_floor(base, max(0.0, 1.0 - abs(idx - center)), min_brightness_pct)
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
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct))
    return EffectOutput(leds=leds, requires_animation=True)


def render_light_thread(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
) -> EffectOutput:
    """Flamé (DeckyRGB exclusive): hybrid of Chase Fade, Fade, and Random Flicker.

    Weaves three softly breathing, organically spaced luminous filaments together
    with smooth per-LED random flicker shimmer over a luminous base so the strip
    resembles an irregular slub-yarn thread of light that never goes overly dark.
    """
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    sp = _clamp_speed(speed)
    rate = 0.25 + ((sp - 1) / 49.0) * 0.75 if sp <= 50 else 1.0 + ((sp - 50) / 50.0) * 1.4
    t = elapsed_s * rate
    flicker_hz = 1.4 + ((sp - 1) / 49.0) * 3.6 if sp <= 50 else 5.0 + ((sp - 50) / 50.0) * 6.5

    if count == 1:
        w1 = 0.5 + 0.5 * math.sin(t * 1.35)
        w2 = 0.5 + 0.5 * math.sin(t * 2.18 + 1.4)
        ft = elapsed_s * flicker_hz
        fstep = int(math.floor(ft))
        fblend = 0.5 * (1.0 - math.cos(math.pi * (ft - fstep)))
        flick = _hash01(0, fstep) + (_hash01(0, fstep + 1) - _hash01(0, fstep)) * fblend
        val = 0.45 + 0.55 * (0.45 * w1 + 0.25 * w2 + 0.30 * flick)
        return EffectOutput(
            leds=[_scale_with_floor(base, val, min_brightness_pct)],
            requires_animation=True,
        )

    # Three organic ribbons: (travel_speed, phase_offset, gaussian_sigma, fade_freq, fade_phase, min_amp)
    filaments = (
        (0.240, 0.00, 0.175, 1.15, 0.0, 0.58),
        (0.387, 0.37, 0.130, 1.73, 2.1, 0.52),
        (0.151, 0.71, 0.225, 0.79, 4.3, 0.48),
    )

    active_ribbons: list[tuple[float, float, float]] = []
    for vel, p0, sigma, f_freq, f_phase, min_amp in filaments:
        pos = (p0 + t * vel) % 1.0
        breath = min_amp + (1.0 - min_amp) * (0.5 + 0.5 * math.sin(t * f_freq + f_phase))
        active_ribbons.append((pos, 2.0 * sigma * sigma, breath))

    leds: list[RGB] = []
    inv_count = 1.0 / float(count)
    for idx in range(count):
        x = idx * inv_count
        # 1. Screen-blend all three moving Chase-Fade/Fade filaments
        inv_accum = 1.0
        for pos, two_sigma_sq, breath in active_ribbons:
            raw_d = abs(x - pos)
            d = min(raw_d, 1.0 - raw_d)
            contrib = math.exp(-(d * d) / two_sigma_sq) * breath
            inv_accum *= 1.0 - min(1.0, contrib)
        ribbon_val = 1.0 - inv_accum

        # 2. Smooth per-LED Random Flicker shimmer (organic irregular slub texture)
        stagger = _hash01(idx, 99991)
        ft = elapsed_s * flicker_hz + stagger * 7.0
        fstep = int(math.floor(ft))
        fblend = 0.5 * (1.0 - math.cos(math.pi * (ft - fstep)))
        v0 = _hash01(idx, fstep)
        v1 = _hash01(idx, fstep + 1)
        flicker_val = v0 + (v1 - v0) * fblend

        # 3. Combine with a warm luminous floor (0.44) so Flamé never dips into darkness
        combined = 0.44 + 0.56 * (0.68 * ribbon_val + 0.32 * flicker_val)
        intensity = max(0.44, min(1.0, combined))
        leds.append(_scale_with_floor(base, intensity, min_brightness_pct))

    return EffectOutput(leds=leds, requires_animation=True)
