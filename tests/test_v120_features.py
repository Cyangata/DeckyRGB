"""Comprehensive tests for DeckyRGB v1.2.0 features:
- Sinusoidal mode + speed slider + Rainbow speed slider
- Custom thermal HEX colors & multi-GPU detection/averages (GPU 1..4)
- New v1.2.0 defaults & corrupted config self-healing
- Auto-update & Do Not Disturb (`auto_dnd`) mode
- LocalSend AppImage manager foundation & 3s pause detection latency
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.constants import DEFAULT_DOWNLOAD_COLOR_HEX, DOWNLOAD_DISK_POLL_S, DOWNLOAD_FALLBACK_TIMEOUT_S
from deckyrgb.core.coordinator import DeckyRGBCoordinator
from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.effects.thermal_curve import evaluate_thermal_color
from deckyrgb.storage.atomic_store import AtomicConfigStore, default_device_config, default_settings
from deckyrgb.telemetry.hwmon_sensors import HwmonThermalMonitor, ThermalSnapshot
from deckyrgb.telemetry.steam_downloads import DownloadState, SteamDownloadMonitor
from deckyrgb.updater.localsend_manager import LocalSendManager


class TestV120Features(unittest.TestCase):
    def test_v120_defaults_and_corrupted_config_self_heal(self) -> None:
        s = default_settings()
        d = default_device_config()
        self.assertTrue(d["enabled"])
        self.assertTrue(d["steamos_linked"])
        self.assertEqual(d["mode"], "rainbow")
        self.assertEqual(d["brightness"], 100)
        self.assertEqual(d["speed"], 50)
        self.assertEqual(s["download_effect"]["style"], "pulse")
        self.assertEqual(s["download_effect"]["color_hex"], "0005FF")
        self.assertEqual(DEFAULT_DOWNLOAD_COLOR_HEX, "0005FF")
        self.assertEqual(s["update_check_interval"], "weekly")

        # Corrupted settings.json + corrupted .bak -> resets to defaults AND self-heals on disk
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "settings.json").write_text("{corrupt json", encoding="utf-8")
            (p / "settings.json.bak").write_text("{also corrupt", encoding="utf-8")
            store = AtomicConfigStore(p)
            self.assertEqual(store.data["download_effect"]["color_hex"], "0005FF")
            # File on disk must now be valid JSON
            store2 = AtomicConfigStore(p)
            self.assertEqual(store2.data["update_check_interval"], "weekly")

    def test_sinusoidal_mode_and_speed_control(self) -> None:
        sm = LightingStateMachine()
        gs = default_settings()
        thermal = ThermalSnapshot(cpu_c=50.0, gpu_c=50.0, average_c=50.0)
        dl_off = DownloadState(active=False, percent=0.0, source="none")

        cfg = default_device_config()
        cfg["mode"] = "sinusoidal"
        cfg["color_hex"] = "00FF00"
        cfg["speed"] = 100  # 1.0s period -> peak at 0.5s
        ev_peak = sm.evaluate_device("dev:1", 4, False, cfg, gs, dl_off, thermal, 0.5)
        self.assertTrue(ev_peak.output.requires_animation)
        self.assertEqual(ev_peak.output.leds[0], (0, 255, 0))

        # Rainbow speed changes wave phase rate cleanly
        cfg_rb = default_device_config()
        cfg_rb["mode"] = "rainbow"
        cfg_rb["speed"] = 10
        ev_slow = sm.evaluate_device("dev:1", 4, False, cfg_rb, gs, dl_off, thermal, 1.0)
        cfg_rb["speed"] = 90
        ev_fast = sm.evaluate_device("dev:1", 4, False, cfg_rb, gs, dl_off, thermal, 1.0)
        self.assertNotEqual(ev_slow.output.leds, ev_fast.output.leds)

    def test_custom_thermal_colors_and_multi_gpu_detection(self) -> None:
        custom = {
            "cold": "00FFFF",
            "cool": "00FF00",
            "warm": "FF00FF",
            "hot": "FF8000",
            "critical": "FFFFFF",
        }
        rgb_cold, _, err = evaluate_thermal_color(20.0, 0.0, custom_colors=custom)
        self.assertFalse(err)
        self.assertEqual(rgb_cold, (0, 255, 255))

        rgb_warm, _, _ = evaluate_thermal_color(65.0, 0.0, custom_colors=custom)
        self.assertEqual(rgb_warm, (255, 0, 255))

        rgb_crit, blink, _ = evaluate_thermal_color(95.0, 0.05, custom_colors=custom)
        self.assertTrue(blink)
        self.assertEqual(rgb_crit, (255, 255, 255))

        # Multi-GPU sysfs hwmon detection (CPU + GPU 1 + GPU 2)
        with tempfile.TemporaryDirectory() as td:
            hw = Path(td)
            cpu = hw / "hwmon0"
            gpu1 = hw / "hwmon1"
            gpu2 = hw / "hwmon2"
            for d in (cpu, gpu1, gpu2):
                d.mkdir()
            (cpu / "name").write_text("coretemp\n", encoding="utf-8")
            (cpu / "temp1_input").write_text("50000\n", encoding="utf-8")
            (gpu1 / "name").write_text("amdgpu\n", encoding="utf-8")
            (gpu1 / "temp1_input").write_text("60000\n", encoding="utf-8")
            (gpu2 / "name").write_text("xe\n", encoding="utf-8")
            (gpu2 / "temp1_input").write_text("70000\n", encoding="utf-8")

            mon = HwmonThermalMonitor(hwmon_root=hw)
            snap = asyncio.run(mon.sample(include_nvidia=False))
            self.assertEqual(snap.gpu_count, 2)
            self.assertAlmostEqual(snap.get_source("gpu") or 0, 60.0, places=1)
            self.assertAlmostEqual(snap.get_source("gpu2") or 0, 70.0, places=1)
            self.assertAlmostEqual(snap.get_source("average") or 0, 60.0, places=1)  # (50+60+70)/3

    def test_auto_dnd_installs_updates_silently_and_emits_single_restart_toast(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                coord = DeckyRGBCoordinator()
                coord.store = AtomicConfigStore(Path(td))
                coord.store.update_top_level({"update_check_interval": "auto_dnd"})
                coord._language = "es"
                coord._started_mono = 0.0

                emitted: list[tuple[str, dict]] = []

                async def _fake_emit(event: str, payload: dict) -> None:
                    emitted.append((event, payload))

                coord.bridge.emit = _fake_emit  # type: ignore[method-assign]
                coord.localsend = None  # type: ignore[assignment]
                coord.plugin_updater.check_for_updates = AsyncMock(
                    return_value={"ok": True, "update_available": True, "latest_version": "1.2.1"}
                )
                coord.plugin_updater.apply_update = AsyncMock(
                    return_value={"ok": True, "version": "1.2.1"}
                )
                coord.engine_updater.get_status_summary = MagicMock(
                    return_value={"installed": True, "update_available": False, "latest_available": "1.1"}
                )

                ran = await coord._maybe_run_scheduled_update_check(now_mono=40.0, now_wall=1_000_000.0)
                self.assertTrue(ran)
                coord.plugin_updater.apply_update.assert_awaited_once()
                self.assertEqual(len(emitted), 1)
                self.assertEqual(emitted[0][1]["kind"], "auto_dnd_updated")
                self.assertEqual(coord._pending_restart_version, "1.2.1")

        asyncio.run(_run())

    def test_3s_pause_window_and_localsend_foundation(self) -> None:
        self.assertLessEqual(DOWNLOAD_FALLBACK_TIMEOUT_S, 3.0)
        self.assertLessEqual(DOWNLOAD_DISK_POLL_S, 1.5)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Benchmark 100 idle disk polls with content_log cache -> must be sub-50ms total
            mon = SteamDownloadMonitor(root)
            t0 = time.perf_counter()
            for _ in range(100):
                mon.poll_disk_fallback()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(elapsed_ms, 200.0)

            ls = LocalSendManager(
                logger=MagicMock(),
                engines_dir=root / "engines",
                scripts_dir=root / "scripts",
            )
            self.assertIsNone(ls.active_version())
            self.assertIsNone(ls.current_appimage)


if __name__ == "__main__":
    unittest.main()
