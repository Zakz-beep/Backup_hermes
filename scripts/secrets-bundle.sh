#!/usr/bin/env bash
set -euo pipefail

# Pack or unpack sensitive Hermes + OpenViking + skills_bot_ai credentials and memories
# into an AES-256-CBC + PBKDF2 encrypted tarball kept strictly outside Git.

usage() {
  cat <<'EOF'
Usage:
  secrets-bundle.sh pack [output_file.tar.gz.enc]
  secrets-bundle.sh unpack <input_file.tar.gz.enc>
EOF
  exit 1
}

CMD="${1:-}"
[[ -n "$CMD" ]] || usage

case "$CMD" in
  pack)
    DATE_TAG="$(date -u +%Y%m%d-%H%M)"
    DEFAULT_OUT="$HOME/.hermes/backups/hermes-secrets-bundle-${DATE_TAG}.tar.gz.enc"
    OUT_FILE="${2:-$DEFAULT_OUT}"
    mkdir -p "$(dirname "$OUT_FILE")"

    STAGE_DIR="$(mktemp -d)"
    trap 'rm -rf "$STAGE_DIR"' EXIT

    copy_rel() {
      local rel="$1"
      local src="$HOME/$rel"
      if [[ -e "$src" ]]; then
        mkdir -p "$STAGE_DIR/$(dirname "$rel")"
        cp -a "$src" "$STAGE_DIR/$rel"
      else
        echo "[warn] missing optional path: $src" >&2
      fi
    }

    copy_rel ".hermes/.env"
    copy_rel "skills_bot_ai/.env"
    copy_rel ".openviking/ov.conf"
    copy_rel ".openviking/ovcli.conf"
    copy_rel ".openviking/ovcli.conf.Akbar"
    copy_rel ".openviking/data/viking/_system/accounts.json"
    copy_rel ".openviking/data/viking/default/_system/users.json"
    copy_rel ".openviking/data/viking/default/user/default/memories"
    copy_rel ".openviking/data/viking/default/user/default/peers"
    copy_rel ".hermes/openviking/memory_mirror_registry.json"

    TMP_TGZ="$STAGE_DIR/bundle.tar.gz"
    tar -C "$STAGE_DIR" --exclude="bundle.tar.gz" -czf "$TMP_TGZ" .
    openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -in "$TMP_TGZ" -out "$OUT_FILE"
    chmod 600 "$OUT_FILE"
    echo "Packed encrypted secrets bundle -> $OUT_FILE (mode 0600)"
    ;;

  unpack)
    IN_FILE="${2:-}"
    [[ -n "$IN_FILE" && -f "$IN_FILE" ]] || { echo "Missing bundle file: $IN_FILE" >&2; exit 1; }

    STAGE_DIR="$(mktemp -d)"
    trap 'rm -rf "$STAGE_DIR"' EXIT

    TMP_TGZ="$STAGE_DIR/bundle.tar.gz"
    openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in "$IN_FILE" -out "$TMP_TGZ"
    mkdir -p "$STAGE_DIR/extracted"
    tar -C "$STAGE_DIR/extracted" -xzf "$TMP_TGZ"

    # Rewrite hardcoded /home/administrator workspace path inside ov.conf if username changed
    if [[ -f "$STAGE_DIR/extracted/.openviking/ov.conf" && "$HOME" != "/home/administrator" ]]; then
      python3 - "$STAGE_DIR/extracted/.openviking/ov.conf" "$HOME" <<'PY'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
home = sys.argv[2]
p.write_text(p.read_text(encoding="utf-8").replace("/home/administrator", home), encoding="utf-8")
PY
    fi

    cp -a "$STAGE_DIR/extracted/." "$HOME/"

    for f in \
      "$HOME/.hermes/.env" \
      "$HOME/skills_bot_ai/.env" \
      "$HOME/.openviking/ov.conf" \
      "$HOME/.openviking/ovcli.conf" \
      "$HOME/.openviking/ovcli.conf.Akbar" \
      "$HOME/.hermes/openviking/memory_mirror_registry.json"; do
      [[ -f "$f" ]] && chmod 600 "$f"
    done

    echo "Unpacked secrets & OpenViking memories into $HOME (0600 permissions applied)"
    ;;

  *)
    usage
    ;;
esac
