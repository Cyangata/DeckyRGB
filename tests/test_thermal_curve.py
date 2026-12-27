"""Tests for saturated HSV thermal curve, pure LED presets, and 0°C blackout."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.constants import BASIC_COLORS
from deckyrgb.effects.base import BLACK, WHITE
from deckyrgb.effects.thermal_curve import (
    COOL_BLUE,
    CRITICAL_RED,
    HOT_RED,
    WARM_YELLOW,
    evaluate_thermal_color,
    render_thermal_frame,
)


class TestThermalCurve(unittest.TestCase):
    def test_exact_pure_diode_presets(self) -> None:
        preset_map = dict(BASIC_COLORS)
        self.assertEqual(preset_map["red"], "FF0000")
        self.assertEqual(preset_map["blue"], "0000FF")
        self.assertEqual(preset_map["green"], "00FF00")
        self.assertEqual(preset_map["purple"], "7F00FF")
        self.assertEqual(preset_map["yellow"], "FF7A00")
        self.assertEqual(preset_map["orange"], "FF4F00")
        self.assertEqual(preset_map["sky_blue"], "59BDE9")
        self.assertEqual(preset_map["white"], "FFFFFF")

    def test_exact_anchor_temperatures(self) -> None:
        self.assertEqual(evaluate_thermal_color(20.0, 0.0), (WHITE, False, False))
        self.assertEqual(evaluate_thermal_color(10.0, 0.0), (WHITE, False, False))
        self.assertEqual(evaluate_thermal_color(45.0, 0.0), (COOL_BLUE, False, False))
        self.assertEqual(evaluate_thermal_color(65.0, 0.0), (WARM_YELLOW, False, False))
        self.assertEqual(evaluate_thermal_color(85.0, 0.0), (HOT_RED, False, False))
        self.assertEqual(COOL_BLUE, (0, 0, 255))
        self.assertEqual(HOT_RED, (255, 0, 0))

    def test_gaming_scenario_gpu_70_cpu_56_avg_63_is_vibrant_yellow_never_white(self) -> None:
        # Avg(70, 56) = 63°C -> must be saturated warm yellow (high R, high G, B == 0)
        avg_rgb, _, err = evaluate_thermal_color(63.0, 0.0)
        self.assertFalse(err)
        self.assertGreaterEqual(avg_rgb[0], 200)
        self.assertGreaterEqual(avg_rgb[1], 200)
        self.assertEqual(avg_rgb[2], 0)

        # Midpoint 56°C -> must remain 100% saturated (at least one channel == 0), never pastel white!
        cpu_rgb, _, _ = evaluate_thermal_color(56.0, 0.0)
        self.assertEqual(min(cpu_rgb), 0, f"Expected 100% saturation at 56°C, got {cpu_rgb}")

        # GPU 70°C -> warm amber/yellow-orange (R == 255, G > 120, B == 0)
        gpu_rgb, _, _ = evaluate_thermal_color(70.0, 0.0)
        self.assertEqual(gpu_rgb[0], 255)
        self.assertGreater(gpu_rgb[1], 120)
        self.assertEqual(gpu_rgb[2], 0)

    def test_critical_95c_blinks_red(self) -> None:
        on_color, fast_on, err_on = evaluate_thermal_color(95.0, 0.05)
        off_color, fast_off, err_off = evaluate_thermal_color(95.0, 0.25)
        self.assertEqual(on_color, CRITICAL_RED)
        self.assertEqual(off_color, BLACK)
        self.assertTrue(fast_on)
        self.assertTrue(fast_off)
        self.assertFalse(err_on or err_off)

    def test_zero_and_invalid_readings_turn_off_and_flag_toast(self) -> None:
        for bad_val in (0.0, -5.0, None, math.nan, math.inf):
            out = render_thermal_frame(4, bad_val, 1.0)
            self.assertEqual(out.leds, [BLACK] * 4)
            self.assertTrue(out.thermal_error)
            self.assertFalse(out.requires_animation)


if __name__ == "__main__":
    unittest.main()
