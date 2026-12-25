"""The anonymous runner must stay free, isolated and paired across revisions."""

import json

import httpx
import pytest

from evals import cloud_compare as cloud


def test_complete_balanced_plan():
    tasks = json.loads(cloud.STUDY.read_bytes())
    runs = list(cloud.plan(tasks, 3))
    assert len(runs) == len(set((n, side, task["id"]) for n, side, task in runs)) == 240
    for first, second in zip(runs[::2], runs[1::2], strict=True):
        assert first[0] == second[0] and first[2] == second[2]
        assert {first[1], second[1]} == {"before", "after"}
    assert sum(side == "before" for _, side, _ in runs[::2]) == 60


def fake_request():
    return httpx.Request(
        "POST",
        "http://local.invalid/v1/chat/completions",
        headers={"authorization": "Bearer NOT_FOR_EXPORT"},
        json={
            "messages": [{"role": "user", "content": "Synthetic amount?"}],
            "tools": [],
            "model": "wrong-model",
            "reference": "NOT_FOR_EXPORT",
        },
    )


async def test_no_owner_headers_no_reference_and_no_paid_fallback():
    sent = []

    async def complete(request):
        assert str(request.url) == cloud.ENDPOINT
        assert "authorization" not in request.headers
        assert "NOT_FOR_EXPORT" not in request.content.decode()
        assert json.loads(request.content)["model"] == cloud.MODEL
        sent.append(request)
        return httpx.Response(
            200,
            json={
                "model": cloud.MODEL,
                "choices": [{"message": {"content": "Check complete."}}],
                "usage": {"completion_tokens": 3, "prompt_tokens": 9, "total_tokens": 12},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(complete)) as client:
        engine = cloud.FreeChat(client)
        with pytest.raises(ValueError, match="Only chat"):
            await engine(httpx.Request("POST", "https://elsewhere.invalid"))
        for _ in range(5):
            await engine(fake_request())
        with pytest.raises(ValueError, match="loop"):
            await engine(fake_request())
        assert len(sent) == 5 and engine.calls[0]["usage"]["total_tokens"] == 12


@pytest.mark.parametrize("status", [400, 401, 403, 429, 503])
async def test_provider_rejection_remains_an_error(status):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                status, headers={"x-should-retry": "false"}, json={"error": {"code": "unavailable"}}
            )
        )
    ) as client:
        engine = cloud.FreeChat(client)
        with pytest.raises(httpx.HTTPStatusError):
            await engine(fake_request())
        assert engine.calls[0]["requests"] == [status]
        assert "model" not in engine.calls[0]


async def test_model_identity_is_mandatory():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"model": "different", "choices": [{"message": {"content": "Answer"}}]}
            )
        )
    ) as client:
        engine = cloud.FreeChat(client)
        with pytest.raises(ValueError, match="Unexpected response model"):
            await engine(fake_request())
