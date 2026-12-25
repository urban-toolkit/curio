"""One of Curio's dataflows opens with the results Curio's own runs stored,
whoever opens it, and a copy of it comes with them.

Curio's account runs its dataflows as any owner does, on the server. An
account opens them from the gallery as it opens a dataflow another account
shares, a hosted guest as its own, and a visitor its dashboard: each sees the
stored results, and what they run uses them. Duplicate copies the dataflow
into the account that asks, results included, and from then on each has its
own.

The sandbox is the fake of ``test_run_all_reuses_kept.py``, and so are the
people, alice and bob, two accounts."""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.curio_account import hosted_guests, signed_in_as_curio
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_runs.test_reopen_shows_last_results import _create, _opens, _play
from utk_curio.backend.tests.test_runs.test_run_all_reuses_kept import (  # noqa: F401 - people and sandbox are fixtures
    CHAIN,
    _chain,
    _kept,
    _open,
    _outputs,
    _resave,
    _reused,
    _run,
    people,
    sandbox,
)

VISITOR_A, VISITOR_B = "curios-results-visitor-a", "curios-results-visitor-b"


@pytest.fixture()
def curios(client, people, sandbox, monkeypatch):
    """A dataflow of Curio's, load, draw and read, on a Curio started with
    ``--deploy``, run by its own account: its id and ``{node: its output}``."""
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    _account, token = signed_in_as_curio()
    nodes, edges = _chain()
    nodes[2]["dashboardPinned"] = True
    project_id = _create(client, token, nodes, edges)
    run = _run(client, token, project_id)
    assert run["status"] == "succeeded", run
    assert sandbox.sent() == list(CHAIN)
    return project_id, _outputs(run)


def _entries(project_id: str) -> set:
    return {(entry.id, entry.node_id, entry.output_path, entry.used_at) for entry in _kept(project_id)}


def test_an_account_and_a_visitor_open_one_of_curios_with_its_stored_results(client, people, curios):
    project_id, made = curios

    assert _open(client, people.tokens["bob"], project_id, shared=True) == made
    anyones = client.get(f"/api/projects/{project_id}/shared", query_string={"results": "last"}).get_json()
    assert {each["node_id"]: each["filename"] for each in anyones["outputs"]} == made


def test_an_accounts_run_of_one_of_curios_uses_its_results_and_changes_none(client, people, curios, sandbox):
    """bob's run of a node he did not change is answered from what is stored.
    One he changed in his tab computes, as bob, and is kept on nothing."""
    project_id, made = curios
    bob, before = people.tokens["bob"], _entries(project_id)

    assert _play(client, bob, project_id, "load", content="# node load\nreturn 1", reuseKept=True) == made["load"]
    assert sandbox.sent() == list(CHAIN)
    theirs = _play(client, bob, project_id, "load", content="# node load\nreturn 'mine'", reuseKept=True)

    assert theirs != made["load"] and sandbox.sent() == [*CHAIN, "load"]
    assert sandbox.bodies["load"]["user_key"] == str(people.bob.id)
    assert _entries(project_id) == before
    assert _open(client, bob, project_id, shared=True) == made


def test_a_duplicate_of_one_of_curios_opens_with_its_results_and_its_runs_use_them(client, people, curios, sandbox):
    project_id, made = curios
    bob = people.tokens["bob"]

    copied = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(bob))
    assert copied.status_code == 201, copied.get_data(as_text=True)
    assert copied.get_json().get("files_not_copied") is None
    copy_id = copied.get_json()["id"]

    assert _opens(client, bob, copy_id) == (made, [])
    run = _run(client, bob, copy_id)
    assert run["status"] == "succeeded" and _outputs(run) == made and all(_reused(run).values()), run
    assert sandbox.sent() == list(CHAIN), "a run of the copy computed a node nothing changed"

    # A change computes in the copy alone: Curio's shows what it showed.
    nodes, edges = _chain("return input_0 * 2")
    _resave(client, bob, copy_id, nodes, edges)
    changed = _outputs(_run(client, bob, copy_id))
    assert changed["load"] == made["load"] and changed["draw"] != made["draw"] and changed["read"] != made["read"]
    assert _open(client, bob, project_id, shared=True) == made


def test_two_accounts_copies_of_one_of_curios_are_each_their_own(client, people, curios):
    from utk_curio.backend.app.projects import storage

    project_id, made = curios
    copies = {}
    for name in ("alice", "bob"):
        copied = client.post(f"/api/projects/{project_id}/duplicate", headers=auth_headers(people.tokens[name]))
        assert copied.status_code == 201, copied.get_data(as_text=True)
        copies[name] = copied.get_json()["id"]

    assert len({project_id, *copies.values()}) == 3
    deleted = client.delete(f"/api/projects/{copies['alice']}", headers=auth_headers(people.tokens["alice"]))
    assert deleted.status_code == 204
    assert _opens(client, people.tokens["bob"], copies["bob"]) == (made, [])
    assert storage.read_spec(str(people.bob.id), copies["bob"]) is not None
    assert client.get(f"/api/projects/{copies['bob']}", headers=auth_headers(people.tokens["alice"])).status_code == 404


def test_a_hosted_guest_opens_one_of_curios_with_its_results_and_its_play_changes_none(client, curios, sandbox):
    """A's play is kept on A's copy, and B still opens Curio's."""
    hosted_guests(VISITOR_A, VISITOR_B)
    project_id, made = curios
    before = _entries(project_id)
    assert _open(client, VISITOR_A, project_id) == _open(client, VISITOR_B, project_id) == made

    played = _play(client, VISITOR_A, project_id, "load", content="# node load\nreturn 'mine'")

    assert played not in made.values()
    assert sandbox.bodies["load"]["user_key"] == "guest" and sandbox.bodies["load"]["visitor"] is True
    assert _entries(project_id) == before
    assert _open(client, VISITOR_B, project_id) == made


@pytest.mark.parametrize("who", [None, VISITOR_A, "bob"], ids=["no-sign-in", "guest", "account"])
def test_a_dashboard_of_curios_uses_its_stored_results(client, people, curios, sandbox, who):
    """The page's run of the saved values: the tile's node has a stored
    result, and so do the nodes above it."""
    from utk_curio.backend.app.runs import viewer
    from utk_curio.backend.tests.test_runs.test_dashboard_viewer_runs import _wait

    hosted_guests(VISITOR_A)
    project_id, made = curios
    viewer.reset()
    headers = auth_headers(people.tokens.get(who, who)) if who else {"Content-Type": "application/json"}

    started = client.post(f"/api/projects/{project_id}/dashboard/runs", data=json.dumps({"values": {}}),
                          headers=headers)

    assert started.status_code in (200, 202), started.get_data(as_text=True)
    if started.get_json()["runId"]:
        _wait(started.get_json()["runId"])
    assert sandbox.sent() == list(CHAIN), "the dashboard computed a node whose result is stored"
    shown = client.get(f"/api/projects/{project_id}/shared", query_string={"results": "last"}).get_json()
    assert {each["node_id"]: each["filename"] for each in shown["outputs"]} == made
