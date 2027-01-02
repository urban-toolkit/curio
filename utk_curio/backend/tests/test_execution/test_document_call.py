"""A document that runs, as the call of its package's function: what a run on the server sends for it.

``execution/document_call.py`` writes the call and the page writes it too
(``src/utils/references/documentCall.ts``). A kept result is found by the code
of its node, so both write the same text, to the letter:
``documentCall.cases.json`` beside that module holds the cases both sides run
(``src/tests/utils/documentCall.test.ts``). ``WorkflowSpec`` makes the call
for every run on the server, a check of an agent's among them, by what the
node's template declares.

New code is imported inside each test, so a checkout without it fails each
test on its own.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from utk_curio.backend.tests._support import garden_plans

REPO_ROOT = Path(__file__).resolve().parents[4]
CASES_FILE = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/references/documentCall.cases.json"
CASES = json.loads(CASES_FILE.read_text(encoding="utf-8")) if CASES_FILE.is_file() else {"calls": [{"name": "the cases"}], "runs": [{"name": "the cases"}]}
#: The roster's row of a Garden Plan, as a run's snapshot holds it.
ROSTER = {garden_plans.PLAN: {"executable": True, "engine": "python", "contentKind": "grammar", "grammar": "garden-plan",
                              "runs": garden_plans.TAKES_A_PLAN, "hasWidgets": True}}


def _call(argument: str, *, checked: bool = True) -> str:
    """The call of the function every case names, with *argument*."""
    module, _, name = CASES["run"].partition(":")
    return f"from {module} import {name}\n\nreturn {name}({f'checked({argument})' if checked else argument})"


def _parses(code: str) -> None:
    """*code* is the body of a node's function, as the sandbox reads it."""
    ast.parse("def node(input_0=None, input_1=None):\n" + "".join(f"    {line}\n" for line in code.split("\n")))


@pytest.mark.parametrize("case", CASES["calls"], ids=[case["name"] for case in CASES["calls"]])
def test_a_document_is_the_argument_of_the_call(case):
    from utk_curio.backend.app.execution.document_call import as_call

    code, mistake = as_call(case["document"], CASES["run"])
    if "mistake" in case:
        assert (code, mistake) == (case["document"], case["mistake"])
        return
    assert (code, mistake) == (_call(case["argument"]), None)
    assert as_call(case["document"], CASES["run"], checked=False) == (_call(case["argument"], checked=False), None)
    if "[!!" not in case["argument"]:
        _parses(code)
        # Python reads the argument as JSON reads the document.
        assert ast.literal_eval(case["argument"]) == json.loads(case["document"].strip() or "{}")


@pytest.mark.parametrize("case", CASES["runs"], ids=[case["name"] for case in CASES["runs"]])
def test_a_run_writes_the_chips_in_as_in_python_code(case):
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict

    slots = case.get("slots", [])
    nodes = [{"id": "garden", "type": f"{garden_plans.PLAN}@1", "content": case["document"],
              "metadata": {"widgets": case.get("widgets", []), "selections": case.get("selections", [])}},
             *({"id": f"above-{slot}", "type": "curio.builtin/python-computation", "content": "return 1"} for slot in slots)]
    edges = [{"id": f"edge-{slot}", "source": f"above-{slot}", "target": "garden",
              "targetHandle": "in" if slot == 0 else f"in_{slot}"} for slot in slots]
    flow = parse_workflow_dict({"dataflow": {"nodes": nodes, "edges": edges}}, templates=ROSTER)
    garden = next(node for node in flow.nodes if node.id == "garden")

    code, problems = flow.node_code_and_problems(garden, "python")
    assert [problem["message"] for problem in problems] == case.get("problems", [])
    if "argument" in case:
        assert code == _call(case["argument"]) == flow.node_code(garden, "python")
        _parses(code)


def test_a_node_is_told_by_what_its_template_declares():
    """The roster of a run says so, and without one the manifests Curio ships
    do: a name alone says nothing."""
    from utk_curio.backend.app.execution import workflow_spec as spec

    def told(node_type, templates=None):
        return (spec.document_run_of(node_type, templates), spec.is_executable_kind(node_type, templates),
                spec.content_kind(node_type, templates), spec.runs_what_it_holds(node_type, templates))

    for name in (garden_plans.PLAN, f"{garden_plans.PLAN}@1"):
        assert told(name, ROSTER) == (garden_plans.TAKES_A_PLAN, True, "grammar", True)
        assert told(name)[:2] == (None, False), "Curio ships no such package"
    for templates in (None, ROSTER):
        assert told("curio.builtin/vis-vega", templates) == (None, False, "grammar", False)
        assert told("curio.builtin/autk-grammar", templates) == (None, False, "grammar", False)
        assert told("curio.builtin/python-computation", templates) == (None, True, "code", True)
        assert told("curio.builtin/data-pool", templates) == (None, False, "none", False)


def test_the_headless_runner_sends_the_rules_with_the_call(tmp_curio):
    """A Solve and an agent's run go through it: the check is the run's there too."""
    from utk_curio.backend.app.execution import runner

    folder = garden_plans.in_store("4242")
    dataflow = {"dataflow": {"edges": [], "nodes": [
        {"id": "garden", "type": f"{garden_plans.PLAN}@1", "content": garden_plans.starter()}]}}
    sent = []

    def sandbox(endpoint, payload, **_more):
        sent.append((endpoint, payload))
        return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}}

    report = runner.run_through_node("4242", "p", dataflow, "garden", exec_fn=sandbox, templates=ROSTER)

    assert report["ok"] is True, report
    ((endpoint, payload),) = sent
    assert endpoint.endswith("exec")
    assert "return plan(checked({" in payload["code"]
    assert payload["document_rules"] == garden_plans.rules()
    assert payload["package_modules"] == {"root": str(folder / "sources"), "names": ["garden_plan"]}


def test_a_node_of_code_is_sent_no_rules(tmp_curio):
    from utk_curio.backend.app.execution import runner

    sent = []

    def sandbox(endpoint, payload, **_more):
        sent.append(payload)
        return {"stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "int"}}

    dataflow = {"dataflow": {"edges": [], "nodes": [{"id": "n", "type": "curio.builtin/python-computation", "content": "return 1"}]}}
    runner.run_through_node("4242", "p", dataflow, "n", exec_fn=sandbox)
    assert len(sent) == 1 and sent[0].get("document_rules") is None


def test_the_ground_truth_harness_is_handed_the_rules(client, tmp_curio):
    """The browser suite runs each node again by itself, with what a run of it is handed (``testing/routes.py``)."""
    from utk_curio.backend.app.common.user_storage import GUEST_KEY

    garden_plans.in_store(GUEST_KEY)
    told = {}
    for node_type in (garden_plans.PLAN, "curio.builtin/python-computation"):
        answer = client.post("/api/testing/dataset-paths", json={"code": "return 1", "nodeType": node_type})
        assert answer.status_code == 200, answer.get_data(as_text=True)
        told[node_type] = answer.get_json()["documentRules"]
    assert told == {garden_plans.PLAN: garden_plans.rules(), "curio.builtin/python-computation": None}
