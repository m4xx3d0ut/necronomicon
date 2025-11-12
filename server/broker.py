from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import AsyncIterator, Dict


class RoomBroker:
    def __init__(self) -> None:
        self._queues: Dict[str, asyncio.Queue] = defaultdict(asyncio.Queue)

    async def publish(self, room: str, event: dict) -> None:
        await self._queues[room].put(event)

    async def stream(self, room: str) -> AsyncIterator[dict]:
        q = self._queues[room]
        while True:
            item = await q.get()
            yield item


broadcast = RoomBroker()
