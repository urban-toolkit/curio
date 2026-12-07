"""Path resolution for catalog items (computed outputs, user store, hub)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from utk_curio.backend.app.common.safe_paths import real_path_within
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
from utk_curio.backend.app.datasets.repositories.installed import InstalledDatasetRepository
from utk_curio.backend.app.datasets.repositories.registry import DatasetRegistryRepository


class PathResolver:
    """Resolves catalog-item filesystem paths against the user store, hub, and
    shared-output directories.

    A composed collaborator (not a mixin): the catalog service builds one and
    injects it into listing and mutations, replacing the former shared-``self``
    ``CatalogPathMixin`` state.
    """

    def __init__(
        self,
        *,
        user: Any | None,
        registry: DatasetRegistryRepository,
        installed: InstalledDatasetRepository,
        sign_in: str | None = None,
    ):
        self.user = user
        self.registry = registry
        self.installed = installed
        self.sign_in = sign_in
        self._readable: dict[str, bool] = {}

    def readable_outputs(self, names) -> set[str]:
        """The outputs among *names* this catalog's caller may read, asked
        once per name and catalog.

        A catalog serving a request (*sign_in*) reads only what that account
        may (``runs/kept.readable_by``). One built with no sign-in, as node
        code's ``curio_load_data``, the agents, the Scenario Catalog and
        discovery build it, reads only what its account vouches for
        (``kept.readable_by_account``): the names it meets are those a
        dataflow's dataset refs carry, which a client may have written."""
        names = list(dict.fromkeys(str(name) for name in names if name))
        unknown = [name for name in names if name not in self._readable]
        if unknown:
            from utk_curio.backend.app.runs import kept

            user_id = getattr(self.user, "id", None)
            if self.sign_in is None:
                readable = kept.readable_by_account(user_id, unknown)
            else:
                readable = kept.readable_by(user_id, self.sign_in, unknown)
            self._readable.update({name: name in readable for name in unknown})
        return {name for name in names if self._readable[name]}

    def _user_key(self) -> str:
        if self.user is None:
            raise DatasetCatalogError("Authorization required", 401)
        from utk_curio.backend.app.projects.services import _user_dir_key

        return _user_dir_key(self.user)

    def _resolve_computed_output_path(self, item: dict[str, Any]) -> str | None:
        """Resolve a ``curio://outputs/{filename}`` URI to an absolute filesystem path.

        A live output is named by its artifact id, and its file is the store's
        (``resolve_shared_output_path``). This helper maps the virtual URI to
        that file so that preview and install can both work without any
        special-casing at call sites. One the caller may not read
        (:meth:`readable_outputs`) resolves as one that is gone.
        """
        uri = item.get("uri") or ""
        if not uri.startswith("curio://outputs/"):
            return None
        filename = uri[len("curio://outputs/"):]
        if not filename or filename not in self.readable_outputs([filename]):
            return None
        from utk_curio.backend.app.datasets.infrastructure.output_paths import resolve_shared_output_path

        resolved = resolve_shared_output_path(filename)
        return resolved.as_posix() if resolved is not None else None

    def _allowed_read_roots(self) -> list[Path]:
        """Trusted base directories under which a catalog data file may live.

        Any *concrete* filesystem path that :meth:`_resolve_item_path` hands
        back is consumed unsafely downstream — preview opens it and download
        streams it via ``send_file``. The ``path`` on a catalog item is not
        trustworthy: a malicious ``liveOutputs`` entry has its ``filename``
        copied verbatim into ``item["path"]`` (see
        ``ComputedDatasetIndexer.list_items``), so an entry like
        ``{"filename": "/etc/passwd"}`` would otherwise be streamed straight
        back to the client. Confining every concrete return to these roots is
        the single chokepoint that closes that arbitrary-file-read.
        """
        from utk_curio.backend.app.datasets.repositories.local import data_root_dirs
        from utk_curio.backend.app.datasets.infrastructure.left_out_files import fetched_dir
        from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root, user_datasets_dir

        # fetched_dir(): where a pip install places the shipped data files its
        # package leaves out, once it has downloaded them. None of the shared
        # data directory: its store holds every account's outputs, and its top
        # level the store's database. A store file is reached only as an
        # output the caller may read (``_resolve_computed_output_path``), never
        # by the path an item, or a dataset ref a dataflow carries, names.
        roots = [catalog_root(), fetched_dir(), *data_root_dirs()]
        if self.user is not None:
            # Installed/published datasets live in the *current* user's store.
            roots.append(user_datasets_dir(self._user_key()))
            # An editor the owner of a dataflow invited reads, of the owner's
            # store, the folders of the datasets that dataflow lists, once the
            # catalog has read it (``InstalledDatasetRepository.listed_folders``),
            # and nothing else of it.
            roots.extend(self.installed.listed_folders)
        return roots

    def _contained_path(self, path_value: str) -> str | None:
        """The real path of *path_value*, every link on it followed and every
        ``..`` taken, when it is inside a folder this catalog reads datasets
        from; else None, logged, and the caller treats the dataset as not
        available.

        The path is resolved once, and the path returned is the one checked.
        A caller reads it, never *path_value* again, so the file it reads is
        the file the check found, even when a folder on *path_value* changes
        after the check. A caller that shows or keeps the dataset's path
        keeps *path_value* for that.
        """
        real = real_path_within(path_value, self._allowed_read_roots())
        if real is not None:
            return real.as_posix()
        logger.warning(
            "Refusing catalog item path outside allowed data roots: %r", path_value
        )
        return None

    def _resolve_item_path(self, item: dict[str, Any]) -> str | None:
        # ── Computed datasets must be resolved via the shared-data directory
        # first, regardless of what the ``path`` field says (it is just the
        # bare filename, not an absolute path).
        if item.get("origin") == "computed":
            resolved = self._resolve_computed_output_path(item)
            if resolved:
                return resolved
            # Installed/published computed datasets carry an absolute path into
            # the user dataset store and a ``curio://datasets/{dir}`` URI (not
            # ``curio://outputs/``), so the shared-data resolver above can't see
            # them.  Fall back to the concrete path when it points at a real
            # file so export works regardless of whether the computed dataset
            # has been installed or published.
            path_value = item.get("path")
            if (
                path_value
                and not str(path_value).startswith("curio://")
                and Path(str(path_value)).is_file()
            ):
                return self._contained_path(str(path_value))
            return None

        path_value = item.get("path")
        uri_value = item.get("uri") or ""

        # Resolve curio://outputs/ for items that carry that URI scheme (legacy
        # fat refs stored before the origin field existed use this URI even
        # when origin is "imported").  Check the item URI, not just the path,
        # because the path may be a bare artifact ID with no curio:// prefix.
        if uri_value.startswith("curio://outputs/"):
            resolved = self._resolve_computed_output_path(item)
            if resolved:
                return resolved
            return None  # artifact gone – caller will show unsupported preview

        if path_value and not str(path_value).startswith("curio://"):
            return self._contained_path(str(path_value))

        dir_name = item.get("dirName")
        if not dir_name:
            catalog_dir = self.registry.get_catalog_dir(item.get("id", ""))
            if catalog_dir is not None:
                dir_name = catalog_dir.name
            else:
                return None

        from utk_curio.backend.app.datasets.install.installer import resolve_installed_data_path
        from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest
        from utk_curio.backend.app.datasets.infrastructure.storage import catalog_root, dataset_dir

        if self.user is not None:
            user_key = self._user_key()
            user_root = dataset_dir(user_key, dir_name)
            if (user_root / "manifest.json").is_file():
                try:
                    manifest = load_dataset_manifest(user_root)
                    return resolve_installed_data_path(user_key, manifest).as_posix()
                except (ManifestError, Exception):
                    logger.debug(
                        "Could not resolve installed path for %s in user store",
                        dir_name,
                        exc_info=True,
                    )

        catalog_root_dir = catalog_root() / dir_name
        if (catalog_root_dir / "manifest.json").is_file():
            try:
                manifest = load_dataset_manifest(catalog_root_dir)
                candidate = catalog_root_dir / manifest.data_file
                if candidate.is_file():
                    return candidate.as_posix()
            except ManifestError:
                return None
            return self._left_out_data_file(dir_name, manifest.data_file, candidate)
        return None

    @staticmethod
    def _left_out_data_file(dir_name: str, data_file: str, shipped: Path) -> str | None:
        """A shipped dataset's data file that the pip package leaves out, read
        where a pip install places it: downloaded from GitHub on the first read
        (``infrastructure/left_out_files.py``). ``None`` for any other file the
        catalog lacks."""
        from utk_curio.backend.app.datasets.domain.errors import DatasetFileUnavailable
        from utk_curio.backend.app.datasets.infrastructure import left_out_files

        repo_path = f"datasets/{dir_name}/{data_file}"
        if not left_out_files.is_left_out(repo_path):
            return None
        try:
            return left_out_files.fetch(repo_path, shipped).as_posix()
        except left_out_files.LeftOutFileUnavailable as exc:
            raise DatasetFileUnavailable(str(exc)) from exc

    def _project_manifest(self, dataflow_id: str | None) -> dict[str, Any]:
        if not dataflow_id:
            return {}
        _spec, manifest = self.installed._project_spec_and_manifest(dataflow_id)
        return manifest
