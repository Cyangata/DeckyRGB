"""Low-CPU monotonic animation & hardware dispatch loop with smooth thermal gliding."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable
from typing import Any

from deckyrgb.constants import ANIMATION_FRAME_S, THERMAL_ERROR_TOAST_COOLDOWN_S
from deckyrgb.core.state_machine import DeviceEvaluation, LightingStateMachine
from deckyrgb.effects.base import BLACK, RGB, rgb_to_hex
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
LIVE_PREVIEW_MIN_INTERVAL_S = 0.045  # ~22 FPS max while QAM light ring / live preview is open (0% CPU when closed)
LIVE_PREVIEW_MAX_LEDS = 128
STATE_TRANSITION_DURATION_S = 0.45  # Smooth cosine crossfade between lighting states
FAST_TRANSITION_DURATION_S = 0.22  # Snappier smooth transition for brightness/bar steps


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
        virtual_devices_fn: Callable[[], list[dict[str, Any]]] | None = None,
    ) -> None:
        self._logger = logger
        self._sdk = sdk
        self._registry = registry
        self._sysfs = sysfs_backend
        self._store = store
        self._sm = state_machine
        self._on_thermal_error = on_thermal_error
        self._on_live_leds = on_live_leds
        self._virtual_devices_fn = virtual_devices_fn

        self._wakeup = asyncio.Event()
        self._running = False
        self._task: asyncio.Task[None] | None = None

        self._is_suspended = False
        self._download_state = DownloadState(active=False, percent=0.0, source="none")
        self._thermal_snapshot = ThermalSnapshot(cpu_c=None, gpu_c=None, average_c=None)

        self._last_frames: dict[str, list[RGB]] = {}
        self._last_hw_mode: dict[str, str] = {}
        self._thermal_glide: dict[str, tuple[float, float, float]] = {}
        self._display_leds: dict[str, list[RGB]] = {}
        self._last_state_key: dict[str, tuple[Any, ...]] = {}
        self._transitions: dict[str, tuple[list[RGB], float, float]] = {}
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
        self._last_live_payload = {}
        self._last_live_emit_at = 0.0
        if reset_glide:
            self._thermal_glide.clear()
        self._wakeup.set()

    def trigger_update(self) -> None:
        self._wakeup.set()

    def set_download_state(self, state: DownloadState) -> None:
        if state == self._download_state:
            return
        prev = self._download_state
        self._download_state = state
        now = time.monotonic()
        # Trigger 540ms orange flash if an active Steam download was paused or failed mid-transfer
        # (never flash on clean completion reported as source="completed")
        if prev.active and not state.active and state.source != "completed" and (
            state.source in ("cef_paused", "paused", "failed") or prev.percent < 98.0
        ):
            self._sm.trigger_download_pause_flash(now)
        self._sm.sync_download_clock(state.active, now)
        self._last_live_payload = {}
        self._last_live_emit_at = 0.0
        self._wakeup.set()

    def set_thermal_snapshot(self, snapshot: ThermalSnapshot) -> None:
        if snapshot == self._thermal_snapshot:
            return
        self._thermal_snapshot = snapshot
        self._wakeup.set()

    def prune_stale_devices(self, active_ids: set[str]) -> None:
        """Prevent unbounded memory growth when USB devices are plugged/unplugged over time."""
        for cache in (
            self._last_frames,
            self._last_hw_mode,
            self._thermal_glide,
            self._display_leds,
            self._last_state_key,
            self._transitions,
            self.active_overrides,
        ):
            for stale_id in [k for k in cache if k not in active_ids]:
                cache.pop(stale_id, None)

    def set_suspended(self, suspended: bool) -> None:
        self._is_suspended = suspended
        if suspended:
            self._thermal_glide.clear()
            self._transitions.clear()
        else:
            for dev_id, ov in list(self.active_overrides.items()):
                if ov == "suspend":
                    self.active_overrides[dev_id] = None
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

    def _apply_smooth_transition(
        self,
        device_id: str,
        target_leds: list[RGB],
        state_key: tuple[Any, ...],
        now: float,
        enabled: bool,
        is_suspend: bool,
        fast: bool = False,
    ) -> tuple[list[RGB], bool]:
        """Smooth cosine crossfade between any two lighting states (bypassed on suspend)."""
        if not target_leds:
            return (target_leds, False)

        # Suspend blackout MUST be instantaneous so LEDs never stay lit during sleep
        if is_suspend or not enabled:
            self._transitions.pop(device_id, None)
            self._last_state_key[device_id] = state_key
            self._display_leds[device_id] = list(target_leds)
            return (target_leds, False)

        prev_key = self._last_state_key.get(device_id)
        prev_display = self._display_leds.get(device_id)

        if prev_key is None or prev_display is None:
            self._last_state_key[device_id] = state_key
            self._display_leds[device_id] = list(target_leds)
            return (target_leds, False)

        if state_key != prev_key:
            self._last_state_key[device_id] = state_key
            if prev_display != target_leds:
                start_leds = list(prev_display[: len(target_leds)])
                if len(start_leds) < len(target_leds):
                    start_leds.extend([BLACK] * (len(target_leds) - len(start_leds)))
                duration = FAST_TRANSITION_DURATION_S if fast else STATE_TRANSITION_DURATION_S
                self._transitions[device_id] = (start_leds, now, duration)

        active = self._transitions.get(device_id)
        if active is None:
            self._display_leds[device_id] = list(target_leds)
            return (target_leds, False)

        start_leds, start_time, duration = active
        progress = 1.0 if duration <= 0 else max(0.0, min(1.0, (now - start_time) / duration))
        if progress >= 1.0:
            self._transitions.pop(device_id, None)
            self._display_leds[device_id] = list(target_leds)
            return (target_leds, False)

        eased = 0.5 * (1.0 - math.cos(math.pi * progress))
        blended: list[RGB] = []
        for idx, (tr, tg, tb) in enumerate(target_leds):
            sr, sg, sb = start_leds[idx] if idx < len(start_leds) else BLACK
            blended.append(
                (
                    max(0, min(255, int(round(sr + (tr - sr) * eased)))),
                    max(0, min(255, int(round(sg + (tg - sg) * eased)))),
                    max(0, min(255, int(round(sb + (tb - sb) * eased)))),
                )
            )
        self._display_leds[device_id] = blended
        return (blended, True)

    def _build_state_key(
        self,
        evaluation: DeviceEvaluation,
        dev_cfg: dict[str, Any],
        dl_min_brightness: int = 0,
    ) -> tuple[Any, ...]:
        return (
            evaluation.active_override,
            bool(dev_cfg.get("enabled", True)),
            str(dev_cfg.get("mode", "rainbow")),
            str(dev_cfg.get("color_hex", "")),
            int(round(float(dev_cfg.get("brightness", 100)))) if not isinstance(dev_cfg.get("brightness", 100), bool) else 100,
            str(dev_cfg.get("thermal_source", "average")),
            round(self._download_state.percent, 1) if evaluation.active_override == "download_bar" else None,
            int(round(float(dev_cfg.get("speed", 50)))) if not isinstance(dev_cfg.get("speed", 50), bool) else 50,
            int(round(float(dev_cfg.get("min_brightness", 0)))) if not isinstance(dev_cfg.get("min_brightness", 0), bool) else 0,
            int(round(float(dev_cfg.get("saturation", 100)))) if not isinstance(dev_cfg.get("saturation", 100), bool) else 100,
            dl_min_brightness if (evaluation.active_override or "").startswith("download_") else None,
        )

    async def _render_once(self) -> bool:
        sysfs_devices: list[SysfsLedDevice] = self._sysfs.all() if self._sysfs is not None else []
        virtual_devices: list[dict[str, Any]] = self._virtual_devices_fn() if self._virtual_devices_fn is not None else []
        if not self._sdk.connected and not sysfs_devices and not virtual_devices:
            return False

        now = time.monotonic()
        settings = self._store.data_readonly
        smooth_enabled = bool(settings.get("features", {}).get("smooth_transitions_enabled", True))
        raw_dl_min = settings.get("download_effect", {}).get("min_brightness", 0)
        if isinstance(raw_dl_min, bool):
            dl_min_brightness = 0
        else:
            try:
                dl_min_brightness = max(0, min(100, int(round(float(raw_dl_min)))))
            except (TypeError, ValueError):
                dl_min_brightness = 0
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

            state_key = self._build_state_key(evaluation, dev_cfg, dl_min_brightness)
            prev_key = self._last_state_key.get(reg.device_id)
            is_fast_step = prev_key is not None and (
                prev_key[0] == state_key[0]
                and prev_key[2] == state_key[2]
                and (prev_key[4] != state_key[4] or prev_key[6] != state_key[6] or prev_key[8] != state_key[8] or prev_key[9] != state_key[9])
            )
            leds_to_send, transitioning = self._apply_smooth_transition(
                device_id=reg.device_id,
                target_leds=leds_to_send,
                state_key=state_key,
                now=now,
                enabled=smooth_enabled,
                is_suspend=evaluation.active_override == "suspend",
                fast=is_fast_step,
            )
            if transitioning:
                needs_animation = True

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

            state_key = self._build_state_key(evaluation, dev_cfg, dl_min_brightness)
            prev_key = self._last_state_key.get(sdev.device_id)
            is_fast_step = prev_key is not None and (
                prev_key[0] == state_key[0]
                and prev_key[2] == state_key[2]
                and (prev_key[4] != state_key[4] or prev_key[6] != state_key[6] or prev_key[8] != state_key[8] or prev_key[9] != state_key[9])
            )
            leds_to_send, transitioning = self._apply_smooth_transition(
                device_id=sdev.device_id,
                target_leds=leds_to_send,
                state_key=state_key,
                now=now,
                enabled=smooth_enabled,
                is_suspend=evaluation.active_override == "suspend",
                fast=is_fast_step,
            )
            if transitioning:
                needs_animation = True

            if evaluation.output.requires_animation:
                needs_animation = True
            if evaluation.output.thermal_error:
                any_thermal_error = True

            if leds_to_send and self._last_frames.get(sdev.device_id) != leds_to_send and self._sysfs is not None:
                if self._sysfs.update_leds(sdev, leds_to_send):
                    self._last_frames[sdev.device_id] = list(leds_to_send)

        # Render simulated Developer Mode virtual devices (drives Light Ring & Live LEDs identically to hardware)
        for vdev in virtual_devices:
            v_id = str(vdev["id"])
            v_count = max(1, int(vdev.get("led_count", 8)))
            dev_cfg = settings.get("devices", {}).get(v_id)
            if dev_cfg is None:
                dev_cfg = self._store.get_device_config(v_id)

            evaluation = self._sm.evaluate_device(
                device_id=v_id,
                led_count=v_count,
                has_hardware_rainbow=False,
                device_cfg=dev_cfg,
                global_settings=settings,
                download_state=self._download_state,
                thermal_snapshot=self._thermal_snapshot,
                now_monotonic=now,
                is_suspended=self._is_suspended,
            )

            self.active_overrides[v_id] = evaluation.active_override
            leds_to_send = evaluation.output.leds

            is_steady_thermal = (
                evaluation.active_override is None
                and dev_cfg.get("enabled", True)
                and dev_cfg.get("mode") == "thermal"
                and not evaluation.output.requires_animation
                and not evaluation.output.thermal_error
            )
            if is_steady_thermal:
                leds_to_send, gliding = self._apply_thermal_glide(v_id, leds_to_send)
                if gliding:
                    needs_animation = True
            else:
                self._thermal_glide.pop(v_id, None)

            state_key = self._build_state_key(evaluation, dev_cfg, dl_min_brightness)
            prev_key = self._last_state_key.get(v_id)
            is_fast_step = prev_key is not None and (
                prev_key[0] == state_key[0]
                and prev_key[2] == state_key[2]
                and (prev_key[4] != state_key[4] or prev_key[6] != state_key[6] or prev_key[8] != state_key[8] or prev_key[9] != state_key[9])
            )
            leds_to_send, transitioning = self._apply_smooth_transition(
                device_id=v_id,
                target_leds=leds_to_send,
                state_key=state_key,
                now=now,
                enabled=smooth_enabled,
                is_suspend=evaluation.active_override == "suspend",
                fast=is_fast_step,
            )
            if transitioning:
                needs_animation = True

            if evaluation.output.requires_animation:
                needs_animation = True
            if evaluation.output.thermal_error:
                any_thermal_error = True

            if leds_to_send:
                self._last_frames[v_id] = list(leds_to_send)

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
