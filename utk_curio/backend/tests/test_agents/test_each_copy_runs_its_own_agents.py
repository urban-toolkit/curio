"""Two dataflows can hold the same agent under one attachment id: a hosted
guest's copy of an example holds the example's agents, and an account's
duplicate of a dataflow holds the dataflow's. Each dataflow runs its own: a
Solve or a chat turn of the agent in one runs beside the same agent's in the
other, and each dataflow lists and follows its own
(``agents/infrastructure/agent_jobs.py``).

Two hosted guests sign in to the shared guest account, as two browsers do,
and each chats with the agent its example holds, which gives each a copy of
the example of their own.
"""

from __future__ import annotations

import threading

import pytest

from utk_curio.backend import config
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import storage
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_guest_agent_copies import (
    COORD,
    VISITOR_A,
    VISITOR_B,
    _attachments,
    _script,
    shared_example,  # noqa: F401 - a fixture of this module's tests
)

#: A node of one Python Computation, the dataflow an account makes here.
ONE_NODE = {"dataflow": {
    "nodes": [{"id": "n1", "type": "curio.builtin/python-computation", "content": "print(1)", "x": 100, "y": 60}],
    "edges": [], "packages": []}}


def _refusal(call):
    """What *call* raised, or None when it went through."""
    try:
        call()
    except agent_jobs.JobRefused as exc:
        return exc
    return None


def _a_turn_until(free: threading.Event):
    """A chat turn's events, the turn running until *free* is set."""
    yield ("delta", {"text": "Working"})
    free.wait(30)
    yield ("done", {"reply": "Done."})


@pytest.fixture()
def copies(client, shared_example, monkeypatch):  # noqa: F811 - the fixture imported above
    """The shared example with the Node Builder on its node, attached as the
    guest account attaches it, with sign-in off, and each hosted guest's copy
    of it, made by a chat turn of theirs with that agent: ``(example, the
    agent's attachment, A's copy, B's copy)``."""
    from utk_curio.backend.app.projects import visitor_copies

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    installed = client.post(f"/api/agents/projects/{shared_example}/install",
                            json={"coord": COORD}, headers=_auth(VISITOR_A))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    attached = client.post(f"/api/agents/projects/{shared_example}/attachments",
                           json={"coord": COORD, "target": {"kind": "node", "targetId": "n1"}},
                           headers=_auth(VISITOR_A))
    assert attached.status_code == 201, attached.get_data(as_text=True)
    attachment = attached.get_json()["attachmentId"]
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    _script(monkeypatch, ["Hello."])
    for visitor in (VISITOR_A, VISITOR_B):
        run = client.post(f"/api/agents/projects/{shared_example}/attachments/{attachment}/run",
                          json={"message": "hello"}, headers=_auth(visitor))
        assert run.status_code == 200, run.get_data(as_text=True)
    own = [visitor_copies.copy_id(visitor, shared_example) for visitor in (VISITOR_A, VISITOR_B)]
    for copy in own:
        held = (storage.read_spec(GUEST_KEY, copy) or {}).get("dataflow", {}).get("agentAttachments") or []
        assert [record.get("attachmentId") for record in held] == [attachment], held
    return shared_example, attachment, own[0], own[1]


def _a_solve_of(visitor: str, copy: str, attachment: str, job_id: str):
    """A Solve this node of the guest *visitor*'s, from the agent
    *attachment* of their copy *copy*, registered as its start registers it,
    and running until the test ends."""
    from utk_curio.backend.app.projects import visitor_copies

    with visitor_copies.serving(visitor):
        return agent_jobs.register_job(user_key=GUEST_KEY, project_id=copy, attachment_id=attachment,
                                       kind="solve-node", job_id=job_id)


def test_each_guests_copy_of_an_example_runs_a_solve_of_its_agent_at_once(copies):
    _example, attachment, copy_a, copy_b = copies
    _a_solve_of(VISITOR_A, copy_a, attachment, "a-solve")
    refused = _refusal(lambda: _a_solve_of(VISITOR_B, copy_b, attachment, "b-solve"))
    assert refused is None, f"a Solve of one copy's agent was refused while another copy's ran: {refused!r}"
    assert (agent_jobs.is_live("a-solve"), agent_jobs.is_live("b-solve")) == (True, True)


def test_each_guests_copy_of_an_example_lists_its_own_solve(client, copies):
    example, attachment, copy_a, _copy_b = copies
    _a_solve_of(VISITOR_A, copy_a, attachment, "a-solve")
    [mine] = _attachments(client, VISITOR_A, example)
    [theirs] = _attachments(client, VISITOR_B, example)
    assert (mine["attachmentId"], theirs["attachmentId"]) == (attachment, attachment)
    assert (mine["liveJob"] or {}).get("executionId") == "a-solve", mine["liveJob"]
    assert theirs["liveJob"] is None, theirs["liveJob"]


def test_each_guests_copy_of_an_example_follows_its_own_solve_again(client, copies):
    from utk_curio.backend.app.projects import visitor_copies

    example, attachment, copy_a, copy_b = copies
    with visitor_copies.serving(VISITOR_B):
        ended = agent_jobs.start_job(
            user_key=GUEST_KEY, project_id=copy_b, attachment_id=attachment, kind="solve-node",
            job_id="b-solve", events=iter([("node_result", {"nodeId": "n1"}), ("done", {})]),
        )
    ended.thread.join(10)
    assert not ended.live
    _a_solve_of(VISITOR_A, copy_a, attachment, "a-solve")
    followed = client.get(f"/api/agents/projects/{example}/attachments/{attachment}/jobs/stream",
                          headers=_auth(VISITOR_B))
    text = followed.get_data(as_text=True)
    assert followed.status_code == 200, text
    assert '"executionId": "b-solve"' in text and '"executionId": "a-solve"' not in text, text


def test_each_guests_copy_of_an_example_runs_a_chat_turn_of_its_agent_at_once(client, copies, monkeypatch,
                                                                              request):
    from utk_curio.backend.app.projects import visitor_copies

    example, attachment, copy_a, _copy_b = copies
    free = threading.Event()
    request.addfinalizer(free.set)
    with visitor_copies.serving(VISITOR_A):
        running = agent_jobs.start_turn(user_key=GUEST_KEY, project_id=copy_a, attachment_id=attachment,
                                        job_id="a-turn", events=_a_turn_until(free))
    _script(monkeypatch, ["Hello again."])
    run = client.post(f"/api/agents/projects/{example}/attachments/{attachment}/run",
                      json={"message": "hello again"}, headers=_auth(VISITOR_B))
    assert run.status_code == 200, run.get_data(as_text=True)
    assert running.live, "the other copy's turn ended before this one ran"


def test_a_pick_in_each_guests_copy_of_an_example_waits_for_its_own_solve_alone(app, copies):
    from utk_curio.backend.app.agents.application import dataset_selection

    _example, attachment, copy_a, copy_b = copies
    solve = _a_solve_of(VISITOR_A, copy_a, attachment, "a-solve")
    with app.app_context():
        own = dataset_selection._the_work_on(GUEST_KEY, copy_a, "n1")
        other = dataset_selection._the_work_on(GUEST_KEY, copy_b, "n1")
    assert own is solve, own
    assert other is None, other


def test_a_duplicate_runs_its_agents_beside_the_dataflow_it_copies(client, user_and_token, tmp_curio, request):
    from utk_curio.backend.app.projects.services import _user_dir_key

    user, token = user_and_token
    created = client.post("/api/projects", json={"name": "Mine", "spec": ONE_NODE, "outputs": []},
                          headers=_auth(token))
    assert created.status_code == 201, created.get_data(as_text=True)
    original = created.get_json()["id"]
    installed = client.post(f"/api/agents/projects/{original}/install", json={"coord": COORD}, headers=_auth(token))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    attached = client.post(f"/api/agents/projects/{original}/attachments",
                           json={"coord": COORD, "target": {"kind": "node", "targetId": "n1"}},
                           headers=_auth(token))
    assert attached.status_code == 201, attached.get_data(as_text=True)
    attachment = attached.get_json()["attachmentId"]
    duplicated = client.post(f"/api/projects/{original}/duplicate", headers=_auth(token))
    assert duplicated.status_code == 201, duplicated.get_data(as_text=True)
    duplicate = duplicated.get_json()["id"]
    assert [card["attachmentId"] for card in _attachments(client, token, duplicate)] == [attachment]
    ukey = _user_dir_key(user)
    free = threading.Event()
    request.addfinalizer(free.set)

    agent_jobs.register_job(user_key=ukey, project_id=original, attachment_id=attachment, kind="solve-node",
                            job_id="original-solve")
    solve = _refusal(lambda: agent_jobs.register_job(user_key=ukey, project_id=duplicate, attachment_id=attachment,
                                                     kind="solve-node", job_id="duplicate-solve"))
    agent_jobs.start_turn(user_key=ukey, project_id=original, attachment_id=attachment, job_id="original-turn",
                          events=_a_turn_until(free))
    turn = _refusal(lambda: agent_jobs.start_turn(user_key=ukey, project_id=duplicate, attachment_id=attachment,
                                                  job_id="duplicate-turn", events=_a_turn_until(free)))
    assert solve is None, f"the duplicate's Solve was refused while its original's ran: {solve!r}"
    assert turn is None, f"the duplicate's chat turn was refused while its original's ran: {turn!r}"


def _a_batch_of(visitor: str, copy: str, attachment: str, job_id: str):
    """A Solve of the whole plan of the guest *visitor*'s, from the agent
    *attachment* of their copy *copy*, registered as its start registers it
    (``session._claim_the_plan``), and running until the test ends."""
    from utk_curio.backend.app.projects import visitor_copies

    with visitor_copies.serving(visitor):
        return agent_jobs.register_job(user_key=GUEST_KEY, project_id=copy, attachment_id=attachment,
                                       kind="solve-batch", job_id=job_id)


def test_each_guests_copy_of_an_example_runs_a_solve_of_its_agents_whole_plan_at_once(copies):
    """Step 5.48: a Solve of the whole plan of the agent in one guest's copy
    holds back the same start in that copy alone: in the other copy its
    checks pass (``session._refuse_while_held``) and its job starts."""
    from utk_curio.backend.app.agents.application.solve import session as solve_session
    from utk_curio.backend.app.projects import visitor_copies

    attachment, copy_a, copy_b = copies[1:]
    _a_batch_of(VISITOR_A, copy_a, attachment, "a-batch")

    def _checked(visitor: str, copy: str):
        spec = storage.read_spec(GUEST_KEY, copy)
        try:
            with visitor_copies.serving(visitor):
                solve_session._refuse_while_held(GUEST_KEY, copy, spec, attachment)
        except Exception as exc:  # noqa: BLE001 - the refusal its start answers
            return getattr(exc, "status", repr(exc))
        return None

    checks = (_checked(VISITOR_A, copy_a), _checked(VISITOR_B, copy_b))
    refused = _refusal(lambda: _a_batch_of(VISITOR_B, copy_b, attachment, "b-batch"))
    assert checks == (409, None), checks
    assert refused is None, f"a Solve of one copy's plan was refused while another copy's ran: {refused!r}"
    assert (agent_jobs.is_live("a-batch"), agent_jobs.is_live("b-batch")) == (True, True)


def test_a_solve_in_one_guests_copy_of_an_example_holds_back_no_start_in_another(copies):
    """Step 5.48: Solve this node running in one guest's copy holds back a
    plan row's Solve of that node in that copy alone
    (``node_work.held_back``)."""
    from utk_curio.backend.app.agents.application.solve import node_work

    attachment, copy_a, copy_b = copies[1:]
    _a_solve_of(VISITOR_A, copy_a, attachment, "a-solve")
    holds = [
        node_work.held_back(node_work.ROW, GUEST_KEY, copy, storage.read_spec(GUEST_KEY, copy), attachment, "n1")
        for copy in (copy_a, copy_b)
    ]
    assert holds == [node_work.NODE_SOLVING, None], holds


def _a_duplicate(client, user, token) -> tuple[str, str, str, str]:
    """An account's dataflow with the agent attached to its node, and its
    duplicate: ``(the account's key, the dataflow, its duplicate, the
    agent's attachment)``."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    created = client.post("/api/projects", json={"name": "Mine", "spec": ONE_NODE, "outputs": []},
                          headers=_auth(token))
    assert created.status_code == 201, created.get_data(as_text=True)
    original = created.get_json()["id"]
    installed = client.post(f"/api/agents/projects/{original}/install", json={"coord": COORD}, headers=_auth(token))
    assert installed.status_code == 201, installed.get_data(as_text=True)
    attached = client.post(f"/api/agents/projects/{original}/attachments",
                           json={"coord": COORD, "target": {"kind": "node", "targetId": "n1"}},
                           headers=_auth(token))
    assert attached.status_code == 201, attached.get_data(as_text=True)
    duplicated = client.post(f"/api/projects/{original}/duplicate", headers=_auth(token))
    assert duplicated.status_code == 201, duplicated.get_data(as_text=True)
    return _user_dir_key(user), original, duplicated.get_json()["id"], attached.get_json()["attachmentId"]


def test_a_duplicate_lists_its_own_solve(client, user_and_token, tmp_curio):
    """Step 5.48: the agents' card of a duplicate lists the Solve its agent
    runs there, and the card of the dataflow it copies lists none."""
    user, token = user_and_token
    ukey, original, duplicate, attachment = _a_duplicate(client, user, token)
    agent_jobs.register_job(user_key=ukey, project_id=duplicate, attachment_id=attachment, kind="solve-node",
                            job_id="duplicate-solve")
    [mine] = _attachments(client, token, duplicate)
    [theirs] = _attachments(client, token, original)
    assert (mine["attachmentId"], theirs["attachmentId"]) == (attachment, attachment)
    assert (mine["liveJob"] or {}).get("executionId") == "duplicate-solve", mine["liveJob"]
    assert theirs["liveJob"] is None, theirs["liveJob"]


def test_a_duplicate_follows_its_own_solve_again(client, user_and_token, tmp_curio):
    """Step 5.48: a page of a duplicate that follows its agent's Solve again
    follows the duplicate's, though the dataflow it copies runs one of the
    same agent."""
    user, token = user_and_token
    ukey, original, duplicate, attachment = _a_duplicate(client, user, token)
    ended = agent_jobs.start_job(
        user_key=ukey, project_id=duplicate, attachment_id=attachment, kind="solve-node",
        job_id="duplicate-solve", events=iter([("node_result", {"nodeId": "n1"}), ("done", {})]),
    )
    ended.thread.join(10)
    assert not ended.live
    agent_jobs.register_job(user_key=ukey, project_id=original, attachment_id=attachment, kind="solve-node",
                            job_id="original-solve")
    followed = client.get(f"/api/agents/projects/{duplicate}/attachments/{attachment}/jobs/stream",
                          headers=_auth(token))
    text = followed.get_data(as_text=True)
    assert followed.status_code == 200, text
    assert '"executionId": "duplicate-solve"' in text and '"executionId": "original-solve"' not in text, text
