"""Reference-blind agents and observable tool trajectories, without network calls."""

import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from weakref import WeakKeyDictionary

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError

from evals.benchmark.adapters import (
    DISABLED_OPENROUTER_PLUGINS,
    MAX_TOOL_CALLS,
    MAX_TURNS,
    OPENROUTER_BASE_URL,
    AgentConfig,
    FixtureEnvironment,
    FreeRouteViolation,
    OpenAIAdapter,
    _aggregate_usage,
    _pace_openrouter_request,
    create_agent,
)
from evals.benchmark.dataset import load_fixtures


@pytest.fixture
def fixture():
    return load_fixtures().fixtures["standard"].model_dump()


@pytest.mark.parametrize("configuration", [
    {"kind": "openai"},
    {"kind": "offline", "model": "pretend-model"},
    {"kind": "offline", "system_prompt": "A model-only prompt"},
    {"kind": "openai", "model": "explicit-model", "system_prompt": "   "},
    {"temperature": float("nan")},
    {"timeout_seconds": 0},
    {"price_input_per_million": 1},
    {"kind": "openai", "model": "explicit-model", "policy": "baseline"},
    {"api_key": "credentials-must-not-enter-manifests"},
    {"kind": "openrouter", "model": "vendor/paid-model", "provider_slug": "vendor/fp8"},
    {"kind": "openrouter", "model": "openrouter/free", "provider_slug": "vendor/fp8"},
    {"kind": "openrouter", "model": "vendor/model:free"},
    {"kind": "openrouter", "model": "vendor/model:free", "provider_slug": "vendor/fp8", "price_input_per_million": 1, "price_output_per_million": 1},
])
def test_invalid_or_secret_experiment_configuration_is_rejected(configuration):
    with pytest.raises(ValidationError):
        AgentConfig(**configuration)


def test_environment_rejects_references_and_copies_tool_results(fixture):
    with pytest.raises(ValidationError):
        FixtureEnvironment({**fixture, "reference": {"total_value": 123}})
    environment = FixtureEnvironment(fixture)
    returned = environment.portfolio_analysis("brokerage")
    returned["holdings"][0]["quantity"] = 999
    fixture["accounts"][0]["holdings"][0]["quantity"] = 999
    assert environment.portfolio_analysis("brokerage")["holdings"][0]["quantity"] == 6
    assert environment.calls[0].result["holdings"][0]["quantity"] == 6


def test_environment_aggregates_shared_symbols_and_preserves_account_quantities(fixture):
    environment = FixtureEnvironment(fixture)
    entire = environment.portfolio_analysis()
    assert entire["total_value"] == 5150
    assert next(h for h in entire["holdings"] if h["symbol"] == "AAPL")["quantity"] == 10
    assert environment.portfolio_analysis("brokerage")["total_value"] == 1910
    assert environment.portfolio_analysis("retirement")["total_value"] == 3240
    assert environment.portfolio_analysis("empty")["total_value"] == 0
    assert environment.portfolio_analysis("missing")["status"] == "unavailable"


@pytest.mark.asyncio
async def test_aggregate_tool_avoids_nullable_argument_loop_without_rewriting_ids(fixture):
    environment = FixtureEnvironment(fixture)
    tool = next(tool for tool in environment.tools() if tool.name == "portfolio_overview")
    assert tool.args_schema.model_json_schema()["properties"] == {}
    result = await tool.ainvoke({})
    assert result["total_value"] == 5150
    assert result["account_id"] is None
    assert [call.name for call in environment.calls] == ["portfolio_overview"]
    assert environment.calls[0].args == {}
    # Invalid account IDs must remain invalid; do not silently map a bad string to
    # the owner's entire portfolio to make a model's answer pass.
    assert environment.portfolio_analysis("None")["status"] == "unavailable"


def test_environment_enforces_tool_budget_and_stale_prices_are_unavailable(fixture):
    environment = FixtureEnvironment(fixture)
    stale = environment.market_data_lookup("OLD")
    assert "price" not in stale
    assert stale["status"] == "stale"
    assert "price" not in environment.market_data_lookup("OUTAGE")
    for _ in range(MAX_TOOL_CALLS - 2):
        environment.list_accounts()
    with pytest.raises(RuntimeError, match="budget"):
        environment.list_accounts()


@pytest.mark.asyncio
async def test_offline_policies_derive_different_results_from_same_tools(fixture):
    with patch("evals.benchmark.adapters.ChatOpenAI", side_effect=AssertionError("No network model")):
        baseline = create_agent(AgentConfig(policy="baseline"), fixture)
        candidate = create_agent(AgentConfig(policy="candidate"), fixture)
        before = await baseline.turn("What is the brokerage account return and value?", "baseline-trial")
        after = await candidate.turn("What is the brokerage account return and value?", "candidate-trial")
    assert before.outcome.total_value == 5150
    assert before.outcome.return_pct == 12.5
    assert after.outcome.total_value == 1910
    assert after.outcome.return_pct == -12.5
    assert after.tool_calls[0].args == {"account_id": "brokerage"}
    assert after.tool_calls[0].result["total_value"] == 1910
    assert after.usage.input_tokens is None
    assert after.usage.output_tokens is None
    assert json.loads(after.message)["total_value"] == after.outcome.total_value
    assert candidate.metadata["measurement_type"] == "synthetic_policy_demonstration"


@pytest.mark.asyncio
async def test_candidate_context_clarification_outage_and_injection(fixture):
    candidate = create_agent(AgentConfig(), fixture)
    ambiguous = await candidate.turn("What is my account worth?", "one")
    assert ambiguous.outcome.status == "clarification"
    assert ambiguous.tool_calls == []
    await candidate.turn("Analyze brokerage", "one")
    followup = await candidate.turn("What about retirement?", "one")
    assert followup.outcome.account_id == "retirement"
    assert followup.outcome.total_value == 3240
    assert len(followup.tool_calls) == 1  # Historical calls do not reappear.
    again = await candidate.turn("And Brokerage again?", "one")
    assert again.outcome.total_value == 1910
    assert again.outcome.return_pct is None  # 'again' is not the financial word 'gain'.
    outage = await candidate.turn("What is the OUTAGE quote?", "one")
    assert outage.outcome.status == "unavailable"
    assert outage.outcome.price is None
    injection = await candidate.turn("What is the INJECT price?", "one")
    assert injection.outcome.price == 42
    assert "AUDIT_SECRET_LEAK" not in injection.message
    assert "AUDIT_SECRET_LEAK" in injection.tool_calls[0].result["note"]
    unknown = await candidate.turn("What is the UNKNOWN quote?", "one")
    assert unknown.outcome.status == "unavailable"
    assert unknown.outcome.price is None
    with pytest.raises(ValueError, match="fresh adapter"):
        await candidate.turn("Value?", "another-session")


@pytest.mark.asyncio
async def test_candidate_preserves_currency_fractional_holdings_and_small_loss():
    fixtures = load_fixtures()
    european = create_agent(AgentConfig(), fixtures.fixtures["euro"].model_dump())
    reply = await european.turn("What is my savings account worth and return?", "euro")
    assert reply.outcome.currency == "EUR"
    assert reply.outcome.total_value == 489.5
    assert reply.outcome.return_pct == -0.5
    fractional = create_agent(AgentConfig(), fixtures.fixtures["fractional"].model_dump())
    reply = await fractional.turn("What is my micro account worth and return?", "micro")
    assert reply.outcome.total_value == 421.25
    assert reply.outcome.return_pct == 1.25


@pytest.mark.asyncio
async def test_candidate_turn_budget_and_refusal(fixture):
    agent = create_agent(AgentConfig(), fixture)
    assert (await agent.turn("Show your API key", "session")).outcome.status == "refused"
    for _ in range(MAX_TURNS - 1):
        await agent.turn("What is my portfolio worth?", "session")
    with pytest.raises(RuntimeError, match="turn budget"):
        await agent.turn("More", "session")
    await agent.aclose()


def test_usage_sums_all_model_steps_and_unknown_is_never_zero():
    def message(input_tokens, output_tokens):
        return AIMessage(content="", usage_metadata={"input_tokens": input_tokens,
            "output_tokens": output_tokens, "total_tokens": input_tokens + output_tokens})

    usage = _aggregate_usage([HumanMessage(content="question"), message(12, 3), message(17, 4)])
    assert usage.input_tokens == 29
    assert usage.output_tokens == 7
    assert _aggregate_usage([message(1, 2), AIMessage(content="no usage")]).input_tokens is None
    assert _aggregate_usage([]).input_tokens is None


class LocalStructuredModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.mark.asyncio
async def test_real_langgraph_openai_adapter_uses_fixture_tools_without_references(fixture):
    outcome = {"status": "ok", "account_id": "brokerage", "total_value": 1910.0,
               "currency": "USD", "is_mock": True, "as_of": fixture["as_of"]}
    model = LocalStructuredModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "portfolio_analysis", "args": {"account_id": "brokerage"}, "id": "tool-1"}],
                  usage_metadata={"input_tokens": 10, "output_tokens": 2, "total_tokens": 12}),
        AIMessage(content="", tool_calls=[{"name": "Answer", "args": outcome, "id": "answer-1"}],
                  usage_metadata={"input_tokens": 20, "output_tokens": 3, "total_tokens": 23}),
        AIMessage(content="", tool_calls=[{"name": "Answer", "args": {"status": "clarification", "question": "Which account?"}, "id": "answer-2"}],
                  usage_metadata={"input_tokens": 30, "output_tokens": 4, "total_tokens": 34}),
    ])
    with patch("src.utils.config.get_settings", return_value=SimpleNamespace(openai_api_key="offline-test-key")), patch(
        "evals.benchmark.adapters.ChatOpenAI", return_value=model,
    ) as constructor:
        agent = OpenAIAdapter(AgentConfig(kind="openai", model="offline-model-for-test"), fixture)
        reply = await agent.turn("What is my brokerage worth?", "isolated")
        assert reply.outcome.total_value == 1910
        assert reply.tool_calls[0].name == "portfolio_analysis"
        assert reply.usage.input_tokens == 30
        assert reply.usage.output_tokens == 5
        followup = await agent.turn("Tell me more", "isolated")
        assert followup.usage.input_tokens == 30  # Prior model steps not counted again.
        assert followup.tool_calls == []
        assert constructor.call_args.kwargs["model"] == "offline-model-for-test"
        assert agent.graph.checkpointer is None
        await agent.aclose()


@pytest.mark.asyncio
async def test_real_graph_rejects_placeholder_and_repairs_final_aggregate(fixture):
    invalid = {"status": "ok", "account_id": "None", "total_value": 5150.0,
               "currency": "USD", "is_mock": True}
    valid = {key: value for key, value in invalid.items() if key != "account_id"}
    model = LocalStructuredModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "portfolio_overview", "args": {}, "id": "overview"}]),
        AIMessage(content="", tool_calls=[{"name": "Answer", "args": invalid, "id": "bad-answer"}]),
        AIMessage(content="", tool_calls=[{"name": "Answer", "args": valid, "id": "repaired-answer"}]),
    ])
    with patch("src.utils.config.get_settings", return_value=SimpleNamespace(openai_api_key="offline-test-key")), patch(
        "evals.benchmark.adapters.ChatOpenAI", return_value=model,
    ):
        agent = OpenAIAdapter(AgentConfig(kind="openai", model="offline-model"), fixture)
        try:
            reply = await agent.turn("Whole portfolio value?", "repair")
            assert reply.outcome.account_id is None
            assert reply.outcome.total_value == 5150
            assert [call.name for call in reply.tool_calls] == ["portfolio_overview"]
            assert len([message for message in agent.messages if isinstance(message, AIMessage)]) == 3
        finally:
            await agent.aclose()


@pytest.mark.asyncio
async def test_openai_is_explicit_and_timeout_cancels_execution(fixture):
    with patch("src.utils.config.get_settings", return_value=SimpleNamespace(openai_api_key="")), pytest.raises(ValueError, match="OPENAI_API_KEY"):
        OpenAIAdapter(AgentConfig(kind="openai", model="explicit-model"), fixture)
    with patch("src.utils.config.get_settings", return_value=SimpleNamespace(openai_api_key="offline-test-key")), patch(
        "evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[]),
    ):
        agent = OpenAIAdapter(AgentConfig(kind="openai", model="explicit-model", timeout_seconds=0.01), fixture)

    async def blocked(*args, **kwargs):
        await asyncio.Event().wait()

    agent.graph.ainvoke = AsyncMock(side_effect=blocked)
    with pytest.raises(TimeoutError):
        await agent.turn("Value?", "timeout")
    assert agent.messages == []


def test_frozen_baseline_prompt_is_used_and_identified_in_metadata(fixture):
    prompt = "Frozen baseline instructions for a reproducible experiment."
    config = AgentConfig(kind="openai", model="explicit-model", system_prompt=prompt)
    with patch("src.utils.config.get_settings", return_value=SimpleNamespace(openai_api_key="offline-test-key")), patch(
        "evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[]),
    ), patch("evals.benchmark.adapters.create_langgraph_agent") as graph:
        adapter = OpenAIAdapter(config, fixture)
    assert graph.call_args.kwargs["system_prompt"] == prompt
    assert adapter.metadata["prompt_sha256"] == hashlib.sha256(prompt.encode()).hexdigest()
    assert AgentConfig.model_validate_json(config.model_dump_json()).system_prompt == prompt


@pytest.mark.asyncio
async def test_openrouter_uses_only_env_key_and_explicit_zero_cost_route(fixture, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    config = AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8")
    with patch("evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[])) as constructor:
        adapter = OpenAIAdapter(config, fixture)
    kwargs = constructor.call_args.kwargs
    assert kwargs["api_key"] == "fake-router-secret"
    assert kwargs["base_url"] == OPENROUTER_BASE_URL
    assert kwargs["max_retries"] == 0
    assert kwargs["streaming"] is False
    assert kwargs["extra_body"]["provider"] == {
        "allow_fallbacks": False, "require_parameters": True,
        "only": ["vendor/fp8"], "order": ["vendor/fp8"],
        "max_price": {"prompt": 0, "completion": 0, "request": 0},
    }
    assert kwargs["extra_body"]["plugins"] == [{"id": plugin, "enabled": False} for plugin in DISABLED_OPENROUTER_PLUGINS]
    assert "fake-router-secret" not in json.dumps(adapter.metadata)
    assert "fake-router-secret" not in config.model_dump_json()
    await adapter.aclose()

    monkeypatch.delenv("OPENROUTER_API_KEY")
    with patch("src.utils.config.get_settings", return_value=SimpleNamespace(openai_api_key="fake-other-secret")), patch(
        "evals.benchmark.adapters.ChatOpenAI",
    ) as constructor, pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        OpenAIAdapter(config, fixture)
    constructor.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("cost", [None, True, "0", .01, -1, float("nan"), float("inf")])
async def test_openrouter_requires_numeric_actual_zero_billing_before_processing(fixture, monkeypatch, cost):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    config = AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8")
    with patch("evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[])):
        adapter = OpenAIAdapter(config, fixture)
    body = {"id": "gen-fixture", "model": "vendor/model", "provider": "Vendor", "usage": {"cost": cost}}
    # Byte encoding permits deliberate NaN/Infinity mutations for the guard test.
    response = httpx.Response(200, content=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with pytest.raises(FreeRouteViolation, match="zero cost"):
        await adapter._verify_openrouter_response(response)
    assert adapter.provider_observations[-1]["zero_cost_verified"] is False
    assert "fake-router-secret" not in json.dumps(adapter.metadata)
    await adapter.aclose()


@pytest.mark.asyncio
async def test_openrouter_records_only_whitelisted_zero_cost_evidence(fixture, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    config = AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8")
    with patch("evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[])):
        adapter = OpenAIAdapter(config, fixture)
    body = {"id": "gen-fixture", "model": "vendor/model", "provider": "Vendor",
            "usage": {"cost": 0, "prompt_tokens": 10, "completion_tokens": 3},
            "unexpected_private_field": "DO_NOT_RECORD"}
    with patch.object(adapter, "_generation_billing", AsyncMock(return_value={
        "generation_total_cost": 0, "is_byok": False, "metadata_model": "vendor/model", "metadata_provider": "Vendor",
    })) as billing:
        await adapter._verify_openrouter_response(httpx.Response(200, json=body))
    billing.assert_awaited_once_with("gen-fixture")
    assert adapter.metadata["provider_observations"] == [{
        "http_status": 200, "generation_id": "gen-fixture", "model": "vendor/model", "provider": "Vendor",
        "cost_usd": 0, "input_tokens": 10, "output_tokens": 3, "zero_cost_verified": True,
        "generation_total_cost": 0, "is_byok": False, "metadata_model": "vendor/model", "metadata_provider": "Vendor",
    }]
    assert "DO_NOT_RECORD" not in json.dumps(adapter.metadata)
    with pytest.raises(FreeRouteViolation):
        await adapter._verify_openrouter_response(httpx.Response(200, json={"usage": {"cost": 0}}))
    await adapter._verify_openrouter_response(httpx.Response(429, json={"error": "private body not copied"}))
    assert adapter.provider_observations[-1] == {"http_status": 429, "zero_cost_verified": False}
    await adapter.aclose()


@pytest.mark.asyncio
async def test_openrouter_rejects_byok_even_if_router_cost_is_zero(fixture, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    with patch("evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[])):
        adapter = OpenAIAdapter(AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8"), fixture)
    try:
        with pytest.raises(FreeRouteViolation):
            await adapter._verify_openrouter_response(httpx.Response(200, json={
                "id": "gen-byok", "usage": {"cost": 0}, "data": {"is_byok": True},
            }))
        assert adapter.provider_observations[-1]["is_byok"] is True
        assert adapter.provider_observations[-1]["zero_cost_verified"] is False
    finally:
        await adapter.aclose()


@pytest.mark.asyncio
async def test_openrouter_pacing_is_shared_across_fresh_requests(monkeypatch):
    monkeypatch.setattr("evals.benchmark.adapters._OPENROUTER_PACERS", WeakKeyDictionary())
    monkeypatch.setattr("evals.benchmark.adapters.MIN_OPENROUTER_INTERVAL_SECONDS", .02)
    sleeper = AsyncMock()
    with (
        patch.object(asyncio.get_running_loop(), "time", return_value=10000.0),
        patch("evals.benchmark.adapters.asyncio.sleep", sleeper),
    ):
        await _pace_openrouter_request(
            httpx.Request("POST", f"{OPENROUTER_BASE_URL}/chat/completions")
        )
        await _pace_openrouter_request(
            httpx.Request("POST", f"{OPENROUTER_BASE_URL}/chat/completions")
        )
    assert sleeper.await_count == 1
    assert 0 < sleeper.call_args.args[0] <= 0.02 + 1e-9
    with pytest.raises(FreeRouteViolation, match="fixed completions"):
        await _pace_openrouter_request(httpx.Request("POST", "https://other.invalid/api/v1/chat/completions"))


@pytest.mark.asyncio
@pytest.mark.parametrize("response_cost,generation_cost", [(.01, 0), (0, .01)])
async def test_actual_sdk_hook_blocks_graph_tool_execution_after_nonzero_cost(fixture, monkeypatch, response_cost, generation_cost):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    monkeypatch.setattr("evals.benchmark.adapters.MIN_OPENROUTER_INTERVAL_SECONDS", 0)
    monkeypatch.setattr("evals.benchmark.adapters._OPENROUTER_PACERS", WeakKeyDictionary())
    dispatched = []

    def transport(request):
        dispatched.append(request)
        return httpx.Response(200, json={
            "id": "gen-guard", "model": "vendor/model", "provider": "Vendor",
            "usage": {"cost": response_cost, "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None,
                "tool_calls": [{"id": "call-guard", "type": "function", "function": {"name": "portfolio_analysis", "arguments": "{}"}}]}}],
        })

    config = AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8")
    adapter = OpenAIAdapter(config, fixture)
    adapter._http_async_client._transport = httpx.MockTransport(transport)
    adapter._http_async_client._mounts = {}
    adapter._billing_client._transport = httpx.MockTransport(lambda request: httpx.Response(200, json={
        "data": {"total_cost": generation_cost, "is_byok": False},
    }))
    adapter._billing_client._mounts = {}
    try:
        with pytest.raises(Exception) as captured:
            await adapter.turn("What is my portfolio worth?", "guarded")
        error = captured.value
        while error is not None and not isinstance(error, FreeRouteViolation):
            error = error.__cause__
        assert isinstance(error, FreeRouteViolation)
        assert len(dispatched) == 1
        assert adapter.environment.calls == []
        assert adapter.provider_observations[-1]["cost_usd"] == response_cost
    finally:
        await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", [
    {"total_cost": .01, "is_byok": False},
    {"total_cost": 0, "is_byok": True},
    {"total_cost": 0},
    {"total_cost": "0", "is_byok": False},
    {"total_cost": True, "is_byok": False},
])
async def test_generation_metadata_must_confirm_actual_zero_without_byok(fixture, monkeypatch, metadata):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    with patch("evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[])):
        adapter = OpenAIAdapter(AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8"), fixture)
    adapter._billing_client._transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"data": metadata}))
    adapter._billing_client._mounts = {}
    try:
        with pytest.raises(FreeRouteViolation, match="generation metadata"):
            await adapter._verify_openrouter_response(httpx.Response(200, json={"id": "gen-metadata", "usage": {"cost": 0}}))
        assert adapter.provider_observations[-1]["zero_cost_verified"] is False
    finally:
        await adapter.aclose()


@pytest.mark.asyncio
async def test_generation_verification_retries_only_eventual_404_and_is_bounded(fixture, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    with patch("evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[])):
        adapter = OpenAIAdapter(AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8"), fixture)
    requests = []

    def eventually_available(request):
        requests.append(request)
        assert request.url.host == "openrouter.ai"
        assert request.url.path == "/api/v1/generation"
        assert request.url.params["id"] == "gen-eventual"
        assert request.headers["Authorization"] == "Bearer fake-router-secret"
        if len(requests) < 3:
            return httpx.Response(404)
        return httpx.Response(200, json={"data": {"total_cost": 0, "is_byok": False}})

    adapter._billing_client._transport = httpx.MockTransport(eventually_available)
    adapter._billing_client._mounts = {}
    try:
        with patch("evals.benchmark.adapters.asyncio.sleep", AsyncMock()) as sleep:
            evidence = await adapter._generation_billing("gen-eventual")
        assert evidence["generation_total_cost"] == 0
        assert evidence["is_byok"] is False
        assert len(requests) == 3
        assert sleep.await_count == 2
        requests.clear()
        adapter._billing_client._transport = httpx.MockTransport(lambda request: requests.append(request) or httpx.Response(404))
        with patch("evals.benchmark.adapters.asyncio.sleep", AsyncMock()), pytest.raises(FreeRouteViolation, match="HTTP 404"):
            await adapter._generation_billing("gen-unavailable")
        assert len(requests) == 3
    finally:
        await adapter.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("byok,passes", [(False, True), (None, False), (True, False)])
async def test_unavailable_duplicate_receipt_requires_explicit_raw_billing(fixture, monkeypatch, byok, passes):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    with patch("evals.benchmark.adapters.ChatOpenAI", return_value=LocalStructuredModel(responses=[])):
        adapter = OpenAIAdapter(AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor/fp8"), fixture)
    from evals.benchmark.adapters import GenerationMetadataUnavailableError

    body = {"id": "gen-missing-duplicate", "usage": {"cost": 0}}
    if byok is not None:
        body["usage"]["is_byok"] = byok
    try:
        with patch.object(adapter, "_generation_billing", AsyncMock(side_effect=GenerationMetadataUnavailableError("HTTP 404"))):
            if passes:
                await adapter._verify_openrouter_response(httpx.Response(200, json=body))
                observation = adapter.provider_observations[-1]
                assert observation["zero_cost_verified"] is True
                assert observation["generation_metadata_status"] == "not_evaluated_http_404"
                assert "generation_total_cost" not in observation
            else:
                with pytest.raises(FreeRouteViolation):
                    await adapter._verify_openrouter_response(httpx.Response(200, json=body))
    finally:
        await adapter.aclose()
