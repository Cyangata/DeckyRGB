"""Persistent hardware fingerprinting for RGB devices across USB/I2C re-enumeration."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from deckyrgb.engine.openrgb_sdk import OpenRGBDevice


@dataclass
class RegisteredDevice:
    device_id: str
    sdk_device: OpenRGBDevice

    @property
    def led_count(self) -> int:
        return self.sdk_device.led_count

    @property
    def is_single_led(self) -> bool:
        return self.sdk_device.led_count <= 1

    def to_public_dict(self) -> dict[str, object]:
        return {
            "id": self.device_id,
            "name": self.sdk_device.name,
            "vendor": self.sdk_device.vendor,
            "type": self.sdk_device.device_type,
            "led_count": self.sdk_device.led_count,
            "is_single_led": self.is_single_led,
            "modes": [m.name for m in self.sdk_device.modes],
        }


def compute_device_fingerprint(device: OpenRGBDevice, occurrence: int = 0) -> str:
    """Compute a stable, URL/JSON-safe persistent ID for a hardware device."""
    identity_anchor = device.serial.strip() or device.location.strip() or f"slot-{occurrence}"
    raw = f"{device.device_type}|{device.name.strip()}|{identity_anchor}|{device.led_count}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"{device.device_type}_{digest}"


class DeviceRegistry:
    """Maintains the live mapping between persistent IDs and OpenRGB SDK indices."""

    def __init__(self) -> None:
        self._devices: dict[str, RegisteredDevice] = {}

    def refresh(self, sdk_devices: list[OpenRGBDevice]) -> list[RegisteredDevice]:
        seen_keys: dict[str, int] = {}
        updated: dict[str, RegisteredDevice] = {}
        for dev in sdk_devices:
            base_key = f"{dev.device_type}|{dev.name.strip()}|{dev.serial.strip()}|{dev.location.strip()}"
            occurrence = seen_keys.get(base_key, 0)
            seen_keys[base_key] = occurrence + 1
            dev_id = compute_device_fingerprint(dev, occurrence)
            updated[dev_id] = RegisteredDevice(device_id=dev_id, sdk_device=dev)
        self._devices = updated
        return list(self._devices.values())

    def all(self) -> list[RegisteredDevice]:
        return list(self._devices.values())

    def get(self, device_id: str) -> RegisteredDevice | None:
        return self._devices.get(device_id)
