"""dev/129: validating what the sandbox cannot run.

The two documents below are the owner's, from dataflow `00708324` — the Vega
spec Solve wrote and called *solved* (invalid: `'else'` inside an encoding
condition) and the AUTK grammar written beside it, unread.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.domain import document_validation as dv

VEGA = "curio.builtin/vis-vega"
AUTK = "curio.builtin/autk-grammar"
REPO_ROOT = Path(__file__).resolve().parents[4]
#: The label of the box a Vega-Lite package chart's one input comes from, as a run hands
#: it, which the chart's scenario chips write.
TODAY = {"scenario": "s-today", "name": "Today", "color": "#2a9d8f", "rank": 0}

OWNERS_VEGA = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": {"type": "bar"},
    "encoding": {
        "x": {"field": "density", "type": "quantitative"},
        "color": {
            "field": "interacted", "type": "nominal",
            # The defect: `else` is not part of a condition object.
            "condition": {"test": "datum.interacted === '1'", "value": "red",
                          "else": "steelblue"},
        },
    },
})

FIXED_VEGA = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "mark": {"type": "bar"},
    "encoding": {
        "x": {"field": "density", "type": "quantitative"},
        "color": {
            "condition": {"test": "datum.interacted === '1'", "value": "red"},
            "value": "steelblue",
        },
    },
})

OWNERS_AUTK = json.dumps({
    "map": {
        "layerRefs": [{"dataRef": "population_density",
                       "style": {"opacity": 0.8, "fill": True}}],
        "initialView": {"center": [-87.6298, 41.8781], "zoom": 11},
    }
})


def _flood_depth_map(**options) -> dict:
    """A map of one raster layer, written as quad-cities-flood-vulnerability writes its "Flood
    depth (m)" maps, with *options* added to the layer."""
    return {"map": {"layerRefs": [{
        "dataRef": "input_0", "getFnv": "band_1",
        "colorMapInterpolator": "interpolateBlues", "title": "Flood depth (m)",
        **options,
    }]}}


def _gps_fixes_map(**options) -> dict:
    """A map of one points layer, GPS fixes drawn in one color, with *options*
    added to the layer."""
    return {"map": {"layerRefs": [{
        "dataRef": "input_0", "title": "GPS fixes", "color": "#f28e2b",
        **options,
    }]}}


class TestVegaLite:
    def test_the_owners_spec_is_invalid_and_the_message_names_the_property(self):
        verdict = dv.validate(VEGA, OWNERS_VEGA)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "'else' was unexpected" in verdict["detail"]

    def test_the_corrected_spec_is_valid(self):
        assert dv.validate(VEGA, FIXED_VEGA) == {"status": dv.STATUS_VALID}

    def test_a_spec_without_data_is_correct_here(self):
        # Curio injects the node's input at render time, so the schema's
        # "data is required" must not be reported as the author's error.
        assert dv.validate(VEGA, FIXED_VEGA)["status"] == dv.STATUS_VALID
        assert '"data"' not in FIXED_VEGA

    def test_an_authors_own_data_block_is_kept(self):
        spec = json.loads(FIXED_VEGA)
        spec["data"] = {"values": [{"density": 1, "interacted": "0"}]}
        assert dv.validate(VEGA, json.dumps(spec))["status"] == dv.STATUS_VALID

    def test_a_parse_error_is_invalid_with_its_position(self):
        verdict = dv.validate(VEGA, '{"mark": "bar",}')
        assert verdict["status"] == dv.STATUS_INVALID
        assert "not valid JSON" in verdict["detail"]
        assert "line" in verdict["detail"] or "char" in verdict["detail"]

    def test_a_non_object_document_is_invalid(self):
        assert dv.validate(VEGA, "[1, 2]")["status"] == dv.STATUS_INVALID

    def test_altair_missing_degrades_to_unchecked(self, monkeypatch):
        import builtins

        real_import = builtins.__import__

        def _no_altair(name, *a, **k):
            if name == "altair":
                raise ImportError("no altair here")
            return real_import(name, *a, **k)

        monkeypatch.setattr(builtins, "__import__", _no_altair)
        verdict = dv.validate(VEGA, FIXED_VEGA)
        assert verdict["status"] == dv.STATUS_UNCHECKED
        assert "altair is unavailable" in verdict["why"]


class TestAutkGrammar:
    """Against the grammar's own JSON Schema, vendored from autk-grammar, plus
    the one rule no schema form states: the document must run something."""

    def test_the_owners_grammar_is_valid(self):
        # Also the canary for open additional properties: its "initialView" is
        # a key the schema does not name.
        assert dv.validate(AUTK, OWNERS_AUTK) == {"status": dv.STATUS_VALID}

    def test_a_document_naming_nothing_is_invalid(self):
        for grammar in ({}, {"layers": []}, {"compute": []}, {"data": []}):
            verdict = dv.validate(AUTK, json.dumps(grammar))
            assert verdict["status"] == dv.STATUS_INVALID, grammar
            assert '"map"' in verdict["detail"]
            assert "layerRefs" in verdict["detail"] and "dataRef" in verdict["detail"]

    def test_a_map_with_no_layers_renders_nothing_and_is_invalid(self):
        for grammar in ({"map": {}}, {"map": {"layerRefs": []}},
                        {"map": [{"layerRefs": []}]}):
            verdict = dv.validate(AUTK, json.dumps(grammar))
            assert verdict["status"] == dv.STATUS_INVALID, grammar
            assert "layerRefs" in verdict["detail"]

    def test_a_layer_without_a_dataref_is_invalid(self):
        verdict = dv.validate(AUTK, json.dumps({"map": {"layerRefs": [{"style": {}}]}}))
        assert verdict["status"] == dv.STATUS_INVALID
        assert "dataRef" in verdict["detail"]

    def test_a_missing_field_is_named_where_it_belongs(self):
        verdict = dv.validate(AUTK, json.dumps({"map": {}}))
        assert verdict["detail"].startswith('map: missing "layerRefs"')
        verdict = dv.validate(AUTK, json.dumps({"map": {"layerRefs": [{}]}}))
        assert verdict["detail"].startswith('map.layerRefs[0]: missing "dataRef"')

    @pytest.mark.parametrize("grammar", [
        {"map": [{"layerRefs": [{"dataRef": "input_0"}]}]},
        {"plot": {"dataRef": "input_0", "mark": "bar", "axis": ["name", "value"]}},
        {"compute": [{"dataRef": "input_0", "attributes": {"h": "properties.height"},
                      "wgslFunction": "return h * 2.0;", "outputColumnName": "h2"}]},
        {"data": [{"type": "csv", "csvFileUrl": "a.csv", "outputTableName": "t"}]},
    ], ids=["map-list", "plot", "compute", "data"])
    def test_one_document_per_family_is_valid(self, grammar):
        assert dv.validate(AUTK, json.dumps(grammar)) == {"status": dv.STATUS_VALID}

    @pytest.mark.parametrize("grammar,named", [
        ({"plot": {"dataRef": "input_0", "mark": "treemap", "axis": ["a"]}}, "treemap"),
        ({"plot": {"dataRef": "input_0", "mark": "bar", "axis": []}}, "plot.axis"),
        ({"compute": [{"dataRef": "input_0", "attributes": {},
                       "wgslFunction": "return 1.0;"}]}, "outputColumnName"),
        # The type selects a source's fields: a join needs the table it joins.
        ({"data": [{"type": "join", "dataRef": "x"}]}, "joinDataRef"),
    ], ids=["plot-mark", "plot-axis", "compute-output", "data-type"])
    def test_one_document_per_family_is_invalid_and_says_why(self, grammar, named):
        verdict = dv.validate(AUTK, json.dumps(grammar))
        assert verdict["status"] == dv.STATUS_INVALID
        assert named in verdict["detail"]

    def test_a_compute_pass_is_told_what_its_own_kind_of_pass_lacks(self, monkeypatch):
        # autk-grammar 5 lists a GPGPU pass and a render pass by reference, and
        # a GPGPU pass names its output one of two ways.
        from utk_curio.backend.app.agents.domain import contracts
        from utk_curio.backend.tests._support import autk_schemas

        schema = autk_schemas.passes_by_reference(contracts.load_autk_schema())
        monkeypatch.setattr(contracts, "load_autk_schema", lambda *_args, **_kwargs: schema)
        gpgpu = dv.validate(AUTK, json.dumps({"compute": [
            {"dataRef": "input_0", "attributes": {}, "wgslFunction": "return 1.0;"}]}))
        assert gpgpu == {"status": dv.STATUS_INVALID,
                         "detail": 'compute[0]: missing one of "outputColumnName" or "outputColumns"'}
        shader = dv.validate(AUTK, json.dumps({"compute": [
            {"dataRef": "input_0", "attributes": {}, "outputColumnName": "h"}]}))
        assert shader["status"] == dv.STATUS_INVALID
        assert shader["detail"].startswith('compute[0]: missing "wgslFunction"')
        # A render pass is told what a render pass lacks, once a node runs one:
        # until then the key check refuses it first (test_autk_grammar_keys.py).
        monkeypatch.setattr(contracts, "AUTK_NOT_RUN_YET", (), raising=False)
        render = dv.validate(AUTK, json.dumps({"compute": [{"type": "render", "outputTableName": "v"}]}))
        assert render == {"status": dv.STATUS_INVALID,
                          "detail": 'compute[0]: missing "layers", "viewpoints" and "aggregation"'}

    @pytest.mark.parametrize("document", [
        {"layout": {"type": "horizontal"}},
        {"links": [{"source": "heights", "target": "city"}]},
    ], ids=["layout", "links"])
    def test_a_layout_or_links_alone_run_nothing(self, monkeypatch, document):
        # A layout arranges views and links join them: neither loads, computes
        # or draws, so a document of one alone runs nothing, once a node runs
        # them; until then the key check refuses them first.
        from utk_curio.backend.app.agents.domain import agent_text, contracts

        monkeypatch.setattr(contracts, "AUTK_NOT_RUN_YET", (), raising=False)
        verdict = dv.validate(AUTK, json.dumps(document))
        shape = contracts.render_autk_shape(contracts.load_autk_schema())
        assert verdict == {"status": dv.STATUS_INVALID,
                           "detail": agent_text.message("document.autk-runs-nothing", shape=shape)}

    def test_the_widened_compute_forms_are_valid(self):
        grammar = {"compute": [{
            "dataRef": "input_0",
            "attributes": {"h": "properties.height"},
            "wgslFunction": ["let x = h;", "// a comment", "return x;"],
            "uniforms": {"sun": {"fromFeature": {"layer": "sun", "path": "properties.alt",
                                                 "iterate": "batched"}, "default": 0}},
            "uniformMatrices": {"box": {"fromFeature": {"layer": "zones", "path": "geometry"},
                                        "cols": 2}},
            "outputColumnName": "shade",
        }]}
        assert dv.validate(AUTK, json.dumps(grammar)) == {"status": dv.STATUS_VALID}

    def test_keys_the_schema_does_not_name_are_allowed(self):
        grammar = {"note": "x", "map": {"layerRefs": [{"dataRef": "t", "custom": 1}],
                                        "initialView": {"zoom": 3}}}
        assert dv.validate(AUTK, json.dumps(grammar)) == {"status": dv.STATUS_VALID}

    @pytest.mark.parametrize("value,where", [
        ([1], "map.layerRefs[0].colorMapRange"),
        ([1, 2, 3], "map.layerRefs[0].colorMapRange"),
        ([3, 3], "map.layerRefs[0].colorMapRange"),
        (["0", "5"], "map.layerRefs[0].colorMapRange[0]"),
    ], ids=["one-end", "three-ends", "equal-ends", "not-numbers"])
    def test_a_layers_color_range_is_two_different_numbers(self, value, where):
        """autk-grammar 4.4.0's ``colorMapRange`` is ``[low, high]``, the ends
        of a layer's color scale. Keys the schema does not name are allowed, so
        under a schema without it any value passed."""
        verdict = dv.validate(AUTK, json.dumps(_flood_depth_map(colorMapRange=value)))
        assert verdict["status"] == dv.STATUS_INVALID
        assert verdict["detail"].startswith(f"{where}: ")

    def test_a_layers_color_range_is_never_written_with_a_category_domain(self):
        """A categorical scheme ignores ``colorMapRange``, so the grammar
        refuses it beside ``colorMapDomain``, the categories' own list."""
        document = _flood_depth_map(colorMapRange=[0, 5], colorMapDomain=["a", "b"])
        verdict = dv.validate(AUTK, json.dumps(document))
        assert verdict["status"] == dv.STATUS_INVALID
        assert verdict["detail"].startswith("map.layerRefs[0]: ")
        assert "colorMapDomain" in verdict["detail"]

    def test_a_points_layer_takes_a_point_size_in_meters(self):
        """autk-grammar 4.5.0's ``pointSize`` is the radius of each point of a
        points layer, in meters on the ground."""
        assert dv.validate(AUTK, json.dumps(_gps_fixes_map(pointSize=2))) == {"status": dv.STATUS_VALID}

    @pytest.mark.parametrize("value", [0, -1, "2"], ids=["zero", "negative", "text"])
    def test_a_point_size_is_a_number_above_zero(self, value):
        """A radius of 0 or less, or one written as text, is refused where it
        is. Keys the schema does not name are allowed, so under a schema
        without ``pointSize`` any value passed."""
        verdict = dv.validate(AUTK, json.dumps(_gps_fixes_map(pointSize=value)))
        assert verdict["status"] == dv.STATUS_INVALID
        assert verdict["detail"].startswith("map.layerRefs[0].pointSize: ")

    def test_at_most_five_complaints_are_reported(self):
        grammar = {"map": {"layerRefs": [{} for _ in range(8)]}}
        detail = dv.validate(AUTK, json.dumps(grammar))["detail"]
        assert detail.count('missing "dataRef"') == dv._MAX_SCHEMA_ERRORS

    def test_jsonschema_missing_degrades_to_unchecked(self, monkeypatch):
        import builtins

        real_import = builtins.__import__

        def _no_jsonschema(name, *a, **k):
            if name == "jsonschema":
                raise ImportError("no jsonschema here")
            return real_import(name, *a, **k)

        dv.validate(AUTK, OWNERS_AUTK)  # anything cached is already warm
        monkeypatch.setattr(builtins, "__import__", _no_jsonschema)
        verdict = dv.validate(AUTK, OWNERS_AUTK)
        assert verdict["status"] == dv.STATUS_UNCHECKED
        assert "jsonschema is unavailable" in verdict["why"]

    def test_an_unreadable_schema_degrades_to_unchecked(self, monkeypatch):
        from utk_curio.backend.app.agents.domain import contracts

        def _missing():
            raise FileNotFoundError("autk-grammar.v1.json")

        monkeypatch.setattr(contracts, "load_autk_schema", _missing)
        verdict = dv.validate(AUTK, OWNERS_AUTK)
        assert verdict["status"] == dv.STATUS_UNCHECKED
        assert "could not be read" in verdict["why"]


#: What autk-grammar says, and so an Autark node's error and the agents'
#: document check, of two plots of one table without ids, and of a link whose
#: target names no map (``src/tests/adapters/node/autkOneView.test.tsx``).
PLOTS_WITHOUT_IDS = 'Two plots of the table "input_0" have no id; give each plot an id.'
NO_SUCH_MAP = 'Link target "town" is not the id of a map of this specification.'
A_MAP = {"layerRefs": [{"dataRef": "input_0"}]}
A_PLOT = {"dataRef": "input_0", "mark": "bar", "axis": ["name", "value"]}


class TestSeveralViewsPerNode:
    """An Autark node draws every map and plot of its document, so a document
    with several is valid, unless its views break a rule of autk-grammar's,
    which is refused before it is written, with the words the node's own
    error says."""

    @pytest.mark.parametrize("count", [2, 3])
    def test_a_document_with_several_maps_is_valid(self, count):
        verdict = dv.validate(AUTK, json.dumps({"map": [A_MAP] * count}))
        assert verdict == {"status": dv.STATUS_VALID}

    @pytest.mark.parametrize("count", [2, 3])
    def test_several_plots_of_one_table_without_ids_are_refused_with_the_fix(self, count):
        verdict = dv.validate(AUTK, json.dumps({"plot": [A_PLOT] * count}))
        assert verdict == {"status": dv.STATUS_INVALID, "detail": PLOTS_WITHOUT_IDS}

    @pytest.mark.parametrize("count", [2, 3])
    def test_several_plots_of_one_table_with_ids_are_valid(self, count):
        plots = [{**A_PLOT, "id": f"plot{n}"} for n in range(count)]
        assert dv.validate(AUTK, json.dumps({"plot": plots})) == {"status": dv.STATUS_VALID}

    @pytest.mark.parametrize("grammar", [
        {"map": A_MAP, "plot": A_PLOT},
        {"map": [A_MAP], "plot": A_PLOT},
        {"map": A_MAP, "plot": [A_PLOT]},
    ], ids=["map-and-plot", "map-list-and-plot", "map-and-plot-list"])
    def test_a_document_with_a_map_and_a_plot_is_valid(self, grammar):
        assert dv.validate(AUTK, json.dumps(grammar)) == {"status": dv.STATUS_VALID}

    @pytest.mark.parametrize("grammar", [
        {"map": [A_MAP, {"layerRefs": [{}]}], "plot": [A_PLOT, A_PLOT]},
        {"plot": [A_PLOT, {"dataRef": "input_0", "mark": "pie", "axis": ["a"]}]},
        {"map": {"layerRefs": [{}]}, "plot": [A_PLOT, {**A_PLOT, "mark": "pie"}]},
    ], ids=["maps", "plots", "map-and-plot"])
    def test_the_views_are_checked_before_the_schema_is_applied(self, grammar):
        # The fix is to name the plots, so the views' own errors wait.
        assert dv.validate(AUTK, json.dumps(grammar)) == {"status": dv.STATUS_INVALID, "detail": PLOTS_WITHOUT_IDS}

    @pytest.mark.parametrize("grammar", [
        {"map": A_MAP}, {"map": [A_MAP]}, {"plot": A_PLOT}, {"plot": [A_PLOT]},
    ], ids=["map", "map-list", "plot", "plot-list"])
    def test_one_view_and_a_list_of_one_are_valid(self, grammar):
        assert dv.validate(AUTK, json.dumps(grammar)) == {"status": dv.STATUS_VALID}, grammar

    def test_a_layout_and_links_between_the_views_are_valid(self):
        grammar = {
            "layout": {"type": "grid", "columns": 2, "gap": 8},
            "map": [{**A_MAP, "id": "city"}, {**A_MAP, "id": "town"}],
            "plot": {**A_PLOT, "id": "heights"},
            "links": [{"source": "heights", "target": "city"}, {"source": "heights", "target": "town", "layer": "input_0"}],
        }
        assert dv.validate(AUTK, json.dumps(grammar)) == {"status": dv.STATUS_VALID}

    @pytest.mark.parametrize(("grammar", "sentence"), [
        ({"plot": [A_PLOT, A_PLOT]}, PLOTS_WITHOUT_IDS),
        ({"map": {**A_MAP, "id": "city"}, "plot": {**A_PLOT, "id": "heights"},
          "links": [{"source": "heights", "target": "town"}]}, NO_SUCH_MAP),
    ], ids=["plots", "link"])
    def test_the_refusal_says_the_fix_in_its_own_sentence(self, grammar, sentence):
        verdict = dv.validate(AUTK, json.dumps(grammar))
        text = dv.refusal_text(AUTK, verdict)
        assert f"does not validate: {sentence.removesuffix('.')}. Fix exactly that" in text


def _shipped_autk_documents() -> list:
    """Every Autark node's content in the shipped examples, as (where, content).

    A dataflow's node is read as a run reads it, with its references resolved
    (#662): a spec that places a widget as a value, ``"height_factor":
    [!! height_factor !!]``, is not JSON until a run gives it the widget's value.
    A package's Autark node, such as Media's Mosaic Map, is one as well.
    """
    from utk_curio.backend.app.execution.workflow_spec import normalize_type, parse_workflow_dict

    found = []

    def _is_autark(node_type):
        return isinstance(node_type, str) and normalize_type(node_type) == "AUTK_GRAMMAR"

    def _resolver(doc):
        flow = doc.get("dataflow") if isinstance(doc, dict) else None
        if not isinstance(flow, dict) or not isinstance(flow.get("nodes"), list):
            return {}
        spec = parse_workflow_dict(doc)
        return {node.id: (lambda node=node: spec.node_code(node, "json")) for node in spec.nodes}

    def _walk(value, where, resolve):
        if isinstance(value, dict):
            if _is_autark(value.get("type")) and isinstance(value.get("content"), str):
                read = resolve.get(value.get("id"))
                found.append((f"{where}#{value.get('id')}", read() if read else value["content"]))
            for child in value.values():
                _walk(child, where, resolve)
        elif isinstance(value, list):
            for child in value:
                _walk(child, where, resolve)

    for path in sorted((REPO_ROOT / "docs" / "examples").rglob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        _walk(doc, path.relative_to(REPO_ROOT), _resolver(doc))
    return found


def _draws_a_legend(ref: dict) -> bool:
    """Whether a map layer may show a legend: autk-grammar turns the legend on
    for a layer that colours by a column (``getFnv``) or names a scheme
    (``colorMapInterpolator``), and ``"isColorMap"`` decides when it is written.
    A layer drawn in one ``color``, or in its ``scenario``'s, shows none."""
    if "isColorMap" in ref:
        return ref["isColorMap"] is True
    if ref.get("color") or ref.get("scenario"):
        return False
    return bool(ref.get("getFnv") or ref.get("colorMapInterpolator"))


class TestShippedAutarkDocuments:
    def test_every_shipped_document_is_valid(self):
        documents = _shipped_autk_documents()
        assert len(documents) >= 28
        refused = {where: verdict for where, content in documents
                   if (verdict := dv.validate(AUTK, content))["status"] != dv.STATUS_VALID}
        assert refused == {}

    def test_every_shipped_legend_names_what_it_shows(self):
        """#771: autk-map titles a legend with its layer's id, the layer's table
        unless it has a title, so a map of a node's input read ``input_0`` and
        an OpenStreetMap layer its table (``table_osm_roads``). Every shipped
        layer that shows a legend names it with autk-grammar's ``title``."""
        untitled, legends = [], 0
        for where, content in _shipped_autk_documents():
            maps = json.loads(content).get("map") or []
            for map_spec in maps if isinstance(maps, list) else [maps]:
                for ref in map_spec.get("layerRefs") or []:
                    if not _draws_a_legend(ref):
                        continue
                    legends += 1
                    title = ref.get("title")
                    if not isinstance(title, str) or not title.strip() or re.fullmatch(r"input_\d+", title.strip()):
                        untitled.append(f"{where} {ref.get('dataRef')} (colours by {ref.get('getFnv')!r})")
        assert legends >= 23
        assert untitled == [], "map layers whose legend has no title:\n  " + "\n  ".join(untitled)


class TestRouting:
    def test_a_passive_boxes_marker_is_nothing_to_write(self):
        for kind in ("curio.builtin/data-pool", "curio.builtin/vis-simple"):
            verdict = dv.validate(kind, "not controllable")
            assert verdict["status"] == dv.STATUS_UNCHECKED
            assert verdict["passive"] is True

    def test_a_data_export_is_code_an_agent_writes_not_a_passive_box(self):
        """Its code writes the file its Download saves: a marker in its place
        is no content, and the node is never passed over as passive."""
        for kind in ("curio.builtin/data-export", "curio.builtin/data-export@1"):
            assert dv.validate(kind, "not controllable")["passive"] is False
            assert dv.validate(kind, "not controllable", content_kind="code")["passive"] is False

    def test_passive_is_the_rosters_content_kind(self):
        # A template that authors nothing is passive, whatever its name.
        assert dv.validate("acme.flows/fan-in", "not controllable",
                           content_kind="none")["passive"] is True
        # And the roster's kind wins over the offline tables, which call a
        # data-pool passive.
        assert dv.validate("curio.builtin/data-pool", "not controllable",
                           content_kind="note")["passive"] is False

    def test_an_empty_document_is_now_refused_for_a_grammar_kind(self):
        # dev/134 corrects dev/129 here: for a kind that HAS a validator, "no
        # document" is not "cannot be checked" — it is a refusal the loop must
        # correct, because the node needs a document and nothing is written
        # until one arrives. See TestProseIsARefusalNotAnUnchecked below.
        assert dv.validate(VEGA, "")["status"] == dv.STATUS_INVALID
        assert dv.validate(VEGA, None)["status"] == dv.STATUS_INVALID

    def test_a_kind_with_no_validator_says_so(self):
        verdict = dv.validate("curio.builtin/data-loading", "print(1)")
        assert verdict["status"] == dv.STATUS_UNCHECKED
        assert "no document validator exists for data-loading" in verdict["why"]

    def test_versioned_and_legacy_kind_spellings_route(self):
        assert dv.validate("curio.builtin/vis-vega@2", OWNERS_VEGA)["status"] == dv.STATUS_INVALID
        assert dv.validate("VIS_VEGA", OWNERS_VEGA)["status"] == dv.STATUS_INVALID
        assert dv.canonical_suffix("pkg/autk-grammar@1") == "autk-grammar"

    def test_the_refusal_names_the_document_kind_and_the_rule(self):
        verdict = dv.validate(VEGA, OWNERS_VEGA)
        text = dv.refusal_text(VEGA, verdict)
        assert text.startswith("document refused")
        assert "Vega-Lite document" in text
        assert "'else' was unexpected" in text
        assert "nothing is written to the node until it validates" in text


class TestTheWriteGateInTheLoop:
    """dev/129: an invalid document is a ROUND, a valid one is written with a
    stronger claim, and one nothing can check is NOT written."""

    def _rounds(self, app, node_type, replies, **kw):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        node = {"id": "n1", "type": node_type, "goal": "Density chart", "content": ""}
        spec = {"dataflow": {"nodes": [node], "edges": [], "name": "wf", "task": "t"}}
        return _rounds(app, node, replies=replies, exec_fn=kw.pop("exec_fn", None) or _Exec(),
                       spec=spec, **kw)

    def test_an_invalid_vega_document_is_corrected_within_the_loop(self, app, tmp_curio):
        events, outcome, inputs = self._rounds(
            app, VEGA, [OWNERS_VEGA, FIXED_VEGA],
        )
        kinds = [a["kind"] for a in outcome["attempts"]]
        assert kinds[0] == "document-invalid"
        assert outcome["verdict"] == "not-executable"
        assert (outcome["evidence"] or {}).get("documentValidated") == "vis-vega"
        assert outcome["candidate"] == FIXED_VEGA
        # The refused document rides the trail with the validator's complaint.
        assert "'else' was unexpected" in outcome["attempts"][0]["detail"]
        assert outcome["attempts"][0]["code"] == OWNERS_VEGA
        # And the correction was told exactly what to fix.
        assert "document refused" in inputs[1]["validationError"]

    def test_a_corrected_charts_attempts_say_its_grammar_validated_its_last_round(self, app, tmp_curio):
        """The round whose document its grammar validated ran nothing and
        failed nothing. Its attempt, and its row on the attempts card that
        Solve this node shows when an earlier round failed, carry the
        validation, never the runner's reason that the sandbox runs no code
        of its kind."""
        from utk_curio.backend.app.agents.domain import content

        _events, outcome, _inputs = self._rounds(app, VEGA, [OWNERS_VEGA, FIXED_VEGA])
        assert len(outcome["attempts"]) == 2, outcome["attempts"]
        last = outcome["attempts"][-1]
        assert last["verdict"] == "not-executable" and last.get("documentValidated") == "vis-vega", last
        assert "detail" not in last, last
        part = content.make_solve_attempts_part(
            node_id="n1", label="Density chart", attachment_id=None, rounds=outcome["rounds"],
            stopped_by=outcome.get("stoppedBy") or "", attempts=outcome["attempts"], verdict=outcome["verdict"],
        )
        refused, validated = part["attempts"]
        # The round that failed keeps the validator's complaint and its code.
        assert "'else' was unexpected" in refused["error"] and refused["code"] == OWNERS_VEGA, refused
        assert validated["documentValidated"] == "vis-vega" and validated["error"] == "", validated
        assert validated["code"] == FIXED_VEGA, validated

    def test_a_kind_with_no_validator_is_reported_unchecked(self, app, tmp_curio):
        events, outcome, inputs = self._rounds(
            app, "curio.builtin/some-package-grammar", ['{"whatever": 1}'],
        )
        assert outcome["verdict"] == "not-executable"
        assert "no document validator exists" in (outcome["evidence"] or {}).get(
            "documentUnchecked", ""
        )
        assert (outcome["evidence"] or {}).get("documentPassive") is False

    def test_a_passive_box_marker_stays_passive(self, app, tmp_curio):
        events, outcome, inputs = self._rounds(
            app, "curio.builtin/vis-simple", ["not controllable"],
        )
        assert (outcome["evidence"] or {}).get("documentPassive") is True

    def test_an_invalid_autk_grammar_is_corrected_too(self, app, tmp_curio):
        events, outcome, inputs = self._rounds(
            app, AUTK, ['{"map": {"layerRefs": []}}', OWNERS_AUTK],
        )
        assert [a["kind"] for a in outcome["attempts"]][0] == "document-invalid"
        assert (outcome["evidence"] or {}).get("documentValidated") == "autk-grammar"
        assert outcome["candidate"] == OWNERS_AUTK

    # #662: a document is checked as it is drawn, its references resolved.
    _WITH_WIDGET = (
        '{"$schema": "https://vega.github.io/schema/vega-lite/v6.json", '
        '"mark": {"type": "bar", "opacity": [!! opacity !!]}, '
        '"title": "Season: [!! season !!]", '
        '"encoding": {"x": {"field": "density", "type": "quantitative"}}}'
    )

    def _widget_rounds(self, app, replies):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        node = {
            "id": "n1", "type": VEGA, "goal": "Density chart", "content": "",
            "metadata": {"widgets": [
                {"name": "opacity", "type": "slider", "default": 0.5, "options": {"min": 0, "max": 1}},
                {"name": "season", "type": "text", "default": "winter"},
            ]},
        }
        spec = {"dataflow": {"nodes": [node], "edges": [], "name": "wf", "task": "t"}}
        return _rounds(app, node, replies=replies, exec_fn=_Exec(), spec=spec)

    def test_a_document_that_places_its_widgets_is_checked_with_their_values(self, app, tmp_curio):
        """Unresolved, a bare reference is not JSON and the document was refused;
        resolved, it is the document the canvas draws, and it is valid. What is
        written keeps the references, so the Widgets tab still sets them."""
        events, outcome, inputs = self._widget_rounds(app, [self._WITH_WIDGET])
        assert "document-invalid" not in [a.get("kind") for a in outcome["attempts"]]
        assert len(inputs) == 1, "the first document was accepted: no correction round"
        assert (outcome["evidence"] or {}).get("documentValidated") == "vis-vega"
        assert outcome["candidate"] == self._WITH_WIDGET

    def test_a_reference_the_node_cannot_resolve_is_a_round_naming_it(self, app, tmp_curio):
        broken = self._WITH_WIDGET.replace("[!! opacity !!]", "[!! alpha !!]")
        events, outcome, inputs = self._widget_rounds(app, [broken, self._WITH_WIDGET])
        assert [a["kind"] for a in outcome["attempts"]][0] == "document-invalid"
        assert "this node has no widget named alpha" in outcome["attempts"][0]["detail"]
        assert "this node has no widget named alpha" in inputs[1]["validationError"]
        assert outcome["candidate"] == self._WITH_WIDGET

    #: Each scenario's mean trips, in its box's color and order, through the
    #: scenario chips, which are not JSON until they are resolved.
    _WITH_SCENARIO_CHIPS = (
        '{"$schema": "https://vega.github.io/schema/vega-lite/v6.json", "data": {"name": "inputs"}, '
        '"mark": "bar", "encoding": {'
        '"x": {"field": "scenario_name", "type": "nominal", "sort": [!! scenario order !!]}, '
        '"y": {"field": "daily_trips", "type": "quantitative", "aggregate": "mean"}, '
        '"color": {"field": "scenario_name", "type": "nominal", "scale": [!! scenario colors !!]}}}'
    )

    def test_a_chart_written_with_the_scenario_chips_is_checked_with_its_boxes(self, app, tmp_curio):
        """The node's inputs come from two boxes: the check resolves the chips
        over them, as the canvas draws the chart, and writes the chips."""
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        node = {"id": "n1", "type": VEGA, "goal": "Trips per scenario", "content": ""}
        plans = [
            {"id": "today", "type": "curio.builtin/python-computation", "content": "return input_0", "title": "Today"},
            {"id": "bus", "type": "curio.builtin/python-computation", "content": "return input_0", "title": "Bus"},
        ]
        spec = {"dataflow": {
            "nodes": [*plans, node], "name": "wf", "task": "t",
            "edges": [
                {"id": "e1", "source": "today", "target": "n1", "targetHandle": "in"},
                {"id": "e2", "source": "bus", "target": "n1", "targetHandle": "in_1"},
            ],
            "scenarios": [
                {"id": "s-today", "name": "Today", "color": "#2a9d8f", "nodes": ["today"]},
                {"id": "s-bus", "name": "Bus lanes", "color": "#e76f51", "nodes": ["bus"]},
            ],
        }}
        events, outcome, inputs = _rounds(app, node, replies=[self._WITH_SCENARIO_CHIPS], exec_fn=_Exec(), spec=spec)
        assert "document-invalid" not in [a.get("kind") for a in outcome["attempts"]], outcome["attempts"]
        assert (outcome["evidence"] or {}).get("documentValidated") == "vis-vega"
        assert outcome["candidate"] == self._WITH_SCENARIO_CHIPS


class TestTheScenarioChipsAreCheckedResolved:
    """A Vega-Lite or Autark document the agents write may hold the scenario
    chips (``[!! scenario colors !!]``, ``[!! scenario order !!]``,
    ``[!! scenario text_colors !!]``, ``[!! scenario input_1 !!]``), the
    dataset ``inputs`` (``[!! inputs !!]``) and its fields
    (``[!! inputs.daily_trips !!]``), which are not JSON until they are
    resolved. With no dataflow to resolve them over, the check reads each as a
    value of its shape, so the rest of the document is checked: the dataset
    chip as the name ``inputs``, whose rows carry the columns the stack adds."""

    COLUMNS = ["mode", "daily_trips"]
    CHART = (
        '{"$schema": "https://vega.github.io/schema/vega-lite/v6.json", "data": {"name": "inputs"}, '
        '"layer": [{"mark": {"type": "bar", "stroke": [!! scenario input_1 !!]}, "encoding": {'
        '"x": {"field": "scenario_name", "type": "nominal", "sort": [!! scenario order !!]}, '
        '"y": {"field": [!! inputs.daily_trips !!], "type": "quantitative", "aggregate": "mean"}, '
        '"color": {"field": "scenario_name", "type": "nominal", "scale": [!! scenario colors !!]}}}, '
        '{"mark": "text", "encoding": {"x": {"field": "scenario_name", "type": "nominal"}, '
        '"text": {"field": "daily_trips", "type": "quantitative", "aggregate": "mean"}, '
        '"color": {"field": "scenario_name", "type": "nominal", "scale": [!! scenario text_colors !!]}}}]}'
    )

    #: A chart as the Vega-Lite package's are written: its dataset by its chip, its scenarios
    #: by the chips that list them all, and no chip that names a circle.
    CHIP_CHART = (
        '{"$schema": "https://vega.github.io/schema/vega-lite/v6.json", "data": {"name": "[!! inputs !!]"}, '
        '"layer": [{"mark": "bar", "encoding": {'
        '"x": {"field": "scenario_name", "type": "nominal", "sort": [!! scenario order !!]}, '
        '"y": {"field": [!! inputs.daily_trips !!], "type": "quantitative", "aggregate": "mean"}, '
        '"color": {"field": "scenario_name", "type": "nominal", "scale": [!! scenario colors !!]}}}, '
        '{"mark": "text", "encoding": {"x": {"field": "scenario_name", "type": "nominal"}, '
        '"text": {"field": "daily_trips", "type": "quantitative", "aggregate": "mean"}, '
        '"color": {"field": "scenario_name", "type": "nominal", "scale": [!! scenario text_colors !!]}}}]}'
    )

    def test_a_chart_with_the_chips_is_valid(self):
        verdict = dv.validate("curio.vega-lite/bars", self.CHART, grammar_id="vega-lite", columns=self.COLUMNS)
        assert verdict == {"status": dv.STATUS_VALID}

    def test_a_chart_reading_the_dataset_by_its_chip_is_valid(self):
        """``scenario_name`` is a column of ``inputs``'s rows, not of the
        node's inputs: the chip stands in as that name, inside quotes or
        standing on its own."""
        for chart in (self.CHIP_CHART, self.CHIP_CHART.replace('"[!! inputs !!]"', "[!! inputs !!]")):
            verdict = dv.validate("curio.vega-lite/bars", chart, grammar_id="vega-lite", columns=self.COLUMNS)
            assert verdict == {"status": dv.STATUS_VALID}, (chart, verdict)

    def test_a_field_its_inputs_lack_is_still_refused_beside_the_dataset_chip(self):
        chart = self.CHIP_CHART.replace("[!! inputs.daily_trips !!]", "[!! inputs.trips !!]")
        verdict = dv.validate("curio.vega-lite/bars", chart, grammar_id="vega-lite", columns=self.COLUMNS)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "reads 'trips'" in verdict["detail"]

    def test_a_field_of_inputs_its_inputs_lack_is_still_refused(self):
        chart = self.CHART.replace("[!! inputs.daily_trips !!]", "[!! inputs.trips !!]")
        verdict = dv.validate("curio.vega-lite/bars", chart, grammar_id="vega-lite", columns=self.COLUMNS)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "reads 'trips'" in verdict["detail"]

    def test_a_map_whose_layer_writes_its_input_s_scenario_color_is_valid(self):
        document = '{"map": {"layerRefs": [{"dataRef": "input_1", "color": "[!! scenario input_1 !!]"}]}}'
        assert dv.validate(AUTK, document) == {"status": dv.STATUS_VALID}

    def test_a_scale_chip_inside_quotes_is_refused_in_its_own_words(self):
        """Not the schema's reading of the chip left as text."""
        chart = self.CHART.replace('"scale": [!! scenario colors !!]', '"scale": "[!! scenario colors !!]"')
        verdict = dv.validate("curio.vega-lite/bars", chart, grammar_id="vega-lite", columns=self.COLUMNS)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "[!! scenario colors !!] is a scale, not text. Use it outside quotes." in verdict["detail"]

    def test_a_chip_no_scenario_chip_is_called_is_refused_in_its_own_words(self):
        """Not as a document that is no JSON."""
        chart = self.CHART.replace("[!! scenario order !!]", "[!! scenario ordre !!]")
        verdict = dv.validate("curio.vega-lite/bars", chart, grammar_id="vega-lite", columns=self.COLUMNS)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "[!! scenario ordre !!] names no scenario chip." in verdict["detail"]
        assert "not valid JSON" not in verdict["detail"]


class TestProseIsARefusalNotAnUnchecked:
    """dev/134, from `e72c7080`: the child replied the sentence "not
    controllable" for an autk-grammar node and it was WRITTEN as the grammar.
    For a kind with a validator that reply is a refusal — the loop asks again
    with the shape named — and nothing is written until a document arrives."""

    def test_the_not_controllable_marker_is_refused_for_a_grammar_kind(self):
        verdict = dv.validate("curio.builtin/autk-grammar", "not controllable")
        assert verdict["status"] == dv.STATUS_INVALID
        assert "no document here at all" in verdict["detail"]
        assert "layerRefs" in verdict["detail"]  # the shape is named
        assert "dataRef" in verdict["detail"]

    def test_the_attempt_trail_keeps_the_map_example(self):
        # The trail cuts each detail shorter than the refusal itself.
        from utk_curio.backend.app.agents.application.solve import budgets as services

        verdict = dv.validate(AUTK, "not controllable")
        head = dv.refusal_text(AUTK, verdict)[:services.ATTEMPT_DETAIL_CHARS]
        assert '"layerRefs"' in head and '"dataRef"' in head

    def test_empty_content_is_refused_for_a_grammar_kind(self):
        verdict = dv.validate("curio.builtin/vis-vega", "   ")
        assert verdict["status"] == dv.STATUS_INVALID
        assert "$schema" in verdict["detail"]
        # And the Vega contract the runtime imposes is stated, not implied.
        assert "Curio injects this node's input as the data" in verdict["detail"]

    def test_prose_is_refused_with_what_was_expected(self):
        verdict = dv.validate(
            "curio.builtin/vis-vega",
            "I cannot produce a chart without knowing the columns.",
        )
        assert verdict["status"] == dv.STATUS_INVALID
        assert "prose, not a document" in verdict["detail"]
        assert "I cannot produce a chart" in verdict["detail"]

    def test_a_wired_kind_keeps_its_unchecked_and_passive_answer(self):
        # vis-simple/data-pool have no validator: "unchecked" keeps its narrow
        # meaning, and dev/134 stops them being asked at all.
        for node_type in ("curio.builtin/vis-simple", "curio.builtin/data-pool"):
            verdict = dv.validate(node_type, "not controllable")
            assert verdict["status"] == dv.STATUS_UNCHECKED
            assert verdict["passive"] is True

    def test_a_grammar_with_no_validator_is_unchecked_not_refused(self):
        verdict = dv.validate("pkg.custom/plotly-view", '{"data": []}',
                              grammar_id="plotly")
        assert verdict["status"] == dv.STATUS_UNCHECKED
        assert "plotly" in verdict["why"]


class TestRoutingByGrammarId:
    def test_the_roster_grammar_routes_a_third_party_vega_node(self):
        spec = '{"mark": "bar", "encoding": {"x": {"field": "a", "type": "quantitative"}}}'
        assert dv.validate("pkg.custom/chart", spec, grammar_id="vega-lite")["status"] == dv.STATUS_VALID
        assert dv.grammar_of("pkg.custom/chart", "vega-lite") == "vega-lite"

    def test_the_suffix_is_the_offline_fallback(self):
        assert dv.grammar_of("curio.builtin/vis-vega@2") == "vega-lite"
        assert dv.grammar_of("curio.builtin/autk-grammar") == "autk-grammar"
        assert dv.grammar_of("curio.builtin/data-pool") is None

    def test_the_refusal_text_names_the_grammar(self):
        text = dv.refusal_text(
            "pkg.custom/chart", {"detail": "boom"}, grammar_id="vega-lite",
        )
        assert "Vega-Lite" in text and "boom" in text


class TestVegaFieldReferences:
    """dev/129 F3, closed. The owner's chart was schema-valid and plotted
    nothing: it encoded a column that does not exist."""

    COLUMNS = ["community", "area_numbe", "population", "density"]

    def _spec(self, y_field: str) -> str:
        import json as _json

        return _json.dumps({
            "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
            "mark": "bar",
            "encoding": {
                "x": {"field": "density", "type": "quantitative"},
                "y": {"field": y_field, "type": "nominal", "sort": "-x"},
            },
        })

    def test_an_unknown_field_is_invalid_and_the_columns_are_named(self):
        verdict = dv.validate(
            "curio.builtin/vis-vega", self._spec("neighborhood"), columns=self.COLUMNS,
        )
        assert verdict["status"] == dv.STATUS_INVALID
        assert "encoding.y.field reads 'neighborhood'" in verdict["detail"]
        assert "available columns: area_numbe, community, density, population" in verdict["detail"]

    def test_the_same_spec_with_a_real_column_is_valid(self):
        assert dv.validate(
            "curio.builtin/vis-vega", self._spec("community"), columns=self.COLUMNS,
        )["status"] == dv.STATUS_VALID

    def test_the_runtime_fields_curio_adds_are_allowed(self):
        import json as _json

        spec = _json.dumps({
            "mark": "bar",
            "encoding": {
                "x": {"field": "density", "type": "quantitative"},
                "color": {"field": "interacted", "type": "nominal"},
                "tooltip": [{"field": "__row_index__", "type": "quantitative"}],
            },
        })
        assert dv.validate("curio.builtin/vis-vega", spec, columns=self.COLUMNS)[
            "status"] == dv.STATUS_VALID

    def test_a_column_a_transform_creates_is_allowed(self):
        import json as _json

        spec = _json.dumps({
            "mark": "bar",
            "transform": [
                {"calculate": "datum.population / 1000", "as": "pop_k"},
                {"aggregate": [{"op": "mean", "field": "density", "as": "mean_density"}],
                 "groupby": ["community"]},
            ],
            "encoding": {
                "x": {"field": "mean_density", "type": "quantitative"},
                "y": {"field": "community", "type": "nominal"},
            },
        })
        assert dv.validate("curio.builtin/vis-vega", spec, columns=self.COLUMNS)[
            "status"] == dv.STATUS_VALID

    def test_a_transform_groupby_on_an_unknown_column_is_invalid(self):
        import json as _json

        spec = _json.dumps({
            "mark": "bar",
            "transform": [{"aggregate": [{"op": "mean", "field": "density", "as": "m"}],
                           "groupby": ["nabe"]}],
            "encoding": {"x": {"field": "m", "type": "quantitative"}},
        })
        verdict = dv.validate("curio.builtin/vis-vega", spec, columns=self.COLUMNS)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "groupby[0] reads 'nabe'" in verdict["detail"]

    def test_a_layered_spec_is_walked(self):
        import json as _json

        spec = _json.dumps({
            "layer": [
                {"mark": "bar",
                 "encoding": {"x": {"field": "density", "type": "quantitative"}}},
                {"mark": "text",
                 "encoding": {"text": {"field": "ghost", "type": "nominal"}}},
            ],
        })
        verdict = dv.validate("curio.builtin/vis-vega", spec, columns=self.COLUMNS)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "'ghost'" in verdict["detail"]

    def test_an_opaque_transform_skips_the_field_check(self):
        import json as _json

        spec = _json.dumps({
            "mark": "bar",
            "transform": [{"fold": ["population", "density"]}],
            "encoding": {"x": {"field": "key", "type": "nominal"},
                         "y": {"field": "value", "type": "quantitative"}},
        })
        # `fold` creates key/value columns this module cannot enumerate: the
        # schema still decides, and no field is refused on a guess.
        assert dv.validate("curio.builtin/vis-vega", spec, columns=self.COLUMNS)[
            "status"] == dv.STATUS_VALID

    def test_unknown_columns_skip_the_check_entirely(self):
        assert dv.validate(
            "curio.builtin/vis-vega", self._spec("neighborhood"), columns=None,
        )["status"] == dv.STATUS_VALID
        assert dv.validate(
            "curio.builtin/vis-vega", self._spec("neighborhood"), columns=[],
        )["status"] == dv.STATUS_VALID

    def test_a_repeat_spec_names_no_column_and_is_not_refused(self):
        import json as _json

        spec = _json.dumps({
            "repeat": {"column": ["density", "population"]},
            "spec": {"mark": "bar",
                     "encoding": {"x": {"field": {"repeat": "column"},
                                        "type": "quantitative"}}},
        })
        assert dv.validate("curio.builtin/vis-vega", spec, columns=self.COLUMNS)[
            "status"] == dv.STATUS_VALID


class TestTheColumnsOfTheInputsDataset:
    """A spec that names the dataset ``inputs`` reads every input's rows,
    stacked (``stack_inputs`` in ``utk_curio/sandbox/util/scenario_stack.py``):
    beside the inputs' own columns, each row carries ``__input__``,
    ``scenario`` and ``scenario_name``. A chart an agent writes over them, as
    the Vega-Lite package's charts are written, reads those columns in its views of ``inputs``
    and is not refused for it; a view of one input's own dataset has only that
    input's columns. A value input's rows hold its value under ``value``, but
    the stack refuses a value beside a table, and the check knows only tables'
    columns: so ``value`` is a column only when a table has one."""

    #: The street plans' columns, as their outputs' schemas list them.
    COLUMNS = ["mode", "daily_trips"]

    def _spec(self, **top) -> dict:
        return {
            "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
            "mark": "bar",
            "encoding": {
                "x": {"field": "scenario_name", "type": "nominal"},
                "y": {"field": "daily_trips", "type": "quantitative", "aggregate": "mean"},
                "color": {"field": "scenario_name", "type": "nominal"},
                "detail": {"field": "__input__", "type": "nominal"},
                "tooltip": [{"field": "scenario", "type": "nominal"}],
            },
            **top,
        }

    def _verdict(self, spec: dict, node_type: str = "curio.vega-lite/bars") -> dict:
        return dv.validate(node_type, json.dumps(spec), grammar_id="vega-lite", columns=self.COLUMNS)

    def test_a_spec_that_reads_inputs_may_use_the_columns_the_stack_adds(self):
        assert self._verdict(self._spec(data={"name": "inputs"})) == {"status": dv.STATUS_VALID}

    def test_so_may_a_spec_whose_layer_reads_inputs(self):
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
            "layer": [{"data": {"name": "inputs"}, **{k: v for k, v in self._spec().items() if k != "$schema"}}],
        }
        assert self._verdict(spec) == {"status": dv.STATUS_VALID}

    def test_a_value_no_table_has_is_refused(self):
        """Two tables stacked hold no ``value``: a chart of it draws nothing."""
        spec = self._spec(data={"name": "inputs"})
        spec["encoding"]["y"] = {"field": "value", "type": "quantitative"}
        verdict = self._verdict(spec)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "encoding.y.field reads 'value'" in verdict["detail"]

    def test_a_tables_own_value_column_is_read(self):
        spec = self._spec(data={"name": "inputs"})
        spec["encoding"]["y"] = {"field": "value", "type": "quantitative"}
        verdict = dv.validate("curio.vega-lite/bars", json.dumps(spec), grammar_id="vega-lite",
                              columns=[*self.COLUMNS, "value"])
        assert verdict == {"status": dv.STATUS_VALID}

    def test_a_column_no_input_has_is_still_refused(self):
        spec = self._spec(data={"name": "inputs"})
        spec["encoding"]["y"]["field"] = "trips"
        verdict = self._verdict(spec)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "encoding.y.field reads 'trips'" in verdict["detail"]

    def test_a_spec_that_does_not_read_inputs_is_held_to_its_inputs_columns(self):
        verdict = self._verdict(self._spec(), node_type=VEGA)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "reads 'scenario_name'" in verdict["detail"]

    def test_a_view_of_one_inputs_own_dataset_has_only_its_columns(self):
        """Beside a view of ``inputs``, a view of ``input_0`` that encodes
        ``scenario_name`` reads a column its rows lack."""
        stacked = {k: v for k, v in self._spec(data={"name": "inputs"}).items() if k != "$schema"}
        own = {
            "data": {"name": "input_0"},
            "mark": "bar",
            "encoding": {
                "x": {"field": "scenario_name", "type": "nominal"},
                "y": {"field": "daily_trips", "type": "quantitative"},
            },
        }
        verdict = self._verdict({"$schema": "https://vega.github.io/schema/vega-lite/v6.json",
                                 "hconcat": [stacked, own]})
        assert verdict["status"] == dv.STATUS_INVALID
        assert "hconcat[1].encoding.x.field reads 'scenario_name'" in verdict["detail"]

    #: Each chart whose Combine is a widget, and its other column widgets set to
    #: columns the street plans have.
    COUNTED = {
        "bars": {},
        "grouped-bars": {"x": "mode"},
        "lines": {"x": "mode", "x_type": "nominal"},
        "pie": {},
        "lollipops": {},
    }

    @pytest.mark.parametrize("template_id", sorted(COUNTED))
    def test_a_count_reads_no_column(self, template_id):
        """Combine's count counts each scenario's rows. An encoding whose
        aggregate is ``count`` reads no field, since Vega-Lite's count draws
        ``__count`` whatever the field names, so a chart whose measure is left
        at its widget's default name is not refused for it."""
        from utk_curio.backend.app.execution.code_references import resolve_references

        package = REPO_ROOT / "packages" / "curio.vega-lite@1"
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        (template,) = [t for t in manifest["templates"] if t["id"] == template_id]
        values = {**self.COUNTED[template_id], "combine": "count"}
        widgets = [dict(w, value=values[w["name"]]) if w["name"] in values else w for w in template["widgets"]]
        spec, problems = resolve_references(
            (package / template["source"]).read_text(encoding="utf-8"),
            widgets=widgets, language="json", inputs=[{"slot": 0, "scenario": TODAY}],
        )
        assert not problems, problems
        measure = "value" if template_id in ("pie", "lollipops") else "y"
        # The measure left at its default name, a column the plans lack.
        assert f'"field": "{measure}"' in spec and '"aggregate": "count"' in spec
        verdict = dv.validate(f"curio.vega-lite/{template_id}", spec, grammar_id="vega-lite", columns=self.COLUMNS)
        assert verdict == {"status": dv.STATUS_VALID}

    def test_the_columns_are_the_ones_the_stack_writes(self):
        """The stack writes ``value`` too, for an input that is a value, which
        no table the check knows stands beside."""
        from utk_curio.sandbox.util import scenario_stack as stack

        assert dv.INPUTS_DATASET == "inputs"
        assert dv.INPUTS_FIELDS == (stack.INPUT_COLUMN, stack.SCENARIO_COLUMN, stack.NAME_COLUMN)
        assert stack.VALUE_COLUMN not in dv.INPUTS_FIELDS


def _geotable(goal: str, circle: int) -> dict:
    """A flood scenario's districts, a GeoDataFrame, as Solve hands its preview on."""
    return {
        "goal": goal, "circle": circle, "outputDataType": "geodataframe",
        "schema": {"kind": "geotable", "rowCount": 3,
                   "columns": [{"name": "district", "dtype": "str"},
                               {"name": "flooded_m", "dtype": "float"},
                               {"name": "geometry", "dtype": "geometry"}],
                   "sampleRows": [{"district": "Centro", "flooded_m": 0.4, "geometry": "<Polygon>"}]},
    }


class TestTheInputsDatasetHoldsNoGeometry:
    """``inputs`` stacks a GeoDataFrame's rows without its geometry
    (``stack_inputs`` in ``utk_curio/sandbox/util/scenario_stack.py``,
    ``stackInputs`` in ``utils/scenarios/stackedInputs.ts``), so a view that
    reads ``inputs`` and draws ``geometry`` draws nothing. Solve refuses it as it
    writes it, from the same input schemas the request was handed, and names the
    dataset that keeps the geometry. It does so whatever transforms the view
    runs, the Table's fold among them, unless one of them makes that column, as
    a lookup from ``input_0`` does. A view that reads one input's own dataset
    still draws it, and a column one input holds as text is still a column."""

    UPSTREAM = [_geotable("Flooded districts today", 0), _geotable("Flooded districts with levees", 1)]

    SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json"
    #: Each scenario's mean flood depth, over ``inputs``.
    BARS = {
        "data": {"name": "inputs"},
        "mark": "bar",
        "encoding": {
            "x": {"field": "scenario_name", "type": "nominal"},
            "y": {"field": "flooded_m", "type": "quantitative", "aggregate": "mean"},
            "color": {"field": "scenario_name", "type": "nominal"},
        },
    }
    #: The districts, colored by scenario, over ``inputs``: nothing to draw.
    MAP_OF_INPUTS = {
        "data": {"name": "inputs"},
        "mark": "geoshape",
        "encoding": {
            "shape": {"field": "geometry", "type": "geojson"},
            "color": {"field": "scenario_name", "type": "nominal"},
        },
    }

    def _document(self, spec: dict) -> str:
        return json.dumps({"$schema": self.SCHEMA, **spec})

    def _rounds(self, app, replies, upstream):
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        node = {"id": "n1", "type": VEGA, "goal": "Flooded districts by scenario", "content": ""}
        spec = {"dataflow": {"nodes": [node], "edges": [], "name": "wf", "task": "t"}}
        return _rounds(app, node, replies=replies, exec_fn=_Exec(), spec=spec,
                       extra_inputs={"upstreamOutputs": upstream})

    def test_a_map_of_inputs_is_refused_for_the_geometry_the_stack_leaves_out(self, app, tmp_curio):
        refused, bars = self._document(self.MAP_OF_INPUTS), self._document(self.BARS)
        events, outcome, inputs = self._rounds(app, [refused, bars], self.UPSTREAM)
        kinds = [a.get("kind") for a in outcome["attempts"]]
        assert kinds[:1] == ["document-invalid"], kinds
        detail = outcome["attempts"][0]["detail"]
        assert "encoding.shape.field reads 'geometry'" in detail
        assert "the dataset 'inputs' stacks its inputs' rows without their geometry" in detail
        assert "input_0" in detail
        assert "without their geometry" in inputs[1]["validationError"]
        assert outcome["candidate"] == bars

    def test_a_view_that_reads_its_own_input_still_draws_its_geometry(self, app, tmp_curio):
        own = {
            "data": {"name": "input_0"},
            "mark": "geoshape",
            "encoding": {
                "shape": {"field": "geometry", "type": "geojson"},
                "color": {"field": "flooded_m", "type": "quantitative"},
            },
        }
        document = self._document({"hconcat": [own, self.BARS]})
        events, outcome, inputs = self._rounds(app, [document], self.UPSTREAM)
        assert "document-invalid" not in [a.get("kind") for a in outcome["attempts"]]
        assert outcome["candidate"] == document

    def test_a_column_named_geometry_one_input_holds_as_text_is_still_read(self, app, tmp_curio):
        outlines = {
            "goal": "District outlines as text", "circle": 1, "outputDataType": "dataframe",
            "schema": {"kind": "table", "rowCount": 3,
                       "columns": [{"name": "district", "dtype": "str"},
                                   {"name": "geometry", "dtype": "str"}],
                       "sampleRows": [{"district": "Centro", "geometry": "POLYGON ((0 0, 1 0, 1 1, 0 0))"}]},
        }
        spec = json.loads(json.dumps(self.BARS))
        spec["encoding"]["tooltip"] = [{"field": "geometry", "type": "nominal"}]
        document = self._document(spec)
        events, outcome, inputs = self._rounds(app, [document], [self.UPSTREAM[0], outlines])
        assert "document-invalid" not in [a.get("kind") for a in outcome["attempts"]]
        assert outcome["candidate"] == document

    def _table(self, columns: list) -> str:
        """The Vega-Lite package's Table, listing *columns*, without the newline its source file
        ends with, which the loop does not keep in what it writes."""
        from utk_curio.backend.app.execution.code_references import resolve_references

        package = REPO_ROOT / "packages" / "curio.vega-lite@1"
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        (template,) = [t for t in manifest["templates"] if t["id"] == "table"]
        spec, problems = resolve_references(
            (package / template["source"]).read_text(encoding="utf-8"),
            widgets=[dict(w, value=columns) for w in template["widgets"]], language="json",
            inputs=[{"slot": 0, "scenario": TODAY}],
        )
        assert not problems, problems
        return spec.strip()

    def test_a_table_of_inputs_is_refused_for_the_geometry_it_lists(self, app, tmp_curio):
        """The Table folds the columns it lists, a transform whose outputs this
        module cannot name, but a geometry among them is still one ``inputs``
        lacks, and its cells would be empty."""
        refused = self._table(["scenario_name", "district", "geometry"])
        listed = self._table(["scenario_name", "district", "flooded_m"])
        events, outcome, inputs = self._rounds(app, [refused, listed], self.UPSTREAM)
        kinds = [a.get("kind") for a in outcome["attempts"]]
        assert kinds[:1] == ["document-invalid"], kinds
        assert "transform[2].fold[2] reads 'geometry'" in outcome["attempts"][0]["detail"]
        assert outcome["candidate"] == listed

    def test_a_view_of_inputs_that_looks_up_an_inputs_geometry_draws_it(self, app, tmp_curio):
        """A lookup from ``input_0`` brings its geometry to each row of
        ``inputs``, so that view has it."""
        document = self._document({
            "data": {"name": "inputs"},
            "transform": [{"lookup": "district", "from": {
                "data": {"name": "input_0"}, "key": "district", "fields": ["geometry"],
            }}],
            "mark": "geoshape",
            "encoding": {
                "shape": {"field": "geometry", "type": "geojson"},
                "color": {"field": "scenario_name", "type": "nominal"},
            },
        })
        events, outcome, inputs = self._rounds(app, [document], self.UPSTREAM)
        assert "document-invalid" not in [a.get("kind") for a in outcome["attempts"]]
        assert outcome["candidate"] == document


def _rain_table(circle: int) -> dict:
    """A scenario's rain and cost, a table whose rain column's name holds a
    dot, as Solve hands its preview on."""
    return {
        "goal": "Rain and cost", "circle": circle, "outputDataType": "dataframe",
        "schema": {"kind": "table", "rowCount": 1,
                   "columns": [{"name": "rain.mm", "dtype": "float"}, {"name": "cost", "dtype": "float"}],
                   "sampleRows": [{"rain.mm": 45.0, "cost": 90.0}]},
    }


class TestAColumnWhoseNameHoldsADot:
    """Vega-Lite reads a ``.`` or a ``[`` in a field as a path into the row
    (issue 1042), and the column ``rain.mm`` is written ``rain\\.mm``. Where
    Vega-Lite escapes a field itself (an aggregate, a bin transform, a
    condition's test), ``rain.mm`` draws the column too. So a field names a
    column when its text, or its text unescaped, is the column's name: both
    spellings pass, and a path through a column, ``zone.id`` beside a column
    ``zone``, names none. Solve checks a Vega-Lite package chart's spec with its chips
    written as the canvas writes them."""

    SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json"
    COLUMNS = ["rain.mm", "cost", "zone"]

    def _verdict(self, spec: dict, columns=None, geometry=None) -> dict:
        return dv.validate(VEGA, json.dumps({"$schema": self.SCHEMA, **spec}),
                           columns=columns or self.COLUMNS, geometry_columns=geometry)

    def _bars(self, field: str) -> dict:
        return {
            "transform": [{"aggregate": [{"op": "mean", "field": field, "as": "mean_rain"}], "groupby": ["zone"]}],
            "mark": "bar",
            "encoding": {
                "x": {"field": "zone", "type": "nominal"},
                "y": {"field": "mean_rain", "type": "quantitative"},
                "tooltip": [{"field": "zone"}],
            },
        }

    def test_an_escaped_field_reads_the_column_it_names(self):
        spec = {
            "transform": [{"joinaggregate": [{"op": "max", "field": "rain\\.mm", "as": "top"}],
                           "groupby": ["zone"]}],
            "mark": "point",
            "encoding": {"x": {"field": "rain\\.mm", "type": "quantitative"},
                         "y": {"field": "top", "type": "quantitative"}},
        }
        assert self._verdict(spec) == {"status": dv.STATUS_VALID}
        assert self._verdict(self._bars("rain\\.mm")) == {"status": dv.STATUS_VALID}

    def test_a_dotted_column_written_as_it_is_passes_where_vega_lite_escapes_it_itself(self):
        """Vega-Lite 6 draws these over the column ``rain.mm``: an aggregate
        transform, an aggregated encoding, a bin transform and a condition's
        test each escape the field before they read it."""
        assert self._verdict(self._bars("rain.mm")) == {"status": dv.STATUS_VALID}
        encoded = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "zone", "type": "nominal"},
                "y": {"field": "rain.mm", "type": "quantitative", "aggregate": "mean"},
            },
        }
        assert self._verdict(encoded) == {"status": dv.STATUS_VALID}
        binned = {
            "transform": [{"bin": True, "field": "rain.mm", "as": "rain_bin"}],
            "mark": "bar",
            "encoding": {"x": {"field": "rain_bin", "type": "quantitative"}},
        }
        assert self._verdict(binned) == {"status": dv.STATUS_VALID}
        conditioned = {
            "mark": "point",
            "encoding": {
                "x": {"field": "cost", "type": "quantitative"},
                "color": {"condition": {"test": {"field": "rain.mm", "gt": 50}, "value": "red"}, "value": "grey"},
            },
        }
        assert self._verdict(conditioned) == {"status": dv.STATUS_VALID}

    def test_a_path_through_a_column_names_no_column_and_is_refused(self):
        """``zone.id`` beside a column ``zone`` reads ``datum.zone.id``,
        which no row holds."""
        through_zone = {"mark": "point", "encoding": {"x": {"field": "zone.id", "type": "nominal"}}}
        verdict = self._verdict(through_zone)
        assert verdict["status"] == dv.STATUS_INVALID
        assert "encoding.x.field reads 'zone.id', which is not a column" in verdict["detail"]
        through_place = {"mark": "point", "encoding": {"x": {"field": "place.name", "type": "nominal"}}}
        verdict = self._verdict(through_place, columns=["place", "cost"])
        assert verdict["status"] == dv.STATUS_INVALID
        assert "encoding.x.field reads 'place.name', which is not a column" in verdict["detail"]

    def test_a_dotted_geometry_is_left_out_of_inputs_unless_a_lookup_brings_it_by_its_escaped_name(self):
        draws = {
            "data": {"name": "inputs"},
            "mark": "geoshape",
            "encoding": {"shape": {"field": "the\\.geom", "type": "geojson"}},
        }
        refused = self._verdict(draws, columns=["zone", "the.geom"], geometry=["the.geom"])
        assert refused["status"] == dv.STATUS_INVALID
        assert "encoding.shape.field reads 'the.geom', a geometry column" in refused["detail"]
        # The column's name as it is, the other spelling that names it.
        plain = {**draws, "encoding": {"shape": {"field": "the.geom", "type": "geojson"}}}
        refused = self._verdict(plain, columns=["zone", "the.geom"], geometry=["the.geom"])
        assert refused["status"] == dv.STATUS_INVALID
        assert "encoding.shape.field reads 'the.geom', a geometry column" in refused["detail"]
        looked_up = {
            **draws,
            "transform": [{"lookup": "zone", "from": {
                "data": {"name": "input_0"}, "key": "zone", "fields": ["the\\.geom"],
            }}],
        }
        assert self._verdict(looked_up, columns=["zone", "the.geom"], geometry=["the.geom"]) == {
            "status": dv.STATUS_VALID}

    def test_solve_checks_a_bars_chart_with_its_widget_naming_a_dotted_column_escaped(
        self, app, tmp_curio, monkeypatch,
    ):
        """The Vega-Lite package's Bars, its Y widget set to ``rain.mm``: Solve resolves its
        chips as the canvas does for a Vega-Lite chart, the template's grammar,
        so the document it checks reads ``rain\\.mm``, and it is valid."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        package = REPO_ROOT / "packages" / "curio.vega-lite@1"
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        (template,) = [t for t in manifest["templates"] if t["id"] == "bars"]
        document = (package / template["source"]).read_text(encoding="utf-8").strip()
        monkeypatch.setattr(packages_service, "available_templates", lambda *args, **kwargs: [{
            "id": "curio.vega-lite/bars", "executable": False, "engine": "python",
            "contentKind": "grammar", "grammar": "vega-lite",
        }])
        checked: list = []
        validate = dv.validate

        def recording(node_type, content, **kwargs):
            checked.append(content)
            return validate(node_type, content, **kwargs)

        monkeypatch.setattr(dv, "validate", recording)
        widgets = [dict(w, value="rain.mm") if w["name"] == "y" else w for w in template["widgets"]]
        node = {"id": "n1", "type": "curio.vega-lite/bars", "goal": "Rain by scenario", "content": "",
                "metadata": {"widgets": widgets}}
        # Each scenario's table on a circle of its own, as the chart reads them
        # stacked: the two tables Solve hands on as the node's upstream.
        feeds = [{"id": f"rain-{circle}", "type": "curio.builtin/python-computation", "content": "return 1"}
                 for circle in (0, 1)]
        edges = [{"id": f"e-rain-{circle}", "source": f"rain-{circle}", "target": "n1", "sourceHandle": "out",
                  "targetHandle": "in" if circle == 0 else f"in_{circle}"} for circle in (0, 1)]
        spec = {"dataflow": {"nodes": [*feeds, node], "edges": edges, "name": "wf", "task": "t"}}
        events, outcome, inputs = _rounds(app, node, replies=[document], exec_fn=_Exec(), spec=spec,
                                          extra_inputs={"upstreamOutputs": [_rain_table(0), _rain_table(1)]})
        assert checked, "Solve checked no document"
        assert '"field": "rain\\\\.mm"' in checked[-1]
        assert "document-invalid" not in [a.get("kind") for a in outcome["attempts"]]
        assert (outcome["evidence"] or {}).get("documentValidated") == "bars"
        assert outcome["candidate"] == document

    def test_solve_refuses_a_bars_chart_with_no_input_in_its_dataset_chips_words(
        self, app, tmp_curio, monkeypatch,
    ):
        """The Vega-Lite package's Bars with no edge in the saved dataflow: its dataset chip,
        ``[!! inputs !!]``, has nothing to stack, so each round is refused in
        the chip's own words before the document is checked. Each reply is the
        template with a description of its own, so no round repeats another
        and each is resolved on its own."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.tests.test_agents.test_verified_rounds import _Exec, _rounds

        package = REPO_ROOT / "packages" / "curio.vega-lite@1"
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        (template,) = [t for t in manifest["templates"] if t["id"] == "bars"]
        document = (package / template["source"]).read_text(encoding="utf-8").strip()
        monkeypatch.setattr(packages_service, "available_templates", lambda *args, **kwargs: [{
            "id": "curio.vega-lite/bars", "executable": False, "engine": "python",
            "contentKind": "grammar", "grammar": "vega-lite",
        }])
        checked: list = []
        validate = dv.validate

        def recording(node_type, content, **kwargs):
            checked.append(content)
            return validate(node_type, content, **kwargs)

        monkeypatch.setattr(dv, "validate", recording)
        node = {"id": "n1", "type": "curio.vega-lite/bars", "goal": "Rain by scenario", "content": "",
                "metadata": {"widgets": template["widgets"]}}
        spec = {"dataflow": {"nodes": [node], "edges": [], "name": "wf", "task": "t"}}
        replies = [
            document.replace('"$schema": ', f'"description": "Rain by scenario, take {take}",\n  "$schema": ', 1)
            for take in range(1, 5)
        ]
        assert len(set(replies)) == 4
        events, outcome, inputs = _rounds(app, node, replies=replies, exec_fn=_Exec(), spec=spec,
                                          extra_inputs={"upstreamOutputs": [_rain_table(0), _rain_table(1)]})
        refusal = "[!! inputs !!]: this node has no input to stack. Connect one to an input circle."
        kinds = [a.get("kind") for a in outcome["attempts"]]
        assert kinds and set(kinds) == {"document-invalid"}, outcome["attempts"]
        assert all(refusal in a["detail"] for a in outcome["attempts"]), outcome["attempts"]
        assert refusal in inputs[1]["validationError"]
        assert checked == [], "the document was checked although its chip does not resolve"
        assert (outcome["evidence"] or {}).get("documentValidated") is None
