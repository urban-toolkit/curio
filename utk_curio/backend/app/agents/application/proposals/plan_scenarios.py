"""The widgets and scenarios of a Dataflow Builder plan (#662), from mint to apply.

The grammar (``domain/widget_grammar.py``, ``domain/plan_scenarios.py``) checks
what a plan says on its own and expands its duplicates into copies. This is
what needs the saved dataflow:

* at mint: a node holds the widgets its code or spec places, or, with
  neither (a Simple View), only those its template declares, which its body
  reads; each widget its template declares is judged as the node will hold it,
  keeping the template's type, choices and bounds
  (``widget_grammar.template_problems``); a duplicate's values are judged
  against the widgets the node it copies will hold, its template's among
  them; an existing node a selection names is in the dataflow and in no other
  scenario; an addition names a scenario of the dataflow, by its id or its
  name (:func:`resolve`); a new scenario
  takes a name that reads as none of the dataflow's, case and runs of spaces
  aside (:func:`name_taken`), since scenario chips color and order scenarios
  by name; each scenario takes its color, as a scenario made on the canvas
  does;
* on the plan's card: each scenario with its nodes by name, and each node in
  one labelled with it, so a copy and its original read apart;
* at apply: a created node carries its widgets, its settings (a Data Pool's
  modes, a Simple View's image column, ``node_settings``), and, for a copy,
  where it came from
  (``metadata.copiedFrom``); a scenario is saved once all its nodes exist,
  by the whole-plan apply and the per-node one alike, and checked against the
  dataflow's scenarios, their nodes and their names, again then, since the
  plan's shape digest covers ids only; an addition's nodes join its scenario
  then, while it is still there.
"""
from __future__ import annotations

import copy
import uuid
from typing import Callable

from utk_curio.backend.app.agents.domain import labels, node_settings, plan_topology, widget_grammar
from utk_curio.backend.app.execution.code_references import widget_with_default
from utk_curio.backend.app.projects.scenario_sets import infer_context_outcomes, kept_context_outcomes
from utk_curio.backend.app.projects.scenarios import (
    next_scenario_color,
    normalize_scenarios,
    normalize_spec_scenarios,
)
from utk_curio.backend.app.scenario_catalog.domain.duplicate import lineage_of
from utk_curio.backend.app.agents.domain import agent_text


def existing_scenarios(spec: dict) -> list[dict]:
    """The dataflow's scenarios, as a save keeps them."""
    dataflow = spec.get("dataflow") or {}
    node_ids = [n.get("id") for n in dataflow.get("nodes") or [] if isinstance(n, dict)]
    return normalize_scenarios(dataflow.get("scenarios"), node_ids)


def find_scenario(scenarios: list, wanted: str) -> tuple[dict | None, list[dict]]:
    """The scenario of *scenarios* that *wanted* names: by its id, else by its
    name as the agents read one, case and runs of spaces aside
    (``labels.scenario_key``); and, when no one scenario has that name, every
    scenario that has it. ``scenario.duplicate`` and a plan's addition find
    the scenario they name by it."""
    by_id = next((s for s in scenarios if s["id"] == wanted), None)
    if by_id is not None:
        return by_id, []
    named = [s for s in scenarios if labels.scenario_key(s["name"]) == labels.scenario_key(wanted)]
    return (named[0], []) if len(named) == 1 else (None, named)


def listed(scenarios: list) -> str:
    """*scenarios*, each by its name and its id, as a refusal names them."""
    return ", ".join(f"{s['name']!r} ({s['id']})" for s in scenarios) or "none"


def is_addition(entry: dict) -> bool:
    """Whether the plan's scenario entry *entry* puts the plan's nodes in a
    scenario already in the dataflow (``domain/plan_scenarios.py``)."""
    return bool(entry.get("scenario"))


def resolve(plan: dict, scenarios: list) -> list[str]:
    """Find the scenario each of the plan's additions names among the
    dataflow's *scenarios*, and write it into the entry: ``scenario`` its id,
    with its ``name`` and ``color``, as the plan's card and its checks read a
    scenario. The errors: an addition that names no scenario of the dataflow,
    or one an earlier addition names."""
    errors: list[str] = []
    found_ids: set = set()
    for index, entry in enumerate(plan.get("scenarios") or []):
        if not is_addition(entry):
            continue
        target, alike = find_scenario(scenarios, entry["scenario"])
        if target is None:
            errors.append(agent_text.message(
                "plan.scenario-unknown", index=index, scenario=repr(entry["scenario"]),
                scenarios=listed(alike or scenarios),
            ))
            continue
        if target["id"] in found_ids:
            errors.append(agent_text.message(
                "plan.scenario-added-twice", index=index, scenario=repr(entry["scenario"]), name=repr(target["name"]),
            ))
            continue
        found_ids.add(target["id"])
        entry.update(scenario=target["id"], name=target["name"], color=target["color"])
    return errors


def mint_errors(plan: dict, available: dict, existing_nodes: dict, scenarios: list, *,
                starters: dict | None = None, declared: dict | None = None,
                reading: list | None = None) -> list[str]:
    """What the saved dataflow refuses in the plan's widgets and scenarios.
    *starters* and *declared* are the refs' templates' starters and declared
    widgets (``plans._content_starters``, ``plans._declared_widgets``), which
    a node of each starts with (:func:`created_node_metadata`). *reading* is
    *scenarios* with their shared context and outcomes as the plan's
    removals' write keeps them (:func:`scenarios_the_removals_leave`), of
    which no box the plan draws takes a node; *scenarios* when not given."""
    errors: list[str] = []

    def template_of(ref: str) -> list:
        return _template_widgets((starters or {}).get(ref), (declared or {}).get(ref))

    for index, node in enumerate(plan["nodes"]):
        if not node.get("widgets"):
            continue
        entry = available.get(node["nodeType"]) or {}
        label = entry.get('label') or node['nodeType']
        if entry.get("contentKind") not in widget_grammar.PLACES_WIDGETS:
            # A node with neither code nor a spec holds only the widgets its
            # template declares, which its body reads (a Simple View's Time column).
            declared_here = template_of(node["ref"])
            others = widget_grammar.undeclared(node["widgets"], declared_here)
            if not declared_here:
                errors.append(agent_text.message("plan.widgets-not-placeable", ref=repr(node['ref']), label=label))
                continue
            if others:
                errors.append(agent_text.message(
                    "plan.widgets-not-declared", ref=repr(node['ref']), label=label,
                    widgets=", ".join(w["name"] for w in declared_here), others=", ".join(others),
                ))
                continue
        elif not entry.get("hasWidgets") and widget_grammar.undeclared(node["widgets"], template_of(node["ref"])):
            # A node whose code could place a widget but whose template holds
            # none, a Map Editor's, has no Widgets tab: no one could set it.
            errors.append(agent_text.message("plan.widgets-not-held", ref=repr(node['ref']), label=label))
            continue
        if not node.get("copyOf"):
            # A copy holds its original's widgets, judged here once, and the
            # values its duplicate sets, judged below.
            errors.extend(widget_grammar.template_problems(
                node["widgets"], template_of(node["ref"]), f"nodes[{index}].widgets",
            ))
    errors.extend(_duplicate_value_errors(plan, template_of))
    owner = {member: s["name"] for s in scenarios for member in s["nodes"]}
    refs = {n["ref"] for n in plan["nodes"]}
    for index, scenario in enumerate(plan.get("scenarios") or []):
        # An addition's name is its scenario's, on the canvas; its nodes are the plan's own.
        held = None if is_addition(scenario) else name_taken(scenario["name"], scenarios)
        if held is not None:
            errors.append(agent_text.message(
                "plan.scenario-name-taken", index=index, name=repr(scenario['name']), held=repr(held),
            ))
        for member in scenario["nodes"]:
            if member in refs:
                continue
            if member not in existing_nodes:
                errors.append(agent_text.message(
                    "plan.scenario-member-unknown", index=index, name=repr(scenario['name']), member=repr(member),
                ))
            elif member in owner:
                errors.append(agent_text.message(
                    "plan.scenario-member-taken", index=index, name=repr(scenario['name']), member=repr(member),
                    owner=repr(owner[member]),
                ))
            else:
                # A node another scenario lists in its shared context or
                # outcomes, once the plan's removals are written, stays
                # outside every box, a selection's or an addition's.
                readers = [repr(s["name"]) for s in (scenarios if reading is None else reading)
                           if s["id"] != scenario.get("scenario")
                           and member in [*(s.get("context") or []), *(s.get("outcomes") or [])]]
                if readers:
                    errors.append(agent_text.message(
                        "plan.scenario-member-shared", index=index, name=repr(scenario['name']),
                        member=repr(member), scenarios=_and(readers),
                    ))
    return errors


def _and(items: list[str]) -> str:
    """*items* as a sentence lists them: ``a``, ``a and b``, ``a, b and c``."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _set_records(dataflow: dict) -> list[dict]:
    """The dataflow's scenario sets, ``{id, name}`` each, in its order."""
    return [{"id": x["id"], "name": x["name"]} for x in dataflow.get("scenarioSets") or []
            if isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("name"), str)]


def _sets_fed(planned: list, members_of, node_ids: list, edges: list, scenarios: list,
              sets: list[dict]) -> tuple[dict, dict]:
    """Which of *sets* each new scenario of *planned* joins, by its index:
    the one set whose shared outcomes it feeds a node of, going down its
    connections on *node_ids* and *edges* (``scenario_sets.infer_context_outcomes``,
    with every box, *scenarios*' and the plan's, *members_of* each entry). A
    set's shared outcomes are the nodes its scenarios list in their outcomes
    as the write of that dataflow keeps the lists
    (``scenario_sets.kept_context_outcomes``), each addition's nodes in its
    scenario's box. Context alone joins nothing. A scenario that joins a set
    gives the set what it feeds, so another new one that feeds only that
    joins it too. Answers the set each joins, and the sets of each that feeds
    the outcomes of two or more."""
    boxed = {m for s in scenarios for m in s["nodes"]} | {m for s in planned for m in members_of(s)}
    holds = {s["id"]: list(s["nodes"]) for s in scenarios}
    for entry in planned:
        if is_addition(entry) and entry["scenario"] in holds:
            holds[entry["scenario"]] += members_of(entry)
    reached = {i: set(infer_context_outcomes(members_of(s), node_ids, edges, boxed)["outcomes"])
               for i, s in enumerate(planned) if not is_addition(s)}
    outcomes: dict = {x["id"]: set() for x in sets}
    for s in scenarios:
        if s.get("set") in outcomes:
            kept = kept_context_outcomes({**s, "nodes": holds[s["id"]]}, node_ids, edges, boxed)
            outcomes[s["set"]] |= set(kept["outcomes"])
    joins: dict = {}
    while True:
        hits = {i: [x for x in sets if fed & outcomes[x["id"]]] for i, fed in reached.items()}
        new = {i: hit[0] for i, hit in hits.items() if len(hit) == 1 and i not in joins}
        if not new:
            return joins, {i: hit for i, hit in hits.items() if len(hit) > 1}
        for i, joined in new.items():
            joins[i] = joined
            outcomes[joined["id"]] |= reached[i]


def _as_the_removals_leave(dataflow: dict, removed: set, cut: set) -> dict:
    """What a plan's removals step writes of *dataflow*: its nodes but those
    the plan removes, by id, its connections but those it cuts and those to a
    node it removes, and its scenarios with their lists as that write keeps
    them (``projects.scenarios.normalize_spec_scenarios``), a list the
    removals emptied filled again with what its scenario still feeds."""
    flow = {
        "nodes": [{"id": n.get("id")} for n in dataflow.get("nodes") or []
                  if isinstance(n, dict) and n.get("id") not in removed],
        "edges": [copy.deepcopy(e) for e in dataflow.get("edges") or [] if isinstance(e, dict)
                  and str(e.get("id")) not in cut and e.get("source") not in removed and e.get("target") not in removed],
        "scenarios": copy.deepcopy(dataflow.get("scenarios") or []),
        "scenarioSets": copy.deepcopy(dataflow.get("scenarioSets") or []),
    }
    normalize_spec_scenarios({"dataflow": flow})
    return flow


def scenarios_the_removals_leave(plan: dict, dataflow: dict) -> list[dict]:
    """The scenarios of *dataflow* as the plan's removals' write leaves them
    (:func:`_as_the_removals_leave`): their shared context and outcomes as
    that write keeps them, the lists a box the plan draws may take no node
    of (:func:`mint_errors`)."""
    return existing_scenarios({"dataflow": _as_the_removals_leave(
        dataflow, set(plan.get("removeNodes", [])), set(plan.get("removeEdges", [])))})


def sets_joined(plan: dict, dataflow: dict) -> tuple[dict, list[str]]:
    """The set already in the dataflow each new scenario of the plan joins,
    by its index among the plan's scenarios, on the dataflow as the plan
    leaves it: its removals gone, with the scenarios' lists as their write
    keeps them (:func:`_as_the_removals_leave`), its nodes and connections in
    (``plan_topology.net_data_edges``), its scenarios' boxes drawn
    (:func:`_sets_fed`); and the errors, each new scenario that feeds the
    shared outcomes of two sets or more, which joins neither, named. One that
    feeds none goes in a new set, as the save gives it. The plan's last write
    decides again, from the lists the removals' write kept, on the dataflow
    it writes (:func:`apply_scenarios`), so the two agree."""
    planned = plan.get("scenarios") or []
    sets = _set_records(dataflow)
    if not sets or all(is_addition(s) for s in planned):
        return {}, []
    removed, cut = set(plan.get("removeNodes", [])), set(plan.get("removeEdges", []))
    left = _as_the_removals_leave(dataflow, removed, cut)
    pairs = plan_topology.net_data_edges([e for e in dataflow.get("edges") or [] if isinstance(e, dict)], plan,
                                         removed, cut)
    joins, many = _sets_fed(planned, lambda s: s["nodes"], [*(n["id"] for n in left["nodes"]),
                                                             *(n["ref"] for n in plan["nodes"])],
                            [{"source": a, "target": b} for a, b in pairs], existing_scenarios({"dataflow": left}),
                            sets)
    return joins, [agent_text.message(
        "plan.scenario-sets-many", index=i, name=repr(planned[i]["name"]),
        sets=_and([repr(x["name"]) for x in hit]),
    ) for i, hit in sorted(many.items())]


def feeding_their_sets(dataflow: dict, scenario_ids) -> set[str]:
    """Of the scenarios of *dataflow* that *scenario_ids* names, those that
    feed a node of their own set's shared outcomes, by the rule that chose a
    plan's new scenario's set (:func:`_sets_fed`), on *dataflow*: the
    outcomes the set's other scenarios keep, and what each named one that
    feeds them gives the set. A plan's result says a scenario it saved
    joined a set whose outcomes it feeds only while it feeds them so on the
    dataflow as the plan landed, which a node removed before the plan's last
    write can change."""
    wanted = set(scenario_ids)
    scenarios = existing_scenarios({"dataflow": dataflow})
    named = [s for s in scenarios if s["id"] in wanted]
    joins, many = _sets_fed(
        named, lambda s: s["nodes"], [n.get("id") for n in dataflow.get("nodes") or [] if isinstance(n, dict)],
        [e for e in dataflow.get("edges") or [] if isinstance(e, dict)],
        [s for s in scenarios if s["id"] not in wanted], _set_records(dataflow),
    )
    # The sets whose outcomes each feeds: the one it joins, or each of two or more.
    fed = {i: {x["id"] for x in many.get(i, [])} for i in range(len(named))}
    for i, joined in joins.items():
        fed[i].add(joined["id"])
    return {s["id"] for i, s in enumerate(named) if s.get("set") in fed[i]}


def scenarios_fed(dataflow: dict) -> list[tuple[dict, list[str]]]:
    """Each scenario of *dataflow*, as a save keeps it, in its order, with
    what it feeds: every node downstream of its box and outside every box,
    in the dataflow's order, never through an interaction edge nor through
    another scenario's box (``scenario_sets.infer_context_outcomes``), what
    an empty outcomes list fills with."""
    scenarios = existing_scenarios({"dataflow": dataflow})
    node_ids = [n.get("id") for n in dataflow.get("nodes") or [] if isinstance(n, dict)]
    edges = [e for e in dataflow.get("edges") or [] if isinstance(e, dict)]
    boxed = {m for s in scenarios for m in s["nodes"]}
    return [(s, infer_context_outcomes(s["nodes"], node_ids, edges, boxed)["outcomes"]) for s in scenarios]


def fed_said(dataflow: dict, scenario_ids, *, templates: Callable[[], dict]) -> str:
    """What each scenario of *dataflow* that *scenario_ids* names feeds
    (:func:`scenarios_fed`), for the model, in the dataflow's order: the
    nodes by name, told apart (``labels.told_apart``) among the nodes of
    *dataflow*, and that it feeds no others; or that it feeds none, so it
    has no shared outcomes; either way counting no node it reaches only
    through another scenario's box. *templates* answers each template's
    label by unversioned id (``node_names.template_labels``), and is called
    only once a node is named. A plan's result and ``scenario.duplicate``'s
    say it, so the model's answer cannot claim a connection the dataflow
    does not hold. "" when *scenario_ids* names none of its scenarios."""
    wanted = set(scenario_ids)
    names: dict | None = None
    said = []
    for scenario, fed in scenarios_fed(dataflow):
        if scenario["id"] not in wanted:
            continue
        if not fed:
            said.append(agent_text.message("change.scenario-feeds-none", name=repr(scenario["name"])))
            continue
        if names is None:
            names = labels.told_apart(
                {n.get("id"): n for n in dataflow.get("nodes") or [] if isinstance(n, dict)},
                templates=templates(), scenarios=labels.scenario_names(dataflow),
            )
        said.append(agent_text.message("change.scenario-feeds", name=repr(scenario["name"]),
                                       nodes=", ".join(repr(names.get(n) or n) for n in fed)))
    return " ".join(said)


def name_taken(name: str, scenarios: list) -> str | None:
    """The name, as it is written, of the scenario of *scenarios* whose name
    reads as *name*, case and runs of spaces aside, as the plan's grammar and
    its title checks read one (``labels.scenario_key``); None when none does.
    Scenario chips color and order scenarios by name, so a plan saves no
    scenario under such a name."""
    key = labels.scenario_key(name)
    return next((s["name"] for s in scenarios if labels.scenario_key(s["name"]) == key), None)


def _duplicate_value_errors(plan: dict, template_of) -> list[str]:
    """Why a duplicate's values cannot be set on its copies: each judged
    against the widget of its name the node the copy copies will hold
    (``widget_grammar.set_over``), a widget its template declares among them,
    as the Widgets tab judges a value."""
    nodes = {n["ref"]: n for n in plan["nodes"]}
    errors: list[str] = []
    for index, scenario in enumerate(plan.get("scenarios") or []):
        for ref, chosen in (scenario.get("values") or {}).items():
            original = nodes.get((nodes.get(ref) or {}).get("copyOf")) or {}
            held = {w["name"]: w for w in widget_grammar.set_over(
                template_of(original.get("ref")), original.get("widgets") or [])}
            here = f"scenarios[{index}].values.{ref}"
            for name, value in chosen.items():
                if name not in held:
                    errors.append(agent_text.message(
                        "scenario.values-unknown-widget", here=here, name=name, widget=repr(name),
                        widgets_it_has=" " + agent_text.message(
                            "scenario.values-widgets-it-has", widgets=", ".join(held),
                        ) if held else "",
                    ))
                    continue
                problem = widget_grammar.value_problem(held[name], value, f"{here}.{name}")
                if problem:
                    errors.append(problem)
    return errors


def assign_colors(plan: dict, scenarios: list) -> None:
    """Give each plan scenario without a color the next one, after the
    dataflow's own and the plan's earlier ones."""
    worn = [s["color"] for s in scenarios]
    for scenario in plan.get("scenarios") or []:
        scenario.setdefault("color", next_scenario_color(worn))
        worn.append(scenario["color"])


def scenario_names(plan: dict) -> dict[str, str]:
    """Each plan ref in a scenario to that scenario's name."""
    return {m: s["name"] for s in plan.get("scenarios") or [] for m in s["nodes"]}


def node_display(node: dict, names: dict) -> dict:
    """What the plan's card shows of a node beside its title: its widgets, its
    settings (a Data Pool's modes, a Simple View's image column), the scenario
    it is in, and the node it copies."""
    shown: dict = {}
    # Each widget the plan writes on the node, as it stands on its own; a
    # duplicate's value for its template's widget is on the scenario's row.
    rows = [
        {key: widget[key] for key in ("name", "type", "label", "default", "value") if key in widget}
        for widget in (w if widget_grammar.sets_by_name(w) else widget_with_default(w)
                       for w in node.get("widgets") or [] if w.get("type"))
    ]
    if rows:
        shown["widgets"] = rows
    shown.update(node_settings.of(node))
    if node["ref"] in names:
        shown["scenario"] = names[node["ref"]]
    if node.get("copyOf"):
        shown["copyOf"] = node["copyOf"]
    return shown


def display_scenarios(plan: dict, existing_nodes: dict, *, names: dict | None = None,
                      sets: dict | None = None) -> list[dict]:
    """The plan's scenarios for the plan's card: each with its nodes by name,
    an existing node's by *names* (``labels.told_apart`` over the dataflow's
    nodes), and a new one that joins a set already in the dataflow with the
    set's name (*sets*, by the scenario's index, :func:`sets_joined`)."""
    rows = []
    for index, scenario in enumerate(plan.get("scenarios") or []):
        row = {
            "name": scenario["name"],
            "color": scenario["color"],
            "nodes": [{"ref": m, "label": _member_label(plan, m, existing_nodes, names)} for m in scenario["nodes"]],
        }
        for key in ("description", "duplicateOf", "values"):
            if scenario.get(key):
                row[key] = scenario[key]
        if is_addition(scenario):
            # A scenario already on the canvas, which the nodes the entry lists
            # join: the plan's new ones, and any already on the canvas.
            row["onCanvas"] = True
        elif index in (sets or {}):
            row["set"] = sets[index]["name"]
        rows.append(row)
    return rows


def _member_label(plan: dict, member: str, existing_nodes: dict, names: dict | None) -> str:
    """A node a plan's scenario lists, by name: a planned node's title, an
    existing node's by *names* (``labels.told_apart`` over the dataflow's
    nodes), else its label, else the id it is listed by."""
    title = next((n["title"] for n in plan["nodes"] if n["ref"] == member), None)
    return (title or (names or {}).get(member)
            or labels.node_label(existing_nodes.get(member), templates={}) or member)


def preview_lines(plan: dict, existing_nodes: dict, *, names: dict | None = None) -> list[str]:
    """One preview line per scenario, its nodes by name, as the card names
    them (:func:`_member_label`)."""
    lines = []
    for scenario in plan.get("scenarios") or []:
        nodes = ", ".join(_member_label(plan, m, existing_nodes, names) for m in scenario["nodes"])
        copied = f" (a copy of {scenario['duplicateOf']})" if scenario.get("duplicateOf") else ""
        if is_addition(scenario):
            copied = " (on the canvas)"
        lines.append(f"Scenario {scenario['name']}{copied}: {nodes}")
    return lines


def copy_blocker(plan: dict, plan_node: dict, created_ids: dict) -> str | None:
    """Why a copy cannot be created yet: the node it copies must exist first,
    so the copy can name it."""
    origin = plan_node.get("copyOf")
    if not origin or created_ids.get(origin):
        return None
    title = next((n["title"] for n in plan["nodes"] if n["ref"] == origin), origin)
    return f"create {title!r} first: a copy records the node it was copied from"


def created_node_metadata(
    plan_node: dict,
    created_ids: dict,
    nodes: list,
    starter: dict | None = None,
    declared: list | None = None,
) -> dict:
    """The ``metadata`` a planned node is created with: its widgets, its
    settings (a Data Pool's modes, a Simple View's image column, each at its
    own key), and for a copy the ids it descends from, the original's own
    lineage then the original (as Duplicate selection writes it). Empty when
    it has none of them.

    A node holds the widgets its template declares (*declared*, from the
    packages' ``declared_widgets``; for a node that starts with its
    template's starter, *starter*'s, which the starter places), each one the
    plan declares set over the one of its name, then the plan's others
    (``widget_grammar.set_over``)."""
    metadata: dict = {}
    planned = [dict(w) for w in plan_node.get("widgets") or []]
    widgets = widget_grammar.set_over(_template_widgets(starter, declared), planned)
    if widgets:
        metadata["widgets"] = widgets
    metadata.update(node_settings.of(plan_node))
    origin_id = created_ids.get(plan_node.get("copyOf") or "")
    if origin_id:
        original = next((n for n in nodes if isinstance(n, dict) and n.get("id") == origin_id), {})
        metadata["copiedFrom"] = [*lineage_of(original), origin_id]
    return metadata


def _template_widgets(starter: dict | None, declared: list | None) -> list:
    """The widgets a planned node starts with before the plan's own: its
    template's starter's, which the starter places, else the ones its
    template declares."""
    return starter["widgets"] if starter else (declared or [])


def apply_scenarios(spec: dict, proposal: dict, ref_to_id: dict, *, final: bool) -> list[dict]:
    """Save each plan scenario whose nodes all exist now and that is not saved
    yet, and answer the ones saved. A scenario that would take a node another
    scenario holds, or a name another scenario has, is refused, and so, when
    *final* (the whole-plan apply), is one whose nodes are not all there. A
    new scenario that feeds the shared outcomes of one set already in the
    dataflow, on the dataflow as it is now, joins that set (:func:`_sets_fed`);
    any other goes in a new set as the write lands. An addition puts its
    nodes in its scenario, which must still be there, and is answered by
    :func:`joined_ids`, not among the ones saved."""
    plan = proposal.get("plan") or {}
    planned = plan.get("scenarios") or []
    if not planned:
        return []
    states = proposal.setdefault("scenarioStates", {})
    saved_ids = proposal.setdefault("appliedScenarioIds", {})
    dataflow = spec.setdefault("dataflow", {})
    node_ids = {n.get("id") for n in dataflow.get("nodes") or [] if isinstance(n, dict)}
    current = existing_scenarios(spec)
    owner = {m: s["name"] for s in current for m in s["nodes"]}
    sets = _set_records(dataflow)
    joins, many = _sets_fed(
        planned, lambda s: [ref_to_id.get(m, m) for m in s["nodes"]],
        [n.get("id") for n in dataflow.get("nodes") or [] if isinstance(n, dict)],
        [e for e in dataflow.get("edges") or [] if isinstance(e, dict)], current, sets,
    ) if sets else ({}, {})
    created: list[dict] = []
    joined = False
    for index, scenario in enumerate(planned):
        key = str(index)
        if states.get(key) in ("applied", "refused"):
            continue
        members = [ref_to_id.get(m, m) for m in scenario["nodes"]]
        if not all(m in node_ids for m in members):
            if final:
                states[key] = "refused"
            continue
        if is_addition(scenario):
            target = next((s for s in current if s["id"] == scenario["scenario"]), None)
            if target is None or any(m in owner for m in members):
                states[key] = "refused"
                continue
            target["nodes"] = [*target["nodes"], *members]
            owner.update({m: target["name"] for m in members})
            states[key] = "applied"
            saved_ids[key] = target["id"]
            joined = True
            continue
        if any(m in owner for m in members) or name_taken(scenario["name"], current) is not None:
            states[key] = "refused"
            continue
        entry = {"id": str(uuid.uuid4()), "name": scenario["name"], "color": scenario["color"]}
        if scenario.get("description"):
            entry["description"] = scenario["description"]
        if index in joins and index not in many:
            entry["set"] = joins[index]["id"]
        entry["nodes"] = members
        current.append(entry)
        owner.update({m: entry["name"] for m in members})
        states[key] = "applied"
        saved_ids[key] = entry["id"]
        created.append(entry)
    if created or joined:
        # Each goes in a set, with its context and outcomes, as the plan's
        # write lands (``dataflow_docs._write``).
        dataflow["scenarios"] = current
    return created


def joined_ids(proposal: dict) -> list[str]:
    """The scenarios already in the dataflow that the plan's additions put
    its nodes in, by id, once each landed."""
    states = proposal.get("scenarioStates") or {}
    saved_ids = proposal.get("appliedScenarioIds") or {}
    planned = (proposal.get("plan") or {}).get("scenarios") or []
    return [saved_ids[str(i)] for i, scenario in enumerate(planned)
            if is_addition(scenario) and states.get(str(i)) == "applied" and str(i) in saved_ids]


def all_saved(proposal: dict) -> bool:
    """Whether every scenario of the plan is saved."""
    states = proposal.get("scenarioStates") or {}
    planned = (proposal.get("plan") or {}).get("scenarios") or []
    return all(states.get(str(i)) == "applied" for i in range(len(planned)))
