"""Bounded chat loop: the model proposes tool calls, the backend validates and executes."""

import json
import logging
import re
import time
import uuid
from collections import OrderedDict

from backend.app.assistant import tools
from backend.app.assistant.providers import LLMProvider, ModelUnavailable
from backend.app.core.config import Principal
from backend.app.services import finops
from backend.app.services.store import DataUnavailable, Store

logger = logging.getLogger("uvicorn.error")
MAX_QUESTION = 1000
MAX_ROUNDS = 3
MAX_TOOL_CALLS = 4
DEADLINE_SECONDS = 25
MAX_SESSIONS = 200
MAX_TURNS = 10
NUMBER = re.compile(r"-?\d[\d,]*\.?\d*")
SAFE_TEXT = {
    "insufficient_data": "I cannot answer from the available data, so I am not giving a figure.",
    "unauthorized": "You are not authorised to read this scope.",
    "query_rejected": "The generated query was refused by the SQL validator. Nothing was run.",
    "tool_failed": "A tool failed; no result is available.",
    "model_unavailable": "The language model is unavailable.",
    "limit_exceeded": "The request exceeded the allowed number of steps.",
}


class Sessions:
    """Small in-memory history per (user, session). Lost on restart by design."""

    def __init__(self):
        self._items: OrderedDict[tuple[str, str], list[dict]] = OrderedDict()

    def history(self, user: str, session_id: str) -> list[dict]:
        key = (user, session_id)
        self._items.setdefault(key, [])
        self._items.move_to_end(key)
        while len(self._items) > MAX_SESSIONS:
            self._items.popitem(last=False)
        return self._items[key]


def _numbers(value) -> set[float]:
    """Every number present in a JSON-like value (numeric strings included)."""
    found = set()
    if isinstance(value, dict):
        for item in value.values():
            found |= _numbers(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            found |= _numbers(item)
    elif isinstance(value, bool) or value is None:
        pass
    elif isinstance(value, (int, float)):
        found.add(float(value))
    elif isinstance(value, str):
        for token in NUMBER.findall(value):
            try:
                found.add(float(token.replace(",", "")))
            except ValueError:
                continue
    return found


def unverified_numbers(text: str, question: str, results: list[dict]) -> list[str]:
    """Numbers in the model's text that no tool result (or the question) supports."""
    allowed = _numbers(question)
    for result in results:
        allowed |= _numbers(result)
    suspicious = []
    for token in NUMBER.findall(text):
        try:
            value = float(token.replace(",", "").rstrip("."))
        except ValueError:
            continue
        if not any(abs(value - known) <= 0.005 + 1e-9 * abs(known) for known in allowed):
            suspicious.append(token)
    return suspicious


def answer(store: Store, provider: LLMProvider, sessions: Sessions, who: Principal,
           question: str, session_id: str | None) -> dict:  # fmt: skip
    session_id = session_id or uuid.uuid4().hex
    request_id = uuid.uuid4().hex[:12]
    base = {"session_id": session_id, "request_id": request_id, "provider": provider.name,
            "tool_results": [], "explanation": None, "error": None, "unverified_numbers": []}  # fmt: skip

    def fail(code):
        logger.info(json.dumps({"event": "chat", "request_id": request_id, "error": code}))
        return {**base, "error": code, "explanation": SAFE_TEXT[code]}

    if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION:
        return fail("tool_failed")
    try:
        context = {**finops.meta(store, who), "as_of": store.default_as_of()}
    except DataUnavailable:
        return fail("insufficient_data")
    history = sessions.history(who.user, session_id)
    messages = [*history[-2 * MAX_TURNS :], {"role": "user", "content": question}]
    started, calls_made, specs = time.monotonic(), 0, tools.tool_specs()
    for _ in range(MAX_ROUNDS):
        if time.monotonic() - started > DEADLINE_SECONDS:
            return fail("limit_exceeded")
        try:
            reply = provider.respond(messages, specs, context)
        except ModelUnavailable:
            return fail("model_unavailable")
        if reply.tool_calls:
            for call in reply.tool_calls:
                calls_made += 1
                if calls_made > MAX_TOOL_CALLS:
                    return fail("limit_exceeded")
                result = tools.execute(store, who, call.name, call.arguments)
                base["tool_results"].append(result)
                messages.append({"role": "assistant_tool", "name": call.name,
                                 "arguments": call.arguments, "call_id": call.call_id})  # fmt: skip
                messages.append({"role": "tool", "call_id": call.call_id,
                                 "content": json.dumps(result, default=str)})  # fmt: skip
            continue
        results = base["tool_results"]
        failed = next((r for r in reversed(results) if not r["ok"]), None)
        if failed and not any(r["ok"] for r in results):
            return fail(failed["error"])
        text = (reply.text or "").strip()
        if not results or not text:
            return fail("insufficient_data")
        suspicious = unverified_numbers(text, question, results)
        if suspicious:
            # The computed tool results are still returned; the unsupported prose is dropped.
            base["unverified_numbers"] = suspicious
            text = "The model's wording contained figures not present in the computed results; " \
                   "it was withheld. See the tool results."  # fmt: skip
        history += [{"role": "user", "content": question}, {"role": "assistant", "content": text}]
        logger.info(json.dumps({"event": "chat", "request_id": request_id, "tools": calls_made,
                                "flagged_numbers": len(suspicious)}))  # fmt: skip
        return {**base, "explanation": text}
    return fail("limit_exceeded")
