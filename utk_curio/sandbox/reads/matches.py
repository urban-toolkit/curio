"""The rows of a stored table a selection names (the read ``output.match``):
the key values of the rows one condition on a column holds (``where``), of
the n rows with the largest or the smallest values of a column (``top``), or
the values of a list the key column holds, with how many rows hold them
(``values``). A ``top`` whose cut falls in a tie, rows past it holding the
value of the last row it took, says so (``tie``): that value, how many of
them and the first :data:`TIED_NAMED`, and for key values whether a
``where`` on that value takes exactly the top and the tie (:func:`_tie`).

With ``rows``, a match answers the rows themselves instead, as an agent's
``node.output.read`` reads them: how many rows match and the first of them,
at most :data:`MAX_ROWS`, each with its position in the table and its cells,
a text cut past :data:`MAX_CELL_CHARS`. With ``at``, it answers the one row
at a position, its cells whole, and how many rows the table holds, as
``node.output.picture`` reads the file a row names.

The table is read as a page shows its rows: a plain table with its index
levels as its first columns (``codec.index_as_columns``), a geo table with
those that have a name after its own (``codec.named_levels_as_columns``).
Each column is found by its name, matched exactly, and only the
columns a match reads are handed to DuckDB, under names of the read's own,
so no name the caller gave is ever in the SQL; each value is bound as a
parameter. A key value is a number or a text of at most
:data:`MAX_KEY_CHARS` characters, and a match answers at most
:data:`MOST` of them, a selection tag's cap: more is refused with the
count.
"""
from __future__ import annotations

import contextlib
import json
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

#: How many of what ties past a ``top``'s cut its answer names, the key
#: values or with ``rows`` the positions; it counts the rest.
TIED_NAMED = 20
#: How many rows of the key values past a ``top``'s cut are read at a time,
#: until more than :data:`MOST` of them are found (:func:`_tied_keys`).
TIED_READ_ROWS = 10_000
#: The value of the last row a ``top`` takes, as the SQL reads it: kept in
#: the read's connection (:func:`_cut_at`), never brought into Python.
_CUT_VALUE = "getvariable('tie_cut').c"

#: The most rows a match with ``rows`` answers.
MAX_ROWS = 50
#: The most columns of each row a match with ``rows`` answers, as an agent's
#: summary of an output lists (``upstream_schema.MAX_COLUMNS``).
MAX_ROW_COLUMNS = 60
#: The most characters of a text a match with ``rows`` answers of a cell: a
#: longer one is cut and ends with :data:`CUT`. A list or a dictionary is
#: its JSON text, cut so.
MAX_CELL_CHARS = 256
#: What ends a cell's text that was cut.
CUT = "…"
#: The most bytes of JSON the rows a match with ``rows`` answers hold: the
#: rows past it are named by their positions alone (``notShown``).
MAX_ROWS_BYTES = 400_000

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
    as its first columns, a geo table with those that have a name after its
    own. Refused 422 for a value that is no table."""
    import pandas as pd

    from utk_curio.sandbox.util.codec import index_as_columns, is_geospatial_frame, named_levels_as_columns

    if is_geospatial_frame(value):
        return named_levels_as_columns(value)[0]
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


def values_at(value, field, rows) -> list:
    """The key values the *rows* of the stored table *value*, by their places,
    hold in the column *field*, each once, in their order: what
    :func:`matched` answers of rows a read has found by itself. Refused as a
    match by that column is."""
    keys, kind = _key(_table(value), field)
    if kind == "empty":
        return []
    held = keys.take(rows).to_pylist()
    return _keys([(one,) for one in held if one is not None and (isinstance(one, str) or math.isfinite(one))], field)


def _too_many(count) -> Exception:
    return _refused(413, "too-many", f"{count:,} key values match, and a selection holds at most {MOST:,}.",
                    {"count": count})


def _where_op(where) -> str:
    """The op of *where*, ``{"column", "op", "value"}``, its shape checked."""
    if not isinstance(where, dict) or set(where) - {"column", "op", "value"}:
        raise _refused(400, "bad-read", 'where is {"column", "op", "value"}')
    op = where.get("op")
    if op != IN and op not in COMPARISONS:
        raise _refused(400, "bad-read", f"where's op is one of {', '.join(COMPARISONS)} or in")
    return op


def _compared_column(frame, where):
    """The column of *frame* that *where* compares: its Arrow array, its kind
    and its name."""
    column = where.get("column")
    compared = _arrow(_column(frame, column, "column"), column)
    return compared, _kind(compared.type), column


def _condition(con, where, op, kind, column):
    """The SQL that tests *where*'s one condition on the column ``c``, of
    *kind* and named *column*, and its parameters; None for ``in`` with no
    values, which no row holds."""
    import pyarrow as pa

    value = where.get("value")
    cast = _CASTS.get(kind)
    if op == IN:
        if not isinstance(value, list) or len(value) > MOST:
            raise _refused(400, "bad-read", f"in takes a list of at most {MOST:,} values")
        given = [_compared(item, kind, column) for item in value]
        if not given:
            return None, []
        con.register("wanted", pa.table({"v": pa.array(given)}))
        return f"c IN (SELECT {f'CAST(v AS {cast})' if cast else 'v'} FROM wanted)", []
    if isinstance(value, (list, dict)) or value is None:
        raise _refused(400, "bad-read", f"{op} compares with one value")
    return f"c {COMPARISONS[op]} {f'CAST(? AS {cast})' if cast else '?'}", [_compared(value, kind, column)]


def _where(con, frame, field, where):
    """The key values of the rows *where*'s one condition holds, each once,
    in the order of their first row, and how many rows it holds."""
    import pyarrow as pa

    op = _where_op(where)
    keys, key_kind = _key(frame, field)
    compared, kind, column = _compared_column(frame, where)
    if key_kind == "empty" or kind == "empty":
        return {"field": field, "values": [], "rows": 0}
    condition, params = _condition(con, where, op, kind, column)
    if condition is None:
        return {"field": field, "values": [], "rows": 0}
    con.register("t", pa.table({"k": keys, "c": compared, "p": pa.array(range(len(frame)), pa.int64())}))
    finite = " AND isfinite(k)" if _is_floating(keys.type) else ""
    held = f"FROM t WHERE {condition} AND k IS NOT NULL{finite}"
    found = _keys(_fetch(con, f"SELECT k {held} GROUP BY k ORDER BY min(p) LIMIT {MOST + 1}", params, column),
                  field)
    if len(found) > MOST:
        raise _too_many(_fetch(con, f"SELECT count(DISTINCT k) {held}", params, column)[0][0])
    rows = _fetch(con, f"SELECT count(*) FROM t WHERE {condition}", params, column)[0][0]
    return {"field": field, "values": found, "rows": rows}


def _top_asked(top):
    """The n and the order of *top*, ``{"column", "n", "order"}``, its shape
    checked."""
    if not isinstance(top, dict) or set(top) - {"column", "n", "order"}:
        raise _refused(400, "bad-read", 'top is {"column", "n", "order"}')
    n = top.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MOST:
        raise _refused(400, "bad-read", f"top's n is a whole number from 1 to {MOST:,}")
    order = top.get("order", "largest")
    if order not in ORDERS:
        raise _refused(400, "bad-read", "top's order is largest or smallest")
    return n, order


def _ranked_column(frame, top):
    """The column of *frame* that *top* ranks by: its Arrow array, its kind
    and its name. Refused 400 for one a selection cannot rank."""
    column = top.get("column")
    ranked = _arrow(_column(frame, column, "column"), column)
    kind = _kind(ranked.type)
    if kind is None:
        raise _refused(400, "not-comparable", f"The column {_shown(column)} holds values a selection cannot rank.",
                       {"column": column})
    return ranked, kind, column


def _top(con, frame, field, top):
    """The key values of the n rows with the largest or the smallest values
    of *top*'s column, rows with no key left out, each once in that order,
    how many rows it ranked, and the tie at its cut (:func:`_tie`)."""
    import pyarrow as pa

    n, order = _top_asked(top)
    keys, key_kind = _key(frame, field)
    ranked, kind, column = _ranked_column(frame, top)
    if key_kind == "empty" or kind == "empty":
        return {"field": field, "values": [], "rows": 0}
    con.register("t", pa.table({"k": keys, "c": ranked, "p": pa.array(range(len(frame)), pa.int64())}))
    finite = " AND isfinite(k)" if _is_floating(keys.type) else ""
    held = f"c IS NOT NULL AND k IS NOT NULL{finite}"
    rows = _fetch(con, f"SELECT k FROM t WHERE {held} ORDER BY c {ORDERS[order]}, p LIMIT ?", [n], column)
    values = _keys(rows, field)
    tie = _tie(con, frame, held=held, n=n, order=order, column=column, kind=kind, taken=values)
    return {"field": field, "values": values, "rows": len(rows), **tie}


def _tie(con, frame, *, held: str, n: int, order: str, column: str, kind: str, taken=None) -> dict:
    """``{"tie": ...}`` when rows of the table ``t`` past the cut of a top
    *n* of *order* by *column*, of *kind*, the rows *held* holds ranked as
    :func:`_top` ranks them, hold the value of the last row it took, so only
    their order left them out; else ``{}``. It says that value as that row's
    cell in *frame* reads (``at``, :func:`_tie_value`), how many of them
    (``count``) and the first :data:`TIED_NAMED`. With *taken*, the key
    values the top took, they are the key values of those rows the top took
    none of (``values``, :func:`_tied_keys`), counted to :data:`MOST` + 1
    at most, and ``exact`` says whether a ``where`` on ``at`` takes exactly
    the top's rows and theirs (:func:`_where_takes_it`); else they are the
    rows themselves, by their positions (``positions``). The cut is found
    once, and its value stays in the SQL (:func:`_cut_at`).

    Which rows tie is a test of each row the scan hands on, never a filter
    of the scan itself: DuckDB gives such a filter to Arrow's scan of the
    table, whose memory then grows with the rows it passes."""
    cut = _cut_at(con, held, n, order, column)
    if cut is None:
        return {}
    tied = f"{held} AND c = {_CUT_VALUE} AND p > {int(cut)}"
    if taken is None:
        count, first = _fetch(con, f"SELECT count(*) FILTER (WHERE {tied}), "
                                   f"min(p, {TIED_NAMED}) FILTER (WHERE {tied}) FROM t", [], column)[0]
        named = {"positions": sorted(first or [])}
    else:
        count, values, all_held = _tied_keys(con, tied, column, taken)
        named = {"values": values}
    if not count:
        return {}
    at = _tie_value(frame, column, cut)
    if taken is not None:
        named["exact"] = all_held and _where_takes_it(con, held, order, column, kind, at)
    return {"tie": {"at": at, "count": count, **named}}


def _cut_at(con, held: str, n: int, order: str, column) -> int | None:
    """The position of the last row a top *n* of *order* takes of the rows
    of the table ``t`` *held* holds, ranked as :func:`_top` ranks them, its
    value kept in the connection as :data:`_CUT_VALUE`, both from one
    ranking; None when fewer rows than *n* are held."""
    _fetch(con, f"SET VARIABLE tie_cut = (SELECT {{'c': c, 'p': p}} FROM t WHERE {held} "
                f"ORDER BY c {ORDERS[order]}, p LIMIT 1 OFFSET {int(n) - 1})", [], column)
    return _fetch(con, "SELECT getvariable('tie_cut').p", [], column)[0][0]


def _tie_value(frame, column: str, position: int):
    """The value of *column* in the row of *frame* at *position*, as a row's
    cell reads it (:func:`_cell`, cut past :data:`MAX_CELL_CHARS`), but a
    number that is not finite, which a cell reads as null, as its text:
    ``inf`` or ``-inf``."""
    import numpy as np

    value = _column(frame, column, "column").iat[int(position)]
    if isinstance(value, (float, np.floating)) and not math.isfinite(value):
        return str(float(value))
    return _cell(value, cut=True)


def _tied_keys(con, tied: str, column, taken: list) -> tuple[int, list, bool]:
    """The key values of the rows of the table ``t`` that *tied* holds and
    *taken* holds none of, each once in the order of its first row: how
    many, at most :data:`MOST` + 1, the first :data:`TIED_NAMED` of those a
    selection can hold (a text of at most :data:`MAX_KEY_CHARS` characters,
    or a number), and whether it can hold each. They are read
    :data:`TIED_READ_ROWS` rows at a time, in the table's order, which
    DuckDB keeps, until more than :data:`MOST` are found, so no more of them
    are held at once."""
    import pyarrow.compute as pc

    took = {(isinstance(key, str), key) for key in taken}
    found: dict = {}
    with _comparing(column):
        # ``sql``, not ``execute``: from DuckDB 2.0 on, an Arrow reader of an
        # executed statement holds all of its rows before it gives the first.
        reader = con.sql(f"SELECT k FROM (SELECT CASE WHEN {tied} THEN k END AS k FROM t) "
                         f"WHERE k IS NOT NULL").to_arrow_reader(TIED_READ_ROWS)
        try:
            for batch in reader:
                for key in pc.unique(batch.column(0)).to_pylist():
                    seen_as = (isinstance(key, str), key)
                    if seen_as not in took:
                        found.setdefault(seen_as, key)
                if len(found) > MOST:
                    break
        finally:
            reader.close()
    held = [key for key in found.values() if not (isinstance(key, str) and len(key) > MAX_KEY_CHARS)]
    return min(len(found), MOST + 1), held[:TIED_NAMED], len(held) == len(found)


def _where_takes_it(con, held: str, order: str, column, kind: str, at) -> bool:
    """Whether a ``where`` on *column* of *kind* with the value *at*, ``>=``
    for the largest or ``<=`` for the smallest, read as :func:`_where` reads
    it, holds each row of the table ``t`` *held* holds that the cut's own
    value (:data:`_CUT_VALUE`) holds, and no other. A value cut short, a
    time past its microseconds, which ``where`` reads to the microsecond, or
    a number that is not finite, which it does not compare, does not."""
    from utk_curio.sandbox.reads import ReadRefused

    op = ">=" if order == "largest" else "<="
    try:
        condition, params = _condition(con, {"value": at}, op, kind, column)
        off = _fetch(con, f"SELECT count(*) FROM (SELECT 1 FROM t WHERE {held} "
                          f"AND (c {op} {_CUT_VALUE}) <> ({condition}) LIMIT 1)", params, column)
    except ReadRefused:
        return False
    return off[0][0] == 0


def _held_values(con, frame, field, values):
    """Which of *values* the key column *field* holds: by each one's place in
    *values*, the value as the column holds it; and whether any could be
    held, the tables ``t`` (the key ``k`` and each row's position ``p``) and
    ``wanted`` then registered."""
    import pyarrow as pa

    if not isinstance(values, list) or len(values) > MOST:
        raise _refused(400, "bad-read", f"values is a list of at most {MOST:,} key values")
    keys, key_kind = _key(frame, field)
    asked = [(index, _key_value(value, key_kind)) for index, value in enumerate(values)]
    asked = [(index, value) for index, value in asked if value is not None]
    if not asked or key_kind == "empty":
        return {}, False
    con.register("t", pa.table({"k": keys, "p": pa.array(range(len(frame)), pa.int64())}))
    con.register("wanted", pa.table({
        "i": pa.array([index for index, _value in asked], pa.int64()),
        "v": pa.array([value for _index, value in asked]),
    }))
    held = dict(_fetch(con, "SELECT wanted.i, any_value(t.k) FROM wanted JOIN t ON t.k = wanted.v "
                            "GROUP BY wanted.i", [], field))
    return held, True


def _values(con, frame, field, values):
    """Which of *values* the key column holds, each as the column holds it,
    in their order, those it does not hold (the first
    :data:`MISSING_NAMED`, and how many), and how many rows hold them."""
    held, asked = _held_values(con, frame, field, values)
    rows = _fetch(con, "SELECT count(*) FROM t WHERE k IN (SELECT v FROM wanted)", [], field)[0][0] if asked else 0
    found = _keys([(held[index],) for index in range(len(values)) if index in held], field)
    missing = [value for index, value in enumerate(values) if index not in held]
    return {"field": field, "values": found, "missing": missing[:MISSING_NAMED], "missingCount": len(missing),
            "rows": rows}


def _fetch(con, sql, params, name):
    """The rows *sql* answers with *params* bound. A value DuckDB cannot
    compare with the column *name* is refused 400 (:func:`_comparing`)."""
    with _comparing(name):
        return con.execute(sql, params).fetchall()


@contextlib.contextmanager
def _comparing(name):
    """A read of the block, in which a value DuckDB cannot compare with the
    column *name* is refused 400."""
    import duckdb

    try:
        yield
    except (duckdb.ConversionException, duckdb.BinderException, duckdb.InvalidInputException) as exc:
        raise _refused(400, "not-comparable", f"A value does not compare with {_shown(name)}: "
                                              f"{str(exc).splitlines()[0][:200]}", {"column": name}) from None


# ── the rows themselves (``rows`` and ``at``) ────────────────────────────────

def _positions(con, condition, params, name, rows) -> tuple[int, list]:
    """How many rows of the table ``t`` *condition* holds, and the positions
    of the first *rows* of them."""
    count = _fetch(con, f"SELECT count(*) FROM t WHERE {condition}", params, name)[0][0]
    found = _fetch(con, f"SELECT p FROM t WHERE {condition} ORDER BY p LIMIT {int(rows)}", params, name)
    return count, [position for (position,) in found]


def _rows_where(con, frame, where, rows) -> tuple[int, list]:
    """How many rows *where*'s one condition holds, and the positions of the
    first *rows* of them, as :func:`_where` reads the condition."""
    import pyarrow as pa

    op = _where_op(where)
    compared, kind, column = _compared_column(frame, where)
    if kind == "empty":
        return 0, []
    condition, params = _condition(con, where, op, kind, column)
    if condition is None:
        return 0, []
    con.register("t", pa.table({"c": compared, "p": pa.array(range(len(frame)), pa.int64())}))
    return _positions(con, condition, params, column, rows)


def _rows_top(con, frame, top, rows) -> tuple[int, list, dict]:
    """How many rows *top* ranks, at most its n, the positions of the first
    *rows* of them in their rank, as :func:`_top` ranks them, and the tie at
    its cut, by the rows' positions (:func:`_tie`)."""
    import pyarrow as pa

    n, order = _top_asked(top)
    ranked, kind, column = _ranked_column(frame, top)
    if kind == "empty":
        return 0, [], {}
    con.register("t", pa.table({"c": ranked, "p": pa.array(range(len(frame)), pa.int64())}))
    held = _fetch(con, "SELECT count(*) FROM t WHERE c IS NOT NULL", [], column)[0][0]
    found = _fetch(con, f"SELECT p FROM t WHERE c IS NOT NULL ORDER BY c {ORDERS[order]}, p LIMIT ?",
                   [min(n, rows)], column)
    tie = _tie(con, frame, held="c IS NOT NULL", n=n, order=order, column=column, kind=kind)
    return min(n, held), [position for (position,) in found], tie


def _cut(text: str) -> str:
    return text if len(text) <= MAX_CELL_CHARS else text[:MAX_CELL_CHARS] + CUT


def _cell(value, *, cut: bool):
    """A cell as a row's answer holds it: null for a missing value, a finite
    number, true or false, or a text; a geometry as its type, ``<Point>``;
    bytes as how many; a time or any other value as its text. With *cut*, a
    text past :data:`MAX_CELL_CHARS` is cut and ends with :data:`CUT`, and a
    list or a dictionary is its JSON text, cut so; else they are kept whole,
    their items as cells."""
    import decimal

    import numpy as np
    import pandas as pd

    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating, decimal.Decimal)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(value))} bytes>"
    geometry = getattr(value, "geom_type", None)
    if isinstance(geometry, str):
        return f"<{geometry}>"
    if isinstance(value, dict):
        kept = {str(key): _cell(item, cut=False) for key, item in value.items()}
    elif isinstance(value, (list, tuple, np.ndarray)):
        kept = [_cell(item, cut=False) for item in value]
    else:
        return _cut(str(value)) if cut else str(value)
    return _cut(json.dumps(kept, ensure_ascii=False)) if cut else kept


def _rows_at(frame, positions, *, cut: bool) -> list:
    """The rows of *frame* at *positions*, in their order: each its position,
    ``row``, and its cells by column, with *cut* those of its first
    :data:`MAX_ROW_COLUMNS` columns, each read with its column's own type."""
    names = [str(label) for label in frame.columns]
    columns = range(min(len(names), MAX_ROW_COLUMNS) if cut else len(names))
    return [{"row": int(position), "cells": {names[at]: _cell(frame.iat[int(position), at], cut=cut) for at in columns}}
            for position in positions]


def _rows_answer(frame, count: int, positions: list) -> dict:
    """What a match with ``rows`` answers: *count*, the rows that match, and
    the rows at *positions* (:func:`_rows_at`), as many as fit
    :data:`MAX_ROWS_BYTES`, the rest by their positions alone."""
    shown, not_shown, used = [], [], 0
    for row in _rows_at(frame, positions, cut=True):
        size = len(json.dumps(row, ensure_ascii=False).encode("utf-8"))
        if not_shown or used + size > MAX_ROWS_BYTES:
            not_shown.append(row["row"])
            continue
        used += size
        shown.append(row)
    answer: dict = {"count": count, "rows": shown}
    if not_shown:
        answer["notShown"] = not_shown
    if len(frame.columns) > MAX_ROW_COLUMNS:
        answer["columnsElided"] = len(frame.columns) - MAX_ROW_COLUMNS
    return answer


def _rows(con, frame, way: str, options: dict, rows: int) -> dict:
    """The rows a match with ``rows`` answers, by *way*: ``{count, rows}``,
    with ``notShown`` and ``columnsElided`` when some were left out, for
    ``top`` the ``tie`` at its cut, and for ``values`` the ``missing`` ones,
    as :func:`_values` names them."""
    if way == "where":
        return _rows_answer(frame, *_rows_where(con, frame, options["where"], rows))
    if way == "top":
        count, positions, tie = _rows_top(con, frame, options["top"], rows)
        return {**_rows_answer(frame, count, positions), **tie}
    field, values = options.get("field"), options["values"]
    held, asked = _held_values(con, frame, field, values)
    count, positions = _positions(con, "k IN (SELECT v FROM wanted)", [], field, rows) if asked else (0, [])
    missing = [value for index, value in enumerate(values) if index not in held]
    return {**_rows_answer(frame, count, positions), "missing": missing[:MISSING_NAMED],
            "missingCount": len(missing)}


def _row_of(value, options) -> dict:
    """What a match with ``at`` answers: the row at that position, its cells
    whole (:func:`_rows_at`), and how many rows the table holds. Refused 400
    for a position that is no whole number from 0, and for one past the
    table's end, with its count."""
    if set(options) - {"at", "names"}:
        raise _refused(400, "bad-read", "a read of one row names its position alone")
    at = options["at"]
    if isinstance(at, bool) or not isinstance(at, int) or at < 0:
        raise _refused(400, "bad-read", "at is a row's position, a whole number from 0")
    frame = _table(value)
    if at >= len(frame):
        raise _refused(400, "no-row", f"No row {at}: the table holds {len(frame):,} rows.", {"count": len(frame)})
    return {"count": len(frame), **_rows_at(frame, [at], cut=False)[0]}


def _at_places(value, options) -> dict:
    """What a match with ``places``, rows of the table by their positions,
    answers: the key values they hold (:func:`values_at`) and how many rows
    they are. Refused 400 for a place that is no row of the table."""
    if set(options) - {"field", "places", "names"}:
        raise _refused(400, "bad-read", "a match by places names its field alone beside them")
    table, places = _table(value), options["places"]
    if not isinstance(places, list) or not all(
            isinstance(at, int) and not isinstance(at, bool) and 0 <= at < len(table) for at in places):
        raise _refused(400, "bad-read", "places are the positions of rows of the table, whole numbers from 0")
    field = options.get("field")
    return {"field": field, "values": values_at(value, field, places) if places else [], "rows": len(places)}


def matched(value, options, folder) -> dict:
    """The answer of the read ``output.match`` of the stored table *value*,
    as *options* asks it: ``field``, the key column, and one of ``where``,
    ``top`` and ``values`` (the module's docstring). ``{field, values,
    rows}``, for ``top`` a ``tie`` at its cut, and for ``values`` the
    ``missing`` ones too. With ``places``, the key values of the rows there
    (:func:`_at_places`). With ``rows``, a
    whole number from 1 to :data:`MAX_ROWS`, the rows themselves
    (:func:`_rows`), ``field`` naming the column ``values`` reads; with
    ``at`` alone, the one row at that position (:func:`_row_of`). DuckDB
    spills in *folder*, the read's own."""
    from utk_curio.sandbox.reads import combine

    if not isinstance(options, dict):
        raise _refused(400, "bad-read", "a match is a mapping")
    if "at" in options:
        return _row_of(value, options)
    if "places" in options:
        return _at_places(value, options)
    ways = [way for way in ("where", "top", "values") if way in options]
    # ``names`` is what a read in a child adds of the rasters it staged.
    if len(ways) != 1 or set(options) - {"field", "where", "top", "values", "rows", "names"}:
        raise _refused(400, "bad-read", "a match names its field and one of where, top and values")
    rows = options.get("rows")
    if rows is not None and (isinstance(rows, bool) or not isinstance(rows, int) or not 1 <= rows <= MAX_ROWS):
        raise _refused(400, "bad-read", f"rows is a whole number from 1 to {MAX_ROWS}")
    frame = _table(value)
    field = options.get("field")
    con = combine.duckdb_for_a_read(folder)
    try:
        if rows is not None:
            return _rows(con, frame, ways[0], options, rows)
        if ways == ["where"]:
            return _where(con, frame, field, options["where"])
        if ways == ["top"]:
            return _top(con, frame, field, options["top"])
        return _values(con, frame, field, options["values"])
    finally:
        con.close()
