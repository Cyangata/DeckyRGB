import React, { useEffect, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  ToggleField,
} from "@decky/ui";
import { DeckyRGBApi, subscribeLiveLeds } from "../../adapters/deckyApiAdapter";
import { t } from "../../i18n/i18n";
import type { DeckyRGBState, DownloadEffectStyle } from "../../types/models";
import { ColorPickerField } from "../controls/ColorPickerField";

interface AdvancedOptionsAccordionProps {
  state: DeckyRGBState;
  selectedId: string;
  busy: boolean;
  onUpdateSettings: (patch: Record<string, unknown>) => void;
  onRescan: () => void;
}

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
}) => {
  const [expanded, setExpanded] = useState(false);
  const [liveLedsByDevice, setLiveLedsByDevice] = useState<Record<string, string[]>>({});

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
  const liveHexList = activeDevice
    ? liveLedsByDevice[activeDevice.id] ??
      Array.from({ length: Math.min(activeDevice.led_count, 128) }, () => "#000000")
    : [];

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
        </>
      )}
    </PanelSection>
  );
};
