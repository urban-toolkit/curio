"""The server's Yjs doc of each open dataflow (``collaboration/dataflow_docs.py``).

Every test runs tabs that are each a pycrdt doc syncing over a Flask-SocketIO
test client (``_ydoc_client.py``), on an app as every backend starts, since
every backend serves Socket.IO. alice owns the dataflow, bob is an editor
she invited, and carol watches. Nothing here waits on a clock: the doc is
written when a test calls for it, at the times a test sets.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from ._support import NAMESPACE, connect, invite, join, make_project, make_user

#: alice's dataflow on disk: two nodes, a widget, an edge and a scenario, and
#: sections the server keeps beside the doc.
SPEC = {
    "dataflow": {
        "nodes": [
            {
                "id": "loader", "type": "curio.builtin/code", "x": 10, "y": 20,
                "content": "x = 1\n", "out": "DATAFRAME", "in": "DEFAULT", "goal": "",
                "metadata": {
                    "keywords": [],
                    "widgets": [{"name": "rows", "type": "number", "default": 5, "value": 5,
                                 "options": {"min": 1, "step": 1}}],
                },
            },
            {
                "id": "chart", "type": "curio.builtin/vega-lite", "x": 300, "y": 20,
                "content": "{}", "out": "DEFAULT", "in": "DATAFRAME", "goal": "",
                "metadata": {"keywords": []},
            },
        ],
        "edges": [{"id": "e1", "source": "loader", "target": "chart",
                   "sourceHandle": "out", "targetHandle": "in"}],
        "name": "Shared",
        "task": "",
        "timestamp": 1,
        "provenance_id": "Shared",
        "scenarios": [{"id": "s1", "name": "Base", "color": "#4477aa", "nodes": ["loader"],
                       "set": "set-s1", "context": [], "outcomes": ["chart"]}],
        "scenarioSets": [{"id": "set-s1", "name": "Shared"}],
        "agents": [{"agentId": "agent.curio.node-builder@1"}],
    },
    "nodeProvenance": {"loader": [{"id": "v1"}]},
}


#: What a backend that serves no Socket.IO fails with.
NO_SOCKETS = "the backend serves no Socket.IO"

#: The constants the canvas shares with the backend: the saved join's code and widgets.
REPO_CONTRACTS = Path(__file__).resolve().parents[3] / "frontend" / "urban-workflows" / "src" / "contracts"


class _Room:
    """alice's dataflow, with a way to open a tab of it for anyone."""

    def __init__(self, application, socketio, users, tokens, project_id):
        self.application = application
        self.socketio = socketio
        self.users = users
        self.tokens = tokens
        self.project_id = project_id
        self.owner_key = str(users["alice"].id)
        #: The day the doc's log files its changes under, which a test moves.
        self.day = "2026-10-28"

    @property
    def docs(self):
        """The doc server, imported where a test asks for it."""
        from utk_curio.backend.app.collaboration import dataflow_docs

        return dataflow_docs

    def socket(self, name: str):
        assert self.socketio is not None, NO_SOCKETS
        socket = connect(self.socketio, self.application, self.tokens[name])
        ack = join(socket, self.project_id)
        assert ack["ok"] is True, ack
        socket.get_received(namespace=NAMESPACE)
        return socket

    def tab(self, name: str):
        from ._ydoc_client import DocClient

        return DocClient(self.socket(name), self.project_id)

    def on_disk(self) -> dict:
        from utk_curio.backend.app.projects import storage

        return storage.read_spec(self.owner_key, self.project_id)

    def write_elsewhere(self, spec: dict) -> None:
        """Write the spec as a writer that is not the doc does."""
        from utk_curio.backend.app.projects import storage

        storage.write_spec(self.owner_key, self.project_id, spec)

    def revision(self) -> int:
        from utk_curio.backend.app.projects import storage

        return storage.spec_revision(self.owner_key, self.project_id)

    def folder(self):
        from utk_curio.backend.app.projects import storage

        return storage.project_dir(self.owner_key, self.project_id)

    def live(self) -> dict:
        return self.docs.read(self.owner_key, self.project_id)

    def logged(self, doc_id: str, day: str = None) -> list:
        """The updates of a day's segment of a doc's log, today's by default."""
        return self.docs.logged_updates(self.owner_key, self.project_id, doc_id, day or self.day)

    def pointer(self) -> dict:
        return json.loads((self.folder() / self.docs.POINTER_FILE).read_text(encoding="utf-8"))

    def server_doc(self):
        entry = self.docs._open_entry(self.project_id)
        assert entry is not None, "the server holds no doc of the dataflow"
        return entry


@pytest.fixture()
def room(doc_app, monkeypatch):
    application, socketio = doc_app
    from utk_curio.backend.app.projects import storage

    users, tokens = {}, {}
    for name in ("alice", "bob", "carol"):
        users[name], session = make_user(name)
        tokens[name] = session.token
    project_id = make_project(users["alice"])
    invite(project_id, users["alice"], users["bob"])
    storage.write_spec(str(users["alice"].id), project_id, SPEC)
    room = _Room(application, socketio, users, tokens, project_id)
    try:
        from utk_curio.backend.app.collaboration import dataflow_docs
    except ImportError:
        dataflow_docs = None  # each test fails at its own import or assertion
    if dataflow_docs is not None:
        monkeypatch.setattr(dataflow_docs, "_today", lambda: room.day)
    return room


def _type(text: str, *, at: int = 0, node: str = "loader"):
    """A change that types *text* into *node*'s code at *at* (-1: its end)."""

    def change(doc):
        from pycrdt import Map

        content = doc.get("nodes", type=Map)[node]["content"]
        content.insert(len(content) if at == -1 else at, text)

    return change


def _code(dataflow: dict, node: str = "loader") -> str:
    return next(n for n in dataflow["nodes"] if n["id"] == node)["content"]


def _imported_entries(room) -> int:
    """How many entries of the dataflow's earlier history its points hold,
    imported when its doc first opened (``collaboration/history.py``)."""
    from utk_curio.backend.app.collaboration import history

    return sum(len(point.get("notes") or []) for point in history.points(room.owner_key, room.project_id)
               if point["kind"] == "importedEntry")


def test_every_backend_serves_the_sockets(doc_app):
    """Collaboration has no switch: every backend starts Socket.IO, and a tab
    connects and joins."""
    from utk_curio.backend import config

    application, socketio = doc_app
    assert not hasattr(config, "ENABLE_COLLAB"), "collaboration has a switch again"
    assert socketio is not None, NO_SOCKETS
    user, session = make_user("alice")
    project_id = make_project(user)
    socket = connect(socketio, application, session.token)
    assert join(socket, project_id)["ok"] is True


def test_an_edit_a_widget_and_a_scenario_reach_the_other_tab(room):
    from utk_curio.backend.app.collaboration import doc_mapping

    alice, bob = room.tab("alice"), room.tab("bob")
    presence_only = room.socket("carol")  # joined the room, never syncs the doc
    assert alice.sync() == {"ok": True, "docId": alice.doc_id, "role": "owner"}
    assert bob.sync() == {"ok": True, "docId": alice.doc_id, "role": "editor"}

    def change(doc):
        from pycrdt import Map

        loader = doc.get("nodes", type=Map)["loader"]
        loader["content"].insert(0, "# shared\n")
        loader["widgets"]["rows"]["value"] = doc_mapping.encode(9)
        doc.get("scenarios", type=Map)["s1"]["name"] = doc_mapping.encode("Cool roofs")

    acks = alice.edit(change)
    assert len(acks) == 1 and acks[0]["ok"] is True, acks
    assert str(alice.doc.client_id) in acks[0]["kept"], "the ack names the clock the server kept"

    seen = bob.dataflow()
    loader = seen["nodes"][0]
    assert loader["content"] == "# shared\nx = 1\n"
    assert loader["metadata"]["widgets"] == [
        {"name": "rows", "type": "number", "default": 5, "options": {"min": 1, "step": 1}, "value": 9}
    ]
    assert seen["scenarios"] == [{"id": "s1", "name": "Cool roofs", "color": "#4477aa", "nodes": ["loader"],
                                   "set": "set-s1", "context": [], "outcomes": ["chart"]}]
    assert seen == alice.dataflow()
    assert room.live()["dataflow"] == {**seen, "agents": SPEC["dataflow"]["agents"]}, (
        "the server's doc holds what the tabs hold"
    )
    names = [event["name"] for event in presence_only.get_received(namespace=NAMESPACE)]
    assert "yjs" not in names, "a tab that never started a sync got the doc's traffic"


def test_a_late_joiner_gets_the_doc(room):
    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# first\n"))
    alice.edit(_type("# second\n", at=-1, node="chart"))

    carol = room.tab("carol")
    assert carol.sync() == {"ok": True, "docId": alice.doc_id, "role": "watcher"}
    assert carol.dataflow() == alice.dataflow()
    assert _code(carol.dataflow()) == "# first\nx = 1\n"
    assert _code(carol.dataflow(), "chart") == "{}# second\n"


def test_a_reload_from_disk_keeps_both_tabs_in_step_with_nothing_doubled(room):
    from ._ydoc_client import raw_order

    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()
    alice.edit(_type("# alice\n"))
    bob.pump()
    bob.edit(_type("# bob\n", at=-1))
    alice.pump()
    before = alice.dataflow()
    assert bob.dataflow() == before
    doc_id = alice.doc_id
    assert "# alice" not in _code(room.on_disk()["dataflow"]), (
        "the spec was written: the reload would not be from the doc's files"
    )

    room.docs.reset_for_tests()  # the backend stopped; what it kept is on disk
    for tab in (alice, bob):
        ack = tab.sync()
        assert ack["ok"] is True and ack["docId"] == doc_id, ack
    assert room.server_doc().doc_id == doc_id
    assert alice.dataflow() == bob.dataflow() == before

    bob.edit(_type("# again\n"))
    after = alice.dataflow()
    assert after == bob.dataflow()
    code = _code(after)
    assert code == "# again\n# alice\nx = 1\n# bob\n", code
    for doc in (alice.doc, bob.doc, room.server_doc().doc):
        assert raw_order(doc, "nodeOrder") == ["loader", "chart"]
        assert raw_order(doc, "edgeOrder") == ["e1"]
        assert raw_order(doc, "scenarioOrder") == ["s1"]


def test_a_doc_out_of_memory_opens_again_as_the_same_doc(room):
    """A minute after its last tab a doc leaves memory, written first; the tab
    that comes back gets the same doc, nothing doubled."""
    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# kept\n"))
    doc_id = alice.doc_id
    alice.socket.disconnect(namespace=NAMESPACE)
    closed = room.docs.close(room.project_id)
    assert closed is True
    assert not room.docs.is_open(room.project_id)
    assert _code(room.on_disk()["dataflow"]) == "# kept\nx = 1\n", "a doc leaves memory written"

    alice.socket = room.socket("alice")
    assert alice.sync()["docId"] == doc_id
    assert _code(alice.dataflow()) == "# kept\nx = 1\n"


def test_a_doc_whose_state_is_lost_is_built_anew_with_a_new_log_and_the_old_one_stays(room):
    """A doc built anew from Trill gets a new id and a new log, a tab holding
    the old doc reloads, and the old log still rebuilds the old doc."""
    from ._ydoc_client import DocClient

    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# kept\n"))
    assert room.docs.flush(room.project_id) is True
    old, day = alice.doc_id, room.docs._today()
    (room.folder() / room.docs.POINTER_FILE).unlink()  # the doc's state is lost
    room.docs.reset_for_tests()

    refused = alice.sync()
    assert refused["ok"] is False and refused["error"] == "reload", refused
    new = refused["docId"]
    assert new != old and room.pointer()["doc"] == new

    fresh = DocClient(alice.socket, room.project_id)
    assert fresh.sync()["docId"] == new
    assert _code(fresh.dataflow()) == "# kept\nx = 1\n", "the doc built anew lost the written code"
    assert room.docs.segments(room.owner_key, room.project_id, new) == [day]
    assert room.docs.segments(room.owner_key, room.project_id, old) == [day], "the old log went"
    old_doc = room.docs.rebuilt(room.owner_key, room.project_id, old, day)
    from utk_curio.backend.app.collaboration import doc_mapping

    assert _code(doc_mapping.doc_to_dataflow(old_doc)) == "# kept\nx = 1\n", "the old log does not read"


def test_a_watchers_update_is_dropped(room):
    from pycrdt import create_sync_message, handle_sync_message

    from utk_curio.backend.app.collaboration.events import READ_ONLY_REFUSAL

    alice, carol = room.tab("alice"), room.tab("carol")
    alice.sync()
    assert carol.sync()["role"] == "watcher"
    assert carol.answers == [], "the server asked a watcher for its changes"

    acks = carol.edit(_type("# carol\n"))
    assert acks == [{"ok": False, "error": "read_only", "message": READ_ONLY_REFUSAL}]
    # Its step 2, all it holds, is dropped too.
    step2 = handle_sync_message(create_sync_message(alice.doc)[1:], carol.doc)
    assert carol.send(step2)["error"] == "read_only"

    assert "# carol" not in _code(alice.dataflow())
    assert "# carol" not in _code(room.live()["dataflow"])
    assert room.logged(alice.doc_id) == [], "a watcher's change reached the log"


def test_an_editor_taken_off_the_list_has_their_next_update_dropped(room):
    from utk_curio.backend.app.projects import access

    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()
    assert bob.edit(_type("# one\n"))[0]["ok"] is True

    access.remove_editor(room.users["alice"], room.project_id, room.users["bob"].id)

    assert bob.edit(_type("# two\n"))[0]["error"] == "read_only"
    code = _code(alice.dataflow())
    assert "# one" in code and "# two" not in code


def test_awareness_is_named_by_the_server_and_a_watchers_carries_no_edits(room):
    alice, bob, carol = room.tab("alice"), room.tab("bob"), room.tab("carol")
    for tab in (alice, bob, carol):
        tab.sync()
    assert alice.set_presence({
        "user": {"name": "Mallory", "username": "mallory"},
        "pointer": {"x": 1, "y": 2},
        "drag": {"node": "loader", "x": 5, "y": 6},
    }) == {"ok": True}
    assert carol.set_presence({
        "pointer": {"x": 3, "y": 4},
        "selection": {"node": "loader", "anchor": 0, "head": 1},
        "drag": {"node": "chart", "x": 7, "y": 8},
    }) == {"ok": True}

    seen = bob.others()
    by_alice, by_carol = seen[alice.doc.client_id], seen[carol.doc.client_id]
    assert by_alice["user"]["username"] == "alice" and by_alice["user"]["role"] == "owner"
    assert by_alice["user"]["participant_id"], "a state names its participant"
    assert by_alice["drag"] == {"node": "loader", "x": 5, "y": 6}, "an editor's drag shows live"
    assert by_carol == {
        "pointer": {"x": 3, "y": 4},
        "selection": {"node": "loader", "anchor": 0, "head": 1},
        "user": {**by_carol["user"], "username": "carol", "role": "watcher"},
    }, "a watcher's state keeps its presence and no edit"

    # A tab that starts later gets everyone's states, whole.
    later = room.tab("bob")
    later.sync()
    assert later.others() == {client: state for client, state in seen.items()}


def test_awareness_clears_on_disconnect(room):
    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()
    alice.set_presence({"pointer": {"x": 1, "y": 1}})
    assert alice.doc.client_id in bob.others()

    alice.socket.disconnect(namespace=NAMESPACE)

    assert alice.doc.client_id not in bob.others(), "the others still see a tab that left"
    assert alice.doc.client_id not in room.server_doc().awareness.states


def test_a_tab_cannot_set_another_accounts_awareness(room):
    from pycrdt import Encoder, create_awareness_message

    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()
    alice.set_presence({"pointer": {"x": 1, "y": 1}})

    forged = Encoder()
    forged.write_var_uint(1)
    forged.write_var_uint(alice.doc.client_id)
    forged.write_var_uint(99)
    forged.write_var_string(json.dumps({"pointer": {"x": 9, "y": 9}}))
    assert bob.send(create_awareness_message(forged.to_bytes())) == {"ok": True}

    assert room.server_doc().awareness.states[alice.doc.client_id]["pointer"] == {"x": 1, "y": 1}
    assert alice.others() == {}, "bob's forged state reached alice"


def test_the_doc_is_written_after_a_second_with_no_change_or_every_ten_seconds(room, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(room.docs, "_clock", lambda: now[0])
    alice = room.tab("alice")
    alice.sync()
    start = room.revision()

    alice.edit(_type("a"))
    now[0] = 100.5
    room.docs.flush_due()
    assert room.revision() == start, "written before a second with no change"
    now[0] = 101.0
    room.docs.flush_due()
    assert room.revision() == start + 1, "not written a second after the last change"
    logged = room.logged(alice.doc_id)
    assert len(logged) == 1, "a write of the spec emptied the log, or the change never reached it"
    folded = room.pointer()["folded"]
    assert folded["segment"] == room.docs._today() and folded["offset"] > 0, folded

    # Steady typing, a change every half second from 101.5: written once, ten
    # seconds after the first change it holds.
    written_at = []
    for step in range(1, 22):
        now[0] = 101.0 + step * 0.5
        alice.edit(_type("b", at=-1))
        before = room.revision()
        room.docs.flush_due()
        if room.revision() != before:
            written_at.append(now[0])
    assert written_at == [111.5], written_at

    on_disk = room.on_disk()
    assert _code(on_disk["dataflow"]) == "ax = 1\n" + "b" * 21
    assert on_disk["dataflow"]["agents"] == SPEC["dataflow"]["agents"], "the doc dropped the agents"
    assert _imported_entries(room) == len(SPEC["nodeProvenance"]["loader"]), "the doc dropped the history"


def test_a_read_of_an_open_dataflow_is_its_doc(room):
    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# live\n"))
    assert _code(room.on_disk()["dataflow"]) == "x = 1\n", "the spec was written already"

    live = room.live()
    assert _code(live["dataflow"]) == "# live\nx = 1\n"
    assert _imported_entries(room) == len(SPEC["nodeProvenance"]["loader"]), "the history is not the dataflow's"
    assert live["dataflow"]["agents"] == SPEC["dataflow"]["agents"]

    room.docs.reset_for_tests()  # stopped before the spec was written
    assert _code(room.live()["dataflow"]) == "# live\nx = 1\n", "a read missed what the log holds"


def _written_elsewhere(room) -> None:
    """A writer that is not the doc renames the dataflow and adds a node."""
    spec = room.on_disk()
    spec["dataflow"]["name"] = "Saved elsewhere"
    spec["dataflow"]["nodes"].append({"id": "extra", "type": "curio.builtin/code", "x": 0, "y": 0,
                                      "content": "y = 2\n", "out": "DEFAULT", "in": "DEFAULT", "goal": ""})
    room.write_elsewhere(spec)


def test_a_spec_written_outside_an_open_doc_becomes_a_transaction_on_it(room):
    """The write's changes join the doc, which keeps its own, under the same
    id; every tab gets them, and the next write of the spec holds both."""
    alice = room.tab("alice")
    alice.sync()
    doc_id = alice.doc_id
    alice.edit(_type("# doc\n"))
    _written_elsewhere(room)

    assert room.docs.flush(room.project_id) is True
    on_disk = room.on_disk()["dataflow"]
    assert on_disk["name"] == "Saved elsewhere" and _code(on_disk) == "# doc\nx = 1\n"
    assert [node["id"] for node in on_disk["nodes"]] == ["loader", "chart", "extra"]
    seen = alice.dataflow()
    assert seen["name"] == "Saved elsewhere" and _code(seen, "extra") == "y = 2\n", (
        "the tab did not get the outside write's changes"
    )
    assert room.docs.doc_id_of(room.project_id) == doc_id, "the outside write made a new doc"
    assert len(room.logged(doc_id)) == 2, "the outside write's change is not in the log"


def test_a_spec_written_while_the_doc_was_closed_is_carried_in_when_it_opens(room):
    """A doc whose spec was written outside it while it was closed opens as the
    same doc, the write's changes carried in, so a tab holding it reloads
    nothing."""
    alice = room.tab("alice")
    alice.sync()
    doc_id = alice.doc_id
    alice.edit(_type("# doc\n"))
    room.docs.reset_for_tests()  # stopped before the spec was written
    _written_elsewhere(room)

    ack = alice.sync()
    assert ack["ok"] is True and ack["docId"] == doc_id, ack
    seen = alice.dataflow()
    assert seen["name"] == "Saved elsewhere" and _code(seen) == "# doc\nx = 1\n"
    assert [node["id"] for node in seen["nodes"]] == ["loader", "chart", "extra"]
    assert room.docs.flush(room.project_id) is True
    assert _code(room.on_disk()["dataflow"]) == "# doc\nx = 1\n", "the doc's own change was lost"


def test_the_log_keeps_every_change_in_a_segment_a_day(room):
    """A write of the spec ends nothing; the first change of a new day starts a
    segment whose checkpoint is the doc's state before it, and a reload from
    disk reads every segment's day."""
    from utk_curio.backend.app.collaboration import doc_mapping

    alice = room.tab("alice")
    alice.sync()
    doc_id, first = alice.doc_id, room.day
    alice.edit(_type("# one\n"))
    assert room.docs.flush(room.project_id) is True
    alice.edit(_type("# two\n"))
    assert len(room.logged(doc_id)) == 2, "a write of the spec emptied the log"
    end_of_first_day = alice.dataflow()

    room.day = "2026-10-29"
    alice.edit(_type("# three\n"))
    assert room.docs.segments(room.owner_key, room.project_id, doc_id) == [first, room.day]
    assert len(room.logged(doc_id, first)) == 2 and len(room.logged(doc_id)) == 1
    checkpoint = room.docs.rebuilt(room.owner_key, room.project_id, doc_id, room.day, upto=0)
    assert doc_mapping.doc_to_dataflow(checkpoint) == end_of_first_day, (
        "the new day's checkpoint is not the doc as the day before ended"
    )
    assert room.pointer()["segment"] == room.day

    room.docs.reset_for_tests()
    ack = alice.sync()
    assert ack["ok"] is True and ack["docId"] == doc_id
    assert _code(room.live()["dataflow"]) == "# three\n# two\n# one\nx = 1\n"


def test_text_deleted_before_a_tab_joins_never_reaches_it_and_stays_in_the_log(room):
    """The doc keeps garbage collection on: a tab that joins gets no deleted
    text, while the log, the dataflow's history, keeps what was typed."""
    alice = room.tab("alice")
    alice.sync()
    secret = "api-key-0d9f2e"
    alice.edit(_type(secret))

    def delete(doc):
        from pycrdt import Map

        del doc.get("nodes", type=Map)["loader"]["content"][0:len(secret)]

    alice.edit(delete)
    later = room.tab("carol")
    later.sync()
    assert _code(later.dataflow()) == "x = 1\n"
    assert secret.encode() not in later.doc.get_update(), "a tab that joined got the deleted text"
    assert any(secret.encode() in update for update in room.logged(alice.doc_id)), (
        "the log does not hold what was typed"
    )


def test_a_doc_grown_too_large_is_built_anew_with_a_new_log(room, monkeypatch):
    """A doc no tab holds, grown many times a doc built anew, opens built anew:
    a new id and a new log, the old log kept."""
    from ._ydoc_client import DocClient

    monkeypatch.setattr(room.docs, "REBUILD_FLOOR_BYTES", 0)
    monkeypatch.setattr(room.docs, "GROWN_TOO_LARGE", 1.5)
    socket = room.socket("alice")
    old = None
    # Forty sessions, each a tab of its own and so a Yjs client of its own,
    # each typing a line and taking it out: the doc grows, its Trill does not.
    for session in range(40):
        tab = DocClient(socket, room.project_id)
        assert tab.sync()["ok"] is True
        old = old or tab.doc_id
        line = f"# session {session}\n"
        tab.edit(_type(line))

        def taken_out(doc, line=line):
            from pycrdt import Map

            del doc.get("nodes", type=Map)["loader"]["content"][0:len(line)]

        tab.edit(taken_out)
    socket.disconnect(namespace=NAMESPACE)
    closed = room.docs.close(room.project_id)
    assert closed is True

    fresh = room.tab("alice")
    ack = fresh.sync()
    assert ack["ok"] is True and ack["docId"] != old, "the grown doc was not built anew"
    assert _code(fresh.dataflow()) == "x = 1\n"
    assert room.pointer()["doc"] == ack["docId"]
    assert room.docs.segments(room.owner_key, room.project_id, old) == [room.day], "the old log went"


def test_a_doc_hands_over_no_history_and_a_spec_that_held_its_history_keeps_it(room, monkeypatch):
    """A spec saved before the history moved beside it still holds the
    history. The doc writes its dataflow and leaves the history out, so no
    write of the doc reads the history, and the dataflow's first open keeps
    every version, as its points (``collaboration/history.py``)."""
    from utk_curio.backend.app.projects import storage

    storage.drop_history(room.owner_key, room.project_id)
    marker = "history-entry-5c1e"
    legacy = dict(SPEC, nodeProvenance={"loader": [{"id": marker}]},
                  dataflowProvenance={"latest": marker, "versions": {marker: {"dataflow": {}}}})
    (room.folder() / storage.SPEC_FILE).write_text(json.dumps(legacy), encoding="utf-8")
    handed = []
    write_spec = storage.write_spec

    def recorded(user_key, project_id, spec):
        handed.append(sorted(spec))
        return write_spec(user_key, project_id, spec)

    monkeypatch.setattr(storage, "write_spec", recorded)
    alice, carol = room.tab("alice"), room.tab("carol")
    alice.sync()
    carol.sync()
    # The history never enters the doc, so no tab, a watcher's included, gets it.
    for tab in (alice, carol):
        assert marker.encode() not in tab.doc.get_update(), "the doc holds the dataflow's history"
    alice.edit(_type("# doc\n"))
    assert room.docs.flush(room.project_id) is True

    assert handed and not set(handed[-1]) & set(storage.HISTORY_KEYS), (
        f"the doc handed write_spec the history: {handed}"
    )
    on_disk = room.on_disk()
    assert _code(on_disk["dataflow"]) == "# doc\nx = 1\n"
    from utk_curio.backend.app.collaboration import history

    points = history.points(room.owner_key, room.project_id)
    assert [p["id"] for p in points if p["kind"] == "imported"] == [marker], "the doc's write erased the history"
    assert _imported_entries(room) == len(legacy["nodeProvenance"]["loader"])


def test_a_doc_message_needs_a_join_a_started_sync_and_frames_that_read(room):
    from pycrdt import create_update_message

    from ._ydoc_client import DocClient

    assert room.socketio is not None, NO_SOCKETS
    stranger = connect(room.socketio, room.application, room.tokens["carol"])
    assert DocClient(stranger, room.project_id).sync()["error"] == "not_joined"

    alice = room.tab("alice")
    assert alice.send(create_update_message(b"\x00\x00"))["error"] == "not_synced"
    alice.sync()
    for frame in (b"\x07\x01", b"\x00", b"\x00\x02", b"\x01", create_update_message(b"\x01\x02\x03")):
        assert alice.send(frame)["error"] == "invalid_message", frame
    assert alice.edit(_type("# still fine\n"))[0]["ok"] is True


# ---------------------------------------------------------------------------
# The merge rule for a connection to a removed node
# ---------------------------------------------------------------------------

#: alice's new connection, from the loader to the chart.
NEW_EDGE = {"id": "e2", "source": "loader", "target": "chart", "sourceHandle": "out", "targetHandle": "in_1"}


def _connect_to_chart(doc):
    from pycrdt import Array, Map

    from utk_curio.backend.app.collaboration import doc_mapping

    doc.get("edges", type=Map)["e2"] = doc_mapping.encode(NEW_EDGE)
    doc.get("edgeOrder", type=Array).append("e2")


def _remove_chart(doc):
    from pycrdt import Map

    del doc.get("nodes", type=Map)["chart"]
    del doc.get("edges", type=Map)["e1"]


def _dropped(tab) -> list:
    tab.pump()
    return [event["args"][0] for event in tab.events if event["name"] == "connection_dropped"]


def test_a_connection_drawn_to_a_node_removed_meanwhile_is_dropped_and_its_drawer_told(room):
    """bob removes the chart; alice, who has not seen that yet, connects the
    loader to it. The connection points nowhere once both changes merge: the
    server takes it out for every tab and tells alice who removed the node."""
    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()

    assert bob.edit(_remove_chart)[0]["ok"] is True
    assert alice.edit(_connect_to_chart)[0]["ok"] is True

    for tab in (alice, bob):
        seen = tab.dataflow()
        assert [node["id"] for node in seen["nodes"]] == ["loader"]
        assert seen["edges"] == [], "a connection to a removed node was kept"
    assert room.live()["dataflow"]["edges"] == []
    [notice] = _dropped(alice)
    assert notice["edgeIds"] == ["e2"] and notice["projectId"] == room.project_id
    assert notice["by"]["username"] == "bob" and notice["by"]["name"] == "Bob"
    assert _dropped(bob) == [], "the tab that removed the node was told of a connection it never drew"


def test_a_node_removed_after_a_connection_to_it_was_drawn_drops_it_too(room):
    """The other order: alice's connection lands first, then bob, who has not
    seen it, removes the chart and the one connection he knew of."""
    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()

    assert alice.edit(_connect_to_chart)[0]["ok"] is True
    assert bob.edit(_remove_chart)[0]["ok"] is True

    for tab in (alice, bob):
        assert tab.dataflow()["edges"] == []
    [notice] = _dropped(alice)
    assert notice["edgeIds"] == ["e2"] and notice["by"]["username"] == "bob"
    assert _dropped(bob) == []


def _take_out_new_edge(doc):
    """bob's canvas, which cannot draw a connection to a node that is gone,
    takes his new one out of his doc: its entry and its place in the order."""
    from pycrdt import Array, Map

    del doc.get("edges", type=Map)["e2"]
    order = doc.get("edgeOrder", type=Array)
    for index in reversed(range(len(order))):
        if order[index] == "e2":
            del order[index]


def _remove_chart_and_new_edge(doc):
    _remove_chart(doc)
    _take_out_new_edge(doc)


def _sent_with_a_change_in_one_batch(room, monkeypatch, tab, change) -> list:
    """Make *change* in *tab* and send it with what the tab holds unsent,
    each change its own update, while a change of ana's, a second tab of
    alice's, holds the doc's turn: they wait for its thread and land in one
    batch, one transaction. Their acks."""
    from .test_doc_batches import QUEUED_S, _Burst, _sender

    ana = room.tab("alice")
    ana.sync()
    burst = _Burst(room, monkeypatch)
    answers: dict = {}
    held = burst.hold(_sender(ana, _type("# ana\n"), answers, "ana"))
    try:
        sender = threading.Thread(target=_sender(tab, change, answers, "tab"))
        sender.start()
        sender.join(QUEUED_S)
        assert not sender.is_alive(), "the tab's changes waited for the change that held the doc"
    finally:
        burst.let_go(held)
    assert _dropped(ana) == [], "a tab that drew no connection was told of one"
    return answers["tab"]


def _drawn_unsent(tab) -> None:
    """*tab* connects the loader to the chart, and has not sent it yet."""
    with tab.doc.transaction():
        _connect_to_chart(tab.doc)


def test_a_connection_its_drawer_took_out_again_in_the_same_batch_still_tells_the_drawer(room, monkeypatch):
    """alice removes the chart while bob, who has not seen that yet, connects
    the loader to it. Then bob's tab takes alice's change, and his canvas takes
    his connection out again, as it cannot draw one to a node that is gone.
    Both of bob's changes reach the server while a change of another tab holds
    the doc's turn, so they land in one batch: one transaction that draws the
    connection and takes it out, which leaves the doc as it was. bob is told
    who removed the node all the same (CI run 41957489769, whose e2e of this
    held bob's changes on their way and released them at once)."""
    from pycrdt import Map

    from .test_doc_batches import QUEUED

    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()
    assert alice.edit(_remove_chart)[0]["ok"] is True
    _drawn_unsent(bob)
    bob.pump()
    assert "e2" in frozenset(bob.doc.get("edges", type=Map).keys()), "bob's tab lost his connection on its own"

    acks = _sent_with_a_change_in_one_batch(room, monkeypatch, bob, _take_out_new_edge)

    assert acks == [QUEUED, QUEUED], f"bob's two changes did not both wait for one batch: {acks}"
    for tab in (alice, bob):
        assert tab.dataflow()["edges"] == []
    assert room.live()["dataflow"]["edges"] == []
    notices = _dropped(bob)
    assert len(notices) == 1, (
        "the connection bob drew to the chart alice removed was not kept, and bob was never told why: "
        f"{notices}"
    )
    assert notices[0]["edgeIds"] == ["e2"] and notices[0]["projectId"] == room.project_id
    assert notices[0]["by"]["username"] == "alice" and notices[0]["by"]["name"] == "Alice"
    assert _dropped(alice) == [], "the tab that removed the node was told of a connection it never drew"


def test_a_connection_its_drawer_took_out_with_the_node_he_removed_in_the_same_batch_tells_no_one(room, monkeypatch):
    """bob connects the loader to the chart, then removes the chart himself,
    with its connections, and both changes land in one batch: the connection
    was his to take out, so no one is told anything."""
    from .test_doc_batches import QUEUED

    alice, bob = room.tab("alice"), room.tab("bob")
    alice.sync()
    bob.sync()
    _drawn_unsent(bob)

    acks = _sent_with_a_change_in_one_batch(room, monkeypatch, bob, _remove_chart_and_new_edge)

    assert acks == [QUEUED, QUEUED], f"bob's two changes did not both wait for one batch: {acks}"
    for tab in (alice, bob):
        seen = tab.dataflow()
        assert [node["id"] for node in seen["nodes"]] == ["loader"]
        assert seen["edges"] == []
    assert _dropped(bob) == [], "bob was told of a connection he took out with the node he removed"
    assert _dropped(alice) == []


#: A Spatial Join as one saved before its join was code: no code, its settings
#: at metadata.spatialJoin.
SAVED_JOIN = {
    "id": "join", "type": "curio.builtin/spatial-join", "x": 600, "y": 20, "content": "",
    "out": "DEFAULT", "in": "DEFAULT", "goal": "",
    "metadata": {"keywords": [], "spatialJoin": {"predicate": "within"}},
}


def test_a_doc_kept_from_before_the_join_had_code_opens_built_anew_with_its_code_and_widgets(room, monkeypatch):
    """A doc its log kept from a Curio that read a Spatial Join as it was saved,
    with no code, opens built anew from its dataflow with the join's code and
    its setting in its widget, as a read of the spec file gives it: a new id
    and a new log, the old log kept. The doc the tabs edit then holds the code."""
    from utk_curio.backend.app.projects import saved_joins

    converted_spec, converted_dataflow = saved_joins.converted_spec, saved_joins.converted_dataflow
    # The Curio that made the doc read the join as it was saved.
    monkeypatch.setattr(saved_joins, "converted_spec", lambda spec: spec)
    monkeypatch.setattr(saved_joins, "converted_dataflow", lambda dataflow: dataflow)
    room.write_elsewhere({**SPEC, "dataflow": {**SPEC["dataflow"], "nodes": SPEC["dataflow"]["nodes"] + [SAVED_JOIN]}})
    socket = room.socket("alice")
    from ._ydoc_client import DocClient

    before = DocClient(socket, room.project_id)
    synced = before.sync()
    assert synced["ok"] is True
    old = before.doc_id
    assert _code(before.dataflow(), "join") == "", "the doc was not made as the old Curio made it"
    socket.disconnect(namespace=NAMESPACE)
    closed = room.docs.close(room.project_id)
    assert closed is True

    # This Curio reads it converted.
    monkeypatch.setattr(saved_joins, "converted_spec", converted_spec)
    monkeypatch.setattr(saved_joins, "converted_dataflow", converted_dataflow)
    fresh = room.tab("alice")
    ack = fresh.sync()
    assert ack["ok"] is True and ack["docId"] != old, "the kept doc was not built anew"
    shared = json.loads((REPO_CONTRACTS / "savedSpatialJoin.json").read_text(encoding="utf-8"))
    join = next(node for node in fresh.dataflow()["nodes"] if node["id"] == "join")
    assert join["content"] == shared["code"]
    assert join["metadata"] == {
        "keywords": [],
        "widgets": [{**shared["widgets"][0], "value": "within"}, shared["widgets"][1]],
    }
    assert _code(fresh.dataflow()) == "x = 1\n", "the other nodes changed"
    assert room.pointer()["doc"] == ack["docId"]
    assert room.docs.segments(room.owner_key, room.project_id, old) == [room.day], "the old log went"


def test_a_read_of_another_processs_doc_kept_from_before_reads_the_join_converted(room, monkeypatch):
    """A read that replays a doc's log into a doc of its own, as a process
    that does not own the dataflow reads it, reads a join a doc kept from
    before holds with its code and widgets (``_read_with``)."""
    from utk_curio.backend.app.collaboration import doc_mapping
    from utk_curio.backend.app.projects import saved_joins

    doc = doc_mapping.new_doc()
    doc_mapping.dataflow_to_doc({**SPEC["dataflow"], "nodes": [SAVED_JOIN]}, doc, doc_id="kept")
    read = room.docs._read_with(dict(SPEC), doc)
    join = read["dataflow"]["nodes"][0]
    assert join == saved_joins.converted_node(SAVED_JOIN)
    assert join["content"] != "" and "spatialJoin" not in join["metadata"]


def test_a_tab_that_leaves_a_dataflow_whose_folder_went_is_no_tab_of_it_any_more(room, monkeypatch):
    """A tab that typed in a dataflow whose folder goes as the tab leaves (the
    dataflow deleted, or a test's reset) leaves it all the same: its typing
    cannot become a point of the history, but the doc no longer counts the
    tab, nor holds its presence, and the room no longer holds the person. The
    history's error ended the leave before it took the tab out, and the doc
    and the room kept the tab for good."""
    import errno
    import os
    import shutil

    from utk_curio.backend.app.collaboration import history, room_state
    from utk_curio.backend.app.projects import storage

    alice = room.tab("alice")
    alice.sync()
    alice.edit(_type("# typing\n"))
    assert alice.set_presence({"pointer": {"x": 1, "y": 1, "t": 1}}) == {"ok": True}
    entry = room.server_doc()
    assert alice.doc.client_id in entry.awareness.states
    kept = history._kept(entry)
    assert kept is not None and kept.typing, "no typing of hers is under way"
    people = room_state.room_for(room.project_id)
    hers = room.users["alice"].id
    assert any(user["user_id"] == hers for user in room_state.users_in(people))
    shutil.rmtree(room.folder())

    def gone_at_its_lock(user_key, project_id):
        # The folder went between the history's look for it and its lock: a
        # delete or a reset that runs while the tab leaves.
        lock = storage.project_dir(user_key, project_id) / ".history.lock"
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(lock))

    monkeypatch.setattr(storage, "history_sections", gone_at_its_lock)

    alice.socket.disconnect(namespace=NAMESPACE)

    assert not room.docs.has_tabs(room.project_id), "the tab that left is still a tab of the doc"
    assert alice.doc.client_id not in entry.awareness.states, "the presence of the tab that left stayed"
    assert all(user["user_id"] != hers for user in room_state.users_in(people)), "the room still holds her"


# ---------------------------------------------------------------------------
# A change the log does not take is held nowhere
# ---------------------------------------------------------------------------

def _as_logged(room, doc_id: str) -> dict:
    """The dataflow as the doc's log holds it today: what the doc's next open
    replays."""
    from utk_curio.backend.app.collaboration import doc_mapping

    return doc_mapping.doc_to_dataflow(room.docs.rebuilt(room.owner_key, room.project_id, doc_id, room.day))


def test_a_change_its_log_cannot_take_is_held_nowhere_and_its_new_sync_keeps_it(room, monkeypatch):
    """alice's change is applied, and its log write fails, as on a full disk.
    The doc takes it back out: no write of the spec holds it, no other tab
    gets it, and her tab is told it was not applied, which a new sync carries
    it again for. The doc's other tabs stay its tabs, carol's presence with
    them. Once the log takes writes again, her new sync keeps it, in the log
    and the spec, and the doc opens again with it. Before, the doc kept the
    change, sent it to every tab and wrote it to the spec, and its next open,
    replaying a log without it, wrote the spec again without it."""
    from ._support import log_fails

    alice, bob, carol = room.tab("alice"), room.tab("bob"), room.tab("carol")
    for tab in (alice, bob, carol):
        assert tab.sync()["ok"] is True
    doc_id = alice.doc_id
    assert carol.set_presence({"pointer": {"x": 4, "y": 2}}) == {"ok": True}
    failed = log_fails(monkeypatch, room.docs)

    acks = alice.edit(_type("# not kept\n"))

    assert failed, "the change never reached the log's write"
    room.docs.flush(room.project_id)  # the write a second with no change makes
    assert _code(_as_logged(room, doc_id)) == "x = 1\n"
    assert _code(room.on_disk()["dataflow"]) == "x = 1\n", "the spec holds a change its log does not"
    assert _code(room.live()["dataflow"]) == "x = 1\n", "the server's doc holds a change its log does not"
    assert _code(bob.dataflow()) == "x = 1\n", "another tab got a change the log does not hold"
    assert _code(carol.dataflow()) == "x = 1\n", "the watcher got a change the log does not hold"
    assert acks == [{"ok": False, "error": "not_applied"}], acks
    assert room.docs.has_tabs(room.project_id), "the doc's tabs are its tabs no more"
    assert room.server_doc().awareness.states.get(carol.doc.client_id, {}).get("pointer") == {"x": 4, "y": 2}, (
        "carol's presence went with the change"
    )
    assert bob.edit(_type("# bob\n", at=-1))[0]["ok"] is True
    assert _code(carol.dataflow()) == "x = 1\n# bob\n", "the watcher no longer gets the doc's changes"

    # The log takes writes again: alice's new sync carries her change.
    assert alice.sync()["ok"] is True
    assert alice.answers[-1][1].get("ok") is True, alice.answers[-1]
    assert _code(carol.dataflow()) == "# not kept\nx = 1\n# bob\n"
    assert room.docs.flush(room.project_id) is True
    assert _code(_as_logged(room, doc_id)) == "# not kept\nx = 1\n# bob\n"
    assert _code(room.on_disk()["dataflow"]) == "# not kept\nx = 1\n# bob\n"
    room.docs.reset_for_tests()  # the backend stopped: the doc opens again from its files
    assert carol.sync()["ok"] is True
    assert _code(room.live()["dataflow"]) == "# not kept\nx = 1\n# bob\n"


def test_a_change_whose_batch_fails_before_its_log_write_is_held_nowhere(room, monkeypatch):
    """alice's change is applied, and its batch fails before the log took it:
    the rule for a connection to a removed node raises. The doc takes the
    change back out, bob gets none of it, and her tab is told it was not
    applied; her new sync keeps it. Before, the doc kept it unlogged, and her
    tab was told the door refused it, whose new sync found nothing to carry:
    she read it kept, though no log held it."""
    alice, bob = room.tab("alice"), room.tab("bob")
    for tab in (alice, bob):
        assert tab.sync()["ok"] is True
    doc_id = alice.doc_id
    rule = room.docs._drop_dangling_connections
    calls: list = []

    def failing(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError("the rule failed")
        return rule(*args, **kwargs)

    monkeypatch.setattr(room.docs, "_drop_dangling_connections", failing)

    acks = alice.edit(_type("# not kept\n"))

    assert calls, "the batch never reached the rule"
    assert _code(room.live()["dataflow"]) == "x = 1\n", "the server's doc holds a change its log does not"
    assert _code(_as_logged(room, doc_id)) == "x = 1\n"
    assert _code(bob.dataflow()) == "x = 1\n", "bob got a change the log does not hold"
    assert acks == [{"ok": False, "error": "not_applied"}], acks

    assert alice.sync()["ok"] is True
    assert alice.answers[-1][1].get("ok") is True, alice.answers[-1]
    assert _code(bob.dataflow()) == "# not kept\nx = 1\n"
    assert _code(_as_logged(room, doc_id)) == "# not kept\nx = 1\n"


def test_a_writers_change_its_log_cannot_take_lands_nowhere_and_the_writer_is_told(room, monkeypatch):
    """A writer's change whose log write fails is taken back out of the doc:
    the write raises, and neither the spec nor alice's tab holds the change.
    The writer's next write, the log taking writes again, lands whole. Before,
    the write said it wrote, the spec and her tab held the change, and the
    doc's next open, its log replayed without it, wrote the spec again
    without it."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._support import log_fails

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    doc_id = alice.doc_id
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["name"] = "Written"
    failed = log_fails(monkeypatch, room.docs)

    try:
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
        raised = None
    except OSError as exc:
        raised = exc

    assert failed, "the write never reached the log's write"
    assert _as_logged(room, doc_id)["name"] == "Shared"
    assert room.on_disk()["dataflow"]["name"] == "Shared", "the spec holds a change its log does not"
    assert room.live()["dataflow"]["name"] == "Shared", "the server's doc holds a change its log does not"
    assert alice.dataflow()["name"] == "Shared", "alice's tab got a change the log does not hold"
    assert raised is not None, "the writer was told its change was written"

    write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
    assert _as_logged(room, doc_id)["name"] == room.on_disk()["dataflow"]["name"] == "Written"
    assert alice.dataflow()["name"] == "Written"


def test_a_spec_written_outside_the_doc_whose_log_write_fails_is_carried_in_at_its_next_open(room, monkeypatch):
    """A spec written outside an open doc is carried into it as a
    transaction, whose log write fails. The doc gives the change back up and
    the file keeps it: a read still reads it, and the doc carries it in again
    and logs it the next time it opens, here for carol's tab, a watcher's.
    Before, the doc kept the change unlogged, wrote it to the spec and took
    that revision as its own, so its next open, its log replayed without the
    change, wrote the spec again without it."""
    from ._support import log_fails

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    doc_id = alice.doc_id
    _written_elsewhere(room)
    failed = log_fails(monkeypatch, room.docs)

    assert room.live()["dataflow"]["name"] == "Saved elsewhere", "a read missed the spec written outside the doc"
    assert failed, "the outside write's change never reached the log's write"
    room.docs.flush(room.project_id)  # the write a second with no change makes
    room.docs.reset_for_tests()  # the backend stopped: the doc opens again from its files
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    assert room.docs.flush(room.project_id) is True

    for where, dataflow in (("the spec", room.on_disk()["dataflow"]), ("the log", _as_logged(room, doc_id)),
                            ("carol's tab", carol.dataflow())):
        assert dataflow["name"] == "Saved elsewhere", f"{where} lost the spec written outside the doc"
        assert [node["id"] for node in dataflow["nodes"]] == ["loader", "chart", "extra"], where


def _the_rule_fails_once(room, monkeypatch) -> list:
    """The doc's rule for a connection to a removed node raises the next
    time it runs, a failure after a change applied and before its log write;
    each run noted in the list returned."""
    rule = room.docs._drop_dangling_connections
    calls: list = []

    def failing(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError("the rule failed")
        return rule(*args, **kwargs)

    monkeypatch.setattr(room.docs, "_drop_dangling_connections", failing)
    return calls


def _datasets(dataflow: dict) -> list:
    return [dataset.get("dirName") for dataset in dataflow.get("datasets") or []]


def test_a_writers_change_that_fails_before_its_log_write_is_held_nowhere(room, monkeypatch):
    """bob's agent writes a dataset of his into alice's dataflow, and the
    write fails before the log took it: the rule for a connection to a
    removed node raises. The doc takes the change back out: neither the log
    nor a tab gets it, and alice's next keystroke, logged as hers, carries
    none of it, nor puts his dataset on her record of what she put in.
    Before, the doc kept his change, which her keystroke then carried into
    the log as hers, sent to every tab but hers, and credited to her: his
    dataset came within her editors' reach as one she put in."""
    from utk_curio.backend.app.collaboration import owner_uses
    from utk_curio.backend.app.collaboration.dataflow_docs import by_agent, live, write

    alice, bob = room.tab("alice"), room.tab("bob")
    for tab in (alice, bob):
        assert tab.sync()["ok"] is True
    doc_id = alice.doc_id
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["datasets"] = [{"dirName": "ds-his", "name": "His"}]
    calls = _the_rule_fails_once(room, monkeypatch)

    try:
        write(room.owner_key, room.project_id, spec, by_agent("agent.curio.node-builder@1", room.users["bob"].id,
                                                              "solve"))
        raised = None
    except RuntimeError as exc:
        raised = exc

    assert calls, "the write never reached the rule"
    assert _datasets(room.live()["dataflow"]) == [], "the server's doc holds a change its log does not"
    assert alice.edit(_type("# alice\n"))[0]["ok"] is True
    for where, dataflow in (("the log", _as_logged(room, doc_id)), ("bob's tab", bob.dataflow()),
                            ("alice's tab", alice.dataflow())):
        assert _datasets(dataflow) == [], f"{where} holds the change no log took"
        assert _code(dataflow) == "# alice\nx = 1\n", where
    assert not owner_uses.recorded(room.owner_key, room.project_id).dataset("ds-his"), (
        "his dataset is on her record of what she put in"
    )
    assert raised is not None, "the writer was told its change was written"


def test_what_an_owners_change_its_log_cannot_take_took_off_her_record_goes_back_on(room, monkeypatch):
    """alice's dataflow names a dataset of hers, which her record of what she
    put in holds. A write for her takes it out, and its log write fails: the
    doc takes the change back out, so the dataflow names the dataset again,
    and so does her record, which the write took it off. Before, the record
    kept it off, and her editors' runs found it no more, though the dataflow
    named it again once the doc opened anew."""
    from utk_curio.backend.app.collaboration import owner_uses
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._support import log_fails

    spec = room.on_disk()
    spec["dataflow"]["datasets"] = [{"dirName": "ds-hers", "name": "Hers"}]
    room.write_elsewhere(spec)
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert owner_uses.recorded(room.owner_key, room.project_id).dataset("ds-hers")
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["datasets"] = []
    failed = log_fails(monkeypatch, room.docs)

    try:
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
        raised = None
    except OSError as exc:
        raised = exc
    room.docs.flush(room.project_id)  # the write a second with no change makes
    room.docs.reset_for_tests()  # the backend stopped: the doc opens again from its files
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    room.docs.flush(room.project_id)

    assert failed, "the write never reached the log's write"
    assert _datasets(room.live()["dataflow"]) == ["ds-hers"]
    assert owner_uses.recorded(room.owner_key, room.project_id).dataset("ds-hers"), (
        "her dataset is off her record, though her dataflow names it"
    )
    assert raised is not None, "the writer was told its change was written"


def test_what_an_owners_change_took_off_her_record_goes_back_on_when_her_doc_could_not_be_put_back(
        room, monkeypatch):
    """alice's dataflow names a dataset of hers, which her record of what she
    put in holds. A write cut short and left behind ends the doc's segment,
    and a writer's change is logged after it, so the log replays short. A
    write for her then takes the dataset out, and its log write fails: the
    doc cannot be put back in place from a log that replays short, so it
    leaves memory. When it opens again, its dataflow names the dataset, and
    so does her record, which the write took it off. Before, the record kept
    it off once the doc left memory."""
    from utk_curio.backend.app.collaboration import owner_uses
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._support import log_fails

    spec = room.on_disk()
    spec["dataflow"]["datasets"] = [{"dirName": "ds-hers", "name": "Hers"}]
    room.write_elsewhere(spec)
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert owner_uses.recorded(room.owner_key, room.project_id).dataset("ds-hers")
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    with open(path, "ab") as log:  # a write cut short, left behind
        log.write(b"\x40\x00\x01")
    renamed = live(room.owner_key, room.project_id)
    renamed["dataflow"]["name"] = "First"
    write(room.owner_key, room.project_id, renamed, by_curio(room.owner_key, "test"))
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["datasets"] = []
    failed = log_fails(monkeypatch, room.docs)

    try:
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
        raised = None
    except OSError as exc:
        raised = exc
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True  # the doc opens again from its files
    room.docs.flush(room.project_id)

    assert failed, "the write never reached the log's write"
    assert _datasets(room.live()["dataflow"]) == ["ds-hers"]
    assert owner_uses.recorded(room.owner_key, room.project_id).dataset("ds-hers"), (
        "her dataset is off her record, though her dataflow names it"
    )
    assert raised is not None, "the writer was told its change was written"


def test_a_record_a_crash_cut_short_is_cut_off_as_the_doc_opens_so_later_changes_read_back(room):
    """A backend stopped in the middle of an append left its last record cut
    short. When the doc opens again, its segment is cut back to its last
    whole record, so the changes logged after read back at the next open.
    Before, they followed the record cut short, which no replay reads past,
    and were lost then."""
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    doc_id = alice.doc_id
    assert alice.edit(_type("# one\n"))[0]["ok"] is True
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    room.docs.reset_for_tests()  # the backend stopped in the middle of its next append
    with open(path, "ab") as log:
        log.write(b"\x40\x00\x01")

    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# two\n"))[0]["ok"] is True
    room.docs.reset_for_tests()

    assert _code(_as_logged(room, doc_id)) == "# two\n# one\nx = 1\n"
    assert alice.sync()["ok"] is True
    assert _code(room.live()["dataflow"]) == "# two\n# one\nx = 1\n"


def test_a_doc_whose_log_replays_short_is_not_put_back_under_the_client_id_it_had(room, monkeypatch):
    """A write cut short and left behind ends the doc's segment, which no
    replay reads past. A writer's change is logged after it, written to the
    file and sent to alice's tab; then her change fails before its log
    write. Its log replays short of what the doc took, so the doc is not put
    back in place: it leaves memory. It opens again built anew, since its log
    is never cut below the place the file was written from: from the file,
    which holds the writer's change, as a doc of its own under a client id of
    its own. Her tab is told to reload, and a tab that does holds the next
    writer's change, as the server's doc does. Her refused edit ends with the
    reload: on the canvas, a start answered ``reload`` while the tab holds a
    change ends at the final refusal, which says so. Put back in place under
    the client id it had, the doc wrote the next change at the clocks of the
    one it lost, which her tab held as another: the two never met again."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    def named(name: str) -> None:
        spec = live(room.owner_key, room.project_id)
        spec["dataflow"]["name"] = name
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    with open(path, "ab") as log:  # a write cut short, left behind
        log.write(b"\x40\x00\x01")
    named("First")
    assert alice.dataflow()["name"] == "First"
    calls = _the_rule_fails_once(room, monkeypatch)

    assert alice.edit(_type("# alice\n")) == [{"ok": False, "error": "not_applied"}]
    assert calls, "her change never reached the rule"
    assert room.docs._open_entry(room.project_id) is None, (
        "the doc was put back in place from a log that replays short of what it took"
    )
    named("Second")
    answer = alice.sync()

    assert answer.get("error") == "reload" and answer.get("docId") not in (None, alice.doc_id), answer
    fresh = room.tab("alice")
    assert fresh.sync()["ok"] is True
    assert fresh.dataflow()["name"] == room.live()["dataflow"]["name"] == "Second"


def test_a_doc_whose_write_fails_keeps_no_other_open_doc_from_its_own(room, monkeypatch):
    """Two open dataflows have changes due in their specs, and the first one's
    write fails. The second is written all the same, and the failure is still
    raised to the thread that writes the docs, which tries again later.
    Before, the first failure ended the pass, and while it failed, no doc
    after it was ever written."""
    from utk_curio.backend.app.projects import storage

    from ._ydoc_client import synced_tab

    other_id = make_project(room.users["alice"])
    storage.write_spec(room.owner_key, other_id, SPEC)
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    other = synced_tab(room.application, room.tokens["alice"], other_id)
    assert alice.edit(_type("# first\n"))[0]["ok"] is True
    assert other.edit(_type("# second\n"))[0]["ok"] is True
    flush = room.docs._flush

    def failing(entry):
        if entry.project_id == room.project_id:
            raise OSError(28, "No space left on device")
        return flush(entry)

    monkeypatch.setattr(room.docs, "_flush", failing)

    with pytest.raises(OSError):
        room.docs.flush_due(room.docs._clock() + 60)

    assert _code(storage.read_spec(room.owner_key, other_id)["dataflow"]) == "# second\nx = 1\n", (
        "the second doc's write waited for the first's"
    )


class _CutsFail:
    """Cutting a doc's update log fails, as on a disk that takes appends but
    fails to shrink a file (``EIO``), while :attr:`on`; every other file is
    cut as before. :attr:`failed` holds the logs each failed cut named."""

    def __init__(self, monkeypatch, docs):
        import errno
        import os

        self.on = True
        self.failed: list = []
        truncate = os.truncate

        def failing(path, length):
            if self.on and str(path).endswith(".updates"):
                self.failed.append(path)
                raise OSError(errno.EIO, "Input/output error", str(path))
            return truncate(path, length)

        monkeypatch.setattr(docs.os, "truncate", failing)


def test_a_log_its_open_cannot_cut_back_takes_nothing_past_its_record_cut_short(room, monkeypatch):
    """A backend stopped in the middle of an append left its last record cut
    short, and cutting the log back fails as the doc opens, as on a disk that
    fails to shrink a file. Nothing is appended to that segment: the doc is
    built anew from what its log replays, with a log of its own, so a tab's
    start is answered as ever, and a writer's change lands and reads back
    once the backend stopped and the doc opened again, as does what a tab
    typed before the stop. Before, the doc opened over the record cut short,
    and the writer's change was logged after it, where no replay reads: the
    next open lost it, though the writer was told it was written."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    def named(name: str) -> bool:
        """A writer's rename: whether the writer was told it was written."""
        spec = live(room.owner_key, room.project_id)
        spec["dataflow"]["name"] = name
        try:
            write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
        except OSError:
            return False
        return True

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# one\n"))[0]["ok"] is True
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    room.docs.reset_for_tests()  # the backend stopped in the middle of its next append
    with open(path, "ab") as log:
        log.write(b"\x40\x00\x01")
    cuts = _CutsFail(monkeypatch, room.docs)

    written = named("First")
    start = room.tab("bob").sync()
    cuts.on = False
    room.docs.reset_for_tests()  # the backend stopped again; the log can be cut now
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True  # the doc opens again from its files

    assert cuts.failed, "no open tried to cut the log back"
    assert written is False or room.live()["dataflow"]["name"] == "First", (
        "the writer was told its change was written, and the next open lost it"
    )
    assert written is True, "the writer was refused, though the doc could be built anew from its log"
    assert start.get("ok") is True, start
    assert _code(room.live()["dataflow"]) == _code(carol.dataflow()) == "# one\nx = 1\n"


def test_a_doc_built_anew_from_its_log_keeps_what_the_file_lacks_through_a_write_outside_it(room, monkeypatch):
    """A tab's change is logged and not yet in the file when a backend stops
    in the middle of its next append, and the doc's next open cannot cut its
    log back, so the doc is built anew from what its log replays, the change
    with it. Before the doc writes the file, the file is written outside it,
    and the backend stops again. When the doc opens once more, it keeps the
    change, and carries in the write outside it. Before, the new log began
    with the change while the pointer named the file's older revision as
    what it began with: that open took the change for the file's, and the
    write outside it, which lacked the change, took it out."""
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# kept\n"))[0]["ok"] is True  # logged, not in the file yet
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    room.docs.reset_for_tests()  # the backend stopped in the middle of its next append
    with open(path, "ab") as log:
        log.write(b"\x40\x00\x01")
    cuts = _CutsFail(monkeypatch, room.docs)
    assert room.tab("bob").sync()["ok"] is True  # the doc opens, built anew from its log
    assert cuts.failed, "the open never tried to cut the log back"
    cuts.on = False
    spec = room.on_disk()
    spec["dataflow"]["name"] = "Elsewhere"
    room.write_elsewhere(spec)  # a write outside the doc, before the doc wrote the file
    room.docs.reset_for_tests()  # the backend stopped again, the file not written by the doc
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True

    dataflow = room.live()["dataflow"]
    assert _code(dataflow) == "# kept\nx = 1\n", "the open took out a change its log held, which the file lacked"
    assert dataflow["name"] == "Elsewhere", "the open lost the write outside the doc"


def test_an_open_never_cuts_its_log_below_a_place_its_history_names(room):
    """A record cut short sits inside the doc's segment, as a backend left one
    before each open cut the log back, and an agent's change to a node's code
    was logged after it, at a place the history names as its version, and
    written to the file. When the doc opens again, its log is not cut below
    that place: the doc is built anew from the file, which holds the change,
    and the old segment stays as it was, so that version reads no change
    made after it. Before, the open cut the segment below that place, the
    change was gone from the doc, and the next change was logged where the
    earlier one had been: the earlier change's version read the later one."""
    from utk_curio.backend.app.collaboration import doc_mapping, history
    from utk_curio.backend.app.collaboration.dataflow_docs import by_agent, live, write

    def coded(code: str) -> None:
        spec = live(room.owner_key, room.project_id)
        next(node for node in spec["dataflow"]["nodes"] if node["id"] == "loader")["content"] = code
        write(room.owner_key, room.project_id, spec,
              by_agent("agent.curio.node-builder@1", room.users["alice"].id, "solve"))

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    doc_id = alice.doc_id
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    with open(path, "ab") as log:  # a record cut short, the log going on after it
        log.write(b"\x40\x00\x01")
    coded("# first\nx = 1\n")
    logged = path.read_bytes()
    assert any(point.get("doc") == doc_id and point.get("day") == room.day and point.get("end") == len(logged)
               for point in history.points(room.owner_key, room.project_id)), (
        "no version of the history names the place of the agent's change"
    )
    room.docs.reset_for_tests()  # the backend stopped
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True  # the doc opens again

    assert path.read_bytes()[:len(logged)] == logged, "the open cut the log below a place its history names"
    assert _code(room.live()["dataflow"]) == "# first\nx = 1\n", "the open lost the agent's change, which the file holds"
    coded("# second\nx = 1\n")
    version = doc_mapping.doc_to_dataflow(
        room.docs.rebuilt(room.owner_key, room.project_id, doc_id, room.day, upto=len(logged))
    )
    assert _code(version) != "# second\nx = 1\n", "the first change's version reads a change made after it"
    assert _code(room.live()["dataflow"]) == "# second\nx = 1\n"


def test_closing_every_doc_closes_each_though_one_cannot_close_its_typing(room, monkeypatch):
    """Two dataflows are open, and the first one's typing point cannot be
    written as it closes, as on a full disk. Every doc is closed all the
    same, and none stays in memory. Before, the failure ended the pass: the
    second doc stayed open and in memory."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects import storage

    from ._ydoc_client import synced_tab

    other_id = make_project(room.users["alice"])
    storage.write_spec(room.owner_key, other_id, SPEC)
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    other = synced_tab(room.application, room.tokens["alice"], other_id)
    assert alice.edit(_type("# first\n"))[0]["ok"] is True
    assert other.edit(_type("# second\n"))[0]["ok"] is True
    entries = [room.server_doc(), room.docs._open_entry(other_id)]
    close_typing = history.close_typing

    def failing(entry, **kwargs):
        if entry.project_id == room.project_id:
            raise OSError(28, "No space left on device")
        return close_typing(entry, **kwargs)

    monkeypatch.setattr(history, "close_typing", failing)

    try:
        room.docs.close_all()
        stopped = None
    except OSError as exc:
        stopped = exc

    assert stopped is None and all(entry is not None and entry.closed for entry in entries), (
        f"closing every doc stopped at one whose typing point could not be written: {stopped!r}"
    )
    assert room.docs._open_entry(room.project_id) is None and room.docs._open_entry(other_id) is None


# ---------------------------------------------------------------------------
# A typing point the disk refuses
# ---------------------------------------------------------------------------

def test_closing_every_doc_closes_each_though_ones_typing_point_cannot_reach_the_disk(room, monkeypatch):
    """Two dataflows are open, alice's typing under way in each, and as each
    doc closes, the disk refuses the sync of the point her typing becomes,
    as a disk that takes no more writes. Every doc is written and closed all
    the same, and none stays in memory. Before, the failed sync raised as
    the first doc's lock was let go, past the guard around its typing, and
    ended the pass: the second doc stayed in memory, unwritten."""
    from utk_curio.backend.app.projects import storage

    from ._support import point_syncs_fail
    from ._ydoc_client import synced_tab

    other_id = make_project(room.users["alice"])
    storage.write_spec(room.owner_key, other_id, SPEC)
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    other = synced_tab(room.application, room.tokens["alice"], other_id)
    assert alice.edit(_type("# first\n"))[0]["ok"] is True  # her typing, under way
    assert other.edit(_type("# second\n"))[0]["ok"] is True  # and here, logged, not in its file yet
    entries = [room.server_doc(), room.docs._open_entry(other_id)]
    tried = point_syncs_fail(monkeypatch)

    try:
        room.docs.close_all()
        stopped = None
    except OSError as exc:
        stopped = exc

    assert tried, "no typing became a point as its doc closed"
    assert stopped is None and all(entry is not None and entry.closed for entry in entries), (
        f"closing every doc stopped at one whose typing point could not reach the disk: {stopped!r}"
    )
    assert room.docs._open_entry(room.project_id) is None and room.docs._open_entry(other_id) is None
    assert _code(storage.read_spec(room.owner_key, other_id)["dataflow"]) == "# second\nx = 1\n", (
        "the second doc was not written as it closed"
    )


def test_a_tabs_change_whose_day_makes_a_typing_point_the_disk_refuses_is_answered_kept(room, monkeypatch):
    """alice's typing is under way when her next change comes on the next
    day: its roll to the day's segment makes her typing a point, whose sync
    the disk refuses as the doc's lock is let go. Her change is in the log,
    so it is answered as kept, and a stop reads it back. Before, the failed
    sync raised from her update's handler, past its answer: a change the log
    held, answered with an error."""
    from ._support import point_syncs_fail

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# one\n"))[0]["ok"] is True  # her typing, under way
    room.day = "2026-10-29"  # her next change is the day's first
    tried = point_syncs_fail(monkeypatch)

    try:
        acks = alice.edit(_type("# two\n"))
    except OSError as exc:
        acks = exc

    assert tried, "the day's roll made no point of her typing"
    client = alice.doc.client_id
    assert acks == [{"ok": True, "kept": {str(client): room.docs._clocks(alice.doc)[client]}}], (
        f"a change its log holds was not answered as kept: {acks!r}"
    )
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    assert _code(room.live()["dataflow"]) == "# two\n# one\nx = 1\n", "a stop lost her change"


def test_a_tab_that_leaves_lets_go_of_each_doc_and_room_though_its_typing_point_cannot_reach_the_disk(
        room, monkeypatch):
    """alice's socket syncs two dataflows, her typing under way in each, and
    disconnects; as each doc lets her tab go, her typing there becomes a
    point whose sync the disk refuses. Both docs and both rooms let her tab
    go all the same. Before, the failed sync raised from the first doc's
    leave and ended the socket's disconnect: the second doc kept her tab for
    good, so it never left memory, and neither room let her go."""
    from utk_curio.backend.app.collaboration import room_state
    from utk_curio.backend.app.projects import storage

    from ._support import point_syncs_fail
    from ._ydoc_client import DocClient

    other_id = make_project(room.users["alice"])
    storage.write_spec(room.owner_key, other_id, SPEC)
    socket = room.socket("alice")
    assert join(socket, other_id)["ok"] is True
    socket.get_received(namespace=NAMESPACE)
    for project_id in (room.project_id, other_id):
        tab = DocClient(socket, project_id)
        assert tab.sync()["ok"] is True
        assert tab.edit(_type("# typed\n"))[0]["ok"] is True  # her typing, under way
    tried = point_syncs_fail(monkeypatch)

    try:
        socket.disconnect(namespace=NAMESPACE)
        stopped = None
    except OSError as exc:
        stopped = exc

    assert tried, "her typing became no point as she left"
    hers = room.users["alice"].id
    for project_id in (room.project_id, other_id):
        assert not room.docs.has_tabs(project_id), (
            f"the doc of {project_id} kept the tab that left ({stopped!r})"
        )
        people = room_state.users_in(room_state.room_for(project_id))
        assert all(user["user_id"] != hers for user in people), (
            f"the room of {project_id} still holds her ({stopped!r})"
        )


def test_a_writers_change_whose_day_makes_a_typing_point_the_disk_refuses_is_written(room, monkeypatch):
    """alice's typing is under way when a writer's change comes on the next
    day: its roll to the day's segment makes her typing a point, whose sync
    the disk refuses as the doc's locks are let go. The change is logged and
    written, so its writer is told it was written. Before, the failed sync
    raised from the write once its change was logged and its file written:
    the writer was told its change failed."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._support import point_syncs_fail

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# one\n"))[0]["ok"] is True  # her typing, under way
    room.day = "2026-10-29"  # the writer's change is the day's first
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["name"] = "Renamed"
    tried = point_syncs_fail(monkeypatch)

    try:
        written = write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
    except OSError as exc:
        written = exc

    assert tried, "the day's roll made no point of her typing"
    assert getattr(written, "wrote", None) is True, f"the writer was told its change failed: {written!r}"
    assert room.on_disk()["dataflow"]["name"] == "Renamed"
    assert alice.dataflow()["name"] == "Renamed"


def test_what_an_owners_change_took_off_her_record_is_on_it_for_an_open_the_moment_her_doc_leaves_memory(
        room, monkeypatch):
    """As in the test of what an owner's change took off her record when her
    doc could not be put back: a write for alice takes a dataset of hers out,
    its log write fails, and her doc leaves memory, its log replaying short.
    Here a tab opens the doc again the moment it leaves memory, before the
    write's failure has returned: at that open her record holds the dataset,
    which her dataflow names. Before, what the write took off was kept aside
    for the next open only after the doc left memory, so an open in between
    missed it, and her record kept it off until a later open."""
    from utk_curio.backend.app.collaboration import owner_uses
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._support import log_fails

    spec = room.on_disk()
    spec["dataflow"]["datasets"] = [{"dirName": "ds-hers", "name": "Hers"}]
    room.write_elsewhere(spec)
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert owner_uses.recorded(room.owner_key, room.project_id).dataset("ds-hers")
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    with open(path, "ab") as log:  # a write cut short, left behind
        log.write(b"\x40\x00\x01")
    renamed = live(room.owner_key, room.project_id)
    renamed["dataflow"]["name"] = "First"
    write(room.owner_key, room.project_id, renamed, by_curio(room.owner_key, "test"))
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["datasets"] = []
    discard = room.docs._discard
    opened: list = []

    def left_then_opened(left) -> None:
        discard(left)
        if not opened:
            opened.append(room.tab("carol").sync())  # a tab's start opens the doc again at once

    monkeypatch.setattr(room.docs, "_discard", left_then_opened)
    failed = log_fails(monkeypatch, room.docs)

    try:
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
        raised = None
    except OSError as exc:
        raised = exc

    assert failed, "the write never reached the log's write"
    assert opened and opened[0].get("ok") is True, opened
    assert owner_uses.recorded(room.owner_key, room.project_id).dataset("ds-hers"), (
        "her dataset is off her record at the open that came as her doc left memory"
    )
    assert _datasets(room.live()["dataflow"]) == ["ds-hers"]
    assert raised is not None, "the writer was told its change was written"


def test_a_doc_that_left_memory_is_never_put_back_over_the_log_its_next_open_writes(room):
    """The doc leaves memory, opens again, and logs a writer's change. A put
    back of the doc that left, which a failure that reaches the doc's put
    back twice asks for, changes nothing: its segment is the open doc's to
    write now. A guard of the put back's cut back to where the doc last
    wrote, which would take the open doc's change off the log: before that
    cut, a put back cut nothing a replay reads, and this held already."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    doc_id = alice.doc_id
    left = room.server_doc()
    room.docs._discard(left)  # the doc left memory
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["name"] = "Later"
    write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))  # it opens again and logs it
    assert room.server_doc() is not left

    with left.lock:
        room.docs._put_back(left)

    assert _as_logged(room, doc_id)["name"] == "Later", "a put back of the doc that left cut the open doc's log"
    assert room.live()["dataflow"]["name"] == "Later"


# ---------------------------------------------------------------------------
# The pointer, the docs built anew and the tabs of the docs they replace
# ---------------------------------------------------------------------------

def _pointer_writes_fail(room, monkeypatch, times: int | None = 1) -> list:
    """The doc server's next *times* writes of a dataflow's pointer
    (``ydoc.json``) fail, as on a full disk, or every one with ``None``;
    every other file is written as before. The paths each failed write
    named."""
    import errno

    write = room.docs._write_atomically
    failed: list = []

    def failing(path, data):
        if path.name == room.docs.POINTER_FILE and (times is None or len(failed) < times):
            failed.append(path)
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return write(path, data)

    monkeypatch.setattr(room.docs, "_write_atomically", failing)
    return failed


def _pointer_fails_after_the_file(room, monkeypatch) -> list:
    """The first write of the dataflow's pointer that comes once the doc
    wrote the dataflow's file fails, as on a disk that filled between the
    two; every other file, and every pointer write before it, is written as
    before. The paths each failed write named."""
    import errno

    from utk_curio.backend.app.projects import storage

    write_spec, write = storage.write_spec, room.docs._write_atomically
    written: list = []
    failed: list = []

    def spec_written(user_key, project_id, spec):
        path = write_spec(user_key, project_id, spec)
        if project_id == room.project_id:
            written.append(path)
        return path

    def failing(path, data):
        if path.name == room.docs.POINTER_FILE and written and not failed:
            failed.append(path)
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return write(path, data)

    monkeypatch.setattr(storage, "write_spec", spec_written)
    monkeypatch.setattr(room.docs, "_write_atomically", failing)
    return failed


def _renamed(name: str):
    """A change that renames the dataflow, as a tab's canvas writes one."""

    def change(doc):
        from pycrdt import Map

        from utk_curio.backend.app.collaboration import doc_mapping

        doc.get("dataflow", type=Map)["name"] = doc_mapping.encode(name)

    return change


def _written_from_second_and_its_pointer_failed(room, monkeypatch):
    """alice's tab renames the dataflow First, and the doc writes its file;
    her tab renames it Second, and the doc writes its file again, but the
    write of the pointer that names the file's new revision fails after it.
    Her tab, synced."""
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_renamed("First"))[0]["ok"] is True
    assert room.docs.flush(room.project_id) is True
    assert alice.edit(_renamed("Second"))[0]["ok"] is True
    failed = _pointer_fails_after_the_file(room, monkeypatch)
    with pytest.raises(OSError):
        room.docs.flush(room.project_id)
    assert failed, "the pointer write after the file's never came"
    assert room.on_disk()["dataflow"]["name"] == "Second", "the file was not written from Second"
    return alice


def _taken_out(text: str, *, node: str = "loader"):
    """A change that takes *text*, typed at the start of *node*'s code, out again."""

    def change(doc):
        from pycrdt import Map

        del doc.get("nodes", type=Map)[node]["content"][0:len(text)]

    return change


#: The node alice's tab adds in a test of the history.
ADDED = {"id": "added", "type": "curio.builtin/code", "x": 0, "y": 0, "content": "y = 2\n",
         "out": "DEFAULT", "in": "DEFAULT", "goal": ""}


def _add_a_node(doc) -> None:
    """A change that adds the node :data:`ADDED`, as a tab's canvas adds one."""
    from utk_curio.backend.app.collaboration import doc_mapping

    dataflow = doc_mapping.doc_to_dataflow(doc)
    doc_mapping.apply_dataflow(doc, dataflow, {**dataflow, "nodes": dataflow["nodes"] + [ADDED]})


def test_a_days_first_change_whose_pointer_write_fails_leaves_the_pointer_naming_where_the_log_goes(
        room, monkeypatch):
    """The day's first change starts the day's segment of the doc's log, and
    the write of the pointer that names it fails, as on a full disk. alice's
    change is refused as not applied, and her new sync, which carries it,
    starts the day's segment again: the pointer names the segment the doc
    writes to, so a backend that stops before it writes the file reads her
    change back. Before, the doc went on writing the day's segment while the
    pointer still named the day before, and wrote the pointer again only
    with its file: an open after a stop replayed the day before, and every
    change of the day was lost."""
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# one\n"))[0]["ok"] is True
    room.day = "2026-10-29"  # alice's next change is the day's first
    failed = _pointer_writes_fail(room, monkeypatch)

    assert alice.edit(_type("# two\n")) == [{"ok": False, "error": "not_applied"}]
    assert failed, "the day's first change never wrote the pointer"
    assert alice.sync()["ok"] is True
    assert alice.answers[-1][1].get("ok") is True, alice.answers[-1]

    assert room.pointer()["segment"] == room.server_doc().segment == room.day, (
        "the doc writes the day's changes to a segment its pointer does not name"
    )
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    assert _code(room.live()["dataflow"]) == "# two\n# one\nx = 1\n", "a stop lost the day's change"


def test_a_file_write_whose_pointer_write_fails_leaves_nothing_an_open_takes_back(room, monkeypatch):
    """The doc wrote its file from alice's rename to Second, and the write
    of the pointer after it failed, as on a full disk. Her tab renames the
    dataflow Third, logged and not yet in the file, and the backend stops.
    Another process's read of the dataflow, and the doc's next open, read
    Third. Before, both took the file, which the doc wrote from Second, for
    a write outside the doc made against the older place the pointer named,
    where the name was First, and took the name back to Second."""
    from ._processes import as_process, owner_of

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    assert alice.edit(_renamed("Third"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again

    owner = owner_of(room.project_id)
    as_process(monkeypatch, 1 - owner)  # another process reads it, replaying its log
    assert room.live()["dataflow"]["name"] == "Third", "another process's read took back a change the log holds"
    as_process(monkeypatch, owner)
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    assert room.live()["dataflow"]["name"] == "Third", "the open took back a change the log holds"


def test_the_docs_next_write_after_its_pointer_write_failed_keeps_every_change_since(room, monkeypatch):
    """The doc wrote its file from alice's rename to Second, and the write
    of the pointer after it failed; her tab renamed the dataflow Third
    since. The doc's next write, the disk taking writes again, writes Third,
    and no tab is sent Second again. The doc takes the revision it wrote as
    the one it last wrote once its file holds it, whether or not the
    pointer write after it held: kept at the revision before, the next write
    would take the doc's own file for a write outside it, and take Third
    back to Second in the doc itself."""
    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    assert alice.edit(_renamed("Third"))[0]["ok"] is True

    assert room.docs.flush(room.project_id) is True

    assert room.on_disk()["dataflow"]["name"] == "Third", "the doc's next write lost a change it holds"
    assert alice.dataflow()["name"] == "Third", "a tab was sent the file's older name back"


def _spec_write_fails_once_its_revision_moved(room, monkeypatch) -> list:
    """The doc's next write of the dataflow's file fails once the file's
    revision moved, as on a disk that filled between the two: the file keeps
    what it held, under a revision no pointer names. The paths it failed."""
    import errno

    from utk_curio.backend.app.projects import storage

    write_json = storage._write_json_atomically
    failed: list = []

    def failing(path, payload):
        if path.name == storage.SPEC_FILE and path.parent == room.folder() and not failed:
            failed.append(path)
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return write_json(path, payload)

    monkeypatch.setattr(storage, "_write_json_atomically", failing)
    return failed


def test_an_open_that_took_the_file_for_the_docs_own_write_reads_a_later_failed_write_against_its_place(
        room, monkeypatch):
    """The doc wrote its file from alice's rename to Second, the write of
    the pointer after it failed, and the backend stopped. The doc opens
    again, taking the file for its own write, and her tab renames the
    dataflow Third. The doc's next write of its file fails once the file's
    revision moved, so the file still holds Second under a revision no
    pointer names, and the backend stops again. Another process's read,
    and the doc's next open, read Third. Before, the open that took the
    file for the doc's own write kept the place the pointer named, where
    the name was First, as the one the file was written from: the next
    write's pointer named that place with the file's revision, and the
    reads took the name back to Second."""
    from ._processes import as_process, owner_of

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    room.docs.reset_for_tests()  # the backend stopped before it wrote the pointer again
    assert alice.sync()["ok"] is True  # the doc opens again
    assert alice.edit(_renamed("Third"))[0]["ok"] is True  # logged, not in the file yet
    revision = room.revision()
    failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)
    with pytest.raises(OSError):
        room.docs.flush(room.project_id)
    assert failed and room.revision() > revision, "the file's revision did not move before its write failed"
    assert room.on_disk()["dataflow"]["name"] == "Second"
    room.docs.reset_for_tests()  # the backend stopped again

    owner = owner_of(room.project_id)
    as_process(monkeypatch, 1 - owner)  # another process reads it, replaying its log
    assert room.live()["dataflow"]["name"] == "Third", "another process's read took back a change the log holds"
    as_process(monkeypatch, owner)
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    assert room.live()["dataflow"]["name"] == "Third", "the open took back a change the log holds"


def test_a_file_write_that_fails_after_its_revision_moved_takes_nothing_back_at_the_next_open(room, monkeypatch):
    """alice's tab renames the dataflow First, and the doc writes its file.
    Her tab renames it Second, and the doc's next write of its file fails
    once the file's revision moved, as on a disk that filled between the
    two: the file still holds First, under a revision no pointer names. Her
    tab renames it Third, and the backend stops before the doc writes its
    file again. Another process's read, and the doc's next open, read
    Third: a file that does not read as the log where the doc's write was
    from is no write of the doc's, and is read against the place the file
    was last written from."""
    from ._processes import as_process, owner_of

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_renamed("First"))[0]["ok"] is True
    assert room.docs.flush(room.project_id) is True
    assert alice.edit(_renamed("Second"))[0]["ok"] is True
    revision = room.revision()
    failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)
    with pytest.raises(OSError):
        room.docs.flush(room.project_id)
    assert failed and room.revision() > revision, "the file's revision did not move before its write failed"
    assert room.on_disk()["dataflow"]["name"] == "First"
    assert alice.edit(_renamed("Third"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again

    owner = owner_of(room.project_id)
    as_process(monkeypatch, 1 - owner)  # another process reads it, replaying its log
    assert room.live()["dataflow"]["name"] == "Third", "another process's read took back a change the log holds"
    as_process(monkeypatch, owner)
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    assert room.live()["dataflow"]["name"] == "Third", "the open took back a change the log holds"


def _a_roll_and_a_write_beside_the_doc_take_nothing_back(room, monkeypatch, alice) -> None:
    """The next day alice's tab renames the dataflow Third, which begins the
    day's segment, logged and not yet in the file; a writer attaches another
    agent, a section kept beside the doc, which writes the file alone; and
    the backend stops. Another process's read of the dataflow, and the
    doc's next open, read Third."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._processes import as_process, owner_of

    room.day = "2026-10-29"  # her next change is the day's first
    assert alice.edit(_renamed("Third"))[0]["ok"] is True
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["agents"] = [*spec["dataflow"]["agents"], {"agentId": "agent.curio.other@1"}]
    revision = room.revision()
    written = write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
    assert written.wrote is True
    assert room.revision() > revision and room.on_disk()["dataflow"]["name"] == "Second", (
        "the write beside the doc did not write the file alone"
    )
    room.docs.reset_for_tests()  # the backend stopped before the doc wrote its file

    owner = owner_of(room.project_id)
    as_process(monkeypatch, 1 - owner)  # another process reads it, replaying its log
    assert room.live()["dataflow"]["name"] == "Third", "another process's read took back a change the log holds"
    as_process(monkeypatch, owner)
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    assert room.live()["dataflow"]["name"] == "Third", "the open took back a change the log holds"


def test_an_open_that_took_the_file_for_the_docs_own_write_takes_nothing_back_at_a_roll_and_a_write_beside_it(
        room, monkeypatch):
    """The doc wrote its file from alice's rename to Second, the write of
    the pointer after it failed, and the backend stopped. The doc opens
    again, taking the file for its own write. The next day her tab renames
    the dataflow Third, and a writer attaches an agent, which writes the
    file alone: another process's read, and the doc's next open, read
    Third. A guard: had the open kept the place the pointer named, where
    the name was First, as the one the file was written from, the day's
    roll would name it with the file's revision, and both reads would take
    the file for a change made since, taking Third back to Second."""
    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    room.docs.reset_for_tests()  # the backend stopped before it wrote the pointer again
    assert alice.sync()["ok"] is True  # the doc opens again

    _a_roll_and_a_write_beside_the_doc_take_nothing_back(room, monkeypatch, alice)


def test_an_open_that_cannot_read_where_its_file_was_written_from_takes_nothing_back_at_a_roll(room, monkeypatch):
    """As in the test above, but as the doc opens again its reads of the
    log where its write was from and where the file was last written from
    fail once, as on a transient read error, while its own replay of the
    log reads: it cannot tell the file for its own write, and takes the
    file, Second, as it is, which the doc holds too. The next day's roll
    and a write beside the doc then take nothing back: another process's
    read, and the doc's next open, read Third. Before, the open took the
    file's revision with the place the pointer named, where the name was
    First, the day's roll named that pair, and both reads took the file
    for a change made since that place, taking Third back to Second."""
    import errno

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    room.docs.reset_for_tests()  # the backend stopped before it wrote the pointer again
    rebuild = room.docs._rebuild
    tried: list = []

    def whole_reads_fail(*args, **kwargs):
        if kwargs.get("whole"):
            tried.append(kwargs.get("upto"))
            raise OSError(errno.EMFILE, "Too many open files")
        return rebuild(*args, **kwargs)

    monkeypatch.setattr(room.docs, "_rebuild", whole_reads_fail)
    assert alice.sync()["ok"] is True  # the doc opens again
    monkeypatch.setattr(room.docs, "_rebuild", rebuild)
    assert len(tried) >= 2, f"the open did not read both places the pointer names: {tried}"

    _a_roll_and_a_write_beside_the_doc_take_nothing_back(room, monkeypatch, alice)


#: What follows the doc's open in the tests below, each a way a later change
#: reaches the disk: the next day's roll, then a write of the sections beside
#: the doc, which writes the file alone; the two the other way round; or a
#: write of the file that fails once its revision moved, in place of both.
THEN = ["a roll, then a write beside the doc", "a write beside the doc, then a roll", "a failed write"]


def _opened_again_unread(room, monkeypatch, *, held: bool):
    """The doc wrote its file from alice's rename to Second, and the write
    of the pointer after it failed; with *held*, her tab then typed a line,
    logged and not yet in the file; and the backend stopped. The doc opens
    again for a new tab of hers, and its reads of the log where its write
    was from and where the file was last written from fail once, as on a
    transient read error, while its own replay of the log reads: it cannot
    tell the file for its own write, and takes the file, Second, as it is.
    Her new tab, synced."""
    import errno

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    if held:
        assert alice.edit(_type("# held\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again
    rebuild = room.docs._rebuild
    tried: list = []

    def whole_reads_fail(*args, **kwargs):
        if kwargs.get("whole"):
            tried.append(kwargs.get("upto"))
            raise OSError(errno.EMFILE, "Too many open files")
        return rebuild(*args, **kwargs)

    monkeypatch.setattr(room.docs, "_rebuild", whole_reads_fail)
    tab = room.tab("alice")
    assert tab.sync()["ok"] is True  # the doc opens again
    monkeypatch.setattr(room.docs, "_rebuild", rebuild)
    assert len(tried) >= 2, f"the open did not read both places the pointer names: {tried}"
    return tab


def _third_then_stopped(room, monkeypatch, tab, then: str) -> None:
    """*tab* renames the dataflow Third, with *then* (:data:`THEN`) around
    it, and the backend stops before the doc writes its file again."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    def beside() -> None:
        spec = live(room.owner_key, room.project_id)
        spec["dataflow"]["agents"] = [*spec["dataflow"]["agents"], {"agentId": "agent.curio.other@1"}]
        revision = room.revision()
        written = write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
        assert written.wrote is True
        assert room.revision() > revision, "the write beside the doc did not write the file"

    if then == "a write beside the doc, then a roll":
        beside()
    if then != "a failed write":
        room.day = "2026-10-29"  # the rename is the day's first change
    assert tab.edit(_renamed("Third"))[0]["ok"] is True  # logged, not in the file yet
    if then == "a roll, then a write beside the doc":
        beside()
    if then == "a failed write":
        revision = room.revision()
        failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)
        with pytest.raises(OSError):
            room.docs.flush(room.project_id)
        assert failed and room.revision() > revision, "the file's revision did not move before its write failed"
    room.docs.reset_for_tests()  # the backend stopped before the doc wrote its file


def _read_after_a_stop(room, monkeypatch) -> list:
    """The dataflow as another process's read of it takes it, replaying its
    log, and as the doc's next open, for carol's tab, does; each named."""
    from ._processes import as_process, owner_of

    owner = owner_of(room.project_id)
    as_process(monkeypatch, 1 - owner)
    other = room.live()["dataflow"]
    as_process(monkeypatch, owner)
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    return [("another process's read", other), ("the open", room.live()["dataflow"])]


@pytest.mark.parametrize("then", THEN[1:], ids=["beside-then-roll", "failed-write"])
def test_an_open_that_cannot_read_where_its_file_was_written_from_takes_nothing_back_in_the_other_orders(
        room, monkeypatch, then):
    """As in the test above, the doc opens again unable to read where its
    file was written from, and holds what the file holds. Her new tab
    renames the dataflow Third, after a write beside the doc and as the
    next day's first change, or followed by a write of the file that fails
    once its revision moved, and the backend stops again. Another process's
    read, and the doc's next open, read Third. A guard of the orders the
    test above leaves out: an open that paired the file's revision with the
    place the pointer named, where the name was First, would have both
    reads take the file for a change made since, taking Third back to
    Second."""
    tab = _opened_again_unread(room, monkeypatch, held=False)

    _third_then_stopped(room, monkeypatch, tab, then)

    for who, read in _read_after_a_stop(room, monkeypatch):
        assert read["name"] == "Third", f"{who} took back a change the log holds"


@pytest.mark.parametrize("then", THEN, ids=["roll-then-beside", "beside-then-roll", "failed-write"])
def test_an_open_that_cannot_read_where_its_file_was_written_from_keeps_what_only_its_log_holds(
        room, monkeypatch, then):
    """The doc wrote its file from alice's rename to Second, the write of
    the pointer after it failed, and her tab typed a line, logged and not
    yet in the file, when the backend stopped. The doc opens again unable
    to read where its file was written from, as in the tests above, and
    takes the file as it is, which lacks her line. Her new tab renames the
    dataflow Third, and the next day's roll and a write beside the doc, in
    either order, or a write of the file that fails once its revision
    moved, follow before the backend stops again. Another process's read,
    and the doc's next open, read Third and her line: the open builds the
    doc anew from the file, its log's first change what only the old log
    holds, so the pointer names a pair that holds from then on. Before, the
    open paired the file's revision with the place the pointer named, where
    the name was First, and both reads took the file for a change made
    since, taking Third back to Second."""
    tab = _opened_again_unread(room, monkeypatch, held=True)

    _third_then_stopped(room, monkeypatch, tab, then)

    for who, read in _read_after_a_stop(room, monkeypatch):
        assert read["name"] == "Third", f"{who} took back a change the log holds"
        assert _code(read).startswith("# held\n"), f"{who} lost the line only the log held"


def test_an_open_that_cannot_read_where_its_file_was_written_from_opens_on_a_disk_that_takes_no_write(
        room, monkeypatch):
    """As in the test above, the doc wrote its file from alice's rename to
    Second, the write of the pointer after it failed, and her tab typed a
    line, logged and not yet in the file, when the backend stopped; as the
    doc opens again, its reads of the log where its write was from and where
    the file was last written from fail once. And the disk takes no write,
    as when it is full. The doc opens all the same, as its log holds it,
    her line in it, and the dataflow reads so: the doc is built anew from
    the file only on a disk that takes its new log. A guard of the build
    anew: an open that built the doc anew on a disk that takes no write
    would raise, so the dataflow could be neither opened nor read until the
    disk took writes again."""
    import errno

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    assert alice.edit(_type("# held\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again
    rebuild = room.docs._rebuild

    def whole_reads_fail(*args, **kwargs):
        if kwargs.get("whole"):
            raise OSError(errno.EMFILE, "Too many open files")
        return rebuild(*args, **kwargs)

    def no_write(path, data):
        raise OSError(errno.ENOSPC, "No space left on device", str(path))

    monkeypatch.setattr(room.docs, "_rebuild", whole_reads_fail)
    monkeypatch.setattr(room.docs, "_write_atomically", no_write)
    tab = room.tab("alice")

    ack = tab.sync()

    assert ack.get("ok") is True, f"the doc did not open on a disk that takes no write: {ack}"
    read = room.live()["dataflow"]
    assert read["name"] == "Second" and _code(read).startswith("# held\n"), "the doc did not open as its log holds it"


def test_an_open_that_cannot_read_where_its_file_was_written_from_tells_a_tab_it_synced_only_a_doc_it_keeps(
        room, monkeypatch):
    """As in the test above, the doc opens again unable to read where its
    file was written from, holding a line the file lacks, and builds itself
    anew from the file. The disk takes the new log's start but not its
    first change, the line carried in, and the doc cannot be put back to
    what its new log holds, a read failing too: it leaves memory. Her new
    tab, told it synced, can edit: once the disk takes writes again, she
    renames the dataflow Third, and the dataflow reads Third and her line;
    told the open failed, her tab syncs again first. A guard of the build
    anew: an open that went on with a doc that left memory would tell her
    tab it synced a doc no change of hers reaches, and refuse her rename as
    not synced."""
    import errno

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    assert alice.edit(_type("# held\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again
    old = room.pointer()["doc"]
    rebuild, append = room.docs._rebuild, room.docs._append

    def reads_fail(*args, **kwargs):
        if kwargs.get("whole") or (kwargs.get("cut_at") is not None and args[1] != old):
            raise OSError(errno.EMFILE, "Too many open files")
        return rebuild(*args, **kwargs)

    def new_log_full(entry, updates):
        if entry.doc_id != old:
            raise OSError(errno.ENOSPC, "No space left on device")
        return append(entry, updates)

    monkeypatch.setattr(room.docs, "_rebuild", reads_fail)
    monkeypatch.setattr(room.docs, "_append", new_log_full)
    tab = room.tab("alice")

    ack = tab.sync()

    monkeypatch.setattr(room.docs, "_rebuild", rebuild)
    monkeypatch.setattr(room.docs, "_append", append)
    if ack.get("ok") is not True:
        assert tab.sync()["ok"] is True, "the doc did not open once the disk took writes again"
    assert tab.edit(_renamed("Third"))[0]["ok"] is True, f"a tab told it synced could not edit: {ack}"
    read = room.live()["dataflow"]
    assert read["name"] == "Third" and _code(read).startswith("# held\n"), "the dataflow lost a change"


def test_an_open_that_cannot_read_where_its_file_was_written_from_starts_its_history_once_the_disk_takes_it(
        room, monkeypatch):
    """As in the test above, the doc opens again unable to read where its
    file was written from, holding a line the file lacks, and builds itself
    anew from the file; and the dataflow's history has no points yet, as
    when the disk took none before. The disk takes the new log and its
    first change, the line carried in, but neither the pointer nor the
    history's first points, as when it fills between them: the doc opens as
    its log holds it. Once the disk takes writes again, her tab renames the
    dataflow Third, and the history has its first points. A guard of the
    build anew: an open that kept the history the failed build turned off
    would record no change for as long as the doc stays open."""
    import errno

    from utk_curio.backend.app.collaboration import history

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    assert alice.edit(_type("# held\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again
    history._points_path(room.folder()).unlink()  # the dataflow has no points yet
    rebuild, write, write_points = room.docs._rebuild, room.docs._write_atomically, history._write_points

    def whole_reads_fail(*args, **kwargs):
        if kwargs.get("whole"):
            raise OSError(errno.EMFILE, "Too many open files")
        return rebuild(*args, **kwargs)

    def no_pointer(path, data):
        if path.name == room.docs.POINTER_FILE:
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return write(path, data)

    def no_points(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(room.docs, "_rebuild", whole_reads_fail)
    monkeypatch.setattr(room.docs, "_write_atomically", no_pointer)
    monkeypatch.setattr(history, "_write_points", no_points)
    tab = room.tab("alice")
    assert tab.sync()["ok"] is True  # the doc opens as its log holds it
    monkeypatch.setattr(room.docs, "_rebuild", rebuild)
    monkeypatch.setattr(room.docs, "_write_atomically", write)
    monkeypatch.setattr(history, "_write_points", write_points)

    assert tab.edit(_renamed("Third"))[0]["ok"] is True

    assert history.points(room.owner_key, room.project_id), "the history recorded no change while the doc stayed open"
    read = room.live()["dataflow"]
    assert read["name"] == "Third" and _code(read).startswith("# held\n"), "the dataflow lost a change"


def test_a_doc_built_anew_from_its_file_as_it_opens_starts_its_history_once_the_disk_takes_it(room, monkeypatch):
    """As in the test above, the doc opens again unable to read where its
    file was written from, holding a line the file lacks, and the dataflow's
    history has no points yet. The disk takes the doc's new log and its
    pointer, so the doc is built anew from the file, but not the history's
    first points. Once the disk takes writes again, her tab renames the
    dataflow Third, and the history has its first points. A guard of the
    build anew: a build whose carried line's record tried the history's
    first points, and failed, would turn the history off for as long as the
    doc stays open."""
    import errno

    from utk_curio.backend.app.collaboration import history

    alice = _written_from_second_and_its_pointer_failed(room, monkeypatch)
    assert alice.edit(_type("# held\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again
    history._points_path(room.folder()).unlink()  # the dataflow has no points yet
    old = room.pointer()["doc"]
    rebuild, write_points = room.docs._rebuild, history._write_points

    def whole_reads_fail(*args, **kwargs):
        if kwargs.get("whole"):
            raise OSError(errno.EMFILE, "Too many open files")
        return rebuild(*args, **kwargs)

    def no_points(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(room.docs, "_rebuild", whole_reads_fail)
    monkeypatch.setattr(history, "_write_points", no_points)
    tab = room.tab("alice")
    assert tab.sync()["ok"] is True
    monkeypatch.setattr(room.docs, "_rebuild", rebuild)
    monkeypatch.setattr(history, "_write_points", write_points)
    assert room.pointer()["doc"] != old, "the open did not build the doc anew"

    assert tab.edit(_renamed("Third"))[0]["ok"] is True

    assert history.points(room.owner_key, room.project_id), "the history recorded no change while the doc stayed open"
    read = room.live()["dataflow"]
    assert read["name"] == "Third" and _code(read).startswith("# held\n"), "the dataflow lost a change"


def _grown_with_a_change_its_file_lacks(room, monkeypatch, change) -> str:
    """alice's tab makes *change*, which the doc's log holds and its file
    not yet, and the backend stops before it writes the file; the
    dataflow's history has no points then. From now on a doc no tab holds
    is grown too large as it opens, so its next open builds it anew, its
    new log's first change what the doc holds past the file. The doc it
    replaces."""
    from utk_curio.backend.app.collaboration import history

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(change)[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file again
    history._points_path(room.folder()).unlink()  # the dataflow has no points yet
    monkeypatch.setattr(room.docs, "REBUILD_FLOOR_BYTES", 0)
    monkeypatch.setattr(room.docs, "GROWN_TOO_LARGE", 0)
    return alice.doc_id


def test_a_doc_built_anew_with_a_change_its_file_lacks_starts_its_history_once_the_disk_takes_it(room, monkeypatch):
    """alice's tab types a line the doc's file never got, as the backend
    stops, and the dataflow's history has no points yet. Her doc, grown too
    large, opens again built anew, its new log's first change the line
    carried in, while the disk refuses the history's first points. Once the
    disk takes writes again, her tab renames the dataflow Third, and the
    history has its first points. Before, the carried line's record tried
    the first points and, refused, turned the history off for as long as
    the doc stayed open."""
    import errno

    from utk_curio.backend.app.collaboration import history

    old = _grown_with_a_change_its_file_lacks(room, monkeypatch, _type("# held\n"))
    write_points = history._write_points

    def no_points(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(history, "_write_points", no_points)
    tab = room.tab("alice")
    assert tab.sync()["ok"] is True
    monkeypatch.setattr(history, "_write_points", write_points)
    assert room.pointer()["doc"] != old, "the open did not build the doc anew"

    assert tab.edit(_renamed("Third"))[0]["ok"] is True

    assert history.points(room.owner_key, room.project_id), "the history recorded no change while the doc stayed open"
    read = room.live()["dataflow"]
    assert read["name"] == "Third" and _code(read).startswith("# held\n"), "the dataflow lost a change"


def test_an_open_that_builds_its_doc_anew_tries_the_historys_first_points_once(room, monkeypatch):
    """As above, alice's doc, grown too large, opens built anew with a line
    its file lacks carried in, while the disk refuses the history's first
    points. The open tries them once, as an open that builds nothing does.
    Before, the carried line's record tried them as well, so an open that
    built its doc anew tried them twice."""
    import errno

    from utk_curio.backend.app.collaboration import history

    old = _grown_with_a_change_its_file_lacks(room, monkeypatch, _type("# held\n"))
    tries: list = []

    def no_points(*args, **kwargs):
        tries.append(args[:2])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(history, "_write_points", no_points)
    assert room.tab("alice").sync()["ok"] is True
    assert room.pointer()["doc"] != old, "the open did not build the doc anew"

    assert len(tries) == 1, f"the open tried the history's first points {len(tries)} times"


def _datasets_change(value):
    """A change that sets the dataflow's datasets, as a tab's canvas writes one."""

    def change(doc):
        from pycrdt import Map

        from utk_curio.backend.app.collaboration import doc_mapping

        doc.get("dataflow", type=Map)["datasets"] = doc_mapping.encode(value)

    return change


def test_a_build_anew_that_fails_at_its_pointer_tells_no_word_of_the_datasets_it_carried(room, monkeypatch):
    """alice's tab adds a dataset to the dataflow, which the doc's log holds
    and its file not yet, as the backend stops. Her doc, grown too large,
    opens again built anew, its new log's first change the dataset carried
    in, but the write of the pointer naming the new doc fails, as on a full
    disk, so the doc is not built anew. No word that the dataflow's
    datasets changed is told. Before, the carried change told it, though
    the build then failed."""
    old = _grown_with_a_change_its_file_lacks(room, monkeypatch, _datasets_change([{"dirName": "ds-hers", "name": "Hers"}]))
    told: list = []
    monkeypatch.setattr(room.docs._attachments_word, "tell", lambda project_id, *args, **kwargs: told.append(project_id))
    failed = _pointer_writes_fail(room, monkeypatch)

    room.tab("alice").sync()

    assert failed and room.pointer()["doc"] == old, "the doc was built anew though its pointer write failed"
    assert told == [], "a build anew that failed told that the dataflow's datasets changed"


def test_a_sync_whose_answer_could_not_be_sent_leaves_no_tab_of_the_doc(room, monkeypatch, caplog):
    """alice's tab starts its sync, but the server's answer could not be
    sent to it, as when its connection went away mid-send, so it is refused
    and asked to start again. It is then no tab of the doc: bob's change is
    not relayed to it, and the doc, which no tab holds, idles to be written.
    The log says the answer could not be sent. Before, the refused tab
    stayed one of the doc's until it disconnected, the doc relayed to it
    and never idled, and the log said the doc could not be opened."""
    import logging

    emit = room.docs._emit
    unsent: list = []

    def answer_unsent(message, project_id, *, to, skip_sid=None):
        if not to.startswith("doc:") and not unsent:
            unsent.append(to)
            return [to]
        return emit(message, project_id, to=to, skip_sid=skip_sid)

    monkeypatch.setattr(room.docs, "_emit", answer_unsent)
    alice = room.tab("alice")
    with caplog.at_level(logging.WARNING, logger=room.docs.__name__):
        ack = alice.sync()
    assert unsent and ack.get("error") == "unavailable", ack

    entry = room.server_doc()
    assert not entry.tabs, "the tab whose sync was refused is still a tab of the doc"
    assert room.project_id not in room.docs._sid_docs.get(unsent[0], {}), "its socket is still listed as synced"
    assert entry.idle_since is not None, "the doc no tab holds does not idle"
    bob = room.tab("bob")
    assert bob.sync()["ok"] is True
    alice.socket.get_received(NAMESPACE)
    assert bob.edit(_type("# bob\n"))[0]["ok"] is True
    relayed = [event for event in alice.socket.get_received(NAMESPACE) if event["name"] == room.docs.EVENT]
    assert relayed == [], "bob's change was relayed to the tab whose sync was refused"
    logged = caplog.text
    assert "could not be opened" not in logged and "could not be sent" in logged, logged


def test_a_word_to_the_editors_reaches_each_though_a_send_to_one_raises(room, monkeypatch):
    """alice's and bob's tabs, who edit the dataflow, are in its room. A
    word to its editors goes to each, and the send to the first raises, as
    when its connection went away mid-send: the other gets the word all
    the same, and the word counts the one tab it reached. Before, the raise
    stopped the sends and came out of the word."""
    from utk_curio.backend.app.collaboration import roles

    from ._support import received

    alice, bob = room.socket("alice"), room.socket("bob")
    sio = room.application.extensions["socketio"]
    emit = sio.emit
    sent: list = []

    def first_raises(event, *args, **kwargs):
        if event == "a_word":
            sent.append(kwargs.get("to"))
            if len(sent) == 1:
                raise ConnectionError("the connection went away mid-send")
        return emit(event, *args, **kwargs)

    monkeypatch.setattr(sio, "emit", first_raises)
    try:
        told = roles.tell_editors(room.project_id, "a_word", {"projectId": room.project_id}, app=room.application)
    except ConnectionError:
        told = None

    heard = sorted(bool(received(socket, "a_word")) for socket in (alice, bob))
    assert len(sent) == 2 and heard == [False, True], f"{len(sent)} sends, heard by {heard}"
    assert told == 1, told


@pytest.mark.parametrize("failing", ["the pointer before the file", "the file"], ids=["pointer", "file"])
def test_a_writers_change_the_log_holds_is_written_though_the_write_of_its_file_fails(room, monkeypatch, failing):
    """A writer renames the dataflow, and the doc's log holds the change,
    but the write of its file then fails, as on a full disk: the write of
    the pointer that names the place the file is written from, or the
    file's own once its revision moved. The change is kept, so the writer
    is told it was written. The doc stays due, and its next write, the disk
    taking writes again, writes the file. Before, the write raised once its
    change was logged and relayed: the writer was told its change failed."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["name"] = "Renamed"
    if failing == "the file":
        failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)
    else:
        failed = _pointer_writes_fail(room, monkeypatch)

    try:
        written = write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
    except OSError as exc:
        written = exc

    assert failed, f"the write never reached {failing}"
    assert getattr(written, "wrote", None) is True, f"the writer was told its change failed: {written!r}"
    assert room.on_disk()["dataflow"]["name"] == "Shared"
    assert alice.dataflow()["name"] == "Renamed"
    assert room.docs.flush(room.project_id) is True, "the doc was not due to write its file"
    assert room.on_disk()["dataflow"]["name"] == "Renamed"


@pytest.mark.parametrize("failing", ["the pointer before the file", "the file"], ids=["pointer", "file"])
def test_a_put_the_log_holds_is_written_though_the_write_of_its_file_fails(room, monkeypatch, failing):
    """The whole-dataflow PUT renames the dataflow, and the doc's log holds
    the change, but the write of its file then fails, as on a full disk:
    the write of the pointer that names the place the file is written from,
    or the file's own once its revision moved. The change is kept, so the
    PUT is told it was written. The doc stays due, and its next write
    writes the file. Before, the PUT raised once its change was logged and
    relayed: it was told its change failed."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, put

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    over = live(room.owner_key, room.project_id)
    spec = json.loads(json.dumps(over))
    spec["dataflow"]["name"] = "Renamed"
    if failing == "the file":
        failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)
    else:
        failed = _pointer_writes_fail(room, monkeypatch)

    try:
        written = put(room.owner_key, room.project_id, spec, over=over, actor=by_curio(room.owner_key, "test"))
    except OSError as exc:
        written = exc

    assert failed, f"the PUT never reached {failing}"
    assert getattr(written, "wrote", None) is True, f"the PUT was told its change failed: {written!r}"
    assert room.on_disk()["dataflow"]["name"] == "Shared"
    assert alice.dataflow()["name"] == "Renamed"
    assert room.docs.flush(room.project_id) is True, "the doc was not due to write its file"
    assert room.on_disk()["dataflow"]["name"] == "Renamed"


def test_a_writers_change_whose_pointer_write_after_its_file_fails_is_written(room, monkeypatch):
    """A writer renames the dataflow and attaches another agent, a section
    kept beside the doc, and the write of the pointer that comes once the
    doc wrote its file fails, as on a disk that filled between the two. The
    file holds both, and the doc's log the rename, so the writer is told
    its change was written. Before, the write raised: the writer was told
    its change failed."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["name"] = "Renamed"
    spec["dataflow"]["agents"] = [*spec["dataflow"]["agents"], {"agentId": "agent.curio.other@1"}]
    failed = _pointer_fails_after_the_file(room, monkeypatch)

    try:
        written = write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
    except OSError as exc:
        written = exc

    assert failed, "the pointer write after the file's never came"
    assert getattr(written, "wrote", None) is True, f"the writer was told its change failed: {written!r}"
    on_disk = room.on_disk()["dataflow"]
    assert on_disk["name"] == "Renamed"
    assert {"agentId": "agent.curio.other@1"} in on_disk["agents"]


@pytest.mark.parametrize("failing", ["the pointer before the file", "the file"], ids=["pointer", "file"])
def test_a_writers_change_beside_the_doc_that_its_file_did_not_take_is_told_failed(room, monkeypatch, failing):
    """A writer renames the dataflow and attaches another agent, a section
    kept beside the doc, which only the file keeps, and the write of the
    pointer that names the place the file is written from fails, as on a
    full disk, or the file's own once its revision moved, so the file is
    not written. The agent is not attached, so the writer is told its write
    failed; the rename, which the doc's log holds, is kept, and the doc's
    next write writes it. A guard of the write that reports a change its
    log holds as written: it never reports as written what only the file
    keeps and the file did not take."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["name"] = "Renamed"
    spec["dataflow"]["agents"] = [*spec["dataflow"]["agents"], {"agentId": "agent.curio.other@1"}]
    if failing == "the file":
        failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)
    else:
        failed = _pointer_writes_fail(room, monkeypatch)

    with pytest.raises(OSError):
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))

    assert failed, f"the write never reached {failing}"
    assert alice.dataflow()["name"] == "Renamed"
    assert room.docs.flush(room.project_id) is True
    on_disk = room.on_disk()["dataflow"]
    assert on_disk["name"] == "Renamed"
    assert {"agentId": "agent.curio.other@1"} not in on_disk["agents"]


#: Each write around the file that a create over an open doc makes, in its
#: order, which fails in the test below.
CREATE_WRITES = ["the pointer before the file", "the file", "the pointer after the file"]


@pytest.mark.parametrize("failing", CREATE_WRITES, ids=["pointer", "file", "pointer-after"])
def test_a_create_over_an_open_doc_its_log_holds_is_made_though_a_write_around_its_file_fails(
        room, monkeypatch, failing):
    """A dataflow is made anew over alice's while its doc is open, as an
    example's shipped copy is written over the copy it replaces, renaming
    it. The doc's log holds the change, but a write around its file then
    fails, as on a full disk: the pointer's that names the place the file
    is written from, the file's own once its revision moved, or the
    pointer's once the file holds it. The change is kept, so the create
    returns as made, her tab holds it, and the doc's next write, the disk
    taking writes again, leaves the file holding it. Before, the create
    raised once its change was logged and relayed: it was told it failed."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, create, live

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    spec = json.loads(json.dumps(live(room.owner_key, room.project_id)))
    spec["dataflow"]["name"] = "Made anew"
    if failing == "the file":
        failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)
    elif failing == "the pointer after the file":
        failed = _pointer_fails_after_the_file(room, monkeypatch)
    else:
        failed = _pointer_writes_fail(room, monkeypatch)

    try:
        made = create(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
    except OSError as exc:
        made = exc

    assert failed, f"the create never reached {failing}"
    assert not isinstance(made, OSError), f"the create was told it failed: {made!r}"
    assert alice.dataflow()["name"] == "Made anew"
    flushed = room.docs.flush(room.project_id)
    assert flushed or failing == "the pointer after the file", "the doc was not due to write its file"
    assert room.on_disk()["dataflow"]["name"] == "Made anew"


def test_a_create_over_an_open_doc_whose_file_did_not_take_its_agents_is_told_failed(room, monkeypatch):
    """A dataflow is made anew over alice's while its doc is open, renaming
    it and attaching another agent, a section kept beside the doc, which
    only the file keeps, and the write of its file fails once its revision
    moved, as on a full disk. The agent is not attached, so the create
    raises; the rename, which the doc's log holds, is kept, and the doc's
    next write writes it. A guard of the create that returns a change its
    log holds as made: it never returns as made what only the file keeps
    and the file did not take."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, create, live

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    spec = json.loads(json.dumps(live(room.owner_key, room.project_id)))
    spec["dataflow"]["name"] = "Made anew"
    spec["dataflow"]["agents"] = [*spec["dataflow"]["agents"], {"agentId": "agent.curio.other@1"}]
    failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)

    with pytest.raises(OSError):
        create(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))

    assert failed, "the create never reached the file"
    assert alice.dataflow()["name"] == "Made anew"
    assert room.docs.flush(room.project_id) is True
    on_disk = room.on_disk()["dataflow"]
    assert on_disk["name"] == "Made anew"
    assert {"agentId": "agent.curio.other@1"} not in on_disk["agents"]


def _relays_fail(room, monkeypatch) -> list:
    """Every relay of a change to the doc's tabs raises, as when a tab's
    socket went away mid-send. The changes each one carried."""
    tried: list = []

    def failing(entry, changes):
        tried.append(changes)
        raise ConnectionError("a tab's socket went away mid-send")

    monkeypatch.setattr(room.docs, "_relay", failing)
    return tried


def test_a_tabs_change_whose_relay_raises_is_written_and_in_the_history(room, monkeypatch):
    """alice's tab adds a node, and the doc's log holds the change, but its
    relay to the doc's tabs raises, as when a socket went away mid-send.
    The doc is due, its next write writes the node to the file, and the
    history has a point of the change. Before, the failed relay skipped the
    rest of the change's bookkeeping: the doc was not due, so the file
    lacked the node until another change, and the history had no point of
    it."""
    from utk_curio.backend.app.collaboration import history

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    room.docs.flush(room.project_id)  # the file holds the doc: nothing is due
    points = len(history.points(room.owner_key, room.project_id))
    relays = _relays_fail(room, monkeypatch)

    assert alice.edit(_add_a_node)[0]["ok"] is True

    assert relays, "the change was never relayed"
    assert room.docs.flush(room.project_id) is True, "the doc was not due to write its file"
    assert "added" in [node["id"] for node in room.on_disk()["dataflow"]["nodes"]]
    assert len(history.points(room.owner_key, room.project_id)) > points, "the history has no point of the change"


def test_a_writers_change_whose_relay_raises_and_whose_file_write_fails_is_written_and_in_the_history(
        room, monkeypatch):
    """A writer adds a node, and the doc's log holds the change, but its
    relay to the doc's tabs raises, as when a socket went away mid-send,
    and the write of its file then fails once its revision moved, as on a
    full disk. The writer is told it was written, the doc stays due, its
    next write, the disk taking writes again, writes the node to the file,
    and the history has a point of the change. Before, the failed relay
    skipped the rest of the change's bookkeeping: the doc was not due, so
    its next write wrote nothing and the file lacked the node, and the
    history had no point of it."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    room.docs.flush(room.project_id)  # the file holds the doc: nothing is due
    points = len(history.points(room.owner_key, room.project_id))
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["nodes"] = [*spec["dataflow"]["nodes"], dict(ADDED)]
    relays = _relays_fail(room, monkeypatch)
    failed = _spec_write_fails_once_its_revision_moved(room, monkeypatch)

    try:
        written = write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))
    except OSError as exc:
        written = exc

    assert relays and failed, "the write never reached its relay and its file"
    assert getattr(written, "wrote", None) is True, f"the writer was told its change failed: {written!r}"
    assert room.docs.flush(room.project_id) is True, "the doc was not due to write its file"
    assert "added" in [node["id"] for node in room.on_disk()["dataflow"]["nodes"]]
    assert len(history.points(room.owner_key, room.project_id)) > points, "the history has no point of the change"


def test_a_tab_whose_sync_answer_cannot_be_sent_is_not_told_it_synced(room, monkeypatch):
    """bob's tab holds the doc open, and alice's tab starts its sync, but
    each send of the server's answer to it raises, as when its connection
    went away mid-send. Her start is not answered as synced, so her tab
    starts again rather than edit a doc it never got. A guard of the relay
    that goes on to every other tab past a send that raises: the answer to
    a sync, sent to its one tab, still fails the start."""
    bob = room.tab("bob")
    assert bob.sync()["ok"] is True  # the doc is open
    alice = room.tab("alice")
    refused: list = []

    def failing(eio_sid, pkt):
        refused.append(eio_sid)
        raise ConnectionError("the socket went away mid-send")

    monkeypatch.setattr(room.socketio.server, "_send_eio_packet", failing)

    ack = alice.sync()

    assert refused, "no answer was sent to her tab"
    assert ack.get("ok") is not True, f"her tab was told it synced: {ack}"


def test_a_grown_doc_built_anew_keeps_what_the_file_lacks_through_a_write_outside_it(room, monkeypatch):
    """alice's tabs typed and took out forty lines, so her doc grew, and her
    last change was logged, not yet in the file, when the backend stopped.
    The doc's next open builds it anew, as it grew too large. Before the doc
    writes the file, the file is written outside it, and the backend stops
    again. The doc's next open keeps her change, and carries in the write
    outside it. Before, the doc built anew began its log with her change
    while the pointer named the file's older revision as what it began with:
    that open took her change for the file's, and the write outside the doc,
    which lacked it, took it out."""
    from ._ydoc_client import DocClient

    monkeypatch.setattr(room.docs, "REBUILD_FLOOR_BYTES", 0)
    monkeypatch.setattr(room.docs, "GROWN_TOO_LARGE", 1.5)
    socket = room.socket("alice")
    old = tab = None
    for session in range(40):
        tab = DocClient(socket, room.project_id)
        assert tab.sync()["ok"] is True
        old = old or tab.doc_id
        line = f"# session {session}\n"
        tab.edit(_type(line))
        tab.edit(_taken_out(line))
    assert tab.edit(_type("# kept\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    assert _code(room.live()["dataflow"]) == "# kept\nx = 1\n"  # the doc opens, built anew as it grew
    assert room.pointer()["doc"] != old, "the grown doc was not built anew"
    spec = room.on_disk()
    spec["dataflow"]["name"] = "Elsewhere"
    room.write_elsewhere(spec)  # a write outside the doc, before the doc wrote the file
    room.docs.reset_for_tests()  # the backend stopped again
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True

    dataflow = room.live()["dataflow"]
    assert _code(dataflow) == "# kept\nx = 1\n", "the open took out a change its log held, which the file lacked"
    assert dataflow["name"] == "Elsewhere", "the open lost the write outside the doc"


def test_a_doc_built_anew_for_its_saved_joins_keeps_what_the_file_lacks_through_a_write_outside_it(
        room, monkeypatch):
    """A doc its log kept from a Curio that read a Spatial Join as it was
    saved, with no code, holds alice's change in its log alone when the
    backend stops. This Curio opens it built anew, with the join's code;
    before the doc writes the file, the file is written outside it, and the
    backend stops again. The doc's next open keeps her change, and carries
    in the write outside it. Before, the doc built anew began its log with
    her change while the pointer named the file's older revision as what it
    began with, so the write outside the doc, which lacked the change, took
    it out."""
    from utk_curio.backend.app.projects import saved_joins

    converted_spec, converted_dataflow = saved_joins.converted_spec, saved_joins.converted_dataflow
    # The Curio that made the doc read the join as it was saved.
    monkeypatch.setattr(saved_joins, "converted_spec", lambda spec: spec)
    monkeypatch.setattr(saved_joins, "converted_dataflow", lambda dataflow: dataflow)
    room.write_elsewhere({**SPEC, "dataflow": {**SPEC["dataflow"], "nodes": SPEC["dataflow"]["nodes"] + [SAVED_JOIN]}})
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    old = alice.doc_id
    assert alice.edit(_type("# kept\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    # This Curio reads it converted, and opens it built anew.
    monkeypatch.setattr(saved_joins, "converted_spec", converted_spec)
    monkeypatch.setattr(saved_joins, "converted_dataflow", converted_dataflow)
    assert _code(room.live()["dataflow"]) == "# kept\nx = 1\n"
    assert room.pointer()["doc"] != old, "the kept doc was not built anew"
    spec = room.on_disk()
    spec["dataflow"]["name"] = "Elsewhere"
    room.write_elsewhere(spec)  # a write outside the doc, before the doc wrote the file
    room.docs.reset_for_tests()  # the backend stopped again
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True

    dataflow = room.live()["dataflow"]
    assert _code(dataflow) == "# kept\nx = 1\n", "the open took out a change its log held, which the file lacked"
    assert dataflow["name"] == "Elsewhere", "the open lost the write outside the doc"
    shared = json.loads((REPO_CONTRACTS / "savedSpatialJoin.json").read_text(encoding="utf-8"))
    assert _code(dataflow, "join") == shared["code"], "the join lost its code"


def test_an_open_whose_spec_place_does_not_read_keeps_every_change_its_log_holds(room, monkeypatch):
    """The file was last written from the doc's segment of a day whose
    checkpoint no longer reads, as on a damaged disk; alice's change of the
    next day is logged, not yet in the file, when the backend stops; and a
    write of the sections beside the doc, which a writer makes to the file
    alone, moved the file's revision. Another process's read of the
    dataflow, and the doc's next open, keep her change: with no way to tell
    what the file changed since from what the log did, every change the log
    holds stays. Before, both took the doc itself for what the file held
    when the doc last wrote it, so the file took every field, and her change
    was taken out."""
    from ._processes import as_process, owner_of

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# one\n"))[0]["ok"] is True
    assert room.docs.flush(room.project_id) is True  # the file is written from the day's segment
    written_from = room.day
    room.day = "2026-10-29"
    assert alice.edit(_type("# two\n"))[0]["ok"] is True  # the next day's, logged, not in the file
    entry = room.server_doc()
    assert room.pointer()["folded"]["segment"] == written_from, "the file was not written from the day before"
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    checkpoint, _ = room.docs._segment_files(entry.log_dir(), written_from)
    checkpoint.unlink()  # the place the file was written from no longer reads
    spec = room.on_disk()
    spec["dataflow"]["agents"] = SPEC["dataflow"]["agents"] + [{"agentId": "agent.curio.dataflow-builder@1"}]
    room.write_elsewhere(spec)  # the sections beside the doc, written to the file alone

    owner = owner_of(room.project_id)
    as_process(monkeypatch, 1 - owner)  # another process reads it, replaying its log
    assert _code(room.live()["dataflow"]) == "# two\n# one\nx = 1\n", (
        "another process's read took out a change the log holds"
    )
    as_process(monkeypatch, owner)
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    assert _code(room.live()["dataflow"]) == "# two\n# one\nx = 1\n", "the open took out a change its log holds"


def test_an_open_whose_spec_place_replays_short_keeps_every_change_its_log_holds(room, monkeypatch):
    """The file was last written from the doc's segment of a day where a
    record cut short sits below that place, as a backend before each open cut
    its log back left one and wrote on after it: a writer's rename, logged
    after the record cut short, is in the file, but a replay of that place
    stops before it. alice's rename of the next day is logged, not yet in
    the file, when the backend stops, and a write of the sections beside the
    doc moved the file's revision. Another process's read, and the doc's
    next open, keep her rename. Before, they took the replay that stopped
    short for what the file held, so the file's rename, which that replay
    lacked, took the name back from hers."""
    from pycrdt import Map

    from utk_curio.backend.app.collaboration import doc_mapping
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._processes import as_process, owner_of

    def renamed(doc) -> None:
        doc.get("dataflow", type=Map)["name"] = doc_mapping.encode("Second")

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    with open(path, "ab") as log:  # a record cut short, the log going on after it
        log.write(b"\x40\x00\x01")
    spec = live(room.owner_key, room.project_id)
    spec["dataflow"]["name"] = "First"
    write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))  # logged after it, and written
    assert room.on_disk()["dataflow"]["name"] == alice.dataflow()["name"] == "First"
    written_from = room.day
    room.day = "2026-10-29"
    assert alice.edit(renamed)[0]["ok"] is True  # the next day's, logged, not in the file
    assert room.pointer()["folded"]["segment"] == written_from, "the file was not written from the day before"
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    spec = room.on_disk()
    spec["dataflow"]["agents"] = SPEC["dataflow"]["agents"] + [{"agentId": "agent.curio.dataflow-builder@1"}]
    room.write_elsewhere(spec)  # the sections beside the doc, written to the file alone

    owner = owner_of(room.project_id)
    as_process(monkeypatch, 1 - owner)  # another process reads it, replaying its log
    assert room.live()["dataflow"]["name"] == "Second", "another process's read took out a change the log holds"
    as_process(monkeypatch, owner)
    carol = room.tab("carol")
    assert carol.sync()["ok"] is True
    assert room.live()["dataflow"]["name"] == "Second", "the open took out a change its log holds"


def test_a_doc_built_anew_relays_nothing_to_a_tab_of_the_doc_it_replaced_and_tells_it_to_reload(
        room, monkeypatch):
    """A write cut short and left behind ends the doc's segment, a writer's
    change is logged after it, and alice's change then fails before its log
    write: the log replays short, so the doc leaves memory, as in the test of
    a doc whose log replays short. A writer's next change opens the doc built
    anew from the file, and logs and relays that change. carol's tab, a
    watcher's, which held the doc that was replaced, gets nothing of the new
    doc, and is told at once to reload, naming it. Before, every relay of the
    new doc reached the tabs of the old one, whose docs took in structs of
    another doc, and a tab that sent nothing, as a watcher's never does, was
    never told to reload."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._ydoc_client import RELOAD_EVENT

    def named(name: str) -> None:
        spec = live(room.owner_key, room.project_id)
        spec["dataflow"]["name"] = name
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))

    alice, carol = room.tab("alice"), room.tab("carol")
    for tab in (alice, carol):
        assert tab.sync()["ok"] is True
    old = alice.doc_id
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    with open(path, "ab") as log:  # a write cut short, left behind
        log.write(b"\x40\x00\x01")
    named("First")
    _the_rule_fails_once(room, monkeypatch)
    assert alice.edit(_type("# alice\n")) == [{"ok": False, "error": "not_applied"}]
    assert room.docs._open_entry(room.project_id) is None, "the doc was put back from a log that replays short"
    carol.pump()
    heard = len(carol.received)

    named("Second")  # opens the doc built anew, and relays its change

    new = room.pointer()["doc"]
    assert new != old, "the doc was not built anew"
    carol.pump()
    assert len(carol.received) == heard, "a relay of the doc built anew reached a tab of the doc it replaced"
    told = [event["args"][0] for event in carol.events if event["name"] == RELOAD_EVENT]
    assert told == [{"projectId": room.project_id, "docId": new}], (
        f"a tab of the doc that was replaced was not told at once to reload: {told}"
    )


def test_a_doc_built_anew_tells_each_tab_of_the_doc_it_replaced_though_telling_one_fails(room, monkeypatch):
    """As in the test of a doc built anew that relays nothing to a tab of the
    doc it replaced: the doc leaves memory, its log replaying short, and a
    writer's next change opens it built anew. Three tabs synced the doc it
    replaced, alice's and two of carol's, and telling the first of them to
    reload fails, as a socket whose transport broke. The other two are told
    all the same, and the writer's change is written. Before, that failure
    ended the telling: the tabs after it were never told, and the open, and
    with it the writer's change, failed."""
    from utk_curio.backend.app.collaboration.dataflow_docs import by_curio, live, write

    from ._ydoc_client import RELOAD_EVENT

    def named(name: str) -> None:
        spec = live(room.owner_key, room.project_id)
        spec["dataflow"]["name"] = name
        write(room.owner_key, room.project_id, spec, by_curio(room.owner_key, "test"))

    alice, carols = room.tab("alice"), [room.tab("carol"), room.tab("carol")]
    for tab in (alice, *carols):
        assert tab.sync()["ok"] is True
    old = alice.doc_id
    entry = room.server_doc()
    path = room.docs._segment_files(entry.log_dir(), entry.segment)[1]
    with open(path, "ab") as log:  # a write cut short, left behind
        log.write(b"\x40\x00\x01")
    named("First")
    _the_rule_fails_once(room, monkeypatch)
    assert alice.edit(_type("# alice\n")) == [{"ok": False, "error": "not_applied"}]
    assert room.docs._open_entry(room.project_id) is None, "the doc was put back from a log that replays short"
    for tab in (alice, *carols):
        tab.pump()
    socketio = room.docs._socketio
    refused: list = []

    class _FirstTellingFails:
        """The app's SocketIO server, but the first word to reload fails."""

        def __init__(self, server):
            self._server = server

        def emit(self, event, *args, **kwargs):
            if event == RELOAD_EVENT and not refused:
                refused.append(kwargs.get("to"))
                raise ConnectionError("the socket's transport broke")
            return self._server.emit(event, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._server, name)

    monkeypatch.setattr(room.docs, "_socketio", lambda: _FirstTellingFails(socketio()))

    try:
        named("Second")  # opens the doc built anew, telling the tabs of the old one
        failed = None
    except Exception as exc:  # noqa: BLE001 - asserted below
        failed = exc

    new = room.pointer()["doc"]
    assert new != old, "the doc was not built anew"
    assert refused, "no word to reload was sent"
    assert failed is None, f"the writer's change failed with the word to one tab: {failed!r}"
    told = []
    for tab in (alice, *carols):
        tab.pump()
        told.append([event["args"][0] for event in tab.events if event["name"] == RELOAD_EVENT])
    word = [{"projectId": room.project_id, "docId": new}]
    assert sorted(told, key=len) == [[], word, word], (
        f"a tab of the doc that was replaced, whose word did not fail, was not told to reload: {told}"
    )
    assert room.live()["dataflow"]["name"] == "Second"


def test_a_doc_built_anew_carries_its_old_logs_changes_in_with_no_version_of_their_own(room, monkeypatch):
    """alice's tab adds a node, a version of the history, logged and not yet
    in the file, when a backend stops in the middle of its next append; the
    doc's next open cannot cut its log back, so it builds the doc anew,
    whose new log takes what the old one holds past the file as its first
    change. That change makes no version: alice's holds it already. Before,
    the history gained a second "Node added", by no one, after hers."""
    from utk_curio.backend.app.collaboration import history

    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    old = alice.doc_id
    assert alice.edit(_add_a_node)[0]["ok"] is True  # logged, not in the file yet
    entry = room.server_doc()
    _, path = room.docs._segment_files(entry.log_dir(), entry.segment)
    room.docs.reset_for_tests()  # the backend stopped in the middle of its next append
    with open(path, "ab") as log:
        log.write(b"\x40\x00\x01")
    cuts = _CutsFail(monkeypatch, room.docs)
    bob = room.tab("bob")
    assert bob.sync()["ok"] is True  # the doc opens, built anew from its log
    assert cuts.failed, "the open never tried to cut the log back"
    new = room.pointer()["doc"]
    assert new != old, "the doc was not built anew"
    assert "added" in [node["id"] for node in bob.dataflow()["nodes"]], "the doc built anew lost alice's node"

    points = history.points(room.owner_key, room.project_id)
    assert any(point.get("doc") == old and point.get("what") == "Node added" for point in points), (
        "alice's version of her node is gone"
    )
    again = [point for point in points if point.get("doc") == new]
    assert again == [], f"the doc built anew made a version of what its old log held: {again}"


def test_an_open_that_fails_before_its_pointer_names_the_doc_it_built_leaves_no_log_of_it(room, monkeypatch):
    """The doc's state is lost, so its next open builds it anew, and the
    write of the pointer that would name the new doc fails, as on a full
    disk: bob's start is answered that the doc cannot be opened now, and so
    is the start his tab asks again. No log of a doc that no pointer names
    is left behind. Before, each failed open left its new doc's log folder,
    one more each time a start was asked again."""
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    (room.folder() / room.docs.POINTER_FILE).unlink()  # the doc's state is lost
    room.docs.reset_for_tests()
    logs = set(room.docs.doc_ids_in(room.folder()))
    failed = _pointer_writes_fail(room, monkeypatch, times=None)

    for _start in range(2):  # the start, and the start asked again
        assert room.tab("bob").sync() == {"ok": False, "error": "unavailable"}

    assert len(failed) == 2, f"{len(failed)} pointer writes failed, not each open's"
    assert set(room.docs.doc_ids_in(room.folder())) == logs, "a failed open left the log of a doc no pointer names"


def _grown_with_a_change_in_its_log_alone(room, monkeypatch) -> str:
    """As in the test of a grown doc built anew: alice's tabs typed and took
    out forty lines, so her doc grew, and her last change is in its log
    alone when the backend stops. The doc's id."""
    from ._ydoc_client import DocClient

    monkeypatch.setattr(room.docs, "REBUILD_FLOOR_BYTES", 0)
    monkeypatch.setattr(room.docs, "GROWN_TOO_LARGE", 1.5)
    socket = room.socket("alice")
    old = tab = None
    for session in range(40):
        tab = DocClient(socket, room.project_id)
        assert tab.sync()["ok"] is True
        old = old or tab.doc_id
        line = f"# session {session}\n"
        tab.edit(_type(line))
        tab.edit(_taken_out(line))
    assert tab.edit(_type("# kept\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    return old


def _kept_from_before_join_code_with_a_change_in_its_log_alone(room, monkeypatch) -> str:
    """As in the test of a doc built anew for its saved joins: a doc kept by
    a Curio that read a Spatial Join as it was saved holds alice's change in
    its log alone when the backend stops, and this Curio reads the join
    with its code. The doc's id."""
    from utk_curio.backend.app.projects import saved_joins

    converted_spec, converted_dataflow = saved_joins.converted_spec, saved_joins.converted_dataflow
    # The Curio that made the doc read the join as it was saved.
    monkeypatch.setattr(saved_joins, "converted_spec", lambda spec: spec)
    monkeypatch.setattr(saved_joins, "converted_dataflow", lambda dataflow: dataflow)
    room.write_elsewhere({**SPEC, "dataflow": {**SPEC["dataflow"], "nodes": SPEC["dataflow"]["nodes"] + [SAVED_JOIN]}})
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    assert alice.edit(_type("# kept\n"))[0]["ok"] is True  # logged, not in the file yet
    room.docs.reset_for_tests()  # the backend stopped before it wrote the file
    monkeypatch.setattr(saved_joins, "converted_spec", converted_spec)
    monkeypatch.setattr(saved_joins, "converted_dataflow", converted_dataflow)
    return alice.doc_id


#: How each doc that its next open builds anew, taking what its log holds
#: past the file in as the new log's first record, comes to be.
BUILT_ANEW_AT_OPEN = {
    "grown": _grown_with_a_change_in_its_log_alone,
    "saved-joins": _kept_from_before_join_code_with_a_change_in_its_log_alone,
}


@pytest.mark.parametrize("built_anew", sorted(BUILT_ANEW_AT_OPEN))
def test_an_open_whose_carry_in_cannot_be_logged_leaves_the_old_doc_named_and_no_log_of_the_new_one(
        room, monkeypatch, built_anew):
    """alice's change is in her doc's log alone when the backend stops, and
    the doc's next open builds it anew, as it grew too large or holds a
    join saved before joins had code: the new log takes her change in as
    its first record, whose write fails, as on a full disk. bob's start is
    answered that the doc cannot be opened now; the pointer still names
    the old doc, whose log is as it was, and no log of the new doc is left.
    His next start, the disk taking writes again, opens the doc built anew
    with her change. What #1696 built, which no test drove on these paths."""
    from ._support import log_fails

    old = BUILT_ANEW_AT_OPEN[built_anew](room, monkeypatch)
    folder = room.folder() / room.docs.LOG_DIR / old

    def segments() -> dict:
        return {path.name: path.read_bytes() for path in folder.iterdir() if path.suffix in (".bin", ".updates")}

    before, logs = segments(), set(room.docs.doc_ids_in(room.folder()))
    failed = log_fails(monkeypatch, room.docs)

    assert room.tab("bob").sync() == {"ok": False, "error": "unavailable"}

    assert failed, "the doc built anew never wrote what it carried in"
    assert room.pointer()["doc"] == old, "the pointer names a doc built anew whose log lacks what it carried in"
    assert segments() == before, "the failed open changed the old doc's log"
    assert set(room.docs.doc_ids_in(room.folder())) == logs, "the failed open left the log of a doc no pointer names"
    bob = room.tab("bob")
    assert bob.sync()["ok"] is True  # the disk takes writes again
    assert room.pointer()["doc"] != old, "the doc was not built anew"
    assert _code(bob.dataflow()) == "# kept\nx = 1\n", "the doc built anew lost her change"


def test_forgetting_every_doc_marks_each_closed_under_its_lock(room):
    """A thread holds the open doc's lock, at work on it, when the tests'
    reset forgets every doc, as a backend that stopped: the doc is marked
    closed only once that thread lets its lock go, so no work on it sees
    the doc close under it. Before, the reset marked it closed at once,
    without its lock."""
    alice = room.tab("alice")
    assert alice.sync()["ok"] is True
    entry = room.server_doc()
    holding, done = threading.Event(), threading.Event()

    def at_work() -> None:
        with entry.lock:
            holding.set()
            done.wait(10)

    worker = threading.Thread(target=at_work)
    worker.start()
    assert holding.wait(10), "the worker never took the doc's lock"
    reset = threading.Thread(target=room.docs.reset_for_tests)
    reset.start()
    try:
        reset.join(2)
        closed_while_held = entry.closed
    finally:
        done.set()
        worker.join(10)
        reset.join(10)

    assert not closed_while_held, "the reset marked the doc closed while another thread held its lock"
    assert not reset.is_alive() and entry.closed, "the reset did not close the doc once its lock was let go"
    assert room.docs._open_entry(room.project_id) is None
