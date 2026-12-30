import React from "react";
import { DropdownItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { t } from "../../i18n/i18n";
import type { DeckyRGBState, RGBDeviceInfo } from "../../types/models";
import { DeviceLightRing } from "../visuals/DeviceLightRing";

interface DeviceSelectorSectionProps {
  state: DeckyRGBState;
  selectedId: string;
  liveLedsByDevice: Record<string, string[]>;
  onSelectDevice: (deviceId: string) => void;
  onToggleBlackout: (blackout: boolean) => void;
}

function formatDeviceDisplayName(dev: RGBDeviceInfo): string {
  const rawType = (dev.type || "").trim().toLowerCase();
  const baseName = dev.name || "";
  if (rawType === "stick_left") {
    const stickLabel = t("stick_left");
    if (/left\s*stick/i.test(baseName)) {
      return baseName.replace(/left\s*stick/i, stickLabel);
    }
    return baseName ? `${baseName} — ${stickLabel}` : stickLabel;
  }
  if (rawType === "stick_right") {
    const stickLabel = t("stick_right");
    if (/right\s*stick/i.test(baseName)) {
      return baseName.replace(/right\s*stick/i, stickLabel);
    }
    return baseName ? `${baseName} — ${stickLabel}` : stickLabel;
  }
  return baseName;
}

export const DeviceSelectorSection: React.FC<DeviceSelectorSectionProps> = ({
  state,
  selectedId,
  liveLedsByDevice,
  onSelectDevice,
  onToggleBlackout,
}) => {
  const options = [
    {
      data: "ALL",
      label: t("all_devices"),
    },
    ...state.devices.map((dev) => {
      const cfg = state.settings.devices[dev.id];
      const linkPrefix = cfg?.steamos_linked ? "🗲 " : "";
      const displayName = formatDeviceDisplayName(dev);
      return {
        data: dev.id,
        label: `${linkPrefix}${displayName} (${dev.led_count} LED${dev.led_count === 1 ? "" : "s"})`,
      };
    }),
  ];

  const activeDevice =
    selectedId === "ALL"
      ? state.devices[0]
      : state.devices.find((d) => d.id === selectedId) ?? state.devices[0];
  const activeCfg = activeDevice ? state.settings.devices[activeDevice.id] : undefined;
  const activeLeds = activeDevice ? liveLedsByDevice[activeDevice.id] ?? [] : [];
  const hasOverride = activeDevice ? Boolean(state.active_overrides[activeDevice.id]) : false;
  const isRingOff =
    state.settings.blackout ||
    !state.settings.master_enabled ||
    (!hasOverride &&
      Boolean(activeCfg && (!activeCfg.enabled || activeCfg.mode === "off" || activeCfg.brightness <= 0)));

  return (
    <PanelSection title={t("section_device")}>
      <PanelSectionRow>
        <ToggleField
          label={t("master_blackout")}
          checked={state.settings.blackout}
          onChange={onToggleBlackout}
        />
      </PanelSectionRow>
      {state.devices.length > 0 && (
        <>
          <PanelSectionRow>
            <DropdownItem
              layout="below"
              rgOptions={options}
              selectedOption={selectedId}
              onChange={(opt) => onSelectDevice(String(opt.data))}
            />
          </PanelSectionRow>
          <div
            style={{
              width: "100%",
              padding: 0,
              marginTop: "0px",
              marginBottom: "-28px",
              boxSizing: "border-box",
            }}
          >
            <DeviceLightRing
              selectedId={selectedId}
              device={selectedId === "ALL" ? undefined : activeDevice}
              liveLeds={activeLeds}
              fallbackHex={activeCfg?.color_hex ?? state.default_download_color}
              isOff={isRingOff}
            />
          </div>
        </>
      )}
    </PanelSection>
  );
};
