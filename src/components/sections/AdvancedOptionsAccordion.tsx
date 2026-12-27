import React, { useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  ToggleField,
} from "@decky/ui";
import { t } from "../../i18n/i18n";
import type { DeckyRGBState, DownloadEffectStyle } from "../../types/models";
import { ColorPickerField } from "../controls/ColorPickerField";

interface AdvancedOptionsAccordionProps {
  state: DeckyRGBState;
  busy: boolean;
  onUpdateSettings: (patch: Record<string, unknown>) => void;
  onRescan: () => void;
}

export const AdvancedOptionsAccordion: React.FC<AdvancedOptionsAccordionProps> = ({
  state,
  busy,
  onUpdateSettings,
  onRescan,
}) => {
  const [expanded, setExpanded] = useState(false);

  const downloadStyleOptions: Array<{ data: DownloadEffectStyle; label: string }> = [
    { data: "bar", label: t("download_style_bar") },
    { data: "pulse", label: t("download_style_pulse") },
  ];

  const { features, download_effect } = state.settings;

  return (
    <PanelSection>
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => setExpanded((prev) => !prev)}>
          {expanded ? `▴ ${t("advanced_hide")}` : `▾ ${t("advanced_show")}`}
        </ButtonItem>
      </PanelSectionRow>

      {expanded && (
        <>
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
