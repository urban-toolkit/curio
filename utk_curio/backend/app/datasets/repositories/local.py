"""Workspace and sample-data dataset repository."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from utk_curio.backend.app.datasets.domain.catalog_item import format_for_path, item_from_file
from utk_curio.backend.app.datasets.domain.constants import SIDECAR_SUFFIXES
from utk_curio.backend.app.datasets.infrastructure.file_meta import count_once, meta_path
from utk_curio.common.data_roots import data_root_dirs


class LocalDatasetRepository:
    def _roots(self) -> list[tuple[str, Path]]:
        package_data, workspace_data = data_root_dirs()
        return [
            ("Curio sample data", package_data),
            ("Workspace data", workspace_data),
        ]

    def list_items(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for source_label, root in self._roots():
            if not root.exists() or not root.is_dir():
                continue
            for path in sorted(root.iterdir()):
                # Skip our own sidecars (<file>.meta.json, <file>.decode.json):
                # they end in .json so they'd otherwise be cataloged as JSON
                # datasets, and meta_path() would append another .meta.json each
                # refresh, growing <file>.meta.json.meta.json... without bound.
                if path.name.endswith(SIDECAR_SUFFIXES):
                    continue
                fmt = format_for_path(path)
                if fmt is None:
                    continue
                # A file with no counts sidecar is counted once and its
                # sidecar written (file_meta.count_once), for no account: the
                # files of these folders (common/data_roots.py) are no
                # account's own, nor is the count their sidecar keeps.
                if not meta_path(path).exists():
                    count_once(path, fmt, account=None)
                item = item_from_file(path, source_label=source_label)
                if item is None or item["id"] in seen:
                    continue
                items.append(item)
                seen.add(item["id"])

        return items
