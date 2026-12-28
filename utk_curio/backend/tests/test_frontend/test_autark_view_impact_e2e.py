"""What is seen from places in an Autark node: an ``impact`` pass, and a map
whose camera stands at one.

Each scene is a few boxes on a square of ground in zone 18 of UTM, where the
shares of a view can be worked out by hand or ray by ray:

- a building of two heights, a tower on a podium, given as two rows of one
  ``building_id``, is one row of an ``impact`` pass that counts buildings. A
  compute step hands that row on through the sandbox, and a map in the next
  node draws it: the podium to its own roof and the tower to its own;
- a map that stands at a row of a table shows what a render pass measured
  there: the shares of building, ground and sky in the square in its middle are
  the pass's own. The buildings load before the ground, which autk-db would
  otherwise cut to their footprints, and the map keeps the zone its table came
  in: World Mercator, autk-db's own system, would widen every street by a third
  at New York and lower its buildings.

The passes and the maps need WebGPU, so these tests run on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_view_impact_e2e.py -v
"""
from __future__ import annotations

import base64
import json
import time
from io import BytesIO

import pytest

from .utils import (
    api_json,
    assert_autark_map_drawn,
    frame_nodes,
    load_artifact_as_dict,
    node_execution_timeout_ms,
    node_locator,
    park_pointer,
    play_node,
    read_node_error_text,
    require_owner_view,
    save_dataflow,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
    wait_for_run_all_to_end,
    watch_run_all,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS

pytestmark = pytest.mark.accounts

AUTK = "curio.builtin/autk-grammar"
SCENE, STEP, MAP = "vi-scene", "vi-step", "vi-map"
#: The nodes whose output a save records: those whose Save toggle is on.
SAVED = {STEP}

#: What every scene is made with: boxes and points in metres from a corner of Lower Manhattan, in zone 18 of UTM.
MAKERS = """import geopandas as gpd
from shapely.geometry import Point, box

X, Y = 583330, 4507340


def at(west, south, east, north):
    return box(X + west, Y + south, X + east, Y + north)


def table(rows, layer_type=None):
    frame = gpd.GeoDataFrame(rows, geometry="geometry", crs=32618)
    if layer_type:
        frame.metadata = {"layerType": layer_type}
    return frame


def building(name, west, south, east, north, height, base=0.0, **more):
    return {"building_id": name, "height": height, "min_height": base, **more, "geometry": at(west, south, east, north)}


def eye(name, x, y, z, bearing, pitch):
    return {"view_id": name, "bearing": float(bearing), "pitch": float(pitch), "geometry": Point(X + x, Y + y, z)}


"""


def _node(node_id: str, node_type: str, x: int, y: int, content: str, **more) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
        **({"saveOutputDataset": True} if node_id in SAVED else {}), **more,
    }


def _autark(node_id: str, x: int, y: int, document: dict, **more) -> dict:
    return _node(node_id, AUTK, x, y, json.dumps(document, indent=2), **more)


def _flow(name: str, scene: str, *nodes: dict) -> dict:
    """A dataflow of the scene, made by a Python node, and *nodes*, each fed by the one before it."""
    listed = [_node(SCENE, "curio.builtin/data-loading", 0, 0, MAKERS + scene), *nodes]
    edges = [{
        "id": f"reactflow__edge-{source['id']}out-{target['id']}in", "source": source["id"], "target": target["id"],
        "sourceHandle": "out", "targetHandle": "in",
    } for source, target in zip(listed, listed[1:])]
    return {"dataflow": {"name": name, "task": "", "nodes": listed, "edges": edges}}


def _open(page, app_frontend, current_server, flow: dict, username: str) -> tuple[str, str]:
    session = stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=flow["dataflow"]["name"],
        username=username,
        project_name=flow["dataflow"]["name"],
        project_spec=flow,
    )
    require_owner_view(page)
    return session["token"], session["project"]["id"]


def _play(page, node_id: str) -> None:
    """Play *node_id*, which runs the nodes above it too, to its end, which must be Done."""
    watch_run_all(page)
    play_node(page, node_id)
    wait_for_run_all_to_end(page, timeout_ms=node_execution_timeout_ms(AUTK))
    status = wait_for_node_settled(page, node_id, node_type=AUTK)
    assert status == "done", f"{node_id} ended {status!r}, saying {read_node_error_text(node_locator(page, node_id))!r}"


def _stored(page, current_server: str, token: str, project_id: str, node_id: str, *, timeout_s: float = 60) -> dict:
    """The tables *node_id* handed on, by name, as the sandbox stores them."""
    save_dataflow(page)
    deadline = time.monotonic() + timeout_s
    while True:
        project = api_json(f"{current_server}/api/projects/{project_id}", token)
        recorded = {o["node_id"]: o["filename"] for o in project.get("outputs") or []}
        if node_id in recorded:
            handed = load_artifact_as_dict(recorded[node_id])["data"]
            layers = handed["data"] if handed["dataType"] == "outputs" else [handed]
            return {layer["layerName"]: layer for layer in layers}
        assert time.monotonic() < deadline, f"{node_id}'s output was never recorded: {sorted(recorded)}"
        time.sleep(0.5)


def _picture(page, map_id: str):
    """The pixels of *map_id*'s one map, once two reads in a row agree."""
    from PIL import Image

    frame_nodes(page, [map_id])
    assert_autark_map_drawn(page, map_id, timeout=60000, attach_as=f"what {map_id} shows")
    park_pointer(page)
    last = None
    for _ in range(40):
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, map_id)
        if url and url == last:
            return Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")
        last = url
        page.wait_for_timeout(250)
    raise AssertionError(f"{map_id}'s map never drew one picture twice")


#: What the maps draw buildings and ground in; whatever is neither is the map's background, the sky.
RED, GREEN = "#d62728", "#2ca02c"


def _square(picture):
    """The square in the middle of *picture*, as high as it, which is the picture a pass renders from the same
    place through the same lens, with what each pixel shows: ``building``, ``ground`` or ``sky``."""
    import numpy as np

    pixels = np.asarray(picture, dtype=int)
    height, width = pixels.shape[:2]
    assert width >= height, f"the map's canvas is {width} by {height}: no square as high as it fits in it"
    left = (width - height) // 2
    red, green, _ = np.moveaxis(pixels[:, left:left + height], -1, 0)
    return np.where(red > green + 20, "building", np.where(green > red + 20, "ground", "sky"))


def test_a_building_of_two_heights_is_one_row_of_an_impact_pass_and_the_next_map_raises_each_part_to_its_own(
    app_frontend, current_server, page,
):
    # A tower 20 m wide and 90 m tall on a podium 40 m wide and 30 m tall, a building with no height,
    # and, in the second city alone, a tower of 50 m on an empty lot. The eye is 100 m south of them all.
    scene = """city = [
    building("two heights", -20, 0, 20, 40, 30.0),
    building("two heights", -10, 10, 10, 30, 90.0, base=30.0),
    building("no height", 60, 0, 80, 20, None),
]
return {
    "city": table(city, "buildings"),
    "city_with_tower": table(city + [building("new", -80, 0, -60, 20, 50.0)], "buildings"),
    "eyes": table([eye("south", 0, -100, 1.6, 0, 0)]),
}
"""
    look = {"bearing": "bearing", "pitch": "pitch"}
    impact = {"compute": [{
        "type": "impact", "outputTableName": "view_change",
        "layers": [{"id": "city", "dataRef": "city", "afterRef": "city_with_tower", "type": "buildings",
                    "objectIdProperty": "building_id"}],
        "viewpoints": {"dataRef": "eyes", "direction": look},
        "camera": {"fov": 90, "clip": {"near": 1, "far": 1000}}, "tileSize": 256,
        "aggregation": {"type": "objects"},
    }]}
    seen = {"map": {
        "camera": {"standAt": {"dataRef": "eyes", "direction": look, "fov": 90}},
        "layerRefs": [{"dataRef": "view_change", "color": RED}],
    }}
    flow = _flow("Autark impact by building", scene, _autark(STEP, 640, 0, impact),
                 _autark(MAP, 1280, 0, seen, width=900, height=620))
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_impact_by_building")
    _play(page, MAP)

    # One row a building of either city, each with what changed at the top of it.
    change = _stored(page, current_server, token, project_id, STEP)["view_change"]
    assert change["layerType"] == "buildings", change["layerType"]
    rows = {f["properties"]["building_id"]: f for f in change["data"]["features"]}
    assert list(rows) == ["two heights", "no height", "new"], list(rows)
    assert {name: f["properties"]["stands"] for name, f in rows.items()} == {
        "two heights": "both", "no height": "both", "new": "after"}
    for name, before, after, result in (("two heights", 1, 1, "same"), ("no height", 1, 1, "same"), ("new", 0, 1, "gain")):
        row = rows[name]["properties"]
        assert (row["before_looks"], row["after_looks"], row["result_looks"]) == (before, after, result), (name, row)
    # Each part keeps its own height and base, and the one with none stands 6 m tall.
    parts = {name: f["properties"]["parts"] for name, f in rows.items()}
    parts = {name: json.loads(held) if isinstance(held, str) else held for name, held in parts.items()}
    assert [(part["height"], part.get("min_height", 0)) for part in parts["two heights"]] == [(30, 0), (90, 30)], parts
    assert [part["height"] for part in parts["no height"]] == [6], parts
    assert rows["two heights"]["geometry"]["type"] == "GeometryCollection", rows["two heights"]["geometry"]["type"]

    # The map of those rows, from the same eye: through a lens of 90 degrees a roof *up* metres above the eye and *far*
    # metres away stands up / far of half the picture above its middle.
    picture = _square(_picture(page, MAP))
    size = len(picture)

    def roof(x: float) -> float:
        """How high the drawing reaches above the picture's middle where the eye looks *x* metres aside per metre ahead."""
        column = picture[:, int(round((x + 1) / 2 * size))]
        drawn = [row for row, shows in enumerate(column) if shows == "building"]
        return (size / 2 - drawn[0]) / (size / 2) if drawn else 0.0

    heights = {"podium": (0.15, 28.4 / 100), "tower": (0.0, 88.4 / 110), "new": (-0.7, 48.4 / 100), "no height": (0.7, 4.4 / 100)}
    apart = {name: (round(roof(x), 3), round(expected, 3)) for name, (x, expected) in heights.items()}
    assert all(abs(drawn - expected) <= 0.02 for drawn, expected in apart.values()), (
        f"the roofs stand at {apart} of half the picture, each drawn and as its height says: a part of a building "
        "does not stand at its own height, or the map is stretched"
    )


def test_a_map_that_stands_at_a_place_shows_the_shares_a_pass_measured_there(app_frontend, current_server, page):
    # Five buildings along a street, on ground that ends beyond them: from the eye's place 12 m up, 0.627 of the view is
    # building, 0.240 ground and 0.132 sky. World Mercator would show 0.239 of sky, and ground cut to the footprints 0.373.
    scene = """city = [
    building("a", -60, 20, -12, 90, 45.0),
    building("b", 12, 40, 60, 110, 70.0),
    building("c", -60, 120, -15, 180, 30.0),
    building("d", -8, 190, 40, 230, 60.0),
    building("e", 70, 20, 110, 60, 25.0),
]
return {
    "city": table([{**row, "class": "building"} for row in city], "buildings"),
    "ground": table([{"class": "ground", "geometry": at(-250, -100, 250, 400)}]),
    "eyes": table([eye("elsewhere", 200, 300, 60, 180, -20), eye("street", 0, -30, 12, 10, 8)]),
}
"""
    look = {"bearing": "bearing", "pitch": "pitch"}
    measured = {"compute": [{
        "type": "render", "outputTableName": "views",
        "layers": [{"id": "city", "dataRef": "city", "type": "buildings", "classProperty": "class"},
                   {"id": "ground", "dataRef": "ground", "type": "polygons", "classProperty": "class"}],
        "viewpoints": {"dataRef": "eyes", "direction": look},
        "aggregation": {"type": "classes", "by": "class", "includeBackground": True, "backgroundLayerType": "sky"},
        "camera": {"fov": 60, "clip": {"near": 1, "far": 2000}}, "tileSize": 256,
    }]}
    shown = {"map": {
        "camera": {"standAt": {"dataRef": "views", "key": "view_id", "picked": "street", "direction": look, "fov": 60}},
        "layerRefs": [{"dataRef": "city", "color": RED}, {"dataRef": "ground", "color": GREEN}],
    }}
    flow = _flow("Autark view from a place", scene, _autark(STEP, 640, 0, measured),
                 _autark(MAP, 1280, 0, shown, width=900, height=620))
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_view_from_a_place")
    _play(page, MAP)

    views = _stored(page, current_server, token, project_id, STEP)["views"]["data"]["features"]
    pass_shares = next(f["properties"]["compute"]["render"]["classes"] for f in views if f["properties"]["view_id"] == "street")
    by_hand = {"building": 0.627, "ground": 0.240, "sky": 0.132}
    assert set(pass_shares) == set(by_hand) and all(abs(pass_shares[name] - share) <= 0.01 for name, share in by_hand.items()), (
        f"the pass measured {pass_shares}, and ray by ray the view holds {by_hand}")

    picture = _square(_picture(page, MAP))
    map_shares = {name: float((picture == name).mean()) for name in by_hand}
    assert all(abs(map_shares[name] - pass_shares[name]) <= 0.02 for name in by_hand), (
        f"the map shows {map_shares} from the place where the pass measured {pass_shares}")
