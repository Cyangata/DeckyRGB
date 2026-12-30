"""Regression tests for Intel Arc xe / multi-GPU hwmon sensors, Steam content_log downloads, and thermal glide."""

from __future__ import annotations

import logging
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.animator import LightingAnimator
from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.engine.device_registry import DeviceRegistry
from deckyrgb.engine.openrgb_sdk import OpenRGBSDKClient
from deckyrgb.storage.atomic_store import AtomicConfigStore
from deckyrgb.telemetry.hwmon_sensors import HwmonThermalMonitor
from deckyrgb.telemetry.steam_downloads import SteamDownloadMonitor


class TestHwmonDownloadsAndGlide(unittest.IsolatedAsyncioTestCase):
    async def test_intel_arc_xe_picks_pkg_70c_over_temp10_vram_34c(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Simulate Intel Arc xe where temp10_input (vram_ch_4) sorts lexicographically before temp2_input (pkg)
            xe = root / "hwmon2"
            xe.mkdir()
            (xe / "name").write_text("xe\n", encoding="utf-8")
            (xe / "temp10_input").write_text("34000\n", encoding="utf-8")
            (xe / "temp10_label").write_text("vram_ch_4\n", encoding="utf-8")
            (xe / "temp2_input").write_text("70000\n", encoding="utf-8")
            (xe / "temp2_label").write_text("pkg\n", encoding="utf-8")

            cpu = root / "hwmon4"
            cpu.mkdir()
            (cpu / "name").write_text("coretemp\n", encoding="utf-8")
            (cpu / "temp10_input").write_text("35000\n", encoding="utf-8")
            (cpu / "temp10_label").write_text("Core 8\n", encoding="utf-8")
            (cpu / "temp1_input").write_text("56000\n", encoding="utf-8")
            (cpu / "temp1_label").write_text("Package id 0\n", encoding="utf-8")

            # Also simulate an idle integrated GPU at 31°C; hottest active GPU (70°C) must win
            igpu = root / "hwmon1"
            igpu.mkdir()
            (igpu / "name").write_text("amdgpu\n", encoding="utf-8")
            (igpu / "temp1_input").write_text("31000\n", encoding="utf-8")
            (igpu / "temp1_label").write_text("edge\n", encoding="utf-8")

            mon = HwmonThermalMonitor(hwmon_root=root)
            snap = await mon.sample()
            self.assertAlmostEqual(snap.gpu_c or 0.0, 70.0, places=1)
            self.assertAlmostEqual(snap.cpu_c or 0.0, 56.0, places=1)
            self.assertEqual(snap.gpu_count, 2)
            # Multi-GPU average: (CPU 56 + iGPU 31 + Arc dGPU 70) / 3 = 52.33°C
            self.assertAlmostEqual(snap.average_c or 0.0, (56.0 + 31.0 + 70.0) / 3.0, places=1)

    async def test_nvidia_nvml_in_process_and_optimus_skip(self) -> None:
        class _FakeNvml:
            def __init__(self) -> None:
                self.calls = 0

            def read_max_gpu_temp(self) -> float | None:
                self.calls += 1
                return 74.0

            def close(self) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "hwmon0"
            cpu.mkdir()
            (cpu / "name").write_text("k10temp\n", encoding="utf-8")
            (cpu / "temp1_input").write_text("60000\n", encoding="utf-8")
            (cpu / "temp1_label").write_text("Tctl\n", encoding="utf-8")

            fake_nvml = _FakeNvml()
            mon = HwmonThermalMonitor(hwmon_root=root, nvml_reader=fake_nvml)  # type: ignore[arg-type]

            # When include_nvidia=False (no device in thermal mode), NVML is NOT touched (Optimus RTD3 safe)
            snap_idle = await mon.sample(include_nvidia=False)
            self.assertEqual(fake_nvml.calls, 0)
            self.assertIsNone(snap_idle.gpu_c)

            # When include_nvidia=True, NVML reads 74°C in-process and computes Avg(60, 74) = 67°C
            snap_active = await mon.sample(include_nvidia=True)
            self.assertEqual(fake_nvml.calls, 1)
            self.assertAlmostEqual(snap_active.gpu_c or 0.0, 74.0, places=1)
            self.assertAlmostEqual(snap_active.average_c or 0.0, 67.0, places=1)

    def test_steam_content_log_detects_active_game_and_shader_updates_and_completion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_root = home / ".local" / "share" / "Steam"
            (steam_root / "steamapps").mkdir(parents=True)
            (steam_root / "logs").mkdir(parents=True)

            now_str = datetime.fromtimestamp(time.time()).strftime("%Y-%m-%d %H:%M:%S")
            log_file = steam_root / "logs" / "content_log.txt"
            log_file.write_text(
                f"[{now_str}] AppID 1422450 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 1422450 update started : download 1771657392/3543314784, store 0/0\n"
                f"[{now_str}] AppID 1422450 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{now_str}] Current download rate: 80.000 Mbps\n",
                encoding="utf-8",
            )

            dl = SteamDownloadMonitor(home)
            # Even if CEF reported inactive in Desktop Mode, content_log ground-truth activates LED bar!
            dl.update_from_cef(False, 0.0)
            dl.poll_disk_fallback()
            st = dl.current_state()
            self.assertTrue(st.active)
            self.assertEqual(st.source, "content_log")
            self.assertGreaterEqual(st.percent, 49.0)
            self.assertLessEqual(st.percent, 60.0)

            # Once Steam removes AppID from schedule, active becomes False immediately
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(f"[{now_str}] AppID 1422450 Shader update changed : None\n")
                fh.write(f"[{now_str}] AppID 1422450 state changed : Fully Installed,\n")
                fh.write(f"[{now_str}] AppID 1422450 scheduler finished : removed from schedule\n")

            dl.poll_disk_fallback()
            st_done = dl.current_state()
            self.assertFalse(st_done.active)

    def test_smooth_thermal_color_glide_is_transitory_not_instant(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            async def _noop() -> None:
                return None

            anim = LightingAnimator(
                logger=logging.getLogger("test"),
                sdk=OpenRGBSDKClient(),
                registry=DeviceRegistry(),
                store=AtomicConfigStore(Path(tmp)),
                state_machine=LightingStateMachine(),
                on_thermal_error=_noop,
            )
            # First frame initializes at Cold Blue (0, 0, 255)
            leds_0, gliding_0 = anim._apply_thermal_glide("dev1", [(0, 0, 255)] * 4)
            self.assertFalse(gliding_0)
            self.assertEqual(leds_0[0], (0, 0, 255))

            # Sudden jump to Hot Red (255, 0, 0) must glide gradually over multiple frames
            leds_1, gliding_1 = anim._apply_thermal_glide("dev1", [(255, 0, 0)] * 4)
            self.assertTrue(gliding_1)
            self.assertGreater(leds_1[0][0], 0)
            self.assertLess(leds_1[0][0], 80)
            self.assertGreater(leds_1[0][2], 180)

    def test_paused_download_on_game_launch_immediately_clears_active_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            logs_dir = home / ".local" / "share" / "Steam" / "logs"
            steamapps = home / ".local" / "share" / "Steam" / "steamapps"
            logs_dir.mkdir(parents=True)
            steamapps.mkdir(parents=True)

            # Active download in content_log + appmanifest
            now_str = time.strftime("%Y-%m-%d %H:%M:%S")
            log_file = logs_dir / "content_log.txt"
            log_file.write_text(
                f"[{now_str}] AppID 730 state changed : Update Required,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 730 update started : download 500000/1000000\n",
                encoding="utf-8",
            )
            mf = steamapps / "appmanifest_730.acf"
            mf.write_text(
                '"AppState"\n{\n\t"StateFlags"\t"1026"\n\t"BytesToDownload"\t"1000000"\n\t"BytesDownloaded"\t"500000"\n}\n',
                encoding="utf-8",
            )

            mon = SteamDownloadMonitor(home)
            st_active = mon.poll_disk_fallback()
            self.assertTrue(st_active.active)

            # 1. Gaming Mode launches a game -> SteamClient reports paused=True
            st_cef_paused = mon.update_from_cef(False, 0.0, paused=True)
            self.assertFalse(st_cef_paused.active)
            # Even after polling disk fallback, stale manifest must NOT override explicit CEF pause
            self.assertFalse(mon.poll_disk_fallback().active)
            self.assertFalse(mon.current_state().active)

            # 2. Content log shows Steam auto-paused / removed Update Running -> Update Required,Update Queued,
            mon2 = SteamDownloadMonitor(home)
            log_file.write_text(
                f"[{now_str}] AppID 730 state changed : Update Required,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 730 state changed : Update Required,Update Queued,\n",
                encoding="utf-8",
            )
            # Manifest has StateUpdatePaused bit (512 | 1024 = 1536)
            mf.write_text(
                '"AppState"\n{\n\t"StateFlags"\t"1538"\n\t"BytesToDownload"\t"1000000"\n\t"BytesDownloaded"\t"500000"\n}\n',
                encoding="utf-8",
            )
            st_log_paused = mon2.poll_disk_fallback()
            self.assertFalse(st_log_paused.active)

    def test_real_steam_game_launch_suspend_overrides_stale_cef_and_distinguishes_completion(self) -> None:
        """Reproduces exact real SteamOS/Bazzite content_log transcripts for game-launch suspend,
        App update pause, clean completion, and post-pause resume."""
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            logs_dir = home / ".local" / "share" / "Steam" / "logs"
            steamapps = home / ".local" / "share" / "Steam" / "steamapps"
            logs_dir.mkdir(parents=True)
            steamapps.mkdir(parents=True)

            now_str = time.strftime("%Y-%m-%d %H:%M:%S")
            log_file = logs_dir / "content_log.txt"

            # 1. Active shader download + CEF active
            log_file.write_text(
                f"[{now_str}] AppID 489830 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 489830 update started : download 0/3172432608, store 0/0\n"
                f"[{now_str}] AppID 489830 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{now_str}] Current download rate: 90.107 Mbps\n",
                encoding="utf-8",
            )
            mon = SteamDownloadMonitor(home)
            mon.update_from_cef(True, 41.0, paused=False)
            self.assertTrue(mon.poll_disk_fallback().active)
            self.assertTrue(mon.current_state().active)

            # 2. User launches a game -> exact Steam lines written to content_log, even if CEF missed pause!
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(
                    f"[{now_str}] AppID 3564860 state changed : Fully Installed,App Running,\n"
                    f"[{now_str}] AppID 489830 Shader update changed : Running Update,Downloading,Staging,Stopping,\n"
                    f"[{now_str}] AppID 489830 Shader update changed : Running Update,Stopping,\n"
                    f"[{now_str}] AppID 489830 Shader update changed : None\n"
                    f"[{now_str}] AppID 489830 state changed : Fully Installed,Update Queued,\n"
                    f"[{now_str}] AppID 489830 scheduler finished : staying in schedule (result Suspended, state 0xc) \n"
                )
            st_after_game = mon.poll_disk_fallback()
            self.assertFalse(st_after_game.active)
            self.assertEqual(st_after_game.source, "paused")
            # Ground-truth content_log suspend MUST also clear stale CEF active state!
            st_cur = mon.current_state()
            self.assertFalse(st_cur.active)
            self.assertEqual(st_cur.source, "paused")

            # 3. Regular game App update started and then canceled/paused
            log_file.write_text(
                f"[{now_str}] AppID 993090 state changed : Update Required,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 993090 App update changed : Running Update,Downloading,Staging,\n",
                encoding="utf-8",
            )
            mon_app = SteamDownloadMonitor(home)
            self.assertTrue(mon_app.poll_disk_fallback().active)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(
                    f"[{now_str}] AppID 993090 update canceled : Disabled (Suspended)\n"
                    f"[{now_str}] AppID 993090 App update changed : Running Update,Stopping,\n"
                    f"[{now_str}] AppID 993090 App update changed : None\n"
                    f"[{now_str}] AppID 993090 state changed : Update Required,Update Queued,Update Started, (Suspended)\n"
                    f"[{now_str}] AppID 993090 scheduler finished : staying in schedule (result Suspended, state 0x40a) \n"
                )
            st_app_paused = mon_app.poll_disk_fallback()
            self.assertFalse(st_app_paused.active)
            self.assertEqual(st_app_paused.source, "paused")

            # 4. Clean completion (result No Error, removed from schedule) reports source="completed" (no false pause flash)
            log_file.write_text(
                f"[{now_str}] AppID 2142790 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 2142790 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{now_str}] AppID 2142790 Shader update changed : None\n"
                f"[{now_str}] AppID 2142790 state changed : Fully Installed,\n"
                f"[{now_str}] AppID 2142790 scheduler finished : removed from schedule (result No Error, state 0xc) \n",
                encoding="utf-8",
            )
            mon_done = SteamDownloadMonitor(home)
            st_done = mon_done.poll_disk_fallback()
            self.assertFalse(st_done.active)
            self.assertEqual(st_done.source, "completed")


if __name__ == "__main__":
    unittest.main()
