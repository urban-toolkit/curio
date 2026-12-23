"""The checks an agent's ``node.check`` runs on the whole of a stored table
(the read ``output.check``), each from a fixed list, ``check`` naming it:

- ``column``: the table has a column named ``column``;
- ``type``: that column's values are of the kind ``type`` names: number,
  text, boolean, date, time or geometry;
- ``notEmpty``: no row's value is empty: missing, not a number, or a text of
  white space alone;
- ``unique``: no two rows hold the same value;
- ``range``: each value is at least ``min``, above ``above``, at most
  ``max`` and below ``below``, as many of these bounds as the check gives;
- ``among``: each value is one of ``values``;
- ``rows``: the table holds at least ``min`` and at most ``max`` rows.

The table and its columns are read as ``output.match`` reads them
(``matches.py``): a plain table with its index levels as its first columns,
a geo table with those that have a name after its own, each column found by
its name, matched exactly (``matches.column_at``), and a value compared as a
value, never read as SQL. A check of a column the table does not hold, or holds twice,
fails, saying so, as does one whose column holds values of more than one
kind. An empty value fails ``notEmpty`` alone: ``unique``, ``range`` and
``among`` leave it out. The rows that fail ``unique`` are all the rows
whose value another row holds too.

Each check answers whether it passed, how many rows fail it and the first
:data:`ROWS_SHOWN` of them, in the table's order (for ``unique``, the rows of
one value together), each with the checked column first, then the table's
first columns, :data:`ROW_COLUMNS` in all. A value is kept as JSON holds it:
a time as its ISO text, an infinity as its text, a geometry as its kind
(``<Point>``), bytes as their count, and a text longer than
:data:`MAX_CELL_CHARS` as how long it is, never a part of it.
"""
from __future__ import annotations

import math

from utk_curio.sandbox.reads import matches

#: The most checks one read runs, and the most values ``among`` takes.
MOST_CHECKS = 10
MOST_VALUES = 1_000

#: How many failing rows a check answers with, and how many columns each holds.
ROWS_SHOWN = 5
ROW_COLUMNS = 8

#: The most characters a text of a failing row holds: a longer one is said
#: by its length alone.
MAX_CELL_CHARS = 2_000

#: The kinds a ``type`` check names, each with the kinds of column it takes
#: (``matches._kind``).
TYPES = {
    "number": ("number",), "text": ("text",), "boolean": ("boolean",), "date": ("date",),
    "time": ("timestamp", "timestamp-tz"), "geometry": (),
}
#: The kind a ``type`` check answers a column holds, by its kind of column:
#: ``empty`` for a column with no value, ``other`` for one of lists, bytes or
#: another kind no check names.
_TYPE_OF = {
    "number": "number", "text": "text", "boolean": "boolean", "date": "date", "timestamp": "time",
    "timestamp-tz": "time", "empty": "empty",
}

#: What each check takes beside ``check``.
FIELDS = {
    "column": {"column"}, "type": {"column", "type"}, "notEmpty": {"column"}, "unique": {"column"},
    "range": {"column", "min", "above", "max", "below"}, "among": {"column", "values"}, "rows": {"min", "max"},
}

#: The kinds of column a ``range`` and an ``among`` check compare.
_COMPARED = ("number", "text", "boolean", "date", "timestamp", "timestamp-tz")


def _refused(status, code, words, meta=None):
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(status, code, words, meta)


def _bad(words: str) -> Exception:
    return _refused(400, "bad-read", words)


def _scalar(value) -> bool:
    if isinstance(value, bool) or isinstance(value, str):
        return True
    return isinstance(value, (int, float)) and math.isfinite(value)


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _valid(check) -> str:
    """*check*'s name once its fields are those it takes. Refused 400 for any
    other."""
    if not isinstance(check, dict) or check.get("check") not in FIELDS:
        raise _bad(f"each check is one of {', '.join(FIELDS)}")
    kind = check["check"]
    if set(check) - FIELDS[kind] - {"check"}:
        raise _bad(f"a {kind} check takes {', '.join(sorted(FIELDS[kind]))}")
    if kind == "rows":
        if not any(key in check for key in ("min", "max")) or not all(
                _whole(check[key]) for key in ("min", "max") if key in check):
            raise _bad("a rows check gives min, max or both, each a whole number")
        return kind
    if not isinstance(check.get("column"), str) or not check["column"]:
        raise _bad(f"a {kind} check names its column")
    if kind == "type" and check.get("type") not in TYPES:
        raise _bad(f"a type check's type is one of {', '.join(TYPES)}")
    if kind == "range":
        bounds = [key for key in ("min", "above", "max", "below") if key in check]
        if not bounds or {"min", "above"} <= set(bounds) or {"max", "below"} <= set(bounds) or not all(
                _scalar(check[key]) for key in bounds):
            raise _bad("a range check gives min or above, max or below, or one of each, each one value")
    if kind == "among" and (not isinstance(check.get("values"), list) or not 1 <= len(check["values"]) <= MOST_VALUES
                            or not all(_scalar(value) for value in check["values"])):
        raise _bad(f"an among check's values are a list of 1 to {MOST_VALUES:,} values")
    return kind


def _label(label) -> str:
    text = label if isinstance(label, str) else str(label)
    return text if len(text) <= MAX_CELL_CHARS else _long(len(text))


def _long(count: int) -> str:
    return f"<a text of {count:,} characters>"


def _cell(value):
    """*value*, a failing row's, as JSON holds it (the module's docstring)."""
    import datetime

    import numpy as np
    import pandas as pd

    if isinstance(value, np.generic):
        value = value.item()
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return None
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return value if len(value) <= MAX_CELL_CHARS else _long(len(value))
    if value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    kind = getattr(value, "geom_type", None)
    if isinstance(kind, str):
        return f"<{kind}>"
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value):,} bytes>"
    text = str(value)
    return text if len(text) <= MAX_CELL_CHARS else _long(len(text))


def _rows_at(frame, at: int, positions: list) -> list:
    """The rows of *frame* at *positions*, each with the column at *at*
    first, then the table's first columns, :data:`ROW_COLUMNS` in all."""
    order = [at] + [index for index in range(len(frame.columns)) if index != at][:ROW_COLUMNS - 1]
    return [{_label(frame.columns[index]): _cell(frame.iat[position, index]) for index in order}
            for position in positions]


def _failing(con, condition: str, params: list, name, *, ordered: str = "p") -> tuple[int, list]:
    """How many rows of the table ``t`` *condition* holds, and the positions
    of the first :data:`ROWS_SHOWN` of them, in the order *ordered* gives."""
    count = matches._fetch(con, f"SELECT count(*) FROM t WHERE {condition}", params, name)[0][0]
    rows = matches._fetch(con, f"SELECT p FROM t WHERE {condition} ORDER BY {ordered} LIMIT {ROWS_SHOWN}",
                          params, name)
    return count, [row[0] for row in rows]


def _bounds(check: dict, kind: str, name) -> tuple[str, list]:
    """The condition a value of a ``range`` check's column holds within its
    bounds, and the values it is bound to, each compared as a value of the
    column's *kind*."""
    cast = matches._CASTS.get(kind)
    placeholder = f"CAST(? AS {cast})" if cast else "?"
    ops = {"min": ">=", "above": ">", "max": "<=", "below": "<"}
    terms, params = [], []
    for key, op in ops.items():
        if key in check:
            terms.append(f"c {op} {placeholder}")
            params.append(matches._compared(check[key], kind, name))
    return " AND ".join(terms), params


def _a_column_check(con, frame, check: dict, kind: str) -> dict:
    """The answer of the check *check* of one of *frame*'s columns."""
    import pyarrow as pa

    from utk_curio.sandbox.reads import ReadRefused

    name = check["column"]
    try:
        at = matches.column_at(frame, name, "column")
    except ReadRefused as refused:
        if refused.code not in ("no-column", "two-columns"):
            raise
        # The column's absence, or a second column of its name, is the answer.
        return {"passed": False, "reason": refused.code, **({"type": None} if kind == "type" else {})}
    series = frame.iloc[:, at]
    if kind == "column":
        return {"passed": True}
    if matches._is_geometry(series):
        return _a_geometry_check(frame, series, at, check, kind)
    try:
        array = matches._arrow(series, name)
    except ReadRefused:
        # Values of more than one kind are the answer.
        return {"passed": False, "reason": "mixed", **({"type": "mixed"} if kind == "type" else {})}
    held = matches._kind(array.type)
    if kind == "type":
        return {"passed": held in TYPES[check["type"]], "type": _TYPE_OF.get(held, "other")}
    if kind in ("range", "among") and held not in _COMPARED + ("empty",):
        raise _refused(400, "not-comparable", f"The column {matches._shown(name)} holds values a {kind} check "
                                              "cannot compare.", {"column": name})
    con.register("t", pa.table({"c": array, "p": pa.array(range(len(frame)), pa.int64())}))
    try:
        if kind == "notEmpty":
            blank = " OR regexp_full_match(c, '\\s*')" if held == "text" else ""
            count, positions = _failing(con, f"c IS NULL{blank}", [], name)
        elif held == "empty":
            count, positions = 0, []
        elif kind == "unique":
            twice = "c IS NOT NULL AND c IN (SELECT c FROM t WHERE c IS NOT NULL GROUP BY c HAVING count(*) > 1)"
            count, positions = _failing(con, twice, [], name,
                                        ordered="min(p) OVER (PARTITION BY c), p")
        elif kind == "range":
            within, params = _bounds(check, held, name)
            count, positions = _failing(con, f"c IS NOT NULL AND NOT ({within})", params, name)
        else:
            given = [matches._compared(value, held, name) for value in check["values"]]
            cast = matches._CASTS.get(held)
            con.register("wanted", pa.table({"v": pa.array(given)}))
            count, positions = _failing(
                con, f"c IS NOT NULL AND c NOT IN (SELECT {f'CAST(v AS {cast})' if cast else 'v'} FROM wanted)",
                [], name)
    finally:
        con.unregister("t")
    return {"passed": count == 0, "failing": count, "rows": _rows_at(frame, at, positions)}


def _a_geometry_check(frame, series, at: int, check: dict, kind: str) -> dict:
    """The answer of the check *check* of *frame*'s geometry, *series*: its
    kind, and whether a row's is missing or empty. Refused 400 for a check
    that compares values."""
    if kind == "type":
        return {"passed": check["type"] == "geometry", "type": "geometry"}
    if kind != "notEmpty":
        raise _refused(400, "not-comparable", f"{matches._shown(check['column'])} is the output's geometry, which a "
                                              f"{kind} check cannot compare.", {"column": check["column"]})
    import numpy as np

    empty = np.flatnonzero((series.isna() | series.is_empty).to_numpy())
    return {"passed": len(empty) == 0, "failing": int(len(empty)),
            "rows": _rows_at(frame, at, [int(position) for position in empty[:ROWS_SHOWN]])}


def checked(value, options, folder) -> dict:
    """The answer of the read ``output.check`` of the stored table *value*,
    as *options* asks it: ``checks``, a list of at most :data:`MOST_CHECKS`
    checks (the module's docstring). ``{rows, checks}``: the table's row
    count, and each check's answer in the order asked: ``passed``, with
    ``failing`` and ``rows`` for a check of its values, ``type`` for a
    ``type`` check, ``count`` for a ``rows`` check, and ``reason`` when its
    column could not be read (``no-column``, ``two-columns``, ``mixed``).
    DuckDB spills in *folder*, the read's own."""
    from utk_curio.sandbox.reads import combine

    # ``names`` is what a read in a child adds of the rasters it staged.
    if not isinstance(options, dict) or set(options) - {"checks", "names"}:
        raise _bad("a check read names its checks")
    checks = options.get("checks")
    if not isinstance(checks, list) or not 1 <= len(checks) <= MOST_CHECKS:
        raise _bad(f"checks is a list of 1 to {MOST_CHECKS} checks")
    kinds = [_valid(check) for check in checks]
    frame = matches._table(value)
    answers = []
    con = combine.duckdb_for_a_read(folder)
    try:
        for check, kind in zip(checks, kinds):
            if kind == "rows":
                count = len(frame)
                answers.append({"passed": check.get("min", 0) <= count <= check.get("max", count), "count": count})
            else:
                answers.append(_a_column_check(con, frame, check, kind))
    finally:
        con.close()
    return {"rows": len(frame), "checks": answers}
