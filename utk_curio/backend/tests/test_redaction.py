"""dev/116 — the ONE redactor every secret-carrying boundary calls."""

from urllib.parse import quote, quote_plus

import pytest

from utk_curio.backend.tests._support.short_keys import SHORT, WHOLE, WITHIN, forms, pieces_word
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
