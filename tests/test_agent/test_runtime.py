"""Recorded metrics, context filtering and bounded failure recovery."""

import asyncio
import json
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from src.agent.execution import Execution, model_context
from src.agent.resilience import Busy, ProviderGuard, Unavailable


async def test_measured_usage_includes_every_call():
    trace = Execution()
    logger = Mock()
    for i in (1, 2):
        await trace.on_chat_model_start({}, [], run_id=i)
        msg = AIMessage(
            content="private",
            usage_metadata={"input_tokens": 10, "output_tokens": i, "total_tokens": 10 + i},
        )
        await trace.on_llm_end(LLMResult(generations=[[ChatGeneration(message=msg)]]), run_id=i)
    result = trace.report("gpt-4o-mini", logger, "session", None)
    assert result["model_calls"] == logger.call_count == 2
    assert result["input_tokens"] == 20 and result["output_tokens"] == 3
    assert result["estimated_usd"] == pytest.approx(0.0000048)
    assert "private" not in str(result)
    assert all(call.kwargs["query"] is None for call in logger.call_args_list)


def test_projection_keeps_local_evidence_intact():
    messages = [
        HumanMessage(content="prior"),
        ToolMessage(content="old raw balance", tool_call_id="old"),
        AIMessage(content="prior answer", response_metadata={"private": "internal"}),
        HumanMessage(content="now"),
        ToolMessage(
            name="market_data_lookup",
            content=json.dumps(
                {
                    "data": [
                        {
                            "symbol": "B",
                            "price": 31,
                            "name": "PRIVATE_SENTINEL",
                            "account_name": "SECRET",
                        }
                    ]
                }
            ),
            tool_call_id="now",
        ),
    ]
    projected = model_context(messages)
    assert "PRIVATE_SENTINEL" in messages[-1].content
    assert all(
        word not in str(projected) for word in ("SECRET", "PRIVATE_SENTINEL", "old raw", "internal")
    )
    assert json.loads(projected[-1].content)["data"] == [{"symbol": "B", "price": 31}]


async def test_deadline_opens_circuit_with_only_one_probe():
    now = [20]
    guard = ProviderGuard(clock=lambda: now[0], threshold=2, limit=1)
    async with guard.request(1):
        with pytest.raises(Busy):
            async with guard.request(1):
                pytest.fail("admitted above capacity")
    for _ in range(2):
        with pytest.raises(TimeoutError):
            async with guard.request(0.001):
                await asyncio.sleep(1)
    assert guard.metrics()["timeouts"] == 2 and guard.metrics()["state"] == "open"
    with pytest.raises(Unavailable):
        async with guard.request(1):
            pytest.fail("used failed provider")
    now[0] += 31
    async with guard.request(1):
        assert guard.metrics()["state"] == "half-open"
        with pytest.raises(Unavailable):
            async with guard.request(1):
                pytest.fail("admitted second probe")
    assert guard.metrics()["state"] == "closed" and guard.active == 0
