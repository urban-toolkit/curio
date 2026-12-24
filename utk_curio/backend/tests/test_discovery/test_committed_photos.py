"""The photos of map tiles the Data Catalog ships are what adding them from the
Discovery Catalog makes now.

Such a photo is one row, written from its source's manifest and committed under
an id of its own (``scripts/build_photo_dataset.py``). What a run of one brings
is ``test_runs/test_runs_bring_tiles.py``'s, what a map of one gets
``test_projects/test_map_tiles_photos.py``'s, and one loads on a canvas in
``test_frontend/test_dataset_catalog_datasets_e2e.py``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from utk_curio.backend.tests.dataset_catalog_coverage import committed_photos, photo_of
from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT

COMMITTED = committed_photos()


def _script():
    path = Path(__file__).resolve().parents[4] / "scripts" / "build_photo_dataset.py"
    spec = importlib.util.spec_from_file_location("build_photo_dataset", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_catalog_ships_a_photo():
    """Without one, every test of :data:`COMMITTED` collects nothing."""
    assert COMMITTED


@pytest.mark.parametrize("dataset", COMMITTED, ids=[dataset.dataset_id for dataset in COMMITTED])
def test_a_shipped_photo_is_what_the_script_writes_from_its_source_now(app, dataset, tmp_path):
    source, photo = photo_of(dataset)

    written = _script().write_photo(SHIPPED_ROOT / source.dir_name, photo.id, dataset.dataset_id, tmp_path / "catalog")

    again = f"run python scripts/build_photo_dataset.py {source.dir_name} {photo.id} {dataset.dataset_id}"
    said, now = ((folder / "manifest.json").read_text(encoding="utf-8") for folder in (dataset.root, written))
    assert said == now, again
    held, now = (pq.read_table(folder / dataset.manifest.data_file) for folder in (dataset.root, written))
    assert (held.column_names, held.to_pylist()) == (now.column_names, now.to_pylist()), again
