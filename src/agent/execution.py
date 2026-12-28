"""Turn-local timings and minimized model context. No prompts in execution records."""

import json
import re
import time
from contextlib import contextmanager

from langchain.agents.middleware import wrap_model_call
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.agent.routing import active_plan
from src.utils.usage_tracker import MODEL_PRICING, calculate_cost


def _project(data, tool):
    if isinstance(data, list):
        return [_project(item, tool) for item in data]
    if not isinstance(data, dict):
        return data
    if "error" in data:
        return {"error": "Unavailable"}
    result = {}
    for k, v in data.items():
        if k in {
            "account_name",
            "notes",
            "note",
            "comment",
            "description",
            "account_id",
            "access_token",
            "id",
            "url",
            "message",
            "insights",
            "patterns",
            "recommendations",
            "transactions",
        }:
            continue
        if k == "name" and tool != "transaction_categorize":
            continue
        if k == "errors" and isinstance(v, dict):
            v = {s: "unavailable" for s in v if re.fullmatch(r"[\w.-]{1,24}", s)}
        result[k] = _project(v, tool)
    return result


def model_context(messages):
    """Omit old tool payloads and model metadata. Keep the full originals for verification."""
    last_user = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
    previous = [
        m
        for m in messages[:last_user]
        if isinstance(m, (HumanMessage, AIMessage))
        and m.content
        and not getattr(m, "tool_calls", None)
    ]
    result = []
    for m in previous[-12:] + messages[last_user:]:
        if isinstance(m, ToolMessage):
            try:
                payload = json.loads(m.content)
                if not isinstance(payload, dict):
                    raise ValueError
                payload = _project(payload, m.name)
            except (ValueError, TypeError):
                payload = {"error": "Unavailable"}
            result.append(
                ToolMessage(name=m.name, tool_call_id=m.tool_call_id, content=json.dumps(payload))
            )
        elif isinstance(m, AIMessage):
            result.append(AIMessage(content=m.content, tool_calls=m.tool_calls))
        else:
            result.append(m)
    return result


@wrap_model_call
async def minimize(request, handler):
    messages = model_context(request.messages)
    plan = active_plan.get()
    if plan and isinstance(messages[-1], HumanMessage):
        lookup = [tool for tool in request.tools if getattr(tool, "name", None) == plan.tool]
        if lookup:
            # On the first call only, offer the one relevant evidence source. The
            # native SDK can require it. Other providers may still answer in prose.
            return await handler(
                request.override(messages=messages, tools=lookup, tool_choice=plan.tool)
            )
    return await handler(request.override(messages=messages))


class Execution(AsyncCallbackHandler):
    """One recorder per graph invocation. Spans may overlap when tools run in parallel."""

    run_inline = True

    def __init__(self):
        self.start = time.perf_counter()
        self.pending = {}
        self.events = []

    def begin(self, key, kind, name):
        started = time.perf_counter()
        event = {"kind": kind, "name": name, "start_ms": round(1000 * (started - self.start), 2)}
        if kind == "tool":
            event["origin"] = "model"
        self.pending[key] = (started, event)
        self.events.append(event)

    def finish(self, key, status, **values):
        if key in self.pending:
            started, event = self.pending.pop(key)
            event.update(
                ms=round(1000 * (time.perf_counter() - started), 2), status=status, **values
            )

    @contextmanager
    def stage(self, kind, name):
        key = object()
        self.begin(key, kind, name)
        if kind == "tool":
            self.pending[key][1]["origin"] = "app"
        try:
            yield
        except BaseException:
            self.finish(key, "error")
            raise
        else:
            self.finish(key, "ok")

    async def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        self.begin(run_id, "model", "completion")

    async def on_llm_end(self, response, *, run_id, **kwargs):
        message = response.generations[0][0].message
        values = message.usage_metadata or {}
        reported = message.response_metadata.get("token_usage") or {}
        self.finish(
            run_id,
            "ok",
            input_tokens=values.get("input_tokens", reported.get("prompt_tokens")),
            output_tokens=values.get("output_tokens", reported.get("completion_tokens")),
        )

    async def on_llm_error(self, error, *, run_id, **kwargs):
        self.finish(run_id, "error")

    async def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        name = (serialized or {}).get("name", "lookup")
        self.begin(run_id, "tool", name if re.fullmatch("[a-z_]{1,64}", name) else "lookup")

    async def on_tool_end(self, output, *, run_id, **kwargs):
        self.finish(run_id, "error" if getattr(output, "status", None) == "error" else "ok")

    async def on_tool_error(self, error, *, run_id, **kwargs):
        self.finish(run_id, "error")

    def report(self, model, log, session_id, run_id):
        for key in list(self.pending):
            self.finish(key, "cancelled")
        calls = [event for event in self.events if event["kind"] == "model"]
        missing = 0
        inputs = outputs = 0
        for event in calls:
            a, b = event.get("input_tokens"), event.get("output_tokens")
            missing += int(a is None or b is None)
            inputs += a or 0
            outputs += b or 0
            log(
                input_tokens=a or 0,
                output_tokens=b or 0,
                model=model,
                session_id=session_id,
                query=None,
                run_id=run_id,
                metadata={"token_usage_missing": a is None or b is None, "status": event["status"]},
            )
        known = not missing and calls and model in MODEL_PRICING
        return {
            "events": self.events,
            "model_calls": len(calls),
            "missing_usage": missing,
            "input_tokens": inputs,
            "output_tokens": outputs,
            "estimated_usd": calculate_cost(inputs, outputs, model) if known else None,
            "elapsed_ms": round(1000 * (time.perf_counter() - self.start), 2),
        }

    def breakdown(self):
        return {
            label + "_time_ms": round(sum(e["ms"] for e in self.events if e["kind"] == kind), 2)
            for label, kind in [
                ("llm", "model"),
                ("tool", "tool"),
                ("verification", "verification"),
            ]
        }
