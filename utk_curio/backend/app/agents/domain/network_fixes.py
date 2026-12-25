"""The words of ``network.fix`` (``application/proposals/network_fixes.py``):
the title and the label of each fix, how many of each kind a message made, why
one does not fit, and what the chat keeps of a call that landed: the block its
card draws and the lines a later turn reads. ``networkChanges.cases.json``,
which the page reads too, holds the titles, the labels and the cards.

A fix is as the sandbox's read answers it (``fix`` in
``sandbox/reads/networks.py``): of the data it holds the lines' ids alone."""

from __future__ import annotations

import json
from collections import Counter

from utk_curio.backend.app.agents.domain import agent_text

#: The tool that mends a network.
TOOL = "network.fix"
#: The fixes a call asks for (``FIXES`` of ``sandbox/reads/networks.py``).
FIXES = ("snap", "split", "join", "remove")
#: What a fix did, its ``kind``, in the order a message's fixes are counted in.
KINDS = ("snap-end", "corner", "split", "join", "near-duplicate", "cut-off-part", "dead-end")
#: How many lines of a part a title names, and counts the others, when there are
#: two of them or more.
_NAMED = 3


def named(line_id) -> str:
    """The id of a line as people read it, a number as the page writes one."""
    from utk_curio.sandbox.util import js_values

    return js_values.string(line_id)


def joined(names: list) -> str:
    """*names* as a sentence lists them: "a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _shortened(names: list) -> str:
    """*names* so listed, the first :data:`_NAMED` alone when there are two
    more or above, with how many the others are."""
    if len(names) <= _NAMED + 1:
        return joined(names)
    return agent_text.message("view-select.and-more", values=", ".join(names[:_NAMED]), more=len(names) - _NAMED)


def _length(metres: float) -> str:
    """A length as a title gives it: under 10 m to a tenth, else in whole
    metres."""
    return f"{round(metres, 1):g}" if round(metres, 1) < 10 else f"{metres:.0f}"


def title(fix: dict) -> str:
    """What *fix* did, in a line."""
    kind = fix["kind"]
    line, to = (named(fix[name]) if name in fix else "" for name in ("line", "to"))
    if kind == "snap-end":
        return agent_text.message("network-fix.snap-end", line=line, to=to)
    if kind == "corner" and len(fix["lines"]) == 1:
        return agent_text.message("network-fix.corner-one", to=to)
    if kind == "corner":
        return agent_text.message("network-fix.corner", to=to, count=len(fix["lines"]))
    if kind == "split":
        return agent_text.message("network-fix.split", line=line, to=to)
    if kind == "join":
        return agent_text.message("network-fix.join", line=line, to=to, metres=_length(fix["metres"]))
    if kind == "near-duplicate":
        # The lines that ended on the one that goes end on the other now.
        ended = [named(one) for one in fix["redrew"]]
        if not ended:
            return agent_text.message("network-fix.near-duplicate", line=line, to=to)
        if len(ended) == 1:
            return agent_text.message("network-fix.near-duplicate-end", line=line, to=to, ended=ended[0])
        return agent_text.message("network-fix.near-duplicate-ends", line=line, to=to, ended=_shortened(ended))
    # What went, by its own ids: a fix before this one may have cut the line.
    gone = _shortened([named(one) for one in fix["removed"]])
    if kind == "cut-off-part":
        return agent_text.message("network-fix.cut-off-part", lines=gone, metres=_length(fix["metres"]))
    return agent_text.message("network-fix.dead-end", line=gone, metres=_length(fix["metres"]))


def label(kind: str, by: str) -> str:
    """The label of each edit of a fix of the kind *kind* in the node's list.
    It begins with *by*, the agent's name, and a comma, by which the sandbox
    finds what the agent removed before."""
    if kind == "snap-end":
        return agent_text.message("network-fix.snap-end-label", by=by)
    if kind == "corner":
        return agent_text.message("network-fix.corner-label", by=by)
    if kind == "split":
        return agent_text.message("network-fix.split-label", by=by)
    if kind == "join":
        return agent_text.message("network-fix.join-label", by=by)
    if kind == "near-duplicate":
        return agent_text.message("network-fix.near-duplicate-label", by=by)
    if kind == "cut-off-part":
        return agent_text.message("network-fix.cut-off-part-label", by=by)
    return agent_text.message("network-fix.dead-end-label", by=by)


def summary(count: int, editor: str) -> str:
    """The card's title: how many fixes landed in the Map Editor *editor*."""
    if count == 1:
        return agent_text.message("network-fix.summary-one", editor=editor)
    return agent_text.message("network-fix.summary", count=count, editor=editor)


def _did(kind: str, count: str) -> str:
    """What each of *count* fixes of *kind* did."""
    if kind == "snap-end":
        return agent_text.message("network-fix.did-snap-end", count=count)
    if kind == "corner":
        return agent_text.message("network-fix.did-corner", count=count)
    if kind == "split":
        return agent_text.message("network-fix.did-split", count=count)
    if kind == "join":
        return agent_text.message("network-fix.did-join", count=count)
    if kind == "near-duplicate":
        return agent_text.message("network-fix.did-near-duplicate", count=count)
    if kind == "cut-off-part":
        return agent_text.message("network-fix.did-cut-off-part", count=count)
    return agent_text.message("network-fix.did-dead-end", count=count)


def so_far(made: list, editor: str) -> str:
    """The fixes one message made in the Map Editor *editor*, over all its
    calls: *made* holds each as ``(kind, edits, added, removed)``, how many
    edits it came out as, and how many lines it added to the network and
    removed from it."""
    counts = Counter(kind for kind, *_numbers in made)
    edits, added, removed = (f"{sum(fix[at] for fix in made):,}" for at in (1, 2, 3))
    return agent_text.message(
        "network-fix.so-far", editor=editor, count=f"{len(made):,}", edits=edits, added=added, removed=removed,
        kinds=", ".join(_did(kind, f"{counts[kind]:,}") for kind in KINDS if counts[kind]))


def place(fix: dict) -> str:
    """The place *fix*, as a call asks one, is for: one that another fix
    mended too, so that this one was not made."""
    line, to = (named(fix[name]) if name in fix else "" for name in ("line", "to"))
    if fix["fix"] == "snap" and "line" in fix:
        return agent_text.message("network-fix.place-end", line=line, to=to)
    if fix["fix"] == "snap":
        return agent_text.message("network-fix.place-ends", to=to)
    if fix["fix"] == "split":
        return agent_text.message("network-fix.place-crossing", line=line, to=to)
    if fix["fix"] == "join":
        return agent_text.message("network-fix.place-join", line=line, to=to)
    if "to" in fix:
        return agent_text.message("network-fix.place-duplicate", line=line, to=to)
    return line


def misfit(fix: dict) -> str:
    """Why *fix*, one the sandbox could not make, does not fit the network:
    its ``why`` and what that names (``Misfit`` in
    ``sandbox/util/network_fix.py``)."""
    why, line_id = fix["why"], named(fix.get("id"))
    line, to = (named(fix[name]) if name in fix else "" for name in ("line", "to"))
    if why == "no-line":
        return agent_text.message("network-fix.no-line", id=line_id)
    if why == "shared-id":
        return agent_text.message("network-fix.shared-id", id=line_id, count=fix["count"])
    if why == "gone":
        return agent_text.message("network-fix.gone", id=line_id, by=fix["by"])
    if why == "same-line":
        return agent_text.message("network-fix.same-line", line=line)
    if why == "already":
        return agent_text.message("network-fix.already", line=line, to=to)
    if why == "meets":
        return agent_text.message("network-fix.meets", line=line, to=to)
    if why == "too-far":
        return agent_text.message("network-fix.too-far", line=line, to=to, fix=fix["fix"],
                                  metres=f"{fix['metres']:g}", reach=f"{fix['reach']:g}")
    if why == "no-open-end":
        return agent_text.message("network-fix.no-open-end", line=line)
    if why == "no-end-on-it":
        return agent_text.message("network-fix.no-end-on-it", to=to)
    if why == "ends-on":
        return agent_text.message("network-fix.ends-on", line=named(fix["ends"]), id=line_id,
                                  to=json.dumps(line_id, ensure_ascii=False))
    if why == "do-not-cross":
        return agent_text.message("network-fix.do-not-cross", line=line, to=to)
    if why == "several-pieces":
        return agent_text.message("network-fix.several-pieces", id=line_id, pieces=fix["pieces"])
    if why == "not-a-duplicate":
        return agent_text.message("network-fix.not-a-duplicate", line=line, to=to, within=f"{fix['within']:g}")
    if why == "other-level":
        return agent_text.message("network-fix.other-level", line=line, to=to)
    if why == "not-loose":
        return agent_text.message("network-fix.not-loose", line=line)
    if why == "too-long" and fix["kind"] == "cut-off-part":
        return agent_text.message("network-fix.part-too-long", line=line, metres=f"{fix['metres']:g}",
                                  shorter_than=f"{fix['shorterThan']:g}")
    if why == "too-long":
        return agent_text.message("network-fix.dead-end-too-long", line=line, metres=f"{fix['metres']:g}",
                                  shorter_than=f"{fix['shorterThan']:g}")
    return agent_text.message("network-fix.id-too-large", id=line_id)


def block(change: dict, edits: int) -> dict:
    """What the card of *change* draws, its fixes and the places left as they
    are, *edits* being how many of its edits the node's list holds."""
    return {
        "by": change["by"], "edits": edits,
        "fixes": [{key: fix[key] for key in ("n", "title", "status")} for fix in change["fixes"]],
        "left": [dict(place) for place in change["left"]],
    }


def lines(change: dict) -> list[str]:
    """What a later turn reads of *change*: each fix, and whether it was
    undone, and each place left."""
    return [
        fix["title"] if fix["status"] == "applied" else agent_text.message("network-fix.line-undone", title=fix["title"])
        for fix in change["fixes"]
    ] + [
        agent_text.message("network-fix.line-left", lines=joined(place["lines"]), why=place["why"])
        for place in change["left"]
    ]
