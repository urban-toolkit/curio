"""A text that comes a piece at a time, as a model's reply streams, sent on
with no saved key cut across two of its pieces (``sink_keys.Held``), and the
work of holding a long line whole.

Every key is made here at run time from a fixed seed. A failed check names
its case, never a text or a key: CI logs are public."""

from __future__ import annotations

import random
import string
import time
from urllib.parse import unquote

from utk_curio.backend.app.common import sink_keys
from utk_curio.common import redaction

_ALNUM = string.ascii_letters + string.digits


def _key(seed: int, size: int = 40) -> str:
    chooser = random.Random(seed)
    return "".join(chooser.choice(_ALNUM) for _ in range(size))


def _streamed(scrubber: redaction.Scrubber, pieces: list[str]) -> str:
    """What a reader joins of *pieces* sent on through one hold, its end among them."""
    held = sink_keys.Held(scrubber)
    return "".join(held.push(piece) for piece in pieces) + held.flush()


def _holds(text: str, key: str) -> bool:
    """Whether *text* holds *key* as written or once its URL escapes are read."""
    return key in text or key in unquote(text)


def test_a_key_whose_last_character_is_escaped_is_never_cut_across_two_pieces():
    """A reply holding a key whose last character is written as a URL's
    escape, cut into two pieces at each place, and into three at each two
    places from the key's start to its escape's end: no reading of what is
    sent holds the key, a cut after the escape's ``%`` or its first digit
    among them."""
    key = _key(4747)
    scrubber = redaction.Scrubber([("canary", key)])
    escaped = key[:-1] + "%" + format(ord(key[-1]), "02X")
    reply = f"The address is https://portal.test/v1?k={escaped} for now."
    start = reply.index(escaped)
    end = start + len(escaped)
    for at in range(1, len(reply)):
        held = _holds(_streamed(scrubber, [reply[:at], reply[at:]]), key)
        assert not held, f"the key stands whole once the reply is cut at {at}"
    for first in range(start, end):
        for second in range(first + 1, end + 1):
            held = _holds(_streamed(scrubber, [reply[:first], reply[first:second], reply[second:]]), key)
            assert not held, f"the key stands whole once the reply is cut at {first} and {second}"


def test_a_key_split_across_pieces_is_never_sent_whole_and_the_rest_comes_as_it_was():
    """A reply holding a key as written, cut into two pieces at each place:
    what is sent holds the key's mark in its place, and every other word as
    it came."""
    key = _key(5151)
    scrubber = redaction.Scrubber([("canary", key)])
    reply = f"First words, then {key} and the last words."
    expected = reply.replace(key, "«redacted:canary»")
    for at in range(1, len(reply)):
        sent = _streamed(scrubber, [reply[:at], reply[at:]])
        same = sent == expected
        assert same, f"the reply cut at {at} was not sent with the key's mark in its place"


def test_a_long_line_held_whole_is_read_once_as_it_is_sent():
    """A reply of one long line that a reading could change, in many small
    pieces, scrubbed of the keys of several accounts, whose names repeat:
    the hold's work grows with the line, not with the line times its
    pieces, and the line comes as it was."""
    keys = [(f"key-{at % 3}", _key(9000 + at)) for at in range(24)]
    scrubber = redaction.Scrubber(keys)
    line = ("a+b &amp; c%20d \\u0041 words " * 1024)[:16 * 1024]
    pieces = [line[at:at + 16] for at in range(0, len(line), 16)] + ["\nthe end"]
    started = time.monotonic()
    sent = _streamed(scrubber, pieces)
    took = time.monotonic() - started
    same = sent == line + "\nthe end"
    assert same, "the long line was not sent as it came"
    assert took < 20, f"sending the long line on took {took:.1f} s"
