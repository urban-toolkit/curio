"""Export/download serialization and dataflow lineage helpers.

Module-level pure functions extracted from :mod:`listing`:

* producer / consumer lineage — recover the producing node and downstream
  consumers of a dataset from a dataflow spec (used by list + usage);
* export serialization — re-serialize a stored parquet dataset to the format
  the user sees (GeoJSON / CSV) and build a friendly, filesystem-safe download
  name (used by ``CatalogListing.download_target``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from utk_curio.backend.app.datasets.domain.code_refs import (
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
    group_id: str | None = None,
) -> list[dict[str, Any]] | None:
    """Consumer node refs (``[{nodeId, nodeType}]``) if *spec*'s dataflow uses
    *dataset_id*, else ``None``. An empty list means the dataflow uses/owns the
    dataset (e.g. produced or installed) but no node consumes it downstream.
    With *dir_name*, a ``dataflow.datasets`` ref uses it only when it names
    that folder, or names none (a legacy ref, or one whose folder is no text).
    *group_id* is the id of the layer group *dataset_id* is a layer of
    (``layer_group.group_of``): a node whose code or dataset widget names it
    uses the dataset as one that names *dataset_id* does, since
    ``curio_load_data("<group id>")`` reads each of the group's layers.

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

    # The ids by which a node's code or dataset widget names the dataset: its
    # own, and its layer group's.
    names = [dataset_id, group_id] if group_id else [dataset_id]
    for node in nodes:
        if not isinstance(node, dict):
            continue
        refs = (node.get("metadata") or {}).get("datasetRefs") or []
        # A literal ``curio_data_path("<id>")`` in the node's own source is a
        # reference too, and is the common one: the shipped examples carry no
        # bindings at all, only loaders that name the dataset in code (#250).
        # Treated exactly like a binding from here on, so a code-referencing
        # loader is a carrier and a code-referencing compute node is a consumer.
        # The scan of a node's source costs O(len(code)), including the
        # early-exit path, so a caller asking about many datasets against one
        # spec would scan every node's source once per dataset. The browse page
        # does exactly that. It can hand us the ids per node instead, scanned
        # once, and the answer here becomes a set lookup.
        if not include_code_refs:
            in_code = False
        else:
            named = (
                code_ids_by_node.get(node.get("id") or "", ())
                if code_ids_by_node is not None
                else {*dataset_ids_in_code(node_code(node)), *dataset_widget_ids(node)}
            )
            in_code = any(name in named for name in names)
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

    Both are written by the read ``geo.geojson`` (``backend/app/reads.py``,
    ``kinds.geo_geojson``), which reads the file: by the sandbox, in a
    process of its own, when isolation is on; a read that cannot be made now
    raises its refusal, 503 (:func:`_export_of`). One geopandas does not
    read as geospatial data, such as one with no *active* geometry column,
    is ordinary tabular data, written as CSV.

    Returns ``(payload_bytes, extension, mimetype)``.
    """
    geo, payload = _export_of(path)
    if geo:
        return payload, ".geojson", "application/geo+json"
    return payload, ".csv", "text/csv"


def _export_of(path: Path) -> tuple[bool, bytes]:
    """``(geo, payload)``: the file the read ``geo.geojson`` writes of the
    Parquet file at *path*, its GeoJSON when it answers that geopandas reads
    geospatial data there (*geo*), else its CSV. The folder it is written to
    is this process's own: one it cannot make (an ``OSError``) is refused as
    a read that cannot be made now, 503 ``runner-unavailable``
    (``reads._made_here``), and so is the file when it cannot be opened now
    to be read back (``reads.made_file_opened_now``)."""
    import shutil
    import tempfile

    from utk_curio.backend.app import reads

    with reads._made_here("Could not make a folder for this read"):
        folder = Path(tempfile.mkdtemp(prefix="curio-export-"))
    try:
        target = folder / "export"
        answer = reads.read("geo.geojson", [path], into=target)
        with reads.made_file_opened_now():
            return bool(isinstance(answer, dict) and answer.get("geo")), target.read_bytes()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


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
