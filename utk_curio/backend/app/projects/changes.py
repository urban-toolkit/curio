"""What a program's change makes of a dataflow (``POST /api/projects/<id>/changes``).

A program sends parts of the dataflow as it read them (``from``) and as it
wants them (``to``). Pure: values in, values out.
"""

from __future__ import annotations

import json
from typing import Any

from utk_curio import shipped
from utk_curio.backend.app.collaboration import doc_mapping
from utk_curio.backend.app.collaboration.doc_mapping import KEYED_LISTS, MISSING
from utk_curio.backend.app.collaboration.history import KEPT_BY_A_PUT_BACK, HistoryError
from utk_curio.backend.app.execution.run_plan import is_interaction_edge
from utk_curio.backend.app.execution.workflow_spec import input_slot
from utk_curio.backend.app.projects.scenarios import scenario_conflicts

#: What a change leaves as the dataflow holds it, as a version put back does.
LEFT_ALONE = doc_mapping.OUTSIDE_THE_DOC | KEPT_BY_A_PUT_BACK
#: Where a node stands on the canvas, and its size there.
PLACE = frozenset({"x", "y", "width", "height", "minimized", "minimizedWidth", "minimizedHeight"})


def landed(was: Any, wanted: Any, now: dict) -> dict:
    """The dataflow *now* with what *wanted* changes in *was*: only the parts
    *wanted* holds. Refused whole: 409 when someone changed one of them after
    *was* was read, 400 when it is no change a dataflow can take."""
    if not isinstance(was, dict) or not isinstance(wanted, dict) or "dataflow" in wanted:
        raise HistoryError("Send the parts of spec.dataflow as you read them (from) and as you want them (to).")
    flow, stale = dict(now), []
    for name, value in wanted.items():
        if name in LEFT_ALONE or value == was.get(name, MISSING):
            continue
        parts = (was.get(name, MISSING), value, now.get(name, MISSING))
        if name in KEYED_LISTS:
            flow[name] = list(_merged(*(_by_id(name, part) for part in parts), stale, name).values())
        else:
            flow[name] = _merged(*parts, stale, name)
    if stale:
        raise HistoryError("Nothing was changed. The dataflow holds something else by now, so read it again: "
                           f"{', '.join(stale)}", 409)
    known = _format_errors(now)
    wrong = [error for error in _format_errors(flow) if error not in known] or _loose_ends(flow, now)
    if not doc_mapping.mappable(flow):
        wrong.append("nodes: a node has a field that is not a node's, such as widgets outside its metadata")
    if wrong:
        raise HistoryError(f"Nothing was changed. {'; '.join(wrong)}")
    return flow


def rewires(was: Any, wanted: Any) -> bool:
    """Whether the change may take a connection out or draw one: it holds
    other connections, or a node goes, and its connections with it."""
    was, wanted = (part if isinstance(part, dict) else {} for part in (was, wanted))
    had, kept = (
        {str(node.get("id")) for node in nodes if isinstance(node, dict)} if isinstance(nodes, list) else set()
        for nodes in (was.get("nodes"), wanted.get("nodes"))
    )
    return was.get("edges") != wanted.get("edges") or not had <= kept


def _by_id(name: str, entries: Any) -> dict:
    keyed = [] if entries is MISSING else doc_mapping._keyed(entries, "id")
    if keyed is None:
        raise HistoryError(f"{name}: send a list, each entry with an id of its own.")
    return dict(keyed)


def _merged(was: Any, wanted: Any, now: Any, stale: list[str], *path: str) -> Any:
    """*now* with what *wanted* changes in *was*, each part that *now* holds
    neither way named in *stale*."""
    if wanted == was or wanted == now:
        return now
    if isinstance(was, dict) and isinstance(wanted, dict) and isinstance(now, dict):
        out = {key: _merged(*(part.get(key, MISSING) for part in (was, wanted, now)), stale, *path, key)
               for key in {**now, **wanted}}
        return {key: value for key, value in out.items() if value is not MISSING}
    if wanted is MISSING and path[0] == "nodes" and len(path) == 2:
        # A node only moved or resized since it was read still goes.
        was, now = ({key: value for key, value in node.items() if key not in PLACE} for node in (was, now))
    if now != was:
        stale.append("/".join(path))
    return wanted


def _format_errors(dataflow: dict) -> list[str]:
    """Where *dataflow* breaks the dataflow format (``docs/TRILL-SPEC.md``), or
    its scenarios are ones no save takes."""
    from jsonschema import Draft202012Validator

    schema = json.loads(shipped.path("docs/schemas/trill.v1.json").read_text(encoding="utf-8"))
    errors = []
    for error in Draft202012Validator({**schema["$defs"]["dataflowBase"], "$defs": schema["$defs"]}).iter_errors(dataflow):
        path = list(error.absolute_path)
        if len(path) > 1 and path[0] in KEYED_LISTS:
            path[1] = dataflow[path[0]][path[1]]["id"]
        # The reason ends the message, after a value that can be a whole node's code.
        errors.append(f"{'/'.join(map(str, path))}: {error.message[-300:]}")
    return errors + scenario_conflicts({"dataflow": dataflow})


def _loose_ends(flow: dict, now: dict) -> list[str]:
    """The connections *flow* adds to *now* that no canvas would draw."""
    nodes, edges = {node["id"] for node in flow.get("nodes", [])}, flow.get("edges", [])
    inputs = [(edge.get("target"), input_slot(edge)) for edge in edges if not is_interaction_edge(edge)]
    wrong = []
    for edge in edges:
        if edge in now.get("edges", []):
            continue
        if not {edge.get("source"), edge.get("target")} <= nodes:
            wrong.append(f"edges/{edge['id']}: it joins a node the dataflow does not have")
        elif not is_interaction_edge(edge) and inputs.count((edge["target"], input_slot(edge))) > 1:
            wrong.append(f"edges/{edge['id']}: its input has a connection already")
    return wrong
