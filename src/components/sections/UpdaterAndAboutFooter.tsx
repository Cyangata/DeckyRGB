import React, { useState } from "react";
import { ButtonItem, DropdownItem, PanelSection, PanelSectionRow, showModal } from "@decky/ui";
import {
  DeckyRGBApi,
  openGalaxiaGataSteamProfile,
  showGalaxiaGataEasterEggToast,
  showNativeToast,
  showPluginUpdatedToast,
  triggerSteamSoftRestart,
} from "../../adapters/deckyApiAdapter";
import { t } from "../../i18n/i18n";
import type {
  DeckyRGBState,
  PluginUpdateCheckResult,
  UpdateCheckInterval,
} from "../../types/models";
import { ConfirmActionModal } from "../common/ConfirmActionModal";
import { ProgressMeterCard } from "../status/EngineStatusBanner";

let noUpdateClickCount = 0;

interface UpdaterAndAboutFooterProps {
  state: DeckyRGBState;
  busy: boolean;
  onStateChange: (next: DeckyRGBState) => void;
  onBusyChange: (busy: boolean) => void;
  onUpdateSettings: (patch: Record<string, unknown>) => void;
}

export const UpdaterAndAboutFooter: React.FC<UpdaterAndAboutFooterProps> = ({
  state,
  busy,
  onBusyChange,
  onUpdateSettings,
}) => {
  const [pluginUpdate, setPluginUpdate] = useState<PluginUpdateCheckResult | null>(null);
  const [pluginUpToDate, setPluginUpToDate] = useState(false);
  const [localPendingRestart, setLocalPendingRestart] = useState<string | null>(null);
  const pendingRestartVersion = state.pending_restart_version || localPendingRestart;

  const triggerEasterEgg = () => {
    noUpdateClickCount = 0;
    setTimeout(() => {
      showGalaxiaGataEasterEggToast();
      setTimeout(() => openGalaxiaGataSteamProfile(), 180);
    }, 1000);
  };

  const handleCheckPluginUpdate = async () => {
    onBusyChange(true);
    try {
      const res = await DeckyRGBApi.checkPluginUpdate();
      setPluginUpdate(res);

      if (res.update_available) {
        noUpdateClickCount = 0;
        setPluginUpToDate(false);
        return;
      }

      if (res.ok) {
        setPluginUpToDate(true);
      }

      noUpdateClickCount += 1;
      if (noUpdateClickCount >= 3) {
        triggerEasterEgg();
      } else if (!res.ok && res.error) {
        showNativeToast(t("app_title"), res.error);
      }
    } catch {
      noUpdateClickCount += 1;
      if (noUpdateClickCount >= 3) {
        triggerEasterEgg();
      }
    } finally {
      onBusyChange(false);
    }
  };

  const handleApplyPluginUpdate = (version: string) => {
    showModal(
      <ConfirmActionModal
        description={t("confirm_plugin_update_body", { version })}
        onConfirm={async () => {
          onBusyChange(true);
          try {
            const res = await DeckyRGBApi.applyPluginUpdate();
            if (res.ok) {
              const installedVersion = res.version ?? version;
              setPluginUpdate(null);
              setPluginUpToDate(false);
              setLocalPendingRestart(installedVersion);
              showPluginUpdatedToast(
                t("plugin_version_label", { version: installedVersion }),
                t("plugin_updated_toast")
              );
            } else if (res.error) {
              showNativeToast(t("app_title"), res.error);
            }
          } finally {
            onBusyChange(false);
          }
        }}
      />
    );
  };

  const handleSoftRestartSteam = (version: string) => {
    showModal(
      <ConfirmActionModal
        description={t("confirm_soft_restart_body", { version })}
        onConfirm={async () => {
          onBusyChange(true);
          try {
            showNativeToast(t("app_title"), t("plugin_soft_restarting_toast"));
            await DeckyRGBApi.softRestartSteam().catch(() => ({ ok: false }));
            setTimeout(() => {
              triggerSteamSoftRestart();
            }, 250);
          } finally {
            onBusyChange(false);
          }
        }}
      />
    );
  };

  const updateIntervalOptions: Array<{ data: UpdateCheckInterval; label: string }> = [
    { data: "weekly", label: t("update_interval_weekly") },
    { data: "monthly", label: t("update_interval_monthly") },
    { data: "auto_dnd", label: t("update_interval_auto_dnd") },
    { data: "experimental", label: t("update_interval_experimental") },
    { data: "never", label: t("update_interval_never") },
  ];
  const currentInterval: UpdateCheckInterval = state.settings.update_check_interval ?? "weekly";

  const updateBtnLabel = pluginUpdate?.update_available
    ? t("plugin_install_update", { version: pluginUpdate.latest_version })
    : pluginUpToDate
      ? t("update_up_to_date_btn")
      : t("plugin_check_update");

  return (
    <PanelSection title={t("section_system")}>
      <PanelSectionRow>
        <DropdownItem
          layout="below"
          label={t("update_check_interval_label")}
          description={
            currentInterval === "auto_dnd"
              ? t("update_check_auto_dnd_desc")
              : currentInterval === "experimental"
                ? t("update_check_experimental_desc")
                : t("update_check_notify_only_desc")
          }
          rgOptions={updateIntervalOptions}
          selectedOption={currentInterval}
          onChange={(opt) => {
            setPluginUpdate(null);
            setPluginUpToDate(false);
            onUpdateSettings({ update_check_interval: opt.data as UpdateCheckInterval });
          }}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <ButtonItem
          layout="below"
          disabled={busy}
          label={t("plugin_version_label", { version: state.plugin_version })}
          onClick={() => {
            if (pluginUpdate?.update_available) {
              handleApplyPluginUpdate(pluginUpdate.latest_version);
            } else {
              void handleCheckPluginUpdate();
            }
          }}
        >
          {updateBtnLabel}
        </ButtonItem>
      </PanelSectionRow>

      {pluginUpToDate && !pluginUpdate?.update_available && (
        <PanelSectionRow>
          <div
            style={{
              fontSize: "11px",
              opacity: 0.65,
              marginTop: "4px",
              textAlign: "center",
              width: "100%",
            }}
          >
            {t("plugin_up_to_date")}
          </div>
        </PanelSectionRow>
      )}

      {state.plugin_update_progress && (
        <PanelSectionRow>
          <div
            style={{
              width: "100%",
              maxWidth: "100%",
              boxSizing: "border-box",
              marginTop: "6px",
              marginBottom: "6px",
              padding: "8px 10px",
              borderRadius: "6px",
              background: "rgba(89, 189, 233, 0.08)",
              border: "1px solid rgba(89, 189, 233, 0.25)",
            }}
          >
            <ProgressMeterCard prog={state.plugin_update_progress} />
          </div>
        </PanelSectionRow>
      )}

      {pendingRestartVersion && (
        <>
          <PanelSectionRow>
            <div
              style={{
                width: "100%",
                maxWidth: "100%",
                boxSizing: "border-box",
                marginTop: "6px",
                marginBottom: "4px",
                padding: "9px 11px",
                borderRadius: "6px",
                background: "rgba(89, 189, 233, 0.12)",
                border: "1px solid rgba(89, 189, 233, 0.35)",
                fontSize: "11.5px",
                lineHeight: 1.4,
              }}
            >
              <div style={{ fontWeight: 700, color: "#59BDE9", marginBottom: "3px" }}>
                {t("plugin_restart_required_title", { version: pendingRestartVersion })}
              </div>
              <div style={{ opacity: 0.92 }}>
                {t("plugin_restart_required_desc")}
              </div>
            </div>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={busy}
              onClick={() => handleSoftRestartSteam(pendingRestartVersion)}
            >
              ↻ {t("plugin_soft_restart_btn")}
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}

      <PanelSectionRow>
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            boxSizing: "border-box",
            padding: "10px 8px 14px 8px",
            textAlign: "center",
            width: "100%",
          }}
        >
          <div style={{ fontSize: "10.5px", opacity: 0.68, lineHeight: 1.4 }}>
            {t("footer_engine_notice")}
          </div>
          <svg
            viewBox="0 0 24 24"
            width="28"
            height="28"
            fill="currentColor"
            aria-hidden="true"
            style={{
              display: "block",
              marginTop: "14px",
              marginBottom: "6px",
              opacity: 0.72,
            }}
          >
            <path d="M12 2.25a7.25 7.25 0 0 0-4.27 13.11c.52.38.86.96.95 1.6l.06.42c.1.68.68 1.18 1.37 1.18h3.78c.69 0 1.27-.5 1.37-1.18l.06-.42c.09-.64.43-1.22.95-1.6A7.25 7.25 0 0 0 12 2.25Zm0 3.75a3.5 3.5 0 0 1 2.13 6.28 1.5 1.5 0 0 0-.59 1.19v.53h-3.08v-.53a1.5 1.5 0 0 0-.59-1.19A3.5 3.5 0 0 1 12 6Zm-2.5 13.75a.85.85 0 0 0 0 1.7h5a.85.85 0 0 0 0-1.7h-5Zm1 2.4a.75.75 0 0 0 0 1.5h3a.75.75 0 0 0 0-1.5h-3Z" />
          </svg>
          <div
            style={{
              fontSize: "11px",
              fontWeight: 600,
              letterSpacing: "0.02em",
              opacity: 0.72,
            }}
          >
            {t("plugin_version_label", { version: state.plugin_version })}
          </div>
        </div>
      </PanelSectionRow>
    </PanelSection>
  );
};
