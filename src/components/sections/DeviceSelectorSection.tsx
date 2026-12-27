import React from "react";
import { DropdownItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { t } from "../../i18n/i18n";
import type { DeckyRGBState } from "../../types/models";

interface DeviceSelectorSectionProps {
  state: DeckyRGBState;
  selectedId: string;
  onSelectDevice: (deviceId: string) => void;
  onToggleBlackout: (blackout: boolean) => void;
}

export const DeviceSelectorSection: React.FC<DeviceSelectorSectionProps> = ({
  state,
  selectedId,
  onSelectDevice,
  onToggleBlackout,
}) => {
  const options = [
    {
      data: "ALL",
      label: `✦ ${t("all_devices")}`,
    },
    ...state.devices.map((dev) => {
      const cfg = state.settings.devices[dev.id];
      const dot = cfg?.enabled === false || cfg?.mode === "off" ? "○" : "●";
      const link = cfg?.steamos_linked ? " 🗲" : "";
      return {
        data: dev.id,
        label: `${dot}${link} ${dev.name} (${dev.led_count} LED${dev.led_count === 1 ? "" : "s"})`,
      };
    }),
  ];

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
        <PanelSectionRow>
          <DropdownItem
            layout="below"
            rgOptions={options}
            selectedOption={selectedId}
            onChange={(opt) => onSelectDevice(String(opt.data))}
          />
        </PanelSectionRow>
      )}
    </PanelSection>
  );
};
