"""``view.select``: an agent selects rows in a chart or a map, for everyone in the dataflow.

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

A map whose tiles people select takes their ids in ``values``, for whoever may
ask the agent, and nothing is read for them (``view_tiles.py``). A map nobody
has written is one when a photo reaches its input, whose one row is read.

The values come from the call (``values``), or from a condition read on the
view's data (``where``, ``top``) by the sandbox's read ``output.match``
(``projects/output_reads.output_match``). Which data: the dataflow's last
results, whoever ran them, else its saved output
(``node_outputs.for_everyone``); with neither, nothing changes.
``values`` are checked against the same data. A view whose data only a browser
holds takes ``values`` alone, from the owner's agent, and they are not
counted.

``problems`` selects the lines in the problems of a network, by their kinds, as
``network.check`` finds them (:func:`_mint_problems`): the lines are found again
on the data the check reads, so a selection of thousands is one short call.
With ``tool`` inside it, they are the lines in the rows a package's tool lists
(:func:`_mint_rows_of_a_tool`).

A layer of a map that a Map Editor feeds is read as the map draws it before
any run, from the Map Editor's stored input with the edits its code holds
(``networks.ask``), and from the map's stored rows when that cannot be. A
selection in a map is kept under the table a tab reads the layer by, which a
chip left in the document stands for (``networks.document_views``).

The change lands at once as the agent's change (``changes.land``), with no
lock and no wait, since it changes no node's code. Its Undo puts back the
entry the view held before (another agent's selection, or none), as a
person's change, while the view still holds the change's own.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, replace
from typing import Optional

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import networks
from utk_curio.backend.app.agents.application import node_outputs
from utk_curio.backend.app.agents.application import package_calls
from utk_curio.backend.app.agents.application import run_tools as agents_run_tools
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application import tool_rounds as agents_tool_rounds
from utk_curio.backend.app.agents.application import tools as agents_tools
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.application.errors import Refused as _Refused
from utk_curio.backend.app.agents.application.proposals import changes as agents_changes
from utk_curio.backend.app.agents.application.proposals import view_tiles
from utk_curio.backend.app.agents.domain import agent_text, labels
from utk_curio.backend.app.agents.domain import networks as domain_networks
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.collaboration import history
from utk_curio.backend.app.collaboration import shared_selections

TOOL = "view.select"
#: What the call takes.
PARAMS = ("nodeId", "view", "layer", "values", "where", "top", "problems", "clear")
#: The comparisons ``where`` takes.
OPS = ("=", "!=", "<", "<=", ">", ">=", "in")
#: The orders ``top`` takes, the first its default.
ORDERS = ("largest", "smallest")
#: What ``problems`` takes, each optional.
_OF_PROBLEMS = {"kinds", "tolerance", "key"}
#: The most values a selection holds, and the most ``values``, an ``in``
#: list and ``top`` take.
MOST = shared_selections.MAX_VALUES
#: How many of a selection's values a line names.
NAMED = 3
#: Where the values come from: the dataflow's last results, its saved output,
#: or the call alone, for a view whose data only a browser holds.
LAST, SAVED, UNCHECKED = "last", "saved", "unchecked"
#: The keys of a Vega-Lite spec that hold the specs of its views.
_VEGA_NESTS = ("layer", "concat", "hconcat", "vconcat", "spec")
#: The canvas mutation a selection's landing and its Undo note.
MUTATION = "node-selection-applied"
#: The sandbox's refusals of a match that name the call or the view's key
#: field: any other says that the data could not be read.
_OF_THE_CALL = ("no-column", "two-columns", "not-comparable", "key-not-comparable", "too-many", "key-too-long")


@dataclass(frozen=True)
class _Way:
    """What the call asks: ``values``, ``where``, ``top``, ``problems`` or
    ``clear``, with what it gives; for the ``problems`` of a package's *tool*,
    its contract, with what its own call would ask (``asked``) and the
    ``kinds`` of row, every one when empty."""

    mode: str
    given: object = None
    tool: Optional[agents_tools.PackageTool] = None


@dataclass(frozen=True)
class _View:
    """The view a selection goes into: its key in the node's selections, its
    name in words, its key field (None while it names none), the input its
    rows come from (None when only a browser holds them), a map's layer, by
    its table, whether its rows are read as what reaches the node's input (a
    view of another grammar, whose node only a browser may draw), the *table*
    an Autark view reads, as its document names it (:meth:`on`), and whether
    its map draws the document Curio starts it with (*starter*,
    ``dashboard_payload.draws_a_starter``)."""

    key: str
    name: str
    field: Optional[str]
    part: Optional[int]
    layer: Optional[str] = None
    given: bool = False
    table: Optional[networks.Table] = None
    #: Set for a map whose tiles people select, which has no rows to read.
    tiles: Optional[view_tiles.TilePicks] = None
    starter: bool = False

    def on(self, one_tables: list) -> _View:
        """This view with its table named as a tab names it, *one_tables*
        saying which of the node's inputs are one table
        (``networks.one_tables``)."""
        if self.table is None:
            return self
        name = self.table.settled(one_tables)
        return replace(self, part=networks.part_of(name), layer=name if self.layer is not None else None)


@dataclass(frozen=True)
class _Source:
    """The data a selection's values come from (:data:`LAST`, :data:`SAVED` or
    :data:`UNCHECKED`): but for the last of these, the stored outputs *found* for
    everyone (``node_outputs.ForEveryone``), none held with *kind* None, and
    the sandbox's answer to a match on those held, ``match(held, ask)``."""

    kind: Optional[str]
    found: Optional[node_outputs.ForEveryone] = None
    match: object = None
    whole: bool = False  # the view's whole input, in which the sandbox finds its table (:func:`_gathered`)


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


def _way(params: dict, loop_ctx: dict) -> _Way:
    """What the call asks in the run *loop_ctx* is of, its parameters
    checked."""
    unknown = sorted(str(key) for key in set(params) - set(PARAMS))
    if unknown and "problems" in params and set(unknown) <= _OF_PROBLEMS:
        raise _not_problems()
    if unknown:
        raise _Refused(agent_text.message("view-select.unknown-params", unknown=", ".join(unknown),
                                          keys=", ".join(PARAMS)), params=True)
    for name in ("view", "layer"):
        if params.get(name) is not None and not (isinstance(params[name], str) and params[name].strip()):
            raise _Refused(agent_text.message("view-select.name-not-text", where=name), params=True)
    given = [name for name in ("values", "where", "top", "problems") if params.get(name) is not None]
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
    if given == ["top"]:
        return _top(params["top"])
    problems = params["problems"]
    if isinstance(problems, dict) and problems.get("tool") not in (None, networks.TOOL):
        return _rows_of_a_tool(problems, loop_ctx)
    return _problems({key: value for key, value in problems.items() if key != "tool"}
                     if isinstance(problems, dict) else problems)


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


def _problems(raw) -> _Way:
    kinds = raw.get("kinds") if isinstance(raw, dict) else None
    ok = isinstance(raw, dict) and set(raw) <= _OF_PROBLEMS and (kinds is None or (
        isinstance(kinds, list) and kinds != [] and all(kind in domain_networks.KINDS for kind in kinds)))
    try:
        asked = networks.lines_asked(raw) if ok else None
    except networks.Refused:
        asked = None
    if asked is None:
        raise _not_problems()
    return _Way("problems", {**asked, **({} if kinds is None else {"kinds": kinds})})


def _rows_of_a_tool(raw: dict, loop_ctx: dict) -> _Way:
    """The rows of a package's tool the ``problems`` *raw* name: one of the
    tools the run's ``view.select`` says it takes (``run_tools.for_chat``),
    ``kinds`` of its rows, the ``key`` that names each line and the tool's own
    parameters, checked as a call of it is."""
    held = {contract.id: contract for contract in getattr(agents_run_tools.of_run(loop_ctx)[TOOL], "listing", ())}
    contract = held.get(raw["tool"]) if isinstance(raw["tool"], str) else None
    if contract is None and held:
        raise _Refused(agent_text.message("view-select.which-tool", tools=", ".join(held)), params=True)
    if contract is None:
        raise _Refused(agent_text.message("view-select.no-such-tool"), params=True)
    kinds, its_own = raw.get("kinds"), contract.tool.rows.kinds
    if kinds is not None and not its_own:
        raise _Refused(agent_text.message("view-select.no-kinds-of-a-tool", tool=contract.id), params=True)
    if kinds is not None and not (isinstance(kinds, list) and kinds and all(kind in its_own for kind in kinds)):
        raise _Refused(agent_text.message("view-select.kinds-of-a-tool", tool=contract.id, kinds=", ".join(its_own)),
                       params=True)
    with package_calls.in_its_words(contract):
        asked = package_calls.asked_of(
            contract, {key: value for key, value in raw.items() if key not in ("tool", "kinds")}, ("key",))
    return _Way("problems", {"asked": asked, "kinds": list(dict.fromkeys(kinds or ()))}, contract)


def _not_problems() -> _Refused:
    """The refusal of ``problems`` that are not as the check takes them, or of
    what goes inside them given beside them."""
    return _Refused(agent_text.message(
        "view-select.problems-invalid", kinds=", ".join(domain_networks.KINDS), least=networks.LEAST_TOLERANCE,
        most=networks.MOST_TOLERANCE), params=True)


# ── the view ─────────────────────────────────────────────────────────────────

def _spec_of(node: dict, name: str) -> dict:
    """The node's spec, its chips read as placeholders, empty when nobody has
    written one: the spec Curio starts a chart with declares no selection."""
    from utk_curio.backend.app.execution.autk_spec_kind import is_unwritten
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    if is_unwritten(node.get("content")):
        return {}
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
    keyless = (_View(shared_selections.NODE_VIEW, name, None, 0),)
    if point:
        raise _Refused(agent_text.message("view-select.by-position", view=name), keyless=keyless)
    raise _Refused(agent_text.message("view-select.no-point-selection", view=name), keyless=keyless)


def _one_view(views: list, wanted: Optional[str], name: str) -> tuple:
    """``(key, name, view)``: the only one of *views*, those of the node *name*,
    else the one *wanted* names by its id."""
    if len(views) == 1:
        return shared_selections.NODE_VIEW, name, views[0]
    ids = [one.id for one in views if one.id]
    if not ids:
        raise _Refused(agent_text.message("view-select.views-have-no-ids", node=name))
    if wanted not in ids:
        raise _Refused(agent_text.message("view-select.which-view", node=name, views=", ".join(map(repr, ids))),
                       params=True)
    return wanted, f"{name} ({wanted})", next(one for one in views if one.id == wanted)


def _autark_view(workflow, node: dict, name: str, params: dict, one_tables: Optional[list]) -> _View:
    """An Autark node's view: its one, else the one ``view`` names by its id;
    a plot's ``selectFields``, or those of the map's layer, the only one
    ``layer`` may mean when several can be selected (``layers_meant``), each
    table as it is written, or with *one_tables* as a tab reads it."""
    from utk_curio.sandbox.util.map_layers import layers_meant

    views = networks.document_views(workflow, next(one for one in workflow.nodes if one.id == node["id"]))
    if views is None:
        raise _Refused(agent_text.message("view-select.spec-unreadable", node=name))
    if not views:
        raise _Refused(agent_text.message("view-select.no-views", node=name))
    key, view_name, view = _one_view(views, params.get("view"), name)
    drawn = [table for table in view.tables if table.name or view.kind == "plot"]
    tables = [table for table in drawn if table.fields]
    # A map whose tiles people select takes their ids, but where the call names
    # one of its layers that takes a selection of its rows.
    tiles = view_tiles.on_map(_spec_of(node, name), key)
    if tiles is not None and not (tables and params.get("layer")):
        return _View(key, view_name, view_tiles.FIELD, None, tiles=tiles)

    def called(one):
        return one.written if one_tables is None else one.settled(one_tables)

    def of(table) -> _View:
        return _View(key, view_name, next(iter(table.fields), None), networks.part_of(table.name),
                     table.name if view.kind == "map" else None, table=table)

    if not tables:
        meant = layers_meant(drawn, params.get("layer"), called)[0] or drawn
        raise _Refused(agent_text.message("view-select.no-select-fields", view=view_name),
                       keyless=tuple(map(of, meant)))
    if len(tables) == 1:
        return of(tables[0])
    meant, names = layers_meant(tables, params.get("layer"), called)
    if len(set(map(called, meant))) != 1:
        raise _Refused(agent_text.message("view-select.which-layer", view=view_name,
                                          layers=", ".join(map(repr, names))), params=True)
    return of(meant[0])


def _declared_view(spec: dict, name: str, paths: tuple[str, ...]) -> _View:
    """A view of another grammar: the first field of the first list of
    fields its document holds at a path its template declares, over the rows
    of the node's first input."""
    from utk_curio.backend.app.projects.template_grammars import key_fields_at

    found = key_fields_at(spec, paths)
    view = _View(shared_selections.NODE_VIEW, name, found[0][0] if found else None, 0, given=True)
    if not found:
        raise _Refused(agent_text.message("view-select.no-declared-field", view=name, paths=", ".join(paths)),
                       keyless=(view,))
    return view


def _view(user_key: str, workflow, node: dict, name: str, params: dict, one_tables: Optional[list] = None) -> _View:
    """The view of *node*, one of the dataflow *workflow*
    (``workflow_spec.parse_workflow_dict``), the call selects in: one its
    template declares (``view``), a Vega-Lite chart's and an Autark node's
    read as their grammars name their selections, any other's at the paths
    its declaration names. A declaration that names no key fields takes no
    selection. The layer a selection was kept under is found with the node's
    *one_tables* (``networks.one_tables``)."""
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
        if dashboard_payload.draws_a_starter(node, packages):
            # Of the documents Curio starts a map with, only a photo's takes a
            # selection, and it is of the photo's tiles.
            return _View(shared_selections.NODE_VIEW, name, view_tiles.FIELD, None,
                         tiles=view_tiles.TilePicks(None), starter=True)
        return _autark_view(workflow, node, name, params, one_tables)
    return _declared_view(_spec_of(node, name), name, declared)


# ── whose data ───────────────────────────────────────────────────────────────
#
# Who asks, and whose results everyone in the dataflow may see something of,
# are ``node_outputs.who_asks`` and ``node_outputs.for_everyone``, which
# ``network.check`` asks too.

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


def _drawn(user_key: str, project_id: str, spec: dict, workflow, node_id: str, view: _View, who: dict):
    """What the map draws of the layer *view* before any run, for each Map
    Editor that may bring it, in order (:class:`_Source`): its stored input
    with the edits its code holds. One whose code does not read brings
    none."""
    if view.layer is None:
        return
    drawn = networks.map_of(user_key, project_id, workflow, next(one for one in workflow.nodes if one.id == node_id))
    for feed in drawn.feeds_of([view.table]) if drawn is not None else ():
        if feed.reading is None or feed.reading.get("problem"):
            continue

        def match(held, ask, feed=feed):
            return networks.ask(workflow, who, drawn, feed, [view.table], held, {"match": ask})

        found = networks.for_everyone(user_key, project_id, spec, who, feed)
        yield _Source(found.kind, found, match)


def _gathered(user_key: str, project_id: str, spec: dict, workflow, node_id: str, view: _View, who: dict):
    """The *whole* stored input of *view*, when only the page's count says which
    table there it shows (``networks.ask``): below a Data Pool, whose first tab
    a chart draws, or below a view, an input of which may hold several tables."""
    from utk_curio.backend.app.execution.code_references import ONE_FRAME_TYPES
    from utk_curio.sandbox.util.stored_inputs import POOL_TABS

    own, chart = networks.Feed(node_id), view.table is None
    found = networks.for_everyone(user_key, project_id, spec, who, own)
    ref = found.held.ref if found.held is not None else {}
    inputs = [] if chart or len(workflow.input_slots(node_id)) > 1 else ref.get("data") or []
    several = all(one.get("path") for one in inputs) and any(one.get("dataType") not in ONE_FRAME_TYPES for one in inputs)
    if ref.get("dataType") != POOL_TABS and not several:
        return None

    def match(held, ask):
        drawn = networks.DrawnMap(node_id, None, 1, (own,))
        return networks.ask(workflow, who, drawn, own, None if chart else [view.table], held, {"match": ask, "firstTab": chart})

    return _Source(found.kind, found, match, whole=True)


def _stored(user_key: str, project_id: str, spec: dict, workflow, node_id: str, view: _View, who: dict):
    """``(view, source)``: the view, an Autark one's table named as a tab names
    it, and the stored outputs that hold its rows (the module's docstring)."""
    from utk_curio.backend.app.projects import output_reads

    asker = who["asker"]
    shown = output_reads.node_output(asker, user_key, project_id, spec, node_id, given=view.given)
    drawn_by_a_browser = shown.role == "browser"
    if view.table is not None:
        ref = (output_reads.node_input(asker, user_key, project_id, spec, node_id) if drawn_by_a_browser else shown).ref
        view = view.on(networks.one_tables(workflow, node_id, ref))
        if view.part is None and shown.ref is None and not drawn_by_a_browser:
            # Nothing has reached the input that the layer's chip is of.
            view = replace(view, part=networks.part_of(view.table.one))
    if not drawn_by_a_browser and (whole := _gathered(user_key, project_id, spec, workflow, node_id, view, who)):
        return view, whole
    if drawn_by_a_browser or view.part is None:
        return view, _Source(UNCHECKED)

    def output_for(person):
        return shown if person is asker else output_reads.node_output(
            person, user_key, project_id, spec, node_id, given=view.given)

    def names_of(ref) -> list:
        name = _part_name(ref, view.part)
        return [] if name is None else [name]

    def match(held, ask):
        [read] = held.reads
        return output_reads.output_match(read, ask, account=output_reads.reader_account(asker, held.dataflow, read))

    found = node_outputs.for_everyone(who, output_for, names_of)
    return view, _Source(found.kind, found, match)


def _no_rows(found: node_outputs.ForEveryone, view: _View, who: dict) -> str:
    """Why no stored rows are read for everyone, *found* holding none."""
    if found.private is not None:
        return agent_text.message("view-select.private-no-saved", name=who["name"], view=view.name,
                                  owner=who["owner_name"])
    return agent_text.message("view-select.no-data", view=view.name)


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


def _source_words(source: _Source) -> str:
    if source.kind == LAST:
        return agent_text.message("view-select.source-last")
    return agent_text.message("view-select.source-saved")


def _picked(way: _Way, view: _View, values: list, source: _Source) -> str:
    """The line that says what was selected, from which data."""
    named = _named(values)
    if source.kind == UNCHECKED:
        return agent_text.message("view-select.picked-unchecked", count=f"{len(values):,}", field=view.field,
                                  values=named, view=view.name)
    words = _source_words(source)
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
    if code in ("not-found", "layer-not-here"):
        return agent_text.message("view-select.no-data", view=view.name)
    return agent_text.message("view-select.read-failed", source=words, view=view.name, status=refused.status)


def _matched(way: _Way, view: _View, source: _Source) -> tuple:
    """``(values, shown, tie, layer)``: the values the call selects, read on
    *source*'s data; how many of them the asker's view holds, None when that
    could not be read; the tie at a top's cut, the match's ``tie``, empty when
    it names none; and the table a tab reads the layer by, when the read
    names it. No values, with nothing read, for a view that names no key field
    (:func:`_and_then`). Raises ``output_reads.MatchRefused`` when the sandbox
    refuses the match."""
    if view.field is None:
        return [], None, {}, None
    words = _source_words(source)
    found = source.match(source.found.held, {"field": view.field, way.mode: way.given})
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
    return values, _shown_of(view, source, values), tie, found.get("layer")


def _shown_of(view: _View, source: _Source, values: list) -> Optional[int]:
    """How many of *values*, read on *source*'s data, the asker's view holds,
    None when that could not be read."""
    from utk_curio.backend.app.projects import output_reads

    if source.found.private is None:
        return len(values)
    try:
        held = source.match(source.found.private, {"field": view.field, "values": values})
    except output_reads.MatchRefused:
        return None
    return len(held.get("values") or [])


def _read(user_key: str, project_id: str, spec: dict, workflow, node_id: str, view: _View, way: _Way,
          who: dict) -> tuple:
    """``(view, source, values, shown, tie)``: what the call selects in *view*
    and where it was read: what a map draws of the layer now, else the
    view's stored rows (:func:`_drawn`, :func:`_stored`), or the call's own
    values when only a browser holds the rows."""
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.projects.repositories import NotFoundError

    def refused_as(refused, source) -> _Refused:
        return _Refused(_refusal_of(refused, view, _source_words(source)))

    kept_back = None
    try:
        for source in _drawn(user_key, project_id, spec, workflow, node_id, view, who):
            if source.found.held is None:
                kept_back = kept_back or source.found
                continue
            try:
                values, shown, tie, layer = _matched(way, view, source)
            except output_reads.MatchRefused as refused:
                if refused.code in _OF_THE_CALL:
                    raise refused_as(refused, source) from None
                continue
            return replace(view, layer=layer), source, values, shown, tie
        view, source = _stored(user_key, project_id, spec, workflow, node_id, view, who)
    except NotFoundError:
        raise _Refused(agent_text.message("mint.no-saved-spec")) from None
    if source.kind == UNCHECKED:
        if not who["owns"]:
            raise _Refused(agent_text.message("view-select.browser-not-owner", view=view.name,
                                              owner=who["owner_name"]))
        if way.mode != "values":
            raise _Refused(agent_text.message("view-select.browser-values-only", view=view.name))
        return view, source, list(way.given), None, {}
    if source.found.held is None:
        # The map has none of its own yet, but a Map Editor above it does.
        raise _Refused(_no_rows(kept_back if kept_back and source.found.private is None else source.found, view, who))
    try:
        values, shown, tie, _layer = _matched(way, view, source)
    except output_reads.MatchRefused as refused:
        raise refused_as(refused, source) from None
    return view, source, values, shown, tie


def _and_then(refused: _Refused, read) -> _Refused:
    """*refused*, and what the same call would be refused for next, once the
    view names its key field: the one refusal *read* gives, with nothing
    matched, for every view the call may mean. *refused* alone when it is
    for something else, or when *read* takes one of them."""
    then = set()
    for view in refused.keyless:
        try:
            read(view)
            return refused
        except _Refused as again:
            then.add(again.text)
    if len(then) != 1:
        return refused
    return _Refused(agent_text.message("view-select.refused-again", first=refused.text, then=then.pop()))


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
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.common import redaction

    params = req.get("params") or {}
    way = _way(params, loop_ctx)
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
    if way.tool is not None:
        with package_calls.in_its_words(way.tool):
            return _mint_rows_of_a_tool(user_key, project_id, loop_ctx, spec, params, way)
    if way.mode == "problems":
        return _mint_problems(user_key, project_id, loop_ctx, spec, params, way)
    workflow = parse_workflow_dict(spec)
    who = node_outputs.who_asks(loop_ctx, project_id)

    def read(view: _View) -> tuple:
        return _read(user_key, project_id, spec, workflow, node_id, view, way, who)

    try:
        view = _view(user_key, workflow, node, name, params)
    except _Refused as refused:
        raise _and_then(refused, read) from None
    if view.starter:
        view = replace(view, tiles=_tiles_of_its_photo(user_key, project_id, loop_ctx, spec, node_id, view))
    if view.tiles is not None:
        return _mint_tiles(user_key, project_id, loop_ctx, spec, node_id, view, way)
    view, source, values, shown, tie = read(view)
    keys = askers.saved_key_values(askers.keys_account(user_key, who["asker"]))
    values, tie = redaction.redact_tree(values, keys), redaction.redact_tree(tie, keys)
    lines = [_picked(way, view, values, source)]
    tied = _tied(way, view, values, tie) if tie else None
    if tied:
        lines.append(tied)
    return _mint_rows(user_key, project_id, loop_ctx, spec, node_id, view, source, values, shown, who, lines)


def _mint_problems(user_key: str, project_id: str, loop_ctx: dict, spec: dict, params: dict, way: _Way):
    """The lines in the problems of the network the call names, in the map that
    draws them. ``networks.find`` reads them as the check does, so they are the
    lines it counts, whatever else that map selects and whether or not a Map
    Editor feeds it. For an agent that holds the check alone."""
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.common import redaction

    if networks.TOOL not in loop_ctx["granted"]:
        raise _Refused(agent_text.message("view-select.no-check"))
    named = networks.named_by(user_key, project_id, loop_ctx, spec, params)
    node_id = _map_of(named)
    asked = way.given if params.get("layer") is None else {**way.given, "layer": params["layer"]}
    found = networks.find(user_key, project_id, loop_ctx, spec, named, {"problems": asked}, _of_the_field(named))
    answer = redaction.redact_tree(found.answer, found.keys)
    view, source = _in_its_map(parse_workflow_dict(spec), named, found, answer)
    kinds = [kind for kind in domain_networks.KINDS if kind in way.given.get("kinds", domain_networks.KINDS)]
    if not answer["picked"]:
        raise _Refused(agent_text.message("view-select.no-problems", view=view.name, tolerance=answer["tolerance"],
                                          kinds=", ".join(map(domain_networks.name, kinds))))
    words = _source_words(source)
    values = [value for value in answer["values"] if shared_selections.is_value(value)]
    if not values:
        raise _Refused(agent_text.message("view-select.none-match", source=words, view=view.name))
    counts = domain_networks.by_kind({kind: answer["counts"][kind] for kind in kinds})
    lines = [agent_text.message("view-select.picked-problems", count=f"{answer['picked']:,}", counts=counts,
                                tolerance=answer["tolerance"], source=words, field=view.field, values=_named(values))]
    if len(values) != answer["picked"]:
        lines.append(agent_text.message("view-select.problems-values", count=f"{len(values):,}", field=view.field))
    return _mint_rows(user_key, project_id, loop_ctx, spec, node_id, view, source, values,
                      _shown_of(view, source, values), found.who, lines)


def _map_of(named: networks.Named) -> str:
    """The node of the map that draws the lines *named* names. Refused for the
    lines of a Map Editor no map shows."""
    if named.drawn.node_id is None:
        raise _Refused(agent_text.message("network.no-map", editor=named.name))
    return named.drawn.node_id


def _of_the_field(named: networks.Named):
    """What words the sandbox's refusal of the field the map of *named* selects
    its lines by, which it names as ``column``; None for any other."""
    from utk_curio.backend.app.projects import output_reads

    def words(_feed, code: str, meta: dict) -> Optional[str]:
        if not isinstance(meta.get("column"), str):
            return None
        by = _View(shared_selections.NODE_VIEW, named.name_of(named.drawn.node_id), meta["column"], None)
        return _refusal_of(output_reads.MatchRefused(400, code, "", meta), by,
                           agent_text.message("view-select.source-lines"))

    return words


def _in_its_map(workflow, named: networks.Named, found: networks.Found, read: dict) -> tuple:
    """``(view, source)``: the view of the map *named* names that draws the
    lines *found* read, by the layer and the workspace *read* gives, and what a
    selection in it reads of the same stored outputs. Refused for a map that
    selects those lines by no field, and for one of several without an id."""
    node_id = named.drawn.node_id
    name = named.name_of(node_id)
    table = named.drawn.table_of(read["layer"], read.get("workspace"))
    if table is None or not table.fields:
        raise _Refused(agent_text.message("view-select.no-select-fields", view=name))
    views = networks.document_views(workflow, next(one for one in workflow.nodes if one.id == node_id))
    if len(views) > 1 and not table.view:
        raise _Refused(agent_text.message("view-select.map-has-no-id", node=name))
    key, view_name = _one_view(views, table.view, name)[:2]

    def match(held, ask):
        return networks.ask(workflow, found.who, named.drawn, found.feed, [table], held, {"match": ask})

    return (_View(key, view_name, table.fields[0], networks.part_of(table.name), read["layer"], table=table),
            _Source(found.results.kind, found.results, match))


def _mint_rows_of_a_tool(user_key: str, project_id: str, loop_ctx: dict, spec: dict, params: dict, way: _Way):
    """The lines in the rows a package's tool lists of the lines the call
    names, of the kinds it asks for, in the map that draws them
    (:func:`select_lines`). The tool finds them again
    (``package_calls.find_lines``)."""
    from utk_curio.common import redaction

    contract, asked, kinds = way.tool, way.given["asked"], way.given["kinds"]
    named = networks.named_by(user_key, project_id, loop_ctx, spec, params)
    view = named.name_of(_map_of(named))
    found = package_calls.find_lines(user_key, project_id, loop_ctx, contract, spec, named, asked,
                                     package_calls.function_of(contract, asked, picks=kinds))
    answer = redaction.redact_tree(found.answer["answer"], found.keys)
    package_calls.raise_its_refusal(answer)
    of_kinds = ", ".join(kinds or contract.tool.rows.kinds) or contract.tool.rows.name
    if not answer["places"]:
        raise _Refused(agent_text.message("view-select.no-rows-of-a-tool", tool=contract.id, view=view, kinds=of_kinds))

    def says(count: str, source: str, field: str, values: str) -> str:
        return agent_text.message("view-select.picked-rows-of-a-tool", tool=contract.id, kinds=of_kinds, count=count,
                                  source=source, field=field, values=values)

    return select_lines(user_key, project_id, loop_ctx, spec, named, found, asked, answer["places"], says)


def select_lines(user_key: str, project_id: str, loop_ctx: dict, spec: dict, named: networks.Named,
                 found: networks.Found, asked: dict, rows: list, says, of: Optional[dict] = None):
    """The lines a package's tool gave by their *rows*, places among the lines
    it was handed, which *found* read as its call *asked*, selected in the map
    that draws them. The layer they are of and the values the map selects them
    by are read again (``at_rows`` in ``sandbox/reads/networks.py``). *says*
    words which lines they are, handed how many, where they were read, the
    field they are selected by and its values; *of* is as
    :func:`_mint_rows` takes it."""
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.common import redaction

    node_id = _map_of(named)
    answer = redaction.redact_tree(networks.again(named, found, {"rows": {
        "layer": named.layer, "key": asked.get("key"), "rows": rows}}, _of_the_field(named)), found.keys)
    view, source = _in_its_map(parse_workflow_dict(spec), named, found, answer)
    values = [value for value in answer["values"] if shared_selections.is_value(value)]
    return _mint_picked(user_key, project_id, loop_ctx, spec, node_id, view, source, values, answer["picked"], says,
                        found.who, _shown_of(view, source, values) if values else 0, of,
                        networks.changed_since(user_key, project_id, spec, named, found))


def select_rows(user_key: str, project_id: str, loop_ctx: dict, spec: dict, node: dict, name: str, params: dict,
                gave, rows: list, says, of: dict):
    """The *rows* a package's tool gave of what the node *name* gave
    (``package_calls.Gave``), selected in the view of it *params* name, as
    :func:`select_lines` selects lines. Refused when the view draws other
    rows than those the tool was handed: once the node gave something else,
    and in a layer that never drew them, which the refusal of a view that
    names no key field says too (:func:`_and_then`)."""
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.common import redaction

    workflow = parse_workflow_dict(spec)
    changed = package_calls.changed_since(user_key, project_id, node["id"], gave)

    def drawing(view: _View) -> tuple:
        """``(view, source, why)``: *view* with its rows, and *why* they are
        others by now. Refused when it never drew those the tool was handed."""
        view, source = _stored(user_key, project_id, spec, workflow, node["id"], view, gave.who)
        same = not source.whole and node_outputs.files_of(source.found) == node_outputs.files_of(gave.results)
        why = None if same else changed(spec)
        if not same and why is None:
            raise _Refused(agent_text.message("view-select.draws-other-rows", view=view.name, node=name), params=True)
        return view, source, why

    try:
        view, source, why = drawing(_view(user_key, workflow, node, name, params))
    except _Refused as refused:
        raise _and_then(refused, drawing) from None
    if why is not None:
        raise _Refused(why)
    try:
        values, shown, _tie, _layer = _matched(_Way("places", rows), view, source)
    except output_reads.MatchRefused as refused:
        raise _Refused(_refusal_of(refused, view, _source_words(source))) from None
    values = redaction.redact_tree(values, gave.keys)
    return _mint_picked(user_key, project_id, loop_ctx, spec, node["id"], view, source, values, len({*rows}), says,
                        gave.who, shown, of, changed)


def _mint_picked(user_key: str, project_id: str, loop_ctx: dict, spec: dict, node_id: str, view: _View, source: _Source,
                 values: list, picked: int, says, who: dict, shown: Optional[int], of: Optional[dict], changed):
    """The *picked* rows a package's tool gave, by the *values* they hold, as
    :func:`_mint_rows` selects them, unless the node holds another document
    than *spec*'s as they land, or *changed* says that the rows are others."""
    words = _source_words(source)
    if not values:
        raise _Refused(agent_text.message("view-select.none-match", source=words, view=view.name))
    lines = [says(f"{picked:,}", words, view.field, _named(values))]
    if len(values) != picked:
        lines.append(agent_text.message("view-select.problems-values", count=f"{len(values):,}", field=view.field))

    def unless(now: dict) -> Optional[str]:
        its, was = (agents_changes._node(one, node_id).get("content") for one in (now, spec))
        return changed(now) if its == was else agent_text.message("change.changed-meanwhile", node_id=repr(node_id))

    return _mint_rows(user_key, project_id, loop_ctx, spec, node_id, view, source, values, shown, who, lines, of, unless)


def _mint_rows(user_key: str, project_id: str, loop_ctx: dict, spec: dict, node_id: str, view: _View, source: _Source,
               values: list, shown: Optional[int], who: dict, lines: list, of: Optional[dict] = None, unless=None):
    """*values*, picked on *source*'s data, selected in *view* of the node
    *node_id*: *lines* says which, and this adds why not from the results only
    the asker reads, when there are some, how many of them the asker's view
    shows (*shown*) and whether their tags follow. *of* is what the card says
    of a package's tool that selects them (``package_changes.card_of``), and
    *unless* why they do not land after all (``changes.as_it_is_now``)."""
    if source.found is not None and source.found.private is not None:
        lines.append(agent_text.message("view-select.why-private", name=who["name"]))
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
    of = of or {"tool": TOOL}
    summary = of.get("summary") or agent_text.message(
        "view-select.summary", count=f"{len(values):,}", view=view.name)
    part = {**of, "summary": summary, "view": view.key, "field": view.field, "count": len(values),
            "source": source.kind}
    entry = {"field": view.field, "values": values, **({"layer": view.layer} if view.layer else {}),
             **_agent_fields(user_key, spec, loop_ctx)}
    landing = {"tool": of["tool"], "kind": agents_changes.SELECTION, "summary": summary, "nodeId": node_id,
               "view": view.key, "viewName": view.name, "entry": entry, "lines": lines, "unless": unless}
    return agents_changes.land(user_key, project_id, loop_ctx, spec, landing, part)


def _tiles_of_its_photo(user_key: str, project_id: str, loop_ctx: dict, spec: dict, node_id: str,
                        view: _View) -> view_tiles.TilePicks:
    """The tiles people select on the map *view*, which nobody has written: those
    of the photo that reaches the node's input for the asker, a table of one
    row, at the zoom that row gives, as the starter reads it
    (``utils/autkDefaultSpec.ts``).
    Refused with no stored output there, and with no photo among them."""
    from utk_curio.backend.app.execution.run_tiles import read_first_row
    from utk_curio.backend.app.projects import output_reads
    from utk_curio.backend.app.projects.repositories import NotFoundError
    from utk_curio.sandbox.util.collections import TILES_EXT

    asker = node_outputs.who_asks(loop_ctx, project_id)["asker"]
    try:
        given = output_reads.node_input(asker, user_key, project_id, spec, node_id)
        reads = [output_reads.output_read(asker, given.dataflow, name, sign_in=None)
                 for name in node_outputs.output_names(given.ref or {})]
    except NotFoundError:
        raise _Refused(agent_text.message("mint.no-saved-spec")) from None
    if not reads:
        raise _Refused(agent_text.message("view-select.no-data", view=view.name))
    for read in reads:
        row = read_first_row(read.file_name, session_id=read.session, saved_path=read.saved_path, alone=True,
                             account=output_reads.reader_account(asker, given.dataflow, read), owners=read.owners)
        if row and row.get("ext") == TILES_EXT:
            return view_tiles.at_zoom(row.get("zoom"))
    raise _Refused(agent_text.message("view-select.no-select-fields", view=view.name))


def _mint_tiles(user_key: str, project_id: str, loop_ctx: dict, spec: dict, node_id: str, view: _View, way: _Way):
    """The tiles of a map that ``values`` names (``view_tiles.py``), selected
    with nothing read, for whoever may ask the agent."""
    try:
        picked = view_tiles.picked(view.tiles, view.name, way.mode, way.given)
    except view_tiles.Refused as refused:
        raise _Refused(str(refused), params=True) from None
    lines = [picked.line]
    if not agents_room.a_tab_of_the_asker(project_id, loop_ctx):
        asked_by = agents_room.asker_of(loop_ctx).asked_by
        lines.append(agent_text.message("view-select.tags-stay", name=asked_by["name"] or ""))
    part = {"tool": TOOL, "summary": picked.summary, "view": view.key, "field": view.field, "source": None,
            **({} if picked.count is None else {"count": picked.count})}
    entry = {"field": view.field, "values": picked.ids, **_agent_fields(user_key, spec, loop_ctx)}
    landing = {"tool": TOOL, "summary": picked.summary, "nodeId": node_id, "view": view.key, "viewName": view.name,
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
    """A selection, landed: the view's selection written into its node of the
    dataflow as it is now (``changes.as_it_is_now``), as the agent's change,
    in one write with a point of the history of its own, every entry through
    ``shared_selections.capped``. Its Undo puts back what the view held then,
    which another agent may have selected since the mint read *spec*."""
    attachment_id = loop_ctx.get("attachment_id")
    node_id, view = proposal["nodeId"], proposal["view"]
    spec, why = agents_changes.as_it_is_now(user_key, project_id, loop_ctx, proposal)
    if why is not None:
        return "refused", why, None
    node = agents_changes._node(spec, node_id)
    before = shared_selections.entries(node.get("metadata")).get(view)
    change = agents_changes.new_change(proposal["tool"], proposal["summary"], agents_changes.SELECTION, nodeId=node_id,
                                       view=view, before=before, after=None)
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
