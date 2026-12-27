#!/usr/bin/env bash
# DeckyRGB Secure Downloader & Verifier
# Enforces HTTPS (TLS 1.2+), domain allowlist, size cap, magic header checks, and SHA-256 verification.

set -euo pipefail
IFS=$'\n\t'

usage() {
  echo "Usage: $0 <https_url> <dest_path> [expected_sha256|none] [elf|zip|any] [max_bytes]" >&2
  exit 2
}

if [[ $# -lt 2 || $# -gt 5 ]]; then
  usage
fi

URL="$1"
DEST_PATH="$2"
EXPECTED_SHA256="${3:-none}"
MAGIC_TYPE="${4:-any}"
MAX_BYTES="${5:-262144000}" # 250 MiB default hard ceiling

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
rm -f "$TMP_FILE"
trap 'rm -f "$TMP_FILE"' EXIT

curl \
  --proto '=https' \
  --tlsv1.2 \
  --fail \
  --location \
  --max-redirs 5 \
  --connect-timeout 15 \
  --max-time 300 \
  --max-filesize "$MAX_BYTES" \
  --silent \
  --show-error \
  --user-agent "DeckyRGB/1.0.0 (+https://github.com/Cyangata/DeckyRGB)" \
  --output "$TMP_FILE" \
  "$URL"

if [[ ! -s "$TMP_FILE" ]]; then
  echo "ERROR: Downloaded file is empty." >&2
  exit 6
fi

# Verify binary magic header before trusting file
read_magic_hex() {
  od -An -tx1 -N 4 "$1" | tr -d ' \n'
}

MAGIC_HEX="$(read_magic_hex "$TMP_FILE")"
case "$MAGIC_TYPE" in
  elf)
    if [[ "$MAGIC_HEX" != "7f454c46" ]]; then
      echo "ERROR: Downloaded AppImage failed ELF header check (got ${MAGIC_HEX})." >&2
      exit 7
    fi
    ;;
  zip)
    if [[ "$MAGIC_HEX" != "504b0304" ]]; then
      echo "ERROR: Downloaded archive failed ZIP header check (got ${MAGIC_HEX})." >&2
      exit 7
    fi
    ;;
  any)
    ;;
  *)
    echo "ERROR: Unsupported magic type '${MAGIC_TYPE}'." >&2
    exit 3
    ;;
esac

ACTUAL_SHA256="$(sha256sum "$TMP_FILE" | awk '{print $1}')"
if [[ "$EXPECTED_SHA256" != "none" ]]; then
  if [[ "${ACTUAL_SHA256,,}" != "${EXPECTED_SHA256,,}" ]]; then
    echo "ERROR: SHA-256 mismatch! Expected ${EXPECTED_SHA256}, got ${ACTUAL_SHA256}." >&2
    exit 8
  fi
fi

mv -f "$TMP_FILE" "$DEST_PATH"
trap - EXIT
printf 'OK:%s\n' "$ACTUAL_SHA256"
