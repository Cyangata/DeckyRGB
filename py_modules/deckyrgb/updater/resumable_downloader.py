"""Resilient resumable HTTP Range downloader with live speed, ETA, and suspend-safe retry.

Shared by both OpenRGB AppImage downloads and DeckyRGB self-updates.
Preserves partial `.part` files across Wi-Fi drops, slow networks, and OS suspend/resume,
continuing seamlessly via HTTP Range requests (`curl -C -`).
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

_CONTENT_LENGTH_RE = re.compile(r"^content-length:\s*(\d+)\s*$", re.IGNORECASE | re.MULTILINE)
_ACCEPT_RANGES_RE = re.compile(r"^accept-ranges:\s*bytes\s*$", re.IGNORECASE | re.MULTILINE)

# Transient curl exit codes eligible for automatic Range resume:
# 6=DNS, 7=connect, 18=partial file, 28=stall/timeout, 33=range reset, 52=empty reply, 55/56=recv/send reset
_RETRYABLE_CODES = frozenset({6, 7, 18, 28, 33, 35, 52, 55, 56})

MAX_RESUME_ATTEMPTS = 12


@dataclass(frozen=True)
class DownloadProgress:
    stage: str          # "downloading" | "retrying" | "extracting" | "activating" | "ready"
    percent: float      # 0.0 .. 100.0
    detail: str         # e.g. "14.2 / 35.8 MB"
    speed_text: str     # e.g. "1.8 MB/s" or "420 KB/s"
    eta_text: str       # e.g. "~12s", "~2m 15s", or ""
    resumed: bool = False
    attempt: int = 1


ProgressReporter = Callable[[DownloadProgress], Awaitable[None]]


def format_speed(bytes_per_sec: float) -> str:
    if bytes_per_sec <= 0:
        return ""
    if bytes_per_sec >= 1_048_576:
        return f"{bytes_per_sec / 1_048_576:.1f} MB/s"
    if bytes_per_sec >= 1024:
        return f"{bytes_per_sec / 1024:.0f} KB/s"
    return f"{int(bytes_per_sec)} B/s"


def format_eta(remaining_bytes: float, bytes_per_sec: float) -> str:
    if remaining_bytes <= 0 or bytes_per_sec < 256:
        return ""
    seconds = int(round(remaining_bytes / bytes_per_sec))
    if seconds < 1:
        return "~1s"
    if seconds < 60:
        return f"~{seconds}s"
    minutes, secs = divmod(seconds, 60)
    if minutes < 60:
        return f"~{minutes}m {secs:02d}s"
    hours, mins = divmod(minutes, 60)
    return f"~{hours}h {mins:02d}m"


class ResumableDownloader:
    """Downloads files via fetch_verify.sh with HTTP Range resume, live speed, and ETA."""

    def __init__(
        self,
        logger: logging.Logger,
        scripts_dir: Path,
        is_sleeping_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._logger = logger
        self._scripts_dir = scripts_dir
        self._is_sleeping = is_sleeping_fn or (lambda: False)

    async def probe_remote(self, url: str) -> tuple[int, bool]:
        """Return (content_length_bytes, supports_ranges) via OS curl HEAD."""
        if not shutil.which("curl"):
            return (0, False)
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
                "--connect-timeout",
                "10",
                "--max-time",
                "15",
                url,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out_b, _ = await asyncio.wait_for(proc.communicate(), timeout=16.0)
            headers = out_b.decode("utf-8", errors="ignore")
            matches = _CONTENT_LENGTH_RE.findall(headers)
            total = int(matches[-1]) if matches else 0
            ranges = bool(_ACCEPT_RANGES_RE.search(headers))
            return (total, ranges)
        except Exception:
            return (0, False)

    async def download(
        self,
        url: str,
        dest: Path,
        expected_sha256: str = "none",
        magic_type: str = "any",
        max_bytes: int = 262_144_000,
        fallback_total_bytes: int = 40_000_000,
        percent_ceiling: float = 86.0,
        on_progress: ProgressReporter | None = None,
    ) -> tuple[bool, str]:
        """Download `url` to `dest` with automatic HTTP Range resume and live ETA reporting."""
        script = self._scripts_dir / "fetch_verify.sh"
        if not script.is_file():
            return (False, "Missing fetch_verify.sh helper script")

        dest.parent.mkdir(parents=True, exist_ok=True)
        part_file = Path(f"{dest}.part")

        total_bytes, _ = await self.probe_remote(url)
        estimated_total = total_bytes if total_bytes > 0 else fallback_total_bytes
        last_err = "Download failed"

        for attempt in range(1, MAX_RESUME_ATTEMPTS + 1):
            # If the system is currently suspending, wait cleanly until wake before retrying
            while self._is_sleeping():
                await asyncio.sleep(1.0)

            existing_bytes = part_file.stat().st_size if part_file.is_file() else 0
            is_resuming = existing_bytes > 0

            if on_progress is not None:
                init_pct = round(min(0.99, existing_bytes / max(1, estimated_total)) * percent_ceiling, 1)
                detail = self._format_size_detail(existing_bytes, total_bytes)
                await on_progress(
                    DownloadProgress(
                        stage="downloading",
                        percent=max(1.0, init_pct),
                        detail=detail,
                        speed_text="",
                        eta_text="",
                        resumed=is_resuming,
                        attempt=attempt,
                    )
                )

            proc = await asyncio.create_subprocess_exec(
                "bash",
                str(script),
                url,
                str(dest),
                expected_sha256 or "none",
                magic_type,
                str(max_bytes),
                "--resume",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            prev_size = existing_bytes
            prev_ts = time.monotonic()
            ema_speed = 0.0
            last_emit_ts = 0.0

            try:
                while proc.returncode is None:
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=0.35)
                        break
                    except asyncio.TimeoutError:
                        now = time.monotonic()
                        cur_size = part_file.stat().st_size if part_file.is_file() else prev_size
                        dt = now - prev_ts
                        if dt >= 0.4:
                            inst_speed = max(0.0, (cur_size - prev_size) / dt)
                            ema_speed = inst_speed if ema_speed <= 0.0 else (0.3 * inst_speed + 0.7 * ema_speed)
                            prev_size = cur_size
                            prev_ts = now

                        if on_progress is not None and (now - last_emit_ts) >= 0.5:
                            last_emit_ts = now
                            ratio = min(0.99, cur_size / max(1, estimated_total))
                            pct = round(ratio * percent_ceiling, 1)
                            rem = max(0.0, (total_bytes if total_bytes > 0 else estimated_total) - cur_size)
                            await on_progress(
                                DownloadProgress(
                                    stage="downloading",
                                    percent=max(1.0, pct),
                                    detail=self._format_size_detail(cur_size, total_bytes),
                                    speed_text=format_speed(ema_speed),
                                    eta_text=format_eta(rem, ema_speed),
                                    resumed=is_resuming,
                                    attempt=attempt,
                                )
                            )

                out_b, err_b = await proc.communicate()
            except asyncio.CancelledError:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                raise
            except Exception as exc:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                last_err = str(exc)
                await asyncio.sleep(min(15.0, 2.0 * attempt))
                continue

            rc = proc.returncode or 0
            out_str = out_b.decode("utf-8", errors="replace").strip()
            err_str = err_b.decode("utf-8", errors="replace").strip()

            if rc == 0:
                actual_sha = out_str.split("OK:", 1)[1].strip() if out_str.startswith("OK:") else ""
                if on_progress is not None:
                    final_size = dest.stat().st_size if dest.is_file() else total_bytes
                    await on_progress(
                        DownloadProgress(
                            stage="downloading",
                            percent=percent_ceiling,
                            detail=self._format_size_detail(final_size, final_size),
                            speed_text="",
                            eta_text="",
                            resumed=is_resuming,
                            attempt=attempt,
                        )
                    )
                return (True, actual_sha)

            last_err = err_str or f"Download interrupted (code {rc})"
            self._logger.warning(
                "Download attempt %d/%d ended with code %d: %s",
                attempt,
                MAX_RESUME_ATTEMPTS,
                rc,
                last_err,
            )

            # Non-retryable security/HTTP 404/allowlist/SHA errors abort immediately
            if rc not in _RETRYABLE_CODES or attempt == MAX_RESUME_ATTEMPTS:
                return (False, last_err)

            backoff_s = min(15.0, 2.0 * attempt)
            if on_progress is not None:
                cur_size = part_file.stat().st_size if part_file.is_file() else existing_bytes
                pct = round(min(0.99, cur_size / max(1, estimated_total)) * percent_ceiling, 1)
                await on_progress(
                    DownloadProgress(
                        stage="retrying",
                        percent=max(1.0, pct),
                        detail=self._format_size_detail(cur_size, total_bytes),
                        speed_text="",
                        eta_text=f"~{int(backoff_s)}s",
                        resumed=cur_size > 0,
                        attempt=attempt + 1,
                    )
                )

            # Re-probe total size if initial probe failed offline
            if total_bytes == 0:
                total_bytes, _ = await self.probe_remote(url)
                if total_bytes > 0:
                    estimated_total = total_bytes

            await asyncio.sleep(backoff_s)

        return (False, last_err)

    @staticmethod
    def _format_size_detail(done_bytes: int, total_bytes: int) -> str:
        mb_done = done_bytes / (1024 * 1024)
        if total_bytes > 0:
            mb_tot = total_bytes / (1024 * 1024)
            return f"{mb_done:.1f} / {mb_tot:.1f} MB"
        return f"{mb_done:.1f} MB"
