"""Watchlist file mtime watcher & countdown clock tick producer."""

from __future__ import annotations

import asyncio
from pathlib import Path
import time
from typing import Callable

from engine.bus import EventBus
from engine.models import MarketEvent, Priority


class ClockAndWatchlistProducer:
    """Emits periodic clock events for countdown rules and refreshes watchlist.json on change."""

    def __init__(
        self,
        bus: EventBus,
        watchlist_path: Path,
        on_watchlist_change: Callable[[], None],
    ) -> None:
        self.bus = bus
        self.watchlist_path = Path(watchlist_path)
        self.on_watchlist_change = on_watchlist_change
        self._last_mtime: float | None = None
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        while not self._stop.is_set():
            if self.watchlist_path.exists():
                try:
                    mtime = self.watchlist_path.stat().st_mtime
                    if self._last_mtime is None or mtime != self._last_mtime:
                        self._last_mtime = mtime
                        self.on_watchlist_change()
                except OSError:
                    pass
            await self.bus.publish(
                MarketEvent(
                    source="clock",
                    symbol="CLOCK",
                    data={"tick": True},
                    ts=time.time(),
                    priority=Priority.P2_INFO,
                    family="clock",
                )
            )
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=15.0)
            except asyncio.TimeoutError:
                pass
