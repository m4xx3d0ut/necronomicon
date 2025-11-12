import os
import pytest


@pytest.mark.anyio("asyncio")
async def test_echo_provider_stream(monkeypatch):
    # Force echo regardless of env
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from server.providers import get_provider_by_name, EchoProvider

    p = get_provider_by_name("echo")
    assert isinstance(p, EchoProvider)
    out = []
    async for tok in p.stream("hello world"):
        out.append(tok)
    assert "".join(out) == "hello world "


def test_get_provider_by_name_prefers_openai_when_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    from server.providers import get_provider_by_name, OpenAIProvider

    p = get_provider_by_name("openai")
    assert isinstance(p, OpenAIProvider)

