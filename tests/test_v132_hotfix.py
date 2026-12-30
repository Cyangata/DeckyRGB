"""Regression tests for v1.3.2 critical hotfix:
- AST static audit preventing undefined symbols (NameError) across all Python modules
- Real async _telemetry_loop() execution (catches _is_steam_process_running / download polling)
- Logout -> Gaming Mode recovery without needing to toggle blackout
- Exact real Stellar Blade game-launch pause transcript & event-driven notify_game_activity
- >5-minute long download survival via Current download rate heartbeats
- Steam client restart ('Client version:') stale-track clearing
- State-change Update Queued pause clearing & late CEF heartbeat override
- Disconnected/old simulated thermal devices not forcing active GPU polling
"""

from __future__ import annotations

import ast
import asyncio
import builtins
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.coordinator import DeckyRGBCoordinator
from deckyrgb.engine.openrgb_sdk import OpenRGBDevice, OpenRGBMode
from deckyrgb.telemetry.steam_downloads import SteamDownloadMonitor


def _fake_ram_device() -> OpenRGBDevice:
    return OpenRGBDevice(
        index=0,
        device_type="ram",
        name="Kingston FURY Beast RGB",
        vendor="Kingston",
        description="DRAM",
        version="1.0",
        serial="SN-RAM-0",
        location="SMBus-0",
        active_mode=0,
        modes=[OpenRGBMode(index=0, name="Direct", value=0, flags=1 << 5)],
        led_count=10,
    )


class _UndefinedNameChecker(ast.NodeVisitor):
    """Strict AST checker catching unimported names like missing Path / shutil."""

    def __init__(self) -> None:
        base = set(dir(builtins)) | {
            "__file__",
            "__name__",
            "__doc__",
            "__package__",
            "__spec__",
            "__annotations__",
        }
        self.scopes: list[set[str]] = [base]
        self.issues: list[tuple[int, str]] = []

    def define(self, name: str) -> None:
        self.scopes[-1].add(name)

    def is_defined(self, name: str) -> bool:
        return any(name in scope for scope in reversed(self.scopes))

    def _collect_targets(self, node: ast.AST) -> None:
        if isinstance(node, ast.Name):
            self.define(node.id)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for elt in node.elts:
                self._collect_targets(elt)
        elif isinstance(node, ast.Starred):
            self._collect_targets(node.value)

    def _scan_scope_defs(self, stmts: list[ast.stmt]) -> None:
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.define(st.name)
                continue
            if isinstance(st, (ast.Import, ast.ImportFrom)):
                for al in st.names:
                    self.define(al.asname or al.name.split(".")[0])
            elif isinstance(st, ast.Assign):
                for t in st.targets:
                    self._collect_targets(t)
            elif isinstance(st, ast.AnnAssign) and st.target:
                self._collect_targets(st.target)
            elif isinstance(st, (ast.For, ast.AsyncFor)):
                self._collect_targets(st.target)
                self._scan_scope_defs(st.body + st.orelse)
            elif isinstance(st, (ast.With, ast.AsyncWith)):
                for item in st.items:
                    if item.optional_vars:
                        self._collect_targets(item.optional_vars)
                self._scan_scope_defs(st.body)
            elif isinstance(st, (ast.If, ast.While)):
                self._scan_scope_defs(st.body + st.orelse)
            elif isinstance(st, ast.Try):
                self._scan_scope_defs(st.body + st.orelse + st.finalbody)
                for h in st.handlers:
                    if h.name:
                        self.define(h.name)
                    self._scan_scope_defs(h.body)

    def visit_Module(self, node: ast.Module) -> None:
        self._scan_scope_defs(node.body)
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.define(node.name)
        for b in node.bases:
            self.visit(b)
        for d in node.decorator_list:
            self.visit(d)
        self.scopes.append(set())
        self._scan_scope_defs(node.body)
        for s in node.body:
            self.visit(s)
        self.scopes.pop()

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.define(node.name)
        for d in node.decorator_list:
            self.visit(d)
        for d in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]:
            self.visit(d)
        self.scopes.append(set())
        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            self.define(a.arg)
        if node.args.vararg:
            self.define(node.args.vararg.arg)
        if node.args.kwarg:
            self.define(node.args.kwarg.arg)
        self._scan_scope_defs(node.body)
        for s in node.body:
            self.visit(s)
        self.scopes.pop()

    visit_FunctionDef = _visit_func
    visit_AsyncFunctionDef = _visit_func

    def _visit_comp(self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp) -> None:
        self.scopes.append(set())
        for gen in node.generators:
            self.visit(gen.iter)
            self._collect_targets(gen.target)
            for cond in gen.ifs:
                self.visit(cond)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.scopes.pop()

    visit_ListComp = _visit_comp
    visit_SetComp = _visit_comp
    visit_GeneratorExp = _visit_comp
    visit_DictComp = _visit_comp

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.scopes.append(set())
        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            self.define(a.arg)
        self.visit(node.body)
        self.scopes.pop()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load) and not self.is_defined(node.id):
            self.issues.append((node.lineno, node.id))


class TestV132Hotfix(unittest.IsolatedAsyncioTestCase):
    def test_ast_no_undefined_names_in_all_python_sources(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        py_files = [repo / "main.py"] + sorted((repo / "py_modules").rglob("*.py"))
        all_issues: list[str] = []
        for path in py_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            checker = _UndefinedNameChecker()
            checker.visit(tree)
            for lineno, name in checker.issues:
                all_issues.append(f"{path.relative_to(repo)}:{lineno} -> {name}")
        self.assertEqual(all_issues, [], f"Undefined Python symbols found: {all_issues}")

    async def test_telemetry_loop_detects_download_and_stellar_blade_pause_automatically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            steam_logs = home / ".local" / "share" / "Steam" / "logs"
            (home / ".local" / "share" / "Steam" / "steamapps").mkdir(parents=True)
            steam_logs.mkdir(parents=True)
            log_file = steam_logs / "content_log.txt"

            now_str = datetime.fromtimestamp(time.time()).strftime("%Y-%m-%d %H:%M:%S")
            log_file.write_text(
                f"[{now_str}] Client version: 1797911173\n"
                f"[{now_str}] AppID 489830 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 489830 update started : download 0/3277191424, store 0/0\n"
                f"[{now_str}] AppID 489830 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{now_str}] Increasing target number of download connections to 10 (rate was 66.592, now 85.053)\n",
                encoding="utf-8",
            )

            env_patch = {
                "DECKY_USER_HOME": str(home),
                "DECKY_PLUGIN_SETTINGS_DIR": str(Path(tmp) / "settings"),
                "DECKY_PLUGIN_RUNTIME_DIR": str(Path(tmp) / "runtime"),
                "DECKY_PLUGIN_LOG_DIR": str(Path(tmp) / "logs"),
            }
            with (
                patch.dict(os.environ, env_patch),
                patch("deckyrgb.core.coordinator.THERMAL_POLL_INTERVAL_S", 0.02),
                patch("deckyrgb.core.coordinator.DOWNLOAD_DISK_POLL_S", 0.02),
            ):
                coord = DeckyRGBCoordinator()
                coord._running = True
                coord.registry.refresh([_fake_ram_device()])
                coord.store.get_device_config(coord.registry.all()[0].device_id)
                coord.store.update_device_config(coord.registry.all()[0].device_id, {"mode": "trans_pride"})
                # Add stale disconnected simulated device with mode=thermal -> must NOT trigger include_nvidia=True!
                coord.store.update_device_config("sim_legion_go_10", {"mode": "thermal"})

                # Verify helper methods never raise NameError
                self.assertIsInstance(coord._is_steam_process_running(), bool)
                self.assertIsInstance(await coord._is_os_shutting_down(), bool)

                nvidia_flags: list[bool] = []
                orig_sample = coord.thermal.sample

                async def _track_sample(include_nvidia: bool = True):
                    nvidia_flags.append(include_nvidia)
                    return await orig_sample(include_nvidia=False)

                coord.thermal.sample = _track_sample  # type: ignore[method-assign]
                coord._is_steam_process_running = lambda: True  # type: ignore[method-assign]

                task = asyncio.create_task(coord._telemetry_loop())
                try:
                    # Wait briefly for _telemetry_loop to automatically pick up the active download
                    await asyncio.sleep(0.12)
                    self.assertTrue(coord.animator._download_state.active)
                    self.assertEqual(coord.animator._download_state.source, "content_log")

                    # Now append the EXACT real Stellar Blade launch lines from user's Steam log!
                    now_str2 = datetime.fromtimestamp(time.time()).strftime("%Y-%m-%d %H:%M:%S")
                    with log_file.open("a", encoding="utf-8") as fh:
                        fh.write(
                            f"[{now_str2}] AppID 3564860 state changed : Fully Installed,App Running,\n"
                            f"[{now_str2}] AppID 489830 Shader update changed : Running Update,Downloading,Staging,Stopping,\n"
                            f"[{now_str2}] AppID 489830 Shader update changed : Running Update,Stopping,\n"
                            f"[{now_str2}] AppID 489830 Shader update changed : None\n"
                            f"[{now_str2}] AppID 489830 state changed : Fully Installed,Update Queued,\n"
                            f"[{now_str2}] AppID 489830 scheduler finished : staying in schedule (result Suspended, state 0xc) \n"
                        )

                    await asyncio.sleep(0.12)
                    self.assertFalse(coord.animator._download_state.active)
                    self.assertEqual(coord.animator._download_state.source, "paused")
                    # Confirm pause flash was armed!
                    self.assertGreater(coord.state_machine._pause_flash_until, time.monotonic() - 0.1)
                    # Confirm stale sim_legion_go_10 thermal device did NOT force active nvidia polling
                    self.assertTrue(all(flag is False for flag in nvidia_flags))
                finally:
                    coord._running = False
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    coord.thermal.close()

    async def test_logout_to_gaming_mode_recovers_lighting_and_downloads_without_blackout_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            steam_logs = home / ".local" / "share" / "Steam" / "logs"
            (home / ".local" / "share" / "Steam" / "steamapps").mkdir(parents=True)
            steam_logs.mkdir(parents=True)

            now_str = datetime.fromtimestamp(time.time()).strftime("%Y-%m-%d %H:%M:%S")
            (steam_logs / "content_log.txt").write_text(
                f"[{now_str}] Client version: 1797911173\n"
                f"[{now_str}] AppID 489830 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 489830 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{now_str}] Current download rate: 92.526 Mbps\n",
                encoding="utf-8",
            )

            env_patch = {
                "DECKY_USER_HOME": str(home),
                "DECKY_PLUGIN_SETTINGS_DIR": str(Path(tmp) / "settings"),
                "DECKY_PLUGIN_RUNTIME_DIR": str(Path(tmp) / "runtime"),
                "DECKY_PLUGIN_LOG_DIR": str(Path(tmp) / "logs"),
            }
            with patch.dict(os.environ, env_patch):
                coord = DeckyRGBCoordinator()
                coord._running = True
                coord.sdk.connected = True
                coord.sdk.blackout_device = AsyncMock()  # type: ignore[method-assign]
                coord.registry.refresh([_fake_ram_device()])

                # Simulate old session leaving a stale CEF pause flag + Logout firing notify_steam_exit()
                coord.downloads.update_from_cef(False, 0.0, paused=True)
                await coord.notify_steam_exit()
                self.assertTrue(coord._steam_exited)
                self.assertTrue(coord.animator._is_suspended)

                # Now Gaming Mode boots and mounts DeckyRGB -> calls notify_session_ready()
                state = await coord.notify_session_ready()
                self.assertFalse(coord._steam_exited)
                self.assertFalse(coord.animator._is_suspended)
                self.assertTrue(coord.animator._download_state.active)
                self.assertTrue(state["download_state"]["active"])
                coord.thermal.close()

    async def test_notify_game_activity_detects_game_pause_quickly_and_keeps_allowed_downloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            steam_logs = home / ".local" / "share" / "Steam" / "logs"
            (home / ".local" / "share" / "Steam" / "steamapps").mkdir(parents=True)
            steam_logs.mkdir(parents=True)
            log_file = steam_logs / "content_log.txt"

            now_str = datetime.fromtimestamp(time.time()).strftime("%Y-%m-%d %H:%M:%S")
            log_file.write_text(
                f"[{now_str}] AppID 489830 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{now_str}] AppID 489830 Shader update changed : Running Update,Downloading,Staging,\n",
                encoding="utf-8",
            )

            env_patch = {
                "DECKY_USER_HOME": str(home),
                "DECKY_PLUGIN_SETTINGS_DIR": str(Path(tmp) / "settings"),
                "DECKY_PLUGIN_RUNTIME_DIR": str(Path(tmp) / "runtime"),
                "DECKY_PLUGIN_LOG_DIR": str(Path(tmp) / "logs"),
            }
            with patch.dict(os.environ, env_patch):
                coord = DeckyRGBCoordinator()
                coord._running = True
                coord.downloads.poll_disk_fallback()
                coord.animator.set_download_state(coord.downloads.current_state())
                self.assertTrue(coord.animator._download_state.active)

                # Case A: User enables "Allow downloads during gameplay" -> download stays active!
                await coord.notify_game_activity(True)
                await asyncio.sleep(0.45)
                self.assertTrue(coord.animator._download_state.active)

                # Case B: Steam pauses download when game launches -> detected right away!
                with log_file.open("a", encoding="utf-8") as fh:
                    fh.write(
                        f"[{now_str}] AppID 3564860 state changed : Fully Installed,App Running,\n"
                        f"[{now_str}] AppID 489830 Shader update changed : None\n"
                        f"[{now_str}] AppID 489830 state changed : Fully Installed,Update Queued,\n"
                        f"[{now_str}] AppID 489830 scheduler finished : staying in schedule (result Suspended, state 0xc) \n"
                    )
                await coord.notify_game_activity(True)
                await asyncio.sleep(0.45)
                self.assertFalse(coord.animator._download_state.active)
                self.assertEqual(coord.animator._download_state.source, "paused")

                if coord._game_activity_task is not None:
                    coord._game_activity_task.cancel()
                    await asyncio.gather(coord._game_activity_task, return_exceptions=True)
                coord.thermal.close()

    def test_long_download_over_5_minutes_and_steam_restart_and_late_cef_heartbeat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_logs = home / ".local" / "share" / "Steam" / "logs"
            (home / ".local" / "share" / "Steam" / "steamapps").mkdir(parents=True)
            steam_logs.mkdir(parents=True)
            log_file = steam_logs / "content_log.txt"

            now = time.time()
            t_start = datetime.fromtimestamp(now - 420).strftime("%Y-%m-%d %H:%M:%S")  # 7 minutes ago!
            t_rate = datetime.fromtimestamp(now - 15).strftime("%Y-%m-%d %H:%M:%S")  # 15 seconds ago!
            log_file.write_text(
                f"[{t_start}] AppID 489830 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{t_start}] AppID 489830 update started : download 0/3277191424, store 0/0\n"
                f"[{t_start}] AppID 489830 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{t_rate}] Current download rate: 92.829 Mbps\n",
                encoding="utf-8",
            )
            mon = SteamDownloadMonitor(home)
            st = mon.poll_disk_fallback()
            self.assertTrue(st.active, "7-minute download with fresh Current download rate must remain active!")

            # Steam client restarts (Client version:) -> old track must be cleared immediately!
            t_restart = datetime.fromtimestamp(now - 5).strftime("%Y-%m-%d %H:%M:%S")
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(f"[{t_restart}] Client version: 1797911173\n")
            st_restarted = mon.poll_disk_fallback()
            self.assertFalse(st_restarted.active)

            # State changed -> Update Queued clears phase_running even if no "update changed : None" line arrived
            t_now = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")
            log_file.write_text(
                f"[{t_now}] AppID 730 App update changed : Running Update,Downloading,Staging,\n"
                f"[{t_now}] AppID 730 state changed : Update Required,Update Queued,\n",
                encoding="utf-8",
            )
            mon2 = SteamDownloadMonitor(home)
            # Simulate a late CEF active heartbeat arriving 2 seconds AFTER log suspend timestamp
            mon2.update_from_cef(True, 50.0, paused=False)
            mon2._cef_last_active_wall_ts = now + 2.5
            st_paused = mon2.poll_disk_fallback()
            self.assertFalse(st_paused.active)
            self.assertEqual(st_paused.source, "paused")
            self.assertFalse(mon2.current_state().active)

    def test_post_suspend_transient_cdn_timeout_does_not_kill_active_overwatch_download(self) -> None:
        """Reproduces exact real S3 wake log where Overwatch (AppID 2357570) kept downloading at 83-95 Mbps
        while Steam logged a transient BYieldingGetServersForSteamPipe / Failed to get list of download sources."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam_logs = home / ".local" / "share" / "Steam" / "logs"
            (home / ".local" / "share" / "Steam" / "steamapps").mkdir(parents=True)
            steam_logs.mkdir(parents=True)
            log_file = steam_logs / "content_log.txt"

            now = time.time()
            t_start = datetime.fromtimestamp(now - 90).strftime("%Y-%m-%d %H:%M:%S")
            t_wake = datetime.fromtimestamp(now - 20).strftime("%Y-%m-%d %H:%M:%S")
            t_cdn_err = datetime.fromtimestamp(now - 10).strftime("%Y-%m-%d %H:%M:%S")
            t_rate = datetime.fromtimestamp(now - 2).strftime("%Y-%m-%d %H:%M:%S")

            log_file.write_text(
                f"[{t_start}] AppID 2357570 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{t_start}] AppID 2357570 update started : download 2209300016/8510284224, store 0/0\n"
                f"[{t_start}] AppID 2357570 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{t_wake}] Current download rate: 73.634 Mbps\n"
                f"[{t_cdn_err}] ContentServerDirectoryService::BYieldingGetServersForSteamPipe failed (Transport Response Not Received / Result No Connection)\n"
                f"[{t_cdn_err}] Failed to get list of download sources\n"
                f"[{t_rate}] Current download rate: 83.403 Mbps\n",
                encoding="utf-8",
            )

            mon = SteamDownloadMonitor(home)
            st = mon.poll_disk_fallback()
            self.assertTrue(st.active, "Transient post-suspend CDN refresh failure must NOT kill active Overwatch download!")
            self.assertEqual(st.source, "content_log")

            # Long 2-hour suspend: download started 2h ago, PC wakes and logs fresh positive rate
            t_2h_ago = datetime.fromtimestamp(now - 7200).strftime("%Y-%m-%d %H:%M:%S")
            log_file.write_text(
                f"[{t_2h_ago}] AppID 2357570 state changed : Fully Installed,Update Queued,Update Running,\n"
                f"[{t_2h_ago}] AppID 2357570 Shader update changed : Running Update,Downloading,Staging,\n"
                f"[{t_rate}] Current download rate: 95.024 Mbps\n",
                encoding="utf-8",
            )
            mon_2h = SteamDownloadMonitor(home)
            self.assertTrue(mon_2h.poll_disk_fallback().active)

            # Genuine per-app connection loss still pauses immediately via scheduler finished (result No Connection)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(
                    f"[{t_rate}] AppID 2357570 Shader update changed : None\n"
                    f"[{t_rate}] AppID 2357570 state changed : Fully Installed,Update Queued,\n"
                    f"[{t_rate}] AppID 2357570 scheduler finished : staying in schedule (result No Connection, state 0xc) \n"
                )
            st_real_drop = mon_2h.poll_disk_fallback()
            self.assertFalse(st_real_drop.active)
            self.assertEqual(st_real_drop.source, "paused")


if __name__ == "__main__":
    unittest.main()
