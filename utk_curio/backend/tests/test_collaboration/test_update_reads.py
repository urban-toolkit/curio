"""What a Yjs update carries, read from its own bytes
(``collaboration/update_reads.py``), against pycrdt itself.

``dataflow_docs`` credits a transaction with what its input carried by this
read, so it must read every update pycrdt makes exactly: a tab's update, whose
structs start at the tab's next clock (``pycrdt.get_state`` of such an update
names no client), as the clocks its doc moved, and its deletions as the delete
set pycrdt keeps of it. The edits are random but seeded, over text (accents,
emoji, a combining mark), maps of every kind of value and nested types, and
arrays. New names are imported inside each test, so the module imports on a
checkout without them and each test fails on its own.
"""

from __future__ import annotations

import random

#: A clock past every struct a test makes.
HUGE = 2 ** 52
WORDS = ["a", "bc", "été", "\U0001F600", "x\U0001F680y", "中文", "line\n", "é"]
VALUES = [1, -3, 2 ** 40, 0.5, -1e300, True, False, None, "text", "", ["a", 1, [2, {"k": None}]],
          {"a": {"b": [1, 2, {"c": "d"}]}}, b"\x00\x01bytes", 3.0]


def _clocks(doc) -> dict:
    from utk_curio.backend.app.collaboration import dataflow_docs

    return dataflow_docs._clocks(doc)


def _state(clocks: dict) -> bytes:
    """*clocks* as an encoded state vector."""
    out = bytearray()

    def number(value: int) -> None:
        while True:
            byte, value = value & 0x7F, value >> 7
            out.append(byte | 0x80 if value else byte)
            if not value:
                return

    number(len(clocks))
    for client, clock in clocks.items():
        number(client)
        number(clock)
    return bytes(out)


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
