"""``network.fix``: the Network Fixer mends the lines a map draws, as edits in the list of the Map Editor that feeds it.

A call names lines by their ids and lengths in metres, or the kinds of problem
to mend every place of, and nothing else. The sandbox works out the edits on
the very lines the check reads (``networks.find``; ``fix`` in
``sandbox/reads/networks.py``), and holds each fix to its reach, and the
agent's removals to what they may take, on every call.

They land in the list of the Map Editor that feeds the map, labelled with the
agent's name, and a person undoes one fix or all of them, as any change of a
map's lines does (``map_changes.py``, which says who may ask one, and where and
when it writes). That no Map Editor feeds the map is said before a line or a
fix is read. With ``save`` in place of either, the call turns on that Map
Editor's Save output dataset (``map_changes.save``).
"""

from __future__ import annotations

import json
import sys

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import networks
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import map_changes as agents_map_changes
from utk_curio.backend.app.agents.domain import agent_text, content, network_fixes
from utk_curio.backend.app.agents.domain import networks as domain_networks
from utk_curio.backend.app.collaboration import dataflow_docs

TOOL = network_fixes.TOOL
#: What the call takes.
PARAMS = ("nodeId", "layer", "key", "tolerance", "kinds", "fixes", "left", "save")
#: The most places a call says it leaves as they are, and the most characters
#: it says why in.
MOST_LEFT, MOST_WHY_CHARS = 20, 120


# ── what the call says ───────────────────────────────────────────────────────

def _known(params: dict) -> None:
    """Refuse a key the call does not take."""
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown:
        raise networks.Refused(agent_text.message("network-fix.unknown-params", keys=", ".join(PARAMS),
                                                  unknown=", ".join(unknown)), params=True)


def _is_id(value) -> bool:
    """Whether *value* can name a line, as a check gives it: a text or a
    number."""
    from utk_curio.sandbox.util.map_layers import MAX_ID_CHARS

    if isinstance(value, str):
        return 0 < len(value) <= MAX_ID_CHARS
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) <= sys.float_info.max


def _is_fix(fix) -> bool:
    """Whether *fix* is one of those the sandbox makes: lines by their ids and
    a length in metres, as its kind takes them, and no other key."""
    from utk_curio.sandbox.reads.networks import FIXES
    from utk_curio.sandbox.util.network_fix import REMOVE_MOST

    if not isinstance(fix, dict):
        return False
    names, metres = set(fix) - {"fix"}, fix.get("shorterThan", REMOVE_MOST)
    return (names in FIXES.get(str(fix.get("fix")), ()) and all(_is_id(fix[name]) for name in names - {"shorterThan"})
            and isinstance(metres, (int, float)) and not isinstance(metres, bool) and 0 < metres <= REMOVE_MOST)


def _mending_asked(params: dict) -> tuple[dict, list]:
    """What the call asks mended, as the sandbox's read takes it: ``kinds`` of
    problem, with the lines of each place it leaves, or ``fixes``; and the
    places it leaves as they are, each ``{"lines", "why"}``. Checked, a key
    given as nothing taken as left out."""
    from utk_curio.sandbox.reads.networks import MOST_FIXES
    from utk_curio.sandbox.util.map_layers import MAX_ID_CHARS
    from utk_curio.sandbox.util.network_fix import REMOVE_MOST

    fixes, kinds = params.get("fixes"), params.get("kinds")
    if not isinstance(kinds or fixes, list) or not (kinds or fixes) or (kinds and fixes) or params.get("save"):
        raise networks.Refused(agent_text.message("network-fix.fixes-or-save", most=MOST_FIXES), params=True)
    if kinds:
        if len(kinds) != sum(kind in kinds for kind in network_fixes.MENDED):
            raise networks.Refused(agent_text.message("network-fix.bad-kinds", kinds=", ".join(network_fixes.MENDED)),
                                   params=True)
        left = _left(params.get("left"))
        return {"kinds": kinds, "left": [one["lines"] for one in params.get("left") or []]}, left
    if len(fixes) > MOST_FIXES:
        raise networks.Refused(agent_text.message("network-fix.too-many", most=MOST_FIXES, count=len(fixes)), params=True)
    fixes = [{name: value for name, value in fix.items() if value is not None} if isinstance(fix, dict) else fix
             for fix in fixes]
    bad = [str(number) for number, fix in enumerate(fixes, start=1) if not _is_fix(fix)]
    if bad:
        raise networks.Refused(agent_text.message("network-fix.bad-fix", numbers=", ".join(bad),
                                                  most_chars=MAX_ID_CHARS, most_metres=f"{REMOVE_MOST:g}"), params=True)
    return {"fixes": fixes}, _left(params.get("left"))


def _left(given) -> list:
    """The places *given*, the call's ``left``, names, their lines' ids as
    people read them."""
    def place(one) -> dict | None:
        if not isinstance(one, dict) or set(one) != {"lines", "why"}:
            return None
        ids, why = one["lines"], " ".join(one["why"].split()).rstrip(".") if isinstance(one["why"], str) else ""
        if not isinstance(ids, list) or not ids or not all(map(_is_id, ids)) or not 0 < len(why) <= MOST_WHY_CHARS:
            return None
        return {"lines": [network_fixes.named(line_id) for line_id in ids], "why": why}

    places = [] if given is None else [place(one) for one in given] if isinstance(given, list) else [None]
    if None in places or len(places) > MOST_LEFT:
        raise networks.Refused(agent_text.message("network-fix.bad-left", most=MOST_LEFT, most_chars=MOST_WHY_CHARS),
                               params=True)
    return places


# ── the fixes, worked out ────────────────────────────────────────────────────

def _words(project_id: str, loop_ctx: dict, named: networks.Named):
    """What ``networks.find`` asks for the words of a refusal of the tool's
    own; None leaves it the check's."""
    def words(feed: networks.Feed, code: str, meta: dict) -> str | None:
        if code == "misfit":
            return agent_text.message("network-fix.misfits",
                                      reasons="; ".join(dict.fromkeys(map(network_fixes.misfit, meta["fixes"]))))
        if code == "cuts-off":
            return agent_text.message("network-fix.cuts-off", lines=network_fixes.cut_off(meta))
        if code == "removes-too-much":
            return agent_text.message("network-fix.removes-too-much", percent=meta["percent"], most=meta["most"],
                                      most_lines=meta["mostLines"])
        return agents_map_changes.refusal_of(project_id, loop_ctx, named, feed, code, meta)

    return words


def _answer(summary: str, by: str, titles: list, answer: dict, seen: list) -> str:
    """What the model reads once the fixes of *answer* landed, labelled *by*
    and *seen* where these sentences say."""
    more = []
    if answer["leftOut"]:
        more.append(agent_text.message(
            "network-fix.left-out", places="; ".join(dict.fromkeys(map(network_fixes.place, answer["leftOut"])))))
    new = [agent_text.message("network-fix.new-line", id=network_fixes.named(one["id"]), of=network_fixes.named(one["of"]))
           for fix in answer["fixes"] for one in fix["added"]]
    if new:
        more.append(agent_text.message("network-fix.new-lines", ids=", ".join(new)))
    if answer["columnsLeft"]:
        more.append(agent_text.message("network-fix.columns-left", columns=", ".join(answer["columnsLeft"])))
    return agent_text.message(
        "change.network-fixed", summary=summary, by=by, titles="; ".join(titles),
        before=domain_networks.found(answer["before"]), after=domain_networks.found(answer["after"]),
        more="".join(f" {sentence}" for sentence in [*more, *seen]),
    )


def _worked_out(user_key: str, project_id: str, loop_ctx: dict, spec: dict, named: networks.Named, asked: dict,
                left: list) -> dict:
    """The change to land (``map_changes.land``): the code that holds the
    fixes *asked* of *named*, with what its card, its answer and its Undo keep
    of each. The ``answer`` alone when it asks for kinds of problem and none of
    their places was mended."""
    from utk_curio.common import redaction
    from utk_curio.sandbox.util import js_values
    from utk_curio.sandbox.util.feature_edits_code import EDIT_CODE_NOTE

    record, kinds = attachments.get_attachment(spec, loop_ctx.get("attachment_id")) or {}, asked.get("kinds")
    by = js_values.trim(agents_changes._agent_name(user_key, record))
    if kinds:
        # As many fixes as the node's code has room for, beside its comment lines.
        notes = [feed.reading.get("comments") or EDIT_CODE_NOTE for feed in named.feeds if feed.reading is not None]
        asked = {**asked, "labels": {kind: network_fixes.label(kind, by) for kind in network_fixes.KINDS},
                 "most": content.PLAN_TAIL_MAX_BYTES - max(sum(len(line) + 1 for line in lines) for lines in notes)}
    found = networks.find(user_key, project_id, loop_ctx, spec, named, {"fix": {"by": by, **asked}},
                          _words(project_id, loop_ctx, named))
    # A line an edit adds carries the values of the one it was cut from: the
    # edits come out before anything is said of the answer.
    answer = dict(found.answer)
    edits, held = answer.pop("edits"), answer.pop("editor")
    said, kept = redaction.redact_tree(answer, found.keys), {}
    seen = network_fixes.seen_in(found.editor, *networks.below(user_key, named, found.feed.node_id))
    if kinds:
        unfit = [left[at] for at in said["byKinds"]["unfit"]]
        # By the ids their lines have now, which the next call names them by.
        left = [{**left[at], "lines": list(map(network_fixes.named, ids))} for at, ids in said["byKinds"]["stay"]]
        told = network_fixes.by_kinds(said, kinds, sum(map(len, edits)), found.editor, unfit, left, seen)
        if not edits:
            return {"answer": json.dumps(told, ensure_ascii=False)}
        kept = {"did": network_fixes.did(fix["kind"] for fix in answer["fixes"])}
    titles = [network_fixes.title(fix) for fix in said["fixes"]]
    summary = network_fixes.summary(len(titles), found.editor)
    labels = [network_fixes.label(fix["kind"], by) for fix in answer["fixes"]]

    def answers(before: list, made: list) -> str:
        # An answer by kinds counts the message's fixes there once another call made some.
        so_far = "" if kinds and not before else f" {network_fixes.so_far(before + made, found.editor)}"
        if kinds:
            return json.dumps({**told, "summary": told["summary"] + so_far}, ensure_ascii=False)
        return _answer(summary, by, titles, said, seen) + so_far

    return {
        "tool": TOOL, "nodeId": found.feed.node_id, "editor": found.editor, "summary": summary, "by": by,
        "code": agents_map_changes.composed(named, found, labels, edits, held),
        "fixes": list(zip(answer["fixes"], titles, map(len, edits))), "left": left, "kept": kept,
        "answers": answers, "found": found,
    }


# ── mint, undo ───────────────────────────────────────────────────────────────

def mint(user_key: str, project_id: str, loop_ctx: dict, req: dict):
    """``network.fix``'s checks: who asks, the Map Editor it writes in, what
    the call says, and the fixes, which the sandbox works out on the network
    as it is now, or the save (``map_changes.save``); then the change lands as
    the agent's change (``map_changes.land``)."""
    refusal = agents_map_changes.may_write(project_id, loop_ctx)
    if refusal is not None:
        return "refused", refusal, None
    params = req.get("params") or {}
    try:
        _known(params)
        asked = networks.lines_asked(params)
        spec = dataflow_docs.live(user_key, project_id)
        named = agents_map_changes.in_an_editor(networks.named_by(user_key, project_id, loop_ctx, spec, params))
        if params.get("save") is True and not any(params.get(name) for name in ("kinds", "fixes", "left")):
            return agents_map_changes.save(user_key, project_id, loop_ctx, spec, named, {"tool": TOOL})
        mending, left = _mending_asked(params)
        landing = _worked_out(user_key, project_id, loop_ctx, spec, named, {**mending, **asked}, left)
    except networks.Refused as refused:
        if refused.params:
            return agents_tool_rounds._refuse_params(refused.text)
        return "refused", refused.text, agents_map_changes.once_a_turn(loop_ctx, refused.card)
    if "code" not in landing:
        return "ok", landing["answer"], None
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, {"tool": TOOL, "summary": landing["summary"]})


def _taken_out(*args) -> tuple:
    """``map_changes.taken_out``, in this tool's words."""
    return agents_map_changes.taken_out(*args, "these fixes")


def undo(user_key: str, project_id: str, spec: dict, attachment_id: str, change: dict, by: dict, label: str,
         number: int | None) -> dict:
    """``map_changes.undo`` of the fix *number* of *change*, or of every fix
    left of it when None, in this tool's words."""
    return agents_map_changes.undo(user_key, project_id, spec, attachment_id, change, by, label, number,
                                   take_out=_taken_out, called="fix")
