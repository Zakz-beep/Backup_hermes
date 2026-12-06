"""Alpaca IEX US equities/ETFs WebSocket producer (active during US market/extended hours)."""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import time
from typing import Callable
from zoneinfo import ZoneInfo

import websockets

from engine.bus import EventBus
from engine.models import MarketEvent, Priority

ALPACA_IEX_WS_URL = "wss://stream.data.alpaca.markets/v2/iex"
ALPACA_ENV_PATH = Path("__HOME__/skills_bot_ai/.env")
DEFAULT_ALPACA_SYMBOLS = ("SPY", "QQQ", "AMD", "GLD", "SLV", "USO")
NY_TZ = ZoneInfo("America/New_York")


def _load_alpaca_creds(env_path: Path = ALPACA_ENV_PATH) -> tuple[str, str]:
    vals: dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            vals[k.strip()] = v.strip().strip("\"'")
    key = os.getenv("APCA_API_KEY_ID") or vals.get("APCA_API_KEY_ID") or ""
    secret = os.getenv("APCA_API_SECRET_KEY") or vals.get("APCA_API_SECRET_KEY") or ""
    return key.strip(), secret.strip()


def is_us_extended_hours(now_utc: datetime | None = None) -> bool:
    """Mon-Fri 04:00..20:00 America/New_York."""
    now_ny = (now_utc or datetime.now(NY_TZ)).astimezone(NY_TZ)
    if now_ny.weekday() >= 5:
        return False
    mins = now_ny.hour * 60 + now_ny.minute
    return 240 <= mins <= 1200


class AlpacaWSProducer:
    """Auto-reconnecting Alpaca IEX stock/ETF stream (sleeps cleanly outside US hours)."""

    def __init__(
        self,
        bus: EventBus,
        symbols_provider: Callable[[], set[str]] | None = None,
        env_path: Path = ALPACA_ENV_PATH,
        ws_url: str = ALPACA_IEX_WS_URL,
    ) -> None:
        self.bus = bus
        self.symbols_provider = symbols_provider
        self.env_path = Path(env_path)
        self.ws_url = ws_url
        self.connected = False
        self.sleeping_offhours = False
        self.last_msg_ts: float | None = None
        self.messages_received = 0
        self.reconnects = 0
        self.last_error: str | None = None
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    def _tracked_symbols(self) -> list[str]:
        syms = set(DEFAULT_ALPACA_SYMBOLS)
        if self.symbols_provider:
            syms |= {s for s in self.symbols_provider() if s and ":" not in s}
        return sorted(syms)

    async def run(self) -> None:
        backoff = 5.0
        while not self._stop.is_set():
            key, secret = _load_alpaca_creds(self.env_path)
            if not key or not secret:
                self.last_error = "Alpaca credentials missing"
                self.sleeping_offhours = True
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=120.0)
                except asyncio.TimeoutError:
                    pass
                continue

            if not is_us_extended_hours():
                self.connected = False
                self.sleeping_offhours = True
                self.last_error = None
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=60.0)
                except asyncio.TimeoutError:
                    pass
                continue

            self.sleeping_offhours = False
            try:
                async with websockets.connect(
                    self.ws_url,
                    ping_interval=25,
                    ping_timeout=20,
                    max_size=2 * 1024 * 1024,
                ) as ws:
                    await ws.send(json.dumps({"action": "auth", "key": key, "secret": secret}))
                    syms = self._tracked_symbols()
                    await ws.send(json.dumps({"action": "subscribe", "trades": syms, "quotes": syms}))
                    self.connected = True
                    self.last_error = None
                    backoff = 5.0

                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        if not is_us_extended_hours():
                            break
                        self.last_msg_ts = time.time()
                        self.messages_received += 1
                        await self._handle_message(raw)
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
                backoff = min(120.0, backoff * 2.0)
            finally:
                self.connected = False

    async def _handle_message(self, raw: str | bytes) -> None:
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(items, list):
            items = [items]
        now = time.time()
        for msg in items:
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("T")
            if mtype == "error":
                self.last_error = f"alpaca_ws_error {msg.get('code')}: {msg.get('msg')}"
                continue
            sym = str(msg.get("S") or "")
            if not sym:
                continue
            if mtype == "t" and msg.get("p") is not None:
                try:
                    px = float(msg["p"])
                except (TypeError, ValueError):
                    continue
                await self.bus.publish(
                    MarketEvent(
                        source="alpaca",
                        symbol=sym,
                        data={"price": px, "trade_size": msg.get("s")},
                        ts=now,
                        priority=Priority.P1_HIGH,
                        family="price_tick",
                    )
                )
            elif mtype == "q" and msg.get("bp") and msg.get("ap"):
                try:
                    bp, ap = float(msg["bp"]), float(msg["ap"])
                    if bp > 0 and ap > 0:
                        mid = round((bp + ap) / 2.0, 4)
                        await self.bus.publish(
                            MarketEvent(
                                source="alpaca",
                                symbol=sym,
                                data={"price": mid, "bid": bp, "ask": ap},
                                ts=now,
                                priority=Priority.P2_INFO,
                                family="quote_tick",
                            )
                        )
                except (TypeError, ValueError):
                    continue
