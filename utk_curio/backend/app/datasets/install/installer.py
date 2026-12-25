"""Install datasets from the shared catalog into a user's dataset store."""

from __future__ import annotations

import dataclasses
import filecmp
import hashlib
import logging
import os
import re
import shutil
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator

from utk_curio.backend.app.common.file_locks import exclusive_lock, exclusive_lock_if_free
from utk_curio.backend.app.datasets.domain.manifest import (
    DatasetManifest,
    ManifestError,
    load_dataset_manifest,
    manifest_text,
    replace_manifest,
    write_manifest,
)
from utk_curio.backend.app.common.record_clock import utc_now
from utk_curio.backend.app.common.safe_paths import PathTraversalError, validate_component
from utk_curio.backend.app.datasets.domain.constants import NETCDF_SIGNATURES, OWN_PUBLISHER, TIFF_SIGNATURES
from utk_curio.backend.app.datasets.domain.onnx_model import is_onnx_model
from utk_curio.backend.app.datasets.infrastructure import storage
from utk_curio.backend.app.datasets.infrastructure.catalog_utils import title_from_filename
from utk_curio.backend.app.datasets.infrastructure.file_meta import COUNTED_FORMATS, mark_count_owed, meta_path
from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
from utk_curio.backend.extensions import DISK_NOT_WRITTEN_NOW


def _validate_store_filename(safe_filename: str) -> str:
    """Reject an output/store filename that isn't a single safe path segment.

    The data file is written to ``<dataset dir>/data/<safe_filename>``; an
    untrusted node-output ref (e.g. ``../../../../etc/foo``) must never escape
    the user's datasets dir. Maps a traversal attempt to ``InstallerError`` so
    callers surface a clean 4xx / skip the bad output rather than 500.
    """
    try:
        return validate_component(safe_filename, field="output filename")
    except PathTraversalError as exc:
        raise InstallerError(str(exc)) from exc

logger = logging.getLogger(__name__)


class InstallerError(Exception):
    """Raised when a dataset install fails. ``status`` is the HTTP status a
    route answers with: 400, but for an install that says otherwise, such as
    500 for a file it could not read."""

    def __init__(self, message: str = "", status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class InstallResult:
    """What an install put in the store: the dataset's manifest and its
    folder, with *replaced* as each installer sets it. *made*, which only a
    copy from the Data Catalog sets (:func:`install_dataset_from_catalog`
    and :func:`install_from_catalog_under_the_lock`), says the install made
    the folder where the store held none: false where that install found
    the folder holding its data file and left it as it was, or replaced a
    folder that did not hold it."""

    manifest: DatasetManifest
    dest: Path
    replaced: bool
    made: bool = False


def _index(user_key: str, result: InstallResult) -> InstallResult:
    """Mirror a freshly written store dir into the dataset index.

    Wrapped around every installer's return so a new dataset is queryable
    immediately instead of waiting for the next listing's reconcile. Purely an
    accelerator: it never raises (the files are already written and the install
    has succeeded by this point), and ``index.reconcile`` repairs anything that
    fails here.
    """
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    index_repo.safe_upsert_from_dir(user_key, result.dest)
    return result


def update_collection(user_key: str, dataset_root: Path, fields: dict) -> None:
    """Merge *fields* into the ``collection`` block of the collection installed
    at *dataset_root*, in its manifest and in the index entry that mirrors it:
    what a cache of a bucket's files read from them, which its details show.
    A manifest past ``manifest.MAX_DATASET_MANIFEST_BYTES``, or one the
    fields would take past it, is refused in words, :class:`InstallerError`,
    as an install past it is, the held one left as it was."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    try:
        manifest = load_dataset_manifest(dataset_root)
        if manifest.collection is None:
            return
        block = {**manifest.collection, **fields}
        replace_manifest(dataclasses.replace(manifest, collection=block), dataset_root)
    except ManifestError as exc:
        raise InstallerError(f"Failed to update collection manifest: {exc}") from exc
    index_repo.safe_upsert_from_dir(user_key, dataset_root)


def _is_installed(user_key: str, dir_name: str) -> bool:
    return (dataset_dir(user_key, dir_name) / "manifest.json").is_file()


def _left_out_data_file(dir_name: str, manifest: DatasetManifest, src: Path) -> Path | None:
    """The data file of a shipped dataset whose catalog folder *src* lacks it
    because the pip package leaves it out: downloaded from GitHub on the first
    install (``infrastructure/left_out_files.py``). ``None`` when *src* holds
    the file, or lacks one the package does not leave out."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    shipped = src / manifest.data_file
    repo_path = f"datasets/{dir_name}/{manifest.data_file}"
    if shipped.is_file() or not left_out_files.is_left_out(repo_path):
        return None
    try:
        return left_out_files.fetch(repo_path, shipped)
    except left_out_files.LeftOutFileUnavailable as exc:
        raise InstallerError(str(exc)) from exc


def write_whole(target: Path, write: Callable[[Path], object], *, make_folder: bool = True) -> None:
    """Have *write* make the file at *target* under a temporary name in the
    same folder, then move it into place, so a reader that finds *target*
    finds all of it, and a write that fails leaves *target* as it was. With
    *make_folder* False, a folder of *target* that is not there is not made:
    the write fails."""
    if make_folder:
        target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
    try:
        write(partial)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


#: The numbers of the errors that stop a write into the store now: no room
#: left on its disk or within its quota, and an input or output error, the
#: one set the app's last handler reads too (``extensions.DISK_NOT_WRITTEN_NOW``).
#: The Install of an output whose install one stops answers 503, in words
#: that say why (``CatalogMutations.install_dataset``), and the install keeps
#: nothing (``take_back.taken_back_if_it_fails``; :func:`_taken_back_if_it_fails`
#: where it keeps the output the folder holds).
NOT_WRITTEN_NOW = DISK_NOT_WRITTEN_NOW


#: How many times an action that copies a dataset into a store tries, where
#: the collections its rows name change under it each time
#: (``carry.NotHeld``), before it says to try again (``carry.TryAgain``).
TRIES = 3


def install_dataset_from_catalog(
    user_key: str,
    dir_name: str,
    *,
    replace: bool = False,
    then: Callable[[InstallResult, frozenset[Path]], object] | None = None,
) -> InstallResult:
    """Copy ``<repo_root>/datasets/<dirName>/`` into the user's dataset store.

    All of it, from the look at the store's folder on, is done under the
    folder's install lock (:func:`output_install_lock`) and the install lock
    of each collection its rows name that the copy brings into the store
    (``carry.to_hold_from_catalog``), all taken at once
    (:func:`install_locks`): two installs of one dataset into one store at
    once take turns at the folder, and the second finds the first's whole
    copy. Where those collections changed before the locks were taken
    (``carry.NotHeld``), it lets go and tries again, :data:`TRIES` times in
    all, then refuses in words that say to try again, status 409
    (``carry.TryAgain``). A lock that cannot be taken, its file finding no
    room for one, refuses the install in carry's words, with carry's status,
    503 for no room or an input or output error, before anything of the
    folder is looked at. A copy that cannot finish refuses it the same way,
    once the folder it made is taken back. A caller that holds the locks calls
    :func:`install_from_catalog_under_the_lock`.

    *then*, when given, is called with the copy's :class:`InstallResult`
    and the folders of the locks held (:func:`install_locks`) while the
    locks are still held, as an add counts its copy's rows under that hold
    (``CatalogMutations._copy_from_catalog``, :func:`install_lock_held`):
    where it raises, the folder this install made goes, with its index row,
    before the locks are let go (:func:`_then_or_taken_back`), and what it
    raised is raised."""
    src, manifest = _catalog_entry(dir_name)
    dest = dataset_dir(user_key, dir_name)
    from utk_curio.backend.app.datasets.install import carry

    name = manifest.name or dir_name
    for _attempt in range(TRIES):
        named = {**dict.fromkeys(carry.to_hold_from_catalog(dir_name, user_key, src), name), dest: name}
        with ExitStack() as locks:
            try:
                held = locks.enter_context(install_locks(named))
            except carry.FilesNotCopied as error:
                raise InstallerError(str(error), error.status) from error
            try:
                result = _install_from_catalog(user_key, dir_name, src, manifest, dest, replace, held=held)
            except carry.NotHeld:
                # Its collections changed before the locks were taken: they
                # are read again, and the install tries again.
                continue
            if then is not None:
                _then_or_taken_back(user_key, result, then, held)
            return result
    refused = carry.TryAgain(name)
    raise InstallerError(str(refused), refused.status) from refused


def _then_or_taken_back(
    user_key: str, result: InstallResult, then: Callable[[InstallResult, frozenset[Path]], object],
    held: frozenset[Path],
) -> None:
    """*then* called with *result*, the copy of a caller that holds the
    install lock of its folder, and *held*, the folders of the locks it
    holds (:func:`install_dataset_from_catalog`): where it raises, the
    folder the copy made (``InstallResult.made``) goes, with its index row
    (``copy.forget_placed``), and what it raised is raised. A folder the
    copy found whole, or replaced, stays."""
    from utk_curio.backend.app.datasets.install import copy as dataset_copy

    try:
        then(result, held)
    except Exception:
        if result.made:
            dataset_copy.forget_placed(user_key, [result.dest])
        raise


def install_from_catalog_under_the_lock(
    user_key: str, dir_name: str, *, held: frozenset[Path], replace: bool = False,
) -> InstallResult:
    """:func:`install_dataset_from_catalog` for a caller that holds the
    install locks of the store's folder and of the collections the copy
    brings into the store (``carry.to_hold_from_catalog``), *held* their
    folders (:func:`install_locks`), which are not taken again: an
    unpublish, which looks at the publisher's folder and sets it aside under
    those locks before it copies the entry
    (``CatalogMutations._keep_the_publishers_copy``), and a layer group's
    add, which holds the locks of all its layers' folders until each is
    copied (``CatalogMutations._members_copied``). Where the collections
    changed before the caller took the locks, it takes back what it made and
    raises ``carry.NotHeld``, for the caller to try again."""
    src, manifest = _catalog_entry(dir_name)
    return _install_from_catalog(
        user_key, dir_name, src, manifest, dataset_dir(user_key, dir_name), replace, held=held,
    )


@contextmanager
def install_locks(named: dict[Path, str]) -> Iterator[frozenset[Path]]:
    """Hold the install lock of each store folder of *named*, each with the
    name of its dataset (:func:`output_install_lock`), one lock per folder
    however it is named, by its resolved path, since the lock is not
    reentrant, taken in their order by that path and let go together: two
    actions that each hold several take them in one order, so neither holds
    a lock the other waits for while it waits for one the other holds. Gives
    the resolved folders it holds, which carry checks the collections it
    touches against (``carry.into_account``'s *held*). A lock that cannot be
    taken, its file finding no room for one, lets go of those taken and
    refuses in carry's words, naming its dataset, with carry's status, 503
    for no room or an input or output error (``carry.FilesNotCopied``)."""
    from utk_curio.backend.app.datasets.install import carry

    folders: dict[Path, tuple[Path, str]] = {}
    for folder, name in named.items():
        folders.setdefault(Path(folder).resolve(), (Path(folder), name))
    with ExitStack() as held:
        for resolved in sorted(folders):
            folder, name = folders[resolved]
            try:
                held.enter_context(output_install_lock(folder))
            except OSError as error:
                logger.warning("The install lock of %s could not be taken", folder.name, exc_info=True)
                raise carry.FilesNotCopied(name, error) from error
        yield frozenset(folders)


@contextmanager
def install_lock_held(dest: Path, held: frozenset[Path]) -> Iterator[None]:
    """The install lock of the store's folder *dest*, which the caller
    holds, *held* the folders of the locks it holds (:func:`install_locks`),
    for a write beside a file of the folder made under that hold, as an
    add's count of its copy (``CatalogMutations._copy_from_catalog``). The
    lock is not reentrant, so it is not taken again: where *held* does not
    name the folder, ``RuntimeError`` is raised and nothing is written."""
    if Path(dest).resolve() not in held:
        raise RuntimeError(f"the install lock of {Path(dest).name} is not held")
    yield


def _catalog_entry(dir_name: str) -> tuple[Path, DatasetManifest]:
    """The Data Catalog's folder of *dir_name* and its manifest."""
    # The Data Catalog's folder, asked for at each call: a test that moves it
    # moves this read too.
    src = storage.catalog_root() / dir_name
    if not src.is_dir():
        raise InstallerError(f"catalog has no dataset {dir_name}")

    try:
        manifest = load_dataset_manifest(src)
    except ManifestError as exc:
        raise InstallerError(str(exc)) from exc
    return src, manifest


def _install_from_catalog(
    user_key: str, dir_name: str, src: Path, manifest: DatasetManifest, dest: Path, replace: bool, *,
    held: frozenset[Path],
) -> InstallResult:
    """The Data Catalog's folder *src* copied into the store's folder *dest*
    unless *dest* holds its data file already, by a caller that holds the
    install locks of *dest* and of the collections the copy brings into the
    store, *held* their folders (:func:`install_locks`). Where those
    collections changed before the caller took the locks, the folder it made
    goes, and ``carry.NotHeld`` is raised again."""
    if dest.exists():
        # Check whether the existing install is complete (data file is present).
        # A previous failed copy can leave a partial directory behind, so we
        # treat any incomplete destination the same as a missing one.
        data_file = dest / manifest.data_file
        install_is_complete = data_file.is_file()
        if install_is_complete and not replace:
            return _index(
                user_key, InstallResult(manifest=manifest, dest=dest, replaced=False)
            )

    # Before the destination is touched, so a failed download leaves it as it was.
    fetched = _left_out_data_file(dir_name, manifest, src)

    # Its folder, the file the pip package leaves out once fetched, and what
    # its rows need beyond the table, which publishing kept for it: the files
    # its nodes derived and the collections they came from (``carry``). An
    # add that cannot copy them keeps none of it, and says why.
    from utk_curio.backend.app.datasets.install import carry

    name = manifest.name or dir_name
    replaced = False
    if dest.exists():
        # Either replace was requested or the previous install was incomplete:
        # remove the stale or partial directory and start fresh. One that
        # cannot be removed refuses the install, in carry's words.
        try:
            shutil.rmtree(dest)
        except OSError as error:
            refused = carry.FilesNotCopied(name, error)
            raise InstallerError(str(refused), refused.status) from error
        replaced = True

    # The lock is held since before the look at the folder, so a folder at
    # *dest* after a failed copy is this install's alone, and only then goes.
    made_here = not os.path.lexists(dest)
    try:
        carry.copy_folder(src, dest, name)
        if fetched is not None:
            carry.copy_file(fetched, dest / manifest.data_file, name)
        carry.from_catalog(dir_name, user_key, dest, name=name, held=held)
    except Exception as error:
        if made_here:
            shutil.rmtree(dest, ignore_errors=True)
        if isinstance(error, carry.NotHeld):
            raise
        if isinstance(error, carry.FilesNotCopied):
            raise InstallerError(str(error), error.status) from error
        logger.warning("The files of %s could not be copied", dir_name, exc_info=True)
        raise InstallerError(carry.files_not_copied(name), 500) from error

    return _index(
        user_key,
        InstallResult(manifest=load_dataset_manifest(dest), dest=dest, replaced=replaced, made=not replaced),
    )


def resolve_installed_data_path(user_key: str, manifest: DatasetManifest) -> Path:
    root = dataset_dir(user_key, manifest.dir_name)
    data_path = (root / manifest.data_file).resolve()
    if not data_path.is_file():
        raise InstallerError(f"installed dataset is missing data file {manifest.data_file!r}")
    return data_path


def _sanitize_node_id_segment(node_id: str) -> str:
    """Convert an arbitrary node ID to a valid single-segment string for a dataset dir name.

    Rules (matching ``DATASET_DIR_RE`` segment constraints):
    - Lowercase, replace any non-``[a-z0-9-]`` character with ``-``.
    - Collapse consecutive hyphens and strip leading/trailing hyphens.
    - Truncate to 62 characters (leaving room for mandatory leading letter).
    - Prefix with ``n`` if the result does not start with a letter.
    """
    import re as _re
    seg = _re.sub(r"[^a-z0-9-]", "-", node_id.lower())
    seg = _re.sub(r"-+", "-", seg).strip("-")[:62]
    if not seg or not seg[0].isalpha():
        seg = ("n" + seg)[:63]
    return seg or "node"


# Public alias for use outside this module (e.g. service.py).
sanitize_node_id_segment = _sanitize_node_id_segment


def computed_dataset_id(node_id: str, dataflow_id: str | None = None) -> str:
    """Build the stable computed-dataset id for a node output.

    Namespaced by the producing dataflow so the same node id reused in two
    dataflows yields two *distinct* account-level datasets
    (``computed.<dataflowSeg>.<nodeSeg>``). When *dataflow_id* is absent the
    un-namespaced ``computed.<nodeSeg>`` form is returned — that form is for
    DISPLAY/LOOKUP ONLY (transient live rows, legacy-dir matching); the
    persistence installers refuse it so no new legacy dir is ever minted.
    """
    node_seg = _sanitize_node_id_segment(node_id)
    if dataflow_id:
        return f"computed.{_sanitize_node_id_segment(dataflow_id)}.{node_seg}"
    return f"computed.{node_seg}"


def node_segment_from_computed_id(source: str | None) -> str | None:
    """Return the sanitized *node* segment of a computed id or dir name.

    The node segment is always the last dotted segment, so this tolerates both
    the namespaced (``computed.<df>.<node>``) and legacy (``computed.<node>``)
    forms and an optional ``@<major>`` suffix. Returns ``None`` for non-computed
    inputs.
    """
    import re as _re
    if not source or not source.startswith("computed."):
        return None
    seg = _re.sub(r"@\d+$", "", source[len("computed.") :])
    if not seg:
        return None
    return seg.split(".")[-1] or None


def display_folder_name(source: str | None) -> str | None:
    """Node-scoped display form of a computed id or dir name.

    Computed datasets are stored dataflow-namespaced
    (``computed.<dataflowId>.<nodeId>[@N]``) so the same node id in two dataflows
    stays distinct on disk, but the dataflow segment is an opaque project id that
    must never surface in a title/subtitle. This drops it, keeping
    ``computed.<nodeId>[@N]`` — the readable folder the catalog showed before
    namespacing. Legacy (un-namespaced) and non-computed inputs are returned
    unchanged.
    """
    import re as _re
    if not source or not source.startswith("computed."):
        return source
    m = _re.match(r"^computed\.(.+?)(@\d+)?$", source)
    if not m:
        return source
    segments = m.group(1).split(".")
    if len(segments) < 2:
        return source  # legacy ``computed.<node>``
    return f"computed.{segments[-1]}{m.group(2) or ''}"


def dataflow_segment_from_computed_id(source: str | None) -> str | None:
    """Return the sanitized *dataflow* segment of a namespaced computed id, or
    ``None`` for the legacy (un-namespaced) form or a non-computed input.

    Namespaced ids are ``computed.<dataflowSeg>.<nodeSeg>`` (two dotted segments
    after the prefix); the legacy ``computed.<nodeSeg>`` has one.
    """
    import re as _re
    if not source or not source.startswith("computed."):
        return None
    seg = _re.sub(r"@\d+$", "", source[len("computed.") :])
    parts = seg.split(".")
    if len(parts) >= 2:
        return parts[0] or None
    return None


def _link_or_copy(src: Path, dest: Path) -> None:
    """Materialize *dest* from *src* cheaply.

    Hard-links when ``src`` and ``dest`` share a filesystem — avoiding a
    full-file byte copy on the synchronous install path. Computed outputs are
    write-once, so a shared inode is safe and actually keeps the dataset alive
    if the shared-data source is later garbage-collected. Falls back to a copy
    across filesystems or when linking is unsupported (e.g. some Windows setups).
    """
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


def copy_decode_sidecar(source: Path, dest: Path, *, copy=shutil.copy2) -> None:
    """Put *source*'s parquet decode sidecar, if it has one, beside *dest*.

    ``<file>.decode.json`` (written beside a saved frame from its artifact's
    row, :func:`install_computed_file_for_node`, or by
    ``parsers.save_dataset_parquet``) names the JSON-encoded object columns of
    a parquet file, so a copy of the file without it loads its list and dict
    columns as JSON strings. Every path that copies a dataset's data file to a
    new place copies it with this. Distinct from file_meta's ``.meta.json``
    counts sidecar.
    """
    from utk_curio.sandbox.util.codec import PARQUET_DECODE_SIDECAR_SUFFIX

    sidecar = source.with_name(source.name + PARQUET_DECODE_SIDECAR_SUFFIX)
    if sidecar.is_file():
        copy(sidecar, dest.with_name(dest.name + PARQUET_DECODE_SIDECAR_SUFFIX))


_INSTALL_LOCK_NAMESPACE = "computed-output-install"


@contextmanager
def output_install_lock(dest: Path) -> Iterator[None]:
    """One install at a time into the computed dataset folder *dest*.

    Each install removes what the output before it left
    (:func:`drop_other_files`), so two at once could remove each other's
    files. A play installs without the project's spec lock, so this is the
    lock two installs of one node share. Its file sits beside the folder,
    where the store's listings skip it.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(_install_lock_file(dest), namespace=_INSTALL_LOCK_NAMESPACE, key=str(dest)):
        yield


@contextmanager
def output_install_lock_if_free(dest: Path) -> Iterator[bool]:
    """:func:`output_install_lock`'s hold of the folder *dest*, taken only
    where no other hold has it now (``file_locks.exclusive_lock_if_free``):
    yields True while it holds it, False where another hold has it. It never
    waits, so a listing of the store that keeps a count in a folder's
    manifest under it (``file_meta.keep_counts``) waits for no action on the
    folder. A store whose folder is gone raises ``OSError``: its lock file
    is not made."""
    with exclusive_lock_if_free(_install_lock_file(dest), namespace=_INSTALL_LOCK_NAMESPACE, key=str(dest)) as held:
        yield held


def _install_lock_file(dest: Path) -> Path:
    """The file of the install lock of the store's folder *dest*, beside it,
    where the store's listings skip it."""
    return dest.parent / f".{dest.name}.install.lock"


@contextmanager
def _own_folders_install_lock(dest: Path) -> Iterator[None]:
    """:func:`output_install_lock`'s hold of the folder *dest* an import
    makes, whose name is its own: no other install is made into a folder of
    that name. Where the import is refused and its folder is gone, the
    lock's file goes too once the hold is let go, so a refused import leaves
    the store as it was. Every other install keeps its lock's file: another
    install of the same folder may be waiting on it."""
    try:
        with output_install_lock(dest):
            yield
    except Exception:
        if not os.path.lexists(dest):
            lock_file = _install_lock_file(dest)
            try:
                lock_file.unlink(missing_ok=True)
            except OSError as exc:
                # Held open elsewhere, as Windows keeps a waiter's: it stays,
                # empty, where the store's listings skip it.
                logger.debug("Could not remove %s, a refused import's install lock: %s", lock_file, exc)
        raise


def drop_other_files(dest: Path, keep: Iterable[Path]) -> None:
    """Remove every file in the dataset folder *dest* but its manifest and
    *keep*, then the folders that leaves empty: what the output it held
    before left, once its manifest names the new one. A file that cannot be
    removed stays, with a warning; the output the manifest names is whole
    either way."""
    root = dest.resolve()
    if not root.is_dir():
        return
    kept = {Path(path).resolve() for path in (dest / "manifest.json", *keep)}
    # Deepest first, so a folder is emptied before it is looked at.
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        try:
            if path.is_dir() and not path.is_symlink():
                if not any(path.iterdir()):
                    path.rmdir()
            elif path not in kept:
                path.unlink()
        except OSError as exc:
            logger.warning("Could not remove %s, left by an earlier output: %s", path, exc)


# A sandbox artifact id, and the dataset file a node run writes beside it: the
# millisecond it was made and a random part. Neither is ever written again, so
# a data file named after one holds one output for good.
_ONE_OUTPUT_NAME = re.compile(r"^\d{13}_[0-9a-f]{8}(?:[._]|$)")


def _names_one_output(name: str | None) -> bool:
    """Whether *name* is an artifact id or a node run's dataset file name."""
    return bool(name and _ONE_OUTPUT_NAME.match(name))


def _dated_now() -> str:
    """Now on the record clock, to the millisecond: how a computed dataset is dated.

    To the millisecond, because a Run All writes several outputs in one second
    and the catalog's "Recent activity" lists them in the order they were made.
    """
    return utc_now().isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _held_manifest(dest: Path) -> DatasetManifest | None:
    """The manifest a dataset folder holds before it is written again, if any."""
    if not dest.is_dir():
        return None
    try:
        return load_dataset_manifest(dest)
    except (ManifestError, OSError, ValueError):
        return None


def _same_file(a: Path, b: Path) -> bool:
    """Whether *a* and *b* hold the same bytes: one file under two names (a
    hard link), or two files with equal contents."""
    try:
        return os.path.samefile(a, b) or filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _decode_sidecar_path(data_path: Path) -> Path:
    from utk_curio.sandbox.util.codec import PARQUET_DECODE_SIDECAR_SUFFIX

    return data_path.with_name(data_path.name + PARQUET_DECODE_SIDECAR_SUFFIX)


def decode_sidecar_beside(data_path: Path) -> str | None:
    """The text of *data_path*'s parquet decode sidecar
    (:func:`copy_decode_sidecar`), or None when it has none."""
    sidecar = _decode_sidecar_path(data_path)
    try:
        return sidecar.read_text(encoding="utf-8") if sidecar.is_file() else None
    except OSError:
        return None


def write_decode_sidecar(data_path: Path, text: str | None) -> None:
    """Make *text* *data_path*'s parquet decode sidecar, or, when *text* is
    None, remove the one it has."""
    sidecar = _decode_sidecar_path(data_path)
    if text is None:
        sidecar.unlink(missing_ok=True)
    else:
        write_whole(sidecar, lambda partial: partial.write_text(text, encoding="utf-8"))


@contextmanager
def _taken_back_if_it_fails(dest: Path, data_path: Path) -> Iterator[None]:
    """A block of an install that puts the data file *data_path* in the
    dataset folder *dest* with the files it writes beside it, its decode
    sidecar, its record of the runs' folders its rows name and its counts
    sidecar, then names it in the folder's manifest, all under the folder's
    install lock (:func:`output_install_lock`). Where the block fails, a
    write that no room or an input or output error stops among the reasons,
    the install keeps nothing: the folder goes where the install made it;
    otherwise each of those files the folder did not hold before goes, and
    the folder of *data_path* where the install made it, so the folder holds
    what it held, and what it raised is raised. A file the folder held
    before under the same name, which the install wrote over, stays as it
    is now. A file that cannot be removed stays, with a warning: no
    manifest names it, so no listing lists or counts it, and the next
    install removes it (:func:`drop_other_files`)."""
    from utk_curio.backend.app.datasets.install.media_records import record_path

    made = [folder for folder in (dest, data_path.parent) if not os.path.lexists(folder)]
    written = [data_path, _decode_sidecar_path(data_path), record_path(data_path), meta_path(data_path)]
    held = {path for path in written if os.path.lexists(path)}

    def stays(_function, path, error) -> None:
        logger.warning("Could not take back %s, which an install that failed wrote: %s", path, error)

    try:
        yield
    except Exception:
        if dest in made:
            if os.path.lexists(dest):
                shutil.rmtree(dest, onexc=stays)
        else:
            for path in [*(path for path in written if path not in held), *made]:
                if not os.path.lexists(path):
                    continue
                try:
                    if path in made:
                        path.rmdir()
                    else:
                        path.unlink()
                except OSError as exc:
                    stays(None, path, exc)
        raise


def _holds_data(
    dest: Path, data_file: str, *, source_path: Path | None, file_bytes: bytes | None,
    decode_sidecar: str | None = None,
) -> bool:
    """Whether the dataset folder *dest* already holds this data file, byte for
    byte, with *decode_sidecar* as its parquet decode sidecar, or none."""
    data_path = dest / data_file
    if decode_sidecar_beside(data_path) != decode_sidecar:
        return False
    if source_path is not None:
        return _same_file(source_path, data_path)
    if file_bytes is not None:
        try:
            return data_path.read_bytes() == file_bytes
        except OSError:
            return False
    return False


def _refuse_a_large_manifest(manifest: DatasetManifest, what: str) -> None:
    """Refuse in words, :class:`InstallerError`, an install whose *manifest*
    would take more than ``manifest.MAX_DATASET_MANIFEST_BYTES``, which its
    read refuses (``manifest.manifest_json``). A node output's install asks
    it before it writes the output's files or its manifest, so a folder that
    held an output keeps it. *what* names the dataset in the words."""
    try:
        manifest_text(manifest)
    except ManifestError as exc:
        raise InstallerError(f"Failed to create {what} manifest: {exc}") from exc


def _owes_a_count(manifest: DatasetManifest) -> bool:
    """Whether the install an Install of a node's output makes keeps that the
    count of the file *manifest* names is owed (*owe_count*): the read
    ``dataset.count`` counts its format (``file_meta.COUNTED_FORMATS``), and
    *manifest* holds no count."""
    return manifest.format in COUNTED_FORMATS and manifest.row_count is None and manifest.feature_count is None


def keep_installed_output(
    user_key: str, dest: Path, manifest: DatasetManifest, *, owe_count: bool = False,
) -> InstallResult:
    """Keep the output a dataset folder already holds, under *manifest*.

    A save sends the output of every node the canvas keeps, and a run records
    the output its play has just installed, so most installs find their output
    already there. Installing it again would remove the folder first, and a
    reader that does not take the project's spec lock would find no output
    (#941). The folder stays; its manifest is replaced only when it changed,
    a renamed node for one. A manifest that would take more than
    ``manifest.MAX_DATASET_MANIFEST_BYTES`` is refused in words,
    :class:`InstallerError`, the held one left as it was.

    The manifest is written under the folder's install lock
    (:func:`output_install_lock`), after reading the folder again: a play
    that installed a newer output since the caller looked keeps it, and this
    manifest is not written over it, naming files that install removed.
    With *owe_count*, as an Install asks (:func:`install_computed_file_for_node`),
    that the count of the output it keeps is owed is kept beside its file
    first, under the same lock (:func:`_owes_a_count`,
    ``file_meta.mark_count_owed``), or the install fails and the folder is
    left as it was: a manifest that cannot be written then takes that back
    (:func:`_taken_back_if_it_fails`).
    """
    with output_install_lock(dest):
        held = _held_manifest(dest)
        if held is not None and held.data_file == manifest.data_file:
            with _taken_back_if_it_fails(dest, dest / manifest.data_file):
                if owe_count and _owes_a_count(manifest):
                    mark_count_owed(dest / manifest.data_file, strict=True)
                try:
                    held_text = (dest / "manifest.json").read_text(encoding="utf-8")
                except OSError:
                    held_text = None
                try:
                    # A manifest past what its read takes is refused unwritten
                    # (``manifest.manifest_json``), the held one left as it was.
                    if held_text != manifest_text(manifest):
                        replace_manifest(manifest, dest)
                except ManifestError as exc:
                    raise InstallerError(f"Failed to update computed dataset manifest: {exc}") from exc
    return _index(
        user_key, InstallResult(manifest=load_dataset_manifest(dest), dest=dest, replaced=False),
    )


def _holds_whole_output(dest: Path, held: DatasetManifest) -> bool:
    """Whether the dataset folder *dest* holds the whole output *held* names:
    its data file, and for a bundle every part its ``bundle.json`` lists. A
    folder whose ``bundle.json`` takes more than 16 MiB holds none: that
    file is not parsed (``catalog_helpers.read_bundle_json``), and the
    caller installs the output again."""
    from utk_curio.sandbox.util.catalog_helpers import listed_bundle_parts, read_bundle_json

    data = dest / held.data_file
    if not data.is_file():
        return False
    if data.name != "bundle.json":
        return True
    try:
        named = read_bundle_json(data).get("parts")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(named, list) and bool(named) and len(listed_bundle_parts(data)) == len(named)


def keep_recorded_output(
    user_key: str,
    *,
    node_id: str,
    dataflow_id: str,
    title: str | None = None,
    node_type: str | None = None,
    dataflow_name: str | None = None,
    upstream_inputs: list[dict] | None = None,
) -> InstallResult | None:
    """Keep the output a node's computed dataset holds, under the title and
    lineage a save gives it now.

    A save sends the output of every node the canvas keeps. One its dataflow
    already records for the node, under the same name, is the output this
    dataset holds: every reader reads it here, in place, and nothing copies
    it back where it was made, so the save needs no source to find it again.
    Only a changed title or lineage is written, as
    :func:`keep_installed_output` writes it. None when the folder holds no
    whole output; the caller installs it then.
    """
    dest = dataset_dir(user_key, f"{computed_dataset_id(node_id, dataflow_id)}@1")
    held = _held_manifest(dest)
    if held is None or not _holds_whole_output(dest, held):
        return None
    return keep_installed_output(user_key, dest, dataclasses.replace(
        held,
        name=title or held.name,
        producer_node_type=node_type,
        producer_dataflow_name=dataflow_name,
        upstream_inputs=list(upstream_inputs) if upstream_inputs else None,
    ))


def _computed_dates(held: DatasetManifest | None, *, same_output: bool) -> tuple[str, str]:
    """``(created_at, updated_at)`` for a computed dataset being written.

    Writing again the output the dataset already holds keeps its dates. A save
    sends the output of every node the dataflow keeps, and a run records the
    output its play has just installed, so one output is written many times;
    dating every write put an output computed earlier ahead of one computed
    since. A new output is dated now.
    """
    if same_output and held is not None and held.updated_at:
        return held.created_at or held.updated_at, held.updated_at
    now = _dated_now()
    return now, now


def install_computed_file_for_node(
    user_key: str,
    file_bytes: bytes | None,
    safe_filename: str,
    fmt: str,
    *,
    node_id: str,
    dataflow_id: str | None = None,
    node_type: str | None = None,
    dataflow_name: str | None = None,
    upstream_inputs: list[dict] | None = None,
    title: str | None = None,
    source_path: Path | None = None,
    decode_sidecar: str | None = None,
    owe_count: bool = False,
) -> InstallResult:
    """Save a node-computed output into the user's dataset store keyed by *node_id*.

    Uses ``computed.<sanitized_dataflow_id>.<sanitized_node_id>@1`` (namespaced by
    the producing dataflow so the same node id in two dataflows stays distinct)
    so re-executing the same node always replaces the same dataset folder,
    keeping a stable dataset identity across multiple executions. A new
    output takes the place of the one the folder holds, so the latest
    execution's file is always reflected; it goes in beside the old one,
    which goes only once the manifest names the new one, and an install that
    fails before then takes back what it wrote that the folder did not hold,
    a data file of the old one's name among it, written under a name of its
    own until then (``take_back.taken_back_if_it_fails``). The output the
    folder already holds, the same data file byte
    for byte, is not written again (:func:`keep_installed_output`), and
    writing it again keeps the dataset's dates (:func:`_computed_dates`).

    The producer/upstream arguments are persisted as lineage on the manifest so
    the account-level dataset stays connected to its workflow, source node, and
    upstream inputs without depending on a project reference.

    Provide *source_path* to materialize the data file by hard-linking the
    on-disk artifact (no full-file copy / no read into memory); *file_bytes* is
    used otherwise. Exactly one must be supplied. A saved frame is the store's
    own file, linked: the store keeps its decode in the artifact's row, so
    *decode_sidecar* is the text the data file's ``.decode.json`` holds. Left
    out, it is the one beside *source_path*, if that file has one. The runs'
    folders the output's rows name are recorded beside the data file as its
    ``.media.json`` (``media_records``), so their files stay while it does.

    A *dataflow_id* is required: persisting without one would mint the legacy
    un-namespaced ``computed.<node>`` id, which permanently duplicates the
    namespaced dataset the dataflow save writes moments later (issue #166).

    With *owe_count*, as the Install of a node's output asks
    (``CatalogMutations.install_dataset``), the install keeps beside the
    output's file that its count is owed (``file_meta.mark_count_owed``)
    where the read ``dataset.count`` counts its format (:func:`_owes_a_count`),
    under the folder's install lock and before the manifest names the file,
    or fails, the manifest naming what it named. The Install then counts
    the file and keeps the count in its place (``file_meta.count_and_keep``),
    and where it cannot, the store's listing counts the file later. A play's
    install keeps none, and its output is not counted.

    An install that fails, a write that no room or an input or output error
    stops among the reasons, keeps nothing: what it wrote that the folder
    did not hold goes, the mark that its count is owed among it, and what it
    replaced is put back (``take_back.taken_back_if_it_fails``), and the
    Install answers 503 in words where a write stopped so
    (:data:`NOT_WRITTEN_NOW`). Over an output of the same file name, whose
    counts the folder holds, the mark is written over them, and it stays
    when the install fails: the store's listing then counts that output's
    file again.
    """
    if not dataflow_id:
        raise InstallerError(
            "Computed dataset install requires a dataflow id; "
            "refusing to mint a legacy un-namespaced dataset dir."
        )
    if decode_sidecar is None and source_path is not None:
        decode_sidecar = decode_sidecar_beside(source_path)
    dataset_id = computed_dataset_id(node_id, dataflow_id)
    dir_name = f"{dataset_id}@1"

    dest = dataset_dir(user_key, dir_name)
    held = _held_manifest(dest)
    safe_filename = _validate_store_filename(safe_filename)
    data_file = f"data/{safe_filename}"
    holds_data = (
        held is not None
        and held.data_file == data_file
        and _holds_data(
            dest, data_file, source_path=source_path, file_bytes=file_bytes,
            decode_sidecar=decode_sidecar,
        )
    )
    created_at, updated_at = _computed_dates(
        held,
        same_output=(
            held is not None
            and held.data_file == data_file
            and _names_one_output(safe_filename)
        ),
    )
    display_title = title or title_from_filename(safe_filename)
    manifest_obj = DatasetManifest(
        id=dataset_id,
        name=display_title,
        version="1.0.0",
        format=fmt,
        description=f"{fmt.upper()} dataset computed by a dataflow node.",
        publisher=OWN_PUBLISHER,
        license="",
        tags=[fmt, "computed"],
        data_file=data_file,
        major=1,
        source_label="Computed",
        created_at=created_at,
        updated_at=updated_at,
        row_count=None,
        feature_count=None,
        schema=None,
        producer_node_id=node_id,
        producer_node_type=node_type,
        producer_dataflow_id=dataflow_id,
        producer_dataflow_name=dataflow_name,
        upstream_inputs=list(upstream_inputs) if upstream_inputs else None,
    )
    if holds_data:
        return keep_installed_output(user_key, dest, manifest_obj, owe_count=owe_count)
    if source_path is None and file_bytes is None:
        raise InstallerError("install_computed_file_for_node requires file_bytes or source_path")
    _refuse_a_large_manifest(manifest_obj, "computed dataset")

    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.datasets.install.take_back import taken_back_if_it_fails
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside

    # A new output goes in beside the one the folder holds, the manifest then
    # names it, and only then do the old output's files go. A reader, which
    # takes no lock, finds the whole old output or the whole new one but
    # while files of the old output's names move into place, one at a time,
    # and an install that fails before the manifest names the new one takes
    # back what it wrote that the folder did not hold (``take_back``,
    # test_an_install_refused_as_its_rows_cannot_be_read_takes_back_what_it_wrote).
    # A data file of the old output's name is written under a name of its
    # own, with its sidecar, and moved over the old one's once the manifest
    # names the new output (``take_back.Written.beside``,
    # test_an_install_that_fails_at_each_step_keeps_the_old_output_of_its_name_as_it_was),
    # and its record goes into place last, so no look opens anything of an
    # install that fails as it writes or moves its files
    # (``take_back.Written.held_back``,
    # test_a_look_while_an_install_is_under_way_opens_nothing_of_it).
    with output_install_lock(dest):
        data_path = dest / data_file
        with taken_back_if_it_fails(dest) as written:
            target = written.beside(data_path, _decode_sidecar_path)
            if source_path is not None:
                write_whole(target, lambda partial: _link_or_copy(source_path, partial))
            else:
                write_whole(target, lambda partial: partial.write_bytes(file_bytes))
            written.note(_decode_sidecar_path(target))
            write_decode_sidecar(target, decode_sidecar)
            # Read with its decode sidecar, which names its columns of JSON,
            # for the account whose runs wrote the output.
            record = written.held_back(media_records.record_path(data_path))
            written.open_once_done(
                data_path, media_records.write_record(target, account=read_account(user_key), at=record),
            )
            if owe_count and _owes_a_count(manifest_obj):
                # Kept beside the data file's name before the manifest names
                # it; one the folder did not hold is taken back with what the
                # install wrote when it fails.
                written.note(meta_path(data_path))
                mark_count_owed(data_path, strict=True)

            replace_manifest(manifest_obj, dest)
        try:
            manifest = load_dataset_manifest(dest)
        except ManifestError as exc:
            shutil.rmtree(dest, ignore_errors=True)
            raise InstallerError(f"Failed to create computed dataset manifest: {exc}") from exc
        drop_other_files(dest, [data_path, *files_read_beside(data_path)])

    return _index(user_key, InstallResult(manifest=manifest, dest=dest, replaced=True))


def install_computed_file(
    user_key: str,
    file_bytes: bytes,
    safe_filename: str,
    fmt: str,
    *,
    title: str | None = None,
    node_id: str | None = None,
    replace: bool = False,
    decode_sidecar: str | None = None,
    owe_count: bool = False,
) -> InstallResult:
    """Save a node-computed output file into the user's dataset store.

    Similar to :func:`install_imported_file` but uses the ``computed.x{hash}@1``
    naming convention so computed datasets are visually distinct from user-uploaded
    imports.  The *node_id* is stored in the manifest tags for provenance.

    As a node's install (:func:`install_computed_file_for_node`), it writes
    *decode_sidecar*, the text of the data file's ``.decode.json``, beside
    it, and records the runs' folders its rows name, read with that sidecar
    (``media_records``), a record held back until every other file is in
    place and the runs' folders it names opened once the install has
    succeeded (``take_back.taken_back_if_it_fails``): rows that cannot be
    read now refuse the install, 503, and an install that fails keeps
    nothing: the folder it made goes
    (``test_an_output_that_names_no_node_is_installed_with_its_record``).
    The same rows added again with another decode sidecar go in over the
    output the folder holds, in place, as a node's new output does: each old
    file stays until its new one moves in, so a reader finds the dataset at
    every step, and an add that fails puts each one back
    (``test_an_output_that_names_no_node_added_again_with_another_decode_sidecar_is_there_at_every_step``,
    ``test_an_output_that_names_no_node_added_again_with_another_decode_sidecar_that_fails_keeps_the_old_one_whole``).
    The folder is looked at and written under its install lock
    (:func:`output_install_lock`), as a node's output's is, so two adds of
    the same rows do not interleave, and no action that takes the lock, a
    delete of the dataset among them, comes between. With *owe_count*, as
    the Install of an output asks, it keeps that the count of the file the
    folder holds is owed, under that lock, as a node's output's install
    does. A name that is not one safe segment and a manifest past its cap
    are refused before the lock is taken, whatever the folder holds, so a
    refused install makes no lock's file in the store.

    .. deprecated::
        Prefer :func:`install_computed_file_for_node` which keys the dataset
        folder on *node_id* so re-execution replaces the same folder.
    """
    hash_hex = hashlib.sha256(file_bytes).hexdigest()[:8]
    dataset_id = f"computed.x{hash_hex}"
    dir_name = f"{dataset_id}@1"

    dest = dataset_dir(user_key, dir_name)

    # Its name and its manifest are refused before the folder's install lock
    # is taken, whatever the store holds, as a node's output's install
    # refuses them before it takes that lock: a refused install leaves the
    # store as it was, with no lock's file made in it.
    safe_filename = _validate_store_filename(safe_filename)
    data_path = dest / "data" / safe_filename
    now = _dated_now()
    display_title = title or title_from_filename(safe_filename)
    manifest_obj = DatasetManifest(
        id=dataset_id,
        name=display_title,
        version="1.0.0",
        format=fmt,
        description=f"{fmt.upper()} dataset computed by a dataflow node.",
        publisher=OWN_PUBLISHER,
        license="",
        tags=[fmt, "computed"],
        data_file=f"data/{safe_filename}",
        major=1,
        source_label="Computed",
        created_at=now,
        updated_at=now,
        row_count=None,
        feature_count=None,
        schema=None,
    )
    _refuse_a_large_manifest(manifest_obj, "computed dataset")

    with output_install_lock(dest):
        # Fast path: already fully installed and no replacement requested.
        held = None
        if dest.exists() and not replace:
            try:
                manifest = load_dataset_manifest(dest)
                if (dest / manifest.data_file).is_file():
                    held = manifest
            except ManifestError:
                logger.debug(
                    "Corrupt or incomplete prior install at %s; reinstalling",
                    dest,
                    exc_info=True,
                )
            if held is None:
                # Corrupt or incomplete prior install, which holds no output a
                # reader finds: remove it and reinstall below.
                shutil.rmtree(dest, ignore_errors=True)
        if held is not None and (
            decode_sidecar is None or decode_sidecar_beside(dest / held.data_file) == decode_sidecar
        ):
            if owe_count and _owes_a_count(held):
                mark_count_owed(dest / held.data_file, strict=True)
            result = InstallResult(manifest=held, dest=dest, replaced=False)
        else:
            from utk_curio.backend.app.datasets.install import media_records
            from utk_curio.backend.app.datasets.install.take_back import taken_back_if_it_fails
            from utk_curio.backend.app.discovery.application.exec_collections import read_account
            from utk_curio.sandbox.util.catalog_helpers import files_read_beside

            # An add that brings another decode sidecar installs the output
            # again, with the record of the runs' folders its rows name read
            # with that sidecar
            # (test_an_output_that_names_no_node_added_again_with_another_decode_sidecar_goes_in_with_it),
            # beside the one the folder holds, as a node's new output goes in
            # (install_computed_file_for_node): a file of a name the folder
            # holds is written under a name of its own and moved over the old
            # one once the manifest, replaced whole, names the new output, and
            # an add that fails puts back each old file it moved over.
            with taken_back_if_it_fails(dest) as written:
                target = written.beside(data_path, _decode_sidecar_path)
                write_whole(target, lambda partial: partial.write_bytes(file_bytes))
                written.note(_decode_sidecar_path(target))
                write_decode_sidecar(target, decode_sidecar)
                # Read with its decode sidecar, which names its columns of JSON,
                # for the account whose runs wrote the output.
                record = written.held_back(media_records.record_path(data_path))
                written.open_once_done(
                    data_path, media_records.write_record(target, account=read_account(user_key), at=record),
                )
                if owe_count and _owes_a_count(manifest_obj):
                    # Kept beside the data file's name before the manifest
                    # names it, as a node's output's install keeps it.
                    written.note(meta_path(data_path))
                    mark_count_owed(data_path, strict=True)
                replace_manifest(manifest_obj, dest)

            try:
                manifest = load_dataset_manifest(dest)
            except ManifestError as exc:
                shutil.rmtree(dest, ignore_errors=True)
                raise InstallerError(f"Failed to create computed dataset manifest: {exc}") from exc
            # What the output the folder held left under other names goes once
            # the manifest names the new one.
            drop_other_files(dest, [data_path, *files_read_beside(data_path)])
            result = InstallResult(manifest=manifest, dest=dest, replaced=True)

    return _index(user_key, result)


def install_imported_file(
    user_key: str,
    file_bytes: bytes,
    safe_filename: str,
    fmt: str,
    *,
    title: str | None = None,
    replace: bool = False,
    group_id: str | None = None,
    layer_name: str | None = None,
    source_updated_at: str | None = None,
    source_encoding: str | None = None,
    discovery_source: dict | None = None,
    visitor: str | None = None,
) -> InstallResult:
    """Save an uploaded file into the user's dataset store with a generated manifest.

    Every import mints a **fresh, unique** dataset folder (``imported.x<uuid>``),
    so re-uploading a byte-identical file is always treated as a new, independent
    dataset — content is never used to reuse a previous import's directory.
    ``group_id`` / ``layer_name`` link multi-part imports (e.g. the layers of one
    OSM PBF); ``source_updated_at`` records the original file's last-modified
    date, distinct from the record's ``created_at`` / ``updated_at``. A hosted
    guest's import is named after the guest, *visitor*
    (``imported.<visitor>.x<uuid>``, ``projects/visitor_copies.visitor_of``).
    """
    return _install_imported(
        user_key,
        lambda data_path: data_path.write_bytes(file_bytes),
        safe_filename,
        fmt,
        title=title,
        group_id=group_id,
        layer_name=layer_name,
        source_updated_at=source_updated_at,
        source_encoding=source_encoding,
        discovery_source=discovery_source,
        visitor=visitor,
    )


def install_imported_path(
    user_key: str,
    source_path: Path,
    safe_filename: str,
    fmt: str,
    *,
    title: str | None = None,
    group_id: str | None = None,
    layer_name: str | None = None,
    source_updated_at: str | None = None,
    source_encoding: str | None = None,
    discovery_source: dict | None = None,
    description: str | None = None,
    collection: dict | None = None,
    tags: Iterable[str] | None = None,
    visitor: str | None = None,
) -> InstallResult:
    """Move a file already on disk into a fresh dataset folder.

    The path-taking sibling of :func:`install_imported_file`: the bytes are
    never read into memory, so a large file costs a rename rather than its own
    size in RAM. *source_path* is consumed. It is moved with ``os.replace``
    when it sits on the same filesystem as the store, which every staging
    directory under ``.curio/users/<key>/`` does, and copied then removed
    otherwise. *tags* are the dataset's, its format and ``imported`` when none
    are given. *visitor* names a hosted guest's, as there.
    """
    source_path = Path(source_path)
    if not source_path.is_file():
        raise InstallerError(f"nothing to install at {source_path}")

    def _place(data_path: Path) -> None:
        try:
            os.replace(source_path, data_path)
        except OSError:
            shutil.copyfile(source_path, data_path)
            source_path.unlink(missing_ok=True)

    return _install_imported(
        user_key,
        _place,
        safe_filename,
        fmt,
        title=title,
        group_id=group_id,
        layer_name=layer_name,
        source_updated_at=source_updated_at,
        source_encoding=source_encoding,
        discovery_source=discovery_source,
        description=description,
        collection=collection,
        tags=tags,
        visitor=visitor,
    )


def _check_content(data_path: Path, fmt: str, safe_filename: str) -> None:
    """Refuse an import whose bytes are not the format it is stored as.

    An upload's format comes from its name, and a download's from its URL and
    headers, so a ``geotiff`` is checked for a TIFF's first bytes and a
    ``netcdf`` for a NetCDF file's. The loader opens a GeoTIFF with rasterio,
    which reads whatever format the bytes are. An ``onnx`` model has no such
    bytes, so its protobuf fields are read instead (``domain/onnx_model.py``).
    """
    if fmt not in ("geotiff", "netcdf", "onnx"):
        return
    with open(data_path, "rb") as fh:
        if fmt == "geotiff":
            matches = fh.read(4) in TIFF_SIGNATURES
            what = "a TIFF file, so it cannot be imported as a GeoTIFF"
        elif fmt == "netcdf":
            matches = fh.read(8).startswith(NETCDF_SIGNATURES)
            what = "a NetCDF file, so it cannot be imported as NetCDF"
        else:
            matches = is_onnx_model(fh, data_path.stat().st_size)
            what = "an ONNX model, so it cannot be imported as ONNX"
    if not matches:
        raise InstallerError(f"{safe_filename} is not {what}.")


def _install_imported(
    user_key: str,
    place_data,
    safe_filename: str,
    fmt: str,
    *,
    title: str | None = None,
    group_id: str | None = None,
    layer_name: str | None = None,
    source_updated_at: str | None = None,
    source_encoding: str | None = None,
    discovery_source: dict | None = None,
    description: str | None = None,
    collection: dict | None = None,
    tags: Iterable[str] | None = None,
    visitor: str | None = None,
) -> InstallResult:
    """Mint ``imported.x<uuid>@1``, or a hosted guest's ``imported.<visitor>.x<uuid>@1``,
    let *place_data* put the file, write the manifest.

    The folder is made, written and indexed under its install lock
    (:func:`output_install_lock`), as every other install's is, so no action
    that takes the lock comes between: a start's drop of the hosted guests'
    uploads that finds the folder as it is made waits, then removes it whole
    (``user_store.drop_uploads``). A refused import takes its folder away,
    and the lock's file with it (:func:`_own_folders_install_lock`): the
    store holds what it held before."""
    # A per-import unique token — never the file content — guarantees each import
    # is a distinct dataset. The dir-name regex requires each dot-segment to
    # start with [a-z]; the 'x' prefix keeps the (hex) uuid segment letter-first.
    unique = uuid.uuid4().hex[:12]
    dataset_id = f"imported.{visitor}.x{unique}" if visitor else f"imported.x{unique}"
    dir_name = f"{dataset_id}@1"

    dest = dataset_dir(user_key, dir_name)

    # Validate at the write boundary even though every caller pre-sanitizes
    # (secure_filename) — keep the "validate at every write boundary" invariant.
    safe_filename = _validate_store_filename(safe_filename)

    with _own_folders_install_lock(dest):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "data").mkdir(exist_ok=True)
        data_path = dest / "data" / safe_filename
        try:
            place_data(data_path)
            _check_content(data_path, fmt, safe_filename)
        except Exception:
            shutil.rmtree(dest, ignore_errors=True)
            raise

        now = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
        display_title = title or title_from_filename(safe_filename)
        manifest_obj = DatasetManifest(
            id=dataset_id,
            name=display_title,
            version="1.0.0",
            format=fmt,
            description=description or f"{fmt.upper()} dataset imported by the user.",
            publisher=OWN_PUBLISHER,
            license="",
            tags=[fmt, "imported"] if tags is None else list(tags),
            data_file=f"data/{safe_filename}",
            major=1,
            source_label="Imported",
            created_at=now,
            updated_at=now,
            source_updated_at=source_updated_at,
            row_count=None,
            feature_count=None,
            schema=None,
            group_id=group_id,
            layer_name=layer_name,
            source_encoding=source_encoding,
            discovery_source=discovery_source,
            collection=collection,
        )
        try:
            # A manifest past what its read takes is refused unwritten
            # (``manifest.manifest_json``), and answered as its read's refusal is.
            write_manifest(manifest_obj, dest)
            manifest = load_dataset_manifest(dest)
        except ManifestError as exc:
            shutil.rmtree(dest, ignore_errors=True)
            raise InstallerError(f"Failed to create imported dataset manifest: {exc}") from exc

        # A fresh unique dir is always created, never a reuse of a prior import.
        return _index(user_key, InstallResult(manifest=manifest, dest=dest, replaced=False))
