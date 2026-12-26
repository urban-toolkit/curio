"""What the skill evaluations count of a skill a view tool hands a chat.

``agent_eval.py skills`` counts, for each run with its skill, whether the
skill reached a model (``used``, the benchmark's ``reach``). A chat on the
canvas is handed a node's skills with a view tool's first result on that node
(``skill_runs.handed_on_touch``), with no call of ``skill.read``.

Each run is the worker's own (``Worker.run``, its seams installed as a
worker's are), on the scripted provider (``testing_provider``), which grades
too. New names are read inside each test, so this module imports on a
checkout without them and each test fails on its own.
"""

from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import scripted  # noqa: F401 - the workers' fixture

REPO_ROOT = Path(__file__).resolve().parents[4]
VIEW_ANALYST = "agent.curio.view-analyst@1"
#: A skill the View Analyst's chat lists, and is handed with its first picture of a chart.
SKILL = "vega-lite-views"
CHART = "sides-chart"
SPEC = {"mark": "bar", "encoding": {"x": {"field": "side", "type": "nominal"},
                                    "y": {"field": "score", "type": "quantitative"}}}
FLOW = {"dataflow": {
    "nodes": [
        {"id": "sides", "type": "curio.builtin/data-loading", "title": "Sides", "in": "DEFAULT", "out": "DEFAULT",
         "goal": "", "content": "import pandas as pd\n\nreturn pd.DataFrame({'side': ['North'], 'score': [0.5]})"},
        {"id": CHART, "type": "curio.builtin/vis-vega", "title": "Sides chart", "in": "DEFAULT", "out": "DEFAULT",
         "goal": "", "content": json.dumps(SPEC)},
    ],
    "edges": [{"id": "e1", "source": "sides", "target": CHART, "sourceHandle": "out", "targetHandle": "in"}],
    "name": "Sides", "task": "",
}}
#: A call of a view tool on the chart, whose result hands the chat the chart's skills.
LOOK = calls._call("view.picture", {"nodeId": CHART})


@pytest.fixture()
def worker(client, user_and_token, scripted, tmp_path, monkeypatch):  # noqa: F811 - the fixture above
    """A worker of ``agent_eval.py skills`` on this test's app, its seams
    installed, with the packages Curio ships in the catalog."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.tools import skill_eval_worker

    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(REPO_ROOT / "packages"))
    calls._taken_off_after(monkeypatch)
    user, token = user_and_token
    made = skill_eval_worker.Worker.__new__(skill_eval_worker.Worker)
    made.client, made.headers, made.secrets = client, _auth(token), {}
    made.results, made.folders, made.stop_early = tmp_path / "results", {}, True
    made.user_key, made.endpoint = _user_dir_key(user), types.SimpleNamespace(model="scripted")
    made.seams = skill_eval_worker._Seams()
    made.seams.install()
    return made


def _task(tmp_path, **more):
    """A run of the View Analyst's chat on the canvas of :data:`FLOW`, with the skill."""
    from utk_curio.backend.app.agents.evaluation import skill_evals

    flow = tmp_path / "flow.json"
    flow.write_text(json.dumps(FLOW), encoding="utf-8")
    return skill_evals.Task(**{
        "kind": skill_evals.TASK, "skill": SKILL, "key": "eval-1/with_skill/run-1",
        "condition": skill_evals.WITH_SKILL, "run": 1, "message": "What does the chart show?",
        "context": skill_evals.Context(agent=VIEW_ANALYST, dataflow=flow), "case": 1,
        "expected_output": "What the chart shows.", "assertions": ("The answer names a side.",), **more,
    })


def test_a_skill_a_view_hands_the_chat_counts_as_used_and_not_as_loaded(worker, tmp_path):
    """The chat looks at the chart, and its picture's result hands it the
    chart's skills. The skill reached the model, so the run used it, and the
    benchmark's reach counts the run; the chat never loaded it, so it is
    among no loaded skill."""
    from utk_curio.backend.app.agents.evaluation import benchmark

    task = _task(tmp_path)
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(LOOK, "The north side.", calls._grade(task))
    record = worker.run(task)

    assert "error" not in record, record
    sent = [str(message.get("content")) for messages in testing_provider.captured() for message in messages]
    assert any(f'<skill_content name="{SKILL}">' in text for text in sent), "the look handed the chat no skill"
    assert (record["held"], record["loaded"], record["loadedSkills"]) == ("listed", False, []), record
    assert record["used"] is True, f"the record says {SKILL} reached no model, though a view handed it to the chat"
    assert SKILL in record["handedWithAView"], record
    reach = benchmark.score(worker.results, {})["overall"]["reach"]
    assert (reach["count"], reach["of"]) == (1, 1), reach
