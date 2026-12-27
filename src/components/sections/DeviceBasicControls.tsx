import React, { useEffect, useRef, useState } from "react";
import {
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  SliderField,
  ToggleField,
} from "@decky/ui";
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
  brightness: 100,
  thermal_source: "average",
  native_mode_name: "",
};

const BRIGHTNESS_THROTTLE_MS = 65;

export const DeviceBasicControls: React.FC<DeviceBasicControlsProps> = ({
  state,
  selectedId,
  onUpdateDevice,
}) => {
  const isAll = selectedId === "ALL";
  const selectedDevice: RGBDeviceInfo | undefined = isAll
    ? state.devices[0]
    : state.devices.find((d) => d.id === selectedId) ?? state.devices[0];

  const cfg: DeviceConfig =
    (selectedDevice ? state.settings.devices[selectedDevice.id] : undefined) ?? DEFAULT_CFG;
  const committedBrightness =
    typeof cfg.brightness === "number" ? Math.max(0, Math.min(100, Math.round(cfg.brightness))) : 100;

  const [localBrightness, setLocalBrightness] = useState<number>(committedBrightness);
  const lastSentAtRef = useRef<number>(0);
  const pendingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingValueRef = useRef<{ deviceId: string; brightness: number } | null>(null);

  useEffect(() => {
    if (pendingTimerRef.current === null) {
      setLocalBrightness(committedBrightness);
    }
  }, [committedBrightness, selectedId]);

  useEffect(() => {
    return () => {
      if (pendingTimerRef.current !== null) {
        clearTimeout(pendingTimerRef.current);
        pendingTimerRef.current = null;
      }
    };
  }, []);

  if (state.devices.length === 0 || !selectedDevice) {
    return null;
  }

  const handleBrightnessChange = (rawVal: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(rawVal)));
    setLocalBrightness(clamped);
    pendingValueRef.current = { deviceId: selectedId, brightness: clamped };

    const now = Date.now();
    const elapsed = now - lastSentAtRef.current;
    if (elapsed >= BRIGHTNESS_THROTTLE_MS) {
      if (pendingTimerRef.current !== null) {
        clearTimeout(pendingTimerRef.current);
        pendingTimerRef.current = null;
      }
      lastSentAtRef.current = now;
      pendingValueRef.current = null;
      onUpdateDevice(selectedId, { brightness: clamped });
      return;
    }

    if (pendingTimerRef.current === null) {
      pendingTimerRef.current = setTimeout(() => {
        pendingTimerRef.current = null;
        const pending = pendingValueRef.current;
        pendingValueRef.current = null;
        if (pending !== null) {
          lastSentAtRef.current = Date.now();
          onUpdateDevice(pending.deviceId, { brightness: pending.brightness });
        }
      }, BRIGHTNESS_THROTTLE_MS - elapsed);
    }
  };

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
            🗲 {t("download_override_banner", { pct: Math.round(state.download_state.percent) })}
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

      <PanelSectionRow>
        <SliderField
          label={t("brightness_label")}
          value={localBrightness}
          min={0}
          max={100}
          step={1}
          showValue={true}
          valueSuffix="%"
          onChange={handleBrightnessChange}
        />
      </PanelSectionRow>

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
                fontSize: "11px",
                marginTop: "6px",
                opacity: liveTemp === null || liveTemp <= 0 ? 0.9 : 0.65,
                color: liveTemp === null || liveTemp <= 0 ? "#ff8a80" : "inherit",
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
