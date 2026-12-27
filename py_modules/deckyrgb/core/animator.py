"""Low-CPU monotonic animation & hardware dispatch loop with smooth thermal gliding."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from deckyrgb.constants import ANIMATION_FRAME_S, THERMAL_ERROR_TOAST_COOLDOWN_S
from deckyrgb.core.state_machine import DeviceEvaluation, LightingStateMachine
from deckyrgb.effects.base import RGB, rgb_to_hex
from deckyrgb.engine.device_registry import DeviceRegistry, RegisteredDevice
from deckyrgb.engine.openrgb_sdk import OpenRGBSDKClient
from deckyrgb.engine.sysfs_leds import SysfsLedBackend, SysfsLedDevice
from deckyrgb.storage.atomic_store import AtomicConfigStore
from deckyrgb.telemetry.hwmon_sensors import ThermalSnapshot
from deckyrgb.telemetry.steam_downloads import DownloadState

DIRECT_ONLY_CANDIDATES = ("direct",)
FALLBACK_STATIC_CANDIDATES = ("custom", "static")
RAINBOW_MODE_CANDIDATES = ("rainbow", "rainbow wave", "spectrum cycle", "color cycle")

MODE_FLAG_HAS_PER_LED_COLOR = 1 << 5
MODE_FLAG_HAS_MODE_SPECIFIC_COLOR = 1 << 6

THERMAL_GLIDE_ALPHA = 0.12  # Smooth ~1s crossfade at 25 FPS
LIVE_PREVIEW_MIN_INTERVAL_S = 0.08  # ~12.5 FPS max when Advanced Options live preview is open
LIVE_PREVIEW_MAX_LEDS = 128


class LightingAnimator:
    """Applies resolved frames to OpenRGB devices, glides thermal transitions, and idles at 0% CPU."""

    def __init__(
        self,
        logger: logging.Logger,
        sdk: OpenRGBSDKClient,
        registry: DeviceRegistry,
        store: AtomicConfigStore,
        state_machine: LightingStateMachine,
        on_thermal_error: Callable[[], Awaitable[None]],
        sysfs_backend: SysfsLedBackend | None = None,
        on_live_leds: Callable[[dict[str, list[str]]], Awaitable[None]] | None = None,
    ) -> None:
        self._logger = logger
        self._sdk = sdk
        self._registry = registry
        self._sysfs = sysfs_backend
        self._store = store
        self._sm = state_machine
        self._on_thermal_error = on_thermal_error
        self._on_live_leds = on_live_leds

        self._wakeup = asyncio.Event()
        self._running = False
        self._task: asyncio.Task[None] | None = None

        self._is_suspended = False
        self._download_state = DownloadState(active=False, percent=0.0, source="none")
        self._thermal_snapshot = ThermalSnapshot(cpu_c=None, gpu_c=None, average_c=None)

        self._last_frames: dict[str, list[RGB]] = {}
        self._last_hw_mode: dict[str, str] = {}
        self._thermal_glide: dict[str, tuple[float, float, float]] = {}
        self._last_thermal_toast_at: float = 0.0
        self._live_preview_enabled: bool = False
        self._last_live_emit_at: float = 0.0
        self._last_live_payload: dict[str, list[str]] = {}
        self.active_overrides: dict[str, str | None] = {}

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="deckyrgb-animator")

    async def stop(self) -> None:
        self._running = False
        self._wakeup.set()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def invalidate_cache(self, reset_glide: bool = False) -> None:
        self._last_frames.clear()
        self._last_hw_mode.clear()
        if reset_glide:
            self._thermal_glide.clear()
        self._wakeup.set()

    def trigger_update(self) -> None:
        self._wakeup.set()

    def set_download_state(self, state: DownloadState) -> None:
        self._download_state = state
        self._sm.sync_download_clock(state.active, time.monotonic())
        self._wakeup.set()

    def set_thermal_snapshot(self, snapshot: ThermalSnapshot) -> None:
        self._thermal_snapshot = snapshot
        self._wakeup.set()

    def set_suspended(self, suspended: bool) -> None:
        self._is_suspended = suspended
        if suspended:
            self._thermal_glide.clear()
        self._wakeup.set()

    def set_live_preview(self, enabled: bool) -> None:
        flag = bool(enabled)
        if self._live_preview_enabled != flag:
            self._live_preview_enabled = flag
            self._last_live_payload = {}
            self._last_live_emit_at = 0.0
            self._wakeup.set()
        elif flag:
            self._last_live_payload = {}
            self._wakeup.set()

    def get_live_leds_snapshot(self) -> dict[str, list[str]]:
        """Return uppercase #RRGGBB strings for every rendered LED per device."""
        snapshot: dict[str, list[str]] = {}
        for dev_id, leds in self._last_frames.items():
            if leds:
                snapshot[dev_id] = [f"#{rgb_to_hex(c)}" for c in leds[:LIVE_PREVIEW_MAX_LEDS]]
        return snapshot

    async def _loop(self) -> None:
        while self._running:
            self._wakeup.clear()
            needs_next_frame = await self._render_once()
            if needs_next_frame:
                try:
                    await asyncio.wait_for(self._wakeup.wait(), timeout=ANIMATION_FRAME_S)
                except asyncio.TimeoutError:
                    pass
            else:
                await self._wakeup.wait()

    def _apply_thermal_glide(
        self,
        device_id: str,
        leds: list[RGB],
    ) -> tuple[list[RGB], bool]:
        """Smoothly crossfade thermal LED colors at 25 FPS instead of stepping abruptly."""
        if not leds:
            return (leds, False)
        tr, tg, tb = leds[0]
        prev = self._thermal_glide.get(device_id)
        if prev is None:
            self._thermal_glide[device_id] = (float(tr), float(tg), float(tb))
            return (leds, False)

        cr, cg, cb = prev
        nr = cr + (tr - cr) * THERMAL_GLIDE_ALPHA
        ng = cg + (tg - cg) * THERMAL_GLIDE_ALPHA
        nb = cb + (tb - cb) * THERMAL_GLIDE_ALPHA

        if max(abs(tr - nr), abs(tg - ng), abs(tb - nb)) <= 1.1:
            self._thermal_glide[device_id] = (float(tr), float(tg), float(tb))
            return (leds, False)

        self._thermal_glide[device_id] = (nr, ng, nb)
        smoothed: RGB = (
            max(0, min(255, int(round(nr)))),
            max(0, min(255, int(round(ng)))),
            max(0, min(255, int(round(nb)))),
        )
        return ([smoothed] * len(leds), True)

    async def _render_once(self) -> bool:
        sysfs_devices: list[SysfsLedDevice] = self._sysfs.all() if self._sysfs is not None else []
        if not self._sdk.connected and not sysfs_devices:
            return False

        now = time.monotonic()
        settings = self._store.data
        devices = self._registry.all() if self._sdk.connected else []
        needs_animation = False
        any_thermal_error = False

        for reg in devices:
            dev_cfg = settings.get("devices", {}).get(reg.device_id)
            if dev_cfg is None:
                dev_cfg = self._store.get_device_config(reg.device_id)

            hw_rainbow_idx = reg.sdk_device.find_mode_index(RAINBOW_MODE_CANDIDATES)
            evaluation = self._sm.evaluate_device(
                device_id=reg.device_id,
                led_count=reg.led_count,
                has_hardware_rainbow=hw_rainbow_idx is not None,
                device_cfg=dev_cfg,
                global_settings=settings,
                download_state=self._download_state,
                thermal_snapshot=self._thermal_snapshot,
                now_monotonic=now,
                is_suspended=self._is_suspended,
                force_software_rainbow=self._live_preview_enabled,
            )

            self.active_overrides[reg.device_id] = evaluation.active_override
            leds_to_send = evaluation.output.leds

            is_steady_thermal = (
                evaluation.active_override is None
                and dev_cfg.get("enabled", True)
                and dev_cfg.get("mode") == "thermal"
                and not evaluation.output.requires_animation
                and not evaluation.output.thermal_error
            )
            if is_steady_thermal:
                leds_to_send, gliding = self._apply_thermal_glide(reg.device_id, leds_to_send)
                if gliding:
                    needs_animation = True
            else:
                self._thermal_glide.pop(reg.device_id, None)

            if evaluation.output.requires_animation:
                needs_animation = True
            if evaluation.output.thermal_error:
                any_thermal_error = True

            await self._dispatch_device(reg, evaluation, leds_to_send, hw_rainbow_idx)

        # Render native sysfs RGB devices (Steam Machine leds-valve, ROG Ally, Legion Go, MSI Claw)
        for sdev in sysfs_devices:
            dev_cfg = settings.get("devices", {}).get(sdev.device_id)
            if dev_cfg is None:
                dev_cfg = self._store.get_device_config(sdev.device_id)

            evaluation = self._sm.evaluate_device(
                device_id=sdev.device_id,
                led_count=sdev.led_count,
                has_hardware_rainbow=False,
                device_cfg=dev_cfg,
                global_settings=settings,
                download_state=self._download_state,
                thermal_snapshot=self._thermal_snapshot,
                now_monotonic=now,
                is_suspended=self._is_suspended,
            )

            self.active_overrides[sdev.device_id] = evaluation.active_override
            leds_to_send = evaluation.output.leds

            is_steady_thermal = (
                evaluation.active_override is None
                and dev_cfg.get("enabled", True)
                and dev_cfg.get("mode") == "thermal"
                and not evaluation.output.requires_animation
                and not evaluation.output.thermal_error
            )
            if is_steady_thermal:
                leds_to_send, gliding = self._apply_thermal_glide(sdev.device_id, leds_to_send)
                if gliding:
                    needs_animation = True
            else:
                self._thermal_glide.pop(sdev.device_id, None)

            if evaluation.output.requires_animation:
                needs_animation = True
            if evaluation.output.thermal_error:
                any_thermal_error = True

            if leds_to_send and self._last_frames.get(sdev.device_id) != leds_to_send and self._sysfs is not None:
                if self._sysfs.update_leds(sdev, leds_to_send):
                    self._last_frames[sdev.device_id] = list(leds_to_send)

        if any_thermal_error and (now - self._last_thermal_toast_at) >= THERMAL_ERROR_TOAST_COOLDOWN_S:
            self._last_thermal_toast_at = now
            try:
                await self._on_thermal_error()
            except Exception as exc:
                self._logger.debug("Thermal error toast callback failed: %s", exc)

        if self._live_preview_enabled and self._on_live_leds is not None:
            snapshot = self.get_live_leds_snapshot()
            if snapshot and snapshot != self._last_live_payload:
                if (now - self._last_live_emit_at) >= LIVE_PREVIEW_MIN_INTERVAL_S or not self._last_live_payload:
                    self._last_live_emit_at = now
                    self._last_live_payload = snapshot
                    try:
                        await self._on_live_leds(snapshot)
                    except Exception as exc:
                        self._logger.debug("Live LEDs emit callback failed: %s", exc)

        return needs_animation

    async def _dispatch_device(
        self,
        reg: RegisteredDevice,
        evaluation: DeviceEvaluation,
        leds: list[RGB],
        hw_rainbow_idx: int | None,
    ) -> None:
        try:
            if evaluation.use_hardware_rainbow and hw_rainbow_idx is not None:
                if self._last_hw_mode.get(reg.device_id) != "hw_rainbow":
                    await self._sdk.set_mode(reg.sdk_device, hw_rainbow_idx)
                    self._last_hw_mode[reg.device_id] = "hw_rainbow"
                    self._last_frames.pop(reg.device_id, None)
                return

            # Prefer true per-LED addressable mode ("Direct" or any mode with MODE_FLAG_HAS_PER_LED_COLOR)
            per_led_idx = reg.sdk_device.find_per_led_mode_index()
            if per_led_idx is not None:
                if self._last_hw_mode.get(reg.device_id) != f"per_led_{per_led_idx}":
                    await self._sdk.set_mode(reg.sdk_device, per_led_idx, force_per_led=True)
                    self._last_hw_mode[reg.device_id] = f"per_led_{per_led_idx}"
                if leds and self._last_frames.get(reg.device_id) != leds:
                    await self._sdk.update_leds(reg.sdk_device.index, leds)
                    self._last_frames[reg.device_id] = list(leds)
                return

            # Fallback for non-addressable controllers (e.g., 12V 4-pin RGB headers with mode-specific Static)
            fallback_idx = reg.sdk_device.find_mode_index(FALLBACK_STATIC_CANDIDATES)
            if fallback_idx is not None and leds:
                mode_obj = reg.sdk_device.modes[fallback_idx]
                if bool(mode_obj.flags & MODE_FLAG_HAS_MODE_SPECIFIC_COLOR):
                    if self._last_frames.get(reg.device_id) != leds or self._last_hw_mode.get(reg.device_id) != "static_mode":
                        await self._sdk.set_mode(reg.sdk_device, fallback_idx, override_color=leds[0])
                        self._last_hw_mode[reg.device_id] = "static_mode"
                        self._last_frames[reg.device_id] = list(leds)
                    return

            if leds and self._last_frames.get(reg.device_id) != leds:
                await self._sdk.update_leds(reg.sdk_device.index, leds)
                self._last_frames[reg.device_id] = list(leds)
        except Exception as exc:
            self._logger.debug("SDK dispatch error for %s: %s", reg.device_id, exc)
            self._sdk.connected = False
