#!/usr/bin/env bash
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
OV_HOME="${OV_HOME:-$HOME/.openviking}"
SKILLS_REPO="${SKILLS_REPO:-$HOME/skills_bot_ai}"
EVENT_ENGINE_DIR="${EVENT_ENGINE_DIR:-$HOME/hermes-event-engine}"

if [[ -z "${XDG_RUNTIME_DIR:-}" ]]; then
  export XDG_RUNTIME_DIR="/run/user/$(id -u)"
fi
if [[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" && -S "$XDG_RUNTIME_DIR/bus" ]]; then
  export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
fi

echo "=== 1. File Permissions (expect 600) ==="
for f in \
  "$HERMES_HOME/config.yaml" \
  "$HERMES_HOME/.env" \
  "$HERMES_HOME/SOUL.md" \
  "$HERMES_HOME/memories/MEMORY.md" \
  "$HERMES_HOME/memories/USER.md" \
  "$SKILLS_REPO/.env" \
  "$OV_HOME/ov.conf" \
  "$OV_HOME/ovcli.conf" \
  "$OV_HOME/ovcli.conf.Akbar"; do
  if [[ -f "$f" ]]; then
    perm="$(stat -c '%a' "$f")"
    echo "  $perm $f"
    [[ "$perm" == "600" ]] || { echo "ERROR: $f must be mode 600 (got $perm)" >&2; exit 1; }
  fi
done

echo "=== 2. Systemd Services ==="
systemctl --user is-active --quiet openviking.service && echo "  openviking.service: active" || { echo "ERROR: openviking.service not active" >&2; exit 1; }
systemctl --user is-active --quiet hermes-gateway.service && echo "  hermes-gateway.service: active" || { echo "ERROR: hermes-gateway.service not active" >&2; exit 1; }
systemctl --user is-active --quiet hermes-event-engine.service && echo "  hermes-event-engine.service: active" || { echo "ERROR: hermes-event-engine.service not active" >&2; exit 1; }
echo "  aruna-guardian.timer: $(systemctl --user is-active aruna-guardian.timer || true)"

echo "=== 3. OpenViking Health ==="
"$HOME/.local/bin/ov" status | head -n 20

echo "=== 4. Hermes Gateway State ==="
python3 - "$HERMES_HOME/gateway_state.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print("  gateway_state:", d.get("gateway_state"), "pid:", d.get("pid"))
for k, v in (d.get("platforms") or {}).items():
    print(f"  platform {k}: {v.get('state')}")
assert d.get("gateway_state") == "running", "gateway is not running"
PY

echo "=== 5. Hermes Quant Skills ==="
SKILLS_OUT="$("$HOME/.local/bin/hermes" skills list 2>&1)"
for req in quant-research-playbook quant-subagent-orchestration skills-repo-maintenance spx-sure-regime alpaca-options-quant realtime-event-engine; do
  prefix="${req:0:18}"
  echo "$SKILLS_OUT" | grep -q "$prefix" || { echo "ERROR: missing skill $req" >&2; exit 1; }
  echo "  skill OK: $req"
done

echo "=== 6. skills_repo_diff.py + Quant Python Imports + Pytest ==="
"$SKILLS_REPO/.venv/bin/python" "$HERMES_HOME/scripts/skills_repo_diff.py" --format compact >/dev/null && echo "  skills_repo_diff.py OK"
"$SKILLS_REPO/.venv/bin/python" -c "import matplotlib, cairosvg, pyarrow, statsmodels, sklearn, arch, duckdb; print('  quant imports OK')"
(cd "$SKILLS_REPO" && .venv/bin/python -m pytest -q test_alpaca_options_quant.py test_skills_tools.py)

echo "=== 7. MCP Server Handshakes & Realtime Event Engine ==="
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
  | "$SKILLS_REPO/.venv/bin/python" "$SKILLS_REPO/alpaca_options_mcp.py" \
  | grep -q "alpaca_options_full_analysis" && echo "  alpaca_options_mcp OK"

if [[ -d "$EVENT_ENGINE_DIR" ]]; then
  printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
    | "$SKILLS_REPO/.venv/bin/python" "$EVENT_ENGINE_DIR/event_engine_mcp.py" \
    | grep -q "event_rule_add" && echo "  event_engine_mcp OK"
  "$SKILLS_REPO/.venv/bin/python" -m pytest -q "$EVENT_ENGINE_DIR/tests/test_event_engine.py"
  curl -sf http://127.0.0.1:8644/health | grep -q '"ok"' && echo "  webhook :8644 OK"
  curl -sf http://127.0.0.1:8645/health | grep -q '"ok"' && echo "  event_engine :8645 OK"
fi

echo "ALL_VERIFICATIONS_PASSED"
