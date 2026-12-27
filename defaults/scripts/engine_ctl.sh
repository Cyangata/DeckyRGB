#!/usr/bin/env bash
# DeckyRGB OpenRGB AppImage Engine Controller
# Handles FUSE-less extraction, atomic version activation/rollback, and unprivileged daemon launch.

set -euo pipefail
IFS=$'\n\t'

usage() {
  cat >&2 <<'EOF'
Usage:
  engine_ctl.sh extract <appimage_path> <version_dir>
  engine_ctl.sh activate <engines_root> <version>
  engine_ctl.sh rollback <engines_root> [target_version]
  engine_ctl.sh start <engines_root> <decky_user> <port> <pid_file> <log_file>
  engine_ctl.sh stop <pid_file>
  engine_ctl.sh status <pid_file>
  engine_ctl.sh cli-off <engines_root> <decky_user>
EOF
  exit 2
}

validate_version() {
  [[ "$1" =~ ^[a-zA-Z0-9._-]+$ ]] || { echo "ERROR: Invalid version identifier." >&2; exit 3; }
}

validate_user() {
  [[ "$1" =~ ^[a-zA-Z0-9._-]+$ ]] || { echo "ERROR: Invalid username." >&2; exit 3; }
}

validate_port() {
  [[ "$1" =~ ^[0-9]+$ ]] && (( "$1" >= 1024 && "$1" <= 65535 )) || { echo "ERROR: Invalid port." >&2; exit 3; }
}

run_as_user() {
  local target_user="$1"
  shift
  if [[ "$(id -u)" -eq 0 && "$target_user" != "root" ]]; then
    if command -v runuser >/dev/null 2>&1; then
      runuser -u "$target_user" -- "$@"
    else
      su -s /bin/sh "$target_user" -c '"$0" "$@"' -- "$@"
    fi
  else
    "$@"
  fi
}

cmd_extract() {
  local appimage="$1"
  local version_dir="$2"
  [[ -f "$appimage" ]] || { echo "ERROR: AppImage not found: ${appimage}" >&2; exit 4; }

  mkdir -p "$version_dir"
  chmod 0755 "$appimage"

  local tmp_extract
  tmp_extract="$(mktemp -d "${version_dir}/.extract.XXXXXX")"
  trap 'rm -rf "$tmp_extract"' EXIT

  (
    cd "$tmp_extract"
    "$appimage" --appimage-extract >/dev/null 2>&1
  )

  if [[ ! -x "${tmp_extract}/squashfs-root/AppRun" ]]; then
    echo "ERROR: Extracted AppImage missing executable AppRun." >&2
    exit 5
  fi

  rm -rf "${version_dir}/squashfs-root"
  mv -f "${tmp_extract}/squashfs-root" "${version_dir}/squashfs-root"
  chmod -R a+rX "${version_dir}/squashfs-root"
  trap - EXIT
  echo "OK: Extracted to ${version_dir}/squashfs-root"
}

cmd_activate() {
  local engines_root="$1"
  local version="$2"
  validate_version "$version"

  local target_dir="${engines_root}/${version}"
  [[ -x "${target_dir}/squashfs-root/AppRun" ]] || { echo "ERROR: Version ${version} is not extracted." >&2; exit 6; }

  local current_link="${engines_root}/current"
  local previous_link="${engines_root}/previous"

  if [[ -L "$current_link" ]]; then
    local old_target
    old_target="$(readlink "$current_link")"
    if [[ "$old_target" != "$version" && -x "${engines_root}/${old_target}/squashfs-root/AppRun" ]]; then
      ln -sfn "$old_target" "$previous_link"
    fi
  fi

  ln -sfn "$version" "$current_link"
  echo "OK: Activated ${version}"
}

cmd_rollback() {
  local engines_root="$1"
  local target_version="${2:-}"
  local current_link="${engines_root}/current"
  local previous_link="${engines_root}/previous"

  if [[ -z "$target_version" ]]; then
    [[ -L "$previous_link" ]] || { echo "ERROR: No previous version available for rollback." >&2; exit 7; }
    target_version="$(readlink "$previous_link")"
  fi

  validate_version "$target_version"
  [[ -x "${engines_root}/${target_version}/squashfs-root/AppRun" ]] || {
    echo "ERROR: Rollback target ${target_version} is missing or invalid." >&2
    exit 8
  }

  local old_current=""
  if [[ -L "$current_link" ]]; then
    old_current="$(readlink "$current_link")"
  fi

  ln -sfn "$target_version" "$current_link"
  if [[ -n "$old_current" && "$old_current" != "$target_version" ]]; then
    ln -sfn "$old_current" "$previous_link"
  fi
  echo "OK: Rolled back to ${target_version}"
}

cmd_start() {
  local engines_root="$1"
  local decky_user="$2"
  local port="$3"
  local pid_file="$4"
  local log_file="$5"

  validate_user "$decky_user"
  validate_port "$port"

  local apprun="${engines_root}/current/squashfs-root/AppRun"
  [[ -x "$apprun" ]] || { echo "ERROR: Active OpenRGB engine AppRun not found." >&2; exit 9; }

  # Stop any stale process referenced by pid_file
  cmd_stop "$pid_file" >/dev/null 2>&1 || true

  mkdir -p "$(dirname "$pid_file")" "$(dirname "$log_file")"
  touch "$log_file"
  if [[ "$(id -u)" -eq 0 && "$decky_user" != "root" ]]; then
    chown "$decky_user" "$log_file" >/dev/null 2>&1 || true
  fi

  # Resolve real user home so OpenRGB never tries to write to /root/.config
  local user_home=""
  if command -v getent >/dev/null 2>&1; then
    user_home="$(getent passwd "$decky_user" | cut -d: -f6 || true)"
  fi
  if [[ -z "$user_home" || ! -d "$user_home" ]]; then
    user_home="/home/${decky_user}"
  fi

  # Launch strictly bound to loopback 127.0.0.1 as unprivileged DECKY_USER.
  # Prefer setpriv (execve directly in-place without a PAM wrapper session) so PID tracking is exact.
  local env_vars=(
    "QT_QPA_PLATFORM=offscreen"
    "HOME=${user_home}"
    "XDG_CONFIG_HOME=${user_home}/.config"
  )
  local cmd=("$apprun" --server --server-host 127.0.0.1 --server-port "$port" --noautoconnect)
  if [[ "$(id -u)" -eq 0 && "$decky_user" != "root" ]]; then
    local target_uid target_gid
    target_uid="$(id -u "$decky_user")"
    target_gid="$(id -g "$decky_user")"
    if command -v setpriv >/dev/null 2>&1; then
      nohup setpriv --reuid="$target_uid" --regid="$target_gid" --init-groups \
        env "${env_vars[@]}" "${cmd[@]}" >>"$log_file" 2>&1 </dev/null &
    elif command -v runuser >/dev/null 2>&1; then
      nohup runuser -u "$decky_user" -- env "${env_vars[@]}" "${cmd[@]}" >>"$log_file" 2>&1 </dev/null &
    else
      nohup su -s /bin/sh "$decky_user" -c 'exec env "$@"' -- "${env_vars[@]}" "${cmd[@]}" >>"$log_file" 2>&1 </dev/null &
    fi
  else
    nohup env "${env_vars[@]}" "${cmd[@]}" >>"$log_file" 2>&1 </dev/null &
  fi

  local pid="$!"
  printf '%s\n' "$pid" > "$pid_file"
  echo "OK: Started PID ${pid}"
}

cmd_stop() {
  local pid_file="$1"
  if [[ ! -f "$pid_file" ]]; then
    echo "OK: Not running"
    return 0
  fi

  local pid
  pid="$(cat "$pid_file" 2>/dev/null || true)"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    kill -TERM "$pid" 2>/dev/null || true
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -KILL "$pid" 2>/dev/null || true
    fi
  fi

  rm -f "$pid_file"
  echo "OK: Stopped"
}

cmd_status() {
  local pid_file="$1"
  if [[ -f "$pid_file" ]]; then
    local pid
    pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
      echo "RUNNING:${pid}"
      return 0
    fi
  fi
  echo "STOPPED"
  return 1
}

cmd_cli_off() {
  local engines_root="$1"
  local decky_user="$2"
  validate_user "$decky_user"

  local apprun="${engines_root}/current/squashfs-root/AppRun"
  [[ -x "$apprun" ]] || return 0

  QT_QPA_PLATFORM=offscreen run_as_user "$decky_user" \
    "$apprun" --noautoconnect --color 000000 >/dev/null 2>&1 || true
  echo "OK: Emergency blackout sent"
}

[[ $# -ge 1 ]] || usage
ACTION="$1"
shift

case "$ACTION" in
  extract)  [[ $# -eq 2 ]] || usage; cmd_extract "$@" ;;
  activate) [[ $# -eq 2 ]] || usage; cmd_activate "$@" ;;
  rollback) [[ $# -ge 1 && $# -le 2 ]] || usage; cmd_rollback "$@" ;;
  start)    [[ $# -eq 5 ]] || usage; cmd_start "$@" ;;
  stop)     [[ $# -eq 1 ]] || usage; cmd_stop "$@" ;;
  status)   [[ $# -eq 1 ]] || usage; cmd_status "$@" ;;
  cli-off)  [[ $# -eq 2 ]] || usage; cmd_cli_off "$@" ;;
  *) usage ;;
esac
