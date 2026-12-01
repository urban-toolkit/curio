"""dev/116 — the ONE redactor every secret-carrying boundary calls."""

from urllib.parse import quote, quote_plus

import pytest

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
