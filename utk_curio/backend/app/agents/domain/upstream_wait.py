"""Whether a node's upstream is ready: the upstream rule, on the server.

The rule: a node may run now only while no node upstream of it, over data
connections, waits for its source or runs code and holds none, the server's
strict upstream check (``execution/runner.py``), which a validation refuses
on. The nearest such node is the one it waits for: its own inputs first, in
the order the dataflow holds their connections, then theirs. An interaction
link carries a selection, not data (``run_plan.is_interaction_edge``), so it
holds nothing back; a node that runs no code, a chart's spec or a pool, passes
its input on; a node filled by hand holds nothing back; and a node not in the
dataflow is upstream of nothing.

It is the twin of ``upstreamWaitOf`` in ``services/agents/planBuild.ts``,
which the plan card's rows, their Run and Solve this node read, and of its
tooltip's words, ``upstreamWaitHint``: both run the cases of
``services/agents/upstreamWait.cases.json``. :func:`canvas_of` reads a
dataflow as the dock's ``canvasReading`` reads the canvas
(``components/agents/attach/upstreamGraph.ts``). A Solve of the whole plan
reads the rule before it asks a node's builder for code
(``solve/batch.py``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from utk_curio.backend.app.agents.domain import labels as agents_labels
from utk_curio.backend.app.execution import run_plan
from utk_curio.backend.app.execution import workflow_spec

#: Why a node upstream holds another back: it runs code and holds none, or
#: its source waits.
NO_CODE, SOURCE = "no-code", "source"

#: What a node held back is told, by why: the words of the dock's tooltip
#: (``upstreamWaitHint``), as a reason the plan's ledger keeps, which a row
#: says after "pending: ".
_REASONS = {
    SOURCE: "upstream node {name} waits for its source",
    NO_CODE: "upstream node {name} has no code yet: solve or fill it first",
}


def canvas_of(spec: Mapping | None, *, templates: Mapping | None = None,
              labels: Mapping[str, str] | None = None) -> list[dict]:
    """Each node of *spec*'s dataflow as the rule reads it: its id, its name
    as its header shows it (``labels.node_label``, with *labels*, each
    template's label by unversioned id), whether it runs code (a kind the
    roster *templates* says the sandbox runs, ``workflow_spec.is_executable_kind``)
    and whether it holds any, blanks aside."""
    nodes: list[dict] = []
    for node in ((spec or {}).get("dataflow") or {}).get("nodes") or []:
        if not isinstance(node, Mapping) or not node.get("id"):
            continue
        nodes.append({
            "id": node["id"],
            "name": agents_labels.node_label(node, templates=labels or {}) or str(node["id"]),
            "runsCode": workflow_spec.is_executable_kind(str(node.get("type") or ""), templates),
            "hasCode": bool(str(node.get("content") or "").strip()),
        })
    return nodes


def _sources_into(edges: Iterable, node_id: str) -> list[str]:
    """The nodes feeding *node_id* over data connections, once each, in the
    order of *edges*, as the dock's ``incomingSourceIds`` reads them."""
    sources: list[str] = []
    for edge in edges or ():
        if not isinstance(edge, Mapping) or edge.get("target") != node_id or run_plan.is_interaction_edge(edge):
            continue
        source = edge.get("source")
        if isinstance(source, str) and source and source not in sources:
            sources.append(source)
    return sources


def upstream_wait_of(node_id: str, nodes: Iterable[Mapping], edges: Iterable,
                     waiting: Iterable[str] = ()) -> dict | None:
    """The node upstream of *node_id* that holds it back, the nearest, as
    ``{"nodeId", "name", "why"}`` (*why* :data:`SOURCE` or :data:`NO_CODE`),
    or None when none does. *nodes* are the dataflow's nodes as the rule
    reads them (:func:`canvas_of`), *edges* its connections, and *waiting* the
    nodes whose source waits. A node whose source waits is named for it, code
    or none."""
    by_id = {node["id"]: node for node in nodes}
    waits = set(waiting)
    seen = {node_id}
    level = [node_id]
    while level:
        above: list[str] = []
        for at in level:
            for source in _sources_into(edges, at):
                node = by_id.get(source)
                if node is None or source in seen:
                    continue
                seen.add(source)
                if source in waits:
                    return {"nodeId": source, "name": node["name"], "why": SOURCE}
                if node.get("runsCode") and not node.get("hasCode"):
                    return {"nodeId": source, "name": node["name"], "why": NO_CODE}
                above.append(source)
        level = above
    return None


def wait_reason(wait: Mapping) -> str:
    """Why a node *wait* holds back waits, in the rule's words."""
    return _REASONS[wait["why"]].format(name=wait["name"])
