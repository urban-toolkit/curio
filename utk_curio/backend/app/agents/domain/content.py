"""Typed agent content parts + the structured-tail protocol (memo ``dev/39``).

An agent reply may end with exactly one fenced block::

    ```curio.v1
    {"suggestedPrompts": {"primary": "...", "alternatives": ["..."]}}
    ```

The runtime strips a **terminal** block from the reply, validates it against
the bounded v1 part contracts below, and persists the resulting parts on the
agent turn (`DEC-043`). Fail-open for model content: a malformed, oversized,
or unknown block is *not* stripped — it stays visible exactly as the model
wrote it and no parts attach; nothing the model says is ever silently lost.
Five exceptions: a datasetCandidates block is a card wherever the model wrote
it, in a fence of any tag or in none (:func:`candidates_blocks`); one that did
not become a card keeps its rows visible as text, without the tags, the fence
or the JSON keys (#269, #356); a report is its turn's card wherever the model
wrote it (:func:`report_blocks`); follow-up prompts and cards count with words
after them (:func:`_split_parts`); and a block that only shows something is
read although its last bracket is missing (:func:`_mended`). Bounds are
enforced here, server-side, never trusted from the model.

Part types (v1) and their bounds — the single place limits are named:

- ``suggestedPrompts``: ``{primary, alternatives[]}`` — primary and each
  alternative ≤ 200 chars, ≤ 3 alternatives (de-duplicated), ≤ 1 such part.
- ``card``: ``{kind, title, lines[]}`` — kind ≤ 64, title ≤ 120, ≤ 10 lines
  of ≤ 300 chars, ≤ 4 cards. Cards are informational plain data: no actions,
  no interpreted markup (docs/08 — actions are suggested prompts, not
  buttons). Producers arrive with the P5 composites; the contract and the
  renderer exist now so they have something to land on.
- ``report``: the verdict and findings of an agent that checks
  (``reports.parse``, its bounds there), on a budget of its own
  (``reports.TAIL_MAX_BYTES``); the runtime adds the checks and the tries.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import NamedTuple

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import reports
from utk_curio.backend.app.agents.domain import tool_names
from utk_curio.backend.app.agents.domain.contracts import MAX_NOTES

TAIL_FENCE = "```curio.v1"
TAIL_MAX_BYTES = 4096
MAX_PARTS = 8
#: What one note may take of a request (at most ``MAX_NOTES`` of them): a
#: finding in a few sentences, with its title and its color.
_NOTE_MAX_BYTES = 2048

_PROMPT_MAX_CHARS = 200
_MAX_ALTERNATIVES = 3
_CARD_KIND_MAX_CHARS = 64
_CARD_TITLE_MAX_CHARS = 120
_CARD_LINE_MAX_CHARS = 300
_CARD_MAX_LINES = 10
_MAX_CARDS = 4

# toolRequest bounds (memo dev/41): one request per reply, small params.
_TOOL_PARAMS_MAX_BYTES = 1024
# delegateRequest bounds (memo dev/48): one request per reply; inputs carry a
# node's intent + context so they get more room than tool params (the whole
# tail is still capped at TAIL_MAX_BYTES).
_DELEGATE_INPUTS_MAX_BYTES = 3072

# dev/90 A6: package-authoring delegations carry a whole LOOK SPECIFICATION
# plus the findings that become notes in their inputs — the classic 3KB cap
# silently killed live Researcher requests (the invalid block failed open as
# visible text and nothing was ever delegated). These capabilities get the
# plan-class budget, mirroring _TOOL_PARAM_BUDGETS. The canonical set lives
# HERE (the tail contract must know it; content stays import-light) and
# services aliases it.
PACKAGE_AUTHORING_CAPABILITIES = frozenset({
    "node.kind.author", "package.build", "package.extend",
})
#: The capabilities whose delegated input the runtime shapes, or whose reply
#: it parses as structure rather than prose (``services._enriched_delegate_inputs``
#: and the delegation branches of both run loops, plus Solve for content
#: generation). An agent declaring one is a catalog card.
STRUCTURED_CAPABILITIES = frozenset({
    "node.content.generate", "dataset.discover", "research.verify",
    "research.notes.compose", "package.recommend", *PACKAGE_AUTHORING_CAPABILITIES,
})
#: What Solve and validate ask other agents for, in this order: every node's
#: content, then datasets for a data-loading node whose source is not settled
#: (``solve.session._delegate_capabilities``). The agent details window names
#: Solve among who asks for each.
SOLVE_CAPABILITIES = ("node.content.generate", "dataset.discover")
#: What an agent that plans a dataflow and runs Solve over its plan declares.
ORCHESTRATE_CAPABILITY = "dataflow.orchestrate"
#: What an agent that composes notes declares: its chat's node.create places
#: notes, not code (``turns/delegates._notes_agent_run`` keys on it too).
NOTES_CAPABILITY = "research.notes.compose"
#: What an agent that builds nodes on the canvas declares. An agent that does
#: not hands a source to build a node from to the one its delegatesTo names.
NODE_BUILD_CAPABILITY = "node.build"
#: What an agent Curio ships runs as a helper runs its work when another
#: agent hands it on, card or not: whether or not the dataflow holds it, and
#: with no chat of its own, its record riding the caller's turn
#: (``delegation.runs_as_a_helper``). The builders' check of the code they
#: generate, which ran so while its agent was a helper.
HELPER_CAPABILITIES = frozenset({"content.quality.evaluate"})

# Proposal display bounds (runtime-emitted part, memo dev/41).
_PROPOSAL_SUMMARY_MAX_CHARS = 200
PROPOSAL_CONTENT_MAX_CHARS = 65536

# dataflowPlan bounds (memo dev/52). The node/edge caps are ABUSE BACKSTOPS,
# never product ceilings — far above what one review meaningfully covers,
# present only so a hostile tail can't allocate unbounded structures. Plans
# get their own tail budget (the classic TAIL_MAX_BYTES was sized for prompts
# and tool requests, dev/39); the practical governor of plan size is the
# model's own output limit, and large designs chain across successive
# additive plans, so nothing here is a ceiling.
PLAN_TAIL_MAX_BYTES = 256 * 1024
_PLAN_MAX_NODES = 200
_PLAN_MAX_EDGES = 600
_PLAN_GOAL_MAX_CHARS = 300
_PLAN_TEMPLATE_ID_MAX_CHARS = 64
# dev/112 (DEC-070): a plan edge carries an explicit kind. "data" is the
# default and stays byte-absent from the canonical plan; "interaction" is the
# Trill's feedback edge (Interaction type, in/out handles) — before this the
# grammar dropped any kind the model wrote and every plan edge materialized as
# a data edge, so an agent asked to "make it an interaction edge" recreated
# the same data edge (and the same cycle) on every round.
PLAN_EDGE_KINDS = ("data", "interaction")
_PLAN_REF_MAX_CHARS = 32
_PLAN_TITLE_MAX_CHARS = 120
_PLAN_INTENT_MAX_CHARS = 300
_PLAN_NODE_TYPE_MAX_CHARS = 120
# dev/59 revision fields: existing node ids (uuids in practice).
_PLAN_REMOVAL_ID_MAX_CHARS = 64
# An existing edge's id: React Flow names a connection
# reactflow__edge-<source><sourceHandle>-<target><targetHandle>, two node ids
# and two handles, 94 characters for the one in docs/examples/dataflows/vega.json.
_PLAN_EDGE_ID_MAX_CHARS = 200
# dev/67-3: an edge may name the target's input handle (input circles in,
# in_1, ...; or a named handle a package declares). The mint validates semantics; this is shape.
_PLAN_TO_HANDLE_MAX_CHARS = 24
# An interaction edge may name the view at either end (fromView, toView): the
# id of a map or a plot of an Autark node of several views.
_PLAN_VIEW_MAX_CHARS = 64
# dev/67-5: an optional one-liner of expected input/output for the plan card.
_PLAN_EXPECTS_MAX_CHARS = 160

# datasetCandidates bounds (memo dev/50 — the docs/06 two-lane row contract).
# Rows are informational display metadata; every string is bounded here and
# URLs are scheme-allowlisted at parse time (REQ-SEC-002 belt-and-braces —
# rendering still goes through the sanitizer).
_CANDIDATE_LANES = ("external", "catalog")
_CANDIDATE_SOURCE_TYPES = (
    "api", "endpoint", "portal", "catalog", "document", "database", "discovery",
)
_CANDIDATES_MAX_ROWS_PER_LANE = 8
_CANDIDATE_NAME_MAX_CHARS = 120
_CANDIDATE_TEXT_MAX_CHARS = 160
_CANDIDATE_URL_MAX_CHARS = 300

# The tail budget for a candidates block (#356). The block protocol.md teaches
# invites 8 rows per lane, but datasetCandidates was on neither allowance list in
# parse_parts, so a block that followed the documented schema exactly blew the
# 4096-byte classic cap and fell out to visible text - #269's symptom, reached
# by obeying the instructions. Measured on realistic rows: 6+6 already leaked.
#
# Derived from the bounds above rather than picked, so widening a field cannot
# silently re-open the leak. NOT the plan budget: 256 KB is four orders of
# magnitude more than sixteen display rows can legitimately need, and the point
# of a cap is to bound json.loads on a hostile tail.
_CANDIDATE_ROW_MAX_BYTES = (
    _CANDIDATE_NAME_MAX_CHARS          # name
    + _CANDIDATE_NAME_MAX_CHARS        # datasetId (catalog lane)
    + _CANDIDATE_URL_MAX_CHARS         # url (external lane)
    # sourceId + resourceId: the external lane's grounded coordinate, which is
    # what makes a portal row actionable rather than only nameable.
    + 2 * _CANDIDATE_NAME_MAX_CHARS
    # provider, format, coverage, requirement, fit.rationale
    + 5 * _CANDIDATE_TEXT_MAX_CHARS
    + 256                              # keys, punctuation, sourceType, score
)
CANDIDATES_TAIL_MAX_BYTES = (
    2 * _CANDIDATES_MAX_ROWS_PER_LANE * _CANDIDATE_ROW_MAX_BYTES + 256
)


def split_tail(reply: str) -> tuple[str, str | None]:
    """Split *reply* into ``(visible_text, tail_body_or_None)``.

    Only a **terminal** block counts: the last `````curio.v1`` fence whose
    closing ``````` is followed by nothing but whitespace. Fenced blocks
    mid-reply (e.g. the model quoting the syntax) are body text.
    """
    if not isinstance(reply, str):
        return reply, None
    idx = reply.rfind(TAIL_FENCE)
    if idx == -1:
        return reply, None
    # The fence must start the reply or its own line.
    if idx > 0 and reply[idx - 1] != "\n":
        return reply, None
    after = reply[idx + len(TAIL_FENCE) :]
    if not after.startswith("\n"):
        return reply, None
    close = after.find("\n```")
    if close == -1:
        return reply, None
    if after[close + 4 :].strip():
        return reply, None  # content after the closing fence — not terminal
    body = after[1:close]
    visible = reply[:idx].rstrip()
    return visible, body


def _valid_prompt(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > _PROMPT_MAX_CHARS:
        return None
    return text


def _parse_suggested_prompts(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    primary = _valid_prompt(raw.get("primary"))
    if primary is None:
        return None
    alts_raw = raw.get("alternatives", [])
    if not isinstance(alts_raw, list) or len(alts_raw) > _MAX_ALTERNATIVES:
        return None
    alternatives: list[str] = []
    for alt in alts_raw:
        text = _valid_prompt(alt)
        if text is None:
            return None
        if text != primary and text not in alternatives:
            alternatives.append(text)
    return {"type": "suggestedPrompts", "primary": primary, "alternatives": alternatives}


def _parse_card(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    title = raw.get("title")
    if not (isinstance(kind, str) and kind.strip() and len(kind) <= _CARD_KIND_MAX_CHARS):
        return None
    if not (isinstance(title, str) and title.strip() and len(title) <= _CARD_TITLE_MAX_CHARS):
        return None
    lines_raw = raw.get("lines", [])
    if not isinstance(lines_raw, list) or len(lines_raw) > _CARD_MAX_LINES:
        return None
    lines: list[str] = []
    for line in lines_raw:
        if not isinstance(line, str) or len(line) > _CARD_LINE_MAX_CHARS:
            return None
        lines.append(line)
    return {"type": "card", "kind": kind.strip(), "title": title.strip(), "lines": lines}


# Per-tool params budgets (dev/55): the plan's toolRequest form carries a
# whole graph — it gets the plan budget; every other tool keeps the classic
# cap byte-identically. dev/89: a package draft carries a whole package
# (manifest + sources + behavior entries) — same rationale, same budget;
# the build service re-validates every byte against its own strict limits.
_TOOL_PARAM_BUDGETS = {
    "dataflow.plan.write": PLAN_TAIL_MAX_BYTES,
    "package.draft.apply": PLAN_TAIL_MAX_BYTES,  # dev/89
}

# #245: the mutate contracts whose params carry a node's SOURCE — the very
# bytes their mints already accept up to PROPOSAL_CONTENT_MAX_CHARS. The
# classic 1KB params cap refused at PARSE time what the mint accepts at 64KB,
# so every non-trivial node.create failed open (§4.2) and the model's whole
# request landed in the chat as raw JSON with no node and no review card.
#
# The budget is scoped to the CONTENT FIELD, not to the tool: a per-tool
# budget would also hand the tool's other params a 256KB allowance, which is
# exactly the smuggling shape the dev/89 tail tests pin against. The field is
# named by its path in the params, so a field nested in an object is lifted
# the same way.
_CONTENT_PARAM_PATHS = {
    "node.create": ("content",),
    "node.content.write": ("content",),
}
# Everything BESIDE the content field (nodeType, nodeId, title, goal,
# appearance, widgets) keeps a classic-tail budget, never the plan budget.
_CONTENT_PARAM_REST_MAX_BYTES = TAIL_MAX_BYTES

#: The tools whose params carry notes, ``params.notes``: the findings a
#: package.install enlists a notes package for, which become notes once it is
#: applied. The list gets a budget of its own, sized for MAX_NOTES notes, as a
#: node's content does; the params beside it keep the classic cap.
_NOTES_PARAM_TOOLS = frozenset({"package.install"})
_NOTES_PARAM_MAX_BYTES = MAX_NOTES * _NOTE_MAX_BYTES

#: The tools whose params carry lists of key values, each named by its path in
#: the params: view.select's values, and its where's value, the list an in
#: compares with; node.check's checks, whose among checks list values too, and
#: dataflow.try's, a map of such lists by node; network.fix's fixes and the
#: places it leaves, which name lines by their ids. The lists get a budget of
#: their own, the tail's largest, so a selection reaches the tool's own cap on
#: how many values it holds, whose refusal names the count; the params beside
#: them keep the classic cap, so a padded view, layer or column cannot ride it.
_VALUES_PARAM_PATHS = {"view.select": (("values",), ("where", "value")), "node.check": (("checks",),),
                       "dataflow.try": (("checks",),), "network.fix": (("fixes",), ("left",))}
#: The tools of those whose lists come as a map of lists by node.
_VALUES_PARAM_MAPS = frozenset({"dataflow.try"})
_VALUES_PARAM_MAX_BYTES = PLAN_TAIL_MAX_BYTES

#: The tools whose TAIL may exceed TAIL_MAX_BYTES (both gates in parse_parts),
#: beside each tool a package defines (:func:`_of_a_package`).
_BIG_TAIL_TOOLS = (frozenset(_TOOL_PARAM_BUDGETS) | frozenset(_CONTENT_PARAM_PATHS) | _NOTES_PARAM_TOOLS
                   | frozenset(_VALUES_PARAM_PATHS))
#: A call of a package's tool, as the text of a block names it.
_CALLS_A_PACKAGES_TOOL = re.compile(r'"tool"\s*:\s*"[a-z][a-z0-9.-]*/[a-z][a-z0-9-]*"')


def _of_a_package(tool: object) -> bool:
    """Whether *tool* is the id of a tool a node package defines."""
    return isinstance(tool, str) and tool_names.of_package(tool) is not None


def _lists_of(tool: str, params: dict) -> tuple:
    """The path of each list a call of *tool* may carry on the lists' own
    budget: those :data:`_VALUES_PARAM_PATHS` names, or, for a package's tool,
    whose manifest says what it takes, each parameter of *params* that is a
    list."""
    if _of_a_package(tool):
        return tuple((name,) for name, value in params.items() if isinstance(value, list))
    return _VALUES_PARAM_PATHS.get(tool, ())


def _pop_content_field(params: dict, path: tuple[str, ...]) -> tuple[str | None, dict]:
    """Split *params* into ``(content_string, everything_else)`` for a
    content-class tool.

    The field is lifted when it is a ``str``, or an object or an array: a
    chart's or a map's document given as the value it is, measured as the
    text its node lands it as (:func:`document_text`), so the parser and the
    mint bound the same characters. Whether the node takes a document is the
    mint's question. A field of any other type stays in the remainder, so the
    mint's own "must be a non-empty string" refusal still fires and small
    malformed payloads behave exactly as before.
    """
    value = _field_at(params, path)
    content_text = value if isinstance(value, str) else document_text(value)
    if content_text is None:
        return None, params
    return content_text, _without(params, path)


def _field_at(params: dict, path: tuple[str, ...]) -> object:
    """The value at *path* in *params*, or ``None`` where a step of it is no
    object."""
    cursor: object = params
    for key in path[:-1]:
        if not isinstance(cursor, dict):
            return None
        cursor = cursor.get(key)
    return cursor.get(path[-1]) if isinstance(cursor, dict) else None


def _without(params: dict, path: tuple[str, ...]) -> dict:
    """*params* without the field at *path*, which :func:`_field_at` found:
    shallow copies down the path, so the caller's params are never mutated."""
    rest = dict(params)
    branch = rest
    for key in path[:-1]:
        branch[key] = dict(branch[key])
        branch = branch[key]
    branch.pop(path[-1], None)
    return rest


def parse_tool_request_verbose(raw: object) -> tuple[dict | None, list[str]]:
    """Validate one ``toolRequest`` payload with field-level errors (#245).

    The verbose sibling of :func:`_parse_tool_request`, mirroring the plan
    pair (:func:`_parse_dataflow_plan` / :func:`_parse_dataflow_plan_verbose`):
    the runtime's correction rounds feed these strings back to the model, so
    each one must name the real field path and the real number.
    """
    if not isinstance(raw, dict):
        return None, [agent_text.message("request.not-object")]
    tool = raw.get("tool")
    if not (isinstance(tool, str) and tool_names.TOOL_ID_RE.match(tool)):
        return None, [agent_text.message("request.tool-not-an-id")]
    params = raw.get("params", {})
    if not isinstance(params, dict):
        return None, [agent_text.message("request.params-not-object")]
    errors: list[str] = []
    path = _CONTENT_PARAM_PATHS.get(tool)
    if path is not None:
        where = "params." + ".".join(path)
        content_text, rest = _pop_content_field(params, path)
        if content_text is not None and len(content_text) > PROPOSAL_CONTENT_MAX_CHARS:
            errors.append(
                agent_text.message(
                    "request.content-too-long", where=where, count=len(content_text),
                    proposal_content_max_chars=PROPOSAL_CONTENT_MAX_CHARS,
                )
            )
        try:
            rest_bytes = len(json.dumps(rest).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            return None, [agent_text.message("request.params-not-json", exc=exc)]
        if rest_bytes > _CONTENT_PARAM_REST_MAX_BYTES:
            errors.append(
                agent_text.message(
                    "request.params-rest-too-big", where=where, rest_bytes=rest_bytes,
                    max_bytes=_CONTENT_PARAM_REST_MAX_BYTES,
                )
            )
    elif tool in _NOTES_PARAM_TOOLS and isinstance(params.get("notes"), list):
        # The notes are lifted only when they are a list, so a wrong-typed one
        # stays in the rest, as a content field does.
        rest = {key: value for key, value in params.items() if key != "notes"}
        try:
            notes_bytes = len(json.dumps(params["notes"]).encode("utf-8"))
            rest_bytes = len(json.dumps(rest).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            return None, [agent_text.message("request.params-not-json", exc=exc)]
        if notes_bytes > _NOTES_PARAM_MAX_BYTES:
            errors.append(agent_text.message(
                "request.notes-too-big", notes_bytes=notes_bytes, max_bytes=_NOTES_PARAM_MAX_BYTES,
                max_notes=MAX_NOTES,
            ))
        if rest_bytes > _TOOL_PARAMS_MAX_BYTES:
            errors.append(agent_text.message(
                "request.params-beside-notes-too-big", rest_bytes=rest_bytes, max_bytes=_TOOL_PARAMS_MAX_BYTES,
            ))
    elif paths := _lists_of(tool, params):
        # Each list is lifted only when it is a list, or for a tool of maps a
        # map of lists, as the notes are, so a wrong-typed one stays in the
        # rest, for the tool's own refusal.
        rest, lists = params, []
        for path in paths:
            listed = _field_at(rest, path)
            if isinstance(listed, list) or (
                    tool in _VALUES_PARAM_MAPS and isinstance(listed, dict)
                    and all(isinstance(one, list) for one in listed.values())):
                lists.append(listed)
                rest = _without(rest, path)
        try:
            values_bytes = sum(len(json.dumps(listed).encode("utf-8")) for listed in lists)
            rest_bytes = len(json.dumps(rest).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            return None, [agent_text.message("request.params-not-json", exc=exc)]
        named = " and ".join("params." + ".".join(path) for path in paths)
        selects, mends, packaged = tool == "view.select", tool == "network.fix", _of_a_package(tool)
        big, most = values_bytes, _VALUES_PARAM_MAX_BYTES
        if big > most:
            errors.append(
                agent_text.message("request.values-too-big", lists=named, values_bytes=big, max_bytes=most)
                if selects else
                agent_text.message("request.fixes-too-big", lists=named, values_bytes=big, max_bytes=most)
                if mends else
                agent_text.message("request.lists-too-big", lists=named, values_bytes=big, max_bytes=most)
                if packaged else
                agent_text.message("request.checks-too-big", lists=named, values_bytes=big, max_bytes=most))
        rest_most = _TOOL_PARAMS_MAX_BYTES
        if rest_bytes > rest_most:
            errors.append(
                agent_text.message("request.params-beside-values-too-big", lists=named, rest_bytes=rest_bytes,
                                   max_bytes=rest_most)
                if selects else
                agent_text.message("request.params-beside-fixes-too-big", lists=named, rest_bytes=rest_bytes,
                                   max_bytes=rest_most)
                if mends else
                agent_text.message("request.params-beside-lists-too-big", lists=named, rest_bytes=rest_bytes,
                                   max_bytes=rest_most)
                if packaged else
                agent_text.message("request.params-beside-checks-too-big", lists=named, rest_bytes=rest_bytes,
                                   max_bytes=rest_most))
    else:
        budget = _TOOL_PARAM_BUDGETS.get(tool, _TOOL_PARAMS_MAX_BYTES)
        try:
            params_bytes = len(json.dumps(params).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            return None, [agent_text.message("request.params-not-json", exc=exc)]
        if params_bytes > budget:
            errors.append(agent_text.message("request.params-too-big", params_bytes=params_bytes, budget=budget))
    if errors:
        return None, errors
    return {"type": "toolRequest", "tool": tool, "params": params}, []


def _parse_tool_request(raw: object) -> dict | None:
    """Strict-parse contract (the T2 rule): a valid request or ``None`` — the
    verbose sibling carries the correction detail (#245)."""
    request, errors = parse_tool_request_verbose(raw)
    return request if not errors else None


def _bounded_str(value: object, max_chars: int) -> str | None:
    """A non-empty, bounded string — or ``None`` (absent/invalid alike)."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > max_chars:
        return None
    return text


def _fitted_text(value: object, max_chars: int) -> str | None:
    """A non-empty free-text string as a row shows it: whole when it fits
    *max_chars*, else cut after its last whole word that fits, with an
    ellipsis (``labels.on_a_word``), and "" when not even its first word
    fits, so no word is ever cut in the middle. None when it is no string or
    empty. A candidate row's words about its data (who publishes it, its
    format, coverage and requirement, why it fits) are shown, never acted
    on: one too long for its bound is shortened, where an over-long name, id
    or link still voids its row. On dev the 100-year loader's Finder gave the
    right dataset a 179-character reason, and the whole card went. A cut
    ends on a word of its own (:func:`_closed_cut`)."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) <= max_chars:
        return text
    cut = _closed_cut(labels.on_a_word(text, max_chars - 1))
    return cut if len(cut) <= max_chars else ""


#: The brackets a cut may leave open, and what closes them.
_OPENS, _CLOSES = "([{", ")]}"
#: What a cut never ends with before its ellipsis: a sentence's stop, or a
#: mark that joins words.
_NO_END = ".!?,;:-"


def _closed_cut(cut: str) -> str:
    """*cut*, a text cut on a word with its ellipsis (``labels.on_a_word``),
    with no bracket the cut leaves open and no stop or joining mark before
    the ellipsis ("storms.…" reads "storms…"). A bracket opened near its end
    goes with the words after it, as long as half the text stays ("the city
    (Chicago…" reads "the city…"); else only the opening marks the cut left
    open go, and every word stays ("Libraries (all 81 branches…" reads
    "Libraries all 81 branches…"). "" when no word is left."""
    if not cut.endswith(labels.ELLIPSIS):
        return cut
    body = cut[: -len(labels.ELLIPSIS)]
    open_at = _left_open(body)
    if open_at and len(body[: open_at[0]].rstrip()) >= len(body) // 2:
        body = body[: open_at[0]]
    elif open_at:
        body = "".join(char for index, char in enumerate(body) if index not in set(open_at))
        body = " ".join(body.split())
    body = body.rstrip()
    while body and body[-1] in _NO_END:
        body = body[:-1].rstrip()
    return f"{body}{labels.ELLIPSIS}" if body else ""


def _left_open(text: str) -> list[int]:
    """Where *text* opens a bracket it never closes, in order."""
    opened: list[int] = []
    for index, char in enumerate(text):
        if char in _OPENS:
            opened.append(index)
        elif char in _CLOSES and opened:
            opened.pop()
    return opened


def _parse_candidate_row(raw: object, lane: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    # A field left blank is a field left out: the model is asked to leave a
    # row's requirement empty when its data needs nothing (``protocol.md``).
    raw = {key: value for key, value in raw.items() if not isinstance(value, str) or value.strip()}
    name = _bounded_str(raw.get("name"), _CANDIDATE_NAME_MAX_CHARS)
    if name is None:
        return None
    source_type = raw.get("sourceType")
    if source_type not in _CANDIDATE_SOURCE_TYPES:
        return None
    row: dict = {"name": name, "sourceType": source_type}
    url = raw.get("url")
    if url is not None:
        url_text = _bounded_str(url, _CANDIDATE_URL_MAX_CHARS)
        # Scheme allowlist at parse time: display metadata only, and never a
        # javascript:/data: vector even before the sanitizer sees it.
        if url_text is None or not (
            url_text.startswith("http://") or url_text.startswith("https://")
        ):
            return None
        row["url"] = url_text
    for key in ("provider", "format", "coverage", "requirement"):
        if raw.get(key) is not None:
            text = _fitted_text(raw.get(key), _CANDIDATE_TEXT_MAX_CHARS)
            if text is None:
                return None
            if text:
                row[key] = text
    fit = raw.get("fit")
    if fit is not None:
        if not isinstance(fit, dict):
            return None
        rationale = _fitted_text(fit.get("rationale"), _CANDIDATE_TEXT_MAX_CHARS)
        score = fit.get("score")
        if rationale is None or not isinstance(score, (int, float)) or not (0 <= score <= 100):
            return None
        row["fit"] = {"score": float(score), "rationale": rationale}  # _parse_dataset_candidates rounds it
    if lane == "catalog":
        dataset_id = _bounded_str(raw.get("datasetId"), _CANDIDATE_NAME_MAX_CHARS)
        if dataset_id is None:
            return None  # catalog rows are tool-grounded: the id is mandatory
        row["datasetId"] = dataset_id
        row["installed"] = bool(raw.get("installed"))
    if lane == "external":
        # Optional, and only meaningful together: a portal row carrying both is
        # one Curio can actually download, rather than one it can only name and
        # hand to Node Builder. A row with neither parses exactly as before.
        #
        # Note what is NOT set here: `acquirable`. The model may name a source;
        # it may not claim the source exists or that the run may act on it. The
        # runtime decides that against the real roster, the same way the
        # catalog lane's datasetId has to come from catalog.search.
        source_id = raw.get("sourceId")
        resource_id = raw.get("resourceId")
        if source_id is not None or resource_id is not None:
            source_text = _bounded_str(source_id, _CANDIDATE_NAME_MAX_CHARS)
            resource_text = _bounded_str(resource_id, _CANDIDATE_NAME_MAX_CHARS)
            if source_text is None or resource_text is None:
                return None  # half a coordinate is not a coordinate
            row["sourceId"] = source_text
            row["resourceId"] = resource_text
    return row


def _parse_dataset_candidates(raw: object) -> dict | None:
    """The dev/50 two-lane suggestions part (docs/06). Informational rows —
    selection, multi-select, and confirmation live client-side; a malformed
    row invalidates the whole block (fail-open to text, the T2 rule). A
    free-text field over its bound is no malformed row: it is cut on a word
    (:func:`_fitted_text`). A list whose every fit is written from 0 to 1, one
    at least between them, writes shares of 100 (0.9 is 90); 1 alone is 1."""
    if not isinstance(raw, dict):
        return None
    lanes_raw = raw.get("lanes")
    if not isinstance(lanes_raw, dict):
        return None
    lanes: dict = {}
    total = 0
    for lane in _CANDIDATE_LANES:
        rows_raw = lanes_raw.get(lane, [])
        if not isinstance(rows_raw, list) or len(rows_raw) > _CANDIDATES_MAX_ROWS_PER_LANE:
            return None
        rows = []
        for row_raw in rows_raw:
            row = _parse_candidate_row(row_raw, lane)
            if row is None:
                return None
            rows.append(row)
        lanes[lane] = rows
        total += len(rows)
    if total == 0:
        return None
    fits = [row["fit"] for rows in lanes.values() for row in rows if "fit" in row]
    shares = all(fit["score"] <= 1 for fit in fits) and any(0 < fit["score"] < 1 for fit in fits)
    for fit in fits:
        fit["score"] = round(fit["score"] * (100 if shares else 1))
    return {"type": "datasetCandidates", "lanes": lanes}


#: What a row of an endpoint of the Discovery Catalog says beside the other
#: rows' fields: what its request answers with (``tiles``), and where it lies:
#: west, south, east and north, in degrees.
ENDPOINT_FIELDS = ("returns", "bounds")


def is_endpoint(row: object) -> bool:
    """Whether *row* (a search's, a card's, a pick, or what a pick started) is
    of an endpoint of the Discovery Catalog: a resource whose files its service
    is asked for as they are used. Adding one to the Data Catalog downloads
    nothing, so nothing said of it speaks of a download. The runtime writes
    what tells one, from the source's manifest, never the model
    (``acquire._mint_row_acquirable``)."""
    return isinstance(row, dict) and bool(row.get("returns"))


def endpoint_fields(row: dict | None) -> dict:
    """The :data:`ENDPOINT_FIELDS` of *row*, for a row made from it; empty for
    a row of no endpoint."""
    return {key: row[key] for key in ENDPOINT_FIELDS if row.get(key) is not None} if is_endpoint(row) else {}


#: The fit a candidate row needs to be offered: a row its finder rates under it
#: is no source of the node's data (the map's context, a neighbour of the data),
#: and is never offered as one. A row with no fit is kept: the floor is the
#: finder's own rating, and it gave none.
CANDIDATE_MIN_FIT = 50


def _fit_score(row: object) -> float | None:
    """The fit score *row* carries, or None when it carries none."""
    fit = row.get("fit") if isinstance(row, dict) else None
    score = fit.get("score") if isinstance(fit, dict) else None
    return float(score) if isinstance(score, (int, float)) else None


def _under_the_fit_floor(row: object) -> bool:
    score = _fit_score(row)
    return score is not None and score < CANDIDATE_MIN_FIT


def drop_under_the_fit_floor(part: dict) -> int:
    """Take the rows of the candidates *part* rated under
    :data:`CANDIDATE_MIN_FIT` out of its lanes. Returns how many went."""
    dropped = 0
    lanes = part.get("lanes") or {}
    for lane, rows in lanes.items():
        if isinstance(rows, list):
            kept = [row for row in rows if not _under_the_fit_floor(row)]
            dropped += len(rows) - len(kept)
            lanes[lane] = kept
    return dropped


#: What can be done with a candidate row, best first: Curio downloads it (or
#: adds it, an endpoint), code fetches it, the dataflow holds it, the Data
#: Catalog holds it, a person downloads it from a portal's page, or nothing is
#: known of it. The external rows' access is the probe's
#: (``verify.classify_access``).
_ROW_RANKS = {"downloadable": 0, "fetchable": 1, "installed": 2, "catalog": 3, "manual-download": 4}
_UNKNOWN_RANK = 5


def _row_rank(lane: str, row: dict) -> int:
    if lane == "catalog":
        return _ROW_RANKS["installed" if row.get("installed") else "catalog"]
    if row.get("acquirable"):
        return _ROW_RANKS["downloadable"]
    return {"fetchable": _ROW_RANKS["fetchable"], "manual-download": _ROW_RANKS["manual-download"]}.get(
        str(row.get("access") or ""), _UNKNOWN_RANK,
    )


def _row_order(lane: str, row: dict) -> tuple[int, float]:
    """Where *row* of *lane* goes: by its rank, then its fit, highest first,
    a row with no fit after every row with one."""
    score = _fit_score(row)
    return _row_rank(lane, row), -score if score is not None else 1.0


def rank_candidates(part: dict) -> None:
    """Order the rows of the candidates *part* by what can be done with them
    (:data:`_ROW_RANKS`), then by their fit, and name its lanes best first,
    the lane that holds the best row first (``laneOrder``), each lane keeping
    its own rows; and the card's one list across its lanes, by the same rule
    (``rowOrder``, ``[lane, index]`` of each row, best first), which the card
    draws its rows in. Runs once a card's rows are probed, so their access and
    whether Curio downloads them are known."""
    lanes = part.get("lanes") or {}
    best: dict[str, int] = {}
    for lane in _CANDIDATE_LANES:
        rows = lanes.get(lane)
        if isinstance(rows, list) and rows:
            rows.sort(key=lambda row, lane=lane: _row_order(lane, row))
            best[lane] = _row_rank(lane, rows[0])
    part["laneOrder"] = sorted(
        _CANDIDATE_LANES, key=lambda lane: (best.get(lane, _UNKNOWN_RANK + 1), _CANDIDATE_LANES.index(lane)),
    )
    every = [
        (_row_order(lane, row), _CANDIDATE_LANES.index(lane), index, lane)
        for lane in _CANDIDATE_LANES
        if isinstance(lanes.get(lane), list)
        for index, row in enumerate(lanes[lane])
        if isinstance(row, dict)
    ]
    part["rowOrder"] = [[lane, index] for _order, _lane_at, index, lane in sorted(every)]


def _field_error(where: str, value: object, max_chars: int) -> str | None:
    """A precise, model-correctable description of what is wrong, or None."""
    if not isinstance(value, str):
        return agent_text.message("plan.field-not-string", where=where)
    text = value.strip()
    if not text:
        return agent_text.message("plan.field-empty", where=where)
    if len(text) > max_chars:
        return agent_text.message("plan.field-too-long", where=where, count=len(text), max_chars=max_chars)
    return None


def _parse_removal_list(
    raw: object, key: str, max_entries: int, errors: list[str],
    max_chars: int = _PLAN_REMOVAL_ID_MAX_CHARS,
) -> list[str]:
    """A bounded, deduplicated list of existing-element ids (dev/59), each at
    most *max_chars* long. Existence against the saved spec is the MINT's
    check, not the grammar's."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        errors.append(agent_text.message("plan.removal-not-list", key=key))
        return []
    if len(raw) > max_entries:
        errors.append(agent_text.message("plan.removal-too-many", key=key, count=len(raw), max_entries=max_entries))
        return []
    out: list[str] = []
    seen: set[str] = set()
    for i, value in enumerate(raw):
        err = _field_error(f"{key}[{i}]", value, max_chars)
        if err:
            errors.append(err)
            continue
        entry = str(value).strip()
        if entry in seen:
            errors.append(agent_text.message("plan.removal-duplicate", key=key, i=i, entry=repr(entry)))
            continue
        seen.add(entry)
        out.append(entry)
    return out


def _parse_dataflow_plan_verbose(raw: object) -> tuple[dict | None, list[str]]:
    """The dev/52 typed plan part (DR-1), with field-level errors (dev/54)
    and the dev/59 revision fields (``removeNodes``/``removeEdges``; edge
    endpoints may name existing nodes). The loop feeds errors back so an
    imperfect first attempt self-corrects.
    Returns ``(plan, [])`` on success or ``(None, errors)``."""
    # Local import: this module is otherwise dependency-free (json + re), and
    # the packages domain owns all template knowledge (`ADR-AG-007`).
    from utk_curio.backend.app.agents.domain import plan_scenarios
    from utk_curio.backend.app.packages import service as packages_services

    errors: list[str] = []
    if not isinstance(raw, dict):
        return None, [agent_text.message("plan.not-object")]
    err = _field_error("goal", raw.get("goal"), _PLAN_GOAL_MAX_CHARS)
    if err:
        errors.append(err)
    plan: dict = {"type": "dataflowPlan", "goal": str(raw.get("goal") or "").strip()}
    if raw.get("templateId") is not None:
        err = _field_error("templateId", raw.get("templateId"), _PLAN_TEMPLATE_ID_MAX_CHARS)
        if err:
            errors.append(err)
        else:
            plan["templateId"] = str(raw.get("templateId")).strip()
    # dev/59: revision fields parse first — a remove-only plan is valid.
    remove_nodes = _parse_removal_list(raw.get("removeNodes"), "removeNodes", _PLAN_MAX_NODES, errors)
    remove_edges = _parse_removal_list(
        raw.get("removeEdges"), "removeEdges", _PLAN_MAX_EDGES, errors, _PLAN_EDGE_ID_MAX_CHARS,
    )
    nodes_raw = raw.get("nodes")
    if nodes_raw is None and (remove_nodes or remove_edges):
        nodes_raw = []  # a remove-only revision carries no new nodes
    edges_raw_probe = raw.get("edges")
    has_edges = isinstance(edges_raw_probe, list) and len(edges_raw_probe) > 0
    # #662: a plan may also only make scenarios of nodes the dataflow has.
    has_scenarios = isinstance(raw.get("scenarios"), list) and len(raw["scenarios"]) > 0
    if nodes_raw is None and (has_edges or has_scenarios):
        nodes_raw = []  # dev/112: an edge-only plan carries no new nodes
    if not isinstance(nodes_raw, list) or (
        not nodes_raw and not (remove_nodes or remove_edges or has_edges or has_scenarios)
    ):
        # dev/112: a plan may add nodes, add connections, or remove — any of
        # them. Refusing edge-only plans taught the model to invent filler
        # nodes "to make the plan valid".
        errors.append(
            agent_text.message("plan.changes-nothing")
        )
        nodes_raw = []
    elif len(nodes_raw) > _PLAN_MAX_NODES:
        errors.append(agent_text.message("plan.too-many-nodes", count=len(nodes_raw), max_nodes=_PLAN_MAX_NODES))
        nodes_raw = []
    nodes: list[dict] = []
    refs: set[str] = set()
    # Each title as it reads, with the scenario that selects its node, by
    # where it was first given: two nodes the plan titles alike in the same
    # scenario, or in none, cannot be told apart on its card or the canvas.
    # The card names a node of a scenario with its scenario.
    scenario_of = selection_scenarios(raw.get("scenarios"))
    titled: dict[tuple[str, str | None], str] = {}
    for i, node_raw in enumerate(nodes_raw):
        where = f"nodes[{i}]"
        if not isinstance(node_raw, dict):
            errors.append(agent_text.message("plan.node-not-object", where=where))
            continue
        node_errors = [
            e
            for e in (
                _field_error(f"{where}.ref", node_raw.get("ref"), _PLAN_REF_MAX_CHARS),
                _field_error(f"{where}.nodeType", node_raw.get("nodeType"), _PLAN_NODE_TYPE_MAX_CHARS),
                _field_error(f"{where}.title", node_raw.get("title"), _PLAN_TITLE_MAX_CHARS),
                _field_error(f"{where}.intent", node_raw.get("intent"), _PLAN_INTENT_MAX_CHARS),
            )
            if e
        ]
        if node_errors:
            errors.extend(node_errors)
            continue
        ref = str(node_raw["ref"]).strip()
        if ref in refs:
            errors.append(agent_text.message("plan.ref-reused", where=where, ref=repr(ref)))
            continue
        refs.add(ref)
        title = str(node_raw["title"]).strip()
        reads = (labels.title_key(title), labels.scenario_key(scenario_of.get(ref)))
        if reads in titled:
            errors.append(agent_text.message("plan.title-reused", where=where, title=repr(title), first=titled[reads]))
            continue
        titled[reads] = where
        node = {
            "ref": ref,
            # Canonicalise at the BOUNDARY (memo dev/93 D3). A node type has
            # three legal spellings and the model is handed the versioned one
            # by its own run context, its graph, and the runtime's proposal
            # previews; normalising here — the single place a plan is first
            # read — means the stored proposal, its pinned shape digest, and
            # BOTH apply-time re-checks compare canonical to canonical by
            # construction. Adding @-stripping at each call site instead would
            # leave the next one for the next person to find, which is exactly
            # how the dev/90 A14 fix missed this path.
            "nodeType": packages_services.canonical_template_id(
                node_raw["nodeType"]
            ),
            "title": str(node_raw["title"]).strip(),
            "intent": str(node_raw["intent"]).strip(),
        }
        node_content = node_raw.get("content")
        if node_content is not None:
            # An object or an array is the JSON document it is, as its text,
            # as node.create and node.content.write read one: the mint then
            # judges a planned node's content alike, whichever way it came.
            if not isinstance(node_content, str):
                node_content = document_text(node_content)
            if node_content is None:
                errors.append(agent_text.message("plan.node-content-not-string", where=where))
            elif len(node_content) > PROPOSAL_CONTENT_MAX_CHARS:
                errors.append(
                    agent_text.message(
                        "plan.node-content-too-long", where=where, count=len(node_content),
                        proposal_content_max_chars=PROPOSAL_CONTENT_MAX_CHARS,
                    )
                )
            else:
                node["content"] = node_content
        node_expects = node_raw.get("expects")
        if node_expects is not None:
            err = _field_error(f"{where}.expects", node_expects, _PLAN_EXPECTS_MAX_CHARS)
            if err:
                errors.append(err)
                continue
            node["expects"] = str(node_expects).strip()
        widget_errors = _plan_node_widgets(node, node_raw.get("widgets"), where)
        if widget_errors:
            errors.extend(widget_errors)
            continue
        setting_errors = _plan_node_settings(node, node_raw, where)
        if setting_errors:
            errors.extend(setting_errors)
            continue
        nodes.append(node)
    plan["nodes"] = nodes
    edges_raw = raw.get("edges", [])
    if not isinstance(edges_raw, list):
        errors.append(agent_text.message("plan.edges-not-list"))
        edges_raw = []
    elif len(edges_raw) > _PLAN_MAX_EDGES:
        errors.append(agent_text.message("plan.too-many-edges", count=len(edges_raw), max_edges=_PLAN_MAX_EDGES))
        edges_raw = []
    edges: list[dict] = []
    seen_edges: set[tuple[str, str, str, str, str, str]] = set()
    removed = set(remove_nodes)
    for i, edge_raw in enumerate(edges_raw):
        where = f"edges[{i}]"
        if not isinstance(edge_raw, dict):
            errors.append(agent_text.message("plan.edge-not-object", where=where))
            continue
        src, dst = edge_raw.get("from"), edge_raw.get("to")
        endpoint_errors = []
        for label, value in (("from", src), ("to", dst)):
            # dev/59: an endpoint outside the plan refs names an EXISTING
            # node — its existence is the mint's spec check; the grammar
            # verifies the string shape and that it isn't a removal victim.
            err = _field_error(f"{where}.{label}", value, _PLAN_REMOVAL_ID_MAX_CHARS)
            if err:
                endpoint_errors.append(err)
            elif str(value).strip() in removed:
                endpoint_errors.append(
                    agent_text.message("plan.edge-endpoint-removed", where=where, label=label, value=repr(value))
                )
        if endpoint_errors:
            errors.extend(endpoint_errors)
            continue
        to_handle_raw = edge_raw.get("toHandle")
        to_handle = None
        if to_handle_raw is not None:
            err = _field_error(f"{where}.toHandle", to_handle_raw, _PLAN_TO_HANDLE_MAX_CHARS)
            if err:
                errors.append(err)
                continue
            to_handle = str(to_handle_raw).strip()
        kind_raw = edge_raw.get("kind", edge_raw.get("type"))
        kind = "data"
        if kind_raw is not None:
            kind_norm = str(kind_raw).strip().lower()
            if kind_norm not in PLAN_EDGE_KINDS:
                errors.append(
                    agent_text.message(
                        "plan.edge-kind-unknown", where=where, kind_raw=repr(kind_raw),
                        plan_edge_kinds=", ".join(repr(k) for k in PLAN_EDGE_KINDS),
                    )
                )
                continue
            kind = kind_norm
        if kind == "interaction" and to_handle:
            errors.append(
                agent_text.message("plan.interaction-edge-to-handle", where=where)
            )
            continue
        # The views an interaction edge names at each end, an Autark node of
        # several views' dot (in/out@<id>); a data edge names none.
        views: dict[str, str] = {}
        view_errors = []
        for field in ("fromView", "toView"):
            raw_view = edge_raw.get(field)
            if raw_view is None:
                continue
            err = _field_error(f"{where}.{field}", raw_view, _PLAN_VIEW_MAX_CHARS)
            if err:
                view_errors.append(err)
            else:
                views[field] = str(raw_view).strip()
        if view_errors:
            errors.extend(view_errors)
            continue
        if views and kind != "interaction":
            errors.append(agent_text.message("plan.data-edge-view", where=where))
            continue
        src, dst = str(src).strip(), str(dst).strip()
        if src == dst:
            errors.append(agent_text.message("plan.edge-to-itself", where=where, src=repr(src)))
            continue
        # dev/125: the duplicate key includes the KIND. dev/112 §6 decided a
        # (from,to) pair was a duplicate whatever its kind; the shipped corpus
        # disproves it, because `docs/examples/dataflows/interaction-vega.json` (and
        # the three other linked-view examples) carry BOTH a data edge and an
        # Interaction edge between the same data-pool and visualization: the
        # pool feeds the chart, and the interaction edge carries the chart's
        # selections to the pool. Keying on the pair alone made those graphs
        # unproposable, so the eight interaction fixtures scored 0 with the
        # whole plan refused. #576: the key includes the circle an edge names,
        # too. One node may feed both inputs of another, as example 25's
        # neighborhoods feed both circles of a Spatial Join; the same circle
        # twice is still a duplicate. And the views an interaction edge names:
        # two edges between the same nodes on two views of one carry two
        # views' selections.
        edge_key = (src, dst, kind, to_handle or "", views.get("fromView", ""), views.get("toView", ""))
        if edge_key in seen_edges:
            if views:
                errors.append(
                    agent_text.message(
                        "plan.interaction-edge-duplicate", where=where, src=repr(src), dst=repr(dst),
                        from_view=repr(views["fromView"]) if "fromView" in views else "none",
                        to_view=repr(views["toView"]) if "toView" in views else "none",
                    )
                )
            else:
                errors.append(
                    agent_text.message(
                        "plan.edge-duplicate", where=where, src=repr(src), dst=repr(dst), kind=kind,
                        on_handle=f" on {to_handle!r}" if to_handle else "",
                    )
                )
            continue
        seen_edges.add(edge_key)
        edge_entry = {"from": src, "to": dst}
        if to_handle:
            # Present only when named — additive plans stay byte-identical.
            edge_entry["toHandle"] = to_handle
        if kind != "data":
            edge_entry["kind"] = kind  # dev/112: data stays byte-absent
        # Present only when named, as toHandle.
        edge_entry.update(views)
        edges.append(edge_entry)
    plan["edges"] = edges
    if not errors:
        # #662: named selections and duplicates; a duplicate's copies join the
        # plan's nodes and edges here, so the plan's card names each of them.
        errors.extend(plan_scenarios.parse_scenarios(
            raw.get("scenarios"), plan, removed, _field_error, _PLAN_REF_MAX_CHARS,
        ))
        if len(plan["nodes"]) > _PLAN_MAX_NODES or len(plan["edges"]) > _PLAN_MAX_EDGES:
            errors.append(
                agent_text.message(
                    "plan.too-big-with-copies", nodes=len(plan['nodes']), edges=len(plan['edges']),
                    max_nodes=_PLAN_MAX_NODES, max_edges=_PLAN_MAX_EDGES,
                )
            )
    # dev/59: keys present only when used — additive plans stay byte-identical.
    if remove_nodes:
        plan["removeNodes"] = remove_nodes
    if remove_edges:
        plan["removeEdges"] = remove_edges
    if errors:
        return None, errors
    return plan, []


def selection_scenarios(raw: object) -> dict[str, str]:
    """Each node a plan's selections name, a ref or an existing node's id, to
    the name of the scenario that selects it, which the plan's card names it
    with. Read from the scenarios as they come: on a plan as the model wrote
    it, a duplicate names no nodes, and its copies come later; on a parsed
    plan, a duplicate's entry names its copies, which the title checks pass
    over (each copy takes its original's title, and its original answers for
    it). An addition's nodes are named by the scenario on the canvas it puts
    them in: by its name once the mint found it, else as the plan names it.
    An entry that is no selection, or not one that reads, names nothing here,
    and the scenarios' own check says why."""
    named: dict[str, str] = {}
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("nodes"), list):
            continue
        name = entry.get("name") if isinstance(entry.get("name"), str) else entry.get("scenario")
        if not isinstance(name, str):
            continue
        for member in entry["nodes"]:
            if isinstance(member, str) and member.strip():
                named.setdefault(member.strip(), name.strip())
    return named


def titles_taken(plan: dict, kept: Mapping[str, str], kept_scenarios: Mapping[str, str]) -> list[str]:
    """Why each node *plan* adds cannot be told apart from a node the dataflow
    keeps, as the plan's card names both: *kept* is each kept node's name by
    its id, as the card names it (its title, else its template's label,
    ``labels.node_label``), the nodes the plan removes left out, each read in
    its scenario as the dataflow holds it now (*kept_scenarios*), as the card
    reads it, and, when it is in none, in the one the plan selects it into
    too, as the canvas holds it once the plan lands (a node another scenario
    holds is the scenarios' check's to refuse); a new node is read by its
    title, in the scenario the plan selects it into. A duplicate's copies
    take their originals' titles, and their originals answer for them."""
    in_plan = selection_scenarios(plan.get("scenarios"))
    by_key: dict[tuple[str, str | None], str] = {}
    for node_id, name in kept.items():
        if not labels.title_key(name):
            continue
        held = kept_scenarios.get(node_id)
        for scenario in [held] if held or node_id not in in_plan else [None, in_plan[node_id]]:
            by_key.setdefault((labels.title_key(name), labels.scenario_key(scenario)), node_id)
    taken = []
    for i, node in enumerate(plan.get("nodes") or []):
        key = (labels.title_key(node.get("title")), labels.scenario_key(in_plan.get(node.get("ref"))))
        node_id = None if node.get("copyOf") else by_key.get(key)
        if node_id is not None:
            taken.append(agent_text.message("plan.title-taken", where=f"nodes[{i}]", title=repr(node.get("title")),
                                            node=repr(node_id)))
    return taken


def _plan_node_widgets(node: dict, raw: object, where: str) -> list[str]:
    """#662: a planned node's widgets, set on *node* as written (absent when
    it has none), or the errors. The mint sets them over its template's
    widgets (``widget_grammar.template_problems``, ``set_over``)."""
    from utk_curio.backend.app.agents.domain import widget_grammar

    widgets, problems = widget_grammar.read_widgets(raw, f"{where}.widgets")
    if problems:
        return problems
    if widgets:
        node["widgets"] = widgets
    return []


def _plan_node_settings(node: dict, node_raw: dict, where: str) -> list[str]:
    """A planned node's settings, set on *node* (each absent when it sets
    none), or the errors: a Data Pool's conflict modes, a Simple View's image
    column (``node_settings``). Which template takes one is the mint's
    question: the grammar knows no roster."""
    from utk_curio.backend.app.agents.domain import node_settings

    settings, problems = node_settings.parse(node_raw, where)
    node.update(settings)
    return problems


def _parse_dataflow_plan(raw: object) -> dict | None:
    """Strict-parse contract (the T2 rule): valid plan or None — the verbose
    sibling carries the correction detail (dev/54)."""
    plan, errors = _parse_dataflow_plan_verbose(raw)
    return plan if not errors else None


def parse_dataflow_plan_verbose(raw: object) -> tuple[dict | None, list[str]]:
    """Public verbose plan parse (dev/55): the mint validates the plan's
    toolRequest form with the same field-level errors the correction rounds
    feed back."""
    return _parse_dataflow_plan_verbose(raw)


# Any fenced block, any info string ("json", "", "curio.v1", …), any position.
_FENCE_RE = re.compile(r"```[A-Za-z0-9.\-]*\n(.*?)\n```", re.DOTALL)


def extract_plan_attempt(reply: str) -> tuple[str, object]:
    """Fence-agnostic plan-attempt recognition (dev/56) — consulted only by
    the plan handler for plan-granted agents, and only after the terminal
    curio.v1 tail paths found nothing.

    Scans every fenced block (models emit ```json / bare fences, often
    mid-reply with prose after) for a plan payload: ``{"dataflowPlan": …}``,
    the toolRequest form, or the bare plan object — additive OR remove-only
    (dev/59's ``removeNodes``/``removeEdges`` carry no ``nodes`` key, dev/61).
    Returns ``(reply_with_the_block_stripped, payload)`` where payload is the
    raw plan dict, the unparseable block body (``str`` — so the JSON error
    still feeds back), or ``None`` when the reply carries no plan attempt.
    """
    if not isinstance(reply, str) or "```" not in reply:
        return reply, None
    for match in reversed(list(_FENCE_RE.finditer(reply))):
        body = match.group(1)
        marked = (
            "dataflowPlan" in body
            or "dataflow.plan.write" in body
            or '"removeNodes"' in body
            or '"removeEdges"' in body
        )
        bare_shape = '"goal"' in body and '"nodes"' in body
        if not marked and not bare_shape:
            continue
        if len(body.encode("utf-8")) > PLAN_TAIL_MAX_BYTES:
            continue
        stripped = (reply[: match.start()] + reply[match.end() :]).strip()
        try:
            payload = json.loads(body)
        except (ValueError, TypeError):
            if marked:
                return stripped, body  # a plan-ish block with broken JSON: diagnose it
            continue  # a broken unmarked block is too ambiguous to claim
        if not isinstance(payload, dict):
            continue
        if "dataflowPlan" in payload:
            return stripped, payload["dataflowPlan"]
        req = payload.get("toolRequest")
        if isinstance(req, dict) and req.get("tool") == "dataflow.plan.write":
            params = req.get("params") or {}
            return stripped, params.get("dataflowPlan", params)
        if ("goal" in payload and "nodes" in payload) or (
            "removeNodes" in payload or "removeEdges" in payload
        ):
            # The bare plan object itself — a remove-only payload missing
            # ``goal`` is still claimed so the verbose parser's field error
            # feeds the corrective round instead of the block leaking.
            return stripped, payload
    return reply, None


def plan_tail_diagnosis(tail_body: str | None) -> list[str] | None:
    """Classify a terminal tail body as a plan attempt (dev/54).

    ``None`` — not a plan attempt (no ``dataflowPlan`` mention, or a valid
    non-plan payload): generic fail-open applies untouched. ``[]`` — a valid
    plan. ``[errors]`` — a plan attempt with correctable problems, JSON
    breakage included: exactly what the corrective round feeds back.
    """
    if not isinstance(tail_body, str) or not any(
        marker in tail_body
        for marker in ("dataflowPlan", "dataflow.plan.write", '"removeNodes"', '"removeEdges"')
    ):
        return None
    try:
        payload = json.loads(tail_body)
    except (ValueError, TypeError) as exc:
        return [agent_text.message("plan.block-not-json", exc=exc)]
    if not isinstance(payload, dict) or "dataflowPlan" not in payload:
        return None
    _, errors = _parse_dataflow_plan_verbose(payload["dataflowPlan"])
    return errors


#: The keys a request block wraps its request in: a tool's, then a delegation's.
REQUEST_KEYS = ("toolRequest", "delegateRequest")


def tool_tail_diagnosis(tail_body: str | None) -> list[str] | None:
    """Classify a terminal tail body as a request attempt (#245): a
    ``toolRequest``, or a ``delegateRequest`` the same way.

    The ``plan_tail_diagnosis`` twin, and the same three-way contract:
    ``None``: not a request attempt, so generic fail-open applies untouched;
    ``[]``: a valid request; ``[errors]``: a request attempt with correctable
    problems, JSON breakage included, which is exactly what the corrective
    round feeds back.
    """
    if not isinstance(tail_body, str) or not any(f'"{key}"' in tail_body for key in REQUEST_KEYS):
        return None
    try:
        payload = json.loads(tail_body)
    except (ValueError, TypeError) as exc:
        return [agent_text.message("request.block-not-json", exc=exc)]
    if not isinstance(payload, dict):
        return None
    if "toolRequest" in payload:
        _, errors = parse_tool_request_verbose(payload["toolRequest"])
        return errors
    if "delegateRequest" in payload:
        _, errors = parse_delegate_request_verbose(payload["delegateRequest"])
        return errors
    return None


def extract_tool_request_attempt(reply: str) -> tuple[str, object]:
    """Fence-agnostic toolRequest recognition (#245) — the dev/56 treatment
    plans already get, applied to tool requests.

    Consulted only after the terminal curio.v1 paths found nothing. Live
    models put the block in a ```json fence, or follow it with a closing
    sentence, either of which demotes a perfectly good request to inert text —
    and for a mutate tool that text is a whole source file rendered as chat.

    Scans every fenced block for a request payload: ``{"toolRequest": …}`` or
    the bare ``{"tool": …, "params": {…}}`` object, and a delegation's
    ``{"delegateRequest": …}``, which keeps its wrapper so the caller knows it
    for one. Returns ``(reply_with_the_block_stripped, payload)`` where payload
    is the raw request dict, the unparseable block body (``str``, so the JSON
    error still feeds back), or ``None`` when the reply carries no request
    attempt. The caller owns the grant check: this is grammar, not authority.
    """
    if not isinstance(reply, str) or "```" not in reply:
        return reply, None
    for match in reversed(list(_FENCE_RE.finditer(reply))):
        body = match.group(1)
        marked = any(f'"{key}"' in body for key in REQUEST_KEYS)
        if not marked and '"tool"' not in body:
            continue
        if len(body.encode("utf-8")) > PLAN_TAIL_MAX_BYTES:
            continue
        stripped = (reply[: match.start()] + reply[match.end():]).strip()
        try:
            payload = json.loads(body)
        except (ValueError, TypeError):
            if marked:
                return stripped, body  # a request-ish block with broken JSON
            continue  # a broken unmarked block is too ambiguous to claim
        if not isinstance(payload, dict):
            continue
        if isinstance(payload.get("toolRequest"), dict):
            return stripped, payload["toolRequest"]
        if isinstance(payload.get("delegateRequest"), dict):
            return stripped, {"delegateRequest": payload["delegateRequest"]}
        # The wrapper-less form: a bare request object. Claimed only on the
        # full shape, so a chatty JSON block never parses as one by accident.
        if isinstance(payload.get("tool"), str) and isinstance(payload.get("params"), dict):
            return stripped, payload
    return reply, None


def parse_delegate_request_verbose(raw: object) -> tuple[dict | None, list[str]]:
    """Validate one ``delegateRequest`` payload, naming what is wrong: the
    sibling :func:`parse_tool_request_verbose` has for tools. A native
    ``delegate`` call reads the errors back, and a block the reply's parts do
    not take gets them in a correction round, as a tool request's block does
    (``tool_rounds._handle_tool_reply``)."""
    if not isinstance(raw, dict):
        return None, [agent_text.message("request.delegate-not-object")]
    capability = raw.get("capability")
    if not (isinstance(capability, str) and tool_names.CAPABILITY_ID_RE.match(capability)):
        return None, [agent_text.message("request.delegate-capability-not-an-id")]
    inputs = raw.get("inputs", {})
    if not isinstance(inputs, dict):
        return None, [agent_text.message("request.delegate-inputs-not-object")]
    budget = (
        PLAN_TAIL_MAX_BYTES  # dev/90 A6: authoring inputs = a look spec + findings
        if capability in PACKAGE_AUTHORING_CAPABILITIES
        else _DELEGATE_INPUTS_MAX_BYTES
    )
    try:
        size = len(json.dumps(inputs).encode("utf-8"))
    except (TypeError, ValueError) as exc:
        return None, [agent_text.message("request.delegate-inputs-not-json", exc=exc)]
    if size > budget:
        return None, [agent_text.message("request.delegate-inputs-too-big", size=size, budget=budget)]
    return {"type": "delegateRequest", "capability": capability, "inputs": inputs}, []


def _parse_delegate_request(raw: object) -> dict | None:
    request, errors = parse_delegate_request_verbose(raw)
    return request if not errors else None


#: The keys of a block that only shows something, and asks for nothing.
_SHOWN_KEYS = frozenset({"suggestedPrompts", "cards", reports.TYPE})
#: Every key of a block.
_BLOCK_KEYS = _SHOWN_KEYS | {"dataflowPlan", "datasetCandidates", *REQUEST_KEYS}


def _mended(body: str) -> dict | None:
    """What a *body* that is no JSON holds when it misses only its last
    bracket, as models leave it out of a block that ends in a list; None when
    it is broken otherwise, when one part would hold another's key, since the
    bracket it misses is then an earlier one, or when it does more than show
    something (:data:`_SHOWN_KEYS`): a request and a plan are asked for again,
    with what is wrong with them, and candidates are :func:`candidates_blocks`'
    to read."""
    try:
        payload = json.loads(body + "}")
    except ValueError:
        return None
    named = {key for key in _BLOCK_KEYS if f'"{key}"' in body}
    return payload if isinstance(payload, dict) and set(payload) == named and named <= _SHOWN_KEYS else None


def parse_parts(body: str) -> list[dict] | None:
    """Validate a tail body into typed parts, or ``None`` when the whole block
    is invalid (bad JSON, but for what :func:`_mended` reads, over bounds, a
    malformed known part, or nothing usable). Unknown top-level keys are
    ignored (forward tolerance), but a *known* key that fails its contract
    invalidates the block (fail-open to text beats attaching half-validated
    content).

    Request rules (dev/41, dev/48): a ``proposal`` key is **runtime-emitted
    only** — a model that writes one invalidates the block (fail-open; the
    review flow can never be spoofed from the tail). A valid ``toolRequest``
    or ``delegateRequest`` is exclusive: a request turn is a request turn, so
    other parts alongside it are dropped — and both requests in one tail is
    an invalid block (one request per reply).
    """
    if not isinstance(body, str):
        return None
    body_bytes = len(body.encode("utf-8"))
    if body_bytes > TAIL_MAX_BYTES:
        # Plans get their own budget (dev/52; the toolRequest form too,
        # dev/55): the classic cap was sized for prompts/tool requests. The
        # substring check bounds json.loads cost before parsing; the
        # payload-key check below closes the loophole. #245 adds the
        # content-class node tools, whose params carry a node's source.
        if body_bytes > PLAN_TAIL_MAX_BYTES or (
            '"dataflowPlan"' not in body
            and not any(f'"{tool}"' in body for tool in _BIG_TAIL_TOOLS)
            and not _CALLS_A_PACKAGES_TOOL.search(body)
            # dev/90 A6: authoring delegations carry look specs + findings.
            and not ('"delegateRequest"' in body and any(
                f'"{capability}"' in body
                for capability in PACKAGE_AUTHORING_CAPABILITIES))
            # #356: a full two-lane candidates block, on its own smaller budget.
            and not ('"datasetCandidates"' in body
                     and body_bytes <= CANDIDATES_TAIL_MAX_BYTES)
            # An agent's report, on its own budget too.
            and not ('"report"' in body and body_bytes <= reports.TAIL_MAX_BYTES)
        ):
            return None
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        payload = _mended(body)
    if not isinstance(payload, dict):
        return None
    if body_bytes > TAIL_MAX_BYTES and "dataflowPlan" not in payload:
        req = payload.get("toolRequest")
        delegate_req = payload.get("delegateRequest")
        big_tool = isinstance(req, dict) and (req.get("tool") in _BIG_TAIL_TOOLS or _of_a_package(req.get("tool")))
        big_delegate = (isinstance(delegate_req, dict)  # dev/90 A6
                        and delegate_req.get("capability") in PACKAGE_AUTHORING_CAPABILITIES)
        # Checked on the PARSED payload, so a padded param that merely mentions
        # datasetCandidates cannot ride this budget - only a real top-level block.
        big_candidates = ("datasetCandidates" in payload  # #356
                          and body_bytes <= CANDIDATES_TAIL_MAX_BYTES)
        big_report = reports.TYPE in payload and body_bytes <= reports.TAIL_MAX_BYTES
        if not (big_tool or big_delegate or big_candidates or big_report):
            return None  # the enlarged budget is for plan/draft/authoring payloads only
        # A content-class tool's enlarged tail is spent on its CONTENT FIELD;
        # parse_tool_request_verbose still holds every other param to the
        # classic cap, so a padded non-content param cannot ride it (#245).
    if any(key in payload for key in ("proposal", "proposals", "change", "changes")):
        return None  # runtime parts, never accepted from the model (memo dev/41 §4.1)
    if "toolRequest" in payload and "delegateRequest" in payload:
        return None  # one request per reply (memo dev/48)
    if "toolRequest" in payload:
        request = _parse_tool_request(payload["toolRequest"])
        if request is None:
            return None
        return [request]
    if "delegateRequest" in payload:
        request = _parse_delegate_request(payload["delegateRequest"])
        if request is None:
            return None
        return [request]
    parts: list[dict] = []
    if "dataflowPlan" in payload:
        plan = _parse_dataflow_plan(payload["dataflowPlan"])
        if plan is None:
            return None
        parts.append(plan)
    if "datasetCandidates" in payload:
        candidates = _parse_dataset_candidates(payload["datasetCandidates"])
        if candidates is None:
            return None
        parts.append(candidates)
    if "cards" in payload:
        cards_raw = payload["cards"]
        if not isinstance(cards_raw, list) or len(cards_raw) > _MAX_CARDS:
            return None
        for raw in cards_raw:
            card = _parse_card(raw)
            if card is None:
                return None
            parts.append(card)
    if reports.TYPE in payload:
        report = reports.parse(payload[reports.TYPE])
        if report is None:
            return None
        parts.append(report)
    if "suggestedPrompts" in payload:
        prompts = _parse_suggested_prompts(payload["suggestedPrompts"])
        if prompts is None:
            return None
        parts.append(prompts)
    if not parts or len(parts) > MAX_PARTS:
        return None
    return parts


_REQUEST_TYPES = ("toolRequest", "delegateRequest")
#: The parts that ask the turn for something.
_ASKING_TYPES = (*_REQUEST_TYPES, "dataflowPlan")
#: The parts a reply shows something in beside its words, whatever else it
#: does: a list of data to pick from, and a card.
CARD_TYPES = ("datasetCandidates", "card")
_ANY_BLOCK_RE = re.compile(r"```curio\.v1[ \t]*\n(.*?)\n?```", re.DOTALL)


def _call_identity(kind: str, name: object, args: object) -> tuple | None:
    """A call's kind, its tool or capability, and its arguments as JSON."""
    try:
        return kind, name, json.dumps(args, sort_keys=True)
    except (TypeError, ValueError):
        return None


def request_identity(request: object) -> tuple | None:
    """The identity of a request part the turn ran (``toolRequest`` or
    ``delegateRequest``): its kind, its tool or capability, and its params or
    inputs."""
    if not isinstance(request, dict):
        return None
    if request.get("type") == "toolRequest":
        return _call_identity("toolRequest", request.get("tool"), request.get("params") or {})
    if request.get("type") == "delegateRequest":
        return _call_identity("delegateRequest", request.get("capability"), request.get("inputs") or {})
    return None


def _block_identity(payload: object) -> tuple | None:
    """The identity of the call a block's JSON holds, as
    :func:`request_identity` gives a request part's, or None."""
    if not isinstance(payload, dict):
        return None
    request, delegation = payload.get("toolRequest"), payload.get("delegateRequest")
    if isinstance(request, dict):
        return _call_identity("toolRequest", request.get("tool"), request.get("params") or {})
    if isinstance(delegation, dict):
        return _call_identity("delegateRequest", delegation.get("capability"), delegation.get("inputs") or {})
    if isinstance(payload.get("tool"), str) and isinstance(payload.get("params"), dict):
        return _call_identity("toolRequest", payload["tool"], payload["params"])
    return None


def without_copies_of(text: str, ran: list) -> str:
    """*text* without its blocks in Curio's own fence that are copies of a
    call the turn ran (*ran*, the request parts it ran): a model that writes
    its call twice, mid-reply and as the block that runs, keeps no word of a
    call that ran, so :func:`calls_in_curio_blocks` counts only calls that
    did not."""
    ran_ids = {identity for identity in (request_identity(request) for request in ran or ()) if identity}
    if not ran_ids or not text:
        return text
    pieces: list[str] = []
    at = 0
    for match in _ANY_BLOCK_RE.finditer(text):
        try:
            payload = json.loads(match.group(1))
        except (ValueError, TypeError):
            continue
        if _block_identity(payload) in ran_ids:
            pieces.append(text[at:match.start()].strip())
            at = match.end()
    if at == 0:
        return text
    pieces.append(text[at:].strip())
    return "\n\n".join(piece for piece in pieces if piece)


def calls_in_curio_blocks(text: str) -> list[str | None]:
    """The tool calls and delegations *text* holds in Curio's own fence
    (``curio.v1``), the fence the protocol writes a request in, each by its
    tool or capability, None for one too broken to name. In the words a turn
    keeps, these are calls the runtime did not run: a request it runs,
    corrects or drops leaves the words. A call in any other fence, or bare,
    is none of these, but the model's own words, such as an example of how
    a tool is called. A block the words end inside, never closed (a
    delegated reply kept to its first 2,000 characters), counts when it
    names a request."""
    text = text or ""
    found: list[str | None] = []
    opened = text.rfind(TAIL_FENCE)
    if opened != -1 and "```" not in text[opened + len(TAIL_FENCE):]:
        if any(f'"{key}"' in text[opened:] for key in REQUEST_KEYS):
            found.append(None)
        text = text[:opened]
    for match in _ANY_BLOCK_RE.finditer(text):
        body = match.group(1)
        try:
            payload = json.loads(body)
        except (ValueError, TypeError):
            if any(f'"{key}"' in body for key in REQUEST_KEYS):
                found.append(None)
            continue
        if not isinstance(payload, dict):
            continue
        request, delegation = payload.get("toolRequest"), payload.get("delegateRequest")
        if isinstance(request, dict):
            found.append(request["tool"] if isinstance(request.get("tool"), str) else None)
        elif isinstance(delegation, dict):
            found.append(delegation["capability"] if isinstance(delegation.get("capability"), str) else None)
        elif "toolRequest" in payload or "delegateRequest" in payload:
            found.append(None)
        elif isinstance(payload.get("tool"), str) and isinstance(payload.get("params"), dict):
            found.append(payload["tool"])
    return found

# #269, #356: a datasetCandidates block that did not become a card. The model
# wrote XML, or a fence whose JSON breaks the contract (a bad row, too many
# rows, broken JSON), or the block beside a request, and the raw markup
# reached the chat. The rows' text still does; the tags, the fence and the
# JSON keys do not. Only a block that IS the candidates block counts: a
# request whose params mention the name, or prose naming it, stays as it is.
_CANDIDATES_FENCE_RE = re.compile(
    r"^```[A-Za-z0-9._-]*[ \t]*\n"
    r"(?P<body>\s*(?:\{\s*\"datasetCandidates\"|<datasetCandidates\b).*?)"
    r"(?:\n```[ \t]*(?=\n|\Z)|\Z)",
    re.DOTALL | re.MULTILINE | re.IGNORECASE,
)
# Outside a fence, and not inside a code span; an unclosed block (a reply cut
# off mid-list) runs to the end of the reply when more markup follows it.
_CANDIDATES_XML_RE = re.compile(
    r"(?<!`)<datasetCandidates\b[^>]*?"
    r"(?:/>|>(?:.*?</datasetCandidates\s*>|(?=.*?<[A-Za-z/]).*\Z))",
    re.DOTALL | re.IGNORECASE,
)
_JSON_TOKEN_RE = re.compile(r'"(?:[^"\\\n]|\\.)*"|[{}\[\]:]|[^\s"{}\[\]:,]+')
# A bare JSON value that is no text: a number, true, false, null.
_JSON_LITERAL_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null")
_XML_TOKEN_RE = re.compile(
    r"(?P<tag><(?P<close>/?)[A-Za-z][\w.:-]*[^<>]*?(?P<self>/?)>)"
    r"|(?P<comment><!--.*?-->)|(?P<text>[^<]+)|<",
    re.DOTALL,
)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _json_rows(text: str) -> list[list[str]]:
    """The text values of a candidates JSON body, valid or broken, one list
    per row: an object in a list is a row, and an object or list inside an
    object (a row's ``fit``) belongs to that row. Keys, numbers and booleans
    are dropped; a word left outside its quotes by broken JSON is kept."""
    rows: list[list[str]] = []
    stack: list[tuple[str, list[str]]] = []

    def _close() -> None:
        _kind, values = stack.pop()
        if not values:
            return
        if stack and stack[-1][0] == "{":
            stack[-1][1].extend(values)
        else:
            rows.append(values)

    tokens = _JSON_TOKEN_RE.findall(text)
    for index, token in enumerate(tokens):
        if token in ("{", "["):
            stack.append((token, []))
        elif token in ("}", "]"):
            if stack:
                _close()
        elif token != ":":
            if index + 1 < len(tokens) and tokens[index + 1] == ":":
                continue  # a key
            if not token.startswith('"'):
                if _JSON_LITERAL_RE.fullmatch(token):
                    continue
                value = token
            else:
                try:
                    value = json.loads(token)
                except ValueError:
                    value = token[1:-1]
            value = _one_line(str(value))
            if not value:
                continue
            if stack:
                stack[-1][1].append(value)
            else:
                rows.append([value])
    while stack:
        _close()
    return rows


def _xml_rows(text: str) -> list[list[str]]:
    """The text of an XML-shaped candidates block, one list per row: an
    element holding elements is a row, and a leaf element (``<name>``)
    belongs to its parent. Tags, attributes and comments are dropped."""
    rows: list[list[str]] = []
    stack: list[list] = []  # [values, has child elements]

    def _close() -> None:
        values, has_children = stack.pop()
        if not values:
            return
        if stack and not has_children:
            stack[-1][0].extend(values)
        else:
            rows.append(values)

    for match in _XML_TOKEN_RE.finditer(text):
        if match.group("tag"):
            if match.group("close"):
                if stack:
                    _close()
                continue
            if stack:
                stack[-1][1] = True
            if not match.group("self"):
                stack.append([[], False])
        elif match.group("text"):
            value = _one_line(match.group("text"))
            if not value:
                continue
            if stack:
                stack[-1][0].append(value)
            else:
                rows.append([value])
    while stack:
        _close()
    return rows


def _candidate_lines(block: str) -> str:
    rows = _xml_rows(block) if block.lstrip().startswith("<") else _json_rows(block)
    lines = "\n".join("- " + " · ".join(row) for row in rows)
    return f"\n\n{lines}\n\n" if lines else "\n\n"


def shown_meanwhile(block: str) -> str:
    """What a reply's stream shows of *block*, one it held back, as words come
    after it: a list of data's rows, a line each, until its card shows them;
    nothing of what its turn shows at its end, a report, follow-up prompts or
    cards; any other as the model wrote it."""
    for candidates in candidates_blocks(block):
        return _candidate_lines(candidates.body).strip()
    return "" if shown_blocks(block) else str(_without_candidates_markup(block))


def candidate_key(row: dict) -> str:
    """What a candidate *row* names, whatever its reply says of it: its
    dataset, its link, or its source's resource."""
    return str(row.get("datasetId") or row.get("url") or [row.get(key) for key in ("sourceId", "resourceId", "name")])


def offered_again(card: dict, later: list) -> bool:
    """Whether the *later* parts of a turn show *card* again: the same card,
    or a list of data that names every row of it, whatever it says of them."""
    def named(part: dict) -> set:
        return {candidate_key(row) for rows in (part.get("lanes") or {}).values() for row in rows}

    lists = [part for part in later if card["type"] == part.get("type") == "datasetCandidates"]
    return card in later or any(named(card) <= named(part) for part in lists)


def _without_candidates_markup(visible: object) -> object:
    """*visible* with every candidates block left in it turned into its rows'
    text, one Markdown bullet per row. Any other text is returned as is."""
    if not isinstance(visible, str) or "datasetcandidates" not in visible.lower():
        return visible
    cleaned = _CANDIDATES_FENCE_RE.sub(lambda m: _candidate_lines(m.group("body")), visible)
    cleaned = _CANDIDATES_XML_RE.sub(lambda m: _candidate_lines(m.group(0)), cleaned)
    if cleaned == visible:
        return visible
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


#: A block wherever it stands in a text, to the first fence that begins a line
#: and carries no tag: one in a text it quotes closes none, nor does the next
#: block's opening.
_WHOLE_BLOCK_RE = re.compile(r"```curio\.v1[ \t]*\n(.*?)\n```(?!\w)", re.DOTALL)


def shown_blocks(text: str) -> list[tuple[re.Match, list[dict]]]:
    """Each block of *text* that only shows something, follow-up prompts,
    cards or a report, wherever it stands, and its parts."""
    found = []
    for match in _WHOLE_BLOCK_RE.finditer(text):
        parts = parse_parts(match.group(1))
        if parts and {part["type"] for part in parts} <= {"suggestedPrompts", "card", reports.TYPE}:
            found.append((match, parts))
    return found


def report_blocks(text: str) -> list[tuple[re.Match, list[dict]]]:
    """Each block of *text* that holds a report, wherever it stands, and its
    parts, unless it holds a plan or candidates too, which are not shown
    alone: such a block counts only where any other does."""
    return [(match, parts) for match, parts in shown_blocks(text) if any(part["type"] == reports.TYPE for part in parts)]


def without_reports(text: str) -> str:
    """*text* without its blocks that hold a report: the card of the turn that
    wrote them shows the last one (``AttachmentTurn._keep_report``)."""
    blocks = report_blocks(text)
    for match, _parts in reversed(blocks):
        text = text[: match.start()] + text[match.end():]
    return text.strip() if blocks else text


class CandidatesBlock(NamedTuple):
    """A block of a text that names ``datasetCandidates`` (:func:`candidates_blocks`)."""

    #: Where it begins and ends in the text, its fence included.
    start: int
    end: int
    #: Its JSON, with any bracket it misses at its end, and what that holds:
    #: None when it does not parse, its JSON then as the model wrote it.
    body: str
    payload: dict | None
    #: Whether the text ends before its fence closes, and before its JSON is whole.
    cut: bool


#: Where a block's JSON may begin: an object that begins a line.
_OBJECT_RE = re.compile(r"^[ \t]*(?=\{)", re.MULTILINE)
#: A fence that begins a line, and the fence right before an object, with
#: whatever its line says, its tag first.
_FENCE_LINE_RE = re.compile(r"^[ \t]*`{3,}", re.MULTILINE)
_FENCE_BEFORE_RE = re.compile(r"`{3,}([^`\n]*)\n\s*\Z")
#: The next fence, on a line of its own or after a last bracket: with no tag it
#: closes the block, and with one it opens another.
_NEXT_FENCE_RE = re.compile(r"(?:\n[ \t]*|(?<=[}\]])[ \t]*)`{3,}(\w?)")
_CANDIDATES_KEY_RE = re.compile(r"\bdatasetCandidates[\"']?\s*:")
#: A string of JSON, whose own brackets close nothing.
_JSON_STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
_JSON_DECODER = json.JSONDecoder()


def candidates_blocks(text: str) -> list[CandidatesBlock]:
    """Each block of *text* that names ``datasetCandidates``, in order: every
    form a list of data is read in, wherever it stands, in a chat
    (:func:`extract_content`) and in the reply of a Dataset Finder another
    agent asked (``delegates._extract_candidates_reply``) alike. It is a JSON
    object that begins a line, in a fence of any tag or in none. In a fence
    that closes it may miss brackets at its end (:func:`_closed`), and in one
    that never does it is read when it is whole. One that does not parse is
    a block too, with no payload."""
    found: list[CandidatesBlock] = []
    opened = _OBJECT_RE.search(text) if "datasetCandidates" in text else None
    while opened is not None:
        block = _block_from(text, opened.end())
        if _CANDIDATES_KEY_RE.search(block.body):
            found.append(block)
        opened = _OBJECT_RE.search(text, block.end if block.payload is not None else opened.end() + 1)
    return found


def _block_from(text: str, at: int) -> CandidatesBlock:
    """The block of *text* whose JSON begins at *at*."""
    try:
        payload, end = _JSON_DECODER.raw_decode(text, at)
    except (ValueError, RecursionError):
        payload, end = None, at
    fence = _FENCE_BEFORE_RE.search(text, 0, at)
    if fence is not None and not fence[1].strip() and len(_FENCE_LINE_RE.findall(text, 0, at)) % 2 == 0:
        fence = None  # it closes the block before, and this object has none
    closes = _NEXT_FENCE_RE.search(text, end) if fence else None
    if closes is not None and closes[1]:
        closes = None
    start = fence.start() if fence else at
    if payload is not None and (closes is None or not text[end:closes.start()].strip()):
        return CandidatesBlock(start, closes.end() if closes else end, text[at:end], payload, False)
    if closes is not None:
        body = text[at:closes.start()]
        return CandidatesBlock(start, closes.end(), *(_closed(body) or (body, None)), False)
    return CandidatesBlock(start, len(text), text[at:], None, fence is not None)


def _closed(body: str) -> tuple[str, dict] | None:
    """*body* with the brackets it leaves open closed at its end, and what
    that holds, when that is all it misses: its rows are all there. None when
    it is broken otherwise, or when one part would hold another's key, since
    a bracket it misses is then an earlier one, as :func:`_mended` tells."""
    brackets = _JSON_STRING_RE.sub("", body)
    whole = body + "".join(_CLOSES[_OPENS.index(brackets[at])] for at in reversed(_left_open(brackets)))
    try:
        payload = json.loads(whole)
    except (ValueError, RecursionError):
        return None
    named = {key for key in _BLOCK_KEYS if f'"{key}"' in body}
    return (whole, payload) if isinstance(payload, dict) and named <= set(payload) else None


def _asks(reply: str, parts: list[dict]) -> bool:
    """Whether *reply* asks for something: a request or a plan among its
    *parts*, or in any fence of it, where the turn reads one too
    (``tool_rounds``)."""
    return (
        any(part.get("type") in _ASKING_TYPES for part in parts)
        or extract_tool_request_attempt(reply)[1] is not None
        or extract_plan_attempt(reply)[1] is not None
    )


def _shown_in(block: CandidatesBlock) -> list[dict]:
    """The parts of a list of data's *block* that keeps the contract, and only
    shows something; none of any other."""
    held = (parse_parts(block.body) if block.payload is not None else None) or []
    types = {part["type"] for part in held}
    return held if "datasetCandidates" in types and types <= {*CARD_TYPES, "suggestedPrompts", reports.TYPE} else []


def lists_as_lines(text: str) -> str:
    """*text* with each list of data in it, in a fence or in none, its rows'
    text, as :func:`_without_candidates_markup` leaves a fence's."""
    listed = text
    for block in reversed(candidates_blocks(text)):
        if block.payload is not None:
            listed = listed[:block.start] + _candidate_lines(block.body) + listed[block.end:]
    listed = str(_without_candidates_markup(listed))
    return listed if listed == text else re.sub(r"\n{3,}", "\n\n", listed).strip()


def _with_its_candidates(reply: str, visible: str, parts: list[dict]) -> tuple[str, list[dict]]:
    """*visible* and *parts*, what :func:`_split_parts` leaves of *reply*,
    with each block of candidates left in the words made a part of it, and the
    words around it kept: a list of data is a card wherever it stands, one
    card when the reply writes it twice. What only shows something beside the
    candidates, in their block, comes with them, but for follow-up prompts
    when the reply's last block has its own. Of a block that breaks the
    contract, and of every one of a reply that asks for something
    (:func:`_asks`), the words keep the rows' text."""
    offered = [(block, _shown_in(block)) for block in (candidates_blocks(visible) if isinstance(visible, str) else ())]
    offered = [(block, held) for block, held in offered if held]
    if not offered:
        return _without_candidates_markup(visible), parts
    if _asks(reply, parts):
        return lists_as_lines(visible), parts
    prompted = any(part["type"] == "suggestedPrompts" for part in parts)
    words, cards, at = [], [], 0
    for block, held in offered:
        words.append(visible[at:block.start])
        at = block.end
        cards += [part for part in held if part not in (*cards, *parts)
                  and not (prompted and part["type"] == "suggestedPrompts")]
    # Each piece on its own: a fence one leaves open does not reach over the card.
    words = [str(_without_candidates_markup(piece)).strip() for piece in (*words, visible[at:])]
    return "\n\n".join(filter(None, words)), [*cards, *parts][:MAX_PARTS]


def extract_content(reply: str, *, calls: bool = False) -> tuple[str, list[dict]]:
    """The runtime entry point: ``(visible_text, parts)`` for one reply.
    *calls* says that a native call came with it, which is then the request
    the reply holds.

    A valid terminal tail is stripped and returned as parts; anything else —
    no tail, malformed tail, unknown-only payload — returns the reply
    untouched with no parts (fail-open, §4.2 of memo dev/39).

    dev/90 A10 — the DECORATED REQUEST: live models emit a request block and
    then obediently append a terminal ``suggestedPrompts`` block (the tail
    instruction says to end with one), which demoted the actual request to
    inert text. When the terminal block is valid but carries NO request,
    exactly one earlier ``curio.v1`` block that parses to a single request
    wins — the request-exclusive rule (dev/41: "a request turn is a request
    turn") already says the decoration parts drop. Zero or multiple earlier
    request blocks, or no valid terminal block at all, keep the pre-A10
    behavior byte-identically (the conservative boundary: this tolerance
    exists for the observed decorated-request shape only).

    A datasetCandidates block counts wherever it stands, in any form
    :func:`candidates_blocks` reads (:func:`_with_its_candidates`), unless the
    reply holds a request or a plan: such a reply is that request, and a list
    it ends with is a card all the same, in Curio's fence after the request,
    or in any form beside a native call (*calls*). One left in
    the visible text (it breaks the contract, or the reply is a request) keeps
    its rows' text and loses its markup (#269, #356). Every other visible text
    is returned byte for byte.
    """
    visible, parts = _split_parts(reply)
    if not calls:
        return _with_its_candidates(reply, visible, parts)
    last = next(reversed(candidates_blocks(visible)), None)
    if last is not None and not visible[last.end:].strip() and _shown_in(last):
        # The list the reply ends with is its card in any form it is read in.
        cards = [part for part in _shown_in(last) if part["type"] in CARD_TYPES and part not in parts]
        visible, parts = visible[:last.start].rstrip(), [*parts, *cards]
    return lists_as_lines(visible), parts


def words_beside(text: str, kept: list[dict]) -> str:
    """The words of *text*, a reply without the request or the plan the turn
    read in it (``tool_rounds``): a card and follow-up prompts are no words of
    it. A list of data that is no card among *kept*, the reply's parts, stays
    as its rows' text, and another request or plan, which did not run, as the
    model wrote it (:func:`calls_in_curio_blocks`)."""
    visible, parts = extract_content(text, calls=True)
    types, held = {part["type"] for part in parts}, {part["type"] for part in kept}
    lost = types & set(_ASKING_TYPES) or (types & set(CARD_TYPES) and not held & set(CARD_TYPES))
    return lists_as_lines(text) if lost else visible


def _split_parts(reply: str) -> tuple[str, list[dict]]:
    """:func:`extract_content` before candidates markup leaves the text."""
    visible, body = split_tail(reply)
    if body is None:
        # Follow-up prompts, or cards, with words after them: the reply is read
        # as one that ends with them, unless it asks for something.
        ends = [match.end() for match, parts in shown_blocks(reply) if all(part["type"] != reports.TYPE for part in parts)]
        after = reply[ends[-1]:].strip() if ends else ""
        if after:
            visible, parts = _split_parts(reply[: ends[-1]])
            if parts and not _asks(reply, parts):
                return f"{visible}\n\n{after}".strip(), parts
        return reply, []
    parts = parse_parts(body)
    candidates = []
    display_blocks = []
    if parts is None or parts[0].get("type") not in _REQUEST_TYPES:
        for match in _ANY_BLOCK_RE.finditer(visible):
            block_parts = parse_parts(match.group(1))
            if not block_parts:
                continue  # an invalid earlier block stays the model's text (fail-open)
            if len(block_parts) == 1 and block_parts[0].get("type") in _REQUEST_TYPES:
                candidates.append((match, block_parts))
            else:
                display_blocks.append((match, block_parts))
    if parts is None:
        # dev/115 A3 (live gemma4, 2026-09-08, second shape): the TERMINAL
        # block was broken JSON (an unescaped quote inside a suggested prompt)
        # while the candidates block before it was valid. The invalid block
        # stays visible verbatim (fail-open, unchanged), but the valid display
        # blocks before it are still parts — three probed rows must not vanish
        # because a follow-up prompt had a stray quote. Requests are not
        # recovered here (that is _handle_tool_reply's job, #245).
        if not display_blocks or candidates:
            return reply, []
        stripped = reply
        for match, _ in reversed(display_blocks):
            stripped = stripped[: match.start()] + stripped[match.end():]
        merged: list[dict] = []
        for _, block_parts in display_blocks:
            merged.extend(block_parts)
        return stripped.strip(), merged[:MAX_PARTS]
    if parts and parts[0].get("type") in _REQUEST_TYPES:
        # A card that ends what stands before the request comes after it.
        before, shown = _split_parts(visible)
        if any(part["type"] in _ASKING_TYPES for part in shown):
            return visible, parts
        return before, [*parts, *(part for part in shown if part["type"] in CARD_TYPES)]
    if len(candidates) == 1:
        match, request_parts = candidates[0]
        stripped = (visible[: match.start()] + visible[match.end():]).strip()
        # The list of data the reply ends with is its card, beside the request.
        return stripped, [*request_parts, *(part for part in parts if part["type"] in CARD_TYPES)]
    if candidates:
        return visible, parts  # several request blocks: the conservative boundary
    if display_blocks:
        # dev/115 A3 (live gemma4, 2026-09-08) — the DECORATED DISPLAY PARTS:
        # the Dataset Finder's instruction says "propose ONE datasetCandidates
        # block … include a suggestedPrompts block", and the model obeyed with
        # TWO fences — candidates mid-reply, prompts last. Only the terminal
        # fence counted, so the candidates were folded into prose and never
        # probed. Every earlier block that parses to display parts merges with
        # the terminal one (the terminal suggestedPrompts wins), and the fences
        # leave the visible text. Same conservative boundary as A10: valid
        # blocks only, requests untouched, MAX_PARTS bound.
        stripped = visible
        merged: list[dict] = []
        for match, _ in reversed(display_blocks):
            stripped = stripped[: match.start()] + stripped[match.end():]
        terminal_has_prompts = any(p.get("type") == "suggestedPrompts" for p in parts)
        for _, block_parts in display_blocks:
            for part in block_parts:
                if part.get("type") == "suggestedPrompts" and terminal_has_prompts:
                    continue
                merged.append(part)
        merged.extend(parts)
        return stripped.strip(), merged[:MAX_PARTS]
    return visible, parts


# The tool whose grant means an agent is expected to propose dataset candidates.
# Used to decide whether the candidates schema belongs in this run's tail.
_CANDIDATES_TOOL = "catalog.search"
#: Either grant unlocks the candidates schema: a run that can search portals
#: can fill the external lane even without the Data Catalog tool.
_DISCOVERY_CANDIDATES_TOOL = "discovery.search"
_CANDIDATES_TOOLS = (_CANDIDATES_TOOL, _DISCOVERY_CANDIDATES_TOOL)
#: The tools whose grant means an agent ends its reply with a report: what
#: they ran is the report's card.
_REPORT_TOOLS = frozenset({"node.check", "dataflow.try"})


# --- The reply protocol ---------------------------------------------------------
#
# What a run is told of how it replies is the base entry's protocol.md, one
# section per text. The runtime composes a run's tail from the sections (after
# the preamble and instruction, dev/38, so an edited intent can neither strip
# nor spoof it), and puts the run's own lists, its granted tools and its
# delegates, after the sections that end in a colon.


def _protocol(name: str) -> str:
    """The section *name* of the base entry's ``protocol.md``, as an agent reads it."""
    from utk_curio.backend.app.agents.domain import agent_text, builtin

    return agent_text.section(builtin.PROTOCOL_FILE, name)


def tail_instruction(
    grants: list[tuple[str, str]] | None = None, *, native_tools: bool = False
) -> str:
    """The system-turn tail instruction for one run (memo dev/41), from the
    base entry's ``protocol.md``.

    A grant-less run gets its ``suggested-prompts`` section alone. A run
    with granted tools gets a paragraph after
    it: the ``tools`` section, exactly the granted ids with their registry
    descriptions, and the ``tool-request`` section's ``toolRequest`` syntax.
    The list is server-resolved grants, never the manifest's raw
    declarations.

    A run offered its tools natively (*native_tools*) gets the
    ``native-tools`` section instead of that paragraph: only the tool list and
    the call syntax differ.

    A run that can search the catalog also gets the ``datasetCandidates``
    schema (#269, the ``dataset-candidates`` section): those agents are asked
    for that block by name, so they have to be told what it looks like. A
    run that can check a node's output or try other values gets the
    ``report`` block's (the ``report`` section), whose card shows them.
    """
    tail = _protocol("suggested-prompts")
    if native_tools:
        instruction = f"{tail}\n\n{_protocol('native-tools')}"
    elif not grants:
        return tail
    else:
        lines = "\n".join(f"- {tool_id}: {description}" for tool_id, description in grants)
        instruction = f"{tail}\n\n{_protocol('tools')}\n{lines}\n{_protocol('tool-request')}"
    granted_ids = {tool_id for tool_id, _ in grants or ()}
    if granted_ids & set(_CANDIDATES_TOOLS):
        instruction = f"{instruction}\n\n{_protocol('dataset-candidates')}"
        # Only described to a run that can actually produce them. A run without
        # the discovery tools cannot obtain a sourceId, so telling it about the
        # fields would invite it to invent a pair the runtime then rejects,
        # and would change the prompt for every existing agent for nothing.
        if _DISCOVERY_CANDIDATES_TOOL in granted_ids:
            instruction = f"{instruction}\n{_protocol('dataset-candidates-from-portals')}"
    if granted_ids & _REPORT_TOOLS:
        instruction = f"{instruction}\n\n{_protocol('report')}"
    return instruction


def delegation_instruction(entries: list[tuple[str, str]], *, native_tools: bool = False) -> str:
    """The delegation paragraph for one run's system tail (memo dev/48), from
    the base entry's ``protocol.md``: its ``delegation`` section, one line per
    entry, then the ``delegate-tool`` or ``delegate-request`` section.

    Composed only when the agent's manifest names delegates that resolve to
    visible definitions: the entries are ``(capability_id, delegate name)``
    pairs the runtime resolved server-side, never the manifest's raw list.
    With *native_tools* the run delegates through the ``delegate`` tool, so the
    paragraph names it instead of the ``delegateRequest`` syntax.
    """
    lines = "\n".join(f"- {cap}: handled by {name}" for cap, name in entries)
    ending = _protocol("delegate-tool" if native_tools else "delegate-request")
    return f"{_protocol('delegation')}\n{lines}\n{ending}"


# Node-content extraction (dev/57): plausible single-field JSON wrappers a
# model may put around generated code.
_CONTENT_WRAPPER_KEYS = ("content", "code", "source", "result")

#: The keys of a content reply that declares widgets: the code, or a chart's
#: or a map's document, and the widgets it reads that its node does not hold.
DECLARING_KEYS = frozenset({"content", "widgets"})


def _declaring(text: str) -> dict | None:
    """The JSON object *text* is when it holds ``content`` and ``widgets``
    alone (:data:`DECLARING_KEYS`), else None."""
    if not (text.startswith("{") and text.endswith("}")):
        return None
    try:
        payload = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return None
    return payload if isinstance(payload, dict) and set(payload) == DECLARING_KEYS else None


def declared_widgets(text: object) -> object:
    """The widgets a content reply declares beside its content, as written:
    the value of ``widgets`` when the reply, or the largest fenced block in
    it, is one JSON object of ``content`` and ``widgets`` alone, as
    :func:`extract_node_content` finds the content there. None, which
    declares none, for any other reply."""
    if not isinstance(text, str):
        return None
    current = text.strip()
    for _ in range(2):
        payload = _declaring(current)
        if payload is not None:
            return payload["widgets"]
        fences = list(_FENCE_RE.finditer(current))
        if not fences:
            return None
        current = max(fences, key=lambda m: len(m.group(1))).group(1).strip()
    return None


def document_text(value: object) -> str | None:
    """*value* as the text of the JSON document it is, when it is an object
    or an array, else None. A chart's or a map's document a model gives as a
    value, not as its text, is written as every document Curio decodes is
    (``reply_schemas.ReplySchema.decode``): indented two spaces, its letters
    as they are."""
    if not isinstance(value, (dict, list)):
        return None
    try:
        return json.dumps(value, indent=2, ensure_ascii=False)
    except (TypeError, ValueError, RecursionError):
        return None


def extract_node_content(text: object, *, document: bool = False) -> str:
    """Extract the executable content from a model's generated-code reply
    (dev/57) — applied at EVERY model-output→node-content boundary (Solve,
    the node-content mints, plan-carried content, the legacy Get Code path).

    Deterministic and conservative: JSON wrappers with a single plausible
    string field unwrap; when fenced blocks exist, the LARGEST block's body
    is the content (language identifier dropped, surrounding prose discarded
    — that is response formatting, not code); unfenced text is returned
    trimmed and otherwise untouched — preserving legitimate content outranks
    cosmetic cleanup (the legacy ``not controllable`` sentinel passes through
    exactly).

    *document* says the node holds a JSON document, as a chart's or a map's
    does (its template's content kind is ``grammar``). Content given as an
    object or an array is then that document, as its text
    (:func:`document_text`), and takes the path the same document sent as
    text takes, so the document check judges it as usual. For any other node
    such a value is no content, as every value that is not a text is: a dict
    never lands in a node's code as a dict literal.

    A reply that declares widgets (:func:`declared_widgets`) is one JSON
    object of ``content`` and ``widgets``: its content is the ``content``,
    a document given as a value among it.
    """
    if document and isinstance(text, (dict, list)):
        text = document_text(text)
    if not isinstance(text, str):
        return ""
    current = text.strip()
    # Bounded unwrap: a wrapper may contain a fence, or vice versa.
    for _ in range(3):
        # 1. Whole-text JSON wrapper with one plausible content field.
        if current.startswith("{") and current.endswith("}"):
            try:
                payload = json.loads(current)
            except (ValueError, TypeError, RecursionError):
                payload = None
            if (document and isinstance(payload, dict) and set(payload) == DECLARING_KEYS
                    and isinstance(payload["content"], (dict, list))):
                return document_text(payload["content"]) or current
            if isinstance(payload, dict):
                string_fields = [
                    k for k in _CONTENT_WRAPPER_KEYS
                    if isinstance(payload.get(k), str)
                ]
                if len(string_fields) == 1:
                    current = payload[string_fields[0]].strip()
                    continue
        # 2. Fenced blocks: the largest body is the content.
        fences = list(_FENCE_RE.finditer(current))
        if fences:
            largest = max(fences, key=lambda m: len(m.group(1)))
            current = largest.group(1).strip()
            continue
        break
    return current


_DELEGATION_SUMMARY_MAX_CHARS = 200


def make_delegation_part(
    *,
    capability: str,
    coord: str,
    name: str,
    category: str,
    attachment_id: str | None,
    status: str,
    summary: str,
    model: str = "",
    llm_label: str = "",
) -> dict:
    """The parent-side delegation entry (memo dev/72) — RUNTIME-emitted, like
    proposal parts (never parseable from a model tail): compact, bounded, and
    linkable — ``attachmentId`` opens the delegated agent's chat, where the
    full task/result trace lives. ``model`` and ``llmLabel`` name what the
    child ran on, which may not be the parent's."""
    part = {
        "type": "delegation",
        "capability": str(capability or "")[:64],
        "coord": str(coord or "")[:120],
        "name": str(name or coord or "")[:80],
        "category": str(category or "")[:24],
        "attachmentId": attachment_id if isinstance(attachment_id, str) else None,
        "status": "ok" if status == "ok" else "failed",
        "summary": labels.fit(summary, _DELEGATION_SUMMARY_MAX_CHARS),
    }
    if model:
        part["model"] = str(model)[:200]
    if llm_label:
        part["llmLabel"] = str(llm_label)[:80]
    return part


#: dev/127: the attempt trail's bounds, enforced HERE so no caller can decide
#: to persist a little more (a transcript is a record, not a copy of the code).
#: dev/131 (owner correction): a Solve is a SESSION now — the trail spans
#: passes, so the part carries more rows, and the ones it carries are the most
#: RECENT (what the node is stuck on now); earlier rows are counted in
#: ``elided``, which is what the card has always said.
SOLVE_ATTEMPTS_MAX_ROWS = 12
SOLVE_ATTEMPT_CODE_MAX_CHARS = 4000
SOLVE_ATTEMPT_ERROR_MAX_CHARS = 2000
_SOLVE_ATTEMPT_KINDS_MAX = 40


def make_solve_attempts_part(
    *,
    node_id: str,
    label: str,
    attachment_id: str | None,
    rounds: int,
    stopped_by: str,
    attempts: list,
    verdict: str = "fail",
) -> dict:
    """Every attempt a repair loop made, for the CHAT TRANSCRIPT (memo dev/127).

    RUNTIME-emitted, like proposal and delegation parts — never parseable from a
    model tail, so nothing a model writes can put a fake trail in the record.
    The owner's requirement is the shape: *"it is important to clearly display
    all attempts to fix in the chat transcript"*, with the code each attempt ran
    beside the error it produced. A card part cannot carry code (its lines are
    capped per line), which is why this is a part of its own.

    ``attachmentId`` is the node's own agent, so the card can open the chat
    where the child's replies live. Every field is bounded here; a truncated
    one says so.
    """
    rows: list[dict] = []
    for attempt in (attempts or [])[-SOLVE_ATTEMPTS_MAX_ROWS:]:
        if not isinstance(attempt, dict):
            continue
        raw_error = str(
            attempt.get("errorSummary")
            or attempt.get("stderrTail")
            or attempt.get("detail")
            or ""
        )
        row: dict = {
            "round": int(attempt.get("round") or len(rows) + 1),
            "verdict": str(attempt.get("verdict") or "fail")[:24],
            "kind": str(attempt.get("kind") or "")[:_SOLVE_ATTEMPT_KINDS_MAX],
            "error": kept_text.kept(raw_error, None, SOLVE_ATTEMPT_ERROR_MAX_CHARS),
        }
        if len(raw_error) > SOLVE_ATTEMPT_ERROR_MAX_CHARS:
            row["errorTruncated"] = True
        code = attempt.get("code")
        if isinstance(code, str) and code.strip():
            row["code"] = kept_text.kept(code, None, SOLVE_ATTEMPT_CODE_MAX_CHARS)
            if len(code) > SOLVE_ATTEMPT_CODE_MAX_CHARS or attempt.get("codeTruncated"):
                row["codeTruncated"] = True
            if attempt.get("codeIsProse"):
                row["codeIsProse"] = True
        for key in ("durationMs", "outputDataType", "contentSha256", "source", "documentValidated"):
            if attempt.get(key) is not None:
                row[key] = attempt[key] if key == "durationMs" else str(attempt[key])[:80]
        rows.append(row)
    part = {
        "type": "solveAttempts",
        "nodeId": str(node_id or "")[:80],
        "label": labels.on_a_word(label, 120),
        "attachmentId": attachment_id if isinstance(attachment_id, str) else None,
        "rounds": int(rounds or len(rows)),
        "stoppedBy": str(stopped_by or "")[:32],
        "verdict": str(verdict or "fail")[:24],
        "attempts": rows,
    }
    total = len(attempts or [])
    if total > SOLVE_ATTEMPTS_MAX_ROWS:
        part["elided"] = total - SOLVE_ATTEMPTS_MAX_ROWS
    return part


def make_proposal_part(
    *,
    proposal_id: str,
    tool: str,
    summary: str,
    preview: str,
    pins: dict,
    status: str = "pending",
) -> dict:
    """The runtime-emitted ``proposal`` part (memos dev/41, dev/48).

    Minted only by the runtime when a granted mutate tool is requested; the
    parser above rejects any model-authored proposal. ``pins`` carries the
    tool-specific revision-safety basis the apply endpoint re-checks
    (`REQ-REVIEW-001`): ``{nodeId, contentSha256}`` for ``node.content.write``
    (the target's current content digest); ``{nodeType}`` for ``node.create``
    (no digest — the node id is server-minted at apply, so there is no target
    whose drift can corrupt; the template is re-validated at apply instead).
    """
    return {
        "type": "proposal",
        "proposalId": proposal_id,
        "tool": tool,
        "summary": summary[:_PROPOSAL_SUMMARY_MAX_CHARS],
        "preview": preview,
        "pins": dict(pins),
        "status": status,
    }
