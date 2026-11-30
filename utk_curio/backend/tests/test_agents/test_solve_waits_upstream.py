"""Step 5.16 of the agent chat plan: a Solve of the whole plan asks no builder the upstream rule holds back.

The 11-30 dev check of #1664 (ci-reports/plan-rows-titles-dev-1130/SUMMARY.md,
side finding 1): a plan of a loader, a count and a chart paused with the
loader waiting for another search, its Dataset Finder having found no usable
source. A Solve of the whole plan started there asked the count's Node
Builder 11 times in 33 s, until it was stopped. Each time the builder
answered in one line that the upstream loading node held no code: an
attempt of kind ``one-line-answer``, which is neither weak nor no-carry, so
every pass targeted the count again (``SolveBatch._pass_targets``), up to
``SOLVE_MAX_PASSES``. The ``upstream-blocker`` kind is set only once code ran
(``domain/validation.py``), and no code ever ran.

- The upstream rule has one definition on each side, the dock's
  ``upstreamWaitOf`` (``services/agents/planBuild.ts``) and the server's
  ``agents/domain/upstream_wait.py``, and both run the cases of
  ``services/agents/upstreamWait.cases.json``: a node waits while a node
  upstream of it, over data connections, waits for its source or runs code
  and holds none.
- A Solve of the whole plan reads it before it asks a node's builder for
  code: a node it holds back is pending, saying after which node and why,
  and its builder is not asked. A later pass asks for it only once what it
  waits on can change: something it reads changed, or a node upstream of it
  is in that pass.
- A node whose builder answered in one line instead of writing code is asked
  again only once something it reads changed: asked again with the same
  inputs, the builder only repeats its answer.
- The Solve then waits, saying what each node waits on, in the words the
  plan's ledger keeps for every tab.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_routes_proposals as routes_proposals
from utk_curio.backend.tests.test_agents import test_verified_rounds as verified_rounds
from utk_curio.backend.tests.test_agents._solve_session import _bound_session_by_passes
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import CA, DL, _Harness, _sse_events

#: The cases both sides run.
CASES_FILE = (
    Path(__file__).resolve().parents[3]
    / "frontend" / "urban-workflows" / "src" / "services" / "agents" / "upstreamWait.cases.json"
)

VEGA = "curio.builtin/vis-vega"
#: The chart's template, as ``curio.builtin@1`` declares it.
VEGA_TEMPLATE = {
    "id": "vis-vega", "label": "Vega-Lite", "category": "vis_grammar", "engine": "python", "editor": "grammar",
    "hasCode": False, "hasGrammar": True, "grammarId": "vega-lite", "behavior": "vega",
    "description": "A Vega-Lite chart of its inputs.",
    "inputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME", "JSON"], "cardinality": "[1,n]"}],
    "outputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME"], "cardinality": "1"}],
}

#: Plan P of the dev check, "Unicorn stables": a loader, a count of what it
#: loads, and a chart of the count.
UNICORN_STABLES = {
    "goal": "count Chicago's unicorn stables by operator",
    "nodes": [
        {"ref": "stables", "nodeType": DL, "title": "Chicago unicorn stables",
         "intent": "load the unicorn stables of Chicago"},
        {"ref": "count", "nodeType": CA, "title": "Stables per operator",
         "intent": "count the stables of each operator"},
        {"ref": "chart", "nodeType": VEGA, "title": "Stables by operator",
         "intent": "a bar chart of the stables of each operator"},
    ],
    "edges": [{"from": "stables", "to": "count"}, {"from": "count", "to": "chart"}],
}
#: A Dataset Finder's answer when it searched and found nothing.
NOTHING_FOUND = json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": []}}})
#: What the count's Node Builder answered on dev, each time it was asked:
#: one line, and no code.
NO_CODE_UPSTREAM = "The upstream loading node holds no code, so there are no stables to count yet."
#: What the count and the chart wait on, in the words the dock's rows give
#: their tooltips (``upstreamWaitHint``), as reasons.
COUNT_WAITS = "upstream node Chicago unicorn stables waits for its source"
CHART_WAITS = "upstream node Stables per operator has no code yet: solve or fill it first"


def _cases():
    if not CASES_FILE.is_file():
        return [pytest.param(None, id="cases-file-missing")]
    return [pytest.param(case, id=case["name"]) for case in json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]]


# ── 1. One rule on both sides ────────────────────────────────────────────────


@pytest.mark.parametrize("case", _cases())
def test_the_server_reads_each_case_as_the_dock_does(case):
    """The case's wait, and the tooltip's words as the reason a node waits
    with: the server's twin of ``upstreamWaitOf`` and ``upstreamWaitHint``."""
    assert case is not None, f"{CASES_FILE} is missing"
    from utk_curio.backend.app.agents.domain import upstream_wait

    waiting = {*case["waitingForSource"], *case.get("alsoWaiting", [])}
    wait = upstream_wait.upstream_wait_of(case["nodeId"], case["nodes"], case["edges"], waiting)
    assert wait == case["wait"]
    if wait is not None:
        hint = case["hint"]
        assert upstream_wait.wait_reason(wait) == hint[:1].lower() + hint[1:]


def test_each_node_is_read_by_its_name_its_kind_and_its_code():
    """The dataflow as the rule reads it, the twin of the dock's
    ``canvasReading``: each node by the name its header shows, whether its
    kind runs code (the roster's executable kinds), and whether it holds any,
    blanks aside."""
    from utk_curio.backend.app.agents.domain import upstream_wait

    spec = {"dataflow": {"nodes": [
        {"id": "load", "type": f"{DL}@1", "title": "Chicago unicorn stables", "content": ""},
        {"id": "count", "type": CA, "content": "  \n\t"},
        {"id": "filled", "type": CA, "title": "Filled by hand", "content": "return input_0"},
        {"id": "chart", "type": f"{VEGA}@1", "title": "Stables by operator", "content": "{}"},
        {"id": "pool", "type": "curio.builtin/data-pool", "content": ""},
        {"type": CA, "title": "No id"},
    ], "edges": []}}
    templates = {
        DL: {"executable": True, "engine": "python"},
        CA: {"executable": True, "engine": "python"},
        VEGA: {"executable": False, "engine": "python"},
        "curio.builtin/data-pool": {"executable": False, "engine": "python"},
    }
    labels = {DL: "Data Loading", CA: "Python Computation", VEGA: "Vega-Lite", "curio.builtin/data-pool": "Data Pool"}
    assert upstream_wait.canvas_of(spec, templates=templates, labels=labels) == [
        {"id": "load", "name": "Chicago unicorn stables", "runsCode": True, "hasCode": False},
        {"id": "count", "name": "Python Computation", "runsCode": True, "hasCode": False},
        {"id": "filled", "name": "Filled by hand", "runsCode": True, "hasCode": True},
        {"id": "chart", "name": "Stables by operator", "runsCode": False, "hasCode": True},
        {"id": "pool", "name": "Data Pool", "runsCode": False, "hasCode": False},
    ]


# ── 2. The dev check's shape ─────────────────────────────────────────────────


def _with_a_chart(h) -> None:
    """The harness's templates, and the Vega-Lite chart's."""
    routes_proposals.TestNodeCreate()._write_builtin_package(h.ukey, templates=[*verified_rounds.TEMPLATES, VEGA_TEMPLATE])


def _asked_by_node(h, monkeypatch, answers: dict) -> dict:
    """How many times the builder of each node of *answers* is asked, by node
    id, from now on, each answered with the node's reply: a call whose framed
    task carries the node's id as its own (an upstream row carries it under
    ``id``). Every other call goes to the harness."""
    run = providers.run_chat_turn
    asked: dict = {}

    def _run(config, messages, **kwargs):
        frame = (messages[-1].get("content") if messages else "") or ""
        for node_id, reply in answers.items():
            if "[delegated task" in frame and f'"nodeId": "{node_id}"' in frame:
                asked[node_id] = asked.get(node_id, 0) + 1
                h.model_calls.append(frame)
                return reply
        return run(config, messages, **kwargs)

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)
    return asked


#: The chart's spec its builder writes when it is asked: bars of the count.
CHART = json.dumps({
    "mark": "bar",
    "encoding": {"x": {"field": "operator", "type": "nominal"}, "y": {"field": "stables", "type": "quantitative"}},
})


class TestTheDevChecksShape:
    """Plan P of the dev check: its loader waits for another search, its
    count's Node Builder answers that the loader holds no code, and its chart
    reads the count. The session makes four turns, as a test bounds it: on
    main each one was a pass that asked the count's builder again."""

    def _solved(self, client, user_and_token, monkeypatch) -> dict:
        """The Solve's run: the harness (``h``), the plan's nodes by ref
        (``ids``), how many times each of the count's and the chart's builders
        was asked (``asked``), and the stream's events (``events``)."""
        user, token = user_and_token
        _bound_session_by_passes(monkeypatch, 4)
        h = _Harness(client, user, token, monkeypatch, plan=UNICORN_STABLES, prepare=_with_a_chart,
                     discover_replies=[NOTHING_FOUND])
        ids = h.ref_ids()
        asked = _asked_by_node(h, monkeypatch, {ids["count"]: NO_CODE_UPSTREAM, ids["chart"]: CHART})
        r = client.post(f"/api/agents/projects/{h.pid}/attachments/{h.att}/solve/stream", json={},
                        headers=_auth(token))
        assert r.status_code == 200, r.get_data(as_text=True)
        return {"h": h, "ids": ids, "asked": asked, "events": _sse_events(r)}

    def test_the_counts_builder_is_asked_at_most_once_and_the_chart_is_not_written(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        run = self._solved(client, user_and_token, monkeypatch)
        h, ids, asked = run["h"], run["ids"], run["asked"]
        assert asked.get(ids["count"], 0) <= 1, (asked, [event[0] for event in run["events"]])
        assert asked.get(ids["chart"], 0) == 0, asked
        assert h.node_content(ids["count"]) == "" and h.node_content(ids["chart"]) == ""
        assert h.exec_payloads == []

    def test_the_solve_waits_saying_what_each_node_waits_on(self, client, user_and_token, tmp_curio, monkeypatch):
        """One pass, then the session waits, as it waits on a pick: the loader
        for the user's ask for another search, the count after the loader, the
        chart after the count. The done payload and the plan's ledger, which
        every tab reads, say the same."""
        run = self._solved(client, user_and_token, monkeypatch)
        h, ids, events = run["h"], run["ids"], run["events"]
        names = [event[0] for event in events]
        assert names.count("solve_pass") == 1 and names.count("solve_waiting") == 3, names
        waiting = {w["nodeId"]: w for w in [p for name, p in events if name == "solve_waiting"][-1]["waiting"]}
        assert (waiting[ids["stables"]]["kind"], waiting[ids["stables"]].get("sourceWait")) == (
            "dataset-selection", "search"), waiting
        assert (waiting[ids["count"]]["kind"], waiting[ids["count"]]["reason"]) == ("upstream", COUNT_WAITS), waiting
        assert (waiting[ids["chart"]]["kind"], waiting[ids["chart"]]["reason"]) == ("upstream", CHART_WAITS), waiting
        done = events[-1][1]
        assert (done["passes"], done["endedBy"]) == (1, "budget"), done
        results = done["results"]
        assert (results[ids["count"]]["status"], results[ids["count"]]["reason"]) == ("pending", COUNT_WAITS)
        assert (results[ids["chart"]]["status"], results[ids["chart"]]["reason"]) == ("pending", CHART_WAITS)
        session = h.cards()[h.att]["builderSession"]
        assert session["nodeRuns"] == {ids["stables"]: "pending", ids["count"]: "pending", ids["chart"]: "pending"}
        reasons = session.get("nodeReasons") or {}
        assert (reasons.get(ids["count"]), reasons.get(ids["chart"])) == (COUNT_WAITS, CHART_WAITS), reasons

    def test_no_node_it_holds_back_is_said_to_start(self, client, user_and_token, tmp_curio, monkeypatch):
        """The count and the chart are not worked on: the stream says each is
        pending, and never that it started, so no row of theirs reads
        Building."""
        run = self._solved(client, user_and_token, monkeypatch)
        ids, events = run["ids"], run["events"]
        started = [p["nodeId"] for name, p in events if name == "node_started"]
        assert ids["count"] not in started and ids["chart"] not in started, started
        held = {p["nodeId"]: p for name, p in events if name == "node_result" and p["nodeId"] in (ids["count"], ids["chart"])}
        assert (held[ids["count"]]["status"], held[ids["count"]]["reason"]) == ("pending", COUNT_WAITS), held
        assert (held[ids["chart"]]["status"], held[ids["chart"]]["reason"]) == ("pending", CHART_WAITS), held


# ── 3. What a held node waits on, and an answer in one line ─────────────────


def _a_person_types(user_key: str, project_id: str, node_id: str, code: str) -> None:
    """A person's edit of the node *node_id*'s code, through the dataflow's one
    writer, as a tab's typing reaches it."""
    with projects_storage.spec_write_lock(user_key, project_id):
        live = dataflow_docs.live(user_key, project_id)
        next(n for n in live["dataflow"]["nodes"] if n["id"] == node_id)["content"] = code
        dataflow_docs.write(user_key, project_id, live, dataflow_docs.person(user_key, "edit"))


#: The count's builder's answer in one line, on a loader that holds code: it
#: says why the count cannot be done as it stands.
NO_OPERATOR = "These rows hold no operator column, so the stables cannot be counted by operator."


class TestAnAnswerInOneLine:
    def test_its_builder_is_asked_again_only_once_what_it_reads_changed(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The loader is built; the count's builder answers in one line. The
        session waits instead of asking it again, until a person changes the
        loader's code while it waits: then it asks once more. On main every
        turn asked it, four in all."""
        from utk_curio.backend.app.agents.application.solve import session as solve_session

        user, token = user_and_token
        _bound_session_by_passes(monkeypatch, 4)
        helper = verified_rounds.TestVerifiedSolve()
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[helper.LOADER], ca_replies=[NO_OPERATOR])
        wait = solve_session._wait_for_stop
        changed: list = []

        def _while_it_waits(stop, seconds):
            if not changed:
                changed.append(len(ctx["ca_calls"]))
                loader = helper._node_content(ctx, ctx["load"])
                _a_person_types(ctx["ukey"], ctx["pid"], ctx["load"], loader + "\n# the operator column is in the next file")
            return wait(stop, seconds)

        monkeypatch.setattr(solve_session, "_wait_for_stop", _while_it_waits)
        body = helper._solve(client, token, ctx)
        assert changed == [1], (changed, len(ctx["ca_calls"]), body.get("passes"))
        assert len(ctx["ca_calls"]) == 2 and body["passes"] == 2, (len(ctx["ca_calls"]), body.get("passes"))
        count = body["results"][ctx["stats"]]
        assert (count["status"], count["stoppedBy"]) == ("failed", "answer"), count
        assert NO_OPERATOR in count["error"], count["error"]


class TestAHeldNodeGoesOnWhenItsUpstreamIsBuilt:
    def test_the_pass_that_builds_its_upstream_builds_it_too(self, client, user_and_token, tmp_curio, monkeypatch):
        """The loader's rounds fail in the first pass, so the count waits after
        it; the second pass builds the loader, and the count in the same pass:
        its wave comes after the loader's, which reads the upstream rule again.
        A guard: main builds both in the second pass too, asking the count's
        builder in each."""
        user, token = user_and_token
        helper = verified_rounds.TestVerifiedSolve()
        broken = [helper.LOADER.replace("return df", f"return df.broken_{n}()") for n in range(3)]
        ctx = helper._setup(client, user, token, monkeypatch, dl_replies=[*broken, helper.LOADER],
                            exec_outcomes={"broken_": "AttributeError: 'DataFrame' object has no attribute 'broken'"})
        body = helper._solve(client, token, ctx)
        load, count = body["results"][ctx["load"]], body["results"][ctx["stats"]]
        assert (load["status"], count["status"], body["passes"]) == ("solved", "solved", 2), (load, count, body["passes"])
        assert "describe" in helper._node_content(ctx, ctx["stats"])
        assert body["builderSession"]["phase"] == "ready"
