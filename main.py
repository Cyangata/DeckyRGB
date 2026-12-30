"""Decky Loader entrypoint for Cyangata/DeckyRGB (MIT License)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# Ensure vendored pure-Python modules are always importable
_PY_MODULES = Path(__file__).resolve().parent / "py_modules"
if _PY_MODULES.is_dir() and str(_PY_MODULES) not in sys.path:
    sys.path.insert(0, str(_PY_MODULES))

from deckyrgb.core.coordinator import DeckyRGBCoordinator  # noqa: E402


class Plugin:
    """Decky Loader Plugin class exposing typed async RPC methods."""

    def __init__(self) -> None:
        self._coord: DeckyRGBCoordinator | None = None

    def _get_coord(self) -> DeckyRGBCoordinator:
        if self._coord is None:
            self._coord = DeckyRGBCoordinator()
        return self._coord

    async def _main(self) -> None:
        try:
            await self._get_coord().start()
        except Exception as exc:
            print(f"[DeckyRGB] Startup error caught safely: {exc}")

    async def _unload(self) -> None:
        try:
            if self._coord is not None:
                await self._coord.stop()
        except Exception as exc:
            print(f"[DeckyRGB] Unload error caught safely: {exc}")

    async def _uninstall(self) -> None:
        await self._unload()

    async def _migration(self) -> None:
        pass

    async def get_state(self) -> dict[str, Any]:
        return self._get_coord().get_full_state()

    async def set_language(self, lang: str) -> dict[str, Any]:
        return self._get_coord().set_language(lang)

    async def notify_session_ready(self) -> dict[str, Any]:
        return await self._get_coord().notify_session_ready()

    async def notify_steam_exit(self) -> dict[str, Any]:
        return await self._get_coord().notify_steam_exit()

    async def notify_game_activity(self, running: bool) -> dict[str, Any]:
        return await self._get_coord().notify_game_activity(running)

    async def retry_setup(self) -> dict[str, Any]:
        return await self._get_coord().retry_setup()

    async def rescan_devices(self) -> dict[str, Any]:
        return await self._get_coord().rescan_devices()

    async def add_virtual_device(self, device_type: str, led_count: int = 8) -> dict[str, Any]:
        return await self._get_coord().add_virtual_device(device_type, led_count)

    async def clear_virtual_devices(self) -> dict[str, Any]:
        return await self._get_coord().clear_virtual_devices()

    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        return await self._get_coord().update_settings(patch)

    async def update_device(self, device_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return await self._get_coord().update_device(device_id, patch)

    async def set_live_preview(self, enabled: bool) -> dict[str, list[str]]:
        return await self._get_coord().set_live_preview(enabled)

    async def report_steam_download(self, active: bool, percent: float, paused: bool = False) -> dict[str, Any]:
        return await self._get_coord().report_steam_download(active, percent, paused)

    async def check_plugin_update(self) -> dict[str, Any]:
        return await self._get_coord().check_plugin_update()

    async def check_engine_update(self) -> dict[str, Any]:
        return await self._get_coord().check_engine_update()

    async def start_localsend_export(self) -> dict[str, Any]:
        return await self._get_coord().start_localsend_export()

    async def start_localsend_import(self) -> dict[str, Any]:
        return await self._get_coord().start_localsend_import()

    async def stop_localsend_session(self) -> dict[str, Any]:
        return await self._get_coord().stop_localsend_session()

    async def send_localsend_to_peer(self, peer_id: str) -> dict[str, Any]:
        return await self._get_coord().send_localsend_to_peer(peer_id)

    async def apply_localsend_import(self) -> dict[str, Any]:
        return await self._get_coord().apply_localsend_import()

    async def apply_plugin_update(self) -> dict[str, Any]:
        return await self._get_coord().apply_plugin_update()

    async def soft_restart_steam(self) -> dict[str, Any]:
        return await self._get_coord().soft_restart_steam()

    async def install_or_update_engine(self, version: str | None = None) -> dict[str, Any]:
        return await self._get_coord().install_or_update_engine(version)

    async def uninstall_engine(self) -> dict[str, Any]:
        return await self._get_coord().uninstall_engine()

    async def rollback_engine(self, target_version: str | None = None) -> dict[str, Any]:
        return await self._get_coord().rollback_engine(target_version)
