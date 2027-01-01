"""A whole build, from a request to a dataflow that works, on a Curio served on a port.

``live.LiveRun`` drives the app over HTTP as it drives a hosted one: it asks
the Dataflow Builder, follows its turn, solves the plan it lands, runs the
dataflow on the server and hands it to what opens it in a browser. The model
is scripted, the sandbox is its own routes in this process, which runs the
nodes' code, and a stand-in for the page starts its Run all. So these hold the
driver to what the routes really answer: when a turn and a Solve end, how they
are stopped, how often a node was tried and what every agent used.
"""
from __future__ import annotations

import json
import time

import pytest

from utk_curio.backend.app.agents.application.turns import titles
from utk_curio.backend.app.agents.evaluation import builds, live
from utk_curio.backend.app.agents.evaluation.fixtures import FIXTURE_ROOT, load_fixture
from utk_curio.backend.app.agents.evaluation.report import RunReport
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.tests._support import llm_deployment
from utk_curio.backend.tests._support.plan_answers import PLAN_LANDED, after_the_plan
from utk_curio.backend.tests._support.served_app import served
from utk_curio.backend.tests.test_agents._reconstruction_driver import InProcessDriver
from utk_curio.backend.tests.test_execution.test_runner import in_process_sandbox  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_runs.test_runs_on_a_copy import sandbox  # noqa: F401 - a fixture
from utk_curio.tools import agent_eval

CODE, VIEW = "curio.builtin/python-computation", "curio.builtin/vis-simple"
PLAN = {
    "goal": "double some numbers",
    "nodes": [
        {"ref": "numbers", "nodeType": CODE, "title": "Numbers", "intent": "numbers: three synthetic sample numbers"},
        {"ref": "doubled", "nodeType": CODE, "title": "Doubled", "intent": "doubled: twice each of them"},
        {"ref": "table", "nodeType": VIEW, "title": "Table", "intent": "table: what came out"},
    ],
    "edges": [{"from": "numbers", "to": "doubled"}, {"from": "doubled", "to": "table"}],
}
NUMBERS = "import pandas as pd\nreturn pd.DataFrame({'n': [1, 2, 3]})"
DOUBLED = "out = input_0.copy()\nout['n'] = out['n'] * 2\nreturn out"
#: What each call of the scripted model uses: the cached tokens are among the input's.
USED = {"inputTokens": 100, "outputTokens": 10, "cacheReadTokens": 40}
WIDGET = load_fixture(FIXTURE_ROOT / "dataflows" / "widget.prompt.json")
#: The model each build's account is set to, one of this Curio's own.
MODEL = "asked-model"
#: The model's own server behind a gateway, which the gateway's error names.
SERVER = "gpu-07.models.internal"


class Model:
    """A scripted model: its plan, its answer once the plan landed, then the
    code of the node each request names by its intent, one of *codes* by that
    word, or what it answers that node's try of a number with. *thinks* is
    called before its plan. A call for a node ends as a real one does, once
    the time of who waits for it is over (``providers.bounded``)."""

    def __init__(self, monkeypatch, *, thinks=lambda: None, **codes):
        self.codes, self.thinks, self.calls, self.tries = codes, thinks, 0, {}
        monkeypatch.setattr(providers, "run_chat_turn", self.run)
        monkeypatch.setattr(providers, "stream_chat_turn", self.stream)

    def _reply(self, messages, usage_out) -> str:
        if usage_out is not None:
            usage_out.update(USED)
        if messages[0].get("content") == titles.title_prompt():
            return "Numbers"
        self.calls += 1
        if self.calls == 1:
            self.thinks()
            return f"Here is the plan.\n```curio.v1\n{json.dumps({'dataflowPlan': PLAN})}\n```"
        if after_the_plan(messages):
            return PLAN_LANDED
        asked = InProcessDriver.delegate_inputs(messages)
        word = next((word for word in self.codes if f"{word}:" in str(asked.get("intent"))), None)
        assert word, f"no code for the node asked for: {asked or messages[-1]}"
        self.tries[word] = self.tries.get(word, 0) + 1
        code = self.codes[word]
        return code(self.tries[word]) if callable(code) else code

    def run(self, config, messages, max_output_tokens=None, usage_out=None, **kwargs):
        text = self._reply(messages, usage_out)
        if providers.bound_ended():
            raise providers.CallEnded()
        return providers.ChatTurn(text=text)

    def stream(self, config, messages, max_output_tokens=None, usage_out=None, *, finish=None, **kwargs):
        yield self._reply(messages, usage_out)


class Driven(live.HttpClient):
    """The driver's own client, which keeps what it asked an agent for."""

    def __init__(self, base_url: str, token: str):
        super().__init__(base_url=base_url, token=token)
        self.asked: list[str] = []

    def _opened(self, path, method, payload, timeout):
        self.asked.append(path.rpartition("/attachments/")[2].partition("/")[2])
        return super()._opened(path, method, payload, timeout)

    def waits_for(self, ending: str) -> None:
        """A model that takes until the driver asked for *ending*."""
        until = time.monotonic() + 60
        while not any(path.endswith(ending) for path in self.asked):
            assert time.monotonic() < until, f"the driver never asked for {ending}: {self.asked}"
            time.sleep(0.05)

    def build(self, **more):
        """One build of the widget's request, whose page starts its Run all and shows each node drawn."""
        def page(record, project_id, signed_in, names, ended):
            self.json(f"/api/projects/{project_id}/runs", method="POST", payload={})
            return {"shown": {node: {"output": {"code": "success"}} for node in names}, "run": ended(), "said": []}

        run = live.LiveRun(client=self, templates=agent_eval.template_index(), report=RunReport(run_id="r"),
                           look=page, **more)
        return run.run_fixture(WIDGET, example=agent_eval._examples_for([WIDGET])["widget"])


@pytest.fixture()
def app(tmp_curio, tmp_path):
    """On a SQLite file, so each thread has a connection of its own, as on a server."""
    from utk_curio.backend.tests._unit_fixtures import app_on_a_file

    with app_on_a_file(tmp_path / "builds.db") as application:
        yield application


@pytest.fixture()
def driven(app, sandbox, in_process_sandbox, monkeypatch):  # noqa: F811 - the fixtures above
    """The driver of a served Curio whose Solve and whose runs execute code in
    this process, signed in as each build is: as an account it made, whose
    agents answer with a model that is not this Curio's default."""
    from utk_curio.backend.app.execution import runner

    llm_deployment.change_first(monkeypatch, models=("default-model", MODEL))
    monkeypatch.setattr(runner, "_http_exec", in_process_sandbox)
    monkeypatch.setattr(live, "POLL_S", 0.05)
    with served(app) as curio:
        address = f"http://127.0.0.1:{curio.port}"
        yield Driven(address, agent_eval._signs_up(address, MODEL)().token)


def test_a_build_goes_from_its_request_to_a_dataflow_that_works(driven, monkeypatch):
    """Every run of an agent is counted once, the turn's own two calls and a
    builder's for each node, and the cached tokens apart, and each ran on the
    model its account was set to, the agents the Builder handed work to too."""
    model = Model(monkeypatch, numbers=NUMBERS, doubled=DOUBLED)
    record = driven.build(model=MODEL)
    assert record.error is None, record.error
    assert (record.works, record.problems) == (True, []), record.problems
    assert [(node["name"], node["status"], node.get("tries")) for node in record.nodes] == [
        ("Numbers", "ok", 1), ("Doubled", "ok", 1), ("Table", "forwarded", None)]
    assert model.calls == 4 and model.tries == {"numbers": 1, "doubled": 1}
    assert record.usage == {key: 4 * count for key, count in USED.items()}
    assert {(run["status"], run["model"]) for run in record.runs} == {("ok", MODEL)}
    assert len({run["coord"] for run in record.runs}) == 2, "the Builder handed no work to another agent"
    assert record.score is not None and record.digests.prompt_sha256 == WIDGET.prompt_sha256()
    assert "turns" in driven.asked and "solve/stream" in driven.asked
    assert not any(path.endswith(("stop", "cancel")) for path in driven.asked)
    # The account's ledger holds the one call no chat does too, the conversation's title.
    from utk_curio.backend.app.agents.repositories import ledger
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.users.models import User

    account = User.query.filter(User.username.like("ada\\_%", escape="\\")).one()
    assert ledger.aggregates(_user_dir_key(account))["usage"] == {key: 5 * count for key, count in USED.items()}


def test_a_node_gets_its_tries_over_every_pass_of_a_solve_and_no_more(driven, monkeypatch):
    """Curio gives a node as many tries in each pass, and a Solve makes pass
    after pass. The second is cancelled as it starts, so a node whose tries
    are spent costs at most the request it was asked with meanwhile."""
    monkeypatch.setattr(builds, "TRIES", 3)  # what the suite's Curio gives a pass
    model = Model(monkeypatch, numbers=NUMBERS, doubled=lambda at: f"raise ValueError('no such row {at}')")
    record = driven.build()
    assert driven.asked.count("solve/cancel") == 1 and driven.asked.count("solve/stream") == 1
    assert model.tries["numbers"] == 1 and model.tries["doubled"] in (3, 4)
    assert record.works is False and record.as_dict()["triedOut"] == ["Doubled"]
    unwritten = record.problems[0]
    assert (unwritten["part"], unwritten["name"]) == ("built", "Doubled")
    assert unwritten["error"].startswith("nobody wrote what it holds: ") and "no such row" in unwritten["error"]
    # Each try is kept, by its node: what was wrong with it, and its code.
    doubled = next(node["node"] for node in record.nodes if node["name"] == "Doubled")
    tried = record.as_dict()["tried"][doubled]
    assert len(tried) >= 3, tried
    assert all("no such row" in one["code"] and "no such row" in one["stderrTail"] for one in tried), tried


def test_what_a_solve_left_when_its_own_time_was_over_is_solved_in_the_next(driven, monkeypatch):
    """Curio ends a Solve after a quarter of an hour, which a slow model needs
    for a few nodes alone, and a build has twice that."""
    monkeypatch.setenv("CURIO_SOLVE_SESSION_DEADLINE", "3")

    def slowly(at):
        time.sleep(4 if at == 1 else 0)
        return NUMBERS

    model = Model(monkeypatch, numbers=slowly, doubled=DOUBLED)
    record = driven.build()
    assert record.error is None, record.error
    assert driven.asked.count("solve/stream") >= 2 and "solve/cancel" not in driven.asked
    assert model.tries["numbers"] >= 2 and (record.works, record.problems) == (True, []), record.problems


def test_a_solve_past_the_builds_time_is_cancelled_and_the_build_does_not_work(driven, monkeypatch):
    """A builder that thinks past the build's time sends nothing, so the
    driver looks at the clock while the stream is silent too."""
    def slowly(at):
        driven.waits_for("solve/cancel")
        return NUMBERS

    monkeypatch.setattr(live, "SILENCE_S", 1)
    monkeypatch.setattr(live, "fixture_budget_s", lambda: 6)
    model = Model(monkeypatch, numbers=slowly, doubled=DOUBLED)
    record = driven.build()
    assert record.error is None, record.error
    assert driven.asked.count("solve/cancel") == 1 and "jobs/stream" in driven.asked
    assert model.tries == {"numbers": 1}, "a node was asked for once the build's time was over"
    assert record.works is False and record.problems[0] == {
        "part": "built", "error": "its agents were stopped after 0 minutes"}
    assert record.usage["inputTokens"] == 3 * USED["inputTokens"]


def test_a_turn_past_the_builds_time_is_stopped_and_nothing_is_solved(driven, monkeypatch):
    monkeypatch.setattr(live, "SILENCE_S", 1)
    monkeypatch.setattr(live, "fixture_budget_s", lambda: 0.5)
    model = Model(monkeypatch, thinks=lambda: driven.waits_for("/stop"), numbers=NUMBERS, doubled=DOUBLED)
    record = driven.build()
    assert record.error is None, record.error
    assert sum(path.endswith("/stop") for path in driven.asked) == 1 and "solve/stream" not in driven.asked
    assert model.tries == {} and record.works is False
    assert record.problems[0]["error"].startswith("its agents were stopped after")


def test_a_build_another_model_answered_part_of_is_not_judged(driven, monkeypatch):
    Model(monkeypatch, numbers=NUMBERS, doubled=DOUBLED)
    record = driven.build(model="default-model")
    assert record.works is None and record.error == f"default-model was asked, and {MODEL} answered too"
    assert record.usage["inputTokens"] == 400, "what it spent is counted all the same"
    with pytest.raises(live.LiveEvalRefused, match="no endpoint of this Curio lists the model 'gone-model'"):
        agent_eval._signs_up(driven.base_url, "gone-model")()


def test_an_agent_that_never_had_a_model_is_no_other_model_answering(driven, monkeypatch):
    """A delegate whose configuration does not resolve asks no model, and its
    record names none: the build is judged by what it came to."""
    from utk_curio.backend.app.agents.infrastructure import provider_config

    resolve = provider_config.resolve_llm

    def unresolved(*args, **kwargs):
        if "as_a_helper" in kwargs:  # as a delegate's run asks
            raise provider_config.ProviderConfigError("No LLM configuration answers this run.")
        return resolve(*args, **kwargs)

    monkeypatch.setattr(provider_config, "resolve_llm", unresolved)
    monkeypatch.setattr(live, "WAITS_S", 1)
    Model(monkeypatch, numbers=NUMBERS, doubled=DOUBLED)
    record = driven.build(model=MODEL)
    assert "" in {run["model"] for run in record.runs}, "every agent had a model, so this says nothing"
    assert record.error is None and record.works is False


def test_a_turn_that_failed_says_so_and_what_it_spent_is_counted(driven, monkeypatch):
    def fails():
        raise RuntimeError(f"502 from http://{SERVER}:8000/v1")

    Model(monkeypatch, thinks=fails, numbers=NUMBERS, doubled=DOUBLED)
    record = driven.build()
    assert record.works is None and record.error.startswith("the agent's turn failed: ")
    assert record.usage == USED and [run["status"] for run in record.runs] == ["error"]
    assert SERVER not in json.dumps(record.as_dict())


def test_a_build_whose_builder_failed_names_no_server_in_what_is_kept_of_it(driven, monkeypatch):
    """What is kept of a build is published. A hosted Curio says in words of its
    own how a call of its models failed, in the chat, the plan and the node's
    result, where the gateway's would name the server behind it."""
    def down(at):
        raise RuntimeError(f"502 from http://{SERVER}:8000/v1")

    monkeypatch.setattr(live, "WAITS_S", 1)
    Model(monkeypatch, numbers=down, doubled=DOUBLED)
    record = driven.build()
    assert record.error is None, record.error
    assert record.works is False and record.problems[0]["error"].startswith("nobody wrote what it holds: ")
    assert SERVER not in json.dumps(record.as_dict())
