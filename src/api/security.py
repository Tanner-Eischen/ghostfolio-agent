"""One owner by default. Optional members have separate accounts and a route allowlist."""

import re
from langsmith import tracing_context
import hmac
import time
from collections import deque

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from src.utils.config import current_workspace, get_settings


PUBLIC_READS = frozenset(
    {
        "/health",
        "/demo/balance",
        "/demo/quote",
        "/demo/swapped",
        "/demo/invented",
    }
)


class OwnerAccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.members = {}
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
            await JSONResponse({"detail": "API access is not configured"}, status_code=503)(
                scope, receive, send
            )
            return
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, token = authorization.partition(" ")
        identity = None
        owner = hmac.compare_digest(token.encode(), expected.encode())
        if not owner:
            for name, member in getattr(settings, "workspace_users", {}).items():
                if hmac.compare_digest(token.encode(), member.access_token.encode()):
                    identity = name
                    settings = settings.model_copy(
                        update={
                            "workspace_id": name,
                            "workspace_users": {},
                            "langsmith_tracing": False,
                            "api_access_token": member.access_token,
                            "ghostfolio_access_token": member.ghostfolio_token,
                            "ghostfolio_base_currency": member.base_currency
                            or settings.ghostfolio_base_currency,
                            "use_mock_data": False,
                            "generated_tool_execution_enabled": False,
                        }
                    )
                    break
        if scheme.lower() != "bearer" or not (owner or identity is not None):
            await JSONResponse(
                {"detail": "Authentication required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
            return
        if (
            identity is not None
            and path
            not in {
                "/auth/session",
                "/setup",
                "/ghostfolio/check",
                "/chat",
                "/chat/tools",
                "/sessions",
                "/portfolio",
                "/portfolio/risk",
            }
            and not re.fullmatch(r"/sessions/[^/]+", path)
        ):
            await JSONResponse({"detail": "Owner access required"}, status_code=403)(
                scope, receive, send
            )
            return

        # Only owner authentication and a read-only connection test precede personal setup.
        if (
            not settings.use_mock_data
            and not settings.model_ready
            and path
            not in {
                "/auth/session",
                "/setup",
                "/ghostfolio/check",
                "/docs",
                "/openapi.json",
                "/redoc",
            }
        ):
            await JSONResponse(
                {"detail": "Configure the server model key to use personal data."}, status_code=403
            )(scope, receive, send)
            return

        now = time.monotonic()
        expensive = scope["method"] == "POST" and (
            path in {"/chat", "/ghostfolio/check", "/evals/run", "/repo/connect"}
            or path.endswith(("/execute", "/generate-tool"))
        )
        normal, costly = (
            (self.requests, self.expensive_requests)
            if owner
            else self.members.setdefault(identity, (deque(), deque()))
        )
        buckets = [(normal, settings.rate_limit_per_minute)]
        if expensive:
            buckets.append((costly, settings.expensive_request_limit_per_minute))
        for bucket, limit in buckets:
            while bucket and bucket[0] <= now - 60:
                bucket.popleft()
            if len(bucket) >= limit:
                await JSONResponse(
                    {"detail": "Request limit exceeded. Try again shortly."},
                    status_code=429,
                    headers={"Retry-After": "60"},
                )(scope, receive, send)
                return
        for bucket, _ in buckets:
            bucket.append(now)
        if owner:
            await self.app(scope, receive, send)
            return
        marker = current_workspace.set(settings)
        try:
            with tracing_context(enabled=False):
                await self.app(scope, receive, send)
        finally:
            current_workspace.reset(marker)
