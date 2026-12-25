"""What a dataset's rows need beyond its table, carried with each copy of it
into another account, and kept for it while it is published.

A saved output's rows name the files a node derived in its run's own folder
(``media_records``), and the collection those files came from, by the id it
has in the account that added it (``installer._install_imported``): another
account holds neither. Every copy of a dataset into another account brings
them (:func:`into_account`): an add of a published dataset
(:func:`from_catalog`), Save a copy into another account
(``projects/services._copy_saved_outputs``), an owner's Apply of an invited
editor's dataset (``datasets/application/editor_requests``) and the install of
a result another account's run made (``bundle.install_node_output``). So does
a copy of a dataflow with each result it is given a record of, whose runs'
folders that record names (``projects/services._bring_results``). It puts the
runs' folders the rows name into the target's media folder under the same
names, their regular files only, by descriptor (``exec_folders``), a link in
a run's folder left out (:func:`_bring_folder`): an add gives a second name
of each fixed copy publishing kept, and a copy of its own of any other file,
and Save a copy and Apply a copy of its own of each file, handed over as the
folder's other files are (``media_dirs.media_folder``). It puts each collection
they name that the shared catalog does not hold in the target's store under
its own id, with only the files they name, or whole for a photo of map tiles
(:func:`_carry_collection`); and it points each row's ``path``
at the target's copy of its file, in the read ``carry.paths`` for a table
whose schema has a ``path`` column of text (:func:`point_paths_at`). The
rows are read for the target account, as ``media_records.named_in_file``
reads them (:func:`_needs`). Each collection
it makes waits beside its store folder until the rest is done, then goes in
place by a rename (:func:`_place_staged`), so the store holds none a copy
could still take back. Its caller holds the install lock of each collection
of the store it relies on, extends or puts (:func:`to_hold`), and a copy
refuses one outside them before it puts anything (:class:`NotHeld`). A copy
that cannot finish first takes back all it put: the runs' folders, each
collection it made, and the index of each collection it added rows to, as
it was (:func:`_take_back`), then raises
:class:`FilesNotCopied`, whose words say so, with the reason of an
``OSError`` that stopped it, a full disk among the reasons, or the words of
a read of the rows that was refused or ended without a result, or that the
sandbox could not be asked for (:func:`files_not_copied`), with status 503
where that read could not be made now, and where no room on the disk or
within its quota, or an input or output error, stopped the copy.

Every other copy of a dataset's files is one of this module's too: of a
folder (:func:`copy_folder`), of a file (:func:`copy_file`) and of an open
file into a folder reached by descriptor (:func:`copy_open_file`), each
whole or not at all, and each raising :class:`FilesNotCopied` where it
cannot finish (``test_dataset_copies_go_through_carry.py``).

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

from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

logger = logging.getLogger(__name__)

#: In Curio's state folder, beside the accounts' folders: one companion
#: folder per published dataset (:func:`companion`).
PUBLISHED = "published"
#: In a companion: the collections its rows name, each in its store folder.
COLLECTIONS = "collections"
#: The lock file of an account's store that one copy into it at a time holds.
_LOCK_NAME = ".carry.lock"
_LOCK_NAMESPACE = "carried-files"
#: In the folder of the companions: written once a start made every file
#: publishing kept a fixed copy (:func:`fixed_copies_at_start`).
_FIXED_MARK = ".fixed-copies"
#: The temporary name a start's fixed copy has, beside the file it replaces,
#: and the one it has while it is written (``exec_folders.Folder.copy_in``).
_FIXED_PART_RE = re.compile(r"^\.fixed\.[0-9a-f]{32}(\.part)?$")
#: The mode of each file a copy or a publish writes of its own: read by
#: every account, written by the server's alone, whatever the creation mask.
_FILE_MODE = 0o644
#: Why a copy whose collections changed each time its caller tried could not
#: be made (:class:`TryAgain`).
_CHANGING = "another action was changing them. Try again"


class FilesNotCopied(DatasetCatalogError):
    """A dataset's files could not be copied, for the reason of the
    ``OSError`` it is raised from, or the words of the read of the rows it
    is raised from (:func:`_reason`), in the words a route answers with
    (:func:`files_not_copied`), once the copy took back all it put
    (:func:`into_account`, :func:`publish`, :func:`copy_folder`,
    :func:`copy_file`, :func:`copy_open_file`), with status 500; with 400,
    as an import or a publish past it is refused, where a manifest.json it
    reads or writes is past ``manifest.MAX_DATASET_MANIFEST_BYTES``
    (``manifest.ManifestTooLarge``), in the cap's words
    (``test_a_folder_copy_whose_manifest_would_pass_32_mib_is_refused_in_the_caps_words``),
    or nested deeper than Curio reads or writes it
    (``manifest.ManifestTooDeep``), in words that say so;
    with 409 where the folder of an account it copies from or into is not that
    account's own yet (``exec_folders.NotHandedOver``), whose words say an
    account's files are not ready yet and that the server hands each account
    its files as it starts; with 503 where the read of the rows was refused
    as one that cannot be made now, which asking again later can make
    (:func:`_not_made_now`), or the sandbox could not be asked for it
    (:func:`_sandbox_not_asked`), and where no room on its disk or within its
    quota, or an input or output error, stopped it (:func:`_not_written_now`),
    which asking again later can find gone
    (``test_an_add_from_the_data_catalog_that_finds_no_room_answers_503_and_keeps_nothing``).
    An open on the way that cannot be made now
    (``reads.cannot_open_now``: out of open files among them) gets 500, its
    words naming that reason, in a folder not handed over too; a later copy
    whose opens are made tells the hand-over with 409
    (``test_an_add_whose_open_on_the_way_cannot_be_made_now_answers_500_then_409_in_a_folder_not_handed_over``).
    *reason* is that reason alone, for words of a caller's own, or None
    where the error gives none."""

    def __init__(self, name: str, error: BaseException | None = None):
        super().__init__(files_not_copied(name, error), _status_of(error))
        self.reason = _reason(error)


class NotHeld(RuntimeError):
    """A copy into an account would rely on, extend, place or take back a
    collection of its store whose install lock its caller does not hold
    (:func:`into_account`'s *held*): the collections the rows name changed
    after the caller read them (:func:`to_hold`). Raised before the copy
    puts anything, naming the dataset *name*. Its caller lets go of its
    locks, reads them again and tries again, a bounded number of times,
    then refuses in words that say to try again (:class:`TryAgain`)."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


class TryAgain(FilesNotCopied):
    """A copy of the dataset *name* whose collections changed each time its
    caller tried (:class:`NotHeld`), in words that say to try again, with
    status 409."""

    def __init__(self, name: str):
        super().__init__(name, NotHeld(name))
        self.status = 409


def _not_handed_over(error: BaseException | None) -> bool:
    """Whether *error* is an account's folder that is not its own yet
    (``exec_folders.NotHandedOver``)."""
    from utk_curio.sandbox.isolation import exec_folders

    return isinstance(error, exec_folders.NotHandedOver)


def _manifest_too_large(error: BaseException | None) -> bool:
    """Whether *error* is a manifest.json past
    ``manifest.MAX_DATASET_MANIFEST_BYTES`` (``manifest.ManifestTooLarge``)."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestTooLarge

    return isinstance(error, ManifestTooLarge)


def _manifest_too_deep(error: BaseException | None) -> bool:
    """Whether *error* is a manifest.json nested deeper than Curio reads or
    writes it (``manifest.ManifestTooDeep``)."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestTooDeep

    return isinstance(error, ManifestTooDeep)


def _not_made_now(error: BaseException | None) -> bool:
    """Whether *error* is a read of the rows refused as one that cannot be
    made now, 503 ``runner-unavailable`` (``reads.not_made_now``), as the
    Data Catalog's routes keep it (``datasets/routes._map_catalog_errors``)."""
    from utk_curio.sandbox.reads import ReadRefused

    return isinstance(error, ReadRefused) and error.status == 503


def _sandbox_not_asked(error: BaseException | None) -> bool:
    """Whether *error* is a read of the rows the sandbox could not be asked
    for (``sandbox_client.SandboxTransportError``): it was unreachable, timed
    out or refused the backend, as ``file_meta.counted`` takes it, a read
    that cannot be made now."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

    return isinstance(error, SandboxTransportError)


def _not_written_now(error: BaseException | None) -> bool:
    """Whether *error* stopped a copy for no room on its disk or within its
    quota, or for an input or output error, by its number
    (:func:`_number_of`, ``installer.NOT_WRITTEN_NOW``): a write that cannot
    be made now, which the Install of a node's output refuses with 503 too
    (``mutations._written_now``)."""
    from utk_curio.backend.app.datasets.install.installer import NOT_WRITTEN_NOW

    return _number_of(error) in NOT_WRITTEN_NOW


def _status_of(error: BaseException | None) -> int:
    """The status of a copy that *error* stopped (:class:`FilesNotCopied`):
    409 for an account's folder that is not its own yet, 400 for a
    manifest.json past ``manifest.MAX_DATASET_MANIFEST_BYTES`` or nested
    deeper than Curio reads or writes it, 503 for a
    read of the rows that cannot be made now or that the sandbox could not
    be asked for, and for no room or an input or output error
    (:func:`_not_written_now`), else 500."""
    if _not_handed_over(error):
        return 409
    if _manifest_too_large(error) or _manifest_too_deep(error):
        return 400
    if _not_made_now(error) or _sandbox_not_asked(error) or _not_written_now(error):
        return 503
    return 500


def _number_of(error: BaseException | None) -> int | None:
    """The number an ``OSError`` *error* gives, or, for a ``shutil.Error``,
    the first error it gathered that gives one, as the app's last handler
    reads it (``extensions.os_error_number``); None for any other error, or
    one that gives none."""
    from utk_curio.backend.extensions import os_error_number

    return os_error_number(error)


def _reason(error: BaseException | None) -> str | None:
    """The reason an ``OSError`` *error* gives by its number, or, for a
    ``shutil.Error``, the first error it gathered that gives one; for a
    :class:`NotHeld`, that another action was changing the files, and to try
    again; for a manifest.json past ``manifest.MAX_DATASET_MANIFEST_BYTES``
    (``manifest.ManifestTooLarge``), the cap's words, and for one nested
    deeper than Curio reads or writes it (``manifest.ManifestTooDeep``),
    words that say so, which name no path;
    for an account's folder that is not its own yet, that an
    account's files are not ready yet and that the server hands each account
    its files as it starts (``media_dirs.HANDING_OVER``); for a read of the
    rows that was refused or ended without a result (``reads.ReadRefused``,
    ``reads.ReadFailed``), the words the read gave, and for one the sandbox
    could not be asked for (``sandbox_client.SandboxTransportError``), the
    words of that error, which never name the sandbox's address, and for a
    media cache with no room (``cache_collection.check_room``), its words,
    each with no period at their end; None for any other error, so the words
    name no path of the server."""
    from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    if isinstance(error, NotHeld):
        return _CHANGING
    if _manifest_too_large(error) or _manifest_too_deep(error):
        return str(error)
    if _not_handed_over(error):
        return media_dirs.HANDING_OVER
    if isinstance(error, (ReadRefused, ReadFailed, SandboxTransportError, DownloadTooLarge)):
        return str(error).strip().rstrip(".").rstrip() or None
    number = _number_of(error)
    return os.strerror(number) if number is not None else None


def files_not_copied(name: str, error: BaseException | None = None) -> str:
    """The words a publish, an add, an open or a create of a dataflow, Save a
    copy or an owner's Apply answers with when the files of *name* could not
    be copied: with the reason *error* gives (:func:`_reason`), and with none
    where it gives none, so they name no path of the server."""
    reason = _reason(error)
    if reason:
        return f"The files of {name} could not be copied: {reason}."
    return f"The files of {name} could not be copied."


#: The words :func:`files_not_copied` gives, as an error that crossed from
#: another backend process carries them, with its status alone.
_NOT_COPIED_RE = re.compile(r"The files of .+ could not be copied(: .+)?\.", re.DOTALL)


def not_copied_words(error: BaseException) -> str | None:
    """The words of *error* when it is a copy of a dataset's files that could
    not be made: :class:`FilesNotCopied`, an error raised from one, or an
    error in :func:`files_not_copied`'s words with status 500, 503 where a
    read of the rows could not be made now (:func:`_not_made_now`,
    :func:`_sandbox_not_asked`) or no room or an input or output error
    stopped the copy (:func:`_not_written_now`), or 409
    where they say to try again (:class:`TryAgain`, or an account's folder
    not its own yet), as the installer raises for any other failure of its
    copy and as another backend process's answer comes back
    (``owner_calls``), or 400 where they give the words of a manifest.json
    past ``manifest.MAX_DATASET_MANIFEST_BYTES``, or of one nested deeper
    than Curio reads or writes it, as such an answer comes
    back
    (``test_a_copy_another_backend_process_refused_past_32_mib_keeps_its_words``).
    None for any other error, such as a dataset the shared catalog no longer
    holds."""
    from utk_curio.backend.app.datasets.domain.manifest import (
        _NESTED_TOO_DEEP,
        _NESTED_TOO_DEEP_TO_WRITE,
        _past_the_cap,
    )
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, FilesNotCopied):
            return str(cause)
        cause = cause.__cause__
    words = str(error)
    status = getattr(error, "status", None)
    again = words.endswith((f": {_CHANGING}.", f": {media_dirs.HANDING_OVER}."))
    manifest_refused = words.endswith(tuple(
        f": {why}." for why in (_past_the_cap("takes"), _past_the_cap("would take"),
                                _NESTED_TOO_DEEP, _NESTED_TOO_DEEP_TO_WRITE)
    ))
    said = status in (500, 503) or (status == 409 and again) or (status == 400 and manifest_refused)
    if said and _NOT_COPIED_RE.fullmatch(words):
        return words
    return None


def copy_folder(source, target, name: str, *, copy_function=None, ignore=None, manifest=None) -> None:
    """Copy the dataset folder *source* to *target*, which is not there yet,
    whole or not at all: each file by *copy_function*, ``shutil.copy2`` by
    default, what *ignore* names left out (``shutil.copytree``), and the
    files an install under way works on there, under names of their own, too
    (``take_back.working_file``,
    ``test_a_copy_made_while_an_install_is_under_way_leaves_out_the_files_it_works_on``),
    then, when *manifest* is given, that manifest written in the copy
    (``write_manifest``). A copy that cannot finish, for any reason, removes
    what it made of *target* and raises :class:`FilesNotCopied`, naming the
    dataset *name*, with the reason of the first ``OSError`` that stopped it:
    ``shutil.copytree`` gathers its files' errors into one ``shutil.Error``,
    which gives none, so a file's is taken as it fails, and a folder's that
    it could not make from the words it gathered. A *manifest* whose text
    would take more than ``manifest.MAX_DATASET_MANIFEST_BYTES`` is refused
    so, with 400 and the cap's words (``manifest.ManifestTooLarge``), and so
    is one nested deeper than Curio writes it, in words that say so
    (``manifest.ManifestTooDeep``)."""
    from utk_curio.backend.app.datasets.domain.manifest import write_manifest
    from utk_curio.backend.app.datasets.install.take_back import working_file

    copy = copy_function or shutil.copy2
    first: list[OSError] = []

    def copy_one(*args, **kwargs):
        try:
            return copy(*args, **kwargs)
        except OSError as error:
            first.append(error)
            raise

    def left_out(folder, names):
        named = set(ignore(folder, names)) if ignore is not None else set()
        return named | {name for name in names if working_file(name)}

    there = os.path.lexists(target)
    try:
        shutil.copytree(source, target, copy_function=copy_one, ignore=left_out)
        if manifest is not None:
            write_manifest(manifest, Path(target))
    except Exception as error:
        if not there:
            shutil.rmtree(target, ignore_errors=True)
        raise FilesNotCopied(name, first[0] if first else error) from error


def copy_file(source, target, name: str) -> None:
    """Copy the file *source* to *target* whole or not at all: under a
    temporary name beside it, then moved into place (``shutil.copyfile``).
    One that cannot finish leaves *target* as it was, keeps nothing it wrote,
    and raises :class:`FilesNotCopied`, naming the dataset *name*, with the
    reason of an ``OSError`` that stopped it."""
    target = Path(target)
    partial = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, partial)
        os.replace(partial, target)
    except Exception as error:
        raise FilesNotCopied(name, error) from error
    finally:
        with contextlib.suppress(OSError):  # gone already where the copy took its place
            partial.unlink(missing_ok=True)


def copy_open_file(handle, folder, part: str, name: str) -> None:
    """What the open file *handle* reads, written into the folder *folder*,
    reached by descriptor (``exec_folders.Folder``), as the new file *part*:
    made anew there and handed to the folder's owner before a byte is
    written (``Folder.create``). One that cannot finish removes what it
    wrote and raises :class:`FilesNotCopied`, naming the dataset *name*, with
    the reason of an ``OSError`` that stopped it."""
    done = False
    try:
        folder.remove(part)
        with os.fdopen(folder.create(part), "wb") as out:
            shutil.copyfileobj(handle, out)
        done = True
    except Exception as error:
        raise FilesNotCopied(name, error) from error
    finally:
        if not done:
            with contextlib.suppress(OSError):  # what stays, the next copy of the file replaces
                folder.remove(part)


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
        open by descriptor (``media_dirs.media_folder``): of the hosted guests'
        account, first that of the guest served now
        (``visitor_copies.media_visitor``)."""
        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.backend.app.projects import visitor_copies
        from utk_curio.sandbox.util.collections import KEPT_MEDIA

        visitor = visitor_copies.media_visitor(self.key)
        if visitor is not None:
            with contextlib.suppress(FileNotFoundError):
                return media_dirs.media_folder(self.key, *media_dirs.derived_names(visitor, kept=name))
        return media_dirs.media_folder(self.key, KEPT_MEDIA, name)

    def collection(self, dataset_id: str) -> Path | None:
        """The folder of the collection *dataset_id* in the account's store;
        None when it holds none, and, in the hosted guests' store, for another
        guest's own, which a guest's rows may name all the same
        (``user_store.UserDatasetRepository.lists_folder``)."""
        from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

        folder = held(self.key, dataset_id)
        return folder if folder is not None and UserDatasetRepository(None).lists_folder(self.key, folder) else None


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
    each collection's files they name, by its id, None for all of them."""

    folders: set[str] = field(default_factory=set)
    files: dict[str, set[str] | None] = field(default_factory=dict)


@dataclass
class _Extended:
    """A collection an account held whose index a copy added rows to: its
    store folder, its index, and a second name of the index it replaced,
    None where none could be made, with that index's *table*."""

    folder: Path
    index: Path
    earlier: Path | None
    table: object


@dataclass
class _Put:
    """What a copy into an account put there, for it to take back when it
    cannot finish (:func:`_take_back`): the runs' folders it put, by name,
    the collections it made, each staged beside the store folder it goes
    to until the copy puts it in place (:func:`_place_staged`), and those
    it added rows to."""

    folders: list = field(default_factory=list)
    staged: list = field(default_factory=list)
    extended: list = field(default_factory=list)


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


def collections_named(folder: Path, *, account) -> list[str]:
    """The ids of the collections the rows of the dataset folder *folder*
    name that the shared catalog does not hold, its rows read for *account*
    (:func:`_needs`): those a copy into another account carries
    (:func:`into_account`), and a dataflow that lists the dataset lists with
    it, so its editors read their files (``mutations.install_dataset``)."""
    needs = _needs(_data_files(folder), account=account)
    return sorted(dataset_id for dataset_id in needs.files if not _shared(dataset_id))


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


def _needs(data_files: Iterable[Path], *, account) -> _Needs:
    """What the rows of *data_files* need: the runs' folders their media
    URLs name, and each collection's files, a derived file by the file it was
    derived from, as ``media_records.named_in_file`` reads them, its read
    made for *account*."""
    from utk_curio.backend.app.datasets.install import media_records

    needs = _Needs()
    for file in data_files:
        named = media_records.named_in_file(file, account=account)
        needs.folders |= named.folders
        for dataset_id, file_ids in named.files.items():
            needs.files.setdefault(dataset_id, set()).update(file_ids)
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
    without a link. An account whose folder the server's start has not
    handed to it yet raises ``exec_folders.NotHandedOver``, for the copy to
    take back what it put and refuse: what that folder holds is never read
    as nothing to bring."""
    from utk_curio.sandbox.isolation import exec_folders

    if into.stat_entry(name) is not None:
        return False
    try:
        folder = source.open_run_folder(name)
    except exec_folders.NotHandedOver:
        raise
    except (FileNotFoundError, exec_folders.LinkRefused):  # nothing to bring
        return False
    with folder:
        if isinstance(source, Companion):
            return into.link_tree_in(folder, name)
        return into.copy_tree_in(folder, name, mode=mode)


def _new_file(path, flags) -> int:
    """``open``'s opener of a file a copy or a publish writes of its own,
    made anew at :data:`_FILE_MODE` whatever the creation mask, following no
    link."""
    fd = os.open(path, flags | getattr(os, "O_NOFOLLOW", 0), _FILE_MODE)
    done = False
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, _FILE_MODE)
        done = True
        return fd
    finally:
        if not done:
            os.close(fd)


def _replaced(path: Path, write, *, create: bool = True) -> None:
    """Write the file *path* as *write* writes into the file it is handed
    open: a new file renamed over it, not a write into it, since a copy's
    file may be a second name of its source's (``datasets/install/copy.py``).
    The file is :data:`_FILE_MODE`, and the folders that hold it, made where
    they are not there, ``0755`` by descriptor (``exec_folders.open_base``),
    whatever the creation mask. Not *create*, the folder that holds it is
    not made again: where it is gone, the write raises
    ``FileNotFoundError``."""
    from utk_curio.sandbox.isolation import exec_folders

    exec_folders.open_base(path.parent, create=create).close()
    partial = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.partial")
    try:
        with open(partial, "xb", opener=_new_file) as handle:
            write(handle)
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


def _write_over(path: Path, table, *, create: bool = True) -> None:
    """Write the Arrow *table* as the parquet file *path*, a new file renamed
    over it (:func:`_replaced`)."""
    import pyarrow.parquet as pq

    _replaced(path, lambda handle: pq.write_table(table, handle), create=create)


def _only(table, wanted) -> object:
    """The rows of the Arrow *table* whose ``file_id`` is in *wanted*."""
    import pyarrow as pa

    return table.filter(pa.array([file_id in wanted for file_id in table["file_id"].to_pylist()]))


def _rows_of(index: Path, wanted: set[str] | None):
    """The rows of the collection index *index* whose files are *wanted*, or
    every row for None; None for an index with no ``file_id``."""
    import pyarrow.parquet as pq

    table = pq.read_table(index)
    if "file_id" not in table.column_names:
        return None
    return table if wanted is None else _only(table, wanted)


def _write_carried_manifest(source: Path, target: Path) -> None:
    """The collection manifest *source*, the manifest.json of a collection's
    folder, written to *target* as a part of its resource
    (``discoverySource.narrowed``), as a narrowed add's is: it lists only the
    files the rows name, so the account's own add of the resource from the
    Discovery Catalog never takes it for the whole resource
    (``user_store.find_by_discovery_resource``). A photo of map tiles is the
    whole one, and is written as it is. It is read as a dataset's
    manifest is, one past ``manifest.MAX_DATASET_MANIFEST_BYTES`` refused
    unparsed (``manifest._read_manifest_json``), and its text is
    ``manifest.manifest_json``'s, which refuses one past that cap, or nested
    deeper than it writes (``manifest.ManifestTooDeep``), before *target*
    is made."""
    from utk_curio.backend.app.datasets.domain.manifest import _read_manifest_json, is_photo_of_tiles, manifest_json

    manifest = _read_manifest_json(source.parent)
    discovered = manifest.get("discoverySource")
    if isinstance(discovered, dict) and not is_photo_of_tiles(manifest.get("collection")):
        manifest["discoverySource"] = {**discovered, "narrowed": True}
    text = manifest_json(manifest)
    with open(target, "x", encoding="utf-8", opener=_new_file) as handle:
        handle.write(text)


def _carry_collection(source: Path, target: Path, wanted: set[str] | None, put: _Put | None = None) -> bool:
    """The collection in the store folder *source*, with only its rows of the
    files *wanted*, or every row for None, put in the store folder *target*:
    copied beside it under a temporary name and renamed when *target* holds
    none, its folders ``0755`` and its files :data:`_FILE_MODE` whatever the
    creation mask, else the rows it lacks added to its index. A photo of map tiles comes
    whole, since its one row names none of its tiles. Its files stay in their
    source, read with the reading account's own access. *put*, when given,
    records a collection made, left under its temporary name for the copy
    to put in place once all of it is done (:func:`_place_staged`), and one
    whose index it added rows to, with a second name of the index it
    replaced (:func:`_take_back`). The index of a collection *target* holds
    is written in its folder as it is: one gone meanwhile is not made
    again (:func:`_write_over`). Whether it changed."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles, load_dataset_manifest
    from utk_curio.sandbox.isolation import exec_folders

    manifest = load_dataset_manifest(source)
    rows = _rows_of(source / manifest.data_file, None if is_photo_of_tiles(manifest.collection) else wanted)
    if rows is None or rows.num_rows == 0:
        return False
    if (target / "manifest.json").is_file():
        index = target / load_dataset_manifest(target).data_file
        held = pq.read_table(index)
        lacking = set(rows["file_id"].to_pylist()) - set(held["file_id"].to_pylist())
        extra = _only(rows, lacking)
        if extra.num_rows == 0:
            return False
        if put is not None:
            put.extended.append(_Extended(target, index, _second_name(index), held))
        _write_over(index, pa.concat_tables([held, extra], promote_options="permissive"), create=False)
        return True
    # The folders that hold it, each made 0755 by descriptor when it is not there.
    exec_folders.open_base(target.parent, create=True).close()
    staging = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.partial")
    staged = False
    try:
        exec_folders.open_base(staging, create=True).close()
        _write_carried_manifest(source / "manifest.json", staging / "manifest.json")
        _write_over(staging / manifest.data_file, rows)
        if put is None:
            os.replace(staging, target)
        else:
            put.staged.append((staging, target))
            staged = True
    finally:
        if not staged and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return True


def _second_name(index: Path) -> Path | None:
    """A second name of the file *index*, beside it, that keeps it while a
    copy replaces it (:func:`_take_back`); None where none can be made."""
    earlier = index.with_name(f".{index.name}.{uuid.uuid4().hex[:8]}.earlier")
    try:
        os.link(index, earlier)
    except OSError:
        return None  # put back from the table read instead
    return earlier


def point_paths_at(data_file: Path, target_key: str, *, account) -> bool:
    """Point each ``path`` value of the parquet file *data_file* that lies in
    a run's own folder (``<media>/kept/<name>/...``) at the same file of that
    folder in the media folder of the account *target_key*, which holds the
    copy's files under the same names: a node of that account reading a row
    opens its own copy (``saved_rows.pointed``). A value whose place leaves
    the run's folder, or holds a name that is not a plain one, is left as it
    was. Whether it changed.

    The file's schema is read here, from a footer of at most
    ``saved_rows.MAX_FOOTER_BYTES`` (``saved_rows.holds_text_paths``): a
    file with no ``path`` column of text is left as it is, its rows not
    read. A file with one, or whose footer is past that cap, is read by the
    read ``carry.paths``, made for *account* as ``reads.read`` makes it,
    which writes the table with its paths pointed; that table is put in
    place of the file as a new file renamed over it (:func:`_replaced`). What the read raises is raised; a folder of
    this process's own it cannot make for the read, and the table the read
    wrote when it cannot be opened now (``reads.made_file_opened_now``), are
    refused as a read that cannot be made now, 503 ``runner-unavailable``."""
    from utk_curio.backend.app import reads
    from utk_curio.sandbox.util import saved_rows

    if data_file.suffix.lower() != ".parquet" or not data_file.is_file():
        return False
    if saved_rows.holds_text_paths(data_file) is False:
        return False
    with reads._made_here("Could not make a folder for this read"):
        folder = reads.inbox_folder()
    try:
        made = folder / saved_rows.PATHS_FILE
        answer = reads.read(
            "carry.paths", [data_file], {"keptFolder": _kept_folder(target_key)}, into=made, account=account,
        )
        if not (isinstance(answer, dict) and answer.get("changed") is True):
            return False
        with reads.made_file_opened_now():
            table = open(made, "rb")
        with table:
            _replaced(data_file, lambda handle: shutil.copyfileobj(table, handle, reads.CHUNK_BYTES))
        return True
    finally:
        shutil.rmtree(folder, onexc=reads.removal_logged)


def _kept_folder(target_key: str) -> str:
    """The folder of the runs' folders in the media folder of the account
    *target_key*, the one ``media_dirs.derived_root`` names each run's own
    in, named with no filesystem call, for the read ``carry.paths`` to point
    a copy's rows at."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    return str(media_dirs.media_work_root(target_key) / KEPT_MEDIA)


def to_hold(source, target_key: str, folders: Iterable[Path]) -> list[Path]:
    """The folders, in the store of the account *target_key*, of the
    collections a copy of the dataset folders *folders* from *source* (an
    :class:`Account` or a :class:`Companion`) would rely on, extend or put
    there (:func:`into_account`): each its rows name that the shared catalog
    does not hold and *source* holds. The copy's caller holds the install
    lock of each while carry copies, with those of its own folders
    (``installer.install_locks``). They are read with no lock held, so they
    can change before the locks are taken: carry reads them again under its
    store's lock (:class:`NotHeld`). The rows are read for the account
    *target_key* (:func:`_needs`). Empty where the rows cannot be read:
    carry says why under the locks."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account

    try:
        files = [file for folder in folders for file in _data_files(Path(folder))]
        needs = _needs(files, account=read_account(target_key))
        return [target for _collection, target, _wanted in _collections(source, target_key, needs)]
    except Exception:  # noqa: BLE001 - carry reads the rows again under the locks, and says why
        return []


def to_hold_from_catalog(entry_name: str, target_key: str, folder: Path) -> list[Path]:
    """:func:`to_hold` for an add of the published dataset *entry_name*
    (:func:`from_catalog`), *folder* its folder in the shared catalog or a
    copy of it, from what publishing kept for it (:func:`companion`): none
    for an entry nothing was kept for."""
    try:
        root = companion(entry_name)
    except ValueError:
        return []  # not a published dataset's name: nothing was kept for it
    if not root.is_dir():
        return []
    return to_hold(Companion(root), target_key, [folder])


def _collections(source, target_key: str, needs: _Needs) -> list[tuple[Path, Path, set[str] | None]]:
    """Each collection the rows that need *needs* name that the shared
    catalog does not hold and *source* holds: its folder in *source*, its
    folder in the store of the account *target_key*, and the files the rows
    name."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    found = []
    for dataset_id, wanted in sorted(needs.files.items()):
        held = None if _shared(dataset_id) else source.collection(dataset_id)
        if held is not None:
            found.append((held, dataset_dir(target_key, held.name), wanted))
    return found


def into_account(
    source, target_key: str, folders: Iterable[Path], *, held: Iterable[Path], name: str | None = None,
    runs: Iterable[str] = (), whole: Iterable[str] = (),
) -> None:
    """Bring into the account *target_key* what the rows of the dataset
    folders *folders*, its copies of the *source*'s (an :class:`Account` or a
    :class:`Companion`), need beyond their tables: the runs' folders they
    name, put into its media folder under the same names, a copy of its own
    of each file from an account, and from a companion a second name of each
    fixed copy and a copy of its own of any other file (:func:`_bring_folder`);
    each collection they name that the shared catalog does not hold, in its
    store under its own id, with only the files they name
    (:func:`_carry_collection`); and each row's ``path`` pointed at its copy
    of the file (:func:`point_paths_at`). With *runs*, the runs' folders the
    record of a kept output names (``kept.folders_of``), those *source* holds
    come too; with *whole*, every row of each collection it names, for an
    account that holds a part of it alone. What the account holds already
    stays. One copy into an account at a time, under its store's lock. A copy
    that cannot finish, for any reason, from the read of the folders' rows on,
    first takes back all it put (:func:`_take_back`), then raises
    :class:`FilesNotCopied`, naming the dataset *name*, by default the first
    folder's (:func:`_name_of`), with the reason of an ``OSError`` that
    stopped it, a full disk among the reasons, or the words of a read of
    the rows that was refused, that ended without a result, or that the
    sandbox could not be asked for, with status 503 where it could not be
    made now or the sandbox could not be asked, and where no room or an
    input or output error stopped it (:func:`_status_of`), or,
    with status 409, the folder of the account it copies from or into not
    being that account's own yet (``exec_folders.NotHandedOver``).

    Its caller holds the install lock of each collection of the store the
    copy relies on, extends or puts (:func:`to_hold`), *held* the folders of
    every install lock it holds (``installer.install_locks``). A copy that
    would touch a collection outside them, the collections the rows name
    having changed since its caller read them, raises :class:`NotHeld`
    before it puts anything, for its caller to try again."""
    folders = [Path(folder) for folder in folders]
    try:
        _bring_in(source, target_key, folders, frozenset(Path(path).resolve() for path in held), name, runs, whole)
    except Exception as error:
        if isinstance(error, NotHeld):
            raise
        if not isinstance(error, OSError):
            logger.warning("What the rows of %s name could not be brought with them", _name_of(folders),
                           exc_info=True)
        raise FilesNotCopied(name or _name_of(folders), error) from error


def bring(
    source_keys: Iterable[str], target_key: str, folders: Iterable[Path], *, name: str, runs: Iterable[str] = (),
) -> None:
    """:func:`into_account` from each of the accounts *source_keys* but the
    target, one after the other, holding the install lock of each of
    *folders* and of each collection it brings (:func:`to_hold`). Where those
    collections changed before the locks were taken (:class:`NotHeld`), they
    are read again and it tries again, ``installer.TRIES`` times in all, then
    refuses in words that say to try again (:class:`TryAgain`)."""
    from utk_curio.backend.app.datasets.install.installer import TRIES, install_locks

    folders = list(folders)
    for source in [Account(key) for key in source_keys if key != target_key]:
        for _attempt in range(TRIES):
            named = dict.fromkeys([*folders, *to_hold(source, target_key, folders)], name)
            try:
                with install_locks(named) as held:
                    into_account(source, target_key, folders, name=name, held=held, runs=runs)
                break
            except NotHeld:
                # Its collections changed before the locks were taken: they
                # are read again, and it tries again.
                continue
        else:
            raise TryAgain(name)


def _runs_held(source, runs: Iterable[str]) -> set[str]:
    """Those of the runs' folders *runs* that *source* holds, reached without
    a link; ``exec_folders.NotHandedOver`` for an account whose folder is not
    its own yet, as :func:`_bring_folder` raises it."""
    from utk_curio.sandbox.isolation import exec_folders

    found = set()
    for name in runs:
        try:
            source.open_run_folder(name).close()
        except exec_folders.NotHandedOver:
            raise
        except (FileNotFoundError, exec_folders.LinkRefused):  # its run derived no file, or another account's did
            continue
        found.add(name)
    return found


def _bring_in(source, target_key: str, folders: list, held: frozenset, name: str | None, runs=(), whole=()) -> None:
    """:func:`into_account`'s copy, which takes back all it put where it
    cannot finish and raises what stopped it. The collections it relies on,
    extends or puts are read once, under its store's lock, before it puts
    anything: where the install lock of one is not among *held*, it raises
    :class:`NotHeld` then, naming the dataset *name*."""
    from utk_curio.backend.app.common.file_locks import exclusive_lock
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    # The rows are the account's copies: read for it.
    account = read_account(target_key)
    data_files = [file for folder in folders for file in _data_files(folder)]
    needs = _needs(data_files, account=account)
    needs.folders |= _runs_held(source, runs)
    needs.files.update(dict.fromkeys(whole))
    if not needs.folders and not needs.files:
        return
    store = user_datasets_dir(target_key)
    store.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(store / _LOCK_NAME, namespace=_LOCK_NAMESPACE, key=target_key):
        collections = _collections(source, target_key, needs)
        if any(target.resolve() not in held for _collection, target, _wanted in collections):
            raise NotHeld(name or _name_of(folders))
        put = _Put()
        try:
            if needs.folders:
                # The folder of its runs' folders, made and handed over as a
                # node finds it (media_dirs.media_folder), reached following no link.
                with media_dirs.media_folder(target_key, KEPT_MEDIA, create=True) as kept:
                    for run_name in sorted(needs.folders):
                        if _bring_folder(source, run_name, kept):
                            put.folders.append(run_name)
            for collection, target, wanted in collections:
                _carry_collection(collection, target, wanted, put)
            for file in data_files:
                point_paths_at(file, target_key, account=account)
            # Last, once nothing else is left to copy: each collection it
            # made goes in place, by a rename, which needs no room.
            _place_staged(target_key, put)
        except Exception:
            _take_back(target_key, put)
            raise
        for extended in put.extended:
            index_repo.safe_upsert_from_dir(target_key, extended.folder)
            if extended.earlier is not None:
                extended.earlier.unlink(missing_ok=True)


def _place_staged(target_key: str, put: _Put) -> None:
    """Put each collection *put* staged (:func:`_carry_collection`) in its
    store folder in the account *target_key*, by a rename, and index it.
    One in place is the store's: it leaves *put*, so no take-back removes
    it. A rename that fails raises, and leaves the rest staged for the
    take-back (:func:`_take_back`)."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    while put.staged:
        staging, target = put.staged[0]
        os.replace(staging, target)
        put.staged.pop(0)
        index_repo.safe_upsert_from_dir(target_key, target)


def _name_of(folders: list) -> str:
    """The name the words of a copy of the dataset folders *folders* give
    it: the first one's own, as its manifest names it, else its folder's."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest

    if not folders:
        return "the dataset"
    try:
        return load_dataset_manifest(folders[0]).name or folders[0].name
    except (ManifestError, OSError, ValueError):
        return folders[0].name


def _take_back(target_key: str, put: _Put) -> None:
    """Take back what a copy into the account *target_key* put and could not
    finish (:func:`into_account`), *put*: each collection it made and did
    not put in place yet, from beside its store folder, where no listing
    finds it; the index of each collection it added rows to, put back as it
    was, the collection kept, in its folder as it is: one gone is not made
    again; and the runs' folders it put in its media folder, by descriptor
    (``exec_folders.Folder.remove``). What cannot be removed stays where
    nothing names it, for the sweep of such folders
    (``kept.sweep_kept_media``)."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    for staging, _target in put.staged:
        shutil.rmtree(staging, ignore_errors=True)
    for extended in put.extended:
        try:
            if extended.earlier is not None:
                os.replace(extended.earlier, extended.index)
                # Still there where the index was not replaced yet: the rename did nothing.
                extended.earlier.unlink(missing_ok=True)
            else:
                _write_over(extended.index, extended.table, create=False)
        except OSError:
            logger.warning("The index of %s could not be put back as it was", extended.folder.name, exc_info=True)
        index_repo.safe_upsert_from_dir(target_key, extended.folder)
    if not put.folders:
        return
    with contextlib.suppress(OSError, ValueError):  # what stays, the sweep of unnamed folders removes
        with media_dirs.media_folder(target_key, KEPT_MEDIA) as kept:
            for run_name in put.folders:
                kept.remove(run_name)


def publish(publisher_key: str | None, entry: Path, *, name: str | None = None) -> None:
    """Keep for the published dataset *entry*, a folder of the shared
    catalog, what its rows need beyond its table, in its companion
    (:func:`companion`): every data file's record of the runs' folders its
    rows name (``media_records.write_record``, its rows read for the account
    *publisher_key*, or for none with no publisher), those folders copied from the
    media folder of the account *publisher_key*, each file a fixed copy, the
    server's own at ``exec_folders.FIXED_MODE``, read by descriptor, and each
    collection the rows name that the shared catalog does not hold, with
    only the files they name. With no publisher, an entry no account's runs
    made, only the records. It replaces what an earlier publish of it
    kept, once all of it is copied, that one set aside until the new one is
    in place (:func:`_put_in_place`): a copy that cannot finish, for any
    reason, leaves the earlier one as it was, keeps nothing of its own, and
    raises :class:`FilesNotCopied`, naming the dataset *name*, by default
    the entry's own (:func:`_name_of`), with the reason of an ``OSError``
    that stopped it, with status 503 for no room or an input or output
    error (:func:`_status_of`), or the words of a read of the rows that was
    refused, with status 503 where it could not be made now, or ended without a
    result, or that the sandbox could not be asked for. The folders it
    makes, the one of every companion among them, are 0755 by descriptor
    whatever the creation mask (``exec_folders.open_base``)."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    staging = None
    # The rows are read for the publisher, and for no account with none.
    account = read_account(publisher_key)
    try:
        target = companion(entry.name)
        staging = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.partial")
        data_files = _data_files(entry)
        for file in data_files:
            media_records.write_record(file, account=account)
        needs = _needs(data_files, account=account) if publisher_key else _Needs()
        source = Account(publisher_key) if publisher_key else None
        if needs.folders:
            with exec_folders.open_base(staging / KEPT_MEDIA, create=True) as kept:
                for run_name in sorted(needs.folders):
                    _bring_folder(source, run_name, kept, mode=exec_folders.FIXED_MODE)
        for dataset_id, wanted in sorted(needs.files.items()):
            held = None if _shared(dataset_id) else source.collection(dataset_id)
            if held is not None:
                _carry_collection(held, staging / COLLECTIONS / held.name, wanted)
        _put_in_place(staging, target)
    except Exception as error:
        if not isinstance(error, OSError):
            logger.warning("What the rows of %s name could not be kept for it", entry.name, exc_info=True)
        raise FilesNotCopied(name or _name_of([entry]), error) from error
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _put_in_place(staging: Path, target: Path) -> None:
    """The companion *staging* put in place of *target*, the earlier one
    moved beside it first and removed once the new one is in place, or put
    back where the new one cannot be; with nothing staged, the earlier one
    is removed."""
    aside = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.earlier")
    had = os.path.lexists(target)
    if had:
        os.replace(target, aside)
    try:
        if staging.exists():
            os.replace(staging, target)
    except OSError:
        if had:
            os.replace(aside, target)
        raise
    if had:
        shutil.rmtree(aside, ignore_errors=True)


def unpublish(entry_name: str) -> None:
    """Remove what publishing kept for the dataset *entry_name*
    (:func:`publish`). Copies already added keep their own."""
    shutil.rmtree(companion(entry_name), ignore_errors=True)


def from_catalog(
    entry_name: str, target_key: str, dest: Path, *, held: Iterable[Path], name: str | None = None,
) -> None:
    """Bring into the account *target_key* what the rows of *dest*, its copy
    of the published dataset *entry_name*, need beyond their table, from
    what publishing kept for it (:func:`publish`), as :func:`into_account`
    brings it, under the install locks its caller holds, *held*
    (:func:`to_hold_from_catalog`), naming the dataset *name* where it
    cannot. An entry whose name no published dataset has holds nothing
    kept."""
    try:
        root = companion(entry_name)
    except ValueError:
        return  # not a published dataset's name: nothing was kept for it
    if root.is_dir():
        into_account(Companion(root), target_key, [dest], held=held, name=name)


@dataclass
class _Fixed:
    """What a start did to the files publishing kept: how many it made fixed
    copies, how many names of accounts' runs' folders it pointed at them,
    how many published datasets name no publisher it reads, and how many
    published datasets, files and folders it left for the next start, a
    folder it could not open or list among them; and which accounts' runs'
    folders it took the temporary names a stopped start left out of
    (:func:`_point_at`)."""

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
    out what is more than ``exec_folders.DEPTH`` folders deep. A folder in it
    the walk cannot open or list, and a file in it whose details the walk
    cannot read, count as left for the next start (``exec_folders.walk``'s
    *unread*). A temporary name a stopped start left goes."""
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
        unread = [0]
        for names, status in exec_folders.walk(run, unread=unread):
            if not names or not stat.S_ISREG(status.st_mode):
                continue  # the folder itself, or one in it
            if _FIXED_PART_RE.match(names[-1]):
                _remove(run, names)
            elif _unfixed(status, publisher, name, names):
                _fix_file(run, names, status, others, fixed)
        fixed.left += unread[0]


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
