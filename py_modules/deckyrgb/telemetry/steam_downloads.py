"""Universal Steam download & update monitor (Gaming Mode CEF + Desktop Mode content_log.txt & manifests).

Accurately tracks full game downloads, game updates, shader pre-caching updates, and Workshop
downloads across ALL Steam library folders (`libraryfolders.vdf`) and Flatpak/native Steam installs.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from deckyrgb.constants import DOWNLOAD_FALLBACK_TIMEOUT_S

_LIBRARY_PATH_RE = re.compile(r'"path"\s+"([^"]+)"')
_BYTES_DOWNLOADED_RE = re.compile(r'"BytesDownloaded"\s+"(\d+)"')
_BYTES_TO_DOWNLOAD_RE = re.compile(r'"BytesToDownload"\s+"(\d+)"')
_STATE_FLAGS_RE = re.compile(r'"StateFlags"\s+"(\d+)"')

_LOG_LINE_TS_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s+(.*)$")
_STATE_CHANGED_RE = re.compile(r"^AppID\s+(\d+)\s+state changed\s*:\s*(.*)$")
_SHADER_CHANGED_RE = re.compile(r"^AppID\s+(\d+)\s+Shader update changed\s*:\s*(.*)$")
_UPDATE_STARTED_RE = re.compile(r"^AppID\s+(\d+)\s+update started\s*:\s*download\s+(\d+)/(\d+)")
_SCHEDULER_REMOVED_RE = re.compile(r"^AppID\s+(\d+)\s+scheduler finished\s*:\s*removed from schedule")
_UPDATE_STOPPED_RE = re.compile(
    r"^AppID\s+(\d+)\s+update (?:canceled|cancelled|paused|suspended|stopped|failed)",
    re.IGNORECASE,
)
_GLOBAL_PAUSE_RE = re.compile(r"(?:suspending|pausing)\s+(?:all\s+)?downloads|downloads?\s+(?:paused|suspended)", re.IGNORECASE)
_DOWNLOAD_RATE_RE = re.compile(r"^Current download rate:\s*(\d+(?:\.\d+)?)\s*Mbps", re.IGNORECASE)

_TAIL_MAX_BYTES = 98_304  # 96 KiB tail window for fast zero-overhead log reconstruction
_MANIFEST_ACTIVE_MAX_AGE_S = 3.0  # Detect paused/idle downloads within 3 seconds
_STATE_FLAG_UPDATE_PAUSED = 512
_STATE_FLAG_UPDATE_RUNNING = 1024


@dataclass(frozen=True)
class DownloadState:
    active: bool
    percent: float
    source: str  # "cef" | "content_log" | "manifest" | "none"


@dataclass
class _AppTransferTrack:
    app_running: bool = False
    shader_running: bool = False
    start_done: int = 0
    total_bytes: int = 0
    started_ts: float = 0.0
    last_event_ts: float = 0.0

    @property
    def is_active(self) -> bool:
        return self.app_running or self.shader_running


class SteamDownloadMonitor:
    """Fuses CEF push events with Steam content_log.txt + multi-library manifest inspection."""

    def __init__(self, user_home: Path) -> None:
        self._user_home = user_home
        self._cef_active: bool = False
        self._cef_paused: bool = False
        self._cef_paused_wall_ts: float = 0.0
        self._cef_percent: float = 0.0
        self._last_cef_update: float = 0.0
        self._disk_state = DownloadState(active=False, percent=0.0, source="none")
        self._log_idle_cache: dict[Path, tuple[int, int]] = {}

    def update_from_cef(self, active: bool, percent: float, paused: bool = False) -> DownloadState:
        """Accept live push updates from SteamClient.Downloads in Gaming Mode."""
        is_paused = bool(paused)
        self._cef_paused = is_paused
        if is_paused:
            self._cef_paused_wall_ts = time.time()
            self._cef_active = False
            self._cef_percent = 0.0
            self._disk_state = DownloadState(active=False, percent=0.0, source="cef_paused")
        else:
            self._cef_active = bool(active)
            self._cef_percent = max(0.0, min(100.0, float(percent))) if self._cef_active else 0.0
        self._last_cef_update = time.monotonic()
        return self.current_state()

    def _steam_roots(self) -> list[Path]:
        candidates = [
            self._user_home / ".local" / "share" / "Steam",
            self._user_home / ".steam" / "steam",
            self._user_home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        ]
        found: list[Path] = []
        seen: set[Path] = set()
        for path in candidates:
            if path.is_dir():
                try:
                    real = path.resolve()
                except OSError:
                    continue
                if real not in seen:
                    seen.add(real)
                    found.append(real)
        return found

    def _all_steamapps_dirs(self) -> list[Path]:
        dirs: list[Path] = []
        seen: set[Path] = set()
        for root in self._steam_roots():
            primary = root / "steamapps"
            if primary.is_dir():
                real_p = primary.resolve()
                if real_p not in seen:
                    seen.add(real_p)
                    dirs.append(real_p)
                vdf = primary / "libraryfolders.vdf"
                if vdf.is_file():
                    try:
                        text = vdf.read_text(encoding="utf-8", errors="ignore")
                        for match in _LIBRARY_PATH_RE.finditer(text):
                            lib_steamapps = Path(match.group(1).replace("\\\\", "/")) / "steamapps"
                            if lib_steamapps.is_dir():
                                real_lib = lib_steamapps.resolve()
                                if real_lib not in seen:
                                    seen.add(real_lib)
                                    dirs.append(real_lib)
                    except OSError:
                        pass
        return dirs

    def _parse_log_ts(self, ts_str: str, fallback: float) -> float:
        try:
            dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
            return dt.timestamp()
        except Exception:
            return fallback

    def _poll_content_log(self) -> DownloadState | None:
        now_wall = time.time()
        for root in self._steam_roots():
            log_path = root / "logs" / "content_log.txt"
            if not log_path.is_file():
                continue
            try:
                st = log_path.stat()
                sig = (st.st_mtime_ns, st.st_size)
                # Fast path: if file hasn't changed since last idle parse, skip disk read & regexes
                if self._log_idle_cache.get(log_path) == sig:
                    continue
                # If content_log hasn't been touched in > 10 minutes, no active transfer is running
                if (now_wall - st.st_mtime) > 600.0:
                    self._log_idle_cache[log_path] = sig
                    continue
                with log_path.open("rb") as fh:
                    if st.st_size > _TAIL_MAX_BYTES:
                        fh.seek(st.st_size - _TAIL_MAX_BYTES, os.SEEK_SET)
                        _ = fh.readline()  # discard partial leading line
                    raw_tail = fh.read().decode("utf-8", errors="ignore")
            except OSError:
                continue

            tracks: dict[str, _AppTransferTrack] = {}
            rate_bps = 0.0
            last_log_ts = 0.0

            for raw_line in raw_tail.splitlines():
                line = raw_line.strip()
                m_ts = _LOG_LINE_TS_RE.match(line)
                if not m_ts:
                    continue
                ts = self._parse_log_ts(m_ts.group(1), now_wall)
                msg = m_ts.group(2).strip()
                last_log_ts = max(last_log_ts, ts)

                m_rate = _DOWNLOAD_RATE_RE.match(msg)
                if m_rate:
                    mbps = float(m_rate.group(1))
                    rate_bps = mbps * 125_000.0  # 1 Mbps = 125,000 bytes/s
                    continue

                m_start = _UPDATE_STARTED_RE.match(msg)
                if m_start:
                    appid = m_start.group(1)
                    tr = tracks.setdefault(appid, _AppTransferTrack())
                    tr.start_done = int(m_start.group(2))
                    tr.total_bytes = int(m_start.group(3))
                    tr.started_ts = ts
                    tr.last_event_ts = ts
                    continue

                m_rem = _SCHEDULER_REMOVED_RE.match(msg)
                if m_rem:
                    appid = m_rem.group(1)
                    tr = tracks.setdefault(appid, _AppTransferTrack())
                    tr.app_running = False
                    tr.shader_running = False
                    tr.last_event_ts = ts
                    continue

                m_stop = _UPDATE_STOPPED_RE.match(msg)
                if m_stop:
                    appid = m_stop.group(1)
                    tr = tracks.setdefault(appid, _AppTransferTrack())
                    tr.app_running = False
                    tr.shader_running = False
                    tr.last_event_ts = ts
                    continue

                if _GLOBAL_PAUSE_RE.search(msg):
                    for tr in tracks.values():
                        tr.app_running = False
                        tr.shader_running = False
                        tr.last_event_ts = ts
                    continue

                m_state = _STATE_CHANGED_RE.match(msg)
                if m_state:
                    appid, flags_txt = m_state.group(1), m_state.group(2)
                    tr = tracks.setdefault(appid, _AppTransferTrack())
                    tr.last_event_ts = ts
                    low = flags_txt.lower()
                    if any(k in low for k in ("paused", "suspended", "canceled", "cancelled", "stopping", "uninstalling")):
                        tr.app_running = False
                    elif any(k in low for k in ("update running", "downloading", "staging", "preallocating", "committing", "verifying")):
                        tr.app_running = True
                    else:
                        # e.g. "Update Required,Update Queued," after Steam auto-paused on game launch
                        tr.app_running = False
                    continue

                m_sh = _SHADER_CHANGED_RE.match(msg)
                if m_sh:
                    appid, sh_txt = m_sh.group(1), m_sh.group(2)
                    tr = tracks.setdefault(appid, _AppTransferTrack())
                    tr.last_event_ts = ts
                    low = sh_txt.strip().lower()
                    if low in ("none", "") or any(k in low for k in ("paused", "suspended", "canceled", "cancelled", "stopping")):
                        tr.shader_running = False
                    elif any(k in low for k in ("running update", "downloading", "staging", "preallocating", "committing")):
                        tr.shader_running = True
                    else:
                        tr.shader_running = False
                    continue

            # Ignore stale active flags if Steam was closed silently (>180s without any log activity)
            if (now_wall - max(last_log_ts, st.st_mtime)) > 180.0:
                self._log_idle_cache[log_path] = sig
                continue

            active_tracks = [
                (aid, tr) for aid, tr in tracks.items() if tr.is_active and (now_wall - tr.last_event_ts) <= 300.0
            ]
            if not active_tracks:
                self._log_idle_cache[log_path] = sig
                continue

            # If a brand-new download started after CEF reported paused (e.g. Desktop Mode resume), clear pause lock
            newest_active_ts = max(tr.last_event_ts for _, tr in active_tracks)
            if self._cef_paused and newest_active_ts > (self._cef_paused_wall_ts + 1.0):
                self._cef_paused = False
            self._log_idle_cache.pop(log_path, None)

            # Compute smooth live percentage across active transfers
            manifest_progress = self._read_manifest_bytes({aid for aid, _ in active_tracks})
            sum_done = 0.0
            sum_total = 0.0
            for aid, tr in active_tracks:
                m_done, m_tot, _ = manifest_progress.get(aid, (0, 0, 0.0))
                tot = max(tr.total_bytes, m_tot)
                base_done = max(tr.start_done, m_done)
                if tot > 0:
                    elapsed = max(0.0, now_wall - (tr.started_ts or tr.last_event_ts))
                    est_done = min(tot * 0.995, base_done + (rate_bps * elapsed))
                    sum_done += est_done
                    sum_total += tot

            if sum_total > 0:
                pct = max(1.0, min(99.5, (sum_done / sum_total) * 100.0))
            else:
                pct = 5.0  # Preallocating / initializing metadata
            return DownloadState(active=True, percent=pct, source="content_log")

        return None

    def _read_manifest_bytes(self, filter_appids: set[str] | None = None) -> dict[str, tuple[int, int, float]]:
        results: dict[str, tuple[int, int, float]] = {}
        now_wall = time.time()
        for steamapps in self._all_steamapps_dirs():
            if filter_appids is not None:
                manifests = [steamapps / f"appmanifest_{aid}.acf" for aid in filter_appids]
            else:
                manifests = list(steamapps.glob("appmanifest_*.acf"))

            for mf in manifests:
                if not mf.is_file():
                    continue
                appid = mf.stem.replace("appmanifest_", "")
                try:
                    st = mf.stat()
                    if filter_appids is None:
                        # Stale manifests are not actively downloading (e.g. paused when a game launched)
                        if (now_wall - st.st_mtime) > _MANIFEST_ACTIVE_MAX_AGE_S:
                            continue
                    text = mf.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                m_flags = _STATE_FLAGS_RE.search(text)
                flags = int(m_flags.group(1)) if m_flags else 0
                m_to = _BYTES_TO_DOWNLOAD_RE.search(text)
                m_done = _BYTES_DOWNLOADED_RE.search(text)
                b_to = int(m_to.group(1)) if m_to else 0
                b_done = int(m_done.group(1)) if m_done else 0
                is_running = bool(flags & _STATE_FLAG_UPDATE_RUNNING) and not bool(flags & _STATE_FLAG_UPDATE_PAUSED)
                if filter_appids is not None or is_running:
                    results[appid] = (min(b_done, b_to) if b_to > 0 else b_done, b_to, st.st_mtime)
        return results

    def poll_disk_fallback(self) -> DownloadState:
        """Inspect content_log.txt first (catches games, updates, shaders, workshop), then appmanifests."""
        log_state = self._poll_content_log()
        manifests = self._read_manifest_bytes(filter_appids=None)

        # If live appmanifest writes occurred strictly AFTER CEF reported paused, a transfer resumed
        if self._cef_paused and manifests:
            newest_manifest_mtime = max(v[2] for v in manifests.values())
            if newest_manifest_mtime > (self._cef_paused_wall_ts + 1.0):
                self._cef_paused = False

        if self._cef_paused:
            self._disk_state = DownloadState(active=False, percent=0.0, source="cef_paused")
            return self._disk_state
        if log_state is not None:
            self._disk_state = log_state
            return self._disk_state

        if manifests:
            tot = sum(v[1] for v in manifests.values())
            done = sum(v[0] for v in manifests.values())
            pct = (done / tot * 100.0) if tot > 0 else 5.0
            self._disk_state = DownloadState(
                active=True,
                percent=max(1.0, min(99.5, pct)),
                source="manifest",
            )
            return self._disk_state

        self._disk_state = DownloadState(active=False, percent=0.0, source="none")
        return self._disk_state

    def current_state(self) -> DownloadState:
        if self._cef_paused:
            return DownloadState(active=False, percent=0.0, source="cef_paused")
        now = time.monotonic()
        cef_fresh = self._last_cef_update > 0.0 and (now - self._last_cef_update) <= DOWNLOAD_FALLBACK_TIMEOUT_S
        if cef_fresh and self._cef_active:
            return DownloadState(active=True, percent=self._cef_percent, source="cef")
        # Even if CEF reported inactive (e.g. shader cache update or Desktop Mode), allow disk ground-truth
        if self._disk_state.active:
            return self._disk_state
        if cef_fresh:
            return DownloadState(active=False, percent=0.0, source="cef")
        return self._disk_state
