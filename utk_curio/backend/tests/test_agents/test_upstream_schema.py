"""dev/127: what a node's inputs actually contain.

The owner's failing node had to join two frames and was told neither's columns
as its own upstream was a node with no code (then a Merge Flow, gone with #662),
which is written but never executed, so dev/118's list of "upstreams that
passed" was EMPTY. These tests pin both halves of the fix: the summary of a
preview, and the walk that looks through a node with no output of its own (a
pool) in the order its circles are read.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.agents.application.solve import session
from utk_curio.backend.app.agents.domain import upstream_schema as us

BOUNDARIES = {
    "dataType": "geodataframe",
    "data": {
        "type": "FeatureCollection",
        "features": [
            {"properties": {"area_numbe": "35", "community": "DOUGLAS",
                            "shape_area": "46004621.1"},
             "geometry": {"type": "MultiPolygon"}},
            {"properties": {"area_numbe": "36", "community": "OAKLAND",
                            "shape_area": "16913961.0"},
             "geometry": {"type": "MultiPolygon"}},
        ],
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
    },
}
POPULATION = {
    "dataType": "dataframe",
    "data": {
        "GEOID": [1, 2],
        "community_area_name": ["Rogers Park", "West Ridge"],
        "TOT_POP": [54991, 71942],
    },
    "totalRows": 77,
}


class TestSummarize:
    def test_a_dataframe_yields_its_columns_dtypes_and_shape(self):
        s = us.summarize(POPULATION)
        assert s["kind"] == "table"
        assert [c["name"] for c in s["columns"]] == [
            "GEOID", "community_area_name", "TOT_POP",
        ]
        assert [c["dtype"] for c in s["columns"]] == ["int", "str", "int"]
        assert s["rowCount"] == 77  # the TOTAL, not the preview's two rows
        assert s["sampleRows"][0]["community_area_name"] == "Rogers Park"

    def test_a_geodataframe_yields_its_properties_geometry_and_crs(self):
        s = us.summarize(BOUNDARIES)
        assert s["kind"] == "geotable"
        names = [c["name"] for c in s["columns"]]
        assert names[-1] == "geometry"
        assert "community" in names and "area_numbe" in names
        assert s["crs"].endswith("EPSG::4326")
        assert s["sampleRows"][0]["geometry"] == "<MultiPolygon>"

    def test_a_geodataframes_row_count_is_its_total_when_the_preview_gives_one(self):
        # A preview holds a few features; its totalRows is the table's rows,
        # as a dataframe's is. Without one, the features are counted.
        assert us.summarize({**BOUNDARIES, "totalRows": 77})["rowCount"] == 77
        assert us.summarize(BOUNDARIES)["rowCount"] == 2
        assert us.summarize({**BOUNDARIES, "totalRows": True})["rowCount"] == 2

    def test_several_inputs_are_summarized_part_by_part_in_order(self):
        # This is what a pool with several inputs hands on, in circle order,
        # and what a node's one circle then holds as a list.
        s = us.summarize({"dataType": "outputs", "data": [BOUNDARIES, POPULATION]})
        assert s["kind"] == "parts"
        assert [p["kind"] for p in s["parts"]] == ["geotable", "table"]

    def test_each_table_of_a_tuple_or_a_list_has_the_rows_its_own_preview_says(self):
        # A preview cuts each of them to its first rows, and marks each.
        for kind in ("outputs", "list"):
            cut = {"dataType": kind, "data": [{**BOUNDARIES, "totalRows": 40_000}, POPULATION]}
            assert [p["rowCount"] for p in us.summarize(cut)["parts"]] == [40_000, 77], kind

    def test_a_list_is_described_up_to_as_many_parts_as_an_input_contract_lists(self):
        # The Merge Flow's five-input cap is gone (#662): a node takes as many
        # inputs as its circles, and the description stops where the input
        # contract's slot table does.
        from utk_curio.backend.app.agents.domain.input_contract import MAX_SLOTS

        assert us.MAX_PARTS == MAX_SLOTS
        parts = [POPULATION] * (MAX_SLOTS + 2)
        s = us.summarize({"dataType": "outputs", "data": parts})
        assert len(s["parts"]) == MAX_SLOTS
        assert len(us.summarize({"dataType": "outputs", "data": [POPULATION] * 6})["parts"]) == 6

    def test_a_list_of_texts_is_told_by_its_first_texts_and_how_many_it_holds(self):
        """An agent picks a menu's choice by the text itself, so each is whole,
        and one that holds a saved key of the asker's is not shown."""
        key = "not-a-real-key-0042"

        def listed(*texts):
            return {"dataType": "list", "data": [{"dataType": "str", "data": text} for text in texts]}

        blocks = [f"block {n}" for n in range(us.MAX_TEXTS + 10)]
        assert us.summarize(listed(*blocks)) == {
            "kind": "list", "texts": blocks[:us.MAX_TEXTS], "count": us.MAX_TEXTS + 10,
        }
        long = "x" * (2 * us.MAX_VALUE_CHARS)
        shown = us.summarize(listed(*[long] * us.MAX_TEXTS))["texts"]
        assert set(shown) == {long} and len(long) * len(shown) <= us.TRIED_ROWS_CHARS
        assert key not in str(us.summarize(listed("all of them", key), {"weather": key}))
        # A list that holds another value is told by what each is, as before.
        mixed = {"dataType": "list", "data": [*listed("a")["data"], {"dataType": "int", "data": 2}]}
        assert us.summarize(mixed) == {"kind": "parts", "parts": [{"kind": "str"}, {"kind": "int"}]}

    def test_a_lists_texts_are_left_out_where_a_tables_rows_are(self):
        """An answer that is too long keeps the first few. An input's slot and
        a check that everyone in the dataflow reads keep how many there are."""
        from utk_curio.backend.app.agents.application.dataflow_tries import _without_rows
        from utk_curio.backend.app.agents.domain.input_contract import _trim_schema

        texts = {"kind": "list", "texts": ["a", "b", "c", "d"], "count": 4}
        assert us.with_fewer_rows([{"output": texts}]) == [{"output": {**texts, "texts": ["a", "b", "c"]}}]
        assert _trim_schema(texts) == {"kind": "list", "count": 4}
        read = {"kind": "parts", "parts": [dict(texts)]}
        _without_rows(read)
        assert read == {"kind": "parts", "parts": [{"kind": "list", "count": 4}]}

    def test_an_unknown_shape_says_only_what_it_is(self):
        assert us.summarize({"dataType": "raster", "data": "x.tif"}) == {"kind": "raster"}
        assert us.summarize({"dataType": "", "data": None}) is None
        assert us.summarize("nope") is None
        assert us.summarize(None) is None

    def test_the_bounds_hold(self):
        wide = {"dataType": "dataframe",
                "data": {f"c{i}": [i] for i in range(us.MAX_COLUMNS + 20)}}
        s = us.summarize(wide)
        assert len(s["columns"]) == us.MAX_COLUMNS
        assert s["columnsElided"] == 20
        long_value = {"dataType": "dataframe", "data": {"c": ["x" * 500]}}
        assert len(us.summarize(long_value)["sampleRows"][0]["c"]) <= us.MAX_VALUE_CHARS + 1
        many_rows = {"dataType": "dataframe", "data": {"c": list(range(50))}}
        assert len(us.summarize(many_rows)["sampleRows"]) == us.MAX_SAMPLE_ROWS

    def test_describe_is_one_line(self):
        assert us.describe(us.summarize(POPULATION)) == (
            "table · 77 rows · GEOID, community_area_name, TOT_POP"
        )
        assert " | " in us.describe(
            us.summarize({"dataType": "outputs", "data": [BOUNDARIES, POPULATION]})
        )
        assert us.describe(None) == ""


def _dict_of(**values) -> dict:
    """What the sandbox answers for a dict that holds tables, each value in an envelope."""
    return {"dataType": "dict", "data": values}


class TestADictOfTables:
    """A whole build's step returned nine frames in a dict, and the builder of
    the node below was told ``{"kind": "dict"}`` and guessed their names."""

    def test_each_table_is_told_by_its_key_with_its_columns_and_first_rows(self):
        s = us.summarize(_dict_of(areas=BOUNDARIES, people=POPULATION, year={"dataType": "int", "data": 2020}))
        areas, people, year = s["parts"]
        assert (s["kind"], year) == ("dict", {"key": "year", "kind": "int"})
        assert (areas["key"], areas["kind"], areas["crs"]) == ("areas", "geotable", "urn:ogc:def:crs:EPSG::4326")
        assert areas["sampleRows"][0]["community"] == "DOUGLAS"
        assert (people["key"], people["rowCount"]) == ("people", 77)
        assert [c["name"] for c in people["columns"]] == ["GEOID", "community_area_name", "TOT_POP"]
        # An input's slot names the columns too, and repeats no row.
        from utk_curio.backend.app.agents.domain.input_contract import _trim_schema

        slot = _trim_schema(s)["parts"][1]
        assert slot["columns"] == people["columns"] and "sampleRows" not in slot
        assert us.describe(s).startswith("geotable · 2 rows · area_numbe") and " | table · 77 rows · " in us.describe(s)

    def test_a_dict_of_plain_values_says_only_what_it_is(self):
        for plain in ({}, {"year": 2020, "of": {"wards": 50}}, {"type": "FeatureCollection", "features": []}):
            assert us.summarize({"dataType": "dict", "data": plain}) == {"kind": "dict"}, plain

    def test_it_stops_at_as_many_as_a_list_does_and_says_how_many_it_leaves_out(self):
        nine = {f"polygons_{at}": BOUNDARIES for at in range(us.MAX_PARTS + 1)}
        for cut in (us.summarize(_dict_of(**nine)), us.summarize({"dataType": "list", "data": list(nine.values())})):
            assert (len(cut["parts"]), cut["partsElided"]) == (us.MAX_PARTS, 1)
        assert "partsElided" not in us.summarize(_dict_of(areas=BOUNDARIES))

    def test_a_key_that_holds_a_saved_key_is_told_without_it(self):
        key = "not-a-real-key-0042"
        s = us.summarize(_dict_of(**{f"areas_{key}": BOUNDARIES, key: POPULATION}), {"weather": key})
        assert len(s["parts"]) == 2 and key not in str(s), s

    def test_every_column_that_is_there_is_known_to_a_documents_check(self):
        outlines = {"dataType": "dataframe", "data": {"geometry": ["POINT (0 0)"]}}
        pooled = {"dataType": "outputs", "data": [_dict_of(areas=BOUNDARIES, people=POPULATION), outlines]}
        for held in (_dict_of(areas=BOUNDARIES, people=POPULATION), pooled):
            rows = [{"schema": us.summarize(held)}]
            assert us.columns_of(rows) == ["area_numbe", "community", "shape_area", "geometry", "GEOID",
                                           "community_area_name", "TOT_POP"]
        # One of them is a text in another table, which no geometry fills.
        assert us.geometry_columns_of([{"schema": us.summarize(_dict_of(areas=BOUNDARIES))}]) == ["geometry"]
        assert us.geometry_columns_of(rows) == []

    def test_an_input_told_in_part_leaves_the_columns_unknown(self):
        """A check is given no names then, and refuses none: the column may be
        the one left out."""
        wide = {"dataType": "dataframe", "data": {f"c{i}": [i] for i in range(us.MAX_COLUMNS + 1)}}
        ninth = _dict_of(**{f"t{at}": POPULATION for at in range(us.MAX_PARTS)}, last=BOUNDARIES)
        for schema in (us.summarize(wide), us.summarize(ninth), us.summarize(_dict_of(wide=wide)), None):
            rows = [{"schema": us.summarize(POPULATION)}, {"schema": schema}]
            assert (us.columns_of(rows), us.geometry_columns_of(rows)) == ([], []), schema


class TestTheWalkThroughAPool:
    """The owner's graph shape with a node of no output between: two loaders
    on a pool's circles, the pool into the analysis. (Their Merge Flow left
    with #662; a pool is the node with no code that is left.)"""

    SPEC = {
        "dataflow": {
            "nodes": [
                {"id": "b", "type": "curio.builtin/data-loading", "goal": "Boundaries"},
                {"id": "p", "type": "curio.builtin/data-loading", "goal": "Population"},
                {"id": "m", "type": "curio.builtin/data-pool", "goal": "Pool"},
                {"id": "a", "type": "curio.builtin/python-computation", "goal": "Density"},
            ],
            "edges": [
                {"id": "e0", "source": "b", "target": "m", "targetHandle": "in"},
                {"id": "e1", "source": "p", "target": "m", "targetHandle": "in_1"},
                {"id": "e2", "source": "m", "target": "a", "targetHandle": "in"},
            ],
        }
    }
    #: The owner's graph as it is now: both loaders straight into the
    #: analysis, one circle each; listed and named against circle order.
    DIRECT_SPEC = {
        "dataflow": {
            "nodes": [
                {"id": "b", "type": "curio.builtin/data-loading", "goal": "Boundaries"},
                {"id": "p", "type": "curio.builtin/data-loading", "goal": "Population"},
                {"id": "a", "type": "curio.builtin/python-computation", "goal": "Density"},
            ],
            "edges": [
                {"id": "e0", "source": "p", "target": "a", "targetHandle": "in_1"},
                {"id": "e1", "source": "b", "target": "a", "targetHandle": "in"},
            ],
        }
    }

    def _wave_outputs(self):
        return {
            "b": {"nodeId": "b", "goal": "Boundaries", "outputDataType": "geodataframe",
                  "wave": 1, "output": {"path": "art-b", "dataType": "geodataframe"}},
            "p": {"nodeId": "p", "goal": "Population", "outputDataType": "dataframe",
                  "wave": 1, "output": {"path": "art-p", "dataType": "dataframe"}},
        }

    def test_it_looks_through_the_pool_in_list_order(self):
        rows = session._upstream_outputs_for(self.SPEC, "a", self._wave_outputs())
        # dev/118 returned [] here: the pool holds no output of its own.
        assert [r["nodeId"] for r in rows] == ["b", "p"]
        # Both reach the node's one circle as a list: input_0[0], input_0[1].
        assert [(r["circle"], r["argIndex"]) for r in rows] == [(0, 0), (0, 1)]

    def test_a_node_with_several_circles_reads_them_in_circle_order(self):
        rows = session._upstream_outputs_for(self.DIRECT_SPEC, "a", self._wave_outputs())
        assert [r["nodeId"] for r in rows] == ["b", "p"]
        # Each is its own circle's input, input_0 and input_1.
        assert [r["circle"] for r in rows] == [0, 1]
        assert all("argIndex" not in r for r in rows)

    def test_each_row_carries_the_columns_its_frame_holds(self):
        previews = {"art-b": BOUNDARIES, "art-p": POPULATION}
        asked: list[str] = []

        def _schema(artifact_id):
            asked.append(artifact_id)
            return us.summarize(previews[artifact_id])

        rows = session._upstream_outputs_for(
            self.SPEC, "a", self._wave_outputs(), schema_fn=_schema,
        )
        assert asked == ["art-b", "art-p"]
        assert rows[0]["schema"]["kind"] == "geotable"
        assert "community" in [c["name"] for c in rows[0]["schema"]["columns"]]
        assert "community_area_name" in [c["name"] for c in rows[1]["schema"]["columns"]]
        # The artifact itself never rides into a prompt — only its description.
        assert all("output" not in row for row in rows)

    def test_a_schema_that_cannot_be_read_leaves_the_row_without_one(self):
        rows = session._upstream_outputs_for(
            self.SPEC, "a", self._wave_outputs(),
            schema_fn=lambda _a: (_ for _ in ()).throw(RuntimeError("sandbox down")),
        )
        assert [r["nodeId"] for r in rows] == ["b", "p"]
        assert all("schema" not in row for row in rows)

    def test_a_direct_upstream_needs_no_arg_index(self):
        spec = {"dataflow": {
            "nodes": [{"id": "b", "type": "curio.builtin/data-loading", "goal": "Boundaries"},
                      {"id": "a", "type": "curio.builtin/python-computation", "goal": "D"}],
            "edges": [{"id": "e", "source": "b", "target": "a", "targetHandle": "in"}],
        }}
        rows = session._upstream_outputs_for(spec, "a", self._wave_outputs())
        assert [r["nodeId"] for r in rows] == ["b"]
        assert "argIndex" not in rows[0]
        assert rows[0]["circle"] == 0

    @pytest.mark.parametrize("kind, content", [
        ("curio.builtin/autk-grammar", {"compute": [{"dataRef": "input_0", "outputColumnName": "sky"}]}),
        ("curio.builtin/autk-grammar", {"data": [{"type": "geojson", "outputTableName": "parks"}]}),
        ("curio.builtin/python-computation", "return input_0.assign(sky=1)"),
    ], ids=["a-gpu-pass", "a-load", "code"])
    def test_a_node_that_makes_its_own_tables_and_has_not_run_here_says_nothing_of_them(self, kind, content):
        """What it reads is no input of the node below it: a chart of the
        column ``sky`` was refused, as the loader's rows hold none."""
        spec = {"dataflow": {
            "nodes": [{"id": "b", "type": "curio.builtin/data-loading", "goal": "Boundaries"},
                      {"id": "m", "type": kind, "goal": "Sky",
                       "content": content if isinstance(content, str) else json.dumps(content)},
                      {"id": "a", "type": "curio.builtin/vis-vega", "goal": "Chart"}],
            "edges": [{"id": "e0", "source": "b", "target": "m", "targetHandle": "in"},
                      {"id": "e1", "source": "m", "target": "a", "targetHandle": "in"}],
        }}
        rows = session._upstream_outputs_for(
            spec, "a", self._wave_outputs(), schema_fn=lambda _artifact: us.summarize(BOUNDARIES))
        assert rows == [{"nodeId": "m", "circle": 0}]
        assert us.columns_of(rows) == []

    def test_the_walk_is_depth_bounded(self):
        # A chain of pools longer than the bound resolves nothing rather than
        # walking forever.
        nodes = [{"id": "src", "type": "curio.builtin/data-loading", "goal": "S"}]
        edges = []
        prev = "src"
        for i in range(_DEEP := budgets.UPSTREAM_WALK_MAX_DEPTH + 3):
            nodes.append({"id": f"m{i}", "type": "curio.builtin/data-pool", "goal": f"M{i}"})
            edges.append({"id": f"e{i}", "source": prev, "target": f"m{i}",
                          "targetHandle": "in"})
            prev = f"m{i}"
        nodes.append({"id": "a", "type": "curio.builtin/python-computation", "goal": "A"})
        edges.append({"id": "ez", "source": prev, "target": "a", "targetHandle": "in"})
        wave = {"src": {"nodeId": "src", "goal": "S", "outputDataType": "dataframe",
                        "wave": 1, "output": {"path": "art-s"}}}
        rows = session._upstream_outputs_for(
            {"dataflow": {"nodes": nodes, "edges": edges}}, "a", wave,
        )
        assert rows == []

    def test_no_recorded_outputs_is_still_an_empty_list(self):
        assert session._upstream_outputs_for(self.SPEC, "a", {}) == []


class TestTheSchemaReachesTheChildOnEveryRound:
    """The inputs are what the report turned on: three rounds guessed a join
    key because nothing described the frames. A correction that still cannot
    see them would only guess again."""

    def test_generation_and_every_correction_carry_it(self, app, tmp_curio):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import (
            CA,
            _Exec,
            _rounds,
        )

        rows = [
            {"nodeId": "b", "goal": "Boundaries", "outputDataType": "geodataframe",
             "circle": 0, "schema": us.summarize(BOUNDARIES)},
            {"nodeId": "p", "goal": "Population", "outputDataType": "dataframe",
             "circle": 1, "schema": us.summarize(POPULATION)},
        ]
        node = {"id": "a", "type": CA, "goal": "Calculate Density", "content": ""}
        exec_fn = _Exec(fail_markers=("bad",))
        events, outcome, inputs = _rounds(
            app, node, replies=["bad1()", "bad2()", "bad3()"], exec_fn=exec_fn,
            extra_inputs={"upstreamOutputs": rows},
        )
        assert len(inputs) >= 2, "at least one correction ran"
        for frame in inputs:
            got = frame["upstreamOutputs"]
            assert [r["circle"] for r in got] == [0, 1]
            assert "community" in [c["name"] for c in got[0]["schema"]["columns"]]
            assert "community_area_name" in [c["name"] for c in got[1]["schema"]["columns"]]
        # And the correction still gets what failed, as before.
        assert inputs[1]["previousAttempt"] == "bad1()"
