"""Exercise the real LangGraph reducer with a deterministic local model."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from src.agent.core import GhostfolioAgent


class LocalChatModel(FakeMessagesListChatModel):
    model_name: str = "offline-test"

    def bind_tools(self, tools, **kwargs):
        return self


def make_agent(responses, tools=None):
    model = LocalChatModel(responses=responses)
    with patch("src.agent.core.ChatOpenAI", return_value=model), patch(
        "src.agent.core.get_all_tools", return_value=tools or []
    ):
        return GhostfolioAgent(use_verification=False, enable_tracing=False)


@pytest.mark.asyncio
async def test_real_graph_history_is_linear_survives_reload_and_clears():
    agent = make_agent([AIMessage(content=f"Answer {i}") for i in range(4)])
    for turn in range(3):
        await agent.chat_with_context(f"Question {turn}", "audit")
        assert len(agent.get_session_history("audit")) == 2 * (turn + 1)
    restored = make_agent([AIMessage(content="Restored answer")])
    assert len(restored.get_session_history("audit")) == 6
    await restored.chat_with_context("After restart", "audit")
    assert len(restored.get_session_history("audit")) == 8
    assert restored.clear_conversation("audit")
    await restored.chat_with_context("Fresh question", "audit")
    assert [m.content for m in restored.get_session_history("audit")] == ["Fresh question", "Restored answer"]
    assert restored.graph.checkpointer is None


@pytest.mark.asyncio
async def test_current_turn_does_not_report_previous_tools():
    @tool
    def portfolio_fixture() -> dict:
        """Read a deterministic sample portfolio."""
        return {"total_value": 100}

    agent = make_agent([
        AIMessage(content="", tool_calls=[{"name": "portfolio_fixture", "args": {}, "id": "call-1"}]),
        AIMessage(content="Your value is 100."),
        AIMessage(content="Hello again."),
    ], [portfolio_fixture])
    first = await agent.chat_with_context("Value?", "audit-tools")
    second = await agent.chat_with_context("Hello", "audit-tools")
    assert first["tool_outputs"] == [{"total_value": 100}]
    assert len(first["tool_calls"]) == 1
    assert second["tool_calls"] == []
    assert second["tool_outputs"] == []
    assert len(agent.get_session_history("audit-tools")) == 6


@pytest.mark.asyncio
async def test_clear_during_request_does_not_resurrect_session():
    agent = make_agent([AIMessage(content="Old answer")])
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed(inputs, config):
        entered.set()
        await release.wait()
        return {"messages": inputs["messages"] + [AIMessage(content="Old answer")]}

    agent.graph.ainvoke = delayed
    pending = asyncio.create_task(agent.chat_with_context("Old question", "clear-running"))
    await entered.wait()
    agent.clear_conversation("clear-running")
    release.set()
    await pending
    assert agent.get_session_history("clear-running") == []
    assert agent._session_store.list_sessions() == []


@pytest.mark.asyncio
async def test_concurrent_turns_in_same_session_do_not_lose_messages():
    agent = make_agent([AIMessage(content="A"), AIMessage(content="B")])
    await asyncio.gather(agent.chat_with_context("one", "same"), agent.chat_with_context("two", "same"))
    assert [m.content for m in agent.get_session_history("same")] == ["one", "A", "two", "B"]


@pytest.mark.asyncio
async def test_replaced_agent_clear_invalidates_old_inflight_turn():
    old = make_agent([AIMessage(content="Old")])
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed(inputs, config):
        entered.set()
        await release.wait()
        return {"messages": inputs["messages"] + [AIMessage(content="Old")]}

    old.graph.ainvoke = delayed
    pending = asyncio.create_task(old.chat_with_context("Old question", "replaced"))
    await entered.wait()
    replacement = make_agent([AIMessage(content="New")])
    replacement.clear_conversation("replaced")
    new_turn = asyncio.create_task(replacement.chat_with_context("Fresh question", "replaced"))
    release.set()
    await asyncio.gather(pending, new_turn)
    expected = ["Fresh question", "New"]
    assert [m.content for m in replacement.get_session_history("replaced")] == expected
    assert [m.content for m in old.get_session_history("replaced")] == expected


@pytest.mark.asyncio
async def test_missing_tool_evidence_is_not_invented_from_answer():
    agent = make_agent([])
    agent.graph.ainvoke = AsyncMock(return_value={"messages": [
        AIMessage(content="The total is 999999.", tool_calls=[{"name": "missing", "args": {}, "id": "x"}]),
    ]})
    agent.use_verification = True
    from src.verification.pipeline import VerificationReport
    agent.verification = AsyncMock()
    agent.verification.verify.return_value = VerificationReport(passed=False, confidence_score=0, confidence_level="LOW")
    await agent.chat_with_context("Value?", "no-evidence")
    assert agent.verification.verify.call_args.kwargs["tool_outputs"] == []
    persisted = agent._session_store.get_history("no-evidence")[-1].response_metadata["ghostfolio"]
    assert persisted["verification_passed"] is False
    assert persisted["confidence"] == 0
