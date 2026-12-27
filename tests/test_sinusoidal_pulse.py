"""Tests for continuous sinusoidal breathing timing (1986ms half-period)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.constants import SINUSOIDAL_FULL_PERIOD_S
from deckyrgb.effects.base import BLACK
from deckyrgb.effects.sinusoidal_pulse import render_sinusoidal_pulse, sinusoidal_intensity


class TestSinusoidalPulse(unittest.TestCase):
    def test_starts_off_peaks_at_1986ms_returns_off_at_3972ms(self) -> None:
        self.assertAlmostEqual(sinusoidal_intensity(0.0), 0.0, places=6)
        self.assertAlmostEqual(sinusoidal_intensity(1.986), 1.0, places=6)
        self.assertAlmostEqual(sinusoidal_intensity(SINUSOIDAL_FULL_PERIOD_S), 0.0, places=6)

        # Midpoint rise (993ms) should be 0.5 intensity
        self.assertAlmostEqual(sinusoidal_intensity(0.993), 0.5, places=6)

    def test_render_output_colors(self) -> None:
        at_zero = render_sinusoidal_pulse(3, 0.0, "59BDE9")
        self.assertEqual(at_zero.leds, [BLACK] * 3)
        self.assertTrue(at_zero.requires_animation)

        at_peak = render_sinusoidal_pulse(3, 1.986, "59BDE9")
        self.assertEqual(at_peak.leds, [(89, 189, 233)] * 3)


if __name__ == "__main__":
    unittest.main()
