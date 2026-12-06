"""Stateful CEP & declarative rule evaluator."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from engine.models import (
    DeliveryTier,
    MarketEvent,
    Priority,
    SignalEvent,
    extract_dot_path,
)
from engine.registry import RuleRegistry

WATCHLIST_PATH = Path("__HOME__/.hermes/cache/levels/watchlist.json")


def _eval_op(op: str, val: float, target: float, prev: float | None = None) -> bool:
    if op == "gt":
        return val > target
    if op == "lt":
        return val < target
    if op == "gte":
        return val >= target
    if op == "lte":
        return val <= target
    if op == "abs_gt":
        return abs(val) > target
    if op == "crosses_above":
        return prev is not None and prev <= target and val > target
    if op == "crosses_below":
        return prev is not None and prev >= target and val < target
    return False


def _within_hysteresis(op: str, val: float, target: float, hyst_pct: float) -> bool:
    """Return True if value has retreated past the hysteresis re-arm band."""
    if hyst_pct <= 0:
        return not _eval_op(op, val, target, prev=val)
    band = abs(target) * (hyst_pct / 100.0)
    if op in ("gt", "gte", "crosses_above"):
        return val <= (target - band)
    if op in ("lt", "lte", "crosses_below"):
        return val >= (target + band)
    if op == "abs_gt":
        return abs(val) <= max(0.0, target - band)
    return True


class RuleEvaluator:
    """Evaluates MarketEvents against active rules, watchlist marks, and confluence windows."""

    def __init__(self, registry: RuleRegistry, watchlist_path: Path = WATCHLIST_PATH) -> None:
        self.registry = registry
        self.watchlist_path = Path(watchlist_path)
        self._rules: list[dict[str, Any]] = []
        self._latest_by_symbol: dict[str, dict[str, Any]] = {}
        self._cond_hits: dict[str, dict[int, float]] = {}  # confluence rule_id -> {cond_idx: ts}
        self._watchlist_armed_cache: list[dict[str, Any]] = []
        self.reload()

    def reload(self) -> int:
        self._rules = self.registry.list_rules(status="active")
        self._reload_watchlist()
        return len(self._rules)

    def _reload_watchlist(self) -> None:
        if not self.watchlist_path.exists():
            self._watchlist_armed_cache = []
            return
        try:
            raw = json.loads(self.watchlist_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                self._watchlist_armed_cache = [item for item in raw if isinstance(item, dict) and not item.get("triggered")]
        except Exception:
            self._watchlist_armed_cache = []

    def active_rules(self) -> list[dict[str, Any]]:
        return list(self._rules)

    def latest_metrics(self) -> dict[str, dict[str, Any]]:
        return dict(self._latest_by_symbol)

    def evaluate(self, event: MarketEvent) -> list[SignalEvent]:
        """Process one MarketEvent and return zero or more triggered SignalEvents."""
        signals: list[SignalEvent] = []
        if event.source != "cli_probe":
            prev_snap = self._latest_by_symbol.get(event.symbol, {})
            merged = {**prev_snap, **event.data, "_ts": event.ts, "_source": event.source}
            self._latest_by_symbol[event.symbol] = merged

        # 1. Watchlist level-cross checks (from ticker_level_map / level_alert.py)
        if event.source in ("hyperliquid", "alpaca") and "price" in event.data:
            signals.extend(self._eval_watchlist(event))

        # 2. Declarative rules from SQLite registry
        for rule in list(self._rules):
            if not rule.get("enabled", True):
                continue
            kind = rule["kind"]
            sig: SignalEvent | None = None
            if kind == "stream_threshold" and event.source == rule["source"] and event.symbol == rule["symbol"]:
                sig = self._eval_stream_threshold(rule, event)
            elif kind == "cli_probe" and event.source == "cli_probe" and event.data.get("_rule_id") == rule["id"]:
                sig = self._eval_cli_probe(rule, event)
            elif kind == "confluence" and event.source in ("hyperliquid", "alpaca"):
                sig = self._eval_confluence(rule, event)
            elif kind == "countdown" and event.source == "clock":
                sig = self._eval_countdown(rule, event)
            if sig is not None:
                signals.append(sig)
                if rule.get("one_shot"):
                    self.registry.set_enabled(rule["id"], False)
                    rule["enabled"] = False

        return signals

    def _eval_watchlist(self, event: MarketEvent) -> list[SignalEvent]:
        price = float(event.data["price"])
        now_iso = datetime.fromtimestamp(event.ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fired: list[SignalEvent] = []
        changed = False
        for item in self._watchlist_armed_cache:
            if item.get("triggered"):
                continue
            coin = str(item.get("coin") or item.get("symbol") or "").strip()
            sym = str(item.get("symbol") or "").strip()
            if event.symbol not in (coin, sym):
                continue
            level = float(item["level"])
            side = str(item.get("side", "")).lower()
            hit = (side == "above" and price >= level) or (side == "below" and price <= level)
            if not hit:
                continue
            item["triggered"] = now_iso
            changed = True
            note = item.get("note", "")
            msg = (
                f"[LEVEL HIT] {event.symbol} {side.upper()} {level} "
                f"(live={price:.4g} via {event.source})"
                + (f" — {note}" if note else "")
            )
            fired.append(
                SignalEvent(
                    rule_id=f"watchlist:{event.symbol}:{side}:{level}",
                    family="level_cross",
                    symbol=event.symbol,
                    tier=DeliveryTier.TIER1_FAST,
                    message=msg,
                    payload={
                        "rule_id": f"watchlist:{event.symbol}:{side}:{level}",
                        "symbol": event.symbol,
                        "family": "level_cross",
                        "side": side,
                        "level": level,
                        "price": price,
                        "source": event.source,
                        "note": note,
                        "triggered_at": now_iso,
                    },
                    ts=event.ts,
                    priority=Priority.P0_CRITICAL,
                )
            )
        if changed and self.watchlist_path.exists():
            try:
                all_items = json.loads(self.watchlist_path.read_text(encoding="utf-8"))
                if isinstance(all_items, list):
                    for raw_item in all_items:
                        if raw_item.get("triggered"):
                            continue
                        for armed in self._watchlist_armed_cache:
                            if (
                                armed.get("triggered")
                                and raw_item.get("symbol") == armed.get("symbol")
                                and raw_item.get("side") == armed.get("side")
                                and float(raw_item.get("level", -1)) == float(armed.get("level", -2))
                            ):
                                raw_item["triggered"] = armed["triggered"]
                    self.watchlist_path.write_text(json.dumps(all_items, indent=1), encoding="utf-8")
            except Exception:
                pass
        return fired

    def _eval_stream_threshold(self, rule: dict[str, Any], event: MarketEvent) -> SignalEvent | None:
        field_name = rule["field"]
        if field_name not in event.data or event.data[field_name] is None:
            return None
        try:
            val = float(event.data[field_name])
        except (TypeError, ValueError):
            return None

        state = self.registry.get_state(rule["id"])
        prev_val = state.get("last_value")
        prev_num = float(prev_val) if isinstance(prev_val, (int, float)) else None
        op = rule["op"]
        target = float(rule["value"])
        now = event.ts

        # Re-arm check with hysteresis if previously disarmed by firing
        armed = state.get("armed", True)
        if not armed:
            if _within_hysteresis(op, val, target, float(rule.get("hysteresis_pct", 0.15))):
                armed = True
            else:
                state["last_value"] = val
                state["last_checked_at"] = now
                self.registry.save_state(rule["id"], state)
                return None

        cond_met = _eval_op(op, val, target, prev=prev_num)
        if not cond_met:
            state["last_value"] = val
            state["hold_since"] = None
            state["armed"] = armed
            state["last_checked_at"] = now
            self.registry.save_state(rule["id"], state)
            return None

        hold_req = int(rule.get("hold_seconds", 0))
        hold_since = state.get("hold_since")
        if hold_since is None:
            hold_since = now
        if (now - float(hold_since)) < hold_req:
            state["last_value"] = val
            state["hold_since"] = hold_since
            state["armed"] = armed
            state["last_checked_at"] = now
            self.registry.save_state(rule["id"], state)
            return None

        last_fired = state.get("last_fired_at")
        if last_fired is not None and (now - float(last_fired)) < int(rule["cooldown_seconds"]):
            state["last_value"] = val
            state["hold_since"] = hold_since
            state["armed"] = armed
            state["last_checked_at"] = now
            self.registry.save_state(rule["id"], state)
            return None

        # Fire!
        state["last_value"] = val
        state["hold_since"] = None
        state["last_fired_at"] = now
        state["hit_count"] = int(state.get("hit_count", 0)) + 1
        state["armed"] = False  # requires hysteresis retreat (unless one_shot disables rule)
        state["last_checked_at"] = now
        self.registry.save_state(rule["id"], state)

        tier = DeliveryTier(int(rule["tier"]))
        note = rule.get("note", "")
        msg = (
            f"[{rule['family'].upper()}] {rule['symbol']} {field_name}={val:.4g} "
            f"({op} {target:.4g}, via {rule['source']})"
            + (f" — {note}" if note else "")
        )
        return SignalEvent(
            rule_id=rule["id"],
            family=rule.get("family", "stream_threshold"),
            symbol=rule["symbol"],
            tier=tier,
            message=msg,
            payload={
                "rule_id": rule["id"],
                "family": rule.get("family", "stream_threshold"),
                "symbol": rule["symbol"],
                "source": rule["source"],
                "field": field_name,
                "value": val,
                "threshold": target,
                "op": op,
                "note": note,
            },
            ts=now,
            priority=Priority.P0_CRITICAL if tier == DeliveryTier.TIER3_SUBAGENT else Priority.P1_HIGH,
        )

    def _eval_cli_probe(self, rule: dict[str, Any], event: MarketEvent) -> SignalEvent | None:
        now = event.ts
        state = self.registry.get_state(rule["id"])
        if event.data.get("_error"):
            state["last_checked_at"] = now
            state["last_error"] = str(event.data["_error"])[:300]
            self.registry.save_state(rule["id"], state)
            return None

        raw_json = event.data.get("payload")
        extracted = extract_dot_path(raw_json, rule["extract_path"])
        prev_val = state.get("last_value")
        mode = rule["trigger_mode"]

        fired = False
        if mode == "on_change":
            if prev_val is not None and extracted != prev_val:
                match_vals = rule.get("match_values")
                fired = (extracted in match_vals) if match_vals else True
        elif mode == "threshold":
            try:
                num = float(extracted)
                prev_num = float(prev_val) if isinstance(prev_val, (int, float)) else None
                fired = _eval_op(rule["op"], num, float(rule["value"]), prev=prev_num)
            except (TypeError, ValueError):
                fired = False
        elif mode == "always_nonempty":
            fired = bool(extracted)

        state["last_value"] = extracted
        state["last_checked_at"] = now
        state["last_error"] = None

        if not fired:
            self.registry.save_state(rule["id"], state)
            return None

        last_fired = state.get("last_fired_at")
        if last_fired is not None and (now - float(last_fired)) < int(rule["cooldown_seconds"]):
            self.registry.save_state(rule["id"], state)
            return None

        state["last_fired_at"] = now
        state["hit_count"] = int(state.get("hit_count", 0)) + 1
        self.registry.save_state(rule["id"], state)

        tier = DeliveryTier(int(rule["tier"]))
        note = rule.get("note", "")
        msg = (
            f"[CLI PROBE: {rule['id']}] {rule['script']} ({rule['extract_path']}): "
            f"{prev_val!r} -> {extracted!r}"
            + (f" — {note}" if note else "")
        )
        return SignalEvent(
            rule_id=rule["id"],
            family=rule.get("family", "cli_probe"),
            symbol=rule.get("symbol", "CLI"),
            tier=tier,
            message=msg,
            payload={
                "rule_id": rule["id"],
                "family": rule.get("family", "cli_probe"),
                "symbol": rule.get("symbol", "CLI"),
                "script": rule["script"],
                "extract_path": rule["extract_path"],
                "previous": prev_val,
                "current": extracted,
                "cli_output": raw_json,
                "note": note,
            },
            ts=now,
            priority=Priority.P1_HIGH,
        )

    def _eval_confluence(self, rule: dict[str, Any], event: MarketEvent) -> SignalEvent | None:
        now = event.ts
        window = int(rule["window_seconds"])
        hits = self._cond_hits.setdefault(rule["id"], {})

        matched_any = False
        for idx, cond in enumerate(rule["conditions"]):
            if cond["symbol"] != event.symbol:
                continue
            field_name = cond.get("field", "price")
            if field_name not in event.data or event.data[field_name] is None:
                continue
            try:
                val = float(event.data[field_name])
            except (TypeError, ValueError):
                continue
            if _eval_op(cond["op"], val, float(cond["value"])):
                hits[idx] = now
                matched_any = True

        # Prune expired hits
        stale = [idx for idx, ts in hits.items() if (now - ts) > window]
        for idx in stale:
            del hits[idx]

        if not matched_any or len(hits) < int(rule["min_matches"]):
            return None

        state = self.registry.get_state(rule["id"])
        last_fired = state.get("last_fired_at")
        if last_fired is not None and (now - float(last_fired)) < int(rule["cooldown_seconds"]):
            return None

        state["last_fired_at"] = now
        state["last_checked_at"] = now
        state["hit_count"] = int(state.get("hit_count", 0)) + 1
        state["last_value"] = sorted(hits.keys())
        self.registry.save_state(rule["id"], state)

        tier = DeliveryTier(int(rule["tier"]))
        note = rule.get("note", "")
        msg = (
            f"[CONFLUENCE {len(hits)}/{len(rule['conditions'])}] {rule['symbol']} within {window}s"
            + (f" — {note}" if note else "")
        )
        return SignalEvent(
            rule_id=rule["id"],
            family=rule.get("family", "confluence"),
            symbol=rule["symbol"],
            tier=tier,
            message=msg,
            payload={
                "rule_id": rule["id"],
                "family": rule.get("family", "confluence"),
                "symbol": rule["symbol"],
                "matched_indices": sorted(hits.keys()),
                "window_seconds": window,
                "latest_snapshots": {
                    cond["symbol"]: self._latest_by_symbol.get(cond["symbol"], {})
                    for cond in rule["conditions"]
                },
                "note": note,
            },
            ts=now,
            priority=Priority.P0_CRITICAL,
        )

    def _eval_countdown(self, rule: dict[str, Any], event: MarketEvent) -> SignalEvent | None:
        now = event.ts
        try:
            target_dt = datetime.fromisoformat(rule["target_time_utc"].replace("Z", "+00:00"))
        except ValueError:
            return None
        target_ts = target_dt.timestamp()
        lead = int(rule.get("lead_seconds", 15))
        if now < (target_ts - lead) or now > (target_ts + 300):
            return None

        state = self.registry.get_state(rule["id"])
        if state.get("last_fired_at") is not None:
            return None

        state["last_fired_at"] = now
        state["last_checked_at"] = now
        state["hit_count"] = int(state.get("hit_count", 0)) + 1
        state["armed"] = False
        self.registry.save_state(rule["id"], state)
        self.registry.set_enabled(rule["id"], False)
        rule["enabled"] = False

        tier = DeliveryTier(int(rule["tier"]))
        note = rule.get("note", "")
        msg = (
            f"[CATALYST COUNTDOWN] {rule['symbol']} target={rule['target_time_utc']} (lead={lead}s)"
            + (f" — {note}" if note else "")
        )
        return SignalEvent(
            rule_id=rule["id"],
            family=rule.get("family", "countdown"),
            symbol=rule["symbol"],
            tier=tier,
            message=msg,
            payload={
                "rule_id": rule["id"],
                "family": rule.get("family", "countdown"),
                "symbol": rule["symbol"],
                "target_time_utc": rule["target_time_utc"],
                "note": note,
            },
            ts=now,
            priority=Priority.P0_CRITICAL,
        )
