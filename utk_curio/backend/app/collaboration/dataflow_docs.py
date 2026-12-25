"""Each open dataflow's Yjs doc, kept by the server, and its sync with the tabs.

One pycrdt ``Doc`` and one ``Awareness`` per open dataflow live in this
process's memory, each behind a lock of its own. What the doc holds, and how it
maps to and from Trill, is ``doc_mapping.py``.

**The protocol.** The Yjs sync protocol and awareness travel as bytes, framed as
y-protocols frames them (sync 0, with step 1, step 2 and update 0 to 2;
awareness 1), in the ``message`` of a ``yjs`` event on the collaboration
namespace: ``{projectId, message}``. Only a socket that joined the dataflow's
room (``join_session``, ``events.py``) takes part.

* A tab starts with sync step 1, naming the doc it holds as ``docId`` if it
  holds one. The server answers with step 2, with its own step 1 when the tab
  edits, and with everyone's awareness; the ack is ``{ok, docId, role}``. A tab
  holding another doc than the server's, one built anew since, is told
  ``reload`` and starts again holding none. A tab that synced a doc built
  anew since is told so at once, as the new doc opens (:data:`RELOAD_EVENT`),
  and gets nothing of the new doc meanwhile: each doc relays to a room of its
  own (:func:`_relay_room`). It sends updates once this ack is in; the server
  handles each socket's events one at a time, in the order the socket sent
  them (``extensions.init_socketio``).
* The owner's and an editor's step 2 and updates are applied, appended to the
  update log and relayed to the doc's other tabs. When nothing waits for the
  doc, an update is applied at once, and its ack, ``{ok, kept}``, gives for
  each client the update brought changes of the clock the doc now holds for
  it, which the top bar's Saved reads.
* Otherwise, as under a burst of typing in a room, it waits for the doc's
  thread, which applies batch after batch of what waits (:func:`_take`), and
  its ack is ``{ok, queued}`` at once, so the socket goes on reading. In a
  batch each socket's updates are one transaction, in the order it sent them;
  the batch makes one write to the log, a record a transaction, and sends
  each tab one message, every change of the batch but the tab's own merged
  into one update; a transaction that took in what another input left
  waiting for it goes to its own tab too (:func:`_apply_updates`). Each
  socket whose updates it held gets one :data:`KEPT_EVENT` message,
  ``{projectId, answered, kept}``, with ``refused``, by why, when some were.
* A change is kept once the log holds it, and held nowhere before. A batch
  whose log write fails, as on a full disk, or that fails before it, is
  taken back out of the doc (:func:`_put_back`), and no tab gets any of it:
  each of its updates is refused :data:`NOT_APPLIED`, which a new sync
  carries again. Once the log holds a batch, its updates are kept, whatever
  fails after: a send to one tab that fails keeps no other tab from them,
  and a relay that fails skips nothing that follows it, so the spec is due
  to take them and the history holds them (:func:`_relayed`).
* A watcher's step 2 and updates are dropped, ``read_only``: nothing is applied
  or relayed. The role is the room's (``room_state``), which a change to the
  editors updates at once (``roles.py``).
* A change that leaves a connection pointing at a node that is gone, a node
  removed while someone drew a connection to it, has that connection taken out
  at once, for every tab, and the tab that drew it is told who removed the
  node (:func:`_drop_dangling_connections`), whoever made the change: a tab,
  a writer or a spec written outside the doc. Only this rule takes it out: a
  canvas stops drawing it but leaves it in the doc, so a tab that sends it
  with its later changes as one update, as one that reconnects does, still
  sends it. A tab of an older page takes it out itself, and is told too when
  the batch applies both in one transaction, which then leaves the rule
  nothing to take out.
* An agent's selection, an entry of a node's ``sharedSelections`` map, is
  added or changed by the server's writers alone (:func:`write`). What a
  tab's change adds to that map or changes in it is put back as it was, at
  once, for every tab, in a transaction of its own after that change, while
  an entry the tab removes stays removed, so a person's Clear takes it off
  for everyone (:func:`_put_back_selections`). The history's version of that
  change holds the map as put back.
* Awareness is relayed to the doc's other tabs and sent whole to a tab that
  starts. It waits for the doc with the updates: a batch keeps each client's
  latest state and sends each tab one message, its own clients' left out. The
  server writes each state's ``user``, the participant the room knows; a
  socket sets only client ids no other person's socket set (an account, and
  on a guest account, which every guest signs in to, a sign-in), and never an
  agent's; a watcher's state keeps only its presence (:data:`PRESENCE_FIELDS`),
  never an edit; and a socket's states are cleared when it disconnects
  (:func:`leave`).
* An agent at work is in the room too: the server writes its state under a
  client id no tab holds, and puts it back when the doc opens again
  (:func:`set_agent_state`, ``agent_peers.py``).
* A hosted guest's room is that of its own copy of the dataflow
  (``projects/visitor_copies.py``). A copy not made yet opens in memory, built
  from the dataflow it copies as that is now, and nothing of it is written
  while its tabs only look (:attr:`_OpenDoc.unmade`). The first update that
  brings a change makes the copy (``visitor_copies.make``), and :func:`create`
  makes this doc the copy's, its log starting from the doc its tabs hold, so
  they sync on.

**The log, the dataflow's one history.** Every change to the doc is appended to
its update log the moment it lands, and the log is never emptied. It is kept
beside ``spec.trill.json``, in ``ydoc/<doc id>/``, as a segment a day (UTC):
``<day>.bin``, the doc's state when the day's first change came, and
``<day>.updates``, that day's updates, each a length and then the update. So
the doc at any place in the log is that day's checkpoint and the updates up to
it (:func:`rebuilt`), and a damaged segment loses that day only. The doc keeps
garbage collection on, so no tab ever receives text deleted before it joined.
The doc holds only what its log holds: a change goes to the tabs, the spec,
the history and the owner's record once its log write is done, and one whose
log write fails leaves no part of it in the log and is taken back out of the
doc (:func:`_logged`), the doc replayed from its log in place, with its tabs.

``ydoc.json`` says where the log is: the doc, its segment of today, and the
place in the log the spec was last written from, with that write's revision
(``storage.spec_revision``). It names a day's segment before the doc writes
to it (:func:`_roll`, :func:`restart_log`), and the place a write of the spec
is from before the spec is written (:func:`_written`).

* After :data:`SAVE_IDLE_S` with no change, or every :data:`SAVE_EVERY_S` of
  steady changes, the doc is written to ``spec.trill.json`` through
  ``storage.write_spec``. The write carries what the spec file holds with the
  doc's dataflow, the agents' sections included, and leaves the history out
  (``storage.HISTORY_KEYS``), which storage keeps as it is.
* A restart reloads the same doc from its log, so tabs that reconnect sync with
  nothing doubled.
* A spec written outside the doc (its revision moved) becomes a transaction on
  the doc, of what that write changed since the doc last read or wrote the
  file; what the doc changed meanwhile stays (``doc_mapping.apply_dataflow``).
  When the place in the log the spec was last written from does not read
  whole, nothing tells the file's changes from the log's: none of the file's
  is carried in, and the doc keeps every change its log holds
  (:func:`_base_at_open`); a doc that holds what the file holds then takes
  the file as written from where its log ends. Nor is a file the doc wrote
  whose pointer write failed after it: it reads as the log where the pointer
  says that write was from.
* A doc is built anew from Trill, with a new id and a new log, when its state
  is lost, or when no tab holds it and it has grown to :data:`GROWN_TOO_LARGE`
  times a doc built anew; the old log stays where it is, readable. Its log
  begins with what the file held at the doc's revision, takes what the old
  doc held past that as its first change, and only then does the pointer
  name it (:func:`_built_anew`).
* A doc leaves memory :data:`CLOSE_AFTER_S` after its last tab, written first.
* Each change a write to the log holds is a point of the dataflow's history,
  named after the change's origin, and a dataflow's first open gives it its
  first points (``history.py``).

**Writers.** This module is the one writer of ``spec.trill.json``
(``storage.write_spec``), and every backend writer of a dataflow goes through
it, so every change reaches the doc's tabs and its log:

* A writer gets the dataflow as it is now as a dict (:func:`live`, or the
  block :func:`writing`), changes it with no lock held, and hands it to
  :func:`write`: one short transaction, its :class:`Actor` the origin, applies
  only what the writer changed. A node's code lands only where the doc still
  holds the code the writer was handed; otherwise the doc keeps its own and
  the writer is told (:attr:`Written.refused`). A connection the writer draws
  to a node someone removed meanwhile is taken out in the writer's own
  transaction, by the rule a tab's change meets
  (:func:`_drop_dangling_connections`), so it never lands pointing nowhere,
  and the writer is told (:attr:`Written.dropped`). A connection a tab drew
  meanwhile to a node the writer removes is taken out there too, and its
  drawer is told who removed the node. The agents' sections
  (``doc_mapping.OUTSIDE_THE_DOC``) are written beside the doc, and a change
  to them alone is written to the file alone. A change the doc's log holds is
  kept, and its writer is told it was written, though the write of the file
  after it fails: the doc writes it when next due. A write that changes the
  agents' attachments, an agent attached or taken off or an attachment's
  record, is told to the tabs of the dataflow's owner and editors
  (:data:`ATTACHMENTS_CHANGED_EVENT`), as :func:`put` tells one too: no change
  of the doc tells a tab of them. A change of the doc's datasets, by a writer
  or a tab, tells the same word (:func:`_watch_datasets`): which loaders
  wait for their source follows the datasets.
* The whole-dataflow PUT is the one deliberate exception (:func:`put`): its
  transaction makes the doc match the PUT, but for the agents' selections,
  which stay as the doc holds them. A dataflow made anew starts through
  :func:`create`, with no agent's selection but in a copy Curio makes itself
  (a seeded example, a hosted guest's copy).
* The file is written at once, from the doc, each part that reads as the file
  holds it kept as the file holds it.
* A write whose change the log cannot take writes nothing: the doc takes the
  change back out, and the write raises :class:`NotLogged`, an ``OSError``.

**What the owner put in.** Each transaction's origin says whether the items of
the owner's store it names anew (a dataset, a package, a model) are within her
editors' reach: those the owner's tab, a writer for her account or a spec
written outside the doc names are, and those an editor's tab or a writer for an
editor names are not (``owner_uses.py``, :func:`_by_its_owner`). A lockfile
that names no package reads as the packages of the dataflow's nodes; a writer
that names those in it says which they are (:func:`write`'s *backfilled*), and
they name nothing anew. yrs holds a struct whose dependency is missing, and a
deletion of what the doc does not hold yet, until a later update brings it,
and lands it in that update's transaction (a struct past a gap in its own
client's clocks it lands at once, without moving the state vector), while
every tab can name the owner's next item and the server's ahead. So nothing
another socket sent may wait inside the doc: a tab's update is refused at the
door, before anything applies it, unless it reads as yrs reads it and lands
whole now, as it is written (:func:`_at_the_door`); a hosted guest's first
change comes there too. The door is the one line for deletions. Behind it, a
transaction is its origin's only when it took in no more than its own input
carried (:func:`_its_own`); one that took in more is no one's
(:data:`TAKEN_IN_ORIGIN`): it names nothing anew of hers, what it takes out
with her origin leaves her record, its point of the history names no one, and
its update goes to every tab.

**Whose client id.** yrs takes a struct at a clock it holds as one it has, so
a struct a tab sent under another's client id, at that id's next clock, took
the clock from the tab that writes under it: the server dropped that tab's
next keys and landed the one after where the struct lay. Each client id of
the doc is bound once, to the server, to the person whose socket named it
first, or, held before its binding was kept, to no one (``client_ids.py``,
kept beside the log and on the disk before the log holds a struct of it).
The door refuses an update that moves the clock of a client another holds
(:func:`_not_its_holders`), but in the owner's sync answer, which may restore
another's change the server relayed and lost; a presence under another
person's client id is dropped (:func:`_accepted_awareness`).

**Locks**, in this order: the spec lock (``storage.spec_write_lock``), then a
doc's lock, then this module's own; storage's history lock, a doc's queue
of updates (:attr:`_OpenDoc.queue`), ``owner_uses``' lock and the lock of a
dataflow's chats (``agents/repositories/sessions.py``) are leaves. The spec
lock is never asked for while a doc's lock is held, and the thread that writes
the docs touches no database. A writer under the spec lock already (a
read-modify-write that must not interleave) is not made to ask for it again.
No holder of a doc's lock touches the database, so a thread holding a
database write may wait for one: the PUT writes its row before its spec, and a
create comes before its row is committed (#909). A read of a dataflow waits for
its spec lock and its doc's lock, so a history point made under them reaches
the disk once its thread holds neither (``storage.sync_when_free``): on a
strained disk one sync takes seconds.

**Reads**: :func:`read` is the dataflow as it is now, an open doc's over the
file.
"""
from __future__ import annotations

import copy
import errno
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NamedTuple, Optional

from flask import request
from flask_socketio import join_room, leave_room
from pycrdt import (
    Array,
    Awareness,
    Decoder,
    Map,
    Encoder,
    YMessageType,
    YSyncMessageType,
    create_awareness_message,
    create_sync_message,
    create_update_message,
    handle_sync_message,
    merge_updates,
    write_message,
)

from utk_curio.backend.app.collaboration import (
    client_ids,
    doc_mapping,
    history,
    owner_guard,
    owner_uses,
    roles,
    room_state,
    update_reads,
)
from utk_curio.backend.app.collaboration.events import (
    READ_ONLY_REFUSAL,
    _project,
    _valid_project_id,
)
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.projects import saved_joins
from utk_curio.backend.app.projects import scenarios as project_scenarios
from utk_curio.backend.app.projects import storage
from utk_curio.backend.config import COLLAB_NAMESPACE
from utk_curio.common.backend_processes import made_from_a_name
from utk_curio.common.redaction import map_texts

logger = logging.getLogger(__name__)

EVENT = doc_mapping.EVENT
#: What answers a tab's queued updates once their batch is applied (:func:`_update`).
KEPT_EVENT = doc_mapping.KEPT_EVENT
#: What tells a tab of a doc built anew since it synced to reload at once,
#: ``{projectId, docId}`` (:func:`_reload_replaced`).
RELOAD_EVENT = doc_mapping.RELOAD_EVENT
#: The refusal of a tab's update whose batch failed before the doc's log held
#: it: the doc took the batch back out (:func:`_put_back`), so it does not hold
#: the update, and a new sync carries it again (:func:`_apply_updates`).
NOT_APPLIED = "not_applied"

#: Beside ``spec.trill.json``: the docs' logs, a folder per doc.
LOG_DIR = "ydoc"
#: Where the log is.
POINTER_FILE = "ydoc.json"
#: The origin of the transaction that carries a spec written outside the doc.
SPEC_ORIGIN = "spec"
#: The origin of the transaction a merge rule makes (:func:`_drop_dangling_connections`,
#: :func:`_put_back_selections`).
RULES_ORIGIN = "rules"
#: What the history takes the rule's transaction that puts back what a tab's
#: own transaction did to the agents' selections for (:func:`_put_back_selections`):
#: a part of that tab's change, whose point ends where the rule's records end
#: (:func:`_spans`), so no version holds what the rule put back.
_PART_OF_THE_CHANGE = "part of the change before"
#: The origin the history and the owner's record take a transaction for when
#: it took in more than its own input carried (:func:`_its_own`): what another
#: input left waiting. yrs holds a struct whose dependency is missing until a
#: later update brings it, and lands it in that update's transaction, and
#: every tab can name an owner's next item ahead (her tab's client id and next
#: clock), and the server's. The door lets nothing wait (:func:`_at_the_door`);
#: should something land so all the same, its transaction is no one's: its
#: point names no one, and the owner's record gains nothing from it.
TAKEN_IN_ORIGIN = "taken in"
#: The origin of the transaction a doc built anew takes from the doc it
#: replaces, what that doc held past the file (:func:`_carried_from_its_old_log`):
#: no one's, as a taken-in change is, and no point of the history, whose
#: points of the replaced doc hold it already.
CARRIED_ORIGIN = "carried in"
#: What a tab whose connection a merge rule took out is told, on its socket.
CONNECTION_DROPPED_EVENT = "connection_dropped"
#: What the tabs of a dataflow's owner and editors are told when a write
#: changes its agents' attachments: an agent attached or taken off, or one's
#: record, such as its chat's title (:func:`_tell_attachments`).
ATTACHMENTS_CHANGED_EVENT = "agent_attachments_changed"
#: After one such word, at most one more per dataflow in this many seconds: a
#: change made during the wait is told when it ends.
ATTACHMENTS_TOLD_EVERY_S = 0.25
#: How many removed nodes an open doc remembers the remover of.
REMOVERS_KEPT = 500

#: Seconds with no change before the doc is written to ``spec.trill.json``
#: (JupyterLab's default save delay).
SAVE_IDLE_S = 1.0
#: Seconds of steady changes after which it is written anyway.
SAVE_EVERY_S = 10.0
#: Seconds a doc stays in memory after its last tab leaves (JupyterLab's).
CLOSE_AFTER_S = 60.0
#: A doc no tab holds is built anew once its state is this many times the
#: size of a doc built anew from its Trill...
GROWN_TOO_LARGE = 4.0
#: ...and at least this many bytes, which each tab downloads when it joins.
REBUILD_FLOOR_BYTES = 256 * 1024

#: Whether a thread of this module writes the docs as their times come. Off,
#: :func:`flush_due` does it when it is called.
BACKGROUND = True

#: The awareness field the server writes: who the state is.
USER_FIELD = "user"
#: The awareness fields a watcher's state keeps: where it is, never an edit.
PRESENCE_FIELDS = frozenset({"pointer", "selection"})

_DOC_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _today() -> str:
    """The day a change is logged under, in UTC."""
    return time.strftime("%Y-%m-%d", time.gmtime())


class _NoDataflow(Exception):
    """The dataflow has no spec on disk."""


class _NotCut(OSError):
    """A log's segment could not be cut back (:func:`_rebuild`'s *trim* or
    *cut_at*): a record appended after what it holds past the cut would never
    be replayed, so nothing is appended to it. :attr:`doc` is the log
    replayed, and :attr:`replayed` the place its replay stopped at, for a
    cut its replay asked for (*trim*); ``None`` and 0 for a cut before it."""

    def __init__(self, error: OSError, doc=None, replayed: int = 0):
        super().__init__(error.errno or errno.EIO, f"the log could not be cut back: {error}")
        self.doc = doc
        self.replayed = replayed


class NotLogged(OSError):
    """A change to a dataflow's doc could not be added to its log, as on a
    full disk: the doc took it back out (:func:`_put_back`), and no tab, spec
    or history got any of it. What a writer's :func:`write` raises then, with
    the number of the ``OSError`` its log's write met, and with none for a
    failure that has none, which is no full disk and no input or output
    error."""


class _NamedPastItsReplay(Exception):
    """A log's replay stops below a place in its segment that the pointer or
    the history names (:func:`_rebuild`'s *keep*), past a record a backend
    left cut short before each open cut the log back: cut there, the segment
    would lose what those places read, and the next record would be written
    where they point. :attr:`doc` is the log replayed, :attr:`replayed` the
    place its replay stopped at."""

    def __init__(self, doc, replayed: int):
        super().__init__(f"the log's replay stops at {replayed}, below a place named in it")
        self.doc = doc
        self.replayed = replayed


#: The kinds of a tab's message to the doc (:class:`_Queued`): its sync step 2
#: or an update, and its awareness.
_UPDATE, _AWARENESS = "update", "awareness"


class _Queued:
    """A tab's message for its doc (:func:`_take`): its sync step 2 or an
    update, as bytes, or its awareness, as the entries it sets."""

    __slots__ = ("sid", "me", "kind", "data", "answer")

    def __init__(self, sid: str, me: dict, kind: str, data, *, answer: bool = False):
        self.sid = sid
        #: The participant the socket is, as the room knows it.
        self.me = me
        self.kind = kind
        self.data = data
        #: Whether the update is the tab's sync answer (step 2), which the
        #: owner's tab may restore another's lost change in (:func:`_at_the_door`).
        self.answer = answer


class _Sender(NamedTuple):
    """Who sends an update to the doc's door: the socket, its person
    (``client_ids.person``), whether its tab is the room's owner now, and
    whether the update is its sync answer."""

    sid: str
    person: str
    owner: bool
    answer: bool


def _sender(sid: str, me: dict, answer: bool) -> _Sender:
    return _Sender(sid, _person_of(sid, me), me.get("role") == _OWNER_ROLE, answer)


def _person_of(sid: str, me: dict) -> str:
    """The person the socket *sid*, the participant *me*, is to the doc's
    client ids: an account, or a sign-in on the guest account."""
    return client_ids.person(room_state.get_identity(sid), me.get("user_id"))


class _DocLock:
    """An open doc's lock, an RLock. A read of the dataflow waits for it, so a
    disk sync its holder asks for, such as a history point's, waits until the
    thread holds no lock a read waits for (``storage.sync_when_free``). One
    that fails then raises from the block, as it did inside it, unless the
    block failed already."""

    __slots__ = ("_lock",)

    def __init__(self):
        self._lock = threading.RLock()

    def __enter__(self) -> "_DocLock":
        storage.hold_syncs()
        try:
            self._lock.acquire()
        except BaseException:
            storage.release_syncs(raising=False)
            raise
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self._lock.release()
        storage.release_syncs(raising=exc_type is None)


class _OpenDoc:
    """One open dataflow. Its fields are guarded by :attr:`lock`, but the
    times, which this module's lock guards."""

    def __init__(self, project_id: str, user_key: str):
        self.project_id = project_id
        self.user_key = user_key
        self.lock = _DocLock()
        self.doc = None
        self.awareness: Optional[Awareness] = None
        self.doc_id: Optional[str] = None
        #: The spec revision the doc last read or wrote, and the doc's part of
        #: the dataflow the spec file held then.
        self.revision = 0
        self.base: dict = {}
        #: The day of the log's segment changes go to, and the place in the
        #: log the spec was last written from.
        self.segment: Optional[str] = None
        self.folded: dict = {}
        #: A hosted guest's copy not made yet: the spec of the dataflow it
        #: copies, as the doc was built from it in memory, with no file, no
        #: log and no history written (:func:`_load`). ``None`` once made, and
        #: for every other dataflow.
        self.unmade: Optional[dict] = None
        self.loaded = False
        self.closed = False
        #: The sockets that started a sync: sid -> participant.
        self.tabs: dict[str, dict] = {}
        #: Each awareness client id, and the socket that set it.
        self.awareness_owners: dict[int, str] = {}
        #: Who holds each client id of the doc (``client_ids.py``), and the
        #: client ids each socket named as its own: in its presence or in an
        #: update that is no sync answer.
        self.clients = client_ids.Bindings()
        self.named_ids: dict[str, set[int]] = {}
        self.updates: list[bytes] = []
        #: Each client's clocks the doc held when its log last took a write
        #: (or as it attached): what a replay of the log holds
        #: (:func:`_put_back`).
        self.logged: dict[int, int] = {}
        #: Where the updates of the log's segment end once its last write
        #: that held ended (or as the segment opened or began): a put back
        #: cuts the segment back to it (:func:`_put_back`).
        self.logged_end = 0
        #: What the doc's door keeps of the structs the doc holds
        #: (:func:`_at_the_door`): read from the doc as it is attached, from
        #: each tab's update the door lets in, and from each other change the
        #: doc makes (:meth:`on_update`), the server's own writes among them;
        #: and whether the change under way is a socket's, which the door
        #: took already.
        self.shape = update_reads.Shape()
        self.taken_at_the_door = False
        self.awareness_changed: list[int] = []
        #: The tabs' messages waiting for the doc, in the order they came;
        #: whether a thread holds the doc's turn, applying a message at once or
        #: a batch of them; and the doc's thread, while it drains them
        #: (:func:`_take`). Guarded by :attr:`queue`, a leaf: taken under
        #: :attr:`lock` or alone, and never held while waiting for another lock.
        self.queue = threading.Condition(threading.Lock())
        self.queued: list[_Queued] = []
        self.applying = False
        self.drainer: Optional[threading.Thread] = None
        #: Who drew each connection, by the socket whose update added it, and
        #: who removed each node lately: what a merge rule's notice names.
        self.edge_authors: dict[str, str] = {}
        self.removers: dict[str, dict] = {}
        #: What the doc's last transaction added, removed and typed, the
        #: observers that note it, each node's code's digest as the last
        #: change left it, and the history's own state of this doc
        #: (``history.py``).
        self.touched = None
        self.watching = None
        self.codes = None
        self.history = None
        #: The items of the owner's store the doc names, whether a transaction
        #: since may have changed them, and the observers that note it
        #: (``owner_uses.py``).
        self.uses = None
        self.uses_touched = False
        self.uses_watching = None
        #: What the owner's changes since the log's last write named anew,
        #: which goes on her record once the log holds them
        #: (``owner_uses.put_in``, :func:`_logged`), and what they took off
        #: it, which goes back on should the doc take them back out
        #: (:func:`_put_back`).
        self.uses_later: list = []
        self.uses_taken_off: list = []
        #: Whether a transaction since the last commit changed the dataflow's
        #: datasets, and the observer that notes it (:func:`_watch_datasets`).
        self.datasets_touched = False
        self.datasets_watching = None
        #: The agents' selections the doc held when last read, whether a
        #: transaction since may have changed them, and the observer that
        #: notes it (:func:`_watch_selections`).
        self.selections: dict[str, dict[str, Optional[str]]] = {}
        self.selections_touched = True
        self.selections_watching = None
        # Guarded by this module's lock.
        self.changed_at: Optional[float] = None
        self.dirty_since: Optional[float] = None
        self.idle_since: Optional[float] = None
        #: The last change's Unix time, which the dataflow's "Updated" shows
        #: until ``spec.trill.json`` is written (:func:`unwritten_change_at`).
        self.changed_wall: Optional[float] = None

    def folder(self) -> Path:
        return storage.project_dir(self.user_key, self.project_id)

    def log_dir(self) -> Path:
        return self.folder() / LOG_DIR / self.doc_id

    def on_update(self, event) -> None:
        self.updates.append(event.update)
        if self.taken_at_the_door:
            self.shape.took_deletions(event.delete_set)
        else:
            self.shape.took(event.update)

    def on_awareness(self, topic, change) -> None:
        if topic == "update":
            changes, _origin = change
            self.awareness_changed += changes["added"] + changes["updated"] + changes["removed"]


_lock = threading.RLock()
#: Set when the writing thread has something new to look at: a doc's first
#: change since its write, or a doc opened or left by its last tab. An event
#: rather than a condition on :data:`_lock`, so a tab's update wakes the thread
#: without asking for that lock (:func:`_changed`).
_wake = threading.Event()
#: Guards starting the writing thread (:func:`_ensure_flusher`).
_flusher_start = threading.Lock()
_docs: dict[str, _OpenDoc] = {}
#: Each socket's syncs: the dataflows whose doc it started a sync of, each
#: with the id of the doc it synced (:func:`_start`), until it disconnects
#: (:func:`leave`) or is told that doc was built anew (:func:`_reload_replaced`).
_sid_docs: dict[str, dict[str, str]] = {}
#: What the owner's changes took off her record in a doc that left memory
#: before its log held them (:func:`_put_back`), by dataflow, with the
#: account whose store holds it: it goes back on as the doc opens again,
#: where the doc names it (:func:`_put_taken_off_back`).
_taken_off_while_closed: dict[str, tuple[str, list]] = {}
_flusher: Optional[threading.Thread] = None
_clock = time.monotonic


def _relay_room(project_id: str, doc_id: str) -> str:
    """The Socket.IO room of the tabs that sync the dataflow's doc *doc_id*:
    a room a doc, so no relay of a doc built anew reaches a tab of the doc it
    replaced, whose doc would take in structs of another doc."""
    return f"doc:{project_id}:{doc_id}"


# ---------------------------------------------------------------------------
# The log
# ---------------------------------------------------------------------------

def _write_atomically(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            with suppress(OSError):
                tmp.unlink()


def _records(data: bytes, *, quiet: bool = False) -> list[tuple[int, bytes]]:
    """The updates in a segment, each with the place its record ends at. A
    record cut short, by a crash in the middle of an append, ends the segment.
    *quiet*: the segment is another process's, which may be appending the
    record still, so one cut short is no damage to warn of."""
    records: list[tuple[int, bytes]] = []
    i, end = 0, len(data)
    while i < end:
        length = shift = 0
        while True:
            if i >= end:
                return records
            byte = data[i]
            i += 1
            length |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                break
        if i + length > end:
            if not quiet:
                logger.warning("a segment of an update log ends with an update cut short; the rest is dropped")
            return records
        records.append((i + length, data[i:i + length]))
        i += length
    return records


def _segment_files(log_dir: Path, day: str) -> tuple[Path, Path]:
    return log_dir / f"{day}.bin", log_dir / f"{day}.updates"


def _rebuild(folder: Path, doc_id: str, day: str, *, upto: Optional[int] = None, quiet: bool = False,
             client_id: Optional[int] = None, trim: bool = False,
             keep: Optional[Callable[[], float]] = None, cut_at: Optional[int] = None, whole: bool = False):
    """The doc *doc_id* as its log holds it at the end of *day*'s segment, or
    *upto* bytes into its updates: the day's checkpoint, then its updates.
    *quiet*: another process writes the log (:func:`_records`). *client_id*:
    the doc's own, else a random one. *whole*: with *upto*, a replay that
    does not end exactly there raises ``ValueError``: the place does not
    read. So does a place past a record cut short or one that does not
    apply, a place inside a record, and a place past the segment's end (no
    updates read as none).

    *trim*: the segment is this process's to write next, so what its replay
    stops before, a record a crash cut short or one that does not apply, is
    cut off it: a record appended after it would never be replayed. Never
    below the place *keep* returns, asked only then: the furthest place in
    the segment something kept names (:func:`_named_places`). A replay that
    stops below it raises :class:`_NamedPastItsReplay` and cuts nothing.
    *cut_at*: the segment is first cut back to that place, where the open
    doc's last write that held ended (:func:`_put_back`). A cut that fails
    raises :class:`_NotCut`."""
    checkpoint, updates = _segment_files(folder / LOG_DIR / doc_id, day)
    if cut_at is not None:
        try:
            if updates.stat().st_size > cut_at:
                os.truncate(updates, cut_at)
        except FileNotFoundError:
            pass  # no updates yet: nothing past the place to cut, and the replay reads none
        except OSError as exc:
            raise _NotCut(exc) from exc
    doc = doc_mapping.new_doc() if client_id is None else doc_mapping.new_doc(client_id)
    doc.apply_update(checkpoint.read_bytes())
    try:
        data = updates.read_bytes()
    except FileNotFoundError:
        data = b""
    replayed = 0
    for end, record in _records(data, quiet=quiet):
        if upto is not None and end > upto:
            break
        try:
            doc.apply_update(record)
        except ValueError:
            logger.warning("the log of doc %s, %s: an update does not apply; the rest is dropped", doc_id, day)
            break
        replayed = end
    if whole and upto is not None and replayed < upto:
        raise ValueError(f"the log of doc {doc_id}, {day}, replays to {replayed}, short of {upto}")
    if trim and upto is None and replayed < len(data):
        if keep is not None and replayed < keep():
            raise _NamedPastItsReplay(doc, replayed)
        logger.warning("the log of doc %s, %s: %d bytes past its last update that applies are cut off", doc_id,
                       day, len(data) - replayed)
        try:
            os.truncate(updates, replayed)
        except OSError as exc:
            raise _NotCut(exc, doc, replayed) from exc
    return doc


def segments(user_key: str, project_id: str, doc_id: str) -> list[str]:
    """The days of a doc's log, oldest first, the docs built anew since
    included."""
    log_dir = storage.project_dir(user_key, project_id) / LOG_DIR / doc_id
    if not _DOC_ID_RE.match(doc_id) or not log_dir.is_dir():
        return []
    return sorted(path.stem for path in log_dir.glob("*.bin") if _DAY_RE.match(path.stem))


def rebuilt(user_key: str, project_id: str, doc_id: str, day: str, *, upto: Optional[int] = None):
    """The doc *doc_id* at the end of *day*'s segment of its log, or *upto*
    bytes into that day's updates: any doc of the dataflow, the ones built anew
    since included."""
    if not _DOC_ID_RE.match(doc_id) or not _DAY_RE.match(day):
        raise ValueError(f"no log {doc_id!r} {day!r}")
    return _rebuild(storage.project_dir(user_key, project_id), doc_id, day, upto=upto)


def logged_updates(user_key: str, project_id: str, doc_id: str, day: str) -> list[bytes]:
    """The updates of *day*'s segment of a doc's log, in order."""
    if not _DOC_ID_RE.match(doc_id) or not _DAY_RE.match(day):
        return []
    _, updates = _segment_files(storage.project_dir(user_key, project_id) / LOG_DIR / doc_id, day)
    try:
        return [record for _end, record in _records(updates.read_bytes())]
    except FileNotFoundError:
        return []


def _read_pointer(folder: Path) -> Optional[dict]:
    try:
        pointer = json.loads((folder / POINTER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    folded = pointer.get("folded") if isinstance(pointer, dict) else None
    if not (
        isinstance(folded, dict)
        and isinstance(pointer.get("doc"), str) and _DOC_ID_RE.match(pointer["doc"])
        and isinstance(pointer.get("segment"), str) and _DAY_RE.match(pointer["segment"])
        and isinstance(pointer.get("specRevision"), int)
        and isinstance(folded.get("segment"), str) and _DAY_RE.match(folded["segment"])
        and isinstance(folded.get("offset"), int)
    ):
        return None
    if not _a_place(pointer.get("writing")):
        pointer.pop("writing", None)
    return pointer


def _a_place(place) -> bool:
    """Whether *place* names a place in a doc's log: a day's segment and a
    place in its updates."""
    return (isinstance(place, dict) and isinstance(place.get("segment"), str)
            and bool(_DAY_RE.match(place["segment"])) and isinstance(place.get("offset"), int))


def _write_pointer(entry: _OpenDoc, *, segment: Optional[str] = None, folded: Optional[dict] = None,
                   writing: Optional[dict] = None) -> None:
    """Write the open doc's pointer, naming its segment, or *segment*, the
    place in the log the spec was last written from, its own or *folded*,
    and the revision the doc last read or wrote. *writing*: the place a
    write of the spec now under way is from (:func:`_written`)."""
    pointer = {
        "doc": entry.doc_id,
        "segment": segment or entry.segment,
        "specRevision": entry.revision,
        "folded": folded or entry.folded,
    }
    if writing is not None:
        pointer["writing"] = writing
    _write_atomically(entry.folder() / POINTER_FILE, json.dumps(pointer).encode("utf-8"))


def _start_segment(entry: _OpenDoc, day: str, *, named: bool = False) -> None:
    """Start the log's segment of *day*, the doc's state now its checkpoint.
    *named*: the pointer names the segment before the doc writes to it (a
    day's roll, :func:`_roll`), so a pointer write that fails leaves the doc
    on the segment the pointer names, and the next change starts the day's
    again: no roll leaves the doc writing to a segment a restart would not
    replay."""
    entry.clients.sync()
    log_dir = entry.log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    checkpoint, updates = _segment_files(log_dir, day)
    _write_atomically(checkpoint, entry.doc.get_update())
    updates.touch(exist_ok=True)
    size = updates.stat().st_size
    if named:
        _write_pointer(entry, segment=day)
    entry.segment = day
    entry.logged_end = size


def _begin_log(entry: _OpenDoc, *, named: bool = True) -> None:
    """A log for a doc built anew, its first segment today, and the file of
    its client ids, with those bound so far (``client_ids.py``). *named*:
    the pointer names it at once; else the caller writes the pointer once
    the log holds what it must (:func:`_built_anew`)."""
    _start_segment(entry, _today())
    entry.clients.start_file(entry.log_dir() / client_ids.FILE)
    entry.folded = {"segment": entry.segment, "offset": 0}
    if named:
        _write_pointer(entry)


def _roll(entry: _OpenDoc) -> None:
    """Start today's segment, if the next change is the day's first, the
    pointer naming it before the doc writes to it (:func:`_start_segment`).
    The history's typing points end with the day they began in."""
    day = _today()
    if day != entry.segment:
        history.close_typing(entry)
        _start_segment(entry, day, named=True)


def _append(entry: _OpenDoc, updates: list[bytes]) -> tuple[int, int]:
    """Add *updates* to the log's segment, whole or not at all; where in it
    they start and end. A write a full disk cuts short is taken off again
    (``OSError``): a record left cut short would end the segment for every
    record written after it (:func:`_records`)."""
    _, path = _segment_files(entry.log_dir(), entry.segment)
    data = memoryview(b"".join(write_message(update) for update in updates))
    # Unbuffered, so what failed is not written again as the file closes.
    with open(path, "ab", buffering=0) as log:
        start = log.seek(0, os.SEEK_END)
        try:
            while data:
                written = log.write(data)
                if not written:
                    raise OSError(errno.ENOSPC, "the log's records could not be written whole", str(path))
                data = data[written:]
        except BaseException:
            try:
                log.truncate(start)
            except OSError:
                logger.error("dataflow %s: a write its log could not take could not be taken off again; the "
                             "segment ends with it", entry.project_id, exc_info=True)
            raise
        return start, log.tell()


def log_end(entry: _OpenDoc) -> tuple[str, str, int]:
    """Where the open doc's log ends now: its doc, its segment and the place
    in the segment's updates, a point of the history (``history.py``)."""
    _, path = _segment_files(entry.log_dir(), entry.segment)
    try:
        return entry.doc_id, entry.segment, path.stat().st_size
    except FileNotFoundError:
        return entry.doc_id, entry.segment, 0


def log_end_of(user_key: str, project_id: str) -> Optional[tuple[str, str, int]]:
    """Where the dataflow's doc's log ends now, as :func:`log_end` says it of
    the open doc, read without opening a doc that is closed, which
    ``history.log_place`` would open: the doc and the segment its pointer names,
    and the size of that segment's updates. ``None`` while the dataflow has
    no log. Every change to the doc is added to its log as it lands, one that
    only deletes among them, which leaves the doc's clocks where they were,
    and it stays there when the write of the spec file after it fails; a
    change the log could not take is cut off it again. So a reader who finds
    the end where it was knows the doc did not change meanwhile."""
    entry = _open_entry(project_id, user_key)
    if entry is not None:
        return log_end(entry)
    try:
        folder = storage.project_dir(user_key, project_id)
    except ValueError:
        return None
    pointer = _read_pointer(folder)
    if pointer is None:
        return None
    _, path = _segment_files(folder / LOG_DIR / pointer["doc"], pointer["segment"])
    try:
        return pointer["doc"], pointer["segment"], path.stat().st_size
    except FileNotFoundError:
        return pointer["doc"], pointer["segment"], 0


def segment_in(folder: Path, doc_id: str, day: str) -> tuple[bytes, list[tuple[int, bytes]]]:
    """*day*'s segment of the log of doc *doc_id* in the dataflow folder
    *folder*: its checkpoint, and its updates, each with the place its record
    ends at."""
    if not _DOC_ID_RE.match(doc_id) or not _DAY_RE.match(day):
        raise ValueError(f"no log {doc_id!r} {day!r}")
    checkpoint, updates = _segment_files(folder / LOG_DIR / doc_id, day)
    data = checkpoint.read_bytes()
    try:
        records = _records(updates.read_bytes())
    except FileNotFoundError:
        records = []
    return data, records


def write_segment(folder: Path, doc_id: str, day: str, checkpoint: bytes, updates: bytes) -> None:
    """Write *day*'s segment of the log of doc *doc_id* in *folder*: its
    checkpoint, then its updates, records as the log writes them."""
    if not _DOC_ID_RE.match(doc_id) or not _DAY_RE.match(day):
        raise ValueError(f"no log {doc_id!r} {day!r}")
    log_dir = folder / LOG_DIR / doc_id
    log_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path, updates_path = _segment_files(log_dir, day)
    _write_atomically(checkpoint_path, checkpoint)
    _write_atomically(updates_path, updates)


def doc_ids_in(folder: Path) -> list[str]:
    """The docs whose logs the dataflow folder *folder* holds."""
    try:
        return sorted(path.name for path in (folder / LOG_DIR).iterdir()
                      if path.is_dir() and _DOC_ID_RE.match(path.name))
    except FileNotFoundError:
        return []


def live_doc_id(folder: Path) -> Optional[str]:
    """The doc the dataflow folder *folder*'s pointer names: the one its next
    open loads."""
    pointer = _read_pointer(folder)
    return pointer["doc"] if pointer is not None else None


def restart_log(entry: _OpenDoc) -> None:
    """Start the open doc's log again, today's segment its first, from the
    doc as it is now: its earlier segments go. The doc keeps its id, so its
    tabs sync on. Under the doc's lock, its spec written first.

    The day's checkpoint is written first, then the pointer naming the
    segment begun again, and only then does the doc move to it and do the
    segment's updates go: the pointer names the segment before the doc
    writes to it, as it names a day's (:func:`_start_segment`). A pointer
    write that fails leaves the doc writing to the segment the pointer
    names, and every segment where it was. On the day the doc writes to
    already, that segment then holds the doc as it is now and the updates
    it held, which change none of it: the place the pointer names in it,
    their end, where the file was written from, reads as before, so an
    open neither cuts the log below a change logged after it nor reads the
    file against another place."""
    log_dir = entry.log_dir()
    day = _today()
    log_dir.mkdir(parents=True, exist_ok=True)
    entry.clients.sync()
    checkpoint, updates = _segment_files(log_dir, day)
    begun = {"segment": day, "offset": 0}
    _write_atomically(checkpoint, entry.doc.get_update())
    _write_pointer(entry, segment=day, folded=begun)
    entry.segment, entry.folded, entry.logged = day, begun, _clocks(entry.doc)
    entry.logged_end = log_end(entry)[2]
    _write_atomically(updates, b"")
    entry.logged_end = 0
    for path in list(log_dir.glob("*.bin")) + list(log_dir.glob("*.updates")):
        if path.stem != day:
            path.unlink(missing_ok=True)


def _log_place(entry: _OpenDoc) -> dict:
    """Where the open doc's log ends now, as the pointer names a place."""
    end = log_end(entry)
    return {"segment": end[1], "offset": end[2]}


def _mark_written(entry: _OpenDoc, place: dict) -> None:
    """The spec now holds the doc as the log holds it at *place*, under the
    revision the doc took as the one it wrote: the doc takes *place* as the
    one the spec was last written from, and the pointer names both.

    The doc takes them once the file holds them, whether or not this
    pointer write holds: kept at the place and revision before, its next
    write would read its own file as one written outside it, against the
    older place, and take back a field it changed since (:func:`_catch_up`).
    The pointer write that came before the file's named *place* as the one
    a write was under way from (:func:`_written`), so a failure here leaves
    an open, or another process's read, the file as the doc's own write
    (:func:`_base_at_open`)."""
    entry.folded = place
    _write_pointer(entry)


def _behind(user_key: str, project_id: str) -> bool:
    """Whether a doc's log holds changes its spec was not written from, as a
    stopped backend can leave it."""
    try:
        folder = storage.project_dir(user_key, project_id)
    except ValueError:
        return False
    pointer = _read_pointer(folder)
    if pointer is None:
        return False
    _, path = _segment_files(folder / LOG_DIR / pointer["doc"], pointer["segment"])
    try:
        size = path.stat().st_size
    except OSError:
        return False
    folded = pointer["folded"]
    return size > (folded["offset"] if folded["segment"] == pointer["segment"] else 0)


# ---------------------------------------------------------------------------
# The spec beside the doc
# ---------------------------------------------------------------------------

def _spec_file(entry: _OpenDoc) -> "storage.SpecFile":
    """``spec.trill.json`` as the file holds it, with its revision
    (``storage.read_spec_file``): the dataflow, without the history
    ``storage.read_spec`` replays, which neither building the doc nor writing it
    needs."""
    try:
        return storage.read_spec_file(entry.user_key, entry.project_id)
    except ValueError:
        logger.error("the spec of dataflow %s does not read as JSON", entry.project_id)
        return storage.SpecFile(None, storage.spec_revision(entry.user_key, entry.project_id))


def _owned(spec: dict) -> dict:
    dataflow = spec.get("dataflow") if isinstance(spec.get("dataflow"), dict) else {}
    return doc_mapping.owned(dataflow)


def _in_sets(spec: dict) -> dict:
    """*spec* with each of its scenarios in a set, with its context and
    outcomes, as the canvas writes them (``scenarios.normalize_spec_scenarios``):
    the doc holds no scenario outside a set, whoever wrote it. *spec* is left
    as it is."""
    if not isinstance(spec.get("dataflow"), dict):
        return spec
    out = {**spec, "dataflow": {**spec["dataflow"]}}
    project_scenarios.normalize_spec_scenarios(out, keep_empty=True)
    return out


def _normalized(dataflow: dict) -> dict:
    """*dataflow* as a doc built from it reads it back."""
    doc = doc_mapping.new_doc()
    doc_mapping.dataflow_to_doc(dataflow, doc, doc_id="normalized")
    return doc_mapping.doc_to_dataflow(doc)


def _catch_up(entry: _OpenDoc, file: "storage.SpecFile") -> None:
    """Carry a spec written outside the doc, since the doc last read or wrote
    the file, into the doc: one transaction of what that write changed, logged
    and relayed to every tab like a person's. A connection it leaves pointing
    at a node that is gone is taken out in it, by the rule a tab's change
    meets (:func:`_drop_dangling_connections`). The doc takes the file's
    revision as the one it read only once its log holds the change: one the
    log does not take (:class:`NotLogged`) is carried in again the next time,
    the file keeping it meanwhile."""
    if file.revision == entry.revision or not isinstance(file.spec, dict):
        return
    # The doc takes the file's scenarios in sets; its base is the file.
    theirs = _owned(_in_sets(file.spec))
    _roll(entry)
    graph = _graph_keys(entry.doc)
    notices: list[tuple[str, dict]] = []
    before = _clocks(entry.doc)
    with _logged_or_taken_out(entry):
        try:
            with entry.doc.transaction(origin=SPEC_ORIGIN):
                refused = doc_mapping.apply_dataflow(entry.doc, entry.base, theirs)
                notices = _drop_dangling_connections(entry, None, {}, graph, held=True)
        except doc_mapping.DocMappingError:
            logger.error("dataflow %s: a spec written outside its doc has a node field the doc has no "
                         "place for; the doc keeps its own", entry.project_id, exc_info=True)
            refused = []
        own = _the_servers_own(entry, before)
        _noted(entry, SPEC_ORIGIN, own)
        for node_id in refused:
            logger.warning("dataflow %s: node %s's code changed outside its doc and in it; the doc's stays",
                           entry.project_id, node_id)
        _commit(entry, skip_sid=None, origin=SPEC_ORIGIN if own else TAKEN_IN_ORIGIN)
    entry.revision, entry.base = file.revision, _owned(file.spec)
    _tell(notices)


def _carried_from_its_old_log(entry: _OpenDoc, theirs: dict) -> None:
    """The open doc *entry*, just built anew from what the file held at the
    doc's revision (:func:`_built_anew`), takes what the doc it replaces
    holds past that, *theirs*, that doc's dataflow as its log holds it: one
    transaction, no one's (:data:`CARRIED_ORIGIN`), logged as the new log's
    first change, as a spec written outside the doc is carried in
    (:func:`_catch_up`). The new log then begins with what the file held, as
    the pointer says, so a later open reads only the file's own changes
    against it. The change is no point of the history: the replaced doc's
    own points hold it. Raises :class:`NotLogged` when the log does not take
    it."""
    mine = doc_mapping.doc_to_dataflow(entry.doc)
    if doc_mapping.same(mine, theirs):
        return
    graph = _graph_keys(entry.doc)
    notices: list[tuple[str, dict]] = []
    before = _clocks(entry.doc)
    with _logged_or_taken_out(entry):
        with entry.doc.transaction(origin=CARRIED_ORIGIN):
            doc_mapping.apply_dataflow(entry.doc, mine, theirs)
            notices = _drop_dangling_connections(entry, None, {}, graph, held=True)
        # No one's, so it credits nothing to the owner's record: a dataflow
        # with no record yet is recorded with what the file names, and what
        # the carried change named stays off it, out of her editors' reach
        # until a change of hers names it again. The safe way.
        _noted(entry, CARRIED_ORIGIN, _the_servers_own(entry, before))
        _commit(entry, skip_sid=None, origin=CARRIED_ORIGIN)
    _tell(notices)


# ---------------------------------------------------------------------------
# Opening, writing and closing a doc
# ---------------------------------------------------------------------------

#: The origin of the tabs' presence as it moves to a doc put back
#: (:func:`_attach`).
MOVED_ORIGIN = "moved"


def _attach(entry: _OpenDoc, doc, *, again: bool = False) -> None:
    """Make *doc* the open doc's, with the client ids its log's folder binds
    (``client_ids.py``), when it has one: a doc built anew or a hosted guest's
    copy not made yet starts its file as its log begins (:func:`_begin_log`).
    Raises ``OSError`` when the file cannot be read or written, so the doc
    never opens with ids it cannot keep. *again*: *doc* is the open doc's own
    log replayed under the client id the doc had, the server's already
    (:func:`_put_back`), so the entry keeps the bindings it holds, writing
    none, and its tabs' presence moves to *doc*'s awareness as it was, the
    agents' put back as at every attach."""
    presence = None
    if again:
        presence = _tabs_presence(entry)
    else:
        entry.doc_id = doc_mapping.doc_id(doc)
        entry.clients = client_ids.Bindings()
        entry.named_ids = {}
        logged = entry.folder() / LOG_DIR / entry.doc_id
        if logged.is_dir():
            entry.clients.load(logged / client_ids.FILE, _clocks(doc))
        doc = _with_a_client_of_its_own(entry, doc)
        entry.clients.bind(doc.client_id, client_ids.SERVER)
    entry.doc = doc
    entry.updates = []
    entry.logged = _clocks(doc)
    entry.shape = update_reads.Shape()
    if not entry.shape.took(doc.get_update()):
        logger.warning("dataflow %s: its doc read in part, leniently; the door keeps what read of it", entry.project_id)
    entry.awareness = Awareness(doc)
    entry.awareness.set_local_state(None)  # the server is no one in the room
    _put_agents_back(entry)
    if presence is not None:
        entry.awareness.apply_awareness_update(presence, MOVED_ORIGIN)
    doc.observe(entry.on_update)
    entry.awareness.observe(entry.on_awareness)
    history.observe(entry)
    owner_uses.watch(entry)
    _watch_datasets(entry)
    _watch_selections(entry)


def _tabs_presence(entry: _OpenDoc) -> Optional[bytes]:
    """The presence the open doc's tabs set (:attr:`_OpenDoc.awareness_owners`),
    as an awareness update, each state at its clock; ``None`` for none."""
    states = entry.awareness.states
    ids = sorted(client for client in entry.awareness_owners if states.get(client) is not None)
    return entry.awareness.encode_awareness_update(ids) if ids else None


def _with_a_client_of_its_own(entry: _OpenDoc, doc):
    """*doc*, or the same doc under another client id while someone holds the
    random one it took: no person ever holds the server's id."""
    while entry.clients.holder(doc.client_id) is not None:
        logger.warning("dataflow %s: its doc's new client id %s is held already; it takes another",
                       entry.project_id, doc.client_id)
        fresh = doc_mapping.new_doc()
        fresh.apply_update(doc.get_update())
        doc = fresh
    return doc


#: The field of the doc's ``dataflow`` map that holds the dataflow's datasets.
DATASETS_FIELD = "datasets"


def _watch_datasets(entry: _OpenDoc) -> None:
    """Note each transaction on the open doc *entry* that changes the
    dataflow's datasets (``entry.datasets_touched``), whoever made it: a
    writer's (Add to project, the owner's Apply of an editor's request, an
    applied install) or a tab's. The commit that logs it tells the owner's
    and the editors' tabs to list their agents again (:func:`_tell_datasets`),
    since which loaders wait for their source follows the datasets, though
    no attachment changed. Called as the doc is attached to the entry."""
    fields = entry.doc.get("dataflow", type=Map)
    entry.datasets_touched = False

    def on_fields(event) -> None:
        try:
            touched = DATASETS_FIELD in set(getattr(event, "keys", None) or {})
        except Exception:  # noqa: BLE001 - an event that does not read is taken as a change
            touched = True
        if touched:
            entry.datasets_touched = True

    entry.datasets_watching = (fields, fields.observe(on_fields))


def _tell_datasets(entry: _OpenDoc) -> None:
    """When the doc's changes just committed changed the dataflow's datasets
    (:func:`_watch_datasets`), tell the owner's and the editors' tabs to list
    their agents again, with the word of a change to the agents'
    attachments, paced the same way (:func:`_tell_attachments`): a dataset
    added since a loader's Finder found nothing ends that loader's wait."""
    if not entry.datasets_touched:
        return
    entry.datasets_touched = False
    _attachments_word.tell(entry.project_id)


def _watch_selections(entry: _OpenDoc) -> None:
    """Note each transaction on the open doc *entry* that may change the
    agents' selections (``entry.selections_touched``), whoever made it: one
    that adds, replaces or removes a node, or changes a node's map of them.
    Their rule reads them again only then (:func:`_selections_now`), so a
    tab's typing reads none. Called as the doc is attached to the entry,
    whose selections are read anew at the next tab's change."""
    nodes = entry.doc.get("nodes", type=Map)
    entry.selections = {}
    entry.selections_touched = True

    def on_nodes(events) -> None:
        if entry.selections_touched:
            return
        for event in events:
            try:
                path = list(event.path)
                keys = getattr(event, "keys", None) or {}
                touched = (not path or (len(path) == 1 and doc_mapping.SHARED_SELECTIONS_KEY in keys)
                           or (len(path) > 1 and path[1] == doc_mapping.SHARED_SELECTIONS_KEY))
            except Exception:  # noqa: BLE001 - an event that does not read is taken as a change
                touched = True
            if touched:
                entry.selections_touched = True
                return

    entry.selections_watching = (nodes, nodes.observe_deep(on_nodes))


def _selections_now(entry: _OpenDoc) -> dict[str, dict[str, Optional[str]]]:
    """The agents' selections the open doc *entry* holds now, by node id and
    view (``doc_mapping.selections_held``): read again only when a
    transaction since the last read may have changed them
    (:func:`_watch_selections`)."""
    if entry.selections_touched:
        entry.selections = doc_mapping.selections_held(entry.doc)
        entry.selections_touched = False
    return entry.selections


def _built_anew(entry: _OpenDoc, dataflow: dict, *, carrying: Optional[dict] = None) -> None:
    """Make the open doc one built anew from *dataflow*, what the file held
    at the doc's revision (:attr:`_OpenDoc.revision`), with a new id and a
    new log; the old doc's log stays where it is. *carrying*: the dataflow
    of the doc it replaces, as that doc's log holds it, whose changes the
    file lacks become the new log's first record
    (:func:`_carried_from_its_old_log`). Only then does the pointer name the
    new doc, so the log at the pointer's place is what the file at the
    pointer's revision holds, as at every open, and a later open reads only
    the file's own changes against it. A failure before leaves the old doc
    named, its log as it was, and takes the new log's folder away: no
    pointer names it, and a start asked again each second would leave one
    more each time. Datasets the carried change changed are told only once
    the pointer names the new doc (:func:`_tell_datasets`)."""
    doc = doc_mapping.new_doc()
    doc_mapping.dataflow_to_doc(dataflow, doc, doc_id=uuid.uuid4().hex)
    _attach(entry, doc)
    try:
        _begin_log(entry, named=False)
        if carrying is not None:
            _carried_from_its_old_log(entry, carrying)
        _write_pointer(entry)
    except BaseException:
        shutil.rmtree(entry.log_dir(), ignore_errors=True)
        raise
    _tell_datasets(entry)


def _load_unmade(entry: _OpenDoc) -> None:
    """Open a hosted guest's copy not made yet (:attr:`_OpenDoc.unmade`): its
    doc built anew from the dataflow it copies, in memory alone. Its log, its
    history's first points and its spec are written when the copy is made
    (:func:`_made_from_its_doc`)."""
    copied = entry.unmade
    entry.revision, entry.base = 0, _owned(copied)
    doc = doc_mapping.new_doc()
    doc_mapping.dataflow_to_doc(_owned(_in_sets(copied)), doc, doc_id=uuid.uuid4().hex)
    _attach(entry, doc)
    entry.loaded = True
    with _lock:
        entry.idle_since = _clock()
    _ensure_flusher()


def _named_places(entry: _OpenDoc, pointer: dict) -> float:
    """The furthest place in the pointer's segment that something kept names:
    the place the spec was last written from, and every place a point of the
    history holds in it. An open never cuts the segment below it
    (:func:`_rebuild`'s *keep*). Points that cannot be read now name every
    place: the segment is not cut."""
    furthest = 0
    folded = pointer["folded"]
    if folded["segment"] == pointer["segment"]:
        furthest = folded["offset"]
    try:
        points = history.points(entry.user_key, entry.project_id)
    except OSError:
        logger.warning("dataflow %s: its history's points could not be read; its log is not cut as it opens",
                       entry.project_id, exc_info=True)
        return float("inf")
    for point in points:
        if point.get("doc") == pointer["doc"] and point.get("day") == pointer["segment"]:
            for place in (point.get("start"), point.get("end")):
                if isinstance(place, int):
                    furthest = max(furthest, place)
    return furthest


class _Base(NamedTuple):
    """The file the doc last read or wrote, as an open takes it
    (:func:`_base_at_open`): its revision, the doc's part of what it held,
    and the place in the log it was written from, which *read* says the
    open read the log at: not when no place the pointer names read whole."""

    revision: int
    base: dict
    folded: dict
    read: bool = True


def _base_at_open(folder: Path, file: "storage.SpecFile", pointer: dict, *,
                  quiet: bool = False) -> _Base:
    """The revision of the file the doc last read or wrote, the doc's part
    of what the file held then, and the place in the log it was written
    from, as an open takes them (:func:`_load`), and another process's read
    (:func:`_replay_doc`, *quiet*): the pointer's revision and place and the
    file itself, while the file is that revision; else that revision and
    place and the log there, against which the file's own changes since are
    carried in (:func:`_catch_up`). When that
    place does not read, or its replay stops short of it, at a record cut
    short or one that does not apply, nothing tells what the file changed
    since from what the log changed, and a change the log holds is never
    dropped: the file as it is now, with its revision, so nothing of it is
    carried in, and the doc's next write of the file keeps every change its
    log holds. The log at the place that did not read may not hold what the
    file holds, and once a pointer names the two, as a day's roll or a
    write of the file writes it, a file of a later revision, a write beside
    the doc's or one that failed, is read against that place, taking a
    change back. So when the doc holds what the file holds, an open pairs
    the file's revision with the place its log ends; when it does not, it
    builds the doc anew from the file, carrying in what the doc holds past
    it (:func:`_load`): either way the pointer names a pair that holds from
    the open on. A disk that does not take the new log leaves the doc open
    as its log holds it, due to write its file
    (:func:`_built_anew_from_the_file`).

    A file that reads as the log at the place the pointer names as one a
    write of the spec was under way from (``writing``, :func:`_written`) is
    that write, the doc's own, whose pointer write failed after it: the
    file as it is now, with its revision, and that place, so nothing of it
    is carried in, and the doc's next pointer names the place the file was
    written from. Read against the older place, it would take back a field
    the log changed since. A file that does not read so is read as
    before."""
    folded = pointer["folded"]
    if file.revision == pointer["specRevision"]:
        return _Base(pointer["specRevision"], _owned(file.spec), folded)
    if _the_docs_own_write(folder, pointer, file, quiet=quiet):
        return _Base(file.revision, _owned(file.spec), pointer["writing"])
    try:
        return _Base(pointer["specRevision"], doc_mapping.doc_to_dataflow(
            _rebuild(folder, pointer["doc"], folded["segment"], upto=folded["offset"], quiet=quiet, whole=True)
        ), folded)
    except (OSError, ValueError, RuntimeError) as exc:
        logger.warning("the log of the dataflow in %s does not read whole where its spec was last written from "
                       "(%s, %d: %s); the spec's changes since are not carried into its doc, which keeps every "
                       "change its log holds", folder.name, folded["segment"], folded["offset"], exc)
        return _Base(file.revision, _owned(file.spec), folded, read=False)


def _the_docs_own_write(folder: Path, pointer: dict, file: "storage.SpecFile", *, quiet: bool) -> bool:
    """Whether *file* is the doc's own write from the place the pointer
    names as one a write of the spec was under way from (``writing``): it
    reads as the log there, as a doc reads it back."""
    writing = pointer.get("writing")
    if writing is None or not isinstance(file.spec, dict):
        return False
    try:
        held = _rebuild(folder, pointer["doc"], writing["segment"], upto=writing["offset"], quiet=quiet,
                        whole=True)
        return doc_mapping.same(_normalized(_owned(file.spec)), doc_mapping.doc_to_dataflow(held))
    except (OSError, ValueError, RuntimeError):
        return False


def _load(entry: _OpenDoc) -> None:
    """Open the doc from its log, or build it anew from the spec when its state
    is lost; then carry in a spec written outside it, and build anew one grown
    too large.

    The log's segment is cut back to its last update that applies, so the
    next append's record is one a replay reads. A segment that cannot be cut
    back (:class:`_NotCut`), or that would be cut below a place something
    kept names in it (:class:`_NamedPastItsReplay`, :func:`_named_places`),
    past a record a backend left cut short before each open cut the log
    back, is left as it is, and nothing is appended to it: the doc is built
    anew, from the file when the file was written from past where the replay
    stops in that segment. Else its new log begins with what the file held
    when the old doc last wrote it, and takes what the old log holds past
    that as its first change (:func:`_built_anew`), so the log at the place
    the pointer names is what the file at the pointer's revision holds, as
    at any open, and a spec written outside it is carried in. Its tabs are
    told to reload (:func:`_reload_replaced`). So too a doc whose log does
    not read where the file was written from (:func:`_base_at_open`) and
    that holds what the file lacks: its new log begins with the file as it
    is now, on a disk that takes it (:func:`_built_anew_from_the_file`)."""
    if entry.unmade is not None:
        if not _has_spec(entry.user_key, entry.project_id):
            _load_unmade(entry)
            return
        entry.unmade = None  # made meanwhile: it opens as any dataflow
    folder = entry.folder()
    file = _spec_file(entry)
    if not isinstance(file.spec, dict):
        raise _NoDataflow(entry.project_id)
    pointer = _read_pointer(folder)
    doc = None
    uncut = None
    if pointer is not None:
        try:
            doc = _rebuild(folder, pointer["doc"], pointer["segment"], trim=True,
                           keep=lambda: _named_places(entry, pointer))
            if doc_mapping.doc_id(doc) != pointer["doc"]:
                logger.warning("the log of dataflow %s holds another doc than its pointer names", entry.project_id)
                doc = None
        except (_NotCut, _NamedPastItsReplay) as exc:
            logger.error("the log of dataflow %s is not cut back (%s); its doc is built anew, the log kept as it is",
                         entry.project_id, exc)
            if exc.doc is not None and doc_mapping.doc_id(exc.doc) == pointer["doc"]:
                uncut = exc
        except (OSError, ValueError, RuntimeError):
            logger.warning("the log of dataflow %s could not be read; its doc is built anew",
                           entry.project_id, exc_info=True)
            doc = None
    if doc is not None:
        opened = _base_at_open(folder, file, pointer)
        as_replayed = opened.read or doc_mapping.same(_normalized(opened.base), doc_mapping.doc_to_dataflow(doc))
        if as_replayed or not _built_anew_from_the_file(entry, opened, doc):
            _attach(entry, doc)
            entry.segment = pointer["segment"]
            entry.logged_end = log_end(entry)[2]
            entry.revision, entry.base, entry.folded = opened.revision, opened.base, opened.folded
            if not opened.read and as_replayed:
                # The doc holds what the file holds: the file reads as written
                # from where the log ends, a pair the doc's next pointer may name.
                entry.folded = _log_place(entry)
    elif uncut is not None and not (pointer["folded"]["segment"] == pointer["segment"]
                                    and pointer["folded"]["offset"] > uncut.replayed):
        # The file holds nothing the replay does not. The new log begins with
        # what the file held when the old doc last wrote it, as the pointer
        # says, and takes what the old log holds past that as its first
        # change; only then does the pointer name the new doc, so a failure
        # before leaves the old one named, its log as it is.
        opened = _base_at_open(folder, file, pointer)
        entry.revision, entry.base = opened.revision, opened.base
        _built_anew(entry, _owned(_in_sets({"dataflow": entry.base})),
                    carrying=doc_mapping.doc_to_dataflow(uncut.doc))
    else:
        # Built with its scenarios in sets; a file saved before sets is then
        # behind the doc, and written so.
        entry.revision, entry.base = file.revision, _owned(file.spec)
        _built_anew(entry, _owned(_in_sets(file.spec)))
    entry.loaded = True
    _put_taken_off_back(entry)
    # Before anything this open changes: the dataflow's first points are the
    # history it carries, or the dataflow as its doc holds it.
    history.first_points(entry)
    _catch_up(entry, file)
    if not entry.tabs:
        _built_anew_with_saved_joins(entry)
        _built_anew_if_grown(entry)
    with _lock:
        # Idle until a tab starts its sync (a read opens a doc with none).
        entry.idle_since = _clock()
    if not doc_mapping.same(_normalized(entry.base), doc_mapping.doc_to_dataflow(entry.doc)):
        _changed(entry)  # the spec is behind the doc
    else:
        _ensure_flusher()


def _built_anew_from_the_file(entry: _OpenDoc, opened: _Base, doc) -> bool:
    """Open the doc built anew from the file as it is (:func:`_built_anew`),
    its new log's first change what *doc*, the doc its log replays, holds
    past the file: an open that cannot read its log where the file was
    written from (*opened*, :func:`_base_at_open`), whose doc holds what the
    file lacks, so no place of the log holds what the file holds. The
    pointer then names a pair that holds before anything else is written.
    Whether it was built so: on a disk that does not take the new log, the
    doc opens as its log holds it instead, due to write its file, as before,
    rather than not at all. A doc that left memory as the build failed, its
    new log not put back (:func:`_put_back`), opens nothing: the open fails,
    and the next one reads its files again. Built or not, the doc's history
    is as the open found it: the carried change is no point of it and makes
    no first points (``history.recorded``), so a history with none is the
    open's to start (:func:`_load`), or its next change's, as in a doc not
    built anew."""
    entry.revision, entry.base = opened.revision, opened.base
    try:
        _built_anew(entry, _owned(_in_sets({"dataflow": entry.base})), carrying=doc_mapping.doc_to_dataflow(doc))
    except OSError:
        if entry.closed:
            raise
        logger.error("dataflow %s: its log does not read where its file was written from, and its doc could not "
                     "be built anew from the file; it opens as its log holds it", entry.project_id, exc_info=True)
        return False
    return True


def _built_anew_with_saved_joins(entry: _OpenDoc) -> None:
    """Build anew a doc its log kept from before the Spatial Join had code
    that holds a join saved so, so the doc the tabs edit holds each such
    join's code and widgets (``saved_joins``), as a read of the doc gives
    them: from what the file holds, which reads with them
    (``storage.read_spec_file``), carrying in the doc's dataflow so
    converted, with what the doc holds that the file lacks
    (:func:`_built_anew`)."""
    dataflow = doc_mapping.doc_to_dataflow(entry.doc)
    converted = saved_joins.converted_dataflow(dataflow)
    if converted is dataflow:
        return
    logger.info("the doc of dataflow %s holds a Spatial Join saved before its code; it is built anew",
                entry.project_id)
    _built_anew(entry, saved_joins.converted_dataflow(_owned(_in_sets({"dataflow": entry.base}))),
                carrying=converted)


def _built_anew_if_grown(entry: _OpenDoc) -> None:
    """Build anew a doc grown too large: each tab downloads its whole state when
    it joins, deleted items included. From what the file holds, carrying in
    the doc's dataflow, with what the doc holds that the file lacks
    (:func:`_built_anew`)."""
    size = len(entry.doc.get_update())
    if size <= REBUILD_FLOOR_BYTES:
        return
    dataflow = doc_mapping.doc_to_dataflow(entry.doc)
    fresh = doc_mapping.new_doc()
    doc_mapping.dataflow_to_doc(dataflow, fresh, doc_id="measure")
    if size <= GROWN_TOO_LARGE * len(fresh.get_update()):
        return
    logger.info("the doc of dataflow %s grew to %d bytes; it is built anew", entry.project_id, size)
    _built_anew(entry, _owned(_in_sets({"dataflow": entry.base})), carrying=dataflow)


@contextmanager
def _held(project_id: str, user_key: str, *, unmade: Optional[dict] = None) -> Iterator[_OpenDoc]:
    """The open doc of the dataflow, opened if it is not, with its lock held.
    A doc open under the same id for another account is not this dataflow's
    (only tests reuse an id across accounts): it is dropped, writing nothing.
    *unmade*, for a hosted guest's copy with no spec yet, is the spec of the
    dataflow it copies, which a doc this opens is built from in memory
    (:func:`_load_unmade`). Only the process that owns the dataflow keeps its
    doc, a copy's being the process its own id names: any other is refused
    (``owner_guard.NotTheOwner``)."""
    user_key = str(user_key)
    owner_guard.refuse(project_id, what="opening its doc")
    while True:
        with _lock:
            entry = _docs.get(project_id)
            if entry is not None and not entry.closed and entry.user_key != user_key:
                logger.warning("dataflow %s: a doc of another account's dataflow by that id is dropped", project_id)
                entry.closed = True
                entry = None
            if entry is None or entry.closed:
                entry = _docs[project_id] = _OpenDoc(project_id, user_key)
                entry.unmade = unmade
        with entry.lock:
            if entry.closed:
                continue
            if not entry.loaded:
                try:
                    _load(entry)
                except BaseException:
                    entry.closed = True
                    with _lock:
                        if _docs.get(project_id) is entry:
                            del _docs[project_id]
                    raise
                _reload_replaced(entry)
            yield entry
            return


def _reload_replaced(entry: _OpenDoc) -> None:
    """Once the dataflow's doc opened (:func:`_held`): tell each socket that
    synced another doc of it, one this doc was built anew in place of, to
    reload at once (:data:`RELOAD_EVENT`, ``{projectId, docId}``), as a start
    naming that doc is answered (:func:`_start`), and forget its sync. Each
    doc relays to its own room (:func:`_relay_room`), so nothing of this doc
    reaches such a socket meanwhile. A socket that synced the very doc that
    opened again, as after its doc left memory, syncs on: its next message
    finds no sync, and its new one carries what the server lacks. A word
    that cannot be sent to one socket is logged, and the next has its turn,
    and the open goes on: that socket's next message finds no sync, and its
    start naming the doc it holds is answered ``reload``."""
    with _lock:
        replaced = [sid for sid, synced in _sid_docs.items()
                    if synced.get(entry.project_id) not in (None, entry.doc_id)]
        for sid in replaced:
            del _sid_docs[sid][entry.project_id]
    sio = _socketio() if replaced else None
    if sio is None:
        return
    for sid in replaced:
        try:
            sio.emit(RELOAD_EVENT, {"projectId": entry.project_id, "docId": entry.doc_id}, to=sid,
                     namespace=COLLAB_NAMESPACE)
        except Exception:  # noqa: BLE001 - one socket's word keeps no other from its own
            logger.warning("dataflow %s: a tab of the doc it was built anew in place of could not be told to "
                           "reload", entry.project_id, exc_info=True)


def _open_entry(project_id: str, user_key: Optional[str] = None) -> Optional[_OpenDoc]:
    """The dataflow's doc, if it is open; with *user_key*, only if it is that
    account's. Read without :data:`_lock`, which a dict lookup does not need,
    since every tab's update asks it on its socket's own thread. A thread
    given that lock waits for the GIL before it can let it go, so with many
    threads at once a queue for it held up every room's sockets, their pings
    included, until their tabs gave up (stress run 42550568338)."""
    entry = _docs.get(project_id)
    if entry is None or entry.closed:
        return None
    if user_key is not None and entry.user_key != str(user_key):
        return None
    return entry


def _changed(entry: _OpenDoc) -> None:
    """Note a change the spec does not have yet. The writing thread is woken
    only when the doc's write becomes due: a later change moves that time no
    sooner (:func:`_save_due`), and the thread reads it again when it wakes,
    so steady typing does not wake it at every keystroke. Under the doc's
    lock, which :func:`_written` holds too, and without :data:`_lock`, as
    :func:`_open_entry` reads: a tab's update notes its change here."""
    now = _clock()
    entry.changed_at = now
    entry.changed_wall = time.time()
    due = entry.dirty_since is None
    if due:
        entry.dirty_since = now
        _wake.set()
    if due or _flusher is None or not _flusher.is_alive():
        _ensure_flusher()


def _save_due(entry: _OpenDoc) -> Optional[float]:
    """When the doc's changes are due in ``spec.trill.json``: a second after
    the last, and at most ten after the first."""
    if entry.dirty_since is None:
        return None
    return min(entry.changed_at + SAVE_IDLE_S, entry.dirty_since + SAVE_EVERY_S)


def _close_due(entry: _OpenDoc) -> Optional[float]:
    return None if entry.idle_since is None else entry.idle_since + CLOSE_AFTER_S


def _discard(entry: _OpenDoc) -> None:
    """Drop a doc whose dataflow is gone, writing nothing."""
    with entry.lock:
        entry.closed = True
        with _lock:
            if _docs.get(entry.project_id) is entry:
                del _docs[entry.project_id]


def _flush(entry: _OpenDoc) -> bool:
    """Write the doc's changes to ``spec.trill.json``, a spec written outside
    the doc carried in first. Whether it wrote."""
    try:
        folder = entry.folder()
    except ValueError:
        return False
    if not (folder / storage.SPEC_FILE).is_file():
        _discard(entry)  # the dataflow was deleted: its folder must not come back
        return False
    with _spec_lock(entry.user_key, entry.project_id):
        with entry.lock:
            with _lock:
                dirty = entry.dirty_since is not None
            if entry.closed or not entry.loaded or not dirty:
                return False
            file = _spec_file(entry)
            if not isinstance(file.spec, dict):
                _discard(entry)
                return False
            _catch_up(entry, file)
            _written(entry, file, file.spec)
            return True


def _written(entry: _OpenDoc, file: "storage.SpecFile", spec: dict, *,
             history: Optional[dict] = None) -> None:
    """Write ``spec.trill.json`` from the doc, which is then in step with it:
    *spec*, what the file holds (with a writer's changes beside the doc merged
    in, :func:`_merged_beside`), its dataflow the doc's. Each part of that
    dataflow that reads as the file holds it is kept as the file holds it, so a
    write changes only what changed (:func:`_as_the_file_holds`). The history
    stays out: a section a write leaves out stays on record (``write_spec``),
    so no write of the doc reads or rewrites it, but the sections *history*
    puts on record (the PUT's). Under the spec lock and the doc's.

    The pointer names the place in the log the write is from before the
    file is written, as one a write is under way from (``writing``), and
    names it as the place the spec was last written from once the file
    holds it (:func:`_mark_written`). A pointer write that fails before
    the file's writes nothing; one that fails after it leaves an open able
    to tell the file for the doc's own write (:func:`_base_at_open`)."""
    out = _spec_to_write(spec, doc_mapping.doc_to_dataflow(entry.doc), _dataflow_of(file.spec), history)
    place = _log_place(entry)
    _write_pointer(entry, writing=place)
    storage.write_spec(entry.user_key, entry.project_id, out)
    entry.revision = storage.spec_revision(entry.user_key, entry.project_id)
    entry.base = doc_mapping.owned(out["dataflow"])
    _mark_written(entry, place)
    with _lock:
        entry.dirty_since = entry.changed_at = None
        if not entry.tabs:
            entry.idle_since = _clock()  # leaves memory a while after its last write


def _spec_to_write(spec: dict, dataflow: dict, on_file: dict, history: Optional[dict]) -> dict:
    """What a write puts in ``spec.trill.json``: *spec*, what the file holds
    with a writer's changes beside the doc merged in (:func:`_merged_beside`),
    its dataflow *dataflow*, a doc's, as the file holds it (*on_file*, the
    file's dataflow, :func:`_as_the_file_holds`), and the history sections
    *history* puts on record."""
    out = _writable(spec)
    out["dataflow"] = _as_the_file_holds(dataflow, on_file, _dataflow_of(spec))
    if history:
        out.update(history)
    return out


def _as_the_file_holds(dataflow: dict, on_file: dict, beside: dict) -> dict:
    """The dataflow to write: *dataflow*, the doc's, as the file holds it
    (*on_file*, the file's whole dataflow), with the sections *beside* keeps
    beside the doc. The file's fields stay in its order, each that reads as the
    file holds it taken as the file holds it, and each node, connection and
    scenario likewise: a node the doc reads back in another form (an empty
    ``metadata`` left out, its fields in the layout's order) keeps the file's
    form until it changes. New fields come after, and a list the file leaves
    out, which the doc reads back empty, stays out. The file is read back with
    each node field the layout gives a node for something else under a name
    of its own (``doc_mapping.escaped``), as a write to the file alone holds
    it (:func:`_without_doc`)."""
    held = doc_mapping.owned(on_file)
    normal = doc_mapping.unescaped(_normalized(doc_mapping.escaped(held)))
    out: dict = {}
    for name in on_file:
        if name in doc_mapping.OUTSIDE_THE_DOC:
            if name in beside:
                out[name] = beside[name]
        elif name in dataflow:
            out[name] = _field_as_the_file_holds(
                name, dataflow[name], held[name], normal.get(name, doc_mapping.MISSING),
            )
    for name, value in dataflow.items():
        if name not in out and not (
            name not in held and doc_mapping.same(normal.get(name, doc_mapping.MISSING), value)
        ):
            out[name] = value
    for name in sorted(doc_mapping.OUTSIDE_THE_DOC):
        if name in beside and name not in out:
            out[name] = beside[name]
    return out


def _field_as_the_file_holds(name: str, value, held, read):
    """The doc's *value* of the dataflow's field *name*: as the file holds it
    (*held*, read back as *read*) when it reads the same, and a list of nodes,
    connections or scenarios entry by entry."""
    if doc_mapping.same(read, value):
        return held
    key = doc_mapping.KEYED_LISTS.get(name)
    if key and isinstance(value, list) and isinstance(held, list) and isinstance(read, list):
        return _entries_as_the_file_holds(value, held, read, key)
    return value


def _entries_as_the_file_holds(entries: list, held: list, read: list, key: str) -> list:
    """*entries*, each one that reads as the file's entry of its id reads
    (*held* as the file holds them, *read* as the doc reads them back) taken as
    the file holds it, and each that changed with its unchanged fields so."""

    def by_key(items: list) -> dict:
        return {item[key]: item for item in items if isinstance(item, dict) and isinstance(item.get(key), str)}

    theirs, normal = by_key(held), by_key(read)
    out = []
    for entry in entries:
        name = entry.get(key) if isinstance(entry, dict) else None
        if name not in theirs or name not in normal or not isinstance(theirs[name], dict):
            out.append(entry)
        elif doc_mapping.same(normal[name], entry):
            out.append(theirs[name])
        else:
            out.append(_fields_as_the_file_holds(entry, theirs[name], normal[name]))
    return out


def _fields_as_the_file_holds(entry: dict, held: dict, read: dict) -> dict:
    """*entry*, a changed one, in the order the file holds its fields: each
    field that reads as the file's (*held*, read back as *read*) taken as the
    file holds it, each the doc reads back as nothing (an empty ``metadata``)
    kept, each the doc took out left out, and new ones after."""
    out: dict = {}
    for field, was in held.items():
        if field in entry:
            out[field] = entry[field] if field not in read else _value_as_the_file_holds(
                entry[field], was, read[field],
            )
        elif field not in read:
            out[field] = was
    for field, value in entry.items():
        if field not in out:
            out[field] = value
    return out


def _value_as_the_file_holds(value, held, read):
    """A field's *value* as the file holds it (*held*, read back as *read*)
    when it reads the same, and an object (a node's ``metadata``) field by
    field."""
    if doc_mapping.same(read, value):
        return held
    if isinstance(value, dict) and isinstance(held, dict) and isinstance(read, dict):
        return _fields_as_the_file_holds(value, held, read)
    return value


def _close(entry: _OpenDoc) -> bool:
    """Take a doc no tab syncs out of memory, written first. Whether it went."""
    if entry.dirty_since is not None:
        _flush(entry)
    with entry.lock:
        if not entry.closed:
            history.close_typing(entry)
        with _lock:
            if entry.closed or entry.tabs or entry.dirty_since is not None or entry.idle_since is None:
                return False
            entry.closed = True
            if _docs.get(entry.project_id) is entry:
                del _docs[entry.project_id]
    return True


def unwritten_change_at(project_id: str) -> Optional[float]:
    """When the open doc last changed, as a Unix time, while
    ``spec.trill.json`` does not hold that change yet: the file is written a
    second after the last change (:data:`SAVE_IDLE_S`), so until then only the
    doc knows the dataflow changed. ``None`` for a doc not open or written."""
    entry = _open_entry(project_id)
    if entry is None:
        return None
    with _lock:
        return entry.changed_wall if entry.dirty_since is not None else None


def flush(project_id: str) -> bool:
    """Write the open doc's changes now. Whether it wrote ``spec.trill.json``."""
    entry = _open_entry(project_id)
    return entry is not None and _flush(entry)


def close(project_id: str) -> bool:
    """Take the doc out of memory now, written first, if no tab syncs it."""
    entry = _open_entry(project_id)
    if entry is None:
        return False
    with _lock:
        if entry.idle_since is None and not entry.tabs:
            entry.idle_since = _clock()
    return _close(entry)


def flush_due(now: Optional[float] = None) -> None:
    """Write each doc whose changes are due, and close each that is idle long
    enough. A doc whose write fails keeps no other from its own: the first
    failure is raised once every doc had its turn."""
    now = _clock() if now is None else now
    with _lock:
        entries = list(_docs.values())
    failed: Optional[BaseException] = None
    for entry in entries:
        try:
            with _lock:
                close_due, save_due = _close_due(entry), _save_due(entry)
            typing_due = history.next_due(entry)
            if typing_due is not None and now >= typing_due:
                with entry.lock:
                    if not entry.closed:
                        history.typing_due(entry, now)
            if close_due is not None and now >= close_due:
                _close(entry)
            elif save_due is not None and now >= save_due:
                _flush(entry)
        except Exception as exc:  # noqa: BLE001 - raised below, once every doc had its turn
            failed = failed or exc
    if failed is not None:
        raise failed


def _ensure_flusher() -> None:
    """Wake the writing thread, started first when none runs."""
    global _flusher
    if not BACKGROUND:
        return
    _wake.set()
    if _flusher is not None and _flusher.is_alive():
        return
    with _flusher_start:
        if _flusher is None or not _flusher.is_alive():
            _flusher = threading.Thread(target=_run_flusher, name="dataflow-docs", daemon=True)
            _flusher.start()


def _run_flusher() -> None:
    global _flusher
    while True:
        # Before reading what is due, so a change from here on ends the wait below.
        _wake.clear()
        failed = False
        try:
            flush_due()
        except Exception:  # noqa: BLE001 - a failed write must not stop the next ones
            logger.exception("writing the open dataflows' docs failed")
            failed = True
        with _lock:
            if not _docs or not BACKGROUND:
                if _flusher is threading.current_thread():
                    _flusher = None
                return
            dues = [due for entry in _docs.values()
                    for due in (_save_due(entry), _close_due(entry), history.next_due(entry))
                    if due is not None]
        wait = max(0.0, min(dues) - _clock()) if dues else CLOSE_AFTER_S
        if failed:
            wait = max(wait, SAVE_IDLE_S)  # a write that fails is tried again, not in a spin
        _wake.wait(timeout=wait)


def _written_and_closed(entry: _OpenDoc) -> None:
    """Write the open doc *entry* and take it out of memory, as a backend
    that stops (:func:`close_all`) or hands its dataflow over
    (:func:`close_others`) does. A doc that cannot be written, or whose
    typing under way cannot be made its point, goes all the same, its log
    holding what it changed."""
    if entry.dirty_since is not None:
        try:
            _flush(entry)
        except Exception:  # noqa: BLE001 - its log holds what the spec lacks; the next open writes it
            logger.exception("dataflow %s: its doc could not be written as it closed", entry.project_id)
    with entry.lock:
        if not entry.closed:
            try:
                history.close_typing(entry)
            except Exception:  # noqa: BLE001 - its log holds the typing; the doc closes all the same
                logger.exception("dataflow %s: its typing could not be made a point as it closed",
                                 entry.project_id)
        entry.closed = True
        with _lock:
            if _docs.get(entry.project_id) is entry:
                del _docs[entry.project_id]


def close_all() -> None:
    """Write every open doc and take them all out of memory, each as
    :func:`_written_and_closed` says: one that cannot be written goes all
    the same."""
    with _lock:
        entries = list(_docs.values())
    for entry in entries:
        _written_and_closed(entry)
    with _lock:
        _docs.clear()
        _sid_docs.clear()


def close_others() -> list[str]:
    """Write and take out of memory every open doc of a dataflow another
    process owns (``owner_guard.elsewhere``): what the home process holds
    once it has done the startup work alone
    (``owner_guard.before_the_others_serve``), which no tab syncs since
    nothing served yet. Each goes as :func:`_written_and_closed` says, as
    at a stop: one that cannot be written goes all the same, so no doc of a
    dataflow another process owns stays here. The ids of the dataflows it
    closed."""
    with _lock:
        entries = list(_docs.values())
    closed: list[str] = []
    for entry in entries:
        if entry.closed or owner_guard.elsewhere(entry.project_id) is None:
            continue
        _written_and_closed(entry)
        closed.append(entry.project_id)
    return closed


def reset_for_tests() -> None:
    """Forget every open doc, writing nothing, as a backend that stopped
    does: each leaves memory as a doc whose dataflow is gone does
    (:func:`_discard`), marked closed under its lock, once a thread at work
    on it is done. A doc's thread still draining its queue refuses what is
    left and ends first."""
    forgotten: list[_OpenDoc] = []
    while True:
        with _lock:
            entries = list(_docs.values())
        if not entries:
            break
        for entry in entries:
            _discard(entry)
        forgotten += entries
    with _lock:
        _sid_docs.clear()
        _agent_states.clear()
        _taken_off_while_closed.clear()
    for entry in forgotten:
        with entry.queue:
            drainer = entry.drainer
        if drainer is not None:
            drainer.join(timeout=10)


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------

def read(user_key: str, project_id: str) -> Optional[dict]:
    """The dataflow's spec as it is now: its open doc's dataflow over the file.
    A doc that is not open but whose log holds changes its spec does not, which
    a stopped backend can leave, is opened to read them. In a process that
    does not own the dataflow (``owner_guard.py``), whose owner may hold the
    doc open, the file and its log are replayed into a doc this process does
    not keep (:func:`_replayed`), and so they are when the doc's log could not
    take a spec written outside it (:class:`NotLogged`). The canvas of one of
    Curio's has any process read it, so no such read is a stray to note."""
    user_key = str(user_key)
    spec = storage.read_spec(user_key, project_id)
    if spec is None:
        return None
    owner = owner_guard.elsewhere(project_id)
    if owner is not None:
        if not made_from_a_name(project_id):
            owner_guard.noted("read", project_id, owner)
        return _replayed(user_key, project_id, spec)
    if _open_entry(project_id, user_key) is None and not _behind(user_key, project_id):
        return spec
    try:
        with _held(project_id, user_key) as entry:
            _catch_up(entry, _spec_file(entry))
            return _as_read(spec, entry)
    except (_NoDataflow, doc_mapping.DocMappingError):
        return spec
    except NotLogged:
        return _replayed(user_key, project_id, spec)


def _as_read(spec: dict, entry: _OpenDoc) -> dict:
    """*spec*, what the file holds, with the open doc's dataflow as its own,
    each part of it that reads as the file holds it as the file holds it: a
    read of an open doc reads as the file the doc will write."""
    return _read_with(spec, entry.doc)


def _read_with(spec: dict, doc) -> dict:
    """*spec* with *doc*'s dataflow as its own, as :func:`_as_read` reads it.
    A doc its log kept from before the Spatial Join had code reads with each
    join saved so converted (``saved_joins``), as the spec file reads."""
    dataflow = _dataflow_of(spec)
    out = dict(spec)
    read = saved_joins.converted_dataflow(doc_mapping.doc_to_dataflow(doc))
    out["dataflow"] = _as_the_file_holds(read, dataflow, dataflow)
    return out


#: How many times a replay reads the pointer, the file and the pointer again
#: before it takes the file alone: each time the owner wrote meanwhile.
REPLAY_TRIES = 3


def _replayed(user_key: str, project_id: str, spec: dict) -> dict:
    """The dataflow as it is now, read by a process that does not own it:
    *spec*, the file, with the doc its log holds as its dataflow, as the
    owner's doc reads it (:func:`_load`, :func:`_catch_up`). The doc is built
    in memory and dropped: nothing is opened, kept, written or relayed here.

    The owner may append to the log while this reads it: a record it is
    still writing ends the replay, and a pointer that moved between this
    read's two looks at it, a write of the file meanwhile, has it read again.
    A dataflow whose log is no further than its file, or whose log does not
    read, reads as its file."""
    if not _behind(user_key, project_id):
        return spec
    try:
        folder = storage.project_dir(user_key, project_id)
    except ValueError:
        return spec
    for _try in range(REPLAY_TRIES):
        pointer = _read_pointer(folder)
        if pointer is None:
            return spec
        file = storage.read_spec_file(user_key, project_id)
        if not isinstance(file.spec, dict):
            return spec
        if _read_pointer(folder) != pointer:
            continue
        try:
            doc = _replay_doc(folder, pointer, file)
        except (OSError, ValueError, RuntimeError, doc_mapping.DocMappingError):
            logger.warning("dataflow %s: its log could not be replayed here; its file is read", project_id,
                           exc_info=True)
            return spec
        return spec if doc is None else _read_with(spec, doc)
    logger.warning("dataflow %s: its owner wrote it through each of %d replays; its file is read",
                   project_id, REPLAY_TRIES)
    return spec


def _replay_doc(folder: Path, pointer: dict, file: "storage.SpecFile"):
    """The doc the log *pointer* names holds, with what *file* holds that was
    written outside the doc since the doc last wrote it carried in, as
    :func:`_load` and :func:`_catch_up` carry it in; ``None`` when the log
    holds another doc than its pointer names."""
    doc = _rebuild(folder, pointer["doc"], pointer["segment"], quiet=True)
    if doc_mapping.doc_id(doc) != pointer["doc"]:
        return None
    opened = _base_at_open(folder, file, pointer, quiet=True)
    if file.revision != opened.revision:
        with doc.transaction(origin=SPEC_ORIGIN):
            doc_mapping.apply_dataflow(doc, opened.base, _owned(_in_sets(file.spec)))
            _take_out(doc, tuple(_dangling(doc)))
    return doc


def is_open(project_id: str) -> bool:
    return _open_entry(project_id) is not None


def doc_id_of(project_id: str) -> Optional[str]:
    """The id of the dataflow's open doc."""
    entry = _open_entry(project_id)
    return entry.doc_id if entry is not None else None


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------

#: The kinds of :class:`Actor`.
PERSON = "person"
AGENT = "agent"
CURIO = "curio"


@dataclass(frozen=True)
class Actor:
    """Who makes a change to a dataflow: the origin of its transaction on the
    doc, so the change's place in the log can be named after it (Provenance's
    points). A person's own change names their account; an agent's, the agent
    and the account that asked it; Curio's own (an example's shipped copy, a
    dataset moved to its new id), the account it writes for."""

    #: :data:`PERSON`, :data:`AGENT` or :data:`CURIO`.
    kind: str
    #: The account: the person who made the change, or who asked the agent.
    by: str
    #: The agent that made it, as its manifest's coordinate.
    agent: Optional[str] = None
    #: What made it, in a word: ``save``, ``apply``, ``plan``, ``solve``...
    what: str = ""


def person(by, what: str) -> Actor:
    """A person's own change: *by* is their account."""
    return Actor(PERSON, str(by), None, what)


def by_agent(agent: Optional[str], by, what: str) -> Actor:
    """An agent's change: *agent* its coordinate, *by* the account that asked."""
    return Actor(AGENT, str(by), agent or None, what)


def by_curio(by, what: str) -> Actor:
    """Curio's own change to the account *by*'s dataflow."""
    return Actor(CURIO, str(by), None, what)


#: The room's role of the account that owns the dataflow (``projects/access.OWNER``).
_OWNER_ROLE = "owner"


def _by_its_owner(user_key: str, origin) -> bool:
    """Whether a change of *origin* to the dataflow the store *user_key*
    holds is its owner's own, which puts what it names of her store within
    her editors' reach (``owner_uses.py``): her tab's (the room's owner), a
    writer's for her account (her request, an agent run she asked for,
    Curio's own change for her), or a spec written on the server outside the
    doc. An editor's tab, and a writer's for an editor, an agent run an
    editor asked for among them, are not; nor is a merge rule's."""
    if isinstance(origin, history.Tab):
        return (origin.me or {}).get("role") == _OWNER_ROLE
    if isinstance(origin, Actor):
        return origin.by == str(user_key)
    return origin == SPEC_ORIGIN


def _writable(spec) -> dict:
    """*spec* but its history, which no writer writes."""
    return {key: value for key, value in spec.items() if key not in storage.HISTORY_KEYS}


class Live(dict):
    """A dataflow's spec as it is now (:func:`live`), handed to one writer,
    which changes it as a dict and hands it to :func:`write`. It remembers
    what it was handed, :attr:`base`, so a write applies only what the writer
    changed since and leaves alone what anyone else changed meanwhile. It holds
    no history: no writer writes one, and storage keeps it as it is."""

    #: It compares as the spec it holds; what it remembers takes no part.
    __eq__ = dict.__eq__

    def __init__(self, spec: dict, *, user_key: str, project_id: str):
        super().__init__(spec)
        self.user_key = str(user_key)
        self.project_id = project_id
        self.base = copy.deepcopy(_writable(self))
        #: What the last :func:`write` of it did, or of the block of
        #: :func:`writing` that handed it.
        self.written: Optional[Written] = None


class Written(NamedTuple):
    """What a write did."""

    #: Whether the writer's change was written: the doc's log holds it, or
    #: ``spec.trill.json`` does what the file alone keeps; not when the
    #: writer changed nothing, nor for a dataflow deleted while it worked.
    wrote: bool
    #: The nodes the write refused, each for a change made to it after the
    #: writer read it: other code than the writer was handed (and than it
    #: wrote), so the writer's code did not land, nor, for a node *tied*
    #: names, its metadata; for a node *tied* names, a widget of a name the
    #: writer adds, so neither its code nor its metadata landed; and, for a
    #: node *tied* or *standing* names, its removal. A write to the file alone
    #: refuses the same nodes, against the file (:func:`_without_doc`).
    refused: tuple = ()
    #: The connections the writer drew that did not land: an end of each was
    #: a node someone removed before the write.
    dropped: tuple = ()
    #: The fields of the dataflow the writer had checked (:func:`write`'s
    #: *checked*) that the doc kept, or the file for a write the doc has no
    #: place for: each held other than what the writer was handed, so the
    #: writer's did not land.
    kept: tuple = ()


def _has_spec(user_key: str, project_id: str) -> bool:
    try:
        return (storage.project_dir(user_key, project_id) / storage.SPEC_FILE).is_file()
    except (OSError, ValueError):
        return False


@contextmanager
def _spec_lock(user_key: str, project_id: str) -> Iterator[None]:
    """The dataflow's spec lock, unless this thread holds it already (it is
    not reentrant): a writer may run under the lock its caller took for a
    longer read-modify-write."""
    if storage.holds_spec_lock(user_key, project_id):
        yield
        return
    with storage.spec_write_lock(user_key, project_id):
        yield


def live(user_key: str, project_id: str) -> Optional[Live]:
    """The dataflow's spec as it is now, for a writer to change and hand to
    :func:`write`: its open doc's dataflow over what ``spec.trill.json``
    holds (a doc whose log holds changes the file does not is opened to read
    them), without the history, or the file and its log replayed when the
    doc's log could not take a spec written outside it (:func:`read`). ``None``
    when the dataflow has no spec. A writer's read is refused in a process
    that does not own the dataflow (``owner_guard.NotTheOwner``): only its
    owner writes it."""
    user_key = str(user_key)
    owner_guard.refuse(project_id, what="a writer's read of it")
    file = storage.read_spec_file(user_key, project_id)
    if not isinstance(file.spec, dict):
        return None
    spec = file.spec
    if _open_entry(project_id, user_key) is not None or _behind(user_key, project_id):
        with suppress(_NoDataflow, doc_mapping.DocMappingError):
            try:
                with _held(project_id, user_key) as entry:
                    now = _spec_file(entry)
                    if isinstance(now.spec, dict):
                        _catch_up(entry, now)
                        spec = _as_read(now.spec, entry)
            except NotLogged:
                spec = _replayed(user_key, project_id, spec)
    return Live(_writable(spec), user_key=user_key, project_id=project_id)


def write(user_key: str, project_id: str, spec: Live, actor: Actor, *,
          on_refused: Optional[Callable[[tuple], None]] = None,
          on_dropped: Optional[Callable[[tuple], None]] = None,
          point: Optional[dict] = None,
          backfilled: Iterable[str] = (),
          checked: Iterable[str] = (),
          on_kept: Optional[Callable[[tuple], None]] = None,
          tied: Iterable[str] = (),
          standing: Iterable[str] = ()) -> Written:
    """Write what a writer changed in *spec*, which :func:`live` handed it,
    since then (or since its last write): one short transaction on the
    dataflow's doc, *actor* its origin, under the spec lock (unless this
    thread holds it) and then the doc's lock. The change is added to the
    doc's log and relayed to its tabs, and ``spec.trill.json`` is written at
    once.

    * A node's code lands only where the doc still holds the code the writer
      was handed (the check Undo uses). Otherwise the doc keeps its own and the
      node is in :attr:`Written.refused`; *on_refused*, given, is called with
      those ids before the file is written, so the writer can say so in the
      sections it writes beside the doc. The metadata of a node *tied* names,
      its widgets among it, lands only with that node's code, in the same
      transaction: refused, the node keeps both. A tied node is refused too
      where it took a widget of a name the writer adds, or was removed, after
      the writer read it, and so is a node *standing* names where it was
      removed. Any other change lands as a person's does.
    * A connection the writer drew lands only where the doc still holds both
      its ends, checked in the same transaction: one to a node someone
      removed after the writer read the dataflow is taken out there, and is
      in :attr:`Written.dropped`; *on_dropped*, given, is called with those
      ids before the file is written, as *on_refused* is. A connection a tab
      drew since to a node the writer removes is taken out there too, and
      the tab is told (:func:`_drop_dangling_connections`).
    * A field of the dataflow *checked* names, such as its goal, lands as a
      node's code does: only while the doc still holds what the writer was
      handed, checked in the same transaction. Otherwise the doc keeps its
      own and the field is in :attr:`Written.kept`; *on_kept*, given, is
      called with those names before the file is written, as *on_refused*
      is. Any other field lands as a person's change to it does.
    * A write the doc's layout has no place for (a node field named as a
      key the layout gives a node for something else, such as ``place``) is
      the same merge, in a doc of its own built from the file, written to
      the file alone, so each check above is made against the file
      (:func:`_without_doc`).
    * The agents' sections are written beside the doc
      (:func:`_merged_beside`). A change to them alone is written to the file
      alone: a tab gets none of it, and the doc reads the file's next
      revision as one that changed nothing it holds. A change the write makes
      to the agents' attachments is told to the tabs of the dataflow's owner
      and editors, each of which lists its agents again
      (:func:`_tell_attachments`).
    * Nothing is written when the writer changed nothing, nor for a dataflow
      deleted meanwhile, whose folder must not come back.
    * *point*, given, is the history's point the change is (``history.py``):
      its kind, what it is and whose, in place of the point the history names
      a writer's change by.
    * *backfilled*, given, are packages the write names in a lockfile that
      named none, which read as them already, from the dataflow's nodes
      (``spec_packages.project_packages``): writing them down is no one's
      choice of them, so their lockfile entries put none of them on the record
      of what the owner put in (``owner_uses.py``).
    * A change the doc's log cannot take, as on a full disk, is taken back out
      of the doc, and nothing is written, relayed or recorded: the write
      raises :class:`NotLogged`, an ``OSError``, and *spec* stays as it was
      handed, so a write of it again tries the same change.
    * A change the doc's log holds is kept, and the write says so: a write of
      ``spec.trill.json``, or of the pointer around it, that then fails
      leaves the doc due, so its next write holds the change. What only the
      file keeps, the sections beside the doc, is kept once the file holds
      it: a write that changed them raises when the file did not take them,
      though its change to the doc is kept (:func:`_written_once_logged`).

    *spec* then remembers what it holds as written, so its next write applies
    only what changed after this one."""
    if not isinstance(spec, Live):
        raise TypeError("a writer writes the spec dataflow_docs.live handed it")
    user_key = str(user_key)
    if (spec.user_key, spec.project_id) != (user_key, project_id):
        raise ValueError(f"the spec handed to write is not dataflow {project_id}'s")
    if actor.kind == AGENT:
        _without_keys_an_agent_wrote(spec, project_id, actor)
    if doc_mapping.same(_writable(spec), spec.base):
        spec.written = Written(False)
        return spec.written
    attachments = _attachments_of(spec.base)
    written = _write(user_key, project_id, spec.base, spec, actor, on_refused=on_refused, on_dropped=on_dropped,
                     point=point, backfilled=backfilled, checked=checked, on_kept=on_kept, tied=tied,
                     standing=standing)
    spec.base = copy.deepcopy(_writable(spec))
    spec.written = written
    if written.wrote:
        _tell_attachments(project_id, attachments, _attachments_of(spec.base))
    return written


def _without_keys_an_agent_wrote(spec: Live, project_id: str, actor: Actor) -> None:
    """*spec*, an agent's change, with every key of the dataflow's members
    taken out of each text the agent wrote (``sink_keys``), a line at a
    time. A text the dataflow held as the writer was handed it stays as it
    is: a person's own code keeps what she wrote, whoever writes beside it."""
    keys = sink_keys.keys(dataflow=project_id, accounts=(spec.user_key, actor.by))
    if not keys:
        return
    handed: set = set()
    map_texts(spec.base, lambda text: handed.add(text) or text)

    def scrubbed(holder, at) -> None:
        # In place, so a writer that holds a part of *spec* still holds it.
        item = holder[at]
        if isinstance(item, str):
            if item not in handed:
                holder[at] = keys.text(item)
        elif isinstance(item, dict):
            for key in list(item):
                scrubbed(item, key)
        elif isinstance(item, list):
            for index in range(len(item)):
                scrubbed(item, index)

    for name in [name for name in spec if name not in storage.HISTORY_KEYS]:
        scrubbed(spec, name)


@contextmanager
def writing(user_key: str, project_id: str, actor: Actor, *,
            on_refused: Optional[Callable[[tuple], None]] = None) -> Iterator[Optional[Live]]:
    """The block form of :func:`live` and :func:`write`: the dataflow as it
    is now, for the block to change with no lock held, written when the block
    ends without an exception (what the write did is the spec's
    :attr:`Live.written`). ``None`` when the dataflow has no spec, and then
    nothing is written."""
    spec = live(user_key, project_id)
    yield spec
    if spec is not None:
        write(user_key, project_id, spec, actor, on_refused=on_refused)


def put(user_key: str, project_id: str, spec: dict, *, over: Optional[Live], actor: Actor,
        backfilled: Iterable[str] = (), point: Optional[dict] = None) -> Written:
    """The whole-dataflow PUT (scripts, tests, the Projects page, a program's change), the one
    write that is not a writer's change and so the deliberate exception: one
    transaction makes the doc match *spec*, from *over*, the dataflow as the
    PUT read it under the spec lock (:func:`live`), so what changed in the doc
    since stays wherever *spec* leaves it alone; the history sections *spec*
    holds go on record. The loss rule is the caller's
    (``concurrency.assert_save_keeps_server_work``), checked against *over*.
    *backfilled* and *point* are :func:`write`'s. A dataflow with no spec, *over*
    ``None``, is made by it (:func:`create`). Each node's agents' selections
    are the ones *over* holds: whatever *spec* holds of them, the doc keeps
    its own (:func:`_selections_of`)."""
    if over is None:
        create(user_key, project_id, spec, actor)
        return Written(True)
    spec = _selections_of(over.base, spec)
    history = {key: spec[key] for key in storage.HISTORY_KEYS if key in spec}
    written = _write(str(user_key), project_id, over.base, spec, actor, history=history, backfilled=backfilled,
                     point=point)
    if written.wrote:
        _tell_attachments(project_id, _attachments_of(over.base), _attachments_of(spec))
    return written


def create(user_key: str, project_id: str, spec: dict, actor: Actor) -> Live:
    """Write a dataflow made anew: a new one, or an example's shipped copy
    written over the copy it replaces. Its doc is built from it when it next
    opens, with a new id and a new log, beside the log of any doc it replaces.
    While a doc of it is open, one transaction makes that doc match it
    instead, so its tabs stay in step, and once the doc's log holds it, a
    failed write of the file, or of the pointer around it, fails the create
    only when the file did not take what only it keeps, as a writer's
    (:func:`_written_once_logged`). The spec as written, for a writer to
    change next.

    No spec lock: a create writes before its dataflow's row is committed, and
    the example seeder holds its database write through its walk (#909); an
    open doc's lock keeps the doc and the file whole.

    A hosted guest's copy whose doc a room opened before the copy was made
    (:attr:`_OpenDoc.unmade`) is made from that doc (:func:`_made_from_its_doc`),
    so the tabs that hold it sync on.

    In a process that does not own the dataflow (``owner_guard.py``), as when
    a create's request reached another than the one its new dataflow is for,
    the files are written and no doc is kept: the owner builds the doc when it
    first opens it, or, holding one open, carries the file in as a write
    outside its doc (:func:`_catch_up`).

    A dataflow made anew holds no agent's selection (:func:`_no_selections_in`),
    but for one Curio makes itself (:data:`CURIO`), such as an example's
    shipped copy or a hosted guest's copy of an example, which keeps those of
    *spec*."""
    user_key = str(user_key)
    if actor.kind != CURIO:
        spec = _no_selections_in(spec)
    mine = _writable(spec)
    owner = owner_guard.elsewhere(project_id)
    if owner is not None:
        owner_guard.noted("create", project_id, owner)
        storage.write_spec(user_key, project_id, spec)
        _drop_pointer(user_key, project_id)
        _made_anew(user_key, project_id, actor)
        return Live(mine, user_key=user_key, project_id=project_id)
    if _made_from_its_doc(user_key, project_id, spec, actor):
        return Live(mine, user_key=user_key, project_id=project_id)
    if _open_entry(project_id, user_key) is not None and doc_mapping.mappable(doc_mapping.owned(_dataflow_of(mine))):
        with suppress(_NoDataflow, doc_mapping.DocMappingError):
            with _held(project_id, user_key) as entry:
                file = _spec_file(entry)
                if isinstance(file.spec, dict):
                    _catch_up(entry, file)
                    _roll(entry)
                    before = _clocks(entry.doc)
                    with _logged_or_taken_out(entry):
                        with entry.doc.transaction(origin=actor):
                            doc_mapping.apply_dataflow(
                                entry.doc, doc_mapping.doc_to_dataflow(entry.doc),
                                doc_mapping.owned(_dataflow_of(mine)),
                            )
                        own = _the_servers_own(entry, before)
                        _noted(entry, actor, own)
                        _commit(entry, skip_sid=None, origin=actor if own else TAKEN_IN_ORIGIN)
                    _written_once_logged(entry, file, mine, history={
                        key: spec[key] for key in storage.HISTORY_KEYS if key in spec
                    })
                    _made_anew(user_key, project_id, actor)
                    return Live(mine, user_key=user_key, project_id=project_id)
    entry = _open_entry(project_id)
    if entry is not None:
        _discard(entry)
    storage.write_spec(user_key, project_id, spec)
    # A doc that opens before its pointer goes reads this file's revision as a
    # write outside it and catches up to it (:func:`_catch_up`).
    _drop_pointer(user_key, project_id)
    _made_anew(user_key, project_id, actor)
    # A room that opened the doc of a copy in memory meanwhile: its doc is
    # this copy's, written from it.
    _made_from_its_doc(user_key, project_id, spec, actor)
    return Live(mine, user_key=user_key, project_id=project_id)


def _made_from_its_doc(user_key: str, project_id: str, spec: dict, actor: Actor) -> bool:
    """Make the hosted guest's copy *project_id* from the doc a room opened of
    it in memory (:attr:`_OpenDoc.unmade`), when one is open: its log starts
    from the doc as its tabs hold it, its history's first points are that
    dataflow, the doc takes what *spec*, the dataflow the copy copies as it is
    now, changed since it was built (one transaction, relayed to its tabs),
    and ``spec.trill.json`` is written from it. The doc keeps its id, so its
    tabs sync on. Whether such a doc was open. Under the copy's spec lock, as
    ``visitor_copies.make`` takes it, then the doc's. A copy whose log or
    spec cannot be written is not made: its doc leaves memory, writing
    nothing more, and the error is raised, so its tabs' next start opens
    the copy not made yet again (``visitor_copies.make``)."""
    entry = _open_entry(project_id, user_key)
    if entry is None:
        return False
    mine = _writable(spec)
    with entry.lock:
        if entry.closed or entry.unmade is None or not entry.loaded:
            return False
        entry.unmade = None
        try:
            _begin_log(entry)
            history.first_points(entry)
            theirs = doc_mapping.owned(_dataflow_of(mine))
            if doc_mapping.mappable(theirs):
                _roll(entry)
                before = _clocks(entry.doc)
                with entry.doc.transaction(origin=actor):
                    doc_mapping.apply_dataflow(entry.doc, doc_mapping.doc_to_dataflow(entry.doc), theirs)
                own = _the_servers_own(entry, before)
                _noted(entry, actor, own)
                _commit(entry, skip_sid=None, origin=actor if own else TAKEN_IN_ORIGIN)
            _written(entry, storage.SpecFile(mine, 0), mine, history={
                key: spec[key] for key in storage.HISTORY_KEYS if key in spec
            })
        except BaseException:
            _discard(entry)
            raise
    _made_anew(user_key, project_id, actor)
    return True


def _made_anew(user_key: str, project_id: str, actor: Actor) -> None:
    """The record of what the owner put in a dataflow made anew
    (``owner_uses.py``): when its owner made it, the record is dropped and
    made again from what it names when it is next read or changed. Made by
    anyone else, it keeps its record, and one it had none of is recorded with
    nothing of hers."""
    if _by_its_owner(user_key, actor):
        owner_uses.forget(user_key, project_id)
    else:
        nothing = owner_uses.entries({})
        owner_uses.changed(user_key, project_id, nothing, nothing, by_owner=False)


def _dataflow_of(spec: dict) -> dict:
    return spec.get("dataflow") if isinstance(spec.get("dataflow"), dict) else {}


def _no_selections_in(spec: dict) -> dict:
    """*spec* with no node holding an agent's selection: a copy, when any
    did, and *spec* itself otherwise."""
    return _selections_of({}, spec)


def _selections_of(base: dict, spec: dict) -> dict:
    """*spec* with each node holding the agents' selections the node of its
    id in *base* holds, and none where that node holds none: a copy, when
    that changes a node, and *spec* itself otherwise."""
    nodes = _dataflow_of(spec).get("nodes")
    if not isinstance(nodes, list):
        return spec
    field = doc_mapping.SELECTIONS_FIELD
    held: dict = {}
    base_nodes = _dataflow_of(base).get("nodes")
    for node in base_nodes if isinstance(base_nodes, list) else ():
        metadata = node.get("metadata") if isinstance(node, dict) else None
        if isinstance(metadata, dict) and field in metadata and isinstance(node.get("id"), str):
            held[node["id"]] = metadata[field]
    out = [_node_with_selections(node, field, held) for node in nodes]
    if all(new is old for new, old in zip(out, nodes)):
        return spec
    return {**spec, "dataflow": {**_dataflow_of(spec), "nodes": out}}


def _node_with_selections(node: Any, field: str, held: dict) -> Any:
    """*node* holding at its metadata's *field* what *held* holds for its id,
    or nothing there when *held* holds nothing for it: *node* itself when it
    holds that already, or holds a metadata that is no object."""
    metadata = node.get("metadata", {}) if isinstance(node, dict) else None
    if not isinstance(metadata, dict):
        return node
    node_id = node.get("id")
    kept = held.get(node_id, doc_mapping.MISSING) if isinstance(node_id, str) else doc_mapping.MISSING
    if doc_mapping.same(metadata.get(field, doc_mapping.MISSING), kept):
        return node
    settings = {name: value for name, value in metadata.items() if name != field}
    if kept is not doc_mapping.MISSING:
        settings[field] = copy.deepcopy(kept)
    return {**node, "metadata": settings}


def _member(source, name: str):
    """*source*'s member *name*, or ``doc_mapping.MISSING``."""
    return source[name] if isinstance(source, dict) and name in source else doc_mapping.MISSING


def _drop_pointer(user_key: str, project_id: str) -> None:
    """Forget where the dataflow's log is, so its doc is built anew from
    ``spec.trill.json`` when it next opens. The log stays where it is."""
    with suppress(FileNotFoundError, ValueError):
        (storage.project_dir(user_key, project_id) / POINTER_FILE).unlink()


def _write(user_key: str, project_id: str, base: dict, mine, actor: Actor, *,
           on_refused: Optional[Callable[[tuple], None]] = None,
           on_dropped: Optional[Callable[[tuple], None]] = None,
           history: Optional[dict] = None, point: Optional[dict] = None,
           backfilled: Iterable[str] = (), checked: Iterable[str] = (),
           on_kept: Optional[Callable[[tuple], None]] = None, tied: Iterable[str] = (),
           standing: Iterable[str] = ()) -> Written:
    """What :func:`write` and :func:`put` write: the change from *base* to
    *mine*, under the spec lock, the nodes *tied* and *standing* name as
    :func:`write` says. A connection it leaves pointing at a node the doc no
    longer holds, one it draws or one a tab drew to a node it removes, is
    taken out in its own transaction (:func:`_drop_dangling_connections`). A
    write the doc's layout has no place for is the same merge, in a doc of
    its own, to the file alone (:func:`_without_doc`). Refused in a process
    that does not own the dataflow (``owner_guard.NotTheOwner``), whatever it
    changes: the owner's doc and tabs must have it."""
    owner_guard.refuse(project_id, what="a write to it")
    if not _has_spec(user_key, project_id):
        return Written(False)
    # Read again by _without_doc after a DocMappingError.
    checked, tied, standing = tuple(checked), tuple(tied), tuple(standing)
    hooks = {"on_refused": on_refused, "on_dropped": on_dropped, "on_kept": on_kept}
    with _spec_lock(user_key, project_id):
        # Every writer's scenarios land in sets, as the canvas writes them, and
        # the writer's own spec holds them so after its write.
        theirs = _writable(mine)
        project_scenarios.normalize_spec_scenarios(theirs, keep_empty=True)
        if not doc_mapping.mappable(doc_mapping.owned(_dataflow_of(theirs))):
            return _without_doc(user_key, project_id, base, mine, history, actor, backfilled,
                                checked=checked, tied=tied, standing=standing, **hooks)
        if doc_mapping.same(doc_mapping.owned(_dataflow_of(base)), doc_mapping.owned(_dataflow_of(theirs))):
            # Nothing the doc holds: the sections beside it, to the file alone.
            file = storage.read_spec_file(user_key, project_id)
            if not isinstance(file.spec, dict):
                return Written(False)
            out = _merged_beside(file.spec, base, theirs)
            if history:
                out.update(history)
            storage.write_spec(user_key, project_id, out)
            return Written(True)
        try:
            with _held(project_id, user_key) as entry:
                file = _spec_file(entry)
                if not isinstance(file.spec, dict):
                    _discard(entry)
                    return Written(False)
                _catch_up(entry, file)
                _roll(entry)
                drawn = _drawn(base, theirs)
                graph = _graph_keys(entry.doc)
                kept: list[str] = []
                before = _clocks(entry.doc)
                with _logged_or_taken_out(entry):
                    with entry.doc.transaction(origin=actor):
                        refused = tuple(doc_mapping.apply_dataflow(
                            entry.doc, doc_mapping.owned(_dataflow_of(base)),
                            doc_mapping.owned(_dataflow_of(theirs)), checked=checked, kept=kept, tied=tied,
                            standing=standing,
                        ))
                        # Checked again here, under the doc's lock, by the rule a
                        # tab's change meets: a node removed after the writer read
                        # the dataflow takes the writer's connections to it out,
                        # and a node the writer removes takes out those a tab drew
                        # to it since, whose drawer is told.
                        dropped = tuple(_dangling(entry.doc, drawn))
                        _take_out(entry.doc, dropped)
                        notices = _drop_dangling_connections(entry, None, _writer(entry, actor), graph, held=True)
                    own = _the_servers_own(entry, before)
                    _noted(entry, actor, own, backfilled=backfilled)
                    # A write that took in more than it made is no one's, its own point too.
                    _commit(entry, skip_sid=None, origin=actor if own else TAKEN_IN_ORIGIN,
                            point=point if own else None)
                _tell(notices)
                written = Written(True, refused, dropped, tuple(kept))
                if _tell_the_writer(project_id, actor, written, "the doc's", **hooks):
                    theirs = _writable(mine)
                _written_once_logged(entry, file, _merged_beside(file.spec, base, theirs), history=history)
                return written
        except _NoDataflow:
            return Written(False)
        except doc_mapping.DocMappingError:
            return _without_doc(user_key, project_id, base, mine, history, actor, backfilled,
                                checked=checked, tied=tied, standing=standing, **hooks)


def _tell_the_writer(project_id: str, actor: Actor, written: Written, held: str, *,
                     on_refused: Optional[Callable[[tuple], None]],
                     on_dropped: Optional[Callable[[tuple], None]],
                     on_kept: Optional[Callable[[tuple], None]]) -> bool:
    """Log what of a writer's change did not land, and call the writer's hook
    for each part of it, before the file is written, as :func:`write` says:
    the nodes *written* refused, the connections it dropped and the checked
    fields *held*, the doc's or the file's, kept. Whether a hook was called,
    after which the writer's spec is read again, as a hook may change what it
    writes beside the doc."""
    what = actor.what or actor.kind
    for node_id in written.refused:
        logger.info("dataflow %s: node %s changed while %s worked; %s stays", project_id, node_id, what, held)
    if written.dropped:
        logger.info("dataflow %s: %s drew %d connection(s) to a node removed meanwhile; none landed",
                    project_id, what, len(written.dropped))
    if written.kept:
        logger.info("dataflow %s: %s changed while %s worked; %s stays",
                    project_id, ", ".join(written.kept), what, held)
    called = False
    for ids, hook in ((written.refused, on_refused), (written.dropped, on_dropped), (written.kept, on_kept)):
        if ids and hook is not None:
            hook(ids)
            called = True
    return called


def _written_once_logged(entry: _OpenDoc, file: "storage.SpecFile", spec: dict, *,
                         history: Optional[dict] = None) -> None:
    """Write ``spec.trill.json`` once the doc's log holds a writer's change,
    a dataflow made anew over the open doc among them (:func:`create`), from
    *spec* (:func:`_written`). The change is kept, so a write of the file, or
    of the pointer around it, that then fails, as on a full disk, is logged,
    not raised: the doc stays due, and its next write holds the change. What
    only the file keeps, *spec*'s members beside the doc
    (:func:`_only_the_file_keeps`) and the history sections *history*, is
    kept once the file holds it: when the write changed a member beside the
    doc, or puts history sections on record, and the file did not take it,
    the failure is raised, as that part is not kept."""
    revision = entry.revision
    try:
        _written(entry, file, spec, history=history)
    except OSError:
        # _written takes the revision it wrote only once the file holds it.
        if entry.revision == revision and (history or not doc_mapping.same(
                _only_the_file_keeps(spec), _only_the_file_keeps(file.spec))):
            raise
        logger.warning("dataflow %s: a writer's change its log holds is kept, but the write of its file, or of "
                       "the pointer around it, failed; the doc writes it when next due", entry.project_id,
                       exc_info=True)


def _only_the_file_keeps(spec: dict) -> dict:
    """What of *spec* only the file keeps, the doc holding none of it: each
    top-level member but the dataflow and the history, and each section of
    the dataflow kept beside the doc (``doc_mapping.OUTSIDE_THE_DOC``)."""
    kept = {key: value for key, value in spec.items() if key != "dataflow" and key not in storage.HISTORY_KEYS}
    dataflow = _dataflow_of(spec)
    kept["dataflow"] = {name: dataflow[name] for name in sorted(doc_mapping.OUTSIDE_THE_DOC) if name in dataflow}
    return kept


def _without_doc(user_key: str, project_id: str, base: dict, mine, history: Optional[dict],
                 actor: Actor, backfilled: Iterable[str] = (), *, checked: Iterable[str] = (),
                 tied: Iterable[str] = (), standing: Iterable[str] = (),
                 on_refused: Optional[Callable[[tuple], None]] = None,
                 on_dropped: Optional[Callable[[tuple], None]] = None,
                 on_kept: Optional[Callable[[tuple], None]] = None) -> Written:
    """A write the doc's layout has no place for (``doc_mapping.mappable``),
    to the file alone: the merge a write to the doc makes, in a doc of its
    own built from the file, read under the spec lock the write holds, which
    no tab syncs and no log keeps. Each node field the layout gives a node for
    something else, such as ``place``, is held there under a name of its own
    and written back under its own (``doc_mapping.escaped``). So the writer's
    change from *base* to *mine*, its spec, lands as :func:`write` says, the
    file in the doc's place: a node's code only where the file still holds
    the code the writer read, a node *tied* or *standing* names and a field
    *checked* names likewise, a node removed meanwhile left out, and what
    anyone changed meanwhile as it is. A connection the writer drew to a
    node that is gone does not land, and one a write leaves pointing at a
    node it removes is taken out, as the doc's rule takes it out
    (:func:`_drop_dangling_connections`). *on_refused*, *on_dropped* and
    *on_kept* are called before the file is written, as :func:`write` says;
    *actor* is the writer for the record of what the owner put in
    (``owner_uses.py``), *backfilled* as :func:`write` says. The dataflow's
    doc, if open, first writes what its tabs changed that the file does not
    hold yet and ends its typing under way, so the merge keeps what they
    typed, and the history its point, and is then let go
    (:func:`_let_go_written`).
    While the file holds such a field, no doc can be built from it: a tab's
    start is refused (``unmappable``), and a doc opened during the write,
    which holds the dataflow from before it, goes too, writing nothing
    (:func:`_let_go_opened_meanwhile`). Once a write takes the field out, the
    doc's next open builds it anew from the file."""
    logger.warning("dataflow %s: a write the doc's layout has no place for is written to the file alone",
                   project_id)
    entry = _open_entry(project_id)
    if entry is not None:
        _let_go_written(entry, user_key)
    _drop_pointer(user_key, project_id)
    file = storage.read_spec_file(user_key, project_id)
    if not isinstance(file.spec, dict):
        return Written(False)
    theirs = _in_sets(_writable(mine))
    doc = doc_mapping.new_doc()
    doc_mapping.dataflow_to_doc(doc_mapping.escaped(_owned(_in_sets(file.spec))), doc, doc_id="file-alone")
    graph = _graph_keys(doc)
    kept: list[str] = []
    with doc.transaction():
        refused = tuple(doc_mapping.apply_dataflow(
            doc, doc_mapping.escaped(_owned(base)), doc_mapping.escaped(_owned(theirs)),
            checked=checked, kept=kept, tied=tied, standing=standing,
        ))
        dropped = tuple(_dangling(doc, _drawn(base, theirs)))
        _take_out(doc, dropped)
        if _graph_keys(doc) != graph:
            _take_out(doc, tuple(_dangling(doc)))
    written = Written(True, refused, dropped, tuple(kept))
    if _tell_the_writer(project_id, actor, written, "the file's", on_refused=on_refused, on_dropped=on_dropped,
                        on_kept=on_kept):
        theirs = _in_sets(_writable(mine))
    out = _spec_to_write(_merged_beside(file.spec, base, theirs),
                         doc_mapping.unescaped(doc_mapping.doc_to_dataflow(doc)), _dataflow_of(file.spec), history)
    storage.write_spec(user_key, project_id, out)
    if not doc_mapping.mappable(doc_mapping.owned(_dataflow_of(out))):
        _let_go_opened_meanwhile(user_key, project_id)
    owner_uses.changed(user_key, project_id, owner_uses.entries(_dataflow_of(file.spec)),
                       owner_uses.entries(_dataflow_of(out)), by_owner=_by_its_owner(user_key, actor),
                       backfilled=backfilled)
    return written


def _let_go_written(entry: _OpenDoc, user_key: str) -> None:
    """Let the open doc *entry* go for a write to the file alone
    (:func:`_without_doc`), under the spec lock that write holds: what its
    tabs changed that the file does not hold yet is written first, as the
    doc's own save writes it (:func:`_flush`), and its typing under way ends
    as a point, as it does when a doc closes (:func:`_close`), so the write's
    merge keeps what they typed, and the history its point. A typing that
    cannot be made a point, as when the history's file cannot be written,
    is logged, and the doc goes all the same, as one that closes does
    (:func:`_written_and_closed`). A doc of another account's dataflow by
    that id is let go writing nothing, as :func:`_held` lets it go."""
    with entry.lock:
        if entry.user_key == str(user_key):
            _flush(entry)
            if not entry.closed:
                try:
                    history.close_typing(entry)
                except Exception:  # noqa: BLE001 - the file holds what was typed; the doc goes all the same
                    logger.exception("dataflow %s: its typing could not be made a point as a write to the file "
                                     "alone let its doc go", entry.project_id)
        _discard(entry)


def _let_go_opened_meanwhile(user_key: str, project_id: str) -> None:
    """Once a write to the file alone (:func:`_without_doc`) has put in the
    file a field no doc can hold, let go, writing nothing, a doc opened
    during the write, as a tab's start opens one: a doc's open takes no spec
    lock, so that doc holds the dataflow from before the write, and its next
    write would put back what it holds over the write's. Its pointer goes
    first, under its lock, which every write of the pointer holds, so no
    open finds its log: an open from now on builds the doc from the file,
    and is refused (``unmappable``)."""
    late = _open_entry(project_id, user_key)
    if late is None:
        _drop_pointer(user_key, project_id)
        return
    with late.lock:
        _drop_pointer(user_key, project_id)
        _discard(late)


#: The sections beside the doc whose entries a write merges one by one, and
#: what keys each entry: an attachment its id, an agent its coordinate.
_SECTION_KEYS: dict[str, Callable] = {
    "agentAttachments": lambda entry: entry.get("attachmentId") if isinstance(entry, dict) else None,
    "agents": lambda entry: entry if isinstance(entry, str) else None,
}


def _merged_beside(on_file: dict, base: dict, mine: dict) -> dict:
    """What the file holds, with what a writer changed from *base* to *mine*
    outside the doc merged in: each top-level member but the dataflow and the
    history, and each section of the dataflow kept beside the doc
    (``doc_mapping.OUTSIDE_THE_DOC``), the agents' attachments one by one. A
    member the writer changed is the writer's, and one it left alone stays as
    the file has it."""
    out = _writable(on_file)
    for key in dict.fromkeys([*base, *mine]):
        if key in storage.HISTORY_KEYS or key == "dataflow":
            continue
        before, after = _member(base, key), _member(mine, key)
        if doc_mapping.same(before, after):
            continue
        if after is doc_mapping.MISSING:
            out.pop(key, None)
        else:
            out[key] = after
    dataflow = dict(_dataflow_of(out))
    was, now = _dataflow_of(base), _dataflow_of(mine)
    for name in sorted(doc_mapping.OUTSIDE_THE_DOC):
        before, after = _member(was, name), _member(now, name)
        if doc_mapping.same(before, after):
            continue
        if after is doc_mapping.MISSING:
            dataflow.pop(name, None)
        else:
            dataflow[name] = _merged_section(name, before, after, dataflow.get(name, doc_mapping.MISSING))
    if dataflow or "dataflow" in out or "dataflow" in mine:
        out["dataflow"] = dataflow
    return out


def _merged_section(name: str, before, after, theirs):
    """The section *name* beside the doc, a writer having changed it from
    *before* to *after*, and the file holding *theirs*: an entry the writer
    added, changed or removed is the writer's, one it left alone stays as the
    file has it, and one taken out meanwhile stays out. A section whose entries
    have no keys is the writer's whole."""
    key_of = _SECTION_KEYS.get(name)
    if key_of is None or theirs is doc_mapping.MISSING:
        return after
    was = {} if before is doc_mapping.MISSING else _keyed_by(before, key_of)
    now, held = _keyed_by(after, key_of), _keyed_by(theirs, key_of)
    if was is None or now is None or held is None:
        return after
    out = []
    for key, entry in held.items():
        if key in now:
            out.append(entry if key in was and doc_mapping.same(was[key], now[key]) else now[key])
        elif key not in was:
            out.append(entry)  # added meanwhile
    out += [entry for key, entry in now.items() if key not in held and key not in was]
    return out


#: The word of a dataflow's agents, paced: at once, then at most once more
#: every :data:`ATTACHMENTS_TOLD_EVERY_S`, read as it starts each wait.
_attachments_word = roles.PacedWord(ATTACHMENTS_CHANGED_EVENT, lambda: ATTACHMENTS_TOLD_EVERY_S)


def _attachments_of(spec):
    """The agents' attachments *spec* holds beside the doc, as written."""
    return _member(_dataflow_of(spec), "agentAttachments") if isinstance(spec, dict) else doc_mapping.MISSING


def _tell_attachments(project_id: str, before, after) -> None:
    """Tell the tabs of the dataflow's owner and editors that a write changed
    its agents' attachments, from *before* to *after*: an agent attached or
    taken off, or an attachment's record, such as its chat's title. Each tab
    lists its agents again: no change of the doc tells a tab of them. A
    watcher's tab lists none and is told nothing, as is every tab of a write
    that left the attachments as they were. The word goes at once, then at
    most one more every :data:`ATTACHMENTS_TOLD_EVERY_S`: a change made during
    the wait, a burst's last among them, is told when the wait ends
    (``roles.PacedWord``, which paces a chat's word too)."""
    if doc_mapping.same(before, after):
        return
    _attachments_word.tell(project_id)


def _keyed_by(entries, key_of) -> Optional[dict]:
    """*entries* by their keys, in order, or ``None`` when they cannot each be
    keyed once."""
    if not isinstance(entries, list):
        return None
    out: dict = {}
    for entry in entries:
        key = key_of(entry)
        if key is None or key in out:
            return None
        out[key] = entry
    return out


# ---------------------------------------------------------------------------
# The protocol
# ---------------------------------------------------------------------------

def _refused(error: str, **extra) -> dict:
    return {"ok": False, "error": error, **extra}


def _socketio():
    """The SocketIO server of the app at hand, else the backend's."""
    from flask import current_app, has_app_context

    from utk_curio.backend import extensions

    if has_app_context() and current_app.extensions.get("socketio") is not None:
        return current_app.extensions["socketio"]
    return extensions.socketio


def _emit(message: bytes, project_id: str, *, to: str, skip_sid: Optional[str | list[str]] = None) -> list[str]:
    """Send *message* to *to*, a room or a socket, but *skip_sid*, a socket
    or a list of them. A doc message is a binary event, several packets, put
    whole to each client (``extensions.emit_whole``): a socket's own thread
    answers its updates while another relays to it. A send to one socket
    that raises keeps no other from the message; the sockets whose sends
    raised."""
    from utk_curio.backend import extensions

    sio = _socketio()
    if sio is None:
        return []
    return extensions.emit_whole(sio, EVENT, {"projectId": project_id, "message": message},
                                 namespace=COLLAB_NAMESPACE, to=to, skip_sid=skip_sid)


def _framed(data: bytes) -> bytes:
    """What a y-protocols frame carries after its type bytes: a length, then
    that many bytes."""
    payload = Decoder(data).read_message() if data else None
    if payload is None:
        raise ValueError("a frame with nothing in it")
    return payload


def _clocks(doc) -> dict[int, int]:
    """The doc's state vector: each client's next clock."""
    return _state_vector(doc.get_state())


def _state_vector(data: bytes) -> dict[int, int]:
    """The clocks the encoded state vector *data* holds, each client's next."""
    decoder = Decoder(data)
    clocks: dict[int, int] = {}
    for _ in range(decoder.read_var_uint()):
        client = decoder.read_var_uint()
        clocks[client] = decoder.read_var_uint()
    return clocks


def _at_the_door(entry: _OpenDoc, data: bytes, held: dict[int, int]) -> tuple[Optional[update_reads.Read],
                                                                              Optional[str]]:
    """A tab's update *data* at the open doc's door, before it applies: read
    as yrs reads it (``update_reads.read``), and why it is refused, or
    ``None``. Nothing another socket sent may wait inside the doc for an
    update yet to come, so the doc takes an update only when it lands whole
    now, the doc holding each client's clocks before *held*: none of its
    structs starts past its client's clocks, needs an origin, a right origin
    or a type the doc does not hold, nor is the server's own, and it deletes
    nothing the doc does not hold (``update_reads.waits``). Nor may yrs take
    it otherwise than as it is written, by what the door keeps of the doc's
    structs (:attr:`_OpenDoc.shape`): a struct may not name as the type it is
    in an item that holds a string, values or bytes, a deletion may not
    start or end on the second half of a surrogate pair, and no struct may
    lie deeper in shared types than the layout ever nests. One that does not
    read as yrs reads it, a value nested too deep among them, is refused
    too. Every tab's update comes here before anything applies it, a hosted
    guest's first change among them (:func:`_update`), and then, let in, to
    whose clocks it moves (:func:`_not_its_holders`)."""
    its = update_reads.read(data)
    if its is None:
        return None, "it does not read as yrs reads it"
    own = entry.doc.client_id
    if any(struct.client == own for struct in its.structs):
        return its, "it holds structs of the server's own client"
    return its, update_reads.waits(its, held, entry.shape)


def _moved(its: update_reads.Read, held: dict[int, int]) -> list[int]:
    """The clients whose clocks the update *its* moves, in a doc holding each
    client's clocks before *held*: those it holds a struct of past them,
    collected and deleted content among them."""
    return list(dict.fromkeys(struct.client for struct in its.structs
                              if struct.held and struct.end > held.get(struct.client, 0)))


def _not_its_holders(entry: _OpenDoc, its: update_reads.Read, held: dict[int, int], sender: _Sender) -> Optional[str]:
    """Why the update *its*, which the door let in (:func:`_at_the_door`),
    is refused all the same, or ``None``: it moves the clock of a client the
    *sender* does not hold (``client_ids.py``). yrs takes a struct at a clock it
    holds as one it has, so another's struct at a client's next clock would
    take that clock from the tab that writes under it, which then lost its
    next keys. A client no one named yet is the sender's, but an update names
    at most one new client: a tab writes under one. The owner's tab is the
    one exception: its sync answer may carry structs of another person's
    client or of a past server's, a change the server relayed and then lost,
    which no byte tells from a forgery, though never of a client no one
    holds, nor of the one its own socket names (:attr:`_OpenDoc.named_ids`)."""
    fresh = []
    for client in _moved(its, held):
        holder = entry.clients.holder(client)
        if holder is None:
            fresh.append(client)
        elif holder == sender.person:
            continue
        elif holder == client_ids.NO_ONE:
            return f"it moves the clock of client {client}, which no one holds"
        elif sender.answer and sender.owner and client not in entry.named_ids.get(sender.sid, ()):
            continue
        elif holder == client_ids.SERVER:
            return f"it moves the clock of client {client}, the server's"
        elif sender.answer:
            return f"its sync answer carries client {client}, another member's"
        else:
            return f"it moves the clock of client {client}, another member's"
    if len(fresh) > 1:
        return f"it names {len(fresh)} new clients, {fresh[0]} first: a tab writes under one"
    return None


def _bind_what_lands(entry: _OpenDoc, its: update_reads.Read, held: dict[int, int], sender: _Sender) -> None:
    """Bind each client the update *its*, which the door let in, names first
    to its *sender*, before it applies: every client that lands is held. Its
    clients' clocks moved, the doc holds structs under them; one that is no
    sync answer names them as its socket's own. Raises ``OSError`` when a
    binding cannot be kept, before anything applies."""
    moved = _moved(its, held)
    for client in moved:
        if entry.clients.holder(client) is None:
            entry.clients.bind(client, sender.person, sender.sid)
    for client in moved:
        entry.clients.wrote(client)
    if not sender.answer:
        entry.named_ids.setdefault(sender.sid, set()).update(moved)


@contextmanager
def _taken_at_the_door(entry: _OpenDoc) -> Iterator[None]:
    """While a socket's updates apply: what each the door let in brings, its
    shape took already, so of the change they make only its delete set is
    read, as the transaction ends (:meth:`_OpenDoc.on_update`). Until then
    yrs keeps a type the batch deletes, and takes in what a later update of
    the batch puts in it; and it deletes more than their deletions name as
    it takes them in (a value set at a key another tab's value took)."""
    entry.taken_at_the_door = True
    try:
        yield
    finally:
        entry.taken_at_the_door = False


def _its_own(before: dict[int, int], now: dict[int, int], carried: dict[int, list[tuple[int, int]]]) -> bool:
    """Whether a transaction that moved the doc's clocks from *before* to
    *now* took in only what its input carried, *carried* each client's clocks
    its input holds structs at (``update_reads.carried_by``): its input holds
    every clock it moved. One that moved a clock its input does not hold, of
    a client it does not carry or past what it carries, took in structs that
    another input left waiting for it, and is no one's
    (:data:`TAKEN_IN_ORIGIN`). The door lets nothing wait
    (:func:`_at_the_door`): this is the second line behind it."""
    return all(update_reads.covers(carried, client, before.get(client, 0), clock)
               for client, clock in now.items() if before.get(client) != clock)


def _the_servers_own(entry: _OpenDoc, before: dict[int, int]) -> bool:
    """Whether a transaction of the server's own on the open doc *entry* (a
    writer's, a spec written outside the doc, a dataflow made anew), which
    found the doc at the clocks *before*, took in only what it made: the
    doc's own client's structs (:func:`_its_own`). pycrdt lands what waits in
    an apply alone, so it does; one that took in more is no one's all the
    same."""
    now = _clocks(entry.doc)
    client = entry.doc.client_id
    return _its_own(before, now, {client: [(before.get(client, 0), now.get(client, 0))]})


def _noted(entry: _OpenDoc, origin, own: bool, *, backfilled: Iterable[str] = ()) -> None:
    """What the owner's record makes of the open doc's last transaction, of
    *origin* (``owner_uses.noted``), *own* whether it took in only what its
    input carried (:func:`_its_own`): what it names anew goes on the record
    once the log holds it (:func:`_logged`). One that took in more is no
    one's, whatever its origin: nothing it names goes on the record, and what
    it takes out of the dataflow, made with the owner's origin, leaves the
    record as her own change takes it off (``owner_uses.noted_taking_out``)."""
    by_owner = _by_its_owner(entry.user_key, origin)
    if own or not by_owner:
        owner_uses.noted(entry, by_owner=by_owner, backfilled=backfilled, later=entry.uses_later,
                         taken_off=entry.uses_taken_off)
    else:
        owner_uses.noted_taking_out(entry, taken_off=entry.uses_taken_off)


def _commit(entry: _OpenDoc, *, skip_sid: Optional[str], origin=None,
            point: Optional[dict] = None) -> None:
    """Log and relay what the doc's last transaction changed, *skip_sid* the
    socket whose update it applied, if any, and *origin* its origin: the tab
    (``history.Tab``), a writer's :class:`Actor`, :data:`SPEC_ORIGIN`. While the
    history records, the change is a point of it, or *point*, as the writer
    names it (``history.py``). Raises :class:`NotLogged` when the log cannot
    take it: the doc took it back out (:func:`_logged`)."""
    updates, entry.updates = entry.updates, []
    touched = history.take_touched(entry)
    _logged_and_relayed(entry, [(skip_sid, updates)], [(origin, touched)], point=point)


def _logged_and_relayed(entry: _OpenDoc, changes: list[tuple[Optional[str], list[bytes]]],
                        taken: Optional[list[tuple]] = None, *, point: Optional[dict] = None) -> None:
    """Add what the doc's transactions changed to its log, in one write
    (:func:`_logged`), and then relay it to the doc's tabs and make each
    change a point of the history (:func:`_relayed`): the one way a change
    to the doc is kept, a writer's (:func:`_commit`) and a batch of tabs'
    updates (:func:`_apply_updates`) alike. *changes* are each transaction's
    updates as the doc observed them, in order, each with the socket whose
    update the transaction applied, or ``None``. *taken*, each change's
    origin and what it touched in the same order. Raises :class:`NotLogged`
    when the log cannot take them: the doc took them back out, and no tab got
    any of them. Once the log holds them they are kept, whatever fails
    after."""
    span = _logged(entry, changes)
    if span is None:
        return
    try:
        _relayed(entry, changes, taken, span, point=point)
    except Exception:  # noqa: BLE001 - the log holds the change: it is kept
        logger.exception("dataflow %s: a change its log holds is kept, but what follows its logging failed",
                         entry.project_id)


def _logged(entry: _OpenDoc, changes: list[tuple[Optional[str], list[bytes]]]) -> Optional[tuple[int, int]]:
    """Add the updates of *changes* (:func:`_logged_and_relayed`) to the doc's
    log, in one write, each a record of its own: the log, the dataflow's one
    history, never merges two tabs' changes. Then what the owner's changes
    named anew goes on her record (``owner_uses.put_in``). Where in the
    segment the write starts and ends; ``None`` when they changed nothing.

    A change is kept once its log holds it, and held nowhere else before: a
    write that fails, as on a full disk, leaves no part of it in the log
    (:func:`_append`), and the doc takes back out every change its log does
    not hold (:func:`_put_back`). No tab was sent any of them, so no tab, and
    no write of the spec, which is written from the doc, holds them, nor does
    the owner's record take what they named; this raises
    :class:`NotLogged`."""
    updates = [update for _sid, observed in changes for update in observed]
    span = None
    if updates:
        try:
            # A struct's client id is bound on the disk before the log holds it.
            entry.clients.sync()
            span = _append(entry, updates)
        except BaseException as exc:
            _put_back(entry)
            if not isinstance(exc, Exception):
                raise
            logger.error("dataflow %s: a change could not be added to its update log; the doc took it back "
                         "out", entry.project_id, exc_info=True)
            # The failure's own number, an OSError's: one with none, as any
            # other failure, is no full disk and no input or output error.
            number = exc.errno if isinstance(exc, OSError) else None
            words = f"dataflow {entry.project_id}: a change could not be added to its update log"
            raise (NotLogged(number, words) if number else NotLogged(words)) from exc
        entry.logged = _clocks(entry.doc)
        entry.logged_end = span[1]
    later, entry.uses_later = entry.uses_later, []
    entry.uses_taken_off = []
    if later:
        owner_uses.put_in(entry.user_key, entry.project_id, later, entry.uses)
    return span


def _relayed(entry: _OpenDoc, changes: list[tuple[Optional[str], list[bytes]]], taken: Optional[list[tuple]],
             span: tuple[int, int], *, point: Optional[dict] = None) -> None:
    """Once the doc's log holds *changes* from *span*'s start
    (:func:`_logged`): relay them to the doc's tabs (:func:`_relay`), note the
    spec is behind the doc, tell the dataflow's datasets changed when they
    did (:func:`_tell_datasets`), and make each change a point of the history
    while it records (:func:`_spans`), *point* the writer's own name for it.
    A relay that raises is logged, and the rest follows all the same: the
    log holds the changes, so the spec is due to take them, and the history
    to hold them. What a doc built anew carries in tells its datasets' word
    once the pointer names the new doc (:func:`_built_anew`)."""
    try:
        _relay(entry, changes)
    except Exception:  # noqa: BLE001 - the log holds the changes: what follows still runs
        logger.exception("dataflow %s: a change its log holds could not be relayed to every tab", entry.project_id)
    _changed(entry)
    if not taken or any(change[0] != CARRIED_ORIGIN for change in taken):
        _tell_datasets(entry)
    if taken:
        history.recorded(entry, _spans(changes, taken, span[0]), point=point)


@contextmanager
def _logged_or_taken_out(entry: _OpenDoc) -> Iterator[None]:
    """The block of a change of the server's own to the open doc *entry*, a
    writer's, a spec written outside it or a dataflow made anew, from its
    transaction to its log write (:func:`_commit`): one that fails before its
    log holds the change takes it back out of the doc (:func:`_put_back`), as
    a log write that fails does, so the doc never holds a change its log does
    not, not even while its caller drops a doc the layout has no place for
    (``DocMappingError``), after the lock is let go."""
    try:
        yield
    except NotLogged:
        raise
    except doc_mapping.DocMappingError:
        _put_back(entry)  # the caller says why, and drops the doc
        raise
    except BaseException:
        logger.exception("dataflow %s: a change failed before its log held it; the doc takes it back out",
                         entry.project_id)
        _put_back(entry)
        raise


def _put_back(entry: _OpenDoc) -> None:
    """Take every change the open doc *entry* holds that its log does not
    out of it, under its lock: the log's segment is cut back to where its
    last write that held ended (:attr:`_OpenDoc.logged_end`), so nothing of
    a write that failed stays in it, even one whose own cut failed
    (:func:`_append`), and the doc becomes its log replayed, under the
    client id the server writes the doc under, so no binding is written
    (:func:`_attach`'s *again*). The doc keeps its id, its tabs, their
    presence and its history's typing under way, whose places are the log's;
    a tab that holds one of the changes taken out was told so
    (:data:`NOT_APPLIED`), and no other got any of them. What the owner's
    changes named anew goes on her record no more, what they took off it
    goes back on where the doc still names it (``owner_uses.put_in``), and
    who drew or removed what holds only for what the doc still holds.

    A doc whose log cannot be cut back or replayed now, or replays other
    than what it took (:attr:`_OpenDoc.logged`), leaves memory instead,
    writing nothing, and opens again from its files at its next use, as
    after a restart, under a client id of its own: its tabs' next message
    finds no sync (``not_synced``), and a new one carries what the server
    lacks. Kept under the client id it had, a doc that replays short would
    write anew at clocks the tabs hold already. What the owner's changes
    took off her record is kept aside before the doc leaves memory, and goes
    back on as it opens again (:func:`_put_taken_off_back`); a backend that
    stops before that loses it, and those items stay off, out of her
    editors' reach. A doc that left memory already is not put back: its
    segment may be another entry's to write now."""
    if entry.closed:
        return
    entry.uses_later = []
    taken_off, entry.uses_taken_off = entry.uses_taken_off, []
    try:
        doc = _rebuild(entry.folder(), entry.doc_id, entry.segment, client_id=entry.doc.client_id,
                       cut_at=entry.logged_end)
        if doc_mapping.doc_id(doc) != entry.doc_id:
            raise ValueError(f"the log holds another doc than {entry.doc_id}")
        if _clocks(doc) != entry.logged:
            raise ValueError("the log replays other than what it took")
        _attach(entry, doc, again=True)
    except Exception:  # noqa: BLE001 - the doc leaves memory, and opens again from its files
        logger.error("dataflow %s: its doc could not be put back to what its log holds; it leaves memory",
                     entry.project_id, exc_info=True)
        if taken_off:
            # Before it leaves memory: an open that comes then finds them.
            with _lock:
                user_key, kept = _taken_off_while_closed.setdefault(entry.project_id, (entry.user_key, []))
                if user_key == entry.user_key:
                    kept.extend(taken_off)
        _discard(entry)
        return
    if taken_off:
        owner_uses.put_in(entry.user_key, entry.project_id, taken_off, entry.uses)
    nodes, edges = _graph_keys(entry.doc)
    for edge_id in [edge_id for edge_id in entry.edge_authors if edge_id not in edges]:
        del entry.edge_authors[edge_id]
    for node_id in [node_id for node_id in entry.removers if node_id in nodes]:
        del entry.removers[node_id]


def _put_taken_off_back(entry: _OpenDoc) -> None:
    """As the doc *entry* opens, its doc attached: what the owner's changes
    took off her record in a doc of the dataflow that left memory before its
    log held them (:func:`_put_back`) goes back on, where the doc names it
    (``owner_uses.put_in``). A backend that stopped meanwhile lost the list:
    those stay off, out of her editors' reach."""
    with _lock:
        held = _taken_off_while_closed.pop(entry.project_id, None)
    if held is not None and held[0] == entry.user_key:
        owner_uses.put_in(entry.user_key, entry.project_id, held[1], entry.uses)


def _spans(changes: list[tuple[Optional[str], list[bytes]]], taken: list[tuple], start: int) -> list:
    """Each change of one write to the log as the history takes it
    (``history.Change``): its origin, what it touched, and where its records
    start and end in the segment, the write starting at *start*. A change that
    brought no update is no point. A rule's change that is a part of the
    change before it (:data:`_PART_OF_THE_CHANGE`) is in that change's span,
    which ends where its records end, and a rule's change of its own when
    the change before brought no update."""
    out = []
    at = start
    #: Whether the change before brought an update, a point a part joins.
    joins = False
    for (_sid, observed), (origin, touched) in zip(changes, taken):
        end = at + sum(len(write_message(update)) for update in observed)
        if observed and origin == _PART_OF_THE_CHANGE and joins:
            out[-1] = out[-1]._replace(end=end)
        elif observed:
            out.append(history.Change(RULES_ORIGIN if origin == _PART_OF_THE_CHANGE else origin, at, end, touched))
        joins = bool(observed)
        at = end
    return out


def _merged(updates: list[bytes]) -> bytes:
    """*updates* as one update (``pycrdt.merge_updates``)."""
    return updates[0] if len(updates) == 1 else merge_updates(*updates)


def _relay(entry: _OpenDoc, changes: list[tuple[Optional[str], list[bytes]]]) -> None:
    """Send the doc's tabs what *changes* brought (:func:`_logged_and_relayed`),
    one update to each tab, merged: every change but the tab's own, so no tab
    is sent its own update back. The tabs that brought none get it all in one
    message to the doc's room; a tab that brought some, the others' alone."""
    everything = [update for _sid, observed in changes for update in observed]
    if not everything:
        return
    senders = list(dict.fromkeys(sid for sid, observed in changes if sid is not None and observed))
    _emit(create_update_message(_merged(everything)), entry.project_id,
          to=_relay_room(entry.project_id, entry.doc_id), skip_sid=senders or None)
    for sid in senders:
        others = [update for other, observed in changes if other != sid for update in observed]
        if others:
            _emit(create_update_message(_merged(others)), entry.project_id, to=sid)


def _relay_awareness(entry: _OpenDoc, *, skip_sid: Optional[str]) -> None:
    changed, entry.awareness_changed = entry.awareness_changed, []
    ids = sorted(set(changed))
    if ids:
        _emit(create_awareness_message(entry.awareness.encode_awareness_update(ids)), entry.project_id,
              to=_relay_room(entry.project_id, entry.doc_id), skip_sid=skip_sid)


def _relay_states(entry: _OpenDoc, own: dict[str, set[int]]) -> None:
    """Send the doc's tabs the awareness states a batch changed, one message
    to each tab, each client's latest state: a tab that set none gets them all
    in one message to the room, and one that set some, all but its own
    clients' (*own*: each such socket and the client ids it set)."""
    changed, entry.awareness_changed = entry.awareness_changed, []
    ids = sorted(set(changed))
    if not ids:
        return
    _emit(create_awareness_message(entry.awareness.encode_awareness_update(ids)), entry.project_id,
          to=_relay_room(entry.project_id, entry.doc_id), skip_sid=list(own) or None)
    for sid, mine in own.items():
        others = [client for client in ids if client not in mine]
        if others:
            _emit(create_awareness_message(entry.awareness.encode_awareness_update(others)), entry.project_id,
                  to=sid)


def _user(me: dict) -> dict:
    """Who an awareness state is, as the room knows the participant: a tab of
    the guest account with its number (``room_state.GUEST_NUMBER``)."""
    return {
        "participant_id": me.get("participant_id"),
        "user_id": me.get("user_id"),
        "username": me.get("username"),
        "name": me.get("name"),
        "role": me.get("role"),
        **room_state.numbered(me),
    }


def _writer(entry: _OpenDoc, actor: Actor) -> dict:
    """Who a writer is, as the room knows them, for the tabs a merge rule
    tells of its change (:func:`_drop_dangling_connections`): an agent at work
    by its state's ``user`` (``agent_peers.py``), a person by a tab of theirs.
    No one by name otherwise. Under the doc's lock, which reads no database."""
    if actor.kind == AGENT:
        with _lock:
            states = [state for _clock, state in (_agent_states.get(entry.project_id) or {}).values()]
        for state in states:
            user = state.get("user") or {}
            agent = user.get("agent") or {}
            if agent.get("coord") == actor.agent and (agent.get("askedBy") or {}).get("account") == actor.by:
                return user
        return {}
    if actor.kind == PERSON:
        return next((me for me in entry.tabs.values() if str(me.get("user_id")) == actor.by), {})
    return {}


def _named(state: dict, me: dict) -> dict:
    """*state* as the server relays it: named by the server, and a watcher's
    without its edits."""
    if me.get("role") in room_state.EDIT_ROLES:
        kept = {field: value for field, value in state.items() if field != USER_FIELD}
    else:
        kept = {field: value for field, value in state.items() if field in PRESENCE_FIELDS}
    kept[USER_FIELD] = _user(me)
    return kept


def _awareness_entries(data: bytes) -> list[tuple[int, int, str]]:
    """An awareness update's entries: each client id, its clock and its
    state's JSON text."""
    decoder = Decoder(data)
    entries = []
    for _ in range(decoder.read_var_uint()):
        client_id = decoder.read_var_uint()
        clock = decoder.read_var_uint()
        entries.append((client_id, clock, decoder.read_var_string()))
    return entries


def _latest(entries: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """Awareness *entries*, several updates' in the order they came, as each
    client's last: its state of the highest clock, the later on a tie."""
    latest: dict[int, tuple[int, int, str]] = {}
    for client_id, clock, text in entries:
        held = latest.get(client_id)
        if held is None or clock >= held[1]:
            latest[client_id] = (client_id, clock, text)
    return list(latest.values())


def _accepted_awareness(entry: _OpenDoc, sid: str, me: dict,
                        entries: list[tuple[int, int, str]]) -> tuple[bytes, set[int]]:
    """The states among awareness *entries* a socket may set, as the server
    relays them, and their client ids. An agent's client id is never a
    socket's (:func:`set_agent_state`), not even to clear it; a client id
    another person, the server or no one holds (``client_ids.py``) is never
    this one's, even once their socket left; and one another socket of the
    same person set is this one's only as :func:`_may_take` says. A state
    under a client id no one named yet binds it to the socket's person, while
    she holds fewer than ``client_ids.UNWRITTEN_CAP`` ids with no struct."""
    agents = _agent_clients(entry.project_id)
    person = _person_of(sid, me)
    accepted = []
    for client_id, clock, text in entries:
        if client_id in agents:
            continue
        holder = entry.clients.holder(client_id)
        if holder is not None and holder != person:
            continue
        owner = entry.awareness_owners.get(client_id)
        if owner is not None and owner != sid and not _may_take(entry, owner, sid, me):
            continue
        try:
            state = json.loads(text) if text else None
        except ValueError:
            continue
        if state is None:
            entry.awareness_owners.pop(client_id, None)
            accepted.append((client_id, clock, None))
        elif isinstance(state, dict):
            if holder is None:
                try:
                    if not entry.clients.room_for(person, entry.tabs):
                        continue
                    entry.clients.bind(client_id, person, sid)
                except OSError:
                    logger.error("dataflow %s: the client id of a presence from %s could not be kept",
                                 entry.project_id, sid, exc_info=True)
                    continue
            else:
                entry.clients.named(client_id, sid)
            entry.named_ids.setdefault(sid, set()).add(client_id)
            entry.awareness_owners[client_id] = sid
            accepted.append((client_id, clock, _named(state, me)))
    return _encoded_states(accepted), {client_id for client_id, _clock, _state in accepted}


def _may_take(entry: _OpenDoc, owner: str, sid: str, me: dict) -> bool:
    """Whether the socket *sid*, the participant *me*, may set a client id the
    socket *owner* set: once *owner* is no tab of the doc (a tab whose socket
    reconnected sets its own client id again), and while it is one, when both
    are one person's tabs. A person is an account, but on a guest account,
    which every guest signs in to, a sign-in (``room_state``'s identity)."""
    other = entry.tabs.get(owner)
    if other is None:
        return True
    if other.get("user_id") != me.get("user_id"):
        return False
    mine = room_state.get_identity(sid) or {}
    if not mine.get("is_guest"):
        return True
    theirs = room_state.get_identity(owner) or {}
    sign_in = mine.get("token_session_id")
    return sign_in is not None and sign_in == theirs.get("token_session_id")


def _encoded_states(rows) -> bytes:
    """Awareness states as an update: each client id, its clock and its state,
    ``None`` for a state taken out."""
    encoder = Encoder()
    encoder.write_var_uint(len(rows))
    for client_id, clock, state in rows:
        encoder.write_var_uint(client_id)
        encoder.write_var_uint(clock)
        # ASCII JSON: pycrdt's encoder writes a string's length in characters.
        encoder.write_var_string(json.dumps(state, separators=(",", ":")))
    return encoder.to_bytes()


def _copied(project, user_key: str) -> Optional[dict]:
    """For a hosted guest's copy with no spec and no open doc (``visitor_copies.Copy``):
    the dataflow it copies as it is now, without its history, which its doc
    is built from in memory, read in its owner's store
    (``visitor_copies.copied_spec``), where the copy's own is *user_key*'s.
    Read before any doc's lock is held. ``None`` for any other dataflow."""
    from utk_curio.backend.app.projects import visitor_copies

    source = getattr(project, "copies", None)
    if not source or _has_spec(user_key, project.id) or _open_entry(project.id, user_key) is not None:
        return None
    spec = visitor_copies.copied_spec(source)
    return _writable(spec) if spec is not None else None


def _start(sid: str, me: dict, project_id: str, message: bytes, held_id) -> dict:
    """A tab's sync step 1. Refused, naming the dataflow's owner and this
    process, in a process that does not own the dataflow (``owner_guard.py``):
    a hosted guest's copy, made or not yet, belongs where its own id names."""
    from utk_curio.backend.app.projects.services import _owner_user_dir_key

    project = _project(project_id)
    if project is None:
        return _refused("unknown_project")
    user_key = _owner_user_dir_key(project)
    try:
        owner_guard.refuse(project_id, what="a tab's sync")
    except owner_guard.NotTheOwner as exc:
        return _refused("not_the_owner", message=exc.description)
    try:
        with _held(project_id, user_key, unmade=_copied(project, user_key)) as entry:
            if held_id is not None and held_id != entry.doc_id:
                return _refused("reload", docId=entry.doc_id)
            _framed(message[2:])  # the tab's state, which step 2 answers
            _catch_up(entry, _spec_file(entry))
            replies = [handle_sync_message(message[1:], entry.doc)]
            if me.get("role") in room_state.EDIT_ROLES:
                replies.append(create_sync_message(entry.doc))
            states = sorted(entry.awareness.states)
            if states:
                replies.append(create_awareness_message(entry.awareness.encode_awareness_update(states)))
            entry.tabs[sid] = me
            with _lock:
                entry.idle_since = None
                _sid_docs.setdefault(sid, {})[project_id] = entry.doc_id
            join_room(_relay_room(project_id, entry.doc_id), sid=sid, namespace=COLLAB_NAMESPACE)
            for reply in replies:
                if reply and _emit(reply, project_id, to=sid):
                    # Told it synced, the tab would edit a doc it never got:
                    # it is no tab of the doc, and starts again.
                    _not_synced(entry, sid)
                    logger.warning("dataflow %s: a sync's answer could not be sent to its tab, which is asked to "
                                   "start again", project_id)
                    return _refused("unavailable")
            return {"ok": True, "docId": entry.doc_id, "role": me.get("role")}
    except _NoDataflow:
        return _refused("no_dataflow")
    except doc_mapping.DocMappingError as exc:
        return _refused("unmappable", message=str(exc))
    except OSError:
        logger.error("the doc of dataflow %s could not be opened", project_id, exc_info=True)
        return _refused("unavailable")


def _not_synced(entry: _OpenDoc, sid: str) -> None:
    """The socket *sid*, whose sync of the open doc *entry* was refused once
    it was registered (:func:`_start`), is no tab of the doc: it leaves the
    doc's tabs, its own list of syncs and the relay room, and a doc no tab
    holds idles, as when a tab leaves (:func:`leave`). Under the doc's
    lock."""
    entry.tabs.pop(sid, None)
    with _lock:
        synced = _sid_docs.get(sid)
        if synced is not None:
            synced.pop(entry.project_id, None)
            if not synced:
                del _sid_docs[sid]
        if not entry.tabs:
            entry.idle_since = _clock()
    leave_room(_relay_room(entry.project_id, entry.doc_id), sid=sid, namespace=COLLAB_NAMESPACE)
    if not entry.tabs:
        _ensure_flusher()


def _synced(project_id: str, sid: str) -> Optional[_OpenDoc]:
    entry = _open_entry(project_id)
    return entry if entry is not None and sid in entry.tabs else None


def _update(sid: str, me: dict, project_id: str, message: bytes) -> dict:
    """A tab's sync step 2 or update.

    Applied at once, on the socket's own thread, when nothing waits for the
    doc, and answered as it always was: ``{ok, kept}``. Otherwise it waits
    for the doc's thread (:func:`_take`) and is answered at once
    ``{ok, queued}``, so the socket goes on reading; its answer comes once its
    batch is applied, in a :data:`KEPT_EVENT` message (:func:`_send_kept`)."""
    if me.get("role") not in room_state.EDIT_ROLES:
        return _refused("read_only", message=READ_ONLY_REFUSAL)
    entry = _synced(project_id, sid)
    if entry is None:
        return _refused("not_synced")
    data = _framed(message[2:])
    answer = message[1] == YSyncMessageType.SYNC_STEP2
    if entry.unmade is not None:
        # A hosted guest's copy not made yet: a tab that only looks sends
        # updates that bring nothing, and makes nothing; its first change
        # makes the copy, which it is then applied to. It comes to the door
        # before anything applies it, even to a doc of its own.
        with entry.lock:
            held = _clocks(entry.doc)
            its, why = _at_the_door(entry, data, held)
            if why is None:
                why = _not_its_holders(entry, its, held, _sender(sid, me, answer))
        if why is not None:
            logger.warning("dataflow %s: an update from %s was refused: %s", project_id, sid, why)
            return _refused("invalid_message")
        changes = _brings_a_change(entry, data)
        if changes is None:
            return _refused("invalid_message")
        if not changes:
            return {"ok": True, "kept": {}}
        if not _made_for_its_tabs(entry):
            return _refused("unavailable")
    answers = _take(entry, _Queued(sid, me, _UPDATE, data, answer=answer))
    if answers is None:
        return {"ok": True, "queued": True}
    answer = answers.get(sid) or _answer()
    if answer["refused"]:
        return _refused(next(iter(answer["refused"])))
    return {"ok": True, "kept": answer["kept"]}


#: An update that brings nothing: no item and no deletion, as a tab answers
#: the server's step 1 with when it holds nothing the server lacks.
_EMPTY_UPDATE = b"\x00\x00"


def _brings_a_change(entry: _OpenDoc, data: bytes) -> Optional[bool]:
    """Whether the update *data* changes the open doc *entry*, a hosted
    guest's copy not made yet: read on a doc of its own built from it, so
    *entry*'s doc changes only once the copy is made. A tab's answer to the
    server's step 1 carries every deletion its doc holds, which the server's
    holds already: it brings no change. ``None`` for an update that does not
    apply."""
    if data == _EMPTY_UPDATE:
        return False
    scratch = doc_mapping.new_doc()
    with entry.lock:
        scratch.apply_update(entry.doc.get_update())
    try:
        clocks, before = _clocks(scratch), doc_mapping.doc_to_dataflow(scratch)
        scratch.apply_update(data)
        return _clocks(scratch) != clocks or not doc_mapping.same(before, doc_mapping.doc_to_dataflow(scratch))
    except (ValueError, RuntimeError, IndexError, AssertionError, doc_mapping.DocMappingError):
        logger.info("an update for dataflow %s does not apply", entry.project_id, exc_info=True)
        return None


def _made_for_its_tabs(entry: _OpenDoc) -> bool:
    """Make the hosted guest's copy whose doc *entry* holds, not made yet, on
    the first change a tab of it sends (``visitor_copies.make``): the copy's
    files are written, and :func:`create` makes this doc the copy's, so its
    tabs sync on. Whether it is made. Under no lock: the copy's spec lock
    comes first."""
    from utk_curio.backend.app.projects import visitor_copies

    try:
        visitor_copies.make(entry.project_id)
    except Exception:  # noqa: BLE001 - the tab is told, and its change is not kept
        logger.exception("dataflow %s: a hosted guest's copy could not be made", entry.project_id)
    return entry.unmade is None and not entry.closed


def _take(entry: _OpenDoc, item: _Queued) -> Optional[dict[str, dict]]:
    """Take a tab's message for its doc.

    When no thread holds the doc's turn, nothing waits either: the message is
    applied at once, on its socket's own thread, and this is what that batch
    of one answers (:func:`_apply_batch`). Otherwise it waits for the doc's
    thread, in the order it came, and this is ``None``. A socket's events come
    one at a time (``extensions.init_socketio``), so a socket never kept
    waiting goes on reading, its Engine.IO pings included, and its next
    messages queue behind this one."""
    with entry.queue:
        if entry.applying:
            entry.queued.append(item)
            return None
        entry.applying = True
    try:
        with entry.lock:
            return _apply_batch(entry, [item])
    finally:
        _hand_on(entry)


def _hand_on(entry: _OpenDoc) -> None:
    """End a turn at the doc taken by :func:`_take`: the messages queued
    meanwhile go to the doc's thread, which then holds the turn."""
    with entry.queue:
        if entry.queued:
            entry.drainer = threading.Thread(target=_drain, args=(entry,), name="dataflow-doc-batches",
                                             daemon=True)
            entry.drainer.start()
            return
        entry.applying = False
        entry.queue.notify_all()


def _drain(entry: _OpenDoc) -> None:
    """The doc's thread: it applies batch after batch of the messages queued
    for the doc, every message waiting then in each, answers each socket
    whose updates a batch held with one :data:`KEPT_EVENT` message, and ends
    once none is left."""
    while True:
        with entry.queue:
            batch, entry.queued = entry.queued, []
            if not batch:
                entry.applying = False
                entry.drainer = None
                entry.queue.notify_all()
                return
        try:
            with entry.lock:
                answers = _apply_batch(entry, batch)
        except BaseException:  # noqa: BLE001 - the doc's turn must outlive a batch that failed
            logger.exception("dataflow %s: a batch of its tabs' messages could not be applied", entry.project_id)
            answers = _unkept(entry, batch)
        _send_kept(entry, answers)


def _answer() -> dict:
    """What a batch answers a socket: how many of its updates it held, the
    clock the doc now holds for each client they changed, and how many were
    refused, by why."""
    return {"answered": 0, "kept": {}, "refused": {}}


def _refuse(answers: dict[str, dict], sid: str, error: str, count: int = 1) -> None:
    refused = answers.setdefault(sid, _answer())["refused"]
    refused[error] = refused.get(error, 0) + count


def _unkept(entry: _OpenDoc, batch: list[_Queued]) -> dict[str, dict]:
    """What a batch that failed past what its own answers say answers
    (:func:`_drain`): the doc takes back out every change its log does not
    hold (:func:`_put_back`), so each of the batch's updates is one the doc
    holds only if its log does, and is refused :data:`NOT_APPLIED`: a new
    sync carries it again, or finds the log holding it already."""
    answers: dict[str, dict] = {}
    if any(item.kind == _UPDATE for item in batch):
        with entry.lock:
            if not entry.closed and entry.loaded:
                _put_back(entry)
    for item in batch:
        if item.kind == _UPDATE:
            answers.setdefault(item.sid, _answer())["answered"] += 1
            _refuse(answers, item.sid, NOT_APPLIED)
    return answers


def _send_kept(entry: _OpenDoc, answers: dict[str, dict]) -> None:
    """Answer each socket whose queued updates a batch held: one
    :data:`KEPT_EVENT` message, ``{projectId, answered, kept}``, and
    ``refused``, by why, when some were. A socket's answers come in the order
    it sent its updates, but this one may come before the ``queued`` answer of
    the last update it answers."""
    sio = _socketio()
    if sio is None:
        return
    for sid, answer in answers.items():
        if not answer["answered"]:
            continue
        message = {"projectId": entry.project_id, "answered": answer["answered"], "kept": answer["kept"]}
        if answer["refused"]:
            message["refused"] = answer["refused"]
        sio.emit(KEPT_EVENT, message, to=sid, namespace=COLLAB_NAMESPACE)


def _apply_batch(entry: _OpenDoc, batch: list[_Queued]) -> dict[str, dict]:
    """Apply a batch of tabs' messages (:func:`_take`), under the doc's lock;
    what it answers each socket (:func:`_answer`).

    * Each socket's updates are one transaction, the socket its origin, in the
      order it sent them, so they reach the log as one record: the history's
      point of one author. An answer's ``kept`` is what that transaction moved,
      and the merge rules run on what it changed and on the connections its
      updates drew, read between them (:func:`_drop_dangling_connections`). The batch then makes one write to
      the log and one message to each tab, every change but the tab's own
      merged into one update, the rules' changes sent to every tab
      (:func:`_logged_and_relayed`); and then the tabs a rule names are told.
    * Of each client's awareness, the batch keeps its latest state and sends
      each tab one message with the states the batch changed but its own
      clients' (:func:`_relay_states`).
    * A message of a socket no longer among the doc's tabs is refused
      ``not_synced``."""
    answers: dict[str, dict] = {}
    updates: dict[str, list[_Queued]] = {}
    states: dict[str, list[_Queued]] = {}
    for item in batch:
        if entry.closed or item.sid not in entry.tabs:
            if item.kind == _UPDATE:
                answers.setdefault(item.sid, _answer())["answered"] += 1
            _refuse(answers, item.sid, "not_synced")
        else:
            (updates if item.kind == _UPDATE else states).setdefault(item.sid, []).append(item)
    if updates:
        _apply_updates(entry, updates, answers)
    if states:
        try:
            _apply_states(entry, states)
        except Exception:
            if not updates:
                raise
            # The batch's updates are answered already, as their log holds them or not.
            logger.exception("dataflow %s: the presence a batch of its tabs' messages held could not be applied",
                             entry.project_id)
    return answers


def _apply_updates(entry: _OpenDoc, updates: dict[str, list[_Queued]], answers: dict[str, dict]) -> None:
    """A batch's updates (:func:`_apply_batch`): applied (:func:`_applied`),
    added to the doc's log in one write and then relayed to the doc's tabs,
    each change a point of the history (:func:`_logged_and_relayed`), and
    the tabs a rule names told.

    A batch is kept once its log holds it, or not at all. One whose log write
    fails, as on a full disk, or that fails before it, keeps none of its
    changes: the doc takes them back out (:func:`_put_back`), no tab is sent
    any of them, the owner's record takes none of what they named, and each
    update of the batch the door let in is refused :data:`NOT_APPLIED`, which
    a new sync carries again. Once the log holds the batch, its answers
    stand, whatever fails after."""
    for sid, items in updates.items():
        answers.setdefault(sid, _answer())["answered"] += len(items)
    try:
        changes, taken, notices = _applied(entry, updates, answers)
        _logged_and_relayed(entry, changes, taken)
    except Exception as exc:  # noqa: BLE001 - the batch is taken back out, and each tab told
        _taken_back_out(entry, updates, answers, exc)
        return
    except BaseException as exc:
        _taken_back_out(entry, updates, answers, exc)
        raise
    try:
        _tell(notices)
    except Exception:  # noqa: BLE001 - the log holds the batch: its answers stand
        logger.exception("dataflow %s: a batch its log holds could not tell the tabs its rules name",
                         entry.project_id)


def _taken_back_out(entry: _OpenDoc, updates: dict[str, list[_Queued]], answers: dict[str, dict],
                    error: BaseException) -> None:
    """A batch of tabs' updates that failed with *error* before its log held
    it (:func:`_apply_updates`): the doc takes it back out, unless its failed
    log write did so already (:class:`NotLogged`), and each update of it the
    door let in is refused :data:`NOT_APPLIED`."""
    if not isinstance(error, NotLogged):
        logger.error("dataflow %s: a batch of its tabs' updates failed before its log held it; the doc takes it "
                     "back out", entry.project_id, exc_info=error)
        _put_back(entry)
    for sid in updates:
        answer = answers[sid]
        unanswered = answer["answered"] - sum(answer["refused"].values())
        if unanswered > 0:
            _refuse(answers, sid, NOT_APPLIED, unanswered)
        answer["kept"] = {}


def _applied(entry: _OpenDoc, updates: dict[str, list[_Queued]],
             answers: dict[str, dict]) -> tuple[list[tuple[Optional[str], list[bytes]]], list[tuple],
                                                list[tuple[str, dict]]]:
    """Apply a batch's updates (:func:`_apply_updates`), each socket's as one
    transaction, the sockets in the order each first came: each transaction's
    updates as the doc observed them, with the socket whose update it
    applied (:func:`_logged_and_relayed`), each one's origin and what it
    touched, and what the rules tell the tabs they name.

    Each update comes to the door first (:func:`_at_the_door`), each on the
    doc as the socket's earlier ones left it: one that would leave anything
    waiting, or does not read as yrs reads it, is refused ``invalid_message``,
    as one that does not apply, and logged. Behind the door, a socket's
    transaction is its tab's only when it took in nothing but what the
    updates the door let in carried (:func:`_its_own`), what landed of one
    yrs raised on partway among them. One that took in what another input
    left waiting is no one's (:data:`TAKEN_IN_ORIGIN`): the owner's record
    gains nothing from it, its point of the history names no one, and its
    update goes to every tab, the socket's own too, which never sent all of
    it.

    After each socket's transaction the rules follow, each in a transaction
    of its own: what it added to the agents' selections or changed there
    goes back (:func:`_put_back_selections`), a part of its change for the
    history, and a connection to a node that is gone comes out
    (:func:`_drop_dangling_connections`)."""
    _roll(entry)
    clocks = _clocks(entry.doc)
    changes: list[tuple[Optional[str], list[bytes]]] = []
    #: Each change's origin and what it touched, for the history: a point per
    #: origin and transaction.
    taken: list[tuple] = []
    notices: list[tuple[str, dict]] = []
    for sid, items in updates.items():
        answer = answers[sid]
        graph = _graph_keys(entry.doc)
        #: The connections the socket's updates drew, with their ends, read
        #: after an update that leaves the doc more connections than it found:
        #: typing, a socket's most updates, leaves their count alone.
        appeared: dict[str, tuple] = {}
        held = len(graph[1])
        #: Each client's clocks the updates the door let in hold structs at,
        #: and the clocks the doc holds as each of its updates comes to the
        #: door: one lands whole on those its earlier ones left.
        carried: dict[int, list[tuple[int, int]]] = {}
        holds = dict(clocks)
        #: The agents' selections as the socket's transaction finds them.
        selections = _selections_now(entry)
        with _taken_at_the_door(entry), entry.doc.transaction(origin=sid):
            for item in items:
                if item.data == b"\x00\x00":
                    continue
                sender = _sender(sid, item.me, item.answer)
                its, why = _at_the_door(entry, item.data, holds)
                if why is None:
                    why = _not_its_holders(entry, its, holds, sender)
                if why is not None:
                    logger.warning("dataflow %s: an update from %s was refused: %s", entry.project_id, sid, why)
                    _refuse(answers, sid, "invalid_message")
                    continue
                try:
                    _bind_what_lands(entry, its, holds, sender)
                except OSError:
                    logger.error("dataflow %s: the client ids of an update from %s could not be kept; it is "
                                 "refused", entry.project_id, sid, exc_info=True)
                    _refuse(answers, sid, "invalid_message")
                    continue
                # What the door read is what lands: whole, or, should yrs raise
                # partway, in part, which yrs does not take back.
                brought = update_reads.carried_by(its).structs
                for client, spans in brought.items():
                    carried.setdefault(client, []).extend(spans)
                # What it deletes leaves the shape as the transaction ends
                # (on_update): until then yrs keeps a type it deletes, and
                # takes in what the batch's later updates put in it.
                entry.shape.add(its, holds)
                try:
                    entry.doc.apply_update(item.data)
                except (ValueError, RuntimeError, IndexError, AssertionError):
                    logger.info("an update from %s for dataflow %s does not apply", sid, entry.project_id,
                                exc_info=True)
                    _refuse(answers, sid, "invalid_message")
                else:
                    for client, spans in brought.items():
                        holds[client] = max(holds.get(client, 0), spans[-1][1])
                count = len(entry.doc.get("edges", type=Map))
                if count > held:
                    _appeared(entry.doc, graph[1], appeared)
                held = count
        tab = history.Tab(sid, items[-1].me)
        now = _clocks(entry.doc)
        own = _its_own(clocks, now, update_reads.joined(carried))
        if not own:
            logger.warning("dataflow %s: an update from %s landed what another left waiting; the change is no "
                           "one's", entry.project_id, sid)
        _noted(entry, tab, own)
        observed, entry.updates = entry.updates, []
        changes.append((sid if own else None, observed))
        taken.append((tab if own else TAKEN_IN_ORIGIN, history.take_touched(entry)))
        answer["kept"] = {str(client): clock for client, clock in now.items() if clocks.get(client) != clock}
        if entry.selections_touched and _put_back_selections(entry, selections):
            backed, entry.updates = entry.updates, []
            changes.append((None, backed))
            taken.append((_PART_OF_THE_CHANGE, history.take_touched(entry)))
            now = _clocks(entry.doc)
        notices += _drop_dangling_connections(entry, sid, items[-1].me, graph, appeared)
        owner_uses.noted(entry, by_owner=_by_its_owner(entry.user_key, RULES_ORIGIN), later=entry.uses_later,
                         taken_off=entry.uses_taken_off)
        ruled, entry.updates = entry.updates, []
        if ruled:
            changes.append((None, ruled))
            taken.append((RULES_ORIGIN, history.take_touched(entry)))
            now = _clocks(entry.doc)
        clocks = now
    return changes, taken, notices


def _apply_states(entry: _OpenDoc, states: dict[str, list[_Queued]]) -> None:
    """A batch's awareness (:func:`_apply_batch`): each socket's entries as
    each client's latest state, accepted and applied, then one message to
    each tab. A person whose states left a node's editor ends their typing
    point there."""
    own: dict[str, set[int]] = {}
    editing: list[tuple[str, dict, dict]] = []
    for sid, items in states.items():
        accepted, ids = _accepted_awareness(entry, sid, items[-1].me,
                                            _latest([state for item in items for state in item.data]))
        editing.append((sid, items[-1].me, history.editing(entry, sid)))
        entry.awareness.apply_awareness_update(accepted, sid)
        own[sid] = ids | {client for client, owner in entry.awareness_owners.items() if owner == sid}
    _relay_states(entry, own)
    for sid, me, before in editing:
        history.left_editors(entry, sid, me, before)


def _graph_keys(doc) -> tuple[frozenset, frozenset]:
    """The ids of the doc's nodes, those of a list it holds whole among them
    (``doc_mapping.node_ids``), and of its connections."""
    return (doc_mapping.node_ids(doc), frozenset(doc.get("edges", type=Map).keys()))


def _drop_dangling_connections(entry: _OpenDoc, sid: Optional[str], me: dict,
                               before: tuple[frozenset, frozenset],
                               appeared: Optional[dict[str, tuple]] = None, *,
                               held: bool = False) -> list[tuple[str, dict]]:
    """The merge rule for a connection to a node that is gone, after the change
    the socket *sid* (the participant *me*) brought, *before* being the doc's
    node and connection ids until then and *appeared* the connections its
    updates drew, with their ends (:func:`_appeared`).

    A node removed while someone drew a connection to it leaves that
    connection pointing nowhere once both changes merge, whichever came first.
    It is taken out at once, in a transaction of the rule's own, whose update
    :func:`_apply_updates` logs and sends every tab with the rest of its batch,
    and the tab that drew it is told who removed the node
    (:data:`CONNECTION_DROPPED_EVENT`). Only this rule takes it out: a canvas
    stops drawing it but leaves it in the doc (``useDataflowDoc.ts``), so a
    tab that sends it with its later changes as one update still sends it.

    A change of the server's own, a writer's (:func:`_write`) or a spec
    written outside the doc (:func:`_catch_up`), meets the rule in its own
    transaction, which the caller holds (*held*): *sid* is ``None`` and *me*
    who made it, as the room knows them (:func:`_writer`).

    A tab of a page from before then takes the connection out itself. When the
    batch applies that update in one transaction with the one that drew the
    connection, the transaction leaves the doc as it was and the rule nothing
    to take out; the tab is told all the same, unless it removed the node
    itself in that transaction. The notices, each a socket and what it is
    told, for :func:`_tell` once the change is relayed."""
    nodes_before, edges_before = before
    nodes_now, edges_now = _graph_keys(entry.doc)
    taken_back: dict[str, str] = {}
    for edge_id, ends in (appeared or {}).items():
        gone = [end for end in ends if end not in nodes_now and end not in nodes_before]
        if edge_id not in edges_now and gone:
            taken_back[edge_id] = gone[0]
    if nodes_now == nodes_before and edges_now == edges_before and not taken_back:
        return []
    for node_id in nodes_before - nodes_now:
        entry.removers.pop(node_id, None)
        entry.removers[node_id] = _user(me)
    while len(entry.removers) > REMOVERS_KEPT:
        entry.removers.pop(next(iter(entry.removers)))
    added = edges_now - edges_before
    if sid is not None:
        for edge_id in added:
            entry.edge_authors[edge_id] = sid
    dangling = _dangling(entry.doc)
    drawers: dict[str, list[str]] = {}
    for edge_id in dangling:
        drawer = sid if edge_id in added else entry.edge_authors.get(edge_id)
        if drawer is not None and drawer in entry.tabs:
            drawers.setdefault(drawer, []).append(edge_id)
    if taken_back and sid in entry.tabs:
        drawers.setdefault(sid, []).extend(taken_back)
    for edge_id in list(entry.edge_authors):
        if edge_id not in edges_now or edge_id in dangling:
            del entry.edge_authors[edge_id]
    if dangling and held:
        _take_out(entry.doc, dangling)
    elif dangling:
        with entry.doc.transaction(origin=RULES_ORIGIN):
            _take_out(entry.doc, dangling)
    gone_ends = {**taken_back, **dangling}
    for drawer, edge_ids in drawers.items():
        logger.info("dataflow %s: %d connection(s) drawn to a node removed meanwhile were not kept; "
                    "their drawer is told", entry.project_id, len(edge_ids))
    return [(drawer, {"projectId": entry.project_id, "edgeIds": edge_ids,
                      "by": entry.removers.get(gone_ends[edge_ids[0]]) or _user(me)})
            for drawer, edge_ids in drawers.items()]


def _put_back_selections(entry: _OpenDoc, before: dict[str, dict[str, Optional[str]]]) -> bool:
    """The rule for the agents' selections, after a tab's transaction, which
    found them as *before* holds them (:func:`_selections_now`): each
    entry the transaction added to a node's map of them, or changed there,
    goes back as it was, or out when the view held none, in a transaction of
    the rule's own, which :func:`_apply_updates` logs and sends every tab,
    the tab's own too, with the rest of its batch. An entry the transaction
    took out stays out: a person clears an agent's selection, while only the
    server's writers (:func:`write`) add or change one. Whether it put any
    back."""
    back: list[tuple[str, str, Optional[str]]] = []
    for node_id, views in _selections_now(entry).items():
        was = before.get(node_id, {})
        for view, text in views.items():
            if text is None or was.get(view) != text:
                back.append((node_id, view, was.get(view)))
    if not back:
        return False
    with entry.doc.transaction(origin=RULES_ORIGIN):
        doc_mapping.put_selections(entry.doc, back)
    logger.info("dataflow %s: %d agent selection(s) a tab added or changed were put back", entry.project_id,
                len(back))
    return True


def _appeared(doc, before: frozenset, appeared: dict[str, tuple]) -> None:
    """Note in *appeared* each connection *doc* holds that *before*, the ids
    the doc held, did not, with its ends. Read between a socket's updates,
    inside its transaction, it notes a connection one update draws and a later
    one takes out again, which the transaction's end no longer holds
    (:func:`_drop_dangling_connections`)."""
    edges = doc.get("edges", type=Map)
    for edge_id in edges.keys():
        if edge_id in before or edge_id in appeared:
            continue
        edge = doc_mapping.decode(edges[edge_id])
        if isinstance(edge, dict):
            appeared[edge_id] = tuple(end for end in (edge.get("source"), edge.get("target"))
                                      if isinstance(end, str))


def _dangling(doc, edge_ids=None) -> dict[str, str]:
    """The connections of *doc*, of *edge_ids* only when given, that point at
    a node it does not hold, in a list of nodes it holds whole too
    (``doc_mapping.node_ids``): each with its first end that is gone."""
    nodes = doc_mapping.node_ids(doc)
    edges = doc.get("edges", type=Map)
    out: dict[str, str] = {}
    for edge_id in (list(edges.keys()) if edge_ids is None else edge_ids):
        if edge_id not in edges:
            continue
        edge = doc_mapping.decode(edges[edge_id])
        if not isinstance(edge, dict):
            continue
        gone = [end for end in (edge.get("source"), edge.get("target"))
                if isinstance(end, str) and end not in nodes]
        if gone:
            out[edge_id] = gone[0]
    return out


def _take_out(doc, edge_ids) -> None:
    """Take the connections *edge_ids* out of *doc*, and out of its order, in
    the transaction the caller holds."""
    if not edge_ids:
        return
    edges = doc.get("edges", type=Map)
    order = doc.get("edgeOrder", type=Array)
    for edge_id in edge_ids:
        if edge_id in edges:
            del edges[edge_id]
    for index in reversed(range(len(order))):
        if order[index] in edge_ids:
            del order[index]


def _drawn(base: dict, mine: dict) -> list[str]:
    """The connections *mine* holds that *base* does not: the ones a writer
    drew, by id."""
    def ids(spec: dict) -> set[str]:
        return {str(edge.get("id")) for edge in _dataflow_of(spec).get("edges") or []
                if isinstance(edge, dict) and edge.get("id") is not None}

    before = ids(base)
    return sorted(edge_id for edge_id in ids(mine) if edge_id not in before)


def _tell(notices: list[tuple[str, dict]]) -> None:
    """Send each socket the notice a merge rule made for it
    (:func:`_drop_dangling_connections`)."""
    sio = _socketio()
    if sio is not None:
        for drawer, notice in notices:
            sio.emit(CONNECTION_DROPPED_EVENT, notice, to=drawer, namespace=COLLAB_NAMESPACE)


def _awareness(sid: str, me: dict, project_id: str, message: bytes) -> dict:
    """A tab's awareness: applied and relayed at once when nothing waits for
    the doc, else in the doc's next batch, which keeps each client's latest
    state (:func:`_take`). The canvas asks for no answer to it."""
    entry = _synced(project_id, sid)
    if entry is None:
        return _refused("not_synced")
    answers = _take(entry, _Queued(sid, me, _AWARENESS, _awareness_entries(_framed(message[1:]))))
    if answers is None:
        return {"ok": True, "queued": True}
    refused = (answers.get(sid) or _answer())["refused"]
    return _refused(next(iter(refused))) if refused else {"ok": True}


def receive(sid: str, payload) -> dict:
    """One ``yjs`` message from the socket *sid*; the ack."""
    if not room_state.get_identity(sid):
        return _refused("unauthorized")
    if not isinstance(payload, dict):
        return _refused("invalid_payload")
    project_id = payload.get("projectId")
    if not _valid_project_id(project_id):
        return _refused("invalid_project_id")
    message = payload.get("message")
    if isinstance(message, bytearray):
        message = bytes(message)
    if not isinstance(message, bytes) or not message:
        return _refused("invalid_message")
    me = room_state.participant(room_state.room_for(project_id), sid)
    if me is None:
        return _refused("not_joined")
    try:
        if message[0] == YMessageType.SYNC and len(message) > 1:
            if message[1] == YSyncMessageType.SYNC_STEP1:
                return _start(sid, me, project_id, message, payload.get("docId"))
            if message[1] in (YSyncMessageType.SYNC_STEP2, YSyncMessageType.SYNC_UPDATE):
                return _update(sid, me, project_id, message)
        elif message[0] == YMessageType.AWARENESS:
            return _awareness(sid, me, project_id, message)
    except (ValueError, RuntimeError, IndexError, AssertionError):
        logger.info("a yjs message from %s for dataflow %s does not read", sid, project_id, exc_info=True)
    return _refused("invalid_message")


def leave(sid: str) -> None:
    """The socket *sid* disconnected: its tab leaves each doc it synced, and its
    awareness states are cleared for the others."""
    with _lock:
        project_ids = list(_sid_docs.pop(sid, {}))
    for project_id in project_ids:
        entry = _open_entry(project_id)
        if entry is None:
            continue
        with entry.lock:
            if entry.closed:
                continue
            entry.tabs.pop(sid, None)
            entry.named_ids.pop(sid, None)
            ids = [client for client, owner in entry.awareness_owners.items() if owner == sid]
            for client in ids:
                del entry.awareness_owners[client]
            if ids:
                entry.awareness.remove_awareness_states(ids, sid)
                _relay_awareness(entry, skip_sid=sid)
            # The tab is gone whatever its history does: a dataflow whose
            # folder went meanwhile cannot make its typing a point.
            try:
                history.close_typing(entry, sid=sid)
            except Exception:  # noqa: BLE001 - logged; the tab has left
                logger.exception("dataflow %s: the typing of a tab that left could not be made a point",
                                 project_id)
            if not entry.tabs:
                with _lock:
                    entry.idle_since = _clock()
                _ensure_flusher()


def register(sio) -> None:
    """Attach the doc's event to the SocketIO server."""

    @sio.on(EVENT, namespace=COLLAB_NAMESPACE)
    def _yjs(payload=None):
        return receive(request.sid, payload)


# ---------------------------------------------------------------------------
# Agents in the room
# ---------------------------------------------------------------------------

#: The origin an agent's awareness state is applied with.
AGENT_ORIGIN = "agent"

#: The awareness state of each agent at work in a dataflow's room
#: (``agent_peers.py``), by the client id the server writes it under, one no
#: tab holds: its clock and its state. Kept apart from the open doc, so a doc
#: that opens again has them back (:func:`_attach`). Guarded by this module's
#: lock.
_agent_states: dict[str, dict[int, list]] = {}


def has_tabs(project_id: str) -> bool:
    """Whether some tab is synced with the dataflow's open doc: someone to see
    an agent at its pace. Read without the doc's lock: a moment's answer."""
    entry = _open_entry(project_id)
    return entry is not None and bool(entry.tabs)


def set_agent_state(project_id: str, client_id: int, fields: dict, *, joining: bool = False) -> bool:
    """Write *fields* into the awareness state of the agent at work under
    *client_id*: its whole state as it joins (*joining*), then the fields that
    change, and none to renew it. Each write moves the state's clock on, so
    every tab takes it as new; the first is 1, since an awareness takes a
    client it has not seen only above clock 0. The open doc, if any, takes it
    under its lock and relays it to its tabs as a tab's state; a doc that
    opens later puts it back. Whether the agent is at work: one that left is
    not written again."""
    with _lock:
        held = _agent_states.get(project_id) or {}
        if client_id not in held and not joining:
            return False
        clock, state = held.get(client_id, (0, {}))
        _agent_states.setdefault(project_id, {})[client_id] = [clock + 1, {**state, **copy.deepcopy(fields)}]
    entry = _open_entry(project_id)
    if entry is not None:
        with entry.lock:
            if entry.loaded and not entry.closed:
                _apply_agents(entry, [client_id])
                _relay_awareness(entry, skip_sid=None)
    return True


def clear_agent_state(project_id: str, client_id: int) -> None:
    """Take the state of the agent at work under *client_id* out of the
    dataflow's room: it left."""
    with _lock:
        held = _agent_states.get(project_id)
        if not held or held.pop(client_id, None) is None:
            return
        if not held:
            del _agent_states[project_id]
    entry = _open_entry(project_id)
    if entry is None:
        return
    with entry.lock:
        if entry.loaded and not entry.closed and client_id in entry.awareness.states:
            entry.awareness.remove_awareness_states([client_id], AGENT_ORIGIN)
            _relay_awareness(entry, skip_sid=None)


def _agent_clients(project_id: str) -> frozenset:
    """The client ids of the agents at work in the dataflow's room."""
    with _lock:
        return frozenset(_agent_states.get(project_id) or ())


def _put_agents_back(entry: _OpenDoc) -> None:
    """Put the agents at work in the dataflow's room into the awareness of its
    doc, which a doc opening again starts without (:func:`_attach`), each a
    clock on from the one its tabs last took."""
    _apply_agents(entry, list(_agent_clients(entry.project_id)), step=1)


def _apply_agents(entry: _OpenDoc, agents: list, *, step: int = 0) -> None:
    """Apply agents' states, as this module holds them now, to the open doc's
    awareness, under its lock: each at a clock above the one the awareness
    holds for its client id (0 for one it has not seen, which y-protocols and
    pycrdt take only a higher clock of), which no socket then holds. Each
    agent's client id is the server's while the doc is open, so no tab's
    presence takes it once the agent left (``client_ids.py``)."""
    rows = []
    with _lock:
        held = _agent_states.get(entry.project_id) or {}
        for client_id in agents:
            kept = held.get(client_id)
            if kept is None:
                continue
            seen = (entry.awareness.meta.get(client_id) or {}).get("clock", 0)
            kept[0] = max(kept[0] + step, seen + 1)
            rows.append((client_id, kept[0], copy.deepcopy(kept[1])))
    for client_id, _clock_at, _state in rows:
        entry.awareness_owners.pop(client_id, None)
        if entry.clients.holder(client_id) is None:
            entry.clients.bind(client_id, client_ids.SERVER, keep=False)
    if rows:
        entry.awareness.apply_awareness_update(_encoded_states(rows), AGENT_ORIGIN)
