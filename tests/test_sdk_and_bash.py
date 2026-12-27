"""Tests for pure-Python OpenRGB SDK client and Bash engine security/rollback scripts."""

from __future__ import annotations

import asyncio
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py_modules"))

from deckyrgb.engine.openrgb_sdk import (
    HEADER_STRUCT,
    MAGIC,
    PKT_REQUEST_CONTROLLER_COUNT,
    PKT_REQUEST_CONTROLLER_DATA,
    PKT_REQUEST_PROTOCOL_VERSION,
    PKT_RGBCONTROLLER_UPDATELEDS,
    PKT_SET_CLIENT_NAME,
    OpenRGBSDKClient,
)


def _pack_str(s: str) -> bytes:
    raw = s.encode("utf-8") + b"\x00"
    return struct.pack("<H", len(raw)) + raw


def _build_mock_controller_payload() -> bytes:
    body = bytearray()
    body.extend(struct.pack("<i", 1))  # RAM
    body.extend(_pack_str("Mock Corsair RAM"))
    body.extend(_pack_str("Corsair"))
    body.extend(_pack_str("Mock DIMM"))
    body.extend(_pack_str("1.0"))
    body.extend(_pack_str("SN-1234"))
    body.extend(_pack_str("I2C: /dev/i2c-0"))
    # 1 mode: Direct (protocol v4: value, flags, speed_min/max, bright_min/max, colors_min/max, speed, bright, dir, color_mode, num_colors)
    body.extend(struct.pack("<Hi", 1, 0))
    body.extend(_pack_str("Direct"))
    body.extend(struct.pack("<iIIIIIIIIIIIH", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    # 0 zones, 8 LEDs
    body.extend(struct.pack("<HH", 0, 8))
    return struct.pack("<I", len(body) + 4) + bytes(body)


class TestSDKAndBashSecurity(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_handshake_discovery_and_led_update(self) -> None:
        received_updates: list[bytes] = []

        async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                while True:
                    hdr = await reader.readexactly(HEADER_STRUCT.size)
                    magic, dev_idx, pkt_id, size = HEADER_STRUCT.unpack(hdr)
                    payload = await reader.readexactly(size) if size else b""
                    if pkt_id == PKT_REQUEST_PROTOCOL_VERSION:
                        resp = struct.pack("<I", 4)
                        writer.write(HEADER_STRUCT.pack(MAGIC, 0, PKT_REQUEST_PROTOCOL_VERSION, len(resp)) + resp)
                    elif pkt_id == PKT_SET_CLIENT_NAME:
                        pass
                    elif pkt_id == PKT_REQUEST_CONTROLLER_COUNT:
                        resp = struct.pack("<I", 1)
                        writer.write(HEADER_STRUCT.pack(MAGIC, 0, PKT_REQUEST_CONTROLLER_COUNT, len(resp)) + resp)
                    elif pkt_id == PKT_REQUEST_CONTROLLER_DATA:
                        resp = _build_mock_controller_payload()
                        writer.write(HEADER_STRUCT.pack(MAGIC, dev_idx, PKT_REQUEST_CONTROLLER_DATA, len(resp)) + resp)
                    elif pkt_id == PKT_RGBCONTROLLER_UPDATELEDS:
                        received_updates.append(payload)
                    await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()

        server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = OpenRGBSDKClient(host="127.0.0.1", port=port)
        try:
            self.assertTrue(await client.connect())
            self.assertEqual(client.protocol_version, 4)

            devices = await client.get_devices()
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0].name, "Mock Corsair RAM")
            self.assertEqual(devices[0].device_type, "ram")
            self.assertEqual(devices[0].led_count, 8)

            await client.update_leds(0, [(89, 189, 233)] * 8)
            await asyncio.sleep(0.05)
        finally:
            await client.disconnect()
            server.close()
            await server.wait_closed()

        self.assertEqual(len(received_updates), 1)

    def test_fetch_verify_rejects_untrusted_domain(self) -> None:
        script = ROOT / "defaults" / "scripts" / "fetch_verify.sh"
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                ["bash", str(script), "https://evil.example.com/malware.AppImage", f"{tmp}/out.bin"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 4)
            self.assertIn("allowlist", proc.stderr.lower())

    def test_engine_ctl_atomic_activate_and_rollback(self) -> None:
        script = ROOT / "defaults" / "scripts" / "engine_ctl.sh"
        with tempfile.TemporaryDirectory() as tmp:
            engines = Path(tmp) / "engines"
            for ver in ("0.8", "0.9"):
                apprun = engines / ver / "squashfs-root" / "AppRun"
                apprun.parent.mkdir(parents=True)
                apprun.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
                apprun.chmod(0o755)

            r1 = subprocess.run(["bash", str(script), "activate", str(engines), "0.8"], check=False)
            self.assertEqual(r1.returncode, 0)
            self.assertEqual((engines / "current").readlink().name, "0.8")

            r2 = subprocess.run(["bash", str(script), "activate", str(engines), "0.9"], check=False)
            self.assertEqual(r2.returncode, 0)
            self.assertEqual((engines / "current").readlink().name, "0.9")
            self.assertEqual((engines / "previous").readlink().name, "0.8")

            r3 = subprocess.run(["bash", str(script), "rollback", str(engines)], check=False)
            self.assertEqual(r3.returncode, 0)
            self.assertEqual((engines / "current").readlink().name, "0.8")


if __name__ == "__main__":
    unittest.main()
