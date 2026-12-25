"""A dataset of several parts, exported as one zip (#1335).

The Data Catalog's Export of a bundle, of a node's live output of several
parts, or of a layer group gives the zip the sandbox's writer makes
(``sandbox/util/bundle_zip.py``), the one a Data Export node fed the same
parts writes: a file per part named after its label, and ``bundle.json``.

- A saved bundle: its parts as its ``bundle.json`` lists and labels them.
- A live output of several parts (a tuple, or a list or dict that holds
  frames): its parts as the store holds them, labelled as saving the output
  labels them (``install.bundle.resolve_output_bundle_parts``). The caller
  checks first that it may read the output, as for a single live file. A
  list or dict part is read up to the size ``file_meta.json_zlib_bytes``
  reads, and a part that holds more is refused in words that name it.
- A layer group: the dict of its layers by name that ``curio_load_data``
  gives for it (``layer_group.named_layers``), each read as its own id is,
  a JSON layer up to the same size.

A part whose compressed JSON is cut short or is not zlib's, and a layer whose
compressed JSON is cut short, are refused, 500, in words that say a part
could not be decompressed.

The read ``bundle.zip`` writes the zip (``backend/app/reads.py``), in a
process of the sandbox's own when isolation is on, each part read only when
the zip writes it. The zip is kept in a folder of its own, which goes as soon
as the download's response holds the zip open (``cleanup``); a part the zip
cannot hold, or one that is gone, is refused and leaves nothing. A folder
this process cannot make, or a zip the download cannot open now, is refused
as a read that cannot be made now, 503, and leaves nothing either
(``test_a_zip_export_whose_read_cannot_be_made_now_answers_503_and_leaves_nothing``).
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable

from utk_curio.backend.app.datasets.application.export import _download_name
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError

#: What a zip is served as.
ZIP_MIMETYPE = "application/zip"


def _zip_target(title: str, options: dict[str, Any], files: list[str]) -> dict[str, Any]:
    """Write the zip the read ``bundle.zip`` makes of *files* with *options*,
    as ``download_target`` answers: the file, its name ``<title>.zip``, and
    the folder to remove as soon as the download's response holds it open.
    That folder is this process's own: one it cannot make (an ``OSError``)
    is refused as a read that cannot be made now, 503 ``runner-unavailable``
    (``reads._made_here``)."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    with reads._made_here("Could not make a folder for this read"):
        folder = Path(tempfile.mkdtemp(prefix="curio-export-"))
    path = folder / "export.zip"
    done = False
    try:
        reads.read("bundle.zip", files, options, into=path)
        done = True
    except ReadRefused as refused:
        raise DatasetCatalogError(str(refused), refused.status) from None
    except (ReadFailed, SandboxTransportError) as failed:
        raise DatasetCatalogError(f"This dataset could not be exported: {failed}", 500) from None
    finally:
        if not done:
            shutil.rmtree(folder, ignore_errors=True)
    return {
        "download_name": _download_name(title, ".zip"),
        "mimetype": ZIP_MIMETYPE,
        "path": str(path),
        "cleanup": str(folder),
    }


def saved_bundle_zip(title: str, bundle_path: str) -> dict[str, Any]:
    """The zip of the bundle dataset whose ``bundle.json`` is *bundle_path*."""
    return _zip_target(title, {"of": "saved"}, [str(bundle_path)])


def _gone() -> DatasetCatalogError:
    return DatasetCatalogError("A part of this output is gone: run its node again to export it.", 404)


def _stored_part(part, container: str, files: list[str]) -> dict[str, Any]:
    """How the zip reads *part* (``install.bundle.BundlePart``) as a node
    reads it after the store (``parsers.load_from_duckdb``): a scalar by the
    value its row holds, and any other part from its file, added to *files*
    (``reads/kinds.py``'s ``_stored_part``). A part that is gone, or that a
    zip cannot hold, is refused."""
    from utk_curio.backend.app.datasets.install.bundle import (
        FRAME_KINDS,
        ROW_ONLY_KINDS,
        _artifact_value_row,
        _frame_meta,
        _row_value,
    )

    entry = {"label": part.label, "key": part.key if container == "dict" else None}
    if part.kind in ROW_ONLY_KINDS:
        row = _artifact_value_row(part.artifact_id, part.session_id)
        if row is None:
            raise _gone()
        return {**entry, "value_json": json.dumps(_row_value(part.kind, row))}
    source = part.source_path
    if source is None or not source.is_file():
        raise _gone()
    if part.kind in FRAME_KINDS:
        entry["encoded"] = _frame_meta(part.meta_json)[1]
        read_as = part.kind
    elif part.kind == "raster":
        read_as = "raster"
    elif part.kind in ("list", "dict"):
        read_as = "json"
    else:
        raise DatasetCatalogError(f"A part of this output is a {part.kind}, which a zip cannot hold.", 400)
    files.append(str(source))
    return {**entry, "read_as": read_as, "input": len(files) - 1}


def live_bundle_zip(title: str, art_id: str) -> dict[str, Any] | None:
    """The zip of the live output *art_id* of several parts, or None when it
    is not one. The caller has checked that it may read the output. Its list
    and dict parts are read up to ``file_meta``'s limit
    (``maxJsonBytes``)."""
    from utk_curio.backend.app.datasets.infrastructure import file_meta, sandbox_artifacts
    from utk_curio.backend.app.datasets.install.bundle import (
        BUNDLE_CONTAINERS,
        resolve_output_bundle_parts,
    )
    from utk_curio.backend.app.runs import kept

    session_id = kept.session_of(art_id)
    row = sandbox_artifacts.artifact_row(art_id, session_id)
    container = BUNDLE_CONTAINERS.get(row[0]) if row else None
    if container is None:
        return None
    try:
        children = json.loads(row[4]) if isinstance(row[4], str) else row[4]
    except (TypeError, ValueError):
        children = None
    parts = resolve_output_bundle_parts(art_id, session_id)
    if not isinstance(children, (list, dict)) or not parts or len(parts) != len(children):
        raise _gone()
    files: list[str] = []
    described = [_stored_part(part, container, files) for part in parts]
    return _zip_target(title, {
        "of": "live", "container": container, "parts": described,
        "maxJsonBytes": file_meta.MAX_PARSED_COUNT_BYTES,
    }, files)


def layer_group_zip(
    title: str, members: list[dict[str, Any]], resolve: Callable[[dict[str, Any]], str | None],
) -> dict[str, Any]:
    """The zip of a layer group whose layers are *members*, in its order: a
    dict of its layers by name, each read as ``curio_load_data`` reads its
    id, from the file *resolve* gives its item, a JSON layer up to
    ``file_meta``'s limit (``maxJsonBytes``)."""
    from utk_curio.backend.app.datasets.domain.catalog_item import execution_format
    from utk_curio.backend.app.datasets.domain.layer_group import named_layers
    from utk_curio.backend.app.datasets.infrastructure import file_meta

    by_id = {member.get("id"): member for member in members}
    files, layers = [], []
    for name, member_id in named_layers(members):
        member = by_id[member_id]
        path = resolve(member)
        if not path or not Path(path).is_file():
            raise DatasetCatalogError(f"The layer {name} of this group is not available for export.", 404)
        how = execution_format(member)
        files.append(str(path))
        layers.append({"name": name, "format": how.get("format"), "layerType": how.get("layerType")})
    return _zip_target(
        title, {"of": "layers", "layers": layers, "maxJsonBytes": file_meta.MAX_PARSED_COUNT_BYTES}, files,
    )
