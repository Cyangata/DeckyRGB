"""Secure self-updater for Cyangata/DeckyRGB via official GitHub Releases.

Uses system `curl` (with explicit OS CA-bundle ssl.SSLContext fallback) so Decky's bundled
Python never fails TLS verification on SteamOS or Bazzite.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import ssl
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from deckyrgb.constants import PLUGIN_REPO, PLUGIN_VERSION

_SYSTEM_CA_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
)


def _build_ssl_context() -> ssl.SSLContext:
    for ca_path in _SYSTEM_CA_BUNDLES:
        if Path(ca_path).is_file():
            return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()


def _parse_semver(tag: str) -> tuple[int, int, int, int]:
    cleaned = tag.strip().lstrip("vV")
    parts = cleaned.split(".")
    nums: list[int] = []
    for part in parts[:4]:
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    while len(nums) < 4:
        nums.append(0)
    return (nums[0], nums[1], nums[2], nums[3])


class PluginUpdater:
    """Checks and applies verified GitHub Release .zip updates for Cyangata/DeckyRGB."""

    def __init__(
        self,
        logger: logging.Logger,
        plugin_dir: Path,
        scripts_dir: Path,
        runtime_dir: Path,
    ) -> None:
        self._logger = logger
        self._plugin_dir = plugin_dir
        self._scripts_dir = scripts_dir
        self._staging_dir = runtime_dir / "staging"
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        self._latest_cache: dict[str, Any] | None = None

    async def check_for_updates(self) -> dict[str, Any]:
        api_url = f"https://api.github.com/repos/{PLUGIN_REPO}/releases/latest"
        try:
            data = await self._fetch_release_json(api_url)
        except Exception as exc:
            self._logger.debug("GitHub release check skipped/failed: %s", exc)
            return {
                "ok": False,
                "current_version": PLUGIN_VERSION,
                "latest_version": PLUGIN_VERSION,
                "update_available": False,
                "error": "Could not reach GitHub Releases",
            }

        tag = str(data.get("tag_name", PLUGIN_VERSION))
        latest_ver = tag.lstrip("vV")
        assets = data.get("assets", [])
        zip_asset = next(
            (a for a in assets if isinstance(a, dict) and str(a.get("name", "")).endswith(".zip")),
            None,
        )
        download_url = str(zip_asset.get("browser_download_url", "")) if zip_asset else ""
        digest_raw = str(zip_asset.get("digest", "")) if zip_asset else ""
        expected_sha = digest_raw.split(":", 1)[1] if digest_raw.startswith("sha256:") else "none"

        update_available = _parse_semver(latest_ver) > _parse_semver(PLUGIN_VERSION) and bool(download_url)
        result = {
            "ok": True,
            "current_version": PLUGIN_VERSION,
            "latest_version": latest_ver,
            "update_available": update_available,
            "download_url": download_url,
            "expected_sha256": expected_sha,
            "release_notes": str(data.get("body", ""))[:600],
        }
        self._latest_cache = result
        return result

    async def _fetch_release_json(self, url: str) -> dict[str, Any]:
        if shutil.which("curl"):
            proc = await asyncio.create_subprocess_exec(
                "curl",
                "--proto",
                "=https",
                "--tlsv1.2",
                "--location",
                "--silent",
                "--max-time",
                "12",
                "-w",
                "\n%{http_code}",
                "-H",
                "Accept: application/vnd.github+json",
                "-A",
                f"DeckyRGB/{PLUGIN_VERSION}",
                url,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=15.0)
            if proc.returncode != 0:
                raise RuntimeError(err_b.decode("utf-8", errors="replace").strip() or "curl failed")
            raw_text = out_b.decode("utf-8", errors="replace")
            body_str, _, code_str = raw_text.rpartition("\n")
            http_code = int(code_str.strip()) if code_str.strip().isdigit() else 0
            # HTTP 404 on /releases/latest simply means no release tag has been published yet -> up to date
            if http_code == 404:
                return {"tag_name": PLUGIN_VERSION, "assets": []}
            if http_code < 200 or http_code >= 300:
                raise RuntimeError(f"GitHub API HTTP {http_code}")
            parsed = json.loads(body_str)
            if not isinstance(parsed, dict):
                raise ValueError("Invalid GitHub API response")
            return parsed

        return await asyncio.to_thread(self._fetch_release_json_urllib, url)

    def _fetch_release_json_urllib(self, url: str) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"DeckyRGB/{PLUGIN_VERSION}",
            },
        )
        ctx = _build_ssl_context()
        with urllib.request.urlopen(req, timeout=12, context=ctx) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("Invalid GitHub API response")
            return parsed

    async def apply_update(self) -> dict[str, Any]:
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        info = self._latest_cache or await self.check_for_updates()
        if not info.get("ok") or not info.get("update_available"):
            return {"ok": False, "error": "No plugin update available"}

        url = str(info["download_url"])
        expected_sha = str(info.get("expected_sha256") or "none")
        staged_zip = self._staging_dir / "DeckyRGB-update.zip"
        fetch_script = self._scripts_dir / "fetch_verify.sh"

        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(fetch_script),
            url,
            str(staged_zip),
            expected_sha,
            "zip",
            "52428800",  # 50 MiB cap for plugin zip
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err_b = await asyncio.wait_for(proc.communicate(), timeout=180.0)
        if proc.returncode != 0:
            return {"ok": False, "error": err_b.decode("utf-8", errors="replace").strip() or "Download failed"}

        extract_root = self._staging_dir / "plugin_extract"
        shutil.rmtree(extract_root, ignore_errors=True)
        extract_root.mkdir(parents=True, exist_ok=True)

        try:
            with zipfile.ZipFile(staged_zip, "r") as zf:
                for member in zf.infolist():
                    target_path = (extract_root / member.filename).resolve()
                    if not str(target_path).startswith(str(extract_root.resolve())):
                        return {"ok": False, "error": "Archive rejected (path traversal detected)"}
                zf.extractall(extract_root)

            plugin_root = extract_root / "DeckyRGB"
            if not plugin_root.is_dir():
                plugin_root = extract_root

            required = ("plugin.json", "package.json", "main.py", "dist/index.js")
            for rel in required:
                if not (plugin_root / rel).is_file():
                    return {"ok": False, "error": f"Invalid plugin archive: missing {rel}"}

            for item in plugin_root.iterdir():
                dest = self._plugin_dir / item.name
                if item.is_dir():
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(item, dest)
                else:
                    shutil.copy2(item, dest)

            return {
                "ok": True,
                "version": info["latest_version"],
                "restart_required": True,
            }
        finally:
            shutil.rmtree(extract_root, ignore_errors=True)
            staged_zip.unlink(missing_ok=True)
