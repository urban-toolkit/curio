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
bits), a client id of 2**53 or more (yrs reads it as 53 bits), one client's
structs in two blocks (yrs sorts them together) or one client twice in the
delete set (yrs keeps the last), and a struct of no length.

Nor does it read a value nested more than :data:`VALUE_DEPTH` levels deep,
which no tab writes: Curio's tabs write each value as JSON text in a string,
nested not at all. Nor a struct whose origin is its right origin, which no
tab writes either. A doc's own update, as the doc's door keeps what it holds,
it reads leniently (:func:`read`'s *lenient*): what it can, every kind yrs
writes among it.

``dataflow_docs`` refuses an update that does not read, or that would leave
something waiting for what the doc does not hold (:func:`waits`), and credits
a transaction with what its input carried (``dataflow_docs._its_own``). What
the doc's door keeps of the structs a doc holds is a :class:`Shape`, by which
:func:`waits` also refuses what yrs would take otherwise than as it is
written, or what the doc's layout never holds: a struct whose parent names an
item that holds a string, values or bytes (yrs lands what comes before it,
then raises), a deletion that starts or ends on the second half of a
surrogate pair (yrs splits there wrongly, and the deleting client's later
clocks no longer land), and a struct nested in shared types more than
:data:`TYPE_DEPTH` deep.
"""
from __future__ import annotations

import bisect
import heapq
import re
from array import array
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
#: The shared types yrs writes and reads, Curio's and those it never sends:
#: XML (an element, which a name follows, a fragment, a hook, a text), a
#: document, and the type yrs leaves undefined.
_ALL_TYPES = frozenset({0, 1, 2, 3, 4, 5, 6, 9, 15})
_XML_ELEMENT = 3
#: The kinds of struct that hold content and no type: bytes, a string, values.
_CONTENTS = frozenset({3, 4, 8})
#: yrs reads a clock, a length and a count as 32 bits.
_LIMIT = 2 ** 32
#: yrs reads a client id as 53 bits.
_CLIENTS = 2 ** 53
#: The deepest a value may nest: arrays and objects within one another.
VALUE_DEPTH = 100
#: The deepest a struct may lie in the doc's shared types, a root type
#: counted as one: the layout puts a node in a root map, its code, metadata,
#: widgets and agents' selections in the node, a widget in the widgets and
#: its fields in the widget, an agent's selection in the selections as one
#: text however many values it holds, a text's characters in the text, a few
#: deep (the shipped dataflows' items four deep at most).
TYPE_DEPTH = 16
#: The id a :class:`Shape` names a root type by, as the type a struct is in.
_ROOT = (-1, -1)
#: A character past the Basic Multilingual Plane: two UTF-16 code units, a
#: surrogate pair.
_PAIRED = re.compile("[\U00010000-\U0010FFFF]")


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
    #: The id of the type it is in, when it names one, rather than taking
    #: its origin's.
    parent: Optional[tuple] = None
    #: Whether it holds a string, values or bytes: no type, so no struct may
    #: name it as the type it is in.
    content: bool = False
    #: The clocks of the second halves of the surrogate pairs its string
    #: holds.
    seconds: tuple = ()
    #: Its origin and its right origin, when it names them.
    origin: Optional[tuple] = None
    right: Optional[tuple] = None
    #: Whether the type it is in is a root type, which it names.
    root: bool = False
    #: Whether it is a shared type, which other structs may be in.
    shared: bool = False


class Read(NamedTuple):
    """An update, read."""

    structs: tuple
    #: The clocks it deletes, each client's as sorted, disjoint spans
    #: ``(first, past the last)``.
    deletes: dict[int, list[tuple[int, int]]]
    #: Each client's clocks where a range of its delete set, as written,
    #: starts or ends.
    cuts: Optional[dict] = None
    #: Whether it was read to its end: a lenient read keeps what it read
    #: before a struct it could not.
    whole: bool = True


class Carried(NamedTuple):
    """What an update carries, each client's clocks as sorted, disjoint
    spans ``(first, past the last)``."""

    #: The clocks it holds structs at, collected ones among them.
    structs: dict[int, list[tuple[int, int]]]
    #: The clocks it deletes.
    deletes: dict[int, list[tuple[int, int]]]


class _Reader:
    __slots__ = ("data", "at", "lenient")

    def __init__(self, data: bytes, lenient: bool = False):
        self.data = data
        self.at = 0
        self.lenient = lenient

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
        """Skip one of lib0's values, with no recursion; one nested more
        than :data:`VALUE_DEPTH` levels deep does not read, but leniently."""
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
            elif kind in (118, 117):  # an object (its entries, each a key and a value), an array
                if len(levels) > VALUE_DEPTH and not self.lenient:
                    raise UnreadUpdate(f"a value nested more than {VALUE_DEPTH} levels deep, which no tab writes")
                levels.append((self.number(), kind == 118))
            else:
                raise UnreadUpdate(f"a value of kind {kind}")


def read(update: bytes, *, lenient: bool = False) -> Optional[Read]:
    """*update*, a Yjs update in lib0's v1 encoding, read as yrs reads it;
    ``None`` for one this module does not read so. With *lenient*, for a
    doc's own update: every kind yrs writes reads, values of any depth, and
    what reads before a struct that does not (``Read.whole`` false)."""
    try:
        return _read(_Reader(bytes(update), lenient))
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


class Shape:
    """What a doc's door keeps of the structs the doc holds, from the updates
    it read (:meth:`take`), each client's: the clocks of the items that hold
    a string, values or bytes, which no struct may name as the type it is
    in; the clocks of the second halves of the surrogate pairs its strings
    hold, where no deletion may start or end; the type each item is in, by
    which a struct that names its origin is placed; and how deep each type
    lies. A deletion takes out what it deletes but the type each deleted
    item is in: yrs keeps a deleted string as a length, and places an item
    by its origin when that origin is a deleted item of a type that lives.
    A deleted type takes out everything in it, its types' contents too:
    yrs collects them, and lands as collected a struct in a deleted type or
    after an item it collected, of which the shape then keeps nothing. So
    its size follows the doc's own, each run of clocks in arrays of 32-bit
    clocks, with no Python object of its own. With *under*, what is not
    kept here is read from that shape: an update's own, placed over the
    doc's."""

    __slots__ = ("contents", "seconds", "places", "inside", "types", "depths", "under")

    def __init__(self, under: Optional[Shape] = None) -> None:
        self.contents: dict[int, _Runs] = {}
        self.seconds: dict[int, array] = {}
        #: Each client's runs of the items it made, with the id of the type
        #: they are in (:data:`_ROOT` for a root type).
        self.places: dict[int, _Places] = {}
        #: The same runs by the type they are in, each client's, a root
        #: type's left out: what a deleted type takes out.
        self.inside: dict[tuple[int, int], dict[int, _Runs]] = {}
        #: Each client's clocks of its types, and how deep each lies.
        self.types: dict[int, array] = {}
        self.depths: dict[tuple[int, int], int] = {}
        self.under = under

    def take(self, its: Read) -> None:
        """Keep what the update *its* brings, then take out what it deletes."""
        self.add(its)
        self.drop(its.deletes)

    def took(self, update: bytes) -> bool:
        """Keep what *update*, a doc's own, brings, read leniently; whether
        it read to its end."""
        its = read(update, lenient=True)
        if its is None:
            return False
        self.take(its)
        return its.whole

    def took_deletions(self, delete_set: bytes) -> None:
        """Take out what a transaction of the doc deleted, by its delete set
        as yrs encodes it (pycrdt's ``TransactionEvent.delete_set``): what
        the updates the door let in delete, and what yrs deleted as it took
        them in, which their deletions do not name (a value set at a key
        another tab's value took among it)."""
        deletes: dict[int, list[tuple[int, int]]] = {}
        try:
            _read_deletes(_Reader(bytes(delete_set), lenient=True), deletes, {})
        except (UnreadUpdate, ValueError):
            # yrs wrote it: what read before the end is what it deleted.
            pass
        self.drop(joined(deletes))

    def add(self, its: Read, held: Optional[dict[int, int]] = None) -> None:
        """Keep each struct of the update *its*, in an order yrs lands them in.
        With *held*, each client's clock the doc holds its structs before,
        only what lies from there on: yrs takes in nothing it holds already
        (a tab's held updates, merged, carry some), and of a struct that
        starts before its client's clock only the part from there."""
        if held is not None:
            its = _taken_in(its, held)
        first: dict[int, int] = {}
        for struct in its.structs:
            first.setdefault(struct.client, struct.clock)
        landed, _why = _landing(its, first, _LIMIT, self, indexing=True)
        if len(landed) < sum(struct.held for struct in its.structs):
            seen = {(struct.client, struct.clock) for struct in landed}
            for struct in its.structs:
                if struct.held and (struct.client, struct.clock) not in seen:
                    self.land(struct)

    def land(self, struct: Struct) -> Optional[int]:
        """Keep *struct*, landed; how deep it lies, or ``None`` when it lies
        in no type the shape holds: in a deleted type or after an item yrs
        collected, so yrs collects it as it lands, and the shape keeps
        nothing of it."""
        container = self._container(struct)
        depth = None if container is None else self.depth_in(container)
        if depth is None:
            return None
        if struct.content:
            _runs_of(self.contents, struct.client).add(struct.clock, struct.end)
        if struct.seconds:
            _add_clocks(self.seconds, struct.client, struct.seconds)
        places = self.places.get(struct.client)
        if places is None:
            places = self.places[struct.client] = _Places()
        places.add(struct.clock, struct.end, container)
        if container != _ROOT:
            _runs_of(self.inside.setdefault(container, {}), struct.client).add(struct.clock, struct.end)
        if struct.shared:
            _add_clocks(self.types, struct.client, (struct.clock,))
            self.depths[(struct.client, struct.clock)] = depth + 1
        return depth + 1

    def drop(self, deletes: dict[int, list[tuple[int, int]]]) -> None:
        """Take out what *deletes* deletes, but the type each deleted item is
        in, and everything in each type it deletes, which yrs collects."""
        deleted: list[tuple[int, int]] = []
        for client, spans in deletes.items():
            for start, end in spans:
                _cut_clocks(self.seconds, client, start, end)
                _cut_runs(self.contents.get(client), start, end)
                deleted += _cut_types(self.types, client, start, end)
        while deleted:  # no recursion: a doc may hold types nested deep from before the door
            kind = deleted.pop()
            self.depths.pop(kind, None)
            for client, runs in self.inside.pop(kind, {}).items():
                places = self.places.get(client)
                for start, end in runs:
                    if places is not None:
                        places.cut(start, end)
                    _cut_clocks(self.seconds, client, start, end)
                    _cut_runs(self.contents.get(client), start, end)
                    deleted += _cut_types(self.types, client, start, end)

    def _container(self, struct: Struct) -> Optional[tuple]:
        if struct.root:
            return _ROOT
        if struct.parent is not None:
            return struct.parent
        for side in (struct.origin, struct.right):
            if side is not None:
                found = self.container_at(*side)
                if found is not None:
                    return found
        return None

    def container_at(self, client: int, clock: int) -> Optional[tuple]:
        """The id of the type the item at *client*'s *clock* is in."""
        places = self.places.get(client)
        found = places.at(clock) if places is not None else None
        if found is None and self.under is not None:
            return self.under.container_at(client, clock)
        return found

    def depth_in(self, container: tuple) -> Optional[int]:
        """How deep the type *container* lies: a root type one less than its
        items, ``0``; ``None`` for one not kept, a deleted one."""
        if container == _ROOT:
            return 0
        found = self.depths.get(container)
        if found is None and self.under is not None:
            return self.under.depth_in(container)
        return found

    def holds_content(self, client: int, clock: int) -> bool:
        """Whether the item at *client*'s *clock* holds a string, values or
        bytes."""
        runs = self.contents.get(client)
        return runs is not None and runs.holds(clock)

    def second(self, client: int, clock: int) -> bool:
        """Whether *client*'s *clock* is the second half of a surrogate pair."""
        clocks = self.seconds.get(client)
        at = bisect.bisect_left(clocks, clock) if clocks else 0
        return bool(clocks) and at < len(clocks) and clocks[at] == clock

    def size(self) -> int:
        """How many entries it keeps: runs, clocks and depths."""
        return (sum(map(len, self.contents.values())) + sum(map(len, self.seconds.values()))
                + sum(map(len, self.places.values()))
                + sum(len(runs) for clients in self.inside.values() for runs in clients.values())
                + sum(map(len, self.types.values())) + len(self.depths))


class _Runs:
    """Sorted, disjoint runs of one client's clocks, each from a first clock
    to before a last, in two arrays of 32-bit clocks."""

    __slots__ = ("starts", "ends")

    def __init__(self) -> None:
        self.starts, self.ends = array("I"), array("I")

    def __len__(self) -> int:
        return len(self.starts)

    def __iter__(self):
        return zip(self.starts, self.ends)

    def holds(self, clock: int) -> bool:
        at = bisect.bisect_right(self.starts, clock) - 1
        return at >= 0 and clock < self.ends[at]

    def add(self, start: int, end: int) -> None:
        """Add the clocks from *start* to before *end*, joining the runs they
        touch."""
        starts, ends = self.starts, self.ends
        at = bisect.bisect_left(starts, start)
        if at and ends[at - 1] >= start:
            at -= 1
            start, end = starts[at], max(end, ends[at])
            del starts[at], ends[at]
        while at < len(starts) and starts[at] <= end:
            end = max(end, ends[at])
            del starts[at], ends[at]
        starts.insert(at, start)
        ends.insert(at, end)

    def cut(self, start: int, end: int) -> None:
        """Take the clocks from *start* to before *end* out."""
        starts, ends = self.starts, self.ends
        at = max(bisect.bisect_right(starts, start) - 1, 0)
        while at < len(starts) and starts[at] < end:
            first, past = starts[at], ends[at]
            if past <= start:
                at += 1
            elif first < start and past > end:  # the cut lies inside the run
                ends[at] = start
                starts.insert(at + 1, end)
                ends.insert(at + 1, past)
                return
            elif first < start:
                ends[at] = start
                at += 1
            elif past > end:
                starts[at] = end
                return
            else:
                del starts[at], ends[at]


def _runs_of(runs: dict[int, _Runs], client: int) -> _Runs:
    found = runs.get(client)
    if found is None:
        found = runs[client] = _Runs()
    return found


def _cut_runs(runs: Optional[_Runs], start: int, end: int) -> None:
    if runs is not None:
        runs.cut(start, end)


#: The client a place names for a root type, which no client id reaches.
_ROOT_OWNER = 2 ** 64 - 1


class _Places:
    """One client's places: sorted, disjoint runs of the items it made, each
    with the id of the type they are in, in arrays: the runs' 32-bit clocks
    and the type's client (64 bits) and clock."""

    __slots__ = ("starts", "ends", "owners", "kinds")

    def __init__(self) -> None:
        self.starts, self.ends = array("I"), array("I")
        self.owners, self.kinds = array("Q"), array("I")

    def __len__(self) -> int:
        return len(self.starts)

    def at(self, clock: int) -> Optional[tuple]:
        """The id of the type the item at *clock* is in, or ``None``."""
        at = bisect.bisect_right(self.starts, clock) - 1
        if at < 0 or clock >= self.ends[at]:
            return None
        return _ROOT if self.owners[at] == _ROOT_OWNER else (self.owners[at], self.kinds[at])

    def add(self, start: int, end: int, container: tuple) -> None:
        """Add the clocks from *start* to before *end*, in the type
        *container*, joined to the runs they touch in the same type."""
        owner, kind = (_ROOT_OWNER, 0) if container == _ROOT else container
        starts, ends, owners, kinds = self.starts, self.ends, self.owners, self.kinds
        at = bisect.bisect_right(starts, start) - 1
        if at >= 0 and end <= ends[at]:
            return  # kept already
        if at >= 0 and ends[at] == start and owners[at] == owner and kinds[at] == kind:
            ends[at] = end
        else:
            at += 1
            starts.insert(at, start)
            ends.insert(at, end)
            owners.insert(at, owner)
            kinds.insert(at, kind)
        after = at + 1
        if after < len(starts) and starts[after] == ends[at] and owners[after] == owner and kinds[after] == kind:
            ends[at] = ends[after]
            del starts[after], ends[after], owners[after], kinds[after]

    def cut(self, start: int, end: int) -> None:
        """Take the clocks from *start* to before *end* out."""
        starts, ends, owners, kinds = self.starts, self.ends, self.owners, self.kinds
        at = max(bisect.bisect_right(starts, start) - 1, 0)
        while at < len(starts) and starts[at] < end:
            first, past = starts[at], ends[at]
            if past <= start:
                at += 1
            elif first < start and past > end:  # the cut lies inside the run
                ends[at] = start
                starts.insert(at + 1, end)
                ends.insert(at + 1, past)
                owners.insert(at + 1, owners[at])
                kinds.insert(at + 1, kinds[at])
                return
            elif first < start:
                ends[at] = start
                at += 1
            elif past > end:
                starts[at] = end
                return
            else:
                del starts[at], ends[at], owners[at], kinds[at]


def _taken_in(its: Read, clocks: dict[int, int]) -> Read:
    """The update *its* as yrs takes it in on a doc that holds each client's
    clocks before *clocks*: nothing of a struct the doc holds already, and
    of one that starts before its client's clock only the part from there,
    which yrs puts after the doc's own item at the clock before, in that
    item's type, whatever the struct names."""
    return its._replace(structs=tuple(_past(struct, clocks.get(struct.client, 0)) for struct in its.structs
                                      if struct.end > clocks.get(struct.client, 0)))


def _past(struct: Struct, clock: int) -> Struct:
    """The part of *struct* from *clock* on, as yrs takes it in: all of it,
    when it starts there or later."""
    if struct.clock >= clock:
        return struct
    return struct._replace(clock=clock, seconds=tuple(second for second in struct.seconds if second >= clock),
                           origin=(struct.client, clock - 1), parent=None, root=False,
                           needs=((struct.client, clock - 1), *struct.needs))


def _cut_types(types: dict[int, array], client: int, start: int, end: int) -> list[tuple[int, int]]:
    """Take *client*'s types from *start* to before *end* out of *types*; their ids."""
    held = types.get(client)
    if not held:
        return []
    first, past = bisect.bisect_left(held, start), bisect.bisect_left(held, end)
    ids = [(client, clock) for clock in held[first:past]]
    del held[first:past]
    return ids


def _add_clocks(kept: dict[int, array], client: int, clocks: tuple) -> None:
    """Add *clocks*, in order, to *client*'s sorted clocks."""
    held = kept.setdefault(client, array("I"))
    if not held or clocks[0] > held[-1]:
        held.extend(clocks)
        return
    for clock in clocks:
        at = bisect.bisect_left(held, clock)
        if at == len(held) or held[at] != clock:
            held.insert(at, clock)


def _cut_clocks(kept: dict[int, array], client: int, start: int, end: int) -> None:
    """Take *client*'s clocks from *start* to before *end* out of *kept*."""
    held = kept.get(client)
    if held:
        first, past = bisect.bisect_left(held, start), bisect.bisect_left(held, end)
        if first < past:
            del held[first:past]


def _taken_otherwise(its: Read, shape: Optional[Shape], clocks: dict[int, int]) -> Optional[str]:
    """Why yrs would take the update *its* otherwise than as it is written,
    on a doc whose structs *shape* keeps and that holds each client's clocks
    before *clocks*, or ``None``: a struct that names as the type it is in
    an item holding a string, values or bytes (yrs lands what comes before
    it, then raises); a struct whose right origin is the second half of a
    surrogate pair, or whose origin is the first, and a range of its
    deletions that starts or ends on a second half (yrs cuts the pair there
    wrongly, and the pair's client's later clocks no longer land); or a
    struct that starts before its client's clock and goes on from there with
    the second half of a pair of its own (yrs takes none of it, so what
    follows it would wait)."""
    own = Shape()
    for struct in its.structs:
        if struct.content:
            _runs_of(own.contents, struct.client).add(struct.clock, struct.end)
        if struct.seconds:
            _add_clocks(own.seconds, struct.client, struct.seconds)
    shapes = (own,) if shape is None else (own, shape)
    for struct in its.structs:
        if struct.parent is not None and any(kept.holds_content(*struct.parent) for kept in shapes):
            return (f"a struct of client {struct.client} names {struct.parent[0]}:{struct.parent[1]} as the type "
                    "it is in, which holds no type")
        if struct.right is not None and any(kept.second(*struct.right) for kept in shapes):
            return (f"a struct of client {struct.client} names {struct.right[0]}:{struct.right[1]}, the second half "
                    "of a surrogate pair, as its right origin")
        if struct.origin is not None and any(kept.second(struct.origin[0], struct.origin[1] + 1) for kept in shapes):
            return (f"a struct of client {struct.client} names {struct.origin[0]}:{struct.origin[1]}, the first half "
                    "of a surrogate pair, as its origin")
        start = clocks.get(struct.client, 0)
        if struct.clock < start < struct.end and start in struct.seconds:
            return (f"a struct of client {struct.client} goes on past its clock {start} from the second half of a "
                    "surrogate pair of its own")
    for client, cuts in (its.cuts or {}).items():
        for clock in sorted(cuts):
            if any(kept.second(client, clock) for kept in shapes):
                return f"it deletes from or to {client}:{clock}, the second half of a surrogate pair"
    return None


def _landing(its: Read, held: dict[int, int], default: int, places: Optional[Shape],
             indexing: bool = False) -> tuple[list[Struct], Optional[str]]:
    """The structs of the update *its* in an order yrs could land them in,
    each after what it needs, on a doc that holds each client's clocks before
    *held* (*default* for a client it does not name), and why a struct would
    wait, or ``None``. With *places*, each struct as it lands is placed there
    (:meth:`Shape.land`), and one nested past :data:`TYPE_DEPTH` is a reason.
    *indexing*, for an update a doc took: a gap is no reason.

    A struct may need what the update's other structs bring, in whatever
    order its blocks come, as yrs takes them: each client's structs land in
    their order, one that needs another client's clock waits for that
    client's to reach it, and what still waits once none can move is what
    yrs would hold. Each struct waits on one need at a time, so the walk is
    near linear in the update's structs."""
    held = dict(held)
    queues: dict[int, list[Struct]] = {}
    for struct in its.structs:
        if struct.held:  # a gap brings nothing: what follows it lands only past clocks the doc holds
            queues.setdefault(struct.client, []).append(struct)
    at = dict.fromkeys(queues, 0)
    #: Each client whose next struct waits, with the id it waits for; and, by
    #: the client of that id, each clock waited for, with the waiting client.
    blocked: dict[int, tuple[int, int]] = {}
    waiting: dict[int, list[tuple[int, int]]] = {}
    landed: list[Struct] = []
    ready = list(queues)
    while ready:
        client = ready.pop()
        blocked.pop(client, None)
        queue = queues[client]
        while at[client] < len(queue):
            struct = queue[at[client]]
            if struct.clock > held.get(client, default):
                if not indexing:
                    return landed, (f"its structs of client {client} start at clock {struct.clock}, "
                                    f"past the {held.get(client, default)} the doc holds")
                held[client] = struct.clock
            need = next(((other, clock) for other, clock in struct.needs if clock >= held.get(other, default)), None)
            if need is not None:
                blocked[client] = need
                heapq.heappush(waiting.setdefault(need[0], []), (need[1], client))
                break
            at[client] += 1
            landed.append(struct)
            # A collected struct is in no type and holds nothing a shape keeps.
            depth = places.land(struct) if places is not None and (struct.root or struct.needs) else None
            if depth is not None and depth > TYPE_DEPTH and not indexing:
                return landed, (f"a struct of client {client} would lie {depth} shared types deep, past the "
                                f"{TYPE_DEPTH} the doc's layout keeps within")
            if struct.end > held.get(client, default):
                held[client] = struct.end
                woken = waiting.get(client)
                while woken and woken[0][0] < held[client]:
                    ready.append(heapq.heappop(woken)[1])
    if blocked:
        client, (other, clock) = next(iter(blocked.items()))
        return landed, f"a struct of client {client} needs {other}:{clock}, which neither the doc nor the update holds"
    return landed, None


def waits(its: Read, clocks: dict[int, int], shape: Optional[Shape] = None) -> Optional[str]:
    """Why the update *its* would leave something waiting in a doc that holds
    each client's clocks before *clocks*, or ``None`` when it lands whole
    now: yrs holds a struct whose client's clocks before it, origin, right
    origin or type it is in the doc does not hold yet, and a deletion of
    what the doc does not hold yet, until a later update brings it. With
    *shape*, what the doc's door keeps of its structs, also why yrs would
    take it otherwise than as it is written (:func:`_taken_otherwise`), and
    a struct that would lie more than :data:`TYPE_DEPTH` shared types deep,
    which the doc's layout never holds (:func:`_landing`)."""
    otherwise = _taken_otherwise(its, shape, clocks)
    if otherwise is not None:
        return otherwise
    _landed, why = _landing(_taken_in(its, clocks), clocks, 0, Shape(under=shape))
    if why is not None:
        return why
    after = dict(clocks)  # each client's clocks once the update landed whole
    for struct in its.structs:
        if struct.held and struct.end > after.get(struct.client, 0):
            after[struct.client] = struct.end
    for client, spans in its.deletes.items():
        if spans and spans[-1][1] > after.get(client, 0):
            return f"it deletes clocks of client {client} up to {spans[-1][1]}, past the {after.get(client, 0)} held"
    return None


def _read(reader: _Reader) -> Read:
    structs: list[Struct] = []
    deletes: dict[int, list[tuple[int, int]]] = {}
    cuts: dict[int, set[int]] = {}
    try:
        _read_structs(reader, structs)
        _read_deletes(reader, deletes, cuts)
    except (UnreadUpdate, ValueError):
        if not reader.lenient:
            raise
        return Read(tuple(structs), joined(deletes), cuts, False)
    return Read(tuple(structs), joined(deletes), cuts)


def _read_structs(reader: _Reader, structs: list[Struct]) -> None:
    clients: set[int] = set()
    for _ in range(reader.number()):
        count = reader.number()
        client = reader.client()
        if client in clients and not reader.lenient:
            raise UnreadUpdate(f"the structs of client {client} in two blocks, which yrs sorts together")
        clients.add(client)
        clock = reader.number()
        for _ in range(count):
            struct = _struct(reader, client, clock)
            structs.append(struct)
            clock = struct.end


def _struct(reader: _Reader, client: int, clock: int) -> Struct:
    """The struct of *client* at *clock* the reader is at."""
    info = reader.byte()
    kind = info & _KIND
    needs: list[tuple[int, int]] = []
    origin = right = parent = None
    root, seconds, shared = False, (), False
    if kind in (_GC, _SKIP):
        length = reader.number()
    else:
        if info & _ORIGIN:
            origin = reader.id()
            needs.append(origin)
        if info & _RIGHT_ORIGIN:
            right = reader.id()
            needs.append(right)
            if right == origin and not reader.lenient:
                raise UnreadUpdate("a struct whose origin is its right origin, which no tab writes")
        if not info & (_ORIGIN | _RIGHT_ORIGIN):
            if reader.number() == 1:
                reader.var_bytes()  # the name of the root type it is in
                root = True
            else:
                parent = reader.id()  # the type it is in
                needs.append(parent)
            if info & _PARENT_SUB:
                reader.var_bytes()
        length, seconds, shared = _content(reader, kind, clock)
    end = clock + length
    if not length and not reader.lenient:
        raise UnreadUpdate("a struct of no length, which no tab sends")
    if end >= _LIMIT:
        raise UnreadUpdate(f"a struct ending at clock {end}, which yrs reads as 32 bits")
    return Struct(client, clock, end, kind != _SKIP, tuple(needs), parent, kind in _CONTENTS, seconds, origin,
                  right, root, shared)


def _read_deletes(reader: _Reader, deletes: dict[int, list[tuple[int, int]]], cuts: dict[int, set[int]]) -> None:
    for _ in range(reader.number()):
        client = reader.client()
        if client in deletes and not reader.lenient:
            raise UnreadUpdate(f"client {client} twice in the delete set, whose last yrs keeps alone")
        spans = deletes.setdefault(client, [])
        for _ in range(reader.number()):
            start = reader.number()
            end = start + reader.number()
            if end >= _LIMIT:
                raise UnreadUpdate(f"a deletion ending at clock {end}, which yrs reads as 32 bits")
            spans.append((start, end))
            cuts.setdefault(client, set()).update((start, end))


def _content(reader: _Reader, kind: int, clock: int) -> tuple[int, tuple, bool]:
    """Skip a struct's content of *kind*, the struct at *clock*: its length
    in clocks, the clocks of the second halves of the surrogate pairs its
    string holds, and whether it is a shared type. Only the kinds Curio's
    tabs send read, but leniently, when every kind yrs writes reads."""
    if kind == 1:  # deleted
        return reader.number(), (), False
    if kind == 3:  # bytes
        reader.var_bytes()
        return 1, (), False
    if kind == 4:  # a string, as long as its UTF-16 code units
        text = reader.var_bytes().decode("utf-8")
        pairs = [found.start() for found in _PAIRED.finditer(text)]
        # The n-th pair of the string starts n code units past its character's place.
        return len(text) + len(pairs), tuple(clock + place + n + 1 for n, place in enumerate(pairs)), False
    if kind == 7:  # a shared type: only an array, a map or a text
        ref = reader.number()
        if ref not in (_ALL_TYPES if reader.lenient else _TYPES):
            raise UnreadUpdate(f"a shared type of kind {ref}")
        if ref == _XML_ELEMENT:
            reader.var_bytes()  # its name
        return 1, (), True
    if kind == 8:  # values
        count = reader.number()
        for _ in range(count):
            reader.any()
        return count, (), False
    if reader.lenient:
        return _content_no_tab_sends(reader, kind)
    raise UnreadUpdate(f"a struct of kind {kind}")


def _content_no_tab_sends(reader: _Reader, kind: int) -> tuple[int, tuple, bool]:
    """Skip a struct's content of a *kind* yrs writes and no tab sends, as
    yrs writes it in a doc's own update."""
    if kind == 2:  # values as JSON text: their count, then each
        count = reader.number()
        for _ in range(count):
            reader.var_bytes()
        return count, (), False
    if kind == 5:  # an embed, as JSON text
        reader.var_bytes()
        return 1, (), False
    if kind == 6:  # a format: its key, then its value as JSON text
        reader.var_bytes()
        reader.var_bytes()
        return 1, (), False
    if kind == 9:  # a sub-document: its id, then its options
        reader.var_bytes()
        reader.any()
        return 1, (), True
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
