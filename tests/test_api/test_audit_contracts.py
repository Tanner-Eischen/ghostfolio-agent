"""Ensure serialized API responses retain evidence and honest status signals."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from src.api import routes
from src.verification.pipeline import VerificationPipeline


@pytest.fixture
def client(api_credentials):
    return TestClient(routes.app, headers=api_credentials)


def test_eval_results_retain_complete_evidence_and_null_unmeasured_rate(client):
    raw = {"summary": {"total_tests": 1, "passed": 1, "failed": 0, "pass_rate": 100}, "results": [{
        "id": "audit-1", "category": "edge", "passed": True, "input": "Question", "response": "Answer",
        "confidence": None, "tool_calls": ["portfolio_analysis"],
        "tool_call_details": [{"tool": "portfolio_analysis", "input": {}}],
        "tool_outputs": [{"total_value": 100}],
        "criteria_results": [{"id": "c1", "check_type": "field_matches", "expected": 100, "actual": 100, "passed": True}],
    }]}
    with patch.object(routes, "get_latest_results", return_value=raw):
        response = client.get("/evals/results")
    assert response.status_code == 200
    result = response.json()["results"][0]
    for field in ["input", "response", "category", "tool_calls", "tool_call_details", "tool_outputs", "criteria_results"]:
        assert result[field] == raw["results"][0][field] if field != "criteria_results" else result[field][0]["actual"] == 100
    assert result["confidence"] is None
    assert response.json()["summary"]["hallucination_rate"] is None


def test_eval_run_returns_completed_only_after_awaiting_runner(client):
    runner = AsyncMock(return_value="finished-run")
    with patch.object(routes, "run_evals_async", runner):
        response = client.post("/evals/run", json={"config": {"confidence_scoring": False}})
    assert response.json() == {"run_id": "finished-run", "status": "completed"}
    runner.assert_awaited_once()
    assert runner.call_args.args[0]["confidence_scoring"] is False
    assert client.post("/evals/run", json={"config": {"confidence_threshold": 101}}).status_code == 422


def test_chat_normalizes_tool_contract_and_preserves_verification(client):
    agent = AsyncMock()
    agent.chat_with_context.return_value = {
        "message": "Uncertain", "session_id": "one", "confidence": None, "confidence_level": "NOT_SCORED",
        "tool_calls": [{"tool": "portfolio_analysis", "input": {"account_id": "a"}}],
        "verification_passed": False, "requires_escalation": True,
        "escalation_triggers": ["Missing evidence"], "metadata": {},
    }
    with patch.object(routes, "get_agent", return_value=agent):
        response = client.post("/chat", json={"message": "Value?"})
    data = response.json()
    assert data["tool_calls"] == [{"name": "portfolio_analysis", "args": {"account_id": "a"}}]
    assert data["confidence"] is None
    assert not data["verification_passed"]
    assert data["requires_escalation"]
    assert data["escalation_triggers"] == ["Missing evidence"]


def test_verification_config_round_trip_controls_existing_pipeline(client):
    pipeline = VerificationPipeline()
    response = client.put("/verification/config", json={"confidence_threshold": 91, "strict_mode": True})
    assert response.status_code == 200
    assert client.get("/verification/config").json()["strict_mode"] is True
    assert pipeline.confidence_threshold == 91
    assert pipeline.strict_mode is True


def test_restored_session_keeps_failed_verification(client):
    from unittest.mock import Mock
    details = {"verification_passed": False, "requires_escalation": True, "confidence": 25,
               "escalation_triggers": ["Wrong sign"], "tool_calls": [{"name": "portfolio_analysis", "args": {}}]}
    agent = Mock()
    agent.get_session_history.return_value = [AIMessage(content="Uncertain", response_metadata={"ghostfolio": details})]
    with patch.object(routes, "get_agent", return_value=agent):
        message = client.get("/sessions/restored").json()["messages"][0]
    for key, value in details.items():
        assert message[key] == value


def test_generated_registration_refreshes_api_agent_and_dispatches_proxy(client, tmp_path, monkeypatch):
    from unittest.mock import Mock

    from src.tools.generated_store import GeneratedToolStore
    from src.utils.config import Settings

    store = GeneratedToolStore(tmp_path / "generated")
    monkeypatch.setattr("src.tools.registry.get_generated_tool_store", lambda: store)
    monkeypatch.setattr("src.tools.sandbox.get_settings", lambda: Settings(generated_tool_execution_enabled=False))
    active_agent = Mock()
    active_agent.reload_tools.return_value = True
    monkeypatch.setattr(routes, "_agent", active_agent)
    code = 'from langchain_core.tools import tool\n@tool\nasync def double(value: int) -> int:\n    """Double."""\n    return value * 2\n'
    result = client.post("/tools/register", json={"name": "double", "description": "Double", "generated_code": code})
    assert result.status_code == 200
    assert result.json()["success"]
    assert result.json()["agent_reloaded"]
    active_agent.reload_tools.assert_called_once()
    execution = client.post("/tools/double/execute", json={"parameters": {"value": 2}}).json()
    assert not execution["success"]
    assert "execution is disabled" in execution["result"]["error"]
    assert client.delete("/tools/generated/double").json()["success"]
    assert active_agent.reload_tools.call_count == 2
