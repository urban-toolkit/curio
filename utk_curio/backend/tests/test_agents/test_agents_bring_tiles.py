"""The map tiles an agent's runs bring: Run node, Solve this node and a plan's Solve.

Each runs the dataflow through a node for whoever asked the agent: the account,
an editor the owner invited, or a hosted guest, who is counted by the address
their request came from. None of them adds the tiles to any account. A Solve
hands the agent the words of a call that other code would put right, and stops at
a service that does not give the tiles, or with no tile selected. How such a run
brings them is ``test_execution/test_runner_tiles.py``'s. An agent's tries of a
dataflow and of a dashboard are in ``test_dataflow_try.py`` and
``test_dashboard_try.py``, and the stop of one in
``test_stop_ends_a_trys_node.py``.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.app.discovery.application.tile_rules import REFUSED, Answer
from utk_curio.backend.app.execution import run_tiles, tile_words
from utk_curio.backend.app.execution.tile_words import Count
from utk_curio.backend.tests._support import tile_runs
from utk_curio.backend.tests._support.curio_account import signed_in_as_curio
from utk_curio.backend.tests._support.tile_runs import asked_for, code_of, names_of, photo_of, stored
from utk_curio.backend.tests.test_agents.test_dataflow_try import (  # noqa: F401 - app and people are fixtures
    CODE,
    _auth,
    app,
    people,
)
from utk_curio.backend.tests.test_execution.test_run_tiles import (  # noqa: F401 - fixtures
    calls,
    service,
    source,
    sources,
)
from utk_curio.backend.tests.test_runs.test_who_started_a_run import (  # noqa: F401 - guest is a fixture
    ADDRESS,
    GUESTS_TOKEN,
    guest,
)

NODE_BUILDER = "agent.curio.node-builder@1"
ATTACHMENT = "att-tiles"

#: How an agent runs the node it is attached to, by what its chat calls it.
RUNS = {"Run node": "run-node", "Solve this node": "solve-node"}


@pytest.fixture()
def sandbox(monkeypatch) -> tile_runs.Sandbox:
    return tile_runs.Sandbox().takes_the_place(monkeypatch)


@pytest.fixture()
def builder(monkeypatch) -> SimpleNamespace:
    """The agent's model: it answers its *replies* in order, the last again and
    again, and keeps what it was *asked*."""
    from utk_curio.backend.app.agents.application.turns import titles
    from utk_curio.backend.app.agents.infrastructure import providers

    scripted = SimpleNamespace(replies=["return input_0"], asked=[])

    def answers(_config, messages, **_more):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        scripted.asked.append(messages[-1].get("content") or "")
        return scripted.replies[min(len(scripted.asked), len(scripted.replies)) - 1]

    monkeypatch.setattr(providers, "run_chat_turn", answers)
    return scripted


def _under_an_agent(client, user, token: str, code: str, *, lists: str | None = None, before: str | None = None) -> str:
    """A dataflow of *user*'s with one node, ``tiles``, of the code *code*, and
    an agent attached to it. It lists the dataset *lists*, and the node reads
    the output of one with the code *before*, when they are given."""
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.tests.test_agents.test_routes_proposals import TestNodeCreate
    from utk_curio.backend.tests.test_agents.test_verified_rounds import TEMPLATES

    TestNodeCreate()._write_builtin_package(tile_runs.key_of(user), templates=TEMPLATES)
    nodes, edges = [{"id": "tiles", "type": CODE, "goal": "load the tiles", "content": code}], []
    if before is not None:
        nodes.insert(0, {"id": "before", "type": CODE, "goal": "find the photo", "content": before})
        edges.append({"id": "to-tiles", "source": "before", "target": "tiles"})

    def post(path: str, body: dict, status: int) -> dict:
        reply = client.post(path, data=json.dumps(body), headers=_auth(token))
        assert reply.status_code == status, reply.get_data(as_text=True)
        return reply.get_json()

    dataflow = {"name": "Tiles", "nodes": nodes, "edges": edges, "packages": []}
    project = post("/api/projects", {"name": "Tiles", "spec": {"dataflow": dataflow}, "outputs": []}, 201)["id"]
    if lists is not None:
        post(f"/api/dataflows/{project}/datasets/install", {"datasetId": lists}, 200)
    post(f"/api/agents/projects/{project}/install", {"coord": NODE_BUILDER}, 201)
    spec = storage.read_spec(tile_runs.key_of(user), project)
    spec["dataflow"]["agentAttachments"] = [{
        "attachmentId": ATTACHMENT, "coord": NODE_BUILDER, "target": {"kind": "node", "targetId": "tiles"},
    }]
    storage.write_spec(tile_runs.key_of(user), project, spec)
    return project


def _asked(client, token: str, project: str, how: str, *, address: str = "127.0.0.1") -> list[tuple[str, dict]]:
    """What the agent's chat hears of *how* until its end, asked for under the
    sign-in *token* from *address*."""
    from utk_curio.backend.tests.test_agents.test_routes_solve import TestStreamedSolve

    reply = client.post(
        f"/api/agents/projects/{project}/attachments/{ATTACHMENT}/{RUNS[how]}",
        data=json.dumps({"nodeId": "tiles"}), headers=_auth(token), environ_base={"REMOTE_ADDR": address},
    )
    assert reply.status_code == 200, reply.get_data(as_text=True)
    return TestStreamedSolve()._sse_events(reply)


def _used(*users) -> list[int]:
    """How many bytes of cached files each of *users* has."""
    return [tile_runs.held_by(user) for user in users]


# ── who is counted for them ────────────────────────────────────────────────


@pytest.mark.parametrize("how", list(RUNS))
def test_an_accounts_own_run_is_counted_as_hers_and_downloads_each_tile_once(
    client, people, source, sandbox, service, calls, builder, how,
):
    alice, token = people.alice, people.tokens["alice"]
    photo, tiles = tile_runs.add_photo(alice, source)["id"], tile_runs.tiles_of(source)
    code, digest = code_of(photo, tiles), tile_runs.digest_of(source)
    project = _under_an_agent(client, alice, token, code)
    before = _used(alice)

    said = _asked(client, token, project, how)

    assert [body["tiles"] for body in sandbox.runs] == [asked_for(code, photo, digest, tiles)], said[-1]
    assert calls.askers == [Asker(f"account:{people.alice_key}", False)]
    assert stored(digest) == names_of(tiles) and len(service.asked) == len(tiles)
    assert _used(alice) == before


@pytest.mark.parametrize("how", list(RUNS))
def test_an_editors_run_is_counted_as_his_and_adds_its_tiles_to_nobodys(
    client, people, source, sandbox, calls, builder, how,
):
    from utk_curio.backend.app.projects import access

    photo, tiles = tile_runs.add_photo(people.alice, source)["id"], tile_runs.tiles_of(source)
    code = code_of(photo, tiles)
    project = _under_an_agent(client, people.alice, people.tokens["alice"], code, lists=photo)
    access.add_editor(people.alice, project, "bob")
    before = _used(people.alice, people.bob)

    said = _asked(client, people.tokens["bob"], project, how)

    sent = asked_for(code, photo, tile_runs.digest_of(source), tiles)
    assert [body["tiles"] for body in sandbox.runs] == [sent], said[-1]
    assert calls.askers == [Asker(f"account:{people.bob_key}", False)]
    assert _used(people.alice, people.bob) == before


@pytest.mark.parametrize("how", list(RUNS))
def test_a_hosted_guests_run_is_counted_by_their_address_and_adds_its_tiles_to_nobodys(
    client, guest, source, sandbox, calls, builder, monkeypatch, how,
):
    """Even of a photo they added themselves, to the store every hosted guest
    shares, on an example, which Curio's account owns."""
    from utk_curio.backend import config
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.tests.test_agents.test_routes_proposals import TestNodeCreate
    from utk_curio.backend.tests.test_agents.test_verified_rounds import TEMPLATES

    with visitor_copies.serving(GUESTS_TOKEN):
        photo = tile_runs.add_photo(guest, source)["id"]
    tiles = tile_runs.tiles_of(source)
    code = code_of(photo, tiles)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    example = _under_an_agent(client, *signed_in_as_curio(), code)
    TestNodeCreate()._write_builtin_package(tile_runs.key_of(guest), templates=TEMPLATES)
    before = _used(guest)

    said = _asked(client, GUESTS_TOKEN, example, how, address=ADDRESS)

    sent = asked_for(code, photo, tile_runs.digest_of(source), tiles)
    assert [body["tiles"] for body in sandbox.runs] == [sent], said[-1]
    assert calls.askers == [Asker(f"address:{ADDRESS}", True)]
    assert _used(guest) == before


@pytest.mark.parametrize("how", list(RUNS))
def test_an_agents_run_finds_the_photo_the_node_before_it_hands_on(
    client, people, source, sandbox, service, builder, how,
):
    alice, token = people.alice, people.tokens["alice"]
    added, tiles = tile_runs.add_photo(alice, source), tile_runs.tiles_of(source)
    sandbox.rows["made-1"] = tile_runs.row_of(added)
    code = code_of("input_0", tiles)
    project = _under_an_agent(client, alice, token, code, before=f'return curio_load_collection("{added["id"]}")')

    said = _asked(client, token, project, how)

    assert len(sandbox.runs) == 2, said[-1]
    loads, reads = sandbox.runs
    assert "tiles" not in loads
    assert reads["tiles"] == asked_for(code, added["id"], tile_runs.digest_of(source), tiles)


@pytest.mark.parametrize("how", list(RUNS))
def test_the_agents_chat_hears_how_many_tiles_are_here(client, people, source, sandbox, service, builder, how):
    alice, token = people.alice, people.tokens["alice"]
    photo = tile_runs.add_photo(alice, source)["id"]
    project = _under_an_agent(client, alice, token, code_of(photo, tile_runs.tiles_of(source)))

    said = _asked(client, token, project, how)

    name = photo_of(source).name
    first, *_more, last, over = [heard for event, heard in said if event == "node_download"]
    assert first == {"nodeId": "tiles", "message": f"Downloading {name}: 0 of 4 tiles (0%)", "done": 0, "total": 4}
    assert last == {"nodeId": "tiles", "message": f"Downloading {name}: 4 of 4 tiles (100%)", "done": 4, "total": 4}
    assert over == {"nodeId": "tiles", "message": ""}, "nothing said that the downloads are over"


# ── what a Solve does without them ─────────────────────────────────────────


def test_a_solve_hands_the_agent_the_words_of_a_call_other_code_would_put_right(
    client, people, source, sandbox, service, builder,
):
    alice, token = people.alice, people.tokens["alice"]
    photo, tiles = tile_runs.add_photo(alice, source)["id"], tile_runs.tiles_of(source)
    code = code_of(photo, tiles)
    builder.replies = [code]
    names_none = code_of(photo, []).replace("tiles=[]", "tiles=None")
    project = _under_an_agent(client, alice, token, names_none)

    said = _asked(client, token, project, "Solve this node")

    [asked] = builder.asked
    assert json.dumps(tile_words.NONE_NAMED).strip('"') in asked, asked[-2000:]
    assert [heard["verdict"] for event, heard in said if event == "round_verdict"] == ["fail", "pass"]
    assert [body["tiles"] for body in sandbox.runs] == [
        asked_for(code, photo, tile_runs.digest_of(source), tiles),
    ]


@pytest.mark.parametrize("selected", [True, False], ids=["a service that does not give the tiles", "no tile selected"])
def test_a_solve_stops_where_no_other_code_would_bring_the_tiles(
    client, people, source, sandbox, service, builder, selected,
):
    """The agent is asked for none."""
    alice, token = people.alice, people.tokens["alice"]
    photo, tiles = tile_runs.add_photo(alice, source)["id"], tile_runs.tiles_of(source)
    service.answers[tiles[0]] = Answer(REFUSED, status=403, words="403 Forbidden")
    not_given = tile_words.not_every_tile(photo_of(source), Count(4, 3), "403 Forbidden")
    project = _under_an_agent(client, alice, token, code_of(photo, tiles if selected else []))

    event, done = _asked(client, token, project, "Solve this node")[-1]

    assert (event, done["verdict"], done["rounds"]) == ("done", "fail", 1), done
    [attempt] = done["attempts"]
    assert attempt["stderrTail"] == (not_given if selected else tile_words.NONE_SELECTED)
    assert builder.asked == [] and sandbox.runs == []


# ── a plan's Solve ─────────────────────────────────────────────────────────


def _solved(client, people, sandbox, monkeypatch, *, loads: str, reads: str) -> tuple[dict, dict]:
    """alice's Solve of a plan whose agent writes *loads* for its first node, a
    loader, which reads a table of hers too, and *reads* for the one after it:
    what became of each. It never waits for her."""
    from utk_curio.backend.app.agents.application.solve import session
    from utk_curio.backend.tests.test_agents.test_verified_rounds import TestVerifiedSolve

    monkeypatch.setattr(session, "_wait_for_stop", lambda _stop, _seconds: False)
    solve, token = TestVerifiedSolve(), people.tokens["alice"]
    plan = solve._setup(
        client, people.alice, token, monkeypatch, ca_reply=reads,
        dl_replies=[f'table = curio_load_data("{{DATASET}}")\n{loads}'],
    )
    sandbox.takes_the_place(monkeypatch)
    results = solve._solve(client, token, plan)["results"]
    return results[plan["load"]], results[plan["stats"]]


def test_each_node_of_a_plan_gets_its_tiles_and_looks_its_photo_up_in_its_turn(
    client, people, source, sandbox, service, calls, monkeypatch,
):
    """A plan's Solve reads the database a thread at a time."""
    from utk_curio.backend.app.agents.application.solve import batch

    solves, free = [], []
    begins, look_up = batch.SolveBatch.__init__, run_tiles._in_the_catalog

    def begun(self, *asked, **more):
        begins(self, *asked, **more)
        solves.append(self)

    def another_could_read():
        turn = solves[-1].dataset_lookups
        free.append(turn.acquire(blocking=False))
        if free[-1]:
            turn.release()

    def looked_up(*asked):
        other = threading.Thread(target=another_could_read)
        other.start()
        other.join(30)
        return look_up(*asked)

    monkeypatch.setattr(batch.SolveBatch, "__init__", begun)
    monkeypatch.setattr(run_tiles, "_in_the_catalog", looked_up)
    photo, tiles = tile_runs.add_photo(people.alice, source)["id"], tile_runs.tiles_of(source, 8)
    loads, reads = code_of(photo, tiles[:4]), code_of(photo, tiles[4:])

    both = _solved(client, people, sandbox, monkeypatch, loads=loads, reads=reads)

    digest = tile_runs.digest_of(source)
    assert [each["status"] for each in both] == ["solved", "solved"], both
    assert [body["tiles"] for body in sandbox.runs] == [
        asked_for(loads, photo, digest, tiles[:4]), asked_for(reads, photo, digest, tiles[4:]),
    ]
    assert free and not any(free), "a photo was looked up while another node could read the database"
    assert set(calls.askers) == {Asker(f"account:{people.alice_key}", False)}
    assert stored(digest) == names_of(tiles) and len(service.asked) == len(tiles)


def test_a_plans_node_whose_tiles_do_not_come_asks_for_them_once(
    client, people, source, sandbox, service, calls, monkeypatch,
):
    photo, tiles = tile_runs.add_photo(people.alice, source)["id"], tile_runs.tiles_of(source)
    service.answers[tiles[0]] = Answer(REFUSED, status=403, words="403 Forbidden")

    loader, _after = _solved(
        client, people, sandbox, monkeypatch, loads=code_of(photo, tiles), reads="return input_0",
    )

    [attempt] = loader["attempts"]
    assert loader["status"] == "failed" and loader["stoppedBy"] == "blocker", loader
    assert attempt["stderrTail"] == tile_words.not_every_tile(photo_of(source), Count(4, 3), "403 Forbidden")
    assert calls.made.count("begin") == 1 and sandbox.runs == []
