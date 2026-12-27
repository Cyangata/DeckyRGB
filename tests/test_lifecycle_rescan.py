"""Regression tests for boot, reboot, and wake-from-suspend zero-polling rescan recovery."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.coordinator import DeckyRGBCoordinator
from deckyrgb.engine.openrgb_sdk import OpenRGBDevice, OpenRGBMode


def _fake_device(idx: int, name: str) -> OpenRGBDevice:
    return OpenRGBDevice(
        index=idx,
        device_type="ledstrip",
        name=name,
        vendor="TestVendor",
        description="ARGB Strip",
        version="1.0",
        serial=f"SN-{idx}",
        location=f"HID-{idx}",
        active_mode=0,
        modes=[OpenRGBMode(index=0, name="Direct", value=0, flags=1 << 5)],
        led_count=16,
    )


class TestLifecycleRescan(unittest.IsolatedAsyncioTestCase):
    async def test_wake_from_suspend_restarts_running_engine_rescans_and_unsuspends_leds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_patch = {
                "DECKY_PLUGIN_SETTINGS_DIR": str(Path(tmp) / "settings"),
                "DECKY_PLUGIN_RUNTIME_DIR": str(Path(tmp) / "runtime"),
                "DECKY_PLUGIN_LOG_DIR": str(Path(tmp) / "logs"),
            }
            with patch.dict(os.environ, env_patch), patch("deckyrgb.core.coordinator.WAKE_STABILIZE_DELAY_S", 0.01):
                coord = DeckyRGBCoordinator()
                coord._running = True

                coord.engine_updater.is_engine_installed = lambda: True  # type: ignore[method-assign]
                coord.watchdog.stop_engine = AsyncMock()  # type: ignore[method-assign]
                coord.watchdog.run_hardware_bootstrap = AsyncMock(return_value=(True, "OK"))  # type: ignore[method-assign]
                coord.watchdog.start_engine = AsyncMock(return_value=True)  # type: ignore[method-assign]
                coord.sdk.disconnect = AsyncMock()  # type: ignore[method-assign]
                coord.sdk.connect = AsyncMock(return_value=True)  # type: ignore[method-assign]
                coord.sdk.connected = True
                coord.sdk.get_devices = AsyncMock(return_value=[_fake_device(0, "ARGB Strip")])  # type: ignore[method-assign]
                coord.sdk.blackout_device = AsyncMock()  # type: ignore[method-assign]

                # Initial discovery populates 1 device
                await coord._refresh_devices_unlocked()
                self.assertEqual(len(coord.registry.all()), 1)

                # Simulate system suspend -> LEDs turn off and animator enters suspended state
                await coord._handle_system_sleep()
                self.assertTrue(coord._is_sleeping)
                self.assertTrue(coord.animator._is_suspended)
                coord.sdk.blackout_device.assert_awaited_once()

                # Simulate system wake -> MUST stop & restart OpenRGB daemon (even if still running!),
                # re-scan hardware devices, and clear animator suspended flag so LEDs turn right back on!
                coord.sdk.connected = True
                await coord._handle_system_wake()

                coord.watchdog.stop_engine.assert_awaited()
                coord.watchdog.run_hardware_bootstrap.assert_awaited_once()
                coord.watchdog.start_engine.assert_awaited_once()
                self.assertFalse(coord._is_sleeping)
                self.assertFalse(coord.animator._is_suspended)
                self.assertEqual(len(coord.registry.all()), 1)

                # Immediate duplicate wake signal (e.g., clock jump + D-Bus) is deduplicated (zero extra CPU)
                await coord._handle_system_wake()
                self.assertEqual(coord.watchdog.start_engine.await_count, 1)

                coord._cancel_followup_task()
                coord.thermal.close()

    async def test_deferred_followup_runs_only_when_saved_devices_missing_then_stops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_patch = {
                "DECKY_PLUGIN_SETTINGS_DIR": str(Path(tmp) / "settings"),
                "DECKY_PLUGIN_RUNTIME_DIR": str(Path(tmp) / "runtime"),
                "DECKY_PLUGIN_LOG_DIR": str(Path(tmp) / "logs"),
            }
            with (
                patch.dict(os.environ, env_patch),
                patch("deckyrgb.core.coordinator.RESCAN_FOLLOWUP_DELAYS_S", (0.02, 0.04)),
            ):
                coord = DeckyRGBCoordinator()
                coord._running = True
                # Pretend 2 devices were connected prior to reboot/sleep
                coord.store.update_top_level({"last_connected_devices": ["ledstrip_old1", "ledstrip_old2"]})

                coord.engine_updater.is_engine_installed = lambda: True  # type: ignore[method-assign]
                coord.watchdog.stop_engine = AsyncMock()  # type: ignore[method-assign]
                coord.watchdog.run_hardware_bootstrap = AsyncMock(return_value=(True, "OK"))  # type: ignore[method-assign]
                coord.watchdog.start_engine = AsyncMock(return_value=True)  # type: ignore[method-assign]
                coord.sdk.disconnect = AsyncMock()  # type: ignore[method-assign]
                coord.sdk.connect = AsyncMock(return_value=True)  # type: ignore[method-assign]
                coord.sdk.connected = True

                # Pass 1 on early boot returns only 1 of the 2 expected devices; follow-up pass finds both!
                call_num = 0

                async def _mock_get_devices() -> list[OpenRGBDevice]:
                    nonlocal call_num
                    call_num += 1
                    if call_num <= 6:
                        return [_fake_device(0, "Strip A")]
                    return [_fake_device(0, "Strip A"), _fake_device(1, "Strip B")]

                coord.sdk.get_devices = _mock_get_devices  # type: ignore[method-assign]

                real_sleep = __import__("asyncio").sleep

                async def _fast_sleep(_delay: float) -> None:
                    await real_sleep(0.002)

                with patch("deckyrgb.core.coordinator.asyncio.sleep", side_effect=_fast_sleep):
                    await coord._restart_engine_and_rescan_unlocked("early_boot")
                    self.assertEqual(len(coord.registry.all()), 1)
                    self.assertTrue(coord._needs_deferred_followup())

                    coord._schedule_bounded_followup_rescans("boot")
                    assert coord._followup_task is not None
                    await coord._followup_task

                # Both devices are now detected and follow-up stopped cleanly after Pass 1 (without needing Pass 2!)
                self.assertEqual(len(coord.registry.all()), 2)
                self.assertFalse(coord._needs_deferred_followup())
                self.assertEqual(coord.watchdog.start_engine.await_count, 2)
                coord.thermal.close()


if __name__ == "__main__":
    unittest.main()
