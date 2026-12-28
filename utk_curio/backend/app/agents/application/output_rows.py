"""Rows of a node's output by a condition, for ``node.output.read``: how many
rows match and at most :data:`MAX_ROWS` of them, each with its position in
the output, holding none of the asker's saved keys; and the one row at a
position, its cells whole, from which ``node.output.picture`` takes the file
a cell names (:func:`row_at`).

The tool round runs a call that names rows (:func:`asks_rows`,
:func:`execute`); a call that names none reads the output's summary, as
every read tool runs (``tools.execute_read_tool``, ``node_outputs.read``).

The output is the one ``node.output.read`` reads (``node_outputs.py``): the
node's last result, else the dataflow's saved output, through the
canvas's own reader (``projects/output_reads.py``). The rows are read by the
sandbox's read of a selection, ``output.match`` (``sandbox/reads/matches.py``),
in its mode that answers the rows: ``where``, ``top`` and ``values`` as
``view.select`` names them, never SQL text, or ``selected``, the rows selected
in one view of the node: the agents' selection there, whose values
``node.read`` and ``dataflow.read`` only count, else the asker's own, by the
values their message names it by (``turns/canvas_context.selections``). The
answer says whose the asker's own is, and when the rows its values find are
not as many as they selected. In a node of several inputs it reads the one the
message says those rows are of, and names its part; when the message does not
say, or names several, it says that these are that part's rows alone.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Optional

from utk_curio.backend.app.agents.application import askers, networks, node_outputs, tools
from utk_curio.backend.app.agents.application.proposals import view_selects, view_tiles
from utk_curio.backend.app.agents.domain import agent_text, upstream_schema
from utk_curio.backend.app.collaboration import dataflow_docs, shared_selections

#: The tool whose calls that name rows this module runs.
TOOL = "node.output.read"
#: The ways ``node.output.read`` names rows.
WAYS = ("where", "top", "values", "selected")
#: The most rows a read answers (``matches.MAX_ROWS``).
MAX_ROWS = 50
#: The most values ``values`` and an ``in`` list take, and the most rows
#: ``top`` ranks: a selection's cap.
MOST = shared_selections.MAX_VALUES
#: The ops ``where`` takes, and the orders ``top`` takes.
OPS = ("=", "!=", "<", "<=", ">", ">=", "in")
ORDERS = ("largest", "smallest")
#: The most characters of rows a result holds, well within a tool's result
#: (``tools.TOOL_RESULT_MAX_CHARS``): the rows past it are named by their
#: positions alone, in ``notShown``.
MAX_ROWS_CHARS = 24_000


class Refused(Exception):
    """What a call answers instead of rows: *text*, in the words a model
    reads, which names a parameter the model can give again when
    *params*."""

    def __init__(self, text: str, *, params: bool = False):
        super().__init__(text)
        self.params = params


@dataclass(frozen=True)
class Source:
    """The stored output rows are read from: how the asker reads it
    (``output_reads.OutputRead``), who reads it (``run_text.reader_of``) and
    the dataflow whose output it is, by which each read names its account
    (:func:`account_of`), and its part of an output of several inputs, or
    None for an output of one."""

    read: object
    reader: object
    dataflow: str
    part: Optional[int]


def account_of(source: Source) -> Optional[str]:
    """The account each read of *source* is made for, by the rule for every
    read of an output (``output_reads.reader_account``)."""
    from utk_curio.backend.app.projects import output_reads

    return output_reads.reader_account(source.reader, source.dataflow, source.read)


# ── what the call asks ───────────────────────────────────────────────────────

def asks_rows(params: dict) -> bool:
    """Whether *params* name rows in any way of :data:`WAYS`."""
    return any(params.get(way) is not None and params.get(way) is not False for way in WAYS)


def way_of(params: dict) -> Optional[str]:
    """The way *params* names rows, one of :data:`WAYS`, or None when it names
    none and the call reads the output's summary. Refused for more than one."""
    given = [way for way in WAYS if params.get(way) is not None and params.get(way) is not False]
    if len(given) > 1:
        raise Refused(agent_text.message("output-rows.one-way"), params=True)
    return given[0] if given else None


def _scalar(value) -> bool:
    """Whether *value* can be compared with a column's values: a text, true
    or false, or a finite number."""
    if isinstance(value, (str, bool)):
        return True
    return isinstance(value, (int, float)) and math.isfinite(value)


def _name(params: dict, key: str) -> Optional[str]:
    """The text *params* gives *key*, or None; refused when it is no text."""
    value = params.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise Refused(agent_text.message("output-rows.name-not-text", name=key), params=True)
    return value


def match_of(way: str, params: dict) -> dict:
    """The match the sandbox reads for *way* (``matches.matched``), its
    parameters checked as ``view.select`` checks them; ``values`` without its
    column, on a view, reads the view's key field (:func:`read`)."""
    raw = params.get(way)
    if way == "where":
        ok = (isinstance(raw, dict) and set(raw) == {"column", "op", "value"} and isinstance(raw["column"], str)
              and raw["column"] != "" and raw["op"] in OPS)
        if ok and raw["op"] == "in":
            ok = isinstance(raw["value"], list) and len(raw["value"]) <= MOST and all(map(_scalar, raw["value"]))
        elif ok:
            ok = _scalar(raw["value"])
        if not ok:
            raise Refused(agent_text.message("output-rows.where-invalid", most=f"{MOST:,}"), params=True)
        return {"where": {"column": raw["column"], "op": raw["op"], "value": raw["value"]}}
    if way == "top":
        n = raw.get("n") if isinstance(raw, dict) else None
        if isinstance(n, float) and n.is_integer():
            n = int(n)
        order = raw.get("order", ORDERS[0]) if isinstance(raw, dict) else None
        if not (isinstance(raw, dict) and set(raw) <= {"column", "n", "order"} and isinstance(raw.get("column"), str)
                and raw["column"] != "" and isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= MOST
                and order in ORDERS):
            raise Refused(agent_text.message("output-rows.top-invalid", most=f"{MOST:,}"), params=True)
        return {"top": {"column": raw["column"], "n": n, "order": order}}
    if way == "values":
        if (not isinstance(raw, list) or not raw or len(raw) > MOST
                or not all(shared_selections.is_value(value) for value in raw)):
            raise Refused(agent_text.message("output-rows.values-invalid", most=f"{MOST:,}",
                                             chars=shared_selections.MAX_VALUE_CHARS), params=True)
        column = _name(params, "column")
        return {"values": list(raw), **({"field": column} if column else {})}
    if raw is not True:
        raise Refused(agent_text.message("output-rows.selected-invalid"), params=True)
    return {}


def part_of(params: dict) -> Optional[int]:
    """The part *params* names, from 0, or None: one of the inputs a node of
    several hands on (``node_outputs.output_parts``)."""
    part = params.get("part")
    if isinstance(part, float) and part.is_integer():
        part = int(part)
    if part is None:
        return None
    if isinstance(part, bool) or not isinstance(part, int) or part < 0:
        raise Refused(agent_text.message("output-rows.part-invalid"), params=True)
    return part


# ── which stored output ──────────────────────────────────────────────────────

def _named_part(node_id: str, names: list, part: Optional[int]) -> tuple[str, Optional[int]]:
    """The stored output of *names*, an output's parts, that *part* names:
    the one of an output of one, else the part named, which must be one."""
    if len(names) > 1 and part is None:
        raise Refused(agent_text.message("output-rows.which-part", node_id=repr(node_id), count=len(names)),
                      params=True)
    at = part or 0
    if at >= len(names):
        raise Refused(agent_text.message("output-rows.no-part", node_id=repr(node_id), count=len(names), part=at),
                      params=True)
    return names[at], (at if len(names) > 1 else None)


def _view_of(user_key: str, spec: dict, node: dict, view: Optional[str], layer: Optional[str], ref):
    """The view of *node* that ``view.select`` selects in, named *view*
    (``view_selects._view``), its table named by *ref*, the node's output, as
    a tab names it, or the words it refuses with."""
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict

    name = str(node.get("title") or node.get("id") or "")
    workflow = parse_workflow_dict(spec)
    ones = networks.one_tables(workflow, node["id"], ref)
    try:
        found = view_selects._view(user_key, workflow, node, name, {"view": view, "layer": layer}, ones)
    except view_selects._Refused as refused:
        return None, str(refused)
    return found.on(ones), None


def _part_at(ref, index: Optional[int]) -> Optional[tuple[str, int]]:
    """The stored output that the input *index* of a node is, of *ref*, the
    node's output, and its part, as ``part`` counts them: an input of several
    stored outputs is as many parts. None for one of those, and for none."""
    name = view_selects._part_name(ref, index) if index is not None else None
    if name is None:
        return None
    before = ref["data"][:index] if index else []
    return name, sum(len(node_outputs.output_names(each)) for each in before if isinstance(each, dict))


def _view_part(found, ref) -> tuple[str, int, str]:
    """The stored output of *ref*, a node's output, that the view *found*
    (:func:`_view_of`) shows rows of, its part, and the view's key field, as
    ``view.select`` reads them; refused for a view whose rows only a browser
    holds."""
    at = _part_at(ref, found.part)
    if at is None:
        raise Refused(agent_text.message("output-rows.not-on-the-server", view=repr(found.name)))
    return *at, found.field


def _named_view(node: dict, view: Optional[str]) -> str:
    """*node*'s view *view*, or its one view when None, as a message names it."""
    return repr(f"{node.get('title') or node.get('id')}" + (f" ({view})" if view else ""))


def _own_selection(node: dict, view: Optional[str], own: Optional[list]) -> Optional[dict]:
    """The asker's own selection in *node*'s view *view*, of *own*, those
    their message carries (``canvas_context.selections``), or None; with no
    *view*, that of the one view of the node that holds one, refused when
    several do."""
    held = [one for one in own or () if one["node"] == node.get("id") and (view is None or one["view"] in (None, view))]
    if len(held) > 1:
        raise Refused(agent_text.message("output-rows.own-which-view", node=_named_view(node, None),
                                         views=", ".join(repr(one["view"]) for one in held)), params=True)
    return held[0] if held else None


def _selected(node: dict, view: Optional[str], own: Optional[list]) -> tuple[Optional[dict], Optional[dict]]:
    """The selections in *node*'s view *view*, its one view when None: the
    agents', as ``view.select`` keeps it (``shared_selections.entries``), and
    the asker's own (:func:`_own_selection`), either None. Refused when
    neither stands there: for an agent whose context carries no selection of
    the asker's (*own* None), with how to read theirs."""
    entry = shared_selections.entries(node.get("metadata")).get(view or shared_selections.NODE_VIEW)
    mine = _own_selection(node, view, own)
    if entry is None and mine is None and own is None:
        raise Refused(agent_text.message("output-rows.no-selection-in-context", view=_named_view(node, view)))
    if entry is None and mine is None:
        raise Refused(agent_text.message("output-rows.no-selection", view=_named_view(node, view)))
    return entry, mine


def _own_match(user_key: str, spec: dict, node: dict, mine: dict, part: Optional[int], names: list,
               ref) -> tuple[str, Optional[int], dict, bool]:
    """The stored output of *names* the rows of *mine*, the asker's own
    selection, are read from, its part, the match that finds them by their
    values, and whether they are known to be of it: the one *part* names,
    else the first input the message says they are of, else, when it says
    none, the one an agent's selection in the view is of. They are known to
    be of the only input the message names, and, when it names none, of the
    only output there is. The asker's view may name its rows by a column no
    agent could select by, so a view ``view.select`` refuses is no refusal
    here. Refused for a selection the message names no value of, for a map's
    tiles, and when nothing tells which part to read."""
    view, count = _named_view(node, mine["view"]), f"{mine['count']:,}"
    if not mine["field"] or not mine["values"]:
        raise Refused(agent_text.message("output-rows.own-no-values", view=view, count=count))
    if mine["tiles"]:
        raise Refused(agent_text.message("output-rows.own-tiles", view=view, count=count, field=mine["field"],
                                         values=view_tiles.first(mine["values"], MAX_ROWS)))
    match = {"field": mine["field"], "values": mine["values"]}
    told = [at for at in (_part_at(ref, each) for each in mine["inputs"]) if at is not None]
    known = len(told) == len(mine["inputs"]) == 1 and part in (None, told[0][1])
    if not mine["inputs"]:
        known = len(names) == 1
        if part is None and not known:
            found, _words = _view_of(user_key, spec, node, mine["view"], None, ref)
            at = _part_at(ref, found.part) if found is not None else None
            told = [at] if at is not None else []
    if part is None and told:
        return *told[0], match, known
    return *_named_part(str(node.get("id")), names, part), match, known


def _whose(entry: Optional[dict], mine: Optional[dict], match: dict, count: int, *, part: Optional[int] = None,
           known: bool = True) -> Optional[str]:
    """Whose the *count* rows are that *match* found of a selection, in words:
    the asker's own (*mine*), and whether they are as many as they selected,
    which more values than the message names, or values other rows hold too,
    make them not, or, when they are not *known* to be of the *part* read,
    that these are its rows alone; or an agent's (*entry*), when the asker
    has another there. None for an agent's alone."""
    if entry is not None:
        return agent_text.message("output-rows.agents-and-own", count=f"{mine['count']:,}") if mine is not None else None
    if known and count == mine["count"]:
        return agent_text.message("output-rows.own-selection")
    rows, values, found = f"{mine['count']:,}", f"{len(match['values']):,}", f"{count:,}"
    if known or part is None:
        return agent_text.message("output-rows.own-selection-not-exact", rows=rows, values=values, field=match["field"],
                                  count=found)
    return agent_text.message("output-rows.own-selection-in-a-part", rows=rows, values=values, field=match["field"],
                              count=found, part=part)


# ── the read ─────────────────────────────────────────────────────────────────

def execute(user_key: str, project_id: str, loop_ctx: dict, params: dict) -> tuple[str, str]:
    """``node.output.read`` of the rows *params* name (:func:`asks_rows`), as
    the tool round runs it: its node's id checked against the dataflow as it
    is now, as every read tool checks it (``tools.execute_read_tool``), then
    :func:`read` for the run's asker, its result cut as a tool's is."""
    node_id = tools._resolve_node_id(loop_ctx.get("target"), params)
    if not node_id:
        return "error", agent_text.message("tools.no-node-id")
    spec = dataflow_docs.read(user_key, project_id)
    if spec is None:
        return "error", agent_text.message("mint.no-saved-spec")
    nodes = (spec.get("dataflow") or {}).get("nodes") or []
    node = next((n for n in nodes if isinstance(n, dict) and n.get("id") == node_id), None)
    if node is None:
        return "error", agent_text.message("tools.node-not-in-spec", node_id=repr(node_id))
    try:
        way = way_of(params)
    except Refused as refused:
        return "refused", str(refused)
    status, text = read(spec, node, params, way, user_key=user_key, project_id=project_id,
                        reader=loop_ctx.get("asker"), own=loop_ctx.get("selections"))
    return status, tools._truncate(text)


def read(spec: dict, node: dict, params: dict, way: str, *, user_key: str, project_id: str,
         reader, own: Optional[list] = None) -> tuple[str, str]:
    """``node.output.read`` of *node*'s rows that *way* names, for *reader*
    (``run_text.reader_of``), whose message carries their *own* selections, or
    None for a run told of none: ``("ok", JSON)`` with how many rows match and
    the first of them, or the words it refuses with."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.projects import output_reads

    node_id = str(node.get("id"))
    try:
        match = match_of(way, params)
        part = part_of(params)
        view = _name(params, "view")
        reader = run_text.reader_of(reader)
        shown = output_reads.node_output(reader, user_key, project_id, spec, node_id)
        if shown.role == "browser":
            return "ok", json.dumps({"nodeId": node_id, "status": "browser-only"})
        names = node_outputs.output_names(shown.ref or {})
        if not names:
            return "ok", json.dumps({"nodeId": node_id, "status": "no-output"})
        entry, mine = _selected(node, view, own) if way == "selected" else (None, None)
        known = True
        if entry is not None:
            found, words = _view_of(user_key, spec, node, view, entry.get("layer"), shown.ref)
            if found is None:
                raise Refused(agent_text.message("output-rows.refused", words=words))
            if found.tiles is not None:
                tiles = agent_text.message("output-rows.tiles", view=repr(found.name), field=entry["field"],
                                           values=view_tiles.first(entry["values"], MAX_ROWS))
                raise Refused(" ".join(filter(None, (tiles, _whose(entry, mine, {}, 0)))))
            name, part, _field = _view_part(found, shown.ref)
            match = {"field": entry["field"], "values": entry["values"]}
        elif mine is not None:
            name, part, match, known = _own_match(user_key, spec, node, mine, part, names, shown.ref)
        elif way == "values" and "field" not in match:
            # On a view, the column the call names none of is its key field,
            # but a map's tiles are values of no column.
            found, _words = _view_of(user_key, spec, node, view, None, shown.ref)
            if found is None or found.tiles is not None:
                raise Refused(agent_text.message("output-rows.values-column"), params=True)
            name, part, field = _view_part(found, shown.ref)
            match = {**match, "field": field}
        else:
            name, part = _named_part(node_id, names, part)
        one = output_reads.output_read(reader, shown.dataflow, name, sign_in=None)
        source = Source(one, reader, shown.dataflow, part if len(names) > 1 else None)
        keys = askers.saved_key_values(askers.keys_account(user_key, reader))
        found = _rows(source, match, keys)
    except Refused as refused:
        return ("refused" if refused.params else "error"), str(refused)
    whose = _whose(entry, mine, match, found["count"] or 0, part=source.part, known=known) if way == "selected" else None
    record = {"nodeId": node_id, "source": "last" if source.read.last else "saved",
              **({"part": source.part} if source.part is not None else {}),
              "asked": _asked(way, match), **({"selection": whose} if whose else {}), **found}
    return "ok", json.dumps(record, ensure_ascii=False)


def _asked(way: str, match: dict) -> dict:
    """What the call asked, as its result says it: the condition, or the
    column and how many values."""
    if way in ("where", "top"):
        return {way: match[way]}
    return {way: {"column": match.get("field"), "values": len(match.get("values") or [])}}


def _rows(source: Source, match: dict, keys) -> dict:
    """The rows *match* names of *source*'s table (``output_reads.output_rows``),
    each cell and column name holding none of *keys* as a summary keeps them
    (``upstream_schema._kept``), as many as fit :data:`MAX_ROWS_CHARS`; for
    a ``top`` whose cut falls in a tie, the value the rows past it hold too,
    how many they are and their first positions (``tie``, ``matches.py``)."""
    from utk_curio.backend.app.projects import output_reads

    try:
        answer = output_reads.output_rows(source.read, {**match, "rows": MAX_ROWS}, node_outputs.MAX_BYTES,
                                          account=account_of(source))
    except output_reads.OutputTooLarge:
        raise Refused(agent_text.message("output-rows.too-large", bytes=f"{node_outputs.MAX_BYTES:,}")) from None
    except output_reads.MatchRefused as refused:
        raise Refused(agent_text.message("output-rows.refused",
                                         words=upstream_schema._kept(str(refused), keys, cut=False))) from None
    shown, not_shown, used = [], [], 0
    for row in answer.get("rows") or []:
        kept = {"row": row.get("row"), "cells": {
            upstream_schema._kept(str(name), keys, cut=False): upstream_schema._kept(value, keys)
            for name, value in (row.get("cells") or {}).items()}}
        size = len(json.dumps(kept, ensure_ascii=False))
        if not_shown or used + size > MAX_ROWS_CHARS:
            not_shown.append(kept["row"])
            continue
        used += size
        shown.append(kept)
    found: dict = {"count": answer.get("count"), "rows": shown}
    not_shown += [position for position in answer.get("notShown") or [] if isinstance(position, int)]
    if not_shown:
        found["notShown"] = not_shown
    for name in ("columnsElided", "missingCount"):
        if isinstance(answer.get(name), int):
            found[name] = answer[name]
    if isinstance(answer.get("missing"), list):
        found["missing"] = [upstream_schema._kept(value, keys) for value in answer["missing"]]
    tie = answer.get("tie")
    if isinstance(tie, dict) and isinstance(tie.get("count"), int):
        found["tie"] = {"at": upstream_schema._kept(tie.get("at"), keys), "count": tie["count"],
                        "positions": [at for at in tie.get("positions") or [] if isinstance(at, int)]}
    return found


def row_at(source: Source, row: int) -> dict:
    """The row at *row*, its cells whole (``matches.py``'s ``at``):
    ``{count, row, cells}``. Raises ``output_reads.MatchRefused`` for a row
    past the output's end (its ``meta`` gives the count) or an output that is
    no table, and ``output_reads.OutputTooLarge`` for a row past
    ``node_outputs.MAX_BYTES``."""
    from utk_curio.backend.app.projects import output_reads

    return output_reads.output_rows(source.read, {"at": row}, node_outputs.MAX_BYTES, account=account_of(source))
