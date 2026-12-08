"""The reads the backend makes of a dataset's files: a dataset's extent, the
zip of a dataset of several parts, a page of a GeoParquet file's rows and its
GeoJSON, an imported GeoPackage's, OpenStreetMap extract's or shapefile's
GeoParquet, and the table a Discovery source's geo files combine into; and
the box an area makes in the coordinate system a remote GeoParquet file
names.

With isolation on (``media_dirs.isolation_on``) the sandbox makes each, in a
process of its own (its ``POST /read``); with it off, this process makes it.
Either way the same function makes it (``sandbox/reads/kinds.py``).

A file a read is made of that lies in no folder the sandbox reads from
(``sandbox/reads.read_folders``), an upload among them, is written first in
the read inbox, ``<state>/read-inbox`` (:func:`inbox_folder`).

Each read is made for an account, as the sandbox's other reads are
(``sandbox_client.sandbox_request``): by default the account signed in to
the request the read serves, and for an editor the owner of the dataflow
the request names invited, her account after his (:func:`_made_for`). A
read made outside a request names its account, or None on purpose.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)


class _ForTheRequest:
    """:func:`read`'s account when its caller names none: the request's."""

    def __repr__(self) -> str:
        return "FOR_THE_REQUEST"


#: The account a read is made for when its caller names none: the one the
#: request it serves is signed in to (:func:`_made_for`).
FOR_THE_REQUEST = _ForTheRequest()

#: The header the sandbox's ``/read`` sends a read's answer in when it
#: answers with the file the read wrote (``sandbox/app/api.py``).
ANSWER_HEADER = "X-Curio-Read"

#: How long the backend waits for the sandbox's answer to a read: a read
#: waits for a read slot, then has a node run's time.
TIMEOUT_SECONDS = 600

#: How many bytes of a read's file are copied at a time.
CHUNK_BYTES = 1 << 20


def read(kind, files, options=None, *, into=None, account=FOR_THE_REQUEST):
    """The answer of the read *kind* of *files*, paths, with *options*: by
    the sandbox when isolation is on, else here. A read that writes a file,
    a zip, writes it to the path *into*.

    The sandbox makes the read for *account*, a storage key, or for no
    account with None; by default for the account of the request the read
    serves (:func:`_made_for`).

    Raises ``reads.ReadRefused`` with the status and words a read answered
    with, ``reads.ReadFailed`` for one that ended without a result, and
    ``sandbox_client.SandboxTransportError`` when the sandbox could not be
    asked."""
    from utk_curio.backend.app.discovery.infrastructure.media_dirs import isolation_on

    options = dict(options or {})
    if isolation_on():
        key, owners = _made_for(kind, account)
        return _read_by_the_sandbox(kind, files, options, into, account=key, owners=owners)
    return _read_here(kind, files, options, into)


def _made_for(kind, account) -> tuple:
    """``(key, owners)``: the account the read *kind* is made for, and the
    accounts whose files it reads for it. *account* as its caller names it,
    with no owners; by default (:data:`FOR_THE_REQUEST`) the account signed
    in to the request in hand, as its node runs name it
    (``node_exec.exec_user_key``), the hosted guests' for a hosted guest, as
    their runs run as it (``exec_collections.read_account``), and, for an
    editor the owner of the dataflow the request names invited
    (``sink_keys.named_dataflow``), her account after his, as his runs on it
    read her files (``node_exec.owners_packages_for``). With no account
    signed in, or no request, the read is no account's, which the log says."""
    if account is not FOR_THE_REQUEST:
        return account, ()
    from flask import g, has_request_context

    if not has_request_context():
        logger.warning("The read %s serves no request and names no account: it is made for none.", kind)
        return None, ()
    user = getattr(g, "user", None)
    if user is None:
        logger.warning("The read %s serves a request no account is signed in to: it is made for none.", kind)
        return None, ()
    from utk_curio.backend.app.common.sink_keys import named_dataflow
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.backend.app.execution.node_exec import exec_user_key, library_keys_of, owners_packages_for

    owners = library_keys_of(owners_packages_for(user, named_dataflow())).get("library_keys", [])
    return read_account(exec_user_key(user)), owners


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


def _read_by_the_sandbox(kind, files, options, into, *, account, owners):
    """:func:`read` with isolation on: the sandbox's ``/read``, made for
    *account* and *owners* (:func:`_made_for`)."""
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    response = sandbox_client.sandbox_request(
        "post", "/read", label=f"read {kind}", timeout=TIMEOUT_SECONDS, stream=True,
        json={"kind": kind, "files": [{"path": str(path)} for path in files], "options": options},
        account=account, owners=owners,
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


def inbox_folder() -> Path:
    """A new folder of its own in the read inbox, ``<state>/read-inbox``,
    which only the server's account enters (``0700``). The caller removes
    it."""
    import tempfile

    from utk_curio.backend.app.common.user_storage import curio_root

    inbox = curio_root() / "read-inbox"
    inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(inbox, 0o700)
    return Path(tempfile.mkdtemp(dir=inbox))


def in_the_inbox(groups) -> tuple[Path, list[Path]]:
    """A new inbox folder (:func:`inbox_folder`) holding a copy of each
    group of files *groups* lists, a group's files in a folder of their own
    under their own names, which a read's process may read; and the copy of
    each group's first file. A link is refused (``reads.ReadRefused``, 403),
    not followed."""
    from utk_curio.sandbox.reads import ReadRefused

    folder = inbox_folder()
    firsts = []
    try:
        for index, group in enumerate(groups):
            place = folder / f"{index:06d}"
            place.mkdir()
            for path in map(Path, group):
                if path.is_symlink():
                    raise ReadRefused(403, "a-link", f"{path.name} is a link, which a read does not follow.")
                shutil.copyfile(path, place / path.name)
                os.chmod(place / path.name, 0o644)
            firsts.append(place / Path(group[0]).name)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder, firsts


def converted_layers(kind, blob, name, *, account=FOR_THE_REQUEST) -> list:
    """The layers the read *kind* converts the upload *blob* into, written
    in the read inbox as *name*: ``[(layer, Parquet bytes, features, has
    geometry)]`` (``imports.unpack_layers``), the read made for *account*
    as :func:`read` makes it. Raises as :func:`read` does, and
    ``ValueError`` for a converted file that does not read."""
    from utk_curio.sandbox.reads.imports import unpack_layers

    folder = inbox_folder()
    try:
        source = folder / name
        source.write_bytes(blob)
        os.chmod(source, 0o644)
        target = folder / "layers"
        read(kind, [source], into=target, account=account)
        return unpack_layers(target)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _json_of(response) -> dict:
    """The JSON object *response* holds, else an empty one."""
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}
