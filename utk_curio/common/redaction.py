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
``Bearer <token>`` (:func:`secret_words`).
"""

from __future__ import annotations

import json
from typing import Iterable, Mapping
from urllib.parse import quote, quote_plus, unquote, unquote_plus

#: Values shorter than this are not redacted: replacing "abc" everywhere would
#: mangle ordinary text, and a 7-character "key" is not a credential.
MIN_REDACT_CHARS = 8

REDACTED_TEMPLATE = "«redacted:{name}»"

#: How many times :func:`readings` decodes a text's URL escapes, at most.
_DECODINGS = 4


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


def readings(text: str) -> list[str]:
    """*text*, and what it reads as once its URL escapes are decoded, by
    ``unquote`` and by ``unquote_plus``, again and again until nothing
    changes, :data:`_DECODINGS` times at most."""
    out = [text]
    for decode in (unquote, unquote_plus):
        current = text
        for _ in range(_DECODINGS):
            decoded = decode(current)
            if decoded == current:
                break
            if decoded not in out:
                out.append(decoded)
            current = decoded
    return out


def holds(text: str, values: Iterable[str]) -> bool:
    """Whether *text* holds one of *values*, or a long word of one
    (:func:`secret_words`), in any of its :func:`written_forms`, as written or
    once its escapes are decoded (:func:`readings`)."""
    forms = {
        form
        for value in values if isinstance(value, str) and value
        for word in secret_words(value)
        for form in written_forms(word)
    }
    return bool(forms) and any(form in reading for reading in readings(text) for form in forms)


def redact(text: str | None, values: Mapping[str, str] | None) -> str | None:
    """Replace every occurrence of each value in *values* with
    ``«redacted:<name>»``: the value and each long word of it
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
            out = out.replace(form, REDACTED_TEMPLATE.format(name=name))
    return out


def redact_all(texts: Mapping[str, str | None], values: Mapping[str, str] | None) -> dict:
    """``redact`` over a mapping of named texts (a response's stdout/stderr)."""
    return {key: redact(text, values) for key, text in texts.items()}


def redact_text(text: str | None, values: Mapping[str, str] | None) -> str | None:
    """:func:`redact`, then *text* replaced whole when it still holds one of
    *values* once its escapes are decoded (:func:`holds`). The rule for a
    text that is kept, as what a probe says it saw is, and so for a text
    before it is cut: cut first, it could keep a part of a value no
    redaction recognises."""
    out = redact(text, values)
    if not isinstance(out, str) or not values:
        return out
    for name, secret in values.items():
        if isinstance(secret, str) and len(secret) >= MIN_REDACT_CHARS and holds(out, [secret]):
            return REDACTED_TEMPLATE.format(name=name)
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
