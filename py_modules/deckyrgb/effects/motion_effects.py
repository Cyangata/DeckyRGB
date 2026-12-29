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


# Irregular Flamé slub-yarn clusters: (cluster_size in {1,2,3}, gap_after in {1..4})
# Mostly groups of 3 and 2 LEDs, rarely 1 LED, with irregular gaps never exceeding 4 LEDs.
_FLAME_SEGMENTS: tuple[tuple[int, int], ...] = (
    (3, 2),
    (2, 4),
    (3, 1),
    (2, 3),
    (1, 2),
    (3, 3),
    (2, 2),
)


def _build_flame_layout() -> tuple[int, tuple[tuple[int, int, int], ...]]:
    """Precompute (cluster_id, start_offset, cluster_len) along the repeating Flamé tape."""
    clusters: list[tuple[int, int, int]] = []
    cursor = 0
    for cid, (clen, gap) in enumerate(_FLAME_SEGMENTS):
        clusters.append((cid, cursor, clen))
        cursor += clen + gap
    return (cursor, tuple(clusters))


_FLAME_TAPE_LEN, _FLAME_CLUSTERS = _build_flame_layout()


def render_light_thread(
    led_count: int,
    elapsed_s: float,
    color_hex: str,
    speed: int = 50,
    min_brightness_pct: int = 0,
) -> EffectOutput:
    """Flamé (DeckyRGB exclusive): irregular Chase-Fade clusters with occasional rapid flicker.

    Multiple crisp clusters of 2-3 LEDs (rarely 1, max 3) separated by irregular gaps
    of 1-4 LEDs glide smoothly along the strip like Chase Fade, occasionally triggering
    brief very rapid flickers along their journey.
    """
    count = max(1, led_count)
    base = hex_to_rgb(color_hex)
    sp = _clamp_speed(speed)
    # Linear travel speed in LEDs per second: speed=50 -> 4.5 LEDs/s, 1 -> 1.2, 100 -> 13.0
    leds_per_s = 1.2 + ((sp - 1) / 49.0) * 3.3 if sp <= 50 else 4.5 + ((sp - 50) / 50.0) * 8.5

    if count == 1:
        # Single-LED fallback: smooth Chase-Fade pulse with occasional rapid flicker burst
        phase = (elapsed_s * leds_per_s * 0.25) % 1.0
        val = (phase / 0.15) if phase < 0.15 else max(0.0, 1.0 - (phase - 0.15) / 0.85)
        win = int(math.floor(elapsed_s / 1.5))
        win_t = elapsed_s - win * 1.5
        if _hash01(0, win + 41) < 0.35 and win_t < 0.28:
            flick = 0.22 if (int(win_t * 22.0) % 2 == 0) else 1.0
            val *= flick
        return EffectOutput(
            leds=[_scale_with_floor(base, val, min_brightness_pct)],
            requires_animation=True,
        )

    travel = elapsed_s * leds_per_s
    tape_len = float(_FLAME_TAPE_LEN)

    # Precompute occasional rapid-flicker multiplier per cluster for this timestamp
    cluster_flicker: list[float] = []
    for cid, _, _ in _FLAME_CLUSTERS:
        # Each cluster checks a ~1.6s window with per-cluster stagger; ~38% chance to rapid-flicker
        win_dur = 1.4 + _hash01(cid, 307) * 0.6
        t_off = elapsed_s + _hash01(cid, 613) * 5.0
        win_idx = int(math.floor(t_off / win_dur))
        win_pos = t_off - win_idx * win_dur
        if _hash01(cid, win_idx * 31 + 7) < 0.38 and win_pos < 0.28:
            # Very rapid ~22 Hz flicker burst (sharp dip to 0.18 and snap back to 1.0)
            phase_fast = (win_pos * 22.0) % 1.0
            mult = 0.18 if phase_fast < 0.45 else 1.0
        else:
            mult = 1.0
        cluster_flicker.append(mult)

    leds: list[RGB] = []
    for idx in range(count):
        # Map LED index onto the moving repeating tape (moves forward along increasing idx)
        tape_x = (idx - travel) % tape_len
        best_intensity = 0.0

        for cid, start_i, clen in _FLAME_CLUSTERS:
            # Signed wrapped position of LED relative to this cluster's trailing tail [start .. start + clen]
            rel = (tape_x - start_i) % tape_len
            # Head is at start_i + clen - 1 (moving forward), tail fades behind start_i
            if rel < clen:
                # Inside the 1..3 LED cluster: crisp bright head with gentle Chase-Fade taper toward back
                if clen == 1:
                    val = 1.0
                else:
                    # rel = clen-1 is front head (1.0), rel = 0 is back of cluster (~0.72)
                    val = 0.72 + 0.28 * (rel / float(clen - 1))
                val *= cluster_flicker[cid]
            else:
                # Short smooth fade tail behind the cluster (<= 0.9 LEDs so gaps stay crisp & visible)
                behind = (start_i - tape_x) % tape_len
                ahead = (tape_x - (start_i + clen - 1)) % tape_len
                if ahead < 0.5:
                    val = (1.0 - ahead / 0.5) * cluster_flicker[cid]
                elif behind < 0.9:
                    val = 0.65 * (1.0 - behind / 0.9) * cluster_flicker[cid]
                else:
                    val = 0.0
            if val > best_intensity:
                best_intensity = val

        leds.append(_scale_with_floor(base, best_intensity, min_brightness_pct))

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
