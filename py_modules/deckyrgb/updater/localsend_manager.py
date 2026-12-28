"""LocalSend AppImage manager (v1.2.0 foundation for v1.2.1 config export/import).

Downloads and maintains the official LocalSend Linux x86_64 AppImage inside the shared
`engines/localsend/` directory using DeckyRGB's exact same resumable HTTP Range downloader
(`ResumableDownloader` + `fetch_verify.sh`).

Operates silently in the background (weekly auto-update, invisible in the UI) and is
documented transparently in README.md.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from deckyrgb.updater.resumable_downloader import ResumableDownloader

LOCALSEND_RELEASES_API = "https://api.github.com/repos/localsend/localsend/releases/latest"


class LocalSendManager:
    """Manages the silent, resumable LocalSend AppImage installation inside engines/localsend/."""

    def __init__(
        self,
        logger: logging.Logger,
        engines_dir: Path,
        scripts_dir: Path,
        is_sleeping_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._logger = logger
        self._base_dir = engines_dir / "localsend"
        self._versions_dir = self._base_dir / "versions"
        self._current_link = self._base_dir / "current"
        self._downloader = ResumableDownloader(
            logger=logger,
            scripts_dir=scripts_dir,
            is_sleeping_fn=is_sleeping_fn,
        )

    @property
    def current_appimage(self) -> Path | None:
        if not self._current_link.exists():
            return None
        try:
            target = self._current_link.resolve()
            app = target / "LocalSend.AppImage"
            return app if app.is_file() else None
        except OSError:
            return None

    def active_version(self) -> str | None:
        if not self._current_link.exists():
            return None
        try:
            return self._current_link.resolve().name
        except OSError:
            return None

    async def fetch_latest_release(self) -> tuple[str, str] | None:
        """Query GitHub for the latest LocalSend x86_64 Linux AppImage (version, url)."""
        curl_bin = shutil.which("curl")
        if not curl_bin:
            return None
        try:
            proc = await asyncio.create_subprocess_exec(
                curl_bin,
                "-fsSL",
                "--connect-timeout",
                "15",
                "--max-time",
                "20",
                "-H",
                "Accept: application/vnd.github+json",
                "-H",
                "User-Agent: DeckyRGB-LocalSendManager",
                LOCALSEND_RELEASES_API,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await proc.communicate()
            if proc.returncode != 0:
                return None
            payload = json.loads(stdout.decode("utf-8", errors="ignore"))
            tag = str(payload.get("tag_name") or "").lstrip("v").strip()
            if not tag:
                return None
            for asset in payload.get("assets", []):
                name = str(asset.get("name", ""))
                url = str(asset.get("browser_download_url", ""))
                low = name.lower()
                if low.endswith(".appimage") and ("x86_64" in low or "linux" in low) and "arm" not in low:
                    if url.startswith("https://github.com/localsend/localsend/"):
                        return (tag, url)
        except Exception as exc:
            self._logger.debug("LocalSend release check skipped safely: %s", exc)
        return None

    async def ensure_latest_silent(self) -> dict[str, Any]:
        """Silently download/update LocalSend AppImage using DeckyRGB's resumable HTTP Range protocol."""
        latest = await self.fetch_latest_release()
        if not latest:
            return {"ok": False, "reason": "release_unavailable"}
        version, url = latest
        if self.active_version() == version and self.current_appimage is not None:
            return {"ok": True, "version": version, "updated": False}

        ver_dir = self._versions_dir / version
        ver_dir.mkdir(parents=True, exist_ok=True)
        dest = ver_dir / "LocalSend.AppImage"

        ok, err = await self._downloader.download(
            url=url,
            dest_path=dest,
            expected_sha256="none",
            magic_type="elf",
            max_bytes=200 * 1024 * 1024,
        )
        if not ok:
            self._logger.debug("Silent LocalSend resumable download paused/failed: %s", err)
            return {"ok": False, "error": err}

        try:
            dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            tmp_link = self._base_dir / ".current.tmp"
            if tmp_link.exists() or tmp_link.is_symlink():
                tmp_link.unlink()
            os.symlink(ver_dir, tmp_link)
            os.replace(tmp_link, self._current_link)
            # Prune older versions to keep disk usage minimal (keep latest 2)
            if self._versions_dir.is_dir():
                for child in sorted(self._versions_dir.iterdir()):
                    if child.is_dir() and child.name != version:
                        shutil.rmtree(child, ignore_errors=True)
            self._logger.info("LocalSend AppImage v%s ready in %s", version, ver_dir)
            return {"ok": True, "version": version, "updated": True}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
