"""Tests for priority state machine, Steam download override, and mandatory 1-LED fallback."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.effects.base import BLACK
from deckyrgb.storage.atomic_store import default_device_config, default_settings
from deckyrgb.telemetry.hwmon_sensors import ThermalSnapshot
from deckyrgb.telemetry.steam_downloads import DownloadState


class TestLightingStateMachine(unittest.TestCase):
    def setUp(self) -> None:
        self.sm = LightingStateMachine()
        self.settings = default_settings()
        self.thermal = ThermalSnapshot(cpu_c=50.0, gpu_c=50.0, average_c=50.0)

    def test_download_overrides_rainbow_and_restores_after(self) -> None:
        dev_cfg = default_device_config()
        dev_cfg["mode"] = "rainbow"
        dev_cfg["steamos_linked"] = True

        # Active download at 50% on 8-LED RAM stick overrides Rainbow -> Download Bar
        self.settings["download_effect"]["style"] = "bar"
        self.settings["download_effect"]["color_hex"] = "59BDE9"
        dl_active = DownloadState(active=True, percent=50.0, source="cef")
        ev_during = self.sm.evaluate_device(
            device_id="ram_1",
            led_count=8,
            has_hardware_rainbow=True,
            device_cfg=dev_cfg,
            global_settings=self.settings,
            download_state=dl_active,
            thermal_snapshot=self.thermal,
            now_monotonic=10.0,
        )
        self.assertEqual(ev_during.active_override, "download_bar")
        self.assertFalse(ev_during.use_hardware_rainbow)
        self.assertEqual(len(ev_during.output.leds), 8)
        self.assertEqual(ev_during.output.leds[:4], [(89, 189, 233)] * 4)
        self.assertEqual(ev_during.output.leds[4:], [BLACK] * 4)

        # Download ends -> exact Rainbow profile automatically restored
        dl_done = DownloadState(active=False, percent=0.0, source="cef")
        ev_after = self.sm.evaluate_device(
            device_id="ram_1",
            led_count=8,
            has_hardware_rainbow=True,
            device_cfg=dev_cfg,
            global_settings=self.settings,
            download_state=dl_done,
            thermal_snapshot=self.thermal,
            now_monotonic=15.0,
        )
        self.assertIsNone(ev_after.active_override)
        self.assertFalse(ev_after.use_hardware_rainbow)
        self.assertTrue(ev_after.output.requires_animation)
        self.assertEqual(len(ev_after.output.leds), 8)

    def test_unlinked_device_ignores_download(self) -> None:
        dev_cfg = default_device_config()
        dev_cfg["mode"] = "static"
        dev_cfg["color_hex"] = "FF0000"
        dev_cfg["steamos_linked"] = False

        dl_active = DownloadState(active=True, percent=75.0, source="cef")
        ev = self.sm.evaluate_device(
            device_id="kb_1",
            led_count=10,
            has_hardware_rainbow=False,
            device_cfg=dev_cfg,
            global_settings=self.settings,
            download_state=dl_active,
            thermal_snapshot=self.thermal,
            now_monotonic=5.0,
        )
        self.assertIsNone(ev.active_override)
        self.assertEqual(ev.output.leds, [(255, 0, 0)] * 10)

    def test_single_led_mandatory_sinusoidal_fallback(self) -> None:
        dev_cfg = default_device_config()
        dev_cfg["steamos_linked"] = True
        self.settings["download_effect"]["style"] = "bar"

        dl_active = DownloadState(active=True, percent=60.0, source="cef")
        ev = self.sm.evaluate_device(
            device_id="mouse_1",
            led_count=1,
            has_hardware_rainbow=False,
            device_cfg=dev_cfg,
            global_settings=self.settings,
            download_state=dl_active,
            thermal_snapshot=self.thermal,
            now_monotonic=100.0,
        )
        self.assertEqual(ev.active_override, "download_pulse")
        self.assertTrue(ev.output.requires_animation)
        self.assertEqual(len(ev.output.leds), 1)

    def test_suspend_blackout_has_highest_priority(self) -> None:
        dev_cfg = default_device_config()
        dev_cfg["steamos_linked"] = True
        dl_active = DownloadState(active=True, percent=80.0, source="cef")

        ev = self.sm.evaluate_device(
            device_id="ram_1",
            led_count=8,
            has_hardware_rainbow=False,
            device_cfg=dev_cfg,
            global_settings=self.settings,
            download_state=dl_active,
            thermal_snapshot=self.thermal,
            now_monotonic=20.0,
            is_suspended=True,
        )
        self.assertEqual(ev.active_override, "suspend")
        self.assertEqual(ev.output.leds, [BLACK] * 8)


if __name__ == "__main__":
    unittest.main()
