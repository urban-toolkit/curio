"""A JSON Lines file's rows as Parquet parts: the read ``discovery.json_lines``
(``reads/kinds.py``), which the backend asks for a part at a time
(``backend/app/discovery/application/json_lines.py``).

The file is read a line at a time, and its rows are written as Parquet parts,
each ending at the line that brings it to the rows the read is given, or to
the rows of the bytes of lines it is given, so a file of any size takes the
memory of one part. A column with a
``type`` is written as that type in every part. Any other column takes its type
from the part's own values; one whose values in a part are not of one kind
(numbers and text, true and a number, a whole number past 64 bits) holds them
as text there.

What each line gives is ``json_rows.py``'s. A line that gives no rows for a
reason is skipped and counted by that reason, with the first line it happened
on (:class:`Skipped`), as are the values a column's type could not read, left
empty, by column and reason. A blank line is not counted.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from utk_curio.common import json_text


@dataclass
class Skipped:
    """The lines an add read and the rows they gave, across its files, and
    the lines it skipped, by why."""

    lines: int = 0
    rows: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    #: For each reason, where it first happened: the line's number and the
    #: file's path, ``(220, "a/b.jsonl")``.
    first: dict[str, tuple[int, str]] = field(default_factory=dict)
    #: Values a column's type could not read, left empty, by column and why.
    empties: dict[tuple[str, str], int] = field(default_factory=dict)
    first_empty: dict[tuple[str, str], tuple[int, str]] = field(default_factory=dict)

    def skip(self, reason: str, number: int, relpath: str) -> None:
        if reason not in self.counts:
            self.counts[reason] = 0
            self.first[reason] = (number, relpath)
        self.counts[reason] += 1

    def empty(self, column: str, reason: str, number: int, relpath: str) -> None:
        key = (column, reason)
        if key not in self.empties:
            self.empties[key] = 0
            self.first_empty[key] = (number, relpath)
        self.empties[key] += 1

    def add(self, other: "Skipped") -> None:
        """Count what *other*, a later part's or file's, read and skipped
        too; a reason's first line stays the earliest."""
        self.lines += other.lines
        self.rows += other.rows
        for reason, count in other.counts.items():
            if reason not in self.counts:
                self.counts[reason] = 0
                self.first[reason] = other.first[reason]
            self.counts[reason] += count
        for key, count in other.empties.items():
            if key not in self.empties:
                self.empties[key] = 0
                self.first_empty[key] = other.first_empty[key]
            self.empties[key] += count

    def as_json(self, places: "Places") -> dict:
        """What a read of one file's lines answers of it: each reason a line
        was skipped for and each column a value was left empty in by its
        place in *places* (one not there by its words), and each
        reason's first line by its number alone, the file's path being the
        asker's own (:meth:`from_json`)."""
        reasons = _places_of(places.reasons)
        columns = _places_of(places.columns)
        return {
            "lines": self.lines,
            "rows": self.rows,
            "reasons": [
                [reasons.get(reason, reason), count, self.first[reason][0]] for reason, count in self.counts.items()
            ],
            "empties": [
                [columns.get(column, column), reason, count, self.first_empty[(column, reason)][0]]
                for (column, reason), count in self.empties.items()
            ],
        }

    @classmethod
    def from_json(cls, answer: dict, relpath: str, places: "Places") -> "Skipped":
        """The counts a read of the file at *relpath* answered
        (:meth:`as_json`), each reason and column it named by its place in
        *places* put back in words."""
        skipped = cls(lines=int(answer["lines"]), rows=int(answer["rows"]))
        for named, count, first in answer["reasons"]:
            reason = _word(places.reasons, named)
            skipped.counts[reason] = int(count)
            skipped.first[reason] = (int(first), relpath)
        for named, reason, count, first in answer["empties"]:
            key = (_word(places.columns, named), str(reason))
            skipped.empties[key] = int(count)
            skipped.first_empty[key] = (int(first), relpath)
        return skipped

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def note(self) -> str | None:
        """What the add says of the lines it skipped and the values it left
        empty, or None when it did neither."""
        said = []
        if self.total:
            reasons = "; ".join(
                f"{count:,} {reason} (first at {_where(self.first[reason])})"
                for reason, count in sorted(self.counts.items(), key=lambda item: -item[1])
            )
            said.append(f"{self.total:,} of {self.lines:,} lines skipped: {reasons}")
        emptied = sum(self.empties.values())
        if emptied:
            reasons = "; ".join(
                f"{count:,} of {column} {reason} (first at {_where(self.first_empty[(column, reason)])})"
                for (column, reason), count in sorted(self.empties.items(), key=lambda item: -item[1])
            )
            said.append(f"{emptied:,} {'value' if emptied == 1 else 'values'} left empty: {reasons}")
        return ". ".join(said) or None


def _where(first: tuple[int, str]) -> str:
    """Where a reason first happened, as a note says it: ``line 220 of
    a/b.jsonl``."""
    number, relpath = first
    return f"line {number:,} of {relpath}"


@dataclass(frozen=True)
class Places:
    """What a read's answer names by its place (:meth:`Skipped.as_json`):
    the reasons a line is skipped for and the columns a row holds, which the
    read and its asker build alike from the table's options (:meth:`of`).
    An answer beside a part the read wrote travels in one header line, so it
    holds a number where the options' paths and names would be."""

    reasons: tuple[str, ...]
    columns: tuple[str, ...]

    @classmethod
    def of(cls, rows, max_line_bytes: int) -> "Places":
        """The places for the lines of a table whose options read as *rows*
        (``json_rows.LineRows``), a line longer than *max_line_bytes* being
        skipped."""
        from utk_curio.sandbox.reads import json_rows

        return cls(reasons=(_too_long(max_line_bytes), *json_rows.skip_reasons(rows)), columns=rows.names or ())


def _places_of(words: tuple[str, ...]) -> dict[str, int]:
    places: dict[str, int] = {}
    for place, word in enumerate(words):
        places.setdefault(word, place)
    return places


def _word(words: tuple[str, ...], named) -> str:
    """What an answer named by its place in *words*, or by its words."""
    return words[named] if type(named) is int else str(named)


def _too_long(max_line_bytes: int) -> str:
    """Why a line longer than *max_line_bytes* is skipped."""
    return f"longer than {_size(max_line_bytes)}"


def part(
    path, relpath: str, rows, dest, *, offset: int, line: int, rows_per_part: int, bytes_per_part: int,
    max_line_bytes: int,
) -> tuple[int | None, int, Skipped, bool]:
    """Write the next part of the rows of the JSON Lines file at *path* as
    Parquet at *dest*: the rows of its lines from byte *offset* on, the
    first of them line *line* + 1, as *rows* (``json_rows.LineRows``) says
    each line gives, up to the line that brings the part to *rows_per_part*
    rows or to the rows of *bytes_per_part* bytes of lines, or to the end of
    the file; a line longer than *max_line_bytes* is skipped. Returns
    ``(offset, line, skipped, written)``: the byte the next part starts at,
    None at the end of the file, the number of the last line read, what the
    lines gave and skipped, and whether they gave a row, which only then
    writes *dest*. *relpath* is how a skipped line names the file. The part
    is the read's own (``reads.written_now``)."""
    from utk_curio.sandbox.reads import geo_open, json_rows, written_now

    geo_open.require("json")
    names = rows.names
    types = rows.types
    skipped = Skipped()
    pending: list[Any] = []
    pending_bytes = 0
    number = line

    def empty(column: str, reason: str) -> None:
        skipped.empty(column, reason, number, relpath)

    with open(path, "rb") as handle:
        handle.seek(offset)
        while len(pending) < rows_per_part and pending_bytes < bytes_per_part:
            text = handle.readline(max_line_bytes + 1)
            if not text:
                break
            number += 1
            if len(text) > max_line_bytes:
                # Over the bound with no line break: the rest of it is dropped.
                while text and not text.endswith(b"\n"):
                    text = handle.readline(max_line_bytes + 1)
                skipped.lines += 1
                skipped.skip(_too_long(max_line_bytes), number, relpath)
                continue
            if not text.strip():
                continue
            skipped.lines += 1
            try:
                got = json_rows.rows_of(json_rows.read_line(text), rows, empty)
            except json_rows.LineSkipped as exc:
                skipped.skip(exc.reason, number, relpath)
                continue
            pending.extend(got)
            skipped.rows += len(got)
            pending_bytes += len(text)
        reached = handle.tell()
        ended = reached >= os.fstat(handle.fileno()).st_size
    if pending:
        with written_now():
            _write_part(pending, names, types, dest)
    return (None if ended else reached), number, skipped, bool(pending)


def _size(count: int) -> str:
    mib = 1024 * 1024
    return f"{count // mib} MiB" if count % mib == 0 else f"{count:,} bytes"


def _write_part(
    pending: list[Any], names: tuple[str, ...] | None, types: tuple[str | None, ...] | None, part,
) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    if names is None or types is None:
        # Every line's own fields: the columns are each name a line used, in
        # the order they first came, and a line without one has null there.
        order: dict[str, None] = {}
        for row in pending:
            for name in row:
                order.setdefault(name, None)
        arrays = {name: _array([row.get(name) for row in pending]) for name in order}
    else:
        arrays = {
            name: _array(list(values)) if kind is None else pa.array(list(values), type=_arrow_type(kind))
            for name, kind, values in zip(names, types, zip(*pending))
        }
    pq.write_table(pa.table(arrays), part)


def _arrow_type(kind: str):
    """The Arrow type a typed column is written as. A ``timestamp`` is UTC
    nanoseconds with no zone attached, which the combine keeps to the
    nanosecond on every DuckDB; one with a zone it holds to the microsecond
    before DuckDB 2."""
    import pyarrow as pa

    return {
        "timestamp": pa.timestamp("ns"), "int": pa.int64(), "float": pa.float64(),
        "string": pa.string(), "bool": pa.bool_(),
    }[kind]


def _array(values: list[Any]):
    """One part's values of one column, as Arrow types them; as text when
    they are not all of one kind."""
    import pyarrow as pa

    try:
        array = pa.array(values)
    except (pa.ArrowInvalid, pa.ArrowTypeError, OverflowError):
        return _as_text(values)
    # Arrow reads [1.5, false] as [1.5, 0.0]: true and false are not numbers.
    if pa.types.is_floating(array.type) and any(value is True or value is False for value in values):
        return _as_text(values)
    return array


def _as_text(values: list[Any]):
    import pyarrow as pa

    return pa.array(
        [value if value is None or isinstance(value, str) else json_text.dumps(value) for value in values],
        type=pa.string(),
    )
