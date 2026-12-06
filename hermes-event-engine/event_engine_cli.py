#!/usr/bin/env python3
"""Compact CLI for inspecting and managing the Hermes Realtime Event Engine."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import time

import httpx

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from engine.dispatcher import WebhookDispatcher  # noqa: E402
from engine.models import DeliveryTier, SignalEvent  # noqa: E402
from engine.registry import DEFAULT_DB_PATH, RuleRegistry  # noqa: E402

CONTROL_URL = f"http://127.0.0.1:{os.getenv('EVENT_ENGINE_CONTROL_PORT', '8645')}"


def _out(obj: object, fmt: str) -> None:
    if fmt == "compact":
        print(json.dumps(obj, separators=(",", ":"), default=str))
    else:
        print(json.dumps(obj, indent=2, default=str))


def main() -> int:
    parser = argparse.ArgumentParser(description="Hermes Realtime Event Engine CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="Show live daemon health, streams, rules, and budget")
    p_status.add_argument("--format", choices=["compact", "json"], default="compact")

    p_list = sub.add_parser("list", help="List rules")
    p_list.add_argument("--status", choices=["all", "active", "paused"], default="all")
    p_list.add_argument("--format", choices=["compact", "json"], default="compact")

    p_tail = sub.add_parser("tail", help="Show recent fired events")
    p_tail.add_argument("--limit", type=int, default=10)
    p_tail.add_argument("--format", choices=["compact", "json"], default="compact")

    p_test = sub.add_parser("test-fire", help="Send a test webhook event to Hermes")
    p_test.add_argument("--tier", type=int, choices=[1, 2, 3], default=1)
    p_test.add_argument("--symbol", default="TEST")
    p_test.add_argument("--family", default="test_fire")
    p_test.add_argument("--message", default="[TEST] Hermes Realtime Event Engine online")
    p_test.add_argument("--dry-run", action="store_true")
    p_test.add_argument("--format", choices=["compact", "json"], default="compact")

    p_reload = sub.add_parser("reload", help="Trigger daemon rule hot-reload")
    p_reload.add_argument("--format", choices=["compact", "json"], default="compact")

    p_exp = sub.add_parser("export-rules", help="Export rules to stdout or a JSON file")
    p_exp.add_argument("--out", default=None)

    p_imp = sub.add_parser("import-rules", help="Import rules from JSON file")
    p_imp.add_argument("path")
    p_imp.add_argument("--overwrite", action="store_true")

    args = parser.parse_args()
    reg = RuleRegistry(db_path=Path(os.getenv("EVENT_ENGINE_DB_PATH", str(DEFAULT_DB_PATH))))

    if args.cmd == "status":
        daemon = {"status": "offline"}
        try:
            r = httpx.get(f"{CONTROL_URL}/health", timeout=2.0)
            if r.status_code == 200:
                daemon = r.json()
        except Exception:
            pass
        _out(
            {
                "daemon": daemon,
                "daily_budget": reg.get_budget_status(),
                "rules_active": len(reg.list_rules(status="active")),
                "rules_total": len(reg.list_rules(status="all")),
            },
            args.format,
        )
        return 0

    if args.cmd == "list":
        rules = reg.list_rules(status=args.status)
        _out({"count": len(rules), "rules": rules}, args.format)
        return 0

    if args.cmd == "tail":
        _out({"events": reg.recent_events(limit=args.limit)}, args.format)
        return 0

    if args.cmd == "test-fire":
        disp = WebhookDispatcher(reg)
        sig = SignalEvent(
            rule_id="cli_test_fire",
            family=args.family,
            symbol=args.symbol,
            tier=DeliveryTier(args.tier),
            message=args.message,
            payload={"test": True, "symbol": args.symbol},
            ts=time.time(),
        )
        res = asyncio.run(disp.dispatch(sig, dry_run=args.dry_run))
        _out(res, args.format)
        return 0

    if args.cmd == "reload":
        try:
            r = httpx.post(f"{CONTROL_URL}/reload", timeout=2.0)
            _out(r.json(), args.format)
            return 0 if r.status_code == 200 else 1
        except Exception as exc:
            _out({"error": str(exc)}, args.format)
            return 1

    if args.cmd == "export-rules":
        data = reg.export_rules_json()
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            print(f"exported {len(data)} rules -> {args.out}")
        else:
            print(json.dumps(data, indent=2))
        return 0

    if args.cmd == "import-rules":
        data = json.loads(Path(args.path).read_text(encoding="utf-8"))
        n = reg.import_rules_json(data, overwrite=args.overwrite)
        print(f"imported {n} rules")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
