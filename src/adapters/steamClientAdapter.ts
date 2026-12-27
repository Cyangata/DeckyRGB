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

const ACTIVE_STATES = new Set([
  "downloading",
  "staging",
  "preallocating",
  "verifying",
  "patching",
  "committing",
]);

const PAUSED_OR_STOPPED_STATES = new Set([
  "paused",
  "suspended",
  "none",
  "idle",
  "stopping",
  "queued",
  "scheduled",
  "unscheduled",
  "complete",
  "finished",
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
        const isPausedState =
          rawPaused ||
          stateStr.includes("pause") ||
          stateStr.includes("suspend") ||
          PAUSED_OR_STOPPED_STATES.has(stateStr);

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

        const stateIndicatesActive = ACTIVE_STATES.has(stateStr);
        const bytesIndicateActive = toTotal > 0 && doneTotal < toTotal;
        const rateIndicatesActive = netRate > 0 || discRate > 0;

        // When a game launches in Gaming Mode, Steam may keep bytes/appid populated while
        // setting paused=true, update_state="Suspended"/"Paused"/"None", or dropping both rates to 0.
        const explicitlyPaused =
          rawPaused ||
          stateStr.includes("pause") ||
          stateStr.includes("suspend") ||
          (bytesIndicateActive && !stateIndicatesActive && !rateIndicatesActive);

        const active =
          !isPausedState &&
          !explicitlyPaused &&
          (stateIndicatesActive || ((appid > 0 || rateIndicatesActive) && (bytesIndicateActive || pct < 100))) &&
          (stateIndicatesActive || bytesIndicateActive || rateIndicatesActive);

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

    // Keep backend CEF lease alive during slow staging phases (only while actively downloading)
    heartbeatTimer = setInterval(() => {
      if (latestActive) {
        onUpdate(latestActive, latestPct, false);
      }
    }, 3000);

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
