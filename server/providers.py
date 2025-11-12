from __future__ import annotations

import asyncio
from typing import AsyncIterator


class Provider:
    async def stream(self, prompt: str) -> AsyncIterator[str]:  # pragma: no cover
        raise NotImplementedError


class EchoProvider(Provider):
    async def stream(self, prompt: str) -> AsyncIterator[str]:
        for token in prompt.split():
            await asyncio.sleep(0)  # yield control
            yield token + " "


def default_provider() -> Provider:
    return EchoProvider()
