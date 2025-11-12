from __future__ import annotations

import base64
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class BasicAuthMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        # Read credentials from env on each request so tests can patch
        user = os.getenv("BASIC_AUTH_USER")
        pw = os.getenv("BASIC_AUTH_PASS")
        if not user or not pw:
            return await self.app(scope, receive, send)

        request = Request(scope, receive=receive)
        # Allow health, static, and login without auth
        if (
            request.url.path.startswith("/health")
            or request.url.path.startswith("/static")
            or request.url.path.startswith("/login")
        ):
            return await self.app(scope, receive, send)

        # cookie session support
        sess = request.cookies.get("session")
        if sess:
            try:
                raw = base64.b64decode(sess).decode("utf-8")
                supplied_user, supplied_pw = raw.split(":", 1)
                if supplied_user == user and supplied_pw == pw:
                    return await self.app(scope, receive, send)
            except Exception:
                pass

        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("basic "):
            return await _unauthorized(send)
        try:
            raw = base64.b64decode(auth.split(" ", 1)[1]).decode("utf-8")
            supplied_user, supplied_pw = raw.split(":", 1)
        except Exception:
            return await _unauthorized(send)
        if supplied_user != user or supplied_pw != pw:
            return await _unauthorized(send)
        return await self.app(scope, receive, send)


async def _unauthorized(send):
    resp = Response(status_code=401)
    resp.headers["WWW-Authenticate"] = "Basic realm=restricted"
    await resp(scope={"type": "http"}, receive=None, send=send)  # type: ignore[arg-type]


class RateLimitMiddleware:
    def __init__(self, app) -> None:
        self.app = app
        self.buckets: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)

    def _limit(self) -> int:
        try:
            return int(os.getenv("RATE_LIMIT_PER_MIN", "120"))
        except Exception:
            return 120

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope, receive=receive)
        ip = request.client.host if request.client else "0.0.0.0"
        key = (ip, request.url.path)
        now = time.time()
        window = 60.0
        dq = self.buckets[key]
        # drop old
        while dq and now - dq[0] > window:
            dq.popleft()
        dq.append(now)
        if len(dq) > self._limit():
            data = {
                "error": "rate_limited",
                "retry_in": max(0, int(window - (now - dq[0]))),
            }
            return await JSONResponse(data, status_code=429)(scope, receive, send)
        return await self.app(scope, receive, send)
