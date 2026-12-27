#!/usr/bin/env bash
# DeckyRGB Hardware Bootstrap (udev + i2c-dev + SELinux)
# Idempotent, auditable setup for clean SteamOS and Bazzite installations (Gaming & Desktop Mode).
# Never modifies read-only /usr; writes strictly to /etc/udev/rules.d and /etc/modules-load.d.

set -euo pipefail
IFS=$'\n\t'

readonly UDEV_DIR="/etc/udev/rules.d"
readonly MODULES_DIR="/etc/modules-load.d"
readonly OPENRGB_RULES="${UDEV_DIR}/60-deckyrgb-openrgb.rules"
readonly I2C_RULES="${UDEV_DIR}/60-deckyrgb-i2c.rules"
readonly I2C_MODULES_CONF="${MODULES_DIR}/deckyrgb-i2c.conf"

usage() {
  echo "Usage: $0 <decky_user> [openrgb_apprun_path]" >&2
  exit 2
}

if [[ $# -lt 1 || $# -gt 2 ]]; then
  usage
fi

DECKY_USER="$1"
APPRUN_PATH="${2:-}"

if [[ ! "$DECKY_USER" =~ ^[a-zA-Z0-9._-]+$ ]]; then
  echo "ERROR: Invalid username format." >&2
  exit 3
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "WARN: hw_bootstrap.sh requires root privileges (Decky root flag); skipping system udev/i2c setup." >&2
  exit 10
fi

mkdir -p "$UDEV_DIR" "$MODULES_DIR"

# 1. Ensure i2c group exists and DECKY_USER belongs to it BEFORE generating/triggering udev rules
if ! getent group i2c >/dev/null 2>&1; then
  groupadd -f i2c >/dev/null 2>&1 || true
fi
if id -u "$DECKY_USER" >/dev/null 2>&1; then
  if ! id -nG "$DECKY_USER" | tr ' ' '\n' | grep -Fxq "i2c"; then
    usermod -aG i2c "$DECKY_USER" >/dev/null 2>&1 || true
  fi
fi

# 2. Generate OpenRGB udev rules (supports --print-udev-rules, --generate-udev-rules, or bundled rules)
if [[ -n "$APPRUN_PATH" && -x "$APPRUN_PATH" ]]; then
  TMP_RULES="$(mktemp "${UDEV_DIR}/.60-deckyrgb-openrgb.rules.XXXXXX")"
  trap 'rm -f "$TMP_RULES"' EXIT

  # Method A: --print-udev-rules (OpenRGB 1.0+ / 1.1)
  QT_QPA_PLATFORM=offscreen "$APPRUN_PATH" --print-udev-rules > "$TMP_RULES" 2>/dev/null || true

  # Method B: --generate-udev-rules <file>
  if [[ ! -s "$TMP_RULES" ]]; then
    QT_QPA_PLATFORM=offscreen "$APPRUN_PATH" --generate-udev-rules "$TMP_RULES" >/dev/null 2>&1 || true
  fi

  # Method C: Bundled rules inside extracted AppImage
  if [[ ! -s "$TMP_RULES" ]]; then
    APPRUN_DIR="$(dirname "$APPRUN_PATH")"
    BUNDLED="$(find "$APPRUN_DIR" -maxdepth 5 -name '*openrgb*.rules' -type f 2>/dev/null | head -n 1 || true)"
    if [[ -n "$BUNDLED" && -s "$BUNDLED" ]]; then
      cp "$BUNDLED" "$TMP_RULES"
    fi
  fi

  # Augment TAG+="uaccess" rules with GROUP="i2c", MODE="0660" so unprivileged runuser
  # works immediately in BOTH Gaming Mode and Desktop Mode without requiring a reboot.
  if [[ -s "$TMP_RULES" ]]; then
    sed -i 's/TAG+="uaccess"/GROUP="i2c", MODE="0660", TAG+="uaccess"/g' "$TMP_RULES"
    chmod 0644 "$TMP_RULES"
    mv -f "$TMP_RULES" "$OPENRGB_RULES"
  else
    rm -f "$TMP_RULES"
  fi
  trap - EXIT
fi

# 3. Ensure I2C / SMBus permissions for RAM, motherboard, and GPU controllers
I2C_RULE_CONTENT='KERNEL=="i2c-[0-9]*", GROUP="i2c", MODE="0660", TAG+="uaccess"'
if [[ ! -f "$I2C_RULES" ]] || ! grep -Fqx "$I2C_RULE_CONTENT" "$I2C_RULES"; then
  printf '%s\n' "$I2C_RULE_CONTENT" > "$I2C_RULES"
  chmod 0644 "$I2C_RULES"
fi

# 4. Load i2c-dev and CPU-specific SMBus driver idempotently
MODULES_TO_LOAD=("i2c-dev")
if [[ -r /proc/cpuinfo ]]; then
  if grep -q "AuthenticAMD" /proc/cpuinfo; then
    MODULES_TO_LOAD+=("i2c-piix4")
  elif grep -q "GenuineIntel" /proc/cpuinfo; then
    MODULES_TO_LOAD+=("i2c-i801")
  fi
fi

TMP_MOD="$(mktemp "${MODULES_DIR}/.deckyrgb-i2c.conf.XXXXXX")"
trap 'rm -f "$TMP_MOD"' EXIT
for mod in "${MODULES_TO_LOAD[@]}"; do
  printf '%s\n' "$mod" >> "$TMP_MOD"
  modprobe "$mod" >/dev/null 2>&1 || true
done
chmod 0644 "$TMP_MOD"
mv -f "$TMP_MOD" "$I2C_MODULES_CONF"
trap - EXIT

# 5. Restore SELinux contexts on Bazzite / Fedora Atomic systems
if command -v restorecon >/dev/null 2>&1; then
  [[ -f "$OPENRGB_RULES" ]] && restorecon -F "$OPENRGB_RULES" >/dev/null 2>&1 || true
  [[ -f "$I2C_RULES" ]] && restorecon -F "$I2C_RULES" >/dev/null 2>&1 || true
  [[ -f "$I2C_MODULES_CONF" ]] && restorecon -F "$I2C_MODULES_CONF" >/dev/null 2>&1 || true
fi

# 6. Reload udev rules and wait for permissions to settle before OpenRGB scans hardware
if command -v udevadm >/dev/null 2>&1; then
  udevadm settle --timeout=5 >/dev/null 2>&1 || true
  udevadm control --reload-rules >/dev/null 2>&1 || true
  udevadm trigger --subsystem-match=i2c-dev --subsystem-match=hidraw --subsystem-match=usb >/dev/null 2>&1 || true
  udevadm settle --timeout=5 >/dev/null 2>&1 || true
fi

echo "OK: Hardware bootstrap completed for user ${DECKY_USER}."
