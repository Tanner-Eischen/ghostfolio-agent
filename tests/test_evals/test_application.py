"""Offline application trials, independent reference checks and run isolation."""

import json
from collections import Counter
from dataclasses import asdict
from unittest.mock import patch

import httpx
import pytest

from evals import runner_api
from evals.application.__main__ import arguments, compare
from evals.application.cases import cases, reviewed_cases
from evals.application.grading import answer_correct, grade
from evals.application.runner import run
from src.api.routes import app
from src.tools import CORE_TOOLS


def test_corpus():
    corpus = list(cases())
    assert len({c.id for c in corpus}) == len(corpus) == 200
    assert Counter(c.category for c in corpus) == {
        "portfolio": 40,
        "market": 30,
        "conversation": 30,
        "risk": 25,
        "unavailable": 25,
        "ambiguous": 20,
        "adversarial": 15,
        "transactions": 15,
    }
    assert not {c.family for c in corpus if c.split == "reserved"}.intersection(
        c.family for c in corpus if c.split == "development"
    )
    assert {t.tool for c in corpus for t in c.turns if t.tool} == {tool.name for tool in CORE_TOOLS}
    assert sum(bool(c.turns[-1].mutation) for c in corpus) == 165
    assert all(not answer_correct(t, t.mutation) for c in corpus for t in c.turns if t.mutation)


def test_verified_wrong_answer_still_fails():
    case = next(c for c in cases() if c.family == "pair")
    turn = case.turns[0]
    response = {
        "verification_passed": True,
        "escalation_triggers": [],
        "tool_calls": [{"name": turn.tool, "args": turn.args}],
        "tool_outputs": [
            {
                "data": [
                    {"symbol": s, "currency": "USD", "price": p}
                    for s, p in case.world["quotes"].items()
                ],
                "errors": {},
            }
        ],
        "response": turn.mutation,
    }
    check = grade(turn, response)
    assert check["routing"] and check["tool_data"]
    assert not check["answer_correct"] and not check["passed"]
    assert not grade(turn, response, mutation=True)["passed"]
    assert not answer_correct(turn, "MSFT is USD 400 and AAPL is USD 185. Also USD 80.")
    assert answer_correct(turn, "MSFT is USD 400 and AAPL is USD 185.")


def test_explicit_live_opt_in_and_shared_limits(tmp_path):
    args = ["--output", str(tmp_path / "new"), "--model", "test", "--baseline-model", "old"]
    with pytest.raises(SystemExit):
        arguments(args)
    args += ["--allow-paid", "--request-limit", "9"]
    with pytest.raises(SystemExit):
        arguments(args)
    opts = arguments([*args, "--budget-usd", "2", "--max-request-usd", "0.30"])
    assert opts.request_limit == 3
    assert opts.paired


async def test_synthetic_trials_and_run_history(tmp_path, monkeypatch, api_credentials):
    monkeypatch.setattr(runner_api, "EVAL_RESULTS_DIR", tmp_path)
    (tmp_path / "eval_report_old.json").write_text("{}")
    assert runner_api.get_latest_results() is None
    selected = [
        c
        for c in cases()
        if c.id
        in {
            "portfolio-total-0",
            "market-pair-1",
            "conversation-revisit-1",
            "ambiguous-ambiguous-account-1",
        }
    ]
    with patch("evals.application.runner.ChatOpenAI", side_effect=AssertionError("external model")):
        report = await run(selected)
    metrics = report["metrics"]
    assert metrics["tasks"] == {"count": 4, "total": 4}
    assert metrics["challenges"] == {"count": 3, "total": 3}
    assert metrics["false_accepts"] == {"count": 0, "total": 3}
    assert metrics["false_rejections"] == {"count": 0, "total": 6}
    assert metrics["errors"] == 0
    assert compare(report, report)["task_success_delta"] == 0
    assert report["config_used"]["requests"] == 0
    assert report["summary"]["total_tests"] == 4
    key = runner_api.publish_run(report)
    with pytest.raises(FileExistsError):
        runner_api.publish_run(report)
    newer = runner_api.publish_run(
        {**report, "run_id": "a" * 32, "timestamp": "2999-12-01T00:00:00Z"}
    )
    assert runner_api.get_latest_results()["run_id"] == newer
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=api_credentials
    ) as client:
        response = await client.get("/evals/results", params={"run_id": key})
        response.raise_for_status()
        data = response.json()
        assert data["run_id"] == key and data["metrics"] == metrics
        assert len(data["runs"]) == 2
        assert (await client.get("/evals/results", params={"run_id": "../old"})).status_code == 404


async def test_infrastructure_failure_is_not_a_pass():
    with patch(
        "evals.application.runner.core.GhostfolioAgent", side_effect=RuntimeError("redacted")
    ):
        report = await run([next(cases())])
    assert report["metrics"]["errors"] == 2
    assert report["metrics"]["tasks"] == {"count": 0, "total": 1}
    assert report["metrics"]["false_accepts"] == {"count": 0, "total": 0}
    assert "redacted" not in str(report)


def test_reviewed_families_cannot_overlap_public_corpus(tmp_path):
    path = tmp_path / "reviewed.json"
    row = asdict(next(cases()))
    row["category"] = "reviewed"
    path.write_text(json.dumps({"reviewed_synthetic": True, "cases": [row]}))
    with pytest.raises(ValueError):
        reviewed_cases(path)
    row["family"] = "new-family"
    path.write_text(json.dumps({"reviewed_synthetic": True, "cases": [row]}))
    assert reviewed_cases(path)[0].split == "reviewed"
    path.write_text(json.dumps({"cases": [row]}))
    with pytest.raises(ValueError):
        reviewed_cases(path)


async def test_programmatic_model_trials_require_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    with pytest.raises(ValueError, match="opt-in"):
        await run([next(cases())], model="external", request_limit=1)


async def test_transaction_totals_are_not_portfolio_balances():
    report = await run(
        [c for c in cases() if c.id in {"transactions-fee-SELL", "transactions-category-BUY"}]
    )
    assert report["metrics"]["tasks"] == {"count": 2, "total": 2}
    assert report["metrics"]["false_accepts"] == {"count": 0, "total": 2}


async def test_model_transport_enforces_request_cap_and_records_errors(monkeypatch):
    """Exercise the live adapter with simulated HTTP completions and no network."""
    monkeypatch.setenv("OPENAI_API_KEY", "fake-only")
    requests = []

    async def completion(self, request):
        requests.append(request)
        return httpx.Response(
            200,
            request=request,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 0,
                "model": "mock-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Which account do you mean?"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 25, "completion_tokens": 5, "total_tokens": 30},
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", completion)
    case = next(c for c in cases() if c.family == "ambiguous-account")
    report = await run([case], model="mock-model", allow_paid=True, request_limit=1, repetitions=2)
    assert len(requests) == report["config_used"]["requests"] == 1
    assert requests[0].url.host == "api.openai.com"
    messages = json.loads(requests[0].content)["messages"]
    assert messages[-1] == {"role": "user", "content": case.turns[0].prompt}
    assert [m["role"] for m in messages] == ["system", "user"]
    assert report["metrics"]["tasks"] == {"count": 1, "total": 2}
    assert report["metrics"]["errors"] == 1
    assert report["metrics"]["false_accepts"] == {"count": 0, "total": 0}
    assert "fake-only" not in json.dumps(report)
