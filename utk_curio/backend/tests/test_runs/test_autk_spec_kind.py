"""What a run on the server does with an Autark node: by the canvas's rule.

``execution/autk_spec_kind`` runs the cases in ``utils/autkSpecKind.cases.json``,
which ``src/tests/utils/autkSpecKindCases.test.ts`` runs through the canvas's
own ``classifyAutkSpecString`` and ``isPassThroughNode``. Each case says the
role a run gives its node: a run runs a node whose document only loads data,
forwards one that only draws its input, and one nobody has written, and leaves
the rest to the browser, a node that draws and also loads or computes among them.
``autk_spec_kind`` and ``run_plan`` are imported inside each test, so a
checkout without them fails each test on its own.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.tests._support.own_autark_package import OWN_AUTARK, write_own_package

CASES_FILE = (
    Path(__file__).resolve().parents[3]
    / "frontend" / "urban-workflows" / "src" / "utils" / "autkSpecKind.cases.json"
)


def _cases():
    if not CASES_FILE.is_file():
        return [pytest.param(None, id="cases-file-missing")]
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    return [pytest.param(case, id=case["name"]) for case in cases]


@pytest.mark.parametrize("case", _cases())
def test_a_document_has_the_kind_the_canvas_gives_it(case):
    assert case is not None, f"{CASES_FILE} is missing"
    from utk_curio.backend.app.execution.autk_spec_kind import classify_autk_spec_string

    assert classify_autk_spec_string(case["spec"]) == case["kind"]


@pytest.mark.parametrize("case", _cases())
@pytest.mark.parametrize("node_type", [
    "curio.builtin/autk-grammar", "curio.builtin/autk-grammar@1", "curio.media/mosaic-map@1",
])
def test_a_run_runs_only_the_autark_nodes_that_only_load_data(case, node_type):
    """And forwards only those that only draw their input: the role each case
    says, for the built-in node and for a shipped package's. Mosaic Map ships
    its document: a node of it that holds none yet is not taken for a map."""
    assert case is not None, f"{CASES_FILE} is missing"
    from utk_curio.backend.app.execution.run_plan import node_role

    node = {"id": "n", "type": node_type, "content": case["spec"]}
    waits_for_its_own = node_type == "curio.media/mosaic-map@1" and case["spec"].strip() in ("", "{}")
    assert node_role(node) == ("browser" if waits_for_its_own else case["role"])


@pytest.mark.parametrize("ships", [None, '{"data": [{"type": "osm"}]}'], ids=["ships-none", "ships-its-document"])
def test_a_run_gives_a_node_of_an_accounts_own_package_the_same_roles(ships, tmp_path):
    """An Autark node saved into a package of the account's own is known by
    what its template declares in the account's store. It has the role each
    case says; one that holds no document yet waits for its template's when
    that ships one, as Mosaic Map's does."""
    from utk_curio.backend.app.execution.run_plan import node_role
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    write_own_package(tmp_path, ships)
    packages = TemplateGrammars(None, roots=[tmp_path])
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    assert {
        case["name"]: node_role({"id": "n", "type": OWN_AUTARK, "content": case["spec"]}, packages=packages)
        for case in cases
    } == {
        case["name"]: "browser" if ships and case["spec"].strip() in ("", "{}") else case["role"]
        for case in cases
    }


def test_a_data_section_in_another_kind_of_node_is_not_an_autark_load():
    from utk_curio.backend.app.execution.autk_spec_kind import is_autk_data_node

    content = json.dumps({"data": [{"type": "osm"}]})
    assert is_autk_data_node({"id": "n", "type": "curio.builtin/autk-grammar", "content": content})
    assert not is_autk_data_node({"id": "n", "type": "curio.builtin/vis-vega", "content": content})
    assert not is_autk_data_node({"id": "n", "type": None, "content": content})
    assert not is_autk_data_node({"id": "n", "type": "curio.builtin/autk-grammar"})


SECTION_INPUTS_FILE = (
    Path(__file__).resolve().parents[3]
    / "frontend" / "urban-workflows" / "src" / "adapters" / "node" / "autkSectionInputs.cases.json"
)


def _section_cases():
    if not SECTION_INPUTS_FILE.is_file():
        return [pytest.param(None, id="cases-file-missing")]
    cases = json.loads(SECTION_INPUTS_FILE.read_text(encoding="utf-8"))["cases"]
    return [pytest.param(case, id=case["name"]) for case in cases]


@pytest.mark.parametrize("case", _section_cases())
def test_a_data_section_reads_the_tables_of_its_input_the_canvas_finds(case):
    """``section_input_tables`` runs ``autkSectionInputs.cases.json``, which
    ``src/tests/adapters/node/autkInputTables.test.ts`` runs through the
    node's own ``sectionInputTables``; a node that reads one runs on its input."""
    assert case is not None, f"{SECTION_INPUTS_FILE} is missing"
    from utk_curio.backend.app.execution.autk_spec_kind import reads_input_tables, section_input_tables

    assert section_input_tables(case["spec"]) == case["reads"]
    node = {"id": "n", "type": "curio.builtin/autk-grammar", "content": json.dumps(case["spec"])}
    assert reads_input_tables(node) == bool(case["reads"])


def test_a_load_hands_on_what_it_makes_and_the_tables_of_its_input_it_changes():
    """What a map below a load may name (``tables_arriving``): the pieces of
    street and the corners its sources make, and the table of its input a
    ``nearby`` source writes its columns onto, as it does a ``join``'s."""
    from utk_curio.backend.app.execution import autk_spec_kind
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict

    document = {"data": [
        {"type": "streets", "dataRef": "input_0", "outputTableName": "pieces"},
        {"type": "nearby", "dataRef": "input_1", "joinDataRef": "input_2", "distance": 20, "sum": ["calls"]},
        {"type": "corners", "dataRef": "pieces", "outputTableName": "corners"},
    ]}
    graph = parse_workflow_dict({"dataflow": {
        "nodes": [
            {"id": "load", "type": "curio.builtin/autk-grammar", "content": json.dumps(document)},
            {"id": "map", "type": "curio.builtin/autk-grammar", "content": "{}"},
        ],
        "edges": [{"id": "e", "source": "load", "target": "map"}],
    }})
    arriving = autk_spec_kind.tables_arriving(graph, "map", lambda node: True)
    assert arriving is not None
    assert arriving.names == {(None, "pieces"), (None, "corners"), (None, "input_1")}


@pytest.mark.parametrize("between, names", [
    pytest.param(None, {"input_0", "input_1_input_0"}, id="straight"),
    pytest.param({"map": {"layerRefs": [{"dataRef": "input_0"}]}}, {"input_0"}, id="below-a-map-that-only-draws-them"),
    pytest.param({"compute": [{"dataRef": "input_1", "outputTableName": "sums"}]}, {"input_0", "input_1_input_0", "sums"},
                 id="below-a-step-that-computes-on-them"),
])
def test_two_tables_called_by_one_number_are_two_on_a_node_of_two_circles(between, names):
    """Two loads that each change their own ``input_0`` in place hand it on so.
    On the second circle that is the first one's number, so it goes by both
    (``input_names.name_on_circle``), and a step that computes hands it on by
    that name. A map that only draws hands each on as it came."""
    from utk_curio.backend.app.execution import autk_spec_kind
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict

    def autark(node_id, document):
        return {"id": node_id, "type": "curio.builtin/autk-grammar", "content": json.dumps(document)}

    def into(target):
        return [{"id": f"{source}-{target}", "source": source, "target": target, "targetHandle": handle}
                for source, handle in (("blocks", "in"), ("corners", "in_1"))]

    near = {"data": [{"type": "nearby", "dataRef": "input_0", "joinDataRef": "input_1", "distance": 20, "sum": ["calls"]}]}
    nodes = [autark("blocks", near), autark("corners", near), autark("reader", {"map": {"layerRefs": []}})]
    edges = into("reader") if between is None else [
        *into("between"), {"id": "alone", "source": "between", "target": "reader", "targetHandle": "in"}]
    graph = parse_workflow_dict({"dataflow": {"nodes": nodes + ([autark("between", between)] if between else []), "edges": edges}})

    arriving = autk_spec_kind.tables_arriving(graph, "reader", lambda node: True)

    assert arriving is not None and arriving.names == {(None, name) for name in names}


def test_a_chip_that_stands_for_a_table_names_one_of_the_input():
    """A chip standing on its own in a document names what the input carries,
    read before it is resolved: a node whose heatmap bins one runs on its input."""
    from utk_curio.backend.app.execution.autk_spec_kind import reads_input_tables

    content = ('{"data": [{"type": "heatmap", "joinDataRef": [!! input_0 !!], "outputTableName": "density", '
               '"near": {"distance": 200}, "grid": {"rows": 2, "columns": 2}}]}')
    assert reads_input_tables({"id": "n", "type": "curio.builtin/autk-grammar", "content": content})
