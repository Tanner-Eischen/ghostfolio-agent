"""Real ASGI requests exercise the fail-closed single-owner access boundary."""

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import routes
from src.api.security import OwnerAccessMiddleware
from src.utils.config import Settings

TOKEN = "offline-owner-token-at-least-32-characters"


@pytest.mark.parametrize("path", ["/sessions", "/sessions/private", "/repo/connections", "/agent/config", "/docs", "/openapi.json"])
def test_private_endpoints_reject_anonymous_requests(path, monkeypatch):
    monkeypatch.setattr("src.api.security.get_settings", lambda: Settings(api_access_token=TOKEN))
    with patch.object(routes, "get_agent") as agent:
        response = TestClient(routes.app).get(path)
    assert response.status_code == 401
    agent.assert_not_called()


def test_mutations_require_owner_token(monkeypatch):
    monkeypatch.setattr("src.api.security.get_settings", lambda: Settings(api_access_token=TOKEN))
    client = TestClient(routes.app)
    for path in ["/chat", "/repo/connect", "/tools/register", "/evals/run"]:
        assert client.post(path, json={}).status_code == 401
    assert client.delete("/sessions/private").status_code == 401
    assert client.put("/verification/config", json={}).status_code == 401
    assert client.get("/auth/session", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/auth/session", headers={"Authorization": f"Bearer {TOKEN}"}).json() == {"authenticated": True}


def test_missing_configuration_fails_closed_but_health_is_available(monkeypatch):
    monkeypatch.setattr("src.api.security.get_settings", lambda: Settings(api_access_token=""))
    client = TestClient(routes.app)
    assert client.get("/sessions").status_code == 503
    assert client.get("/health").status_code == 200


def test_expensive_limit_cannot_be_bypassed_with_forwarded_headers(monkeypatch):
    settings = Settings(api_access_token=TOKEN, expensive_request_limit_per_minute=1,
                        rate_limit_per_minute=3)
    monkeypatch.setattr("src.api.security.get_settings", lambda: settings)
    now = [100.0]
    monkeypatch.setattr("src.api.security.time.monotonic", lambda: now[0])
    app = FastAPI()
    app.add_middleware(OwnerAccessMiddleware)

    @app.post("/chat")
    def chat():
        return {"ok": True}

    @app.get("/sessions")
    def sessions():
        return []

    client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
    assert client.post("/chat").status_code == 200
    limited = client.post("/chat", headers={"X-Forwarded-For": "192.0.2.2"})
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "60"
    assert client.get("/sessions").status_code == 200
    assert client.get("/sessions").status_code == 200
    assert client.get("/sessions").status_code == 429
    now[0] += 61
    assert client.post("/chat").status_code == 200


def test_short_owner_tokens_are_rejected():
    with pytest.raises(ValueError, match="at least 32"):
        Settings(api_access_token="insecure")
