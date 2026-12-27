"""Isolation, restart and migration through real API and storage boundaries."""

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from langchain_core.messages import HumanMessage, messages_to_dict
from pydantic import ValidationError

from evals.application.fixtures import ScriptedChat
from src.api import routes
from src.utils import config, session_store

MEMBERS = {
    key: {"access_token": key * 40, "ghostfolio_token": "financial-" + key} for key in ("a", "b")
}


def test_duplicate_credentials_rejected():
    with pytest.raises(ValidationError):
        config.Settings(api_access_token="a" * 40, workspace_users=MEMBERS)


@pytest.fixture
def workspace_root():
    # Keep the credential-scoped folder below the Windows legacy path limit.
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as short:
        yield Path(short)


async def test_same_session_id_in_two_workspaces(workspace_root, monkeypatch):
    settings = config.Settings(api_access_token="o" * 40, workspace_users=MEMBERS).model_copy(
        update={"openai_api_key": "offline"}
    )
    monkeypatch.setattr("src.api.security.get_settings", lambda: settings)
    monkeypatch.setattr(routes, "_members", {})
    monkeypatch.setattr(session_store, "SESSIONS_DIR", workspace_root / "sample")

    async def send(client, key, method, url, **kwargs):
        response = await client.request(
            method, url, headers={"Authorization": "Bearer " + key * 40}, **kwargs
        )
        assert config.current_workspace.get() is None
        return response

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=routes.app), base_url="http://test"
    ) as client:
        with (
            patch(
                "src.agent.core.ChatOpenAI",
                side_effect=lambda **kwargs: ScriptedChat(metric="clarify"),
            ),
            patch("src.agent.core.log_usage"),
        ):
            for path in (
                "/metrics",
                "/agent/config",
                "/repo/connections",
                "/feedback",
                "/docs",
                "/evals/run",
            ):
                assert (await send(client, "a", "GET", path)).status_code == 403
            assert (await send(client, "a", "GET", "/setup")).json() == {
                "model": True,
                "sample": False,
                "member": True,
            }
            turns = await asyncio.gather(
                *(
                    send(
                        client,
                        key,
                        "POST",
                        "/chat",
                        json={
                            "session_id": "same",
                            "message": "Which account do you mean for " + key + "?",
                            "user_id": "owner",
                            "repo_id": "ignored",
                        },
                    )
                    for key in MEMBERS
                )
            )
            assert all(
                r.status_code == 200 and r.json()["execution"]["model_calls"] == 1 for r in turns
            )
            assert {a.settings.ghostfolio_access_token for a in routes._members.values()} == {
                "financial-a",
                "financial-b",
            }
            assert len({a._session_store.database for a in routes._members.values()}) == 2
            routes._members.clear()
            for key in MEMBERS:
                history = (await send(client, key, "GET", "/sessions/same")).json()
                assert history["messages"][0]["content"].endswith("for " + key + "?")
                assert history["messages"][-1]["execution"]["model_calls"] == 1
            assert (await send(client, "a", "DELETE", "/sessions/same")).status_code == 200
            assert not (await send(client, "a", "GET", "/sessions")).json()["sessions"]
            assert len((await send(client, "b", "GET", "/sessions")).json()["sessions"]) == 1


def test_old_sessions_import_only_once(tmp_path):
    old = {
        "session_id": "test",
        "last_accessed": "2026-01-01",
        "messages": messages_to_dict([HumanMessage(content="Hello")]),
    }
    (tmp_path / "index.json").write_text(json.dumps({"entries": [old]}))
    legacy = tmp_path / session_store._session_file_name("test")
    legacy.write_text(json.dumps(old))
    database = session_store.SessionStore(tmp_path)
    assert database.get_history("test")[0].content == "Hello"
    assert database.delete_session("test")
    assert not session_store.SessionStore(tmp_path).get_history("test")
    assert legacy.exists()
