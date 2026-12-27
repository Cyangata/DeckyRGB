import React from "react";
import { addEventListener, callable, removeEventListener, toaster } from "@decky/api";
import { Navigation, Router } from "@decky/ui";
import { DECKYRGB_LOGO_DATA_URI } from "../assets/logoDataUri";
import type {
  DeckyRGBState,
  PluginUpdateCheckResult,
  ToastEventPayload,
} from "../types/models";

const RPC_TIMEOUT_MS = 15000;
export const GALAXIAGATA_STEAM_URL = "https://steamcommunity.com/id/galaxiagata/";

function withTimeout<T>(promise: Promise<T>, ms = RPC_TIMEOUT_MS): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("DeckyRGB RPC timeout")), ms);
    promise
      .then((val) => {
        clearTimeout(timer);
        resolve(val);
      })
      .catch((err) => {
        clearTimeout(timer);
        reject(err);
      });
  });
}

const _getState = callable<[], DeckyRGBState>("get_state");
const _setLanguage = callable<[lang: string], { ok: boolean; language: string }>("set_language");
const _notifySessionReady = callable<[], DeckyRGBState>("notify_session_ready");
const _retrySetup = callable<[], DeckyRGBState>("retry_setup");
const _rescanDevices = callable<[], DeckyRGBState>("rescan_devices");
const _updateSettings = callable<[patch: Record<string, unknown>], DeckyRGBState>("update_settings");
const _updateDevice = callable<[device_id: string, patch: Record<string, unknown>], DeckyRGBState>("update_device");
const _reportSteamDownload = callable<[active: boolean, percent: number], { ok: boolean }>("report_steam_download");
const _checkPluginUpdate = callable<[], PluginUpdateCheckResult>("check_plugin_update");
const _applyPluginUpdate = callable<[], { ok: boolean; version?: string; error?: string }>("apply_plugin_update");
const _softRestartSteam = callable<[], { ok: boolean; reloading_loader?: boolean }>("soft_restart_steam");
const _installOrUpdateEngine = callable<
  [version?: string | null],
  { result: { ok: boolean; version?: string; error?: string }; state: DeckyRGBState }
>("install_or_update_engine");
const _uninstallEngine = callable<
  [],
  { result: { ok: boolean; error?: string }; state: DeckyRGBState }
>("uninstall_engine");
const _rollbackEngine = callable<
  [target_version?: string | null],
  { result: { ok: boolean; version?: string; error?: string }; state: DeckyRGBState }
>("rollback_engine");

export const DeckyRGBApi = {
  getState: () => withTimeout(_getState()),
  setLanguage: (lang: string) => withTimeout(_setLanguage(lang)),
  notifySessionReady: () => withTimeout(_notifySessionReady(), 25000),
  retrySetup: () => withTimeout(_retrySetup(), 60000),
  rescanDevices: () => withTimeout(_rescanDevices(), 30000),
  updateSettings: (patch: Record<string, unknown>) => withTimeout(_updateSettings(patch)),
  updateDevice: (deviceId: string, patch: Record<string, unknown>) =>
    withTimeout(_updateDevice(deviceId, patch)),
  reportSteamDownload: (active: boolean, percent: number) =>
    withTimeout(_reportSteamDownload(active, percent), 5000),
  checkPluginUpdate: () => withTimeout(_checkPluginUpdate(), 20000),
  applyPluginUpdate: () => withTimeout(_applyPluginUpdate(), 1800000),
  softRestartSteam: () => withTimeout(_softRestartSteam(), 8000),
  installOrUpdateEngine: (version?: string | null) =>
    withTimeout(_installOrUpdateEngine(version ?? null), 1800000),
  uninstallEngine: () => withTimeout(_uninstallEngine(), 30000),
  rollbackEngine: (targetVersion?: string | null) =>
    withTimeout(_rollbackEngine(targetVersion ?? null), 45000),
};

export function showNativeToast(title: string, body: string): void {
  try {
    toaster.toast({
      title,
      body,
      duration: 5000,
    });
  } catch {
    // Graceful no-op if Decky toaster API changes in a future build
  }
}

export function triggerSteamSoftRestart(): boolean {
  try {
    Navigation.CloseSideMenus?.();
  } catch {
    // Ignore if side menus are already closed
  }

  try {
    const globalClient = (
      window as unknown as {
        SteamClient?: { User?: { StartRestart?: (force?: boolean) => void } };
      }
    ).SteamClient;
    if (typeof globalClient?.User?.StartRestart === "function") {
      globalClient.User.StartRestart(false);
      return true;
    }

    const mainWin = (
      Router as unknown as {
        WindowStore?: {
          GamepadUIMainWindowInstance?: {
            SteamClient?: { User?: { StartRestart?: (force?: boolean) => void } };
          };
        };
      }
    )?.WindowStore?.GamepadUIMainWindowInstance;
    if (typeof mainWin?.SteamClient?.User?.StartRestart === "function") {
      mainWin.SteamClient.User.StartRestart(false);
      return true;
    }
  } catch {
    // Fallback below
  }

  try {
    window.open("steam://restart");
    return true;
  } catch {
    return false;
  }
}

interface SteamWindowLike {
  NavigateToSteamWeb?: (url: string) => void;
  Navigator?: {
    ExternalWeb?: (url: string) => void;
  };
  SteamClient?: {
    Window?: {
      BringToFront?: () => void;
    };
  };
}

export function openGalaxiaGataSteamProfile(): void {
  try {
    Navigation.CloseSideMenus?.();
  } catch {
    // Ignore if side menus are already closed
  }

  try {
    const winStore = (
      Router as unknown as {
        WindowStore?: {
          GamepadUIMainWindowInstance?: SteamWindowLike;
          SteamUIWindows?: SteamWindowLike[];
        };
      }
    )?.WindowStore;

    const focusedWin = (
      window as unknown as {
        SteamUIStore?: { GetFocusedWindowInstance?: () => SteamWindowLike | undefined };
      }
    ).SteamUIStore?.GetFocusedWindowInstance?.();

    const candidates: SteamWindowLike[] = [];
    if (winStore?.GamepadUIMainWindowInstance) {
      candidates.push(winStore.GamepadUIMainWindowInstance);
    }
    if (Array.isArray(winStore?.SteamUIWindows)) {
      for (const w of winStore.SteamUIWindows) {
        if (w && !candidates.includes(w)) {
          candidates.push(w);
        }
      }
    }
    if (focusedWin && !candidates.includes(focusedWin)) {
      candidates.push(focusedWin);
    }

    // 1. Prefer Steam's native integrated Steam Community view (works in Gaming Mode & Desktop Steam main window)
    for (const candidate of candidates) {
      if (typeof candidate?.NavigateToSteamWeb === "function") {
        candidate.SteamClient?.Window?.BringToFront?.();
        candidate.NavigateToSteamWeb(GALAXIAGATA_STEAM_URL);
        return;
      }
    }

    // 2. Next prefer Steam's integrated CEF browser tab on any main Steam window
    for (const candidate of candidates) {
      if (typeof candidate?.Navigator?.ExternalWeb === "function") {
        candidate.SteamClient?.Window?.BringToFront?.();
        candidate.Navigator.ExternalWeb(GALAXIAGATA_STEAM_URL);
        return;
      }
    }

    // 3. Standard Decky Navigation helpers
    if (typeof Navigation?.NavigateToSteamWeb === "function") {
      Navigation.NavigateToSteamWeb(GALAXIAGATA_STEAM_URL);
      return;
    }
    if (typeof Navigation?.NavigateToExternalWeb === "function") {
      Navigation.NavigateToExternalWeb(GALAXIAGATA_STEAM_URL);
      return;
    }
  } catch {
    // Fallback below
  }

  try {
    window.open(`steam://openurl/${GALAXIAGATA_STEAM_URL}`);
  } catch {
    // Ignore
  }
}

export function showGalaxiaGataEasterEggToast(): void {
  try {
    const imgNode = React.createElement("img", {
      src: DECKYRGB_LOGO_DATA_URI,
      alt: "DeckyRGB",
      style: {
        width: "34px",
        height: "34px",
        maxWidth: "34px",
        maxHeight: "34px",
        objectFit: "contain",
        borderRadius: "8px",
        display: "block",
        flexShrink: 0,
      },
    });
    const logoNode = React.createElement(
      "div",
      {
        style: {
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: "6px 0px 6px 10px",
          boxSizing: "border-box",
          flexShrink: 0,
        },
      },
      imgNode
    );

    toaster.toast({
      title: "DeckyRGB",
      body: "Hecho por GalaxiaGata ❤︎.",
      logo: logoNode,
      duration: 5500,
      onClick: () => openGalaxiaGataSteamProfile(),
    });
  } catch {
    showNativeToast("DeckyRGB", "Hecho por GalaxiaGata ❤︎.");
  }
}

export function subscribeStateUpdates(cb: (state: DeckyRGBState) => void): () => void {
  const listener = (payload: DeckyRGBState) => {
    try {
      cb(payload);
    } catch {
      // Isolate callback failures
    }
  };
  addEventListener("deckyrgb_state", listener);
  return () => removeEventListener("deckyrgb_state", listener);
}

export function subscribeToastEvents(cb: (payload: ToastEventPayload) => void): () => void {
  const listener = (payload: ToastEventPayload) => {
    try {
      cb(payload);
    } catch {
      // Isolate callback failures
    }
  };
  addEventListener("deckyrgb_toast", listener);
  return () => removeEventListener("deckyrgb_toast", listener);
}
