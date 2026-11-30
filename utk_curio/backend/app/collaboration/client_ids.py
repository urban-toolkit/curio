"""Who each client id of a dataflow's doc belongs to, kept beside its log.

A Yjs client writes each struct under its client id, at that id's next clock,
and yrs takes a struct at a clock it holds as one it has. So a struct one tab
sends under another's id, at that id's next clock, takes the clock from it:
the server drops the other tab's next keys as held, and lands the one after
where the struct lies. Each client id of a doc is bound once, for the doc's
life, and only its holder moves its clock (``dataflow_docs._at_the_door``):

* the doc's own id, to the server, as the doc attaches, and an agent's
  presence id, to the server, while the doc is open;
* any other, to the person whose socket names it first: in a presence it
  sets, or in a struct of an update the door lets in, a sync answer among
  them. A tab names its id in its presence as its sync starts, or in its
  sync answer when it holds a change from before, and the server binds the
  id before it relays anything that names it, so no other tab sees an id of
  hers unbound;
* an id the doc's state vector holds that no line binds, at attach, to no
  one: one of a doc logged before its bindings were kept, or a line lost.

A person is an account; on the guest account, which every guest signs in to,
a sign-in.

The bindings are kept in :data:`FILE`, in the doc's log folder, a JSON line a
binding: ``{"client": id, "holder": who}``, or ``{"client": id, "gone":
true}`` for one let go. The lines appended since the last sync are synced to
the disk before the log holds a struct they allow (:meth:`Bindings.sync`,
which the doc's appends call first). A line a full disk cuts short as it is
written is taken off again at once, so the next line starts whole; a last
line a crash cut short is dropped as the file is read, and the file written
again without it.

A person holds at most :data:`UNWRITTEN_CAP` bound ids the doc holds no
struct under: each page load names a new one. Past that, the one she named
least recently goes, unless a socket of the doc still names it.
"""

from __future__ import annotations

import errno
import json
import logging
import os
from collections import OrderedDict
from pathlib import Path
from typing import Container, Iterable, Optional

logger = logging.getLogger(__name__)

#: In a doc's log folder: its bindings, a JSON line each.
FILE = "clients.jsonl"
#: The holder of the server's own ids: each doc's own, and an agent's presence.
SERVER = "server"
#: The holder of an id the doc held before a line bound it: no one.
NO_ONE = ""
#: How many bound ids with no struct in the doc a person holds at most.
UNWRITTEN_CAP = 64
#: The file is written again without the lines that went once it holds this
#: many lines more than twice its bindings.
SPARE_LINES = 256

#: The disk sync each line waits for: a name of its own, so a test can see
#: when it comes.
_fsync = os.fsync


def person(identity: Optional[dict], user_id) -> str:
    """Who a socket is, as its bindings name it: its account, or, on the
    guest account, its sign-in (*identity*: ``room_state``'s)."""
    identity = identity or {}
    if identity.get("is_guest") and identity.get("token_session_id") is not None:
        return f"sign-in:{identity['token_session_id']}"
    return f"account:{user_id}"


class Bindings:
    """The bindings of one open doc. Guarded by the doc's lock."""

    def __init__(self) -> None:
        #: Each bound client id, and its holder.
        self.holders: dict[int, str] = {}
        #: The client ids the doc holds structs under.
        self.written: set[int] = set()
        #: Each person's bound ids the doc holds no struct under, the one she
        #: named least recently first, each with the socket that named it last.
        self.unwritten: dict[str, OrderedDict] = {}
        #: The ids bound in memory alone: agents' presence ids.
        self.unkept: set[int] = set()
        #: The file, once the doc has a log.
        self.path: Optional[Path] = None
        self.lines = 0
        self.unsynced = False

    def holder(self, client: int) -> Optional[str]:
        """Who holds *client*: a person, :data:`SERVER` or :data:`NO_ONE`;
        ``None`` for an id no one named yet."""
        return self.holders.get(client)

    def load(self, path: Path, clients: Iterable[int]) -> None:
        """Read the bindings of a doc whose log folder holds *path*, the doc
        holding structs under *clients*: each of them no line binds is no
        one's. A doc with no file starts one; a file a crash cut short is
        written again without the line it cut. Raises ``OSError`` when the
        file cannot be read or written."""
        self.path = path
        self.written = set(clients)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = None
        clean = text is not None
        rows = (text or "").split("\n")
        if rows[-1] == "":
            rows.pop()
        elif text:
            clean = False  # a last line with no end: a crash cut it short
            rows.pop()
        for row in rows:
            try:
                line = json.loads(row)
                client = line["client"]
            except (ValueError, KeyError, TypeError):
                clean = False
                continue
            if not isinstance(client, int):
                clean = False
            elif line.get("gone"):
                self.holders.pop(client, None)
            elif isinstance(line.get("holder"), str) and line["holder"]:
                self.holders[client] = line["holder"]
        self.lines = len(rows)
        for client in self.written:
            self.holders.setdefault(client, NO_ONE)
        for client, holder in self.holders.items():
            if holder not in (SERVER, NO_ONE) and client not in self.written:
                self.unwritten.setdefault(holder, OrderedDict())[client] = None
        if not clean:
            if text is not None:
                logger.warning("the client ids of the doc in %s: a line did not read; it is written again",
                               path.parent)
            self._rewrite()

    def start_file(self, path: Path) -> None:
        """Start the file of a doc whose log begins now, with every binding so
        far, on the disk."""
        self.path = path
        self._rewrite()

    def bind(self, client: int, holder: str, sid: Optional[str] = None, *, keep: bool = True) -> None:
        """Bind *client* to *holder*, named by the socket *sid*; *keep*: in
        the file too, once the doc has one. The line is written before the
        binding holds, so one that cannot be written binds nothing (``OSError``),
        and the file is written again only after (:meth:`_compact`)."""
        if keep:
            self._append({"client": client, "holder": holder})
        else:
            self.unkept.add(client)
        self.holders[client] = holder
        if holder not in (SERVER, NO_ONE) and client not in self.written:
            self.unwritten.setdefault(holder, OrderedDict())[client] = sid
        if keep:
            self._compact()

    def named(self, client: int, sid: str) -> None:
        """The socket *sid* named *client* again (a presence's renewal): the
        one its holder named most recently."""
        names = self.unwritten.get(self.holders.get(client, NO_ONE))
        if names is not None and client in names:
            names.move_to_end(client)
            names[client] = sid

    def wrote(self, client: int) -> None:
        """The doc holds a struct under *client* now."""
        if client in self.written:
            return
        self.written.add(client)
        names = self.unwritten.get(self.holders.get(client, NO_ONE))
        if names is not None:
            names.pop(client, None)

    def room_for(self, holder: str, here: Container[str]) -> bool:
        """Whether *holder* may bind one more id the doc holds no struct under:
        at :data:`UNWRITTEN_CAP`, the one she named least recently goes, unless
        a socket still *here* named it last; when none may go, she may not. Its
        line is written first, so one that cannot be written lets none go
        (``OSError``)."""
        names = self.unwritten.get(holder)
        if names is None or len(names) < UNWRITTEN_CAP:
            return True
        for client, sid in list(names.items()):
            if sid is not None and sid in here:
                continue
            self._append({"client": client, "gone": True})
            self._compact()  # MUTANT: written again before the id leaves memory
            del names[client]
            self.holders.pop(client, None)
            return True
        return False

    def sync(self) -> None:
        """Put the lines appended since the last sync on the disk: before the
        log holds a struct one of them allows."""
        if not self.unsynced or self.path is None:
            return
        with open(self.path, "a", encoding="utf-8") as file:
            _fsync(file.fileno())
        self.unsynced = False

    def _append(self, line: dict) -> None:
        """Add *line* at the file's end, whole or not at all: a write a full
        disk cuts short leaves no part of it, which the next line would join
        and the next read drop with it (``OSError``)."""
        if self.path is None:
            return
        data = memoryview((json.dumps(line, separators=(",", ":")) + "\n").encode("utf-8"))
        # Unbuffered, so what failed is not written again as the file closes.
        with open(self.path, "ab", buffering=0) as file:
            size = file.seek(0, os.SEEK_END)
            try:
                while data:
                    written = file.write(data)
                    if not written:
                        raise OSError(errno.ENOSPC, "the line could not be written whole", str(self.path))
                    data = data[written:]
            except OSError:
                file.truncate(size)
                raise
        self.lines += 1
        self.unsynced = True

    def _compact(self) -> None:
        """Write the file again once it holds :data:`SPARE_LINES` lines more
        than twice its bindings. Called once the binding or the letting go
        that its last line wrote holds in memory too, so the file written
        holds it. A file that cannot be written again loses nothing, its lines
        all appended: the next line tries again."""
        if self.path is None or self.lines <= SPARE_LINES + 2 * len(self.holders):
            return
        try:
            self._rewrite()
        except OSError:
            logger.warning("the client ids of the doc in %s could not be written again; their lines stay",
                           self.path.parent, exc_info=True)

    def _rewrite(self) -> None:
        """Write the file again, every binding but no one's and those kept in
        memory alone a line, on the disk."""
        rows = [{"client": client, "holder": holder} for client, holder in self.holders.items()
                if holder != NO_ONE and client not in self.unkept]
        partial = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            with open(partial, "w", encoding="utf-8") as file:
                file.write("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows))
                file.flush()
                _fsync(file.fileno())
            os.replace(partial, self.path)
        finally:
            if partial.exists():
                partial.unlink()
        _sync_folder(self.path.parent)
        self.lines = len(rows)
        self.unsynced = False


def _sync_folder(folder: Path) -> None:
    """Put a file's new name in *folder* on the disk, where the system can."""
    try:
        handle = os.open(folder, os.O_RDONLY)
    except OSError:
        return  # a system that opens no folder (Windows) keeps the name as it can
    try:
        _fsync(handle)
    except OSError:
        pass  # a file system that syncs no folder keeps the name as it can
    finally:
        os.close(handle)
