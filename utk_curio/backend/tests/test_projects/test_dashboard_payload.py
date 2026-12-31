"""What travels inside a standalone dashboard page, and what must not.

A dashboard served as a finished HTML document carries its rows with it, so two
questions have to be answered before the page is built: whose rows, and how many
of them. Both are easy to get wrong quietly.

Whose: a dataflow saved under ``--save-node-outputs`` has an output for every
node it ran. Embedding all of them would put rows from nodes the dashboard never
shows into a page handed out by link. Only the nodes feeding a pinned tile
travel, which is the same walk the frontend does when it decides whose outputs to
save in the first place, but for what only a code node's controls are fed: that
is saved, for the runs they start, and stays off the page, which draws none of
it.

How many: the limit is a refusal. A page that silently falls back to fetching
what would not fit is a page that looks standalone and is not, and the owner
finds out when somebody opens it somewhere the server cannot be reached.
"""
import base64
import json
import re
from pathlib import Path

import pytest

from utk_curio.backend.app.projects.dashboard_payload import (
    DashboardCannotBeStandaloneError,
    DashboardTooLargeError,
    build_dashboard_payload,
    dashboard_source_node_ids,
)
from utk_curio.backend.app.projects.schemas import OutputRef


RENDER_SPEC = json.dumps({"map": {"layerRefs": []}})
COMPUTE_SPEC = json.dumps({"compute": [{"shader": "x"}]})
DATA_SPEC = json.dumps({"data": [{"type": "osm"}]})
#: A map that also loads data, and one that also runs a pass over its input:
#: each hands on the tables it makes, as a data node and a compute step do.
DRAW_AND_LOAD_SPEC = json.dumps({"data": [{"type": "osm"}], "map": {"layerRefs": [{"dataRef": "table_osm_roads"}]}})
DRAW_AND_COMPUTE_SPEC = json.dumps({
    "compute": [{"dataRef": "input_0", "outputTableName": "sky", "shader": "x"}],
    "map": {"layerRefs": [{"dataRef": "sky"}]},
})


def node(node_id, node_type, code=None, **fields):
    """A node as a dataflow saved from the canvas holds it (``TrillGenerator``):
    the template id as ``type``, the code as ``content``, and
    ``dashboardPinned`` and the tile geometry on the node itself (#693)."""
    saved = {"id": node_id, "type": node_type, **fields}
    if code is not None:
        saved["content"] = code
    return saved


def edge(source, target, circle=None):
    """An edge, which ends on circle *circle* of its target when one is given."""
    drawn = {"id": f"{source}-{target}", "source": source, "target": target}
    if circle is not None:
        drawn["targetHandle"] = "in" if circle == 0 else f"in_{circle}"
    return drawn


def spec_of(nodes, edges=()):
    return {"dataflow": {"nodes": list(nodes), "edges": list(edges)}}


def envelope(rows=1):
    return {"dataType": "dataframe", "data": {"a": list(range(rows))}, "schema": {"a": "int64"}}


def refs(*pairs):
    return [
        OutputRef(node_id=node_id, filename=filename, data_type="dataframe")
        for node_id, filename in pairs
    ]


# ---------------------------------------------------------------------------
# Whose outputs travel
# ---------------------------------------------------------------------------

SOURCES = json.loads(
    (Path(__file__).resolve().parents[3] / "frontend" / "urban-workflows" / "src" / "utils" / "dashboardSources.cases.json")
    .read_text(encoding="utf-8")
)["cases"]


class TestWhichOutputsAreNeeded:
    @pytest.mark.parametrize("case", SOURCES, ids=lambda case: case["name"])
    def test_the_page_holds_what_its_tiles_draw_and_a_pin_saves_what_reaches_it(self, case):
        """The cases the canvas runs too (``dashboardLayout.test.ts``). They
        differ in the inputs of a code node pinned for its controls."""
        from utk_curio.backend.app.execution.save_policy import saved_source_node_ids

        spec = spec_of(case["nodes"], case["edges"])

        assert dashboard_source_node_ids(spec) == set(case["page"])
        assert saved_source_node_ids(spec) == set(case["saved"])

    def test_a_pinned_chart_needs_the_node_that_produced_its_rows(self):
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "chart")],
        )

        assert dashboard_source_node_ids(spec) == {"py"}

    def test_it_walks_through_a_pool_rather_than_stopping_at_it(self):
        # A Data Pool re-derives its rows from whatever reaches it, so its own
        # output is not what the tile needs.
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("pool", "curio.builtin/data-pool"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "pool"), edge("pool", "chart")],
        )

        assert dashboard_source_node_ids(spec) == {"py"}

    def test_a_pinned_simple_view_of_several_inputs_needs_each_node_that_feeds_it(self):
        # Simple View shows several inputs, a tab each, as a Data Pool does
        # (komar41's #1329, case 7): the page needs the rows of every one.
        from utk_curio.backend.app.projects.dashboard_payload import passes_through

        view = node("view", "curio.builtin/vis-simple", dashboardPinned=True)
        spec = spec_of(
            [
                node("trees", "curio.builtin/python-computation"),
                node("stations", "curio.builtin/python-computation"),
                view,
            ],
            [edge("trees", "view"), edge("stations", "view")],
        )

        assert passes_through(view)
        assert dashboard_source_node_ids(spec) == {"trees", "stations"}

    def test_it_stops_at_the_nearest_producer_not_the_furthest(self):
        spec = spec_of(
            [
                node("a", "curio.builtin/python-computation"),
                node("b", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("a", "b"), edge("b", "chart")],
        )

        assert dashboard_source_node_ids(spec) == {"b"}

    def test_an_autark_render_node_is_walked_through_but_a_data_node_is_not(self):
        spec = spec_of(
            [
                node("data", "curio.builtin/autk-grammar", code=DATA_SPEC),
                node("render", "curio.builtin/autk-grammar", code=RENDER_SPEC),
                node("map", "curio.builtin/autk-grammar", code=RENDER_SPEC, dashboardPinned=True),
            ],
            [edge("data", "render"), edge("render", "map")],
        )

        assert dashboard_source_node_ids(spec) == {"data"}

    def test_an_autark_render_node_with_a_chip_standing_on_its_own_is_walked_through(self):
        # A layer in its box's color through a chip written bare: no JSON until
        # the chip is resolved, and still a map, which passes its input through.
        chip_render = '{"map": {"layerRefs": [{"dataRef": "[!! input_0 !!]", "color": [!! scenario input_0 !!]}]}}'
        spec = spec_of(
            [
                node("data", "curio.builtin/autk-grammar", code=DATA_SPEC),
                node("render", "curio.builtin/autk-grammar", code=chip_render),
                node("map", "curio.builtin/autk-grammar", code=chip_render, dashboardPinned=True),
            ],
            [edge("data", "render"), edge("render", "map")],
        )

        assert dashboard_source_node_ids(spec) == {"data"}

    def test_a_map_nobody_has_written_is_walked_through_as_the_one_curio_starts_it_with_is(self):
        # The save holds no document: neither a map read from an empty editor
        # nor one with no content at all makes the rows a tile below it draws.
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("first", "curio.builtin/autk-grammar", code="", dashboardPinned=True),
                node("second", "curio.builtin/autk-grammar", dashboardPinned=True),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "first"), edge("first", "second"), edge("second", "chart")],
        )

        assert dashboard_source_node_ids(spec) == {"py"}

    def test_a_compute_node_is_a_producer(self):
        spec = spec_of(
            [
                node("compute", "curio.builtin/autk-grammar", code=COMPUTE_SPEC),
                node("map", "curio.builtin/autk-grammar", code=RENDER_SPEC, dashboardPinned=True),
            ],
            [edge("compute", "map")],
        )

        assert dashboard_source_node_ids(spec) == {"compute"}

    def test_an_autark_node_that_draws_and_computes_is_a_producer_as_a_compute_node_is(self):
        # Example 35's shape: the sky map runs its render pass over the
        # loader's layers and hands on each street's share of sky.
        from utk_curio.backend.app.projects.dashboard_payload import passes_through

        sky = node("sky", "curio.builtin/autk-grammar", code=DRAW_AND_COMPUTE_SPEC)
        spec = spec_of(
            [
                node("data", "curio.builtin/autk-grammar", code=DATA_SPEC),
                sky,
                node("map", "curio.builtin/autk-grammar", code=RENDER_SPEC, dashboardPinned=True),
            ],
            [edge("data", "sky"), edge("sky", "map")],
        )

        assert not passes_through(sky)
        assert dashboard_source_node_ids(spec) == {"sky"}

    def test_an_autark_node_that_draws_and_loads_is_a_producer_as_a_data_node_is(self):
        from utk_curio.backend.app.projects.dashboard_payload import passes_through

        walk = node("walk", "curio.builtin/autk-grammar", code=DRAW_AND_LOAD_SPEC)
        spec = spec_of(
            [walk, node("chart", "curio.builtin/vis-vega", dashboardPinned=True)],
            [edge("walk", "chart")],
        )

        assert not passes_through(walk)
        assert dashboard_source_node_ids(spec) == {"walk"}

    def test_a_versioned_node_type_resolves_to_the_same_kind(self):
        # Palette-dragged nodes persist `...@1`; an unnormalised comparison used
        # to miss them and treat a pass-through as a producer.
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation@2"),
                node("pool", "curio.builtin/data-pool@1"),
                node("chart", "curio.builtin/vis-vega@1", dashboardPinned=True),
            ],
            [edge("py", "pool"), edge("pool", "chart")],
        )

        assert dashboard_source_node_ids(spec) == {"py"}

    def test_a_package_chart_that_draws_with_vega_lite_is_walked_through(self):
        # The Vega-Lite package's charts draw with the Vega-Lite node's behavior
        # (``grammarId: vega-lite``), which hands the chart's input on: a tile
        # after one reads what is above it, as after a Vega-Lite node.
        for chart_type in ("curio.vega-lite/donuts@1", "curio.vega-lite/donuts"):
            spec = spec_of(
                [
                    node("py", "curio.builtin/python-computation"),
                    node("donuts", chart_type),
                    node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
                ],
                [edge("py", "donuts"), edge("donuts", "chart")],
            )

            assert dashboard_source_node_ids(spec) == {"py"}, chart_type

    def test_a_package_node_that_draws_with_no_grammar_is_a_producer(self):
        spec = spec_of(
            [
                node("rasters", "curio.builtin/data-loading"),
                node("calc", "curio.rasterization/raster-calculator@1"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("rasters", "calc"), edge("calc", "chart")],
        )

        assert dashboard_source_node_ids(spec) == {"calc"}

    def test_a_cycle_terminates(self):
        spec = spec_of(
            [
                node("a", "curio.builtin/data-pool"),
                node("b", "curio.builtin/data-pool"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("a", "b"), edge("b", "a"), edge("b", "chart")],
        )

        assert dashboard_source_node_ids(spec) == set()

    def test_nothing_pinned_needs_nothing(self):
        spec = spec_of(
            [node("py", "curio.builtin/python-computation")],
            [],
        )

        assert dashboard_source_node_ids(spec) == set()

    def test_an_empty_spec_is_not_an_error(self):
        assert dashboard_source_node_ids({}) == set()


# ---------------------------------------------------------------------------
# Assembling the payload
# ---------------------------------------------------------------------------

class TestBuildPayload:
    def test_it_embeds_only_what_a_tile_reads(self):
        # `other` ran and was saved, but no pinned tile descends from it. Its
        # rows are somebody's data and have no business in a shared page.
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("other", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "chart")],
        )

        payload = build_dashboard_payload(
            spec=spec,
            output_refs=refs(("py", "py.parquet"), ("other", "other.parquet")),
            fetch_envelope=lambda name: envelope(),
        )

        assert set(payload.outputs) == {"py.parquet"}

    def test_a_whole_city_behind_a_code_nodes_controls_stays_off_the_page(self):
        # Its tile is a number to pick, and the node runs on the server: the
        # city is neither read for the page nor weighed against its limit.
        spec = spec_of(
            [
                node("city", "curio.builtin/python-computation"),
                node("pick", "curio.builtin/python-computation", dashboardPinned=True,
                     metadata={"widgets": [{"name": "floors", "type": "number", "default": 5}]}),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("city", "pick", 0), edge("pick", "chart", 0)],
        )
        weigh = {"city.parquet": envelope(100_000), "pick.parquet": envelope(3)}
        read = []

        payload = build_dashboard_payload(
            spec=spec,
            output_refs=refs(("city", "city.parquet"), ("pick", "pick.parquet")),
            fetch_envelope=lambda name: read.append(name) or weigh[name],
            limit_bytes=10_000,
        )

        assert set(payload.outputs) == {"pick.parquet"} and read == ["pick.parquet"]
        assert [ref["node_id"] for ref in payload.to_dict()["outputRefs"]] == ["pick"]

    def test_it_keys_outputs_by_the_filename_a_tile_looks_up(self):
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "chart")],
        )
        wire = envelope(3)

        payload = build_dashboard_payload(
            spec=spec,
            output_refs=refs(("py", "1234_abcd_output.parquet")),
            fetch_envelope=lambda name: wire,
        )

        # Verbatim: the page reads an embedded envelope through the same code
        # that reads a fetched one, so any reshaping here would be a new format.
        assert payload.outputs["1234_abcd_output.parquet"] == wire

    def test_an_output_a_tile_needs_that_cannot_be_read_refuses_the_page(self):
        # A page built without it would draw the tile empty, as if the
        # dataflow had never run (#941). Reading it again usually works, so
        # the refusal says to try again.
        from utk_curio.backend.app.projects.dashboard_payload import DashboardOutputUnreadableError

        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "chart")],
        )

        def boom(name):
            raise KeyError(name)

        with pytest.raises(DashboardOutputUnreadableError) as caught:
            build_dashboard_payload(
                spec=spec,
                output_refs=refs(("py", "gone.parquet")),
                fetch_envelope=boom,
                meta={"name": "Trips"},
            )

        assert caught.value.offenders == ["py"]
        assert caught.value.name == "Trips"
        assert "Try again" in caught.value.describe()
        assert "py" in caught.value.describe()

    def test_an_output_the_load_could_not_restore_refuses_the_page_unasked(self):
        # Listed in the manifest, but the load found no copy of it to put
        # where the sandbox reads it: there is nothing to ask the sandbox for.
        from utk_curio.backend.app.projects.dashboard_payload import DashboardOutputUnreadableError

        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "chart")],
        )
        asked = []

        def fetch(name):
            asked.append(name)
            return envelope()

        with pytest.raises(DashboardOutputUnreadableError) as caught:
            build_dashboard_payload(
                spec=spec,
                output_refs=[],
                missing_refs=refs(("py", "gone.parquet")),
                fetch_envelope=fetch,
            )

        assert caught.value.offenders == ["py"]
        assert asked == []

    def test_an_output_no_tile_needs_may_be_missing(self):
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("other", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "chart")],
        )

        payload = build_dashboard_payload(
            spec=spec,
            output_refs=refs(("py", "py.parquet")),
            missing_refs=refs(("other", "other.parquet")),
            fetch_envelope=lambda name: envelope(),
        )

        assert set(payload.outputs) == {"py.parquet"}

    def test_the_spec_travels_untouched(self):
        spec = spec_of(
            [node("chart", "curio.builtin/vis-vega", dashboardPinned=True, dashboardX=40)],
            [],
        )

        payload = build_dashboard_payload(
            spec=spec, output_refs=[], fetch_envelope=lambda name: envelope()
        )

        assert payload.spec is spec
        assert payload.to_dict()["spec"]["dataflow"]["nodes"][0]["dashboardX"] == 40


class TestATileThatFetchesItsOwnData:
    """An Autark tile can declare its own data sources and still be a render tile.

    Those sources are compiled and executed when it draws, which on a page that
    is supposed to need no server is a call to one. Refusing at build time puts
    the problem in front of the owner, who can move the data upstream; the
    alternative puts it in front of a viewer who opened the link on a train.
    """

    def _pinned_map(self, spec_text):
        return spec_of(
            [node("sh-map", "curio.builtin/autk-grammar", code=spec_text, dashboardPinned=True)],
            [],
        )

    def test_a_map_that_loads_its_own_data_is_refused(self):
        spec_text = json.dumps({"map": {"layerRefs": []}, "data": [{"type": "osm"}]})

        with pytest.raises(DashboardCannotBeStandaloneError) as caught:
            build_dashboard_payload(
                spec=self._pinned_map(spec_text),
                output_refs=[],
                fetch_envelope=lambda name: envelope(),
            )

        assert caught.value.offenders == ["sh-map"]
        assert "sh-map" in caught.value.describe()

    def test_a_map_with_a_chip_standing_on_its_own_that_loads_its_own_data_is_refused(self):
        # Its chip holds its place, so its data section is still read.
        spec_text = (
            '{"map": {"layerRefs": [{"dataRef": "table_osm_roads", "color": [!! scenario input_0 !!]}]}, '
            '"data": [{"type": "osm"}]}'
        )

        with pytest.raises(DashboardCannotBeStandaloneError) as caught:
            build_dashboard_payload(
                spec=self._pinned_map(spec_text),
                output_refs=[],
                fetch_envelope=lambda name: envelope(),
            )

        assert caught.value.offenders == ["sh-map"]

    def test_a_map_fed_from_upstream_is_fine(self):
        # The shape every Autark example uses: data and compute are their own
        # nodes, so their outputs are saved and travel with the page.
        spec_text = json.dumps({"map": {"layerRefs": []}})

        payload = build_dashboard_payload(
            spec=self._pinned_map(spec_text),
            output_refs=[],
            fetch_envelope=lambda name: envelope(),
        )

        assert payload.outputs == {}

    #: A compute step that hands on its new table alone, as Shade's nodes do.
    DROP = {"type": "drop", "dataRef": "input_0", "after": "compute"}
    PASS = {"type": "clusters", "dataRef": "input_0", "outputColumnName": "block", "outputTableName": "blocks"}

    @pytest.mark.parametrize("spec_text", [
        json.dumps({"compute": [PASS], "data": [DROP]}),
        json.dumps({"compute": [PASS], "data": [DROP], "map": {"layerRefs": [{"dataRef": "blocks"}]}}),
    ])
    def test_a_drop_that_waits_for_a_pass_loads_nothing(self, spec_text):
        payload = build_dashboard_payload(
            spec=self._pinned_map(spec_text), output_refs=[], fetch_envelope=lambda name: envelope(),
        )

        assert payload.outputs == {}

    @pytest.mark.parametrize("spec_text", [
        # A source that loads, beside such a drop.
        json.dumps({"compute": [PASS], "data": [DROP, {"type": "osm"}]}),
        # A source that waits for the pass and makes a table.
        json.dumps({"compute": [PASS], "data": [{"type": "sql", "query": "SELECT 1", "outputTableName": "one", "after": "compute"}]}),
        # A drop with no pass to wait for, and one that does not wait: the server runs both.
        json.dumps({"map": {"layerRefs": []}, "data": [DROP]}),
        json.dumps({"compute": [PASS], "data": [{"type": "drop", "dataRef": "input_0"}]}),
    ])
    def test_a_drop_the_server_runs_and_a_source_beside_a_drop_are_refused(self, spec_text):
        with pytest.raises(DashboardCannotBeStandaloneError) as caught:
            build_dashboard_payload(
                spec=self._pinned_map(spec_text), output_refs=[], fetch_envelope=lambda name: envelope(),
            )

        assert caught.value.offenders == ["sh-map"]

    def test_an_empty_data_section_is_not_a_refusal(self):
        spec_text = json.dumps({"map": {"layerRefs": []}, "data": []})

        payload = build_dashboard_payload(
            spec=self._pinned_map(spec_text),
            output_refs=[],
            fetch_envelope=lambda name: envelope(),
        )

        assert payload.outputs == {}

    @pytest.mark.parametrize("loader_spec", [DATA_SPEC, DRAW_AND_LOAD_SPEC], ids=["data-only", "draws-too"])
    def test_an_unpinned_node_with_data_sources_is_not_a_refusal(self, loader_spec):
        # It is not a tile, it is the shape the refusal tells people to move to:
        # a node upstream that loads the data, whose output is saved and
        # travels with the page. A data node, and a node that draws beside
        # what it loads, which hands on what it loads as a data node does, so
        # it is a producer too, not walked through.
        spec = spec_of(
            [
                node("loader", "curio.builtin/autk-grammar", code=loader_spec),
                node("map", "curio.builtin/autk-grammar", code=RENDER_SPEC, dashboardPinned=True),
            ],
            [edge("loader", "map")],
        )

        payload = build_dashboard_payload(
            spec=spec,
            output_refs=refs(("loader", "l.parquet")),
            fetch_envelope=lambda name: envelope(),
        )

        assert set(payload.outputs) == {"l.parquet"}


# ---------------------------------------------------------------------------
# A raster behind a pinned map
# ---------------------------------------------------------------------------

#: What ``/get`` answers for a Python node's raster: the path of its file.
RASTER_ENVELOPE = {"dataType": "raster", "data": "/srv/curio/data/r.tif"}

#: The same raster as an Autark node that loads or computes hands it on, naming
#: the output it was read from and its part there, and a layer beside it.
HANDED_ON = {**RASTER_ENVELOPE, "artifact": "scenes_output", "part": 1, "layerName": "input_1"}
LAYER = {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": []}, "layerName": "input_0"}

#: A raster's description, as the sandbox's ``X-Curio-Raster`` header carries it.
RASTER_META = {
    "width": 40, "height": 30, "count": 1, "crs": "EPSG:32616", "crsWkt": None,
    "transform": [100.0, 0.0, 447000.0, 0.0, -100.0, 4637000.0],
    "nodata": None, "dtype": "float32",
}

GEOTIFF = b"II*\x00" + bytes(range(256)) * 4


def served(geotiff=GEOTIFF):
    """What the raster reader hands back for a raster ``/raster`` served."""
    return {"status": 200, "meta": RASTER_META, "geotiff": geotiff}


def raster_map_spec():
    return spec_of(
        [
            node("py", "curio.builtin/python-computation"),
            node("map", "curio.builtin/autk-grammar", code=RENDER_SPEC, dashboardPinned=True),
        ],
        [edge("py", "map")],
    )


def raster_refs(filename="r_output", data_type="raster"):
    return [OutputRef(node_id="py", filename=filename, data_type=data_type)]


class TestARasterBehindAPinnedMap:
    """An Autark map loads a Python node's raster as the GeoTIFF ``/raster``
    serves, which a page that needs no server cannot ask for. So the page
    carries what ``/raster`` answered when it was built, beside the envelope
    ``/get`` answered, and the map reads it there."""

    def test_the_geotiff_travels_with_its_description(self):
        asked = []

        def fetch_raster(filename, part):
            asked.append((filename, part))
            return served()

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs(),
            fetch_envelope=lambda name: RASTER_ENVELOPE,
            fetch_raster=fetch_raster,
        )
        body = payload.to_dict()

        assert asked == [("r_output", None)]
        # The envelope still travels as /get answered it.
        assert body["outputs"] == {"r_output": RASTER_ENVELOPE}
        [raster] = body["rasters"]
        assert (raster["filename"], raster["part"], raster["status"]) == ("r_output", None, 200)
        assert raster["meta"] == RASTER_META
        assert base64.b64decode(raster["geotiff"]) == GEOTIFF
        # The page carries it as JSON.
        assert json.loads(json.dumps(body))["rasters"] == [raster]

    def test_each_raster_of_a_tuple_travels_under_its_place_in_it(self):
        # A tuple's raster is asked for by its part, as the map asks for it.
        envelope = {"dataType": "outputs", "data": [
            {"dataType": "dataframe", "data": {"a": [1]}},
            {"dataType": "raster", "data": "/srv/a.tif"},
            {"dataType": "raster", "data": "/srv/b.tif"},
        ]}
        asked = []

        def fetch_raster(filename, part):
            asked.append((filename, part))
            return served(GEOTIFF + bytes([part]))

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs("t_output", "outputs"),
            fetch_envelope=lambda name: envelope,
            fetch_raster=fetch_raster,
        )
        rasters = payload.to_dict()["rasters"]

        assert asked == [("t_output", 1), ("t_output", 2)]
        assert [(r["filename"], r["part"]) for r in rasters] == [("t_output", 1), ("t_output", 2)]
        assert [base64.b64decode(r["geotiff"])[-1] for r in rasters] == [1, 2]

    def test_each_raster_of_a_dict_travels_under_its_place_as_the_page_counts_it(self):
        # A dict of frames reads as a tuple of them, in the order a page reads
        # a dict's keys, whole numbers first by value (keyedFramesAsOutputs):
        # the map asks for 2020's raster as part 0 and 2021's as part 1, and
        # the sandbox serves them by that count (rasters.raster_artifact).
        envelope = {"dataType": "dict", "data": {
            "roads": {"dataType": "dataframe", "data": {"a": [1]}},
            "2021": {"dataType": "raster", "data": "/srv/b.tif"},
            "2020": {"dataType": "raster", "data": "/srv/a.tif"},
        }}
        asked = []

        def fetch_raster(filename, part):
            asked.append((filename, part))
            return served(GEOTIFF + bytes([part]))

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs("d_output", "dict"),
            fetch_envelope=lambda name: envelope,
            fetch_raster=fetch_raster,
        )
        rasters = payload.to_dict()["rasters"]

        assert asked == [("d_output", 0), ("d_output", 1)]
        assert [(r["filename"], r["part"]) for r in rasters] == [("d_output", 0), ("d_output", 1)]

    def test_each_raster_of_a_dict_of_rasters_alone_travels_under_its_place(self):
        # A dict that holds rasters alone reads as a dict holding a table does,
        # a tuple of its values (keyedFramesAsOutputs), and the map asks for
        # each raster by its place there.
        envelope = {"dataType": "dict", "data": {
            "night": {"dataType": "raster", "data": "/srv/night.tif"},
            "day": {"dataType": "raster", "data": "/srv/day.tif"},
        }}
        asked = []

        def fetch_raster(filename, part):
            asked.append((filename, part))
            return served(GEOTIFF + bytes([part]))

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs("r_output", "dict"),
            fetch_envelope=lambda name: envelope,
            fetch_raster=fetch_raster,
        )
        rasters = payload.to_dict()["rasters"]

        assert asked == [("r_output", 0), ("r_output", 1)]
        assert [(r["filename"], r["part"]) for r in rasters] == [("r_output", 0), ("r_output", 1)]

    def test_each_raster_of_a_list_travels_under_its_place_in_it(self):
        # A Python list's raster is asked for by its part too, as the map asks for it.
        envelope = {"dataType": "list", "data": [
            {"dataType": "raster", "data": "/srv/day.tif"},
            {"dataType": "int", "data": 3},
            {"dataType": "raster", "data": "/srv/night.tif"},
        ]}
        asked = []

        def fetch_raster(filename, part):
            asked.append((filename, part))
            return served(GEOTIFF + bytes([part]))

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs("l_output", "list"),
            fetch_envelope=lambda name: envelope,
            fetch_raster=fetch_raster,
        )
        rasters = payload.to_dict()["rasters"]

        assert asked == [("l_output", 0), ("l_output", 2)]
        assert [(r["filename"], r["part"]) for r in rasters] == [("l_output", 0), ("l_output", 2)]
        assert [base64.b64decode(r["geotiff"])[-1] for r in rasters] == [0, 2]

    def test_a_raster_that_travels_as_its_collection_needs_nothing_more(self):
        # A raster an Autark node handed on is its collection, inside the
        # envelope /get answered, which travels anyway.
        handed_on = {"dataType": "raster", "data": {"type": "FeatureCollection", "features": [], "grid": {}}}
        envelope = {"dataType": "outputs", "data": [handed_on]}

        def fetch_raster(filename, part):
            raise AssertionError("asked /raster for a raster the envelope already holds")

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs(data_type="outputs"),
            fetch_envelope=lambda name: envelope,
            fetch_raster=fetch_raster,
        )

        assert payload.to_dict()["rasters"] == []

    @pytest.mark.parametrize("held", [
        {"dataType": "outputs", "data": [LAYER, HANDED_ON]}, [LAYER, HANDED_ON], HANDED_ON,
    ], ids=["among-layers", "in-a-list", "alone"])
    def test_a_raster_an_autark_node_hands_on_by_its_name_stays_out_of_the_page(self, held):
        # The map asks the backend for it by the output it names, so the page
        # holds neither its cells nor a refusal in its place, and is no larger.
        payload, asked = page_behind_an_autark_node(held, geotiff=b"\x00" * 3000, limit_bytes=2048)
        body = payload.to_dict()

        assert asked == [] and body["rasters"] == []
        assert payload.total_bytes < 2048
        assert body["outputs"] == {"blend": {"dataType": "dict", "data": held}}

    def test_a_raster_that_names_no_output_travels_under_its_place_beside_one_that_does(self):
        unnamed = {**HANDED_ON, "artifact": ""}

        payload, asked = page_behind_an_autark_node(
            {"dataType": "outputs", "data": [HANDED_ON, RASTER_ENVELOPE, unnamed]},
        )

        assert asked == [("blend", 1), ("blend", 2)]
        assert [raster["part"] for raster in payload.to_dict()["rasters"]] == [1, 2]

    def test_an_output_saved_as_a_raster_is_asked_for_whole(self):
        # The map asks /raster for it by name whatever its envelope holds, so
        # the page carries that answer, here the sandbox's refusal.
        refusal = {"status": 422, "meta": None, "message": "artifact r_output is not a raster"}
        asked = []

        def fetch_raster(filename, part):
            asked.append((filename, part))
            return refusal

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs(),
            fetch_envelope=lambda name: {"dataType": "dict", "data": {"a": 1}},
            fetch_raster=fetch_raster,
        )

        assert asked == [("r_output", None)]
        assert payload.to_dict()["rasters"] == [{"filename": "r_output", "part": None, **refusal}]

    def test_a_refused_raster_travels_as_the_refusal(self):
        # The page then shows what the editor shows for it, here the raster's
        # size against what a map loads, and asks no server.
        refusal = {
            "status": 413,
            "meta": {**RASTER_META, "width": 5000, "height": 5000},
            "message": "the raster is 5000 by 5000 cells",
        }

        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs(),
            fetch_envelope=lambda name: RASTER_ENVELOPE,
            fetch_raster=lambda filename, part: refusal,
        )

        assert payload.to_dict()["rasters"] == [{"filename": "r_output", "part": None, **refusal}]

    def test_a_raster_the_sandbox_cannot_be_asked_for_refuses_the_page(self):
        # As an envelope that cannot be read does: a page built without it
        # would draw the map without its raster. Asking again usually works,
        # so the refusal says to try again (#941).
        from utk_curio.backend.app.projects.dashboard_payload import DashboardOutputUnreadableError

        def unreachable(filename, part):
            raise KeyError(filename)

        with pytest.raises(DashboardOutputUnreadableError) as caught:
            build_dashboard_payload(
                spec=raster_map_spec(),
                output_refs=raster_refs(),
                fetch_envelope=lambda name: RASTER_ENVELOPE,
                fetch_raster=unreachable,
                meta={"name": "Floods"},
            )

        assert caught.value.offenders == ["py"]
        assert caught.value.name == "Floods"
        assert "Try again" in caught.value.describe()
        assert "py" in caught.value.describe()

    def test_a_raster_the_sandbox_answers_nothing_for_refuses_the_page(self):
        from utk_curio.backend.app.projects.dashboard_payload import DashboardOutputUnreadableError

        with pytest.raises(DashboardOutputUnreadableError) as caught:
            build_dashboard_payload(
                spec=raster_map_spec(),
                output_refs=raster_refs(),
                fetch_envelope=lambda name: RASTER_ENVELOPE,
                fetch_raster=lambda filename, part: None,
            )

        assert caught.value.offenders == ["py"]

    def test_it_asks_for_no_more_than_the_editors_map_loads(self):
        # The page's map refuses a larger raster with the editor's sentence; the
        # reader asks /raster with the same limits (rasterLoad.ts), so such a
        # raster travels as that refusal and is never written out whole.
        from utk_curio.backend.app.projects.dashboard_payload import (
            RASTER_MAX_CELLS,
            RASTER_MAX_SIDE,
        )
        from utk_curio.backend.app.projects.seed import _repo_root

        source = (
            _repo_root() / "utk_curio" / "frontend" / "urban-workflows" / "src"
            / "utils" / "raster" / "rasterLoad.ts"
        ).read_text(encoding="utf-8")
        cells = re.search(r"export const RASTER_MAX_CELLS = (\d+) \* (\d+);", source)
        side = re.search(r"export const RASTER_MAX_SIDE = (\d+);", source)
        assert cells and side, "rasterLoad.ts no longer declares its limits the way this test reads them"
        assert RASTER_MAX_CELLS == int(cells[1]) * int(cells[2])
        assert RASTER_MAX_SIDE == int(side[1])


# ---------------------------------------------------------------------------
# A raster the page's maps draw as map tiles
# ---------------------------------------------------------------------------

def tiles_map(name, *layers):
    """A map that draws the input *name* as map tiles, under a layer of each of *layers*."""
    return {
        "basemap": {"source": {"urlTemplate": name, "attribution": "Cook County"}},
        "layerRefs": [{"dataRef": layer} for layer in layers],
    }


def layer_map(*layers):
    return {"layerRefs": [{"dataRef": layer} for layer in layers]}


def python(node_id, **fields):
    return node(node_id, "curio.builtin/python-computation", **fields)


def card(node_id, *maps, pinned=True):
    """An Autark node of *maps*, pinned to the dashboard."""
    return node(node_id, "curio.builtin/autk-grammar", code=json.dumps({"map": list(maps)}), dashboardPinned=pinned)


def page_of(nodes, edges, outputs=None, geotiff=GEOTIFF, **fields):
    """The page of a dataflow whose nodes saved *outputs*, an envelope by node
    id (``photo``'s raster when none is given), and each raster it asked
    ``/raster`` for: the node's id and the raster's place."""
    outputs = outputs or {"photo": RASTER_ENVELOPE}
    asked = []

    def fetch_raster(filename, part):
        asked.append((filename, part))
        return served(geotiff)

    payload = build_dashboard_payload(
        spec=spec_of(nodes, edges),
        output_refs=[
            OutputRef(node_id=node_id, filename=node_id, data_type=held["dataType"]) for node_id, held in outputs.items()
        ],
        fetch_envelope=lambda name: outputs[name],
        fetch_raster=fetch_raster,
        **fields,
    )
    return payload, asked


def page_behind_an_autark_node(held, **fields):
    """The page of a map that reads an Autark node which computes, below a
    Python node, and saved *held* (:func:`page_of`)."""
    compute = node("blend", "curio.builtin/autk-grammar", code=COMPUTE_SPEC)
    return page_of(
        [python("scenes"), compute, card("map", layer_map("input_0"))],
        [edge("scenes", "blend"), edge("blend", "map")],
        outputs={"blend": {"dataType": "dict", "data": held}},
        **fields,
    )


class TestARasterDrawnAsMapTiles:
    """A map draws a raster as map tiles, which the page asks the backend for as
    a person looks at them. The raster's GeoTIFF counts toward the page's
    limit, so it travels only for a map that loads it
    (``map_tiled_places``)."""

    @pytest.mark.parametrize("name", ["input_0", "[!! input_0 !!]"], ids=["name", "chip"])
    def test_a_raster_only_map_tiles_draw_stays_out_of_the_page(self, name):
        payload, asked = page_of(
            [python("photo"), card("map", tiles_map(name))],
            [edge("photo", "map")],
            geotiff=b"\x00" * 3000,
            limit_bytes=2048,
        )
        body = payload.to_dict()

        assert asked == [] and body["rasters"] == []
        assert payload.total_bytes < 2048
        # The map asks for its tiles by the output's name, which travels as before.
        assert body["outputs"] == {"photo": RASTER_ENVELOPE}
        assert body["outputRefs"] == [{"node_id": "photo", "filename": "photo", "data_type": "raster"}]

    def test_a_raster_a_packages_map_draws_as_map_tiles_stays_out_too(self):
        # Media's Mosaic Map is an Autark node by what its template declares,
        # and its own document draws its input as map tiles alone.
        from utk_curio.backend.app.projects.seed import _repo_root

        source = _repo_root() / "packages" / "curio.media@1" / "sources" / "mosaic-map.json"
        mosaic_map = node(
            "map", "curio.media/mosaic-map@1", code=source.read_text(encoding="utf-8"), dashboardPinned=True,
        )

        payload, asked = page_of([python("photo"), mosaic_map], [edge("photo", "map")])
        assert asked == [] and payload.to_dict()["outputs"] == {"photo": RASTER_ENVELOPE}

        # With a layer of the input beside it, the raster travels, as for the built-in node.
        layered = {**mosaic_map, "content": json.dumps({"map": tiles_map("input_0", "input_0")})}
        _, asked = page_of([python("photo"), layered], [edge("photo", "map")])
        assert asked == [("photo", None)]

    def test_two_maps_of_a_card_that_draw_it_as_map_tiles_leave_it_out(self):
        _, asked = page_of(
            [python("photo"), card("map", tiles_map("input_0"), tiles_map("[!! input_0 !!]"))], [edge("photo", "map")],
        )

        assert asked == []

    @pytest.mark.parametrize("cards", [
        [card("map", tiles_map("input_0")), card("other", layer_map("input_0"))],
        [card("map", tiles_map("input_0")), card("other", layer_map("[!! input_0 !!]"))],
        [card("map", tiles_map("input_0"), layer_map("input_0"))],
        [card("map", tiles_map("input_0", "input_0"))],
    ], ids=["another-card", "another-card-by-its-chip", "another-map", "a-layer-of-the-map"])
    def test_a_raster_a_card_also_draws_as_a_layer_travels(self, cards):
        payload, asked = page_of([python("photo"), *cards], [edge("photo", held["id"]) for held in cards])

        assert asked == [("photo", None)]
        assert [(raster["filename"], raster["part"]) for raster in payload.to_dict()["rasters"]] == [("photo", None)]

    @pytest.mark.parametrize("node_type", [
        "curio.builtin/data-pool", "curio.builtin/vis-simple", "curio.builtin/vis-vega", "curio.builtin/python-computation",
    ])
    def test_a_card_of_another_kind_brings_no_raster(self, node_type):
        # Only a map asks for a raster's cells. A page of such a card alone was
        # refused for the size of a GeoTIFF that nothing on it reads.
        other = node("other", node_type, dashboardPinned=True)

        payload, asked = page_of(
            [python("photo"), other], [edge("photo", "other")], geotiff=b"\x00" * 3000, limit_bytes=2048,
        )
        assert asked == [] and payload.to_dict()["outputs"] == {"photo": RASTER_ENVELOPE}

        beside = [edge("photo", "map"), edge("photo", "other")]
        _, asked = page_of([python("photo"), card("map", tiles_map("input_0")), other], beside)
        assert asked == []

        _, asked = page_of([python("photo"), card("map", layer_map("input_0")), other], beside)
        assert asked == [("photo", None)]

    @pytest.mark.parametrize("photo, heights, document", [
        (0, 1, tiles_map("input_0", "input_1")),
        (0, 1, tiles_map("[!! input_0 !!]", "[!! input_1 !!]")),
        (1, 0, tiles_map("input_1", "input_0")),
        (1, 0, tiles_map("[!! input_1 !!]", "[!! input_0 !!]")),
    ], ids=["photo-first", "photo-first-by-chips", "photo-second", "photo-second-by-chips"])
    def test_of_two_inputs_only_the_one_drawn_as_a_layer_travels(self, photo, heights, document):
        _, asked = page_of(
            [python("photo"), python("heights"), card("map", document)],
            [edge("photo", "map", photo), edge("heights", "map", heights)],
            {"photo": RASTER_ENVELOPE, "heights": RASTER_ENVELOPE},
        )

        assert asked == [("heights", None)]

    def test_a_raster_on_two_circles_of_a_card_travels_when_one_is_a_layer(self):
        first, second = edge("photo", "map", 0), {**edge("photo", "map", 1), "id": "photo-map-again"}

        _, asked = page_of([python("photo"), card("map", tiles_map("input_0", "input_1"))], [first, second])
        assert asked == [("photo", None)]

        _, asked = page_of([python("photo"), card("map", tiles_map("input_0"), tiles_map("input_1"))], [first, second])
        assert asked == []

    @pytest.mark.parametrize("way", [
        [node("way", "curio.builtin/data-pool")],
        [card("way", tiles_map("input_0"), pinned=False)],
    ], ids=["a-data-pool", "a-map-of-its-tiles"])
    def test_a_raster_that_comes_through_a_node_of_one_input_stays_out(self, way):
        _, asked = page_of(
            [python("photo"), *way, card("map", tiles_map("input_0"))], [edge("photo", "way"), edge("way", "map")],
        )

        assert asked == []

    def test_a_raster_a_map_on_the_way_loads_travels(self):
        # That map draws on the page too, unseen, and hands its input on once it drew.
        _, asked = page_of(
            [python("photo"), card("way", layer_map("input_0"), pinned=False), card("map", tiles_map("input_0"))],
            [edge("photo", "way"), edge("way", "map")],
        )

        assert asked == [("photo", None)]

    def test_the_rasters_a_data_pool_of_several_inputs_hands_on_travel(self):
        # The card's document names what the pool gathered by its place there,
        # which only the pool knows.
        _, asked = page_of(
            [python("photo"), python("heights"), node("pool", "curio.builtin/data-pool"), card("map", tiles_map("input_0"))],
            [edge("photo", "pool", 0), edge("heights", "pool", 1), edge("pool", "map")],
            {"photo": RASTER_ENVELOPE, "heights": RASTER_ENVELOPE},
        )

        assert asked == [("photo", None), ("heights", None)]

    @pytest.mark.parametrize("linked", [
        node("linked", "curio.builtin/vis-vega", dashboardPinned=True), card("linked", layer_map("input_0")),
    ], ids=["a-chart", "a-map"])
    def test_an_interaction_edge_brings_a_card_no_raster(self, linked):
        link = {**edge("map", "linked"), "type": "Interaction", "sourceHandle": "in/out", "targetHandle": "in/out"}
        payload, asked = page_of(
            [python("photo"), python("rows"), card("map", tiles_map("input_0")), linked],
            [edge("photo", "map"), edge("rows", "linked"), link],
            {"photo": RASTER_ENVELOPE, "rows": envelope()},
        )

        assert asked == []
        assert set(payload.outputs) == {"photo", "rows"}

    @pytest.mark.parametrize("data_type", ["outputs", "list"], ids=["tuple", "list"])
    def test_of_an_outputs_parts_only_those_drawn_as_a_layer_travel(self, data_type):
        held = {"dataType": data_type, "data": [envelope(), RASTER_ENVELOPE, RASTER_ENVELOPE]}

        _, asked = page_of(
            [python("photo"), card("map", tiles_map("input_1", "input_2"))], [edge("photo", "map")], {"photo": held},
        )

        assert asked == [("photo", 2)]

    @pytest.mark.parametrize("nodes, edges", [
        ([python("rows"), card("map", tiles_map("input_0", "input_1"))], [edge("photo", "map", 0), edge("rows", "map", 1)]),
        ([node("way", "curio.builtin/data-pool"), card("map", tiles_map("input_0"))],
         [edge("photo", "way"), edge("way", "map")]),
    ], ids=["beside-another-input", "through-a-data-pool"])
    def test_a_tuple_that_is_not_the_cards_only_input_travels_whole(self, nodes, edges):
        # Its parts then have other names than their places in it.
        held = {"dataType": "outputs", "data": [RASTER_ENVELOPE, RASTER_ENVELOPE]}

        _, asked = page_of([python("photo"), *nodes], edges, {"photo": held, "rows": envelope()})

        assert asked == [("photo", 0), ("photo", 1)]

    def test_a_dicts_rasters_travel(self):
        # The second map reads the raster its first one tiles, by its key.
        held = {"dataType": "dict", "data": {"photo": RASTER_ENVELOPE}}

        _, asked = page_of(
            [python("photo"), card("map", tiles_map("input_0"), layer_map("photo"))], [edge("photo", "map")], {"photo": held},
        )

        assert asked == [("photo", 0)]

    @pytest.mark.parametrize("edges", [
        [edge("photo", "map", 1)],
        [edge("photo", "map", 0), edge("heights", "map", 2)],
        [edge("photo", "map", 0), edge("heights", "map", 0)],
    ], ids=["an-empty-first-circle", "an-empty-second-circle", "two-edges-on-a-circle"])
    def test_a_raster_travels_when_its_input_is_not_certain(self, edges):
        _, asked = page_of(
            [python("photo"), python("heights"), card("map", tiles_map("input_0"), tiles_map("input_1"))], edges,
        )

        assert asked == [("photo", None)]

    @pytest.mark.parametrize("layer", ["[!! layer !!]", "input_[!! place !!]"])
    def test_a_raster_travels_when_a_widget_names_a_layer(self, layer):
        # A viewer can set the widget to the raster's name.
        _, asked = page_of([python("photo"), card("map", tiles_map("input_0", layer))], [edge("photo", "map")])

        assert asked == [("photo", None)]

    def test_a_raster_travels_when_a_widget_names_an_impact_passs_second_city(self):
        document = {"map": tiles_map("input_0"), "compute": [{
            "type": "impact", "outputTableName": "change",
            "layers": [{"id": "city", "dataRef": None, "afterRef": "[!! design !!]", "type": "buildings"}],
            "viewpoints": {"dataRef": "eyes"}, "aggregation": {"type": "classes"},
        }]}

        _, asked = page_of(
            [python("photo"), node("map", "curio.builtin/autk-grammar", code=json.dumps(document), dashboardPinned=True)],
            [edge("photo", "map")],
        )

        assert asked == [("photo", None)]

    def test_a_raster_stays_out_when_a_widget_sets_how_a_layer_looks(self):
        # A slider's chip, which stands on its own where the number goes.
        document = (
            '{"map": {"basemap": {"source": {"urlTemplate": "input_0", "attribution": ""}}, '
            '"layerRefs": [{"dataRef": "input_1", "opacity": [!! dim !!]}]}}'
        )

        _, asked = page_of(
            [python("photo"), python("heights"),
             node("map", "curio.builtin/autk-grammar", code=document, dashboardPinned=True)],
            [edge("photo", "map", 0), edge("heights", "map", 1)],
            {"photo": RASTER_ENVELOPE, "heights": RASTER_ENVELOPE},
        )

        assert asked == [("heights", None)]

    def test_a_raster_travels_when_the_cards_document_does_not_read(self):
        broken = node("map", "curio.builtin/autk-grammar", code='{"map": ', dashboardPinned=True)

        _, asked = page_of([python("photo"), broken], [edge("photo", "map")])

        assert asked == [("photo", None)]


class TestSizeLimit:
    def _spec(self):
        return spec_of(
            [
                node("heavy", "curio.builtin/python-computation"),
                node("light", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
                node("chart2", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("heavy", "chart"), edge("light", "chart2")],
        )

    def test_under_budget_it_builds(self):
        payload = build_dashboard_payload(
            spec=self._spec(),
            output_refs=refs(("heavy", "h.parquet"), ("light", "l.parquet")),
            fetch_envelope=lambda name: envelope(10),
            limit_bytes=1_000_000,
        )

        assert set(payload.outputs) == {"h.parquet", "l.parquet"}
        assert payload.total_bytes > 0

    def test_over_budget_it_refuses(self):
        def fetch(name):
            return envelope(5000 if name == "h.parquet" else 2)

        with pytest.raises(DashboardTooLargeError) as caught:
            build_dashboard_payload(
                spec=self._spec(),
                output_refs=refs(("heavy", "h.parquet"), ("light", "l.parquet")),
                fetch_envelope=fetch,
                limit_bytes=1024,
            )

        assert caught.value.total_bytes > 1024
        assert caught.value.limit_bytes == 1024

    def test_the_refusal_names_the_heaviest_tile_first(self):
        # The owner has to know which node to aggregate; a byte count alone
        # sends them hunting.
        def fetch(name):
            return envelope(5000 if name == "h.parquet" else 2)

        with pytest.raises(DashboardTooLargeError) as caught:
            build_dashboard_payload(
                spec=self._spec(),
                output_refs=refs(("light", "l.parquet"), ("heavy", "h.parquet")),
                fetch_envelope=fetch,
                limit_bytes=1024,
            )

        assert caught.value.weights[0].node_id == "heavy"
        assert "heavy" in caught.value.describe()

    def test_over_budget_it_refuses_as_too_large_even_with_an_output_unread(self):
        # Reading the missing output again could only add to the page, so
        # trying again would not help: the size is the refusal to give.
        def fetch(name):
            if name == "l.parquet":
                raise KeyError(name)
            return envelope(5000)

        with pytest.raises(DashboardTooLargeError) as caught:
            build_dashboard_payload(
                spec=self._spec(),
                output_refs=refs(("heavy", "h.parquet"), ("light", "l.parquet")),
                fetch_envelope=fetch,
                limit_bytes=1024,
            )

        assert [weight.node_id for weight in caught.value.weights] == ["heavy"]

    def test_a_rasters_geotiff_counts_toward_the_budget(self):
        # Its envelope is a path, a few bytes; the page carries the GeoTIFF.
        payload = build_dashboard_payload(
            spec=raster_map_spec(),
            output_refs=raster_refs(),
            fetch_envelope=lambda name: RASTER_ENVELOPE,
            fetch_raster=lambda filename, part: served(b"\x00" * 3000),
            limit_bytes=1_000_000,
        )

        assert payload.total_bytes > len(base64.b64encode(b"\x00" * 3000))

    def test_a_raster_over_the_budget_is_refused_in_the_caps_own_words(self):
        with pytest.raises(DashboardTooLargeError) as caught:
            build_dashboard_payload(
                spec=raster_map_spec(),
                output_refs=raster_refs(),
                fetch_envelope=lambda name: RASTER_ENVELOPE,
                fetch_raster=lambda filename, part: served(b"\x00" * 3000),
                limit_bytes=2048,
            )

        heaviest = caught.value.weights[0]
        assert (heaviest.node_id, heaviest.data_type) == ("py", "raster")
        message = caught.value.describe()
        assert "over the 2 KB limit" in message
        assert "py" in message and "raster" in message

    def test_an_output_no_tile_reads_does_not_count_against_the_budget(self):
        spec = spec_of(
            [
                node("py", "curio.builtin/python-computation"),
                node("other", "curio.builtin/python-computation"),
                node("chart", "curio.builtin/vis-vega", dashboardPinned=True),
            ],
            [edge("py", "chart")],
        )

        def fetch(name):
            return envelope(5000 if name == "other.parquet" else 2)

        payload = build_dashboard_payload(
            spec=spec,
            output_refs=refs(("py", "py.parquet"), ("other", "other.parquet")),
            fetch_envelope=fetch,
            limit_bytes=2048,
        )

        assert set(payload.outputs) == {"py.parquet"}
