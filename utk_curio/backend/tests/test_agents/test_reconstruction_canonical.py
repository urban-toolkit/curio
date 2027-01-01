"""dev/121 — the canonical graph form and the dependency scan.

Offline: no stack, no provider, no store. These tests pin the properties the
whole harness rests on -- that a reconstruction which differs only in ids,
positions, order or spelling is INDISTINGUISHABLE from the example, and that
anything a person would call a difference survives normalization.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.evaluation.canonical import (
    CanonicalGraph,
    CEdge,
    CNode,
    Sources,
    TemplateFacts,
    canonical_graph_from_spec,
    edge_kind,
    edge_slot,
    role_for_template,
)
from utk_curio.backend.app.agents.evaluation.dependencies import (
    declared_dependencies,
    listed_dataset_ids,
    referenced_sources,
    url_allowed,
)
from utk_curio.backend.app.agents.evaluation.fixtures import (
    FIXTURE_SCHEMA_PATH,
    example_paths,
)
from utk_curio.backend.tests._support.ui_test_package import UI_TEST_NODE_TYPE, UI_TEST_PACKAGE_DIR

REPO_ROOT = Path(__file__).resolve().parents[4]


def _template_index(packages: Path = REPO_ROOT / "packages") -> dict:
    """Manifest facts for every template of the packages under *packages*,
    the shipped ones unless named, read from the manifests.

    Deliberately the same derivation the authoring aid uses
    (``scripts/example_fixture_skeleton.py::template_index``) and the same
    source the schema suite reads (``test_trill_schema.py::_template_index``):
    one place says what a node kind is (``DEC-062``).
    """
    from dataclasses import fields

    # Each fact the value declares, read from its manifest key.
    declared = {field.name for field in fields(TemplateFacts)}
    index: dict = {}
    for manifest_path in sorted(packages.glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        package_id = str(manifest.get("id") or "")
        for template in manifest.get("templates") or []:
            facts = dict(
                template_id=str(template["id"]),
                category=str(template.get("category") or "computation"),
                engine=str(template.get("engine") or "python"),
                editor=str(template.get("editor") or "code"),
                has_code=bool(template.get("hasCode")),
                has_grammar=bool(template.get("hasGrammar")),
                behavior=template.get("behavior"),
                backend_handler=template.get("backendHandler"),
                loads_dataset=bool(template.get("loadsDataset")),
            )
            index[f"{package_id}/{template['id']}"] = TemplateFacts(
                **{name: value for name, value in facts.items() if name in declared}
            )
    return index


TEMPLATES = _template_index()
#: The e2e suite's test packages, which no shipped dataflow uses, kept apart
#: from the shipped templates the fixtures resolve against.
TEST_TEMPLATES = _template_index(UI_TEST_PACKAGE_DIR.parent)


def _manifest_template(canonical: str) -> dict:
    """The template *canonical* names, as its package's manifest writes it."""
    package_id, template_id = canonical.split("/", 1)
    for manifest_path in sorted((REPO_ROOT / "packages").glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("id") == package_id:
            return next(t for t in manifest.get("templates") or [] if t.get("id") == template_id)
    raise AssertionError(f"no package declares {canonical}")


def _spec(nodes, edges, **dataflow):
    return {"dataflow": {"nodes": nodes, "edges": edges, **dataflow}}


def _node(node_id, node_type, content="return 1", **extra):
    return {"id": node_id, "type": node_type, "content": content, **extra}


def _edge(source, target, **extra):
    return {"id": f"e-{source}-{target}", "source": source, "target": target, **extra}


LOADER = "curio.builtin/data-loading"
#: A data step: a data-category code template that declares no loadsDataset,
#: a loader at the head of a flow and a transform once fed. Builtin has none.
TRANSFORM = "curio.openstreetmap/openstreetmap-buildings"
VEGA = "curio.builtin/vis-vega"
POOL = "curio.builtin/data-pool"
#: A node that takes several inputs, one per circle (what a Merge Flow fed).
ANALYSIS = "curio.builtin/python-computation"


class TestTheSchemaItself:
    def test_the_fixture_schema_is_a_valid_schema(self):
        from jsonschema import Draft202012Validator

        Draft202012Validator.check_schema(
            json.loads(FIXTURE_SCHEMA_PATH.read_text(encoding="utf-8"))
        )

    def test_the_schema_forbids_unknown_top_level_keys(self):
        from jsonschema import Draft202012Validator

        schema = json.loads(FIXTURE_SCHEMA_PATH.read_text(encoding="utf-8"))
        assert schema["additionalProperties"] is False
        # A fixture is an answer key: a typo'd field name must fail loudly
        # rather than be ignored the way trill's additive spec allows.
        validator = Draft202012Validator(schema)
        assert list(validator.iter_errors({"fixtureId": "x", "prmopt": "y"}))


class TestNormalizationIgnoresWhatItMust:
    """Generated ids, layout, order, formatting -- none of it is a difference."""

    def test_regenerated_ids_and_positions_do_not_change_the_graph(self):
        a = _spec(
            [_node("n1", LOADER), _node("n2", TRANSFORM)],
            [_edge("n1", "n2")],
        )
        b = _spec(
            [
                _node("7f3c-uuid", LOADER, x=900, y=-12, width="554", height="1613"),
                _node("beef-uuid", TRANSFORM, x=-5.5, y=3.25),
            ],
            [_edge("7f3c-uuid", "beef-uuid")],
        )
        assert canonical_graph_from_spec(a, templates=TEMPLATES) == canonical_graph_from_spec(
            b, templates=TEMPLATES
        )

    def test_node_and_edge_order_do_not_change_the_graph(self):
        nodes = [_node("a", LOADER), _node("b", TRANSFORM), _node("c", VEGA)]
        edges = [_edge("a", "b"), _edge("b", "c")]
        forward = canonical_graph_from_spec(_spec(nodes, edges), templates=TEMPLATES)
        reversed_ = canonical_graph_from_spec(
            _spec(list(reversed(nodes)), list(reversed(edges))), templates=TEMPLATES
        )
        assert forward == reversed_

    def test_every_legal_type_spelling_canonicalizes_to_one_graph(self):
        """dev/93 (DEC-062): versioned, legacy-enum and canonical spellings are
        all emitted by the system itself, so all three must reduce alike."""
        canonical = _spec([_node("a", LOADER)], [])
        versioned = _spec([_node("a", f"{LOADER}@1")], [])
        legacy = _spec([_node("a", "DATA_LOADING")], [])
        one = canonical_graph_from_spec(canonical, templates=TEMPLATES)
        assert one == canonical_graph_from_spec(versioned, templates=TEMPLATES)
        assert one == canonical_graph_from_spec(legacy, templates=TEMPLATES)
        assert one.nodes[0].type == LOADER

    def test_timestamps_names_and_metadata_are_not_part_of_the_graph(self):
        bare = _spec([_node("a", LOADER)], [])
        dressed = _spec(
            [_node("a", LOADER, metadata={"keywords": [7, 9]}, goal="load it")],
            [],
            name="A name",
            description="A description",
            timestamp=1778217921503,
            provenance_id="p-1",
            task="",
        )
        assert canonical_graph_from_spec(bare, templates=TEMPLATES) == (
            canonical_graph_from_spec(dressed, templates=TEMPLATES)
        )

    def test_content_text_is_not_compared_only_its_presence(self):
        one = _spec([_node("a", LOADER, content="import geopandas\nreturn gdf")], [])
        other = _spec([_node("a", LOADER, content="import pandas as pd\nreturn df")], [])
        empty = _spec([_node("a", LOADER, content="   ")], [])
        assert canonical_graph_from_spec(one, templates=TEMPLATES) == (
            canonical_graph_from_spec(other, templates=TEMPLATES)
        )
        assert canonical_graph_from_spec(empty, templates=TEMPLATES).nodes[0].has_content is False


class TestNormalizationKeepsWhatItMust:
    def test_a_missing_node_changes_the_graph(self):
        full = _spec([_node("a", LOADER), _node("b", TRANSFORM)], [_edge("a", "b")])
        short = _spec([_node("a", LOADER)], [])
        assert canonical_graph_from_spec(full, templates=TEMPLATES) != (
            canonical_graph_from_spec(short, templates=TEMPLATES)
        )

    def test_a_different_template_changes_the_graph(self):
        one = _spec([_node("a", LOADER), _node("b", TRANSFORM)], [_edge("a", "b")])
        other = _spec([_node("a", LOADER), _node("b", "curio.builtin/python-computation")],
                      [_edge("a", "b")])
        assert canonical_graph_from_spec(one, templates=TEMPLATES).type_counts() != (
            canonical_graph_from_spec(other, templates=TEMPLATES).type_counts()
        )

    def test_edge_direction_is_kept(self):
        forward = canonical_graph_from_spec(
            _spec([_node("a", LOADER), _node("b", TRANSFORM)], [_edge("a", "b")]),
            templates=TEMPLATES,
        )
        backward = canonical_graph_from_spec(
            _spec([_node("a", LOADER), _node("b", TRANSFORM)], [_edge("b", "a")]),
            templates=TEMPLATES,
        )
        assert forward.edges != backward.edges

    def test_a_dangling_edge_is_dropped_not_crashed_on(self):
        graph = canonical_graph_from_spec(
            _spec([_node("a", LOADER)], [_edge("a", "ghost")]), templates=TEMPLATES
        )
        assert graph.edges == ()


class TestEdgeKindAndSlot:
    """dev/112's two facts a reconstruction must get right."""

    def test_the_trill_interaction_type_is_recognised(self):
        assert edge_kind({"type": "Interaction"}) == "interaction"
        assert edge_kind({}) == "data"
        assert edge_kind({"type": "Data"}) == "data"

    def test_symmetric_handles_are_recognised_as_interaction(self):
        assert edge_kind({"sourceHandle": "in/out", "targetHandle": "in/out"}) == "interaction"
        assert edge_kind({"sourceHandle": "out", "targetHandle": "in/out"}) == "data"

    @pytest.mark.parametrize(
        "handle,expected",
        [("in_0", 0), ("in_1", 1), ("in_4", 4), ("in_12", 12), ("in", None),
         ("DEFAULT", None), (None, None), ("out", None), ("in/out", None),
         ("in_x", None), ("", None)],
    )
    def test_input_circles_come_from_the_target_handle(self, handle, expected):
        # Circle 0 is the plain "in" handle, a single-input port's own; the
        # circles after it are "in_1", "in_2", ...
        assert edge_slot({"targetHandle": handle}) == expected

    def test_an_interaction_edge_is_kept_as_such_in_the_graph(self):
        graph = canonical_graph_from_spec(
            _spec(
                [_node("v", VEGA, content="{}"), _node("p", POOL, content="")],
                [_edge("p", "v", type="Interaction")],
            ),
            templates=TEMPLATES,
        )
        assert len(graph.interaction_edges()) == 1

    def test_an_interaction_edge_does_not_make_its_target_a_transform(self):
        """Role derivation walks DATA edges only: a node fed solely by an
        interaction link is still the head of its flow. The node is a data
        template that declares no ``loadsDataset``, whose role its place in
        the flow decides."""
        graph = canonical_graph_from_spec(
            _spec(
                [_node("t", TRANSFORM), _node("p", POOL, content="")],
                [_edge("p", "t", type="Interaction")],
            ),
            templates=TEMPLATES,
        )
        roles = {n.type: n.role for n in graph.nodes}
        assert roles[TRANSFORM] == "loader"


class TestRoles:
    def test_roles_come_from_manifest_facts_and_position(self):
        # A data template that declares no loadsDataset is a loader at the
        # head of a flow and a transform once something feeds it.
        assert "loadsDataset" not in _manifest_template(TRANSFORM)
        assert TEMPLATES[TRANSFORM].category == "data" and TEMPLATES[TRANSFORM].has_code
        assert role_for_template(TEMPLATES[TRANSFORM], has_incoming_data_edge=False) == "loader"
        assert role_for_template(TEMPLATES[TRANSFORM], has_incoming_data_edge=True) == "transform"
        assert role_for_template(TEMPLATES[VEGA], has_incoming_data_edge=True) == "visualization"
        assert role_for_template(TEMPLATES[POOL], has_incoming_data_edge=True) == "pool"
        assert role_for_template(
            TEMPLATES["curio.builtin/python-computation"], has_incoming_data_edge=True
        ) == "analysis"
        assert role_for_template(
            TEMPLATES["curio.builtin/data-export"], has_incoming_data_edge=True
        ) == "export"
        # An export whose code the sandbox runs: it writes the file.
        assert TEMPLATES["curio.builtin/data-export"].executable is True
        assert TEMPLATES["curio.builtin/data-export"].has_code is True

    def test_a_template_that_declares_loads_dataset_is_a_loader_even_when_fed(self):
        """Data Loading declares ``loadsDataset``: its node is a loader at the
        head of a flow and still one when a node feeds it a value, such as
        the region a loader reads from a node wired into it. The same edge
        into a data step makes that a transform."""
        assert _manifest_template(LOADER).get("loadsDataset") is True
        assert TEMPLATES[LOADER].category == "data"
        for incoming in (False, True):
            assert role_for_template(TEMPLATES[LOADER], has_incoming_data_edge=incoming) == "loader", incoming
        graph = canonical_graph_from_spec(
            _spec(
                [_node("v", ANALYSIS, content='return {"west": 0}'), _node("l", LOADER), _node("t", TRANSFORM)],
                [_edge("v", "l", targetHandle="in"), _edge("v", "t", targetHandle="in")],
            ),
            templates=TEMPLATES,
        )
        assert {n.type: n.role for n in graph.nodes} == {
            ANALYSIS: "analysis", LOADER: "loader", TRANSFORM: "transform",
        }

    def test_a_flow_template_falls_through_to_the_generic_rules(self):
        """The ``merge`` role left with the Merge Flow (#662): no template
        derives it, and a ``flow``-category template is judged like any
        other, by its code."""
        from utk_curio.backend.app.agents.evaluation.canonical import ROLES

        assert "merge" not in ROLES
        assert "curio.builtin/merge-flow" not in TEMPLATES
        no_code = TemplateFacts(template_id="fan-in", category="flow", editor="none",
                                behavior="merge-flow")
        assert role_for_template(no_code, has_incoming_data_edge=True) == "endpoint"
        assert role_for_template(no_code, has_incoming_data_edge=False) == "endpoint"
        coded = TemplateFacts(template_id="fan-in", category="flow", has_code=True)
        assert role_for_template(coded, has_incoming_data_edge=True) == "analysis"
        for facts in TEMPLATES.values():
            for incoming in (False, True):
                assert role_for_template(facts, has_incoming_data_edge=incoming) in ROLES, facts

    def test_a_template_with_no_code_is_an_endpoint_never_executable(self):
        """dev/119 (DEC-076): a Note has no code the sandbox could run. The
        harness must not credit or penalise it as an executable node."""
        facts = TEMPLATES["curio.builtin/note"]
        assert facts.has_code is False and facts.category == "flow"
        assert facts.executable is False
        for incoming in (False, True):
            assert role_for_template(facts, has_incoming_data_edge=incoming) == "endpoint", incoming

    def test_the_spatial_join_is_code_a_transform_once_fed(self):
        """Its code calls the built-in package's spatial_join, so the sandbox
        runs it: a data step, a loader at the head of a flow and a transform
        once fed, as every data step whose template declares no loadsDataset."""
        facts = TEMPLATES["curio.builtin/spatial-join"]
        assert (facts.category, facts.engine, facts.editor, facts.has_code) == ("data", "python", "code", True)
        assert facts.executable is True
        assert role_for_template(facts, has_incoming_data_edge=True) == "transform"
        assert role_for_template(facts, has_incoming_data_edge=False) == "loader"

    def test_an_unknown_template_claims_nothing(self):
        assert role_for_template(None, has_incoming_data_edge=True) == "endpoint"
        graph = canonical_graph_from_spec(
            _spec([_node("a", "someone.invented/a-kind")], []), templates=TEMPLATES
        )
        assert graph.nodes[0].executable is False
        assert graph.nodes[0].type == "someone.invented/a-kind"

    def test_executability_is_the_dec_076_derivation(self):
        assert TEMPLATES[LOADER].executable is True
        assert TEMPLATES[VEGA].executable is False  # grammar, no code
        assert TEMPLATES["curio.builtin/js-computation"].executable is True  # javascript
        assert TEST_TEMPLATES[UI_TEST_NODE_TYPE].executable is False  # package, no code
        # A model package's node with no source of its own: python, so executable.
        assert TEMPLATES["model.curio.ddrnet23-slim/image-segmentation"].executable is True


class TestDependencies:
    def test_declared_refs_are_the_source_of_truth(self):
        spec = _spec(
            [_node("a", LOADER, content='p = curio_data_path("data.x.y")')],
            [],
            datasets=[{"datasetId": "data.x.y", "dirName": "data.x.y@1", "origin": "imported"}],
            packages=["curio.weather@1"],
        )
        deps = declared_dependencies(spec)
        assert deps.datasets == ("data.x.y",)
        assert deps.packages == ("curio.weather@1",)

    def test_a_package_template_used_but_not_declared_is_undeclared(self):
        spec = _spec([_node("a", "model.curio.ddrnet23-slim/image-segmentation", content="")], [], packages=[])
        deps = declared_dependencies(spec, installed_majors_by_pkg={"model.curio.ddrnet23-slim": [1]})
        assert deps.undeclared_packages == ("model.curio.ddrnet23-slim@1",)

    def test_builtin_is_never_a_declared_dependency(self):
        spec = _spec([_node("a", LOADER)], [])
        assert declared_dependencies(spec).as_required_dict()["packages"] == []

    def test_the_source_scan_uses_the_production_grounding_scanner(self):
        spec = _spec(
            [
                _node("a", LOADER, content='p = curio_data_path("data.city.roads")'),
                _node("b", LOADER, content='gdf = gpd.read_file("docs/examples/data/x.geojson")'),
                _node("c", VEGA, content=(
                    '{"$schema": "https://vega.github.io/schema/v6.json",'
                    ' "data": {"url": "https://example.org/rows.csv"}}'
                )),
            ],
            [],
        )
        sources = referenced_sources(spec, templates=TEMPLATES)
        assert sources.dataset_ids == ("data.city.roads",)
        assert sources.paths == ("docs/examples/data/x.geojson",)
        # The document's own `$schema` is a format declaration, not data the
        # node loads, and the production scanner skips it; the url the spec
        # actually fetches is still here. See SCHEMA_DECLARATION_KEY.
        assert sources.urls == ("https://example.org/rows.csv",)

    def test_a_group_of_layers_exists_when_the_catalog_lists_its_layers(self):
        """A dataset widget holds a group's id, as Weather Routing's Forecast
        does, and ``curio_load_data`` loads its layers by it, so a node that
        names it invents nothing."""
        items = [
            {"id": "data.city.rain", "groupId": "netcdf.city-forecast"},
            {"id": "data.city.wind", "groupId": "netcdf.city-forecast"},
            {"id": "data.city.roads", "groupId": None},
            {"id": "data.city.trees", "groupId": "a label, no group"},
            {"title": "a row with no id", "groupId": "netcdf.nowhere"},
        ]
        assert listed_dataset_ids(items) == {
            "data.city.rain", "data.city.wind", "data.city.roads", "data.city.trees", "netcdf.city-forecast",
        }
        assert listed_dataset_ids([]) == frozenset()

    def test_url_allowlist_is_prefix_matching_not_host_matching(self):
        allowed = ["https://vega.github.io/schema/"]
        assert url_allowed("https://vega.github.io/schema/vega-lite/v6.json", allowed)
        assert not url_allowed("https://vega.github.io/other", allowed)
        assert not url_allowed("https://evil.example/schema/", allowed)


class TestTheShippedCorpus:
    """The properties the harness relies on, asserted over the real examples."""

    def test_the_corpus_is_the_thirty_eight_examples(self):
        paths = example_paths()
        curated = [p for p in paths if p.parent.name == "examples"]
        legacy = [p for p in paths if p.parent.name == "dataflows"]
        assert len(curated) == 51, [p.name for p in curated]
        assert len(legacy) == 36, [p.name for p in legacy]

    @pytest.mark.parametrize("path", example_paths(), ids=lambda p: p.stem)
    def test_every_example_canonicalizes_with_known_templates(self, path):
        spec = json.loads(path.read_text(encoding="utf-8"))
        sources = referenced_sources(spec, templates=TEMPLATES)
        graph = canonical_graph_from_spec(spec, templates=TEMPLATES, sources=sources)
        assert graph.nodes, f"{path.name} canonicalized to no nodes"
        unknown = [n.type for n in graph.nodes if n.type not in TEMPLATES]
        assert not unknown, f"{path.name} uses templates outside the catalog: {unknown}"

    @pytest.mark.parametrize("path", example_paths(), ids=lambda p: p.stem)
    def test_canonicalizing_an_example_is_idempotent_and_order_free(self, path):
        spec = json.loads(path.read_text(encoding="utf-8"))
        dataflow = spec.get("dataflow", spec)
        shuffled = {
            "dataflow": {
                **dataflow,
                "nodes": list(reversed(dataflow["nodes"])),
                "edges": list(reversed(dataflow["edges"])),
            }
        }
        assert canonical_graph_from_spec(spec, templates=TEMPLATES) == (
            canonical_graph_from_spec(shuffled, templates=TEMPLATES)
        )

    def test_the_examples_that_need_interaction_edges_are_exactly_these(self):
        """The examples whose graphs carry an interaction edge: views linked
        to each other or to a pool (31's player to its swimlane and its map,
        33's blocks' player to its map, 40's chart to its map, 42's plot to
        its map, 43's plots of its views, 44's map to its chart, and 52's and
        54's maps to their charts, among them), and Map Editor
        nodes linked to the Autark maps they feed and edit on (06's, 42's, 43's, 44's, chicago-loop-shadow-towers' and
        lower-manhattan-park-shade's levers among them)."""
        with_interaction = set()
        for path in example_paths():
            spec = json.loads(path.read_text(encoding="utf-8"))
            if canonical_graph_from_spec(spec, templates=TEMPLATES).interaction_edges():
                with_interaction.add(path.stem)
        assert with_interaction == {
            "06-back-bay-road-sunlight",
            "07-autark-gpu-shader",
            "08-autark-spatial-join-regression",
            "09-heterogeneous-data-linked-views",
            "11-autark-pbf-loading",
            "17-autark-geodataframe-maps",
            "31-sideseeing-objects-along-a-walk",
            "33-sideseeing-frames-segments-blocks",
            "40-loop-tallest-buildings-linked-views",
            "42-west-loop-sidewalk-review",
            "43-view-field-lower-manhattan",
            "44-views-a-tower-takes",
            "46-manhattan-new-towers",
            "47-central-park-tower-shadows",
            "48-urban-pulse-city-rhythms",
            "49-x-weather-heavy-rain",
            "51-taxivis-new-york-trips",
            "52-downtown-brooklyn-lots",
            "54-lunchtime-sun",
            "autark-grammar-wgsl-pass",
            "chicago-loop-layers",
            "chicago-loop-shadow-towers",
            "crown-heights-1550-bedford-shadow",
            "interaction-autark",
            "interaction-vega",
            "interaction-vega-autark",
            "interaction-vega-simple",
            "lower-manhattan-park-shade",
            "regression",
        }

    def test_these_are_the_examples_whose_templates_need_a_package(self):
        """Examples 06, 07, 09, 10, 18, 21, 22, 24, 31, 33, 38, 41 to 44 and 52 and the
        chicago-loop-shadow-towers, chicago-rain-wind-routing,
        crown-heights-1550-bedford-shadow, lower-manhattan-park-shade,
        quad-cities-flood-vulnerability, scenario-comparison-charts and
        views-of-a-city test dataflows, whose templates themselves live in a
        package (``curio.media@1``, ``curio.openstreetmap@1``,
        ``curio.parcel-history@1``, ``curio.rasterization@1``,
        ``curio.shade@1``, ``curio.vega-lite@1``, ``curio.view-field@1``,
        ``curio.weather@1``, and the model packages
        ``model.curio.ddrnet23-slim@1``, ``model.curio.sam3@1``,
        ``model.curio.tile2net@1``, ``model.scout.deep-umbra@1`` and
        ``model.scout.weather-gnn@1``).
        Example 09's index and its zonal mean are the Weather package's
        nodes, which also bring the python libraries the package's manifest
        owns.
        Example 31's package node is SAM 3's
        Track Objects, and example 33's are Media's Sample Video Frames and
        Split Video and SAM 3's Segment Images. Example 41's is Tile2Net's
        Extract Sidewalks, and example 42's are that and its Screen Tiles.
        Example 52's is Parcel History's Link Lots Across Years. Example 43's
        are three of the View Field package's, views-of-a-city's is its
        fourth, and both and example 44 load with OpenStreetMap Buildings.
        quad-cities-flood-vulnerability's raster nodes are its Raster
        Calculators, Rasterization's, and scenario-comparison-charts' package
        nodes are its nine charts, all the Vega-Lite package's.
        chicago-rain-wind-routing charts its routes with the Vega-Lite
        package's Bars, example 06 its scenarios' mean sunlight, and
        chicago-loop-shadow-towers its scenarios' mean shadow;
        lower-manhattan-park-shade charts its parks with the Vega-Lite
        package's Dots with a range and takes its changes in shadow with
        Raster Calculators, and quad-cities-flood-vulnerability charts with
        the Vega-Lite package's Bars, Points and Grouped bars and takes its
        change in depth with a Raster Calculator.
        Examples 06, 07 and 38 and crown-heights-1550-bedford-shadow list the
        sun's steps and measure shade with the Shade package's nodes, and the
        last takes the shade a tower adds with a Raster Calculator."""
        needs_package_templates = {}
        for path in example_paths():
            spec = json.loads(path.read_text(encoding="utf-8"))
            graph = canonical_graph_from_spec(spec, templates=TEMPLATES)
            foreign = sorted(
                {n.type for n in graph.nodes if not n.type.startswith("curio.builtin/")}
            )
            if foreign:
                needs_package_templates[path.stem] = foreign
        assert list(needs_package_templates) == [
            "06-back-bay-road-sunlight",
            "07-autark-gpu-shader",
            "09-heterogeneous-data-linked-views",
            "10-street-vision-cv-analysis",
            "18-storage-orthorectified-imagery",
            "21-storage-photos-and-videos",
            "22-storage-audio-recordings",
            "24-scout-shadow-model-chicago-loop",
            "31-sideseeing-objects-along-a-walk",
            "33-sideseeing-frames-segments-blocks",
            "38-autark-solstice-sun-two-cities",
            "41-tile2net-south-loop-sidewalks",
            "42-west-loop-sidewalk-review",
            "43-view-field-lower-manhattan",
            "44-views-a-tower-takes",
            "46-manhattan-new-towers",
            "47-central-park-tower-shadows",
            "48-urban-pulse-city-rhythms",
            "49-x-weather-heavy-rain",
            "51-taxivis-new-york-trips",
            "52-downtown-brooklyn-lots",
            "54-lunchtime-sun",
            "chicago-loop-shadow-towers",
            "chicago-rain-wind-routing",
            "crown-heights-1550-bedford-shadow",
            "lower-manhattan-park-shade",
            "quad-cities-flood-vulnerability",
            "scenario-comparison-charts",
            "streets-and-their-sky",
            "views-of-a-city",
        ]
        assert needs_package_templates["43-view-field-lower-manhattan"] == [
            "curio.openstreetmap/openstreetmap-buildings",
            "curio.view-field/estimate-views",
            "curio.view-field/find-views",
            "curio.view-field/train-view-field",
        ]
        assert needs_package_templates["views-of-a-city"] == [
            "curio.openstreetmap/openstreetmap-buildings",
            "curio.view-field/sample-views",
        ]
        assert needs_package_templates["crown-heights-1550-bedford-shadow"] == [
            "curio.rasterization/raster-calculator",
            "curio.shade/measure-shade",
            "curio.shade/sun-steps",
        ]
        assert needs_package_templates["09-heterogeneous-data-linked-views"] == [
            "curio.weather/utci-compute",
            "curio.weather/utci-zonal",
        ]
        assert needs_package_templates["31-sideseeing-objects-along-a-walk"] == [
            "model.curio.sam3/track-objects",
        ]
        assert needs_package_templates["33-sideseeing-frames-segments-blocks"] == [
            "curio.media/split-video",
            "curio.media/video-frames",
            "model.curio.sam3/segment-images",
        ]
        # Its nine charts are the Vega-Lite package's, the grouped bars and the
        # table among them.
        assert needs_package_templates["scenario-comparison-charts"] == [
            "curio.vega-lite/bars-with-error-bars",
            "curio.vega-lite/curves-by-group",
            "curio.vega-lite/donuts",
            "curio.vega-lite/ensemble-strips",
            "curio.vega-lite/grouped-bars",
            "curio.vega-lite/lines-with-band",
            "curio.vega-lite/stacked-bars-with-totals",
            "curio.vega-lite/table",
            "curio.vega-lite/weighted-matrix",
        ]
        # SCOUT's two models are packages with nodes of their own.
        for stem in ("24-scout-shadow-model-chicago-loop", "chicago-loop-shadow-towers", "lower-manhattan-park-shade"):
            assert "model.scout.deep-umbra/accumulated-shadow" in needs_package_templates[stem], stem
        assert needs_package_templates["chicago-rain-wind-routing"] == [
            "curio.vega-lite/bars",
            "model.scout.weather-gnn/weather-routing",
        ]
        assert needs_package_templates["06-back-bay-road-sunlight"] == [
            "curio.shade/measure-shade",
            "curio.shade/sun-steps",
            "curio.vega-lite/bars",
        ]
        for stem in ("07-autark-gpu-shader", "38-autark-solstice-sun-two-cities"):
            assert needs_package_templates[stem] == [
                "curio.shade/measure-shade",
                "curio.shade/sun-steps",
            ], stem
        # SCOUT's raster nodes are Rasterization's: the shadow dataflows
        # rasterize their buildings with it, and the two that take the
        # shadow's statistics and the flood dataflow use its Raster Calculator.
        assert needs_package_templates["24-scout-shadow-model-chicago-loop"] == [
            "curio.rasterization/raster-calculator",
            "curio.rasterization/rasterize-buildings",
            "model.scout.deep-umbra/accumulated-shadow",
        ]
        # chicago-loop-shadow-towers also charts its scenarios with the
        # Vega-Lite package's Bars, and takes its change in shadow with a
        # Raster Calculator.
        assert needs_package_templates["chicago-loop-shadow-towers"] == [
            "curio.rasterization/raster-calculator",
            "curio.rasterization/rasterize-buildings",
            "curio.vega-lite/bars",
            "model.scout.deep-umbra/accumulated-shadow",
        ]
        assert needs_package_templates["lower-manhattan-park-shade"] == [
            "curio.rasterization/raster-calculator",
            "curio.rasterization/rasterize-buildings",
            "curio.vega-lite/dots-with-a-range",
            "model.scout.deep-umbra/accumulated-shadow",
        ]
        assert needs_package_templates["quad-cities-flood-vulnerability"] == [
            "curio.rasterization/raster-calculator",
            "curio.vega-lite/bars",
            "curio.vega-lite/grouped-bars",
            "curio.vega-lite/points",
        ]
        assert declared_dependencies(
            json.loads(
                (REPO_ROOT / "docs/examples/09-heterogeneous-data-linked-views.json").read_text()
            )
        ).packages == ("curio.weather@1",)


class TestExpectedBlockRoundTrip:
    def test_the_expected_block_names_every_node_and_edge(self):
        graph = CanonicalGraph(
            nodes=(
                CNode(type=LOADER, role="loader", executable=True, has_content=True),
                CNode(type=ANALYSIS, role="analysis", executable=True, has_content=True),
            ),
            # The loader feeds the analysis node's second circle, "in_1".
            edges=(CEdge(src=0, dst=1, kind="data", slot=1),),
            sources=Sources(dataset_ids=("data.x",)),
        )
        block = graph.as_expected_dict()
        # Default refs are readable and role-derived, so an intent can name a
        # node a person can find in the walkthrough.
        assert [n["ref"] for n in block["nodes"]] == ["loader1", "analysis1"]
        assert block["edges"] == [
            {"from": "loader1", "to": "analysis1", "kind": "data", "slot": 1}
        ]
        assert block["sources"]["datasetIds"] == ["data.x"]

    def test_two_links_between_the_same_nodes_name_the_views_they_join(self):
        """One chart linked to both maps of an Autark node: a plan that names
        no map has the same link twice, and is refused whole."""
        from utk_curio.backend.app.agents.domain import content
        from utk_curio.backend.app.agents.evaluation import oracle

        def expected(*views):
            return canonical_graph_from_spec({
                "nodes": [{"id": "chart", "type": VEGA}, {"id": "maps", "type": "curio.builtin/autk-grammar"}],
                "edges": [{"source": "chart", "target": "maps", "sourceHandle": "in/out", "targetHandle": f"in/out@{view}"}
                          for view in views],
            }, templates=TEMPLATES).as_expected_dict()

        both = expected("right", "left")
        assert [edge.get("toView") for edge in both["edges"]] == ["left", "right"]
        assert not any("fromView" in edge for edge in both["edges"])
        plan = oracle.plan_for(both)
        parsed, problems = content.parse_dataflow_plan_verbose({"goal": plan.goal, "nodes": list(plan.nodes), "edges": list(plan.edges)})
        assert problems == [] and [edge["toView"] for edge in parsed["edges"]] == ["left", "right"]
        # One link needs no view to be told from another.
        assert "toView" not in expected("left")["edges"][0]

    def test_default_refs_number_each_role_in_canonical_order(self):
        graph = CanonicalGraph(
            nodes=(
                CNode(type=LOADER, role="loader", executable=True, has_content=True),
                CNode(type=LOADER, role="loader", executable=True, has_content=True),
                CNode(type=VEGA, role="visualization", executable=False, has_content=True),
            )
        )
        assert graph.default_refs() == ["loader1", "loader2", "visualization1"]

    def test_refs_must_name_every_node(self):
        graph = CanonicalGraph(
            nodes=(CNode(type=LOADER, role="loader", executable=True, has_content=True),)
        )
        with pytest.raises(ValueError):
            graph.as_expected_dict(refs=["a", "b"])


def _feeding_circles(groups: int, feeders: int, *, charted: int | None = None, swapped: bool = False) -> dict:
    """*groups* copies of one shape: a loader whose rows *feeders* steps take,
    each step handing its rows to its own circle of one node, as each
    scenario's node feeds a chart that compares them. With *charted*, the first
    group's step on that circle also feeds a chart; with *swapped*, the first
    group's first two steps trade circles."""
    nodes, edges = [], []
    for group in range(groups):
        nodes += [_node(f"l{group}", LOADER), _node(f"c{group}", ANALYSIS)]
        for step in range(feeders):
            nodes.append(_node(f"s{group}-{step}", TRANSFORM))
            edges.append(_edge(f"l{group}", f"s{group}-{step}"))
            circle = 1 - step if swapped and group == 0 and step in (0, 1) else step
            edges.append(_edge(f"s{group}-{step}", f"c{group}",
                               targetHandle="in" if circle == 0 else f"in_{circle}"))
    if charted is not None:
        nodes.append(_node("chart", VEGA, content="{}"))
        edges.append(_edge(f"s0-{charted}", "chart"))
    return _spec(nodes, edges)


def _record_searches(monkeypatch) -> list:
    """``(refines outgoing circles, exact)`` for each labeling search a
    canonicalization runs."""
    from utk_curio.backend.app.agents.evaluation import canonical

    runs: list = []
    search = canonical._search_order

    def recording(*args, **kwargs):
        order, exact = search(*args, **kwargs)
        runs.append((kwargs["out_slots"], exact))
        return order, exact

    monkeypatch.setattr(canonical, "_search_order", recording)
    return runs


class TestCanonicalLabeling:
    """The property the first cut of this module got wrong: sorting nodes by
    their attributes is NOT enough. Example 01's three Python Computation
    nodes are attribute-identical, so file order decided their indices and a
    reversed file produced different edges. The labeling below is the fix."""

    def test_identical_nodes_with_different_structure_are_separated(self):
        # One transform feeds two charts; the other feeds one. Same attributes,
        # different structure -- refinement must tell them apart.
        spec = _spec(
            [
                _node("l", LOADER),
                _node("t1", TRANSFORM),
                _node("t2", TRANSFORM),
                _node("v1", VEGA, content="{}"),
                _node("v2", VEGA, content="{}"),
                _node("v3", VEGA, content="{}"),
            ],
            [
                _edge("l", "t1"), _edge("l", "t2"),
                _edge("t1", "v1"), _edge("t1", "v2"), _edge("t2", "v3"),
            ],
        )
        reversed_spec = _spec(
            list(reversed(spec["dataflow"]["nodes"])),
            list(reversed(spec["dataflow"]["edges"])),
        )
        assert canonical_graph_from_spec(spec, templates=TEMPLATES) == (
            canonical_graph_from_spec(reversed_spec, templates=TEMPLATES)
        )

    def test_a_symmetric_fan_out_is_automorphic_so_any_labeling_agrees(self):
        spec = _spec(
            [_node("l", LOADER), _node("a", TRANSFORM), _node("b", TRANSFORM)],
            [_edge("l", "a"), _edge("l", "b")],
        )
        swapped = _spec(
            [_node("l", LOADER), _node("b", TRANSFORM), _node("a", TRANSFORM)],
            [_edge("l", "b"), _edge("l", "a")],
        )
        assert canonical_graph_from_spec(spec, templates=TEMPLATES) == (
            canonical_graph_from_spec(swapped, templates=TEMPLATES)
        )

    def test_input_circles_are_part_of_the_labeling(self):
        """Two inputs into the same node are NOT interchangeable when their
        circles differ -- the labeling must see the circle, or a swapped
        wiring would canonicalize identically and the comparator could never
        report it. Successor of the Merge Flow's slots (#662)."""
        wired = _spec(
            [_node("a", LOADER), _node("b", TRANSFORM), _node("c", ANALYSIS)],
            [_edge("a", "c", targetHandle="in"), _edge("b", "c", targetHandle="in_1")],
        )
        swapped = _spec(
            [_node("a", LOADER), _node("b", TRANSFORM), _node("c", ANALYSIS)],
            [_edge("a", "c", targetHandle="in_1"), _edge("b", "c", targetHandle="in")],
        )
        one = canonical_graph_from_spec(wired, templates=TEMPLATES)
        other = canonical_graph_from_spec(swapped, templates=TEMPLATES)
        assert one != other
        assert sorted(e.slot is None for e in one.edges) == [False, True]
        assert {n.role for n in one.nodes if n.type == ANALYSIS} == {"analysis"}

    def test_steps_that_feed_one_nodes_circles_are_labeled_exactly(self, monkeypatch):
        """The steps of a group differ only in the circle they feed. Refined
        without the circles of their outgoing edges they stay alike, and four
        such groups run the search out of its budget. The labeling searches
        again with those circles refined too, and that order is exact and
        does not depend on the file's order (the fallback of komar41's #914,
        for the scenario comparison charts dataflow)."""
        spec = _feeding_circles(4, 3)
        runs = _record_searches(monkeypatch)
        graph = canonical_graph_from_spec(spec, templates=TEMPLATES)
        assert runs == [(False, False), (True, True)], runs
        assert graph.exact_labeling
        flow = spec["dataflow"]
        reversed_spec = _spec(list(reversed(flow["nodes"])), list(reversed(flow["edges"])))
        assert canonical_graph_from_spec(reversed_spec, templates=TEMPLATES) == graph

    def test_the_second_search_still_tells_the_circles_apart(self):
        """One step of the first group also feeds a chart. Wired into circle 0
        or into circle 1, that is two graphs, and an exact labeling of each
        must keep them apart."""
        one = canonical_graph_from_spec(_feeding_circles(4, 3, charted=0), templates=TEMPLATES)
        other = canonical_graph_from_spec(_feeding_circles(4, 3, charted=0, swapped=True), templates=TEMPLATES)
        assert one.exact_labeling and other.exact_labeling
        assert one != other

    def test_a_graph_the_first_search_labels_exactly_keeps_that_labeling(self, monkeypatch):
        """Three groups fit in the budget, so no second search runs and the
        order is the one the first search gives, as for every shipped example
        before the fallback (their fixtures' expected graphs pin it)."""
        runs = _record_searches(monkeypatch)
        graph = canonical_graph_from_spec(_feeding_circles(3, 3), templates=TEMPLATES)
        assert runs == [(False, True)], runs
        assert graph.exact_labeling

    @pytest.mark.parametrize("path", example_paths(), ids=lambda p: p.stem)
    def test_the_labeling_is_exact_for_every_shipped_example(self, path):
        spec = json.loads(path.read_text(encoding="utf-8"))
        graph = canonical_graph_from_spec(spec, templates=TEMPLATES)
        assert graph.exact_labeling, (
            f"{path.name}: the canonical labeling search hit its budget; a "
            "comparison of this example would be best-effort"
        )

    def test_exactness_is_not_part_of_graph_equality(self):
        one = CanonicalGraph(nodes=(CNode(LOADER, "loader", True, True),), exact_labeling=True)
        other = CanonicalGraph(nodes=(CNode(LOADER, "loader", True, True),), exact_labeling=False)
        assert one == other
