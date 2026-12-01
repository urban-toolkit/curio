"""A tab's Yjs provider in Python, for the doc tests.

A pycrdt doc that syncs with the server's over a Flask-SocketIO test client, as
the canvas's provider does over socket.io-client: the same ``yjs`` event and
the same y-protocols frames (``collaboration/dataflow_docs.py``). Imported by
the tests' fixtures, never at a test module's top, so a checkout without pycrdt
fails the tests that need it one by one.
"""

from __future__ import annotations

from typing import Optional

from pycrdt import (
    Array,
    Awareness,
    Doc,
    Map,
    YMessageType,
    YSyncMessageType,
    create_awareness_message,
    create_sync_message,
    create_update_message,
    handle_sync_message,
    merge_updates,
    read_message,
)

from ._support import NAMESPACE

EVENT = "yjs"
#: What answers a tab's updates the server queued, once their batch is applied.
KEPT_EVENT = "yjs_kept"
#: What tells a tab of a doc the server built anew since the tab synced it
#: to reload at once (``reloadEvent`` in ``src/contracts/dataflowDoc.json``).
RELOAD_EVENT = "yjs_reload"


class DocClient:
    """One tab's doc of one dataflow, over its socket."""

    def __init__(self, socket, project_id: str, client_id: Optional[int] = None):
        self.socket = socket
        self.project_id = project_id
        self.doc = Doc() if client_id is None else Doc(client_id=client_id)
        self.awareness = Awareness(self.doc)
        self.doc_id = None
        #: The socket's events other than ``yjs``, in the order they came.
        self.events: list = []
        #: Each server step 1 this tab answered, and the ack of its answer.
        self.answers: list = []
        #: Every update the server sent this tab (its step 2 and its
        #: updates), and every update this tab sent, each in order.
        self.received: list[bytes] = []
        self.sent: list[bytes] = []
        #: Every awareness update the server sent this tab, in order.
        self.presences: list[bytes] = []
        self._unsent: list[bytes] = []
        self._remote = False
        self.doc.observe(self._local)

    def _local(self, event) -> None:
        if not self._remote:
            self._unsent.append(event.update)

    def send(self, message: bytes, **extra) -> dict:
        return self.socket.emit(
            EVENT, {"projectId": self.project_id, "message": message, **extra},
            namespace=NAMESPACE, callback=True,
        )

    def sync(self) -> dict:
        """Start the sync, naming the doc it holds, and take what the server sends."""
        extra = {"docId": self.doc_id} if self.doc_id else {}
        ack = self.send(create_sync_message(self.doc), **extra)
        if ack.get("ok"):
            self.doc_id = ack["docId"]
        self.pump()
        return ack

    def pump(self) -> None:
        """Take each message the server sent: apply its updates and awareness,
        and answer its step 1 with what it lacks."""
        for event in self.socket.get_received(NAMESPACE):
            if event["name"] != EVENT:
                self.events.append(event)
                continue
            message = event["args"][0]["message"]
            if message[0] == YMessageType.SYNC and message[1] == YSyncMessageType.SYNC_STEP1:
                answer = handle_sync_message(message[1:], self.doc)
                self.answers.append((answer, self.send(answer)))
            elif message[0] == YMessageType.SYNC:
                self.received.append(read_message(message[2:]))
                self._remote = True
                try:
                    handle_sync_message(message[1:], self.doc)
                finally:
                    self._remote = False
            elif message[0] == YMessageType.AWARENESS:
                self.presences.append(read_message(message[1:]))
                self.awareness.apply_awareness_update(self.presences[-1], "server")

    def edit(self, change) -> list:
        """Make *change* (a function of the doc) in one transaction, as a
        person's edit, and send its update; the acks."""
        with self.doc.transaction():
            change(self.doc)
        unsent, self._unsent = self._unsent, []
        self.sent += unsent
        return [self.send(create_update_message(update)) for update in unsent]

    def hold(self, change) -> bytes:
        """Make *change* in one transaction, as :meth:`edit` does, and send
        nothing yet: its update, which :meth:`release` sends, as a tab offline
        holds its changes until its next sync carries them."""
        self.pump()
        with self.doc.transaction():
            change(self.doc)
        unsent, self._unsent = self._unsent, []
        assert unsent, "the change changed nothing"
        return unsent[0] if len(unsent) == 1 else merge_updates(*unsent)

    def release(self, update: bytes) -> dict:
        """Send *update*, a change :meth:`hold` kept back; the ack."""
        self.sent.append(update)
        return self.send(create_update_message(update))

    def take(self, update: bytes) -> None:
        """Apply *update* as one the server sent: no change of this tab's own,
        so nothing it sends carries it."""
        self._remote = True
        try:
            self.doc.apply_update(update)
        finally:
            self._remote = False

    def reconnect(self, application, token: str) -> dict:
        """Drop this tab's socket and sync again on a new one, signed in with
        *token*, as a tab whose connection came back does: it names the doc it
        holds, and answers the server's step 1 with what the server lacks of
        that doc (:meth:`pump`). The new sync's ack."""
        from ._support import connect, join

        self.socket.disconnect(namespace=NAMESPACE)
        socketio = application.extensions.get("socketio")
        assert socketio is not None, "the app serves no Socket.IO"
        self.socket = connect(socketio, application, token)
        assert join(self.socket, self.project_id)["ok"] is True
        self.socket.get_received(namespace=NAMESPACE)
        return self.sync()

    def kept(self) -> list:
        """The answers to this tab's queued updates the server sent since the
        last call, in the order they came: its :data:`KEPT_EVENT` messages."""
        self.pump()
        kept = [event["args"][0] for event in self.events if event["name"] == KEPT_EVENT]
        self.events = [event for event in self.events if event["name"] != KEPT_EVENT]
        return kept

    def set_presence(self, state) -> dict:
        """Set this tab's awareness state and send it; the ack."""
        self.awareness.set_local_state(state)
        return self.send(create_awareness_message(
            self.awareness.encode_awareness_update([self.doc.client_id])
        ))

    def others(self) -> dict:
        """The awareness states of everyone else, by client id."""
        self.pump()
        return {client: state for client, state in self.awareness.states.items()
                if client != self.doc.client_id}

    def dataflow(self) -> dict:
        from utk_curio.backend.app.collaboration import doc_mapping

        self.pump()
        return doc_mapping.doc_to_dataflow(self.doc)

    def node(self, node_id: str) -> Map:
        return self.doc.get("nodes", type=Map)[node_id]

    def root(self, name: str, kind=Map):
        return self.doc.get(name, type=kind)


def raw_order(doc: Doc, name: str) -> list:
    """An order array as the doc holds it, repeats included."""
    return list(doc.get(name, type=Array))


def synced_tab(application, token: str, project_id: str, client_id: Optional[int] = None) -> DocClient:
    """A tab of *project_id* on *application*, signed in with *token*: joined
    to the dataflow's room and synced with its doc, as the canvas is; its
    doc's client id *client_id*, when given."""
    from ._support import connect, join

    socketio = application.extensions.get("socketio")
    assert socketio is not None, "the app serves no Socket.IO"
    socket = connect(socketio, application, token)
    assert join(socket, project_id)["ok"] is True
    socket.get_received(namespace=NAMESPACE)
    tab = DocClient(socket, project_id, client_id)
    ack = tab.sync()
    assert ack["ok"] is True, ack
    return tab


class Origins:
    """The origin of each transaction that changes a root of the server's doc
    of a dataflow, the doc open, in order."""

    def __init__(self, project_id: str, root: str = "nodes"):
        from utk_curio.backend.app.collaboration import dataflow_docs

        entry = dataflow_docs._open_entry(project_id)
        assert entry is not None, "the server holds no doc of the dataflow"
        self.seen: list = []
        self._subscription = entry.doc.get(root, type=Map).observe_deep(
            lambda events: self.seen.append(events[0].transaction.origin)
        )
