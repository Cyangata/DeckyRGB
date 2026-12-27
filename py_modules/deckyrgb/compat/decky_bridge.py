"""Compatibility bridge shielding DeckyRGB from minor Decky Loader SDK changes."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

try:
    import decky as _decky_mod  # type: ignore[import-not-found]
except Exception:
    try:
        import decky_plugin as _decky_mod  # type: ignore[import-not-found]
    except Exception:
        _decky_mod = None


class DeckyBridge:
    """Provides safe access to Decky Loader paths, user identity, logging, and frontend events."""

    def __init__(self) -> None:
        self._mod = _decky_mod
        self.plugin_dir = self._resolve_dir(
            "DECKY_PLUGIN_DIR",
            Path(__file__).resolve().parents[3],
        )
        self.settings_dir = self._resolve_dir(
            "DECKY_PLUGIN_SETTINGS_DIR",
            Path.home() / ".config" / "DeckyRGB" / "settings",
        )
        self.runtime_dir = self._resolve_dir(
            "DECKY_PLUGIN_RUNTIME_DIR",
            Path.home() / ".local" / "share" / "DeckyRGB" / "runtime",
        )
        self.log_dir = self._resolve_dir(
            "DECKY_PLUGIN_LOG_DIR",
            Path.home() / ".local" / "share" / "DeckyRGB" / "logs",
        )
        self.decky_user = self._resolve_str(
            "DECKY_USER",
            os.environ.get("SUDO_USER") or os.environ.get("USER") or "deck",
        )
        self.decky_user_home = self._resolve_dir(
            "DECKY_USER_HOME",
            Path(f"/home/{self.decky_user}") if Path(f"/home/{self.decky_user}").exists() else Path.home(),
        )
        self.logger: logging.Logger = self._resolve_logger()

        for directory in (self.settings_dir, self.runtime_dir, self.log_dir):
            directory.mkdir(parents=True, exist_ok=True)

    def _resolve_str(self, attr: str, fallback: str) -> str:
        if self._mod is not None and hasattr(self._mod, attr):
            val = getattr(self._mod, attr)
            if isinstance(val, str) and val.strip():
                return val.strip()
        env_val = os.environ.get(attr, "").strip()
        return env_val if env_val else fallback

    def _resolve_dir(self, attr: str, fallback: Path) -> Path:
        raw = self._resolve_str(attr, "")
        return Path(raw) if raw else fallback

    def _resolve_logger(self) -> logging.Logger:
        if self._mod is not None and hasattr(self._mod, "logger"):
            mod_logger = getattr(self._mod, "logger")
            if isinstance(mod_logger, logging.Logger):
                return mod_logger
        return logging.getLogger("DeckyRGB")

    @property
    def scripts_dir(self) -> Path:
        direct = self.plugin_dir / "scripts"
        if direct.is_dir():
            return direct
        dev_path = self.plugin_dir / "defaults" / "scripts"
        return dev_path

    @property
    def manifests_dir(self) -> Path:
        direct = self.plugin_dir / "manifests"
        if direct.is_dir():
            return direct
        return self.plugin_dir / "defaults" / "manifests"

    async def emit(self, event_name: str, payload: dict[str, Any]) -> None:
        """Emit an event to the frontend safely without raising if Decky API changed."""
        if self._mod is None or not hasattr(self._mod, "emit"):
            return
        try:
            await self._mod.emit(event_name, payload)
        except Exception as exc:
            self.logger.debug("Decky emit(%s) failed safely: %s", event_name, exc)
