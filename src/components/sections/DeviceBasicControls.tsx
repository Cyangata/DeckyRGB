import React from "react";
import { DropdownItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { t } from "../../i18n/i18n";
import type {
  DeckyRGBState,
  DeviceConfig,
  LightingMode,
  RGBDeviceInfo,
  ThermalSource,
} from "../../types/models";
import { ColorPickerField } from "../controls/ColorPickerField";

interface DeviceBasicControlsProps {
  state: DeckyRGBState;
  selectedId: string;
  onUpdateDevice: (deviceId: string, patch: Partial<DeviceConfig>) => void;
}

const DEFAULT_CFG: DeviceConfig = {
  enabled: true,
  steamos_linked: false,
  mode: "static",
  color_hex: "59BDE9",
  thermal_source: "average",
  native_mode_name: "",
};

export const DeviceBasicControls: React.FC<DeviceBasicControlsProps> = ({
  state,
  selectedId,
  onUpdateDevice,
}) => {
  if (state.devices.length === 0) {
    return null;
  }

  const isAll = selectedId === "ALL";
  const selectedDevice: RGBDeviceInfo | undefined = isAll
    ? state.devices[0]
    : state.devices.find((d) => d.id === selectedId) ?? state.devices[0];

  if (!selectedDevice) {
    return null;
  }

  const cfg: DeviceConfig = state.settings.devices[selectedDevice.id] ?? DEFAULT_CFG;
  const isSingleLed = !isAll && selectedDevice.is_single_led;
  const dlStyle = state.settings.download_effect.style;

  const steamosDesc = isSingleLed
    ? t("link_steamos_desc_single")
    : dlStyle === "pulse"
      ? t("link_steamos_desc_pulse")
      : t("link_steamos_desc_bar");

  const overrideActive =
    state.download_state.active &&
    state.settings.features.steamos_downloads_enabled &&
    (isAll
      ? state.devices.some((d) => state.settings.devices[d.id]?.steamos_linked)
      : cfg.steamos_linked);

  const modeOptions: Array<{ data: LightingMode; label: string }> = [
    { data: "static", label: t("mode_static") },
    { data: "rainbow", label: t("mode_rainbow") },
    { data: "thermal", label: t("mode_thermal") },
    { data: "off", label: t("mode_off") },
  ];

  const thermalOptions: Array<{ data: ThermalSource; label: string }> = [
    { data: "average", label: t("thermal_average") },
    { data: "cpu", label: t("thermal_cpu") },
    { data: "gpu", label: t("thermal_gpu") },
  ];

  const liveTemp =
    cfg.thermal_source === "cpu"
      ? state.thermal.cpu_c
      : cfg.thermal_source === "gpu"
        ? state.thermal.gpu_c
        : state.thermal.average_c;

  return (
    <PanelSection title={t("section_basic")}>
      {overrideActive && (
        <PanelSectionRow>
          <div
            style={{
              fontSize: "12px",
              padding: "8px 10px",
              borderRadius: "6px",
              backgroundColor: "rgba(89, 189, 233, 0.16)",
              border: "1px solid rgba(89, 189, 233, 0.45)",
              color: "#d9f3ff",
              lineHeight: 1.35,
            }}
          >
            ⚡ {t("download_override_banner", { pct: Math.round(state.download_state.percent) })}
          </div>
        </PanelSectionRow>
      )}

      <PanelSectionRow>
        <ToggleField
          label={t("device_power")}
          checked={cfg.enabled}
          onChange={(enabled) => onUpdateDevice(selectedId, { enabled })}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <ToggleField
          label={t("link_steamos")}
          description={steamosDesc}
          checked={cfg.steamos_linked}
          onChange={(steamos_linked) => onUpdateDevice(selectedId, { steamos_linked })}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <DropdownItem
          layout="below"
          label={t("mode_label")}
          rgOptions={modeOptions}
          selectedOption={cfg.mode}
          onChange={(opt) => onUpdateDevice(selectedId, { mode: opt.data as LightingMode })}
        />
      </PanelSectionRow>

      {cfg.mode === "static" && (
        <ColorPickerField
          label={t("color_quick_label")}
          currentHex={cfg.color_hex}
          presets={state.basic_colors}
          onChange={(color_hex) => onUpdateDevice(selectedId, { color_hex })}
        />
      )}

      {cfg.mode === "thermal" && (
        <>
          <PanelSectionRow>
            <DropdownItem
              layout="below"
              label={t("thermal_source_label")}
              rgOptions={thermalOptions}
              selectedOption={cfg.thermal_source}
              onChange={(opt) =>
                onUpdateDevice(selectedId, { thermal_source: opt.data as ThermalSource })
              }
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <div
              style={{
                fontSize: "12px",
                opacity: 0.85,
                color: liveTemp === null || liveTemp <= 0 ? "#ff8a80" : "#b9f6ca",
              }}
            >
              {liveTemp === null || liveTemp <= 0
                ? t("thermal_reading_error")
                : t("thermal_reading_live", { temp: liveTemp.toFixed(1) })}
            </div>
          </PanelSectionRow>
        </>
      )}
    </PanelSection>
  );
};
