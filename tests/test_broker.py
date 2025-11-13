import asyncio
from contextlib import suppress

import pytest

from server.broker import RoomBroker


@pytest.mark.anyio("asyncio")
async def test_publish_fans_out_to_multiple_streams():
    broker = RoomBroker()

    async def read_one():
        gen = broker.stream("demo")
        try:
            return await gen.__anext__()
        finally:
            await gen.aclose()

    t1 = asyncio.create_task(read_one())
    t2 = asyncio.create_task(read_one())
    await asyncio.sleep(0)

    payload = {"msg": "ping"}
    await broker.publish("demo", payload)

    assert await asyncio.wait_for(t1, 1) == payload
    assert await asyncio.wait_for(t2, 1) == payload


@pytest.mark.anyio("asyncio")
async def test_stream_cleanup_on_cancelled_consumer():
    broker = RoomBroker()
    gen = broker.stream("solo")
    task = asyncio.create_task(gen.__anext__())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with suppress(RuntimeError):
        await gen.aclose()
    await asyncio.sleep(0)
    assert broker._subs["solo"] == set()


@pytest.mark.anyio("asyncio")
async def test_publish_drops_oldest_and_delivers_latest_when_queue_full():
    broker = RoomBroker()
    room = "slow"
    q = asyncio.Queue(maxsize=1)
    q.put_nowait({"stale": True})
    broker._subs[room].add(q)

    payload = {"fresh": True}
    await broker.publish(room, payload)

    assert q.qsize() == 1
    assert await q.get() == payload


@pytest.mark.anyio("asyncio")
async def test_publish_handles_queue_failures_gracefully(monkeypatch):
    broker = RoomBroker()

    class ExplodingQueue:
        def put_nowait(self, _):
            raise asyncio.QueueFull

        def get_nowait(self):
            raise RuntimeError("boom")

    room = "unstable"
    broker._subs[room].add(ExplodingQueue())

    await broker.publish(room, {"msg": "ignored"})
