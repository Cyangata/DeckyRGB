"""Clean-room pure-Python asyncio client for the OpenRGB Local SDK TCP Protocol.

MIT-licensed implementation using only Python's standard library (zero compiled C wheels,
zero GPL dependencies). Connects strictly to 127.0.0.1.
"""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass, field

from deckyrgb.constants import OPENRGB_CONNECT_TIMEOUT_S, OPENRGB_HOST, OPENRGB_PORT
from deckyrgb.effects.base import RGB

MAGIC = b"ORGB"
HEADER_STRUCT = struct.Struct("<4sIII")

# OpenRGB SDK Packet IDs
PKT_REQUEST_CONTROLLER_COUNT = 0
PKT_REQUEST_CONTROLLER_DATA = 1
PKT_REQUEST_PROTOCOL_VERSION = 40
PKT_SET_CLIENT_NAME = 50
PKT_DEVICE_LIST_UPDATED = 100
PKT_RGBCONTROLLER_UPDATELEDS = 1050
PKT_RGBCONTROLLER_UPDATEMODE = 1101
PKT_RGBCONTROLLER_SAVEMODE = 1102

MAX_SUPPORTED_PROTOCOL = 4

DEVICE_TYPE_NAMES: dict[int, str] = {
    0: "motherboard",
    1: "ram",
    2: "gpu",
    3: "cooler",
    4: "ledstrip",
    5: "keyboard",
    6: "mouse",
    7: "mousemat",
    8: "headset",
    9: "headset_stand",
    10: "gamepad",
    11: "light",
    12: "speaker",
    13: "virtual",
    14: "storage",
    15: "case",
    16: "microphone",
    17: "accessory",
    18: "keypad",
}


@dataclass
class OpenRGBMode:
    index: int
    name: str
    value: int
    flags: int
    speed_min: int = 0
    speed_max: int = 0
    brightness_min: int = 0
    brightness_max: int = 0
    colors_min: int = 0
    colors_max: int = 0
    speed: int = 0
    brightness: int = 0
    direction: int = 0
    color_mode: int = 0
    colors: list[RGB] = field(default_factory=list)


@dataclass
class OpenRGBDevice:
    index: int
    device_type: str
    name: str
    vendor: str
    description: str
    version: str
    serial: str
    location: str
    active_mode: int
    modes: list[OpenRGBMode]
    led_count: int

    def find_per_led_mode_index(self) -> int | None:
        """Find the best addressable per-LED mode ('Direct' preferred, else any mode with PER_LED_COLOR flag)."""
        direct_idx = self.find_mode_index(("direct",))
        if direct_idx is not None:
            return direct_idx
        for preferred in ("custom", "led strip", "per-led", "static"):
            for mode in self.modes:
                if preferred in mode.name.strip().lower() and bool(mode.flags & (1 << 5)):
                    return mode.index
        for mode in self.modes:
            if bool(mode.flags & (1 << 5)):
                return mode.index
        return None

    def find_mode_index(self, candidates: tuple[str, ...]) -> int | None:
        lower_candidates = tuple(c.lower() for c in candidates)
        for target in lower_candidates:
            for mode in self.modes:
                if mode.name.strip().lower() == target:
                    return mode.index
        for target in lower_candidates:
            for mode in self.modes:
                if target in mode.name.strip().lower():
                    return mode.index
        return None


class _BinaryReader:
    """Safe bounds-checked binary buffer reader."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def read_u16(self) -> int:
        val = struct.unpack_from("<H", self._data, self._pos)[0]
        self._pos += 2
        return int(val)

    def read_u32(self) -> int:
        val = struct.unpack_from("<I", self._data, self._pos)[0]
        self._pos += 4
        return int(val)

    def read_i32(self) -> int:
        val = struct.unpack_from("<i", self._data, self._pos)[0]
        self._pos += 4
        return int(val)

    def read_string(self) -> str:
        length = self.read_u16()
        raw = self._data[self._pos : self._pos + length]
        self._pos += length
        return raw.rstrip(b"\x00").decode("utf-8", errors="replace")

    def read_color(self) -> RGB:
        r, g, b, _ = struct.unpack_from("<BBBB", self._data, self._pos)
        self._pos += 4
        return (int(r), int(g), int(b))


class OpenRGBSDKClient:
    """Async TCP client for OpenRGB's local loopback SDK server."""

    def __init__(
        self,
        host: str = OPENRGB_HOST,
        port: int = OPENRGB_PORT,
        client_name: str = "DeckyRGB",
    ) -> None:
        self._host = host
        self._port = port
        self._client_name = client_name
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()
        self.protocol_version: int = 0
        self.connected: bool = False

    async def connect(self) -> bool:
        async with self._lock:
            await self._close_unlocked()
            try:
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(self._host, self._port),
                    timeout=OPENRGB_CONNECT_TIMEOUT_S,
                )
            except Exception:
                self.connected = False
                return False

            try:
                # Negotiate protocol version safely (supports OpenRGB 0.7 -> 1.0+)
                await self._send_packet_unlocked(
                    0, PKT_REQUEST_PROTOCOL_VERSION, struct.pack("<I", MAX_SUPPORTED_PROTOCOL)
                )
                _, pkt_id, payload = await self._recv_packet_unlocked()
                if pkt_id == PKT_REQUEST_PROTOCOL_VERSION and len(payload) >= 4:
                    server_ver = struct.unpack("<I", payload[:4])[0]
                    self.protocol_version = min(MAX_SUPPORTED_PROTOCOL, int(server_ver))
                else:
                    self.protocol_version = 0

                name_bytes = self._client_name.encode("utf-8") + b"\x00"
                await self._send_packet_unlocked(0, PKT_SET_CLIENT_NAME, name_bytes)
                self.connected = True
                return True
            except Exception:
                await self._close_unlocked()
                return False

    async def disconnect(self) -> None:
        async with self._lock:
            await self._close_unlocked()

    async def _close_unlocked(self) -> None:
        self.connected = False
        if self._writer is not None:
            try:
                self._writer.close()
                await asyncio.wait_for(self._writer.wait_closed(), timeout=1.0)
            except Exception:
                pass
        self._reader = None
        self._writer = None

    async def _send_packet_unlocked(self, device_idx: int, pkt_id: int, payload: bytes = b"") -> None:
        if self._writer is None:
            raise ConnectionError("OpenRGB SDK not connected")
        header = HEADER_STRUCT.pack(MAGIC, device_idx, pkt_id, len(payload))
        self._writer.write(header + payload)
        await asyncio.wait_for(self._writer.drain(), timeout=OPENRGB_CONNECT_TIMEOUT_S)

    async def _recv_packet_unlocked(self) -> tuple[int, int, bytes]:
        if self._reader is None:
            raise ConnectionError("OpenRGB SDK not connected")
        while True:
            hdr = await asyncio.wait_for(
                self._reader.readexactly(HEADER_STRUCT.size),
                timeout=OPENRGB_CONNECT_TIMEOUT_S,
            )
            magic, dev_idx, pkt_id, size = HEADER_STRUCT.unpack(hdr)
            if magic != MAGIC:
                raise ConnectionError("Invalid OpenRGB packet magic")
            if size > 16 * 1024 * 1024:
                raise ConnectionError(f"OpenRGB packet size too large: {size}")
            payload = (
                await asyncio.wait_for(self._reader.readexactly(size), timeout=OPENRGB_CONNECT_TIMEOUT_S)
                if size > 0
                else b""
            )
            # Ignore unsolicited device-list-updated notifications while awaiting RPC response
            if pkt_id == PKT_DEVICE_LIST_UPDATED:
                continue
            return (int(dev_idx), int(pkt_id), payload)

    async def get_devices(self) -> list[OpenRGBDevice]:
        async with self._lock:
            if not self.connected:
                raise ConnectionError("Not connected to OpenRGB server")
            await self._send_packet_unlocked(0, PKT_REQUEST_CONTROLLER_COUNT)
            _, _, count_payload = await self._recv_packet_unlocked()
            if len(count_payload) < 4:
                return []
            count = struct.unpack("<I", count_payload[:4])[0]
            devices: list[OpenRGBDevice] = []
            for idx in range(count):
                req_payload = struct.pack("<I", self.protocol_version) if self.protocol_version >= 1 else b""
                await self._send_packet_unlocked(idx, PKT_REQUEST_CONTROLLER_DATA, req_payload)
                _, _, data = await self._recv_packet_unlocked()
                devices.append(self._parse_controller(idx, data))
            return devices

    def _parse_controller(self, idx: int, data: bytes) -> OpenRGBDevice:
        rd = _BinaryReader(data)
        _data_size = rd.read_u32()
        dev_type_id = rd.read_i32()
        name = rd.read_string()
        vendor = rd.read_string() if self.protocol_version >= 1 else ""
        description = rd.read_string()
        version = rd.read_string()
        serial = rd.read_string()
        location = rd.read_string()

        num_modes = rd.read_u16()
        active_mode = rd.read_i32()
        modes: list[OpenRGBMode] = []
        for mode_idx in range(num_modes):
            m_name = rd.read_string()
            m_value = rd.read_i32()
            m_flags = rd.read_u32()
            speed_min = rd.read_u32()
            speed_max = rd.read_u32()
            brightness_min = rd.read_u32() if self.protocol_version >= 3 else 0
            brightness_max = rd.read_u32() if self.protocol_version >= 3 else 0
            colors_min = rd.read_u32()
            colors_max = rd.read_u32()
            speed = rd.read_u32()
            brightness = rd.read_u32() if self.protocol_version >= 3 else 0
            direction = rd.read_u32()
            color_mode = rd.read_u32()
            num_colors = rd.read_u16()
            m_colors = [rd.read_color() for _ in range(num_colors)]
            modes.append(
                OpenRGBMode(
                    index=mode_idx,
                    name=m_name,
                    value=m_value,
                    flags=m_flags,
                    speed_min=speed_min,
                    speed_max=speed_max,
                    brightness_min=brightness_min,
                    brightness_max=brightness_max,
                    colors_min=colors_min,
                    colors_max=colors_max,
                    speed=speed,
                    brightness=brightness,
                    direction=direction,
                    color_mode=color_mode,
                    colors=m_colors,
                )
            )

        num_zones = rd.read_u16()
        for _ in range(num_zones):
            _z_name = rd.read_string()
            _z_type = rd.read_i32()
            _z_leds_min = rd.read_u32()
            _z_leds_max = rd.read_u32()
            _z_leds_count = rd.read_u32()
            matrix_len = rd.read_u16()
            if matrix_len > 0:
                rd._pos += matrix_len
            if self.protocol_version >= 4:
                num_segments = rd.read_u16()
                for _ in range(num_segments):
                    _seg_name = rd.read_string()
                    _seg_type = rd.read_i32()
                    _seg_start = rd.read_u32()
                    _seg_len = rd.read_u32()

        num_leds = rd.read_u16()
        return OpenRGBDevice(
            index=idx,
            device_type=DEVICE_TYPE_NAMES.get(dev_type_id, "accessory"),
            name=name or f"RGB Device {idx}",
            vendor=vendor,
            description=description,
            version=version,
            serial=serial,
            location=location,
            active_mode=active_mode,
            modes=modes,
            led_count=max(1, num_leds),
        )

    async def set_mode(
        self,
        device: OpenRGBDevice,
        mode_index: int,
        override_color: RGB | None = None,
        force_per_led: bool = False,
    ) -> None:
        if mode_index < 0 or mode_index >= len(device.modes):
            return
        mode = device.modes[mode_index]
        colors = list(mode.colors)
        if override_color is not None and len(colors) > 0:
            colors = [override_color] * len(colors)
        color_mode = 1 if (force_per_led and bool(mode.flags & (1 << 5))) else mode.color_mode
        name_bytes = mode.name.encode("utf-8") + b"\x00"
        body = bytearray()
        body.extend(struct.pack("<i", mode_index))
        body.extend(struct.pack("<H", len(name_bytes)))
        body.extend(name_bytes)
        body.extend(struct.pack("<iIII", mode.value, mode.flags, mode.speed_min, mode.speed_max))
        if self.protocol_version >= 3:
            body.extend(struct.pack("<II", mode.brightness_min, mode.brightness_max))
        body.extend(struct.pack("<III", mode.colors_min, mode.colors_max, mode.speed))
        if self.protocol_version >= 3:
            body.extend(struct.pack("<I", mode.brightness))
        body.extend(struct.pack("<IIH", mode.direction, color_mode, len(colors)))
        for r, g, b in colors:
            body.extend(struct.pack("<BBBB", r, g, b, 0))

        payload = struct.pack("<I", len(body) + 4) + bytes(body)
        async with self._lock:
            if not self.connected:
                return
            await self._send_packet_unlocked(device.index, PKT_RGBCONTROLLER_UPDATEMODE, payload)

    async def blackout_device(self, device: OpenRGBDevice) -> None:
        """Reliably turn off all LEDs on a hardware controller before system suspend."""
        off_idx = device.find_mode_index(("off",))
        direct_idx = device.find_mode_index(("direct", "custom", "static"))
        if direct_idx is not None:
            await self.set_mode(device, direct_idx, override_color=(0, 0, 0))
        await self.update_leds(device.index, [(0, 0, 0)] * max(1, device.led_count))
        if off_idx is not None:
            await self.set_mode(device, off_idx)

    async def update_leds(self, device_index: int, colors: list[RGB]) -> None:
        body = bytearray()
        body.extend(struct.pack("<H", len(colors)))
        for r, g, b in colors:
            body.extend(struct.pack("<BBBB", max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)), 0))
        payload = struct.pack("<I", len(body) + 4) + bytes(body)
        async with self._lock:
            if not self.connected:
                return
            await self._send_packet_unlocked(device_index, PKT_RGBCONTROLLER_UPDATELEDS, payload)
