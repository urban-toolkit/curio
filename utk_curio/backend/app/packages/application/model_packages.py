"""Where a model package's weights are read from: for a node's ``curio_load_model`` and for an export.

A model package (kind ``model``) ships its weights under ``models/``, and its
``model`` block names the one a node runs (``domain/model_block.py``). Models
behave like nodes: ``curio_load_model("<id>")`` finds only a model package in
the user's store, added (Add, or a dataflow whose lockfile names it) or seeded
for the examples, the highest major of it; ``<id>@<major>`` names one major.
A package the store does not hold gives the node no model, and the sandbox's
``curio_load_model`` says to add it. The weights are read where they are:

- a package imported, published or downloaded into a user's store holds its
  own;
- a user's copy of a shipped package holds none (``seeding``,
  ``store_install.install_package_from_directory``), so they are read from the
  shared catalog's copy, ``packages/<dir>/models/``;
- on a pip install, a weight the pip package leaves out
  (``datasets/infrastructure/left_out_files.py``) is downloaded the first
  time it is needed into ``.curio/fetched/<commit>/packages/<dir>/``, checked
  against the release's record and against the package's ``integrity.json``;
- the weights a shipped package's ``fetch`` names (its model block's
  ``fetch``, ``domain/model_fetch.py``) are in neither git nor the pip
  package: a node's first run downloads them through the same code
  (``infrastructure/fetched_weights.py``), under the folder
  ``--model-weights-dir`` names, or a local start's default
  (``catalog_dir.model_weights_dir``), in a folder of their key (their
  revision, or the digest of the files a URL form names), or, where there is
  neither, into the catalog's copy of the package, where a node reads them in
  place (:func:`fetched_weights_folder`), each file stamped with its digest, so a
  later version of the package that names other digests downloads them
  again, and stacks that share the folder keep each version's.
  ``scripts/fetch_model_weights.py`` fetches them there ahead, stamped
  alike, and so does a start with ``--with-examples`` for the models the
  examples run (:func:`download_weights`, ``example_downloads``). A download that
  fails is reported for the node's run, and the model still resolves. Export,
  Publish and Save as package node refuse such a package
  (:func:`refuse_fetched_weights`).

The Model Catalog lists the model packages through the package listings,
filtered to kind ``model``; each says whether its weights download on first use
(:func:`weights_on_first_use`), and the text of its weights' license is served
from the account's copy or the catalog's (:func:`weights_license_text`). A
model downloaded from the Discovery Catalog becomes a model package in the
user's store (``model_downloads``). A template that ships no ``source`` opens
with the cell Curio writes for it (:func:`model_default_cell`).
"""

from __future__ import annotations

import contextlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from utk_curio import shipped as shipped_folders
from utk_curio.backend.app.common.egress_policy import url_host
from utk_curio.backend.app.packages.domain.default_cells import run_skeleton
from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.domain.manifest import ManifestError, PackageManifest
from utk_curio.backend.app.packages.domain.model_block import MODELS_DIR
from utk_curio.backend.app.packages.domain.model_fetch import fetched_root, source_url
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.infrastructure import fetched_weights
from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
from utk_curio.backend.app.packages.repositories import catalog_dir as packages_catalog_dir
from utk_curio.backend.app.packages.repositories.archive import is_non_content_filename
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.store import list_user_packages, package_dir

log = logging.getLogger(__name__)


class ModelWeightsUnavailable(PackageServiceError):
    """A model package's weights could not be had: not in the copy, not in the
    catalog, or a download that failed. The message says which."""

    def __init__(self, message: str) -> None:
        super().__init__(message, 502)


def _model_manifest(folder: Path) -> PackageManifest | None:
    """The manifest of the model package in *folder*, or None for a node
    package, a missing folder or one that cannot be read."""
    try:
        manifest = load_package_manifest(folder)
    except (ManifestError, OSError, ValueError):
        return None
    return manifest if manifest.kind == "model" and manifest.model is not None else None


def is_model_package(folder: Path) -> bool:
    """Whether *folder* holds a model package (manifest kind ``model``)."""
    return _model_manifest(folder) is not None


def fetched_weights_probe_url() -> str | None:
    """Where Hugging Face serves one file that a model package Curio ships
    names in its model block's ``fetch``: /monitor's status row asks it with
    a HEAD. Of the first such package by folder name whose ``fetch`` reads
    from Hugging Face, never one whose files each name a URL of their own, the
    first file it lists in git rather than Git LFS, else its first file. Read
    from the packages Curio ships alone, never an account's or another catalog
    root's, so no package anyone added sets where the row asks. None when no
    shipped package names weights to fetch from Hugging Face."""
    root = shipped_folders.path("packages")
    folders = sorted(folder for folder in root.iterdir() if folder.is_dir()) if root.is_dir() else []
    for folder in folders:
        manifest = _model_manifest(folder)
        fetch = manifest.model.fetch if manifest is not None else None
        if fetch is None or fetch.by_url:
            continue
        item = next((each for each in fetch.files if each.git_sha1 is not None), fetch.files[0])
        return source_url(fetch, item.path)
    return None


def holds_weights(folder: Path, manifest: PackageManifest) -> bool:
    """Whether *folder* holds the entry *manifest*'s model block names: for
    weights its ``fetch`` names, every file the block lists."""
    entry = folder / manifest.model.entry
    if manifest.model.fetch is not None:
        return all((entry / item.path).is_file() for item in manifest.model.fetch.files)
    if manifest.model.runtime == "transformers":
        return (entry / "config.json").is_file()
    return entry.is_file()


def fetched_weights_root(manifest: PackageManifest, shipped: Path) -> Path:
    """Where this Curio keeps the weights the catalog's model package
    *manifest*, in *shipped*, names in its model block's ``fetch``: the
    folder of the block's key (``ModelFetch.key``, its revision or the digest
    of the files a URL form names) in the package's folder under
    ``--model-weights-dir`` when that flag is set, else *shipped* itself,
    each laid out as the package is, its entry under it."""
    weights_dir = packages_catalog_dir.model_weights_dir()
    if weights_dir is None:
        return shipped
    return fetched_root(weights_dir, manifest.package_id, manifest.major, manifest.model.fetch.key)


def fetched_weights_folder(manifest: PackageManifest, shipped: Path) -> Path | None:
    """:func:`fetched_weights_root` when every file the block lists is in
    place there, stamped with the digest the block names
    (``fetched_weights.missing_files``), else None: before their first
    download, after one that stopped, and once the block names other digests,
    which download again. Reads the stamps, never the weights."""
    folder = fetched_weights_root(manifest, shipped)
    return None if fetched_weights.missing_files(manifest.model.fetch, folder / manifest.model.entry) else folder


def _catalog_fetch(manifest: PackageManifest) -> tuple[PackageManifest, Path] | None:
    """The catalog's copy of the model package *manifest* and its folder,
    when that copy names its weights in its ``fetch``, for the same entry:
    the shipped block, whose source a download trusts. None for any other
    package."""
    shipped = (packages_catalog_dir.catalog_root() / manifest.dir_name).resolve()
    catalog_manifest = _model_manifest(shipped)
    if (
        catalog_manifest is None or catalog_manifest.model.fetch is None
        or catalog_manifest.model.entry != manifest.model.entry
    ):
        return None
    return catalog_manifest, shipped


def fetched_weights_of(manifest: PackageManifest, folder: Path) -> Path | None:
    """Where this Curio reads the weights the ``fetch`` of the model package
    *manifest*, the copy in *folder*, names: *folder* itself when it is an
    account's own copy that holds them, else the catalog's copy's
    (:func:`fetched_weights_folder`), so the catalog's own folder counts
    only without ``--model-weights-dir``. None when they are not here."""
    shipped = (packages_catalog_dir.catalog_root() / manifest.dir_name).resolve()
    if Path(folder).resolve() != shipped and holds_weights(folder, manifest):
        return folder
    found = _catalog_fetch(manifest)
    return None if found is None else fetched_weights_folder(*found)


def _downloaded_fetched_weights(manifest: PackageManifest) -> Path | None:
    """The folder whose entry holds the weights the catalog's copy of the
    model package *manifest* names in its ``fetch``, downloaded now on their
    first use (``infrastructure/fetched_weights.py``). None for a package
    whose catalog copy names none, and for a download that failed, which is
    reported for the node's run (``left_out_files.failures``)."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    found = _catalog_fetch(manifest)
    if found is None:
        return None
    catalog_manifest, shipped = found
    try:
        return fetched_weights.download(catalog_manifest, fetched_weights_root(catalog_manifest, shipped))
    except left_out_files.LeftOutFileUnavailable:
        return None


@dataclass(frozen=True)
class ListedModelPackage:
    """A model package one account can add or run, as the Model Catalog lists it.

    *folder* is where its manifest is read: the account's copy when that copy
    holds its own weights (imported, published or downloaded), else the
    catalog's. *in_store* says which: an account's own model package, which it
    may remove, or one that ships with Curio."""

    manifest: PackageManifest
    folder: Path
    in_store: bool


def held_model_packages(user_key: str | None) -> list[ListedModelPackage]:
    """The model packages in *user_key*'s store, the only ones its nodes run:
    each one's copy as *folder*, and *in_store* when the copy holds its own
    weights rather than reading a shipped package's in place. None without an
    account. A lock owner: it reads the user's store under the seed lock
    (memo dev/99)."""
    if not user_key:
        return []
    held: list[ListedModelPackage] = []
    with package_seed_lock(user_key, shared=True):
        for folder in list_user_packages(user_key):
            manifest = _model_manifest(folder)
            if manifest is not None:
                held.append(ListedModelPackage(manifest, folder, holds_weights(folder, manifest)))
    return held


def find_model_package(user_key: str | None, model_id: str) -> tuple[PackageManifest, Path] | None:
    """The model package *model_id* names (``<id>`` or ``<id>@<major>``) in
    *user_key*'s store, the highest major of it, or None: a model the store
    does not hold is not run, as a node whose package is not added is not.
    Chosen from the snapshot :func:`held_model_packages` reads under the lock."""
    want_id, _, want_major = str(model_id).partition("@")
    if want_major and not want_major.isdigit():
        return None
    wanted = f"{want_id}@{want_major}" if want_major else None
    found = [
        (held.manifest, held.folder) for held in held_model_packages(user_key)
        if held.manifest.package_id == want_id and held.folder.name == (wanted or held.manifest.dir_name)
    ]
    return max(found, key=lambda pair: pair[0].major, default=None)


def list_model_packages(user_key: str | None) -> list[ListedModelPackage]:
    """Every model package *user_key* can add or run, once per
    ``<id>@<major>``: those in the account's store that hold their own
    weights, then the catalog's. A user's copy of a catalog package holds none
    (seeded for the examples, or added), so the catalog's is the one listed. A
    weight a pip install has not fetched yet is not needed to list it."""
    listed: dict[str, ListedModelPackage] = {
        held.folder.name: held for held in held_model_packages(user_key) if held.in_store
    }
    root = packages_catalog_dir.catalog_root()
    if root.is_dir():
        for folder in sorted(entry for entry in root.iterdir() if entry.is_dir() and PACKAGE_DIR_RE.match(entry.name)):
            if folder.name in listed:
                continue
            manifest = _model_manifest(folder)
            if manifest is not None:
                listed[folder.name] = ListedModelPackage(manifest, folder.resolve(), False)
    return list(listed.values())


def _integrity(folder: Path) -> dict[str, str]:
    try:
        listed = json.loads((folder / "integrity.json").read_text(encoding="utf-8")).get("sha256")
    except (OSError, ValueError, AttributeError):
        return {}
    return listed if isinstance(listed, dict) else {}


def _fetched(dir_name: str, shipped: Path) -> Path | None:
    """The folder a pip install downloads the catalog copy's left-out weights
    into, each downloaded now if it is not there yet, or None when none of its
    weights is left out. Raises ``LeftOutFileUnavailable``, which the node's
    run reports (``left_out_files.failures``)."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    prefix = f"packages/{dir_name}/"
    missing = [
        repo_path for repo_path in left_out_files.left_out_paths()
        if repo_path.startswith(f"{prefix}{MODELS_DIR}/") and not (shipped / repo_path[len(prefix):]).exists()
    ]
    if not missing:
        return None
    integrity = _integrity(shipped)
    folder = None
    for repo_path in missing:
        rel = repo_path[len(prefix):]
        placed = left_out_files.fetch(repo_path, shipped / rel, expected_sha256=integrity.get(rel))
        folder = placed
        for _ in PurePosixPath(rel).parts:
            folder = folder.parent
    return folder


def weights_folder(manifest: PackageManifest, folder: Path) -> Path | None:
    """The folder whose ``models/`` holds the weights of the model package
    *manifest* in *folder*: *folder* itself when it holds them, else the
    catalog's copy of the same package, else the folder a pip install fetches
    that copy's left-out weights into, or, for weights a ``fetch`` names,
    :func:`fetched_weights_of`. None when none of them has them."""
    if manifest.model.fetch is not None:
        return fetched_weights_of(manifest, folder)
    if holds_weights(folder, manifest):
        return folder
    shipped = packages_catalog_dir.catalog_root() / manifest.dir_name
    catalog_manifest = _model_manifest(shipped)
    if catalog_manifest is None or catalog_manifest.model.entry != manifest.model.entry:
        return None
    if catalog_manifest.model.fetch is not None:
        return fetched_weights_folder(catalog_manifest, shipped.resolve())
    if holds_weights(shipped, catalog_manifest):
        return shipped.resolve()
    fetched = _fetched(manifest.dir_name, shipped)
    if fetched is None or not holds_weights(fetched, catalog_manifest):
        return None
    return fetched


def local_weights_folder(manifest: PackageManifest, folder: Path) -> Path | None:
    """:func:`weights_folder` without the download: *folder* when it holds the
    weights, else the catalog's copy of the same package when that does (or,
    for weights a ``fetch`` names, :func:`fetched_weights_of`), else None."""
    if manifest.model.fetch is not None:
        return fetched_weights_of(manifest, folder)
    if holds_weights(folder, manifest):
        return folder
    shipped = packages_catalog_dir.catalog_root() / manifest.dir_name
    catalog_manifest = _model_manifest(shipped)
    if catalog_manifest is None or catalog_manifest.model.entry != manifest.model.entry:
        return None
    if catalog_manifest.model.fetch is not None:
        return fetched_weights_folder(catalog_manifest, shipped.resolve())
    return shipped.resolve() if holds_weights(shipped, catalog_manifest) else None


def weights_on_first_use(manifest: PackageManifest, folder: Path) -> bool:
    """Whether a node's first run downloads the weights of the model package
    *manifest* in *folder*: neither the folder nor the catalog's copy holds
    them, and the catalog's copy names them in its ``fetch``, a file of them
    being in no other folder of the package under ``--model-weights-dir``
    either (``fetched_weights.to_download``), or a pip install left them out
    and none has been fetched yet. Nothing is downloaded to say so."""
    if local_weights_folder(manifest, folder) is not None:
        return False
    if manifest.model.fetch is not None:
        found = _catalog_fetch(manifest)
        return found is not None and bool(fetched_weights.to_download(found[0], fetched_weights_root(*found)))
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    prefix = f"packages/{manifest.dir_name}/{MODELS_DIR}/"
    left_out = [repo_path for repo_path in left_out_files.left_out_paths() if repo_path.startswith(prefix)]
    if not left_out:
        return False
    try:
        record = left_out_files.read_record()
    except ValueError:
        record = None
    if record is None:
        return True
    root = left_out_files.fetched_root(record.commit)
    return not all((root / repo_path).is_file() for repo_path in left_out)


#: Why Export, Publish and Save as package node refuse a model package whose
#: weights its ``fetch`` names, after what was refused.
FETCHED_WEIGHTS_REFUSED = (
    "{refused}: its weights come from {publisher} under their terms, and may be larger than the "
    "2 GiB a package carries. Each Curio downloads them the first time a node runs the model."
)

#: What Save as package node refuses of a node that loads such a model.
NODE_REFUSED = "A node that loads {name} cannot be saved as a package"


def refuse_fetched_weights(manifest: PackageManifest | None, refused: str) -> None:
    """Raise a 409 that says why when *manifest* is a model package whose
    weights its ``fetch`` names: they never travel in an archive. *refused*
    says what was refused, ``{name}`` standing for the package's name."""
    weights_from = fetched_from(manifest)
    if weights_from is not None:
        raise fetched_weights_refusal(refused, manifest.name or manifest.dir_name, weights_from)


def fetched_weights_refusal(refused: str, name: str, weights_from: str) -> PackageServiceError:
    """The refusal :func:`refuse_fetched_weights` raises, for the model *name*
    whose weights come from *weights_from*."""
    return PackageServiceError(
        FETCHED_WEIGHTS_REFUSED.format(refused=refused.format(name=name), publisher=weights_from), 409)


def fetched_from(manifest: PackageManifest | None) -> str | None:
    """Where the weights that a model package's ``fetch`` names come from, as
    the refusal says it: the model's publisher, else who serves them. None for
    a package with no ``fetch``."""
    if manifest is None or manifest.model is None or manifest.model.fetch is None:
        return None
    return manifest.model.publisher or _served_by(manifest.model.fetch)


def _served_by(fetch) -> str:
    """Who serves the weights *fetch* names, for a block that names no
    publisher: its Hugging Face repository, or the hosts its files' URLs
    name."""
    if not fetch.by_url:
        return f"Hugging Face ({fetch.huggingface})"
    return ", ".join(sorted({url_host(item.url) or item.url for item in fetch.files}))


def refuse_fetched_weights_in(folder: Path, refused: str) -> None:
    """:func:`refuse_fetched_weights` for the package in *folder*."""
    refuse_fetched_weights(_model_manifest(folder), refused)


def weights_license_text(user_key: str, dir_name: str) -> str:
    """The text of the weights license of the model package *dir_name* (its
    model block's ``licenseFile``): from *user_key*'s copy when it holds the
    file, else from the catalog's. A 404 for a node package, for weights with
    no license file, and for a package neither holds."""
    if not PACKAGE_DIR_RE.match(str(dir_name)):
        raise PackageServiceError(f"no package {dir_name!r}", 404)
    for folder in (package_dir(user_key, dir_name), packages_catalog_dir.catalog_root() / dir_name):
        manifest = _model_manifest(folder)
        if manifest is None or not manifest.model.license_file:
            continue
        path = (folder / manifest.model.license_file).resolve()
        if path.is_file() and folder.resolve() in path.parents:
            return path.read_text(encoding="utf-8", errors="replace")
    raise PackageServiceError(f"{dir_name} has no weights license text", 404)


def _graph_inputs(manifest: PackageManifest, folder: Path):
    """The arrays the ONNX graph of the model package in *folder* takes, read
    from weights already on this machine (``datasets.domain.onnx_model``), or
    None."""
    if manifest.model.runtime != "onnx":
        return None
    weights = local_weights_folder(manifest, folder)
    if weights is None:
        return None
    from utk_curio.backend.app.datasets.domain.onnx_model import graph_inputs

    graph = weights / manifest.model.entry
    try:
        with graph.open("rb") as handle:
            return graph_inputs(handle, graph.stat().st_size)
    except OSError:
        return None


def model_default_cell(manifest: PackageManifest, folder: Path) -> str:
    """The cell a node of the model package *manifest* in *folder* opens with
    when its template ships no ``source`` (``domain/default_cells.py``),
    whatever its model's type: the model opened in an onnxruntime session,
    and a ``session.run`` skeleton naming the arrays its graph takes.
    Nothing is downloaded for it."""
    return run_skeleton(manifest.package_id, _graph_inputs(manifest, folder))


def _used_by_the_dataflow(owners, model_id: str) -> bool:
    """Whether the model package *model_id* names in the dataflow owner's
    store (*owners*, ``project_packages.OwnersPackages``), as
    :func:`find_model_package` picks it there, is one the dataflow uses."""
    try:
        found = find_model_package(owners.store_key, model_id)
        return found is not None and owners.uses(found[1].name)
    except Exception as exc:  # noqa: BLE001 - the run's own store still answers
        log.warning("Could not read whether dataflow %s uses model %s: %s", owners.project_id, model_id, exc)
        return False


@dataclass(frozen=True)
class ResolvedModel:
    """Where a node's ``curio_load_model`` reads one model: *folder* holds its
    manifest and, unless *weights* says otherwise, its weights under
    ``models/``. *weights* is the folder under ``--model-weights-dir`` whose
    entry holds the weights a ``fetch`` names, which the sandbox reads in
    place, never staged."""

    folder: Path
    weights: Path | None = None


def _resolved(manifest: PackageManifest, folder: Path, *, download: bool) -> ResolvedModel | None:
    """Where the model package *manifest*, the store's copy in *folder*, is
    read from, or None when its weights cannot be had: with *download*, a
    pip install's left-out weights, or the weights the catalog's copy names
    in its ``fetch``, are downloaded first when this is their first use. A
    package whose weights a ``fetch`` names resolves to the catalog's copy
    even without them, so its node says they are not here rather than to
    add it."""
    if manifest.model.fetch is None:
        weights = weights_folder(manifest, folder) if download else local_weights_folder(manifest, folder)
        return None if weights is None else ResolvedModel(weights)
    weights = fetched_weights_of(manifest, folder)
    if weights is None and download:
        weights = _downloaded_fetched_weights(manifest)
    if weights == folder:
        return ResolvedModel(folder)
    shipped = (packages_catalog_dir.catalog_root() / manifest.dir_name).resolve()
    home = shipped if _model_manifest(shipped) is not None else folder
    return ResolvedModel(home, None if weights in (None, home) else weights)


def download_weights(manifest: PackageManifest, folder: Path) -> str | None:
    """Download the weights of the catalog's model package *manifest*, in
    *folder*, as the first run of a node that loads it does
    (:func:`_resolved`): None once they are here, or why they could not be
    had."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    with left_out_files.failures() as failed, contextlib.suppress(left_out_files.LeftOutFileUnavailable):
        _resolved(manifest, folder, download=True)
    return next(iter(failed.values()), None)


def _resolve_models(user_key: str | None, model_ids, owners, *, download: bool) -> dict[str, ResolvedModel]:
    """``{model id: ResolvedModel}`` for the model packages *model_ids* name
    that *user_key*'s store holds (:func:`resolve_model_dirs`)."""
    if owners is not None:
        ids = [str(model_id) for model_id in model_ids]
        theirs = [model_id for model_id in ids if _used_by_the_dataflow(owners, model_id)]
        return {
            **_resolve_models(
                user_key, [model_id for model_id in ids if model_id not in theirs], None, download=download,
            ),
            **_resolve_models(owners.store_key, theirs, None, download=download),
        }
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    out: dict[str, ResolvedModel] = {}
    for model_id in model_ids:
        try:
            found = find_model_package(user_key, model_id)
            if found is None:
                continue
            resolved = _resolved(*found, download=download)
        except left_out_files.LeftOutFileUnavailable:
            continue
        except (ManifestError, OSError, ValueError) as exc:
            log.warning("model package %s could not be resolved: %s", model_id, exc)
            continue
        if resolved is not None:
            out[str(model_id)] = resolved
    return out


def resolve_model_dirs(user_key: str | None, model_ids, *, owners=None) -> dict[str, str]:
    """``{model id: folder}`` for the model packages *model_ids* name that
    *user_key*'s store holds: the folder whose ``manifest.json`` and
    ``models/`` a node's ``curio_load_model`` reads, its weights downloaded
    first when this is their first use. An id that names no model package
    in the store, or whose left-out weights cannot be had, is left out: the
    sandbox's ``curio_load_model`` says to add it, or the run fails with the
    download's own error. A package whose weights its ``fetch`` names gives
    the catalog's copy, whose manifest says what they are, with them or with
    the failed download reported; :func:`resolve_model_weights` names where
    they are read in place.

    With *owners* (``project_packages.OwnersPackages``), the run is one of an
    editor the dataflow's owner invited: an id whose model package in her
    store the dataflow uses resolves from her store, as her own run's does,
    and any other id from *user_key*'s."""
    return {
        model_id: str(model.folder)
        for model_id, model in _resolve_models(user_key, model_ids, owners, download=True).items()
    }


def resolve_model_weights(user_key: str | None, model_ids, *, owners=None) -> dict[str, str]:
    """``{model id: folder}`` for the models of :func:`resolve_model_dirs`
    whose weights a ``fetch`` names, kept under ``--model-weights-dir``: the
    folder whose entry holds them, which a node reads in place. Empty without
    that flag, whose weights are in the folder :func:`resolve_model_dirs`
    gives. It downloads nothing: a run asks :func:`resolve_model_dirs` first,
    which did."""
    return {
        model_id: str(model.weights)
        for model_id, model in _resolve_models(user_key, model_ids, owners, download=False).items()
        if model.weights is not None
    }


def export_weights_folder(source: Path) -> Path | None:
    """The folder an export of *source* takes its weights from, when *source*
    is a model package that does not hold them (a user's copy of a shipped
    one): downloaded first on a pip install. None for a node package or one
    that holds its weights. Raises :class:`ModelWeightsUnavailable`, and a
    409 for a package whose weights its ``fetch`` names
    (:func:`refuse_fetched_weights`), which never leave this Curio."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    manifest = _model_manifest(source)
    refuse_fetched_weights(manifest, "{name} cannot be exported")
    if manifest is None or holds_weights(source, manifest):
        return None
    try:
        weights = weights_folder(manifest, source)
    except left_out_files.LeftOutFileUnavailable as exc:
        raise ModelWeightsUnavailable(str(exc)) from exc
    if weights is None:
        raise ModelWeightsUnavailable(
            f"{manifest.dir_name} cannot be exported: its weights ({manifest.model.entry}) are "
            "neither in your copy nor in the catalog"
        )
    return weights


def model_copy(user_key: str | None, model_id: str) -> tuple[dict, dict[str, Path]] | None:
    """What a package that copies the model *model_id* takes from it (Save as
    package node of a node that loads it): its manifest as written, whose
    ``model`` block and libraries the copy declares, and its files by
    package-relative path, every file of ``models/`` where its weights are (a
    pip install's left-out weight downloaded first) and its weights' license
    file. None when *user_key*'s store holds no such model, as a node's run
    finds none. Raises :class:`ModelWeightsUnavailable`, and a 409 for a
    model whose weights its ``fetch`` names (:func:`refuse_fetched_weights`)."""
    found = find_model_package(user_key, model_id)
    if found is None:
        return None
    manifest, folder = found
    refuse_fetched_weights(manifest, NODE_REFUSED)
    weights = folder if holds_weights(folder, manifest) else export_weights_folder(folder)
    raw = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    files: dict[str, Path] = {
        path.relative_to(weights).as_posix(): path
        for path in sorted((weights / MODELS_DIR).rglob("*"))
        if path.is_file() and not is_non_content_filename(path.name)
    }
    license_file = manifest.model.license_file
    if license_file:
        for base in (weights, folder):
            candidate = base / license_file
            if candidate.is_file():
                files[license_file] = candidate
                break
    return raw, files
