"""What a dataset's rows need beyond its table, carried with each copy of it
into another account, and kept for it while it is published.

A saved output's rows name the files a node derived in its run's own folder
(``media_records``), and the collection those files came from, by the id it
has in the account that added it (``installer._install_imported``): another
account holds neither. Every copy of a dataset into another account brings
them (:func:`into_account`): an add of a published dataset
(:func:`from_catalog`), Save a copy into another account
(``projects/services._copy_saved_outputs``) and an owner's Apply of an invited
editor's dataset (``datasets/application/editor_requests``). It puts the
runs' folders the rows name into the target's media folder under the same
names, their regular files only, by descriptor (``exec_folders``), a link in
a run's folder left out (:func:`_bring_folder`): an add gives a second name
of each fixed copy publishing kept, and a copy of its own of any other file,
and Save a copy and Apply a copy of its own of each file, handed to the
execution account as the folder's other files are. It puts each collection
they name that the shared catalog does not hold in the target's store under
its own id, with only the files they name; and it points each row's ``path``
at the target's copy of its file (:func:`point_paths_at`). A copy whose
files cannot be copied raises, having taken back the runs' folders it put,
and its caller says so in words (:func:`files_not_copied`).

Publishing keeps the same for the published dataset in a companion folder
(:func:`publish`, :func:`companion`) beside the accounts' folders, on the same
disk as every media folder: a fixed copy of each file
(``exec_folders.fixed_copy``), the server's own, which every account may read
and only the server may write, so the publisher's later runs leave it as it
was, and each add links it. An unpublish removes it (:func:`unpublish`);
copies already added keep theirs. A start makes the files kept before then
fixed copies, once (:func:`fixed_copies_at_start`).
"""
from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import stat
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

#: In Curio's state folder, beside the accounts' folders: one companion
#: folder per published dataset (:func:`companion`).
PUBLISHED = "published"
#: In a companion: the collections its rows name, each in its store folder.
COLLECTIONS = "collections"
#: The lock file of an account's store that one copy into it at a time holds.
_LOCK_NAME = ".carry.lock"
_LOCK_NAMESPACE = "carried-files"
#: A path in a run's own folder, ``<media>/kept/<name>/<the file>``: the
#: folder's name and the file's place in it.
_RUN_FILE_RE = re.compile(r"^.*[/\\]kept[/\\](k[0-9a-f]{32})[/\\](.+)$")
#: In the folder of the companions: written once a start made every file
#: publishing kept a fixed copy (:func:`fixed_copies_at_start`).
_FIXED_MARK = ".fixed-copies"
#: The temporary name a start's fixed copy has, beside the file it replaces,
#: and the one it has while it is written (``exec_folders.Folder.copy_in``).
_FIXED_PART_RE = re.compile(r"^\.fixed\.[0-9a-f]{32}(\.part)?$")


def companion(entry_name: str) -> Path:
    """The companion folder of the published dataset *entry_name*
    (``<id>@<major>``): ``<state>/published/<entry>/``, holding the runs'
    folders its rows name (``kept/<name>/``) and the collections they name
    (``collections/<store folder>/``)."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.infrastructure.storage import DatasetId

    DatasetId.parse_dir(entry_name)
    return users_base().parent / PUBLISHED / entry_name


@dataclass(frozen=True)
class Account:
    """An account whose runs' folders and collections a copy takes from."""

    key: str

    def open_run_folder(self, name: str):
        """The account's run folder *name* (``media_dirs.derived_root``),
        open by descriptor (``media_dirs.media_folder``)."""
        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.sandbox.util.collections import KEPT_MEDIA

        return media_dirs.media_folder(self.key, KEPT_MEDIA, name)

    def collection(self, dataset_id: str) -> Path | None:
        return held(self.key, dataset_id)


@dataclass(frozen=True)
class Companion:
    """A published dataset's companion folder (:func:`companion`), which an
    add takes from."""

    root: Path

    def open_run_folder(self, name: str):
        """The run folder *name* publishing kept, open by descriptor: its
        files are fixed copies, or, kept before a start made them so
        (:func:`fixed_copies_at_start`), second names of the files node code
        wrote, the execution user's where it runs confined."""
        from utk_curio.sandbox.isolation import exec_folders
        from utk_curio.sandbox.util.collections import KEPT_MEDIA

        with exec_folders.open_base(self.root) as root:
            folder = root.reach([KEPT_MEDIA, name])
        folder.account = exec_folders.confined_uid()
        return folder

    def collection(self, dataset_id: str) -> Path | None:
        return _held(self.root / COLLECTIONS, dataset_id)


@dataclass
class _Needs:
    """What rows need beyond their table: the runs' folders they name, and
    each collection's files they name, by its id."""

    folders: set[str] = field(default_factory=set)
    files: dict[str, set[str]] = field(default_factory=dict)


def _held(store: Path, dataset_id: str) -> Path | None:
    """The folder of the dataset *dataset_id* in *store*, its newest major."""
    if not store.is_dir():
        return None
    folders = sorted(path for path in store.glob(f"{dataset_id}@*") if (path / "manifest.json").is_file())
    return folders[-1] if folders else None


def held(user_key: str, dataset_id: str) -> Path | None:
    """The folder of the dataset *dataset_id* in the store of the account
    *user_key*; None when it holds none."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir

    return _held(user_datasets_dir(user_key), dataset_id)


def collections_named(folder: Path) -> list[str]:
    """The ids of the collections the rows of the dataset folder *folder*
    name that the shared catalog does not hold: those a copy into another
    account carries (:func:`into_account`), and a dataflow that lists the
    dataset lists with it, so its editors read their files
    (``mutations.install_dataset``)."""
    return sorted(dataset_id for dataset_id in _needs(_data_files(folder)).files if not _shared(dataset_id))


def _shared(dataset_id: str) -> bool:
    """Whether the shared catalog holds *dataset_id*, which every account
    reads: a shipped collection."""
    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root

    return _held(catalog_root(), dataset_id) is not None


def _data_files(folder: Path) -> list[Path]:
    """The data files of the dataset folder *folder*: its manifest's, and a
    bundle's parts."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
    from utk_curio.sandbox.util.catalog_helpers import listed_bundle_parts

    data = folder / load_dataset_manifest(folder).data_file
    files = [data]
    if data.name == "bundle.json":
        files += [Path(file) for _part, file in listed_bundle_parts(data)]
    return [file for file in files if file.is_file()]


def _needs(data_files: Iterable[Path]) -> _Needs:
    """What the rows of *data_files* need: the runs' folders their media
    URLs name, and each collection's files, a derived file by the file it was
    derived from."""
    from utk_curio.backend.app.datasets.install import media_records

    needs = _Needs()
    for file in data_files:
        for dataset_id, file_id, kept in media_records.refs_in_file(file):
            if kept:
                needs.folders.add(kept)
            if dataset_id and file_id:
                needs.files.setdefault(dataset_id, set()).add(str(file_id).split("@", 1)[0])
    return needs


def _bring_folder(source, name: str, into, *, mode=None) -> bool:
    """The run's folder *name* of *source* (an :class:`Account` or a
    :class:`Companion`) put into the folder *into*, open by descriptor, under
    the same name: from an account, a copy of its own of each regular file,
    handed to *into*'s owner, at *mode* itself when one is given
    (``exec_folders.Folder.copy_tree_in``); from a companion, a second name
    of each of its fixed copies, and a copy of its own of any other file
    (``exec_folders.Folder.link_tree_in``). Its
    folders are made anew and handed to *into*'s owner, links and anything
    else left out, and it is built under a temporary name and then renamed,
    so a copy stopped partway leaves none. Whether it put one: not when
    *into* holds it already, or *source* has no such folder it reaches
    without a link."""
    from utk_curio.sandbox.isolation import exec_folders

    try:
        folder = source.open_run_folder(name)
    except (FileNotFoundError, exec_folders.LinkRefused):  # nothing to bring
        return False
    with folder:
        if isinstance(source, Companion):
            return into.link_tree_in(folder, name)
        return into.copy_tree_in(folder, name, mode=mode)


def _write_over(path: Path, table) -> None:
    """Write the Arrow *table* as the parquet file *path*: a new file renamed
    over it, never a write into it, since a copy's file may be a second name
    of its source's (``datasets/install/copy.py``)."""
    import pyarrow.parquet as pq

    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.partial")
    try:
        pq.write_table(table, partial)
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


def _only(table, wanted) -> object:
    """The rows of the Arrow *table* whose ``file_id`` is in *wanted*."""
    import pyarrow as pa

    return table.filter(pa.array([file_id in wanted for file_id in table["file_id"].to_pylist()]))


def _rows_of(index: Path, wanted: set[str]):
    """The rows of the collection index *index* whose files are *wanted*;
    None for an index with no ``file_id``."""
    import pyarrow.parquet as pq

    table = pq.read_table(index)
    if "file_id" not in table.column_names:
        return None
    return _only(table, wanted)


def _write_carried_manifest(source: Path, target: Path) -> None:
    """The collection manifest *source* written to *target* as a part of its
    resource (``discoverySource.narrowed``), as a narrowed add's is: it lists
    only the files the rows name, so the account's own add of the resource
    from the Discovery Catalog never takes it for the whole resource
    (``user_store.find_by_discovery_resource``)."""
    import json

    manifest = json.loads(source.read_text(encoding="utf-8"))
    discovered = manifest.get("discoverySource")
    if isinstance(discovered, dict):
        manifest["discoverySource"] = {**discovered, "narrowed": True}
    target.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _carry_collection(source: Path, target: Path, wanted: set[str]) -> bool:
    """The collection in the store folder *source*, with only its rows of the
    files *wanted*, put in the store folder *target*: copied there under a
    temporary name and renamed when *target* holds none, else the rows it
    lacks added to its index. Its files stay in their source, read with the
    reading account's own access. Whether it changed."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
    from utk_curio.sandbox.isolation import exec_folders

    manifest = load_dataset_manifest(source)
    rows = _rows_of(source / manifest.data_file, wanted)
    if rows is None or rows.num_rows == 0:
        return False
    if (target / "manifest.json").is_file():
        index = target / load_dataset_manifest(target).data_file
        held = pq.read_table(index)
        lacking = set(rows["file_id"].to_pylist()) - set(held["file_id"].to_pylist())
        extra = _only(rows, lacking)
        if extra.num_rows == 0:
            return False
        _write_over(index, pa.concat_tables([held, extra], promote_options="permissive"))
        return True
    # The folders that hold it, each made 0755 by descriptor when it is not there.
    exec_folders.open_base(target.parent, create=True).close()
    staging = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.partial")
    try:
        staging.mkdir()
        _write_carried_manifest(source / "manifest.json", staging / "manifest.json")
        _write_over(staging / manifest.data_file, rows)
        os.replace(staging, target)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return True


def point_paths_at(data_file: Path, target_key: str) -> bool:
    """Point each ``path`` value of the parquet file *data_file* that lies in
    a run's own folder (``<media>/kept/<name>/...``) at the same file of that
    folder in the media folder of the account *target_key*, which holds the
    copy's files under the same names: a node of that account reading a row
    opens its own copy (:func:`_run_file_in`). A value whose place leaves
    the run's folder, or holds a name that is not a plain one, is left as it
    was. Written as a new file renamed over it (:func:`_write_over`).
    Whether it changed."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    if data_file.suffix.lower() != ".parquet" or not data_file.is_file():
        return False
    table = pq.read_table(data_file)
    if "path" not in table.column_names:
        return False
    at = table.column_names.index("path")
    column = table.column(at)
    if not (pa.types.is_string(column.type) or pa.types.is_large_string(column.type)):
        return False
    changed = False
    values = []
    for value in column.to_pylist():
        found = _RUN_FILE_RE.match(value) if isinstance(value, str) else None
        if found is not None:
            moved = _run_file_in(target_key, found.group(1), found.group(2))
            if moved is not None and moved != value:
                value, changed = moved, True
        values.append(value)
    if not changed:
        return False
    metadata = table.schema.metadata
    table = table.set_column(at, table.schema.field(at), pa.array(values, type=column.type))
    _write_over(data_file, table.replace_schema_metadata(metadata))
    return True


def _run_file_in(target_key: str, kept: str, place: str) -> str | None:
    """The path of the file at *place* in the run's folder *kept* in the
    media folder of the account *target_key* (``media_dirs.derived_root``),
    for its node to open, named with no filesystem call
    (``exec_folders.path_for_child``). *place* is the file's place below the
    folder (:func:`_names_in`); None when it leaves the folder, or one of its
    names is not a plain one."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    names = _names_in(place)
    if names is None:
        return None  # a place outside the run's folder: the value is left as it was
    try:
        return exec_folders.path_for_child(media_dirs.derived_root(target_key, kept=kept), *names)
    except exec_folders.LinkRefused:  # the value is left as it was
        return None


def _names_in(place: str) -> list | None:
    """The names of *place*, a file's place below a folder, one below the
    other: ``/`` between them, or this system's own separator (``os.sep``,
    ``os.altsep``), an empty or a ``.`` name left out, and a ``..`` taking
    off the name before it. None when a ``..`` would leave the folder."""
    for separator in (os.sep, os.altsep):
        if separator and separator != "/":
            place = place.replace(separator, "/")
    names: list = []
    for name in place.split("/"):
        if name == "..":
            if not names:
                return None
            names.pop()
        elif name not in ("", "."):
            names.append(name)
    return names


def into_account(source, target_key: str, folders: Iterable[Path]) -> None:
    """Bring into the account *target_key* what the rows of the dataset
    folders *folders*, its copies of the *source*'s (an :class:`Account` or a
    :class:`Companion`), need beyond their tables: the runs' folders they
    name, put into its media folder under the same names, a copy of its own
    of each file from an account, and from a companion a second name of each
    fixed copy and a copy of its own of any other file (:func:`_bring_folder`);
    each collection they name that the shared catalog does not hold, in its
    store under its own id, with only the files they name
    (:func:`_carry_collection`); and each row's ``path`` pointed at its copy
    of the file (:func:`point_paths_at`). What it holds already stays. One
    copy into an account at a time, under its store's lock. A copy that
    cannot finish, a full disk among the reasons, raises its ``OSError``
    once it has taken back the runs' folders it put (:func:`_take_back`)."""
    from utk_curio.backend.app.common.file_locks import exclusive_lock
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    data_files = [file for folder in folders for file in _data_files(Path(folder))]
    needs = _needs(data_files)
    if not needs.folders and not needs.files:
        return
    store = user_datasets_dir(target_key)
    store.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(store / _LOCK_NAME, namespace=_LOCK_NAMESPACE, key=target_key):
        put: list = []
        try:
            if needs.folders:
                # The folder of its runs' folders, made and handed to the
                # execution user as a node finds it, reached following no link.
                with media_dirs.media_folder(target_key, KEPT_MEDIA, create=True) as kept:
                    for name in sorted(needs.folders):
                        if _bring_folder(source, name, kept):
                            put.append(name)
            for dataset_id, wanted in sorted(needs.files.items()):
                held = None if _shared(dataset_id) else source.collection(dataset_id)
                if held is None:
                    continue
                target = dataset_dir(target_key, held.name)
                if _carry_collection(held, target, wanted):
                    index_repo.safe_upsert_from_dir(target_key, target)
            for file in data_files:
                point_paths_at(file, target_key)
        except OSError:
            _take_back(target_key, put)
            raise


def _take_back(target_key: str, names) -> None:
    """Remove the runs' folders *names* that a copy into the account
    *target_key* put in its media folder and could not finish
    (:func:`into_account`), by descriptor (``exec_folders.Folder.remove``).
    What cannot be removed stays where nothing names it, for the sweep of
    such folders (``kept.sweep_kept_media``)."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    if not names:
        return
    with contextlib.suppress(OSError, ValueError):  # what stays, the sweep of unnamed folders removes
        with media_dirs.media_folder(target_key, KEPT_MEDIA) as kept:
            for name in names:
                kept.remove(name)


def files_not_copied(name: str, error: OSError) -> str:
    """The words a publish, Save a copy or an owner's Apply answers with when
    the files the rows of *name* need could not be copied, for the reason
    *error* gives."""
    return f"The files of {name} could not be copied: {error.strerror or error}."


def publish(publisher_key: str | None, entry: Path) -> None:
    """Keep for the published dataset *entry*, a folder of the shared
    catalog, what its rows need beyond its table, in its companion
    (:func:`companion`): every data file's record of the runs' folders its
    rows name (``media_records.write_record``), those folders copied from the
    media folder of the account *publisher_key*, each file a fixed copy, the
    server's own at ``exec_folders.FIXED_MODE``, read by descriptor, and each
    collection the rows name that the shared catalog does not hold, with
    only the files they name. With no publisher, an entry no account's runs
    made, only the records. It replaces what an earlier publish of it
    kept, once all of it is copied: a copy that cannot finish raises its
    ``OSError`` and leaves the earlier one as it was. The folders it makes,
    the one of every companion among them, are 0755 by descriptor whatever
    the creation mask (``exec_folders.open_base``)."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    data_files = _data_files(entry)
    for file in data_files:
        media_records.write_record(file)
    needs = _needs(data_files) if publisher_key else _Needs()
    source = Account(publisher_key) if publisher_key else None
    target = companion(entry.name)
    staging = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.partial")
    try:
        if needs.folders:
            with exec_folders.open_base(staging / KEPT_MEDIA, create=True) as kept:
                for name in sorted(needs.folders):
                    _bring_folder(source, name, kept, mode=exec_folders.FIXED_MODE)
        for dataset_id, wanted in sorted(needs.files.items()):
            held = None if _shared(dataset_id) else source.collection(dataset_id)
            if held is not None:
                _carry_collection(held, staging / COLLECTIONS / held.name, wanted)
        shutil.rmtree(target, ignore_errors=True)
        if staging.exists():
            os.replace(staging, target)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def unpublish(entry_name: str) -> None:
    """Remove what publishing kept for the dataset *entry_name*
    (:func:`publish`). Copies already added keep their own."""
    shutil.rmtree(companion(entry_name), ignore_errors=True)


def from_catalog(entry_name: str, target_key: str, dest: Path) -> None:
    """Bring into the account *target_key* what the rows of *dest*, its copy
    of the published dataset *entry_name*, need beyond their table, from
    what publishing kept for it (:func:`publish`)."""
    root = companion(entry_name)
    if root.is_dir():
        into_account(Companion(root), target_key, [dest])


@dataclass
class _Fixed:
    """What a start did to the files publishing kept: how many it made fixed
    copies, how many names of accounts' runs' folders it pointed at them,
    how many published datasets name no publisher it reads, and how many
    published datasets and files it left for the next start; and which
    accounts' runs' folders it took the temporary names a stopped start left
    out of (:func:`_point_at`)."""

    files: int = 0
    names: int = 0
    unread: int = 0
    left: int = 0
    cleaned: set = field(default_factory=set)


def fixed_copies_at_start() -> str | None:
    """Make the files publishing kept before it kept fixed copies fixed
    copies (``exec_folders.fixed_copy``), once, at the home backend's start:
    each file of a companion's runs' folders that is not one, or that is a
    second name of its publisher's file, is replaced by one, and each name of
    the file it replaced in an account's run's folder of the same name, but
    the publisher's own, is pointed at the copy (:func:`_fix_file`). It all
    goes by descriptor, following no link, and each run's folder of a
    companion is walked whole. A mark beside the companions, written once
    nothing is left, says it is done and as which account the server ran,
    whose fixed copies they are, and is read first: a later start as that
    account does nothing, and one as another account makes them its own
    fixed copies again. Returns the line the start logs; None, having
    written nothing, when a start as this account did it already or nothing
    was ever published."""
    from utk_curio.backend.app.common.user_storage import users_base

    published = users_base().parent / PUBLISHED
    if not published.is_dir() or _marked(published / _FIXED_MARK):
        return None
    fixed = _make_fixed_copies(published)
    if not fixed.left:
        (published / _FIXED_MARK).write_text(f"{_server_account()}\n", encoding="utf-8")
    return (
        f"Published datasets: {fixed.files} file(s) made fixed copies, {fixed.names} added copy(ies) "
        f"pointed at them, {fixed.unread} naming no publisher, {fixed.left} left for the next start"
    )


def _server_account() -> str:
    """The account this process runs as, as the mark of
    :func:`fixed_copies_at_start` records it: its user id, or ``-`` on a
    system that has none."""
    return str(os.geteuid()) if hasattr(os, "geteuid") else "-"


def _marked(mark: Path) -> bool:
    """Whether the mark *mark* says a start as this process's account made
    the files publishing kept fixed copies: not when there is none, or it
    names another account, or it cannot be read."""
    try:
        return mark.read_text(encoding="utf-8").strip() == _server_account()
    except (OSError, ValueError):
        return False  # no mark this account wrote: the start makes them again


def _make_fixed_copies(published: Path) -> _Fixed:
    """:func:`fixed_copies_at_start` over the companions in *published*:
    the accounts' runs' folders of the names the companions keep, listed
    once, and each companion's runs' folders made fixed copies, the names of
    every account's run's folder but the publisher's pointed at them, and
    none where the published dataset names no publisher it reads. A
    published dataset whose manifest cannot be read is left whole for the
    next start."""
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    fixed = _Fixed()
    runs = {entry: _runs_of(published / entry) for entry in _entries(published)}
    holders = _holders({name for names in runs.values() for name in names})
    for entry, names in runs.items():
        own = {account for name in names for account, below in holders.get(name, ()) if below == (KEPT_MEDIA, name)}
        try:
            known, publisher = _publisher_of(entry, own)
        except OSError:
            fixed.left += 1
            logger.warning("The manifest of the published dataset %s could not be read", entry, exc_info=True)
            continue
        if not known:
            fixed.unread += 1
        for name in names:
            others = [
                (account, below) for account, below in holders.get(name, ())
                if known and (account, below) != (publisher, (KEPT_MEDIA, name))
            ]
            _fix_run_folder(published / entry, name, publisher, others, fixed)
    return fixed


def _entries(published: Path) -> list[str]:
    """The companions in *published*, by name, listed by descriptor
    (``exec_folders.folders_in``): a link, a publish's temporary folder and
    anything not named as a published dataset is left out."""
    from utk_curio.backend.app.datasets.infrastructure.storage import DatasetId
    from utk_curio.sandbox.isolation import exec_folders

    entries = []
    for name in exec_folders.folders_in(published):
        try:
            DatasetId.parse_dir(name)
        except ValueError:
            continue  # a publish's temporary folder, or no companion
        entries.append(name)
    return entries


def _runs_of(entry_dir: Path) -> list[str]:
    """The names of the runs' folders the companion *entry_dir* keeps,
    listed by descriptor."""
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA, KEPT_NAME_RE

    return [name for name in exec_folders.folders_in(entry_dir / KEPT_MEDIA) if KEPT_NAME_RE.match(name)]


def _holders(names: set) -> dict:
    """Each run's folder of *names* in the accounts' media folders, by
    name: ``(account, its names below the account's media folder)``, as
    ``media_dirs.run_folders`` lists them, by descriptor, following no
    link."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    found: dict = {}
    if not names:
        return found
    for account, below in media_dirs.run_folders():
        if below[-1] in names:
            found.setdefault(below[-1], []).append((account, below))
    return found


def _publisher_of(entry_name: str, keys) -> tuple[bool, str | None]:
    """Whether the shared catalog's *entry_name* names its publisher, and
    which of the accounts *keys* it names: the one whose user is the
    publisher its manifest records (``str(user)``, as publishing records
    it), None when it is none of them. A manifest that is not there or is
    not one names none; one that cannot be read raises its ``OSError``."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest_from_dir
    from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root
    from utk_curio.backend.app.users import repositories as user_repo

    try:
        publisher = load_dataset_manifest_from_dir(catalog_root() / entry_name).publisher
    except (ManifestError, ValueError):
        return False, None
    for key in sorted(keys):
        user = user_repo.user_by_id(int(key)) if key.isdigit() else None
        if user is not None and str(user) == publisher:
            return True, key
    return True, None


def _fix_run_folder(entry_dir: Path, name: str, publisher: str | None, others, fixed: _Fixed) -> None:
    """Each file of the run's folder *name* of the companion *entry_dir* made a
    fixed copy where it is not one or is a second name of the *publisher*'s
    file (:func:`_unfixed`), the names of the file it replaced in the
    accounts' runs' folders *others* pointed at the copy (:func:`_fix_file`).
    The folder is walked whole by descriptor, each file done as the walk
    reads it, so one start does a folder of any size; as an add, it leaves
    out what is more than ``exec_folders.DEPTH`` folders deep. A temporary
    name a stopped start left goes."""
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    try:
        with exec_folders.open_base(entry_dir) as base:
            run = base.reach([KEPT_MEDIA, name])
    except (FileNotFoundError, exec_folders.LinkRefused):
        return  # gone since it was listed
    with run:
        # What publishing kept before is second names of what node code wrote.
        run.account = exec_folders.confined_uid()
        for names, status in exec_folders.walk(run):
            if not names or not stat.S_ISREG(status.st_mode):
                continue  # the folder itself, or one in it
            if _FIXED_PART_RE.match(names[-1]):
                _remove(run, names)
            elif _unfixed(status, publisher, name, names):
                _fix_file(run, names, status, others, fixed)


def _unfixed(status, publisher: str | None, name: str, names) -> bool:
    """Whether the file *names* of a companion's run's folder *name*, of the
    status *status*, is to be made a fixed copy: it is not one, or it is a
    second name of the *publisher*'s file at the same place."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    if not exec_folders.fixed_copy(status):
        return True
    if publisher is None:
        return False
    theirs = media_dirs.media_file_status(publisher, KEPT_MEDIA, name, *names)
    return theirs is not None and (theirs.st_dev, theirs.st_ino) == (status.st_dev, status.st_ino)


def _fix_file(run, names, status, others, fixed: _Fixed) -> None:
    """Replace the file *names* of the companion's run's folder *run*, of
    the status *status*, by a fixed copy of it: written beside it under a
    temporary name, then each name of it in the accounts' runs' folders
    *others* pointed at the copy (:func:`_point_at`), then the copy renamed
    into its place, last, so a start stopped partway finds the file still to
    do. A file that changed since it was read is left as it is, and so is
    one the module does not open (``exec_folders.Folder.open_fd``), which no
    add takes either."""
    from utk_curio.sandbox.isolation import exec_folders

    *folders, leaf = names
    try:
        here = run.reach(folders)
    except (FileNotFoundError, exec_folders.LinkRefused):
        return  # gone since it was read
    with here:
        now = here.stat_entry(leaf)
        if now is None or (now.st_dev, now.st_ino) != (status.st_dev, status.st_ino):
            return  # changed since it was read
        part = f".fixed.{uuid.uuid4().hex}"
        copied = done = False
        try:
            with here.open_file(leaf) as handle:
                here.copy_in(handle, part, mode=exec_folders.FIXED_MODE)
            copied = True
            for account, below in others:
                fixed.names += _point_at(here, part, account, (*below, *folders), leaf, status, fixed.cleaned)
            here.rename_entry(part, here, leaf)
            fixed.files += 1
            done = True
        except OSError as error:
            # A file the module does not open is left as it is, as an add leaves it out.
            if copied or not isinstance(error, exec_folders.NotARegularFile):
                fixed.left += 1
                logger.warning("A published file could not be made a fixed copy: %s", here.at(leaf), exc_info=True)
        finally:
            if not done:
                here.remove(part)


def _point_at(here, part: str, account: str, below, leaf: str, status, cleaned: set) -> int:
    """Point the name *leaf* of the folder *below* in the media folder of
    *account* at the fixed copy *part* of the folder *here*, when that name
    is of the file *status* is of: a second name of the copy made beside it,
    then renamed over it. The first time a start opens that folder, the
    temporary names a stopped start left in it go first (:func:`_remove_parts`);
    *cleaned* holds the folders it opened. How many names it pointed, 1 or 0."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    try:
        there = media_dirs.media_folder(account, *below)
    except (OSError, ValueError):
        return 0  # not there, or not reached without following a link
    with there:
        if (account, tuple(below)) not in cleaned:
            cleaned.add((account, tuple(below)))
            _remove_parts(there)
        now = there.stat_entry(leaf)
        if now is None or (now.st_dev, now.st_ino) != (status.st_dev, status.st_ino):
            return 0
        name = f".fixed.{uuid.uuid4().hex}"
        there.link_in(here, part, name)
        try:
            there.rename_entry(name, there, leaf)
        except OSError:
            there.remove(name)
            raise
    return 1


def _remove_parts(folder) -> None:
    """Remove from *folder*, a folder of an account's run's folder open by
    descriptor, each regular file of a temporary name a start stopped
    partway left (:data:`_FIXED_PART_RE`), read one entry at a time, then
    each removed by its name."""
    from utk_curio.sandbox.isolation import exec_folders

    left = [
        name for name, status in exec_folders.statuses(folder)
        if _FIXED_PART_RE.match(name) and stat.S_ISREG(status.st_mode)
    ]
    for name in left:
        folder.remove(name)


def _remove(run, names) -> None:
    """Remove the file *names* of the folder *run*: a temporary name a
    start stopped partway left."""
    from utk_curio.sandbox.isolation import exec_folders

    *folders, leaf = names
    with contextlib.suppress(FileNotFoundError, exec_folders.LinkRefused):  # gone already
        with run.reach(folders) as here:
            here.remove(leaf)
