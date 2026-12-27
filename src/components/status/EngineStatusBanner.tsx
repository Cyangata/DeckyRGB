import React from "react";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { t } from "../../i18n/i18n";
import type { DeckyRGBState, SetupProgress } from "../../types/models";

interface EngineStatusBannerProps {
  state: DeckyRGBState;
  busy: boolean;
  onRetrySetup: () => void;
  onRescan: () => void;
}

export const ProgressMeterCard: React.FC<{
  prog?: SetupProgress | null;
  fallbackDesc?: string;
}> = ({ prog, fallbackDesc }) => {
  const pct = Math.max(0, Math.min(100, Math.round(prog?.percent ?? 0)));
  const stageText =
    prog?.stage === "retrying"
      ? t("setup_stage_retrying", { attempt: prog.attempt ?? 2 })
      : prog?.stage === "extracting"
        ? t("setup_stage_extracting")
        : prog?.stage === "bootstrapping"
          ? t("setup_stage_bootstrapping")
          : prog?.stage === "activating"
            ? t("setup_stage_activating")
            : prog?.stage === "starting"
              ? t("setup_stage_starting")
              : prog?.resumed
                ? t("setup_stage_resuming")
                : t("setup_stage_downloading");

  const metaParts: string[] = [];
  if (prog?.detail) metaParts.push(prog.detail);
  if (prog?.speed_text) metaParts.push(prog.speed_text);
  if (prog?.eta_text) metaParts.push(`${t("download_eta_label")}: ${prog.eta_text}`);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "7px", width: "100%" }}>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "12px", gap: "8px" }}>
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
            background: prog?.stage === "retrying" ? "#FFD000" : "#59BDE9",
            transition: "width 0.25s ease",
          }}
        />
      </div>
      {metaParts.length > 0 && (
        <div
          style={{
            fontSize: "11px",
            fontFamily: "monospace",
            opacity: 0.88,
            overflowWrap: "anywhere",
          }}
        >
          {metaParts.join(" • ")}
        </div>
      )}
      {fallbackDesc && (
        <div style={{ fontSize: "11px", opacity: 0.72, lineHeight: 1.35 }}>
          {fallbackDesc}
        </div>
      )}
    </div>
  );
};

export const EngineStatusBanner: React.FC<EngineStatusBannerProps> = ({
  state,
  busy,
  onRetrySetup,
  onRescan,
}) => {
  if (state.setup_state === "installing") {
    return (
      <PanelSection title={t("setup_installing_title")}>
        <PanelSectionRow>
          <ProgressMeterCard
            prog={state.setup_progress}
            fallbackDesc={t("setup_installing_desc")}
          />
        </PanelSectionRow>
      </PanelSection>
    );
  }

  if (state.setup_state === "error") {
    return (
      <PanelSection title={t("setup_error_title")}>
        <PanelSectionRow>
          <div style={{ fontSize: "12px", color: "#ff8a80", lineHeight: 1.4, overflowWrap: "anywhere" }}>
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
