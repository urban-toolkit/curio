"""Whoever opens one of Curio's dataflows joins no room of it
(``projects/access.py``'s ``joins_room``, ``collaboration/events.py``).

Every account's gallery lists Curio's dataflows, so many people have the same
one open at a time, none of them together. A room would list each to the
others, with their pointers, and only Curio's own account could change
anything there. So the join is refused: each works in their own tab, a hosted
guest in the room of its own copy, and to work on one with others an account
copies it. A dataflow another account shares keeps its watchers, as before."""

from __future__ import annotations

import pytest

from utk_curio.backend.tests._support.curio_account import curio_account, signed_in_as_curio

from ._support import NAMESPACE, connect, join, make_project, make_user

SPEC = {"dataflow": {"name": "Shade", "edges": [], "nodes": [
    {"id": "loader", "type": "curio.builtin/python-computation", "x": 0, "y": 0, "content": "return 1\n"},
]}}


@pytest.fixture()
def curios(doc_app, monkeypatch):
    """``(join, id)``: a dataflow of Curio's, on a Curio with accounts, and
    ``join(token)``, the answer to a tab's join and its socket."""
    from utk_curio.backend import config
    from utk_curio.backend.app.projects import storage

    application, socketio = doc_app
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    account = curio_account()
    project_id = make_project(account)
    storage.write_spec(str(account.id), project_id, SPEC)

    def joined(token: str, dataflow: str = project_id) -> tuple:
        socket = connect(socketio, application, token)
        return join(socket, dataflow), socket

    return joined, project_id


def _in_the_room(project_id: str) -> list:
    from utk_curio.backend.app.collaboration import room_state

    return room_state.users_in(room_state.room_for(project_id))


def test_an_account_joins_no_room_of_one_of_curios(curios):
    from utk_curio.backend.app.collaboration.events import CURIO_OWNED_REFUSAL

    joined, project_id = curios
    for name in ("alice", "bob"):
        _user, session = make_user(name)

        ack, socket = joined(session.token)

        assert ack == {"ok": False, "error": "curio_owned", "message": CURIO_OWNED_REFUSAL}
        locked = socket.emit("node_lock", {"projectId": project_id, "nodeId": "loader"},
                             namespace=NAMESPACE, callback=True)
        assert locked == {"ok": False, "error": "not_joined"}
    assert _in_the_room(project_id) == []


def test_the_one_local_user_joins_no_room_of_curios_either(curios, monkeypatch):
    """Without ``--deploy`` the shared guest is an account as any other."""
    from utk_curio.backend import config

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    joined, project_id = curios
    guest, session = make_user(config.CURIO_SHARED_GUEST_USERNAME, is_guest=True)
    own = make_project(guest)

    refused, _socket = joined(session.token)
    theirs, _socket = joined(session.token, own)

    assert (refused["ok"], refused["error"]) == (False, "curio_owned")
    assert (theirs["ok"], theirs["role"]) == (True, "owner")
    assert _in_the_room(project_id) == []


def test_a_hosted_guest_joins_the_room_of_its_own_copy_of_one_of_curios(curios):
    from utk_curio.backend import config
    from utk_curio.backend.app.projects import visitor_copies

    joined, project_id = curios
    _guest, session = make_user(config.CURIO_SHARED_GUEST_USERNAME, is_guest=True)

    ack, _socket = joined(session.token)

    own = visitor_copies.copy_id(session.token, project_id)
    assert (ack["ok"], ack["role"], ack["projectId"]) == (True, "owner", own)
    assert _in_the_room(project_id) == [] and len(_in_the_room(own)) == 1


def test_curios_own_sign_in_joins_and_an_accounts_dataflow_keeps_its_watchers(curios):
    joined, project_id = curios
    _account, token = signed_in_as_curio()
    alice, _session = make_user("alice")
    alices = make_project(alice)
    _bob, bobs = make_user("bob")

    own, _socket = joined(token)
    watching, _other = joined(bobs.token, alices)

    assert (own["ok"], own["role"]) == (True, "owner")
    assert (watching["ok"], watching["role"]) == (True, "watcher")
