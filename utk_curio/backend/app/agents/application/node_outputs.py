"""``node.output.read``: what a node made, as the canvas of the person the run
asks for shows it (``projects/output_reads.py``), described as a Solve
describes an input (``upstream_schema.summarize``): its kind, its columns and
their types, its row count, its coordinate system and its first rows, holding
none of that person's saved keys.

A node's output is the person's own last result, else the dataflow's saved
output; a view, such as a chart or a map, shows what it is given, so its
output is its data. A node only a browser runs has none on the server.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.domain import upstream_schema

#: How much of an output's first rows a read holds, as a Solve's preview
#: holds (``runner.ARTIFACT_PREVIEW_MAX_BYTES``).
MAX_BYTES = 512_000

#: What :func:`first_rows` answers for an output past :data:`MAX_BYTES`.
TOO_LARGE = "too-large"


def output_names(ref: dict) -> list[str]:
    """The stored outputs *ref* names: its own, or each of an ``outputs``
    bundle's, as many as a summary describes."""
    if ref.get("dataType") == "outputs" and isinstance(ref.get("data"), list):
        parts = [part for part in ref["data"] if isinstance(part, dict)][:upstream_schema.MAX_PARTS]
        return [name for part in parts for name in output_names(part)]
    name = ref.get("path") or ref.get("filename")
    return [name] if isinstance(name, str) and name else []


def first_rows(read, *, account):
    """The first rows a summary describes of the stored output *read* names,
    read for *account*: their envelope, :data:`TOO_LARGE` past
    :data:`MAX_BYTES`, or None when the sandbox does not read them.
    ``dashboard.try`` reads them so on its run's thread (``dashboard_tries``)."""
    from utk_curio.backend.app.projects import output_reads

    try:
        return output_reads.first_rows(read, upstream_schema.MAX_SAMPLE_ROWS, MAX_BYTES, account=account)
    except output_reads.OutputTooLarge:
        return TOO_LARGE


def described(preview, keys) -> dict:
    """The summary of an output's first rows, *preview* (:func:`first_rows`),
    holding none of *keys*, or why there is none."""
    if preview == TOO_LARGE:
        return {"status": "too-large"}
    summary = upstream_schema.summarize(preview, keys) if isinstance(preview, dict) and preview else None
    return summary if summary else {"status": "unreadable"}


def output_of(parts: list) -> dict:
    """An output as ``node.output.read`` gives it, from the summaries of the
    stored outputs it names (:func:`described`): its one, or a bundle's parts."""
    return parts[0] if len(parts) == 1 else {"kind": "parts", "parts": parts}


@dataclass(frozen=True)
class ToRead:
    """What a node shows the person a run asks for, to read: *status*
    ``browser-only`` or ``no-output`` when there is nothing to read; else
    the reads of the stored outputs it names (``output_reads.OutputRead``),
    on the dataflow *dataflow*, for *reader*, and that person's saved key
    values, *keys*, which nothing read may hold. A read's account is
    ``output_reads.reader_account`` of *reader* and *dataflow*."""

    status: Optional[str]
    reader: object = None
    dataflow: Optional[str] = None
    reads: tuple = ()
    keys: dict = field(default_factory=dict)

    @property
    def source(self) -> str:
        """Whose the outputs are: ``own`` results of the person's, the
        dataflow's ``saved`` outputs, or ``own and saved``."""
        own = {one.own for one in self.reads}
        return "own" if own == {True} else ("saved" if own == {False} else "own and saved")


def to_read(spec: dict, node_id: str, *, user_key: str, project_id: str, reader) -> ToRead:
    """What *node_id*, a node of *spec*, the dataflow *project_id* as it is
    now, shows the person the run asks for: *reader*, else the request's
    account, as ``node.runtime.read`` reads (``run_text.reader_of``), to be
    read as their canvas reads it (:class:`ToRead`). Each name comes from
    what the person's canvas shows, never from the model. ``node.output.read``
    and ``node.check`` read a node so."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.projects import output_reads

    reader = run_text.reader_of(reader)
    shown = output_reads.node_output(reader, user_key, project_id, spec, node_id)
    if shown.role == "browser":
        return ToRead("browser-only")
    names = output_names(shown.ref or {})
    if not names:
        return ToRead("no-output")
    # Raises when the store cannot be listed: nothing is read then.
    keys = askers.saved_key_values(askers.keys_account(user_key, reader))
    reads = tuple(output_reads.output_read(reader, shown.dataflow, name, sign_in=None) for name in names)
    return ToRead(None, reader, shown.dataflow, reads, keys)


def read(spec: dict, node_id: str, *, user_key: str, project_id: str, reader) -> tuple[str, str]:
    """``node.output.read`` of *node_id*, a node of *spec*, the dataflow
    *project_id* as it is now, for the person the run asks for
    (:func:`to_read`). ``("ok", its JSON)``."""
    from utk_curio.backend.app.projects import output_reads

    found = to_read(spec, node_id, user_key=user_key, project_id=project_id, reader=reader)
    if found.status:
        return "ok", json.dumps({"nodeId": node_id, "status": found.status})
    account = output_reads.reader_account(found.reader, found.dataflow)
    parts = [described(first_rows(one, account=account), found.keys) for one in found.reads]
    record = {"nodeId": node_id, "source": found.source, "output": output_of(parts)}
    return "ok", json.dumps(record, ensure_ascii=False)
