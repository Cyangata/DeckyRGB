"""Tests for 0-100% brightness scaling, glitch-free rainbow, smooth transitions, and live LED preview."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.animator import LightingAnimator
from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.effects.base import BLACK, scale_leds_brightness
from deckyrgb.engine.device_registry import DeviceRegistry
from deckyrgb.engine.openrgb_sdk import OpenRGBDevice, OpenRGBMode
from deckyrgb.storage.atomic_store import AtomicConfigStore, default_device_config, default_settings
from deckyrgb.telemetry.hwmon_sensors import ThermalSnapshot
from deckyrgb.telemetry.steam_downloads import DownloadState


class _FakeSDK:
    def __init__(self) -> None:
        self.connected = True
        self.modes_set: list[tuple[int, int]] = []
        self.led_updates: list[tuple[int, list[tuple[int, int, int]]]] = []

    async def set_mode(self, device: OpenRGBDevice, mode_index: int, **_kwargs) -> None:
        self.modes_set.append((device.index, mode_index))

    async def update_leds(self, device_index: int, colors: list[tuple[int, int, int]]) -> None:
        self.led_updates.append((device_index, list(colors)))


class TestBrightnessAndLivePreview(unittest.TestCase):
    def test_brightness_scaling_0_to_100_across_all_modes(self) -> None:
        sm = LightingStateMachine()
        gs = default_settings()
        thermal = ThermalSnapshot(cpu_c=65.0, gpu_c=65.0, average_c=65.0)
        dl_off = DownloadState(active=False, percent=0.0, source="none")
        dl_on = DownloadState(active=True, percent=50.0, source="cef")

        # 0. Brightness 0% MUST turn LEDs completely OFF (#000000) in EVERY mode
        for mode in ("static", "rainbow", "thermal"):
            cfg_zero = default_device_config()
            cfg_zero["mode"] = mode
            cfg_zero["color_hex"] = "FFFFFF"
            cfg_zero["brightness"] = 0
            ev0 = sm.evaluate_device("dev:1", 4, True, cfg_zero, gs, dl_off, thermal, 2.0)
            self.assertEqual(ev0.output.leds, [BLACK] * 4)
            self.assertFalse(ev0.output.requires_animation)

        # Brightness 0% also turns off LEDs during active Steam download (bar and pulse)
        for style in ("bar", "pulse"):
            gs["download_effect"]["style"] = style
            cfg_dl0 = default_device_config()
            cfg_dl0["steamos_linked"] = True
            cfg_dl0["brightness"] = 0
            ev_dl0 = sm.evaluate_device("dev:1", 4, True, cfg_dl0, gs, dl_on, thermal, 11.986)
            self.assertEqual(ev_dl0.output.leds, [BLACK] * 4)
            self.assertFalse(ev_dl0.output.requires_animation)

        # 1. Static mode across 1%, 2%, 3%, 10%, 50%, 80%, 100%
        for pct in (1, 2, 3, 10, 50, 80, 100):
            cfg = default_device_config()
            cfg["mode"] = "static"
            cfg["color_hex"] = "59BDE9"
            cfg["brightness"] = pct
            ev = sm.evaluate_device("dev:1", 4, False, cfg, gs, dl_off, thermal, 1.0)
            expected = scale_leds_brightness([(89, 189, 233)] * 4, pct)
            self.assertEqual(ev.output.leds, expected)
            self.assertGreater(max(ev.output.leds[0]), 0)

        # 2. Rainbow at 100% AND 99% both use consistent software rainbow (no 100% mode-switch glitch!)
        cfg_rb100 = default_device_config()
        cfg_rb100["mode"] = "rainbow"
        cfg_rb100["brightness"] = 100
        ev_100 = sm.evaluate_device("dev:1", 8, True, cfg_rb100, gs, dl_off, thermal, 2.0)
        self.assertFalse(ev_100.use_hardware_rainbow)
        self.assertTrue(ev_100.output.requires_animation)
        self.assertEqual(len(ev_100.output.leds), 8)

        cfg_rb10 = default_device_config()
        cfg_rb10["mode"] = "rainbow"
        cfg_rb10["brightness"] = 10
        ev_10 = sm.evaluate_device("dev:1", 8, True, cfg_rb10, gs, dl_off, thermal, 2.0)
        self.assertFalse(ev_10.use_hardware_rainbow)
        self.assertEqual(ev_10.output.leds, scale_leds_brightness(ev_100.output.leds, 10))

        # 3. Thermal mode scales smoothly with brightness
        cfg_th = default_device_config()
        cfg_th["mode"] = "thermal"
        cfg_th["brightness"] = 20
        ev_th = sm.evaluate_device("dev:1", 4, False, cfg_th, gs, dl_off, thermal, 2.0)
        self.assertLessEqual(max(ev_th.output.leds[0]), 51)
        self.assertGreater(max(ev_th.output.leds[0]), 0)

        # 4. SteamOS Download override (bar AND pulse) obeys brightness
        cfg_dl = default_device_config()
        cfg_dl["steamos_linked"] = True
        cfg_dl["brightness"] = 10
        gs["download_effect"]["style"] = "bar"
        ev_bar = sm.evaluate_device("dev:1", 8, True, cfg_dl, gs, dl_on, thermal, 10.0)
        self.assertEqual(ev_bar.active_override, "download_bar")
        self.assertGreater(max(ev_bar.output.leds[0]), 0)
        self.assertLessEqual(max(ev_bar.output.leds[0]), 26)
        self.assertEqual(ev_bar.output.leds[-1], BLACK)

        gs["download_effect"]["style"] = "pulse"
        ev_pulse = sm.evaluate_device("dev:1", 4, True, cfg_dl, gs, dl_on, thermal, 11.986 + 1.986)
        self.assertEqual(ev_pulse.active_override, "download_pulse")
        self.assertGreater(max(ev_pulse.output.leds[0]), 0)
        self.assertLessEqual(max(ev_pulse.output.leds[0]), 26)

    def test_store_clamps_0_to_100_and_persists_smooth_transitions_feature(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "settings.json").write_text(
                json.dumps(
                    {
                        "devices": {
                            "dev:legacy": {"enabled": True, "mode": "static", "color_hex": "FF0000"},
                        }
                    }
                ),
                encoding="utf-8",
            )
            store = AtomicConfigStore(p)
            self.assertEqual(store.data["devices"]["dev:legacy"]["brightness"], 100)
            self.assertTrue(store.data["features"]["smooth_transitions_enabled"])

            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": 0})["brightness"], 0)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": -42})["brightness"], 0)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": 999})["brightness"], 100)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": 3})["brightness"], 3)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": True})["brightness"], 3)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": "bad"})["brightness"], 3)

            store.update_top_level({"features": {"smooth_transitions_enabled": False}})
            self.assertFalse(store.data["features"]["smooth_transitions_enabled"])

    def test_smooth_transitions_crossfade_and_suspend_is_instant(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            sdk = _FakeSDK()
            reg = DeviceRegistry()
            anim = LightingAnimator(
                logger=logging.getLogger("test"),
                sdk=sdk,  # type: ignore[arg-type]
                registry=reg,
                store=store,
                state_machine=LightingStateMachine(),
                on_thermal_error=lambda: asyncio.sleep(0),
            )
            dev_id = "dev:1"
            red = [(255, 0, 0)] * 4
            blue = [(0, 0, 255)] * 4
            off = [BLACK] * 4

            # Initial state: Red
            out0, active0 = anim._apply_smooth_transition(
                dev_id, red, ("none", True, "static", "FF0000", 100, "average", None), 10.0, True, False
            )
            self.assertEqual(out0, red)
            self.assertFalse(active0)

            # Switch Red -> Blue with smooth transitions ON:
            # At t=10.0 (start), still near Red and transitioning=True
            out_start, active_start = anim._apply_smooth_transition(
                dev_id, blue, ("none", True, "static", "0000FF", 100, "average", None), 10.0, True, False
            )
            self.assertTrue(active_start)
            self.assertEqual(out_start, red)

            # Midway at t=10.225 (50% of 0.45s), smoothly blended magenta (~128, 0, 128)
            out_mid, active_mid = anim._apply_smooth_transition(
                dev_id, blue, ("none", True, "static", "0000FF", 100, "average", None), 10.225, True, False
            )
            self.assertTrue(active_mid)
            self.assertGreater(out_mid[0][0], 80)
            self.assertGreater(out_mid[0][2], 80)

            # At t=10.50 (>= 0.45s), settled on exact Blue and transitioning=False
            out_end, active_end = anim._apply_smooth_transition(
                dev_id, blue, ("none", True, "static", "0000FF", 100, "average", None), 10.50, True, False
            )
            self.assertFalse(active_end)
            self.assertEqual(out_end, blue)

            # Suspend MUST bypass smooth transition and black out IMMEDIATELY on frame 0
            out_susp, active_susp = anim._apply_smooth_transition(
                dev_id, off, ("suspend", True, "static", "0000FF", 100, "average", None), 11.0, True, True
            )
            self.assertFalse(active_susp)
            self.assertEqual(out_susp, off)

            # With smooth_transitions_enabled=False, state changes are instant
            anim._apply_smooth_transition(
                dev_id, red, ("none", True, "static", "FF0000", 100, "average", None), 12.0, False, False
            )
            out_instant, active_instant = anim._apply_smooth_transition(
                dev_id, blue, ("none", True, "static", "0000FF", 100, "average", None), 12.0, False, False
            )
            self.assertFalse(active_instant)
            self.assertEqual(out_instant, blue)

    def test_animator_live_preview_emits_only_when_enabled_and_streams_rainbow(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                store = AtomicConfigStore(Path(td))
                sdk = _FakeSDK()
                reg = DeviceRegistry()
                sdk_dev = OpenRGBDevice(
                    index=0,
                    device_type="ram",
                    name="ENE DRAM",
                    vendor="ENE",
                    description="RAM",
                    version="1.0",
                    serial="SN1",
                    location="i2c-0",
                    active_mode=0,
                    modes=[
                        OpenRGBMode(index=0, name="Direct", value=0, flags=1 << 5),
                        OpenRGBMode(index=1, name="Rainbow", value=1, flags=0),
                    ],
                    led_count=8,
                )
                registered = reg.refresh([sdk_dev])
                dev_id = registered[0].device_id
                store.update_device_config(dev_id, {"mode": "rainbow", "brightness": 100})

                emitted: list[dict[str, list[str]]] = []

                async def _noop_err() -> None:
                    pass

                async def _on_live(payload: dict[str, list[str]]) -> None:
                    emitted.append(payload)

                anim = LightingAnimator(
                    logger=logging.getLogger("test"),
                    sdk=sdk,  # type: ignore[arg-type]
                    registry=reg,
                    store=store,
                    state_machine=LightingStateMachine(),
                    on_thermal_error=_noop_err,
                    on_live_leds=_on_live,
                )

                # Live preview OFF -> software rainbow runs in Direct mode, 0 live events emitted
                await anim._render_once()
                self.assertEqual(len(emitted), 0)
                self.assertEqual(anim._last_hw_mode.get(dev_id), "per_led_0")

                # Live preview ON -> emits 8 #RRGGBB hexes with zero mode switch
                anim.set_live_preview(True)
                await anim._render_once()
                self.assertEqual(len(emitted), 1)
                self.assertIn(dev_id, emitted[0])
                self.assertEqual(len(emitted[0][dev_id]), 8)
                self.assertTrue(all(len(h) == 7 and h.startswith("#") for h in emitted[0][dev_id]))

                # Live preview OFF again -> stops emitting cleanly
                anim.set_live_preview(False)
                await anim._render_once()
                self.assertEqual(len(emitted), 1)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
