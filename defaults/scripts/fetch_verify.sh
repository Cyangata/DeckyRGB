#!/usr/bin/env bash
# DeckyRGB Resilient Resumable Downloader & Verifier
# Enforces HTTPS (TLS 1.2+), domain allowlist, HTTP Range resume (-C -), stall detection
# (instead of hard total timeouts that break slow connections), magic header checks, and SHA-256.

set -euo pipefail
IFS=$'\n\t'

usage() {
  echo "Usage: $0 <https_url> <dest_path> [expected_sha256|none] [elf|zip|any] [max_bytes] [--resume]" >&2
  exit 2
}

if [[ $# -lt 2 || $# -gt 6 ]]; then
  usage
fi

URL="$1"
DEST_PATH="$2"
EXPECTED_SHA256="${3:-none}"
MAGIC_TYPE="${4:-any}"
MAX_BYTES="${5:-262144000}" # 250 MiB default hard ceiling
RESUME_FLAG="${6:-}"

if [[ ! "$MAX_BYTES" =~ ^[0-9]+$ ]]; then
  echo "ERROR: Invalid max_bytes parameter." >&2
  exit 3
fi

# Strict domain allowlist
is_allowed_url() {
  local target="$1"
  case "$target" in
    https://openrgb.org/*) return 0 ;;
    https://gitlab.com/CalcProgrammer1/OpenRGB/*) return 0 ;;
    https://codeberg.org/OpenRGB/*) return 0 ;;
    https://github.com/Cyangata/DeckyRGB/*) return 0 ;;
    https://api.github.com/repos/Cyangata/DeckyRGB/*) return 0 ;;
    https://github.com/localsend/localsend/*) return 0 ;;
    https://api.github.com/repos/localsend/localsend/*) return 0 ;;
    *) return 1 ;;
  esac
}

if ! is_allowed_url "$URL"; then
  echo "ERROR: URL rejected by DeckyRGB domain allowlist." >&2
  exit 4
fi

if [[ "$EXPECTED_SHA256" != "none" && ! "$EXPECTED_SHA256" =~ ^[0-9a-fA-F]{64}$ ]]; then
  echo "ERROR: Invalid SHA-256 format." >&2
  exit 5
fi

DEST_DIR="$(dirname "$DEST_PATH")"
mkdir -p "$DEST_DIR"
TMP_FILE="${DEST_PATH}.part"
URL_META="${DEST_PATH}.part.url"

# Preserve .part ONLY when resuming the exact same URL; otherwise start cleanly
if [[ "$RESUME_FLAG" == "--resume" && -f "$TMP_FILE" && -f "$URL_META" ]]; then
  PREV_URL="$(cat "$URL_META" 2>/dev/null || true)"
  if [[ "$PREV_URL" != "$URL" ]]; then
    rm -f "$TMP_FILE" "$URL_META"
  fi
else
  rm -f "$TMP_FILE" "$URL_META"
fi

printf '%s\n' "$URL" > "$URL_META"

# Use stall detection (--speed-limit 1024 --speed-time 25) instead of --max-time so very slow
# steady connections NEVER get killed, while frozen/dropped networks fail fast and resume cleanly.
CURL_ARGS=(
  --proto '=https'
  --tlsv1.2
  --fail
  --location
  --max-redirs 5
  --connect-timeout 20
  --speed-limit 1024
  --speed-time 25
  --max-filesize "$MAX_BYTES"
  --silent
  --show-error
  --user-agent "DeckyRGB/1.1.1 (+https://github.com/Cyangata/DeckyRGB)"
  --output "$TMP_FILE"
)

if [[ "$RESUME_FLAG" == "--resume" && -s "$TMP_FILE" ]]; then
  CURL_ARGS=(-C - "${CURL_ARGS[@]}")
fi

set +e
curl "${CURL_ARGS[@]}" "$URL"
CURL_RC=$?
set -e

# HTTP 416 (Range Not Satisfiable) or curl 33 (server does not support byte ranges):
# clear partial file so the caller can cleanly retry from byte 0.
if [[ "$CURL_RC" -eq 33 ]]; then
  rm -f "$TMP_FILE" "$URL_META"
  echo "ERROR: Server rejected Range request (curl 33); partial cleared." >&2
  exit 33
fi

if [[ "$CURL_RC" -ne 0 ]]; then
  # Intentionally KEEP $TMP_FILE and $URL_META on transient network/stall/suspend errors so next attempt resumes!
  echo "ERROR: Download interrupted (curl ${CURL_RC}); partial preserved for resume." >&2
  exit "$CURL_RC"
fi

if [[ ! -s "$TMP_FILE" ]]; then
  rm -f "$TMP_FILE" "$URL_META"
  echo "ERROR: Downloaded file is empty." >&2
  exit 6
fi

# Verify binary magic header before trusting file (delete corrupt partial on mismatch)
read_magic_hex() {
  od -An -tx1 -N 4 "$1" | tr -d ' \n'
}

MAGIC_HEX="$(read_magic_hex "$TMP_FILE")"
case "$MAGIC_TYPE" in
  elf)
    if [[ "$MAGIC_HEX" != "7f454c46" ]]; then
      rm -f "$TMP_FILE" "$URL_META"
      echo "ERROR: Downloaded AppImage failed ELF header check (got ${MAGIC_HEX})." >&2
      exit 7
    fi
    ;;
  zip)
    if [[ "$MAGIC_HEX" != "504b0304" ]]; then
      rm -f "$TMP_FILE" "$URL_META"
      echo "ERROR: Downloaded archive failed ZIP header check (got ${MAGIC_HEX})." >&2
      exit 7
    fi
    ;;
  any)
    ;;
  *)
    rm -f "$TMP_FILE" "$URL_META"
    echo "ERROR: Unsupported magic type '${MAGIC_TYPE}'." >&2
    exit 3
    ;;
esac

ACTUAL_SHA256="$(sha256sum "$TMP_FILE" | awk '{print $1}')"
if [[ "$EXPECTED_SHA256" != "none" ]]; then
  if [[ "${ACTUAL_SHA256,,}" != "${EXPECTED_SHA256,,}" ]]; then
    rm -f "$TMP_FILE" "$URL_META"
    echo "ERROR: SHA-256 mismatch! Expected ${EXPECTED_SHA256}, got ${ACTUAL_SHA256}." >&2
    exit 8
  fi
fi

mv -f "$TMP_FILE" "$DEST_PATH"
rm -f "$URL_META"
printf 'OK:%s\n' "$ACTUAL_SHA256"
