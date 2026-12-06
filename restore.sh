#!/usr/bin/env bash
set -euo pipefail

# One-shot idempotent migration & bootstrap script for Hermes + OpenViking + skills_bot_ai
# on a fresh Ubuntu VPS.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
OV_HOME="${OV_HOME:-$HOME/.openviking}"
SKILLS_REPO="${SKILLS_REPO:-$HOME/skills_bot_ai}"
EVENT_ENGINE_DIR="${EVENT_ENGINE_DIR:-$HOME/hermes-event-engine}"

SECRETS_BUNDLE=""
SKIP_APT=0
SKIP_INGEST=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: ./restore.sh [OPTIONS]

Options:
  --secrets-bundle <file.tar.gz.enc>  Decrypt and restore .env, ov.conf, ovcli.conf*, and OpenViking memories
  --skip-apt                          Skip apt-get installation of Ubuntu system dependencies
  --skip-ingest                       Skip OpenViking ingestion of ~/skills_bot_ai docs
  --dry-run                           Print planned actions without making changes
  -h, --help                          Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --secrets-bundle)
      SECRETS_BUNDLE="${2:-}"
      shift 2
      ;;
    --skip-apt)
      SKIP_APT=1
      shift
      ;;
    --skip-ingest)
      SKIP_INGEST=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
done

run_cmd() {
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

render_file() {
  local src="$1"
  local dst="$2"
  local main_id="${3:-__TELEGRAM_MAIN_CHAT_ID__}"
  local aruna_id="${4:-__TELEGRAM_ARUNA_USER_ID__}"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] render $src -> $dst"
    return 0
  fi
  mkdir -p "$(dirname "$dst")"
  python3 - "$src" "$dst" "$HOME" "$main_id" "$aruna_id" <<'PY'
import pathlib, sys
src, dst, home_dir, main_id, aruna_id = sys.argv[1:6]
txt = pathlib.Path(src).read_text(encoding="utf-8")
txt = txt.replace("__HOME__", home_dir)
txt = txt.replace("__TELEGRAM_MAIN_CHAT_ID__", main_id)
txt = txt.replace("__TELEGRAM_ARUNA_USER_ID__", aruna_id)
pathlib.Path(dst).write_text(txt, encoding="utf-8")
PY
}

echo "=== [1/8] System Dependencies ==="
if [[ "$SKIP_APT" -eq 0 ]]; then
  SUDO=""
  if [[ "$(id -u)" -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  fi
  if command -v apt-get >/dev/null 2>&1; then
    run_cmd $SUDO apt-get update -qq
    run_cmd $SUDO apt-get install -y -qq git curl sqlite3 openssl libcairo2 libpangocairo-1.0-0 python3 python3-venv python3-pip jq
  else
    echo "[warn] apt-get not found; ensure git, curl, sqlite3, openssl, libcairo2, python3-venv are installed."
  fi
fi

export PATH="$HOME/.local/bin:$PATH"

echo "=== [2/8] uv + OpenViking v0.5.7 ==="
if ! command -v uv >/dev/null 2>&1; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] install uv via astral.sh"
  else
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
fi

if ! command -v openviking-server >/dev/null 2>&1; then
  run_cmd uv tool install openviking==0.5.7
fi

echo "=== [3/8] Hermes Agent + Pinned Plugins ==="
if [[ ! -d "$HERMES_HOME/hermes-agent" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] install Hermes Agent via NousResearch install.sh"
  else
    curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash
  fi
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
  mkdir -p "$HERMES_HOME"/{memories,cron,plugins,scripts,guardian,skills,cache}
  if [[ ! -d "$HERMES_HOME/plugins/openviking" ]]; then
    "$HOME/.local/bin/hermes" plugins install "volcengine/OpenViking/examples/hermes-plugin" --ref "e855796c83f9eb575d9b0f3082926660730f6a63" --enable || true
  fi
  if [[ ! -d "$HERMES_HOME/plugins/hermes-multibot" ]]; then
    "$HOME/.local/bin/hermes" plugins install "ivanvanes18/hermes-multibot#plugin" --ref "e08ae1e09449a0ba7da2a2987b0ea0563bfb8bc3" --enable || true
  fi
fi

echo "=== [4/8] Clone skills_bot_ai + Apply Overlay + Quant Python Stack ==="
if [[ ! -d "$SKILLS_REPO/.git" ]]; then
  run_cmd git clone https://github.com/Zakz-beep/skills_bot_ai.git "$SKILLS_REPO"
fi

if [[ -d "$ROOT_DIR/overlay/skills_bot_ai" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] apply overlay/skills_bot_ai -> $SKILLS_REPO"
  else
    python3 - "$ROOT_DIR/overlay/skills_bot_ai" "$SKILLS_REPO" "$HOME" <<'PY'
import pathlib, shutil, sys
src_root = pathlib.Path(sys.argv[1])
dst_root = pathlib.Path(sys.argv[2])
home_dir = sys.argv[3]
for src in src_root.rglob("*"):
    if not src.is_file():
        continue
    rel = src.relative_to(src_root)
    dst = dst_root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        txt = src.read_text(encoding="utf-8").replace("__HOME__", home_dir)
        dst.write_text(txt, encoding="utf-8")
        shutil.copymode(src, dst)
    except UnicodeDecodeError:
        shutil.copy2(src, dst)
PY
  fi
fi

if [[ ! -x "$SKILLS_REPO/.venv/bin/python" ]]; then
  run_cmd python3 -m venv "$SKILLS_REPO/.venv"
fi
run_cmd "$SKILLS_REPO/.venv/bin/pip" install --upgrade pip
run_cmd "$SKILLS_REPO/.venv/bin/pip" install --upgrade \
  numpy pandas scipy requests pytest \
  matplotlib cairosvg pyarrow statsmodels scikit-learn arch duckdb \
  websockets httpx

echo "=== [5/8] Secrets & OpenViking Credentials ==="
RESTORED_BUNDLE=0
if [[ -n "$SECRETS_BUNDLE" ]]; then
  run_cmd "$ROOT_DIR/scripts/secrets-bundle.sh" unpack "$SECRETS_BUNDLE"
  RESTORED_BUNDLE=1
else
  if [[ "$DRY_RUN" -eq 0 ]]; then
    [[ -f "$HERMES_HOME/.env" ]] || cp "$ROOT_DIR/templates/hermes.env.template" "$HERMES_HOME/.env"
    [[ -f "$SKILLS_REPO/.env" ]] || cp "$ROOT_DIR/templates/skills_bot_ai.env.template" "$SKILLS_REPO/.env"
    mkdir -p "$OV_HOME"
    [[ -f "$OV_HOME/ov.conf" ]] || render_file "$ROOT_DIR/templates/ov.conf.template" "$OV_HOME/ov.conf"
    [[ -f "$OV_HOME/ovcli.conf" ]] || cp "$ROOT_DIR/templates/ovcli.conf.template" "$OV_HOME/ovcli.conf"
    [[ -f "$OV_HOME/ovcli.conf.Akbar" ]] || cp "$OV_HOME/ovcli.conf" "$OV_HOME/ovcli.conf.Akbar"
    chmod 600 "$HERMES_HOME/.env" "$SKILLS_REPO/.env" "$OV_HOME/ov.conf" "$OV_HOME/ovcli.conf" "$OV_HOME/ovcli.conf.Akbar"
  else
    echo "[dry-run] install secret templates if missing"
  fi
fi

# Ensure WEBHOOK_SECRET is populated for hermes-event-engine <-> gateway HMAC V2
if [[ "$DRY_RUN" -eq 0 && -f "$HERMES_HOME/.env" ]]; then
  if ! grep -qE '^WEBHOOK_SECRET=[0-9a-fA-F]{16,}' "$HERMES_HOME/.env"; then
    NEW_WEBHOOK_SECRET="$(openssl rand -hex 32)"
    if grep -qE '^WEBHOOK_SECRET=' "$HERMES_HOME/.env"; then
      sed -i "s|^WEBHOOK_SECRET=.*|WEBHOOK_SECRET=$NEW_WEBHOOK_SECRET|" "$HERMES_HOME/.env"
    else
      {
        echo ""
        echo "WEBHOOK_ENABLED=true"
        echo "WEBHOOK_HOST=127.0.0.1"
        echo "WEBHOOK_PORT=8644"
        echo "WEBHOOK_SECRET=$NEW_WEBHOOK_SECRET"
      } >> "$HERMES_HOME/.env"
    fi
    chmod 600 "$HERMES_HOME/.env"
  fi
fi

# Extract Telegram IDs from .env for rendering config.yaml and cron/jobs.json
MAIN_TG_ID="__TELEGRAM_MAIN_CHAT_ID__"
ARUNA_TG_ID="__TELEGRAM_ARUNA_USER_ID__"
if [[ "$DRY_RUN" -eq 0 && -f "$HERMES_HOME/.env" ]]; then
  MAIN_TG_ID="$(grep -E '^TELEGRAM_HOME_CHANNEL=' "$HERMES_HOME/.env" | head -n1 | cut -d= -f2- | tr -d "\"'[:space:]" || true)"
  ARUNA_TG_ID="$(grep -E '^TELEGRAM_ARUNA_USER_ID=' "$HERMES_HOME/.env" | head -n1 | cut -d= -f2- | tr -d "\"'[:space:]" || true)"
  [[ -n "$MAIN_TG_ID" ]] || MAIN_TG_ID="__TELEGRAM_MAIN_CHAT_ID__"
  [[ -n "$ARUNA_TG_ID" ]] || ARUNA_TG_ID="$MAIN_TG_ID"
fi

echo "=== [6/8] Restore Hermes Config, Persona, Cron, Scripts, Guardian & Skills ==="
render_file "$ROOT_DIR/hermes/config.yaml.tmpl" "$HERMES_HOME/config.yaml" "$MAIN_TG_ID" "$ARUNA_TG_ID"
render_file "$ROOT_DIR/hermes/SOUL.md" "$HERMES_HOME/SOUL.md"
render_file "$ROOT_DIR/hermes/memories/MEMORY.md" "$HERMES_HOME/memories/MEMORY.md"
render_file "$ROOT_DIR/hermes/memories/USER.md" "$HERMES_HOME/memories/USER.md"
render_file "$ROOT_DIR/hermes/cron/jobs.json.tmpl" "$HERMES_HOME/cron/jobs.json" "$MAIN_TG_ID" "$ARUNA_TG_ID"

if [[ "$DRY_RUN" -eq 0 ]]; then
  chmod 600 "$HERMES_HOME/config.yaml" "$HERMES_HOME/SOUL.md" "$HERMES_HOME/memories/MEMORY.md" "$HERMES_HOME/memories/USER.md" "$HERMES_HOME/cron/jobs.json"
  [[ -f "$ROOT_DIR/openviking/ovcli.settings.conf" ]] && cp -a "$ROOT_DIR/openviking/ovcli.settings.conf" "$OV_HOME/ovcli.settings.conf"

  for f in "$ROOT_DIR/hermes/scripts/"*; do
    [[ -f "$f" ]] || continue
    base="$(basename "$f")"
    render_file "$f" "$HERMES_HOME/scripts/$base"
    chmod +x "$HERMES_HOME/scripts/$base"
  done

  for sub in monitors tests; do
    mkdir -p "$HERMES_HOME/guardian/$sub"
    for f in "$ROOT_DIR/hermes/guardian/$sub/"*; do
      [[ -f "$f" ]] || continue
      base="$(basename "$f")"
      render_file "$f" "$HERMES_HOME/guardian/$sub/$base"
      [[ -x "$f" ]] && chmod +x "$HERMES_HOME/guardian/$sub/$base"
    done
  done
  mkdir -p "$HERMES_HOME/guardian"/{logs,reports,state,backups}

  for f in $(cd "$ROOT_DIR/hermes/skills" && find . -type f); do
    rel="${f#./}"
    render_file "$ROOT_DIR/hermes/skills/$rel" "$HERMES_HOME/skills/$rel"
  done

  if [[ -d "$ROOT_DIR/hermes-event-engine" ]]; then
    mkdir -p "$EVENT_ENGINE_DIR" "$HERMES_HOME/event_engine"
    for f in $(cd "$ROOT_DIR/hermes-event-engine" && find . -type f); do
      rel="${f#./}"
      render_file "$ROOT_DIR/hermes-event-engine/$rel" "$EVENT_ENGINE_DIR/$rel"
      [[ -x "$ROOT_DIR/hermes-event-engine/$rel" ]] && chmod +x "$EVENT_ENGINE_DIR/$rel"
    done
    if [[ -f "$ROOT_DIR/hermes/event_engine_rules.json" && ! -f "$HERMES_HOME/event_engine/events.db" ]]; then
      render_file "$ROOT_DIR/hermes/event_engine_rules.json" "$HERMES_HOME/event_engine/initial_rules.json"
      "$SKILLS_REPO/.venv/bin/python" "$EVENT_ENGINE_DIR/event_engine_cli.py" import-rules "$HERMES_HOME/event_engine/initial_rules.json"
      rm -f "$HERMES_HOME/event_engine/initial_rules.json"
      chmod 600 "$HERMES_HOME/event_engine/events.db"
    fi
  fi
fi

echo "=== [7/8] Install Systemd User Services & Bootstrap OpenViking ==="
UNIT_DIR="$HOME/.config/systemd/user"
if [[ "$DRY_RUN" -eq 0 ]]; then
  mkdir -p "$UNIT_DIR"
  render_file "$ROOT_DIR/templates/systemd/openviking.service.tmpl" "$UNIT_DIR/openviking.service"
  render_file "$ROOT_DIR/templates/systemd/hermes-gateway.service.tmpl" "$UNIT_DIR/hermes-gateway.service"
  render_file "$ROOT_DIR/templates/systemd/hermes-event-engine.service.tmpl" "$UNIT_DIR/hermes-event-engine.service"
  render_file "$ROOT_DIR/templates/systemd/aruna-guardian.service.tmpl" "$UNIT_DIR/aruna-guardian.service"
  render_file "$ROOT_DIR/templates/systemd/aruna-guardian.timer.tmpl" "$UNIT_DIR/aruna-guardian.timer"

  if [[ -z "${XDG_RUNTIME_DIR:-}" ]]; then
    export XDG_RUNTIME_DIR="/run/user/$(id -u)"
  fi
  if [[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" && -S "$XDG_RUNTIME_DIR/bus" ]]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
  fi

  if command -v loginctl >/dev/null 2>&1; then
    sudo loginctl enable-linger "$USER" >/dev/null 2>&1 || loginctl enable-linger "$USER" >/dev/null 2>&1 || true
  fi

  if grep -q "__NANOGPT_API_KEY__" "$OV_HOME/ov.conf" || grep -qE '^HERMES_CUSTOM_API_NANO_GPT_COM_API_V1_C67CFD77_API_KEY=$' "$HERMES_HOME/.env"; then
    echo ""
    echo "[ACTION REQUIRED] Placeholder secrets detected in ~/.hermes/.env or ~/.openviking/ov.conf."
    echo "Fill in your real API keys and tokens (or re-run with --secrets-bundle <file.tar.gz.enc>), then run:"
    echo "  systemctl --user daemon-reload"
    echo "  systemctl --user enable --now openviking.service hermes-gateway.service hermes-event-engine.service aruna-guardian.timer"
    echo "  $ROOT_DIR/verify.sh"
    exit 0
  fi

  systemctl --user daemon-reload
  systemctl --user enable --now openviking.service
  echo "[restore] Waiting for OpenViking health check..."
  for _ in $(seq 1 30); do
    if "$HOME/.local/bin/ov" health >/dev/null 2>&1; then
      break
    fi
    sleep 2
  done

  if [[ "$SKIP_INGEST" -eq 0 ]]; then
    echo "[restore] Ingesting skills_bot_ai context & research docs into OpenViking..."
    if ! "$HOME/.local/bin/ov" ls "viking://resources/skills_bot_ai" >/dev/null 2>&1; then
      "$HOME/.local/bin/ov" add-resource "$SKILLS_REPO/context" --parent-auto-create "viking://resources/skills_bot_ai" --include "*.md" --tags "domain=quant,source=skills_bot_ai,type=context" --wait
      "$HOME/.local/bin/ov" add-resource "$SKILLS_REPO/AGENTS.md" --to "viking://resources/skills_bot_ai/AGENTS.md" --tags "domain=quant,source=skills_bot_ai,type=index" --wait
      "$HOME/.local/bin/ov" add-resource "$SKILLS_REPO/research/equitas_spx_regime/README.md" --to "viking://resources/skills_bot_ai/research/equitas_spx_regime.md" --tags "domain=quant,source=skills_bot_ai,type=research" --wait
      "$HOME/.local/bin/ov" add-resource "$SKILLS_REPO/research/oil_cl_ho_1m/README.md" --to "viking://resources/skills_bot_ai/research/oil_cl_ho_1m.md" --tags "domain=quant,source=skills_bot_ai,type=research" --wait
      "$HOME/.local/bin/ov" add-resource "$SKILLS_REPO/research/natgas/README.md" --to "viking://resources/skills_bot_ai/research/natgas.md" --tags "domain=quant,source=skills_bot_ai,type=research" --wait
      "$HOME/.local/bin/ov" add-resource "$SKILLS_REPO/research/eia_wti/README.md" --to "viking://resources/skills_bot_ai/research/eia_wti.md" --tags "domain=quant,source=skills_bot_ai,type=research" --wait
      "$HOME/.local/bin/ov" wait
    fi
  fi

  if [[ "$RESTORED_BUNDLE" -eq 1 ]]; then
    echo "[restore] Reindexing restored OpenViking memories..."
    "$HOME/.local/bin/ov" reindex "viking://user/default/memories" --mode semantic_and_vectors --force --wait false || true
    "$HOME/.local/bin/ov" reindex "viking://user/default/peers" --mode semantic_and_vectors --force --wait false || true
    "$HOME/.local/bin/ov" wait || true
  fi

  systemctl --user enable --now aruna-guardian.timer hermes-gateway.service hermes-event-engine.service
  sleep 8
fi

echo "=== [8/8] Post-Migration Verification ==="
if [[ "$DRY_RUN" -eq 0 ]]; then
  "$ROOT_DIR/verify.sh"
else
  echo "[dry-run] complete"
fi
