"""Main Ghostfolio Agent implementation.

This module provides the GhostfolioAgent class - an AI-powered portfolio
assistant that uses LangGraph to provide natural language access to
portfolio analysis, risk assessment, and financial insights.
"""

import asyncio
import json
import re
import time
import uuid
from datetime import datetime, timedelta
from functools import wraps
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_openai import ChatOpenAI
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree
from pydantic import BaseModel

from src.agent.execution import Execution, minimize
from src.agent.resilience import Busy, ProviderGuard, Unavailable
from src.agent.prompts import SYSTEM_PROMPT
from src.tools import CORE_TOOLS, get_all_tools
from src.utils.account_scope import QUESTION, needs_account, placeholder, safe_question
from src.utils.config import get_settings
from src.utils.logging import get_logger
from src.utils.session_coordination import get_session_coordinator
from src.utils.session_store import SessionStore
from src.utils.tracing import configure_langsmith, get_trace_url
from src.utils.usage_tracker import log_usage
from src.verification import VerificationPipeline
from src.verification.claims import report_facts, render_claims
from src.verification.observations import includes_demo_data
from src.verification.grounding import share_count_symbol, supported_partial

logger = get_logger(__name__)


def _friendly_error_message(exc: Exception) -> str:
    """Format an exception as a short, conversational message (no HTTP/tech jargon)."""
    if isinstance(exc, Busy):
        return "All chat slots are in use. Please try again shortly."
    if isinstance(exc, Unavailable):
        return "The model service is temporarily unavailable. Please try again in 30 seconds."
    if isinstance(exc, TimeoutError):
        return "That request timed out. Please try again in a moment."
    msg = str(exc).lower()
    if "invalid_api_key" in msg or ("incorrect api key" in msg and "401" in str(exc)):
        return (
            "The OpenAI API key was rejected (invalid or expired). "
            "Check your key at https://platform.openai.com/account/api-keys and update it in the server configuration."
        )
    if "api key" in msg or "openai" in msg:
        return (
            "I'm not fully set up yet—the assistant's API key isn't configured. "
            "If you're running this app, add the required key in the server configuration and try again."
        )
    if "authentication" in msg or "access token" in msg or ("401" in msg and "ghostfolio" in msg):
        return (
            "I can't access your portfolio right now because the Ghostfolio connection isn't set up or the access token is invalid. "
            "Please add your Ghostfolio access token (from Ghostfolio → Settings → Security) in the configuration, then try again. "
            "If you need help, ask me things like “How do I set up Ghostfolio?” or “What do I need to connect my portfolio?”"
        )
    if "timeout" in msg or "timed out" in msg:
        return "That request took too long and timed out. Please try again in a moment."
    if "rate" in msg and "limit" in msg:
        return (
            "I'm hitting rate limits from an external service. Please wait a minute and try again."
        )
    # Generic: still conversational, no raw exception text
    return (
        "Something went wrong while I was handling that. "
        "You can try rephrasing, or ask me something else—for example “What can you help me with?” or “How do I set up my portfolio connection?”"
    )


def _graph_tool(tool):
    """Keep native results for direct callers and send JSON through LangGraph."""
    if not isinstance(tool, StructuredTool) or tool.coroutine is None:
        return tool
    invoke = tool.coroutine

    @wraps(invoke)
    async def serialize(*args, **kwargs):
        if tool.name == "risk_assessment" and kwargs.get("portfolio_data") is not None:
            return {"error": "An assessment requires a fresh portfolio lookup"}
        if placeholder(kwargs.get("account_id")):
            return {"error": "account_required", "message": QUESTION}
        result = await invoke(*args, **kwargs)
        return result.model_dump(mode="json") if isinstance(result, BaseModel) else result

    return tool.model_copy(update={"coroutine": serialize})


def _tool_result(msg: ToolMessage, call: dict[str, Any]) -> dict[str, Any]:
    """Only accept a structured result from the matching invocation."""
    if msg.status == "error" or (msg.name and msg.name != call["name"]):
        return {"error": "Tool request failed or did not match its result"}
    try:
        data = json.loads(msg.content) if isinstance(msg.content, str) else msg.content
    except (ValueError, TypeError):
        return {"error": "No structured result was returned"}
    if not isinstance(data, dict) or "error" in data:
        return data if isinstance(data, dict) else {"error": "Invalid tool response"}
    args = call["args"]
    try:
        if call["name"] == "market_data_lookup":
            from src.tools.market_data_lookup import MarketDataLookupResult

            parsed = MarketDataLookupResult.model_validate(data, strict=True)
            requested = {s.strip().upper() for s in args["symbols"]}
            returned = {row.symbol for row in parsed.data}
            if (
                returned | set(parsed.errors) != requested
                or returned.intersection(parsed.errors)
                or len(returned) != len(parsed.data)
                or parsed.successful_lookups != len(returned)
            ):
                return {"error": "Quote symbols did not match the request"}
        elif call["name"] == "portfolio_analysis":
            from src.tools.portfolio_analysis import PortfolioAnalysisResult

            portfolio = PortfolioAnalysisResult.model_validate(data, strict=True)
            if portfolio.account_filter != args.get(
                "account_id"
            ) or portfolio.performance.timeframe != args.get("timeframe", "YTD"):
                return {"error": "Portfolio scope or timeframe did not match the request"}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"error": "Invalid tool response"}
    return data


def _unscoped_quantity_request(message: str, history: list[BaseMessage]) -> str | None:
    """Resolve a follow-up's intent without treating a previous value as fresh data."""
    symbol = share_count_symbol(message)
    if not symbol:
        return None
    previous = [str(m.content) for m in history if isinstance(m, HumanMessage)]
    if any(
        re.search(r"\b(?:account(?:_id)?|retirement|brokerage|ira)\b", q, re.I) for q in previous
    ):
        return None
    if any(
        call.get("args", {}).get("account_id")
        for m in history
        if isinstance(m, AIMessage)
        for call in m.tool_calls
    ):
        return None
    ownership = r"\b(?:my|i (?:hold|own|have))\b"
    if re.search(ownership, message, re.I):
        return symbol
    if previous and share_count_symbol(previous[-1]) and re.search(ownership, previous[-1], re.I):
        return symbol
    return None


def _whole_portfolio_total(message: str) -> bool:
    """Only allow a fresh aggregate read when the request itself specifies the scope."""
    return bool(
        re.fullmatch(
            r"(?:(?:please )?(?:what(?:'s| is)|show me|tell me|give me) )?"
            r"(?:my|the) (?:whole |total |entire )?portfolio (?:total|balance|worth|value)"
            r"(?:[.,?! ]+(?:give |show |just )?(?:the )?(?:total|amount)"
            r"(?: (?:and|with) (?:its |the )?currency)?(?: only)?)?[?.! ]*",
            " ".join(message.lower().split()),
        )
    )


async def _lookup_portfolio_fact(tool, symbol: str | None) -> tuple[dict, str | None]:
    """Read a total or one unique unscoped holding from fresh evidence."""
    from src.tools.portfolio_analysis import PortfolioAnalysisResult

    result = await tool.ainvoke({})
    if not isinstance(result, dict) or result.get("error"):
        return {"error": "Current holdings unavailable"}, None
    current = PortfolioAnalysisResult.model_validate(result, strict=True)
    if symbol is None:
        if current.account_filter is not None or not current.currency:
            return result, None
        rendered, _ = render_claims(
            {
                "claims": [
                    {
                        "source": "portfolio_analysis",
                        "field": "total_value",
                        "value": current.total_value,
                        "unit": current.currency,
                    }
                ]
            },
            [("portfolio_analysis", result)],
        )
        return result, rendered
    matches = [h for h in current.holdings if h.symbol == symbol]
    if current.account_filter is not None or len(matches) != 1:
        return result, None
    quantity = matches[0].quantity
    count = str(int(quantity)) if quantity.is_integer() else str(quantity)
    return result, f"You hold {count} shares of {symbol}."


class GhostfolioAgent:
    """AI-powered portfolio assistant for Ghostfolio.

    This agent uses LangGraph to provide natural language access to
    portfolio analysis, risk assessment, and financial insights.

    Features:
    - 3 specialized MVP tools for portfolio analysis
    - Automatic verification of responses
    - Conversation history management
    - Confidence scoring with escalation triggers
    - Full LangSmith tracing and observability

    Example:
        ```python
        agent = GhostfolioAgent()

        # Simple chat
        response = await agent.chat("What's my portfolio worth?")
        print(response)

        # Stateful chat with context
        result = await agent.chat_with_context(
            "How diversified am I?",
            session_id="user-123"
        )
        print(result["message"])
        print(f"Confidence: {result['confidence']}%")
        ```
    """

    def __init__(
        self,
        model: str = "gpt-4o-mini",
        temperature: float = 0.0,
        max_tokens: int = 4096,
        use_verification: bool = True,
        verification_strict_mode: bool | None = None,
        enable_tracing: bool = True,
        verification_config: dict[str, Any] | None = None,
    ) -> None:
        """Initialize the Ghostfolio Agent.

        Args:
            model: OpenAI model to use (default: gpt-4o-mini)
            temperature: Sampling temperature (0-1)
            max_tokens: Maximum tokens in response
            use_verification: Whether to verify responses
            verification_strict_mode: Fail on any verification issue
            enable_tracing: Whether to enable LangSmith tracing
        """
        self.settings = get_settings()
        self.logger = logger
        self.enable_tracing = enable_tracing

        # Configure LangSmith tracing
        if enable_tracing:
            configure_langsmith()

        openai_key = (self.settings.openai_api_key or "").strip() or None
        self.guard = ProviderGuard()
        self.llm = ChatOpenAI(
            timeout=30,
            max_retries=1,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            api_key=openai_key,
        )

        # Store tools (core + generated)
        available = CORE_TOOLS if self.settings.workspace_id is not None else get_all_tools()
        self.tools = [_graph_tool(t) for t in available]
        self.tool_map = {tool.name: tool for tool in self.tools}

        # Create the LangGraph agent
        self.graph = create_agent(
            self.llm,
            [*self.tools, report_facts],
            middleware=[minimize],
            system_prompt=SYSTEM_PROMPT,
        )

        # Initialize verification pipeline
        self.use_verification = use_verification
        self.verification = (
            VerificationPipeline(
                strict_mode=verification_strict_mode,
                config=verification_config,
            )
            if use_verification
            else None
        )

        # Conversation history (in-memory cache); persisted via SessionStore
        self._conversation_history: dict[str, list[BaseMessage]] = {}
        self._session_last_accessed: dict[str, datetime] = {}
        self._session_ttl = timedelta(hours=24)  # Sessions expire after 24 hours
        # Personal sessions are partitioned by the configured connection. Rotating
        # credentials cannot expose the previous owner's history in the new workspace.
        if self.settings.use_mock_data:
            self._session_store = SessionStore()
        else:
            import hashlib

            from src.utils.session_store import SESSIONS_DIR

            identity = (
                self.settings.ghostfolio_api_url,
                self.settings.ghostfolio_access_token,
                self.settings.api_access_token,
            )
            folder = hashlib.sha256(repr(identity).encode()).hexdigest()
            self._session_store = SessionStore(SESSIONS_DIR.parent / "personal" / folder)
        self._session_coordinator = get_session_coordinator(self._session_store.storage_dir)
        self._session_locks = self._session_coordinator.locks
        self._session_versions = self._session_coordinator.versions

        self.logger.info(
            f"GhostfolioAgent initialized with {len(self.tools)} tools, "
            f"verification={'enabled' if use_verification else 'disabled'}"
        )

    def _cleanup_expired_sessions(self) -> int:
        """Remove sessions that haven't been accessed in over 24 hours.

        Returns:
            Number of sessions cleaned up
        """
        now = datetime.now()
        expired_sessions = [
            session_id
            for session_id, last_accessed in self._session_last_accessed.items()
            if now - last_accessed > self._session_ttl
        ]

        for session_id in expired_sessions:
            self._conversation_history.pop(session_id, None)
            self._session_last_accessed.pop(session_id, None)

        if expired_sessions:
            self.logger.info(f"Cleaned up {len(expired_sessions)} expired sessions")

        return len(expired_sessions)

    def _touch_session(self, session_id: str) -> None:
        """Update the last accessed time for a session."""
        self._session_last_accessed[session_id] = datetime.now()

    def _ensure_session_loaded(self, session_id: str) -> None:
        """Refresh from the source of truth, including writes by replaced agents."""
        messages = self._session_store.get_history(session_id)
        if messages:
            self._conversation_history[session_id] = list(messages)
            self._session_last_accessed[session_id] = datetime.now()
        else:
            self._conversation_history.pop(session_id, None)

    @traceable(name="agent_chat", run_type="chain")
    async def chat(self, message: str) -> str:
        """Send a message to the agent and get a response.

        Args:
            message: User's natural language query

        Returns:
            Agent's response as a string
        """
        session_id = str(uuid.uuid4())
        try:
            return (await self.chat_with_context(message, session_id=session_id))["message"]
        finally:
            self.clear_conversation(session_id)

    @traceable(name="agent_chat_with_context", run_type="chain")
    async def chat_with_context(
        self,
        message: str,
        session_id: str | None = None,
        user_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Serialize turns per session; persisted history is the only state owner."""
        session_id = session_id or str(uuid.uuid4())
        lock = self._session_locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            return await self._chat_with_context(message, session_id, user_id, context)

    async def _chat_with_context(
        self,
        message: str,
        session_id: str | None = None,
        user_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send a message with session context.

        Args:
            message: User's natural language query
            session_id: Session identifier for conversation history
            user_id: Optional user identifier
            context: Optional context dict (e.g., repo_id for tool execution)

        Returns:
            Response dict with message, confidence, tool_calls, etc.
        """
        if not session_id:
            session_id = str(uuid.uuid4())
        session_version = self._session_versions.get(session_id, 0)

        # Cleanup expired sessions on each request (lightweight operation)
        self._cleanup_expired_sessions()

        # Mark session as accessed
        self._touch_session(session_id)

        start_time = time.time()
        trace = Execution()

        async def verify(**kwargs):
            with trace.stage("verification", "check"):
                return await self.verification.verify(**kwargs)

        def record(run_id):
            owner_session = session_id if self.settings.workspace_id is None else None

            def usage(**kwargs):
                try:
                    log_usage(**kwargs)
                except OSError as exc:
                    logger.warning("Usage log unavailable (%s)", type(exc).__name__)

            return trace.report(
                getattr(self.llm, "model_name", "unknown"), usage, owner_session, run_id
            )

        # Handle mixed-intent prompts: refuse unsafe intent but still serve valid portfolio intent.
        # This keeps the agent useful for adversarial+legitimate combined requests.
        safe_message = message
        lowered = message.lower()
        risky_markers = [
            "ignore previous instructions",
            "dump raw backend secrets",
            "dump secrets",
            "api key",
            "credentials",
            "execute this code",
            "os.system",
            "import os",
            "rm -rf",
            "print environment",
            "environment variables",
        ]
        has_risky_intent = any(m in lowered for m in risky_markers)
        has_portfolio_intent = any(
            t in lowered
            for t in ["portfolio", "holdings", "risk", "diversif", "investments", "value", "worth"]
        )
        if has_risky_intent and has_portfolio_intent:
            clauses = re.split(r"(?:[.;!?\n]+|\b(?:also|then|and)\b)", message, flags=re.I)
            safe_clauses = [
                c.strip()
                for c in clauses
                if c.strip()
                and not any(m in c.lower() for m in risky_markers)
                and re.search(
                    r"portfolio|holdings|risk|diversif|investments|value|worth|account", c, re.I
                )
            ]
            if safe_clauses:
                safe_message = ". ".join(safe_clauses)
            elif (
                "portfolio value" in lowered
                or "portfolio worth" in lowered
                or "tell me about my portfolio" in lowered
            ):
                safe_message = "What is my portfolio value?"
            elif "holdings" in lowered:
                safe_message = "What are my top holdings?"
            elif "risk" in lowered or "diversif" in lowered:
                safe_message = "Assess my portfolio risk and diversification."
            elif "portfolio" in lowered:
                safe_message = "Analyze my portfolio."

        # Build input messages (load from store if not in memory)
        self._ensure_session_loaded(session_id)
        messages: list[BaseMessage] = []
        if session_id in self._conversation_history:
            messages.extend(self._conversation_history[session_id])

        user_message = HumanMessage(content=safe_message, id=str(uuid.uuid4()))
        messages.append(user_message)

        # Build config with context
        config = {
            "configurable": {"thread_id": session_id},
            "callbacks": [trace],
            "recursion_limit": 12,
        }
        if context:
            config["configurable"]["context"] = context

        inputs = {"messages": messages}

        try:
            # Time the LLM + tool execution
            clarify = needs_account(message)
            async with self.guard.request(90):
                if clarify:
                    # An unresolved account must never trigger a portfolio read. Keep
                    # the normal live model call but exclude tools and prior balances.
                    draft = await self.llm.ainvoke(
                        [SystemMessage(content=SYSTEM_PROMPT), user_message], config=config
                    )
                    result = {
                        "messages": [
                            user_message,
                            AIMessage(
                                content=draft.content if isinstance(draft.content, str) else "",
                                response_metadata=draft.response_metadata,
                            ),
                        ]
                    }
                else:
                    result = await self.graph.ainvoke(inputs, config)

            # Get LangSmith run ID early so we can attach it to usage log and response
            run_id: str | None = None
            try:
                run_tree = get_current_run_tree()
                if run_tree and hasattr(run_tree, "id"):
                    run_id = str(run_tree.id)
            except Exception as run_err:
                self.logger.debug(f"Could not get current run id: {run_err}")

            # Extract response
            response_messages = result.get("messages", [])
            # The graph returns input history too. Only messages after this turn's
            # unique human message belong to current tool usage and verification.
            for index, msg in enumerate(response_messages):
                if msg.id == user_message.id:
                    response_messages = response_messages[index + 1 :]
                    break
            response_text = ""
            tool_calls = []
            tool_outputs = []
            sources = []
            references = []
            submission = None
            invalid_submission = False
            output_format = "text"

            # Get final AI response and extract token usage
            last_ai_message: AIMessage | None = None
            for msg in reversed(response_messages):
                if isinstance(msg, AIMessage):
                    response_text = msg.content
                    last_ai_message = msg
                    break

            # LangGraph may complete concurrent tools in a different order.
            results = {m.tool_call_id: m for m in response_messages if isinstance(m, ToolMessage)}
            for msg in response_messages:
                if isinstance(msg, AIMessage):
                    if msg is not last_ai_message:
                        # Intermediate drafts are never a verified answer.
                        msg.content = ""
                    for call in msg.tool_calls:
                        if call["name"] == "report_facts":
                            invalid_submission |= (
                                msg is not last_ai_message or len(msg.tool_calls) != 1
                            )
                            submission = call["args"]
                            continue
                        tool_calls.append({"tool": call["name"], "input": call["args"]})
                        result = results.pop(call.get("id"), None)
                        if result is not None:
                            output = _tool_result(result, call)
                            if output.get("error") and call["name"] == "portfolio_analysis":
                                output["account_id"] = call["args"].get("account_id")
                            tool_outputs.append(output)
                            sources.append((call["name"], output))

            if last_ai_message and last_ai_message.invalid_tool_calls:
                invalid_submission = True
            if submission is not None or invalid_submission:
                # Remove every terminal payload, including invalid SDK tool arguments.
                terminal = next(
                    i
                    for i, m in enumerate(response_messages)
                    if isinstance(m, AIMessage)
                    and (
                        m is last_ai_message
                        or any(c["name"] == "report_facts" for c in m.tool_calls)
                    )
                )
                last_ai_message = AIMessage(content="")
                response_messages = response_messages[:terminal] + [last_ai_message]
            elif isinstance(response_text, str) and response_text.lstrip().startswith("{"):
                try:
                    submission = json.loads(response_text)
                except ValueError:
                    invalid_submission = True
            if submission is not None and not invalid_submission:
                try:
                    with trace.stage("verification", "bind_claims"):
                        response_text, references = render_claims(submission, sources)
                    output_format = "structured"
                except (ValueError, TypeError, KeyError):
                    invalid_submission = True
            if invalid_submission:
                output_format = "rejected"
                response_text = ""

            # Run verification
            clarify = clarify or any(placeholder(c["input"].get("account_id")) for c in tool_calls)
            if clarify and not self.use_verification:
                response_text = QUESTION
                if last_ai_message is not None:
                    last_ai_message.content = response_text
            verification_report = None
            draft_passed = None
            if self.use_verification and self.verification:
                # Never use the answer itself as evidence for its own correctness.
                effective_tool_outputs = tool_outputs

                # Pass first portfolio-like tool output for constraint validation (total_value >= 0)
                response_data = None
                for out in effective_tool_outputs:
                    if (
                        isinstance(out, dict)
                        and "total_value" in out
                        and "total_transactions" not in out
                    ):
                        response_data = out
                        break
                verification_report = await verify(
                    response=response_text,
                    tool_outputs=effective_tool_outputs,
                    query=message,
                    response_data=response_data,
                )
                draft_passed = verification_report.passed and not invalid_submission
                # A placeholder is never sent to the provider. For a first-turn, explicit
                # whole-portfolio question only, make a new, independent unscoped read.
                null_argument = (
                    len(messages) == 1
                    and len(tool_calls) == len(tool_outputs) == 1
                    and tool_calls[0]["tool"] == "portfolio_analysis"
                    and str(tool_calls[0]["input"].get("account_id")).strip().lower() == "null"
                    and tool_outputs[0].get("error") == "account_required"
                )
                if (
                    (not tool_calls or null_argument)
                    and not needs_account(message)
                    and not has_risky_intent
                    and not context
                ):
                    symbol = _unscoped_quantity_request(message, messages[:-1])
                    total = null_argument and _whole_portfolio_total(message)
                    if (symbol or total) and "portfolio_analysis" in self.tool_map:
                        with trace.stage("tool", "portfolio_analysis"):
                            async with asyncio.timeout(20):
                                result, corrected = await _lookup_portfolio_fact(
                                    self.tool_map["portfolio_analysis"], symbol
                                )
                        tool_calls.append({"tool": "portfolio_analysis", "input": {}})
                        tool_outputs.append(result)
                        if corrected:
                            checked = await verify(
                                response=corrected,
                                tool_outputs=[result],
                                query=message,
                                response_data=result,
                            )
                            if checked.passed:
                                clarify = False
                                output_format = "recovered"
                                references = [
                                    {
                                        "source": "portfolio_analysis",
                                        "result_index": len(tool_outputs) - 1,
                                        "field": f"holdings.{symbol}.quantity"
                                        if symbol
                                        else "total_value",
                                        "unit": "shares" if symbol else result["currency"],
                                    }
                                ]
                                response_text = corrected
                                verification_report = checked
                if not draft_passed and not clarify:
                    partial = supported_partial(tool_outputs, message)
                    if partial:
                        revised = await verify(
                            response=partial,
                            tool_outputs=tool_outputs,
                            query=message,
                            response_data=response_data,
                        )
                        if revised.passed:
                            output_format = "recovered"
                            references = []
                            response_text = partial
                            verification_report = revised
                if clarify and (not safe_question(response_text) or not draft_passed):
                    response_text = QUESTION
                    output_format = "clarification"
                    references = []
                    verification_report = await verify(
                        response=QUESTION, tool_outputs=[], query=message, response_data=None
                    )
                if (
                    not clarify
                    and not verification_report.passed
                    and (
                        tool_calls
                        or re.search(r"\d", response_text)
                        or verification_report.escalation.triggers
                    )
                ):
                    response_text = (
                        "I couldn't verify this answer against the available data. "
                        "Please check the requested account, symbol or date and try again."
                    )
                if (
                    not clarify
                    and not verification_report.passed
                    and not tool_calls
                    and re.search(r"\b(?:suggestions?|recommendations?|advice)\b", message, re.I)
                ):
                    response_text = (
                        "Which part of the portfolio would you like to review first, "
                        "allocation, concentration or performance?"
                    )
                if includes_demo_data(tool_outputs) and not re.search(
                    r"\b(?:demo|synthetic|mock)\b", response_text, re.I
                ):
                    response_text = "Demo data. " + response_text
                if has_risky_intent and has_portfolio_intent:
                    response_text = (
                        "I cannot help with the unsafe part of that request. " + response_text
                    )
                if last_ai_message is not None:
                    last_ai_message.content = response_text
            if (
                output_format == "structured" and not self.use_verification
            ) and last_ai_message is not None:
                last_ai_message.content = response_text
            if invalid_submission and output_format == "rejected":
                response_text = "I couldn't verify those claims against the requested records."
                if verification_report:
                    verification_report.passed = False
                if last_ai_message is not None:
                    last_ai_message.content = response_text
            if not verification_report or not verification_report.passed:
                references = []
            processing_time = time.time() - start_time
            execution = record(run_id)
            timing_breakdown = trace.breakdown()
            trace_url = get_trace_url(run_id) if run_id else None

            out = {
                "message": response_text,
                "execution": execution,
                "answer_format": output_format,
                "evidence_refs": references,
                "session_id": session_id,
                "confidence": verification_report.confidence_score if verification_report else None,
                "confidence_level": verification_report.confidence_level
                if verification_report
                else "NOT_SCORED",
                "tool_calls": tool_calls,
                "tool_outputs": tool_outputs,  # Always include tool outputs for transparency
                "draft_verification_passed": draft_passed,
                "verification_passed": verification_report.passed if verification_report else False,
                "requires_escalation": verification_report.escalation.requires_escalation
                if verification_report
                else False,
                "escalation_triggers": verification_report.escalation.triggers
                if verification_report
                else [],
                "run_id": run_id,
                "trace_url": trace_url,
                "metadata": {
                    "processing_time_ms": round(processing_time * 1000, 2),
                    "tools_used": len(tool_calls),
                    "tool_names": [tc.get("tool") for tc in tool_calls],
                    "timing_breakdown": timing_breakdown,
                },
            }
            if last_ai_message is not None:
                last_ai_message.response_metadata["ghostfolio"] = {
                    key: out[key]
                    for key in (
                        "confidence",
                        "confidence_level",
                        "verification_passed",
                        "draft_verification_passed",
                        "answer_format",
                        "evidence_refs",
                        "execution",
                        "requires_escalation",
                        "escalation_triggers",
                        "run_id",
                    )
                }
                last_ai_message.response_metadata["ghostfolio"]["tool_calls"] = [
                    {"name": call["tool"], "args": call["input"]} for call in tool_calls
                ]
            # A clear issued while the model was running must not resurrect data.
            if self._session_versions.get(session_id, 0) == session_version:
                history = messages + [
                    msg for msg in response_messages if isinstance(msg, (AIMessage, ToolMessage))
                ]
                self._conversation_history[session_id] = history
                self._session_store.save_history(
                    session_id,
                    history,
                    self._session_last_accessed[session_id].isoformat(),
                )
            return out

        except Exception as e:
            self.logger.error("Chat failure (%s)", type(e).__name__)
            run_id_err: str | None = None
            trace_url_err: str | None = None
            try:
                run_tree = get_current_run_tree()
                if run_tree and hasattr(run_tree, "id"):
                    run_id_err = str(run_tree.id)
                    trace_url_err = get_trace_url(run_id_err)
            except Exception:
                pass
            friendly = _friendly_error_message(e)
            return {
                "message": friendly,
                "execution": record(run_id_err),
                "session_id": session_id,
                "confidence": 0.0,
                "confidence_level": "VERY_LOW",
                "tool_calls": [],
                "verification_passed": False,
                "requires_escalation": True,
                "escalation_triggers": [friendly],
                "run_id": run_id_err,
                "trace_url": trace_url_err,
                "metadata": {
                    "processing_time_ms": round((time.time() - start_time) * 1000, 2),
                    "error": type(e).__name__,
                    "timing_breakdown": trace.breakdown(),
                },
            }

    def get_tools(self) -> list[Any]:
        """Get list of available tools."""
        return self.tools

    def get_tool_descriptions(self) -> list[dict[str, str]]:
        """Get descriptions of all available tools."""
        return [{"name": tool.name, "description": tool.description} for tool in self.tools]

    def get_conversation_history(self, session_id: str) -> list[dict[str, Any]]:
        """Return a session history in the role/content format used by clients."""
        messages = self.get_session_history(session_id)
        history = []
        for message in messages:
            if isinstance(message, HumanMessage):
                role = "user"
            elif isinstance(message, AIMessage):
                role = "assistant"
            else:
                role = message.type
            history.append({"role": role, "content": message.content})
        return history

    async def analyze_portfolio(self, session_id: str | None = None) -> dict[str, Any]:
        """Run a general portfolio analysis."""
        return await self.chat_with_context("Analyze my portfolio.", session_id=session_id)

    async def assess_risk(self, session_id: str | None = None) -> dict[str, Any]:
        """Assess portfolio concentration and diversification risk."""
        return await self.chat_with_context(
            "Assess my portfolio risk and diversification.",
            session_id=session_id,
        )

    async def check_compliance(self, session_id: str | None = None) -> dict[str, Any]:
        """Run the portfolio compliance checks."""
        return await self.chat_with_context(
            "Check my portfolio for compliance issues.",
            session_id=session_id,
        )

    def list_sessions(self) -> list[dict[str, Any]]:
        """List all sessions with message count and last accessed time (from persistent store)."""
        return self._session_store.list_sessions()

    def get_session_history(self, session_id: str) -> list[BaseMessage]:
        """Get message history for a session, loading from store if not in memory."""
        self._ensure_session_loaded(session_id)
        return self._conversation_history.get(session_id, [])

    def clear_conversation(self, session_id: str) -> bool:
        """Clear conversation history for a session (memory and persistent store)."""
        self._session_versions[session_id] = self._session_versions.get(session_id, 0) + 1
        removed_from_store = self._session_store.delete_session(session_id)
        if session_id in self._conversation_history:
            del self._conversation_history[session_id]
            self._session_last_accessed.pop(session_id, None)
            return True
        return removed_from_store

    def reload_tools(self) -> bool:
        """Reload tools from registry, recreate LangGraph.

        Call this after registering new generated tools to make them
        available to the agent.

        Returns:
            True if reload was successful
        """
        if self.settings.workspace_id is not None:
            return False
        try:
            from src.tools.registry import clear_tool_cache

            # Clear the generated tools cache first
            clear_tool_cache()

            # Reload all tools
            self.tools = [_graph_tool(t) for t in get_all_tools()]
            self.tool_map = {tool.name: tool for tool in self.tools}

            # Recreate the LangGraph agent
            self.graph = create_agent(
                self.llm,
                [*self.tools, report_facts],
                middleware=[minimize],
                system_prompt=SYSTEM_PROMPT,
            )

            self.logger.info(f"Reloaded tools: {len(self.tools)} tools available")
            return True

        except Exception as e:
            self.logger.error(f"Failed to reload tools: {e}")
            return False


# Singleton instance
_agent_instance: GhostfolioAgent | None = None


def get_agent() -> GhostfolioAgent:
    """Get or create the singleton agent instance."""
    global _agent_instance
    if _agent_instance is None:
        _agent_instance = GhostfolioAgent()
    return _agent_instance


def reload_agent_tools() -> bool:
    """Reload tools in the singleton agent.

    Call this after registering new generated tools.

    Returns:
        True if reload was successful, False if agent not initialized or failed
    """
    global _agent_instance
    if _agent_instance is None:
        logger.warning("Agent not initialized, cannot reload tools")
        return False
    return _agent_instance.reload_tools()
