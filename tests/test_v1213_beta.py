"""Unit tests for v1.2.13-beta: Experimental semver channel, 540ms orange pause/fail flash, and shutdown blackout."""

from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.state_machine import (
    DOWNLOAD_PAUSE_FLASH_COLOR,
    DOWNLOAD_PAUSE_FLASH_DURATION_S,
    LightingStateMachine,
)
from deckyrgb.storage.atomic_store import AtomicConfigStore, default_device_config, default_settings
from deckyrgb.telemetry.hwmon_sensors import ThermalSnapshot
from deckyrgb.telemetry.power_and_hotplug import SystemEventsWatcher
from deckyrgb.telemetry.steam_downloads import DownloadState
from deckyrgb.updater.plugin_updater import _parse_semver


class TestV1213BetaFeatures(unittest.TestCase):
    def test_experimental_semver_ordering_and_store_persistence(self) -> None:
        self.assertGreater(_parse_semver("1.2.13-beta"), _parse_semver("1.2.11"))
        self.assertGreater(_parse_semver("1.2.13"), _parse_semver("1.2.13-beta"))
        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            store.update_top_level({"update_check_interval": "experimental"})
            self.assertEqual(store.data["update_check_interval"], "experimental")

    def test_download_pause_or_fail_triggers_540ms_orange_flash_then_restores(self) -> None:
        self.assertAlmostEqual(DOWNLOAD_PAUSE_FLASH_DURATION_S, 0.54, places=3)
        sm = LightingStateMachine()
        settings = default_settings()
        thermal = ThermalSnapshot(cpu_c=45.0, gpu_c=45.0, average_c=45.0)
        dl_paused = DownloadState(active=False, percent=0.0, source="cef_paused")

        linked_cfg = default_device_config()
        linked_cfg["mode"] = "static"
        linked_cfg["color_hex"] = "00FF00"
        linked_cfg["steamos_linked"] = True

        unlinked_cfg = default_device_config()
        unlinked_cfg["mode"] = "static"
        unlinked_cfg["color_hex"] = "0000FF"
        unlinked_cfg["steamos_linked"] = False

        t0 = 100.0
        sm.trigger_download_pause_flash(t0)

        # Within 540ms -> linked device flashes solid orange (#FF4F00)
        ev_mid = sm.evaluate_device("ram_0", 8, False, linked_cfg, settings, dl_paused, thermal, t0 + 0.25)
        self.assertEqual(ev_mid.active_override, "download_paused_flash")
        self.assertEqual(ev_mid.output.leds, [DOWNLOAD_PAUSE_FLASH_COLOR] * 8)
        self.assertTrue(ev_mid.output.requires_animation)

        # Unlinked device is untouched
        ev_unlinked = sm.evaluate_device("kb_0", 4, False, unlinked_cfg, settings, dl_paused, thermal, t0 + 0.25)
        self.assertIsNone(ev_unlinked.active_override)
        self.assertEqual(ev_unlinked.output.leds, [(0, 0, 255)] * 4)

        # After 540ms -> user mode (green) is automatically restored
        ev_after = sm.evaluate_device("ram_0", 8, False, linked_cfg, settings, dl_paused, thermal, t0 + 0.55)
        self.assertIsNone(ev_after.active_override)
        self.assertEqual(ev_after.output.leds, [(0, 255, 0)] * 8)

    def test_system_events_watcher_accepts_shutdown_callback(self) -> None:
        async def _noop() -> None:
            pass

        watcher = SystemEventsWatcher(
            logger=logging.getLogger("test-power"),
            on_sleep=_noop,
            on_wake=_noop,
            on_usb_hotplug=_noop,
            on_shutdown=_noop,
        )
        self.assertIs(watcher._on_shutdown, _noop)


if __name__ == "__main__":
    unittest.main()
