"""The Map Editor node's edit log as a run applies it (``curio_edit_features``),
on the cases the browser applies too: ``editFeaturesApply.cases.json``, which
Jest runs through the one module the browser applies the log with, which the
map the node feeds draws before Commit edits (``tests/utils/mapEditsApply.test.ts``).
The layer each case expects is the one a run hands on, so this pins it.

What a run hands on of an input of several layers, rasters and values, on the
cases of ``mapEditsHandOn.cases.json``, which Jest runs through what the map
the node feeds draws of one (``tests/utils/mapEditsHandOn.test.ts``), and
which of it a map reads by its input's name.

And a feature drawn on the map over tables: the new layer it lands in is in
the coordinates the map drew the tables in. A shape redrawn on a layer in
metres, beside one in degrees, is read in its own layer's CRS, which its edit
names. A shape stored in another system than its layer's goes to its place
there, on the cases of ``placedEdits.cases.json``, which Jest runs through what
the map draws (``tests/utils/placedEdits.test.ts``).

Every test imports the step itself, so a checkout without it fails test by
test rather than at collection.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from .conftest import _raster

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/editFeaturesApply.cases.json"
HAND_ON_CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/mapEditsHandOn.cases.json"
PLACED_CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/placedEdits.cases.json"


def _cases():
    """The cases file's cases, each with its input layer; read at collection,
    so a checkout without it fails this test rather than the whole module."""
    try:
        shared = json.loads(CASES.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [{"name": "editFeaturesApply.cases.json is missing", "input": None}]
    return [{**case, "input": shared["layers"][case["layer"]]} for case in shared["cases"]]


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["name"])
def test_a_run_hands_on_the_layer_the_case_expects(case):
    from utk_curio.sandbox.util.feature_edits import edit_features

    assert case["input"] is not None, case["name"]
    layer = copy.deepcopy(case["input"])
    out = edit_features({"dataType": "geodataframe", "data": layer}, copy.deepcopy(case["edits"]), key=case["key"])
    assert out["data"] == case["expected"]
    # The input is never changed.
    assert layer == case["input"]


def _hand_on_cases():
    """The cases of an input of several layers, rasters and values."""
    try:
        return json.loads(HAND_ON_CASES.read_text(encoding="utf-8"))["cases"]
    except FileNotFoundError:
        return [{"name": "mapEditsHandOn.cases.json is missing", "inputs": None}]


def _thing(folder, one):
    """What the case file calls *one* thing an input holds, as a Python node
    returns it; a number is itself."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import LineString

    if one == "raster":
        return _raster(folder, f"raster-{len(list(folder.glob('*.tif')))}.tif", 2)
    if one == "rows":
        return pd.DataFrame({"id": [1, 2]})
    if not isinstance(one, str):
        return one
    table = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[LineString([(0, y), (1, y)]) for y in (1, 2)], crs=4326)
    if one == "table in east":
        table.__dict__["metadata"] = {"workspace": "east"}
    return table


def _returned(folder, given):
    """An input of the case file, as a Python node returns it."""
    if not isinstance(given, dict):
        return _thing(folder, given)
    [(form, items)] = given.items()
    if form == "dict":
        return {key: _thing(folder, one) for key, one in items.items()}
    return {"tuple": tuple, "list": list}[form](_thing(folder, one) for one in items)


def _in_the_files_words(answer):
    """What the page is answered for an output (``/get``), as the case file
    calls it."""
    kind, data = answer["dataType"], answer["data"]
    if kind == "dict":
        return {"dict": {key: _in_the_files_words(one) for key, one in data.items()}}
    if kind in ("outputs", "list"):
        return {"tuple" if kind == "outputs" else "list": [_in_the_files_words(one) for one in data]}
    if kind == "geodataframe":
        return "table in east" if (data.get("metadata") or {}).get("workspace") == "east" else "table"
    return {"dataframe": "rows", "raster": "raster"}.get(kind, data)


def _handed_on(out):
    """What *out*, an output of the node, hands on, in the case file's words."""
    import geopandas as gpd
    from utk_curio.sandbox.util.rasters import is_dataset

    def words(one, name=None):
        ids, names, noted = None, {}, {}
        if is_dataset(one):
            kind = "raster"
        elif isinstance(one, gpd.GeoDataFrame):
            kind, ids, names, noted = "table", one["id"].tolist(), getattr(one, "metadata", None) or {}, vars(one)
        elif isinstance(one, dict):  # a layer as an Autark node hands one on
            kind, name, names = "rows" if one.get("dataType") == "dataframe" else "table", one.get("layerName") or one.get("name"), one
            if kind == "table":
                features = one.get("geojson") or one["data"]
                ids, noted = [feature["properties"]["id"] for feature in features["features"]], features.get("metadata") or {}
        else:
            return None
        said = {"name": name, "workspace": names.get("workspace"), "kind": kind, "ids": ids,
                "made": (noted.get("curioMapEditor") or {}).get("made")}
        return {key: value for key, value in said.items() if value}

    if isinstance(out, dict) and out.get("dataType") == "outputs":
        out = out["data"]
    return [words(one, name) for name, one in out.items()] if isinstance(out, dict) else [words(one) for one in out]


def _stored(value):
    """*value* as a node reads it from the store."""
    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.rasters import close_datasets

    art_id = parsers.save_to_duckdb(value)
    close_datasets(value)
    return parsers.load_from_duckdb(art_id)


@pytest.mark.parametrize("case", _hand_on_cases(), ids=lambda c: c["name"])
def test_a_run_hands_on_the_layers_the_case_expects_in_their_places(case, workspace):
    """Each input as the run reads it from the store, and what the node hands
    on as a node below reads it there."""
    from utk_curio.sandbox.util import envelopes, parsers
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.rasters import close_datasets

    assert case["inputs"] is not None, case["name"]
    inputs = [_stored(_returned(workspace, given)) for given in case["inputs"]]
    # The page, whose side Jest checks, is answered each input as the file calls it.
    assert [_in_the_files_words(json.loads(envelopes.envelope_json(parsers.parseOutput(value)))) for value in inputs] == case["inputs"]

    several = len(inputs) > 1
    out = _stored(edit_features(
        inputs if several else inputs[0], case["edits"], key="id", new_layers=case.get("newLayers"), by_input=several))
    try:
        assert _handed_on(out) == case["handsOn"]
    finally:
        close_datasets(out)


def test_what_input_1_is_on_a_map_whose_second_input_the_node_feeds(workspace):
    """As an agent reads that map (``map.network``), with the edits the node's
    code holds before Commit edits, then with what its run handed on."""
    from utk_curio.sandbox.reads.networks import MapLayers
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.rasters import close_datasets

    def input_1(value, options):
        layer = MapLayers(value, options).table_of({"table": "input_1"})[1]
        if layer is None:
            return None
        return "raster" if layer.fc is None and layer.frame is None else layer.table()["id"].tolist()

    expected, found = {}, {}
    for case in _hand_on_cases():
        if "input_1" not in case:
            continue
        value = _stored(_returned(workspace, *case["inputs"]))
        settings = {"key": "id", "edits": case["edits"], "newLayers": case["newLayers"]}
        before = {"slots": [0], "oneTable": [False], "editor": {"settings": settings, "circles": 1}, "several": True, "place": 1}
        out = _stored(edit_features(value, case["edits"], key="id", new_layers=case["newLayers"]))
        after = {"slots": [0, 1], "dataType": "outputs", "oneTable": [False, False]}
        expected[case["name"]] = [case["input_1"]] * 2
        found[case["name"]] = [input_1(value, before), input_1([None, out], after)]
        close_datasets(value)
        close_datasets(out)
    assert found and found == expected


#: A layer the node makes, and a point drawn into it on the map, in the
#: map's longitude-latitude coordinates (``crs``, as the node writes it).
NEW_LAYERS = [{"name": "cooling_centers", "geometry": "Point", "properties": [{"name": "name", "type": "text"}]}]
DRAWN = {"type": "Point", "coordinates": [-87.631, 41.881]}
ADD = {"op": "add", "layer": "cooling_centers", "id": "c1", "geometry": DRAWN, "values": {"name": "Library"}}


def _names_wgs84(crs) -> bool:
    """Whether a GeoJSON ``crs`` names EPSG:4326, in any of its spellings."""
    text = json.dumps(crs)
    return "4326" in text or "CRS84" in text


@pytest.mark.parametrize("by_input", [False, True], ids=["one table", "a table per circle"])
def test_a_feature_drawn_over_table_inputs_keeps_the_maps_crs(by_input):
    """Tables in EPSG:4326, as a Python node hands them on: the node's map
    draws them in longitude and latitude, and a point drawn into a new layer
    is in them too. The new layer says so, as the tables' layers do, so the
    map it feeds draws the point where it was drawn."""
    import geopandas as gpd
    from shapely.geometry import Point, box
    from utk_curio.sandbox.util.feature_edits import edit_features

    roads = gpd.GeoDataFrame({"osm_id": [7, 8]}, geometry=[Point(-87.632, 41.880), Point(-87.630, 41.880)], crs=4326)
    buildings = gpd.GeoDataFrame({"building_id": [1]}, geometry=[box(-87.634, 41.879, -87.633, 41.880)], crs=4326)
    value = [roads, buildings] if by_input else roads
    out = edit_features(value, [ADD], new_layers=NEW_LAYERS, crs="EPSG:4326", by_input=by_input)

    made = out["data"][-1]
    assert (made["layerName"], made["layerType"]) == ("cooling_centers", "points")
    assert made["data"]["features"] == [{"type": "Feature", "geometry": DRAWN, "properties": {"name": "Library", "id": "c1"}}]
    # The tables' layers name their CRS; the new layer names the same one.
    assert all(_names_wgs84(item["data"].get("crs")) for item in out["data"][:-1])
    assert _names_wgs84(made["data"].get("crs")), made["data"].get("crs")


#: A road redrawn on the map, in its own layer's Web Mercator metres.
REDRAWN = {"type": "LineString", "coordinates": [[-9755300.0, 5143300.0], [-9755200.0, 5143350.0]]}


def _flat(coordinates):
    return [value for point in coordinates for value in point]


def test_a_road_redrawn_in_metres_beside_a_layer_in_degrees_keeps_its_coordinates():
    """The node's first drawn shape was on trees in degrees, so the node names
    EPSG:4326, and a road in metres is redrawn after it. Each drawn edit names
    the CRS of its own layer, so the road is read in metres, as it was drawn,
    and not as degrees, which handed it on at infinity."""
    import geopandas as gpd
    from shapely.geometry import LineString, Point
    from utk_curio.sandbox.util.feature_edits import edit_features

    trees = gpd.GeoDataFrame({"osm_id": [1]}, geometry=[Point(-87.631, 41.881)], crs=4326)
    roads = gpd.GeoDataFrame(
        {"osm_id": [7, 8]},
        geometry=[
            LineString([(-9755400.0, 5143200.0), (-9755300.0, 5143200.0)]),
            LineString([(-9755300.0, 5143250.0), (-9755200.0, 5143250.0)]),
        ],
        crs=3857,
    )
    redraw = {"op": "geometry", "layer": "input_1", "ids": [8], "geometry": REDRAWN, "crs": "EPSG:3857"}
    out = edit_features(
        [trees, roads], [redraw], key="osm_id", layer="input_0", keys={"input_1": "osm_id"},
        crs="EPSG:4326", by_input=True,
    )

    features = out["data"][1]["data"]["features"]
    road = next(f for f in features if f["properties"]["osm_id"] == 8)
    assert _flat(road["geometry"]["coordinates"]) == pytest.approx(_flat(REDRAWN["coordinates"]))
    # The other road, and the trees in degrees, are as they came.
    other = next(f for f in features if f["properties"]["osm_id"] == 7)
    assert _flat(other["geometry"]["coordinates"]) == pytest.approx([-9755400.0, 5143200.0, -9755300.0, 5143200.0])
    assert out["data"][0]["data"]["features"][0]["geometry"]["coordinates"] == pytest.approx([-87.631, 41.881])


def _placed_cases():
    """The cases of a shape stored in another system than its layer's."""
    try:
        return json.loads(PLACED_CASES.read_text(encoding="utf-8"))["cases"]
    except FileNotFoundError:
        return [{"name": "placedEdits.cases.json is missing"}]


def _numbers(coordinates):
    return [value for part in coordinates for value in _numbers(part)] if isinstance(coordinates, list) else [coordinates]


@pytest.mark.parametrize("case", _placed_cases(), ids=lambda c: c["name"])
def test_a_shape_stored_in_another_system_goes_to_its_place_in_its_layers(case):
    from utk_curio.sandbox.util.feature_edits import edit_features

    layer = copy.deepcopy(case["layer"])
    out = edit_features({"dataType": "geodataframe", "data": layer}, copy.deepcopy(case["edits"]), key="id",
                        new_layers=case.get("newLayers"), crs=case.get("crs"))

    last = (out["data"] if out["dataType"] == "outputs" else [out])[-1]["data"]["features"][-1]["geometry"]
    assert last["type"] == case["expected"]["type"]
    assert _numbers(last["coordinates"]) == pytest.approx(_numbers(case["expected"]["coordinates"]), abs=case["within"])
    assert layer == case["layer"]


def test_a_shape_with_no_place_in_its_layers_system_stops_the_run_in_words():
    from utk_curio.sandbox.util.feature_edits import edit_features

    in_meters = {"op": "add", "id": 2, "values": {}, "crs": "EPSG:4326", "geometry": {"type": "Point", "coordinates": [332219, 7395163]}}
    with pytest.raises(ValueError) as said:
        edit_features({"dataType": "geodataframe", "data": _placed_cases()[3]["layer"]}, [in_meters], key="id")
    assert str(said.value) == (
        "Map Editor: a shape drawn in EPSG:4326 has no place in EPSG:32723, its layer's coordinate system. "
        "Check its coordinates, and the crs that its edit or the call names.")
