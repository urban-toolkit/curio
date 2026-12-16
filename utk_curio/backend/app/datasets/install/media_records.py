"""The runs' folders a saved output's rows name, recorded beside its data files.

A node that derives files from a collection's files (a frame, a clip, an
overlay) writes them in its run's own folder (``media_dirs.derived_root``),
whose name the URLs of the rows it derives carry (``?kept=<name>``). A saved
output holds such rows, its own run's or rows it handed on from earlier steps,
so its data file, or a bundle's ``bundle.json`` for all its parts, has a
record of the folders they name beside it, ``<file>.media.json`` (a bundle an
older Curio installed has one beside each part instead), read from the rows
when the output is installed, by the
rule the dashboard's links read media URLs by (``collections.media_ref``);
rows that cannot be read now refuse the install, 503, which keeps nothing
(:func:`write_record`). A folder a saved output records stays as long as the
output does (``runs/kept.py``), and deleting the output from the Data Catalog
removes the folders nothing else names (``datasets/application/mutations.py``).
The record is a file of the dataset's folder, so every copy of the dataset
carries it (``datasets/install/copy.py``), and it goes with that folder.

The rows are read here only within the caps of ``sandbox/util/saved_rows.py``:
a Parquet file's footer, a row group's text and its decode sidecar, and a JSON
file whose bytes cannot name a media URL. Past them, and for a dict or list
output kept compressed, the read ``media.refs`` reads them
(:func:`named_in_file`).
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import NamedTuple

logger = logging.getLogger(__name__)

#: What a data file's record of its rows' folders is named after it.
MEDIA_SIDECAR_SUFFIX = ".media.json"

#: What the name of a file of a dataset's folder that is not in place ends
#: with: a record an install writes, until the install puts it in place
#: (:func:`held_path`), and an old file an install keeps beside the output
#: while it puts the new one in place (``take_back.Written.set_aside``).
#: Only the reads that keep runs' folders read such a record (*held*,
#: :func:`_records_in`).
HELD_SUFFIX = ".held"


def record_path(data_path) -> Path:
    """The record of *data_path*'s rows' folders: ``<file>.media.json``."""
    data_path = Path(data_path)
    return data_path.with_name(data_path.name + MEDIA_SIDECAR_SUFFIX)


def held_path(record) -> Path:
    """Where an install writes the record *record* until it puts it in place
    (``take_back.Written.held_back``): ``.<record's name>.held`` beside it,
    a dot first, so no ``<stem>.*`` look-up of the files read beside a data
    file takes it (``files_read_beside``)."""
    record = Path(record)
    return record.with_name(f".{record.name}{HELD_SUFFIX}")


class Named(NamedTuple):
    """What the rows of a saved output's data file name: *folders*, the
    runs' folders their media URLs name, and *files*, each collection's
    files they name, by the id of the file each is or was derived from."""

    folders: frozenset
    files: dict


#: The rows of a file that name no media URL.
NOTHING_NAMED = Named(frozenset(), {})


def named_in_file(data_path, *, account, strict: bool = False) -> Named:
    """What the rows of the data file *data_path* name (:class:`Named`):
    a Parquet file's, read here within the caps
    ``saved_rows.refs_in_parquet`` holds it to, and a JSON file's, of which
    a file whose bytes cannot name a media URL is not parsed
    (``saved_rows.may_name_media``). A Parquet file past those caps, a
    JSON file whose bytes can name one, and a dict or list output kept
    compressed, ``.json.zlib``, decompressed there up to
    ``json_zlib.MAX_JSON_BYTES``
    (``test_the_record_of_a_compressed_json_output_names_the_runs_folders_its_rows_name``),
    are read by the read ``media.refs``, made for *account* as
    ``reads.read`` makes it. A file of another kind names none.

    A read that could not be made now (``reads.not_made_now``), a read that
    ended without a result (``reads.ended_without_a_result``: its process
    stopped past its time or memory budget, or its answer refused, one past
    ``protocol.MAX_MANIFEST_BYTES`` among them), a read refused with any
    status but 422, which says nothing of the rows (a file outside the
    folders the sandbox reads from, a link, a file it does not find, a read
    it does not make), and a sandbox that could not be asked raise what
    they raised: the install, copy or publish that asked fails, and the
    record :func:`write_record` keeps stays as it was
    (``test_saved_rows_in_place.py``, ``test_saved_rows_reads.py``). So does
    an open here that cannot be made now (``reads.cannot_open_now``), but
    with *strict*, as the record's own read asks (:func:`folders_in_file`):
    there an error that says nothing of the rows raises
    ``reads.ReadRefused``, 503 ``runner-unavailable``, raised from it, in
    words that name the file alone, and the install that asked keeps
    nothing: one with its number (out of open files, an input or output
    error), met here or in the read, which refuses it 422 marked with that
    number (``reads.error_number``), or out of memory here
    (``test_an_install_refused_as_its_rows_cannot_be_read_takes_back_what_it_wrote``,
    ``test_an_install_whose_read_of_its_rows_meets_an_input_or_output_error_refuses_503_and_keeps_nothing``).
    A file that cannot be read for a reason of its own, which a read
    refuses 422, names none, and the log says so."""
    import os

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadRefused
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
        if path.name.lower().endswith(".json.zlib"):
            return _named(reads.read("media.refs", [path], {"format": "json.zlib"}, account=account))
    except Exception as exc:  # noqa: BLE001 - an output Curio cannot read names no file
        if (
            isinstance(exc, SandboxTransportError) or reads.not_made_now(exc) or reads.ended_without_a_result(exc)
            or (isinstance(exc, ReadRefused) and exc.status != 422)
        ):
            raise
        number = exc.errno if isinstance(exc, OSError) else reads.error_number(exc)
        if strict and (isinstance(exc, MemoryError) or number is not None):
            why = "out of memory" if isinstance(exc, MemoryError) else os.strerror(number)
            raise ReadRefused(
                503, "runner-unavailable", f"The rows of {path.name} could not be read now: {why}.",
            ) from exc
        if reads.cannot_open_now(exc):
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


def folders_in_file(data_path, *, account) -> set[str]:
    """The runs' folders the rows of the data file *data_path* name
    (:func:`named_in_file`, its read made for *account*, *strict*)."""
    return set(named_in_file(data_path, account=account, strict=True).folders)


def write_record(data_path, *, account, at=None) -> set[str]:
    """Record beside the data file *data_path* the runs' folders its rows
    name (:func:`folders_in_file`, its read made for *account*), in the file
    *at*, its record (:func:`record_path`) when none is given, or remove
    that file when they name none; the folders. An install writes it where
    no read that opens runs' folders looks until the install puts it in
    place (*at*, ``take_back.Written.held_back``). Rows that cannot be read
    now raise (:func:`named_in_file`, *strict*: ``reads.ReadRefused``, 503,
    or what the read raised) before the record is written or removed, so
    the record it has stays, and the install that writes it keeps nothing:
    the output its dataset held stays, with its record
    (``test_a_play_that_cannot_read_its_rows_now_saves_nothing_and_the_saved_output_keeps_its_record``). Where
    each account runs as a system account of its own, the install opens the
    folders to the editors the account whose store holds the file invited
    once it has succeeded, and a failed one opens none
    (``take_back.Written.open_once_done``,
    ``test_an_install_opens_its_outputs_runs_folders_only_once_it_has_succeeded``)."""
    return write_folders(
        folders_in_file(data_path, account=account), at=record_path(data_path) if at is None else at,
    )


def write_folders(folders, *, at) -> set[str]:
    """Record the runs' folders *folders* in the file *at*, a record, whole
    or not at all (``installer.write_whole``), or remove that file when
    there are none; the folders. A bundle's install records in one record,
    its ``bundle.json``'s (:func:`record_path`), the folders all its parts'
    rows name (:func:`folders_in_file` of each), so that record goes in
    place in one move, after every other file of the bundle
    (``bundle.install_computed_bundle_for_node``,
    ``test_a_look_between_a_bundles_moves_into_place_opens_nothing_of_one_that_fails``)."""
    from utk_curio.backend.app.datasets.install.installer import write_whole

    folders = set(folders)
    record = Path(at)
    if not folders:
        record.unlink(missing_ok=True)
        return folders
    text = json.dumps({"folders": sorted(folders)})
    write_whole(record, lambda partial: partial.write_text(text, encoding="utf-8"))
    return folders


def _named_in(text, record) -> set[str]:
    """The runs' folders the record *record* names, *text* its text or its
    bytes; none when it does not read as JSON of a record's shape, nested
    deeper than Python's parser takes among it, which the log says."""
    from utk_curio.sandbox.util.collections import KEPT_NAME_RE

    try:
        named = json.loads(text).get("folders")
    except (ValueError, AttributeError, RecursionError):
        logger.warning("Could not read the record %s", record)
        return set()
    if not isinstance(named, list):
        return set()
    return {name for name in named if isinstance(name, str) and KEPT_NAME_RE.match(name)}


def recorded_folders(folder, *, sweep=None) -> set[str] | None:
    """The runs' folders the records in the dataset folder *folder* name,
    every data file's and every bundle's, and every bundle part's an older
    Curio wrote, every level down, as a Data
    Catalog delete reads them before the folder goes
    (``datasets/application/mutations.py``): read through *sweep*
    (``exec_folders.Sweep``, one of its own when none is given) by
    :func:`_records_under`. None when it could not read them all: the delete
    then leaves the runs' folders they name to the sweep of old runs'
    folders (``kept.sweep_kept_media``,
    ``test_a_delete_keeps_the_runs_folders_its_record_names_while_it_cannot_be_read``)."""
    from utk_curio.sandbox.isolation import exec_folders

    sweep = exec_folders.Sweep() if sweep is None else sweep
    found: set[str] = set()
    return found if _records_under(sweep, folder, found) else None


def folders_of_data_file(data_path, *, sweep=None, links=None, held=False) -> set[str] | None:
    """The runs' folders a saved output's data file *data_path* records, the
    file a run reads it from (``node_exec.resolve_saved_inputs``): its own
    record, looked up and read by descriptor without following a link
    (``exec_folders.Sweep.status``, ``exec_folders.Sweep.read``) in the
    folder that holds the file, opened by its path, and with *held* the
    record an install under way wrote for it too (:func:`held_path`), as
    the reads that keep runs' folders read them (``kept.folders_named_by``);
    for a bundle (``bundle.json``), every record of its dataset's folder,
    two levels up, its own and any its parts have, every level down
    (:func:`_records_under`, with *held*). Each read through *sweep*
    (``exec_folders.Sweep``, one of its own when none is given). None when
    it could not read a record, which *sweep* counts, or the bundle's
    dataset's folder whole (:func:`_records_under`): which folders the
    output's rows name is not known, so no output that hands its rows on is
    kept (``kept.folders_named_by``,
    ``test_no_output_is_kept_that_hands_on_a_saved_outputs_rows_while_its_record_cannot_be_read``),
    and an invited editor's read that looks for it answers that the file
    cannot be opened now when no record read names the file's folder
    (``media._owners_store_through``). A record that is a link, or not a
    regular file, is not read: None, but with *links* (:func:`_not_followed`)."""
    import stat

    from utk_curio.sandbox.isolation import exec_folders

    sweep = exec_folders.Sweep() if sweep is None else sweep
    path = Path(data_path)
    found: set[str] = set()
    if path.name == "bundle.json":
        return found if _records_under(sweep, path.parent.parent, found, links, held) else None
    folder = sweep.opened(exec_folders.open_base, path.parent)
    if not folder:
        return set() if folder is exec_folders.GONE else None
    record = record_path(path)
    with folder:
        for name in (record.name, held_path(record).name) if held else (record.name,):
            status = sweep.status(folder, name)
            if status and not stat.S_ISREG(status.st_mode):
                if not _not_followed(links, folder.at(name)):
                    return None
                continue
            text = sweep.read(folder, name) if status else status
            if text is exec_folders.NOT_READ:
                return None
            if text is not exec_folders.GONE:  # gone: no record, its rows name no run's folder
                found |= _named_in(text, record.with_name(name))
    return found


def _not_followed(links, where) -> bool:
    """Whether a read of records that met *where*, the path of what no read
    follows where a dataset's folder or a record belongs (a link, a record
    that is not a regular file, a folder on another filesystem or deeper
    than a walk goes), goes on as one that read every record: with *links*,
    a list, *where* goes in it and the read goes on, for an invited editor's
    read, which answers it in words, as no later read would follow it either
    (``media._owners_store_through``), for the look that opens an account's
    runs' folders to the editors it invited, which names it and opens the
    rest (``media_grants._look``), and for the removals of runs' folders,
    which name it and keep every folder of the account, as what it may lead
    to is not read (``kept._saved_folders``); without, it does not
    (:func:`account_folders`)."""
    if links is None:
        return False
    links.append(where)
    return True


#: What the log has named of what no read follows in the accounts' stores
#: (:func:`tell_links`), as ``(reader, key, path)``, and its lock.
_told_links: set = set()
_telling = threading.Lock()

#: The most entries one line of the log names (:func:`tell_links`).
NAMED_LINKS = 20


def tell_links(key, links, reader: str, outcome: str) -> None:
    """Name in the log, once each for *reader*, with how many, what no read
    follows that a read of the records of the store of the account *key*
    found where a dataset's folder or a record belongs (*links*,
    :func:`account_folders`), at most :data:`NAMED_LINKS` on a line, on as
    many lines as it takes, each line then *outcome*, in words, what
    *reader* does while it is there: so an operator can find each one and
    remove it
    (``test_a_look_names_each_link_in_an_accounts_store_however_many``). The
    look that opens the runs' folders (``media_grants._look``) and the
    removals of runs' folders (``kept._saved_folders``) name them so."""
    with _telling:
        new = sorted(where for where in {str(where) for where in links} if (reader, key, where) not in _told_links)
        _told_links.update((reader, key, where) for where in new)
    for first in range(0, len(new), NAMED_LINKS):
        logger.warning(
            "The store of the account %s holds %d link(s), or other entries no read follows, where a dataset's "
            "folder or a record belongs: %s. %s", key, len(new), ", ".join(new[first:first + NAMED_LINKS]), outcome,
        )


def _records_under(sweep, path, found: set, links=None, held=False) -> bool:
    """Add to *found* the runs' folders the records in the folder *path*, a
    dataset's folder, name, every level down, the folder opened by its path
    through *sweep* (``exec_folders.Sweep``). Whether it read every record
    there (:func:`_records_in`, which takes *links* and *held*): so too when
    no folder has the path, and not when *sweep* counted something it could
    not read on the way, the folder itself, a listing of a folder in it or
    an entry's status among it."""
    from utk_curio.sandbox.isolation import exec_folders

    before = sweep.unread[0]
    folder = sweep.opened(exec_folders.open_base, path)
    if not folder:
        return folder is exec_folders.GONE
    with folder:
        whole = _records_in(sweep, folder, found, links, held)
    return whole and sweep.unread[0] == before


def account_folders(user_key: str, *, sweep=None, links=None, held=False) -> set[str] | None:
    """The runs' folders the datasets of the account *user_key* name: the
    records of every dataset of its store, its saved outputs and its copies
    of another account's (an added published dataset, Save a copy, an Apply
    of an editor's, ``carry``), read by :func:`_store_folders` through
    *sweep* (``exec_folders.Sweep``, one of its own when none is given).
    None when it could not read them all: which runs' folders the account's
    saved outputs keep is not known, so the removals of runs' folders keep
    every one of the account's (``kept.sweep_kept_media``,
    ``kept.forget_kept_media``, ``kept.forget_unnamed_media``,
    ``test_the_sweep_goes_on_past_an_account_whose_saved_outputs_records_it_cannot_read``),
    and the look that opens them to the editors the account invited counts
    it as one that waits (``media_grants``). With *links*, a list, what no
    read follows where a dataset's folder or a record belongs goes there
    instead, and the read goes on (:func:`_not_followed`): that look names
    it and opens the rest
    (``test_a_link_in_an_accounts_store_holds_no_account_and_the_look_opens_the_rest``).
    With *held*, the records of installs under way too (:func:`held_path`),
    as the removals read them, so the folders an install's rows name stay
    while it goes in; the look reads none, so it opens nothing an install
    names while it writes the output, nor anything of one that fails then
    (``take_back.Written.held_back``,
    ``test_a_look_while_an_install_is_under_way_opens_nothing_of_it``), a
    bundle's among them, whose one record goes in place after every other
    file of it (:func:`write_folders`,
    ``test_a_look_between_a_bundles_moves_into_place_opens_nothing_of_one_that_fails``)."""
    return _store_folders(user_key, "", sweep, links, held)


def dataflow_folders(user_key: str, dataflow_id: str, *, sweep=None, links=None) -> set[str] | None:
    """The runs' folders the saved outputs of the dataflow *dataflow_id*
    name, in the store *user_key* of its owner: its nodes' computed
    datasets', found by the dataflow's part of their ids, never by a node's
    id alone, read by :func:`_store_folders` through *sweep*
    (``exec_folders.Sweep``, one of its own when none is given). None when
    it could not read them all: an invited editor's read of a file in a
    folder none of the records read names then answers that it cannot be
    opened now (``media._owners_store_through``,
    ``test_an_invited_editors_read_through_her_dataflow_answers_503_while_her_record_cannot_be_read``).
    With *links*, a list, what no read follows where one of them belongs
    goes there instead (:func:`_not_followed`), and that read answers it in
    words."""
    from utk_curio.backend.app.datasets.install.installer import sanitize_node_id_segment

    return _store_folders(user_key, f"computed.{sanitize_node_id_segment(str(dataflow_id))}.", sweep, links)


def _store_folders(user_key: str, prefix: str, sweep, links=None, held=False) -> set[str] | None:
    """The runs' folders the records of the datasets of the store *user_key*
    whose folders' names start with *prefix* name. Read by descriptor,
    following no link, through *sweep* (``exec_folders.Sweep``, one of its
    own when none is given): the folder of the accounts' stores, the store's
    folder of datasets, each dataset's folder every level down
    (:func:`_records_in`, with *held*) and each record. None when it could
    not read one of those, which *sweep* counts, or found a link where one
    of them belongs, or anything else no read follows; with *links*, a
    list, what no read follows goes there instead, named where it is, the
    store's folder or its folder of datasets, and the read goes on
    (:func:`_not_followed`,
    ``test_a_link_where_an_accounts_folder_of_datasets_belongs_is_named_where_it_is``).
    A record that does not read as a record names none, and the log says
    so. No folder for a key that names no account's store, nor for a store
    with no datasets."""
    import os
    import stat

    from utk_curio.backend.app.common.user_storage import user_key_segment, users_base
    from utk_curio.backend.app.datasets.infrastructure.storage import DATASET_DIR_RE
    from utk_curio.sandbox.isolation import exec_folders

    try:
        key = user_key_segment(user_key)
    except ValueError:
        return set()  # no account's store
    sweep = exec_folders.Sweep() if sweep is None else sweep
    before = sweep.unread[0]
    stores = sweep.opened(exec_folders.open_base, users_base())
    if not stores:
        return set() if stores is exec_folders.GONE else None
    with stores:
        datasets = sweep.reached(stores, [key, "datasets"])
        if datasets is exec_folders.NOT_READ and sweep.unread[0] == before:
            # Not counted: a link, or anything else no read follows, where the
            # store or its folder of datasets belongs, named where it is.
            store = sweep.status(stores, key)
            where = stores.at(key)
            if store and stat.S_ISDIR(store.st_mode):
                where = os.path.join(where, "datasets")
            return set() if sweep.unread[0] == before and _not_followed(links, where) else None
    if not datasets:
        return set() if datasets is exec_folders.GONE else None
    found: set[str] = set()
    whole = True
    with datasets:
        for name, status in sweep.statuses(datasets):
            if not DATASET_DIR_RE.match(name) or not name.startswith(prefix):
                continue
            if stat.S_ISLNK(status.st_mode):
                whole = _not_followed(links, datasets.at(name)) and whole  # what it leads to is not read
                continue
            if not stat.S_ISDIR(status.st_mode):
                continue  # no dataset's folder
            unread = sweep.unread[0]
            folder = sweep.reached(datasets, [name])
            if folder is exec_folders.GONE:
                continue  # gone since it was listed
            if not folder:
                whole = (sweep.unread[0] == unread and _not_followed(links, datasets.at(name))) and whole
                continue
            with folder:
                whole = _records_in(sweep, folder, found, links, held) and whole
    return found if whole and sweep.unread[0] == before else None


def _records_in(sweep, folder, found: set, links=None, held=False) -> bool:
    """Add to *found* the runs' folders the records in *folder*, a dataset's
    folder or one in it, open by descriptor, name, every level down: each
    entry listed with its status, each folder reached and each record read
    by *sweep* (``exec_folders.Sweep``), one entry at a time. A record not
    in place, an install's until the install puts it in place or an old one
    an install keeps beside the output (:data:`HELD_SUFFIX`), only with
    *held*. Whether it read every record there: not when it could not read
    a folder or a record in it, which *sweep* counts, nor when it found a
    link in it, a record that is not a regular file, or a folder no walk
    takes (on another filesystem, too deep), any of which may lead to one;
    with *links*, a list, those go there instead (:func:`_not_followed`)."""
    import stat

    from utk_curio.sandbox.isolation import exec_folders

    whole = True
    for name, status in sweep.statuses(folder):
        if stat.S_ISDIR(status.st_mode):
            unread = sweep.unread[0]
            inner = sweep.reached(folder, [name])
            if inner is exec_folders.GONE:
                continue  # gone since it was listed
            if not inner:
                # Not counted: a link since it was listed, another filesystem, or too deep.
                whole = (sweep.unread[0] == unread and _not_followed(links, folder.at(name))) and whole
                continue
            with inner:
                whole = _records_in(sweep, inner, found, links, held) and whole
        elif stat.S_ISLNK(status.st_mode):
            whole = _not_followed(links, folder.at(name)) and whole  # what it leads to is not read
        elif name.endswith(MEDIA_SIDECAR_SUFFIX) or (held and name.endswith(MEDIA_SIDECAR_SUFFIX + HELD_SUFFIX)):
            if not stat.S_ISREG(status.st_mode):
                whole = _not_followed(links, folder.at(name)) and whole
                continue
            text = sweep.read(folder, name)
            if text is exec_folders.NOT_READ:
                whole = False
            elif text is not exec_folders.GONE:
                found |= _named_in(text, f"{folder.path}/{name}")
    return whole
