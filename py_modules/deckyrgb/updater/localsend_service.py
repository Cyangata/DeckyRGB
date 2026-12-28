"""Pure-Python LocalSend Protocol v2.2 service for DeckyRGB config Export & Import.

Interoperates directly with the official LocalSend app (Android, iOS, Windows, macOS, Linux)
over LAN using UDP multicast discovery (224.0.0.167:53317) and HTTP REST (/api/localsend/v2/*),
with zero GUI dependencies and strict mode isolation:
- Export mode: rejects ALL incoming uploads (HTTP 403); only serves DeckyRGB-config.json.
- Import mode: rejects downloads (HTTP 403); accepts ONLY a single validated DeckyRGB JSON
  file (<= 256 KiB), stages it safely, and awaits explicit user "Apply" confirmation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import socket
import struct
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

LOCALSEND_MULTICAST_GROUP = "224.0.0.167"
LOCALSEND_DEFAULT_PORT = 53317
LOCALSEND_ALIAS = "DeckyRGB"
LOCALSEND_PROTOCOL_VERSION = "2.1"
MAX_IMPORT_BYTES = 256 * 1024  # 256 KiB hard ceiling for config JSON
SESSION_IDLE_TIMEOUT_S = 300.0  # Auto-close server after 5 minutes


def validate_deckyrgb_config_payload(raw_bytes: bytes) -> tuple[bool, dict[str, Any] | None, str]:
    """Strictly validate that uploaded bytes represent a genuine DeckyRGB configuration JSON."""
    if not raw_bytes:
        return (False, None, "Empty file")
    if len(raw_bytes) > MAX_IMPORT_BYTES:
        return (False, None, "File exceeds 256 KiB limit")
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return (False, None, "Invalid UTF-8 JSON")

    if not isinstance(parsed, dict):
        return (False, None, "Root JSON must be an object")

    # Format 1: DeckyRGB wrapped export envelope
    if parsed.get("deckyrgb_export") is True and isinstance(parsed.get("settings"), dict):
        settings = parsed["settings"]
    # Format 2: Raw DeckyRGB settings.json
    elif "schema_version" in parsed and (
        isinstance(parsed.get("devices"), dict) or isinstance(parsed.get("features"), dict)
    ):
        settings = parsed
    else:
        return (False, None, "Not a valid DeckyRGB configuration file")

    # Sanity check expected sections
    if not any(k in settings for k in ("devices", "features", "download_effect", "master_enabled")):
        return (False, None, "Missing DeckyRGB settings keys")
    return (True, settings, "")


def build_export_bytes(settings: dict[str, Any], plugin_version: str) -> bytes:
    """Serialize current user settings into a validated DeckyRGB export JSON envelope."""
    envelope = {
        "deckyrgb_export": True,
        "format_version": 1,
        "plugin_version": plugin_version,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "settings": settings,
    }
    return (json.dumps(envelope, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _detect_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return str(ip)
        finally:
            s.close()
    except OSError:
        pass
    return "127.0.0.1"


class LocalSendTransferService:
    """Mode-isolated LocalSend v2.2 server for exporting or importing DeckyRGB settings."""

    def __init__(
        self,
        logger: logging.Logger,
        on_state_change: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._logger = logger
        self._on_state_change = on_state_change
        self._fingerprint = secrets.token_hex(16)
        self._mode: str = "idle"  # "idle" | "export" | "import"
        self._status: str = "idle"  # "idle" | "listening" | "ready_to_apply" | "exported" | "error"
        self._error: str = ""
        self._port: int = LOCALSEND_DEFAULT_PORT
        self._local_ip: str = "127.0.0.1"

        self._export_bytes: bytes = b""
        self._export_sha256: str = ""
        self._export_session_id: str = ""
        self._export_file_id: str = "deckyrgb-config"
        self._export_downloads: int = 0

        self._import_session_id: str = ""
        self._import_tokens: dict[str, tuple[str, str | None]] = {}  # fileId -> (token, expected_sha256)
        self._staged_settings: dict[str, Any] | None = None
        self._staged_filename: str = ""

        self._server: asyncio.AbstractServer | None = None
        self._bg_tasks: list[asyncio.Task[None]] = []
        self._started_mono: float = 0.0

    def get_state(self) -> dict[str, Any]:
        return {
            "mode": self._mode,
            "status": self._status,
            "alias": LOCALSEND_ALIAS,
            "local_ip": self._local_ip,
            "port": self._port,
            "url": f"http://{self._local_ip}:{self._port}" if self._mode != "idle" else "",
            "has_staged_import": self._staged_settings is not None,
            "staged_filename": self._staged_filename,
            "export_downloads": self._export_downloads,
            "error": self._error,
        }

    def _device_info(self) -> dict[str, Any]:
        return {
            "alias": LOCALSEND_ALIAS,
            "version": LOCALSEND_PROTOCOL_VERSION,
            "deviceModel": "SteamOS",
            "deviceType": "headless",
            "fingerprint": self._fingerprint,
            "port": self._port,
            "protocol": "http",
            "download": self._mode == "export",
        }

    async def start_export(self, settings: dict[str, Any], plugin_version: str) -> dict[str, Any]:
        await self.stop()
        self._mode = "export"
        self._status = "listening"
        self._error = ""
        self._staged_settings = None
        self._staged_filename = ""
        self._export_bytes = build_export_bytes(settings, plugin_version)
        self._export_sha256 = hashlib.sha256(self._export_bytes).hexdigest()
        self._export_session_id = secrets.token_urlsafe(12)
        self._export_downloads = 0
        await self._start_server()
        return self.get_state()

    async def start_import(self) -> dict[str, Any]:
        await self.stop()
        self._mode = "import"
        self._status = "listening"
        self._error = ""
        self._export_bytes = b""
        self._staged_settings = None
        self._staged_filename = ""
        self._import_session_id = ""
        self._import_tokens.clear()
        await self._start_server()
        return self.get_state()

    def consume_staged_import(self) -> dict[str, Any] | None:
        staged = self._staged_settings
        self._staged_settings = None
        self._staged_filename = ""
        return staged

    async def stop(self) -> dict[str, Any]:
        for t in list(self._bg_tasks):
            t.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
        self._bg_tasks.clear()

        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=1.5)
            except Exception:
                pass
            self._server = None

        self._mode = "idle"
        self._status = "idle"
        self._error = ""
        self._import_tokens.clear()
        return self.get_state()

    async def _start_server(self) -> None:
        self._local_ip = _detect_local_ip()
        self._started_mono = time.monotonic()
        try:
            self._server = await asyncio.start_server(
                self._handle_client,
                host="0.0.0.0",
                port=LOCALSEND_DEFAULT_PORT,
            )
            self._port = LOCALSEND_DEFAULT_PORT
        except OSError:
            # Fallback to an ephemeral port if 53317 is already in use on this machine
            self._server = await asyncio.start_server(
                self._handle_client,
                host="0.0.0.0",
                port=0,
            )
            sock = self._server.sockets[0] if self._server.sockets else None
            self._port = int(sock.getsockname()[1]) if sock else LOCALSEND_DEFAULT_PORT

        self._bg_tasks.append(asyncio.create_task(self._multicast_announce_loop(), name="deckyrgb-ls-announce"))
        self._bg_tasks.append(asyncio.create_task(self._idle_timeout_loop(), name="deckyrgb-ls-timeout"))
        self._logger.info("LocalSend %s server started on %s:%d as '%s'", self._mode, self._local_ip, self._port, LOCALSEND_ALIAS)

    async def _idle_timeout_loop(self) -> None:
        try:
            while self._mode != "idle":
                await asyncio.sleep(5.0)
                if (time.monotonic() - self._started_mono) >= SESSION_IDLE_TIMEOUT_S:
                    self._logger.info("LocalSend %s session timed out cleanly.", self._mode)
                    await self.stop()
                    await self._notify_change()
                    return
        except asyncio.CancelledError:
            pass

    async def _multicast_announce_loop(self) -> None:
        """Broadcast LocalSend v2.1 UDP multicast announcements so nearby devices discover 'DeckyRGB'."""
        try:
            while self._mode != "idle":
                payload = self._device_info()
                payload["announce"] = True
                data = json.dumps(payload).encode("utf-8")
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, struct.pack("b", 2))
                    sock.sendto(data, (LOCALSEND_MULTICAST_GROUP, LOCALSEND_DEFAULT_PORT))
                except OSError:
                    pass
                finally:
                    sock.close()
                await asyncio.sleep(2.5)
        except asyncio.CancelledError:
            pass

    async def _notify_change(self) -> None:
        if self._on_state_change is not None:
            try:
                await self._on_state_change()
            except Exception:
                pass

    async def _send_http(
        self,
        writer: asyncio.StreamWriter,
        status_code: int,
        reason: str,
        body: bytes = b"",
        content_type: str = "application/json; charset=utf-8",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        headers = [
            f"HTTP/1.1 {status_code} {reason}",
            f"Content-Type: {content_type}",
            f"Content-Length: {len(body)}",
            "Connection: close",
        ]
        if extra_headers:
            for k, v in extra_headers.items():
                headers.append(f"{k}: {v}")
        raw = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + body
        writer.write(raw)
        await writer.drain()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req_line_raw = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if not req_line_raw:
                return
            parts = req_line_raw.decode("iso-8859-1", errors="ignore").strip().split()
            if len(parts) < 2:
                await self._send_http(writer, 400, "Bad Request")
                return
            method, raw_target = parts[0].upper(), parts[1]

            headers: dict[str, str] = {}
            while True:
                hline = await asyncio.wait_for(reader.readline(), timeout=10.0)
                if not hline or hline in (b"\r\n", b"\n"):
                    break
                decoded = hline.decode("iso-8859-1", errors="ignore")
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            content_length = int(headers.get("content-length", "0") or "0")
            if content_length > MAX_IMPORT_BYTES + 8192:
                await self._send_http(writer, 413, "Payload Too Large")
                return
            body = await asyncio.wait_for(reader.readexactly(content_length), timeout=15.0) if content_length > 0 else b""

            parsed_url = urlparse(raw_target)
            path = parsed_url.path.rstrip("/") or "/"
            query = parse_qs(parsed_url.query)

            # 1. Discovery endpoints (register & info)
            if path in ("/api/localsend/v2/register", "/api/localsend/v2/info"):
                resp = json.dumps(self._device_info()).encode("utf-8")
                await self._send_http(writer, 200, "OK", resp)
                return

            # 2. Export-only endpoints (STRICTLY blocked in import mode)
            if path == "/api/localsend/v2/prepare-download":
                if self._mode != "export":
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Export not active"}')
                    return
                resp_obj = {
                    "info": self._device_info(),
                    "sessionId": self._export_session_id,
                    "files": {
                        self._export_file_id: {
                            "id": self._export_file_id,
                            "fileName": "DeckyRGB-config.json",
                            "size": len(self._export_bytes),
                            "fileType": "application/json",
                            "sha256": self._export_sha256,
                        }
                    },
                }
                await self._send_http(writer, 200, "OK", json.dumps(resp_obj).encode("utf-8"))
                return

            if path == "/api/localsend/v2/download" or (method == "GET" and path == "/"):
                if self._mode != "export":
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Export not active"}')
                    return
                self._export_downloads += 1
                self._status = "exported"
                await self._send_http(
                    writer,
                    200,
                    "OK",
                    self._export_bytes,
                    content_type="application/json",
                    extra_headers={"Content-Disposition": 'attachment; filename="DeckyRGB-config.json"'},
                )
                await self._notify_change()
                return

            # 3. Import-only endpoints (STRICTLY blocked in export mode!)
            if path == "/api/localsend/v2/prepare-upload":
                if self._mode != "import":
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Incoming files disabled in export mode"}')
                    return
                if self._staged_settings is not None:
                    await self._send_http(writer, 409, "Conflict", b'{"error":"Import already received"}')
                    return
                try:
                    req_json = json.loads(body.decode("utf-8"))
                except Exception:
                    await self._send_http(writer, 400, "Bad Request")
                    return
                files_map = req_json.get("files")
                if not isinstance(files_map, dict) or len(files_map) != 1:
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Send a single DeckyRGB JSON file"}')
                    return
                file_id, meta = next(iter(files_map.items()))
                if not isinstance(meta, dict):
                    await self._send_http(writer, 400, "Bad Request")
                    return
                fname = str(meta.get("fileName") or "config.json")
                fsize = int(meta.get("size") or 0)
                if not fname.lower().endswith(".json") or fsize <= 0 or fsize > MAX_IMPORT_BYTES:
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Only DeckyRGB .json files <=256KiB accepted"}')
                    return

                self._import_session_id = secrets.token_urlsafe(12)
                token = secrets.token_urlsafe(16)
                expected_sha = str(meta.get("sha256") or "").strip().lower() or None
                self._import_tokens = {str(file_id): (token, expected_sha)}
                self._staged_filename = fname
                resp_obj = {"sessionId": self._import_session_id, "files": {str(file_id): token}}
                await self._send_http(writer, 200, "OK", json.dumps(resp_obj).encode("utf-8"))
                return

            if path == "/api/localsend/v2/upload":
                if self._mode != "import":
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Incoming files disabled in export mode"}')
                    return
                sid = (query.get("sessionId") or [""])[0]
                fid = (query.get("fileId") or [""])[0]
                tok = (query.get("token") or [""])[0]
                expected = self._import_tokens.get(fid)
                if not expected or sid != self._import_session_id or tok != expected[0]:
                    await self._send_http(writer, 403, "Forbidden")
                    return
                if expected[1] and hashlib.sha256(body).hexdigest().lower() != expected[1]:
                    await self._send_http(writer, 422, "Unprocessable Entity", b'{"error":"SHA256 mismatch"}')
                    return

                valid, settings_dict, err_msg = validate_deckyrgb_config_payload(body)
                if not valid or settings_dict is None:
                    self._error = err_msg
                    await self._send_http(writer, 422, "Unprocessable Entity", json.dumps({"error": err_msg}).encode("utf-8"))
                    await self._notify_change()
                    return

                self._staged_settings = settings_dict
                self._status = "ready_to_apply"
                self._error = ""
                self._import_tokens.clear()
                await self._send_http(writer, 200, "OK", b"")
                await self._notify_change()
                return

            if path == "/api/localsend/v2/cancel":
                self._import_tokens.clear()
                await self._send_http(writer, 200, "OK", b"")
                return

            await self._send_http(writer, 404, "Not Found")
        except Exception as exc:
            self._logger.debug("LocalSend request error: %s", exc)
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
