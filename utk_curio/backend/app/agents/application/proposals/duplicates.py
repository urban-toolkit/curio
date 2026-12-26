"""``scenario.duplicate``: the In project card's Duplicate scenario, run by an agent (#662).

The Dataflow Builder copies a scenario of the dataflow as the canvas does. Its
nodes are copied with their code, widgets and settings by Duplicate
selection's twin (``scenario_catalog.domain.duplicate``): every connection
between them is copied, and every one entering them from outside is wired into
the copy too. The copy goes below them and becomes a scenario of the same set,
with the same shared context and no outcomes, by Duplicate scenario's own rule
(``scenario_catalog.domain.duplicate_scenario``, the twin of
``duplicateScenario.ts``). The call may set the copies' widget values, each
judged as ``node.settings.write`` judges a value.

The copy lands at once, as the agent's change (``changes.land``), and answers
the new scenario's id and each copy's and each copied connection's id by its
original's, so a plan can change the copy without reading its code, and what
the copy feeds, as a plan's result says what a scenario feeds
(``plan_scenarios.fed_said``): no node, since no connection leaves it. Its Undo
takes the copies, their connections and the scenario away, while each copy
still holds the code it was given and the scenario holds no other node.
"""

from __future__ import annotations

import functools
import json
import uuid

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.proposals import plan_scenarios
from utk_curio.backend.app.agents.domain import agent_text, widget_grammar
from utk_curio.backend.app.agents.domain.counts import count_label
from utk_curio.backend.app.agents.domain.plan_scenarios import NAME_MAX_CHARS
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.collaboration import agent_peers
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.scenario_catalog.domain.duplicate import duplicate_selection
from utk_curio.backend.app.scenario_catalog.domain.duplicate_scenario import (
    duplicate_offset,
    placed_nodes,
    scenario_copy,
)

TOOL = "scenario.duplicate"
#: What the call takes.
PARAMS = ("scenario", "name", "values")
#: The key a copied connection carries its original's id under while it is
#: copied, taken off the copy.
_ORIGINAL = "__original"


def find(scenarios: list, wanted: object) -> tuple[dict | None, str | None]:
    """The scenario of *scenarios* that *wanted* names, by its id, else by its
    name, as a plan's addition finds one (``plan_scenarios.find_scenario``);
    or why none is."""
    if not isinstance(wanted, str) or not wanted.strip():
        return None, agent_text.message("scenario-duplicate.scenario-missing",
                                        scenarios=plan_scenarios.listed(scenarios))
    wanted = wanted.strip()
    found, alike = plan_scenarios.find_scenario(scenarios, wanted)
    if found is not None:
        return found, None
    if alike:
        return None, agent_text.message("scenario-duplicate.name-ambiguous", scenario=repr(wanted),
                                        scenarios=plan_scenarios.listed(alike))
    return None, agent_text.message("scenario-duplicate.unknown", scenario=repr(wanted),
                                    scenarios=plan_scenarios.listed(scenarios))


def _values(user_key: str, project_id: str, raw: object, scenario: dict, members: list,
            nodes: dict, spec: dict) -> tuple[dict, dict, list[str], list[str]]:
    """The copies' widget values, by original node id, each judged by its
    widget's rule as ``node.settings.write`` judges it; the widgets their
    templates declare that a node holds none of yet, which its copy takes
    first; the card's line of each value; and the problems. An empty map
    sets no value, as a call without one does, and as a plan's duplicate
    reads one."""
    if raw is None or raw == {}:
        return {}, {}, [], []
    if not isinstance(raw, dict):
        return {}, {}, [], [agent_text.message("scenario-duplicate.values-not-map")]
    values: dict = {}
    adds: dict = {}
    lines: list[str] = []
    problems: list[str] = []
    for node_id, chosen in raw.items():
        where = f"params.values.{node_id}"
        if node_id not in members:
            problems.append(agent_text.message(
                "scenario-duplicate.values-not-a-member", where=where, node_id=repr(node_id),
                name=repr(scenario["name"]), members=", ".join(members),
            ))
            continue
        node = nodes[node_id]
        _entry, label, held, widgets = agents_mint._settable_widgets(user_key, project_id, node)
        parsed, found = widget_grammar.parse_values(
            chosen, widgets, where, label, functools.partial(agents_mint._feeds, user_key, project_id, spec, node))
        problems += found
        if found or not parsed:
            continue
        values[node_id] = parsed
        held_names = {widget["name"] for widget in held}
        added = [widget for widget in widgets if widget["name"] not in held_names and widget["name"] in parsed]
        if added:
            adds[node_id] = added
        by_name = {widget["name"]: widget for widget in widgets}
        lines += [f"{label}: {widget_grammar.describe_value(by_name[name], value)}" for name, value in parsed.items()]
    return values, adds, lines, problems


def mint(user_key: str, project_id: str, loop_ctx: dict, req: dict):
    """``scenario.duplicate``'s checks: a scenario of the dataflow with nodes
    on the canvas, a name no scenario has, values each copy's widget takes;
    then the copy lands as the agent's change (:func:`land`)."""
    params = req.get("params") or {}
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "scenario-duplicate.unknown-params", unknown=", ".join(unknown), keys=", ".join(PARAMS),
        ))
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        return "refused", agent_text.message("mint.no-saved-spec"), None
    scenarios = plan_scenarios.existing_scenarios(spec)
    scenario, problem = find(scenarios, params.get("scenario"))
    if scenario is None:
        return agents_tool_rounds._refuse_params(problem)
    nodes = {n.get("id"): n for n in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict)}
    members = [m for m in scenario["nodes"] if m in nodes]
    if not members:
        return agents_tool_rounds._refuse_params(agent_text.message(
            "scenario-duplicate.no-nodes", name=repr(scenario["name"]),
        ))
    name = params.get("name")
    if name is not None:
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > NAME_MAX_CHARS:
            return agents_tool_rounds._refuse_params(agent_text.message(
                "scenario-duplicate.name-invalid", name_max=NAME_MAX_CHARS,
            ))
        name = name.strip()
        held = plan_scenarios.name_taken(name, scenarios)
        if held is not None:
            return agents_tool_rounds._refuse_params(agent_text.message(
                "scenario-duplicate.name-taken", name=repr(name), held=repr(held),
            ))
    values, adds, lines, problems = _values(user_key, project_id, params.get("values"), scenario, members, nodes, spec)
    if problems:
        return agents_tool_rounds._refuse_params("; ".join(problems))
    summary = f"Duplicated the scenario {scenario['name']}"
    landing = {"tool": TOOL, "scenarioId": scenario["id"], "scenarioName": scenario["name"], "members": members,
               "summary": summary, "valueLines": lines}
    if name:
        landing["name"] = name
    if values:
        landing["values"] = values
    if adds:
        landing["addsWidgets"] = adds
    part = {"tool": TOOL, "summary": summary}
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)


def _copy(spec: dict, proposal: dict) -> dict | None:
    """Copy the scenario *proposal* names into *spec*, by the canvas's rules:
    the copies, the connections, the scenario and the values. What it made,
    or None when the scenario, or a node of it, is gone."""
    flow = spec.setdefault("dataflow", {})
    nodes = flow.setdefault("nodes", [])
    edges = flow.setdefault("edges", [])
    scenarios = plan_scenarios.existing_scenarios(spec)
    scenario = next((s for s in scenarios if s["id"] == proposal["scenarioId"]), None)
    if scenario is None or not scenario["nodes"]:
        return None
    members = scenario["nodes"]
    placed = placed_nodes(nodes)
    offset = duplicate_offset([p for p in placed if p["id"] in set(members)])
    tagged = [{**e, _ORIGINAL: e.get("id")} for e in edges if isinstance(e, dict)]
    made = duplicate_selection(nodes, tagged, members, new_id=lambda: str(uuid.uuid4()), offset=offset)
    edge_ids = {}
    for edge in made["edges"]:
        edge_ids[str(edge.pop(_ORIGINAL))] = edge["id"]
    for original, copy_id in made["ids"].items():
        values = (proposal.get("values") or {}).get(original)
        if values:
            twin = next(n for n in made["nodes"] if n["id"] == copy_id)
            agents_changes.hold_declared_widgets(twin, (proposal.get("addsWidgets") or {}).get(original))
            agents_changes.write_settings(twin, {"widgets": values})
    twin = scenario_copy(scenarios, scenario, scenario_id=str(uuid.uuid4()), ids=made["ids"], placed=placed,
                         name=proposal.get("name"))
    nodes.extend(made["nodes"])
    edges.extend(made["edges"])
    flow["scenarios"] = [*scenarios, twin]
    return {"scenario": scenario, "twin": twin, "nodes": made["nodes"], "edges": made["edges"],
            "ids": made["ids"], "edgeIds": edge_ids}


def land(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict, *, peer=None):
    """``scenario.duplicate``, landed: the copy made on the dataflow as it is
    then, in one write, as the agent's action (``in_the_room.act``), the
    agent of the attachment its change is by. Refused when the scenario, or
    a node of it, went since the mint read it."""
    attachment_id = loop_ctx.get("attachment_id")
    done: dict = {}

    def write():
        fresh = dataflow_docs.live(user_key, project_id)
        made = _copy(fresh, proposal) if fresh is not None else None
        if made is None:
            return None
        twin = made["twin"]
        change = agents_changes.new_change(
            TOOL, f"Duplicated the scenario {made['scenario']['name']} as {twin['name']}",
            scenarioId=twin["id"], original=made["scenario"]["id"],
            created=[{"id": n["id"], "type": n.get("type"), "content": n.get("content") or ""} for n in made["nodes"]],
            edgeIds=[e["id"] for e in made["edges"]],
        )
        agents_changes.keep(fresh, attachment_id, change)

        def dropped(edge_ids: tuple) -> None:
            # An end went after the read: those connections did not land.
            made["edges"] = [e for e in made["edges"] if e["id"] not in edge_ids]
            made["edgeIds"] = {o: c for o, c in made["edgeIds"].items() if c not in edge_ids}
            change["edgeIds"] = [e["id"] for e in made["edges"]]
            agents_changes.keep(fresh, attachment_id, change)

        dataflow_docs.write(user_key, project_id, fresh, agents_changes.actor(user_key, fresh, loop_ctx, "apply"),
                            on_dropped=dropped)
        # The scenario as the write left it, in its set with its context, and
        # the dataflow it is in, which says what it feeds.
        made["twin"] = next((s for s in (fresh.get("dataflow") or {}).get("scenarios") or []
                             if isinstance(s, dict) and s.get("id") == twin["id"]), twin)
        done.update(made, change=change, flow=fresh.get("dataflow") or {})
        return True

    # The scenario's nodes the mint read must all still be there.
    acted = agents_room.act(peer, agent_peers.Action(
        what=f"{TOOL} {proposal['scenarioId']}", write=write, targets=tuple(proposal.get("members") or ()),
    ), user_key=user_key, project_id=project_id)
    if not acted.landed or not done:
        return "refused", agent_text.message("change.scenario-gone", name=repr(proposal["scenarioName"])), None
    change, twin = done["change"], done["twin"]
    if peer is not None:
        peer.note([("added", "node", n["id"]) for n in done["nodes"]]
                  + [("added", "connection", e["id"]) for e in done["edges"]]
                  + [("added", "scenario", twin["id"])])
    agents_changes.landed(loop_ctx, change, {
        "kind": "graph-created", "planId": f"scenario:{change['changeId']}",
        "nodes": [dict(n) for n in done["nodes"]], "edges": [dict(e) for e in done["edges"]],
        "scenarios": [dict(twin)],
    })
    lines = [
        f"{twin['name']} · a copy of {done['scenario']['name']}",
        f"{count_label(len(done['nodes']), 'node')} · {count_label(len(done['edges']), 'connection')}",
        *(proposal.get("valueLines") or []),
    ]
    # What the copy feeds, said as a plan's result says it, so the model's
    # answer cannot claim a connection out of it.
    feeds = plan_scenarios.fed_said(done["flow"], [twin["id"]],
                                    templates=lambda: node_names.template_labels(user_key, project_id))
    text = agent_text.message(
        "change.scenario-duplicated", original=repr(done["scenario"]["name"]), name=repr(twin["name"]),
        scenario_id=twin["id"], nodes=json.dumps(done["ids"]), edges=json.dumps(done["edgeIds"]), feeds=feeds,
    )
    return agents_changes.LANDED, text, agents_changes.card(part, change, lines)


def undo(user_key: str, project_id: str, attachment_id: str, change: dict, by: dict, label: str) -> list[dict]:
    """Take the copy away, as a person's change: its nodes, every connection
    to them and its scenario. Refused, with nothing changed, when a copy holds
    other code than it was given or the scenario holds another node, naming
    who changed it."""
    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    dataflow = spec.setdefault("dataflow", {})
    nodes = {n.get("id"): n for n in dataflow.get("nodes") or [] if isinstance(n, dict)}
    created = {c["id"]: c for c in change.get("created") or []}
    gone = []
    for node_id, made in created.items():
        node = nodes.get(node_id)
        if node is None:
            continue
        if node.get("type") != made.get("type") or (node.get("content") or "") != (made.get("content") or ""):
            raise agents_changes._refused(agents_changes._last_by(user_key, project_id, node_id))
        gone.append(node_id)
    scenarios = [s for s in dataflow.get("scenarios") or [] if isinstance(s, dict)]
    held = next((s for s in scenarios if s.get("id") == change.get("scenarioId")), None)
    if held is not None:
        others = [n for n in held.get("nodes") or [] if n in nodes and n not in created]
        if others:
            raise agents_changes._refused(agents_changes._last_by(user_key, project_id, others[0]), "scenario")
    if not gone and held is None:
        raise AgentServiceError("the scenario this change added is not on the canvas any more; nothing was undone.", 409)
    edges = [e for e in dataflow.get("edges") or [] if isinstance(e, dict)]
    removed_edges = [str(e.get("id")) for e in edges if e.get("source") in gone or e.get("target") in gone]
    dataflow["edges"] = [e for e in edges if str(e.get("id")) not in removed_edges]
    dataflow["nodes"] = [n for n in dataflow.get("nodes") or [] if not (isinstance(n, dict) and n.get("id") in gone)]
    if held is not None:
        dataflow["scenarios"] = [s for s in scenarios if s is not held]
    pruned = attachments.prune_orphaned_attachments(spec)
    dataflow_docs.write(user_key, project_id, spec, agents_spec_reads._person(user_key, "undo"),
                        point={"kind": history.GRAPH, "what": label, "by": by})
    sessions.delete_sessions_of(user_key, project_id, pruned)
    return [{"kind": "plan-removals", "planId": f"undo:{change['changeId']}", "removedNodeIds": gone,
             "removedEdgeIds": removed_edges, "removedScenarioIds": [held["id"]] if held is not None else []}]
