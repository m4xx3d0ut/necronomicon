from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import AsyncIterator, Dict, Set


class RoomBroker:
    """Simple in-memory pub/sub with per-room fan-out.

    Each subscriber gets its own queue so multiple SSE clients
    can receive the same events concurrently.
    """

    def __init__(self) -> None:
        self._subs: Dict[str, Set[asyncio.Queue]] = defaultdict(set)

    async def publish(self, room: str, event: dict) -> None:
        # Snapshot current subscribers to avoid mutation during iteration
        for q in list(self._subs.get(room, ())):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                # Drop oldest and retry to avoid blocking
                try:
                    _ = q.get_nowait()
                    q.put_nowait(event)
                except Exception:
                    # Give up for this slow subscriber
                    pass

    async def stream(self, room: str) -> AsyncIterator[dict]:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subs[room].add(q)
        try:
            while True:
                item = await q.get()
                yield item
        finally:
            # Ensure we remove the subscriber when the stream is closed/cancelled
            self._subs[room].discard(q)


broadcast = RoomBroker()
