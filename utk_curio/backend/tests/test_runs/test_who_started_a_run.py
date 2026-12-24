"""Who each run says started it (``NodeRun.started_by``,
``execution/run_starter.py``): whose turn and whose day it takes at a service
every account shares.

A signed-in account is its store's key, whoever owns the dataflow. A hosted
guest, whose account every guest shares, and a visitor at a dashboard are the
address their requests come from, on a run's thread and in an agent's turn too.
Nobody known is None, and never the owner. What an agent's tries say is in
``test_agents/test_dashboard_try.py`` and ``test_agents/test_dataflow_try.py``.

These tests use the stand-in sandbox of ``test_dashboard_viewer_runs.py``, on
a Curio with sign-in on.
"""
from __future__ import annotations

import json
import threading

import pytest

from utk_curio.backend.app.common.asker import Asker
from utk_curio.backend.tests.test_runs.test_dashboard_viewer_runs import (  # noqa: F401 - fixtures
    CODE,
    _auth,
    _create,
    _signed_in_instance,
    app,
    proxy_hops,
    sandbox,
)

ADDRESS = "203.0.113.7"
BOB_TOKEN = "bob-token-for-who-started-a-run"
GUESTS_TOKEN = "a-hosted-guests-sign-in"


@pytest.fixture()
def made(monkeypatch):
    """Each run the server makes, on its way to the stand-in sandbox."""
    from utk_curio.backend.app.execution import node_exec

    runs = []
    execute = node_exec._execute

    def noted(user, session_token, run, *, language):
        runs.append(run)
        return execute(user, session_token, run, language=language)

    monkeypatch.setattr(node_exec, "_execute", noted)
    return runs


@pytest.fixture()
def bob(db, user_and_token):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=BOB_TOKEN))
    db.session.commit()
    return user


@pytest.fixture()
def guest(db):
    """The shared guest's account, which every hosted guest signs in to."""
    from utk_curio.backend import config
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=config.CURIO_SHARED_GUEST_USERNAME, name="Guest", email="guest@test.com", is_guest=True)
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=GUESTS_TOKEN))
    db.session.commit()
    return user


def _play(client, token, language="python", *, address="127.0.0.1", **said):
    """The sign-in *token* plays a node from *address*, its body holding *said*
    besides what a Play sends."""
    route, code = {
        "python": ("/processPythonCode", "    # node one\n    return 1"),
        "javascript": ("/processJavaScriptCode", "// # node one\nreturn 1;"),
    }[language]
    resp = client.post(route, data=json.dumps({"code": code, "nodeType": CODE, **said}), headers=_auth(token),
                       environ_base={"REMOTE_ADDR": address})
    assert resp.status_code == 200, resp.get_data(as_text=True)


def test_a_signed_in_account_starts_its_runs_as_its_stores_key(user_and_token):
    from utk_curio.backend.app.execution import run_starter

    user, _token = user_and_token

    assert run_starter.of(user) == Asker(f"account:{user.id}", False)


def test_without_deploy_the_shared_guest_is_the_one_local_account(app, guest, monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.execution import run_starter

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)

    with app.test_request_context(environ_base={"REMOTE_ADDR": ADDRESS}):
        assert run_starter.of(guest) == Asker("account:guest", False)


def test_a_run_nobody_is_known_to_start_names_nobody(app, guest):
    """No account, a hosted guest whose address is not known, and a visitor
    whose address is not: never an account, the guest's among them."""
    from utk_curio.backend.app.execution import run_starter

    with app.test_request_context():
        assert run_starter.of(guest) is None
    assert run_starter.of(None) is None
    assert [run_starter.at(address) for address in (None, "", "  ")] == [None, None, None]


@pytest.mark.parametrize("language", ["python", "javascript"])
def test_a_play_is_started_by_who_is_signed_in_whatever_its_body_says(
    client, user_and_token, sandbox, made, language,
):
    user, token = user_and_token
    someone_else = {"person": "account:9", "visitor": False}

    _play(client, token, language, started_by=someone_else, startedBy=someone_else, asker=someone_else)

    assert [run.started_by for run in made] == [Asker(f"account:{user.id}", False)]


def test_a_requests_body_alone_says_nobody_started_the_run():
    from utk_curio.backend.app.execution.node_exec import NodeRun

    said = {"person": "account:9", "visitor": False}
    run = NodeRun.from_request_json({"code": "return 1", "nodeType": CODE, "started_by": said, "startedBy": said})

    assert run.started_by is None


@pytest.mark.parametrize("language", ["python", "javascript"])
def test_a_hosted_guests_play_is_started_by_the_address_it_comes_from(client, guest, sandbox, made, language):
    _play(client, GUESTS_TOKEN, language, address=ADDRESS)
    _play(client, GUESTS_TOKEN, language, address="198.51.100.4")

    assert [run.started_by for run in made] == [
        Asker(f"address:{ADDRESS}", True), Asker("address:198.51.100.4", True),
    ]


def test_every_step_of_a_run_on_the_server_is_started_by_who_started_the_run(
    client, user_and_token, bob, sandbox, made,
):
    """alice's dataflow, run by her and by bob, whom she invited, with no
    result of hers left for his run to reuse: each step, Python and
    JavaScript, on a thread that holds no request."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.runs import jobs, kept

    alice, token = user_and_token
    project_id = _create(client, token, [
        {"id": "one", "type": CODE, "content": "# node one\nreturn 1"},
        {"id": "two", "type": "curio.builtin/js-computation", "content": "// # node two\nreturn input_0;"},
    ], [{"id": "one-two", "source": "one", "target": "two"}])
    access.add_editor(alice, project_id, "bob")
    alices, bobs = Asker(f"account:{alice.id}", False), Asker(f"account:{bob.id}", False)

    for signed_in in (token, BOB_TOKEN):
        started = client.post(f"/api/projects/{project_id}/runs", data=json.dumps({}), headers=_auth(signed_in))
        assert started.status_code == 202, started.get_data(as_text=True)
        jobs.REGISTRY.get_job(started.get_json()["id"]).thread.join(timeout=30)
        assert [kept.forget_node(project_id, node_id) for node_id in ("one", "two")] == [1, 1]

    assert [run.started_by for run in made] == [alices, alices, bobs, bobs]


def _opened(client, project_id, **request):
    """A visitor's opening of *project_id*'s dashboard, whose chart draws a
    node with no saved output, which runs to its end."""
    from utk_curio.backend.app.runs import viewer

    started = client.post(f"/api/projects/{project_id}/dashboard/runs", data=json.dumps({"values": {}}), **request)
    assert started.status_code == 202, started.get_data(as_text=True)
    viewer.REGISTRY.get_job(started.get_json()["runId"]).thread.join(timeout=30)


def test_a_dashboards_step_is_started_by_its_visitors_address_the_owners_too(client, user_and_token, sandbox, made):
    """The owner signed in looks at her own dashboard: a visitor there, as
    anyone is."""
    _alice, token = user_and_token
    first, second = (_create(client, token, name=name) for name in ("Trees", "Shade"))

    _opened(client, first, headers={"Content-Type": "application/json", "X-Forwarded-For": ADDRESS})
    _opened(client, second, headers={**_auth(token), "X-Forwarded-For": "198.51.100.4"})

    assert [run.started_by for run in made] == [
        Asker(f"address:{ADDRESS}", True), Asker("address:198.51.100.4", True),
    ]


def test_a_dashboards_visitor_whose_address_is_not_known_is_nobody(client, user_and_token, sandbox, made):
    _alice, token = user_and_token
    project_id = _create(client, token)

    _opened(client, project_id, headers={"Content-Type": "application/json"}, environ_base={"REMOTE_ADDR": ""})

    assert [run.started_by for run in made] == [None]


def _on_a_thread(app, work):
    """What *work* answers on a thread of its own, with the app alone."""
    said = []

    def run():
        with app.app_context():
            said.append(work())

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=30)
    return said


def test_a_hosted_guests_address_goes_with_their_sign_in_to_a_thread(app, guest):
    """What a request starts on a thread of its own is the visitor's there:
    their sign-in and their address together, and neither once it is over or
    on a thread nobody handed them to."""
    from flask import g

    from utk_curio.backend.app.execution import run_starter
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.users.models import User

    guest_id = guest.id

    def who():
        from utk_curio.backend.extensions import db

        return run_starter.of(db.session.get(User, guest_id)), visitor_copies.current_sign_in()

    with app.test_request_context(headers=_auth(GUESTS_TOKEN), environ_base={"REMOTE_ADDR": ADDRESS}):
        g.user = guest
        carried = visitor_copies.carrying(who)

    def the_thread():
        return carried(), who()

    assert _on_a_thread(app, the_thread) == [((Asker(f"address:{ADDRESS}", True), GUESTS_TOKEN), (None, None))]


def test_a_hosted_guests_address_reaches_an_agents_turn(app, guest):
    """A turn runs on its job's thread, in a request of its own that is
    signed as the one that asked and names no address
    (``askers.as_asked``)."""
    from flask import g

    from utk_curio.backend.app.agents.application import askers
    from utk_curio.backend.app.agents.infrastructure import agent_jobs
    from utk_curio.backend.app.execution import run_starter

    with app.test_request_context(headers=_auth(GUESTS_TOKEN), environ_base={"REMOTE_ADDR": ADDRESS}):
        g.user = guest
        taken = askers.asking()

        def turn():
            with askers.as_asked(taken):
                yield run_starter.of(askers.person())

        events = agent_jobs._for_the_asker(turn())

    assert _on_a_thread(app, lambda: list(events)) == [[Asker(f"address:{ADDRESS}", True)]]
