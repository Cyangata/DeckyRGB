"""Tests for periodic notify-only update checks (weekly / monthly / never)."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.core.coordinator import DeckyRGBCoordinator
from deckyrgb.storage.atomic_store import AtomicConfigStore


class TestUpdateScheduler(unittest.TestCase):
    def test_store_persists_and_validates_update_check_interval(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = AtomicConfigStore(Path(td))
            self.assertEqual(store.data["update_check_interval"], "weekly")
            store.update_top_level({"update_check_interval": "monthly"})
            self.assertEqual(store.data["update_check_interval"], "monthly")
            store.update_top_level({"update_check_interval": "never"})
            self.assertEqual(store.data["update_check_interval"], "never")
            store.update_top_level({"update_check_interval": "hourly"})  # invalid -> ignored
            self.assertEqual(store.data["update_check_interval"], "never")

    def test_scheduled_check_notifies_plugin_and_engine_never_auto_installs(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                coord = DeckyRGBCoordinator()
                coord.store = AtomicConfigStore(Path(td))
                coord._language = "es"
                coord._started_mono = 0.0

                emitted: list[tuple[str, dict]] = []

                async def _fake_emit(event: str, payload: dict) -> None:
                    emitted.append((event, payload))

                coord.bridge.emit = _fake_emit  # type: ignore[method-assign]
                coord.localsend = None  # type: ignore[assignment]
                coord.plugin_updater.check_for_updates = AsyncMock(
                    return_value={"ok": True, "update_available": True, "latest_version": "1.2.0"}
                )
                coord.plugin_updater.apply_update = AsyncMock()
                coord.engine_updater.get_status_summary = MagicMock(
                    return_value={"installed": True, "update_available": True, "latest_available": "1.2"}
                )
                coord.engine_updater.install_version = AsyncMock()

                # 1. Boot delay guard (<25s) -> skips check
                ran_early = await coord._maybe_run_scheduled_update_check(now_mono=5.0, now_wall=1_000_000.0)
                self.assertFalse(ran_early)
                self.assertEqual(len(emitted), 0)

                # 2. First weekly check due -> notifies BOTH DeckyRGB and OpenRGB, never auto-installs
                ran = await coord._maybe_run_scheduled_update_check(now_mono=40.0, now_wall=1_000_000.0)
                self.assertTrue(ran)
                self.assertEqual(len(emitted), 2)
                kinds = {p["kind"] for _, p in emitted}
                self.assertEqual(kinds, {"plugin_update_available", "engine_update_available"})
                coord.plugin_updater.apply_update.assert_not_called()
                coord.engine_updater.install_version.assert_not_called()

                # 3. 3 days later (< 7 days) -> does NOT re-check
                ran_soon = await coord._maybe_run_scheduled_update_check(
                    now_mono=50.0, now_wall=1_000_000.0 + (3 * 86400.0)
                )
                self.assertFalse(ran_soon)
                self.assertEqual(coord.plugin_updater.check_for_updates.await_count, 1)

                # 4. 8 days later (>= 7 days) -> checks again, does NOT re-toast same versions
                ran_week = await coord._maybe_run_scheduled_update_check(
                    now_mono=60.0, now_wall=1_000_000.0 + (8 * 86400.0)
                )
                self.assertTrue(ran_week)
                self.assertEqual(len(emitted), 2)  # No duplicate toast spam

                # 5. Set to "never" -> skips completely even 60 days later
                coord.store.update_top_level({"update_check_interval": "never"})
                ran_never = await coord._maybe_run_scheduled_update_check(
                    now_mono=70.0, now_wall=1_000_000.0 + (60 * 86400.0)
                )
                self.assertFalse(ran_never)

                # 6. When up-to-date (no update available), emits ZERO toasts
                emitted.clear()
                coord.store.update_top_level({"update_check_interval": "weekly", "update_check_state": {"last_checked_ts": 0.0}})
                coord.plugin_updater.check_for_updates = AsyncMock(
                    return_value={"ok": True, "update_available": False, "latest_version": "1.1.9"}
                )
                coord.engine_updater.get_status_summary = MagicMock(
                    return_value={"installed": True, "update_available": False, "latest_available": "1.1"}
                )
                ran_up_to_date = await coord._maybe_run_scheduled_update_check(
                    now_mono=80.0, now_wall=2_000_000.0
                )
                self.assertTrue(ran_up_to_date)
                self.assertEqual(len(emitted), 0)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
