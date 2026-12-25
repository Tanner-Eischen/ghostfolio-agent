"""Fail-closed access boundary for a single-owner deployment.

All authenticated requests act as the one configured owner. This is deliberately
not a multi-tenant authorization scheme. Rate limits apply across that owner's
requests within one server process, regardless of client-supplied proxy headers.
"""

import hmac
import time
from collections import deque

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from src.utils.config import get_settings


PUBLIC_READS = frozenset({
    "/health", "/demo/balance", "/demo/quote", "/demo/swapped", "/demo/invented",
})


class OwnerAccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.requests: deque[float] = deque()
        self.expensive_requests: deque[float] = deque()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        headers = dict(scope.get("headers", []))
        preflight = scope["method"] == "OPTIONS" and b"access-control-request-method" in headers
        if (path in PUBLIC_READS and scope["method"] in {"GET", "HEAD"}) or preflight:
            await self.app(scope, receive, send)
            return
        settings = get_settings()
        expected = settings.api_access_token
        if not expected:
            await JSONResponse({"detail": "API access is not configured"}, status_code=503)(scope, receive, send)
            return
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), expected.encode()):
            await JSONResponse(
                {"detail": "Authentication required"}, status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
            return

        # Only owner authentication and a read-only connection test precede personal setup.
        if not settings.use_mock_data and not settings.model_ready and path not in {
            "/auth/session", "/setup", "/ghostfolio/check", "/docs", "/openapi.json", "/redoc"
        }:
            await JSONResponse(
                {"detail": "Configure the server model key to use personal data."}, status_code=403
            )(scope, receive, send)
            return

        now = time.monotonic()
        expensive = scope["method"] == "POST" and (
            path in {"/chat", "/ghostfolio/check", "/evals/run", "/repo/connect"}
            or path.endswith(("/execute", "/generate-tool"))
        )
        buckets = [(self.requests, settings.rate_limit_per_minute)]
        if expensive:
            buckets.append((self.expensive_requests, settings.expensive_request_limit_per_minute))
        for bucket, limit in buckets:
            while bucket and bucket[0] <= now - 60:
                bucket.popleft()
            if len(bucket) >= limit:
                await JSONResponse(
                    {"detail": "Request limit exceeded. Try again shortly."},
                    status_code=429, headers={"Retry-After": "60"},
                )(scope, receive, send)
                return
        for bucket, _ in buckets:
            bucket.append(now)
        await self.app(scope, receive, send)
