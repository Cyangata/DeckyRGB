"""Unit tests for v1.2.6 motion & organic lighting modes and Steam download animations."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.effects.base import BLACK, rainbow_frame
from deckyrgb.effects.motion_effects import (
    _TRANS_PASTEL_PINK,
    _TRANS_SKY_BLUE,
    _TRANS_WHITE,
    render_chase,
    render_chase_fade,
    render_cyclop,
    render_light_thread,
    render_pride,
    render_random_flicker,
    render_random_rainbow,
    render_spectrum_cycle,
    render_trans_pride,
)
from deckyrgb.storage.atomic_store import AtomicConfigStore, default_device_config, default_settings
from deckyrgb.telemetry.hwmon_sensors import ThermalSnapshot
from deckyrgb.telemetry.steam_downloads import DownloadState


class TestMotionEffects(unittest.TestCase):
    def test_spectrum_cycle_unison_and_changes_over_time(self) -> None:
        f0 = render_spectrum_cycle(8, 0.0, speed=50)
        f1 = render_spectrum_cycle(8, 2.5, speed=50)
        self.assertTrue(f0.requires_animation)
        self.assertEqual(len(set(f0.leds)), 1)
        self.assertEqual(len(set(f1.leds)), 1)
        self.assertNotEqual(f0.leds[0], f1.leds[0])

    def test_chase_and_chase_fade_respect_min_brightness_and_animate(self) -> None:
        c0 = render_chase(8, 0.0, "0000FF", speed=50, min_brightness_pct=20)
        c1 = render_chase(8, 0.6, "0000FF", speed=50, min_brightness_pct=20)
        self.assertEqual(len(c0.leds), 8)
        self.assertNotEqual(c0.leds, c1.leds)
        # Every LED must be at least 20% (~51) when min_brightness_pct=20
        self.assertTrue(all(b >= 50 for (_, _, b) in c0.leds))

        cf = render_chase_fade(8, 0.4, "FF0000", speed=50, min_brightness_pct=0)
        self.assertEqual(len(cf.leds), 8)
        self.assertTrue(any(r == 0 for (r, _, _) in cf.leds))
        self.assertTrue(any(r > 200 for (r, _, _) in cf.leds))

    def test_random_flicker_varies_across_leds_and_time(self) -> None:
        rf0 = render_random_flicker(10, 0.0, "00FF00", speed=50, min_brightness_pct=10)
        rf1 = render_random_flicker(10, 0.35, "00FF00", speed=50, min_brightness_pct=10)
        self.assertEqual(len(rf0.leds), 10)
        self.assertGreater(len(set(rf0.leds)), 1)
        self.assertNotEqual(rf0.leds, rf1.leds)
        self.assertTrue(all(g >= 25 for (_, g, _) in rf0.leds))

    def test_cyclop_sweeps_3_leds_corner_to_corner_in_loop(self) -> None:
        # At t=0.0 (phase 0.0, u=0.0), center=1.0 -> LEDs 0,1,2 are brightly lit at left corner
        left = render_cyclop(10, 0.0, "FF0000", speed=50, min_brightness_pct=0)
        self.assertGreater(left.leds[0][0], 100)
        self.assertEqual(left.leds[1], (255, 0, 0))
        self.assertGreater(left.leds[2][0], 100)
        self.assertEqual(left.leds[9], BLACK)

        # At t=1.1s (half period for speed=50 -> period=2.2s, u=1.0), center=8.0 -> LEDs 7,8,9 lit at right corner
        right = render_cyclop(10, 1.1, "FF0000", speed=50, min_brightness_pct=0)
        self.assertEqual(right.leds[0], BLACK)
        self.assertGreater(right.leds[7][0], 100)
        self.assertEqual(right.leds[8], (255, 0, 0))
        self.assertGreater(right.leds[9][0], 100)

        # Full loop at t=2.2s returns to left corner
        back = render_cyclop(10, 2.2, "FF0000", speed=50, min_brightness_pct=0)
        self.assertEqual(back.leds, left.leds)

    def test_light_thread_organic_multi_led_ribbon_all_counts(self) -> None:
        for count in (1, 2, 8, 17):
            f0 = render_light_thread(count, 0.5, "59BDE9", speed=50, min_brightness_pct=0)
            f1 = render_light_thread(count, 1.8, "59BDE9", speed=50, min_brightness_pct=0)
            self.assertEqual(len(f0.leds), count)
            self.assertTrue(f0.requires_animation)
            self.assertNotEqual(f0.leds, f1.leds)

        # Ultra-soft Flamé wave: smooth gentle frame-to-frame steps (never aggressive) & calm luminous valleys
        prev = render_light_thread(12, 0.0, "FFFFFF", speed=50, min_brightness_pct=0).leds
        max_frame_jump = 0
        min_val = 255
        max_val = 0
        for step in range(1, 50):
            cur = render_light_thread(12, step * 0.04, "FFFFFF", speed=50, min_brightness_pct=0).leds
            for (r0, _, _), (r1, _, _) in zip(prev, cur):
                max_frame_jump = max(max_frame_jump, abs(r1 - r0))
                min_val = min(min_val, r1)
                max_val = max(max_val, r1)
            prev = cur
        # Never jarring: frame-to-frame jump at 25 FPS stays gentle (<= 22/255) and never goes pitch black
        self.assertLessEqual(max_frame_jump, 22)
        self.assertGreaterEqual(min_val, 20)
        self.assertGreater(max_val - min_val, 60)

    def test_pride_and_trans_pride_flags_render_and_move_smoothly(self) -> None:
        # Pride: 6-color LGBTIQ+ flag moves smoothly across LEDs
        p0 = render_pride(6, 0.0, speed=50)
        p1 = render_pride(6, 1.5, speed=50)
        self.assertTrue(p0.requires_animation)
        self.assertEqual(len(set(p0.leds)), 6)
        self.assertNotEqual(p0.leds, p1.leds)

        # Trans Pride: exact 3 sky-blue, 3 saturated pink, 3 white moving smoothly along the strip
        t0 = render_trans_pride(9, 0.0, speed=50)
        t1 = render_trans_pride(9, 1.0, speed=50)
        self.assertTrue(t0.requires_animation)
        self.assertEqual(t0.leds[0:3], [_TRANS_SKY_BLUE] * 3)
        self.assertEqual(t0.leds[3:6], [_TRANS_PASTEL_PINK] * 3)
        self.assertEqual(t0.leds[6:9], [_TRANS_WHITE] * 3)
        # Pink must be clearly saturated (not washed-out white)
        self.assertGreater(_TRANS_PASTEL_PINK[0], 240)
        self.assertLess(_TRANS_PASTEL_PINK[1], 80)
        self.assertNotEqual(t0.leds, t1.leds)

    def test_max_brightness_and_flame_wave_density(self) -> None:
        from deckyrgb.effects.download_bar import render_download_bar
        from deckyrgb.effects.sinusoidal_pulse import render_sinusoidal_pulse

        # Download bar with min=20%, max=60% on pure red
        bar = render_download_bar(10, 50.0, "FF0000", min_brightness_pct=20, max_brightness_pct=60)
        self.assertEqual(bar.leds[0], (153, 0, 0))  # 60% of 255
        self.assertEqual(bar.leds[9], (51, 0, 0))   # 20% of 255

        # Sinusoidal pulse capped at max_brightness=50%, min=10%
        peak = render_sinusoidal_pulse(4, 2.0, "0000FF", full_period_s=4.0, min_brightness_pct=10, max_brightness_pct=50)
        trough = render_sinusoidal_pulse(4, 0.0, "0000FF", full_period_s=4.0, min_brightness_pct=10, max_brightness_pct=50)
        self.assertEqual(peak.leds[0], (0, 0, 128))
        self.assertEqual(trough.leds[0], (0, 0, 26))

        # Flamé wave_density 0% vs 100% produces distinct wave profiles and respects max_brightness
        sparse = render_light_thread(16, 1.0, "FFFFFF", speed=50, min_brightness_pct=0, max_brightness_pct=70, wave_density=0)
        dense = render_light_thread(16, 1.0, "FFFFFF", speed=50, min_brightness_pct=0, max_brightness_pct=70, wave_density=100)
        self.assertNotEqual(sparse.leds, dense.leds)
        self.assertTrue(all(r <= 179 for (r, _, _) in dense.leds))

        # Store persistence for max_brightness & wave_density
        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            self.assertEqual(store.data["download_effect"]["max_brightness"], 100)
            self.assertEqual(store.data["download_effect"]["wave_density"], 50)
            store.update_top_level({"download_effect": {"max_brightness": 80, "wave_density": 75}})
            self.assertEqual(store.data["download_effect"]["max_brightness"], 80)
            self.assertEqual(store.data["download_effect"]["wave_density"], 75)
            store.update_device_config("ram_0", {"max_brightness": 65, "wave_density": 90})
            self.assertEqual(store.get_device_config("ram_0")["max_brightness"], 65)
            self.assertEqual(store.get_device_config("ram_0")["wave_density"], 90)

    def test_random_rainbow_never_darkens_and_rainbow_saturation_works(self) -> None:
        # Random Rainbow: every LED stays at V=100% (max RGB channel == 255) across all timestamps & saturations
        for sat in (0, 50, 100):
            f0 = render_random_rainbow(12, 0.0, speed=50, saturation=sat)
            f1 = render_random_rainbow(12, 1.4, speed=50, saturation=sat)
            self.assertEqual(len(f0.leds), 12)
            for rgb in f0.leds + f1.leds:
                self.assertEqual(max(rgb), 255)
            if sat == 0:
                self.assertTrue(all(rgb == (255, 255, 255) for rgb in f0.leds))
            else:
                self.assertGreater(len(set(f0.leds)), 3)
                self.assertNotEqual(f0.leds, f1.leds)

        # Standard Rainbow respects saturation 0% (white) vs 50% (pastel) vs 100% (vivid)
        rb_white = rainbow_frame(8, 1.0, cycle_s=6.0, saturation=0)
        self.assertTrue(all(rgb == (255, 255, 255) for rgb in rb_white))
        rb_pastel = rainbow_frame(8, 1.0, cycle_s=6.0, saturation=50)
        self.assertTrue(all(min(rgb) >= 120 and max(rgb) == 255 for rgb in rb_pastel))
        rb_vivid = rainbow_frame(8, 1.0, cycle_s=6.0, saturation=100)
        self.assertTrue(any(min(rgb) == 0 for rgb in rb_vivid))

    def test_download_effect_speed_persists_and_controls_animation_rate(self) -> None:
        sm = LightingStateMachine()
        thermal = ThermalSnapshot(cpu_c=45.0, gpu_c=45.0, average_c=45.0)
        dl_on = DownloadState(active=True, percent=50.0, source="cef")
        dev_cfg = default_device_config()
        dev_cfg["steamos_linked"] = True

        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            self.assertEqual(store.data["download_effect"]["speed"], 50)
            store.update_top_level({"download_effect": {"style": "pulse", "speed": 100}})
            self.assertEqual(store.data["download_effect"]["speed"], 100)
            store.update_top_level({"download_effect": {"speed": 0}})
            self.assertEqual(store.data["download_effect"]["speed"], 1)

            # Compare slow (speed=1) vs fast (speed=100) at t=0.5s after download start
            store.update_top_level({"download_effect": {"style": "pulse", "color_hex": "FFFFFF", "speed": 1}})
            sm_slow = LightingStateMachine()
            sm_slow.evaluate_device("d", 4, False, dev_cfg, store.data, dl_on, thermal, 0.0)
            ev_slow = sm_slow.evaluate_device("d", 4, False, dev_cfg, store.data, dl_on, thermal, 0.5)

            store.update_top_level({"download_effect": {"style": "pulse", "color_hex": "FFFFFF", "speed": 100}})
            sm_fast = LightingStateMachine()
            sm_fast.evaluate_device("d", 4, False, dev_cfg, store.data, dl_on, thermal, 0.0)
            ev_fast = sm_fast.evaluate_device("d", 4, False, dev_cfg, store.data, dl_on, thermal, 0.5)

            # At t=0.5s, speed=100 (period=1.0s) is at peak (255), while speed=1 (period=10.0s) is still low
            self.assertGreater(ev_fast.output.leds[0][0], ev_slow.output.leds[0][0] + 150)

    def test_state_machine_and_store_support_all_new_modes_and_download_styles(self) -> None:
        sm = LightingStateMachine()
        thermal = ThermalSnapshot(cpu_c=45.0, gpu_c=45.0, average_c=45.0)
        dl_off = DownloadState(active=False, percent=0.0, source="none")
        dl_on = DownloadState(active=True, percent=40.0, source="cef")

        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            for mode in (
                "spectrum_cycle",
                "random_rainbow",
                "chase_fade",
                "chase",
                "random_flicker",
                "cyclop",
                "light_thread",
                "pride",
                "trans_pride",
            ):
                store.update_device_config("ram_0", {"mode": mode, "color_hex": "0005FF", "speed": 60, "saturation": 75})
                cfg = store.get_device_config("ram_0")
                self.assertEqual(cfg["mode"], mode)
                self.assertEqual(cfg["saturation"], 75)
                ev = sm.evaluate_device("ram_0", 8, False, cfg, store.data, dl_off, thermal, 1.25)
                self.assertIsNone(ev.active_override)
                self.assertTrue(ev.output.requires_animation)
                self.assertEqual(len(ev.output.leds), 8)

            dev_cfg = default_device_config()
            dev_cfg["steamos_linked"] = True
            for style in ("chase_fade", "chase", "random_flicker", "cyclop", "light_thread"):
                store.update_top_level({"download_effect": {"style": style, "color_hex": "59BDE9"}})
                self.assertEqual(store.data["download_effect"]["style"], style)
                ev = sm.evaluate_device("ram_0", 8, False, dev_cfg, store.data, dl_on, thermal, 2.0)
                self.assertEqual(ev.active_override, f"download_{style}")
                self.assertTrue(ev.output.requires_animation)

                # Single-LED device still obeys mandatory sinusoidal fallback
                ev_1 = sm.evaluate_device("mouse_0", 1, False, dev_cfg, store.data, dl_on, thermal, 2.0)
                self.assertEqual(ev_1.active_override, "download_pulse")


if __name__ == "__main__":
    unittest.main()
