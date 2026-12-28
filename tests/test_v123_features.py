"""Unit tests for v1.2.3 features: Minimum Brightness, Backup (BETA) gate, and LocalSend hardening."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.effects.base import BLACK
from deckyrgb.effects.download_bar import render_download_bar
from deckyrgb.effects.sinusoidal_pulse import render_sinusoidal_pulse
from deckyrgb.storage.atomic_store import AtomicConfigStore, default_settings
from deckyrgb.telemetry.hwmon_sensors import ThermalSnapshot
from deckyrgb.telemetry.steam_downloads import DownloadState
from deckyrgb.updater.localsend_service import (
    SESSION_IDLE_TIMEOUT_S,
    build_export_bytes,
    validate_deckyrgb_config_payload,
)


class TestV123Features(unittest.TestCase):
    def test_download_bar_min_brightness_empty_track(self) -> None:
        # 50% progress on 10 LEDs with pure blue #0000FF
        out_zero = render_download_bar(10, 50.0, "0000FF", min_brightness_pct=0)
        self.assertEqual(out_zero.leds[0], (0, 0, 255))
        self.assertEqual(out_zero.leds[9], BLACK)

        out_floor = render_download_bar(10, 50.0, "0000FF", min_brightness_pct=40)
        # Filled LEDs remain at 100%
        self.assertEqual(out_floor.leds[0], (0, 0, 255))
        self.assertEqual(out_floor.leds[4], (0, 0, 255))
        # Empty LEDs glow at 40% (~102)
        self.assertEqual(out_floor.leds[9], (0, 0, 102))

    def test_sinusoidal_pulse_min_brightness_floor(self) -> None:
        # At t=0, cosine wave is at trough (0.0); at t=half_period, peak (1.0)
        out_trough = render_sinusoidal_pulse(4, 0.0, "FF0000", full_period_s=4.0, min_brightness_pct=25)
        self.assertEqual(out_trough.leds[0], (64, 0, 0))
        out_peak = render_sinusoidal_pulse(4, 2.0, "FF0000", full_period_s=4.0, min_brightness_pct=25)
        self.assertEqual(out_peak.leds[0], (255, 0, 0))

    def test_state_machine_applies_min_brightness_for_sinusoidal_and_downloads(self) -> None:
        sm = LightingStateMachine()
        settings = default_settings()
        settings["download_effect"]["style"] = "bar"
        settings["download_effect"]["color_hex"] = "00FF00"
        settings["download_effect"]["min_brightness"] = 20

        dev_cfg = {
            "enabled": True,
            "steamos_linked": True,
            "mode": "sinusoidal",
            "color_hex": "FF0000",
            "brightness": 100,
            "min_brightness": 50,
            "speed": 50,
            "thermal_source": "average",
        }
        thermal = ThermalSnapshot(cpu_c=50.0, gpu_c=50.0, average_c=50.0)

        # Active download -> uses download_effect.min_brightness (20% -> 51)
        dl_eval = sm.evaluate_device(
            device_id="dev1",
            led_count=10,
            has_hardware_rainbow=False,
            device_cfg=dev_cfg,
            global_settings=settings,
            download_state=DownloadState(active=True, percent=20.0, source="cef"),
            thermal_snapshot=thermal,
            now_monotonic=0.0,
        )
        self.assertEqual(dl_eval.active_override, "download_bar")
        self.assertEqual(dl_eval.output.leds[0], (0, 255, 0))
        self.assertEqual(dl_eval.output.leds[9], (0, 51, 0))

        # No download -> sinusoidal mode uses device.min_brightness (50% -> 128 at t=0 trough)
        sin_eval = sm.evaluate_device(
            device_id="dev1",
            led_count=4,
            has_hardware_rainbow=False,
            device_cfg=dev_cfg,
            global_settings=settings,
            download_state=DownloadState(active=False, percent=0.0, source="none"),
            thermal_snapshot=thermal,
            now_monotonic=0.0,
        )
        self.assertIsNone(sin_eval.active_override)
        self.assertEqual(sin_eval.output.leds[0], (128, 0, 0))

    def test_atomic_store_defaults_and_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            self.assertFalse(store.data["features"]["backup_beta_enabled"])
            self.assertEqual(store.data["download_effect"]["min_brightness"], 0)

            store.update_top_level({
                "features": {"backup_beta_enabled": True},
                "download_effect": {"min_brightness": 150},
            })
            self.assertTrue(store.data["features"]["backup_beta_enabled"])
            self.assertEqual(store.data["download_effect"]["min_brightness"], 100)

            store.update_device_config("dev1", {"min_brightness": -5})
            self.assertEqual(store.get_device_config("dev1")["min_brightness"], 0)

            store.update_device_config("dev1", {"min_brightness": 35})
            self.assertEqual(store.get_device_config("dev1")["min_brightness"], 35)

    def test_localsend_60s_timeout_and_v123_schema_validation(self) -> None:
        self.assertEqual(SESSION_IDLE_TIMEOUT_S, 60.0)
        settings = default_settings()
        settings["features"]["backup_beta_enabled"] = True
        settings["download_effect"]["min_brightness"] = 25
        settings["devices"]["dev_a"] = {
            "enabled": True,
            "steamos_linked": True,
            "mode": "sinusoidal",
            "color_hex": "0005FF",
            "brightness": 80,
            "min_brightness": 15,
            "speed": 50,
            "thermal_source": "average",
            "native_mode_name": "",
        }
        payload = build_export_bytes(settings, "1.2.3")
        ok, parsed, err = validate_deckyrgb_config_payload(payload, "1.2.3")
        self.assertTrue(ok, err)
        assert parsed is not None
        self.assertEqual(parsed["download_effect"]["min_brightness"], 25)
        self.assertEqual(parsed["devices"]["dev_a"]["min_brightness"], 15)

        # Reject invalid min_brightness (> 100)
        bad = json.loads(payload.decode("utf-8"))
        bad["settings"]["download_effect"]["min_brightness"] = 101
        ok_bad, _, _ = validate_deckyrgb_config_payload(json.dumps(bad).encode("utf-8"), "1.2.3")
        self.assertFalse(ok_bad)


if __name__ == "__main__":
    unittest.main()
