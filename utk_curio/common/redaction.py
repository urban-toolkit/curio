"""Redact secret values out of text before it is stored or shown (dev/116).

Lives in ``utk_curio.common`` because BOTH the backend and the sandbox call
it and neither may import the other.

A connection key (``users/connection_keys.py``) exists in three places at run
time — the 0600 store, the execution request in flight, the sandbox namespace
closure — and must not gain a fourth by being *printed*: node stdout/stderr
ride the ``/exec`` response into the runtime journal, the validation runner's
tails, the Solve card and the review card. ``redact`` is the ONE helper every
such boundary calls with exactly the values that execution (or probe) was
handed — never a global scan, never a heuristic.

A value is found as written and as a URL or JSON writes it
(:func:`written_forms`), and so is each long word of it, such as the token of
``Bearer <token>`` (:func:`secret_words`). A text that still holds one once
its URL escapes, its JSON escapes and its HTML character references are read
(:func:`readings`) is replaced whole by :func:`redact_text`.
"""

from __future__ import annotations

import html
import json
import re
from typing import Iterable, Mapping
from urllib.parse import quote, quote_plus, unquote, unquote_plus

#: Values shorter than this are not redacted: replacing "abc" everywhere would
#: mangle ordinary text, and a 7-character "key" is not a credential.
MIN_REDACT_CHARS = 8

REDACTED_TEMPLATE = "«redacted:{name}»"

#: How many times :func:`readings` decodes a text's escapes, at most.
_DECODINGS = 4

#: A JSON string's escape: a character's code in four hex digits, in either
#: case, or one of the characters JSON escapes with a letter or itself.
_JSON_ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|[\"\\/bfnrt])")
_JSON_LETTERS = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


def secret_words(value: str) -> list[str]:
    """*value*, then each word of it at least :data:`MIN_REDACT_CHARS`
    long: what of a secret a text may hold on its own, such as the token of
    an ``Authorization`` header's ``Bearer <token>``."""
    return [value, *(word for word in value.split() if word != value and len(word) >= MIN_REDACT_CHARS)]


def written_forms(value: str) -> set[str]:
    """*value* as written, as a URL writes it (``quote`` with nothing safe,
    and ``quote_plus``, as ``urlencode`` writes a query, each with its
    escapes in capitals and in small letters), and as JSON writes it in a
    string (with ``/`` as written and as ``\\/``)."""
    forms = {value}
    for encoded in (quote(value, safe=""), quote_plus(value)):
        head, *escapes = encoded.split("%")
        forms |= {encoded, head + "".join("%" + escape[:2].lower() + escape[2:] for escape in escapes)}
    in_json = json.dumps(value)[1:-1]
    forms |= {in_json, in_json.replace("/", "\\/")}
    return forms


def _json_unescaped(text: str) -> str:
    """*text* with its JSON escapes read, wherever they stand: a character
    written by its code, a pair of surrogates joined, and the characters
    JSON escapes with a letter or itself."""
    if "\\" not in text:
        return text

    def _one(match: re.Match) -> str:
        escape = match.group(1)
        return chr(int(escape[1:], 16)) if escape[0] == "u" else _JSON_LETTERS[escape]

    read = _JSON_ESCAPE.sub(_one, text)
    return read.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def readings(text: str) -> list[str]:
    """*text*, and what it reads as once its escapes are decoded: its JSON
    escapes (:func:`_json_unescaped`), its HTML and XML character references
    (``html.unescape``), then its URL escapes, by ``unquote`` and by
    ``unquote_plus``, each in turn, again and again until nothing changes,
    :data:`_DECODINGS` times at most."""
    out = [text]
    for unquote_url in (unquote, unquote_plus):
        current = text
        for _ in range(_DECODINGS):
            before = current
            for decode in (_json_unescaped, html.unescape, unquote_url):
                current = decode(current)
                if current not in out:
                    out.append(current)
            if current == before:
                break
    return out


def holds(text: str, values: Iterable[str]) -> bool:
    """Whether *text* holds one of *values*, or a long word of one
    (:func:`secret_words`), in any of its :func:`written_forms`, as written or
    once its escapes are decoded (:func:`readings`). A value of any length:
    a caller that matches a short one in a URL compares it whole."""
    forms = {
        form
        for value in values if isinstance(value, str) and value
        for word in secret_words(value)
        for form in written_forms(word)
    }
    return bool(forms) and any(form in reading for reading in readings(text) for form in forms)


def redact(
    text: str | None, values: Mapping[str, str] | None, *, template: str = REDACTED_TEMPLATE,
) -> str | None:
    """Replace every occurrence of each value in *values* with *template*
    for its name (``«redacted:<name>»``): the value and each long word of it
    (:func:`secret_words`), in each of its :func:`written_forms`. Longest
    first, so a value that contains another is replaced whole. ``None``
    passes through; an empty mapping is a no-op."""
    if text is None or not values:
        return text
    if not isinstance(text, str):
        return text
    ordered = sorted(
        {
            (form, name)
            for name, value in values.items()
            if isinstance(value, str) and len(value) >= MIN_REDACT_CHARS
            for word in secret_words(value)
            for form in written_forms(word)
        },
        key=lambda item: (len(item[0]), item[0], item[1]),
        reverse=True,
    )
    out = text
    for form, name in ordered:
        if form in out:
            out = out.replace(form, template.format(name=name))
    return out


def redact_all(texts: Mapping[str, str | None], values: Mapping[str, str] | None) -> dict:
    """``redact`` over a mapping of named texts (a response's stdout/stderr)."""
    return {key: redact(text, values) for key, text in texts.items()}


def redact_text(
    text: str | None, values: Mapping[str, str] | None, *, template: str = REDACTED_TEMPLATE,
) -> str | None:
    """:func:`redact`, then *text* replaced whole by *template* for a value's
    name when it still holds that value once its escapes are decoded
    (:func:`holds`). The rule for a text that is kept, as what a probe says
    it saw is, and so for a text before it is cut: cut first, it could keep
    a part of a value no redaction recognises."""
    out = redact(text, values, template=template)
    if not isinstance(out, str) or not values:
        return out
    for name, secret in values.items():
        if isinstance(secret, str) and len(secret) >= MIN_REDACT_CHARS and holds(out, [secret]):
            return template.format(name=name)
    return out


def redact_tree(value, values: Mapping[str, str] | None):
    """*value* with every text it holds redacted by :func:`redact_text`,
    however deep in dicts, lists and tuples, a dict's keys among them. For
    what a probe says it saw."""
    if not values:
        return value
    if isinstance(value, str):
        return redact_text(value, values)
    if isinstance(value, dict):
        return {redact_tree(key, values): redact_tree(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_tree(item, values) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_tree(item, values) for item in value)
    return value
