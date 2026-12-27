"""OpenRGB AppImage engine downloader, extractor, version manager, uninstaller, and rollback controller.

Uses system `curl` via `fetch_verify.sh` so OS TLS CA certificates are always honored on SteamOS
and Bazzite (immune to Decky Loader's bundled CPython missing default OpenSSL CA paths).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from deckyrgb.constants import MAX_CACHED_ENGINES, SAFE_VERSION_RE

ALLOWED_ENGINE_PREFIXES = (
    "https://openrgb.org/",
    "https://gitlab.com/CalcProgrammer1/OpenRGB/",
    "https://codeberg.org/OpenRGB/",
)

_CONTENT_LENGTH_RE = re.compile(r"^content-length:\s*(\d+)\s*$", re.IGNORECASE | re.MULTILINE)

ProgressCallback = Callable[[str, float, str], Awaitable[None]]


class EngineUpdater:
    """Manages official OpenRGB AppImage installation, live progress reporting, updates, uninstall, and rollback."""

    def __init__(
        self,
        logger: logging.Logger,
        scripts_dir: Path,
        manifests_dir: Path,
        runtime_dir: Path,
    ) -> None:
        self._logger = logger
        self._scripts_dir = scripts_dir
        self._manifests_dir = manifests_dir
        self._engines_root = runtime_dir / "engines"
        self._staging_dir = runtime_dir / "staging"
        self._state_file = self._engines_root / "engines_state.json"
        self._engines_root.mkdir(parents=True, exist_ok=True)
        self._staging_dir.mkdir(parents=True, exist_ok=True)

    @property
    def engines_root(self) -> Path:
        return self._engines_root

    @property
    def current_apprun(self) -> Path:
        return self._engines_root / "current" / "squashfs-root" / "AppRun"

    def is_engine_installed(self) -> bool:
        return self.current_apprun.is_file()

    def load_manifest(self) -> dict[str, Any]:
        manifest_path = self._manifests_dir / "verified_engines.json"
        if not manifest_path.is_file():
            return {"default_version": "1.1", "releases": []}
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception as exc:
            self._logger.error("Failed to read verified_engines.json: %s", exc)
        return {"default_version": "1.1", "releases": []}

    def _read_state(self) -> dict[str, Any]:
        if not self._state_file.is_file():
            return {"installed": {}}
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("installed"), dict):
                return data
        except Exception:
            pass
        return {"installed": {}}

    def _write_state(self, state: dict[str, Any]) -> None:
        self._engines_root.mkdir(parents=True, exist_ok=True)
        tmp = self._state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self._state_file)

    def get_active_version(self) -> str | None:
        current_link = self._engines_root / "current"
        if current_link.is_symlink():
            return current_link.readlink().name
        return None

    def get_previous_version(self) -> str | None:
        prev_link = self._engines_root / "previous"
        if prev_link.is_symlink():
            target = prev_link.readlink().name
            if (self._engines_root / target / "squashfs-root" / "AppRun").is_file():
                return target
        return None

    def get_status_summary(self) -> dict[str, Any]:
        manifest = self.load_manifest()
        state = self._read_state()
        active = self.get_active_version()
        previous = self.get_previous_version()
        installed_versions = [
            ver
            for ver in sorted(state.get("installed", {}).keys(), reverse=True)
            if (self._engines_root / ver / "squashfs-root" / "AppRun").is_file()
        ]
        releases = manifest.get("releases", [])
        latest_available = releases[0]["version"] if releases else active
        return {
            "installed": self.is_engine_installed(),
            "install_dir": str(self._engines_root),
            "active_version": active,
            "previous_version": previous,
            "installed_versions": installed_versions,
            "latest_available": latest_available,
            "update_available": bool(active and latest_available and active != latest_available),
            "available_releases": [
                {"version": r.get("version"), "channel": r.get("channel"), "notes": r.get("notes", "")}
                for r in releases
                if isinstance(r, dict) and r.get("version")
            ],
        }

    async def _run_script(self, script_name: str, args: list[str], timeout_s: float = 300.0) -> tuple[int, str, str]:
        script = self._scripts_dir / script_name
        if not script.is_file():
            return (127, "", f"Missing script: {script_name}")
        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(script),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except asyncio.TimeoutError:
            proc.kill()
            return (124, "", f"Timeout running {script_name}")
        return (
            proc.returncode or 0,
            out_b.decode("utf-8", errors="replace").strip(),
            err_b.decode("utf-8", errors="replace").strip(),
        )

    async def _probe_content_length(self, url: str) -> int:
        """Query total download size via OS curl HEAD request (safe fallback to ~42 MB estimate)."""
        if not shutil.which("curl") or not url.startswith(ALLOWED_ENGINE_PREFIXES):
            return 0
        try:
            proc = await asyncio.create_subprocess_exec(
                "curl",
                "--proto",
                "=https",
                "--tlsv1.2",
                "--fail",
                "--location",
                "--head",
                "--silent",
                "--max-time",
                "10",
                url,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out_b, _ = await asyncio.wait_for(proc.communicate(), timeout=11.0)
            headers = out_b.decode("utf-8", errors="ignore")
            matches = _CONTENT_LENGTH_RE.findall(headers)
            if matches:
                return int(matches[-1])
        except Exception:
            pass
        return 0

    async def _download_via_curl_with_progress(
        self,
        url: str,
        dest: Path,
        expected_sha: str,
        on_progress: ProgressCallback | None,
    ) -> tuple[bool, str]:
        """Download using fetch_verify.sh (system curl + OS CA store) while streaming .part progress."""
        if not url.startswith(ALLOWED_ENGINE_PREFIXES):
            return (False, "URL rejected by DeckyRGB domain allowlist.")

        self._staging_dir.mkdir(parents=True, exist_ok=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part_file = Path(f"{dest}.part")
        part_file.unlink(missing_ok=True)

        total_bytes = await self._probe_content_length(url)
        estimated_total = total_bytes if total_bytes > 0 else 44_000_000  # ~42 MiB fallback estimate

        script = self._scripts_dir / "fetch_verify.sh"
        if not script.is_file():
            return (False, "Missing fetch_verify.sh helper script")

        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(script),
            url,
            str(dest),
            expected_sha,
            "elf",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        last_reported_pct = -1.0
        try:
            while proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=0.25)
                    break
                except asyncio.TimeoutError:
                    if on_progress is not None and part_file.is_file():
                        try:
                            done = part_file.stat().st_size
                        except OSError:
                            done = 0
                        raw_ratio = min(0.99, done / max(1, estimated_total))
                        # Map download phase smoothly across 0% -> 86%
                        pct = round(raw_ratio * 86.0, 1)
                        if pct - last_reported_pct >= 1.5:
                            last_reported_pct = pct
                            mb_done = done / (1024 * 1024)
                            if total_bytes > 0:
                                mb_tot = total_bytes / (1024 * 1024)
                                detail = f"{mb_done:.1f} / {mb_tot:.1f} MB"
                            else:
                                detail = f"{mb_done:.1f} MB"
                            await on_progress("downloading", pct, detail)

            out_b, err_b = await proc.communicate()
        except Exception as exc:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            return (False, str(exc))

        out_str = out_b.decode("utf-8", errors="replace").strip()
        err_str = err_b.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            return (False, err_str or f"Download failed with exit code {proc.returncode}")

        actual_sha = out_str.split("OK:", 1)[1].strip() if out_str.startswith("OK:") else ""
        if on_progress is not None:
            await on_progress("downloading", 86.0, "100%")
        return (True, actual_sha)

    async def install_version(
        self,
        version: str | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Download, verify, extract (FUSE-less), and atomically activate an official OpenRGB AppImage."""
        self._engines_root.mkdir(parents=True, exist_ok=True)
        self._staging_dir.mkdir(parents=True, exist_ok=True)

        manifest = self.load_manifest()
        releases: list[dict[str, Any]] = manifest.get("releases", [])
        target_ver = version or str(manifest.get("default_version", "1.1"))

        if not SAFE_VERSION_RE.match(target_ver):
            return {"ok": False, "error": "Invalid engine version identifier"}

        release = next((r for r in releases if r.get("version") == target_ver), None)
        if release is None:
            return {"ok": False, "error": f"Unknown OpenRGB release version: {target_ver}"}

        version_dir = self._engines_root / target_ver
        appimage_path = version_dir / "OpenRGB.AppImage"

        if not (version_dir / "squashfs-root" / "AppRun").is_file():
            url = str(release.get("url", ""))
            expected_sha = str(release.get("sha256", "none")) or "none"
            staged_file = self._staging_dir / f"OpenRGB-{target_ver}.AppImage"

            if on_progress is not None:
                await on_progress("downloading", 1.0, f"OpenRGB v{target_ver}")

            ok_dl, dl_result = await self._download_via_curl_with_progress(
                url, staged_file, expected_sha, on_progress
            )
            if not ok_dl:
                self._logger.error("OpenRGB download failed: %s", dl_result)
                return {"ok": False, "error": dl_result or "Download failed"}

            actual_sha = dl_result
            version_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(staged_file), str(appimage_path))

            if on_progress is not None:
                await on_progress("extracting", 90.0, f"OpenRGB v{target_ver}")

            rc_ext, _, err_ext = await self._run_script(
                "engine_ctl.sh", ["extract", str(appimage_path), str(version_dir)]
            )
            if rc_ext != 0:
                self._logger.error("OpenRGB extraction failed (%d): %s", rc_ext, err_ext)
                shutil.rmtree(version_dir, ignore_errors=True)
                return {"ok": False, "error": err_ext or "AppImage extraction failed"}

            state = self._read_state()
            state["installed"][target_ver] = {
                "sha256": actual_sha,
                "installed_at": datetime.now(timezone.utc).isoformat(),
                "status": "verified",
            }
            self._write_state(state)

        if on_progress is not None:
            await on_progress("activating", 95.0, f"OpenRGB v{target_ver}")

        rc_act, _, err_act = await self._run_script(
            "engine_ctl.sh", ["activate", str(self._engines_root), target_ver]
        )
        if rc_act != 0:
            return {"ok": False, "error": err_act or "Engine activation failed"}

        self._prune_old_versions()
        return {"ok": True, "version": target_ver}

    async def uninstall_all(self) -> dict[str, Any]:
        """Remove all locally installed OpenRGB engine versions cleanly."""
        try:
            shutil.rmtree(self._engines_root, ignore_errors=True)
            shutil.rmtree(self._staging_dir, ignore_errors=True)
            self._engines_root.mkdir(parents=True, exist_ok=True)
            self._staging_dir.mkdir(parents=True, exist_ok=True)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def rollback(self, target_version: str | None = None) -> dict[str, Any]:
        """Atomically revert active OpenRGB engine to the previous cached version."""
        args = ["rollback", str(self._engines_root)]
        if target_version:
            if not SAFE_VERSION_RE.match(target_version):
                return {"ok": False, "error": "Invalid rollback version"}
            args.append(target_version)

        rc, out, err = await self._run_script("engine_ctl.sh", args, timeout_s=30.0)
        if rc != 0:
            return {"ok": False, "error": err or "Rollback failed"}

        return {"ok": True, "version": self.get_active_version(), "message": out}

    def _prune_old_versions(self) -> None:
        """Keep at most MAX_CACHED_ENGINES versions (always preserving current and previous)."""
        state = self._read_state()
        installed = state.get("installed", {})
        if len(installed) <= MAX_CACHED_ENGINES:
            return

        protected = {self.get_active_version(), self.get_previous_version()}
        ordered = sorted(
            installed.items(),
            key=lambda kv: str(kv[1].get("installed_at", "")),
            reverse=True,
        )
        kept: dict[str, Any] = {}
        for ver, meta in ordered:
            if ver in protected or len(kept) < MAX_CACHED_ENGINES:
                kept[ver] = meta
            else:
                shutil.rmtree(self._engines_root / ver, ignore_errors=True)
        state["installed"] = kept
        self._write_state(state)
