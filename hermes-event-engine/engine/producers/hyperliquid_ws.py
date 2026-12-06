"""Hyperliquid 24/7 WebSocket producer (allMids, activeAssetCtx, l2Book)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any, Callable

import websockets

from engine.bus import EventBus
from engine.models import MarketEvent, Priority

HL_WS_URL = "wss://api.hyperliquid.xyz/ws"
DEFAULT_HL_COINS = ("BTC", "ETH", "xyz:GOLD", "xyz:SILVER", "xyz:AMD", "xyz:TSLA")


class HyperliquidWSProducer:
    """Auto-reconnecting Hyperliquid public WS stream."""

    def __init__(
        self,
        bus: EventBus,
        symbols_provider: Callable[[], set[str]] | None = None,
        ws_url: str = HL_WS_URL,
    ) -> None:
        self.bus = bus
        self.symbols_provider = symbols_provider
        self.ws_url = ws_url
        self.connected = False
        self.last_msg_ts: float | None = None
        self.messages_received = 0
        self.reconnects = 0
        self.last_error: str | None = None
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    def _tracked_coins(self) -> list[str]:
        coins = set(DEFAULT_HL_COINS)
        if self.symbols_provider:
            coins |= {s for s in self.symbols_provider() if s}
        return sorted(coins)

    async def run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    self.ws_url,
                    ping_interval=25,
                    ping_timeout=20,
                    max_size=2 * 1024 * 1024,
                ) as ws:
                    self.connected = True
                    self.last_error = None
                    backoff = 2.0

                    coins = self._tracked_coins()
                    subs: list[dict[str, Any]] = [
                        {"type": "allMids"},
                        {"type": "allMids", "dex": "xyz"},
                    ]
                    for coin in coins:
                        subs.append({"type": "activeAssetCtx", "coin": coin})
                        subs.append({"type": "l2Book", "coin": coin})

                    for sub in subs:
                        await ws.send(json.dumps({"method": "subscribe", "subscription": sub}))

                    ping_task = asyncio.create_task(self._app_ping_loop(ws))
                    try:
                        async for raw in ws:
                            if self._stop.is_set():
                                break
                            self.last_msg_ts = time.time()
                            self.messages_received += 1
                            await self._handle_message(raw, set(coins))
                    finally:
                        ping_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await ping_task
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.connected = False
                self.reconnects += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(60.0, backoff * 1.8)
            finally:
                self.connected = False

    async def _app_ping_loop(self, ws: Any) -> None:
        while not self._stop.is_set():
            await asyncio.sleep(30)
            await ws.send(json.dumps({"method": "ping"}))

    async def _handle_message(self, raw: str | bytes, tracked_coins: set[str]) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return
        channel = msg.get("channel")
        data = msg.get("data") or {}
        now = time.time()

        if channel == "allMids":
            mids = data.get("mids") or {}
            for coin in tracked_coins:
                if coin in mids:
                    try:
                        px = float(mids[coin])
                    except (TypeError, ValueError):
                        continue
                    await self.bus.publish(
                        MarketEvent(
                            source="hyperliquid",
                            symbol=coin,
                            data={"price": px},
                            ts=now,
                            priority=Priority.P1_HIGH,
                            family="price_tick",
                        )
                    )
        elif channel == "activeAssetCtx":
            coin = str(data.get("coin") or "")
            ctx = data.get("ctx") or {}
            if not coin or not isinstance(ctx, dict):
                return
            payload: dict[str, Any] = {}
            if ctx.get("markPx") is not None:
                try:
                    payload["mark_px"] = float(ctx["markPx"])
                    payload["price"] = payload["mark_px"]
                except (TypeError, ValueError):
                    pass
            if ctx.get("funding") is not None:
                try:
                    f = float(ctx["funding"])
                    payload["funding_1h_bps"] = round(f * 10000.0, 4)
                    payload["funding_apr"] = round(f * 24.0 * 365.0 * 100.0, 2)
                except (TypeError, ValueError):
                    pass
            if ctx.get("openInterest") is not None and "mark_px" in payload:
                try:
                    payload["oi_notional"] = round(float(ctx["openInterest"]) * payload["mark_px"], 2)
                except (TypeError, ValueError):
                    pass
            if payload:
                await self.bus.publish(
                    MarketEvent(
                        source="hyperliquid",
                        symbol=coin,
                        data=payload,
                        ts=now,
                        priority=Priority.P2_INFO,
                        family="asset_ctx",
                    )
                )
        elif channel == "l2Book":
            coin = str(data.get("coin") or "")
            levels = data.get("levels") or []
            if not coin or len(levels) < 2:
                return
            bids, asks = levels[0][:5], levels[1][:5]
            try:
                bid_sz = sum(float(lvl["sz"]) for lvl in bids)
                ask_sz = sum(float(lvl["sz"]) for lvl in asks)
                total = bid_sz + ask_sz
                imb = round((bid_sz - ask_sz) / total, 4) if total > 0 else 0.0
                best_bid = float(bids[0]["px"]) if bids else 0.0
                best_ask = float(asks[0]["px"]) if asks else 0.0
                mid = (best_bid + best_ask) / 2.0 if best_bid > 0 and best_ask > 0 else 0.0
                spread_bps = round(((best_ask - best_bid) / mid) * 10000.0, 2) if mid > 0 else None
            except (TypeError, ValueError, KeyError, IndexError):
                return
            await self.bus.publish(
                MarketEvent(
                    source="hyperliquid",
                    symbol=coin,
                    data={"l2_imbalance": imb, "spread_bps": spread_bps},
                    ts=now,
                    priority=Priority.P2_INFO,
                    family="l2_book",
                )
            )
