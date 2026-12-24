"""The weights a shipped model package's ``fetch`` names, downloaded the first time a node needs them,
or, those of the models the examples run, by a start with ``--with-examples``
(``application/example_downloads.py``).

A model package whose weights stay out of git and the pip package names them in
its model block's ``fetch`` (``domain/model_fetch.py``): files of a Hugging Face
repository at one commit, or files each at a URL of its own with its size, each
with its digest. The first run of a node that loads the model downloads them
(:func:`download`), as a pip install downloads the files its package leaves
out, through the same code (``datasets/infrastructure/left_out_files.py``:
``download_checked``, ``one_download_at_a_time``, ``remove_stale_partials``,
``unavailable``):

- on the server, while the backend resolves the node's models and before the
  sandbox runs the node: an isolated child has no network, and the node's time
  limit starts after the download;
- from :func:`model_fetch.source_url`, the block's repository at its revision
  or the file's own URL, with no token, through the egress policy, which
  checks every hop of it; each file bounded by the block's ``sizeBytes``, or
  in the URL form by its own ``size``;
- each file streamed to a partial file in the entry folder, checked, a file of
  the URL form by its size and then its digest, against what the block names
  before it is placed where a node reads it, made readable by every account
  and renamed into place; a file that does not match is never placed. A
  download that stops,
  its connection dropped or its process killed by a restart, leaves its
  partial file, and the next goes on from where it ends, checking the whole
  file; each says how far it has come (``left_out_files.reporting``), which
  a run on the server shows on the node;
- each placed file stamped with that digest beside it
  (``model_fetch.write_stamp``), as ``scripts/fetch_model_weights.py`` stamps
  it: a file is in place only when its stamp names the digest the block
  names (:func:`missing_files`), so a block that names other digests, in a
  later version of the package, downloads its files again. A file with no
  stamp, placed by hand or before stamps, is hashed once under the model's
  lock and stamped when it matches. A file that is not the one the block
  names is removed before it downloads again, so no node reads it, even
  when that download fails;
- one download per model at a time, across processes and the stacks that share
  a ``--model-weights-dir``: a second first use waits, saying how much of the
  weights is here (:func:`received`), then finds what the first placed;
- into the folder reads already use (``model_packages.fetched_weights_folder``),
  its folders :data:`model_fetch.FOLDER_MODE`, which an isolated node enters to
  read them in place, and in the catalog's own copy its ``models/`` closed to
  its owner, as the sandbox's isolation leaves it. Under
  ``--model-weights-dir`` that is the folder of the block's key, its
  revision or the digest of the files a URL form names
  (``model_fetch.fetched_root``), so stacks that share the folder and run
  other versions of the package keep their own files; a file another folder
  of the package holds with the digest the block names, another key's, the
  entry a Curio before folders per revision placed it in or the catalog's
  own copy, is linked in rather than downloaded again
  (``model_fetch.placed_elsewhere``);
- a failure raises ``LeftOutFileUnavailable``, which the node's run reports
  (``left_out_files.failures``), naming ``scripts/fetch_model_weights.py``,
  which fetches them ahead. A long run of work, a plan's Solve, keeps it
  (``left_out_files.keeping``): no node of its run downloads the weights
  again, each failing at once with it, until every file is in the entry,
  fetched ahead or saved by hand, whose files are then checked and read.
"""

from __future__ import annotations

import contextlib
import logging
import os
from pathlib import Path

from utk_curio.backend.app.common.egress_policy import url_host
from utk_curio.backend.app.packages.domain.manifest import PackageManifest
from utk_curio.backend.app.packages.domain.model_fetch import (
    FOLDER_MODE,
    HUGGING_FACE,
    MODELS_DIR,
    FetchedFile,
    ModelFetch,
    checked_in_place,
    digest_of,
    discard,
    is_stamped,
    link_into_place,
    placed_elsewhere,
    source_url,
    stamp_path,
    write_stamp,
)
from utk_curio.backend.app.packages.repositories import catalog_dir as packages_catalog_dir

log = logging.getLogger(__name__)

#: The file one model's download holds, in its entry folder. A dotfile, so the
#: package's integrity and archives leave it out.
LOCK = ".download.lock"
#: What fetches the weights ahead, which a failure names.
SCRIPT = "scripts/fetch_model_weights.py"
#: The answers of Hugging Face (``X-Error-Code``) that say the file is gone,
#: whatever the status.
_GONE = frozenset({"RepoNotFound", "RevisionNotFound", "EntryNotFound"})


def missing_files(fetch: ModelFetch, entry: Path) -> list[FetchedFile]:
    """The files *fetch* lists that are not in place in the folder *entry*:
    not there, or not stamped with the digest *fetch* names
    (``model_fetch.is_stamped``). Reads the stamps, never a file."""
    return [item for item in fetch.files if not is_stamped(entry / item.path, item)]


def to_download(manifest: PackageManifest, root: Path) -> list[FetchedFile]:
    """The files *manifest*'s ``fetch`` lists that a first use downloads
    into *root*: those :func:`missing_files` names, but any that it links in
    from another folder of the package instead (:func:`_kept_elsewhere`).
    Reads the stamps, never a file."""
    block = manifest.model
    missing = missing_files(block.fetch, Path(root) / block.entry)
    return [item for item in missing if _kept_elsewhere(manifest, item, root, check_unstamped=False) is None]


def _kept_elsewhere(
    manifest: PackageManifest, item: FetchedFile, root: Path, *, check_unstamped: bool = True,
) -> Path | None:
    """Under ``--model-weights-dir``, *item*'s file where another folder of
    the package holds it with the digest the block names, the catalog's copy
    of the package among them, from which a first use links it into *root*
    (``model_fetch.placed_elsewhere``). None without the flag, whose *root*
    is that copy."""
    if packages_catalog_dir.model_weights_dir() is None:
        return None
    own = packages_catalog_dir.catalog_root() / manifest.dir_name
    return placed_elsewhere(root, manifest.model.entry, item, own=own, check_unstamped=check_unstamped)


def _partial_name(item: FetchedFile) -> str:
    """The name of the partial file *item* downloads into, in its entry folder."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    return f".{Path(item.path).name}{left_out_files.RESUMABLE_SUFFIX}"


def received(manifest: PackageManifest, root: Path) -> int:
    """How many bytes of the weights *manifest*'s ``fetch`` lists are under
    *root*: each file in place there, or that a first use links in from
    another folder of the package (:func:`_kept_elsewhere`), and of any other
    what a download of it has written so far. A file stamped with another
    digest, one an earlier version of the package named, downloads again and
    counts for nothing. Reads sizes and stamps, never a file."""
    from utk_curio.backend.app.datasets.infrastructure.left_out_files import size_of

    entry = Path(root) / manifest.model.entry
    here = 0
    for item in manifest.model.fetch.files:
        placed = entry / item.path
        # In this order: a partial file that is gone was moved into place.
        came = size_of(entry / _partial_name(item))
        if not came and (is_stamped(placed, item) or not stamp_path(placed).exists()):
            came = size_of(placed)
        if not came:
            elsewhere = _kept_elsewhere(manifest, item, root, check_unstamped=False)
            came = size_of(elsewhere) if elsewhere is not None else 0
        here += came
    return here


def download(manifest: PackageManifest, root: Path) -> Path:
    """*root*, whose entry holds every file *manifest*'s ``fetch`` lists,
    those missing downloaded now. *manifest* is the catalog's copy of the
    package: a shipped manifest is the one whose source a download trusts.
    Under ``--model-weights-dir``, *root* is the folder of the block's
    revision, and a file another folder of the package holds is linked in
    rather than downloaded (:func:`_linked`).

    Raises ``LeftOutFileUnavailable`` (collected for the node's run by
    ``left_out_files.failures``), and places no file that failed."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    block = manifest.model
    package = f"{manifest.package_id}@{manifest.major}"
    folder = Path(root)
    entry = folder / block.entry
    if not missing_files(block.fetch, entry):
        return folder
    lock = entry / LOCK
    # The catalog's own copy, with no --model-weights-dir: its models/ stays
    # its owner's, as the sandbox's isolation leaves a shipped package's.
    shared = packages_catalog_dir.model_weights_dir() is not None
    closed = None if shared else folder / MODELS_DIR
    try:
        _make_folders(entry, closed=closed)
        os.close(os.open(lock, os.O_WRONLY | os.O_CREAT, 0o644))
    except OSError as exc:
        raise left_out_files.unavailable(
            package, _cannot_write(manifest, entry, exc), here=_here(manifest, entry),
        ) from exc
    with left_out_files.one_download_at_a_time(
        lock, key=str(entry), what=f"the weights of {manifest.package_id}", size=block.size_bytes or 0,
        came=lambda: received(manifest, folder),
    ):
        # Another first use may have placed them while this one waited.
        left_out_files.remove_stale_partials(entry)
        for item in block.fetch.files:
            if _checked(left_out_files, manifest, item, entry):
                continue
            if _linked(manifest, item, folder):
                continue
            kept = left_out_files.kept_message(package)
            if kept is not None:
                # They failed to download in this run of work, which keeps
                # that failure until they are here (left_out_files.keeping).
                raise left_out_files.unavailable(package, kept)
            _download(left_out_files, manifest, item, entry)
    return folder


def _here(manifest: PackageManifest, entry: Path):
    """What says whether every file *manifest*'s ``fetch`` lists is in the
    folder *entry* now, fetched ahead or saved by hand, which ends a failure
    of their download a run keeps (``left_out_files.keeping``). Their digests
    are checked when they are read."""
    files = [entry / item.path for item in manifest.model.fetch.files]
    return lambda: all(path.is_file() for path in files)


def _linked(manifest: PackageManifest, item: FetchedFile, folder: Path) -> bool:
    """Under the model's lock: whether *item*'s file, which *folder*, its
    revision's folder under ``--model-weights-dir``, lacks, was found in
    another folder of the package and linked in (:func:`_kept_elsewhere`,
    ``model_fetch.link_into_place``), so that no byte of it downloads again.
    A link that cannot be made downloads it."""
    source = _kept_elsewhere(manifest, item, folder)
    if source is None:
        return False
    target = folder / manifest.model.entry / item.path
    try:
        _make_folders(target.parent, closed=None)
        link_into_place(source, target, item)
    except OSError as exc:
        log.warning("Could not link %s of %s from %s, so it downloads: %s",
                    item.path, manifest.package_id, source, exc.strerror or exc)
        return False
    log.info("Linked %s of %s from %s", item.path, manifest.package_id, source)
    return True


def _checked(left_out_files, manifest: PackageManifest, item: FetchedFile, entry: Path) -> bool:
    """Under the model's lock: whether *item*'s file in *entry* is the one the
    block names (``model_fetch.checked_in_place``), a file with no stamp
    hashed once and stamped when it matches."""
    try:
        return checked_in_place(entry / item.path, item)
    except OSError as exc:
        package = f"{manifest.package_id}@{manifest.major}"
        raise left_out_files.unavailable(
            package, _cannot_write(manifest, entry, exc), here=_here(manifest, entry),
        ) from exc


def _make_folders(entry: Path, *, closed: Path | None) -> None:
    """Make *entry* and the folders above it it lacks, each one every account
    may enter (:data:`FOLDER_MODE`), whatever the umask. *closed*, the
    ``models/`` of the catalog's own copy, is its owner's alone, as the
    sandbox's isolation leaves it (``hardening.SENSITIVE_PATHS``): a node
    reads those weights through the copy its run stages."""
    made = []
    current = entry
    while not current.exists():
        made.append(current)
        current = current.parent
    for folder in reversed(made):
        folder.mkdir(exist_ok=True)
        os.chmod(folder, FOLDER_MODE)
    if closed is not None:
        # Another account's folder: the sandbox's hardening answers for it.
        with contextlib.suppress(OSError):
            os.chmod(closed, 0o700)


def _sender(fetch: ModelFetch, url: str) -> str:
    """Who sends a file of *fetch* from *url*, as a failure names it: Hugging
    Face, or the host of the URL a file of the URL form names."""
    return (url_host(url) or url) if fetch.by_url else "Hugging Face"


def _download(left_out_files, manifest: PackageManifest, item: FetchedFile, entry: Path) -> None:
    """Download *item* into *entry*, bounded by the block's ``sizeBytes``, or
    in the URL form by its own ``size``, and checked, in the URL form by its
    size first, against its digest (``left_out_files.download_checked``)."""
    block = manifest.model
    package = f"{manifest.package_id}@{manifest.major}"
    target = entry / item.path
    url = source_url(block.fetch, item.path)
    here = _here(manifest, entry)
    bound = item.size if block.fetch.by_url else block.size_bytes
    if not bound or bound <= 0:
        raise left_out_files.unavailable(package, _could_not_download(
            manifest, item, url, "its manifest gives no sizeBytes to bound the download", gated=False,
        ), here=here)
    sender = _sender(block.fetch, url)
    gated = False

    def check(result, partial: Path) -> str | None:
        nonlocal gated
        if result.status != 200:
            reason, gated = _refused(block.fetch, item, url, result.status, result.headers)
            return reason
        if item.size is not None and result.bytes_written != item.size:
            return (
                f"the file {sender} sent is {result.bytes_written:,} bytes, not the {item.size:,} bytes the "
                "package's manifest names, so it was not placed"
            )
        kind, actual, expected = digest_of(partial, item, sha256=result.sha256)
        if actual != expected:
            return (
                f"the file {sender} sent ({result.bytes_written:,} bytes, {kind} {actual}) is not "
                f"the one the package's manifest names ({kind} {expected}), so it was not placed"
            )
        return None

    _make_folders(target.parent, closed=None)
    try:
        # What is there is not this file, or has no stamp and did not match:
        # it goes now, with its stamp, so no node reads it while the right
        # one downloads, nor after a download that fails.
        discard(target)
    except OSError as exc:
        raise left_out_files.unavailable(package, _cannot_write(manifest, entry, exc), here=here) from exc
    log.info("Downloading %s of %s from %s", item.path, package, url)
    left_out_files.download_checked(
        url, target, partial_dir=entry, max_bytes=bound, check=check,
        failed=lambda reason: left_out_files.unavailable(
            package, _could_not_download(manifest, item, url, reason, gated=gated), here=here,
        ),
        # The model's lock makes this download the one writer of its partial
        # file, so the next goes on from what one a restart killed left.
        partial_name=_partial_name(item),
        what=f"{item.path}, a file of the weights of {manifest.package_id}",
    )
    try:
        # Only once the file is in place: a stamp never names bytes that are
        # not there. A file a restart left unstamped is hashed once instead.
        write_stamp(target, item)
    except OSError as exc:
        raise left_out_files.unavailable(package, _cannot_write(manifest, entry, exc), here=here) from exc
    log.info("Placed %s of %s at %s", item.path, package, target)


def _refused(fetch: ModelFetch, item: FetchedFile, url: str, status: int, headers: dict) -> tuple[str, bool]:
    """Why *item* was not sent from *url*, and whether its Hugging Face
    repository is gated, from the answer's status and its ``X-Error-Code``.
    A file of the URL form is never gated: no token is asked for it, and the
    words name its URL's host and the status alone."""
    if fetch.by_url:
        return f"{_sender(fetch, url)} answered HTTP {status}", False
    code = (headers or {}).get("X-Error-Code") or (headers or {}).get("x-error-code")
    if code in _GONE or (status == 404 and code != "GatedRepo"):
        return (
            f"Hugging Face has no {item.path} in {fetch.huggingface} at {fetch.revision} "
            f"(HTTP {status}): the repository is gone, or holds other files", False,
        )
    if status in (401, 403) or code == "GatedRepo":
        return (
            f"Hugging Face refused it (HTTP {status}): {fetch.huggingface} is gated, or gone, "
            "and Curio asks with no token", True,
        )
    return f"Hugging Face answered HTTP {status}", False


def _fetch_ahead(manifest: PackageManifest, *, gated: bool) -> str:
    """The command that fetches *manifest*'s weights where this Curio reads
    them, with a token when the Hugging Face repository is gated."""
    weights_dir = packages_catalog_dir.model_weights_dir()
    # A home folder's name may hold a space.
    folder = f'"{weights_dir}"' if " " in str(weights_dir) else weights_dir
    into = f" --into {folder}" if weights_dir is not None else ""
    token = "HF_TOKEN=<a token that may read it> " if gated and not manifest.model.fetch.by_url else ""
    return f"{token}python {SCRIPT} {manifest.package_id}{into}"


def _could_not_download(manifest: PackageManifest, item: FetchedFile, url: str, reason: str, *, gated: bool) -> str:
    fetch = manifest.model.fetch
    source = (
        "the URL its manifest names for each file" if fetch.by_url else f"{HUGGING_FACE}/{fetch.huggingface}"
    )
    return (
        f"Curio could not download {item.path}, a file of the weights of {manifest.package_id}, "
        f"from {url}: {reason}. Curio downloads them from {source} the first "
        f"time a node runs the model. Whoever runs this Curio can fetch them once with: "
        f"{_fetch_ahead(manifest, gated=gated)}"
    )


def _cannot_write(manifest: PackageManifest, entry: Path, exc: OSError) -> str:
    return (
        f"Curio could not write the weights of {manifest.package_id} into {entry}: "
        f"{exc.strerror or exc}. Start Curio with --model-weights-dir naming a folder it can write, where "
        f"it downloads them the first time a node runs the model, or fetch them there once with: "
        f"python {SCRIPT} {manifest.package_id} --into <that folder>"
    )
