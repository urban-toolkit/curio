"""A text that comes a piece at a time, as a model's reply streams, sent on
with no saved key, nor a word a short one stands whole in, cut across two of
its pieces (``sink_keys.Held``), and each of its characters read once.

Every key is made here at run time from a fixed seed. A failed check names
its case, never a text or a key: CI logs are public."""

from __future__ import annotations

import random
import re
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


def test_a_short_key_in_a_url_is_never_cut_from_the_words_it_stands_whole_in():
    """A reply holding a key too short to be found anywhere, as a URL's
    password or a label of its host, beside another account's long key, cut
    into two pieces at each place, and sent in pieces of four: what is sent
    holds the short key's mark in its place, and every other word as it
    came, an escape later in the URL among them."""
    short = _key(6161, size=6)
    scrubber = redaction.Scrubber([("short", short), ("long", _key(6262))])
    replies = (
        "see https://" + "u" * 50 + f":{short}@host.example/p now",
        "see https://" + "a" * 45 + f".{short}.example.com/p now",
        "see https://" + "a" * 45 + f".{short}.example.com/p?x=%41 now",
    )
    for case, reply in enumerate(replies):
        expected = reply.replace(short, "«redacted:short»")
        for at in range(1, len(reply)):
            same = _streamed(scrubber, [reply[:at], reply[at:]]) == expected
            assert same, f"reply {case} cut at {at} was not sent with the short key's mark in its place"
        same = _streamed(scrubber, [reply[at:at + 4] for at in range(0, len(reply), 4)]) == expected
        assert same, f"reply {case} in pieces of four was not sent with the short key's mark in its place"


def test_a_key_of_words_is_never_cut_at_its_white_space():
    """A reply holding a key of two words, each too short to be found
    anywhere on its own, set in markdown's emphasis or run on into the word
    after it, beside another account's key, cut into two pieces at each
    place, and sent in pieces that start with a space, as a model's tokens
    do: what is sent holds the key's mark in its place, and every other word
    as it came."""
    words = _key(7272, size=7) + " " + _key(7373, size=6)
    first, second = words.split()
    scrubber = redaction.Scrubber([("spaced", words), ("long", _key(6262))])
    mark = "«redacted:spaced»"
    replies = [(f"see **{words}** now", f"see **{mark}** now"), (f"see *{words}* now", f"see *{mark}* now"),
               (f"see {words}_x now", f"see {mark}_x now")]
    # Written with one escape in a word, which a reading reads, and its white
    # space as written: no written form, so the line it stands in goes whole.
    for escaped in (f"{second[:2]}%{ord(second[2]):02X}{second[3:]}", f"{second[:2]}&#{ord(second[2])};{second[3:]}",
                    f"{second[:2]}\\u{ord(second[2]):04x}{second[3:]}"):
        replies += [(f"see **{first} {escaped}** now and the rest goes on.", mark),
                    (f"see {first} {escaped}_x now", mark)]
    for case, (reply, expected) in enumerate(replies):
        for at in range(1, len(reply)):
            same = _streamed(scrubber, [reply[:at], reply[at:]]) == expected
            assert same, f"reply {case} cut at {at} was not sent with the key's mark in its place"
        same = _streamed(scrubber, re.findall(r"\s*\S+", reply)) == expected
        assert same, f"reply {case} in tokens was not sent with the key's mark in its place"


def test_a_key_of_words_with_a_long_word_holds_nothing_back_past_white_space():
    """A key of words one of which is long enough to be found anywhere on its
    own, as a token after its scheme is: a cut at white space never splits
    that word, so each word is sent as soon as white space ends it."""
    credential = _key(8080, size=5) + " " + _key(8181, size=40)
    held = sink_keys.Held(redaction.Scrubber([("credential", credential), ("long", _key(6262))]))
    sent = held.push("see the page") + held.push(" now")
    same = sent == "see the page "
    assert same, "words that white space ended were held back"


def test_a_key_of_short_words_comes_with_its_mark_in_its_place_however_the_reply_is_cut():
    """A reply holding a key of words none of which is found on its own, in
    each way a reply may set it off, beside another account's key, cut into
    two pieces at each place, and sent in pieces that start with white space,
    as a model's tokens do: what is sent is the reply with the key's mark in
    its place."""
    mark = "«redacted:words»"
    keys = (_key(7474, size=7) + "\n" + _key(7575, size=3),
            _key(7676, size=4) + " " + _key(7777, size=3) + "\n" + _key(7878, size=3) + " " + _key(7979, size=3))
    for case, words in enumerate(keys):
        scrubber = redaction.Scrubber([("words", words), ("long", _key(6262))])
        for form, wrap in enumerate(("{}", "**{}**", "*{}*", "{}_x")):
            reply = "see " + wrap.format(words) + " now\nthe end"
            expected = "see " + wrap.format(mark) + " now\nthe end"
            for at in range(1, len(reply)):
                same = _streamed(scrubber, [reply[:at], reply[at:]]) == expected
                assert same, f"key {case} in form {form}, cut at {at}, was not sent with its mark in its place"
            same = _streamed(scrubber, re.findall(r"\s*\S+", reply)) == expected
            assert same, f"key {case} in form {form}, in tokens, was not sent with its mark in its place"


def test_a_key_of_one_short_word_and_white_space_comes_with_its_mark_in_its_place_however_the_reply_is_cut():
    """A reply holding a key of one word too short to be found on its own
    and white space of its own, in each way a reply may set it off, beside
    another account's key, cut into two pieces at each place, and sent in
    pieces that start with white space, as a model's tokens do: what is sent
    is the reply with the key's mark in its place."""
    mark = "«redacted:key»"
    keys = (" " + _key(8484, size=7), "\t" + _key(8585, size=7), _key(8686, size=6) + "  ")
    for case, key in enumerate(keys):
        scrubber = redaction.Scrubber([("key", key), ("long", _key(6262))])
        for form, wrap in enumerate(("{}", "**{}**", "*{}*", "{}_x")):
            reply = "see " + wrap.format(key) + " now\nthe end"
            expected = "see " + wrap.format(mark) + " now\nthe end"
            for at in range(1, len(reply)):
                same = _streamed(scrubber, [reply[:at], reply[at:]]) == expected
                assert same, f"key {case} in form {form}, cut at {at}, was not sent with its mark in its place"
            same = _streamed(scrubber, re.findall(r"\s*\S+", reply)) == expected
            assert same, f"key {case} in form {form}, in tokens, was not sent with its mark in its place"


def test_each_character_of_a_long_reply_is_read_once_as_it_is_sent(monkeypatch):
    """A reply of a long line that a reading could change and a longer one
    of a single word, in pieces of four, scrubbed of the keys of several
    accounts whose names repeat, with a key of short words among them and
    without: each character is read once, never again with a piece after
    it, the work grows with the reply, not with the reply times its pieces,
    and the reply comes as it was."""
    reply = "\n".join((
        ("a+b &amp; c%20d \\u0041 words " * 1024)[:16 * 1024],
        "ab+cd/ef" * (128 * 1024),
        "the end",
    ))
    keys = [(f"key-{at % 3}", _key(9000 + at)) for at in range(24)]
    for case, extra in enumerate(([], [("spaced", _key(7272, size=7) + " " + _key(7373, size=6))])):
        scrubber = redaction.Scrubber(keys + extra)
        read: list[int] = []
        scrub = scrubber.text

        def _counted(text: str, scrub=scrub, read=read) -> str:
            read.append(len(text))
            return scrub(text)

        monkeypatch.setattr(scrubber, "text", _counted)
        started = time.monotonic()
        sent = _streamed(scrubber, [reply[at:at + 4] for at in range(0, len(reply), 4)])
        took = time.monotonic() - started
        same = sent == reply
        assert same, f"the long reply was not sent as it came, case {case}"
        once = sum(read) <= len(reply)
        assert once, f"the long reply's characters were read {sum(read) / len(reply):.4f} times over, case {case}"
        assert took < 15, f"sending the long reply on took {took:.1f} s, case {case}"
