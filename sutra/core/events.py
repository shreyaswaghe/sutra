from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


@dataclass
class RunEvent:
    event_type: str
    sweep_id: int
    run_id: int
    data: dict = field(default_factory=dict)


class EventBus:
    def __init__(self) -> None:
        self._queues: list[asyncio.Queue] = []

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._queues.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        try:
            self._queues.remove(q)
        except ValueError:
            pass

    def publish(self, event: RunEvent) -> None:
        for q in list(self._queues):
            try:
                q.put_nowait(event)
            except (asyncio.QueueFull, RuntimeError):
                pass


event_bus = EventBus()
