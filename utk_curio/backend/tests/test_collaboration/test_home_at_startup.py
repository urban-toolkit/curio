"""The home process's startup work, before the start's other backend
processes serve (``collaboration/owner_guard.before_the_others_serve``).

The launcher starts the others only once home answers, so during home's
startup work no other process listens, and a change sent to a dataflow's owner
would reach no one. So home owns every dataflow while it does that work:
putting back the agents every account has writes each dataflow here. When the
work is done, home writes and drops every doc it opened of a dataflow another
process owns, which that process opens itself once it serves: no dataflow has
a live doc in two processes. Then the dataflows are their owners' again.

Here alice's dataflow belongs to process 1 of 2. Its owner's tab typed in it
and the owner stopped before writing it, as a backend that stops leaves a
dataflow: the change is in its doc's log alone. Then this test's process is
the next start's home, process 0, with no other process listening.
"""

from __future__ import annotations

import copy
import errno
import socket

import pytest

from ._processes import as_process, owned_by
from ._support import make_project, make_user
from .test_dataflow_docs import SPEC, _code, _Room, _type

#: What the owner's tab typed before its process stopped.
TYPED = "# typed before the restart\n"


def _a_port_no_one_listens_on() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_alone_at_startup_home_writes_every_dataflow_then_keeps_no_doc_another_process_owns(doc_app, monkeypatch):
    from utk_curio.backend.app.projects import storage

    application, socketio = doc_app
    alice_user, session = make_user("alice")
    users, tokens = {"alice": alice_user}, {"alice": session.token}
    theirs = make_project(users["alice"], owned_by(1))
    room = _Room(application, socketio, users, tokens, theirs)
    storage.write_spec(room.owner_key, theirs, copy.deepcopy(SPEC))
    monkeypatch.setattr(room.docs, "_today", lambda: room.day)

    # Its owner, process 1, held its doc and stopped before writing the change.
    as_process(monkeypatch, 1)
    alice = room.tab("alice")
    synced = alice.sync()
    assert synced["ok"] is True, synced
    alice.edit(_type(TYPED))
    room.docs.reset_for_tests()
    assert _code(room.on_disk()["dataflow"]) == "x = 1\n", "the change was written; the test needs it in the log alone"

    # The next start's home process, with no other process listening yet.
    as_process(monkeypatch, 0)
    monkeypatch.setenv("CURIO_BACKEND_PORTS", f"{_a_port_no_one_listens_on()},{_a_port_no_one_listens_on()}")
    monkeypatch.setenv("CURIO_BACKEND_TOKEN", "the start's own secret")
    from utk_curio.backend.app.agents.application import lifecycle
    from utk_curio.backend.app.agents.repositories import project_agents
    from utk_curio.backend.app.collaboration import owner_guard

    owner_guard.reset_for_tests()
    defaults = lifecycle.default_agent_coords()
    assert defaults, "Curio ships no agent every account has"

    with application.test_request_context():
        with owner_guard.before_the_others_serve(True):
            owner_during = owner_guard.elsewhere(theirs)
            lifecycle.seed_default_agents(room.owner_key, users["alice"])
            open_during = room.docs._open_entry(theirs) is not None

    assert owner_during is None, "during its startup work home must own every dataflow: no other process listens"
    assert open_during, "the startup work read the dataflow through its doc, which held a change its file did not"
    assert room.docs._open_entry(theirs) is None, (
        "home kept a doc of a dataflow process 1 owns, which process 1 opens too once it serves"
    )
    on_disk = room.on_disk()
    missing = sorted(set(defaults) - set(project_agents.project_agents(on_disk)))
    assert missing == [], f"the agents every account has did not reach the dataflow: {missing}"
    assert _code(on_disk["dataflow"]) == TYPED + "x = 1\n", "home dropped the doc without writing what it held"
    assert "sent" not in owner_guard.counts(), "home sent a change to a process that does not listen yet"
    assert owner_guard.elsewhere(theirs) == 1, "after the startup work the dataflow is process 1's again"


@pytest.mark.parametrize("failing", ["write", "pointer"])
def test_home_writes_and_drops_each_doc_another_process_owns_though_one_cannot_be_written(
        doc_app, monkeypatch, failing):
    """Two of alice's dataflows belong to process 1, which held a change of
    each in their logs alone when it stopped. Home's startup work reads both
    through their docs. As the work ends, the first one's doc cannot be
    written, or its file is written and the write of the pointer after it
    fails, as on a full disk. Home writes and drops the second all the same,
    and drops the first too, its log holding its change, which process 1
    reads back once it serves: no doc of either stays in home, which
    process 1 opens too. Before, the first failure ended the hand-over: the
    second stayed in home's memory unwritten, a live doc in two processes
    once process 1 served. No tab syncs while home does its startup work,
    so no typing is under way to make a point here: a typing point the
    disk refuses as its doc closes is the stop's test,
    ``test_closing_every_doc_closes_each_though_ones_typing_point_cannot_reach_the_disk``."""
    from utk_curio.backend.app.collaboration import owner_guard
    from utk_curio.backend.app.projects import storage

    application, socketio = doc_app
    alice_user, session = make_user("alice")
    users, tokens = {"alice": alice_user}, {"alice": session.token}
    rooms = []
    for _dataflow in range(2):
        project_id = make_project(users["alice"], owned_by(1))
        room = _Room(application, socketio, users, tokens, project_id)
        storage.write_spec(room.owner_key, project_id, copy.deepcopy(SPEC))
        rooms.append(room)
    first, second = rooms
    docs = first.docs
    monkeypatch.setattr(docs, "_today", lambda: first.day)

    # Their owner, process 1, held both docs and stopped before writing them.
    as_process(monkeypatch, 1)
    for room in rooms:
        tab = room.tab("alice")
        assert tab.sync()["ok"] is True
        tab.edit(_type(TYPED))
    docs.reset_for_tests()

    # The next start's home process, whose startup work reads both.
    as_process(monkeypatch, 0)
    owner_guard.reset_for_tests()
    #: Whether the disk refuses the first doc's writes: through home's hand-over.
    full = [True]
    written: list = []
    if failing == "write":
        flush = docs._flush

        def fails(entry):
            if full[0] and entry.project_id == first.project_id:
                raise OSError(errno.ENOSPC, "No space left on device")
            return flush(entry)

        monkeypatch.setattr(docs, "_flush", fails)
    else:
        # Its file is written, and the write of the pointer after it fails.
        write_spec, write = storage.write_spec, docs._write_atomically

        def spec_written(user_key, project_id, spec):
            path = write_spec(user_key, project_id, spec)
            if project_id == first.project_id:
                written.append(path)
            return path

        def fails(path, data):
            if full[0] and written and path.name == docs.POINTER_FILE and path.parent == first.folder():
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            return write(path, data)

        monkeypatch.setattr(storage, "write_spec", spec_written)
        monkeypatch.setattr(docs, "_write_atomically", fails)

    with application.test_request_context():
        try:
            with owner_guard.before_the_others_serve(True):
                for room in rooms:
                    assert _code(room.live()["dataflow"]) == TYPED + "x = 1\n", "the read missed the log's change"
            stopped = None
        except OSError as exc:
            stopped = exc
    full[0] = False  # the disk takes writes again

    assert stopped is None and all(docs._open_entry(room.project_id) is None for room in rooms), (
        f"home's hand-over stopped at a doc it could not write: {stopped!r}"
    )
    if failing == "pointer":
        assert written, "home never wrote the first doc's file as it handed it over"
    assert _code(second.on_disk()["dataflow"]) == TYPED + "x = 1\n", "home dropped the second doc unwritten"
    as_process(monkeypatch, 1)  # process 1 serves, and reads the first back
    assert _code(first.live()["dataflow"]) == TYPED + "x = 1\n", "the first doc's change was lost in the hand-over"
