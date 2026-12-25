"""On-disk layout helpers for the dataset catalog and per-user dataset store.

Layout (anchored on ``CURIO_LAUNCH_CWD``)::

    <repo_root>/datasets/
      <datasetId>@<major>/
        manifest.json
        integrity.json   (optional)
        data/            (payload files referenced by manifest)

    .curio/
      users/
        <user_key>/
          datasets/
            <datasetId>@<major>/
              manifest.json
              data/...

The shared catalog at ``<repo_root>/datasets/`` is the install source (like
``<repo_root>/packages/`` for node packs). Installing copies a dataset into
the user's store and records a reference on the dataflow.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from utk_curio import shipped
from utk_curio.backend.app.common.safe_paths import (
    PathTraversalError,
    is_within,
)


# Shared dataset-id grammar: dotted lowercase segments (e.g. ``computed.node-x``,
# ``it.utk.milan-heat``). Reused for both the bare id and the
# ``<id>@<major>`` directory name so callers validate against one source.
_DATASET_ID_PATTERN = r"[a-z][a-z0-9-]{0,62}(?:\.[a-z][a-z0-9-]{0,62}){1,5}"
DATASET_ID_RE = re.compile(rf"^{_DATASET_ID_PATTERN}$")
DATASET_DIR_RE = re.compile(rf"^{_DATASET_ID_PATTERN}@(?:0|[1-9][0-9]{{0,3}})$")


class DatasetIdError(ValueError):
    """Raised when a dataset directory name fails validation."""


@dataclass(frozen=True)
class DatasetId:
    dataset_id: str
    major: int

    @classmethod
    def parse_dir(cls, dir_name: str) -> "DatasetId":
        if not isinstance(dir_name, str) or not DATASET_DIR_RE.match(dir_name):
            raise DatasetIdError(
                f"invalid dataset directory name: {dir_name!r}; expected "
                f"'<datasetId>@<major>' matching {DATASET_DIR_RE.pattern}"
            )
        dataset_id, major_str = dir_name.rsplit("@", 1)
        return cls(dataset_id=dataset_id, major=int(major_str))

    @property
    def dir_name(self) -> str:
        return f"{self.dataset_id}@{self.major}"


# Re-exported under the module-private names this file has always used, so the
# ~10 import sites elsewhere are untouched. ``user_storage`` explains why the
# root moves under ``.curio/test/`` for a test rig.
from utk_curio.backend.app.common.user_storage import (
    user_key_segment as _user_key_segment,
    users_base as _users_base,
)


def catalog_root() -> Path:
    """Return the committed Data Catalog root (hub read + publish target).

    Defaults to the shipped ``datasets/`` (``utk_curio/shipped.py``), the
    install source, like ``packages/``. That is fine when the launch CWD is
    the repo root, but on a pip install it resolves under ``site-packages``
    (read-only; publish fails) and in Docker it isn't persisted across restarts.
    Set ``CURIO_CATALOG_ROOT`` to relocate the hub/publish target to a writable,
    persistent path in those deployments.
    """
    override = os.environ.get("CURIO_CATALOG_ROOT")
    if override and override.strip():
        return Path(override).expanduser().resolve()
    return shipped.path("datasets")


def user_datasets_dir(user_key: str) -> Path:
    """Return ``.../users/<user_key>/datasets/``."""
    return _users_base() / _user_key_segment(user_key) / "datasets"


def dataset_dir(user_key: str, dataset_dir_name: str) -> Path:
    """Resolve a single ``<datasetId>@<major>`` under a user's dataset store."""
    DatasetId.parse_dir(dataset_dir_name)
    base = user_datasets_dir(user_key).resolve()
    target = (base / dataset_dir_name).resolve()
    if not is_within(target, base):
        raise PathTraversalError(
            f"Path traversal blocked: dataset path {target!s} escapes base {base!s}"
        )
    return target


def _folders_in(base: Path) -> list[Path]:
    """The real path of each dataset folder in *base*, by name; none when it is
    not there. An open of a dataflow lists its owner's store several times, and
    Curio's own holds every dataset it ships: only a link is resolved by itself."""
    if not base.is_dir():
        return []
    real = base.resolve()
    with os.scandir(base) as entries:
        found = sorted((e.name, e.is_symlink()) for e in entries if DATASET_DIR_RE.match(e.name) and e.is_dir())
    return [(real / name).resolve() if linked else real / name for name, linked in found]


def list_user_datasets(user_key: str) -> list[Path]:
    return _folders_in(user_datasets_dir(user_key))


def list_catalog_datasets() -> list[Path]:
    out: list[Path] = []
    for entry in _folders_in(catalog_root()):
        try:
            has_manifest = (entry / "manifest.json").is_file()
        except OSError:
            # A dataset folder the server cannot look into (no permission,
            # say), where Python 3.12's is_file() raises: left out alone, as
            # a manifest it cannot read is (repositories/registry.py).
            continue
        if has_manifest:
            out.append(entry)
    return out
