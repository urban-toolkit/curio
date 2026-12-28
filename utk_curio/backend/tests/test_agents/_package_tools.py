"""What the sandbox answers ``/tool`` in the agent tests: a call of a package's
tool, which ``package_calls`` asks.

The call is made by the sandbox's own code (``sandbox/util/tool_calls.py``), in
this process, on the value each stored output's name stands for, with the
package's modules staged from the folder the body names, and its answer is
checked as the server checks it. It is imported as it is asked, so a module of
tests imports on a checkout without it.
"""

from __future__ import annotations

import json
from pathlib import Path


def answered(frames: dict, body: dict, folder: str) -> dict:
    """The JSON the sandbox answers the *body* of ``/tool`` with, made in
    *folder*. A stored output *frames* holds no value for, and one the body
    says neither the saved file nor the session of, is not found."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import protocol
    from utk_curio.sandbox.util import staging, tool_calls
    from utk_curio.sandbox.util.input_names import parse_slots

    body = json.loads(json.dumps(body))
    names = body["file_path"] if isinstance(body["file_path"], str) else [ref["path"] for ref in body["file_path"]]
    each = [names] if isinstance(names, str) else names
    if any(name not in frames or name not in body["saved_paths"] for name in each):
        return _refused(404, "not-found", f"no stored output {', '.join(each)}")
    here = Path(folder) / f"call-{len(list(Path(folder).glob('call-*')))}"
    here.mkdir()
    specs = [_staged(frames[name], here, f"in_{at}") for at, name in enumerate(each)]
    request = protocol.build_tool_request(
        call=body["tool"], input_spec=specs[0] if isinstance(names, str) else {
            "kind": "sequence", "container": "list", "items": specs},
        data_type=body["dataType"], scratch_dir=here, input_slots=parse_slots(body["input_slots"]),
        package_modules=staging.stage_package_modules(body["package_modules"], here),
    )
    try:
        written = json.dumps(tool_calls.made(request, str(here)), ensure_ascii=False, allow_nan=False)
        return json.loads(json.dumps(reads.tool_result(written.encode("utf-8"), body["tool"])))
    except reads.ReadRefused as refused:
        return _refused(refused.status, refused.code, str(refused), refused.meta)


def _refused(status, code, message, meta=None) -> dict:
    return {"refused": json.loads(json.dumps({"status": status, "code": code, "message": message, "meta": meta}))}


def _staged(value, folder: Path, slot: str) -> dict:
    """The spec of *value*, a node's output, staged in *folder* as *slot*
    (``isolation/protocol.py``)."""
    from utk_curio.sandbox.isolation.child import serialize_output

    made = serialize_output(value, str(folder), slot=slot)
    meta = made.get("meta") or {}
    if made["kind"] in ("dataframe", "geodataframe"):
        return {"kind": made["kind"], "file": made["file"], "encoded_object_columns": meta.get("encoded_object_columns"),
                "frame_metadata": meta.get("frame_metadata")}
    return {"kind": "json", "file": made["file"], "stored": True} if "file" in made else made
