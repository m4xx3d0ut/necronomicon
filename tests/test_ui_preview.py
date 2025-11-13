import base64
from pathlib import Path

import httpx
import pytest

from server.app import app


@pytest.mark.anyio("asyncio")
async def test_preview_streams_text_chunks():
    sample = Path("var/preview_text.txt")
    sample.write_text("preview example\nsecond line", encoding="utf-8")
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as ac:
            resp = await ac.get("/preview", params={"path": str(sample)})
    finally:
        sample.unlink(missing_ok=True)

    assert resp.status_code == 200
    body = resp.text
    assert '"type":"preview-meta"' in body
    assert '"mode":"text"' in body
    assert '"type":"preview-chunk"' in body
    assert '"type":"preview-complete"' in body


@pytest.mark.anyio("asyncio")
async def test_preview_streams_image_payload():
    data = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO2NZWQAAAAASUVORK5CYII="
    )
    sample = Path("var/preview_image.png")
    sample.write_bytes(data)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as ac:
            resp = await ac.get("/preview", params={"path": str(sample)})
    finally:
        sample.unlink(missing_ok=True)

    assert resp.status_code == 200
    body = resp.text
    assert '"mode":"image"' in body
    assert '"type":"preview-image"' in body
    assert '"type":"preview-complete"' in body
