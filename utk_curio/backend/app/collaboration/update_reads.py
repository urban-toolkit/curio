"""What a Yjs update carries, read from its own bytes as yrs reads them: the
clocks of each client it holds structs at, what each struct needs the doc to
hold before it lands (its origin, its right origin, the type it is in), and
the clocks of each client it deletes. An update this module does not read as
yrs does, it does not read at all, and the server refuses it.

``pycrdt.get_state`` of an update counts a client only when the update holds
its structs from clock 0, as Yjs's ``encodeStateVectorFromUpdate`` does, so
a tab's update, whose structs start at the tab's next clock, reads as
carrying nothing. This reads the update's lib0 v1 encoding instead, as Yjs's
``readClientsStructRefs`` and ``readDeleteSet`` read it: each struct's
client, clock and length, the ids it names, its content skipped, then the
delete set. A string's length is in UTF-16 code units, as its clocks are.

It reads only what Curio's tabs send: deleted and collected structs, gaps,
strings, values (bytes or lib0's), and the arrays, maps and texts a
dataflow's doc is made of. It does not read an update yrs reads otherwise
than Yjs writes it, or that holds what no tab sends: a shared type of any
other kind (XML, a weak link, a sub-document), an embed, a format, yrs's
move, values as JSON text (yrs reads one more than their count), a clock, a
length, a count or a parent's info of 2**32 or more (yrs reads them as 32
bits), a client id
of 2**53 or more (yrs reads it as 53 bits), one client's structs in two
blocks (yrs sorts them together) or one client twice in the delete set (yrs
keeps the last), and a struct of no length.

``dataflow_docs`` refuses an update that does not read, or that would leave
something waiting for what the doc does not hold (:func:`waits`), and credits
a transaction with what its input carried (``dataflow_docs._its_own``).
"""
from __future__ import annotations

import heapq
from typing import NamedTuple, Optional

#: The bits of a struct's info byte: an origin follows, a right origin
#: follows, a parent's key follows, and the struct's kind.
_ORIGIN = 0x80
_RIGHT_ORIGIN = 0x40
_PARENT_SUB = 0x20
_KIND = 0x1F
#: The kinds of struct that hold no content: a collected one, which the
#: update carries, and a gap in the clocks, which it does not.
_GC = 0
_SKIP = 10
#: The shared types a dataflow's doc is made of: an array, a map, a text.
_TYPES = frozenset({0, 1, 2})
#: yrs reads a clock, a length and a count as 32 bits.
_LIMIT = 2 ** 32
#: yrs reads a client id as 53 bits.
_CLIENTS = 2 ** 53


class UnreadUpdate(ValueError):
    """An update this module cannot read as yrs does."""


class Struct(NamedTuple):
    """One struct of an update, in the update's order."""

    client: int
    #: Its first clock, and the clock past its last.
    clock: int
    end: int
    #: Whether the update carries it: a gap does not.
    held: bool
    #: The ids, ``(client, clock)``, it needs the doc to hold before it
    #: lands: its origin, its right origin, the type it is in.
    needs: tuple


class Read(NamedTuple):
    """An update, read."""

    structs: tuple
    #: The clocks it deletes, each client's as sorted, disjoint spans
    #: ``(first, past the last)``.
    deletes: dict[int, list[tuple[int, int]]]


class Carried(NamedTuple):
    """What an update carries, each client's clocks as sorted, disjoint
    spans ``(first, past the last)``."""

    #: The clocks it holds structs at, collected ones among them.
    structs: dict[int, list[tuple[int, int]]]
    #: The clocks it deletes.
    deletes: dict[int, list[tuple[int, int]]]


class _Reader:
    __slots__ = ("data", "at")

    def __init__(self, data: bytes):
        self.data = data
        self.at = 0

    def byte(self) -> int:
        if self.at >= len(self.data):
            raise UnreadUpdate("the update ends early")
        value = self.data[self.at]
        self.at += 1
        return value

    def var_uint(self) -> int:
        value, shift = 0, 0
        while True:
            byte = self.byte()
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7
            if shift > 63:
                raise UnreadUpdate("a number longer than 64 bits")

    def number(self) -> int:
        """A clock, a length or a count, which yrs reads as 32 bits."""
        value = self.var_uint()
        if value >= _LIMIT:
            raise UnreadUpdate(f"a clock, length or count of {value}, which yrs reads as 32 bits")
        return value

    def var_int(self) -> None:
        """Skip lib0's signed number: a byte while the top bit is set."""
        while self.byte() & 0x80:
            continue

    def skip(self, count: int) -> None:
        if self.at + count > len(self.data):
            raise UnreadUpdate("the update ends early")
        self.at += count

    def var_bytes(self) -> bytes:
        count = self.number()
        start = self.at
        self.skip(count)
        return self.data[start:self.at]

    def client(self) -> int:
        """A client id, which yrs reads as 53 bits."""
        value = self.var_uint()
        if value >= _CLIENTS:
            raise UnreadUpdate(f"a client id of {value}, which yrs reads as 53 bits")
        return value

    def id(self) -> tuple[int, int]:
        """An id: its client, then its clock."""
        return self.client(), self.number()

    def any(self) -> None:
        """Skip one of lib0's values, however nested, with no recursion."""
        levels = [(1, False)]  # values left at each level, and whether a key comes before each
        while levels:
            left, keyed = levels[-1]
            if not left:
                levels.pop()
                continue
            levels[-1] = (left - 1, keyed)
            if keyed:
                self.var_bytes()
            kind = self.byte()
            if kind in (127, 126, 121, 120):  # undefined, null, false, true
                continue
            if kind == 125:  # a number
                self.var_int()
            elif kind == 124:  # a float32
                self.skip(4)
            elif kind in (123, 122):  # a float64, a bigint
                self.skip(8)
            elif kind in (119, 116):  # a string, bytes
                self.var_bytes()
            elif kind == 118:  # an object: its entries, each a key and a value
                levels.append((self.number(), True))
            elif kind == 117:  # an array
                levels.append((self.number(), False))
            else:
                raise UnreadUpdate(f"a value of kind {kind}")


def read(update: bytes) -> Optional[Read]:
    """*update*, a Yjs update in lib0's v1 encoding, read as yrs reads it;
    ``None`` for one this module does not read so."""
    try:
        return _read(_Reader(bytes(update)))
    except (UnreadUpdate, ValueError):
        return None


def carried(update: bytes) -> Optional[Carried]:
    """What *update* carries; ``None`` for one this module does not read."""
    its = read(update)
    return None if its is None else carried_by(its)


def carried_by(its: Read) -> Carried:
    """What the update *its* reads as carries."""
    held: dict[int, list[tuple[int, int]]] = {}
    for struct in its.structs:
        if struct.held:
            held.setdefault(struct.client, []).append((struct.clock, struct.end))
    return Carried(joined(held), its.deletes)


def waits(its: Read, clocks: dict[int, int]) -> Optional[str]:
    """Why the update *its* would leave something waiting in a doc that holds
    each client's clocks before *clocks*, or ``None`` when it lands whole
    now: yrs holds a struct whose client's clocks before it, origin, right
    origin or type it is in the doc does not hold yet, and a deletion of
    what the doc does not hold yet, until a later update brings it.

    A struct may need what the doc holds and what the update's other structs
    bring, in whatever order its blocks come, as yrs takes them: each
    client's structs land in their order, one that needs another client's
    clock waits for that client's to reach it, and what still waits once
    none can move is what yrs would hold. Each struct waits on one need at a
    time, so the walk is near linear in the update's structs."""
    held = dict(clocks)
    queues: dict[int, list[Struct]] = {}
    for struct in its.structs:
        if struct.held:  # a gap brings nothing: what follows it lands only past clocks the doc holds
            queues.setdefault(struct.client, []).append(struct)
    at = dict.fromkeys(queues, 0)
    #: Each client whose next struct waits, with the id it waits for; and, by
    #: the client of that id, each clock waited for, with the waiting client.
    blocked: dict[int, tuple[int, int]] = {}
    waiting: dict[int, list[tuple[int, int]]] = {}
    ready = list(queues)
    while ready:
        client = ready.pop()
        blocked.pop(client, None)
        queue = queues[client]
        while at[client] < len(queue):
            struct = queue[at[client]]
            if struct.clock > held.get(client, 0):
                return (f"its structs of client {client} start at clock {struct.clock}, "
                        f"past the {held.get(client, 0)} the doc holds")
            need = next(((other, clock) for other, clock in struct.needs if clock >= held.get(other, 0)), None)
            if need is not None:
                blocked[client] = need
                heapq.heappush(waiting.setdefault(need[0], []), (need[1], client))
                break
            at[client] += 1
            if struct.end > held.get(client, 0):
                held[client] = struct.end
                woken = waiting.get(client)
                while woken and woken[0][0] < held[client]:
                    ready.append(heapq.heappop(woken)[1])
    if blocked:
        client, (other, clock) = next(iter(blocked.items()))
        return f"a struct of client {client} needs {other}:{clock}, which neither the doc nor the update holds"
    for client, spans in its.deletes.items():
        if spans and spans[-1][1] > held.get(client, 0):
            return f"it deletes clocks of client {client} up to {spans[-1][1]}, past the {held.get(client, 0)} held"
    return None


def _read(reader: _Reader) -> Read:
    structs: list[Struct] = []
    clients: set[int] = set()
    for _ in range(reader.number()):
        count = reader.number()
        client = reader.client()
        if client in clients:
            raise UnreadUpdate(f"the structs of client {client} in two blocks, which yrs sorts together")
        clients.add(client)
        clock = reader.number()
        for _ in range(count):
            info = reader.byte()
            kind = info & _KIND
            needs: list[tuple[int, int]] = []
            if kind in (_GC, _SKIP):
                length = reader.number()
            else:
                if info & _ORIGIN:
                    needs.append(reader.id())
                if info & _RIGHT_ORIGIN:
                    needs.append(reader.id())
                if not info & (_ORIGIN | _RIGHT_ORIGIN):
                    if reader.number() == 1:
                        reader.var_bytes()  # the name of the root type it is in
                    else:
                        needs.append(reader.id())  # the type it is in
                    if info & _PARENT_SUB:
                        reader.var_bytes()
                length = _content_length(reader, kind)
            end = clock + length
            if not length:
                raise UnreadUpdate("a struct of no length, which no tab sends")
            if end >= _LIMIT:
                raise UnreadUpdate(f"a struct ending at clock {end}, which yrs reads as 32 bits")
            structs.append(Struct(client, clock, end, kind != _SKIP, tuple(needs)))
            clock = end
    deletes: dict[int, list[tuple[int, int]]] = {}
    for _ in range(reader.number()):
        client = reader.client()
        if client in deletes:
            raise UnreadUpdate(f"client {client} twice in the delete set, whose last yrs keeps alone")
        spans = deletes[client] = []
        for _ in range(reader.number()):
            start = reader.number()
            end = start + reader.number()
            if end >= _LIMIT:
                raise UnreadUpdate(f"a deletion ending at clock {end}, which yrs reads as 32 bits")
            spans.append((start, end))
    return Read(tuple(structs), joined(deletes))


def _content_length(reader: _Reader, kind: int) -> int:
    """Skip a struct's content of *kind*; its length in clocks. Only the
    kinds Curio's tabs send read."""
    if kind == 1:  # deleted
        return reader.number()
    if kind == 3:  # bytes
        reader.var_bytes()
        return 1
    if kind == 4:  # a string, as long as its UTF-16 code units
        return len(reader.var_bytes().decode("utf-8").encode("utf-16-le")) // 2
    if kind == 7:  # a shared type: only an array, a map or a text
        ref = reader.number()
        if ref not in _TYPES:
            raise UnreadUpdate(f"a shared type of kind {ref}")
        return 1
    if kind == 8:  # values
        count = reader.number()
        for _ in range(count):
            reader.any()
        return count
    raise UnreadUpdate(f"a struct of kind {kind}")


def joined(spans: dict[int, list[tuple[int, int]]]) -> dict[int, list[tuple[int, int]]]:
    """Each client's spans sorted, and those that touch or overlap joined."""
    out: dict[int, list[tuple[int, int]]] = {}
    for client, held in spans.items():
        together: list[tuple[int, int]] = []
        for start, end in sorted(held):
            if together and start <= together[-1][1]:
                together[-1] = (together[-1][0], max(together[-1][1], end))
            else:
                together.append((start, end))
        if together:
            out[client] = together
    return out


def covers(spans: dict[int, list[tuple[int, int]]], client: int, start: int, end: int) -> bool:
    """Whether *spans* (:class:`Carried`'s) hold each of *client*'s clocks
    from *start* to before *end*."""
    return any(first <= start and end <= last for first, last in spans.get(client, ()))
