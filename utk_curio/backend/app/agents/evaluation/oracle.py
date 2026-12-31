"""The oracle: what a perfect answer would have to look like (memo dev/121).

Turns a fixture's expected graph into the replies a model would have to produce
for the production path to rebuild that dataflow -- one ``dataflowPlan`` tail,
and one code reply per executable node for Solve.

It exists to prove REACHABILITY. If the oracle's replies drive the real mint,
the real apply and the real Solve to a graph that scores 1.0, then the harness
measures the model rather than its own plumbing, and a failing fixture is a
finding about the model. And where the oracle CANNOT express the expected graph
it says so by raising :class:`Unrepresentable` -- naming the capability the
contract lacks instead of quietly emitting something smaller. On this branch
that is the interaction edge: the plan grammar carries ``from``, ``to`` and
``toHandle`` only (dev/112's ``edges[].kind`` is not here), so no reply exists
that would produce a bidirectional link.

The oracle is not a model and never stands in for one: it scripts the
deterministic suite. A live evaluation never calls it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Iterable, Mapping
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.domain import map_edits
from utk_curio.backend.app.datasets.domain.code_refs import dataset_widget_ids
from utk_curio.backend.app.execution.workflow_spec import slot_handle_id

#: The fence the plan grammar recognises (``content.py``); fence-agnostic
#: recovery exists, but the oracle emits the canonical spelling.
_FENCE = "curio.v1"

#: Edge kinds the plan grammar can carry on this branch.
#:
#: dev/125 (dev/121 F2) added ``interaction``: dev/112's ``edges[].kind`` and
#: ``plan_topology.py`` are now on this branch, so the eight fixtures that
#: declare ``capability.needs: ["interaction-edge"]`` reconstruct through the
#: real path instead of reporting a gap -- and NOT ONE of them was edited to
#: make that happen, which is the point (dev/121: a gap is named by the
#: harness, never hidden by a lowered expectation).
EXPRESSIBLE_EDGE_KINDS = ("data", "interaction")

_ROLE_TITLES = {
    "loader": "Load",
    "transform": "Transform",
    "analysis": "Analyse",
    "visualization": "Visualise",
    "grammar": "Render",
    "pool": "Fan out",
    "export": "Export",
    "endpoint": "Process",
    "presentation": "Note",
}


class Unrepresentable(Exception):
    """The expected graph needs something the agent contract cannot express.

    ``need`` is the fixture ``capability.needs`` entry that names it, so a
    driver can check the fixture DECLARED this gap rather than discovering an
    undeclared one -- an undeclared gap is a finding about the fixture.
    """

    def __init__(self, need: str, detail: str = ""):
        super().__init__(f"{need}: {detail}" if detail else need)
        self.need = need
        self.detail = detail


@dataclass(frozen=True)
class OraclePlan:
    goal: str
    nodes: tuple
    edges: tuple

    def as_reply(self, preamble: str = "Here is the plan.") -> str:
        payload = {
            "dataflowPlan": {
                "goal": self.goal,
                "nodes": [dict(n) for n in self.nodes],
                "edges": [dict(e) for e in self.edges],
            }
        }
        return f"{preamble}\n```{_FENCE}\n{json.dumps(payload)}\n```"


def _intent_for(
    ref: str,
    role: str,
    intents: Mapping,
    sources: Iterable = (),
    synthetic: bool = False,
) -> str:
    """The node's one-line intent.

    Where the fixture asserts words for this node, the intent contains them:
    that is the point of the reachability proof -- the pipeline must carry the
    meaning from the plan through apply to the persisted node, and an intent
    the fixture cannot find later is a defect in the plumbing, not in the
    model.
    """
    intent = intents.get(ref) or {}
    mentions = [str(m) for m in (intent.get("mustMention") or [])]
    verb = _ROLE_TITLES.get(role, "Step")
    # The ref rides in the intent because the intent becomes the node's goal at
    # apply, and the goal is what a per-node content request carries: it is how
    # a scripted responder knows WHICH node it is being asked to fill.
    hints = [str(h) for h in sources]
    reads = f"reads {', '.join(hints)}" if hints else ""
    if synthetic and not hints:
        # DEC-072: inline data in a data-loading node is grounded only when
        # synthetic data was ASKED for, and Solve reads the node's goal rather
        # than the chat -- so the word has to be here or the node cannot be
        # filled. ``source_grounding.SYNTHETIC_MARKERS`` owns the vocabulary.
        reads = "builds sample data inline (synthetic)"
    # Curio's text holds no en or em dash: a colon, then a semicolon, join
    # the intent's parts.
    if mentions:
        return f"{verb} for {ref}: covers {', '.join(mentions)}" + (f"; {reads}" if reads else "")
    return f"{verb} step for {ref}" + (f": {reads}" if reads else "")


def plan_for(
    expected: Mapping,
    *,
    goal: str = "rebuild the requested dataflow",
    intents: Iterable = (),
    source_hints: Mapping | None = None,
    synthetic_refs: Iterable = (),
    widgets: Mapping | None = None,
    edit_goals: Mapping | None = None,
) -> OraclePlan:
    """The plan reply for a fixture's ``expected`` block.

    ``source_hints`` (``{ref: [path, ...]}``) names the file a node will read
    inside that node's intent. This is not a hint to the model -- it is what a
    competent planner does with a path the user typed, and it is *required* for
    the file to be usable later: a background Solve builds its grounding
    evidence from the dataflow's task and its target nodes' GOALS
    (``_solve_grounding_base``), never from the chat session, so a path
    mentioned only in conversation is not evidence when the node is filled.
    Harness finding, recorded as a follow-up in memo dev/121.

    ``widgets`` (``{ref: [widget, ...]}``, :func:`widgets_for`) are declared on
    their planned nodes (#662): the code Solve writes places them as
    ``[!! name !!]`` references, which resolve against the node's widgets.

    ``edit_goals`` (``{ref: goal}``, :func:`edit_goals_for`) are the edits a
    planned Map Editor node is to hold, said as its example's goal says them:
    Solve makes edits in an empty Map Editor node only when its goal names
    them, so a plan names them in the node's intent, as the map-edits skill
    asks of a planner.

    Raises :class:`Unrepresentable` for an edge kind the grammar cannot carry.
    """
    by_ref = {str(i.get("ref")): dict(i) for i in intents}
    hints = {str(k): list(v) for k, v in (source_hints or {}).items()}
    synthetic_refs = {str(r) for r in synthetic_refs}
    declared = {str(k): [dict(w) for w in v] for k, v in (widgets or {}).items() if v}
    edits = {str(k): str(v) for k, v in (edit_goals or {}).items() if v}
    nodes = []
    roles = {}
    for node in expected.get("nodes") or []:
        ref = str(node.get("ref"))
        role = str(node.get("role") or "analysis")
        roles[ref] = role
        intent = _intent_for(ref, role, by_ref, hints.get(ref, ()), ref in synthetic_refs)
        if ref in edits:
            intent = f"{intent}. {edits[ref]}"
        nodes.append(
            {
                "ref": ref,
                "nodeType": str(node.get("type")),
                "title": f"{_ROLE_TITLES.get(role, 'Step')} {ref}",
                "intent": intent,
                **({"widgets": declared[ref]} if ref in declared else {}),
            }
        )
    edges = []
    for edge in expected.get("edges") or []:
        kind = str(edge.get("kind") or "data")
        if kind not in EXPRESSIBLE_EDGE_KINDS:
            raise Unrepresentable(
                f"{kind}-edge",
                f"the plan grammar carries {', '.join(EXPRESSIBLE_EDGE_KINDS)} edges, so "
                f"{edge.get('from')} -> {edge.get('to')} cannot be planned as a "
                f"{kind} link",
            )
        entry = {"from": str(edge.get("from")), "to": str(edge.get("to"))}
        if kind != "data":
            # Byte-absent default, exactly as the grammar canonicalises it --
            # a data-only plan the oracle emits must stay identical to what it
            # emitted before dev/125.
            entry["kind"] = kind
        slot = edge.get("slot")
        if slot is not None:
            # An interaction edge takes no input circle (the grammar refuses
            # toHandle on one); a fixture that declares both is malformed and
            # should fail loudly here rather than mint a plan the parser drops.
            if kind == "interaction":
                raise Unrepresentable(
                    "interaction-edge",
                    f"{edge.get('from')} -> {edge.get('to')} declares an input circle on an "
                    "interaction edge; interaction links carry no input port",
                )
            entry["toHandle"] = slot_handle_id(int(slot))
        # The views that two interaction edges between the same nodes join.
        entry |= {end: str(edge[end]) for end in ("fromView", "toView") if edge.get(end)}
        edges.append(entry)
    return OraclePlan(goal=goal, nodes=tuple(nodes), edges=tuple(edges))


def content_replies(
    expected: Mapping,
    *,
    example: Mapping,
    origins: Iterable,
    only_executable: bool = True,
) -> dict:
    """``{ref: code}`` for Solve, taken from the example's own nodes.

    In the deterministic suite there is no model to leak to: the point is that
    the code the example ships, generated for the matching node, survives
    grounding, execution and the per-wave persist. ``origins`` is the canonical
    graph's mapping back to the example's node order.
    """
    inner = example.get("dataflow")
    dataflow = inner if isinstance(inner, Mapping) else example
    raw_nodes = list(dataflow.get("nodes") or [])
    order = list(origins)
    replies: dict = {}
    for index, node in enumerate(expected.get("nodes") or []):
        if only_executable and not node.get("executable"):
            continue
        if index >= len(order):
            continue
        original = raw_nodes[order[index]] if order[index] < len(raw_nodes) else {}
        content = original.get("content")
        if isinstance(content, str) and content.strip():
            replies[str(node.get("ref"))] = content
    return replies


def edit_goals_for(expected: Mapping, *, example: Mapping, origins: Iterable) -> dict:
    """``{ref: goal}``: the goal of each example Map Editor node whose code
    holds edits, for the planned node that rebuilds it (:func:`plan_for`).

    Solve makes edits in an empty Map Editor node only when its goal names
    them (``map_edits.goal_names_edits``), and a planned node's goal is its
    intent; ``test_example_reconstruction.py`` checks that each goal carried
    names them. A node is a Map Editor node by its template's behavior, as
    Solve tells one."""
    inner = example.get("dataflow")
    dataflow = inner if isinstance(inner, Mapping) else example
    raw_nodes = list(dataflow.get("nodes") or [])
    order = list(origins)
    found: dict = {}
    for index, node in enumerate(expected.get("nodes") or []):
        if index >= len(order) or order[index] >= len(raw_nodes):
            continue
        original = raw_nodes[order[index]]
        if not map_edits.is_map_edits(None, None, original.get("type")):
            continue
        goal = str(original.get("goal") or "").strip()
        if goal and not map_edits.holds_no_edits(original.get("content")):
            found[str(node.get("ref"))] = goal
    return found


def widgets_for(expected: Mapping, *, example: Mapping, origins: Iterable) -> dict:
    """``{ref: [widget, ...]}``: the widgets each example node declares at
    ``metadata.widgets``, values included, for the planned node that rebuilds it."""
    inner = example.get("dataflow")
    dataflow = inner if isinstance(inner, Mapping) else example
    raw_nodes = list(dataflow.get("nodes") or [])
    order = list(origins)
    found: dict = {}
    for index, node in enumerate(expected.get("nodes") or []):
        if index >= len(order) or order[index] >= len(raw_nodes):
            continue
        declared = (raw_nodes[order[index]].get("metadata") or {}).get("widgets")
        if isinstance(declared, list) and declared:
            found[str(node.get("ref"))] = [dict(w) for w in declared]
    return found


def source_hints_for(
    expected: Mapping,
    *,
    example: Mapping,
    origins: Iterable,
    paths: Iterable,
) -> dict:
    """``{ref: [path, ...]}`` for the required paths each example node reads.

    Computed from the example's own code with the production scanner, so the
    hint names a real read rather than a guess.
    """

    inner = example.get("dataflow")
    dataflow = inner if isinstance(inner, Mapping) else example
    raw_nodes = list(dataflow.get("nodes") or [])
    wanted = {str(p) for p in paths}
    order = list(origins)
    hints: dict = {}
    for index, node in enumerate(expected.get("nodes") or []):
        if index >= len(order) or order[index] >= len(raw_nodes):
            continue
        content = raw_nodes[order[index]].get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        found = [
            ref.literal
            for ref in source_grounding.scan_sources(content, "python")
            if ref.kind == "path" and ref.literal in wanted
        ]
        if found:
            hints[str(node.get("ref"))] = sorted(set(found))
    return hints


def synthetic_refs_for(expected: Mapping, *, example: Mapping, origins: Iterable) -> tuple:
    """Refs whose example node is a loader that builds its data INLINE.

    Half the legacy structural dataflows do exactly that (``pd.DataFrame({...})``,
    synthetic polygons around the Loop). Under ``DEC-072`` such a node is
    grounded only when synthetic data was asked for, so the plan's intent has
    to say so -- see :func:`plan_for`.
    """

    inner = example.get("dataflow")
    dataflow = inner if isinstance(inner, Mapping) else example
    raw_nodes = list(dataflow.get("nodes") or [])
    order = list(origins)
    refs: list = []
    for index, node in enumerate(expected.get("nodes") or []):
        if str(node.get("role")) != "loader" or index >= len(order):
            continue
        if order[index] >= len(raw_nodes):
            continue
        content = raw_nodes[order[index]].get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        # A loader that reads its Data widget loads the dataset the widget
        # holds, or the one its input picks: no data of its own making.
        if not source_grounding.scan_sources(content, "python") and not dataset_widget_ids(raw_nodes[order[index]]):
            refs.append(str(node.get("ref")))
    return tuple(refs)
