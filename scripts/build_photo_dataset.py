#!/usr/bin/env python3
"""Write an aerial photo of the Discovery Catalog into the committed Data Catalog.

The dataset is what adding the photo from the Discovery Catalog makes
(``discovery/application/service_acquire.py``): one row that says which photo
it is and where it lies, with no picture, written from its source's manifest,
so its service is asked for nothing. It has a stable id, for an example to name
it by, and its source's publisher and license. Run from the repository root
with the source's folder in ``discovery/``, the photo's id there and the
dataset's id, the first time and again after a change of the source's manifest:

    python scripts/build_photo_dataset.py source.<publisher>.<name>@1 photo data.<publisher>.<name>

Every date the dataset records is pinned, so it writes the same files each time
(``test_discovery/test_committed_photos.py`` holds each committed photo to that).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

#: When a committed photo says it was added: days before the date the catalogs'
#: frames are taken on (``test_frontend/utils/catalog_clock.py``).
ADDED = datetime(2026, 11, 17, tzinfo=timezone.utc)


def write_photo(source: Path, resource_id: str, dataset_id: str, catalog: Path) -> Path:
    """Write the photo *resource_id* of the source in the folder *source* into
    the folder *catalog* as the dataset *dataset_id*, and return its folder."""
    from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, load_dataset_manifest, write_manifest
    from utk_curio.backend.app.discovery.application import service_acquire
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
    from utk_curio.backend.app.discovery.infrastructure.transport import HttpDiscoveryTransport
    from utk_curio.backend.app.discovery.providers import build_service

    manifest = load_source_manifest(source)
    target, added = catalog / f"{dataset_id}@1", ADDED.strftime("%Y-%m-%dT%H:%M:%SZ")

    def install(path, filename, fmt, *, title, discovery_source, row_count, collection, description, tags):
        (target / "data").mkdir(parents=True, exist_ok=True)
        shutil.move(path, target / "data" / filename)
        write_manifest(DatasetManifest(
            id=dataset_id, name=title, version="1.0.0", format=fmt, description=description,
            publisher=manifest.publisher, license=manifest.license, tags=tags, data_file=f"data/{filename}", major=1,
            source_label=manifest.name, created_at=added, updated_at=added, row_count=row_count,
            discovery_source=discovery_source, collection={**collection, "indexedAt": added},
        ), target)
        return {"id": dataset_id}

    clock = SimpleNamespace(time=ADDED.timestamp, gmtime=ADDED.utctimetuple, strftime=time.strftime)
    with mock.patch.object(service_acquire, "time", clock):
        service_acquire.ServiceAcquire(
            user_key="1", service_for=lambda said: build_service(said, HttpDiscoveryTransport()),
            install_bytes=None, find_held=lambda *_asked: None, install_path=install,
        ).acquire(manifest, resource_id)
    # The catalog reads it as it reads every committed dataset.
    load_dataset_manifest(target)
    return target


def main(source: str, resource_id: str, dataset_id: str) -> None:
    with tempfile.TemporaryDirectory(prefix="curio-photo-dataset-") as state:
        os.environ["CURIO_STATE_DIR"] = state
        print(write_photo(REPO / "discovery" / source, resource_id, dataset_id, REPO / "datasets"))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
