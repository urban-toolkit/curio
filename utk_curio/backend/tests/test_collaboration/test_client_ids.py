"""Whose client id a tab writes under (``collaboration/client_ids.py``, the
door in ``dataflow_docs.py``).

A Yjs client writes each struct under its client id, at that id's next clock,
and yrs takes a struct at a clock it holds as one it has. So a struct another
tab sent under her id at her next clock took that clock from her: the server
dropped her next keys as held, landed the one after where his struct lay,
named after her, and her tab showed them where she typed. Each client id of a
doc is now bound once: to the server (the doc's own, an agent's), to the
person whose socket first named it (in its presence or in an update), or, for
an id the doc held before it kept its bindings, to no one. The door refuses a
struct that would move the clock of an id bound to anyone else, and the doc
drops a presence under another person's id.

alice owns the dataflow, bob and erin are editors she invited, and carol
watches. Each test runs tabs that are each a pycrdt doc syncing over a
Flask-SocketIO test client (``_ydoc_client.py``). Each test imports what main
lacks inside itself, so a checkout without the bindings fails here test by
test, at its own check.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from pycrdt import Map

from ._support import NAMESPACE, connect, invite, join, make_project, make_user

#: alice's dataflow: her node and his, each a line of code.
SPEC = {
    "dataflow": {
        "nodes": [
            {"id": "hers", "type": "curio.builtin/code", "x": 10, "y": 20, "content": "x = 1\n",
             "out": "DATAFRAME", "in": "DEFAULT", "goal": "", "metadata": {"keywords": []}},
            {"id": "his", "type": "curio.builtin/code", "x": 300, "y": 20, "content": "y = 2\n",
             "out": "DATAFRAME", "in": "DEFAULT", "goal": "", "metadata": {"keywords": []}},
        ],
        "edges": [],
        "name": "Shared", "task": "", "timestamp": 1, "provenance_id": "Shared",
    },
}
#: Each node's code as the spec holds it.
CODE = {"hers": "x = 1\n", "his": "y = 2\n"}
#: Where a tab points, and where a crafted state says it points.
OWN = {"x": 1, "y": 1, "t": 1}
FORGED = {"x": 9, "y": 9, "t": 9}
#: The file beside a doc's log that keeps its bindings, a JSON line each.
BINDINGS = "clients.jsonl"


class _Room:
    """alice's dataflow, with a way to open a tab of it for anyone."""

    def __init__(self, application, socketio, users, tokens, project_id):
        self.application = application
        self.socketio = socketio
        self.users = users
        self.tokens = tokens
        self.project_id = project_id
        self.owner_key = str(users["alice"].id)
        self.day = "2026-11-30"

    @property
    def docs(self):
        from utk_curio.backend.app.collaboration import dataflow_docs

        return dataflow_docs

    def socket(self, name: str):
        socket = connect(self.socketio, self.application, self.tokens[name])
        ack = join(socket, self.project_id)
        assert ack["ok"] is True, ack
        socket.get_received(namespace=NAMESPACE)
        return socket

    def tab(self, name: str, *, synced: bool = True):
        """A tab of *name*'s, its doc's client id a new one, as each page load's is."""
        from ._ydoc_client import DocClient

        tab = DocClient(self.socket(name), self.project_id)
        if synced:
            ack = tab.sync()
            assert ack["ok"] is True, ack
        return tab

    def entry(self):
        entry = self.docs._open_entry(self.project_id)
        assert entry is not None, "the server holds no doc of the dataflow"
        return entry

    def flow(self) -> dict:
        """The dataflow as the server holds it now."""
        return self.docs.read(self.owner_key, self.project_id)["dataflow"]

    def clocks(self) -> dict:
        """Each client's next clock in the server's doc."""
        entry = self.entry()
        with entry.lock:
            return self.docs._clocks(entry.doc)

    def server_id(self) -> int:
        return self.entry().doc.client_id

    def restart(self) -> None:
        """The backend stops and starts again: what it kept is on disk."""
        self.docs.reset_for_tests()

    def bindings_file(self):
        """Where the live doc keeps its bindings."""
        from utk_curio.backend.app.projects import storage

        folder = storage.project_dir(self.owner_key, self.project_id)
        pointer = json.loads((folder / self.docs.POINTER_FILE).read_text(encoding="utf-8"))
        return folder / self.docs.LOG_DIR / pointer["doc"] / BINDINGS


@pytest.fixture()
def room(doc_app, monkeypatch):
    application, socketio = doc_app
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import storage

    users, tokens = {}, {}
    for name in ("alice", "bob", "erin", "carol"):
        users[name], session = make_user(name)
        tokens[name] = session.token
    project_id = make_project(users["alice"])
    invite(project_id, users["alice"], users["bob"])
    invite(project_id, users["alice"], users["erin"])
    storage.write_spec(str(users["alice"].id), project_id, SPEC)
    room = _Room(application, socketio, users, tokens, project_id)
    monkeypatch.setattr(dataflow_docs, "_today", lambda: room.day)
    return room


def _type(text: str, node: str = "hers"):
    """A change that types *text* at the end of *node*'s code."""

    def change(doc):
        content = doc.get("nodes", type=Map)[node]["content"]
        content.insert(len(str(content)), text)

    return change


def _typed(tab, text: str, node: str = "hers") -> list:
    """*tab* types *text* at the end of *node*'s code, a key an update, as the
    canvas sends them; the acks."""
    acks = []
    for key in text:
        acks += tab.edit(_type(key, node))
    return acks


def _code(dataflow: dict, node: str) -> str:
    return next(n for n in dataflow["nodes"] if n["id"] == node)["content"]


def _forged(room, client: int, node: str = "his", text: str = "EVIL") -> bytes:
    """A crafted tab's update: *text* typed at the end of *node*'s code by a
    doc that writes as *client*, so its struct starts at that client's next
    clock on the server."""
    from pycrdt import Doc

    entry = room.entry()
    forger = Doc(client_id=client)
    with entry.lock:
        forger.apply_update(entry.doc.get_update())
    before = forger.get_state()
    with forger.transaction():
        content = forger.get("nodes", type=Map)[node]["content"]
        content.insert(len(str(content)), text)
    return forger.get_update(before)


def _number(value: int) -> bytes:
    out = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        out.append(byte | 0x80 if value else byte)
        if not value:
            return bytes(out)


def _text(value: str) -> bytes:
    data = value.encode("utf-8")
    return _number(len(data)) + data


def _collected(client: int, clock: int, length: int) -> bytes:
    """An update of one collected struct (GC) of *client* at *clock*, *length*
    clocks long: what a doc holds of deleted content it let go."""
    return _number(1) + _number(1) + _number(client) + _number(clock) + b"\x00" + _number(length) + _number(0)


def _deleted_content(client: int, clock: int, length: int) -> bytes:
    """An update of one item of deleted content of *client* at *clock*,
    *length* clocks long, under the key "k" of a root map "zz"."""
    return (_number(1) + _number(1) + _number(client) + _number(clock) + bytes([1 | 0x20]) + _number(1)
            + _text("zz") + _text("k") + _number(length) + _number(0))


def _as_answer(update: bytes) -> bytes:
    """*update* framed as a sync step 2, as a tab answers the server's step 1."""
    from pycrdt import YMessageType, YSyncMessageType, write_message

    return bytes([YMessageType.SYNC, YSyncMessageType.SYNC_STEP2]) + write_message(update)


def _presence(states: dict) -> bytes:
    """An awareness message setting each client's state at its clock
    (``{client: (clock, state)}``), ``None`` a removal, as any socket can send one."""
    from pycrdt import Encoder, create_awareness_message

    encoder = Encoder()
    encoder.write_var_uint(len(states))
    for client, (clock, state) in states.items():
        encoder.write_var_uint(client)
        encoder.write_var_uint(clock)
        encoder.write_var_string(json.dumps(state, separators=(",", ":")))
    return create_awareness_message(encoder.to_bytes())


def _server_states(room) -> dict:
    return room.entry().awareness.states


def _refused(acks) -> bool:
    """Whether the server refused the updates these acks answer, as the door refuses one."""
    return bool(acks) and all(ack.get("ok") is False and ack.get("error") == "invalid_message" for ack in acks)


def _refusals_naming(caplog, client: int) -> list[str]:
    """The log lines of refused updates that name *client*."""
    return [record.getMessage() for record in caplog.records
            if "was refused" in record.getMessage() and str(client) in record.getMessage()]


def _server_writes(room, text: str, node: str = "his") -> None:
    """A writer on the server (a person's save, an agent's write) adds *text*
    to *node*'s code: a transaction under the server doc's own client id."""
    spec = room.docs.live(room.owner_key, room.project_id)
    changed = next(n for n in spec["dataflow"]["nodes"] if n["id"] == node)
    changed["content"] = changed["content"] + text
    room.docs.write(room.owner_key, room.project_id, spec, room.docs.person(room.owner_key, "save"))


def _points_naming(room, name: str, node: str) -> list:
    """The history's points named after *name* that hold a change of
    *node*'s code, the typing under way made points first."""
    from utk_curio.backend.app.collaboration import history

    entry = room.entry()
    with entry.lock:
        history.close_typing(entry)
    account = str(room.users[name].id)
    return [point for point in history.points(room.owner_key, room.project_id)
            if str((point.get("by") or {}).get("account")) == account
            and any(note.get("node") == node for note in point.get("notes") or [])]


def _keys_stay_hers(room, tab, typed: str, *, name: str = "alice", node: str = "hers") -> None:
    """The harm checks: each key *tab* typed in *node* landed there on the
    server, in order, the tab and the server hold the same code in every
    node, and no point named after *name* holds a change of another node."""
    server = room.flow()
    assert _code(server, node) == CODE[node] + typed, (
        f"a key of {name}'s was lost or moved: the server's {node} holds {_code(server, node)!r}"
    )
    held = tab.dataflow()
    assert {n["id"]: n["content"] for n in held["nodes"]} == {n["id"]: n["content"] for n in server["nodes"]}, (
        f"{name}'s tab and the server differ"
    )
    for other in CODE:
        if other != node:
            assert _points_naming(room, name, other) == [], f"a point named after {name} holds a change of {other}"


def _back(room, tab, name: str) -> dict:
    """*tab*'s connection, which dropped, comes back, as the canvas's does: a
    new socket of *name*'s, joined to the room, and a new sync of the doc the
    tab holds, under its client id; the sync's ack."""
    tab.socket = room.socket(name)
    return tab.sync()


def _drop_bindings(room, client=None) -> None:
    """The bindings file as a doc logged before it was kept leaves it: with
    no line for *client*, or with none at all. Main keeps no such file."""
    path = room.bindings_file()
    if not path.exists():
        return
    if client is None:
        path.unlink()
        return
    kept = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            if json.loads(line).get("client") == client:
                continue
        except ValueError:
            pass  # a line that does not read stays, as the doc's own reader leaves it
        kept.append(line + "\n")
    path.write_text("".join(kept), encoding="utf-8")


# ---------------------------------------------------------------------------
# Attacks: each through the socket, his update refused and her keys hers
# ---------------------------------------------------------------------------

def test_his_struct_at_her_next_clock_is_refused_and_her_keys_land_in_her_node(room, caplog):
    """(a) bob's crafted tab sends a struct under alice's client id at exactly
    her next clock, a word at the end of his node. Nothing waits, so the
    door let it in: the server dropped her next four keys as held and landed
    her fifth in his node, named after her. Her id is hers: his struct is
    refused, and her keys land in her node."""
    alice, bob = room.tab("alice"), room.tab("bob")
    _typed(alice, "a")
    bob.pump()
    ack = bob.release(_forged(room, alice.doc.client_id))
    _typed(alice, "bcdef")

    _keys_stay_hers(room, alice, "abcdef")
    assert "EVIL" not in _code(room.flow(), "his"), "his struct under her client id landed"
    assert _refused([ack]), f"the doc took a struct under her client id: {ack}"
    assert _refusals_naming(caplog, alice.doc.client_id), "no log line names the client his struct took"


def test_his_struct_at_her_first_clock_after_only_her_presence_is_refused(room, caplog):
    """(b) Her presence names her client id to the room before her first key.
    bob's crafted tab writes under it at its first clock: the door let it in,
    and her first keys were dropped. Her presence bound it to her first."""
    alice, bob = room.tab("alice"), room.tab("bob")
    assert alice.set_presence({"pointer": OWN}) == {"ok": True}
    assert alice.doc.client_id in bob.others(), "her presence did not reach his tab"
    assert alice.doc.client_id not in room.clocks(), "her tab wrote before its presence"

    ack = bob.release(_forged(room, alice.doc.client_id))
    _typed(alice, "ab")

    _keys_stay_hers(room, alice, "ab")
    assert _refused([ack]), f"the doc took a struct under her client id: {ack}"
    assert _refusals_naming(caplog, alice.doc.client_id)


@pytest.mark.parametrize("crafted", [_collected, _deleted_content], ids=["collected", "deleted-content"])
def test_a_struct_of_no_content_he_sends_under_her_id_is_refused(room, caplog, crafted):
    """(c, d) A collected struct or an item of deleted content moves a
    client's clock as typed text does: four clocks of hers his, her next four
    keys were dropped and her fifth lost with them."""
    alice, bob = room.tab("alice"), room.tab("bob")
    _typed(alice, "a")
    ack = bob.release(crafted(alice.doc.client_id, room.clocks()[alice.doc.client_id], 4))
    _typed(alice, "bcdef")

    _keys_stay_hers(room, alice, "abcdef")
    assert _refused([ack]), f"the doc took a struct under her client id: {ack}"
    assert _refusals_naming(caplog, alice.doc.client_id)


def test_his_struct_at_her_next_clock_while_she_is_away_is_refused_and_her_held_keys_land(room, caplog):
    """(e) Her socket drops while she types: bob's crafted tab writes under
    her client id meanwhile, and her reconnect's sync answer, which carries
    her keys, was dropped as held. Her id stays hers while she is away."""
    alice, bob = room.tab("alice"), room.tab("bob")
    _typed(alice, "a")
    alice.hold(_type("bcd"))
    alice.socket.disconnect(namespace=NAMESPACE)
    bob.pump()
    ack = bob.release(_forged(room, alice.doc.client_id))

    assert _back(room, alice, "alice")["ok"] is True
    _answer, answered = alice.answers[-1]

    _keys_stay_hers(room, alice, "abcd")
    assert answered.get("ok") is True, answered
    assert _refused([ack]), f"the doc took a struct under her client id while she was away: {ack}"
    assert _refusals_naming(caplog, alice.doc.client_id)


def _past_server_id(room, alice, bob) -> int:
    """A client id the server wrote under, before a restart gave its doc another."""
    _server_writes(room, "# the server's\n")
    past = room.server_id()
    assert past in room.clocks()
    room.restart()
    for tab in (alice, bob):
        assert tab.sync()["ok"] is True
    assert room.server_id() != past, "the restarted doc kept its client id"
    return past


def test_his_struct_under_a_past_server_id_is_refused(room, caplog):
    """(f) A restart gives the server's doc a new client id; the old one is
    still the server's, and no tab writes under it."""
    alice, bob = room.tab("alice"), room.tab("bob")
    past = _past_server_id(room, alice, bob)
    before = room.clocks()[past]

    ack = bob.release(_forged(room, past))

    assert room.clocks()[past] == before, "his struct moved the clock of a client the server wrote under"
    assert "EVIL" not in _code(room.flow(), "his")
    assert _refused([ack]), ack
    assert _refusals_naming(caplog, past)


def test_no_tab_writes_or_sets_a_presence_under_the_servers_own_id(room):
    """(g) The server's own client id: a struct under it was refused already
    (#1667); a presence under it reached every tab."""
    alice, bob = room.tab("alice"), room.tab("bob")
    server = room.server_id()

    assert bob.send(_presence({server: (5, {"pointer": FORGED})})) == {"ok": True}
    ack = bob.release(_forged(room, server))

    assert server not in alice.others(), "a presence under the server's own client id reached her tab"
    assert server not in _server_states(room)
    assert _refused([ack]), ack


def test_a_doc_that_opens_again_under_a_client_id_a_tab_holds_takes_another(room, monkeypatch):
    """No person ever holds the server's id: a doc that opens again and draws
    the client id one of its tabs writes under takes another, so that tab's
    next keys are hers and land, never the server's, which the door refuses
    from a tab."""
    from pycrdt import Doc

    from utk_curio.backend.app.collaboration import doc_mapping

    alice = room.tab("alice")
    _typed(alice, "a")
    drawn = [alice.doc.client_id]
    made = doc_mapping.new_doc

    def new_doc():
        if drawn:
            return Doc(allow_multithreading=True, client_id=drawn.pop())
        return made()

    monkeypatch.setattr(doc_mapping, "new_doc", new_doc)
    room.restart()
    assert alice.sync()["ok"] is True
    acks = _typed(alice, "b")

    assert room.server_id() != alice.doc.client_id, "the server's doc writes under her client id"
    assert all(ack.get("ok") for ack in acks), acks
    assert _code(room.flow(), "hers") == CODE["hers"] + "ab"


def test_his_presence_under_her_id_is_dropped_while_she_is_here_and_once_she_left(room):
    """(h) His presence, or its removal, under her client id is dropped while
    her socket is here. Once it left, the doc took his state under her id,
    and her own came back to a state his socket held: hers never showed
    again. Her id stays hers."""
    alice, bob, carol = room.tab("alice"), room.tab("bob"), room.tab("carol")
    her = alice.doc.client_id
    assert alice.set_presence({"pointer": OWN}) == {"ok": True}
    bob.send(_presence({her: (50, {"pointer": FORGED})}))
    bob.send(_presence({her: (51, None)}))
    assert carol.others()[her]["pointer"] == OWN, "his state or removal under her id reached a tab"

    alice.socket.disconnect(namespace=NAMESPACE)
    bob.send(_presence({her: (60, {"pointer": FORGED})}))
    assert her not in carol.others(), "his state under her id reached a tab once she left"

    assert _back(room, alice, "alice")["ok"] is True
    assert alice.set_presence({"pointer": OWN}) == {"ok": True}
    seen = carol.others()[her]
    assert seen["pointer"] == OWN and seen["user"]["user_id"] == room.users["alice"].id, seen


def test_his_presence_under_a_watchers_id_is_dropped_once_the_watcher_left(room):
    """(h) A watcher writes nothing, but its client id is its own all the same."""
    bob, carol, alice = room.tab("bob"), room.tab("carol"), room.tab("alice")
    hers = carol.doc.client_id
    assert carol.set_presence({"pointer": OWN}) == {"ok": True}
    carol.socket.disconnect(namespace=NAMESPACE)

    bob.send(_presence({hers: (60, {"pointer": FORGED})}))
    assert hers not in alice.others(), "his state under a watcher's id reached a tab"

    assert _back(room, carol, "carol")["ok"] is True
    assert carol.set_presence({"pointer": OWN}) == {"ok": True}
    assert alice.others()[hers]["pointer"] == OWN


def test_no_tab_sets_a_presence_under_the_id_of_an_agent_that_left(room, monkeypatch):
    """(h) An agent's presence is the server's: no tab sets it while the agent
    works, and none takes its id once it left."""
    from utk_curio.backend.app.collaboration import agent_peers

    monkeypatch.setattr(agent_peers, "BACKGROUND", False)
    alice, bob = room.tab("alice"), room.tab("bob")
    agent_peers.reset_for_tests()
    try:
        with agent_peers.at_work(room.owner_key, room.project_id, attachment_id="att-1",
                                 coord="agent.curio.node-builder@1", name="Node Builder", category="node",
                                 asked_by=agent_peers.asker(room.users["alice"])) as peer:
            agent = peer.client_id
            assert agent in alice.others()
        assert agent not in alice.others(), "the agent's presence stayed after it left"

        bob.send(_presence({agent: (10 ** 6, {"pointer": FORGED})}))

        assert agent not in alice.others(), "a tab set a presence under the id of an agent that left"
    finally:
        agent_peers.reset_for_tests()


def test_an_id_no_binding_line_names_is_no_ones_and_her_next_tab_types_on(room, caplog):
    """(i) A line lost: an id the doc holds structs under that no line binds
    is no one's. His struct under it is refused, her old tab is told its key
    was not kept, and her next tab, under a new id, types on."""
    alice, bob = room.tab("alice"), room.tab("bob")
    _typed(alice, "a")
    _drop_bindings(room, alice.doc.client_id)
    room.restart()
    for tab in (alice, bob):
        assert tab.sync()["ok"] is True

    ack = bob.release(_forged(room, alice.doc.client_id))

    assert "EVIL" not in _code(room.flow(), "his"), "his struct under an id no line binds landed"
    assert _refused([ack]), ack
    told = _typed(alice, "b")
    assert _refused(told), f"a key under an id no line binds was kept: {told}"
    again = room.tab("alice")
    assert all(ack.get("ok") for ack in _typed(again, "c"))
    assert _code(room.flow(), "hers") == CODE["hers"] + "ac"


def test_his_update_framed_as_a_sync_answer_under_her_id_is_refused(room, caplog):
    """(j) An editor's tab answers the server's step 1 at every sync too: a
    sync answer of his under her client id is his update, refused."""
    alice, bob = room.tab("alice"), room.tab("bob")
    _typed(alice, "a")
    bob.pump()
    ack = bob.send(_as_answer(_forged(room, alice.doc.client_id)))
    _typed(alice, "bcdef")

    _keys_stay_hers(room, alice, "abcdef")
    assert _refused([ack]), f"the doc took his sync answer under her client id: {ack}"
    assert _refusals_naming(caplog, alice.doc.client_id)


def test_his_update_framed_as_a_sync_answer_under_a_past_server_id_is_refused(room, caplog):
    """(j) What the owner's sync answer may restore of a lost change, an
    editor's may not."""
    alice, bob = room.tab("alice"), room.tab("bob")
    past = _past_server_id(room, alice, bob)
    before = room.clocks()[past]

    ack = bob.send(_as_answer(_forged(room, past)))

    assert room.clocks()[past] == before, "his sync answer moved the clock of a client the server wrote under"
    assert _refused([ack]), ack
    assert _refusals_naming(caplog, past)


def _scratch(doc) -> None:
    doc.get("scratch", type=Map)["k"] = 1


@pytest.mark.parametrize("who", ["alice", "erin"], ids=["owner", "editor"])
def test_a_first_loads_held_change_binds_its_id_before_its_presence(room, caplog, who):
    """(k) A first load's change made before its sync's answer goes in its
    sync answer, before its presence names its id: that answer binds the id
    to its sender, and bob's struct under it right after the relay is refused."""
    bob = room.tab("bob")
    tab = room.tab(who, synced=False)
    tab.hold(_scratch)
    assert tab.sync()["ok"] is True
    assert tab.doc.client_id in room.clocks(), "the first load's held change did not land"
    bob.pump()

    ack = bob.release(_forged(room, tab.doc.client_id))
    _typed(tab, "ab")

    _keys_stay_hers(room, tab, "ab", name=who)
    assert _refused([ack]), f"the doc took a struct under the first load's client id: {ack}"
    assert _refusals_naming(caplog, tab.doc.client_id)


# ---------------------------------------------------------------------------
# Honest flows
# ---------------------------------------------------------------------------

def test_two_tabs_of_one_person_type_in_turns_and_in_one_batch(room, monkeypatch):
    from .test_doc_batches import _Burst

    first, second = room.tab("alice"), room.tab("alice")
    acks = _typed(first, "a")
    second.pump()
    acks += _typed(second, "b")
    first.pump()
    acks += _typed(first, "c")
    assert acks and all(ack.get("ok") for ack in acks), acks
    second.pump()
    burst = _Burst(SimpleNamespace(docs=room.docs, project_id=room.project_id), monkeypatch)
    burst.run(lambda: first.edit(_type("d")), lambda: second.edit(_type("e")))

    hers = _code(room.flow(), "hers")
    assert hers in (CODE["hers"] + "abcde", CODE["hers"] + "abced"), hers
    assert _code(first.dataflow(), "hers") == _code(second.dataflow(), "hers") == hers


def test_a_reconnect_lands_her_held_keys_in_its_sync_answer_and_sent_merged(room):
    from pycrdt import merge_updates

    alice = room.tab("alice")
    _typed(alice, "a")
    held = [alice.hold(_type("b")), alice.hold(_type("c"))]

    assert alice.reconnect(room.application, room.tokens["alice"])["ok"] is True
    _answer, answered = alice.answers[-1]
    merged = alice.release(merge_updates(*held))

    assert answered.get("ok") is True and merged.get("ok") is True, (answered, merged)
    assert _code(room.flow(), "hers") == CODE["hers"] + "abc"


def test_a_reloaded_tab_types_under_its_new_id(room):
    alice = room.tab("alice")
    _typed(alice, "a")
    alice.socket.disconnect(namespace=NAMESPACE)
    again = room.tab("alice")

    acks = _typed(again, "b")

    assert again.doc.client_id != alice.doc.client_id
    assert all(ack.get("ok") for ack in acks), acks
    assert _code(room.flow(), "hers") == CODE["hers"] + "ab"


def test_a_server_write_between_her_keys_leaves_hers_and_its_own_in_place(room):
    alice = room.tab("alice")
    acks = _typed(alice, "a")
    _server_writes(room, "# the server's\n")
    acks += _typed(alice, "b")

    assert all(ack.get("ok") for ack in acks), acks
    assert _code(room.flow(), "hers") == CODE["hers"] + "ab"
    assert _code(room.flow(), "his") == CODE["his"] + "# the server's\n"
    assert _code(alice.dataflow(), "his") == _code(room.flow(), "his")


def test_after_a_restart_both_tabs_type_on_under_their_ids(room):
    alice, bob = room.tab("alice"), room.tab("bob")
    acks = _typed(alice, "a") + _typed(bob, "z", node="his")
    room.restart()
    for tab in (alice, bob):
        assert tab.sync()["ok"] is True
    acks += _typed(alice, "b") + _typed(bob, "y", node="his")

    assert all(ack.get("ok") for ack in acks), acks
    flow = room.flow()
    assert (_code(flow, "hers"), _code(flow, "his")) == (CODE["hers"] + "ab", CODE["his"] + "zy")


def test_a_tab_open_across_the_bindings_deploy_is_refused_at_its_next_key_and_its_reload_types_on(room):
    """A doc logged before it kept its bindings holds ids no line binds: each
    is no one's. Her tab open across that deploy is refused at its next key;
    the canvas then offers a reload, whose new tab types on."""
    alice = room.tab("alice")
    _typed(alice, "a")
    _drop_bindings(room)
    room.restart()
    assert alice.sync()["ok"] is True

    told = _typed(alice, "b")
    assert _refused(told), f"a key under an id no line binds was kept: {told}"
    again = room.tab("alice")
    acks = _typed(again, "c")

    assert all(ack.get("ok") for ack in acks), acks
    assert _code(room.flow(), "hers") == CODE["hers"] + "ac"


def test_a_doc_logged_before_the_bindings_that_no_tab_held_takes_new_tabs_with_no_refusal(room):
    alice = room.tab("alice")
    _typed(alice, "a")
    alice.socket.disconnect(namespace=NAMESPACE)
    _drop_bindings(room)
    room.restart()

    again, bob = room.tab("alice"), room.tab("bob")
    acks = _typed(again, "b") + _typed(bob, "z", node="his")

    assert all(ack.get("ok") for ack in acks), acks
    flow = room.flow()
    assert (_code(flow, "hers"), _code(flow, "his")) == (CODE["hers"] + "ab", CODE["his"] + "z")


def test_a_person_holds_a_capped_count_of_ids_with_no_structs_the_least_recently_named_going_first(room):
    """A person names a new client id with each page load. Past the cap, the
    one named least recently goes, but never one a tab of the doc still
    names: another person may then take it, and no other."""
    from utk_curio.backend.app.collaboration import client_ids

    cap = client_ids.UNWRITTEN_CAP
    bob, carol = room.tab("bob"), room.tab("carol")
    assert bob.set_presence({"pointer": OWN}) == {"ok": True}
    sprayer = room.tab("bob")
    named = [10 ** 6 + i for i in range(cap - 1)]
    assert sprayer.send(_presence({client: (1, {"pointer": FORGED}) for client in named})) == {"ok": True}
    sprayer.socket.disconnect(namespace=NAMESPACE)
    later = room.tab("bob")
    assert later.send(_presence({10 ** 7: (1, {"pointer": FORGED})})) == {"ok": True}

    carol.send(_presence({named[0]: (2, {"pointer": OWN}), named[1]: (2, {"pointer": OWN}),
                          bob.doc.client_id: (99, {"pointer": FORGED})}))

    states = _server_states(room)
    assert states.get(named[0], {}).get("user", {}).get("user_id") == room.users["carol"].id, (
        "the id bob named least recently, its socket gone, was not let go"
    )
    assert named[1] not in states, "another person took an id bob still holds"
    assert states[bob.doc.client_id]["pointer"] == OWN, "the id of bob's tab here went"
    assert states[10 ** 7]["user"]["user_id"] == room.users["bob"].id


def test_a_bindings_file_a_crash_cut_short_reads_to_its_last_whole_line(room):
    """A crash in the middle of a line leaves it cut short: the doc opens on
    the lines before it, and its tabs type on."""
    alice, bob = room.tab("alice"), room.tab("bob")
    _typed(alice, "a")
    path = room.bindings_file()
    with open(path, "a", encoding="utf-8") as file:
        file.write('{"client": 12345, "hol')
    room.restart()
    for tab in (alice, bob):
        assert tab.sync()["ok"] is True

    acks = _typed(alice, "b") + _typed(bob, "z", node="his")

    assert all(ack.get("ok") for ack in acks), acks
    assert _code(room.flow(), "hers") == CODE["hers"] + "ab"
    assert all(line.endswith("}") for line in path.read_text(encoding="utf-8").splitlines())


def test_a_doc_whose_bindings_cannot_be_written_does_not_open_and_opens_once_they_can(room):
    """A doc never opens with client ids it cannot keep: its tabs are told it
    is not available now, and ask again. Once the file can be written, the
    same doc opens, never one built anew."""
    alice = room.tab("alice")
    _typed(alice, "a")
    doc_id = alice.doc_id
    path = room.bindings_file()
    path.unlink(missing_ok=True)
    path.mkdir()
    room.restart()

    assert alice.sync() == {"ok": False, "error": "unavailable"}
    path.rmdir()
    assert alice.sync()["ok"] is True
    assert alice.doc_id == doc_id


def test_the_binding_whose_line_has_the_file_written_again_is_in_it_after_a_restart(room, monkeypatch):
    """The bindings file is written again, without the lines of ids let go,
    once it holds enough lines: here at every line. The binding whose line
    brought it there is in the file written, so once the doc opens again (a
    restart, or her last tab away for a minute) her tab types on under its id."""
    from utk_curio.backend.app.collaboration import client_ids

    monkeypatch.setattr(client_ids, "SPARE_LINES", -10 ** 6)  # the file is written again at every line
    alice = room.tab("alice")
    assert alice.set_presence({"pointer": OWN}) == {"ok": True}
    acks = _typed(alice, "a")
    room.restart()
    assert alice.sync()["ok"] is True

    acks += _typed(alice, "b")

    assert all(ack.get("ok") for ack in acks), f"a key of hers was refused once the doc opened again: {acks}"
    _keys_stay_hers(room, alice, "ab")


def test_a_binding_after_the_cap_let_an_id_go_is_in_the_file_after_a_restart(room, monkeypatch):
    """Past the cap, a page load of hers lets her oldest id go and binds its
    own, a line each, which bring the file to be written again: here with the
    cap at 1 and no spare lines. Her new id is in the file written, so once
    the doc opens again her tab types on under it."""
    from utk_curio.backend.app.collaboration import client_ids

    monkeypatch.setattr(client_ids, "UNWRITTEN_CAP", 1)
    monkeypatch.setattr(client_ids, "SPARE_LINES", 0)
    first = room.tab("alice")
    assert first.set_presence({"pointer": OWN}) == {"ok": True}
    first.socket.disconnect(namespace=NAMESPACE)
    alice = room.tab("alice")
    assert alice.set_presence({"pointer": OWN}) == {"ok": True}
    acks = _typed(alice, "a")
    room.restart()
    assert alice.sync()["ok"] is True

    acks += _typed(alice, "b")

    assert all(ack.get("ok") for ack in acks), f"a key of hers was refused once the doc opened again: {acks}"
    _keys_stay_hers(room, alice, "ab")


def test_a_presence_past_the_cap_while_the_bindings_cannot_be_written_is_dropped(room, monkeypatch, caplog):
    """Past the cap, a page load's presence lets her oldest id go, a line of
    the bindings file. When the file cannot be written just then, that
    presence is dropped and logged, as one whose own line cannot be written,
    and the doc goes on: her tab and bob's type on."""
    from utk_curio.backend.app.collaboration import client_ids

    monkeypatch.setattr(client_ids, "UNWRITTEN_CAP", 1)
    first = room.tab("alice")
    assert first.set_presence({"pointer": OWN}) == {"ok": True}
    first.socket.disconnect(namespace=NAMESPACE)
    bob, alice = room.tab("bob"), room.tab("alice")
    path = room.bindings_file()
    kept = path.read_text(encoding="utf-8")
    path.unlink()
    path.mkdir()  # the file cannot be written now
    try:
        told = alice.set_presence({"pointer": OWN})
    except OSError as error:
        pytest.fail(f"a presence past the cap took its batch down: {error!r}")
    finally:
        path.rmdir()
        path.write_text(kept, encoding="utf-8")

    assert told == {"ok": True}, told
    assert alice.doc.client_id not in _server_states(room), "a presence whose id could not be kept was relayed"
    assert any("could not be kept" in record.getMessage() for record in caplog.records)
    acks = _typed(alice, "a") + _typed(bob, "z", node="his")
    assert all(ack.get("ok") for ack in acks), acks
    flow = room.flow()
    assert (_code(flow, "hers"), _code(flow, "his")) == (CODE["hers"] + "a", CODE["his"] + "z")


def test_a_binding_whose_line_a_full_disk_cut_short_leaves_the_next_line_whole(tmp_path, monkeypatch):
    """A full disk can cut a binding's line short: the binding does not hold,
    and nothing of its line stays in the file. On main what it had written
    stayed, with no end, so the next binding's line joined it, and the file,
    read again (a restart, her last tab away for a minute), dropped both: an
    id memory held bound read as no one's."""
    import errno
    from pathlib import Path

    from utk_curio.backend.app.collaboration import client_ids

    path = tmp_path / client_ids.FILE
    bindings = client_ids.Bindings()
    bindings.load(path, [])
    bindings.bind(1, "account:1", "sid-1")
    cut: list = []

    class _FullDisk:
        """The file as a disk that fills up writes it: half of the first
        write, then no room."""

        def __init__(self, file):
            self._file = file

        def write(self, data):
            if cut:
                return self._file.write(data)
            self._file.write(data[: len(data) // 2])
            cut.append(data)
            raise OSError(errno.ENOSPC, "No space left on device")

        def __getattr__(self, name):
            return getattr(self._file, name)

        def __enter__(self):
            return self

        def __exit__(self, *raised):
            return self._file.__exit__(*raised)

    real_open = open

    def opened(file, mode="r", *args, **kwargs):
        handle = real_open(file, mode, *args, **kwargs)
        return _FullDisk(handle) if Path(file) == path and "a" in mode and not cut else handle

    monkeypatch.setattr(client_ids, "open", opened, raising=False)

    with pytest.raises(OSError):
        bindings.bind(2, "account:2", "sid-2")
    assert cut, "the disk never filled up"
    assert bindings.holder(2) is None
    bindings.bind(3, "account:3", "sid-3")

    again = client_ids.Bindings()
    again.load(path, [])
    assert (again.holder(1), again.holder(2), again.holder(3)) == ("account:1", None, "account:3"), (
        path.read_text(encoding="utf-8")
    )


def test_the_cap_letting_an_id_go_has_the_file_written_again_without_it(tmp_path):
    """Past the cap, her id named least recently goes, and the line that lets
    it go can bring the file to be written again. It is written once the id
    left memory too, so the file written holds every binding but that one,
    and the doc read again holds the id bound to no one. Written before, it
    would bind the id to her again at every reopen."""
    from utk_curio.backend.app.collaboration import client_ids

    cap = client_ids.UNWRITTEN_CAP
    hers = list(range(1, cap + 1))
    path = tmp_path / client_ids.FILE
    # Her ids, then ids bound and let go, as many lines as the file holds
    # before the next line has it written again, whichever way it counts.
    lines = [{"client": client, "holder": "account:1"} for client in hers]
    other = 10 ** 6
    while len(lines) < client_ids.SPARE_LINES + 2 * cap:
        lines += [{"client": other, "holder": "account:2"}, {"client": other, "gone": True}]
        other += 1
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    bindings = client_ids.Bindings()
    bindings.load(path, [])
    assert bindings.holder(hers[0]) == "account:1"

    assert bindings.room_for("account:1", here=set())

    assert bindings.holder(hers[0]) is None
    assert bindings.lines == cap - 1, "the line letting her id go did not have the file written again"
    again = client_ids.Bindings()
    again.load(path, [])
    assert again.holder(hers[0]) is None, "the file written again binds the id the cap let go"
    assert [again.holder(client) for client in hers[1:]] == ["account:1"] * (cap - 1)


def test_a_copy_of_a_dataflow_takes_its_history_but_not_who_held_its_client_ids(room):
    """A copy's doc is built anew from its spec: who held the client ids of
    the dataflow it copies stays the dataflow's."""
    from utk_curio.backend.app.collaboration import history
    from utk_curio.backend.app.projects import storage

    alice = room.tab("alice")
    _typed(alice, "a")
    entry = room.entry()
    with entry.lock:
        history.close_typing(entry)  # her typing is a point of the live doc's log
    copy_id = make_project(room.users["alice"])
    storage.write_spec(room.owner_key, copy_id, SPEC)

    assert history.copy_history(room.owner_key, room.project_id, room.owner_key, copy_id) is True

    copied = storage.project_dir(room.owner_key, copy_id) / room.docs.LOG_DIR
    assert any(copied.rglob("*.updates")), "the copy took no log"
    assert not any(copied.rglob(BINDINGS)), "the copy took who held the dataflow's client ids"


def test_a_new_ids_binding_reaches_the_disk_before_the_log_record_of_its_first_struct(room, monkeypatch):
    """The line binding an id is synced to the disk before the log holds a
    struct of it, so no crash leaves a struct of an id no line binds."""
    from utk_curio.backend.app.collaboration import client_ids

    order: list = []
    synced = client_ids._fsync
    appended = room.docs._append

    def fsync(fd):
        order.append("bindings synced")
        return synced(fd)

    def append(entry, updates):
        order.append("log appended")
        return appended(entry, updates)

    monkeypatch.setattr(client_ids, "_fsync", fsync)
    monkeypatch.setattr(room.docs, "_append", append)
    alice = room.tab("alice")
    order.clear()

    assert all(ack.get("ok") for ack in _typed(alice, "a"))

    assert order[:2] == ["bindings synced", "log appended"], order
    lines = [json.loads(line) for line in room.bindings_file().read_text(encoding="utf-8").splitlines()]
    assert any(line.get("client") == alice.doc.client_id for line in lines), lines
