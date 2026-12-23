"""The map tiles a run through a node brings (``runner.run_through_node``).

An agent's Run node and each round of a Solve run a dataflow through one of its
nodes, on a thread of their own that has neither the app's context nor a
request. What such a run sends the sandbox, which of its failures other code
would mend, and what it tells while the tiles come are looked at here, on the
two photos of ``test_run_tiles.py``. Who is counted for them, and whose photo
keeps them, is ``test_agents/test_agents_bring_tiles.py``'s.
"""

from __future__ import annotations

import json
import threading

import pytest

from utk_curio.backend.app.discovery.application.tile_rules import REFUSED, Answer
from utk_curio.backend.app.execution import node_exec, run_starter, run_tiles, runner, tile_words
from utk_curio.backend.app.execution.run_tiles import Photos
from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
from utk_curio.backend.app.execution.tile_words import Count
from utk_curio.backend.app.projects import output_reads
from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.tile_runs import asked_for, code_of, linked, names_of, photo_of
from utk_curio.backend.tests.test_execution.test_run_tiles import (  # noqa: F401 - fixtures
    alice,
    calls,
    digest,
    photo,
    service,
    source,
    sources,
)

PYTHON = "curio.builtin/python-computation"
JAVASCRIPT = "curio.builtin/js-computation"


@pytest.fixture()
def tiles(source) -> list:
    return tile_runs.tiles_of(source, 8)


@pytest.fixture()
def sandbox(monkeypatch) -> tile_runs.Sandbox:
    return tile_runs.Sandbox().takes_the_place(monkeypatch)


def _chain(*codes: str, kind: str = PYTHON) -> dict:
    """A dataflow of a node with each of *codes*, one after the other:
    ``node-1``, ``node-2`` and so on."""
    nodes = [{"id": f"node-{at}", "type": kind, "content": code} for at, code in enumerate(codes, 1)]
    edges = [
        {"id": f"to-{after['id']}", "source": before["id"], "target": after["id"]}
        for before, after in zip(nodes, nodes[1:])
    ]
    return {"dataflow": {"nodes": nodes, "edges": edges}}


def _through(user, dataflow: dict, **more) -> dict:
    """What a run through the last node of *dataflow*, which *user* started,
    reports, made on a thread of its own. The runner is handed *more* too."""
    photos = run_tiles.photos_for(user, None, run_starter.of(user)).carried()
    handed = {"acting_user": user, "session_id": "a-session", "photos": photos, **more}
    store, last = tile_runs.key_of(user), dataflow["dataflow"]["nodes"][-1]["id"]
    reports = []

    def run() -> None:
        reports.append(runner.run_through_node(store, "a-dataflow", dataflow, last, **handed))

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(30)
    [report] = reports
    return report


def _loads(dataset_id: str) -> str:
    """The code of a node that hands on the photo in that dataset."""
    return f"return curio_load_collection({json.dumps(dataset_id)})"


# ── what the sandbox is sent ───────────────────────────────────────────────


def test_each_node_is_sent_the_tiles_its_own_code_names(alice, photo, tiles, digest, sandbox, service):
    first, second = code_of(photo, tiles[:4]), code_of(photo, tiles[4:])

    report = _through(alice, _chain(first, second, "return input_0"))

    assert report["ok"], report
    assert [body.get("tiles") for body in sandbox.runs] == [
        asked_for(first, photo, digest, tiles[:4]), asked_for(second, photo, digest, tiles[4:]), None,
    ]
    assert linked(alice, photo) == names_of(tiles) and len(service.asked) == len(tiles)


def test_nodes_with_no_such_call_have_no_tiles_in_their_requests_and_nothing_is_asked(alice, sandbox, calls):
    def look_up(_dataset_id):
        raise AssertionError("a dataset was looked up")

    for photos in (None, Photos(None, look_up)):
        assert _through(alice, _chain("return 1", "return input_0"), photos=photos)["ok"]

    assert len(sandbox.runs) == 4 and all("tiles" not in body for body in sandbox.runs)
    assert sandbox.read == [] and calls.made == []


@pytest.mark.parametrize("runs", [True, False], ids=["the node before it runs", "its earlier output stands in"])
def test_a_photo_that_comes_in_on_a_nodes_circle_is_found(alice, source, tiles, digest, sandbox, service, runs):
    added = tile_runs.add_photo(alice, source)
    sandbox.rows["made-1"] = tile_runs.row_of(added)
    code = code_of("input_0", tiles)
    earlier = {} if runs else {"prior_outputs": {"node-1": {"path": "made-1", "dataType": "dataframe"}}}

    report = _through(alice, _chain(_loads(added["id"]), code), **earlier)

    assert report["ok"], report
    *before, last = sandbox.runs
    assert ["tiles" in body for body in before] == [False] * runs
    assert last["tiles"] == asked_for(code, added["id"], digest, tiles)
    assert sandbox.read == ["made-1"]


def test_a_javascript_nodes_text_asks_for_no_tile(alice, photo, tiles, sandbox, calls):
    report = _through(alice, _chain(code_of(photo, tiles), kind=JAVASCRIPT))

    assert report["ok"], report
    [body] = sandbox.runs
    assert "tiles" not in body and calls.made == []


# ── a node that does not get its tiles ─────────────────────────────────────

#: A call other code would put right, by what is wrong with it: its code, and
#: what the run says.
MENDED = {
    "it names no tile": lambda photo, tiles, asked: (
        code_of(photo, []).replace("tiles=[]", "tiles=None"), tile_words.NONE_NAMED,
    ),
    "it names no dataset there is": lambda photo, tiles, asked: (
        code_of("data.example.not-there", tiles), tile_words.NOT_THERE,
    ),
}


@pytest.mark.parametrize("wrong", list(MENDED))
def test_a_call_other_code_would_put_right_fails_the_node_as_its_own_error(
    alice, source, photo, tiles, sandbox, calls, wrong,
):
    code, words = MENDED[wrong](photo, tiles, photo_of(source))

    report = _through(alice, _chain(code))

    failed = report["nodes"]["node-1"]
    assert (report["blocker"], failed["status"], failed["stderrTail"]) == ("node-1", "error", words)
    assert "downloadFailed" not in failed, "its author was not asked for other code"
    assert sandbox.runs == [] and calls.made == []


def test_a_call_with_no_tile_selected_fails_the_node_and_its_author_is_asked_for_no_other_code(
    alice, photo, sandbox, calls,
):
    """A person selects the tiles, on the map."""
    report = _through(alice, _chain(code_of(photo, [])))

    failed = report["nodes"]["node-1"]
    said = (report["blocker"], failed["status"], failed["stderrTail"], failed["downloadFailed"])
    assert said == ("node-1", "error", tile_words.NONE_SELECTED, True)
    assert sandbox.runs == [] and calls.made == []


def test_tiles_that_do_not_come_fail_the_node_as_a_download_that_failed(alice, source, photo, tiles, sandbox, service):
    service.answers[tiles[0]] = Answer(REFUSED, status=403, words="403 Forbidden")

    report = _through(alice, _chain(code_of(photo, tiles), "return input_0"))

    words = tile_words.not_every_tile(photo_of(source), Count(8, 7), "403 Forbidden")
    failed = report["nodes"]["node-1"]
    assert (failed["status"], failed["stderrTail"], failed["downloadFailed"]) == ("error", words, True)
    assert (report["ok"], report["blocker"], sandbox.runs) == (False, "node-1", [])


def test_a_run_whose_caller_knows_no_photos_is_nobodys_and_asks_for_nothing(alice, photo, tiles, sandbox, calls):
    report = _through(alice, _chain(code_of(photo, tiles)), photos=None)

    failed = report["nodes"]["node-1"]
    assert (failed["stderrTail"], failed["downloadFailed"]) == (tile_words.NOBODY_KNOWN, True)
    assert sandbox.runs == [] and calls.made == []


@pytest.mark.parametrize("reads, problems, words", [
    ('curio_load_data("data.example.probe")', {"data.example.probe": "probe.csv did not come"},
     "probe.csv did not come"),
    ("[!! gone !!]", {}, "this node has no widget named gone"),
], ids=["a file it reads did not come", "its code names a widget it has not"])
def test_a_node_that_fails_before_it_runs_asks_for_no_tile(
    alice, photo, tiles, sandbox, calls, reads, problems, words,
):
    report = _through(alice, _chain(f"rows = {reads}\n{code_of(photo, tiles)}"), dataset_problems=problems)

    assert words in report["nodes"]["node-1"]["stderrTail"], report
    assert sandbox.runs == [] and calls.made == []


def test_a_node_that_is_refused_its_tiles_downloads_no_weights_and_any_other_does_before_its_tiles(
    alice, photo, tiles, sandbox, calls, monkeypatch,
):
    came = []
    monkeypatch.setattr(node_exec, "resolve_models_for", lambda *_asked, **_more: came.append("a model") or {})
    calls.after = lambda name, _answer: came.append(name)
    loads = 'model = curio_load_model("model.example.big")\n'

    refused = _through(alice, _chain(loads + code_of(photo, [])))

    assert refused["nodes"]["node-1"]["stderrTail"] == tile_words.NONE_SELECTED
    assert came == [] and sandbox.runs == []

    assert _through(alice, _chain(loads + code_of(photo, tiles)))["ok"]
    assert came[:2] == ["a model", "begin"] and len(sandbox.runs) == 1


def test_a_sandbox_that_cannot_be_asked_for_the_photo_on_a_circle_is_no_failure_of_the_node(
    alice, photo, tiles, sandbox, calls, monkeypatch,
):
    def unreachable(*_asked, **_more):
        raise SandboxTransportError({"error": "sandbox_unreachable", "message": "The sandbox did not answer."}, 502)

    monkeypatch.setattr(output_reads, "sandbox_request", unreachable)

    report = _through(alice, _chain(_loads(photo), code_of("input_0", tiles)))

    assert (report["ok"], report["infrastructure"]) == (False, "The sandbox did not answer.")
    assert report["error"] == "sandbox unreachable: The sandbox did not answer."
    assert list(report["nodes"]) == ["node-1"] and len(sandbox.runs) == 1 and calls.made == []


# ── what it tells ──────────────────────────────────────────────────────────


def test_each_node_tells_how_many_of_its_tiles_are_here_and_then_that_they_came(
    alice, source, photo, tiles, sandbox, service,
):
    told = []

    report = _through(
        alice, _chain(code_of(photo, tiles[:4]), code_of(photo, tiles[4:])),
        downloads=lambda node, fields: told.append((node, fields)),
    )

    assert report["ok"], report
    name = photo_of(source).name
    for node in ("node-1", "node-2"):
        first, *_more, last, over = [fields for each, fields in told if each == node]
        assert first == {"message": f"Downloading {name}: 0 of 4 tiles (0%)", "done": 0, "total": 4}
        assert last == {"message": f"Downloading {name}: 4 of 4 tiles (100%)", "done": 4, "total": 4}
        assert over == {"message": ""}, "nothing said that the downloads are over"
