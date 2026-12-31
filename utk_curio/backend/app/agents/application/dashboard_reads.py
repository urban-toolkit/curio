"""``dashboard.read``: the dataflow's dashboard as its page shows it, read
from the dataflow as it is now and the outputs saved with it. Nothing runs
and nothing is written.

Each tile is a pinned node (``projects/dashboard_payload.py``): its title and
kind, the widgets it shows as controls with their values and whether a viewer
may change them (``runs/viewer.py``, ``READ_ONLY_WIDGET_KINDS``), its place
and size or that the page lays it out, the nodes whose outputs it draws, each
saved with the dataflow or computed as the page opens (on the server, or in
the visitor's browser), and why the page cannot carry it, when it cannot.

On a hosted guest's own copy of a dataflow, a saved output stands for a node
the copy makes as the dataflow does, as its dashboard's runs read it
(``viewer.made_as_saved``); the guest's own new dataflow saves none.
"""

from __future__ import annotations

import json

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.domain import agent_text, labels
from utk_curio.backend.app.execution.code_references import normalize_widgets

#: A tile's place and size as a node holds them, each pair given whole, with
#: the words the read gives them.
_PAIRS = (
    ("place", ("dashboardX", "dashboardY"), ("x", "y")),
    ("size", ("dashboardWidth", "dashboardHeight"), ("width", "height")),
)
#: Where a tile's data comes from: the output the dataflow saved, else the
#: run of the node that makes it, by its role (``run_plan.node_role``).
SAVED, ON_THE_SERVER, IN_THE_BROWSER = "saved", "computed on the server", "computed in the browser"


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _pairs(node: dict) -> dict:
    """The tile's place and size, each as the node holds the pair, else
    ``automatic``: the page lays it out."""
    out = {}
    for word, fields, names in _PAIRS:
        given = all(_number(node.get(field)) for field in fields)
        out[word] = {name: node[field] for name, field in zip(names, fields)} if given else "automatic"
    return out


def _controls(node: dict, read_only) -> list[dict]:
    """The widgets of a pinned node, which its tile shows as controls: each
    one's value and whether a viewer may change it on the page."""
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    controls = []
    for widget in normalize_widgets(metadata.get("widgets")):
        control = {"widget": widget["name"], "type": widget.get("type")}
        if isinstance(widget.get("label"), str) and widget["label"].strip():
            control["label"] = widget["label"]
        control["value"] = widget.get("value", widget.get("default"))
        control["viewersChange"] = widget.get("type") not in read_only
        controls.append(control)
    return controls


def _saved_node_ids(user_key: str, project_id: str, spec: dict, person) -> set:
    """The nodes whose output the dashboard of *project_id* draws as saved:
    the dataflow's saved outputs, or on a hosted guest's own copy those of
    the dataflow it copies, in its owner's store, that the copy makes as it
    does."""
    from utk_curio.backend.app.projects import services, visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.extensions import db

    source = visitor_copies.own_copy_source(person, project_id) if person is not None else None
    if source is not None and visitor_copies.is_new(project_id):
        return set()
    if source is None:
        _spec, readable, _missing = services._saved_outputs(user_key, project_id)
        return {ref.node_id for ref in readable}
    copied = db.session.get(Project, source)
    if copied is None:
        return set()
    owner_key = services._owner_user_dir_key(copied)
    saved_spec, readable, _missing = services._saved_outputs(owner_key, source)
    holding = viewer.made_as_saved(owner_key, source, saved_spec, spec) if saved_spec else set()
    return {ref.node_id for ref in readable if ref.node_id in holding}


def read(spec: dict, *, user_key: str, project_id: str, reader=None) -> tuple[str, str]:
    """``dashboard.read`` of *spec*, the dataflow *project_id* that
    *user_key* stores, as it is now, for *reader*, else the request's
    account. ``("ok", its JSON)``: every tile, in the dataflow's order."""
    from utk_curio.backend.app.execution.node_names import template_labels
    from utk_curio.backend.app.execution.run_plan import node_role
    from utk_curio.backend.app.projects import dashboard_payload
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
    from utk_curio.backend.app.runs.viewer import READ_ONLY_WIDGET_KINDS

    packages = TemplateGrammars.for_account(user_key)
    templates = template_labels(user_key, project_id)
    nodes = [n for n in (spec.get("dataflow") or {}).get("nodes") or [] if isinstance(n, dict) and n.get("id")]
    by_id = {node["id"]: node for node in nodes}
    pinned = [node for node in nodes if dashboard_payload.is_pinned(node)]
    saved = _saved_node_ids(user_key, project_id, spec, reader or askers.person()) if pinned else set()
    tiles = []
    for node in pinned:
        tile = {
            "nodeId": node["id"],
            "title": labels.node_label(node, templates=templates),
            "kind": labels.node_label({"type": node.get("type")}, templates=templates),
        }
        controls = _controls(node, READ_ONLY_WIDGET_KINDS)
        if controls:
            tile["controls"] = controls
        tile.update(_pairs(node))
        sources = []
        for source_id in sorted(dashboard_payload.tile_source_node_ids(spec, [node["id"]], packages)):
            if source_id in saved:
                where = SAVED
            elif node_role(by_id[source_id], None, packages) == "browser":
                where = IN_THE_BROWSER
            else:
                where = ON_THE_SERVER
            sources.append({"nodeId": source_id, "data": where})
        if sources:
            tile["drawsFrom"] = sources
        if dashboard_payload.tile_loads_its_own_data(node, packages):
            tile["cannotCarry"] = agent_text.message("dashboard-read.loads-own-data")
        tiles.append(tile)
    return "ok", json.dumps({"tiles": tiles}, ensure_ascii=False)
