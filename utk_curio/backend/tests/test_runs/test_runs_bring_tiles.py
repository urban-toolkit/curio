"""Each kind of run brings the map tiles its node's code asks for
(``execution/run_tiles.py``): what the sandbox is sent of them, who is counted
for the downloads, and whose dataset keeps the tiles.

An account's own run keeps them in its own photo. A run of anyone who may not
delete the photo reads the server's files and leaves every account's cached
bytes as they were: an editor the owner invited, a hosted guest, and whoever
runs a photo of the shared Data Catalog.

The sandbox and the service that gives the tiles are stand-ins
(``_support/tile_runs.py``). Each rule is looked at on two photos, one with the
numbers of a photo Curio ships and an invented one that shares none of them.
What a run brings, and what it says when it cannot, is
``test_execution/test_run_tiles.py``'s.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.discovery.application import cache_collection, source_tiles
from utk_curio.backend.app.discovery.application.tile_rules import REFUSED, Answer
from utk_curio.backend.app.discovery.infrastructure import storage, tile_store, transport
from utk_curio.backend.app.execution import node_exec, play_progress, tile_words
from utk_curio.backend.app.execution.tile_words import Count
from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.tile_runs import PHOTOS, asked_for, code_of, linked, names_of
from utk_curio.backend.tests._support.tile_service import PICTURE
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, SHIPPED_ROOT
from utk_curio.backend.tests.test_runs.test_dashboard_viewer_runs import (  # noqa: F401 - fixtures
    CODE,
    _auth,
    _create,
    _signed_in_instance,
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

#: The bytes of the four tiles each run here reads.
FOUR = 4 * len(PICTURE.data)


@pytest.fixture()
def sources(app, tmp_path, monkeypatch) -> dict[str, str]:
    """The folder's name of each of the two sources, by its photo's."""
    return dict(zip(PHOTOS, tile_runs.a_catalog(monkeypatch, tmp_path / "discovery", *PHOTOS.values())))


@pytest.fixture(params=list(PHOTOS))
def source(request, sources) -> str:
    return sources[request.param]


@pytest.fixture()
def service(app, monkeypatch):
    with tile_runs.a_service(monkeypatch) as stand_in:
        yield stand_in


@pytest.fixture()
def calls(service, monkeypatch) -> tile_runs.Calls:
    return tile_runs.Calls(monkeypatch)


@pytest.fixture()
def sandbox(app, monkeypatch) -> tile_runs.Sandbox:
    from utk_curio.backend import config
    from utk_curio.backend.app.runs import jobs

    monkeypatch.setattr(config, "CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
    jobs.REGISTRY.reset()
    return tile_runs.Sandbox().takes_the_place(monkeypatch)


@pytest.fixture()
def alice(user_and_token):
    return user_and_token[0]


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


def _a_dataflow(client, token: str, *codes: str) -> str:
    """A dataflow of a node with each of *codes*, one after the other; the first
    is ``tiles``."""
    names = ["tiles", *(f"next-{at}" for at in range(1, len(codes)))]
    nodes = [{"id": name, "type": CODE, "content": code} for name, code in zip(names, codes)]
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


def _used(*users) -> list[int]:
    """How many bytes of cached files each of *users* has."""
    return [cache_collection.used_bytes(tile_runs.key_of(user)) for user in users]


def _account(user) -> Asker:
    return Asker(f"account:{tile_runs.key_of(user)}", False)


#: What the service answers for a tile it does not give.
FORBIDDEN = Answer(REFUSED, status=403, words="403 Forbidden")


def _three_of_four(source: str) -> str:
    """What a run says when the service refuses one of its four tiles."""
    return tile_words.not_every_tile(tile_runs.photo_of(source), Count(4, 3), FORBIDDEN.words)


# ── a play ─────────────────────────────────────────────────────────────────


def test_a_play_sends_its_tiles_and_the_accounts_photo_keeps_them(
    client, alice, alices, photo, sandbox, service, calls,
):
    for _again in range(2):
        assert _play(client, alices, photo.code)["stderr"] == ""

    assert [body["tiles"] for body in sandbox.runs] == [photo.sent] * 2
    assert len(service.asked) == 4, "the second play downloaded them again"
    assert calls.askers == [_account(alice)] * 2
    assert linked(alice, photo.id) == names_of(photo.tiles) and _used(alice) == [FOUR]


@pytest.mark.parametrize("several", [False, True], ids=["its one input", "one of several"])
def test_a_play_finds_the_photo_that_comes_in_on_a_circle(
    client, alice, alices, source, photo, sandbox, service, several,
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
    assert _used(alice) == [FOUR]


def test_a_play_with_no_such_call_sends_what_it_always_did_and_reads_and_asks_nothing(
    client, alices, photo, sandbox, service, calls, monkeypatch,
):
    """One that calls the function sends the same, and its tiles after it."""
    from utk_curio.common import kept_sessions

    session = kept_sessions.new_session_id()
    monkeypatch.setattr(kept_sessions, "new_session_id", lambda: session)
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


def test_a_plays_page_hears_how_many_tiles_are_here(client, alices, source, photo, sandbox, calls):
    heard = []
    calls.after = lambda name, _answer: heard.append((name, play_progress.said(alices, "a-play")))

    _play(client, alices, photo.code, progressId="a-play")

    name = tile_runs.photo_of(source).name
    assert next(said for call, said in heard if call == "ask") == {
        "message": f"Downloading {name}: 0 of 4 tiles (0%)", "done": 0, "total": 4,
    }
    assert heard[-1] == ("end", {"message": f"Downloading {name}: 4 of 4 tiles (100%)", "done": 4, "total": 4})


def test_without_sign_in_a_play_is_the_one_local_accounts(client, guest, source, sandbox, calls, monkeypatch):
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    photo = _added_by(guest, source)

    _play(client, GUESTS_TOKEN, photo.code, address=ADDRESS)

    assert sandbox.runs[0]["tiles"] == photo.sent
    assert calls.askers == [Asker("account:guest", False)] and _used(guest) == [FOUR]


@pytest.fixture()
def recorded(app, monkeypatch) -> str:
    """The folder's name of a photo Curio ships, whose service answers what it
    once did."""
    monkeypatch.setenv(storage.ENV_ROOT, str(SHIPPED_ROOT))
    monkeypatch.setenv(transport.ENV_FIXTURES, str(FIXTURES))
    source_tiles.forget()
    yield "source.cookcounty.aerial-imagery-2025@1"
    source_tiles.forget()


def test_a_play_keeps_the_pictures_a_service_sends_with_the_ending_of_each(client, alice, alices, recorded, sandbox):
    photo = tile_runs.add_photo(alice, recorded)["id"]
    tiles = [tile_of_id(name) for name in ("19/134528/194864", "19/134529/194864", "19/133620/195659")]

    assert _play(client, alices, code_of(photo, tiles))["stderr"] == ""

    digest = tile_runs.digest_of(recorded)
    [body] = sandbox.runs
    [came] = body["tiles"][photo]["calls"].values()
    assert body["tiles"][photo]["store"] == digest
    assert came == [[tile.tile_id, ext] for tile, ext in zip(tiles, ("jpg", "jpg", "png"))]
    kept = [tile_store.read(digest, tile) for tile in tiles]
    assert [ext for _data, ext in kept] == ["jpg", "jpg", "png"]
    assert _used(alice) == [sum(len(data) for data, _ext in kept)]


# ── a run on the server ────────────────────────────────────────────────────


def test_a_run_on_the_server_sends_its_tiles_and_tells_how_many_are_here(
    client, alice, alices, source, photo, sandbox, calls,
):
    said = _run_on_the_server(client, alices, _a_dataflow(client, alices, photo.code))

    assert sandbox.runs[0]["tiles"] == photo.sent
    assert calls.askers == [_account(alice)] and _used(alice) == [FOUR]
    name = tile_runs.photo_of(source).name
    first, *_more, last, over = [step for kind, step in said if kind == "step_progress"]
    assert first == {"nodeId": "tiles", "message": f"Downloading {name}: 0 of 4 tiles (0%)", "done": 0, "total": 4}
    assert last == {"nodeId": "tiles", "message": f"Downloading {name}: 4 of 4 tiles (100%)", "done": 4, "total": 4}
    assert over == {"nodeId": "tiles", "message": ""}, "nothing said that the downloads are over"


def test_a_run_on_the_server_whose_tiles_do_not_come_ends_at_that_node(client, alices, source, photo, sandbox, service):
    service.answers[photo.tiles[0]] = FORBIDDEN

    said = _run_on_the_server(client, alices, _a_dataflow(client, alices, photo.code, "return input_0"))

    steps = {step["nodeId"]: step for kind, step in said if kind == "step_finished"}
    assert (steps["tiles"]["status"], steps["tiles"]["stderrTail"]) == ("error", _three_of_four(source))
    assert sandbox.runs == [], "a node ran without its tiles"


# ── a run of a photo its starter may not delete ────────────────────────────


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


def test_an_editors_own_photo_keeps_its_tiles_on_the_owners_dataflow(
    client, alice, alices, bob, source, sandbox, calls,
):
    from utk_curio.backend.app.projects import access

    photo = _added_by(bob, source)
    dataflow = _a_dataflow(client, alices, "return 1")
    access.add_editor(alice, dataflow, "bob")

    _play(client, BOB_TOKEN, photo.code, dataflowId=dataflow)

    assert sandbox.runs[0]["tiles"] == photo.sent
    assert calls.askers == [_account(bob)] and _used(alice, bob) == [0, FOUR]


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


@pytest.mark.parametrize("whose", ["the shared Data Catalog's", "the guests' account's", "one they added"])
def test_a_hosted_guests_play_is_counted_by_their_address_and_adds_its_tiles_to_nobodys(
    client, guest, source, examples, sandbox, calls, monkeypatch, whose,
):
    """Every hosted guest signs in to one account, and none of them may delete a
    dataset from its store."""
    from utk_curio.backend import config
    from utk_curio.backend.app.projects import visitor_copies

    photo = examples
    if whose == "the guests' account's":
        with monkeypatch.context() as without_sign_in:
            without_sign_in.setattr(config, "CURIO_NO_AUTH", True)
            photo = _added_by(guest, source)
    elif whose == "one they added":
        with visitor_copies.serving(GUESTS_TOKEN):
            photo = _added_by(guest, source)

    _play(client, GUESTS_TOKEN, photo.code, address=ADDRESS)

    assert sandbox.runs[0]["tiles"] == photo.sent
    assert calls.askers == [Asker(f"address:{ADDRESS}", True)] and _used(guest) == [0]


def test_a_play_from_no_known_address_says_so_and_asks_for_nothing(client, guest, examples, sandbox, calls):
    reply = _play(client, GUESTS_TOKEN, examples.code, address="")

    assert reply["stderr"] == tile_words.NOBODY_KNOWN
    assert calls.made == [] and sandbox.runs == []
