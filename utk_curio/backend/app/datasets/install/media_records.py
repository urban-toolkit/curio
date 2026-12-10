"""The runs' folders a saved output's rows name, recorded beside its data files.

A node that derives files from a collection's files (a frame, a clip, an
overlay) writes them in its run's own folder (``media_dirs.derived_root``),
whose name the URLs of the rows it derives carry (``?kept=<name>``). A saved
output holds such rows, its own run's or rows it handed on from earlier steps,
so each of its data files has a record of the folders they name beside it,
``<file>.media.json``, read from the rows when the output is installed, by the
rule the dashboard's links read media URLs by (``collections.media_ref``). A
folder a saved output records stays as long as the output does
(``runs/kept.py``), and deleting the output from the Data Catalog removes the
folders nothing else names (``datasets/application/mutations.py``). The record
is a file of the dataset's folder, so every copy of the dataset carries it
(``datasets/install/copy.py``), and it goes with that folder.

The rows are read here only within the caps of ``sandbox/util/saved_rows.py``:
a Parquet file's footer, a row group's text and its decode sidecar, and a JSON
file whose bytes cannot name a media URL. Past them the read ``media.refs``
reads them (:func:`named_in_file`).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import NamedTuple

from utk_curio.backend.app.reads import FOR_THE_REQUEST

logger = logging.getLogger(__name__)

#: What a data file's record of its rows' folders is named after it.
MEDIA_SIDECAR_SUFFIX = ".media.json"


def record_path(data_path) -> Path:
    """The record of *data_path*'s rows' folders: ``<file>.media.json``."""
    data_path = Path(data_path)
    return data_path.with_name(data_path.name + MEDIA_SIDECAR_SUFFIX)


class Named(NamedTuple):
    """What the rows of a saved output's data file name: *folders*, the
    runs' folders their media URLs name, and *files*, each collection's
    files they name, by the id of the file each is or was derived from."""

    folders: frozenset
    files: dict


#: The rows of a file that name no media URL.
NOTHING_NAMED = Named(frozenset(), {})


def named_in_file(data_path, *, account=FOR_THE_REQUEST) -> Named:
    """What the rows of the data file *data_path* name (:class:`Named`):
    a Parquet file's, read here within the caps
    ``saved_rows.refs_in_parquet`` holds it to, and a JSON file's, of which
    a file whose bytes cannot name a media URL is not parsed
    (``saved_rows.may_name_media``). A Parquet file past those caps and a
    JSON file whose bytes can name one are read by the read ``media.refs``,
    made for *account* as ``reads.read`` makes it. A file of another kind
    names none.

    A read that could not be made now (``reads.not_made_now``), a read that
    ended without a result (``reads.ended_without_a_result``: its process
    stopped past its time or memory budget, or its answer refused, one past
    ``protocol.MAX_MANIFEST_BYTES`` among them), a sandbox that could not be
    asked, and an open here that cannot be made now
    (``reads.cannot_open_now``) raise what they raised: the install, copy
    or publish that asked fails, and the record :func:`write_record` keeps
    stays as it was (``test_saved_rows_in_place.py``,
    ``test_saved_rows_reads.py``). A file that cannot be read for a reason
    of its own names none, and the log says so."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.util import saved_rows

    path = Path(data_path)
    suffix = path.suffix.lower()
    try:
        if suffix == ".parquet":
            try:
                refs = saved_rows.refs_in_parquet(path)
            except saved_rows.PastTheCaps:
                return _named(reads.read("media.refs", [path], {"format": "parquet"}, account=account))
            return _named(saved_rows.named(refs))
        if suffix == ".json":
            if not saved_rows.may_name_media(path):
                return NOTHING_NAMED
            return _named(reads.read("media.refs", [path], {"format": "json"}, account=account))
    except Exception as exc:  # noqa: BLE001 - an output Curio cannot read names no file
        if (
            isinstance(exc, SandboxTransportError) or reads.not_made_now(exc) or reads.cannot_open_now(exc)
            or reads.ended_without_a_result(exc)
        ):
            raise
        logger.warning("Could not read which files the rows of %s name", path, exc_info=True)
    return NOTHING_NAMED


def _named(answer) -> Named:
    """The :class:`Named` that the grouped answer *answer* gives
    (``saved_rows.named``), each run's folder, collection and file checked
    as a media URL names them (``collections.media_ref``): one of another
    shape is left out."""
    from utk_curio.sandbox.util.collections import KEPT_NAME_RE, media_ref

    answer = answer if isinstance(answer, dict) else {}
    folders = answer.get("folders")
    files = answer.get("files")
    kept = frozenset(
        name for name in (folders if isinstance(folders, list) else [])
        if isinstance(name, str) and KEPT_NAME_RE.match(name)
    )
    named: dict = {}
    for collection, ids in (files.items() if isinstance(files, dict) else []):
        for file_id in (ids if isinstance(ids, list) else []):
            ref = media_ref(f"/api/datasets/{collection}/media/{file_id}") if isinstance(file_id, str) else None
            if ref is not None and ref[0] == collection and ref[1] == file_id:
                named.setdefault(collection, set()).add(file_id)
    return Named(kept, named)


def folders_in_file(data_path, *, account=FOR_THE_REQUEST) -> set[str]:
    """The runs' folders the rows of the data file *data_path* name
    (:func:`named_in_file`, its read made for *account*)."""
    return set(named_in_file(data_path, account=account).folders)


def write_record(data_path, *, account=FOR_THE_REQUEST) -> set[str]:
    """Record beside the data file *data_path* the runs' folders its rows
    name (:func:`folders_in_file`, its read made for *account*), or remove
    its record when they name none; the folders. Where each account runs as
    a system account of its own, the folders are then opened to the editors
    the account whose store holds the file invited
    (``media_grants.open_to_invited_editors``)."""
    from utk_curio.backend.app.datasets.install import media_grants
    from utk_curio.backend.app.datasets.install.installer import write_whole

    folders = folders_in_file(data_path, account=account)
    record = record_path(data_path)
    if not folders:
        record.unlink(missing_ok=True)
        return folders
    text = json.dumps({"folders": sorted(folders)})
    write_whole(record, lambda partial: partial.write_text(text, encoding="utf-8"))
    media_grants.open_to_invited_editors(data_path, folders)
    return folders


def _read_record(record: Path) -> set[str]:
    """The runs' folders one record names; none when there is no record."""
    from utk_curio.sandbox.util.collections import KEPT_NAME_RE

    if not record.is_file():
        return set()
    try:
        named = json.loads(record.read_text(encoding="utf-8")).get("folders")
    except (OSError, ValueError, AttributeError):
        logger.warning("Could not read the record %s", record)
        return set()
    if not isinstance(named, list):
        return set()
    return {name for name in named if isinstance(name, str) and KEPT_NAME_RE.match(name)}


def recorded_folders(folder) -> set[str]:
    """The runs' folders the records in the dataset folder *folder* name,
    every data file's and every bundle part's."""
    found: set[str] = set()
    root = Path(folder)
    if not root.is_dir():
        return found
    for record in root.rglob(f"*{MEDIA_SIDECAR_SUFFIX}"):
        found |= _read_record(record)
    return found


def folders_of_data_file(data_path) -> set[str]:
    """The runs' folders a saved output's data file *data_path* records, the
    file a run reads it from (``node_exec.resolve_saved_inputs``): its own
    record, and for a bundle (``bundle.json``) its parts' records."""
    from utk_curio.sandbox.util.catalog_helpers import listed_bundle_parts

    path = Path(data_path)
    files = [path]
    if path.name == "bundle.json":
        files += [file for _part, file in listed_bundle_parts(path)]
    found: set[str] = set()
    for file in files:
        found |= _read_record(record_path(file))
    return found


def _recorded_in_store(user_key: str, prefix: str) -> set[str]:
    """The folders the records of the datasets of the store *user_key* whose
    folder names start with *prefix* name."""
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets

    found: set[str] = set()
    try:
        datasets = list_user_datasets(user_key)
    except ValueError:
        return found
    for dataset in datasets:
        if dataset.name.startswith(prefix):
            found |= recorded_folders(dataset)
    return found


def account_folders(user_key: str) -> set[str]:
    """The runs' folders the datasets of the account *user_key* name: the
    records of every dataset of its store, its saved outputs and its copies
    of another account's (an added published dataset, Save a copy, an Apply
    of an editor's, ``carry``). None for a key that names no account's
    store."""
    return _recorded_in_store(user_key, "")


def dataflow_folders(user_key: str, dataflow_id: str) -> set[str]:
    """The runs' folders the saved outputs of the dataflow *dataflow_id*
    name, in the store *user_key* of its owner: its nodes' computed
    datasets', found by the dataflow's part of their ids, never by a node's
    id alone."""
    from utk_curio.backend.app.datasets.install.installer import sanitize_node_id_segment

    return _recorded_in_store(user_key, f"computed.{sanitize_node_id_segment(str(dataflow_id))}.")
