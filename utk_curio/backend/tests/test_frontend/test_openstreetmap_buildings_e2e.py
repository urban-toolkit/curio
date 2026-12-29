"""OpenStreetMap Buildings on the canvas, before a Map Editor and a map.

The dataflow the OpenStreetMap package's skill is evaluated on, with a Map
Editor before its map. OpenStreetMap Buildings reads the buildings around Wall
Street from the extract Curio ships, by the path and the box its widgets hold.
The Map Editor takes one building out by its ``building_id``. An Autark map
draws the rest: it is handed every other piece, those with a height at their own
top and those with none 6 m tall, read from what the grammar handed autk-map
(``window.__curio_mapHanded``).

No dataflow Curio ships uses the package, so the account adds it first. The map
needs WebGPU, so this test runs on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_openstreetmap_buildings_e2e.py -v
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from .utils import (
    REPO_ROOT,
    api_json,
    assert_autark_map_drawn,
    play_node,
    read_node_output_text,
    require_owner_view,
    stub_db_login,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

PACKAGE = "curio.openstreetmap@1"
EVALUATED = Path(REPO_ROOT) / "packages" / PACKAGE / "skills" / "openstreetmap" / "evals" / "files" / "wall-street.json"
LOADER, EDITOR, MAP = "buildings", "site", "wall-street-map"
#: A building of one piece, with no height.
TAKEN_OUT = "way/1050341484"

_HANDED_JS = ("([id, table]) => typeof window.__curio_mapHanded === 'function' ? window.__curio_mapHanded(id, table) "
              ": Promise.resolve(null)")


def _edge(source: str, target: str) -> dict:
    return {
        "id": f"reactflow__edge-{source}out-{target}in",
        "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in",
    }


def _spec() -> dict:
    spec = json.loads(EVALUATED.read_text(encoding="utf-8"))
    flow = spec["dataflow"]
    (shown,) = [node for node in flow["nodes"] if node["id"] == MAP]
    shown["x"] = 1600
    flow["nodes"].append({
        "id": EDITOR, "type": "curio.builtin/edit-features", "title": "Site", "x": 800, "y": 0,
        "content": f'return curio_edit_features(input_0, [\n    {{"op": "remove", "ids": ["{TAKEN_OUT}"]}},\n], key="building_id")\n',
        "in": "DEFAULT", "out": "DEFAULT", "goal": "Take one building out.", "metadata": {"keywords": []},
    })
    flow["edges"] = [_edge(LOADER, EDITOR), _edge(EDITOR, MAP)]
    return spec


def test_a_map_draws_each_piece_of_an_extracts_buildings_but_those_a_map_editor_takes_out(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    spec = _spec()
    session = stub_db_login(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="OpenStreetMap Buildings",
        username="openstreetmap_buildings",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    dataflow = session["project"]["id"]
    api_json(f"{current_server}/api/packages/projects/{dataflow}/install", session["token"], method="POST",
             payload={"dirName": PACKAGE})
    page.goto(f"{app_frontend.base_url}/dataflow/{dataflow}")
    page.wait_for_load_state("domcontentloaded")
    require_owner_view(page)

    # The map's Play runs the two nodes before it first.
    play_node(page, MAP)
    wait_for_node_done(page, LOADER, node_type=f"{PACKAGE.split('@')[0]}/openstreetmap-buildings")
    wait_for_node_done(page, EDITOR, node_type="curio.builtin/edit-features")
    wait_for_node_done(page, MAP, node_type="curio.builtin/autk-grammar")
    said = read_node_output_text(page, LOADER)
    assert "Buildings: 89. Pieces: 506. Pieces with no height: 12." in said, said
    assert_autark_map_drawn(page, MAP, timeout=60000, attach_as="the buildings around Wall Street, but one")

    handed = page.evaluate(_HANDED_JS, [MAP, "input_0"]) or []
    tops = [feature["tops"].get("height") for feature in handed]
    assert len(tops) == 505, f"the map was handed {len(tops)} pieces"
    assert (tops.count(6), max(tops)) == (11, 290), sorted(tops)
