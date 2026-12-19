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

from utk_curio.backend.app.agents.application import askers
from utk_curio.backend.app.agents.domain import upstream_schema

#: How much of an output's first rows a read holds, as a Solve's preview
#: holds (``runner.ARTIFACT_PREVIEW_MAX_BYTES``).
MAX_BYTES = 512_000


def _names(ref: dict) -> list[str]:
    """The stored outputs *ref* names: its own, or each of an ``outputs``
    bundle's, as many as a summary describes."""
    if ref.get("dataType") == "outputs" and isinstance(ref.get("data"), list):
        parts = [part for part in ref["data"] if isinstance(part, dict)][:upstream_schema.MAX_PARTS]
        return [name for part in parts for name in _names(part)]
    name = ref.get("path") or ref.get("filename")
    return [name] if isinstance(name, str) and name else []


def _described(read, keys, *, account) -> dict:
    """The summary of the first rows *read* names, read for *account*, or
    why there is none."""
    from utk_curio.backend.app.projects import output_reads

    try:
        preview = output_reads.first_rows(read, upstream_schema.MAX_SAMPLE_ROWS, MAX_BYTES, account=account)
    except output_reads.OutputTooLarge:
        return {"status": "too-large"}
    summary = upstream_schema.summarize(preview, keys) if preview else None
    return summary if summary else {"status": "unreadable"}


def read(spec: dict, node_id: str, *, user_key: str, project_id: str, reader) -> tuple[str, str]:
    """``node.output.read`` of *node_id*, a node of *spec*, the dataflow
    *project_id* as it is now, for the person the run asks for: *reader*,
    else the request's account, as ``node.runtime.read`` reads
    (``run_text.reader_of``). ``("ok", its JSON)``. Each name it reads comes
    from what the person's canvas shows, never from the model."""
    from utk_curio.backend.app.execution import run_text
    from utk_curio.backend.app.projects import output_reads

    reader = run_text.reader_of(reader)
    shown = output_reads.node_output(reader, user_key, project_id, spec, node_id)
    if shown.role == "browser":
        return "ok", json.dumps({"nodeId": node_id, "status": "browser-only"})
    names = _names(shown.ref or {})
    if not names:
        return "ok", json.dumps({"nodeId": node_id, "status": "no-output"})
    # Raises when the store cannot be listed: nothing is read then.
    keys = askers.saved_key_values(askers.keys_account(user_key, reader))
    reads = [output_reads.output_read(reader, shown.dataflow, name, sign_in=None) for name in names]
    account = output_reads.reader_account(reader, shown.dataflow)
    parts = [_described(one, keys, account=account) for one in reads]
    own = {one.own for one in reads}
    record = {
        "nodeId": node_id,
        "source": "own" if own == {True} else ("saved" if own == {False} else "own and saved"),
        "output": parts[0] if len(parts) == 1 else {"kind": "parts", "parts": parts},
    }
    return "ok", json.dumps(record, ensure_ascii=False)
