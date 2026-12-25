"""Each kind of run brings the map tiles its node's code asks for
(``execution/run_tiles.py``): what the sandbox is sent of them, who is counted
for the downloads, and what the photo's page is told of its tiles.

Every run reads the server's own files and leaves every account's cached bytes
as they were: the account's own, an editor's whom the owner invited, a
visitor's at a dashboard, a hosted guest's, and any run of a photo of the shared
Data Catalog.

The sandbox, the service that gives the tiles and the GitHub a pip install
downloads from are stand-ins (``_support/tile_runs.py``). Each rule is looked at
on two photos, one with the numbers of a photo Curio ships and an invented one
that shares none of them.
What a run brings, and what it says when it cannot, is
``test_execution/test_run_tiles.py``'s.
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
from utk_curio.backend.app.datasets.service import DatasetCatalogService
from utk_curio.backend.app.discovery.application import source_tiles
from utk_curio.backend.app.discovery.application.tile_rules import REFUSED, Answer
from utk_curio.backend.app.discovery.infrastructure import storage, transport
from utk_curio.backend.app.execution import node_exec, play_progress, tile_words
from utk_curio.backend.app.execution.tile_words import Count
from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.curio_account import signed_in_as_curio
from utk_curio.backend.tests._support.tile_runs import asked_for, code_of, names_of, stored
from utk_curio.backend.tests._support.tile_service import KEPT_S, PICTURE, fetched_ago
from utk_curio.backend.tests.dataset_catalog_coverage import committed_photos
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, SHIPPED_ROOT
from utk_curio.backend.tests.test_execution.test_run_tiles import (  # noqa: F401 - fixtures
    alice,
    calls,
    service,
    source,
    sources,
)
from utk_curio.backend.tests.test_runs.test_dashboard_viewer_runs import (  # noqa: F401 - fixtures
    CHART,
    CODE,
    _auth,
    _create,
    _events,
    _signed_in_instance,
    _wait,
    app,
    proxy_hops,
)
from utk_curio.backend.tests.test_runs.test_who_started_a_run import (  # noqa: F401 - fixtures
    ADDRESS,
    BOB_TOKEN,
    GUESTS_TOKEN,
    bob,
    guest,
)
from utk_curio.common.tile_grid import tile_of_id

#: What a photo's page is told once the four tiles each run here reads are here.
FOUR = {"count": 4, "bytes": 4 * len(PICTURE.data)}

#: The photos the Data Catalog ships.
COMMITTED = committed_photos()


@pytest.fixture()
def sandbox(app, monkeypatch) -> tile_runs.Sandbox:
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs, viewer

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    viewer.reset()
    return tile_runs.Sandbox().takes_the_place(monkeypatch)


@pytest.fixture()
def alices(user_and_token) -> str:
    """alice's sign-in."""
    return user_and_token[1]


def _of(dataset_id: str, source: str, *, row=None) -> SimpleNamespace:
    """The photo of *source* that the dataset *dataset_id* is, whose entry in
    the Data Catalog is *row*: four of its *tiles*, the *code* of a node that
    loads them, and what the request of that node's run holds of them
    (*sent*)."""
    tiles = tile_runs.tiles_of(source)
    code = code_of(dataset_id, tiles)
    sent = asked_for(code, dataset_id, tile_runs.digest_of(source), tiles)
    return SimpleNamespace(id=dataset_id, row=row, tiles=tiles, code=code, sent=sent)


def _added_by(user, source: str) -> SimpleNamespace:
    """The photo of *source* in *user*'s Data Catalog."""
    row = tile_runs.add_photo(user, source)
    return _of(row["id"], source, row=row)


@pytest.fixture()
def photo(alice, source) -> SimpleNamespace:
    """alice's."""
    return _added_by(alice, source)


def _play(client, token: str, code: str, *, address: str = "127.0.0.1", **said) -> dict:
    """The reply to a Play of a node with *code*, posted under the sign-in
    *token* from *address*, whose body holds *said* too."""
    body = {"code": tile_runs.as_played(code), "nodeType": CODE, "nodeId": "tiles", **said}
    reply = client.post("/processPythonCode", data=json.dumps(body), headers=_auth(token),
                        environ_base={"REMOTE_ADDR": address})
    assert reply.status_code == 200, reply.get_data(as_text=True)
    return reply.get_json()


def _a_dataflow(client, token: str, *codes: str, drawn: bool = False) -> str:
    """A dataflow of a node with each of *codes*, one after the other; the first
    is ``tiles``. The dashboard of one that is *drawn* shows a chart of the
    last."""
    names = ["tiles", *(f"next-{at}" for at in range(1, len(codes)))]
    nodes = [{"id": name, "type": CODE, "content": code} for name, code in zip(names, codes)]
    if drawn:
        names.append("chart")
        nodes.append({"id": "chart", "type": CHART, "content": "{}", "dashboardPinned": True})
    edges = [{"id": f"to-{after}", "source": before, "target": after} for before, after in zip(names, names[1:])]
    return _create(client, token, nodes, edges, name="Tiles")


def _run_on_the_server(client, token: str, project_id: str) -> list[tuple[str, dict]]:
    """What a run of the dataflow, started under *token*, says until its end."""
    from utk_curio.backend.app.runs import jobs
    from utk_curio.backend.extensions import db

    started = client.post(f"/api/projects/{project_id}/runs", data=json.dumps({}), headers=_auth(token))
    assert started.status_code == 202, started.get_data(as_text=True)
    run_id = started.get_json()["id"]
    jobs.REGISTRY.get_job(run_id).thread.join(timeout=30)
    db.session.rollback()
    stream = client.get(f"/api/runs/{run_id}/stream", headers=_auth(token)).get_data(as_text=True)
    said = [block.split("\n", 1) for block in stream.strip().split("\n\n")]
    return [(kind.removeprefix("event: "), json.loads(data.removeprefix("data: "))) for kind, data in said]


def _open(client, dashboard: str, *, token: str | None = None, address: str = ADDRESS) -> dict:
    """The run that opening the *dashboard* from *address* starts, signed in as
    *token* or not: no node of it has an output yet."""
    started = client.post(f"/api/projects/{dashboard}/dashboard/runs", data=json.dumps({"values": {}}),
                          headers=_auth(token) if token else {"Content-Type": "application/json"},
                          environ_base={"REMOTE_ADDR": address})
    assert started.status_code == 202, started.get_data(as_text=True)
    return started.get_json()


def _shown(client, dashboard: str, run: dict) -> list[tuple[str, dict]]:
    """What the dashboard's page hears of *run* until its end."""
    _wait(run["runId"])
    return _events(client, dashboard, run["runId"], run["token"])


#: The runs that go a step at a time and tell their page how far they are.
STEP_BY_STEP = ["a run on the server", "a visitor's on a dashboard"]


def _ran(kind: str, client, token: str, *codes: str) -> list[tuple[str, dict]]:
    """What a run of a new dataflow with *codes* says until its end."""
    if kind == "a run on the server":
        return _run_on_the_server(client, token, _a_dataflow(client, token, *codes))
    dashboard = _a_dataflow(client, token, *codes, drawn=True)
    return _shown(client, dashboard, _open(client, dashboard))


def _used(*users) -> list[int]:
    """How many bytes of cached files each of *users* has."""
    return [tile_runs.held_by(user) for user in users]


def _account(user) -> Asker:
    return Asker(f"account:{tile_runs.key_of(user)}", False)


#: What the service answers for a tile it does not give.
FORBIDDEN = Answer(REFUSED, status=403, words="403 Forbidden")


def _three_of_four(source: str) -> str:
    """What a run says when the service refuses one of its four tiles."""
    return tile_words.not_every_tile(tile_runs.photo_of(source), Count(4, 3), FORBIDDEN.words)


# ── a play ─────────────────────────────────────────────────────────────────


def test_a_play_sends_its_tiles_and_the_server_keeps_them(
    client, alice, alices, source, photo, sandbox, service, calls,
):
    for _again in range(2):
        assert _play(client, alices, photo.code)["stderr"] == ""

    assert [body["tiles"] for body in sandbox.runs] == [photo.sent] * 2
    assert len(service.asked) == 4, "the second play downloaded them again"
    assert calls.askers == [_account(alice)] * 2
    assert stored(tile_runs.digest_of(source)) == names_of(photo.tiles) and _used(alice) == [0]


@pytest.mark.parametrize("several", [False, True], ids=["its one input", "one of several"])
def test_a_play_finds_the_photo_that_comes_in_on_a_circle(
    client, alices, source, photo, sandbox, service, several,
):
    sandbox.rows["photo"] = tile_runs.row_of(photo.row)
    code = code_of("input_2" if several else "input_0", photo.tiles)
    comes_in = {"path": "photo", "dataType": "dataframe"}
    said = {"input": comes_in}
    if several:
        streets = {"path": "streets", "dataType": "geodataframe"}
        said = {"input": {"dataType": "outputs", "data": [streets, comes_in]}, "inputSlots": [0, 2]}

    _play(client, alices, code, **said)

    [body] = sandbox.runs
    assert body["tiles"] == asked_for(code, photo.id, tile_runs.digest_of(source), photo.tiles)
    assert sandbox.read == ["photo"], "it read another input, or this one twice"


def test_a_play_with_no_such_call_sends_what_it_always_did_and_reads_and_asks_nothing(
    client, alices, photo, sandbox, service, calls, monkeypatch,
):
    """One that calls the function sends the same, and its tiles after it."""
    from utk_curio.common import kept_sessions

    session = kept_sessions.new_session_id()
    monkeypatch.setattr(kept_sessions, "new_session_id", lambda *_account: session)
    sandbox.rows["photo"] = tile_runs.row_of(photo.row)
    comes_in = {"input": {"path": "photo", "dataType": "dataframe"}}

    _play(client, alices, "return input_0", **comes_in)

    assert sandbox.read == [] and calls.made == []
    _play(client, alices, code_of("input_0", photo.tiles), **comes_in)
    without, with_it = sandbox.runs
    assert "tiles" not in without and list(with_it) == [*without, "tiles"]
    assert {**with_it, "code": without["code"]} == {**without, "tiles": with_it["tiles"]}


def test_what_a_plays_body_says_of_tiles_is_not_read(client, alices, photo, sandbox, calls):
    said = {"tiles": photo.sent, "map_tiles": {"tiles": photo.sent}, "mapTiles": {"tiles": photo.sent}}

    _play(client, alices, "return 1", **said)

    [body] = sandbox.runs
    assert "tiles" not in body and calls.made == []


@pytest.fixture()
def failures():
    """The node failures the monitor's error list holds, asked for as a call."""
    from utk_curio.backend.app.monitor import errors

    errors.reset()
    yield lambda: [
        (entry["summary"], entry["detail"]) for entry in errors.snapshot()["errors"] if entry["source"] == "node"
    ]
    errors.reset()


def test_a_play_whose_tiles_do_not_come_says_why_and_its_code_never_runs(
    client, alice, alices, source, photo, sandbox, service, failures,
):
    from utk_curio.backend.app.execution import runtime_journal

    dataflow = _a_dataflow(client, alices, photo.code)
    service.answers[photo.tiles[0]] = FORBIDDEN

    reply = _play(client, alices, photo.code, dataflowId=dataflow)

    words = _three_of_four(source)
    assert (reply["stderr"], reply["output"]["path"], sandbox.runs) == (words, "", [])
    assert failures() == [(node_exec.TILES_NOT_BROUGHT, words)]
    journal = runtime_journal.read_record(tile_runs.key_of(alice), dataflow, "tiles")
    assert (journal["status"], journal["stderrTail"]) == ("error", words)


def test_a_play_whose_file_could_not_be_downloaded_asks_for_no_tile(
    client, alices, photo, sandbox, calls, failures, monkeypatch,
):
    from utk_curio.backend.app.datasets.infrastructure import left_out_files

    words = "probe.csv could not be downloaded"

    def resolve(*_asked):
        left_out_files.unavailable("datasets/a.probe@1/data/probe.csv", words)
        return {}

    monkeypatch.setattr(node_exec, "resolve_dataset_paths", resolve)

    assert _play(client, alices, photo.code)["stderr"] == words
    assert calls.made == [] and sandbox.runs == []
    assert failures() == [(node_exec.FILE_NOT_DOWNLOADED, words)]


#: The first line of a node that runs a model whose weights Curio downloads on
#: their first use, as Tile2Net's does.
A_MODEL = 'model = curio_load_model("model.example.big")\n'


@pytest.fixture()
def first_use(monkeypatch) -> list[str]:
    """What a run downloads on first use for its node beside its map tiles, in
    order: the files its code names, its model and that model's weights."""
    came = []

    def files(_code, _dataflow_id, _user, formats=None):
        if formats is not None:  # the run's own, not those of the key it is kept by
            came.append("files")
        return {}

    def model(*_asked):
        came.append("model")
        return {"model.example.big": "/its-folder"}

    monkeypatch.setattr(node_exec, "resolve_dataset_paths", files)
    monkeypatch.setattr(node_exec, "resolve_models", model)
    monkeypatch.setattr(node_exec, "resolve_fetched_weights", lambda *_asked: came.append("weights") or {})
    return came


@pytest.mark.parametrize("kind", ["a play", *STEP_BY_STEP])
def test_a_run_that_is_refused_its_tiles_downloads_nothing_for_its_node(
    client, alices, photo, sandbox, calls, first_use, kind,
):
    """Such as a new node that reads map tiles with a model: no tile is
    selected yet."""
    code = A_MODEL + code_of(photo.id, [])

    if kind == "a play":
        why = _play(client, alices, code)["stderr"]
    else:
        steps = {step["nodeId"]: step for event, step in _ran(kind, client, alices, code) if event == "step_finished"}
        why = steps["tiles"]["stderrTail"]

    assert why == tile_words.NONE_SELECTED
    assert first_use == [] and calls.made == [] and sandbox.runs == []


def test_a_play_downloads_its_tiles_after_everything_else_it_reads(
    client, alices, photo, sandbox, calls, first_use,
):
    calls.after = lambda name, _answer: first_use.append(name)

    assert _play(client, alices, A_MODEL + photo.code)["stderr"] == ""

    assert first_use[:4] == ["files", "model", "weights", "begin"]
    [body] = sandbox.runs
    assert body["models"] == {"model.example.big": "/its-folder"} and list(body["tiles"]) == [photo.id]


def test_a_plays_page_hears_how_many_tiles_are_here(client, alices, source, photo, sandbox, calls):
    heard = []
    calls.after = lambda name, _answer: heard.append((name, play_progress.said(alices, "a-play")))

    _play(client, alices, photo.code, progressId="a-play")

    name = tile_runs.photo_of(source).name
    assert next(said for call, said in heard if call == "ask") == {
        "message": f"Downloading {name}: 0 of 4 tiles (0%)", "done": 0, "total": 4,
    }
    assert heard[-1] == ("end", {"message": f"Downloading {name}: 4 of 4 tiles (100%)", "done": 4, "total": 4})


def test_a_play_on_a_pip_install_has_the_tiles_that_come_with_curio_from_github(
    client, alices, source, photo, sandbox, service, calls, monkeypatch,
):
    """In one zip, whose download its page hears of by the photo's name. The next
    play downloads nothing."""
    github = tile_runs.a_pip_install(monkeypatch, source, photo.tiles)
    heard = []
    calls.after = lambda _name, _answer: heard.append(play_progress.said(alices, "a-play"))

    for _again in range(2):
        assert _play(client, alices, photo.code, progressId="a-play")["stderr"] == ""

    sent = asked_for(photo.code, photo.id, tile_runs.digest_of(source), photo.tiles, ext="png")
    assert [body["tiles"] for body in sandbox.runs] == [sent] * 2
    assert len(github.urls) == 1 and service.asked == []
    [size] = map(len, github.contents.values())
    whole = f"Downloading {tile_runs.photo_of(source).name}: {size} of {size} B (100%)"
    assert heard == [{"message": whole, "done": size, "total": size}, {"message": ""}]


def test_a_play_on_a_pip_install_that_cannot_reach_github_does_not_fail(
    client, alices, source, photo, sandbox, service, failures, monkeypatch,
):
    """The photo's service gives the tiles."""
    tile_runs.a_pip_install(monkeypatch, source, photo.tiles).fail = OSError("Network is unreachable")

    assert _play(client, alices, photo.code)["stderr"] == ""

    assert [body["tiles"] for body in sandbox.runs] == [photo.sent] and len(service.asked) == 4
    assert failures() == []


def test_without_sign_in_a_play_is_the_one_local_accounts(client, guest, source, sandbox, calls, monkeypatch):
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    photo = _added_by(guest, source)

    _play(client, GUESTS_TOKEN, photo.code, address=ADDRESS)

    assert sandbox.runs[0]["tiles"] == photo.sent
    assert calls.askers == [Asker("account:guest", False)] and _used(guest) == [0]


@pytest.fixture()
def recorded(app, monkeypatch) -> str:
    """The folder's name of a photo Curio ships, whose service answers what it
    once did."""
    monkeypatch.setenv(storage.ENV_ROOT, str(SHIPPED_ROOT))
    monkeypatch.setenv(transport.ENV_FIXTURES, str(FIXTURES))
    source_tiles.forget()
    yield "source.cookcounty.aerial-imagery-2025@1"
    source_tiles.forget()


def test_a_play_brings_the_pictures_a_service_sends_with_the_ending_of_each(client, alice, alices, recorded, sandbox):
    """None of the three comes with Curio, so the service is asked for each."""
    photo = tile_runs.add_photo(alice, recorded)["id"]
    tiles = [tile_of_id(name) for name in ("19/134528/194860", "19/134529/194860", "19/133620/195659")]
    endings = ("jpg", "jpg", "png")
    before = len(transport.RECORDED_CALLS)

    assert _play(client, alices, code_of(photo, tiles))["stderr"] == ""

    assert len(transport.RECORDED_CALLS) - before == 3
    digest = tile_runs.digest_of(recorded)
    [body] = sandbox.runs
    [came] = body["tiles"][photo]["calls"].values()
    assert body["tiles"][photo]["store"] == digest
    assert came == [[tile.tile_id, ext] for tile, ext in zip(tiles, endings)]
    assert stored(digest) == sorted(f"{tile.file_id}.{ext}" for tile, ext in zip(tiles, endings))


# ── a run on the server, and on a dashboard ────────────────────────────────


def test_a_run_on_the_server_sends_its_tiles_and_is_counted_as_the_accounts(
    client, alice, alices, photo, sandbox, calls,
):
    _run_on_the_server(client, alices, _a_dataflow(client, alices, photo.code))

    assert [body["tiles"] for body in sandbox.runs] == [photo.sent]
    assert calls.askers == [_account(alice)] and _used(alice) == [0]


@pytest.mark.parametrize("signed_in", [False, True], ids=["a visitor", "the owner, signed in"])
def test_a_dashboards_step_is_counted_by_the_address_and_adds_its_tiles_to_nobodys(
    client, alice, alices, photo, sandbox, calls, signed_in,
):
    dashboard = _a_dataflow(client, alices, photo.code, drawn=True)

    _shown(client, dashboard, _open(client, dashboard, token=alices if signed_in else None))

    assert [body["tiles"] for body in sandbox.runs] == [photo.sent]
    assert calls.askers == [Asker(f"address:{ADDRESS}", True)] and _used(alice) == [0]


@pytest.mark.parametrize("kind", STEP_BY_STEP)
def test_a_step_tells_its_page_how_many_tiles_are_here(client, alices, source, photo, sandbox, service, kind):
    said = _ran(kind, client, alices, photo.code)

    name = tile_runs.photo_of(source).name
    first, *_more, last, over = [step for event, step in said if event == "step_progress"]
    assert first == {"nodeId": "tiles", "message": f"Downloading {name}: 0 of 4 tiles (0%)", "done": 0, "total": 4}
    assert last == {"nodeId": "tiles", "message": f"Downloading {name}: 4 of 4 tiles (100%)", "done": 4, "total": 4}
    assert over == {"nodeId": "tiles", "message": ""}, "nothing said that the downloads are over"


@pytest.mark.parametrize("kind", STEP_BY_STEP)
def test_a_step_whose_tiles_do_not_come_says_why_and_no_step_after_it_runs(
    client, alices, source, photo, sandbox, service, kind,
):
    service.answers[photo.tiles[0]] = FORBIDDEN

    said = _ran(kind, client, alices, photo.code, "return input_0")

    steps = {step["nodeId"]: step for event, step in said if event == "step_finished"}
    assert (steps["tiles"]["status"], steps["tiles"]["stderrTail"]) == ("error", _three_of_four(source))
    assert sandbox.runs == [], "a node ran without its tiles"


@pytest.mark.parametrize("kind", STEP_BY_STEP)
def test_a_step_finds_the_photo_an_earlier_step_loaded(client, alices, source, photo, sandbox, service, kind):
    """An earlier step's output is read in the session of the step that reads
    it, as its code reads it."""
    sandbox.rows["made-1"] = tile_runs.row_of(photo.row)
    code = code_of("input_0", photo.tiles)

    _ran(kind, client, alices, f"return curio_load_collection({json.dumps(photo.id)})", code)

    loads, reads = sandbox.runs
    assert "tiles" not in loads
    assert reads["tiles"] == asked_for(code, photo.id, tile_runs.digest_of(source), photo.tiles)


def test_an_output_kept_for_a_dashboard_asks_for_no_tile_again(client, alices, photo, sandbox, calls):
    dashboard = _a_dataflow(client, alices, photo.code, drawn=True)

    for _visitor in range(2):
        _shown(client, dashboard, _open(client, dashboard))

    assert [body["tiles"] for body in sandbox.runs] == [photo.sent] and calls.made.count("begin") == 1


def test_a_visitor_whose_tiles_are_coming_holds_no_place_of_the_other_visitors(
    client, alices, photo, sandbox, service, calls, monkeypatch,
):
    from utk_curio.backend.app.common import shared_budgets
    from utk_curio.backend.app.runs import viewer

    monkeypatch.setattr(viewer, "_SLOTS", shared_budgets.Semaphore("the-one-place", 1))
    waits, runs = (_a_dataflow(client, alices, code, drawn=True) for code in (photo.code, "return 1"))
    begun = threading.Event()
    calls.after = lambda _name, _answer: begun.set()
    service.may_answer.clear()
    coming = _open(client, waits)
    assert begun.wait(timeout=30), "no tile was asked for"

    _shown(client, runs, _open(client, runs))

    assert ["tiles" in body for body in sandbox.runs] == [False]
    service.may_answer.set()
    _shown(client, waits, coming)
    assert ["tiles" in body for body in sandbox.runs] == [False, True]


def test_a_run_whose_tiles_were_brought_ahead_of_its_turn_reads_those_and_asks_for_nothing(
    alice, alices, photo, sandbox, calls,
):
    run = node_exec.NodeRun(code=tile_runs.as_played(photo.code), node_type=CODE, save_output_dataset=False,
                            started_by=_account(alice))
    ahead = node_exec.with_its_tiles(alice, alices, run)
    calls.made.clear()

    node_exec.execute_python_node(alice, alices, ahead)

    assert sandbox.runs[0]["tiles"] == photo.sent and calls.made == []


# ── a run of another's photo, or on another's dataflow ─────────────────────


@pytest.fixture()
def invited(client, alice, alices, bob, photo) -> SimpleNamespace:
    """alice's photo and her dataflow that lists and loads it (*dataflow*),
    which bob edits."""
    from utk_curio.backend.app.projects import access

    photo.dataflow = _a_dataflow(client, alices, photo.code)
    listed = client.post(f"/api/dataflows/{photo.dataflow}/datasets/install", data=json.dumps({"datasetId": photo.id}),
                         headers=_auth(alices))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    access.add_editor(alice, photo.dataflow, "bob")
    return photo


@pytest.mark.parametrize("on_the_server", [False, True], ids=["a play", "a run on the server"])
def test_an_editors_run_is_counted_as_theirs_and_adds_the_owners_tiles_to_nobodys(
    client, alice, bob, invited, sandbox, calls, on_the_server,
):
    if on_the_server:
        _run_on_the_server(client, BOB_TOKEN, invited.dataflow)
    else:
        _play(client, BOB_TOKEN, invited.code, dataflowId=invited.dataflow)

    assert sandbox.runs[0]["tiles"] == invited.sent
    assert calls.askers == [_account(bob)] and _used(alice, bob) == [0, 0]


def test_an_editor_reads_a_photo_of_their_own_on_the_owners_dataflow(
    client, alice, alices, bob, source, sandbox, calls,
):
    from utk_curio.backend.app.projects import access

    photo = _added_by(bob, source)
    dataflow = _a_dataflow(client, alices, "return 1")
    access.add_editor(alice, dataflow, "bob")

    _play(client, BOB_TOKEN, photo.code, dataflowId=dataflow)

    assert sandbox.runs[0]["tiles"] == photo.sent
    assert calls.askers == [_account(bob)] and _used(alice, bob) == [0, 0]


def test_an_editor_whose_photo_the_owner_added_reads_hers_on_her_dataflow_and_his_elsewhere(
    client, alice, bob, invited, sandbox,
):
    """An owner who adds an editor's photo to her dataflow has a copy of it
    under the id of the editor's own. Without the one row of his, a run that
    reads his ends."""
    hers, his = (dataset_dir(tile_runs.key_of(user), f"{invited.id}@1") for user in (alice, bob))
    shutil.copytree(hers, his)
    row = Path(DatasetCatalogService(bob).get_dataset(invited.id)["path"])
    assert row.is_relative_to(his)
    row.unlink()

    on_hers = _play(client, BOB_TOKEN, invited.code, dataflowId=invited.dataflow)
    elsewhere = _play(client, BOB_TOKEN, invited.code)

    assert (on_hers["stderr"], elsewhere["stderr"]) == ("", tile_words.NOT_THERE)
    assert [body["tiles"] for body in sandbox.runs] == [invited.sent] and _used(alice, bob) == [0, 0]


@pytest.fixture()
def examples(photo, source, tmp_path, monkeypatch) -> SimpleNamespace:
    """The photo as a shipped example's: in the Data Catalog every account
    reads."""
    return _of(tile_runs.share(monkeypatch, tmp_path / "catalog", photo.row), source)


def test_a_run_of_an_examples_photo_adds_its_tiles_to_nobodys(
    client, alice, alices, bob, examples, sandbox, service, calls,
):
    for token in (alices, BOB_TOKEN):
        _play(client, token, examples.code)

    assert [body["tiles"] for body in sandbox.runs] == [examples.sent] * 2
    assert calls.askers == [_account(alice), _account(bob)] and _used(alice, bob) == [0, 0]
    assert len(service.asked) == 4, "a tile was downloaded for each account"


@pytest.fixture(params=COMMITTED, ids=[dataset.dataset_id for dataset in COMMITTED])
def committed(request, service, monkeypatch) -> SimpleNamespace:
    """A photo the Data Catalog ships, whose source ships with it."""
    monkeypatch.setenv(storage.ENV_ROOT, str(SHIPPED_ROOT))
    dataset = request.param
    row = {"id": dataset.dataset_id, "path": str(dataset.data_file)}
    return _of(dataset.dataset_id, dataset.manifest.collection["sourceId"], row=row)


def test_a_shipped_photos_tiles_come_for_everyone_and_are_added_to_nobodys(
    client, alice, alices, guest, committed, sandbox, service, calls,
):
    """For an account, before and after its store has the copy that opening a
    dataflow leaves there, for a hosted guest, and for a visitor at a
    dashboard."""
    from utk_curio.backend.app.datasets.seed import ensure_dataflow_datasets_installed

    folder = f"{committed.id}@1"
    dashboard = _a_dataflow(client, alices, committed.code, drawn=True)
    _play(client, alices, committed.code)
    ensure_dataflow_datasets_installed(
        tile_runs.key_of(alice), {"dataflow": {"datasets": [{"datasetId": committed.id, "dirName": folder}]}})
    assert dataset_dir(tile_runs.key_of(alice), folder).is_dir()
    _play(client, alices, committed.code)
    _play(client, GUESTS_TOKEN, committed.code, address=ADDRESS)
    _shown(client, dashboard, _open(client, dashboard))

    assert [body["tiles"] for body in sandbox.runs] == [committed.sent] * 4
    assert calls.askers == [_account(alice)] * 2 + [Asker(f"address:{ADDRESS}", True)] * 2
    assert _used(alice, guest) == [0, 0] and len(service.asked) == 4


def test_a_run_finds_a_shipped_photo_by_its_row(client, alices, committed, sandbox, service):
    """Which comes in on a circle."""
    sandbox.rows["photo"] = tile_runs.row_of(committed.row)
    code = code_of("input_0", committed.tiles)

    _play(client, alices, code, input={"path": "photo", "dataType": "dataframe"})

    [body] = sandbox.runs
    assert body["tiles"] == asked_for(code, committed.id, committed.sent[committed.id]["store"], committed.tiles)


#: The photo's place among a node's inputs, by what its code calls it: the input
#: as the comparison run posts it to the sandbox.
INPUTS = {
    "input_0": {"filePath": "photo", "dataType": "dataframe", "inputSlots": [0]},
    "input_2": {
        "filePath": [{"path": "other", "dataType": "dataframe"}, {"path": "photo", "dataType": "dataframe"}],
        "dataType": "outputs", "inputSlots": [0, 2],
    },
}


def _for_the_comparison_run(client, code: str, **on_circles) -> tuple[dict | None, str | None]:
    """The tiles ``/api/testing/dataset-paths`` answers for alice's run of
    *code*, and why it gets none."""
    asked = {"code": tile_runs.as_played(code), "username": "alice", **on_circles}
    answer = client.post("/api/testing/dataset-paths", json=asked).get_json()
    return answer["tiles"], answer["tilesRefused"]


@pytest.mark.parametrize("named", INPUTS)
def test_the_comparison_run_of_the_e2e_is_handed_what_a_play_is(
    client, alice, alices, committed, sandbox, service, calls, named,
):
    """It posts a node to the sandbox itself, with what this route answers."""
    sandbox.rows.update(photo=tile_runs.row_of(committed.row), other={"height": 3.0})
    code = code_of(named, committed.tiles)
    sent = asked_for(code, committed.id, committed.sent[committed.id]["store"], committed.tiles)

    assert _for_the_comparison_run(client, code, **INPUTS[named]) == (sent, None)
    assert _for_the_comparison_run(client, committed.code) == (committed.sent, None)
    assert calls.askers == [_account(alice)] * 2 and len(service.asked) == 4
    # The first input holds no photo.
    assert _for_the_comparison_run(client, code_of("input_0", committed.tiles), **INPUTS["input_2"]) == (None, None)


def test_the_comparison_run_is_told_what_a_play_says_when_it_gets_no_tiles(
    client, alices, committed, sandbox, service,
):
    code = code_of(committed.id, committed.tiles, most=3)

    tiles, words = _for_the_comparison_run(client, code)

    assert tiles is None and words and words in _play(client, alices, code)["stderr"]
    assert _for_the_comparison_run(client, "return 1", **INPUTS["input_0"]) == (None, None)
    assert sandbox.read == [] == service.asked and sandbox.runs == []


@pytest.fixture()
def as_shipped(monkeypatch):
    """What the guests' account does outside of every hosted guest's visit, as a
    call: *work*, with sign-in off."""
    from utk_curio.backend import config

    def does(work, *given, **more):
        with monkeypatch.context() as without_sign_in:
            without_sign_in.setattr(config, "CURIO_NO_AUTH", True)
            return work(*given, **more)

    return does


@pytest.fixture(params=["the shared Data Catalog's", "the guests' account's", "one they added"])
def guests_photo(request, guest, source, examples, as_shipped) -> SimpleNamespace:
    """A photo a hosted guest reads. Every hosted guest signs in to one account,
    and none of them may delete a dataset from its store."""
    from utk_curio.backend.app.projects import visitor_copies

    if request.param == "the guests' account's":
        return as_shipped(_added_by, guest, source)
    if request.param == "one they added":
        with visitor_copies.serving(GUESTS_TOKEN):
            return _added_by(guest, source)
    return examples


def test_a_hosted_guests_play_is_counted_by_their_address_and_adds_its_tiles_to_nobodys(
    client, guest, guests_photo, sandbox, calls,
):
    _play(client, GUESTS_TOKEN, guests_photo.code, address=ADDRESS)

    assert sandbox.runs[0]["tiles"] == guests_photo.sent
    assert calls.askers == [Asker(f"address:{ADDRESS}", True)] and _used(guest) == [0]


def test_a_hosted_guests_step_on_their_own_copys_dashboard_adds_its_tiles_to_nobodys(
    client, guest, guests_photo, sandbox, calls,
):
    """Their own copy of an example, which Curio's account owns."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.runs.models import KeptStepOutput

    _curio, curios_token = signed_in_as_curio()
    example = _a_dataflow(client, curios_token, guests_photo.code, drawn=True)
    renamed = client.put(f"/api/projects/{example}", data=json.dumps({"name": "Mine"}), headers=_auth(GUESTS_TOKEN))
    assert renamed.status_code == 200, renamed.get_data(as_text=True)

    _shown(client, example, _open(client, example, token=GUESTS_TOKEN))

    assert sandbox.runs[0]["tiles"] == guests_photo.sent
    assert calls.askers == [Asker(f"address:{ADDRESS}", True)] and _used(guest) == [0]
    kept_on = [output.project_id for output in KeptStepOutput.query]
    assert kept_on == [visitor_copies.copy_id(GUESTS_TOKEN, example)], "the run was not their own copy's"


def test_a_run_from_no_known_address_says_so_and_asks_for_nothing(client, guest, alices, examples, sandbox, calls):
    dashboard = _a_dataflow(client, alices, examples.code, drawn=True)

    played = _play(client, GUESTS_TOKEN, examples.code, address="")
    shown = _shown(client, dashboard, _open(client, dashboard, address=""))

    [step] = [step for event, step in shown if event == "step_finished"]
    assert played["stderr"] == step["stderrTail"] == tile_words.NOBODY_KNOWN
    assert calls.made == [] and sandbox.runs == []


# ── what the photo's page is told of its tiles ─────────────────────────────


def _tiles_here(client, token: str, dataset_id: str, **asked) -> dict | None:
    """The photo's tiles the server has, as its page is told under the sign-in
    *token*."""
    told = client.get(f"/api/discovery/collections/{dataset_id}", query_string=asked, headers=_auth(token))
    assert told.status_code == 200, told.get_data(as_text=True)
    return told.get_json()["tilesHere"]


def test_a_photos_page_counts_its_tiles_that_are_here_whoever_downloaded_them(
    client, alices, bob, source, photo, sandbox, service,
):
    assert _tiles_here(client, alices, photo.id) == {"count": 0, "bytes": 0}

    _play(client, BOB_TOKEN, _added_by(bob, source).code)

    assert _tiles_here(client, alices, photo.id) == FOUR
    fetched_ago(tile_runs.digest_of(source), photo.tiles[:1], KEPT_S + 60)
    assert _tiles_here(client, alices, photo.id) == {"count": 3, "bytes": 3 * len(PICTURE.data)}


def test_an_editors_page_of_the_owners_photo_counts_them_too(client, alices, invited, sandbox, service):
    _play(client, alices, invited.code)

    told = [_tiles_here(client, token, invited.id, dataflowId=invited.dataflow) for token in (alices, BOB_TOKEN)]
    assert told == [FOUR, FOUR]


def test_the_page_of_an_examples_photo_counts_them_too(client, alices, examples, sandbox, service):
    _play(client, alices, examples.code)

    assert _tiles_here(client, alices, examples.id) == FOUR


def test_a_hosted_guests_page_of_a_photo_counts_them_too(client, guests_photo, sandbox, service):
    _play(client, GUESTS_TOKEN, guests_photo.code, address=ADDRESS)

    assert _tiles_here(client, GUESTS_TOKEN, guests_photo.id) == FOUR


def test_the_page_of_a_photo_its_source_let_go_tells_of_no_tiles(
    client, alices, source, photo, sandbox, service, tmp_path, monkeypatch,
):
    _play(client, alices, photo.code)
    manifest = next(each for each in tile_runs.PHOTOS.values() if source.startswith(each["id"]))
    [resource] = manifest["resources"]
    without = {**manifest, "resources": [{**resource, "id": "another-photo"}]}

    tile_runs.a_catalog(monkeypatch, tmp_path / "its source without it", without)

    assert _tiles_here(client, alices, photo.id) is None
