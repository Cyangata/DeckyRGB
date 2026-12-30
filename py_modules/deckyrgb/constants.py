"""Immutable constants and defaults for DeckyRGB."""

from __future__ import annotations

import re

PLUGIN_NAME = "DeckyRGB"
PLUGIN_VERSION = "1.2.14-beta"
PLUGIN_REPO = "Cyangata/DeckyRGB"
PLUGIN_LICENSE = "MIT"

# OpenRGB SDK Server (loopback-only for security)
OPENRGB_HOST = "127.0.0.1"
OPENRGB_PORT = 6742
OPENRGB_CONNECT_TIMEOUT_S = 3.0
OPENRGB_HEALTH_TIMEOUT_S = 8.0

# Reactive Download Defaults
DEFAULT_DOWNLOAD_COLOR_HEX = "0005FF"
SINUSOIDAL_HALF_PERIOD_MS = 1986
SINUSOIDAL_FULL_PERIOD_S = (SINUSOIDAL_HALF_PERIOD_MS * 2) / 1000.0  # 3.972 s
GAMMA_CORRECTION = 2.2

# Thermal Curve Defaults (°C)
THERMAL_COLD_WHITE_C = 20.0
THERMAL_COOL_BLUE_C = 45.0
THERMAL_WARM_YELLOW_C = 65.0
THERMAL_HOT_RED_C = 85.0
THERMAL_CRITICAL_BLINK_C = 95.0
THERMAL_ERROR_TOAST_COOLDOWN_S = 60.0
THERMAL_EMA_ALPHA = 0.25
DEFAULT_THERMAL_COLORS: dict[str, str] = {
    "cold": "FFFFFF",
    "cool": "0000FF",
    "warm": "FFD000",
    "hot": "FF0000",
    "critical": "FF0000",
}

# Animation & Polling Intervals
ANIMATION_FPS = 25.0
ANIMATION_FRAME_S = 1.0 / ANIMATION_FPS
THERMAL_POLL_INTERVAL_S = 1.0
DOWNLOAD_FALLBACK_TIMEOUT_S = 3.0
DOWNLOAD_DISK_POLL_S = 1.5
WAKE_STABILIZE_DELAY_S = 3.0
HOTPLUG_DEBOUNCE_S = 2.0
BOOT_EARLY_UPTIME_THRESHOLD_S = 35.0
BOOT_EARLY_SETTLE_DELAY_S = 3.0
RESCAN_FOLLOWUP_DELAYS_S: tuple[float, ...] = (6.0, 15.0)
SLEEP_JUMP_DETECTION_THRESHOLD_S = 4.0
SESSION_READY_RESCAN_COOLDOWN_S = 12.0

# Periodic Update Check Intervals
UPDATE_CHECK_INTERVALS_S: dict[str, float] = {
    "weekly": 7.0 * 86400.0,
    "monthly": 30.0 * 86400.0,
    "auto_dnd": 7.0 * 86400.0,
    "experimental": 7.0 * 86400.0,
    "never": 0.0,
}
UPDATE_CHECK_BOOT_DELAY_S = 25.0
UPDATE_CHECK_RETRY_BACKOFF_S = 3600.0  # Retry in 1h if offline when scheduled check is due

# Engine Storage Retention
MAX_CACHED_ENGINES = 3
WATCHDOG_MAX_CRASHES_BEFORE_ROLLBACK = 3
WATCHDOG_CRASH_WINDOW_S = 30.0

# Strict Validation Patterns
HEX_COLOR_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
SAFE_VERSION_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")
SAFE_DEVICE_ID_RE = re.compile(r"^[a-zA-Z0-9:_-]{1,128}$")

# Basic Color Presets (Pure LED diode primaries + SteamOS Sky Blue)
BASIC_COLORS: tuple[tuple[str, str], ...] = (
    ("white", "FFFFFF"),
    ("sky_blue", "59BDE9"),
    ("blue", "0000FF"),
    ("green", "00FF00"),
    ("yellow", "FFDE21"),
    ("orange", "FF4F00"),
    ("red", "FF0000"),
    ("purple", "7F00FF"),
)

# Settings Schema
SETTINGS_SCHEMA_VERSION = 1
