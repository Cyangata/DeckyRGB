/**
 * Defensive adapter isolating all undocumented window.SteamClient access.
 * Prevents minor Steam Client / SteamOS updates from ever crashing DeckyRGB.
 */

interface SteamDownloadOverview {
  update_appid?: number;
  update_state?: string;
  overall_percent_complete?: number;
  paused?: boolean;
  update_bytes_downloaded?: number;
  update_bytes_to_download?: number;
  update_bytes_processed?: number;
  update_bytes_to_process?: number;
  overall_bytes_processed?: number;
  overall_bytes_to_process?: number;
  update_network_bytes_per_second?: number;
  update_disc_bytes_per_second?: number;
}

interface Unregisterable {
  unregister?: () => void;
}

interface SteamClientGlobal {
  Downloads?: {
    RegisterForDownloadOverview?: (cb: (overview: SteamDownloadOverview) => void) => Unregisterable;
  };
  Settings?: {
    GetCurrentLanguage?: () => Promise<string>;
  };
}

interface LocalizationManagerGlobal {
  m_rgLocalesToUse?: string[];
}

const ACTIVE_STATE_KEYWORDS = [
  "download",
  "descarg",
  "stag",
  "prealloc",
  "alloc",
  "verify",
  "verific",
  "patch",
  "commit",
  "updat",
  "actualiz",
  "transfer",
  "unpack",
  "install",
  "instal",
  "starting",
  "running",
  "moving",
  "moviend",
];

const PAUSED_EXPLICIT_KEYWORDS = [
  "pause",
  "paus",
  "suspend",
  "deten",
];

const STOPPED_STATES = new Set([
  "none",
  "idle",
  "stopping",
  "queued",
  "scheduled",
  "unscheduled",
  "complete",
  "finished",
  "ninguno",
  "en cola",
  "programado",
  "completado",
]);

function getSteamClient(): SteamClientGlobal | undefined {
  try {
    return (window as unknown as { SteamClient?: SteamClientGlobal }).SteamClient;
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
  let heartbeatTimer: ReturnType<typeof setInterval> | null = null;

  try {
    const sc = getSteamClient();
    const registerFn = sc?.Downloads?.RegisterForDownloadOverview;
    if (typeof registerFn !== "function") {
      return () => {};
    }

    const handle = registerFn((overview: SteamDownloadOverview) => {
      try {
        if (!overview || typeof overview !== "object") {
          latestActive = false;
          latestPct = 0;
          latestPaused = false;
          onUpdate(false, 0, false);
          return;
        }

        const rawPaused = Boolean(overview.paused);
        const stateStr = String(overview.update_state ?? "").trim().toLowerCase();
        const isExplicitPauseText = PAUSED_EXPLICIT_KEYWORDS.some((kw) => stateStr.includes(kw));
        const isStoppedState = stateStr.length > 0 && STOPPED_STATES.has(stateStr);

        const appid = Number(overview.update_appid ?? 0);
        const netRate = Number(overview.update_network_bytes_per_second ?? 0);
        const discRate = Number(overview.update_disc_bytes_per_second ?? 0);

        const toTotal =
          Number(overview.overall_bytes_to_process ?? 0) ||
          Number(overview.update_bytes_to_download ?? 0) ||
          Number(overview.update_bytes_to_process ?? 0);
        const doneTotal =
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

        const stateIndicatesActive =
          stateStr.length > 0 &&
          !isExplicitPauseText &&
          !isStoppedState &&
          ACTIVE_STATE_KEYWORDS.some((kw) => stateStr.includes(kw));
        const bytesIndicateActive = toTotal > 0 && doneTotal < toTotal;
        const rateIndicatesActive = netRate > 0 || discRate > 0;

        // Only signal explicit pause when Steam actually reports paused/suspended, OR when
        // an active download drops into a stopped state (none/queued/idle) with zero throughput.
        const explicitlyPaused =
          rawPaused ||
          isExplicitPauseText ||
          (latestActive && isStoppedState && !rateIndicatesActive && !bytesAdvancing);

        const active =
          !explicitlyPaused &&
          !isStoppedState &&
          (stateIndicatesActive ||
            rateIndicatesActive ||
            bytesAdvancing ||
            (appid > 0 && bytesIndicateActive && pct < 100));

        const nextActive = active;
        const nextPct = active ? Math.max(1, Math.min(99.5, pct)) : 0;
        const nextPaused = !active && explicitlyPaused;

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

    // Keep backend CEF lease alive during slow staging phases (within 3s idle window)
    heartbeatTimer = setInterval(() => {
      if (latestActive) {
        onUpdate(latestActive, latestPct, false);
      }
    }, 2000);

    return () => {
      if (heartbeatTimer) {
        clearInterval(heartbeatTimer);
      }
      try {
        handle?.unregister?.();
      } catch {
        // Ignore cleanup errors on Steam UI teardown
      }
    };
  } catch {
    if (heartbeatTimer) {
      clearInterval(heartbeatTimer);
    }
    return () => {};
  }
}
