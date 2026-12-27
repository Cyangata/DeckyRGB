import React from "react";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { t } from "../../i18n/i18n";
import type { DeckyRGBState } from "../../types/models";

interface EngineStatusBannerProps {
  state: DeckyRGBState;
  busy: boolean;
  onRetrySetup: () => void;
  onRescan: () => void;
}

export const EngineStatusBanner: React.FC<EngineStatusBannerProps> = ({
  state,
  busy,
  onRetrySetup,
  onRescan,
}) => {
  if (state.setup_state === "installing") {
    const prog = state.setup_progress;
    const pct = Math.max(0, Math.min(100, Math.round(prog?.percent ?? 0)));
    const stageText =
      prog?.stage === "extracting"
        ? t("setup_stage_extracting")
        : prog?.stage === "bootstrapping"
          ? t("setup_stage_bootstrapping")
          : prog?.stage === "starting"
            ? t("setup_stage_starting")
            : t("setup_stage_downloading");

    return (
      <PanelSection title={t("setup_installing_title")}>
        <PanelSectionRow>
          <div style={{ display: "flex", flexDirection: "column", gap: "8px", width: "100%" }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: "12px" }}>
              <span>{stageText}</span>
              <span style={{ fontFamily: "monospace", fontWeight: 600 }}>{pct}%</span>
            </div>
            <div
              style={{
                width: "100%",
                height: "8px",
                borderRadius: "4px",
                background: "rgba(255,255,255,0.14)",
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${pct}%`,
                  height: "100%",
                  borderRadius: "4px",
                  background: "#59BDE9",
                  transition: "width 0.25s ease",
                }}
              />
            </div>
            <div style={{ fontSize: "11px", opacity: 0.78, lineHeight: 1.35 }}>
              {prog?.detail ? `${prog.detail} — ` : ""}
              {t("setup_installing_desc")}
            </div>
          </div>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  if (state.setup_state === "error") {
    return (
      <PanelSection title={t("setup_error_title")}>
        <PanelSectionRow>
          <div style={{ fontSize: "12px", color: "#ff8a80", lineHeight: 1.4 }}>
            {state.setup_error || t("hw_status_warn")}
          </div>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={onRetrySetup}>
            {t("setup_retry_btn")}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  if (state.setup_state === "ready" && state.devices.length === 0) {
    return (
      <PanelSection title={t("no_devices_title")}>
        <PanelSectionRow>
          <div style={{ fontSize: "12px", opacity: 0.85, lineHeight: 1.4 }}>
            {t("no_devices_desc")}
          </div>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={onRescan}>
            {t("rescan_devices")}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  return null;
};
