"""Deterministic per-device priority state machine for DeckyRGB.

Priority order:
  0 (Highest): System Suspend / Master Disabled / Global Blackout -> All LEDs Off (#000000)
  1          : SteamOS Reactive Download Override (only for devices with steamos_linked=True
               and global steamos_downloads_enabled=True).
               Mandatory rule: devices with led_count <= 1 ALWAYS fall back to continuous
               sinusoidal breathing (1986ms), even when global style is "bar".
  2 (Base)   : User device configuration (off, static, rainbow, thermal).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from deckyrgb.constants import DEFAULT_DOWNLOAD_COLOR_HEX
from deckyrgb.effects.base import BLACK, EffectOutput, hex_to_rgb, rainbow_frame, scale_leds_brightness
from deckyrgb.effects.download_bar import render_download_bar
from deckyrgb.effects.motion_effects import (
    render_chase,
    render_chase_fade,
    render_cyclop,
    render_light_thread,
    render_pride,
    render_random_flicker,
    render_random_rainbow,
    render_spectrum_cycle,
    render_trans_pride,
)
from deckyrgb.effects.sinusoidal_pulse import render_sinusoidal_pulse
from deckyrgb.effects.thermal_curve import render_thermal_frame
from deckyrgb.telemetry.hwmon_sensors import ThermalSnapshot
from deckyrgb.telemetry.steam_downloads import DownloadState


DOWNLOAD_PAUSE_FLASH_DURATION_S = 0.54  # 540ms orange flash when a Steam download pauses or fails
DOWNLOAD_PAUSE_FLASH_COLOR = (255, 79, 0)  # Calibrated LED orange (#FF4F00)


@dataclass(frozen=True)
class DeviceEvaluation:
    """Resolved visual frame and metadata for one RGB controller."""

    device_id: str
    output: EffectOutput
    active_override: str | None  # None | "suspend" | "blackout" | "download_bar" | "download_pulse"
    use_hardware_rainbow: bool = False


class LightingStateMachine:
    """Pure, deterministic evaluator mapping settings + telemetry -> exact LED frames."""

    def __init__(self) -> None:
        self._download_started_at: float | None = None
        self._pause_flash_until: float = 0.0

    def trigger_download_pause_flash(self, now_monotonic: float) -> None:
        """Flash linked devices solid orange for 540ms when a Steam download pauses or fails."""
        self._pause_flash_until = now_monotonic + DOWNLOAD_PAUSE_FLASH_DURATION_S

    def sync_download_clock(self, download_active: bool, now_monotonic: float) -> float:
        """Start breathing phase cleanly at 0.0 when a Steam download begins."""
        if download_active:
            self._pause_flash_until = 0.0
            if self._download_started_at is None:
                self._download_started_at = now_monotonic
            return max(0.0, now_monotonic - self._download_started_at)
        self._download_started_at = None
        return 0.0

    def evaluate_device(
        self,
        device_id: str,
        led_count: int,
        has_hardware_rainbow: bool,
        device_cfg: dict[str, Any],
        global_settings: dict[str, Any],
        download_state: DownloadState,
        thermal_snapshot: ThermalSnapshot,
        now_monotonic: float,
        is_suspended: bool = False,
        force_software_rainbow: bool = False,
    ) -> DeviceEvaluation:
        count = max(1, led_count)
        features = global_settings.get("features", {})
        raw_brightness = device_cfg.get("brightness", 100)
        if isinstance(raw_brightness, bool):
            brightness = 100
        else:
            try:
                brightness = max(0, min(100, int(round(float(raw_brightness)))))
            except (TypeError, ValueError):
                brightness = 100

        # Priority 0: Suspend blackout / Master off / Panic blackout
        if is_suspended and features.get("turn_off_on_suspend", True):
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(leds=[BLACK] * count, requires_animation=False),
                active_override="suspend",
            )

        if not global_settings.get("master_enabled", True) or global_settings.get("blackout", False):
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(leds=[BLACK] * count, requires_animation=False),
                active_override="blackout",
            )

        # Priority 1: SteamOS Download Override (overrides user mode even if Rainbow/Thermal/Static)
        steamos_enabled = bool(features.get("steamos_downloads_enabled", True))
        device_linked = bool(device_cfg.get("steamos_linked", False))
        if steamos_enabled and device_linked and (not download_state.active) and now_monotonic < self._pause_flash_until:
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness([DOWNLOAD_PAUSE_FLASH_COLOR] * count, brightness),
                    requires_animation=brightness > 0,
                ),
                active_override="download_paused_flash",
            )

        if steamos_enabled and device_linked and download_state.active:
            dl_cfg = global_settings.get("download_effect", {})
            dl_color = str(dl_cfg.get("color_hex", DEFAULT_DOWNLOAD_COLOR_HEX))
            requested_style = str(dl_cfg.get("style", "bar"))
            raw_dl_min = dl_cfg.get("min_brightness", 0)
            if isinstance(raw_dl_min, bool):
                dl_min_brightness = 0
            else:
                try:
                    dl_min_brightness = max(0, min(100, int(round(float(raw_dl_min)))))
                except (TypeError, ValueError):
                    dl_min_brightness = 0
            raw_dl_max = dl_cfg.get("max_brightness", 100)
            if isinstance(raw_dl_max, bool):
                dl_max_brightness = 100
            else:
                try:
                    dl_max_brightness = max(0, min(100, int(round(float(raw_dl_max)))))
                except (TypeError, ValueError):
                    dl_max_brightness = 100
            raw_dl_density = dl_cfg.get("wave_density", 50)
            if isinstance(raw_dl_density, bool):
                dl_wave_density = 50
            else:
                try:
                    dl_wave_density = max(0, min(100, int(round(float(raw_dl_density)))))
                except (TypeError, ValueError):
                    dl_wave_density = 50
            raw_dl_speed = dl_cfg.get("speed", 50)
            if isinstance(raw_dl_speed, bool):
                dl_speed = 50
            else:
                try:
                    dl_speed = max(1, min(100, int(round(float(raw_dl_speed)))))
                except (TypeError, ValueError):
                    dl_speed = 50
            dl_elapsed = self.sync_download_clock(True, now_monotonic)

            # Mandatory rule: single-LED devices ALWAYS fall back to continuous sinusoidal pulse
            if count <= 1 or requested_style == "pulse":
                dl_period_s = (
                    10.0 - ((dl_speed - 1) / 49.0) * 6.028
                    if dl_speed <= 50
                    else 3.972 - ((dl_speed - 50) / 50.0) * 2.972
                )
                out = render_sinusoidal_pulse(
                    count,
                    dl_elapsed,
                    dl_color,
                    full_period_s=dl_period_s,
                    min_brightness_pct=dl_min_brightness,
                    max_brightness_pct=dl_max_brightness,
                )
                scaled = scale_leds_brightness(out.leds, brightness)
                return DeviceEvaluation(
                    device_id=device_id,
                    output=EffectOutput(
                        leds=scaled,
                        requires_animation=out.requires_animation and brightness > 0,
                        thermal_error=out.thermal_error,
                    ),
                    active_override="download_pulse",
                )

            if requested_style == "chase_fade":
                out = render_chase_fade(
                    count, dl_elapsed, dl_color, speed=dl_speed,
                    min_brightness_pct=dl_min_brightness, max_brightness_pct=dl_max_brightness,
                )
                override_name = "download_chase_fade"
            elif requested_style == "chase":
                out = render_chase(
                    count, dl_elapsed, dl_color, speed=dl_speed,
                    min_brightness_pct=dl_min_brightness, max_brightness_pct=dl_max_brightness,
                )
                override_name = "download_chase"
            elif requested_style == "random_flicker":
                out = render_random_flicker(
                    count, dl_elapsed, dl_color, speed=dl_speed,
                    min_brightness_pct=dl_min_brightness, max_brightness_pct=dl_max_brightness,
                )
                override_name = "download_random_flicker"
            elif requested_style == "cyclop":
                out = render_cyclop(
                    count, dl_elapsed, dl_color, speed=dl_speed,
                    min_brightness_pct=dl_min_brightness, max_brightness_pct=dl_max_brightness,
                )
                override_name = "download_cyclop"
            elif requested_style == "light_thread":
                out = render_light_thread(
                    count, dl_elapsed, dl_color, speed=dl_speed,
                    min_brightness_pct=dl_min_brightness, max_brightness_pct=dl_max_brightness,
                    wave_density=dl_wave_density,
                )
                override_name = "download_light_thread"
            else:
                out = render_download_bar(
                    count,
                    download_state.percent,
                    dl_color,
                    min_brightness_pct=dl_min_brightness,
                    max_brightness_pct=dl_max_brightness,
                )
                override_name = "download_bar"

            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=out.requires_animation and brightness > 0,
                    thermal_error=out.thermal_error,
                ),
                active_override=override_name,
            )

        # Priority 2: User Base Device Profile
        if not device_cfg.get("enabled", True) or device_cfg.get("mode") == "off" or brightness <= 0:
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(leds=[BLACK] * count, requires_animation=False),
                active_override=None,
            )

        raw_speed = device_cfg.get("speed", 50)
        if isinstance(raw_speed, bool):
            speed = 50
        else:
            try:
                speed = max(1, min(100, int(round(float(raw_speed)))))
            except (TypeError, ValueError):
                speed = 50

        raw_min_b = device_cfg.get("min_brightness", 0)
        if isinstance(raw_min_b, bool):
            min_brightness = 0
        else:
            try:
                min_brightness = max(0, min(100, int(round(float(raw_min_b)))))
            except (TypeError, ValueError):
                min_brightness = 0

        raw_max_b = device_cfg.get("max_brightness", 100)
        if isinstance(raw_max_b, bool):
            max_brightness = 100
        else:
            try:
                max_brightness = max(0, min(100, int(round(float(raw_max_b)))))
            except (TypeError, ValueError):
                max_brightness = 100

        raw_density = device_cfg.get("wave_density", 50)
        if isinstance(raw_density, bool):
            wave_density = 50
        else:
            try:
                wave_density = max(0, min(100, int(round(float(raw_density)))))
            except (TypeError, ValueError):
                wave_density = 50

        raw_sat = device_cfg.get("saturation", 100)
        if isinstance(raw_sat, bool):
            saturation = 100
        else:
            try:
                saturation = max(0, min(100, int(round(float(raw_sat)))))
            except (TypeError, ValueError):
                saturation = 100

        mode = str(device_cfg.get("mode", "rainbow"))
        if mode == "rainbow":
            # Map speed [1..100] -> cycle_s: 50 -> 6.0s, 1 -> 18.0s, 100 -> 1.2s
            cycle_s = 18.0 - ((speed - 1) / 49.0) * 12.0 if speed <= 50 else 6.0 - ((speed - 50) / 50.0) * 4.8
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(
                        rainbow_frame(count, now_monotonic, cycle_s=cycle_s, saturation=saturation),
                        brightness,
                    ),
                    requires_animation=True,
                ),
                active_override=None,
                use_hardware_rainbow=False,
            )

        if mode == "random_rainbow":
            out = render_random_rainbow(count, now_monotonic, speed=speed, saturation=saturation)
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=True,
                ),
                active_override=None,
            )

        if mode == "spectrum_cycle":
            out = render_spectrum_cycle(count, now_monotonic, speed=speed)
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=True,
                ),
                active_override=None,
            )

        if mode == "pride":
            out = render_pride(count, now_monotonic, speed=speed)
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=True,
                ),
                active_override=None,
            )

        if mode == "trans_pride":
            out = render_trans_pride(count, now_monotonic, speed=speed)
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=True,
                ),
                active_override=None,
            )

        if mode == "sinusoidal":
            # Map speed [1..100] -> full breath period: 50 -> 3.972s, 1 -> 10.0s, 100 -> 1.0s
            period_s = 10.0 - ((speed - 1) / 49.0) * 6.028 if speed <= 50 else 3.972 - ((speed - 50) / 50.0) * 2.972
            color_hex = str(device_cfg.get("color_hex", DEFAULT_DOWNLOAD_COLOR_HEX))
            out = render_sinusoidal_pulse(
                count,
                now_monotonic,
                color_hex,
                full_period_s=period_s,
                min_brightness_pct=min_brightness,
                max_brightness_pct=max_brightness,
            )
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=True,
                ),
                active_override=None,
            )

        if mode in ("chase_fade", "chase", "random_flicker", "cyclop", "light_thread"):
            color_hex = str(device_cfg.get("color_hex", DEFAULT_DOWNLOAD_COLOR_HEX))
            if mode == "chase_fade":
                out = render_chase_fade(
                    count, now_monotonic, color_hex, speed=speed,
                    min_brightness_pct=min_brightness, max_brightness_pct=max_brightness,
                )
            elif mode == "chase":
                out = render_chase(
                    count, now_monotonic, color_hex, speed=speed,
                    min_brightness_pct=min_brightness, max_brightness_pct=max_brightness,
                )
            elif mode == "random_flicker":
                out = render_random_flicker(
                    count, now_monotonic, color_hex, speed=speed,
                    min_brightness_pct=min_brightness, max_brightness_pct=max_brightness,
                )
            elif mode == "cyclop":
                out = render_cyclop(
                    count, now_monotonic, color_hex, speed=speed,
                    min_brightness_pct=min_brightness, max_brightness_pct=max_brightness,
                )
            else:
                out = render_light_thread(
                    count, now_monotonic, color_hex, speed=speed,
                    min_brightness_pct=min_brightness, max_brightness_pct=max_brightness,
                    wave_density=wave_density,
                )
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=True,
                ),
                active_override=None,
            )

        if mode == "thermal":
            if not features.get("thermal_monitoring_enabled", True):
                return DeviceEvaluation(
                    device_id=device_id,
                    output=EffectOutput(leds=[BLACK] * count, requires_animation=False),
                    active_override=None,
                )
            source = str(device_cfg.get("thermal_source", "average"))
            temp_c = thermal_snapshot.get_source(source)
            custom_tc = global_settings.get("thermal_colors")
            out = render_thermal_frame(
                count,
                temp_c,
                now_monotonic,
                custom_colors=custom_tc if isinstance(custom_tc, dict) else None,
            )
            return DeviceEvaluation(
                device_id=device_id,
                output=EffectOutput(
                    leds=scale_leds_brightness(out.leds, brightness),
                    requires_animation=out.requires_animation,
                    thermal_error=out.thermal_error,
                ),
                active_override=None,
            )

        # Default: Static solid color
        color = hex_to_rgb(str(device_cfg.get("color_hex", DEFAULT_DOWNLOAD_COLOR_HEX)))
        return DeviceEvaluation(
            device_id=device_id,
            output=EffectOutput(
                leds=scale_leds_brightness([color] * count, brightness),
                requires_animation=False,
            ),
            active_override=None,
        )
