import React from "react";
import { addEventListener, callable, removeEventListener, toaster } from "@decky/api";
import { Navigation, Router } from "@decky/ui";
import {
  DECKYRGB_RESTART_TOAST_LOGO_DATA_URI,
  DECKYRGB_TOAST_LOGO_DATA_URI,
} from "../assets/logoDataUri";
import type {
  DeckyRGBState,
  EngineUpdateCheckResult,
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
const _notifySteamExit = callable<[], { ok: boolean }>("notify_steam_exit");
const _notifyGameActivity = callable<[running: boolean], { ok: boolean }>("notify_game_activity");
const _retrySetup = callable<[], DeckyRGBState>("retry_setup");
const _rescanDevices = callable<[], DeckyRGBState>("rescan_devices");
const _updateSettings = callable<[patch: Record<string, unknown>], DeckyRGBState>("update_settings");
const _updateDevice = callable<[device_id: string, patch: Record<string, unknown>], DeckyRGBState>("update_device");
const _setLivePreview = callable<[enabled: boolean], Record<string, string[]>>("set_live_preview");
const _reportSteamDownload = callable<[active: boolean, percent: number, paused?: boolean], { ok: boolean }>("report_steam_download");
const _checkPluginUpdate = callable<[], PluginUpdateCheckResult>("check_plugin_update");
const _checkEngineUpdate = callable<[], EngineUpdateCheckResult>("check_engine_update");
const _startLocalSendExport = callable<[], DeckyRGBState>("start_localsend_export");
const _startLocalSendImport = callable<[], DeckyRGBState>("start_localsend_import");
const _stopLocalSendSession = callable<[], DeckyRGBState>("stop_localsend_session");
const _sendLocalSendToPeer = callable<
  [peer_id: string],
  { ok: boolean; error?: string; state: DeckyRGBState }
>("send_localsend_to_peer");
const _applyLocalSendImport = callable<[], { ok: boolean; error?: string; state: DeckyRGBState }>(
  "apply_localsend_import"
);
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
const _addVirtualDevice = callable<[device_type: string, led_count?: number], DeckyRGBState>(
  "add_virtual_device"
);
const _clearVirtualDevices = callable<[], DeckyRGBState>("clear_virtual_devices");

export const DeckyRGBApi = {
  getState: () => withTimeout(_getState()),
  setLanguage: (lang: string) => withTimeout(_setLanguage(lang)),
  notifySessionReady: () => withTimeout(_notifySessionReady(), 25000),
  notifySteamExit: () => withTimeout(_notifySteamExit(), 3000),
  notifyGameActivity: (running: boolean) => withTimeout(_notifyGameActivity(running), 5000),
  retrySetup: () => withTimeout(_retrySetup(), 60000),
  rescanDevices: () => withTimeout(_rescanDevices(), 30000),
  updateSettings: (patch: Record<string, unknown>) => withTimeout(_updateSettings(patch)),
  updateDevice: (deviceId: string, patch: Record<string, unknown>) =>
    withTimeout(_updateDevice(deviceId, patch)),
  setLivePreview: (enabled: boolean) => withTimeout(_setLivePreview(enabled), 5000),
  reportSteamDownload: (active: boolean, percent: number, paused = false) =>
    withTimeout(_reportSteamDownload(active, percent, paused), 5000),
  checkPluginUpdate: () => withTimeout(_checkPluginUpdate(), 20000),
  checkEngineUpdate: () => withTimeout(_checkEngineUpdate(), 15000),
  startLocalSendExport: () => withTimeout(_startLocalSendExport(), 15000),
  startLocalSendImport: () => withTimeout(_startLocalSendImport(), 15000),
  stopLocalSendSession: () => withTimeout(_stopLocalSendSession(), 10000),
  sendLocalSendToPeer: (peerId: string) => withTimeout(_sendLocalSendToPeer(peerId), 45000),
  applyLocalSendImport: () => withTimeout(_applyLocalSendImport(), 15000),
  applyPluginUpdate: () => withTimeout(_applyPluginUpdate(), 1800000),
  softRestartSteam: () => withTimeout(_softRestartSteam(), 8000),
  installOrUpdateEngine: (version?: string | null) =>
    withTimeout(_installOrUpdateEngine(version ?? null), 1800000),
  uninstallEngine: () => withTimeout(_uninstallEngine(), 30000),
  rollbackEngine: (targetVersion?: string | null) =>
    withTimeout(_rollbackEngine(targetVersion ?? null), 45000),
  addVirtualDevice: (deviceType: string, ledCount = 0) =>
    withTimeout(_addVirtualDevice(deviceType, ledCount), 10000),
  clearVirtualDevices: () => withTimeout(_clearVirtualDevices(), 10000),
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

const DECKYRGB_TOAST_STYLE_ID = "deckyrgb-easter-toast-style";
const DECKYRGB_TOAST_CSS = `
.DeckyGamepadUIPopupToast.deckyrgb-easter-toast {
  overflow: hidden !important;
}
.DeckyGamepadUIPopupToast.deckyrgb-easter-toast > div:first-child {
  overflow: hidden !important;
  flex-shrink: 0 !important;
  align-self: stretch !important;
  height: auto !important;
  aspect-ratio: 1 / 1;
  padding: 0 !important;
  margin: 0 !important;
  border-radius: 0 !important;
}
.DeckyGamepadUIPopupToast.deckyrgb-easter-toast > div:first-child > img {
  width: 100% !important;
  height: 100% !important;
  object-fit: cover !important;
  display: block !important;
  border-radius: 0 !important;
}
.DeckyGamepadUIQAMToast.deckyrgb-easter-toast > div > div:first-child {
  overflow: hidden !important;
  flex-shrink: 0 !important;
}
.DeckyGamepadUIQAMToast.deckyrgb-easter-toast > div > div:first-child > img {
  width: 100% !important;
  height: 100% !important;
  object-fit: cover !important;
  display: block !important;
}
`;

function injectDeckyRGBToastCss(doc: Document | null | undefined): void {
  try {
    if (!doc || !doc.head) return;
    let styleEl = doc.getElementById(DECKYRGB_TOAST_STYLE_ID) as HTMLStyleElement | null;
    if (!styleEl) {
      styleEl = doc.createElement("style");
      styleEl.id = DECKYRGB_TOAST_STYLE_ID;
      doc.head.appendChild(styleEl);
    }
    if (styleEl.textContent !== DECKYRGB_TOAST_CSS) {
      styleEl.textContent = DECKYRGB_TOAST_CSS;
    }
  } catch {
    // Graceful no-op if a window document is inaccessible
  }
}

function ensureToastCssInAllSteamWindows(): void {
  injectDeckyRGBToastCss(document);
  try {
    const winStore = (
      Router as unknown as {
        WindowStore?: {
          GamepadUIMainWindowInstance?: { BrowserWindow?: { document?: Document } };
          SteamUIWindows?: Array<{ BrowserWindow?: { document?: Document } }>;
        };
      }
    )?.WindowStore;
    injectDeckyRGBToastCss(winStore?.GamepadUIMainWindowInstance?.BrowserWindow?.document);
    if (Array.isArray(winStore?.SteamUIWindows)) {
      for (const w of winStore.SteamUIWindows) {
        injectDeckyRGBToastCss(w?.BrowserWindow?.document);
      }
    }
  } catch {
    // Ignore
  }
}

export function showPluginUpdatedToast(title: string, body: string): void {
  try {
    ensureToastCssInAllSteamWindows();
    const logoNode = React.createElement("img", {
      src: DECKYRGB_RESTART_TOAST_LOGO_DATA_URI,
      alt: "Restart",
      ref: (el: HTMLImageElement | null) => {
        if (el?.ownerDocument) {
          injectDeckyRGBToastCss(el.ownerDocument);
        }
      },
      style: {
        width: "100%",
        height: "100%",
        objectFit: "cover",
        display: "block",
      },
    });

    toaster.toast({
      title,
      body,
      logo: logoNode,
      className: "deckyrgb-easter-toast",
      duration: 6000,
    });
  } catch {
    showNativeToast(title, body);
  }
}

export function showGalaxiaGataEasterEggToast(): void {
  try {
    ensureToastCssInAllSteamWindows();
    const logoNode = React.createElement("img", {
      src: DECKYRGB_TOAST_LOGO_DATA_URI,
      alt: "DeckyRGB",
      ref: (el: HTMLImageElement | null) => {
        if (el?.ownerDocument) {
          injectDeckyRGBToastCss(el.ownerDocument);
        }
      },
      style: {
        width: "100%",
        height: "100%",
        objectFit: "cover",
        display: "block",
      },
    });

    toaster.toast({
      title: "DeckyRGB",
      body: "Hecho por GalaxiaGata ❤︎.",
      logo: logoNode,
      className: "deckyrgb-easter-toast",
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

export function subscribeLiveLeds(cb: (payload: Record<string, string[]>) => void): () => void {
  const listener = (payload: Record<string, string[]>) => {
    try {
      if (payload && typeof payload === "object") {
        cb(payload);
      }
    } catch {
      // Isolate callback failures
    }
  };
  addEventListener("deckyrgb_live_leds", listener);
  return () => removeEventListener("deckyrgb_live_leds", listener);
}
