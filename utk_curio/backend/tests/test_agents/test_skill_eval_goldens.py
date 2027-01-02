"""A golden answer that finds data, asks for a package or reads what Curio ships is what a run that makes its calls records.

A skill's ``evals/truth.json`` holds an answer to each of its test cases whose
grade is known (``agents/evaluation/grader_truth.py``). One that offers a
dataset, a download, a package or a card of candidates holds what Curio's
tools answered to its calls, and its case's checks read exactly that. So each
answer of :data:`READS` is made here again: the worker of ``agent_eval.py
skills`` runs its test case (``skill_eval_worker.Worker.run``) on the packages
and datasets Curio ships, the scripted model (``testing_provider``) makes the
golden answer's calls and writes its reply, and the portals answer from their
recorded copy (``skill_eval_portals.py``). What the worker writes of that run
must be the golden answer, but for the ids and digests each run makes anew,
and pass its case's checks. A tool that answers otherwise, or a check that no
longer reads what it answers, fails here, and not in an evaluation.
"""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import scripted  # noqa: F401 - the worker's fixture
from utk_curio.backend.tests.test_agents.test_skill_eval_portals import CHICAGO, portals  # noqa: F401 - a fixture too
from utk_curio.backend.tests.test_agents.test_visual_skill_evals import worker  # noqa: F401 - the runs' fixture

REPO_ROOT = Path(__file__).resolve().parents[4]
#: The golden answers made again, by skill and test case, each with what its
#: reads ask for, in order: a run's record shows no read's arguments.
READS = {
    ("catalogs", 4): ({"q": "neighborhoods"},),
    ("catalogs", 5): ({"q": "crimes"}, {"q": "crimes since 2001", "sourceId": CHICAGO}),
    ("catalogs", 6): ({"q": "aerial"}, {}, {"q": "aerial photo Nairobi"}),
    ("data-sources", 5): ({"q": "aerial"}, {}),
    ("data-sources", 6): ({"q": "Rio de Janeiro"},),
    ("package-contract", 4): ({"nodeId": "gini-by-side"},),
    ("package-contract", 5): ({"q": "raster"},),
    ("reuse-first", 4): ({"key": "25-spatial-join-operations"},),
    ("scenarios", 5): ({"q": "towers removed"},),
}
#: What each tool that asks for an install is given, by the name the install
#: that waits for the user's review holds it under.
INSTALLS = {"dataset.install": ("datasetId",), "discovery.acquire": ("sourceId", "resourceId", "format"),
            "package.install": ("dirName", "reason")}
#: What a model writes of a candidate; Curio adds the rest of its row.
WRITTEN = ("name", "sourceType", "provider", "coverage", "fit", "sourceId", "resourceId")
#: An id or a digest, which each run makes anew.
ANEW = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{32,64}")


def _card(candidates: list) -> str:
    """The block a reply's candidates card comes from."""
    lanes: dict = {}
    for row in candidates:
        lanes.setdefault(row["lane"], []).append({key: row[key] for key in WRITTEN if key in row})
    return "\n\n```curio.v1\n" + json.dumps({"datasetCandidates": {"lanes": lanes}}) + "\n```"


def _draft(offer: dict) -> str:
    """The build request that *offer*, a package draft, was built from, as the
    agent that writes a package replies with it."""
    files = {path: {"text": text} for path, text in offer["files"].items()}
    manifest = json.loads(files.pop("manifest.json")["text"])
    return "```json\n" + json.dumps({
        "mode": offer["mode"], "justification": offer["justification"], "manifest": manifest,
        "dependencies": manifest["dependencies"], "files": files}) + "\n```"


def _replies(golden, reads) -> list:
    """What the scripted model replies, in order: each call *golden* made, and
    the reply of the agent a task of it went to, then its own reply."""
    reads, offers = iter(reads), {offer["tool"]: offer for offer in golden.changes["awaiting_review"]}
    replies, card = [], golden.candidates
    for call in golden.calls:
        tool = call["tool"]
        if tool == "delegate":
            replies.append(calls._call(tool, {"capability": call["capability"], "inputs": call["inputs"]}))
            if "package.draft.apply" in offers:
                replies.append(_draft(offers["package.draft.apply"]))
            else:
                replies.append("One source holds it." + _card(card))
                card = []
        elif tool in INSTALLS:
            replies.append(calls._call(tool, {key: offers[tool][key] for key in INSTALLS[tool]}))
        else:
            replies.append(calls._call(tool, call["arguments"] if "arguments" in call else next(reads)))
    assert not list(reads), "the answer makes fewer reads than it is given"
    return [*replies, golden.reply + (_card(card) if card else "")]


def _outputs(folder: Path) -> dict:
    """What a run folder's outputs hold, each file by its name."""
    return {path.name: path.read_text(encoding="utf-8") if path.suffix == ".md" else
            json.loads(path.read_text(encoding="utf-8")) for path in sorted((folder / "outputs").iterdir())}


def _as_any_run(outputs: dict) -> dict:
    """*outputs* with each id and digest in them named by its turn."""
    names: dict = {}
    return json.loads(ANEW.sub(lambda found: names.setdefault(found[0], f"made-{len(names)}"),
                               json.dumps(outputs, sort_keys=True)))


@pytest.mark.parametrize("condition", ["with_skill", "without_skill"])
@pytest.mark.parametrize("skill, case_id", READS, ids=[f"{skill}-{case_id}" for skill, case_id in READS])
def test_a_golden_answer_is_what_a_run_that_makes_its_calls_records(
        skill, case_id, condition, worker, portals, tmp_path, monkeypatch):  # noqa: F811 - the fixtures above
    """In each condition a test case runs in: with its skill, which the run
    holds, and without it, when neither its chat nor an agent it hands a task
    to is sent a word of it, or the run ends as an error."""
    from utk_curio.backend.app.agents.evaluation import checks, grader_truth, skill_evals
    from utk_curio.backend.app.packages.builder import jobs as build_jobs

    build_jobs.reset_registry()
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(REPO_ROOT / "datasets"))
    # As a worker starts: the skills' own texts, which it looks for in what a run was sent.
    worker.folders = {folder.name: folder for folder in skill_evals.skill_folders()}
    evals = next(found for found in skill_evals.shipped_evals() if found.name == skill)
    case = next(case for case in evals.cases if case.id == case_id)
    golden = grader_truth.read(evals).golden(case_id)
    [task] = skill_evals.plan([dataclasses.replace(evals, cases=(case,))], runs=1, kinds=(skill_evals.TASK,),
                              conditions=(condition,))
    assert worker._text_of(skill), f"{skill} has no text to look for"
    testing_provider.script_chat_capabilities(tools=True)
    testing_provider.push_replies(*_replies(golden, READS[skill, case_id]), calls._grade(task))

    record = worker.run(task)
    assert "error" not in record, record
    if condition == skill_evals.WITHOUT_SKILL:
        assert (record["held"], record["used"]) == (None, False), record
    folder = worker.results / task.path
    made, wanted = _outputs(folder), _outputs(grader_truth.write_outputs(golden, tmp_path / "golden"))
    assert _as_any_run(made) == _as_any_run(wanted), f"the run recorded {json.dumps(made, ensure_ascii=False)}"
    assert testing_provider.pending() == 0
    # Its grader is shown the reply and every row of its card, as the user is.
    graded = json.dumps(testing_provider.captured()[-1], ensure_ascii=False)
    assert golden.reply.splitlines()[0] in graded
    assert not [row["name"] for row in golden.candidates if row["fit"]["rationale"] not in graded]
    context = case.context
    attached = context.node if context.target == skill_evals.NODE else None
    decided = checks.decided(case.checks, checks.RunRecord.of(folder, context.dataflow, attached))
    assert decided and all(decided.values()), decided
