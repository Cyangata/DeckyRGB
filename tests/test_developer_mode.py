import asyncio
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from deckyrgb.core.animator import LightingAnimator
from deckyrgb.core.state_machine import LightingStateMachine
from deckyrgb.engine.device_registry import DeviceRegistry
from deckyrgb.storage.atomic_store import AtomicConfigStore, default_settings


class DeveloperModeTests(unittest.TestCase):
    def test_default_developer_mode_is_false(self) -> None:
        cfg = default_settings()
        self.assertIn("developer_mode", cfg["features"])
        self.assertFalse(cfg["features"]["developer_mode"])

    def test_animator_renders_virtual_devices(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            store.update_top_level({"features": {"developer_mode": True}})
            store.update_device_config("sim_ram_1", {"mode": "static", "color_hex": "00FF00", "brightness": 100})

            virtual_devices = [
                {
                    "id": "sim_ram_1",
                    "name": "Simulated DRAM #1",
                    "vendor": "DeckyRGB Simulator",
                    "type": "ram",
                    "led_count": 8,
                    "is_single_led": False,
                    "modes": ["Direct"],
                }
            ]

            sdk = MagicMock()
            sdk.connected = False
            registry = DeviceRegistry()
            sm = LightingStateMachine()

            async def _noop() -> None:
                return None

            animator = LightingAnimator(
                logger=logging.getLogger("test"),
                sdk=sdk,
                registry=registry,
                store=store,
                state_machine=sm,
                on_thermal_error=_noop,
                virtual_devices_fn=lambda: list(virtual_devices),
            )
            animator.set_live_preview(True)

            asyncio.run(animator._render_once())
            snap = animator.get_live_leds_snapshot()
            self.assertIn("sim_ram_1", snap)
            self.assertEqual(len(snap["sim_ram_1"]), 8)
            self.assertTrue(all(c == "#00FF00" for c in snap["sim_ram_1"]))

            # Clearing virtual devices + pruning removes stale frame
            virtual_devices.clear()
            animator.prune_stale_devices(set())
            self.assertNotIn("sim_ram_1", animator.get_live_leds_snapshot())

    def test_simulated_device_reacts_to_steam_downloads(self) -> None:
        from deckyrgb.telemetry.steam_downloads import DownloadState

        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            store.update_top_level({
                "features": {"developer_mode": True, "steamos_downloads_enabled": True},
                "download_effect": {"style": "bar", "color_hex": "0005FF", "min_brightness": 0, "max_brightness": 100},
            })
            store.update_device_config("sim_claw_1", {"mode": "rainbow", "steamos_linked": True, "brightness": 100})

            virtual_devices = [
                {
                    "id": "sim_claw_1",
                    "name": "MSI Claw #1",
                    "vendor": "DeckyRGB Simulator",
                    "type": "msi_claw",
                    "led_count": 4,
                    "is_single_led": False,
                    "modes": ["Direct"],
                }
            ]

            sdk = MagicMock()
            sdk.connected = False
            registry = DeviceRegistry()
            sm = LightingStateMachine()

            async def _noop() -> None:
                return None

            emitted: list[dict[str, list[str]]] = []

            async def _capture(payload: dict[str, list[str]]) -> None:
                emitted.append(payload)

            animator = LightingAnimator(
                logger=logging.getLogger("test"),
                sdk=sdk,
                registry=registry,
                store=store,
                state_machine=sm,
                on_thermal_error=_noop,
                on_live_leds=_capture,
                virtual_devices_fn=lambda: list(virtual_devices),
            )
            animator.set_live_preview(True)
            animator.set_download_state(DownloadState(active=True, percent=50.0, source="cef"))

            asyncio.run(animator._render_once())
            self.assertEqual(animator.active_overrides.get("sim_claw_1"), "download_bar")
            snap = animator.get_live_leds_snapshot()
            self.assertIn("sim_claw_1", snap)
            # First half lit blue (#0005FF), second half off (#000000)
            self.assertEqual(snap["sim_claw_1"][:2], ["#0005FF", "#0005FF"])
            self.assertEqual(snap["sim_claw_1"][2:], ["#000000", "#000000"])
            self.assertTrue(len(emitted) >= 1)


if __name__ == "__main__":
    unittest.main()
