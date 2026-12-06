#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FAIL=0

echo "[check-no-secrets] Scanning $ROOT_DIR ..."

# 1. Forbidden filenames anywhere outside .git
FORBIDDEN_NAMES=(
  ".env"
  "auth.json"
  "ov.conf"
  "ovcli.conf"
  "ovcli.conf.Akbar"
)
for name in "${FORBIDDEN_NAMES[@]}"; do
  while IFS= read -r -d '' hit; do
    echo "ERROR: Forbidden sensitive filename found: $hit" >&2
    FAIL=1
  done < <(find "$ROOT_DIR" -path "$ROOT_DIR/.git" -prune -o -name "$name" -print0)
done

while IFS= read -r -d '' hit; do
  echo "ERROR: Encrypted or archive artifact found inside repo: $hit" >&2
  FAIL=1
done < <(find "$ROOT_DIR" -path "$ROOT_DIR/.git" -prune -o \( -name "*.enc" -o -name "*.tar.gz" -o -name "*.tgz" \) -print0)

# 2. Secret value patterns inside tracked/regular files (excluding .git)
PATTERN_KEY_PREFIX='(sk-nano-[A-Za-z0-9_-]{6,}|sk-proj-[A-Za-z0-9_-]{10,}|sk-ant-[A-Za-z0-9_-]{10,}|nvapi-[A-Za-z0-9_-]{10,}|(PK|AK)[A-Z0-9]{16,})'
PATTERN_TG_TOKEN='[0-9]{9,10}:[A-Za-z0-9_-]{30,}'
PATTERN_OV_KEY='(ZGVmYXVsdA\.[A-Za-z0-9_=-]+\.[A-Za-z0-9_=-]+|"root_api_key"[[:space:]]*:[[:space:]]*"[0-9a-fA-F]{32,}")'

# Construct known personal Telegram IDs without storing literals in source
TG_ID_1="88843""90910"
TG_ID_2="62967""31203"
PATTERN_TG_IDS="(${TG_ID_1}|${TG_ID_2})"

scan_regex() {
  local label="$1"
  local regex="$2"
  local out
  out=$(grep -rnE --exclude-dir=".git" "$regex" "$ROOT_DIR" 2>/dev/null || true)
  if [[ -n "$out" ]]; then
    echo "ERROR [$label]:" >&2
    echo "$out" >&2
    FAIL=1
  fi
}

scan_regex "API key prefix" "$PATTERN_KEY_PREFIX"
scan_regex "Telegram bot token" "$PATTERN_TG_TOKEN"
scan_regex "OpenViking API/root key" "$PATTERN_OV_KEY"
scan_regex "Personal Telegram numeric ID" "$PATTERN_TG_IDS"

if [[ "$FAIL" -ne 0 ]]; then
  echo "SECRET_SCAN_FAILED: Refusing to proceed while secrets/IDs are present." >&2
  exit 1
fi

echo "SECRET_SCAN_CLEAN"
