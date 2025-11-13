from __future__ import annotations

import asyncio
import re
from pathlib import Path

import httpx


def _read_text(path: str) -> str:
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.exists() else ""


async def render_index() -> str:
    from server.app import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        r = await ac.get("/")
        r.raise_for_status()
        return r.text


def inline_css(html: str, include_brand: bool) -> str:
    # Collect CSS text
    app_css = _read_text("web/static/styles.css")
    brand_map_css = _read_text("web/static/brand.css") if include_brand else ""
    brand_theme_css = (
        _read_text("style/necronomicon_brand_pack/necronomicon.theme.css")
        if include_brand
        else ""
    )
    # Strip original link tags
    html = re.sub(r"\n\s*<link[^>]+href=\"/(static|brand)[^>]+>\s*", "\n", html)
    # Remove brand logo if not including brand
    if not include_brand:
        html = re.sub(r"\s*<img[^>]+/brand/icon_32\.png[^>]*>\s*", " ", html)
    # Inject styles right before closing </head>
    style_block = (
        "\n<style>\n"
        + app_css
        + "\n"
        + brand_theme_css
        + "\n"
        + brand_map_css
        + "\n</style>\n"
    )
    html = re.sub(r"</head>", style_block + "</head>", html, count=1, flags=re.I)
    return html


async def main() -> None:
    outdir = Path("var/snapshots")
    outdir.mkdir(parents=True, exist_ok=True)
    after_html = await render_index()
    before_html = inline_css(after_html, include_brand=False)
    after_html = inline_css(after_html, include_brand=True)
    (outdir / "before.html").write_text(before_html, encoding="utf-8")
    (outdir / "after.html").write_text(after_html, encoding="utf-8")
    # comparison wrapper
    comp = """
<!doctype html>
<html lang=\"en\">
<head>
<meta charset=\"utf-8\"/>
<title>Before vs After</title>
<style>
body {
  margin: 0;
  font-family: ui-sans-serif, system-ui;
}
.grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0;
  height: 100vh;
}
header {
  position: sticky;
  top: 0;
  padding: 10px 12px;
  font-weight: 600;
  border-bottom: 1px solid #ddd;
  background: #fafafa;
}
.pane header {
  background: #fafafa;
}
.pane {
  display: flex;
  flex-direction: column;
}
iframe {
  flex: 1;
  border: 0;
  width: 100%;
}
</style>
</head>
<body>
  <div class=\"grid\">
    <div class=\"pane\">
<header>Before (pre-brand)</header>
<iframe src=\"before.html\"></iframe>
</div>
    <div class=\"pane\">
<header>After (brand applied)</header>
<iframe src=\"after.html\"></iframe>
</div>
  </div>
</body>
</html>
"""
    (outdir / "comparison.html").write_text(comp, encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
