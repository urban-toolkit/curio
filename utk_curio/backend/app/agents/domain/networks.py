"""A check of a network of lines (``network.check``), as the chat keeps it: a
part of the turn that made it, which its card draws, and the line a later
turn's request holds in its place (``sessions``). Everyone in the dataflow
reads the chat, so a part holds the call and numbers, and nothing else of the
lines."""

from __future__ import annotations

import json

from utk_curio.backend.app.agents.domain import agent_text

#: The tool that checks a network.
TOOL = "network.check"
#: The part's type.
TYPE = "networkCheck"
#: The kinds of a problem, in the order a check numbers them (``KINDS`` of
#: ``sandbox/util/network_check.py``).
KINDS = ("end", "crossing", "touch", "duplicate", "part")
#: What a part keeps of the check's call and of its answer.
_CALL = ("layer", "key", "tolerance")
_NUMBERS = ("lines", "linesInProblems", "counts", "openEnds")


def part_of(node_id: str, answer: dict) -> dict:
    """The part of a check of the node *node_id*, the map or the Map Editor
    the call names, from the sandbox's *answer* (``reads/networks.py``), with
    what that holds for the card alone (``card``)."""
    return {"type": TYPE, "tool": TOOL, "nodeId": node_id, **{key: answer[key] for key in (*_CALL, *_NUMBERS)},
            **answer["card"]}


def by_kind(counts: dict) -> str:
    """How many problems of each kind there are, as the agents read it."""
    return ", ".join(f"{kind} {counts.get(kind, 0)}" for kind in KINDS)


def name(kind: str) -> str:
    """What the check's card and the skill ``network-fixes`` call the problems
    of *kind*."""
    if kind == "end":
        return agent_text.message("network.kind-end")
    if kind == "crossing":
        return agent_text.message("network.kind-crossing")
    if kind == "touch":
        return agent_text.message("network.kind-touch")
    if kind == "duplicate":
        return agent_text.message("network.kind-duplicate")
    return agent_text.message("network.kind-part")


def said(part: dict) -> str:
    """The line a later turn's request holds in place of *part*: its call, so
    the turn can make it again, and its counts."""
    return agent_text.message(
        "network.checked-in-an-earlier-turn",
        call=json.dumps({key: part[key] for key in ("nodeId", *_CALL) if key in part}, ensure_ascii=False),
        counts=by_kind(part.get("counts") or {}), in_problems=part.get("linesInProblems"),
        lines=part.get("lines"), open_ends=part.get("openEnds"),
    )
