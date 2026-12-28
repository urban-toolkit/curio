"""Dataflow plans: minting, fan-in validation, landing step by step as one change and its Undo, node-agent attachment, and layout.

Application layer of the agents package (memo dev/142, B2; re-derived on enh/agent-catalog): cut from
``services.py`` by responsibility. Sibling modules are reached
module-qualified (``agents_<module>.name``) so a test that patches the owner is seen by every caller,
and import order between siblings cannot matter.
"""

from __future__ import annotations

import copy
import json
import logging
import hashlib
import re as _re
import uuid
from typing import NamedTuple

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.domain import builtin
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import dashboards
from utk_curio.backend.app.agents.domain import node_settings
from utk_curio.backend.app.agents.domain import plan_topology
from utk_curio.backend.app.agents.domain.counts import count_label
from utk_curio.backend.app.agents.domain.labels import node_label, planned_goal, scenario_names, told_apart
from utk_curio.backend.app.agents.repositories import project_agents
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.execution import run_plan
from utk_curio.backend.app.execution import code_references
from utk_curio.backend.app.execution.workflow_spec import slot_handle_id
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import plan_scenarios
from utk_curio.backend.app.collaboration import agent_peers
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import doc_mapping
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.scenario_catalog.domain.duplicate_scenario import placed_nodes

log = logging.getLogger(__name__)


# A growing node's input circles: ``in`` first, then ``in_1``, ``in_2``, ...
_CIRCLE_HANDLE_RE = _re.compile(r"^in(?:_[1-9][0-9]*)?$")


def _grows_circles(entry: dict | None) -> bool:
    """A template whose one input port takes more than one edge: each edge
    lands on a circle of its own, as the canvas draws them (``inputSlots``)."""
    if not entry:
        return False
    return len(entry.get("inputs") or []) == 1 and entry.get("maxIncomingEdges") not in (0, 1)


def _takes_circles(entry: dict | None) -> bool:
    """A template whose every edge takes a circle of its own: a growing port,
    or several input ports, one edge each (the Spatial Join's ``in`` and
    ``in_1``, #576). An edge that names no circle takes the first free one."""
    if not entry:
        return False
    return _grows_circles(entry) or len(entry.get("inputs") or []) > 1


def _free_circle(taken: set, wanted) -> str:
    """The circle a new edge takes: a named free circle wins, else the first
    free one."""
    if isinstance(wanted, str) and _CIRCLE_HANDLE_RE.match(wanted) and wanted not in taken:
        return wanted
    slot = 0
    while slot_handle_id(slot) in taken:
        slot += 1
    return slot_handle_id(slot)


def _circle_index(handle: str) -> int:
    """The circle a handle names (``in`` is 0, ``in_k`` is k), or -1."""
    if not _CIRCLE_HANDLE_RE.match(handle):
        return -1
    return 0 if handle == "in" else int(handle[3:])


def _circle_names(max_in: int | None) -> str:
    """A growing node's circles as the handles an edge may name."""
    shown = range(3) if max_in is None else range(max_in)
    names = ", ".join(f'"{slot_handle_id(k)}"' for k in shown)
    return names + (", ..." if max_in is None else "")


def _free_circle_names(taken: set, max_in: int | None) -> str:
    """The circles of a node that no connection holds (*taken*), as the
    handles an edge may name: each below *max_in*, or, on a node whose
    circles grow, each up to two past its last held one, then an ellipsis."""
    held = [_circle_index(h) for h in taken if isinstance(h, str)]
    end = max_in if max_in is not None else max(held, default=-1) + 3
    names = ", ".join(f'"{slot_handle_id(k)}"' for k in range(end) if slot_handle_id(k) not in taken)
    return names + (", ..." if max_in is None else "")


def _names_stacked_inputs(data: object) -> bool:
    """Whether a spec's *data* reads the dataset of every input stacked,
    named plainly or by its chip, ``[!! inputs !!]``, and brings no rows of
    its own (``namesDataset`` in ``utils/vegaDatasets.ts``)."""
    if not isinstance(data, dict) or "url" in data or "values" in data or not isinstance(data.get("name"), str):
        return False
    chip = code_references.REFERENCE_RE.fullmatch(data["name"])
    return (chip.group(1) if chip else data["name"]) == code_references.STACKED_DATASET


def _stacks_its_inputs(node: dict | None) -> bool:
    """Whether *node* is a chart that stacks its inputs, as one comparing
    scenarios does: its spec names the dataset of every input's rows stacked
    in its data, a layer's or a concatenated view's, a facet's inner spec or
    a lookup's (``readsInputs`` in ``utils/vegaDatasets.ts``). It reads each
    circle alike, so a connection to it takes its next free circle, whichever
    circle it names. A chip outside a string, such as a scale's, is read as
    its text (``with_chip_placeholders``)."""
    try:
        spec = json.loads(code_references.with_chip_placeholders((node or {}).get("content") or ""))
    except (TypeError, ValueError):
        return False
    views: list[dict] = []
    stack = [spec]
    while stack:
        view = stack.pop()
        if isinstance(view, list):
            stack.extend(view)
        elif isinstance(view, dict):
            views.append(view)
            stack.extend(view.get(key) for key in ("layer", "concat", "hconcat", "vconcat", "spec"))
    return any(
        _names_stacked_inputs(view.get("data"))
        or any(isinstance(step, dict) and isinstance(step.get("from"), dict)
               and _names_stacked_inputs(step["from"].get("data"))
               for step in (view.get("transform") if isinstance(view.get("transform"), list) else []))
        for view in views
    )


def _strip_type_version(node_type: str) -> str:
    """``curio.builtin/data-pool@1`` → ``curio.builtin/data-pool``: spec
    node types may carry the versioned form; the template registry is
    unversioned-canonical."""
    return node_type.split("@", 1)[0] if isinstance(node_type, str) else node_type


def _content_starters(user_key: str, project_id: str, plan_nodes: list) -> dict[str, dict]:
    """What each planned node whose template's starter is a node's whole
    content (``starterIsContent``) starts with, by plan ref: the template's
    starter and widgets (the packages' ``content_starters``). A planned node
    of any other template starts empty, for Solve to write."""
    from utk_curio.backend.app.packages import service as packages_services

    by_template = packages_services.content_starters(
        user_key, project_id, [n["nodeType"] for n in plan_nodes]
    )
    canonical = packages_services.canonical_template_id
    return {
        n["ref"]: by_template[canonical(n["nodeType"])]
        for n in plan_nodes
        if canonical(n["nodeType"]) in by_template
    }


def _declared_widgets(user_key: str, project_id: str, plan_nodes: list) -> dict[str, list]:
    """The widgets each planned node's template declares, by plan ref (the
    packages' ``declared_widgets``): the ones the roster names for it, which
    a node of it starts with on the canvas too. A ref whose template declares
    none is left out."""
    from utk_curio.backend.app.packages import service as packages_services

    by_template = packages_services.declared_widgets(
        user_key, project_id, [n["nodeType"] for n in plan_nodes]
    )
    canonical = packages_services.canonical_template_id
    return {
        n["ref"]: by_template[canonical(n["nodeType"])]
        for n in plan_nodes
        if canonical(n["nodeType"]) in by_template
    }


def _awaits_solve(node: dict) -> bool:
    """Whether Solve writes a created node's content: a planned node starts
    empty unless its template's starter is its whole content."""
    return not (node.get("content") or "").strip()


def _created_state(ref: str, starters: dict) -> str:
    """A created ref's Simulation Mode state. One that starts with its
    template's starter is approved: its content is the template's, which
    nothing validates or writes again."""
    return "approved" if ref in starters else "created"


def _overfed(
    plan: dict,
    available: dict,
    existing_nodes: dict,
    existing_edges: list,
    remove_node_set: set,
    remove_edge_set: set,
) -> list[dict]:
    """dev/67-3 (DEC-051): each edge target the plan gives more connections
    than its template takes: its NET incoming degree, plan edges plus the
    SURVIVING existing edges (dev/59 victims excluded), against the template
    registry's capacity; a plan edge the dataflow holds already is that one
    (:func:`_what_it_draws`). Each as ``{target, nodeType, sources, existing,
    total, most}``; unknown or out-of-scope templates fail open (no arity
    metadata → no refusal). ``node.create``'s ``inputs`` are judged by it
    too (``node_inputs.read``)."""
    found: list[dict] = []
    plan_nodes = {n["ref"]: n for n in plan.get("nodes", [])}
    surviving_in: dict[str, int] = {}
    for edge in existing_edges:
        if str(edge.get("id")) in remove_edge_set:
            continue
        if edge.get("source") in remove_node_set or edge.get("target") in remove_node_set:
            continue
        if plan_topology.is_interaction_edge(edge):
            continue  # dev/112: feedback edges take no input port (parity with _plan_edge_context)
        target = edge.get("target")
        surviving_in[target] = surviving_in.get(target, 0) + 1
    incoming: dict[str, list[str]] = {}
    for edge in _what_it_draws(plan, existing_edges, remove_node_set, remove_edge_set)["edges"]:
        if plan_topology.is_interaction_edge(edge):
            continue  # dev/112
        incoming.setdefault(edge["to"], []).append(edge["from"])
    for target, sources in incoming.items():
        if target in plan_nodes:
            node_type, existing_count = plan_nodes[target]["nodeType"], 0
        else:
            node_type = _strip_type_version(str((existing_nodes.get(target) or {}).get("type") or ""))
            existing_count = surviving_in.get(target, 0)
        entry = available.get(node_type)
        if entry is None:
            continue  # out-of-scope/custom template: fail open
        max_in = entry.get("maxIncomingEdges")
        total = len(sources) + existing_count
        if max_in is not None and total > max_in:
            found.append({"target": target, "nodeType": node_type, "sources": sources, "existing": existing_count,
                          "total": total, "most": max_in})
    return found


def _validate_plan_fanin(
    plan: dict,
    available: dict,
    existing_nodes: dict,
    existing_edges: list,
    remove_node_set: set,
    remove_edge_set: set,
    *,
    names: dict | None = None,
) -> list[str]:
    """What :func:`_overfed` finds, each refusal saying how to rewire so the
    corrective round can replan, and each circle an edge names that its
    target does not have."""
    errors: list[str] = []
    plan_nodes = {n["ref"]: n for n in plan.get("nodes", [])}
    for over in _overfed(plan, available, existing_nodes, existing_edges, remove_node_set, remove_edge_set):
        target, node_type, max_in = over["target"], over["nodeType"], over["most"]
        sources, existing_count, total = over["sources"], over["existing"], over["total"]
        label = plan_nodes[target]["title"] if target in plan_nodes else (names or {}).get(target) or node_label(
            existing_nodes.get(target) or {}, templates=node_names.labels_of(available.values()),
        ) or target
        src_list = ", ".join(repr(s) for s in sources[:4])
        existing_note = (
            " " + agent_text.message(
                "plan.fanin-existing-note", existing_count=existing_count, s='s' if existing_count != 1 else '',
            )
            if existing_count
            else ""
        )
        if max_in == 0:
            errors.append(
                agent_text.message("plan.fanin-no-inputs", label=repr(label), node_type=node_type, src_list=src_list,
                                   s="s" if len(sources) != 1 else "")
            )
        elif max_in == 1:
            errors.append(
                agent_text.message(
                    "plan.fanin-single-input", label=repr(label), node_type=node_type, total=total,
                    existing_note=existing_note, src_list=src_list,
                )
            )
        else:
            errors.append(
                agent_text.message(
                    "plan.fanin-too-many-inputs", label=repr(label), node_type=node_type, max_inputs=max_in,
                    total=total, existing_note=existing_note,
                )
            )
    for i, edge in enumerate(plan.get("edges", [])):
        handle = edge.get("toHandle")
        if not handle:
            continue
        target = edge["to"]
        if target in plan_nodes:
            node_type = plan_nodes[target]["nodeType"]
        else:
            node_type = _strip_type_version(
                str((existing_nodes.get(target) or {}).get("type") or "")
            )
        entry = available.get(node_type)
        if not _takes_circles(entry):
            continue
        max_in = entry.get("maxIncomingEdges")
        index = _circle_index(handle)
        if index < 0 or (max_in is not None and index >= max_in):
            errors.append(
                agent_text.message("plan.handle-invalid", i=i, handle=repr(handle), circles=_circle_names(max_in))
            )
    return errors


def _circle_conflicts(
    plan: dict,
    available: dict,
    existing_nodes: dict,
    existing_edges: list,
    remove_node_set: set,
    remove_edge_set: set,
) -> list[dict]:
    """Each data edge of the plan that names an input circle (``toHandle``)
    that another connection takes, on a node whose every connection takes a
    circle of its own (:func:`_takes_circles`): ``{index, target, handle,
    holder, earlier, taken, max_in}``, *holder* the dataflow's connection on
    that circle, which the plan keeps, else *earlier* the index of an earlier
    edge of the plan that names it too, and *taken* every circle of the
    target that a connection or an edge of the plan names. A connection the
    plan removes (``removeEdges``), or one of a node it removes, frees its
    circle. An edge that is the connection on its circle already is none
    (``_existing_plan_edge``), and neither is one into a chart that stacks its
    inputs (:func:`_stacks_its_inputs`), which takes its next free circle."""
    plan_nodes = {n["ref"]: n for n in plan.get("nodes", [])}
    holders: dict[str, dict[str, dict]] = {}
    for edge in existing_edges:
        if not isinstance(edge, dict) or str(edge.get("id")) in remove_edge_set:
            continue
        if edge.get("source") in remove_node_set or edge.get("target") in remove_node_set:
            continue
        if plan_topology.is_interaction_edge(edge):
            continue
        holders.setdefault(edge.get("target"), {}).setdefault(edge.get("targetHandle") or "in", edge)
    # The plan's edges that name a circle the node has, by target, the first of each circle first.
    named: dict[str, dict[str, int]] = {}
    max_ins: dict[int, int | None] = {}
    for index, edge in enumerate(plan.get("edges", [])):
        handle = edge.get("toHandle")
        if plan_topology.is_interaction_edge(edge) or not isinstance(handle, str):
            continue
        target = edge["to"]
        if target in plan_nodes:
            node_type = plan_nodes[target]["nodeType"]
        elif _stacks_its_inputs(existing_nodes.get(target)):
            continue
        else:
            node_type = _strip_type_version(str((existing_nodes.get(target) or {}).get("type") or ""))
        entry = available.get(node_type)
        if not _takes_circles(entry):
            continue
        max_in = entry.get("maxIncomingEdges")
        slot = _circle_index(handle)
        if slot < 0 or (max_in is not None and slot >= max_in):
            continue  # a circle the node does not have: plan.handle-invalid says so
        named.setdefault(target, {}).setdefault(handle, index)
        max_ins[index] = max_in
    conflicts: list[dict] = []
    edges = plan.get("edges", [])
    for index, max_in in max_ins.items():
        edge = edges[index]
        target, handle = edge["to"], edge["toHandle"]
        holder = holders.get(target, {}).get(handle)
        if holder is not None and holder.get("source") == edge["from"]:
            continue  # the connection on that circle already
        earlier = named[target][handle]
        if holder is None and earlier == index:
            continue
        conflicts.append({
            "index": index, "target": target, "handle": handle, "holder": holder,
            "earlier": None if holder is not None else earlier,
            "taken": set(holders.get(target, {})) | set(named[target]), "max_in": max_in,
        })
    return conflicts


def _taken_circle_errors(
    plan: dict,
    available: dict,
    existing_nodes: dict,
    existing_edges: list,
    remove_node_set: set,
    remove_edge_set: set,
    *,
    names: dict | None = None,
) -> list[str]:
    """What :func:`_circle_conflicts` refuses, each naming the connection or
    the plan's edge that holds the circle, and the target's free circles."""
    titles = {n["ref"]: n["title"] for n in plan.get("nodes", [])}
    templates = node_names.labels_of(available.values())

    def label(node_id) -> str:
        return (titles.get(node_id) or (names or {}).get(node_id)
                or node_label(existing_nodes.get(node_id) or {}, templates=templates) or str(node_id))

    errors: list[str] = []
    for conflict in _circle_conflicts(plan, available, existing_nodes, existing_edges, remove_node_set,
                                      remove_edge_set):
        free = _free_circle_names(conflict["taken"], conflict["max_in"])
        handle, target = repr(conflict["handle"]), repr(label(conflict["target"]))
        holder = conflict["holder"]
        if holder is not None:
            errors.append(agent_text.message(
                "plan.circle-taken", i=conflict["index"], handle=handle, target=target, free=free,
                edge=repr(str(holder.get("id"))), source=repr(label(holder.get("source"))),
            ))
        else:
            errors.append(agent_text.message(
                "plan.circle-named-twice", i=conflict["index"], handle=handle, target=target, free=free,
                j=conflict["earlier"],
            ))
    return errors


def _interaction_spec_edge(source: str, target: str, from_view: str | None = None, to_view: str | None = None) -> dict:
    """dev/112: the spec shape of a Trill Interaction edge — what
    ``TrillGenerator`` writes and ``loadTrill`` reads (an interaction handle
    at both ends, bidirectional on the canvas): a node's own, or the dot of
    the view the plan names at that end (``fromView``, ``toView``,
    ``in/out@<id>``)."""
    return {
        "id": str(uuid.uuid4()),
        "source": source,
        "target": target,
        "sourceHandle": run_plan.interaction_view_handle(from_view),
        "targetHandle": run_plan.interaction_view_handle(to_view),
        "type": plan_topology.INTERACTION_EDGE_TYPE,
    }


def _topology_clause(spec: dict, *, templates: dict | None = None) -> str:
    """dev/112 (G5): the applied turn's verdict on *spec*, the dataflow as it
    is once the plan landed (:func:`_land_dataflow_plan`), so a node someone
    removed while the plan landed takes its connections out of it: what the
    agent reads to confirm a repair instead of asserting one. A cycle the
    plan could not have created (the user drew it) is reported here, never
    refused."""
    cycle = _cycle_through(spec, templates=templates)
    return f"Topology: cycle through {cycle}." if cycle else "Topology: acyclic."


def _cycle_through(spec: dict, *, templates: dict | None = None) -> str | None:
    """The saved graph's data cycle, ``A → B → A``, or None when it has none.
    Each node of it is named as its header names it, told apart from one of
    the same name (``told_apart``; *templates* is each template's label)."""
    dataflow = spec.get("dataflow") or {}
    nodes = {n.get("id"): n for n in dataflow.get("nodes") or [] if isinstance(n, dict)}
    pairs = plan_topology.net_data_edges(dataflow.get("edges") or [], {"edges": []}, set(), set())
    path = plan_topology.find_data_cycle(pairs)
    if path is None:
        return None
    names = told_apart(nodes, templates=templates or {}, scenarios=scenario_names(dataflow))
    return plan_topology.format_cycle(path, lambda x: names.get(x) or x)


def _removal_phrase(n_nodes: int, n_edges: int, *, prefix: str = "removed ") -> str:
    """dev/112: ``, removed 1 node and 2 connections`` — truthful for edges
    (the old copy counted nodes only, so an edge-only removal read "removed 0
    nodes"). Empty when nothing was removed."""
    parts = []
    if n_nodes:
        parts.append(count_label(n_nodes, "node"))
    if n_edges:
        parts.append(count_label(n_edges, "connection"))
    return f", {prefix}" + " and ".join(parts) if parts else ""


def _mint_dataflow_plan(
    user_key: str, project_id: str, loop_ctx: dict, plan: dict
) -> tuple[str, str, dict | None]:
    """Mint the dev/52 plan proposal from a validated ``dataflowPlan`` part.

    Reuse-first exactly as dev/48: every nodeType must be an available
    template (authorable when the plan carries content for it). Pins the
    whole-graph shape digest; the apply endpoint re-checks it. Returns
    ``(status, user_facing_error, proposal_part | None)``."""
    from utk_curio.backend.app.packages import service as packages_services

    session_id = loop_ctx.get("session_id")
    if not isinstance(session_id, str):
        return "refused", agent_text.message("plan.no-conversation"), None
    # dev/67-5: plans describe intent — generated code never rides a plan.
    # There is no "trivial code" shortcut (67-0): every node's content is
    # produced and validated per node after creation. Supersedes dev/52's
    # plan-carried-content allowance at its recorded revisit point.
    content_refs = [n["ref"] for n in plan["nodes"] if n.get("content")]
    if content_refs:
        return (
            "refused",
            agent_text.message("plan.nodes-carry-content", content_refs=', '.join(repr(r) for r in content_refs)),
            None,
        )
    try:
        available = {t["id"]: t for t in packages_services.available_templates(user_key, project_id)}
    except Exception as exc:
        return "refused", agent_text.message("mint.template-registry-unavailable", exc=exc), None
    # dev/93 D3: the ONE availability gate, shared with node.create — a plan
    # may name any available template (a plan places a typed PLACEHOLDER whose
    # content arrives later from Solve), hence require_authorable=False. The
    # nodeType is already canonical here (canonicalised at the parse boundary),
    # so this used to be an exact-match dict lookup that refused the versioned
    # spelling the model was handed by its own run context.
    #
    # dev/99 R1.2: resolved as a BATCH — one store snapshot for the whole plan
    # instead of one per node. Resolving per node re-walked the store (and,
    # once readers hold the seed lock, re-acquired it) once per plan node, so
    # the cost scaled with plan size; it also judged each node against a
    # different instant.
    outcomes = packages_services.resolve_templates(
        user_key, project_id,
        [node["nodeType"] for node in plan["nodes"]],
        require_authorable=False,
    )
    for node, (entry, err) in zip(plan["nodes"], outcomes):
        if entry is None:
            return "refused", agent_text.message("plan.node-problem", ref=repr(node['ref']), problem=err), None
    setting_errors = node_settings.plan_problems(
        plan["nodes"], [entry for entry, _err in outcomes],
        lambda node_type: packages_services.template_behavior(user_key, project_id, node_type),
    )
    if setting_errors:
        return "refused", "\n- ".join([agent_text.message("plan.node-settings-invalid")] + setting_errors), None
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    # Revision validation against the saved spec (dev/59): removal targets and
    # existing-id edge endpoints must be real; the grammar could only check
    # shape. Errors feed the same correction rounds as every plan failure.

    dataflow = spec.get("dataflow") or {}
    existing_nodes = {
        n.get("id"): n for n in dataflow.get("nodes") or [] if isinstance(n, dict)
    }
    existing_edges = [e for e in dataflow.get("edges") or [] if isinstance(e, dict)]
    remove_nodes = plan.get("removeNodes", [])
    remove_edges = plan.get("removeEdges", [])
    revision_errors = _plan_revision_errors(plan, existing_nodes, existing_edges)
    if revision_errors:
        return "refused", "\n- ".join([agent_text.message("plan.revision-targets-invalid")] + revision_errors), None
    # Each addition finds the scenario it puts the plan's nodes in, by its id
    # or its name, before anything reads the scenario's name: the titles'
    # check reads a node it adds in that scenario, as the canvas will.
    scenarios = plan_scenarios.existing_scenarios(spec)
    unknown_scenarios = plan_scenarios.resolve(plan, scenarios)
    if unknown_scenarios:
        return "refused", "\n- ".join([agent_text.message("plan.widgets-scenarios-invalid")] + unknown_scenarios), None
    remove_node_set = set(remove_nodes)
    # A new node titled as the card names a node the dataflow keeps reads
    # alike on the card and the canvas; one the plan removes leaves its name
    # to its successor.
    template_labels = node_names.labels_of(available.values())
    taken = content.titles_taken(plan, {
        node_id: node_label(node, templates=template_labels) for node_id, node in existing_nodes.items()
        if node_id not in remove_node_set
    }, scenario_names(dataflow))
    if taken:
        return "refused", "\n- ".join([agent_text.message("plan.titles-taken")] + taken), None
    # #662: widgets and scenarios against the saved dataflow, and the set each
    # new scenario joins; each scenario takes its color here, so the plan's
    # card shows it.
    joins, set_errors = plan_scenarios.sets_joined(plan, dataflow)
    scenario_errors = plan_scenarios.mint_errors(
        plan, available, existing_nodes, scenarios,
        starters=_content_starters(user_key, project_id, plan["nodes"]),
        declared=_declared_widgets(user_key, project_id, plan["nodes"]),
        reading=plan_scenarios.scenarios_the_removals_leave(plan, dataflow),
    ) + set_errors
    if scenario_errors:
        return "refused", "\n- ".join([agent_text.message("plan.widgets-scenarios-invalid")] + scenario_errors), None
    plan_scenarios.assign_colors(plan, scenarios)
    # Each existing node as the plan's card and its refusals name it: as its
    # header names it, told apart from one of the same name.
    names = told_apart(
        existing_nodes, templates=node_names.labels_of(available.values()), scenarios=scenario_names(dataflow),
    )
    # dev/67-3 (DEC-051): fan-in validates BEFORE anything materializes — an
    # invalid multi-input topology is unmintable, and the corrective error
    # says how to rewire it.
    # Once each node takes as many connections as it has: an edge that names
    # a circle another connection holds is refused, never moved to another.
    fanin_errors = _validate_plan_fanin(
        plan, available, existing_nodes, existing_edges,
        remove_node_set, set(remove_edges), names=names,
    ) or _taken_circle_errors(
        plan, available, existing_nodes, existing_edges,
        remove_node_set, set(remove_edges), names=names,
    )
    if fanin_errors:
        return "refused", "\n- ".join([agent_text.message("plan.fanin-invalid")] + fanin_errors), None
    refusal = _plan_topology_refusal(
        plan, existing_nodes, existing_edges, available, remove_node_set, remove_edges, names=names,
    )
    if refusal:
        return "refused", refusal, None
    cascade_edge_ids = _plan_cascade_edge_ids(existing_edges, remove_node_set, remove_edges)
    positions = _plan_positions(plan, existing_nodes, scenarios)
    _digest, pins = _plan_pins(spec, plan, existing_nodes)
    plan_id = uuid.uuid4().hex
    summary = _plan_summary(plan)
    part = _plan_review_part(plan_id, plan, existing_nodes, existing_edges, pins, summary, cascade_edge_ids,
                             names=names, sets=joins)
    landing = {
        "proposalId": plan_id,
        "tool": "dataflow.plan.write",
        "plan": plan,
        # The mint-time layout of the plan's nodes.
        "positions": positions,
        # DEC-049.1: each node it removes, held to the code the mint read.
        **({"removeContentSha256": pins["removeContentSha256"]} if "removeContentSha256" in pins else {}),
        "summary": summary,
    }
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)


def _victims_changed(user_key: str, project_id: str, plan: dict, landing: dict) -> str | None:
    """Why the plan cannot land when a node it removes holds other code than
    the mint read (DEC-049.1), as after waiting for a person in it; None when
    each holds what it did."""
    if not plan.get("removeNodes"):
        return None
    pins = landing.get("removeContentSha256") or {}
    fresh = dataflow_docs.live(user_key, project_id) or {}
    nodes = {n.get("id"): n for n in (fresh.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict)}
    for node_id in plan["removeNodes"]:
        victim = nodes.get(node_id)
        digest = hashlib.sha256(((victim or {}).get("content") or "").encode("utf-8")).hexdigest()
        if victim is None or digest != pins.get(node_id):
            names = told_apart(
                nodes, templates=node_names.template_labels(user_key, project_id),
                scenarios=scenario_names(fresh.get("dataflow")),
            )
            return agent_text.message("change.plan-victim-changed", label=names.get(node_id) or node_id)
    return None


def _closes_a_cycle_now(user_key: str, project_id: str, plan: dict) -> str | None:
    """Why the plan cannot land when one of its data edges would now close a
    cycle through a connection drawn after the mint read the dataflow, as
    while it waited for a person in a node it removes (dev/112, DEC-070);
    None when none would."""
    fresh = dataflow_docs.live(user_key, project_id) or {}
    dataflow = fresh.get("dataflow") or {}
    edges = [e for e in dataflow.get("edges") or [] if isinstance(e, dict)]
    removed = set(plan.get("removeNodes", [])), set(plan.get("removeEdges", []))
    drawn = _what_it_draws(plan, edges, *removed)
    closing = plan_topology.closing_plan_edges(plan_topology.net_data_edges(edges, drawn, *removed), drawn)
    if not closing:
        return None
    _u, _v, path = closing[0]
    labels = {n.get("id"): (n.get("goal") or n.get("id")) for n in dataflow.get("nodes") or [] if isinstance(n, dict)}
    titles = {n["ref"]: n["title"] for n in plan.get("nodes", [])}
    cycle = plan_topology.format_cycle(path, lambda x: titles.get(x) or labels.get(x) or x)
    return agent_text.message("change.plan-closes-a-cycle", cycle=cycle)


def _scenarios_taken_now(user_key: str, project_id: str, plan: dict) -> str | None:
    """Why the plan cannot land when a scenario it saves would take a name,
    or a node, that a scenario saved after the mint read the dataflow has, as
    while it waited for a person in a node it removes (#662), or when the
    scenario an addition puts its nodes in was removed since, or a node on
    the canvas it takes into that box is in a box now; None when none
    would."""
    planned = plan.get("scenarios") or []
    if not planned:
        return None
    current = plan_scenarios.existing_scenarios(dataflow_docs.live(user_key, project_id) or {})
    owner = {m for s in current for m in s["nodes"]}
    for scenario in planned:
        if plan_scenarios.is_addition(scenario):
            if not any(s["id"] == scenario["scenario"] for s in current):
                return agent_text.message("change.plan-scenario-gone", name=repr(scenario["name"]))
            if any(m in owner for m in scenario.get("nodes") or []):
                return agent_text.message("change.plan-scenario-taken", name=scenario["name"])
            continue
        named = plan_scenarios.name_taken(scenario["name"], current) is not None
        if named or any(m in owner for m in scenario.get("nodes") or []):
            return agent_text.message("change.plan-scenario-taken", name=scenario["name"])
    return None


def _circles_taken_now(user_key: str, project_id: str, plan: dict) -> str | None:
    """Why the plan cannot land when a circle one of its edges names holds a
    connection drawn after the mint read the dataflow, as while it waited for
    a person in a node it removes (:func:`_circle_conflicts`); None when none
    does."""
    if not any(edge.get("toHandle") for edge in plan.get("edges", [])):
        return None
    from utk_curio.backend.app.packages import service as packages_services

    dataflow = (dataflow_docs.live(user_key, project_id) or {}).get("dataflow") or {}
    nodes = {n.get("id"): n for n in dataflow.get("nodes") or [] if isinstance(n, dict)}
    try:
        available = {t["id"]: t for t in packages_services.available_templates(user_key, project_id)}
    except Exception:
        return None  # no arity metadata: the edges take free circles as they land
    conflicts = _circle_conflicts(
        plan, available, nodes, [e for e in dataflow.get("edges") or [] if isinstance(e, dict)],
        set(plan.get("removeNodes", [])), set(plan.get("removeEdges", [])),
    )
    if not conflicts:
        return None
    titles = {n["ref"]: n["title"] for n in plan.get("nodes", [])}
    target = conflicts[0]["target"]
    label = titles.get(target) or node_label(nodes.get(target) or {}, templates={}) or str(target)
    return agent_text.message("change.plan-circle-taken", handle=repr(conflicts[0]["handle"]), target=repr(label))


def _land_dataflow_plan(user_key: str, project_id: str, loop_ctx: dict, spec: dict, landing: dict, part: dict, *,
                        peer=None):
    """A dataflow plan (dev/52, dev/59), checked whole, then landed as the
    agent's actions, one at a time (``in_the_room.act``), as one change:

    1. its removals and the connections they cascade to, with no motion;
    2. each new node in plan order, dragged in from its template's tile by
       *peer*, the agent at work in the room, and landed as its drop ends,
       at the mint-time layout with no code and with its agents (dev/126);
    3. each node on the canvas that an addition takes into a scenario's box,
       dragged by *peer* from its place to its place in the box, the
       mint-time layout, and landed as its drop ends;
    4. its connections, the starters of the nodes whose template's starter
       is their code, and its scenarios, with no motion, once every node
       they join is there.

    Each step is one write of the dataflow's doc, a point of the history
    naming the change's id, so Undo, Provenance and the reply take the plan
    as one change. The first write also gives a dataflow whose goal is empty,
    or only whitespace, the plan's own goal (:meth:`_PlanSteps._goal`), which
    the change keeps for its card and its Undo, while the doc still holds the
    goal that write read: a goal someone saved since stays. The last step
    checks again that every node it joins is still there: one someone removed
    meanwhile stops the plan, what landed stays, and the result and the card
    say what was left undone. Unlisted nodes keep their ids, places and code
    by construction. The planner's session holds the plan as far as it
    landed, whose nodes Build & validate and Solve fill."""
    plan = landing["plan"]
    refusal = (
        _victims_changed(user_key, project_id, plan, landing)
        or _closes_a_cycle_now(user_key, project_id, plan)
        or _scenarios_taken_now(user_key, project_id, plan)
        or _circles_taken_now(user_key, project_id, plan)
    )
    if refusal:
        return "refused", refusal, None
    steps = _PlanSteps(user_key, project_id, loop_ctx, spec, landing)
    left = steps.play(peer)
    if not steps.landed:
        gone = steps.named(left.gone if left is not None else ())
        return "refused", agent_text.message("change.plan-target-removed", gone=gone), None
    agents_changes.landed(loop_ctx, steps.change, steps.canvas(), steps=steps.landed)
    templates = node_names.template_labels(user_key, project_id)
    # The dataflow as it is once the plan landed, which the result and the
    # card's checks read: what each scenario feeds, whether a scenario it
    # saved still feeds its set's outcomes, and the Topology verdict. The
    # spec of the plan's last step was read before its write, so it still
    # holds a node someone removed meanwhile, with its connections. That
    # spec and the nodes before the plan still name nodes (``named``), so a
    # removed node keeps its name.
    live = dataflow_docs.live(user_key, project_id) or steps.spec or {}
    now = live.get("dataflow") or {}
    fed = plan_scenarios.fed_said(now, steps.fed_named(now), templates=lambda: templates)
    text, lines = _plan_landed_lines(live, steps.created, steps.edges, steps.removed_nodes, steps.removed_edges,
                                     steps.node_runs, steps.attached, steps.scenarios, steps.joined_with_new(),
                                     templates=templates,
                                     took=[(steps.named(took), name) for name, took in steps.taken], fed=fed)
    left_undone = None
    if left is not None:
        what, gone = steps.left_undone(), steps.named(left.gone)
        # Its message ends its sentence, so the result's own starts the next.
        text = agent_text.message("change.plan-stopped", gone=gone, left=what) + f" {text[:1].upper()}{text[1:]}"
        left_undone = f"Left undone: {what}, since {gone} was removed"
        # Before the Topology verdict, which the card ends with.
        lines.insert(len(lines) - 1, left_undone)
    card = agents_changes.card(part, steps.change, lines)
    # What the card shows people: its checks in their words, in its Details,
    # and what was left undone, on the card itself. The model reads the same
    # in its lines, which stay as they are.
    card["checks"] = _plan_checks(live, steps.attached, steps.titles(), templates=templates)
    if left_undone:
        card["leftUndone"] = left_undone
    return (agents_changes.LANDED, agent_text.message("change.plan-landed", result=text), card)


class _Gone(Exception):
    """The dataflow itself, or the node a step moves, went while a plan
    landed: no later step lands."""


class _PlanSteps:
    """A plan, landed a step at a time (:func:`_land_dataflow_plan`): each
    step's write, and what landed so far, which every write keeps on the
    planner's attachment as the change and the session it holds."""

    def __init__(self, user_key: str, project_id: str, loop_ctx: dict, spec: dict, landing: dict):
        self.user_key, self.project_id, self.loop_ctx, self.landing = user_key, project_id, loop_ctx, landing
        self.plan = landing["plan"]
        self.plan_id = landing["proposalId"]
        self.attachment_id = loop_ctx.get("attachment_id")
        self.remove_node_set = set(self.plan.get("removeNodes", []))
        planner = attachments.get_attachment(spec, self.attachment_id) or {}
        # What the planner held before: the Undo of this plan puts both back.
        self.session_before = copy.deepcopy(planner.get("builderSession") or {})
        plan_before = copy.deepcopy(planner.get("planProposal"))
        self.starters = _content_starters(user_key, project_id, self.plan.get("nodes", []))
        self.plan_agents = _plan_node_agents(
            user_key, spec, agents_spec_reads._definition(user_key, planner.get("coord", "")),
        )
        self.templates = _roster_templates(user_key, project_id)
        #: The nodes each scenario fed before the plan, by its id, which the
        #: result compares with what each feeds once the plan landed
        #: (:meth:`fed_named`): read from the spec the landing's checks read,
        #: not just before the plan's first write, as the planner's session
        #: and plan its Undo puts back are.
        self.fed_before = {s["id"]: set(fed) for s, fed in plan_scenarios.scenarios_fed(spec.get("dataflow") or {})}
        # The plan's nodes, laid out on the dataflow its removals leave.
        self.before = copy.deepcopy((spec.get("dataflow") or {}).get("nodes") or [])
        after = copy.deepcopy(spec)
        flow = after.setdefault("dataflow", {})
        _remove_plan_victims(after, flow.setdefault("nodes", []), flow.setdefault("edges", []),
                             self.remove_node_set, self.plan.get("removeEdges", []))
        self.planned, self.ref_to_id = _planned_nodes(
            flow["nodes"], self.plan, landing, self.starters,
            declared=_declared_widgets(user_key, project_id, self.plan.get("nodes", [])),
        )
        planned_ids = {created["id"] for _ref, created in self.planned}
        #: The refs whose node is on the canvas: those a row applied, then each as it lands.
        self.landed_refs = {ref: node_id for ref, node_id in self.ref_to_id.items() if node_id not in planned_ids}
        #: The planned nodes whose template's starter is their code, which the last step gives them.
        self.starting = [ref for ref, _created in self.planned if ref in self.starters]
        self.change = agents_changes.new_change(
            "dataflow.plan.write", landing["summary"], planId=self.plan_id, nodeIds=[], edgeIds=[],
            removedNodeIds=[], removedEdgeIds=[], scenarioIds=[], session=self.session_before,
            **({"planBefore": plan_before} if isinstance(plan_before, dict) else {}),
        )
        self.point = {"kind": history.AGENT, "what": "", "change": self.change["changeId"]}
        #: The plan's goal, which its first write gives a dataflow with none
        #: (:meth:`_goal`), and whether that write has decided it.
        self.goal = str(self.plan.get("goal") or "").strip()
        self.goal_decided = False
        #: Whether the next write gives the dataflow that goal, checked in its
        #: transaction, and whether the last write did, which its step's
        #: mutation then carries (:meth:`_write`, :meth:`_step`).
        self.filling = self.filled = False
        # What landed so far.
        self.created: list[dict] = []
        self.attached: list[dict] = []
        self.edges: list[dict] = []
        self.scenarios: list[dict] = []
        #: The scenarios already in the dataflow that its additions put nodes in, as the write left them.
        self.joined: list[dict] = []
        #: The other scenarios already in the dataflow whose outcomes list
        #: alone its writes changed, an empty one its connections filled with
        #: what they made the scenario feed or one its removals cut of a node
        #: they left it not feeding: those lists as the last write that
        #: changed each left them, by scenario id (:func:`_outcomes_changed`).
        self.outcome_lists: dict = {}
        #: The other scenarios already in the dataflow that its connections'
        #: write changed in any other way, as it left them.
        self.refilled: list[dict] = []
        #: The nodes on the canvas its additions took into a box, by the
        #: scenario's name (:meth:`_take`), and those its steps moved there
        #: (:meth:`_move`), each with its place in the box.
        self.taken: list[tuple[str, list[str]]] = []
        self.moved: list[dict] = []
        self.removed_nodes: set = set()
        self.removed_edges: set = set()
        self.started: set = set()
        #: The connections the last step drew whose end went just before its
        #: write, which the write took out (``dataflow_docs.Written.dropped``).
        self.dropped: list[dict] = []
        self.node_runs: dict = {}
        self.spec = spec
        #: Each step that landed, as the room's tabs saw it (``changes.landed``).
        self.landed: list[dict] = []

    # ── the steps ──────────────────────────────────────────────────────────

    def play(self, peer):
        """Play the plan's steps in order, as *peer*'s actions. What left the
        last one undone (``agent_peers.Acted``), or None when every step
        landed."""
        steps = []
        if self.remove_node_set or self.plan.get("removeEdges"):
            steps.append(agent_peers.Action(what=f"plan {self.plan_id}: removals", write=self._removals,
                                            removes=tuple(sorted(self.remove_node_set))))
        for ref, created in self.planned:
            title = next((n.get("title") for n in self.plan.get("nodes", []) if n["ref"] == ref), None)
            steps.append(agent_peers.Action(
                what=f"plan {self.plan_id}: node {ref}", write=self._node(ref, created),
                drag=agents_room.drag_in(created["type"], created, title),
                did=(("added", "node", created["id"]),),
            ))
        moves = self._moves()
        labels = node_names.template_labels(self.user_key, self.project_id) if moves else {}
        for node_id, node, place in moves:
            steps.append(agent_peers.Action(
                what=f"plan {self.plan_id}: move {node_id}", write=self._move(node_id, place),
                drag=agents_room.drag_move(node, place, node_label(node, templates=labels)),
                targets=(node_id,),
            ))
        if self.plan.get("edges") or self.plan.get("scenarios") or self.starting:
            steps.append(agent_peers.Action(
                what=f"plan {self.plan_id}: connections", write=self._connections, targets=self._joined(),
            ))
        for action in steps:
            try:
                acted = agents_room.act(peer, action, user_key=self.user_key, project_id=self.project_id)
            except _Gone:
                return agent_peers.Acted(False, left=action.what)
            if not acted.landed:
                return acted
            mutation, did = acted.result
            if peer is not None and did:
                peer.note(did)
            self.landed.append({"canvas": mutation, "dragged": agents_room.dragged(peer, acted)})
            if self.dropped:
                ends = [edge[end] for edge in self.dropped for end in ("source", "target")]
                gone = agent_peers.gone(self.user_key, self.project_id, tuple(dict.fromkeys(ends)))
                return agent_peers.Acted(False, left=action.what, gone=gone)
        return None

    def _joined(self) -> tuple:
        """The nodes the last step joins, which must all still be there: each
        connection's ends, each scenario's nodes, each node it gives its
        starter."""
        ends = [self.ref_to_id.get(edge[end], edge[end]) for edge in self.plan.get("edges", []) for end in ("from", "to")]
        ends += [self.ref_to_id.get(m, m) for s in self.plan.get("scenarios") or [] for m in s.get("nodes") or []]
        ends += [self.ref_to_id[ref] for ref in self.starting]
        return tuple(dict.fromkeys(ends))

    def _live(self):
        spec = dataflow_docs.live(self.user_key, self.project_id)
        if spec is None:
            raise _Gone()
        return spec

    def _write(self, spec, **kwargs):
        """Write the step's *spec*. The write that gives the dataflow the
        plan's goal (:meth:`_goal`) sets it only while the doc still holds
        the goal the step read, checked in its transaction: when someone
        saved a goal since, theirs stays, and the change keeps no
        ``goalSet``, which its card and its Undo read."""
        actor = agents_changes.actor(self.user_key, spec, self.loop_ctx, "plan")
        filling, self.filling = self.filling, False
        if filling:
            def kept(_fields: tuple) -> None:
                self.change.pop("goalSet", None)
                self._keep(spec)

            kwargs.update(checked=("task",), on_kept=kept)
        written = dataflow_docs.write(self.user_key, self.project_id, spec, actor, point=self.point, **kwargs)
        self.spec = spec
        self.filled = filling and written.wrote and "task" not in written.kept
        return written

    def _goal(self, spec) -> None:
        """Give the dataflow the plan's goal in the plan's first write, when
        that write reads its goal empty or only whitespace: the plan's own,
        trimmed, which the change keeps (``goalSet``) for its card and its
        Undo, and which the write sets only while the doc still holds the
        goal the step read (:meth:`_write`). A goal someone wrote stays as it
        is, and the plan's later writes leave the goal alone."""
        if self.goal_decided:
            return
        self.goal_decided = True
        flow = spec.setdefault("dataflow", {})
        task = flow.get("task")
        if not self.goal or (isinstance(task, str) and task.strip()):
            return
        flow["task"] = self.change["goalSet"] = self.goal
        self.filling = True

    def _removals(self):
        spec = self._live()
        self._goal(spec)
        flow = spec.setdefault("dataflow", {})
        # The scenarios as the step read them, before its write cuts from an
        # outcomes list a node its removals leave the scenario not feeding.
        read = _scenarios_by_id(flow)
        nodes = flow.setdefault("nodes", [])
        present = {n.get("id") for n in nodes if isinstance(n, dict)}
        removed_edges, pruned = _remove_plan_victims(spec, nodes, flow.setdefault("edges", []),
                                                     self.remove_node_set, self.plan.get("removeEdges", []))
        self.removed_nodes, self.removed_edges = set(self.remove_node_set), set(removed_edges)
        self._keep(spec)
        self._write(spec)
        sessions.delete_sessions_of(self.user_key, self.project_id, pruned)
        # A list the write cut, and nothing else of its scenario: a tab no doc
        # binds takes that list alone, by the scenario's id, with the removals.
        lists = _outcomes_changed(read, flow)[0]
        self.outcome_lists.update(lists)
        did = [("removed", "node", n) for n in sorted(self.remove_node_set & present)]
        did += [("removed", "connection", e) for e in sorted(removed_edges)]
        return self._step({"nodes": [], "edges": [], "removedNodeIds": sorted(self.remove_node_set),
                           "removedEdgeIds": sorted(removed_edges),
                           **({"scenarioOutcomes": copy.deepcopy(lists)} if lists else {})}), did

    def _node(self, ref: str, created: dict):
        def write():
            spec = self._live()
            self._goal(spec)
            node = copy.deepcopy(created)
            if ref in self.starters:
                node["content"] = ""  # its starter lands with the connections
            spec.setdefault("dataflow", {}).setdefault("nodes", []).append(node)
            self.attached.append(_attach_plan_node_agents(
                self.user_key, spec, node["id"], node["type"], agents=self.plan_agents, templates=self.templates,
            ))
            self.created.append(copy.deepcopy(node))
            self.landed_refs[ref] = node["id"]
            self._keep(spec)
            self._write(spec)
            return self._step({"nodes": [node], "edges": []}), ()
        return write

    def _moves(self) -> list[tuple[str, dict, dict]]:
        """The nodes on the canvas as the plan found them, its removals left
        out, that an addition the plan's last step lands takes into its
        scenario's box (:meth:`_taken`) and that have a place there, the
        mint's layout (``positions``, :func:`_plan_positions`): each by its
        id, with that place, which its own step drags it to (:meth:`_move`)."""
        positions = self.landing.get("positions") or {}
        found = {n.get("id"): n for n in self.before
                 if isinstance(n, dict) and n.get("id") not in self.remove_node_set}
        moves = []
        for node_id in dict.fromkeys(node_id for _name, ids in self._taken(found, landed=False) for node_id in ids):
            place = positions.get(node_id)
            if place:
                moves.append((node_id, found[node_id], {"x": float(place["x"]), "y": float(place["y"])}))
        return moves

    def _move(self, node_id: str, place: dict):
        def write():
            spec = self._live()
            self._goal(spec)
            nodes = spec.setdefault("dataflow", {}).setdefault("nodes", [])
            node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
            if node is None:
                raise _Gone()  # removed since the step checked it
            node["x"], node["y"] = place["x"], place["y"]
            moved = {"id": node_id, "x": place["x"], "y": place["y"]}
            self.moved.append(moved)
            self._keep(spec)
            self._write(spec)
            return self._step({"nodes": [], "edges": [], "movedNodes": [copy.deepcopy(moved)]}), ()
        return write

    def _connections(self):
        spec = self._live()
        self._goal(spec)
        flow = spec.setdefault("dataflow", {})
        # The scenarios as the step read them, before its write fills an
        # empty outcomes list its connections make feed something.
        read = _scenarios_by_id(flow)
        nodes, edges = flow.setdefault("nodes", []), flow.setdefault("edges", [])
        by_id = {n.get("id"): n for n in nodes if isinstance(n, dict)}
        started = {}
        for ref in self.starting:
            node_id = self.landed_refs.get(ref)
            if node_id in by_id:
                by_id[node_id]["content"] = self.starters[ref]["content"]
                started[node_id] = self.starters[ref]["content"]
        self.edges = _create_plan_edges(
            self.user_key, self.project_id, self.plan_id, spec, self.landing, self.loop_ctx.get("session_id"),
            self.plan, nodes, edges, self.ref_to_id, by_id,
        )
        self.scenarios = plan_scenarios.apply_scenarios(spec, self.landing, self.ref_to_id, final=True)
        self._take(spec)
        for node in self.created:
            if node["id"] in started:
                node["content"] = started[node["id"]]
        self.started |= set(started)
        self._keep(spec)

        def dropped(edge_ids: tuple) -> None:
            # An end went after the check: those connections did not land,
            # so the spec the result reads holds none of them either.
            self.dropped = [e for e in self.edges if str(e.get("id")) in edge_ids]
            self.edges = [e for e in self.edges if str(e.get("id")) not in edge_ids]
            flow["edges"] = [e for e in flow.get("edges") or [] if str(e.get("id")) not in edge_ids]
            self._keep(spec)

        self._write(spec, on_dropped=dropped)
        # The scenarios as the write left them, each in its set.
        made = {s.get("id") for s in self.scenarios if isinstance(s, dict)}
        self.scenarios = [s for s in flow.get("scenarios") or [] if isinstance(s, dict) and s.get("id") in made]
        joined = set(plan_scenarios.joined_ids(self.landing))
        self.joined = [s for s in flow.get("scenarios") or [] if isinstance(s, dict) and s.get("id") in joined]
        # A scenario it did not make or join that the write changed. When the
        # write changed only its outcomes list, filling an empty one, a tab no
        # doc binds takes that list alone, by the scenario's id, and keeps the
        # rest of the scenario as it holds it, a name given there that no save
        # wrote yet among it; otherwise it takes the scenario as the write
        # left it. The plan's Undo puts either back as it was (:func:`_undo_plan`).
        lists, self.refilled = _outcomes_changed(read, flow, made | joined)
        self.outcome_lists.update(lists)
        did = [("added", "connection", str(e["id"])) for e in self.edges]
        did += [("added", "scenario", s["id"]) for s in self.scenarios if isinstance(s, dict) and s.get("id")]
        did += [("changed", "scenario", s["id"]) for s in self.joined]
        step = self._step({"nodes": [], "edges": copy.deepcopy(self.edges), **self._scenarios_shown(lists)})
        filled = [{"kind": "node-content-applied", "nodeId": node_id, "content": content}
                  for node_id, content in started.items()]
        return ([step, *filled] if filled else step), did

    def _take(self, spec) -> None:
        """The nodes on the canvas that the additions which landed took into
        their scenarios' boxes, keeping their code and connections; each one
        with a place there was moved to it by a step before (:meth:`_move`)."""
        self.taken = self._taken({n.get("id"): n for n in (spec.get("dataflow") or {}).get("nodes") or []
                                  if isinstance(n, dict)})

    def _taken(self, by_id: dict, *, landed: bool = True) -> list[tuple[str, list[str]]]:
        """Each addition, by its scenario's name, with the nodes of *by_id*,
        nodes by id, that it takes into its box: those not the plan's own.
        With *landed*, the additions that landed; else those not refused, which
        the plan's last step lands (``plan_scenarios.apply_scenarios``)."""
        states = self.landing.get("scenarioStates") or {}
        refs = {n["ref"] for n in self.plan.get("nodes", [])}
        taken = []
        for index, entry in enumerate(self.plan.get("scenarios") or []):
            state = states.get(str(index))
            if not plan_scenarios.is_addition(entry) or (state != "applied" if landed else state == "refused"):
                continue
            took = [m for m in entry["nodes"] if m not in refs and m in by_id]
            if took:
                taken.append((entry["name"], took))
        return taken

    def _moved_shown(self) -> dict:
        """The nodes on the canvas it moved into a box, each by its id with
        its place there, which a canvas no doc binds moves (``movedNodes``)."""
        return {"movedNodes": copy.deepcopy(self.moved)} if self.moved else {}

    def _step(self, mutation: dict) -> dict:
        """One step's canvas mutation, for a canvas no doc binds, which takes
        each step in turn: with the goal the step's write gave the dataflow
        (``task``), which such a canvas takes while its own goal is still
        empty or only whitespace."""
        return {"kind": "graph-created", "planId": self.plan_id, "step": len(self.landed), **mutation,
                **({"task": self.goal} if self.filled else {})}

    # ── what landed ────────────────────────────────────────────────────────

    def _keep(self, spec) -> None:
        """Keep, in *spec*, the plan as far as it landed: its change on the
        planner's attachment, and the planner's session and plan, which
        Build & validate and Solve work on."""
        change = self.change
        change["nodeIds"] = [n["id"] for n in self.created]
        change["edgeIds"] = [str(e["id"]) for e in self.edges]
        change["removedNodeIds"] = sorted(self.removed_nodes)
        change["removedEdgeIds"] = sorted(self.removed_edges)
        change["scenarioIds"] = [s.get("id") for s in self.scenarios if isinstance(s, dict) and s.get("id")]
        joined = plan_scenarios.joined_ids(self.landing)
        if joined:
            # The scenarios already there it put nodes in: its Undo puts each
            # back as it was, on a canvas no doc binds too.
            change["joinedScenarioIds"] = joined
        taken = list(dict.fromkeys([*(node_id for _name, took in self.taken for node_id in took),
                                    *(moved["id"] for moved in self.moved)]))
        if taken:
            # The nodes on the canvas it took into a box or moved there, which
            # are not its own: its Undo puts each back at its place, out of the box.
            change["takenNodeIds"] = taken
        agents_changes.keep(spec, self.attachment_id, change)
        record = attachments.get_attachment(spec, self.attachment_id)
        if record is None:
            return
        record["builderSession"] = copy.deepcopy(self.session_before)
        # A planned node holds its starter once the last step gave it; a row's holds it already.
        started = {ref: s for ref, s in self.starters.items()
                   if ref not in self.starting or self.landed_refs.get(ref) in self.started}
        record, self.node_runs = _plan_apply_session(
            spec, self.attachment_id, self.plan_id, self.created, self.remove_node_set, self.landed_refs, started,
        )
        if record is not None:
            # Build & validate and the rows' Solve and Run work on this plan.
            record["builderSession"]["planProposalId"] = self.plan_id
            record["planProposal"] = {**self.landing, "status": "applied", "appliedNodeIds": dict(self.landed_refs)}

    def _scenarios_shown(self, lists: dict) -> dict:
        """The scenarios a canvas no doc binds takes as the plan lands: those
        it made, joined or changed otherwise, whole (``scenarios``), and
        *lists*, the outcomes lists alone it changed of the others, by
        scenario id (``scenarioOutcomes``), which leave the rest of each
        scenario as the canvas holds it. A list of a scenario it hands whole
        is in that scenario already."""
        shown = [*self.scenarios, *self.joined, *self.refilled]
        whole = {s.get("id") for s in shown if isinstance(s, dict)}
        lists = {key: value for key, value in lists.items() if key not in whole}
        return {**({"scenarios": copy.deepcopy(shown)} if shown else {}),
                **({"scenarioOutcomes": copy.deepcopy(lists)} if lists else {})}

    def canvas(self) -> dict:
        """The plan as it landed, as one canvas mutation, for a canvas the
        dataflow's doc binds, which has it already and frames it."""
        return {
            "kind": "graph-created", "planId": self.plan_id, "nodes": copy.deepcopy(self.created),
            "edges": copy.deepcopy(self.edges), "removedNodeIds": sorted(self.removed_nodes),
            "removedEdgeIds": sorted(self.removed_edges),
            **self._scenarios_shown(self.outcome_lists),
            **self._moved_shown(),
            **({"task": self.change["goalSet"]} if "goalSet" in self.change else {}),
        }

    def joined_with_new(self) -> list[dict]:
        """The scenarios already in the dataflow that it put new nodes in, as
        its write left them: of those it put nodes in, the ones an addition
        that names one of its refs joined."""
        refs = {n["ref"] for n in self.plan.get("nodes", [])}
        to = {s.get("scenario") for s in self.plan.get("scenarios") or []
              if plan_scenarios.is_addition(s) and any(m in refs for m in s["nodes"])}
        return [s for s in self.joined if s.get("id") in to]

    def fed_named(self, flow: dict) -> list[str]:
        """The scenarios whose feeds the plan's result names, by id, in the
        order of *flow*, the dataflow as it is once the plan landed: each it
        saved or put nodes in, and each other one that feeds other nodes in
        *flow* than before the plan (``plan_scenarios.scenarios_fed``),
        whoever changed them, a scenario made while the plan landed having
        fed none before it. The nodes compare as sets, so one whose nodes a
        write only reordered goes unnamed."""
        touched = {s.get("id") for s in [*self.scenarios, *self.joined] if isinstance(s, dict)}
        return [s["id"] for s, fed in plan_scenarios.scenarios_fed(flow)
                if s["id"] in touched or set(fed) != self.fed_before.get(s["id"], set())]

    def titles(self) -> dict:
        """Each planned node's title, by its node's id."""
        return {self.ref_to_id.get(n["ref"]): n.get("title") for n in self.plan.get("nodes", []) if n.get("title")}

    def named(self, node_ids) -> str:
        """The nodes *node_ids* by name: a planned node's title, else an
        existing node's name as its canvas shows it, told apart from one of
        the same name (``told_apart``), else its id. A node the plan took into
        a box is named as the canvas showed it before, in no box."""
        titles = self.titles()
        took = {node_id for _name, taken in self.taken for node_id in taken}
        boxed = {node_id: name for node_id, name in scenario_names((self.spec or {}).get("dataflow")).items()
                 if node_id not in took}
        existing = told_apart(
            {n.get("id"): n for n in self.before if isinstance(n, dict)},
            templates=node_names.template_labels(self.user_key, self.project_id), scenarios=boxed,
        )
        names = [repr(titles.get(i) or existing.get(i) or i) for i in node_ids or ()]
        return ", ".join(names) or "a node"

    def left_undone(self) -> str:
        """What the last step would have landed, in a few words: only the
        connections its write took out, when it landed the rest."""
        if self.dropped:
            return count_label(len(self.dropped), "connection")
        parts = []
        if self.plan.get("edges"):
            parts.append(count_label(len(self.plan["edges"]), "connection"))
        if self.plan.get("scenarios"):
            parts.append(count_label(len(self.plan["scenarios"]), "scenario"))
        if self.starting:
            parts.append(f"the starter of {count_label(len(self.starting), 'node')}")
        return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _normal(value):
    """*value*, each number a float: two reads of one dataflow are compared
    whatever form each gives a number."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        return {key: _normal(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normal(item) for item in value]
    return value


#: The fields of a dataflow a plan's Undo does not judge as whole fields: its
#: nodes and connections, which it checks one by one, and its goal, which has
#: its own rule.
_ONE_BY_ONE = frozenset({"nodes", "edges", "task"})


def _written_by_the_plan(before: dict, then: dict) -> set:
    """The fields of the dataflow the plan's writes changed: those that differ
    between *before*, the dataflow its first write found, and *then*, the one
    its last write left, but for :data:`_ONE_BY_ONE`. Between a plan's writes
    only its goal, its own nodes with everything in them and every connection
    to them, the connections it drew, the scenarios it saved, and an outcomes
    list that one save of the list the earlier write left gives on the
    dataflow the later write found, change without refusing its Undo
    (:func:`_only_the_plan_between`), as when a connection drawn to the
    plan's node fills an empty list. So each such field is the plan's, a
    list a save changed between its writes among them."""
    return {name for name in (set(before) | set(then)) - _ONE_BY_ONE
            if not doc_mapping.same(before.get(name, doc_mapping.MISSING), then.get(name, doc_mapping.MISSING))}


def _only_outcomes(was: dict, now: dict) -> bool:
    """Whether scenario *now* is *was* with another outcomes list and nothing
    else of it changed, as a write changes one
    (``scenario_sets.kept_context_outcomes``): it fills an empty list with
    what the scenario feeds, and drops from a list each node the scenario no
    longer feeds."""
    return (not doc_mapping.same(was.get("outcomes"), now.get("outcomes"))
            and doc_mapping.same({**was, "outcomes": now.get("outcomes")}, now))


def _scenarios_by_id(flow: dict) -> dict:
    """*flow*'s scenarios as a step of a plan reads them before its write, by id."""
    return {s.get("id"): copy.deepcopy(s) for s in flow.get("scenarios") or [] if isinstance(s, dict)}


def _outcomes_changed(read: dict, flow: dict, skip: frozenset | set = frozenset()) -> tuple[dict, list]:
    """Of the scenarios *read*, by id as a step read them
    (:func:`_scenarios_by_id`), those its write changed, as *flow* holds them
    after it, but for the ones *skip* names: the outcomes lists of those it
    changed in nothing else (:func:`_only_outcomes`), by scenario id, and the
    others whole."""
    changed = [s for s in flow.get("scenarios") or []
               if isinstance(s, dict) and s.get("id") in read and s.get("id") not in skip
               and not doc_mapping.same(read[s.get("id")], s)]
    lists = {s.get("id"): copy.deepcopy(s.get("outcomes")) for s in changed if _only_outcomes(read[s.get("id")], s)}
    return lists, [s for s in changed if s.get("id") not in lists]


def _outcomes_by_the_plan(before: dict, then: dict, change: dict) -> dict:
    """The outcomes lists the plan's writes changed, when they are all it
    changed of the scenarios: each scenario whose outcomes list alone
    differs between *before* and *then* (:func:`_only_outcomes`), an empty
    one a connection of the plan made its scenario feed something and its
    write filled, one a removal of the plan left its scenario not feeding a
    node of and its write cut, or one a save changed between the plan's
    writes, which counts as the plan's (:func:`_written_by_the_plan`), by its
    id, with the list it had in *before*. None when the plan saved a
    scenario or put its nodes in one (``scenarioIds``,
    ``joinedScenarioIds``), or when its writes changed anything else of the
    scenarios: such a plan wrote the scenarios. The Undo of a plan that
    changed only such lists gives back those of the scenarios still there,
    and every other list that reads as the plan left it
    (``history._left_alone``), each as the plan found it, and keeps every
    other change to the scenarios, a scenario removed since among them, so a
    scenario renamed after it, that one or another, keeps its name."""
    if change.get("scenarioIds") or change.get("joinedScenarioIds"):
        return {}
    found, left = before.get("scenarios"), then.get("scenarios")
    if not isinstance(found, list) or not isinstance(left, list) or len(found) != len(left):
        return {}
    lists: dict = {}
    for was, now in zip(found, left):
        if not isinstance(was, dict) or not isinstance(now, dict) or was.get("id") != now.get("id"):
            return {}
        if doc_mapping.same(was, now):
            continue
        if not _only_outcomes(was, now):
            return {}
        had = was.get("outcomes")
        lists[was.get("id")] = copy.deepcopy(had) if isinstance(had, list) else []
    return lists


def _outside_the_plan(dataflow: dict, change: dict, wrote: set, outcomes: dict | None = None, *,
                      now: dict | None = None) -> dict:
    """What of *dataflow* must still be as the plan left it for its Undo to go
    ahead, since the Undo puts it back: its nodes but the plan's own, its
    connections but those the plan drew or that touch its nodes, and the
    fields the plan wrote (*wrote*), its scenarios but its own among them, or,
    when it changed only outcomes lists, filling or cutting them
    (*outcomes*, :func:`_outcomes_by_the_plan`), those lists alone, of the
    scenarios *now* holds: a scenario removed since is on neither side, and
    the put-back leaves its list out too. A field the plan did not write,
    and the goal, the Undo leaves as they are now (:func:`_undo_plan`): a
    change to such a field holds it back only when the put-back would change
    it, as a scenario made after the plan that holds one of its nodes, or an
    outcomes list that reads as a pick and names a node only the plan's
    connections feed (``history.KeptWouldChange``).

    Each scenario's outcomes list is read as one save keeps it on *now*,
    when given, on both sides alike: its nodes, connections and boxes
    (``history.outcomes_read``). *now* is the dataflow now for the Undo's
    own check (:func:`_undo_read`), and, between two of the plan's writes,
    the one the later write found (:func:`_only_the_plan_between`). So a
    list counts as Curio's when one save of the list the plan left gives it
    there, and any other list reads as a pick. A save never puts back a node
    it cut, nor adds one to a list that is not empty, so a list a series of
    changes left can read as a pick no one made, such as one a connection to
    the plan's node, deleted and drawn again, left cut, one that lost a node
    to a box whose scenario was then removed, one filled while its scenario
    fed part of what it feeds now, or one emptied by hand, which the save
    fills again with everything its scenario feeds."""
    own = set(change.get("nodeIds") or [])
    own_edges = set(change.get("edgeIds") or [])
    own_scenarios = set(change.get("scenarioIds") or [])
    flow = doc_mapping.owned(dataflow)
    on = None if now is None else doc_mapping.owned(now)
    if on is not None:
        flow = history.outcomes_read(flow, on)
    out = {key: value for key, value in flow.items() if key in wrote and key != "scenarios"}
    out["nodes"] = {n.get("id"): n for n in flow.get("nodes") or [] if isinstance(n, dict) and n.get("id") not in own}
    out["edges"] = {
        str(e.get("id")): e for e in flow.get("edges") or []
        if isinstance(e, dict) and str(e.get("id")) not in own_edges
        and e.get("source") not in own and e.get("target") not in own
    }
    if "scenarios" in wrote:
        out["scenarios"] = [s for s in flow.get("scenarios") or []
                            if not (isinstance(s, dict) and s.get("id") in own_scenarios)]
    elif outcomes:
        # A list it changed that reads otherwise since refuses the Undo. A scenario removed
        # since is on neither side, by now's ids, and its list stays out of the put-back too.
        there = None if on is None else {s.get("id") for s in on.get("scenarios") or [] if isinstance(s, dict)}
        out["scenarios"] = {s.get("id"): s.get("outcomes") for s in flow.get("scenarios") or []
                            if isinstance(s, dict) and s.get("id") in outcomes
                            and (there is None or s.get("id") in there)}
    return _normal(out)


def _only_the_plan_between(user_key: str, project_id: str, earlier: dict, later: dict, change: dict) -> bool:
    """Whether what reached the log between two of a plan's points, *earlier*
    and *later*, changed nothing of the dataflow but its goal and the plan's
    own nodes, connections and scenarios (``history.between``), which the
    plan's Undo does not compare: the Undo removes those nodes with
    everything in them and every connection to them, as
    :func:`_outside_the_plan` leaves them out with the rest. So an
    open tab's write into a node the plan just added, a setting its canvas
    gives the node, code typed there or a connection drawn to it, is the
    plan's. Both sides read each outcomes list as one save keeps it on the
    dataflow *later* found (``history.outcomes_read``), so a list counts as
    the plan's when one save of the list *earlier* left gives it there, as
    when a connection drawn to the plan's node fills an empty one. A change
    to any other node or connection, or to a field of the dataflow, is not,
    nor is a list that reads otherwise, though only connections to the
    plan's nodes made it, as connections drawn to two of them in two saves,
    after which a list that was empty holds only what the first made its
    scenario feed."""
    flows = history.between(user_key, project_id, earlier, later)
    if flows is None:
        return False
    left, found = flows
    fields = (set(left) | set(found)) - _ONE_BY_ONE
    return (_outside_the_plan(left, change, fields, now=found)
            == _outside_the_plan(found, change, fields, now=found))


#: The version of the dataflow as it is that a plan's Undo anyway makes first,
#: when the version on the canvas does not hold it (``history.as_it_is``).
KEPT_BEFORE_THE_UNDO = "Kept before the Undo"


class AsksFirst(Exception):
    """A plan's Undo that asks before it takes the plan away: the plan's
    nodes hold lines people typed into them since it landed (``typed``,
    :func:`_typed_into`). Nothing was undone."""

    def __init__(self, typed: list[dict]):
        super().__init__("Someone typed into this plan's nodes after it landed; nothing was undone.")
        self.typed = typed


def _typed_into(user_key: str, project_id: str, first: dict, own: list, dataflow: dict) -> list[dict]:
    """The plan's nodes *own* that still hold a line a person typed into them
    since its first write (*first*), with the people whose lines they hold
    (``history.typed_since``), in the plan's order: each named as its header
    names it, told apart from the others named with it (``told_apart``),
    with those people by account and name. What the plan's Undo asks about
    first."""
    typed = history.typed_since(user_key, project_id, first, own)
    if not typed:
        return []
    nodes = {n.get("id"): n for n in dataflow.get("nodes") or [] if isinstance(n, dict) and n.get("id") in typed}
    names = told_apart(nodes, templates=node_names.template_labels(user_key, project_id),
                       scenarios=scenario_names(dataflow))
    return [{"nodeId": node, "name": names.get(node) or node,
             "by": [{"account": str(by.get("account")), "name": by.get("name")} for by in typed[node]]}
            for node in own if node in typed]


def _undo_plan(user_key: str, project_id: str, attachment_id: str, change: dict, by: dict, label: str, *,
               anyway: bool = False) -> tuple[list[dict], list[dict]]:
    """Undo a plan an agent landed: put back the dataflow as the plan's first
    write found it (``history.dataflow_found_by``), the version before it with
    what a person changed since that made no version of its own, such as a
    goal or a description written (``history.put_back``), for every tab, so
    what it removed comes back with its connections and what it added goes.
    It takes back only what the plan wrote: every field of the dataflow the
    plan did not write stays as it is now (the put-back's ``keep``). When it
    keeps the scenarios, as after a plan that changed only outcomes lists,
    filling or cutting them (:func:`_outcomes_by_the_plan`), or none of them,
    each list that reads as the plan left it goes back as it was before the
    plan, and every other change to the scenarios stays
    (``history.put_back``'s ``left``). Refused, with nothing changed, when
    someone changed the dataflow between its writes, but for its goal and
    the plan's own nodes, with everything in them and every connection to
    them (:func:`_only_the_plan_between`), or when, but for those nodes and
    the plan's own connections, what it puts back is no longer what the plan
    left (:func:`_outside_the_plan`), or when the put-back would change a
    field it keeps, as a scenario made after the plan that holds one of its
    nodes, or an outcomes list that reads as a pick and names a node only
    the plan's connections feed (``history.KeptWouldChange``): a put-back
    would erase what reads as a person's work. Each side of each comparison reads a
    scenario's outcomes list one way, as one save keeps it on one dataflow
    (``history.outcomes_read``): the dataflow now, or, between two of the
    plan's writes, the one the later write found. A list counts as Curio's,
    as the plan left it, when one save of the list the plan left gives it
    there; any other list reads as a pick, though a series of changes may
    have made it and no one picked it (:func:`_outside_the_plan`). The
    dataflow's goal never refuses it, changed between the plan's writes or
    after them: the goal goes back
    only when the plan set it (``goalSet``) and it still reads what the plan
    wrote, checked again in the put-back's own transaction (its ``expect``),
    and stays as it is otherwise. The planner's session goes back to what it
    was. The Undo is a version of its own made from the one on the canvas,
    as any other change is, named *label* ("Undid Dataflow Builder's
    change"), since what it leaves is the dataflow now without what the plan
    wrote, not the version before the plan, which it names (``restores``).

    When the plan's nodes still hold lines people typed into them since it
    landed (:func:`_typed_into`), it asks first, once nothing refuses it:
    :class:`AsksFirst`, with nothing changed and no typing ended. *anyway*
    goes ahead. Before the put-back, the typing under way in the plan's nodes
    ends, each its own version (``history.end_typing_in``), and when it takes
    typed lines away and the version on the canvas then does not hold the
    dataflow as it is, as when a typing it ended ends before one listed above
    it, a version of the dataflow as it is comes first (``history.as_it_is``,
    :data:`KEPT_BEFORE_THE_UNDO`): so the version before the Undo holds what
    was typed.

    It reads the dataflow and asks holding the spec lock alone
    (:func:`_undo_read`), so the room's tabs go on meanwhile. Then it takes
    the doc's lock (``history.holding``): when the log's end moved since its
    reads, a tab changed the dataflow meanwhile, and it reads again holding
    the lock, so it asks, or keeps what was typed, as the dataflow is; it
    ends the typing and writes there, so no tab's change comes between. It
    marks its change undone before it lets go of the spec lock, and an Undo
    of a change no longer applied is refused there, as undone already: a
    second Undo that came meanwhile undoes nothing. Answers the canvas
    mutations a tab no doc binds takes, and who typed where (none when no one
    did)."""
    from utk_curio.backend.app.projects import storage as projects_storage

    change_id = change["changeId"]
    with projects_storage.spec_write_lock(user_key, project_id):
        status = _status_of(user_key, project_id, attachment_id, change_id)
        if status is None:
            raise AgentServiceError(f"change {change_id!r} not found", 404)
        if status != agents_changes.APPLIED:
            # Another Undo of it, which held this lock first, undid it.
            raise AgentServiceError("this change was undone already", 409)
        seen = history.log_place(user_key, project_id)
        read = _undo_read(user_key, project_id, change, by, label, anyway=anyway)
        with history.holding(user_key, project_id):
            if history.log_place(user_key, project_id) != seen:
                # A tab changed the dataflow while the Undo read it: it reads again, holding the doc's lock.
                read = _undo_read(user_key, project_id, change, by, label, anyway=anyway)
            # What anyone typed in the plan's nodes is a version before the Undo takes them away.
            history.end_typing_in(user_key, project_id, read.own)
            if read.typed:
                # The version before the Undo is the dataflow as the Undo found it, what was typed in it.
                history.as_it_is(user_key, project_id, by, KEPT_BEFORE_THE_UNDO)
            put = _plan_put_back(user_key, project_id, read, change, by, label)
        goal_back = read.goal_back and "task" not in put.get("kept", ())
        spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
        record = attachments.get_attachment(spec, attachment_id)
        if record is not None:
            agents_changes.marked_undone(record, change_id, read.typed)
            record["builderSession"] = copy.deepcopy(change.get("session") or {})
            if (record.get("planProposal") or {}).get("proposalId") == change.get("planId"):
                # The plan before it, when there was one, is the planner's again.
                if isinstance(change.get("planBefore"), dict):
                    record["planProposal"] = copy.deepcopy(change["planBefore"])
                else:
                    record.pop("planProposal", None)
        pruned = attachments.prune_orphaned_attachments(spec)
        dataflow_docs.write(user_key, project_id, spec, agents_spec_reads._person(user_key, "undo"))
    sessions.delete_sessions_of(user_key, project_id, pruned)
    removed = set(change.get("removedNodeIds") or [])
    removed_edges = set(change.get("removedEdgeIds") or [])
    before = read.before
    goal_before = before.get("task") if isinstance(before.get("task"), str) else ""
    # A plan that wrote the scenarios: each one already there that it changed
    # goes back as it was, one it put nodes in among them. Else the scenarios
    # stay, and the put-back hands back the lists it gave back (``outcomes``).
    joined = set(change.get("joinedScenarioIds") or [])
    made = set(change.get("scenarioIds") or [])
    then = {s.get("id"): s for s in read.then.get("scenarios") or [] if isinstance(s, dict)}
    put_back = [] if "scenarios" in read.keep else [
        s for s in before.get("scenarios") or []
        if isinstance(s, dict) and s.get("id") not in made
        and (s.get("id") in joined or not doc_mapping.same(s, then.get(s.get("id"), doc_mapping.MISSING)))
    ]
    # The nodes on the canvas it took into a box go back to their places.
    found = {n.get("id"): n for n in before.get("nodes") or [] if isinstance(n, dict)}
    moved = [{"id": node_id, "x": found[node_id].get("x"), "y": found[node_id].get("y")}
             for node_id in change.get("takenNodeIds") or [] if node_id in found]
    return [{
        "kind": "graph-created", "planId": f"undo:{change['changeId']}",
        "nodes": [n for n in before.get("nodes") or [] if isinstance(n, dict) and n.get("id") in removed],
        "edges": [e for e in before.get("edges") or [] if isinstance(e, dict) and str(e.get("id")) in removed_edges],
        "removedNodeIds": list(change.get("nodeIds") or []),
        "removedEdgeIds": list(change.get("edgeIds") or []),
        # The scenarios it saved go, and those it put nodes in or changed are
        # as they were, for a canvas no doc binds; when the scenarios stay,
        # the canvas's take back the lists the put-back gave back, by id, as
        # its write holds them, and keep the rest as they are.
        **({"removedScenarioIds": list(change["scenarioIds"])} if change.get("scenarioIds") else {}),
        **({"scenarios": put_back} if put_back else {}),
        **({"scenarioOutcomes": copy.deepcopy(put["outcomes"])} if put.get("outcomes") else {}),
        **({"movedNodes": moved} if moved else {}),
        # The goal it took back, for a canvas no doc binds, which takes it
        # while its own goal still reads the plan's.
        **({"task": goal_before, "goalSet": change["goalSet"]} if goal_back else {}),
    }], read.typed


def _status_of(user_key: str, project_id: str, attachment_id: str, change_id: str) -> str | None:
    """The status the attachment keeps for its change *change_id* now:
    applied, undone, or ``None`` for a change it no longer keeps."""
    record = attachments.get_attachment(agents_spec_reads._live_spec_or_404(user_key, project_id), attachment_id)
    kept = next((c for c in (record or {}).get("changes") or []
                 if isinstance(c, dict) and c.get("changeId") == change_id), None)
    return kept.get("status") if kept is not None else None


class _UndoRead(NamedTuple):
    """What a plan's Undo read of the dataflow before it writes
    (:func:`_undo_read`)."""

    points: list
    steps: list
    first: dict
    before: dict
    then: dict
    current: dict
    keep: frozenset
    goal_back: bool
    own: list
    typed: list


def _undo_read(user_key: str, project_id: str, change: dict, by: dict, label: str, *,
               anyway: bool) -> _UndoRead:
    """What a plan's Undo reads before it writes (:func:`_undo_plan`): the
    history's points, the plan's own among them, the dataflow its first
    write found (``before``), the one its last write left (``then``) and the
    one now (``current``), the fields its put-back keeps, whether the goal
    goes back, the plan's nodes, and who typed into them
    (:func:`_typed_into`). Refused as :func:`_undo_plan`
    says, its put-back checked with nothing written (``history.put_back``'s
    ``dry_run``); and when people typed into the plan's nodes, it asks first
    (:class:`AsksFirst`), unless *anyway*."""
    change_id = change["changeId"]
    points = history.points(user_key, project_id)
    steps = [i for i, p in enumerate(points) if p.get("change") == change_id]
    if not steps or not points[steps[0]].get("parent"):
        raise AgentServiceError("This plan is not in the dataflow's history; nothing was undone.", 409)
    first, last = points[steps[0]], points[steps[-1]]
    for at, after in zip(steps, steps[1:]):
        if not (history.follows(user_key, project_id, points[at], points[after])
                or _only_the_plan_between(user_key, project_id, points[at], points[after], change)):
            raise _changed_after(points[at + 1:], change_id)
    then = history.dataflow_at(user_key, project_id, last["id"])
    before = history.dataflow_found_by(user_key, project_id, first)
    now = dataflow_docs.live(user_key, project_id)
    if then is None or before is None or now is None:
        raise AgentServiceError("This plan's version can no longer be rebuilt; nothing was undone.", 409)
    current = doc_mapping.owned(now.get("dataflow") or {})
    wrote = _written_by_the_plan(before, then)
    # A plan whose writes changed only outcomes lists, filling or cutting
    # them, wrote those lists, not the scenarios.
    outcomes = _outcomes_by_the_plan(before, then, change) if "scenarios" in wrote else {}
    if outcomes:
        wrote.discard("scenarios")
    # Both read each scenario's outcomes list as a save keeps it on the dataflow now.
    if (_outside_the_plan(then, change, wrote, outcomes, now=current)
            != _outside_the_plan(current, change, wrote, outcomes, now=current)):
        raise _changed_after(points[steps[-1] + 1:], change_id)
    goal_back = "goalSet" in change and current.get("task") == change["goalSet"]
    # Each field the plan did not write stays as it is now; the goal by its own rule.
    keep = (set(before) | set(current)) - _ONE_BY_ONE - wrote
    if not goal_back:
        keep.add("task")
    own = [str(node) for node in change.get("nodeIds") or []]
    read = _UndoRead(points, steps, first, before, then, current, frozenset(keep), goal_back, own, [])
    # A put-back that would be refused is refused before anything is asked.
    _plan_put_back(user_key, project_id, read, change, by, label, dry_run=True)
    typed = _typed_into(user_key, project_id, first, own, current)
    if typed and not anyway:
        raise AsksFirst(typed)
    return read._replace(typed=typed)


def _plan_put_back(user_key: str, project_id: str, read: _UndoRead, change: dict, by: dict, label: str, *,
                   dry_run: bool = False) -> dict:
    """A plan's Undo's put-back (``history.put_back``): the dataflow as the
    plan's first write found it, but for the fields it keeps, as a version
    on top named *label*; with *dry_run*, checked with nothing written. In
    the scenarios it keeps, each outcomes list that reads as the plan's last
    write left it goes back as it was before the plan (its ``left``).
    Refused as :func:`_undo_plan` says."""
    try:
        # The goal goes back only while it still reads the plan's as the put-back writes.
        return history.put_back(user_key, project_id, read.first["parent"], by, keep=sorted(read.keep),
                                target=copy.deepcopy(read.before),
                                expect={"task": change["goalSet"]} if read.goal_back else None, dry_run=dry_run,
                                version={"kind": history.GRAPH, "what": label, "restores": read.first["parent"],
                                         "by": by},
                                left=copy.deepcopy(read.then))
    except history.KeptWouldChange as exc:
        # A field it keeps names what it takes away: a scenario made after the plan holding its node,
        # or an outcomes list that reads as a pick naming a node only the plan's connections feed.
        raise _changed_after(read.points[read.steps[-1] + 1:], change["changeId"]) from exc
    except history.HistoryError as exc:
        raise AgentServiceError(str(exc), exc.status) from exc


def _changed_after(points: list, change_id: str) -> AgentServiceError:
    """The refusal of a plan's Undo when someone changed the dataflow after
    its first write, named after the first of *points* by a person or
    another agent."""
    later = next((p.get("by") for p in points if p.get("change") != change_id and (p.get("by") or {}).get("name")),
                 None)
    name = (later or {}).get("name") or "Someone"
    return AgentServiceError(f"{name} changed this dataflow after; nothing was undone.", 409)


def _unknown_endpoints(plan: dict, existing_nodes: dict) -> list[tuple[int, str, str]]:
    """Each end of the plan's edges that is neither a ref of the plan nor a
    node of the dataflow, as ``(index, "from" or "to", the end)``."""
    refs = {n["ref"] for n in plan["nodes"]}
    return [(i, end, edge[end]) for i, edge in enumerate(plan["edges"]) for end in ("from", "to")
            if edge[end] not in refs and edge[end] not in existing_nodes]


def _plan_revision_errors(plan: dict, existing_nodes: dict, existing_edges: list) -> list[str]:
    """Revision validation against the saved spec (dev/59): removal targets and existing-id edge
    endpoints must be real; the grammar could only check shape. Errors feed the same correction
    rounds as every plan failure."""
    existing_edge_ids = {str(e.get("id")) for e in existing_edges}
    remove_nodes = plan.get("removeNodes", [])
    remove_edges = plan.get("removeEdges", [])
    revision_errors: list[str] = []
    for node_id in remove_nodes:
        if node_id not in existing_nodes:
            revision_errors.append(
                agent_text.message("plan.remove-node-unknown", node_id=repr(node_id))
            )
    for edge_id in remove_edges:
        if edge_id not in existing_edge_ids:
            revision_errors.append(
                agent_text.message("plan.remove-edge-unknown", edge_id=repr(edge_id))
            )
    for i, end, endpoint in _unknown_endpoints(plan, existing_nodes):
        revision_errors.append(
            agent_text.message("plan.edge-endpoint-unknown", i=i, label=end, endpoint=repr(endpoint))
        )
    return revision_errors


def _empty_edge_error(problem: dict, edge: dict, label) -> str:
    """Why the plan's data edge *edge* would carry nothing
    (``plan_topology.data_edge_problems``), its ends named by *label*."""
    i, source, target = problem["index"], repr(label(edge["from"])), repr(label(edge["to"]))
    if problem["why"] == plan_topology.HANDS_NOTHING_ON:
        return agent_text.message("plan.edge-hands-nothing-on", i=i, source=source, target=target)
    return agent_text.message("plan.edge-not-read", i=i, source=source, target=target,
                              hands=", ".join(problem["hands"]), reads=", ".join(problem["reads"]))


def _plan_topology_refusal(plan: dict, existing_nodes: dict, existing_edges: list, available: dict,
                           remove_node_set: set, remove_edges: list, *, names: dict | None = None) -> str | None:
    """dev/112 (DEC-070): the topology refusal, or None: an interaction edge must reach a node that
    shows the selection it carries, a plan DATA edge must carry something its target reads, as the
    canvas asks of one a person draws, and none may close a cycle in the NET graph; validated
    BEFORE anything materializes. A data edge the dataflow holds already is not judged: the plan
    draws nothing for it (:func:`_what_it_draws`)."""
    # dev/112 (DEC-070): topology validated BEFORE anything materializes, like
    # fan-in. (1) An interaction edge must reach a node that shows the
    # selection it carries (plan_topology.interaction_edge_errors): an
    # executable rule, not prose the model must infer. (2) No
    # plan DATA edge may close a cycle in the NET graph. Before this, an
    # agent asked to "make it an interaction edge" had its kind dropped by
    # the grammar and re-applied the same data edge — the same cycle — on
    # every round; the only enforcement was the execution runner's refusal,
    # which the agent never saw. (3) A plan DATA edge carries something its
    # target reads, by the canvas's own rule (plan_topology.data_edge_problems).
    plan_types = {n["ref"]: n["nodeType"] for n in plan["nodes"]}

    def _type_of_endpoint(endpoint: str):
        if endpoint in plan_types:
            return plan_types[endpoint]
        node = existing_nodes.get(endpoint)
        return node.get("type") if node else None

    drawn = _what_it_draws(plan, existing_edges, remove_node_set, set(remove_edges))
    net_pairs = plan_topology.net_data_edges(
        existing_edges, drawn, remove_node_set, set(remove_edges)
    )
    # A Map Editor node's link is to a map it feeds once the plan applies.
    kind_errors = plan_topology.interaction_edge_errors(plan, _type_of_endpoint, available, net_pairs)
    if kind_errors:
        return "\n- ".join([agent_text.message("plan.interaction-edges-invalid")] + kind_errors)
    # A view an interaction edge names is a view, by its id, of the Autark
    # node at that end: the edge joins that view's dot.
    view_errors = plan_topology.interaction_view_errors(
        plan, _type_of_endpoint, available, lambda endpoint: (existing_nodes.get(endpoint) or {}).get("content"),
    )
    if view_errors:
        return "\n- ".join([agent_text.message("plan.interaction-views-invalid")] + view_errors)

    def _label(node_id: str) -> str:
        return _plan_endpoint_label(node_id, plan, existing_nodes, names=names)

    closing = plan_topology.closing_plan_edges(net_pairs, drawn)
    if closing:
        cycle_errors = [
            agent_text.message(
                "plan.edge-closes-cycle", source=repr(_label(u)), target=repr(_label(v)),
                cycle=plan_topology.format_cycle(path, _label),
            )
            for u, v, path in closing[:5]
        ]
        return "\n- ".join(
                [agent_text.message("plan.creates-cycle")]
                + cycle_errors
                + [
                    agent_text.message("plan.cycle-remedy")
                ]
        )
    empty = [problem for problem in plan_topology.data_edge_problems(plan, _type_of_endpoint, available)
             if plan["edges"][problem["index"]] in drawn["edges"]]
    if empty:
        return "\n- ".join([agent_text.message("plan.data-edges-invalid")]
                           + [_empty_edge_error(problem, plan["edges"][problem["index"]], _label) for problem in empty])
    return None


def _plan_cascade_edge_ids(existing_edges: list, remove_node_set: set, remove_edges: list) -> list[str]:
    """The cascade: edges incident to removed nodes die with them (dev/59), computed here for the
    plan's card, recomputed at apply as the truth."""
    return [
        str(e.get("id"))
        for e in existing_edges
        if (e.get("source") in remove_node_set or e.get("target") in remove_node_set)
        and str(e.get("id")) not in set(remove_edges)
    ]


def _plan_positions(plan: dict, existing_nodes: dict, scenarios: list = ()) -> dict[str, dict]:
    """dev/67-5: positions computed ONCE at mint, so per-node applies land exactly where the whole-plan
    apply would have put them (both read the same map). Extent from the pre-removal spec — victims
    may inflate it slightly; a stable layout beats a perfectly tight one. The nodes an addition puts
    in a scenario on the canvas (*scenarios*, the dataflow's) go in its box: in rows under its nodes,
    from its left edge, the plan's new ones by their refs and those already on the canvas it takes
    by their ids, after them in the first column of the new ones."""
    layout_depths = _plan_depths(plan["nodes"], plan["edges"])
    positions: dict[str, dict] = {}
    refs = {n["ref"] for n in plan["nodes"]}
    for entry in plan.get("scenarios") or []:
        if not plan_scenarios.is_addition(entry):
            continue
        target = next((s for s in scenarios if s["id"] == entry["scenario"]), None)
        placed = placed_nodes([existing_nodes[m] for m in (target or {}).get("nodes") or [] if m in existing_nodes])
        if not placed:
            continue
        left = min(p["x"] for p in placed)
        below = max(p["y"] + p["height"] for p in placed) + _NODE_V_GUTTER
        joining = [n for n in plan["nodes"] if n["ref"] in entry["nodes"]]
        taken = [m for m in entry["nodes"] if m not in refs and m in existing_nodes]
        first = min((layout_depths.get(n["ref"], 0) for n in joining), default=0)
        positions.update(_laid_out([*joining, *({"ref": m} for m in taken)],
                                   {**layout_depths, **{m: first for m in taken}}, left, below))
    right = _right_edge(existing_nodes.values())
    ys = [n.get("y") for n in existing_nodes.values() if isinstance(n.get("y"), (int, float))]
    layout_base_x = (right + _NODE_H_GUTTER) if right is not None else 80.0
    layout_base_y = min(ys) if ys else 80.0
    positions.update(_laid_out([n for n in plan["nodes"] if n["ref"] not in positions], layout_depths,
                               layout_base_x, layout_base_y, shift=False))
    return positions


def _laid_out(nodes: list, depths: dict, left: float, top: float, *, shift: bool = True) -> dict[str, dict]:
    """*nodes* in columns by their depths in the plan (*depths*), from *left*,
    and rows from *top*; with *shift*, the first column is the shallowest of
    them."""
    low = min((depths.get(n["ref"], 0) for n in nodes), default=0) if shift else 0
    rows: dict[int, int] = {}
    out: dict[str, dict] = {}
    for node in nodes:
        depth = depths.get(node["ref"], 0) - low
        row = rows.get(depth, 0)
        rows[depth] = row + 1
        out[node["ref"]] = {"x": float(left + depth * _PLAN_COLUMN_OFFSET), "y": float(top + row * _PLAN_ROW_OFFSET)}
    return out


def _plan_pins(spec: dict, plan: dict, existing_nodes: dict) -> tuple[str, dict]:
    """The shape digest the apply re-checks and, for removals, every victim pinned by its content at
    mint (DEC-049.1) — editing a doomed node between mint and apply makes the apply 409 + stale."""
    remove_nodes = plan.get("removeNodes", [])
    digest = agents_spec_reads._graph_shape_digest(spec)
    pins: dict = {"baseGraphDigest": digest}
    if remove_nodes:
        # DEC-049.1: every victim pinned by its content at mint — editing a
        # doomed node between mint and apply makes the apply 409 + stale.
        pins["removeContentSha256"] = {
            node_id: hashlib.sha256(
                (existing_nodes[node_id].get("content") or "").encode("utf-8")
            ).hexdigest()
            for node_id in remove_nodes
        }
    return digest, pins


def _plan_summary(plan: dict) -> str:
    """The plan card's one-line summary: counts, and removals named (dev/112)."""
    remove_nodes = plan.get("removeNodes", [])
    remove_edges = plan.get("removeEdges", [])
    n_nodes, n_edges = len(plan["nodes"]), len(plan["edges"])
    summary = f"Plan · {count_label(n_nodes, 'node')}, {count_label(n_edges, 'edge')}"
    # The scenarios it saves; one it adds nodes to is on the canvas already.
    saved = [s for s in plan.get("scenarios") or [] if not plan_scenarios.is_addition(s)]
    if saved:
        summary += f", {count_label(len(saved), 'scenario')}"
    if remove_nodes or remove_edges:
        # dev/112: removed connections counted too — the user approved edge
        # removals five times without seeing them named.
        summary += _removal_phrase(len(remove_nodes), len(remove_edges), prefix="removes ")
    return summary


def _plan_review_part(proposal_id: str, plan: dict, existing_nodes: dict, existing_edges: list,
                      pins: dict, summary: str, cascade_edge_ids: list, *, names: dict | None = None,
                      sets: dict | None = None) -> dict:
    """The part the plan's card renders: the preview, the display copy of the plan (edges by
    NAME, dev/67-8), and the removals listed by name (DEC-049.2; edges too, dev/112). An
    existing node is named by *names* (``labels.told_apart`` over the dataflow's nodes), and
    the set a new scenario joins by *sets* (``plan_scenarios.sets_joined``)."""
    names = names or {}
    remove_nodes = plan.get("removeNodes", [])
    remove_edges = plan.get("removeEdges", [])
    n_edges = len(plan["edges"])
    in_scenario = plan_scenarios.scenario_names(plan)
    preview_lines = [
        f"{node['title']} · {node['nodeType']} · {node['intent']}" for node in plan["nodes"]
    ]
    # A node's settings, each in its node's words, on its own line's end: a
    # Data Pool's modes, a Simple View's image column.
    for index, node in enumerate(plan["nodes"]):
        for words in node_settings.describe(node):
            preview_lines[index] += f" · {words}"
    preview_lines += plan_scenarios.preview_lines(plan, existing_nodes, names=names)
    for node_id in remove_nodes:
        victim = existing_nodes[node_id]
        label = names.get(node_id) or node_label(victim, templates={}) or node_id
        # A pinned victim is a dashboard tile, which its removal takes off the dashboard.
        tile = " · a dashboard tile, which leaves the dashboard" if dashboards.is_pinned(victim) else ""
        preview_lines.append(f"− Remove: {label} · {victim.get('type') or 'untyped'}{tile}")
    part = content.make_proposal_part(
        proposal_id=proposal_id,
        tool="dataflow.plan.write",
        summary=summary,
        preview="\n".join(preview_lines),
        pins=pins,
    )
    # The display copy for the plan's card (bounded upstream by the grammar).
    part["plan"] = {
        "goal": plan["goal"],
        **({"templateId": plan["templateId"]} if plan.get("templateId") else {}),
        "nodes": [
            {
                "ref": n["ref"], "nodeType": n["nodeType"], "title": n["title"],
                "intent": n["intent"],
                **({"expects": n["expects"]} if n.get("expects") else {}),
                # #662: its widgets, its scenario, and the node a copy copies.
                **plan_scenarios.node_display(n, in_scenario),
            }
            for n in plan["nodes"]
        ],
        "edgeCount": n_edges,
        # dev/67-8: the plan's card lists edges BY NAME, labels from
        # plan titles (refs) or spec goals (existing ids), index-stable.
        "edges": [
            {
                "from": e["from"],
                "to": e["to"],
                **({"toHandle": e["toHandle"]} if e.get("toHandle") else {}),
                **({"kind": e["kind"]} if e.get("kind") else {}),  # dev/112
                # The views an interaction edge names at each end, which the card names after their nodes.
                **{field: e[field] for field in ("fromView", "toView") if e.get(field)},
                "fromLabel": _plan_endpoint_label(e["from"], plan, existing_nodes, names=names),
                "toLabel": _plan_endpoint_label(e["to"], plan, existing_nodes, names=names),
            }
            for e in plan["edges"]
        ],
    }
    if plan.get("scenarios"):
        # #662: the scenarios the plan saves, each with its nodes by name.
        part["plan"]["scenarios"] = plan_scenarios.display_scenarios(plan, existing_nodes, names=names, sets=sets)
    if remove_nodes or remove_edges:
        # DEC-049.2: removals listed by NAME, every victim with a
        # content flag; the cascade counted.
        part["plan"]["removals"] = [
            {
                "id": node_id,
                "label": names.get(node_id) or node_label(existing_nodes[node_id], templates={}) or node_id,
                "nodeType": existing_nodes[node_id].get("type"),
                "contentChars": len(existing_nodes[node_id].get("content") or ""),
                # Only on a dashboard tile, which leaves the dashboard.
                **({"pinned": True} if dashboards.is_pinned(existing_nodes[node_id]) else {}),
            }
            for node_id in remove_nodes
        ]
        part["plan"]["removedEdgeCount"] = len(remove_edges)
        part["plan"]["cascadeCount"] = len(cascade_edge_ids)
        # dev/112: removed connections listed by NAME too (DEC-049.2 applied
        # to edges): endpoint labels from the saved spec, kind preserved.
        edges_by_id = {str(e.get("id")): e for e in existing_edges}
        part["plan"]["removedEdges"] = [
            {
                "id": edge_id,
                "fromLabel": _plan_endpoint_label(str(edges_by_id[edge_id].get("source")), plan, existing_nodes,
                                                  names=names),
                "toLabel": _plan_endpoint_label(str(edges_by_id[edge_id].get("target")), plan, existing_nodes,
                                                names=names),
                **(
                    {"kind": "interaction"}
                    if plan_topology.is_interaction_edge(edges_by_id[edge_id])
                    else {}
                ),
            }
            for edge_id in remove_edges
            if edge_id in edges_by_id
        ]
    return part


def _attach_node_agent(
    user_key: str | None, spec: dict, agent_id: str, node_id: str, node_type: object,
    *, templates: dict | None = None,
) -> dict:
    """Attach ONE agent to a node, idempotently, reporting what happened.

    dev/126: the shared body of dev/71's plan-node attachment. Whether the
    agent lives on that node is its manifest's node target
    (``attachments.node_target_matches``, read against the project's roster
    snapshot *templates*). Returns ``{"agentId", "name", "attachmentId" |
    None, "status": "attached" | "existing" | "skipped", "reason"?}``. Never
    raises and never writes the spec: the caller's own single write persists
    it, and a node is never blocked over its agent."""
    coord = agents_spec_reads._installed_project_coord(spec, agent_id)
    manifest = agents_spec_reads._definition(user_key, coord) if coord else None
    name = getattr(manifest, "name", None) or agent_id
    existing = agents_spec_reads._node_attachment_of(spec, agent_id, node_id)
    if existing is not None:
        return {
            "agentId": agent_id,
            "name": name,
            "attachmentId": existing.get("attachmentId"),
            "status": "existing",
        }
    if coord is None:
        return {"agentId": agent_id, "name": name, "attachmentId": None, "status": "skipped",
                "reason": "not installed in this dataflow"}
    if manifest is not None and not attachments.node_target_matches(manifest, node_type, templates):
        return {"agentId": agent_id, "name": name, "attachmentId": None, "status": "skipped",
                "reason": f"does not attach to {attachments.canonical_node_suffix(node_type)} nodes",
                "notItsKind": True}
    try:
        record = attachments.attach(
            spec, coord, {"kind": "node", "targetId": node_id},
            attachment_id=uuid.uuid4().hex, session_id=uuid.uuid4().hex,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not attach %s to node %s: %s", agent_id, node_id, exc)
        return {"agentId": agent_id, "name": name, "attachmentId": None, "status": "skipped",
                "reason": str(exc)[:120]}
    return {"agentId": agent_id, "name": name, "attachmentId": record.get("attachmentId"),
            "status": "attached"}


def _roster_templates(user_key: str, project_id: str) -> dict | None:
    """The project's template roster snapshot, or None when it is unreadable
    (``packages.roster_templates``): what a node target's template flags are
    read against."""
    from utk_curio.backend.app.packages import service as packages_services

    return packages_services.roster_templates(user_key, project_id)


def _plan_node_agents(user_key: str | None, spec: dict, parent=None) -> list[dict]:
    """dev/126: the agents a plan-created node carries, one per capability
    Solve asks for (``content.SOLVE_CAPABILITIES``), in that order: the agent
    that writes the node's content, then the one that finds its datasets.

    Each is the agent *parent*, the agent whose plan it is, delegates that
    capability to among the dataflow's installed agents
    (``delegation.resolve_among``); with no parent, the first installed agent
    that declares it, the account's own before Curio's
    (``builtin.answering_order``). Which of them lives on a given node is its
    manifest's node target, read when it is attached. Returns
    ``{"capability", "agentId", "name", "installed"}`` per capability that
    some agent does; an agent that is not installed is the visible one that
    would do it."""
    installed = set(project_agents.project_agents(spec))
    agents: list[dict] = []
    for capability in content.SOLVE_CAPABILITIES:
        coord, manifest, is_installed = None, None, False
        if parent is not None and user_key:
            found = delegation.resolve_among(user_key, installed, parent, capability)
            coord, manifest, is_installed = found.coord, found.manifest, found.outcome == "ok"
        else:
            coord = agents_spec_reads._installed_coord_declaring(spec, capability, user_key=user_key)
            if coord is not None:
                manifest, is_installed = agents_spec_reads._definition(user_key, coord), True
            else:
                manifest = next((
                    m for m in builtin.list_builtin_manifests()
                    if capability in m.capability_ids and not builtin.is_internal(m.dir_name)
                ), None)
                coord = getattr(manifest, "dir_name", None)
        # An internal agent runs only as a delegate: it is never attached.
        if not coord or builtin.is_internal(coord):
            continue
        agents.append({
            "capability": capability,
            "agentId": coord.split("@", 1)[0],
            "name": getattr(manifest, "name", None) or coord.split("@", 1)[0],
            "installed": is_installed,
        })
    return agents


def _attach_plan_node_agents(
    user_key: str | None, spec: dict, node_id: str, node_type: object,
    *, parent=None, templates: dict | None = None, agents: list[dict] | None = None,
) -> dict:
    """dev/126: every plan-created node gets its agents (``_plan_node_agents``,
    or *agents* when the caller resolved them once for the whole apply): the
    content agent always, the dataset agent when the node's template loads a
    dataset. On BOTH apply paths, idempotently, in the caller's own spec write.

    Returns ``{"attached": [row], "skipped": [row], "byAgent": {agentId: id},
    "byCapability": {capability: id}}`` so the apply can SAY what it attached
    instead of silently dropping it."""
    rows: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for agent in agents if agents is not None else _plan_node_agents(user_key, spec, parent):
        if agent["agentId"] in seen:
            continue  # one agent that does both is attached once
        seen.add(agent["agentId"])
        if agent["installed"]:
            row = _attach_node_agent(
                user_key, spec, agent["agentId"], node_id, node_type, templates=templates,
            )
        else:
            row = {"agentId": agent["agentId"], "name": agent["name"], "attachmentId": None,
                   "status": "skipped", "reason": "not installed in this dataflow"}
        rows.append((agent["capability"], row))
    return {
        "attached": [
            {"nodeId": node_id, **r} for _, r in rows if r["status"] in ("attached", "existing")
        ],
        "skipped": [{"nodeId": node_id, **r} for _, r in rows if r["status"] == "skipped"],
        "byAgent": {
            r["agentId"]: r["attachmentId"] for _, r in rows if r.get("attachmentId")
        },
        "byCapability": {
            capability: r["attachmentId"] for capability, r in rows if r.get("attachmentId")
        },
    }


def _attached_agent_lines(*results: dict) -> list[str]:
    """The applied card's truthful account of the agents an apply attached
    (dev/126): one line naming each agent, as its manifest names it, and how
    many nodes carry it, plus a line for anything that could not be
    attached, with its reason."""
    counts: dict[str, int] = {}
    names: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for result in results:
        for row in result.get("attached") or []:
            counts[row["agentId"]] = counts.get(row["agentId"], 0) + 1
            names.setdefault(row["agentId"], row.get("name") or row["agentId"])
        for row in result.get("skipped") or []:
            skipped.setdefault(row["agentId"], row.get("reason") or "skipped")
            names.setdefault(row["agentId"], row.get("name") or row["agentId"])
    lines: list[str] = []
    if counts:
        lines.append("agents attached: " + " · ".join(
            f"{names[a]} ×{n}" if n > 1 else names[a]
            for a, n in sorted(counts.items())
        ))
    for agent_id, reason in sorted(skipped.items()):
        lines.append(f"no {names[agent_id]}: {reason}")
    return lines


def _plan_checks(spec: dict, attached_results: list, titles: dict, *, templates: dict | None = None) -> list[str]:
    """What a landed plan's card says it checked, in people's words, for its
    Details: the cycle check on *spec*, the dataflow as it is once the plan
    landed, as the Topology verdict reads it (:func:`_topology_clause`),
    then the agents its new nodes got, each with its nodes, by title when
    one, else counted, and those they did not: a
    node of a kind an agent does not attach to by its kind, "none" when the
    agent was named before (board S02-details: ``Checks: no cycles. Node
    Builder on 3 nodes, Dataset Finder on CPL branches; none on the Python
    Computation node, where it does not attach.``), one it was not given for
    another reason by title, with the reason. The card's lines say the same
    to the model (``_plan_landed_lines``)."""
    cycle = _cycle_through(spec, templates=templates)
    on: dict[str, list] = {}
    off: dict[tuple, list] = {}
    for result in attached_results:
        for row in result.get("attached") or []:
            on.setdefault(row.get("name") or row["agentId"], []).append(row.get("nodeId"))
        for row in result.get("skipped") or []:
            why = ", where it does not attach" if row.get("notItsKind") else f": {row.get('reason') or 'skipped'}"
            off.setdefault((row.get("name") or row["agentId"], why), []).append(row.get("nodeId"))

    def where(node_ids: list) -> str:
        if len(node_ids) == 1:
            return titles.get(node_ids[0]) or str(node_ids[0])
        return count_label(len(node_ids), "node")

    nodes = {n.get("id"): n for n in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict)}

    def kinds(node_ids: list) -> str:
        """The nodes *node_ids* by their kind, as the palette names it."""
        named = {node_label({"type": (nodes.get(i) or {}).get("type")}, templates=templates or {}) for i in node_ids}
        if len(named) != 1 or "" in named:
            return count_label(len(node_ids), "node")
        kind = next(iter(named))
        return f"the {kind} node" if len(node_ids) == 1 else f"the {len(node_ids)} {kind} nodes"

    def missed_words(name: str, why: str, node_ids: list) -> str:
        if why != ", where it does not attach":
            return f"no {name} on {where(node_ids)}{why}"
        return f"{'none' if name in on else f'no {name}'} on {kinds(node_ids)}{why}"

    got = ", ".join(f"{name} on {where(ids)}" for name, ids in on.items())
    missed = "; ".join(missed_words(name, why, ids) for (name, why), ids in off.items())
    agents = "; ".join(words for words in (got, missed) if words)
    verdict = f"a cycle through {cycle}" if cycle else "no cycles"
    return [f"Checks: {verdict}." + (f" {agents[0].upper()}{agents[1:]}." if agents else "")]


def _attach_node_builder(spec: dict, node_id: str, *, user_key: str | None = None,
                         node_type: object = None, templates: dict | None = None) -> str | None:
    """dev/71: best-effort attachment of the node's content agent, the
    installed agent that declares ``node.content.generate``. Skips (returning
    None) when none is installed or it cannot live on the node; node creation
    NEVER fails over this. An attachment it already has is returned."""
    coord = agents_spec_reads._installed_coord_declaring(
        spec, "node.content.generate", user_key=user_key,
    )
    if coord is None:
        return None
    row = _attach_node_agent(
        user_key, spec, coord.split("@", 1)[0], node_id, node_type, templates=templates,
    )
    return row.get("attachmentId")


def _plan_endpoint_label(endpoint: str, plan: dict, existing_nodes: dict, *, names: dict | None = None) -> str:
    """A human label for one plan-edge endpoint: the plan node's title, or the
    existing node's name by *names* (``labels.told_apart`` over the dataflow's
    nodes: as its canvas shows it, told apart from one of the same name; the
    id as the last resort). #662: a planned node in a scenario is labelled
    with it too, so a copy and its original read apart."""
    for node in plan.get("nodes", []):
        if node["ref"] == endpoint:
            scenario = plan_scenarios.scenario_names(plan).get(endpoint)
            return node_label(node, templates={}) + (f" ({scenario})" if scenario else "")
    existing = existing_nodes.get(endpoint) or {}
    return (names or {}).get(endpoint) or node_label(existing, templates={}) or str(endpoint)


def _existing_plan_edge(edges: list, plan_edges: list, index: int, source: str, target: str,
                        doomed: frozenset | set = frozenset()) -> dict | None:
    """The dataflow's connection that plan edge *index*, from *source* to
    *target*, already is, or None: one a row drew, or the user. It is one of
    the same two ends, kind and input circle. An edge that names its circle
    (``toHandle``) is on that circle; one that names none is on a circle no
    other plan edge between the same two ends names, so a node fed twice by
    one node (a Spatial Join of a layer with itself) keeps both feeds. An
    interaction edge is on the dots of the views it names (``fromView``,
    ``toView``), each node's own dot where it names none, so two edges between
    the same nodes on two views stay two. An edge the plan removes (*doomed*)
    does not count. A plan that lands creates none for such an edge."""
    plan_edge = plan_edges[index]
    interaction = plan_topology.is_interaction_edge(plan_edge)
    views = (
        run_plan.interaction_view_handle(plan_edge.get("fromView")),
        run_plan.interaction_view_handle(plan_edge.get("toView")),
    )
    named = plan_edge.get("toHandle")
    taken = {
        other.get("toHandle") for i, other in enumerate(plan_edges)
        if i != index and other.get("toHandle")
        and other["from"] == plan_edge["from"] and other["to"] == plan_edge["to"]
        and not plan_topology.is_interaction_edge(other)
    }
    for e in edges:
        if not isinstance(e, dict) or str(e.get("id")) in doomed:
            continue
        if e.get("source") != source or e.get("target") != target:
            continue
        if plan_topology.is_interaction_edge(e) != interaction:
            continue
        if interaction:
            # Each end's interaction handle, a node's own where a saved edge names none.
            ends = tuple(run_plan.interaction_view_handle(run_plan.interaction_handle_view(e.get(side)))
                         for side in ("sourceHandle", "targetHandle"))
            if ends == views:
                return e
            continue
        circle = e.get("targetHandle") or "in"
        if circle == named if named else circle not in taken:
            return e
    return None


def _what_it_draws(plan: dict, existing_edges: list, remove_node_set: set, remove_edge_set: set) -> dict:
    """*plan* without the edges that are connections the dataflow holds and
    the plan keeps (:func:`_existing_plan_edge`), for which it draws nothing."""
    doomed = plan_topology.removal_cascade(existing_edges, remove_node_set, remove_edge_set)
    edges = plan.get("edges", [])
    return {**plan, "edges": [edge for i, edge in enumerate(edges) if _existing_plan_edge(
        existing_edges, edges, i, edge["from"], edge["to"], doomed) is None]}


# A node's box as the canvas draws it when the node sets no size of its own
# (DEFAULT_NODE_WIDTH/HEIGHT, frontend src/constants.ts), and the gutters the
# shipped examples are laid out with (scripts/tidy_example_layout.py). Steps
# smaller than the box put every placed node on top of its neighbour (#499,
# #410).
_NODE_WIDTH = 525
_NODE_HEIGHT = 350
_NODE_H_GUTTER = 120
_NODE_V_GUTTER = 80


def _right_edge(nodes) -> float | None:
    """The rightmost edge of the placed nodes, each at its own width, or None."""
    edges = [
        float(n["x"]) + float(n["width"] if isinstance(n.get("width"), (int, float)) else _NODE_WIDTH)
        for n in nodes
        if isinstance(n, dict) and isinstance(n.get("x"), (int, float))
    ]
    return max(edges) if edges else None


# Plan layout (dev/52): topological columns right of the existing extent.
_PLAN_COLUMN_OFFSET = _NODE_WIDTH + _NODE_H_GUTTER
_PLAN_ROW_OFFSET = _NODE_HEIGHT + _NODE_V_GUTTER


def _plan_depths(nodes: list[dict], edges: list[dict]) -> dict[str, int]:
    """Longest-path depth per plan ref (plans are small DAGs; a cycle — which
    the grammar allows structurally — degrades to BFS-capped depths, never an
    infinite loop), over the plan's data connections: the column each node is
    laid out in, and its place in a build (``simulation._ordered_plan_refs``).
    An interaction link carries a selection, often from a view below back up
    to one above, and runs nothing, as a node's run reads its upstream
    (``run_plan.ancestors``)."""
    refs = [n["ref"] for n in nodes]
    incoming: dict[str, list[str]] = {r: [] for r in refs}
    for e in edges:
        if plan_topology.is_interaction_edge(e):
            continue
        # dev/59: endpoints may name EXISTING nodes — only plan-local wiring
        # contributes to layout depth (existing nodes keep their positions).
        if e["to"] in incoming and e["from"] in incoming:
            incoming[e["to"]].append(e["from"])
    depths: dict[str, int] = {}

    def depth_of(ref: str, seen: frozenset) -> int:
        if ref in depths:
            return depths[ref]
        if ref in seen:
            return 0  # cycle guard
        parents = incoming.get(ref, [])
        d = 0 if not parents else 1 + max(depth_of(p, seen | {ref}) for p in parents)
        depths[ref] = d
        return d

    for r in refs:
        depth_of(r, frozenset())
    return depths


def _remove_plan_victims(spec: dict, nodes: list, edges: list, remove_node_set: set,
                         remove_edges: list) -> tuple[set, list]:
    """Removals first (dev/59): listed edges + the recomputed cascade of edges incident to removed
    nodes, then the victims themselves, in place, so unlisted elements are untouched by construction.
    Answers the removed edge ids and the attachments removed with their nodes, whose transcripts the
    caller deletes once its write lands (``sessions.delete_sessions_of``)."""
    removed_edge_ids = set(remove_edges)
    for e in edges:
        if isinstance(e, dict) and (
            e.get("source") in remove_node_set or e.get("target") in remove_node_set
        ):
            removed_edge_ids.add(str(e.get("id")))
    if removed_edge_ids:
        edges[:] = [e for e in edges if str(e.get("id")) not in removed_edge_ids]
    pruned: list = []
    if remove_node_set:
        nodes[:] = [n for n in nodes if n.get("id") not in remove_node_set]
        # Agent attachments on removed nodes die with them, exactly as manual
        # canvas deletion (dev/32), and so do their transcripts.
        pruned = attachments.prune_orphaned_attachments(spec)
    return removed_edge_ids, pruned


def _planned_nodes(nodes: list, plan: dict, proposal: dict, starters: dict, *,
                   declared: dict | None = None) -> tuple[list[tuple[str, dict]], dict]:
    """The plan's new nodes, each as it is once the plan landed, in plan order with its ref, at
    the mint-time layout (+ review-stage overlays), laid out beside *nodes*, the dataflow its
    removals leave, which it appends them to; nothing is written. A ref a row applied is a node
    of the dataflow already: it is not created again, and its id seeds the edge resolution, as a
    connection already there is not drawn again (``_create_plan_edges``). A ref in *starters*
    holds its template's starter and widgets (``_content_starters``); every other ref its
    template's declared widgets (*declared*, ``_declared_widgets``). Each plan ref's node id."""
    right = _right_edge(nodes)
    ys = [n.get("y") for n in nodes if isinstance(n, dict) and isinstance(n.get("y"), (int, float))]
    base_x = (right + _NODE_H_GUTTER) if right is not None else 80.0
    base_y = min(ys) if ys else 80.0
    depths = _plan_depths(plan.get("nodes", []), plan.get("edges", []))
    rows: dict[int, int] = {}
    # dev/67-5: the mint-time layout + review-stage overlays; the refs rows
    # applied are REAL nodes, skipped here, whose ids seed the edge
    # resolution so mixed per-node/whole-plan flows wire correctly.
    positions = proposal.get("positions") or {}
    edited_goals = proposal.get("editedGoals") or {}
    ref_to_id: dict[str, str] = dict(proposal.get("appliedNodeIds") or {})
    in_dataflow = {n.get("id") for n in nodes if isinstance(n, dict) and n.get("id")}
    planned: list[tuple[str, dict]] = []
    for plan_node in plan.get("nodes", []):
        depth = depths.get(plan_node["ref"], 0)
        row = rows.get(depth, 0)
        rows[depth] = row + 1
        if ref_to_id.get(plan_node["ref"]) in in_dataflow:
            continue
        node_id = str(uuid.uuid4())
        ref_to_id[plan_node["ref"]] = node_id
        pos = positions.get(plan_node["ref"]) or {}
        starter = starters.get(plan_node["ref"])
        created = {
            "id": node_id,
            "type": plan_node["nodeType"],
            "title": plan_node["title"],
            "content": starter["content"] if starter else plan_node.get("content", ""),
            "goal": edited_goals.get(plan_node["ref"]) or planned_goal(plan_node["title"], plan_node["intent"]),
            "x": float(pos.get("x", base_x + depth * _PLAN_COLUMN_OFFSET)),
            "y": float(pos.get("y", base_y + row * _PLAN_ROW_OFFSET)),
        }
        # #662: its widgets, and for a copy its lineage; a copy follows the
        # node it copies in the plan, so that node is already created.
        metadata = plan_scenarios.created_node_metadata(
            plan_node, ref_to_id, nodes, starter, (declared or {}).get(plan_node["ref"]),
        )
        if metadata:
            created["metadata"] = metadata
        nodes.append(created)
        planned.append((plan_node["ref"], created))
    return planned, ref_to_id


def _create_plan_edges(user_key, project_id, proposal_id, spec: dict, proposal: dict, session_id, plan: dict,
                       nodes: list, edges: list, ref_to_id: dict, spec_nodes_by_id: dict) -> list:
    """The plan's edges: endpoints resolve through the ref map ∪ existing ids (dev/59); handles are
    explicit end-to-end (DEC-051): an edge into a node with several inputs gets a deterministic
    free circle; an interaction edge (dev/112) takes no port and no circle. An edge a row applied,
    or one already in the dataflow on its circle (``_existing_plan_edge``), is not drawn again."""
    # dev/67-3 (DEC-051): handles are explicit end-to-end. An edge into a
    # growing node gets a deterministic free circle (a named free toHandle
    # wins, before any edge that names none takes one; an occupied one, which
    # the mint lets through only into a chart that stacks its inputs
    # (_circle_conflicts), or none falls to the lowest free); the bridge
    # passes these through instead of hardcoding "in", which left circles
    # unfilled until a reload healed them.
    from utk_curio.backend.app.packages import service as packages_services

    types_by_id = {
        n.get("id"): _strip_type_version(str(n.get("type") or ""))
        for n in nodes
        if isinstance(n, dict)
    }
    try:
        available = {
            t["id"]: t
            for t in packages_services.available_templates(user_key, project_id)
        }
    except Exception:
        available = {}  # arity metadata unavailable: every edge keeps "in"
    circles_taken: dict[str, set[str]] = {}
    for e in edges:
        if not isinstance(e, dict):
            continue
        if str(e.get("type") or "") != "Interaction" and _takes_circles(available.get(types_by_id.get(e.get("target")))):
            circles_taken.setdefault(e.get("target"), set()).add(e.get("targetHandle") or "in")
    created_edges: list[dict] = []
    # A connection a row applied, or one the dataflow held before this apply
    # (a row drew it, or the user did), is not drawn again: no node is fed
    # twice by one plan edge. What this apply draws never stands in for
    # another plan edge, so a node fed twice by one node keeps both feeds.
    edge_states = proposal.get("edgeStates") or {}
    before = list(edges)
    plan_edges = plan.get("edges", [])
    drawn = []
    for index, plan_edge in enumerate(plan_edges):
        # dev/59: endpoints resolve through the ref map ∪ existing ids.
        source = ref_to_id.get(plan_edge["from"], plan_edge["from"])
        target = ref_to_id.get(plan_edge["to"], plan_edge["to"])
        if edge_states.get(str(index)) == "applied" or _existing_plan_edge(
            before, plan_edges, index, source, target,
        ) is not None:
            continue
        drawn.append((index, plan_edge, source, target))
    # The circles the edges name first, each while it is free, so an edge
    # that names none never takes a circle a later edge names; the others
    # take the first free ones.
    named: dict[int, str] = {}
    for index, plan_edge, _source, target in drawn:
        wanted = plan_edge.get("toHandle")
        if plan_topology.is_interaction_edge(plan_edge) or not _takes_circles(available.get(types_by_id.get(target))):
            continue
        taken = circles_taken.setdefault(target, set())
        if isinstance(wanted, str) and _CIRCLE_HANDLE_RE.match(wanted) and wanted not in taken:
            named[index] = wanted
            taken.add(wanted)
    for index, plan_edge, source, target in drawn:
        if plan_topology.is_interaction_edge(plan_edge):
            # dev/112: the Trill's feedback edge, interaction handles both
            # ends, type Interaction (what loadTrill/TrillGenerator
            # round-trip), on the dots of the views it names; no input port,
            # no input circle.
            edge = _interaction_spec_edge(source, target, plan_edge.get("fromView"), plan_edge.get("toView"))
            edges.append(edge)
            created_edges.append(edge)
            continue
        target_handle = plan_edge.get("toHandle") or "in"
        if _takes_circles(available.get(types_by_id.get(target))):
            # Each edge into a growing or several-port node takes a circle of its own.
            target_handle = named.get(index)
            if target_handle is None:
                taken = circles_taken.setdefault(target, set())
                target_handle = _free_circle(taken, None)
                taken.add(target_handle)
        edge = {
            "id": str(uuid.uuid4()),
            "source": source,
            "target": target,
            "sourceHandle": "out",
            "targetHandle": target_handle,
        }
        edges.append(edge)
        created_edges.append(edge)
    return created_edges


def _plan_apply_session(spec: dict, attachment_id: str, proposal_id: str, created_nodes: list,
                        remove_node_set: set, ref_to_id: dict, starters: dict) -> tuple[dict | None, dict]:
    """The builder session (DR-2, merged per dev/59): removed victims leave nodeRuns; surviving prior
    entries persist; new pending nodes join; every ref's ledger row completes (dev/67-5), approved
    for a ref in *starters*."""
    # The builder session (DR-2, merged per dev/59): removed victims leave
    # nodeRuns; surviving prior entries persist; new pending nodes join.
    record = attachments.get_attachment(spec, attachment_id)
    prior_runs = (
        (record.get("builderSession") or {}).get("nodeRuns") or {} if record else {}
    )
    node_runs = {
        node_id: status
        for node_id, status in prior_runs.items()
        if node_id not in remove_node_set
    }
    node_runs.update({n["id"]: "pending" for n in created_nodes if _awaits_solve(n)})
    unresolved = any(s in ("pending", "failed") for s in node_runs.values())
    if record is not None:
        record["builderSession"] = {
            "phase": "applied" if unresolved else "ready",
            "appliedPlanId": proposal_id,
            "nodeRuns": node_runs,
            # dev/67-5: the whole-plan apply completes every ref's ledger row.
            "nodeStates": {ref: _created_state(ref, starters) for ref in ref_to_id},
            "nodeIds": dict(ref_to_id),
        }
    return record, node_runs


def _sets_joined_said(spec: dict, created_scenarios: list, created_nodes: list) -> str:
    """What a landed plan says of each scenario it saved that joined a set
    already in the dataflow, one whose other scenarios were there before it,
    on *spec*, the dataflow as it is once the plan landed: the set, and,
    while the scenario feeds the set's outcomes there by the rule that chose
    the set (``plan_scenarios.feeding_their_sets``), that the plan's new
    nodes in it hold no code yet, so the set's outcomes show nothing of it
    until Solve writes them; else that it feeds none of them now, as after
    someone removed the node a connection of the plan fed just before the
    plan's last write. A scenario someone removed since is not named."""
    flow = spec.get("dataflow") or {}
    made = {s.get("id") for s in created_scenarios}
    # Each scenario's set, by its id, and the sets of those the plan did not save.
    here = {s.get("id"): s.get("set") for s in flow.get("scenarios") or [] if isinstance(s, dict)}
    older = {in_set for scenario_id, in_set in here.items() if scenario_id not in made}
    sets = {x.get("id"): x.get("name") for x in flow.get("scenarioSets") or [] if isinstance(x, dict)}
    empty = {n.get("id") for n in created_nodes if not str(n.get("content") or "").strip()}
    feeding = plan_scenarios.feeding_their_sets(flow, made) if created_scenarios else set()
    said = ""
    for scenario in created_scenarios:
        if scenario.get("id") not in here or scenario.get("set") not in older:
            continue
        name, joined = repr(scenario["name"]), repr(sets.get(scenario.get("set"), scenario.get("set")))
        bare = sum(1 for m in scenario.get("nodes") or [] if m in empty)
        if scenario.get("id") not in feeding:
            said += " " + agent_text.message("change.plan-set-joined-unfed", name=name, set=joined)
        elif bare > 1:
            said += " " + agent_text.message("change.plan-set-joined-new-nodes", name=name, set=joined, count=bare)
        elif bare:
            said += " " + agent_text.message("change.plan-set-joined-new-node", name=name, set=joined)
        else:
            said += " " + agent_text.message("change.plan-set-joined", name=name, set=joined)
    return said


def _widgets_said(created_nodes: list) -> str:
    """What the plan's new nodes hold of widgets, for the model: each that
    holds some, by its title, with its widgets' names and labels, and that
    no other holds one, or that none holds one. A widget a node's intent
    names but the plan does not declare is none of them, so the model's
    answer cannot claim it."""
    if not created_nodes:
        return ""
    held = []
    for node in created_nodes:
        widgets = [w for w in (node.get("metadata") or {}).get("widgets") or []
                   if isinstance(w, dict) and w.get("name")]
        if widgets:
            name = str(node.get("title") or node.get("id"))
            held.append(f"{name!r}: " + ", ".join(
                f"{w['name']} ({w['label']})" if w.get("label") else str(w["name"]) for w in widgets))
    if not held:
        return " " + agent_text.message("change.plan-no-widgets")
    return " " + agent_text.message("change.plan-widgets", widgets="; ".join(held))


def _plan_landed_lines(spec: dict, created_nodes: list, created_edges: list, remove_node_set: set,
                       removed_edge_ids: set, node_runs: dict, attached_results: list,
                       created_scenarios: list = (), joined_scenarios: list = (), *,
                       templates: dict | None = None, took: list = (), fed: str = "") -> tuple[str, list[str]]:
    """What a landed plan did, for the model and for its card, on *spec*, the
    dataflow as it is once the plan landed: truthful for connections
    (dev/112), the topology verdict the agent needs to confirm a fix instead
    of asserting one, the scenarios it saved (#662), each set on the canvas
    one of them joined (:func:`_sets_joined_said`), those on the canvas it
    put new nodes in, the nodes on the canvas it took into a box (*took*:
    the nodes, named, and the scenario's name), and, for the model alone,
    *fed*, what each scenario it saved or put nodes in feeds, and each other
    one that feeds other nodes than before the plan
    (``plan_scenarios.fed_said``), and the widgets its new nodes hold
    (:func:`_widgets_said`)."""
    removed_summary = _removal_phrase(len(remove_node_set), len(removed_edge_ids))
    topology = _topology_clause(spec, templates=templates)
    scenario_summary = (
        f" It saved {count_label(len(created_scenarios), 'scenario')}: "
        + ", ".join(s["name"] for s in created_scenarios) + "."
        if created_scenarios else ""
    )
    scenario_summary += _sets_joined_said(spec, created_scenarios, created_nodes)
    if joined_scenarios:
        scenario_summary += (" It put nodes in " + ", ".join(repr(s["name"]) for s in joined_scenarios)
                             + ", on the canvas already.")
    for nodes, scenario in took:
        scenario_summary += " " + agent_text.message("change.plan-took", nodes=nodes, scenario=repr(scenario))
    text = (
        f"the plan added {count_label(len(created_nodes), 'node')} and "
        f"{count_label(len(created_edges), 'connection')}{removed_summary}.{scenario_summary}"
        f"{' ' + fed if fed else ''}{_widgets_said(created_nodes)} {topology}"
    )
    lines = [
        f"+{count_label(len(created_nodes), 'node')} · +{count_label(len(created_edges), 'connection')}"
        + (f" · +{count_label(len(created_scenarios), 'scenario')}" if created_scenarios else "")
        + (f" · −{count_label(len(remove_node_set), 'node')}" if remove_node_set else "")
        + (f" · −{count_label(len(removed_edge_ids), 'connection')}" if removed_edge_ids else ""),
        f"{sum(1 for s in node_runs.values() if s == 'pending')} pending for Build & validate or Solve",
        *_attached_agent_lines(*attached_results),
        topology,
    ]
    return text, lines

