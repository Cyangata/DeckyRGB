/**
 * Defensive adapter isolating all undocumented window.SteamClient access.
 * Prevents minor Steam Client / SteamOS updates from ever crashing DeckyRGB.
 */

import { Router } from "@decky/ui";

interface SteamDownloadProgressEntry {
  bytes_in_progress?: number;
  bytes_total?: number;
  estimated_time_remaining_sec?: number;
}

interface SteamDownloadOverview {
  remote_client_id?: string | number;
  update_appid?: number;
  update_state?: string;
  update_state_flags?: number;
  overall_percent_complete?: number;
  paused?: boolean;
  progress?: SteamDownloadProgressEntry[];
  update_bytes_downloaded?: number;
  update_bytes_to_download?: number;
  update_bytes_processed?: number;
  update_bytes_to_process?: number;
  overall_bytes_processed?: number;
  overall_bytes_to_process?: number;
  update_network_bytes_per_second?: number;
  update_disc_bytes_per_second?: number;
}

interface AppLifetimeNotification {
  unAppID?: number;
  nInstanceID?: number;
  bRunning?: boolean;
}

interface Unregisterable {
  unregister?: () => void;
}

interface SteamClientGlobal {
  Downloads?: {
    RegisterForDownloadOverview?: (cb: (overview: SteamDownloadOverview) => void) => Unregisterable;
  };
  GameSessions?: {
    RegisterForAppLifetimeNotifications?: (
      cb: (data: AppLifetimeNotification) => void
    ) => Unregisterable;
  };
  Settings?: {
    GetCurrentLanguage?: () => Promise<string>;
  };
}

interface LocalizationManagerGlobal {
  m_rgLocalesToUse?: string[];
}

// Explicit active transfer phases (intentionally omits generic "updat" so "Update Queued" never false-triggers)
const ACTIVE_STATE_KEYWORDS = [
  "downloading",
  "descargando",
  "staging",
  "preallocating",
  "preasignando",
  "allocating",
  "verifying",
  "verificando",
  "patching",
  "parcheando",
  "committing",
  "unpacking",
  "descomprimiendo",
  "installing",
  "instalando",
  "transferring",
  "transfiriendo",
  "moving",
  "moviendo",
  "running update",
  "update running",
];

// Disk/CPU-bound phases where network rate is legitimately 0 B/s
const DISK_PHASE_KEYWORDS = [
  "preallocating",
  "preasignando",
  "allocating",
  "verifying",
  "verificando",
  "patching",
  "parcheando",
  "committing",
  "unpacking",
  "descomprimiendo",
  "installing",
  "instalando",
  "staging",
  "moving",
  "moviendo",
];

const PAUSED_EXPLICIT_KEYWORDS = [
  "pause",
  "paus",
  "suspend",
  "deten",
  "cancel",
];

const STOPPED_KEYWORDS = [
  "none",
  "ninguno",
  "idle",
  "inactivo",
  "stopping",
  "deteniendo",
  "queued",
  "en cola",
  "scheduled",
  "programado",
  "unscheduled",
  "complete",
  "completado",
  "finished",
  "finalizado",
  "required",
  "requerida",
];

const ZERO_THROUGHPUT_STALL_MS = 3000;
const SILENT_CEF_TIMEOUT_MS = 4500;
const STATE_FLAG_UPDATE_PAUSED = 512;

function getSteamClient(): SteamClientGlobal | undefined {
  try {
    const direct = (window as unknown as { SteamClient?: SteamClientGlobal }).SteamClient;
    if (direct) return direct;
  } catch {
    // Fall through
  }
  try {
    const mainWin = (
      Router as unknown as {
        WindowStore?: {
          GamepadUIMainWindowInstance?: { SteamClient?: SteamClientGlobal };
        };
      }
    )?.WindowStore?.GamepadUIMainWindowInstance;
    return mainWin?.SteamClient;
  } catch {
    return undefined;
  }
}

export async function detectSystemLanguage(): Promise<string> {
  try {
    const sc = getSteamClient();
    if (sc?.Settings?.GetCurrentLanguage) {
      const steamLang = await sc.Settings.GetCurrentLanguage();
      if (typeof steamLang === "string" && steamLang.trim().length > 0) {
        return steamLang.trim();
      }
    }
  } catch {
    // Fall through safely to LocalizationManager / navigator.language
  }

  try {
    const locMgr = (window as unknown as { LocalizationManager?: LocalizationManagerGlobal })
      .LocalizationManager;
    const firstLocale = locMgr?.m_rgLocalesToUse?.[0];
    if (typeof firstLocale === "string" && firstLocale.trim().length > 0) {
      return firstLocale.trim();
    }
  } catch {
    // Fall through safely
  }

  try {
    if (typeof navigator !== "undefined" && typeof navigator.language === "string") {
      return navigator.language;
    }
  } catch {
    // Ignore
  }

  return "en";
}

export function subscribeSteamDownloads(
  onUpdate: (active: boolean, percent: number, paused: boolean) => void
): () => void {
  let latestActive = false;
  let latestPct = 0;
  let latestPaused = false;
  let prevDoneBytes = 0;
  let prevAppId = 0;
  let lastOverviewMono = 0;
  let lastRealActivityMono = 0;
  let lastWasDiskPhase = false;
  let watchdogTimer: ReturnType<typeof setInterval> | null = null;

  const stopWatchdog = () => {
    if (watchdogTimer !== null) {
      clearInterval(watchdogTimer);
      watchdogTimer = null;
    }
  };

  const ensureWatchdog = () => {
    if (watchdogTimer !== null) return;
    // Runs ONLY while a download is active (0% CPU when idle)
    watchdogTimer = setInterval(() => {
      if (!latestActive) {
        stopWatchdog();
        return;
      }
      const now = performance.now();
      const silentTooLong = lastOverviewMono > 0 && now - lastOverviewMono >= SILENT_CEF_TIMEOUT_MS;
      const stalledTooLong =
        !lastWasDiskPhase &&
        lastRealActivityMono > 0 &&
        now - lastRealActivityMono >= ZERO_THROUGHPUT_STALL_MS;

      if (silentTooLong || stalledTooLong) {
        latestActive = false;
        latestPct = 0;
        latestPaused = true;
        stopWatchdog();
        onUpdate(false, 0, true);
        return;
      }

      // Only refresh backend lease while Steam CEF is genuinely active & non-stalled
      onUpdate(latestActive, latestPct, false);
    }, 1000);
  };

  try {
    const sc = getSteamClient();
    const registerFn = sc?.Downloads?.RegisterForDownloadOverview;
    if (typeof registerFn !== "function") {
      return () => {};
    }

    const handle = registerFn((overview: SteamDownloadOverview) => {
      try {
        const now = performance.now();
        lastOverviewMono = now;

        if (!overview || typeof overview !== "object") {
          latestActive = false;
          latestPct = 0;
          latestPaused = false;
          stopWatchdog();
          onUpdate(false, 0, false);
          return;
        }

        // Ignore remote LAN PC download overviews (only "0" / "" / undefined represents the local machine)
        if (
          overview.remote_client_id !== undefined &&
          overview.remote_client_id !== null &&
          String(overview.remote_client_id).trim() !== "" &&
          String(overview.remote_client_id).trim() !== "0"
        ) {
          return;
        }

        const stateFlags = Number(overview.update_state_flags ?? 0);
        const flagPaused = Number.isFinite(stateFlags) && (stateFlags & STATE_FLAG_UPDATE_PAUSED) !== 0;
        const rawPaused = Boolean(overview.paused) || flagPaused;
        const stateStr = String(overview.update_state ?? "").trim().toLowerCase();
        const isExplicitPauseText = PAUSED_EXPLICIT_KEYWORDS.some((kw) => stateStr.includes(kw));
        const isStoppedState =
          stateStr.length > 0 && STOPPED_KEYWORDS.some((kw) => stateStr.includes(kw));

        const appid = Number(overview.update_appid ?? 0);
        const netRate = Number(overview.update_network_bytes_per_second ?? 0);
        const discRate = Number(overview.update_disc_bytes_per_second ?? 0);

        let progDone = 0;
        let progTotal = 0;
        if (Array.isArray(overview.progress)) {
          for (const entry of overview.progress) {
            if (!entry || typeof entry !== "object") continue;
            const bt = Number(entry.bytes_total ?? 0);
            const bp = Number(entry.bytes_in_progress ?? 0);
            if (Number.isFinite(bt) && bt > 0) {
              progTotal += bt;
              if (Number.isFinite(bp) && bp > 0) {
                progDone += Math.min(bp, bt);
              }
            }
          }
        }

        const toTotal =
          progTotal ||
          Number(overview.overall_bytes_to_process ?? 0) ||
          Number(overview.update_bytes_to_download ?? 0) ||
          Number(overview.update_bytes_to_process ?? 0);
        const doneTotal =
          progDone ||
          Number(overview.overall_bytes_processed ?? 0) ||
          Number(overview.update_bytes_downloaded ?? 0) ||
          Number(overview.update_bytes_processed ?? 0);

        const rawPct = Number(overview.overall_percent_complete ?? 0);
        let pct = Number.isFinite(rawPct) && rawPct > 0 ? rawPct : 0;
        if (pct <= 0 && toTotal > 0) {
          pct = (doneTotal / toTotal) * 100;
        }
        pct = Math.max(0, Math.min(100, pct));

        const bytesAdvancing = appid > 0 && appid === prevAppId && doneTotal > prevDoneBytes;
        prevDoneBytes = doneTotal;
        prevAppId = appid;

        const isDiskPhase =
          stateStr.length > 0 &&
          !isExplicitPauseText &&
          !isStoppedState &&
          DISK_PHASE_KEYWORDS.some((kw) => stateStr.includes(kw));
        const stateIndicatesActive =
          stateStr.length > 0 &&
          !isExplicitPauseText &&
          !isStoppedState &&
          ACTIVE_STATE_KEYWORDS.some((kw) => stateStr.includes(kw));
        const rateIndicatesActive = netRate > 0 || discRate > 0;
        const hasRealActivity = rateIndicatesActive || bytesAdvancing || isDiskPhase;

        lastWasDiskPhase = isDiskPhase;
        if (hasRealActivity) {
          lastRealActivityMono = now;
        } else if (!latestActive && stateIndicatesActive) {
          // Allow a brief 3s startup grace window when a transfer first enters "Downloading"
          lastRealActivityMono = now;
        }

        const stalledAtZero =
          !hasRealActivity &&
          lastRealActivityMono > 0 &&
          now - lastRealActivityMono >= ZERO_THROUGHPUT_STALL_MS;

        // Signal explicit pause when Steam flags paused/suspended, drops to stopped/empty at 0 rate,
        // or stalls at 0 B/s network & 0 B/s disk for >= 3 seconds.
        const explicitlyPaused =
          rawPaused ||
          isExplicitPauseText ||
          stalledAtZero ||
          (latestActive && (isStoppedState || stateStr === "") && !hasRealActivity);

        const active =
          !explicitlyPaused &&
          !isStoppedState &&
          (hasRealActivity || (stateIndicatesActive && !stalledAtZero));

        const nextActive = active;
        const nextPct = active ? Math.max(1, Math.min(99.5, pct)) : 0;
        const nextPaused = !active && explicitlyPaused;

        if (nextActive) {
          ensureWatchdog();
        } else {
          stopWatchdog();
        }

        // Deduplicate unchanged idle updates to avoid needless RPC traffic
        if (
          nextActive !== latestActive ||
          nextPaused !== latestPaused ||
          Math.abs(nextPct - latestPct) >= 0.25
        ) {
          latestActive = nextActive;
          latestPct = nextPct;
          latestPaused = nextPaused;
          onUpdate(latestActive, latestPct, latestPaused);
        }
      } catch {
        // Never allow malformed Steam payload to crash the UI
      }
    });

    return () => {
      stopWatchdog();
      try {
        handle?.unregister?.();
      } catch {
        // Ignore cleanup errors on Steam UI teardown
      }
    };
  } catch {
    stopWatchdog();
    return () => {};
  }
}

export function subscribeGameLifetime(
  onChange: (running: boolean, appId: number) => void
): () => void {
  try {
    const sc = getSteamClient();
    const registerFn = sc?.GameSessions?.RegisterForAppLifetimeNotifications;
    if (typeof registerFn !== "function") {
      return () => {};
    }
    const handle = registerFn((data: AppLifetimeNotification) => {
      try {
        if (!data || typeof data !== "object") return;
        const appId = Number(data.unAppID ?? 0);
        const running = Boolean(data.bRunning);
        onChange(running, Number.isFinite(appId) ? appId : 0);
      } catch {
        // Isolate malformed Steam notification payloads
      }
    });
    return () => {
      try {
        handle?.unregister?.();
      } catch {
        // Ignore cleanup errors on teardown
      }
    };
  } catch {
    return () => {};
  }
}
