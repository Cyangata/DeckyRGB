import React, { useEffect, useState } from "react";
import {
  ButtonItem,
  DialogButton,
  DropdownItem,
  Focusable,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  showModal,
} from "@decky/ui";
import {
  DeckyRGBApi,
  showNativeToast,
  subscribeLiveLeds,
  triggerSteamSoftRestart,
} from "../../adapters/deckyApiAdapter";
import { t } from "../../i18n/i18n";
import type {
  DeckyRGBState,
  DownloadEffectStyle,
  ThermalColorsConfig,
} from "../../types/models";
import { ConfirmActionModal } from "../common/ConfirmActionModal";
import { ColorPickerField, HexInputModal } from "../controls/ColorPickerField";

interface AdvancedOptionsAccordionProps {
  state: DeckyRGBState;
  selectedId: string;
  busy: boolean;
  onUpdateSettings: (patch: Record<string, unknown>) => void;
  onRescan: () => void;
  onStateChange: (next: DeckyRGBState) => void;
  onBusyChange: (busy: boolean) => void;
}

const DEFAULT_THERMAL_COLORS: ThermalColorsConfig = {
  cold: "FFFFFF",
  cool: "0000FF",
  warm: "FFD000",
  hot: "FF0000",
  critical: "FF0000",
};

const THERMAL_STOPS: Array<{ key: keyof ThermalColorsConfig; tempLabel: string }> = [
  { key: "cold", tempLabel: "20°" },
  { key: "cool", tempLabel: "45°" },
  { key: "warm", tempLabel: "65°" },
  { key: "hot", tempLabel: "85°" },
  { key: "critical", tempLabel: "95°" },
];

const LocalSendSpinningIcon: React.FC = () => (
  <>
    <style>{`@keyframes deckyrgbLsSpin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }`}</style>
    <svg
      viewBox="0 0 24 24"
      width="15"
      height="15"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      style={{
        display: "inline-block",
        flexShrink: 0,
        marginTop: "2px",
        animation: "deckyrgbLsSpin 12s linear infinite",
      }}
    >
      <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
      <path d="M12 3a9 9 0 0 1 7.8 4.5" />
      <path d="M21 12a9 9 0 0 1-4.5 7.8" />
      <path d="M12 21a9 9 0 0 1-7.8-4.5" />
      <path d="M3 12a9 9 0 0 1 4.5-7.8" />
    </svg>
  </>
);

function getLedHexStyle(hex: string): React.CSSProperties {
  const cleaned = hex.replace(/^#/, "");
  if (cleaned.length !== 6) {
    return { color: "#9CA3AF" };
  }
  const r = parseInt(cleaned.slice(0, 2), 16);
  const g = parseInt(cleaned.slice(2, 4), 16);
  const b = parseInt(cleaned.slice(4, 6), 16);
  if (Number.isNaN(r) || Number.isNaN(g) || Number.isNaN(b) || (r === 0 && g === 0 && b === 0)) {
    return { color: "#6B7280" };
  }
  const lum = 0.299 * r + 0.587 * g + 0.114 * b;
  return {
    color: `#${cleaned.toUpperCase()}`,
    textShadow: lum < 48 ? "0 0 6px rgba(255, 255, 255, 0.25)" : undefined,
  };
}

export const AdvancedOptionsAccordion: React.FC<AdvancedOptionsAccordionProps> = ({
  state,
  selectedId,
  busy,
  onUpdateSettings,
  onRescan,
  onStateChange,
  onBusyChange,
}) => {
  const [expanded, setExpanded] = useState(false);
  const [liveLedsByDevice, setLiveLedsByDevice] = useState<Record<string, string[]>>({});
  const [engineUpToDate, setEngineUpToDate] = useState(false);

  useEffect(() => {
    if (!expanded) {
      return;
    }
    let active = true;
    const unsub = subscribeLiveLeds((payload) => {
      if (active) {
        setLiveLedsByDevice(payload);
      }
    });
    DeckyRGBApi.setLivePreview(true)
      .then((initial) => {
        if (active && initial && typeof initial === "object") {
          setLiveLedsByDevice(initial);
        }
      })
      .catch(() => {});

    return () => {
      active = false;
      unsub();
      DeckyRGBApi.setLivePreview(false).catch(() => {});
    };
  }, [expanded]);

  const downloadStyleOptions: Array<{ data: DownloadEffectStyle; label: string }> = [
    { data: "bar", label: t("download_style_bar") },
    { data: "pulse", label: t("download_style_pulse") },
  ];

  const { features, download_effect } = state.settings;
  const activeDevice =
    selectedId === "ALL"
      ? state.devices[0]
      : state.devices.find((d) => d.id === selectedId) ?? state.devices[0];
  const activeDeviceCfg = activeDevice ? state.settings.devices[activeDevice.id] : undefined;
  const isThermalActive = activeDeviceCfg?.mode === "thermal";

  const thermalColors: ThermalColorsConfig = {
    ...DEFAULT_THERMAL_COLORS,
    ...(state.settings.thermal_colors ?? {}),
  };

  const thermalGradientCss = `linear-gradient(90deg, #${thermalColors.cold} 0%, #${thermalColors.cool} 25%, #${thermalColors.warm} 50%, #${thermalColors.hot} 75%, #${thermalColors.critical} 100%)`;

  const liveHexList = activeDevice
    ? liveLedsByDevice[activeDevice.id] ??
      Array.from({ length: Math.min(activeDevice.led_count, 128) }, () => "#000000")
    : [];

  const handleEngineUpdateOrInstall = async () => {
    onBusyChange(true);
    try {
      if (state.engine.installed) {
        const check = await DeckyRGBApi.checkEngineUpdate();
        if (check.ok && !check.update_available) {
          setEngineUpToDate(true);
          return;
        }
      }
      setEngineUpToDate(false);
      const res = await DeckyRGBApi.installOrUpdateEngine(state.engine.latest_available);
      onStateChange(res.state);
      if (!res.result.ok && res.result.error) {
        showNativeToast(t("app_title"), res.result.error);
      }
    } finally {
      onBusyChange(false);
    }
  };

  const handleRollback = (prevVersion: string) => {
    showModal(
      <ConfirmActionModal
        description={t("confirm_rollback_body", { version: prevVersion })}
        onConfirm={async () => {
          onBusyChange(true);
          try {
            const res = await DeckyRGBApi.rollbackEngine(prevVersion);
            setEngineUpToDate(false);
            onStateChange(res.state);
            if (!res.result.ok && res.result.error) {
              showNativeToast(t("app_title"), res.result.error);
            }
          } finally {
            onBusyChange(false);
          }
        }}
      />
    );
  };

  const handleUninstallEngine = () => {
    showModal(
      <ConfirmActionModal
        description={t("confirm_uninstall_engine_body")}
        onConfirm={async () => {
          onBusyChange(true);
          try {
            const res = await DeckyRGBApi.uninstallEngine();
            setEngineUpToDate(false);
            onStateChange(res.state);
            if (!res.result.ok && res.result.error) {
              showNativeToast(t("app_title"), res.result.error);
            }
          } finally {
            onBusyChange(false);
          }
        }}
      />
    );
  };

  const handleToggleLocalSendExport = async () => {
    onBusyChange(true);
    try {
      const next =
        state.localsend?.mode === "export"
          ? await DeckyRGBApi.stopLocalSendSession()
          : await DeckyRGBApi.startLocalSendExport();
      onStateChange(next);
    } catch {
      const fallback = await DeckyRGBApi.stopLocalSendSession().catch(() => null);
      if (fallback) onStateChange(fallback);
    } finally {
      onBusyChange(false);
    }
  };

  const handleSendToPeer = async (peerId: string) => {
    onBusyChange(true);
    try {
      const res = await DeckyRGBApi.sendLocalSendToPeer(peerId);
      onStateChange(res.state);
      if (res.ok) {
        showNativeToast(t("app_title"), t("localsend_exported_toast"));
      } else if (res.error) {
        showNativeToast(t("app_title"), res.error);
      }
    } catch {
      showNativeToast(t("app_title"), t("localsend_retry_error"));
    } finally {
      onBusyChange(false);
    }
  };

  const handleLocalSendImportOrApply = async () => {
    onBusyChange(true);
    try {
      if (state.localsend?.status === "ready_to_apply" && state.localsend?.has_staged_import) {
        const res = await DeckyRGBApi.applyLocalSendImport();
        onStateChange(res.state);
        if (res.ok) {
          showNativeToast(t("app_title"), t("localsend_applied_toast"));
        } else if (res.error) {
          showNativeToast(t("app_title"), res.error);
        }
        return;
      }
      const next =
        state.localsend?.mode === "import"
          ? await DeckyRGBApi.stopLocalSendSession()
          : await DeckyRGBApi.startLocalSendImport();
      onStateChange(next);
    } catch {
      const fallback = await DeckyRGBApi.stopLocalSendSession().catch(() => null);
      if (fallback) onStateChange(fallback);
    } finally {
      onBusyChange(false);
    }
  };

  const handleSoftRestartSteam = () => {
    const ver = state.pending_restart_version || state.plugin_version;
    showModal(
      <ConfirmActionModal
        description={t("confirm_soft_restart_body", { version: ver })}
        onConfirm={async () => {
          onBusyChange(true);
          try {
            showNativeToast(t("app_title"), t("plugin_soft_restarting_toast"));
            await DeckyRGBApi.softRestartSteam().catch(() => ({ ok: false }));
            setTimeout(() => {
              triggerSteamSoftRestart();
            }, 250);
          } finally {
            onBusyChange(false);
          }
        }}
      />
    );
  };

  const openThermalColorHexModal = (key: keyof ThermalColorsConfig) => {
    showModal(
      <HexInputModal
        initialHex={thermalColors[key]}
        onApply={(hex) =>
          onUpdateSettings({
            thermal_colors: { [key]: hex },
          })
        }
      />
    );
  };

  const engineLabel = state.engine.active_version
    ? t("engine_version_label", { version: state.engine.active_version })
    : t("engine_not_installed");

  return (
    <PanelSection>
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => setExpanded((prev) => !prev)}>
          {expanded ? `▴ ${t("advanced_hide")}` : `▾ ${t("advanced_show")}`}
        </ButtonItem>
      </PanelSectionRow>

      {expanded && (
        <>
          {activeDevice && liveHexList.length > 0 && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  marginTop: "6px",
                  marginBottom: "4px",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  background: "rgba(0, 0, 0, 0.28)",
                  border: "1px solid rgba(255, 255, 255, 0.08)",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "8px",
                    marginBottom: "6px",
                    fontSize: "10.5px",
                    letterSpacing: "0.04em",
                    textTransform: "uppercase",
                    opacity: 0.65,
                  }}
                >
                  <span>{t("live_leds_title")}</span>
                  <span
                    style={{
                      textTransform: "none",
                      letterSpacing: "normal",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                      maxWidth: "48%",
                    }}
                  >
                    {activeDevice.name}
                  </span>
                </div>
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(4, minmax(0, 1fr))",
                    gap: "4px 6px",
                    fontFamily: "monospace",
                    fontSize: "10.5px",
                    fontWeight: 600,
                    lineHeight: 1.35,
                    maxHeight: "140px",
                    overflowY: "auto",
                  }}
                >
                  {liveHexList.map((hex, idx) => (
                    <span
                      key={idx}
                      style={{
                        ...getLedHexStyle(hex),
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                      }}
                    >
                      {hex}
                    </span>
                  ))}
                </div>
              </div>
            </PanelSectionRow>
          )}

          {isThermalActive && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  marginTop: "6px",
                  marginBottom: "6px",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  background: "rgba(255, 255, 255, 0.04)",
                  border: "1px solid rgba(255, 255, 255, 0.08)",
                }}
              >
                <div
                  style={{
                    fontSize: "10.5px",
                    letterSpacing: "0.04em",
                    textTransform: "uppercase",
                    opacity: 0.65,
                    marginBottom: "7px",
                  }}
                >
                  {t("thermal_bar_title")}
                </div>
                <div
                  style={{
                    width: "100%",
                    height: "7px",
                    borderRadius: "4px",
                    background: thermalGradientCss,
                    marginBottom: "8px",
                    boxShadow: "inset 0 0 2px rgba(0, 0, 0, 0.45)",
                  }}
                />
                <Focusable
                  flow-children="row"
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(5, minmax(0, 1fr))",
                    gap: "4px",
                  }}
                >
                  {THERMAL_STOPS.map((stop) => (
                    <DialogButton
                      key={stop.key}
                      onClick={() => openThermalColorHexModal(stop.key)}
                      style={{
                        minWidth: 0,
                        width: "100%",
                        padding: "4px 2px",
                        borderRadius: "6px",
                        display: "flex",
                        flexDirection: "column",
                        alignItems: "center",
                        gap: "3px",
                      }}
                    >
                      <span
                        style={{
                          display: "block",
                          width: "14px",
                          height: "14px",
                          borderRadius: "3px",
                          background: `#${thermalColors[stop.key]}`,
                          border: "1px solid rgba(255,255,255,0.35)",
                        }}
                      />
                      <span style={{ fontSize: "9.5px", opacity: 0.85, lineHeight: 1 }}>
                        {stop.tempLabel}
                      </span>
                    </DialogButton>
                  ))}
                </Focusable>
              </div>
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <div style={{ fontSize: "11px", textTransform: "uppercase", opacity: 0.6, marginTop: "6px" }}>
              {t("advanced_features_title")}
            </div>
          </PanelSectionRow>

          <PanelSectionRow>
            <ToggleField
              label={t("master_power")}
              checked={state.settings.master_enabled}
              onChange={(master_enabled) => onUpdateSettings({ master_enabled })}
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <ToggleField
              label={t("feature_downloads")}
              checked={features.steamos_downloads_enabled}
              onChange={(val) =>
                onUpdateSettings({ features: { steamos_downloads_enabled: val } })
              }
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <ToggleField
              label={t("feature_thermal")}
              checked={features.thermal_monitoring_enabled}
              onChange={(val) =>
                onUpdateSettings({ features: { thermal_monitoring_enabled: val } })
              }
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <ToggleField
              label={t("feature_suspend_off")}
              checked={features.turn_off_on_suspend}
              onChange={(val) =>
                onUpdateSettings({ features: { turn_off_on_suspend: val } })
              }
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <ToggleField
              label={t("feature_smooth_transitions")}
              checked={features.smooth_transitions_enabled ?? true}
              onChange={(val) =>
                onUpdateSettings({ features: { smooth_transitions_enabled: val } })
              }
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <div style={{ fontSize: "11px", textTransform: "uppercase", opacity: 0.6, marginTop: "8px" }}>
              {t("advanced_download_title")}
            </div>
          </PanelSectionRow>

          <PanelSectionRow>
            <DropdownItem
              layout="below"
              label={t("download_style_label")}
              rgOptions={downloadStyleOptions}
              selectedOption={download_effect.style}
              onChange={(opt) =>
                onUpdateSettings({ download_effect: { style: opt.data as DownloadEffectStyle } })
              }
            />
          </PanelSectionRow>

          <ColorPickerField
            label={t("download_color_label")}
            currentHex={download_effect.color_hex}
            presets={state.basic_colors}
            onChange={(color_hex) =>
              onUpdateSettings({ download_effect: { color_hex } })
            }
          />

          {download_effect.color_hex.toUpperCase() !== state.default_download_color.toUpperCase() && (
            <PanelSectionRow>
              <div style={{ marginTop: "8px", width: "100%" }}>
                <ButtonItem
                  layout="below"
                  onClick={() =>
                    onUpdateSettings({
                      download_effect: { color_hex: state.default_download_color },
                    })
                  }
                >
                  {t("download_color_reset")}
                </ButtonItem>
              </div>
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <div style={{ fontSize: "11px", textTransform: "uppercase", opacity: 0.6, marginTop: "8px" }}>
              {t("advanced_hardware_title")}
            </div>
          </PanelSectionRow>

          <PanelSectionRow>
            <div
              style={{
                fontSize: "12px",
                color: state.engine_connected ? "#b9f6ca" : "#ffd180",
              }}
            >
              {state.engine_connected ? t("hw_status_ok") : t("hw_status_warn")}
            </div>
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={onRescan}>
              {t("rescan_devices")}
            </ButtonItem>
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy}
              label={engineLabel}
              onClick={() => void handleEngineUpdateOrInstall()}
            >
              {!state.engine.installed
                ? t("engine_install_btn")
                : engineUpToDate
                  ? t("update_up_to_date_btn")
                  : t("engine_update_btn")}
            </ButtonItem>
          </PanelSectionRow>

          {engineUpToDate && (
            <PanelSectionRow>
              <div
                style={{
                  fontSize: "11px",
                  opacity: 0.65,
                  marginTop: "4px",
                  textAlign: "center",
                  width: "100%",
                }}
              >
                {t("plugin_up_to_date")}
              </div>
            </PanelSectionRow>
          )}

          {state.engine.install_dir && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  marginTop: "8px",
                  marginBottom: "4px",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  background: "rgba(255, 255, 255, 0.05)",
                  border: "1px solid rgba(255, 255, 255, 0.08)",
                  fontSize: "11px",
                  lineHeight: 1.4,
                  opacity: 0.82,
                  overflowWrap: "anywhere",
                  wordBreak: "break-all",
                }}
              >
                <div style={{ fontWeight: 600, marginBottom: "2px", opacity: 0.9 }}>
                  {t("engine_install_dir_label")}:
                </div>
                <div style={{ fontFamily: "monospace", fontSize: "10.5px" }}>
                  {state.engine.install_dir}
                </div>
              </div>
            </PanelSectionRow>
          )}

          {state.engine.previous_version && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={busy}
                onClick={() => handleRollback(state.engine.previous_version!)}
              >
                ↺ {t("engine_rollback_btn", { version: state.engine.previous_version })}
              </ButtonItem>
            </PanelSectionRow>
          )}

          {state.engine.installed && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={busy}
                onClick={handleUninstallEngine}
              >
                {t("engine_uninstall_btn")}
              </ButtonItem>
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <div style={{ fontSize: "11px", textTransform: "uppercase", opacity: 0.6, marginTop: "8px" }}>
              {t("localsend_section_title")}
            </div>
          </PanelSectionRow>

          <PanelSectionRow>
            <div
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: "7px",
                fontSize: "11px",
                opacity: 0.78,
                lineHeight: 1.4,
                marginBottom: "4px",
              }}
            >
              <LocalSendSpinningIcon />
              <span>
                {t("localsend_help_prefix")}
                <strong>LocalSend</strong>
                {t("localsend_help_suffix")}
              </span>
            </div>
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy || state.localsend?.mode === "import"}
              onClick={() => void handleToggleLocalSendExport()}
            >
              {state.localsend?.mode === "export"
                ? t("localsend_stop_export_btn")
                : t("localsend_export_btn")}
            </ButtonItem>
          </PanelSectionRow>

          {state.localsend?.mode === "export" && (
            <PanelSectionRow>
              <div
                style={{
                  width: "100%",
                  maxWidth: "100%",
                  boxSizing: "border-box",
                  marginTop: "6px",
                  marginBottom: "4px",
                  padding: "8px 10px",
                  borderRadius: "6px",
                  background: "rgba(255, 255, 255, 0.04)",
                  border: "1px solid rgba(255, 255, 255, 0.1)",
                  fontSize: "11px",
                  lineHeight: 1.35,
                }}
              >
                <div style={{ fontWeight: 600, marginBottom: "6px", opacity: 0.85 }}>
                  {state.localsend.status === "sending"
                    ? t("localsend_status_sending")
                    : state.localsend.peers.length > 0
                      ? t("localsend_select_device")
                      : t("localsend_searching_devices")}
                </div>
                {state.localsend.progress > 0 && (
                  <div
                    style={{
                      width: "100%",
                      height: "5px",
                      borderRadius: "3px",
                      background: "rgba(255, 255, 255, 0.12)",
                      overflow: "hidden",
                      marginBottom: "6px",
                    }}
                  >
                    <div
                      style={{
                        width: `${Math.min(100, Math.max(0, state.localsend.progress))}%`,
                        height: "100%",
                        background: "#59BDE9",
                        transition: "width 0.2s ease",
                      }}
                    />
                  </div>
                )}
                {state.localsend.peers.length > 0 && (
                  <Focusable
                    flow-children="column"
                    style={{ display: "flex", flexDirection: "column", gap: "5px" }}
                  >
                    {state.localsend.peers.slice(0, 3).map((peer) => (
                      <DialogButton
                        key={peer.id}
                        disabled={busy || state.localsend?.status === "sending"}
                        onClick={() => void handleSendToPeer(peer.id)}
                        style={{
                          width: "100%",
                          minWidth: 0,
                          padding: "6px 10px",
                          fontSize: "11.5px",
                          borderRadius: "5px",
                          textAlign: "left",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {peer.alias}
                      </DialogButton>
                    ))}
                  </Focusable>
                )}
                {state.localsend.error && (
                  <div style={{ color: "#ff8a80", marginTop: "5px", fontSize: "10.5px" }}>
                    {state.localsend.error}
                  </div>
                )}
              </div>
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy || state.localsend?.mode === "export"}
              onClick={() => void handleLocalSendImportOrApply()}
            >
              {state.localsend?.status === "ready_to_apply" && state.localsend?.has_staged_import
                ? t("btn_apply")
                : state.localsend?.mode === "import"
                  ? t("localsend_cancel_import_btn")
                  : t("localsend_import_btn")}
            </ButtonItem>
          </PanelSectionRow>

          {state.localsend &&
            (state.localsend.mode === "import" || state.localsend.status === "exported") && (
              <PanelSectionRow>
                <div
                  style={{
                    width: "100%",
                    maxWidth: "100%",
                    boxSizing: "border-box",
                    marginTop: "6px",
                    marginBottom: "4px",
                    padding: "8px 10px",
                    borderRadius: "6px",
                    background:
                      state.localsend.status === "ready_to_apply" || state.localsend.status === "exported"
                        ? "rgba(76, 175, 80, 0.14)"
                        : "rgba(89, 189, 233, 0.1)",
                    border:
                      state.localsend.status === "ready_to_apply" || state.localsend.status === "exported"
                        ? "1px solid rgba(76, 175, 80, 0.4)"
                        : "1px solid rgba(89, 189, 233, 0.3)",
                    fontSize: "11px",
                    lineHeight: 1.4,
                  }}
                >
                  <div style={{ fontWeight: 600 }}>
                    {state.localsend.status === "exported"
                      ? t("localsend_exported_toast")
                      : state.localsend.status === "ready_to_apply"
                        ? t("localsend_status_ready")
                        : t("localsend_status_importing")}
                  </div>
                  {state.localsend.progress > 0 && state.localsend.mode === "import" && (
                    <div
                      style={{
                        width: "100%",
                        height: "5px",
                        borderRadius: "3px",
                        background: "rgba(255, 255, 255, 0.12)",
                        overflow: "hidden",
                        marginTop: "6px",
                      }}
                    >
                      <div
                        style={{
                          width: `${Math.min(100, Math.max(0, state.localsend.progress))}%`,
                          height: "100%",
                          background:
                            state.localsend.status === "ready_to_apply" ? "#4CAF50" : "#59BDE9",
                          transition: "width 0.2s ease",
                        }}
                      />
                    </div>
                  )}
                  {state.localsend.error && (
                    <div style={{ color: "#ff8a80", marginTop: "4px", fontSize: "10.5px" }}>
                      {state.localsend.error}
                    </div>
                  )}
                </div>
              </PanelSectionRow>
            )}

          <PanelSectionRow>
            <div style={{ marginTop: "6px", width: "100%" }}>
              <ButtonItem
                layout="below"
                disabled={busy}
                onClick={handleSoftRestartSteam}
              >
                ↻ {t("plugin_soft_restart_btn")}
              </ButtonItem>
            </div>
          </PanelSectionRow>
        </>
      )}
    </PanelSection>
  );
};
