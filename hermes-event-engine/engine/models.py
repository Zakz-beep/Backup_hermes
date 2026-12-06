"""Data models and rule schema validation for the Hermes Event Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any
import re

SKILLS_REPO_ROOT = Path("__HOME__/skills_bot_ai").resolve()

VALID_RULE_KINDS = frozenset({"stream_threshold", "cli_probe", "confluence", "countdown"})
VALID_OPS = frozenset({"gt", "lt", "gte", "lte", "crosses_above", "crosses_below", "abs_gt"})
VALID_TRIGGER_MODES = frozenset({"on_change", "threshold", "always_nonempty"})
MAX_ACTIVE_RULES = 50
MIN_CLI_INTERVAL_SECONDS = 60
DEFAULT_CLI_INTERVAL_SECONDS = 300
DEFAULT_DAILY_LLM_CAP = 15

_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{1,79}$")


class Priority(IntEnum):
    P0_CRITICAL = 0
    P1_HIGH = 1
    P2_INFO = 2


class DeliveryTier(IntEnum):
    TIER1_FAST = 1
    TIER2_AGENT = 2
    TIER3_SUBAGENT = 3


@dataclass
class MarketEvent:
    """Canonical inbound tick, state snapshot, or probe observation."""

    source: str
    symbol: str
    data: dict[str, Any]
    ts: float
    priority: Priority = Priority.P2_INFO
    event_id: str = ""
    family: str = "market"


@dataclass
class SignalEvent:
    """Evaluated trigger event ready for webhook dispatch."""

    rule_id: str
    family: str
    symbol: str
    tier: DeliveryTier
    message: str
    payload: dict[str, Any]
    ts: float
    priority: Priority = Priority.P1_HIGH
    downgraded_from_tier: int | None = None


def extract_dot_path(obj: Any, path: str) -> Any:
    """Resolve dot-notation path (including numeric list indices) safely."""
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        elif isinstance(cur, (list, tuple)):
            try:
                idx = int(part)
                cur = cur[idx]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


def validate_cli_script(script_rel_or_abs: str, repo_root: Path = SKILLS_REPO_ROOT) -> str:
    """Enforce strict allowlist: script must resolve inside skills_bot_ai and end in .py."""
    if not isinstance(script_rel_or_abs, str) or not script_rel_or_abs.strip():
        raise ValueError("cli_probe 'script' must be a non-empty string")
    raw = script_rel_or_abs.strip()
    if any(ch in raw for ch in (";", "&", "|", "`", "$", "\n", "\r", "\x00")):
        raise ValueError("cli_probe 'script' contains disallowed characters")
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = repo_root / candidate
    resolved = candidate.resolve()
    repo_resolved = repo_root.resolve()
    try:
        rel = resolved.relative_to(repo_resolved)
    except ValueError as exc:
        raise ValueError(f"Script '{raw}' resolves outside allowed repo {repo_resolved}") from exc
    if resolved.suffix != ".py":
        raise ValueError(f"Script '{raw}' must be a .py file")
    if not resolved.exists() or not resolved.is_file():
        raise ValueError(f"Script '{raw}' does not exist at {resolved}")
    return str(rel)


def validate_rule_spec(spec: dict[str, Any], repo_root: Path = SKILLS_REPO_ROOT) -> dict[str, Any]:
    """Normalize and strictly validate a declarative rule dictionary."""
    if not isinstance(spec, dict):
        raise ValueError("rule_spec must be a JSON object")

    rule_id = str(spec.get("id", "")).strip()
    if not _ID_RE.match(rule_id):
        raise ValueError("Rule 'id' must match ^[a-zA-Z0-9][a-zA-Z0-9_.:-]{1,79}$")

    kind = str(spec.get("kind", "")).strip()
    if kind not in VALID_RULE_KINDS:
        raise ValueError(f"Invalid kind '{kind}'; expected one of {sorted(VALID_RULE_KINDS)}")

    tier = int(spec.get("tier", 1))
    if tier not in (1, 2, 3):
        raise ValueError("tier must be 1, 2, or 3")

    min_cooldown = 60 if tier == 1 else 300
    cooldown = int(spec.get("cooldown_seconds", min_cooldown))
    if cooldown < min_cooldown:
        cooldown = min_cooldown

    normalized: dict[str, Any] = {
        "id": rule_id,
        "kind": kind,
        "enabled": bool(spec.get("enabled", True)),
        "tier": tier,
        "cooldown_seconds": cooldown,
        "one_shot": bool(spec.get("one_shot", False)),
        "note": str(spec.get("note", ""))[:400],
        "family": str(spec.get("family", kind))[:64],
    }

    if kind == "stream_threshold":
        source = str(spec.get("source", "")).strip().lower()
        if source not in ("hyperliquid", "alpaca"):
            raise ValueError("stream_threshold 'source' must be 'hyperliquid' or 'alpaca'")
        symbol = str(spec.get("symbol", "")).strip()
        if not symbol:
            raise ValueError("stream_threshold requires 'symbol'")
        field_name = str(spec.get("field", "price")).strip()
        if not field_name:
            raise ValueError("stream_threshold requires 'field'")
        op = str(spec.get("op", "")).strip()
        if op not in VALID_OPS:
            raise ValueError(f"Invalid op '{op}'; expected {sorted(VALID_OPS)}")
        value = float(spec["value"])
        hysteresis_pct = max(0.0, float(spec.get("hysteresis_pct", 0.15)))
        hold_seconds = max(0, int(spec.get("hold_seconds", 0)))
        normalized.update(
            {
                "source": source,
                "symbol": symbol,
                "field": field_name,
                "op": op,
                "value": value,
                "hysteresis_pct": hysteresis_pct,
                "hold_seconds": hold_seconds,
            }
        )

    elif kind == "cli_probe":
        rel_script = validate_cli_script(str(spec.get("script", "")), repo_root=repo_root)
        args = spec.get("args", [])
        if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
            raise ValueError("cli_probe 'args' must be a list of strings")
        if any("\x00" in a or "\n" in a for a in args):
            raise ValueError("cli_probe 'args' contains invalid characters")
        interval = int(spec.get("interval_seconds", DEFAULT_CLI_INTERVAL_SECONDS))
        if interval < MIN_CLI_INTERVAL_SECONDS:
            raise ValueError(f"cli_probe 'interval_seconds' must be >= {MIN_CLI_INTERVAL_SECONDS}")
        extract_path = str(spec.get("extract_path", "")).strip()
        if not extract_path:
            raise ValueError("cli_probe requires non-empty 'extract_path'")
        trigger_mode = str(spec.get("trigger_mode", "on_change")).strip()
        if trigger_mode not in VALID_TRIGGER_MODES:
            raise ValueError(f"Invalid trigger_mode '{trigger_mode}'")
        normalized.update(
            {
                "script": rel_script,
                "args": list(args),
                "interval_seconds": interval,
                "market_hours_only": bool(spec.get("market_hours_only", False)),
                "extract_path": extract_path,
                "trigger_mode": trigger_mode,
                "symbol": str(spec.get("symbol", Path(rel_script).stem)),
            }
        )
        if "match_values" in spec and spec["match_values"] is not None:
            if not isinstance(spec["match_values"], list):
                raise ValueError("match_values must be a list")
            normalized["match_values"] = list(spec["match_values"])
        if trigger_mode == "threshold":
            op = str(spec.get("op", "")).strip()
            if op not in VALID_OPS:
                raise ValueError(f"threshold mode requires valid op from {sorted(VALID_OPS)}")
            normalized["op"] = op
            normalized["value"] = float(spec["value"])
            normalized["hysteresis_pct"] = max(0.0, float(spec.get("hysteresis_pct", 0.0)))

    elif kind == "confluence":
        conditions = spec.get("conditions", [])
        if not isinstance(conditions, list) or len(conditions) < 2:
            raise ValueError("confluence requires at least 2 conditions")
        for cond in conditions:
            if not isinstance(cond, dict) or not cond.get("symbol") or not cond.get("op") or "value" not in cond:
                raise ValueError("each confluence condition requires symbol, op, and value")
            if cond["op"] not in VALID_OPS:
                raise ValueError(f"Invalid op in confluence condition: {cond['op']}")
        window_seconds = max(10, min(3600, int(spec.get("window_seconds", 120))))
        min_matches = max(2, min(len(conditions), int(spec.get("min_matches", len(conditions)))))
        normalized.update(
            {
                "symbol": str(spec.get("symbol", "MULTI")),
                "conditions": conditions,
                "window_seconds": window_seconds,
                "min_matches": min_matches,
            }
        )

    elif kind == "countdown":
        target_ts = str(spec.get("target_time_utc", "")).strip()
        if not target_ts:
            raise ValueError("countdown requires 'target_time_utc' ISO-8601 UTC timestamp")
        lead_seconds = max(0, int(spec.get("lead_seconds", 15)))
        normalized.update(
            {
                "symbol": str(spec.get("symbol", "MACRO")),
                "target_time_utc": target_ts,
                "lead_seconds": lead_seconds,
            }
        )

    return normalized
