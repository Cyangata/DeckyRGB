import React, { useState } from "react";
import {
  ConfirmModal,
  DialogButton,
  Focusable,
  PanelSectionRow,
  TextField,
  showModal,
} from "@decky/ui";
import { t } from "../../i18n/i18n";
import type { BasicColorPreset } from "../../types/models";

const HEX_RE = /^[0-9A-Fa-f]{6}$/;

export interface HexModalProps {
  initialHex: string;
  onApply: (hex: string) => void;
  closeModal?: () => void;
}

export const HexInputModal: React.FC<HexModalProps> = ({ initialHex, onApply, closeModal }) => {
  const [value, setValue] = useState(initialHex);
  const cleaned = value.trim().replace(/^#/, "").toUpperCase();
  const isValid = HEX_RE.test(cleaned);

  return (
    <ConfirmModal
      strTitle={t("color_hex_title")}
      strOKButtonText={t("btn_apply")}
      strCancelButtonText={t("btn_cancel")}
      bOKDisabled={!isValid}
      onOK={() => {
        if (isValid) {
          onApply(cleaned);
          closeModal?.();
        }
      }}
      onCancel={() => closeModal?.()}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: "10px", marginTop: "8px" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          <div
            style={{
              width: "32px",
              height: "32px",
              borderRadius: "8px",
              border: "2px solid rgba(255,255,255,0.35)",
              backgroundColor: isValid ? `#${cleaned}` : "#222",
              flexShrink: 0,
            }}
          />
          <div style={{ flex: 1 }}>
            <TextField
              value={value}
              onChange={(e) => setValue(e.target.value)}
              description={isValid ? `#${cleaned}` : t("color_hex_invalid")}
            />
          </div>
        </div>
      </div>
    </ConfirmModal>
  );
};

interface ColorPickerFieldProps {
  label: string;
  currentHex: string;
  presets: BasicColorPreset[];
  onChange: (hex: string) => void;
}

export const ColorPickerField: React.FC<ColorPickerFieldProps> = ({
  label,
  currentHex,
  presets,
  onChange,
}) => {
  const normalized = currentHex.replace(/^#/, "").toUpperCase();

  const openHexModal = () => {
    showModal(<HexInputModal initialHex={normalized} onApply={onChange} />);
  };

  return (
    <PanelSectionRow>
      <div style={{ display: "flex", flexDirection: "column", gap: "8px", width: "100%" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={{ fontSize: "13px", opacity: 0.85 }}>{label}</span>
          <span style={{ fontSize: "12px", fontFamily: "monospace", opacity: 0.7 }}>
            #{normalized}
          </span>
        </div>
        <Focusable
          flow-children="row"
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: "8px",
            alignItems: "center",
          }}
        >
          {presets.map((preset) => {
            const active = preset.hex.toUpperCase() === normalized;
            return (
              <DialogButton
                key={preset.hex}
                onClick={() => onChange(preset.hex.toUpperCase())}
                style={{
                  minWidth: "28px",
                  width: "28px",
                  height: "28px",
                  padding: "3px",
                  borderRadius: "7px",
                  border: active ? "2px solid #FFFFFF" : "1px solid rgba(255,255,255,0.35)",
                  boxShadow: active ? "0 0 8px rgba(255,255,255,0.8)" : "none",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  overflow: "hidden",
                }}
              >
                <span
                  style={{
                    display: "block",
                    width: "100%",
                    height: "100%",
                    borderRadius: "4px",
                    background: `#${preset.hex}`,
                  }}
                />
              </DialogButton>
            );
          })}
          <DialogButton
            onClick={openHexModal}
            style={{
              minWidth: "62px",
              width: "auto",
              height: "30px",
              padding: "0 10px",
              fontSize: "12px",
              lineHeight: "30px",
              borderRadius: "6px",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            #{t("color_hex_btn")}
          </DialogButton>
        </Focusable>
      </div>
    </PanelSectionRow>
  );
};
