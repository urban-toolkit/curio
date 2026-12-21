"""``view.select``: the View Analyst selects rows in a chart or a map, for everyone in the dataflow.

A selection is a list of values of the view's own key field, kept in the
node's ``metadata.sharedSelections`` under the view
(``collaboration/shared_selections.py``): the ``fields`` of a Vega-Lite
chart's point selection (#847), the ``selectFields`` of an Autark view
(#874), or the first field a view of another grammar names at a path its
template declares (``view.keyFields``). A node is a view when its template
declares one (``projects/template_grammars``); one that declares no key
fields takes no selection. A view whose selection names rows by their
position is refused. Each tab puts the entry into the view over its own rows;
only the asker's tab writes its tags, once.

The values come from the call (``values``), or from a condition read on the
view's data (``where``, ``top``) by the sandbox's read ``output.match``
(``projects/output_reads.output_match``). Which data: the asker's own results
when the dataflow's owner reads every dataset they read
(``run_text.RunText.may_read``, with the owner as the reader, over what the
asker's run on the server recorded), else the dataflow's saved output; with
neither, nothing changes. ``values`` are checked against the same data. A view
whose data only a browser holds takes ``values`` alone, from the owner's
agent, and they are not counted.

The change lands at once as the agent's change (``changes.land``), with no
lock and no wait, since it changes no node's code. Its Undo puts back the
entry the view held before (another agent's selection, or none), as a
person's change, while the view still holds the change's own.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Optional

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools as agents_tools
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.domain import agent_text, contracts, labels
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.collaboration import shared_selections

TOOL = "view.select"
#: What the call takes.
PARAMS = ("nodeId", "view", "layer", "values", "where", "top", "clear")
#: The comparisons ``where`` takes.
OPS = ("=", "!=", "<", "<=", ">", ">=", "in")
#: The orders ``top`` takes, the first its default.
ORDERS = ("largest", "smallest")
#: The most values a selection holds, and the most ``values``, an ``in``
#: list and ``top`` take.
MOST = shared_selections.MAX_VALUES
#: How many of a selection's values a line names.
NAMED = 3
#: Where the values come from: the asker's own results, the dataflow's
#: saved output, or the call alone, for a view whose data only a browser holds.
OWN, SAVED, UNCHECKED = "own", "saved", "unchecked"
#: The keys of a Vega-Lite spec that hold the specs of its views.
_VEGA_NESTS = ("layer", "concat", "hconcat", "vconcat", "spec")
#: The canvas mutation a selection's landing and its Undo note.
MUTATION = "node-selection-applied"


class _Refused(Exception):
    """Nothing changes: *text* says why, a refusal of the call's parameters
    when *params*."""

    def __init__(self, text: str, *, params: bool = False):
        super().__init__(text)
        self.text = text
        self.params = params


@dataclass(frozen=True)
class _Way:
    """What the call asks: ``values``, ``where``, ``top`` or ``clear``, with
    what it gives."""

    mode: str
    given: object = None


@dataclass(frozen=True)
class _View:
    """The view a selection goes into: its key in the node's selections, its
    name in words, its key field, the input its rows come from (None when only
    a browser holds them), a map's layer, by its table, and whether its rows
    are read as what reaches the node's input (a view of another grammar,
    whose node only a browser may draw)."""

    key: str
    name: str
    field: str
    part: Optional[int]
    layer: Optional[str] = None
    given: bool = False


@dataclass(frozen=True)
class _Source:
    """The data a selection's values come from (:data:`OWN`, :data:`SAVED` or
    :data:`UNCHECKED`), how it is read, the asker's own results when they are
    not it, and why it is the one."""

    kind: str
    read: object = None
    dataflow: Optional[str] = None
    own_read: object = None
    why: Optional[str] = None
    datasets: tuple = ()


# ── the call ─────────────────────────────────────────────────────────────────

def _scalar(value) -> bool:
    """Whether *value* can be compared with a column's values."""
    if isinstance(value, (str, bool)):
        return True
    return isinstance(value, (int, float)) and shared_selections.is_value(value)


def _once(values: list) -> list:
    """*values*, each once in their order, a text apart from a number."""
    seen: set = set()
    kept = []
    for value in values:
        key = (isinstance(value, str), value)
        if key not in seen:
            seen.add(key)
            kept.append(value)
    return kept


def _way(params: dict) -> _Way:
    """What the call asks, its parameters checked."""
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown:
        raise _Refused(agent_text.message("view-select.unknown-params", unknown=", ".join(unknown),
                                          keys=", ".join(PARAMS)), params=True)
    for name in ("view", "layer"):
        if params.get(name) is not None and not (isinstance(params[name], str) and params[name].strip()):
            raise _Refused(agent_text.message("view-select.name-not-text", where=name), params=True)
    given = [name for name in ("values", "where", "top") if params.get(name) is not None]
    if params.get("clear") not in (None, False):
        given.append("clear" if params["clear"] is True else "clear-invalid")
    if len(given) != 1 or given == ["clear-invalid"]:
        raise _Refused(agent_text.message("view-select.one-way"), params=True)
    if given == ["clear"]:
        return _Way("clear")
    if given == ["values"]:
        return _values(params["values"])
    if given == ["where"]:
        return _where(params["where"])
    return _top(params["top"])


def _values(raw) -> _Way:
    if not isinstance(raw, list) or not raw or not all(shared_selections.is_value(value) for value in raw):
        raise _Refused(agent_text.message("view-select.values-invalid", chars=shared_selections.MAX_VALUE_CHARS),
                       params=True)
    kept = _once(raw)
    if len(kept) > MOST:
        raise _Refused(agent_text.message("view-select.too-many", count=f"{len(kept):,}", most=f"{MOST:,}"),
                       params=True)
    return _Way("values", kept)


def _where(raw) -> _Way:
    ok = (isinstance(raw, dict) and set(raw) == {"column", "op", "value"} and isinstance(raw["column"], str)
          and raw["column"] != "" and raw["op"] in OPS)
    if ok and raw["op"] == "in":
        ok = isinstance(raw["value"], list) and len(raw["value"]) <= MOST and all(map(_scalar, raw["value"]))
    elif ok:
        ok = _scalar(raw["value"])
    if not ok:
        raise _Refused(agent_text.message("view-select.where-invalid", most=f"{MOST:,}"), params=True)
    return _Way("where", {"column": raw["column"], "op": raw["op"], "value": raw["value"]})


def _top(raw) -> _Way:
    n = raw.get("n") if isinstance(raw, dict) else None
    if isinstance(n, float) and n.is_integer():
        n = int(n)
    order = raw.get("order", ORDERS[0]) if isinstance(raw, dict) else None
    ok = (isinstance(raw, dict) and set(raw) <= {"column", "n", "order"} and isinstance(raw.get("column"), str)
          and raw["column"] != "" and isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= MOST
          and order in ORDERS)
    if not ok:
        raise _Refused(agent_text.message("view-select.top-invalid", most=f"{MOST:,}"), params=True)
    return _Way("top", {"column": raw["column"], "n": n, "order": order})


# ── the view ─────────────────────────────────────────────────────────────────

def _spec_of(node: dict, name: str) -> dict:
    """The node's spec, its chips read as placeholders."""
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    try:
        spec = json.loads(with_chip_placeholders(str(node.get("content") or "")))
    except ValueError:
        spec = None
    if not isinstance(spec, dict):
        raise _Refused(agent_text.message("view-select.spec-unreadable", node=name))
    return spec


def _vega_view(spec: dict, name: str) -> _View:
    """A Vega-Lite chart's view: its first point selection over fields, its
    views read in order (``layer``, the concatenations, a facet's or a
    repeat's ``spec``), the first field its key. A brush is never one."""
    stack = [spec]
    point = False
    while stack:
        unit = stack.pop()
        if not isinstance(unit, dict):
            continue
        for param in unit.get("params") if isinstance(unit.get("params"), list) else []:
            select = param.get("select") if isinstance(param, dict) else None
            kind = select if isinstance(select, str) else (select or {}).get("type") if isinstance(select, dict) else None
            if kind != "point":
                continue
            fields = select.get("fields") if isinstance(select, dict) else None
            if isinstance(fields, list) and fields and all(isinstance(f, str) and f for f in fields):
                return _View(shared_selections.NODE_VIEW, name, fields[0], 0)
            point = True
        nested = []
        for key in _VEGA_NESTS:
            value = unit.get(key)
            nested.extend(value if isinstance(value, list) else [value] if isinstance(value, dict) else [])
        stack.extend(reversed(nested))
    if point:
        raise _Refused(agent_text.message("view-select.by-position", view=name))
    raise _Refused(agent_text.message("view-select.no-point-selection", view=name))


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _table_named(ref) -> Optional[str]:
    """A table an Autark document names, its chip read as the table it stands
    for (``autkDocumentViews.ts``'s ``tableNamed``)."""
    import re

    if not isinstance(ref, str) or not ref.strip():
        return None
    chip = re.match(r"^\[!!\s*(.*?)\s*!!\]$", ref.strip())
    named = re.sub(r"^input\s+(\d+)$", r"input_\1", chip.group(1)) if chip else ref.strip()
    return named or None


def _part_of(table: Optional[str]) -> Optional[int]:
    """The input an Autark table is, ``input_<n>``; None for a table the
    document loads itself."""
    prefix = contracts.INPUT_TABLE_PREFIX
    if table and table.startswith(prefix) and table[len(prefix):].isdigit():
        return int(table[len(prefix):])
    return None


def _select_fields(entry) -> Optional[list]:
    fields = entry.get("selectFields") if isinstance(entry, dict) else None
    if isinstance(fields, list) and fields and all(isinstance(f, str) and f for f in fields):
        return fields
    return None


def _autark_view(spec: dict, name: str, params: dict) -> _View:
    """An Autark node's view: its one, else the one ``view`` names by its id;
    a plot's ``selectFields``, or those of the map's layer, the one ``layer``
    names when several can be selected."""
    views = [("map", entry) for entry in _as_list(spec.get("map"))] + [
        ("plot", entry) for entry in _as_list(spec.get("plot"))]
    if not views:
        raise _Refused(agent_text.message("view-select.no-views", node=name))
    key, view_name = shared_selections.NODE_VIEW, name
    kind, entry = views[0]
    if len(views) > 1:
        ids = [e.get("id") for _k, e in views if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"]]
        if not ids:
            raise _Refused(agent_text.message("view-select.views-have-no-ids", node=name))
        if params.get("view") not in ids:
            raise _Refused(agent_text.message("view-select.which-view", node=name, views=", ".join(map(repr, ids))),
                           params=True)
        kind, entry = next((k, e) for k, e in views if isinstance(e, dict) and e.get("id") == params["view"])
        key, view_name = params["view"], f"{name} ({params['view']})"
    if kind == "plot":
        fields = _select_fields(entry)
        if fields is None:
            raise _Refused(agent_text.message("view-select.no-select-fields", view=view_name))
        return _View(key, view_name, fields[0], _part_of(_table_named(entry.get("dataRef"))))
    layers = [ref for ref in _as_list(entry.get("layerRefs") if isinstance(entry, dict) else None)
              if _select_fields(ref) and _table_named(ref.get("dataRef"))]
    if not layers:
        raise _Refused(agent_text.message("view-select.no-select-fields", view=view_name))
    layer = layers[0]
    if len(layers) > 1:
        wanted = params.get("layer")
        layer = next((ref for ref in layers
                      if wanted is not None and wanted in (ref.get("title"), _table_named(ref.get("dataRef")))), None)
        if layer is None:
            named = [str(ref.get("title") or _table_named(ref.get("dataRef"))) for ref in layers]
            raise _Refused(agent_text.message("view-select.which-layer", view=view_name,
                                              layers=", ".join(map(repr, named))), params=True)
    table = _table_named(layer.get("dataRef"))
    return _View(key, view_name, _select_fields(layer)[0], _part_of(table), table)


def _declared_view(spec: dict, name: str, paths: tuple[str, ...]) -> _View:
    """A view of another grammar: the first field of the first list of
    fields its document holds at a path its template declares, over the rows
    of the node's first input."""
    from utk_curio.backend.app.projects.template_grammars import key_fields_at

    found = key_fields_at(spec, paths)
    if not found:
        raise _Refused(agent_text.message("view-select.no-declared-field", view=name, paths=", ".join(paths)))
    return _View(shared_selections.NODE_VIEW, name, found[0][0], 0, given=True)


def _view(user_key: str, node: dict, name: str, params: dict) -> _View:
    """The view of *node* the call selects in: one its template declares
    (``view``), a Vega-Lite chart's and an Autark node's read as their
    grammars name their selections, any other's at the paths its declaration
    names. A declaration that names no key fields takes no selection."""
    from utk_curio.backend.app.projects import dashboard_payload
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars, draws_with_vega_lite

    packages = TemplateGrammars.for_account(user_key)
    declared = packages.node(node.get("type")).view
    if declared is None:
        raise _Refused(agent_text.message("view-select.not-a-view", node=name), params=True)
    if not declared:
        raise _Refused(agent_text.message("view-select.no-key-fields", view=name))
    if draws_with_vega_lite(node.get("type"), packages):
        return _vega_view(_spec_of(node, name), name)
    if dashboard_payload._is_autark_node(node, packages):
        return _autark_view(_spec_of(node, name), name, params)
    return _declared_view(_spec_of(node, name), name, declared)


# ── whose data ───────────────────────────────────────────────────────────────

def _owner_of(asker, project_id: str):
    """Whether *asker* owns the dataflow, and its owner: a hosted guest's own
    copy, which has no dataflow row, is the guest's."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    if project is None:
        return True, asker
    return access.agents_role(asker, project) == access.OWNER, project.owner


def _name_of(user) -> str:
    return str(getattr(user, "name", None) or getattr(user, "username", None) or "")


def _part_name(ref, index: int) -> Optional[str]:
    """The stored output *ref* holds for the input *index* of a view: a
    bundle's part, else its own for the first."""
    if not isinstance(ref, dict):
        return None
    if ref.get("dataType") == "outputs" and isinstance(ref.get("data"), list):
        parts = ref["data"]
        ref = parts[index] if 0 <= index < len(parts) and isinstance(parts[index], dict) else None
        names = node_outputs.output_names(ref) if ref is not None else []
    else:
        names = node_outputs.output_names(ref) if index == 0 else []
    return names[0] if len(names) == 1 else None


def _owner_reads(asker, owner, user_key: str, dataflow: str, name: str):
    """Whether the dataflow's owner reads every dataset and collection the
    asker's run that made *name* read, as ``run_text`` lets a member read a
    run's text: True, False with those the owner does not read, or None when
    no run of the asker's on the server recorded what it read."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.runs.models import DataflowRun, DataflowRunStep
    from utk_curio.backend.extensions import db

    step = (db.session.query(DataflowRunStep).join(DataflowRun, DataflowRun.id == DataflowRunStep.run_id)
            .filter(DataflowRun.project_id == dataflow, DataflowRun.user_id == getattr(asker, "id", None),
                    DataflowRunStep.output_path == name)
            .order_by(DataflowRun.created_at.desc()).first())
    try:
        read = json.loads(step.reads) if step is not None and step.reads else None
    except ValueError:
        read = None
    if not isinstance(read, dict) or not isinstance(read.get("datasets"), list) or not isinstance(
            read.get("collections"), list):
        return None, ()
    text = run_text.RunText(owner, store_key=user_key, dataflow_id=dataflow)
    ran_by = run_text.key_of(asker)
    if text.may_read({"reads": read}, ran_by=ran_by):
        return True, ()
    unread = [str(i) for i in read["datasets"]
              if not text.may_read({"reads": {"datasets": [i], "collections": []}}, ran_by=ran_by)]
    unread += [str(i) for i in read["collections"]
               if not text.may_read({"reads": {"datasets": [], "collections": [i]}}, ran_by=ran_by)]
    return False, tuple(unread)


def _source(user_key: str, project_id: str, spec: dict, node_id: str, view: _View, who: dict) -> _Source:
    """The data the values come from (the module's docstring). *who* holds
    the asker, whether they own the dataflow, the owner, and their names."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.projects.repositories import NotFoundError

    asker = who["asker"]
    try:
        shown = output_reads.node_output(asker, user_key, project_id, spec, node_id, given=view.given)
    except NotFoundError:
        raise _Refused(agent_text.message("mint.no-saved-spec")) from None
    if shown.role == "browser" or view.part is None:
        return _Source(UNCHECKED)
    name = _part_name(shown.ref, view.part)
    if name is None:
        raise _Refused(agent_text.message("view-select.no-data", view=view.name))
    read = output_reads.output_read(asker, shown.dataflow, name, sign_in=None)
    if not read.own:
        return _Source(SAVED, read, shown.dataflow, why="no-own")
    if who["owns"]:
        return _Source(OWN, read, shown.dataflow, why="owner")
    readable, datasets = _owner_reads(asker, who["owner"], user_key, shown.dataflow, name)
    if readable:
        return _Source(OWN, read, shown.dataflow, why="readable")
    why = "unknown" if readable is None else "unreadable"
    saved = output_reads.node_output(None, user_key, project_id, spec, node_id, given=view.given)
    saved_name = _part_name(saved.ref, view.part) if saved.role != "browser" else None
    if saved_name is None:
        if why == "unknown":
            raise _Refused(agent_text.message("view-select.own-unknown-no-saved", name=who["name"], view=view.name,
                                              owner=who["owner_name"]))
        raise _Refused(agent_text.message("view-select.own-unreadable-no-saved", name=who["name"], view=view.name,
                                          datasets=_named(list(datasets)), owner=who["owner_name"]))
    return _Source(SAVED, output_reads.output_read(asker, saved.dataflow, saved_name, sign_in=None), saved.dataflow,
                   own_read=read, why=why, datasets=datasets)


# ── the words ────────────────────────────────────────────────────────────────

def _shown_value(value) -> str:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, str) else str(value)


def _named(values: list, total: Optional[int] = None) -> str:
    """The first :data:`NAMED` of *values*, and how many more: of *total*
    when given, *values* being its first."""
    shown = ", ".join(_shown_value(value) for value in values[:NAMED])
    more = (len(values) if total is None else total) - min(len(values), NAMED)
    if more <= 0:
        return shown
    return agent_text.message("view-select.and-more", values=shown, more=f"{more:,}")


def _source_words(source: _Source, who: dict) -> str:
    if source.kind == OWN:
        return agent_text.message("view-select.source-own", name=who["name"])
    return agent_text.message("view-select.source-saved")


def _picked(way: _Way, view: _View, values: list, source: _Source, who: dict) -> str:
    """The line that says what was selected, from which data."""
    named = _named(values)
    if source.kind == UNCHECKED:
        return agent_text.message("view-select.picked-unchecked", count=f"{len(values):,}", field=view.field,
                                  values=named, view=view.name)
    words = _source_words(source, who)
    if way.mode == "where":
        given = way.given["value"]
        shown = f"({_named(given)})" if way.given["op"] == "in" else _shown_value(given)
        return agent_text.message("view-select.picked-where", condition=f"{way.given['column']} {way.given['op']} "
                                  f"{shown}", source=words, field=view.field, values=named)
    if way.mode == "top":
        return agent_text.message("view-select.picked-top", n=f"{way.given['n']:,}", order=way.given["order"],
                                  column=way.given["column"], source=words, field=view.field, values=named)
    return agent_text.message("view-select.picked-values", count=f"{len(values):,}", field=view.field,
                              source=words, values=named)


def _tied(way: _Way, view: _View, values: list, tie: dict) -> Optional[str]:
    """The line that says a top's cut falls in a tie (the match's ``tie``,
    ``matches.py``): the value of the last row it took, the values of the
    key field past the cut whose rows hold it too, which only the data's row
    order left out, counted to more than :data:`MOST`, then the ``where`` on
    that value that takes the top's *values* and the tie whole, offered only
    when it takes exactly those (the match's ``exact``) and a selection holds
    them all; else why none is. None when the match names no tie."""
    count = tie.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        return None
    named = [value for value in tie.get("values") or [] if shared_selections.is_value(value)]
    column, at = way.given["column"], _shown_value(tie.get("at"))
    if not named:
        left = agent_text.message("view-select.tied-too-long", chars=shared_selections.MAX_VALUE_CHARS)
    elif count > MOST:
        left = agent_text.message("view-select.and-many-more", values=", ".join(map(_shown_value, named[:NAMED])))
    else:
        left = _named(named, count)
    line = agent_text.message(
        "view-select.picked-top-tied", column=column, at=at, field=view.field, values=left, s="" if count == 1 else "s",
        count=agent_text.message("view-select.more-than", most=f"{MOST:,}") if count > MOST else f"{count:,}")
    if len(values) + count > MOST:
        then = agent_text.message("view-select.tied-too-many", most=f"{MOST:,}")
    elif tie.get("exact") is True:
        then = agent_text.message("view-select.tied-where", column=column, at=at,
                                  op=">=" if way.given["order"] == "largest" else "<=")
    else:
        then = agent_text.message("view-select.tied-no-where", column=column, at=at)
    return f"{line} {then}"


def _why(source: _Source, who: dict) -> Optional[str]:
    """The line that says why the values come from that data."""
    if source.why == "owner":
        return agent_text.message("view-select.why-owner", name=who["name"])
    if source.why == "readable":
        return agent_text.message("view-select.why-readable", name=who["name"], owner=who["owner_name"])
    if source.why == "no-own":
        return agent_text.message("view-select.why-no-own", name=who["name"])
    if source.why == "unreadable":
        return agent_text.message("view-select.why-unreadable", name=who["name"], owner=who["owner_name"],
                                  datasets=_named(list(source.datasets)))
    if source.why == "unknown":
        return agent_text.message("view-select.why-unknown", name=who["name"])
    return None


# ── the match ────────────────────────────────────────────────────────────────

def _refusal_of(refused, view: _View, words: str) -> str:
    """The sandbox's refusal of a match, in the agents' words."""
    meta = refused.meta if isinstance(refused.meta, dict) else {}
    named = meta.get("column") if isinstance(meta.get("column"), str) else view.field
    column = labels.fit(named, 80)
    code = refused.code
    if code == "too-many":
        count = meta.get("count")
        return agent_text.message("view-select.too-many", count=f"{count:,}" if isinstance(count, int) else str(count),
                                  most=f"{MOST:,}")
    if code == "no-column" and named == view.field:
        return agent_text.message("view-select.no-key-column", view=view.name, field=view.field, source=words)
    if code == "no-column":
        return agent_text.message("view-select.no-column", column=column, source=words)
    if code == "two-columns":
        return agent_text.message("view-select.two-columns", column=column, source=words)
    if code == "not-comparable":
        return agent_text.message("view-select.not-comparable", column=column, source=words)
    if code == "key-not-comparable":
        return agent_text.message("view-select.key-not-comparable", view=view.name, field=view.field, source=words)
    if code == "key-too-long":
        return agent_text.message("view-select.key-too-long", field=view.field, source=words,
                                  chars=shared_selections.MAX_VALUE_CHARS)
    if code == "not-a-table":
        return agent_text.message("view-select.not-a-table", source=words, view=view.name)
    if code == "not-found":
        return agent_text.message("view-select.no-data", view=view.name)
    return agent_text.message("view-select.read-failed", source=words, view=view.name, status=refused.status)


def _matched(way: _Way, view: _View, source: _Source, who: dict) -> tuple[list, Optional[int], dict]:
    """The values the call selects, read on *source*'s data, how many of
    them the asker's view holds, None when that could not be read, and the
    tie at a top's cut, the match's ``tie``, empty when it names none."""
    from utk_curio.backend.app.projects import output_reads

    words = _source_words(source, who)
    account = output_reads.reader_account(who["asker"], source.dataflow)
    try:
        found = output_reads.output_match(source.read, {"field": view.field, way.mode: way.given}, account=account)
    except output_reads.MatchRefused as refused:
        raise _Refused(_refusal_of(refused, view, words)) from None
    values = [value for value in found.get("values") or [] if shared_selections.is_value(value)]
    if way.mode == "values" and found.get("missingCount"):
        raise _Refused(agent_text.message("view-select.values-not-held", count=f"{found['missingCount']:,}",
                                          field=view.field, source=words,
                                          missing=_named(list(found.get("missing") or []))))
    if not values:
        raise _Refused(agent_text.message("view-select.none-match", source=words, view=view.name))
    if len(values) > MOST:
        raise _Refused(agent_text.message("view-select.too-many", count=f"{len(values):,}", most=f"{MOST:,}"))
    tie = found.get("tie") if way.mode == "top" and isinstance(found.get("tie"), dict) else {}
    if source.own_read is None:
        return values, len(values), tie
    try:
        held = output_reads.output_match(source.own_read, {"field": view.field, "values": values}, account=account)
    except output_reads.MatchRefused:
        return values, None, tie
    return values, len(held.get("values") or []), tie


# ── mint, land, undo ─────────────────────────────────────────────────────────

def mint(user_key: str, project_id: str, loop_ctx: dict, req: dict):
    """``view.select``'s checks, then the change lands as the agent's change
    (:func:`land`). Returns the tool's ``(status, text, card)``."""
    try:
        return _mint(user_key, project_id, loop_ctx, req)
    except _Refused as refused:
        if refused.params:
            return agents_tool_rounds._refuse_params(refused.text)
        return "refused", refused.text, None


def _mint(user_key: str, project_id: str, loop_ctx: dict, req: dict):
    from utk_curio.backend.app.execution.node_names import template_labels

    params = req.get("params") or {}
    way = _way(params)
    node_id = agents_tools._resolve_node_id(loop_ctx.get("target"), params)
    if not node_id:
        raise _Refused(agent_text.message("tools.no-node-id"), params=True)
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        raise _Refused(agent_text.message("mint.no-saved-spec"))
    node = agents_changes._node(spec, node_id)
    if node is None:
        raise _Refused(agent_text.message("tools.node-not-in-spec", node_id=repr(node_id)), params=True)
    name = labels.node_label(node, templates=template_labels(user_key, project_id))
    if way.mode == "clear":
        return _mint_clear(user_key, project_id, loop_ctx, spec, node, name, params)
    view = _view(user_key, node, name, params)
    asker = loop_ctx.get("asker") or askers.person()
    owns, owner = _owner_of(asker, project_id)
    who = {"asker": asker, "owns": owns, "owner": owner, "name": _name_of(asker), "owner_name": _name_of(owner)}
    source = _source(user_key, project_id, spec, node_id, view, who)
    if source.kind == UNCHECKED:
        if not owns:
            raise _Refused(agent_text.message("view-select.browser-not-owner", view=view.name,
                                              owner=who["owner_name"]))
        if way.mode != "values":
            raise _Refused(agent_text.message("view-select.browser-values-only", view=view.name))
        values, shown, tie = list(way.given), None, {}
    else:
        values, shown, tie = _matched(way, view, source, who)
    lines = [_picked(way, view, values, source, who)]
    tied = _tied(way, view, values, tie) if tie else None
    if tied:
        lines.append(tied)
    why = _why(source, who)
    if why:
        lines.append(why)
    if source.kind != UNCHECKED:
        lines.append(agent_text.message("view-select.shown-unknown", name=who["name"]) if shown is None else
                     agent_text.message("view-select.shown-all", name=who["name"], count=f"{shown:,}")
                     if shown == len(values) else
                     agent_text.message("view-select.shown-some", name=who["name"], shown=f"{shown:,}",
                                        count=f"{len(values):,}"))
    # Only the tab that asked writes the view's tags, and only while it edits
    # the dataflow; an editing tab of the asker's (on the guest account, of
    # their sign-in) stands for it.
    if not agents_room.a_tab_of_the_asker(project_id, loop_ctx):
        lines.append(agent_text.message("view-select.tags-stay", name=who["name"]))
    summary = agent_text.message("view-select.summary", count=f"{len(values):,}", view=view.name)
    part = {"tool": TOOL, "summary": summary, "view": view.key, "field": view.field, "count": len(values),
            "source": source.kind}
    entry = {"field": view.field, "values": values, **({"layer": view.layer} if view.layer else {}),
             **_agent_fields(user_key, spec, loop_ctx)}
    landing = {"tool": TOOL, "summary": summary, "nodeId": node_id, "view": view.key, "viewName": view.name,
               "entry": entry, "lines": lines}
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)


def _agent_fields(user_key: str, spec: dict, loop_ctx: dict) -> dict:
    """What an entry says of the agent that selected and who asked it."""
    attachment_id = loop_ctx.get("attachment_id")
    record = attachments.get_attachment(spec, attachment_id) if attachment_id else None
    fields = {"asker": dict(agents_room.asker_of(loop_ctx).asked_by)}
    if record is not None:
        fields.update({"agent": agents_changes._agent_name(user_key, record), "coord": str(record.get("coord") or ""),
                       "attachmentId": str(attachment_id)})
    return {key: value for key, value in fields.items() if value}


def _mint_clear(user_key: str, project_id: str, loop_ctx: dict, spec: dict, node: dict, name: str, params: dict):
    """``clear``: the agent's selection in the view ``view`` names, else in the
    node's one view, else the one the node holds, taken off."""
    held = shared_selections.entries(node.get("metadata"))
    wanted = params.get("view")
    key = (wanted if wanted in held else shared_selections.NODE_VIEW if shared_selections.NODE_VIEW in held
           else next(iter(held)) if len(held) == 1 else None)
    view_name = name if key in (None, shared_selections.NODE_VIEW) else f"{name} ({key})"
    if key is None and len(held) > 1:
        raise _Refused(agent_text.message("view-select.which-view", node=name, views=", ".join(map(repr, held))),
                       params=True)
    if key is None:
        raise _Refused(agent_text.message("view-select.nothing-to-clear", view=view_name))
    entry = held[key]
    lines = [agent_text.message("view-select.cleared", agent=entry.get("agent") or entry.get("coord") or "",
                                count=f"{len(entry['values']):,}", field=entry["field"], view=view_name)]
    summary = agent_text.message("view-select.summary-cleared", view=view_name)
    part = {"tool": TOOL, "summary": summary, "view": key, "field": entry["field"], "count": 0, "source": None}
    landing = {"tool": TOOL, "summary": summary, "nodeId": node["id"], "view": key, "viewName": view_name,
               "entry": None, "lines": lines}
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)


def _put(node: dict, view: str, entry: Optional[dict]) -> None:
    """Put *entry* in *node* as the selection of *view*, or take the view's
    selection off for None, an empty map of selections taken off too."""
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else None
    if entry is None:
        held = metadata.get(shared_selections.KEY) if metadata is not None else None
        if isinstance(held, dict):
            held.pop(view, None)
            if not held:
                metadata.pop(shared_selections.KEY, None)
        return
    if metadata is None:
        metadata = node["metadata"] = {}
    held = metadata.get(shared_selections.KEY)
    if not isinstance(held, dict):
        held = metadata[shared_selections.KEY] = {}
    held[view] = copy.deepcopy(entry)


def _now() -> str:
    from utk_curio.backend.app.common import record_clock

    return record_clock.utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def land(user_key: str, project_id: str, loop_ctx: dict, spec: dict, proposal: dict, part: dict):
    """``view.select``, landed: the view's selection written into its node of
    *spec*, the dataflow the mint read, as the agent's change, in one write
    with a point of the history of its own, every entry through
    ``shared_selections.capped``. A node removed meanwhile takes nothing."""
    attachment_id = loop_ctx.get("attachment_id")
    node_id, view = proposal["nodeId"], proposal["view"]
    node = agents_changes._node(spec, node_id)
    before = shared_selections.entries(node.get("metadata")).get(view)
    change = agents_changes.new_change(TOOL, proposal["summary"], nodeId=node_id, view=view, before=before,
                                       after=None)
    if proposal["entry"] is not None:
        try:
            change["after"] = shared_selections.capped({**proposal["entry"], "changeId": change["changeId"],
                                                        "at": _now()})
        except shared_selections.EntryRefused:
            return "refused", agent_text.message("view-select.entry-refused", most=f"{MOST:,}",
                                                 kb=shared_selections.MAX_ENTRY_BYTES // 1000), None
    _put(node, view, change["after"])
    put_back = agents_changes.keep(spec, attachment_id, change)
    written = dataflow_docs.write(user_key, project_id, spec, agents_changes.actor(user_key, spec, loop_ctx, "apply"),
                                  point={"kind": history.AGENT, "what": ""}, on_refused=lambda _gone: put_back(),
                                  standing=(node_id,))
    if written.refused:
        return "refused", agent_text.message("change.node-removed-meanwhile", node_id=repr(node_id)), None
    agents_changes.landed(loop_ctx, change, {"kind": MUTATION, "nodeId": node_id, "view": view,
                                             "changeId": change["changeId"]})
    lines = list(proposal["lines"])
    words = (agent_text.message("change.selection-written", view=proposal["viewName"], lines=" ".join(lines))
             if change["after"] is not None else
             agent_text.message("change.selection-cleared", view=proposal["viewName"], lines=" ".join(lines)))
    return agents_changes.LANDED, words, agents_changes.card(part, change, lines)


def undo(user_key: str, project_id: str, attachment_id: str, change: dict, by: dict, label: str) -> list[dict]:
    """Put back the selection the view held before the change (another
    agent's, or none), as a person's change, through
    ``shared_selections.capped``. Refused, with nothing changed, when the view
    holds other than what the change wrote, naming who changed it."""
    spec = agents_spec_reads._live_spec_or_404(user_key, project_id)
    node = agents_changes._node(spec, change["nodeId"])
    if node is None:
        raise AgentServiceError("the node of this selection is not on the canvas any more; nothing was undone.", 409)
    if shared_selections.entries(node.get("metadata")).get(change["view"]) != change.get("after"):
        raise agents_changes._refused(agents_changes._last_by(user_key, project_id, change["nodeId"]), "selection")
    before = change.get("before")
    _put(node, change["view"], shared_selections.capped(before) if before is not None else None)
    dataflow_docs.write(user_key, project_id, spec, agents_spec_reads._person(user_key, "undo"),
                        point={"kind": history.EDIT, "what": label, "by": by})
    return [{"kind": MUTATION, "nodeId": change["nodeId"], "view": change["view"], "changeId": change["changeId"]}]
