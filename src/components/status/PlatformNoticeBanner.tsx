import React from "react";
import { PanelSection, PanelSectionRow } from "@decky/ui";
import { t, type LocaleKey } from "../../i18n/i18n";
import type { PlatformInfo } from "../../types/models";

interface PlatformNoticeBannerProps {
  platform?: PlatformInfo;
}

export const PlatformNoticeBanner: React.FC<PlatformNoticeBannerProps> = ({ platform }) => {
  if (!platform || platform.category === "generic") {
    return null;
  }

  const hasValveMitigation = platform.mitigations_applied.includes("valve_native_led_disabled");
  const hasHhdConflict = platform.conflicts_detected.includes("hhd");
  const hasAsusdConflict = platform.conflicts_detected.includes("asusd");
  const hasWarning = hasHhdConflict || hasAsusdConflict;

  const recKey = platform.recommendation_key as LocaleKey | "";

  return (
    <PanelSection title={t("platform_detected_section")}>
      <PanelSectionRow>
        <div
          style={{
            width: "100%",
            maxWidth: "100%",
            boxSizing: "border-box",
            marginTop: "6px",
            marginBottom: "6px",
            padding: "10px 12px",
            borderRadius: "8px",
            background: hasWarning
              ? "rgba(255, 193, 7, 0.12)"
              : "rgba(89, 189, 233, 0.12)",
            border: hasWarning
              ? "1px solid rgba(255, 193, 7, 0.4)"
              : "1px solid rgba(89, 189, 233, 0.35)",
            display: "flex",
            flexDirection: "column",
            gap: "6px",
            fontSize: "12px",
            lineHeight: 1.4,
            overflowWrap: "anywhere",
          }}
        >
          <div style={{ fontWeight: 600, fontSize: "12.5px" }}>{platform.display_name}</div>

          {hasValveMitigation && (
            <div style={{ color: "#b9f6ca", fontSize: "11.5px" }}>
              ✓ {t("platform_mitigation_valve_led")}
            </div>
          )}

          {hasHhdConflict && (
            <div style={{ color: "#ffe082", fontSize: "11.5px" }}>
              ⚠ {t("platform_conflict_hhd")}
            </div>
          )}

          {hasAsusdConflict && (
            <div style={{ color: "#ffe082", fontSize: "11.5px" }}>
              ⚠ {t("platform_conflict_asusd")}
            </div>
          )}

          {recKey && (
            <div style={{ opacity: 0.85, fontSize: "11.5px" }}>
              {t(recKey)}
            </div>
          )}
        </div>
      </PanelSectionRow>
    </PanelSection>
  );
};
