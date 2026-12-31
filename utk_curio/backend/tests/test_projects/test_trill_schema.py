"""Does every dataflow we ship match the published trill schema - and does that
schema actually constrain anything?

``docs/schemas/trill.v1.json`` is the first written contract the trill format has
ever had. Before it, the shape lived only in ``TrillGenerator.generateTrill``
(the canvas writer), ``useCode.loadTrill`` (the reader) and ``agents/services.py``
(agent-applied graph edits), and ``projects/storage.py`` persisted whatever it was
handed as opaque JSON. So these tests carry more weight than a normal fixture
check: nothing else in the codebase says what a trill file is.

The schema is deliberately permissive - ``additionalProperties: true`` on every
object, because five independent writers emit overlapping but different key sets
and closing it would reject real data on the next additive field. That
permissiveness is the reason the interesting tests here are NOT the instance
validation:

- ``TestDeclaredKeyCoverage`` is what makes the permissiveness safe. An open
  object accepts an undeclared key silently, so instance validation alone cannot
  notice a field being added to an example or to the writer. This does.
- ``TestTheSchemaRejects`` proves the constraints bite. A schema that asserts
  nothing passes instance validation trivially; every case here must fail, and
  two must deliberately pass.
- ``TestWriterShapes`` covers the fields the committed corpus never exercises -
  the agent sections, ``node.title``, ``metadata.appearance``, both provenance
  keys - which are specified from the code alone and would otherwise be unverified.
- ``TestSchemaMatchesConstants`` follows ``test_agents/test_schema_matches_validator.py``:
  assert the schema's patterns and enums *equal* the authoritative constants, not
  merely that they accept today's data. That file's docstring records three real
  drifts instance validation never caught.
- ``TestNodeTypesResolve`` covers the one class of correctness the schema
  deliberately cannot express. A node's ``type`` is a coordinate into a package
  manifest, and whether it resolves depends on which packages are installed, so
  the schema checks only its shape. This checks resolution.
"""
from __future__ import annotations

import glob
import json
import os
import re

import pytest
from jsonschema import Draft202012Validator

from utk_curio.backend.app.projects.seed import _repo_root

REPO_ROOT = str(_repo_root())
SCHEMA_PATH = os.path.join(REPO_ROOT, "docs", "schemas", "trill.v1.json")
EXAMPLES_DIR = os.path.join(REPO_ROOT, "docs", "examples")
DATAFLOWS_DIR = os.path.join(EXAMPLES_DIR, "dataflows")
PACKAGES_DIR = os.path.join(REPO_ROOT, "packages")

with open(SCHEMA_PATH, encoding="utf-8") as _fh:
    SCHEMA = json.load(_fh)

VALIDATOR = Draft202012Validator(SCHEMA)
DEFS = SCHEMA["$defs"]


def _spec(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _stem(path: str) -> str:
    return os.path.basename(path)[:-5]


def _errors(doc: dict) -> list:
    """All errors for *doc*, ordered by location rather than schema traversal."""
    return sorted(
        VALIDATOR.iter_errors(doc),
        key=lambda e: [str(p) for p in e.absolute_path],
    )


def _format(errors: list, cap: int = 5) -> str:
    lines = []
    for err in errors[:cap]:
        where = ".".join(str(p) for p in err.absolute_path) or "(root)"
        lines.append(f"  {where}: {err.message}")
    if len(errors) > cap:
        lines.append(f"  ... and {len(errors) - cap} more")
    return "\n".join(lines)


NUMBERED = sorted(glob.glob(os.path.join(EXAMPLES_DIR, "[0-9][0-9]-*.json")))
# Globbed, not hardcoded: test_frontend/conftest.py enumerates these by hand and
# test_frontend/test_examples.py covers only the numbered ones, so a newly added
# dataflow would otherwise land ungated.
DATAFLOWS = sorted(glob.glob(os.path.join(DATAFLOWS_DIR, "*.json")))
CORPUS = NUMBERED + DATAFLOWS
CORPUS_IDS = [_stem(p) for p in NUMBERED] + [
    f"dataflows/{_stem(p)}" for p in DATAFLOWS
]


# --------------------------------------------------------------------------
# 1. Instance validation, and 2. the schema's own validity
# --------------------------------------------------------------------------

def test_the_schema_is_itself_valid():
    # Catches a malformed pattern, a broken $ref, or a misspelled keyword -
    # all of which a validator would otherwise ignore in silence, leaving the
    # schema green and toothless.
    Draft202012Validator.check_schema(SCHEMA)


def test_both_corpora_were_discovered():
    # Without this the parametrized tests below would be a vacuous pass.
    assert NUMBERED, f"no numbered examples found under {EXAMPLES_DIR}"
    assert DATAFLOWS, f"no dataflow fixtures found under {DATAFLOWS_DIR}"


@pytest.mark.parametrize("path", CORPUS, ids=CORPUS_IDS)
def test_every_committed_spec_validates(path: str):
    errors = _errors(_spec(path))
    assert not errors, f"{path} fails the trill schema:\n{_format(errors)}"


# --------------------------------------------------------------------------
# 3. Declared-key coverage
# --------------------------------------------------------------------------

class TestDeclaredKeyCoverage:
    """Every key the corpus actually uses must be declared in the schema.

    ``additionalProperties: true`` is deliberate but it means an undeclared key
    validates silently. Without this test, adding a field to an example - or to
    ``generateTrill`` - would leave the schema quietly incomplete and the format
    undocumented again, which is the exact failure this schema exists to end.
    """

    def _declared(self, def_name: str) -> set[str]:
        return set(DEFS[def_name].get("properties", {}))

    def _collect(self) -> dict[str, set[tuple[str, str]]]:
        """Map level -> {(key, first file it appeared in)}."""
        seen: dict[str, set[tuple[str, str]]] = {
            k: set()
            for k in ("root", "dataflow", "node", "nodeMetadata", "edge", "edgeMetadata", "datasetRef")
        }
        for path in CORPUS:
            name = os.path.basename(path)
            doc = _spec(path)
            seen["root"] |= {(k, name) for k in doc}
            flow = doc.get("dataflow", {})
            seen["dataflow"] |= {(k, name) for k in flow}
            for node in flow.get("nodes", []):
                seen["node"] |= {(k, name) for k in node}
                seen["nodeMetadata"] |= {(k, name) for k in node.get("metadata", {})}
            for edge in flow.get("edges", []):
                seen["edge"] |= {(k, name) for k in edge}
                seen["edgeMetadata"] |= {(k, name) for k in edge.get("metadata", {})}
            for ref in flow.get("datasets", []):
                if isinstance(ref, dict):
                    seen["datasetRef"] |= {(k, name) for k in ref}
        return seen

    def _assert_covered(self, level: str, declared: set[str]) -> None:
        undeclared = {
            (key, where) for key, where in self._collect()[level] if key not in declared
        }
        assert not undeclared, (
            f"{level}: keys present in the corpus but not declared in the schema - "
            f"add them to docs/schemas/trill.v1.json with a description: "
            f"{sorted(undeclared)}"
        )

    def test_root_keys_are_declared(self):
        self._assert_covered("root", set(SCHEMA["properties"]))

    def test_dataflow_keys_are_declared(self):
        # Properties live on dataflowBase; "dataflow" and "snapshotDataflow" only
        # differ in what they require.
        self._assert_covered("dataflow", self._declared("dataflowBase"))

    def test_node_keys_are_declared(self):
        self._assert_covered("node", self._declared("node"))

    def test_node_metadata_keys_are_declared(self):
        self._assert_covered("nodeMetadata", self._declared("nodeMetadata"))

    def test_edge_keys_are_declared(self):
        self._assert_covered("edge", self._declared("edge"))

    def test_edge_metadata_keys_are_declared(self):
        declared = set(DEFS["edge"]["properties"]["metadata"].get("properties", {}))
        self._assert_covered("edgeMetadata", declared)

    def test_dataset_ref_keys_are_declared(self):
        self._assert_covered("datasetRef", self._declared("datasetRef"))


# --------------------------------------------------------------------------
# 4. Rejection - the constraints have to bite
# --------------------------------------------------------------------------

def _good() -> dict:
    """A minimal spec that validates, as the starting point for one mutation."""
    return {
        "dataflow": {
            "nodes": [
                {
                    "id": "n1",
                    "type": "curio.builtin/data-loading",
                    "x": 0,
                    "y": 0,
                    "in": "DEFAULT",
                    "out": "DEFAULT",
                    "goal": "",
                    "content": "print(1)",
                    "metadata": {"keywords": []},
                }
            ],
            "edges": [{"id": "e1", "source": "n1", "target": "n1"}],
            "name": "Fixture",
            "task": "",
            "timestamp": 1748990000000,
            "provenance_id": "Fixture",
        }
    }


def _node(doc: dict) -> dict:
    return doc["dataflow"]["nodes"][0]


def _attachment(**over) -> dict:
    record = {
        "attachmentId": "a" * 32,
        "coord": "agent.test.my-explainer@1",
        "target": {"kind": "node", "targetId": "n1"},
        "sessionId": "b" * 32,
        "revision": 1,
    }
    record.update(over)
    return record


def _history_entry(**over) -> dict:
    """One entry of a node's history (``nodeExecRecord``): a run, unless *over* says otherwise."""
    record = {
        "id": 1,
        "parentId": None,
        "code": "print(1)",
        "inputs": [],
        "outputs": [],
        "startTime": "Oct 21 2026 10:1:2",
        "endTime": "Oct 21 2026 10:1:2",
    }
    record.update(over)
    return record


def _mutate(fn):
    doc = _good()
    fn(doc)
    return doc


def _version_preview(**preview_node) -> dict:
    """A ``dataflowProvenance`` of one version whose preview holds one node,
    with *preview_node*'s fields."""
    return {
        "id": "Fixture",
        "latest": "Fixture_1748990000000",
        "graph": {
            "id": "Fixture",
            "nodes": [{
                "id": "Fixture_1748990000000",
                "label": "Fixture (1748990000000)",
                "timestamp": 1748990000000,
                "preview": {
                    "nodes": [{"id": "n1", "type": "curio.builtin/data-loading", "x": 0, "y": 0, **preview_node}],
                    "edges": [],
                },
            }],
            "edges": [],
        },
        "versions": {},
    }


REJECTED = {
    # A version's preview node names its category as a string, or null.
    "provenance preview category as a number": lambda d: d.update(dataflowProvenance=_version_preview(category=3)),
    "legacy uppercase node type": lambda d: _node(d).update(type="DATA_LOADING"),
    "node type with a trailing @": lambda d: _node(d).update(type="curio.builtin/vis-vega@"),
    "node type package with one segment": lambda d: _node(d).update(type="nodots/thing"),
    "node type major out of range": lambda d: _node(d).update(type="curio.builtin/vis-vega@99999"),
    "timestamp as a string": lambda d: d["dataflow"].update(timestamp="1748990000000"),
    "port type MUTLIPLE (the old typo)": lambda d: _node(d).update({"in": "MUTLIPLE"}),
    "port type MULTIPLE (display-only)": lambda d: _node(d).update({"in": "MULTIPLE"}),
    "node without an id": lambda d: _node(d).pop("id"),
    "node without a type": lambda d: _node(d).pop("type"),
    "edge without a source": lambda d: d["dataflow"]["edges"][0].pop("source"),
    "edge type Data": lambda d: d["dataflow"]["edges"][0].update(type="Data"),
    "keywords as strings": lambda d: _node(d)["metadata"].update(keywords=["7"]),
    "keywords as floats": lambda d: _node(d)["metadata"].update(keywords=[7.5]),
    "dashboardY without dashboardX": lambda d: _node(d).update(dashboardY=5),
    "dashboardX without dashboardY": lambda d: _node(d).update(dashboardX=5),
    "dashboardWidth without height": lambda d: _node(d).update(dashboardWidth=5),
    # A node folded to its chip is written as minimized: true.
    "minimized as a string": lambda d: _node(d).update(minimized="true"),
    # A resized chip's size is a number (#1235).
    "minimizedWidth as a string": lambda d: _node(d).update(minimizedWidth="180"),
    "agent coord pinned to a whole version": lambda d: d["dataflow"].update(agents=["agent.test.foo@1.0.0"]),
    "agent id without a publisher": lambda d: d["dataflow"].update(agents=["agent.foo@1"]),
    "package coord in the agent slot": lambda d: d["dataflow"].update(agents=["curio.builtin@1"]),
    "agent id without the prefix": lambda d: d["dataflow"].update(agents=["test.foo@1"]),
    "duplicate packages": lambda d: d["dataflow"].update(
        packages=["curio.builtin@1", "curio.builtin@1"]
    ),
    "package without a major": lambda d: d["dataflow"].update(packages=["curio.builtin"]),
    "attachment without a revision": lambda d: d["dataflow"].update(
        agentAttachments=[{k: v for k, v in _attachment().items() if k != "revision"}]
    ),
    "revision below one": lambda d: d["dataflow"].update(
        agentAttachments=[_attachment(revision=0)]
    ),
    "node target without a targetId": lambda d: d["dataflow"].update(
        agentAttachments=[_attachment(target={"kind": "node"})]
    ),
    "connection target without a targetId": lambda d: d["dataflow"].update(
        agentAttachments=[_attachment(target={"kind": "connection"})]
    ),
    "unknown target kind": lambda d: d["dataflow"].update(
        agentAttachments=[_attachment(target={"kind": "widget", "targetId": "n1"})]
    ),
    "attachment title over the cap": lambda d: d["dataflow"].update(
        agentAttachments=[_attachment(title="z" * 41)]
    ),
    "unknown proposal status": lambda d: d["dataflow"].update(
        agentAttachments=[
            _attachment(
                activeProposal={"proposalId": "p", "tool": "node.create", "status": "maybe"}
            )
        ]
    ),
    "dataset ref with neither id nor datasetId": lambda d: d["dataflow"].update(
        datasets=[{"dirName": "d1@1"}]
    ),
    "unknown dataset origin": lambda d: d["dataflow"].update(
        datasets=[{"datasetId": "d1", "origin": "elsewhere"}]
    ),
    # The node settings config is stored without the editor's port row ids and
    # without the code copy, which the node's content already holds (#412).
    "node settings port carrying its editor row id": lambda d: _node(d)["metadata"].update(
        packageTemplateConfig={
            "inputPorts": [{"id": "k3j9x0a1", "types": ["DATAFRAME"], "cardinality": "1"}]
        }
    ),
    "node settings carrying a code copy": lambda d: _node(d)["metadata"].update(
        packageTemplateConfig={"hasCode": True, "sourceCode": "return input_0"}
    ),
    # The value the old widget built from "Merge (AND)", which matched no mode (#581).
    "data pool mode that is no resolution type": lambda d: _node(d)["metadata"].update(
        dataPool={"betweenCharts": "MERGE_(AND)"}
    ),
    "data pool setting the pool does not have": lambda d: _node(d)["metadata"].update(
        dataPool={"propagate": "MERGE_OR"}
    ),
    # A node's widgets (#662): named, typed, and nothing else.
    "widget without a type": lambda d: _node(d)["metadata"].update(
        widgets=[{"name": "factor", "default": 1}]
    ),
    "widget with an old marker type": lambda d: _node(d)["metadata"].update(
        widgets=[{"name": "factor", "type": "INPUT_VALUE", "default": 1}]
    ),
    "widget named as an old marker": lambda d: _node(d)["metadata"].update(
        widgets=[{"name": "factor$INPUT_VALUE$1", "type": "number", "default": 1}]
    ),
    # A model ref is the object a Model Catalog drop writes, not a bare id.
    "model ref as a bare id": lambda d: _node(d)["metadata"].update(
        modelRefs=["model.curio.ddrnet23-slim"]
    ),
    "model ref without an id": lambda d: _node(d)["metadata"].update(
        modelRefs=[{"name": "DDRNet23-Slim (street scenes)"}]
    ),
    "dataflow without a name": lambda d: d["dataflow"].pop("name"),
    "dataflow without a timestamp": lambda d: d["dataflow"].pop("timestamp"),
    "spec without a dataflow": lambda d: d.pop("dataflow"),
    # #662: a scenario is a named, colored selection of node ids.
    "scenario color as a name": lambda d: d["dataflow"].update(
        scenarios=[{"id": "s1", "name": "Baseline", "color": "green", "nodes": ["n1"]}]
    ),
    "scenario without its nodes": lambda d: d["dataflow"].update(
        scenarios=[{"id": "s1", "name": "Baseline", "color": "#2a9d8f"}]
    ),
    "scenario with a field the format does not have": lambda d: d["dataflow"].update(
        scenarios=[{"id": "s1", "name": "Baseline", "color": "#2a9d8f", "nodes": ["n1"], "members": ["n1"]}]
    ),
    "scenario box without a y": lambda d: d["dataflow"].update(
        scenarios=[{"id": "s1", "name": "Baseline", "color": "#2a9d8f", "nodes": [], "box": {"x": 1}}]
    ),
    # #845: the auto-run toggle is on or off.
    "autoRun as a word": lambda d: d["dataflow"].update(autoRun="yes"),
    # #662: a copy's lineage is a list of node ids, written only on a copy.
    "copiedFrom as a bare id": lambda d: _node(d)["metadata"].update(copiedFrom="n0"),
    "copiedFrom empty": lambda d: _node(d)["metadata"].update(copiedFrom=[]),
    "copiedFrom holding an empty id": lambda d: _node(d)["metadata"].update(copiedFrom=[""]),
    # #662: a selection tag names its view and id column, and holds its ids or
    # how many there were, never both and never more ids than a tag takes.
    "selection tag without its column": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "ids": [1]}]
    ),
    "selection tag holding neither ids nor a count": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "column": "osm_id"}]
    ),
    "selection tag holding ids and a count": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "column": "osm_id", "ids": [1], "count": 20000}]
    ),
    "selection tag holding more ids than a tag takes": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "column": "osm_id", "ids": list(range(10001))}]
    ),
    "selection tag counting fewer ids than a tag takes": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "column": "osm_id", "count": 12}]
    ),
    "selection tag holding an object as an id": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "column": "geometry", "ids": [{"type": "Point"}]}]
    ),
    "selection tag named as a reference": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "selection picked", "node": "n2", "column": "osm_id", "ids": []}]
    ),
    # The tab that wrote a tag is its id in the dataflow's room, a whole number.
    "selection tag naming a tab by a negative number": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "column": "osm_id", "ids": [1], "tab": -1}]
    ),
    "selection tag naming a tab by text": lambda d: _node(d)["metadata"].update(
        selections=[{"name": "picked", "node": "n2", "column": "osm_id", "ids": [1], "tab": "7"}]
    ),
    # An agent's selection names its field and holds its values, each a short
    # text or a number, never more than a selection takes, by the name of its
    # view.
    "agent's selection without its field": lambda d: _node(d)["metadata"].update(
        sharedSelections={"*": {"values": [1]}}
    ),
    "agent's selection without its values": lambda d: _node(d)["metadata"].update(
        sharedSelections={"*": {"field": "id"}}
    ),
    "agent's selection holding more values than a selection takes": lambda d: _node(d)["metadata"].update(
        sharedSelections={"*": {"field": "id", "values": list(range(10001))}}
    ),
    "agent's selection holding an object as a value": lambda d: _node(d)["metadata"].update(
        sharedSelections={"*": {"field": "id", "values": [{"id": 1}]}}
    ),
    "agent's selection holding a yes or no as a value": lambda d: _node(d)["metadata"].update(
        sharedSelections={"*": {"field": "id", "values": [True]}}
    ),
    "agent's selection holding a text longer than a value takes": lambda d: _node(d)["metadata"].update(
        sharedSelections={"*": {"field": "id", "values": ["x" * 257]}}
    ),
    "agent's selection with a field it does not have": lambda d: _node(d)["metadata"].update(
        sharedSelections={"*": {"field": "id", "values": [1], "color": "red"}}
    ),
    "agent's selection in a view with no name": lambda d: _node(d)["metadata"].update(
        sharedSelections={"": {"field": "id", "values": [1]}}
    ),
    "agents' selections as a list": lambda d: _node(d)["metadata"].update(
        sharedSelections=[{"field": "id", "values": [1]}]
    ),
    # A node's history holds runs and edits (a Map Editor node's actions,
    # entries switched off and entries deleted), and nothing else.
    "node history entry of a kind it does not have": lambda d: d.update(
        nodeProvenance={"n1": [_history_entry(kind="undo", label="undo")]}
    ),
    "node history edit labelled by a number": lambda d: d.update(
        nodeProvenance={"n1": [_history_entry(kind="edit", label=12)]}
    ),
}

# Cases that look like they should be rejected but must not be. Each one is a
# real shape some writer emits, or a boundary the schema deliberately leaves open.
ACCEPTED = {
    # A version's preview node with no category: the provenance window colors
    # it from the node type's registered descriptor.
    "provenance preview without a category": lambda d: d.update(dataflowProvenance=_version_preview()),
    "provenance preview category null": lambda d: d.update(dataflowProvenance=_version_preview(category=None)),
    "versioned node type": lambda d: _node(d).update(type="curio.builtin/vis-vega@1"),
    "major zero": lambda d: _node(d).update(type="curio.builtin/vis-vega@0"),
    "six-segment package id": lambda d: _node(d).update(type="a.b.c.d.e.f/thing"),
    # Resolution is a manifest question, not a schema one - see TestNodeTypesResolve.
    "grammatically valid but nonexistent template": lambda d: _node(d).update(
        type="curio.builtin/not-a-real-template"
    ),
    "width without height": lambda d: _node(d).update(width=640),
    "canvas target without a targetId": lambda d: d["dataflow"].update(
        agentAttachments=[_attachment(target={"kind": "canvas"})]
    ),
    "empty graph": lambda d: d["dataflow"].update(nodes=[], edges=[]),
    "fractional coordinates": lambda d: _node(d).update(x=12.5, y=-3.25),
    "widgets with a set value and choices": lambda d: _node(d)["metadata"].update(
        widgets=[
            {"name": "factor", "type": "number", "label": "Factor", "default": 1, "value": 2},
            {"name": "season", "type": "choice", "default": "summer", "options": {"choices": ["summer", "winter"]}},
        ]
    ),
    # Its input's connection was deleted, and the canvas closed the circles up:
    # the pick names no circle, and a run says so.
    "a dataset picked by an input whose connection was deleted": lambda d: _node(d)["metadata"].update(
        widgets=[
            {"name": name, "type": "dataset", "default": "",
             "options": {"pickedBy": by, "choices": {"W042": "data.test.w042-records"}}}
            for name, by in (("data", "input_?"), ("later", "input_?.camera"))
        ]
    ),
    "menus of a list, of one under a key, and of an input whose connection was deleted": lambda d: _node(d)["metadata"].update(
        widgets=[
            {"name": f"scheme_{at}", "type": "choice", "default": "", "value": "WSM6",
             "options": {"choicesFrom": source, "display": "radio"}}
            for at, source in enumerate(("input_0", "input_2.schemes", "input_?.schemes"))
        ]
    ),
    "a scenario with every field": lambda d: d["dataflow"].update(scenarios=[{
        "id": "s1", "name": "Twice as tall", "color": "#e76f51", "description": "Every building doubled",
        "nodes": ["n1"], "collapsed": True, "box": {"x": 120, "y": -40.5},
        "source": {"project": "p-06", "scenario": "s-tall"},
    }]),
    # Its last node was deleted; it keeps its name until it is deleted too.
    "a scenario with no nodes left": lambda d: d["dataflow"].update(
        scenarios=[{"id": "s1", "name": "Baseline", "color": "#2a9d8f", "nodes": []}]
    ),
    # A copy of a copy: its lineage, oldest first (Duplicate selection, #662).
    "a copy's lineage": lambda d: _node(d)["metadata"].update(copiedFrom=["n0", "n0-copy"]),
    # #662: selection tags holding ids, nothing, and a count over the cap.
    "selection tags with ids, none, and a count": lambda d: _node(d)["metadata"].update(selections=[
        {"name": "picked", "node": "n2", "column": "osm_id", "ids": [101, "w2", 1.5]},
        {"name": "nothing_yet", "node": "n2", "column": "building_id", "ids": []},
        {"name": "many", "node": "n2", "column": "osm_id", "count": 25000},
    ]),
    # In a shared dataflow, a tag names the tab whose selection wrote it.
    "selection tags naming the tabs that wrote them": lambda d: _node(d)["metadata"].update(selections=[
        {"name": "picked", "node": "n2", "column": "osm_id", "ids": [101], "tab": 1730941012},
        {"name": "many", "node": "n2", "column": "osm_id", "count": 25000, "tab": 0},
    ]),
    # An agent's selection in a node's one view with every field, and one in a
    # map of an Autark node of several views that picked nothing.
    "agents' selections in two views": lambda d: _node(d)["metadata"].update(sharedSelections={
        "*": {"field": "building_id", "values": [101, "w2", 1.5, "x" * 256], "agent": "View Analyst",
              "coord": "agent.curio.view-analyst@1", "attachmentId": "att-1", "changeId": "c1",
              "at": "2026-12-19T20:15:00Z", "asker": {"account": "1", "name": "Alice"}},
        "roofs": {"field": "roof_id", "values": [], "layer": "roofs"},
    }),
    # A Map Editor node's edit log, saved before its code was its only
    # state: node metadata takes extra keys, so the save loads, with the log
    # ignored.
    "an old save's edit log": lambda d: _node(d)["metadata"].update(
        editFeatures={"key": "building_id", "edits": [{"op": "remove", "ids": [119, 443]}]}
    ),
    # A Map Editor node's history: a run, then an edit made in its body.
    "a node history with an edit": lambda d: d.update(nodeProvenance={"n1": [
        _history_entry(),
        _history_entry(id=2, parentId=1, kind="edit", label="Remove building_id 34"),
    ]}),
}


class TestScenariosBeyondTheSchema:
    """What the schema cannot say about ``dataflow.scenarios`` (#662): a node in
    at most one scenario, every member a node of the dataflow, and every
    scenario in a set with its context and outcomes. One checker says it, for
    the save path, ``scripts/validate_trill.py`` and this corpus."""

    @staticmethod
    def _in_a_set(doc, scenarios):
        doc["dataflow"]["scenarioSets"] = [{"id": "set", "name": "Heights"}]
        doc["dataflow"]["scenarios"] = [{**s, "set": "set", "context": [], "outcomes": []} for s in scenarios]

    def test_an_overlap_has_the_shape_but_is_refused(self):
        from utk_curio.backend.app.projects.scenarios import scenario_problems

        doc = _good()
        self._in_a_set(doc, [
            {"id": "s1", "name": "Baseline", "color": "#2a9d8f", "nodes": ["n1"]},
            {"id": "s2", "name": "Twice as tall", "color": "#e76f51", "nodes": ["n1"]},
        ])
        assert not _errors(doc), "the overlap is a valid shape; the checker is what refuses it"
        assert scenario_problems(doc) == [
            "Node n1 is in two scenarios, Baseline and Twice as tall. A node belongs to at most one scenario."
        ]

    def test_a_member_that_is_not_a_node_is_named(self):
        from utk_curio.backend.app.projects.scenarios import scenario_problems

        doc = _good()
        self._in_a_set(doc, [{"id": "s1", "name": "Baseline", "color": "#2a9d8f", "nodes": ["n9"]}])
        assert scenario_problems(doc) == ["Scenario Baseline names node n9, which the dataflow does not have."]

    def test_every_committed_spec_has_sound_scenarios(self):
        from utk_curio.backend.app.projects.scenarios import scenario_problems

        unsound = {_stem(path): scenario_problems(_spec(path)) for path in CORPUS}
        assert not {stem: p for stem, p in unsound.items() if p}


def test_the_baseline_fixture_validates():
    # If this fails every rejection case below is meaningless.
    errors = _errors(_good())
    assert not errors, f"the baseline fixture should validate:\n{_format(errors)}"


class TestTheSchemaRejects:
    @pytest.mark.parametrize("case", sorted(REJECTED), ids=sorted(REJECTED))
    def test_invalid_shape_is_rejected(self, case: str):
        doc = _mutate(REJECTED[case])
        assert _errors(doc), (
            f"the schema accepted {case!r}, so that constraint is missing or too "
            f"loose - a schema that accepts everything passes instance validation "
            f"trivially"
        )

    @pytest.mark.parametrize("case", sorted(ACCEPTED), ids=sorted(ACCEPTED))
    def test_valid_shape_is_accepted(self, case: str):
        errors = _errors(_mutate(ACCEPTED[case]))
        assert not errors, (
            f"the schema rejected {case!r}, which is a shape a real writer emits "
            f"or a boundary it should leave open:\n{_format(errors)}"
        )


# --------------------------------------------------------------------------
# 5. Writer shapes the committed corpus never exercises
# --------------------------------------------------------------------------

# Written by agents/services.py when it applies a node.create proposal: no
# `in`, no `out`, no `metadata`. This is the shape that forced the node
# `required` list down to id/type/x/y, so it is the single most load-bearing
# fixture in this file.
AGENT_NODE = {
    "id": "n1",
    "type": "curio.builtin/data-loading",
    "content": "print(1)",
    "goal": "load it",
    "x": 1,
    "y": 2,
}
AGENT_EDGE = {
    "id": "e1",
    "source": "n1",
    "target": "n1",
    "sourceHandle": "out",
    "targetHandle": "in_0",
}
FULL_ATTACHMENT = _attachment(
    intent="explain this",
    title="Explain this node",
    titleEdited=True,
    activeProposal={
        "proposalId": "p" * 32,
        "tool": "node.content.write",
        "status": "pending",
        "summary": "rewrite the loader",
        "mintSequenceId": "1",
    },
    queuedProposals=[{"proposalId": "q" * 32, "tool": "node.create", "status": "pending"}],
    planProposal={
        "proposalId": "r" * 32,
        "tool": "dataflow.plan.write",
        "status": "superseded",
    },
    builderSession={"phase": "solving", "nodeIds": ["n1"], "cancelRequested": False},
)


def _flow(**over) -> dict:
    flow = {
        "nodes": [],
        "edges": [],
        "name": "Fixture",
        "task": "",
        "timestamp": 1748990000000,
        "provenance_id": "Fixture",
    }
    flow.update(over)
    return {"dataflow": flow}


WRITER_SHAPES = {
    "agent-minimal node": _flow(nodes=[AGENT_NODE]),
    "agent-minimal edge": _flow(nodes=[AGENT_NODE], edges=[AGENT_EDGE]),
    "all three agent sections": _flow(
        nodes=[AGENT_NODE],
        agents=["agent.test.my-explainer@1"],
        agentAttachments=[FULL_ATTACHMENT],
        agentDefaults={"agent.test.my-explainer@1": {"model": "x"}},
    ),
    "canvas-scoped attachment": _flow(
        agentAttachments=[_attachment(target={"kind": "canvas"})]
    ),
    # TrillGenerator.generateTrill on a save, #662: an empty list clears them.
    "canvas save with scenarios": _flow(
        nodes=[AGENT_NODE],
        scenarios=[{"id": "s1", "name": "Baseline", "color": "#2a9d8f", "nodes": [AGENT_NODE["id"]]}],
    ),
    "canvas save clearing its scenarios": _flow(nodes=[AGENT_NODE], scenarios=[]),
    # Written by TrillGenerator after Duplicate scenario (#662): the copy
    # names its original, and both are scenarios.
    "canvas save with a duplicated scenario": _flow(
        nodes=[
            AGENT_NODE,
            {**AGENT_NODE, "id": "n1-copy", "y": 302, "metadata": {"copiedFrom": [AGENT_NODE["id"]]}},
        ],
        scenarios=[
            {"id": "s1", "name": "Scenario 1", "color": "#3567c7", "nodes": [AGENT_NODE["id"]]},
            {"id": "s2", "name": "Scenario 2", "color": "#e86a3c", "nodes": ["n1-copy"],
             "collapsed": True, "box": {"x": 1, "y": 302}},
        ],
    ),
    # A node of a type no package provides, fed by two scenarios, with its code
    # and settings Curio does not know: the file is still a dataflow, which
    # opens with it as such a node.
    "canvas save with a node of an unknown type": _flow(
        nodes=[
            AGENT_NODE,
            {**AGENT_NODE, "id": "n1-copy", "metadata": {"copiedFrom": [AGENT_NODE["id"]]}},
            {
                "id": "unknown",
                "type": "curio.builtin/no-such-node@1",
                "x": 700,
                "y": 0,
                "content": "return [!! input_0 !!]\n",
                "metadata": {
                    "noSuchSettings": {
                        "inputs": [
                            {"scenario": "s1", "name": "Baseline", "color": "#2a9d8f"},
                            {"scenario": "s2", "name": "Twice as tall", "color": "#e76f51"},
                        ],
                        "chart": {"preset": "bar", "y": "sunlight", "aggregate": "mean"},
                    }
                },
            },
        ],
        edges=[
            {"id": "e1", "source": AGENT_NODE["id"], "target": "unknown", "sourceHandle": "out", "targetHandle": "in"},
            {"id": "e2", "source": "n1-copy", "target": "unknown", "sourceHandle": "out", "targetHandle": "in_1"},
        ],
        scenarios=[
            {"id": "s1", "name": "Baseline", "color": "#2a9d8f", "nodes": [AGENT_NODE["id"]]},
            {"id": "s2", "name": "Twice as tall", "color": "#e76f51", "nodes": ["n1-copy"]},
        ],
    ),
    # strip_agent_state removes all three sections from a shared copy, so the
    # stripped result has to stay valid or sharing would produce invalid specs.
    "share-stripped spec": _flow(nodes=[AGENT_NODE]),
    "lean folder dataset ref": _flow(
        datasets=[
            {
                "datasetId": "d1",
                "dirName": "d1@1",
                "origin": "imported",
                "producerNodeId": None,
                "consumerNodeIds": [],
                "installedAt": "2026-08-27T00:00:00Z",
            }
        ]
    ),
    "fat legacy dataset ref": _flow(
        datasets=[
            {
                "datasetId": "d1",
                "dirName": None,
                "title": "T",
                "description": "D",
                "sourceOrigin": None,
                "uri": "http://x/y.csv",
                "path": None,
                "format": "csv",
                "sizeBytes": None,
                "rowCount": None,
                "featureCount": None,
                "sourceLabel": "src",
                "license": None,
                "tags": ["a"],
                "updatedAt": "2026-08-27T00:00:00Z",
            }
        ]
    ),
    "frontend publish dataset ref": _flow(
        datasets=[
            {
                "datasetId": "d1",
                "dirName": "d1@1",
                "origin": "hub",
                "installedAt": "2026-08-27T00:00:00Z",
                "publishedToHub": True,
            }
        ]
    ),
    "dataset ref using the legacy id alias": _flow(datasets=[{"id": "d1", "dirName": "d1@1"}]),
    "title and a palette-name appearance": _flow(
        nodes=[
            {
                **AGENT_NODE,
                "title": "Finding",
                "metadata": {"appearance": {"backgroundColor": "sunflower"}},
            }
        ]
    ),
    "hex appearance": _flow(
        nodes=[{**AGENT_NODE, "metadata": {"appearance": {"backgroundColor": "#ffcc00"}}}]
    ),
    # A Note keeps its title, its text in simple markdown and its color.
    "a note with its title, text and color": _flow(
        nodes=[
            {
                "id": "note-1",
                "type": "curio.builtin/note",
                "x": 0,
                "y": 0,
                "title": "Cool roofs in Chicago",
                "content": "**Roof surface:** about 30°F cooler\n\n- [source](https://example.org/roofs)",
                "metadata": {"appearance": {"backgroundColor": "#d5f0d1"}},
            }
        ]
    ),
    "dataset refs and source on a node": _flow(
        nodes=[
            {
                **AGENT_NODE,
                "metadata": {
                    "datasetRefs": ["data.utk.acs"],
                    "datasetSource": {
                        "datasetId": "data.utk.acs",
                        "title": "ACS",
                        "format": "csv",
                        "origin": "imported",
                    },
                },
            }
        ]
    ),
    # Written by TrillGenerator after a Model Catalog drop.
    "model refs on a node": _flow(
        nodes=[
            {
                **AGENT_NODE,
                "metadata": {
                    "modelRefs": [
                        {"id": "model.curio.ddrnet23-slim", "name": "DDRNet23-Slim (street scenes)"}
                    ],
                },
            }
        ]
    ),
    # Written by TrillGenerator from the node settings modal (#412).
    "node settings config": _flow(
        nodes=[
            {
                **AGENT_NODE,
                "metadata": {
                    "packageTemplateLabel": "Clean the parcels",
                    "packageTemplateConfig": {
                        "label": "Clean the parcels",
                        "category": "computation",
                        "engine": "python",
                        "editor": "code",
                        "description": "Drops parcels without a zoning code",
                        "hasCode": True,
                        "hasWidgets": False,
                        "hasGrammar": False,
                        "hasProvenance": False,
                        "inputPorts": [{"types": ["DATAFRAME"], "cardinality": "1"}],
                        "outputPorts": [
                            {"types": ["DATAFRAME", "JSON"], "cardinality": "[1,n]"}
                        ],
                        "sourceFilename": "clean.py",
                    },
                },
            }
        ]
    ),
    # Written by TrillGenerator from a Data Pool's two selects (#581): only the
    # modes that are not OVERWRITE.
    "data pool conflict modes": _flow(
        nodes=[
            {
                "id": "pool-1",
                "type": "curio.builtin/data-pool",
                "x": 1,
                "y": 2,
                "metadata": {"dataPool": {"insideChart": "MERGE_AND", "betweenCharts": "MERGE_OR"}},
            },
            {
                "id": "pool-2",
                "type": "curio.builtin/data-pool",
                "x": 3,
                "y": 4,
                "metadata": {"dataPool": {"betweenCharts": "MERGE_AND"}},
            },
        ]
    ),
    "dashboard placement": _flow(
        nodes=[
            {
                **AGENT_NODE,
                "dashboardPinned": True,
                "dashboardX": 1,
                "dashboardY": 2,
                "dashboardWidth": 3,
                "dashboardHeight": 4,
                "saveOutputDataset": True,
            }
        ]
    ),
    # Written by TrillGenerator for a node folded to its chip: the size it
    # opens back to, and minimized.
    "a minimized node": _flow(nodes=[{**AGENT_NODE, "width": 640, "height": 400, "minimized": True}]),
    "a minimized node with its chip resized": _flow(nodes=[{
        **AGENT_NODE, "width": 640, "height": 400, "minimized": True, "minimizedWidth": 180, "minimizedHeight": 72,
    }]),
    # Every alias useCode.loadTrill still tolerates, plus the legacy top-level
    # name that execution/workflow_spec.py still reads.
    "legacy reader aliases": {
        "name": "legacy top-level name",
        "dataflow": _flow(
            nodes=[
                {
                    **AGENT_NODE,
                    "nodeWidth": 10,
                    "nodeHeight": 20,
                    "warnings": ["stale output"],
                    "data": {"nodeType": "curio.builtin/data-loading", "packageTemplateLabel": "L"},
                    "metadata": {"width": 1, "height": 2, "nodeWidth": 3, "nodeHeight": 4},
                }
            ]
        )["dataflow"],
    },
}

_PROVENANCE = _flow(nodes=[AGENT_NODE])
_PROVENANCE["nodeProvenance"] = {
    "n1": [
        {
            "id": 1,
            "parentId": None,
            "code": "print(1)",
            "inputs": [],
            "outputs": [],
            # Free-form on purpose: the producer does not emit ISO-8601, which is
            # why startTime/endTime carry no format constraint.
            "startTime": "Aug 24 2026 17:15:6",
            "endTime": "Aug 24 2026 17:15:7",
        }
    ]
}
_PROVENANCE["dataflowProvenance"] = {
    "id": "Fixture",
    "latest": "Fixture_1748990000000",
    "graph": {
        "id": "Fixture",
        "nodes": [
            {
                "id": "Fixture_1748990000000",
                "label": "Fixture (1748990000000)",
                "timestamp": 1748990000000,
                "preview": {
                    "nodes": [
                        {
                            "id": "n1",
                            "type": "curio.builtin/data-loading",
                            "category": "data",
                            "x": 0,
                            "y": 0,
                            "w": None,
                            "h": None,
                        },
                        {
                            # A type no installed package provides.
                            "id": "n2",
                            "type": "acme.gone/gauge@1",
                            "category": None,
                            "x": 300,
                            "y": 0,
                            "w": None,
                            "h": None,
                        },
                    ],
                    "edges": [{"source": "n1", "target": "n1"}],
                },
            }
        ],
        "edges": [
            {
                "id": "Fixture_0_to_Fixture_1748990000000",
                "source": "Fixture_0",
                "target": "Fixture_1748990000000",
                "label": "Node added",
            }
        ],
    },
    # Exercises the trillSnapshot recursion.
    "versions": {"Fixture_1748990000000": _flow(nodes=[AGENT_NODE])},
}
WRITER_SHAPES["provenance with a version snapshot"] = _PROVENANCE


class TestWriterShapes:
    """Shapes real writers emit that no committed example contains.

    These fields are specified from the code alone, so without fixtures they
    would be the least-verified part of the schema.
    """

    @pytest.mark.parametrize("case", sorted(WRITER_SHAPES), ids=sorted(WRITER_SHAPES))
    def test_shape_validates(self, case: str):
        errors = _errors(WRITER_SHAPES[case])
        assert not errors, f"{case} should validate:\n{_format(errors)}"


class TestStubSpecsValidate:
    """Spec-producing code outside the canvas writer.

    ``testing/routes.py:_empty_spec`` put ``name`` at the top level instead of
    inside ``dataflow``, which is the footgun documented in
    ``test_frontend/README.md``: the canvas loaded with an undefined workflow name
    and its next save was rejected. It was corrected alongside this schema, and
    this test keeps it corrected - the stub feeds the e2e suite, so a regression
    here is expensive and confusing to diagnose.
    """

    def test_the_dev_stub_spec_validates(self):
        from utk_curio.backend.app.testing.routes import _empty_spec

        errors = _errors(_empty_spec())
        assert not errors, f"testing/routes.py:_empty_spec:\n{_format(errors)}"

    def test_a_spec_missing_its_identity_is_backfilled_on_save(self):
        """``save_project``/``update_project`` fill what a client left out.

        The canvas always writes all four identity fields, but ``write_spec``
        persists whatever it is handed, so a script or agent could save a spec
        that does not describe itself. A missing ``name`` is the expensive one:
        it lands in every provenance version key as the literal string
        'undefined'.
        """
        from utk_curio.backend.app.projects.services import _ensure_dataflow_identity

        spec = {"dataflow": {"nodes": [], "edges": []}}
        assert _errors(spec), "precondition: this spec should not validate yet"

        assert _ensure_dataflow_identity(spec, "My Dataflow") is True
        errors = _errors(spec)
        assert not errors, f"backfill should produce a valid spec:\n{_format(errors)}"
        assert spec["dataflow"]["name"] == "My Dataflow"
        assert spec["dataflow"]["provenance_id"] == "My Dataflow"

    def test_the_backfill_never_overwrites_the_specs_own_name(self):
        """#148: deriving a dataflow's name from the project renamed the examples.

        ``Vega-Lite chained transforms`` became ``Vega lite chained transforms``.
        The spec's own name wins; the backfill only fills absences.
        """
        from utk_curio.backend.app.projects.services import _ensure_dataflow_identity

        spec = {
            "dataflow": {
                "nodes": [],
                "edges": [],
                "name": "Vega-Lite chained transforms",
                "task": "explore",
                "timestamp": 1748990000000,
                "provenance_id": "original-id",
            }
        }
        assert _ensure_dataflow_identity(spec, "Something Else") is False
        assert spec["dataflow"]["name"] == "Vega-Lite chained transforms"
        assert spec["dataflow"]["task"] == "explore"
        assert spec["dataflow"]["timestamp"] == 1748990000000
        assert spec["dataflow"]["provenance_id"] == "original-id"

    def test_the_backfill_always_produces_a_valid_spec(self):
        """Whatever it fills, the result has to satisfy the schema.

        The subtle one is ``timestamp: true``: Python counts a bool as an int, so
        a naive isinstance check would leave it in place, and JSON Schema does not
        count it as an integer — the spec would come out of the backfill still
        invalid.
        """
        from utk_curio.backend.app.projects.services import _ensure_dataflow_identity

        for label, flow in {
            "nothing but a graph": {"nodes": [], "edges": []},
            "bool timestamp": {"nodes": [], "edges": [], "timestamp": True},
            "float timestamp": {"nodes": [], "edges": [], "timestamp": 1.5},
            "null name": {"nodes": [], "edges": [], "name": None},
            "numeric task": {"nodes": [], "edges": [], "task": 7},
        }.items():
            spec = {"dataflow": dict(flow)}
            _ensure_dataflow_identity(spec, "Backfilled")
            errors = _errors(spec)
            assert not errors, f"{label} was not repaired:\n{_format(errors)}"

    def test_the_backfill_tolerates_junk(self):
        from utk_curio.backend.app.projects.services import _ensure_dataflow_identity

        # Never raise on a shape the readers would merely skip.
        for junk in (None, {}, {"dataflow": None}, {"dataflow": []}, "nonsense", 7):
            assert _ensure_dataflow_identity(junk, "N") is False

    def test_seeding_package_defaults_keeps_a_spec_valid(self):
        """``seed_spec_with_defaults`` must not invalidate the spec it is handed.

        It is a lockfile merge, not a spec writer: it fills in
        ``dataflow.packages`` and returns the same document. Its ``None`` branch
        is a defensive fallback that cannot be reached through ``save_project``
        (``ProjectCreate.spec`` is a required dict) and has no access to a project
        name, so it is deliberately not asserted to produce a complete trill -
        that would mean inventing a name. What matters is that a valid spec in
        stays valid on the way out.
        """
        from utk_curio.backend.app.packages.application.seeding import seed_spec_with_defaults

        merged = seed_spec_with_defaults("guest", _good())
        errors = _errors(merged)
        assert not errors, f"packages/services.py:seed_spec_with_defaults:\n{_format(errors)}"


# --------------------------------------------------------------------------
# 6. Parity between the schema and the constants it mirrors
# --------------------------------------------------------------------------

class TestSchemaMatchesConstants:
    """The schema is what people read; the code is what decides. Where they
    disagree, a spec validates green and then misbehaves at runtime.
    """

    def test_the_node_type_pattern_uses_the_backend_grammar(self):
        from utk_curio.backend.app.packages.domain import spec_packages as sp

        expected = (
            f"^{sp._PKG_ID}/{sp._TEMPLATE_ID}(?:@{sp._MAJOR})?$"
        )
        assert DEFS["nodeTypeRef"]["pattern"] == expected, (
            "node.type must use the same grammar as _NODE_TYPE_VERSIONED_RE / "
            "_NODE_TYPE_UNVERSIONED_RE in packages/spec_packages.py"
        )

    def test_the_node_type_pattern_accepts_what_the_backend_accepts(self):
        from utk_curio.backend.app.packages.domain import spec_packages as sp

        schema_re = re.compile(DEFS["nodeTypeRef"]["pattern"])
        for candidate in (
            "curio.builtin/data-loading",
            "curio.builtin/vis-vega@1",
            "curio.weather/utci-compute",
            "a.b.c.d.e.f/thing@0",
        ):
            backend_ok = bool(
                sp._NODE_TYPE_VERSIONED_RE.match(candidate)
                or sp._NODE_TYPE_UNVERSIONED_RE.match(candidate)
            )
            assert bool(schema_re.match(candidate)) == backend_ok, candidate
        for candidate in ("DATA_LOADING", "nodots/thing", "curio.builtin/vis-vega@", "curio.builtin/"):
            backend_ok = bool(
                sp._NODE_TYPE_VERSIONED_RE.match(candidate)
                or sp._NODE_TYPE_UNVERSIONED_RE.match(candidate)
            )
            assert bool(schema_re.match(candidate)) == backend_ok, candidate

    def test_the_lockfile_pattern_is_the_package_directory_grammar(self):
        """The lockfile names the directories Curio installed, and Curio
        installs only those ``PACKAGE_DIR_RE`` takes."""
        from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE

        lockfile = DEFS["dataflowBase"]["properties"]["packages"]["items"]["pattern"]
        assert lockfile == PACKAGE_DIR_RE.pattern, (
            "dataflow.packages must use the grammar of PACKAGE_DIR_RE in "
            "packages/domain/package_id.py"
        )

    def test_the_agent_coord_pattern_is_the_storage_grammar(self):
        from utk_curio.backend.app.agents.repositories.storage import AGENT_DIR_RE

        assert DEFS["agentCoord"]["pattern"] == AGENT_DIR_RE.pattern, (
            "dataflow.agents entries are agent directory names; the schema must "
            "use AGENT_DIR_RE from agents/storage.py verbatim"
        )

    def test_the_target_kinds_match_the_validator(self):
        from utk_curio.backend.app.agents.application.attachments import _TARGET_KINDS

        declared = DEFS["agentTarget"]["properties"]["kind"]["enum"]
        assert set(declared) == set(_TARGET_KINDS), (
            "agentAttachments[].target.kind must match _TARGET_KINDS in "
            "agents/attachments.py"
        )

    def test_the_attachment_title_cap_matches(self):
        from utk_curio.backend.app.agents.application.attachments import TITLE_MAX_CHARS

        assert DEFS["agentAttachment"]["properties"]["title"]["maxLength"] == TITLE_MAX_CHARS

    def test_an_agents_selection_takes_what_a_write_keeps(self):
        """An agent's selection (``collaboration/shared_selections.py``): the
        fields a write keeps, as many values as it keeps, each text as long,
        by view in a node's metadata."""
        from utk_curio.backend.app.collaboration import shared_selections

        entry = DEFS["sharedSelection"]
        full = {"field": "f", "values": [1], "layer": "l", "agent": "a", "coord": "c", "attachmentId": "t",
                "changeId": "h", "at": "now", "asker": {"account": "1", "name": "Ana"}}
        kept = shared_selections.capped(full)
        assert set(entry["properties"]) == set(kept)
        assert set(entry["properties"]["asker"]["properties"]) == set(kept["asker"])
        assert entry["properties"]["values"]["maxItems"] == shared_selections.MAX_VALUES
        assert entry["properties"]["values"]["items"]["maxLength"] == shared_selections.MAX_VALUE_CHARS
        by_view = DEFS["nodeMetadata"]["properties"][shared_selections.KEY]
        assert by_view["additionalProperties"] == {"$ref": "#/$defs/sharedSelection"}

    def test_every_agent_spec_key_is_declared(self):
        from utk_curio.backend.app.agents.repositories.project_agents import _AGENT_SPEC_KEYS

        declared = set(DEFS["dataflowBase"]["properties"])
        missing = set(_AGENT_SPEC_KEYS) - declared
        assert not missing, (
            f"the backend owns and strips these dataflow keys but the schema does "
            f"not declare them: {sorted(missing)}"
        )

    def test_the_port_types_mirror_the_frontend_enum(self):
        """node.in/out must be SupportedType plus exactly DEFAULT.

        Parsed from constants.ts rather than hardcoded, because the frontend has
        no Python-importable constant and a hardcoded copy is precisely the drift
        this test exists to catch.
        """
        source = os.path.join(
            REPO_ROOT, "utk_curio", "frontend", "urban-workflows", "src", "constants.ts"
        )
        with open(source, encoding="utf-8") as fh:
            text = fh.read()
        block = re.search(r"export enum SupportedType\s*\{(.*?)\}", text, re.S)
        assert block, "could not find the SupportedType enum in constants.ts"
        supported = set(re.findall(r'=\s*"([A-Z_]+)"', block.group(1)))
        assert supported, "parsed no members out of SupportedType"

        declared = set(DEFS["portType"]["enum"])
        assert declared == supported | {"DEFAULT"}, (
            f"node.in/out must be SupportedType plus DEFAULT. "
            f"schema-only: {sorted(declared - supported - {'DEFAULT'})}, "
            f"missing from schema: {sorted(supported - declared)}"
        )
        assert "MULTIPLE" not in declared, (
            "MULTIPLE is a display-only label in styles.tsx and is never "
            "serialized onto a node"
        )

    def test_the_data_pool_modes_mirror_the_frontend_enum(self):
        """metadata.dataPool's modes are exactly ResolutionType (#581)."""
        source = os.path.join(
            REPO_ROOT, "utk_curio", "frontend", "urban-workflows", "src", "constants.ts"
        )
        with open(source, encoding="utf-8") as fh:
            text = fh.read()
        block = re.search(r"export enum ResolutionType\s*\{(.*?)\}", text, re.S)
        assert block, "could not find the ResolutionType enum in constants.ts"
        modes = set(re.findall(r'=\s*"([A-Z_]+)"', block.group(1)))
        assert modes, "parsed no members out of ResolutionType"

        declared = DEFS["nodeMetadata"]["properties"]["dataPool"]["properties"]
        for member in ("insideChart", "betweenCharts"):
            assert set(declared[member]["enum"]) == modes, (
                f"metadata.dataPool.{member} must list ResolutionType: "
                f"{sorted(declared[member]['enum'])} vs {sorted(modes)}"
            )

    def test_the_dataset_source_formats_mirror_the_frontend_type(self):
        """node.datasetSource.format is exactly DatasetFormat (#725): the canvas
        copies a dropped dataset's format there, a GTFS feed's and a
        collection's included."""
        source = os.path.join(
            REPO_ROOT, "utk_curio", "frontend", "urban-workflows", "src",
            "services", "datasetCatalog", "datasetCatalogTypes.ts",
        )
        with open(source, encoding="utf-8") as fh:
            text = fh.read()
        block = re.search(r"export type DatasetFormat\s*=(.*?);", text, re.S)
        assert block, "could not find the DatasetFormat type in datasetCatalogTypes.ts"
        formats = set(re.findall(r'"([a-z0-9_]+)"', block.group(1)))
        assert formats, "parsed no members out of DatasetFormat"

        declared = set(DEFS["datasetSource"]["properties"]["format"]["enum"])
        assert declared == formats, (
            f"datasetSource.format must list DatasetFormat. "
            f"schema-only: {sorted(declared - formats)}, "
            f"missing from schema: {sorted(formats - declared)}"
        )

    def test_the_port_types_extend_the_manifest_schema_by_exactly_default(self):
        """The manifest's port enum declares capability; this one records state.

        The one-value difference is intentional, so assert the relationship
        rather than either literal - otherwise someone tidies them into
        agreement and breaks one side.
        """
        manifest_path = os.path.join(REPO_ROOT, "docs", "schemas", "node-package.v4.json")
        with open(manifest_path, encoding="utf-8") as fh:
            manifest_schema = json.load(fh)
        port_types = set(
            manifest_schema["$defs"]["port"]["properties"]["types"]["items"]["enum"]
        )
        assert set(DEFS["portType"]["enum"]) == port_types | {"DEFAULT"}

    def test_the_template_id_grammar_matches_the_manifest_schema(self):
        """node.type's template half is the manifest's templates[].id grammar."""
        from utk_curio.backend.app.packages.domain import spec_packages as sp

        manifest_path = os.path.join(REPO_ROOT, "docs", "schemas", "node-package.v4.json")
        with open(manifest_path, encoding="utf-8") as fh:
            manifest_schema = json.load(fh)
        template_id = manifest_schema["$defs"]["template"]["properties"]["id"]["pattern"]
        assert template_id == f"^{sp._TEMPLATE_ID}$", (
            "the manifest's template id grammar and the backend's _TEMPLATE_ID "
            "have diverged; node.type is built from the latter"
        )

    def test_the_schema_points_at_the_manifest_schema(self):
        # Nodes are defined by manifests; a reader who does not learn that from
        # the root description will look for template rules in the wrong file.
        assert "node-package.v4.json" in SCHEMA["description"]


# --------------------------------------------------------------------------
# 7. Cross-schema: the manifest coordinates actually resolve
# --------------------------------------------------------------------------

def _template_index() -> dict[str, dict]:
    """Map '<packageId>/<templateId>' -> template, from the in-repo packages.

    Deliberately the in-repo ``packages/`` tree rather than a user store: that is
    what makes ``model.curio.ddrnet23-slim`` resolvable for example 10 even
    though the package is not auto-installed. Do not repoint this at ``.curio``.
    """
    index: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(PACKAGES_DIR, "*", "manifest.json"))):
        with open(path, encoding="utf-8") as fh:
            manifest = json.load(fh)
        for template in manifest.get("templates", []):
            index[f"{manifest['id']}/{template['id']}"] = template
    return index


TEMPLATES = _template_index()


class TestNodeTypesResolve:
    """The schema checks a node type's shape; only a manifest says it exists.

    This is the boundary between trill.v1.json and node-package.v4.json, and the
    reason node.type is a pattern rather than an enum.
    """

    def test_templates_were_discovered(self):
        assert TEMPLATES, f"no package manifests found under {PACKAGES_DIR}"

    @pytest.mark.parametrize("path", CORPUS, ids=CORPUS_IDS)
    def test_every_node_type_resolves_to_a_template(self, path: str):
        from utk_curio.backend.app.packages.domain.spec_packages import unversioned_node_type

        unresolved = sorted(
            {
                node["type"]
                for node in _spec(path)["dataflow"].get("nodes", [])
                if unversioned_node_type(node.get("type", "")) not in TEMPLATES
            }
        )
        assert not unresolved, (
            f"{path} references node types with no template in packages/: "
            f"{unresolved}"
        )

    def test_content_presence_follows_the_templates_content_kind(self):
        """What a template's node carries as content is its content kind, the
        backend's one reading of the manifest (``templates.template_content_kind``):
        code, a grammar's document or a note's text, or none for a template
        with neither code nor a grammar that shows its input, a Data Pool or a
        Simple View.

        Asserted rather than assumed, so the trill schema does not have to guess
        which templates may omit content.
        """
        from pathlib import Path

        from utk_curio.backend.app.packages.application.templates import template_content_kind
        from utk_curio.backend.app.packages.domain.spec_packages import unversioned_node_type
        from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

        kinds = {}
        for path in sorted(glob.glob(os.path.join(PACKAGES_DIR, "*", "manifest.json"))):
            manifest = load_package_manifest(Path(path).parent)
            for template in manifest.templates:
                kinds[f"{manifest.package_id}/{template.template_id}"] = template_content_kind(template)
        assert kinds.keys() == TEMPLATES.keys()

        wrong = []
        for path in CORPUS:
            for node in _spec(path)["dataflow"].get("nodes", []):
                kind = kinds.get(unversioned_node_type(node.get("type", "")))
                if kind is None:
                    continue
                has_content = bool(node.get("content"))
                if has_content != (kind != "none"):
                    wrong.append(
                        f"{os.path.basename(path)}:{node['id']} "
                        f"(content kind={kind}, content={'yes' if has_content else 'no'})"
                    )
        assert not wrong, (
            "content presence should follow the template's content kind, absent "
            f"only for 'none': {wrong}"
        )

    def test_interaction_edges_touch_a_bidirectional_template(self):
        from utk_curio.backend.app.packages.domain.spec_packages import unversioned_node_type

        offenders = []
        for path in CORPUS:
            flow = _spec(path)["dataflow"]
            by_id = {n["id"]: n for n in flow.get("nodes", [])}
            for edge in flow.get("edges", []):
                if edge.get("type") != "Interaction":
                    continue
                touched = [by_id.get(edge.get("source")), by_id.get(edge.get("target"))]
                templates = [
                    TEMPLATES.get(unversioned_node_type((n or {}).get("type", "")))
                    for n in touched
                ]
                if not any((t or {}).get("bidirectional") for t in templates):
                    offenders.append(f"{os.path.basename(path)}:{edge.get('id')}")
        assert not offenders, (
            "an Interaction edge must touch a node whose template declares "
            f"'bidirectional': {offenders}"
        )
