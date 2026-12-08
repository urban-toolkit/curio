"""The reads the backend makes of a dataset's files: a dataset's extent, the
zip of a dataset of several parts, and a page of a GeoParquet file's rows
and its GeoJSON.

With isolation on (``media_dirs.isolation_on``) the sandbox makes each, in a
process of its own (its ``POST /read``); with it off, this process makes it.
Either way the same function makes it (``sandbox/reads/kinds.py``).
"""
from __future__ import annotations

import json
import shutil

#: The header the sandbox's ``/read`` sends a read's answer in when it
#: answers with the file the read wrote (``sandbox/app/api.py``).
ANSWER_HEADER = "X-Curio-Read"

#: How long the backend waits for the sandbox's answer to a read: a read
#: waits for a read slot, then has a node run's time.
TIMEOUT_SECONDS = 600

#: How many bytes of a read's file are copied at a time.
CHUNK_BYTES = 1 << 20


def read(kind, files, options=None, *, into=None):
    """The answer of the read *kind* of *files*, paths, with *options*: by
    the sandbox when isolation is on, else here. A read that writes a file,
    a zip, writes it to the path *into*.

    Raises ``reads.ReadRefused`` with the status and words a read answered
    with, ``reads.ReadFailed`` for one that ended without a result, and
    ``sandbox_client.SandboxTransportError`` when the sandbox could not be
    asked."""
    from utk_curio.backend.app.discovery.infrastructure.media_dirs import isolation_on

    options = dict(options or {})
    if isolation_on():
        return _read_by_the_sandbox(kind, files, options, into)
    return _read_here(kind, files, options, into)


def _read_here(kind, files, options, into):
    """:func:`read` with isolation off: the sandbox's own read, made in this
    process (``sandbox/reads``)."""
    from utk_curio.sandbox import reads

    result = reads.read(kind, [reads.file(path) for path in files], options)
    try:
        if into is not None and result.files:
            with result.open(result.files[0]) as source, open(into, "wb") as target:
                shutil.copyfileobj(source, target, CHUNK_BYTES)
        return result.json
    finally:
        result.close()


def _read_by_the_sandbox(kind, files, options, into):
    """:func:`read` with isolation on: the sandbox's ``/read``."""
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    response = sandbox_client.sandbox_request(
        "post", "/read", label=f"read {kind}", timeout=TIMEOUT_SECONDS, stream=True,
        json={"kind": kind, "files": [{"path": str(path)} for path in files], "options": options},
    )
    try:
        if response.status_code != 200:
            refused = _json_of(response)
            meta = refused.get("meta")
            raise ReadRefused(
                response.status_code, str(refused.get("error") or "read-failed"),
                str(refused.get("message") or f"The sandbox answered {response.status_code} to this read."),
                meta if isinstance(meta, dict) else None,
            )
        if ANSWER_HEADER not in response.headers:
            return _json_of(response).get("json")
        if into is None:
            raise ReadFailed("This read wrote a file that nothing asked for.")
        with open(into, "wb") as target:
            for chunk in response.iter_content(CHUNK_BYTES):
                target.write(chunk)
        return json.loads(response.headers[ANSWER_HEADER] or "null")
    finally:
        response.close()


def _json_of(response) -> dict:
    """The JSON object *response* holds, else an empty one."""
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}
