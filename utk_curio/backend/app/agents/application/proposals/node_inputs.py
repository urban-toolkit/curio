"""What feeds a new node: ``node.create``'s ``inputs``.

The ids of the nodes that feed the new one, in the order of its input
circles. They are judged as the data edges of a plan of one node, by the
plan's own checks: each names a node of the dataflow
(``plans._unknown_endpoints``), the template takes that many
(``plans._overfed``), and what each hands on is what the node reads
(``plan_topology.data_edge_problems``). A refusal names the input to change
and what to give instead, and nothing lands.

They are drawn by the plan's own drawing (``plans._create_plan_edges``) in the
one write that adds the node (``apply.land_node``), so the node and its
connections are one change, which one Undo takes away
(``changes._undo_node``). The card says in a line what the node is connected
to, and the tool's result says it too, or which input nothing feeds yet.
"""

from __future__ import annotations

import re

from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.application.proposals import plans as agents_plans
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.domain import agent_text, contracts, plan_topology
from utk_curio.backend.app.agents.domain.labels import scenario_names, told_apart
from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.execution.workflow_spec import slot_handle_id

#: An input as a node's code or document names it, by a chip or plainly.
_INPUT_RE = re.compile(r"\binput_(0|[1-9][0-9]*)\b")


def _as_plan(node_type: str, title: str, inputs: list[str]) -> dict:
    """The plan of one node *inputs* are judged and drawn as: a data edge
    from each, into the circle of its place. The node's ref is no node's
    id."""
    new = agents_grounding._PROPOSED_NODE_ID
    return {
        "nodes": [{"ref": new, "nodeType": node_type, "title": title}],
        "edges": [{"from": source, "to": new, "toHandle": slot_handle_id(at)} for at, source in enumerate(inputs)],
    }


def _nodes_of(spec: dict) -> dict:
    return {n.get("id"): n for n in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict)}


def names_of(user_key: str, project_id: str, spec: dict) -> dict:
    """Each node of *spec* by its id, named as the plan's card names one: as
    its header does, told apart from another of the same name."""
    return told_apart(_nodes_of(spec), templates=node_names.template_labels(user_key, project_id),
                      scenarios=scenario_names(spec.get("dataflow")))


def read(user_key: str, project_id: str, spec: dict, entry: dict, raw: object) -> tuple[list[str], str | None]:
    """The ids *raw*, a request's ``inputs``, lists, in order, none when left
    out; and why they cannot feed a new node of *entry*'s template on *spec*,
    the dataflow as it is now, or None: by the plan's checks, each input
    named by its place."""
    from utk_curio.backend.app.packages import service as packages_services

    if raw is None or raw == []:
        return [], None
    if not isinstance(raw, list) or not all(isinstance(each, str) and each.strip() for each in raw):
        return [], agent_text.message("mint.inputs-invalid")
    inputs = [each.strip() for each in raw]
    label, nodes = entry.get("label") or entry["id"], _nodes_of(spec)
    plan = _as_plan(entry["id"], label, inputs)
    unknown = agents_plans._unknown_endpoints(plan, nodes)
    if unknown:
        return [], "\n".join(agent_text.message("mint.input-unknown", i=i, node_id=repr(node_id))
                             for i, _end, node_id in unknown)
    rows = {**{row["id"]: row for row in packages_services.available_templates(user_key, project_id)}, entry["id"]: entry}
    for over in agents_plans._overfed(plan, rows, nodes, [], set(), set()):
        if over["most"] == 0:
            return [], agent_text.message("mint.inputs-none-taken", label=label)
        return [], agent_text.message("mint.inputs-too-many", label=label, most=over["most"], count=over["total"])
    types = {plan["nodes"][0]["ref"]: entry["id"], **{node_id: node.get("type") for node_id, node in nodes.items()}}
    problems = plan_topology.data_edge_problems(plan, types.get, rows)
    if problems:
        names = names_of(user_key, project_id, spec)
        return [], "\n".join(_problem_said(problem, repr(names.get(inputs[problem["index"]])), label)
                             for problem in problems)
    return inputs, None


def _problem_said(problem: dict, source: str, label: str) -> str:
    """Why an input cannot carry anything (``plan_topology.data_edge_problems``)."""
    if problem["why"] == plan_topology.HANDS_NOTHING_ON:
        return agent_text.message("mint.input-hands-nothing-on", i=problem["index"], source=source)
    return agent_text.message("mint.input-not-read", i=problem["index"], source=source, label=label,
                              hands=", ".join(problem["hands"]), reads=", ".join(problem["reads"]))


def circles_unfed(code: str, entry: dict, inputs: list[str]) -> list[str]:
    """The inputs a new node of *entry*'s template reads that *inputs* do not
    feed, by the name its code or document reads each by: every one *code*
    names, but for a port of its own that may stay empty. A document that
    names none draws what reaches it, so it waits for each its template
    needs; code that names none reads none. None for a template that takes
    no input."""
    ports = entry.get("inputs") or []
    if not ports:
        return []
    engine = source_grounding.code_engine(entry)
    # A comment or a text of the code names an input it does not read; a
    # document holds its chips in its texts.
    text = source_grounding._without_comments_and_strings(code, engine) if engine else code
    reads = {int(slot) for slot in _INPUT_RE.findall(text)}
    if len(ports) > 1:
        reads = {slot for slot in reads if slot >= len(ports) or ports[slot].get("min")}
    if engine is None:
        reads = reads or {slot for slot, port in enumerate(ports) if port.get("min")}
    return [contracts.input_table_name(slot) for slot in sorted(reads) if slot >= len(inputs)]


def draw(user_key: str, project_id: str, spec: dict, created: dict, inputs: list[str]) -> list[dict]:
    """Draw the connections from *inputs* into *created*, the new node in
    *spec*, as a plan's are drawn: the connections, which *spec* then holds."""
    if not inputs:
        return []
    flow = spec["dataflow"]
    plan = _as_plan(created["type"], created.get("title") or "", inputs)
    return agents_plans._create_plan_edges(
        user_key, project_id, None, spec, {}, None, plan, flow["nodes"], flow.setdefault("edges", []),
        {plan["nodes"][0]["ref"]: created["id"]}, {},
    )


def _circle(edge: dict) -> str:
    """The name the node's code reads the connection *edge* by."""
    return contracts.input_table_name(agents_plans._circle_index(edge.get("targetHandle") or "in"))


def card_line(edges: list[dict], names: dict) -> str:
    """What the card says the node is connected to: "Connected to Buildings",
    or, for several, each with its input: "Connected to Shadow (Existing) on
    input_0 and Shadow (Towers removed) on input_1"."""
    if len(edges) == 1:
        return f"Connected to {names.get(edges[0]['source']) or edges[0]['source']}"
    each = [f"{names.get(edge['source']) or edge['source']} on {_circle(edge)}" for edge in edges]
    return "Connected to " + ", ".join(each[:-1]) + f" and {each[-1]}"


def result_said(edges: list[dict], names: dict) -> str:
    """What the tool's result tells the model of the connections drawn."""
    return agent_text.message("change.node-fed", inputs=", ".join(
        agent_text.message("change.node-input", source=repr(names.get(edge["source"]) or edge["source"]),
                           circle=_circle(edge))
        for edge in edges
    ))
