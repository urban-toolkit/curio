"""Add a model source's model to the Model Catalog, as a model package in the user's store.

The model half of :mod:`application.acquire`: a Hugging Face repo becomes a
model package (kind ``model``) of the user's own, as a portal's file becomes a
Data Catalog dataset. The provider chooses the files
(``providers/huggingface_models.py``); here they are fetched, each through the
transport with the model ceiling, into what becomes the package's
``models/``. The package's ``model`` block is written from what the repo says:
its labels from ``config.json``, an ONNX graph's input from
``preprocessor_config.json``, the weights' license from the model card. Its
node is the one the source's manifest names (``provider.options.node``), read
from the shared catalog (``packages.service.model_node``), its code naming the
model; its type, and what a dataflow that uses it is filed under
(``dataflowCategories``), are that node's package's. The packages install it
(``packages.service.install_downloaded_model``), the packages that node's
package names, and the libraries.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from utk_curio.backend.app.common.user_storage import user_key_segment, users_base
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    CredentialRequired,
    DiscoveryError,
)
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.infrastructure.transport import DiscoveryTransportError
from utk_curio.backend.app.discovery.providers.autark_osm import Cancelled
from utk_curio.backend.app.discovery.providers.huggingface_models import (
    MAX_MODEL_BYTES,
    PART_SUFFIX,
    ModelPlan,
    unwritable,
    unwritable_file,
)
from utk_curio.common import json_text

#: The libraries each runtime needs, declared in the model package's
#: ``dependencies.python`` and installed with it. torch 2.6 is the first to
#: load weights without running pickled code by default.
RUNTIME_DEPS = {
    "onnx": {"onnxruntime": ">=1.17"},
    "transformers": {"torch": ">=2.6", "transformers": ">=4.45", "safetensors": ">=0.4"},
}

#: Where a Transformers checkpoint's files go under the package's ``models/``:
#: a model block's entry is a path under ``models/``, never the folder itself.
CHECKPOINT_DIR = "checkpoint"

#: ImageNet's, which a preprocessor config that names none means.
_IMAGENET_MEAN = [0.485, 0.456, 0.406]
_IMAGENET_STD = [0.229, 0.224, 0.225]

#: The most characters a file's whole path may have on Windows while long
#: paths are off, its default: ``MAX_PATH``, 260, less the character that
#: ends a path.
WINDOWS_PATH_CHARS = 259
#: The most a folder's may have there: ``MAX_PATH`` less the 12 an 8.3 name
#: in it needs, less the character that ends a path.
WINDOWS_FOLDER_CHARS = 247


def _long_paths_off() -> bool:
    """Whether this is Windows with long paths off, where a whole path may
    have at most :data:`WINDOWS_PATH_CHARS` characters and a folder's
    :data:`WINDOWS_FOLDER_CHARS`. Windows says so for this process, by its
    setting and Python's own (``RtlAreLongPathsEnabled``, whose answer is
    one byte); off when it cannot be asked."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        enabled = ctypes.WinDLL("ntdll").RtlAreLongPathsEnabled
        enabled.restype = ctypes.c_ubyte
        enabled.argtypes = []
        return not enabled()
    except (AttributeError, OSError):
        return True


def _windows_refusal(plan: ModelPlan, target: Path) -> CapabilityUnsupported | None:
    """The refusal of *plan* on Windows with long paths off, when a file of
    it would download under *target* at a path, its download suffix with it,
    longer than :data:`WINDOWS_PATH_CHARS`, or in a folder longer than
    :data:`WINDOWS_FOLDER_CHARS`: Windows would refuse to write it, in its
    own words. Each path is measured as Windows measures it: as the download
    writes it, made whole (``os.path.abspath``), its links (a junction, a
    drive subst made) unread. None anywhere else, and when every file fits."""
    if not _long_paths_off():
        return None
    for path, _size in plan.files:
        placed = Path(os.path.abspath(target / path))
        file_chars = len(str(placed)) + len(PART_SUFFIX)
        folder_chars = len(str(placed.parent))
        if file_chars > WINDOWS_PATH_CHARS:
            said = f"its path would be {file_chars} characters long, and Windows takes {WINDOWS_PATH_CHARS}"
        elif folder_chars > WINDOWS_FOLDER_CHARS:
            said = (f"its folder's path would be {folder_chars} characters long, "
                    f"and Windows takes {WINDOWS_FOLDER_CHARS}")
        else:
            continue
        return CapabilityUnsupported(
            f"{plan.repo} lists a file Windows cannot store here while long paths are off, {path!r}: "
            f"{said}. Turn on long paths in Windows, or start Curio from a folder with a shorter path"
        )
    return None


#: The most bytes of a model's ``config.json`` or ``preprocessor_config.json``
#: an add reads (:func:`read_config`).
MAX_CONFIG_BYTES = 16 * 1024 * 1024


def read_config(weights: Path, name: str, repo: str) -> dict[str, Any]:
    """The JSON object of the file *name* among the model *repo*'s files in
    *weights*, read up to :data:`MAX_CONFIG_BYTES` bytes: one past them
    raises :class:`DiscoveryError` saying so, and so does one that cannot be
    read or holds no JSON, or JSON nested too deep to read. A JSON value that
    is no object reads as an empty one."""
    try:
        with open(weights / name, "rb") as handle:
            data = handle.read(MAX_CONFIG_BYTES + 1)
    except OSError as exc:
        raise DiscoveryError(f"{repo}: its {name} could not be read") from exc
    if len(data) > MAX_CONFIG_BYTES:
        raise DiscoveryError(f"{repo}: its {name} is larger than Curio reads ({MAX_CONFIG_BYTES:,} bytes)")
    try:
        value = json_text.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise DiscoveryError(f"{repo}: its {name} could not be read") from exc
    return value if isinstance(value, dict) else {}


def labels_of(config: dict[str, Any]) -> list[str]:
    """``config.json``'s ``id2label``, in channel order."""
    raw = config.get("id2label") if isinstance(config.get("id2label"), dict) else {}
    try:
        ordered = sorted(((int(k), str(v)) for k, v in raw.items()), key=lambda kv: kv[0])
    except (TypeError, ValueError):
        return []
    if [k for k, _v in ordered] != list(range(len(ordered))):
        return []
    return [v.strip()[:80] or str(k) for k, v in ordered]


def onnx_input(pre: dict[str, Any]) -> dict[str, Any]:
    """An ONNX graph's input, from ``preprocessor_config.json``."""
    size = pre.get("size")
    if isinstance(size, dict) and "height" in size and "width" in size:
        height, width = int(size["height"]), int(size["width"])
    elif isinstance(size, dict) and "shortest_edge" in size:
        height = width = int(size["shortest_edge"])
    elif isinstance(size, int):
        height = width = size
    else:
        height = width = 512
    height, width = max(8, min(height, 8192)), max(8, min(width, 8192))
    out: dict[str, Any] = {"width": width, "height": height, "dtype": "float32", "layout": "NCHW",
                           "scale": float(pre.get("rescale_factor") or 1 / 255) if pre.get("do_rescale", True) else 1.0}
    if pre.get("do_normalize", True):
        out["mean"] = [float(v) for v in (pre.get("image_mean") or _IMAGENET_MEAN)][:3]
        out["std"] = [float(v) for v in (pre.get("image_std") or _IMAGENET_STD)][:3]
    return out


class ModelAcquire:
    """Turns one model source row into a model package in the user's store.

    The packages service says whether *user* already holds the row's model,
    whether it may add one, and the row a client is shown for the package it
    added."""

    def __init__(
        self,
        *,
        user: Any,
        user_key: str,
        provider_for: Callable[[DiscoverySourceManifest], Any],
    ) -> None:
        self.user = user
        self.user_key = user_key
        self._provider_for = provider_for

    def already_held(self, manifest: DiscoverySourceManifest, repo: str) -> dict[str, Any] | None:
        from utk_curio.backend.app.packages import service as packages

        return packages.downloaded_model_package(self.user_key, manifest.dir_name, repo)

    def acquire(
        self,
        manifest: DiscoverySourceManifest,
        repo: str,
        *,
        refresh: bool = False,
        progress: Callable[[int, int | None], None] | None = None,
        stage: Callable[[str], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Fetch *repo*'s files and add them as a model package. Returns
        ``{model, dependencies, alreadyPresent, unchanged}``."""
        from utk_curio.backend.app.packages import service as packages

        held = self.already_held(manifest, repo)
        if held is not None and not refresh:
            return {"model": held, "alreadyPresent": True, "unchanged": True}
        # Refused before anything is fetched: a guest on a --deploy instance
        # adds no model, whatever its runtime needs (#623).
        refusal = packages.model_add_refusal(self.user)
        if refusal:
            raise CapabilityUnsupported(refusal)
        # The node the package gets, before anything is fetched: a source that
        # names none, or a node the catalog does not hold, adds no model.
        try:
            node = packages.model_node(manifest.provider.options.get("node"))
        except packages.PackageServiceError as exc:
            raise CapabilityUnsupported(str(exc)) from exc
        provider = self._provider_for(manifest)
        if stage is not None:
            stage("Reading the model's files…")
        plan: ModelPlan = provider.plan(repo)
        # Refused before anything is fetched, for the reason a package install
        # would be: the model's runtime libraries are installed with it.
        needs = RUNTIME_DEPS[plan.runtime]
        refusal = packages.model_library_refusal(self.user) if needs else None
        if refusal:
            raise CapabilityUnsupported(f"{plan.repo} needs {', '.join(needs)}: {refusal}")
        work = (
            users_base() / user_key_segment(self.user_key) / "discovery" / "tmp"
            / f"model{uuid.uuid4().hex[:16]}"
        )
        # The package's models/: an ONNX repo's files at their own paths, a
        # checkpoint's in a folder of its own.
        files = work / "models"
        weights = files if plan.runtime == "onnx" else files / CHECKPOINT_DIR
        try:
            self._fetch(provider, plan, weights, progress=progress, stage=stage, cancelled=cancelled)
            package = self._package_manifest(manifest, plan, weights, held=held, node=node)
            if stage is not None:
                stage("Adding to your Model Catalog…")
            installed = packages.install_downloaded_model(
                self.user_key, files, package, sources={node.template["source"]: node.code_for(package["id"])},
                replace=held is not None,
            )
        except packages.InstallerError as exc:
            raise DiscoveryError(f"{plan.repo} could not be added: {exc}") from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)
        report = None
        if needs:
            if stage is not None:
                stage(f"Installing {', '.join(needs)}…")
            report = packages.install_downloaded_model_deps(self.user_key, installed)
        model = packages.model_package_row(installed)
        return {"model": model, "dependencies": report, "alreadyPresent": False, "unchanged": False}

    def _fetch(self, provider, plan: ModelPlan, target: Path, *, progress, stage, cancelled) -> None:
        """Fetch *plan*'s files into *target*. The plan, whoever made it, is
        checked before its first file is fetched by the rule its provider
        reads a listing with (``unwritable_file``): each file lands under a
        name of its own, which no other file, and no download in progress,
        shares once case is folded. On Windows with long paths off, each
        file's whole path there, and its folder's, must fit what Windows
        takes (:func:`_windows_refusal`)."""
        unsafe = unwritable_file(path for path, _size in plan.files)
        if unsafe is not None:
            raise unwritable(plan.repo, unsafe)
        total = plan.total_bytes
        done = 0
        root = target.resolve()
        too_long = _windows_refusal(plan, target)
        if too_long is not None:
            raise too_long
        for index, (path, size) in enumerate(plan.files, start=1):
            if cancelled is not None and cancelled():
                raise Cancelled()
            destination = target / path
            # Checked before any folder is made: a repo names its own files.
            resolved = destination.resolve()
            if resolved == root or not resolved.is_relative_to(root):
                raise unwritable(plan.repo, path)
            if stage is not None:
                stage(f"Downloading {path} ({index} of {len(plan.files)})…")
            destination.parent.mkdir(parents=True, exist_ok=True)
            part = destination.with_name(destination.name + PART_SUFFIX)
            base = done

            def _progress(written: int, _declared: int | None) -> None:
                if progress is not None:
                    progress(base + written, total)

            try:
                with part.open("wb") as handle:
                    def sink(chunk: bytes, _write=handle.write) -> None:
                        if cancelled is not None and cancelled():
                            raise Cancelled()
                        _write(chunk)

                    provider.transport.download(
                        provider.file_url(plan, path), sink,
                        max_bytes=size + 1024 * 1024, ceiling=MAX_MODEL_BYTES, progress=_progress,
                    )
            except DiscoveryTransportError as exc:
                if any(f"answered {code}" in str(exc) for code in (401, 403)):
                    raise CredentialRequired(
                        f"Hugging Face refused {plan.repo}"
                        + (": accept its terms on huggingface.co" if plan.gated else "")
                        + ", then add a Hugging Face token that may read it in API Settings"
                    ) from exc
                raise
            part.replace(destination)
            done += destination.stat().st_size

    def _package_manifest(
        self, manifest: DiscoverySourceManifest, plan: ModelPlan, weights: Path, *, held: dict[str, Any] | None,
        node: Any,
    ) -> dict[str, Any]:
        """The model package's manifest for *plan*'s files in *weights*: a new
        ``imported.x<hex>`` id, or *held*'s id and date for a refresh, and
        *node* (``packages.service.ModelNode``) its node, with the packages
        that node's package names, its model's type and what it declares in
        ``dataflowCategories``."""
        from utk_curio.backend.app.common.record_clock import utc_now

        labels = labels_of(read_config(weights, "config.json", plan.repo))
        publisher = plan.repo.split("/", 1)[0]
        block: dict[str, Any] = {
            "type": node.model_type,
            "runtime": plan.runtime,
            "labels": labels,
            "license": plan.license or "See the model's page on Hugging Face",
            "publisher": publisher,
            "homepage": f"{manifest.provider.base_url}/{plan.repo}",
            "sizeBytes": sum(path.stat().st_size for path in weights.rglob("*") if path.is_file()),
            "discoverySource": {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": plan.repo,
                "revision": plan.revision,
                "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
        }
        if plan.runtime == "onnx":
            if not labels:
                raise CapabilityUnsupported(f"{plan.repo} names no labels for its output in config.json")
            block["entry"] = f"models/{plan.graph}"
            block["input"] = onnx_input(read_config(weights, "preprocessor_config.json", plan.repo))
        else:
            block["entry"] = f"models/{CHECKPOINT_DIR}"
            if plan.architecture:
                block["discoverySource"]["architecture"] = plan.architecture
        now = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
        package: dict[str, Any] = {
            "id": str(held["id"]) if held is not None else f"imported.x{uuid.uuid4().hex[:12]}",
            "kind": "model",
            "name": plan.repo,
            "version": "1.0.0",
            "compatibility": {"major": 1},
            "createdAt": str((held or {}).get("createdAt") or now),
            "description": f"{plan.repo} from Hugging Face, commit {plan.revision[:12]}.",
            "publisher": publisher,
            # The package's code is its node's, copied from the node its
            # source names, as that node's package licenses it.
            "license": "MIT",
            "permissions": [],
            "dependencies": {"js": {}, "packages": dict(node.packages), "python": dict(RUNTIME_DEPS[plan.runtime])},
            "model": block,
            "templates": [dict(node.template)],
        }
        if node.dataflow_categories:
            package["dataflowCategories"] = dict(node.dataflow_categories)
        return package
