"""What the shipped dataflows read that this machine lacks, downloaded ahead of its first use.

Curio downloads some of its files the first time something reads them: the
weights a model package's ``fetch`` names, which are in neither git nor the
pip package (``infrastructure/fetched_weights.py``), and, on a pip install,
the big catalog files its package leaves out
(``datasets/infrastructure/left_out_files.py``). A start with
``--with-examples`` asks for those the examples read, beside the running
servers (``utk_curio/cli/example_downloads.py``), so no example's first run
waits for gigabytes.

It asks through the code a first use asks through. So a file that is here is
not asked for again, no file downloads twice at once, and a download that
stops goes on from there at the next start, or at the first run that needs it.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from utk_curio import shipped as shipped_folders
from utk_curio.backend.app.packages.application import model_packages
from utk_curio.backend.app.packages.application.seeding import _latest_package_dir, example_dep_package_ids
from utk_curio.backend.app.packages.domain.manifest import PackageManifest
from utk_curio.backend.app.packages.infrastructure import fetched_weights
from utk_curio.backend.app.packages.repositories import catalog_dir

#: What a start leaves free of the disk it downloads a model's weights to, in
#: bytes. A model that would take more waits for the first run that needs it.
KEPT_FREE = 2 * 10**9


def download_for_examples(say, warn) -> None:
    """Download what the shipped dataflows read and this machine lacks: the
    files a pip install left out of its catalogs, then the weights of each
    model whose package they declare, the smallest model first.

    *say* is told of each as it begins and once it is here, and *warn* why
    one could not be had: the others still come."""
    _download_files(say, warn)
    for manifest, folder in _models_of_the_examples():
        try:
            _download_weights(manifest, folder, say, warn)
        except Exception as exc:  # noqa: BLE001 - one model's failure keeps no other from coming
            warn(f"Curio could not download the weights of {manifest.name}: {exc}")


def _download_files(say, warn) -> None:
    """The files a pip install left out of its catalogs and has not
    downloaded yet, but the models' weights: :func:`_download_weights` holds
    those to their package's ``integrity.json`` too."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    lacking = [
        repo_path for repo_path in left_out_files.left_out_paths()
        if not repo_path.startswith("packages/")
        and left_out_files.placed(repo_path, shipped_folders.path(repo_path)) is None
    ]
    if not lacking:
        return
    files = f"{len(lacking)} file{'s' if len(lacking) > 1 else ''} that the pip package leaves out"
    size = sum(left_out_files.recorded_size(repo_path) or 0 for repo_path in lacking)
    say(f"Downloading {files} into {left_out_files.fetched_dir()}: {left_out_files.size_text(size)} to come")
    failed = []
    for repo_path in lacking:
        try:
            left_out_files.fetch(repo_path, shipped_folders.path(repo_path))
        except Exception as exc:  # noqa: BLE001 - one file's failure keeps no other from coming
            failed.append(str(exc))
    if failed:
        # Without a network they all fail alike: one line, not one a file.
        warn(f"Downloaded {len(lacking) - len(failed)} of {files}. The rest downloads when it is needed. {failed[0]}")
    else:
        say(f"Downloaded {files}")


def _download_weights(manifest: PackageManifest, folder: Path, say, warn) -> None:
    """The weights of the model package *manifest*, in *folder*, unless they
    are here."""
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    if not model_packages.weights_on_first_use(manifest, folder):
        return
    size = manifest.model.size_bytes
    weights = f"the weights of {manifest.name}"
    if manifest.model.fetch is not None:
        into = model_packages.fetched_weights_root(manifest, folder)
        size -= fetched_weights.received(manifest, into)
    else:
        into = left_out_files.fetched_dir()
    lack = _lack_of_room(into, size)
    if lack:
        warn(f"Not downloading {weights}: {lack}")
        return
    say(f"Downloading {weights} into {into}: {left_out_files.size_text(size)} to come")
    problem = model_packages.download_weights(manifest, folder)
    if problem:
        warn(problem)
    else:
        say(f"Downloaded {weights}")


def _models_of_the_examples() -> list[tuple[PackageManifest, Path]]:
    """The model packages the shipped dataflows declare, each with its folder
    in the catalog, by the size of their weights."""
    found = []
    for package_id in example_dep_package_ids():
        folder = _latest_package_dir(catalog_dir.catalog_root(), package_id)
        manifest = model_packages._model_manifest(folder) if folder is not None else None
        if manifest is not None:
            found.append((manifest, folder.resolve()))
    return sorted(found, key=lambda model: model[0].model.size_bytes)


def _lack_of_room(into: Path, size: int) -> str | None:
    """Why the disk of the folder *into*, which need not be there yet, has no
    room for *size* bytes more with :data:`KEPT_FREE` left, or None when it
    has."""
    from utk_curio.backend.app.datasets.infrastructure.left_out_files import size_text

    while not into.exists():
        into = into.parent
    free = shutil.disk_usage(into).free
    if free - size >= KEPT_FREE:
        return None
    return (
        f"{size_text(size)} are to come, and the disk of {into} has {size_text(free)} free, of which a start "
        f"leaves {size_text(KEPT_FREE)}. The first run that needs them downloads them."
    )
