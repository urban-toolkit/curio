"""What is seen from places in an Autark node: an ``impact`` pass, a map whose
camera stands at one, and windows drawn on their walls.

Each scene is a few boxes on a square of ground in zone 18 of UTM, where the
shares of a view can be worked out by hand or ray by ray:

- views worked out by hand, each row looking its own way, come out exact in a
  compute step, in a node that also draws, and in one whose document writes its
  ``workspaces``;
- so do views over files a node loads itself, which autk-db would cut to the
  first of them, whether in meters or in longitude and latitude;
- a document whose own ``workspaces`` is in feet, or in degrees, fails, saying
  what to write: a pass there, and a map that stands at a place;
- a building of two heights, a tower on a podium, given as two rows of one
  ``building_id``, is one row of an ``impact`` pass that counts buildings. A
  compute step hands that row on through the sandbox, and a map in the next
  node draws it: the podium to its own roof and the tower to its own;
- a design on an empty lot, as Stack Blocks gives it, beside buildings with
  OpenStreetMap's columns: an ``impact`` pass finds what two render passes find,
  and the same in a node that draws and in a step on a database, which are given
  longitude and latitude. The map draws the design, though it stands outside
  every table loaded before it, and opens on the city;
- a map that stands at a row of a table shows what a render pass measured
  there: the shares of building, ground and sky in the square in its middle are
  the pass's own. The buildings load before the ground, which autk-db would
  otherwise cut to their footprints, and the map keeps the zone its table came
  in: World Mercator, autk-db's own system, would widen every street by a third
  at New York and lower its buildings;
- windows in rows of a height stand on the walls of the house they replace, a
  double-click picks the one under it, R stands at the place again, another
  ``picked`` stands at another place, and plots open the columns an ``impact``
  pass wrote.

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

from .test_widget_tags_e2e import _open_tab
from .utils import (
    api_json,
    assert_autark_map_drawn,
    assert_in_view,
    autark_map_framing,
    dismiss_toasts,
    frame_nodes,
    load_artifact_as_dict,
    node_execution_timeout_ms,
    node_locator,
    park_pointer,
    play_node,
    read_node_error_text,
    require_owner_view,
    save_dataflow,
    set_node_code,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
    wait_for_run_all_to_end,
    watch_run_all,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS

pytestmark = pytest.mark.accounts

AUTK = "curio.builtin/autk-grammar"
SCENE, STEP, MAP = "vi-scene", "vi-step", "vi-map"
#: A node that computes and draws, one whose document writes its ``workspaces``, and a step on a database of its own.
BOTH, WRITTEN, KEPT = "vi-both", "vi-written", "vi-kept"
#: The nodes whose output a save records: those whose Save toggle is on.
SAVED = {STEP, BOTH, WRITTEN, KEPT}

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


def _flow(name: str, scene: str, *nodes: dict, fed_by: dict | None = None) -> dict:
    """A dataflow of the scene, made by a Python node, and *nodes*, each fed by the one before it, or by the one
    *fed_by* names for it."""
    listed = [_node(SCENE, "curio.builtin/data-loading", 0, 0, MAKERS + scene), *nodes]
    feeds = {target["id"]: source["id"] for source, target in zip(listed, listed[1:])} | (fed_by or {})
    edges = [{
        "id": f"reactflow__edge-{source}out-{target}in", "source": source, "target": target,
        "sourceHandle": "out", "targetHandle": "in",
    } for target, source in feeds.items()]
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


#: Counts of 64 by 64 pixels through a lens of 90 degrees, which the scenes below are worked out in by hand.
BY_HAND = {"camera": {"fov": 90, "clip": {"near": 1, "far": 3000}}, "tileSize": 64}
SKY = {"type": "classes", "includeBackground": True, "backgroundLayerType": "sky"}
LOOK = {"bearing": "bearing", "pitch": "pitch"}


def test_the_cases_worked_out_by_hand_come_out_exact_in_a_compute_step_and_in_a_node_that_draws(
    app_frontend, current_server, page,
):
    # Each scene stands in tables of its own, on one place: a pass names its own alone. From the eyes 500 m up, a wall
    # 1,000 m tall stands 50 m to the north, from straight ahead to 100 m east. From the one 30 m up, a tower 20 m wide
    # stands 40 m to the north, in two rows of one id, the one on the other. From the one 50 m up, a building fills the
    # left half of the view and a tree half as tall the right. The last two look up between two walls 100 m apart.
    scene = """return {
    "wall": table([building("wall", 0, 50, 100, 60, 1000.0)], "buildings"),
    "hut": table([building("hut", -5, -20, 5, -10, 3.0)], "buildings"),
    "stack": table([building("tower", -10, 40, 10, 60, 30.0), building("tower", -10, 40, 10, 60, 60.0, base=30.0)], "buildings"),
    "row": table([{**building("left", -100, 50, 0, 60, 100.0), "class": "building"}, {**building("crown", 0, 50, 100, 60, 50.0), "class": "tree"}], "buildings"),
    "street": table([building("west", -90, -500, -50, 500, 150.0), building("east", 50, -500, 90, 500, 150.0)], "buildings"),
    "around": table([eye(name, 0, 0, 500, bearing, 0) for name, bearing in (("north", 0), ("east", 90), ("south", 180), ("west", 270))]),
    "turned": table([eye(name, 0, 0, 500, bearing, 0) for name, bearing in (("left", -30), ("ahead", 0), ("right", 30))]),
    "ahead": table([eye("ahead", 0, 0, 500, 0, 0)]),
    "low": table([eye("low", 0, 0, 30, 0, 0)]),
    "level": table([eye("level", 0, 0, 50, 0, 0)]),
    "up": table([eye("ground", 0, 0, 0, 0, 90), eye("fifty", 0, 0, 50, 0, 90)]),
}
"""
    wall = {"id": "wall", "dataRef": "wall", "type": "buildings"}
    new_wall = {"id": "wall", "dataRef": None, "afterRef": "wall", "type": "buildings"}

    def look(table: str, out: str, layer: dict, **more) -> dict:
        return {"type": "render", "outputTableName": out, "layers": [layer], "viewpoints": {"dataRef": table, "direction": LOOK},
                "aggregation": SKY, **BY_HAND, **more}

    compute = [
        look("around", "half", wall),
        look("turned", "each", wall),
        look("ahead", "mean", wall, viewpoints={"dataRef": "ahead", "direction": {**LOOK, "turns": [-30, 0, 30]}}),
        {**look("ahead", "from_nothing", new_wall), "type": "impact"},
        {**look("ahead", "beside_a_hut", new_wall), "type": "impact",
         "layers": [{"id": "hut", "dataRef": "hut", "type": "buildings"}, new_wall]},
        {**look("low", "stacked", new_wall), "type": "impact", "aggregation": {"type": "objects"},
         "layers": [{"id": "stack", "dataRef": None, "afterRef": "stack", "type": "buildings", "objectIdProperty": "building_id"}],
         "viewpoints": {"dataRef": "low", "sampling": {"directions": 4}}},
        look("level", "classes", {"id": "row", "dataRef": "row", "type": "buildings", "classProperty": "class"},
             aggregation={**SKY, "by": "class"}),
        look("up", "canyon", {"id": "street", "dataRef": "street", "type": "buildings"}),
    ]
    drawn = {"map": {"layerRefs": [{"dataRef": "stacked"}]}}
    zone = {"workspaces": [{"coordinateFormat": "EPSG:32618", "precisionGrid": 0.01}]}
    flow = _flow("Autark views by hand", scene, _autark(STEP, 640, 0, {"compute": compute}),
                 _autark(BOTH, 640, 700, {"compute": compute, **drawn}),
                 _autark(WRITTEN, 1400, 0, {**zone, "compute": compute, **drawn}),
                 fed_by={BOTH: SCENE, WRITTEN: SCENE})
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_views_by_hand")
    for node_id in (STEP, BOTH, WRITTEN):
        _play(page, node_id)

    share = {"half": [0.5, 0.25, 0, 0], "each": [0.21875, 0.5, 0.609375], "mean": [(0.21875 + 0.5 + 0.609375) / 3],
             "canyon": [1 - 0.34375, 0.5]}
    problems = []
    for node_id in (STEP, BOTH, WRITTEN):
        handed = _stored(page, current_server, token, project_id, node_id)
        rows = {name: [f["properties"] for f in handed[name]["data"]["features"]] for name in ("from_nothing", "beside_a_hut", "stacked", "classes", *share)}
        saw = {name: [row["compute"]["render"]["classes"].get("buildings", 0) for row in rows[name]] for name in share}
        saw["classes"] = [rows["classes"][0]["compute"]["render"]["classes"][name] for name in ("building", "tree", "sky")]
        for name in ("from_nothing", "beside_a_hut"):
            row = rows[name][0]
            saw[name] = [row["before_sky"], row["after_sky"], row["change_sky"], row["result_sky"]]
        saw["stacked"] = [[row["building_id"], row["stands"], row["before_looks"], row["after_looks"], row["after_pixels"]] for row in rows["stacked"]]
        wanted = {**share, "classes": [0.5, 0.25, 0.25], "from_nothing": [1, 0.5, -50, "loss"], "beside_a_hut": [1, 0.5, -50, "loss"],
                  "stacked": [["tower", "after", 0, 0.25, 0.046875]]}
        for name, expected in wanted.items():
            got, want = (json.loads(json.dumps(value), parse_float=lambda text: round(float(text), 6)) for value in (saw[name], expected))
            if got != want:
                problems.append(f"{node_id} {name}: {got}, by hand {want}")
    assert not problems, "\n".join(problems)


def test_the_files_a_node_loads_itself_are_seen_whole_too(app_frontend, current_server, page):
    # The wall of the cases above and a hut, each a source of the node's own data section, the hut first. autk-db cuts what it
    # loads beside the hut to it: with the wall gone, both cities would look the same. The last node has its files in longitude
    # and latitude, and works in the zone of UTM they lie in.
    makers: dict = {}
    exec(MAKERS, makers)  # noqa: S102 - the makers above, as a Python node runs them
    files = {
        "hut": ("buildings", makers["table"]([makers["building"]("hut", -5, -20, 5, -10, 3.0)])),
        "wall": ("buildings", makers["table"]([makers["building"]("wall", 0, 50, 100, 60, 1000.0)])),
        "ahead": ("points", makers["table"]([makers["eye"]("ahead", 0, 0, 500, 0, 0)])),
    }

    def document(system: int, **more) -> dict:
        return {
            "data": [{"type": "geojson", "outputTableName": name, "layerType": layer_type, "coordinateFormat": f"EPSG:{system}",
                      "geojsonObject": json.loads(frame.to_crs(system).to_json())} for name, (layer_type, frame) in files.items()],
            "compute": [{
                "type": "impact", "outputTableName": "seen", "viewpoints": {"dataRef": "ahead", "direction": LOOK}, "aggregation": SKY, **BY_HAND,
                "layers": [{"id": "hut", "dataRef": "hut", "type": "buildings"},
                           {"id": "wall", "dataRef": None, "afterRef": "wall", "type": "buildings"}],
            }],
            **more,
        }

    drawn = {"map": {"layerRefs": [{"dataRef": "wall"}]}}
    nodes = [_autark(STEP, 0, 0, document(32618)), _autark(BOTH, 0, 700, document(32618, **drawn)),
             _autark(WRITTEN, 760, 0, document(4326, **drawn))]
    flow = {"dataflow": {"name": "Autark files seen whole", "task": "", "nodes": nodes, "edges": []}}
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_files_seen_whole")
    saw = {}
    for node_id in (STEP, BOTH, WRITTEN):
        _play(page, node_id)
        [row] = [f["properties"] for f in _stored(page, current_server, token, project_id, node_id)["seen"]["data"]["features"]]
        saw[node_id] = [row["before_sky"], row["after_sky"], row["change_sky"], row["result_sky"]]
    assert saw == dict.fromkeys((STEP, BOTH, WRITTEN), [1, 0.5, -50, "loss"]), f"by hand, the wall takes half the sky: {saw}"


def test_a_workspace_in_feet_or_in_degrees_fails_a_pass_and_a_map_that_stands_at_a_place(app_frontend, current_server, page):
    # A document's own `workspaces` is taken as it is written: New York's State Plane system, in feet, for a pass, whose step runs
    # on a database, and longitude and latitude for a map. Heights are in meters, so neither shows a view as it is.
    scene = """return {
    "wall": table([building("wall", 0, 50, 100, 60, 60.0)], "buildings"),
    "eyes": table([eye("ahead", 0, 0, 2, 0, 0)]),
}
"""
    feet = {
        "workspaces": [{"coordinateFormat": "EPSG:2263", "precisionGrid": 0.01}],
        "compute": [{
            "type": "impact", "outputTableName": "seen", "writeBack": True, "viewpoints": {"dataRef": "eyes", "direction": LOOK}, "aggregation": SKY,
            "layers": [{"id": "wall", "dataRef": None, "afterRef": "wall", "type": "buildings"}],
        }],
    }
    degrees = {
        "workspaces": [{"coordinateFormat": "EPSG:4326", "precisionGrid": 1e-7}],
        "map": {"camera": {"standAt": {"dataRef": "eyes", "direction": LOOK}}, "layerRefs": [{"dataRef": "wall"}]},
    }
    flow = _flow("Autark workspaces not in meters", scene, _autark(KEPT, 640, 0, feet), _autark(MAP, 640, 700, degrees), fed_by={MAP: SCENE})
    _open(page, app_frontend, current_server, flow, "autark_workspaces_not_in_meters")
    to_write = "set its coordinateFormat in workspaces to a CRS in meters, such as EPSG:32618, the UTM zone of the place."
    for node_id, why in ((KEPT, 'Impact pass "seen": heights are in meters, and the workspace is in EPSG:2263, whose unit is a foot'),
                         (MAP, "camera.standAt: heights are in meters, and the workspace is in EPSG:4326, whose unit is a degree")):
        watch_run_all(page)
        play_node(page, node_id)
        wait_for_run_all_to_end(page, timeout_ms=node_execution_timeout_ms(AUTK))
        status = wait_for_node_settled(page, node_id, node_type=AUTK)
        said = read_node_error_text(node_locator(page, node_id)) or ""
        assert status == "error" and why in said and to_write in said, f"{node_id} ended {status!r}, saying {said!r}"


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


#: OpenStreetMap Buildings' rows of three buildings, in longitude and latitude, one of them with no height and one of two
#: pieces, and an outline drawn on the empty lot between them, marked for Stack Blocks. The lot is 30 m wide.
OSM_ROWS = """def piece(building_id, osm_type, osm_id, name, height, base, height_from, *sides, **more):
    return {"building_id": building_id, "osm_type": osm_type, "osm_id": osm_id, "name": name, "height": height,
            "min_height": base, "height_from": height_from, **more, "geometry": at(*sides)}


def degrees(frame, layer_type=None):
    placed = frame.to_crs(4326)
    if layer_type:
        placed.metadata = {"layerType": layer_type}
    return placed


osm = degrees(table([
    piece("way/1050341484", "way", 1050341484, "", 30.0, 0.0, "mapped", -60, 20, -20, 60),
    piece("way/278033596", "way", 278033596, "Corner House", None, 0.0, "", 20, 20, 60, 60),
    piece("relation/3", "way", 31, "Hall", 12.0, 0.0, "levels", -20, 80, 20, 120),
    piece("relation/3", "way", 32, "Hall", 40.0, 12.0, "mapped", -10, 90, 10, 110),
]), "buildings")
lot = degrees(table([{"building_id": "drawn/1", "design": 1, "geometry": at(-15, 25, 15, 55)}]))
"""


def _with_a_design() -> str:
    """OpenStreetMap Buildings' rows with a design of two blocks on the empty lot, as Stack Blocks' own function gives
    them, in GeoJSON."""
    import importlib.util
    from pathlib import Path

    import pandas as pd

    module = Path(__file__).resolve().parents[4] / "packages/curio.building-proposals@1/sources/building_proposals.py"
    loaded = importlib.util.spec_from_file_location("building_proposals_of_the_e2e", module)
    package = importlib.util.module_from_spec(loaded)
    loaded.loader.exec_module(package)
    scene: dict = {}
    exec(MAKERS + OSM_ROWS, scene)  # noqa: S102 - the scene above, as the node runs it
    return package.stack_blocks(pd.concat([scene["osm"], scene["lot"]], ignore_index=True), [40, 25], [100, 60]).to_json(na="null")


def test_a_design_on_an_empty_lot_changes_the_same_views_in_a_step_on_a_database_and_in_a_node_that_draws(
    app_frontend, current_server, page,
):
    # The tables come in longitude and latitude, as OpenStreetMap Buildings and Stack Blocks give them, and again in
    # metres (`m_...`), which a compute step with no database needs. The ground reaches 600 m each way.
    scene = OSM_ROWS + f"""
import json

DESIGNED = json.loads({json.dumps(_with_a_design())})
designed = degrees(gpd.GeoDataFrame.from_features(DESIGNED["features"], crs=4326), "buildings")
eyes = [eye("south", 0, -40, 1.6, 0, 10), eye("west", -120, 50, 20, 90, 0), eye("above", 0, -80, 120, 0, -30), eye("away", 0, -40, 1.6, 180, 10)]
tables = {{
    "city": osm, "city_with_design": designed,
    "ground": degrees(table([{{"geometry": at(-600, -600, 600, 600)}}])), "eyes": degrees(table(eyes)),
}}
metres = {{"m_" + name: frame.to_crs(32618) for name, frame in tables.items()}}
for name in ("m_city", "m_city_with_design"):
    metres[name].metadata = {{"layerType": "buildings"}}
nothing = metres["m_city"].iloc[:0].copy()
nothing.metadata = {{"layerType": "buildings"}}
return {{**tables, **metres, "nothing": nothing}}
"""

    def passes(prefix: str = "", **more) -> list[dict]:
        """What each eye sees, by class, and what is seen of each building, over the tables whose names start with *prefix*."""
        common = {"type": "impact", "viewpoints": {"dataRef": f"{prefix}eyes", "direction": LOOK},
                  "camera": {"fov": 70, "clip": {"near": 1, "far": 2000}}, "tileSize": 256, **more}
        city = {"id": "buildings", "dataRef": f"{prefix}city", "afterRef": f"{prefix}city_with_design", "type": "buildings"}
        ground = {"id": "ground", "dataRef": f"{prefix}ground", "type": "polygons"}
        return [
            {**common, "outputTableName": "seen", "layers": [city, ground], "aggregation": {**SKY, "by": "class"}},
            {**common, "outputTableName": "buildings_change", "layers": [{**city, "objectIdProperty": "building_id"}, ground],
             "aggregation": {"type": "objects"}},
        ]

    seen, change = passes("m_")
    ground = seen["layers"][1]
    alone = [{**seen, "type": "render", "outputTableName": side,
              "layers": [{"id": "buildings", "dataRef": table, "type": "buildings"}, ground]}
             for side, table in (("before", "m_city"), ("after", "m_city_with_design"))]
    without = [{**change, "outputTableName": name, "layers": [{**change["layers"][0], side: "nothing"}, ground]}
               for name, side in (("built", "dataRef"), ("torn_down", "afterRef"))]
    flow = _flow(
        "Autark design on a lot", scene,
        _autark(STEP, 640, 0, {"compute": [seen, change, *alone, *without]}),
        _autark(BOTH, 640, 700, {"compute": passes(), "map": {"layerRefs": [
            {"dataRef": "city_with_design"}, {"dataRef": "buildings_change", "getFnv": "compute.change_looks", "getFnvType": "quantitative"}]}},
            width=900, height=620),
        _autark(KEPT, 1700, 0, {
            "compute": passes(writeBack=True),
            "data": [{"type": "sql", "after": "compute", "outputTableName": "taken",
                      "query": "SELECT properties->>'building_id' AS building_id FROM buildings_change ORDER BY 1"}],
        }),
        fed_by={BOTH: SCENE, KEPT: SCENE},
    )
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_design_on_a_lot")
    handed, taken = {}, None
    for node_id in (STEP, BOTH, KEPT):
        _play(page, node_id)
        layers = _stored(page, current_server, token, project_id, node_id)
        taken = layers.pop("taken", None)
        handed[node_id] = {name: [f["properties"] for f in layer["data"]["features"]] for name, layer in layers.items()}

    # One comparison is two render passes, row by row, class by class.
    step = handed[STEP]
    for side in ("before", "after"):
        for alone_row, row in zip(step[side], step["seen"], strict=True):
            classes = alone_row["compute"]["render"]["classes"]
            assert {name: row[f"{side}_{name}"] for name in ("buildings", "ground", "sky")} == {
                name: classes.get(name, 0) for name in ("buildings", "ground", "sky")}, (row["view_id"], side, row, classes)
    # The eye that looks away sees no change, and the street loses sky to the design.
    results = {row["view_id"]: row["result_buildings"] for row in step["seen"]}
    assert results["south"] == "gain" and results["away"] == "same", results

    # Each building of either city: those the rows give, whole, and the design on the lot that was empty.
    stands = {row["building_id"]: row["stands"] for row in step["buildings_change"]}
    assert stands == {"way/1050341484": "both", "way/278033596": "both", "relation/3": "both", "drawn/1": "after"}, stands
    held = {row["building_id"]: row["parts"] for row in step["buildings_change"]}
    held = {name: json.loads(parts) if isinstance(parts, str) else parts for name, parts in held.items()}
    heights = {name: [(part.get("min_height", 0), part["height"]) for part in parts] for name, parts in held.items()}
    assert heights == {"way/1050341484": [(0, 30)], "way/278033596": [(0, 6)], "relation/3": [(0, 12), (12, 40)], "drawn/1": [(0, 40), (40, 65)]}, heights
    # A table with no rows is a city with none of its buildings.
    assert {row["building_id"]: row["stands"] for row in step["built"]} == dict.fromkeys(stands, "after")
    assert {row["building_id"]: row["stands"] for row in step["torn_down"]} == dict.fromkeys(["way/1050341484", "way/278033596", "relation/3"], "before")

    # The same in a node that draws and in a step on a database, which are given longitude and latitude.
    problems = []
    for node_id in (BOTH, KEPT):
        for table, key in (("seen", "view_id"), ("buildings_change", "building_id")):
            rows = {row[key]: row for row in handed[node_id][table]}
            wanted = {row[key]: row for row in step[table]}
            if list(rows) != list(wanted):
                problems.append(f"{node_id} {table} holds {list(rows)}, not {list(wanted)}")
                continue
            for name, row in wanted.items():
                for column, value in row.items():
                    if not column.startswith(("before_", "after_", "result_", "stands")):
                        continue
                    got = rows[name][column]
                    if got != value if isinstance(value, str) else abs(got - value) > 0.005:
                        problems.append(f"{node_id} {table} {name} {column}: {got}, and {value} in a compute step")
    assert not problems, "\n".join(problems)
    # A source after compute reads what the pass kept in the database.
    assert taken is not None and all(name in json.dumps(taken["data"]) for name in stands), taken

    # The map draws the design on the lot that was empty, and opens on the city, not on the ground around it.
    frame_nodes(page, [BOTH])
    assert_autark_map_drawn(page, BOTH, timeout=60000, attach_as="a design on an empty lot")
    drawing = page.evaluate("(id) => window.__curio_mapDrawing(id)", BOTH)
    tops = {layer["id"]: sorted(round(top) for top in layer["tops"]) for layer in drawing["layers"]}
    assert tops == {"city_with_design": [6, 12, 30, 40, 40, 65], "buildings_change": [6, 30, 40, 65]}, tops
    # The 65 m design lifts the camera over a city 100 m deep, whose lower roofs then span three quarters of the canvas.
    # Over the ground, 1,200 m wide, or the line around it, they would span a tenth.
    assert (problem := autark_map_framing(page, BOTH, min_span=0.7)) is None, problem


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


#: The view of the one map a node drew (adapters/node/autkMapView's mapViews), what the map lights of each table, and
#: where its canvas is on the page.
_VIEW_JS = "(id) => { const views = window.__curio_mapViews(id); return views && views.length === 1 ? views[0] : null; }"
_STATE_JS = "(id) => window.__curio_mapState(id)"
#: The titles of a plot's axes and the numbers beside them, or the titles and cells of a table, in the pane of *id*.
_AXES_JS = """(id) => {
    const pane = document.getElementById(id);
    const texts = (selector) => [...(pane?.querySelectorAll(selector) ?? [])].map((text) => text.textContent.trim()).filter(Boolean);
    return { titles: texts('.axis-label'), ticks: texts('.tick text'), columns: texts('th'), cells: texts('td') };
}"""


def _wait_for(read, holds, what: str, *, timeout_s: float = 30.0):
    """*read()*, asked until *holds* is true of it; fails saying *what* when it never is."""
    deadline, got = time.monotonic() + timeout_s, None
    while time.monotonic() < deadline:
        got = read()
        if got is not None and holds(got):
            return got
        time.sleep(0.25)
    raise AssertionError(f"{what}: {got}")


def _eye(view: dict) -> list[float]:
    """Where the eye of *view* is in the map's system: a map draws from an origin of its own."""
    return [value + (view["origin"][axis] if axis < 2 else 0) for axis, value in enumerate(view["eye"])]


def test_windows_stand_on_their_walls_and_a_map_stands_again_at_its_place_and_at_another(app_frontend, current_server, page):
    # A house of 30 by 12 m, 10 m high, beside a tower. The house's windows are in rows of 3.5 m: three rows of 14. One eye
    # looks at its south wall, 30 m away; the other looks down on its roof. A second city has an annex behind the house.
    scene = """house, tower = building("house", 0, 0, 30, 12, 10.0), building("tower", 60, 0, 80, 20, 25.0)
return {
    "city": table([house, tower], "buildings"),
    "bigger": table([house, tower, building("annex", -40, 20, -10, 40, 60.0)], "buildings"),
    "house": table([house], "buildings"),
    "eyes": table([eye("front", 15, -30, 5, 0, 0), eye("aloft", 15, -25, 40, 0, -45)]),
}
"""
    step = {"compute": [
        {"type": "windows", "dataRef": "house", "rowHeight": 3.5, "indexColumnName": "window", "columns": ["building_id"], "outputTableName": "facades"},
        {"type": "impact", "outputTableName": "change",
         "layers": [{"id": "city", "dataRef": "city", "afterRef": "bigger", "type": "buildings", "classProperty": "building_id"}],
         "viewpoints": {"dataRef": "eyes", "direction": LOOK}, "camera": {"fov": 60, "clip": {"near": 1, "far": 500}}, "tileSize": 128,
         "aggregation": {**SKY, "by": "class"}},
    ]}

    def standing(picked: str) -> dict:
        return {"map": {
            "camera": {"standAt": {"dataRef": "eyes", "key": "view_id", "picked": [picked], "direction": LOOK, "fov": 60}},
            "layerRefs": [{"dataRef": "city"}, {
                "dataRef": "facades", "layerType": "windows", "replaces": "building_id", "isPick": True,
                "getFnv": "floorIndex", "getFnvType": "quantitative", "colorMapInterpolator": "interpolateViridis"}],
        }}

    plots = "vi-plots"
    flow = _flow("Autark windows and places", scene, _autark(STEP, 640, 0, step), _autark(MAP, 1280, 0, standing("front"), width=900, height=620),
                 _autark(plots, 1280, 760, {"plot": [
                     {"id": "after", "mark": "parallel-coordinates", "dataRef": "change", "axis": [{"startsWith": "after_", "domain": [0, 1], "except": ["sky"]}]},
                     {"id": "changes", "mark": "table", "dataRef": "change", "axis": ["view_id", {"startsWith": "change_", "except": ["sky"]}]},
                 ]}, width=900, height=620),
                 fed_by={plots: STEP})
    token, project_id = _open(page, app_frontend, current_server, flow, "autark_windows_and_places")
    _play(page, MAP)
    picture = _picture(page, MAP)
    width, height = picture.size
    windows = [f["properties"] for f in _stored(page, current_server, token, project_id, STEP)["facades"]["data"]["features"]]
    dismiss_toasts(page)
    windows = [{**row, **{key: json.loads(row[key]) if isinstance(row[key], str) else row[key] for key in ("center", "normal")}} for row in windows]
    assert [row["window"] for row in windows] == list(range(42)) and {row["building_id"] for row in windows} == {"house"}, windows[:2]

    # Every window is drawn on the map that loads the buildings first, with a roof over them, and the house is hidden.
    drawn = _wait_for(lambda: page.evaluate(_STATE_JS, MAP), lambda state: "facades" in state, "the map never drew the windows")["facades"]
    assert (drawn["pick"], drawn["rows"]) == (True, 42) and drawn["drawn"] > 42, drawn
    layers = {layer["id"]: layer for layer in page.evaluate("(id) => window.__curio_mapDrawing(id)", MAP)["layers"]}
    assert layers["city"]["skipped"] == [0], layers["city"]

    def at(place: list[float], eye_at: tuple, pitch: float) -> tuple[float, float]:
        """Where *place* is on the canvas, in fractions of it, from the eye *eye_at* that looks north, *pitch* degrees up."""
        import math

        east, ahead, up = place[0] - eye_at[0], place[1] - eye_at[1], place[2] - eye_at[2]
        turn = math.radians(pitch)
        far, high = ahead * math.cos(turn) + up * math.sin(turn), up * math.cos(turn) - ahead * math.sin(turn)
        half = math.tan(math.radians(30))
        return 0.5 + east / far / half * height / width / 2, 0.5 - high / far / half / 2

    x0, y0 = 583330, 4507340
    front, aloft = (x0 + 15, y0 - 30, 5), (x0 + 15, y0 - 25, 40)
    south = [row for row in windows if row["normal"][1] < -0.9]
    assert len(south) == 15, f"the south wall has {len(south)} windows"
    colors: dict = {}
    for row in south:
        fx, fy = at(row["center"], front, 0)
        colors.setdefault(row["floorIndex"], set()).add(picture.getpixel((int(fx * width), int(fy * height))))
    assert all(len(found) == 1 for found in colors.values()) and len(set.union(*colors.values())) == 3, (
        f"the windows of each floor are not in one color of their own at their middles: {colors}")

    def pick(fx: float, fy: float, what: str) -> None:
        """A double-click on the map's canvas, which picks *what* on the layer that takes the picks."""
        box = page.locator(f"#autk-grammar-map-{MAP}").bounding_box()
        page.mouse.dblclick(*assert_in_view(page, box["x"] + fx * box["width"], box["y"] + fy * box["height"], what))

    def lit() -> list[int]:
        """The windows the map lights."""
        return sorted(row["window"] for row in page.evaluate(_STATE_JS, MAP)["facades"]["lit"])

    # A pick lights the window under it, and no other.
    middle = next(row for row in south if row["floorIndex"] == 1 and abs(row["center"][0] - x0 - 15) < 1)
    pick(*at(middle["center"], front, 0), f"window {middle['window']}")
    _wait_for(lit, lambda windows: windows == [middle["window"]], f"a pick on window {middle['window']} did not light it alone")

    # R stands at the place again, wherever the map was moved.
    opened = page.evaluate(_VIEW_JS, MAP)
    assert max(abs(a - b) for a, b in zip(_eye(opened), front)) < 0.05 and opened["crs"] == "EPSG:32618", opened
    canvas = page.locator(f"#autk-grammar-map-{MAP}")
    box = canvas.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, 600)
    _wait_for(lambda: page.evaluate(_VIEW_JS, MAP), lambda view: view["eye"] != opened["eye"], "a wheel did not move the map")
    canvas.press("r")
    again = _wait_for(lambda: page.evaluate(_VIEW_JS, MAP), lambda view: max(abs(a - b) for a, b in zip(view["eye"], opened["eye"])) < 1e-3,
                      "the R key did not stand at the place again")
    assert again["fovy"] == opened["fovy"], (again, opened)

    # Another row is another place: from above, a pick on a window lights it too, and one on the roof, which is no
    # window's, clears the picks.
    _open_tab(page, MAP, "grammar")
    set_node_code(page, MAP, json.dumps(standing("aloft"), indent=2))
    _play(page, MAP)
    _open_tab(page, MAP, "output")
    frame_nodes(page, [MAP])
    _wait_for(lambda: page.evaluate(_VIEW_JS, MAP), lambda view: max(abs(a - b) for a, b in zip(_eye(view), aloft)) < 0.05,
              f"the map does not stand at {aloft}")
    dismiss_toasts(page)
    top = next(row for row in south if row["floorIndex"] == 2 and abs(row["center"][0] - x0 - 15) < 1)
    before = lit()
    pick(*at(top["center"], aloft, -45), f"window {top['window']}")
    _wait_for(lit, lambda windows: windows == sorted([*before, top["window"]]), f"from above, a pick on window {top['window']} did not light it")
    pick(*at([x0 + 15, y0 + 6, 10], aloft, -45), "the roof")
    _wait_for(lit, lambda windows: windows == [], "a pick on the roof did not clear the picks")

    # Both plots open the group of columns the impact pass wrote, one axis a building, and leave out the sky.
    _play(page, plots)
    shares = _wait_for(lambda: page.evaluate(_AXES_JS, f"autk-grammar-plot-{plots}"), lambda axes: axes["titles"], "no parallel coordinates were drawn")
    assert sorted(shares["titles"]) == ["annex", "house", "tower"], shares
    assert sum(float(text) == 1 for text in shares["ticks"]) == 3 and sum(float(text) == 0 for text in shares["ticks"]) == 3, shares
    table = _wait_for(lambda: page.evaluate(_AXES_JS, f"autk-grammar-plot-{plots}-1"), lambda axes: axes["columns"], "no table was drawn")
    assert table["columns"][0] == "view_id" and sorted(table["columns"][1:]) == ["annex", "house", "tower"], table
    assert {"front", "aloft"} <= set(table["cells"]), table
