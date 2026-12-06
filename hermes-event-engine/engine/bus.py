"""Modular EventBus interface (PriorityQueue today, NATS-swappable later)."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
import itertools

from engine.models import MarketEvent, Priority


class EventBus(ABC):
    """Abstract async event bus."""

    @abstractmethod
    async def publish(self, event: MarketEvent) -> None:
        raise NotImplementedError

    @abstractmethod
    async def get(self) -> MarketEvent:
        raise NotImplementedError

    @abstractmethod
    def qsize(self) -> int:
        raise NotImplementedError


class AsyncioPriorityEventBus(EventBus):
    """In-process priority-ordered asyncio event queue."""

    def __init__(self, maxsize: int = 4096) -> None:
        self._queue: asyncio.PriorityQueue[tuple[int, int, MarketEvent]] = asyncio.PriorityQueue(maxsize=maxsize)
        self._seq = itertools.count()

    async def publish(self, event: MarketEvent) -> None:
        prio = int(event.priority if isinstance(event.priority, Priority) else Priority.P2_INFO)
        seq = next(self._seq)
        try:
            self._queue.put_nowait((prio, seq, event))
        except asyncio.QueueFull:
            # Drop oldest/wait briefly rather than stalling WS heartbeat
            await self._queue.put((prio, seq, event))

    async def get(self) -> MarketEvent:
        _, _, event = await self._queue.get()
        return event

    def task_done(self) -> None:
        self._queue.task_done()

    def qsize(self) -> int:
        return self._queue.qsize()
