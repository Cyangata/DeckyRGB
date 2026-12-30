"""Pure-Python Linux /sys/class/leds multicolor & Valve Steam Machine (leds-valve) RGB backend.

Provides zero-dependency native RGB control for:
- Valve Steam Machine 17-LED addressable front bar (`leds-valve`)
- ASUS ROG Ally / Ally X / Xbox Ally / Xbox Ally X (`leds-multicolor` / `asus::*`)
- Lenovo Legion Go / Go S / Go 2 (`leds-multicolor` / `legion*` / `joystick_rings`)
- MSI Claw / Claw 7 AI+ / Claw 8 AI+ (`leds-multicolor` / `hid-msi` / `joystick_rings`)

Security: validates paths strictly within sysfs, never uses shell=True, clamps all values.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

from deckyrgb.effects.base import RGB

_LED_INDEX_RE = re.compile(r"(\d+)$")

_KNOWN_RGB_LED_KEYWORDS = (
    "joystick_rings",
    "joystick",
    "left_stick",
    "right_stick",
    "stick_left",
    "stick_right",
    "lstick",
    "rstick",
    "rgb:kbd_backlight",
    "rgb:ring",
    "rgb:bar",
    "rgb:status",
    "valve",
    "steammachine",
    "steam_machine",
    "legion",
    "ally",
    "claw",
    "asus::kbd_backlight",
)

_IGNORED_LED_SUBSTRINGS = (
    "capslock",
    "numlock",
    "scrolllock",
    "compose",
    "kana",
    "micmute",
    "mute",
    "power",
    "charge",
    "charging",
    "battery",
    "phy",
    "rfkill",
    "wlan",
    "disk",
)


@dataclass
class SysfsLedDevice:
    device_id: str
    name: str
    device_type: str  # "ledstrip" | "gamepad" | "keyboard" | "light"
    vendor: str
    led_paths: list[Path]
    kind: str  # "multicolor" | "valve_strip"
    channel_orders: list[tuple[int, int, int]]  # (r_idx, g_idx, b_idx) per led_path
    max_brightnesses: list[int]

    @property
    def led_count(self) -> int:
        return max(1, len(self.led_paths))

    @property
    def is_single_led(self) -> bool:
        return self.led_count <= 1

    def to_public_dict(self) -> dict[str, object]:
        return {
            "id": self.device_id,
            "name": self.name,
            "vendor": self.vendor,
            "type": self.device_type,
            "led_count": self.led_count,
            "is_single_led": self.is_single_led,
            "modes": ["Direct", "Static", "Rainbow", "Off"],
            "backend": "sysfs",
        }


def _safe_write_sysfs(path: Path, value: str, allowed_root: Path) -> bool:
    try:
        resolved = path.resolve()
        root_resolved = allowed_root.resolve()
        # Allow symlinks inside /sys/class/leds pointing to /sys/devices/... (standard Linux sysfs)
        res_str = str(resolved)
        if not (res_str.startswith(str(root_resolved)) or res_str.startswith("/sys/devices/")):
            return False
        flags = os.O_WRONLY | os.O_TRUNC | getattr(os, "O_CLOEXEC", 0)
        fd = os.open(str(resolved), flags)
        try:
            os.write(fd, value.encode("ascii"))
        finally:
            os.close(fd)
        return True
    except OSError:
        return False


def _parse_channel_order(multi_index_path: Path) -> tuple[int, int, int] | None:
    if not multi_index_path.is_file():
        return None
    try:
        tokens = multi_index_path.read_text(encoding="utf-8", errors="ignore").strip().lower().split()
    except OSError:
        return None
    if "red" in tokens and "green" in tokens and "blue" in tokens:
        return (tokens.index("red"), tokens.index("green"), tokens.index("blue"))
    return None


def _read_max_brightness(led_dir: Path) -> int:
    mb_path = led_dir / "max_brightness"
    if mb_path.is_file():
        try:
            val = int(mb_path.read_text(encoding="utf-8").strip())
            if val > 0:
                return val
        except Exception:
            pass
    return 255


def _handheld_brand(node_name: str, platform_category: str) -> tuple[str, str, str]:
    """Return (brand_prefix, console_device_type, vendor) for known handheld platforms."""
    low = node_name.lower()
    if platform_category == "rog_ally" or "asus" in low or "ally" in low:
        return ("ROG Ally", "rog_ally", "ASUS")
    if platform_category == "legion_go" or "legion" in low:
        return ("Legion Go", "legion_go", "Lenovo")
    if platform_category == "msi_claw" or "msi" in low or "claw" in low:
        return ("MSI Claw", "msi_claw", "MSI")
    return ("Handheld", "gamepad", "Linux")


def _friendly_name_and_type(node_name: str, platform_category: str) -> tuple[str, str, str]:
    low = node_name.lower()
    if "valve" in low or "steammachine" in low or "steam_machine" in low:
        return ("Steam Machine LED Bar", "steam_machine", "Valve")

    brand, console_type, vendor = _handheld_brand(node_name, platform_category)
    is_left = any(tok in low for tok in ("left_stick", "stick_left", "lstick", ":left", "_left", "-left"))
    is_right = any(tok in low for tok in ("right_stick", "stick_right", "rstick", ":right", "_right", "-right"))

    if is_left and not is_right:
        return (f"{brand} — Left Stick", "stick_left", vendor)
    if is_right and not is_left:
        return (f"{brand} — Right Stick", "stick_right", vendor)

    if "joystick" in low or "ring" in low or "stick" in low or platform_category in ("rog_ally", "legion_go", "msi_claw"):
        return (f"{brand} Thumbstick RGB", console_type, vendor)
    if "kbd" in low:
        return ("Integrated RGB Lighting", "keyboard", "System")
    cleaned = node_name.replace("::", " ").replace(":", " ").replace("_", " ").strip().title()
    return (cleaned or "System RGB LED", "light", "Linux")


class SysfsLedBackend:
    """Discovers and controls Linux sysfs multicolor and Steam Machine `leds-valve` RGB hardware."""

    def __init__(
        self,
        logger: logging.Logger,
        leds_root: Path = Path("/sys/class/leds"),
    ) -> None:
        self._logger = logger
        self._root = leds_root
        self._devices: dict[str, SysfsLedDevice] = {}

    def discover(self, platform_category: str = "generic") -> list[SysfsLedDevice]:
        found: dict[str, SysfsLedDevice] = {}
        if not self._root.is_dir():
            self._devices = found
            return []

        try:
            entries = sorted(self._root.iterdir(), key=lambda p: p.name)
        except OSError:
            self._devices = found
            return []

        # Group multi-LED Valve Steam Machine strip entries (e.g., valve:rgb:led0..led16) into one strip device
        valve_entries: list[tuple[int, Path, tuple[int, int, int], int]] = []
        standalone_entries: list[tuple[Path, tuple[int, int, int], int]] = []

        for entry in entries:
            if not entry.is_dir():
                continue
            low = entry.name.lower()
            if any(ignored in low for ignored in _IGNORED_LED_SUBSTRINGS):
                continue

            multi_intensity = entry / "multi_intensity"
            multi_index = entry / "multi_index"
            if not (multi_intensity.is_file() and multi_index.is_file()):
                continue

            order = _parse_channel_order(multi_index)
            if order is None:
                continue

            max_b = _read_max_brightness(entry)

            # Group Valve Steam Machine addressable LEDs together
            if "valve" in low or "steammachine" in low or "steam_machine" in low:
                m = _LED_INDEX_RE.search(low)
                idx = int(m.group(1)) if m else len(valve_entries)
                valve_entries.append((idx, entry, order, max_b))
                continue

            # Accept known handheld/RGB nodes or any explicit `:rgb:` multicolor sysfs node
            if ":rgb" in low or any(kw in low for kw in _KNOWN_RGB_LED_KEYWORDS):
                standalone_entries.append((entry, order, max_b))

        if valve_entries:
            valve_entries.sort(key=lambda item: item[0])
            dev_id = "sysfs_valve_steammachine_bar"
            found[dev_id] = SysfsLedDevice(
                device_id=dev_id,
                name="Steam Machine LED Bar",
                device_type="steam_machine",
                vendor="Valve",
                led_paths=[item[1] for item in valve_entries],
                kind="valve_strip",
                channel_orders=[item[2] for item in valve_entries],
                max_brightnesses=[item[3] for item in valve_entries],
            )

        # Group indexed multi-LED handheld joystick rings (e.g., left0..left1 / right0..right1 or ring0..ring3)
        left_stick_entries: list[tuple[int, Path, tuple[int, int, int], int]] = []
        right_stick_entries: list[tuple[int, Path, tuple[int, int, int], int]] = []
        remaining_standalone: list[tuple[Path, tuple[int, int, int], int]] = []

        for entry, order, max_b in standalone_entries:
            low = entry.name.lower()
            is_left = any(tok in low for tok in ("left_stick", "stick_left", "lstick", ":left", "_left", "-left"))
            is_right = any(tok in low for tok in ("right_stick", "stick_right", "rstick", ":right", "_right", "-right"))
            if is_left and not is_right:
                m = _LED_INDEX_RE.search(low)
                left_stick_entries.append((int(m.group(1)) if m else len(left_stick_entries), entry, order, max_b))
            elif is_right and not is_left:
                m = _LED_INDEX_RE.search(low)
                right_stick_entries.append((int(m.group(1)) if m else len(right_stick_entries), entry, order, max_b))
            else:
                remaining_standalone.append((entry, order, max_b))

        if left_stick_entries:
            left_stick_entries.sort(key=lambda item: item[0])
            brand, _, vendor = _handheld_brand(left_stick_entries[0][1].name, platform_category)
            dev_id = f"sysfs_{platform_category}_stick_left"
            found[dev_id] = SysfsLedDevice(
                device_id=dev_id,
                name=f"{brand} — Left Stick",
                device_type="stick_left",
                vendor=vendor,
                led_paths=[item[1] for item in left_stick_entries],
                kind="multicolor",
                channel_orders=[item[2] for item in left_stick_entries],
                max_brightnesses=[item[3] for item in left_stick_entries],
            )

        if right_stick_entries:
            right_stick_entries.sort(key=lambda item: item[0])
            brand, _, vendor = _handheld_brand(right_stick_entries[0][1].name, platform_category)
            dev_id = f"sysfs_{platform_category}_stick_right"
            found[dev_id] = SysfsLedDevice(
                device_id=dev_id,
                name=f"{brand} — Right Stick",
                device_type="stick_right",
                vendor=vendor,
                led_paths=[item[1] for item in right_stick_entries],
                kind="multicolor",
                channel_orders=[item[2] for item in right_stick_entries],
                max_brightnesses=[item[3] for item in right_stick_entries],
            )

        for entry, order, max_b in remaining_standalone:
            digest = hashlib.sha256(entry.name.encode("utf-8")).hexdigest()[:12]
            dev_id = f"sysfs_{digest}"
            name, dev_type, vendor = _friendly_name_and_type(entry.name, platform_category)
            found[dev_id] = SysfsLedDevice(
                device_id=dev_id,
                name=name,
                device_type=dev_type,
                vendor=vendor,
                led_paths=[entry],
                kind="multicolor",
                channel_orders=[order],
                max_brightnesses=[max_b],
            )

        self._devices = found
        return list(found.values())

    def all(self) -> list[SysfsLedDevice]:
        return list(self._devices.values())

    def get(self, device_id: str) -> SysfsLedDevice | None:
        return self._devices.get(device_id)

    def claim_exclusive_control(self, device: SysfsLedDevice) -> bool:
        """Disable competing kernel LED triggers (e.g., Valve/default trigger) so DeckyRGB has clean control."""
        any_claimed = False
        for led_dir in device.led_paths:
            trigger_path = led_dir / "trigger"
            if trigger_path.is_file():
                if _safe_write_sysfs(trigger_path, "none", self._root):
                    any_claimed = True
        return any_claimed

    def update_leds(self, device: SysfsLedDevice, colors: list[RGB]) -> bool:
        """Write RGB frame to sysfs multicolor/leds-valve nodes."""
        if not colors:
            return False
        ok_all = True
        for idx, led_dir in enumerate(device.led_paths):
            r, g, b = colors[idx] if idx < len(colors) else colors[0]
            r = max(0, min(255, int(r)))
            g = max(0, min(255, int(g)))
            b = max(0, min(255, int(b)))

            r_i, g_i, b_i = device.channel_orders[idx]
            channels = [0, 0, 0]
            channels[r_i] = r
            channels[g_i] = g
            channels[b_i] = b

            max_b = device.max_brightnesses[idx]
            brightness = 0 if (r == 0 and g == 0 and b == 0) else max_b

            w1 = _safe_write_sysfs(
                led_dir / "multi_intensity",
                f"{channels[0]} {channels[1]} {channels[2]}",
                self._root,
            )
            w2 = _safe_write_sysfs(led_dir / "brightness", str(brightness), self._root)
            if not (w1 and w2):
                ok_all = False
        return ok_all

    def blackout_device(self, device: SysfsLedDevice) -> None:
        self.update_leds(device, [(0, 0, 0)] * device.led_count)
