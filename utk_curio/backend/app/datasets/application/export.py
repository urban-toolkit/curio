"""Export/download serialization and dataflow lineage helpers.

Module-level pure functions extracted from :mod:`listing`:

* producer / consumer lineage — recover the producing node and downstream
  consumers of a dataset from a dataflow spec (used by list + usage);
* export serialization — re-serialize a stored parquet dataset to the format
  the user sees (GeoJSON / CSV) and build a friendly, filesystem-safe download
  name (used by ``CatalogListing.download_target``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from utk_curio.backend.app.datasets.domain.code_refs import (
    code_refers_to_dataset,
    dataset_ids_in_code,
    dataset_widget_ids,
    node_code,
)
from utk_curio.backend.app.datasets.domain.constants import FORMAT_TO_EXTENSION


def _producer_node_id_for(
    nodes: list, dataset_id: str, dataflow_id: str | None = None
) -> str | None:
    """The node id whose computed output is ``dataset_id``.

    Matches on the *node* segment (the last dotted segment), so it works for
    both the namespaced (``computed.<dataflow>.<node>``) and the legacy
    (``computed.<node>``) id forms. When the id is namespaced AND *dataflow_id*
    is supplied, the dataflow segment must also match — so a node id reused in a
    different dataflow is not misidentified as this dataset's producer.
    """
    if not dataset_id.startswith("computed."):
        return None
    from utk_curio.backend.app.datasets.install.installer import (
        dataflow_segment_from_computed_id,
        node_segment_from_computed_id,
        sanitize_node_id_segment,
    )

    node_seg = node_segment_from_computed_id(dataset_id)
    if node_seg is None:
        return None
    df_seg = dataflow_segment_from_computed_id(dataset_id)
    if df_seg is not None and dataflow_id is not None and sanitize_node_id_segment(dataflow_id) != df_seg:
        return None
    for node in nodes:
        if not isinstance(node, dict):
            continue
        nid = node.get("id")
        if nid and sanitize_node_id_segment(nid) == node_seg:
            return nid
    return None


def resolve_upstream_inputs(spec: dict[str, Any], node_id: str) -> list[dict[str, Any]]:
    """Upstream inputs feeding *node_id* in *spec*'s dataflow.

    Returns one entry per direct upstream source: producer nodes wired into
    *node_id* (``{"nodeId", "nodeType"?}``) and any dataset refs applied to it
    (``{"datasetId"}``). Order-stable and de-duplicated. Empty when the spec has
    no dataflow or the node has no inputs. Backend-derived so lineage is the
    single source of truth (no frontend contract for upstream).
    """
    if not isinstance(spec, dict) or not node_id:
        return []
    dataflow = spec.get("dataflow")
    if not isinstance(dataflow, dict):
        return []

    nodes = dataflow.get("nodes") or []
    edges = dataflow.get("edges") or []
    node_type_by_id = {
        node["id"]: node.get("type")
        for node in nodes
        if isinstance(node, dict) and node.get("id")
    }

    inputs: list[dict[str, Any]] = []
    seen: set[str] = set()

    for edge in edges:
        if not isinstance(edge, dict) or edge.get("type") == "Interaction":
            continue
        if edge.get("target") != node_id:
            continue
        source = edge.get("source")
        if not source or f"node:{source}" in seen:
            continue
        seen.add(f"node:{source}")
        inputs.append({"nodeId": source, "nodeType": node_type_by_id.get(source)})

    for node in nodes:
        if not isinstance(node, dict) or node.get("id") != node_id:
            continue
        refs = (node.get("metadata") or {}).get("datasetRefs") or []
        # Same gap as the consumer helper, and it has to close with it: a node
        # whose only reference is a curio_data_path call in its code really
        # does take that dataset as an input, and leaving it out here would make
        # upstream lineage contradict the downstream answer on the same spec
        # (#250).
        for ref in [*refs, *dataset_ids_in_code(node_code(node)), *dataset_widget_ids(node)]:
            if isinstance(ref, str) and f"ds:{ref}" not in seen:
                seen.add(f"ds:{ref}")
                inputs.append({"datasetId": ref})
        break

    return inputs


def _dataset_producer_in_spec(
    spec: dict[str, Any], dataset_id: str, dataflow_id: str | None = None
) -> dict[str, Any] | None:
    """The producer node (``{nodeId, nodeType}``) for *dataset_id* in *spec*'s
    dataflow, or ``None`` when this dataflow does not produce it.

    A computed dataset's id encodes its producer node id
    (``computed.<dataflow>.<sanitized-nodeId>``), so the producing node — and its
    type — can be recovered from the dataflow that still contains that node.
    Pass *dataflow_id* so a node id reused in another dataflow is not
    misattributed (the id's dataflow segment must match).
    """
    if not isinstance(spec, dict):
        return None
    dataflow = spec.get("dataflow")
    if not isinstance(dataflow, dict):
        return None
    nodes = dataflow.get("nodes") or []
    producer_id = _producer_node_id_for(nodes, dataset_id, dataflow_id)
    if producer_id is None:
        return None
    node_type = None
    for node in nodes:
        if isinstance(node, dict) and node.get("id") == producer_id:
            node_type = node.get("type")
            break
    return {"nodeId": producer_id, "nodeType": node_type}


#: The name a dataflow saved before node packages gives the Data Loading node.
_LEGACY_DATA_LOADING = "DATA_LOADING"
#: The built-in Data Loading node, for a type no manifest holds a template for.
_BUILTIN_DATA_LOADING = "curio.builtin/data-loading"
#: The template flag of a node that loads a dataset (``packages.TEMPLATE_FLAGS``).
_LOADS_DATASET = "loadsDataset"


def loads_data(node_type: Any, packages: Any = None) -> bool:
    """Whether a node of *node_type* brings the dataset it names into its
    dataflow, as the Data Loading node does: its template declares
    ``loadsDataset``, the flag the agents read (``source_grounding.loads_dataset``).
    Read through *packages* (a ``TemplateGrammars``, the account's;
    ``TemplateGrammars.for_account()`` when None), so a template named like
    Data Loading is not one, a package's own loader that declares the flag is,
    and a template that declares nothing is not, whatever its category and
    ports. A type that no manifest holds a template for loads data when it is
    the built-in Data Loading node, by its id or its name before node
    packages. The canvas's twin is ``loadsData`` in
    ``registry/declaredNodes.ts``."""
    from utk_curio.backend.app.packages.service import unversioned_node_type
    from utk_curio.backend.app.projects.template_grammars import node_template

    if node_type == _LEGACY_DATA_LOADING:
        return True
    if not isinstance(node_type, str) or not node_type:
        return False
    flags = node_template(node_type, packages).flags
    if flags is not None:
        return _LOADS_DATASET in flags
    return unversioned_node_type(node_type) == _BUILTIN_DATA_LOADING


def _dataset_consumer_nodes_in_spec(
    spec: dict[str, Any],
    dataset_id: str,
    dataflow_id: str | None = None,
    code_ids_by_node: dict[str, set[str]] | None = None,
    include_code_refs: bool = True,
    packages: Any = None,
    dir_name: str | None = None,
) -> list[dict[str, Any]] | None:
    """Consumer node refs (``[{nodeId, nodeType}]``) if *spec*'s dataflow uses
    *dataset_id*, else ``None``. An empty list means the dataflow uses/owns the
    dataset (e.g. produced or installed) but no node consumes it downstream.
    With *dir_name*, a ``dataflow.datasets`` ref uses it only when it names
    that folder, or names none (a legacy ref, or one whose folder is no text).

    *dataflow_id* is used only to attribute the *producer* correctly (see
    :func:`_producer_node_id_for`); ref/binding-based usage is still detected in
    any dataflow so cross-dataflow consumption is reported.

    Mirrors the frontend lineage resolver: the dataset enters the flow through
    *carrier* nodes, the computed producer and any node that loads it
    (:func:`loads_data`, read through *packages*), and is consumed by the
    nodes wired downstream of those carriers. A carrier's own binding is NOT
    consumption, so a dropped-but-unconnected loader registers no downstream
    usage. A non-loading node with the dataset applied (a binding) is a
    genuine consumer.
    """
    if not isinstance(spec, dict):
        return None
    dataflow = spec.get("dataflow")
    if not isinstance(dataflow, dict):
        return None

    nodes = dataflow.get("nodes") or []
    edges = dataflow.get("edges") or []
    datasets = dataflow.get("datasets") or []
    if packages is None:
        from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

        packages = TemplateGrammars.for_account()

    node_type_by_id = {
        node["id"]: node.get("type")
        for node in nodes
        if isinstance(node, dict) and node.get("id")
    }

    uses = False
    consumer_ids: list[str] = []
    seen: set[str] = set()
    carrier_ids: set[str] = set()

    producer_id = _producer_node_id_for(nodes, dataset_id, dataflow_id)
    if producer_id is not None:
        uses = True
        carrier_ids.add(producer_id)

    def add_consumer(nid: str | None) -> None:
        if nid and nid not in seen and nid not in carrier_ids:
            seen.add(nid)
            consumer_ids.append(nid)

    for ref in datasets:
        folder = ref.get("dirName") if isinstance(ref, dict) else None
        if isinstance(ref, dict) and dataset_id in (ref.get("datasetId"), ref.get("id")) and (
                dir_name is None or not isinstance(folder, str) or not folder or folder == dir_name):
            uses = True

    for node in nodes:
        if not isinstance(node, dict):
            continue
        refs = (node.get("metadata") or {}).get("datasetRefs") or []
        # A literal ``curio_data_path("<id>")`` in the node's own source is a
        # reference too, and is the common one: the shipped examples carry no
        # bindings at all, only loaders that name the dataset in code (#250).
        # Treated exactly like a binding from here on, so a code-referencing
        # loader is a carrier and a code-referencing compute node is a consumer.
        # ``code_refers_to_dataset`` costs O(len(code)) per call, including the
        # early-exit path, so a caller asking about many datasets against one
        # spec would scan every node's source once per dataset. The browse page
        # does exactly that. It can hand us the ids per node instead, scanned
        # once, and the answer here becomes a set lookup.
        if not include_code_refs:
            in_code = False
        elif code_ids_by_node is not None:
            in_code = dataset_id in code_ids_by_node.get(node.get("id") or "", ())
        else:
            in_code = code_refers_to_dataset(node_code(node), dataset_id) or dataset_id in dataset_widget_ids(node)
        if dataset_id in refs or in_code:
            uses = True
            nid = node.get("id")
            if loads_data(node.get("type"), packages):
                if nid:
                    carrier_ids.add(nid)  # loader = source/carrier, not a consumer
            else:
                add_consumer(nid)  # dataset applied to a node → genuine consumer

    if carrier_ids:
        for edge in edges:
            if not isinstance(edge, dict) or edge.get("type") == "Interaction":
                continue
            if edge.get("source") in carrier_ids and edge.get("target"):
                add_consumer(edge["target"])

    if not uses:
        return None
    return [{"nodeId": nid, "nodeType": node_type_by_id.get(nid)} for nid in consumer_ids]


DOWNLOAD_MIMETYPES: dict[str, str] = {
    ".csv": "text/csv",
    ".json": "application/json",
    ".geojson": "application/geo+json",
    ".parquet": "application/vnd.apache.parquet",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".shp": "application/octet-stream",
    ".onnx": "application/octet-stream",
    ".nc": "application/x-netcdf",
    ".zip": "application/zip",
}


def _serialize_parquet_for_export(path: Path) -> tuple[bytes, str, str]:
    """Deserialize a stored parquet dataset and re-serialize it to the data type
    it represents — GeoJSON for geospatial data, CSV for plain tabular data.

    Parquet is an internal storage format; exports should match what the user
    sees in the preview, so a GeoDataFrame round-trips to GeoJSON and a plain
    DataFrame to CSV.

    Returns ``(payload_bytes, extension, mimetype)``.
    """
    import pandas as pd

    # GeoParquet carries geo metadata; ``gpd.read_parquet`` succeeds only for
    # geospatial data and decodes the geometry column to real shapely geometries.
    geo_frame = None
    try:
        import geopandas as gpd

        geo_frame = gpd.read_parquet(path)
    except Exception:  # noqa: BLE001 — not geospatial / no geo metadata
        geo_frame = None

    from utk_curio.sandbox.util.parsers import restore_parquet_sidecar

    from utk_curio.sandbox.util.codec import active_geometry_name

    # A GeoParquet file can still have no *active* geometry column. There is no
    # GeoJSON to write in that case (``to_json`` would raise), so treat it as
    # ordinary tabular data and fall through to the CSV path below.
    if geo_frame is not None and active_geometry_name(geo_frame) is None:
        geo_frame = None

    if geo_frame is not None:
        # Decode JSON-encoded object columns (the <file>.decode.json sidecar) so
        # list/dict properties export as real values, not double-encoded strings.
        geo_frame = restore_parquet_sidecar(
            geo_frame, path, geometry_col=active_geometry_name(geo_frame)
        )
        # ``to_json`` serializes feature properties via ``json.dumps``, which
        # can't natively encode pandas/numpy temporal values (e.g. Timestamp).
        # Forward ``default=str`` so those fall back to their string form rather
        # than raising "Object of type Timestamp is not JSON serializable".
        text = geo_frame.to_json(default=str)
        # ``to_json`` writes a bare Infinity, -Infinity or NaN for a float
        # that is not finite, which a strict GeoJSON reader refuses. The file
        # gets null in its place, as the preview does (``finite_geojson``).
        # A file without such a token stays as ``to_json`` wrote it.
        if "Infinity" in text or "NaN" in text:
            from utk_curio.sandbox.util.parsers import finite_geojson

            text = json.dumps(finite_geojson(text), allow_nan=False)
        return (
            text.encode("utf-8"),
            ".geojson",
            "application/geo+json",
        )

    from utk_curio.sandbox.util.exports import write_csv

    # A table Curio stored keeps its index (codec._index_as_stored): its
    # levels are columns of the CSV, as the preview shows them.
    frame = pd.read_parquet(path)
    frame = restore_parquet_sidecar(frame, path)
    return write_csv(frame).encode("utf-8"), ".csv", "text/csv"


def _download_extension(path: Path, fmt: str | None) -> str:
    """Prefer the real file extension; fall back to the dataset format's."""
    return path.suffix.lower() or FORMAT_TO_EXTENSION.get(fmt or "", "")


def _download_name(title: str, extension: str) -> str:
    """Build a friendly, filesystem-safe download filename from the dataset's
    display title plus the canonical extension.

    Preserves the human-readable title (spaces and casing) so the exported file
    matches the name shown in the catalog, only stripping characters that are
    illegal in filenames.
    """
    import re

    # Replace path separators, reserved characters, and dots with a space, then
    # collapse whitespace. Dots are stripped from the stem so the only dot in the
    # final filename is the one separating the extension.
    cleaned = re.sub(r'[\\/:*?"<>|.\x00-\x1f]+', " ", title.strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    stem = cleaned or "dataset"
    return f"{stem}{extension}"
