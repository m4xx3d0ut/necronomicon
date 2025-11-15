from __future__ import annotations

import os
from typing import Optional

import httpx


class PMAgent:
    def __init__(self) -> None:
        self.mode = os.getenv("PM_AGENT_MODE", "forward").lower()
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.api_key = os.getenv("OPENAI_API_KEY")
        self.base_url = os.getenv(
            "OPENAI_BASE_URL",
            "https://api.openai.com/v1",
        )

    async def maybe_forward_to_dev(self, message: str) -> Optional[str]:
        # forward mode: explicit prefix
        if self.mode == "forward":
            trimmed = message.strip()
            if trimmed.startswith("/to-dev "):
                return trimmed[8:].strip()
            # Also support name addressing: "DEV: <text>"
            lower = trimmed.lower()
            if lower.startswith("dev:"):
                return trimmed.split(":", 1)[1].strip()
            return None

        if self.mode == "openai" and self.api_key:
            prompt = (
                "You are a project manager. Convert the user text into a brief, "
                "actionable instruction for a developer agent working directly in "
                "the repo. Do not include pleasantries; use present tense and be "
                "specific."
            )
            text = await self._openai_chat(prompt, message)
            return text.strip() if text else None

        return None

    async def _openai_chat(self, system_prompt: str, user_text: str) -> Optional[str]:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=30) as ac:
                resp = await ac.post(
                    "/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_text},
                        ],
                        "temperature": 0.3,
                    },
                )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]
        except Exception:
            return None
