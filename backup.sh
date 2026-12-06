#!/usr/bin/env bash
set -euo pipefail

# Export a sanitized, secret-free snapshot of Hermes + OpenViking + skills_bot_ai
# from the live VPS into this Backup_hermes repository.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
OV_HOME="${OV_HOME:-$HOME/.openviking}"
SKILLS_REPO="${SKILLS_REPO:-$HOME/skills_bot_ai}"
EVENT_ENGINE_DIR="${EVENT_ENGINE_DIR:-$HOME/hermes-event-engine}"

echo "[backup] Exporting sanitized snapshot into $ROOT_DIR ..."

# Clean exported snapshot directories to mirror live state accurately
rm -rf "$ROOT_DIR/hermes/skills" "$ROOT_DIR/hermes/guardian" "$ROOT_DIR/hermes/scripts" "$ROOT_DIR/overlay/skills_bot_ai" "$ROOT_DIR/hermes-event-engine"
mkdir -p "$ROOT_DIR/hermes"/{memories,cron,plugins,scripts,guardian,skills} "$ROOT_DIR/openviking" "$ROOT_DIR/overlay/skills_bot_ai" "$ROOT_DIR/hermes-event-engine"

# 1. Sanitize config.yaml, SOUL.md, memories, cron/jobs.json
python3 - "$HOME" "$HERMES_HOME" "$ROOT_DIR" <<'PY'
import json
import os
import pathlib
import re
import sys

home_dir = sys.argv[1]
hermes_home = pathlib.Path(sys.argv[2])
root_dir = pathlib.Path(sys.argv[3])

def sanitize_home(text: str) -> str:
    text = text.replace(home_dir, "__HOME__")
    if home_dir != "/home/administrator":
        text = text.replace("/home/administrator", "__HOME__")
    return text

# Read personal Telegram IDs dynamically from live .env / config.yaml (never hardcode literals)
env_path = hermes_home / ".env"
main_tg_ids: set[str] = set()
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^(TELEGRAM_ALLOWED_USERS|TELEGRAM_HOME_CHANNEL)=(.+)$", line.strip())
        if m:
            for tok in re.split(r"[,\s'\"]+", m.group(2)):
                if tok.isdigit():
                    main_tg_ids.add(tok)

# config.yaml -> hermes/config.yaml.tmpl
cfg_text = (hermes_home / "config.yaml").read_text(encoding="utf-8")
cfg_text = sanitize_home(cfg_text)

# Detect multibot allowed_users numeric IDs dynamically and replace with __TELEGRAM_ARUNA_USER_ID__
aruna_ids = set(re.findall(r"allowed_users:\s*\[['\"]?(\d+)['\"]?\]", cfg_text))
for uid in sorted(aruna_ids, key=len, reverse=True):
    cfg_text = cfg_text.replace(uid, "__TELEGRAM_ARUNA_USER_ID__")

(root_dir / "hermes" / "config.yaml.tmpl").write_text(cfg_text, encoding="utf-8")

# SOUL.md, MEMORY.md, USER.md
(root_dir / "hermes" / "SOUL.md").write_text(
    sanitize_home((hermes_home / "SOUL.md").read_text(encoding="utf-8")), encoding="utf-8"
)
(root_dir / "hermes" / "memories" / "MEMORY.md").write_text(
    sanitize_home((hermes_home / "memories" / "MEMORY.md").read_text(encoding="utf-8")), encoding="utf-8"
)
(root_dir / "hermes" / "memories" / "USER.md").write_text(
    sanitize_home((hermes_home / "memories" / "USER.md").read_text(encoding="utf-8")), encoding="utf-8"
)

# cron/jobs.json -> hermes/cron/jobs.json.tmpl
jobs_raw = json.loads((hermes_home / "cron" / "jobs.json").read_text(encoding="utf-8"))
transient_null_keys = (
    "fire_claim",
    "last_delivery_error",
    "last_dispatch",
    "last_error",
    "last_failure",
    "last_run_at",
    "last_status",
    "monitor_state",
    "next_run_at",
    "paused_at",
    "paused_reason",
    "state",
)
for job in jobs_raw.get("jobs", []):
    for k in transient_null_keys:
        if k in job:
            job[k] = None
    if "failure_streak" in job:
        job["failure_streak"] = 0
    if "last_delivery_unverified" in job:
        job["last_delivery_unverified"] = False

jobs_text = json.dumps(jobs_raw, indent=2, ensure_ascii=False)
jobs_text = sanitize_home(jobs_text)
for cid in sorted(main_tg_ids, key=len, reverse=True):
    jobs_text = jobs_text.replace(cid, "__TELEGRAM_MAIN_CHAT_ID__")
(root_dir / "hermes" / "cron" / "jobs.json.tmpl").write_text(jobs_text + "\n", encoding="utf-8")
PY

# 2. Plugin install metadata & OpenViking non-secret settings
cp -a "$HERMES_HOME/plugins/.install-metadata.json" "$ROOT_DIR/hermes/plugins/install-metadata.json"
if [[ -f "$OV_HOME/ovcli.settings.conf" ]]; then
  cp -a "$OV_HOME/ovcli.settings.conf" "$ROOT_DIR/openviking/ovcli.settings.conf"
fi

# 3. Custom scripts
for f in "$HERMES_HOME/scripts/"*; do
  [[ -f "$f" ]] || continue
  base="$(basename "$f")"
  sed -e "s|$HOME|__HOME__|g" -e "s|/home/administrator|__HOME__|g" "$f" > "$ROOT_DIR/hermes/scripts/$base"
  if [[ -x "$f" ]]; then
    chmod +x "$ROOT_DIR/hermes/scripts/$base"
  fi
done

# 4. Guardian monitors & tests (exclude caches/logs/backups)
mkdir -p "$ROOT_DIR/hermes/guardian/monitors" "$ROOT_DIR/hermes/guardian/tests"
for sub in monitors tests; do
  if [[ -d "$HERMES_HOME/guardian/$sub" ]]; then
    for f in "$HERMES_HOME/guardian/$sub/"*; do
      [[ -f "$f" ]] || continue
      base="$(basename "$f")"
      sed -e "s|$HOME|__HOME__|g" -e "s|/home/administrator|__HOME__|g" "$f" > "$ROOT_DIR/hermes/guardian/$sub/$base"
      [[ -x "$f" ]] && chmod +x "$ROOT_DIR/hermes/guardian/$sub/$base"
    done
  fi
done

# 5. Custom local Hermes skills
CUSTOM_SKILLS=(
  "quant/credit-spread-regime"
  "quant/quant-research-playbook"
  "quant/quant-subagent-orchestration"
  "quant/realtime-event-engine"
  "quant/ticker-level-map"
  "creative/svg-dashboard-rendering"
  "openviking-memory-maintenance"
  "skills-repo-maintenance"
  "software-development/repo-onboarding"
)
for sk in "${CUSTOM_SKILLS[@]}"; do
  if [[ -d "$HERMES_HOME/skills/$sk" ]]; then
    mkdir -p "$ROOT_DIR/hermes/skills/$sk"
    cp -a "$HERMES_HOME/skills/$sk/." "$ROOT_DIR/hermes/skills/$sk/"
  fi
done

# Sanitize $HOME paths inside backed-up skills
find "$ROOT_DIR/hermes/skills" -type f -name "*.md" -print0 | xargs -0 -r sed -i -e "s|$HOME|__HOME__|g" -e "s|/home/administrator|__HOME__|g"

# 6. skills_bot_ai local overlay (modified tracked files + untracked custom tools/references/scripts)
if [[ -d "$SKILLS_REPO/.git" ]]; then
  python3 - "$SKILLS_REPO" "$ROOT_DIR/overlay/skills_bot_ai" "$HOME" <<'PY'
import pathlib
import shutil
import subprocess
import sys

repo = pathlib.Path(sys.argv[1])
dst_root = pathlib.Path(sys.argv[2])
home_dir = sys.argv[3]

skip_exact = {".env", ".gitignore"}
skip_parts = {"__pycache__", ".venv", ".pytest_cache", ".git", "Data_market"}

res = subprocess.run(
    ["git", "-C", str(repo), "status", "--porcelain"],
    capture_output=True, text=True, check=True,
)
paths: list[pathlib.Path] = []
for line in res.stdout.splitlines():
    if not line.strip():
        continue
    rel = line[3:].strip().split(" -> ")[-1].rstrip("/")
    if rel in skip_exact:
        continue
    p = repo / rel
    if p.is_dir():
        for child in p.rglob("*"):
            if child.is_file() and not (set(child.parts) & skip_parts):
                paths.append(child)
    elif p.is_file() and not (set(p.parts) & skip_parts):
        paths.append(p)

for src in sorted(set(paths)):
    rel = src.relative_to(repo)
    dst = dst_root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = src.read_text(encoding="utf-8")
        text = text.replace(home_dir, "__HOME__").replace("/home/administrator", "__HOME__")
        dst.write_text(text, encoding="utf-8")
        shutil.copymode(src, dst)
    except UnicodeDecodeError:
        shutil.copy2(src, dst)
print(f"[backup] Exported {len(set(paths))} overlay file(s) from skills_bot_ai")
PY
fi

# 6b. Real-Time Event-Driven Engine source & sanitized event rules
if [[ -d "$EVENT_ENGINE_DIR" ]]; then
  python3 - "$EVENT_ENGINE_DIR" "$ROOT_DIR/hermes-event-engine" "$HOME" <<'PY'
import pathlib
import shutil
import sys

src_root = pathlib.Path(sys.argv[1])
dst_root = pathlib.Path(sys.argv[2])
home_dir = sys.argv[3]
skip_parts = {"__pycache__", ".pytest_cache", ".venv", ".git"}
skip_suffixes = {".pyc", ".db", ".db-wal", ".db-shm", ".log"}

count = 0
for src in sorted(src_root.rglob("*")):
    if not src.is_file():
        continue
    if set(src.parts) & skip_parts or src.suffix in skip_suffixes or any(src.name.endswith(s) for s in (".db-wal", ".db-shm")):
        continue
    rel = src.relative_to(src_root)
    dst = dst_root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        txt = src.read_text(encoding="utf-8")
        txt = txt.replace(home_dir, "__HOME__").replace("/home/administrator", "__HOME__")
        dst.write_text(txt, encoding="utf-8")
        shutil.copymode(src, dst)
    except UnicodeDecodeError:
        shutil.copy2(src, dst)
    count += 1
print(f"[backup] Exported {count} file(s) from hermes-event-engine")
PY

  if [[ -f "$EVENT_ENGINE_DIR/event_engine_cli.py" && -x "$SKILLS_REPO/.venv/bin/python" ]]; then
    "$SKILLS_REPO/.venv/bin/python" "$EVENT_ENGINE_DIR/event_engine_cli.py" export-rules \
      | sed -e "s|$HOME|__HOME__|g" -e "s|/home/administrator|__HOME__|g" \
      > "$ROOT_DIR/hermes/event_engine_rules.json"
    echo "[backup] Exported hermes/event_engine_rules.json"
  fi
fi

# 7. Hard secret & personal-ID gate
"$ROOT_DIR/scripts/check-no-secrets.sh"

echo ""
echo "[backup] Snapshot ready. Git status:"
git -C "$ROOT_DIR" status --short
echo ""
echo "Next steps:"
echo "  1. (Optional/Recommended when migrating VPS) Encrypt private keys + OpenViking memories:"
echo "     $ROOT_DIR/scripts/secrets-bundle.sh pack"
echo "  2. Commit & push sanitized repo:"
echo "     git -C $ROOT_DIR add . && git -C $ROOT_DIR commit -m 'chore: update backup snapshot' && git -C $ROOT_DIR push -u origin main"
