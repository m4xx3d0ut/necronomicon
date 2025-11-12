from __future__ import annotations

import asyncio
import re
from pathlib import Path

import httpx


async def render_index() -> str:
    from server.app import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.get("/")
        r.raise_for_status()
        return r.text


def derive_before(html: str) -> str:
    # Remove brand CSS and icons
    html = re.sub(r"\n\s*<link[^>]+href=\"/brand[^>]+>\s*", "\n", html)
    # Remove brand logo img in header
    html = re.sub(r"\s*<img[^>]+/brand/icon_32\.png[^>]*>\s*", " ", html)
    return html


async def main() -> None:
    outdir = Path("web/mockups/screenshots")
    outdir.mkdir(parents=True, exist_ok=True)
    after_html = await render_index()
    before_html = derive_before(after_html)
    (outdir / "before.html").write_text(before_html, encoding="utf-8")
    (outdir / "after.html").write_text(after_html, encoding="utf-8")
    # comparison wrapper
    comp = f"""
<!doctype html>
<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\"/>\n<title>Before vs After</title>\n<style>
body{{margin:0;font-family:ui-sans-serif,system-ui;}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:0; height:100vh;}}
header{{position:sticky;top:0;padding:10px 12px;font-weight:600;border-bottom:1px solid #ddd;background:#fafafa;}}
.pane header{{background:#fafafa;}}
.pane{{display:flex;flex-direction:column;}}
iframe{{flex:1;border:0;width:100%;}}
</style>\n</head>
<body>
  <div class=\"grid\">
    <div class=\"pane\">\n<header>Before (pre-brand)</header>\n<iframe src=\"before.html\"></iframe>\n</div>
    <div class=\"pane\">\n<header>After (brand applied)</header>\n<iframe src=\"after.html\"></iframe>\n</div>
  </div>
</body>\n</html>
"""
    (outdir / "comparison.html").write_text(comp, encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())

