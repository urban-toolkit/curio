"""The rows of a stored table a selection names (the read ``output.match``):
the key values of the rows one condition on a column holds (``where``), of
the n rows with the largest or the smallest values of a column (``top``), or
the values of a list the key column holds, with how many rows hold them
(``values``).

The table is read as a page shows its rows: a plain table with its index
levels as its first columns (``codec.index_as_columns``), a geo table with
its columns. Each column is found by its name, matched exactly, and only the
columns a match reads are handed to DuckDB, under names of the read's own,
so no name the caller gave is ever in the SQL; each value is bound as a
parameter. A key value is a number or a text of at most
:data:`MAX_KEY_CHARS` characters, and a match answers at most
:data:`MOST` of them, a selection tag's cap: more is refused with the
count.
"""
from __future__ import annotations

import math

#: The most key values a match answers, the most values ``values`` and an
#: ``in`` list take, and the most rows ``top`` takes: a selection tag's cap
#: (``code_references.SELECTION_ID_CAP``).
MOST = 10_000

#: The most characters a key value that is a text holds, as an agent's
#: selection keeps it (``shared_selections.MAX_VALUE_CHARS``).
MAX_KEY_CHARS = 256

#: How many of the values a ``values`` match was given that the table does
#: not hold its answer names; it counts the rest.
MISSING_NAMED = 20

#: Each comparison ``where`` takes, as the SQL writes it, and ``in``.
COMPARISONS = {"=": "=", "!=": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
IN = "in"

#: The order ``top`` takes, as the SQL sorts by it.
ORDERS = {"largest": "DESC", "smallest": "ASC"}

#: The kinds of column a value is compared with as a text cast to the
#: column's type, with that type.
_CASTS = {"date": "DATE", "timestamp": "TIMESTAMP", "timestamp-tz": "TIMESTAMPTZ"}

#: The words for each kind of column.
_KIND_WORDS = {
    "number": "numbers", "text": "texts", "boolean": "true or false values", "date": "dates",
    "timestamp": "times", "timestamp-tz": "times",
}


def _refused(status, code, words, meta=None):
    from utk_curio.sandbox.reads import ReadRefused

    return ReadRefused(status, code, words, meta)


def _shown(name) -> str:
    """A column's name as a refusal quotes it: at most 80 characters."""
    text = str(name)
    return repr(text if len(text) <= 80 else text[:80] + "...")


def _table(value):
    """*value* as a page shows its rows: a plain table with its index levels
    as its first columns, a geo table with its columns. Refused 422 for a
    value that is no table."""
    import pandas as pd

    from utk_curio.sandbox.util.codec import index_as_columns, is_geospatial_frame

    if is_geospatial_frame(value):
        return value
    if isinstance(value, pd.DataFrame):
        return index_as_columns(value)
    raise _refused(422, "not-a-table", "This output is not a table, so no rows of it can be selected.")


def _is_geometry(series) -> bool:
    return getattr(series.dtype, "name", "") == "geometry"


def _columns_of(frame) -> str:
    """The columns of *frame* a match can read, as words: at most 30 named."""
    names = [str(label) for label, kind in zip(frame.columns, frame.dtypes) if getattr(kind, "name", "") != "geometry"]
    if not names:
        return "It has no column a selection can read."
    shown = ", ".join(_shown(name) for name in names[:30])
    more = f" and {len(names) - 30} more" if len(names) > 30 else ""
    return f"Its columns are {shown}{more}."


def column_at(frame, name, what: str) -> int:
    """Where the column of *frame* named *name* is, matched exactly: the one
    rule a match and a check (``checks.py``) find a column by. Refused 400
    when *frame* has none of that name, and 422 when it has two."""
    if not isinstance(name, str) or not name:
        raise _refused(400, "bad-read", f"a match names its {what} by its name")
    at = [index for index, label in enumerate(frame.columns) if isinstance(label, str) and label == name]
    if not at:
        raise _refused(400, "no-column", f"This output has no column {_shown(name)}. {_columns_of(frame)}",
                       {"column": name})
    if len(at) > 1:
        raise _refused(422, "two-columns", f"This output has {len(at)} columns named {_shown(name)}, so a "
                                           "selection cannot tell which one to read.", {"column": name})
    return at[0]


def _column(frame, name, what: str):
    """The column of *frame* named *name* (:func:`column_at`), refused 400
    for its geometry."""
    series = frame.iloc[:, column_at(frame, name, what)]
    if _is_geometry(series):
        raise _refused(400, "not-comparable", f"{_shown(name)} is the output's geometry, which a selection "
                                              "cannot compare.", {"column": name})
    return series


def _arrow(series, name):
    """*series* as an Arrow array, a missing value and NaN as null, a
    category as its values. Refused 422 for a column of values of more than
    one kind."""
    import pyarrow as pa

    try:
        array = pa.array(series, from_pandas=True)
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError):
        raise _refused(422, "not-comparable", f"The column {_shown(name)} holds values of more than one kind, "
                                              "which a selection cannot compare.", {"column": name}) from None
    if pa.types.is_dictionary(array.type):
        array = array.cast(array.type.value_type)
    return array


def _kind(type_) -> str | None:
    """The kind of a column of Arrow type *type_*, or None for one a
    selection cannot compare."""
    import pyarrow as pa

    if pa.types.is_integer(type_) or pa.types.is_floating(type_) or pa.types.is_decimal(type_):
        return "number"
    if pa.types.is_string(type_) or pa.types.is_large_string(type_) or (
            hasattr(pa.types, "is_string_view") and pa.types.is_string_view(type_)):
        return "text"
    if pa.types.is_boolean(type_):
        return "boolean"
    if pa.types.is_date(type_):
        return "date"
    if pa.types.is_timestamp(type_):
        return "timestamp-tz" if type_.tz else "timestamp"
    if pa.types.is_null(type_):
        return "empty"
    return None


def _number(value):
    """*value* as a number: a finite number, or a text that spells one;
    None for anything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        # A whole number past a 64-bit integer's range is compared as a float.
        return value if -(2 ** 63) <= value < 2 ** 63 else float(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        text = value.strip()
        try:
            return _number(int(text))
        except ValueError:
            pass
        try:
            number = float(text)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _number_text(value) -> str:
    """A number as the text a column of texts would hold it as."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _compared(value, kind: str, name):
    """*value* as a value of a column of *kind* named *name*: a number, a
    text, true or false, or a text DuckDB casts to a date or a time. Refused
    400 for one that is none of them."""
    if kind == "number":
        number = _number(value)
        if number is not None:
            return number
    elif kind == "text":
        if isinstance(value, str):
            return value
        if _number(value) is not None and not isinstance(value, str):
            return _number_text(value)
    elif kind == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
    elif kind in _CASTS:
        if isinstance(value, str):
            return value
    else:
        raise _refused(400, "not-comparable", f"The column {_shown(name)} holds values a selection cannot compare.",
                       {"column": name})
    raise _refused(400, "not-comparable", f"{_shown(value)} does not compare with {_shown(name)}, a column of "
                                          f"{_KIND_WORDS[kind]}.", {"column": name})


def _key_value(value, kind: str):
    """*value*, one of the values ``values`` names, as a value of a key column
    of *kind*, or None when no row of such a column can hold it."""
    if kind == "number":
        return _number(value)
    if isinstance(value, str):
        return value if len(value) <= MAX_KEY_CHARS else None
    if _number(value) is not None:
        return _number_text(value)
    return None


def _key(frame, name):
    """The key column of *frame* named *name*: its Arrow array and its kind,
    a number or a text. Refused 422 for a column of any other kind."""
    array = _arrow(_column(frame, name, "key"), name)
    kind = _kind(array.type)
    if kind not in ("number", "text", "empty") or _is_decimal(array.type):
        words = _KIND_WORDS.get(kind, "values of another kind")
        raise _refused(422, "key-not-comparable", f"The key column {_shown(name)} holds {words}; a selection "
                                                  "names rows by numbers or texts.", {"column": name})
    return array, kind


def _is_decimal(type_) -> bool:
    import pyarrow as pa

    return pa.types.is_decimal(type_)


def _is_floating(type_) -> bool:
    import pyarrow as pa

    return pa.types.is_floating(type_)


def _keys(rows, name) -> list:
    """The key values of *rows*, each row a tuple that starts with one, each
    once in their order. A text longer than :data:`MAX_KEY_CHARS` is refused
    422."""
    keys, seen = [], set()
    for row in rows:
        value = row[0]
        if isinstance(value, str) and len(value) > MAX_KEY_CHARS:
            raise _refused(422, "key-too-long", f"A value of the key column {_shown(name)} is longer than "
                                                f"{MAX_KEY_CHARS} characters, which a selection cannot hold.",
                           {"column": name})
        seen_as = (isinstance(value, str), value)
        if seen_as not in seen:
            seen.add(seen_as)
            keys.append(value)
    return keys


def _too_many(count) -> Exception:
    return _refused(413, "too-many", f"{count:,} key values match, and a selection holds at most {MOST:,}.",
                    {"count": count})


def _where(con, frame, field, where):
    """The key values of the rows *where*'s one condition holds, each once,
    in the order of their first row, and how many rows it holds."""
    import pyarrow as pa

    if not isinstance(where, dict) or set(where) - {"column", "op", "value"}:
        raise _refused(400, "bad-read", 'where is {"column", "op", "value"}')
    op = where.get("op")
    if op != IN and op not in COMPARISONS:
        raise _refused(400, "bad-read", f"where's op is one of {', '.join(COMPARISONS)} or in")
    keys, key_kind = _key(frame, field)
    column = where.get("column")
    compared = _arrow(_column(frame, column, "column"), column)
    kind = _kind(compared.type)
    if key_kind == "empty" or kind == "empty":
        return {"field": field, "values": [], "rows": 0}
    value = where.get("value")
    cast = _CASTS.get(kind)
    params: list = []
    if op == IN:
        if not isinstance(value, list) or len(value) > MOST:
            raise _refused(400, "bad-read", f"in takes a list of at most {MOST:,} values")
        given = [_compared(item, kind, column) for item in value]
        if not given:
            return {"field": field, "values": [], "rows": 0}
        con.register("wanted", pa.table({"v": pa.array(given)}))
        condition = f"c IN (SELECT {f'CAST(v AS {cast})' if cast else 'v'} FROM wanted)"
    else:
        if isinstance(value, (list, dict)) or value is None:
            raise _refused(400, "bad-read", f"{op} compares with one value")
        params = [_compared(value, kind, column)]
        condition = f"c {COMPARISONS[op]} {f'CAST(? AS {cast})' if cast else '?'}"
    con.register("t", pa.table({"k": keys, "c": compared, "p": pa.array(range(len(frame)), pa.int64())}))
    finite = " AND isfinite(k)" if _is_floating(keys.type) else ""
    held = f"FROM t WHERE {condition} AND k IS NOT NULL{finite}"
    found = _keys(_fetch(con, f"SELECT k {held} GROUP BY k ORDER BY min(p) LIMIT {MOST + 1}", params, column),
                  field)
    if len(found) > MOST:
        raise _too_many(_fetch(con, f"SELECT count(DISTINCT k) {held}", params, column)[0][0])
    rows = _fetch(con, f"SELECT count(*) FROM t WHERE {condition}", params, column)[0][0]
    return {"field": field, "values": found, "rows": rows}


def _top(con, frame, field, top):
    """The key values of the n rows with the largest or the smallest values
    of *top*'s column, rows with no key left out, each once in that order,
    and how many rows it ranked."""
    import pyarrow as pa

    if not isinstance(top, dict) or set(top) - {"column", "n", "order"}:
        raise _refused(400, "bad-read", 'top is {"column", "n", "order"}')
    n = top.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MOST:
        raise _refused(400, "bad-read", f"top's n is a whole number from 1 to {MOST:,}")
    order = top.get("order", "largest")
    if order not in ORDERS:
        raise _refused(400, "bad-read", "top's order is largest or smallest")
    keys, key_kind = _key(frame, field)
    column = top.get("column")
    ranked = _arrow(_column(frame, column, "column"), column)
    kind = _kind(ranked.type)
    if kind is None:
        raise _refused(400, "not-comparable", f"The column {_shown(column)} holds values a selection cannot rank.",
                       {"column": column})
    if key_kind == "empty" or kind == "empty":
        return {"field": field, "values": [], "rows": 0}
    con.register("t", pa.table({"k": keys, "c": ranked, "p": pa.array(range(len(frame)), pa.int64())}))
    finite = " AND isfinite(k)" if _is_floating(keys.type) else ""
    rows = _fetch(con, f"SELECT k FROM t WHERE c IS NOT NULL AND k IS NOT NULL{finite} "
                       f"ORDER BY c {ORDERS[order]}, p LIMIT ?", [n], column)
    return {"field": field, "values": _keys(rows, field), "rows": len(rows)}


def _values(con, frame, field, values):
    """Which of *values* the key column holds, each as the column holds it,
    in their order, those it does not hold (the first
    :data:`MISSING_NAMED`, and how many), and how many rows hold them."""
    import pyarrow as pa

    if not isinstance(values, list) or len(values) > MOST:
        raise _refused(400, "bad-read", f"values is a list of at most {MOST:,} key values")
    keys, key_kind = _key(frame, field)
    asked = [(index, _key_value(value, key_kind)) for index, value in enumerate(values)]
    asked = [(index, value) for index, value in asked if value is not None]
    held: dict = {}
    rows = 0
    if asked and key_kind != "empty":
        con.register("t", pa.table({"k": keys}))
        con.register("wanted", pa.table({
            "i": pa.array([index for index, _value in asked], pa.int64()),
            "v": pa.array([value for _index, value in asked]),
        }))
        held = dict(_fetch(con, "SELECT wanted.i, any_value(t.k) FROM wanted JOIN t ON t.k = wanted.v "
                                "GROUP BY wanted.i", [], field))
        rows = _fetch(con, "SELECT count(*) FROM t WHERE k IN (SELECT v FROM wanted)", [], field)[0][0]
    found = _keys([(held[index],) for index in range(len(values)) if index in held], field)
    missing = [value for index, value in enumerate(values) if index not in held]
    return {"field": field, "values": found, "missing": missing[:MISSING_NAMED], "missingCount": len(missing),
            "rows": rows}


def _fetch(con, sql, params, name):
    """The rows *sql* answers with *params* bound. A value DuckDB cannot
    compare with the column *name* is refused 400."""
    import duckdb

    try:
        return con.execute(sql, params).fetchall()
    except (duckdb.ConversionException, duckdb.BinderException, duckdb.InvalidInputException) as exc:
        raise _refused(400, "not-comparable", f"A value does not compare with {_shown(name)}: "
                                              f"{str(exc).splitlines()[0][:200]}", {"column": name}) from None


def matched(value, options, folder) -> dict:
    """The answer of the read ``output.match`` of the stored table *value*,
    as *options* asks it: ``field``, the key column, and one of ``where``,
    ``top`` and ``values`` (the module's docstring). ``{field, values,
    rows}``, and for ``values`` the ``missing`` ones too. DuckDB spills in
    *folder*, the read's own."""
    from utk_curio.sandbox.reads import combine

    if not isinstance(options, dict):
        raise _refused(400, "bad-read", "a match is a mapping")
    ways = [way for way in ("where", "top", "values") if way in options]
    # ``names`` is what a read in a child adds of the rasters it staged.
    if len(ways) != 1 or set(options) - {"field", "where", "top", "values", "names"}:
        raise _refused(400, "bad-read", "a match names its field and one of where, top and values")
    frame = _table(value)
    field = options.get("field")
    con = combine.duckdb_for_a_read(folder)
    try:
        if ways == ["where"]:
            return _where(con, frame, field, options["where"])
        if ways == ["top"]:
            return _top(con, frame, field, options["top"])
        return _values(con, frame, field, options["values"])
    finally:
        con.close()
