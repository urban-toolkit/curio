"""``network.fix``: the Network Fixer mends the lines a map draws, as edits in the list of the Map Editor that feeds it.

A call names lines by their ids and lengths in metres, or the kinds of problem
to mend every place of, and nothing else. The sandbox works out the edits on
the very lines the check reads (``networks.find``; ``fix`` in
``sandbox/reads/networks.py``), and they go after the node's own, labelled with
the agent's name (:func:`_composed`). The call rewrites a node a person made,
for everyone in the dataflow, so:

* the dataflow's owner and the editors the owner invited ask it, or a hosted
  guest in a copy of their own: read on the server before the call reads
  anything, and again just before the write (:func:`_may_write`);
* it writes into a Map Editor whose code the node's own reader takes, and for
  a map a call names, into one that feeds it with nothing between. With none
  there it says so before it reads a line or a fix, and the refusal brings a
  card of what the user can do, once a turn (:func:`_no_editor`);
* it writes edits that redraw, add or remove lines by their ids, each as the
  node takes it, and no code longer than a plan may be;
* the write is tied to the code the edits were worked out on and to the stored
  outputs that feed the node: what a person did meanwhile stays, and the agent
  checks again;
* of the data, only the lines' ids reach the agent, the chat and the logs. The
  values a new line takes from the one it was cut from go into the code alone.

The sandbox holds each fix to its reach, and the agent's removals to what they
may take, on every call.

A person undoes one fix or all of them from the call's card: its edits leave
the list as it is by then (:func:`undo`).

With ``save`` in place of either, the call turns on that Map Editor's Save
output dataset, for the same people but a hosted guest, and reads and writes
nothing else (:func:`_save`).
"""

from __future__ import annotations

import json
import sys

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import networks
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.domain import agent_text, content, map_edits, network_edits, network_fixes
from utk_curio.backend.app.agents.domain import networks as domain_networks
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.users.capabilities import is_hosted_guest

TOOL = network_fixes.TOOL
#: What the call takes.
PARAMS = ("nodeId", "layer", "key", "tolerance", "kinds", "fixes", "left", "save")
#: The most places a call says it leaves as they are, and the most characters
#: it says why in.
MOST_LEFT, MOST_WHY_CHARS = 20, 120
#: The edits a fix comes out as, each with the fields it has.
_EDITS = {
    "geometry": ({"op", "ids", "geometry"},),
    "add": ({"op", "id", "geometry"}, {"op", "id", "geometry", "values"}),
    "remove": ({"op", "ids"},),
}
#: Where a turn's context says that the turn showed the card of :func:`_no_editor`.
_CARD_SHOWN = "_no_editor_card_shown"
#: Where it keeps the fixes the turn made, by the Map Editor they are in, as
#: ``network_fixes.so_far`` counts them. Many fixes take several calls.
_MADE = "_network_fixes_made"


# ── who may, and what the call says ──────────────────────────────────────────

def _may_write(project_id: str, loop_ctx: dict) -> str | None:
    """Why the person who asked may not have the dataflow's nodes changed,
    None for its owner and an editor the owner invited, whose row is read each
    time. A hosted guest's own copy of a dataflow, and its own new dataflow,
    which have no row, are the guest's own."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    if project is None or access.agents_role(loop_ctx.get("asker") or askers.person(), project) in access.EDIT_ROLES:
        return None
    return access.AGENTS_WATCHER_REFUSAL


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


# ── the Map Editor it writes in ──────────────────────────────────────────────

def _givers(named: networks.Named) -> list[str]:
    """The names of the nodes that give *named*'s map its lines with no Map
    Editor between: where the map has several inputs, those on the ones its
    layer comes from."""
    slots = named.workflow.input_slots(named.node_id)
    inputs = sorted(set(slots))
    editors = {feed.node_id for feed in named.drawn.feeds if feed.reading is not None}
    givers = [(inputs.index(slot), one) for one, slot in zip(named.workflow.upstream_nodes(named.node_id), slots)
              if one not in editors]
    places = {networks.part_of(table.one or table.name) for table in named.tables}
    there = [one for place, one in givers if place in places] or [one for _place, one in givers]
    return [named.name_of(one) for one in dict.fromkeys(there)]


def _no_editor(named: networks.Named) -> networks.Refused:
    """The refusal of a call whose map no Map Editor feeds, the one that
    brings a card: what the user can do."""
    above = network_fixes.joined(_givers(named))
    return networks.Refused(agent_text.message("network-fix.no-editor", above=above, node=named.name), card={
        "type": "card", "kind": "result", "title": agent_text.message("network-fix.card-title"),
        "lines": [agent_text.message("network-fix.card-line", above=above, node=named.name)],
    })


def _named(user_key: str, project_id: str, loop_ctx: dict, spec: dict | None, params: dict) -> networks.Named:
    """The network the call names (``networks.named_by``), nothing of it read
    yet; one that no Map Editor holds is refused."""
    named = networks.named_by(user_key, project_id, loop_ctx, spec, params)
    if not any(feed.reading is not None for feed in named.feeds):
        if _givers(named):
            raise _no_editor(named)
        raise networks.Refused(agent_text.message("network.nothing-feeds", node=named.name))
    return named


# ── the fixes, worked out ────────────────────────────────────────────────────

def _words(project_id: str, loop_ctx: dict, named: networks.Named):
    """What ``networks.find`` asks for the words of a refusal of the tool's
    own; None leaves it the check's."""
    def words(feed: networks.Feed, code: str, meta: dict) -> str | None:
        editor = named.name_of(feed.node_id)
        if code == "misfit":
            return agent_text.message("network-fix.misfits",
                                      reasons="; ".join(dict.fromkeys(map(network_fixes.misfit, meta["fixes"]))))
        if code == "cuts-off":
            return agent_text.message("network-fix.cuts-off", lines=network_fixes.cut_off(meta))
        if code == "removes-too-much":
            return agent_text.message("network-fix.removes-too-much", percent=meta["percent"], most=meta["most"],
                                      most_lines=meta["mostLines"])
        if code == "other-key":
            return agent_text.message("network-fix.other-key", editor=editor, key=meta["key"],
                                      editor_key=meta["editorKey"])
        if code == "not-applied":
            return agent_text.message("network-fix.not-applied", editor=editor)
        if code == "bad-read" and feed.reading is None:
            # The lines are there, and no Map Editor holds them.
            raise _no_editor(named)
        if code == "private":
            who = node_outputs.who_asks(loop_ctx, project_id)
            return agent_text.message("network-fix.private-no-saved", name=who["name"], owner=who["owner_name"])
        return None

    return words


def _composed(named: networks.Named, found: networks.Found, fixes: list, edits: list, held: dict, by: str) -> str:
    """The code of *found*'s Map Editor with *edits*, those of each of *fixes*,
    after its own, as the page writes those a person makes on its map, *held*
    being what the node calls the layer (``feature_edits_code.settings_with``).
    Raises ``networks.Refused`` for an edit of another kind than a fix comes
    out as, or one the node would not read back, and for code past its most."""
    from utk_curio.sandbox.util.feature_edits_code import (
        edit_features_code, edit_problem, normalize_edit_features, settings_with)

    reading = found.feed.reading
    circles = reading.get("circles") or map_edits.circles_into(found.feed.node_id, named.workflow.edges)
    try:
        if any(set(edit) not in _EDITS.get(edit.get("op"), ()) or edit_problem(edit) for its in edits for edit in its):
            raise ValueError
        labelled = [{**edit, "label": network_fixes.label(fix["kind"], by)}
                    for fix, its in zip(fixes, edits, strict=True) for edit in its]
        settings = normalize_edit_features(settings_with(reading["settings"], labelled, **held))
        code = edit_features_code(settings, circles, reading.get("comments"))
    except ValueError:
        # Why may quote a value of the data, so it is told no one.
        raise networks.Refused(agent_text.message("network-fix.not-composed", editor=found.editor)) from None
    if len(code) > content.PLAN_TAIL_MAX_BYTES:
        raise networks.Refused(agent_text.message("network-fix.code-too-long", editor=found.editor,
                                                  count=f"{len(code):,}", most=f"{content.PLAN_TAIL_MAX_BYTES:,}"))
    return code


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
    """The change to land: the code that holds the fixes *asked* of *named*,
    with what its card, its answer and its Undo keep of each. The answer alone
    when it asks for kinds of problem and none of their places was mended."""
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
    code = _composed(named, found, answer["fixes"], edits, held, by)
    titles = [network_fixes.title(fix) for fix in said["fixes"]]
    summary = network_fixes.summary(len(titles), found.editor)
    return {
        "tool": TOOL, "nodeId": found.feed.node_id, "editor": found.editor, "summary": summary, "by": by, "code": code,
        "fixes": list(zip(answer["fixes"], titles, map(len, edits))), "left": left, "kept": kept,
        "answer": told if kinds else _answer(summary, by, titles, said, seen), "found": found,
    }


# ── the save ─────────────────────────────────────────────────────────────────

def _save(user_key: str, project_id: str, loop_ctx: dict, spec: dict, named: networks.Named):
    """``save``: turn on the Save output dataset of the Map Editor that holds
    the network *named*, none of whose lines it reads. The runs of a dataflow
    save for its owner alone, in the owner's Data Catalog, so the answer says
    whose runs keep the network, and how the owner starts one. One that is on
    already stays as it is, and a hosted guest, whose runs save nothing, is
    refused."""
    from utk_curio.backend.app.execution.node_exec import VISITOR_OUTPUT_REASON
    from utk_curio.backend.app.execution.save_policy import resolve_save_output_dataset
    from utk_curio.backend.app.packages import service as packages_services

    feeds = {feed.node_id: feed for feed in named.feeds if feed.reading is not None}
    if len(feeds) > 1:
        raise networks.which_editor(named.name, feeds, named.name_of)
    if any(all(feed.reading is None for feed in named.drawn.feeds_of([table]))
           for table in named.tables or named.drawn.tables or ()):
        # The network may be that layer, which no Map Editor brings: no line is read to tell.
        raise networks.which_layer(named.name, named.names)
    [(node_id, feed)] = feeds.items()
    editor, who = named.name_of(node_id), node_outputs.who_asks(loop_ctx, project_id)
    below = [one for one in named.workflow.nodes if node_id in named.workflow.upstream_nodes(one.id)]
    exports = [named.name_of(one.id) for one in below
               if packages_services.template_behavior(user_key, project_id, one.raw_type) == "data-export"]
    file = agent_text.message("network-fix.file", node=network_fixes.joined(exports) if exports else
                              agent_text.message("network-fix.file-to-connect", editor=editor))
    if is_hosted_guest(who["asker"]):
        raise networks.Refused(agent_text.message("network-fix.guest-save", why=VISITOR_OUTPUT_REASON, file=file))
    if who["owns"]:
        # The page offers Commit edits while the nodes below lack the edits.
        waits = below and (feed.reading.get("settings") or {}).get("edits") and not any(
            read.last for read in node_outputs.to_read(spec, node_id, user_key=user_key, project_id=project_id,
                                                       reader=loop_ctx.get("asker")).reads)
        saves = agent_text.message("network-fix.saves", run=agent_text.message("network-fix.run-commit") if waits else
                                   agent_text.message("network-fix.run-play"))
    else:
        saves = agent_text.message("network-fix.saves-for-owner", owner=who["owner_name"], name=who["name"], file=file)
    if resolve_save_output_dataset(agents_changes._node(spec, node_id)):
        return "ok", agent_text.message("network-fix.saves-already", editor=editor, saves=saves), None
    summary = agent_text.message("network-fix.summary-save", editor=editor)
    return agents_changes.land(user_key, project_id, loop_ctx, spec, {
        "tool": TOOL, "nodeId": node_id, "summary": summary,
        "answer": agent_text.message("change.network-saved", summary=summary, saves=saves),
    }, {"tool": TOOL, "summary": summary, "network": {
        # Whoever asked: the card names the owner to everyone else who reads it.
        "save": {"name": editor, "owner": {"account": str(who["owner"].id), "name": who["owner_name"]}, "exports": exports}}})


def _once_a_turn(loop_ctx: dict, card: dict | None) -> dict | None:
    """*card*, a refusal's, for the first refusal of the turn that has one."""
    if card is None or loop_ctx.get(_CARD_SHOWN):
        return None
    loop_ctx[_CARD_SHOWN] = True
    return card


def mint(user_key: str, project_id: str, loop_ctx: dict, req: dict):
    """``network.fix``'s checks: who asks, the Map Editor it writes in, what
    the call says, and the fixes, which the sandbox works out on the network
    as it is now, or the save (:func:`_save`); then the change lands as the
    agent's change (:func:`land`)."""
    refusal = _may_write(project_id, loop_ctx)
    if refusal is not None:
        return "refused", refusal, None
    params = req.get("params") or {}
    try:
        _known(params)
        asked = networks.lines_asked(params)
        spec = dataflow_docs.live(user_key, project_id)
        named = _named(user_key, project_id, loop_ctx, spec, params)
        if params.get("save") is True and not any(params.get(name) for name in ("kinds", "fixes", "left")):
            return _save(user_key, project_id, loop_ctx, spec, named)
        mending, left = _mending_asked(params)
        landing = _worked_out(user_key, project_id, loop_ctx, spec, named, {**mending, **asked}, left)
    except networks.Refused as refused:
        if refused.params:
            return agents_tool_rounds._refuse_params(refused.text)
        return "refused", refused.text, _once_a_turn(loop_ctx, refused.card)
    if "code" not in landing:
        return "ok", landing["answer"], None
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, {"tool": TOOL, "summary": landing["summary"]})


# ── the write ────────────────────────────────────────────────────────────────

def _outputs(results: node_outputs.ForEveryone) -> list:
    """The stored outputs *results* reads, by name, in their inputs' order."""
    return [read.file_name for read in results.held.reads] if results.held is not None else []


def _recorded(fixes: list, code: str, taken: str) -> list | None:
    """What the change keeps of each of *fixes* (``network_edits.recorded``),
    its edits as they end the list of *taken*: *code* once the saved keys are
    out of it, as the doc's write leaves it. None when that takes out more
    than values of the lines the fixes add: a part of an edit a person made,
    or a line's id."""
    count = sum(many for *_, many in fixes)

    def read(text: str) -> tuple[dict, list]:
        # What the node reads, but for the values of the fixes' own edits, and those edits.
        reading = map_edits.read(text)
        settings = reading.get("settings") or {}
        edits = settings.get("edits") or []
        first = max(0, len(edits) - count)
        bare = [{name: value for name, value in edit.items() if name != "values"} for edit in edits[first:]]
        return {**reading, "settings": {**settings, "edits": [*edits[:first], *bare]}}, edits[first:]

    held, ours = read(taken)
    if taken != code and held != read(code)[0]:
        return None
    its = iter(ours)
    return [network_edits.recorded(fix, title, [next(its) for _ in range(many)]) for fix, title, many in fixes]


def land(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict):
    """``network.fix``, landed, once nobody else is in the node: its code with
    the fixes after its own edits, in one write, as the agent's change. Who
    asked is read again, and what feeds the node is compared with what the
    fixes were worked out on. The write is tied to the code they were worked
    out on (``dataflow_docs.write``'s ``tied``): refused, the node keeps what
    it holds, the change is not kept, and the model is told to check again. A
    save, which has no code, lands by :func:`_land_save`."""
    refusal = _may_write(project_id, loop_ctx)
    if refusal is not None:
        return "refused", refusal, None
    if "code" not in proposal:
        return _land_save(user_key, project_id, loop_ctx, spec, proposal, part)
    node_id, editor, found = proposal["nodeId"], proposal["editor"], proposal["found"]
    now = dataflow_docs.read(user_key, project_id) or {}
    if agents_changes._node(now, node_id) is None:
        return "refused", agent_text.message("change.node-removed-meanwhile", node_id=repr(node_id)), None
    if _outputs(networks.for_everyone(user_key, project_id, now, found.who, found.feed)) != _outputs(found.results):
        return "refused", agent_text.message("network-fix.input-changed", editor=editor), None
    # The doc's write takes the saved keys out of what an agent writes: the
    # change keeps its edits as the node then holds them.
    actor = agents_changes.actor(user_key, spec, loop_ctx, "apply")
    keys = sink_keys.keys(dataflow=project_id, accounts=(spec.user_key, actor.by))
    code = keys.text(proposal["code"])
    fixes = _recorded(proposal["fixes"], proposal["code"], code)
    if fixes is None or keys(fixes) != fixes:
        return "refused", agent_text.message("network-fix.holds-a-key", editor=editor), None
    change = agents_changes.new_change(TOOL, proposal["summary"], nodeId=node_id, by=proposal["by"],
                                       fixes=fixes, left=proposal["left"], **proposal["kept"])
    agents_changes._node(spec, node_id)["content"] = code
    put_back = agents_changes.keep(spec, loop_ctx.get("attachment_id"), change)
    written = dataflow_docs.write(user_key, project_id, spec, actor, on_refused=lambda _refused: put_back(), tied=(node_id,))
    if written.refused:
        now = dataflow_docs.read(user_key, project_id) or {}
        if agents_changes._node(now, node_id) is None:
            return "refused", agent_text.message("change.node-removed-meanwhile", node_id=repr(node_id)), None
        return "refused", agent_text.message("network-fix.changed-meanwhile", editor=editor), None
    agents_changes.landed(loop_ctx, change, {
        "kind": "node-content-applied", "nodeId": node_id, "content": code, "agent": proposal["by"],
    })
    made = loop_ctx.setdefault(_MADE, {}).setdefault(node_id, [])
    # An answer by kinds counts the message's fixes there while no other call made any.
    answer, alone = proposal["answer"], proposal["kept"] and not made
    made += [(fix["kind"], edits, len(fix["added"]), len(fix["removed"])) for fix, _title, edits in proposal["fixes"]]
    so_far = "" if alone else f" {network_fixes.so_far(made, editor)}"
    if proposal["kept"]:
        answer = json.dumps({**answer, "summary": answer["summary"] + so_far}, ensure_ascii=False)
    else:
        answer += so_far
    shown = {**part, "network": network_fixes.block(change, sum(len(fix["edits"]) for fix in change["fixes"]))}
    return agents_changes.LANDED, answer, agents_changes.card(shown, change, network_fixes.lines(change))


def _land_save(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict):
    """The Save output dataset of a Map Editor, turned on as a settings
    change lands (``apply.land_settings``): a point of the history of its own,
    on a node that still stands. The setting is a field of the node itself."""
    node_id = proposal["nodeId"]
    change = agents_changes.new_change(TOOL, proposal["summary"], nodeId=node_id)
    agents_changes._node(spec, node_id)["saveOutputDataset"] = True
    put_back = agents_changes.keep(spec, loop_ctx.get("attachment_id"), change)
    written = dataflow_docs.write(user_key, project_id, spec, agents_changes.actor(user_key, spec, loop_ctx, "apply"),
                                  point={"kind": history.AGENT, "what": ""}, on_refused=lambda _refused: put_back(),
                                  standing=(node_id,))
    if written.refused:
        return "refused", agent_text.message("change.node-removed-meanwhile", node_id=repr(node_id)), None
    agents_changes.landed(loop_ctx, change, _save_output(node_id, True))
    return agents_changes.LANDED, proposal["answer"], agents_changes.card(part, change, [])


def _save_output(node_id: str, on: bool) -> dict:
    """What a canvas no doc binds takes of a node's Save output dataset."""
    return {"kind": "node-save-output-applied", "nodeId": node_id, "saveOutputDataset": on}


# ── the undo ─────────────────────────────────────────────────────────────────

def undo_save(user_key: str, project_id: str, attachment_id: str, change: dict, by: dict, label: str) -> list[dict]:
    """Turn the Save output dataset *change* turned on off again, a kind of
    ``changes.undo``. Refused once someone turned it off themselves: no
    history says who."""
    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    node_id = change["nodeId"]
    node = agents_changes._node(spec, node_id)
    if node is None:
        raise AgentServiceError("the node this change set is not on the canvas any more; nothing was undone.", 409)
    if node.get("saveOutputDataset") is not True:
        raise agents_changes._refused(None)
    node["saveOutputDataset"] = False
    dataflow_docs.write(user_key, project_id, spec, agents_spec_reads._person(user_key, "undo"),
                        point={"kind": history.EDIT, "what": label, "by": by})
    return [_save_output(node_id, False)]


def _taken_out(user_key: str, project_id: str, spec: dict, change: dict, fixes: list, by: dict, label: str) -> tuple:
    """Take the edits of *fixes*, some of *change*'s, out of the list its
    node holds in *spec*, in one write of the node's code as *by*'s own
    change. Everyone's other edits stay as they are, and so does a fix that
    something after it builds on (``network_edits.without``). Returns the
    list as it is then, the fixes that stayed, with why, and what a canvas no
    doc binds takes. Refused, with nothing changed, when all of them stay,
    and when the node is gone or its code is not one the node reads and
    writes back."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code, normalize_edit_features

    node_id = change["nodeId"]
    node = agents_changes._node(spec, node_id)
    if node is None:
        raise AgentServiceError("the node of these fixes is not on the canvas any more; nothing was undone.", 409)
    reading = map_edits.read(node.get("content"))
    if reading.get("problem"):
        raise agents_changes._refused(agents_changes._last_by(user_key, project_id, node_id))
    settings = reading["settings"] or {}
    calls = [one for record in attachments.list_attachments(spec) for one in record.get("changes") or []
             if isinstance(one, dict) and one.get("nodeId") == node_id and one.get("fixes")]
    held = network_edits.held(settings, calls)
    left, kept = network_edits.without(held, fixes)
    if len(left) == len(held):
        if kept:
            raise AgentServiceError(" ".join(one["message"] for one in kept), 409)
        return left, kept, []
    try:
        code = edit_features_code(normalize_edit_features({**settings, "edits": [one.edit for one in left]}),
                                  reading["circles"], reading["comments"])
    except ValueError:
        # A number typed by hand, such as 1e16, which the node reads.
        raise AgentServiceError(
            f"the list of this node holds a value Curio cannot write back as it is, such as a whole number over {2 ** 53 - 1}; "
            "nothing was undone. Change it in the node's code first.", 409) from None
    try:
        history.write_code(user_key, project_id, by, node_id, expect=node["content"], code=code, label=label)
    except history.HistoryError as exc:
        raise AgentServiceError(str(exc), exc.status) from exc
    return left, kept, [{"kind": "node-content-applied", "nodeId": node_id, "content": code, "agent": label}]


def undo(user_key: str, project_id: str, spec: dict, attachment_id: str, change: dict, by: dict, label: str,
         number: int | None) -> dict:
    """Undo the fix *number* of *change*, one of *spec*'s, or every fix left
    of it when None (:func:`_taken_out`). The change keeps which fixes are
    undone, one whose edits a person took out of the list among them, and is
    undone itself once all are; its card in the chat says the same. Both are
    told so holding the spec lock, on the change as it is by then: another
    Undo of it may tell them of its own fixes at the same moment. Answers as
    ``changes.undo`` does, with the card's ``network`` as it is now and
    ``kept``, the fixes that stayed."""
    from utk_curio.backend.app.projects import storage as projects_storage

    fixes = [fix for fix in change["fixes"] if number in (None, fix["n"])]
    if not fixes:
        raise AgentServiceError(f"fix {number} not found", 404)
    fixes = [fix for fix in fixes if fix["status"] == agents_changes.APPLIED]
    if not fixes:
        raise AgentServiceError("this fix was undone already", 409)
    left, kept, canvas = _taken_out(user_key, project_id, spec, change, fixes, by, label)
    edits = {fix["n"]: sum(one.fix is fix for one in left) for fix in change["fixes"]}
    with projects_storage.spec_write_lock(user_key, project_id):
        fresh = agents_spec_reads._live_spec_or_404(user_key, project_id)
        record = agents_spec_reads._record_or_404(fresh, attachment_id)
        change = agents_changes._change_or_404(record, change["changeId"])
        for fix in change["fixes"]:
            if not edits[fix["n"]]:
                fix["status"] = agents_changes.UNDONE
        there = [edits[fix["n"]] for fix in change["fixes"] if fix["status"] == agents_changes.APPLIED]
        if not there:
            change["status"] = agents_changes.UNDONE
        dataflow_docs.write(user_key, project_id, fresh, agents_spec_reads._person(user_key, "undo"))
        network = network_fixes.block(change, sum(there))
        if isinstance(record.get("sessionId"), str):
            sessions.update_change_status(user_key, project_id, record["sessionId"], change["changeId"], change["status"],
                                          also={"network": network, "lines": network_fixes.lines(change)})
    return {"attachmentId": attachment_id, "changeId": change["changeId"], "status": change["status"],
            "canvas": canvas, "network": network, "kept": kept}
