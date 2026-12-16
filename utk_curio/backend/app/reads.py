"""The reads the backend makes of a dataset's files: a dataset's extent, the
zip of a dataset of several parts, a page of a Parquet file's rows, its first
rows and its Export, GeoJSON or CSV, a page of a JSON file's rows, an
imported GeoPackage's, OpenStreetMap extract's or shapefile's
GeoParquet, and the table a Discovery source's geo files combine into; the
box an area makes in the coordinate system a remote GeoParquet file names;
and, as the Data Catalog imports, publishes, installs and copies a dataset,
the rows of a CSV, JSON or GeoJSON file it counts (``dataset.count``), the
media URLs a saved output's rows hold (``media.refs``) and a copy's Parquet
table with its paths pointed at the account it goes into
(``carry.paths``).

With isolation on (``media_dirs.isolation_on``) the sandbox makes each, in a
process of its own (its ``POST /read``); with it off, this process makes it.
Either way the same function makes it (``sandbox/reads/kinds.py``).

A file a read is made of that lies in no folder the sandbox reads from
(``sandbox/reads.read_folders``) is copied first into the read inbox,
``<state>/read-inbox`` (:func:`inbox_folder`), when isolation is on
(:func:`in_the_inbox`); an upload is written there either way
(:func:`converted_layers`).

The picture of a collection's file and what a collection's files say of
themselves are read of files the read takes open (:func:`held_file`): each
is opened once, below a folder named with it, without following a link,
and the read's process reads it as a file open to read.

Each read is made for an account, as the sandbox's other reads are
(``sandbox_client.sandbox_request``): by default the account signed in to
the request the read serves, and for an editor the owner of the dataflow
the request names invited, her account after his (:func:`_made_for`). A
read made outside a request names its account, with the accounts whose
files it reads for it, or None on purpose.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
from pathlib import Path
from typing import NamedTuple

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


def read(kind, files, options=None, *, into=None, account=FOR_THE_REQUEST, owners=()):
    """The answer of the read *kind* of *files*, paths or files the read
    takes open (:func:`held_file`), with *options*: by
    the sandbox when isolation is on, else here. A read that writes a file,
    a zip, writes it to the path *into*.

    The sandbox makes the read for *account*, a storage key, and for the
    accounts whose files it reads for it, *owners*, their storage keys, as
    a node run names them (``runner.run_account``), or for no account with
    None; by default for the account of the request the read serves, which
    names its owners too (:func:`_made_for`).

    Raises ``reads.ReadRefused`` with the status and words a read answered
    with, 503 ``runner-unavailable`` for one that could not be made now
    (:func:`not_made_now`), among them one whose kind could not write what
    it makes in its own folder (``sandbox/reads.written_now``), one whose
    file this process could not open now to copy it
    (:func:`made_file_opened_now`), and one whose
    copy at *into*, this process's own, it could not make or write (an
    ``OSError``, :class:`_CopiedHere`); for one that ended without a result,
    ``reads.ReadFailed`` when this process made it, and
    ``reads.ReadRefused``, 500 ``read-stopped`` or ``read-failed``, when the
    sandbox did (:func:`ended_without_a_result` tells either); and
    ``sandbox_client.SandboxTransportError`` when the sandbox could not be
    asked, or its answer, a refusal or the file it sends among them, broke
    off or timed out on its way (:func:`_read_by_the_sandbox`)."""
    from utk_curio.backend.app.discovery.infrastructure.media_dirs import isolation_on

    options = dict(options or {})
    if isolation_on():
        key, read_owners = _made_for(kind, account, owners)
        return _read_by_the_sandbox(kind, files, options, into, account=key, owners=read_owners)
    return _read_here(kind, files, options, into)


#: The codes the sandbox's ``/read`` answers 500 with for a read that ended
#: without a result: ``read-stopped`` when its process was stopped, past its
#: time or its memory budget among others, else ``read-failed``.
ENDED_WITHOUT_A_RESULT = frozenset({"read-stopped", "read-failed"})


def ended_without_a_result(failed) -> bool:
    """Whether *failed*, what :func:`read` raised, says the read ended
    without a result, told the same way with isolation on as with it off: a
    ``reads.ReadFailed`` this process raised, or the sandbox's answer to
    such a read, raised as ``reads.ReadRefused`` (500,
    :data:`ENDED_WITHOUT_A_RESULT`). ``test_media_reads.py``'s
    ``test_a_batch_whose_read_ends_without_a_result_is_read_a_file_at_a_time``
    and ``test_a_cached_file_whose_read_ends_without_a_result_says_why`` run
    both ways."""
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    return isinstance(failed, ReadFailed) or (
        isinstance(failed, ReadRefused) and failed.status == 500 and failed.code in ENDED_WITHOUT_A_RESULT
    )


def not_made_now(failed) -> bool:
    """Whether *failed*, what :func:`read` raised, says the read could not
    be made now, which asking again later can make: the sandbox's refusal
    with a 5xx status but for a read that ended without a result
    (:func:`ended_without_a_result`), so 503 ``runner-unavailable`` among
    them, the answer of a read whose folder could not be made, whose kind
    could not write what it makes there (``sandbox/reads.written_now``), or
    one of whose files could not be taken open now
    (``sandbox/reads.CANNOT_OPEN_NOW``: out of open files among the
    reasons), and the refusal of one whose file this process could not open
    now (:func:`made_file_opened_now`), or whose copy of it, this process's
    own, it could not make or write (:class:`_CopiedHere`), with
    isolation on as with it off, and with isolation on, of one whose process
    the sandbox could not make or confine, or whose result or the file it
    made it could not open now. It says nothing of the files the read was
    to read: a
    thumbnail answers 503 for it (``media._not_drawn``), an add fails on it
    (``index_collection._probed``), and a cache leaves the files' details
    for a later cache (``cache_collection._read_cached_details``)."""
    from utk_curio.sandbox.reads import ReadRefused

    return isinstance(failed, ReadRefused) and failed.status >= 500 and not ended_without_a_result(failed)


def ran_out_of_memory(failed) -> bool:
    """Whether *failed*, what :func:`read` raised, is the refusal of a read
    that ran out of memory as it read a dataset's file, a ``MemoryError``
    or an ``ENOMEM`` raised with its number among the ways, with isolation
    on as with it off (``sandbox/reads/kinds._the_files_own_answer``,
    ``sandbox/reads.refusal_of``): 503 ``runner-unavailable``, a read that
    cannot be made now (:func:`not_made_now`), its ``meta`` marked
    (``sandbox/reads.OUT_OF_MEMORY``). A dataset's row count takes it as
    its answer, as it takes one that ended without a result
    (``file_meta.counted``)."""
    from utk_curio.sandbox.reads import OUT_OF_MEMORY, ReadRefused

    return isinstance(failed, ReadRefused) and isinstance(failed.meta, dict) and failed.meta.get(OUT_OF_MEMORY) is True


def error_number(failed) -> int | None:
    """The number of the error with its number, an input or output error
    among them, that a read met as it read a dataset's file, when *failed*,
    what :func:`read` raised, is that read's refusal: 422 ``unreadable``,
    its ``meta`` marked with the number (``sandbox/reads.ERROR_NUMBER``,
    ``sandbox/reads/kinds._the_files_own_answer``), with isolation on as
    with it off. None for any other, and for a mark that is no such number.
    The error says nothing of the file: the record of a saved output's rows
    refuses its install 503 for it (``media_records.named_in_file``)."""
    from utk_curio.sandbox.reads import ERROR_NUMBER, ReadRefused

    if not (isinstance(failed, ReadRefused) and failed.status == 422 and isinstance(failed.meta, dict)):
        return None
    number = failed.meta.get(ERROR_NUMBER)
    return number if type(number) is int and 0 < number < 1 << 31 else None


def cannot_open_now(exc: BaseException) -> OSError | None:
    """The error of an open that cannot be made now
    (``sandbox/reads.CANNOT_OPEN_NOW``: out of open files or memory, or a
    bucket's mount gone) that *exc* is, or that it was raised from, during,
    or with among its arguments, as a bucket raises its transport's error
    and the transport its connection's (the walk egress's ``_in_chain``
    makes), each step of the walk following one of them: the cause, else
    the context, else the first error among the arguments; or, made again
    of its number, one that a failure of that walk keeps as its
    ``not_opened_now``, as a download's failure made again without the key
    its request sent keeps it (egress's ``_keys_kept_out``,
    ``transport.DiscoveryTransportError``), and as the address check's
    refusal of a lookup this process could not make now carries it
    (``egress_policy.not_looked_up_now``); None when there is none. This
    process's fetch of a file that meets one
    says nothing of the file: an add fails on it
    (``index_collection._probed``), and a thumbnail answers 503
    (``media._fetched``)."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW

    seen: set[int] = set()
    link: BaseException | None = exc
    while link is not None and id(link) not in seen:
        if isinstance(link, OSError) and link.errno in CANNOT_OPEN_NOW:
            return link
        kept = getattr(link, "not_opened_now", None)
        if isinstance(kept, int) and kept in CANNOT_OPEN_NOW:
            return OSError(kept, os.strerror(kept))
        seen.add(id(link))
        links = [link.__cause__, link.__context__, *(arg for arg in link.args if isinstance(arg, BaseException))]
        link = next((found for found in links if found is not None), None)
    return None


def _made_for(kind, account, owners=()) -> tuple:
    """``(key, owners)``: the account the read *kind* is made for, and the
    accounts whose files it reads for it. *account* and *owners* as its
    caller names them; by default (:data:`FOR_THE_REQUEST`) the account signed
    in to the request in hand, as its node runs name it
    (``node_exec.exec_user_key``), the hosted guests' for a hosted guest, as
    their runs run as it (``exec_collections.read_account``), and, for an
    editor the owner of the dataflow the request names invited
    (``sink_keys.named_dataflow``), her account after his, as his runs on it
    read her files (``node_exec.owners_packages_for``). With no account
    signed in, or no request, the read is no account's, which the log says."""
    if account is not FOR_THE_REQUEST:
        return account, tuple(owners)
    from flask import g, has_request_context

    if not has_request_context():
        logger.warning("The read %s serves no request and names no account: it is made for none.", kind)
        return None, ()
    user = getattr(g, "user", None)
    if user is None:
        logger.warning("The read %s serves a request no account is signed in to: it is made for none.", kind)
        return None, ()
    from utk_curio.backend.app.common.sink_keys import named_dataflow
    from utk_curio.backend.app.discovery.application.exec_collections import read_account_for
    from utk_curio.backend.app.execution.node_exec import library_keys_of, owners_packages_for

    owners = library_keys_of(owners_packages_for(user, named_dataflow())).get("library_keys", [])
    return read_account_for(user), owners


def _read_here(kind, files, options, into):
    """:func:`read` with isolation off: the sandbox's own read, made in this
    process (``sandbox/reads``), the file it made copied to *into*
    (:func:`made_file_opened_now`, :class:`_CopiedHere`). The answer of a
    read that made a file is held to what the sandbox's ``/read`` sends
    beside one, as with isolation on (``reads.answer_beside_a_file``)."""
    from utk_curio.sandbox import reads

    result = reads.read(kind, [_input_of(entry) for entry in files], options)
    try:
        if result.files:
            reads.answer_beside_a_file(result.json)
        if into is not None and result.files:
            with made_file_opened_now(), result.open(result.files[0]) as source, _CopiedHere(into) as target:
                shutil.copyfileobj(source, target, CHUNK_BYTES)
        return result.json
    finally:
        result.close()


@contextlib.contextmanager
def made_file_opened_now():
    """A block that opens the file a read made, or this process's copy of
    it, and reads it or sends it: an error of an open that cannot be made now
    (``sandbox/reads.CANNOT_OPEN_NOW``: out of open files or memory, or with
    a bucket's mount gone) is raised as a read that cannot be made now is,
    503 ``runner-unavailable``
    (``reads.not_opened_now``), as the sandbox answers for a file a read
    made that it cannot open now to send (``api._streamed``): it says
    nothing of the files the read was to read. Any other error is raised as
    it is."""
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, not_opened_now

    try:
        yield
    except OSError as unopened:
        if unopened.errno not in CANNOT_OPEN_NOW:
            raise
        raise not_opened_now("What this read made", unopened) from unopened


@contextlib.contextmanager
def _made_here(words):
    """A block that makes or writes a folder or a file of this process's own
    for a read: its copy of the file a read made (:class:`_CopiedHere`), the
    folder an Export, a preview or the agents' first rows make for that copy
    (``export._export_of``, ``bundle_export._zip_target``,
    ``preview._json_page``, ``preview._geo_page``,
    ``preview._first_rows_page``), and a read inbox folder
    with the copies and the upload written there (:func:`in_the_inbox`,
    :func:`converted_layers`). An ``OSError`` of it, whatever its number,
    says nothing of the files the read was to read: it is raised as a read
    that cannot be made now is, 503 ``runner-unavailable``, in *words* that
    say what could not be made, and why. Any other error of it is raised as
    it is."""
    from utk_curio.sandbox.reads import ReadRefused

    try:
        yield
    except OSError as exc:
        raise ReadRefused(503, "runner-unavailable", f"{words}: {exc.strerror or exc}") from exc


class _CopiedHere:
    """A copy this process writes at *path*, opened with *mode*, the target
    of a block that copies into it (``shutil.copyfileobj``): its open, each
    of its writes and its close are this process's own, so an ``OSError`` of
    theirs, whatever its number, is raised in *words* as a read that cannot
    be made now is (:func:`_made_here`). An error of the block's own, of the
    file it copies from among them, is raised as it is, unless the copy's
    close then fails too, whose ``OSError`` is raised in its place, in
    *words*."""

    def __init__(self, path, words="What this read made could not be copied here", mode="wb"):
        self._words = words
        with _made_here(words):
            self._file = open(path, mode)

    def write(self, part):
        with _made_here(self._words):
            return self._file.write(part)

    def __enter__(self):
        return self

    def __exit__(self, *_raised):
        with _made_here(self._words):
            self._file.close()


def _read_by_the_sandbox(kind, files, options, into, *, account, owners):
    """:func:`read` with isolation on: the sandbox's ``/read``, made for
    *account* and *owners* (:func:`_made_for`), the file it sends written to
    *into* (:class:`_CopiedHere`). A stream of its answer that breaks, a
    refusal's words, the read's answer or the file it sends, raises
    ``sandbox_client.SandboxTransportError``: one ``except`` of
    ``requests``' errors here holds every read of the answer. An answer
    that sent nothing for :data:`TIMEOUT_SECONDS`, on its way or before its
    headers, raises it as ``sandbox_client`` raises a timeout, 504
    ``sandbox_timeout`` with ``timeout_seconds``, in words written for a
    read that say it timed out (:func:`_timed_out`;
    ``test_a_reads_answer_that_times_out_on_its_way_raises_the_sandboxs_timeout``,
    ``test_a_read_whose_answer_sends_no_headers_in_time_raises_the_reads_timeout``);
    one cut short, 502 ``sandbox_unreachable``, as a sandbox that could
    not be asked does. A thumbnail answers 503 for a picture or a refusal
    that breaks off, and Export's zip 500 for a zip that breaks off, in
    words that say the dataset could not be exported
    (``test_a_thumbnail_whose_picture_breaks_off_on_its_way_answers_503``,
    ``test_a_thumbnail_whose_refusal_breaks_off_on_its_way_answers_503`` and
    ``test_a_zip_export_whose_stream_breaks_off_answers_500_in_its_words``).
    The Data Catalog's import of a GeoPackage, an OpenStreetMap extract or
    a zipped shapefile answers with the error's status, in words that say
    nothing was imported when trying again can help (:func:`not_imported`)."""
    import requests

    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    try:
        response = sandbox_client.sandbox_request(
            "post", "/read", label=f"read {kind}", timeout=TIMEOUT_SECONDS, stream=True,
            json={"kind": kind, "files": [_sent(entry) for entry in files], "options": options},
            account=account, owners=owners,
        )
    except sandbox_client.SandboxTransportError as unanswered:
        if unanswered.payload.get("error") != "sandbox_timeout":
            raise
        raise _timed_out(kind, unanswered) from unanswered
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
        with _CopiedHere(into) as target:
            for chunk in response.iter_content(CHUNK_BYTES):
                target.write(chunk)
        return json.loads(response.headers[ANSWER_HEADER] or "null")
    except requests.RequestException as broken:
        if sandbox_client.read_timed_out(broken):
            raise _timed_out(kind, broken) from broken
        logger.warning("The sandbox's answer to the read %s broke off: %s", kind, broken)
        raise sandbox_client.SandboxTransportError({
            "error": "sandbox_unreachable",
            "message": "The sandbox's answer to this read broke off. Check that the sandbox process is running.",
            "path": "/read",
        }, 502) from broken
    finally:
        response.close()


def _timed_out(kind, waited):
    """What a read of the kind *kind* raises whose answer sent nothing for
    :data:`TIMEOUT_SECONDS`, before its headers or on its way, *waited*
    being the error that said so: ``sandbox_client.SandboxTransportError``,
    504 ``sandbox_timeout`` with ``timeout_seconds``, as ``sandbox_client``
    raises a timeout, in words written for a read. The log names the read
    and *waited*."""
    from utk_curio.backend.app.execution import sandbox_client

    logger.warning("The sandbox's answer to the read %s timed out: %s", kind, waited)
    return sandbox_client.SandboxTransportError({
        "error": "sandbox_timeout",
        "message": f"The sandbox's answer to this read timed out: it sent nothing for {TIMEOUT_SECONDS}s.",
        "path": "/read",
        "timeout_seconds": TIMEOUT_SECONDS,
    }, 504)


class HeldFile(NamedTuple):
    """One of a read's files that the read takes open (:func:`held_file`)."""

    path: Path
    beneath: Path


def held_file(path, beneath) -> HeldFile:
    """One of a read's files: the file at *path*, which the read takes open
    below the folder *beneath*, reaching it without following a link, and
    reads as a file open to read (``reads.held_file``). *beneath* is a
    folder node code cannot change, nor any folder on its way from the top
    folder (``exec_folders.why_open_to``): ``exec-scratch`` for a file in an account's media
    folder (``media_dirs.media_file_beneath``), the folder of a source's
    file, or a read inbox folder (:func:`inbox_folder`)."""
    return HeldFile(Path(path), Path(beneath))


def _input_of(entry):
    """The sandbox's input (``sandbox/reads``) for *entry*, one of a read's
    files: a path, or a file the read takes open (:func:`held_file`)."""
    from utk_curio.sandbox import reads

    if isinstance(entry, HeldFile):
        return reads.held_file(entry.path, entry.beneath)
    return reads.file(entry)


def _sent(entry) -> dict:
    """*entry*, one of a read's files, as the sandbox's ``/read`` names it:
    its ``path``, and for a file the read takes open the folder it is opened
    below, ``beneath``."""
    if isinstance(entry, HeldFile):
        return {"path": str(entry.path), "beneath": str(entry.beneath)}
    return {"path": str(entry)}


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


def empty_the_inbox() -> None:
    """Remove what reads left in the read inbox, as a stop in the middle of
    one leaves it: part of the startup work (``create_app``), before any
    read of the start. The next read makes the inbox again
    (:func:`inbox_folder`)."""
    from utk_curio.backend.app.common.user_storage import curio_root

    shutil.rmtree(curio_root() / "read-inbox", ignore_errors=True)


def removal_logged(_function, path, error) -> None:
    """``shutil.rmtree``'s *onexc* for a read inbox folder its read is done
    with: what cannot be removed now, *path*, stays, and the log says so,
    with *error*. The next start's :func:`empty_the_inbox` removes it."""
    logger.warning(
        "The read inbox's %s could not be removed now (%s); the next start empties the inbox.", path, error,
    )


def in_the_inbox(groups, *, most=None) -> tuple[Path | None, list[Path]]:
    """A new inbox folder (:func:`inbox_folder`) holding a copy of each
    group of files *groups* lists, a group's files in a folder of their own
    under their own names, which a read's process may read; and the copy of
    each group's first file. *most* maps a file, by its path, to the most
    bytes the read reads of it, whose copy holds no more than that and one
    byte, so the read still tells a file that holds more. A link is refused
    (``reads.ReadRefused``, 403), not followed (:func:`_copy_unfollowed`).
    A folder this process cannot
    make there (an ``OSError``) is refused as a read that cannot be made now
    is, 503 (:func:`_made_here`), as are a copy it cannot make or write and a
    file it cannot open now (:func:`_copy_unfollowed`). The folder of a copy
    that failed goes; one that cannot be removed stays, and the log names it
    (:func:`removal_logged`).

    With isolation off this process makes the read, of the files where they
    are: no folder (None) and each group's first file, a link refused as
    well."""
    from utk_curio.backend.app.discovery.infrastructure.media_dirs import isolation_on
    from utk_curio.sandbox.reads import ReadRefused

    if not isolation_on():
        for path in (Path(path) for group in groups for path in group):
            if path.is_symlink():
                raise ReadRefused(403, "a-link", f"{path.name} is a link, which a read does not follow.")
        return None, [Path(group[0]) for group in groups]
    with _made_here("Could not make a folder for this read"):
        folder = inbox_folder()
    firsts = []
    try:
        for index, group in enumerate(groups):
            place = folder / f"{index:06d}"
            with _made_here("Could not make a folder for this read"):
                place.mkdir()
            for path in map(Path, group):
                _copy_unfollowed(path, place / path.name, (most or {}).get(path))
            firsts.append(place / Path(group[0]).name)
    except BaseException:
        shutil.rmtree(folder, onexc=removal_logged)
        raise
    return folder, firsts


class _FirstBytes:
    """The first *count* bytes of the open file *source*, read as a file is
    (``read``) by a copy that holds no more of it (:func:`_copy_unfollowed`):
    once they are read, a read gives none."""

    def __init__(self, source, count: int):
        self._source = source
        self._left = count

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0 or size > self._left:
            size = self._left
        part = self._source.read(size) if size else b""
        self._left -= len(part)
        return part


def _copy_unfollowed(path: Path, target: Path, most: int | None = None) -> None:
    """A copy of the file at *path* written at *target*, which a read's
    process may read (``0644``), from the file *path* opens without
    following a link (``exec_folders.open_regular_file``): the whole file,
    or with *most*, its first *most* bytes and one more at most
    (:class:`_FirstBytes`), so a file that holds more is not copied whole
    and a read that reads no more than *most* bytes of the copy still tells
    that it holds more. One that is a link when it is opened is refused
    (``reads.ReadRefused``, 403), as is one that is no regular file. One
    that cannot be opened now
    (``sandbox/reads.CANNOT_OPEN_NOW``: out of open files or memory, or a
    bucket's mount gone) is refused as a read that cannot be made now, 503
    (``reads.not_opened_now``); any other error of its open or its read is
    the file's own, raised as it is. The copy is this process's own: one it
    cannot make or write (an ``OSError``) is refused 503 too
    (:class:`_CopiedHere`, :func:`_made_here`)."""
    import errno

    from utk_curio.sandbox.isolation.exec_folders import NotARegularFile, open_regular_file
    from utk_curio.sandbox.reads import CANNOT_OPEN_NOW, ReadRefused, not_opened_now

    try:
        source = open_regular_file(path)
    except NotARegularFile as exc:
        raise ReadRefused(403, "not-a-file", f"{path.name} is not a file, so a read does not copy it.") from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ReadRefused(403, "a-link", f"{path.name} is a link, which a read does not follow.") from exc
        if exc.errno in CANNOT_OPEN_NOW:
            raise not_opened_now(path.name, exc) from exc
        raise
    words = f"Could not make a copy of {path.name} for this read"
    with source, _CopiedHere(target, words, mode="xb") as copy:
        copied = source if most is None else _FirstBytes(source, most + 1)
        shutil.copyfileobj(copied, copy, CHUNK_BYTES)
    with _made_here(words):
        os.chmod(target, 0o644)


def converted_layers(kind, blob, name, *, account) -> tuple:
    """The layers the read *kind* converts the upload *blob* into, written
    in the read inbox as *name*, and the names of those it left out, which
    could not be read: ``([(layer, Parquet bytes, features, has
    geometry)], [layer left out])`` (``imports.unpack_layers``), the read
    made for *account*
    as :func:`read` makes it, which its caller names: an import a
    Discovery job adds serves no request. Raises as :func:`read` does, and
    ``ValueError`` for a converted file that does not read. The folder and
    the upload written there are this process's own: one it cannot make or
    write (an ``OSError``) is refused as a read that cannot be made now is,
    503 (:func:`_made_here`), and so is a converted file it cannot open now
    (:func:`made_file_opened_now`). The folder goes once the read is done;
    one that cannot be removed stays, and the log names it
    (:func:`removal_logged`)."""
    from utk_curio.sandbox.reads.imports import unpack_layers

    with _made_here("Could not make a folder for this read"):
        folder = inbox_folder()
    try:
        source = folder / name
        with _made_here(f"Could not make a copy of {name} for this read"):
            source.write_bytes(blob)
            os.chmod(source, 0o644)
        target = folder / "layers"
        read(kind, [source], into=target, account=account)
        with made_file_opened_now():
            return unpack_layers(target)
    finally:
        shutil.rmtree(folder, onexc=removal_logged)


#: The codes of ``sandbox_client.SandboxTransportError`` after which an
#: import can be tried again (:func:`not_imported`): a sandbox that could not
#: be reached or an answer that broke off, ``sandbox_unreachable``, and an
#: answer that timed out, ``sandbox_timeout``.
TRY_AGAIN = frozenset({"sandbox_unreachable", "sandbox_timeout"})


def not_imported(broken):
    """What an import raises whose read the sandbox could not be asked for,
    or whose answer broke off or timed out on its way, *broken*, a
    ``sandbox_client.SandboxTransportError`` (:func:`read`): that error
    again, with its status and code, in its words, then, for a code of
    :data:`TRY_AGAIN`, words that say nothing was imported and the import
    can be tried again (``gpkg.convert_gpkg_layers``,
    ``osm_pbf.convert_osm_pbf_layers``, ``shapefile.shapefile_to_parquet``;
    ``test_an_import_whose_sandbox_answer_breaks_off_or_times_out_answers_so_and_imports_nothing``).
    The sandbox's 401, ``sandbox_unauthorized``, keeps the client's words
    alone
    (``test_an_import_whose_read_the_sandbox_answers_401_answers_502_in_the_clients_words``)."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

    said = str(broken)
    if broken.payload.get("error") in TRY_AGAIN:
        said = f"{said} Nothing was imported: try again."
    return SandboxTransportError({**broken.payload, "message": said}, broken.status)


def _json_of(response) -> dict:
    """The JSON object *response* holds, else an empty one."""
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}
