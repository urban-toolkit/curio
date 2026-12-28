"""A skill evaluation keeps the grader's replies it could not read.

The grader of a test case's answer replies with one result per assertion, as
JSON. A whole reply that holds no such list is asked for again, three tries in
all (``skill_eval_worker``), and was dropped, so why a model's grades broke
was not known. ``grading.json`` keeps each (``unreadable``), scrubbed of the
endpoint as every other text of a run is, then cut.

Each run is the worker's own (``Worker.run``, its seams installed as a
worker's are), on the scripted provider, which grades too.
"""

from __future__ import annotations

import json

from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.tests.test_agents import test_skill_eval_calls as calls
from utk_curio.backend.tests.test_agents.test_skill_eval_calls import scripted  # noqa: F401 - a fixture


def _kept(worker, task) -> str:
    return (worker.results / task.path / "grading.json").read_text(encoding="utf-8")


def test_a_graders_unreadable_replies_are_kept_beside_the_grade_that_came(
        client, user_and_token, scripted, tmp_path, monkeypatch):  # noqa: F811 - the fixture above
    """The grader answers in prose, then with one result too few, then with
    the grade: the grade counts, and ``grading.json`` keeps both."""
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch)
    task = calls._task()
    short = json.dumps({"assertion_results": [{"text": task.assertions[0], "passed": True, "evidence": "seen"}]})
    testing_provider.push_replies("Done.", "Both assertions pass.", short, calls._grade(task))
    record = worker.run(task)
    assert "error" not in record, record
    grading = json.loads(_kept(worker, task))
    assert grading["summary"]["passed"] == 2 and grading["grader"]["attempts"] == 3
    assert grading["unreadable"] == ["Both assertions pass.", short]

    testing_provider.push_replies("Done.", calls._grade(task))
    assert "unreadable" not in worker.run(task)["grading"]


def test_a_grade_that_never_came_keeps_each_reply_scrubbed_then_cut(
        client, user_and_token, scripted, tmp_path, monkeypatch):  # noqa: F811 - the fixture above
    """A key a reply holds across the cut leaves no part of it."""
    from utk_curio.common.redaction import REDACTED_TEMPLATE
    from utk_curio.tools import skill_eval_worker

    secret = "s3cr3t-0123456789-abcdef"
    most = skill_eval_worker.UNREADABLE_MAX_CHARS
    assert 2000 <= most <= 8000
    worker = calls._worker(client, user_and_token, tmp_path, monkeypatch, secrets={"eval-key": secret})
    task = calls._task()
    long = "x" * (most - 5) + secret + "y" * most
    testing_provider.push_replies("Done.", long, "", "No.")
    record = worker.run(task)
    assert record["error"] == "the grader failed: its reply was no list of one result per assertion"
    text = _kept(worker, task)
    assert json.loads(text)["unreadable"] == [
        ("x" * (most - 5) + REDACTED_TEMPLATE.format(name="eval-key"))[:most], "", "No."]
    assert "s3cr3" not in text
