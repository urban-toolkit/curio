"""dev/128: the shape of a node's inputs, stated and enforced.

The owner's dataflow is the specification: two loaders fed a merge, and the
code generated for the node after it read the merge's list of inputs as one
frame until the owner indexed it by hand. The graph below is theirs, from
dataflow `623b6620`, with the Merge Flow gone (#662): both loaders feed the
analysis node straight, each on its own input circle, which its code reads as
``input_0`` and ``input_1``. Through a pool, the node's one circle holds both
as a list, and that is where reading the list as a frame is refused.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.domain import input_contract as ic

MULTI_INPUT_SPEC = {
    "dataflow": {
        "nodes": [
            {"id": "b", "type": "curio.builtin/data-loading",
             "goal": "Chicago Community Boundaries"},
            {"id": "p", "type": "curio.builtin/data-loading", "goal": "Population Data"},
            {"id": "a", "type": "curio.builtin/python-computation",
             "goal": "Calculate Density"},
        ],
        # Listed and named against circle order on purpose: circle "in" (0)
        # is the boundaries, circle "in_1" the population.
        "edges": [
            {"id": "e0", "source": "p", "target": "a", "targetHandle": "in_1"},
            {"id": "e1", "source": "b", "target": "a", "targetHandle": "in"},
        ],
    }
}

# The owner's own code, before their edit: the list on the node's one circle
# read as a frame.
LIST_AS_A_FRAME = """import geopandas as gpd

gdf = input_0

if gdf.crs is None:
    gdf = gdf.set_crs("EPSG:4326")

gdf = gdf.to_crs(3395)
return gdf
"""


class TestArgShape:
    def test_a_node_with_several_inputs_reads_each_in_circle_order(self):
        shape = ic.arg_shape(MULTI_INPUT_SPEC, "a")
        assert shape["kind"] == ic.KIND_SEVERAL
        assert shape["length"] == 2
        assert "via" not in shape  # the node's own circles, no node between
        assert [s["circle"] for s in shape["slots"]] == [0, 1]
        assert [s["goal"] for s in shape["slots"]] == [
            "Chicago Community Boundaries", "Population Data",
        ]
        # The slot's type is named unambiguously — the child's own inputs carry
        # a "nodeType" for the node being generated.
        assert shape["slots"][0]["upstreamNodeType"] == "curio.builtin/data-loading"
        assert shape["slots"][0]["upstreamNodeId"] == "b"
        # Neither key shadows the child's own inputs for the node being made.
        assert all("nodeType" not in slot and "nodeId" not in slot for slot in shape["slots"])

    def test_one_connected_circle_passes_the_value_not_a_list(self):
        # The runner's own rule, the mirror bug a naive "it can take several
        # inputs, so index it" would introduce: a growing node with ONE edge
        # gets that value, even when the edge sits on circle "in_1".
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [{"id": "e0", "source": "p", "target": "a", "targetHandle": "in_1"}],
        }}
        shape = ic.arg_shape(spec, "a")
        assert shape["kind"] == ic.KIND_SINGLE
        assert shape["goal"] == "Population Data"

    def test_a_node_with_no_code_and_one_input_passes_the_value_through(self):
        # What the single-input Merge did, a pool does: the node after it gets
        # the one value it forwards, named by the node that made it.
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"] + [
                {"id": "pool", "type": "curio.builtin/data-pool", "goal": "Pool"},
            ],
            "edges": [
                {"id": "e0", "source": "b", "target": "pool", "targetHandle": "in"},
                {"id": "e1", "source": "pool", "target": "a", "targetHandle": "in"},
            ],
        }}
        shape = ic.arg_shape(spec, "a")
        assert shape["kind"] == ic.KIND_SINGLE
        assert shape["goal"] == "Chicago Community Boundaries"
        assert shape["upstreamNodeId"] == "b"

    def test_a_code_upstream_is_a_single_value(self):
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [{"id": "e", "source": "b", "target": "a", "targetHandle": "in"}],
        }}
        assert ic.arg_shape(spec, "a")["kind"] == ic.KIND_SINGLE

    def test_no_upstream_is_none(self):
        assert ic.arg_shape(MULTI_INPUT_SPEC, "b")["kind"] == ic.KIND_NONE
        assert ic.arg_shape(None, "a")["kind"] == ic.KIND_NONE

    def test_it_looks_through_a_pool_with_several_inputs_to_the_node(self):
        # Both loaders on the pool's circles, the pool into the node: the node
        # gets the pool's list, in the pool's circle order.
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"] + [
                {"id": "pool", "type": "curio.builtin/data-pool", "goal": "Pool"},
            ],
            "edges": [
                {"id": "e0", "source": "p", "target": "pool", "targetHandle": "in_1"},
                {"id": "e1", "source": "b", "target": "pool", "targetHandle": "in"},
                {"id": "e2", "source": "pool", "target": "a", "targetHandle": "in"},
            ],
        }}
        shape = ic.arg_shape(spec, "a")
        assert shape["kind"] == ic.KIND_GATHERED and shape["length"] == 2
        assert shape["via"] == "pool"
        assert [s["upstreamNodeId"] for s in shape["slots"]] == ["b", "p"]
        # The node has one input, the pool's list: its items are read by index.
        assert [s["argIndex"] for s in shape["slots"]] == [0, 1]
        assert [s["chip"] for s in shape["slots"]] == ["[!! input_0 !!][0]", "[!! input_0 !!][1]"]

    def test_a_slot_is_read_by_the_chip_of_its_circle_not_its_position(self):
        # A plan can wire circles with a gap (`in`, `in_3`). The chip names the
        # circle, so the second input is `[!! input_3 !!]`, which runs as
        # input_3; `[!! input_1 !!]` would name a circle with no edge.
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [
                {"id": "e0", "source": "p", "target": "a", "targetHandle": "in_3"},
                {"id": "e1", "source": "b", "target": "a", "targetHandle": "in"},
            ],
        }}
        shape = ic.arg_shape(spec, "a")
        assert shape["circles"] == [0, 3]
        assert [(s["circle"], s["chip"]) for s in shape["slots"]] == [
            (0, "[!! input_0 !!]"), (3, "[!! input_3 !!]"),
        ]
        # Each upstream is named as its header names it: two Data Loading
        # nodes with no title, told apart by a short id.
        assert "[!! input_3 !!] = Data Loading (p)" in ic.describe(shape)
        # Each circle holds one value, so any of its attributes may be read.
        assert ic.check("gdf = [!! input_3 !!]\nreturn gdf.crs", shape) is None
        assert ic.check("pop = [!! input_3 !!]\nreturn input_0.crs", shape) is None

    def test_one_input_on_a_later_circle_is_read_by_that_circles_chip(self):
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [{"id": "e0", "source": "p", "target": "a", "targetHandle": "in_1"}],
        }}
        assert ic.describe(ic.arg_shape(spec, "a")) == (
            "[!! input_1 !!] IS the value Data Loading returned"
        )

    def test_describe_reads_as_a_sentence(self):
        line = ic.describe(ic.arg_shape(MULTI_INPUT_SPEC, "a"))
        assert line.startswith("2 inputs, one per circle: ")
        assert "[!! input_0 !!] = Data Loading (b)" in line
        assert "[!! input_1 !!] = Data Loading (p)" in line
        gathered = ic.describe(ic.arg_shape(POOL_SPEC, "a"))
        assert gathered.startswith("input_0 is a list of 2 inputs: ")
        assert "[!! input_0 !!][1] = Data Loading (p)" in gathered
        single = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [{"id": "e", "source": "b", "target": "a", "targetHandle": "in"}],
        }}
        assert ic.describe(ic.arg_shape(single, "a")) == (
            "[!! input_0 !!] IS the value Data Loading returned"
        )
        assert ic.describe(ic.arg_shape(MULTI_INPUT_SPEC, "b")) == "this node has no input"
        assert ic.describe(None) == ""


POOL_SPEC = {"dataflow": {
    "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"] + [
        {"id": "pool", "type": "curio.builtin/data-pool", "goal": "Pool"},
    ],
    "edges": [
        {"id": "e0", "source": "p", "target": "pool", "targetHandle": "in_1"},
        {"id": "e1", "source": "b", "target": "pool", "targetHandle": "in"},
        {"id": "e2", "source": "pool", "target": "a", "targetHandle": "in"},
    ],
}}


#: An OpenStreetMap load of two layers, and what a document does beside it.
LOAD = {"data": [{"type": "osm", "outputTableName": "table_osm", "pbfFileUrl": "loop.osm.pbf",
                  "autoLoadLayers": {"layers": ["roads", "parks"]}}]}
DRAWS = {"map": {"layerRefs": [{"dataRef": "table_osm_roads"}]}}
COMPUTES = {"compute": [{"dataRef": "input_0", "attributes": {"h": "height"}, "outputColumnName": "twice",
                         "wgslFunction": "return h * 2.0;"}]}


def _below_autark(document: dict, *, pool: bool = False, both: bool = False) -> dict:
    """A Python node below the Autark node ``city`` of *document*, whose input
    is the loader ``b``; with *pool* through a Data Pool, and with *both* that
    pool gathers ``p`` too."""
    last = "pool" if pool else "a"
    return {"dataflow": {
        "nodes": POOL_SPEC["dataflow"]["nodes"] + [
            {"id": "city", "type": "curio.builtin/autk-grammar", "goal": "City", "content": json.dumps(document)}],
        "edges": [
            {"id": "e0", "source": "b", "target": "city", "targetHandle": "in"},
            {"id": "e1", "source": "city", "target": last, "targetHandle": "in"},
            *([{"id": "e2", "source": "pool", "target": "a", "targetHandle": "in"}] if pool else []),
            *([{"id": "e3", "source": "p", "target": "pool", "targetHandle": "in_1"}] if both else []),
        ],
    }}


class TestBelowAnAutarkNode:
    """The step below an OpenStreetMap load was told it has no input: the walk
    looked through the load, as through a pool, and nothing feeds a load."""

    @pytest.mark.parametrize("pool", [False, True], ids=["straight", "through-a-pool"])
    @pytest.mark.parametrize("document", [LOAD, {**LOAD, **DRAWS}], ids=["loads", "loads-and-draws"])
    def test_what_it_loads_is_the_input_and_its_layers_are_named(self, document, pool):
        shape = ic.arg_shape(_below_autark(document, pool=pool), "a")
        assert (shape["kind"], shape["upstreamNodeId"], shape["chip"]) == ("single", "city", "[!! input_0 !!]")
        if document is LOAD:
            assert shape["layers"] == ["table_osm_parks", "table_osm_roads"]
        # A map below it that draws an input by its number is not told it has none.
        assert ic.input_names(shape) is None

    def test_what_it_computes_is_the_input_and_never_what_it_computed_on(self):
        shape = ic.arg_shape(_below_autark(COMPUTES), "a")
        assert (shape["kind"], shape["upstreamNodeId"]) == ("single", "city")
        assert "layers" not in shape, "no document says what the loader above it returns"

    def test_each_item_a_pool_gathers_names_its_own_layers(self):
        first, second = ic.arg_shape(_below_autark(LOAD, pool=True, both=True), "a")["slots"]
        assert (first["upstreamNodeId"], first["layers"]) == ("city", ["table_osm_parks", "table_osm_roads"])
        assert second["upstreamNodeId"] == "p" and "layers" not in second

    @pytest.mark.parametrize("document", [DRAWS, {}], ids=["draws", "unwritten"])
    def test_a_map_that_only_draws_hands_on_its_input(self, document):
        """A guard: it is looked through, as a chart is."""
        assert ic.arg_shape(_below_autark(document), "a")["upstreamNodeId"] == "b"


class TestTheKinds:
    """A node reads each input circle as its own variable, ``input_k``. Its
    inputs are ``single`` (one circle), ``several`` (several circles, one value
    each) or ``gathered`` (one circle that a pool hands several edges' values
    on, as a list). ``list``, the kind of the one input variable a node once
    had, is refused."""

    def test_the_kinds_are_single_several_gathered_and_none(self):
        assert (ic.KIND_SINGLE, ic.KIND_SEVERAL, ic.KIND_GATHERED, ic.KIND_NONE) == (
            "single", "several", "gathered", "none",
        )
        assert ic.KINDS == ("single", "several", "gathered", "none")

    def test_several_circles_are_several_each_read_by_its_own_name(self):
        shape = ic.arg_shape(MULTI_INPUT_SPEC, "a")
        assert shape["kind"] == "several"
        assert shape["circles"] == [0, 1]
        assert [(s["circle"], s["chip"], s["goal"]) for s in shape["slots"]] == [
            (0, "[!! input_0 !!]", "Chicago Community Boundaries"),
            (1, "[!! input_1 !!]", "Population Data"),
        ]
        assert "via" not in shape
        assert all("argIndex" not in s for s in shape["slots"])
        assert ic.describe(shape) == (
            "2 inputs, one per circle: [!! input_0 !!] = Data Loading (b); "
            "[!! input_1 !!] = Data Loading (p)"
        )

    def test_one_circle_is_single(self):
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [{"id": "e0", "source": "p", "target": "a", "targetHandle": "in_1"}],
        }}
        shape = ic.arg_shape(spec, "a")
        assert shape["kind"] == "single"
        assert ic.describe(shape) == "[!! input_1 !!] IS the value Data Loading returned"

    def test_a_pool_of_several_on_one_circle_is_gathered(self):
        shape = ic.arg_shape(POOL_SPEC, "a")
        assert shape["kind"] == "gathered"
        assert shape["via"] == "pool" and shape["length"] == 2
        assert [s["chip"] for s in shape["slots"]] == ["[!! input_0 !!][0]", "[!! input_0 !!][1]"]
        assert ic.describe(shape).startswith("input_0 is a list of 2 inputs: [!! input_0 !!][0] = ")

    def test_several_inputs_read_by_name_are_never_refused(self):
        shape = ic.arg_shape(MULTI_INPUT_SPEC, "a")
        for code in (
            "gdf = input_0\nreturn gdf.to_crs(3395)",
            "return input_1.merge(input_0, on=[!! input_0.community !!])",
            "gdf = [!! input_0 !!]\nreturn gdf.crs",
        ):
            assert ic.check(code, shape) is None, code

    def test_an_attribute_of_a_gathered_list_is_refused(self):
        shape = ic.arg_shape(POOL_SPEC, "a")
        assert ic.check("gdf = input_0\nreturn gdf.crs", shape) == {"attribute": "crs", "name": "gdf", "line": 2}
        assert ic.check("gdf = [!! input_0 !!]\nreturn gdf.crs", shape)["attribute"] == "crs"
        assert ic.check("return input_0[1].crs", shape) is None
        text = ic.refusal_text(shape, ic.check("return input_0.crs", shape))
        assert "`input_0` is a LIST of them" in text
        assert "[!! input_0 !!][0] = Data Loading (b)" in text
        assert "arg" not in text

    def test_list_is_refused(self):
        listed = {"kind": "list", "length": 2, "circles": [0], "slots": []}
        for read in (
            lambda: ic.check("return input_0.crs", listed),
            lambda: ic.describe(listed),
            lambda: ic.refusal_text(listed, {"attribute": "crs", "name": "input_0", "line": 1}),
            lambda: ic.with_schemas(listed, TestWithSchemas.ROWS),
            lambda: ic.input_names(listed),
        ):
            try:
                read()
            except ValueError as refused:
                assert '"several"' in str(refused) and '"gathered"' in str(refused), refused
            else:
                raise AssertionError("an input contract of kind list was not refused")


class TestWithSchemas:
    ROWS = [
        {"nodeId": "b", "schema": {"kind": "geotable", "rowCount": 77,
                                   "columns": [{"name": "community"}, {"name": "geometry"}],
                                   "sampleRows": [{"community": "DOUGLAS"}]}},
        {"nodeId": "p", "schema": {"kind": "table", "rowCount": 77,
                                   "columns": [{"name": "GEOID"}, {"name": "TOT_POP"}]}},
    ]

    def test_slots_gain_their_columns_and_drop_the_sample(self):
        shape = ic.with_schemas(ic.arg_shape(MULTI_INPUT_SPEC, "a"), self.ROWS)
        assert [c["name"] for c in shape["slots"][0]["schema"]["columns"]] == [
            "community", "geometry",
        ]
        # One copy of the sample rows is enough — they ride upstreamOutputs.
        assert "sampleRows" not in shape["slots"][0]["schema"]
        assert "TOT_POP" in [c["name"] for c in shape["slots"][1]["schema"]["columns"]]

    def test_a_slot_whose_upstream_has_not_run_keeps_its_goal_alone(self):
        shape = ic.with_schemas(ic.arg_shape(MULTI_INPUT_SPEC, "a"), [self.ROWS[0]])
        assert "schema" in shape["slots"][0]
        assert "schema" not in shape["slots"][1]

    def test_no_rows_changes_nothing(self):
        shape = ic.arg_shape(MULTI_INPUT_SPEC, "a")
        assert ic.with_schemas(shape, None) == shape
        assert ic.with_schemas(shape, []) == shape


class TestInputNames:
    """The names an Autark document reads the inputs by, with which the
    document check tells a map that it names an input the node lacks: only
    those the shape says for certain, or None."""

    def _one_input(self, schema: dict | None, handle: str = "in") -> list[str] | None:
        """The names of a node with one input, on *handle*, of *schema*."""
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [{"id": "e", "source": "b", "target": "a", "targetHandle": handle}],
        }}
        rows = [{"nodeId": "b", "schema": schema}] if schema else []
        return ic.input_names(ic.with_schemas(ic.arg_shape(spec, "a"), rows))

    def test_each_of_several_circles_has_a_name(self):
        assert ic.input_names(ic.arg_shape(MULTI_INPUT_SPEC, "a")) == ["input_0", "input_1"]

    def test_more_circles_than_a_shape_describes_all_have_names(self):
        count = ic.MAX_SLOTS + 2
        feeds = [f"n{at}" for at in range(count)]
        spec = {"dataflow": {
            "nodes": [{"id": name, "type": "curio.builtin/data-loading"} for name in [*feeds, "a"]],
            "edges": [{"id": f"e{at}", "source": name, "target": "a", "targetHandle": f"in_{at}" if at else "in"}
                      for at, name in enumerate(feeds)],
        }}
        assert ic.input_names(ic.arg_shape(spec, "a")) == [f"input_{at}" for at in range(count)]

    def test_one_input_that_is_one_table_or_one_raster_is_input_0(self):
        for kind in ("table", "geotable", "raster"):
            assert self._one_input({"kind": kind}) == ["input_0"], kind

    def test_one_input_whose_tables_are_not_known_says_no_names(self):
        # A tuple's second table is input_1, and a node that has not run says nothing of its output.
        for schema in (None, {"kind": "parts", "parts": [{"kind": "table"}, {"kind": "raster"}]}, {"kind": "dict"}):
            assert self._one_input(schema) is None, schema

    def test_a_circle_past_an_empty_one_says_no_names(self):
        # Its chip is [!! input_1 !!] or [!! input_3 !!], and its name in the document input_0 or input_1.
        assert self._one_input({"kind": "table"}, handle="in_1") is None
        spec = {"dataflow": {
            "nodes": MULTI_INPUT_SPEC["dataflow"]["nodes"],
            "edges": [{"id": "e0", "source": "p", "target": "a", "targetHandle": "in_3"},
                      {"id": "e1", "source": "b", "target": "a", "targetHandle": "in"}],
        }}
        assert ic.input_names(ic.arg_shape(spec, "a")) is None

    def test_a_list_on_one_circle_says_no_names(self):
        assert ic.input_names(ic.with_schemas(ic.arg_shape(POOL_SPEC, "a"), TestWithSchemas.ROWS)) is None

    def test_a_node_with_no_input_has_no_name(self):
        assert ic.input_names(ic.arg_shape(MULTI_INPUT_SPEC, "b")) == []
        assert ic.input_names(None) is None


class TestCheck:
    """Only a gathered input is judged: its one circle holds a list."""

    def _shape(self):
        return ic.arg_shape(POOL_SPEC, "a")

    def test_the_owners_code_is_refused_and_the_refusal_names_the_slots(self):
        violation = ic.check(LIST_AS_A_FRAME, self._shape())
        assert violation == {"attribute": "crs", "name": "gdf", "line": 5}
        text = ic.refusal_text(ic.with_schemas(self._shape(), TestWithSchemas.ROWS), violation)
        assert text.startswith(
            "input contract refused: 2 inputs reach this node on one circle, so `input_0` is a LIST "
            "of them in order: "
        )
        assert "[!! input_0 !!][0] = Data Loading (b)" in text
        assert "[!! input_0 !!][1] = Data Loading (p)" in text
        assert "community" in text  # the columns of the slot it should have used
        assert "Your code used `gdf.crs (line 5)`: a list has no attribute 'crs'" in text
        assert "Read the input you need by its index ([!! input_0 !!][0], [!! input_0 !!][1], ...)" in text
        assert "`input_0` alone is the list itself" in text
        assert "merge" not in text.lower()

    def test_direct_attribute_access_on_the_list_is_refused(self):
        for code in ("return input_0.crs", "x = input_0.merge(y)", "print(input_0.columns)"):
            assert ic.check(code, self._shape()), code

    def test_legitimate_list_uses_are_never_refused(self):
        for code in (
            "gdf = input_0[0]\nreturn gdf.to_crs(3395)",
            "return input_0[0].crs",  # an attribute of a SUBSCRIPT
            "for frame in input_0:\n    print(frame.shape)",
            "return len(input_0)",
            "import pandas as pd\nreturn pd.concat(input_0)",
            "return input_0",
            "a, b = input_0\nreturn a.merge(b)",
        ):
            assert ic.check(code, self._shape()) is None, code

    def test_a_single_or_several_shape_refuses_nothing(self):
        single = {"kind": ic.KIND_SINGLE, "nodeId": "b", "goal": "Boundaries"}
        assert ic.check("return input_0.crs", single) is None
        assert ic.check("return input_0[0]", single) is None
        several = ic.arg_shape(MULTI_INPUT_SPEC, "a")
        assert ic.check(LIST_AS_A_FRAME, several) is None
        assert ic.check("return input_1.merge(input_0)", several) is None

    def test_a_rebound_name_is_still_the_list(self):
        code = "gdf = input_0\nother = gdf\nreturn other.to_crs(3395)"
        assert ic.check(code, self._shape())["attribute"] == "to_crs"

    def test_a_name_bound_to_a_slot_is_not_the_list(self):
        code = "gdf = input_0[1]\nreturn gdf.to_crs(3395)"
        assert ic.check(code, self._shape()) is None

    def test_a_syntax_error_is_not_this_gates_business(self):
        assert ic.check("def broken(:\n  pass", self._shape()) is None

    def test_code_without_the_input_cannot_violate_a_contract_about_it(self):
        assert ic.check("import pandas as pd\nreturn pd.DataFrame()", self._shape()) is None
        assert ic.check("", self._shape()) is None
        assert ic.check(None, self._shape()) is None

    def test_code_reading_its_slots_through_chips_is_never_refused(self):
        # The way the prompts teach it: each slot's chip reads one item of the
        # list, an attribute of a SUBSCRIPT.
        for code in (
            "gdf = [!! input_0 !!][0]\nif gdf.crs is None:\n    gdf = gdf.set_crs(4326)\nreturn gdf",
            "return [!! input_0 !!][1].merge([!! input_0 !!][0], on='community')",
            "frames = [[!! input_0 !!][0], [!! input_0 !!][1]]\nreturn len(input_0), frames[0].crs",
        ):
            assert ic.check(code, self._shape()) is None, code

    def test_chips_do_not_hide_an_attribute_of_the_list(self):
        # The code is judged as it runs: chips resolved, it still parses, and
        # `input_0.crs` beside them is the owner's mistake again.
        code = "first = [!! input_0 !!][0]\npop = [!! input_0 !!][1]\nreturn input_0.crs"
        assert ic.check(code, self._shape()) == {"attribute": "crs", "name": "input_0", "line": 3}
        rebound = "frames = input_0\nfirst = [!! input_0 !!][0]\nreturn frames.to_crs(3395)"
        assert ic.check(rebound, self._shape())["attribute"] == "to_crs"
        through_its_chip = "gdf = [!! input_0 !!]\nreturn gdf.crs"
        assert ic.check(through_its_chip, self._shape()) == {"attribute": "crs", "name": "gdf", "line": 2}

    def test_widget_references_do_not_turn_the_gate_off(self):
        # #662: a widget or selection tag is a value when the node runs. Left in
        # place, the code did not parse and the gate let the list's `.crs` through.
        code = "factor = [!! factor !!]\npicked = [!! selection picked !!]\nreturn input_0.crs"
        assert ic.check(code, self._shape()) == {"attribute": "crs", "name": "input_0", "line": 3}
        fine = "gdf = [!! input_0 !!][0]\ngdf['h'] = gdf['h'] * [!! factor !!]\nreturn gdf"
        assert ic.check(fine, self._shape()) is None


class TestTheGateInTheLoop:
    """dev/128: the refusal happens BEFORE the sandbox, and the correction is
    the model's — the owner's sequence, mechanised."""

    SPEC = {
        "dataflow": {
            "name": "wf", "task": "compare neighborhoods",
            "nodes": [
                {"id": "b", "type": "curio.builtin/data-loading", "goal": "Boundaries",
                 "content": "return 1"},
                {"id": "p", "type": "curio.builtin/data-loading", "goal": "Population",
                 "content": "return 2"},
                {"id": "pool", "type": "curio.builtin/data-pool", "goal": "Pool", "content": ""},
                {"id": "t", "type": "curio.builtin/python-computation", "goal": "Densities",
                 "content": ""},
            ],
            # Both loaders into a pool, the pool into the node: the node's one
            # circle holds both, as a list.
            "edges": [
                {"id": "u1", "source": "b", "target": "pool", "targetHandle": "in"},
                {"id": "u2", "source": "p", "target": "pool", "targetHandle": "in_1"},
                {"id": "u3", "source": "pool", "target": "t", "targetHandle": "in"},
            ],
        }
    }

    def _rounds(self, app, **kw):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        node = self.SPEC["dataflow"]["nodes"][3]
        return _rounds(app, node, exec_fn=kw.pop("exec_fn", None) or _Exec(),
                       spec=self.SPEC, **kw)

    def test_a_list_read_as_a_frame_is_refused_without_running_and_the_fix_passes(self, app, tmp_curio):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec

        exec_fn = _Exec()
        events, outcome, inputs = self._rounds(
            app,
            replies=[LIST_AS_A_FRAME, "gdf = [!! input_0 !!][0]\nreturn gdf.to_crs(3395)"],
            exec_fn=exec_fn,
        )
        assert outcome["verdict"] == "pass"
        kinds = [a["kind"] for a in outcome["attempts"]]
        assert kinds == ["input-contract", "executed"]
        # Round 1 never reached the sandbox: the refusal is free. (The slice's
        # two upstream loaders run, as they always do — what must not appear is
        # the refused candidate.)
        ran = [c["code"] for c in exec_fn.calls]
        assert not any("set_crs" in code for code in ran), ran
        assert sum("to_crs(3395)" in code for code in ran) == 1
        # The fix read the first item through its slot's chip, and ran as input_0[0].
        assert any("gdf = input_0[0]" in code for code in ran), ran
        assert not any("[!! input" in code for code in ran), ran
        # The refused round kept its code, so the trail shows the list, then the chip.
        assert outcome["attempts"][0]["code"].startswith("import geopandas")
        # And the correction was told exactly what was wrong.
        error = inputs[1]["validationError"]
        assert "2 inputs reach this node on one circle, so `input_0` is a LIST of them in order" in error
        assert "[!! input_0 !!][0] = Data Loading (b)" in error
        assert "[!! input_0 !!][1] = Data Loading (p)" in error

    def test_the_contract_rides_the_first_generation_and_every_correction(self, app, tmp_curio):
        events, outcome, inputs = self._rounds(
            app, replies=[LIST_AS_A_FRAME, "gdf = [!! input_0 !!][0]\nreturn gdf"],
        )
        assert len(inputs) == 2
        for frame in inputs:
            contract = frame["inputContract"]
            assert contract["kind"] == "gathered" and contract["length"] == 2
            assert [s["argIndex"] for s in contract["slots"]] == [0, 1]
            assert [s["goal"] for s in contract["slots"]] == ["Boundaries", "Population"]

    def test_a_node_with_several_circles_reads_each_and_is_never_gated(self, app, tmp_curio):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        nodes = [n for n in self.SPEC["dataflow"]["nodes"] if n["id"] != "pool"]
        spec = {"dataflow": {
            "name": "wf", "task": "compare neighborhoods", "nodes": nodes,
            # Both loaders straight into the node, one circle each (#662).
            "edges": [
                {"id": "u1", "source": "b", "target": "t", "targetHandle": "in"},
                {"id": "u2", "source": "p", "target": "t", "targetHandle": "in_1"},
            ],
        }}
        events, outcome, inputs = _rounds(
            app, nodes[2], replies=["return input_0.merge(input_1)"], exec_fn=_Exec(), spec=spec,
        )
        assert outcome["verdict"] == "pass"
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"]
        contract = inputs[0]["inputContract"]
        assert contract["kind"] == "several" and contract["circles"] == [0, 1]
        assert [s["chip"] for s in contract["slots"]] == ["[!! input_0 !!]", "[!! input_1 !!]"]

    def test_a_node_with_a_single_upstream_is_never_gated(self, app, tmp_curio):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        spec = {"dataflow": {
            "name": "wf", "task": "t",
            "nodes": [
                {"id": "b", "type": "curio.builtin/data-loading", "goal": "B", "content": "return 1"},
                {"id": "t", "type": "curio.builtin/python-computation", "goal": "T", "content": ""},
            ],
            "edges": [{"id": "e", "source": "b", "target": "t", "targetHandle": "in"}],
        }}
        exec_fn = _Exec()
        events, outcome, inputs = _rounds(
            app, spec["dataflow"]["nodes"][1], replies=["return input_0.describe()"],
            exec_fn=exec_fn, spec=spec,
        )
        assert outcome["verdict"] == "pass"
        assert [a["kind"] for a in outcome["attempts"]] == ["executed"]
        assert inputs[0]["inputContract"]["kind"] == "single"

    def test_a_loader_gets_no_contract_at_all(self, app, tmp_curio):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        spec = {"dataflow": {"name": "wf", "task": "t", "nodes": [
            {"id": "b", "type": "curio.builtin/data-loading", "goal": "B", "content": ""},
        ], "edges": []}}
        events, outcome, inputs = _rounds(
            app, spec["dataflow"]["nodes"][0], replies=["return 1"], exec_fn=_Exec(), spec=spec,
        )
        assert "inputContract" not in inputs[0]
