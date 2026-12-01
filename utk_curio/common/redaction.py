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
``Bearer <token>`` (:func:`secret_words`). A value shorter than
:data:`MIN_REDACT_CHARS` is a part of many words, so it is found only where
it stands as a whole piece of a text (:func:`_whole_spans`): a URL's part,
a URL's that a query value holds among them, a header's value, a word. A
text that still holds a value once its URL escapes, its JSON escapes and
its HTML character references are read, to their end
(:func:`_each_reading`), is replaced whole by :func:`redact_text`, the rule
for a text that is kept, and :func:`redact_cut` keeps it so when it is cut;
so is one whose escapes still change it after :data:`DECODE_BUDGET`, or
whose whole pieces take more than :data:`PIECES_BUDGET` to look for.
"""

from __future__ import annotations

import bisect
import functools
import html
import json
import re
from typing import Iterable, Mapping
from urllib.parse import quote, quote_plus, unquote, unquote_plus

#: Values shorter than this are a part of many words: :func:`redact` leaves
#: them, since replacing "abc" everywhere would mangle ordinary text, and
#: :func:`redact_text` and :func:`holds` find them only where they stand as a
#: whole piece of a text (:func:`_whole_spans`).
MIN_REDACT_CHARS = 8

REDACTED_TEMPLATE = "«redacted:{name}»"

#: The most characters the readings of one text decode in all, every round
#: of every decoder that changed it together (:func:`_each_reading`). Every
#: decoding that changes a text shortens it, so its readings come to an end;
#: this bounds their cost. A text whose escapes still change it once this
#: much is decoded holds every value sought (:func:`holds`): it is replaced
#: whole by :func:`redact_text`.
DECODE_BUDGET = 8 * 1024 * 1024
#: The most work the search for a short value's whole pieces does for one
#: text, all its readings together (:func:`_whole_spans`): a unit for each
#: place a form stands between two edges of a piece, and a word's length,
#: at least 64, for each word whose pieces are read. A text that takes more
#: holds every value sought, as one whose escapes still change it does.
PIECES_BUDGET = 1024 * 1024
#: How deep a URL a query or fragment value holds is read as a URL itself
#: (:func:`_url_parts`), as a sign-in page's ``next=`` holds the request.
_NESTED_URLS = 4

#: A JSON string's escape: a character's code in four hex digits, in either
#: case, or one of the characters JSON escapes with a letter or itself.
_JSON_ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|[\"\\/bfnrt])")
_JSON_LETTERS = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}

#: A word of a text: a run of characters that are neither white space nor
#: the marks that set a word off in prose, JSON or markup (quotes, brackets
#: and commas).
_WORD = re.compile(r"[^\s\"'`()\[\]{}<>,]+")
#: What a word may end with as a sentence's punctuation, which is no part of it.
_SENTENCE_MARKS = ".:;!?"
#: A URL's scheme, as ``urlsplit`` reads one.
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:")
#: What stands right before and right after every whole piece of a text that
#: is not at its start or end: white space and the marks that end a word
#: (:data:`_WORD`), a sentence's punctuation, and the marks that split a URL
#: (:func:`_url_parts`).
_EDGES = r"\s\"'`()\[\]{}<>,/?#&=;:@.!"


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


class _Unsettled(Exception):
    """The readings of a text decoded :data:`DECODE_BUDGET` characters while
    its escapes still changed it."""


def _each_reading(text: str):
    """*text*, then each new reading of it, as each is made: its JSON escapes
    read (:func:`_json_unescaped`), its HTML and XML character references
    (``html.unescape``), then its URL escapes by ``unquote``, each in turn,
    round after round until a round no longer changes it. Read again without
    the HTML references when a reading holds an ``&``, since reading them
    can join the ``&`` that splits a query to the name after it (``&copy=``),
    and again by ``unquote_plus`` when a reading holds a ``+``. Raises
    :class:`_Unsettled` once the decodings that changed it have read
    :data:`DECODE_BUDGET` characters and it still changes."""
    seen = {text}
    yield text
    work = 0
    held = {"+": "+" in text, "&": "&" in text}
    for plus, with_html in ((False, True), (False, False), (True, True), (True, False)):
        if (plus and not held["+"]) or (not with_html and not held["&"]):
            # No reading held one: this way reads each as one before did.
            continue
        url_decode = unquote_plus if plus else unquote
        decoders = (_json_unescaped, html.unescape, url_decode) if with_html else (_json_unescaped, url_decode)
        current = text
        while True:
            before = current
            for decode in decoders:
                read = decode(current)
                if read == current:
                    continue
                work += len(current)
                if work > DECODE_BUDGET:
                    raise _Unsettled
                current = read
                held["+"] = held["+"] or "+" in current
                held["&"] = held["&"] or "&" in current
                if current not in seen:
                    seen.add(current)
                    yield current
            if current == before:
                break


def _first_of(text: str, marks: str, start: int, end: int) -> int:
    """Where the first of *marks* stands in ``text[start:end]``, else *end*."""
    found = [at for at in (text.find(mark, start, end) for mark in marks) if at >= 0]
    return min(found) if found else end


#: The pattern of each set of marks :func:`_split` splits at.
_MARKS: dict[str, re.Pattern] = {}


def _split(text: str, start: int, end: int, marks: str) -> list[tuple[int, int]]:
    """The spans of ``text[start:end]`` split at each of *marks*."""
    pattern = _MARKS.get(marks) or _MARKS.setdefault(marks, re.compile("[" + re.escape(marks) + "]"))
    spans = []
    for mark in pattern.finditer(text, start, end):
        spans.append((start, mark.start()))
        start = mark.end()
    spans.append((start, end))
    return spans


def _named(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """The span, and its name and its value when an ``=`` splits it."""
    equals = text.find("=", start, end)
    return [(start, end), *(((start, equals), (equals + 1, end)) if equals >= 0 else ())]


def _query_parts(text: str, start: int, end: int, depth: int) -> list[tuple[int, int]]:
    """The pieces of a query or fragment ``text[start:end]``, split at ``&``
    and ``;``, each with its name and its value; and a value that is a URL
    itself, as a sign-in page's ``next=`` holds the request it was sent
    from, read as one too (:func:`_url_parts`), :data:`_NESTED_URLS` deep."""
    spans: list[tuple[int, int]] = []
    for piece in _split(text, start, end, "&;"):
        named = _named(text, *piece)
        spans += named
        value = named[-1]
        if depth < _NESTED_URLS and any(text.find(mark, *value) >= 0 for mark in "/?#@"):
            spans += _url_parts(text, *value, depth + 1)
    return spans


def _url_parts(text: str, start: int, end: int, depth: int = 0) -> list[tuple[int, int]]:
    """The spans of the parts of ``text[start:end]`` read as a URL, as
    ``urlsplit`` splits one: its user name and password, each label of its
    host, each path segment and each of the segment's ``;`` parameters with
    its name and its value, and each piece of its query and of its fragment
    (:func:`_query_parts`)."""
    spans: list[tuple[int, int]] = []
    scheme = _SCHEME.match(text, start, end)
    at = scheme.end() if scheme else start
    if text.startswith("//", at, end):
        net = at + 2
        net_end = _first_of(text, "/?#", net, end)
        host = net
        user_end = text.rfind("@", net, net_end)
        if user_end >= 0:
            colon = text.find(":", net, user_end)
            spans += [(net, colon), (colon + 1, user_end)] if colon >= 0 else [(net, user_end)]
            host = user_end + 1
        if text.startswith("[", host, net_end):
            close = text.find("]", host, net_end)
            spans += _split(text, host + 1, close if close >= 0 else net_end, ".")
        else:
            colon = text.rfind(":", host, net_end)
            spans += _split(text, host, colon if colon > host else net_end, ".")
        at = net_end
    path_end = _first_of(text, "?#", at, end)
    for segment in _split(text, at, path_end, "/"):
        spans.append(segment)
        for parameter in _split(text, segment[0], segment[1], ";"):
            spans += _named(text, *parameter)
    if path_end < end and text[path_end] == "?":
        query_end = _first_of(text, "#", path_end + 1, end)
        spans += _query_parts(text, path_end + 1, query_end, depth)
        path_end = query_end
    if path_end < end:
        spans += _query_parts(text, path_end + 1, end, depth)
    return spans


def _stripped(text: str, start: int, end: int) -> int:
    """The end of the word ``text[start:end]`` less the sentence's
    punctuation it ends with."""
    while end > start and text[end - 1] in _SENTENCE_MARKS:
        end -= 1
    return end


def _word_pieces(text: str, start: int, end: int) -> set[tuple[int, int]]:
    """The whole pieces of the word ``text[start:end]``: the word, the word
    less the sentence's punctuation it ends with, and, of each of those, the
    parts of the URL it is (:func:`_url_parts`) and the pieces of the query
    it is (:func:`_query_parts`)."""
    pieces: set[tuple[int, int]] = set()
    for word_end in {end, _stripped(text, start, end)} - {start}:
        pieces.add((start, word_end))
        pieces.update(_url_parts(text, start, word_end))
        pieces.update(_query_parts(text, start, word_end, 0))
    return pieces


@functools.lru_cache(maxsize=1024)
def _bounded(form: str) -> re.Pattern:
    """Where *form* starts between two edges of a piece (:data:`_EDGES`, or
    the text's start and end), overlapping places among them: the only
    places it can stand whole."""
    return re.compile(rf"(?:(?<=[{_EDGES}])|\A)(?=({re.escape(form)})(?:[{_EDGES}]|\Z))")


def _spend(spent: list[int], units: int) -> None:
    """Count *units* of work against :data:`PIECES_BUDGET`."""
    spent[0] += units
    if spent[0] > PIECES_BUDGET:
        raise _Unsettled


def _whole_spans(text: str, forms: Iterable[str], spent: list[int], *, first: bool = False) -> list[tuple[int, int]]:
    """Where one of *forms* stands in *text* as a whole piece of it: the
    whole text, as a header's value is, or a whole piece of one of its words
    (:data:`_WORD`, :func:`_word_pieces`). Only the places a form stands
    between two edges of a piece are looked at, and each word's pieces are
    read once; the work counts against :data:`PIECES_BUDGET` in *spent*,
    which raises :class:`_Unsettled` past it. With *first*, the first place
    found."""
    present = [form for form in dict.fromkeys(forms) if form and form in text]
    if not present:
        return []
    spans = {(0, len(text))} if text in present else set()
    if first and spans:
        return sorted(spans)
    starts: list[int] = []
    words: list[tuple[int, int]] = []
    pieces_of: dict[int, set[tuple[int, int]]] = {}
    for form in present:
        for place in _bounded(form).finditer(text):
            start, end = place.span(1)
            _spend(spent, 1)
            if not words:
                words = [word.span() for word in _WORD.finditer(text)]
                starts = [word[0] for word in words]
            at = bisect.bisect_right(starts, start) - 1
            if at < 0 or end > words[at][1]:
                continue
            word_start, word_end = words[at]
            if start == word_start and end in (word_end, _stripped(text, word_start, word_end)):
                spans.add((start, end))
            else:
                if word_start not in pieces_of:
                    _spend(spent, max(word_end - word_start, 64))
                    pieces_of[word_start] = _word_pieces(text, word_start, word_end)
                if (start, end) in pieces_of[word_start]:
                    spans.add((start, end))
            if first and spans:
                return sorted(spans)
    return sorted(spans)


def _forms_by_name(values: Mapping[str, str]) -> dict[str, tuple[set[str], set[str]]]:
    """For each value of *values* by its name, the forms a text holds it in
    anywhere (those of a value of :data:`MIN_REDACT_CHARS` or more, and of
    each long word of it) and those it holds it in only where they stand
    whole (a shorter value's)."""
    out = {}
    for name, value in values.items():
        if not isinstance(value, str) or not value:
            continue
        if len(value) >= MIN_REDACT_CHARS:
            out[name] = ({form for word in secret_words(value) for form in written_forms(word)}, set())
        else:
            out[name] = (set(), written_forms(value))
    return out


def _held_name(text: str, values: Mapping[str, str]) -> str | None:
    """The name of the first of *values* that *text* holds in a form the
    redactor reads, as written or once its escapes are read
    (:func:`_each_reading`): a value of :data:`MIN_REDACT_CHARS` or more,
    or a long word of one, anywhere; a shorter value where it stands whole
    (:func:`_whole_spans`). A text whose escapes still change it after
    :data:`DECODE_BUDGET`, or whose whole pieces take more than
    :data:`PIECES_BUDGET` to look for, holds the first value. None when it
    holds none."""
    sought = _forms_by_name(values)
    if not sought or not isinstance(text, str):
        return None
    spent = [0]
    try:
        for reading in _each_reading(text):
            for name, (anywhere, whole) in sought.items():
                if any(form in reading for form in anywhere) or (
                    whole and _whole_spans(reading, whole, spent, first=True)
                ):
                    return name
    except _Unsettled:
        return next(iter(sought))
    return None


def holds(text: str, values: Iterable[str]) -> bool:
    """Whether *text* holds one of *values* in a form the redactor reads, as
    written or once its escapes are read to their end (:func:`_held_name`):
    a value of :data:`MIN_REDACT_CHARS` or more, or a long word of one,
    anywhere in it; a shorter value only where it stands as a whole piece of
    it (a URL's part, a header's value, a word). A text whose escapes still
    change it after :data:`DECODE_BUDGET`, or whose whole pieces take more
    than :data:`PIECES_BUDGET` to look for, holds them all."""
    return _held_name(text, {str(at): value for at, value in enumerate(values)}) is not None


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


def _redact_whole_pieces(text: str, values: Mapping[str, str], template: str) -> str:
    """*text* with each value of *values* shorter than
    :data:`MIN_REDACT_CHARS` replaced by *template* for its name where one
    of its :func:`written_forms` stands as a whole piece (:func:`_whole_spans`),
    from the start, the longest where several start together. Raises
    :class:`_Unsettled` past :data:`PIECES_BUDGET`."""
    named = {
        form: name
        for name, value in values.items()
        if isinstance(value, str) and 0 < len(value) < MIN_REDACT_CHARS
        for form in written_forms(value)
    }
    if not named:
        return text
    parts: list[str] = []
    reached = 0
    for start, end in sorted(_whole_spans(text, named, [0]), key=lambda span: (span[0], -span[1])):
        if start >= reached:
            parts += [text[reached:start], template.format(name=named[text[start:end]])]
            reached = end
    return "".join([*parts, text[reached:]])


def redact_text(
    text: str | None, values: Mapping[str, str] | None, *, template: str = REDACTED_TEMPLATE,
    whole: str | None = None,
) -> str | None:
    """:func:`redact`, then each value shorter than :data:`MIN_REDACT_CHARS`
    taken out where it stands whole, then *text* replaced whole when it still
    holds a value once its escapes are read to their end
    (:func:`_held_name`): by *whole* when given, else *template* for the
    value's name. So is a text whose whole pieces take more than
    :data:`PIECES_BUDGET` to look for. The rule for a text that is kept, as
    what a probe says it saw is, and so for a text before it is cut
    (:func:`redact_cut`): cut first, it could keep a part of a value no
    redaction recognises."""
    out = redact(text, values, template=template)
    if not isinstance(out, str) or not values:
        return out
    try:
        out = _redact_whole_pieces(out, values, template)
    except _Unsettled:
        name = next(
            (name for name, value in values.items() if isinstance(value, str) and 0 < len(value) < MIN_REDACT_CHARS),
            None,
        )
    else:
        name = _held_name(out, values)
    if name is None:
        return out
    return whole if whole is not None else template.format(name=name)


def redact_cut(
    text: str | None, values: Mapping[str, str] | None, limit: int, *, template: str = REDACTED_TEMPLATE,
) -> str:
    """*text* as a text kept to *limit* characters keeps it: redacted
    (:func:`redact_text`), then cut. A cut can end a longer word right after
    a short value that the word held only as a part of it, which then stands
    whole at the end: a cut that holds a value so (:func:`_held_name`) is
    replaced whole by *template* for the value's name."""
    kept = redact_text("" if text is None else str(text), values, template=template) or ""
    cut = kept[:limit]
    if cut == kept or not values:
        return cut
    name = _held_name(cut, values)
    return cut if name is None else template.format(name=name)[:limit]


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
