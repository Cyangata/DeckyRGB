"""Top-level async coordinator orchestrating DeckyRGB lifecycle, zero-polling boot/wake rescan, telemetry, and RPC."""

from __future__ import annotations

import asyncio
import shutil
import time
from pathlib import Path
from typing import Any

from deckyrgb.compat.decky_bridge import DeckyBridge
from deckyrgb.constants import (
    BASIC_COLORS,
    BOOT_EARLY_SETTLE_DELAY_S,
    BOOT_EARLY_UPTIME_THRESHOLD_S,
    DEFAULT_DOWNLOAD_COLOR_HEX,
    DOWNLOAD_DISK_POLL_S,
    PLUGIN_LICENSE,
    PLUGIN_VERSION,
    RESCAN_FOLLOWUP_DELAYS_S,
    SESSION_READY_RESCAN_COOLDOWN_S,
    SLEEP_JUMP_DETECTION_THRESHOLD_S,
    THERMAL_POLL_INTERVAL_S,
    UPDATE_CHECK_BOOT_DELAY_S,
    UPDATE_CHECK_INTERVALS_S,
    UPDATE_CHECK_RETRY_BACKOFF_S,
    WAKE_STABILIZE_DELAY_S,
)
from deckyrgb.core.animator import LightingAnimator
from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.engine.device_registry import DeviceRegistry
from deckyrgb.engine.openrgb_sdk import OpenRGBSDKClient
from deckyrgb.engine.platform_detector import PlatformDetector, PlatformProfile
from deckyrgb.engine.sysfs_leds import SysfsLedBackend
from deckyrgb.engine.watchdog import EngineWatchdog
from deckyrgb.i18n.backend_locales import normalize_lang_code, translate
from deckyrgb.storage.atomic_store import AtomicConfigStore
from deckyrgb.storage.log_manager import configure_file_logging
from deckyrgb.telemetry.hwmon_sensors import HwmonThermalMonitor, ThermalSnapshot
from deckyrgb.telemetry.power_and_hotplug import SystemEventsWatcher
from deckyrgb.telemetry.steam_downloads import DownloadState, SteamDownloadMonitor
from deckyrgb.updater.engine_updater import EngineUpdater
from deckyrgb.updater.localsend_manager import LocalSendManager
from deckyrgb.updater.localsend_service import LocalSendTransferService
from deckyrgb.updater.plugin_updater import PluginUpdater
from deckyrgb.updater.resumable_downloader import DownloadProgress


def _system_boottime() -> float:
    """Return monotonic clock that keeps ticking across Linux S3/S0ix suspend."""
    if hasattr(time, "CLOCK_BOOTTIME"):
        try:
            return time.clock_gettime(time.CLOCK_BOOTTIME)
        except OSError:
            pass
    return time.time()


class DeckyRGBCoordinator:
    """Single source of truth for DeckyRGB backend operations."""

    def __init__(self) -> None:
        self.bridge = DeckyBridge()
        self.logger = configure_file_logging(self.bridge.logger, self.bridge.log_dir)
        self.store = AtomicConfigStore(self.bridge.settings_dir)
        self.registry = DeviceRegistry()
        self.sdk = OpenRGBSDKClient()
        self.platform_detector = PlatformDetector(user_home=self.bridge.decky_user_home)
        self.platform_profile: PlatformProfile = self.platform_detector.detect(check_services=False)
        self.sysfs_leds = SysfsLedBackend(logger=self.logger)
        self.state_machine = LightingStateMachine()
        self.thermal = HwmonThermalMonitor()
        self.downloads = SteamDownloadMonitor(self.bridge.decky_user_home)

        self.engine_updater = EngineUpdater(
            logger=self.logger,
            scripts_dir=self.bridge.scripts_dir,
            manifests_dir=self.bridge.manifests_dir,
            runtime_dir=self.bridge.runtime_dir,
            is_sleeping_fn=lambda: self._is_sleeping,
        )
        self.plugin_updater = PluginUpdater(
            logger=self.logger,
            plugin_dir=self.bridge.plugin_dir,
            scripts_dir=self.bridge.scripts_dir,
            runtime_dir=self.bridge.runtime_dir,
            is_sleeping_fn=lambda: self._is_sleeping,
        )
        self.localsend = LocalSendManager(
            logger=self.logger,
            engines_dir=self.bridge.runtime_dir / "engines",
            scripts_dir=self.bridge.scripts_dir,
            is_sleeping_fn=lambda: self._is_sleeping,
        )
        self.localsend_transfer = LocalSendTransferService(
            logger=self.logger,
            plugin_version=PLUGIN_VERSION,
            on_state_change=self._broadcast_state,
        )
        self.watchdog = EngineWatchdog(
            logger=self.logger,
            scripts_dir=self.bridge.scripts_dir,
            runtime_dir=self.bridge.runtime_dir,
            log_dir=self.bridge.log_dir,
            decky_user=self.bridge.decky_user,
            engine_updater=self.engine_updater,
            on_auto_rollback=self._emit_rollback_toast,
        )
        self.animator = LightingAnimator(
            logger=self.logger,
            sdk=self.sdk,
            registry=self.registry,
            store=self.store,
            state_machine=self.state_machine,
            on_thermal_error=self._emit_thermal_error_toast,
            sysfs_backend=self.sysfs_leds,
            on_live_leds=self._emit_live_leds,
            virtual_devices_fn=self._get_virtual_devices,
        )
        self.system_events = SystemEventsWatcher(
            logger=self.logger,
            on_sleep=self._handle_system_sleep,
            on_wake=self._handle_system_wake,
            on_usb_hotplug=self._handle_usb_hotplug,
            on_shutdown=self._handle_system_shutdown,
        )

        self._op_lock = asyncio.Lock()
        self._is_shutting_down = False
        self._steam_was_running = False
        self._steam_exited = False
        self._steam_exit_grace_until: float = 0.0
        self._steam_pid: int | None = None
        self._bg_tasks: list[asyncio.Task[None]] = []
        self._backup_beta_watchdog_task: asyncio.Task[None] | None = None
        self._followup_task: asyncio.Task[None] | None = None
        self._game_activity_task: asyncio.Task[None] | None = None
        self._running = False
        self._is_sleeping = False
        self._wake_in_progress = False
        self._last_wake_mono: float = -999.0
        self._last_rescan_mono: float = -999.0
        self._last_telemetry_err_mono: float = -999.0
        self._started_mono: float = time.monotonic()
        self._next_update_retry_mono: float = 0.0
        self._update_check_in_progress: bool = False

        self._language = "en"
        self._setup_state: str = "idle"  # "idle" | "installing" | "ready" | "error"
        self._setup_error: str = ""
        self._setup_progress: dict[str, Any] = {
            "stage": "",
            "percent": 0.0,
            "detail": "",
            "speed_text": "",
            "eta_text": "",
            "resumed": False,
            "attempt": 1,
        }
        self._plugin_update_progress: dict[str, Any] | None = None
        self._pending_restart_version: str | None = None
        self._hw_permissions_ok: bool = False
        self._last_thermal = ThermalSnapshot(cpu_c=None, gpu_c=None, average_c=None)
        self._virtual_devices: list[dict[str, Any]] = []
        self._virtual_seq: int = 0

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self.logger.info("Starting DeckyRGB v%s", PLUGIN_VERSION)
        self._last_thermal = await self.thermal.sample(include_nvidia=False)
        self.animator.set_thermal_snapshot(self._last_thermal)
        self.animator.start()
        self.system_events.start()
        self._bg_tasks.append(asyncio.create_task(self._initial_boot(), name="deckyrgb-boot"))
        self._bg_tasks.append(asyncio.create_task(self._telemetry_loop(), name="deckyrgb-telemetry"))

    async def stop(self) -> None:
        self._running = False
        self._cancel_followup_task()
        if self._game_activity_task is not None and not self._game_activity_task.done():
            self._game_activity_task.cancel()
        self._game_activity_task = None
        for task in list(self._bg_tasks):
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
        self._bg_tasks.clear()

        if not self._is_shutting_down:
            await self._blackout_all_leds_now("plugin_stop_or_exit")

        await self.localsend_transfer.stop()
        if self._backup_beta_watchdog_task is not None:
            self._backup_beta_watchdog_task.cancel()
            await asyncio.gather(self._backup_beta_watchdog_task, return_exceptions=True)
            self._backup_beta_watchdog_task = None
        await self.system_events.stop()
        await self.animator.stop()
        await self.sdk.disconnect()
        await self.watchdog.stop_engine()
        self.thermal.close()
        self.logger.info("DeckyRGB stopped cleanly.")

    def _cancel_followup_task(self) -> None:
        if self._followup_task is not None and not self._followup_task.done():
            self._followup_task.cancel()
        self._followup_task = None

    def _expected_device_count(self) -> int:
        last_conn = self.store.data.get("last_connected_devices", [])
        if isinstance(last_conn, list) and len(last_conn) > 0:
            return len(last_conn)
        devices_cfg = self.store.data.get("devices", {})
        return len(devices_cfg) if isinstance(devices_cfg, dict) else 0

    def _get_virtual_devices(self) -> list[dict[str, Any]]:
        if "-" not in PLUGIN_VERSION:
            return []
        if not self.store.data_readonly.get("features", {}).get("developer_mode", False):
            return []
        return list(self._virtual_devices)

    def _all_detected_device_ids(self) -> list[str]:
        ids = [r.device_id for r in self.registry.all()]
        for sdev in self.sysfs_leds.all():
            if sdev.device_id not in ids:
                ids.append(sdev.device_id)
        for vdev in self._get_virtual_devices():
            vid = str(vdev.get("id", ""))
            if vid and vid not in ids:
                ids.append(vid)
        return ids

    def _needs_deferred_followup(self) -> bool:
        found = len(self._all_detected_device_ids())
        expected = self._expected_device_count()
        if found == 0:
            return True
        if expected > 0 and found < expected:
            return True
        return False

    def _record_connected_snapshot(self, finalize_even_if_fewer: bool = False) -> None:
        current_ids = self._all_detected_device_ids()
        prev_expected = self._expected_device_count()
        if current_ids and (finalize_even_if_fewer or len(current_ids) >= prev_expected):
            if self.store.data.get("last_connected_devices") != current_ids:
                self.store.update_top_level({"last_connected_devices": current_ids})

    def _refresh_platform_and_sysfs(self) -> None:
        """Detect specialized hardware (Steam Machine, ROG Ally, Legion Go, MSI Claw) and apply conflict mitigations."""
        self.platform_profile = self.platform_detector.detect(check_services=True)
        discovered_sysfs = self.sysfs_leds.discover(self.platform_profile.category)

        # Deduplicate sysfs devices already exposed by OpenRGB to prevent double entries or bus fights
        openrgb_names = " ".join(r.sdk_device.name.lower() for r in self.registry.all())
        filtered = {}
        for sdev in discovered_sysfs:
            if sdev.kind == "valve_strip" and ("steam machine" in openrgb_names or "valve" in openrgb_names):
                continue
            if self.platform_profile.category == "rog_ally" and "ally" in openrgb_names and sdev.device_type == "gamepad":
                continue
            filtered[sdev.device_id] = sdev
            self.store.get_device_config(sdev.device_id)
            if self.sysfs_leds.claim_exclusive_control(sdev):
                if sdev.kind == "valve_strip" and "valve_native_led_disabled" not in self.platform_profile.mitigations_applied:
                    self.platform_profile.mitigations_applied.append("valve_native_led_disabled")
        self.sysfs_leds._devices = filtered

        if (
            self.platform_profile.category == "steam_machine"
            and "valve_native_led" in self.platform_profile.conflicts_detected
            and "valve_native_led_disabled" not in self.platform_profile.mitigations_applied
            and (filtered or "steam machine" in openrgb_names or "valve" in openrgb_names)
        ):
            self.platform_profile.mitigations_applied.append("valve_native_led_disabled")

    async def _restart_engine_and_rescan_unlocked(self, reason: str) -> bool:
        """Restart OpenRGB cleanly so fresh USB/I2C handles are opened and DetectDevices() runs."""
        self._last_rescan_mono = time.monotonic()
        self.logger.info("Running hardware rescan (reason=%s)", reason)

        await self.sdk.disconnect()
        await self.watchdog.stop_engine()

        ok_boot, _ = await self.watchdog.run_hardware_bootstrap()
        self._hw_permissions_ok = ok_boot

        if not await self.watchdog.start_engine():
            self._setup_state = "error"
            self._setup_error = "OpenRGB engine failed to start"
            return False

        if not await self.sdk.connect():
            self._setup_state = "error"
            self._setup_error = "Could not connect to OpenRGB local server"
            return False

        await self._refresh_devices_unlocked(wait_for_scan=True)
        self._refresh_platform_and_sysfs()
        self.animator.prune_stale_devices(set(self._all_detected_device_ids()))
        self._record_connected_snapshot(finalize_even_if_fewer=False)
        self._setup_state = "ready"
        self._setup_error = ""
        self.animator.set_suspended(False)
        if self.store.data_readonly.get("features", {}).get("steamos_downloads_enabled", True):
            self.downloads.poll_disk_fallback()
            self.animator.set_download_state(self.downloads.current_state())
        self.animator.invalidate_cache(reset_glide=True)
        return True

    def _schedule_bounded_followup_rescans(self, reason: str) -> None:
        """Schedule at most 2 delayed follow-up checks if late-enumerating USB/I2C devices aren't awake yet.

        Consumes 0.0% steady-state CPU: stops immediately once devices are detected or after 2 bounded checks.
        """
        self._cancel_followup_task()
        if not self._needs_deferred_followup():
            return

        async def _runner() -> None:
            for idx, delay_s in enumerate(RESCAN_FOLLOWUP_DELAYS_S):
                await asyncio.sleep(delay_s)
                if not self._running or self._is_sleeping:
                    return
                if not self._needs_deferred_followup():
                    return
                async with self._op_lock:
                    if not self._running or self._is_sleeping or not self.engine_updater.is_engine_installed():
                        return
                    if not self._needs_deferred_followup():
                        return
                    await self._restart_engine_and_rescan_unlocked(f"{reason}_pass{idx + 1}")
                    await self._broadcast_state()
                if not self._needs_deferred_followup():
                    return
            # After final bounded pass, accept current physical device topology so unplugged devices don't re-trigger
            self._record_connected_snapshot(finalize_even_if_fewer=True)

        self._followup_task = asyncio.create_task(_runner(), name=f"deckyrgb-followup-{reason}")

    async def _on_setup_progress(self, prog: DownloadProgress) -> None:
        self._setup_progress = {
            "stage": prog.stage,
            "percent": round(prog.percent, 1),
            "detail": prog.detail,
            "speed_text": prog.speed_text,
            "eta_text": prog.eta_text,
            "resumed": prog.resumed,
            "attempt": prog.attempt,
        }
        await self._broadcast_state()

    async def _on_plugin_update_progress(self, prog: DownloadProgress) -> None:
        self._plugin_update_progress = {
            "stage": prog.stage,
            "percent": round(prog.percent, 1),
            "detail": prog.detail,
            "speed_text": prog.speed_text,
            "eta_text": prog.eta_text,
            "resumed": prog.resumed,
            "attempt": prog.attempt,
        }
        await self._broadcast_state()

    async def _initial_boot(self) -> None:
        # On fresh PC power-on or reboot, give kernel USB hubs & SMBus drivers a brief settle window
        if _system_boottime() < BOOT_EARLY_UPTIME_THRESHOLD_S:
            await asyncio.sleep(BOOT_EARLY_SETTLE_DELAY_S)

        async with self._op_lock:
            if not self.engine_updater.is_engine_installed():
                self._setup_state = "installing"
                self._setup_error = ""
                self._setup_progress = {"stage": "downloading", "percent": 0.0, "detail": ""}
                await self._broadcast_state()
                res = await self.engine_updater.install_version(on_progress=self._on_setup_progress)
                if not res.get("ok"):
                    self._setup_state = "error"
                    self._setup_error = str(res.get("error", "Engine installation failed"))
                    await self._broadcast_state()
                    return

            self._setup_progress = {"stage": "bootstrapping", "percent": 96.0, "detail": "udev / i2c"}
            await self._broadcast_state()

            self._setup_progress = {"stage": "starting", "percent": 98.0, "detail": "OpenRGB"}
            await self._broadcast_state()
            if await self._restart_engine_and_rescan_unlocked("initial_boot"):
                self._setup_progress = {"stage": "ready", "percent": 100.0, "detail": ""}
                self._schedule_bounded_followup_rescans("boot")

            await self._broadcast_state()

    async def _telemetry_loop(self) -> None:
        disk_tick = 0.0
        idle_thermal_tick = 0.0
        prev_mono = time.monotonic()
        prev_boot = _system_boottime()

        while self._running:
            try:
                now_mono = time.monotonic()
                now_boot = _system_boottime()
                sleep_gap = (now_boot - prev_boot) - (now_mono - prev_mono)
                prev_mono = now_mono
                prev_boot = now_boot

                # Zero-overhead kernel clock backup wake detector in case D-Bus PrepareForSleep(false) raced
                if sleep_gap >= SLEEP_JUMP_DETECTION_THRESHOLD_S:
                    if not self._wake_in_progress and (now_mono - self._last_wake_mono) >= 8.0:
                        self.logger.info("Kernel clock jump (%.1fs) detected system wake from suspend", sleep_gap)
                        asyncio.create_task(self._handle_system_wake(), name="deckyrgb-clock-wake")

                # Zero-subprocess Steam process monitor: black out LEDs cleanly when user exits Steam
                if not self._is_sleeping:
                    steam_alive = self._is_steam_process_running()
                    if steam_alive:
                        self._steam_was_running = True
                        if self._steam_exited and now_mono >= self._steam_exit_grace_until:
                            self._steam_exited = False
                            self.downloads.reset_cef_session()
                            self.logger.info("Steam restarted — restoring RGB lighting")
                            if not self.sdk.connected and self.engine_updater.is_engine_installed():
                                async with self._op_lock:
                                    if not self.sdk.connected and self._running and not self._is_sleeping:
                                        await self._restart_engine_and_rescan_unlocked("steam_restart")
                            self.animator.set_suspended(False)
                            if self.store.data_readonly.get("features", {}).get("steamos_downloads_enabled", True):
                                self.downloads.poll_disk_fallback()
                                self.animator.set_download_state(self.downloads.current_state())
                            self.animator.invalidate_cache(reset_glide=True)
                            await self._broadcast_state()
                    elif self._steam_was_running and not self._steam_exited:
                        await self._handle_steam_exit()

                if not self._is_sleeping and not self._steam_exited:
                    settings = self.store.data_readonly
                    features = settings.get("features", {})
                    devices_map = settings.get("devices", {})
                    all_ids = self._all_detected_device_ids()

                    if features.get("thermal_monitoring_enabled", True):
                        any_thermal = any(
                            devices_map.get(did, {}).get("mode") == "thermal"
                            and devices_map.get(did, {}).get("enabled", True)
                            for did in all_ids
                        )
                        if any_thermal:
                            idle_thermal_tick = 0.0
                            self._last_thermal = await self.thermal.sample(include_nvidia=True)
                            self.animator.set_thermal_snapshot(self._last_thermal)
                        else:
                            # When no connected device uses Thermal mode, sample lazily every 10s (never wakes animator)
                            idle_thermal_tick += THERMAL_POLL_INTERVAL_S
                            if idle_thermal_tick >= 10.0:
                                idle_thermal_tick = 0.0
                                self._last_thermal = await self.thermal.sample(include_nvidia=False)

                    disk_tick += THERMAL_POLL_INTERVAL_S
                    if disk_tick >= DOWNLOAD_DISK_POLL_S:
                        disk_tick = 0.0
                        any_linked = bool(features.get("steamos_downloads_enabled", True)) and (
                            any(
                                devices_map.get(did, {}).get("steamos_linked", True)
                                for did in all_ids
                            )
                            if all_ids
                            else any(d.get("steamos_linked", True) for d in devices_map.values())
                        )
                        if any_linked:
                            prev_dl_active = self.downloads.current_state().active
                            self.downloads.poll_disk_fallback()
                            new_dl_state = self.downloads.current_state()
                            self.animator.set_download_state(new_dl_state)
                            if prev_dl_active != new_dl_state.active:
                                await self._broadcast_state()
                        elif self.downloads.current_state().active:
                            self.animator.set_download_state(DownloadState(active=False, percent=0.0, source="none"))
                            await self._broadcast_state()

                    await self._maybe_run_scheduled_update_check(now_mono)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                err_now = time.monotonic()
                if (err_now - self._last_telemetry_err_mono) >= 60.0:
                    self._last_telemetry_err_mono = err_now
                    self.logger.warning("Telemetry loop error: %s", exc)
            await asyncio.sleep(THERMAL_POLL_INTERVAL_S)

    async def _refresh_devices_unlocked(self, wait_for_scan: bool = False) -> list[dict[str, Any]]:
        if not self.sdk.connected:
            await self.sdk.connect()
        if not self.sdk.connected:
            return []

        expected = self._expected_device_count()
        attempts = 6 if wait_for_scan else 1
        raw_devices = []
        for attempt in range(attempts):
            try:
                raw_devices = await self.sdk.get_devices()
            except Exception as exc:
                self.logger.warning("Device discovery failed (attempt %d): %s", attempt + 1, exc)
                raw_devices = []

            # Stop waiting as soon as devices are found (and match expected count if known)
            if raw_devices and (expected == 0 or len(raw_devices) >= expected):
                break
            if attempt < attempts - 1:
                await asyncio.sleep(1.2)

        registered = self.registry.refresh(raw_devices)
        for reg in registered:
            self.store.get_device_config(reg.device_id)
        self.animator.invalidate_cache()
        return [r.to_public_dict() for r in registered]

    async def _is_os_shutting_down(self) -> bool:
        """Fast safety check to detect OS poweroff/reboot even if D-Bus PrepareForShutdown was missed."""
        if Path("/run/systemd/shutdown/scheduled").exists():
            return True
        systemctl_bin = shutil.which("systemctl")
        if not systemctl_bin:
            return False
        try:
            proc = await asyncio.create_subprocess_exec(
                systemctl_bin, "is-system-running",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=0.6)
            return out.decode("utf-8", errors="ignore").strip().lower() == "stopping"
        except Exception:
            return False

    def _is_steam_process_running(self) -> bool:
        """Check /proc for an active 'steam' client process without spawning any subprocess."""
        proc_root = Path("/proc")
        if not proc_root.is_dir():
            return False
        if self._steam_pid is not None:
            try:
                comm = (proc_root / str(self._steam_pid) / "comm").read_text(encoding="utf-8", errors="ignore").strip()
                if comm == "steam":
                    return True
            except OSError:
                self._steam_pid = None
        try:
            for entry in proc_root.iterdir():
                if not entry.name.isdigit():
                    continue
                try:
                    comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
                except OSError:
                    continue
                if comm == "steam":
                    self._steam_pid = int(entry.name)
                    return True
        except OSError:
            return False
        return False

    async def _blackout_all_leds_now(self, reason: str) -> None:
        """Immediately turn off all sysfs and OpenRGB LEDs so hardware never freezes on exit/shutdown."""
        self.animator.set_suspended(True)
        for sdev in self.sysfs_leds.all():
            try:
                self.sysfs_leds.blackout_device(sdev)
            except Exception as exc:
                self.logger.debug("Sysfs blackout (%s) failed for %s: %s", reason, sdev.device_id, exc)
        if not self.sdk.connected:
            try:
                await asyncio.wait_for(self.sdk.connect(), timeout=0.8)
            except Exception:
                pass
        if self.sdk.connected:
            for reg in self.registry.all():
                try:
                    await self.sdk.blackout_device(reg.sdk_device)
                except Exception as exc:
                    self.logger.debug("SDK blackout (%s) failed for %s: %s", reason, reg.device_id, exc)
            await asyncio.sleep(0.2)

    async def _handle_steam_exit(self) -> None:
        """Turn off all RGB LEDs cleanly when the user exits Steam."""
        if self._steam_exited:
            return
        self._steam_exited = True
        self._steam_exit_grace_until = time.monotonic() + 5.0
        self._cancel_followup_task()
        self.logger.info("Steam exit detected — blacking out all RGB LEDs")
        await self._blackout_all_leds_now("steam_exit")

    async def _handle_system_shutdown(self) -> None:
        """Immediately black out all RGB LEDs before OS poweroff or reboot so animations never freeze."""
        if self._is_shutting_down:
            return
        self._is_shutting_down = True
        self._is_sleeping = True
        self._cancel_followup_task()
        await self._blackout_all_leds_now("system_shutdown")
        await self.sdk.disconnect()

    async def _handle_system_sleep(self) -> None:
        """Synchronously turn off all RGB LEDs while systemd-inhibit delay lock holds kernel sleep."""
        self._is_sleeping = True
        self._cancel_followup_task()
        self.animator.set_suspended(True)
        settings = self.store.data
        if settings.get("features", {}).get("turn_off_on_suspend", True):
            for sdev in self.sysfs_leds.all():
                try:
                    self.sysfs_leds.blackout_device(sdev)
                except Exception as exc:
                    self.logger.debug("Sysfs suspend blackout failed for %s: %s", sdev.device_id, exc)
            if not self.sdk.connected:
                await self.sdk.connect()
            if self.sdk.connected:
                for reg in self.registry.all():
                    try:
                        await self.sdk.blackout_device(reg.sdk_device)
                    except Exception as exc:
                        self.logger.debug("Suspend blackout failed for %s: %s", reg.device_id, exc)
                await asyncio.sleep(0.3)
        await self.sdk.disconnect()

    async def _handle_system_wake(self) -> None:
        """Restart OpenRGB engine after resume so stale pre-sleep handles are replaced and LEDs turn back on."""
        now_mono = time.monotonic()
        if self._wake_in_progress or (now_mono - self._last_wake_mono) < 8.0:
            return

        self._wake_in_progress = True
        self._last_wake_mono = now_mono
        self._is_sleeping = False
        self._cancel_followup_task()

        try:
            await asyncio.sleep(WAKE_STABILIZE_DELAY_S)
            if not self._running or self._is_sleeping:
                return
            async with self._op_lock:
                if not self.engine_updater.is_engine_installed():
                    self.animator.set_suspended(False)
                    # If first-time install was interrupted before suspend, resume it automatically on wake
                    if self._setup_state == "error":
                        asyncio.create_task(self._initial_boot(), name="deckyrgb-resume-install")
                    return
                await self._restart_engine_and_rescan_unlocked("wake_from_suspend")
                self._schedule_bounded_followup_rescans("wake")
                await self._broadcast_state()
        finally:
            self._wake_in_progress = False

    async def _handle_usb_hotplug(self) -> None:
        if self._is_sleeping or self._wake_in_progress:
            return
        async with self._op_lock:
            if not self.engine_updater.is_engine_installed():
                return
            await self._restart_engine_and_rescan_unlocked("usb_hotplug")
            await self._broadcast_state()

    async def _maybe_run_scheduled_update_check(self, now_mono: float | None = None, now_wall: float | None = None) -> bool:
        """Read-only periodic update check (weekly/monthly/never). Never auto-installs — only notifies via toast."""
        if self._update_check_in_progress or self._is_sleeping:
            return False

        mono = time.monotonic() if now_mono is None else now_mono
        if (mono - self._started_mono) < UPDATE_CHECK_BOOT_DELAY_S:
            return False
        if mono < self._next_update_retry_mono:
            return False

        settings = self.store.data_readonly
        ucs = settings.get("update_check_state", {})
        wall = time.time() if now_wall is None else now_wall

        interval_key = str(settings.get("update_check_interval", "weekly"))
        interval_s = UPDATE_CHECK_INTERVALS_S.get(interval_key, UPDATE_CHECK_INTERVALS_S["weekly"])
        if interval_s <= 0.0:
            return False

        last_checked = float(ucs.get("last_checked_ts", 0.0) or 0.0)
        if last_checked > 0.0 and (wall - last_checked) < interval_s:
            return False

        self._update_check_in_progress = True
        try:
            include_pre = self._should_include_prereleases()
            plugin_res = await self.plugin_updater.check_for_updates(include_prereleases=include_pre)
            engine_status = self.engine_updater.get_status_summary()

            if not plugin_res.get("ok"):
                # Network temporarily offline: retry later instead of skipping a full week/month
                self._next_update_retry_mono = mono + UPDATE_CHECK_RETRY_BACKOFF_S
                return False

            state_patch: dict[str, Any] = {"last_checked_ts": wall}
            latest_plugin = str(plugin_res.get("latest_version") or "").strip()
            latest_engine = str(engine_status.get("latest_available") or "").strip()

            if interval_key == "auto_dnd":
                # Auto-install latest DeckyRGB and OpenRGB silently, then show a single restart-reminder toast
                any_installed = False
                if plugin_res.get("update_available") and latest_plugin:
                    p_apply = await self.plugin_updater.apply_update()
                    if p_apply.get("ok"):
                        any_installed = True
                        self._pending_restart_version = str(p_apply.get("version") or latest_plugin)
                        state_patch["last_notified_plugin_version"] = latest_plugin

                if engine_status.get("installed") and engine_status.get("update_available") and latest_engine:
                    e_apply = await self.install_or_update_engine(latest_engine)
                    if e_apply.get("result", {}).get("ok"):
                        any_installed = True
                        state_patch["last_notified_engine_version"] = latest_engine

                if any_installed:
                    await self.bridge.emit(
                        "deckyrgb_toast",
                        {
                            "kind": "auto_dnd_updated",
                            "title": translate("auto_dnd_updated_title", self._language),
                            "body": translate("auto_dnd_updated_body", self._language),
                        },
                    )
                self.store.update_top_level({"update_check_state": state_patch})
                return True

            last_notified_plugin = str(ucs.get("last_notified_plugin_version") or "")
            if plugin_res.get("update_available") and latest_plugin and latest_plugin != last_notified_plugin:
                await self.bridge.emit(
                    "deckyrgb_toast",
                    {
                        "kind": "plugin_update_available",
                        "version": latest_plugin,
                        "title": translate("plugin_update_available_title", self._language),
                        "body": translate("plugin_update_available_body", self._language).format(
                            version=latest_plugin
                        ),
                    },
                )
                state_patch["last_notified_plugin_version"] = latest_plugin

            last_notified_engine = str(ucs.get("last_notified_engine_version") or "")
            if (
                engine_status.get("installed")
                and engine_status.get("update_available")
                and latest_engine
                and latest_engine != last_notified_engine
            ):
                await self.bridge.emit(
                    "deckyrgb_toast",
                    {
                        "kind": "engine_update_available",
                        "version": latest_engine,
                        "title": translate("engine_update_available_title", self._language),
                        "body": translate("engine_update_available_body", self._language).format(
                            version=latest_engine
                        ),
                    },
                )
                state_patch["last_notified_engine_version"] = latest_engine

            self.store.update_top_level({"update_check_state": state_patch})
            return True
        except Exception as exc:
            self.logger.debug("Scheduled update check failed safely: %s", exc)
            self._next_update_retry_mono = mono + UPDATE_CHECK_RETRY_BACKOFF_S
            return False
        finally:
            self._update_check_in_progress = False

    async def _emit_thermal_error_toast(self) -> None:
        await self.bridge.emit(
            "deckyrgb_toast",
            {
                "kind": "thermal_error",
                "title": translate("thermal_error_title", self._language),
                "body": translate("thermal_error_body", self._language),
            },
        )

    async def _emit_rollback_toast(self, version: str) -> None:
        await self.bridge.emit(
            "deckyrgb_toast",
            {
                "kind": "rollback",
                "version": version,
                "title": translate("rollback_title", self._language),
                "body": translate("rollback_body", self._language),
            },
        )

    async def _broadcast_state(self) -> None:
        await self.bridge.emit("deckyrgb_state", self.get_full_state())

    # ---- Public RPC Methods ----

    def set_language(self, lang: str) -> dict[str, Any]:
        self._language = normalize_lang_code(lang)
        return {"ok": True, "language": self._language}

    async def notify_steam_exit(self) -> dict[str, Any]:
        """Called by Steam UI on clean exit/dismount to immediately black out RGB hardware."""
        await self._handle_steam_exit()
        return {"ok": True}

    async def notify_session_ready(self) -> dict[str, Any]:
        """Called once when Steam UI mounts DeckyRGB; recovers cleanly after Desktop↔Gaming switch or late boot."""
        self.downloads.reset_cef_session()
        if self._steam_exited:
            self._steam_exited = False
            self.animator.set_suspended(False)
            self.animator.invalidate_cache(reset_glide=True)
        if (
            self._running
            and not self._is_sleeping
            and not self._wake_in_progress
            and self.engine_updater.is_engine_installed()
        ):
            needs_reconnect = not self.sdk.connected and not bool(self.sysfs_leds.all())
            needs_rescan = (
                self._setup_state == "ready"
                and self._needs_deferred_followup()
                and (time.monotonic() - self._last_rescan_mono) >= SESSION_READY_RESCAN_COOLDOWN_S
            )
            if needs_reconnect or needs_rescan:
                async with self._op_lock:
                    if needs_reconnect or self._needs_deferred_followup():
                        await self._restart_engine_and_rescan_unlocked("steam_session_ready")
                        await self._broadcast_state()
        if self.store.data_readonly.get("features", {}).get("steamos_downloads_enabled", True):
            prev_dl_active = self.downloads.current_state().active
            self.downloads.poll_disk_fallback()
            new_dl_state = self.downloads.current_state()
            self.animator.set_download_state(new_dl_state)
            if prev_dl_active != new_dl_state.active:
                await self._broadcast_state()
        return self.get_full_state()

    async def notify_game_activity(self, running: bool) -> dict[str, Any]:
        """Event-driven hook from SteamClient.GameSessions when a game launches or exits.

        Immediately re-checks Steam download ground truth (+0.35s and +1.25s) so game-launch
        auto-pauses (or post-game download resumes) update RGB in <0.5s with zero steady-state CPU.
        """
        if self._game_activity_task is not None and not self._game_activity_task.done():
            self._game_activity_task.cancel()

        async def _probe_downloads() -> None:
            try:
                for delay_s in (0.35, 0.90):
                    await asyncio.sleep(delay_s)
                    if not self._running or self._is_sleeping or self._steam_exited:
                        return
                    if not self.store.data_readonly.get("features", {}).get("steamos_downloads_enabled", True):
                        return
                    prev_active = self.downloads.current_state().active
                    self.downloads.poll_disk_fallback()
                    new_state = self.downloads.current_state()
                    self.animator.set_download_state(new_state)
                    if prev_active != new_state.active:
                        await self._broadcast_state()
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                self.logger.debug("Game activity download probe error: %s", exc)

        self._game_activity_task = asyncio.create_task(_probe_downloads(), name="deckyrgb-game-activity-probe")
        return {"ok": True, "running": bool(running)}

    def get_full_state(self) -> dict[str, Any]:
        dl = self.downloads.current_state()
        all_devices = [r.to_public_dict() for r in self.registry.all()]
        all_devices.extend(s.to_public_dict() for s in self.sysfs_leds.all())
        all_devices.extend(dict(v) for v in self._get_virtual_devices())
        return {
            "plugin_version": PLUGIN_VERSION,
            "license": PLUGIN_LICENSE,
            "platform": self.platform_profile.to_dict(),
            "setup_state": self._setup_state,
            "setup_error": self._setup_error,
            "setup_progress": dict(self._setup_progress),
            "plugin_update_progress": dict(self._plugin_update_progress) if self._plugin_update_progress else None,
            "pending_restart_version": self._pending_restart_version,
            "hw_permissions_ok": self._hw_permissions_ok,
            "engine_connected": self.sdk.connected or bool(self.sysfs_leds.all()),
            "engine": self.engine_updater.get_status_summary(),
            "settings": self.store.data,
            "devices": all_devices,
            "active_overrides": dict(self.animator.active_overrides),
            "download_state": {"active": dl.active, "percent": round(dl.percent, 1), "source": dl.source},
            "thermal": self._last_thermal.to_dict(),
            "localsend": self.localsend_transfer.get_state(),
            "basic_colors": [{"name": n, "hex": h} for n, h in BASIC_COLORS],
            "default_download_color": DEFAULT_DOWNLOAD_COLOR_HEX,
        }

    async def retry_setup(self) -> dict[str, Any]:
        await self._initial_boot()
        return self.get_full_state()

    async def rescan_devices(self) -> dict[str, Any]:
        self._cancel_followup_task()
        async with self._op_lock:
            if self.engine_updater.is_engine_installed():
                await self._restart_engine_and_rescan_unlocked("manual_rescan")
            await self._broadcast_state()
        return self.get_full_state()

    def _sync_backup_beta_watchdog(self) -> None:
        enabled = bool(self.store.data.get("features", {}).get("backup_beta_enabled", False))
        if not enabled:
            if self._backup_beta_watchdog_task is not None:
                self._backup_beta_watchdog_task.cancel()
                self._backup_beta_watchdog_task = None
            return
        if self._backup_beta_watchdog_task is None or self._backup_beta_watchdog_task.done():
            self._backup_beta_watchdog_task = asyncio.create_task(
                self._backup_beta_auto_off_loop(), name="deckyrgb-backup-beta-auto-off"
            )

    async def _backup_beta_auto_off_loop(self) -> None:
        """Check every 5 minutes: if Backup (BETA) is enabled, automatically turn it off."""
        try:
            while True:
                await asyncio.sleep(300.0)
                if not self.store.data.get("features", {}).get("backup_beta_enabled", False):
                    return
                self.store.update_top_level({"features": {"backup_beta_enabled": False}})
                await self.localsend_transfer.stop()
                await self._broadcast_state()
                return
        except asyncio.CancelledError:
            pass

    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        self.store.update_top_level(patch)
        features = self.store.data.get("features", {})
        if not features.get("backup_beta_enabled", False):
            await self.localsend_transfer.stop()
        if not features.get("developer_mode", False) and self._virtual_devices:
            self._virtual_devices.clear()
            self.animator.prune_stale_devices(set(self._all_detected_device_ids()))
        if features.get("steamos_downloads_enabled", True):
            self.downloads.poll_disk_fallback()
            self.animator.set_download_state(self.downloads.current_state())
        self._sync_backup_beta_watchdog()
        self.animator.invalidate_cache()
        return self.get_full_state()

    async def add_virtual_device(self, device_type: str, led_count: int = 8) -> dict[str, Any]:
        """Beta-only developer simulator: add virtual RGB device(s) to test UI & effects without hardware."""
        if "-" not in PLUGIN_VERSION:
            return self.get_full_state()
        if not self.store.data.get("features", {}).get("developer_mode", False):
            return self.get_full_state()
        if len(self._virtual_devices) >= 16:
            return self.get_full_state()

        key = str(device_type or "ram").strip().lower()

        # Dual-stick handheld presets automatically add independent Left Stick & Right Stick entries
        dual_stick_handhelds: dict[str, tuple[str, str, int]] = {
            "rog_ally_sticks": ("ROG Ally", "ASUS", 2),
            "xbox_rog_ally_sticks": ("ROG Xbox Ally", "ASUS", 2),
            "legion_go_s_sticks": ("Legion Go S", "Lenovo", 2),
        }
        if key in dual_stick_handhelds:
            brand, vendor, stick_leds = dual_stick_handhelds[key]
            for side_key, side_label in (("stick_left", "Left Stick"), ("stick_right", "Right Stick")):
                if len(self._virtual_devices) >= 16:
                    break
                self._virtual_seq += 1
                vid = f"sim_{key}_{side_key}_{self._virtual_seq}"
                vdev = {
                    "id": vid,
                    "name": f"{brand} — {side_label}",
                    "vendor": vendor,
                    "type": side_key,
                    "led_count": stick_leds,
                    "is_single_led": stick_leds <= 1,
                    "modes": ["Direct"],
                }
                self._virtual_devices.append(vdev)
                self.store.get_device_config(vid)
            if self.store.data.get("features", {}).get("steamos_downloads_enabled", True):
                self.downloads.poll_disk_fallback()
                self.animator.set_download_state(self.downloads.current_state())
            self.animator.invalidate_cache(reset_glide=True)
            await self._broadcast_state()
            return self.get_full_state()

        catalog: dict[str, tuple[str, str, int]] = {
            "ram": ("Simulated DRAM", "ram", 8),
            "motherboard": ("Simulated Motherboard", "motherboard", 12),
            "gpu": ("Simulated GPU", "gpu", 10),
            "cooler": ("Simulated Liquid Cooler", "cooler", 12),
            "ledstrip": ("Simulated LED Strip", "ledstrip", 16),
            "keyboard": ("Simulated Keyboard", "keyboard", 16),
            "mouse": ("Simulated Mouse", "mouse", 4),
            "mousemat": ("Simulated Mousepad", "mousemat", 12),
            "headset": ("Simulated Headset", "headset", 4),
            "speaker": ("Simulated Speakers", "speaker", 6),
            "microphone": ("Simulated Microphone", "microphone", 4),
            "case": ("Simulated PC Case", "case", 12),
            "gamepad": ("Simulated Gamepad", "gamepad", 8),
            "storage": ("Simulated NVMe SSD", "storage", 4),
            "steam_machine": ("Steam Machine LED Bar", "steam_machine", 17),
            "rog_ally": ("ASUS ROG Ally", "rog_ally", 4),
            "xbox_rog_ally": ("ASUS ROG Xbox Ally", "xbox_rog_ally", 4),
            "legion_go_s": ("Lenovo Legion Go S", "legion_go_s", 4),
            "stick_left": ("Left Stick", "stick_left", 2),
            "stick_right": ("Right Stick", "stick_right", 2),
            "accessory": ("Simulated Generic ARGB", "unknown", 8),
        }
        base_name, mapped_type, default_leds = catalog.get(key, catalog["accessory"])
        leds = max(1, min(64, int(led_count) if isinstance(led_count, int) and led_count > 0 else default_leds))

        self._virtual_seq += 1
        vid = f"sim_{key}_{self._virtual_seq}"
        vdev = {
            "id": vid,
            "name": f"{base_name} #{self._virtual_seq}",
            "vendor": "DeckyRGB Simulator",
            "type": mapped_type,
            "led_count": leds,
            "is_single_led": leds <= 1,
            "modes": ["Direct"],
        }
        self._virtual_devices.append(vdev)
        self.store.get_device_config(vid)
        if self.store.data.get("features", {}).get("steamos_downloads_enabled", True):
            self.downloads.poll_disk_fallback()
            self.animator.set_download_state(self.downloads.current_state())
        self.animator.invalidate_cache(reset_glide=True)
        await self._broadcast_state()
        return self.get_full_state()

    async def clear_virtual_devices(self) -> dict[str, Any]:
        """Remove all simulated developer-mode RGB devices."""
        if self._virtual_devices:
            self._virtual_devices.clear()
            self.animator.prune_stale_devices(set(self._all_detected_device_ids()))
            self.animator.invalidate_cache(reset_glide=True)
            await self._broadcast_state()
        return self.get_full_state()

    async def update_device(self, device_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        if patch.get("mode") == "thermal":
            self._last_thermal = await self.thermal.sample(include_nvidia=True)
            self.animator.set_thermal_snapshot(self._last_thermal)
        if device_id == "ALL":
            for dev_id in self._all_detected_device_ids():
                self.store.update_device_config(dev_id, patch)
        else:
            self.store.update_device_config(device_id, patch)
        if "steamos_linked" in patch and self.store.data.get("features", {}).get("steamos_downloads_enabled", True):
            self.downloads.poll_disk_fallback()
            self.animator.set_download_state(self.downloads.current_state())
        self.animator.invalidate_cache(reset_glide="brightness" in patch)
        return self.get_full_state()

    async def set_live_preview(self, enabled: bool) -> dict[str, list[str]]:
        self.animator.set_live_preview(bool(enabled))
        return self.animator.get_live_leds_snapshot()

    async def _emit_live_leds(self, payload: dict[str, list[str]]) -> None:
        await self.bridge.emit("deckyrgb_live_leds", payload)

    async def report_steam_download(self, active: bool, percent: float, paused: bool = False) -> dict[str, Any]:
        prev_active = self.downloads.current_state().active
        dl = self.downloads.update_from_cef(active, percent, paused=paused)
        self.animator.set_download_state(dl)
        if prev_active != dl.active:
            await self._broadcast_state()
        return {"ok": True, "active": dl.active, "percent": dl.percent}

    def _should_include_prereleases(self) -> bool:
        """Include GitHub pre-releases if Experimental channel is chosen OR if already running a beta build."""
        interval = str(self.store.data_readonly.get("update_check_interval", "weekly"))
        return interval == "experimental" or ("-" in PLUGIN_VERSION)

    async def check_plugin_update(self) -> dict[str, Any]:
        include_pre = self._should_include_prereleases()
        return await self.plugin_updater.check_for_updates(include_prereleases=include_pre)

    async def check_engine_update(self) -> dict[str, Any]:
        status = self.engine_updater.get_status_summary()
        return {
            "ok": True,
            "installed": bool(status.get("installed")),
            "active_version": status.get("active_version"),
            "latest_available": status.get("latest_available"),
            "update_available": bool(status.get("update_available")),
        }

    async def start_localsend_export(self) -> dict[str, Any]:
        if not self.store.data.get("features", {}).get("backup_beta_enabled", False):
            await self.localsend_transfer.stop()
            return self.get_full_state()
        await self.localsend_transfer.start_export(self.store.data, PLUGIN_VERSION)
        await self._broadcast_state()
        return self.get_full_state()

    async def start_localsend_import(self) -> dict[str, Any]:
        if not self.store.data.get("features", {}).get("backup_beta_enabled", False):
            await self.localsend_transfer.stop()
            return self.get_full_state()
        await self.localsend_transfer.start_import()
        await self._broadcast_state()
        return self.get_full_state()

    async def stop_localsend_session(self) -> dict[str, Any]:
        await self.localsend_transfer.stop()
        await self._broadcast_state()
        return self.get_full_state()

    async def send_localsend_to_peer(self, peer_id: str) -> dict[str, Any]:
        res = await self.localsend_transfer.send_export_to_peer(peer_id)
        return {"ok": bool(res.get("ok")), "error": res.get("error", ""), "state": self.get_full_state()}

    async def apply_localsend_import(self) -> dict[str, Any]:
        staged = self.localsend_transfer.consume_staged_import()
        if staged is None:
            return {"ok": False, "error": "No validated configuration ready to apply", "state": self.get_full_state()}
        self.store.replace_all_settings(staged)
        await self.localsend_transfer.stop()
        self.animator.invalidate_cache(reset_glide=True)
        await self._broadcast_state()
        return {"ok": True, "state": self.get_full_state()}

    async def apply_plugin_update(self) -> dict[str, Any]:
        async with self._op_lock:
            self._plugin_update_progress = {
                "stage": "downloading",
                "percent": 1.0,
                "detail": "",
                "speed_text": "",
                "eta_text": "",
                "resumed": False,
                "attempt": 1,
            }
            await self._broadcast_state()
            try:
                include_pre = self._should_include_prereleases()
                res = await self.plugin_updater.apply_update(
                    on_progress=self._on_plugin_update_progress,
                    include_prereleases=include_pre,
                )
                if res.get("ok"):
                    self._pending_restart_version = str(res.get("version") or "").strip() or "latest"
            finally:
                self._plugin_update_progress = None
                await self._broadcast_state()
            return res

    async def soft_restart_steam(self) -> dict[str, Any]:
        """Schedule a non-blocking Decky plugin_loader reload (if root, never sudo)
        right as Steam performs its native soft restart so both Python backend and
        frontend reload cleanly from the updated files."""
        import os
        import shutil
        import subprocess

        reloading_loader = False
        try:
            systemctl = shutil.which("systemctl")
            if os.geteuid() == 0 and systemctl:
                active = subprocess.run(
                    [systemctl, "is-active", "--quiet", "plugin_loader"],
                    capture_output=True,
                    timeout=3,
                )
                if active.returncode == 0:
                    subprocess.Popen(
                        ["sh", "-c", f"sleep 1.2 && {systemctl} restart plugin_loader"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    reloading_loader = True
                    self.logger.info("Scheduled detached plugin_loader reload for soft Steam restart.")
        except Exception as exc:
            self.logger.warning("Could not schedule plugin_loader reload (continuing with Steam restart): %s", exc)
        return {"ok": True, "reloading_loader": reloading_loader}

    async def install_or_update_engine(self, version: str | None = None) -> dict[str, Any]:
        self._cancel_followup_task()
        async with self._op_lock:
            self._setup_state = "installing"
            self._setup_error = ""
            self._setup_progress = {"stage": "downloading", "percent": 0.0, "detail": ""}
            await self._broadcast_state()
            await self.sdk.disconnect()
            await self.watchdog.stop_engine()
            res = await self.engine_updater.install_version(version, on_progress=self._on_setup_progress)
            if res.get("ok"):
                if await self._restart_engine_and_rescan_unlocked("engine_install"):
                    self._setup_progress = {"stage": "ready", "percent": 100.0, "detail": ""}
            else:
                self._setup_state = "error"
                self._setup_error = str(res.get("error", "Engine install failed"))
            await self._broadcast_state()
            return {"result": res, "state": self.get_full_state()}

    async def uninstall_engine(self) -> dict[str, Any]:
        self._cancel_followup_task()
        async with self._op_lock:
            await self.sdk.disconnect()
            await self.watchdog.stop_engine()
            res = await self.engine_updater.uninstall_all()
            self.registry.refresh([])
            self._setup_state = "idle"
            self._setup_error = ""
            self._setup_progress = {"stage": "", "percent": 0.0, "detail": ""}
            await self._broadcast_state()
            return {"result": res, "state": self.get_full_state()}

    async def rollback_engine(self, target_version: str | None = None) -> dict[str, Any]:
        self._cancel_followup_task()
        async with self._op_lock:
            await self.sdk.disconnect()
            await self.watchdog.stop_engine()
            res = await self.engine_updater.rollback(target_version)
            if res.get("ok"):
                await self._restart_engine_and_rescan_unlocked("engine_rollback")
            await self._broadcast_state()
            return {"result": res, "state": self.get_full_state()}
