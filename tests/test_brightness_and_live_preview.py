"""Tests for global brightness scaling (1%-100% across all modes) and live LED preview streaming."""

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
    def test_brightness_scaling_across_all_modes_and_levels(self) -> None:
        sm = LightingStateMachine()
        gs = default_settings()
        thermal = ThermalSnapshot(cpu_c=65.0, gpu_c=65.0, average_c=65.0)
        dl_off = DownloadState(active=False, percent=0.0, source="none")
        dl_on = DownloadState(active=True, percent=50.0, source="cef")

        # 1. Static mode across 1%, 2%, 3%, 10%, 50%, 80%, 100%
        for pct in (1, 2, 3, 10, 50, 80, 100):
            cfg = default_device_config()
            cfg["mode"] = "static"
            cfg["color_hex"] = "59BDE9"
            cfg["brightness"] = pct
            ev = sm.evaluate_device("dev:1", 4, False, cfg, gs, dl_off, thermal, 1.0)
            expected = scale_leds_brightness([(89, 189, 233)] * 4, pct)
            self.assertEqual(ev.output.leds, expected)
            # Even at 1%, #59BDE9 stays visibly glowing (>0)
            self.assertGreater(max(ev.output.leds[0]), 0)

        # 2. Rainbow mode: 100% uses zero-CPU hardware rainbow; <100% switches to software rainbow scaled
        cfg_rb = default_device_config()
        cfg_rb["mode"] = "rainbow"
        cfg_rb["brightness"] = 100
        ev_hw = sm.evaluate_device("dev:1", 8, True, cfg_rb, gs, dl_off, thermal, 2.0)
        self.assertTrue(ev_hw.use_hardware_rainbow)

        cfg_rb["brightness"] = 10
        ev_sw = sm.evaluate_device("dev:1", 8, True, cfg_rb, gs, dl_off, thermal, 2.0)
        self.assertFalse(ev_sw.use_hardware_rainbow)
        self.assertTrue(ev_sw.output.requires_animation)
        self.assertEqual(len(ev_sw.output.leds), 8)
        for r, g, b in ev_sw.output.leds:
            self.assertLessEqual(max(r, g, b), 26)  # <= 10% of 255

        # 3. Thermal mode scales smoothly with brightness
        cfg_th = default_device_config()
        cfg_th["mode"] = "thermal"
        cfg_th["brightness"] = 20
        ev_th = sm.evaluate_device("dev:1", 4, False, cfg_th, gs, dl_off, thermal, 2.0)
        self.assertLessEqual(max(ev_th.output.leds[0]), 51)
        self.assertGreater(max(ev_th.output.leds[0]), 0)

        # 4. SteamOS Download override (bar AND pulse) obeys brightness too!
        cfg_dl = default_device_config()
        cfg_dl["steamos_linked"] = True
        cfg_dl["brightness"] = 10
        gs["download_effect"]["style"] = "bar"
        ev_bar = sm.evaluate_device("dev:1", 8, True, cfg_dl, gs, dl_on, thermal, 10.0)
        self.assertEqual(ev_bar.active_override, "download_bar")
        # First half lit at <=10%, second half black
        self.assertGreater(max(ev_bar.output.leds[0]), 0)
        self.assertLessEqual(max(ev_bar.output.leds[0]), 24)
        self.assertEqual(ev_bar.output.leds[-1], BLACK)

        gs["download_effect"]["style"] = "pulse"
        # At peak (t = 10.0 + 1.986)
        ev_pulse = sm.evaluate_device("dev:1", 4, True, cfg_dl, gs, dl_on, thermal, 11.986)
        self.assertEqual(ev_pulse.active_override, "download_pulse")
        self.assertGreater(max(ev_pulse.output.leds[0]), 0)
        self.assertLessEqual(max(ev_pulse.output.leds[0]), 24)

    def test_store_clamps_and_migrates_brightness(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            # Legacy settings.json without brightness field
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

            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": 0})["brightness"], 1)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": -42})["brightness"], 1)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": 999})["brightness"], 100)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": 3})["brightness"], 3)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": True})["brightness"], 3)
            self.assertEqual(store.update_device_config("dev:legacy", {"brightness": "bad"})["brightness"], 3)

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

                # Live preview OFF -> hardware rainbow used, 0 live events emitted
                await anim._render_once()
                self.assertEqual(len(emitted), 0)
                self.assertEqual(anim._last_hw_mode.get(dev_id), "hw_rainbow")

                # Live preview ON -> switches to software rainbow and emits 8 #RRGGBB hexes
                anim.set_live_preview(True)
                await anim._render_once()
                self.assertEqual(len(emitted), 1)
                self.assertIn(dev_id, emitted[0])
                self.assertEqual(len(emitted[0][dev_id]), 8)
                self.assertTrue(all(len(h) == 7 and h.startswith("#") for h in emitted[0][dev_id]))

                # Live preview OFF again -> returns to zero-CPU hardware rainbow and stops emitting
                anim.set_live_preview(False)
                await anim._render_once()
                self.assertEqual(len(emitted), 1)
                self.assertEqual(anim._last_hw_mode.get(dev_id), "hw_rainbow")

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
