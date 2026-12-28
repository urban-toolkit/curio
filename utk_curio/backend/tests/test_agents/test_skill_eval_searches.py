"""The skill evaluations' recorded web searches: a test case's web.search answers from a file beside its evals.json.

The search engines stop answering the evaluations' machine some way into a
run, so what a skill whose agents search the web was measured on hung on when
its runs came. A test case may name a file of recorded results
(``search_results``): its runs' web.search then answers from it, in the form
a provider's results take, with those that hold a word of the query, the most
of its words first, and asks no search. web.fetch stays live, and so does
every other run's search: the test cases that ask it run before every other
run. The records are part of the set's version, and a run's record names the
test cases they answered. A test case's run keeps the results its searches
gave, which later records can be made from.

A worker's runs are its own (``Worker.run``, its seams installed as a
worker's are), on the scripted provider, and nothing here opens a socket: the
suite's guard fails a test that would (``tests/netguard.py``).
"""

from __future__ import annotations

import argparse
import dataclasses
import json

import pytest

from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application.turns import delegates
from utk_curio.backend.app.agents.domain import agent_text, skills
from utk_curio.backend.app.agents.evaluation import benchmark, skill_evals
from utk_curio.backend.app.agents.infrastructure import egress, testing_provider
from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import scripted  # noqa: F401 - a fixture
from utk_curio.backend.tests.test_agents.test_skill_eval_search import (  # noqa: F401 - endpoint is a fixture
    SEARCH_KEY,
    SEARCH_URL,
    _NoWorkers,
    _recorded,
    endpoint,
    runner,
)

RESEARCHER = "agent.curio.researcher@1"
OAKS = {"title": "Oaks of the city", "url": "https://trees.example.org/oaks", "content": "Every oak, by street."}
ELMS = {"title": "Elms", "url": "https://trees.example.org/elms", "content": "Every elm by street, open data."}
PLANS = {"title": "Planting plans", "url": "https://plans.example.org/", "content": ""}
RECORD = {"recorded": "2026-12-27, one search", "results": [OAKS, ELMS, PLANS]}


def _skill(tmp_path, record=None, named="evals/files/searches.json"):
    """A skill's folder whose one test case names the recorded results *named*, and holds *record* there."""
    folder = tmp_path / "street-trees"
    (folder / "evals" / "files").mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        "---\nname: street-trees\ndescription: Use this skill when counting street trees.\n---\n## Trees\n",
        encoding="utf-8")
    (folder / "evals" / "evals.json").write_text(json.dumps({
        "skill_name": "street-trees", "agent": RESEARCHER, "evals": [
            {"id": 1, "prompt": "Count the oaks.", "expected_output": "A count.", "assertions": ["It counts oaks."],
             "search_results": named},
            {"id": 2, "prompt": "Count the elms.", "expected_output": "A count.", "assertions": ["It counts elms."]},
        ]}), encoding="utf-8")
    if record is not None:
        text = record if isinstance(record, str) else json.dumps(record)
        (folder / "evals" / "files" / "searches.json").write_text(text, encoding="utf-8")
    return folder


# --- The file -------------------------------------------------------------------------


def test_a_test_case_names_its_recorded_results_which_are_part_of_the_sets_version(tmp_path):
    folder = _skill(tmp_path, RECORD)
    evals = skill_evals.read(folder)
    assert [case.searches for case in evals.cases] == [folder / "evals" / "files" / "searches.json", None]
    assert skill_evals.recorded_results(evals.cases[0].searches) == [OAKS, ELMS, PLANS]
    version = benchmark.version([evals])
    _skill(tmp_path, {**RECORD, "results": [OAKS]})
    assert benchmark.version([skill_evals.read(folder)]) != version
    _skill(tmp_path, RECORD)
    assert benchmark.version([skill_evals.read(folder)]) == version

    # A worker is handed the file with the run, with the skill and without it.
    tasks = skill_evals.plan([evals], runs=1)
    assert {(task.case, task.condition): task.searches for task in tasks} == {
        (1, skill_evals.WITH_SKILL): evals.cases[0].searches, (1, skill_evals.WITHOUT_SKILL): evals.cases[0].searches,
        (2, skill_evals.WITH_SKILL): None, (2, skill_evals.WITHOUT_SKILL): None}
    for task in tasks:
        sent = json.loads(json.dumps(task.as_dict()))
        assert ("searches" in sent) is (task.case == 1) and skill_evals.Task.from_dict(sent) == task
    assert skill_evals.recorded_cases(tasks) == {"street-trees": [1]}
    assert skill_evals.recorded_cases(task for task in tasks if task.case == 2) == {}


@pytest.mark.parametrize("record, said", [
    pytest.param(None, "cannot be read", id="no file"),
    pytest.param("{", "cannot be read", id="no JSON"),
    pytest.param({**RECORD, "results": []}, "must hold results, a list of rows, and recorded", id="no rows"),
    pytest.param({"results": [OAKS]}, "must hold results, a list of rows, and recorded", id="not said when"),
    pytest.param({**RECORD, "results": [OAKS, {**ELMS, "title": " "}]}, "results[2] must hold a title", id="no title"),
    pytest.param({**RECORD, "results": [{**OAKS, "engine": "one"}]}, "results[1] must hold a title", id="another key"),
    pytest.param({**RECORD, "results": [{**OAKS, "url": "trees.example.org"}]}, "results[1] must have the address",
                 id="no address"),
    pytest.param({**RECORD, "results": [OAKS, {**ELMS, "url": OAKS["url"]}]}, "results[2] must have the address",
                 id="a page twice"),
])
def test_recorded_results_that_break_the_format_are_refused_naming_what_is_wrong(tmp_path, record, said):
    with pytest.raises(skill_evals.EvalsError) as refused:
        skill_evals.read(_skill(tmp_path, record))
    assert "evals[1]: the recorded results searches.json" in str(refused.value) and said in str(refused.value)


@pytest.mark.parametrize("named", ["files/searches.json", "evals/../SKILL.md", "docs/examples/searches.json", 3])
def test_recorded_results_are_a_file_of_the_skills_own_evals(tmp_path, named):
    with pytest.raises(skill_evals.EvalsError, match="search_results must name a file of the skill's evals/"):
        skill_evals.read(_skill(tmp_path, RECORD, named))


def test_the_rows_that_hold_the_most_of_the_querys_words_come_first_and_one_that_holds_none_is_left_out():
    rows = [OAKS, ELMS, PLANS]
    assert skill_evals.ranked(rows, "Open data of ELMS by street") == [ELMS, OAKS]
    assert skill_evals.ranked(rows, "planting") == [PLANS]
    # Rows that hold as many keep their order.
    assert skill_evals.ranked(rows, "every street") == [OAKS, ELMS]
    assert skill_evals.ranked(rows, "example.org") == rows
    # A made-up id alone finds nothing, as on the web.
    assert skill_evals.ranked(rows, "zz9q-4kfx") == skill_evals.ranked(rows, "parking") == []


def test_the_shipped_test_cases_whose_searches_are_recorded_read():
    recorded = skill_evals.recorded_cases(skill_evals.plan(skill_evals.shipped_evals(), runs=1))
    assert recorded == {"fact-checking": [2], "research-notes": [2]}


def test_the_test_cases_whose_agent_searches_the_live_web_run_before_every_other_run(
        tmp_path, monkeypatch, endpoint):  # noqa: F811 - the fixture above
    """The runner hands them to its workers first, in their order, and then
    every other run in its own: a test case recorded results answer, one of
    an agent that holds no web.search, and every trigger query."""
    given: list = []

    class Workers(_NoWorkers):
        def run(self, tasks) -> None:
            given.extend(tasks)

    names = ["dashboards", "fact-checking", "research-notes"]
    monkeypatch.setattr(runner, "_Workers", Workers)
    runner.run(argparse.Namespace(skills=",".join(names), pilot=None, runs=1, jobs=1, only=None, out=tmp_path,
                                  resume=None, full_trigger_runs=False, hand=False, scope=None))
    first = [("dashboards", 2), ("fact-checking", 1), ("fact-checking", 3), ("research-notes", 1),
             ("research-notes", 3)]
    assert [(task.kind, task.skill, task.case, task.condition) for task in given[:10]] == [
        (skill_evals.TASK, *case, condition) for case in first for condition in skill_evals.CONDITIONS]
    evals = {skill.name: skill for skill in skill_evals.shipped_evals()}
    planned = skill_evals.plan([evals[name] for name in names], runs=1)
    assert given[10:] == [task for task in planned if (task.skill, task.case) not in first]
    assert {task.kind for task in given[10:]} == {skill_evals.TRIGGER, skill_evals.TASK}


# --- A worker's runs -----------------------------------------------------------------------


@pytest.fixture()
def fetched(monkeypatch) -> list[str]:
    """The pages asked for through the egress policy, each answered with a word."""
    asked: list[str] = []

    def fetch(url, **_kwargs):
        asked.append(url)
        return egress.EgressResult(url=url, final_url=url, status=200, content_type="text/html", body="A page.")

    monkeypatch.setattr(egress, "fetch", fetch)
    return asked


def _research(**more) -> skill_evals.Task:
    """The test case of research-notes whose searches are recorded, as the
    runner hands it to a worker, on an empty dataflow."""
    evals = skill_evals.read(skills.skills_dir() / "research-notes")
    (task,) = [task for task in skill_evals.plan([evals], runs=1, conditions=[skill_evals.WITH_SKILL])
               if task.case == 2]
    task = dataclasses.replace(task, context=skill_evals.Context(agent=RESEARCHER, dataflow=None), **more)
    return skill_evals.Task.from_dict(json.loads(json.dumps(task.as_dict())))


def test_a_run_whose_searches_are_recorded_asks_no_search_and_its_fetches_stay_live(
        client, user_and_token, scripted, tmp_path, monkeypatch, fetched):  # noqa: F811 - the fixture above
    """The Researcher searches three times, each in its own words, then opens
    a page. Each search is answered from the record, in web.search's own
    form, with the rows that hold a word of it, at most eight, and with none
    for a made-up id; the page alone is asked of the web."""
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    live = tools._execute_web_search
    task = _research()
    rows = skill_evals.recorded_results(task.searches)
    page = "https://opentrees.org/"
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(
        calls._call("web.search", {"q": "OpenTrees.org"}), calls._call("web.search", {"q": "Norfolk rights of way"}),
        calls._call("web.search", {"q": "zz9q-4kfx"}), calls._call("web.fetch", {"url": page}), "Found them.",
        calls._grade(task))
    record = worker.run(task)
    assert "error" not in record, record
    assert fetched == [page]
    assert tools._execute_web_search is live, "the worker left its search in place"

    kept = json.loads((worker.results / task.path / "outputs" / "searches.json").read_text(encoding="utf-8"))
    assert [(search["q"], search["status"]) for search in kept] == [
        ("OpenTrees.org", "ok"), ("Norfolk rights of way", "ok"), ("zz9q-4kfx", "ok")]
    assert kept.pop()["answer"] == {"results": []}
    for search, first, given in zip(kept, ("OpenTrees.org", "City Tree Inventory, Norfolk Data Portal"), (4, 8),
                                    strict=True):
        found = search["answer"]["results"]
        assert len(found) == given < len(rows) and found[0]["title"] == first, found
        for row in found:
            (source,) = [row_ for row_ in rows if row_["url"] == row["url"]]
            assert row == {"title": source["title"], "url": source["url"], "snippet": source["content"]}
    # What the model read is what the record kept.
    second = testing_provider.captured()[1][-1]["content"]
    assert json.dumps(kept[0]["answer"], ensure_ascii=False) in second, second


def test_a_search_with_no_query_is_refused_and_a_notes_delegate_reads_the_records_too(
        client, user_and_token, scripted, tmp_path, monkeypatch, fetched):  # noqa: F811 - the fixture above
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    with worker._searching(_research()):
        assert tools._execute_web_search({"q": " "})[0] == "refused"
        found = delegates._delegated_search_results("Which cities publish their street trees?")
    assert len(found["results"]) == 5 and all(row["url"].startswith("https://") for row in found["results"]), found
    assert fetched == []


@pytest.mark.parametrize("kind", [skill_evals.TASK, skill_evals.TRIGGER])
def test_a_run_with_no_recorded_results_asks_the_search_and_a_test_cases_run_keeps_what_it_answered(
        client, user_and_token, scripted, tmp_path, monkeypatch, kind):  # noqa: F811 - the fixture above
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    asked = []

    def search(params):
        asked.append(params)
        return tools.search_answer([OAKS])

    monkeypatch.setattr(tools, "_execute_web_search", search)
    task = _research(searches=None)
    if kind == skill_evals.TRIGGER:
        # A skill the Researcher's chat lists and is not handed, as a query's is.
        task = dataclasses.replace(task, kind=kind, skill="provenance", key="triggers/q01/run-1", case=None, query=1,
                                   should_trigger=True, assertions=())
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(calls._call("web.search", {"q": "oaks"}), "Found them.", calls._grade(task))
    record = worker.run(task)
    assert "error" not in record, record
    assert asked == [{"q": "oaks"}]
    kept = worker.results / task.path / "outputs" / "searches.json"
    if kind == skill_evals.TRIGGER:
        assert not kept.exists()
        return
    assert json.loads(kept.read_text(encoding="utf-8")) == [{"q": "oaks", "status": "ok", "answer": {"results": [
        {"title": OAKS["title"], "url": OAKS["url"], "snippet": OAKS["content"]}]}}]


def test_of_a_search_that_failed_a_run_keeps_the_status_alone(
        client, user_and_token, scripted, tmp_path, monkeypatch):  # noqa: F811 - the fixture above
    """What a failed request says can quote the search's URL, where a
    provider's key rides, and no file of the run holds it."""
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    said = agent_text.message(
        "tools.search-provider-failed", exc=f"500 for https://search.provider.test/v1?api_key={SEARCH_KEY}&q=oaks")
    monkeypatch.setattr(tools, "_execute_web_search", lambda params: ("error", said))
    task = _research(searches=None)
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(calls._call("web.search", {"q": "oaks"}), "It failed.", calls._grade(task))
    record = worker.run(task)
    assert "error" not in record, record
    kept = worker.results / task.path / "outputs" / "searches.json"
    assert json.loads(kept.read_text(encoding="utf-8")) == [{"q": "oaks", "status": "error"}]
    files = [path for path in worker.results.rglob("*") if path.is_file()]
    assert not [path for path in files if SEARCH_KEY in path.read_text(encoding="utf-8")], files


def test_a_runs_record_names_the_test_cases_recorded_results_answer(
        tmp_path, monkeypatch, endpoint):  # noqa: F811 - the fixture above
    """Beside the search its other runs ask, in ``run.json`` and in the summary."""
    monkeypatch.setenv("CURIO_SEARCH_URL", SEARCH_URL)
    record, summary, _files = _recorded(tmp_path, monkeypatch)
    assert record["recordedSearches"] == summary["recordedSearches"] == {"research-notes": [2]}
    assert record["search"] == "searxng:8080"
