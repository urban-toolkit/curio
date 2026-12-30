"""An agent's change to the dataflow: made at once, as a person's edit is, and undone by kind.

A mutate tool that changes the dataflow lands as soon as its checks pass:
``dashboard.write``, ``node.content.write``, ``node.settings.write``,
``node.create``, ``dataflow.plan.write``, ``scenario.duplicate``,
``view.select`` and ``network.fix``, and the runtime's own writes of them (a
delegated node's code, notes, a validated node's code). Each
lands through the dataflow's doc (``dataflow_docs.write``), the agent the
origin of its transaction, so every tab bound to the doc gets it at once and
the history records it as the agent's (``collaboration/history.py``: "Node
Builder, asked by Ana"). A node's code or settings, the dashboard's tiles, a
new node and a scenario's copy are one write; a plan is one write a step, each
under the change's id
(``plans._land_dataflow_plan``). A new
node is dragged in from its template's tile as a person drags it, and lands as
the drop ends, the agent's one action then (``in_the_room.act``). A tab no doc
binds takes the change from the run's stream (:func:`take_landed`), playing
its drags first.
Before a change lands on nodes a person holds (their focus in the node,
``room_state``'s soft lock), it waits for them, up to :data:`LOCK_WAIT_S`: for
anyone but the person who asked (``agent_peers.wait_for_people``). A node's
code, spec, widgets or settings, and its tile, land held by the agent the change is by, in the
dataflow's room (``in_the_room``): it takes the node's lock, names the node in
its state, writes, and keeps both a second while a tab is bound, so every tab
shows the node's code as it lands. A selection in a view waits for nobody and
takes no lock, as a click takes none: the agent's state alone names the view's
node, for the same moment. Its ``change`` event says what the agent's state
said (``writing``), for a tab no doc binds.
A node's settings, a selection and the edits of a map's lines land on the
dataflow read again right before their write (:func:`as_it_is_now`), as the
dashboard's tiles do, and not at all once their turn stopped.

The attachment keeps its changes (``changes``, the last :data:`CHANGES_KEPT`),
each with what its Undo needs, and the turn carries each one's card (a part of
type ``change``). A change of a node's code or settings whose write is refused
is not kept, and lets go of none kept before it (:func:`keep`). Undo
(:func:`undo`) is a person's change, by kind, through the history's checked
writes:

* a node's code gets its before back, only while the node holds the agent's
  code (``history.write_code``);
* a new node goes, with its connections, only while it holds what the agent
  gave it;
* a scenario's copy goes, its nodes with their connections and its scenario,
  only while each copy holds the code it was given and the scenario holds no
  other node (``duplicates.undo``);
* the dashboard's tiles get their pin, place and size back, as a new point,
  only while each holds what the agent wrote (``dashboard_writes.undo``);
* a view gets back the agent's selection it held before, or none, as a new
  point, only while it holds the one the agent wrote
  (``view_selects.undo``);
* the fixes of a network go one at a time, or all that are left, their edits
  taken out of the list their Map Editor holds, where everyone's other edits
  stay as they are. A fix stays while the list holds an edit of its own that
  a person changed, or something after it that builds on it: the change
  stays applied until its last fix goes (``map_changes.undo``);
* a network's save turns the Map Editor's Save output dataset off again, as a
  new point, only while it is on (``map_changes.undo_save``);
* settings get their old values back, as a new point, only while they hold
  what the agent set;
* a plan puts back the dataflow as its first write found it
  (``history.put_back``), as a version made from the one on the canvas and
  named after the Undo, with what a person wrote before it that made no
  version of its own, only while nobody changed the dataflow between its
  writes and nothing it puts back outside the plan's own nodes changed
  since: so a node it removed comes back with its connections. It takes
  back only what the plan wrote: a field of the dataflow the plan did not
  write stays as it is now, and holds the Undo back only when the put-back
  would change it, as a scenario made after the plan that holds one of its
  nodes. The goal never holds it back, changed between its writes or after
  them: it goes back only when the plan set it and it still reads what the
  plan wrote as the put-back writes. When people typed into the plan's
  nodes since it landed, it asks first, changing nothing, and goes ahead
  only when asked again to undo anyway (``plans._undo_plan``).

A change kept from before a Spatial Join's operation and output were its
widgets, when the join kept them at ``metadata.spatialJoin``, is undone as the
saved-join rule converts the join (``projects/saved_joins.py``): a join it
created is compared as it reads now, with its code, and its change of the
setting is a change of the widgets the setting's keys are saved for, put back
to the values the rule gives them.

Refused, nothing changes, and the answer says who changed it, or what in the
list builds on the fix.
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
import uuid
from typing import Callable

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tools as agents_tools
from utk_curio.backend.app.agents.application.proposals import apply as agents_apply
from utk_curio.backend.app.agents.application.proposals import dashboard_writes as agents_dashboard_writes
from utk_curio.backend.app.agents.application.proposals import duplicates as agents_duplicates
from utk_curio.backend.app.agents.application.proposals import followed_names
from utk_curio.backend.app.agents.application.proposals import map_changes as agents_map_changes
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans
from utk_curio.backend.app.agents.application.proposals import view_selects as agents_view_selects
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import node_settings
from utk_curio.backend.app.agents.domain import widget_grammar
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.collaboration import agent_peers
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.execution.code_references import normalize_widgets
from utk_curio.backend.app.projects import saved_joins

#: The kinds of change. ``network`` is that of edits of the lines a map draws,
#: in the list of the Map Editor that feeds it, and of its save.
CONTENT, SETTINGS, NODE, PLAN, SCENARIO = "content", "settings", "node", "plan", "scenario"
DASHBOARD = "dashboard"
SELECTION = "selection"
NETWORK = "network"
#: The kind each tool of Curio's lands, as its contract says: a package's tool
#: says it with each change (:func:`_kind_of`).
KIND_OF_TOOL = {tool_id: contract.change for tool_id, contract in agents_tools.REGISTRY.items() if contract.lands}
#: Curio's tools whose work lands as the agent's change.
CHANGE_TOOLS = frozenset(KIND_OF_TOOL)
#: The status a landed change has, and the one its Undo gives it.
APPLIED, UNDONE = "applied", "undone"
#: The tool status a landed change answers the model with.
LANDED = "applied"
#: How many of its changes an attachment keeps, newest last.
CHANGES_KEPT = 50
#: Seconds an agent's change waits while a person holds a node it changes.
LOCK_WAIT_S = 30.0
_LOCK_POLL_S = 0.25


# ── waiting on a person ──────────────────────────────────────────────────────

def wait_for_people(project_id: str, node_ids: list, asker=None, *, sign_in: str | None = None,
                    peer: agent_peers.Peer | None = None) -> str | None:
    """Wait while someone other than *asker*, the account that asked, holds
    one of *node_ids*, as one person waits for another to leave a node, up to
    :data:`LOCK_WAIT_S`: the name of who still holds one then, or None. A run
    outside a request (a job's thread) names its asker; a request's is its
    user. On the guest account, *sign_in* is the sign-in that asked: another
    guest's lock holds the agent back. *peer*, the agent at work, never holds
    itself back; another agent's lock holds it (``agent_peers.wait_for_people``)."""
    if asker is None:
        asker = getattr(agents_spec_reads._acting_user(), "id", None)
    return agent_peers.wait_for_people(
        project_id, node_ids, asker, asker_sign_in=sign_in, peer=peer,
        within=LOCK_WAIT_S, poll=_LOCK_POLL_S, clock=time.monotonic, sleep=time.sleep,
    )


# ── landing ──────────────────────────────────────────────────────────────────

def land(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict):
    """Land the change *proposal* holds, which its mint checked against
    *spec*, the dataflow it read; *part* is what its card shows. Waits first
    while a person holds a node it changes. A node's content or settings, the
    fixes of a network in its Map Editor or its save, and the dashboard's
    tiles, land held by the change's agent in the room (:func:`_land_held`);
    a new node, a plan and a scenario's copy land as that agent's actions, one
    at a time, each new node dragged in (:func:`_land_played`). Returns the
    tool's ``(status, text for the model, the change's card)``: :data:`LANDED`,
    or ``refused`` with no card when nothing changed."""
    kind = _kind_of(proposal)
    if kind == SELECTION:
        return _land_unheld(user_key, project_id, loop_ctx, spec, proposal, part, agents_view_selects.land)
    if kind == DASHBOARD:
        return _land_held(user_key, project_id, loop_ctx, spec, proposal, part, agents_dashboard_writes.land)
    if kind == CONTENT:
        return _land_held(user_key, project_id, loop_ctx, spec, proposal, part, agents_apply.land_content)
    if kind == SETTINGS:
        return _land_held(user_key, project_id, loop_ctx, spec, proposal, part, agents_apply.land_settings)
    if kind == NETWORK:
        return _land_held(user_key, project_id, loop_ctx, spec, proposal, part, agents_map_changes.land)
    lander = {NODE: agents_apply.land_node, PLAN: agents_plans._land_dataflow_plan,
              SCENARIO: agents_duplicates.land}[kind]
    return _land_played(user_key, project_id, loop_ctx, spec, proposal, part, lander)


def _kind_of(proposal: dict) -> str:
    """The kind of the change *proposal* holds: the one it names, or its
    tool's."""
    return proposal.get("kind") or KIND_OF_TOOL[proposal["tool"]]


def _land_unheld(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict, lander):
    """Land a selection in a view as the agent the change is by, at work in
    the room (joined for the write, or the run's own), with no wait and no
    lock: it changes no node's code or settings, which a person types in. Its
    state names the view's node, writing a selection, from just before the
    write to a second after while a tab is bound, so every tab shows the
    agent's chip on the view; each ``change`` event of the write carries what
    its state said (``writing``)."""
    who = agents_room.asker_of(loop_ctx)
    with agents_room.at_work(user_key, project_id, loop_ctx.get("attachment_id"), spec=spec, who=who) as peer:
        if peer is None:
            return lander(user_key, project_id, loop_ctx, spec, proposal, part)
        with agent_peers.holding(peer, (proposal["nodeId"],), agent_peers.SELECTION, lock=False) as hold:
            before = len(loop_ctx.get("_landed") or [])
            outcome = lander(user_key, project_id, loop_ctx, spec, proposal, part)
            if outcome[0] != LANDED:
                hold.keep = False  # nothing landed: nothing to show a second
                return outcome
            _say_what_it_wrote(loop_ctx, before, agents_room.writing(peer, hold))
            return outcome


def _land_played(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict, lander):
    """Land a new node or a plan as the agent the change is by, at work in
    the room (joined for the landing, or the run's own): after anyone else in
    a node it removes, its actions one at a time (``in_the_room.act``)."""
    who = agents_room.asker_of(loop_ctx)
    with agents_room.at_work(user_key, project_id, loop_ctx.get("attachment_id"), spec=spec, who=who) as peer:
        held = wait_for_people(project_id, _nodes_it_changes(proposal), loop_ctx.get("asker_id"),
                               sign_in=who.sign_in, peer=peer)
        if held:
            return "refused", agent_text.message("change.person-editing", name=held), None
        return lander(user_key, project_id, loop_ctx, spec, proposal, part, peer=peer)


def _land_held(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict, lander):
    """Land a node's content or settings as the agent the change is by, the
    agent of its attachment, at work in the room (joined for the write, or
    the run's own): after anyone else in the node, it takes the node's lock,
    names the node in its state, writes, and keeps both a second while a tab
    is bound. Each ``change`` event of the write carries what its state said
    (``writing``)."""
    nodes = _nodes_it_changes(proposal)
    who = agents_room.asker_of(loop_ctx)
    with agents_room.at_work(user_key, project_id, loop_ctx.get("attachment_id"), spec=spec, who=who) as peer:
        held = wait_for_people(project_id, nodes, loop_ctx.get("asker_id"), sign_in=who.sign_in, peer=peer)
        if held:
            return "refused", agent_text.message("change.person-editing", name=held), None
        if peer is None:
            return lander(user_key, project_id, loop_ctx, spec, proposal, part)
        # The wait is done: the lock now, or the name of who took it meanwhile.
        with agent_peers.holding(peer, nodes, _writes_of(spec, proposal), within=0) as hold:
            if hold.held_by is not None:
                return "refused", agent_text.message("change.person-editing", name=hold.held_by), None
            before = len(loop_ctx.get("_landed") or [])
            outcome = lander(user_key, project_id, loop_ctx, spec, proposal, part)
            if outcome[0] != LANDED:
                hold.keep = False  # nothing landed: nothing to show a second
                return outcome
            hold.did = tuple(("changed", "node", node_id) for node_id in nodes)
            _say_what_it_wrote(loop_ctx, before, agents_room.writing(peer, hold))
            return outcome


def _writes_of(spec: dict, proposal: dict) -> str:
    """What a held change writes on its nodes, as the agent's lock and state
    say it: a node's code or spec, its widgets' values or its settings, or the
    dashboard's pins and tiles. The fixes of a network are the node's
    ``code``, and its save is a setting."""
    kind = _kind_of(proposal)
    if kind == CONTENT or "code" in proposal:
        return agents_room.content_writes(spec, proposal["nodeId"])
    if kind == DASHBOARD:
        return agent_peers.PINS
    return agents_room.settings_writes(proposal.get("settings"))


def as_it_is_now(user_key: str, project_id: str, loop_ctx: dict, proposal: dict) -> tuple:
    """``(spec, None)``: the dataflow read again, for *proposal*, worked out on
    it as it was before, to land on right after: what others did since stays,
    and its Undo puts back what was there right before it. ``(None, why)``
    when it does not land: its turn stopped, the node it changes was removed,
    or what it was worked out on is something else by now, as its ``unless``
    says of that dataflow."""
    stopping = loop_ctx.get("stopping")
    if stopping is not None and stopping():
        return None, agent_text.message("change.turn-stopped")
    spec, node_id = dataflow_docs.live(user_key, project_id), proposal["nodeId"]
    if spec is None:
        return None, agent_text.message("mint.no-saved-spec")
    if _node(spec, node_id) is None:
        return None, agent_text.message("change.node-removed-meanwhile", node_id=repr(node_id))
    why = proposal["unless"](spec) if proposal.get("unless") is not None else None
    return (spec, None) if why is None else (None, why)


def _say_what_it_wrote(loop_ctx: dict, before: int, writing: dict) -> None:
    """Give each change the write noted after the first *before*
    (:func:`landed`) what the agent's state said as it wrote (*writing*), for
    a tab no doc binds."""
    for entry in (loop_ctx.get("_landed") or [])[before:]:
        entry["writing"] = writing


def _nodes_it_changes(proposal: dict) -> list:
    """The nodes already on the canvas a change changes: the ones whose tiles
    it pins, places or sizes, the one whose code or settings it writes, the
    ones a plan removes."""
    kind = _kind_of(proposal)
    if kind == DASHBOARD:
        return [tile["id"] for tile in proposal.get("tiles") or []]
    if kind in (CONTENT, SETTINGS, NETWORK):
        return [proposal["nodeId"]]
    if kind == PLAN:
        return list((proposal.get("plan") or {}).get("removeNodes") or [])
    return []


def new_change(tool: str, summary: str, kind: str | None = None, **fields) -> dict:
    """A change record of *tool*, applied, with a new id and *fields*: of the
    kind *kind*, or the tool's."""
    return {"changeId": uuid.uuid4().hex, "tool": tool, "kind": kind or KIND_OF_TOOL[tool],
            "summary": summary, "status": APPLIED, **fields}


def keep(spec: dict, attachment_id: str | None, change: dict) -> Callable[[], None]:
    """Keep *change* on the attachment that made it, in *spec*, which the
    change's own write writes. A change kept already, such as a plan landing
    a step at a time, is kept as it is now, where it was. Returns what puts
    the attachment's changes back as they were, for a write that is refused,
    so nothing of it is the dataflow's: the change taken off, and the oldest
    change, which keeping one more than :data:`CHANGES_KEPT` let go, kept
    again."""
    record = attachments.get_attachment(spec, attachment_id) if attachment_id else None
    if record is None:
        return lambda: None
    had = "changes" in record
    was = record.get("changes")
    kept = [c for c in was or [] if isinstance(c, dict)]
    at = next((i for i, c in enumerate(kept) if c.get("changeId") == change["changeId"]), None)
    if at is None:
        kept.append(change)
    else:
        kept[at] = change
    record["changes"] = kept[-CHANGES_KEPT:]

    def put_back() -> None:
        if had:
            record["changes"] = was
        else:
            record.pop("changes", None)

    return put_back


def actor(user_key: str, spec: dict, loop_ctx: dict, what: str) -> dataflow_docs.Actor:
    """Who a change is by: the agent of the attachment that made it, asked
    by the account that asked it (``spec_reads._agent_actor``): on a job's
    thread, the person the job took when it started (``loop_ctx["asker"]``)."""
    return agents_spec_reads._agent_actor(user_key, spec, loop_ctx.get("attachment_id"), what,
                                          loop_ctx.get("asker"))


def card(part: dict, change: dict, lines: list[str]) -> dict:
    """The turn's card of *change*: what its mint showed (*part*: summary,
    preview, settings, plan, source, validation), as a change that landed."""
    out = {key: value for key, value in part.items() if key not in ("type", "proposalId", "pins", "status")}
    pins = part.get("pins") or {}
    # A new node's kind, and whether the sandbox can run it, which its card says.
    out.update({key: pins[key] for key in ("nodeType", "executable") if key in pins})
    out.update({"type": "change", "changeId": change["changeId"], "kind": change["kind"],
                "summary": change["summary"], "status": APPLIED, "lines": list(lines)})
    if change.get("nodeId"):
        out["nodeId"] = change["nodeId"]
    if change.get("planId"):
        # The plan's rows read its ledger, on the attachment, by this id.
        out["planId"] = change["planId"]
    if "goalSet" in change:
        # The dataflow's goal, which the plan gave a dataflow that had none.
        out["goalSet"] = change["goalSet"]
    return out


def landed(loop_ctx: dict, change: dict, canvas: dict | list, *, steps: list | None = None) -> None:
    """Note that *change* landed, for the run's stream: a tab no doc binds
    takes *canvas*, its canvas mutation, through its canvas bridge. *steps*,
    for a change played as the agent's actions, say how the room's tabs saw it
    land, in order: each step's canvas mutation, with ``dragged``, the drag
    played before it (``in_the_room.dragged``), when it had one; a tab no doc
    binds plays them in place of *canvas*."""
    entry = {
        "changeId": change["changeId"],
        "attachmentId": loop_ctx.get("attachment_id"),
        "tool": change["tool"],
        "canvas": canvas,
    }
    if steps:
        entry["steps"] = [{key: value for key, value in step.items() if value is not None} for step in steps]
    loop_ctx.setdefault("_landed", []).append(entry)


def take_landed(loop_ctx: dict) -> list[dict]:
    """The changes that landed since the last take, for the stream."""
    out = list(loop_ctx.get("_landed") or [])
    if out:
        loop_ctx["_landed"].clear()
    return out


def settings_basis(node: dict, change: dict) -> str:
    """The digest of what *change* touches on *node*, as the node reads it:
    its type, each setting the change names as the node does it
    (``node_settings.saved``) and each widget it gives a value to."""
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    values = change.get("widgets") or {}
    touched = {
        "type": node.get("type"),
        "settings": {key: setting for key, setting in node_settings.saved(metadata).items() if key in change},
        "widgets": [widget for widget in normalize_widgets(metadata.get("widgets")) if widget["name"] in values],
    }
    return hashlib.sha256(json.dumps(touched, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def hold_declared_widgets(node: dict, declared: list | None) -> None:
    """Give the saved *node* each of *declared*, widgets its template
    declares that it holds none of (a node with neither code nor a spec,
    saved before its template declared them), at the template's default,
    before a change sets their values: as its Widgets tab gives the node one
    when a person sets it there."""
    if not declared:
        return
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    metadata["widgets"] = widget_grammar.with_declared(normalize_widgets(metadata.get("widgets")), declared)
    node["metadata"] = metadata


def write_settings(node: dict, change: dict) -> None:
    """Write the settings *change* gives into the saved *node*: each setting
    as the node stores it once picked, and each widget's value."""
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    node_settings.write(metadata, change)
    if "widgets" in change:
        metadata["widgets"] = widget_grammar.with_values(normalize_widgets(metadata.get("widgets")), change["widgets"])
    if metadata:
        node["metadata"] = metadata
    else:
        node.pop("metadata", None)


def settings_undone(node: dict, change: dict) -> list[dict]:
    """What puts back the settings *change* would change on *node*, read
    before it does: each setting it names back to its default, then to the
    node's own, and each widget it sets back to its value, as settings
    changes the canvas's setters take in turn. A setting's default is the
    change ``{}`` makes as its node's select picks it
    (``node_settings.parse_change``: a Data Pool's two modes at OVERWRITE,
    a view's every image column), which the node's write takes too: a bare
    ``{}`` there keeps what the node holds."""
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    saved = node_settings.saved(metadata)
    keys = [key for key in change if key != "widgets"]
    first, _problems = node_settings.parse_change({key: {} for key in keys}, "undo")
    if "widgets" in change:
        first["widgets"] = {
            widget["name"]: widget.get("value", widget.get("default"))
            for widget in normalize_widgets(metadata.get("widgets")) if widget["name"] in change["widgets"]
        }
    steps = [first] if first else []
    then = {key: copy.deepcopy(saved[key]) for key in keys if saved.get(key)}
    if then:
        steps.append(then)
    return steps


# ── undo ─────────────────────────────────────────────────────────────────────

def _by(user) -> dict:
    """*user* as the history names a person."""
    return {"kind": "person", "account": str(user.id), "name": getattr(user, "name", None) or getattr(user, "username", None)}


def _agent_name(user_key: str, record: dict) -> str:
    return agents_spec_reads._agent_name(user_key, str(record.get("coord") or "")) or "the agent"


def _node(spec: dict, node_id: str) -> dict | None:
    return next((n for n in (spec.get("dataflow") or {}).get("nodes") or []
                 if isinstance(n, dict) and n.get("id") == node_id), None)


def _refused(by: dict | None, what: str = "node") -> AgentServiceError:
    name = (by or {}).get("name") or "Someone"
    return AgentServiceError(f"{name} changed this {what} after; nothing was undone.", 409)


def _last_by(user_key: str, project_id: str, node_id: str) -> dict | None:
    """Who made the node *node_id*'s newest entry, as the history names them."""
    try:
        found = history.entries(user_key, project_id, node_id)["entries"]
    except Exception:  # noqa: BLE001 - a refusal names someone even with no history
        return None
    return (found[-1] or {}).get("by") if found else None


def _change_or_404(record: dict, change_id: str) -> dict:
    """The change *change_id* the attachment *record* keeps."""
    change = next((c for c in record.get("changes") or [] if isinstance(c, dict) and c.get("changeId") == change_id), None)
    if change is None:
        raise AgentServiceError(f"change {change_id!r} not found", 404)
    return change


def undo(user_key: str, project_id: str, attachment_id: str, change_id: str, user, *, anyway: bool = False,
         fix: int | None = None) -> dict:
    """Undo the change *change_id* the attachment's agent made, as *user*'s
    own change, by its kind (the module's docstring). Answers the change's
    new status and the canvas mutations a tab no doc binds takes; refused
    with a 409 whose message names who changed what it changed.

    A plan's Undo asks first when people typed into the plan's nodes since
    it landed (``plans._undo_plan``): it answers the change as it is,
    applied, with who typed where (``typed``), and changes nothing. *anyway*
    takes the plan away all the same; the change and its card keep who
    typed where, which the card's Undone line says.

    A change of a network's fixes is undone one *fix*, by its number, at a
    time, or all that is left of it (``map_changes.undo``)."""
    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    record = agents_spec_reads._record_or_404(spec, attachment_id)
    change = _change_or_404(record, change_id)
    if fix is not None and "fixes" not in change:
        raise AgentServiceError("this change has no fixes to undo one at a time", 400)
    if change.get("status") != APPLIED:
        raise AgentServiceError("this change was undone already", 409)
    by = _by(user)
    label = f"Undid {_agent_name(user_key, record)}'s change"
    if "fixes" in change:
        return agents_map_changes.undo(user_key, project_id, spec, attachment_id, change, by, label, fix)
    typed: list[dict] = []
    if change["kind"] == PLAN:
        try:
            canvas, typed = agents_plans._undo_plan(user_key, project_id, attachment_id, change, by, label,
                                                    anyway=anyway)
        except agents_plans.AsksFirst as asks:
            # Nothing was undone: the card asks first, naming who typed where.
            return {"attachmentId": attachment_id, "changeId": change_id, "status": APPLIED, "canvas": [],
                    "typed": asks.typed}
    else:
        undo_kind = {DASHBOARD: agents_dashboard_writes.undo, CONTENT: _undo_content, NODE: _undo_node,
                     SETTINGS: _undo_settings, SCENARIO: agents_duplicates.undo,
                     SELECTION: agents_view_selects.undo, NETWORK: agents_map_changes.undo_save}[change["kind"]]
        canvas = undo_kind(user_key, project_id, attachment_id, change, by, label)
    fresh = agents_spec_reads._live_spec_or_404(user_key, project_id)
    fresh_record = agents_spec_reads._record_or_404(fresh, attachment_id)
    # Any other kind's change is marked undone here; a plan's Undo marked its own under the spec lock it undid it in.
    marked_undone(fresh_record, change_id, typed)
    dataflow_docs.write(user_key, project_id, fresh, agents_spec_reads._person(user_key, "undo"))
    if isinstance(fresh_record.get("sessionId"), str):
        sessions.update_change_status(user_key, project_id, fresh_record["sessionId"], change_id, UNDONE,
                                      also={"typed": copy.deepcopy(typed)} if typed else None)
    return {"attachmentId": attachment_id, "changeId": change_id, "status": UNDONE, "canvas": canvas,
            **({"typed": typed} if typed else {})}


def marked_undone(record: dict, change_id: str, typed: list[dict]) -> None:
    """Mark the attachment *record*'s change *change_id* undone, keeping who
    typed where (*typed*) when someone did, for its card's Undone line."""
    for kept in record.get("changes") or []:
        if isinstance(kept, dict) and kept.get("changeId") == change_id:
            kept["status"] = UNDONE
            if typed:
                kept["typed"] = copy.deepcopy(typed)


def _undo_content(user_key, project_id, attachment_id, change, by, label) -> list[dict]:
    """The code the change wrote goes, and the node takes back the code it
    held before, while it still holds what the change wrote. The widgets the
    change added with its code (``widgets``) go with it, in the same write,
    and only while each is as the change wrote it, its value among it:
    otherwise nothing is undone, naming who changed the node."""
    added = [widget for widget in change.get("widgets") or [] if isinstance(widget, dict)]
    node = _node(agents_spec_reads._live_spec_or_404(user_key, project_id), change["nodeId"]) if added else None
    if node is not None:
        metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
        held = {widget["name"]: widget for widget in normalize_widgets(metadata.get("widgets"))}
        if any(held.get(widget["name"]) != widget for widget in normalize_widgets(added)):
            raise _refused(_last_by(user_key, project_id, change["nodeId"]))
    try:
        history.write_code(user_key, project_id, by, change["nodeId"], expect=change["content"],
                           code=change["before"], label=label,
                           drop_widgets=tuple(widget.get("name") for widget in added))
    except history.HistoryError as exc:
        raise AgentServiceError(str(exc), exc.status) from exc
    # The node's history in the tab names the entry as the server's does.
    return [{"kind": "node-content-applied", "nodeId": change["nodeId"], "content": change["before"], "agent": label}]


def _undo_node(user_key, project_id, attachment_id, change, by, label) -> list[dict]:
    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    dataflow = spec.setdefault("dataflow", {})
    gone = []
    for created in change.get("created") or []:
        node = _node(spec, created["id"])
        if node is None:
            continue
        # A join created before it had code reads with its code now.
        made = saved_joins.converted_node(created)
        if node.get("type") != made.get("type") or (node.get("content") or "") != (made.get("content") or ""):
            raise _refused(_last_by(user_key, project_id, created["id"]))
        gone.append(created["id"])
    if not gone:
        raise AgentServiceError("the node this change added is not on the canvas any more; nothing was undone.", 409)
    edges = [e for e in dataflow.get("edges") or [] if isinstance(e, dict)]
    removed_edges = [str(e.get("id")) for e in edges if e.get("source") in gone or e.get("target") in gone]
    dataflow["edges"] = [e for e in edges if str(e.get("id")) not in removed_edges]
    dataflow["nodes"] = [n for n in dataflow.get("nodes") or [] if not (isinstance(n, dict) and n.get("id") in gone)]
    pruned = attachments.prune_orphaned_attachments(spec)
    write_without_connections(user_key, project_id, spec, label, by)
    sessions.delete_sessions_of(user_key, project_id, pruned)
    return [{"kind": "plan-removals", "planId": f"undo:{change['changeId']}", "removedNodeIds": gone,
             "removedEdgeIds": removed_edges}]


def write_without_connections(user_key: str, project_id: str, spec, label: str, by: dict) -> None:
    """Write *spec*, the dataflow once an Undo took nodes out with their
    connections, as the person's change *label*: the names in the texts of the
    others follow (``followed_names.py``)."""
    def write(now):
        return dataflow_docs.write(user_key, project_id, now, agents_spec_reads._person(user_key, "undo"),
                                   point={"kind": history.GRAPH, "what": label, "by": by})

    names = followed_names.Following(user_key, project_id, spec)
    names.follow(spec["dataflow"])
    names.settle(write(spec), write)


def _undo_settings(user_key, project_id, attachment_id, change, by, label) -> list[dict]:
    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    node = _node(spec, change["nodeId"])
    if node is None:
        raise AgentServiceError("the node this change set is not on the canvas any more; nothing was undone.", 409)
    if saved_joins.SETTING in (change.get("settings") or {}):
        holds, steps = _join_change_from_before(node, change)
    else:
        holds, steps = settings_basis(node, change["settings"]) == change.get("basisAfter"), change.get("undo") or []
    if not holds:
        raise _refused(_last_by(user_key, project_id, change["nodeId"]))
    for step in steps:
        write_settings(node, step)
    dataflow_docs.write(user_key, project_id, spec, agents_spec_reads._person(user_key, "undo"),
                        point={"kind": history.EDIT, "what": label, "by": by})
    return [{"kind": "node-settings-applied", "nodeId": change["nodeId"], "settings": step} for step in steps]


def _join_change_from_before(node: dict, change: dict) -> tuple[bool, list[dict]]:
    """A change of a Spatial Join's setting kept from before its operation
    and output were its widgets, as the saved-join rule converts the join
    (``saved_joins.widget_values``): whether *node*, the join now, still holds
    in each widget the change's keys are saved for the value the change set,
    and the steps that put back the values they held before it, a widget
    change as any widget change's Undo writes.

    The change kept what it set (``settings``) and the steps back to the
    setting before it (``undo``: the join's defaults, then its own setting),
    each in the old shape."""
    given = change["settings"].get(saved_joins.SETTING)
    given = given if isinstance(given, dict) else {}
    before: dict = {}
    for step in change.get("undo") or []:
        setting = step.get(saved_joins.SETTING) if isinstance(step, dict) else None
        before.update(setting if isinstance(setting, dict) else {})
    names = saved_joins.widgets_of(given)
    if not names:
        return True, []
    after, back = saved_joins.widget_values({**before, **given}), saved_joins.widget_values(before)
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    now = {widget["name"]: widget.get("value", widget.get("default"))
           for widget in normalize_widgets(metadata.get("widgets"))}
    holds = all(now.get(name) == after[name] for name in names)
    return holds, [{"widgets": {name: back[name] for name in names}}]
