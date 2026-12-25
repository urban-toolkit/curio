"""On a Curio started without ``--deploy``, the local user's runs store the
results of Curio's dataflows (``node_exec._as_curio``).

Nobody signs in to Curio's account, and no deploy computes its dataflows
there. So the local user's run of a node as the dataflow stores it, on the
dataflow's own results, is made as a run of Curio's is: from Curio's packages
and datasets, and kept on the dataflow, in Curio's folder, for whoever opens it.

- Results of every kind are stored so, that of a step only a browser runs and
  that of a node whose dataset an input picks among them. The next Run All
  uses them all.
- A node the user changed is their own, and so is every node below it, a node
  whose code reads one of their saved keys, and any run of an account's.
- On a Curio started with ``--deploy`` nobody's run is Curio's but its own.
- A collection's files are those the local user's **Cache files** copied.
- Their run of one on the server, which a scenario dragged from it asks for, is
  Curio's own too, and they read and stop it.

The dataflow of every kind and its page are
``test_guests_copy_shows_curios_results.py``'s."""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.tests._support.curio_account import (
    curio_account,
    curios_dataflow,
    curios_key,
    hosted_guests,
)
from utk_curio.backend.tests.test_runs.test_guests_copy_shows_curios_results import (  # noqa: F401 - fixtures
    _page_runs_every_node,
    _results_in,
    computed,
    every_kind,
    in_process_sandbox,
    sandbox,
    survey,
)
from utk_curio.backend.tests.test_runs.test_picked_dataset_runs import (  # noqa: F401 - picking is a fixture
    CHOICES,
    DATA_LOADING,
    EDGES,
    _nodes,
    sandbox as picking,
)
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import AROUND, PASSES, _drew, _gpu, _play
from utk_curio.backend.tests.test_runs.test_results_in_account_folders import SEEN, _value
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people and saved are fixtures
    AUTARK,
    CHAIN,
    ROADS,
    _chain,
    _edge,
    _kept,
    _load,
    _node,
    _open,
    _run,
    _spec,
    people,
    saved,
)

LOCAL = "the-local-users-sign-in"
LOAD = "# node load\nreturn 1"


@pytest.fixture()
def local(db, monkeypatch) -> str:
    """The sign-in of the one user of a Curio started without ``--deploy``."""
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    hosted_guests(LOCAL)
    return LOCAL


def _curios(client, nodes, edges=()) -> str:
    """A dataflow of Curio's that nothing of was run."""
    return curios_dataflow(client, {"name": "Reuse", "spec": _spec(nodes, edges, "Reuse"), "outputs": []})


def _whose(sandbox, *nodes: str) -> dict:  # noqa: F811
    """The account the sandbox ran each of *nodes* for."""
    return {node: sandbox.bodies[node]["user_key"] for node in nodes}


def test_the_local_users_run_all_stores_every_result_as_curios(client, local, computed, every_kind):  # noqa: F811
    from utk_curio.backend.app.runs import kept

    nodes, edges = every_kind()
    project_id = _curios(client, nodes, edges)

    made = _page_runs_every_node(client, local, project_id, nodes)

    ran = computed()
    assert sorted(ran) == sorted(made)
    assert {(entry.node_id, entry.made_by, entry.private_to) for entry in _kept(project_id)} == {
        (node, kept.MADE_BY_OWNER, None) for node in made
    }
    assert len(_results_in(curios_key())) == len(made) and _results_in(GUEST_KEY) == set()
    assert _value(client, local, project_id, made["looks"]) == SEEN
    anyones = client.get(f"/api/projects/{project_id}/shared", query_string={"results": "last"}).get_json()["outputs"]
    assert {each["node_id"]: (each["filename"], bool(each.get("stale"))) for each in anyones} == {
        node: (name, False) for node, name in made.items()
    }
    assert _page_runs_every_node(client, local, project_id, nodes) == made
    assert computed() == ran, "the second Run All computed a node nothing changed"


def test_a_node_the_local_user_changed_and_those_below_it_are_not_curios(client, local, sandbox):  # noqa: F811
    project_id = _curios(client, *_chain())

    loaded = _play(client, local, project_id, "load", content=LOAD, reuseKept=True)
    drawn = _play(client, local, project_id, "draw", inputs=[loaded], content="# node draw\nreturn input_0 * 2",
                  reuseKept=True)
    _play(client, local, project_id, "read", inputs=[drawn], content="# node read\nreturn input_0", reuseKept=True)

    assert sandbox.sent() == list(CHAIN)
    assert _whose(sandbox, *CHAIN) == {"load": curios_key(), "draw": GUEST_KEY, "read": GUEST_KEY}
    assert _open(client, local, project_id, shared=True) == {"load": loaded}
    # The same nodes as they are stored, computed again: Curio's.
    drawn = _play(client, local, project_id, "draw", inputs=[loaded], content="# node draw\n# derive\nreturn input_0")
    assert _whose(sandbox, "draw") == {"draw": curios_key()}
    assert _open(client, local, project_id, shared=True) == {"load": loaded, "draw": drawn}


def test_a_step_the_local_users_browser_ran_is_curios(client, local, sandbox):  # noqa: F811
    """With the document the dataflow stores, not one they changed."""
    project_id = _curios(client, [_node("a"), _gpu(), _node("b")], AROUND)
    made = {"a": _play(client, local, project_id, "a")}

    made["gpu"] = _drew(client, local, project_id, made["a"])
    made["b"] = _play(client, local, project_id, "b", inputs=[made["gpu"]])

    assert _whose(sandbox, *made) == dict.fromkeys(made, curios_key())
    theirs = _drew(client, local, project_id, made["a"], document={**PASSES, "map": {"zoom": 9}}, rows="[3]")
    assert theirs not in made.values() and _whose(sandbox, "gpu") == {"gpu": GUEST_KEY}
    assert _open(client, local, project_id, shared=True) == made


def test_a_node_whose_dataset_an_input_picks_is_curios_with_the_dataset_it_picks(client, local, picking):  # noqa: F811
    project_id = _curios(client, _nodes(), EDGES)
    settings = _play(client, local, project_id, "settings", content=_nodes()[0]["content"])

    for camera, whose in (("W042", curios_key()), ("W065", GUEST_KEY)):
        _play(client, local, project_id, "load", inputs=[settings], kind="dict", node_type=DATA_LOADING,
              content=f'# node load\ndata = curio_load_data("{CHOICES[camera]}")\nreturn data')
        assert _whose(picking, "load") == {"load": whose}, camera
    assert {entry.node_id for entry in _kept(project_id)} == {"settings", "load"}


def test_an_autark_loader_the_page_compiled_is_kept_with_the_servers_code(client, local, sandbox):  # noqa: F811
    """The page compiles its document with a bundle of its own, to a text no
    run of Curio's own posts: kept under that one, it would open out of date."""
    from utk_curio.common.autk_data_compiler import compile_data_spec

    document = json.dumps(ROADS)
    project_id = _curios(client, [{"id": "a", "type": AUTARK, "content": document}])

    # The same document laid out otherwise loads the same.
    asked = document, json.dumps(ROADS, indent=2)
    made = [_load(client, local, project_id, text)["output"]["path"] for text in asked]

    assert len(sandbox.sent()) == 1
    [body] = sandbox.bodies.values()
    assert (body["user_key"], body["code"]) == (curios_key(), compile_data_spec(document))
    opened = client.get(f"/api/projects/{project_id}/shared", query_string={"results": "last"}).get_json()["outputs"]
    assert [(each["filename"], bool(each.get("stale"))) for each in opened] == [(made[0], False)] and made[0] == made[1]


def test_a_node_that_reads_a_saved_key_runs_with_the_local_users_own(client, local, sandbox):  # noqa: F811
    from utk_curio.backend.app.users import connection_keys

    connection_keys.default_store().put(GUEST_KEY, "pin", "api.example.org", "4711-0815")
    keyed = _node("keyed", "return len(curio_secret('pin'))")
    project_id = _curios(client, [keyed])

    _play(client, local, project_id, "keyed", content=keyed["content"], reuseKept=True)

    assert _whose(sandbox, "keyed") == {"keyed": GUEST_KEY}
    assert sandbox.bodies["keyed"]["secrets"] == {"pin": "4711-0815"} and _kept(project_id) == []


def test_a_run_stored_as_curios_saves_no_dataset(client, local, sandbox, saved):  # noqa: F811
    """With Save output dataset on: the output is in no account's Data Catalog."""
    project_id = _curios(client, *_chain())

    for reuse in (False, True):
        _play(client, local, project_id, "load", content=LOAD, saveOutputDataset=True, reuseKept=reuse)

    assert sandbox.sent() == ["load"] and saved.installed == []
    assert [entry.node_id for entry in _kept(project_id)] == ["load"]


@pytest.mark.parametrize("who, deployed", [("bob", True), ("guest", True), ("bob", False)], ids=[
    "an-account", "a-hosted-guest", "an-account-on-a-local-curio",
])
def test_nobody_elses_run_is_curios(client, people, local, sandbox, monkeypatch, who, deployed):  # noqa: F811
    from utk_curio.backend import config

    project_id = _curios(client, *_chain())
    monkeypatch.setattr(config, "CURIO_NO_AUTH", not deployed)

    _play(client, people.tokens.get(who, local), project_id, "load", content=LOAD, reuseKept=True)

    assert _whose(sandbox, "load") == {"load": GUEST_KEY if who == "guest" else str(people.bob.id)}
    assert _kept(project_id) == [] and _results_in(curios_key()) == set()


def test_the_local_users_run_on_the_server_is_curios_own(client, local, sandbox, saved):  # noqa: F811
    """It records what it saves in the dataflow, as its owner's run does, and
    its starter reads all of it: what a node printed among it."""
    from utk_curio.backend.app.execution.run_text import WITHHELD
    from utk_curio.backend.tests.test_runs.test_run_routes import _auth, _events, _start
    from utk_curio.common.kept_sessions import account_of

    project_id = _curios(client, [_node("load", "return 1"), _node("save", saveOutputDataset=True)],
                         [_edge("load", "save")])

    run = _run(client, local, project_id, targets=["save"])

    assert run["status"] == "succeeded", run
    assert _whose(sandbox, "load", "save") == dict.fromkeys(("load", "save"), curios_key())
    assert {entry.node_id: account_of(entry.session_id) for entry in _kept(project_id)} == dict.fromkeys(
        ("load", "save"), curios_key(),
    )
    assert [node for node, _name in saved.recorded] == ["save"]
    followed = [event for kind, event in _events(client, local, run["id"]) if kind == "step_finished"]
    assert [event["status"] for event in followed] == ["ok", "ok"]
    assert not any(event.get(WITHHELD) for event in followed)
    listed = client.get(f"/api/projects/{project_id}/runs", headers=_auth(local)).get_json()["runs"]
    assert [each["id"] for each in listed] == [run["id"]]
    assert _start(client, local, project_id, targets=["gone"]).status_code == 422


@pytest.mark.parametrize("who, deployed", [("bob", True), ("guest", True), ("bob", False)], ids=[
    "an-account", "a-hosted-guest", "an-account-on-a-local-curio",
])
def test_nobody_else_runs_curios_on_the_server_or_reads_its_runs(
    client, people, local, sandbox, monkeypatch, who, deployed,  # noqa: F811
):
    from utk_curio.backend import config
    from utk_curio.backend.tests.test_runs.test_run_routes import _auth, _start

    project_id = _curios(client, *_chain())
    curios_run = _run(client, local, project_id, targets=["load"])["id"]
    monkeypatch.setattr(config, "CURIO_NO_AUTH", not deployed)
    token = people.tokens.get(who, local)

    assert _start(client, token, project_id).status_code in (403, 404)
    for method, path in (("get", f"/api/runs/{curios_run}"), ("get", f"/api/runs/{curios_run}/stream"),
                         ("post", f"/api/runs/{curios_run}/cancel"), ("post", f"/api/runs/{curios_run}/rerun"),
                         ("get", f"/api/projects/{project_id}/runs")):
        assert getattr(client, method)(path, headers=_auth(token)).status_code == 404, (method, path)
    assert sandbox.sent() == ["load"]


@pytest.mark.parametrize("deployed", [False, True])
def test_curios_runs_read_the_collection_files_the_local_user_cached(
    client, people, monkeypatch, deployed,  # noqa: F811
):
    from utk_curio.backend import config
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.service import DiscoveryService
    from utk_curio.backend.app.runs import kept

    monkeypatch.setattr(config, "CURIO_NO_AUTH", not deployed)
    walk, curio, key = "data.test.a-walk", curio_account(), curios_key()
    (cache_collection.objects_dir(GUEST_KEY, walk) / "walk.mp4").write_bytes(b"12345")

    assert DiscoveryService(key, user=curio).collection_store({"path": ""}) == (key if deployed else GUEST_KEY)
    assert kept._downloaded(walk, key) == ([] if deployed else [1, 5])
    bob = str(people.bob.id)
    assert DiscoveryService(bob, user=people.bob).collection_store({"path": ""}) == bob
    assert kept._downloaded(walk, bob) == []
