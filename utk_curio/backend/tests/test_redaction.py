"""dev/116 — the ONE redactor every secret-carrying boundary calls."""

from urllib.parse import quote, quote_plus

import pytest

from utk_curio.backend.tests._support.short_keys import (
    PLAIN_SHORT,
    SHORT,
    WHOLE,
    WITHIN,
    cut_on_it,
    forms,
    pieces_word,
)
from utk_curio.common import redaction
from utk_curio.common.redaction import MIN_REDACT_CHARS, redact, redact_all

#: A fake key with characters a URL escapes: no test holds a real key.
ESCAPED = "fake+key/v4lue=0123"


def _json_escaped(value: str, digits: str = "x") -> str:
    """*value* with each character in JSON's escape of four hex digits
    (``u`` after a backslash), in small letters or, with *digits* ``X``, in
    capitals."""
    return "".join(chr(92) + "u" + format(ord(character), "04" + digits) for character in value)


def _html_referenced(value: str) -> str:
    """*value* with each character an HTML or XML character reference,
    decimal and hex in turn."""
    return "".join(
        f"&#{ord(character)};" if at % 2 else f"&#x{ord(character):x};" for at, character in enumerate(value)
    )


@pytest.mark.parametrize("digits", ["x", "X"], ids=["small", "capitals"])
def test_a_text_that_holds_a_value_in_json_escapes_is_replaced_whole(digits):
    text = f"the key {_json_escaped(ESCAPED, digits)} is not valid"
    assert redaction.redact_text(text, {"v": ESCAPED}) == "«redacted:v»"


def test_a_value_json_escapes_in_part_or_after_a_url_escape_is_found():
    half = len(ESCAPED) // 2
    assert redaction.holds(ESCAPED[:half] + _json_escaped(ESCAPED[half:]), [ESCAPED])
    assert redaction.holds(_json_escaped(quote(ESCAPED, safe="")), [ESCAPED])
    assert redaction.holds(quote(_json_escaped(ESCAPED), safe=""), [ESCAPED])


def test_a_text_that_holds_a_value_in_html_references_is_replaced_whole():
    text = f"<title>{_html_referenced(ESCAPED)}</title>"
    assert redaction.redact_text(text, {"v": ESCAPED}) == "«redacted:v»"


def test_a_value_is_replaced_as_a_url_writes_it_too():
    small = "fake%2bkey%2fv4lue%3d0123"
    text = f"{ESCAPED} {quote(ESCAPED, safe='')} {quote_plus(ESCAPED)} {small}"
    assert redact(text, {"census": ESCAPED}) == " ".join(["«redacted:census»"] * 4)


def test_the_token_of_a_value_is_replaced_on_its_own_too():
    """``Bearer <token>``: the token alone is the secret too."""
    values = {"auth": "Bearer fake-bearer-0123456789"}
    assert redact("echoed fake-bearer-0123456789 back", values) == "echoed «redacted:auth» back"


def test_the_texts_a_tree_holds_are_redacted_however_deep():
    tree = {"detail": f"k={ESCAPED}", "sampleKeys": [ESCAPED, "ok"], ESCAPED: [(f"x {ESCAPED}",)], "rows": 3}
    assert redaction.redact_tree(tree, {"v": ESCAPED}) == {
        "detail": "k=«redacted:v»", "sampleKeys": ["«redacted:v»", "ok"],
        "«redacted:v»": [("x «redacted:v»",)], "rows": 3,
    }


def test_a_text_is_redacted_whole_before_it_is_cut_when_it_holds_a_value_escaped_twice():
    """Cut first, the text would keep a part of the value no redaction
    recognises."""
    twice = quote(quote_plus(ESCAPED), safe="")
    assert redaction.redact_text("x" * 190 + twice, {"v": ESCAPED})[:200] == "«redacted:v»"
    assert redaction.redact_text(f"a {ESCAPED} b", {"v": ESCAPED}) == "a «redacted:v» b"


def test_a_text_that_holds_a_value_escaped_twice_is_replaced_whole():
    twice = quote(quote(ESCAPED, safe=""), safe="")
    tree = {"finalUrl": f"https://x.example/login?next=%2Fdata%3Fk%3D{twice}"}
    assert redaction.redact_tree(tree, {"v": ESCAPED}) == {"finalUrl": "«redacted:v»"}


def test_values_are_replaced_by_name_longest_first():
    values = {"census": "abcdefgh1234", "inner": "abcdefgh"}
    text = "key=abcdefgh1234 and abcdefgh again"
    assert redact(text, values) == "key=«redacted:census» and «redacted:inner» again"


def test_short_values_none_and_empty_pass_through():
    assert redact("x" * 5, {"k": "x" * (MIN_REDACT_CHARS - 1)}) == "x" * 5
    assert redact(None, {"k": "abcdefgh"}) is None
    assert redact("keep me", {}) == "keep me"
    assert redact("keep me", None) == "keep me"
    assert redact(42, {"k": "abcdefgh"}) == 42  # non-text is returned untouched


def test_redact_all_maps_named_texts():
    out = redact_all({"stdout": "tok ZZZZZZZZZ", "stderr": None}, {"t": "ZZZZZZZZZ"})
    assert out == {"stdout": "tok «redacted:t»", "stderr": None}


# -- a value shorter than 8 characters ----------------------------------------


@pytest.mark.parametrize("text", WHOLE)
def test_a_short_value_is_taken_out_where_a_url_holds_it_whole(text):
    """A value under 8 characters is a part of many words: it is taken out
    where it stands as a whole piece of a URL, as the redirect check reads
    one (a path segment or one of its parameters, a query piece, name or
    value, a host label, a user name or a password), as written or once its
    escapes are read."""
    out = redaction.redact_text(text, {"k": SHORT})
    assert not any(form in out for form in forms(SHORT)), out


def test_a_text_full_of_a_short_value_is_redacted_in_time_that_grows_with_it():
    """An answer of 256 KiB that a short value fills, word after word: each
    goes, in time that grows with the text, not with its square."""
    import time

    text = f"{SHORT} " * (256 * 1024 // (len(SHORT) + 1))
    started = time.monotonic()
    out = redaction.redact_text(text, {"k": SHORT})
    took = time.monotonic() - started
    assert not redaction.holds(out, [SHORT]), out[:200]
    assert took < 20, f"redacting it took {took:.1f} s"


def test_a_text_whose_pieces_are_much_work_is_read_within_a_bound():
    """A short value before a URL of many nested pieces, whose escapes go
    deep, so its readings are many: looking for the value's whole pieces in
    all of them is bounded work, and a text past the bound holds the value."""
    import time

    text = pieces_word()
    started = time.monotonic()
    out = redaction.redact_text(text, {"k": SHORT})
    redaction.holds(text, [SHORT])
    took = time.monotonic() - started
    assert out == "«redacted:k»" or not redaction.holds(out, [SHORT]), out[:200]
    assert took < 5, f"it took {took:.1f} s"


@pytest.mark.parametrize("text", WITHIN)
def test_a_short_value_within_a_longer_word_is_kept_while_a_whole_one_goes(text):
    assert redaction.redact_text(f"{text} {SHORT}", {"k": SHORT}) == f"{text} «redacted:k»"


@pytest.mark.parametrize("text, kept", [
    (SHORT, "«redacted:k»"),
    (f"Bearer {SHORT}", "Bearer «redacted:k»"),
    (f"the key '{SHORT}' is not valid.", "the key '«redacted:k»' is not valid."),
    (f"invalid key: {SHORT}.", "invalid key: «redacted:k»."),
    ('{"key": "' + SHORT + '", "n": 1}', '{"key": "«redacted:k»", "n": 1}'),
    (f"<title>{SHORT}</title>", "<title>«redacted:k»</title>"),
    (f"key={SHORT}&x=1 and x{SHORT}y", "key=«redacted:k»&x=1 and x" + SHORT + "y"),
], ids=["whole text", "header word", "quoted", "sentence", "json", "markup", "query and longer word"])
def test_a_short_value_is_taken_out_where_prose_json_or_markup_holds_it_whole(text, kept):
    """A header's value, a word of a sentence, a JSON string and a markup's
    text: each holds the value whole, which is taken out where it stands."""
    assert redaction.redact_text(text, {"k": SHORT}) == kept


# -- escapes read to the end --------------------------------------------------


def _escaped(value: str, times: int, escape) -> str:
    for _ in range(times):
        value = escape(value)
    return value


@pytest.mark.parametrize("escape", [lambda value: quote(value, safe=""), quote_plus], ids=["quote", "quote_plus"])
def test_a_value_escaped_six_times_is_found(escape):
    text = f"https://x.example/login?next={_escaped(ESCAPED, 6, escape)}"
    assert redaction.holds(text, [ESCAPED])
    assert redaction.redact_text(text, {"v": ESCAPED}) == "«redacted:v»"


def test_a_value_in_six_layers_of_mixed_escapes_is_found():
    """Two layers of JSON's escapes, under two of HTML's character
    references, under two URL escapes: each read in turn."""
    layered = _json_escaped(_json_escaped(ESCAPED))
    layered = _html_referenced(_html_referenced(layered))
    text = quote(quote(layered, safe=""), safe="")
    assert redaction.holds(text, [ESCAPED])
    assert redaction.redact_text(f"next={text}", {"v": ESCAPED}) == "«redacted:v»"


def _quoted_times(value: str, times: int) -> str:
    """*value* escaped *times* times by ``quote``, written at once: each
    escape of a character is ``%``, then ``25`` once for each time after
    the first, then the character's code."""
    return "".join(
        character if quote(character, safe="") == character
        else "%" + "25" * (times - 1) + quote(character, safe="")[1:]
        for character in value
    )


def test_a_text_whose_escapes_still_read_otherwise_after_the_bound_is_replaced_whole():
    """However deep a value's escapes go, a text is read until its escapes
    no longer change it, within a bound of work: one that still reads
    otherwise then is replaced whole. An ordinary answer of 256 KiB, its
    escapes read, is kept as it is."""
    assert _quoted_times(ESCAPED, 3) == quote(quote(quote(ESCAPED, safe=""), safe=""), safe="")
    deep = f"next={_quoted_times(ESCAPED, 20000)}"
    assert redaction.holds(deep, [ESCAPED])
    assert redaction.redact_text(deep, {"v": ESCAPED}) == "«redacted:v»"
    row = '{"name": "caf\\u00e9 %C3%A9 &amp; tea", "link": "https://x.example/a%2Fb?q=1%262"}, '
    ordinary = "[" + row * (256 * 1024 // len(row)) + "{}]"
    assert redaction.redact_text(ordinary, {"v": ESCAPED}) == ordinary


def test_an_ordinary_answer_with_escaped_line_breaks_is_kept_as_it_is():
    """An answer of 256 KiB whose JSON escapes a line break, a tab and a
    quote, with a query that holds ``+`` and ``&``: read every way the
    redactor reads a text, within its bound, it holds no value and is kept."""
    row = '{"note": "one\\ntwo\\tthree \\"four\\"", "link": "https://x.example/a?q=1+2&b=%2F"}, '
    ordinary = "[" + row * (256 * 1024 // len(row)) + "{}]"
    assert redaction.redact_text(ordinary, {"v": ESCAPED}) == ordinary


# -- the token of a scheme and a token ----------------------------------------

#: A key's value as an ``Authorization`` header sends it: a scheme, then a
#: fake token shorter than 8 characters.
BEARER = f"Bearer {SHORT}"


@pytest.mark.parametrize("text", WHOLE)
def test_the_short_token_of_a_scheme_and_a_token_is_taken_out_where_a_url_holds_it_whole(text):
    """The words of a value after its first, a scheme's token, are a
    secret of their own: one under 8 characters is taken out where it
    stands whole, as a short value is."""
    out = redaction.redact_text(text, {"auth": BEARER})
    assert not any(form in out for form in forms(SHORT)), out
    assert redaction.holds(text, [BEARER])


def test_the_short_token_of_a_scheme_and_a_token_is_taken_out_of_prose_and_the_scheme_is_kept():
    text = f"Bearer tokens are refused: {SHORT} is not valid, x{SHORT}y is kept."
    assert redaction.redact_text(text, {"auth": BEARER}) == (
        f"Bearer tokens are refused: «redacted:auth» is not valid, x{SHORT}y is kept."
    )


@pytest.mark.parametrize("values", [{"k": "ab"}, {"auth": "Bearer ab"}], ids=["a short key", "a short token"])
def test_a_word_of_many_whole_pieces_before_a_long_run_of_marks_is_read_in_time_that_grows_with_it(values):
    """A word of 64,000 characters: a short value whole in each of its
    7,000 path segments, then a sentence's marks. Its pieces are taken out
    in time that grows with the word, not with its square."""
    import time

    text = "ab/" * 7000 + "!" * 43000
    started = time.monotonic()
    out = redaction.redact_text(text, values)
    held = redaction.holds(text, list(values.values()))
    took = time.monotonic() - started
    assert held and not redaction.holds(out, list(values.values())), out[:80]
    assert took < 10, f"reading it took {took:.1f} s"


def test_a_text_whose_pieces_are_past_the_bound_holds_a_short_token_too():
    """A text that holds the token before a URL of more pieces than the
    redactor's bound reads: it holds the token, and is replaced whole."""
    text = f"{SHORT}./?" + "&/" * (128 * 1024)
    assert redaction.redact_text(text, {"auth": BEARER}) == "«redacted:auth»"
    assert redaction.holds(text, [BEARER])


# -- a short value that holds separators --------------------------------------


@pytest.mark.parametrize("key, text", [
    ("a/k3", "https://cdn.example.net/a/k3/file"),
    ("a/k3", "https://cdn.example.net/file?next=/a/k3"),
    ("k3.y4", "https://k3.y4.cdn.example.net/file"),
    ("k3 y4", "the key k3 y4 is not valid."),
    ("k3,y4", 'the key "k3,y4" is not valid.'),
], ids=["path segments", "a query value's path", "host labels", "two words", "a list"])
def test_a_short_value_that_holds_separators_is_taken_out_where_it_stands_whole(key, text):
    """Where it starts a piece of the text and ends one: a run of a URL's
    pieces, or of words."""
    out = redaction.redact_text(text, {"k": key})
    assert key not in out and "«redacted:k»" in out, out
    assert redaction.holds(text, [key])


@pytest.mark.parametrize("key, text", [
    ("a/k3", "https://cdn.example.net/v.a/k3/file"),
    ("a/k3", "https://cdn.example.net/a/k3.csv"),
    ("k3,y4", "the key v.k3,y4 is not valid."),
    ("k3,y4", "the key k3,y4.z is not valid."),
], ids=["starts within a segment", "ends within a segment", "starts within a word", "ends within a word"])
def test_a_short_value_that_holds_separators_is_kept_where_a_longer_piece_holds_it(key, text):
    assert redaction.redact_text(text, {"k": key}) == text
    assert not redaction.holds(text, [key])


# -- a text's words, listed once -----------------------------------------------


def test_the_words_of_a_text_are_listed_once_whatever_the_number_of_values(monkeypatch):
    """Short values that each stand between two edges, none whole: the
    redactor lists the words of each text it reads once, for every value
    together."""
    import collections

    listed = collections.Counter()
    words = redaction._WORD

    class _Counting:
        def finditer(self, text, *args):
            listed[text] += 1
            return words.finditer(text, *args)

    monkeypatch.setattr(redaction, "_WORD", _Counting())
    text = "x.ab1.y x.cd2.y x.ef3.y"
    values = {"a": "ab1", "b": "cd2", "c": "ef3"}
    assert redaction.redact_text(text, values) == text
    assert listed and max(listed.values()) == 1, listed


# -- a placeholder a keyless server takes --------------------------------------


@pytest.mark.parametrize("placeholder", ["none", "None", "no-key", "ollama", "EMPTY", "lm-studio", "sk-no-key-required"])
def test_a_placeholder_a_keyless_server_takes_is_no_secret(placeholder):
    """A key a keyless LLM server takes in a real one's place, as its own
    docs and Curio's give it, in any case: no text loses the word."""
    text = f"{placeholder} of the tools answered; the model {placeholder} said so."
    assert redaction.redact_text(text, {"llm-api-key": placeholder}) == text
    assert redaction.redact(text, {"llm-api-key": placeholder}) == text
    assert not redaction.holds(text, [placeholder])


# -- escapes read in part ------------------------------------------------------

#: A fake key that holds backslashes, each before a letter JSON escapes with
#: one (``n``, ``t``).
BACKSLASHED = "fake" + chr(92) + "nk3y" + chr(92) + "t0123"


@pytest.mark.parametrize("escaped", ["first", "second"])
def test_a_key_whose_backslashes_a_text_escapes_in_part_is_found(escaped):
    """A writer that escaped some of a key's backslashes and not others:
    the key is found, and the text is replaced whole."""
    at = BACKSLASHED.index(chr(92)) if escaped == "first" else BACKSLASHED.rindex(chr(92))
    text = BACKSLASHED[:at] + chr(92) + BACKSLASHED[at:]
    assert redaction.holds(f"key={text}", [BACKSLASHED])
    assert redaction.redact_text(f"the key {text} is not valid", {"v": BACKSLASHED}) == "«redacted:v»"


def test_a_key_after_a_backslash_with_one_of_its_letters_escaped_is_found():
    """A text that writes a backslash right before a key, whose first
    letter JSON would read with it, and another of the key's letters in
    JSON's escape: the key is found."""
    key = "nfake-k3y-0123"
    text = "x" + chr(92) + "n" + chr(92) + "u0066" + key[2:]
    assert redaction.holds(text, [key])
    assert redaction.redact_text(text, {"v": key}) == "«redacted:v»"


# -- The end of a text, kept to a number of characters -------------------------


def test_a_kept_tail_never_starts_on_a_short_key_that_a_longer_word_held():
    """A cut that keeps the end of a text can start a longer word right at a
    short key the word held only as a part of it, which then stands whole
    at the start: the kept tail holds it in no form the redactor reads."""
    text = cut_on_it(9000, 4000)
    assert not redaction.holds(text, [PLAIN_SHORT])
    assert redaction.holds(text[-4000:], [PLAIN_SHORT])
    kept = redaction.redact_tail(text, {"pin": PLAIN_SHORT}, 4000)
    assert not redaction.holds(kept, [PLAIN_SHORT]), kept[:40]
    assert len(kept) <= 4000


@pytest.mark.parametrize("text, end", [
    ("a" + chr(92) * 2 + "u006b3y4 then the rest", chr(92) + "u006b3y4 then the rest"),
    ("see x//k3y4.example/p for more", "//k3y4.example/p for more"),
], ids=["an escape split", "a url read anew"])
def test_a_kept_tail_whose_cut_reads_its_start_anew_holds_no_short_key(text, end):
    """A cut can split an escape, or start a word that is then read as
    another URL: the tail is read as it is kept."""
    assert text.endswith(end)
    assert not redaction.holds(text, [PLAIN_SHORT])
    assert redaction.holds(end, [PLAIN_SHORT])
    kept = redaction.redact_tail(text, {"pin": PLAIN_SHORT}, len(end))
    assert not redaction.holds(kept, [PLAIN_SHORT]), kept
    assert len(kept) <= len(end)


def test_a_long_key_a_cut_would_split_is_taken_out_before_the_cut():
    """Cut first, the tail would keep a part of the key that no redaction
    recognises."""
    key = "fake-long-k3y-0123456789"
    text = "the key " + key + " was refused"
    end = key[6:] + " was refused"
    kept = redaction.redact_tail(text, {"v": key}, len(end))
    assert key[6:] not in kept, kept
    assert not redaction.holds(kept, [key]), kept


def test_a_kept_tail_with_no_key_to_take_out_is_the_texts_last_characters():
    text = cut_on_it(9000, 4000)
    assert redaction.redact_tail(text, None, 4000) == text[-4000:]
    assert redaction.redact_tail(text, {}, 4000) == text[-4000:]
    assert redaction.redact_tail(text, {"llm": "none"}, 4000) == text[-4000:]
    assert redaction.redact_tail("short", {"pin": PLAIN_SHORT}, 4000) == "short"
    assert redaction.redact_tail(None, {"pin": PLAIN_SHORT}, 10) == ""
    traceback = (
        "Traceback (most recent call last):\n" + "  File x, line 1\n" * 400
        + "ValueError: bad " + PLAIN_SHORT + "z column"
    )
    assert redaction.redact_tail(traceback, {"pin": PLAIN_SHORT}, 4000) == traceback[-4000:]


# -- The lines a node printed --------------------------------------------------


def test_each_line_a_node_printed_holds_no_key_and_only_a_line_that_held_one_goes():
    """Each line is kept by the rule for a kept text: a short key standing
    whole is taken out, and a line that still holds a key once its escapes
    are read is replaced whole, and no other line."""
    twice = quote(quote(ESCAPED, safe=""), safe="")
    text = f"first line\nnext={twice}\n\nthe pin is {PLAIN_SHORT} here\nlast line\n"
    lines = redaction.redact_lines(text, {"v": ESCAPED, "pin": PLAIN_SHORT})
    assert lines == ["first line", "«redacted:v»", "the pin is «redacted:pin» here", "last line"]


def test_a_printed_line_cut_to_its_bound_never_ends_on_a_short_key():
    line = "A" * 30 + " " + PLAIN_SHORT + "zzzz"
    assert not redaction.holds(line, [PLAIN_SHORT])
    assert redaction.holds(line[:35], [PLAIN_SHORT])
    lines = redaction.redact_lines(line + "\nnext\n", {"pin": PLAIN_SHORT}, limit=35, count=1)
    assert len(lines) == 1 and len(lines[0]) <= 35, lines
    assert not redaction.holds(lines[0], [PLAIN_SHORT]), lines


def test_a_long_output_is_kept_line_by_line():
    """Each line's escapes are read within a budget of its own: an output
    whose escapes, read whole, would take more than the budget keeps its
    lines."""
    line = "a " + chr(92) + '"b %41 &amp; c+d ' + chr(92) + "n end"
    text = "\n".join([line] * 60_000)
    assert redaction.redact_text(text, {"v": ESCAPED}) == "«redacted:v»"
    lines = redaction.redact_lines(text, {"v": ESCAPED})
    assert len(lines) == 60_000 and set(lines) == {line}


def test_the_lines_of_a_run_handed_no_key_are_as_printed():
    text = "a\n\n" + "b" * 50 + "\nc\n"
    assert redaction.redact_lines(text, None) == ["a", "b" * 50, "c"]
    assert redaction.redact_lines(text, {}, limit=10, count=2) == ["a", "b" * 10]


@pytest.mark.parametrize("limit", [None, 2000])
def test_only_a_printed_line_a_reading_could_change_is_read(monkeypatch, limit):
    """A line with no escape that a reading changes, and no short key in
    it, is kept as printed: no reading of it is made. A line with one is
    read by the rule for a kept text, and so is the mark it puts in the
    line, which must hold no key either."""
    read = []
    held_name = redaction._held_name

    def reading(text, *rest, **named):
        read.append(text)
        return held_name(text, *rest, **named)

    monkeypatch.setattr(redaction, "_held_name", reading)
    plain = [f"row {at}: 12 rows read in 0.4 s, 45% done" for at in range(1000)]
    escaped = "next=a%41b"
    pin = f"the pin is {PLAIN_SHORT} here"
    lines = redaction.redact_lines("\n".join([*plain, escaped, pin]), {"pin": PLAIN_SHORT}, limit=limit)
    assert lines == [*plain, escaped, "the pin is «redacted:pin» here"]
    assert read == [escaped, "«redacted:pin»", "the pin is «redacted:pin» here"]


def test_the_lines_of_a_run_handed_no_key_are_not_read_one_at_a_time(monkeypatch):
    def read(*args, **named):
        raise AssertionError("a line was read")

    monkeypatch.setattr(redaction, "redact_text", read)
    monkeypatch.setattr(redaction, "redact_cut", read)
    text = "a\nb%41\n" + PLAIN_SHORT + "\n"
    assert redaction.redact_lines(text, None) == ["a", "b%41", PLAIN_SHORT]
    assert redaction.redact_lines(text, {"llm": "none"}, limit=2) == ["a", "b%", PLAIN_SHORT[:2]]


# -- A key of any characters ---------------------------------------------------


@pytest.mark.parametrize("size", [MIN_REDACT_CHARS + 4, MIN_REDACT_CHARS - 3], ids=["long", "short"])
def test_a_key_of_any_characters_is_taken_out_of_each_text_kept(size):
    """A key may hold any characters: each rule for a kept text finds it,
    takes it out, and raises nothing."""
    key = ("k3y" + chr(0xD800) + "abcdefghijklmnop")[:size]
    text = f"the key {key} was refused\nnext line"
    keys = {"pin": key}
    assert redaction.holds(text, [key])
    kept = [
        redaction.redact_text(text, keys),
        redaction.redact_cut(text, keys, 30),
        redaction.redact_tail(text, keys, 40),
        redaction.redact_head(text, keys, 30),
        *redaction.redact_lines(text, keys),
    ]
    if size >= MIN_REDACT_CHARS:
        kept.append(redact(text, keys))
    for out in kept:
        assert key not in out and not redaction.holds(out, [key]), out


def _kept_by_each_rule(text: str, keys: dict, limit: int) -> dict:
    """*text* as each rule for a kept or shown text keeps it, by the rule's
    name: plain ``redact`` only for keys of the floor or more, which it
    alone takes out."""
    kept = {
        "redact_text": redaction.redact_text(text, keys),
        "redact_text whole": redaction.redact_text(text, keys, template="<key>", whole="sent as " + text),
        "redact_cut": redaction.redact_cut(text, keys, limit),
        "redact_tail": redaction.redact_tail(text, keys, limit),
        "redact_head": redaction.redact_head(text, keys, limit),
        "redact_lines": "\n".join(redaction.redact_lines(text, keys)),
        "kept_cut": redaction.kept_cut(text, keys, limit),
        "kept_cut end": redaction.kept_cut(text, keys, limit, end=True),
        "kept_cut anew": redaction.kept_cut(text, keys, limit, anew=True),
    }
    if all(len(value) >= MIN_REDACT_CHARS for value in keys.values()):
        kept["redact"] = redact(text, keys)
    return kept


def _python_reads(text: str) -> str:
    """*text* with the escapes of a Python string literal read by Python's
    own codec, as one who reads a ``repr`` reads it."""
    return text.encode("latin-1", "backslashreplace").decode("unicode_escape")


# -- Each rule keeps no key, whatever the key ----------------------------------------


@pytest.mark.parametrize("case", ["a word", "a name"])
def test_each_rule_keeps_no_key_whatever_the_key_and_its_name(case):
    """Each rule for a kept text keeps no key, whatever the key and the name
    it is saved under: what stands for it holds none."""
    value = "".join(("redac", "ted")) if case == "a word" else "-".join(("fake", "named", "k3y0123"))
    keys = {"pin" if case == "a word" else value: value}
    text = f"the key {value} was refused\nnext line {value} too"
    for rule, out in _kept_by_each_rule(text, keys, 30).items():
        assert not redaction.holds(out, [value]), (rule, out)


# -- Each rule keeps no key in a form a program writes -------------------------------


@pytest.mark.parametrize("key", [
    "k3y" + chr(0xA0) + "v4lue-0123",
    "k3y'v4l" + '"' + "ue-0123",
    "k3y" + chr(0x2028) + "v4lue" + chr(0xE0001) + "-0123",
], ids=["key-1", "key-2", "key-3"])
def test_each_rule_keeps_no_key_in_a_form_a_program_writes(key):
    """A key a program wrote into a text is found where it was written,
    taken out in place by plain ``redact``, and in no text a rule keeps,
    read as its reader reads it. The first key is a guard, which passes on
    main."""
    text = f"ValueError: invalid header value {key!r} in {str({'h': key})}"
    keys = {"pin": key}
    assert redaction.holds(text, [key])
    out = redact(text, keys)
    assert repr(key)[1:-1] not in out and "«redacted:pin»" in out, out
    for rule, kept in _kept_by_each_rule(text, keys, 400).items():
        assert not redaction.holds(_python_reads(kept), [key]), (rule, kept)


def test_each_rule_keeps_no_short_key_of_the_rows_a_text_quotes():
    """A short key that stands whole in the rows a text quotes is held, and
    in no text a rule keeps, read as its reader reads it."""
    short = "".join(("q", "7x", "k"))
    rows = [{"goal": "pool", "columns": [{"name": "area" + chr(0xA0) + short, "dtype": "str"}]}]
    text = f"the result is empty; its inputs: {rows}"
    keys = {"pin": short}
    assert redaction.holds(text, [short])
    for rule, kept in _kept_by_each_rule(text, keys, 400).items():
        assert not redaction.holds(_python_reads(kept), [short]), (rule, kept)


def test_a_long_line_whose_escapes_settle_comes_back_from_the_scrubber_as_it_is():
    """A JSON answer of one line of more than a mebibyte, whose JSON, HTML
    and URL escapes each way of reading it reads in a round or two, holds no
    key: the scrubber hands it back as it is, never a key's mark in its
    place, however long the line."""
    import json

    rows = [{"url": "https://portal.test/a?b=1&c=2%20x", "name": "café + tea &amp; cake", "at": at}
            for at in range(12000)]
    line = json.dumps(rows)
    assert "\n" not in line and len(line) > 1024 * 1024
    scrubber = redaction.Scrubber([("canary", "fake-long-key-" + "0123456789" * 3)])
    kept = scrubber.text(line) == line
    assert kept, "a long line that holds no key was not handed back as it is"
