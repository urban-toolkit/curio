"""A dataflow's history, kept by the server as points in its doc's log.

The update log of a dataflow's doc (``dataflow_docs.py``) is its one history:
every change, in daily segments, each starting from the doc's state when the
day's first change came. A **point** is a place in that log, with who made the
change there, when, and what it was. ``history/points.jsonl``, beside the spec
file, holds them, one line a point, in the order they were made. The dataflow as
it stood at a point is the doc rebuilt from the point's segment up to it
(:func:`dataflow_at`), and what changed between two points is what their
dataflows differ in.

**Versions.** Every point is one of the dataflow's versions but a run's and an
imported entry's (:data:`UNLISTED`): a node or a connection added or removed, a
point a transaction whoever made it, with the code a tab's rewrote, as a deleted
input renumbers the code below it; an agent's change; a person's typing in a
node, once they pause :data:`TYPING_PAUSE_S` or leave its editor; a Map Editor
edit; File > Save; a version put back; a node's code put back. A person's Undo
of their last delete, which leaves the dataflow as the delete found it, is the
version before the delete put back (:func:`_put_back_by`). A version's
parent is the version on the canvas when it was made, so after a put-back the
next change branches from the version put back. A transaction that took in
what another input left waiting for it is no one's
(``dataflow_docs.TAKEN_IN_ORIGIN``): its point names no one, and it ends the
typing under way, so no person's typing point holds it. What a doc built anew
takes from the doc it replaces as its new log's first change
(``dataflow_docs.CARRIED_ORIGIN``) is no point: the replaced doc's own hold it,
and it makes no first points: the open makes them, or the next change.

**Entries.** A node's run or edit is a note on a point: a run names the kinds of
data it read and returned and its times, an edit its label. Its code is the
node's code at its point, rebuilt, and an edit's code before it is the node's
code where its point starts. A note holds code itself only where the log cannot
give it: a run whose code the doc no longer held when its note came, an imported
entry whose node was gone. A node's next entry descends from the entry in use:
its newest that holds the node's code, else its newest. A run's note comes once
the run has ended, when the node may have left the code it ran: the run takes
its place where the node's code last left that code (:func:`note_run`).

**First points.** A dataflow with no points gets them when its doc opens
(:func:`first_points`), in a doc of their own, one transaction and one point a
step: the history it carries in the two sections of the earlier history
(``storage.HISTORY_KEYS``), imported once, every version and then every entry in
time order, with their ids, times and parents; or, when it carries none, the
dataflow with no node, then one point a node, then one a connection.

**Clearing.** The owner may clear the history before a version
(:func:`clear_before`): the points before it go, and so does what each log
holds before the first place the remaining ones need in it, every log they
do not need, and the earlier history set aside. A clearing that leaves any
of it on the disk says so.

``dataflow_docs`` hands each change of an open doc to :func:`recorded`, under
the doc's lock. Who may read it
and change it is ``projects/services.py``'s to decide. ``points.jsonl`` is
written under storage's history lock, a leaf.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, NamedTuple, Optional

from pycrdt import Map, write_message

from utk_curio.backend.app.collaboration import client_ids, dataflow_docs, doc_mapping, room_state
from utk_curio.backend.app.common import record_clock
from utk_curio.backend.app.projects import saved_joins, scenario_sets, storage
from utk_curio.backend.config import COLLAB_NAMESPACE

logger = logging.getLogger(__name__)

#: Beside the spec file, in ``history/``: the points, one JSON line each.
POINTS_FILE = "points.jsonl"
#: What the room's owner and editors are told when the history gains a point
#: or loses some: ``{projectId}``.
CHANGED_EVENT = "history_changed"
#: Seconds a person's typing in a node waits for more before it is a point.
TYPING_PAUSE_S = 10.0
#: The awareness field naming the node whose editor a tab has the focus in.
EDITING_FIELD = "editing"

# The kinds of point.
LOAD = "load"
IMPORTED = "imported"
IMPORTED_ENTRY = "importedEntry"
GRAPH = "graph"
AGENT = "agent"
TYPING = "typing"
EDIT = "edit"
SAVED = "saved"
#: The dataflow as it is, at the log's end, kept first by a change that
#: takes typing away when the version on the canvas does not hold it
#: (:func:`as_it_is`): a plan's Undo anyway.
KEPT = "kept"
PUT_BACK = "putBack"
CODE = "code"
RUN = "run"
#: A record that only moves the version on the canvas: where an import left it.
HEAD = "head"
#: The points that are no version of the dataflow.
UNLISTED = frozenset({RUN, IMPORTED_ENTRY, HEAD})
#: What a version put back leaves as the dataflow holds it: its name, its
#: hand-set categories and auto-run, and the packages and datasets installed
#: in it. The rest is the version's: its nodes, connections, goal,
#: description and scenarios.
KEPT_BY_A_PUT_BACK = frozenset({"name", "provenance_id", "timestamp", "categories", "autoRun",
                                "packages", "datasets"})
#: A node's settings a view writes by itself as it draws again: the ids its
#: selection tags hold, and the agents' selections.
_SELECTIONS = frozenset({"selections", doc_mapping.SELECTIONS_FIELD})

#: How many dataflows rebuilt at points are kept in memory.
CACHE_SIZE = 512
#: How many of the places where a node's code left a code are kept in memory,
#: for a run's note that comes late (:func:`note_run`): each node's, where a
#: typing began or a change of another kind came, and each typing's own, one
#: a change.
LEFT_KEPT = 64
TYPING_LEFT_KEPT = 4096

_NOTE_RUN = "run"
_NOTE_EDIT = "edit"
_CONTENT = doc_mapping.CONTENT
_POINT_ID = re.compile(r"^p(\d+)$")


class HistoryError(Exception):
    """A request of the history it cannot do; ``status`` is its HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Refused(HistoryError):
    """A code write refused: the node holds other code than the write began
    from. ``by`` is who changed it last, as a point names a person."""

    def __init__(self, by: Optional[dict]):
        name = (by or {}).get("name") or "Someone"
        super().__init__(f"{name} changed this node after; nothing was undone.", 409)
        self.by = by


class KeptWouldChange(HistoryError):
    """A put-back refused, with nothing written: its write would change
    ``fields``, fields of the dataflow it keeps as they are now, such as a
    scenario that names a node it takes out, which the write would take out
    of the scenario (:func:`put_back`)."""

    def __init__(self, fields: Iterable[str]):
        self.fields = tuple(fields)
        super().__init__(f"Putting this version back would change {', '.join(self.fields)} as the dataflow "
                         "holds it now; nothing was put back.", 409)


# ---------------------------------------------------------------------------
# What a change touched, and its origin
# ---------------------------------------------------------------------------

class Touched:
    """What the doc's transactions since the last commit changed: the nodes
    and connections added and removed, the nodes a connection that changed
    feeds, or fed, and the nodes whose code changed."""

    __slots__ = ("nodes_added", "nodes_removed", "edges_added", "edges_removed", "fed", "contents")

    def __init__(self):
        self.nodes_added: set = set()
        self.nodes_removed: set = set()
        self.edges_added: set = set()
        self.edges_removed: set = set()
        self.fed: set = set()
        self.contents: set = set()

    def node(self, key: str, action: str) -> None:
        if action == "add":
            if key in self.nodes_removed:
                self.nodes_removed.discard(key)
                self.contents.add(key)
            else:
                self.nodes_added.add(key)
        elif action == "delete":
            if key in self.nodes_added:
                self.nodes_added.discard(key)
            else:
                self.nodes_removed.add(key)
        else:
            self.contents.add(key)

    def edge(self, key: str, change: dict) -> None:
        for value in (change.get("oldValue"), change.get("newValue")):
            edge = doc_mapping.decode(value) if isinstance(value, str) else None
            if isinstance(edge, dict) and isinstance(edge.get("target"), str):
                self.fed.add(edge["target"])
        action = change.get("action", "")
        if action == "add":
            if key in self.edges_removed:
                self.edges_removed.discard(key)
            else:
                self.edges_added.add(key)
        elif action == "delete":
            if key in self.edges_added:
                self.edges_added.discard(key)
            else:
                self.edges_removed.add(key)

    def graph(self) -> bool:
        return bool(self.nodes_added or self.nodes_removed or self.edges_added or self.edges_removed)

    def typed(self) -> set:
        """The nodes whose code changed and that neither came nor went."""
        return self.contents - self.nodes_added - self.nodes_removed


class Tab(NamedTuple):
    """The origin of a change a tab sent: its socket and its participant."""

    sid: str
    me: dict


class Change(NamedTuple):
    """One transaction the doc took: its origin (a :class:`Tab`, a writer's
    ``dataflow_docs.Actor``, ``dataflow_docs.SPEC_ORIGIN``), where its
    updates start and end in the log's segment, and what it touched."""

    origin: Any
    start: int
    end: int
    touched: Optional[Touched]


def observe(entry) -> None:
    """Note what each transaction of the open doc *entry* adds, removes and
    types (:attr:`entry.touched`), for :func:`recorded`. The observers live
    as long as the entry holds them (:attr:`entry.watching`): pycrdt drops an
    observer once its type's object and its subscription are gone. Each
    node's code is known by its digest as the doc holds it now
    (:attr:`entry.codes`), so a change knows the code it replaced."""
    entry.touched = Touched()
    nodes = entry.doc.get("nodes", type=Map)
    edges = entry.doc.get("edges", type=Map)
    entry.codes = {}
    for key in list(nodes.keys()):
        held = _code_in(entry.doc, str(key))
        if held is not None:
            entry.codes[str(key)] = _sha(held)

    def on_nodes(events) -> None:
        touched = entry.touched
        if touched is None:
            return
        for event in events:
            path = list(event.path)
            keys = getattr(event, "keys", None) or {}
            if not path:
                for key, change in keys.items():
                    touched.node(str(key), (change or {}).get("action", ""))
            elif len(path) >= 2 and path[1] == _CONTENT:
                touched.contents.add(str(path[0]))
            elif len(path) == 1 and _CONTENT in keys:
                touched.contents.add(str(path[0]))

    def on_edges(event) -> None:
        touched = entry.touched
        if touched is None:
            return
        for key, change in (getattr(event, "keys", None) or {}).items():
            touched.edge(str(key), change or {})

    entry.watching = (nodes, edges, nodes.observe_deep(on_nodes), edges.observe(on_edges))


def take_touched(entry) -> Optional[Touched]:
    """What the doc's transactions touched since the last commit, and a fresh
    note for the next ones."""
    touched = entry.touched
    if touched is not None:
        entry.touched = Touched()
    return touched


def _by(origin) -> Optional[dict]:
    """Who made a change, as a point names them."""
    if isinstance(origin, Tab):
        me = origin.me or {}
        return {"kind": "person", "account": str(me.get("user_id")), "name": me.get("name") or me.get("username")}
    if isinstance(origin, dataflow_docs.Actor):
        by = {"kind": origin.kind, "account": origin.by}
        if origin.agent:
            by["agent"] = origin.agent
        return by
    return None


def _account(by: Optional[dict]) -> str:
    return str((by or {}).get("account"))


# ---------------------------------------------------------------------------
# The points file
# ---------------------------------------------------------------------------

def _folder(user_key: str, project_id: str) -> Path:
    return storage.project_dir(user_key, project_id)


def _points_path(folder: Path) -> Path:
    return folder / storage.HISTORY_DIR / POINTS_FILE


def _read_points(folder: Path) -> list[dict]:
    """The points in *folder*, in the order they were made. A line cut short,
    by a crash in the middle of a write, ends them."""
    try:
        data = _points_path(folder).read_bytes()
    except FileNotFoundError:
        return []
    out: list[dict] = []
    for line in data.split(b"\n"):
        if not line.strip():
            continue
        try:
            point = json.loads(line)
        except ValueError:
            break
        if isinstance(point, dict) and isinstance(point.get("id"), str):
            out.append(point)
    return out


def _line(point: dict) -> bytes:
    return json.dumps(point, separators=(",", ":")).encode("ascii") + b"\n"


#: Per thread: whether the points it adds now are changes' own: added as the
#: change is recorded (:func:`recorded`), or a typing's, made as it ends.
_recording = threading.local()


@contextmanager
def _a_changes_own_points():
    """While changes' own points are made: a change's as it is recorded
    (:func:`recorded`), and a typing's as the doc ends it, once it pauses,
    its editor is left, its tab leaves, its day ends or its doc closes
    (:func:`close_typing`, :func:`typing_due`, :func:`left_editors`). Such a
    point's disk sync, which waits until the thread holds no lock a read
    waits for, is logged when it fails, never the failure of what made the
    point, since every change it holds landed in the doc and went to every
    tab already: a day's roll, a stop or a tab's leave goes on, and a change
    its log holds is answered as kept. Any other point whose sync fails
    fails what asked for it: File > Save, a run's note, an edit's."""
    before = getattr(_recording, "on", False)
    _recording.on = True
    try:
        yield
    finally:
        _recording.on = before


def _append_points(user_key: str, project_id: str, points: list[dict]) -> None:
    """Add *points* at the end of the file, a line each, dropping what a write
    cut short left after its last whole line. Every reader has them once the
    history lock is let go. The file reaches the disk after that, once this
    thread holds no lock a read of the dataflow waits for, its doc's among
    them (``storage.sync_when_free``): on a strained disk a sync takes
    seconds, and a read waits for none. A sync that fails then fails what
    asked for the points, as it did under the locks, but for changes' own
    (:func:`_a_changes_own_points`), which is logged."""
    path = _points_path(_folder(user_key, project_id))
    written = None
    try:
        with storage.history_lock(user_key, project_id):
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "ab+") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                if size:
                    handle.seek(max(0, size - 1))
                    if handle.read(1) != b"\n":
                        handle.seek(0)
                        data = handle.read()
                        handle.truncate(data.rfind(b"\n") + 1)
                handle.seek(0, os.SEEK_END)
                handle.write(b"".join(_line(point) for point in points))
                handle.flush()
                written = os.dup(handle.fileno())
    except BaseException:
        if written is not None:
            os.close(written)
        raise
    storage.sync_when_free(written, logged=getattr(_recording, "on", False))


def _write_points(user_key: str, project_id: str, points: list[dict]) -> None:
    """Write the points anew, swapped in whole."""
    path = _points_path(_folder(user_key, project_id))
    with storage.history_lock(user_key, project_id):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            with open(tmp, "wb") as handle:
                handle.write(b"".join(_line(point) for point in points))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()


def has_points(user_key: str, project_id: str) -> bool:
    """Whether the dataflow's history is points: from its first open while the
    history records."""
    try:
        return _points_path(_folder(user_key, project_id)).is_file()
    except (OSError, ValueError):
        return False


def points(user_key: str, project_id: str) -> list[dict]:
    """The dataflow's points, in the order they were made."""
    return _read_points(_folder(user_key, project_id))


def _listed(point: dict) -> bool:
    return point.get("kind") not in UNLISTED


def head_of(points_: Iterable[dict]) -> Optional[str]:
    """The version on the canvas: the newest, but where a :data:`HEAD`
    record moved it since."""
    head = None
    for point in points_:
        if point.get("kind") == HEAD:
            head = point.get("head")
        elif _listed(point):
            head = point["id"]
    return head


# ---------------------------------------------------------------------------
# The state of an open doc's history
# ---------------------------------------------------------------------------

class _Typing:
    """One person's typing in one node, since its last point: *parent* is the
    digest of the code it began from, and *left* the place in the segment
    where each of its changes left the code it found, by that code's digest,
    the newest for each code."""

    __slots__ = ("node", "by", "sid", "doc", "day", "start", "end", "last", "parent", "left")

    def __init__(self, node: str, by: dict, sid: Optional[str], doc: str, day: str, start: int,
                 parent: Optional[str] = None):
        self.node, self.by, self.sid = node, by, sid
        self.doc, self.day, self.start, self.end = doc, day, start, start
        self.last = 0.0
        self.parent = parent
        self.left: dict[str, int] = {}


class _State:
    """An open doc's history in memory: the version on the canvas, the next
    ids, each node's entries' codes, parents and points, the typing under
    way, where each node's code left the codes it held, and who last changed
    each node's code. Guarded by the doc's lock."""

    def __init__(self, points_: list[dict]):
        self.ids: set = set()
        self.number = 0
        self.note_id = 0
        self.head: Optional[str] = None
        #: node -> [(note id, code's digest)], in the order they were made.
        self.notes: dict[str, list[tuple[int, str]]] = {}
        #: note id -> the entry it descends from, as :func:`entries` gives it.
        self.parents: dict[int, Optional[int]] = {}
        #: note id -> where its point is: (doc, day, start, end).
        self.places: dict[int, tuple] = {}
        #: node -> {code's digest: (doc, day, offset)}, oldest first: where the
        #: node's code last left each code, at a typing's start or a change of
        #: another kind, while the doc is open.
        self.left: dict[str, dict[str, tuple[str, str, int]]] = {}
        self.typing: dict[tuple[str, str], _Typing] = {}
        self.authors: dict[str, Optional[dict]] = {}
        #: A person's delete and the nodes it took out, while no change made
        #: a version since (:func:`_put_back_by`).
        self.deleted: Optional[tuple[dict, frozenset]] = None
        #: When the oldest typing is due, read without the doc's lock.
        self.due: Optional[float] = None
        for point in points_:
            self.take(point)

    def take(self, point: dict) -> None:
        self.ids.add(point["id"])
        match = _POINT_ID.match(point["id"])
        if match:
            self.number = max(self.number, int(match.group(1)))
        if point.get("kind") == HEAD:
            self.head = point.get("head")
        elif _listed(point):
            self.head = point["id"]
        if self.deleted is not None and _changed_after(self.deleted[0], point):
            self.deleted = None
        for note in point.get("notes") or []:
            if isinstance(note.get("id"), int):
                self.note_id = max(self.note_id, note["id"])
                self.notes.setdefault(str(note.get("node")), []).append((note["id"], note.get("sha") or ""))
                self.parents[note["id"]] = note.get("parentId")
                if "doc" in point:
                    self.places[note["id"]] = (point["doc"], point.get("day"), point.get("start", 0),
                                               point.get("end", 0))
                if isinstance(note.get("childId"), int) and note["childId"] in self.parents:
                    self.parents[note["childId"]] = note["id"]

    def next_id(self) -> str:
        while True:
            self.number += 1
            candidate = f"p{self.number}"
            if candidate not in self.ids:
                return candidate

    def next_note(self) -> int:
        self.note_id += 1
        return self.note_id

    def current(self, node: str, sha: Optional[str]) -> Optional[int]:
        """The entry a node's next one descends from: its newest that holds
        *sha*'s code, else its newest."""
        notes = self.notes.get(node) or []
        same = [note_id for note_id, digest in notes if sha is not None and digest == sha]
        if same:
            return max(same)
        return max((note_id for note_id, _ in notes), default=None)

    def retime(self) -> None:
        self.due = min((typing.last for typing in self.typing.values()), default=None)
        if self.due is not None:
            self.due += TYPING_PAUSE_S


def _changed_after(earlier: dict, point: dict) -> bool:
    """Whether *point* is a version a change made after the point *earlier*:
    not a save's, which changes nothing, nor that of typing which ended
    before *earlier*'s change and was filed late."""
    if not _listed(point) or point["kind"] in (SAVED, KEPT):
        return False
    here = ("doc", "day")
    return any(point.get(name) != earlier.get(name) for name in here) or point.get("end", 0) > earlier["start"]


def _state(entry) -> _State:
    if not isinstance(entry.history, _State):
        entry.history = _State(_read_points(entry.folder()))
    return entry.history


def _kept(entry) -> Optional[_State]:
    """The open doc's history state, if it has one in memory."""
    return entry.history if isinstance(entry.history, _State) else None


def _left(places: dict, code: Optional[str], place, kept: int) -> None:
    """Keep *place* in *places* as where the code whose digest is *code* was
    left last, dropping the oldest past *kept*."""
    if code is None:
        return
    places.pop(code, None)
    places[code] = place
    while len(places) > kept:
        del places[next(iter(places))]


def _sha(code: Optional[str]) -> str:
    return hashlib.sha256((code or "").encode("utf-8")).hexdigest()[:16]


def _now_ms() -> int:
    return int(record_clock.utc_now().timestamp() * 1000)


def _now_text() -> str:
    return record_clock.utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def _code_in(doc, node_id: str) -> Optional[str]:
    """The code of the doc's node *node_id*, or ``None`` when it has none."""
    nodes = doc.get("nodes", type=Map)
    if node_id not in nodes:
        return None
    node = nodes[node_id]
    if not isinstance(node, Map) or _CONTENT not in node:
        return ""
    held = node[_CONTENT]
    if isinstance(held, str):
        # Code that is no text, held as its JSON.
        value = doc_mapping.decode(held)
        return value if isinstance(value, str) else json.dumps(value)
    return str(held)


def _tell(entry) -> None:
    """Tell the doc's owner's and editors' tabs the history changed. A
    watcher's tab is told nothing: the history is not a watcher's to read.
    A send to one tab that raises, as when its connection went away
    mid-send, is logged, and every other tab is told all the same."""
    sio = dataflow_docs._socketio()
    if sio is None:
        return
    room = room_state.room_for(entry.project_id)
    for sid in list(entry.tabs):
        me = room_state.participant(room, sid)
        if me is None or me.get("role") not in room_state.EDIT_ROLES:
            continue
        try:
            sio.emit(CHANGED_EVENT, {"projectId": entry.project_id}, to=sid, namespace=COLLAB_NAMESPACE)
        except Exception:  # noqa: BLE001 - one tab's send keeps no other from the word
            logger.warning("dataflow %s: a tab could not be told its history changed; the others are",
                           entry.project_id, exc_info=True)


def _first_made(entry) -> bool:
    """Make the open doc's first points if its dataflow has none, as when its
    history was dropped while it was open; whether it did, or tried and the
    history is off for this open doc."""
    if entry.history is False:
        return True
    if _points_path(entry.folder()).exists():
        return False
    if not first_points(entry):
        entry.history = False
    return True


def _add(entry, point: dict) -> dict:
    """Add *point*, with its id, time and parent, to the open doc's history."""
    _first_made(entry)
    if entry.history is False:
        raise HistoryError("This dataflow's history could not be started.", 409)
    state = _state(entry)
    point = dict(point)
    point.setdefault("id", state.next_id())
    point.setdefault("at", _now_ms())
    if _listed(point) and "parent" not in point:
        point["parent"] = state.head
    _append_points(entry.user_key, entry.project_id, [point])
    state.take(point)
    _tell(entry)
    return point


def _place(entry, start: int, end: int) -> dict:
    return {"doc": entry.doc_id, "day": entry.segment, "start": start, "end": end}


# ---------------------------------------------------------------------------
# Recording an open doc's changes
# ---------------------------------------------------------------------------

def _graph_label(touched: Touched) -> str:
    """What a change to the graph was, as a version is named."""

    def counted(n: int, one: str, many: str, verb: str) -> str:
        return f"{one} {verb}" if n == 1 else f"{n} {many} {verb}"

    added, removed = len(touched.nodes_added), len(touched.nodes_removed)
    if added and removed:
        return "Nodes added and deleted"
    if added:
        return counted(added, "Node", "nodes", "added")
    if removed:
        return counted(removed, "Node", "nodes", "deleted")
    added, removed = len(touched.edges_added), len(touched.edges_removed)
    if added and removed:
        return "Connections changed"
    if added:
        return counted(added, "Connection", "connections", "added")
    return counted(removed, "Connection", "connections", "deleted")


def recorded(entry, changes: list[Change], *, point: Optional[dict] = None) -> None:
    """Record each of *changes*, the transactions the open doc *entry* just
    logged, in the order it took them, as the history's points: one point a
    transaction and its origin. A writer's own *point* names a change in place
    of the point its kind would make. Under the doc's lock. A history that
    cannot be written never fails the change: it is logged and dropped, and
    so is a point that cannot reach the disk once the locks are let go
    (:func:`_a_changes_own_points`). A dataflow with no points gets its
    first, which hold the change. What a doc built anew carries in
    (``dataflow_docs.CARRIED_ORIGIN``) makes none, so a disk that refuses
    them never turns the history off for a build: the open makes them, or
    the next change. Whatever the history does, the digests of the codes
    each change left are kept (:func:`_remember_codes`)."""
    held = False
    if any(change.origin != dataflow_docs.CARRIED_ORIGIN for change in changes):
        try:
            held = _first_made(entry)
        except Exception:  # noqa: BLE001 - the change is the doc's already
            logger.exception("dataflow %s: its first history points could not be made", entry.project_id)
            held = True
    for change in changes:
        try:
            if held:
                # The first points hold it, or the history is off.
                _remember_codes(entry, change.touched or Touched())
                continue
            with _a_changes_own_points():
                _record(entry, change, point)
        except Exception:  # noqa: BLE001 - the change is the doc's already
            logger.exception("dataflow %s: a change could not be added to its history", entry.project_id)


def _record(entry, change: Change, point: Optional[dict]) -> None:
    touched = change.touched or Touched()
    # The digest of the code each node held before the change: an entry the
    # change makes descends from the newest entry that holds it.
    codes = getattr(entry, "codes", None) or {}
    before = {node: codes.get(node) for node in touched.contents}
    try:
        _record_change(entry, change, point, touched, before)
    finally:
        _remember_codes(entry, touched)
        if point is not None or not isinstance(change.origin, Tab) or touched.graph():
            _left_by(entry, change, touched, before)


def _left_by(entry, change: Change, touched: Touched, before: dict[str, Optional[str]]) -> None:
    """Where a change other than a person's typing left each node's code it
    changed (:attr:`_State.left`); :func:`_typed` keeps a typing's."""
    state = _kept(entry)
    if state is None:
        return
    codes = getattr(entry, "codes", None) or {}
    for node in touched.typed():
        if before.get(node) is not None and codes.get(node) != before[node]:
            _left(state.left.setdefault(node, {}), before[node], (entry.doc_id, entry.segment, change.start),
                  LEFT_KEPT)


def _remember_codes(entry, touched: Touched) -> None:
    """The digests of the codes the change left (:attr:`entry.codes`)."""
    codes = getattr(entry, "codes", None)
    if not isinstance(codes, dict):
        codes = entry.codes = {}
    for node in touched.nodes_removed:
        codes.pop(node, None)
    for node in touched.contents | touched.nodes_added:
        held = _code_in(entry.doc, node)
        if held is None:
            codes.pop(node, None)
        else:
            codes[node] = _sha(held)


def _record_change(entry, change: Change, point: Optional[dict], touched: Touched,
                   before: dict[str, Optional[str]]) -> None:
    if change.origin == dataflow_docs.CARRIED_ORIGIN:
        # What a doc built anew took from the doc it replaced: that doc's
        # own points hold it, so it is no new one. Where it left each node's
        # code is kept all the same (_record).
        return
    state = _state(entry)
    if change.origin == dataflow_docs.TAKEN_IN_ORIGIN:
        _close_each_before(entry)
    by = (point or {}).get("by") or _by(change.origin)
    for node in touched.contents:
        state.authors[node] = by
    if point is not None:
        made = dict(point)
        made.setdefault("by", by)
        notes = _edit_notes(entry, state, touched.typed(), before, made.get("what") or "") if made.get("kind") == EDIT else []
        _add(entry, {**made, **_place(entry, change.start, change.end), **({"notes": notes} if notes else {})})
        return
    if isinstance(change.origin, Tab):
        if not touched.graph():
            for node in sorted(touched.typed()):
                _typed(entry, change.origin, by, node, change, before.get(node))
            return
        # The code it rewrote, as a deleted input renumbers the code that
        # names the inputs below it, is its own: an entry of each node's, on
        # its version. What was being typed there, or in a node it took out,
        # came before it. What came with it for any other node was typed.
        renamed = _renamed(entry, touched)
        _close_each_before(entry, renamed | touched.nodes_removed)
        place = _place(entry, change.start, change.end)
        version = _put_back_by(entry, state, touched, by, change)
        if version is not None:
            _add(entry, {"kind": PUT_BACK, "what": "Put back", "restores": version, "parent": version, "by": by,
                         **place})
            return
        what = _graph_label(touched)
        notes = _edit_notes(entry, state, renamed, before, what)
        made = _add(entry, {"kind": GRAPH, "what": what, "by": by, **place, **({"notes": notes} if notes else {})})
        if touched.nodes_removed and not touched.nodes_added:
            state.deleted = (made, frozenset(touched.nodes_removed))
        for node in sorted(touched.typed() - renamed):
            _typed(entry, change.origin, by, node, change, before.get(node))
        return
    if isinstance(change.origin, dataflow_docs.Actor) and change.origin.kind == dataflow_docs.AGENT:
        if not (touched.graph() or touched.typed()):
            return
        notes = _edit_notes(entry, state, touched.typed(), before, "")
        _add(entry, {"kind": AGENT, "what": "", "by": by, **_place(entry, change.start, change.end),
                     **({"notes": notes} if notes else {})})
        return
    if touched.graph():
        _add(entry, {"kind": GRAPH, "what": _graph_label(touched), "by": by,
                     **_place(entry, change.start, change.end)})


def _put_back_by(entry, state: _State, touched: Touched, by: dict, change: Change) -> Optional[str]:
    """The version a tab's change put back, or ``None`` for any other change.
    It is the one *by*'s last delete was made from, when the change, the next
    to make a version, brought back all the delete took out and left the
    dataflow as the delete found it (:func:`dataflow_found_by`), but for what
    a put-back keeps and the selections its nodes hold: the page's Undo of a
    delete. A delete that came in one transaction with other changes, as all
    a tab did offline does, is undone without them, so no version holds what
    its Undo leaves: that is a change as any other."""
    if state.deleted is None or touched.nodes_added != state.deleted[1] or touched.nodes_removed:
        return None
    made = state.deleted[0]
    if not made.get("parent") or _account(made.get("by")) != _account(by):
        return None
    places = [(made["doc"], made["day"], made["start"]), (entry.doc_id, entry.segment, change.end)]
    flows = _dataflows_at(entry.folder(), places)
    found, now = (flows.get(place) for place in places)
    if found is None or now is None or not doc_mapping.same(_as_put_back(found), _as_put_back(now)):
        return None
    return made["parent"]


def _as_put_back(flow: dict) -> dict:
    """*flow* without what a version put back need not hold as the version
    does: the fields it keeps as they are, and its nodes' selections, which
    a view writes by itself as it draws again."""

    def without_selections(node: object) -> object:
        metadata = node.get("metadata") if isinstance(node, dict) else None
        if not isinstance(metadata, dict):
            return node
        settings = {name: value for name, value in metadata.items() if name not in _SELECTIONS}
        rest = {name: value for name, value in node.items() if name != "metadata"}
        return {**rest, "metadata": settings} if settings else rest

    return {**{name: value for name, value in flow.items() if name not in KEPT_BY_A_PUT_BACK},
            "nodes": [without_selections(node) for node in flow.get("nodes") or []]}


def _renamed(entry, touched: Touched) -> set:
    """Of the nodes whose code a tab's change to the graph changed, those
    whose names for their inputs it changed: the nodes the connections it
    changed feed, or fed, and every node below them, whose names follow
    (the page's ``followedNames.ts``). Code of any other node was typed and
    came in the same transaction, as all a tab did offline does."""
    typed = touched.typed()
    if typed <= touched.fed:
        return typed
    feeds: dict = {}
    edges = entry.doc.get("edges", type=Map)
    for key in list(edges.keys()):
        edge = doc_mapping.decode(edges[key])
        if isinstance(edge, dict):
            feeds.setdefault(edge.get("source"), []).append(edge.get("target"))
    below = set(touched.fed)
    walk = list(below)
    while walk:
        for target in feeds.get(walk.pop(), ()):
            if target not in below:
                below.add(target)
                walk.append(target)
    return typed & below


def _edit_notes(entry, state: _State, nodes: Iterable[str], before: dict[str, Optional[str]], label: str) -> list[dict]:
    """An edit entry named *label* for each of *nodes*, whose code a change changed."""
    notes = []
    for node in sorted(nodes):
        code = _code_in(entry.doc, node)
        notes.append({
            "id": state.next_note(), "node": node, "kind": _NOTE_EDIT,
            "parentId": state.current(node, before.get(node)), "label": label, "inputs": [], "outputs": [],
            "startTime": _now_text(), "endTime": _now_text(), "sha": _sha(code), "chars": len(code or ""),
        })
    return notes


def _close_each_before(entry, nodes: Optional[Iterable[str]] = None) -> None:
    """Before a change that is no one's (``dataflow_docs.TAKEN_IN_ORIGIN``):
    each typing under way is its point, ending where its last change ended,
    with the code its node held there as the log holds it, so neither its
    span nor its note holds that change. Every person's typing: a typing
    point holds the dataflow over its whole span, so one that went on past
    such a change would hold it, whatever node it changed. With *nodes*, the
    typing in those alone: before a tab's change that rewrote their code or
    took them out."""
    state = _kept(entry)
    if state is None:
        return
    within = None if nodes is None else set(nodes)
    typings = [(key, typing) for key, typing in state.typing.items() if within is None or typing.node in within]
    flows = _dataflows_at(entry.folder(), [(typing.doc, typing.day, typing.end) for _key, typing in typings])
    for key, typing in typings:
        flow = flows.get((typing.doc, typing.day, typing.end))
        _close(entry, key, end=typing.end, code=_node_code(flow, typing.node) if flow is not None else None)


def _typed(entry, tab: Tab, by: dict, node: str, change: Change, parent: Optional[str]) -> None:
    """Note a person's typing in *node*, a change that left the code whose
    digest is *parent*: their point waits for a pause. Where it left that
    code is the typing's to keep, and the node's when the typing begins."""
    state = _state(entry)
    key = (node, _account(by))
    typing = state.typing.get(key)
    if typing is not None and (typing.doc != entry.doc_id or typing.day != entry.segment):
        _close(entry, key)
        typing = None
    if typing is None:
        typing = state.typing[key] = _Typing(node, by, tab.sid, entry.doc_id, entry.segment, change.start,
                                             parent=parent)
        _left(state.left.setdefault(node, {}), parent, (entry.doc_id, entry.segment, change.start), LEFT_KEPT)
    _left(typing.left, parent, change.start, TYPING_LEFT_KEPT)
    typing.end = change.end
    typing.sid = tab.sid
    typing.last = dataflow_docs._clock()
    state.retime()


def _close(entry, key: tuple[str, str], *, kind: str = TYPING, label: Optional[str] = None,
           end: Optional[int] = None, code: Optional[str] = None) -> Optional[dict]:
    """Make one person's typing in one node its point: a version named after
    them, with an edit entry on the node, which descends from the newest
    entry that holds the code the typing began from. Typing that left the
    code as it began is no change, and no point. *end* ends the point before
    the typing's last change, at a place where the node held *code*."""
    state = _state(entry)
    typing = state.typing.pop(key, None)
    state.retime()
    if typing is None:
        return None
    if code is None:
        code = _code_in(entry.doc, typing.node)
    sha = _sha(code)
    if kind == TYPING and typing.parent is not None and sha == typing.parent:
        return None
    name = (typing.by or {}).get("name") or "Someone"
    what = label if label is not None else f"{name} edited"
    at = _now_text()
    note = {
        "id": state.next_note(), "node": typing.node, "kind": _NOTE_EDIT,
        "parentId": state.current(typing.node, typing.parent), "label": what, "inputs": [], "outputs": [],
        "startTime": at, "endTime": at, "sha": sha, "chars": len(code or ""),
    }
    return _add(entry, {
        "kind": kind, "what": what, "by": typing.by, "doc": typing.doc, "day": typing.day,
        "start": typing.start, "end": typing.end if end is None else end, "notes": [note],
    })


def close_typing(entry, *, sid: Optional[str] = None) -> None:
    """End the typing under way in the open doc *entry*: all of it, or that
    the socket *sid* typed last. Under the doc's lock. Each point is its
    typing's own (:func:`_a_changes_own_points`)."""
    state = _kept(entry)
    if state is None:
        return
    with _a_changes_own_points():
        for key, typing in list(state.typing.items()):
            if sid is None or typing.sid == sid:
                _close(entry, key)


def end_typing_in(user_key: str, project_id: str, node_ids: Iterable[str]) -> None:
    """End the typing under way in each of *node_ids*, each its point now,
    the one that came first first, so a version holds it before what comes
    next: a plan's Undo, which takes the nodes out. Left under way, it would
    end after, with no node to read its code from. Typing that left the code
    as it began makes no point (:func:`_close`)."""
    wanted = {str(node) for node in node_ids}
    with _held(user_key, project_id) as entry:
        state = _kept(entry)
        if state is None:
            return
        for _end, key in sorted((typing.end, key) for key, typing in state.typing.items() if typing.node in wanted):
            _close(entry, key)


def next_due(entry) -> Optional[float]:
    """When the open doc's oldest typing is due as a point (its clock),
    read without its lock."""
    state = _kept(entry)
    return state.due if state is not None else None


def typing_due(entry, now: float) -> None:
    """Make each typing that paused :data:`TYPING_PAUSE_S` its point. Under
    the doc's lock. Each point is its typing's own
    (:func:`_a_changes_own_points`)."""
    state = _kept(entry)
    if state is None:
        return
    with _a_changes_own_points():
        for key, typing in list(state.typing.items()):
            if now - typing.last >= TYPING_PAUSE_S:
                _close(entry, key)


def editing(entry, sid: str) -> dict[int, Optional[str]]:
    """The node each of the socket *sid*'s awareness states has the editor of
    in focus, by client id."""
    out: dict[int, Optional[str]] = {}
    states = entry.awareness.states
    for client, owner in entry.awareness_owners.items():
        if owner == sid:
            state = states.get(client) or {}
            out[client] = state.get(EDITING_FIELD) if isinstance(state, dict) else None
    return out


def left_editors(entry, sid: str, me: dict, before: dict[int, Optional[str]]) -> None:
    """End the typing of each node whose editor the socket *sid* left, its
    awareness having been *before*. Each point is its typing's own
    (:func:`_a_changes_own_points`)."""
    now = editing(entry, sid)
    state = _kept(entry)
    if state is None:
        return
    account = str((me or {}).get("user_id"))
    with _a_changes_own_points():
        for client, node in before.items():
            if node and now.get(client) != node:
                _close(entry, (str(node), account))


# ---------------------------------------------------------------------------
# A dataflow's first points
# ---------------------------------------------------------------------------

class _Built:
    """A doc of its own, built a step at a time, each step its log's next
    updates: the history's first points."""

    def __init__(self, doc_id: str, fields: dict):
        self.doc_id = doc_id
        self.doc = doc_mapping.new_doc()
        doc_mapping.dataflow_to_doc(fields, self.doc, doc_id=doc_id)
        self.checkpoint = self.doc.get_update()
        self.records = bytearray()
        self._updates: list[bytes] = []
        self.doc.observe(lambda event: self._updates.append(event.update))
        self.current = doc_mapping.doc_to_dataflow(self.doc)

    def step(self, target: dict) -> tuple[int, int]:
        """Make the doc *target*, one transaction; where its updates start and
        end. A step that fails partway leaves in the log what it changed, as
        the doc holds it, since a transaction is not undone."""
        start = len(self.records)
        try:
            with self.doc.transaction(origin=doc_mapping.TRILL_ORIGIN):
                doc_mapping.apply_dataflow(self.doc, self.current, target)
        finally:
            for update in self._updates:
                self.records += write_message(update)
            self._updates = []
            self.current = doc_mapping.doc_to_dataflow(self.doc)
        return start, len(self.records)

    def code(self, node_id: str) -> Optional[str]:
        return _code_in(self.doc, node_id)


def _holds_history(sections: dict) -> bool:
    versions = (sections.get("dataflowProvenance") or {}) if isinstance(sections, dict) else {}
    entries = sections.get("nodeProvenance") if isinstance(sections, dict) else None
    return bool(isinstance(versions, dict) and versions.get("versions")) or bool(
        isinstance(entries, dict) and any(isinstance(records, list) and records for records in entries.values())
    )


def first_points(entry) -> bool:
    """Give the open doc's dataflow its first points, if it has none: the
    history it carries, imported once, or the dataflow as its doc holds it, a
    node and then a connection at a time. Each in a doc of its own, whose log
    holds a step's change between each point and the next. The file of points
    is written last, whole, so a stop before it leaves the dataflow with no
    points, to be given them on its next open, and the log of their doc,
    which no point names then, goes with them. A history that cannot be
    imported leaves its sections where they are and starts from the
    dataflow. Under the doc's lock; whether the dataflow has points."""
    folder = entry.folder()
    if _points_path(folder).exists():
        return True
    try:
        sections = storage.history_sections(entry.user_key, entry.project_id)
        dataflow = doc_mapping.doc_to_dataflow(entry.doc)
        doc_id = uuid.uuid4().hex
        day = dataflow_docs._today()
        imported = False
        if _holds_history(sections):
            try:
                built, made = _imported(sections, dataflow, doc_id)
                imported = True
            except Exception:  # noqa: BLE001 - the history starts from the dataflow then
                logger.exception("dataflow %s: its earlier history could not be imported", entry.project_id)
        if not imported:
            built, made = _loaded(dataflow, doc_id)
        for point in made:
            point.setdefault("doc", doc_id)
            point.setdefault("day", day)
        written = False
        try:
            dataflow_docs.write_segment(folder, doc_id, day, built.checkpoint, bytes(built.records))
            _write_points(entry.user_key, entry.project_id, made)
            written = True
        finally:
            if not written:
                shutil.rmtree(folder / dataflow_docs.LOG_DIR / doc_id, ignore_errors=True)
        if sections and (imported or not _holds_history(sections)):
            storage.set_history_aside(entry.user_key, entry.project_id)
        entry.history = None
        return True
    except Exception:  # noqa: BLE001 - a doc opens whatever its history does
        logger.exception("dataflow %s: its first history points could not be made", entry.project_id)
        return False


def _loaded(dataflow: dict, doc_id: str) -> tuple[_Built, list[dict]]:
    """The points of a dataflow with no history: the dataflow with no node,
    then one a node, then one a connection, whose ends it holds by then."""
    fields = {name: value for name, value in dataflow.items() if name not in ("nodes", "edges")}
    built = _Built(doc_id, fields)
    at = _now_ms()
    made: list[dict] = [{"id": "p1", "kind": LOAD, "what": "", "parent": None, "at": at, "by": None,
                         "start": 0, "end": 0}]
    nodes = [node for node in dataflow.get("nodes") or [] if isinstance(node, dict)]
    edges = [edge for edge in dataflow.get("edges") or [] if isinstance(edge, dict)]
    target = {**fields, "nodes": [], "edges": []}
    for node in nodes:
        target = {**target, "nodes": [*target["nodes"], node]}
        start, end = built.step(target)
        made.append({"id": f"p{len(made) + 1}", "kind": LOAD, "what": "Node added", "parent": made[-1]["id"],
                     "at": at, "by": None, "start": start, "end": end})
    present = {node.get("id") for node in nodes}
    for edge in edges:
        if edge.get("source") not in present or edge.get("target") not in present:
            continue
        target = {**target, "edges": [*target["edges"], edge]}
        start, end = built.step(target)
        made.append({"id": f"p{len(made) + 1}", "kind": LOAD, "what": "Connection added",
                     "parent": made[-1]["id"], "at": at, "by": None, "start": start, "end": end})
    return built, made


_MONTHS = {name: i for i, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_FILED_AT = re.compile(r"^([A-Za-z]{3})\w*\.? (\d{1,2}) (\d{4}) (\d{1,2}):(\d{1,2}):(\d{1,2})$")


def _entry_time(text: Any) -> Optional[int]:
    """When an entry of the earlier history was filed, in milliseconds, read
    as UTC: the page filed it as its own clock's ``Oct 28 2026 14:5:3``, with
    no zone, or as ISO 8601."""
    if not isinstance(text, str) or not text.strip():
        return None
    match = _FILED_AT.match(text.strip())
    if match and match.group(1).lower() in _MONTHS:
        try:
            moment = datetime(int(match.group(3)), _MONTHS[match.group(1).lower()], int(match.group(2)),
                              int(match.group(4)), int(match.group(5)), int(match.group(6)), tzinfo=timezone.utc)
        except ValueError:
            return None
        return int(moment.timestamp() * 1000)
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp() * 1000)


def _imported(sections: dict, dataflow: dict, doc_id: str) -> tuple[_Built, list[dict]]:
    """The points of the earlier history *sections*: every version, then every
    entry, in the order they were made, each the transaction that makes the
    doc hold it and a point with its id, time and parent. A version the doc's
    layout has no place for is left out, its children taking its parent; an
    entry whose node the doc holds then sets that node's code, and one whose
    node it does not keeps its code."""
    from utk_curio.backend.app.projects.node_provenance import rekey_node_provenance

    versions_section = sections.get("dataflowProvenance") if isinstance(sections.get("dataflowProvenance"), dict) else {}
    graph = versions_section.get("graph") if isinstance(versions_section.get("graph"), dict) else {}
    versions = versions_section.get("versions") if isinstance(versions_section.get("versions"), dict) else {}
    graph_nodes = [node for node in graph.get("nodes") or [] if isinstance(node, dict)]
    order = [node["id"] for node in graph_nodes if node.get("id") in versions]
    order += [key for key in versions if key not in order]
    times = {node["id"]: node.get("timestamp") for node in graph_nodes if node.get("id") in versions}
    parents: dict[str, str] = {}
    labels: dict[str, str] = {}
    for edge in graph.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        target, source = edge.get("target"), edge.get("source")
        if target in versions and source in versions and target not in parents and source != target:
            parents[target] = source
            labels[target] = edge.get("label") or ""

    node_ids: list[str] = [str(node.get("id")) for node in dataflow.get("nodes") or [] if isinstance(node, dict)]
    for key in order:
        trill = versions.get(key)
        flow = trill.get("dataflow") if isinstance(trill, dict) and isinstance(trill.get("dataflow"), dict) else {}
        node_ids += [str(node.get("id")) for node in flow.get("nodes") or [] if isinstance(node, dict)]
    saved = sections.get("nodeProvenance") if isinstance(sections.get("nodeProvenance"), dict) else {}
    keyed = rekey_node_provenance(saved, list(dict.fromkeys(node_ids)))
    entries = sorted(
        ((node, record) for node, records in keyed.items() for record in records if isinstance(record, dict)),
        key=lambda item: item[1].get("id") if isinstance(item[1].get("id"), (int, float)) else 0,
    )

    # One timeline: versions in the order they were made, each entry after
    # the last version made before it or with it.
    timeline: list[tuple[str, Any]] = []
    last_entry_at: Optional[int] = None
    pending = list(entries)
    for key in order:
        version_at = _version_time(times.get(key), versions.get(key))
        while pending:
            at = _entry_time(pending[0][1].get("startTime"))
            at = at if at is not None else last_entry_at
            if version_at is None or at is None or at >= version_at:
                break
            last_entry_at = at
            timeline.append(("entry", pending.pop(0)))
        timeline.append(("version", key))
    timeline += [("entry", item) for item in pending]

    built = _Built(doc_id, {})
    made: list[dict] = []
    kept: dict[str, Optional[str]] = {}
    number = 0
    taken = set(versions)
    known = [_version_time(times.get(key), versions.get(key)) for key in order]
    at_last = next((at for at in known if at is not None), None) or _now_ms()
    note_ids = [record.get("id") for _node, record in entries]
    whole = [int(i) for i in note_ids if isinstance(i, (int, float)) and not isinstance(i, bool)
             and float(i).is_integer()]
    spare = max(whole, default=0)

    def note_id(value: Any) -> int:
        nonlocal spare
        if isinstance(value, (int, float)) and not isinstance(value, bool) and float(value).is_integer():
            return int(value)
        spare += 1
        return spare

    def next_id() -> str:
        nonlocal number
        while True:
            number += 1
            if f"p{number}" not in taken:
                taken.add(f"p{number}")
                return f"p{number}"

    for kind, item in timeline:
        if kind == "version":
            key = item
            trill = versions.get(key)
            flow = trill.get("dataflow") if isinstance(trill, dict) else None
            target = doc_mapping.owned(flow) if isinstance(flow, dict) else None
            parent = parents.get(key)
            while parent is not None and parent not in kept:
                parent = parents.get(parent)
            if target is None or not doc_mapping.mappable(target):
                logger.warning("an earlier version (%s) has no place in the doc's layout; it is left out", key)
                parents[key] = parent
                continue
            try:
                start, end = built.step(target)
            except doc_mapping.DocMappingError:
                logger.warning("an earlier version (%s) has no place in the doc's layout; it is left out", key)
                parents[key] = parent
                continue
            kept[key] = key
            at = _version_time(times.get(key), trill)
            at_last = at if at is not None else at_last
            made.append({"id": key, "kind": IMPORTED, "what": labels.get(key, "") if parent is not None else "",
                         "parent": parent, "at": at_last, "by": None, "start": start, "end": end})
            continue
        node, record = item
        code = record.get("code") if isinstance(record.get("code"), str) else ""
        at = _entry_time(record.get("startTime"))
        at_last = at if at is not None else at_last
        start = end = len(built.records)
        holds = built.code(node)
        if holds is not None and holds != code:
            current = built.current
            target = copy.deepcopy(current)
            for held in target.get("nodes") or []:
                if isinstance(held, dict) and held.get("id") == node:
                    held["content"] = code
            try:
                start, end = built.step(target)
            except doc_mapping.DocMappingError:
                start = end = len(built.records)
        note = {
            "id": note_id(record.get("id")), "node": node,
            "kind": _NOTE_EDIT if record.get("kind") == "edit" else _NOTE_RUN,
            "parentId": _whole(record.get("parentId")),
            "inputs": record.get("inputs") if isinstance(record.get("inputs"), list) else [],
            "outputs": record.get("outputs") if isinstance(record.get("outputs"), list) else [],
            "startTime": record.get("startTime") or "", "endTime": record.get("endTime") or "",
            "sha": _sha(code), "chars": len(code),
        }
        if isinstance(record.get("label"), str):
            note["label"] = record["label"]
        if isinstance(record.get("before"), str):
            note["before"] = record["before"]
        if holds is None:
            note["code"] = code
        made.append({"id": next_id(), "kind": IMPORTED_ENTRY, "what": "", "at": at_last, "by": None,
                     "start": start, "end": end, "notes": [note]})

    latest = versions_section.get("latest")
    listed = [point["id"] for point in made if point["kind"] == IMPORTED]
    head = latest if latest in kept else (listed[-1] if listed else None)
    if head is not None and head_of(made) != head:
        made.append({"id": next_id(), "kind": HEAD, "head": head, "at": at_last, "start": len(built.records),
                     "end": len(built.records)})
    return built, made


def _whole(value: Any) -> Optional[int]:
    """*value* as a whole number, or ``None`` when it is none."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and float(value).is_integer():
        return int(value)
    return None


def _version_time(timestamp: Any, trill: Any) -> Optional[int]:
    if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool):
        return int(timestamp)
    flow = trill.get("dataflow") if isinstance(trill, dict) else None
    stamp = flow.get("timestamp") if isinstance(flow, dict) else None
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
        return int(stamp)
    return None


# ---------------------------------------------------------------------------
# Reading the history
# ---------------------------------------------------------------------------

_cache: "OrderedDict[tuple, Optional[dict]]" = OrderedDict()
_cache_lock = threading.Lock()


def _forget(folder: Optional[Path] = None) -> None:
    with _cache_lock:
        if folder is None:
            _cache.clear()
            return
        for key in [key for key in _cache if key[0] == str(folder)]:
            del _cache[key]


def _dataflows_at(folder: Path, places: Iterable[tuple[str, str, int]]) -> dict[tuple[str, str, int], Optional[dict]]:
    """The dataflow at each place (doc, day, offset) in *folder*'s logs, each
    segment replayed once for all its places. ``None`` where the log cannot
    be read."""
    out: dict = {}
    wanted: dict[tuple[str, str], set] = {}
    with _cache_lock:
        for place in places:
            key = (str(folder), *place)
            if key in _cache:
                _cache.move_to_end(key)
                out[place] = _cache[key]
            else:
                wanted.setdefault((place[0], place[1]), set()).add(place[2])
    for (doc_id, day), offsets in wanted.items():
        found = _replay(folder, doc_id, day, sorted(offsets))
        with _cache_lock:
            for offset, flow in found.items():
                out[(doc_id, day, offset)] = flow
                _cache[(str(folder), doc_id, day, offset)] = flow
                while len(_cache) > CACHE_SIZE:
                    _cache.popitem(last=False)
    return out


def _replay(folder: Path, doc_id: str, day: str, offsets: list[int]) -> dict[int, Optional[dict]]:
    try:
        checkpoint, records = dataflow_docs.segment_in(folder, doc_id, day)
        doc = doc_mapping.new_doc()
        doc.apply_update(checkpoint)
    except (OSError, ValueError, RuntimeError):
        return {offset: None for offset in offsets}
    out: dict[int, Optional[dict]] = {}
    k = 0
    for end, record in records:
        while k < len(offsets) and offsets[k] < end:
            out[offsets[k]] = doc_mapping.doc_to_dataflow(doc)
            k += 1
        if k == len(offsets):
            return out
        try:
            doc.apply_update(record)
        except ValueError:
            break
    flow = doc_mapping.doc_to_dataflow(doc)
    for offset in offsets[k:]:
        out[offset] = flow
    return out


def follows(user_key: str, project_id: str, earlier: dict, later: dict) -> bool:
    """Whether nothing reached the log between the points *earlier* and
    *later*: *later*'s records start where *earlier*'s end, in the same doc;
    on a later day's segment, as its first records, while *earlier*'s segment
    holds nothing after it. A change made of several writes (an agent's plan,
    a step at a time) is one only while each of its points follows the one
    before."""
    if "doc" not in earlier or "doc" not in later or earlier["doc"] != later["doc"]:
        return False
    if earlier["day"] == later["day"]:
        return later["start"] == earlier["end"]
    if later["day"] < earlier["day"] or later["start"] != 0:
        return False
    try:
        _checkpoint, records = dataflow_docs.segment_in(_folder(user_key, project_id), earlier["doc"], earlier["day"])
    except (OSError, ValueError):
        return False
    return (records[-1][0] if records else 0) == earlier["end"]


def between(user_key: str, project_id: str, earlier: dict, later: dict) -> Optional[tuple[dict, dict]]:
    """The dataflow as the point *earlier* left it and as the point *later*
    found it, two points of one doc: what reached the log between them made
    the first the second (none of it, when *later* :func:`follows`). ``None``
    for points of two docs, or a log that cannot be read."""
    if "doc" not in earlier or "doc" not in later or earlier["doc"] != later["doc"]:
        return None
    left = (earlier["doc"], earlier["day"], earlier["end"])
    found = (later["doc"], later["day"], later["start"])
    flows = _dataflows_at(_folder(user_key, project_id), [left, found])
    if flows.get(left) is None or flows.get(found) is None:
        return None
    return copy.deepcopy(flows[left]), copy.deepcopy(flows[found])


def dataflow_found_by(user_key: str, project_id: str, point: dict) -> Optional[dict]:
    """The dataflow as the change of *point* found it, where its records
    start: the version before it, its parent, with every change since that
    made no point of its own, such as a goal or a description written.
    ``None`` for a point with no place in a log, or a log that cannot be
    read."""
    if "doc" not in point:
        return None
    place = (point["doc"], point["day"], point["start"])
    flow = _dataflows_at(_folder(user_key, project_id), [place]).get(place)
    return saved_joins.converted_dataflow(copy.deepcopy(flow)) if flow is not None else None


def dataflow_at(user_key: str, project_id: str, point_id: str) -> Optional[dict]:
    """The dataflow as it stood at the point *point_id*, the part the doc
    holds; ``None`` for no such point, or one whose log cannot be read. A
    version from before the Spatial Join had code reads with each join saved
    so converted (``saved_joins``), so putting it back puts back its code."""
    folder = _folder(user_key, project_id)
    point = next((p for p in _read_points(folder) if p["id"] == point_id), None)
    if point is None or "doc" not in point:
        return None
    place = (point["doc"], point["day"], point["end"])
    return saved_joins.converted_dataflow(copy.deepcopy(_dataflows_at(folder, [place]).get(place)))


def _node_code(flow: Optional[dict], node_id: str) -> Optional[str]:
    if not isinstance(flow, dict):
        return None
    for node in flow.get("nodes") or []:
        if isinstance(node, dict) and node.get("id") == node_id:
            content = node.get("content")
            return content if isinstance(content, str) else ("" if content is None else json.dumps(content))
    return None


def _preview(flow: Optional[dict]) -> Optional[dict]:
    """A version's graph as its thumbnail draws it."""
    if not isinstance(flow, dict):
        return None
    return {
        "nodes": [
            {"id": node.get("id"), "type": node.get("type"), "x": node.get("x", 0), "y": node.get("y", 0),
             "w": node.get("width"), "h": node.get("height")}
            for node in flow.get("nodes") or [] if isinstance(node, dict)
        ],
        "edges": [
            {"source": edge.get("source"), "target": edge.get("target")}
            for edge in flow.get("edges") or [] if isinstance(edge, dict)
        ],
    }


def _opened(user_key: str, project_id: str) -> None:
    """Open the dataflow's doc if it has no points yet, which gives it its
    first ones: a read can come before any tab opened it."""
    if not has_points(user_key, project_id):
        with _held(user_key, project_id):
            pass


def versions(user_key: str, project_id: str) -> dict:
    """The dataflow's versions, in the order they were made, each with its
    graph (``preview``), and the one on the canvas (``head``). A change made
    of several writes, each a point naming it (an agent's plan, landed a step
    at a time), is one version while no other version came between its
    points: its last point, made from the version before its first."""
    _opened(user_key, project_id)
    folder = _folder(user_key, project_id)
    points_ = _read_points(folder)
    listed = [point for point in points_ if _listed(point) and "doc" in point]
    flows = _dataflows_at(folder, [(point["doc"], point["day"], point["end"]) for point in listed])
    out = []
    last_change = None
    for point in listed:
        row = {name: point[name] for name in ("id", "parent", "at", "by", "kind", "what", "restores") if name in point}
        row["preview"] = _preview(flows.get((point["doc"], point["day"], point["end"])))
        change = point.get("change")
        if change and change == last_change and out and point.get("parent") == out[-1]["id"]:
            first = out.pop()
            row.pop("parent", None)
            if "parent" in first:
                row["parent"] = first["parent"]
        out.append(row)
        last_change = change
    return {"versions": out, "head": head_of(points_)}


def entries(user_key: str, project_id: str, node_id: str, *, code: Optional[str] = None) -> dict:
    """The entries of the node *node_id*, in the order they were made, each
    with its code, an edit's with the code it replaced, and the entry in use:
    the newest that holds *code*, the node's code now, else the newest. The
    entry a run's note names (``childId``, :func:`note_run`) descends from
    the run."""
    _opened(user_key, project_id)
    folder = _folder(user_key, project_id)
    rows = [(point, note) for point in _read_points(folder) for note in point.get("notes") or []
            if note.get("node") == node_id and "doc" in point]
    places = set()
    for point, note in rows:
        if "code" not in note:
            places.add((point["doc"], point["day"], point["end"]))
        if note.get("kind") == _NOTE_EDIT and "before" not in note and point["start"] != point["end"]:
            places.add((point["doc"], point["day"], point["start"]))
    flows = _dataflows_at(folder, places)
    records = []
    for point, note in rows:
        held = note["code"] if "code" in note else _node_code(flows.get((point["doc"], point["day"], point["end"])), node_id)
        record = {
            "id": note.get("id"), "parentId": note.get("parentId"), "code": held or "",
            "inputs": note.get("inputs") or [], "outputs": note.get("outputs") or [],
            "startTime": note.get("startTime") or "", "endTime": note.get("endTime") or "",
            "point": point["id"],
        }
        if note.get("kind") == _NOTE_EDIT:
            record["kind"] = "edit"
            if note.get("label"):
                record["label"] = note["label"]
            before = note.get("before")
            if before is None and point["start"] != point["end"]:
                before = _node_code(flows.get((point["doc"], point["day"], point["start"])), node_id)
            if isinstance(before, str) and before != record["code"]:
                record["before"] = before
        if point.get("by"):
            record["by"] = point["by"]
        records.append(record)
    by_id = {record["id"]: record for record in records if isinstance(record.get("id"), int)}
    for (_point, note), record in zip(rows, records):
        child = by_id.get(note["childId"]) if isinstance(note.get("childId"), int) else None
        if child is not None and child is not record:
            child["parentId"] = record["id"]
    return {"entries": records, "current": entry_in_use(records, code)}


def entry_in_use(records: list[dict], code: Optional[str]) -> Optional[int]:
    """The entry a node's next one descends from: its newest that holds
    *code*, else its newest (the page's ``entryToContinue``)."""
    ids = [record["id"] for record in records if isinstance(record.get("id"), int)]
    same = [record["id"] for record in records if isinstance(record.get("id"), int) and record.get("code") == code]
    if same:
        return max(same)
    return max(ids, default=None)


def _lines(code: Optional[str]) -> set[str]:
    """The lines of *code* that are not blank, each as its text."""
    return {line for line in (code or "").splitlines() if line.strip()}


def typed_since(user_key: str, project_id: str, point: dict, node_ids: Iterable[str]) -> dict[str, list[dict]]:
    """Who typed into each of *node_ids*, since the point *point*, a line the
    node still holds: each person (``by``, as a point names them) whose
    typing in the node, or edit in its body, a point made since or under
    way, added a line its code holds now. So does their change to the graph
    that renamed the inputs a line names, as a delete does: the line typed
    before it reads otherwise since. A typing's lines are the lines of
    the code its records left that the code they found lacked, compared as
    text, blank lines left out: a point's, the code at its records' end and
    at their start; under way, at its last change's end and its first's
    start, as its point would be (:func:`_close`). A line the plan or an
    agent wrote into the node, one an agent's point added there since
    *point*, is no person's, though their typing took it in: deleted and
    pasted back by hand, or written while their typing went on. The plan's
    own writes and an agent's, and a code put back, are no typing; what they
    leave is the node's code now. So a person's lines that an agent's code
    or a code put back replaced count no more, and those an agent's code
    kept, or a code put back brought back, count again. By node, each person
    once, in the order of their first typing that added such a line; a node
    no one typed such a line into, and one the doc no longer holds, is left
    out. The points, the typing under way and the dataflow now are read
    under the doc's lock, so typing under way counts as it stands; the log
    is replayed with the lock let go, so no tab waits for that."""
    wanted = [str(node) for node in node_ids]
    with _held(user_key, project_id) as entry:
        folder = entry.folder()
        points_ = _read_points(folder)
        open_doc = entry.doc_id
        state = _kept(entry)
        under_way = [(typing.node, typing.by, (typing.doc, typing.day or "", typing.start, typing.end))
                     for typing in (state.typing.values() if state is not None else ())]
        now = doc_mapping.doc_to_dataflow(entry.doc)
    at = next((i for i, p in enumerate(points_) if p.get("id") == point.get("id")), None)
    if at is None:
        return {}
    # Each doc's log in the order it began, the open doc's last.
    rank: dict[str, int] = {}
    for p in points_:
        if "doc" in p:
            rank.setdefault(p["doc"], len(rank))
    rank.setdefault(open_doc, len(rank))
    # Each person's typing in a wanted node: its node, where the log has it,
    # who, and where its records start and end (doc, day, start, end); and
    # where each write of the plan or an agent is.
    typings: list[tuple] = []
    agents: list[tuple] = []
    for order, p in enumerate(points_[at:]):
        if "doc" not in p:
            continue
        by = p.get("by") or {}
        span = (p["doc"], p.get("day") or "", p.get("start", 0), p.get("end", 0))
        if p.get("kind") == AGENT or by.get("kind") == dataflow_docs.AGENT:
            agents.append(span)
        elif p.get("kind") in (TYPING, EDIT, GRAPH) and by.get("kind") == "person":
            for note in p.get("notes") or []:
                if str(note.get("node")) in wanted and note.get("kind") == _NOTE_EDIT:
                    typings.append((str(note.get("node")), (rank[p["doc"]], span[1], span[3], order), by, span))
    for node, by, span in under_way:
        if node in wanted:
            typings.append((node, (rank.get(span[0], len(rank)), span[1], span[3], len(points_)), by, span))
    spans = [typing[3] for typing in typings] + agents
    flows = _dataflows_at(folder, {(doc, day, offset) for doc, day, start, end in spans for offset in (start, end)})

    def added(node: str, span: tuple) -> set[str]:
        doc, day, start, end = span
        return (_lines(_node_code(flows.get((doc, day, end)), node))
                - _lines(_node_code(flows.get((doc, day, start)), node)))

    out: dict[str, list[dict]] = {}
    for node in wanted:
        held = _node_code(now, node)
        if held is None:
            continue
        holds = _lines(held) - {line for span in agents for line in added(node, span)}
        people: list[dict] = []
        for _node, _where, by, span in sorted((t for t in typings if t[0] == node), key=lambda typing: typing[1]):
            if added(node, span) & holds and all(_account(by) != _account(seen) for seen in people):
                people.append(dict(by))
        if people:
            out[node] = people
    return out


def log_place(user_key: str, project_id: str) -> tuple[str, str, int]:
    """Where the dataflow's log ends now (``dataflow_docs.log_end``): what a
    change that reads with no doc lock, then writes holding it, compares
    before it writes, as a plan's Undo does. A tab's change in between moved
    it."""
    with _held(user_key, project_id) as entry:
        return dataflow_docs.log_end(entry)


def as_it_is(user_key: str, project_id: str, by: dict, what: str) -> Optional[dict]:
    """A version of the dataflow as the doc holds it now, at the log's end,
    named *what* (:data:`KEPT`), made only when the version on the canvas
    does not hold it: a typing that ended late is listed after points made
    since it, or a change that made no version of its own came after it.
    The version made next, from this one, then has the dataflow it found for
    its parent. The point, or ``None`` when the version on the canvas holds
    the dataflow as it is, or the history is off."""
    with _held(user_key, project_id) as entry:
        if _first_made(entry):
            # Its first points, made just now, hold the dataflow as it is.
            return None
        folder = entry.folder()
        here = dataflow_docs.log_end(entry)
        points_ = _read_points(folder)
        head_id = head_of(points_)
        head = next((p for p in points_ if p.get("id") == head_id), None)
        if head is not None and "doc" in head:
            place = (head["doc"], head.get("day"), head.get("end"))
            if place == here:
                return None
            flow = _dataflows_at(folder, [place]).get(place)
            if flow is not None and doc_mapping.same(flow, doc_mapping.doc_to_dataflow(entry.doc)):
                return None
        doc_id, day, end = here
        return _add(entry, {"kind": KEPT, "what": what, "by": by, "doc": doc_id, "day": day, "start": end,
                            "end": end})


# ---------------------------------------------------------------------------
# What a tab, or a person, adds to the history
# ---------------------------------------------------------------------------

@contextmanager
def _held(user_key: str, project_id: str):
    """The dataflow's open doc, with its lock held, or the refusal."""
    try:
        with dataflow_docs._held(project_id, user_key) as entry:
            yield entry
    except dataflow_docs._NoDataflow as exc:
        raise HistoryError("This dataflow has no saved spec.", 404) from exc


@contextmanager
def holding(user_key: str, project_id: str):
    """The dataflow's open doc's lock, held through the block, so no tab's
    change comes between the reads and writes the block makes, each of which
    takes the lock again (an RLock): a plan's Undo ends the typing and writes
    in one hold, and reads again in it first when the log moved since its
    reads (:func:`log_place`). A block that writes takes the spec lock first,
    as a write takes them."""
    with _held(user_key, project_id):
        yield


def note_run(user_key: str, project_id: str, by: dict, node_id: str, *, inputs: list, outputs: list,
             start_time: str, end_time: str, code: str) -> dict:
    """A run of the node *node_id*, which ran *code*, as a point at the log's
    end with its entry on the node. The runner's typing in the node is a
    point of its own first: typing, then running, is two entries.

    A run's note comes once the run has ended, so the node may hold other
    code by then: changed while the run went, by the runner or anyone, and
    that change reached the doc first. The run then takes its place where
    the node's code last left the code it ran (:func:`_where_left`):

    - the runner's typing under way that went on past that place is split
      there: what came before is its own entry, before the run, and the rest
      stays under way from the code the run ran, so its entry descends from
      the run's; typing that began there or later is all after the run;
    - an entry filed already whose change left that code there descends from
      the run, which its note names (``childId``), when both descend from
      the same entry;
    - the run descends from the newest entry that holds its code, else the
      newest made before that place."""
    with _held(user_key, project_id) as entry:
        held = _code_in(entry.doc, node_id)
        if held is None:
            raise HistoryError(f"The dataflow has no node {node_id!r}.", 404)
        state = _state(entry)
        sha = _sha(code)
        key = (node_id, _account(by))
        left = None if held == (code or "") else _where_left(entry, state, key, node_id, code or "")
        _typing_before_a_run(entry, state, key, left, code or "", held)
        child = _left_by_an_entry(state, node_id, left)
        parent = _run_parent(state, node_id, sha, left, child)
        doc_id, day, end = dataflow_docs.log_end(entry)
        note = {
            "id": state.next_note(), "node": node_id, "kind": _NOTE_RUN, "parentId": parent,
            "inputs": [str(kind) for kind in inputs or []], "outputs": [str(kind) for kind in outputs or []],
            "startTime": start_time or _now_text(), "endTime": end_time or _now_text(),
            "sha": sha, "chars": len(code or ""),
        }
        if (code or "") != held:
            note["code"] = code or ""
        if child is not None and state.parents.get(child) == parent:
            note["childId"] = child
        return _add(entry, {"kind": RUN, "what": "Run", "by": by, "doc": doc_id, "day": day,
                            "start": end, "end": end, "notes": [note]})


def _where_left(entry, state: _State, key: tuple[str, str], node: str, code: str) -> Optional[tuple]:
    """Where the node *node*'s code last left *code*, as (doc, day, offset)
    in the open doc's log: the newest place the node keeps for it, or the
    runner's typing under way (*key*) does, while the log holds *code* in the
    node there. ``None`` when none is kept: a run of code the node never
    held, or a doc opened again since."""
    sha = _sha(code)
    found = []
    kept = (state.left.get(node) or {}).get(sha)
    if kept is not None:
        found.append(kept)
    typing = state.typing.get(key)
    if typing is not None and sha in typing.left:
        found.append((typing.doc, typing.day, typing.left[sha]))
    found = [place for place in found if place[0] == entry.doc_id]
    if not found:
        return None
    place = max(found, key=lambda place: (place[1], place[2]))
    flow = _dataflows_at(entry.folder(), [place]).get(place)
    return place if _node_code(flow, node) == code else None


def _typing_before_a_run(entry, state: _State, key: tuple[str, str], left: Optional[tuple], code: str,
                         held: str) -> None:
    """The runner's typing under way in the node, as the note of a run of
    *code* finds it, the node holding *held*: a point of its own first when
    it came before the run (it ended before *left*, where the node's code
    last left *code*), under way still when it came after (it began at
    *left* or later), and split at *left* when it went on past it. With no
    such place known, it came after the run when it began from *code* and
    the node holds other code now, else before."""
    typing = state.typing.get(key)
    if typing is None:
        return
    if left is None:
        if typing.parent != _sha(code) or held == code:
            _close(entry, key)
        return
    doc_id, day, at = left
    if (typing.doc, typing.day) != (doc_id, day) or typing.start >= at:
        # It began where the node left the code, or later: a typing is in
        # the newest segment, so a place in another came before it.
        return
    if typing.end <= at:
        _close(entry, key)
        return
    _split_typing(entry, state, key, at, code)


def _split_typing(entry, state: _State, key: tuple[str, str], at: int, code: str, **point) -> Optional[dict]:
    """End the typing under way (*key*) at *at*, where the node held *code*:
    what came before is its point (*point*, the kind and label :func:`_close`
    takes), and the rest stays under way from *code*."""
    typing = state.typing[key]
    rest = _Typing(typing.node, typing.by, typing.sid, typing.doc, typing.day, at, parent=_sha(code))
    rest.end, rest.last = typing.end, typing.last
    rest.left = {digest: offset for digest, offset in typing.left.items() if offset >= at}
    made = _close(entry, key, end=at, code=code, **point)
    state.typing[key] = rest
    _left(state.left.setdefault(typing.node, {}), rest.parent, (typing.doc, typing.day, at), LEFT_KEPT)
    state.retime()
    return made


def _left_by_an_entry(state: _State, node: str, left: Optional[tuple]) -> Optional[int]:
    """The node's entry whose change left its code at *left*: the one whose
    point holds changes from there. A run's point, at the log's end when its
    note came, holds none, though the next change starts where it is."""
    if left is None:
        return None
    for note_id, _digest in reversed(state.notes.get(node) or []):
        place = state.places.get(note_id)
        if place is not None and place[:3] == left and place[2] < place[3]:
            return note_id
    return None


def _run_parent(state: _State, node: str, sha: str, left: Optional[tuple], child: Optional[int]) -> Optional[int]:
    """The entry a run of the code whose digest is *sha* descends from. Placed
    at *left*, its newest entry that holds that code, but *child*, else its
    newest whose point ends at *left* or before; placed at the log's end,
    :meth:`_State.current`'s."""
    if left is None:
        return state.current(node, sha)
    notes = [(note_id, digest) for note_id, digest in state.notes.get(node) or [] if note_id != child]
    same = [note_id for note_id, digest in notes if digest == sha]
    if same:
        return max(same)
    return max((note_id for note_id, _digest in notes if _ends_by(state.places.get(note_id), left)), default=None)


def _ends_by(place: Optional[tuple], left: tuple) -> bool:
    """Whether a point at *place* (doc, day, start, end) ends at *left* (doc,
    day, offset) or before it. A point in another doc's log is older: the
    open doc's log is the newest."""
    if place is None or place[0] != left[0] or not isinstance(place[1], str):
        return True
    return (place[1], place[3]) <= (left[1], left[2])


def note_edit(user_key: str, project_id: str, by: dict, node_id: str, label: str, *,
              code: Optional[str] = None) -> dict:
    """An edit made in the node *node_id*'s body (a Map Editor's), named
    *label*: the point the person's typing in the node would have been, under
    the edit's name, so one action is one entry.

    An edit's note comes once the server holds every change the person's tab
    sent, so their next edits may have reached the doc first. With *code*,
    the code the edit made, it takes its place where the node's code last
    left that code (:func:`_where_left`), as a run's does: the typing under
    way that went on past that place is split there, what came before is the
    edit's point, and the rest stays under way for the next edits' notes."""
    with _held(user_key, project_id) as entry:
        held = _code_in(entry.doc, node_id)
        if held is None:
            raise HistoryError(f"The dataflow has no node {node_id!r}.", 404)
        state = _state(entry)
        key = (node_id, _account(by))
        typing = state.typing.get(key)
        if code is not None and code != held and typing is not None:
            left = _where_left(entry, state, key, node_id, code)
            if left is not None and (typing.doc, typing.day) == left[:2] and typing.start < left[2] < typing.end:
                typing.by = by
                return _split_typing(entry, state, key, left[2], code, kind=EDIT, label=label or "Edit")
        if key not in state.typing:
            doc_id, day, end = dataflow_docs.log_end(entry)
            state.typing[key] = _Typing(node_id, by, None, doc_id, day, end,
                                        parent=(getattr(entry, "codes", None) or {}).get(node_id))
        state.typing[key].by = by
        return _close(entry, key, kind=EDIT, label=label or "Edit")


def saved(user_key: str, project_id: str, by: dict) -> dict:
    """File > Save: a version named Saved, at the log's end."""
    with _held(user_key, project_id) as entry:
        doc_id, day, end = dataflow_docs.log_end(entry)
        return _add(entry, {"kind": SAVED, "what": "Saved", "by": by, "doc": doc_id, "day": day,
                            "start": end, "end": end})


def put_back(user_key: str, project_id: str, point_id: str, by: dict, *, keep: Iterable[str] = (),
             target: Optional[dict] = None, expect: Optional[dict] = None, dry_run: bool = False,
             version: Optional[dict] = None, left: Optional[dict] = None) -> dict:
    """Put the version *point_id* back: one transaction makes the doc hold
    it, but for what :data:`KEPT_BY_A_PUT_BACK` and *keep* name, for every
    tab, and a version named after it, its parent the version put back.
    *target*, given, is the dataflow put back in place of the version's own:
    a plan's Undo puts back the dataflow as the plan's first write found it
    (:func:`dataflow_found_by`). *version*, given, is the point the write
    makes in place of that one: a plan's Undo is a version made from the one
    on the canvas, as any other change is, named after what it did, since
    what it leaves keeps every field the plan did not write as it is now.
    *expect*, given, holds fields of the
    dataflow it puts back only while the doc still holds the value *expect*
    gives each, checked in the write's transaction (``dataflow_docs.write``'s
    *checked*): a plan's Undo puts the goal back only while it reads the
    plan's. *left*, given while it keeps the scenarios, is the dataflow the
    change it takes back left (a plan's last write's): each scenario's
    outcomes list that reads as that change left it, both read as one save
    keeps them on the dataflow now, goes back as *target* holds it
    (:func:`_left_alone`), so a list a plan's connection filled goes back
    empty and one its removal cut goes back whole, and any other list, which
    reads as a pick, or a scenario made since, stays as it is, as does every
    other change to the scenarios.
    Refused, with nothing written (:class:`KeptWouldChange`), when its write
    would change a field it keeps (:func:`_changes_what_it_keeps`), but for
    those lists. ``refused``: the nodes whose code someone changed while it
    was being put back, which keep theirs. ``removed``: the nodes it took
    out, which the tab that asked for it tells the others it removed
    (``presence.noteRemoval``). ``kept``, with *expect*: the fields the doc
    held otherwise, which keep their value. ``outcomes``, when it gives lists
    back: each list its write holds that differs from the one the doc held,
    by scenario id. With *dry_run*, it checks all of that but writes
    nothing: refused as it would be, else the nodes it would take out
    (``removed``)."""
    folder = _folder(user_key, project_id)
    point = next((p for p in _read_points(folder) if p["id"] == point_id and _listed(p)), None)
    if point is None:
        raise HistoryError("This dataflow's history has no such version.", 404)
    if target is None:
        target = dataflow_at(user_key, project_id, point_id)
    if target is None:
        raise HistoryError("This version can no longer be rebuilt.", 409)
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        raise HistoryError("This dataflow has no saved spec.", 404)
    flow = spec.get("dataflow") if isinstance(spec.get("dataflow"), dict) else {}
    back = {node.get("id") for node in target.get("nodes") or [] if isinstance(node, dict)}
    removed = [node.get("id") for node in flow.get("nodes") or []
               if isinstance(node, dict) and node.get("id") not in back]
    kept = doc_mapping.OUTSIDE_THE_DOC | KEPT_BY_A_PUT_BACK | frozenset(keep)
    spec["dataflow"] = {**{name: value for name, value in target.items() if name not in kept},
                        **{name: value for name, value in flow.items() if name in kept}}
    outcomes = _left_alone(flow, left, target) if left is not None and "scenarios" in kept else {}
    if outcomes:
        spec["dataflow"]["scenarios"] = _with_outcomes(spec["dataflow"].get("scenarios"), outcomes)
    changed = _changes_what_it_keeps(flow, spec["dataflow"], kept, outcomes)
    if changed:
        raise KeptWouldChange(changed)
    given = _given_back(flow, spec["dataflow"], outcomes)
    if dry_run:
        return {"refused": [], "removed": removed, **({"outcomes": given} if given else {})}
    checked = {name: value for name, value in (expect or {}).items() if name not in kept}
    if checked:
        # The write's base holds what the doc must still hold for each to land.
        spec.base.setdefault("dataflow", {}).update(copy.deepcopy(checked))
    made = dict(version) if version is not None else {
        "kind": PUT_BACK, "what": "Put back", "restores": point_id, "parent": point_id, "by": by,
    }
    written = dataflow_docs.write(user_key, project_id, spec, dataflow_docs.person(_account(by), "putBack"),
                                  point=made, checked=tuple(checked))
    if not written.wrote:
        with _held(user_key, project_id) as entry:
            doc_id, day, end = dataflow_docs.log_end(entry)
            _add(entry, {**made, "doc": doc_id, "day": day, "start": end, "end": end})
    return {"refused": list(written.refused), "removed": removed if written.wrote else [],
            **({"kept": list(written.kept)} if checked else {}), **({"outcomes": given} if given else {})}


def outcomes_read(flow: dict, on: dict) -> dict:
    """*flow* with each scenario's outcomes list as one save of the dataflow
    *on* keeps it (``scenario_sets.kept_context_outcomes``): on *on*'s
    nodes, in its order, its connections and its scenarios' boxes, the
    scenario's own as *on* holds it, when it does. A node the scenario does
    not feed there drops from the list, a node *on* does not hold among
    them, as each save drops it, and a list left empty takes what the
    scenario feeds there, as each save fills it. A plan's Undo reads each
    list so on both sides of each comparison, on one dataflow: the dataflow
    now (``plans._outside_the_plan``, and its put-back, :func:`_left_alone`),
    or, between two of the plan's writes, the one the later write found
    (``plans._only_the_plan_between``). A list reads alike on both sides when
    one save of the list the plan left gives it there. A save never puts
    back a node it cut, nor adds one to a list that is not empty, so a list
    a series of changes left where no single save of the plan's list would,
    as one a connection to the plan's node, deleted and drawn again, left
    cut, reads otherwise, as a pick does."""
    scenarios = flow.get("scenarios")
    if not isinstance(scenarios, list):
        return flow
    order = [n.get("id") for n in on.get("nodes") or [] if isinstance(n, dict) and isinstance(n.get("id"), str)]
    edges = [e for e in on.get("edges") or [] if isinstance(e, dict)]
    boxes = {s.get("id"): s.get("nodes") for s in on.get("scenarios") or [] if isinstance(s, dict)}
    boxed = {i for nodes in boxes.values() if isinstance(nodes, list) for i in nodes if isinstance(i, str)}
    return {**flow, "scenarios": [
        {**s, "outcomes": scenario_sets.kept_context_outcomes(
            {**s, "nodes": boxes.get(s.get("id"), s.get("nodes"))}, order, edges, boxed)["outcomes"]}
        if isinstance(s, dict) else s for s in scenarios]}


def _left_alone(now: dict, left: dict, target: dict) -> dict:
    """The outcomes lists :func:`put_back` gives back, by scenario id: for
    each scenario *now*, *left* and *target* all hold whose list reads the
    same in *now* and in *left*, the dataflow the change taken back left,
    both read on *now* (:func:`outcomes_read`), so one save of the list
    *left* holds gives the one *now* holds, the list *target* holds. Any
    other list reads as a pick, though a series of changes may have made it
    and no one picked it, and a scenario made since is in no other: they
    stay as they are."""
    def lists(flow: dict) -> dict:
        return {s.get("id"): s.get("outcomes") for s in flow.get("scenarios") or [] if isinstance(s, dict)}

    held, then, found = lists(outcomes_read(now, now)), lists(outcomes_read(left, now)), lists(target)
    return {i: copy.deepcopy(found[i]) if isinstance(found[i], list) else []
            for i in held if i in then and i in found and doc_mapping.same(held[i], then[i])}


def _given_back(now: dict, back: dict, outcomes: dict) -> dict:
    """Of the outcomes lists *outcomes* names, by scenario id, each as the
    write of *back* over *now* holds it (``dataflow_docs._in_sets``) where
    *now* holds another."""
    if not outcomes:
        return {}
    held = {s.get("id"): s.get("outcomes") for s in now.get("scenarios") or [] if isinstance(s, dict)}
    written = dataflow_docs._in_sets({"dataflow": back})["dataflow"]
    return {s.get("id"): copy.deepcopy(s.get("outcomes")) for s in written.get("scenarios") or []
            if isinstance(s, dict) and s.get("id") in outcomes
            and not doc_mapping.same(s.get("outcomes"), held.get(s.get("id"), doc_mapping.MISSING))}


def _with_outcomes(scenarios: object, outcomes: dict) -> object:
    """*scenarios* with each scenario *outcomes* names by id given those
    outcomes; the others, and anything but a list, as they are."""
    if not isinstance(scenarios, list):
        return scenarios
    return [{**s, "outcomes": list(outcomes[s.get("id")])}
            if isinstance(s, dict) and s.get("id") in outcomes else s for s in scenarios]


def _but_outcomes(dataflow: dict, outcomes: dict) -> dict:
    """*dataflow* with the outcomes of each scenario *outcomes* names left out."""
    scenarios = dataflow.get("scenarios")
    if not outcomes or not isinstance(scenarios, list):
        return dataflow
    return {**dataflow, "scenarios": [
        {key: value for key, value in s.items() if key != "outcomes"}
        if isinstance(s, dict) and s.get("id") in outcomes else s for s in scenarios]}


def _changes_what_it_keeps(now: dict, back: dict, kept: frozenset, outcomes: Optional[dict] = None) -> list[str]:
    """The fields *kept* names that writing the dataflow *back* over *now*,
    the dataflow as the doc holds it, would change. A write puts each
    scenario in its set, with its context and outcomes, against the nodes
    and connections it writes (``dataflow_docs._in_sets``), so a scenario
    kept as it is now that names a node *back* does not hold, among its
    nodes, its context or its outcomes, would lose it. Each field is
    compared as a write leaves it, in both, but for the outcomes lists
    *outcomes* gives back (:func:`_left_alone`), which the put-back changes
    on purpose."""
    after = _but_outcomes(dataflow_docs._in_sets({"dataflow": back})["dataflow"], outcomes or {})
    before = _but_outcomes(dataflow_docs._in_sets({"dataflow": now})["dataflow"], outcomes or {})
    return sorted(name for name in kept if not doc_mapping.same(before.get(name, doc_mapping.MISSING),
                                                                after.get(name, doc_mapping.MISSING)))


def write_code(user_key: str, project_id: str, by: dict, node_id: str, *, expect: str, code: str,
               label: str, drop_widgets: Iterable[str] = ()) -> dict:
    """Put *code* in the node *node_id*, only if it still holds *expect*, the
    code the person's put-back, Undo or Redo began from: checked in the same
    transaction (``doc_mapping.apply_dataflow``'s code refusal). The node's
    widgets *drop_widgets* names leave it with that code, in the same write,
    or not at all (``tied``): the widgets an agent's code declared, which its
    Undo takes back with the code. Refused, the node keeps what it holds,
    and :class:`Refused` names who changed it."""
    spec = dataflow_docs.live(user_key, project_id)
    if spec is None:
        raise HistoryError("This dataflow has no saved spec.", 404)

    def node_in(source) -> Optional[dict]:
        flow = source.get("dataflow") if isinstance(source, dict) else None
        return next((node for node in (flow or {}).get("nodes") or []
                     if isinstance(node, dict) and node.get("id") == node_id), None)

    node, base = node_in(spec), node_in(spec.base)
    if node is None or base is None:
        raise HistoryError(f"The dataflow has no node {node_id!r}.", 404)
    if expect == "" and "content" not in base:
        base.pop("content", None)
    else:
        base["content"] = expect
    node["content"] = code
    drop = frozenset(drop_widgets)
    if drop:
        metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
        kept = [widget for widget in metadata.get("widgets") or []
                if not (isinstance(widget, dict) and widget.get("name") in drop)]
        node["metadata"] = {**{key: value for key, value in metadata.items() if key != "widgets"},
                            **({"widgets": kept} if kept else {})}
    written = dataflow_docs.write(
        user_key, project_id, spec, dataflow_docs.person(_account(by), "code"),
        point={"kind": CODE, "what": label or "Code put back", "by": by},
        tied=(node_id,) if drop else (),
    )
    if node_id in written.refused:
        entry = dataflow_docs._open_entry(project_id, user_key)
        state = _kept(entry) if entry is not None else None
        raise Refused(state.authors.get(node_id) if state is not None else None)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Clearing and dropping it
# ---------------------------------------------------------------------------

def clear_before(user_key: str, project_id: str, point_id: str) -> dict:
    """Clear the history before the version *point_id*: the points before it
    go, it is the first, and the logs keep only what the remaining points
    need. Each log they name that holds anything before the first place they
    need in it, the version's own from the version, is written from that
    place on into a doc of its own, from a checkpoint of the dataflow as it
    stood there (:func:`_first_needed`, :func:`_log_from`); the open doc's
    own log, once no remaining point names it, starts again from the
    dataflow as it is now; and every other log no point needs goes, with the
    earlier history set aside. The dataflow stays as it is. Each new file is
    written before the points name it, and an old one goes only once they no
    longer do.

    So a clearing asked again after one that failed once the points named
    their new logs clears what that one left: the open doc's log, which no
    point named any more, starts again, and the log of a change made between,
    the open doc's, is written from that change on. A log, the open doc's
    earlier segments, or the earlier history set aside, that the disk does
    not remove or the log begun again does not leave, stays, so the
    clearing, its points cleared, says so in its own words
    (:class:`HistoryError`), and the next one removes it. Once the points
    are cleared, the open doc's history in memory is read again from them,
    whatever the logs then do."""
    with dataflow_docs._spec_lock(user_key, project_id):
        with _held(user_key, project_id) as entry:
            close_typing(entry)
            # The spec as the doc holds it, so the log that starts again
            # starts where the spec was written from.
            dataflow_docs._flush(entry)
            folder = entry.folder()
            points_ = _read_points(folder)
            index = next((i for i, point in enumerate(points_) if point["id"] == point_id), None)
            if index is None or not _listed(points_[index]):
                raise HistoryError("This dataflow's history has no such version.", 404)
            kept = [dict(point) for point in points_[index:]]
            first = kept[0]
            for doc_id, (day, offset) in _first_needed(kept).items():
                if offset == 0 and dataflow_docs.segments(user_key, project_id, doc_id)[:1] == [day]:
                    continue  # its log begins there
                _log_from(user_key, project_id, kept, doc_id, day, offset)
            ids = {point["id"] for point in kept}
            first["start"] = 0
            first["parent"] = None
            for point in kept[1:]:
                if _listed(point) and point.get("parent") not in ids:
                    point["parent"] = first["id"]
                if point.get("kind") == HEAD and point.get("head") not in ids:
                    point["head"] = first["id"]
            _write_points(user_key, project_id, kept)
            left = []
            try:
                needed = {point.get("doc") for point in kept}
                if entry.doc_id not in needed:
                    try:
                        dataflow_docs.restart_log(entry)
                    except OSError:
                        logger.error("dataflow %s: its doc's log could not begin again as its history was cleared",
                                     project_id, exc_info=True)
                        left.append(f"the earlier segments of the log of doc {entry.doc_id}")
                needed.add(entry.doc_id)
                for other in dataflow_docs.doc_ids_in(folder):
                    if other not in needed:
                        shutil.rmtree(folder / dataflow_docs.LOG_DIR / other, ignore_errors=True)
                # A log the disk refused to remove, whole or in part, stays, and
                # the next clearing takes it on again: no point names it now.
                left += [f"the log of doc {other}" for other in dataflow_docs.doc_ids_in(folder)
                         if other not in needed]
            finally:
                entry.history = None
                _forget(folder)
                _tell(entry)
    try:
        storage.drop_history_aside(user_key, project_id)
        aside_kept = False
    except OSError:
        logger.error("dataflow %s: the earlier history set aside could not be dropped", project_id, exc_info=True)
        aside_kept = True
    if aside_kept or (folder / storage.HISTORY_DIR / storage.IMPORTED_DIR).exists():
        left.append("the earlier history set aside")
    if left:
        logger.error("dataflow %s: its history cleared before %s, but the disk did not remove %s",
                     project_id, point_id, ", ".join(left))
        raise HistoryError("The history before this version is cleared, but part of it could not be removed "
                           "from the disk. Clearing the history again removes it.", 500)
    return {"first": point_id, "versions": sum(1 for point in kept if _listed(point))}


def _first_needed(kept: list[dict]) -> dict[str, tuple[str, int]]:
    """Where the points *kept*, a clearing's (:func:`clear_before`), first
    need each log they name, by its doc, as (day, offset): the version's,
    the first point's, where it stands, the places before it taken as it;
    any other's, the first place a point names in it."""
    first = kept[0]
    needed = {first["doc"]: (first["day"], first["end"])}
    for point in kept[1:]:
        doc_id, day = point.get("doc"), point.get("day")
        if doc_id is None or day is None or doc_id == first["doc"]:
            continue
        place = (day, point.get("start", 0))
        needed[doc_id] = min(needed.get(doc_id, place), place)
    return needed


def _log_from(user_key: str, project_id: str, kept: list[dict], doc_id: str, day: str, offset: int) -> None:
    """Write the log of the doc *doc_id* from *day*'s *offset* on into a doc
    of its own: that day's segment from a checkpoint of the doc rebuilt up to
    there, with the updates after it, and each later day's as it is. Each of
    the points *kept* that names it names the new doc then, at the same
    place, and a place before where the new log begins at its beginning."""
    folder = _folder(user_key, project_id)
    copy_id = uuid.uuid4().hex
    for later in dataflow_docs.segments(user_key, project_id, doc_id):
        if later < day:
            continue
        checkpoint, records = dataflow_docs.segment_in(folder, doc_id, later)
        if later == day:
            checkpoint = dataflow_docs.rebuilt(user_key, project_id, doc_id, day, upto=offset).get_update()
            updates = b"".join(write_message(record) for end, record in records if end > offset)
        else:
            updates = b"".join(write_message(record) for _end, record in records)
        dataflow_docs.write_segment(folder, copy_id, later, checkpoint, updates)
    for point in kept:
        if point.get("doc") != doc_id:
            continue
        point["doc"] = copy_id
        if point.get("day") == day:
            point["start"] = max(0, point.get("start", 0) - offset)
            point["end"] = max(0, point.get("end", 0) - offset)
        elif point.get("day", day) < day:
            point["day"], point["start"], point["end"] = day, 0, 0


def copy_history(from_key: str, from_id: str, to_key: str, to_id: str) -> bool:
    """Give the dataflow *to_id*, the account *to_key*'s new copy of the
    dataflow *from_id*, that dataflow's history: its points, and the logs they
    name, copied as they are, before the copy's doc first opens. What the copy
    carries of the earlier history's sections goes: the points are its
    history. Whether there was a history to copy."""
    source, target = _folder(from_key, from_id), _folder(to_key, to_id)
    copied = _read_points(source)
    if not copied:
        return False
    for doc_id in sorted({point.get("doc") for point in copied if isinstance(point.get("doc"), str)}):
        logs = source / dataflow_docs.LOG_DIR / doc_id
        if logs.is_dir():
            # Who held each client id is the dataflow's own: the copy's doc is built anew.
            shutil.copytree(logs, target / dataflow_docs.LOG_DIR / doc_id, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(client_ids.FILE))
    _write_points(to_key, to_id, copied)
    storage.drop_history_aside(to_key, to_id)
    return True


def drop(user_key: str, project_id: str) -> None:
    """Drop the dataflow's history: the logs only its points needed, the
    earlier history set aside, and then its points. The seeder does, before
    it puts an example back to its shipped copy, which keeps none of the
    history of what it replaces. A drop that leaves any of it on the disk,
    as a file the disk does not remove, says so (:class:`HistoryError`) and
    keeps the points, which name what it left, so the next drop removes
    it."""
    try:
        folder = _folder(user_key, project_id)
    except ValueError:
        return
    if not folder.is_dir():
        return
    entry = dataflow_docs._open_entry(project_id, user_key)
    live = entry.doc_id if entry is not None else dataflow_docs.live_doc_id(folder)
    named = {point.get("doc") for point in _read_points(folder)}
    left = []
    for doc_id in sorted(doc for doc in named if isinstance(doc, str) and doc != live):
        if doc_id in dataflow_docs.doc_ids_in(folder):
            shutil.rmtree(folder / dataflow_docs.LOG_DIR / doc_id, ignore_errors=True)
            if doc_id in dataflow_docs.doc_ids_in(folder):
                left.append(f"the log of doc {doc_id}")
    aside = folder / storage.HISTORY_DIR / storage.IMPORTED_DIR
    with storage.history_lock(user_key, project_id):
        shutil.rmtree(aside, ignore_errors=True)
        if aside.exists():
            left.append("the earlier history set aside")
        if not left:
            try:
                _points_path(folder).unlink(missing_ok=True)
            except OSError:
                logger.error("dataflow %s: its history's points could not be removed", project_id, exc_info=True)
                left.append("its points")
    if entry is not None:
        entry.history = None
    _forget(folder)
    if left:
        logger.error("dataflow %s: its history could not be dropped whole: the disk did not remove %s",
                     project_id, ", ".join(left))
        raise HistoryError("This dataflow's history could not be dropped whole: part of it could not be removed "
                           "from the disk. Dropping it again removes it.", 500)
