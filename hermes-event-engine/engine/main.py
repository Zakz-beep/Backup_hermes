"""Main asyncio supervisor & local control HTTP server (127.0.0.1:8645)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from pathlib import Path
import signal
import time
from typing import Any

from engine.bus import AsyncioPriorityEventBus
from engine.dispatcher import WebhookDispatcher
from engine.evaluator import RuleEvaluator, WATCHLIST_PATH
from engine.models import DeliveryTier, SignalEvent
from engine.producers.alpaca_ws import AlpacaWSProducer
from engine.producers.cli_probe_runner import CliProbeRunner
from engine.producers.hyperliquid_ws import HyperliquidWSProducer
from engine.producers.watchlist_sync import ClockAndWatchlistProducer
from engine.registry import DEFAULT_DB_PATH, RuleRegistry

CONTROL_HOST = "127.0.0.1"
CONTROL_PORT = int(os.getenv("EVENT_ENGINE_CONTROL_PORT", "8645"))


def _rss_mb() -> float | None:
    try:
        for ln in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if ln.startswith("VmRSS:"):
                kb = int(ln.split()[1])
                return round(kb / 1024.0, 2)
    except OSError:
        pass
    return None


class EventEngineApp:
    """Coordinates EventBus, Producers, RuleEvaluator, WebhookDispatcher, and control HTTP API."""

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        watchlist_path: Path = WATCHLIST_PATH,
    ) -> None:
        self.registry = RuleRegistry(db_path=db_path)
        self.bus = AsyncioPriorityEventBus()
        self.evaluator = RuleEvaluator(self.registry, watchlist_path=watchlist_path)
        self.dispatcher = WebhookDispatcher(self.registry)

        self.hl_producer = HyperliquidWSProducer(self.bus, symbols_provider=self._hl_symbols)
        self.alpaca_producer = AlpacaWSProducer(self.bus, symbols_provider=self._alpaca_symbols)
        self.cli_runner = CliProbeRunner(self.bus, self.registry, rules_provider=self.evaluator.active_rules)
        self.clock_producer = ClockAndWatchlistProducer(
            self.bus,
            watchlist_path=watchlist_path,
            on_watchlist_change=self.evaluator._reload_watchlist,
        )

        self.started_at = time.time()
        self.events_processed = 0
        self.signals_fired = 0
        self._stop = asyncio.Event()

    def _hl_symbols(self) -> set[str]:
        syms: set[str] = set()
        for r in self.evaluator.active_rules():
            if r["kind"] == "stream_threshold" and r["source"] == "hyperliquid":
                syms.add(r["symbol"])
            elif r["kind"] == "confluence":
                for c in r.get("conditions", []):
                    if ":" in str(c.get("symbol", "")) or c.get("symbol") in ("BTC", "ETH", "SOL"):
                        syms.add(c["symbol"])
        for item in self.evaluator._watchlist_armed_cache:
            coin = str(item.get("coin") or "")
            if coin:
                syms.add(coin)
        return syms

    def _alpaca_symbols(self) -> set[str]:
        syms: set[str] = set()
        for r in self.evaluator.active_rules():
            if r["kind"] == "stream_threshold" and r["source"] == "alpaca":
                syms.add(r["symbol"])
        return syms

    def health_payload(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "uptime_s": round(time.time() - self.started_at, 1),
            "rss_mb": _rss_mb(),
            "queue_size": self.bus.qsize(),
            "events_processed": self.events_processed,
            "signals_fired": self.signals_fired,
            "active_rules_count": len(self.evaluator.active_rules()),
            "armed_watchlist_count": len(self.evaluator._watchlist_armed_cache),
            "daily_budget": self.registry.get_budget_status(),
            "streams": {
                "hyperliquid_ws": {
                    "connected": self.hl_producer.connected,
                    "messages": self.hl_producer.messages_received,
                    "reconnects": self.hl_producer.reconnects,
                    "last_msg_ts": self.hl_producer.last_msg_ts,
                    "last_error": self.hl_producer.last_error,
                },
                "alpaca_ws": {
                    "connected": self.alpaca_producer.connected,
                    "sleeping_offhours": self.alpaca_producer.sleeping_offhours,
                    "messages": self.alpaca_producer.messages_received,
                    "reconnects": self.alpaca_producer.reconnects,
                    "last_msg_ts": self.alpaca_producer.last_msg_ts,
                    "last_error": self.alpaca_producer.last_error,
                },
                "cli_probe_runner": {
                    "probes_executed": self.cli_runner.probes_executed,
                    "probe_errors": self.cli_runner.probe_errors,
                },
            },
        }

    async def _consumer_loop(self) -> None:
        while not self._stop.is_set():
            event = await self.bus.get()
            try:
                self.events_processed += 1
                signals = self.evaluator.evaluate(event)
                for sig in signals:
                    self.signals_fired += 1
                    await self.dispatcher.dispatch(sig)
            except Exception as exc:
                print(f"[event-engine] consumer error: {type(exc).__name__}: {exc}", flush=True)
            finally:
                self.bus.task_done()

    async def _handle_http(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
        except Exception:
            writer.close()
            return

        head_str = raw_head.decode("utf-8", errors="replace")
        req_line = head_str.splitlines()[0] if head_str else ""
        parts = req_line.split()
        method = parts[0] if len(parts) >= 1 else "GET"
        path = parts[1].split("?")[0] if len(parts) >= 2 else "/"

        content_length = 0
        for line in head_str.splitlines()[1:]:
            if line.lower().startswith("content-length:"):
                try:
                    content_length = int(line.split(":", 1)[1].strip())
                except ValueError:
                    content_length = 0

        body_bytes = b""
        if content_length > 0:
            body_bytes = await asyncio.wait_for(reader.readexactly(min(content_length, 65536)), timeout=5.0)

        status_code = 200
        resp_obj: Any
        if method == "GET" and path == "/health":
            resp_obj = self.health_payload()
        elif method == "GET" and path == "/metrics":
            resp_obj = {
                "health": self.health_payload(),
                "latest_by_symbol": self.evaluator.latest_metrics(),
            }
        elif method == "GET" and path == "/rules":
            resp_obj = {"rules": self.registry.list_rules(status="all")}
        elif method == "POST" and path == "/reload":
            count = self.evaluator.reload()
            resp_obj = {"status": "reloaded", "active_rules_count": count}
        elif method == "POST" and path == "/test-fire":
            try:
                req_data = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
            except json.JSONDecodeError:
                req_data = {}
            tier_num = int(req_data.get("tier", 1))
            tier = DeliveryTier(tier_num if tier_num in (1, 2, 3) else 1)
            msg = str(req_data.get("message") or "[TEST] Hermes Realtime Event Engine check")
            sig = SignalEvent(
                rule_id="manual_test_fire",
                family=str(req_data.get("family") or "test_fire"),
                symbol=str(req_data.get("symbol") or "TEST"),
                tier=tier,
                message=msg,
                payload={"test": True, "symbol": str(req_data.get("symbol") or "TEST")},
                ts=time.time(),
            )
            resp_obj = await self.dispatcher.dispatch(sig, dry_run=bool(req_data.get("dry_run", False)))
        else:
            status_code = 404
            resp_obj = {"error": "not found"}

        body_out = json.dumps(resp_obj, separators=(",", ":"), default=str).encode("utf-8")
        reason = "OK" if status_code == 200 else "Not Found"
        header_out = (
            f"HTTP/1.1 {status_code} {reason}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(body_out)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("utf-8")
        writer.write(header_out + body_out)
        await writer.drain()
        writer.close()

    async def run(self) -> None:
        server = await asyncio.start_server(self._handle_http, CONTROL_HOST, CONTROL_PORT)
        print(f"[event-engine] listening on http://{CONTROL_HOST}:{CONTROL_PORT}", flush=True)

        tasks = [
            asyncio.create_task(self._consumer_loop(), name="consumer"),
            asyncio.create_task(self.hl_producer.run(), name="hyperliquid_ws"),
            asyncio.create_task(self.alpaca_producer.run(), name="alpaca_ws"),
            asyncio.create_task(self.cli_runner.run(), name="cli_probe_runner"),
            asyncio.create_task(self.clock_producer.run(), name="clock_watchlist"),
        ]

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, self.request_stop)

        try:
            await self._stop.wait()
        finally:
            self.hl_producer.stop()
            self.alpaca_producer.stop()
            self.cli_runner.stop()
            self.clock_producer.stop()
            server.close()
            await server.wait_closed()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def request_stop(self) -> None:
        self._stop.set()


def main() -> int:
    app = EventEngineApp()
    asyncio.run(app.run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
