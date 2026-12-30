"""The Map Editor node's step (#662; its type is still
``curio.builtin/edit-features``), ``curio_edit_features``.

The node keeps a log of edits made on features picked on the map it feeds or
by a condition, and its code hands the log to this step with the node's
input, the column that identifies a feature and the layer to edit. The step
applies the edits by that column, never by a feature's place, reports ids no
feature has, and hands on a new value: an Autark node's layers as the envelope
``persistLayersToBackend`` stores, with every feature, property and layer it
did not edit as it came, or a table as a table.

Every test imports the module itself, so a checkout without it fails test by
test rather than at collection.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import textwrap
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

import geopandas as gpd
import pandas as pd
import pytest
from packaging.version import Version
from shapely.geometry import LineString, Point, box, mapping, shape

from .conftest import _raster

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/editFeaturesCode.cases.json"
#: The expressions and edit logs this step shares with the node's table in the
#: browser (``utils/editFeatures/editExpr.ts`` and ``applyEdits.ts``, in Jest).
EXPR_CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/editExpr.cases.json"
#: The edits the node's tools for a network of lines write
#: (``utils/editFeatures/networkTools.ts``, in Jest).
NETWORK_CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/networkTools.cases.json"
CRS = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::3395"}}


def _edit(value, edits, **kwargs):
    from utk_curio.sandbox.util.feature_edits import edit_features

    return edit_features(value, edits, **kwargs)


def _part(building_id, height, x, **extra):
    """One part of an Autark building: its own footprint, its building's id."""
    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]]},
        "properties": {"building_id": building_id, "height": height, **extra},
    }


def _buildings():
    """Building 1 in two parts, building 2 in one, building 3 in one; a part
    with no height keeps the key absent, as Autark writes it."""
    features = [_part(1, 10.0, 0), _part(1, 12.0, 1), _part(2, 30.0, 2, name="Tower"), _part(3, 5.0, 3)]
    del features[3]["properties"]["height"]
    return {"type": "FeatureCollection", "features": features, "crs": CRS}


def _roads():
    return {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 2], [4, 2]]}, "properties": {"highway": "primary"}}],
        "crs": CRS,
    }


def _records():
    """What an Autark data node's data section hands on: one record per layer."""
    return [
        {"name": "table_osm_roads", "type": "roads", "geojson": _roads()},
        {"name": "table_osm_buildings", "type": "buildings", "geojson": _buildings()},
    ]


def _wrapper():
    """What an Autark compute node hands on (``persistLayersToBackend``)."""
    return {
        "dataType": "outputs",
        "data": [
            {"dataType": "geodataframe", "data": _roads(), "layerName": "table_osm_roads", "layerType": "roads"},
            {"dataType": "geodataframe", "data": _buildings(), "layerName": "table_osm_buildings", "layerType": "buildings"},
        ],
    }


def _ids(fc):
    return [feature["properties"]["building_id"] for feature in fc["features"]]


REMOVE_1 = [{"op": "remove", "ids": [1]}]
BUILDINGS = {"key": "building_id", "layer": "table_osm_buildings"}


class TestApplyById:
    def test_a_building_is_removed_with_every_part_and_the_rest_is_handed_on_as_it_came(self):
        records = _records()
        out = _edit(records, REMOVE_1, **BUILDINGS)
        assert out["dataType"] == "outputs"
        roads, buildings = out["data"]
        assert (roads["layerName"], roads["layerType"]) == ("table_osm_roads", "roads")
        assert (buildings["layerName"], buildings["layerType"]) == ("table_osm_buildings", "buildings")
        assert _ids(buildings["data"]) == [2, 3]
        # Untouched: the other layer, the kept features, their properties and
        # the absent key, and the coordinate system Autark names.
        assert roads["data"] is records[0]["geojson"]
        kept = records[1]["geojson"]["features"]
        assert buildings["data"]["features"] == [kept[2], kept[3]]
        assert buildings["data"]["features"][0] is kept[2]
        assert "height" not in buildings["data"]["features"][1]["properties"]
        assert buildings["data"]["crs"] == CRS
        # The input is never changed.
        assert _ids(records[1]["geojson"]) == [1, 1, 2, 3]

    def test_an_autark_nodes_envelope_comes_back_as_the_same_envelope(self):
        wrapper = _wrapper()
        out = _edit(wrapper, REMOVE_1, **BUILDINGS)
        assert [item["layerName"] for item in out["data"]] == ["table_osm_roads", "table_osm_buildings"]
        assert out["data"][0] is wrapper["data"][0]
        assert _ids(out["data"][1]["data"]) == [2, 3]
        one = _edit(wrapper["data"][1], [{"op": "remove", "ids": [2]}], key="building_id")
        assert one["dataType"] == "geodataframe" and one["layerName"] == "table_osm_buildings"
        assert _ids(one["data"]) == [1, 1, 3]

    def test_ids_match_by_value_whatever_their_number_type(self):
        out = _edit(_records(), [{"op": "remove", "ids": [1.0, 3]}], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [2]

    def test_a_feature_is_never_matched_by_its_place(self):
        # Ids 0 and 1 are places too; only the feature whose building_id is 1 goes.
        out = _edit(_records(), [{"op": "remove", "ids": [0]}], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [1, 1, 2, 3]

    def test_no_edits_hand_the_input_on_as_it_came(self, capsys):
        records = _records()
        assert _edit(records, []) is records
        assert "no edits yet" in capsys.readouterr().out


class TestUnknownIds:
    def test_an_id_no_feature_has_is_reported_and_the_run_goes_on(self, capsys):
        out = _edit(_records(), [{"op": "remove", "ids": [1, 999, "w7"]}], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [2, 3]
        printed = capsys.readouterr().out
        assert "layer table_osm_buildings has no feature with building_id 999, w7; the remove skips them." in printed
        assert "features matched on building_id: 2 removed." in printed

    def test_a_table_reports_them_too(self, capsys):
        frame = gpd.GeoDataFrame({"osm_id": [10, 11]}, geometry=[Point(0, 0), Point(1, 1)], crs=3395)
        out = _edit(frame, [{"op": "set", "ids": [12], "column": "h", "value": 1}], key="osm_id")
        assert "the input has no feature with osm_id 12; the set skips it." in capsys.readouterr().out
        assert out["osm_id"].tolist() == [10, 11]

    def test_the_report_of_ids_no_feature_has_is_the_line_agents_are_held_to(self, capsys):
        """``UNKNOWN_IDS_LINE``, which Solve reads a run's made-up ids by,
        matches each line the step prints for ids no feature has, and no other
        line: an add of a feature the layer has already is not one."""
        from utk_curio.sandbox.util.feature_edits import UNKNOWN_IDS_LINE

        point = {"type": "Point", "coordinates": [0, 0]}
        _edit(_records(), [
            {"op": "remove", "ids": [1, 999, "w7"]},
            {"op": "set", "ids": [998], "column": "height", "value": 3},
            {"op": "add", "id": 2, "geometry": point},
        ], **BUILDINGS)
        printed = [line for line in capsys.readouterr().out.split("\n") if line]
        reported = [line for line in printed if UNKNOWN_IDS_LINE.fullmatch(line)]
        assert reported == [
            "Map Editor: layer table_osm_buildings has no feature with building_id 999, w7; the remove skips them.",
            "Map Editor: layer table_osm_buildings has no feature with building_id 998; the set skips it.",
        ], printed
        assert any("already has a feature with building_id 2" in line for line in printed), printed


#: An outline that crosses itself, a bow tie, where building 2 stands, and one
#: where no building stands yet.
BOW_TIE = {"type": "Polygon", "coordinates": [[[2, 0], [3, 1], [3, 0], [2, 1], [2, 0]]]}
BOW_TIE_9 = {"type": "Polygon", "coordinates": [[[9, 0], [10, 1], [10, 0], [9, 1], [9, 0]]]}


class TestRefusedAreas:
    """An add or a redraw whose area autk-db would refuse, and with it the whole
    layer, is skipped and reported, and the run goes on (#1121), as the node's
    map tools refuse such a gesture."""

    def test_a_redraw_whose_outline_would_cross_itself_is_skipped_and_the_building_keeps_its_shape(self, capsys):
        records = _records()
        out = _edit(records, [
            {"op": "geometry", "ids": [2], "geometry": BOW_TIE},
            {"op": "set", "ids": [2], "column": "height", "value": 31},
        ], **BUILDINGS)
        tower = next(f for f in out["data"][1]["data"]["features"] if f["properties"]["building_id"] == 2)
        assert tower["geometry"] == records[1]["geojson"]["features"][2]["geometry"]
        assert tower["properties"]["height"] == 31
        printed = capsys.readouterr().out
        assert (
            "Map Editor: layer table_osm_buildings: the geometry would make the outline of building_id 2 cross itself, "
            "an area the map cannot draw; the geometry skips it."
        ) in printed
        assert "features matched on building_id: 1 changed." in printed

    def test_an_add_whose_outline_would_cross_itself_is_not_added(self, capsys):
        out = _edit(_records(), [{"op": "add", "id": 9, "geometry": BOW_TIE_9}], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [1, 1, 2, 3]
        assert (
            "the add would make the outline of building_id 9 cross itself, an area the map cannot draw; the add skips it."
        ) in capsys.readouterr().out

    @pytest.mark.parametrize("shape, would", [
        ({"type": "Polygon", "coordinates": [[[3, 0], [4, 0], [5, 0], [3, 0]]]}, "leave the outline of building_id 3 with no area"),
        (
            {"type": "Polygon", "coordinates": [[[3, 0], [5, 0], [5, 2], [3, 2], [3, 0]], [[6, 0], [7, 0], [7, 1], [6, 1], [6, 0]]]},
            "make a hole of building_id 3 cross or leave its outline",
        ),
        (
            {"type": "MultiPolygon", "coordinates": [[[[3, 0], [5, 0], [5, 2], [3, 2], [3, 0]]], [[[4, 1], [6, 1], [6, 3], [4, 3], [4, 1]]]]},
            "make two parts of building_id 3 overlap",
        ),
    ], ids=["no area", "a hole out of its outline", "parts that overlap"])
    def test_the_line_says_what_the_area_would_do(self, shape, would, capsys):
        records = _records()
        out = _edit(records, [{"op": "geometry", "ids": [3], "geometry": shape}], **BUILDINGS)
        assert out["data"][1]["data"]["features"][3]["geometry"] == records[1]["geojson"]["features"][3]["geometry"]
        assert f"the geometry would {would}, an area the map cannot draw; the geometry skips it." in capsys.readouterr().out

    def test_a_building_whose_outline_crosses_itself_already_still_takes_a_redraw(self, capsys):
        """As the map's tools let a gesture change it, so a run takes the
        redraw of a shape that has the problem already."""
        records = _records()
        records[1]["geojson"]["features"][2]["geometry"] = BOW_TIE
        again = {"type": "Polygon", "coordinates": [[[2, 0], [3, 2], [3, 0], [2, 2], [2, 0]]]}
        out = _edit(records, [{"op": "geometry", "ids": [2], "geometry": again}], **BUILDINGS)
        assert out["data"][1]["data"]["features"][2]["geometry"] == again
        assert "skips" not in capsys.readouterr().out

    def test_the_report_is_the_line_agents_are_held_to(self, capsys):
        """``REFUSED_AREA_LINE``, which Solve reads a run's skipped areas by,
        matches each line the step prints for one, and no other line; nor does
        ``UNKNOWN_IDS_LINE`` match it."""
        from utk_curio.sandbox.util.feature_edits import REFUSED_AREA_LINE, UNKNOWN_IDS_LINE

        _edit(_records(), [
            {"op": "geometry", "ids": [2, 3], "geometry": BOW_TIE},
            {"op": "add", "id": 9, "geometry": BOW_TIE_9},
            {"op": "remove", "ids": [999]},
        ], **BUILDINGS)
        printed = [line for line in capsys.readouterr().out.split("\n") if line]
        assert [line for line in printed if REFUSED_AREA_LINE.fullmatch(line)] == [
            ("Map Editor: layer table_osm_buildings: the geometry would make the outline of building_id 2, 3 cross "
             "itself, an area the map cannot draw; the geometry skips them."),
            ("Map Editor: layer table_osm_buildings: the add would make the outline of building_id 9 cross itself, "
             "an area the map cannot draw; the add skips it."),
        ], printed
        assert [line for line in printed if UNKNOWN_IDS_LINE.fullmatch(line)] == [
            "Map Editor: layer table_osm_buildings has no feature with building_id 999; the remove skips it.",
        ], printed

    def test_a_table_skips_them_too_and_a_ring_too_short_for_a_shape_is_no_error(self, capsys):
        frame = gpd.GeoDataFrame({"osm_id": [10, 11]}, geometry=[box(0, 0, 1, 1), box(2, 0, 3, 1)], crs=3395)
        out = _edit(frame, [
            {"op": "geometry", "ids": [10], "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}},
            {"op": "add", "id": 12, "geometry": {"type": "Polygon", "coordinates": [[[5, 0], [6, 0], [5, 0]]]}},
        ], key="osm_id")
        assert out["osm_id"].tolist() == [10, 11]
        assert out.geometry.iloc[0].equals(box(0, 0, 1, 1))
        printed = capsys.readouterr().out
        assert (
            "Map Editor: the input: the geometry would make the outline of osm_id 10 cross itself, "
            "an area the map cannot draw; the geometry skips it."
        ) in printed
        assert (
            "Map Editor: the input: the add would leave the outline of osm_id 12 with no area, "
            "an area the map cannot draw; the add skips it."
        ) in printed


class TestSetValue:
    def test_a_column_is_set_on_the_matched_features_only(self):
        records = _records()
        out = _edit(records, [{"op": "set", "ids": [1], "column": "height", "value": 0}], **BUILDINGS)
        features = out["data"][1]["data"]["features"]
        assert [f["properties"].get("height") for f in features] == [0, 0, 30.0, None]
        assert features[2] is records[1]["geojson"]["features"][2]
        # The input's own properties are left as they were.
        assert records[1]["geojson"]["features"][0]["properties"]["height"] == 10.0

    def test_a_new_column_and_a_value_of_another_type_are_written(self):
        out = _edit(_records(), [{"op": "set", "ids": [3], "column": "note", "value": "kept"}], **BUILDINGS)
        assert [f["properties"].get("note") for f in out["data"][1]["data"]["features"]] == [None, None, None, "kept"]
        frame = gpd.GeoDataFrame({"osm_id": [10, 11], "h": [1.0, 2.0]}, geometry=[Point(0, 0), Point(1, 1)], crs=3395)
        table = _edit(frame, [
            {"op": "set", "ids": [11], "column": "h", "value": "tall"},
            {"op": "set", "ids": [10], "column": "note", "value": "x"},
        ], key="osm_id")
        assert table["h"].tolist() == [1.0, "tall"]
        assert table["note"].tolist() == ["x", None]
        assert table.crs == frame.crs

    def test_a_removed_feature_takes_no_value(self):
        out = _edit(_records(), [{"op": "remove", "ids": [2]}, {"op": "set", "ids": [2], "column": "height", "value": 1}], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [1, 1, 3]

    def test_the_geometry_of_a_table_cannot_be_set(self):
        frame = gpd.GeoDataFrame({"osm_id": [10]}, geometry=[Point(0, 0)], crs=3395)
        with pytest.raises(ValueError, match=r"geometry is the geometry of the input; a value cannot be set on it"):
            _edit(frame, [{"op": "set", "ids": [10], "column": "geometry", "value": 1}], key="osm_id")


class TestRestore:
    def test_a_removed_and_changed_feature_comes_back_as_the_input_has_it(self, capsys):
        records = _records()
        out = _edit(records, [
            {"op": "set", "ids": [2], "column": "height", "value": 99},
            {"op": "remove", "ids": [1, 2]},
            {"op": "restore", "ids": [2]},
        ], **BUILDINGS)
        features = out["data"][1]["data"]["features"]
        assert _ids(out["data"][1]["data"]) == [2, 3]
        assert features[0] is records[1]["geojson"]["features"][2]
        assert "2 removed, 1 restored" in capsys.readouterr().out

    def test_a_table_restores_its_rows_and_values(self):
        frame = gpd.GeoDataFrame({"osm_id": [10, 11, 12], "h": [1.0, 2.0, 3.0]}, geometry=[Point(0, 0), Point(1, 1), Point(2, 2)], crs=3395)
        out = _edit(frame, [
            {"op": "remove", "ids": [11]},
            {"op": "set", "ids": [12], "column": "h", "value": 0.0},
            {"op": "set", "ids": [12], "column": "note", "value": "x"},
            {"op": "restore", "ids": [11, 12]},
        ], key="osm_id")
        assert out["osm_id"].tolist() == [10, 11, 12]
        assert out["h"].tolist() == [1.0, 2.0, 3.0]
        assert out["note"].isna().all()

    def test_edits_apply_in_their_order(self):
        out = _edit(_records(), [{"op": "restore", "ids": [1]}, {"op": "remove", "ids": [1]}], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [2, 3]


class TestRefusals:
    def test_several_layers_and_none_named_lists_them(self):
        with pytest.raises(ValueError, match=r"carries 2 layers \(table_osm_roads, table_osm_buildings\)\. Pick the one to edit in the node's Layer menu\."):
            _edit(_records(), REMOVE_1, key="building_id")

    def test_a_layer_the_input_does_not_have_names_the_ones_it_has(self):
        with pytest.raises(ValueError, match=r"has no layer table_osm_water\. Its layers are table_osm_roads, table_osm_buildings\."):
            _edit(_records(), REMOVE_1, key="building_id", layer="table_osm_water")

    def test_a_layer_without_the_key_is_refused(self):
        with pytest.raises(ValueError, match=r"layer table_osm_roads has no column building_id"):
            _edit(_records(), REMOVE_1, key="building_id", layer="table_osm_roads")
        frame = gpd.GeoDataFrame({"name": ["a"]}, geometry=[Point(0, 0)])
        with pytest.raises(ValueError, match=r"the input has no column osm_id\. Its columns are name, geometry\."):
            _edit(frame, [{"op": "remove", "ids": ["a"]}], key="osm_id")

    @pytest.mark.parametrize("key", ["__row_index__", "_vgsid_", "interacted"])
    def test_a_rows_place_in_a_view_is_never_the_key(self, key):
        with pytest.raises(ValueError, match=rf"{key} is a row's place in a view"):
            _edit(_records(), [{"op": "remove", "ids": [0]}], key=key, layer="table_osm_buildings")

    def test_no_key_is_refused_once_there_are_edits(self):
        with pytest.raises(ValueError, match=r"names no column that identifies a feature"):
            _edit(_records(), REMOVE_1, layer="table_osm_buildings")

    @pytest.mark.parametrize("edit", [
        {"op": "delete", "ids": [1]},
        {"op": "remove", "ids": []},
        {"op": "set", "ids": [1], "value": 2},
        "remove 1",
        {"op": "remove", "ids": [1], "where": "height > 1"},
        {"op": "remove", "where": "  "},
        {"op": "offset", "ids": [1], "value": 3},
        {"op": "expr", "ids": [1], "value": "height * 2"},
    ])
    def test_an_edit_the_node_does_not_make_is_refused(self, edit):
        with pytest.raises(ValueError, match=r"Map Editor: edit 0 "):
            _edit(_records(), [edit], **BUILDINGS)

    def test_no_input_says_so(self):
        with pytest.raises(ValueError, match=r"Map Editor has no input"):
            _edit(None, REMOVE_1, **BUILDINGS)

    @pytest.mark.parametrize("value, kind", [
        (3, "int"), ("roads", "str"), ([], "list"), ([1, 2], "list"), ((1, 2), "tuple"), ({"count": 3}, "dict"),
    ])
    def test_an_input_with_nothing_a_map_draws_is_refused_alone_and_on_one_circle(self, value, kind):
        said = rf"^Map Editor edits a layer or a table, and its input is a {kind}\. Connect a node that hands on layers or a table\.$"
        with pytest.raises(ValueError, match=said):
            _edit(value, REMOVE_1, **BUILDINGS)
        with pytest.raises(ValueError, match=said):
            _edit([_wrapper(), value], REMOVE_1, by_input=True, **BUILDINGS)

    def test_an_edit_over_a_raster_alone_finds_no_layer(self, tmp_path):
        with contextlib.closing(_raster(tmp_path, "dem.tif", 2)) as dem:
            with pytest.raises(ValueError, match=r"^Map Editor: the input carries no layer it can edit\.$"):
                _edit(dem, REMOVE_1, key="building_id")

    def test_a_condition_or_an_expression_that_is_not_one_is_refused_before_anything_runs(self):
        with pytest.raises(ValueError, match=r"Map Editor: edit 0: "):
            _edit(_records(), [{"op": "remove", "where": "height >"}], **BUILDINGS)
        with pytest.raises(ValueError, match=r"Map Editor: edit 1: "):
            _edit(_records(), [REMOVE_1[0], {"op": "expr", "ids": [1], "column": "h", "value": "open('x')"}], **BUILDINGS)

    @pytest.mark.parametrize("value", ["x", None, True, float("nan")])
    def test_a_scale_or_an_offset_by_what_is_not_a_number_is_refused(self, value):
        for op in ("scale", "offset"):
            with pytest.raises(ValueError, match=r"Map Editor: edit 0 .*not a number"):
                _edit(_records(), [{"op": op, "ids": [1], "column": "height", "value": value}], **BUILDINGS)

    def test_an_entry_switched_off_is_never_checked_or_applied(self, capsys):
        out = _edit(_records(), [
            {"op": "remove", "where": "height >", "enabled": False},
            {"op": "remove", "ids": [2], "label": "The tower"},
        ], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [1, 1, 3]
        assert "1 removed" in capsys.readouterr().out


class TestGeoJsonTheMapDraws:
    """GeoJSON the node's map draws in a form no Autark node's edited layer has
    (those with a raster or a value are in ``mapEditsHandOn.cases.json``)."""

    def test_what_a_python_node_returns_is_a_layer_by_itself_and_in_a_list(self):
        for value in (_buildings(), [_buildings()]):
            out = _edit(value, REMOVE_1, key="building_id", layer="input_0")
            assert out["dataType"] == "geodataframe" and _ids(out["data"]) == [2, 3]

    def test_a_layer_whose_load_found_nothing_stays_beside_the_one_edited(self):
        nothing = {"name": "table_osm_water", "type": "water", "geojson": {"type": "FeatureCollection", "features": None}}
        out = _edit([*_records(), nothing], REMOVE_1, **BUILDINGS)
        assert [item["layerName"] for item in out["data"]] == ["table_osm_roads", "table_osm_buildings", "table_osm_water"]
        assert _ids(out["data"][1]["data"]) == [2, 3] and out["data"][2]["data"]["features"] == []

    def test_a_tuple_of_an_autark_nodes_layers_is_read_as_their_list(self):
        assert _edit(tuple(_records()), REMOVE_1, **BUILDINGS) == _edit(_records(), REMOVE_1, **BUILDINGS)

    def test_a_layers_record_beside_a_table_in_a_tuple_is_a_value(self):
        """A map reads tables and rasters alone there: the edit is the table's."""
        table = gpd.GeoDataFrame({"building_id": [1, 2]}, geometry=[Point(0, 0), Point(1, 1)], crs=3395)
        edited, record = _edit((table, _records()[1]), REMOVE_1, key="building_id")
        assert edited["building_id"].tolist() == [2] and record == _records()[1]

    def test_a_record_that_is_the_whole_input_goes_on_with_no_name(self):
        """A map reads none there; of one in a list it reads the record's."""
        record = _records()[1]
        alone, listed = (_edit(value, REMOVE_1, key="building_id") for value in (record, [record]))
        assert _ids(alone["data"]) == _ids(listed["data"]) == [2, 3]
        assert (alone.get("layerName"), listed["layerName"]) == (None, "table_osm_buildings")

    def test_edited_beside_a_raster_each_goes_on_in_the_form_it_came_in(self, tmp_path):
        left = {**_buildings(), "features": _buildings()["features"][2:]}
        with contextlib.closing(_raster(tmp_path, "dem.tif", 2)) as dem:
            for layer, edited in ((_buildings(), left), (_records()[1], {**_records()[1], "geojson": left})):
                assert _edit([layer, dem], REMOVE_1, key="building_id") == [edited, dem]


class TestNamedTables:
    def test_tables_that_keep_their_layer_names_are_edited_and_handed_on_as_an_envelope(self):
        roads = gpd.GeoDataFrame({"highway": ["primary"]}, geometry=[Point(0, 2)], crs=3395)
        roads.__dict__["metadata"] = {"name": "table_osm_roads", "layerType": "roads"}
        buildings = gpd.GeoDataFrame({"building_id": [1, 1, 2]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1), box(2, 0, 3, 1)], crs=3395)
        buildings.__dict__["metadata"] = {"name": "table_osm_buildings", "layerType": "buildings"}
        out = _edit([roads, buildings], REMOVE_1, **BUILDINGS)
        assert [(i["dataType"], i["layerName"], i["layerType"]) for i in out["data"]] == [
            ("geodataframe", "table_osm_roads", "roads"), ("geodataframe", "table_osm_buildings", "buildings"),
        ]
        assert _ids(out["data"][1]["data"]) == [2]
        assert out["data"][1]["data"]["crs"]["properties"]["name"] == "urn:ogc:def:crs:EPSG::3395"

    def test_tables_without_names_are_refused_when_there_are_several(self):
        a = gpd.GeoDataFrame({"building_id": [1]}, geometry=[Point(0, 0)])
        with pytest.raises(ValueError, match=r"not all of them have a name"):
            _edit([a, a.copy()], REMOVE_1, key="building_id")
        with pytest.raises(ValueError, match=r"has no layer table_osm_buildings\. Its layers are none with a name\."):
            _edit([a, a.copy()], REMOVE_1, key="building_id", layer="table_osm_buildings")


def _names_itself(name, *ids):
    """A table that names itself, as a Python node returns one, with a point
    for each ``osm_id``."""
    table = gpd.GeoDataFrame({"osm_id": list(ids)}, geometry=[Point(at, 2) for at in range(len(ids))], crs=3395)
    table.__dict__["metadata"] = {"name": name}
    return table


def _handed_on(out):
    """Each layer of *out*: the name a map shows it by, the one its table gives
    itself, which a node below finds, and its ``osm_id``s."""
    return [(layer.get("layerName"), layer["data"].get("metadata", {}).get("name"),
             [feature["properties"].get("osm_id") for feature in layer["data"]["features"]]) for layer in out["data"]]


class TestATableNamesItself:
    """A Python node's table can hold a name of its own (``metadata``), which no
    map shows: the map the node feeds calls the table by its place, and so do
    the edits made on it."""

    REMOVED = [{"op": "remove", "layer": "input_0", "ids": [7]}, {"op": "remove", "layer": "input_1", "ids": [8]}]

    def _tables(self):
        return [_names_itself("walks", 7, 8), _names_itself("trees", 7, 8)]

    def test_the_tables_of_one_input_are_edited_by_the_names_the_map_gives_them(self, capsys):
        """And handed on with none a map would show from then on, so that it
        goes on calling them as the edits do."""
        assert _handed_on(_edit(self._tables(), self.REMOVED, key="osm_id")) == [(None, "walks", [8]), (None, "trees", [7])]
        assert capsys.readouterr().out.splitlines() == [
            f"Map Editor: layer {name}, features matched on osm_id: 1 removed." for name in ("input_0", "input_1")]

    @pytest.mark.parametrize("called", [("walks", "trees"), ("input_0", "trees")], ids=["both", "one"])
    def test_edits_that_call_a_table_as_it_calls_itself_hand_it_on_so(self, called):
        """As the edits of a dataflow made before do, whose nodes below read
        those names."""
        edits = [{**edit, "layer": name} for edit, name in zip(self.REMOVED, called)]

        assert _handed_on(_edit(self._tables(), edits, key="osm_id")) == [("walks", "walks", [8]), ("trees", "trees", [7])]

    def test_a_table_an_autark_node_handed_on_is_called_by_the_name_that_node_gave_it(self):
        """The map shows that one, and no place."""
        from utk_curio.sandbox.util.stored_inputs import keep_layer_identity

        layers = [keep_layer_identity(table, {"layerName": name}) for table, name in zip(self._tables(), ("paths", "trees"))]

        out = _edit(layers, [{**self.REMOVED[0], "layer": "paths"}], key="osm_id")
        assert _handed_on(out) == [("paths", "walks", [8]), ("trees", "trees", [7, 8])]
        with pytest.raises(ValueError, match=r"has no layer input_0\. Its layers are paths, trees\."):
            _edit(layers, self.REMOVED[:1], key="osm_id")

    def test_on_one_of_several_circles_they_are_called_by_its_place_and_handed_on_as_they_call_themselves(self):
        roads = gpd.GeoDataFrame({"osm_id": [7, 8]}, geometry=[Point(0, 2), Point(1, 2)], crs=3395)
        edits = [{**edit, "layer": name} for edit, name in zip(self.REMOVED, ("input_1", "input_1_1"))]

        out = _edit([roads, self._tables()], edits, key="osm_id", by_input=True)
        assert _handed_on(out) == [("input_0", None, [7, 8]), ("walks", "walks", [8]), ("trees", "trees", [7])]

    @pytest.mark.parametrize("by_input, first", [(False, None), (True, "input_0")], ids=["one-input", "several"])
    def test_a_new_layer_may_take_the_name_a_table_gives_itself(self, by_input, first):
        """The person who adds it sees no layer of that name. The new one has
        it, and the table its place."""
        drawn = {"op": "add", "layer": "walks", "id": "w1", "geometry": {"type": "Point", "coordinates": [3, 3]}}

        out = _edit(self._tables(), [drawn], new_layers=[{"name": "walks", "geometry": "Point"}], key="osm_id",
                    crs="EPSG:3395", by_input=by_input)
        assert _handed_on(out) == [(first, "walks", [7, 8]), ("trees", "trees", [7, 8]), ("walks", None, [None])]


def _through_the_store(out):
    """``(below, told)``: *out* as a node below reads it, and what a Map Editor
    says to the page (``/get``) beside each table of it."""
    from utk_curio.sandbox.util import envelopes, parsers

    below = parsers.load_from_duckdb(parsers.save_to_duckdb(out))
    answer = json.loads(envelopes.envelope_json(parsers.parseOutput(below)))
    if isinstance(answer["data"], dict) and answer["data"].get("dataType"):  # a wrapper, which the store keeps as a dict
        answer = answer["data"]
    tables = answer["data"] if isinstance(answer["data"], list) else [answer]
    return below, [table["data"].get("metadata", {}).get("curioMapEditor") for table in tables]


class TestTheNameItsMapShowsALayerBy:
    """The node's map shows an Autark node's layers by the names that node gave
    them. The run hands them on as tables, which a map after it calls by their
    places, so it says each name beside its table, for that map alone."""

    BOTH = ("table_osm_roads", "table_osm_buildings")

    def _layers(self, names):
        """Those of an Autark node's layers, as the run reads them."""
        from utk_curio.sandbox.util.stored_inputs import read_stored

        layers = [layer for layer in _wrapper()["data"] if layer["layerName"] in names]
        return read_stored({"dataType": "outputs", "data": layers} if len(layers) > 1 else layers[0])

    @pytest.mark.parametrize("names, edits", [(BOTH, []), (BOTH[1:], []), (BOTH[1:], REMOVE_1)], ids=["two", "one", "one-edited"])
    def test_a_run_says_it_to_the_page_and_a_node_below_reads_the_tables_as_before(self, workspace, names, edits):
        below, told = _through_the_store(_edit(self._layers(names), edits, key="building_id"))
        assert told == [{"name": name} for name in names]
        tables = below if isinstance(below, list) else [below]
        assert [vars(table)["metadata"] for table in tables] == [
            {"name": name, "layerType": name.removeprefix("table_osm_")} for name in names]
        # A node that hands them on hands on tables of its own.
        assert _through_the_store(below)[1] == [None for _name in names]

    @pytest.mark.parametrize("edits", [[], [{"op": "remove", "layer": "input_1", "ids": [1]}]], ids=["as-it-came", "edited"])
    def test_a_second_map_editor_says_it_too(self, workspace, edits):
        below, _told = _through_the_store(_edit(self._layers(self.BOTH), []))
        assert _through_the_store(_edit(below, edits, key="building_id"))[1] == [{"name": name} for name in self.BOTH]

    @pytest.mark.parametrize("kind, said", [("a-layer", {"single": True}), ("names-itself", {"single": True}), ("plain", None)])
    def test_a_single_table_that_a_new_layer_gives_a_name_is_said_to_be_one(self, workspace, kind, said):
        """So that a map after the node loads it in the place it has with no
        new layer. A second Map Editor says it too, and node code reads the
        table as it was. A plain table goes on by its place, and none is said."""
        from utk_curio.sandbox.util.stored_inputs import read_stored

        plain = gpd.GeoDataFrame({"osm_id": [7]}, geometry=[Point(0, 2)], crs=3395)
        table = {"a-layer": self._layers(self.BOTH[1:]), "names-itself": _names_itself("walks", 7), "plain": plain}[kind]
        own = vars(table).get("metadata")

        below, told = _through_the_store(_edit(table, [], new_layers=[{"name": "findings", "geometry": "Point"}]))
        assert told == [said, {"made": True}]
        assert _through_the_store(_edit(below, []))[1] == told
        assert vars(read_stored(below)[0]).get("metadata") == own

    def test_a_table_that_goes_on_under_its_own_name_is_said_to_be_shown_by_its_place(self, workspace):
        """On one of several circles, where no map shows the name it gives itself."""
        out = _edit([_names_itself("lanes", 7), [_names_itself("walks", 7), _names_itself("trees", 7)]], [], by_input=True)
        assert [layer["layerName"] for layer in out["data"]] == ["lanes", "walks", "trees"]
        assert _through_the_store(out)[1] == [{"name": name} for name in ("input_0", "input_1", "input_1_1")]

    def test_a_table_whose_metadata_is_no_dict_goes_on_and_is_said_to_be_shown_by_its_place(self, workspace):
        """A Python node may set any (``table.metadata = "walked in May"``), and the store keeps it."""
        table = _names_itself("walks", 7)
        table.__dict__["metadata"] = "walked in May"
        out = _edit([_names_itself("lanes", 7), [pd.DataFrame({"osm_id": [7]}), table]], [], by_input=True)
        assert _through_the_store(out)[1] == [{"name": "input_0"}, None, {"name": "input_1"}]

    def test_nothing_is_said_of_a_layer_that_goes_on_under_that_name_or_of_a_table_no_map_shows_one_of(self, workspace):
        edited = _edit(self._layers(self.BOTH), REMOVE_1, **BUILDINGS)
        assert [layer["layerName"] for layer in edited["data"]] == list(self.BOTH)
        returned = _edit([_names_itself("walks", 7), _names_itself("trees", 8)], [])
        assert [_through_the_store(out)[1] for out in (edited, returned)] == [[None, None]] * 2


class TestByInput:
    """The node fed by several data nodes, one per circle (``by_input``): it
    names each unnamed layer after its circle, as the Autark map it feeds
    does, and hands every layer on under that name."""

    def _tables(self):
        roads = gpd.GeoDataFrame({"osm_id": [7, 8]}, geometry=[Point(0, 2), Point(1, 2)], crs=3395)
        buildings = gpd.GeoDataFrame({"building_id": [1, 2]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=3395)
        return roads, buildings

    def test_each_circles_table_is_named_input_k_and_edited_by_that_name(self):
        roads, buildings = self._tables()
        out = _edit([roads, buildings], [{"op": "remove", "layer": "input_1", "ids": [1]}],
                    keys={"input_1": "building_id"}, by_input=True)
        assert [item["layerName"] for item in out["data"]] == ["input_0", "input_1"]
        assert [f["properties"]["osm_id"] for f in out["data"][0]["data"]["features"]] == [7, 8]
        assert [f["properties"]["building_id"] for f in out["data"][1]["data"]["features"]] == [2]

    def test_with_no_edits_every_layer_is_still_handed_on_by_its_name(self, capsys):
        roads, buildings = self._tables()
        out = _edit([roads, buildings], [], by_input=True)
        assert out["dataType"] == "outputs"
        assert [item["layerName"] for item in out["data"]] == ["input_0", "input_1"]
        assert "no edits yet" in capsys.readouterr().out
        # Every edit switched off hands them on the same way.
        out = _edit([roads, buildings], [{"op": "remove", "layer": "input_1", "ids": [1], "enabled": False}],
                    keys={"input_1": "building_id"}, by_input=True)
        assert [item["layerName"] for item in out["data"]] == ["input_0", "input_1"]

    def test_a_layer_with_a_name_keeps_it_and_more_layers_on_one_circle_are_counted(self):
        roads, _ = self._tables()
        unnamed = {"dataType": "outputs", "data": [
            {"dataType": "geodataframe", "data": _buildings()},
            {"dataType": "geodataframe", "data": _roads()},
        ]}
        out = _edit([roads, _wrapper(), unnamed], [], by_input=True)
        assert [item["layerName"] for item in out["data"]] == [
            "input_0", "table_osm_roads", "table_osm_buildings", "input_2", "input_2_1",
        ]

    def test_a_layer_with_no_name_after_one_with_a_name_is_called_by_its_circle_alone(self):
        """As the map calls it, which counts the layers of one name."""
        roads, _ = self._tables()
        wrapper = _wrapper()
        del wrapper["data"][1]["layerName"]
        out = _edit([wrapper, roads], [{"op": "remove", "layer": "input_0", "ids": [1]}], key="building_id", by_input=True)
        assert [item["layerName"] for item in out["data"]] == ["table_osm_roads", "input_0", "input_1"]
        assert _ids(out["data"][1]["data"]) == [2, 3]

    @pytest.mark.parametrize("returned_by, by_input, called", [
        ("Python", True, "input_1"), ("Python", True, "input_1_1"), ("Python", False, "input_1"),
        ("Autark", True, "input_1_1"), ("Autark", False, "input_1"),
    ])
    def test_a_table_after_rows_is_called_as_the_map_calls_it_and_by_the_name_it_goes_on_under(self, returned_by, by_input, called):
        """On one of several circles, the map passes by a table without shapes
        in the list a Python node returns, so the table after it is the
        circle's first there, and goes on as its second. Of those an Autark
        node hands on, the map counts each."""
        from utk_curio.sandbox.util import parsers, stored_inputs

        roads, buildings = self._tables()
        value = [pd.DataFrame({"building_id": [1, 2]}), buildings]
        if returned_by == "Autark":
            value = stored_inputs.read_stored({"dataType": "outputs", "data": [parsers.parseOutput(one) for one in value]})
        out = _edit([roads, value] if by_input else value, [{"op": "remove", "layer": called, "ids": [1]}],
                    key="building_id", by_input=by_input)
        rows, left = out["data"][-2:]
        assert (rows["dataType"], rows["data"]["building_id"]) == ("dataframe", [1, 2])
        assert _ids(left["data"]) == [2]

    @pytest.mark.parametrize("called, left", [("input_1", [[2], [1, 2]]), ("input_1_1", [[1, 2], [2]])])
    def test_of_two_tables_after_rows_each_is_edited_by_the_name_the_nodes_list_shows(self, called, left):
        """The node lists the two as ``input_1`` and ``input_1_1``, and hands
        the first on as ``input_1_1``: an edit of that name is the second's."""
        roads, buildings = self._tables()
        value = [pd.DataFrame({"building_id": [1, 2]}), buildings, buildings.copy()]
        out = _edit([roads, value], [{"op": "remove", "layer": called, "ids": [1]}], key="building_id", by_input=True)
        assert [_ids(layer["data"]) for layer in out["data"][-2:]] == left

    def test_a_table_with_its_shapes_in_a_column_like_any_other_is_one_the_map_draws(self):
        """As the store hands on a table with no geometry column set: an edit
        that names no layer is its own, not of the rows before it."""
        rows = pd.DataFrame({"building_id": [1, 2]})
        shapes = rows.assign(outline=[part["geometry"] for part in _buildings()["features"][1:3]])
        out = _edit((rows, shapes), REMOVE_1, key="building_id")
        assert [layer["data"]["building_id"] for layer in out["data"]] == [[1, 2], [2]]

    def test_two_layers_of_one_name_go_on_beside_a_raster_by_two_keys(self, tmp_path):
        roads, _ = self._tables()
        east = roads.copy()
        east.__dict__["metadata"] = {"workspace": "east"}
        with contextlib.closing(_raster(tmp_path, "dem.tif", 2)) as dem:
            assert list(_edit([{"roads": roads}, {"roads": east, "dem": dem}], [], by_input=True)) == ["roads", "roads_1", "dem"]

    def test_the_name_of_another_output_among_the_layers_takes_no_place(self):
        roads, _ = self._tables()
        layers = {"dataType": "outputs", "data": [{"dataType": "geodataframe", "path": "a1"}, {"dataType": "geodataframe", "data": _buildings()}]}
        out = _edit([layers, roads], [{"op": "remove", "layer": "input_0", "ids": [1]}], key="building_id", by_input=True)
        assert _ids(out["data"][1]["data"]) == [2, 3]

    def _rows_and_a_table_that_names_itself(self):
        roads, _ = self._tables()
        return [roads, [pd.DataFrame({"count": [1, 2]}), _names_itself("walks", 7, 8)]]

    def test_a_table_after_rows_that_names_itself_is_edited_by_its_place_among_them_too(self):
        """As the edits of a dataflow made before call it, whatever name it
        gives itself."""
        out = _edit(self._rows_and_a_table_that_names_itself(), [{"op": "remove", "layer": "input_1_1", "ids": [7]}],
                    key="osm_id", by_input=True)
        assert [ids for *_, ids in _handed_on({"data": out["data"][-1:]})] == [[8]]

    def test_a_new_layer_of_the_name_that_table_gives_itself_leaves_each_of_them_a_name(self):
        """The rows and the table go on by their places, no two alike."""
        drawn = {"op": "add", "layer": "walks", "id": "w1", "geometry": {"type": "Point", "coordinates": [3, 3]}}

        out = _edit(self._rows_and_a_table_that_names_itself(), [drawn], new_layers=[{"name": "walks", "geometry": "Point"}],
                    key="osm_id", crs="EPSG:3395", by_input=True)
        assert [layer["layerName"] for layer in out["data"]] == ["input_0", "input_1", "input_1_1", "walks"]

    def test_a_raster_the_map_cannot_read_takes_no_name_from_a_table(self):
        """An Autark node hands on a Python node's raster by its artifact
        alone when it is all one of its inputs held. The node's map reads none
        there, so the table on the next circle is its ``input_1``."""
        from utk_curio.sandbox.util import stored_inputs

        roads, _ = self._tables()
        layers = {"dataType": "outputs", "data": [_wrapper()["data"][0], {"dataType": "raster", "artifact": "a1", "layerName": "input_1"}]}
        out = _edit([stored_inputs.read_stored(layers), roads], [{"op": "remove", "layer": "input_1", "ids": [7]}], key="osm_id", by_input=True)
        assert [(layer["layerName"], layer["dataType"]) for layer in out["data"]] == [
            ("table_osm_roads", "geodataframe"), ("input_1", "geodataframe"), ("input_1", "raster")]
        assert [ids for *_, ids in _handed_on({"data": out["data"][1:2]})] == [[8]]

    def test_a_circle_with_nothing_yet_is_left_out_and_none_at_all_says_so(self):
        roads, _ = self._tables()
        out = _edit([None, roads], [], by_input=True)
        assert [item["layerName"] for item in out["data"]] == ["input_1"]
        with pytest.raises(ValueError, match="Map Editor has no input"):
            _edit([None, None], [], by_input=True)


SQUARE = {"type": "Polygon", "coordinates": [[[9, 0], [10, 0], [10, 1], [9, 1], [9, 0]]]}


class TestDrawnOnTheMap:
    """The edits the node's map makes: a feature added, a shape redrawn, a
    column added, and layers the node makes."""

    def test_a_drawn_feature_is_added_with_its_values_and_its_id(self, capsys):
        out = _edit(_records(), [{"op": "add", "id": "new-1", "geometry": SQUARE, "values": {"height": 20.0}}], **BUILDINGS)
        fc = out["data"][1]["data"]
        assert _ids(fc) == [1, 1, 2, 3, "new-1"]
        added = fc["features"][-1]
        assert added["geometry"] == SQUARE and added["properties"] == {"height": 20.0, "building_id": "new-1"}
        assert fc["crs"] == CRS
        assert "1 added" in capsys.readouterr().out

    def test_an_add_with_an_id_the_layer_has_is_skipped(self, capsys):
        out = _edit(_records(), [{"op": "add", "id": 2, "geometry": SQUARE}], **BUILDINGS)
        assert _ids(out["data"][1]["data"]) == [1, 1, 2, 3]
        assert "already has a feature with building_id 2" in capsys.readouterr().out

    def test_an_added_feature_can_be_edited_removed_and_restored_away(self):
        add = {"op": "add", "id": "new-1", "geometry": SQUARE, "values": {"height": 20.0}}
        out = _edit(_records(), [add, {"op": "set", "ids": ["new-1"], "column": "height", "value": 9.0}], **BUILDINGS)
        assert out["data"][1]["data"]["features"][-1]["properties"]["height"] == 9.0
        gone = _edit(_records(), [add, {"op": "restore", "ids": ["new-1"]}], **BUILDINGS)
        assert _ids(gone["data"][1]["data"]) == [1, 1, 2, 3]

    def test_a_shape_redrawn_replaces_the_geometry_of_the_features_it_names(self):
        out = _edit(_records(), [{"op": "geometry", "ids": [2], "geometry": SQUARE}], **BUILDINGS)
        fc = out["data"][1]["data"]
        assert [f["geometry"] for f in fc["features"] if f["properties"]["building_id"] == 2] == [SQUARE]
        back = _edit(_records(), [{"op": "geometry", "ids": [2], "geometry": SQUARE}, {"op": "restore", "ids": [2]}], **BUILDINGS)
        assert back["data"][1]["data"]["features"][2]["geometry"] != SQUARE

    def test_a_column_is_added_to_every_feature_that_holds_no_value_there(self):
        out = _edit(_records(), [{"op": "add_column", "column": "height", "value": 4.0}], **BUILDINGS)
        heights = [f["properties"]["height"] for f in out["data"][1]["data"]["features"]]
        assert heights == [10.0, 12.0, 30.0, 4.0]

    def test_a_new_layer_is_made_and_handed_on_after_the_inputs_with_its_drawn_features(self):
        new = [{"name": "cooling_centers", "geometry": "Point",
                "properties": [{"name": "name", "type": "text", "required": True}]}]
        point = {"type": "Point", "coordinates": [3, 3]}
        out = _edit(_wrapper(), [{"op": "add", "layer": "cooling_centers", "id": "c1", "geometry": point,
                                  "values": {"name": "Library"}}], new_layers=new, **BUILDINGS)
        made = out["data"][-1]
        assert (made["layerName"], made["layerType"]) == ("cooling_centers", "points")
        assert made["data"]["features"] == [{"type": "Feature", "geometry": point, "properties": {"name": "Library", "id": "c1"}}]
        assert made["data"]["crs"] == CRS
        # The input's layers are handed on as they came.
        assert [item["layerName"] for item in out["data"][:2]] == ["table_osm_roads", "table_osm_buildings"]

    def test_a_new_layer_takes_no_crs_from_a_table_that_holds_no_shape(self):
        blank = gpd.GeoDataFrame({"osm_id": [7]}, geometry=[None], crs=3395)
        out = _edit(blank, [], new_layers=[{"name": "sketch", "geometry": "Point"}], key="osm_id")
        assert "crs" in out["data"][0]["data"] and "crs" not in out["data"][1]["data"]

    def test_a_new_layer_with_no_features_yet_is_handed_on_empty(self, capsys):
        out = _edit(_wrapper(), [], new_layers=[{"name": "sketch", "geometry": "Polygon"}], **BUILDINGS)
        assert out["data"][-1]["layerType"] == "polygons" and out["data"][-1]["data"]["features"] == []
        assert "new layer sketch has no features yet" in capsys.readouterr().out

    def test_a_new_layer_named_like_an_input_layer_is_refused(self):
        with pytest.raises(ValueError, match="already has a layer table_osm_roads"):
            _edit(_wrapper(), [], new_layers=[{"name": "table_osm_roads", "geometry": "Point"}], **BUILDINGS)

    def test_edits_on_several_layers_each_use_their_own_id_column(self):
        roads = _roads()
        roads["features"][0]["properties"]["osm_id"] = 7
        wrapper = _wrapper()
        wrapper["data"][0]["data"] = roads
        edits = [{"op": "remove", "ids": [1]},
                 {"op": "set", "layer": "table_osm_roads", "ids": [7], "column": "highway", "value": "service"}]
        out = _edit(wrapper, edits, keys={"table_osm_roads": "osm_id"}, **BUILDINGS)
        assert out["data"][0]["data"]["features"][0]["properties"]["highway"] == "service"
        assert _ids(out["data"][1]["data"]) == [2, 3]

    def test_a_table_takes_a_drawn_feature_in_its_own_crs(self):
        buildings = gpd.GeoDataFrame({"building_id": [1], "height": [5.0]}, geometry=[box(0, 0, 1, 1)], crs=4326)
        # Drawn on the map in Mercator metres; the table is in degrees.
        metres = {"type": "Point", "coordinates": [111319.49, 0.0]}
        out = _edit(buildings, [
            {"op": "add", "id": 2, "geometry": metres, "values": {"height": 8.0}},
            {"op": "add_column", "column": "kind", "value": "office"},
            {"op": "geometry", "ids": [1], "geometry": metres},
        ], key="building_id", crs="EPSG:3395")
        assert list(out["building_id"]) == [1, 2] and list(out["height"]) == [5.0, 8.0]
        assert list(out["kind"]) == ["office", "office"]
        assert round(out.geometry.iloc[1].x, 4) == 1.0 and round(out.geometry.iloc[0].x, 4) == 1.0

    def test_the_unnamed_tables_a_map_hands_on_are_named_by_their_place(self):
        """An Autark map hands on its inputs as they came: tables with no
        name, which the node's map calls input_0, input_0_1, ..."""
        roads = gpd.GeoDataFrame({"osm_id": [7, 8]}, geometry=[Point(0, 2), Point(1, 2)], crs=3395)
        buildings = gpd.GeoDataFrame({"building_id": [1, 2]}, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=3395)
        out = _edit([roads, buildings], [
            {"op": "remove", "ids": [7]},
            {"op": "remove", "layer": "input_0_1", "ids": [2]},
        ], key="osm_id", layer="input_0", keys={"input_0_1": "building_id"})
        first, second = out["data"]
        assert [f["properties"]["osm_id"] for f in first["data"]["features"]] == [8]
        assert [f["properties"]["building_id"] for f in second["data"]["features"]] == [1]
        # One table per input circle is called input_<k>.
        out = _edit([roads, buildings], [{"op": "remove", "layer": "input_1", "ids": [1]}],
                    key="osm_id", layer="input_0", keys={"input_1": "building_id"})
        assert [f["properties"]["building_id"] for f in out["data"][1]["data"]["features"]] == [2]

    def test_an_unnamed_layer_is_named_by_its_place_beside_one_with_a_name(self):
        wrapper = _wrapper()
        del wrapper["data"][1]["layerName"]
        out = _edit(wrapper, [{"op": "remove", "layer": "input_1", "ids": [1]}], key="building_id")
        assert _ids(out["data"][1]["data"]) == [2, 3]
        # A layer with a name is called by it, and by no place.
        with pytest.raises(ValueError, match=r"has no layer input_0\. Its layers are table_osm_roads\."):
            _edit(wrapper, [{"op": "remove", "layer": "input_0", "ids": [1]}], key="building_id")

    @pytest.mark.parametrize("gone, says", [
        ("input_1", "the input has no layer input_1. Its layers are none with a name."),
        ("input_?", "input_?: the edge for this input was deleted. Delete the edits on it, or switch them off."),
    ], ids=["the-last", "one-the-canvas-closed-up-over"])
    def test_an_edit_of_an_input_that_went_never_lands_on_the_only_table_left(self, gone, says):
        """Two tables of the same buildings fed the node, and one connection
        was deleted. An edit of its table, named after that input, is refused,
        and switched off it stops nothing. A name a table lost on the way still
        means the only one there is."""
        left = gpd.GeoDataFrame({"building_id": [7, 8], "height": [10, 20]},
                                geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs=3395)
        raised = {"op": "set", "layer": gone, "ids": [7], "column": "height", "value": 99}
        with pytest.raises(ValueError) as refused:
            _edit(left, [raised], key="building_id")
        assert str(refused.value) == f"Map Editor: {says}"
        assert list(_edit(left, [{**raised, "enabled": False}], key="building_id")["height"]) == [10, 20]
        out = _edit(left, [{**raised, "layer": "table_osm_buildings"}], key="building_id")
        assert list(out["height"]) == [99, 20]

    def test_the_only_layer_of_an_input_is_named_by_that_input_too_whatever_its_own_name(self):
        """The node's map shows no name a table gives itself: the table is
        called as its input is, which an edit made on the map writes. Where no
        other input holds a layer, the node hands it on alone."""
        walks = gpd.GeoDataFrame({"osm_id": [7, 8]}, geometry=[Point(0, 2), Point(1, 2)], crs=3395)
        walks.__dict__["metadata"] = {"name": "walks"}
        for name in ("input_0", "walks"):
            assert list(_edit(walks, [{"op": "remove", "ids": [7]}], key="osm_id", layer=name)["osm_id"]) == [8]
        remove = [{"op": "remove", "layer": "input_1", "ids": [7]}]
        for first in (_roads(), None):
            layers = [first and {"dataType": "geodataframe", "data": first, "layerName": "roads"}, walks]
            out = _edit(layers, remove, keys={"input_1": "osm_id"}, by_input=True)
            left = out["data"][-1] if first else out
            assert (left["layerName"], [f["properties"]["osm_id"] for f in left["data"]["features"]]) == ("walks", [8])
        with pytest.raises(ValueError, match=r"has no layer input_0\. Its layers are input_1\."):
            _edit([None, walks], [{**remove[0], "layer": "input_0"}], key="osm_id", by_input=True)

    def test_a_layer_drawn_in_a_map_editor_before_leaves_the_only_one_beside_it_its_inputs_name(self):
        """And stays told apart from it after the node's own run. Of two layers
        beside a drawn one, neither has that name, as with none drawn."""
        drawn = {"new_layers": [{"name": "sketch", "geometry": "Point"}], "key": "building_id"}
        remove = [{"op": "remove", "layer": "input_0", "ids": [1]}]
        buildings, sketch = _edit(_edit(_wrapper()["data"][1], [], **drawn), remove, key="building_id")["data"]
        assert (_ids(buildings["data"]), sketch["data"]["features"]) == ([2, 3], [])
        assert (buildings["data"].get("metadata"), sketch["data"]["metadata"]) == (None, {"curioMapEditor": {"made": True}})
        with pytest.raises(ValueError, match=r"has no layer input_0\. Its layers are table_osm_roads, table_osm_buildings, sketch\."):
            _edit(_edit(_wrapper(), [], **drawn), remove, key="building_id")

    @pytest.mark.parametrize("edit", [
        {"op": "add", "id": "x", "geometry": {"type": "Circle"}},
        {"op": "add", "geometry": SQUARE},
        {"op": "geometry", "ids": [1]},
        {"op": "add_column", "value": 1},
    ])
    def test_a_drawn_edit_that_is_not_whole_is_refused(self, edit):
        with pytest.raises(ValueError, match="Map Editor: edit 0"):
            _edit(_records(), [edit], **BUILDINGS)


def test_the_node_names_the_edits_the_step_makes():
    """The node's edits (``EDIT_OPS`` in ``editFeatures.ts``, which Jest pins to
    the cases file's ``ops``) are the step's, in its order."""
    from utk_curio.sandbox.util.feature_edits import OPS

    assert tuple(json.loads(CASES.read_text(encoding="utf-8"))["ops"]) == OPS


def _code_cases(part="cases"):
    """One part of the cases file; read at collection, so a checkout without it
    fails this test rather than the whole module."""
    try:
        return json.loads(CASES.read_text(encoding="utf-8"))[part]
    except FileNotFoundError:
        return [{"name": "editFeaturesCode.cases.json is missing", "code": None, "kept": None}]


@pytest.mark.parametrize("case", _code_cases(), ids=lambda c: c["name"])
def test_the_code_the_node_writes_runs_its_edits(case):
    """Each code ``editFeaturesCode.cases.json`` holds (Jest checks the node
    writes it) runs as a Python node's code does, with the helper in scope: on
    the roads and the buildings as one input, or one circle each."""
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.input_names import call_as_node

    assert case["code"] is not None, case["name"]
    namespace = {"curio_edit_features": edit_features}
    records = _records()
    if case.get("circles", 1) > 1:
        out = call_as_node(textwrap.indent(case["code"], "    "), namespace, [[layer] for layer in records], [0, 1])
    else:
        out = call_as_node(textwrap.indent(case["code"], "    "), namespace, records, [0])
    buildings = out if isinstance(out, list) else out["data"]
    fc = buildings[1]["geojson"] if isinstance(out, list) else buildings[1]["data"]
    assert _ids(fc) == case["kept"]


@pytest.mark.parametrize("case", _code_cases() + _code_cases("read"), ids=lambda c: c["name"])
def test_python_calls_the_step_with_what_the_node_reads(case):
    """Each code the node writes, and each other code its reader takes, run as
    a Python node's code runs, calls the step once, as its signature has it,
    with what the node reads from the code, which the sandbox's reader
    (``feature_edits_code``) reads too: its inputs, one per circle in order,
    its edits and each keyword."""
    import inspect

    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.feature_edits_code import read_edit_features_code
    from utk_curio.sandbox.util.input_names import call_as_node

    assert case["code"] is not None, case["name"]
    read = read_edit_features_code(case["code"])
    assert "problem" not in read, read
    calls = []

    def step(value, edits, **keywords):
        calls.append({"value": value, "edits": edits, "keywords": keywords})
        return value

    circles = read["circles"]
    inputs = [f"input-{k}" for k in range(circles)]
    value = inputs if circles > 1 else inputs[0]
    call_as_node(textwrap.indent(case["code"], "    "), {"curio_edit_features": step}, value, list(range(circles)))
    [call] = calls
    keywords = call["keywords"]
    assert set(keywords) <= set(inspect.signature(edit_features).parameters) - {"value", "edits"}, keywords
    assert call["value"] == value
    assert bool(keywords.get("by_input")) == (circles > 1)
    settings = read["settings"] or {}
    assert call["edits"] == settings.get("edits", [])
    assert keywords.get("key") == settings.get("key")
    assert keywords.get("layer") == settings.get("layer")
    assert (keywords.get("keys") or None) == settings.get("keys")
    assert (keywords.get("new_layers") or None) == settings.get("newLayers")
    assert keywords.get("crs") == settings.get("crs")


def _split_cases():
    """The cases where Split writes its two edits; read at collection, so a
    checkout without the file fails this test rather than the whole module."""
    try:
        return [case for case in json.loads(NETWORK_CASES.read_text(encoding="utf-8"))["split"] if case["edits"]]
    except FileNotFoundError:
        return [{"name": "networkTools.cases.json is missing", "edits": None}]


@pytest.mark.parametrize("case", _split_cases(), ids=lambda c: c["name"])
def test_the_edits_split_writes_leave_the_line_in_two(case):
    """The two edits ``networkTools.cases.json`` holds for a split (Jest checks
    the tool writes them), run on a table of the line: its first part under its
    own id, then the rest under the next one with the same values, each with
    the shape the case writes, heights included."""
    assert case["edits"], case["name"]
    line, (first, rest) = case["line"], case["edits"]
    values = line.get("values", {})
    table = _edit(
        gpd.GeoDataFrame([{"segment_id": line["id"], **values}], geometry=[shape(line["geometry"])], crs=3395),
        case["edits"], key="segment_id",
    )
    assert table["segment_id"].tolist() == [line["id"], rest["id"]]
    assert json.loads(json.dumps([mapping(part) for part in table.geometry])) == [first["geometry"], rest["geometry"]]
    for column, value in values.items():
        assert table[column].tolist() == [value, value]


def _expr_cases(part):
    """One part of ``editExpr.cases.json``; read at collection, so a checkout
    without it fails these tests rather than the whole module."""
    try:
        return json.loads(EXPR_CASES.read_text(encoding="utf-8"))[part]
    except FileNotFoundError:
        return [None]


@pytest.mark.parametrize("case", _expr_cases("expressions"), ids=lambda c: c["expr"] if c else "missing")
def test_an_expression_reads_a_feature_as_the_nodes_table_does(case):
    from utk_curio.sandbox.util import edit_expr

    assert case is not None, "editExpr.cases.json is missing"
    value = edit_expr.evaluate(edit_expr.parse(case["expr"]), case["row"])
    assert value == case["value"], (case["expr"], value)
    # Booleans stay booleans, never 1 or 0, and nothing else is one.
    assert isinstance(value, bool) == isinstance(case["value"], bool), (case["expr"], value)


@pytest.mark.parametrize("text", _expr_cases("refusals"), ids=lambda t: repr(t)[:40])
def test_what_is_not_an_expression_is_refused(text):
    from utk_curio.sandbox.util import edit_expr

    assert text is not None, "editExpr.cases.json is missing"
    with pytest.raises(edit_expr.ExprError):
        edit_expr.parse(text)


def test_an_expression_is_read_by_its_own_parser_never_by_eval():
    import ast

    tree = ast.parse((REPO_ROOT / "utk_curio/sandbox/util/edit_expr.py").read_text(encoding="utf-8"))
    called = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not called & {"eval", "exec", "compile", "__import__"}, called


@pytest.mark.parametrize("case", _expr_cases("edits"), ids=lambda c: c["name"] if c else "missing")
def test_an_edit_log_is_applied_as_the_nodes_table_applies_it(case, capsys):
    assert case is not None, "editExpr.cases.json is missing"
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [i, 0]}, "properties": properties}
        for i, properties in enumerate(case["features"])
    ]}
    out = _edit({"dataType": "geodataframe", "data": fc}, case["edits"], key=case["key"])
    assert [feature["properties"] for feature in out["data"]["features"]] == case["expected"]
    said = capsys.readouterr().out
    words = {"remove": "removed", "set": "changed", "restore": "restored"}
    for op, count in case["counts"].items():
        if count:
            assert f"{count} {words[op]}" in said, said
        else:
            assert f" {words[op]}" not in said, said


class TestTablesTakeTheNewEdits:
    """A table (a DataFrame or a GeoDataFrame) takes conditions, numbers and
    expressions too, and keeps its columns' types."""

    def _frame(self):
        frame = gpd.GeoDataFrame(
            {"osm_id": [10, 11, 12], "height": [100.0, 40.0, 70.0], "levels": [30, 12, 20], "kind": ["tower", "house", "tower"]},
            geometry=[Point(0, 0), Point(1, 1), Point(2, 2)],
            crs=3395,
        )
        frame.__dict__["metadata"] = {"name": "table_osm_buildings", "layerType": "buildings"}
        return frame

    def test_a_scale_where_a_condition_holds_keeps_a_column_of_floats(self, capsys):
        table = _edit(self._frame(), [{"op": "scale", "where": "height > 50", "column": "height", "value": 0.5}], key="osm_id")
        assert table["height"].tolist() == [50.0, 40.0, 35.0]
        assert str(table["height"].dtype).startswith("float")
        assert table.metadata == {"name": "table_osm_buildings", "layerType": "buildings"}
        assert "2 changed" in capsys.readouterr().out

    def test_an_offset_by_a_whole_number_keeps_a_column_of_integers(self):
        table = _edit(self._frame(), [{"op": "offset", "ids": [11], "column": "levels", "value": 3}], key="osm_id")
        assert table["levels"].tolist() == [30, 15, 20]
        assert str(table["levels"].dtype).startswith("int")

    def test_an_expression_writes_a_new_column_from_each_row(self):
        table = _edit(self._frame(), [
            {"op": "expr", "where": "kind == 'tower'", "column": "floor_height", "value": "round(height / levels, 2)"},
        ], key="osm_id")
        assert table["floor_height"].tolist()[0] == 3.33
        assert table["floor_height"].tolist()[2] == 3.5
        assert table["floor_height"].isna().tolist() == [False, True, False]

    def test_a_condition_reads_the_rows_as_the_edits_before_left_them_and_a_restore_reads_the_input(self):
        table = _edit(self._frame(), [
            {"op": "remove", "where": "kind == 'tower'"},
            {"op": "offset", "where": "height > 0", "column": "height", "value": 1},
            {"op": "restore", "where": "levels >= 30"},
        ], key="osm_id")
        # 10 comes back as the input has it; 12 stays removed; 11 was raised.
        assert table["osm_id"].tolist() == [10, 11]
        assert table["height"].tolist() == [100.0, 41.0]

    def test_an_entry_switched_off_is_skipped_on_a_table(self):
        table = _edit(self._frame(), [{"op": "remove", "ids": [10], "enabled": False}], key="osm_id")
        assert table["osm_id"].tolist() == [10, 11, 12]

    def test_a_number_edit_skips_a_row_that_holds_no_number(self):
        frame = gpd.GeoDataFrame({"osm_id": [10, 11], "height": [1.0, None]}, geometry=[Point(0, 0), Point(1, 1)], crs=3395)
        table = _edit(frame, [{"op": "scale", "ids": [10, 11], "column": "height", "value": 2}], key="osm_id")
        assert table["height"].tolist()[0] == 2.0
        assert table["height"].isna().tolist() == [False, True]

    def test_a_number_written_as_text_is_scaled_and_offset_and_stays_text(self, capsys):
        # OpenStreetMap's building parts as a table: a mapped height is text,
        # as OpenStreetMap writes it, and a height with its unit is no number.
        frame = gpd.GeoDataFrame(
            {"osm_id": [10, 11, 12, 13], "height": ["30", "12.25", "86 m", None]},
            geometry=[Point(0, 0), Point(1, 1), Point(2, 2), Point(3, 3)],
            crs=3395,
        )
        table = _edit(frame, [
            {"op": "scale", "ids": [10, 11, 12, 13], "column": "height", "value": 2},
            {"op": "offset", "ids": [10, 11, 12, 13], "column": "height", "value": 1},
        ], key="osm_id")
        assert table["height"].tolist()[:3] == ["61", "25.5", "86 m"]
        assert table["height"].isna().tolist() == [False, False, False, True]
        assert "2 changed" in capsys.readouterr().out


TIMES = ["2024-05-01T10:00:00", "2024-05-02T08:30:00"]


class TestAnAddedRowKeepsTheTablesDates:
    """A feature drawn on the map, and the rest of a line Split cuts, bring
    their values as the node holds them: a time, a date or a month as its
    text, a duration as its count of the column's unit, a missing time as
    ``NaT``. The step reads each as the table's column holds it. Joined as
    text, it would turn the column's every other date into text once stored."""

    def _inspected(self, when):
        return gpd.GeoDataFrame(
            {"segment_id": [1, 2], "inspected": when},
            geometry=[LineString([(0, 0), (1, 0)]), LineString([(1, 0), (2, 0)])],
            crs=4326,
        )

    def _added(self, frame, values, *later):
        line = {"type": "LineString", "coordinates": [[2, 0], [3, 0]]}
        return _edit(frame, [{"op": "add", "id": 3, "geometry": line, "values": values}, *later], key="segment_id")

    @pytest.mark.parametrize("column, sent, held", [
        pytest.param(pd.to_datetime(TIMES), "2024-05-01T10:00:00", pd.Timestamp("2024-05-01T10:00:00"), id="times"),
        pytest.param(pd.to_datetime(TIMES).tz_localize("America/New_York"), "2024-05-01T10:00:00-04:00",
                     pd.Timestamp("2024-05-01T10:00:00", tz="America/New_York"), id="times in a zone"),
        pytest.param(pd.to_datetime(TIMES).tz_localize("UTC"), "2024-05-01T10:00:00+00:00",
                     pd.Timestamp("2024-05-01T10:00:00", tz="UTC"), id="times in UTC"),
        pytest.param(pd.to_datetime(TIMES).tz_localize("America/New_York"), "2024-05-03 09:15",
                     pd.Timestamp("2024-05-03T09:15:00", tz="America/New_York"), id="a time with no zone, in a column of one"),
        pytest.param(pd.to_datetime(TIMES), "2024-05-03T09:15:00-04:00",
                     pd.Timestamp("2024-05-03T09:15:00"), id="a time with a zone, in a column of none"),
        pytest.param([datetime.date(2024, 5, 1), datetime.date(2024, 5, 2)], "2024-05-01", datetime.date(2024, 5, 1), id="dates"),
        pytest.param(pd.PeriodIndex(["2024-05", "2024-06"], freq="M"), "2024-05", pd.Period("2024-05", freq="M"), id="months"),
        pytest.param(pd.to_timedelta(["1h", "90min"]).as_unit("s"), 3600, pd.Timedelta("1h"), id="durations"),
    ])
    def test_a_value_is_read_as_its_column_holds_it(self, column, sent, held):
        frame = self._inspected(column)
        table = self._added(frame, {"inspected": sent})
        assert table["inspected"].dtype == frame["inspected"].dtype
        assert table["inspected"].tolist() == [*frame["inspected"], held]
        assert type(table["inspected"].tolist()[-1]) is type(held)

    @pytest.mark.parametrize("values", [{}, {"inspected": None}, {"inspected": "NaT"}], ids=["no value", "None", "NaT"])
    @pytest.mark.parametrize("column", [
        pytest.param(pd.to_datetime([TIMES[0], None]), id="times"),
        pytest.param(pd.to_datetime([TIMES[0], None]).tz_localize("America/New_York"), id="times in a zone"),
        pytest.param([datetime.date(2024, 5, 1), None], id="dates"),
    ])
    def test_a_missing_time_is_missing_and_the_column_keeps_its_type(self, column, values):
        frame = self._inspected(column)
        table = self._added(frame, values)
        assert table["inspected"].dtype == frame["inspected"].dtype
        assert table["inspected"].isna().tolist() == [False, True, True]

    def test_a_time_in_the_hour_the_clocks_repeat_keeps_its_offset(self):
        # 1:30 in the morning, twice: at -04:00, then at -05:00.
        frame = self._inspected(pd.to_datetime(["2024-11-03T05:30:00Z", "2024-11-03T06:30:00Z"]).tz_convert("America/New_York"))
        table = self._added(frame, {"inspected": "2024-11-03T01:30:00-05:00"})
        assert table["inspected"].dtype == frame["inspected"].dtype
        first, second, added = table["inspected"]
        assert added == second and added != first

    def test_a_line_restored_after_an_add_leaves_the_column_its_type(self):
        frame = self._inspected(pd.to_datetime(TIMES))
        table = self._added(frame, {"inspected": TIMES[0]}, {"op": "remove", "ids": [1]}, {"op": "restore", "ids": [1]})
        assert table["segment_id"].tolist() == [1, 2, 3]
        assert table["inspected"].dtype == frame["inspected"].dtype
        assert table["inspected"].tolist() == [*frame["inspected"], pd.Timestamp(TIMES[0])]

    @pytest.mark.parametrize("text", ["not yet", "10:30", "today", "now", "May 3", "10:" + "1" * 30])
    def test_a_text_that_names_no_day_joins_as_it_was_written(self, text):
        """pandas reads ``10:30``, ``today`` and ``now`` by the day of the run,
        so each run would hand on another date, and ``May 3`` in the year 1.
        The last is a number too long to read as a time."""
        frame = self._inspected(pd.to_datetime(TIMES))
        table = self._added(frame, {"inspected": text})
        assert table["inspected"].tolist() == [*frame["inspected"], text]


class TestAValueWrittenIntoDatesKeepsTheTablesDates:
    """``add_column`` fills the gaps of a column the table has, and ``set``
    writes into it. Each reads its value as an added row's is read, so the
    column keeps its type, and its other dates stay dates once stored."""

    def _written(self, column, edit):
        frame = gpd.GeoDataFrame(
            {"segment_id": [1, 2, 3], "inspected": column}, geometry=[Point(0, 0), Point(1, 1), Point(2, 2)], crs=4326,
        )
        return frame, _edit(frame, [{"column": "inspected", **edit}], key="segment_id")

    @pytest.mark.parametrize("column, value, held", [
        pytest.param(pd.to_datetime([TIMES[0], None, TIMES[1]]), "2024-05-03T09:15:00", pd.Timestamp("2024-05-03T09:15:00"), id="times"),
        pytest.param(pd.to_datetime([TIMES[0], None, TIMES[1]]).tz_localize("America/New_York"), "2024-05-03T09:15:00-04:00",
                     pd.Timestamp("2024-05-03T09:15:00", tz="America/New_York"), id="times in a zone"),
        pytest.param(pd.to_datetime([TIMES[0], None, TIMES[1]]).as_unit("ms"), "2024-05-03",
                     pd.Timestamp("2024-05-03"), id="times in milliseconds"),
        pytest.param([datetime.date(2024, 5, 1), None, datetime.date(2024, 5, 2)], "2024-05-03", datetime.date(2024, 5, 3), id="dates"),
        pytest.param(pd.PeriodIndex(["2024-05", None, "2024-06"], freq="M"), "2024-07", pd.Period("2024-07", freq="M"), id="months"),
        pytest.param(pd.to_timedelta(["1h", None, "90min"]).as_unit("s"), 7200, pd.Timedelta("2h"), id="durations"),
    ])
    def test_the_gaps_filled_leave_the_column_its_type(self, column, value, held):
        frame, table = self._written(column, {"op": "add_column", "value": value})
        assert table["inspected"].dtype == frame["inspected"].dtype
        first, filled, last = table["inspected"]
        assert [first, filled, last] == [frame["inspected"].iloc[0], held, frame["inspected"].iloc[2]]
        assert type(filled) is type(held)

    @pytest.mark.parametrize("value", [None, "", "NaT"], ids=["None", "no text", "NaT"])
    def test_a_missing_value_fills_nothing_and_the_column_keeps_its_type(self, value):
        frame, table = self._written(pd.to_datetime([TIMES[0], None, TIMES[1]]), {"op": "add_column", "value": value})
        assert table["inspected"].dtype == frame["inspected"].dtype
        assert table["inspected"].isna().tolist() == [False, True, False]

    @pytest.mark.parametrize("column, value, held", [
        pytest.param([datetime.date(2024, 5, 1), None, datetime.date(2024, 5, 2)], "2024-05-03", datetime.date(2024, 5, 3), id="a date"),
        pytest.param(pd.to_datetime([TIMES[0], None, TIMES[1]]), "2024-05-03T09:15:00-04:00",
                     pd.Timestamp("2024-05-03T09:15:00"), id="a time with a zone, in a column of none"),
        pytest.param(pd.to_timedelta(["1h", None, "90min"]).as_unit("s"), 7200, pd.Timedelta("2h"), id="a duration"),
    ])
    def test_a_value_set_leaves_the_column_its_type(self, column, value, held):
        frame, table = self._written(column, {"op": "set", "ids": [3], "value": value})
        assert table["inspected"].dtype == frame["inspected"].dtype
        first, missing, written = table["inspected"]
        assert [first, written] == [frame["inspected"].iloc[0], held]
        assert type(written) is type(held)
        assert pd.isna(missing)

    @pytest.mark.parametrize("text", ["10:30", "today", "now", "May 3"])
    def test_a_text_that_names_no_day_is_set_as_it_was_written(self, text):
        """pandas reads the first three by the day of the run, so each run would
        hand on another date, and ``May 3`` in the year 1."""
        frame, table = self._written(pd.to_datetime([TIMES[0], None, TIMES[1]]), {"op": "set", "ids": [3], "value": text})
        assert table["inspected"].tolist()[2] == text
        assert table["inspected"].tolist()[0] == frame["inspected"].iloc[0]


def _dates(kind, *texts):
    """*texts*, None for a missing one, as a column of times, of times in the
    zone *kind* names or of months."""
    times = pd.to_datetime(list(texts))
    if kind == "months":
        return times.to_period("M")
    return times if kind == "times" else times.tz_localize(kind)


KINDS_OF_DATES = [pytest.param("times"), pytest.param("America/New_York", id="times in a zone"), pytest.param("months")]


@pytest.mark.parametrize("op", ["set", "add_column", "add"])
class TestEveryEditReadsATimeAlike:
    """``set``, ``add_column`` and ``add`` read what they write into a column of
    dates or durations the same way: a date is one however a person writes it,
    and the column keeps its type."""

    def _written(self, op, column, value):
        """The column before and after the edit, and the place it wrote at."""
        frame = gpd.GeoDataFrame(
            {"segment_id": [1, 2, 3], "inspected": column}, geometry=[Point(0, 0), Point(1, 1), Point(2, 2)], crs=4326,
        )
        edit, place = {
            "set": ({"ids": [3], "column": "inspected", "value": value}, 2),
            "add_column": ({"column": "inspected", "value": value}, 1),
            "add": ({"id": 4, "geometry": {"type": "Point", "coordinates": [3, 3]}, "values": {"inspected": value}}, 3),
        }[op]
        table = _edit(frame, [{"op": op, **edit}], key="segment_id")
        return frame["inspected"], table["inspected"], place

    @pytest.mark.parametrize("kind", KINDS_OF_DATES)
    @pytest.mark.parametrize("text, held", [
        pytest.param("5/3/24", "2024-05-03", id="a day"),
        pytest.param("05/03/24", "2024-05-03", id="a day with its zeros"),
        pytest.param("3 May 24", "2024-05-03", id="a month by its name"),
        pytest.param("5/3/24 10:30", "2024-05-03T10:30:00", id="a day and a time"),
    ])
    def test_a_year_of_two_digits_is_a_year(self, op, text, held, kind):
        before, after, place = self._written(op, _dates(kind, TIMES[0], None, TIMES[1]), text)
        assert after.dtype == before.dtype
        assert after.iloc[place] == _dates(kind, held)[0]

    @pytest.mark.parametrize("kind", KINDS_OF_DATES)
    def test_nan_is_a_missing_value(self, op, kind):
        before, after, place = self._written(op, _dates(kind, TIMES[0], None, TIMES[1]), "nan")
        assert after.dtype == before.dtype
        assert pd.isna(after.iloc[place])

    @pytest.mark.parametrize("zone, day", [
        pytest.param("UTC", "1601-01-01", id="1601 in UTC"),
        pytest.param("America/New_York", "2100-07-15", id="2100 in New York"),
    ])
    def test_a_day_long_past_or_far_ahead_is_the_day_written(self, op, zone, day):
        before, after, place = self._written(op, _dates(zone, TIMES[0], None, TIMES[1]), day)
        assert after.dtype == before.dtype
        # As a clock there shows it: from 2100 on, a summer time pandas places alone joins a column an hour off.
        assert after.dt.tz_localize(None).iloc[place] == pd.Timestamp(day)

    def test_a_day_pandas_would_move_is_written_as_it_is(self, op, monkeypatch):
        """pandas 3.0 places a time before 1678 hours off in New York's time: it
        would store the evening of the day before. The test places one so
        whatever the pandas it runs on."""
        column = _dates("America/New_York", TIMES[0], None, TIMES[1])
        times = type(pd.Series(column).dt)
        localize = times.tz_localize

        def four_hours_off(self, zone, *args, **kwargs):
            placed = localize(self, zone, *args, **kwargs)
            return placed if zone is None else placed - pd.Timedelta(hours=4)

        monkeypatch.setattr(times, "tz_localize", four_hours_off)
        before, after, place = self._written(op, column, "1601-01-01")
        assert after.iloc[place] == "1601-01-01"
        assert after.iloc[0] == before.iloc[0]

    def test_a_day_long_past_in_a_zone_is_never_moved(self, op):
        """New York's clocks were 4:56:02 behind UTC in 1601. pandas 3.1 places
        the day so, and the column keeps its type. 3.0 would move it."""
        before, after, place = self._written(op, _dates("America/New_York", TIMES[0], None, TIMES[1]), "1601-01-01")
        if Version(pd.__version__) < Version("3.1"):
            assert after.iloc[place] == "1601-01-01"
        else:
            assert after.dtype == before.dtype
            assert after.iloc[place] == pd.Timestamp("1601-01-01T04:56:02Z")
        assert after.iloc[0] == before.iloc[0]

    @pytest.mark.parametrize("unit, value, held, said", [
        pytest.param("s", 2.5, 2, ["Map Editor: 2.5 is written as 2 in a column of durations, which counts whole seconds."],
                     id="a fraction of a second"),
        pytest.param("ms", 2.5, 2, ["Map Editor: 2.5 is written as 2 in a column of durations, which counts whole milliseconds."],
                     id="a fraction of a millisecond"),
        pytest.param("s", 7.0, 7, [], id="whole seconds"),
    ])
    def test_a_fraction_of_a_durations_unit_is_cut_and_a_line_says_so(self, op, unit, value, held, said, capsys):
        before, after, place = self._written(op, pd.to_timedelta(["1h", None, "90min"]).as_unit(unit), value)
        assert after.dtype == before.dtype
        assert after.iloc[place] == pd.Timedelta(held, unit=unit)
        assert [line for line in capsys.readouterr().out.splitlines() if "durations" in line] == said


class TestAnAddedRowIsLabelledAsTheTablesRowsAre:
    """A table keeps its row labels through the node. Those of a table
    ``dissolve(by="street")`` made are texts: a number among them, as an added
    row once took, stops the node at the table's save, and the number 3 among
    dates is stored as a time in 1970. The page shows a level of the labels
    that has a name as a column, and sends a new feature's value for it with
    the others."""

    def _edited(self, labels, *edits):
        frame = gpd.GeoDataFrame(
            {"segment_id": [1, 2], "kind": ["path", "path"]},
            geometry=[LineString([(0, 0), (1, 0)]), LineString([(1, 0), (2, 0)])],
            crs=4326,
            index=labels,
        )
        return _edit(frame, list(edits), key="segment_id")

    def _line(self, feature_id, values):
        line = {"type": "LineString", "coordinates": [[2, 0], [3, 0]]}
        return {"op": "add", "id": feature_id, "geometry": line, "values": {"kind": "path", **values}}

    @pytest.mark.parametrize("labels, third, fourth, held", [
        pytest.param(pd.Index(["Ash", "Elm"], name="street"), {"street": "Ash"}, {"street": "Oak"},
                     pd.Index(["Ash", "Elm", "Ash", "Oak"], name="street"), id="texts, each line's sent"),
        pytest.param(pd.Index(["Ash", "Elm"]), {}, {}, pd.Index(["Ash", "Elm", "3", "4"]), id="texts"),
        pytest.param(pd.Index(["3", "3-2"], name="code"), {}, {},
                     pd.Index(["3", "3-2", "3-3", "4"], name="code"), id="texts, one of them the new id"),
        pytest.param(pd.MultiIndex.from_tuples([("Ash", 1), ("Elm", 1)], names=["street", "block"]),
                     {"street": "Ash", "block": 2}, {"street": "Oak", "block": 1},
                     pd.MultiIndex.from_tuples([("Ash", 1), ("Elm", 1), ("Ash", 2), ("Oak", 1)], names=["street", "block"]),
                     id="two levels, each line's sent"),
        pytest.param(pd.MultiIndex.from_tuples([("Ash", "north"), ("Elm", "south")]), {}, {},
                     pd.MultiIndex.from_arrays([["Ash", "Elm", None, None], ["north", "south", None, None]]), id="two levels"),
        pytest.param(pd.DatetimeIndex(["2024-05-01", "2024-05-02"], name="day"), {"day": "2024-05-03T00:00:00"}, {},
                     pd.DatetimeIndex(["2024-05-01", "2024-05-02", "2024-05-03", None], name="day"), id="times, one line's sent"),
        pytest.param(pd.Index([datetime.date(2024, 5, 1), datetime.date(2024, 5, 2)], name="day"), {"day": "2024-05-03"}, {},
                     pd.Index([datetime.date(2024, 5, 1), datetime.date(2024, 5, 2), datetime.date(2024, 5, 3), None], name="day"),
                     id="dates, one line's sent"),
        pytest.param(pd.Index([4, 7], name="fid"), {}, {}, pd.Index([4, 7, 8, 9], name="fid"), id="numbers with a name"),
        pytest.param(pd.Index([4, 7], name="fid"), {"fid": 12}, {}, pd.Index([4, 7, 12, 13], name="fid"),
                     id="numbers with a name, one line's sent"),
        pytest.param(pd.Index([4, 7], name="fid"), {"fid": 12}, {"fid": 12}, pd.Index([4, 7, 12, 13], name="fid"),
                     id="numbers with a name, both lines sent one"),
        pytest.param(pd.Index([0.5, 1.5], name="km"), {"km": 2.5}, {}, pd.Index([0.5, 1.5, 2.5, None], name="km", dtype=float),
                     id="lengths, one line's sent"),
        pytest.param(pd.Index([True, False], name="open"), {"open": True}, {},
                     pd.Index([True, False, True, None], name="open", dtype=object), id="yes and no, one line's sent"),
        pytest.param(pd.Index([None, None], name="street", dtype=object), {"street": "Ash"}, {},
                     pd.Index([None, None, "Ash", "4"], name="street"), id="no row with a label, one line's sent"),
    ])
    def test_two_lines_added_get_a_label_of_the_kind_and_the_table_reads_back(self, labels, third, fourth, held, workspace):
        from utk_curio.sandbox.util import parsers

        table = self._edited(
            labels, self._line(3, third), self._line(4, fourth), {"op": "set", "ids": [4], "column": "kind", "value": "steps"},
        )
        stored = parsers.load_from_duckdb(parsers.save_to_duckdb(table))
        pd.testing.assert_index_equal(stored.index, held)
        assert sorted(stored.columns) == ["geometry", "kind", "segment_id"]
        assert stored["segment_id"].tolist() == [1, 2, 3, 4]
        assert stored["kind"].tolist() == ["path", "path", "path", "steps"]

    def test_the_rest_of_a_split_line_takes_the_next_number_and_a_line_says_so(self, workspace, capsys):
        """Split sends the rest of a line with the line's own values, its
        number among them, which the first part keeps: a number names one row,
        as a street does not. A number no row has is the new row's."""
        from utk_curio.sandbox.util import parsers

        table = self._edited(
            pd.Index([4, 7], name="fid"),
            {"op": "geometry", "ids": [1], "geometry": {"type": "LineString", "coordinates": [[0, 0], [0.5, 0]]}},
            {"op": "add", "id": 3, "geometry": {"type": "LineString", "coordinates": [[0.5, 0], [1, 0]]},
             "values": {"kind": "path", "fid": 4}},
            self._line(4, {"fid": 12}),
        )
        said = [line for line in capsys.readouterr().out.splitlines() if "labels its rows" in line]
        assert said == ["Map Editor: the input labels its rows by fid, and a row has 4 already; the add of 3 takes 8."]
        stored = parsers.load_from_duckdb(parsers.save_to_duckdb(table))
        pd.testing.assert_index_equal(stored.index, pd.Index([4, 7, 8, 12], name="fid"))
        assert stored["segment_id"].tolist() == [1, 2, 3, 4]
        assert sorted(stored.columns) == ["geometry", "kind", "segment_id"]

    def test_lines_with_one_label_or_none_are_told_apart_by_their_id(self, workspace):
        from utk_curio.sandbox.util import parsers

        table = self._edited(
            pd.DatetimeIndex(["2024-05-01", "2024-05-01"], name="day"),
            self._line(3, {}), self._line(4, {}), self._line(5, {"day": "2024-05-01"}),
            {"op": "remove", "ids": [1, 3, 5]}, {"op": "restore", "ids": [1]}, {"op": "set", "ids": [4], "column": "kind", "value": "steps"},
        )
        stored = parsers.load_from_duckdb(parsers.save_to_duckdb(table))
        assert stored["segment_id"].tolist() == [1, 2, 4]
        assert stored["kind"].tolist() == ["path", "path", "steps"]
        pd.testing.assert_index_equal(stored.index, pd.DatetimeIndex(["2024-05-01", "2024-05-01", None], name="day"))

    def test_a_value_that_is_no_label_of_the_kind_is_left_out_and_a_line_says_so(self, capsys):
        table = self._edited(pd.DatetimeIndex(["2024-05-01", "2024-05-02"], name="day"), self._line(3, {"day": "soon"}))
        assert table.index.isna().tolist() == [False, False, True]
        assert sorted(table.columns) == ["geometry", "kind", "segment_id"]
        assert (
            "Map Editor: the input labels its rows by day, and soon does not read as one; the add of 3 leaves it out."
            in capsys.readouterr().out
        )


STREETS = pd.Index(["Ash", "Elm", "Oak"], name="street")
DAYS = ["2024-05-01", "2024-05-02", "2024-05-03"]


class TestAnEditNamesTheRowLabelsAsAColumn:
    """The streets of a table ``dissolve(by="street")`` made are its row
    labels. The page shows them as the column ``street``, and identifies its
    features by it when no other column tells them apart, so every edit that
    names it reads or writes the labels, which stay the rows' labels."""

    def _kept(self, table):
        from utk_curio.sandbox.util import parsers

        return parsers.load_from_duckdb(parsers.save_to_duckdb(table))

    def _table(self, labels):
        lines = [LineString([(place, 0), (place + 1, 0)]) for place in range(3)]
        return self._kept(gpd.GeoDataFrame({"segment_id": [1, 2, 3], "kind": ["path", "path", "steps"]}, geometry=lines, crs=4326, index=labels))

    def _edited(self, labels, *edits, key="segment_id"):
        """Three lines labelled by *labels*, edited, stored and read back."""
        table = self._kept(_edit(self._table(labels), list(edits), key=key))
        # The labels are no column of their own beside the rows'.
        assert sorted(table.columns) == ["geometry", "kind", "segment_id"]
        return table

    def _line(self, feature_id, **values):
        return {"op": "add", "id": feature_id, "geometry": {"type": "LineString", "coordinates": [[3, 0], [4, 0]]}, "values": values}

    @pytest.mark.parametrize("edits, streets, kinds", [
        pytest.param([{"op": "set", "ids": [2], "column": "street", "value": "Fir"}],
                     ["Ash", "Fir", "Oak"], ["path", "path", "steps"], id="set"),
        pytest.param([{"op": "set", "ids": [2], "column": "street", "value": None}],
                     ["Ash", None, "Oak"], ["path", "path", "steps"], id="set to no value"),
        pytest.param([{"op": "set", "where": "street == 'Ash'", "column": "kind", "value": "lane"}],
                     ["Ash", "Elm", "Oak"], ["lane", "path", "steps"], id="a condition"),
        pytest.param([{"op": "set", "ids": [1], "column": "street", "value": "Fir"}, {"op": "remove", "where": "street == 'Fir'"}],
                     ["Elm", "Oak"], ["path", "steps"], id="a condition on what an edit wrote"),
        pytest.param([{"op": "set", "ids": [1, 2, 3], "column": "street", "value": "Fir"}, {"op": "remove", "ids": [3]},
                      {"op": "restore", "ids": [2, 3]}],
                     ["Fir", "Elm", "Oak"], ["path", "path", "steps"], id="restore"),
        pytest.param([{"op": "expr", "ids": [1], "column": "kind", "value": "street"}],
                     ["Ash", "Elm", "Oak"], ["Ash", "path", "steps"], id="an expression from it"),
        pytest.param([{"op": "expr", "where": "street != 'Ash'", "column": "street", "value": "kind"}],
                     ["Ash", "path", "steps"], ["path", "path", "steps"], id="an expression into it"),
        pytest.param([{"op": "add_column", "column": "street", "value": "Fir"}],
                     ["Ash", "Elm", "Oak"], ["path", "path", "steps"], id="add_column, which fills only what is empty"),
    ])
    def test_every_edit_reads_and_writes_the_street(self, edits, streets, kinds, workspace):
        table = self._edited(STREETS, *edits)
        pd.testing.assert_index_equal(table.index, pd.Index(streets, name="street"))
        assert table["kind"].tolist() == kinds

    def test_an_added_line_takes_its_street_and_the_edits_after_it_find_it_by_it(self, workspace):
        table = self._edited(
            STREETS, self._line(4, street="Elm", kind="path"), self._line(5, street="Fir", kind="path"),
            {"op": "set", "where": "street == 'Elm'", "column": "kind", "value": "lane"},
            {"op": "set", "ids": [5], "column": "street", "value": "Yew"},
        )
        pd.testing.assert_index_equal(table.index, pd.Index(["Ash", "Elm", "Oak", "Elm", "Yew"], name="street"))
        assert table["kind"].tolist() == ["path", "lane", "steps", "lane", "path"]

    @pytest.mark.parametrize("labels, split, rest", [
        pytest.param(STREETS, "Elm", "new-1", id="texts"),
        pytest.param(pd.Index([4, 7, 9], name="fid"), 7, 10, id="numbers"),
    ])
    def test_the_label_identifies_the_lines_and_split_cuts_one_in_two(self, labels, split, rest, workspace):
        """What Split writes when the page identifies the lines by their label:
        the first part of the line, and the rest under an id no line has."""
        first = {"type": "LineString", "coordinates": [[1, 0], [1.5, 0]]}
        table = self._edited(
            labels, {"op": "geometry", "ids": [split], "geometry": first},
            {"op": "add", "id": rest, "geometry": {"type": "LineString", "coordinates": [[1.5, 0], [2, 0]]},
             "values": {"segment_id": 2, "kind": "path"}},
            {"op": "remove", "ids": [labels[0]]}, key=labels.name,
        )
        pd.testing.assert_index_equal(table.index, pd.Index([*labels[1:], rest], name=labels.name))
        assert table["segment_id"].tolist() == [2, 3, 2]
        assert table.geometry.length.tolist() == [0.5, 1.0, 0.5]

    def test_each_of_two_named_levels_is_a_column(self, workspace):
        labels = pd.MultiIndex.from_tuples([("Ash", 1), ("Ash", 2), ("Elm", 1)], names=["street", "block"])
        table = self._edited(
            labels, {"op": "set", "where": "street == 'Ash' and block == 2", "column": "block", "value": 3},
            {"op": "set", "ids": [3], "column": "street", "value": "Fir"}, self._line(4, street="Oak", block=1, kind="path"),
        )
        held = pd.MultiIndex.from_tuples([("Ash", 1), ("Ash", 3), ("Fir", 1), ("Oak", 1)], names=["street", "block"])
        pd.testing.assert_index_equal(table.index, held)

    @pytest.mark.parametrize("labels, value, held", [
        pytest.param(pd.Index([4, 7, 9], name="fid"), 12, pd.Index([4, 12, 9], name="fid"), id="numbers"),
        pytest.param(pd.Index([0.5, 1.5, 2.5], name="km"), 3.25, pd.Index([0.5, 3.25, 2.5], name="km"), id="lengths"),
        pytest.param(pd.Index([True, False, True], name="open"), True, pd.Index([True, True, True], name="open"), id="yes and no"),
        pytest.param(pd.DatetimeIndex(DAYS, name="day"), "2024-06-09T00:00:00", pd.DatetimeIndex([DAYS[0], "2024-06-09", DAYS[2]], name="day"),
                     id="times"),
        pytest.param(pd.Index([datetime.date.fromisoformat(day) for day in DAYS], name="day"), "2024-06-09",
                     pd.Index([datetime.date(2024, 5, 1), datetime.date(2024, 6, 9), datetime.date(2024, 5, 3)], name="day"), id="dates"),
        pytest.param(pd.CategoricalIndex(["Ash", "Elm", "Oak"], name="street"), "Oak",
                     pd.CategoricalIndex(["Ash", "Oak", "Oak"], categories=["Ash", "Elm", "Oak"], name="street"), id="a category"),
        pytest.param(pd.CategoricalIndex(["Ash", "Elm", "Oak"], name="street"), "Fir", pd.Index(["Ash", "Fir", "Oak"], name="street"),
                     id="a text beside a category's"),
    ])
    def test_a_label_set_is_read_as_the_others_are_and_they_keep_their_type(self, labels, value, held, workspace):
        table = self._edited(labels, {"op": "set", "ids": [2], "column": labels.name, "value": value})
        pd.testing.assert_index_equal(table.index, held)

    @pytest.mark.parametrize("ids, rest", [([2], "1 row keeps its label."), ([2, 3], "2 rows keep their labels.")])
    def test_a_value_of_another_kind_leaves_the_label_and_a_line_says_so(self, ids, rest, workspace, capsys):
        """A number among texts stops the save of a geo table."""
        table = self._edited(STREETS, {"op": "set", "ids": ids, "column": "street", "value": 5})
        pd.testing.assert_index_equal(table.index, STREETS)
        said = [line for line in capsys.readouterr().out.splitlines() if "labels its rows" in line]
        assert said == [f"Map Editor: the input labels its rows by street, and 5 does not read as one; {rest}"]

    def test_a_number_written_on_an_added_line_stays_when_another_line_has_it(self, workspace, capsys):
        """Only the number an add brings, which Split copies from the line it
        cuts, gives way to the next."""
        table = self._edited(
            pd.Index([4, 7, 9], name="fid"), self._line(4, kind="path"), {"op": "set", "ids": [4], "column": "fid", "value": 7},
        )
        pd.testing.assert_index_equal(table.index, pd.Index([4, 7, 9, 7], name="fid"))
        assert "labels its rows" not in capsys.readouterr().out

    @pytest.mark.parametrize("labels", [
        pytest.param(pd.RangeIndex(3), id="row numbers"),
        pytest.param(pd.RangeIndex(3, name="fid"), id="row numbers with a name, which the page does not show"),
        pytest.param(pd.Index(["Ash", "Elm", "Oak"]), id="texts with no name"),
        pytest.param(pd.Index(["Ash", "Elm", "Oak"], name="kind"), id="texts named as a column"),
    ])
    def test_labels_the_page_shows_by_no_name_of_their_own_stay_as_they_are(self, labels, workspace):
        table = self._edited(
            labels, {"op": "set", "where": "kind == 'path'", "column": "kind", "value": "lane"}, {"op": "remove", "ids": [3]},
        )
        pd.testing.assert_index_equal(table.index, labels[:2])
        assert table["kind"].tolist() == ["lane", "lane"]
        with pytest.raises(ValueError, match="the input has no column fid. Its columns are segment_id, kind, geometry."):
            _edit(self._table(labels), [{"op": "remove", "ids": [1]}], key="fid")

    def test_a_table_among_several_keeps_its_streets_as_properties(self, workspace):
        """Several circles are handed on as layers of GeoJSON, which has no row
        labels: the edited table's and the one no edit names."""
        edits = [{"op": "set", "layer": "input_0", "where": "street == 'Elm'", "column": "street", "value": "Fir"}]
        out = _edit([self._table(STREETS), self._table(STREETS)], edits, key="segment_id", by_input=True)
        streets = [[feature["properties"]["street"] for feature in layer["data"]["features"]] for layer in out["data"]]
        assert streets == [["Ash", "Fir", "Oak"], ["Ash", "Elm", "Oak"]]


class ExecAppliesTheEditsTestCase(unittest.TestCase):
    """``/exec``, as a play or a run sends it: the input is an Autark node's
    stored output, read in process, and the output a new artifact."""

    def setUp(self):
        from utk_curio.sandbox.app import app
        from utk_curio.sandbox.util.db import init_db, release_connection

        self.client = app.test_client()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {
            "CURIO_LAUNCH_CWD": self._tmp.name,
            "CURIO_SHARED_DATA": "./.curio/data/",
            "CURIO_ISOLATION": "off",
        })
        env.start()
        self.addCleanup(env.stop)
        (Path(self._tmp.name) / ".curio" / "data").mkdir(parents=True, exist_ok=True)
        release_connection()
        self.addCleanup(release_connection)
        init_db()

    def _run(self, value, code=None):
        from utk_curio.sandbox.util import parsers

        art_id = parsers.save_to_duckdb(value, node_id="whatif-data", session_id="s1")
        code = code or json.loads(CASES.read_text(encoding="utf-8"))["cases"][1]["code"]
        response = self.client.post("/exec", json={
            "code": textwrap.indent(code, "    "),
            "file_path": art_id,
            "nodeType": "curio.builtin/edit-features",
            "dataType": "dict",
            "session_id": "s1",
        })
        self.assertEqual(response.status_code, 200, response.data)
        body = response.get_json()
        self.assertTrue(body["output"]["path"], body)
        return body, parsers.load_from_duckdb(body["output"]["path"], session_id="s1")

    def test_an_autark_data_nodes_layers_are_edited_into_the_envelope_an_autark_node_stores(self):
        body, out = self._run(_records())
        self.assertEqual(body["output"]["dataType"], "dict")
        self.assertEqual([item["layerName"] for item in out["data"]], ["table_osm_roads", "table_osm_buildings"])
        self.assertEqual(_ids(out["data"][1]["data"]), [2])

    def test_an_autark_compute_nodes_envelope_keeps_its_layer_names(self):
        # In process its layers reach the code as tables, named as Curio names
        # a frame; the step hands them on under those names.
        body, out = self._run(_wrapper())
        self.assertEqual(body["output"]["dataType"], "dict")
        self.assertEqual(
            [(item["layerName"], item["layerType"]) for item in out["data"]],
            [("table_osm_roads", "roads"), ("table_osm_buildings", "buildings")],
        )
        self.assertEqual(_ids(out["data"][1]["data"]), [2])
        stdout = "\n".join(body.get("stdout") or [])
        self.assertIn("features matched on building_id: 3 removed.", stdout)

    def test_a_table_with_a_split_line_stores_its_dates_as_dates(self):
        # The code Split writes: the line's first part, then the rest with its
        # values, the day it was inspected as the text the browser holds.
        sidewalks = gpd.GeoDataFrame(
            {"segment_id": [101, 102], "f_type": ["sidewalk", "crosswalk"], "inspected": pd.to_datetime(["2024-05-01", "2023-08-15"])},
            geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (10, 5)])],
            crs=3395,
        )
        body, out = self._run(sidewalks, code=(
            "return curio_edit_features(input_0, [\n"
            '    {"op": "geometry", "ids": [101], "geometry": {"type": "LineString", "coordinates": [[0, 0], [4, 0]]}, "label": "Split 101"},\n'
            '    {"op": "add", "id": 103, "geometry": {"type": "LineString", "coordinates": [[4, 0], [10, 0]]}, '
            '"values": {"f_type": "sidewalk", "inspected": "2024-05-01T00:00:00"}, "label": "Split 101"},\n'
            '], key="segment_id")\n'
        ))
        self.assertEqual(body["output"]["dataType"], "geodataframe")
        self.assertEqual(out["segment_id"].tolist(), [101, 102, 103])
        # What a node below asks of a column of dates; text has no year.
        self.assertEqual(out["inspected"].dt.year.tolist(), [2024, 2023, 2024])

    def test_a_tables_dates_filled_and_set_are_stored_as_dates(self):
        sidewalks = gpd.GeoDataFrame(
            {
                "segment_id": [101, 102, 103],
                "inspected": pd.to_datetime(["2024-05-01", None, "2023-08-15"]),
                "repaired": [datetime.date(2024, 5, 1), datetime.date(2023, 8, 15), None],
            },
            geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (10, 5)]), LineString([(10, 5), (0, 5)])],
            crs=3395,
        )
        _, out = self._run(sidewalks, code=(
            "return curio_edit_features(input_0, [\n"
            '    {"op": "add_column", "column": "inspected", "value": "2022-01-31"},\n'
            '    {"op": "set", "ids": [102], "column": "repaired", "value": "2022-02-01"},\n'
            '], key="segment_id")\n'
        ))
        # What a node below asks of a column of dates; text has no year.
        self.assertEqual(out["inspected"].dt.year.tolist(), [2024, 2022, 2023])
        self.assertEqual(out["repaired"].tolist(), [datetime.date(2024, 5, 1), datetime.date(2022, 2, 1), None])

    def test_a_table_dissolved_by_street_stores_a_split_line_on_its_street(self):
        # The street is the table's row labels, which the browser holds as a
        # column, so Split sends the line's street with the rest of the line.
        streets = gpd.GeoDataFrame(
            {"street": ["Ash", "Ash", "Elm"], "segment_id": [101, 102, 103]},
            geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (20, 0)]), LineString([(20, 0), (20, 5)])],
            crs=3395,
        ).dissolve(by="street")
        body, out = self._run(streets, code=(
            "return curio_edit_features(input_0, [\n"
            '    {"op": "geometry", "ids": [103], "geometry": {"type": "LineString", "coordinates": [[20, 0], [20, 2]]}, "label": "Split 103"},\n'
            '    {"op": "add", "id": 104, "geometry": {"type": "LineString", "coordinates": [[20, 2], [20, 5]]}, '
            '"values": {"street": "Elm"}, "label": "Split 103"},\n'
            '], key="segment_id")\n'
        ))
        self.assertEqual(body["output"]["dataType"], "geodataframe")
        self.assertEqual(out["segment_id"].tolist(), [101, 103, 104])
        # What a node below asks for the street of each line.
        self.assertEqual(out.reset_index()["street"].tolist(), ["Ash", "Elm", "Elm"])

    def test_a_table_dissolved_by_street_is_edited_by_its_streets(self):
        # Dissolved with no other column, so the page identifies the lines by their street.
        streets = gpd.GeoDataFrame(
            {"street": ["Ash", "Ash", "Elm", "Oak"]},
            geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (20, 0)]), LineString([(20, 0), (20, 5)]), LineString([(20, 5), (0, 5)])],
            crs=3395,
        ).dissolve(by="street")
        body, out = self._run(streets, code=(
            "return curio_edit_features(input_0, [\n"
            '    {"op": "remove", "ids": ["Ash"]},\n'
            '    {"op": "set", "where": "street == \'Oak\'", "column": "street", "value": "Oak Street"},\n'
            '], key="street")\n'
        ))
        self.assertEqual(body["output"]["dataType"], "geodataframe")
        self.assertEqual(out.reset_index()["street"].tolist(), ["Elm", "Oak Street"])
        self.assertEqual(list(out.columns), ["geometry"])
        self.assertIn("features matched on street: 1 removed, 1 changed.", "\n".join(body.get("stdout") or []))


def test_an_autark_layer_reaching_python_keeps_its_name_and_type():
    from utk_curio.sandbox.app.worker import _resolve_outputs_elem

    envelope = {"dataType": "geodataframe", "data": _buildings(), "layerName": "table_osm_buildings", "layerType": "buildings"}
    frame = _resolve_outputs_elem(envelope)
    assert isinstance(frame, gpd.GeoDataFrame)
    assert frame.metadata == {"name": "table_osm_buildings", "layerType": "buildings"}
    # A frame that names itself keeps its own name.
    fc = _buildings()
    fc["metadata"] = {"name": "own"}
    named = _resolve_outputs_elem({"dataType": "geodataframe", "data": fc, "layerName": "table_osm_buildings"})
    assert named.metadata == {"name": "own"}
    # A table without a layer name is left as parseInput reads it.
    plain = _resolve_outputs_elem({"dataType": "geodataframe", "data": _buildings()})
    assert getattr(plain, "metadata", None) is None
