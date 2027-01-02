"""autk-grammar 5.5.0's compute ``writeBack`` and sources ``after: 'compute'``,
and 5.5.1's heatmap entries, reach Curio's agents as an Autark node runs them.

A pass of any kind keeps its result in autk-db with ``writeBack``, and a source
with ``after: 'compute'`` runs once the passes have run, so it reads what they
kept there. So the ``autark`` skill gives both keys in the schema's words, the
reply schema a provider holds a reply to keeps both, in both flavors, and the
agents' document check takes both. What the grammar's run refuses, the check
refuses first, in the words the node's run says: a source after compute that
reads a table a pass writes without ``writeBack``, an ``after`` other than
``'compute'``, and a heatmap's ``groupBy`` entry with no ``aggregateFn``, which
the skill says every entry names, the reply schema requires, in both flavors,
and grammar 5.7.0's schema requires too. The check also refuses, in the run's
words, what grammar 5.7.2's run refuses of a map's ``legend``, which its schema
only describes: ``legend`` on two layers of a map, and on a layer of a map
whose ``showUi`` is ``false`` or hides the legend alone; and it takes the
legends the run takes. Everything is imported inside each test, so a checkout
without it fails each test on its own.
"""
from __future__ import annotations

import json

import pytest

AUTK = "curio.builtin/autk-grammar"

#: Documents of passes that keep their results in autk-db, and sources after compute that read them.
DOCUMENTS = {
    "a clusters pass kept in autk-db, counted by a SQL query after compute and plotted": {
        "data": [{
            "type": "sql", "outputTableName": "block_sizes", "after": "compute",
            "query": "SELECT properties->'compute'->>'block' AS block, count(*) AS buildings FROM blocks GROUP BY block",
        }],
        "compute": [{"type": "clusters", "dataRef": "input_0", "outputColumnName": "block", "outputTableName": "blocks",
                     "layerType": "polygons", "writeBack": True}],
        "plot": {"dataRef": "block_sizes", "mark": "bar", "axis": ["block", "buildings"]},
    },
    "windows kept in autk-db, binned by a heatmap after compute and drawn alone": {
        "data": [{"type": "heatmap", "outputTableName": "window_density", "joinDataRef": "windows",
                  "near": {"distance": 30}, "grid": {"rows": 4, "columns": 4}, "after": "compute"}],
        "compute": [{"type": "windows", "dataRef": "input_0", "floors": 3, "outputTableName": "windows",
                     "writeBack": True}],
        "map": {"layerRefs": [{"dataRef": "window_density", "getFnv": "count.windows"}]},
    },
    "a GPGPU pass in place kept in autk-db, joined onto zones after compute": {
        "data": [{"type": "join", "dataRef": "input_1", "joinDataRef": "input_0", "after": "compute",
                  "groupBy": [{"column": "compute.y", "aggregateFn": "max"}]}],
        "compute": [{"dataRef": "input_0", "attributes": {"x": "x"}, "wgslFunction": "return x * 2.0;",
                     "outputColumnName": "y", "writeBack": True}],
        "map": {"layerRefs": [{"dataRef": "input_1", "getFnv": "sjoin.max.input_0.compute.y"}]},
    },
}

#: What the grammar's run refuses in documents its schema takes, and the words it refuses them in.
REFUSED = [
    pytest.param(
        {"data": [{"type": "join", "dataRef": "input_1", "joinDataRef": "blocks", "after": "compute"}],
         "compute": [{"type": "clusters", "dataRef": "input_0", "outputColumnName": "block", "outputTableName": "blocks"}],
         "map": {"layerRefs": [{"dataRef": "input_1"}]}},
        'Data source 0 (join) runs after compute and reads "blocks", which compute pass 0 writes without '
        'writeBack, so autk-db holds "blocks" without that pass\'s result. Set writeBack: true on the pass.',
        id="a-source-after-compute-reading-a-table-no-pass-kept",
    ),
    *(pytest.param(
        {"data": [{**source, "after": "compute"}],
         "compute": [{"type": "clusters", "dataRef": "input_0", "outputColumnName": "block", "outputTableName": "blocks"}],
         "map": {"layerRefs": [{"dataRef": "input_0"}]}},
        f'Data source 0 ({source["type"]}) runs after compute and reads "blocks", which compute pass 0 writes without '
        'writeBack, so autk-db holds "blocks" without that pass\'s result. Set writeBack: true on the pass.',
        id=f"a-{source['type']}-source-after-compute-reading-a-table-no-pass-kept",
    ) for source in (
        {"type": "streets", "dataRef": "blocks", "outputTableName": "pieces"},
        {"type": "nearby", "dataRef": "input_0", "joinDataRef": "blocks", "distance": 20, "sum": ["calls"]},
        {"type": "corners", "dataRef": "blocks", "outputTableName": "corners"},
    )),
    pytest.param(
        {"data": [{"type": "heatmap", "outputTableName": "heat", "joinDataRef": "input_0",
                   "near": {"distance": 500}, "grid": {"rows": 2, "columns": 2},
                   "groupBy": [{"column": "*", "aggregateFn": "count"}, {"column": "severity"}]}],
         "map": {"layerRefs": [{"dataRef": "heat", "getFnv": "count.input_0"}]}},
        'Heatmap "heat": the groupBy entry for column "severity" has no aggregateFn to combine the rows near a cell, '
        "and a cell holds one value; use sum, avg, count, min, max or weighted.",
        id="a-heatmap-entry-without-an-aggregate",
    ),
    pytest.param(
        # The first map shows its one legend; the second's layers, known by a title and by a dataRef, each set it.
        {"map": [
            {"layerRefs": [{"dataRef": "input_0", "getFnv": "depth", "legend": True}]},
            {"layerRefs": [{"dataRef": "input_0", "title": "Depth", "getFnv": "depth", "legend": True},
                           {"dataRef": "input_1", "getFnv": "svi", "legend": True}]},
        ]},
        'Map 1: layers "Depth" and "input_1" each set legend: a map shows one legend.',
        id="two-layers-of-a-map-that-each-set-legend",
    ),
    pytest.param(
        {"map": {"showUi": False, "layerRefs": [
            {"dataRef": "input_0", "getFnv": "depth"},
            {"dataRef": "input_1", "title": "Social vulnerability", "getFnv": "svi", "legend": True},
        ]}},
        'Layer "Social vulnerability": legend shows the layer in the map\'s legend, and the map\'s showUi is false, '
        "which hides the legend.",
        id="a-legend-layer-on-a-map-whose-showUi-is-false",
    ),
    pytest.param(
        # An empty title names no layer: the grammar names the layer by its dataRef.
        {"map": {"showUi": {"legend": False}, "layerRefs": [
            {"dataRef": "input_0", "title": "", "getFnv": "depth", "legend": True},
        ]}},
        'Layer "input_0": legend shows the layer in the map\'s legend, and the map\'s showUi.legend is false, '
        "which hides the legend.",
        id="a-legend-layer-on-a-map-whose-showUi-hides-the-legend-alone",
    ),
]

#: Maps whose legend the grammar's run takes: one layer of a map that sets it, on a map that shows its legend,
#: a map that hides its legend with no layer that sets it, and a map that sets neither, as every shipped map does.
LEGENDS_TAKEN = {
    "one of a map's two layers sets legend, and the other sets it false": {
        "map": {"layerRefs": [
            {"dataRef": "input_0", "title": "Depth", "getFnv": "depth", "legend": True},
            {"dataRef": "input_1", "getFnv": "svi", "legend": False},
        ]},
    },
    "a legend layer on a map whose showUi object hides its menu alone": {
        "map": {"showUi": {"menu": False}, "layerRefs": [{"dataRef": "input_0", "getFnv": "depth", "legend": True}]},
    },
    "a map whose showUi is false and whose layer sets legend false": {
        "map": {"showUi": False, "layerRefs": [{"dataRef": "input_0", "getFnv": "depth", "legend": False}]},
    },
    "a map that hides its legend alone and whose layer sets no legend": {
        "map": {"showUi": {"legend": False}, "layerRefs": [{"dataRef": "input_0", "getFnv": "depth"}]},
    },
    "a map that sets no showUi and whose layer sets no legend, as the shipped maps do": {
        "map": {"layerRefs": [{"dataRef": "input_0", "getFnv": "depth"}]},
    },
}


def _grammar_refusal(document: dict):
    """What ``contracts.autk_grammar_refusal`` says of *document*, or None
    from a build without it, so such a build fails on the assertion that reads it."""
    from utk_curio.backend.app.agents.domain import contracts

    refusal = getattr(contracts, "autk_grammar_refusal", None)
    return refusal(document) if refusal else None


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_the_document_check_takes_passes_kept_in_autk_db_and_sources_after_compute(name):
    """guard: the check takes each document, which writes what the grammar runs."""
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.app.agents.domain import document_validation as dv

    document = DOCUMENTS[name]
    assert contracts.autk_key_problem(document) is None
    assert dv.validate(AUTK, json.dumps(document)) == {"status": dv.STATUS_VALID}


@pytest.mark.parametrize("flavor", ["closed", "strict"])
@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_the_reply_schema_keeps_write_back_and_after(flavor, name):
    """A reply that writes the keys keeps them, whole, and fits the schema a provider holds it to."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs

    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    document = DOCUMENTS[name]
    encoded, dropped = reply.encode(document)
    assert dropped == []
    jsonschema.Draft202012Validator(reply.schema).validate(encoded)
    assert json.loads(reply.decode(json.dumps(encoded))) == document


@pytest.mark.parametrize("document, said", REFUSED)
def test_the_document_check_refuses_what_the_grammars_run_refuses_in_its_words(document, said):
    from utk_curio.backend.app.agents.domain import document_validation as dv

    verdict = dv.validate(AUTK, json.dumps(document))
    assert verdict["status"] == dv.STATUS_INVALID, verdict
    assert said in verdict["detail"], verdict["detail"]
    assert _grammar_refusal(document) == said


@pytest.mark.parametrize("name", sorted(LEGENDS_TAKEN))
def test_the_document_check_takes_the_legends_the_grammars_run_takes(name):
    """guard: the check refuses none of these maps, whose legend the grammar draws or hides as they ask."""
    from utk_curio.backend.app.agents.domain import document_validation as dv

    document = LEGENDS_TAKEN[name]
    assert _grammar_refusal(document) is None
    assert dv.validate(AUTK, json.dumps(document)) == {"status": dv.STATUS_VALID}


def test_a_source_after_compute_is_told_when_its_after_names_no_phase():
    """The schema refuses an ``after`` other than ``'compute'``, and the
    grammar's run refuses it in its own words, which the check gives too."""
    document = {"data": [{"type": "csv", "outputTableName": "t", "csvObject": [["a"], [1]], "after": "map"}]}
    assert _grammar_refusal(document) == (
        "Data source 0 (csv): after must be 'compute', the one phase a source runs after, not \"map\"."
    )


@pytest.mark.parametrize("flavor", ["closed", "strict"])
def test_the_reply_schema_has_every_heatmap_entry_name_its_aggregate(flavor):
    """The grammar's run refuses a heatmap entry without ``aggregateFn``,
    which its schema requires since 5.7.0 and ``AUTK_REQUIRED_KEYS`` requires
    of an older one: the reply schema requires it, and does not take null for
    it in the strict flavor."""
    import jsonschema

    from utk_curio.backend.app.agents.application import reply_schemas as rs

    reply = rs.autk_reply_schema(rs.FLAVOR_CLOSED if flavor == "closed" else rs.FLAVOR_STRICT)
    defs = reply.schema.get("$defs") or reply.schema.get("definitions") or {}
    group_by = defs["HeatmapSourceSpec"]["properties"]["groupBy"]
    lists = [group_by, *group_by.get("anyOf", [])]
    [entry] = [held["items"] for held in lists if isinstance(held.get("items"), dict)]
    assert "aggregateFn" in entry["required"], entry
    assert "$ref" in entry["properties"]["aggregateFn"], entry["properties"]["aggregateFn"]

    heatmap = {"type": "heatmap", "outputTableName": "heat", "joinDataRef": "input_0",
               "near": {"distance": 500}, "grid": {"rows": 2, "columns": 2}}

    def encoded(entry: dict) -> object:
        document = {"data": [{**heatmap, "groupBy": [entry]}], "map": {"layerRefs": [{"dataRef": "heat"}]}}
        return reply.encode(document)[0]

    # An entry that names its aggregate fits; one that names none, or null, does not.
    jsonschema.Draft202012Validator(reply.schema).validate(encoded({"column": "severity", "aggregateFn": "avg"}))
    for entry in ({"column": "severity"}, {"column": "severity", "aggregateFn": None}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(reply.schema).validate(encoded(entry))


def test_the_autark_skill_gives_write_back_after_and_the_heatmap_entries():
    from utk_curio.backend.app.agents.domain import contracts
    from utk_curio.backend.tests._support.prompt_files import prompt_text

    text = prompt_text("autark/SKILL.md")
    lines = text.splitlines()
    after = [line for line in lines if line.startswith('  - Every source also takes "after": ')]
    write_back = [line for line in lines if line.startswith('  - Every pass also takes "writeBack": ')]
    assert len(after) == 1 and len(write_back) == 1, (after, write_back)
    assert 'every entry names its "aggregateFn", and a heatmap without "groupBy" has one band that counts the rows' in text

    # Each in the schema's words, less its note on which adapters read it.
    schema = contracts.load_autk_schema()
    phase = contracts._definition(schema, "SourcePhase")["description"].split(" Read by the ", 1)[0]
    _description, branches = contracts._compute_passes(schema)[contracts.GPGPU_PASS]
    written_back = branches[0]["properties"]["writeBack"]["description"].split(" Read by the ", 1)[0]
    assert after == [f'  - Every source also takes "after": {phase}']
    assert write_back == [f'  - Every pass also takes "writeBack": {written_back}']
