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
  steamos_linked: true,
  mode: "rainbow",
  color_hex: "0005FF",
  brightness: 100,
  min_brightness: 0,
  max_brightness: 100,
  wave_density: 50,
  saturation: 100,
  speed: 50,
  thermal_source: "average",
  native_mode_name: "",
};

const SLIDER_THROTTLE_MS = 65;

function hexToHsv(hex: string): { h: number; s: number; v: number } {
  const cleaned = hex.replace(/^#/, "").trim();
  if (cleaned.length !== 6) return { h: 239, s: 100, v: 100 };
  const r = parseInt(cleaned.slice(0, 2), 16) / 255;
  const g = parseInt(cleaned.slice(2, 4), 16) / 255;
  const b = parseInt(cleaned.slice(4, 6), 16) / 255;
  if (Number.isNaN(r) || Number.isNaN(g) || Number.isNaN(b)) return { h: 239, s: 100, v: 100 };
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  if (d !== 0) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  const s = max === 0 ? 0 : (d / max) * 100;
  const v = max * 100;
  return { h: Math.round(h), s: Math.round(s), v: Math.round(v) };
}

function hsvToHex(hDeg: number, sPct: number, vPct = 100): string {
  const h = ((hDeg % 360) + 360) % 360;
  const s = Math.max(0, Math.min(100, sPct)) / 100;
  const v = Math.max(0, Math.min(100, vPct)) / 100;
  const c = v * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = v - c;
  let r = 0;
  let g = 0;
  let b = 0;
  if (h < 60) [r, g, b] = [c, x, 0];
  else if (h < 120) [r, g, b] = [x, c, 0];
  else if (h < 180) [r, g, b] = [0, c, x];
  else if (h < 240) [r, g, b] = [0, x, c];
  else if (h < 300) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  const toHex = (n: number) =>
    Math.max(0, Math.min(255, Math.round((n + m) * 255)))
      .toString(16)
      .padStart(2, "0")
      .toUpperCase();
  return `${toHex(r)}${toHex(g)}${toHex(b)}`;
}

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
  const committedMinBrightness =
    typeof cfg.min_brightness === "number" ? Math.max(0, Math.min(100, Math.round(cfg.min_brightness))) : 0;
  const committedMaxBrightness =
    typeof cfg.max_brightness === "number" ? Math.max(0, Math.min(100, Math.round(cfg.max_brightness))) : 100;
  const committedWaveDensity =
    typeof cfg.wave_density === "number" ? Math.max(0, Math.min(100, Math.round(cfg.wave_density))) : 50;
  const committedDeviceSat =
    typeof cfg.saturation === "number" ? Math.max(0, Math.min(100, Math.round(cfg.saturation))) : 100;
  const committedSpeed =
    typeof cfg.speed === "number" ? Math.max(1, Math.min(100, Math.round(cfg.speed))) : 50;
  const committedHsv = hexToHsv(cfg.color_hex || "0005FF");

  const [localBrightness, setLocalBrightness] = useState<number>(committedBrightness);
  const [localMinBrightness, setLocalMinBrightness] = useState<number>(committedMinBrightness);
  const [localMaxBrightness, setLocalMaxBrightness] = useState<number>(committedMaxBrightness);
  const [localWaveDensity, setLocalWaveDensity] = useState<number>(committedWaveDensity);
  const [localDeviceSat, setLocalDeviceSat] = useState<number>(committedDeviceSat);
  const [localSpeed, setLocalSpeed] = useState<number>(committedSpeed);
  const [localHue, setLocalHue] = useState<number>(committedHsv.h);
  const [localSat, setLocalSat] = useState<number>(committedHsv.s);

  const throttleRef = useRef<{
    lastSentAt: number;
    timer: ReturnType<typeof setTimeout> | null;
    pending: { deviceId: string; patch: Partial<DeviceConfig> } | null;
  }>({ lastSentAt: 0, timer: null, pending: null });

  useEffect(() => {
    if (throttleRef.current.timer === null) {
      setLocalBrightness(committedBrightness);
      setLocalMinBrightness(committedMinBrightness);
      setLocalMaxBrightness(committedMaxBrightness);
      setLocalWaveDensity(committedWaveDensity);
      setLocalDeviceSat(committedDeviceSat);
      setLocalSpeed(committedSpeed);
      const nextHsv = hexToHsv(cfg.color_hex || "0005FF");
      // Preserve hue when saturation is 0 (white) so dragging saturation back up keeps hue
      if (nextHsv.s > 0) {
        setLocalHue(nextHsv.h);
      }
      setLocalSat(nextHsv.s);
    }
  }, [committedBrightness, committedMinBrightness, committedMaxBrightness, committedWaveDensity, committedDeviceSat, committedSpeed, cfg.color_hex, selectedId]);

  useEffect(() => {
    return () => {
      if (throttleRef.current.timer !== null) {
        clearTimeout(throttleRef.current.timer);
        throttleRef.current.timer = null;
      }
    };
  }, []);

  if (state.devices.length === 0 || !selectedDevice) {
    return null;
  }

  const sendThrottledPatch = (patch: Partial<DeviceConfig>) => {
    const tr = throttleRef.current;
    tr.pending = {
      deviceId: selectedId,
      patch: tr.pending && tr.pending.deviceId === selectedId ? { ...tr.pending.patch, ...patch } : patch,
    };
    const now = Date.now();
    const elapsed = now - tr.lastSentAt;
    if (elapsed >= SLIDER_THROTTLE_MS) {
      if (tr.timer !== null) {
        clearTimeout(tr.timer);
        tr.timer = null;
      }
      const toSend = tr.pending;
      tr.pending = null;
      tr.lastSentAt = now;
      onUpdateDevice(toSend.deviceId, toSend.patch);
      return;
    }
    if (tr.timer === null) {
      tr.timer = setTimeout(() => {
        tr.timer = null;
        const toSend = tr.pending;
        tr.pending = null;
        if (toSend !== null) {
          tr.lastSentAt = Date.now();
          onUpdateDevice(toSend.deviceId, toSend.patch);
        }
      }, SLIDER_THROTTLE_MS - elapsed);
    }
  };

  const handleBrightnessChange = (rawVal: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(rawVal)));
    setLocalBrightness(clamped);
    sendThrottledPatch({ brightness: clamped });
  };

  const handleMinBrightnessChange = (rawVal: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(rawVal)));
    setLocalMinBrightness(clamped);
    sendThrottledPatch({ min_brightness: clamped });
  };

  const handleMaxBrightnessChange = (rawVal: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(rawVal)));
    setLocalMaxBrightness(clamped);
    sendThrottledPatch({ max_brightness: clamped });
  };

  const handleWaveDensityChange = (rawVal: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(rawVal)));
    setLocalWaveDensity(clamped);
    sendThrottledPatch({ wave_density: clamped });
  };

  const handleHueChange = (rawVal: number) => {
    const h = Math.max(0, Math.min(360, Math.round(rawVal)));
    setLocalHue(h);
    const satForHex = localSat === 0 ? 100 : localSat;
    if (localSat === 0) setLocalSat(100);
    sendThrottledPatch({ color_hex: hsvToHex(h, satForHex, 100) });
  };

  const handleSatChange = (rawVal: number) => {
    const s = Math.max(0, Math.min(100, Math.round(rawVal)));
    setLocalSat(s);
    sendThrottledPatch({ color_hex: hsvToHex(localHue, s, 100) });
  };

  const handleDeviceSatChange = (rawVal: number) => {
    const s = Math.max(0, Math.min(100, Math.round(rawVal)));
    setLocalDeviceSat(s);
    sendThrottledPatch({ saturation: s });
  };

  const handleSpeedChange = (rawVal: number) => {
    const clamped = Math.max(1, Math.min(100, Math.round(rawVal)));
    setLocalSpeed(clamped);
    sendThrottledPatch({ speed: clamped });
  };

  const isSingleLed = !isAll && selectedDevice.is_single_led;
  const dlStyle = state.settings.download_effect.style;

  const dlStyleLabelMap: Record<string, string> = {
    bar: t("download_style_bar"),
    pulse: t("download_style_pulse"),
    chase_fade: t("mode_chase_fade"),
    chase: t("mode_chase"),
    random_flicker: t("mode_random_flicker"),
    cyclop: t("mode_cyclop"),
    light_thread: t("mode_light_thread"),
  };
  const steamosDesc = isSingleLed
    ? t("link_steamos_desc_single")
    : t("link_steamos_desc_pattern", { pattern: dlStyleLabelMap[dlStyle] ?? t("download_style_pulse") });

  const overrideActive =
    state.download_state.active &&
    state.settings.features.steamos_downloads_enabled &&
    (isAll
      ? state.devices.some((d) => state.settings.devices[d.id]?.steamos_linked)
      : cfg.steamos_linked);

  const modeOptions: Array<{ data: LightingMode; label: string }> = [
    { data: "static", label: t("mode_static") },
    { data: "rainbow", label: t("mode_rainbow") },
    { data: "random_rainbow", label: t("mode_random_rainbow") },
    { data: "spectrum_cycle", label: t("mode_spectrum_cycle") },
    { data: "sinusoidal", label: t("mode_sinusoidal") },
    { data: "chase_fade", label: t("mode_chase_fade") },
    { data: "chase", label: t("mode_chase") },
    { data: "random_flicker", label: t("mode_random_flicker") },
    { data: "cyclop", label: t("mode_cyclop") },
    { data: "light_thread", label: t("mode_light_thread") },
    { data: "pride", label: t("mode_pride") },
    { data: "trans_pride", label: t("mode_trans_pride") },
    { data: "thermal", label: t("mode_thermal") },
    { data: "off", label: t("mode_off") },
  ];

  // Dynamic multi-GPU thermal source options
  const gpuCount = Math.max(
    1,
    state.thermal.gpu_count ?? (state.thermal.gpu_temps?.length || 1)
  );
  const avgLabel =
    gpuCount <= 1
      ? t("thermal_average")
      : gpuCount === 2
        ? t("thermal_average_multi_2")
        : gpuCount === 3
          ? t("thermal_average_multi_3")
          : t("thermal_average_multi_4");

  const thermalOptions: Array<{ data: ThermalSource; label: string }> = [
    { data: "average", label: avgLabel },
    { data: "cpu", label: t("thermal_cpu") },
    { data: "gpu", label: t("thermal_gpu") },
  ];
  if (gpuCount >= 2) thermalOptions.push({ data: "gpu2", label: t("thermal_gpu_n", { n: 2 }) });
  if (gpuCount >= 3) thermalOptions.push({ data: "gpu3", label: t("thermal_gpu_n", { n: 3 }) });
  if (gpuCount >= 4) thermalOptions.push({ data: "gpu4", label: t("thermal_gpu_n", { n: 4 }) });

  const gpuTemps = state.thermal.gpu_temps ?? [];
  let liveTemp: number | null;
  if (cfg.thermal_source === "cpu") {
    liveTemp = state.thermal.cpu_c;
  } else if (cfg.thermal_source === "gpu") {
    liveTemp = gpuTemps[0] ?? state.thermal.gpu_c;
  } else if (cfg.thermal_source === "gpu2") {
    liveTemp = gpuTemps[1] ?? null;
  } else if (cfg.thermal_source === "gpu3") {
    liveTemp = gpuTemps[2] ?? null;
  } else if (cfg.thermal_source === "gpu4") {
    liveTemp = gpuTemps[3] ?? null;
  } else {
    liveTemp = state.thermal.average_c;
  }

  const showColorAndHsv =
    cfg.mode === "static" ||
    cfg.mode === "sinusoidal" ||
    cfg.mode === "chase_fade" ||
    cfg.mode === "chase" ||
    cfg.mode === "random_flicker" ||
    cfg.mode === "cyclop" ||
    cfg.mode === "light_thread";
  const showMinBrightness =
    cfg.mode === "sinusoidal" ||
    cfg.mode === "chase_fade" ||
    cfg.mode === "chase" ||
    cfg.mode === "random_flicker" ||
    cfg.mode === "cyclop" ||
    cfg.mode === "light_thread";
  const showRainbowSat = cfg.mode === "rainbow" || cfg.mode === "random_rainbow";
  const showSpeed =
    cfg.mode === "rainbow" ||
    cfg.mode === "random_rainbow" ||
    cfg.mode === "spectrum_cycle" ||
    cfg.mode === "sinusoidal" ||
    cfg.mode === "chase_fade" ||
    cfg.mode === "chase" ||
    cfg.mode === "random_flicker" ||
    cfg.mode === "cyclop" ||
    cfg.mode === "light_thread" ||
    cfg.mode === "pride" ||
    cfg.mode === "trans_pride";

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
            {"🗲 "}
            {t("download_override_banner", { pct: Math.round(state.download_state.percent) })}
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

      {showColorAndHsv && (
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

      {showMinBrightness && (
        <>
          <PanelSectionRow>
            <SliderField
              label={t("max_brightness_label")}
              value={localMaxBrightness}
              min={0}
              max={100}
              step={1}
              showValue={true}
              valueSuffix="%"
              onChange={handleMaxBrightnessChange}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <SliderField
              label={t("min_brightness_label")}
              value={localMinBrightness}
              min={0}
              max={100}
              step={1}
              showValue={true}
              valueSuffix="%"
              onChange={handleMinBrightnessChange}
            />
          </PanelSectionRow>
        </>
      )}

      {cfg.mode === "light_thread" && (
        <PanelSectionRow>
          <SliderField
            label={t("wave_density_label")}
            value={localWaveDensity}
            min={0}
            max={100}
            step={1}
            showValue={true}
            valueSuffix="%"
            onChange={handleWaveDensityChange}
          />
        </PanelSectionRow>
      )}

      {showColorAndHsv && (
        <>
          <PanelSectionRow>
            <SliderField
              label={t("hue_label")}
              value={localHue}
              min={0}
              max={360}
              step={1}
              showValue={true}
              valueSuffix="°"
              onChange={handleHueChange}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <SliderField
              label={t("saturation_label")}
              value={localSat}
              min={0}
              max={100}
              step={1}
              showValue={true}
              valueSuffix="%"
              onChange={handleSatChange}
            />
          </PanelSectionRow>
        </>
      )}

      {showRainbowSat && (
        <PanelSectionRow>
          <SliderField
            label={t("saturation_label")}
            value={localDeviceSat}
            min={0}
            max={100}
            step={1}
            showValue={true}
            valueSuffix="%"
            onChange={handleDeviceSatChange}
          />
        </PanelSectionRow>
      )}

      {showSpeed && (
        <PanelSectionRow>
          <SliderField
            label={t("speed_label")}
            value={localSpeed}
            min={1}
            max={100}
            step={1}
            showValue={true}
            valueSuffix="%"
            onChange={handleSpeedChange}
          />
        </PanelSectionRow>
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
