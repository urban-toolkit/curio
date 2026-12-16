"""Sidecar metadata and row/feature counting for dataset files."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from utk_curio.common import json_zlib

logger = logging.getLogger(__name__)

#: GeoJSON is counted by parsing the whole document, and JSON by reading its
#: bytes whole (``json_bytes.json_items``), so a file above this size is left
#: uncounted rather than loaded into memory. CSV streams and has no such
#: bound. A dict or list output's ``.json.zlib`` is read as at most this much
#: JSON (:func:`json_zlib_bytes`). The size is the one every read of such a
#: file in a server reads with (``json_zlib.MAX_JSON_BYTES``).
MAX_PARSED_COUNT_BYTES = json_zlib.MAX_JSON_BYTES

#: The formats whose rows the read ``dataset.count`` counts
#: (``sandbox/reads/counts.py``).
COUNTED_FORMATS = frozenset({"csv", "json", "geojson"})

#: A ``.json.zlib`` file holds more JSON than :data:`MAX_PARSED_COUNT_BYTES`
#: (``common/json_zlib.py``). ``limit`` names that size in words.
JsonTooLarge = json_zlib.JsonTooLarge


def json_zlib_bytes(path: Path) -> bytes:
    """The JSON the ``.json.zlib`` file at *path* holds, as a dict or list
    output is kept: decompressed a part at a time, up to
    :data:`MAX_PARSED_COUNT_BYTES` of it, read when it is called
    (``json_zlib.decompressed``). A file that holds more raises
    :class:`JsonTooLarge` once that much is decompressed, and one whose
    compressed data is cut short or is not zlib's raises ``zlib.error``. A
    dataset's row count, and a dict or list output's publish, install and
    Export, read such a file through this; its preview, and the zip of an
    output's parts and of a layer group's JSON layers, read them with the
    same limit (``preview._json_page``, ``bundle_export``)."""
    return json_zlib.decompressed(path, MAX_PARSED_COUNT_BYTES)


class NotCountedNow(Exception):
    """The read that counts a dataset's rows could not be made now: the
    sandbox could not be asked, or refused it as a read that cannot be made
    now (``reads.not_made_now``), but for a read that ran out of memory
    (``reads.ran_out_of_memory``). The count can be asked again later, as a
    listing asks it at the next (:func:`count_and_keep`, :func:`count_once`)."""


def counted(path: Path, fmt: str, *, account) -> tuple[int | None, int | None]:
    """``(row_count, feature_count)`` of the dataset file *path* of the
    format *fmt*, counted by the read ``dataset.count``
    (``sandbox/reads/counts.py``), made for *account* as ``reads.read``
    makes it: a CSV file's rows, its header left out; a JSON file's rows; a
    GeoJSON file's features. A JSON or GeoJSON file past
    :data:`MAX_PARSED_COUNT_BYTES` is not read, nor is a file of another
    format: ``(None, None)``. A file the read cannot count is ``(None,
    None)`` too, and the log says why, in words that say so of a file that
    is not UTF-8, and so is a file whose read ran out of memory
    (``reads.ran_out_of_memory``) or ended without a result
    (``reads.ended_without_a_result``). Raises :class:`NotCountedNow` for
    any other read that could not be made now."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadRefused

    if fmt not in COUNTED_FORMATS:
        return None, None
    try:
        if fmt in ("json", "geojson") and path.stat().st_size > MAX_PARSED_COUNT_BYTES:
            return None, None
        answer = reads.read(
            "dataset.count", [path], {"format": fmt, "maxJsonBytes": MAX_PARSED_COUNT_BYTES}, account=account,
        )
    except SandboxTransportError as exc:
        raise NotCountedNow(str(exc)) from exc
    except ReadRefused as exc:
        if reads.not_made_now(exc) and not reads.ran_out_of_memory(exc):
            raise NotCountedNow(str(exc)) from exc
        if exc.code == "not-utf-8":
            # Imports are transcoded to UTF-8 on the way in (#280), so this is now
            # a file that arrived some other way. Warn rather than debug: a dataset
            # with no row count and no stated reason is what sent #280's reporter
            # looking at the wrong thing.
            logger.warning(
                "Could not count rows/features for %s (format=%s): it is not UTF-8 "
                "(%s). Re-import it so it is normalised on the way in.",
                path,
                fmt,
                exc,
            )
            return None, None
        logger.warning("Could not count rows/features for %s (format=%s): %s", path, fmt, exc)
        return None, None
    except Exception:
        logger.warning(
            "Could not count rows/features for %s (format=%s); returning None",
            path,
            fmt,
            exc_info=True,
        )
        return None, None
    rows, features = _counts_in(answer)
    if fmt == "json" and rows is None:
        logger.warning("Could not count rows for %s (format=json): it holds no JSON it can count", path)
    return rows, features


def _counts_in(answer) -> tuple[int | None, int | None]:
    """``(rows, features)`` of the answer of ``dataset.count``, each a
    count of zero or more, else None."""
    answer = answer if isinstance(answer, dict) else {}
    return tuple(  # type: ignore[return-value]
        value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
        for value in (answer.get("rows"), answer.get("features"))
    )


def count_file(path: Path, fmt: str, *, account) -> tuple[int | None, int | None]:
    """``(row_count, feature_count)`` for a local dataset file, as
    :func:`counted` counts it for *account*; ``(None, None)`` for a read
    that could not be made now, which the log names. For CSV the header row
    is excluded from the count. For GeoJSON only the feature array length
    is returned as feature_count."""
    try:
        return counted(path, fmt, account=account)
    except NotCountedNow as exc:
        logger.warning("Could not count rows/features for %s (format=%s) now: %s", path, fmt, exc)
        return None, None


def count_once(path: Path, fmt: str, *, account) -> tuple[int | None, int | None] | None:
    """Count the rows of the file *path* of Workspace data, of the format
    *fmt* (:func:`counted`, made for *account*), and keep the counts in its
    sidecar (:func:`write_file_meta`), which its listing reads from then on
    in place of counting the file again
    (``LocalDatasetRepository.list_items``): ``(row_count, feature_count)``,
    each None where the file gives none. None, and no sidecar written, for a
    count whose read could not be made now (:class:`NotCountedNow`), so the
    next listing counts the file again. A folder of Workspace data is no
    folder of an account's store, which an install, a delete or a start's
    drop makes or removes under its install lock, so the sidecar is written
    with no lock; the store's listing counts a file with
    :func:`count_and_keep`, which writes it under the folder's lock."""
    try:
        row_count, feature_count = counted(path, fmt, account=account)
    except NotCountedNow:
        return None
    write_file_meta(path, row_count, feature_count)
    return row_count, feature_count


# Suffix for the row/feature counts sidecar written next to a dataset file.
# The catalog directory-scan skip-guard (``datasets.constants.SIDECAR_SUFFIXES``)
# derives from this, so changing it here keeps the scan in lockstep and can't
# silently reopen the unbounded ``.meta.json.meta.json…`` regrowth #145 fixed.
META_SIDECAR_SUFFIX = ".meta.json"


def meta_path(data_path: Path) -> Path:
    """Return the sidecar metadata path for a dataset file."""
    return data_path.parent / (data_path.name + META_SIDECAR_SUFFIX)


#: The most bytes of a counts sidecar (:func:`meta_path`) Curio reads. What
#: Curio writes there, a file's counts or that its count is owed, takes under
#: 100 bytes; a file a person put at that path, as one can in Workspace data,
#: is read within the same bound.
MAX_COUNTS_SIDECAR_BYTES = 4096


def _counts_sidecar(data_path: Path) -> Any:
    """What the counts sidecar of the dataset file *data_path* holds, parsed
    from at most :data:`MAX_COUNTS_SIDECAR_BYTES`, read with one byte more:
    a sidecar past them raises ``ValueError``, none of it parsed, and one
    that is not there or cannot be read, ``OSError``."""
    with open(meta_path(data_path), "rb") as handle:
        held = handle.read(MAX_COUNTS_SIDECAR_BYTES + 1)
    if len(held) > MAX_COUNTS_SIDECAR_BYTES:
        raise ValueError(f"the counts beside {data_path.name} take more than {MAX_COUNTS_SIDECAR_BYTES} bytes")
    return json.loads(held.decode("utf-8"))


def read_file_meta(data_path: Path) -> tuple[int | None, int | None]:
    """Read (row_count, feature_count) from the sidecar, or (None, None) if
    absent, past :data:`MAX_COUNTS_SIDECAR_BYTES` or not counts
    (:func:`_counts_sidecar`)."""
    try:
        raw = _counts_sidecar(data_path)
        return raw.get("rowCount"), raw.get("featureCount")
    except Exception:
        return None, None


def write_file_meta(data_path: Path, row_count: int | None, feature_count: int | None) -> None:
    """Persist counts to the sidecar file next to the dataset."""
    meta = meta_path(data_path)
    try:
        payload: dict[str, Any] = {}
        if row_count is not None:
            payload["rowCount"] = row_count
        if feature_count is not None:
            payload["featureCount"] = feature_count
        meta.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception:
        # Sidecar writes are best-effort; never fail the caller on cache I/O errors.
        logger.debug(
            "Could not write sidecar metadata for %s",
            data_path,
            exc_info=True,
        )


def patch_manifest_file(
    manifest_path: Path,
    row_count: int | None,
    feature_count: int | None,
) -> None:
    """Write rowCount/featureCount into an existing manifest.json on disk, a
    dataset folder's, each only where it holds none. The manifest is read as
    a dataset's manifest is (``manifest._read_manifest_json``), and its text,
    made as ``manifest.manifest_json`` makes one, is written whole under a
    temporary name, then moved over the one there (``installer.write_whole``),
    so a reader finds the whole manifest, before the counts or with them, as
    a listing of the store finds the one another listing writes
    (``UserDatasetRepository.list_items``). A manifest past
    ``manifest.MAX_DATASET_MANIFEST_BYTES``, or that the counts would take
    past it, is left as it was, unparsed when it is past it already; so is
    a manifest that cannot be read or written, and a folder removed after
    its manifest was read, as a delete of the dataset removes it, is not
    made again."""
    from utk_curio.backend.app.datasets.domain.manifest import _read_manifest_json, manifest_json
    from utk_curio.backend.app.datasets.install.installer import write_whole

    try:
        raw: dict[str, Any] = _read_manifest_json(manifest_path.parent)
        changed = False
        if row_count is not None and raw.get("rowCount") is None:
            raw["rowCount"] = row_count
            changed = True
        if feature_count is not None and raw.get("featureCount") is None:
            raw["featureCount"] = feature_count
            changed = True
        if changed:
            text = manifest_json(raw)
            write_whole(manifest_path, lambda partial: partial.write_text(text, encoding="utf-8"), make_folder=False)
    except Exception:
        logger.debug(
            "Skipping optional manifest patch for %s",
            manifest_path,
            exc_info=True,
        )


#: The key of a counts sidecar that says the count of its file is owed
#: (:func:`mark_count_owed`).
COUNT_OWED = "countOwed"


def mark_count_owed(data_path: Path, *, strict: bool = False) -> None:
    """Keep in the counts sidecar of the dataset file *data_path* that its
    count is owed (:data:`COUNT_OWED`): its count is not kept yet, so the
    store's listing counts the file (``UserDatasetRepository._counted_once``),
    a node's output among them, which it counts only so. Written only under
    the install lock of the file's folder: by the install an Install of a
    node's output makes, as it puts the file in the folder, before the
    folder's manifest names it (``installer.install_computed_file_for_node``
    with *owe_count*), and where the folder still holds the file
    (:func:`keep_counts`). Best-effort, as :func:`write_file_meta`; with
    *strict*, as that install writes it, written whole or not at all
    (``installer.write_whole``), and what stops it is raised."""
    text = json.dumps({COUNT_OWED: True})
    if strict:
        from utk_curio.backend.app.datasets.install.installer import write_whole

        write_whole(meta_path(data_path), lambda partial: partial.write_text(text, encoding="utf-8"), make_folder=False)
        return
    try:
        meta_path(data_path).write_text(text, encoding="utf-8")
    except Exception:
        logger.debug("Could not mark the count of %s owed", data_path, exc_info=True)


def count_owed(data_path: Path) -> bool:
    """Whether the counts sidecar of the dataset file *data_path* says its
    count is owed (:func:`mark_count_owed`): False for one past
    :data:`MAX_COUNTS_SIDECAR_BYTES` (:func:`_counts_sidecar`)."""
    try:
        raw = _counts_sidecar(data_path)
    except (OSError, ValueError, RecursionError):
        return False
    return isinstance(raw, dict) and raw.get(COUNT_OWED) is True


def file_identity(path: Path) -> tuple | None:
    """The file at *path* as a count reads it: its device, inode, size and
    the time of its last change; None where nothing is there. Two that
    differ are two files, or one file changed between them."""
    try:
        status = os.stat(path)
    except OSError:
        return None
    return status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns


def count_and_keep(
    folder: Path, data_file: str, fmt: str, *, account, owe: bool = False,
) -> tuple[int | None, int | None] | None:
    """Count the rows of the data file *data_file* of the store's folder
    *folder* once (:func:`counted`, made for *account*) and keep the counts
    beside the file and in its manifest (:func:`keep_counts`): the counts,
    each None where the file gives none, and ``(None, None)``, with nothing
    counted or kept, for a format the read does not count
    (:data:`COUNTED_FORMATS`). None where the counts were not kept, and
    where the read could not be made now (:class:`NotCountedNow`), which
    keeps nothing but, with *owe*, that the count is owed
    (:func:`mark_count_owed`). The store's listing counts a dataset so
    (``UserDatasetRepository._counted_once``), taking the folder's install
    lock only where it is free, and so does the Install of a node's output,
    with *owe* (``CatalogMutations.install_dataset``), which waits for the
    lock, as an action waits for another. That Install's install has kept
    the count owed already, under the same lock, as it put the file in the
    folder (``installer.install_computed_file_for_node`` with *owe_count*):
    a count it does not keep, where the read cannot be made now or the
    lock cannot be taken, its file finding no room, is made by a later
    listing."""
    if fmt not in COUNTED_FORMATS:
        return None, None
    data_path = folder / data_file
    identity = file_identity(data_path)
    try:
        counts = counted(data_path, fmt, account=account)
    except NotCountedNow:
        if owe:
            keep_counts(folder, data_file, identity, None, wait=True)
        return None
    return counts if keep_counts(folder, data_file, identity, counts, wait=owe) else None


def keep_counts(
    folder: Path, data_file: str, counted: tuple | None, counts: tuple | None, *, wait: bool = False,
) -> bool:
    """Keep *counts*, those of the data file *data_file* of the store's
    folder *folder* as a count found it (*counted*, :func:`file_identity`),
    beside the file (:func:`write_file_meta`) and, where they give a count,
    in the folder's manifest (:func:`patch_manifest_file`); or, where
    *counts* is None, keep beside the file that its count is owed
    (:func:`mark_count_owed`). Each is written under the folder's install
    lock (``installer.output_install_lock``), which an install and a delete
    of the dataset, among others, hold while they make, replace or remove
    the folder, and so does a start's drop of a dataflow's outputs or of a
    hosted guest's uploads (``user_store.drop_dataflow_outputs``,
    ``drop_uploads``): none of them comes between the manifest's read and
    the writes, and no write beside the file lands as one of them removes
    the folder, which would make it again. A folder removed after the
    manifest's read is not made again (:func:`patch_manifest_file`). The
    lock is taken only where it is free now
    (``installer.output_install_lock_if_free``), so a listing waits for no
    action; with *wait*, an action's keep, an import's of the counts of the
    folder it made (``CatalogMutations._finish_imported``) and the Install
    of a node's output (:func:`count_and_keep`), waits for the lock, as an
    action waits for another, so the counts the import was given of a
    format no listing counts are not lost to a hold. Read again under it,
    the manifest is written, and the file's sidecar, only when it still
    names *data_file*, that file is still the one counted, and it holds no
    counts yet.

    Whether *counts* are those of the file the manifest names now, and are
    kept, which a listing gives. False where the manifest holds other
    counts, where the folder changed since the count, and where *counts* is
    None; and where another hold has the lock, without *wait*, or its file
    cannot be made, with nothing written beside the file, so the store's
    listing counts the file again where it counted it before: an import
    with no counts sidecar, and a node's output whose count is owed."""
    from utk_curio.backend.app.datasets.install.installer import output_install_lock, output_install_lock_if_free

    try:
        if wait:
            with output_install_lock(folder):
                return _kept_under_the_lock(folder, data_file, counted, counts)
        with output_install_lock_if_free(folder) as held:
            if held:
                return _kept_under_the_lock(folder, data_file, counted, counts)
    except OSError:
        logger.warning("The counts of %s are not kept now: its install lock could not be taken", folder.name,
                       exc_info=True)
    return False


def _kept_under_the_lock(folder: Path, data_file: str, counted: tuple | None, counts: tuple | None) -> bool:
    """:func:`keep_counts` once it holds the folder's install lock."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest

    try:
        held = load_dataset_manifest(folder)
    except (ManifestError, OSError, ValueError):
        return False  # removed, or replaced by one that does not read
    if held.row_count is not None or held.feature_count is not None:
        return counts is not None and (held.row_count, held.feature_count) == tuple(counts)
    if counted is None or held.data_file != data_file or file_identity(folder / data_file) != counted:
        return False
    if counts is None:
        mark_count_owed(folder / data_file)
        return False
    write_file_meta(folder / data_file, *counts)
    if counts[0] is not None or counts[1] is not None:
        patch_manifest_file(folder / "manifest.json", *counts)
    return True
