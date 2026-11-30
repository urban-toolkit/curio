"""What a Yjs update carries, read from its own bytes
(``collaboration/update_reads.py``), against pycrdt itself.

``dataflow_docs`` refuses at the doc's door an update that would leave
anything waiting in the doc, and credits a transaction with what its input
carried, both by this read, so it must read every update a tab sends exactly
as yrs does: a tab's update, whose structs start at the tab's next clock
(``pycrdt.get_state`` of such an update names no client), as the clocks its
doc moved, and its deletions as the delete set pycrdt keeps of it. The edits
are random but seeded, over text (accents, emoji, a combining mark), maps of
every kind of value and nested types, and arrays.

An update yrs reads otherwise than this module would, or that holds what no
tab of Curio sends, does not read at all: each such kind has its test below,
which shows what yrs makes of it. So does each reason an update would wait
(``update_reads.waits``), what the doc's door keeps of a doc's structs
(``update_reads.Shape``) among them, and how deep a value may nest. New names are imported inside each test, so the
module imports on a checkout without them and each test fails on its own.
"""

from __future__ import annotations

import random

import pytest

#: A clock past every struct a test makes.
HUGE = 2 ** 52
WORDS = ["a", "bc", "été", "\U0001F600", "x\U0001F680y", "中文", "line\n", "é"]
VALUES = [1, -3, 2 ** 40, 0.5, -1e300, True, False, None, "text", "", ["a", 1, [2, {"k": None}]],
          {"a": {"b": [1, 2, {"c": "d"}]}}, b"\x00\x01bytes", 3.0]
#: The client whose doc, :func:`_abcd`, holds the text "abcd" at its clocks 0 to 3.
WRITER = 7


def _clocks(doc) -> dict:
    from utk_curio.backend.app.collaboration import dataflow_docs

    return dataflow_docs._clocks(doc)


def _number(value: int) -> bytes:
    """*value* as lib0's unsigned number, as an update writes one."""
    out = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        out.append(byte | 0x80 if value else byte)
        if not value:
            return bytes(out)


def _string(value) -> bytes:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return _number(len(raw)) + raw


def _state(clocks: dict) -> bytes:
    """*clocks* as an encoded state vector."""
    return _number(len(clocks)) + b"".join(_number(client) + _number(clock) for client, clock in clocks.items())


def _in_root(client: int, clock: int, kind: int, content: bytes, *, count: int = 1) -> bytes:
    """A block of *client*'s structs from *clock*: one of the content *kind*,
    under the key "k" of the root map "m" (*count* says how many follow)."""
    return (_number(count) + _number(client) + _number(clock) + bytes([kind | 0x20]) + _number(1) + _string("m")
            + _string("k") + content)


def _after(client: int, clock: int, origin: tuple, text: str, *, info: int = 4 | 0x80) -> bytes:
    """A block of one struct of *client* at *clock*: *text* right of the item
    *origin* (or left of it, as its right origin, with *info* ``4 | 0x40``)."""
    return (_number(1) + _number(client) + _number(clock) + bytes([info]) + _number(origin[0]) + _number(origin[1])
            + _string(text))


def _update(*blocks: bytes, deletes: bytes = b"\x00", count=None) -> bytes:
    """An update of *blocks* and the delete set *deletes* (*count* says how
    many blocks follow)."""
    return _number(len(blocks) if count is None else count) + b"".join(blocks) + deletes


def _deleting(*ranges) -> bytes:
    """A delete set: one range ``(client, first clock, length)`` a client."""
    return _number(len(ranges)) + b"".join(
        _number(client) + _number(1) + _number(start) + _number(length) for client, start, length in ranges)


def _abcd() -> bytes:
    """The update of a doc of the client :data:`WRITER` that typed "abcd"."""
    from pycrdt import Doc, Text

    doc = Doc(client_id=WRITER)
    doc.get("t", type=Text).insert(0, "abcd")
    return doc.get_update()


def _yrs_takes(update: bytes, *, on_abcd: bool = False):
    """A doc that applied *update*, after :func:`_abcd`'s with *on_abcd*: yrs
    reads it, or this raises."""
    from pycrdt import Doc

    doc = Doc()
    if on_abcd:
        doc.apply_update(_abcd())
    doc.apply_update(update)
    return doc


def _text_of(doc) -> str:
    from pycrdt import Text

    return str(doc.get("t", type=Text))


def _root_map(doc) -> dict:
    from pycrdt import Map

    return dict(doc.get("m", type=Map))


def _root_keys(doc) -> list:
    from pycrdt import Map

    return list(doc.get("m", type=Map).keys())


def _made(change) -> bytes:
    """The update a doc makes in one transaction of *change*."""
    from pycrdt import Doc

    doc = Doc()
    made: list = []
    subscription = doc.observe(lambda event: made.append(event.update))
    with doc.transaction():
        change(doc)
    doc.unobserve(subscription)
    assert len(made) == 1, f"the change made {len(made)} updates"
    return made[0]


def _deletions(update: bytes, clients) -> dict:
    """The delete set pycrdt keeps of *update*: its diff against a state past
    every struct of *clients*, which holds its deletions alone."""
    from pycrdt import Decoder, get_update

    from utk_curio.backend.app.collaboration import update_reads

    decoder = Decoder(get_update(update, _state({client: HUGE for client in clients})))
    assert decoder.read_var_uint() == 0, "structs are left past a state past every struct"
    out: dict = {}
    for _ in range(decoder.read_var_uint()):
        client = decoder.read_var_uint()
        for _ in range(decoder.read_var_uint()):
            start = decoder.read_var_uint()
            out.setdefault(client, []).append((start, start + decoder.read_var_uint()))
    return update_reads.joined(out)


def _edit(rng: random.Random, doc) -> None:
    """A random change of *doc*'s text, map or array."""
    from pycrdt import Array, Map, Text

    root = rng.choice(["text", "map", "array"])
    if root == "text":
        text = doc.get("text", type=Text)
        held = str(text)
        if held and rng.random() < 0.35:
            first = rng.randrange(len(held))
            last = min(len(held), first + rng.randint(1, 3))
            del text[len(held[:first].encode("utf-8")):len(held[:last].encode("utf-8"))]
        else:
            at = rng.randrange(len(held) + 1)
            text.insert(len(held[:at].encode("utf-8")), rng.choice(WORDS))
    elif root == "map":
        mapping = doc.get("map", type=Map)
        key = rng.choice(["a", "b", "c", "nested", "list", "words"])
        roll = rng.random()
        if roll < 0.15 and key in mapping:
            del mapping[key]
        elif roll < 0.3:
            mapping[key] = Map({"x": rng.choice(VALUES[:9]), "y": Text("inner")})
        elif roll < 0.4:
            mapping[key] = Array([1, "two", Map({"z": 3})])
        elif roll < 0.5:
            mapping[key] = Text(rng.choice(WORDS))
        else:
            mapping[key] = rng.choice(VALUES)
    else:
        array = doc.get("array", type=Array)
        if len(array) and rng.random() < 0.3:
            first = rng.randrange(len(array))
            del array[first:min(len(array), first + rng.randint(1, 2))]
        elif rng.random() < 0.2:
            array.append(Map({"in": "array"}))
        else:
            array.insert(rng.randrange(len(array) + 1), rng.choice(VALUES))


def _transactions(rounds: int, seed: int):
    """*rounds* random transactions of three docs, each applied to the other
    two: each with the doc's clocks before and after, and its update."""
    from pycrdt import Doc

    rng = random.Random(seed)
    docs = [Doc() for _ in range(3)]
    for _ in range(rounds):
        doc = rng.choice(docs)
        before = _clocks(doc)
        made: list = []
        subscription = doc.observe(lambda event: made.append(event.update))
        with doc.transaction():
            for _ in range(rng.randint(1, 4)):
                _edit(rng, doc)
        doc.unobserve(subscription)
        after = _clocks(doc)
        for update in made:
            for other in docs:
                if other is not doc:
                    other.apply_update(update)
            yield before, after, update, docs


def test_each_update_a_tab_makes_reads_as_the_clocks_its_doc_moved_and_its_deletions():
    from utk_curio.backend.app.collaboration import update_reads

    later = 0
    for before, after, update, _docs in _transactions(300, seed=7):
        read = update_reads.carried(update)
        assert read is not None, "an update pycrdt made does not read"
        moved = {client: [(before.get(client, 0), clock)] for client, clock in after.items()
                 if before.get(client) != clock}
        assert read.structs == moved, (read.structs, moved)
        assert read.deletes == _deletions(update, set(after) | set(read.deletes)), read.deletes
        later += any(spans[0][0] for spans in moved.values())
    assert later > 100, f"only {later} updates started past a client's first clock"


def test_a_whole_docs_update_reads_from_clock_zero_and_merged_updates_as_theirs_together():
    from pycrdt import merge_updates

    from utk_curio.backend.app.collaboration import update_reads

    updates, docs = [], None
    for _before, _after, update, docs in _transactions(200, seed=11):
        updates.append(update)
    whole = update_reads.carried(docs[0].get_update())
    assert whole.structs == {client: [(0, clock)] for client, clock in _clocks(docs[0]).items()}

    rng = random.Random(5)
    for _ in range(40):
        picked = rng.sample(updates, rng.randint(2, 6))
        each: dict = {}
        for update in picked:
            for client, spans in update_reads.carried(update).structs.items():
                each.setdefault(client, []).extend(spans)
        assert update_reads.carried(merge_updates(*picked)).structs == update_reads.joined(each)


def test_a_string_is_as_long_as_its_utf16_code_units():
    from pycrdt import Doc, Text

    from utk_curio.backend.app.collaboration import update_reads

    doc = Doc()
    made: list = []
    subscription = doc.observe(lambda event: made.append(event.update))
    doc.get("text", type=Text).insert(0, "é\U0001F600")
    doc.unobserve(subscription)
    assert update_reads.carried(made[0]).structs == {doc.client_id: [(0, 3)]}
    assert _clocks(doc) == {doc.client_id: 3}


def test_an_update_that_does_not_read_reads_as_none():
    from utk_curio.backend.app.collaboration import update_reads

    for unread in (b"", b"\x01", b"\x01\x01\x05\x00\x1f", b"\xff" * 12, b"\x01\x01\x05\x00\x0b\x00"):
        assert update_reads.carried(unread) is None, unread
    assert update_reads.carried(b"\x00\x00") == update_reads.Carried({}, {})


def test_bytes_read_as_yrs_applies_them():
    """A struct of bytes, which Yjs writes for a ``Uint8Array``: one clock."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(_in_root(77, 0, 3, _string(b"\x01\x02\x03")))
    taken = _yrs_takes(update)
    assert _clocks(taken) == {77: 1} and _root_map(taken) == {"k": b"\x01\x02\x03"}
    assert update_reads.carried(update) == update_reads.Carried({77: [(0, 1)]}, {})


def test_values_as_json_text_do_not_read_for_yrs_reads_one_more_than_their_count():
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(_in_root(77, 0, 2, _number(1) + _string('"a"') + _string('"b"')))
    assert _clocks(_yrs_takes(update)) == {77: 2}, "yrs read values as JSON text as Yjs writes them"
    assert update_reads.read(update) is None
    assert update_reads.read(_update(_in_root(77, 0, 2, _number(1) + _string('"a"')))) is None


def test_a_format_does_not_read():
    from pycrdt import Text

    from utk_curio.backend.app.collaboration import update_reads

    def formatted(doc):
        text = doc.get("t", type=Text)
        text.insert(0, "ab")
        text.format(0, 1, {"bold": True})

    update = _made(formatted)
    assert _text_of(_yrs_takes(update)) == "ab"
    assert update_reads.read(update) is None


def test_an_embed_does_not_read():
    from pycrdt import Text

    from utk_curio.backend.app.collaboration import update_reads

    update = _made(lambda doc: doc.get("t", type=Text).insert_embed(0, {"image": "x"}))
    _yrs_takes(update)
    assert update_reads.read(update) is None


def test_an_xml_fragment_does_not_read():
    from pycrdt import Map, XmlFragment

    from utk_curio.backend.app.collaboration import update_reads

    update = _made(lambda doc: doc.get("m", type=Map).__setitem__("k", XmlFragment()))
    assert _root_keys(_yrs_takes(update)) == ["k"]
    assert update_reads.read(update) is None


def test_a_sub_document_does_not_read():
    from pycrdt import Doc, Map

    from utk_curio.backend.app.collaboration import update_reads

    update = _made(lambda doc: doc.get("m", type=Map).__setitem__("k", Doc()))
    assert _root_keys(_yrs_takes(update)) == ["k"]
    assert update_reads.read(update) is None


@pytest.mark.parametrize("ref", [3, 4, 5, 6, 9, 15], ids=[
    "an XML element", "an XML fragment", "an XML hook", "an XML text", "a document", "an undefined type"])
def test_a_shared_type_yrs_reads_and_no_tab_sends_does_not_read(ref):
    """Shared types other than an array, a map and a text: yrs reads each
    (an XML hook with no name, where Yjs writes one), and no tab sends one."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(_in_root(77, 0, 7, _number(ref) + (_string("tag") if ref == 3 else b"")))
    assert _clocks(_yrs_takes(update)) == {77: 1}
    assert update_reads.read(update) is None


_PAST_32_BITS = {
    "the count of blocks": (_update(_in_root(77, 0, 4, _string("x")), count=2 ** 32 + 1), False,
                            lambda doc: _root_map(doc) == {"k": "x"}),
    "a block's count of structs": (_update(_in_root(77, 0, 4, _string("x"), count=2 ** 32 + 1)), False,
                                   lambda doc: _root_map(doc) == {"k": "x"}),
    "a string's length": (_update(_in_root(77, 0, 4, _number(2 ** 32 + 1) + b"x")), False,
                          lambda doc: _root_map(doc) == {"k": "x"}),
    "a deleted struct's length": (_update(_in_root(77, 0, 1, _number(2 ** 32 + 1))), False,
                                  lambda doc: _clocks(doc) == {77: 1}),
    "a collected struct's length": (_update(_number(1) + _number(77) + _number(0) + b"\x00" + _number(2 ** 32 + 1)),
                                    False, lambda doc: _clocks(doc) == {77: 1}),
    "a block's first clock": (_update(_after(WRITER, 2 ** 32 + 4, (WRITER, 3), "Z")), True,
                              lambda doc: _text_of(doc) == "abcdZ" and _clocks(doc) == {WRITER: 5}),
    "an origin's clock": (_update(_after(99, 0, (WRITER, 2 ** 32 + 3), "Z")), True,
                          lambda doc: _text_of(doc) == "abcdZ"),
    "a deletion's first clock": (_update(deletes=_deleting((WRITER, 2 ** 32 + 1, 1))), True,
                                 lambda doc: _text_of(doc) == "acd"),
    "a deletion's length": (_update(deletes=_deleting((WRITER, 2, 2 ** 32 + 1))), True,
                            lambda doc: _text_of(doc) == "abd"),
    "a parent's info": (_update(_number(1) + _number(77) + _number(0) + bytes([4 | 0x20]) + _number(2 ** 32 + 1)
                                + _string("m") + _string("k") + _string("x")), False,
                        lambda doc: _root_map(doc) == {"k": "x"}),
}


@pytest.mark.parametrize("where", list(_PAST_32_BITS))
def test_a_number_of_2_32_or_more_which_yrs_reads_as_32_bits_does_not_read(where):
    """yrs reads a clock, a length and a count as 32 bits: the number 2**32
    past one it reads as that one."""
    from utk_curio.backend.app.collaboration import update_reads

    update, on_abcd, as_yrs_reads_it = _PAST_32_BITS[where]
    assert as_yrs_reads_it(_yrs_takes(update, on_abcd=on_abcd)), f"yrs read {where} otherwise"
    assert update_reads.read(update) is None


_PAST_53_BITS = {
    "a block's client": (_update(_in_root(2 ** 53 + WRITER, 0, 4, _string("x"))), False,
                         lambda doc: _clocks(doc) == {WRITER: 1}),
    "an origin's client": (_update(_after(99, 0, (2 ** 53 + WRITER, 3), "Z")), True,
                           lambda doc: _text_of(doc) == "abcdZ"),
    "a deletion's client": (_update(deletes=_deleting((2 ** 53 + WRITER, 1, 1))), True,
                            lambda doc: _text_of(doc) == "acd"),
}


@pytest.mark.parametrize("where", list(_PAST_53_BITS))
def test_a_client_id_of_2_53_or_more_which_yrs_reads_as_53_bits_does_not_read(where):
    """yrs reads a client id as 53 bits: the id 2**53 past a client's it
    reads as that client's, the server doc's own among them."""
    from utk_curio.backend.app.collaboration import update_reads

    update, on_abcd, as_yrs_reads_it = _PAST_53_BITS[where]
    assert as_yrs_reads_it(_yrs_takes(update, on_abcd=on_abcd)), f"yrs read {where} otherwise"
    assert update_reads.read(update) is None


def test_one_clients_structs_in_two_blocks_do_not_read():
    """yrs sorts the two blocks together, so the later clock may come first."""
    from utk_curio.backend.app.collaboration import update_reads

    def block(clock: int, key: str, text: str) -> bytes:
        return (_number(1) + _number(77) + _number(clock) + bytes([4 | 0x20]) + _number(1) + _string("m")
                + _string(key) + _string(text))

    update = _update(block(1, "k2", "b"), block(0, "k1", "a"))
    assert _clocks(_yrs_takes(update)) == {77: 2}
    assert update_reads.read(update) is None


def test_one_client_twice_in_the_delete_set_does_not_read():
    """yrs keeps the client's last entry alone: here it deletes the "c" and
    not the "a"."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(deletes=_number(2) + _number(WRITER) + _number(1) + _number(0) + _number(1)
                     + _number(WRITER) + _number(1) + _number(2) + _number(1))
    assert _text_of(_yrs_takes(update, on_abcd=True)) == "abd"
    assert update_reads.read(update) is None


def test_a_struct_of_no_length_does_not_read():
    from utk_curio.backend.app.collaboration import update_reads

    for update in (_update(_in_root(77, 0, 4, _string(""))),
                   _update(_number(1) + _number(77) + _number(0) + b"\x00" + _number(0))):
        _yrs_takes(update)
        assert update_reads.read(update) is None, update


def test_an_update_that_does_not_read_carries_no_deletion_either():
    """A struct this module does not read beside a deletion yrs applies: the
    whole update does not read, its deletion with it, so the doc's door
    refuses it whole."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(_in_root(77, 0, 7, _number(15)), deletes=_deleting((WRITER, 0, 1)))
    assert _text_of(_yrs_takes(update, on_abcd=True)) == "bcd"
    assert update_reads.read(update) is None
    assert update_reads.carried(update) is None


def test_a_struct_past_a_gap_in_its_clients_clocks_waits():
    """yrs lands the struct, but its client's clock does not move: what later
    fills the gap would seem to have brought it."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(_after(WRITER, 6, (WRITER, 3), "Z"))
    taken = _yrs_takes(update, on_abcd=True)
    assert _text_of(taken) == "abcdZ" and _clocks(taken) == {WRITER: 4}
    why = update_reads.waits(update_reads.read(update), {WRITER: 4})
    assert why is not None and "past the 4" in why, why


@pytest.mark.parametrize("block", [
    _after(99, 0, (WRITER, 4), "Z"),
    _after(99, 0, (WRITER, 9), "Z", info=4 | 0x40),
    _number(1) + _number(99) + _number(0) + b"\x04" + _number(0) + _number(5) + _number(0) + _string("Z"),
], ids=["its origin", "its right origin", "the type it is in"])
def test_a_struct_needing_what_the_doc_does_not_hold_waits(block):
    """yrs holds such a struct until an update brings what it needs, and
    lands it in that update's transaction."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(block)
    taken = _yrs_takes(update, on_abcd=True)
    assert _text_of(taken) == "abcd" and 99 not in _clocks(taken), "yrs landed it"
    why = update_reads.waits(update_reads.read(update), {WRITER: 4})
    assert why is not None and "needs" in why, why


def test_a_deletion_of_clocks_the_doc_does_not_hold_waits():
    """yrs deletes what the doc holds of the range and holds the rest until
    an update brings it."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(deletes=_deleting((WRITER, 3, 2)))
    assert _text_of(_yrs_takes(update, on_abcd=True)) == "abc"
    why = update_reads.waits(update_reads.read(update), {WRITER: 4})
    assert why is not None and "deletes" in why, why


def test_a_struct_needing_one_of_another_client_later_in_its_update_lands_whole():
    """A tab's sync answer carries bob's change, which the server never got,
    and alice's made right after it: yrs writes the higher client's block
    first, hers, and lands both whole all the same. So does the door."""
    from pycrdt import Array, Doc

    from utk_curio.backend.app.collaboration import update_reads

    server = Doc(client_id=77)
    server.get("order", type=Array).append("first")
    alice, bob = Doc(client_id=2 ** 52 + 5), Doc(client_id=1001)
    for tab in (alice, bob):
        tab.apply_update(server.get_update())
    bob.get("order", type=Array).append("bobs")
    alice.apply_update(bob.get_update(alice.get_state()))
    alice.get("order", type=Array).append("calc")
    answer = alice.get_update(server.get_state())

    its = update_reads.read(answer)
    assert [struct.client for struct in its.structs] == [alice.client_id, bob.client_id]
    assert any(client == bob.client_id for client, _clock in its.structs[0].needs), "hers does not need his"
    assert update_reads.waits(its, _clocks(server)) is None
    server.apply_update(answer)
    assert list(server.get("order", type=Array)) == ["first", "bobs", "calc"]
    assert _clocks(server) == {77: 1, alice.client_id: 1, bob.client_id: 1}


def test_structs_that_need_each_other_wait():
    """Each of two clients' structs needs the other's: yrs holds both."""
    from utk_curio.backend.app.collaboration import update_reads

    update = _update(_after(5, 0, (6, 0), "x"), _after(6, 0, (5, 0), "y"))
    taken = _yrs_takes(update, on_abcd=True)
    assert 5 not in _clocks(taken) and 6 not in _clocks(taken), "yrs landed them"
    why = update_reads.waits(update_reads.read(update), {WRITER: 4})
    assert why is not None and "needs" in why, why


def _deep(depth: int, *, keyed: bool = False) -> bytes:
    """An update of one value of client 77: *depth* arrays, or objects of
    one entry each, within one another, around a null."""
    level = bytes([118, 1]) + _string("a") if keyed else bytes([117, 1])
    return _update(_in_root(77, 0, 8, _number(1) + level * depth + bytes([126])))


@pytest.mark.parametrize("keyed", [False, True], ids=["arrays", "objects"])
def test_a_value_nests_as_deep_as_the_door_reads_and_no_deeper(keyed):
    """yrs reads both; this module reads a value nested ``VALUE_DEPTH``
    levels deep, and not one nested one level deeper."""
    from utk_curio.backend.app.collaboration import update_reads

    at, past = _deep(update_reads.VALUE_DEPTH, keyed=keyed), _deep(update_reads.VALUE_DEPTH + 1, keyed=keyed)
    assert _clocks(_yrs_takes(at)) == {77: 1} and _clocks(_yrs_takes(past)) == {77: 1}
    assert update_reads.read(at) is not None
    assert update_reads.read(past) is None
    assert update_reads.VALUE_DEPTH == 100


def _shape_of(update: bytes):
    """What the doc's door keeps of a doc that took *update*."""
    from utk_curio.backend.app.collaboration import update_reads

    shape = update_reads.Shape()
    assert shape.took(update), "the doc's update does not read"
    return shape


def test_a_struct_whose_type_holds_a_string_waits_and_yrs_raises_on_it():
    """A struct whose type it is in is a character of the text "abcd": yrs
    raises on it, after it landed what came before it. The door refuses it
    by what it keeps of the doc; a struct in a type of the doc lands."""
    from pycrdt import Doc, Map

    from utk_curio.backend.app.collaboration import update_reads

    in_a_char = _update(_number(1) + _number(99) + _number(0) + bytes([4 | 0x20]) + _number(0) + _number(WRITER)
                        + _number(1) + _string("k") + _string("x"))
    with pytest.raises(RuntimeError):
        _yrs_takes(in_a_char, on_abcd=True)
    why = update_reads.waits(update_reads.read(in_a_char), {WRITER: 4}, _shape_of(_abcd()))
    assert why is not None and "holds no type" in why, why

    typed = Doc(client_id=WRITER)
    typed.get("m", type=Map)["inner"] = Map()  # the type at WRITER:0
    in_a_type = _update(_number(1) + _number(99) + _number(0) + bytes([4 | 0x20]) + _number(0) + _number(WRITER)
                        + _number(0) + _string("k") + _string("x"))
    assert update_reads.waits(update_reads.read(in_a_type), {WRITER: 1}, _shape_of(typed.get_update())) is None
    taken = Doc()
    taken.apply_update(typed.get_update())
    taken.apply_update(in_a_type)
    assert _clocks(taken) == {WRITER: 1, 99: 1}


def _with_a_pair() -> bytes:
    """The update of a doc of the client :data:`WRITER` that typed "a😀b":
    the pair's halves at its clocks 1 and 2."""
    from pycrdt import Doc, Text

    doc = Doc(client_id=WRITER)
    doc.get("t", type=Text).insert(0, "a\U0001F600b")
    return doc.get_update()


@pytest.mark.parametrize("deleted, refused", [
    ((2, 1), True), ((1, 1), True), ((0, 2), True), ((2, 2), True), ((1, 2), False), ((0, 4), False), ((3, 1), False),
], ids=["the second half", "the first half", "to the second half", "from the second half", "the pair", "it all",
        "past the pair"])
def test_a_deletion_from_or_to_the_second_half_of_a_surrogate_pair_waits(deleted, refused):
    """The door keeps where each pair's second half is, and refuses a
    deletion that starts or ends there: yrs splits the pair wrongly."""
    from utk_curio.backend.app.collaboration import update_reads

    shape = _shape_of(_with_a_pair())
    assert shape.second(WRITER, 2) and not shape.second(WRITER, 1)
    start, length = deleted
    why = update_reads.waits(update_reads.read(_update(deletes=_deleting((WRITER, start, length)))), {WRITER: 4}, shape)
    assert (why is not None and "second half" in why) if refused else why is None, why


@pytest.mark.parametrize("info, at, refused", [
    (4 | 0x40, 2, True), (4 | 0x80, 1, True), (4 | 0x80, 2, False), (4 | 0x40, 1, False), (4 | 0x40, 3, False),
], ids=["right origin at the second half", "origin at the first half", "origin at the second half",
        "right origin at the first half", "right origin past the pair"])
def test_a_struct_cutting_a_surrogate_pair_by_its_origin_or_right_origin_waits(info, at, refused):
    """A struct of another client typed as if between the halves of the pair
    "a😀b" holds: its right origin the pair's second half, or its origin
    the first. yrs cuts the pair there wrongly; with the right origin, the
    pair's client's next key lands uncounted, its clock stuck. The door
    refuses both, by the second halves it keeps; a struct on either side of
    the whole pair lands."""
    from utk_curio.backend.app.collaboration import update_reads

    struct = _update(_after(99, 0, (WRITER, at), "Z", info=info))
    if (info, at) == (4 | 0x40, 2):
        doc = _yrs_takes(_with_a_pair())
        doc.apply_update(struct)
        doc.apply_update(_update(_after(WRITER, 4, (WRITER, 3), "c")))
        assert _clocks(doc)[WRITER] == 4, "yrs counted the pair's client's next key"
    why = update_reads.waits(update_reads.read(struct), {WRITER: 4}, _shape_of(_with_a_pair()))
    assert (why is not None and "pair" in why) if refused else why is None, why


def test_a_struct_going_on_past_its_clients_clock_from_its_own_pairs_second_half_waits():
    """The doc holds its client's clocks to 2, "ab"; an update of the client
    from clock 1 brings "😀", so its part past the doc's clock is the pair's
    second half. yrs takes none of it, and the client's clock stays, so what
    the update holds after it would wait. The door refuses it; one whose
    part past the clock starts on a whole character lands."""
    from utk_curio.backend.app.collaboration import update_reads

    ab = _update(_number(1) + _number(WRITER) + _number(0) + bytes([4]) + _number(1) + _string("t") + _string("ab"))
    overlap = _update(_after(WRITER, 1, (WRITER, 0), "\U0001F600"))
    doc = _yrs_takes(ab)
    doc.apply_update(overlap)
    assert _clocks(doc)[WRITER] == 2, "yrs took the part past the doc's clock"
    shape = _shape_of(ab)
    why = update_reads.waits(update_reads.read(overlap), {WRITER: 2}, shape)
    assert why is not None and "pair" in why, why
    whole = _update(_after(WRITER, 1, (WRITER, 0), "x\U0001F600"))
    assert update_reads.waits(update_reads.read(whole), {WRITER: 2}, shape) is None
    doc.apply_update(whole)
    assert _clocks(doc)[WRITER] == 4


def test_a_shape_keeps_the_strings_values_and_bytes_a_doc_holds_and_no_type():
    from pycrdt import Array, Doc, Map, Text

    from utk_curio.backend.app.collaboration import update_reads

    doc = Doc(client_id=WRITER)
    doc.get("t", type=Text).insert(0, "ab")          # WRITER:0 and 1
    doc.get("m", type=Map)["inner"] = Map()          # WRITER:2, a type
    doc.get("m", type=Map)["value"] = 5              # WRITER:3
    doc.get("arr", type=Array).append(b"\x01\x02")   # WRITER:4
    shape = update_reads.Shape()
    assert shape.took(doc.get_update())
    assert [shape.holds_content(WRITER, clock) for clock in range(6)] == [True, True, False, True, True, False]


def test_a_struct_whose_origin_is_its_right_origin_does_not_read():
    """No tab writes one; yrs takes it, and its clocks may then run otherwise
    than this module reads them."""
    from utk_curio.backend.app.collaboration import update_reads

    same = _update(_number(1) + _number(99) + _number(0) + bytes([4 | 0x80 | 0x40]) + _number(WRITER) + _number(2)
                   + _number(WRITER) + _number(2) + _string("Z"))
    _yrs_takes(same, on_abcd=True)
    assert update_reads.read(same) is None


def test_a_shape_kept_through_inserts_and_deletes_holds_no_more_than_the_live_content():
    """A tab inserts emoji and text, then deletes them, again and again: what
    a shape keeps, fed as a doc's door feeds it each change, follows what
    lives in the doc, and does not grow with what was deleted."""
    from pycrdt import Doc, Map, Text

    from utk_curio.backend.app.collaboration import update_reads

    doc = Doc()
    shape = update_reads.Shape()
    doc.observe(lambda event: shape.took(event.update))
    text, values = doc.get("t", type=Text), doc.get("m", type=Map)
    sizes = []
    for round_ in range(5):
        with doc.transaction():
            text.insert(0, "\U0001F600" * 500 + "abc")
            values[f"k{round_}"] = "value"
        assert sum(len(clocks) for clocks in shape.seconds.values()) == 500
        with doc.transaction():
            del text[0:len(str(text).encode("utf-8"))]
            del values[f"k{round_}"]
        sizes.append(sum(len(clocks) for clocks in shape.seconds.values()) + sum(map(len, shape.contents.values())))
    assert sizes == [0] * 5, sizes
    assert shape.size() <= 4, shape.size()


def test_a_shape_kept_through_types_made_and_deleted_keeps_nothing_of_what_lay_in_them():
    """A tab sets a key to a map holding a text and a map, then deletes the
    key, again and again; then sets one key to a map holding many maps, each
    holding a text of an emoji, and deletes it. yrs collects what lay in
    each deleted map. The shape, fed as a doc's door feeds it each change,
    keeps of each only the deleted map itself, which yrs keeps as deleted
    and places the key's next value by."""
    from pycrdt import Doc, Map, Text

    from utk_curio.backend.app.collaboration import update_reads

    doc = Doc()
    shape = update_reads.Shape()
    doc.observe(lambda event: shape.took(event.update))
    root = doc.get("m", type=Map)
    for _ in range(200):
        root["k"] = Map({"t": Text("ab"), "inner": Map({"u": 1})})
        del root["k"]
    assert shape.size() <= 200, shape.size()
    root["many"] = Map({f"m{n}": Map({"t": Text("\U0001F600")}) for n in range(500)})
    del root["many"]
    assert shape.size() <= 201, shape.size()


def test_a_shape_keeps_each_deleted_item_of_a_live_type_in_a_few_bytes():
    """A key set 5,000 times to a map holding a value, each map deleted by
    the next set: the doc keeps each deleted map, by which the key's next
    value is placed, and so does the shape, so its size follows the doc's
    own. It keeps each in arrays of 32-bit clocks, a few bytes, with no
    Python object of its own."""
    import gc
    import tracemalloc

    from pycrdt import Doc, Map

    from utk_curio.backend.app.collaboration import update_reads

    doc = Doc()
    root = doc.get("m", type=Map)
    for n in range(5000):
        root["k"] = Map({"v": n})
    update = doc.get_update()
    gc.collect()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        shape = update_reads.Shape()
        assert shape.took(update)
        gc.collect()  # what reading the update left behind, out
        kept = tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()
    assert kept < 5000 * 40, f"the shape keeps {kept / 5000:.0f} bytes for each deleted map"


def test_what_a_tab_puts_in_a_type_another_tab_deleted_leaves_nothing_in_the_shape():
    """Bob's tab deletes a node's map while alice's, not yet synced with his
    deletion, types emoji in the node's code and sets a key of it. yrs takes
    each of hers as collected, and her clock moves on; the door lets each
    in. The shape, which takes each update the door lets in as it reads,
    keeps nothing of them."""
    from pycrdt import Doc, Map, Text

    from utk_curio.backend.app.collaboration import update_reads

    server = Doc()
    with server.transaction():
        server.get("nodes", type=Map)["n1"] = Map({"code": Text("abc")})
    shape = update_reads.Shape()
    assert shape.took(server.get_update())
    alice, bob = Doc(client_id=10), Doc(client_id=20)
    alice.apply_update(server.get_update())
    bob.apply_update(server.get_update())

    def through_the_door(tab, change):
        before = tab.get_state()
        change(tab)
        update = tab.get_update(before)
        its = update_reads.read(update)
        assert update_reads.waits(its, _clocks(server), shape) is None
        shape.take(its)
        server.apply_update(update)

    through_the_door(bob, lambda doc: doc.get("nodes", type=Map).pop("n1"))
    size = shape.size()
    through_the_door(alice, lambda doc: doc.get("nodes", type=Map)["n1"]["code"].insert(3, "\U0001F600" * 100))
    through_the_door(alice, lambda doc: doc.get("nodes", type=Map)["n1"].__setitem__("new", "v"))
    assert _clocks(server)[10] == 201, "yrs did not take her changes"
    assert server.get("nodes", type=Map).to_py() == {}
    assert shape.size() == size, shape.size()


#: The deepest a struct may lie in the doc's shared types at the door
#: (``update_reads.TYPE_DEPTH``).
DEEPEST = 16


def _maps_within_maps(levels: int, *, by_origin: bool = False) -> bytes:
    """An update of client 77 of *levels* maps, each within the one before,
    the first in the root map "zz". With *by_origin*, each map takes the
    place of a string under the same key of the map before, naming that
    string as its origin, so the map it is in is its origin's."""
    blocks, clock = b"", 0
    count = 0
    for level in range(levels):
        if level == 0:
            blocks += bytes([7 | 0x20]) + _number(1) + _string("zz") + _string("k") + _number(1)
            clock, count = clock + 1, count + 1
            continue
        parent = (77, clock - 1)
        if by_origin:
            blocks += (bytes([4 | 0x20]) + _number(0) + _number(parent[0]) + _number(parent[1]) + _string("k")
                       + _string("x"))
            blocks += bytes([7 | 0x80]) + _number(77) + _number(clock) + _number(1)
            clock, count = clock + 2, count + 2
        else:
            blocks += bytes([7 | 0x20]) + _number(0) + _number(parent[0]) + _number(parent[1]) + _string("k") + _number(1)
            clock, count = clock + 1, count + 1
    return _number(1) + _number(count) + _number(77) + _number(0) + blocks + b"\x00"


@pytest.mark.parametrize("by_origin", [False, True], ids=["each naming the map it is in", "each by its origin"])
def test_a_struct_nested_in_shared_types_past_the_doors_depth_waits(by_origin):
    """yrs lands maps nested as deep as an update nests them, and reading
    them back recurses; the doc's layout nests a few. A struct that would
    lie deeper than ``TYPE_DEPTH`` is refused, however the map it is in is
    named; one as deep lands."""
    from utk_curio.backend.app.collaboration import update_reads

    past, at = _maps_within_maps(DEEPEST + 1, by_origin=by_origin), _maps_within_maps(DEEPEST, by_origin=by_origin)
    _yrs_takes(past)
    why = update_reads.waits(update_reads.read(past), {}, update_reads.Shape())
    assert why is not None and "deep" in why, why
    assert update_reads.waits(update_reads.read(at), {}, update_reads.Shape()) is None
    assert update_reads.TYPE_DEPTH == DEEPEST


def test_a_docs_own_update_reads_leniently_for_its_shape():
    """A doc that holds what the door refuses (a format, an embed, an XML
    fragment, a sub-document, values as JSON text, a value nested past
    ``VALUE_DEPTH``), as one could from before the door: its own update does
    not read, but the shape the door keeps of it reads it all, the second
    half of the emoji its text holds among it."""
    from pycrdt import Doc, Map, Text, XmlFragment

    from utk_curio.backend.app.collaboration import update_reads

    doc = Doc(client_id=WRITER)
    with doc.transaction():
        text = doc.get("t", type=Text)
        text.insert(0, "ab")
        text.format(0, 1, {"bold": True})
        text.insert_embed(2, {"image": "x"})
        doc.get("m", type=Map)["xml"] = XmlFragment()
        doc.get("m", type=Map)["sub"] = Doc()
    doc.apply_update(_update(_in_root(78, 0, 2, _number(1) + _string('"a"') + _string('"b"'))))
    doc.apply_update(_update(_in_root(79, 0, 8, _number(1) + bytes([117, 1]) * 101 + bytes([126]))))
    with doc.transaction():
        text.insert(len(str(text).encode("utf-8")), "\U0001F600")
    emoji = _clocks(doc)[WRITER] - 2

    assert update_reads.read(doc.get_update()) is None
    shape = update_reads.Shape()
    assert shape.took(doc.get_update()), "the doc's own update did not read to its end"
    assert shape.second(WRITER, emoji + 1) and not shape.second(WRITER, emoji)


def test_honest_traffic_never_waits_and_lands_whole():
    """Three tabs edit at random through a server's doc, each taking what the
    server holds before it edits; each sends its update as it makes it, or
    holds it while offline and later sends what it held merged. No update
    waits on the server's doc, with what the door keeps of its structs as the
    doc's door keeps it (its strings with emoji among them, and nested
    types), and each lands whole: the server's clocks hold every struct it
    carried."""
    from pycrdt import Doc, merge_updates

    from utk_curio.backend.app.collaboration import update_reads

    rng = random.Random(3)
    server = Doc()
    shape = update_reads.Shape()
    server.observe(lambda event: shape.took(event.update))
    tabs = [Doc() for _ in range(3)]
    held: dict = {id(tab): [] for tab in tabs}
    sent = merged = 0
    for _ in range(400):
        tab = rng.choice(tabs)
        tab.apply_update(server.get_update(tab.get_state()))
        made: list = []
        subscription = tab.observe(lambda event: made.append(event.update))
        with tab.transaction():
            for _ in range(rng.randint(1, 3)):
                _edit(rng, tab)
        tab.unobserve(subscription)
        held[id(tab)] += made
        if rng.random() < 0.3:
            continue
        waiting, held[id(tab)] = held[id(tab)], []
        for update in ([merge_updates(*waiting)] if len(waiting) > 1 else waiting):
            merged += len(waiting) > 1
            its = update_reads.read(update)
            assert its is not None, "an honest update does not read"
            why = update_reads.waits(its, _clocks(server), shape)
            assert why is None, why
            server.apply_update(update)
            sent += 1
            now = _clocks(server)
            for client, spans in update_reads.carried_by(its).structs.items():
                assert now.get(client, 0) >= spans[-1][1], "a struct of an honest update waits"
    assert sent > 200 and merged > 20, (sent, merged)
