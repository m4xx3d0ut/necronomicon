from __future__ import annotations

import asyncio
import os
from typing import AsyncIterator

import httpx


class Provider:
    async def stream(self, prompt: str) -> AsyncIterator[str]:  # pragma: no cover
        raise NotImplementedError


class EchoProvider(Provider):
    async def stream(self, prompt: str) -> AsyncIterator[str]:
        for token in prompt.split():
            await asyncio.sleep(0)  # yield control
            yield token + " "


class OpenAIProvider(Provider):
    def __init__(
        self, api_key: str, model: str, base_url: str = "https://api.openai.com/v1"
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")

    async def stream(self, prompt: str) -> AsyncIterator[str]:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "You are a helpful developer assistant."},
                {"role": "user", "content": prompt},
            ],
            "stream": True,
            "temperature": 0.3,
        }
        async with httpx.AsyncClient(base_url=self.base_url, timeout=30) as ac:
            async with ac.stream(
                "POST", "/chat/completions", headers=headers, json=payload
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    if line.startswith(":"):
                        continue
                    if not line.startswith("data: "):
                        continue
                    data = line[len("data: ") :]
                    if data.strip() == "[DONE]":
                        break
                    # Minimal JSON parse without import to avoid overhead; httpx/json ok
                    try:
                        obj = resp._content_decoder.json_loads(data)  # type: ignore[attr-defined]
                    except Exception:
                        continue
                    try:
                        delta = obj["choices"][0]["delta"].get("content")
                        if delta:
                            yield delta
                    except Exception:
                        continue


def get_provider_by_name(name: str) -> Provider:
    if name == "openai" and os.getenv("OPENAI_API_KEY"):
        return OpenAIProvider(
            api_key=os.getenv("OPENAI_API_KEY", ""),
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        )
    return EchoProvider()


def get_provider() -> Provider:
    return get_provider_by_name(os.getenv("PROVIDER", "codex").lower())
