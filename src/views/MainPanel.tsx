import React, { useCallback, useEffect, useState } from "react";
import {
  DeckyRGBApi,
  subscribeLiveLeds,
  subscribeStateUpdates,
} from "../adapters/deckyApiAdapter";
import { SafeErrorBoundary } from "../components/common/SafeErrorBoundary";
import { AdvancedOptionsAccordion } from "../components/sections/AdvancedOptionsAccordion";
import { DeviceBasicControls } from "../components/sections/DeviceBasicControls";
import { DeviceSelectorSection } from "../components/sections/DeviceSelectorSection";
import { UpdaterAndAboutFooter } from "../components/sections/UpdaterAndAboutFooter";
import { EngineStatusBanner } from "../components/status/EngineStatusBanner";
import { PlatformNoticeBanner } from "../components/status/PlatformNoticeBanner";
import type { DeckyRGBState, DeviceConfig } from "../types/models";

const MainPanelInner: React.FC = () => {
  const [state, setState] = useState<DeckyRGBState | null>(null);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>("ALL");
  const [liveLedsByDevice, setLiveLedsByDevice] = useState<Record<string, string[]>>({});
  const [busy, setBusy] = useState<boolean>(false);

  const syncSelection = useCallback((next: DeckyRGBState) => {
    setState(next);
    const saved = next.settings.last_selected_device || "ALL";
    if (saved === "ALL" || next.devices.some((d) => d.id === saved)) {
      setSelectedDeviceId(saved);
    } else if (next.devices[0]) {
      setSelectedDeviceId(next.devices[0].id);
    } else {
      setSelectedDeviceId("ALL");
    }
  }, []);

  useEffect(() => {
    let active = true;
    DeckyRGBApi.getState()
      .then((initial) => {
        if (active) syncSelection(initial);
      })
      .catch(() => {});

    const unsub = subscribeStateUpdates((pushed) => {
      if (active) syncSelection(pushed);
    });

    const unsubLive = subscribeLiveLeds((payload) => {
      if (active) setLiveLedsByDevice(payload);
    });

    DeckyRGBApi.setLivePreview(true)
      .then((initialLeds) => {
        if (active && initialLeds && typeof initialLeds === "object") {
          setLiveLedsByDevice(initialLeds);
        }
      })
      .catch(() => {});

    // Refresh live thermal °C and download % every 2.5s only while QAM panel is open
    const pollTimer = setInterval(() => {
      DeckyRGBApi.getState()
        .then((live) => {
          if (active) setState(live);
        })
        .catch(() => {});
    }, 2500);

    return () => {
      active = false;
      clearInterval(pollTimer);
      unsub();
      unsubLive();
      DeckyRGBApi.setLivePreview(false).catch(() => {});
    };
  }, [syncSelection]);

  if (!state) {
    return null;
  }

  const handleSelectDevice = async (deviceId: string) => {
    setSelectedDeviceId(deviceId);
    try {
      const next = await DeckyRGBApi.updateSettings({ last_selected_device: deviceId });
      setState(next);
    } catch {
      // Non-critical persistence error
    }
  };

  const handleUpdateSettings = async (patch: Record<string, unknown>) => {
    try {
      const next = await DeckyRGBApi.updateSettings(patch);
      setState(next);
    } catch {
      // Handled gracefully
    }
  };

  const handleUpdateDevice = async (deviceId: string, patch: Partial<DeviceConfig>) => {
    try {
      const next = await DeckyRGBApi.updateDevice(deviceId, patch as Record<string, unknown>);
      setState(next);
    } catch {
      // Handled gracefully
    }
  };

  const handleRetrySetup = async () => {
    setBusy(true);
    try {
      const next = await DeckyRGBApi.retrySetup();
      syncSelection(next);
    } finally {
      setBusy(false);
    }
  };

  const handleRescan = async () => {
    setBusy(true);
    try {
      const next = await DeckyRGBApi.rescanDevices();
      syncSelection(next);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PlatformNoticeBanner platform={state.platform} />

      <EngineStatusBanner
        state={state}
        busy={busy}
        onRetrySetup={() => void handleRetrySetup()}
        onRescan={() => void handleRescan()}
      />

      {state.devices.length > 0 && (
        <>
          <DeviceSelectorSection
            state={state}
            selectedId={selectedDeviceId}
            liveLedsByDevice={liveLedsByDevice}
            onSelectDevice={(id) => void handleSelectDevice(id)}
            onToggleBlackout={(blackout) => void handleUpdateSettings({ blackout })}
          />

          <DeviceBasicControls
            state={state}
            selectedId={selectedDeviceId}
            onUpdateDevice={(id, patch) => void handleUpdateDevice(id, patch)}
          />
        </>
      )}

      <AdvancedOptionsAccordion
        state={state}
        selectedId={selectedDeviceId}
        liveLedsByDevice={liveLedsByDevice}
        busy={busy}
        onUpdateSettings={(patch) => void handleUpdateSettings(patch)}
        onRescan={() => void handleRescan()}
        onStateChange={syncSelection}
        onBusyChange={setBusy}
      />

      <UpdaterAndAboutFooter
        state={state}
        busy={busy}
        onStateChange={syncSelection}
        onBusyChange={setBusy}
        onUpdateSettings={(patch) => void handleUpdateSettings(patch)}
      />
    </div>
  );
};

export const MainPanel: React.FC = () => (
  <SafeErrorBoundary>
    <MainPanelInner />
  </SafeErrorBoundary>
);
