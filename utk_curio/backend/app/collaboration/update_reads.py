"""What a Yjs update carries, read from its own bytes: the clocks of each
client it holds structs at, and the clocks of each client it deletes.

``pycrdt.get_state`` of an update counts a client only when the update holds
its structs from clock 0, as Yjs's ``encodeStateVectorFromUpdate`` does, so
a tab's update, whose structs start at the tab's next clock, reads as
carrying nothing. This reads the update's lib0 v1 encoding instead, as Yjs's
``readClientsStructRefs`` and ``readDeleteSet`` read it: each struct's
client, clock and length, its content skipped, then the delete set. A
string's length is in UTF-16 code units, as its clocks are.

``dataflow_docs`` credits a transaction with what its input carried by it
(``dataflow_docs._its_own``).
"""
from __future__ import annotations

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
#: The shared types whose content holds a name (an XML element, an XML hook)
#: and those whose content holds nothing more.
_NAMED_TYPES = frozenset({3, 5})
_TYPES = frozenset({0, 1, 2, 4, 6})


class UnreadUpdate(ValueError):
    """An update this module cannot read."""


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

    def var_int(self) -> None:
        """Skip lib0's signed number: a byte while the top bit is set."""
        while self.byte() & 0x80:
            continue

    def skip(self, count: int) -> None:
        if self.at + count > len(self.data):
            raise UnreadUpdate("the update ends early")
        self.at += count

    def var_bytes(self) -> bytes:
        count = self.var_uint()
        start = self.at
        self.skip(count)
        return self.data[start:self.at]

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
                levels.append((self.var_uint(), True))
            elif kind == 117:  # an array
                levels.append((self.var_uint(), False))
            else:
                raise UnreadUpdate(f"a value of kind {kind}")


def carried(update: bytes) -> Optional[Carried]:
    """What *update*, a Yjs update in lib0's v1 encoding, carries; ``None``
    for one this module cannot read."""
    try:
        return _read(_Reader(bytes(update)))
    except (UnreadUpdate, ValueError):
        return None


def _read(reader: _Reader) -> Carried:
    structs: dict[int, list[tuple[int, int]]] = {}
    for _ in range(reader.var_uint()):
        count = reader.var_uint()
        client = reader.var_uint()
        clock = reader.var_uint()
        spans = structs.setdefault(client, [])
        for _ in range(count):
            info = reader.byte()
            kind = info & _KIND
            held = kind != _SKIP
            if kind in (_GC, _SKIP):
                length = reader.var_uint()
            else:
                if info & _ORIGIN:
                    reader.var_uint()
                    reader.var_uint()
                if info & _RIGHT_ORIGIN:
                    reader.var_uint()
                    reader.var_uint()
                if not info & (_ORIGIN | _RIGHT_ORIGIN):
                    if reader.var_uint() == 1:
                        reader.var_bytes()  # the name of the root type it is in
                    else:
                        reader.var_uint()  # the id of the type it is in
                        reader.var_uint()
                    if info & _PARENT_SUB:
                        reader.var_bytes()
                length = _content_length(reader, kind)
            if held and length:
                spans.append((clock, clock + length))
            clock += length
    deletes: dict[int, list[tuple[int, int]]] = {}
    for _ in range(reader.var_uint()):
        client = reader.var_uint()
        ranges = deletes.setdefault(client, [])
        for _ in range(reader.var_uint()):
            start = reader.var_uint()
            ranges.append((start, start + reader.var_uint()))
    return Carried(joined(structs), joined(deletes))


def _content_length(reader: _Reader, kind: int) -> int:
    """Skip a struct's content of *kind*; its length in clocks."""
    if kind == 1:  # deleted
        return reader.var_uint()
    if kind == 2:  # JSON values, each a string
        count = reader.var_uint()
        for _ in range(count):
            reader.var_bytes()
        return count
    if kind == 3:  # bytes
        reader.var_bytes()
        return 1
    if kind == 4:  # a string, as long as its UTF-16 code units
        return len(reader.var_bytes().decode("utf-8").encode("utf-16-le")) // 2
    if kind == 5:  # an embed, a JSON string
        reader.var_bytes()
        return 1
    if kind == 6:  # a format: its key, then a JSON string
        reader.var_bytes()
        reader.var_bytes()
        return 1
    if kind == 7:  # a shared type
        ref = reader.var_uint()
        if ref in _NAMED_TYPES:
            reader.var_bytes()
        elif ref not in _TYPES:
            raise UnreadUpdate(f"a shared type of kind {ref}")
        return 1
    if kind == 8:  # values
        count = reader.var_uint()
        for _ in range(count):
            reader.any()
        return count
    if kind == 9:  # a document: its guid, then its options
        reader.var_bytes()
        reader.any()
        return 1
    raise UnreadUpdate(f"a struct of kind {kind}")


def joined(spans: dict[int, list[tuple[int, int]]]) -> dict[int, list[tuple[int, int]]]:
    """Each client's spans sorted, and those that touch or overlap joined."""
    out: dict[int, list[tuple[int, int]]] = {}
    for client, held in spans.items():
        joined: list[tuple[int, int]] = []
        for start, end in sorted(held):
            if joined and start <= joined[-1][1]:
                joined[-1] = (joined[-1][0], max(joined[-1][1], end))
            else:
                joined.append((start, end))
        if joined:
            out[client] = joined
    return out


def covers(spans: dict[int, list[tuple[int, int]]], client: int, start: int, end: int) -> bool:
    """Whether *spans* (:class:`Carried`'s) hold each of *client*'s clocks
    from *start* to before *end*."""
    return any(first <= start and end <= last for first, last in spans.get(client, ()))
