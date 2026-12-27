import React, { useState } from "react";
import { ButtonItem, DropdownItem, PanelSection, PanelSectionRow, showModal } from "@decky/ui";
import {
  DeckyRGBApi,
  openGalaxiaGataSteamProfile,
  showGalaxiaGataEasterEggToast,
  showNativeToast,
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
  onStateChange,
  onBusyChange,
  onUpdateSettings,
}) => {
  const [pluginUpdate, setPluginUpdate] = useState<PluginUpdateCheckResult | null>(null);
  const [localPendingRestart, setLocalPendingRestart] = useState<string | null>(null);
  const pendingRestartVersion = state.pending_restart_version || localPendingRestart;

  const handleCheckPluginUpdate = async () => {
    onBusyChange(true);
    try {
      const res = await DeckyRGBApi.checkPluginUpdate();
      setPluginUpdate(res);

      if (res.update_available) {
        noUpdateClickCount = 0;
        return;
      }

      noUpdateClickCount += 1;
      if (noUpdateClickCount >= 3) {
        noUpdateClickCount = 0;
        showGalaxiaGataEasterEggToast();
        setTimeout(() => openGalaxiaGataSteamProfile(), 180);
      } else if (res.ok) {
        showNativeToast(t("app_title"), t("plugin_up_to_date"));
      } else if (res.error) {
        showNativeToast(t("app_title"), res.error);
      }
    } catch {
      noUpdateClickCount += 1;
      if (noUpdateClickCount >= 3) {
        noUpdateClickCount = 0;
        showGalaxiaGataEasterEggToast();
        setTimeout(() => openGalaxiaGataSteamProfile(), 180);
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
              setLocalPendingRestart(installedVersion);
              showNativeToast(
                t("app_title"),
                t("plugin_updated_toast", { version: installedVersion })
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

  const handleEngineInstallOrUpdate = async () => {
    onBusyChange(true);
    try {
      const res = await DeckyRGBApi.installOrUpdateEngine(state.engine.latest_available);
      onStateChange(res.state);
      if (!res.result.ok && res.result.error) {
        showNativeToast(t("app_title"), res.result.error);
      }
    } finally {
      onBusyChange(false);
    }
  };

  const handleRollback = (prevVersion: string) => {
    showModal(
      <ConfirmActionModal
        description={t("confirm_rollback_body", { version: prevVersion })}
        onConfirm={async () => {
          onBusyChange(true);
          try {
            const res = await DeckyRGBApi.rollbackEngine(prevVersion);
            onStateChange(res.state);
            if (!res.result.ok && res.result.error) {
              showNativeToast(t("app_title"), res.result.error);
            }
          } finally {
            onBusyChange(false);
          }
        }}
      />
    );
  };

  const handleUninstallEngine = () => {
    showModal(
      <ConfirmActionModal
        description={t("confirm_uninstall_engine_body")}
        onConfirm={async () => {
          onBusyChange(true);
          try {
            const res = await DeckyRGBApi.uninstallEngine();
            onStateChange(res.state);
            if (!res.result.ok && res.result.error) {
              showNativeToast(t("app_title"), res.result.error);
            }
          } finally {
            onBusyChange(false);
          }
        }}
      />
    );
  };

  const engineLabel = state.engine.active_version
    ? t("engine_version_label", { version: state.engine.active_version })
    : t("engine_not_installed");

  const updateIntervalOptions: Array<{ data: UpdateCheckInterval; label: string }> = [
    { data: "weekly", label: t("update_interval_weekly") },
    { data: "monthly", label: t("update_interval_monthly") },
    { data: "never", label: t("update_interval_never") },
  ];
  const currentInterval: UpdateCheckInterval = state.settings.update_check_interval ?? "weekly";

  return (
    <PanelSection title={t("section_system")}>
      <PanelSectionRow>
        <DropdownItem
          layout="below"
          label={t("update_check_interval_label")}
          description={t("update_check_notify_only_desc")}
          rgOptions={updateIntervalOptions}
          selectedOption={currentInterval}
          onChange={(opt) =>
            onUpdateSettings({ update_check_interval: opt.data as UpdateCheckInterval })
          }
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
          {pluginUpdate?.update_available
            ? t("plugin_install_update", { version: pluginUpdate.latest_version })
            : t("plugin_check_update")}
        </ButtonItem>
      </PanelSectionRow>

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
        <ButtonItem
          layout="below"
          disabled={busy}
          label={engineLabel}
          onClick={() => void handleEngineInstallOrUpdate()}
        >
          {state.engine.installed ? t("engine_update_btn") : t("engine_install_btn")}
        </ButtonItem>
      </PanelSectionRow>

      {state.engine.install_dir && (
        <PanelSectionRow>
          <div
            style={{
              width: "100%",
              maxWidth: "100%",
              boxSizing: "border-box",
              marginTop: "8px",
              marginBottom: "4px",
              padding: "8px 10px",
              borderRadius: "6px",
              background: "rgba(255, 255, 255, 0.05)",
              border: "1px solid rgba(255, 255, 255, 0.08)",
              fontSize: "11px",
              lineHeight: 1.4,
              opacity: 0.82,
              overflowWrap: "anywhere",
              wordBreak: "break-all",
            }}
          >
            <div style={{ fontWeight: 600, marginBottom: "2px", opacity: 0.9 }}>
              {t("engine_install_dir_label")}:
            </div>
            <div style={{ fontFamily: "monospace", fontSize: "10.5px" }}>
              {state.engine.install_dir}
            </div>
          </div>
        </PanelSectionRow>
      )}

      {state.engine.previous_version && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={() => handleRollback(state.engine.previous_version!)}
          >
            ↺ {t("engine_rollback_btn", { version: state.engine.previous_version })}
          </ButtonItem>
        </PanelSectionRow>
      )}

      {state.engine.installed && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={handleUninstallEngine}
          >
            {t("engine_uninstall_btn")}
          </ButtonItem>
        </PanelSectionRow>
      )}

      <PanelSectionRow>
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            paddingTop: "6px",
            opacity: 0.68,
            textAlign: "center",
            width: "100%",
          }}
        >
          <div style={{ fontSize: "10.5px" }}>{t("footer_engine_notice")}</div>
        </div>
      </PanelSectionRow>
    </PanelSection>
  );
};
