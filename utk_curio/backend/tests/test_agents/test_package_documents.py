"""The agents and a node that holds a document of its package's grammar.

Such a node holds a document, as a chart does, and runs, as a code node does.
So an agent that writes it reads the grammar's rules and the function that takes
the document, its document is refused only where it is no JSON, and its run
says the rest: the verified rounds (``solve/verified_loop.py``) hand the next
round the run's words, each mistake with its place.

The node is the test package's Garden Plan (``_support/garden_plans.py``). A
round's run is answered by the sandbox's own route, in this process, so the
words are those of the check itself. New code is imported inside each test, so
a checkout without it fails each test on its own.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.tests._support import garden_plans
from utk_curio.backend.tests.test_agents.test_verified_rounds import KEY, PID, _rounds

NODE_TYPE = f"{garden_plans.PLAN}@1"
GOAL = "Plan two beds for the spring, maize beside beans."
GOOD = '{\n  "season": "spring",\n  "beds": [\n    { "name": "north", "crop": "Maize" },\n    { "name": "south", "crop": "Beans" }\n  ]\n}'
WRONG = GOOD.replace('"Beans"', '"Bean"').replace('"season"', '"seasons"')
SAYS = ("the document: 'season' is missing\n"
        "the document: there is no 'seasons' here. Did you mean season? It takes beds, plots, season, spacing, title\n"
        "beds[1].crop: 'Bean' is not one of its choices. Did you mean Beans? It takes Beans, Maize, Squash, Onions")
SEASON = {"name": "season", "type": "choice", "label": "Season", "default": "fall",
          "options": {"choices": ["spring", "summer", "fall"]}}


class _Sandbox:
    """The sandbox's own ``/exec``, in this process, its isolation off. Every request it got is kept."""

    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, endpoint, payload):
        from utk_curio.sandbox.app import api, app

        assert endpoint.endswith("exec"), endpoint
        self.calls.append(payload)
        previous, api._isolation_state = api._isolation_state, False
        try:
            return app.test_client().post("/exec", json=payload).get_json()
        finally:
            api._isolation_state = previous


@pytest.fixture()
def garden(tmp_curio, monkeypatch):
    """A Garden Plan node in a dataflow that uses the package: the node, the dataflow, and the sandbox it runs in."""
    from utk_curio.sandbox.util.db import release_connection

    monkeypatch.delenv("CURIO_SANDBOX_TOKEN", raising=False)
    release_connection()
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_curio / ".curio" / "data"))
    garden_plans.in_store(KEY)
    node = {"id": "garden", "type": NODE_TYPE, "goal": GOAL, "content": "", "metadata": {"widgets": []}}
    spec = {"dataflow": {"nodes": [node], "edges": [], "name": "wf", "task": GOAL, "packages": [garden_plans.GARDEN_PLANS]}}
    projects_storage.write_spec(KEY, PID, spec)
    yield node, spec, _Sandbox()
    release_connection()


# --- What an agent that writes the node reads ------------------------------------------


def test_the_block_holds_the_grammars_rules_and_the_function_that_takes_the_document(app, garden):
    from utk_curio.backend.app.agents.application import dataflow_block
    from utk_curio.backend.app.agents.domain import dataflow_block as domain

    with app.test_request_context():
        block = dataflow_block.compose(KEY, PID, node_type=NODE_TYPE, datasets=())
    words = domain.words()
    heading, _, rest = block.partition(words["rules"])
    assert "test.garden-plans/garden-plan (Garden Plan): Plans the beds of a garden" in heading
    function, _, rest = rest.lstrip("\n").partition("\n```json\n")
    assert function == "- garden_plan.plan(document): Each bed's plants, from the plan of a garden."
    rules, _, rest = rest.partition("\n```\n")
    assert json.loads(rules) == garden_plans.rules()
    assert words["starter"] in rest and '"crop": "Maize"' in rest
    # Nothing it cannot use: a document calls no function.
    assert words["functions"] not in block


def test_rules_too_long_to_read_are_left_out_whole(garden):
    """Cut short, they would call a document right that they refuse."""
    from utk_curio.backend.app.agents.domain import dataflow_block as domain

    def layout(rules: str) -> str:
        return domain.layout(template=domain.Template(id="a/b", label="B", description="Plans.", rules=rules))

    longest = json.dumps({"$comment": ""}).replace('""', '"' + "x" * (domain.MAX_RULES_CHARS - 14) + '"')
    assert len(longest) == domain.MAX_RULES_CHARS
    assert longest in layout(longest)
    cut = layout(longest + " ")
    assert "xxx" not in cut
    assert f"- {domain.words()['left-out-rules'].replace('{count}', f'{domain.MAX_RULES_CHARS + 1:,}')}." in cut


def test_the_roster_says_that_the_node_holds_a_document(garden):
    from utk_curio.backend.app.agents.application.turns.roster import _frame, _template_line
    from utk_curio.backend.app.packages.service import available_templates

    rows = {row["id"]: row for row in available_templates(KEY, PID)}
    says = f"({_frame('template-document')})"
    assert _template_line(rows[garden_plans.PLAN]).endswith(says)
    assert [name for name, row in rows.items() if says in _template_line(row)] == [garden_plans.PLAN, garden_plans.SOWING]


# --- What is refused before it is written ----------------------------------------------


def test_a_document_that_is_no_json_is_refused_with_where_and_any_other_is_left_to_its_run(app, garden):
    from utk_curio.backend.app.agents.application.turns import grounding
    from utk_curio.backend.app.agents.domain import document_validation

    def refusal(content: str) -> str | None:
        with app.test_request_context():
            return grounding._document_refusal(KEY, PID, NODE_TYPE, content)

    mistake = "Line 3, column 3 of the document: a comma is missing before this."
    said = refusal(GOOD.replace('"spring",', '"spring"'))
    assert said == document_validation.refusal_text(NODE_TYPE, {"detail": mistake}, grammar_id="garden-plan")
    assert mistake.removesuffix(".") in said and "a garden-plan document" in said
    assert "this is no value" in refusal("No garden can be planned from these inputs.")
    # What the rules say of it is the run's to say: no process of the server's works through them.
    assert [refusal(GOOD), refusal(WRONG), refusal('{"beds": "[!! input_0 !!]"}')] == [None] * 3


def test_a_chip_its_run_would_refuse_is_refused_as_in_code(garden):
    from utk_curio.backend.app.agents.application.turns.grounding import _reference_problems

    def problems(content: str, current: str = "") -> list[str]:
        return _reference_problems(content, current, None, {"widgets": [SEASON], "inputs": [{"slot": 0}]}, run=garden_plans.TAKES_A_PLAN)

    assert problems('{"season": "[!! season !!]", "plots": "[!! input_0 !!]"}') == []
    [missing] = problems('{"season": "[!! year !!]"}')
    [unwired] = problems('{"plots": "[!! input_2 !!]"}')
    assert "[!! year !!]" in missing and "input_2 has no edge" in unwired
    # One the node holds already is the user's own.
    assert problems('{"season": "[!! year !!]"}', current='{"title": "[!! year !!]"}') == []


def test_a_document_given_as_an_object_is_its_text(garden):
    from utk_curio.backend.app.agents.application.proposals.mint import _content_refusal, _holds_document
    from utk_curio.backend.app.agents.domain.content import extract_node_content
    from utk_curio.backend.app.packages.service import available_templates

    (row,) = [row for row in available_templates(KEY, PID) if row["id"] == garden_plans.PLAN]
    assert _holds_document(row, NODE_TYPE)
    text = extract_node_content(json.loads(GOOD), document=True)
    assert json.loads(text) == json.loads(GOOD)
    assert _content_refusal(json.loads(GOOD), text, row) is None


# --- The rounds ------------------------------------------------------------------------


def test_a_round_with_wrong_words_is_told_each_with_its_place_and_mends_them(app, garden):
    node, spec, sandbox = garden
    _events, outcome, asked = _rounds(app, node, replies=[f"```json\n{WRONG}\n```", GOOD], exec_fn=sandbox, spec=spec)

    assert outcome["verdict"] == "pass", outcome["attempts"]
    assert outcome["rounds"] == 2 and outcome["candidate"] == GOOD
    first, second = outcome["attempts"]
    assert (first["verdict"], first["kind"], second["verdict"]) == ("fail", "execution-error", "pass")
    assert asked[1]["previousAttempt"] == WRONG
    assert asked[1]["validationError"].strip() == SAYS
    # Each round ran as the node's own run does, with the rules and the module.
    for payload in sandbox.calls:
        assert payload["document_rules"] == garden_plans.rules()
        assert payload["package_modules"]["names"] == ["garden_plan"]
        assert "return plan(checked({" in payload["code"]


def test_the_document_a_node_holds_runs_first_and_passes_as_it_is(app, garden):
    node, spec, sandbox = garden
    node["content"] = GOOD
    _events, outcome, asked = _rounds(app, node, replies=[], exec_fn=sandbox, spec=spec, start_from_current=True)
    assert (outcome["verdict"], outcome["rounds"], asked) == ("pass", 1, [])
    assert outcome["attempts"][0]["source"] == "current content"


def test_a_round_may_declare_the_widgets_its_document_reads(app, garden):
    """As code may: the run reads them. A chart's spec declares none, which no run reads."""
    node, spec, sandbox = garden
    document = {"season": "[!! season !!]", "beds": [{"name": "north", "crop": "Maize"}]}
    reply = json.dumps({"content": document, "widgets": [SEASON]})
    _events, outcome, _asked = _rounds(app, node, replies=[reply], exec_fn=sandbox, spec=spec)

    assert outcome["verdict"] == "pass", outcome["attempts"]
    assert json.loads(outcome["candidate"]) == document
    (payload,) = sandbox.calls
    assert '"season": "fall"' in payload["code"]


def test_a_round_that_reads_a_widget_nobody_declared_is_told_to_declare_it(app, garden):
    node, spec, sandbox = garden
    _events, outcome, asked = _rounds(
        app, node, replies=[GOOD.replace('"spring"', '"[!! season !!]"'), GOOD], exec_fn=sandbox, spec=spec)
    assert outcome["verdict"] == "pass" and len(sandbox.calls) == 1
    assert agent_text.message("solve.widget-undeclared", widget="season") in asked[1]["validationError"]


def test_an_answer_in_one_line_ends_the_rounds_as_in_code(app, garden):
    node, spec, sandbox = garden
    line = "No garden can be planned: the goal names no crop that the grammar knows."
    _events, outcome, _asked = _rounds(app, node, replies=[line], exec_fn=sandbox, spec=spec)
    assert (outcome["verdict"], outcome["stoppedBy"], sandbox.calls) == ("fail", "answer", [])
    assert line in outcome["attempts"][0]["detail"]
