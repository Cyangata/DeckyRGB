"""System lifecycle listeners: systemd-inhibit D-Bus PrepareForSleep (Suspend/Wake) and udev USB hotplug.

Holds a `systemd-inhibit --what=sleep --mode=delay` lock while awake so the Linux kernel waits for
DeckyRGB to physically turn off all RGB LEDs over USB/I2C before freezing user-space processes.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from collections.abc import Awaitable, Callable

from deckyrgb.constants import HOTPLUG_DEBOUNCE_S


class SystemEventsWatcher:
    """Monitors OS sleep/wake/shutdown/reboot transitions with delay inhibition and USB/HID hotplug events."""

    def __init__(
        self,
        logger: logging.Logger,
        on_sleep: Callable[[], Awaitable[None]],
        on_wake: Callable[[], Awaitable[None]],
        on_usb_hotplug: Callable[[], Awaitable[None]],
        on_shutdown: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._logger = logger
        self._on_sleep = on_sleep
        self._on_wake = on_wake
        self._on_usb_hotplug = on_usb_hotplug
        self._on_shutdown = on_shutdown or on_sleep
        self._tasks: list[asyncio.Task[None]] = []
        self._procs: list[asyncio.subprocess.Process] = []
        self._inhibit_proc: asyncio.subprocess.Process | None = None
        self._hotplug_debounce_task: asyncio.Task[None] | None = None
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        if shutil.which("gdbus"):
            self._tasks.append(asyncio.create_task(self._watch_dbus_sleep(), name="deckyrgb-dbus-sleep"))
        if shutil.which("udevadm"):
            self._tasks.append(asyncio.create_task(self._watch_udev_hotplug(), name="deckyrgb-udev-hotplug"))

    async def stop(self) -> None:
        self._running = False
        await self._release_sleep_inhibitor()
        if self._hotplug_debounce_task is not None:
            self._hotplug_debounce_task.cancel()
        for proc in list(self._procs):
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._procs.clear()

    async def _acquire_sleep_inhibitor(self) -> None:
        """Hold a systemd-logind delay inhibitor lock for BOTH sleep and shutdown/reboot."""
        await self._release_sleep_inhibitor()
        if not self._running or not shutil.which("systemd-inhibit"):
            return
        try:
            self._inhibit_proc = await asyncio.create_subprocess_exec(
                "systemd-inhibit",
                "--what=sleep:shutdown",
                "--who=DeckyRGB",
                "--why=Turn off RGB LEDs before system suspend, reboot, or shutdown",
                "--mode=delay",
                "sleep",
                "2147483647",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except Exception as exc:
            self._logger.debug("Could not acquire systemd sleep:shutdown delay lock: %s", exc)
            self._inhibit_proc = None

    async def _release_sleep_inhibitor(self) -> None:
        proc = self._inhibit_proc
        self._inhibit_proc = None
        if proc is None:
            return
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=1.0)
        except Exception:
            try:
                proc.kill()
            except ProcessLookupError:
                pass

    async def _watch_dbus_sleep(self) -> None:
        await self._acquire_sleep_inhibitor()
        stdbuf = shutil.which("stdbuf")
        while self._running:
            proc: asyncio.subprocess.Process | None = None
            try:
                cmd = (
                    [stdbuf, "-oL", "gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1", "--object-path", "/org/freedesktop/login1"]
                    if stdbuf
                    else ["gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1", "--object-path", "/org/freedesktop/login1"]
                )
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                self._procs.append(proc)
                assert proc.stdout is not None
                async for raw_line in proc.stdout:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if "PrepareForShutdown" in line and "(true,)" in line:
                        self._logger.info("System shutdown/reboot detected (PrepareForShutdown=true) — blacking out LEDs")
                        try:
                            await asyncio.wait_for(self._on_shutdown(), timeout=3.5)
                        except Exception as exc:
                            self._logger.warning("Shutdown blackout handler error: %s", exc)
                        finally:
                            await self._release_sleep_inhibitor()
                        continue
                    if "PrepareForSleep" not in line:
                        continue
                    if "(true,)" in line:
                        self._logger.info("System suspend detected (PrepareForSleep=true) — blacking out LEDs")
                        try:
                            await asyncio.wait_for(self._on_sleep(), timeout=3.5)
                        except Exception as exc:
                            self._logger.warning("Sleep blackout handler error: %s", exc)
                        finally:
                            # Release delay inhibitor immediately once LEDs are dark so sleep proceeds
                            await self._release_sleep_inhibitor()
                    elif "(false,)" in line:
                        self._logger.info("System wake detected (PrepareForSleep=false)")
                        await self._acquire_sleep_inhibitor()
                        await self._on_wake()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._logger.debug("D-Bus sleep monitor error (retrying): %s", exc)
                await asyncio.sleep(5.0)
            finally:
                if proc is not None:
                    if proc in self._procs:
                        self._procs.remove(proc)
                    try:
                        proc.terminate()
                        await asyncio.wait_for(proc.wait(), timeout=1.0)
                    except ProcessLookupError:
                        pass
                    except Exception:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass

    async def _watch_udev_hotplug(self) -> None:
        stdbuf = shutil.which("stdbuf")
        while self._running:
            proc: asyncio.subprocess.Process | None = None
            try:
                cmd = (
                    [stdbuf, "-oL", "udevadm", "monitor", "--udev", "--subsystem-match=hidraw", "--subsystem-match=usb"]
                    if stdbuf
                    else ["udevadm", "monitor", "--udev", "--subsystem-match=hidraw", "--subsystem-match=usb"]
                )
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                self._procs.append(proc)
                assert proc.stdout is not None
                async for raw_line in proc.stdout:
                    line = raw_line.decode("utf-8", errors="ignore")
                    if " add " in line or " remove " in line:
                        self._schedule_hotplug_rescan()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._logger.debug("udev hotplug monitor error (retrying): %s", exc)
                await asyncio.sleep(5.0)
            finally:
                if proc is not None:
                    if proc in self._procs:
                        self._procs.remove(proc)
                    try:
                        proc.terminate()
                        await asyncio.wait_for(proc.wait(), timeout=1.0)
                    except ProcessLookupError:
                        pass
                    except Exception:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass

    def _schedule_hotplug_rescan(self) -> None:
        if self._hotplug_debounce_task is not None and not self._hotplug_debounce_task.done():
            self._hotplug_debounce_task.cancel()

        async def _debounced() -> None:
            await asyncio.sleep(HOTPLUG_DEBOUNCE_S)
            if self._running:
                await self._on_usb_hotplug()

        self._hotplug_debounce_task = asyncio.create_task(_debounced(), name="deckyrgb-hotplug-debounce")
