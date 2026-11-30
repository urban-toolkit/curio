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
  and its builder is not asked. Each later pass reads the rule again, on the
  dataflow it starts from, and asks for a node the rule no longer holds; a
  node it still holds joins any pass that targets a node upstream of it, and
  its wave reads the rule again. So no node stays held once what it waits on
  is built, even with a join holding its starter or a pool between them.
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
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import CA, DL, URL, _Harness, _sse_events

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


def _asked_by_node(h, monkeypatch, answers: dict, order: list | None = None) -> dict:
    """How many times the builder of each node of *answers* is asked, by node
    id, from now on, each answered with the node's reply: a call whose framed
    task is the node's own, which alone carries the node's goal under
    ``intent``. A task of a node below it carries its goal under ``goal``, and
    its id under ``nodeId`` once it produced an output (``upstreamOutputs``).
    Each call's node id goes on *order*, when given, as it is made. Every
    other call goes to the harness."""
    run = providers.run_chat_turn
    goals = {node.get("id"): node.get("goal") for node in (h.spec().get("dataflow") or {}).get("nodes") or []}
    assert all(goals.get(node_id) for node_id in answers), goals
    marks = {node_id: '"intent": ' + json.dumps(goals[node_id], ensure_ascii=False) for node_id in answers}
    asked: dict = {}

    def _run(config, messages, **kwargs):
        frame = (messages[-1].get("content") if messages else "") or ""
        for node_id, reply in answers.items():
            if "[delegated task" in frame and marks[node_id] in frame:
                asked[node_id] = asked.get(node_id, 0) + 1
                if order is not None:
                    order.append(node_id)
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


# ── 4. No node stays held once what it waits on is built ────────────────────
#
# The review of #1668 (I1). A pass's waves rank a node by the targets it reads
# directly (``session._solve_waves``), so a node that reads its blocker through
# a node the Solve does not target (a join holding its starter, a pool already
# solved) shares its blocker's wave, or runs before it. That wave's read of
# the upstream rule held it, and the next pass took its signature from the
# dataflow with its blocker built, so no pass targeted it again: it stayed
# pending to the session's deadline, its plan still solving.


JOIN = "curio.builtin/spatial-join"
#: A join whose template's starter is a node's whole code, as
#: ``curio.builtin@1`` declares Spatial Join: it lands with its plan holding
#: its starter, so no Solve targets it, and it runs code.
JOIN_TEMPLATE = {
    "id": "spatial-join", "label": "Spatial Join", "category": "data", "engine": "python", "editor": "code",
    "hasCode": True, "description": "Pairs the rows of its inputs whose shapes meet.",
    "inputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME", "JSON"], "cardinality": "[1,n]"}],
    "outputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME"], "cardinality": "1"}],
    "source": "sources/spatial-join.py", "starterIsContent": True,
}
#: The join's source file in the account's copy of the package. A node of it
#: lands holding its template's starter, whichever copy the project reads.
JOIN_STARTER ="import geopandas as gpd\n\nreturn gpd.sjoin(input_0[0], input_0[-1], how='inner', predicate='intersects')\n"
POOL = "curio.builtin/data-pool"
#: A Data Pool, as ``curio.builtin@1`` declares it: a node Solve writes nothing
#: into, which passes its input on.
POOL_TEMPLATE = {
    "id": "data-pool", "label": "Data Pool", "category": "data", "engine": "python", "editor": "none",
    "hasCode": False, "description": "Store data for interactions.",
    "inputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME", "JSON"], "cardinality": "1"}],
    "outputPorts": [{"types": ["DATAFRAME", "GEODATAFRAME", "JSON"], "cardinality": "1"}],
}
#: A loader of the dataset :func:`_a_plan_of_tracts` seeds, which its intent
#: names by its title, so it has a source and is built in its first round.
TRACTS = {"ref": "tracts", "nodeType": DL, "title": "Heat tracts", "intent": "load the heat tracts"}
#: Code each Python node's builder writes when it is asked.
CODE = "df = input_0[0]\nreturn df.describe()"


def _with(*templates):
    """A ``prepare`` of the harness's project: its templates, the Vega-Lite
    chart's and *templates*, and the join's starter as its source file, as
    ``_starters_are_code`` (``test_plan_undo_asks_first.py``) writes one."""
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir

    def _prepare(h):
        sources = user_packages_dir(h.ukey) / "curio.builtin@1" / "sources"
        sources.mkdir(parents=True, exist_ok=True)
        (sources / "spatial-join.py").write_text(JOIN_STARTER, encoding="utf-8")
        routes_proposals.TestNodeCreate()._write_builtin_package(
            h.ukey, templates=[*verified_rounds.TEMPLATES, VEGA_TEMPLATE, *templates])

    return _prepare


def _a_plan_of_tracts(client, user_and_token, monkeypatch, plan):
    """The harness with *plan* landed, whose loader :data:`TRACTS` reads a
    dataset of the Data Catalog its intent names, Heat Tracts."""
    from utk_curio.backend.tests.test_agents import test_routes_turns as routes_turns

    user, token = user_and_token
    dataset_id = routes_turns.TestDatasetFinderTools()._seed_dataset(user, filename="heat_tracts.csv")
    loader = verified_rounds.TestVerifiedSolve.LOADER.replace("{DATASET}", dataset_id)
    return _Harness(client, user, token, monkeypatch, plan=plan, prepare=_with(JOIN_TEMPLATE, POOL_TEMPLATE),
                    dl_replies=[loader])


def _code_of(ref: str) -> str:
    """The code the builder of the Python node *ref* writes when it is asked,
    which names the node."""
    return f"# {ref}\n{CODE}"


#: A loader of the heat tracts, a join of them holding its starter, and two
#: charts and a count of the join: example 25's shape, and 10's and 15's.
A_JOIN_BETWEEN = {
    "goal": "chart the heat of the tracts in each area",
    "nodes": [
        TRACTS,
        {"ref": "join", "nodeType": JOIN, "title": "Tracts in each area", "intent": "join the tracts to their areas"},
        {"ref": "bars", "nodeType": VEGA, "title": "Heat by area", "intent": "a bar chart of the heat of each area"},
        {"ref": "dots", "nodeType": VEGA, "title": "Heat and size", "intent": "a scatter of the heat of each area"},
        {"ref": "count", "nodeType": CA, "title": "Tracts per area", "intent": "count the tracts in each area"},
    ],
    "edges": [{"from": "tracts", "to": "join"}, {"from": "join", "to": "bars"}, {"from": "join", "to": "dots"},
              {"from": "join", "to": "count"}],
}

#: A loader whose source waits for the user's pick, a count of what it loads,
#: a pool of the count and two charts of the pool: the plan of this PR's own
#: dev check, after the pick.
A_POOL_BETWEEN = {
    "goal": "count the community areas on each side of the city",
    "nodes": [
        {"ref": "load", "nodeType": DL, "title": "Load boundaries", "intent": "load the community area boundaries"},
        {"ref": "count", "nodeType": CA, "title": "Areas per side", "intent": "count the areas on each side"},
        {"ref": "pool", "nodeType": POOL, "title": "Counts", "intent": "keep the counts for the charts"},
        {"ref": "bars", "nodeType": VEGA, "title": "Areas by side", "intent": "a bar chart of the areas of each side"},
        {"ref": "dots", "nodeType": VEGA, "title": "Areas and sides", "intent": "a scatter of the areas of each side"},
    ],
    "edges": [{"from": "load", "to": "count"}, {"from": "count", "to": "pool"},
              {"from": "pool", "to": "bars"}, {"from": "pool", "to": "dots"}],
}

#: Example 32's depths: the occupancy reads the loader itself, which ranks it
#: in the second wave, and through a join holding its starter the points,
#: which the third wave builds.
DEEPER_THROUGH_A_JOIN = {
    "goal": "count the tracts in each zone by minute",
    "nodes": [
        TRACTS,
        {"ref": "clean", "nodeType": CA, "title": "Tracts of the day", "intent": "keep the tracts of the day"},
        {"ref": "points", "nodeType": CA, "title": "Tracts as points", "intent": "turn the tracts into points"},
        {"ref": "join", "nodeType": JOIN, "title": "Points in each zone", "intent": "join the points to the zones"},
        {"ref": "minutes", "nodeType": CA, "title": "Occupancy by minute", "intent": "count the points by minute"},
    ],
    "edges": [{"from": "tracts", "to": "clean"}, {"from": "clean", "to": "points"},
              {"from": "points", "to": "join"}, {"from": "tracts", "to": "minutes"},
              {"from": "join", "to": "minutes"}],
}


class TestNoNodeStaysHeldOnceItsUpstreamIsBuilt:
    """Each pass reads the upstream rule again, on the dataflow the pass
    starts from, and asks for a node the rule held whose upstream is built
    now: in the same Solve, its builder asked once, and the Solve ends by
    itself. The session makes three turns, as a test bounds it: two passes
    and the turn that finds nothing left."""

    def test_the_charts_behind_a_join_holding_its_starter_are_built(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        _bound_session_by_passes(monkeypatch, 3)
        h = _a_plan_of_tracts(client, user_and_token, monkeypatch, A_JOIN_BETWEEN)
        ids = h.ref_ids()
        # The premise: the join landed holding its template's starter, so no
        # Solve targets it.
        assert h.node_content(ids["join"]).strip(), "the join landed with no starter"
        assert ids["join"] not in h.cards()[h.att]["builderSession"]["nodeRuns"]
        asked = _asked_by_node(h, monkeypatch, {ids["bars"]: CHART, ids["dots"]: CHART, ids["count"]: _code_of("count")})
        body = h.solve()
        assert body["results"][ids["tracts"]]["status"] == "solved", body["results"][ids["tracts"]]
        for ref in ("bars", "dots", "count"):
            assert asked.get(ids[ref], 0) == 1, (ref, asked, body.get("passes"), body["results"].get(ids[ref]))
            assert body["results"][ids[ref]]["status"] == "solved", body["results"][ids[ref]]
        for ref in ("bars", "dots"):
            assert json.loads(h.node_content(ids[ref]))["encoding"] == json.loads(CHART)["encoding"]
        assert "# count" in h.node_content(ids["count"])
        assert body["endedBy"] == "complete", (body.get("endedBy"), body.get("passes"))
        assert body["builderSession"]["phase"] == "ready"

    def test_the_charts_behind_a_pool_are_built_once_the_pick_builds_the_loader(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """The first Solve finds the loader waiting for the user's pick: the
        count and the charts wait, the pool is written as wired. After the
        pick, the next Solve's waves rank the charts beside the loader, the
        pool being solved."""
        user, token = user_and_token
        _bound_session_by_passes(monkeypatch, 3)
        h = _Harness(client, user, token, monkeypatch, plan=A_POOL_BETWEEN, prepare=_with(POOL_TEMPLATE),
                     dl_replies=[f'import pandas as pd\nreturn pd.read_json("{URL}")'])
        ids = h.ref_ids()
        asked = _asked_by_node(h, monkeypatch, {ids["count"]: _code_of("count"), ids["bars"]: CHART, ids["dots"]: CHART})
        first = h.solve()
        assert first["results"][ids["load"]]["status"] == "pending", first["results"][ids["load"]]
        assert first["results"][ids["pool"]]["status"] == "solved", first["results"][ids["pool"]]
        assert asked == {}, asked  # nothing asked while the loader waits for the pick
        h.record_selection(URL)
        body = h.solve()
        assert body["results"][ids["load"]]["status"] == "solved", body["results"][ids["load"]]
        assert asked.get(ids["count"], 0) == 1, asked
        for ref in ("bars", "dots"):
            assert asked.get(ids[ref], 0) == 1, (ref, asked, body.get("passes"), body["results"].get(ids[ref]))
            assert body["results"][ids[ref]]["status"] == "solved", body["results"][ids[ref]]
            assert json.loads(h.node_content(ids[ref]))["encoding"] == json.loads(CHART)["encoding"]
        assert body["endedBy"] == "complete", (body.get("endedBy"), body.get("passes"))

    def test_a_node_whose_wave_comes_before_what_it_reads_through_a_join_is_built_after_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        _bound_session_by_passes(monkeypatch, 3)
        h = _a_plan_of_tracts(client, user_and_token, monkeypatch, DEEPER_THROUGH_A_JOIN)
        ids = h.ref_ids()
        order: list = []
        asked = _asked_by_node(h, monkeypatch, {ids[ref]: _code_of(ref) for ref in ("clean", "points", "minutes")},
                               order=order)
        body = h.solve()
        assert body["results"][ids["tracts"]]["status"] == "solved", body["results"][ids["tracts"]]
        minutes = body["results"][ids["minutes"]]
        assert asked.get(ids["minutes"], 0) == 1, (asked, body.get("passes"), minutes)
        assert order.index(ids["points"]) < order.index(ids["minutes"]), order
        assert minutes["status"] == "solved", minutes
        assert "# minutes" in h.node_content(ids["minutes"])
        assert body["endedBy"] == "complete", (body.get("endedBy"), body.get("passes"))


# ── 5. No node stays held once its upstream's source waits no more ──────────


class TestAHeldNodeGoesOnOnceItsUpstreamsSourceWaitsNoMore:
    """The review of #1668 (N1). The loader of plan P waits for another
    search, its Finder having found nothing, and the person filled it: what
    the person gave it keeps that wait, and no Solve targets it then. The
    count waits after it. A held node's signature reads its own code, the
    code upstream of it and its own source, not its upstream's source, so a
    dataset the person adds, which ends the loader's wait (``search_ended``),
    changed nothing it read: on c9312b1ab4 the count stayed held. Each pass
    reads the rule again now, with the source waits as they are then."""

    def test_a_dataset_added_while_the_solve_waits_lets_the_count_go(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        from utk_curio.backend.app.agents.application.solve import session as solve_session
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
            _a_dataset,
            _in_the_dataflow,
            _reads,
            _the_loader_holds,
        )

        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, plan=UNICORN_STABLES, prepare=_with_a_chart,
                     discover_replies=[NOTHING_FOUND])
        ids = h.ref_ids()
        asked = _asked_by_node(h, monkeypatch, {ids["count"]: _code_of("count"), ids["chart"]: CHART})
        first = h.solve()
        assert first["results"][ids["count"]].get("reason") == COUNT_WAITS, first["results"][ids["count"]]
        dataset_id = _a_dataset(user, "Ward offices")
        _the_loader_holds(h, content=_reads(dataset_id))
        # The premise: what the person gave the loader keeps its wait.
        assert h.cards()[h.att].get("waitsForSearch") == [ids["stables"]]
        _bound_session_by_passes(monkeypatch, 4)
        wait = solve_session._wait_for_stop
        added: list = []

        def _while_it_waits(stop, seconds):
            if not added:
                added.append(dict(asked))
                _in_the_dataflow(h, dataset_id)
            return wait(stop, seconds)

        monkeypatch.setattr(solve_session, "_wait_for_stop", _while_it_waits)
        body = h.solve()
        assert added == [{}], added  # added while the Solve waited, no builder asked yet
        assert body["results"][ids["stables"]]["status"] == "skipped", body["results"][ids["stables"]]
        for ref in ("count", "chart"):
            assert asked.get(ids[ref], 0) == 1, (ref, asked, body.get("passes"), body["results"].get(ids[ref]))
            assert body["results"][ids[ref]]["status"] == "solved", body["results"][ids[ref]]
        assert body["endedBy"] == "complete", (body.get("endedBy"), body.get("passes"))

    def test_a_dataset_added_while_the_solve_waits_builds_the_loader_that_waited_on_its_search(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Step 5.17, from the fix round of #1668's review: the loader of plan
        P is a target of the Solve, and waits for another search, its Finder
        having found nothing. A dataset the person adds while the Solve waits
        ends that wait (``search_ended``), so the next pass asks the loader's
        builder, which loads it, then the count's and the chart's. On main the
        loader's signature read nothing of its search, and its last result
        still said it waited for the person, so neither it nor what reads it
        was asked again: the Solve waited to its end."""
        from utk_curio.backend.app.agents.application.solve import session as solve_session
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
            _a_dataset,
            _in_the_dataflow,
            _reads,
        )

        user, token = user_and_token
        dataset_id = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, plan=UNICORN_STABLES, prepare=_with_a_chart,
                     discover_replies=[NOTHING_FOUND], dl_replies=[_reads(dataset_id)])
        ids = h.ref_ids()
        asked = _asked_by_node(h, monkeypatch, {ids["count"]: _code_of("count"), ids["chart"]: CHART})
        _bound_session_by_passes(monkeypatch, 4)
        wait = solve_session._wait_for_stop
        added: list = []

        def _while_it_waits(stop, seconds):
            if not added:
                added.append((len(h.dl_calls), dict(asked)))
                _in_the_dataflow(h, dataset_id)
            return wait(stop, seconds)

        monkeypatch.setattr(solve_session, "_wait_for_stop", _while_it_waits)
        body = h.solve()
        # The premise: the loader waited for another search, and nothing was
        # asked of any builder before the add.
        assert added == [(0, {})], added
        loader = body["results"][ids["stables"]]
        assert loader["status"] == "solved", (loader, body.get("passes"), body.get("endedBy"))
        assert dataset_id in h.node_content(ids["stables"])
        for ref in ("count", "chart"):
            assert asked.get(ids[ref], 0) == 1, (ref, asked, body.get("passes"), body["results"].get(ids[ref]))
            assert body["results"][ids[ref]]["status"] == "solved", body["results"][ids[ref]]
        assert body["endedBy"] == "complete", (body.get("endedBy"), body.get("passes"))


# ── 6. A node that answered in one line, then was held ───────────────────────


def _its_search_waits(h, node_id: str) -> None:
    """The Dataset Finder of the loader *node_id* found no usable source: the
    loader waits for another search, as its Finder's record says, by what the
    dataflow lists now."""
    from utk_curio.backend.app.agents.application import dataset_resolution as dr

    with projects_storage.spec_write_lock(h.ukey, h.pid):
        spec = dataflow_docs.live(h.ukey, h.pid)
        finder = dr.finder_attachment(spec, node_id, user_key=h.ukey)
        assert finder is not None, f"node {node_id} has no Dataset Finder"
        recorded = dr.mark_found_nothing(spec, finder["attachmentId"], detail=dr.found_nothing_said("Dataset Finder"),
                                         listed=dr.held_datasets(spec))
        assert recorded is not None, finder
        dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.by_curio(h.ukey, "dataset"))


class TestANodeThatAnsweredThenWasHeld:
    def test_its_builder_is_asked_again_once_the_rule_lets_it_go(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """Step 5.17, from the fix round of #1668's review. A first Solve
        leaves plan P's loader waiting for another search; the person fills
        it and adds the dataset it reads, which ends that wait. In the next
        Solve the count's builder answers in one line. While that Solve waits,
        the loader's search waits again and the person edits its code, so the
        next pass targets the count, and the upstream rule holds it. While the
        Solve waits again, the person adds another dataset, which ends the
        loader's wait: the rule lets the count go, with no code upstream
        changed since. Its builder is asked again. On main the held record
        kept the answer's ``stoppedBy``, copied from the record before it, so
        the count stayed out of every pass, as a node whose builder answered
        and whose inputs did not change."""
        from utk_curio.backend.app.agents.application.solve import session as solve_session
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
            _a_dataset,
            _in_the_dataflow,
            _reads,
            _the_loader_holds,
        )

        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, plan=UNICORN_STABLES, prepare=_with_a_chart,
                     discover_replies=[NOTHING_FOUND])
        ids = h.ref_ids()
        h.solve()
        # The premise: the first Solve left the loader waiting for another search.
        assert h.cards()[h.att].get("waitsForSearch") == [ids["stables"]], h.cards()[h.att]
        offices, counts = _a_dataset(user, "Ward offices"), _a_dataset(user, "Bilby counts")
        _the_loader_holds(h, content=_reads(offices))
        _in_the_dataflow(h, offices)
        asked = _asked_by_node(h, monkeypatch, {ids["count"]: NO_OPERATOR, ids["chart"]: CHART})
        _bound_session_by_passes(monkeypatch, 5)
        wait = solve_session._wait_for_stop
        waits: list = []

        def _while_it_waits(stop, seconds):
            waits.append(dict(asked))
            if len(waits) == 1:
                _its_search_waits(h, ids["stables"])
                _a_person_types(h.ukey, h.pid, ids["stables"], _reads(offices) + "\n# the stables, by hand")
            elif len(waits) == 2:
                _in_the_dataflow(h, counts)
            return wait(stop, seconds)

        monkeypatch.setattr(solve_session, "_wait_for_stop", _while_it_waits)
        body = h.solve()
        # The premises: the count answered in the first pass, and the second
        # pass held it after the loader, whose search waited then.
        assert waits[:2] == [{ids["count"]: 1}, {ids["count"]: 1}], waits
        assert asked.get(ids["count"], 0) == 2, (asked, waits, body.get("passes"), body["results"].get(ids["count"]))
        count = body["results"][ids["count"]]
        assert (count["status"], count["stoppedBy"]) == ("failed", "answer"), count


# ── 7. A Solve that nothing can move ends ────────────────────────────────────
#
# From #1668's review (N4): a node the upstream rule holds after a node that
# runs code and holds none, which no pass of the Solve builds, waited to the
# Solve's deadline, saying only what it waited on: two nodes with no code that
# read each other, each named as the other's, or a node after one the Solve
# does not target. Nothing a pass does can move them, and no person is asked.

#: A loader of the heat tracts, then two Python nodes, the second reading the first.
A_CHAIN = {
    "goal": "list the tracts twice",
    "nodes": [
        TRACTS,
        {"ref": "first", "nodeType": CA, "title": "Tracts listed once", "intent": "list the tracts"},
        {"ref": "second", "nodeType": CA, "title": "Tracts listed twice", "intent": "list the tracts again"},
    ],
    "edges": [{"from": "tracts", "to": "first"}, {"from": "first", "to": "second"}],
}


def _a_person_links(h, source: str, target: str, handle: str = "in_1") -> None:
    """A person's connection from the node *source* into *target*, through
    the dataflow's one writer, as a tab's drag reaches it."""
    with projects_storage.spec_write_lock(h.ukey, h.pid):
        live = dataflow_docs.live(h.ukey, h.pid)
        live["dataflow"]["edges"].append({
            "id": f"reactflow__edge-{source}out-{target}{handle}",
            "source": source, "sourceHandle": "out", "target": target, "targetHandle": handle,
        })
        dataflow_docs.write(h.ukey, h.pid, live, dataflow_docs.person(h.ukey, "edit"))


def _a_person_adds(h, node_id: str, *, like: str, title: str) -> None:
    """A person's node *node_id*, of the kind of the node *like*, titled
    *title*, holding no code, which no plan made."""
    with projects_storage.spec_write_lock(h.ukey, h.pid):
        live = dataflow_docs.live(h.ukey, h.pid)
        kind = next(n["type"] for n in live["dataflow"]["nodes"] if n["id"] == like)
        live["dataflow"]["nodes"].append({"id": node_id, "type": kind, "title": title, "content": "", "goal": ""})
        dataflow_docs.write(h.ukey, h.pid, live, dataflow_docs.person(h.ukey, "edit"))


class TestASolveThatNothingCanMoveEnds:
    """The Solve ends once every node left waits after a node with no code
    that it does not build, and its reason says so, in the done payload and
    on the plan's ledger, which every tab reads. A node that waits for a
    source, or whose builder answered, still keeps it waiting
    (:class:`TestTheDevChecksShape`, :class:`TestAnAnswerInOneLine`)."""

    def test_two_nodes_with_no_code_that_read_each_other_end_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        _bound_session_by_passes(monkeypatch, 4)
        h = _a_plan_of_tracts(client, user_and_token, monkeypatch, A_CHAIN)
        ids = h.ref_ids()
        _a_person_links(h, ids["second"], ids["first"])
        asked = _asked_by_node(h, monkeypatch, {ids["first"]: _code_of("first"), ids["second"]: _code_of("second")})
        body = h.solve()
        assert body["results"][ids["tracts"]]["status"] == "solved", body["results"][ids["tracts"]]
        assert asked == {}, asked
        assert (body["endedBy"], body["passes"]) == ("held", 1), (body.get("endedBy"), body.get("passes"))
        reason = body.get("reason") or ""
        assert reason.startswith("nothing left can move"), reason
        assert "Tracts listed once" in reason and "Tracts listed twice" in reason, reason
        assert h.cards()[h.att]["builderSession"].get("batchReason") == reason

    def test_a_node_after_a_node_no_solve_builds_ends_it(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        _bound_session_by_passes(monkeypatch, 4)
        h = _a_plan_of_tracts(client, user_and_token, monkeypatch, A_CHAIN)
        ids = h.ref_ids()
        _a_person_adds(h, "by-hand", like=ids["first"], title="Tracts kept by hand")
        _a_person_links(h, "by-hand", ids["first"])
        asked = _asked_by_node(h, monkeypatch, {ids["first"]: _code_of("first"), ids["second"]: _code_of("second")})
        body = h.solve()
        assert asked == {}, asked
        assert (body["endedBy"], body["passes"]) == ("held", 1), (body.get("endedBy"), body.get("passes"))
        reason = body.get("reason") or ""
        assert reason.startswith("nothing left can move"), reason
        assert "Tracts kept by hand" in reason, reason
        for ref in ("first", "second"):
            assert body["results"][ids[ref]]["status"] == "pending", body["results"][ids[ref]]

    def test_a_node_after_one_it_built_and_could_not_write_keeps_it_waiting(
        self, client, user_and_token, tmp_curio, monkeypatch,
    ):
        """A guard, which passes on main, of when a Solve ends: a person is in
        the plan's first Python node when the Solve's wave writes it, so the
        Solve leaves it as it was, blank, and the second waits after it. That
        is no node the Solve does not build: it waits, and once the person
        fills the first, it asks for the second. A Solve that ended there would
        say, wrongly, that no pass builds the first."""
        from utk_curio.backend.app.agents.application.solve import session as solve_session
        from utk_curio.backend.app.collaboration import agent_peers

        _bound_session_by_passes(monkeypatch, 4)
        h = _a_plan_of_tracts(client, user_and_token, monkeypatch, A_CHAIN)
        ids = h.ref_ids()
        asked = _asked_by_node(h, monkeypatch, {ids["first"]: _code_of("first"), ids["second"]: _code_of("second")})
        wait_for_people = agent_peers.wait_for_people
        in_it: list = [True]

        def _the_person_in_first(project_id, node_ids, *args, **kwargs):
            if in_it and ids["first"] in node_ids:
                return "Bob"
            return wait_for_people(project_id, node_ids, *args, **kwargs)

        monkeypatch.setattr(agent_peers, "wait_for_people", _the_person_in_first)
        wait = solve_session._wait_for_stop

        def _while_it_waits(stop, seconds):
            if in_it:
                in_it.clear()
                _a_person_types(h.ukey, h.pid, ids["first"], _code_of("first, by hand"))
            return wait(stop, seconds)

        monkeypatch.setattr(solve_session, "_wait_for_stop", _while_it_waits)
        body = h.solve()
        assert not in_it, "the Solve never waited after it left the first node blank"
        assert asked.get(ids["first"], 0) == 1, asked
        assert asked.get(ids["second"], 0) == 1, (asked, body.get("passes"), body.get("endedBy"))
        assert body["results"][ids["second"]]["status"] == "solved", body["results"][ids["second"]]
        assert body["endedBy"] == "complete", (body.get("endedBy"), body.get("passes"))
