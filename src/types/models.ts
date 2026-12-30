export type LightingMode =
  | "static"
  | "rainbow"
  | "random_rainbow"
  | "spectrum_cycle"
  | "sinusoidal"
  | "chase_fade"
  | "chase"
  | "random_flicker"
  | "cyclop"
  | "light_thread"
  | "trans_pride"
  | "thermal"
  | "off";
export type ThermalSource = "average" | "cpu" | "gpu" | "gpu2" | "gpu3" | "gpu4";
export type DownloadEffectStyle =
  | "bar"
  | "pulse"
  | "chase_fade"
  | "chase"
  | "random_flicker"
  | "cyclop"
  | "light_thread";
export type UpdateCheckInterval = "weekly" | "monthly" | "auto_dnd" | "experimental" | "never";

export interface DeviceConfig {
  enabled: boolean;
  steamos_linked: boolean;
  mode: LightingMode;
  color_hex: string;
  brightness: number;
  min_brightness?: number;
  max_brightness?: number;
  wave_density?: number;
  saturation?: number;
  speed?: number;
  thermal_source: ThermalSource;
  native_mode_name: string;
}

export interface ThermalColorsConfig {
  cold: string;
  cool: string;
  warm: string;
  hot: string;
  critical: string;
}

export interface FeatureFlags {
  steamos_downloads_enabled: boolean;
  thermal_monitoring_enabled: boolean;
  turn_off_on_suspend: boolean;
  smooth_transitions_enabled?: boolean;
  auto_check_updates: boolean;
  backup_beta_enabled?: boolean;
  developer_mode?: boolean;
}

export interface DownloadEffectConfig {
  style: DownloadEffectStyle;
  color_hex: string;
  min_brightness?: number;
  max_brightness?: number;
  wave_density?: number;
  speed?: number;
}

export interface PluginSettings {
  schema_version: number;
  master_enabled: boolean;
  blackout: boolean;
  last_selected_device: string;
  language: string;
  features: FeatureFlags;
  download_effect: DownloadEffectConfig;
  thermal_colors?: ThermalColorsConfig;
  update_check_interval?: UpdateCheckInterval;
  devices: Record<string, DeviceConfig>;
}

export interface RGBDeviceInfo {
  id: string;
  name: string;
  vendor: string;
  type: string;
  led_count: number;
  is_single_led: boolean;
  modes: string[];
}

export interface EngineReleaseInfo {
  version: string;
  channel: string;
  notes: string;
}

export interface EngineStatus {
  installed: boolean;
  install_dir: string;
  active_version: string | null;
  previous_version: string | null;
  installed_versions: string[];
  latest_available: string | null;
  update_available: boolean;
  available_releases: EngineReleaseInfo[];
}

export interface DownloadState {
  active: boolean;
  percent: number;
  source: string;
}

export interface ThermalReading {
  cpu_c: number | null;
  gpu_c: number | null;
  average_c: number | null;
  gpu_temps?: Array<number | null>;
  gpu_count?: number;
}

export interface BasicColorPreset {
  name: string;
  hex: string;
}

export interface SetupProgress {
  stage: string;
  percent: number;
  detail: string;
  speed_text?: string;
  eta_text?: string;
  resumed?: boolean;
  attempt?: number;
}

export interface PlatformInfo {
  category: "steam_machine" | "rog_ally" | "legion_go" | "msi_claw" | "generic";
  display_name: string;
  vendor: string;
  product_name: string;
  has_native_rgb: boolean;
  conflicts_detected: string[];
  mitigations_applied: string[];
  recommendation_key: string;
}

export interface LocalSendPeerInfo {
  id: string;
  alias: string;
  device_type: string;
}

export interface LocalSendTransferState {
  mode: "idle" | "export" | "import";
  status: "idle" | "listening" | "receiving" | "sending" | "exported" | "ready_to_apply" | "error";
  progress: number;
  has_staged_import: boolean;
  peers: LocalSendPeerInfo[];
  error: string;
}

export interface DeckyRGBState {
  plugin_version: string;
  license: string;
  platform?: PlatformInfo;
  setup_state: "idle" | "installing" | "ready" | "error";
  setup_error: string;
  setup_progress?: SetupProgress;
  plugin_update_progress?: SetupProgress | null;
  pending_restart_version?: string | null;
  hw_permissions_ok: boolean;
  engine_connected: boolean;
  engine: EngineStatus;
  settings: PluginSettings;
  devices: RGBDeviceInfo[];
  active_overrides: Record<string, string | null>;
  download_state: DownloadState;
  thermal: ThermalReading;
  localsend?: LocalSendTransferState;
  basic_colors: BasicColorPreset[];
  default_download_color: string;
}

export interface PluginUpdateCheckResult {
  ok: boolean;
  current_version: string;
  latest_version: string;
  update_available: boolean;
  download_url?: string;
  release_notes?: string;
  error?: string;
}

export interface EngineUpdateCheckResult {
  ok: boolean;
  installed: boolean;
  active_version: string | null;
  latest_available: string | null;
  update_available: boolean;
}

export interface ToastEventPayload {
  kind: string;
  title: string;
  body: string;
  version?: string;
}
