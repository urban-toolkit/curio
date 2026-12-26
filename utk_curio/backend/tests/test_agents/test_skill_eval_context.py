"""A skill evaluation's run sends the context a browser's chat sends beside each message (memo dev/44).

The canvas composes it on every send (``composeAgentRunContext`` in
``src/services/agents/agentRunContext.ts``), from the reads the agent's
manifest declares: ``Target node: {...}`` for the node the agent is attached
to, and the rest, but the dataflow's graph, which the run route adds
(``turns/canvas_context.py``). A run of ``agent_eval.py skills`` posts its
message to the same route, so it posts this beside it
(``evaluation/run_context.py``), or its model would be told less than a
user's model is: a Node Builder attached to a chart would not know which node
"this chart" is. That the route tells an evaluation's run the graph as it
tells a browser's is ``test_graph_context.py``'s.

The composer is the canvas's, repeated in Python, so its cases here are the
canvas's own (``src/tests/attach/agentRunContext.test.ts``), on the saved
dataflow an evaluation's run holds in place of the live canvas, and every
label it writes must be one the TypeScript writes. What it says a node received
and made is held to the cases of ``nodeRuntimeSummary.cases.json``, which the
canvas's own test runs too. A run of the visual set hands it each node's state
as its tab holds it, and what the person selected.

New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""

from __future__ import annotations

import json
from pathlib import Path

from utk_curio.backend.tests._support.agent_routes import _auth

REPO_ROOT = Path(__file__).resolve().parents[4]
#: The canvas's composer, whose labels the twin must write as it does.
CANVAS_COMPOSER = (REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows" / "src" / "services" / "agents"
                   / "agentRunContext.ts")
NAME = "wf"
GOAL = "analyze heat risk"
#: The canvas of the TypeScript cases, as the server holds it: a node with
#: code and a goal, and a second node with neither code nor a run.
SPEC = {"dataflow": {
    "nodes": [
        {"id": "n1", "type": "CODE", "x": 0, "y": 0, "content": "print('old')", "out": "DEFAULT", "in": "DEFAULT",
         "goal": "load the data"},
        {"id": "n2-unsaved", "type": "CODE", "x": 10, "y": 10, "content": "", "goal": "brand new"},
    ],
    "edges": [],
    "name": NAME,
    "task": GOAL,
    "timestamp": 1_700_000_000_000,
}}
WIRED = {"dataflow": {**SPEC["dataflow"], "edges": [
    {"id": "e1", "source": "n1", "target": "n2-unsaved", "sourceHandle": "out", "targetHandle": "in"}]}}
ON_N1 = {"kind": "node", "targetId": "n1"}
ON_N2 = {"kind": "node", "targetId": "n2-unsaved"}
CANVAS = {"kind": "canvas"}


def _compose(reads, target, spec=SPEC, **more):
    from utk_curio.backend.app.agents.evaluation import run_context

    return run_context.compose(reads, target, spec, name=NAME, goal=GOAL, **more)


# --- The canvas's cases -------------------------------------------------------------


def test_a_node_attachments_content_reads_compose_labeled_fragments_byte_for_byte():
    context = _compose(["dataflowContext", "nodeId", "subtask", "workflowGoal"], ON_N1)
    # Each read's labeled line; dataflowContext is the route's.
    assert context == "Node ID: n1\nSubtask: load the data\nTask: analyze heat risk"
    # So no node's code, and no other node, rides it.
    assert "print('old')" not in context
    assert "n2-unsaved" not in context


def test_the_reads_of_the_dataflows_graph_compose_nothing_on_any_target():
    # The route adds the graph (turns/canvas_context.py), as it does beside a
    # browser's message; targetContext is the graph away from a node.
    for target in (CANVAS, ON_N1, {"kind": "connection", "targetId": "e1"}):
        assert _compose(["dataflowContext"], target, WIRED) is None, target
        assert _compose(["graphContext"], target, WIRED) is None, target
    for target in (CANVAS, {"kind": "connection", "targetId": "e1"}):
        assert _compose(["targetContext"], target, WIRED) is None, target


def test_generic_reads_compose_labeled_fragments_in_declared_order():
    context = _compose(["dataflowContext", "workflowGoal", "nodeId", "mission"], ON_N1)
    assert context == "Task: analyze heat risk\nNode ID: n1\nWorkflow: wf\nMission: analyze heat risk"


def test_node_scoped_reads_resolve_from_the_attached_node_which_never_ran():
    payload = json.loads(_compose(["nodeContext"], ON_N1))
    assert payload["id"] == "n1"
    assert payload["current_input"] == "no upstream input (declared: DEFAULT)"
    assert payload["current_output"] == "never-executed (declared: DEFAULT)"


def test_node_scoped_reads_are_omitted_for_canvas_attachments():
    assert _compose(["nodeContent", "nodeType", "currentTask"], CANVAS) is None


def test_agents_with_no_composable_reads_yield_none():
    assert _compose(["userMessage"], CANVAS) is None


def test_the_researcher_sends_its_mission_and_on_a_node_that_nodes_snapshot():
    reads = ["mission", "targetContext", "installedTemplates", "dataflowContext"]
    assert _compose(reads, CANVAS) == "Workflow: wf\nMission: analyze heat risk"
    lines = _compose(reads, ON_N1).split("\n")
    assert lines[:2] == ["Workflow: wf", "Mission: analyze heat risk"]
    assert len(lines) == 3 and lines[2].startswith("Target node: ")
    snapshot = json.loads(lines[2][len("Target node: "):])
    assert snapshot["id"] == "n1"
    assert snapshot["content"] == "print('old')"
    assert "never-executed" in snapshot["current_output"]
    assert "n2-unsaved" not in "\n".join(lines)


def test_a_canvas_attachment_that_reads_the_dataflow_alone_composes_nothing():
    assert _compose(["dataflowContext"], CANVAS) is None
    assert _compose(["graphContext"], CANVAS) is None


def test_the_dataflow_builder_composes_its_mission_no_graph_and_no_template_roster():
    context = _compose(["mission", "graphContext", "installedTemplates"], CANVAS, WIRED)
    assert context == "Workflow: wf\nMission: analyze heat risk"
    assert '"source":"n1"' not in context
    assert "n2-unsaved" not in context
    assert "Installed node templates:" not in context


def test_the_node_builder_on_the_canvas_composes_nothing_its_target_is_the_routes_graph():
    assert _compose(["nodeIntent", "targetContext", "externalSelection", "connectionSide"], CANVAS, WIRED) is None


def test_the_node_builder_on_a_node_composes_its_snapshot_and_its_intent():
    context = _compose(["nodeIntent", "targetContext"], ON_N1, WIRED)
    assert context.startswith("Node intent: load the data\nTarget node: ")
    snapshot = json.loads(context.split("Target node: ", 1)[1])
    assert snapshot == {"id": "n1", "type": "CODE", "goal": "load the data", "content": "print('old')",
                        "current_input": "no upstream input (declared: DEFAULT)",
                        "current_output": "never-executed (declared: DEFAULT)"}


def test_the_node_builder_on_a_connection_names_both_its_ends():
    context = _compose(["nodeIntent", "targetContext", "externalSelection", "connectionSide"],
                       {"kind": "connection", "targetId": "e1"}, WIRED)
    assert context == "Connection: the output of node n1 into the input of node n2-unsaved"


def _input_of(spec, read: str, target=ON_N2):
    """The ``current_input`` of the node *target* names, as the read *read* composes it."""
    context = _compose([read], target, spec)
    return json.loads(context[len("Target node: "):] if read == "targetContext" else context)["current_input"]


def test_a_node_wired_to_one_that_has_not_run_waits_for_input_from_it_through_both_node_reads():
    # 10-30, step 44's live runs: "no upstream input" read as a chart nothing
    # feeds, and the agent built a new loader for a chart wired to one.
    waiting = "waiting for input: wired from node n1 (CODE), which has not run"
    assert _input_of(WIRED, "targetContext") == waiting
    assert _input_of(WIRED, "nodeContext") == waiting


def test_a_node_wired_from_one_that_declares_widgets_names_them_through_both_node_reads():
    # 11-04, the widgets skill's case 3 on Claude Haiku 5.5 and gemma4: told
    # only which node fed the factor, both models declared a second widget on
    # the reader instead of setting the one on the node wired in.
    widget = {"name": "number_multiplier", "type": "number", "label": "Number Multiplier", "default": 10}
    multiplier = {**SPEC["dataflow"]["nodes"][0], "metadata": {"widgets": [widget]}}
    fed = {"dataflow": {**WIRED["dataflow"], "nodes": [multiplier, SPEC["dataflow"]["nodes"][1]]}}
    waiting = "waiting for input: wired from node n1 (CODE; widgets number_multiplier), which has not run"
    assert _input_of(fed, "targetContext") == waiting
    assert _input_of(fed, "nodeContext") == waiting


def test_a_node_wired_twice_from_one_node_names_it_once():
    twice = {"dataflow": {**SPEC["dataflow"], "edges": [
        {"id": "e1", "source": "n1", "target": "n2-unsaved", "sourceHandle": "out", "targetHandle": "in"},
        {"id": "e2", "source": "n1", "target": "n2-unsaved", "sourceHandle": "out", "targetHandle": "in_1"}]}}
    assert _input_of(twice, "targetContext") == "waiting for input: wired from node n1 (CODE), which has not run"


def test_a_node_wired_from_more_than_six_names_six_and_counts_the_rest():
    many = {"dataflow": {
        "nodes": [{"id": f"n{i}", "type": "CODE"} for i in range(8)] + [{"id": "sink", "type": "CODE"}],
        "edges": [{"id": f"e{i}", "source": f"n{i}", "target": "sink"} for i in range(8)],
    }}
    assert _input_of(many, "nodeContext", {"kind": "node", "targetId": "sink"}) == (
        "waiting for input: wired from "
        + "; ".join(f"node n{i} (CODE), which has not run" for i in range(6)) + "; and 2 more")


def test_a_node_joined_to_another_only_by_an_interaction_edge_still_has_no_upstream_input():
    # As the canvas saves an interaction edge (TrillGenerator).
    joined = {"dataflow": {**SPEC["dataflow"], "edges": [
        {"type": "Interaction", "id": "i1", "source": "n1", "target": "n2-unsaved", "sourceHandle": "in/out",
         "targetHandle": "in/out"}]}}
    assert _input_of(joined, "targetContext") == "no upstream input"


def test_a_node_that_ran_says_what_it_received_and_what_it_made_through_both_node_reads():
    made = {"dataType": "dataframe", "path": "art-1"}
    live = {"n1": {"output": {"code": "success"}, "stored": made},
            "n2-unsaved": {"input": made, "output": {"code": "success"}, "stored": made}}
    for read in ("targetContext", "nodeContext"):
        snapshot = json.loads(_compose([read], ON_N2, WIRED, live=live).removeprefix("Target node: "))
        assert snapshot["current_input"] == "dataframe from artifact art-1", read
        assert snapshot["current_output"] == "success: dataframe artifact art-1", read


def test_an_agent_that_reads_the_person_s_selections_is_told_them_on_one_line():
    selected = [{"node": "n1", "field": "hour", "rows": 2, "keys": [8, "nine"]}]
    assert _compose(["externalSelection"], CANVAS, selected=selected) == (
        'Selections in the user\'s views: [{"node":"n1","field":"hour","rows":2,"keys":[8,"nine"]}]')
    assert _compose(["externalSelection"], CANVAS) is None


def test_a_node_s_run_is_said_in_the_canvas_s_words():
    """Every case ``nodeRuntimeSummary.test.ts`` runs, through the twin."""
    from utk_curio.backend.app.agents.evaluation import run_context

    cases = json.loads((CANVAS_COMPOSER.parents[2] / "utils" / "nodeRuntimeSummary.cases.json").read_text(
        encoding="utf-8"))
    said = {
        "input": lambda case: run_context.summarize_input(case["data"], case.get("feeders") or []),
        "output": lambda case: run_context.summarize_output(case["data"], case.get("storeOutput")),
    }
    assert min(len(cases[kind]) for kind in said) >= 10, "the shared cases are not read"
    wrong = {case["about"]: (say(case), case["says"]) for kind, say in said.items() for case in cases[kind]
             if say(case) != case["says"]}
    assert not wrong, wrong


def test_the_dataset_finder_gets_at_least_the_mission_on_a_canvas():
    context = _compose(["mission", "nodeContext", "catalog"], CANVAS, WIRED)
    assert "Mission: analyze heat risk" in context
    assert "catalog" not in context
    assert "print('old')" not in context


def test_an_empty_canvas_yields_none_for_mission_less_reads():
    from utk_curio.backend.app.agents.evaluation import run_context

    empty = {"dataflow": {"nodes": [], "edges": []}}
    assert run_context.compose(["mission", "catalog"], CANVAS, empty, name="", goal="") is None


def test_every_label_the_twin_writes_is_one_the_canvas_writes():
    from utk_curio.backend.app.agents.evaluation import run_context

    canvas = CANVAS_COMPOSER.read_text(encoding="utf-8")
    missing = [label for label in run_context.LABELS if f'"{label}' not in canvas and f'{label}"' not in canvas]
    assert not missing, f"agentRunContext.ts writes none of {missing}"
    summaries = (CANVAS_COMPOSER.parents[2] / "utils" / "nodeRuntimeSummary.ts").read_text(encoding="utf-8")
    assert f'"{run_context.NEVER_EXECUTED}"' in summaries
    assert f"`{run_context.NO_INPUT}${{declared(data.in)}}`" in summaries
    assert "` (declared: ${value.trim()})`" in summaries
    # A node wired to others, with no input yet, and the nodes wired into it.
    wired = getattr(run_context, "WIRED_INPUT", None)
    assert wired, "the twin has no words for a node wired to others that has no input yet"
    unwritten = [word for word in wired if f'"{word}"' not in summaries]
    assert not unwritten, f"nodeRuntimeSummary.ts writes none of {unwritten}"
    assert f"const LISTED_SLOTS = {getattr(run_context, 'LISTED', None)};" in summaries


# --- What a run sends -----------------------------------------------------------------


def _worker(client, token):
    """A worker of ``agent_eval.py skills`` on this test's app and account."""
    from utk_curio.tools import skill_eval_worker

    worker = skill_eval_worker.Worker.__new__(skill_eval_worker.Worker)
    worker.client, worker.headers, worker.secrets = client, _auth(token), {}
    worker.seams = skill_eval_worker._Seams()
    return worker


def _sent_to_the_model(monkeypatch) -> list:
    from utk_curio.backend.app.agents.application.turns import titles

    sent = []

    def _fake_run(config, messages, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        sent.append(messages)
        return "ok"

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
    return sent


def _task(tmp_path, target: str, node: str | None):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    flow = tmp_path / "flow.json"
    flow.write_text(json.dumps({"dataflow": {
        "nodes": [
            {"id": "scores", "type": "curio.builtin/data-loading", "title": "Neighborhood scores",
             "content": "import pandas as pd\n\nreturn pd.DataFrame({'side': ['North'], 'score': [0.5]})",
             "goal": "Return the scores.", "in": "DEFAULT", "out": "DEFAULT"},
            {"id": "scores-chart", "type": "curio.builtin/vis-vega", "title": "Scores chart", "content": "",
             "goal": "", "in": "DEFAULT", "out": "DEFAULT"},
        ],
        "edges": [{"id": "e1", "source": "scores", "target": "scores-chart", "sourceHandle": "out",
                   "targetHandle": "in"}],
        "name": "Scores", "task": "",
    }}), encoding="utf-8")
    context = skill_evals.Context(agent="agent.curio.node-builder@1", dataflow=flow, target=target, node=node)
    message = "Write the Scores chart's Vega-Lite spec."
    return skill_evals.Task(kind=skill_evals.TASK, skill="vega-lite-starter", key="eval-1/with_skill/run-1",
                            condition=skill_evals.WITH_SKILL, run=1, message=message, context=context, case=1)


def _context_messages(sent: list) -> list[str]:
    from utk_curio.backend.app.agents.application.turns import policy

    frame = policy.context_frame()
    return [m["content"] for messages in sent for m in messages
            if m.get("role") == "user" and str(m.get("content") or "").startswith(frame)]


def test_a_run_on_a_node_tells_the_model_the_node_as_a_browser_does(
        client, user_and_token, tmp_curio, tmp_path, monkeypatch):
    sent = _sent_to_the_model(monkeypatch)
    _, token = user_and_token
    task = _task(tmp_path, "node", "scores-chart")
    record: dict = {}
    status, _body, _project, _before = _worker(client, token)._attempt(task, task.message, tmp_path, record)
    assert status == 200 and "error" not in record, record
    contexts = _context_messages(sent)
    assert contexts, "the model was sent no context beside the message"
    snapshot = json.loads(contexts[0].split("Target node: ", 1)[1].split("\n")[0])
    assert (snapshot["id"], snapshot["type"], snapshot["content"]) == ("scores-chart", "curio.builtin/vis-vega", "")
    # Wired to the loader, which has not run: not a chart nothing feeds.
    assert snapshot["current_input"] == ("waiting for input (declared: DEFAULT): wired from node scores "
                                         "(curio.builtin/data-loading), which has not run")
    assert snapshot["current_output"] == "never-executed (declared: DEFAULT)"
    assert record["contextChars"] == len(contexts[0].split("\n", 1)[1])
    # On a node the route adds no graph: the snapshot is the whole context.
    from utk_curio.backend.app.agents.application.turns import canvas_context

    assert canvas_context.graph_frame() not in contexts[0]
    assert "import pandas as pd" not in contexts[0]


# A run on the canvas is told the dataflow's graph, which the route adds as it
# does for a browser's run: test_graph_context.py's
# test_an_evaluations_run_on_the_canvas_is_told_the_graph_as_a_browsers_run_is.


def test_a_case_s_models_reach_its_account_so_models_search_lists_them(
        client, user_and_token, tmp_curio, tmp_path, monkeypatch):
    """A test case's ``models`` are model packages its evaluation account
    holds: the worker adds each to the account before the run, through the
    Model Catalog's own Add (``POST /api/packages/catalog/install``), so the
    run's ``models.search`` lists it and its node code may load it. A run
    whose account holds it already adds nothing and fails nothing."""
    import dataclasses

    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.packages.repositories.store import package_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    # The package catalog Curio ships, as the worker's runner copies it.
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(REPO_ROOT / "packages"))
    _sent_to_the_model(monkeypatch)
    user, token = user_and_token
    key = _user_dir_key(user)

    def listed() -> list[str]:
        status, text = tools.execute_read_tool("models.search", user_key=key, project_id="", target=None, params={})
        assert status == "ok", text
        return [row["id"] for row in json.loads(text)["models"]]

    assert listed() == [], "the account held a model before the run added one"
    task = _task(tmp_path, "canvas", None)
    task = dataclasses.replace(task, context=dataclasses.replace(task.context, models=("model.curio.ddrnet23-slim@1",)))
    worker = _worker(client, token)
    for attempt in (1, 2):
        record: dict = {}
        status, _body, _project, _before = worker._attempt(task, task.message, tmp_path, record)
        assert status == 200 and "error" not in record, (attempt, record)
        assert listed() == ["model.curio.ddrnet23-slim"], attempt
        # With the package its node's code imports, which the Add brings.
        assert (package_dir(key, "curio.segmentation@1") / "sources" / "semantic_segmentation.py").is_file(), attempt
