"""Catalog import, install, publish, and uninstall."""

from __future__ import annotations

import contextlib
import logging
import shutil
import zlib
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable

from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from utk_curio.backend.app.collaboration import owner_calls
from utk_curio.backend.app.datasets.domain.catalog_item import autark_layer_type, item_from_manifest, loader_snippet
from utk_curio.backend.app.datasets.application import owner_operations
from utk_curio.backend.app.datasets.application.paths import PathResolver
from utk_curio.backend.app.datasets.infrastructure.catalog_utils import (
    catalog_id_from_title,
    iso_from_timestamp,
    looks_like_generated_filename,
)
from utk_curio.backend.app.datasets.domain.constants import (
    GPKG_GROUP_ID_PREFIX,
    GPKG_SUFFIXES,
    IMPORT_REFUSED_SUFFIXES,
    JUNK_SOURCE_LABELS,
    OSM_PBF_SUFFIXES,
    SUPPORTED_SUFFIXES,
    TEXT_FORMATS,
    ZIPPED_SHAPEFILE_SUFFIXES,
    account_folder_origin,
    is_layer_group_id,
)
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError, ListedNotDated, RemovedNotDated
from utk_curio.backend.app.datasets.infrastructure.data_size import data_size_bytes
from utk_curio.backend.app.datasets.infrastructure.file_meta import (
    JsonTooLarge,
    NotCountedNow,
    count_and_keep,
    count_file,
    counted,
    file_identity,
    json_zlib_bytes,
    keep_counts,
    patch_manifest_file,
    write_file_meta,
)
from utk_curio.backend.app.datasets.infrastructure.text_encoding import TextDecodeError, to_utf8
from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
from utk_curio.backend.app.datasets.infrastructure.storage import DATASET_ID_RE

logger = logging.getLogger(__name__)


#: What a client may say about where a file it fetched itself came from: a Discovery
#: Catalog resource, or the link it was downloaded from.
_CLIENT_DISCOVERY_KEYS = ("sourceId", "sourceName", "resourceId", "resourceUrl")

#: What an editor is told who would publish a dataset of the dataflow's owner,
#: one the dataflow lists and the editor reads.
OWNERS_DATASET_PUBLISH_REFUSAL = "Only the dataflow's owner can publish this dataset."

#: What a delete answers, with 503, when what Curio made from the dataset's
#: files could not be removed (``media_dirs.forget_media``): nothing of the
#: dataset was deleted, and what of those files stays is for a later delete
#: to remove once they can go, what went already taken as removed.
MEDIA_NOT_REMOVED = (
    "This dataset cannot be deleted: the files Curio made from it could not be removed, "
    "and nothing of it was deleted."
)


def _bundle_files(bundle: Path) -> list[tuple[Path, Path]]:
    """The files the bundle at the real path *bundle* is published as, each
    with its place in the published entry: its ``data/bundle.json``, each
    part it lists that is in its folder's ``data/``, at its place there, and
    the files read beside each (``files_read_beside``): the files an install
    of it keeps. A file that is not its folder's ``data/bundle.json`` is not
    published as a bundle."""
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside, listed_bundle_parts

    if bundle.name != "bundle.json" or bundle.parent.name != "data":
        raise DatasetCatalogError("A bundle is published from its folder's data/bundle.json.", 400)
    folder = bundle.parent.parent
    files = [(bundle, Path("data", bundle.name))]
    files += [(beside, Path("data", beside.name)) for beside in files_read_beside(bundle)]
    for listed in listed_bundle_parts(bundle):
        part = listed[1]
        place = part.relative_to(folder) if part.is_relative_to(folder) else None
        if place is None or place.parts[0] != "data":
            continue
        files.append((part, place))
        files += [(beside, place.parent / beside.name) for beside in files_read_beside(part)]
    return files


def _data_to_publish(
    path_value: str, local_path: Path, bundle_files: list[tuple[Path, Path]] | None,
) -> tuple[str, bytes | None]:
    """The name the data of the dataset whose path is *path_value*, read at
    *local_path*, has in its published entry, and, for a dict or list output
    kept compressed, the JSON it holds, read up to the limit; None for any
    other. A bundle's files are *bundle_files* (:func:`_bundle_files`)."""
    # The published file keeps the name the dataset's path gives it. A
    # bundle's is its bundle.json, and a dict or list output, which is
    # kept compressed as ``<id>.json.zlib``, is published as the JSON it
    # holds, ``<id>.json``, as its install writes it
    # (``bundle.install_node_output``).
    file_name = Path(str(path_value)).name
    compressed = bundle_files is None and local_path.name.endswith(".json.zlib")
    if bundle_files is not None:
        file_name = local_path.name
    elif compressed:
        file_name = file_name.removesuffix(".zlib")
    # A dict or list output's JSON is read before the entry is emptied,
    # so one that cannot be read leaves the last publish whole: one that
    # holds too much, or whose compressed data is cut short or is not
    # zlib's, is refused in words.
    if not compressed:
        return file_name, None
    try:
        return file_name, json_zlib_bytes(local_path)
    except JsonTooLarge as exc:
        raise DatasetCatalogError(
            f"This output holds more than {exc.limit} of JSON, more than a publish copies.", 400,
        ) from exc
    except zlib.error as exc:
        raise DatasetCatalogError(f"Could not decompress this output to publish it: {exc}", 500) from exc


def _counted_for(path: Path, fmt: str, name: str, *, account) -> tuple[int | None, int | None]:
    """The counts of the dataset file *path* of the format *fmt*, for a
    publish or an add of the dataset *name* (``file_meta.counted``, made for
    *account*). A count whose read could not be made now
    (``file_meta.NotCountedNow``) refuses the action with 503, in the read's
    words, as the same action's read of its rows' media is refused where it
    cannot be made now (``carry.FilesNotCopied``). The publish counts before
    it writes anything; the add counts its copy under the install locks it
    holds, and its copy is taken back."""
    from utk_curio.backend.app.datasets.install import carry

    try:
        return counted(path, fmt, account=account)
    except NotCountedNow as unmade:
        refused = carry.FilesNotCopied(name, unmade.__cause__)
        refused.status = 503
        raise refused from unmade


#: What an add whose dataflow's list could not be written now says it kept
#: (:func:`_written_now`).
_KEPT_UNLISTED = "It is in your store but not yet listed in this dataflow."
#: What an add of a layer group's layers whose dataflow's list could not be
#: written now says it kept (``CatalogMutations._install_layer_group``).
_KEPT_LAYERS_UNLISTED = "Its layers are in your store but not yet listed in this dataflow."


@contextlib.contextmanager
def _written_now(title: str, *, kept: str | None = None):
    """A block of an add that writes into the account's store or into the
    dataflow's list of its datasets: a write that no room or an input or
    output error stops (``installer.NOT_WRITTEN_NOW``), or a read or a write
    of Curio's database that SQLite refuses for them, as the read of the
    dataflow's row before its list is written, refuses the add with 503, in
    words that say *title* could not be added now, and why, by the error's
    number or in SQLite's words (``extensions.not_written_now``), as a
    read's write that cannot be made now is refused, then *kept*, where
    given: what the add keeps. The install of an output keeps nothing
    (``take_back.taken_back_if_it_fails``, and
    ``installer._taken_back_if_it_fails`` where the folder holds the output
    already); the write of the dataflow's list keeps the dataset in the
    store (:data:`_KEPT_UNLISTED`), or a layer group's layers
    (:data:`_KEPT_LAYERS_UNLISTED`). The dataflow's row, written after its
    list, is :func:`_row_written_now`'s
    (``projects.services.RowNotWrittenNow``), and any other error is raised
    as it is."""
    from utk_curio.backend.app.projects.services import RowNotWrittenNow
    from utk_curio.backend.extensions import not_written_now

    try:
        yield
    except Exception as exc:
        reason = None if isinstance(exc, RowNotWrittenNow) else not_written_now(exc)
        if reason is None:
            raise
        words = f"{title} could not be added now: {reason}."
        raise DatasetCatalogError(f"{words} {kept}" if kept else words, 503) from exc


@contextlib.contextmanager
def _row_written_now(listed: str):
    """An add's write of the dataflow's list of its datasets, after which
    the dataflow's row takes its updated date: where SQLite refuses the
    row's write for no room or an input or output error, the list written
    (``projects.services.RowNotWrittenNow``), the add answers 503 in words
    that say *listed*, that the dataflow's updated date could not be written
    now, and SQLite's reason (``ListedNotDated``: the dataset is added). Any
    other error is raised as it is."""
    from utk_curio.backend.app.projects.services import RowNotWrittenNow
    from utk_curio.backend.extensions import database_not_written_now

    try:
        yield
    except RowNotWrittenNow as exc:
        reason = database_not_written_now(exc)
        raise ListedNotDated(f"{listed}, but the dataflow's updated date could not be written now: {reason}.") from exc


def _refs_not_written_now(error: BaseException) -> str | None:
    """Why a write of a dataflow's refs that a publish, an unpublish or a
    delete asked its owner for could not be made now, a full disk among the
    reasons (``owner_operations.REFS_NOT_WRITTEN_NOW``); None for any other
    failure."""
    if isinstance(error, DatasetCatalogError) and error.status == owner_operations.REFS_NOT_WRITTEN_NOW:
        return str(error)
    return None


def _publish_data(
    dest: Path, file_name: str, local_path: Path, bundle_files: list[tuple[Path, Path]] | None,
    held_json: bytes | None, *, live: bool,
) -> str:
    """Write a dataset's data, read at *local_path*, into the published
    entry *dest*, whose ``data/`` holds nothing yet (:func:`_set_aside`), as
    *file_name* (:func:`_data_to_publish`). A bundle's files are
    *bundle_files* (:func:`_bundle_files`); a dict or list output kept
    compressed is the JSON it holds, *held_json*; any other file is copied
    with its decode sidecar, a live output's (*live*) the one its row keeps.
    Returns the data file's place in *dest*."""
    (dest / "data").mkdir(parents=True, exist_ok=True)
    if bundle_files is not None:
        for source, place in bundle_files:
            (dest / place).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest / place)
    elif held_json is not None:
        (dest / "data" / file_name).write_bytes(held_json)
    else:
        from utk_curio.backend.app.datasets.install.bundle import output_decode_sidecar
        from utk_curio.backend.app.datasets.install.installer import copy_decode_sidecar, write_decode_sidecar

        shutil.copy2(local_path, dest / "data" / file_name)
        # A parquet's list and dict columns are JSON text in the file; the
        # sidecar beside it names them, so every install of the published
        # copy decodes them (#700). A live output's is the one its row in
        # the store keeps, as its Install writes it.
        if live:
            write_decode_sidecar(dest / "data" / file_name, output_decode_sidecar(local_path))
        else:
            copy_decode_sidecar(local_path, dest / "data" / file_name)
    return f"data/{file_name}"


def remote_provenance(raw: object, file_bytes: bytes) -> dict[str, Any] | None:
    """The ``discoverySource`` block for a file a person downloaded themselves, or
    None when the client stated no remote origin.

    The client states where the file came from; the server records when it
    arrived and what its bytes are, and marks it ``manual`` so it reads apart
    from a file the Discovery Catalog fetched. A link must be http(s): it is rendered
    as a link on the dataset's page.
    """
    import hashlib
    import time

    if not isinstance(raw, dict):
        return None
    block = {
        key: str(raw[key]).strip()[:512]
        for key in _CLIENT_DISCOVERY_KEYS
        if isinstance(raw.get(key), str) and raw[key].strip()
    }
    if not block.get("resourceUrl", "").startswith(("https://", "http://")):
        block.pop("resourceUrl", None)
    if not (block.get("resourceUrl") or (block.get("sourceId") and block.get("resourceId"))):
        return None
    return {
        **block,
        "manual": True,
        "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "contentSha256": hashlib.sha256(file_bytes).hexdigest(),
    }


def _as_imported(discovery_source: dict[str, Any] | None, left_out: list[str]) -> dict[str, Any] | None:
    """The ``discoverySource`` an import of a file of layers records on each
    layer it imports: *discovery_source*, or, for an import that left out
    the layers *left_out*, which could not be read, the same without the
    file's ``contentSha256`` and a storage source's ``fingerprint``, and
    with how many it left out, ``layersLeftOut``. The account does not hold
    the whole file, so a later import of it, or an add of it from its
    source, reads it again (``user_store.find_by_discovery_resource``)."""
    if not discovery_source or not left_out:
        return discovery_source
    kept = {key: value for key, value in discovery_source.items() if key not in ("contentSha256", "fingerprint")}
    return {**kept, "layersLeftOut": len(left_out)}


def _left_out_note(left_out: list[str]) -> str:
    """The words an import that left out the layers *left_out*, which could
    not be read, says of them, named as the refusal of a file with none to
    import names them (``imports.left_out_named``)."""
    from utk_curio.sandbox.reads.imports import left_out_named

    return f"{left_out_named(left_out)} could not be read and {'was' if len(left_out) == 1 else 'were'} left out"


def _left_out_said(item: dict[str, Any], left_out: list[str]) -> dict[str, Any]:
    """*item*, the answer of an import of a file of layers, with, when it
    left layers out, their names, ``layersLeftOut``, and a ``note`` that
    names them (:func:`_left_out_note`), which a Discovery job shows."""
    if left_out:
        item["layersLeftOut"] = list(left_out)
        item["note"] = _left_out_note(left_out)
    return item


def _store_folders_of(user_key: str, dataset_id: str) -> list[Path]:
    """The folders the store *user_key* holds of the dataset *dataset_id*, one
    per version, as a delete of it removes them."""
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets

    return [dataset_root for dataset_root in list_user_datasets(user_key)
            if dataset_root.name.split("@")[0] == dataset_id or dataset_root.name == dataset_id]


def _computed_producers(user_key: str, dataset_id: str) -> list[tuple[str, str]]:
    """``(dataflow id, node id)`` of each node whose saved output the account's
    dataset *dataset_id* holds, as its manifests record them."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest

    found: list[tuple[str, str]] = []
    for dataset_root in _store_folders_of(user_key, dataset_id):
        try:
            manifest = load_dataset_manifest(dataset_root)
        except (ManifestError, OSError, ValueError):
            continue
        if manifest.producer_dataflow_id and manifest.producer_node_id:
            found.append((manifest.producer_dataflow_id, manifest.producer_node_id))
    return found


def _ref_folder(ref: dict[str, Any]) -> str | None:
    """The folder a dataflow's ref names: its ``dirName`` when that is text.
    A ref an editor's tab wrote whose folder is no text names none, as a
    legacy ref does."""
    folder = ref.get("dirName")
    return folder if isinstance(folder, str) and folder else None


def stamping_published(dataset_id: str, catalog_id: str, dir_name: str, publish_is_computed: bool,
                       prior_producer_node_id) -> Any:
    """What publishing *dataset_id* as *catalog_id*, kept in *dir_name*,
    writes into a dataflow's refs: a transform the section writer runs
    (``mutate_refs``), which stamps each matching ref published and returns
    ``None`` when no ref matched, so nothing is written."""

    def _stamp_published(refs: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        changed = False
        for ref in refs:
            ref_id = ref.get("datasetId") or ref.get("id")
            # Match by id, or (computed) any ref for the same producer node so
            # project refs keyed as ``computed.<node>`` update when publish is
            # invoked with the hub / remapped catalog id from the Data Catalog page.
            matches_producer = bool(
                publish_is_computed
                and prior_producer_node_id
                and ref.get("producerNodeId") == prior_producer_node_id,
            )
            if ref_id in (dataset_id, catalog_id) or matches_producer:
                ref["datasetId"] = catalog_id
                ref["dirName"] = dir_name
                # Computed datasets keep origin="computed" always; track publish
                # state with a separate publishedToHub flag so the frontend can
                # show the correct Published badge without changing the origin.
                if ref.get("origin") == "computed" or ref.get("producerNodeId"):
                    ref["publishedToHub"] = True
                    # Ensure origin is "computed" (not "hub") for computed datasets
                    ref.setdefault("origin", "computed")
                else:
                    ref["publishedToHub"] = True
                    # Keep provenance: published copies in the user store stay imported.
                    if ref.get("origin") == "source_node":
                        pass
                    else:
                        ref["origin"] = "imported"
                changed = True
        return refs if changed else None

    return _stamp_published


def clearing_published(dataset_id: str) -> Any:
    """What unpublishing *dataset_id* writes into a dataflow's refs: a
    transform the section writer runs (``mutate_refs``), which clears each
    matching ref's published flag and returns ``None`` when no ref matched."""

    def _clear_published(refs: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        changed = False
        for ref in refs:
            ref_id = ref.get("datasetId") or ref.get("id")
            # ``dirName`` can be a present-but-null legacy field, or no text
            # at all in a ref an editor's tab wrote: read only as text
            # (:func:`_ref_folder`), so one bad ref doesn't abort the whole
            # spec reconciliation.
            if ref_id == dataset_id or (_ref_folder(ref) or "").split("@")[0] == dataset_id:
                # Computed datasets keep origin="computed"; only clear the publishedToHub flag.
                # Non-computed datasets revert to "imported".
                if ref.get("origin") == "computed" or ref.get("producerNodeId"):
                    ref["publishedToHub"] = False
                    ref.setdefault("origin", "computed")
                else:
                    ref["origin"] = "imported"
                    ref["publishedToHub"] = False
                # Keep dirName: it now points to the user's store copy.
                changed = True
        return refs if changed else None

    return _clear_published


class CatalogMutations:
    """Write-side catalog operations: import, publish, install, uninstall.

    Injected by :class:`DatasetCatalogService` with the installed-datasets
    repository, the shared :class:`PathResolver`, and an ``owner`` reference to
    the facade so cross-cutting reads (``get_dataset``,
    ``resolve_dataset_producer``) resolve through the same public methods callers
    (and tests) may override.
    """

    def __init__(
        self,
        *,
        user: Any | None,
        installed: InstalledDatasetRepository,
        paths: PathResolver,
        owner: Any,
    ):
        self.user = user
        self.installed = installed
        self._paths = paths
        self._owner = owner

    def import_dataset(
        self,
        file: FileStorage,
        *,
        dataflow_id: str | None = None,
        title: str | None = None,
        source_updated_at: str | None = None,
        discovery_source: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Register an uploaded file. ``discovery_source`` is where a file the person
        downloaded themselves came from (``remote_provenance``): with it, a file
        the account already holds, by its resource or by its bytes, is not
        registered twice."""
        filename = secure_filename(file.filename or "")
        if not filename:
            raise DatasetCatalogError("No file selected")
        suffix = Path(filename).suffix.lower()
        if suffix in IMPORT_REFUSED_SUFFIXES:
            raise DatasetCatalogError(
                f"A shapefile cannot be read from {filename} alone. Zip {filename} with its "
                ".dbf and .shx (and its .prj, when there is one) and import the .zip."
            )
        file_bytes = file.read()
        provenance = remote_provenance(discovery_source, file_bytes)
        if provenance is not None:
            held = self._held_remote_copy(provenance)
            if held is not None:
                return {**held, "alreadyPresent": True}

        # OSM PBF is multi-layer, so each non-empty layer (points / lines /
        # multipolygons / …) is registered as its own standalone GeoParquet
        # dataset. The route returns the first; the rest surface via the
        # account-level catalog listing on the next reload.
        if suffix in OSM_PBF_SUFFIXES:
            return self._import_osm_pbf_layers(
                file_bytes, filename, title=title, source_updated_at=source_updated_at,
                discovery_source=provenance,
            )

        # A GeoPackage is multi-layer for the same reason a PBF is, so it takes
        # the same route rather than becoming a stored format of its own (#268).
        if suffix in GPKG_SUFFIXES:
            return self._import_gpkg_layers(
                file_bytes, filename, title=title, source_updated_at=source_updated_at,
                discovery_source=provenance,
            )

        if suffix in ZIPPED_SHAPEFILE_SUFFIXES:
            # A zip with bundle.json at its top is one Curio exported: a bundle.
            from utk_curio.backend.app.datasets.install.bundle_zip import holds_bundle

            if holds_bundle(file_bytes):
                return self._import_bundle_zip(
                    file_bytes, filename, title=title, source_updated_at=source_updated_at,
                    discovery_source=provenance,
                )
            return self._import_zipped_shapefile(
                file_bytes, filename, title=title, source_updated_at=source_updated_at,
                discovery_source=provenance,
            )

        if suffix not in SUPPORTED_SUFFIXES:
            raise DatasetCatalogError(f"Unsupported dataset format: {suffix or filename}")
        return self._install_imported_bytes(
            file_bytes,
            filename,
            SUPPORTED_SUFFIXES[suffix],
            title=title,
            source_updated_at=source_updated_at,
            discovery_source=provenance,
        )

    def _held_remote_copy(self, provenance: dict[str, Any]) -> dict[str, Any] | None:
        from utk_curio.backend.app.datasets.repositories.user_store import (
            UserDatasetRepository,
        )

        store = UserDatasetRepository(self.user)
        if provenance.get("sourceId") and provenance.get("resourceId"):
            held = store.find_by_discovery_resource(provenance["sourceId"], provenance["resourceId"])
            if held is not None:
                return held
        return store.find_by_content(provenance["contentSha256"])

    def _install_imported_bytes(
        self,
        file_bytes: bytes,
        filename: str,
        fmt: str,
        *,
        title: str | None = None,
        feature_count_override: int | None = None,
        group_id: str | None = None,
        layer_name: str | None = None,
        source_updated_at: str | None = None,
        discovery_source: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Write imported bytes to the account-level user store and build the
        catalog item. Register-only: never attaches the dataset to a dataflow —
        a node/dataflow linkage is created only on explicit install."""
        from utk_curio.backend.app.datasets.install.installer import (
            InstallerError,
            install_imported_file,
        )
        from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

        user_key = self._paths._user_key()

        # Normalise text formats to UTF-8 before anything reads them (#280). The
        # row counter, the preview and the generated loader all assume UTF-8 and
        # cannot be told otherwise - loader_snippet emits a bare pd.read_csv with
        # nowhere to put an encoding= - so a cp1252 upload used to import with a
        # 201 and no row count, then raise UnicodeDecodeError the first time its
        # node ran. Deciding once, here, is the same move the catalog already
        # makes for delimiters.
        source_encoding: str | None = None
        if fmt in TEXT_FORMATS:
            try:
                file_bytes, source_encoding = to_utf8(file_bytes, what=filename)
            except TextDecodeError as exc:
                raise DatasetCatalogError(str(exc)) from exc

        try:
            result = install_imported_file(
                user_key,
                file_bytes,
                filename,
                fmt,
                title=title,
                group_id=group_id,
                layer_name=layer_name,
                source_updated_at=source_updated_at,
                source_encoding=source_encoding,
                discovery_source=discovery_source,
                visitor=self._visitor(),
            )
        except InstallerError as exc:
            raise DatasetCatalogError(str(exc)) from exc
        return self._finish_imported(result, fmt, feature_count_override=feature_count_override)

    def _install_imported_path(
        self,
        source_path: Path,
        filename: str,
        fmt: str,
        *,
        title: str | None = None,
        source_updated_at: str | None = None,
        discovery_source: dict[str, Any] | None = None,
        description: str | None = None,
        row_count: int | None = None,
        feature_count: int | None = None,
        collection: dict[str, Any] | None = None,
        tags: Iterable[str] | None = None,
        group_id: str | None = None,
        layer_name: str | None = None,
    ) -> dict[str, Any]:
        """Install a file already on disk, without reading it into memory.

        The same answer as :meth:`_install_imported_bytes` for the same file:
        text formats are stored as UTF-8 (streamed rather than decoded whole),
        counts are filled in, and the returned item is identical. *source_path*
        is consumed. *group_id* and *layer_name* make it one layer of a group,
        as :meth:`_install_imported_bytes`'s do.
        """
        from utk_curio.backend.app.datasets.install.installer import (
            InstallerError,
            install_imported_path,
        )
        from utk_curio.backend.app.datasets.infrastructure.text_encoding import (
            transcode_file_to_utf8,
        )

        user_key = self._paths._user_key()
        source_path = Path(source_path)
        source_encoding: str | None = None
        staged = source_path
        if fmt in TEXT_FORMATS:
            staged = source_path.with_name(source_path.name + ".utf8")
            try:
                source_encoding = transcode_file_to_utf8(source_path, staged, what=filename)
            except TextDecodeError as exc:
                staged.unlink(missing_ok=True)
                raise DatasetCatalogError(str(exc)) from exc
            source_path.unlink(missing_ok=True)
        try:
            result = install_imported_path(
                user_key,
                staged,
                filename,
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
                visitor=self._visitor(),
            )
        except InstallerError as exc:
            raise DatasetCatalogError(str(exc)) from exc
        finally:
            staged.unlink(missing_ok=True)
        return self._finish_imported(
            result, fmt, feature_count_override=feature_count, row_count_override=row_count
        )

    def _finish_imported(
        self,
        result,
        fmt: str,
        *,
        feature_count_override: int | None = None,
        row_count_override: int | None = None,
    ) -> dict[str, Any]:
        """Counts, sidecar and catalog item for a freshly installed import.

        The counts are kept as the store's listing keeps the counts it makes
        (``file_meta.keep_counts``): beside the file and in the manifest,
        under the folder's install lock, which the import waits for, as an
        action waits for another, and only where the folder still holds the
        file counted. Counts not kept are not answered: the item gives the
        manifest's."""
        from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

        # Compute row/feature counts and keep them if the manifest had none.
        data_path = result.dest / result.manifest.data_file
        counted_file = file_identity(data_path)
        row_count, feature_count = count_file(data_path, fmt, account=self._read_account())
        if row_count is None and row_count_override is not None:
            row_count = row_count_override
        # count_file doesn't parse parquet; use a caller-supplied count if given.
        if feature_count is None and feature_count_override is not None:
            feature_count = feature_count_override
        if (result.manifest.row_count is None and row_count is not None) or (
            result.manifest.feature_count is None and feature_count is not None
        ):
            counts = (row_count, feature_count)
            if not keep_counts(result.dest, result.manifest.data_file, counted_file, counts, wait=True):
                row_count = feature_count = None

        manifest = load_dataset_manifest(result.dest)
        item = item_from_manifest(manifest, result.dest, origin="imported")
        item["path"] = data_path.as_posix()
        # Keep loaderSnippet in sync with the resolved path.
        item["loaderSnippet"] = loader_snippet(
            item["format"], data_path.as_posix(), dataset_id=item.get("id"),
            layer_type=autark_layer_type(item),
        )
        data_path.stat()  # a data file gone mid-install still raises OSError
        item["sizeBytes"] = data_size_bytes(manifest.format, data_path)
        if row_count is not None:
            item["rowCount"] = row_count
        if feature_count is not None:
            item["featureCount"] = feature_count
        item["installed"] = False
        return item

    def _read_account(self) -> str | None:
        """The account an import's read is made for: the catalog's
        (``exec_collections.read_account_for``), whether the import serves a
        request or a Discovery job's thread, which serves none."""
        from utk_curio.backend.app.discovery.application.exec_collections import read_account_for

        return read_account_for(self.user)

    def _import_osm_pbf_layers(
        self,
        pbf_bytes: bytes,
        filename: str,
        *,
        title: str | None = None,
        source_updated_at: str | None = None,
        discovery_source: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Import an OSM PBF as one GeoParquet dataset per non-empty layer.
        An import that left out layers, which could not be read, names them
        in its answer (:func:`_left_out_said`), and records no hash of the
        file (:func:`_as_imported`)."""
        import uuid

        from utk_curio.backend.app.datasets.install.osm_pbf import (
            OsmPbfError,
            convert_osm_pbf_layers,
        )

        base = filename
        for pbf_suffix in (".osm.pbf", ".pbf"):
            if base.lower().endswith(pbf_suffix):
                base = base[: -len(pbf_suffix)]
                break
        base = base or "osm"

        try:
            layers, left_out = convert_osm_pbf_layers(pbf_bytes, account=self._read_account())
        except OsmPbfError as exc:
            raise DatasetCatalogError(str(exc)) from exc
        discovery_source = _as_imported(discovery_source, left_out)

        # One unique group id per *import* (never derived from file content) so
        # all layers of the same import share it, but re-importing the same PBF
        # forms a separate group rather than collapsing into the earlier one.
        group_id = f"osm.x{uuid.uuid4().hex[:8]}"
        prefix = title.strip() if title and title.strip() else base
        items: list[dict[str, Any]] = []
        for layer in layers:
            items.append(
                self._install_imported_bytes(
                    layer.geoparquet_bytes,
                    f"{base}_{layer.name}.parquet",
                    "parquet",
                    title=f"{prefix} ({layer.name})",
                    feature_count_override=layer.feature_count,
                    group_id=group_id,
                    layer_name=layer.name,
                    source_updated_at=source_updated_at,
                    discovery_source=discovery_source,
                )
            )

        # The import route returns a single item. Report how many datasets the
        # PBF produced so the client can message "registered N datasets"; the
        # rest are surfaced by the account-level catalog listing on reload.
        primary = items[0]
        primary["importedDatasetCount"] = len(items)
        return _left_out_said(primary, left_out)

    def _import_gpkg_layers(
        self,
        gpkg_bytes: bytes,
        filename: str,
        *,
        title: str | None = None,
        source_updated_at: str | None = None,
        discovery_source: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Import a GeoPackage as one parquet dataset per layer. An import
        that left out layers, which could not be read, names them in its
        answer (:func:`_left_out_said`), and records no hash of the file
        (:func:`_as_imported`)."""
        import uuid

        from utk_curio.backend.app.datasets.install.gpkg import (
            GpkgError,
            convert_gpkg_layers,
            safe_layer_name,
        )

        base = filename
        if base.lower().endswith(".gpkg"):
            base = base[: -len(".gpkg")]
        base = base or "geopackage"

        try:
            layers, left_out = convert_gpkg_layers(gpkg_bytes, account=self._read_account())
        except GpkgError as exc:
            raise DatasetCatalogError(str(exc)) from exc
        discovery_source = _as_imported(discovery_source, left_out)

        prefix = title.strip() if title and title.strip() else base

        # One layer is not a group. Wrapping it in a card the user has to expand
        # to reach a single dataset is worse than not having a card, so it lands
        # as an ordinary import and the group machinery never sees it.
        if len(layers) == 1:
            only = layers[0]
            return _left_out_said(self._install_imported_bytes(
                only.parquet_bytes,
                f"{base}.parquet",
                "parquet",
                title=prefix,
                feature_count_override=only.feature_count,
                source_updated_at=source_updated_at,
                discovery_source=discovery_source,
            ), left_out)

        # One unique group id per *import*, never derived from content, so the
        # layers of one upload share it while re-importing the same file forms a
        # separate group. The prefix is what tells the card it is a GeoPackage.
        group_id = f"{GPKG_GROUP_ID_PREFIX}x{uuid.uuid4().hex[:8]}"
        items: list[dict[str, Any]] = []
        for layer in layers:
            items.append(
                self._install_imported_bytes(
                    layer.parquet_bytes,
                    f"{base}_{safe_layer_name(layer.name)}.parquet",
                    "parquet",
                    title=f"{prefix} ({layer.name})",
                    feature_count_override=layer.feature_count,
                    group_id=group_id,
                    layer_name=layer.name,
                    source_updated_at=source_updated_at,
                    discovery_source=discovery_source,
                )
            )

        primary = items[0]
        primary["importedDatasetCount"] = len(items)
        return _left_out_said(primary, left_out)

    def _import_bundle_zip(
        self,
        zip_bytes: bytes,
        filename: str,
        *,
        title: str | None = None,
        source_updated_at: str | None = None,
        discovery_source: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Import a zip a bundle's Export wrote, ``bundle.json`` at its top,
        as a bundle of the same parts (``install/bundle_zip.py``)."""
        import tempfile

        from utk_curio.backend.app.datasets.install import bundle_zip
        from utk_curio.backend.app.datasets.install.installer import InstallerError
        from utk_curio.backend.app.datasets.infrastructure.catalog_utils import title_from_filename

        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "archive.zip"
            archive.write_bytes(zip_bytes)
            try:
                result = bundle_zip.install(
                    self._paths._user_key(),
                    archive,
                    title=title.strip() if title and title.strip() else title_from_filename(filename),
                    source_updated_at=source_updated_at,
                    discovery_source=discovery_source,
                )
            except bundle_zip.BundleZipRefused as exc:
                raise DatasetCatalogError(
                    f"{filename} cannot be imported as a bundle: {str(exc).rstrip('.')}."
                ) from exc
            except InstallerError as exc:
                raise DatasetCatalogError(str(exc)) from exc
        return self._finish_imported(result, "bundle")

    def _import_zipped_shapefile(
        self,
        zip_bytes: bytes,
        filename: str,
        *,
        title: str | None = None,
        source_updated_at: str | None = None,
        discovery_source: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Import a zip holding one shapefile as one GeoParquet dataset, read by
        the code the Discovery Catalog reads a downloaded zipped shapefile with."""
        import tempfile

        from utk_curio.backend.app.discovery.application import archives
        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

        base = filename[: -len(".zip")] if filename.lower().endswith(".zip") else filename
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            archive = work / "archive.zip"
            archive.write_bytes(zip_bytes)
            try:
                unpacked = archives.unpack("zip", archive, name=filename, work=work)
                if not isinstance(unpacked, archives.Shapefile):
                    raise DatasetCatalogError(
                        f"{filename} holds no shapefile. A .zip is imported when it holds one "
                        "shapefile: its .shp with the .dbf and .shx."
                    )
                parquet = work / "shapefile.parquet"
                feature_count = archives.convert_shapefile(unpacked, parquet, account=self._read_account())
            except UnsupportedFormatError as exc:
                raise DatasetCatalogError(str(exc)) from exc
            return self._install_imported_path(
                parquet,
                secure_filename(f"{Path(unpacked.name).stem}.parquet") or "shapefile.parquet",
                "parquet",
                title=title.strip() if title and title.strip() else base or "shapefile",
                source_updated_at=source_updated_at,
                discovery_source=discovery_source,
                feature_count=feature_count,
            )

    def publish_dataset(self, dataset_id: str, metadata: dict[str, Any], *, dataflow_id: str | None = None, live_outputs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root

        # Publishing writes into the shared catalog tree, which every account
        # reads. Gate it on the account before anything is computed (#222).
        self._assert_can_manage_shared_catalog("publish")

        item = deepcopy(self._owner.get_dataset(dataset_id, dataflow_id=dataflow_id, live_outputs=live_outputs))
        if item.get("format") == "collection":
            raise DatasetCatalogError(
                "A collection cannot be published: its files are in its Discovery Catalog source, "
                "not in the Data Catalog.",
                400,
            )
        for key in ("title", "description", "license", "tags"):
            if key in metadata:
                item[key] = metadata[key]

        publish_is_computed = item.get("origin") == "computed" or bool(item.get("producerNodeId"))
        prior_source_label = item.get("sourceLabel")
        prior_producer_node_id = item.get("producerNodeId")

        # ── The local data file ──────────────────────────────────────────────
        local_path: Path | None = None
        live = False
        path_value = item.get("path")
        if path_value and not str(path_value).startswith("curio://"):
            # Read where its check found it: the dataset's own live output,
            # which the store keeps, else the real path of its file in a
            # folder this catalog reads, never the path as written again. A
            # bundle with a part read elsewhere is not available.
            live = self._paths._resolve_computed_output_path(item) == str(path_value)
            read = str(path_value) if live else self._paths._contained_path(str(path_value))
            if read is not None and Path(read).is_file() and self._paths._reads_its_parts(item, read):
                local_path = Path(read)
        # A dataset an editor reads from the dataflow owner's store, one the
        # dataflow lists, is the owner's to publish.
        if local_path is not None and self.installed.in_listed_folder(local_path):
            raise DatasetCatalogError(OWNERS_DATASET_PUBLISH_REFUSAL, 403)

        # ── Write to the local catalog ────────────────────────────────────────
        catalog_id = item.get("id", "")
        # Convert file-hash IDs (e.g. "file-abc123") to a valid catalog id
        if not DATASET_ID_RE.match(catalog_id):
            catalog_id = catalog_id_from_title(str(item.get("title") or "dataset"))
            item["id"] = catalog_id

        dir_name = f"{catalog_id}@1"
        dest = catalog_root() / dir_name
        # Publishing is a write to a path derived from the dataset id, so two
        # accounts can land on the same ``dest``. Check the incumbent's manifest
        # BEFORE mkdir: creating the tree first is itself a mutation, so a
        # refusal that runs after it has already damaged the entry it refused
        # to touch (#222).
        self._assert_can_publish_to(dest, catalog_id)
        # A bundle's shape is checked, and its files found, before anything
        # is written for it.
        bundle_files = (
            _bundle_files(local_path)
            if local_path is not None and str(item.get("format")) == "bundle"
            else None
        )

        # Copy data file into the catalog data/ subdirectory. A publishable
        # dataset must have a resolvable on-disk file — otherwise we'd write a
        # manifest pointing at a nonexistent path that lists fine but fails on
        # any later install/preview. Refused before anything is written.
        if local_path is None:
            raise DatasetCatalogError(
                "Cannot publish a dataset whose data file is not available on disk"
            )
        # The data's name in the entry, and a dict or list output's JSON, are
        # read before anything is written (:func:`_data_to_publish`).
        file_name, held_json = _data_to_publish(path_value, local_path, bundle_files)

        # ── Resolve the published title ───────────────────────────────────────
        # The hub manifest is the title other dataflows see, so it must never be
        # a raw generated filename for a computed dataset (it would otherwise be
        # frozen at publish time and shown verbatim when browsed elsewhere).
        # ``item["title"]`` is already the friendly display name when resolvable
        # (get_dataset backfills the producing node's name); only fall back to the
        # store folder when it still looks generated. Imported datasets keep their
        # title as-is (a ``.csv`` import name is legitimate, not "generated").
        publish_title = (item.get("title") or "").strip()
        if publish_is_computed and looks_like_generated_filename(publish_title):
            # Fall back to the node-scoped folder, never the dataflow-namespaced
            # store id (whose dataflow segment is an opaque project UUID).
            from utk_curio.backend.app.datasets.install.installer import display_folder_name
            publish_title = display_folder_name(dir_name) or dir_name or catalog_id
        publish_title = publish_title or catalog_id
        item["title"] = publish_title

        # ── Its counts, read before anything is written ──────────────────────
        # A count whose read cannot be made now refuses the publish (_counted_for).
        row_count, feature_count = _counted_for(
            local_path, item.get("format", ""), publish_title, account=self._read_account(),
        )
        if row_count is not None and item.get("rowCount") is None:
            item["rowCount"] = row_count
        if feature_count is not None and item.get("featureCount") is None:
            item["featureCount"] = feature_count

        # ── manifest.json with all fields ─────────────────────────────────────
        from utk_curio.backend.app.datasets.domain.manifest import (
            DatasetManifest,
            ManifestError,
            manifest_text,
            replace_manifest,
        )
        from utk_curio.backend.app.datasets.install import carry

        now = iso_from_timestamp()
        manifest_obj = DatasetManifest(
            id=catalog_id,
            name=publish_title,
            version="1.0.0",
            format=item.get("format", "csv"),
            description=item.get("description") or "",
            publisher=str(self.user) if self.user else "Data Catalog",
            license=item.get("license") or "MIT",
            tags=item.get("tags") or [],
            data_file=f"data/{file_name}",
            major=1,
            source_label="Computed" if publish_is_computed else "Data Catalog",
            row_count=item.get("rowCount"),
            feature_count=item.get("featureCount"),
            schema=item.get("schema"),
            created_at=item.get("updatedAt") or now,
            updated_at=now,
            # Producer/upstream lineage travels with the published manifest —
            # the committed catalog is the only copy other users / fresh
            # checkouts see, so dropping it here loses it permanently (#170).
            source_updated_at=item.get("sourceUpdatedAt"),
            group_id=item.get("groupId"),
            layer_name=item.get("layerName"),
            producer_node_id=item.get("producerNodeId"),
            producer_node_type=item.get("producerNodeType"),
            producer_dataflow_id=item.get("producerDataflowId"),
            producer_dataflow_name=item.get("producerDataflowName"),
            upstream_inputs=item.get("upstreamInputs"),
            dataflow_categories=self._declared_dataflow_categories(item),
        )
        # A manifest past what its read takes, a long description among the
        # reasons, is refused in words before the entry is set aside or
        # written (``manifest.manifest_json``).
        try:
            manifest_text(manifest_obj)
        except ManifestError as refused:
            raise DatasetCatalogError(str(refused), 400) from refused

        # ── Write the entry, whole or not at all ─────────────────────────────
        # Publishing again replaces what the entry held: a node's output is a
        # new file each run, so the last publish's file, its sidecars and a
        # bundle's parts would otherwise stay, and every later add copy them.
        # Its data, its manifest, and what its rows need beyond the table (the
        # files its nodes derived and the collections they came from, kept
        # beside the accounts' folders while it is published, so an account
        # that adds it reads them: ``install/carry.py``) are written in one
        # go. Where any of it fails, the entry is put back as the publish found
        # it, and a file that could not be written is said in carry's words,
        # with its status: 503 where no room or an input or output error
        # stopped it, as where the files its rows need found none.
        publisher_key = self._paths._user_key() if self.user is not None else None
        earlier = None
        try:
            earlier = _set_aside(dest)
            _publish_data(dest, file_name, local_path, bundle_files, held_json, live=live)
            replace_manifest(manifest_obj, dest)
            carry.publish(publisher_key, dest, name=publish_title)
        except Exception as error:
            if earlier is not None:
                _put_back(dest, earlier)
            if isinstance(error, OSError):
                raise carry.FilesNotCopied(publish_title, error) from error
            raise
        _drop_set_aside(dest)

        item["dirName"] = dir_name
        item["updatedAt"] = iso_from_timestamp()
        if publish_is_computed:
            item["origin"] = "computed"
            item["producerNodeId"] = prior_producer_node_id
            item["publishedToHub"] = True
            sl = (prior_source_label or "").strip()
            if sl and sl.lower() not in JUNK_SOURCE_LABELS:
                item["sourceLabel"] = prior_source_label
            else:
                item["sourceLabel"] = "Computed"
        else:
            item["sourceLabel"] = "Data Catalog"
            item["origin"] = "hub"

        # ── Update dataflow ref so the next catalog reload shows publish state ──
        # The canonical catalog entry is ``origin="hub"`` under ``datasets/``; the
        # dataflow ref still points at the user-store copy and keeps
        # ``imported`` / ``computed`` provenance (``publishedToHub`` for the badge).
        not_stamped: str | None = None
        if dataflow_id:
            try:
                # The stamp runs inside the section writer's lock (dev/82),
                # by the backend process that owns the dataflow, which the
                # request names in its body alone (:func:`stamping_published`).
                owner_calls.run(
                    owner_operations.stamp_published, self._paths._user_key(), dataflow_id,
                    user_id=getattr(self.user, "id", None), dataset_id=dataset_id, catalog_id=catalog_id,
                    dir_name=dir_name, publish_is_computed=publish_is_computed,
                    prior_producer_node_id=prior_producer_node_id,
                )
            except Exception as exc:  # noqa: BLE001 - a ref update failure never blocks the publish
                # The entry is published: a stamp that cannot be written now
                # is told once the publish is done; any other failure is logged.
                not_stamped = _refs_not_written_now(exc)
                if not_stamped is None:
                    logger.warning("Could not mark %s published in dataflow %s", dataset_id, dataflow_id, exc_info=True)

        # ── If the dataset ID was remapped, also install the catalog entry into the
        # user's store so the ref's new dirName can be resolved on next list. ─────────
        if catalog_id != dataset_id and dataflow_id:
            try:
                from utk_curio.backend.app.datasets.install.installer import (
                    InstallerError,
                    install_dataset_from_catalog,
                )
                user_key = self._paths._user_key()
                install_dataset_from_catalog(user_key, dir_name)
            except Exception:  # noqa: BLE001 – best-effort; don't block the publish response
                logger.warning("Could not add the published %s to the store for dataflow %s", dir_name, dataflow_id,
                               exc_info=True)

        if not_stamped is not None:
            raise DatasetCatalogError(
                f"{publish_title} is published, but this dataflow's list of its datasets could not be updated "
                f"now: {not_stamped}.", 503,
            )
        return item

    def _declared_dataflow_categories(self, item: dict[str, Any]) -> dict[str, list[str]] | None:
        """What the dataset *item* lists declares for the dataflows that read
        it (``dataflowCategories``), read off its own manifest: the account's
        copy, else the catalog's. The listing item comes from the dataset
        index, which does not hold the field."""
        from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest
        from utk_curio.backend.app.datasets.infrastructure.storage import (
            DATASET_DIR_RE,
            catalog_root,
            dataset_dir,
        )

        dir_name = item.get("dirName")
        if not isinstance(dir_name, str) or not DATASET_DIR_RE.match(dir_name):
            return None
        folders = []
        if self.user is not None:
            with contextlib.suppress(OSError, ValueError):
                folders.append(dataset_dir(self._paths._user_key(), dir_name))
        folders.append(catalog_root() / dir_name)
        for folder in folders:
            try:
                return load_dataset_manifest(folder).dataflow_categories
            except (ManifestError, OSError, ValueError):
                continue
        return None

    def install_dataset(
        self,
        dataflow_id: str,
        dataset_id: str,
        *,
        source_item: dict[str, Any] | None = None,
        node_title: str | None = None,
        unlisted: bool = False,
    ) -> dict[str, Any]:
        # "Install all layers": an OSM group id installs every member layer.
        if is_layer_group_id(dataset_id):
            return self._install_layer_group(dataflow_id, dataset_id)
        item = self._resolved_whole(dataflow_id, dataset_id, source_item)
        if item.get("origin") == "hub":
            self._copy_from_catalog(item)

        elif item.get("origin") == "computed":
            # ── Promote a node-computed output to a persistent installed dataset.
            #
            # Computed datasets live as raw files in the shared-data directory
            # while the workflow is active, but they are ephemeral — they
            # disappear when the project is unloaded.  "Installing" a computed
            # dataset copies the file into the user's dataset store, writes a
            # proper manifest.json, and registers it as ``origin="computed"``
            # keyed on the producer node ID.  Re-running "Install" (Reinstall)
            # replaces the same ``computed.<node_id>@1`` folder so the dataset
            # ID remains stable across multiple node executions.
            #
            # If no producerNodeId is known (legacy items) we fall back to the
            # old content-hash naming.
            #
            # Fast-path: if the item was already auto-installed by the execution
            # route (has a dirName pointing to the user's dataset store) we skip
            # re-copying the file and just fall through to the ref-write below.
            already_in_store = bool(item.get("dirName"))
            if not already_in_store:
                resolved = self._paths._resolve_computed_output_path(item)
                if resolved is None:
                    raise DatasetCatalogError(
                        "Computed output file is not available. Run the dataflow node first.",
                        404,
                    )
                data_path = Path(resolved)
                suffix = data_path.suffix.lower()
                fmt = SUPPORTED_SUFFIXES.get(suffix, "json")

                producer_node_id = item.get("producerNodeId")
                user_key = self._paths._user_key()
                # Title the (re)installed dataset by the producing node, never the
                # raw generated filename. On reinstall the item arrives as a session
                # output whose ``title`` is the filename (the original manifest was
                # removed on uninstall), so we prefer the client-resolved node label
                # and on-disk fallbacks instead of ``item["title"]``.
                resolved_title = _resolve_computed_install_title(item, node_title, user_key)
                named = resolved_title or item.get("title") or dataset_id

                if producer_node_id:
                    from utk_curio.backend.app.datasets.install.bundle import install_node_output
                    from utk_curio.backend.app.datasets.install.installer import (
                        InstallerError,
                        resolve_installed_data_path,
                    )

                    # A live output is a store artifact, installed as a play
                    # installs its own: a table linked with the decode its row
                    # keeps, a JSON value decompressed, a tuple, list or dict
                    # output as a bundle of its parts. A write a full disk or
                    # an input or output error stops refuses the Install with
                    # 503, its install keeping nothing (``_written_now``).
                    try:
                        with _written_now(named):
                            result = install_node_output(
                                user_key,
                                node_id=producer_node_id,
                                path_ref=str(item.get("uri") or "")[len("curio://outputs/"):],
                                data_type=item.get("dataType"),
                                node_name=resolved_title,
                                # Namespace by the dataflow it lands on so the
                                # promoted id matches the account-level
                                # dataset's id: a hosted guest's own copy of the
                                # installing dataflow, whose outputs list for
                                # that guest alone.
                                dataflow_id=self.installed.lands_on(dataflow_id),
                                node_type=item.get("producerNodeType"),
                                owe_count=True,
                            )
                    except InstallerError as exc:
                        raise DatasetCatalogError(str(exc), exc.status) from exc
                    if result is None:
                        raise DatasetCatalogError(
                            "Computed output file is not available. Run the dataflow node first.",
                            404,
                        )
                    fmt = result.manifest.format
                else:
                    from utk_curio.backend.app.datasets.install.bundle import output_decode_sidecar
                    from utk_curio.backend.app.datasets.install.installer import (
                        InstallerError,
                        install_computed_file,
                        resolve_installed_data_path,
                    )

                    # An output that names no node is saved under no
                    # dataflow, so a hosted guest's would list for every guest.
                    self._refuse_hosted_guest("add outputs that name no node")
                    file_bytes = data_path.read_bytes()
                    try:
                        # The installed file carries the decode sidecar of the
                        # file it comes from: for a store artifact, which keeps
                        # a frame's decode in its row, the row's. The install
                        # writes it beside its copy under the folder's install
                        # lock, so the record of the runs' folders its rows
                        # name reads them as JSON, and a write it cannot make
                        # now refuses the Install with 503 (``_written_now``).
                        with _written_now(named):
                            result = install_computed_file(
                                user_key, file_bytes, data_path.name, fmt,
                                title=resolved_title,
                                node_id=producer_node_id,
                                decode_sidecar=output_decode_sidecar(data_path),
                                owe_count=True,
                            )
                    except InstallerError as exc:
                        raise DatasetCatalogError(str(exc)) from exc

                inst_data_path = resolve_installed_data_path(user_key, result.manifest)

                # Its install kept, under the folder's install lock, that its
                # count is owed (``owe_count``). Count its rows once and keep
                # the counts in its manifest under that lock, as the store's
                # listing does; a count not kept, its read not made now or its
                # lock not taken, stays owed, and the store's listing makes it
                # (``file_meta.count_and_keep``).
                counts = count_and_keep(
                    result.dest, result.manifest.data_file, fmt, account=self._read_account(), owe=True,
                )
                row_count, feature_count = counts or (None, None)

                from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

                installed_manifest = load_dataset_manifest(result.dest)
                installed_item = item_from_manifest(installed_manifest, result.dest, origin="computed")
                installed_item["path"] = inst_data_path.as_posix()
                inst_data_path.stat()  # a data file gone mid-install still raises OSError
                installed_item["sizeBytes"] = data_size_bytes(installed_manifest.format, inst_data_path)
                if row_count is not None:
                    installed_item["rowCount"] = row_count
                if feature_count is not None:
                    installed_item["featureCount"] = feature_count
                # Preserve the producer link so the catalog can show the connection.
                installed_item["producerNodeId"] = item.get("producerNodeId")
                item = installed_item

        # *unlisted*: made as above and returned for a caller that lists it
        # with others in one write, a layer group's add
        # (:meth:`_install_layer_group`).
        if unlisted:
            return item
        self._keep_its_producer(item)
        ref = self._ref_from_item(item)
        # An install fully REPLACES any existing ref for this dataset id (dev/81
        # Fix 3) — never a dict-merge. Fields only the old ref carried are
        # dropped by design: legacy fat-ref metadata (title/path/format/…)
        # converges to the lean form with the manifest as the metadata
        # authority, and ``publishedToHub`` is re-derived from the hub registry
        # row at listing time (dedup merge), so a reinstall can never resurrect
        # stale state. ``installedAt`` is always the new install's timestamp.
        # The transform runs inside the section writer's lock (dev/82) so a
        # concurrent mutation of another dataset can't be lost. A list the
        # dataflow cannot write now, as on a full disk, refuses the add with
        # 503 in the words of an install that could not be made now, and
        # keeps the dataset whole in the store, as a play's install leaves an
        # output: the next add finds it there and lists it (``_written_now``).
        # The dataflow's row, written after its list, that SQLite cannot
        # write now answers 503 too, in words that say the dataset is listed
        # (``_row_written_now``).
        title = item.get("title") or item["id"]
        with _written_now(title, kept=_KEPT_UNLISTED), _row_written_now(f"{title} is listed in this dataflow"):
            self.installed.mutate_refs(
                dataflow_id,
                lambda refs: [r for r in refs if r.get("datasetId") != item["id"]] + [ref],
            )
        installed_item = deepcopy(item)
        installed_item["origin"] = ref["origin"]
        installed_item["installed"] = True
        self._list_collections_named(dataflow_id, item["id"])
        return installed_item

    def _resolved_whole(
        self, dataflow_id: str, dataset_id: str, source_item: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The dataset *dataset_id* as an add of it lists it: *source_item*
        the first time where the client gave one, else resolved with no
        install lock held, since its listing can rewrite a dataflow under
        that dataflow's own lock; then its folder in the store looked at
        under the folder's install lock (:meth:`_found_whole`), which
        refuses the add where the folder is there but not whole. Where the
        look finds no folder after a look at the client's item, or at a
        folder the store held as the dataset resolved, the dataset is
        resolved and looked at again, ``installer.TRIES`` times in all, then
        the add is refused with 409, in words that say to try again; where
        the store held no folder as the dataset resolved, the add takes the
        shared catalog's own entry of the dataset, which it copies, or,
        where the catalog holds none, is refused with 404
        (:meth:`_catalogs_entry`)."""
        from utk_curio.backend.app.datasets.install.installer import TRIES

        title = dataset_id
        for attempt in range(TRIES):
            given = source_item if attempt == 0 else None
            item = deepcopy(given or self._owner.get_dataset(dataset_id, dataflow_id=dataflow_id))
            # A client-supplied ``sourceItem`` may omit ``id``; the
            # route-validated ``dataset_id`` is authoritative, so backfill it
            # rather than KeyError (500) later when building the dataflow ref.
            if not item.get("id"):
                item["id"] = dataset_id
            again = bool(given) or self._store_holds(item)
            if self._found_whole(item):
                return item
            title = item.get("title") or dataset_id
            if not again:
                return self._catalogs_entry(item["id"], title)
        raise DatasetCatalogError(f"{title} could not be added: another action was changing it. Try again.", 409)

    def _catalogs_entry(self, dataset_id: str, title: str) -> dict[str, Any]:
        """The shared catalog's own entry of *dataset_id*, for an add that
        found no folder of it in the account's store, the store holding none
        as it resolved: the add copies it into the store as it copies any of
        the catalog's. Where the catalog holds none either, the add is
        refused with 404, in words that say the dataset, *title*, is not in
        the account's store."""
        for entry in self._paths.registry.list_items():
            if entry.get("id") == dataset_id and entry.get("dirName"):
                return deepcopy(entry)
        raise DatasetCatalogError(f"{title} could not be added: it is not in your store.", 404)

    def _copy_from_catalog(
        self, item: dict[str, Any], *, under_the_lock: bool = False, made: list[Path] | None = None,
        held: frozenset[Path] = frozenset(),
    ) -> None:
        """The shared catalog's *item* copied into the account's store by the
        installer, or, *under_the_lock*, by its form for a caller that holds
        the install locks of the store's folder and of the collections the
        copy brings, *held* their folders
        (``installer.install_from_catalog_under_the_lock``). *item* becomes
        what an add lists of the copy: its data file, size and folder, its
        counts where the catalog's manifest gives none, and the origin
        ``imported``. *made*, when given, receives the copy's folder where the
        copy made it, the store holding none (``InstallResult.made``).

        The counts are made while the install locks are held, by this add
        (the installer's *then*) or by its caller, and written into the
        copy's manifest and its counts sidecar then, under that hold
        (``installer.install_lock_held``), so no action that takes the
        folder's install lock makes, replaces or removes the folder between
        the count and the write. A count whose read cannot be made
        now refuses the add in the read's words (:func:`_counted_for`), the
        folder the copy made taken back before the locks are let go: by the
        installer, or by the caller that holds them
        (:meth:`_members_copied`)."""
        dir_name = item.get("dirName")
        if not dir_name:
            raise DatasetCatalogError("Catalog dataset is missing catalog directory metadata", 500)
        from utk_curio.backend.app.datasets.install.installer import (
            InstallerError,
            install_dataset_from_catalog,
            install_from_catalog_under_the_lock,
            install_lock_held,
            resolve_installed_data_path,
        )

        user_key = self._paths._user_key()
        account = self._read_account()
        found: dict[str, Any] = {}

        def counted_in(result, holding: frozenset[Path]) -> None:
            # Under the install locks the installer or this add's caller
            # holds, *holding* their folders.
            with install_lock_held(result.dest, holding):
                data_path = resolve_installed_data_path(user_key, result.manifest)
                found["data_path"] = data_path
                # The catalog's manifest gives no counts (older entries): they
                # go into the copy's manifest and its sidecar.
                if item.get("rowCount") is not None or item.get("featureCount") is not None:
                    return
                counts = _counted_for(
                    data_path, item.get("format", ""), result.manifest.name or dir_name, account=account,
                )
                found["counts"] = counts
                if counts != (None, None):
                    patch_manifest_file(result.dest / "manifest.json", *counts)
                    write_file_meta(data_path, *counts)

        try:
            if under_the_lock:
                result = install_from_catalog_under_the_lock(user_key, dir_name, held=held)
                if made is not None and result.made:
                    made.append(result.dest)
                counted_in(result, held)
            else:
                result = install_dataset_from_catalog(user_key, dir_name, then=counted_in)
                if made is not None and result.made:
                    made.append(result.dest)
        except InstallerError as exc:
            raise DatasetCatalogError(str(exc), exc.status) from exc
        data_path = found["data_path"]
        item["path"] = data_path.as_posix()
        data_path.stat()  # a data file gone mid-install still raises OSError
        item["sizeBytes"] = data_size_bytes(result.manifest.format, data_path)
        item["dirName"] = dir_name
        row_count, feature_count = found.get("counts", (None, None))
        if row_count is not None:
            item["rowCount"] = row_count
        if feature_count is not None:
            item["featureCount"] = feature_count

        # Project install is a user-store copy, not a global hub row.
        item["origin"] = "imported"
        item["uri"] = f"curio://datasets/{dir_name}"

    def _keep_its_producer(self, item: dict[str, Any]) -> None:
        """Preserve the producer link of the added *item* across uninstall →
        reinstall."""
        # A computed dataset encodes its producing node in its id/dirName
        # (``computed.[<dataflowSeg>.]<nodeSeg>``); on reinstall the item can
        # arrive with producerNodeId dropped (the ref was deleted on uninstall,
        # so the listing has nothing to carry it), which blanks the upstream
        # connection badge in the catalog card/palette. Resolve the
        # authoritative producer from the producing dataflow, falling back to
        # the id-encoded NODE segment (never the full ``<dataflow>.<node>``
        # pair), so the link, and the computed origin, is never lost.
        from utk_curio.backend.app.datasets.install.installer import (
            node_segment_from_computed_id,
        )

        node_seg = node_segment_from_computed_id(item.get("dirName") or item.get("id"))
        if node_seg and not item.get("producerNodeId"):
            producer = self._owner.resolve_dataset_producer(item.get("id") or "")
            item["producerNodeId"] = producer["nodeId"] if producer else node_seg
            item["origin"] = "computed"

    def _store_folder(self, item: dict[str, Any]) -> Path | None:
        """The folder *item*'s ``dirName`` names in the account's store; None
        for an item that names none."""
        from utk_curio.backend.app.common.safe_paths import PathTraversalError
        from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

        dir_name = item.get("dirName")
        if not isinstance(dir_name, str) or not dir_name:
            return None
        try:
            return dataset_dir(self._paths._user_key(), dir_name)
        except (ValueError, PathTraversalError):
            return None

    def _store_holds(self, item: dict[str, Any]) -> bool:
        """Whether the account's store holds, now, the folder *item*'s
        ``dirName`` names, whole or not; read with no lock, right after the
        dataset resolves (:meth:`_resolved_whole`,
        :meth:`_install_layer_group`)."""
        import os

        folder = self._store_folder(item)
        return folder is not None and os.path.lexists(folder)

    def _found_whole(self, item: dict[str, Any], *, held: frozenset[Path] = frozenset()) -> bool:
        """Whether the store's folder of *item*, which an add lists with no
        copy of its own (an account's own dataset, or an output a play
        installed), is there and whole: its manifest loads and names a data
        file it holds. It is looked at under the folder's install lock,
        which a copy into the folder holds, with its take-back, from before
        it makes the folder, and so do the install of an output that names
        no node (``installer.install_computed_file``) and an upload's
        (``installer._install_imported``): a folder found whole there is
        no take-back's to remove, and the add lists it once the lock is let
        go. A caller that holds the lock already, *held* the folders of the
        install locks it holds (``installer.install_locks``), has it looked
        at under its own hold. True for an item the add copies itself, the
        shared catalog's or an output not installed yet, and for one that
        names no folder of the store (no ``dirName``); False where the store
        holds no folder there. A folder that is there but not whole refuses
        the add with 409, in words that say the store's copy of it is not
        whole, and a lock that cannot be taken refuses it in carry's words,
        status 500 (``installer.install_locks``)."""
        from utk_curio.backend.app.datasets.install.installer import install_locks

        folder = None if item.get("origin") == "hub" else self._store_folder(item)
        if folder is None:
            return True
        title = item.get("title") or folder.name
        if folder.resolve() in held:
            return _looked_at(folder, title)
        with install_locks({folder: title}):
            return _looked_at(folder, title)

    def _list_collections_named(self, dataflow_id: str, dataset_id: str) -> None:
        """List in the dataflow *dataflow_id* each collection the rows of this
        account's dataset *dataset_id* name that the account holds and the
        shared catalog does not (``install/carry.py``), as an Add to project
        lists one: an editor of the dataflow finds a collection only through
        its listing (``DiscoveryService.collection``), so he reads the files
        the rows name as the account does. Best-effort: the dataset is listed
        whatever becomes of its collections."""
        from utk_curio.backend.app.datasets.install import carry
        from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
        from utk_curio.sandbox.reads import ReadFailed, ReadRefused

        user_key = self._paths._user_key()
        folder = carry.held(user_key, dataset_id)
        if folder is None:
            return
        try:
            named = [cid for cid in carry.collections_named(folder, account=self._read_account())
                     if cid != dataset_id and carry.held(user_key, cid) is not None]
            listed = {ref.get("datasetId") for ref in self.installed.list_refs(dataflow_id)} if named else set()
        except (OSError, ValueError, ReadFailed, ReadRefused, SandboxTransportError):
            logger.warning("Could not read which collections the rows of %s name", dataset_id, exc_info=True)
            return
        for collection_id in named:
            if collection_id in listed:
                continue
            try:
                self.install_dataset(dataflow_id, collection_id)
            except Exception:  # noqa: BLE001 - the dataset is listed; its editors read its collection's files later
                logger.warning("Could not list %s, which the rows of %s name, in %s",
                               collection_id, dataset_id, dataflow_id, exc_info=True)

    # ------------------------------------------------------------------
    # Account-level defaults ("Add to all projects")
    # ------------------------------------------------------------------

    def install_dataset_to_defaults(self, dataset_id: str) -> dict[str, Any]:
        """Add *dataset_id* to every project the user has, present and future.

        The dataset twin of ``packages.services.install_to_defaults``, and
        deliberately the same two-part shape, because "all your projects,
        present and future" is two different mechanisms wearing one label:

        * **Present** - an eager one-shot walk that installs the dataset into
          each existing project right now. Opening an old project does not
          consult defaults, so nothing but this walk can put the dataset there.
        * **Future** - the id joins the user's default-datasets list, which
          ``projects.services.save_project`` seeds into each new project's spec.

        Best-effort per project, like its package peer: one project with a
        malformed spec must not abort the other nineteen. Returns
        ``{"datasets": [...], "projects": [{"id", "ok", "error?"}]}``. A
        hosted guest is refused (:meth:`_refuse_hosted_guest`).
        """
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        self._refuse_hosted_guest("add datasets to all projects")
        from utk_curio.backend.app.datasets import defaults as dataset_defaults
        from utk_curio.backend.app.projects import repositories as projects_repo

        user_key = self._paths._user_key()
        dataset_defaults.add_to_dataset_defaults(user_key, dataset_id)

        results: list[dict[str, Any]] = []
        for project in projects_repo.list_for_user(self.user.id):
            try:
                # install_dataset is idempotent: it replaces any existing ref
                # for this id rather than appending a duplicate. Made by the
                # backend process that owns the dataflow: the request names none.
                owner_calls.run(owner_operations.install, user_key, project.id,
                                user_id=self.user.id, dataset_id=dataset_id)
                results.append({"id": project.id, "ok": True})
            except Exception as exc:  # noqa: BLE001 - per-project failure is OK
                logger.warning(
                    "install_dataset_to_defaults: failed to patch project %s: %s",
                    project.id, exc,
                )
                results.append({"id": project.id, "ok": False, "error": str(exc)})

        # A dataflow made later lists the collections its rows name too, as
        # each existing one now does (:meth:`_list_collections_named`).
        from utk_curio.backend.app.datasets.install import carry
        from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
        from utk_curio.sandbox.reads import ReadFailed, ReadRefused

        folder = carry.held(user_key, dataset_id)
        if folder is not None:
            try:
                for collection_id in carry.collections_named(folder, account=self._read_account()):
                    if collection_id != dataset_id and carry.held(user_key, collection_id) is not None:
                        dataset_defaults.add_to_dataset_defaults(user_key, collection_id)
            except (OSError, ValueError, ReadFailed, ReadRefused, SandboxTransportError):
                logger.warning("Could not read which collections the rows of %s name", dataset_id, exc_info=True)

        return {
            "datasets": sorted(dataset_defaults.load_dataset_defaults(user_key)),
            "projects": results,
        }

    def remove_dataset_from_defaults(self, dataset_id: str) -> dict[str, Any]:
        """Stop seeding *dataset_id* into new projects, and detach it from the
        existing ones.

        The mirror of :meth:`install_dataset_to_defaults`, and the reason the
        dataset list is user-managed in both directions where the package list
        is not: a package can be an invisible transitive requirement, so
        removing it by hand could break a node. A dataset is a file the user
        chose, and nothing else silently depends on it.

        Uninstall is per-project detach only - it never deletes the dataset
        itself, which stays in the account catalog. A hosted guest is refused
        (:meth:`_refuse_hosted_guest`).
        """
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        self._refuse_hosted_guest("remove datasets from all projects")
        from utk_curio.backend.app.datasets import defaults as dataset_defaults
        from utk_curio.backend.app.projects import repositories as projects_repo

        user_key = self._paths._user_key()
        dataset_defaults.remove_from_dataset_defaults(user_key, dataset_id)

        results: list[dict[str, Any]] = []
        for project in projects_repo.list_for_user(self.user.id):
            try:
                # Detach only. Left to its default this would delete the
                # user's uploaded file the moment the last project let go of it.
                # Made by the backend process that owns the dataflow.
                owner_calls.run(owner_operations.uninstall, user_key, project.id, user_id=self.user.id,
                                dataset_id=dataset_id, delete_orphaned_import=False)
                results.append({"id": project.id, "ok": True})
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "remove_dataset_from_defaults: failed to patch project %s: %s",
                    project.id, exc,
                )
                results.append({"id": project.id, "ok": False, "error": str(exc)})

        return {
            "datasets": sorted(dataset_defaults.load_dataset_defaults(user_key)),
            "projects": results,
        }

    def _layer_group_member_ids(self, dataflow_id: str | None, group_id: str) -> list[str]:
        result = self._owner.list_catalog(dataflow_id=dataflow_id, include_hub=True)
        return [
            i["id"]
            for i in result["items"]
            if i.get("groupId") == group_id and i.get("id")
        ]

    def _install_layer_group(self, dataflow_id: str, group_id: str) -> dict[str, Any]:
        """Add each member of the layer group *group_id* to the dataflow, all
        of them listed at once.

        The members of the shared catalog are copied under the install lock
        of each member's folder in the account's store and of each collection
        their rows name that the copies bring there, all held until every
        copy is done (:meth:`_members_copied`), and each member the store
        holds already is looked at under those locks first, as an add of it
        alone looks at it (:meth:`_resolved_whole`): one that is there but
        not whole refuses the add. Where one is gone, the add lets go before
        any copy, then takes the locks again for another pass: one whose
        folder the store held as it resolved is resolved once more, with no
        install lock held, since its listing can rewrite a dataflow under
        that dataflow's own lock, and looked at again; one the store did not
        hold is the shared catalog's own entry of it, which that pass
        copies, or, where the catalog holds none, the add is refused with
        404 (:meth:`_catalogs_entry`). Where the collections changed before
        the locks were taken (``carry.NotHeld``), the add lets go and takes
        them again, each pass copying the members as they resolved, not as
        a copy taken back left them. It goes round ``installer.TRIES`` times
        in all, then refuses with 409, in words that say to try again. A
        member that cannot be copied refuses the add in its words, and the
        folders this add made, which no other action could use while it
        held them, go with their index rows before it lets go; a folder the
        store held before stays as it was. Once every member is copied, the
        add lets go, then lists them all in one write: a copy it made stays
        whole in the store where that write fails. A write that no room or an
        input or output error stops refuses the add with 503, in words that
        name the group as its card does, say it could not be added now, and
        why, and that its layers are in the store but not yet listed in this
        dataflow (:func:`_written_now`, :data:`_KEPT_LAYERS_UNLISTED`): the
        next add of the group finds them there and lists them. Where SQLite
        refuses so the write of the dataflow's row, its updated date, which
        follows that list, the add answers 503 in words that say its layers
        are listed (:func:`_row_written_now`). A member with no folder in the
        store is made as an add of it alone makes it, once every copy is
        done, and listed in that one write with the others (``install_dataset``
        with *unlisted*), so no layer is listed while another is not: one
        whose make fails refuses the add in its words before any is listed.
        The collections their rows name are listed after them
        (:meth:`_list_collections_named`)."""
        from utk_curio.backend.app.datasets.domain.layer_group import group_base_title, sort_group_members
        from utk_curio.backend.app.datasets.install import carry
        from utk_curio.backend.app.datasets.install.installer import TRIES

        member_ids = self._layer_group_member_ids(dataflow_id, group_id)
        if not member_ids:
            raise DatasetCatalogError("Dataset not found", 404)
        members = [deepcopy(self._owner.get_dataset(member_id, dataflow_id=dataflow_id)) for member_id in member_ids]
        # The members whose folders the store held as they resolved.
        found = {member["id"] for member in members if self._store_holds(member)}
        refused: carry.NotHeld | None = None
        gone: set[str] = set()
        for _attempt in range(TRIES):
            # Each pass copies the members as they resolved: a copy that a
            # later member's refusal took back leaves its member as it was.
            trial = deepcopy(members)
            folders = {member["id"]: self._store_folder(member) for member in trial}
            try:
                gone = self._members_copied(trial, folders)
            except carry.NotHeld as error:
                refused, gone = error, set()
                continue
            if not gone:
                members = trial
                break
            refused = None
            for at, member in enumerate(members):
                if member["id"] not in gone:
                    continue
                if member["id"] not in found:
                    members[at] = self._catalogs_entry(member["id"], member.get("title") or member["id"])
                    continue
                members[at] = deepcopy(self._owner.get_dataset(member["id"], dataflow_id=dataflow_id))
                if not self._store_holds(members[at]):
                    found.discard(member["id"])
        else:
            if refused is not None:
                raise carry.TryAgain(refused.name)
            title = next(member.get("title") or member["id"] for member in members if member["id"] in gone)
            raise DatasetCatalogError(f"{title} could not be added: another action was changing it. Try again.", 409)
        copied = [member for member in members if folders[member["id"]] is not None]
        # A member with no folder in the store is made as an add of it alone
        # makes it, once the copies are done, and listed with them in the one
        # write below, so no layer is listed while another is not.
        added = copied + [self.install_dataset(dataflow_id, member["id"], unlisted=True)
                          for member in members if folders[member["id"]] is None]
        for item in added:
            self._keep_its_producer(item)
        refs = [self._ref_from_item(item) for item in added]
        ids = {ref["datasetId"] for ref in refs}
        if refs:
            # A list the dataflow cannot write now, as on a full disk, refuses
            # the add with 503, in words that name the group as its card
            # does, and keeps the copies whole in the store (``_written_now``);
            # so does a row SQLite cannot write now, the list written
            # (``_row_written_now``).
            title = group_base_title(sort_group_members(members), group_id)
            listed = f"The layers of {title} are listed in this dataflow"
            with _written_now(title, kept=_KEPT_LAYERS_UNLISTED), _row_written_now(listed):
                self.installed.mutate_refs(
                    dataflow_id, lambda current: [r for r in current if r.get("datasetId") not in ids] + refs,
                )
        for item in added:
            self._list_collections_named(dataflow_id, item["id"])
        # Return the group item so the response reflects the "all installed" state.
        return self._owner.get_dataset(group_id, dataflow_id=dataflow_id)

    def _members_copied(self, members: list[dict[str, Any]], folders: dict[str, Path | None]) -> set[str]:
        """Copy the layer group's *members* of the shared catalog into the
        account's store, *folders* their folders there by id, each as an add
        of it alone copies it, under the install lock of each member's
        folder and of each collection their rows name that the copies bring
        into the store (``carry.to_hold_from_catalog``), taken in their order
        by path and held until every copy is done
        (``installer.install_locks``). Each member the store holds already
        is looked at first under those locks (:meth:`_found_whole`), one
        that is there but not whole refusing the add: the ids of those gone
        are returned, nothing copied, for the add to look them up again
        after it lets go (:meth:`_install_layer_group`). A copy that fails
        takes back the folders this hold made, with their index rows, before
        the locks are let go, and refuses the add in its words, or, where
        the collections changed before the locks were taken, raises
        ``carry.NotHeld``, for the add to try again."""
        from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root
        from utk_curio.backend.app.datasets.install import carry
        from utk_curio.backend.app.datasets.install import copy as dataset_copy
        from utk_curio.backend.app.datasets.install.installer import install_locks

        user_key = self._paths._user_key()
        named: dict[Path, str] = {}
        for member in members:
            folder = folders[member["id"]]
            if folder is None:
                continue
            title = member.get("title") or member["id"]
            if member.get("origin") == "hub":
                named.update(dict.fromkeys(
                    carry.to_hold_from_catalog(folder.name, user_key, catalog_root() / folder.name), title,
                ))
            named[folder] = title
        made: list[Path] = []
        with install_locks(named) as held:
            gone = {
                member["id"] for member in members
                if folders[member["id"]] is not None and not self._found_whole(member, held=held)
            }
            if gone:
                return gone
            try:
                for member in members:
                    if member.get("origin") == "hub" and folders[member["id"]] is not None:
                        self._copy_from_catalog(member, under_the_lock=True, made=made, held=held)
            except Exception:
                dataset_copy.forget_placed(user_key, made)
                raise
        return set()

    def uninstall_dataset(
        self,
        dataflow_id: str,
        dataset_id: str,
        *,
        delete_orphaned_import: bool = True,
    ) -> dict[str, Any]:
        """Detach *dataset_id* from one dataflow.

        ``delete_orphaned_import`` controls the side effect below: when this was
        the LAST reference to an ``imported.*`` dataset, its account-store folder
        is deleted too, so "Remove from dataflow" on your own upload really does
        remove it rather than leaving an orphan nothing can reach.

        "Remove from all projects" passes ``False``. It walks every project and
        would otherwise hit exactly that last-reference case and silently delete
        the user's file - the opposite of what a detach-from-projects action
        promises, and the same accidental deletion the per-dataflow flow was
        criticised for.

        An editor the dataflow's owner invited removes the dataset from her
        dataflow as he deletes a node of it: his own change to the dataflow
        (:meth:`_uninstall_as_an_editor`), which deletes nothing in any store.

        The dataflow's row, its updated date, is written after its list.
        Where SQLite refuses it for no room or an input or output error, the
        list no longer holds the dataset, so the removal goes on, its upload
        deleted as above, and then answers 503 in words that say the dataset,
        or a layer group's layers, was removed, that the dataflow's updated
        date could not be written now, and SQLite's reason
        (:class:`RemovedNotDated`).
        """
        project, store_key = self.installed._dataflow_store(dataflow_id)
        if store_key != self._paths._user_key():
            return self._uninstall_as_an_editor(project, store_key, dataflow_id, dataset_id)
        # An OSM group id uninstalls every member layer.
        if is_layer_group_id(dataset_id):
            member_ids = self._layer_group_member_ids(dataflow_id, dataset_id)
            removed = False
            layer_not_dated: RemovedNotDated | None = None
            for member_id in member_ids:
                try:
                    self.uninstall_dataset(
                        dataflow_id,
                        member_id,
                        delete_orphaned_import=delete_orphaned_import,
                    )
                    removed = True
                except RemovedNotDated as exc:
                    # The layer is out of the list; its dataflow's date is not.
                    removed, layer_not_dated = True, layer_not_dated or exc
                except DatasetCatalogError:
                    # A layer that wasn't installed is fine during a group uninstall.
                    continue
            if not removed:
                raise DatasetCatalogError("Dataset is not installed in this dataflow", 404)
            if layer_not_dated is not None:
                raise RemovedNotDated(
                    "Its layers were removed from this dataflow, but the dataflow's updated date could not be "
                    f"written now: {layer_not_dated.reason}.", layer_not_dated.reason,
                ) from layer_not_dated
            return {"id": dataset_id, "installed": False}
        # For computed datasets, uninstall removes ONLY this dataflow's ref — the
        # account-store folder is retained. A computed dataset is an account-level
        # Data Catalog asset; uninstalling it from a project must leave it
        # installable again later. Permanently removing the account asset is a
        # separate explicit action (``delete_dataset``). The removed ref is
        # captured inside the section writer's lock (dev/82); a miss returns
        # ``None`` so nothing is written (and no timestamp bumps) before the 404.
        removed: list[dict[str, Any]] = []
        own = self._own_folder_of(store_key, dataset_id)

        def _drop(refs: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
            named = [ref for ref in refs if ref.get("datasetId") == dataset_id or ref.get("id") == dataset_id]
            if not named:
                return None
            # Every ref naming the dataset's own folder goes: one under another
            # id would keep the folder named in her dataflow. A ref an editor's
            # tab wrote pairing its id with another folder is no ref of it, and
            # that folder stays named.
            folders = {folder for folder in map(_ref_folder, named) if folder and own(folder)}
            # The ref removed names its own folder, else none (a legacy ref).
            removed.append(next((ref for ref in named if _ref_folder(ref) in folders), None)
                           or next((ref for ref in named if not _ref_folder(ref)), named[0]))
            return [ref for ref in refs if ref not in named and _ref_folder(ref) not in folders]

        # The list is written before the dataflow's row, its updated date:
        # where SQLite refuses the row for no room or an input or output
        # error, the dataset is out of the list all the same, so the removal
        # goes on, then answers 503 in words that say so (``RemovedNotDated``).
        from utk_curio.backend.app.projects.services import RowNotWrittenNow
        from utk_curio.backend.extensions import database_not_written_now

        not_dated: RowNotWrittenNow | None = None
        try:
            spec = self.installed.mutate_refs(dataflow_id, _drop)
        except RowNotWrittenNow as exc:
            spec, not_dated = {}, exc
        removed_ref = removed[0] if removed else None
        if removed_ref is None:
            raise DatasetCatalogError("Dataset is not installed in this dataflow", 404)
        if not own(_ref_folder(removed_ref)):
            removed_ref = None
        next_refs = (spec.get("dataflow") or {}).get("datasets") or []

        # For imported datasets, uninstalling must remove *all traces* — the
        # account-level store folder (manifest, data file, and counts sidecar all
        # live inside it), not just this dataflow's ref. Do this AFTER persisting
        # the ref removal so ``dataset_usage`` reflects it, then only delete when
        # no OTHER dataflow (or node binding) still references the dataset — a
        # dataset shared by another project must survive. A hosted guest's
        # removal takes the dataset out of their own copy of the dataflow alone,
        # and deletes nothing from the store every guest reads: another guest's
        # copy, which no usage counts, may list it.
        from utk_curio.backend.app.projects import visitor_copies

        if (
            delete_orphaned_import
            and removed_ref
            and self.user is not None
            and removed_ref.get("origin") not in ("computed", "source_node")
            and not visitor_copies.copies_for(self.user)
        ):
            dir_name = _ref_folder(removed_ref)
            if dir_name and dir_name.startswith("imported."):
                self._remove_orphaned_imported_store_dir(dataset_id, dir_name)

        if not_dated is not None:
            reason = database_not_written_now(not_dated)
            raise RemovedNotDated(
                f"The dataset was removed from this dataflow, but the dataflow's updated date could not be written "
                f"now: {reason}.", reason,
            ) from not_dated
        return {"datasets": next_refs}

    def _own_folder_of(self, store_key: str, dataset_id: str):
        """Whether a ref's folder is the dataset *dataset_id*'s own in the
        store *store_key*: the id the store gives the folder
        (``installed.folder_id``) is it. A ref with no folder, a legacy ref,
        is its own."""
        from utk_curio.backend.app.datasets.repositories import index as index_repo
        from utk_curio.backend.app.datasets.repositories.installed import folder_id

        rows = index_repo.safe_sync_rows_by_dir(store_key)
        return lambda folder: not folder or folder_id(store_key, str(folder), rows) == dataset_id

    def _uninstall_as_an_editor(
        self, project: Any, store_key: str, dataflow_id: str, dataset_id: str,
    ) -> dict[str, Any]:
        """An invited editor's Remove from project: the refs to *dataset_id*,
        each of its layers' for a layer group, leave the owner's dataflow as
        the editor's own change to it (``dataflow_docs.person``), as a node he
        deletes does. Nothing is deleted from the owner's store, nor from his:
        an upload of hers no other dataflow uses stays hers, though her own
        removal of it would delete it (:meth:`_remove_orphaned_imported_store_dir`)."""
        from utk_curio.backend.app.collaboration import dataflow_docs
        from utk_curio.backend.app.projects import storage as project_storage

        members = (
            set(self._layer_group_member_ids(dataflow_id, dataset_id))
            if is_layer_group_id(dataset_id) else {dataset_id}
        )
        removed: list[dict[str, Any]] = []

        def _drop(refs: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
            kept = [ref for ref in refs if not ({ref.get("datasetId"), ref.get("id")} & members)]
            if len(kept) == len(refs):
                return None
            removed.extend(ref for ref in refs if ref not in kept)
            return kept

        result = project_storage.mutate_dataflow_datasets(
            store_key, project.id, _drop,
            actor=dataflow_docs.person(self._paths._user_key(), "datasets"),
        )
        if result is None:
            raise DatasetCatalogError("Dataflow not found", 404)
        if not removed:
            raise DatasetCatalogError("Dataset is not installed in this dataflow", 404)
        spec, _changed = result
        return {"datasets": (spec.get("dataflow") or {}).get("datasets") or []}

    def _remove_orphaned_imported_store_dir(self, dataset_id: str, dir_name: str) -> None:
        """Delete an imported dataset's user-store folder when nothing else uses it.

        Best-effort: any failure (still-referenced, usage lookup error, or a
        locked file) leaves the folder in place and never fails the uninstall.
        Every project the user has counts as a user of the dataset (#176).

        Bindings and refs only. A node's source counts as usage everywhere else,
        but applying a dataset writes ``curio_data_path("<id>")`` into that
        source, so honouring it here meant the ordinary apply-then-uninstall
        flow never deleted anything: the folder survived, the Data Hub card
        survived, and the docstring above was simply false. The caller warns
        about code mentions before it gets here.

        Only the dataset's own folder goes (its store gives the folder its
        id), and its usage is by that folder: a ref an editor's tab wrote
        pairing its id with another folder neither keeps this one nor makes
        that one go."""
        user_key = self._paths._user_key()
        if not self._own_folder_of(user_key, dataset_id)(dir_name):
            return
        try:
            still_used = self._owner.dataset_usage(dataset_id, include_code_refs=False, dir_name=dir_name)
        except Exception:  # noqa: BLE001 – if usage can't be resolved, keep the folder
            return
        if still_used:
            return
        try:
            from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
            from utk_curio.backend.app.datasets.repositories import index as index_repo

            dest = dataset_dir(user_key, dir_name)
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            index_repo.safe_forget(user_key, dir_name)
        except Exception:  # noqa: BLE001
            pass

    def _visitor(self) -> str | None:
        """What a hosted guest's upload or download is named after in the
        store every guest reads (``visitor_copies.visitor_of``), so it lists
        for that guest alone; None for anyone else. A hosted guest whose
        sign-in neither the request nor its run knows is refused, rather than
        given a dataset every guest would list."""
        from utk_curio.backend.app.projects import visitor_copies

        if not visitor_copies.copies_for(self.user):
            return None
        visitor = visitor_copies.visitor_of(self._paths.sign_in)
        if visitor is None:
            raise DatasetCatalogError(
                "Curio could not tell which guest's visit this dataset belongs to, so it was not added.",
                403,
            )
        return visitor

    def _refuse_hosted_guest(self, action: str) -> None:
        """Refuse *action*, such as "delete datasets", to a hosted guest, with
        a 403 (``capabilities.catalog_entry_refusal``): every guest shares one
        account, whose dataset store every guest reads and whose list for all
        projects every guest's dataflows start with. Asked before anything is
        written; without ``--deploy`` the shared guest is the one local user,
        which may."""
        from utk_curio.backend.app.users.capabilities import catalog_entry_refusal

        refusal = catalog_entry_refusal(self.user, action)
        if refusal:
            raise DatasetCatalogError(refusal, 403)

    def _assert_can_manage_shared_catalog(self, verb: str) -> None:
        """Raise 403 unless the caller is an account that may write shared state.

        Separate from :meth:`_assert_is_publisher`, which asks "is this yours?".
        This asks the prior question: is the caller an identity ownership can be
        attributed to at all? Every guest sign-in resolves to one shared ``User``
        row, so for a guest the answer is no and no ownership check downstream
        can recover it.
        """
        from utk_curio.backend.app.users.capabilities import can_manage_shared_catalog

        if not can_manage_shared_catalog(self.user):
            raise DatasetCatalogError(
                f"Guest sessions share one account, so they cannot {verb} "
                f"datasets in the shared Data Catalog. Sign in to {verb}.",
                403,
            )

    def _assert_can_publish_to(self, dest: "Path", catalog_id: str) -> None:
        """Raise 403 when *dest* is already published by someone else.

        The publish path is derived from the dataset id, so two accounts can
        resolve to the same directory. Without this, publishing was an
        unauthenticated overwrite of whatever was already there: the reporter of
        #222 guessed a missing server-side check and this was it.

        A *free* destination is the normal case and passes. So does one this
        caller published -- republishing your own dataset is how an update is
        applied. Mirrors :meth:`_assert_is_publisher` deliberately, including
        failing closed on an unreadable manifest.
        """
        from utk_curio.backend.app.datasets.domain.manifest import (
            ManifestError,
            load_dataset_manifest_from_dir,
        )

        if not (dest / "manifest.json").is_file():
            # Nothing published here (or a leftover with no recorded owner):
            # there is no incumbent to protect.
            return
        caller = str(self.user) if self.user is not None else None
        try:
            publisher = load_dataset_manifest_from_dir(dest).publisher
        except (ManifestError, OSError, ValueError):
            # Present but unreadable -> the owner is unknowable, so fail closed
            # rather than let a truncated manifest become an overwrite vector.
            publisher = None
        if not caller or publisher != caller:
            raise DatasetCatalogError(
                f"'{catalog_id}' is already published by someone else. "
                f"Publish it under a different name, or ask its publisher to "
                f"update it.",
                403,
            )

    def _assert_is_publisher(self, catalog_dir: "Path", dataset_id: str) -> None:
        """Raise 403 unless the caller published *catalog_dir*.

        The shared catalog is a global tree; removal must be restricted to the
        recorded publisher (``str(user)`` at publish time). Manifests published
        without a user (factory seeds: ``publisher == "Data Catalog"``) are not
        removable through this API by a regular user. Fail closed on a
        missing/corrupt manifest.
        """
        from utk_curio.backend.app.datasets.domain.manifest import (
            ManifestError,
            load_dataset_manifest_from_dir,
        )

        # No manifest.json => not a properly published dataset (publish always
        # writes one), so there is no recorded owner to protect and nothing to
        # exfiltrate; skip the gate so corrupt/legacy leftovers stay removable.
        if not (catalog_dir / "manifest.json").is_file():
            return
        caller = str(self.user) if self.user is not None else None
        try:
            publisher = load_dataset_manifest_from_dir(catalog_dir).publisher
        except (ManifestError, OSError, ValueError):
            # Present but unreadable manifest is suspicious -> fail closed.
            publisher = None
        if not caller or publisher != caller:
            raise DatasetCatalogError(
                f"You can only unpublish or delete datasets you published "
                f"('{dataset_id}' was published by someone else).",
                403,
            )

    def _entry_the_caller_may_remove(self, dataset_id: str) -> "Path | None":
        """The folder of *dataset_id*'s entry in the Data Catalog, None when
        it has none, once the caller may remove it: a guest sign-in is refused
        with 403 (:meth:`_assert_can_manage_shared_catalog`), and so is a
        caller that did not publish it (:meth:`_assert_is_publisher`). An
        unpublish asks it first, and a delete asks it before anything of the
        dataset goes (:meth:`delete_dataset`)."""
        from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root

        # The Data Catalog's folder is never made ahead of a publish (a pip
        # install or a relocated catalog starts without one), so the scan is
        # guarded: no folder means the dataset is not published.
        catalog = catalog_root()
        catalog_dir: Path | None = None
        if catalog.is_dir():
            for d in catalog.iterdir():
                if not d.is_dir():
                    continue
                # The dir_name is typically <catalog_id>@<major>
                base = d.name.split("@")[0] if "@" in d.name else d.name
                if base == dataset_id or d.name == dataset_id:
                    catalog_dir = d
                    break
        if catalog_dir is None:
            return None

        # Account gate, ahead of the ownership gate rather than instead of it.
        # ``_assert_is_publisher`` skips a directory with no manifest so legacy
        # leftovers stay removable, and it compares ``str(user)``, the same
        # string for every shared guest. Both are right for a real account and
        # both are holes for the guest, so the guest is refused first (#222).
        #
        # After the lookup on purpose: a delete asks this too, so a gate before
        # it would stop the local guest (a Curio without ``--deploy``) deleting
        # a dataset of their own that was never published. A hosted guest's
        # delete is refused before it reaches here (``_refuse_hosted_guest``).
        self._assert_can_manage_shared_catalog("unpublish")

        # Ownership gate: only the account that published this dataset may
        # remove it from the shared catalog tree, else any account could delete
        # a dataset someone else published, and copy it into its own store
        # through the unpublish's copy step. The published manifest records
        # ``publisher=str(user)`` (see publish_dataset); compare against the
        # same expression. Fail closed if the manifest cannot be read.
        self._assert_is_publisher(catalog_dir, dataset_id)
        return catalog_dir

    def unpublish_dataset(
        self, dataset_id: str, *, dataflow_id: str | None = None, keep_own_copy: bool = True,
    ) -> dict[str, Any]:
        """Remove a dataset from the local Data Catalog directory.

        The dataset must exist in the committed catalog tree. Project refs keep
        ``imported`` / ``computed`` provenance; only ``publishedToHub`` is cleared.
        The user's store copy is left as it is when it is whole, its own
        manifest naming a data file in her folder that is there; else the
        entry is copied into her store first (:meth:`_keep_the_publishers_copy`).
        An unpublish whose copy of the dataset into her store is not whole
        afterwards, whatever stopped it, where her own copy was not whole,
        says so in words that say why, and leaves the entry and what was kept
        for it as they were. An entry that gives no copy, in a folder not
        named ``<id>@<major>``, with no manifest, with one that names another
        folder, or with no data file of its own, is unpublished with none; one
        whose manifest cannot be read is refused first
        (:meth:`_assert_is_publisher`). A delete whose copy could not be restored,
        which removes that copy next anyway, unpublishes with none
        (*keep_own_copy* false). The refs of the dataflow *dataflow_id* are
        cleared before the entry goes: a clear that cannot be written now, as
        on a full disk, answers 503 in words that say the dataset could not be
        unpublished now, and why, and leaves the entry for a later unpublish;
        any other failure of the clear is logged.
        """
        from utk_curio.backend.app.datasets.infrastructure.storage import DATASET_DIR_RE

        catalog_dir = self._entry_the_caller_may_remove(dataset_id)
        if catalog_dir is None:
            raise DatasetCatalogError(f"Dataset '{dataset_id}' is not in the Data Catalog", 404)

        # An entry in a folder named for a dataset (``<id>@<major>``) can give
        # the publisher a copy, and publishing kept its rows' files beside the
        # accounts' folders; one in a folder named otherwise has neither.
        named = DATASET_DIR_RE.match(catalog_dir.name) is not None

        # Before removing the catalog folder, ensure the user's own dataset store has
        # a copy so that the spec ref's dirName continues to resolve after unpublish.
        # This also preserves the manifest.json (and therefore the dataset title).
        if self.user is not None and keep_own_copy and named:
            self._keep_the_publishers_copy(catalog_dir)

        # Revert the spec.trill.json ref back to 'imported' origin so the dataset
        # keeps working from the user's store.  Keep dirName so the manifest (and
        # therefore the title) is still readable from the user's local copy.
        # Before the entry goes: a clear that cannot be written now, as on a
        # full disk, refuses the unpublish with the entry where it was, so a
        # later unpublish finds it and clears the refs; any other failure is
        # logged, and the entry goes.
        if dataflow_id:
            try:
                # Runs inside the section writer's lock (dev/82), by the
                # backend process that owns the dataflow, which the request
                # names in its query alone (:func:`clearing_published`).
                owner_calls.run(
                    owner_operations.clear_published, self._paths._user_key(), dataflow_id,
                    user_id=getattr(self.user, "id", None), dataset_id=dataset_id,
                )
            except Exception as exc:  # noqa: BLE001
                not_cleared = _refs_not_written_now(exc)
                if not_cleared is not None:
                    raise DatasetCatalogError(f"This dataset could not be unpublished now: {not_cleared}.", 503) from exc
                logger.warning("Could not mark %s unpublished in dataflow %s", dataset_id, dataflow_id, exc_info=True)

        # Remove the catalog directory tree, and what publishing kept for it
        # beside the accounts' folders; copies already added keep their own.
        shutil.rmtree(catalog_dir, ignore_errors=True)
        from utk_curio.backend.app.datasets.install import carry

        if named:
            carry.unpublish(catalog_dir.name)

        return {"id": dataset_id, "unpublished": True}

    def _keep_the_publishers_copy(self, catalog_dir: "Path") -> None:
        """The publisher's own copy of the published dataset in *catalog_dir*,
        a folder named ``<id>@<major>``, in her store, kept for the unpublish.

        An entry gives no copy when it holds no manifest, or one that does
        not load, that names another folder by its id and major, or that
        names a data file the entry does not hold: it is unpublished with
        none. Her copy is kept as it is when it is whole: its manifest loads
        and names a data file in her folder that is there, a later run's
        output among them. Else the entry is copied into her store first:
        her folder, when she has one, is set aside in her store, and goes
        once the copy is whole. A copy that is not whole afterwards, whatever
        stopped it, refuses the unpublish in words that say why, with 400
        where a manifest.json the copy reads or writes is past
        ``manifest.MAX_DATASET_MANIFEST_BYTES``, in the cap's words
        (:func:`_past_the_manifest_cap`), 409 where her folder of the
        accounts' folders is not hers yet, until the server's start hands it
        over, 503 where a read of the rows could not be made now, or no room
        or an input or output error stopped the copy
        (``carry.FilesNotCopied``), else 500, and leaves
        the entry, and her folder, as they were. So does a move that cannot
        set her folder aside, in words that say why: 503 where no room or an
        input or output error stopped it, else 500. Once her folder is whole, as
        found or as copied, what an earlier unpublish set aside of it and
        could not put back goes too.

        All of it, from the look at her copy on, is done under her folder's
        install lock, which each install of the dataset's output into it
        takes (``installer.output_install_lock``), and the install lock of
        each collection the entry's rows name that the copy brings into her
        store (``carry.to_hold_from_catalog``), all taken at once
        (``installer.install_locks``): another unpublish of the entry, or a
        play that installs the dataset's output, waits for it, and it waits
        for them. Where those collections changed before the locks were taken
        (``carry.NotHeld``), what it made goes, her folder is put back, and
        it lets go and tries again, ``installer.TRIES`` times in all, then
        refuses with 409, in words that say to try again
        (``carry.TryAgain``). A lock that cannot be taken, its file finding no
        room for one, refuses the unpublish in words that say why, before
        anything of hers is looked at."""
        import os
        import uuid

        from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
        from utk_curio.backend.app.datasets.install import carry
        from utk_curio.backend.app.datasets.install.installer import (
            TRIES,
            InstallerError,
            install_from_catalog_under_the_lock,
            install_locks,
        )

        entry = _gives_a_copy(catalog_dir)
        if entry is None:
            return
        dir_name = catalog_dir.name
        user_key = self._paths._user_key()
        own = dataset_dir(user_key, dir_name)
        name = entry.name or dir_name
        for _attempt in range(TRIES):
            named = {**dict.fromkeys(carry.to_hold_from_catalog(dir_name, user_key, catalog_dir), name), own: name}
            with install_locks(named) as held:
                if not _whole(own):
                    aside: Path | None = None
                    placed = False
                    try:
                        if own.exists() or own.is_symlink():
                            moved = own.with_name(f".{dir_name}.{uuid.uuid4().hex}{_ASIDE}")
                            try:
                                os.replace(own, moved)
                            except OSError as error:
                                # Her folder is not set aside, and stays as it
                                # was: the unpublish says why, with 503 where
                                # no room or an input or output error stopped
                                # the move (``carry.FilesNotCopied``).
                                raise carry.FilesNotCopied(name, error) from error
                            aside = moved
                        placed = True
                        install_from_catalog_under_the_lock(user_key, dir_name, held=held)
                        if not _whole(own):
                            raise carry.FilesNotCopied(name)
                    except Exception as exc:
                        if placed:
                            shutil.rmtree(own, ignore_errors=True)
                        if aside is not None:
                            _her_folder_back(aside, own)
                        if isinstance(exc, carry.NotHeld):
                            # Its collections changed before the locks were
                            # taken: they are read again, and it tries again.
                            continue
                        past_its_cap = _past_the_manifest_cap(exc)
                        words = (str(exc) if isinstance(exc, (carry.FilesNotCopied, InstallerError))
                                 else carry.files_not_copied(name, past_its_cap))
                        logger.warning("The publisher's copy of %s could not be made whole", dir_name,
                                       exc_info=True)
                        # 400 where a manifest.json is past its cap or nested
                        # too deep, as the copy refused it; 409 where her
                        # folder is not hers yet: asked again once the
                        # server's start hands it over, the copy is made;
                        # 503 where a read of the rows
                        # could not be made now, or the copy found no room.
                        # Any other 400 of the copy's stays a 500, as it was.
                        status = getattr(exc, "status", None)
                        if past_its_cap is not None:
                            status = 400
                        elif status not in (409, 503):
                            status = 500
                        raise DatasetCatalogError(words, status) from exc
                # Her folder is whole: what this unpublish set aside of it goes,
                # and what an earlier one could not put back (:func:`_her_folder_back`).
                _drop_beside(own.parent, f".{dir_name}.", _ASIDE)
                return
        raise carry.TryAgain(name)

    def _refuse_a_delete(self, dataset_id: str) -> None:
        """Refuse a delete of *dataset_id* by who asks and what it names,
        before its entry in the Data Catalog is looked at: 401 with no
        account, 403 for a hosted guest (:meth:`_refuse_hosted_guest`), 404
        for a layer group (:meth:`_refuse_a_layer_group`)."""
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        self._refuse_hosted_guest("delete datasets")
        self._refuse_a_layer_group(dataset_id, "delete")

    def may_delete(self, dataset_id: str) -> bool:
        """Whether *dataset_id* is a dataset of the caller's own store that a
        delete of theirs would remove (:meth:`delete_dataset`, whose own
        checks these are). No for no account, for a hosted guest, whose
        account every guest shares, for a dataset in someone else's store,
        which an invited editor reads through a dataflow, and for one the
        Data Catalog has from someone else, every dataset Curio ships among
        them, whether or not the account has a copy of it. Only such a
        dataset takes files a run adds for good: whoever cannot delete them
        would fill an account with what nobody there can take out."""
        try:
            self._refuse_a_delete(dataset_id)
            self._entry_the_caller_may_remove(dataset_id)
        except DatasetCatalogError:
            return False
        return bool(_store_folders_of(self._paths._user_key(), dataset_id))

    def delete_dataset(self, dataset_id: str) -> dict[str, Any]:
        """Permanently remove an account-level dataset from the user's catalog.

        The single path that deletes the account asset (uninstall keeps it).
        Cascades: remove the dataset's ref from every dataflow that references
        it, then unpublish from the hub if published, then delete the
        account-store folder.
        A hosted guest is refused (:meth:`_refuse_hosted_guest`). So is an
        account whose folder the server's start has not handed to its system
        account yet (``media_dirs.handed_over``), with 409, in words that say
        so, before anything goes: what Curio made of a collection's files in
        that folder goes with the dataset (``media_dirs.forget_media``), and
        no sweep removes it once the dataset is gone. So is a delete the
        unpublish would refuse, of a dataset whose entry in the Data Catalog
        the caller may not remove, with 403 (:meth:`_entry_the_caller_may_remove`).
        Then those files go, before the dataset's folder, its row and its
        entry, where her store holds the dataset or the caller may remove its
        entry. A removal of them that raises, or that leaves a file in place
        (``media_dirs.forget_media``), keeps the dataset whole, and the delete
        answers 503 (:data:`MEDIA_NOT_REMOVED`;
        ``test_a_delete_whose_removal_of_what_curio_made_fails_partway_keeps_the_collection_whole_and_says_so``,
        ``test_a_delete_whose_removal_leaves_a_file_in_place_keeps_the_collection_whole``);
        a later delete takes what of them went already as removed. A media
        folder that removal finds not handed over, the look above having met
        an open that cannot be made now, answers 409 in the words above
        (``test_a_delete_whose_look_cannot_be_made_now_answers_409_for_a_folder_not_handed_over``).
        A delete of an id her store does not hold, with no entry the caller
        may remove, leaves those files, and answers 404 when no dataflow of
        hers names it either
        (``test_a_delete_of_an_id_her_store_does_not_hold_answers_404_and_removes_nothing``).
        Once its folder has gone, the delete removes again, under its
        folders' install locks, what was made from its files until then, so
        an install that waits for those locks makes its files after it
        (``test_a_delete_removes_what_curio_made_again_under_the_install_lock``);
        a failure of that second removal is logged.
        Where the delete leaves a folder her store held as it began
        (``failedDirs``, with 200), what Curio made from its files went first
        (``test_a_delete_that_cannot_take_the_install_lock_leaves_her_folder_and_names_it``).
        A layer group's id names no dataset: a delete of it answers 404 in
        words that name each of its layers in the account's own store
        folders, and deletes nothing (:meth:`_refuse_a_layer_group`).
        The refs go before the entry: a dataflow whose refs to it cannot be
        stripped now, as on a full disk
        (``owner_operations.REFS_NOT_WRITTEN_NOW``), stops the delete before
        its entry and its folder go: it answers 503 in words that say the
        dataset was not deleted, and why, and a later delete strips what is
        left; any other failure of a strip is logged, and the delete goes on.
        """
        self._refuse_a_delete(dataset_id)
        from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
        from utk_curio.backend.app.discovery.infrastructure import media_dirs

        user_key = self._paths._user_key()
        if not media_dirs.handed_over(user_key):
            raise DatasetCatalogError(f"This dataset cannot be deleted now: {media_dirs.HANDING_OVER}.", 409)
        # A delete the unpublish below would refuse (403) is refused here,
        # before anything of the dataset goes.
        entry = self._entry_the_caller_may_remove(dataset_id)
        # Her store's folders of it, read before the first removal; step 3
        # reads them again, after the unpublish.
        own = _store_folders_of(user_key, dataset_id)
        # A collection's thumbnails, cached bucket files and derived frames go
        # first, where her store holds the dataset or the caller may remove
        # its entry; the files in its source stay. When they cannot go,
        # forget_media raises before the rest of the dataset is touched, and
        # a later delete tries again.
        from utk_curio.backend.app.common.safe_paths import PathTraversalError
        from utk_curio.sandbox.isolation import exec_folders

        try:
            if own or entry is not None:
                media_dirs.forget_media(user_key, dataset_id)
        except PathTraversalError:
            pass  # a name no dataset has, so Curio made nothing from one: the delete finds nothing
        except exec_folders.NotHandedOver as exc:
            raise DatasetCatalogError(f"This dataset cannot be deleted now: {media_dirs.HANDING_OVER}.", 409) from exc
        except Exception as exc:  # noqa: BLE001 - nothing of the dataset went
            logger.warning("Could not remove media made from %s", dataset_id, exc_info=True)
            raise DatasetCatalogError(MEDIA_NOT_REMOVED, 503) from exc
        # The nodes whose saved output it holds, read before its folder goes.
        producers = _computed_producers(user_key, dataset_id)

        # 1. Remove the dataset's references from every dataflow that holds any
        #    (#176) — both the ``dataflow.datasets`` ref and node-level
        #    ``metadata.datasetRefs`` bindings — so no project is left pointing
        #    at a deleted asset. First: a dataflow whose refs cannot be
        #    stripped now stops the delete before its entry and its folder go.
        removed_from: list[str] = []
        not_stripped: str | None = None
        try:
            usages = self._owner.dataset_usage(dataset_id)
        except Exception:  # noqa: BLE001 – best-effort; still delete the asset
            usages = []
        for usage in usages:
            df_id = usage.get("dataflowId") if isinstance(usage, dict) else None
            if not df_id:
                continue
            # Per-dataflow isolation: one unreadable spec must not abort the
            # cascade for the others. Each is written by the backend process
            # that owns the dataflow.
            try:
                if owner_calls.run(owner_operations.remove_references, user_key, df_id,
                                   user_id=self.user.id, dataset_id=dataset_id):
                    removed_from.append(df_id)
            except Exception as exc:  # noqa: BLE001
                not_stripped = not_stripped or _refs_not_written_now(exc)
                logger.warning(
                    "Could not strip references to %s from dataflow %s",
                    dataset_id, df_id, exc_info=True,
                )
        # A dataflow whose refs could not be stripped now, as on a full disk,
        # keeps the dataset: its entry and its folder stay for a later delete,
        # which strips what is left, so no dataflow is left naming a dataset
        # that is gone.
        if not_stripped is not None:
            raise DatasetCatalogError(
                f"This dataset was not deleted: a dataflow that lists it could not be changed now: {not_stripped}.",
                503,
            )

        # 2. Unpublish from the hub if a committed catalog copy exists. Best-effort:
        # unpublish restores the manifest into the store, which step 3 then removes.
        # An entry it removed is what this delete did, when nothing else is.
        unpublished = False
        try:
            self.unpublish_dataset(dataset_id)
            unpublished = True
        except DatasetCatalogError as exc:
            # A 403 (caller is not the publisher), which the check before
            # anything went refuses already (:meth:`_entry_the_caller_may_remove`),
            # must abort the whole delete: otherwise a non-owner would fall
            # through to the store-delete step below. A 404 (not published /
            # not in the shared catalog, e.g. a purely computed account asset)
            # is expected: there is nothing to unpublish, so continue to the
            # account-store delete.
            if getattr(exc, "status", 400) == 403:
                raise
            if getattr(exc, "status", 400) != 404:
                # The store's copy could not be restored, and step 3 removes it
                # anyway: the catalog's entry goes without it.
                with contextlib.suppress(DatasetCatalogError):
                    self.unpublish_dataset(dataset_id, keep_own_copy=False)
                    unpublished = True

        # 3. Delete the account-store folder(s) for this dataset id — and
        #    VERIFY: ``rmtree(ignore_errors=True)`` can leave a locked/mmapped
        #    file behind (common on Windows) while reporting nothing, which
        #    used to surface as a hardcoded success and a reappearing row (#173).
        #    A saved output's records of the runs' folders its rows name are
        #    read first: the folders go with it once nothing else names them,
        #    or wait for the sweep of old runs' folders when its records cannot
        #    all be read now, as the log says.
        #    All of it under the install lock of each of its folders, which an
        #    install or an unpublish of the dataset into her store holds while
        #    it makes, replaces or puts back the folder: each such action ends
        #    before the delete removes the folder, or waits for the delete.
        from utk_curio.backend.app.datasets.install import media_records
        from utk_curio.backend.app.datasets.install.installer import install_locks

        deleted_any = False
        failed_dirs: list[str] = []
        # None once a record cannot be read: which folders they name is not known.
        recorded: set[str] | None = set()
        own = _store_folders_of(user_key, dataset_id)
        with contextlib.ExitStack() as held:
            try:
                held.enter_context(install_locks(dict.fromkeys(
                    [*own, *_folders_set_aside(user_key, dataset_id)], dataset_id,
                )))
            except DatasetCatalogError:
                # A lock whose file found no room, logged: her folders stay
                # as they are, each named as one the delete left.
                failed_dirs = [dataset_root.name for dataset_root in own]
            else:
                for dataset_root in own:
                    named = media_records.recorded_folders(dataset_root)
                    recorded = None if named is None or recorded is None else recorded | named
                    shutil.rmtree(dataset_root, ignore_errors=True)
                    if dataset_root.exists():
                        # One retry for transient locks, then report honestly.
                        shutil.rmtree(dataset_root, ignore_errors=True)
                    if dataset_root.exists():
                        logger.warning(
                            "delete_dataset left files behind in %s (locked?)",
                            dataset_root.name,
                        )
                        failed_dirs.append(dataset_root.name)
                        # Row deliberately kept: the dir is still on disk, so the
                        # catalog should keep listing it rather than hide a dataset
                        # whose files remain (#173 reported the opposite as a bug).
                    else:
                        deleted_any = True
                        from utk_curio.backend.app.datasets.repositories import (
                            index as index_repo,
                        )

                        index_repo.safe_forget(user_key, dataset_root.name)
                # And what an unpublish set aside of its folders and could not
                # put back (:func:`_her_folder_back`).
                _drop_beside(user_datasets_dir(user_key), f".{dataset_id}@", _ASIDE)
                if deleted_any:
                    # What a request made from its files while the delete ran,
                    # now that its folder has gone, still under the install
                    # locks: an install of the dataset into her store that
                    # waits for them makes its files after this removal. The
                    # rest went first.
                    try:
                        media_dirs.forget_media(user_key, dataset_id)
                    except Exception:  # noqa: BLE001 - the dataset itself is gone
                        logger.warning("Could not remove media made from %s", dataset_id, exc_info=True)

        if deleted_any:
            # A node's saved output goes with the dataflow's record of it and
            # what its runs kept, so the node opens with no result until it
            # runs again (``projects/services.forget_saved_output``).
            from utk_curio.backend.app.projects.services import forget_saved_output

            for dataflow_id, node_id in producers:
                try:
                    forget_saved_output(self.user, dataflow_id, node_id)
                except Exception:  # noqa: BLE001 - the dataset itself is gone
                    logger.warning(
                        "Could not forget the result of node %s in dataflow %s",
                        node_id, dataflow_id, exc_info=True,
                    )
            # The runs' folders it recorded, once no kept output and no other
            # saved output of the account names them: a play of a canvas not
            # saved yet kept no output, so its saved output alone named them.
            # When its records could not all be read, those folders are left
            # to the sweep of old runs' folders (``kept.sweep_kept_media``).
            from utk_curio.backend.app.runs import kept

            if recorded is None:
                logger.warning(
                    "The runs' folders %s recorded are left to the sweep of old runs' folders: its records could "
                    "not all be read now", dataset_id,
                )
            else:
                try:
                    kept.forget_unnamed_media(user_key, recorded)
                except Exception:  # noqa: BLE001 - the dataset itself is gone
                    logger.warning("Could not remove the runs' folders %s recorded", dataset_id, exc_info=True)

        if not deleted_any and not failed_dirs and not removed_from and not unpublished:
            raise DatasetCatalogError(
                f"Dataset '{dataset_id}' was not found in your catalog", 404
            )

        # HTTP stays 200 even on partial failure: the unpublish and ref strips
        # above already committed — a 5xx would falsely imply nothing happened.
        # Of a folder failedDirs names that her store held as the delete
        # began, what Curio made from its files went first
        # (test_a_delete_that_cannot_take_the_install_lock_leaves_her_folder_and_names_it).
        return {
            "id": dataset_id,
            "deleted": not failed_dirs,
            "removedFrom": removed_from,
            "failedDirs": failed_dirs,
        }

    def _refuse_a_layer_group(self, dataset_id: str, asked: str) -> None:
        """Refuse what *asked* says, "delete" (:meth:`delete_dataset`) or "ask
        the usage of" (``GET /api/datasets/<id>/usage``), of *dataset_id* when
        it is the id of a layer group with layers in the account's own store
        folders (``imported.``, ``computed.``), which a request of each one's
        own id answers, as the Data Catalog drawer's Delete and usage list on
        the group's card ask them: with 404, in words that name each of those
        layers, to *asked* each by its own id
        (``test_a_delete_of_a_layer_groups_id_names_its_layers_and_deletes_nothing``,
        ``test_a_usage_read_of_a_layer_groups_id_names_its_layers_as_its_delete_does``).
        A layer group's id names no dataset of the store. A group with no
        such layer, a group Curio ships among them, goes on as any id does
        (``test_a_delete_of_a_shipped_layer_groups_id_answers_as_any_id_her_store_does_not_hold``)."""
        if not is_layer_group_id(dataset_id):
            return
        listed = self._owner.list_catalog(dataflow_id=None, include_hub=True, consumer_counts=False)["items"]
        layers = [
            item["id"] for item in listed
            if item.get("groupId") == dataset_id and item.get("id")
            and account_folder_origin(item.get("dirName")) is not None
        ]
        if layers:
            raise DatasetCatalogError(
                f"{dataset_id} names a group of layers, not a dataset: "
                f"{asked} each of its layers by its own id: {', '.join(layers)}.",
                404,
            )

    def _ref_from_item(self, item: dict[str, Any]) -> dict[str, Any]:
        origin = item.get("origin")
        dir_name = item.get("dirName")

        # Folder-based datasets (hub OR imported): store only the link to the
        # dataset folder.  All metadata is authoritative in manifest.json.
        if dir_name:
            return {
                "datasetId": item["id"],
                "dirName": dir_name,
                "origin": origin or "imported",
                "producerNodeId": item.get("producerNodeId"),
                "consumerNodeIds": item.get("consumerNodeIds") or [],
                "installedAt": iso_from_timestamp(),
            }

        # Legacy datasets without a folder (computed, source_node, or old
        # imported files): keep a fat ref because there is no manifest to
        # hydrate from at read time.
        ref_origin = origin if origin in {"computed", "source_node"} else "imported"
        return {
            "datasetId": item["id"],
            "title": item.get("title") or "Dataset",
            "description": item.get("description") or "",
            "origin": ref_origin,
            "sourceOrigin": origin,
            "uri": item.get("uri") or "",
            "path": item.get("path"),
            "dirName": dir_name,
            "format": item.get("format") or "csv",
            "sizeBytes": item.get("sizeBytes"),
            "rowCount": item.get("rowCount"),
            "featureCount": item.get("featureCount"),
            "producerNodeId": item.get("producerNodeId"),
            "consumerNodeIds": item.get("consumerNodeIds") or [],
            "sourceLabel": item.get("sourceLabel") or "",
            "license": item.get("license"),
            "tags": item.get("tags") or [],
            "updatedAt": item.get("updatedAt") or iso_from_timestamp(),
            "installedAt": iso_from_timestamp(),
        }


def _resolve_computed_install_title(
    item: dict[str, Any], node_title: str | None, user_key: str | None
) -> str | None:
    """Resolve the title for a (re)installed computed dataset.

    Precedence — the raw generated filename is *never* used as a title:
      1. an explicit node label supplied by the client (``node_title``), which
         is how the producing node's name survives publish → uninstall →
         reinstall (the original manifest is gone by then);
      2. the name on a still-present on-disk manifest (e.g. a user-store copy
         preserved across unpublish), when it isn't just the filename;
      3. the item's own ``title``, when it isn't the generated filename;
      4. the store-folder name with the dataflow segment stripped
         (``display_folder_name`` — never the raw namespaced dirName, which
         would leak the dataflow UUID into the title);
      5. ``None`` — the installer then derives a filename-based title, which the
         frontend renders as ``dirName`` via ``datasetDisplayTitle``.
    """
    file_name = (item.get("fileName") or "").strip()

    def _usable(value: str | None) -> str | None:
        candidate = (value or "").strip()
        if not candidate:
            return None
        # A value equal to the generated filename is not a real node name.
        if file_name and candidate == file_name:
            return None
        return candidate

    # 1. Explicit node label resolved by the client.
    explicit = _usable(node_title)
    if explicit:
        return explicit

    item_id = (item.get("id") or "").strip()
    dir_name = item.get("dirName") or (
        f"{item_id}@1" if item_id.startswith("computed.") else None
    )

    # 2. Name on a preserved on-disk manifest.
    if user_key and dir_name:
        try:
            from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
            from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

            dest = dataset_dir(user_key, dir_name)
            if dest.exists():
                manifest_name = _usable(load_dataset_manifest(dest).name)
                if manifest_name:
                    return manifest_name
        except Exception:  # noqa: BLE001 – fall through to the next candidate
            pass

    # 3. The item's own title (skipped when it is the generated filename).
    own_title = _usable(item.get("title"))
    if own_title:
        return own_title

    # 4. Store-folder name (dataflow segment stripped); 5. None.
    if dir_name:
        from utk_curio.backend.app.datasets.install.installer import display_folder_name

        return display_folder_name(dir_name)
    return None


#: The end of the names a publish that replaces a published entry keeps its
#: manifest and its ``data`` folder under, beside the entry, until it is
#: whole (:func:`_set_aside`).
_SET_ASIDE = ".earlier"

#: The end of the name an unpublish sets the publisher's folder aside under,
#: beside it, while it copies the entry in its place
#: (:meth:`CatalogMutations._keep_the_publishers_copy`).
_ASIDE = ".aside"


def _set_aside(dest: Path) -> tuple[Path | None, Path | None]:
    """What a publish replaces in the shared catalog's entry *dest*, kept
    beside it until the publish is whole (:func:`_drop_set_aside`) or put
    back where it fails (:func:`_put_back`): a second name of its manifest,
    None for a first publish, whose ``data`` folder is emptied instead, and
    its ``data`` folder, moved aside, None where there is none to keep."""
    import os
    import uuid

    named = f".{dest.name}.{uuid.uuid4().hex[:8]}"
    manifest = dest.with_name(f"{named}.manifest{_SET_ASIDE}")
    try:
        os.link(dest / "manifest.json", manifest)
    except FileNotFoundError:
        shutil.rmtree(dest / "data", ignore_errors=True)
        return None, None  # a first publish
    data = dest / "data"
    if not data.is_dir():
        return manifest, None
    aside = dest.with_name(f"{named}{_SET_ASIDE}")
    try:
        os.replace(data, aside)
    except OSError:
        manifest.unlink(missing_ok=True)
        raise
    return manifest, aside


def _put_back(dest: Path, earlier: tuple[Path | None, Path | None]) -> None:
    """The shared catalog's entry *dest* as a publish found it, *earlier*
    (:func:`_set_aside`): removed after a first publish, else its ``data``
    folder and its manifest put back in place of the publish's. What cannot
    be put back is logged, and stays as the publish left it."""
    import os

    manifest, aside = earlier
    try:
        if manifest is None:
            shutil.rmtree(dest, ignore_errors=True)
            return
        shutil.rmtree(dest / "data", ignore_errors=True)
        if aside is not None:
            os.replace(aside, dest / "data")
        os.replace(manifest, dest / "manifest.json")
        # Still there where the manifest was not replaced yet: the rename did nothing.
        manifest.unlink(missing_ok=True)
    except OSError:
        logger.warning("The entry %s could not be put back as it was", dest.name, exc_info=True)


def _drop_set_aside(dest: Path) -> None:
    """Remove what publishes of the shared catalog's entry *dest* set aside
    beside it (:func:`_set_aside`), once one is whole."""
    _drop_beside(dest.parent, f".{dest.name}.", _SET_ASIDE)


def _drop_beside(folder: Path, start: str, end: str) -> None:
    """Remove what was set aside in *folder*: each name in it that starts
    with *start* and ends with *end*, a folder with what it holds, and a
    file or a link alone. What cannot be removed is logged, and stays: the
    request that set it aside, or found it, has its answer already."""
    of = start.strip(".@")
    try:
        aside = [path for path in folder.iterdir()
                 if path.name.startswith(start) and path.name.endswith(end)] if folder.is_dir() else []
    except OSError:
        logger.warning("What was set aside of %s could not be removed", of, exc_info=True)
        return
    for path in aside:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            logger.warning("What was set aside of %s could not be removed", of, exc_info=True)


def _folders_set_aside(user_key: str, dataset_id: str) -> list[Path]:
    """The folders of *dataset_id* in the store of the account *user_key*
    that what an unpublish set aside and could not put back belongs to
    (:func:`_her_folder_back`), whether the folder is there or not: a name
    ``.<id>@<major>.<hex>.aside`` belongs to the folder ``<id>@<major>``."""
    from utk_curio.backend.app.common.safe_paths import PathTraversalError
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir

    store = user_datasets_dir(user_key)
    start = f".{dataset_id}@"
    try:
        names = [path.name for path in store.iterdir()] if store.is_dir() else []
    except OSError:
        return []  # the delete's own look at what was set aside logs it
    folders: set[Path] = set()
    for name in names:
        if not (name.startswith(start) and name.endswith(_ASIDE)):
            continue
        try:
            folders.add(dataset_dir(user_key, f"{dataset_id}@{name[len(start):].split('.', 1)[0]}"))
        except (ValueError, PathTraversalError):
            continue
    return sorted(folders)


def _gives_a_copy(catalog_dir: Path):
    """The manifest of the shared catalog's entry *catalog_dir* when it gives
    its publisher a copy: one that loads, names the entry's own folder by its
    id and major, and names a data file the entry holds; None otherwise
    (:meth:`CatalogMutations._keep_the_publishers_copy`)."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest

    try:
        manifest = load_dataset_manifest(catalog_dir)
        data = catalog_dir / manifest.data_file
        holds = data.is_file() and data.resolve().is_relative_to(catalog_dir.resolve())
    except (ManifestError, OSError, ValueError):
        return None
    return manifest if holds else None


def _past_the_manifest_cap(error: BaseException) -> BaseException | None:
    """The refusal of a manifest.json past
    ``manifest.MAX_DATASET_MANIFEST_BYTES`` (``manifest.ManifestTooLarge``),
    or nested deeper than Curio reads or writes it
    (``manifest.ManifestTooDeep``), that stopped a copy: *error* itself, or
    an error it was raised from, as the installer raises its refusal from
    carry's, and carry's from the manifest's
    (``installer._install_from_catalog``, ``carry.into_account``); None
    where none did."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestTooDeep, ManifestTooLarge

    seen: set[int] = set()
    cause: BaseException | None = error
    while cause is not None and id(cause) not in seen:
        if isinstance(cause, (ManifestTooLarge, ManifestTooDeep)):
            return cause
        seen.add(id(cause))
        cause = cause.__cause__
    return None


def _looked_at(folder: Path, title: str) -> bool:
    """Whether the store folder *folder* of the dataset *title*, looked at
    under its install lock (``CatalogMutations._found_whole``), is there and
    whole: False where it is not there. One that is there but not whole
    refuses the add with 409, in words that say the store's copy of it is
    not whole."""
    import os

    if not os.path.lexists(folder):
        return False
    if _whole(folder):
        return True
    raise DatasetCatalogError(f"{title} could not be added: your store's copy of it is not whole.", 409)


def _whole(folder: Path) -> bool:
    """Whether the dataset folder *folder* is whole: its manifest loads and
    names a data file in the folder that is there."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest

    try:
        data = folder / load_dataset_manifest(folder).data_file
        return data.is_file() and data.resolve().is_relative_to(folder.resolve())
    except (ManifestError, OSError, ValueError):
        return False


def _her_folder_back(aside: Path, own: Path) -> None:
    """The publisher's folder, set aside as *aside* while an unpublish copied
    the entry into its place *own*, put back
    (:meth:`CatalogMutations._keep_the_publishers_copy`). One that cannot be
    put back is logged, and stays set aside in her store until a later
    unpublish's copy is whole or her delete of the dataset."""
    import os

    try:
        os.replace(aside, own)
    except OSError:
        logger.warning("The publisher's folder %s could not be put back", own.name, exc_info=True)
