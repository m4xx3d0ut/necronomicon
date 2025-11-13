import asyncio

import pytest


@pytest.mark.anyio("asyncio")
async def test_echo_provider_stream(monkeypatch):
    # Force echo regardless of env
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from server.providers import EchoProvider, get_provider_by_name

    p = get_provider_by_name("echo")
    assert isinstance(p, EchoProvider)
    out = []
    async for tok in p.stream("hello world"):
        out.append(tok)
    assert "".join(out) == "hello world "


def test_get_provider_by_name_prefers_openai_when_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    from server.providers import OpenAIProvider, get_provider_by_name

    p = get_provider_by_name("openai")
    assert isinstance(p, OpenAIProvider)


@pytest.mark.anyio("asyncio")
async def test_openai_provider_stream_parses_chunks(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    import json

    from server.providers import OpenAIProvider

    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"content": "foo"}}]}),
        ": ping",  # comment lines ignored
        "data: " + json.dumps({"choices": [{"delta": {"content": "bar"}}]}),
        "data: [DONE]",
    ]

    class FakeStreamResp:
        def __init__(self):
            self._content_decoder = type(
                "Decoder", (), {"json_loads": staticmethod(json.loads)}
            )()

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            for line in lines:
                await asyncio.sleep(0)
                yield line

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method, path, **kwargs):
            assert method == "POST"
            self.kwargs.update(kwargs)
            return FakeStreamResp()

    monkeypatch.setattr("server.providers.httpx.AsyncClient", FakeClient)

    provider = OpenAIProvider(api_key="sk-test", model="gpt", base_url="https://x")
    tokens = []
    async for chunk in provider.stream("hello"):
        tokens.append(chunk)
    assert "".join(tokens) == "foobar"
    assert provider.api_key == "sk-test"
