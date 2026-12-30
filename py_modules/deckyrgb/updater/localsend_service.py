"""Hardened Pure-Python LocalSend Protocol v2.2 service for DeckyRGB Config Export & Import.

Security & Reliability Guarantees:
- Zero idle footprint: when mode == "idle", ZERO sockets, ZERO tasks, 0% CPU, minimal RAM.
- Strict mode isolation:
  * Export mode: rejects ALL incoming uploads (HTTP 403); discovers up to 3 nearby LocalSend
    devices via UDP multicast + /register and pushes DeckyRGB-config.json to the chosen peer
    (strictly LAN/private IPv4 only, never public internet IPs).
  * Import mode: rejects downloads (HTTP 403); accepts ONLY a single JSON file <= 128 KiB,
    enforces strict recursive schema allowlist + min_plugin_version >= 1.2.1 + SHA-256
    integrity check, rejecting any unknown/injected keys or tampered data.
- Recursive & crash-safe: failed sends or invalid uploads clear transient state cleanly and
  allow immediate retry; stop() is guaranteed non-blocking and instantaneous.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import secrets
import shutil
import socket
import struct
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from deckyrgb.constants import HEX_COLOR_RE, SAFE_DEVICE_ID_RE

LOCALSEND_MULTICAST_GROUP = "224.0.0.167"
LOCALSEND_DEFAULT_PORT = 53317
LOCALSEND_ALIAS = "DeckyRGB"
LOCALSEND_PROTOCOL_VERSION = "2.1"
MIN_COMPATIBLE_PLUGIN_VERSION = "1.2.1"
MAX_IMPORT_BYTES = 128 * 1024  # 128 KiB hard ceiling for config JSON
MAX_VISIBLE_PEERS = 3
MAX_DEVICES_IN_CONFIG = 64
SESSION_IDLE_TIMEOUT_S = 60.0  # Auto-close after 1 minute of inactivity
PEER_TTL_S = 60.0

_ALLOWED_TOP_KEYS = frozenset({
    "schema_version",
    "master_enabled",
    "blackout",
    "last_selected_device",
    "language",
    "features",
    "download_effect",
    "thermal_colors",
    "update_check_interval",
    "devices",
})
_ALLOWED_FEATURE_KEYS = frozenset({
    "steamos_downloads_enabled",
    "thermal_monitoring_enabled",
    "turn_off_on_suspend",
    "smooth_transitions_enabled",
    "auto_check_updates",
    "backup_beta_enabled",
    "developer_mode",
})
_ALLOWED_DOWNLOAD_EFFECT_KEYS = frozenset({
    "style",
    "color_hex",
    "min_brightness",
    "max_brightness",
    "wave_density",
    "speed",
})
_ALLOWED_DOWNLOAD_STYLES = frozenset({
    "bar",
    "pulse",
    "chase_fade",
    "chase",
    "random_flicker",
    "cyclop",
    "light_thread",
})
_ALLOWED_THERMAL_COLOR_KEYS = frozenset({"cold", "cool", "warm", "hot", "critical"})
_ALLOWED_DEVICE_KEYS = frozenset({
    "enabled",
    "steamos_linked",
    "mode",
    "color_hex",
    "brightness",
    "min_brightness",
    "max_brightness",
    "wave_density",
    "saturation",
    "speed",
    "thermal_source",
    "native_mode_name",
})
_ALLOWED_MODES = frozenset({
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
_ALLOWED_THERMAL_SOURCES = frozenset({"average", "cpu", "gpu", "gpu2", "gpu3", "gpu4"})
_ALLOWED_INTERVALS = frozenset({"weekly", "monthly", "auto_dnd", "experimental", "never"})
_ALLOWED_ENVELOPE_KEYS = frozenset({
    "deckyrgb_export",
    "format_version",
    "min_plugin_version",
    "plugin_version",
    "exported_at",
    "integrity_sha256",
    "settings",
})


def _parse_semver(ver: str) -> tuple[int, ...] | None:
    cleaned = ver.strip().lstrip("v").split("-", 1)[0].split("+", 1)[0]
    parts = cleaned.split(".")
    if not (1 <= len(parts) <= 4):
        return None
    nums: list[int] = []
    for p in parts:
        if not p.isdigit():
            return None
        nums.append(int(p))
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _canonical_settings_sha256(settings: dict[str, Any]) -> str:
    canonical = json.dumps(settings, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _sanitize_export_settings(raw: dict[str, Any]) -> dict[str, Any]:
    """Strip internal runtime metadata so exported files contain ONLY pure user settings."""
    clean: dict[str, Any] = {}
    for k in _ALLOWED_TOP_KEYS:
        if k in raw:
            clean[k] = raw[k]
    return clean


def build_export_bytes(settings: dict[str, Any], plugin_version: str) -> bytes:
    """Serialize current user settings into a strict, integrity-checked DeckyRGB v1.2.1+ envelope."""
    clean_settings = _sanitize_export_settings(settings)
    envelope = {
        "deckyrgb_export": True,
        "format_version": 2,
        "min_plugin_version": MIN_COMPATIBLE_PLUGIN_VERSION,
        "plugin_version": plugin_version,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "integrity_sha256": _canonical_settings_sha256(clean_settings),
        "settings": clean_settings,
    }
    return (json.dumps(envelope, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _check_json_depth(obj: Any, max_depth: int = 6, current: int = 0) -> bool:
    if current > max_depth:
        return False
    if isinstance(obj, dict):
        return all(_check_json_depth(v, max_depth, current + 1) for v in obj.values())
    if isinstance(obj, list):
        return all(_check_json_depth(v, max_depth, current + 1) for v in obj)
    return True


def validate_deckyrgb_config_payload(
    raw_bytes: bytes,
    current_plugin_version: str = "1.2.3",
) -> tuple[bool, dict[str, Any] | None, str]:
    """Zero-trust recursive validator for imported DeckyRGB configuration files.

    Rejects:
    - Any file > 128 KiB, invalid UTF-8/JSON, or deeply nested JSON (>6 levels).
    - Missing DeckyRGB envelope or incompatible min_plugin_version (< 1.2.1 or > current).
    - Tampered integrity_sha256 checksum.
    - ANY unknown/unexpected key at any nesting level (blocks code/data injection).
    - Invalid types, out-of-range numbers, malformed HEX colors, or unsafe device IDs.
    """
    if not raw_bytes:
        return (False, None, "Empty file")
    if len(raw_bytes) > MAX_IMPORT_BYTES:
        return (False, None, "File exceeds 128 KiB limit")
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return (False, None, "Invalid JSON file")

    if not isinstance(parsed, dict) or not _check_json_depth(parsed, max_depth=6):
        return (False, None, "Malformed configuration structure")

    # Strict envelope check (blocks arbitrary JSON files and injected root keys)
    if parsed.get("deckyrgb_export") is not True or not isinstance(parsed.get("settings"), dict):
        return (False, None, "Not a valid DeckyRGB configuration file")
    extra_env = set(parsed.keys()) - _ALLOWED_ENVELOPE_KEYS
    if extra_env:
        return (False, None, "Rejected: unexpected fields in file")

    # Version compatibility guard (>= 1.2.1 and <= current plugin version)
    min_ver_raw = parsed.get("min_plugin_version")
    if not isinstance(min_ver_raw, str):
        return (False, None, "Missing minimum version compatibility field")
    min_ver = _parse_semver(min_ver_raw)
    floor_ver = _parse_semver(MIN_COMPATIBLE_PLUGIN_VERSION)
    cur_ver = _parse_semver(current_plugin_version)
    if min_ver is None or floor_ver is None or cur_ver is None:
        return (False, None, "Invalid version metadata")
    if min_ver < floor_ver:
        return (False, None, "Configuration requires DeckyRGB 1.2.1 or newer")
    if cur_ver < min_ver:
        return (False, None, f"Configuration requires DeckyRGB v{min_ver_raw} or newer")

    settings = parsed["settings"]

    # Integrity SHA-256 verification (catches accidental corruption or tampering)
    declared_sha = parsed.get("integrity_sha256")
    if not isinstance(declared_sha, str) or len(declared_sha) != 64:
        return (False, None, "Missing integrity checksum")
    if declared_sha.lower() != _canonical_settings_sha256(settings).lower():
        return (False, None, "Configuration integrity check failed (file was altered)")

    # Strict top-level key allowlist
    if set(settings.keys()) - _ALLOWED_TOP_KEYS:
        return (False, None, "Rejected: unknown configuration keys")

    if "schema_version" in settings and (
        isinstance(settings["schema_version"], bool) or not isinstance(settings["schema_version"], int)
    ):
        return (False, None, "Invalid schema_version")
    for bkey in ("master_enabled", "blackout"):
        if bkey in settings and not isinstance(settings[bkey], bool):
            return (False, None, f"Invalid boolean for {bkey}")
    if "last_selected_device" in settings:
        val = settings["last_selected_device"]
        if not isinstance(val, str) or (val != "ALL" and not SAFE_DEVICE_ID_RE.match(val)):
            return (False, None, "Invalid last_selected_device")
    if "language" in settings:
        lang = settings["language"]
        if not isinstance(lang, str) or len(lang) > 16:
            return (False, None, "Invalid language")
    if "update_check_interval" in settings and settings["update_check_interval"] not in _ALLOWED_INTERVALS:
        return (False, None, "Invalid update_check_interval")

    if "features" in settings:
        feats = settings["features"]
        if not isinstance(feats, dict) or (set(feats.keys()) - _ALLOWED_FEATURE_KEYS):
            return (False, None, "Invalid features section")
        if any(not isinstance(v, bool) for v in feats.values()):
            return (False, None, "Invalid feature flag type")

    if "download_effect" in settings:
        dl = settings["download_effect"]
        if not isinstance(dl, dict) or (set(dl.keys()) - _ALLOWED_DOWNLOAD_EFFECT_KEYS):
            return (False, None, "Invalid download_effect section")
        if "style" in dl and dl["style"] not in _ALLOWED_DOWNLOAD_STYLES:
            return (False, None, "Invalid download_effect style")
        if "color_hex" in dl and (not isinstance(dl["color_hex"], str) or not HEX_COLOR_RE.match(dl["color_hex"])):
            return (False, None, "Invalid download_effect color")
        if "min_brightness" in dl:
            dmb = dl["min_brightness"]
            if isinstance(dmb, bool) or not isinstance(dmb, (int, float)) or not (0 <= dmb <= 100):
                return (False, None, "Invalid download_effect min_brightness")
        if "max_brightness" in dl:
            dmxb = dl["max_brightness"]
            if isinstance(dmxb, bool) or not isinstance(dmxb, (int, float)) or not (0 <= dmxb <= 100):
                return (False, None, "Invalid download_effect max_brightness")
        if "wave_density" in dl:
            dwd = dl["wave_density"]
            if isinstance(dwd, bool) or not isinstance(dwd, (int, float)) or not (0 <= dwd <= 100):
                return (False, None, "Invalid download_effect wave_density")
        if "speed" in dl:
            dsp = dl["speed"]
            if isinstance(dsp, bool) or not isinstance(dsp, (int, float)) or not (1 <= dsp <= 100):
                return (False, None, "Invalid download_effect speed")

    if "thermal_colors" in settings:
        tc = settings["thermal_colors"]
        if not isinstance(tc, dict) or (set(tc.keys()) - _ALLOWED_THERMAL_COLOR_KEYS):
            return (False, None, "Invalid thermal_colors section")
        if any(not isinstance(v, str) or not HEX_COLOR_RE.match(v) for v in tc.values()):
            return (False, None, "Invalid thermal color HEX")

    if "devices" in settings:
        devs = settings["devices"]
        if not isinstance(devs, dict) or len(devs) > MAX_DEVICES_IN_CONFIG:
            return (False, None, "Invalid devices section")
        for dev_id, dcfg in devs.items():
            if not isinstance(dev_id, str) or not SAFE_DEVICE_ID_RE.match(dev_id):
                return (False, None, "Invalid device identifier")
            if not isinstance(dcfg, dict) or (set(dcfg.keys()) - _ALLOWED_DEVICE_KEYS):
                return (False, None, "Invalid device configuration keys")
            for bk in ("enabled", "steamos_linked"):
                if bk in dcfg and not isinstance(dcfg[bk], bool):
                    return (False, None, f"Invalid boolean for device.{bk}")
            if "mode" in dcfg and dcfg["mode"] not in _ALLOWED_MODES:
                return (False, None, "Invalid device mode")
            if "color_hex" in dcfg and (
                not isinstance(dcfg["color_hex"], str) or not HEX_COLOR_RE.match(dcfg["color_hex"])
            ):
                return (False, None, "Invalid device color_hex")
            if "brightness" in dcfg:
                b = dcfg["brightness"]
                if isinstance(b, bool) or not isinstance(b, (int, float)) or not (0 <= b <= 100):
                    return (False, None, "Invalid device brightness")
            if "min_brightness" in dcfg:
                mb = dcfg["min_brightness"]
                if isinstance(mb, bool) or not isinstance(mb, (int, float)) or not (0 <= mb <= 100):
                    return (False, None, "Invalid device min_brightness")
            if "max_brightness" in dcfg:
                mxb = dcfg["max_brightness"]
                if isinstance(mxb, bool) or not isinstance(mxb, (int, float)) or not (0 <= mxb <= 100):
                    return (False, None, "Invalid device max_brightness")
            if "wave_density" in dcfg:
                wd = dcfg["wave_density"]
                if isinstance(wd, bool) or not isinstance(wd, (int, float)) or not (0 <= wd <= 100):
                    return (False, None, "Invalid device wave_density")
            if "saturation" in dcfg:
                sat = dcfg["saturation"]
                if isinstance(sat, bool) or not isinstance(sat, (int, float)) or not (0 <= sat <= 100):
                    return (False, None, "Invalid device saturation")
            if "speed" in dcfg:
                sp = dcfg["speed"]
                if isinstance(sp, bool) or not isinstance(sp, (int, float)) or not (1 <= sp <= 100):
                    return (False, None, "Invalid device speed")
            if "thermal_source" in dcfg and dcfg["thermal_source"] not in _ALLOWED_THERMAL_SOURCES:
                return (False, None, "Invalid thermal_source")
            if "native_mode_name" in dcfg:
                nm = dcfg["native_mode_name"]
                if not isinstance(nm, str) or len(nm) > 64:
                    return (False, None, "Invalid native_mode_name")

    return (True, settings, "")


def _is_private_lan_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
        return addr.version == 4 and (addr.is_private or addr.is_loopback or addr.is_link_local)
    except ValueError:
        return False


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


@dataclass
class _DiscoveredPeer:
    peer_id: str
    alias: str
    device_model: str
    device_type: str
    ip: str
    port: int
    protocol: str  # "http" | "https"
    last_seen: float


class _MulticastListenerProtocol(asyncio.DatagramProtocol):
    def __init__(self, on_packet: Callable[[bytes, tuple[str, int]], None]) -> None:
        self._on_packet = on_packet

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._on_packet(data, addr)


class LocalSendTransferService:
    """Zero-idle-footprint LocalSend v2.2 server & peer-discovery client."""

    def __init__(
        self,
        logger: logging.Logger,
        plugin_version: str = "1.2.3",
        on_state_change: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._logger = logger
        self._plugin_version = plugin_version
        self._on_state_change = on_state_change
        self._fingerprint = secrets.token_hex(16)

        self._mode: str = "idle"  # "idle" | "export" | "import"
        self._status: str = "idle"  # "idle" | "listening" | "receiving" | "sending" | "exported" | "ready_to_apply" | "error"
        self._progress: int = 0
        self._error: str = ""
        self._port: int = LOCALSEND_DEFAULT_PORT
        self._local_ip: str = "127.0.0.1"

        self._export_bytes: bytes = b""
        self._export_sha256: str = ""
        self._export_session_id: str = ""
        self._export_file_id: str = "deckyrgb-config"
        self._peers: dict[str, _DiscoveredPeer] = {}

        self._import_session_id: str = ""
        self._import_tokens: dict[str, tuple[str, str | None]] = {}
        self._staged_settings: dict[str, Any] | None = None

        self._server: asyncio.AbstractServer | None = None
        self._udp_transport: asyncio.DatagramTransport | None = None
        self._bg_tasks: list[asyncio.Task[None]] = []
        self._last_activity_mono: float = 0.0
        self._mtls_dir: Path | None = None
        self._mtls_cert: Path | None = None
        self._mtls_key: Path | None = None

    async def _ensure_mtls_cert(self) -> tuple[str, str] | None:
        """Generate an ephemeral self-signed client TLS cert/key for LocalSend v2.2 mTLS."""
        if self._mtls_cert and self._mtls_key and self._mtls_cert.is_file() and self._mtls_key.is_file():
            return (str(self._mtls_cert), str(self._mtls_key))
        openssl_bin = shutil.which("openssl")
        if not openssl_bin:
            return None
        tmp_dir = Path(tempfile.mkdtemp(prefix="deckyrgb-ls-mtls-"))
        cert_path = tmp_dir / "client.crt"
        key_path = tmp_dir / "client.key"
        try:
            proc = await asyncio.create_subprocess_exec(
                openssl_bin, "req", "-x509", "-newkey", "rsa:2048",
                "-keyout", str(key_path),
                "-out", str(cert_path),
                "-days", "1", "-nodes",
                "-subj", "/CN=DeckyRGB",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.communicate(), timeout=10.0)
            if proc.returncode == 0 and cert_path.is_file() and key_path.is_file():
                try:
                    os.chmod(key_path, 0o600)
                except OSError:
                    pass
                self._mtls_dir = tmp_dir
                self._mtls_cert = cert_path
                self._mtls_key = key_path
                return (str(cert_path), str(key_path))
        except Exception:
            pass
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return None

    def _cleanup_mtls_cert(self) -> None:
        if self._mtls_dir is not None:
            shutil.rmtree(self._mtls_dir, ignore_errors=True)
            self._mtls_dir = None
        self._mtls_cert = None
        self._mtls_key = None

    def get_state(self) -> dict[str, Any]:
        """Return privacy-safe UI state (NEVER exposes IP addresses, ports, or MACs)."""
        now = time.monotonic()
        active_peers = sorted(
            [p for p in self._peers.values() if (now - p.last_seen) <= PEER_TTL_S],
            key=lambda p: p.last_seen,
            reverse=True,
        )[:MAX_VISIBLE_PEERS]

        return {
            "mode": self._mode,
            "status": self._status,
            "progress": self._progress,
            "has_staged_import": self._staged_settings is not None,
            "peers": [
                {
                    "id": p.peer_id,
                    "alias": p.alias,
                    "device_type": p.device_type,
                }
                for p in active_peers
            ],
            "error": self._error,
        }

    @property
    def bound_port(self) -> int:
        return self._port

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

    async def start_export(self, settings: dict[str, Any], plugin_version: str | None = None) -> dict[str, Any]:
        await self.stop()
        if plugin_version:
            self._plugin_version = plugin_version
        self._mode = "export"
        self._status = "listening"
        self._progress = 0
        self._error = ""
        self._staged_settings = None
        self._peers.clear()
        self._export_bytes = build_export_bytes(settings, self._plugin_version)
        self._export_sha256 = hashlib.sha256(self._export_bytes).hexdigest()
        self._export_session_id = secrets.token_urlsafe(12)
        try:
            await self._start_network()
        except Exception as exc:
            await self.stop()
            self._status = "error"
            self._error = f"LocalSend start failed: {exc}"[:140]
        return self.get_state()

    async def start_import(self) -> dict[str, Any]:
        await self.stop()
        self._mode = "import"
        self._status = "listening"
        self._progress = 0
        self._error = ""
        self._export_bytes = b""
        self._staged_settings = None
        self._peers.clear()
        self._import_session_id = ""
        self._import_tokens.clear()
        try:
            await self._start_network()
        except Exception as exc:
            await self.stop()
            self._status = "error"
            self._error = f"LocalSend start failed: {exc}"[:140]
        return self.get_state()

    def consume_staged_import(self) -> dict[str, Any] | None:
        staged = self._staged_settings
        self._staged_settings = None
        return staged

    async def stop(self) -> dict[str, Any]:
        """Guarantees immediate, non-blocking teardown of all sockets, tasks, and buffers."""
        self._mode = "idle"
        self._status = "idle"
        self._progress = 0
        self._error = ""
        self._import_tokens.clear()
        self._peers.clear()
        self._export_bytes = b""

        current = asyncio.current_task()
        tasks_to_cancel = [t for t in self._bg_tasks if t is not current]
        self._bg_tasks.clear()
        for task in tasks_to_cancel:
            task.cancel()

        try:
            if tasks_to_cancel:
                await asyncio.gather(*tasks_to_cancel, return_exceptions=True)
        finally:
            if self._udp_transport is not None:
                try:
                    self._udp_transport.close()
                except Exception:
                    pass
                self._udp_transport = None

            if self._server is not None:
                try:
                    self._server.close()
                except Exception:
                    pass
                self._server = None

            self._cleanup_mtls_cert()

        return self.get_state()

    async def send_export_to_peer(self, peer_id: str) -> dict[str, Any]:
        """Actively push DeckyRGB-config.json to a discovered LAN LocalSend peer."""
        if self._mode != "export" or not self._export_bytes:
            self._error = "Export session not active"
            return {"ok": False, "error": self._error, "state": self.get_state()}

        peer = self._peers.get(peer_id)
        if peer is None or not _is_private_lan_ip(peer.ip):
            self._error = "Selected device is no longer available"
            return {"ok": False, "error": self._error, "state": self.get_state()}

        curl_bin = shutil.which("curl")
        if not curl_bin:
            self._error = "curl not available"
            return {"ok": False, "error": self._error, "state": self.get_state()}

        self._status = "sending"
        self._progress = 25
        self._error = ""
        self._last_activity_mono = time.monotonic()
        await self._notify_change()

        base_url = f"{peer.protocol}://{peer.ip}:{peer.port}"
        prepare_payload = json.dumps({
            "info": self._device_info(),
            "files": {
                self._export_file_id: {
                    "id": self._export_file_id,
                    "fileName": "DeckyRGB-config.json",
                    "size": len(self._export_bytes),
                    "fileType": "application/json",
                    "sha256": self._export_sha256,
                }
            },
        }).encode("utf-8")

        try:
            tls_args: list[str] = []
            if peer.protocol == "https":
                pair = await self._ensure_mtls_cert()
                if pair is not None:
                    tls_args = ["--cert", pair[0], "--key", pair[1]]

            prep_cmd = [
                curl_bin, "-fsS", "-k", *tls_args, "--connect-timeout", "8", "--max-time", "45",
                "-X", "POST", "-H", "Content-Type: application/json",
                "--data-binary", "@-",
                f"{base_url}/api/localsend/v2/prepare-upload",
            ]
            p1 = await asyncio.create_subprocess_exec(
                *prep_cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out1, err1 = await p1.communicate(prepare_payload)
            if p1.returncode != 0:
                raise RuntimeError(err1.decode("utf-8", errors="ignore").strip() or "Transfer declined or timed out")

            prep_res = json.loads(out1.decode("utf-8", errors="ignore"))
            sid = str(prep_res.get("sessionId") or "")
            token = str((prep_res.get("files") or {}).get(self._export_file_id) or "")
            if not sid or not token:
                raise RuntimeError("Invalid peer upload session response")

            self._progress = 65
            await self._notify_change()

            up_url = (
                f"{base_url}/api/localsend/v2/upload"
                f"?sessionId={sid}&fileId={self._export_file_id}&token={token}"
            )
            up_cmd = [
                curl_bin, "-fsS", "-k", *tls_args, "--connect-timeout", "8", "--max-time", "20",
                "-X", "POST", "-H", "Content-Type: application/octet-stream",
                "--data-binary", "@-",
                up_url,
            ]
            p2 = await asyncio.create_subprocess_exec(
                *up_cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, err2 = await p2.communicate(self._export_bytes)
            if p2.returncode != 0:
                raise RuntimeError(err2.decode("utf-8", errors="ignore").strip() or "Upload failed")

            self._status = "exported"
            self._progress = 100
            self._error = ""
            await self._notify_change()
            # Auto-stop network listeners cleanly after successful export (zero idle footprint)
            await asyncio.sleep(0.2)
            await self.stop()
            self._status = "exported"
            self._progress = 100
            await self._notify_change()
            return {"ok": True, "state": self.get_state()}
        except Exception as exc:
            # Recursive recovery: reset cleanly back to listening so the user can retry immediately
            self._status = "listening"
            self._progress = 0
            self._error = str(exc)[:140]
            await self._notify_change()
            return {"ok": False, "error": self._error, "state": self.get_state()}

    async def _start_network(self) -> None:
        self._local_ip = _detect_local_ip()
        self._last_activity_mono = time.monotonic()
        try:
            self._server = await asyncio.start_server(
                self._handle_client,
                host="0.0.0.0",
                port=LOCALSEND_DEFAULT_PORT,
            )
            self._port = LOCALSEND_DEFAULT_PORT
        except OSError:
            self._server = await asyncio.start_server(
                self._handle_client,
                host="0.0.0.0",
                port=0,
            )
            sock = self._server.sockets[0] if self._server.sockets else None
            self._port = int(sock.getsockname()[1]) if sock else LOCALSEND_DEFAULT_PORT

        await self._start_multicast_listener()
        self._bg_tasks.append(asyncio.create_task(self._multicast_announce_loop(), name="deckyrgb-ls-announce"))
        self._bg_tasks.append(asyncio.create_task(self._idle_timeout_loop(), name="deckyrgb-ls-timeout"))
        if self._mode == "export":
            self._bg_tasks.append(asyncio.create_task(self._lan_subnet_scan_loop(), name="deckyrgb-ls-lanscan"))

    async def _lan_subnet_scan_loop(self) -> None:
        """Active outbound /24 TCP:53317 fallback scan when UDP multicast is blocked by router/firewall."""
        try:
            while self._mode == "export":
                await self._scan_lan_once()
                await asyncio.sleep(12.0)
        except asyncio.CancelledError:
            pass

    async def _scan_lan_once(self) -> None:
        if not self._local_ip or self._local_ip.startswith("127.") or not _is_private_lan_ip(self._local_ip):
            return
        parts = self._local_ip.split(".")
        if len(parts) != 4:
            return
        prefix = ".".join(parts[:3])
        self_octet = int(parts[3])
        sem = asyncio.Semaphore(48)

        async def _probe_host(octet: int) -> None:
            if self._mode != "export" or octet == self_octet:
                return
            target_ip = f"{prefix}.{octet}"
            async with sem:
                try:
                    _, writer = await asyncio.wait_for(
                        asyncio.open_connection(target_ip, LOCALSEND_DEFAULT_PORT),
                        timeout=0.35,
                    )
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except Exception:
                        pass
                except Exception:
                    return
            # Port 53317 is open on this LAN host! Query LocalSend /register (HTTPS first, then HTTP).
            await self._probe_localsend_register(target_ip, LOCALSEND_DEFAULT_PORT)

        await asyncio.gather(*(_probe_host(i) for i in range(1, 255)), return_exceptions=True)

    async def _probe_localsend_register(self, target_ip: str, port: int) -> None:
        if self._mode != "export":
            return
        curl_bin = shutil.which("curl")
        if not curl_bin:
            return
        payload = json.dumps(self._device_info()).encode("utf-8")
        mtls_pair = await self._ensure_mtls_cert()
        for proto in ("https", "http"):
            if self._mode != "export":
                return
            url = f"{proto}://{target_ip}:{port}/api/localsend/v2/register"
            tls_args = ["--cert", mtls_pair[0], "--key", mtls_pair[1]] if (proto == "https" and mtls_pair) else []
            cmd = [
                curl_bin, "-fsS", "-k", *tls_args, "--connect-timeout", "2", "--max-time", "3",
                "-X", "POST", "-H", "Content-Type: application/json",
                "--data-binary", "@-",
                url,
            ]
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                out, _ = await proc.communicate(payload)
                if proc.returncode == 0 and out:
                    info = json.loads(out.decode("utf-8", errors="ignore"))
                    if isinstance(info, dict):
                        info.setdefault("protocol", proto)
                        info.setdefault("port", port)
                        self._record_peer(info, target_ip)
                        return
            except Exception:
                continue

    async def _start_multicast_listener(self) -> None:
        """Listen on UDP multicast 224.0.0.167:53317 pinned to active LAN NIC."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", LOCALSEND_DEFAULT_PORT))
            joined = False
            if self._local_ip and not self._local_ip.startswith("127."):
                try:
                    mreq_nic = struct.pack(
                        "4s4s",
                        socket.inet_aton(LOCALSEND_MULTICAST_GROUP),
                        socket.inet_aton(self._local_ip),
                    )
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq_nic)
                    joined = True
                except OSError:
                    pass
            if not joined:
                mreq = struct.pack("4s4s", socket.inet_aton(LOCALSEND_MULTICAST_GROUP), socket.inet_aton("0.0.0.0"))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            sock.setblocking(False)

            loop = asyncio.get_running_loop()
            transport, _ = await loop.create_datagram_endpoint(
                lambda: _MulticastListenerProtocol(self._on_multicast_datagram),
                sock=sock,
            )
            self._udp_transport = transport
        except OSError as exc:
            self._logger.debug("LocalSend multicast listener unavailable (non-fatal): %s", exc)

    def _send_multicast_packet(self, announce: bool = True) -> None:
        """Send a single LocalSend discovery datagram pinned to active LAN NIC."""
        payload = self._device_info()
        payload["announce"] = announce
        data = json.dumps(payload).encode("utf-8")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, struct.pack("b", 2))
            if self._local_ip and not self._local_ip.startswith("127."):
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self._local_ip))
                except OSError:
                    pass
            sock.sendto(data, (LOCALSEND_MULTICAST_GROUP, LOCALSEND_DEFAULT_PORT))
        except OSError:
            pass
        finally:
            sock.close()

    def _on_multicast_datagram(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._mode == "idle" or len(data) > 4096:
            return
        ip = addr[0]
        if not _is_private_lan_ip(ip):
            return
        try:
            msg = json.loads(data.decode("utf-8", errors="ignore"))
            if not isinstance(msg, dict):
                return
            self._record_peer(msg, ip)
            # Reply immediately to peer announcements so mutual discovery completes cleanly
            fp = str(msg.get("fingerprint") or "").strip()
            if msg.get("announce") is True and fp and fp != self._fingerprint:
                self._send_multicast_packet(announce=False)
        except Exception:
            pass

    def _record_peer(self, info: dict[str, Any], ip: str) -> None:
        fp = str(info.get("fingerprint") or "").strip()
        if not fp or fp == self._fingerprint:
            return
        alias = str(info.get("alias") or "").strip()[:48]
        if not alias or alias == LOCALSEND_ALIAS:
            return
        try:
            port = int(info.get("port") or LOCALSEND_DEFAULT_PORT)
        except (TypeError, ValueError):
            port = LOCALSEND_DEFAULT_PORT
        if not (1 <= port <= 65535):
            return
        proto = str(info.get("protocol") or "https").strip().lower()
        if proto not in ("http", "https"):
            proto = "https"

        is_new = fp not in self._peers
        self._peers[fp] = _DiscoveredPeer(
            peer_id=fp,
            alias=alias,
            device_model=str(info.get("deviceModel") or "")[:32],
            device_type=str(info.get("deviceType") or "desktop")[:16],
            ip=ip,
            port=port,
            protocol=proto,
            last_seen=time.monotonic(),
        )
        if is_new and self._mode == "export":
            self._last_activity_mono = time.monotonic()
            asyncio.create_task(self._notify_change())

    async def _idle_timeout_loop(self) -> None:
        try:
            while self._mode != "idle":
                await asyncio.sleep(5.0)
                if (time.monotonic() - self._last_activity_mono) >= SESSION_IDLE_TIMEOUT_S:
                    await self.stop()
                    await self._notify_change()
                    return
        except asyncio.CancelledError:
            pass

    async def _multicast_announce_loop(self) -> None:
        try:
            while self._mode != "idle":
                self._send_multicast_packet(announce=True)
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
            peer_addr = writer.get_extra_info("peername")
            remote_ip = str(peer_addr[0]) if isinstance(peer_addr, tuple) and peer_addr else ""
            if remote_ip and not _is_private_lan_ip(remote_ip):
                await self._send_http(writer, 403, "Forbidden")
                return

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

            if headers.get("expect", "").lower() == "100-continue":
                writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
                await writer.drain()

            max_body_bytes = MAX_IMPORT_BYTES + 8192
            transfer_encoding = headers.get("transfer-encoding", "").lower()
            if "chunked" in transfer_encoding:
                chunks: list[bytes] = []
                total_len = 0
                while True:
                    size_line = await asyncio.wait_for(reader.readline(), timeout=15.0)
                    if not size_line:
                        break
                    size_token = size_line.decode("iso-8859-1", errors="ignore").strip().split(";", 1)[0].strip()
                    if not size_token:
                        continue
                    try:
                        chunk_size = int(size_token, 16)
                    except ValueError:
                        await self._send_http(writer, 400, "Bad Request")
                        return
                    if chunk_size == 0:
                        # Consume trailing headers / final CRLF
                        while True:
                            trailer = await asyncio.wait_for(reader.readline(), timeout=5.0)
                            if not trailer or trailer in (b"\r\n", b"\n"):
                                break
                        break
                    total_len += chunk_size
                    if total_len > max_body_bytes:
                        await self._send_http(writer, 413, "Payload Too Large")
                        return
                    chunk_data = await asyncio.wait_for(reader.readexactly(chunk_size), timeout=15.0)
                    chunks.append(chunk_data)
                    # Consume chunk-terminating CRLF
                    await asyncio.wait_for(reader.readline(), timeout=5.0)
                body = b"".join(chunks)
            elif "content-length" in headers:
                try:
                    content_length = int(headers.get("content-length", "0") or "0")
                except ValueError:
                    await self._send_http(writer, 400, "Bad Request")
                    return
                if content_length < 0 or content_length > max_body_bytes:
                    await self._send_http(writer, 413, "Payload Too Large")
                    return
                body = (
                    await asyncio.wait_for(reader.readexactly(content_length), timeout=15.0)
                    if content_length > 0
                    else b""
                )
            elif method in ("POST", "PUT"):
                raw_rest = await asyncio.wait_for(reader.read(max_body_bytes + 1), timeout=10.0)
                if len(raw_rest) > max_body_bytes:
                    await self._send_http(writer, 413, "Payload Too Large")
                    return
                body = raw_rest
            else:
                body = b""

            parsed_url = urlparse(raw_target)
            path = parsed_url.path.rstrip("/") or "/"
            query = parse_qs(parsed_url.query)

            # 1. Discovery endpoints (register & info)
            if path == "/api/localsend/v2/register":
                if body:
                    try:
                        peer_info = json.loads(body.decode("utf-8", errors="ignore"))
                        if isinstance(peer_info, dict) and remote_ip:
                            self._record_peer(peer_info, remote_ip)
                    except Exception:
                        pass
                resp = json.dumps(self._device_info()).encode("utf-8")
                await self._send_http(writer, 200, "OK", resp)
                return

            if path == "/api/localsend/v2/info":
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
                self._status = "exported"
                self._progress = 100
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
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Incoming files disabled"}')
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
                    self._error = "Only DeckyRGB .json files (<=128 KiB) are accepted"
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Only DeckyRGB .json files <=128KiB accepted"}')
                    await self._notify_change()
                    return

                self._import_session_id = secrets.token_urlsafe(12)
                token = secrets.token_urlsafe(16)
                expected_sha = str(meta.get("sha256") or "").strip().lower() or None
                self._import_tokens = {str(file_id): (token, expected_sha)}
                self._status = "receiving"
                self._progress = 30
                self._error = ""
                self._last_activity_mono = time.monotonic()
                await self._notify_change()
                resp_obj = {"sessionId": self._import_session_id, "files": {str(file_id): token}}
                await self._send_http(writer, 200, "OK", json.dumps(resp_obj).encode("utf-8"))
                return

            if path == "/api/localsend/v2/upload":
                if self._mode != "import":
                    await self._send_http(writer, 403, "Forbidden", b'{"error":"Incoming files disabled"}')
                    return
                sid = (query.get("sessionId") or [""])[0]
                fid = (query.get("fileId") or [""])[0]
                tok = (query.get("token") or [""])[0]
                expected = self._import_tokens.get(fid)
                if not expected or sid != self._import_session_id or tok != expected[0]:
                    await self._send_http(writer, 403, "Forbidden")
                    return
                if expected[1] and hashlib.sha256(body).hexdigest().lower() != expected[1]:
                    self._import_tokens.clear()
                    self._status = "listening"
                    self._progress = 0
                    self._error = "Checksum mismatch — try sending again"
                    await self._send_http(writer, 422, "Unprocessable Entity", b'{"error":"SHA256 mismatch"}')
                    await self._notify_change()
                    return

                valid, settings_dict, err_msg = validate_deckyrgb_config_payload(body, self._plugin_version)
                if not valid or settings_dict is None:
                    # Recursive recovery: wipe rejected data and stay ready for a valid file
                    self._import_tokens.clear()
                    self._staged_settings = None
                    self._status = "listening"
                    self._progress = 0
                    self._error = err_msg
                    await self._send_http(writer, 422, "Unprocessable Entity", json.dumps({"error": err_msg}).encode("utf-8"))
                    await self._notify_change()
                    return

                self._staged_settings = settings_dict
                self._status = "ready_to_apply"
                self._progress = 100
                self._error = ""
                self._last_activity_mono = time.monotonic()
                self._import_tokens.clear()
                await self._send_http(writer, 200, "OK", b"")
                await self._notify_change()
                return

            if path == "/api/localsend/v2/cancel":
                self._import_tokens.clear()
                self._progress = 0
                await self._send_http(writer, 200, "OK", b"")
                await self._notify_change()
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
