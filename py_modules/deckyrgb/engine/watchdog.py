"""OpenRGB AppImage process supervisor with TCP health checks and automatic crash rollback."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from deckyrgb.constants import (
    OPENRGB_HEALTH_TIMEOUT_S,
    OPENRGB_HOST,
    OPENRGB_PORT,
    WATCHDOG_CRASH_WINDOW_S,
    WATCHDOG_MAX_CRASHES_BEFORE_ROLLBACK,
)
from deckyrgb.engine.openrgb_sdk import OpenRGBSDKClient
from deckyrgb.updater.engine_updater import EngineUpdater


class EngineWatchdog:
    """Starts, health-checks, stops, and auto-recovers the unprivileged OpenRGB server."""

    def __init__(
        self,
        logger: logging.Logger,
        scripts_dir: Path,
        runtime_dir: Path,
        log_dir: Path,
        decky_user: str,
        engine_updater: EngineUpdater,
        on_auto_rollback: Callable[[str], Awaitable[None]],
    ) -> None:
        self._logger = logger
        self._scripts_dir = scripts_dir
        self._runtime_dir = runtime_dir
        self._pid_file = runtime_dir / "openrgb.pid"
        self._engine_log = log_dir / "openrgb_engine.log"
        self._decky_user = decky_user
        self._updater = engine_updater
        self._on_auto_rollback = on_auto_rollback
        self._crash_timestamps: list[float] = []

    async def _run_ctl(self, args: list[str], timeout_s: float = 20.0) -> tuple[int, str, str]:
        script = self._scripts_dir / "engine_ctl.sh"
        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(script),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except asyncio.TimeoutError:
            proc.kill()
            return (124, "", "engine_ctl.sh timed out")
        return (
            proc.returncode or 0,
            out_b.decode("utf-8", errors="replace").strip(),
            err_b.decode("utf-8", errors="replace").strip(),
        )

    async def run_hardware_bootstrap(self) -> tuple[bool, str]:
        script = self._scripts_dir / "hw_bootstrap.sh"
        args = [self._decky_user]
        if self._updater.is_engine_installed():
            args.append(str(self._updater.current_apprun))
        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(script),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=20.0)
        except asyncio.TimeoutError:
            proc.kill()
            return (False, "Hardware bootstrap timed out")

        if proc.returncode == 0:
            return (True, out_b.decode("utf-8", errors="replace").strip())
        return (False, err_b.decode("utf-8", errors="replace").strip() or "Bootstrap skipped")

    async def wait_for_tcp_ready(self, timeout_s: float = OPENRGB_HEALTH_TIMEOUT_S) -> bool:
        deadline = time.monotonic() + timeout_s
        probe = OpenRGBSDKClient(host=OPENRGB_HOST, port=OPENRGB_PORT, client_name="DeckyRGB-Probe")
        while time.monotonic() < deadline:
            if await probe.connect():
                await probe.disconnect()
                return True
            await asyncio.sleep(0.35)
        return False

    async def start_engine(self) -> bool:
        if not self._updater.is_engine_installed():
            return False

        rc, _, err = await self._run_ctl(
            [
                "start",
                str(self._updater.engines_root),
                self._decky_user,
                str(OPENRGB_PORT),
                str(self._pid_file),
                str(self._engine_log),
            ]
        )
        if rc != 0:
            self._logger.error("Failed to launch OpenRGB engine: %s", err)
            return await self._record_crash_and_maybe_rollback()

        if await self.wait_for_tcp_ready():
            self._crash_timestamps.clear()
            return True

        self._logger.warning("OpenRGB server did not open %s:%d in time.", OPENRGB_HOST, OPENRGB_PORT)
        await self.stop_engine()
        return await self._record_crash_and_maybe_rollback()

    async def stop_engine(self) -> None:
        await self._run_ctl(["stop", str(self._pid_file)], timeout_s=10.0)

    async def emergency_cli_blackout(self) -> None:
        if self._updater.is_engine_installed():
            await self._run_ctl(["cli-off", str(self._updater.engines_root), self._decky_user], timeout_s=10.0)

    async def is_running(self) -> bool:
        rc, _, _ = await self._run_ctl(["status", str(self._pid_file)], timeout_s=5.0)
        return rc == 0

    async def _record_crash_and_maybe_rollback(self) -> bool:
        now = time.monotonic()
        self._crash_timestamps = [
            ts for ts in self._crash_timestamps if (now - ts) <= WATCHDOG_CRASH_WINDOW_S
        ]
        self._crash_timestamps.append(now)

        if len(self._crash_timestamps) >= WATCHDOG_MAX_CRASHES_BEFORE_ROLLBACK:
            prev = self._updater.get_previous_version()
            if prev:
                self._logger.error("Engine failed %d times; triggering automatic rollback to %s", len(self._crash_timestamps), prev)
                self._crash_timestamps.clear()
                rb = await self._updater.rollback(prev)
                if rb.get("ok"):
                    await self._on_auto_rollback(prev)
                    return await self.start_engine()
        return False
