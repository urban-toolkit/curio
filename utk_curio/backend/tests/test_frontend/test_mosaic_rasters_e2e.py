"""Playwright E2E: Mosaic Rasters gives the node after it one raster.

The drone photos that Curio ships as a collection go through a dataflow that
holds the Media package's Mosaic Rasters: Data Loading takes the collection, a
Python node keeps the photos of one year, Mosaic Rasters joins them with the
code the package ships, and a Python node reads the one raster it gets, its size
and the mean of each of its bands.

The node by itself, with no browser and no stack, is
``test_packages/test_media_package.py``'s. The Media package's other node for a
collection, which draws it on a map, is ``test_map_tiles_e2e.py``'s.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_mosaic_rasters_e2e.py -v
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from .utils import (
    REPO_ROOT,
    api_json,
    node_locator,
    play_node,
    read_node_output_text,
    require_owner_view,
    stub_login_and_enter_workflow,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

NAME = "Mosaic of a collection"
MEDIA = "curio.media@1"
LOADING, PYTHON = "curio.builtin/data-loading", "curio.builtin/python-computation"
MOSAIC_RASTERS = "curio.media/mosaic-rasters"
#: The collection of drone photos in every account's Data Catalog: for each
#: year two files of three bands, side by side, 32 by 32 cells each.
PHOTOS = "data.curio.storage-orthos"

#: What a new Mosaic Rasters opens with.
MOSAIC_CODE = Path(REPO_ROOT, "packages", MEDIA, "sources", "mosaic-rasters.py").read_text(encoding="utf-8")
READER_CODE = """mosaic = input_0
means = [round(float(band.mean()), 2) for band in mosaic.read()]
print(f"{mosaic.width} by {mosaic.height} cells, band means {means}")

return means
"""
#: What that prints of the two photos of 2024 as one raster.
READ = "64 by 32 cells, band means [108.5, 137.5, 124.0]"
MOSAIC, READER = "mosaic-joined", "mosaic-reader"
#: The nodes in turn, each reading the one before it: its id, its type and its code.
CHAIN = (
    ("mosaic-photos", LOADING, f'photos = curio_load_collection("{PHOTOS}")\n\nreturn photos\n'),
    ("mosaic-one-year", PYTHON, 'photos = input_0\n\nreturn photos[photos["year"] == 2024]\n'),
    (MOSAIC, MOSAIC_RASTERS, MOSAIC_CODE),
    (READER, PYTHON, READER_CODE),
)


def _spec() -> dict:
    ids = [node_id for node_id, _type, _code in CHAIN]
    return {"dataflow": {
        "name": NAME, "task": "", "description": "", "packages": [MEDIA, "curio.rasterization@1"], "datasets": [],
        "nodes": [{
            "id": node_id, "type": node_type, "x": 680 * place, "y": 0, "content": code,
            "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
        } for place, (node_id, node_type, code) in enumerate(CHAIN)],
        "edges": [{
            "id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target,
            "sourceHandle": "out", "targetHandle": "in",
        } for source, target in zip(ids, ids[1:])],
    }}


def test_mosaic_rasters_joins_a_collections_files_into_one_raster_the_next_node_reads(
    app_frontend: "FrontendPage", current_server: str, page,
):
    page.emulate_media(reduced_motion="reduce")
    session = stub_login_and_enter_workflow(
        page, frontend_url=app_frontend.base_url, backend_url=current_server,
        name="Mosaic Rasters", username="mosaic_rasters_e2e", project_name=NAME, project_spec=_spec(),
    )
    require_owner_view(page)
    api_json(f"{current_server}/api/dataflows/{session['project']['id']}/datasets/install", session["token"],
             method="POST", payload={"datasetId": PHOTOS})
    node_locator(page, READER).wait_for(state="visible", timeout=45000)
    # An account without the packages a dataflow lists gets them as it opens it,
    # and only then does the node draw as Mosaic Rasters, with an output box.
    node_locator(page, MOSAIC).locator("[data-curio-node-output]").wait_for(state="attached", timeout=120000)

    # Playing the last node plays the three before it.
    play_node(page, READER)
    wait_for_node_done(page, READER, node_type=PYTHON)
    said = read_node_output_text(page, READER)
    assert READ in said, f"the node after Mosaic Rasters read {said!r}, not {READ!r}"
