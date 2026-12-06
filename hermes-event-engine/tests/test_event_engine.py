"""Unit & integration tests for Hermes Realtime Event Engine."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.dispatcher import WebhookDispatcher, sign_v2_headers  # noqa: E402
from engine.evaluator import RuleEvaluator  # noqa: E402
from engine.models import DeliveryTier, MarketEvent, SignalEvent, validate_rule_spec  # noqa: E402
from engine.registry import RuleRegistry  # noqa: E402


class TestEventEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "events.db"
        self.watchlist_path = self.tmp_dir / "watchlist.json"
        self.watchlist_path.write_text("[]", encoding="utf-8")
        self.registry = RuleRegistry(db_path=self.db_path, daily_llm_cap=2, seed_defaults=False)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_security_allowlist_blocks_traversal_and_bad_intervals(self) -> None:
        bad_specs = [
            {
                "id": "bad_traversal",
                "kind": "cli_probe",
                "script": "../etc/passwd",
                "extract_path": "a",
            },
            {
                "id": "bad_outside",
                "kind": "cli_probe",
                "script": "/etc/hosts",
                "extract_path": "a",
            },
            {
                "id": "bad_semicolon",
                "kind": "cli_probe",
                "script": "tools/macro_cli.py;rm -rf /",
                "extract_path": "a",
            },
            {
                "id": "bad_interval",
                "kind": "cli_probe",
                "script": "tools/macro_cli.py",
                "interval_seconds": 10,
                "extract_path": "regime.vix",
            },
        ]
        for spec in bad_specs:
            with self.assertRaises(ValueError):
                validate_rule_spec(spec)

        ok = validate_rule_spec(
            {
                "id": "good_macro",
                "kind": "cli_probe",
                "script": "tools/macro_cli.py",
                "args": ["--format", "compact"],
                "interval_seconds": 300,
                "extract_path": "regime.vix",
            }
        )
        self.assertEqual(ok["script"], "tools/macro_cli.py")

    def test_stream_threshold_hysteresis_hold_and_one_shot(self) -> None:
        self.registry.add_rule(
            {
                "id": "gold_break",
                "kind": "stream_threshold",
                "source": "hyperliquid",
                "symbol": "xyz:GOLD",
                "field": "price",
                "op": "gt",
                "value": 3500.0,
                "hysteresis_pct": 1.0,  # retreat to <= 3465 re-arms
                "hold_seconds": 5,
                "cooldown_seconds": 60,
                "one_shot": False,
                "tier": 1,
            }
        )
        ev = RuleEvaluator(self.registry, watchlist_path=self.watchlist_path)
        t0 = 1000.0

        # First breach starts hold timer, doesn't fire yet
        self.assertEqual(ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3505.0}, ts=t0)), [])
        # Still < 5s hold
        self.assertEqual(ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3506.0}, ts=t0 + 3)), [])
        # Held >= 5s -> fires once
        sigs = ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3510.0}, ts=t0 + 6))
        self.assertEqual(len(sigs), 1)
        self.assertEqual(sigs[0].tier, DeliveryTier.TIER1_FAST)

        # Chop around 3495..3515 even after cooldown shouldn't fire because hysteresis (<= 3465) not cleared
        self.assertEqual(ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3495.0}, ts=t0 + 70)), [])
        self.assertEqual(ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3515.0}, ts=t0 + 80)), [])

        # Retreat below 3465 re-arms, then hold >= 5s fires again
        self.assertEqual(ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3460.0}, ts=t0 + 90)), [])
        self.assertEqual(ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3505.0}, ts=t0 + 100)), [])
        sigs2 = ev.evaluate(MarketEvent("hyperliquid", "xyz:GOLD", {"price": 3508.0}, ts=t0 + 106))
        self.assertEqual(len(sigs2), 1)

        # One-shot auto-disarms after firing
        self.registry.add_rule(
            {
                "id": "btc_oneshot",
                "kind": "stream_threshold",
                "source": "hyperliquid",
                "symbol": "BTC",
                "field": "price",
                "op": "lt",
                "value": 40000.0,
                "one_shot": True,
                "tier": 1,
            }
        )
        ev.reload()
        s_one = ev.evaluate(MarketEvent("hyperliquid", "BTC", {"price": 39500.0}, ts=t0 + 200))
        self.assertEqual(len(s_one), 1)
        self.assertFalse(self.registry.get_rule("btc_oneshot")["enabled"])

    def test_cli_probe_on_change_dot_path(self) -> None:
        self.registry.add_rule(
            {
                "id": "oil_shift",
                "kind": "cli_probe",
                "script": "tools/oil_hmm_cli.py",
                "interval_seconds": 300,
                "extract_path": "current.regime_label",
                "trigger_mode": "on_change",
                "match_values": ["shock_bearish_pressure"],
                "tier": 2,
            }
        )
        ev = RuleEvaluator(self.registry, watchlist_path=self.watchlist_path)

        # Baseline read -> silent
        self.assertEqual(
            ev.evaluate(
                MarketEvent(
                    "cli_probe",
                    "WTI",
                    {"_rule_id": "oil_shift", "payload": {"current": {"regime_label": "calm_range_chop"}}},
                    ts=100.0,
                )
            ),
            [],
        )
        # Shift to non-matching value -> silent
        self.assertEqual(
            ev.evaluate(
                MarketEvent(
                    "cli_probe",
                    "WTI",
                    {"_rule_id": "oil_shift", "payload": {"current": {"regime_label": "normal_active_bullish_drift"}}},
                    ts=400.0,
                )
            ),
            [],
        )
        # Shift to matching value -> fires Tier 2
        sigs = ev.evaluate(
            MarketEvent(
                "cli_probe",
                "WTI",
                {"_rule_id": "oil_shift", "payload": {"current": {"regime_label": "shock_bearish_pressure"}}},
                ts=700.0,
            )
        )
        self.assertEqual(len(sigs), 1)
        self.assertEqual(sigs[0].tier, DeliveryTier.TIER2_AGENT)

    def test_confluence_rolling_window(self) -> None:
        self.registry.add_rule(
            {
                "id": "spy_btc_riskoff",
                "kind": "confluence",
                "symbol": "SPY_BTC",
                "window_seconds": 120,
                "min_matches": 2,
                "tier": 3,
                "conditions": [
                    {"symbol": "SPY", "field": "price", "op": "lt", "value": 720.0},
                    {"symbol": "BTC", "field": "price", "op": "lt", "value": 44000.0},
                ],
            }
        )
        ev = RuleEvaluator(self.registry, watchlist_path=self.watchlist_path)
        self.assertEqual(ev.evaluate(MarketEvent("alpaca", "SPY", {"price": 718.0}, ts=1000.0)), [])
        # BTC arrives > 120s later -> expired SPY hit -> no fire
        self.assertEqual(ev.evaluate(MarketEvent("hyperliquid", "BTC", {"price": 43500.0}, ts=1150.0)), [])
        # SPY arrives within 120s of BTC -> fires Tier 3
        sigs = ev.evaluate(MarketEvent("alpaca", "SPY", {"price": 718.0}, ts=1200.0))
        self.assertEqual(len(sigs), 1)
        self.assertEqual(sigs[0].tier, DeliveryTier.TIER3_SUBAGENT)

    def test_daily_budget_auto_downgrade_and_hmac_v2(self) -> None:
        secret = "test_secret_hex_123456"
        body = b'{"event_type":"confluence","symbol":"SPY"}'
        headers = sign_v2_headers(body, secret, timestamp=1796560000, request_id="req1")
        expected = hmac.new(secret.encode(), b"1796560000." + body, hashlib.sha256).hexdigest()
        self.assertEqual(headers["X-Webhook-Signature-V2"], expected)

        # Daily cap is 2 in setUp()
        disp = WebhookDispatcher(self.registry, base_url="http://127.0.0.1:8644", secret="")
        sig = SignalEvent(
            rule_id="r1",
            family="test",
            symbol="SPY",
            tier=DeliveryTier.TIER2_AGENT,
            message="test alert",
            payload={"symbol": "SPY"},
            ts=time.time(),
        )
        r1 = asyncio.run(disp.dispatch(sig))
        r2 = asyncio.run(disp.dispatch(sig))
        r3 = asyncio.run(disp.dispatch(sig))
        self.assertEqual(r1["effective_tier"], 2)
        self.assertEqual(r2["effective_tier"], 2)
        self.assertEqual(r3["effective_tier"], 1)  # auto-downgraded when daily cap hit!

    def test_mcp_stdio_roundtrip(self) -> None:
        env = {
            **os.environ,
            "EVENT_ENGINE_DB_PATH": str(self.tmp_dir / "mcp_test.db"),
            "EVENT_ENGINE_SKIP_HTTP_RELOAD": "1",
        }
        reqs = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "event_rule_add",
                            "arguments": {
                                "rule_spec": {
                                    "id": "mcp_test_gold",
                                    "kind": "stream_threshold",
                                    "source": "hyperliquid",
                                    "symbol": "xyz:GOLD",
                                    "field": "price",
                                    "op": "gt",
                                    "value": 3600.0,
                                    "tier": 1,
                                }
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {"name": "event_rule_list", "arguments": {"status": "active"}},
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {"name": "event_rule_delete", "arguments": {"rule_id": "mcp_test_gold"}},
                    }
                ),
            ]
        ) + "\n"

        mcp_path = str(Path(__file__).resolve().parents[1] / "event_engine_mcp.py")
        proc = subprocess.run([sys.executable, mcp_path], input=reqs, text=True, capture_output=True, env=env, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(ln) for ln in proc.stdout.strip().splitlines()]
        self.assertEqual(len(lines), 5)
        tools = [t["name"] for t in lines[1]["result"]["tools"]]
        self.assertIn("event_rule_test", tools)
        self.assertIn("event_rule_add", tools)
        add_res = json.loads(lines[2]["result"]["content"][0]["text"])
        self.assertEqual(add_res["status"], "armed")
        list_res = json.loads(lines[3]["result"]["content"][0]["text"])
        self.assertTrue(any(r["id"] == "mcp_test_gold" for r in list_res["rules"]))
        del_res = json.loads(lines[4]["result"]["content"][0]["text"])
        self.assertEqual(del_res["status"], "deleted")


if __name__ == "__main__":
    unittest.main()
