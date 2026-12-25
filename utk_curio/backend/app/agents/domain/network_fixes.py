"""The words of ``network.fix`` (``application/proposals/network_fixes.py``):
the title and the label of each fix, how many of each kind a message made, why
one does not fit, what a call by the kinds of problem did, and what the chat
keeps of a call that landed: the block its card draws and the lines a later
turn reads. ``networkChanges.cases.json``, which the page reads too, holds the
titles, the labels and the cards.

A fix is as the sandbox's read answers it (``fix`` in
``sandbox/reads/networks.py``): of the data it holds the lines' ids alone."""

from __future__ import annotations

import json
from collections import Counter

from utk_curio.backend.app.agents.domain import agent_text, networks

#: The tool that mends a network.
TOOL = "network.fix"
#: The fixes a call asks for (``FIXES`` of ``sandbox/reads/networks.py``), and
#: the kinds of problem it may name in their place (``MENDED_BY`` there).
FIXES = ("snap", "split", "join", "remove")
MENDED = ("end", "crossing", "touch", "duplicate")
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


def did(kinds) -> str:
    """What fixes did, *kinds* holding the kind of each: how many did what."""
    counts = Counter(kinds)
    return ", ".join(_did(kind, f"{counts[kind]:,}") for kind in KINDS if counts[kind])


def so_far(made: list, editor: str) -> str:
    """The fixes one message made in the Map Editor *editor*, over all its
    calls: *made* holds each as ``(kind, edits, added, removed)``, how many
    edits it came out as, and how many lines it added to the network and
    removed from it."""
    edits, added, removed = (f"{sum(fix[at] for fix in made):,}" for at in (1, 2, 3))
    return agent_text.message("network-fix.so-far", editor=editor, count=f"{len(made):,}", edits=edits, added=added,
                              removed=removed, kinds=did(kind for kind, *_numbers in made))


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


def cut_off(told: dict) -> str:
    """The lines fixes would cut off, those the sandbox names in *told*, with
    how many the others are (``_cut_off`` in ``sandbox/reads/networks.py``)."""
    names, more = ", ".join(map(named, told["lines"])), told["count"] - len(told["lines"])
    return agent_text.message("view-select.and-more", values=names, more=f"{more:,}") if more else names


def misfit(fix: dict, by_kind: bool = False) -> str:
    """Why *fix*, one the sandbox could not make, does not fit the network:
    its ``why`` and what that names (``Misfit`` in
    ``sandbox/util/network_fix.py``). With *by_kind* no call named the fix,
    one that would mend a place of a kind of problem."""
    why, line_id = fix["why"], named(fix.get("id"))
    line, to = (named(fix[name]) if name in fix else "" for name in ("line", "to"))
    if why == "cuts-off":
        return agent_text.message("network-fix.place-cuts-off", lines=cut_off(fix))
    if why == "removes-too-much":
        return agent_text.message("network-fix.place-removes-too-much", percent=fix["percent"], most=fix["most"],
                                  most_lines=fix["mostLines"])
    if why == "too-far" and by_kind:
        return agent_text.message("network-fix.place-too-far", line=line, to=to, metres=f"{fix['metres']:g}",
                                  reach=f"{fix['reach']:g}")
    if why == "ends-on" and by_kind:
        return agent_text.message("network-fix.place-ends-on", line=named(fix["ends"]), id=line_id)
    if why == "gone" and by_kind:
        return agent_text.message("network-fix.place-gone", id=line_id)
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


def _many(count: int, noun: str) -> str:
    """A count and its noun, ``1,872 places`` and ``1 place``."""
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def seen_in(editor: str, drawn: list, others: list) -> list[str]:
    """Where the fixes in the list of the Map Editor *editor* show, by the
    names of the nodes below it: at once in those that have *drawn* them, and
    in the *others* from its next run on. A sentence for each that names any."""
    told = [drawn and agent_text.message("network-fix.drawn-already", nodes=_shortened(drawn)),
            others and agent_text.message("network-fix.at-the-next-run", nodes=_shortened(others), editor=editor)]
    return list(filter(None, told))


def by_kinds(answer: dict, kinds: list, edits: int, editor: str, unfit: list, left: list, seen: list) -> dict:
    """What a call by *kinds* answers its agent, from the sandbox's *answer*.
    ``summary`` is written to the user: the fixes, as so many *edits* of the
    Map Editor *editor*, the places they mended, what the check finds after
    them, and where they are *seen* (:func:`seen_in`). The places add up
    (``byKinds``): those found and those that came up
    are those mended, left, not mended and still to mend; and those mended are
    the ones with a fix of their own, those that needed none, and those the
    call was to leave until the fix of another took them away. The rest is for
    the agent alone, each part there only when it holds something: ``next``,
    what it does now, the entries of the call's ``left`` that name no place
    (*unfit*) among it, and ``left``, the places *left* as they are, which the
    next call takes."""
    from utk_curio.sandbox.reads.networks import MOST_BY_KINDS

    fixes, told, before, after = (answer[name] for name in ("fixes", "byKinds", "before", "after"))
    mended, places, to_leave = told["mended"], told["found"] + told["cameUp"], told["leftMended"]
    alone, names = mended - len(fixes) - len(to_leave), [_shortened(list(map(named, lines))) for lines in to_leave]
    # Each place set aside took a round, and does so again in the next call, unless it is left.
    goes_on = told["waiting"] and not told["full"]
    stuck = goes_on and told["setAside"] and len(fixes) < MOST_BY_KINDS
    parts, were = (_many(then["counts"]["part"], "part") for then in (after, before))
    others = {kind: after["counts"][kind] for kind in MENDED if kind not in kinds}
    added, removed = (sum(len(fix[which]) for fix in fixes) for which in ("added", "removed"))
    lines = [added and agent_text.message("network-fix.lines-more", count=f"{added:,}"),
             removed and agent_text.message("network-fix.lines-fewer", count=f"{removed:,}")]
    whys = "; ".join(dict.fromkeys(f"{place(one)} ({misfit(one, by_kind=True)})" for one in told["why"]))
    more = told["notMended"] - len(told["why"])
    said = [
        not places and agent_text.message("network-fix.no-such-place"),
        places and not fixes and agent_text.message("network-fix.none-mended", places=_many(places, "place")),
        fixes and agent_text.message("network-fix.by-kinds", summary=summary(len(fixes), editor),
                                     edits=_many(edits, "edit"), kinds=did(fix["kind"] for fix in fixes)),
        fixes and told["cameUp"] and mended == places and agent_text.message(
            "network-fix.mended", mended=f"{mended:,}", found=f"{told['found']:,}", came_up=f"{told['cameUp']:,}"),
        fixes and told["cameUp"] and mended < places and agent_text.message(
            "network-fix.mended-some", places=f"{places:,}", found=f"{told['found']:,}", came_up=f"{told['cameUp']:,}",
            mended=f"{mended:,}"),
        fixes and not told["cameUp"] and mended < places and agent_text.message(
            "network-fix.mended-found", mended=f"{mended:,}", places=_many(places, "place")),
        fixes and not told["cameUp"] and mended == places and agent_text.message(
            "network-fix.mended-all", places=_many(places, "place")),
        alone == 1 and agent_text.message("network-fix.needed-none-one"),
        alone > 1 and agent_text.message("network-fix.needed-none", count=f"{alone:,}"),
        len(to_leave) == 1 and agent_text.message("network-fix.left-mended-one", place=names[0]),
        len(to_leave) > 1 and agent_text.message(
            "network-fix.left-mended", count=f"{len(to_leave):,}", places="; ".join(dict.fromkeys(names))),
        any(lines) and agent_text.message("network-fix.lines-now", after=f"{after['lines']:,}",
                                          before=f"{before['lines']:,}", changes=joined(list(filter(None, lines)))),
        fixes and mended == places and agent_text.message("network-fix.none-left"),
        told["left"] and agent_text.message("network-fix.kept", places=_many(told["left"], "place")),
        whys and agent_text.message(
            "network-fix.not-mended", places=_many(told["notMended"], "place"),
            whys=agent_text.message("view-select.and-more", values=whys, more=f"{more:,}") if more else whys),
        told["waiting"] and told["full"] and agent_text.message(
            "network-fix.no-room", places=_many(told["waiting"], "place"), editor=editor),
        goes_on and not stuck and agent_text.message(
            "network-fix.waiting", places=_many(told["waiting"], "place"), count=f"{len(fixes):,}"),
        stuck and agent_text.message("network-fix.stopped", places=_many(told["waiting"], "place")),
        any(others.values()) and agent_text.message("network-fix.other-kinds", kinds=networks.by_kind(others)),
        after["counts"]["part"] and parts == were and agent_text.message("network-fix.parts-as-before", parts=parts),
        parts != were and agent_text.message("network-fix.parts-joined", parts=parts, before=were),
        answer["columnsLeft"] and agent_text.message(
            "network-fix.columns-left", columns=", ".join(answer["columnsLeft"])),
        *([agent_text.message("network-fix.landed"), *seen] if fixes else []),
    ]
    now = [
        goes_on and not stuck and agent_text.message("network-fix.go-on"),
        stuck and agent_text.message("network-fix.go-on-without"),
        unfit and agent_text.message("network-fix.unfit", places="; ".join(joined(one["lines"]) for one in unfit)),
    ]
    whole = {"summary": " ".join(filter(None, said)), "next": " ".join(filter(None, now)), "left": left}
    return {name: part for name, part in whole.items() if part}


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
    undone, or for a call by kinds what its fixes *did* and how many of them
    were undone, and each place left."""
    if "did" in change:
        undone = sum(fix["status"] != "applied" for fix in change["fixes"])
        since = [agent_text.message("network-fix.line-undone-since", count=f"{undone:,}")] if undone else []
        fixes = [change["did"], *since]
    else:
        fixes = [fix["title"] if fix["status"] == "applied" else
                 agent_text.message("network-fix.line-undone", title=fix["title"]) for fix in change["fixes"]]
    return fixes + [
        agent_text.message("network-fix.line-left", lines=joined(place["lines"]), why=place["why"])
        for place in change["left"]
    ]
