"""Find the datasets a node's code refers to.

A node can reach a dataset two ways: a *binding*, recorded in
``node.metadata.datasetRefs`` when the dataset is dragged onto it, and a literal
``curio_load_data("<id>")`` (or ``curio_data_path`` / ``curio_load_collection``)
call in the node's own source. The second is the
common one. Curio's shipped examples all use it, because a hand-written or
generated loader is just code, and the generators emit exactly this call.

This scanner used to exist only twice, in two places that needed it for
execution: ``api/routes.py`` (resolving ids to real paths before a run) and the
frontend's ``datasetIdsInCode``. Lineage had no equivalent, so a dataset
referenced only in code was invisible to the usage helper while being perfectly
visible to the thing that ran it (#250, and the backend half of what #205 fixed
on the canvas).

Kept in ``domain/`` so the lineage path and the execution path share one answer
rather than two that can drift.
"""

from __future__ import annotations

import ast
import re
from pathlib import PurePosixPath, PureWindowsPath

from utk_curio.common import shared_constants

#: How node code names a catalog's item, a dataset's, a collection's or a
#: model's: the one id the generators write (``catalogCode.json``, which the
#: canvas's scanners read too), so they only ever emit ids this scan can find.
ITEM_ID = shared_constants.read("catalogCode")["itemId"]

#: Literal ``curio_load_data("<id>")`` calls in node code, and the two other ways
#: a node names a dataset: ``curio_data_path`` (its file, for a reader of your
#: own) and ``curio_load_collection`` (a collection, whose index is the dataset's
#: data file). Single or double quotes are
#: accepted because users edit the generated code, and the backreference means a
#: mismatched pair is not a reference at all. The id is the call's first
#: argument; options may follow it, as ``curio_load_data("<id>", bounds=...)``.
DATASET_PATH_CALL_RE = re.compile(
    r"""(?:curio_load_data|curio_data_path|curio_load_collection)\(\s*(["'])(""" + ITEM_ID + r""")\1\s*[,)]"""
)

#: The calls that may read a collection, for the ids whose files a node will
#: read: ``curio_load_collection``, and ``curio_load_data`` on a collection id
#: (the resolver keeps only the ids that are collections).
COLLECTION_CALL_RE = re.compile(
    r"""(?:curio_load_collection|curio_load_data)\(\s*(["'])(""" + ITEM_ID + r""")\1\s*[,)]"""
)

#: Literal ``curio_load_model("<id>")`` calls: the Model Catalog's models a node
#: runs, with the same id (the frontend's ``modelIdsInCode`` reads it too). Not
#: a dataset reference, so not in ``DATASET_PATH_CALL_RE``.
MODEL_CALL_RE = re.compile(
    r"""curio_load_model\(\s*(["'])(""" + ITEM_ID + r""")\1\s*\)"""
)

#: Bound the work against pathological or generated code. Shared with the
#: execution path, which has always had this cap.
MAX_DATASET_IDS = 32

#: The most models one node's code names.
MAX_MODEL_IDS = 8


def dataset_ids_in_code(code: object, *, limit: int = MAX_DATASET_IDS) -> list[str]:
    """Dataset ids referenced by literal calls in *code*, in first-seen order.

    Returns ``[]`` for anything that is not a string. The substring fast path
    matters: this runs over every node of every project when the catalog counts
    consumers, and most nodes never mention a dataset.

    Only literal calls are found. An id built at runtime is not a reference this
    can see, which is the same limitation the execution resolver has always had
    and is why the result is used to *add* usage, never to deny it.
    """
    if not isinstance(code, str) or (
        "curio_load_" not in code and "curio_data_path" not in code
    ):
        return []
    ids: list[str] = []
    for match in DATASET_PATH_CALL_RE.finditer(code):
        dataset_id = match.group(2)
        if dataset_id not in ids:
            ids.append(dataset_id)
        if len(ids) >= limit:
            break
    return ids


def is_whole_path(text: object) -> bool:
    """Whether *text* is the path of a folder or a file from the root or from a
    drive: ``/data/records``, ``C:/data/records``. No catalog's id is
    (:data:`ITEM_ID`)."""
    return isinstance(text, str) and (PurePosixPath(text).is_absolute() or PureWindowsPath(text).is_absolute())


def local_paths_in_code(code: object, *, limit: int = MAX_DATASET_IDS) -> list[str]:
    """The folders and files outside Curio that *code*, a Python node's, names:
    each whole path a ``curio_data_path("<path>")`` call holds as text, read as
    Python reads that text.

    The code is parsed, so a call in a comment names nothing: a path that is
    not there stops its node. Neither does an empty text, nor a path the code
    puts together, which the call itself refuses as the node runs.
    """
    if not isinstance(code, str) or "curio_data_path" not in code:
        return []
    from utk_curio.backend.app.execution.tile_calls import _parsed

    parsed = _parsed(code)
    named = [
        node.args[0].value for node in ast.walk(parsed[0])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "curio_data_path"
        and node.args and isinstance(node.args[0], ast.Constant) and is_whole_path(node.args[0].value)
    ] if parsed else []
    return list(dict.fromkeys(named))[:limit]


def node_code(node: object) -> str:
    """The source carried by a saved spec node, or ``""``.

    Saved specs put it at the top level as ``content`` (sibling of ``metadata``),
    which is NOT where the frontend canvas keeps it (``node.data.code``). The two
    shapes meeting here is exactly the kind of thing that made lineage disagree
    with itself, so the lookup is named rather than inlined.
    """
    if not isinstance(node, dict):
        return ""
    content = node.get("content")
    return content if isinstance(content, str) else ""


#: A whole catalog id, as a dataset widget holds one.
_ITEM_ID_RE = re.compile(ITEM_ID)


def dataset_widget_ids(node: object) -> list[str]:
    """The ids a saved spec *node*'s dataset widgets hold, first seen first:
    each one's value, or every choice of one an input picks
    (``options.pickedBy``), which loads whichever its input's value picks. A
    node reads them through ``curio_load_data([!! data !!])``, which names
    none in its code until a run writes it in, so a scan of what a dataflow
    reads adds these to the ids its code names."""
    if not isinstance(node, dict) or not isinstance(node.get("metadata"), dict):
        return []
    widgets = node["metadata"].get("widgets")
    ids: list[str] = []
    for widget in widgets if isinstance(widgets, list) else []:
        if not isinstance(widget, dict) or widget.get("type") != "dataset":
            continue
        options = widget.get("options") if isinstance(widget.get("options"), dict) else {}
        choices = options.get("choices")
        if "pickedBy" in options:
            held = list(choices.values()) if isinstance(choices, dict) else []
        else:
            held = [widget["value"] if "value" in widget else widget.get("default")]
        for value in held:
            if isinstance(value, str) and _ITEM_ID_RE.fullmatch(value) and value not in ids:
                ids.append(value)
    return ids


def model_ids_in_code(code: object, *, limit: int = MAX_MODEL_IDS) -> list[str]:
    """Model ids referenced by literal ``curio_load_model`` calls, first seen first."""
    if not isinstance(code, str) or "curio_load_model" not in code:
        return []
    ids: list[str] = []
    for match in MODEL_CALL_RE.finditer(code):
        if match.group(2) not in ids:
            ids.append(match.group(2))
        if len(ids) >= limit:
            break
    return ids


def collection_ids_in_code(code: object, *, limit: int = MAX_DATASET_IDS) -> list[str]:
    """Ids a node may read as a collection: literal ``curio_load_collection``
    and ``curio_load_data`` calls. Callers keep the ones that are collections."""
    if not isinstance(code, str) or "curio_load_" not in code:
        return []
    ids: list[str] = []
    for match in COLLECTION_CALL_RE.finditer(code):
        if match.group(2) not in ids:
            ids.append(match.group(2))
        if len(ids) >= limit:
            break
    return ids
