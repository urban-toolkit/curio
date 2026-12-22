"""Photos of map tiles in an account's Data Catalog, for the tests of what
their runs bring: the sources are ``tile_sources``'s, and the service that
would give their tiles is ``tile_service``'s stand-in. Nothing here opens a
socket."""

from __future__ import annotations

import json
from pathlib import Path

from utk_curio.backend.app.discovery.application import cache_collection
from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
from utk_curio.backend.app.discovery.domain.request_form import request_digest
from utk_curio.backend.app.discovery.infrastructure import storage


def a_catalog(monkeypatch, root: Path, *manifests: dict) -> list[str]:
    """The Discovery Catalog holds the sources *manifests*, written below
    *root*, and no other; their folders' names, by which they are found."""
    names = [f"{manifest['id']}@{manifest['compatibility']['major']}" for manifest in manifests]
    for name, manifest in zip(names, manifests):
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv(storage.ENV_ROOT, str(root))
    return names


def key_of(user) -> str:
    """The name of *user*'s store."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def add_photo(user, source: str, resource: str = "photo") -> dict:
    """The photo *resource* of the source in the folder *source*, added to
    *user*'s Data Catalog as the Discovery Catalog adds it: the dataset."""
    from utk_curio.backend.app.discovery.service import DiscoveryService

    service = DiscoveryService(key_of(user), user=user)
    return service._service_acquire.acquire(DiscoveryCatalog().get_manifest(source), resource)["dataset"]


def digest_of(source: str, resource: str = "photo") -> str:
    """The name of the folder the server keeps the photo's tiles in."""
    manifest = DiscoveryCatalog().get_manifest(source)
    return request_digest(manifest.provider.base_url, manifest.resource(resource).request)


def linked(user, dataset_id: str) -> list[str]:
    """The files *user*'s store holds of the dataset's tiles, by name."""
    folder = cache_collection.objects_dir(key_of(user), dataset_id, create=False)
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


__all__ = ["a_catalog", "add_photo", "digest_of", "key_of", "linked"]
