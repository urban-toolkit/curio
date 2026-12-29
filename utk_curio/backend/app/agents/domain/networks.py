"""A check of a network of lines (``network.check``) in the words people read
(:func:`summary`), so an agent adds up nothing and quotes no key of its
answer, and as the chat keeps it: a part of the turn that made it, which its
card draws, and the line a later turn's request holds in its place
(``sessions``). Everyone in the dataflow reads the chat, so a part holds the
call and numbers, and nothing else of the lines."""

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


def by_kind(counts: dict) -> str:
    """How many problems of each kind there are (:func:`name`), a kind of
    which there is none left out."""
    return ", ".join(f"{name(kind)}: {counts[kind]:,}" for kind in KINDS if counts.get(kind))


def found(numbers: dict) -> str:
    """How many problems there are in a network, in how many of its lines and
    of which kinds: *numbers* holds what a check counts (:data:`_NUMBERS`)."""
    counts, lines, in_problems = numbers["counts"], f"{numbers['lines']:,}", f"{numbers['linesInProblems']:,}"
    count = sum(counts.values())
    if count == 0:
        return agent_text.message("network.found-none", lines=lines)
    if count == 1:
        return agent_text.message("network.found-one", in_problems=in_problems, lines=lines, kinds=by_kind(counts))
    return agent_text.message("network.found", count=f"{count:,}", in_problems=in_problems, lines=lines,
                              kinds=by_kind(counts))


def summary(answer: dict, results: str, editor: str | None) -> str:
    """What a check tells the user who asked: the numbers of the whole network
    in the sandbox's *answer*, which of the dataflow's *results* it read
    (``node_outputs.ForEveryone.kind``), and the edits of the Map Editor
    *editor*, None when none feeds the map."""
    told = [agent_text.message("network.summary", tolerance=answer["tolerance"], found=found(answer))]
    if answer["endsOnLines"] > answer["counts"]["touch"]:
        told.append(agent_text.message("network.summary-ends-on-lines", ends=f"{answer['endsOnLines']:,}"))
    if "aside" in answer:
        aside = answer["aside"]
        told.append(agent_text.message(
            "network.summary-other-levels", columns=", ".join(aside["tags"]), crossings=f"{aside['crossings']:,}",
            ends=f"{aside['ends']:,}", beside=f"{aside['beside']:,}"))
    if answer["counts"]["part"]:
        # Said when none does too, so that no one guesses it from the parts an answer lists.
        told.append(agent_text.message("network.summary-parts-at-the-edge", count=f"{answer['partsAtEdge']:,}",
                                       parts=f"{answer['counts']['part']:,}"))
    if answer["openEnds"]:
        told.append(agent_text.message("network.summary-open-ends", count=f"{answer['openEnds']:,}"))
    return " ".join([*told, *what_was_read(answer, results, editor)])


def what_was_read(read: dict, results: str, editor: str | None) -> list:
    """What closes the summary of an answer on the lines a map draws, of a
    check or of a package's tool: which of the dataflow's *results* it read
    (``node_outputs.ForEveryone.kind``), with how many ``edits`` of the Map
    Editor *editor*, how many of them a run skips (``editsUnmatched``), and how
    many lines share their id with another (``sharedIds``), as *read* counts
    them."""
    source = (agent_text.message("view-select.source-last") if results == "last"
              else agent_text.message("view-select.source-saved"))
    told = [agent_text.message("network.summary-with-edits", results=source, editor=editor,
                               edits=f"{read['edits']:,}") if read["edits"]
            else agent_text.message("network.summary-results", results=source)]
    if read["editsUnmatched"]:
        told.append(agent_text.message("network.summary-edits-skipped", count=f"{read['editsUnmatched']:,}"))
    if read["sharedIds"]:
        told.append(agent_text.message("network.summary-shared-ids", count=f"{read['sharedIds']:,}"))
    return told


def listed(problem: dict) -> dict:
    """*problem*, one the sandbox lists, as the agent reads it: the line that
    ``lines`` end on as their ``to``, as a call of ``network.fix`` names it,
    and that a part reaches the edge of the data in words, and only of one
    that does."""
    ended_on = problem["kind"] == "touch"
    told = {"to" if ended_on and key == "line" else key: value for key, value in problem.items() if key != "atEdge"}
    if problem.get("atEdge"):
        told["reaches"] = agent_text.message("network.the-edge")
    return told


def said(part: dict) -> str:
    """The line a later turn's request holds in place of *part*: its call, so
    the turn can make it again, and its counts."""
    return agent_text.message(
        "network.checked-in-an-earlier-turn",
        call=json.dumps({key: part[key] for key in ("nodeId", *_CALL) if key in part}, ensure_ascii=False),
        found=found(part), open_ends=f"{part['openEnds']:,}",
    )
