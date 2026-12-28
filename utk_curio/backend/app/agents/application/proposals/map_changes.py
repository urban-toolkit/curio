"""The edits an agent's tool adds to the list of the Map Editor that feeds a map, landed as one change, and their Undo.

``network.fix`` (``network_fixes.py``) ends here once its fixes are worked out,
and so does a package's tool that changes the lines a map draws
(``package_changes.py``). Such a call rewrites a node a person made, for
everyone in the dataflow, so:

* the dataflow's owner and the editors the owner invited ask it, or a hosted
  guest in a copy of their own: read on the server before the call reads
  anything, and again just before the write (:func:`may_write`);
* it writes into a Map Editor whose code the node's own reader takes, and for
  a map a call names, into one that feeds it with nothing between. With none
  there the refusal brings a card of what the user can do, once a turn
  (:func:`no_editor`, :func:`once_a_turn`);
* it writes edits that redraw, add or remove lines by their ids, each as the
  node takes it, and no code longer than a plan may be (:func:`composed`);
* the write is tied to the code the edits were worked out on and to the stored
  outputs that feed the node: what a person did meanwhile stays, and the agent
  works on what is there by then (:func:`land`);
* of the data, only the lines' ids reach the agent, the chat and the logs. The
  values a new line takes from the one it was cut from go into the code alone.

A change holds one fix or more, whatever its tool calls them: edits that go
together, under one title. A person undoes one of them or all of them from the
call's card: its edits leave the list as it is by then (:func:`undo`).

:func:`save` turns on that Map Editor's Save output dataset, for the same
people but a hosted guest, and reads and writes nothing else.
"""

from __future__ import annotations

from typing import NamedTuple

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import networks
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.domain import agent_text, content, map_changes, map_edits
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.users.capabilities import is_hosted_guest

#: The edits a fix comes out as, each with the fields it has.
_EDITS = {
    "geometry": ({"op", "ids", "geometry"},),
    "add": ({"op", "id", "geometry"}, {"op", "id", "geometry", "values"}),
    "remove": ({"op", "ids"},),
}
#: Where a turn's context says that the turn showed the card of :func:`no_editor`.
_CARD_SHOWN = "_no_editor_card_shown"
#: Where it keeps the fixes the turn made (:class:`Made`), by the tool and the
#: Map Editor they are in. Many fixes take several calls.
_MADE = "_map_changes_made"


class Made(NamedTuple):
    """A fix a message made: its *kind*, by its tool's own word, how many
    *edits* it came out as, and how many lines it *added* to the layer and
    *removed* from it."""

    kind: str
    edits: int
    added: int
    removed: int


def made_so_far(loop_ctx: dict, tool: str, node_id: str) -> list:
    """The fixes the turn's calls of *tool* made in the Map Editor *node_id*
    (:class:`Made`), in their order."""
    return list((loop_ctx.get(_MADE) or {}).get((tool, node_id)) or [])


# ── who may ─────────────────────────────────────────────────────────────────

def may_write(project_id: str, loop_ctx: dict) -> str | None:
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


def no_editor(named: networks.Named) -> networks.Refused:
    """The refusal of a call whose map no Map Editor feeds, the one that
    brings a card: what the user can do."""
    above = map_changes.joined(_givers(named))
    return networks.Refused(agent_text.message("network-fix.no-editor", above=above, node=named.name), card={
        "type": "card", "kind": "result", "title": agent_text.message("network-fix.card-title"),
        "lines": [agent_text.message("network-fix.card-line", above=above, node=named.name)],
    })


def in_an_editor(named: networks.Named) -> networks.Named:
    """*named*, the lines a call names, nothing of them read yet. Refused when
    no Map Editor holds them."""
    if not any(feed.reading is not None for feed in named.feeds):
        if _givers(named):
            raise no_editor(named)
        raise networks.Refused(agent_text.message("network.nothing-feeds", node=named.name))
    return named


def once_a_turn(loop_ctx: dict, card: dict | None) -> dict | None:
    """*card*, a refusal's, for the first refusal of the turn that has one."""
    if card is None or loop_ctx.get(_CARD_SHOWN):
        return None
    loop_ctx[_CARD_SHOWN] = True
    return card


# ── the edits, as the node's code ────────────────────────────────────────────

def writer(user_key: str, spec: dict, loop_ctx: dict) -> str:
    """The name of the agent at work, which the label of each edit it writes
    begins with, and a comma: by it the sandbox finds the edits it wrote
    before."""
    from utk_curio.sandbox.util import js_values

    record = attachments.get_attachment(spec, loop_ctx.get("attachment_id")) or {}
    return js_values.trim(agents_changes._agent_name(user_key, record))


def room_in(feed: networks.Feed) -> int:
    """The most characters the code of the Map Editor of *feed* takes beside
    its comment lines (:func:`composed`)."""
    from utk_curio.sandbox.util.feature_edits_code import EDIT_CODE_NOTE

    notes = (feed.reading or {}).get("comments") or EDIT_CODE_NOTE
    return content.PLAN_TAIL_MAX_BYTES - sum(len(line) + 1 for line in notes)


def refusal_of(project_id: str, loop_ctx: dict, named: networks.Named, feed: networks.Feed, code: str,
               meta: dict) -> str | None:
    """The sandbox's refusal *code* of edits of the lines *named* names, in the
    words of a call that writes them into the Map Editor of *feed*; None for a
    refusal a check of them has the words of."""
    editor = named.name_of(feed.node_id)
    if code == "other-key":
        return agent_text.message("network-fix.other-key", editor=editor, key=meta["key"], editor_key=meta["editorKey"])
    if code == "not-applied":
        return agent_text.message("network-fix.not-applied", editor=editor)
    if code == "bad-read" and feed.reading is None:
        # The lines are there, and no Map Editor holds them.
        raise no_editor(named)
    if code == "private":
        who = node_outputs.who_asks(loop_ctx, project_id)
        return agent_text.message("network-fix.private-no-saved", name=who["name"], owner=who["owner_name"])
    return None


def composed(named: networks.Named, found: networks.Found, labels: list, edits: list, held: dict) -> str:
    """The code of *found*'s Map Editor with *edits*, those of each fix, under
    its label of *labels*, after its own, as the page writes those a person
    makes on its map, *held* being what the node calls the layer
    (``feature_edits_code.settings_with``). Raises ``networks.Refused`` for an
    edit of another kind than a fix comes out as, or one the node would not
    read back, and for code past its most."""
    from utk_curio.sandbox.util.feature_edits_code import (
        edit_features_code, edit_problem, normalize_edit_features, settings_with)

    reading = found.feed.reading
    circles = reading.get("circles") or map_edits.circles_into(found.feed.node_id, named.workflow.edges)
    try:
        if any(set(edit) not in _EDITS.get(edit.get("op"), ()) or edit_problem(edit) for its in edits for edit in its):
            raise ValueError
        labelled = [{**edit, "label": label} for label, its in zip(labels, edits, strict=True) for edit in its]
        settings = normalize_edit_features(settings_with(reading["settings"], labelled, **held))
        code = edit_features_code(settings, circles, reading.get("comments"))
    except ValueError:
        # Why may quote a value of the data, so it is told no one.
        raise networks.Refused(agent_text.message("network-fix.not-composed", editor=found.editor)) from None
    if len(code) > content.PLAN_TAIL_MAX_BYTES:
        raise networks.Refused(agent_text.message("network-fix.code-too-long", editor=found.editor,
                                                  count=f"{len(code):,}", most=f"{content.PLAN_TAIL_MAX_BYTES:,}"))
    return code


# ── the save ─────────────────────────────────────────────────────────────────

def save(user_key: str, project_id: str, loop_ctx: dict, spec: dict, named: networks.Named, of: dict):
    """Turn on the Save output dataset of the Map Editor that holds the lines
    *named*, none of which it reads, as the change of a call of the tool *of*
    names on its card. The runs of a dataflow save for its owner alone, in the
    owner's Data Catalog, so the answer says whose runs keep them, and how the
    owner starts one. One that is on already stays as it is, and a hosted
    guest, whose runs save nothing, is refused."""
    from utk_curio.backend.app.execution.node_exec import VISITOR_OUTPUT_REASON
    from utk_curio.backend.app.execution.save_policy import resolve_save_output_dataset
    from utk_curio.backend.app.packages import service as packages_services

    feeds = {feed.node_id: feed for feed in named.feeds if feed.reading is not None}
    if len(feeds) > 1:
        raise networks.which_editor(named.name, feeds, named.name_of)
    if any(all(feed.reading is None for feed in named.drawn.feeds_of([table]))
           for table in named.tables or named.drawn.tables or ()):
        # The lines may be of that layer, which no Map Editor brings: none is read to tell.
        raise networks.which_layer(named.name, named.names)
    [(node_id, feed)] = feeds.items()
    editor, who = named.name_of(node_id), node_outputs.who_asks(loop_ctx, project_id)
    below = [one for one in named.workflow.nodes if node_id in named.workflow.upstream_nodes(one.id)]
    exports = [named.name_of(one.id) for one in below
               if packages_services.template_behavior(user_key, project_id, one.raw_type) == "data-export"]
    file = agent_text.message("network-fix.file", node=map_changes.joined(exports) if exports else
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
        "tool": of["tool"], "kind": agents_changes.NETWORK, "nodeId": node_id, "summary": summary,
        "answer": agent_text.message("change.network-saved", summary=summary, saves=saves),
    }, {**of, "summary": summary, "network": {
        # Whoever asked: the card names the owner to everyone else who reads it.
        "save": {"name": editor, "owner": {"account": str(who["owner"].id), "name": who["owner_name"]}, "exports": exports}}})


# ── the write ────────────────────────────────────────────────────────────────

def _outputs(results: node_outputs.ForEveryone) -> list:
    """The stored outputs *results* reads, by name, in their inputs' order."""
    return [read.file_name for read in results.held.reads] if results.held is not None else []


def _recorded(fixes: list, code: str, taken: str) -> list | None:
    """What the change keeps of each of *fixes* (``map_changes.recorded``),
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
    return [map_changes.recorded(fix, title, [next(its) for _ in range(many)]) for fix, title, many in fixes]


def land(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict):
    """*proposal*, a change of the lines a Map Editor holds, landed once nobody
    else is in the node: its ``code`` (:func:`composed`), in one write, as the
    agent's change. Who asked is read again, and what feeds the node is
    compared with what the edits were worked out on, ``found``. The write is
    tied to the code they were worked out on (``dataflow_docs.write``'s
    ``tied``): refused, the node keeps what it holds, the change is not kept,
    and the model is told to look again. A save, which has no code, lands by
    :func:`_land_save`.

    ``fixes`` has each fix, ``n``, its ``kind`` and the lines it touched
    (``map_changes.recorded``), with its title and how many edits it is;
    ``left``, what stays as it is; ``by``, the agent's name, which its labels
    begin with; and ``kept``, what else the change keeps. ``answers`` gives
    what the model reads, handed the fixes the turn's calls of the tool made in
    this Map Editor before, and those of this one (:class:`Made`)."""
    refusal = may_write(project_id, loop_ctx)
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
    change = agents_changes.new_change(proposal["tool"], proposal["summary"], agents_changes.NETWORK, nodeId=node_id,
                                       by=proposal["by"], fixes=fixes, left=proposal["left"], **proposal["kept"])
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
    before = made_so_far(loop_ctx, proposal["tool"], node_id)
    made = [Made(fix["kind"], edits, len(fix["added"]), len(fix["removed"])) for fix, _title, edits in proposal["fixes"]]
    loop_ctx.setdefault(_MADE, {})[proposal["tool"], node_id] = before + made
    shown = {**part, "network": map_changes.block(change, sum(len(fix["edits"]) for fix in change["fixes"]))}
    return agents_changes.LANDED, proposal["answers"](before, made), agents_changes.card(
        shown, change, map_changes.lines(change))


def _land_save(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict):
    """The Save output dataset of a Map Editor, turned on as a settings
    change lands (``apply.land_settings``): a point of the history of its own,
    on a node that still stands. The setting is a field of the node itself."""
    node_id = proposal["nodeId"]
    change = agents_changes.new_change(proposal["tool"], proposal["summary"], agents_changes.NETWORK, nodeId=node_id)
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


def taken_out(user_key: str, project_id: str, spec: dict, change: dict, fixes: list, by: dict, label: str,
              these: str = "these changes") -> tuple:
    """Take the edits of *fixes*, some of *change*'s, out of the list its
    node holds in *spec*, in one write of the node's code as *by*'s own
    change. Everyone's other edits stay as they are, and so does a fix that
    something after it builds on (``map_changes.without``). Returns the
    list as it is then, the fixes that stayed, with why, and what a canvas no
    doc binds takes. Refused, with nothing changed, when all of them stay,
    and when the node is gone or its code is not one the node reads and
    writes back. *these* is what its tool calls them."""
    from utk_curio.sandbox.util.feature_edits_code import edit_features_code, normalize_edit_features

    node_id = change["nodeId"]
    node = agents_changes._node(spec, node_id)
    if node is None:
        raise AgentServiceError(f"the node of {these} is not on the canvas any more; nothing was undone.", 409)
    reading = map_edits.read(node.get("content"))
    if reading.get("problem"):
        raise agents_changes._refused(agents_changes._last_by(user_key, project_id, node_id))
    settings = reading["settings"] or {}
    calls = [one for record in attachments.list_attachments(spec) for one in record.get("changes") or []
             if isinstance(one, dict) and one.get("nodeId") == node_id and one.get("fixes")]
    held = map_changes.held(settings, calls)
    left, kept = map_changes.without(held, fixes)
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
         number: int | None, *, take_out=taken_out, called: str = "change") -> dict:
    """Undo the fix *number* of *change*, one of *spec*'s, or every fix left
    of it when None (:func:`taken_out`). The change keeps which fixes are
    undone, one whose edits a person took out of the list among them, and is
    undone itself once all are; its card in the chat says the same. Both are
    told so holding the spec lock, on the change as it is by then: another
    Undo of it may tell them of its own fixes at the same moment. Answers as
    ``changes.undo`` does, with the card's ``network`` as it is now and
    ``kept``, the fixes that stayed. *called* is what its tool calls a fix,
    and *take_out* takes them out in its words."""
    from utk_curio.backend.app.projects import storage as projects_storage

    fixes = [fix for fix in change["fixes"] if number in (None, fix["n"])]
    if not fixes:
        raise AgentServiceError(f"{called} {number} not found", 404)
    fixes = [fix for fix in fixes if fix["status"] == agents_changes.APPLIED]
    if not fixes:
        raise AgentServiceError(f"this {called} was undone already", 409)
    left, kept, canvas = take_out(user_key, project_id, spec, change, fixes, by, label)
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
        network = map_changes.block(change, sum(there))
        if isinstance(record.get("sessionId"), str):
            sessions.update_change_status(user_key, project_id, record["sessionId"], change["changeId"], change["status"],
                                          also={"network": network, "lines": map_changes.lines(change)})
    return {"attachmentId": attachment_id, "changeId": change["changeId"], "status": change["status"],
            "canvas": canvas, "network": network, "kept": kept}
