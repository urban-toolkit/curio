"""What a node's inputs actually contain — columns, dtypes, shape.

Memo dev/127. The owner's failing node had to join two frames and was told
neither's columns: ``_upstream_outputs_for`` supplied ``outputDataType:
dataframe`` and nothing else, and only for upstreams that had EXECUTED — its
own upstream was a node with no code, written but never executed (``DEC-075``), so
the list was empty. Three correction rounds went into guessing a join key
(``community_area``), then raising the code's own ``KeyError('No common column
found…')``, then asking a plain ``DataFrame`` for ``.crs``.

The answer was one bounded request away the whole time: the sandbox stores every
artifact and serves a preview at ``GET /get?fileName=<id>&maxRows=<n>``. This
module turns that preview into the smallest honest description of a frame — its
columns, their dtypes, its row count, a couple of rows — so the child reads what
it has instead of inventing it. This is ``DEC-063`` again: an input the agent
needs must be supplied on the path it runs on.

Pure over the preview payload; the fetching is the runner's (bounded there).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping

from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.agents.domain.input_contract import MAX_SLOTS
from utk_curio.common import redaction

log = logging.getLogger(__name__)

#: Bounds. A schema is a description, never a copy of the data.
MAX_COLUMNS = 60
MAX_SAMPLE_ROWS = 3
MAX_VALUE_CHARS = 80
#: The rows a try shows of each output (``dataflow.try``, ``dashboard.try``):
#: the first so many, as far as they fit in so many characters of JSON, and
#: MAX_SAMPLE_ROWS of them however long those are.
TRIED_ROWS = 20
TRIED_ROWS_CHARS = 4_000
#: The parts of a list described: as many inputs as an input contract lists.
MAX_PARTS = MAX_SLOTS
#: The texts shown of a list of texts, whole, as a menu's choices are picked by
#: them: the first so many, as far as they fit in :data:`TRIED_ROWS_CHARS`.
MAX_TEXTS = 50


def _kept(value: object, keys: Mapping[str, str] | None = None, *, cut: bool = True) -> object:
    """A sample cell, or a name with *cut* false, as a summary keeps it,
    holding none of *keys* in a form the redactor reads, a number as JSON
    writes it: by the one rule for a kept text (``redaction.kept_cut`` with
    *anew*), one that holds a key is replaced whole by its mark, and a text
    past :data:`MAX_VALUE_CHARS` is cut, then marked with ``…``, or kept as
    ``kept_text.kept`` keeps it when no white space cuts it there. None and
    a bool are kept as they are, and so is a number that holds none."""
    if value is None or isinstance(value, bool):
        return value
    number = isinstance(value, (int, float))
    text = json.dumps(value, default=str) if number else str(value)
    if number or not cut or len(text) <= MAX_VALUE_CHARS:
        room = max([len(text), *(len(redaction.REDACTED_TEMPLATE.format(name=name)) for name in keys or {})])
        kept = redaction.kept_cut(text, keys, room, anew=True)
        return (value if number else text) if kept == text else kept
    kept = redaction.kept_cut(text, keys, MAX_VALUE_CHARS, anew=True)
    return kept + "…" if kept.strip() else kept_text.kept(text, keys, MAX_VALUE_CHARS, anew=True)


def _dtype_of(values: list) -> str:
    """A column's dtype, named from what the preview actually holds:
    ``unknown`` when no row it read holds a value."""
    for value in values:
        if value is None:
            continue
        if isinstance(value, bool):
            return "bool"
        if isinstance(value, int):
            return "int"
        if isinstance(value, float):
            return "float"
        if isinstance(value, (dict, list)):
            return "object"
        return "str"
    return "unknown"


def _from_column_dict(data: dict, *, row_count: object = None, keys: Mapping[str, str] | None = None,
                      most: int = MAX_SAMPLE_ROWS) -> dict:
    """A ``dataframe`` preview: ``{column: [values…]}`` (pandas orient="list"),
    holding none of *keys* (:func:`_kept`), its first *most* rows sampled."""
    names = [str(k) for k in list(data.keys())[:MAX_COLUMNS]]
    shown = {name: _kept(name, keys, cut=False) for name in names}
    columns = []
    rows = 0
    for name in names:
        values = data.get(name)
        values = values if isinstance(values, list) else []
        rows = max(rows, len(values))
        columns.append({"name": shown[name], "dtype": _dtype_of(values)})
    sample = []
    for index in range(min(rows, most)):
        sample.append({
            shown[name]: _kept((data.get(name) or [None] * (index + 1))[index], keys)
            for name in names
            if isinstance(data.get(name), list) and index < len(data[name])
        })
    out: dict = {"kind": "table", "columns": columns, "sampleRows": sample}
    out["rowCount"] = int(row_count) if isinstance(row_count, int) else rows
    if len(data) > MAX_COLUMNS:
        out["columnsElided"] = len(data) - MAX_COLUMNS
    return out


def _from_geojson(data: dict, *, row_count: object = None, keys: Mapping[str, str] | None = None,
                  most: int = MAX_SAMPLE_ROWS) -> dict:
    """A ``geodataframe`` preview: a GeoJSON FeatureCollection, holding none
    of *keys* (:func:`_kept`), its first *most* rows sampled. Its row count is
    *row_count*, the rows the table has, when the preview gives it, else its
    features."""
    features = data.get("features")
    features = features if isinstance(features, list) else []
    props: dict[str, list] = {}
    for feature in features:
        for name, value in ((feature.get("properties") if isinstance(feature, dict) else None) or {}).items():
            props.setdefault(str(name), []).append(value)
    names = list(props)[:MAX_COLUMNS]
    shown = {name: _kept(name, keys, cut=False) for name in names}
    columns = [{"name": shown[name], "dtype": _dtype_of(props[name])} for name in names]
    columns.append({"name": "geometry", "dtype": "geometry"})
    sample = []
    for feature in features[:most]:
        if not isinstance(feature, dict):
            continue
        row = {shown[str(k)]: _kept(v, keys) for k, v in (feature.get("properties") or {}).items()
               if str(k) in names}
        geom = (feature.get("geometry") or {}).get("type") if isinstance(
            feature.get("geometry"), dict) else None
        if geom:
            row["geometry"] = _kept(f"<{geom}>", keys)
        sample.append(row)
    out = {
        "kind": "geotable",
        "columns": columns,
        "sampleRows": sample,
        "rowCount": row_count if isinstance(row_count, int) and not isinstance(row_count, bool) else len(features),
    }
    crs = data.get("crs")
    if isinstance(crs, dict):
        name = ((crs.get("properties") or {}).get("name")) if isinstance(
            crs.get("properties"), dict) else None
        if name:
            out["crs"] = _kept(str(name), keys)
    if len(props) > MAX_COLUMNS:
        out["columnsElided"] = len(props) - MAX_COLUMNS
    return out


def _fitted(summary: dict) -> dict:
    """*summary* with as many of its first rows as :data:`TRIED_ROWS_CHARS`
    characters of JSON hold, and at least the first :data:`MAX_SAMPLE_ROWS`."""
    rows, used = summary["sampleRows"], 0
    for at, row in enumerate(rows):
        used += len(json.dumps(row, ensure_ascii=False)) + 2
        if at >= MAX_SAMPLE_ROWS and used > TRIED_ROWS_CHARS:
            return {**summary, "sampleRows": rows[:at]}
    return summary


def first_texts(texts: list, keys: Mapping[str, str] | None = None) -> list[str]:
    """The first :data:`MAX_TEXTS` of *texts*, each whole, as far as they fit
    in :data:`TRIED_ROWS_CHARS`, holding none of *keys* (:func:`_kept`)."""
    shown, used = [], 0
    for text in texts[:MAX_TEXTS]:
        used += len(text)
        if used > TRIED_ROWS_CHARS:
            break
        shown.append(_kept(text, keys, cut=False))
    return shown


def _elided(held: int) -> dict:
    """How many of the *held* parts of an output a summary leaves out."""
    return {"partsElided": held - MAX_PARTS} if held > MAX_PARTS else {}


def summarize(preview: object, keys: Mapping[str, str] | None = None, *, most: int = MAX_SAMPLE_ROWS) -> dict | None:
    """The smallest honest description of a ``/get`` preview payload, or None,
    with the first *most* rows of each table in it that fit (:func:`_fitted`),
    or the first texts of a list of texts (:func:`first_texts`) and how many it holds.

    Handles the four shapes the sandbox's ``parseOutput`` produces for node
    output: a dataframe (columns → lists), a geodataframe (GeoJSON),
    ``outputs``, a tuple/list, which is what a pool with several inputs hands
    on: the list a node's one circle then holds, and a dict of tables, each
    part of which says its ``key``. Anything else yields its
    ``dataType`` alone: honest
    absence beats a description of a shape this module does not know. Every
    name, key, cell and CRS it keeps holds none of *keys* (:func:`_kept`).
    """
    if not isinstance(preview, dict):
        return None
    data_type = str(preview.get("dataType") or "")
    data = preview.get("data")
    total_rows = preview.get("totalRows")
    try:
        if data_type == "dataframe" and isinstance(data, dict):
            return _fitted(_from_column_dict(data, row_count=total_rows, keys=keys, most=most))
        if data_type == "geodataframe" and isinstance(data, dict):
            return _fitted(_from_geojson(data, row_count=total_rows, keys=keys, most=most))
        if data_type == "list" and isinstance(data, list) and data and all(
            isinstance(part, dict) and part.get("dataType") == "str" and isinstance(part.get("data"), str) for part in data
        ):
            return {"kind": "list", "texts": first_texts([part["data"] for part in data], keys), "count": len(data)}
        if data_type in ("outputs", "list", "tuple") and isinstance(data, list):
            parts = [summarize(part, keys, most=most) for part in data[:MAX_PARTS]]
            parts = [p for p in parts if p]
            if not parts:
                return {"kind": data_type or "list", "parts": []}
            return {"kind": "parts", "parts": parts, **_elided(len(data))}
        if data_type == "dict" and isinstance(data, dict):
            # The values of a dict of tables come as envelopes, a plain one's as they are.
            held = [(key, value) for key, value in data.items() if isinstance(value, dict) and value.get("dataType")]
            parts = [{"key": _kept(str(key), keys, cut=False), **told} for key, value in held[:MAX_PARTS]
                     if (told := summarize(value, keys, most=most))]
            if parts:
                return {"kind": data_type, "parts": parts, **_elided(len(held))}
        if data_type:
            return {"kind": data_type}
    except Exception:  # noqa: BLE001
        log.warning("Could not summarize an artifact preview (%s)", data_type, exc_info=True)
        return None
    return None


def with_fewer_rows(answer: object) -> object:
    """*answer*, which holds summaries (:func:`summarize`), with the first
    :data:`MAX_SAMPLE_ROWS` rows of each table, and texts of each list, alone."""
    if isinstance(answer, list):
        return [with_fewer_rows(one) for one in answer]
    if not isinstance(answer, dict):
        return answer
    if "columns" in answer and isinstance(answer.get("sampleRows"), list):
        return {**answer, "sampleRows": answer["sampleRows"][:MAX_SAMPLE_ROWS]}
    if answer.get("kind") == "list" and isinstance(answer.get("texts"), list):
        return {**answer, "texts": answer["texts"][:MAX_SAMPLE_ROWS]}
    return {name: with_fewer_rows(one) for name, one in answer.items()}


def table_of_rows(rows: object, keys: Mapping[str, str] | None = None, *, most: int = MAX_SAMPLE_ROWS) -> dict | None:
    """The summary of a dataset's first *rows*, each a dict of its columns, as
    :func:`summarize` describes a frame's preview, holding none of *keys*:
    its columns, in the order the rows first name them, a column a row does
    not name being null there, and its first *most* rows as its sample rows.
    None for no rows."""
    rows = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    if not rows:
        return None
    names: list[str] = []
    for row in rows:
        names.extend(str(name) for name in row if str(name) not in names)
    return _from_column_dict({name: [row.get(name) for row in rows] for name in names}, keys=keys, most=most)


def describe(summary: object) -> str:
    """One line for a card or a log: ``table · 77 rows · area_numbe, community…``."""
    if not isinstance(summary, dict):
        return ""
    if summary.get("parts"):
        return " | ".join(describe(part) for part in summary["parts"])
    bits = [str(summary.get("kind") or "?")]
    if isinstance(summary.get("rowCount"), int):
        bits.append(f"{summary['rowCount']} rows")
    names = [str(c.get("name")) for c in (summary.get("columns") or [])][:8]
    if names:
        bits.append(", ".join(names))
    return " · ".join(bits)


def leaves_out(schema: object) -> bool:
    """Whether the summary of an input, or of a part of it, may not name every
    column it brings: there is none, or it says it leaves some out."""
    if not isinstance(schema, dict) or schema.get("columnsElided") or schema.get("partsElided"):
        return True
    return any(leaves_out(part) for part in schema.get("parts") or [])


def columns_in(schema: dict) -> list[dict]:
    """The columns a summary names, those of its parts, at any depth, among them."""
    return [*(schema.get("columns") or []), *(each for part in schema.get("parts") or [] for each in columns_in(part))]


def _kinds_of(upstream_outputs: list | None) -> dict[str, set]:
    """The dtypes of each column of this node's inputs, by its name: none
    once an input's summary leaves one out."""
    schemas = [row.get("schema") for row in upstream_outputs or [] if isinstance(row, dict)]
    kinds: dict[str, set] = {}
    if not any(map(leaves_out, schemas)):
        for column in (column for schema in schemas for column in columns_in(schema)):
            kinds.setdefault(column["name"], set()).add(column.get("dtype"))
    return kinds


def columns_of(upstream_outputs: list | None) -> list[str]:
    """Every column name this node's inputs actually have (memo dev/134).

    Read from the same rows the generation request was handed — each carries
    the ``schema`` this module summarized — so the instruction and the check
    cannot disagree (``DEC-063``). An input whose artifact could not be
    described, or is described in part, may have any, so it yields an EMPTY
    list, which callers must read as "do not check".
    """
    return list(_kinds_of(upstream_outputs))


def geometry_columns_of(upstream_outputs: list | None) -> list[str]:
    """The columns of this node's inputs that only a GeoDataFrame's geometry
    fills: of dtype ``geometry`` in the schemas ``columns_of`` reads (the one
    ``_from_geojson`` lists), and of no other dtype in any input. The ``inputs``
    dataset stacks the rows without them (``stack_inputs`` in
    ``utk_curio/sandbox/util/scenario_stack.py``)."""
    return [name for name, kinds in _kinds_of(upstream_outputs).items() if kinds == {"geometry"}]
