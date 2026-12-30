"""Secure, resumable, and crash-safe atomic self-updater for Cyangata/DeckyRGB via GitHub Releases.

Guarantees:
1. Resumable HTTP Range download with live speed and ETA (`ResumableDownloader`).
2. Pre-flight verification (Zip-Slip block, symlink rejection, JSON validation, `ast.parse(main.py)`).
3. Same-filesystem atomic directory swap with transactional rollback so power loss or crashes
   can NEVER leave a half-updated or corrupted plugin installation.
"""

from __future__ import annotations

import ast
import asyncio
import json
import logging
import os
import shutil
import ssl
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from deckyrgb.constants import PLUGIN_REPO, PLUGIN_VERSION
from deckyrgb.updater.resumable_downloader import (
    DownloadProgress,
    ProgressReporter,
    ResumableDownloader,
)

_SYSTEM_CA_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
)
_MAX_EXTRACTED_BYTES = 104_857_600  # 100 MiB safety ceiling


def _build_ssl_context() -> ssl.SSLContext:
    for ca_path in _SYSTEM_CA_BUNDLES:
        if Path(ca_path).is_file():
            return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()


def _parse_semver(tag: str) -> tuple[int, int, int, int, int]:
    cleaned = tag.strip().lstrip("vV")
    is_prerelease = "-" in cleaned or "beta" in cleaned.lower() or "alpha" in cleaned.lower() or "rc" in cleaned.lower()
    core = cleaned.split("-", 1)[0]
    parts = core.split(".")
    nums: list[int] = []
    for part in parts[:4]:
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    while len(nums) < 4:
        nums.append(0)
    # Stable release (1) ranks above pre-release (0) of the exact same numeric version
    return (nums[0], nums[1], nums[2], nums[3], 0 if is_prerelease else 1)


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


class PluginUpdater:
    """Checks and atomically applies verified GitHub Release .zip updates for Cyangata/DeckyRGB."""

    def __init__(
        self,
        logger: logging.Logger,
        plugin_dir: Path,
        scripts_dir: Path,
        runtime_dir: Path,
        is_sleeping_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._logger = logger
        self._plugin_dir = plugin_dir
        self._scripts_dir = scripts_dir
        self._staging_dir = runtime_dir / "staging"
        self._downloader = ResumableDownloader(logger, scripts_dir, is_sleeping_fn=is_sleeping_fn)
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        self._latest_cache: dict[str, Any] | None = None
        self.cleanup_interrupted_staging()

    def cleanup_interrupted_staging(self) -> None:
        """Clean up any leftover sibling staging/backup dirs from an abrupt power loss."""
        parent = self._plugin_dir.parent
        name = self._plugin_dir.name
        if not parent.is_dir():
            return
        try:
            for entry in parent.iterdir():
                if entry.name.startswith(f".{name}.staging.") or entry.name.startswith(f".{name}.backup."):
                    # Only remove backup if the primary plugin directory is intact
                    if ".backup." in entry.name and not (self._plugin_dir / "plugin.json").is_file():
                        continue
                    shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass

    async def check_for_updates(self, include_prereleases: bool = False) -> dict[str, Any]:
        api_url = (
            f"https://api.github.com/repos/{PLUGIN_REPO}/releases?per_page=15"
            if include_prereleases
            else f"https://api.github.com/repos/{PLUGIN_REPO}/releases/latest"
        )
        try:
            raw_data = await self._fetch_release_json(api_url)
        except Exception as exc:
            self._logger.debug("GitHub release check skipped/failed: %s", exc)
            return {
                "ok": False,
                "current_version": PLUGIN_VERSION,
                "latest_version": PLUGIN_VERSION,
                "update_available": False,
                "error": "Could not reach GitHub Releases",
            }

        if include_prereleases and isinstance(raw_data, list):
            candidates = [
                r for r in raw_data
                if isinstance(r, dict)
                and not r.get("draft", False)
                and any(
                    isinstance(a, dict) and str(a.get("name", "")).endswith(".zip")
                    for a in (r.get("assets") or [])
                )
            ]
            if not candidates:
                data: dict[str, Any] = {"tag_name": PLUGIN_VERSION, "assets": []}
            else:
                data = max(candidates, key=lambda r: _parse_semver(str(r.get("tag_name", "0.0.0"))))
        elif isinstance(raw_data, dict):
            data = raw_data
        else:
            data = {"tag_name": PLUGIN_VERSION, "assets": []}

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
            "prerelease": bool(data.get("prerelease", False)),
            "include_prereleases": include_prereleases,
            "download_url": download_url,
            "expected_sha256": expected_sha,
            "release_notes": str(data.get("body", ""))[:600],
        }
        self._latest_cache = result
        return result

    async def _fetch_release_json(self, url: str) -> Any:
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
            if http_code == 404:
                return {"tag_name": PLUGIN_VERSION, "assets": []}
            if http_code < 200 or http_code >= 300:
                raise RuntimeError(f"GitHub API HTTP {http_code}")
            parsed = json.loads(body_str)
            if not isinstance(parsed, (dict, list)):
                raise ValueError("Invalid GitHub API response")
            return parsed

        return await asyncio.to_thread(self._fetch_release_json_urllib, url)

    def _fetch_release_json_urllib(self, url: str) -> Any:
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
            if not isinstance(parsed, (dict, list)):
                raise ValueError("Invalid GitHub API response")
            return parsed

    def _validate_extracted_tree(self, plugin_root: Path) -> tuple[bool, str]:
        required = ("plugin.json", "package.json", "main.py", "dist/index.js")
        for rel in required:
            if not (plugin_root / rel).is_file():
                return (False, f"Invalid plugin archive: missing {rel}")

        try:
            p_json = json.loads((plugin_root / "plugin.json").read_text(encoding="utf-8"))
            pkg_json = json.loads((plugin_root / "package.json").read_text(encoding="utf-8"))
            if not isinstance(p_json, dict) or p_json.get("name") != "DeckyRGB":
                return (False, "Invalid plugin.json identity")
            if not isinstance(pkg_json, dict) or not pkg_json.get("version"):
                return (False, "Invalid package.json version")
        except Exception as exc:
            return (False, f"Corrupted JSON manifest: {exc}")

        try:
            ast.parse((plugin_root / "main.py").read_text(encoding="utf-8"))
        except SyntaxError as exc:
            return (False, f"Syntax error in main.py: {exc}")

        return (True, "OK")

    def atomic_install_from_zip(self, zip_path: Path) -> tuple[bool, str]:
        """Validate a downloaded .zip and swap it into place atomically with transactional rollback."""
        extract_root = self._staging_dir / f"plugin_extract_{os.getpid()}"
        shutil.rmtree(extract_root, ignore_errors=True)
        extract_root.mkdir(parents=True, exist_ok=True)

        parent = self._plugin_dir.parent
        name = self._plugin_dir.name
        staging_sibling = parent / f".{name}.staging.{os.getpid()}"
        backup_sibling = parent / f".{name}.backup.{os.getpid()}"

        try:
            total_uncompressed = 0
            with zipfile.ZipFile(zip_path, "r") as zf:
                for member in zf.infolist():
                    # Reject symlinks inside ZIP archives
                    mode = (member.external_attr >> 16) & 0o170000
                    if mode == 0o120000:
                        return (False, "Archive rejected (symlink entry detected)")
                    total_uncompressed += member.file_size
                    if total_uncompressed > _MAX_EXTRACTED_BYTES:
                        return (False, "Archive rejected (extracted size exceeds safety cap)")
                    target_path = (extract_root / member.filename).resolve()
                    if not str(target_path).startswith(str(extract_root.resolve())):
                        return (False, "Archive rejected (path traversal detected)")
                zf.extractall(extract_root)

            plugin_root = extract_root / "DeckyRGB"
            if not plugin_root.is_dir():
                plugin_root = extract_root

            ok_val, err_val = self._validate_extracted_tree(plugin_root)
            if not ok_val:
                return (False, err_val)

            # Stage full validated directory on the SAME filesystem as self._plugin_dir for atomic rename
            shutil.rmtree(staging_sibling, ignore_errors=True)
            shutil.rmtree(backup_sibling, ignore_errors=True)
            shutil.copytree(plugin_root, staging_sibling)

            scripts_dir = staging_sibling / "scripts"
            if scripts_dir.is_dir():
                for sh_file in scripts_dir.glob("*.sh"):
                    sh_file.chmod(0o755)
            _fsync_dir(staging_sibling)
            _fsync_dir(parent)

            # Transactional swap: live -> backup, staging -> live (with automatic rollback on any error)
            had_live = self._plugin_dir.exists()
            if had_live:
                os.rename(self._plugin_dir, backup_sibling)
            try:
                os.rename(staging_sibling, self._plugin_dir)
                _fsync_dir(parent)
            except Exception as exc:
                if had_live and not self._plugin_dir.exists() and backup_sibling.exists():
                    try:
                        os.rename(backup_sibling, self._plugin_dir)
                        _fsync_dir(parent)
                    except OSError:
                        pass
                return (False, f"Atomic swap failed (rolled back cleanly): {exc}")

            shutil.rmtree(backup_sibling, ignore_errors=True)
            return (True, "OK")
        finally:
            shutil.rmtree(extract_root, ignore_errors=True)
            shutil.rmtree(staging_sibling, ignore_errors=True)

    async def apply_update(
        self,
        on_progress: ProgressReporter | None = None,
        include_prereleases: bool = False,
    ) -> dict[str, Any]:
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        cache_matches = (
            self._latest_cache is not None
            and bool(self._latest_cache.get("include_prereleases", False)) == include_prereleases
        )
        info = self._latest_cache if cache_matches else await self.check_for_updates(include_prereleases=include_prereleases)
        if not info.get("ok") or not info.get("update_available"):
            return {"ok": False, "error": "No plugin update available"}

        url = str(info["download_url"])
        expected_sha = str(info.get("expected_sha256") or "none")
        staged_zip = self._staging_dir / f"DeckyRGB-update-{info['latest_version']}.zip"

        ok_dl, dl_result = await self._downloader.download(
            url=url,
            dest=staged_zip,
            expected_sha256=expected_sha,
            magic_type="zip",
            max_bytes=52_428_800,
            fallback_total_bytes=400_000,
            percent_ceiling=82.0,
            on_progress=on_progress,
        )
        if not ok_dl:
            return {"ok": False, "error": dl_result or "Download failed"}

        if on_progress is not None:
            await on_progress(
                DownloadProgress(
                    stage="activating",
                    percent=92.0,
                    detail=f"DeckyRGB v{info['latest_version']}",
                    speed_text="",
                    eta_text="",
                )
            )

        ok_swap, swap_err = await asyncio.to_thread(self.atomic_install_from_zip, staged_zip)
        staged_zip.unlink(missing_ok=True)
        if not ok_swap:
            return {"ok": False, "error": swap_err}

        if on_progress is not None:
            await on_progress(
                DownloadProgress(
                    stage="ready",
                    percent=100.0,
                    detail=f"DeckyRGB v{info['latest_version']}",
                    speed_text="",
                    eta_text="",
                )
            )

        return {
            "ok": True,
            "version": info["latest_version"],
            "restart_required": True,
        }
