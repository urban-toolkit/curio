"""The names a dataflow's texts call tables by, once an agent or a program
changed its connections.

A chart's or a map's document, a Map Editor's edit and a Data Export's part
call a table with no name of its own by its number, ``input_1``, among the
inputs of the node, or among what a Data Pool or a view above it was given. So
a connection taken out moves the numbers after it, and one drawn on a circle
that was left empty moves them back. The canvas has each text follow its table
as a person deletes a connection; the server does it here, by the canvas's own
code (``utils/references/followedNames.ts``, which
``common/autk_data_compiler.py`` runs in Node), so both write the same names,
``input_?`` for a table that went among them.

The server moves no connection to another circle: what names an input by its
circle, a node's code and its chips among them, stays as it is. Nor does it
read the outputs above: of a tuple, a list or a dict, which may hold several
tables, it does not know how many, so a name after one says so when a number
before it moves.

Agents write through ``agents/application/proposals/followed_names.py``, and a
program's change is ``services.change_dataflow``.
"""

from __future__ import annotations

import copy
import logging
import re
from typing import Callable, Optional

from utk_curio.backend.app.execution.code_references import ONE_FRAME_TYPES
from utk_curio.backend.app.execution.run_plan import directed_edges
from utk_curio.backend.app.execution.workflow_spec import input_slot
from utk_curio.common import autk_data_compiler

log = logging.getLogger(__name__)

#: What a node makes of its input, as far as names go, by the behavior its
#: template declares; ``kindOf`` in ``providers/flow/followedOnCanvas.ts``.
_KINDS = {
    "data-pool": "pool", "simple-vis": "view", "vega": "chart", "autk-grammar": "autark", "edit-features": "editor",
    "data-export": "export",
}
#: What may call a table by its number in the text of a node, by its kind: a
#: name a document types, not a chip, which names a circle; a layer that a Map
#: Editor's edits name, or an edit, which may name none; a Data Export's part.
_NUMBERED = {
    **dict.fromkeys(("chart", "autark"), re.compile(r"(?<!\[!! )input_\d")),
    "editor": re.compile(r"""["'](?:input_\d|op["'])"""),
    "export": re.compile(r"^input_\d|· part \d|^\s*\d+\s*$"),
}


def follow(was: dict, now: dict, kinds: Callable[[], dict], *, packages) -> list[str]:
    """Have the names in the texts of *now*, a dataflow whose connections were
    changed from *was*, follow their tables, in place, but for a text the
    change wrote itself. *kinds* gives the data type of each output there is,
    by its node (:func:`output_kinds`), and is asked only when a name may move.
    *packages* (the ``TemplateGrammars`` of the account whose dataflow it is)
    says what each node is. The nodes whose texts changed. Raises
    ``AutkCompileError`` when Node cannot say."""
    before, after = _edges(was), _edges(now)
    below = _with_those_below(_where_numbers_move(before, after), [*before, *after])
    if not below:
        return []
    nodes, held, kind_of = nodes_of(was), nodes_of(now), _kinds_of(packages)
    unwritten = [
        node_id for node_id, node in held.items()
        if node_id in below and node_id in nodes and texts_of(node) == texts_of(nodes[node_id])
        and _may_number(node, kind_of(node))
    ]
    if not unwritten:
        return []
    made = kinds()
    documents = {node_id for node_id, node in {**nodes, **held}.items() if kind_of(node) in ("chart", "autark")}
    followed = autk_data_compiler.follow_names(
        {"nodes": [_asked(node, kind_of) for node in nodes.values()], "edges": before},
        {"nodes": [_asked(node, kind_of) for node in held.values()], "edges": after},
        {edge["id"]: _tables(made.get(edge["source"]), edge["target"] in documents) for edge in (*before, *after)},
    )
    changed = [node_id for node_id in unwritten if followed.get(node_id)]
    for node_id in changed:
        text, node = followed[node_id], held[node_id]
        take_texts(node, {"content": text.get("code", node.get("content")), "metadata": {"widgets": text.get("widgets")}})
    return changed


def output_kinds(user, user_key: str, project_id: str, spec: dict) -> dict:
    """The data type of the output each node of *spec*, the dataflow
    *project_id* that *user_key* stores, last made, as the canvas of *user*
    opens with it, or with no *user* as everyone's does. It takes the
    dataflow's spec lock. {} when the outputs cannot be read."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.runs.reopen import last_results

    try:
        to = output_reads.shown_to(user, user_key, project_id)
        refs = last_results(to.owner, user_key, to.planned, spec, to.saved, stale=True, **to.terms)
    except Exception:  # noqa: BLE001 - outputs nobody read then: a name that may be of one of those says so
        log.exception("could not find the outputs of dataflow %s", project_id)
        return {}
    return {ref.node_id: str(ref.data_type or "") for ref in refs}


def nodes_of(flow: dict) -> dict:
    return {node["id"]: node for node in flow.get("nodes") or [] if isinstance(node, dict) and node.get("id")}


def texts_of(node: dict) -> tuple:
    """The texts of *node* a name of a table may stand in: its code or its document, and its widgets."""
    return node.get("content"), copy.deepcopy(_widgets(node))


def take_texts(node: dict, other: dict) -> None:
    """Give *node* the texts of *other*, the same node at another time."""
    node["content"] = other.get("content")
    if _widgets(other) is not None:
        node.setdefault("metadata", {})["widgets"] = copy.deepcopy(_widgets(other))


def _widgets(node: dict):
    metadata = node.get("metadata")
    return metadata.get("widgets") if isinstance(metadata, dict) else None


def _may_number(node: dict, kind: Optional[str]) -> bool:
    """Whether *node*, of the *kind*, may call a table by its number, in its code or its document, or in the value of its Part."""
    if kind not in _NUMBERED:
        return False
    texts = [node.get("content")] if kind != "export" else [
        widget.get("value", widget.get("default")) for widget in _widgets(node) or []
        if isinstance(widget, dict) and widget.get("name") == "part"
    ]
    return any(_NUMBERED[kind].search(text) for text in texts if isinstance(text, str))


def _edges(flow: dict) -> list[dict]:
    """The data connections of *flow*, each with the circle it feeds, but those of a node it does not hold, which go with it."""
    nodes = nodes_of(flow)
    return [
        {"id": str(edge["id"]), "source": edge["source"], "target": edge["target"], "slot": input_slot(edge)}
        for edge in directed_edges(flow.get("edges") or [])
        if edge.get("id") is not None and edge.get("source") in nodes and edge.get("target") in nodes
    ]


def _where_numbers_move(before: list, after: list) -> set:
    """The nodes whose inputs may count otherwise in *after* than in *before*: a
    connection went and none took its circle, or a new one is on a circle above another's."""
    had, kept = ({edge["id"] for edge in edges} for edges in (before, after))
    left = {(edge["target"], edge["slot"]) for edge in before if edge["id"] not in kept}
    drawn = {(edge["target"], edge["slot"]) for edge in after if edge["id"] not in had}
    return {target for target, _slot in left - drawn} | {
        target for target, slot in drawn - left for edge in after
        if edge["id"] in had and target == edge["target"] and slot < edge["slot"]
    }


def _with_those_below(targets: set, edges: list) -> set:
    """*targets*, and every node below one of them along *edges*."""
    found, pending = set(), list(targets)
    while pending:
        node_id = pending.pop()
        if node_id not in found:
            found.add(node_id)
            pending += [edge["target"] for edge in edges if edge["source"] == node_id]
    return found


def _kinds_of(packages) -> Callable[[dict], Optional[str]]:
    from utk_curio.backend.app.projects.template_grammars import VEGA_LITE

    def kind_of(node: dict) -> Optional[str]:
        declared = packages.node(node.get("type"))
        return "chart" if declared.grammar == VEGA_LITE else _KINDS.get(declared.behavior)

    return kind_of


def _asked(node: dict, kind_of) -> dict:
    """*node* as ``followNames`` takes it, with its texts when they matter."""
    kind = kind_of(node)
    return {"id": node["id"], "kind": kind, **({"code": node.get("content") or "", "widgets": _widgets(node)} if kind else {})}


def _tables(kind: Optional[str], document: bool) -> Optional[list]:
    """What an output of the data type *kind* holds, None as nobody read it: one
    table, one value, or, of a tuple, a list or a dict, what no type says. A
    *document* counts a connection that brought nothing yet as one table."""
    from utk_curio.backend.app.execution.node_exec import WRAPPER_KINDS

    if kind is None:
        return [None] if document else None
    return None if kind in WRAPPER_KINDS else [None if kind in ONE_FRAME_TYPES else True]
