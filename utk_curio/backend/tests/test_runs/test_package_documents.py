"""A node that holds a document of its package's grammar runs as a code node does: on the server and by its Play, its result kept, reused and out of date by the same rules.

Alice's dataflow has ``lengths``, a table of how long each bed is, ``garden``,
a Garden Plan of the test package ``test.garden-plans@1``, whose document
names that table by an input's chip and its season by a widget's, and
``beds`` below it, which says what it got. Each request to the sandbox is
answered by the sandbox's own routes, in this process
(``_support/sandbox_reads.every_call_answered_here``), so a run checks the
document by the grammar's rules, calls the package's function and stores the
table it gives.

- a Run All gives the function's table to the node below, and sends the
  sandbox the document as one call, with the rules and the package's modules;
- a Play, whose code the page writes, is answered from what that Run All kept:
  both write the same call, to the letter;
- nothing changed: nothing runs. The document, the widget's value, the table on
  its input, and the package's rules or function: each changed alone, the node
  runs again and gives what it then says;
- a copy of the dataflow shows its result, and runs nothing for it, one made
  by someone who lacks the package too;
- a document with mistakes names them all at once, one that the function
  refuses shows the function's words alone, an error the package did not
  foresee shows whole, and a document that is no JSON stops before the
  sandbox. In each case the node below does not run.

Names main lacks are read inside the tests, so the module imports there and
each test fails on its own.
"""

from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.tests._support import garden_plans, sandbox_reads
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_runs.test_copies_bring_results import _copy
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _as_a_play_posts, _opens
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people is a fixture
    CODE,
    _create,
    _edge,
    _open,
    _outputs,
    _resave,
    _reused,
    _run,
    _steps,
    people,
)

NODE_MARK = re.compile(r"# node (\S+)")
LENGTHS = "# node lengths\nimport pandas as pd\n\nreturn pd.DataFrame({'name': ['north', 'south'], 'length': [6, 2.5]})"
DOCUMENT = """{
  "season": "[!! season !!]",
  "plots": "[!! input_0 !!]",
  "beds": [
    { "name": "north", "crop": "Maize", "rows": 3 },
    { "name": "south", "crop": "Beans", "beside": "north", "mulch": true }
  ]
}"""
#: The call both the server and the page write for it, in summer.
CALL = """from garden_plan import plan

return plan(checked({
  "season": "summer",
  "plots": input_0,
  "beds": [
    { "name": "north", "crop": "Maize", "rows": 3 },
    { "name": "south", "crop": "Beans", "beside": "north", "mulch": True }
  ]
}))"""
EDGES = [_edge("lengths", "garden"), _edge("garden", "beds")]
SAYS = "# node beds\nprint(input_0[['bed', 'season', 'plants']].to_dict('split')['data'])\nreturn len(input_0)"
#: What ``beds`` says of the plan: 3 rows of 24 plants, and 2 rows of 10.
PLANNED = "[['north', 'summer', 72], ['south', 'summer', 20]]"


def _nodes(document: str = DOCUMENT, *, season: str = "summer", lengths: str = LENGTHS) -> list[dict]:
    widget = {"name": "season", "type": "choice", "default": "spring", "value": season,
              "options": {"choices": ["spring", "summer", "fall"]}}
    return [
        {"id": "lengths", "type": CODE, "content": lengths},
        {"id": "garden", "type": f"{garden_plans.PLAN}@1", "content": document, "metadata": {"widgets": [widget]}},
        {"id": "beds", "type": CODE, "content": SAYS},
    ]


@pytest.fixture()
def asked(tmp_curio, monkeypatch):
    """What the backend asks the sandbox, whose own routes answer in this
    process from a store of the test's own. Asked for before the app."""
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs
    from utk_curio.sandbox.util.db import release_connection

    monkeypatch.delenv("CURIO_SANDBOX_TOKEN", raising=False)
    release_connection()
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_curio / ".curio" / "data"))
    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    yield sandbox_reads.every_call_answered_here(monkeypatch)
    jobs.REGISTRY.reset()
    release_connection()


@pytest.fixture()
def garden(asked, client, user_and_token):
    """Alice with the test package: her token, and her copy's folder."""
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    folder = garden_plans.in_store(_user_dir_key(user))
    refresh_package_integrity(folder)
    return token, folder


def _sent(asked) -> list[str]:
    """The nodes the sandbox was sent to run, in order."""
    found = []
    for request in asked:
        if request.path == "/exec":
            named = NODE_MARK.search(request.body["code"])
            found.append(named.group(1) if named else "garden" if "garden_plan" in request.body["code"] else "?")
    return found


def _garden_requests(asked) -> list[dict]:
    return [request.body for request in asked if request.path == "/exec" and "garden_plan" in request.body["code"]]


def _said(run: dict, node: str = "beds") -> str:
    step = _steps(run)[node]
    return (step["stdoutTail"] or "") + (step["stderrTail"] or "")


def test_a_run_all_gives_the_functions_table_to_the_node_below(client, garden, asked):
    token, folder = garden
    run = _run(client, token, _create(client, token, _nodes(), EDGES))

    assert run["status"] == "succeeded", run
    assert PLANNED in _said(run)
    assert "2 beds planned for summer: north, south." in _said(run, "garden")
    assert _sent(asked) == ["lengths", "garden", "beds"]
    (sent,) = _garden_requests(asked)
    assert sent["code"] == _as_a_play_posts(CALL)
    assert sent["document_rules"] == garden_plans.rules()
    assert sent["package_modules"] == {"root": str(folder / "sources"), "names": ["garden_plan"]}
    # No other node is sent rules, and so none has the check.
    assert [request.body["code"] for request in asked if request.path == "/exec" and "document_rules" in request.body] == [
        sent["code"]]


def test_a_play_is_answered_from_what_the_run_all_kept(client, garden, asked):
    """The page writes the call itself, and a kept result is found by the code as it was sent."""
    token, _folder = garden
    project_id = _create(client, token, _nodes(), EDGES)
    made = _outputs(_run(client, token, project_id))
    before = len(_sent(asked))

    def play(code: str) -> dict:
        resp = client.post("/processPythonCode", headers=auth_headers(token), data=json.dumps({
            "code": _as_a_play_posts(code), "nodeType": f"{garden_plans.PLAN}@1", "nodeId": "garden", "dataflowId": project_id,
            "input": {"path": made["lengths"], "dataType": "dataframe"}, "inputSlots": [0], "saveOutputDataset": False,
            "reuseKept": True,
        }))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()

    assert play(CALL)["output"]["path"] == made["garden"]
    assert len(_sent(asked)) == before, "the Play ran the node again"
    other = play(CALL.replace('"summer"', '"fall"'))
    assert other["stderr"] == "" and other["output"]["path"] not in ("", made["garden"])
    assert _sent(asked)[before:] == ["garden"]


def test_a_second_run_all_runs_nothing(client, garden, asked):
    token, _folder = garden
    project_id = _create(client, token, _nodes(), EDGES)
    first = _run(client, token, project_id)
    second = _run(client, token, project_id)
    assert _sent(asked) == ["lengths", "garden", "beds"]
    assert _outputs(second) == _outputs(first) and None not in _reused(second).values()


def _with_rules(folder, change) -> None:
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    rules = garden_plans.rules()
    change(rules)
    (folder / garden_plans.RULES_FILE).write_text(json.dumps(rules), encoding="utf-8")
    refresh_package_integrity(folder)


def _with_module(folder, old: str, new: str) -> None:
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    for name, text in garden_plans.module(old, new).items():
        (folder / name).write_text(text, encoding="utf-8")
    refresh_package_integrity(folder)


#: One change each: the nodes as saved then, what changes in the package, the
#: nodes that run again, and what the node below then says, or the garden.
CHANGES = {
    "the-document": (_nodes(DOCUMENT.replace('"rows": 3', '"rows": 1')), None, ["garden", "beds"],
                     "[['north', 'summer', 24], ['south', 'summer', 20]]"),
    "a-space-in-it": (_nodes(DOCUMENT.replace('"rows": 3', '"rows":  3')), None, ["garden", "beds"], PLANNED),
    "the-widget": (_nodes(season="fall"), None, ["garden", "beds"], "[['north', 'fall', 72], ['south', 'fall', 20]]"),
    "the-table-on-its-input": (_nodes(lengths=LENGTHS.replace("[6, 2.5]", "[1, 2.5]")), None, ["lengths", "garden", "beds"],
                               "[['north', 'summer', 12], ['south', 'summer', 20]]"),
    "the-packages-rules": (_nodes(), lambda folder: _with_rules(
        folder, lambda rules: rules["$defs"]["bed"]["properties"]["rows"].update(maximum=2)), ["lengths", "garden"],
        "beds[0].rows: 3 is above 2, the most it takes"),
    "the-packages-function": (_nodes(), lambda folder: _with_module(folder, "* 100 / spacing)", "* 50 / spacing)"),
                              ["lengths", "garden", "beds"], "[['north', 'summer', 36], ['south', 'summer', 10]]"),
}


@pytest.mark.parametrize("name", CHANGES)
def test_a_kept_result_is_out_of_date_once_what_made_it_changed(client, garden, asked, name):
    """A change of the package leaves every kept result of hers out of date, as for a code node (``packages_fingerprint``)."""
    token, folder = garden
    nodes, in_the_package, runs_again, says = CHANGES[name]
    project_id = _create(client, token, _nodes(), EDGES)
    _run(client, token, project_id)
    before = len(_sent(asked))

    if in_the_package is not None:
        in_the_package(folder)
    _resave(client, token, project_id, nodes, EDGES)
    run = _run(client, token, project_id)

    assert _sent(asked)[before:] == runs_again
    assert says in _said(run, runs_again[-1]), run


def test_a_copy_of_the_dataflow_shows_the_result_and_runs_nothing_for_it(client, garden, asked):
    token, _folder = garden
    project_id = _create(client, token, _nodes(), EDGES)
    _run(client, token, project_id)
    before = len(_sent(asked))

    made = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(token))
    assert made.status_code in (200, 201), made.get_data(as_text=True)
    copy_id = made.get_json()["id"]
    assert set(_open(client, token, copy_id)) == {"lengths", "garden", "beds"}
    run = _run(client, token, copy_id)

    assert run["status"] == "succeeded", run
    assert _sent(asked)[before:] == []


def test_a_copy_of_someone_without_the_package_uses_the_result_too(client, garden, people, asked):  # noqa: F811 - a fixture
    """Bob has no Garden Plans: the table that Alice's run made comes with his
    copy, as a node of code's does (``test_copies_bring_results.py``)."""
    token, _folder = garden
    project_id = _create(client, token, _nodes(), EDGES)
    made = _outputs(_run(client, token, project_id))
    before, bob = len(_sent(asked)), people.tokens["bob"]

    copy_id = _copy(client, people, project_id, "bob")

    assert _opens(client, bob, copy_id) == (made, [])
    run = _run(client, bob, copy_id)
    assert run["status"] == "succeeded", run
    assert _outputs(run) == made and _sent(asked)[before:] == []
    # Another season is another plan, which nobody there can make.
    _resave(client, bob, copy_id, _nodes(season="fall"), EDGES)
    steps = _steps(_run(client, bob, copy_id))
    assert [steps[node]["status"] for node in ("lengths", "garden", "beds")] == ["ok", "error", "skipped"], steps
    assert f"No installed package provides {garden_plans.PLAN}@1" in json.dumps(steps["garden"]) and _sent(asked)[before:] == []


#: A document that stops its node: itself, the whole of what the node says, and
#: whether it gets as far as the sandbox.
STOPS = {
    "several-mistakes": (
        '{"seasn": "[!! season !!]", "season": "sumer", "beds": [{"name": "North", "crop": "Bean"}, {"crop": "Maize", "rows": 0}]}',
        "the document: there is no 'seasn' here. Did you mean season? It takes beds, plots, season, spacing, title\n"
        "season: 'sumer' is not one of its choices. Did you mean summer? It takes spring, summer, fall\n"
        "beds[0].name: 'North' is not written as it has to be: lower-case letters and -, since a label carries it\n"
        "beds[0].crop: 'Bean' is not one of its choices. Did you mean Beans? It takes Beans, Maize, Squash, Onions\n"
        "beds[1]: 'name' is missing\n"
        "beds[1].rows: 0 is below 1, the least it takes", True),
    "a-pair-the-function-refuses": (
        '{"season": "summer", "beds": [{"name": "a", "crop": "Beans", "beside": "b"}, {"name": "b", "crop": "Onions"}]}',
        "a: Beans do not grow beside Onions. They grow beside Maize or Squash", True),
    "a-widgets-value-that-is-no-season": (
        DOCUMENT.replace("[!! season !!]", "[!! season !!]time"),
        "season: 'summertime' is not one of its choices. It takes spring, summer, fall", True),
    "a-comma-too-few": (
        DOCUMENT.replace('input_0 !!]",', 'input_0 !!]"'), "Line 4, column 3 of the document: a comma is missing before this.", False),
    "an-input-nothing-is-connected-to": (
        DOCUMENT.replace("input_0", "input_3"),
        "[!! input_3 !!]: input_3 has no edge. Connect one to that circle, or drag one of this node's input chips here.", False),
}


@pytest.mark.parametrize("name", STOPS)
def test_a_document_that_cannot_run_stops_its_node_in_words_of_its_own(client, garden, asked, name):
    token, _folder = garden
    document, says, reaches_the_sandbox = STOPS[name]
    run = _run(client, token, _create(client, token, _nodes(document), EDGES))

    step = _steps(run)["garden"]
    assert step["status"] == "error", run
    assert step["stderrTail"].strip() == says
    assert bool(_garden_requests(asked)) is reaches_the_sandbox
    assert _steps(run)["beds"]["status"] == "skipped" and "beds" not in _sent(asked)


def test_an_error_the_package_did_not_foresee_shows_whole(client, garden, asked):
    """A table without the other bed: pandas says so, and the lines of the module say where."""
    token, _folder = garden
    lengths = LENGTHS.replace("['north', 'south'], 'length': [6, 2.5]", "['north'], 'length': [6]")
    run = _run(client, token, _create(client, token, _nodes(lengths=lengths), EDGES))

    said = _said(run, "garden")
    assert "Traceback" in said and "garden_plan.py" in said and "KeyError: 'south'" in said


def test_a_package_taken_away_leaves_its_node_to_say_so(client, garden, asked):
    """As any node of a package does: its document is no Python, and is never run as such."""
    import shutil

    token, folder = garden
    project_id = _create(client, token, _nodes(), EDGES)
    shutil.rmtree(folder)
    run = _run(client, token, project_id)
    assert _steps(run)["garden"]["status"] != "ok"
    assert "SyntaxError" not in _said(run, "garden") and not _garden_requests(asked)
