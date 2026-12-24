"""The shared publish directory ``<repo_root>/packages/`` — the committed catalog every install copies from. The ONE ``catalog_root`` (memo dev/143 B2: routes, services and the seeder each carried a copy).

Memo dev/143, B2.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import IO

from utk_curio import shipped
from utk_curio.backend.app.common import safe_archive
from utk_curio.backend.app.common.safe_paths import is_within
from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
from utk_curio.backend.app.packages.repositories.archive import (
    InstallerError,
    InstallResult,
    load_package_manifest_from_dir,
    _build_integrity,
    _extract_into,
)
from utk_curio.backend.app.packages.repositories.manifests import (
    load_package_manifest,
    merge_missing_manifest_created_at,
)

log = logging.getLogger(__name__)


#: Where the shared package catalog lives.
#:
#: The shipped ``packages/`` by default (``utk_curio/shipped.py``), resolved
#: from the code rather than the launch CWD so a dev server finds it wherever
#: it was started.
#:
#: Overridable because that default is one directory for every process on the
#: machine, whatever else they have been given their own copy of. Two backends
#: with separate ``CURIO_STATE_DIR``, ``CURIO_SHARED_DATA`` and databases still
#: shared this one: publishing on the first made the package appear in the
#: second's catalog, and left it untracked in a git-managed directory. Under
#: pytest-xdist that is one worker's fixture showing up in another worker's
#: catalog listing mid-test. The e2e shards set this per shard
#: (``backend/tests/shards.py``); nothing else should need to.
_CATALOG_ROOT_ENV = "CURIO_PACKAGES_ROOT"


def catalog_root() -> Path:
    """The shared package catalog directory for this process — the one copy
    (memo dev/143 B2): routes, the services module and the seeder each used to
    carry their own."""
    override = os.environ.get(_CATALOG_ROOT_ENV, "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return shipped.path("packages")


#: The folder ``--model-weights-dir`` names, or the one the launcher gives a
#: start without it (``utk_curio/cli/environment.py``, ``_use_weights_folder``).
_MODEL_WEIGHTS_ENV = "CURIO_MODEL_WEIGHTS_DIR"


def model_weights_dir() -> Path | None:
    """Where this Curio keeps the weights its model packages' ``fetch`` names
    (``domain/model_fetch.py``), downloads them on first use and reads them:
    the folder ``--model-weights-dir`` names, or a local start's default, one
    folder for each person, whose ``<package id>@<major>/<key>/`` holds each
    package's entry for each key of its weights, its revision or the digest
    of the files a URL form names. None for a start that has neither, an
    isolated one or a test rig's: each package's are then kept in its own
    folder."""
    value = os.environ.get(_MODEL_WEIGHTS_ENV, "").strip()
    return Path(value).expanduser().resolve() if value else None


#: Why the catalog takes no model package whose ``fetch`` names its weights.
FETCH_REFUSED = (
    "{name} names the weights its model downloads on first use (its fetch), which only a model "
    "package Curio ships may do, so it is not published to the catalog"
)


def publish_package_archive_to_catalog_dir(
    archive: bytes | IO[bytes],
    catalog_parent: Path,
    *,
    replace: bool = False,
) -> InstallResult:
    """Extract and validate an archive directly under *catalog_parent*.

    Typical *catalog_parent* is ``<repo_root>/packages/`` — the committed
    catalog source used by ``GET /api/packages/catalog``. This must stay **off**
    unless the Flask route confirms an administrator opt-in env flag; writing
    there can trigger backend reload watchers in development.

    Layout and safety rules mirror :func:`install_package_from_archive`, but the
    final directory is ``catalog_parent / <manifest.dir_name>/`` instead of the
    per-user package tree. Uses :func:`shutil.move` so staging may live on a
    different filesystem than the catalog root.

    The archive is opened once its list of members takes at most
    ``safe_archive.MAX_ZIP_DIRECTORY_BYTES`` (``safe_archive.open_zip``).

    Raises
    ------
    InstallerError
        Same category of failures as the sideload installer (unsafe zip layout,
        bad manifest, existing dir when ``replace=False``), and for a model
        package whose ``fetch`` names its weights (:data:`FETCH_REFUSED`), as
        the manifest it would move in has it.
    """
    if isinstance(archive, (bytes, bytearray)):
        stream: IO[bytes] = io.BytesIO(archive)
    else:
        stream = archive
        with contextlib.suppress(AttributeError, OSError):
            stream.seek(0)

    staging_root = Path(tempfile.mkdtemp(prefix="curio-publish-"))
    staging_alive: Path | None = staging_root
    try:
        try:
            zf_ctx = safe_archive.open_zip(stream)
        except safe_archive.ArchiveRefused as exc:
            raise InstallerError(str(exc)) from exc
        except zipfile.BadZipFile as exc:
            raise InstallerError(f"archive is not a valid zip: {exc}") from exc

        with zf_ctx as zf:
            _extract_into(zf, staging_root)
            try:
                manifest = load_package_manifest_from_dir(staging_root)
            except ManifestError as exc:
                raise InstallerError(str(exc)) from exc
            if manifest.model is not None and manifest.model.fetch is not None:
                # A download on first use trusts the catalog's copy of a
                # fetch block: only the packages Curio ships name one.
                raise InstallerError(FETCH_REFUSED.format(name=manifest.name or manifest.dir_name))

            dir_name = manifest.dir_name
            if not PACKAGE_DIR_RE.match(dir_name):
                raise InstallerError(
                    f"manifest derives malformed package dir name {dir_name!r}"
                )

            catalog_root = catalog_parent.resolve(strict=False)
            catalog_root.mkdir(parents=True, exist_ok=True)
            final_dest = (catalog_root / dir_name).resolve()
            if not is_within(final_dest, catalog_root):
                raise InstallerError(
                    f"refusing to publish outside catalog root ({final_dest})"
                )

            merge_missing_manifest_created_at(staging_root)

            integrity = _build_integrity(staging_root)
            (staging_root / "integrity.json").write_text(
                json.dumps({"sha256": integrity}, indent=2, sort_keys=True),
                encoding="utf-8",
            )

            replaced_existing = False
            if final_dest.exists():
                if not replace:
                    raise InstallerError(
                        f"package {dir_name} already exists under catalog; "
                        "pass replace=True to overwrite the fixture directory"
                    )
                shutil.rmtree(final_dest)
                replaced_existing = True

            shutil.move(str(staging_root), str(final_dest))
            staging_alive = None

            loaded = load_package_manifest(final_dest)
            log.info(
                "Published package fixture %s to catalog dir %s (replace=%s)",
                loaded.dir_name,
                final_dest,
                replaced_existing,
            )
            return InstallResult(
                manifest=loaded,
                integrity=integrity,
                replaced_existing=replaced_existing,
            )
    finally:
        if staging_alive is not None:
            shutil.rmtree(staging_alive, ignore_errors=True)


def remove_package_from_catalog_dir(catalog_parent: Path, dir_name: str) -> bool:
    """Remove a committed catalog fixture directory under *catalog_parent*.

    Returns ``True`` when a directory was removed, ``False`` when absent.
    """
    if not PACKAGE_DIR_RE.match(dir_name):
        raise InstallerError(f"malformed package dir name {dir_name!r}")

    catalog_root = catalog_parent.resolve(strict=False)
    final_dest = (catalog_root / dir_name).resolve()
    if not is_within(final_dest, catalog_root):
        raise InstallerError(f"refusing to remove outside catalog root ({final_dest})")
    if not final_dest.is_dir():
        return False
    shutil.rmtree(final_dest)
    log.info("Removed package fixture %s from catalog dir %s", dir_name, final_dest)
    return True
