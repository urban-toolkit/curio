"""Read a JSON Lines file into Parquet parts, as its resource's options say.

Each part is written by a read ``discovery.json_lines``
(``sandbox/reads/json_lines.py``, through ``backend/app/reads.py``): by the
sandbox, in a process of its own, when isolation is on, from a copy of the
file in the read inbox. The read takes the file a line at a time from where
the part before ended, up to the line that brings the part to
``ROWS_PER_PART`` rows, or to the rows of ``BYTES_PER_PART`` bytes of lines,
so a file of any size takes the memory of one part. A column with a ``type`` is written as that type in every part.
Any other column takes its type from the part's own values; one whose values
in a part are not of one kind (numbers and text, true and a number, a whole
number past 64 bits) holds them as text there. The parts of every file are
then combined as any table's files are (``combine_tables``), where DuckDB
gives each column one type across them.

What each line gives is ``sandbox/reads/json_rows.py``'s. A line that gives
no rows for a reason is skipped and counted by that reason, with the first
line it happened on (:class:`Skipped`), and the add says so in its message
and in the dataset's description, as it says how many values a column's
type could not read, left empty, by column and reason. A blank line is not
counted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from utk_curio.backend.app import reads
from utk_curio.sandbox.reads.json_lines import Places, Skipped

#: Rows held before a part is written.
ROWS_PER_PART = 100_000

#: Bytes of lines read before a part is written, whatever its row count.
BYTES_PER_PART = 64 * 1024 * 1024

#: A longer line is skipped, so a file with no line breaks cannot fill memory.
MAX_LINE_BYTES = 16 * 1024 * 1024


@dataclass
class Reading:
    """How one add reads its JSON Lines files, and what they skipped."""

    #: The resource's ``options``, which say what each line gives.
    options: dict[str, Any]
    skipped: Skipped = field(default_factory=Skipped)

    @classmethod
    def of(cls, spec) -> "Reading":
        """The reading a jsonl table resource *spec*'s options declare."""
        return cls(options=dict(spec.options or {}))

    def read(
        self, path: Path, relpath: str, into: Path, prefix: str, *, account, stage=None, cancelled=None,
    ) -> list[Path]:
        return read(
            path, relpath, self.options, into, prefix, self.skipped, account=account, stage=stage, cancelled=cancelled,
        )


def read(
    path: Path,
    relpath: str,
    options: dict[str, Any],
    into: Path,
    prefix: str,
    skipped: Skipped,
    *,
    account,
    stage: Callable[[str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[Path]:
    """Write the rows of the JSON Lines file at *path* as Parquet parts in
    *into*, named ``<prefix>-00001.parquet`` on, in line order, each line
    read as the resource's *options* say, a read ``discovery.json_lines``
    for each part, made for *account* (``reads.read``), which its caller
    names, from a copy of the file in the read inbox when isolation is on
    (``reads.in_the_inbox``). Returns them; none when no line gave a row.
    *relpath* is how a skipped line names the file; what the file's lines
    gave and skipped is added to *skipped*. Before each read, an add
    cancelled stops there; after each part, *stage* says how many rows the
    add read.

    A read refused 503, one that cannot be made now, its read inbox folder
    or copy among them, is raised as it is, since it says nothing of the
    file; any other failure of a read raises
    ``combine_tables.CombineError``, ``<relpath>: its lines could not be
    read (<the read's words>)``. The read inbox folder goes once the reads
    are done; one that cannot be removed stays, and the log names it
    (``reads.removal_logged``)."""
    import shutil

    from utk_curio.backend.app.discovery.application.combine_tables import CombineError
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused, json_rows

    places = Places.of(json_rows.read_options(options), MAX_LINE_BYTES)
    parts: list[Path] = []
    folder = None
    try:
        folder, copies = reads.in_the_inbox([[path]])
        offset, line = 0, 0
        while offset is not None:
            if cancelled is not None and cancelled():
                from utk_curio.backend.app.discovery.application.storage_acquire import Cancelled

                raise Cancelled()
            part = into / f"{prefix}-{len(parts) + 1:05d}.parquet"
            answer = reads.read("discovery.json_lines", copies, {
                "relpath": relpath,
                "options": options,
                "offset": offset,
                "line": line,
                "rowsPerPart": ROWS_PER_PART,
                "bytesPerPart": BYTES_PER_PART,
                "maxLineBytes": MAX_LINE_BYTES,
            }, into=part, account=account)
            skipped.add(Skipped.from_json(answer["skipped"], relpath, places))
            offset = None if answer["offset"] is None else int(answer["offset"])
            line = int(answer["line"])
            if part.exists():
                parts.append(part)
                if stage is not None:
                    stage(f"Reading {relpath}: {skipped.rows:,} rows")
    except ReadRefused as exc:
        if exc.status == 503:
            raise
        raise CombineError(f"{relpath}: its lines could not be read ({exc})") from exc
    except (ReadFailed, SandboxTransportError) as exc:
        raise CombineError(f"{relpath}: its lines could not be read ({exc})") from exc
    finally:
        if folder is not None:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    return parts
