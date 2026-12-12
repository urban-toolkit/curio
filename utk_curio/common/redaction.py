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
:data:`MIN_REDACT_CHARS`, and each word of a value after its first that is
(the token of ``Bearer <token>`` again, :func:`_short_words`), is a part of
many words, so it is found only where it stands as a whole piece of a text
(:func:`_whole_spans`): from the start of a piece to the end of one, such
as a URL's part, a URL's that a query value holds among them, a header's
value, a word, or a run of them. A text that still holds a value once its
URL escapes, its JSON escapes, the escapes Python's ``repr`` writes and its
HTML character references are read, to their end, and its JSON and
``repr`` escapes in part too (:func:`_each_reading`), is
replaced whole by :func:`redact_text`, the rule for a text that is kept, and
:func:`redact_cut` keeps it so when it is cut, :func:`redact_head` when its
start is kept with no more of it read, :func:`redact_tail` when its end is
kept, and :func:`redact_lines` a line at a time, as what a node printed is
kept; so is one whose escapes still change it after
:data:`DECODE_BUDGET`, or whose whole pieces take more than
:data:`PIECES_BUDGET` to look for. :func:`kept_cut` is the rule for a cut
of a kept or shown text: the keys known taken out first, then a cut where
white space stands (:func:`cut_at_space`), which makes no key of a text
that holds none, whatever the keys, then the cut read again for the keys
known. A key a keyless server takes in a real one's place
(:data:`PLACEHOLDERS`) is no secret: nothing is taken out for it.
"""

from __future__ import annotations

import bisect
import html
import re
from typing import Callable, Iterable, Mapping
from urllib.parse import quote, quote_plus, unquote, unquote_plus

from utk_curio.common import json_text

#: Values shorter than this are a part of many words: :func:`redact` leaves
#: them, since replacing "abc" everywhere would mangle ordinary text, and
#: :func:`redact_text` and :func:`holds` find them only where they stand as a
#: whole piece of a text (:func:`_whole_spans`).
MIN_REDACT_CHARS = 8

REDACTED_TEMPLATE = "«redacted:{name}»"

#: Keys a keyless LLM server takes in a real one's place, as its own docs and
#: Curio's give them: ``none``, the ``no-key`` Curio sends for a
#: configuration with no key, Ollama's ``ollama``, LM Studio's ``lm-studio``,
#: vLLM's ``EMPTY`` and llama.cpp's ``sk-no-key-required``. Compared without
#: case or the white space around them (:func:`is_placeholder`). No secret:
#: no redaction takes one out, and no check finds one held.
PLACEHOLDERS = frozenset({"none", "no-key", "ollama", "lm-studio", "empty", "sk-no-key-required"})


def is_placeholder(value: object) -> bool:
    """Whether *value* is one of :data:`PLACEHOLDERS`, in any case."""
    return isinstance(value, str) and value.strip().casefold() in PLACEHOLDERS


def _secrets(values: Mapping[str, str] | None) -> dict[str, str]:
    """*values* by name, less what is no secret: what is not a text, an empty
    text and a placeholder (:func:`is_placeholder`)."""
    return {
        name: value for name, value in (values or {}).items()
        if isinstance(value, str) and value and not is_placeholder(value)
    }

#: The most characters the readings of one text decode in all, every round
#: of every decoder that changed it together (:func:`_each_reading`). Every
#: decoding that changes a text shortens it, so its readings come to an end;
#: this bounds their cost. A text whose escapes still change it once this
#: much is decoded holds every value sought (:func:`holds`): it is replaced
#: whole by :func:`redact_text`.
DECODE_BUDGET = 8 * 1024 * 1024
#: The most work the search for a short value's whole pieces does for one
#: text, all its readings together, or for the texts of one answer
#: (:class:`Budget`, :func:`_whole_spans`): a unit for each place a form
#: stands, and a unit for each piece read of a word a form stands in
#: between two edges, a nested URL's pieces among them. A text that takes
#: more holds every value sought, as one whose escapes still change it does.
PIECES_BUDGET = 256 * 1024
#: How many times over the readings of a long text read alone may decode it,
#: and how many units of the search for whole pieces each of its characters
#: may take, where that is more than :data:`DECODE_BUDGET` and
#: :data:`PIECES_BUDGET` (:meth:`Budget.for_text`): a text whose escapes
#: settle in a few rounds of each way of reading it is read to its end,
#: however long, and only one whose escapes go deep holds every value.
DECODES_PER_CHARACTER = 64
PIECES_PER_CHARACTER = 1
#: How deep a URL a query or fragment value holds is read as a URL itself
#: (:func:`_url_parts`), as a sign-in page's ``next=`` holds the request.
_NESTED_URLS = 4

#: A JSON string's escape: a character's code in four hex digits, in either
#: case, or one of the characters JSON escapes with a letter or itself.
_JSON_ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|[\"\\/bfnrt])")
_JSON_LETTERS = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
#: JSON's escapes but those a backslash makes with a letter (``\b``,
#: ``\f``, ``\n``, ``\r``, ``\t``), which a backslash a writer left
#: unescaped before one of those letters reads as: a text is read with
#: these alone too (:func:`_each_reading`), as written where it holds both.
_JSON_ESCAPE_IN_PART = re.compile(r"\\(u[0-9a-fA-F]{4}|[\"\\/])")
#: A backslash before a letter JSON escapes with it.
_JSON_LETTER_ESCAPE = re.compile(r"\\[bfnrt]")
#: An escape Python's ``repr`` writes in a text or bytes literal: a
#: backslash, a quote, a letter (``\n``, ``\r``, ``\t``), or a character by
#: its code in two, four or eight hex digits (``\xa0``).
_REPR_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[\\'\"nrt])")
#: ``repr``'s escapes but those of a letter, read as written in part, as
#: :data:`_JSON_ESCAPE_IN_PART` reads JSON's.
_REPR_ESCAPE_IN_PART = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[\\'\"])")
_REPR_LETTERS = {"\\": "\\", "'": "'", '"': '"', "n": "\n", "r": "\r", "t": "\t"}

#: A word of a text: a run of characters that are neither white space nor
#: the marks that set a word off in prose, JSON or markup (quotes, brackets
#: and commas).
_WORD = re.compile(r"[^\s\"'`()\[\]{}<>,]+")
#: What a word may end with as a sentence's punctuation, which is no part of it.
_SENTENCE_MARKS = ".:;!?"
#: A URL's scheme, as ``urlsplit`` reads one.
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:")
#: What stands right before and right after every whole piece of a text
#: that is not at its start or end, besides white space: the marks that end
#: a word (:data:`_WORD`), a sentence's punctuation, and the marks that
#: split a URL (:func:`_url_parts`).
_EDGE_MARKS = frozenset("\"'`()[]{}<>,/?#&=;:@.!")


def secret_words(value: str) -> list[str]:
    """*value*, then each word of it at least :data:`MIN_REDACT_CHARS`
    long but a placeholder (:func:`is_placeholder`): what of a secret a text
    may hold on its own, such as the token of an ``Authorization`` header's
    ``Bearer <token>``."""
    return [value, *(
        word for word in value.split()
        if word != value and len(word) >= MIN_REDACT_CHARS and not is_placeholder(word)
    )]


def _short_words(value: str) -> list[str]:
    """What of *value* a text holds on its own that is shorter than
    :data:`MIN_REDACT_CHARS`, which is found only where it stands whole:
    *value* itself when it is that short, and each word of it after its
    first that is, but a placeholder: the token of a scheme and a token,
    such as ``Bearer <token>``, whose scheme is no secret."""
    words = value.split()
    return [*([value] if len(value) < MIN_REDACT_CHARS else []), *(
        word for word in words[1:]
        if word != value and len(word) < MIN_REDACT_CHARS and not is_placeholder(word)
    )]


def written_forms(value: str) -> set[str]:
    """*value* as written, as a URL writes it (``quote`` with nothing safe,
    and ``quote_plus``, as ``urlencode`` writes a query, each with its
    escapes in capitals and in small letters), as JSON writes it in a
    string (with ``/`` as written and as ``\\/``), and as Python's ``repr``
    writes it in a text that holds it (:func:`_repr_forms`). A value of any
    characters has its forms: a surrogate with no pair is escaped in a URL
    as UTF-8 writes its code."""
    forms = {value}
    for encoded in (quote(value, safe="", errors="surrogatepass"), quote_plus(value, errors="surrogatepass")):
        head, *escapes = encoded.split("%")
        forms |= {encoded, head + "".join("%" + escape[:2].lower() + escape[2:] for escape in escapes)}
    in_json = json_text.dumps(value)[1:-1]
    forms |= {in_json, in_json.replace("/", "\\/")}
    return forms | _repr_forms(value)


def _repr_forms(value: str) -> set[str]:
    """*value* as ``repr`` writes it inside the quotes of a longer text that
    holds it: in single quotes, its ``'`` escaped, as in a text that holds
    both quotes, and, for a value with no ``"``, in double quotes, its
    ``'`` as written, as in a text that holds ``'`` alone."""
    forms = {repr("'\"" + value)[4:-1]}
    if '"' not in value:
        forms.add(repr("'" + value)[2:-1])
    return forms


def _json_unescaped(text: str, *, in_part: bool = False) -> str:
    """*text* with its JSON escapes read, wherever they stand: a character
    written by its code, a pair of surrogates joined, and the characters
    JSON escapes with a letter or itself. With *in_part*, those it escapes
    with a letter are kept as written (:data:`_JSON_ESCAPE_IN_PART`)."""
    if "\\" not in text:
        return text

    def _one(match: re.Match) -> str:
        escape = match.group(1)
        return chr(int(escape[1:], 16)) if escape[0] == "u" else _JSON_LETTERS[escape]

    read = (_JSON_ESCAPE_IN_PART if in_part else _JSON_ESCAPE).sub(_one, text)
    return read.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _json_unescaped_in_part(text: str) -> str:
    """*text* with its JSON escapes read but those of a letter
    (:func:`_json_unescaped` with *in_part*)."""
    return _json_unescaped(text, in_part=True)


def _repr_unescaped(text: str, *, in_part: bool = False) -> str:
    """*text* with the escapes Python's ``repr`` writes read, wherever they
    stand (:data:`_REPR_ESCAPE`): a backslash, a quote, a letter, and a
    character written by its code. With *in_part*, those of a letter are
    kept as written (:data:`_REPR_ESCAPE_IN_PART`). A code past the last
    character is kept as written."""
    if "\\" not in text:
        return text

    def _one(match: re.Match) -> str:
        escape = match.group(1)
        if escape[0] in "xuU":
            code = int(escape[1:], 16)
            return chr(code) if code <= 0x10FFFF else match.group(0)
        return _REPR_LETTERS[escape]

    return (_REPR_ESCAPE_IN_PART if in_part else _REPR_ESCAPE).sub(_one, text)


def _repr_unescaped_in_part(text: str) -> str:
    """*text* with ``repr``'s escapes read but those of a letter
    (:func:`_repr_unescaped` with *in_part*)."""
    return _repr_unescaped(text, in_part=True)


class _Unsettled(Exception):
    """A text's readings, or the search for a short value's whole pieces in
    them, ran past their :class:`Budget` while there was more to read."""


class Budget:
    """The work the redactor does for one text, or for the texts of one
    answer together, such as its headers: the characters the decodings that
    change a text read (:data:`DECODE_BUDGET`), and the search for a short
    value's whole pieces (:data:`PIECES_BUDGET`). A text that needs more
    holds every value sought: :func:`redact_text` replaces it whole."""

    def __init__(self, *, decode_limit: int | None = None, pieces_limit: int | None = None) -> None:
        self.decoded = 0
        self.pieces = 0
        self._decode_limit = DECODE_BUDGET if decode_limit is None else decode_limit
        self._pieces_limit = PIECES_BUDGET if pieces_limit is None else pieces_limit
        #: The text whose words were listed last, its words' spans, and
        #: where each starts (:meth:`words`).
        self._listed: tuple[str, list[tuple[int, int]], list[int]] | None = None

    @classmethod
    def for_text(cls, text: str) -> "Budget":
        """The budget of one text read alone: :data:`DECODE_BUDGET` and
        :data:`PIECES_BUDGET`, or more for a long text, in step with its
        length (:data:`DECODES_PER_CHARACTER`, :data:`PIECES_PER_CHARACTER`),
        so a long text whose escapes go no deeper than a short one's is read
        to its end as that one is."""
        size = len(text)
        return cls(decode_limit=max(DECODE_BUDGET, DECODES_PER_CHARACTER * size),
                   pieces_limit=max(PIECES_BUDGET, PIECES_PER_CHARACTER * size))

    def words(self, text: str) -> tuple[list[tuple[int, int]], list[int]]:
        """The spans of *text*'s words (:data:`_WORD`), and where each
        starts: listed once for each text the redactor reads, whatever the
        values it looks for, and kept for the last text alone. Each text is
        one the redactor was handed or a reading of it, whose decoding
        :data:`DECODE_BUDGET` counts, so listing them all is work that
        budget bounds."""
        listed = self._listed
        if listed is None or (listed[0] is not text and listed[0] != text):
            spans = [word.span() for word in _WORD.finditer(text)]
            listed = self._listed = (text, spans, [span[0] for span in spans])
        return listed[1], listed[2]

    def decode(self, characters: int) -> None:
        """Count *characters* that a decoding which changed a text read."""
        self.decoded += characters
        if self.decoded > self._decode_limit:
            raise _Unsettled

    def piece(self, units: int) -> None:
        """Count *units* of the search for whole pieces: a place a form
        stands, or a piece read."""
        self.pieces += units
        if self.pieces > self._pieces_limit:
            raise _Unsettled


def _each_reading(text: str, budget: Budget):
    """*text*, then each new reading of it, as each is made: its JSON escapes
    read (:func:`_json_unescaped`), the escapes Python's ``repr`` writes
    (:func:`_repr_unescaped`), its HTML and XML character references
    (``html.unescape``), then its URL escapes by ``unquote``, each in turn,
    round after round until a round no longer changes it. Read again without
    the HTML references when a reading holds an ``&``, since reading them
    can join the ``&`` that splits a query to the name after it (``&copy=``),
    and again by ``unquote_plus`` when a reading holds a ``+``. When a
    reading holds an escape of a letter (``\\n``), which a writer that
    escaped some backslashes and not others leaves before a letter it meant
    as written, it is read once more the first way with JSON's and
    ``repr``'s escapes read in part (:func:`_json_unescaped_in_part`,
    :func:`_repr_unescaped_in_part`). Raises :class:`_Unsettled` once the
    decodings that changed it have read more than *budget* allows and it
    still changes."""
    seen = {text}
    yield text
    held = {"+": "+" in text, "&": "&" in text, "letter": bool(_JSON_LETTER_ESCAPE.search(text))}
    for plus, with_html, in_part in (
        (False, True, False), (False, False, False), (True, True, False), (True, False, False), (False, True, True),
    ):
        if (plus and not held["+"]) or (not with_html and not held["&"]) or (in_part and not held["letter"]):
            # No reading held one: this way reads each as one before did.
            continue
        url_decode = unquote_plus if plus else unquote
        json_decode = _json_unescaped_in_part if in_part else _json_unescaped
        repr_decode = _repr_unescaped_in_part if in_part else _repr_unescaped
        decoders = (
            (json_decode, repr_decode, html.unescape, url_decode) if with_html
            else (json_decode, repr_decode, url_decode)
        )
        current = text
        while True:
            before = current
            for decode in decoders:
                read = decode(current)
                if read == current:
                    continue
                budget.decode(len(current))
                current = read
                held["+"] = held["+"] or "+" in current
                held["&"] = held["&"] or "&" in current
                held["letter"] = held["letter"] or bool(_JSON_LETTER_ESCAPE.search(current))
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


def _split(text: str, start: int, end: int, marks: str, budget: Budget) -> list[tuple[int, int]]:
    """The spans of ``text[start:end]`` split at each of *marks*, each a
    unit of *budget*'s search for whole pieces."""
    pattern = _MARKS.get(marks) or _MARKS.setdefault(marks, re.compile("[" + re.escape(marks) + "]"))
    spans = []
    for mark in pattern.finditer(text, start, end):
        spans.append((start, mark.start()))
        start = mark.end()
    spans.append((start, end))
    budget.piece(len(spans))
    return spans


def _named(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """The span, and its name and its value when an ``=`` splits it."""
    equals = text.find("=", start, end)
    return [(start, end), *(((start, equals), (equals + 1, end)) if equals >= 0 else ())]


def _query_parts(text: str, start: int, end: int, budget: Budget, depth: int) -> list[tuple[int, int]]:
    """The pieces of a query or fragment ``text[start:end]``, split at ``&``
    and ``;``, each with its name and its value; and a value that holds a
    URL or a query itself, as a sign-in page's ``next=`` holds the request it
    was sent from, read as one too (:func:`_url_parts`), :data:`_NESTED_URLS`
    deep."""
    spans: list[tuple[int, int]] = []
    for piece in _split(text, start, end, "&;", budget):
        named = _named(text, *piece)
        spans += named
        value = named[-1]
        if depth < _NESTED_URLS and any(text.find(mark, *value) >= 0 for mark in "/?#@="):
            spans += _url_parts(text, *value, budget, depth + 1)
    return spans


def _url_parts(text: str, start: int, end: int, budget: Budget, depth: int = 0) -> list[tuple[int, int]]:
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
            spans += _split(text, host + 1, close if close >= 0 else net_end, ".", budget)
        else:
            colon = text.rfind(":", host, net_end)
            spans += _split(text, host, colon if colon > host else net_end, ".", budget)
        at = net_end
    path_end = _first_of(text, "?#", at, end)
    for segment in _split(text, at, path_end, "/", budget):
        spans.append(segment)
        for parameter in _split(text, segment[0], segment[1], ";", budget):
            spans += _named(text, *parameter)
    if path_end < end and text[path_end] == "?":
        query_end = _first_of(text, "#", path_end + 1, end)
        spans += _query_parts(text, path_end + 1, query_end, budget, depth)
        path_end = query_end
    if path_end < end:
        spans += _query_parts(text, path_end + 1, end, budget, depth)
    return spans


def _stripped(text: str, start: int, end: int) -> int:
    """The end of the word ``text[start:end]`` less the sentence's
    punctuation it ends with."""
    while end > start and text[end - 1] in _SENTENCE_MARKS:
        end -= 1
    return end


def _word_pieces(text: str, start: int, end: int, budget: Budget) -> set[tuple[int, int]]:
    """The whole pieces of the word ``text[start:end]``: the word, the word
    less the sentence's punctuation it ends with, and, of each of those, the
    parts of the URL it is (:func:`_url_parts`) and the pieces of the query
    it is (:func:`_query_parts`)."""
    pieces: set[tuple[int, int]] = set()
    for word_end in {end, _stripped(text, start, end)} - {start}:
        pieces.add((start, word_end))
        pieces.update(_url_parts(text, start, word_end, budget))
        pieces.update(_query_parts(text, start, word_end, budget, 0))
    return pieces


def _at_edge(text: str, at: int) -> bool:
    """Whether a whole piece of *text* may end right before ``text[at]`` or
    start right after it: the text's start or end, white space, or one of
    :data:`_EDGE_MARKS`."""
    return at < 0 or at >= len(text) or text[at] in _EDGE_MARKS or text[at].isspace()


def _whole_at(
    text: str, at: int, *, opening: bool, words: list[tuple[int, int]], starts: list[int],
    pieces_of: dict[int, tuple[set[int], set[int]]], stripped_of: dict[int, int], budget: Budget,
) -> bool:
    """Whether a whole piece of *text* may start at *at* (*opening*), or end
    there: where the character it starts or ends with is no word's (white
    space, or a mark that sets a word off, :data:`_WORD`), or where a piece
    of the word that character stands in starts, or ends
    (:func:`_word_pieces`). Each word's pieces are read once, and so is
    where it ends less a sentence's marks (*pieces_of*, *stripped_of*)."""
    inside = at if opening else at - 1
    index = bisect.bisect_right(starts, inside) - 1
    if index < 0 or inside >= words[index][1]:
        return True
    word_start, word_end = words[index]
    if opening and at == word_start:
        return True
    if not opening:
        if word_start not in stripped_of:
            stripped_of[word_start] = _stripped(text, word_start, word_end)
        if at in (word_end, stripped_of[word_start]):
            return True
    if word_start not in pieces_of:
        found = _word_pieces(text, word_start, word_end, budget)
        pieces_of[word_start] = ({span[0] for span in found}, {span[1] for span in found})
    return at in pieces_of[word_start][0 if opening else 1]


def _whole_spans(text: str, forms: Iterable[str], budget: Budget, *, first: bool = False) -> list[tuple[int, int]]:
    """Where one of *forms* stands in *text* as a whole piece of it: the
    whole text, as a header's value is, or a run of its words' whole pieces,
    from where one starts to where one ends (:func:`_whole_at`): a word, a
    URL's part, or several, as a form that holds a mark that splits a URL,
    or white space, stands. Each place a form stands is a unit of *budget*'s
    search; only those between two edges of a piece (:func:`_at_edge`) are
    looked at closer, the text's words listed once (:meth:`Budget.words`)
    and each word's pieces read once. Raises :class:`_Unsettled` past
    *budget*. With *first*, the first place found."""
    present = [form for form in dict.fromkeys(forms) if form and form in text]
    if not present:
        return []
    spans = {(0, len(text))} if text in present else set()
    if first and spans:
        return sorted(spans)
    listed: tuple[list[tuple[int, int]], list[int]] | None = None
    pieces_of: dict[int, tuple[set[int], set[int]]] = {}
    stripped_of: dict[int, int] = {}
    for form in present:
        start = text.find(form)
        while start >= 0:
            budget.piece(1)
            end = start + len(form)
            if _at_edge(text, start - 1) and _at_edge(text, end):
                if listed is None:
                    listed = budget.words(text)
                words, starts = listed
                if all(
                    _whole_at(text, at, opening=opening, words=words, starts=starts, pieces_of=pieces_of,
                              stripped_of=stripped_of, budget=budget)
                    for at, opening in ((start, True), (end, False))
                ):
                    spans.add((start, end))
                    if first:
                        return sorted(spans)
            start = text.find(form, start + 1)
    return sorted(spans)


def _forms_by_name(values: Mapping[str, str]) -> dict[str, tuple[set[str], set[str]]]:
    """For each secret of *values* by its name (:func:`_secrets`), the forms
    a text holds it in anywhere (those of a value of :data:`MIN_REDACT_CHARS`
    or more, and of each long word of it) and those it holds it in only
    where they stand whole (those of :func:`_short_words`)."""
    out = {}
    for name, value in _secrets(values).items():
        anywhere = (
            {form for word in secret_words(value) for form in written_forms(word)}
            if len(value) >= MIN_REDACT_CHARS else set()
        )
        whole = {form for word in _short_words(value) for form in written_forms(word)}
        if anywhere or whole:
            out[name] = (anywhere, whole)
    return out


#: What :func:`_held_name` looks for of a set of values (:func:`_sought_forms`).
_Sought = tuple[dict[str, tuple[set[str], set[str]]], dict[str, str]]


def _sought_forms(values: Mapping[str, str]) -> _Sought:
    """What :func:`_held_name` looks for of *values*: the forms of each
    secret by its name (:func:`_forms_by_name`), and the name of each form
    found only where it stands whole, the first of the names that share it.
    A :class:`Scrubber` works them out once, for every line it reads."""
    sought = _forms_by_name(values)
    whole_names: dict[str, str] = {}
    for name in sought:
        for form in sought[name][1]:
            whole_names.setdefault(form, name)
    return sought, whole_names


def _held_name(
    text: str, values: Mapping[str, str], budget: Budget | None = None, *, forms: _Sought | None = None,
) -> str | None:
    """The name of the first of *values* that *text* holds in a form the
    redactor reads, as written or once its escapes are read
    (:func:`_each_reading`): a value of :data:`MIN_REDACT_CHARS` or more,
    or a long word of one, anywhere; a shorter value, or a short word of
    one after its first, where it stands whole (:func:`_whole_spans`, one
    search of each reading for every value). A text that needs more work
    than *budget* allows (a :class:`Budget` of its own when None) holds the
    first value. None when it holds none. *forms*, when given, are what
    :func:`_sought_forms` works out of *values*, worked out once for many
    texts."""
    sought, whole_names = _sought_forms(values) if forms is None else forms
    if not sought or not isinstance(text, str):
        return None
    budget = budget or Budget()
    try:
        for reading in _each_reading(text, budget):
            for name in sought:
                if any(form in reading for form in sought[name][0]):
                    return name
            spans = _whole_spans(reading, whole_names, budget, first=True) if whole_names else []
            if spans:
                start, end = spans[0]
                return whole_names[reading[start:end]]
    except _Unsettled:
        return next(iter(sought))
    return None


#: What stands for a value, in turn, when the mark for its name would hold
#: one of the values sought: a mark that names none, a mark of no word, and
#: nothing, which holds none.
_FALLBACK_MARKS = ("«redacted»", "«…»", "")


def _mark(
    name: str, values: Mapping[str, str] | None, template: str = REDACTED_TEMPLATE, *,
    limit: int | None = None, whole: str | None = None,
) -> str:
    """What stands for the value named *name* where a kept text held it, or
    for the whole text: *whole* when given, else *template* for the name,
    cut to *limit* when given. When that holds one of *values* in a form the
    redactor reads (:func:`_held_name`), the first of
    :data:`_FALLBACK_MARKS` that holds none. Every rule here takes a value
    out through it."""
    for mark in ([whole] if whole is not None else []) + [template.format(name=name), *_FALLBACK_MARKS]:
        mark = mark if limit is None else mark[:max(limit, 0)]
        if not mark or _held_name(mark, values or {}) is None:
            return mark
    return ""


def holds(text: str, values: Iterable[str], *, budget: Budget | None = None) -> bool:
    """Whether *text* holds one of *values* in a form the redactor reads, as
    written or once its escapes are read to their end (:func:`_held_name`):
    a value of :data:`MIN_REDACT_CHARS` or more, or a long word of one,
    anywhere in it; a shorter value only where it stands as a whole piece of
    it (a URL's part, a header's value, a word). A text that needs more work
    than its *budget* allows (:class:`Budget`) holds them all."""
    return _held_name(text, {str(at): value for at, value in enumerate(values)}, budget) is not None


def redact(
    text: str | None, values: Mapping[str, str] | None, *, template: str = REDACTED_TEMPLATE,
) -> str | None:
    """Replace every occurrence of each value in *values* with *template*
    for its name (``«redacted:<name>»``): the value and each long word of it
    (:func:`secret_words`), in each of its :func:`written_forms`. Longest
    first, so a value that contains another is replaced whole. ``None``
    passes through; an empty mapping is a no-op, and so is a placeholder
    (:func:`_secrets`)."""
    if text is None or not values:
        return text
    if not isinstance(text, str):
        return text
    ordered = sorted(
        {
            (form, name)
            for name, value in _secrets(values).items()
            if len(value) >= MIN_REDACT_CHARS
            for word in secret_words(value)
            for form in written_forms(word)
        },
        key=lambda item: (len(item[0]), item[0], item[1]),
        reverse=True,
    )
    out = text
    marks: dict[str, str] = {}
    for form, name in ordered:
        if form in out:
            if name not in marks:
                marks[name] = _mark(name, values, template)
            out = out.replace(form, marks[name])
    return out


def redact_all(texts: Mapping[str, str | None], values: Mapping[str, str] | None) -> dict:
    """``redact`` over a mapping of named texts (a response's stdout/stderr)."""
    return {key: redact(text, values) for key, text in texts.items()}


def _short_forms(values: Mapping[str, str]) -> dict[str, str]:
    """Each of the :func:`written_forms` of each secret of *values* shorter
    than :data:`MIN_REDACT_CHARS`, and of each short word of one after its
    first (:func:`_short_words`), by the name of the last that has it: what
    :func:`_redact_whole_pieces` takes out where it stands whole."""
    return {
        form: name
        for name, value in _secrets(values).items()
        for word in _short_words(value)
        for form in written_forms(word)
    }


def _redact_whole_pieces(
    text: str, values: Mapping[str, str], template: str, budget: Budget, *,
    named: Mapping[str, str] | None = None, marks: Mapping[str, str] | None = None,
) -> str:
    """*text* with each value of *values* shorter than
    :data:`MIN_REDACT_CHARS`, and each short word of one after its first
    (:func:`_short_words`), replaced by *template* for its name where one of
    its :func:`written_forms` stands as a whole piece (:func:`_whole_spans`),
    from the start, the longest where several start together. Raises
    :class:`_Unsettled` past *budget*. *named* and *marks*, when given, are
    what it works out of *values* and *template*: their forms
    (:func:`_short_forms`) and the mark of each name (:func:`_mark`), worked
    out once for many texts."""
    named = _short_forms(values) if named is None else named
    if not named:
        return text
    parts: list[str] = []
    reached = 0
    made: dict[str, str] = {}
    for start, end in sorted(_whole_spans(text, named, budget), key=lambda span: (span[0], -span[1])):
        if start >= reached:
            name = named[text[start:end]]
            if name not in made:
                made[name] = _mark(name, values, template) if marks is None else marks[name]
            parts += [text[reached:start], made[name]]
            reached = end
    return "".join([*parts, text[reached:]])


def redact_text(
    text: str | None, values: Mapping[str, str] | None, *, template: str = REDACTED_TEMPLATE,
    whole: str | None = None, budget: Budget | None = None,
) -> str | None:
    """:func:`redact`, then each value shorter than :data:`MIN_REDACT_CHARS`
    taken out where it stands whole, then *text* replaced whole when it still
    holds a value once its escapes are read to their end
    (:func:`_held_name`): by *whole* when given, else *template* for the
    value's name. So is a text that needs more work than *budget* allows
    (:class:`Budget`: its own when None, or one the texts of an answer
    share). The rule for a text that is kept, as what a probe says it saw
    is, and so for a text before it is cut (:func:`redact_cut`): cut first,
    it could keep a part of a value no redaction recognises. A placeholder
    is no secret (:func:`_secrets`)."""
    values = _secrets(values)
    out = redact(text, values, template=template)
    if not isinstance(out, str) or not values:
        return out
    budget = budget or Budget()
    try:
        out = _redact_whole_pieces(out, values, template, budget)
    except _Unsettled:
        # Past the bound: the first value a whole piece was looked for of.
        name = next((name for name, value in values.items() if _short_words(value)), next(iter(values)))
    else:
        name = _held_name(out, values, budget)
    if name is None:
        return out
    return _mark(name, values, template, whole=whole)


#: White space: where a cut of a text splits no word and no escape
#: (:func:`cut_at_space`).
_SPACE = re.compile(r"\s")


def cut_at_space(text: str, limit: int, *, end: bool = False) -> str:
    """At most *limit* characters of *text*, its start, or its end with
    *end*, cut where white space stands, or nothing when none stands where
    a cut may be. Each reading of a text (:func:`_each_reading`) reads the
    text on either side of white space as it reads that part alone, and
    white space ends every whole piece of it (:func:`_at_edge`), so each
    word of what is kept is the word it was in the whole, read the same
    way: a text that holds no value in a form the redactor reads holds none
    once cut so, whatever the values. :func:`kept_cut` cuts so."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if end:
        found = _SPACE.search(text, len(text) - limit - 1)
        return text[found.end():] if found else ""
    last = None
    for last in _SPACE.finditer(text, 0, limit + 1):
        pass
    return text[:last.start()] if last is not None else ""


def settled_end(text: str) -> int:
    """How much of *text*, the start of a text that goes on, reads as the
    whole will, whatever comes after it: everything up to and with the last
    white space it holds, none when it holds none. A cut at white space
    splits no word and no escape (:func:`cut_at_space`)."""
    last = None
    for last in _SPACE.finditer(text):
        pass
    return last.end() if last is not None else 0


def kept_cut(
    text: str | None, values: Mapping[str, str] | None, limit: int, *, end: bool = False,
    anew: bool = False, template: str = REDACTED_TEMPLATE,
) -> str:
    """The one rule for a cut of a text that is kept or shown: at most
    *limit* characters of *text*, its start, or its end with *end*, holding
    none of *values* in a form the redactor reads. Each value is taken out
    of the whole first, wherever :func:`redact` finds it, so the cut splits
    none of those; then the text is cut where white space stands
    (:func:`cut_at_space`), which makes no value of a text that holds none;
    then each value shorter than :data:`MIN_REDACT_CHARS` is taken out of
    the cut where it stands whole (:func:`redact_text`), and the cut is cut
    so again when that made it longer. A cut that still holds a value in a
    form the redactor reads (:func:`_held_name`), cut or not, is replaced
    whole by *template* for the value's name.

    With *anew*, for a text kept before and *values* looked up since,
    nothing is taken out in place: the text is cut where white space
    stands, and a cut that holds one of *values* is replaced whole. With no
    values, the cut alone. As :func:`cut_at_space`, it may keep nothing: it
    always does when the text, once *values* are taken out of it (none with
    *anew*), is longer than *limit* and no white space stands where a cut
    may be."""
    out = "" if text is None else str(text)
    secrets = _secrets(values)
    if secrets and not anew:
        out = redact(out, secrets, template=template) or ""
    cut = cut_at_space(out, limit, end=end)
    if not secrets:
        return cut
    if not anew:
        cut = cut_at_space(redact_text(cut, secrets, template=template) or "", limit, end=end)
    name = _held_name(cut, secrets)
    return cut if name is None else _mark(name, secrets, template, limit=limit)


#: The line :func:`kept_line` keeps of a text when the one rule's cut keeps
#: only white space of a text that holds more.
UNBROKEN_LINE = "({chars} characters with no white space, not shown)"


def kept_line(
    text: object, values: Mapping[str, str] | None, limit: int, *, end: bool = False, anew: bool = False,
    unbroken: Callable[[int], str] | None = None,
) -> str:
    """What is kept of *text* by the one rule for a kept or shown text
    (:func:`kept_cut`), never only white space of a text that holds more:
    when the cut keeps only white space of it, the line *unbroken* gives
    for the text's length (:data:`UNBROKEN_LINE` by default) is kept in its
    place, cut by the same rule with *anew*, so replaced whole when it
    holds one of *values*. A text of nothing but white space is kept as
    the cut keeps it."""
    whole = "" if text is None else str(text)
    cut = kept_cut(whole, values, limit, end=end, anew=anew)
    if cut.strip() or not whole.strip():
        return cut
    line = unbroken(len(whole)) if unbroken is not None else UNBROKEN_LINE.format(chars=len(whole))
    return kept_cut(line, values, limit, anew=True)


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
    if cut == kept or not _secrets(values):
        return cut
    name = _held_name(cut, values)
    return cut if name is None else _mark(name, values, template, limit=limit)


def redact_tail(
    text: str | None, values: Mapping[str, str] | None, limit: int, *, template: str = REDACTED_TEMPLATE,
) -> str:
    """The last *limit* characters of *text*, as a text kept to its end keeps
    them: each value :func:`redact` finds taken out of the whole first, so
    the cut splits none of those, then cut. A cut can start a longer word
    right at a short value that the word held only as a part of it, which
    then stands whole at the start, or start a word or an escape that is
    then read otherwise: a tail that holds a value in a form the redactor
    reads (:func:`_held_name`), cut or not, is replaced whole by *template*
    for the value's name. Past :func:`redact`'s scan of the whole for each
    written form of a long value, only the tail is read, which *limit*
    bounds, never the whole by :func:`redact_text`, which would replace a
    long text whole past its budget: what a node printed is read so where it
    is made (:func:`redact_lines`, and the sandbox's stderr)."""
    out = redact("" if text is None else str(text), values, template=template) or ""
    tail = out[-limit:] if limit > 0 else ""
    if not _secrets(values):
        return tail
    name = _held_name(tail, values)
    return tail if name is None else _mark(name, values, template, limit=limit)


def redact_head(
    text: str | None, values: Mapping[str, str] | None, limit: int, *, template: str = REDACTED_TEMPLATE,
) -> str:
    """The first *limit* characters of *text*, as a text kept from its start
    keeps them (:func:`redact_cut`): each value :func:`redact` finds taken
    out of the whole first, so a cut splits none of those, then the start
    and as many characters past it as the longest written form of a short
    value (:func:`written_forms`), so one that stands whole across the end
    is read whole, kept by :func:`redact_cut`. Past :func:`redact`'s scan of
    the whole for each written form of a long value, a text of any length is
    read only so far, where :func:`redact_text` reads the whole in every
    form and replaces a long text whole past its budget."""
    out = redact("" if text is None else str(text), values, template=template) or ""
    secrets = _secrets(values)
    if limit <= 0 or not secrets:
        return out[:max(limit, 0)]
    reach = max((
        len(form) for value in secrets.values() for word in _short_words(value) for form in written_forms(word)
    ), default=0)
    return redact_cut(out[:limit + reach], secrets, limit, template=template)


#: What makes a reading of a text other than the text (:func:`_each_reading`):
#: a backslash (:func:`_json_unescaped`), an ``&`` (``html.unescape``), a
#: ``+`` (``unquote_plus``), and a ``%`` before two hexadecimal digits, the
#: only escape ``unquote`` reads.
_READ_OTHERWISE = r"\\|&|\+|%[0-9A-Fa-f]{2}"


def redact_lines(
    text: str | None, values: Mapping[str, str] | None, *, limit: int | None = None,
    count: int | None = None, template: str = REDACTED_TEMPLATE,
) -> list[str]:
    """The lines of *text* that a node printed, as Curio keeps them: those
    that are not empty, the first *count* when given, each kept by the rule
    for a kept text (:func:`redact_text`), and cut to *limit* characters when
    given (:func:`redact_cut`). Each value is taken out of the whole first,
    wherever :func:`redact` finds it, so a value a line break splits goes
    too. A line that still holds one in a form the redactor reads is
    replaced whole, and no other line: each line's readings have a budget of
    their own, so a long output is never replaced whole.

    A line is read only when a reading could find a value in it: one that
    holds a form of a short value (:func:`_short_words`), or a character a
    reading changes (:data:`_READ_OTHERWISE`). Any other line is its only
    reading, and holds no value once :func:`redact` took them out of the
    whole, so the rule keeps it as it is."""
    whole = redact("" if text is None else str(text), values, template=template) or ""
    lines = [line for line in whole.split("\n") if line]
    if count is not None:
        lines = lines[:count]
    secrets = _secrets(values)
    if not secrets:
        return lines if limit is None else [line[:limit] for line in lines]
    short = sorted({
        form for value in secrets.values() for word in _short_words(value) for form in written_forms(word) if form
    })
    read = re.compile("|".join([_READ_OTHERWISE, *(re.escape(form) for form in short)]))
    kept = []
    for line in lines:
        if read.search(line) is None:
            kept.append(line if limit is None else line[:limit])
        elif limit is None:
            kept.append(redact_text(line, secrets, template=template))
        else:
            kept.append(redact_cut(line, secrets, limit, template=template))
    return kept


def map_texts(value, change: Callable[[str], str]):
    """*value* with *change* made of each text it holds, however deep in
    dicts (their keys among them), lists, tuples, sets and frozen sets, each
    kept of its kind, and of bytes and byte arrays, read as UTF-8 text (a
    byte that is none read as itself, ``surrogateescape``). Anything else is
    kept as it is."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, (bytes, bytearray)):
        read = bytes(value).decode("utf-8", "surrogateescape")
        changed = change(read).encode("utf-8", "surrogateescape")
        return bytearray(changed) if isinstance(value, bytearray) else changed
    if isinstance(value, dict):
        return {map_texts(key, change): map_texts(item, change) for key, item in value.items()}
    for kind in (list, tuple, set, frozenset):
        if isinstance(value, kind):
            return kind(map_texts(item, change) for item in value)
    return value


def redact_tree(value, values: Mapping[str, str] | None):
    """*value* with every text it holds redacted by :func:`redact_text`,
    wherever :func:`map_texts` finds one. For what a probe says it saw."""
    if not values:
        return value
    return map_texts(value, lambda text: redact_text(text, values))


class Scrubber:
    """:func:`scrub_units` for one set of values, its forms worked out once.

    *pairs* are ``(name, value)`` pairs, where two values may share a name,
    as two accounts' keys may: each value is marked with its own name
    (``«redacted:<name>»``). What is no secret (:func:`_secrets`) is left
    out. Calling it scrubs a value (:meth:`__call__`)."""

    def __init__(self, pairs: Iterable[tuple[str, str]], *, template: str = REDACTED_TEMPLATE):
        self.template = template
        layers: list[dict[str, str]] = []
        seen: set[str] = set()
        for name, value in pairs:
            if not _secrets({name: value}) or value in seen:
                continue
            seen.add(value)
            layer = next((layer for layer in layers if name not in layer), None)
            if layer is None:
                layers.append(layer := {})
            layer[name] = value
        #: Each name once: a value whose name an earlier layer holds goes to
        #: the next, so each layer is a mapping the redactor's rules take.
        self.layers: tuple[dict[str, str], ...] = tuple(layers)
        every = {str(at): value for at, value in enumerate(seen)}
        #: Every value under a name of its own, which a line is read for at
        #: once (:meth:`_line`), and the mark that stands for each.
        self._sought: dict[str, str] = {}
        self._marks: dict[str, str] = {}
        marks: dict[str, str] = {}
        short: set[str] = set()
        for layer in layers:
            for name, value in layer.items():
                at = str(len(self._sought))
                self._sought[at] = value
                self._marks[at] = mark = _mark(name, every, template)
                short |= {form for word in _short_words(value) for form in written_forms(word) if form}
                if len(value) < MIN_REDACT_CHARS:
                    continue
                for word in secret_words(value):
                    for form in written_forms(word):
                        marks.setdefault(form, mark)
        #: What a line is read for of every value (:func:`_sought_forms`),
        #: worked out once for every line read.
        self._sought_forms = _sought_forms(self._sought)
        #: Each layer's values found only where they stand whole
        #: (:func:`_short_words`), with their forms (:func:`_short_forms`)
        #: and the mark of each, worked out once for every line read; and the
        #: mark a line whose search for them takes more than its budget is
        #: replaced by: the first one's.
        self._short_layers = tuple(
            (shorts, _short_forms(shorts), {name: _mark(name, shorts, template) for name in shorts})
            for layer in layers
            if (shorts := {name: value for name, value in layer.items() if _short_words(value)})
        )
        self._past_budget = next((self._marks[at] for at, value in self._sought.items() if _short_words(value)), "")
        # Longest first, so a value that holds another is taken out whole.
        self._forms = sorted(marks.items(), key=lambda item: (len(item[0]), item[0]), reverse=True)
        self._read = re.compile("|".join([_READ_OTHERWISE, *(re.escape(form) for form in sorted(short))]))
        #: Whether a value is a key of words none of which is found anywhere
        #: on its own (each shorter than :data:`MIN_REDACT_CHARS`, or a
        #: placeholder): a cut at white space (:func:`settled_end`) can
        #: leave parts of it that no rule finds, written or read, so a text
        #: that comes a piece at a time is read whole, once it ends.
        self.parts_unfound = any(
            len(value) >= MIN_REDACT_CHARS and _SPACE.search(value) and secret_words(value) == [value]
            for layer in layers for value in layer.values()
        )

    def __bool__(self) -> bool:
        return bool(self.layers)

    def anywhere(self, text: str) -> str:
        """*text* with every form of a value of :data:`MIN_REDACT_CHARS` or
        more, and of a long word of one, taken out wherever it stands,
        longest first: the first part of :meth:`text`."""
        for form, mark in self._forms:
            if form in text:
                text = text.replace(form, mark)
        return text

    def text(self, text: str) -> str:
        """One text scrubbed: see :func:`scrub_units`."""
        out = self.anywhere(text)
        if self._read.search(out) is None:
            return out
        return "\n".join(self._line(line) if self._read.search(line) else line for line in out.split("\n"))

    def _line(self, line: str) -> str:
        """*line*, one a reading could change or that holds a form of a short
        value, by the rule for a kept text (:func:`redact_text`), read once
        for every value: each short value taken out where it stands whole,
        then the line replaced whole by a value's mark when a reading of it
        still holds one, or when that takes more than its budget, which is in
        step with its length (:meth:`Budget.for_text`)."""
        budget = Budget.for_text(line)
        try:
            for shorts, named, marks in self._short_layers:
                line = _redact_whole_pieces(line, shorts, self.template, budget, named=named, marks=marks)
        except _Unsettled:
            return self._past_budget
        held = _held_name(line, self._sought, budget, forms=self._sought_forms)
        return line if held is None else self._marks[held]

    def __call__(self, value):
        """*value* with every text it holds scrubbed (:func:`map_texts`)."""
        if not self.layers:
            return value
        return map_texts(value, self.text)


class Scrubbers:
    """Several :class:`Scrubber`, each in turn, as one: a text is scrubbed
    by the first, then by the next, so a value two of them hold is marked as
    the first marks it."""

    def __init__(self, *scrubbers: Scrubber):
        self._each = tuple(scrubber for scrubber in scrubbers if scrubber)

    def __bool__(self) -> bool:
        return bool(self._each)

    def text(self, text: str) -> str:
        """One text scrubbed by each in turn."""
        for scrubber in self._each:
            text = scrubber.text(text)
        return text

    def __call__(self, value):
        """*value* with every text it holds scrubbed (:func:`map_texts`)."""
        if not self._each:
            return value
        return map_texts(value, self.text)


def scrub_units(value, values: Mapping[str, str] | None, *, template: str = REDACTED_TEMPLATE):
    """*value* with *values* taken out of every text it holds, however deep
    (:func:`map_texts`), a unit at a time, for a text that leaves the server
    whole or in part. A unit is one line of one text: of a JSON leaf, of a
    message's part, of a log line. Each value is taken out of the whole text
    first, wherever :func:`redact` finds it, so a line break that splits one
    keeps no part of it; then each line that a reading could change, or that
    holds a form of a value shorter than :data:`MIN_REDACT_CHARS`, is kept
    by the rule for a kept text (:func:`redact_text`), so a line that still
    holds a value in a form the redactor reads is replaced whole by its
    mark, and no other line: a long prompt or a node's code loses the line
    that held a value, never the rest. Whole values only: no part of a value
    is looked for, so what is marked tells no one which part of a value a
    text holds."""
    return Scrubber((values or {}).items(), template=template)(value)
