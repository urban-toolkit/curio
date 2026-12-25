"""Install and resolve multi-artifact node outputs: a tuple (``outputs``), and a
list or dict holding frames (``list_of_ids``, ``dict_of_ids``)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utk_curio.backend.app.datasets.install.installer import (
    InstallerError,
    _computed_dates,
    _held_manifest,
    _link_or_copy,
    _names_one_output,
    _refuse_a_large_manifest,
    computed_dataset_id,
    decode_sidecar_beside,
    drop_other_files,
    install_computed_file_for_node,
    output_install_lock,
    write_whole,
)  # install_computed_file_for_node used in _install_node_output
from utk_curio.backend.app.datasets.domain.manifest import (
    DatasetManifest,
    ManifestError,
    load_dataset_manifest,
    replace_manifest,
)
from utk_curio.backend.app.datasets.domain.constants import (
    FORMAT_TO_EXTENSION,
    OWN_PUBLISHER,
    SANDBOX_DATATYPE_TO_FORMAT,
)
from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
# Kinds whose ``value_str`` genuinely holds a path. For ``str`` it is the user's
# own return value, so treating it as one hard-links an unrelated file in as the
# node's dataset (#180). Imported rather than redeclared so this reader and
# ``output_paths._resolve_duckdb_artifact_path`` can never drift apart.
from utk_curio.backend.app.datasets.infrastructure.output_paths import PATH_BEARING_KINDS
from utk_curio.backend.app.datasets.infrastructure import sandbox_artifacts


@dataclass(frozen=True)
class BundlePart:
    index: int
    artifact_id: str
    kind: str
    format: str
    label: str
    source_path: Path | None
    # A frame's artifact row keeps what parquet cannot: the frame's
    # ``metadata`` (its name and Autark layer type) and the object columns
    # encoded for parquet (``value_json``, see ``save_to_duckdb``).
    meta_json: str | None = None
    # A dict's part: the key it had in the dict, as the store gives it.
    key: str | None = None
    # The kept session the output it is a part of is read under
    # (``runs/kept.session_of``).
    session_id: str | None = None


FRAME_KINDS = frozenset({"dataframe", "geodataframe"})


def _frame_meta(meta_json: Any) -> tuple[dict | None, list]:
    """``(metadata, encoded object columns)`` from a frame artifact's row."""
    from utk_curio.sandbox.util.codec import _parse_parquet_meta

    if isinstance(meta_json, (dict, list)):
        meta_json = json.dumps(meta_json)
    frame_metadata, encoded = _parse_parquet_meta(meta_json)
    return (frame_metadata if isinstance(frame_metadata, dict) else None), list(encoded or [])


def _decode_sidecar_text(meta_json: Any) -> str | None:
    """The ``.decode.json`` a saved frame's file carries, from its artifact
    row's ``value_json``: the frame's ``metadata`` and its object columns
    encoded for parquet, or None when it has neither."""
    from utk_curio.sandbox.util.codec import _serialize_parquet_meta

    frame_metadata, encoded = _frame_meta(meta_json)
    return _serialize_parquet_meta(frame_metadata=frame_metadata, encoded_object_columns=encoded)


def decode_sidecar_of(path_ref: str, session_id: str | None) -> str | None:
    """The ``.decode.json`` the file of the frame artifact *path_ref*, read
    under *session_id*, carries once saved, from its row
    (:func:`_decode_sidecar_text`). None for any other name, or a frame with
    nothing to decode."""
    art_id = _bare_artifact_id(path_ref)
    row = _artifact_value_row(art_id, session_id) if art_id else None
    if row is None or row[0] not in FRAME_KINDS:
        return None
    return _decode_sidecar_text(row[4])


def output_decode_sidecar(source: Path) -> str | None:
    """The ``.decode.json`` a copy of a live output's file *source*, an
    account's result's or the store's, carries: for a parquet the one its
    artifact's row keeps (:func:`decode_sidecar_of`), else the one beside it,
    if any. Its Install and its publish write it beside their copy."""
    from utk_curio.sandbox.util import results

    return (
        decode_sidecar_of(source.stem, results.session_of(source.resolve()))
        if source.suffix.lower() == ".parquet" else None
    ) or decode_sidecar_beside(source)


def _write_frame_sidecar(data_file: Path, meta_json: Any) -> None:
    """Write a frame part's ``.decode.json`` sidecar, the one a single saved
    frame carries beside its file, so the part reloads with its metadata and
    its object columns decoded."""
    from utk_curio.sandbox.util.codec import PARQUET_DECODE_SIDECAR_SUFFIX

    payload = _decode_sidecar_text(meta_json)
    if payload:
        write_whole(
            data_file.with_name(data_file.name + PARQUET_DECODE_SIDECAR_SUFFIX),
            lambda partial: partial.write_text(payload, encoding="utf-8"),
        )


def _layer_of(meta_json: Any) -> dict[str, str]:
    """A frame part's layer as its bundle record names it: ``layerName`` and
    ``layerType``, from the frame's own ``metadata``."""
    frame_metadata, _encoded = _frame_meta(meta_json)
    layer: dict[str, str] = {}
    for key, field in (("name", "layerName"), ("layerType", "layerType")):
        value = (frame_metadata or {}).get(key)
        if isinstance(value, str) and value:
            layer[field] = value
    return layer


# Sandbox artifact kinds whose ENTIRE value lives in the DuckDB row: there is no
# file under ``artifacts/`` for any of them (see ``sandbox/util/parsers``'s
# ``save_to_duckdb``). int/float/bool keep it in value_int/value_float, ``str``
# keeps the *string value* (not a path) in value_str, and ``null`` carries no
# value column at all. Every one is a declared Python Computation output type
# (``VALUE`` in packages/curio.builtin@1/manifest.json), so "no file on disk"
# must NOT be reported as "output artifact not found at save time" (#180).
ROW_ONLY_KINDS = frozenset({"int", "float", "bool", "str", "null"})

# ``save_to_duckdb``'s fallbacks for a list/dict that CONTAINS DataFrames: each
# element is saved as its own artifact and only the id list/map is stored here
# (value_json). Also file-less, but the real data is the children's, so these
# install as a bundle rather than as a scalar JSON stub (#180).
ID_CONTAINER_KINDS = frozenset({"list_of_ids", "dict_of_ids"})

#: The container each multi-part row kind holds its parts in. A bundle records
#: it as its ``container`` (with each dict part's ``key``), and every reader
#: gives the parts back in it (``catalog_helpers.bundle_container``).
BUNDLE_CONTAINERS = {"outputs": "tuple", "list_of_ids": "list", "dict_of_ids": "dict"}


def _resolve_artifact_source(art_id: str, kind: str, value_str: str | None, session_id: str | None) -> Path | None:
    from utk_curio.backend.app.datasets.infrastructure.output_paths import resolve_shared_output_path

    mapped = SANDBOX_DATATYPE_TO_FORMAT.get(kind)
    resolved = resolve_shared_output_path(art_id, session_id, data_type=kind if mapped else None)
    if resolved is not None and resolved.is_file():
        return resolved

    # Only consult ``value_str`` as a path for the kinds that store one there. A
    # ``str`` artifact holds the user's own return value, so ``return "cities.csv"``
    # would otherwise resolve to a real shared-data file and install it as this
    # part's data (#180). Kept in step with ``PATH_BEARING_KINDS``' other reader,
    # ``output_paths._resolve_duckdb_artifact_path``.
    if value_str and kind in PATH_BEARING_KINDS:
        from utk_curio.backend.app.common.user_storage import launch_dir as _launch_dir
        from utk_curio.backend.app.datasets.infrastructure.output_paths import _shared_data_dir

        shared = _shared_data_dir()
        for candidate in (
            Path(value_str),
            shared / value_str,
            _launch_dir() / value_str,
            shared / "artifacts" / f"{art_id}.parquet",
            shared / "artifacts" / f"{art_id}.json",
            shared / "artifacts" / f"{art_id}.json.zlib",
        ):
            try:
                path = candidate.resolve()
            except OSError:
                continue
            if path.is_file():
                return path
    return None


def _bare_artifact_id(path_ref: str) -> str | None:
    """*path_ref* as a bare DuckDB artifact id, or ``None`` when it isn't one.

    Applies the same gate ``resolve_shared_output_path`` uses before it consults
    DuckDB: a single flat, extensionless segment. Reusing it means the row lookup
    can never be reached by a traversal ref (``../../etc/hosts``) or by a real
    shared-data filename, and the ``<id>.json`` store name it yields is always a
    valid single segment for ``_validate_store_filename``.
    """
    name = str(path_ref or "").strip()
    if not name or "/" in name or "\\" in name or "\x00" in name:
        return None
    return None if "." in name else name


def _artifact_value_row(art_id: str, session_id: str | None) -> tuple | None:
    """``(kind, value_int, value_float, value_str, value_json)`` for *art_id*,
    read under *session_id*, or ``None`` when the artifact has no row.

    ``None`` is load-bearing. It is the only signal the single-output install
    path has for "this artifact genuinely does not exist" - pruned, or the
    sandbox restarted and lost the DB - which is the case the save warning
    exists for and the only one where re-running the node helps. An
    unreachable sandbox reports the same way: indistinguishable here, and
    equally "try again".

    Read through the sandbox rather than by opening the DuckDB file. The file
    has one writer, and this used to be a read-only open that lost to a node
    execution often enough to skip installs silently.
    """
    return sandbox_artifacts.artifact_row(art_id, session_id)


def _row_value(kind: str, row: tuple) -> Any:
    """Reconstruct the Python value a row-only artifact holds.

    One reader for both materializers below, so the scalar a bundle part stores
    and the scalar a single-output dataset stores can never drift apart.
    """
    _kind, v_int, v_float, v_str, v_json = row
    if kind == "bool":
        # MUST precede int: value_int stores 0/1, and reading it as an int
        # yields ``0`` for a node that returned ``False``.
        return bool(v_int)
    if kind == "int":
        return v_int
    if kind == "float":
        return v_float
    if kind == "str":
        return v_str
    if kind == "null":
        return None
    # Defensive: an unexpected kind keeps whatever the row carries.
    return json.loads(v_json) if v_json else v_str


def _row_value_bytes(kind: str, row: tuple) -> bytes:
    """JSON bytes for a SINGLE-FILE computed dataset: the bare value.

    Stored unwrapped on purpose. The generated loader for ``format: "json"`` is
    a plain ``json.load``, and a single-file manifest carries no sandbox kind for
    it to branch on, so an envelope would hand a Dataset node ``{"value": 42}``
    where its producer returned ``42``. A bundle part CAN be unwrapped (its
    ``bundle.json`` records each part's kind, and ``_BUNDLE_LOADER_CODE`` uses
    it), which is why ``_serialize_scalar_part`` still writes the envelope.

    Preview is unaffected either way: ``_preview_json`` renders a non-dict as a
    one-row ``value`` column already.
    """
    return json.dumps(_row_value(kind, row), indent=2, default=str).encode("utf-8")


def _serialize_scalar_part(dest: Path, kind: str, art_id: str, session_id: str | None) -> None:
    """Write a bundle part's scalar as ``{"value": <scalar>}``.

    The envelope stays here: ``bundle.json`` records the part's kind and
    ``_BUNDLE_LOADER_CODE`` unwraps by it, so the shape round-trips. Only the
    single-file path (``_row_value_bytes``) stores the value bare.
    """
    row = _artifact_value_row(art_id, session_id)
    if row is None:
        dest.write_text(json.dumps({"artifactId": art_id, "kind": kind}), encoding="utf-8")
        return
    payload = {"value": _row_value(kind, row)}
    dest.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def resolve_output_bundle_parts(parent_art_id: str, session_id: str | None) -> list[BundlePart]:
    """Load child artifacts for a multi-part parent id, read under
    *session_id* (``runs/kept.session_of``).

    Covers ``outputs`` (a tuple) and the two ``save_to_duckdb`` fallbacks for a
    list/dict that CONTAINS DataFrames: ``list_of_ids`` stores the identical
    ``[child_id, ...]`` shape, and ``dict_of_ids`` stores ``{key: child_id}``.
    All three are multi-part outputs, so all three install as a bundle rather
    than as a scalar JSON stub of opaque artifact ids (#180).
    """
    parent = sandbox_artifacts.artifact_row(parent_art_id, session_id)
    if not parent:
        return []
    parent_kind, parent_json = parent[0], parent[4]

    if parent_kind not in ("outputs", *ID_CONTAINER_KINDS) or not parent_json:
        return []

    raw_children = parent_json
    if isinstance(raw_children, (list, dict)):
        decoded = raw_children
    elif isinstance(raw_children, str) and raw_children:
        try:
            decoded = json.loads(raw_children)
        except (json.JSONDecodeError, TypeError):
            return []
    else:
        return []

    # Each part's label as a zip of the parts names it (bundle_zip.part_label):
    # the label of the bundle part a frame was read from, a ``dict_of_ids``'
    # key, so a dict of DataFrames installs with the names the user gave it,
    # a frame's layer name, else its kind and place ("Table · part 1").
    from utk_curio.sandbox.util.bundle_zip import part_label

    if isinstance(decoded, dict):
        named_children = [(str(key), value) for key, value in decoded.items()]
    elif isinstance(decoded, list):
        named_children = [(None, child) for child in decoded]
    else:
        return []

    parts: list[BundlePart] = []
    for index, (child_name, child_id) in enumerate(named_children):
        if not child_id:
            continue
        child = sandbox_artifacts.artifact_row(str(child_id), session_id)
        if not child:
            continue
        kind = child[0] or "unknown"
        fmt = SANDBOX_DATATYPE_TO_FORMAT.get(kind, "json")
        src = _resolve_artifact_source(str(child_id), kind, child[3], session_id)
        meta_json = child[4] if kind in FRAME_KINDS else None
        parts.append(
            BundlePart(
                index=index,
                artifact_id=str(child_id),
                kind=kind,
                format=fmt,
                label=part_label(index, kind, key=child_name, metadata=_frame_meta(meta_json)[0]),
                source_path=src,
                meta_json=meta_json,
                key=child_name,
                session_id=session_id,
            )
        )
    return parts


def _bundle_container(parent_art_id: str, session_id: str | None) -> str:
    """The container the multi-part output *parent_art_id* holds its parts in,
    by its row's kind (``BUNDLE_CONTAINERS``)."""
    parent = sandbox_artifacts.artifact_row(parent_art_id, session_id)
    return BUNDLE_CONTAINERS.get(parent[0] if parent else None, "tuple")


def _bundle_parent(dest: Path) -> str | None:
    """The artifact the bundle in *dest* was written from, or ``None``."""
    try:
        spec = json.loads((dest / "data" / "bundle.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    parent = spec.get("parentArtifactId") if isinstance(spec, dict) else None
    return parent if isinstance(parent, str) and parent else None


_ARTIFACT_ID = re.compile(r"\d{13}_[0-9a-f]{8}")


def _parts_folder(parent_artifact_id: str) -> str:
    """The folder under ``data/parts/`` a bundle's parts go in: the artifact
    it was written from, so a new output's parts go in beside the old one's
    under the names they always had, or a digest of a name that is not an
    artifact id, so the folder is always one safe name."""
    if _ARTIFACT_ID.fullmatch(parent_artifact_id):
        return parent_artifact_id
    return hashlib.sha256(parent_artifact_id.encode("utf-8")).hexdigest()[:16]


def _holds_bundle(dest: Path, bundle_spec: dict[str, Any]) -> bool:
    """Whether *dest* holds this bundle: the ``bundle.json`` it would be
    written with, and every part that lists. An artifact id names one output
    for good, so a bundle of the same parent artifact holds the same parts."""
    try:
        if (dest / "data" / "bundle.json").read_text(encoding="utf-8") != json.dumps(bundle_spec, indent=2):
            return False
    except OSError:
        return False
    return all((dest / part["file"]).is_file() for part in bundle_spec["parts"])


def _held_json(source: Path, what: str) -> bytes:
    """The JSON the ``.json.zlib`` file *source* holds, for the install of
    *what*, ``this output`` or ``a part of this output``: up to the size
    ``file_meta.json_zlib_bytes`` reads. One that holds more is refused in
    words, and one whose compressed data is cut short or is not zlib's in
    words too, with a status of 500, as its publish and its Export answer."""
    import zlib

    from utk_curio.backend.app.datasets.infrastructure.file_meta import JsonTooLarge, json_zlib_bytes

    try:
        return json_zlib_bytes(source)
    except JsonTooLarge as exc:
        raise InstallerError(
            f"{what.capitalize()} holds more than {exc.limit} of JSON, more than an install keeps."
        ) from exc
    except zlib.error as exc:
        raise InstallerError(f"Could not decompress {what} to install it: {exc}", 500) from exc


def _refuse_a_large_bundle_json(bundle_spec: dict[str, Any]) -> None:
    """Refuse a bundle whose ``bundle.json`` would take more than
    ``protocol.MAX_MANIFEST_BYTES``, as an imported bundle's may not
    (``bundle_zip.unpack``): the backend parses a bundle's ``bundle.json`` on
    each listing of it (``catalog_helpers.listed_bundle_parts``).
    :func:`install_computed_bundle_for_node` asks it before it writes
    anything."""
    from utk_curio.common.json_zlib import limit_in_words
    from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES

    if len(json.dumps(bundle_spec, indent=2).encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise InstallerError(
            f"This output's parts take more than {limit_in_words(MAX_MANIFEST_BYTES)} to list in its "
            "bundle.json, more than a bundle keeps."
        )


def install_computed_bundle_for_node(
    user_key: str,
    parts: list[BundlePart],
    *,
    node_id: str,
    parent_artifact_id: str,
    dataflow_id: str | None = None,
    node_type: str | None = None,
    dataflow_name: str | None = None,
    upstream_inputs: list[dict] | None = None,
    title: str | None = None,
    container: str = "tuple",
) -> Any:
    """Materialize a multi-part output as ``format: bundle`` in the user dataset store.

    ``bundle.json`` records *container*, the one the output holds its parts in
    (``BUNDLE_CONTAINERS``), and a dict part's ``key``. Writing again the output
    the folder already holds (the same *parent_artifact_id*) keeps the
    dataset's dates, and leaves the folder as it is when it holds every part
    (:func:`_holds_bundle`, ``installer.keep_installed_output``).

    A *dataflow_id* is required — see ``install_computed_file_for_node`` (#166).
    """
    from utk_curio.backend.app.datasets.install.installer import (
        InstallResult,
        keep_installed_output,
    )

    if not dataflow_id:
        raise InstallerError(
            "Computed dataset install requires a dataflow id; "
            "refusing to mint a legacy un-namespaced dataset dir."
        )
    if not parts:
        raise InstallerError("Bundle has no resolvable parts")

    dataset_id = computed_dataset_id(node_id, dataflow_id)
    dir_name = f"{dataset_id}@1"
    dest = dataset_dir(user_key, dir_name)
    held = _held_manifest(dest)
    same_output = (
        _names_one_output(parent_artifact_id) and _bundle_parent(dest) == parent_artifact_id
    )

    bundle_spec: dict[str, Any] = {
        "version": 1,
        "parentArtifactId": parent_artifact_id,
        "container": container,
        "parts": [],
    }
    parts_folder = _parts_folder(parent_artifact_id)
    part_files: list[tuple[BundlePart, str]] = []
    for part in parts:
        suffix = FORMAT_TO_EXTENSION.get(part.format, ".json")
        safe_kind = part.kind.replace("_", "-")[:24] or "part"
        filename = f"{part.index:02d}_{safe_kind}{suffix}"
        part_files.append((part, filename))
        bundle_spec["parts"].append({
            "index": part.index,
            **({"key": part.key} if part.key is not None else {}),
            "label": part.label,
            "kind": part.kind,
            "format": part.format,
            "artifactId": part.artifact_id,
            "file": f"data/parts/{parts_folder}/{filename}",
            **_layer_of(part.meta_json),
        })
    _refuse_a_large_bundle_json(bundle_spec)

    created_at, updated_at = _computed_dates(held, same_output=same_output)
    part_count = len(bundle_spec["parts"])
    display_title = title or f"Node output ({part_count} parts)"
    manifest_obj = DatasetManifest(
        id=dataset_id,
        name=display_title,
        version="1.0.0",
        format="bundle",
        description=f"Multi-part computed output ({part_count} items).",
        publisher=OWN_PUBLISHER,
        license="",
        tags=["bundle", "computed"],
        data_file="data/bundle.json",
        major=1,
        source_label="Computed",
        created_at=created_at,
        updated_at=updated_at,
        row_count=None,
        feature_count=None,
        schema={
            "fields": [
                {
                    "name": "parts",
                    "type": "integer",
                    "nullable": False,
                    "sample": part_count,
                },
            ],
            "bundleParts": [
                {"label": p["label"], "format": p["format"], "kind": p["kind"]}
                for p in bundle_spec["parts"]
            ],
        },
        producer_node_id=node_id,
        producer_node_type=node_type,
        producer_dataflow_id=dataflow_id,
        producer_dataflow_name=dataflow_name,
        upstream_inputs=list(upstream_inputs) if upstream_inputs else None,
    )
    if same_output and held is not None and _holds_bundle(dest, bundle_spec):
        return keep_installed_output(user_key, dest, manifest_obj)
    _refuse_a_large_manifest(manifest_obj, "bundle")

    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.datasets.install.installer import _decode_sidecar_path
    from utk_curio.backend.app.datasets.install.take_back import taken_back_if_it_fails
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside, listed_bundle_parts

    # As a single output (``installer.install_computed_file_for_node``): the
    # new bundle goes in beside the one the folder holds, its parts in a
    # folder of their own, then its bundle.json, with one record of the runs'
    # folders all its parts' rows name, and the manifest name it, and only
    # then do the old output's files go. An install that fails before then
    # takes back what it wrote that the folder did not hold (``take_back``,
    # test_an_install_that_fails_takes_back_the_parts_it_wrote). A part of
    # the old bundle's name, in the folder a held bundle of the same artifact
    # names, and the bundle.json are written under names of their own, and
    # the record under a name no look reads, and moved over the old ones once
    # the manifest names the new bundle, the record last, and the record an
    # older Curio wrote beside such a part goes with its move
    # (``take_back.Written.beside``, ``take_back.Written.held_back``,
    # test_a_bundle_whose_manifest_fails_keeps_the_old_bundle_as_it_was,
    # test_a_look_between_a_bundles_moves_into_place_opens_nothing_of_one_that_fails).
    with output_install_lock(dest):
        parts_dir = dest / "data" / "parts" / parts_folder
        with taken_back_if_it_fails(dest) as written:
            folders: set[str] = set()
            for part, filename in part_files:
                part_file = parts_dir / filename
                dest_file = written.beside(part_file, _decode_sidecar_path, media_records.record_path)
                source = part.source_path

                if source is not None and source.is_file():
                    if source.name.endswith(".json.zlib"):
                        # list/dict artifacts are stored zlib-compressed, but the bundle
                        # part is declared as plain .json: decompress into the part file
                        # so preview/loader json.load gets real JSON, not compressed bytes,
                        # up to the size ``json_zlib_bytes`` reads.
                        write_whole(
                            dest_file,
                            lambda f, stored=source: f.write_bytes(_held_json(stored, "a part of this output")),
                        )
                    else:
                        # The store's own file under a second name, as a single
                        # output's is (installer.install_computed_file_for_node).
                        write_whole(dest_file, lambda f: _link_or_copy(source, f))
                        if part.kind in FRAME_KINDS:
                            written.note(_decode_sidecar_path(dest_file))
                            _write_frame_sidecar(dest_file, part.meta_json)
                elif part.kind in {"int", "float", "bool", "str", "null"}:
                    write_whole(
                        dest_file, lambda f: _serialize_scalar_part(f, part.kind, part.artifact_id, part.session_id),
                    )
                else:
                    # Best-effort: write placeholder pointing at artifact id.
                    placeholder = json.dumps(
                        {
                            "artifactId": part.artifact_id,
                            "kind": part.kind,
                            "note": "Source file was not available at install time.",
                        },
                        indent=2,
                    )
                    write_whole(dest_file, lambda f: f.write_text(placeholder, encoding="utf-8"))
                # Read with its decode sidecar, which names its columns of JSON,
                # for the account whose runs wrote the output.
                folders |= media_records.folders_in_file(dest_file, account=read_account(user_key))

            bundle_path = dest / "data" / "bundle.json"
            # The bytes _refuse_a_large_bundle_json measured: in text mode, a
            # line break takes two bytes on Windows.
            bundle_bytes = json.dumps(bundle_spec, indent=2).encode("utf-8")
            write_whole(written.beside(bundle_path), lambda f: f.write_bytes(bundle_bytes))
            record = written.held_back(media_records.record_path(bundle_path))
            written.open_once_done(bundle_path, media_records.write_folders(folders, at=record))

            replace_manifest(manifest_obj, dest)
        try:
            manifest = load_dataset_manifest(dest)
        except ManifestError as exc:
            shutil.rmtree(dest, ignore_errors=True)
            raise InstallerError(f"Failed to create bundle manifest: {exc}") from exc
        keep = [bundle_path, *files_read_beside(bundle_path)]
        for _entry, file in listed_bundle_parts(bundle_path):
            keep += [file, *files_read_beside(file)]
        drop_other_files(dest, keep)

    from utk_curio.backend.app.datasets.install.installer import _index

    return _index(user_key, InstallResult(manifest=manifest, dest=dest, replaced=True))


def install_node_output(
    user_key: str, *, path_ref: str, session_id: str | None = None, dataflow_id: str | None = None,
    made_on: str | None = None, **output,
) -> Any:
    """Install an output of a node of *dataflow_id* into the store of the
    account *user_key* (:func:`_install_node_output`, which *output* is for),
    with the files its rows name, whoever's run made it: those the media
    folder of another member of the dataflow it was made on holds (*made_on*,
    the one a Save a copy copies, else *dataflow_id*) are copied into the
    account's, with the collections they came from (``carry.bring``). Files
    that cannot be copied raise ``carry.FilesNotCopied``, the output
    installed. *session_id* is the one the output *path_ref* was made in, as
    the end of its run knows it; without it, the kept session it is found
    under (``kept.session_of``)."""
    from utk_curio.backend.app.datasets.install import carry, media_records
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    result = _install_node_output(
        user_key, path_ref=path_ref, session_id=session_id or kept.session_of(path_ref), dataflow_id=dataflow_id,
        **output,
    )
    if result is None or not (made_on or dataflow_id):
        return result
    folders = media_records.folders_of_data_file(result.dest / result.manifest.data_file)
    if folders != set():
        members = [key for key in kept.members_keys(made_on or dataflow_id) if key != user_key]
        # A record not read now may name any of them.
        sources = members if folders is None else media_dirs.holders(members, folders)
        carry.bring(sources, user_key, [result.dest], name=result.manifest.name)
    return result


def _install_node_output(
    user_key: str,
    *,
    node_id: str,
    path_ref: str,
    data_type: str | None,
    session_id: str | None,
    node_name: str | None = None,
    dataflow_id: str | None = None,
    node_type: str | None = None,
    dataflow_name: str | None = None,
    upstream_inputs: list[dict] | None = None,
    owe_count: bool = False,
) -> Any:
    """Install a single file or multi-part ``outputs`` bundle from where the
    output *path_ref* is kept, read under *session_id*.

    *node_name* (the producing node's canvas display name) becomes the dataset
    title when provided; otherwise the installer derives a title from the
    generated filename. *dataflow_id* namespaces the dataset id and, with the
    other lineage arguments, is persisted on the manifest. *owe_count*, as
    the Install of a node's output asks, keeps that a single file's count is
    owed as it is installed (``installer.install_computed_file_for_node``);
    a bundle's rows are not counted.
    """
    from utk_curio.backend.app.datasets.infrastructure.output_paths import resolve_shared_output_path
    from utk_curio.backend.app.datasets.domain.provenance import computed_output_format

    dtype = (data_type or "").strip().lower()
    if dtype == "outputs":
        parts = resolve_output_bundle_parts(path_ref, session_id)
        if not parts:
            return None
        return install_computed_bundle_for_node(
            user_key,
            parts,
            node_id=node_id,
            parent_artifact_id=path_ref,
            dataflow_id=dataflow_id,
            node_type=node_type,
            dataflow_name=dataflow_name,
            upstream_inputs=upstream_inputs,
            title=node_name,
            # By the row's kind: *data_type* is client-supplied.
            container=_bundle_container(path_ref, session_id),
        )

    src = resolve_shared_output_path(path_ref, session_id, data_type=data_type)

    file_bytes: bytes | None = None
    source_path: Path | None = None
    decode_sidecar: str | None = None

    if src is None:
        # No artifact FILE is not the same as no artifact. Only (geo)dataframe,
        # raster and JSON-native dict/list outputs write one; int/float/bool/str/
        # null keep their whole value in the DuckDB row, and list_of_ids/
        # dict_of_ids keep a child-id list there. Reporting those as "output
        # artifact not found at save time" is the spurious
        # ``Dataset for "Python Computation" couldn't be generated`` toast of
        # #180 - re-running never helps, because nothing is missing.
        # ``install_computed_bundle_for_node`` has always materialized exactly
        # these kinds correctly; this restores the same symmetry for a single
        # output. Dispatch on the ROW's kind, never on *data_type*: the sandbox
        # reports ``list``/``dict`` for the ``*_of_ids`` fallbacks (detect_kind
        # has no such kinds) and *data_type* is client-supplied anyway.
        art_id = _bare_artifact_id(path_ref)
        row = _artifact_value_row(art_id, session_id) if art_id else None
        if row is None:
            # No row at all: the artifact really is gone (pruned, sandbox
            # restarted, or the ref was never an artifact id). Keep returning
            # None so the save warning fires - here re-running DOES help.
            return None
        kind = str(row[0] or "").strip().lower()
        if kind in BUNDLE_CONTAINERS:
            # A tuple too, by its row's kind, for a caller that names no
            # data type (a live output installed from the Data Catalog).
            parts = resolve_output_bundle_parts(art_id, session_id)
            if not parts:
                return None  # children pruned - a genuine failure
            return install_computed_bundle_for_node(
                user_key,
                parts,
                node_id=node_id,
                parent_artifact_id=art_id,
                dataflow_id=dataflow_id,
                node_type=node_type,
                dataflow_name=dataflow_name,
                upstream_inputs=upstream_inputs,
                title=node_name,
                container=BUNDLE_CONTAINERS[kind],
            )
        if kind not in ROW_ONLY_KINDS:
            # A row declaring a FILE-backed kind (dataframe, geodataframe,
            # raster, dict, list) whose file is missing is a genuine failure,
            # identical to no row. Only file-less kinds are synthesized here.
            return None
        file_bytes = _row_value_bytes(kind, row)
        store_name = f"{art_id}.json"
        fmt = "json"
    elif src.name.endswith(".json.zlib"):
        # dict/list artifacts are written zlib-compressed. Hard-linking those
        # bytes under a ``format: json`` manifest produced a dataset whose data
        # file is compressed garbage to every plain-JSON consumer (Export, and
        # the generated ``json.load`` loader snippet). Decompress once, here,
        # up to the size ``json_zlib_bytes`` reads.
        file_bytes = _held_json(src, "this output")
        store_name = f"{src.name[: -len('.json.zlib')]}.json"
        fmt = "json"
    else:
        # Hard-link the shared artifact into the dataset store instead of reading
        # it into memory and re-writing it on the synchronous
        # /processPythonCode path. A frame's decode is in its row, not beside
        # its file: the saved file carries it as its sidecar.
        source_path = src
        fmt = computed_output_format(src.name, data_type)
        store_name = src.name if src.suffix else path_ref
        art_id = _bare_artifact_id(path_ref)
        if src.suffix == ".parquet" and art_id:
            row = _artifact_value_row(art_id, session_id)
            if row is None:
                return None  # the row is gone with what decodes the file
            if row[0] in FRAME_KINDS:
                decode_sidecar = _decode_sidecar_text(row[4])

    return install_computed_file_for_node(
        user_key,
        file_bytes,
        store_name,
        fmt,
        node_id=node_id,
        dataflow_id=dataflow_id,
        node_type=node_type,
        dataflow_name=dataflow_name,
        upstream_inputs=upstream_inputs,
        title=node_name,
        source_path=source_path,
        decode_sidecar=decode_sidecar,
        owe_count=owe_count,
    )
