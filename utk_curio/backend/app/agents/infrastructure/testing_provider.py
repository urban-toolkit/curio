"""A deterministic, scripted chat-completion backend for tests.

Selected by ``ProviderConfig.api_type == "testing"`` and honoured ONLY when
``CURIO_TESTING`` is set. The guard is re-checked at call time, not just at
import, so a stray ``testing`` provider config on a real deployment cannot
quietly turn into a working agent - it raises instead.

Why this exists: every agent surface worth an end-to-end test (chat, solve, a
change or an install and its card) is downstream of one LLM call. Pointing that
call at a real provider would make the suite need a key, a network, and a model
that answers the same way twice. Pointing it at a script keeps the WHOLE
backend loop under test - tools, the ledger, the content parser
- while making the model the one part that cannot vary.

Scripted through ``push_reply(...)`` / ``push_replies(...)``: an in-process
FIFO. Each call pops one reply; the queue is per-process and cleared by
:func:`reset`. :func:`route_by_intent` adds replies keyed by what a delegated
call asks for: Solve requests one node's content per call, in wave order and
interleaved with other delegations, so a position in the queue cannot know
which node it answers, but the call's ``intent`` can. Replies pushed for an
attachment answer only the calls of that attachment's runs (each run says
whose it is, :func:`answering`), first, before the shared queue: two agents
working at once each take their own, never each other's.

Out-of-process e2e reaches the same FIFO over HTTP, through
``/api/testing/agent-script`` (see ``app/testing/routes.py``). A previous
``CURIO_TESTING_LLM_SCRIPT`` file served that purpose and was removed as
speculative when nothing used it; the e2e agent suite now runs real turns, and
the HTTP endpoint is the replacement. It works because the backend serves
threaded in a single process, so this module's queue is the one every request
handler sees.

Every call's ``messages`` list is also recorded, readable through
:func:`captured` / :func:`last_messages`. That is what lets a per-agent test
prove *which* agent's prompt composed the turn - the run path assembles the
system turn from the agent's own preamble + instruction, and a reply alone
cannot distinguish one agent from another.

A reply is its text, or an entry ``{"text", "toolCalls"}`` whose calls the
model makes natively, each ``{"name", "arguments", "id"}`` (``name`` is the
tool id or its native name, ``id`` optional), or ``{"error", "status"}``,
which the call raises as that endpoint error. A native call can only answer a
call that offered tools (:func:`script_chat_capabilities`), and what each call
offered is recorded (:func:`offered`). An entry with ``"hold": <name>`` keeps
the call that takes it waiting, as a slow model does, until the test releases
that name (:func:`release`), at most :data:`HOLD_MAX_S`, or until Stop or the
clock of the run it is for ends it, as it ends a real call
(``providers.bounded``); :func:`held` names the holds a call waits on now,
and :func:`reset` releases every one.

When nothing matches, :data:`FALLBACK_REPLY` is returned rather than raising:
a test that forgot to script one leg of a multi-turn conversation should fail
on the assertion it cares about, not on an exception from the provider.

The pick of a message's skills, which each person's message asks before its
turn's first round (``application/skill_picks.py``), is answered apart from
all this (:func:`run_scripted_pick`): ``none``, for no tokens, unless a test
scripts its answer (:func:`push_picks`). It takes no reply of the queues, is
in none of the records above, and the monitor counts it as no request, so a
test that scripts a turn scripts the turn's own calls alone. :func:`picks`
gives what each one asked.
"""

from __future__ import annotations

import itertools
import json
import threading
import time
from collections import deque
from contextlib import contextmanager

#: Returned when neither the queue nor the script has an answer. Deliberately
#: inert prose: it carries no ```curio.v1``` block, so it parses as a plain
#: assistant turn and mints nothing.
FALLBACK_REPLY = "This is a scripted test reply."

#: Token counts reported when a rule does not specify its own. Non-zero so the
#: ledger reserve/settle path and the quota accounting are actually exercised.
DEFAULT_USAGE = {"in": 12, "out": 34}

#: How many message lists :func:`captured` retains. A bound, not a budget:
#: a long-lived backend process serving many e2e turns must not grow a list
#: for the lifetime of the run. Oldest entries drop first.
MAX_CAPTURED = 64

_lock = threading.Lock()
_queue: deque = deque()
#: Replies pushed for one attachment, by its id: its runs' calls take them
#: before the shared queue's.
_by_attachment: dict[str, deque] = {}
#: The attachments whose runs this thread is in, innermost last (:func:`answering`).
_answering = threading.local()
_captured: deque = deque(maxlen=MAX_CAPTURED)
#: Which LLM configuration each call answered with: ``{configId, model}``, in
#: the same order as ``_captured``.
_calls: deque = deque(maxlen=MAX_CAPTURED)
#: What each call offered natively: ``{tools: [names], toolChoice,
#: replySchema}``, in the same order as ``_captured``.
_offered: deque = deque(maxlen=MAX_CAPTURED)
#: Replies keyed by a substring of a delegated call's ``intent``.
_by_intent: dict = {}
#: What the scripted endpoint says it can do beyond text
#: (``chat_capabilities``): nothing, so runs use the fenced protocol and are
#: sent no picture.
_DEFAULT_CHAT_CAPABILITIES = {"tools": False, "structuredOutput": False, "pictures": False}
_chat_capabilities: dict = dict(_DEFAULT_CHAT_CAPABILITIES)
#: Ids for scripted calls that name none, unique for the process.
_call_ids = itertools.count(1)
#: The longest a held call waits for its release: a test that never releases
#: its hold fails at its own wait, and no thread waits forever.
HOLD_MAX_S = 120.0
#: Each hold by name: released once its event is set (:func:`release`).
_holds: dict[str, threading.Event] = {}
#: How many calls wait on each hold now (:func:`held`).
_holding: dict[str, int] = {}
#: Ids the next nodes an apply creates are given (:func:`next_node_id`).
_node_ids: deque = deque()
#: The answers scripted for the next picks of a message's skills, and the
#: ``messages`` of each pick asked (:func:`run_scripted_pick`).
_picks: deque = deque()
_picks_asked: deque = deque(maxlen=MAX_CAPTURED)


class TestingProviderUnavailable(RuntimeError):
    """Raised when the testing provider is selected outside a test run."""


class ScriptedEndpointError(RuntimeError):
    """A scripted ``{"error", "status"}`` reply: the endpoint failed with
    that HTTP status, as a real SDK's error carries it."""

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def enabled() -> bool:
    """True when the scripted provider may be used at all."""
    from utk_curio.backend.config import _is_testing

    return _is_testing()


def push_reply(reply: str | dict, *, usage: dict | None = None, attachment: str | None = None) -> None:
    """Queue one reply for the next completion call: its text, or an entry
    (see the module docstring). With *attachment*, only a call of that
    attachment's runs takes it."""
    with _lock:
        queue = _by_attachment.setdefault(str(attachment), deque()) if attachment else _queue
        queue.append((reply, usage))


def push_replies(*replies: str | dict, attachment: str | None = None) -> None:
    """Queue several replies, consumed in order, for *attachment*'s runs when
    it is given."""
    for reply in replies:
        push_reply(reply, attachment=attachment)


@contextmanager
def answering(attachment_id):
    """The block is a run of the attachment *attachment_id*: the model's calls
    this thread makes in it take the replies pushed for that attachment
    first. Nothing outside a test run."""
    if not attachment_id or not enabled():
        yield
        return
    stack = _answering.__dict__.setdefault("attachments", [])
    stack.append(str(attachment_id))
    try:
        yield
    finally:
        stack.pop()


def _answering_for() -> str | None:
    """The attachment whose run this thread's call is in, if any."""
    stack = getattr(_answering, "attachments", None)
    return stack[-1] if stack else None


def route_by_intent(routes: dict) -> None:
    """Answer a delegated call whose ``intent`` contains a key with its reply.

    Checked before the queue, longest key first, so a short key never answers
    for a longer one it is part of. A call that matches no key pops the queue
    as before.
    """
    with _lock:
        _by_intent.clear()
        _by_intent.update({str(k): str(v) for k, v in (routes or {}).items() if k})


def _delegated_intent(messages: list) -> str:
    """The ``intent`` of a delegated request, or "".

    A delegated request's last message is ``[delegated task from ...]`` followed
    by a JSON object. Only its ``intent`` names the node being asked about: the
    rest of the object lists sibling nodes too.
    """
    if not isinstance(messages, list) or not messages:
        return ""
    last = messages[-1]
    text = str(last.get("content") or "") if isinstance(last, dict) else ""
    start = text.find("{")
    if start < 0:
        return ""
    try:
        parsed, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return ""
    return str(parsed.get("intent") or "") if isinstance(parsed, dict) else ""


def _routed_reply(messages: list):
    """The routed reply for this call, or None. Caller holds ``_lock``."""
    if not _by_intent:
        return None
    intent = _delegated_intent(messages)
    if not intent:
        return None
    for key in sorted(_by_intent, key=len, reverse=True):
        if key in intent:
            return _by_intent[key]
    return None


def reset() -> None:
    """Drop anything still queued and everything captured, release every
    hold, so no call waits for a test that is over, and spare no endpoint
    (``providers.spared``) for what a test's model answered. Call between
    tests."""
    from utk_curio.backend.app.agents.infrastructure import providers

    providers.forget_spared()
    with _lock:
        _queue.clear()
        _by_attachment.clear()
        _captured.clear()
        _calls.clear()
        _offered.clear()
        _by_intent.clear()
        _chat_capabilities.clear()
        _chat_capabilities.update(_DEFAULT_CHAT_CAPABILITIES)
        _node_ids.clear()
        _picks.clear()
        _picks_asked.clear()
        _release_every_hold()


def release_holds() -> None:
    """Release every hold, keeping what is queued: a reset between tests
    lets no call wait for a test that is over."""
    with _lock:
        _release_every_hold()


def _release_every_hold() -> None:
    """Under the lock."""
    for hold in _holds.values():
        hold.set()
    _holds.clear()


def release(name: str) -> None:
    """Let the calls held on *name* answer, and every later one that takes a
    reply held on it, until :func:`reset`."""
    with _lock:
        _holds.setdefault(str(name), threading.Event()).set()


def held() -> dict[str, int]:
    """The holds calls wait on now, each with how many calls wait on it."""
    with _lock:
        return {name: count for name, count in _holding.items() if count}


def _wait_for_release(name: str) -> None:
    """Keep this call waiting until *name* is released (:func:`release`, or a
    :func:`reset`), at most :data:`HOLD_MAX_S`. A call made under a bound
    ends as a real one does once its bound says so (``providers.bounded``):
    it asks every ``providers.CALL_WATCH_S`` while it waits, and raises
    ``providers.CallEnded``."""
    from utk_curio.backend.app.agents.infrastructure import providers

    with _lock:
        hold = _holds.setdefault(name, threading.Event())
        _holding[name] = _holding.get(name, 0) + 1
    try:
        ends_at = time.monotonic() + HOLD_MAX_S
        while not hold.wait(min(providers.CALL_WATCH_S, max(0.0, ends_at - time.monotonic()))):
            providers._end_if_ended()
            if time.monotonic() >= ends_at:
                return
    finally:
        with _lock:
            _holding[name] -= 1


def push_node_ids(*node_ids: str) -> None:
    """Queue the ids the next nodes an apply creates are given, in order.

    A created node's id is otherwise a fresh uuid4, and the applied turn prints
    it ("Applied: node created (<id>)."). How wide the id renders decides
    whether that line wraps, so a screenshot of the chat would move by a line
    from run to run. A test that captures it scripts the id like it scripts the
    reply. Until :func:`reset`.
    """
    with _lock:
        _node_ids.extend(str(node_id) for node_id in node_ids)


def next_node_id() -> str | None:
    """The next scripted node id, or None when none is queued.

    Always None outside a test run, so a deployment mints its own ids whatever
    was queued.
    """
    if not enabled():
        return None
    with _lock:
        return _node_ids.popleft() if _node_ids else None


def script_chat_capabilities(*, tools: bool = False, structured_output: bool = False, pictures: bool = False) -> None:
    """Script what the endpoint says it can do beyond text, until :func:`reset`."""
    with _lock:
        _chat_capabilities.update({"tools": bool(tools), "structuredOutput": bool(structured_output),
                                   "pictures": bool(pictures)})


def scripted_chat_capabilities() -> dict:
    """``{tools, structuredOutput, pictures}``: the fenced protocol and no
    pictures unless scripted otherwise."""
    with _lock:
        return dict(_chat_capabilities)


def captured() -> list:
    """The ``messages`` list of every call since the last :func:`reset`.

    A copy, so a caller iterating it cannot be surprised by a concurrent run
    on the backend's other threads.
    """
    with _lock:
        return [list(m) for m in _captured]


def calls() -> list:
    """``{configId, model}`` of every call since the last :func:`reset`: which
    LLM configuration answered each, never its key."""
    with _lock:
        return [dict(c) for c in _calls]


def offered() -> list:
    """``{tools, toolChoice, replySchema}`` of every call since the last
    :func:`reset`: the native names of the tools it offered (none on the fenced
    protocol), whether it let the model call one, and the name of the reply
    schema it carried, or None."""
    with _lock:
        return [{"tools": list(o["tools"]), "toolChoice": o["toolChoice"],
                 "replySchema": o["replySchema"]} for o in _offered]


def last_messages() -> list | None:
    """The most recent call's ``messages``, or None when nothing ran yet."""
    with _lock:
        return list(_captured[-1]) if _captured else None


def pending() -> int:
    """How many scripted replies are still queued, for any attachment's runs
    or none's."""
    with _lock:
        return len(_queue) + sum(len(queue) for queue in _by_attachment.values())


def run_scripted_completion(messages: list, usage_out: dict | None = None, config=None) -> str:
    """The text of the next scripted reply (:func:`run_scripted_turn`)."""
    return run_scripted_turn(messages, usage_out=usage_out, config=config).text


def run_scripted_turn(
    messages: list,
    usage_out: dict | None = None,
    config=None,
    tools: list | None = None,
    tool_choice: str = "auto",
    reply_schema: dict | None = None,
):
    """Return the next scripted reply as a turn and record its token usage,
    once its hold, when it has one, is released.

    ``messages`` does not choose the reply - the queue does, so a test's
    scripting stays independent of prompt wording: the queue of the attachment
    whose run makes the call (:func:`answering`) while it holds a reply, else
    the shared one. It is recorded, though, so a
    test can assert what actually reached the model (see :func:`captured`), as
    are the tools the call offered and the reply schema it carried
    (:func:`offered`). A reply to a call with a reply schema is scripted as the
    constrained JSON a provider would return.

    Raises :class:`TestingProviderUnavailable` when called outside a test run,
    :class:`ScriptedEndpointError` for an ``{"error", "status"}`` reply, and
    ``ValueError`` for native calls scripted where the call offered no tool to
    call: a real model could not have made them.
    """
    _refuse_outside_a_test_run()
    with _lock:
        # Recorded before the pop, so a reply and the prompt that drew it keep
        # the same index in a multi-round run.
        _captured.append(list(messages) if isinstance(messages, list) else [])
        _calls.append({
            "configId": getattr(config, "config_id", None),
            "model": getattr(config, "model", None),
        })
        _offered.append({
            "tools": [t.get("name") for t in tools or ()],
            "toolChoice": tool_choice if tools else None,
            "replySchema": (reply_schema or {}).get("name"),
        })
        routed = _routed_reply(messages)
        own = _by_attachment.get(_answering_for() or "")
        queue = own if own else _queue
        queued = None if routed is not None else (queue.popleft() if queue else None)
    if routed is not None:
        reply, usage = routed, None
    else:
        reply, usage = queued if queued is not None else (FALLBACK_REPLY, None)
    return _given(reply, usage, usage_out, tools, tool_choice)


def push_picks(*answers: str | dict, usage: dict | None = None) -> None:
    """Queue the answers of the next picks of a message's skills, in order,
    each a reply as :func:`push_reply` takes one."""
    with _lock:
        _picks.extend((answer, usage) for answer in answers)


def picks() -> list:
    """The ``messages`` of every pick asked since the last :func:`reset`."""
    with _lock:
        return [list(messages) for messages in _picks_asked]


def run_scripted_pick(messages: list, usage_out: dict | None = None):
    """The turn that answers a pick of a message's skills (the module
    docstring), made under the bounds its thread is in, as a real call is
    (``providers.bounded``)."""
    from utk_curio.backend.app.agents.infrastructure import providers

    _refuse_outside_a_test_run()
    with _lock:
        _picks_asked.append(list(messages))
        scripted = _picks.popleft() if _picks else None
    if scripted is None:
        return providers.ChatTurn.of("none")
    with providers._watched():
        return _given(*scripted, usage_out, None, "auto")


def _refuse_outside_a_test_run() -> None:
    """Raise :class:`TestingProviderUnavailable` on a server that is none of a test run's."""
    if not enabled():
        raise TestingProviderUnavailable(
            'The "testing" LLM provider is only available when CURIO_TESTING is set. '
            "Configure a real provider in API Settings."
        )


def _given(reply, usage: dict | None, usage_out: dict | None, tools: list | None, tool_choice: str):
    """The turn the scripted *reply* gives, once its hold, when it has one, is
    released, or the error it scripts; what it spent goes in *usage_out*."""
    if isinstance(reply, dict) and reply.get("hold"):
        _wait_for_release(str(reply["hold"]))
    if isinstance(reply, dict) and reply.get("error") is not None:
        # A failed call is not charged, so it reports no usage.
        raise ScriptedEndpointError(str(reply["error"]), int(reply.get("status") or 500))

    counts = usage if isinstance(usage, dict) else DEFAULT_USAGE
    if usage_out is not None:
        usage_out["inputTokens"] = int(counts.get("in", DEFAULT_USAGE["in"]))
        usage_out["outputTokens"] = int(counts.get("out", DEFAULT_USAGE["out"]))
        # A script may report cached input too, as a caching provider would.
        for key, name in (("cacheRead", "cacheReadTokens"), ("cacheWrite", "cacheWriteTokens")):
            if isinstance(counts.get(key), int):
                usage_out[name] = counts[key]
    return _scripted_turn(reply, tools, tool_choice)


def _scripted_turn(reply, tools: list | None, tool_choice: str):
    from utk_curio.backend.app.agents.domain import tool_names as tool_registry
    from utk_curio.backend.app.agents.infrastructure.providers import (
        ChatTurn,
        ToolCall,
    )

    if not isinstance(reply, dict):
        return ChatTurn.of(reply)
    scripted_calls = reply.get("toolCalls") or []
    if scripted_calls and (not tools or tool_choice == "none"):
        raise ValueError(
            "the script makes a native tool call, but this call offered no tool "
            "to call (the run speaks the fenced protocol, or the call asked for no tool call)"
        )
    calls = []
    for call in scripted_calls:
        name = str(call.get("name") or "")
        calls.append(ToolCall(
            id=str(call.get("id") or f"scripted-call-{next(_call_ids)}"),
            name=tool_registry.wire_name(name) if "." in name else name,
            arguments=dict(call.get("arguments") or {}),
        ))
    return ChatTurn(text=str(reply.get("text") or ""), tool_calls=tuple(calls))
