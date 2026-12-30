"""Power-loss resilient atomic JSON configuration store with automatic backup recovery."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from deckyrgb.constants import (
    DEFAULT_DOWNLOAD_COLOR_HEX,
    DEFAULT_THERMAL_COLORS,
    HEX_COLOR_RE,
    SETTINGS_SCHEMA_VERSION,
)


VALID_LIGHTING_MODES = frozenset({
    "static",
    "rainbow",
    "random_rainbow",
    "spectrum_cycle",
    "sinusoidal",
    "chase_fade",
    "chase",
    "random_flicker",
    "cyclop",
    "light_thread",
    "trans_pride",
    "thermal",
    "off",
})
VALID_DOWNLOAD_STYLES = frozenset({
    "bar",
    "pulse",
    "chase_fade",
    "chase",
    "random_flicker",
    "cyclop",
    "light_thread",
})


def default_settings() -> dict[str, Any]:
    """Return a clean default configuration dictionary."""
    return {
        "schema_version": SETTINGS_SCHEMA_VERSION,
        "master_enabled": True,
        "blackout": False,
        "last_selected_device": "ALL",
        "last_connected_devices": [],
        "language": "auto",
        "features": {
            "steamos_downloads_enabled": True,
            "thermal_monitoring_enabled": True,
            "turn_off_on_suspend": True,
            "smooth_transitions_enabled": True,
            "backup_beta_enabled": False,
            "developer_mode": False,
            "auto_check_updates": False,
        },
        "download_effect": {
            "style": "pulse",  # "bar" | "pulse" | "chase_fade" | "chase" | "random_flicker" | "cyclop" | "light_thread"
            "color_hex": DEFAULT_DOWNLOAD_COLOR_HEX,
            "min_brightness": 0,  # 0..100
            "max_brightness": 100,  # 0..100
            "wave_density": 50,  # 0..100 (Flamé wave continuity)
            "speed": 50,  # 1..100
        },
        "thermal_colors": dict(DEFAULT_THERMAL_COLORS),
        "update_check_interval": "weekly",  # "weekly" | "monthly" | "auto_dnd" | "never"
        "update_check_state": {
            "last_checked_ts": 0.0,
            "last_notified_plugin_version": "",
            "last_notified_engine_version": "",
            "localsend_last_checked_ts": 0.0,
        },
        "devices": {},
    }


def default_device_config() -> dict[str, Any]:
    """Return safe defaults for a newly discovered RGB device."""
    return {
        "enabled": True,
        "steamos_linked": True,
        "mode": "rainbow",  # "static" | "rainbow" | "sinusoidal" | "thermal" | "off"
        "color_hex": DEFAULT_DOWNLOAD_COLOR_HEX,
        "brightness": 100,  # 0..100
        "min_brightness": 0,  # 0..100
        "max_brightness": 100,  # 0..100
        "wave_density": 50,  # 0..100 (Flamé wave continuity)
        "saturation": 100,  # 0..100 (used by rainbow & random_rainbow)
        "speed": 50,  # 1..100
        "thermal_source": "average",  # "average" | "cpu" | "gpu" | "gpu2" | "gpu3" | "gpu4"
        "native_mode_name": "",
    }


def sanitize_speed(value: Any, fallback: int = 50) -> int:
    """Validate and clamp animation speed percentage to integer [1, 100]."""
    if isinstance(value, bool):
        return fallback
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return fallback
    return max(1, min(100, num))


def sanitize_brightness(value: Any, fallback: int = 100) -> int:
    """Validate and clamp brightness percentage to integer [0, 100]."""
    if isinstance(value, bool):
        return fallback
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return fallback
    return max(0, min(100, num))


def sanitize_hex_color(value: Any, fallback: str = DEFAULT_DOWNLOAD_COLOR_HEX) -> str:
    """Validate and normalize a 6-digit uppercase HEX color string."""
    if not isinstance(value, str):
        return fallback
    cleaned = value.strip().lstrip("#").upper()
    if HEX_COLOR_RE.match(cleaned):
        return cleaned
    return fallback


class AtomicConfigStore:
    """Transactional JSON store using fsync + backup + atomic POSIX rename."""

    def __init__(self, settings_dir: Path, filename: str = "settings.json") -> None:
        self._dir = settings_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path = self._dir / filename
        self._backup_path = self._dir / f"{filename}.bak"
        self._data: dict[str, Any] = self._load_with_recovery()

    @property
    def data(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    @property
    def data_readonly(self) -> dict[str, Any]:
        """Zero-allocation read-only view for hot loops (must never be mutated by callers)."""
        return self._data

    def _read_json(self, path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            raw = path.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return None
        return None

    def _merge_and_migrate(self, raw: dict[str, Any] | None) -> dict[str, Any]:
        base = default_settings()
        if not raw:
            return base

        base["master_enabled"] = bool(raw.get("master_enabled", True))
        base["blackout"] = bool(raw.get("blackout", False))
        last_sel = raw.get("last_selected_device", "ALL")
        base["last_selected_device"] = str(last_sel) if isinstance(last_sel, str) and last_sel else "ALL"
        raw_conn = raw.get("last_connected_devices", [])
        if isinstance(raw_conn, list):
            base["last_connected_devices"] = [str(x) for x in raw_conn if isinstance(x, str)][:32]

        raw_features = raw.get("features")
        if isinstance(raw_features, dict):
            for key in base["features"]:
                if key in raw_features:
                    base["features"][key] = bool(raw_features[key])

        raw_dl = raw.get("download_effect")
        if isinstance(raw_dl, dict):
            style = raw_dl.get("style", "pulse")
            base["download_effect"]["style"] = style if style in VALID_DOWNLOAD_STYLES else "pulse"
            base["download_effect"]["color_hex"] = sanitize_hex_color(
                raw_dl.get("color_hex"), DEFAULT_DOWNLOAD_COLOR_HEX
            )
            base["download_effect"]["min_brightness"] = sanitize_brightness(
                raw_dl.get("min_brightness"), 0
            )
            base["download_effect"]["max_brightness"] = sanitize_brightness(
                raw_dl.get("max_brightness"), 100
            )
            base["download_effect"]["wave_density"] = sanitize_brightness(
                raw_dl.get("wave_density"), 50
            )
            base["download_effect"]["speed"] = sanitize_speed(
                raw_dl.get("speed"), 50
            )

        raw_tc = raw.get("thermal_colors")
        if isinstance(raw_tc, dict):
            for key, default_hex in DEFAULT_THERMAL_COLORS.items():
                if key in raw_tc:
                    base["thermal_colors"][key] = sanitize_hex_color(raw_tc[key], default_hex)

        raw_interval = raw.get("update_check_interval", "weekly")
        base["update_check_interval"] = (
            raw_interval if raw_interval in ("weekly", "monthly", "auto_dnd", "experimental", "never") else "weekly"
        )
        raw_ucs = raw.get("update_check_state")
        if isinstance(raw_ucs, dict):
            for ts_key in ("last_checked_ts", "localsend_last_checked_ts"):
                try:
                    ts_val = float(raw_ucs.get(ts_key, 0.0))
                    base["update_check_state"][ts_key] = max(0.0, ts_val)
                except (TypeError, ValueError):
                    pass
            for k in ("last_notified_plugin_version", "last_notified_engine_version"):
                v = raw_ucs.get(k, "")
                if isinstance(v, str):
                    base["update_check_state"][k] = v[:64]

        raw_devices = raw.get("devices")
        if isinstance(raw_devices, dict):
            for dev_id, dev_cfg in raw_devices.items():
                if not isinstance(dev_id, str) or not isinstance(dev_cfg, dict):
                    continue
                merged = default_device_config()
                merged["enabled"] = bool(dev_cfg.get("enabled", True))
                merged["steamos_linked"] = bool(dev_cfg.get("steamos_linked", True))
                mode = dev_cfg.get("mode", "rainbow")
                merged["mode"] = mode if mode in VALID_LIGHTING_MODES else "rainbow"
                merged["color_hex"] = sanitize_hex_color(dev_cfg.get("color_hex"), DEFAULT_DOWNLOAD_COLOR_HEX)
                merged["brightness"] = sanitize_brightness(dev_cfg.get("brightness"), 100)
                merged["min_brightness"] = sanitize_brightness(dev_cfg.get("min_brightness"), 0)
                merged["max_brightness"] = sanitize_brightness(dev_cfg.get("max_brightness"), 100)
                merged["wave_density"] = sanitize_brightness(dev_cfg.get("wave_density"), 50)
                merged["saturation"] = sanitize_brightness(dev_cfg.get("saturation"), 100)
                merged["speed"] = sanitize_speed(dev_cfg.get("speed"), 50)
                t_src = dev_cfg.get("thermal_source", "average")
                merged["thermal_source"] = (
                    t_src if t_src in ("average", "cpu", "gpu", "gpu2", "gpu3", "gpu4") else "average"
                )
                native = dev_cfg.get("native_mode_name", "")
                merged["native_mode_name"] = str(native) if isinstance(native, str) else ""
                base["devices"][dev_id] = merged

        base["schema_version"] = SETTINGS_SCHEMA_VERSION
        return base

    def _load_with_recovery(self) -> dict[str, Any]:
        primary = self._read_json(self._path)
        if primary is not None:
            return self._merge_and_migrate(primary)
        backup = self._read_json(self._backup_path)
        if backup is not None:
            recovered = self._merge_and_migrate(backup)
            self._data = recovered
            self.save()
            return recovered
        # If corrupt files existed on disk and neither was readable, self-heal by writing fresh defaults
        fresh = default_settings()
        if self._path.exists() or self._backup_path.exists():
            self._data = fresh
            self.save()
        return fresh

    def save(self) -> None:
        """Persist settings atomically so abrupt power loss cannot corrupt JSON."""
        payload = json.dumps(self._data, indent=2, sort_keys=True) + "\n"

        # Preserve last known good primary as .bak before replacing
        if self._path.is_file() and self._read_json(self._path) is not None:
            self._atomic_write_file(self._backup_path, self._path.read_text(encoding="utf-8"))

        self._atomic_write_file(self._path, payload)

    def _atomic_write_file(self, target: Path, content: str) -> None:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(self._dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, target)
            try:
                dir_fd = os.open(str(self._dir), os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def get_device_config(self, device_id: str) -> dict[str, Any]:
        if device_id not in self._data["devices"]:
            self._data["devices"][device_id] = default_device_config()
            self.save()
        return copy.deepcopy(self._data["devices"][device_id])

    def update_device_config(self, device_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        current = self._data["devices"].get(device_id, default_device_config())
        if "enabled" in patch:
            current["enabled"] = bool(patch["enabled"])
        if "steamos_linked" in patch:
            current["steamos_linked"] = bool(patch["steamos_linked"])
        if "mode" in patch and patch["mode"] in VALID_LIGHTING_MODES:
            current["mode"] = patch["mode"]
        if "color_hex" in patch:
            current["color_hex"] = sanitize_hex_color(patch["color_hex"], current["color_hex"])
        if "brightness" in patch:
            current["brightness"] = sanitize_brightness(patch["brightness"], current.get("brightness", 100))
        if "min_brightness" in patch:
            current["min_brightness"] = sanitize_brightness(patch["min_brightness"], current.get("min_brightness", 0))
        if "max_brightness" in patch:
            current["max_brightness"] = sanitize_brightness(patch["max_brightness"], current.get("max_brightness", 100))
        if "wave_density" in patch:
            current["wave_density"] = sanitize_brightness(patch["wave_density"], current.get("wave_density", 50))
        if "saturation" in patch:
            current["saturation"] = sanitize_brightness(patch["saturation"], current.get("saturation", 100))
        if "speed" in patch:
            current["speed"] = sanitize_speed(patch["speed"], current.get("speed", 50))
        if "thermal_source" in patch and patch["thermal_source"] in ("average", "cpu", "gpu", "gpu2", "gpu3", "gpu4"):
            current["thermal_source"] = patch["thermal_source"]
        if "native_mode_name" in patch and isinstance(patch["native_mode_name"], str):
            current["native_mode_name"] = patch["native_mode_name"][:64]

        self._data["devices"][device_id] = current
        self.save()
        return copy.deepcopy(current)

    def replace_all_settings(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Validate, sanitize, and atomically replace all settings (backing up previous file)."""
        sanitized = self._merge_and_migrate(raw)
        self._data = sanitized
        self.save()
        return self.data

    def update_top_level(self, patch: dict[str, Any]) -> dict[str, Any]:
        if "master_enabled" in patch:
            self._data["master_enabled"] = bool(patch["master_enabled"])
        if "blackout" in patch:
            self._data["blackout"] = bool(patch["blackout"])
        if "last_selected_device" in patch and isinstance(patch["last_selected_device"], str):
            self._data["last_selected_device"] = patch["last_selected_device"][:128]
        if "last_connected_devices" in patch and isinstance(patch["last_connected_devices"], list):
            self._data["last_connected_devices"] = [
                str(x)[:128] for x in patch["last_connected_devices"] if isinstance(x, str)
            ][:32]
        if "features" in patch and isinstance(patch["features"], dict):
            for key in self._data["features"]:
                if key in patch["features"]:
                    self._data["features"][key] = bool(patch["features"][key])
        if "download_effect" in patch and isinstance(patch["download_effect"], dict):
            dl_patch = patch["download_effect"]
            if "style" in dl_patch and dl_patch["style"] in VALID_DOWNLOAD_STYLES:
                self._data["download_effect"]["style"] = dl_patch["style"]
            if "color_hex" in dl_patch:
                self._data["download_effect"]["color_hex"] = sanitize_hex_color(
                    dl_patch["color_hex"], self._data["download_effect"]["color_hex"]
                )
            if "min_brightness" in dl_patch:
                self._data["download_effect"]["min_brightness"] = sanitize_brightness(
                    dl_patch["min_brightness"], self._data["download_effect"].get("min_brightness", 0)
                )
            if "max_brightness" in dl_patch:
                self._data["download_effect"]["max_brightness"] = sanitize_brightness(
                    dl_patch["max_brightness"], self._data["download_effect"].get("max_brightness", 100)
                )
            if "wave_density" in dl_patch:
                self._data["download_effect"]["wave_density"] = sanitize_brightness(
                    dl_patch["wave_density"], self._data["download_effect"].get("wave_density", 50)
                )
            if "speed" in dl_patch:
                self._data["download_effect"]["speed"] = sanitize_speed(
                    dl_patch["speed"], self._data["download_effect"].get("speed", 50)
                )
        if "thermal_colors" in patch and isinstance(patch["thermal_colors"], dict):
            tc_patch = patch["thermal_colors"]
            for key, default_hex in DEFAULT_THERMAL_COLORS.items():
                if key in tc_patch:
                    self._data["thermal_colors"][key] = sanitize_hex_color(
                        tc_patch[key], self._data["thermal_colors"].get(key, default_hex)
                    )
        if "update_check_interval" in patch and patch["update_check_interval"] in ("weekly", "monthly", "auto_dnd", "experimental", "never"):
            self._data["update_check_interval"] = patch["update_check_interval"]
        if "update_check_state" in patch and isinstance(patch["update_check_state"], dict):
            ucs_patch = patch["update_check_state"]
            for ts_key in ("last_checked_ts", "localsend_last_checked_ts"):
                if ts_key in ucs_patch:
                    try:
                        self._data["update_check_state"][ts_key] = max(
                            0.0, float(ucs_patch[ts_key])
                        )
                    except (TypeError, ValueError):
                        pass
            for k in ("last_notified_plugin_version", "last_notified_engine_version"):
                if k in ucs_patch and isinstance(ucs_patch[k], str):
                    self._data["update_check_state"][k] = ucs_patch[k][:64]
        self.save()
        return self.data
