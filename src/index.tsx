import React from "react";
import { definePlugin } from "@decky/api";
import {
  DeckyRGBApi,
  showNativeToast,
  subscribeToastEvents,
} from "./adapters/deckyApiAdapter";
import {
  detectSystemLanguage,
  subscribeGameLifetime,
  subscribeSteamDownloads,
} from "./adapters/steamClientAdapter";
import { setLocale } from "./i18n/i18n";
import { MainPanel } from "./views/MainPanel";

const QamBulbIcon: React.FC = () => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
    <path d="M12 2.25a7.25 7.25 0 0 0-4.27 13.11c.52.38.86.96.95 1.6l.06.42c.1.68.68 1.18 1.37 1.18h3.78c.69 0 1.27-.5 1.37-1.18l.06-.42c.09-.64.43-1.22.95-1.6A7.25 7.25 0 0 0 12 2.25Zm0 3.75a3.5 3.5 0 0 1 2.13 6.28 1.5 1.5 0 0 0-.59 1.19v.53h-3.08v-.53a1.5 1.5 0 0 0-.59-1.19A3.5 3.5 0 0 1 12 6Zm-2.5 13.75a.85.85 0 0 0 0 1.7h5a.85.85 0 0 0 0-1.7h-5Zm1 2.4a.75.75 0 0 0 0 1.5h3a.75.75 0 0 0 0-1.5h-3Z" />
  </svg>
);

export default definePlugin(() => {
  // 1. Auto-detect SteamOS / system language and unconditionally notify backend that Steam UI session is ready
  detectSystemLanguage()
    .then((rawLang) => {
      const normalized = setLocale(rawLang);
      return DeckyRGBApi.setLanguage(normalized);
    })
    .catch(() => {});
  DeckyRGBApi.notifySessionReady().catch(() => {});

  // 2. Global Steam download progress listener (stays active even when QAM is closed)
  const unsubDownloads = subscribeSteamDownloads((active, percent, paused) => {
    DeckyRGBApi.reportSteamDownload(active, percent, paused).catch(() => {});
  });

  // 2b. Zero-polling game launch/exit listener to immediately catch game-launch download pauses
  const unsubGameLifetime = subscribeGameLifetime((running) => {
    DeckyRGBApi.notifyGameActivity(running).catch(() => {});
  });

  // 3. Global Toast listener for background alerts (0°C sensor fault, auto-rollback)
  const unsubToasts = subscribeToastEvents((payload) => {
    showNativeToast(payload.title, payload.body);
  });

  // 4. Black out RGB immediately when Steam client exits
  const handleBeforeUnload = () => {
    DeckyRGBApi.notifySteamExit().catch(() => {});
  };
  try {
    window.addEventListener("beforeunload", handleBeforeUnload);
  } catch {
    // Non-fatal in headless environments
  }

  return {
    name: "DeckyRGB",
    content: <MainPanel />,
    icon: <QamBulbIcon />,
    onDismount() {
      try {
        window.removeEventListener("beforeunload", handleBeforeUnload);
      } catch {
        // Ignore
      }
      DeckyRGBApi.notifySteamExit().catch(() => {});
      unsubDownloads();
      unsubGameLifetime();
      unsubToasts();
    },
  };
});
