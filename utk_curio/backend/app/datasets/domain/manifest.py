"""Dataset manifest reader for committed catalog and user-store copies."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utk_curio.backend.app.datasets.infrastructure.storage import DatasetId


SUPPORTED_FORMATS = {
    "csv", "geojson", "json", "parquet", "geotiff", "shp", "onnx", "netcdf", "bundle", "collection",
}

#: The most bytes of a dataset's manifest.json its loads read
#: (:func:`_read_manifest_json`) and Curio writes (:func:`manifest_json`): twice
#: the 16 MiB a bundle's ``bundle.json`` may take
#: (``protocol.MAX_MANIFEST_BYTES``), whose parts a node's bundle lists again
#: in its manifest (``schema.bundleParts``).
MAX_DATASET_MANIFEST_BYTES = 32 * 1024 * 1024


class ManifestError(ValueError):
    """Raised when a dataset manifest is malformed."""


class ManifestTooLarge(ManifestError):
    """A manifest.json of more than :data:`MAX_DATASET_MANIFEST_BYTES`, read
    (:func:`_read_manifest_json`) or about to be written
    (:func:`manifest_json`), refused in words that name no path."""


class ManifestTooDeep(ManifestError):
    """A manifest.json nested deeper than Curio reads it
    (:func:`_read_manifest_json`, :func:`_read_manifest`) or writes it
    (:func:`manifest_json`), refused in words that name no path
    (:data:`_NESTED_TOO_DEEP`, :data:`_NESTED_TOO_DEEP_TO_WRITE`)."""


@dataclass(frozen=True)
class DatasetManifest:
    id: str
    name: str
    version: str
    format: str
    description: str
    publisher: str
    license: str
    tags: list[str]
    data_file: str
    major: int
    # ``downloadOnFirstUse``: the data file, when the dataset ships with Curio
    # and the pip package leaves the file out; a pip install downloads it the
    # first time Curio reads the dataset (``infrastructure/left_out_files.py``).
    download_on_first_use: tuple[str, ...] = ()
    created_at: str | None = None
    updated_at: str | None = None
    # Last-modified date of the *original source file* (from the browser's
    # ``File.lastModified`` at import), distinct from ``created_at`` /
    # ``updated_at`` which track the Curio dataset *record*. ``None`` when the
    # importer did not supply it.
    source_updated_at: str | None = None
    feature_count: int | None = None
    row_count: int | None = None
    schema: dict[str, Any] | None = None
    source_label: str | None = None
    # What the uploaded bytes were decoded from before being stored as UTF-8
    # (#280). ``"utf-8"`` when no transcode was needed. Kept because charset
    # detection can be confidently wrong, and a wrong guess has to be visible
    # here rather than only in the mojibake it produces.
    source_encoding: str | None = None
    # Grouping for multi-part imports (e.g. OSM PBF layers): every layer dataset
    # from one import shares ``group_id`` and carries its own ``layer_name``, so
    # the catalog can present them as a single tabbed entry.
    group_id: str | None = None
    layer_name: str | None = None
    # Lineage for computed (node-output) datasets, persisted so the account-level
    # asset stays connected to the workflow, the producing node, and its upstream
    # inputs independent of any project reference. ``producer_dataflow_id`` also
    # namespaces the dataset id (``computed.<dataflowId>.<nodeId>``).
    producer_node_id: str | None = None
    producer_node_type: str | None = None
    producer_dataflow_id: str | None = None
    producer_dataflow_name: str | None = None
    # Each entry describes one upstream input feeding the producer node:
    # ``{"nodeId", "nodeType"?}`` and/or ``{"datasetId"}``.
    upstream_inputs: list[dict[str, Any]] | None = None
    # Where a dataset downloaded from the Discovery Catalog came from:
    # ``{sourceId, sourceName, resourceId, resourceUrl, finalUrl, fetchedAt,
    # contentSha256}``. A nested block rather than five scalars because it is
    # one fact with parts, and because ``source_label`` - the obvious place to
    # put a provenance string - is a display field already load-bearing for
    # dedup and cannot carry a machine-readable back-reference. Without
    # ``resourceId`` there is no answering "do I already hold this?", which is
    # what stops the same file being downloaded twice.
    discovery_source: dict[str, Any] | None = None
    # A ``collection`` dataset: files referenced where they are, indexed by the
    # data file (one row per file). Says which source and resource the
    # files belong to, what kind they are, and how many there were when the
    # index was written. The files are found through the source, so a folder
    # moved and re-declared in its manifest keeps its collections working.
    collection: dict[str, Any] | None = None
    # ``dataflowCategories``: the tags and data types a dataflow that reads
    # the dataset shows on the Projects rail, ``{"tags", "dataTypes"}`` with
    # each list that holds a value. Not ``tags``, the catalog's keywords.
    dataflow_categories: dict[str, list[str]] | None = None

    @property
    def dir_name(self) -> str:
        return f"{self.id}@{self.major}"


def is_photo_of_tiles(collection: dict[str, Any] | None) -> bool:
    """Whether the dataset whose manifest's ``collection`` block is
    *collection* is a photo kept as map tiles: the block has ``tiles``, their
    size and zooms. Such a dataset holds one row that says which photo it is,
    and its tiles are downloaded for what reads them. Every other collection,
    one GeoTIFF of an area among them, has none."""
    return isinstance(collection, dict) and isinstance(collection.get("tiles"), dict)


def shown_format(dataset_format: str | None, collection: dict[str, Any] | None) -> str | None:
    """The format a dataset is shown, counted and filtered by: ``endpoint``
    for a photo of map tiles, whose format is ``collection`` for node code and
    in its manifest. The twin of the page's ``shownFormat``."""
    return "endpoint" if is_photo_of_tiles(collection) else dataset_format


def _require_str(raw: object, field_name: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ManifestError(f"manifest.{field_name} must be a non-empty string")
    return raw.strip()


def _optional_count(raw: object, field_name: str, *, where: str) -> int | None:
    """A count such as ``rowCount``: None when absent, else an integer."""
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ManifestError(f"{where}.{field_name} must be an integer") from exc


def _parse_download_on_first_use(raw: dict[str, Any], *, where: str) -> tuple[str, ...]:
    """The optional ``downloadOnFirstUse``, checked as the package manifests'
    reader checks it (``packages/domain/download_on_first_use.py``, imported
    here, not with this module: ``packages`` imports this module while it
    loads). A dataset names only its ``dataFile``, the one file a reader
    downloads."""
    from utk_curio.backend.app.packages.domain.download_on_first_use import (
        FIELD,
        DownloadOnFirstUseError,
        clean_download_on_first_use,
    )

    field = f"{where}.{FIELD}"
    try:
        paths = clean_download_on_first_use(raw.get(FIELD), where=field)
    except DownloadOnFirstUseError as exc:
        raise ManifestError(str(exc)) from exc
    data_file = str(raw.get("dataFile") or "").strip()
    for path in paths:
        if path != data_file:
            raise ManifestError(
                f"{field} names {path!r}: a dataset names only its dataFile ({data_file!r}), "
                "the file a pip install downloads"
            )
    return paths


def _parse_manifest(raw: dict[str, Any], *, where: str) -> DatasetManifest:
    dataset_id = _require_str(raw.get("id"), "id")

    compatibility = raw.get("compatibility") or {}
    if not isinstance(compatibility, dict):
        raise ManifestError(f"{where}.compatibility must be an object")
    major_raw = compatibility.get("major", 1)
    try:
        major = int(major_raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ManifestError(f"{where}.compatibility.major must be an integer") from exc

    try:
        DatasetId.parse_dir(f"{dataset_id}@{major}")
    except Exception as exc:
        raise ManifestError(f"{where}.id is not a valid dataset id: {dataset_id!r}") from exc

    fmt = _require_str(raw.get("format"), "format").lower()
    if fmt not in SUPPORTED_FORMATS:
        raise ManifestError(f"{where}.format must be one of {sorted(SUPPORTED_FORMATS)}")

    tags_raw = raw.get("tags") or []
    if not isinstance(tags_raw, list):
        raise ManifestError(f"{where}.tags must be an array")
    tags = [str(tag) for tag in tags_raw]
    dataflow_categories = _parse_dataflow_categories(raw.get("dataflowCategories"), where=where)

    schema = raw.get("schema")
    if schema is not None and not isinstance(schema, dict):
        raise ManifestError(f"{where}.schema must be an object when present")

    discovery_source = raw.get("discoverySource")
    if discovery_source is not None:
        if not isinstance(discovery_source, dict):
            raise ManifestError(f"{where}.discoverySource must be an object when present")
        # Bounded: every value in it came off a remote portal, and a manifest is
        # read on every catalog listing. ``parameters`` (the answers a download
        # was narrowed by, such as an area's box) keeps its shape, bounded the
        # way a collection block is.
        discovery_source = {
            str(k)[:64]: (
                _bounded(v, depth=1) if k == "parameters" and isinstance(v, dict)
                else v if isinstance(v, (int, float, bool))
                else str(v)[:512]
            )
            for k, v in list(discovery_source.items())[:16]
            if v is not None
        }

    collection = raw.get("collection")
    if collection is not None:
        if not isinstance(collection, dict):
            raise ManifestError(f"{where}.collection must be an object when present")
        collection = _bounded(collection, depth=0)
    if fmt == "collection" and not collection:
        raise ManifestError(f"{where}.collection is required for a collection dataset")

    feature_count = _optional_count(raw.get("featureCount"), "featureCount", where=where)
    row_count = _optional_count(raw.get("rowCount"), "rowCount", where=where)

    return DatasetManifest(
        id=dataset_id,
        name=_require_str(raw.get("name"), "name"),
        version=_require_str(raw.get("version"), "version"),
        format=fmt,
        description=str(raw.get("description") or ""),
        publisher=str(raw.get("publisher") or "Data Catalog"),
        license=str(raw.get("license") or ""),
        tags=tags,
        data_file=_require_str(raw.get("dataFile"), "dataFile"),
        major=major,
        download_on_first_use=_parse_download_on_first_use(raw, where=where),
        created_at=str(raw.get("createdAt") or "") or None,
        updated_at=str(raw.get("updatedAt") or "") or None,
        source_updated_at=str(raw.get("sourceUpdatedAt") or "") or None,
        feature_count=feature_count,
        row_count=row_count,
        schema=schema,
        source_label=str(raw.get("sourceLabel") or raw.get("publisher") or "Data Catalog") or None,
        source_encoding=str(raw.get("sourceEncoding") or "") or None,
        group_id=str(raw.get("groupId") or "") or None,
        layer_name=str(raw.get("layerName") or "") or None,
        producer_node_id=str(raw.get("producerNodeId") or "") or None,
        producer_node_type=str(raw.get("producerNodeType") or "") or None,
        producer_dataflow_id=str(raw.get("producerDataflowId") or "") or None,
        producer_dataflow_name=str(raw.get("producerDataflowName") or "") or None,
        upstream_inputs=(
            [dict(entry) for entry in raw.get("upstreamInputs") if isinstance(entry, dict)]
            if isinstance(raw.get("upstreamInputs"), list)
            else None
        ),
        discovery_source=discovery_source,
        collection=collection,
        dataflow_categories=dataflow_categories,
    )


def _parse_dataflow_categories(raw: object, *, where: str) -> dict[str, list[str]] | None:
    """The optional ``dataflowCategories``, cleaned by the package manifests'
    reader so the two catalogs clean it alike; a wrong type is refused. The
    reader is imported here, not with this module: ``packages`` imports this
    module while it loads."""
    from utk_curio.backend.app.packages.domain.dataflow_categories import (
        FIELD,
        DataflowCategoriesError,
        clean_dataflow_categories,
    )

    try:
        return clean_dataflow_categories(raw, where=f"{where}.{FIELD}")
    except DataflowCategoriesError as exc:
        raise ManifestError(str(exc)) from exc


def _bounded(value: Any, *, depth: int) -> Any:
    """A JSON value cut to a size a listing can afford to read every time."""
    if isinstance(value, dict):
        if depth > 3:
            return None
        return {
            str(k)[:64]: _bounded(v, depth=depth + 1)
            for k, v in list(value.items())[:32]
            if v is not None
        }
    if isinstance(value, list):
        return [_bounded(v, depth=depth + 1) for v in value[:64]]
    if isinstance(value, (int, float, bool)):
        return value
    return str(value)[:512]


def build_manifest_dict(manifest: DatasetManifest) -> dict[str, Any]:
    """Serialise a DatasetManifest to a complete JSON-ready dict.

    Every known field is always present but two: ``dataflowCategories``,
    written after ``tags`` when the dataset declares some, and
    ``downloadOnFirstUse``, written after ``dataFile`` when it names a file.
    Optional fields
    that carry no value are written as ``null`` (or ``""`` for string fields
    that are semantically empty rather than absent).  This ensures that
    manifest.json files on disk are self-describing and forward-compatible.
    """
    return {
        "id": manifest.id,
        "name": manifest.name,
        "version": manifest.version,
        "format": manifest.format,
        "description": manifest.description or "",
        "publisher": manifest.publisher or "",
        "license": manifest.license or "",
        "tags": list(manifest.tags),
        **(
            {"dataflowCategories": {key: list(values) for key, values in manifest.dataflow_categories.items()}}
            if manifest.dataflow_categories
            else {}
        ),
        "dataFile": manifest.data_file,
        # Only a dataset whose data file a pip install downloads has it.
        **(
            {"downloadOnFirstUse": list(manifest.download_on_first_use)}
            if manifest.download_on_first_use
            else {}
        ),
        "compatibility": {"major": manifest.major},
        "sourceLabel": manifest.source_label or "",
        "rowCount": manifest.row_count,
        "featureCount": manifest.feature_count,
        "schema": manifest.schema,
        "createdAt": manifest.created_at or None,
        "updatedAt": manifest.updated_at or None,
        "sourceUpdatedAt": manifest.source_updated_at or None,
        "sourceEncoding": manifest.source_encoding or None,
        "groupId": manifest.group_id or None,
        "layerName": manifest.layer_name or None,
        "producerNodeId": manifest.producer_node_id or None,
        "producerNodeType": manifest.producer_node_type or None,
        "producerDataflowId": manifest.producer_dataflow_id or None,
        "producerDataflowName": manifest.producer_dataflow_name or None,
        "upstreamInputs": (
            [dict(entry) for entry in manifest.upstream_inputs]
            if manifest.upstream_inputs
            else None
        ),
        "discoverySource": dict(manifest.discovery_source) if manifest.discovery_source else None,
        "collection": dict(manifest.collection) if manifest.collection else None,
    }


def _past_the_cap(verb: str) -> str:
    """The words a manifest.json of more than
    :data:`MAX_DATASET_MANIFEST_BYTES` is refused in: *verb* is ``takes`` or
    ``would take``."""
    from utk_curio.common.json_zlib import limit_in_words

    return f"manifest.json {verb} more than {limit_in_words(MAX_DATASET_MANIFEST_BYTES)}, more than Curio reads"


#: Why a manifest.json that would nest deeper than :func:`manifest_json`
#: writes is not written.
_NESTED_TOO_DEEP_TO_WRITE = "manifest.json would be nested too deep to write"


def manifest_json(raw: dict[str, Any]) -> str:
    """The text of a manifest.json that holds *raw*: indented by two spaces,
    its characters as they are. One that would take more than
    :data:`MAX_DATASET_MANIFEST_BYTES`, which :func:`_read_manifest_json`
    refuses, raises :class:`ManifestTooLarge` in its place, and one that
    holds a value nested deeper than Python's indented writer goes, about
    1,000 levels, :class:`ManifestTooDeep`."""
    try:
        text = json.dumps(raw, indent=2, ensure_ascii=False)
    except RecursionError as exc:
        raise ManifestTooDeep(_NESTED_TOO_DEEP_TO_WRITE) from exc
    if len(text.encode("utf-8")) > MAX_DATASET_MANIFEST_BYTES:
        raise ManifestTooLarge(_past_the_cap("would take"))
    return text


def manifest_text(manifest: DatasetManifest) -> str:
    """The text :func:`write_manifest` writes for *manifest*
    (:func:`manifest_json`)."""
    return manifest_json(build_manifest_dict(manifest))


def write_manifest(manifest: DatasetManifest, dataset_root: Path) -> None:
    """Write a complete manifest.json to *dataset_root*, replacing any
    existing file. One whose text would take more than
    :data:`MAX_DATASET_MANIFEST_BYTES` raises :class:`ManifestError` before
    the file is opened (:func:`manifest_text`)."""
    manifest_path = dataset_root / "manifest.json"
    manifest_path.write_text(manifest_text(manifest), encoding="utf-8")


def replace_manifest(manifest: DatasetManifest, dataset_root: Path) -> None:
    """:func:`write_manifest` for a dataset already in place: a temp file in
    the same folder, then ``os.replace``, so a reader finds the whole old
    manifest or the whole new one, never a half-written file."""
    manifest_path = dataset_root / "manifest.json"
    partial = manifest_path.with_name(f".{manifest_path.name}.{uuid.uuid4().hex}.part")
    try:
        partial.write_text(manifest_text(manifest), encoding="utf-8")
        os.replace(partial, manifest_path)
    finally:
        partial.unlink(missing_ok=True)


_NESTED_TOO_DEEP = "manifest.json is nested too deep to read"


def _read_manifest_json(dataset_root: Path) -> dict[str, Any]:
    """The object in *dataset_root*'s manifest.json, read as UTF-8 JSON. A
    file of more than :data:`MAX_DATASET_MANIFEST_BYTES` is refused in words,
    unparsed (:class:`ManifestTooLarge`): by its size before it is read, and
    by what the read took, which stops a byte past that cap, for one that
    grew after its size was read."""
    manifest_path = dataset_root / "manifest.json"
    if not manifest_path.is_file():
        raise ManifestError(f"missing manifest.json in {dataset_root}")
    with open(manifest_path, "rb") as handle:
        if os.fstat(handle.fileno()).st_size > MAX_DATASET_MANIFEST_BYTES:
            raise ManifestTooLarge(_past_the_cap("takes"))
        data = handle.read(MAX_DATASET_MANIFEST_BYTES + 1)
    if len(data) > MAX_DATASET_MANIFEST_BYTES:
        raise ManifestTooLarge(_past_the_cap("takes"))
    try:
        raw = json.loads(data.decode("utf-8"))
    except ValueError as exc:
        # Not UTF-8, not JSON, or a number longer than Python reads.
        raise ManifestError(f"manifest.json is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise ManifestTooDeep(_NESTED_TOO_DEEP) from exc
    if not isinstance(raw, dict):
        raise ManifestError("manifest.json must be a JSON object")
    return raw


def _read_manifest(dataset_root: Path) -> DatasetManifest:
    """*dataset_root*'s manifest.json, read and parsed."""
    raw = _read_manifest_json(dataset_root)
    try:
        return _parse_manifest(raw, where="manifest.json")
    except RecursionError as exc:
        # A list the JSON reader took, nested deeper than the parser's walk of
        # a collection block or a download's parameters goes.
        raise ManifestTooDeep(_NESTED_TOO_DEEP) from exc


def load_dataset_manifest(dataset_root: Path) -> DatasetManifest:
    manifest = _read_manifest(dataset_root)
    expected_dir = f"{manifest.id}@{manifest.major}"
    if dataset_root.name != expected_dir:
        raise ManifestError(
            f"directory name {dataset_root.name!r} does not match manifest id {expected_dir!r}"
        )
    return manifest


def load_dataset_manifest_from_dir(dataset_root: Path) -> DatasetManifest:
    """Load manifest without enforcing directory-name match (staging/catalog scan)."""
    return _read_manifest(dataset_root)
