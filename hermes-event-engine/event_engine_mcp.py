"""Zero-dependency stdio MCP server for Hermes Realtime Event Engine."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
from typing import Any

import httpx

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from engine.models import extract_dot_path, validate_rule_spec  # noqa: E402
from engine.producers.cli_probe_runner import execute_cli_probe  # noqa: E402
from engine.registry import DEFAULT_DB_PATH, RuleRegistry  # noqa: E402

SERVER_INFO = {"name": "event-engine", "version": "0.1.0"}
PROTOCOL_VERSION = "2024-11-05"
CONTROL_URL = f"http://127.0.0.1:{os.getenv('EVENT_ENGINE_CONTROL_PORT', '8645')}"

TOOLS = [
    {
        "name": "event_rule_test",
        "description": (
            "Dry-run validate a rule before arming. For cli_probe rules, executes the allowlisted ~/skills_bot_ai CLI, "
            "parses JSON, and tests extract_path. For stream_threshold, checks live cached metrics."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "rule_spec": {"type": "object", "description": "Declarative rule specification object."}
            },
            "required": ["rule_spec"],
        },
    },
    {
        "name": "event_rule_add",
        "description": "Validate, save, and hot-reload a new realtime event rule (stream_threshold, cli_probe, confluence, countdown).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rule_spec": {"type": "object"},
                "overwrite": {"type": "boolean", "default": False},
            },
            "required": ["rule_spec"],
        },
    },
    {
        "name": "event_rule_list",
        "description": "List armed/paused event rules with last observed value, hit count, and last fired timestamp.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["all", "active", "paused"], "default": "all"}
            },
        },
    },
    {
        "name": "event_rule_update",
        "description": "Patch fields of an existing event rule and hot-reload the engine.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rule_id": {"type": "string"},
                "patch": {"type": "object"},
            },
            "required": ["rule_id", "patch"],
        },
    },
    {
        "name": "event_rule_pause",
        "description": "Pause (disable) an existing event rule without deleting it.",
        "inputSchema": {
            "type": "object",
            "properties": {"rule_id": {"type": "string"}},
            "required": ["rule_id"],
        },
    },
    {
        "name": "event_rule_delete",
        "description": "Delete an event rule permanently and hot-reload the engine.",
        "inputSchema": {
            "type": "object",
            "properties": {"rule_id": {"type": "string"}},
            "required": ["rule_id"],
        },
    },
    {
        "name": "event_engine_status",
        "description": "Check live WebSocket stream health, active rule counts, RAM usage, daily LLM wake budget, and recent fired events.",
        "inputSchema": {
            "type": "object",
            "properties": {"tail": {"type": "integer", "default": 10}},
        },
    },
]


def _get_registry() -> RuleRegistry:
    db_path = Path(os.getenv("EVENT_ENGINE_DB_PATH", str(DEFAULT_DB_PATH)))
    return RuleRegistry(db_path=db_path)


def _hot_reload() -> dict[str, Any]:
    if os.getenv("EVENT_ENGINE_SKIP_HTTP_RELOAD") == "1":
        return {"hot_reloaded": False, "reason": "skipped"}
    try:
        resp = httpx.post(f"{CONTROL_URL}/reload", timeout=2.0)
        if resp.status_code == 200:
            return {"hot_reloaded": True, **resp.json()}
        return {"hot_reloaded": False, "status": resp.status_code}
    except Exception as exc:
        return {"hot_reloaded": False, "reason": str(exc)}


def _fetch_metrics() -> dict[str, Any] | None:
    try:
        resp = httpx.get(f"{CONTROL_URL}/metrics", timeout=2.0)
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return None


def _dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    reg = _get_registry()

    if name == "event_rule_test":
        spec = validate_rule_spec(args["rule_spec"], repo_root=reg.repo_root)
        if spec["kind"] == "cli_probe":
            ok, parsed, err = asyncio.run(
                execute_cli_probe(spec["script"], spec.get("args", []), repo_root=reg.repo_root, timeout_seconds=35.0)
            )
            if not ok:
                return {"ok": False, "validated_spec": spec, "error": err}
            extracted = extract_dot_path(parsed, spec["extract_path"])
            top_keys = sorted(parsed.keys()) if isinstance(parsed, dict) else []
            return {
                "ok": extracted is not None,
                "validated_spec": spec,
                "extract_path": spec["extract_path"],
                "extracted_value": extracted,
                "top_level_keys": top_keys,
            }
        metrics = _fetch_metrics()
        latest = (metrics or {}).get("latest_by_symbol", {}).get(spec.get("symbol"))
        return {
            "ok": True,
            "validated_spec": spec,
            "live_symbol_snapshot": latest,
        }

    if name == "event_rule_add":
        norm = reg.add_rule(args["rule_spec"], overwrite=bool(args.get("overwrite", False)))
        reload_res = _hot_reload()
        return {"status": "armed" if norm["enabled"] else "saved_paused", "rule": norm, **reload_res}

    if name == "event_rule_list":
        status = str(args.get("status", "all"))
        rules = reg.list_rules(status=status)
        return {"count": len(rules), "rules": rules, "daily_budget": reg.get_budget_status()}

    if name == "event_rule_update":
        updated = reg.update_rule(str(args["rule_id"]), args["patch"])
        reload_res = _hot_reload()
        return {"status": "updated", "rule": updated, **reload_res}

    if name == "event_rule_pause":
        paused = reg.set_enabled(str(args["rule_id"]), False)
        reload_res = _hot_reload()
        return {"status": "paused", "rule": paused, **reload_res}

    if name == "event_rule_delete":
        deleted = reg.delete_rule(str(args["rule_id"]))
        reload_res = _hot_reload()
        return {"status": "deleted" if deleted else "not_found", "rule_id": args["rule_id"], **reload_res}

    if name == "event_engine_status":
        tail = int(args.get("tail", 10))
        metrics = _fetch_metrics()
        return {
            "daemon": (metrics or {}).get("health") or {"status": "unreachable"},
            "daily_budget": reg.get_budget_status(),
            "rules_total": len(reg.list_rules(status="all")),
            "rules_active": len(reg.list_rules(status="active")),
            "recent_events": reg.recent_events(limit=tail),
        }

    raise ValueError(f"Unknown tool: {name}")


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, separators=(",", ":"), default=str) + "\n")
    sys.stdout.flush()


def main() -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                }
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            try:
                data = _dispatch_tool(tool_name, tool_args)
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(data, separators=(",", ":"), default=str)}],
                            "isError": False,
                        },
                    }
                )
            except Exception as exc:
                err_payload = {"error": str(exc)}
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(err_payload, separators=(",", ":"))}],
                            "isError": True,
                        },
                    }
                )
        elif req_id is not None:
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
