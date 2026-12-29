"""What the function of a package's tool answers a call with, as Curio takes it. Pure.

A tool a node package defines for Curio's agents is one function of its modules
(``util/tool_calls.py`` calls it). A tool that reads returns a dict:

- ``summary``: the sentence the agent writes to the user;
- ``facts``: what its answer says beside the summary, each by its name;
- ``rows``: all it found, each ``{"kind", "places", "tell"}``: its kind, one of
  those the tool's manifest lists; the lines it is of, by their rows in the
  table the function was handed; and what an answer says of it, a dict, or a
  function that gives one, which is called for the rows of one answer alone;
- ``later``: the line a later turn of the chat reads in the answer's place;
- ``card``: what the chat shows, ``{"title", "rows": [{"name", "text", "value"}]}``.

A tool that changes returns a dict too, with one of these:

- ``changes``, for a tool on lines: what it changes of them, in order, each
  ``{"title", "label", "edits"}``: what a person reads of it, the few words
  its edits go by in the Map Editor's list, and those edits, each of which
  redraws a line, ``{"op": "geometry", "ids": [id], "geometry"}``, adds one,
  ``{"op": "add", "id", "geometry"}``, with ``from`` when it is a part of
  another, whose values it keeps, or removes some, ``{"op": "remove", "ids"}``.
  ``on`` lists the ids of the lines it ends another on, ``cornered`` of those
  it redraws only to give them a corner, and ``n`` is its number, its place in
  the list without it: an Undo goes by them;
- ``settings``: what ``node.settings.write`` takes of the node the call names;
- ``select``: rows of the table it was handed, to select in the view the call
  names.

Beside it, ``summary`` as a read's; ``title``, the card's, ``{node}`` in it the
name of the node that changed, which ``changes`` need unless there are none; and
``next``, what the agent does then. Beside ``changes`` too: ``left``, places it
left as they are, each ``{"lines", "why"}``; ``later``, what a later turn reads
in place of the title of each; and ``soFar``, a sentence that comes last.

For a call it does not answer it returns ``{"refused": why}``, with
``"parameters": True`` when another call, with other parameters, would do.

:func:`shaped` makes the JSON of it where the function ran: it numbers the rows
and lists one page of them (:func:`page`), or gives the places of some for a
selection. :func:`checked` is the server's own check of that JSON, whatever
process wrote it: every field, its kind and its length. Each raises
:class:`BadAnswer`, which says what of the answer is none.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping

#: The most bytes of JSON the process of a call writes.
MAX_BYTES = 2 << 20
#: The most rows one answer lists, and the most characters of JSON they and the
#: facts take: the backend cuts a tool's result at 32,000, and adds its summary
#: and where the call worked.
MOST_ROWS = 100
MOST_CHARS = 28_000
#: The most characters of the summary, of why a call is refused, of what a
#: later turn reads, and of what a function that failed said.
MOST_SUMMARY = 2_000
MOST_LATER = 500
MOST_WHY = 500
#: The most rows of a card, and the most characters of its title and of each
#: part of a row.
MOST_CARD_ROWS = 8
MOST_TITLE = 120
MOST_NAME = 60
MOST_TEXT = 200
MOST_VALUE = 40
#: The most changes one call makes, and the most characters of the title of one
#: and of its label.
MOST_CHANGES = 250
MOST_CHANGE_TITLE = 2_000
MOST_LABEL = 60
#: The most characters of a change's summary, and of why it refuses a call,
#: which may name each thing asked that does not fit; of what the agent does
#: next; and of the sentence that comes last.
MOST_CHANGE_SUMMARY = 8_000
MOST_NEXT = 2_000
MOST_SO_FAR = 1_000
#: The most places a change says it left, the most lines of one, and the most
#: characters of why.
MOST_LEFT = 100
MOST_LEFT_LINES = 100
MOST_LEFT_WHY = 120
#: The most characters all of those places take, as JSON, in an answer that
#: holds the summary, what the agent does next and the last sentence too; the
#: titles of all the changes, which every later turn reads when no ``later``
#: stands for them; and those titles when one does, which the dataflow and the
#: card keep: room for as many as a call makes, each with two of the longest
#: ids.
MOST_LEFT_CHARS = 16_000
MOST_TITLES_CHARS = 20_000
MOST_TITLES_KEPT = 150_000

#: What a read returns, and what a row of it holds.
_READ = ("summary", "facts", "rows", "later", "card")
_ROW = ("kind", "places", "tell")
#: The ways a change says what it changes, what it says beside any of them, and
#: what one of its ``changes`` holds.
CHANGES, SETTINGS, SELECT = WAYS = ("changes", "settings", "select")
_CHANGE = ("title", "summary", "next")
_BESIDE_CHANGES = ("left", "later", "soFar")
_ONE_CHANGE = ("n", "title", "label", "edits", "on", "cornered")
#: What an edit of each operation holds.
_EDITS = {"geometry": ("op", "ids", "geometry"), "add": ("op", "id", "from", "geometry"), "remove": ("op", "ids")}
#: What Curio says of a row it lists: its number and its kind.
_NUMBERED = ("n", "kind")


class BadAnswer(ValueError):
    """What a function returned is no answer of a tool: what of it is none."""


# ── texts and pages, for every answer an agent gets of a network or a tool ───

def whole(text: str) -> str:
    """*text* with half a character, which JavaScript leaves where it cuts an
    emoji in two, as the mark of one that cannot be read: an answer is written
    as UTF-8, which holds no half."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def cut(text: str, most: int) -> str:
    """*text* as an answer holds one of at most *most* characters: a longer one
    is cut where white space stands (``redaction.cut_at_space``), with a space
    and the mark of the cut after its last word. Empty for one with no white
    space so far in."""
    from utk_curio.common import redaction

    if len(text) <= most:
        return text
    start = redaction.cut_at_space(text, most - 2)
    return start and f"{start} …"


def page(rows, told, kind, first, most_rows=MOST_ROWS, most_chars=MOST_CHARS) -> tuple:
    """``(listed, next)``: those of *rows*, numbered from 1 over all of them,
    that one answer lists: the ones of *kind*, or of every kind, from the number
    *first*, each as ``told(number, row)`` gives it, at most *most_rows* of them
    and *most_chars* characters of JSON, one at least; and the number the next
    answer goes on from, None after the last."""
    listed, chars = [], 0
    for number, row in enumerate(rows, start=1):
        if number < first or (kind is not None and row["kind"] != kind):
            continue
        if len(listed) == most_rows:
            return listed, number
        one = told(number, row)
        size = len(json.dumps(one, ensure_ascii=False)) + 2
        if listed and chars + size > most_chars:
            return listed, number
        listed.append(one)
        chars += size
    return listed, None


# ── where the function ran ───────────────────────────────────────────────────

def plain(value):
    """*value* as JSON holds it: numpy's numbers and lists as Python's, a
    number that is none as null, each text :func:`whole`. Raises
    :class:`BadAnswer` for anything else JSON holds no value of."""
    try:
        return _plain(value)
    except RecursionError:
        raise BadAnswer("it is nested too deep") from None


def _plain(value):
    import numpy as np

    if isinstance(value, (np.generic, np.ndarray)):
        value = value.tolist()
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return whole(value)
    if isinstance(value, Mapping):
        return {_key(key): _plain(held) for key, held in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(held) for held in value]
    raise BadAnswer(f"it holds a value of the type {type(value).__name__}, which JSON has none for")


def _key(key) -> str:
    if not isinstance(key, str):
        raise BadAnswer(f"it holds a name of the type {type(key).__name__}, not a text")
    return whole(key)


def shaped(returned, call: Mapping, count: int) -> dict:
    """What a function *returned* as the JSON its process writes, for the call
    *call*: of a read, the ``kind`` of row it asks for and the number it goes
    on ``from``, or the kinds whose rows' places it ``picks``. *count* is how
    many rows the table the function was handed has."""
    if not isinstance(returned, Mapping):
        raise BadAnswer(f"its type is {type(returned).__name__}, not dict")
    if "refused" in returned:
        return plain(dict(returned))
    if call.get("change") is not None:
        answer = {name: value for name, value in plain(dict(returned)).items() if value is not None}
        if SELECT in answer:
            answer[SELECT] = _places(answer[SELECT], count, "its selection")
        return answer
    _only(returned, _READ, "it")
    answer = {name: plain(returned[name]) for name in _READ if name != "rows" and returned.get(name) is not None}
    listing = call.get("rows")
    rows = returned.get("rows")
    if listing is None:
        if rows is not None:
            raise BadAnswer("it lists rows, which the tool's manifest does not name")
        return answer
    rows = _rows([] if rows is None else rows, listing.get("kinds") or (), count)
    if call.get("picks") is not None:
        picked = [row for row in rows if row["kind"] in call["picks"]] if call["picks"] else rows
        return {**answer, "places": sorted({place for row in picked for place in row["places"]}), "picked": len(picked)}

    def told(number, row) -> dict:
        tell = row["tell"]() if callable(row["tell"]) else row["tell"]
        if not isinstance(tell, Mapping):
            raise BadAnswer(f"the type of what row {number} tells is {type(tell).__name__}, not dict")
        said = plain(tell)
        if own := [name for name in _NUMBERED if name in said]:
            raise BadAnswer(f"what row {number} tells holds {own[0]}, which Curio gives a row itself")
        return {"n": number, **({"kind": row["kind"]} if row["kind"] is not None else {}), **said}

    taken = len(json.dumps(answer.get("facts") or {}, ensure_ascii=False))
    listed, further = page(rows, told, call.get("kind"), call.get("from") or 1, most_chars=MOST_CHARS - taken)
    return {**answer, "rows": listed, "next": further}


def _rows(raw, kinds, count) -> list:
    """The rows *raw* a function gave, each with its three fields."""
    if not isinstance(raw, (list, tuple)):
        raise BadAnswer(f"the type of its rows is {type(raw).__name__}, not list")
    rows = []
    for number, row in enumerate(raw, start=1):
        if not isinstance(row, Mapping):
            raise BadAnswer(f"the type of row {number} is {type(row).__name__}, not dict")
        _only(row, _ROW, f"row {number}")
        kind = row.get("kind")
        if kinds and kind not in kinds:
            raise BadAnswer(f"the kind of row {number} is {kind!r}, none of {', '.join(kinds)}")
        if not kinds and kind is not None:
            raise BadAnswer(f"row {number} has a kind, and the tool's manifest lists none")
        rows.append({"kind": kind, "places": _places(row.get("places"), count, f"row {number}"),
                     "tell": row.get("tell", {})})
    return rows


def _places(raw, count, where) -> list:
    """The rows of the table *raw* names, whole numbers from 0 under *count*."""
    places = plain([] if raw is None else raw)
    if not isinstance(places, list) or not all(_is_count(place) and place < count for place in places):
        raise BadAnswer(f"the places of {where} are no rows of the table it was handed")
    return places


def _is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _only(raw: Mapping, names, where) -> None:
    others = [str(name) for name in raw if name not in names]
    if others:
        raise BadAnswer(f"{where} holds {', '.join(others[:5])}, where it may hold {', '.join(names)}")


# ── the server's check ───────────────────────────────────────────────────────

def checked(answer, call: Mapping) -> dict:
    """*answer*, the JSON the process of the call *call* wrote of what its
    function returned (:func:`shaped`), once each field of it is one a read, or
    a change, answers with, of its kind and within its length. The names
    ``taken`` are what Curio's own answer says, so no fact has one."""
    if not isinstance(answer, dict):
        raise BadAnswer("it is no object")
    answer = plain(answer)
    if "refused" in answer:
        _only(answer, ("refused", "parameters"), "it")
        most = MOST_SUMMARY if call.get("change") is None else MOST_CHANGE_SUMMARY
        return {"refused": _text(answer["refused"], most, "why it refused"),
                "parameters": answer.get("parameters") is True}
    if call.get("change") is not None:
        return _changed(answer, call)
    listing, picks = call.get("rows"), call.get("picks") is not None
    _only(answer, (*_READ, "next", "places", "picked"), "it")
    found = {"summary": _text(answer.get("summary"), MOST_SUMMARY, "its summary")}
    if answer.get("later") is not None:
        found["later"] = _text(answer["later"], MOST_LATER, "what a later turn reads of it")
    if answer.get("card") is not None:
        found["card"] = _card(answer["card"])
    facts = answer.get("facts") or {}
    if not isinstance(facts, dict):
        raise BadAnswer("its facts are no object")
    if own := [name for name in facts if name in (call.get("taken") or ())]:
        raise BadAnswer(f"its facts hold {own[0]}, which Curio's own answer says")
    found["facts"], chars = facts, len(json.dumps(facts, ensure_ascii=False))
    if chars > MOST_CHARS:
        raise BadAnswer(f"its facts take {chars:,} characters, more than the {MOST_CHARS:,} of an answer")
    if listing is None:
        return found
    if picks:
        places = answer.get("places")
        if not isinstance(places, list) or not all(map(_is_count, places)) or not _is_count(answer.get("picked")):
            raise BadAnswer("its places are no rows")
        return {**found, "places": places, "picked": answer["picked"]}
    found["rows"], found["next"] = _listed(answer, listing, call.get("kind"), chars)
    return found


def _listed(answer, listing, wanted, taken) -> tuple:
    """The rows *answer* lists and the number the next one goes on from, its
    facts having *taken* so many characters."""
    rows, further, kinds = answer.get("rows"), answer.get("next"), listing.get("kinds") or ()
    if not isinstance(rows, list) or len(rows) > MOST_ROWS or not all(isinstance(row, dict) for row in rows):
        raise BadAnswer(f"its rows are no list of at most {MOST_ROWS}")
    if further is not None and not _is_count(further):
        raise BadAnswer("the number it goes on from is none")
    numbers = [row.get("n") for row in rows]
    if not all(map(_is_count, numbers)) or numbers != sorted(set(numbers)):
        raise BadAnswer("its rows are not numbered in their order")
    if any(row.get("kind") not in (([wanted] if wanted is not None else kinds) or (None,)) for row in rows):
        raise BadAnswer("a row it lists is of no kind the call asks for")
    chars = taken + len(json.dumps(rows, ensure_ascii=False))
    if chars > MOST_CHARS:
        raise BadAnswer(f"its facts and its rows take {chars:,} characters, more than the {MOST_CHARS:,} of an answer")
    return rows, further


def _changed(answer, call) -> dict:
    """What a change answers: the one way it says what it changes, checked,
    and what it says beside it."""
    _only(answer, (*_CHANGE, *WAYS, *(_BESIDE_CHANGES if answer.get(CHANGES) is not None else ())), "it")
    ways = [name for name in WAYS if answer.get(name) is not None]
    if len(ways) != 1:
        raise BadAnswer(f"it gives {' and '.join(ways) or 'none'} of {', '.join(WAYS)}, where a change gives one")
    [way], found = ways, {"summary": _text(answer.get("summary"), MOST_CHANGE_SUMMARY, "its summary")}
    for name, most, what in (("title", MOST_TITLE, "its title"), ("next", MOST_NEXT, "what the agent does next"),
                             ("later", MOST_LATER, "what a later turn reads of it"),
                             ("soFar", MOST_SO_FAR, "what was made so far")):
        if answer.get(name) is not None or (name == "title" and way == CHANGES and answer[way]):
            found[name] = _text(answer.get(name), most, what)
    if way == SETTINGS:
        if not isinstance(answer[way], dict):
            raise BadAnswer("its settings are no object")
        return {**found, way: answer[way]}
    if way == SELECT:
        if not isinstance(answer[way], list) or not all(map(_is_count, answer[way])):
            raise BadAnswer("its selection is no list of rows")
        return {**found, way: answer[way]}
    if call.get("takes") != "lines":
        raise BadAnswer("it gives changes, which only a tool on lines makes")
    changes = _changes(answer[way])
    chars = sum(len(one["title"]) for one in changes)
    most, when = (MOST_TITLES_KEPT, "") if "later" in found else (MOST_TITLES_CHARS, " with no later")
    if chars > most:
        raise BadAnswer(f"the titles of its changes take {chars:,} characters, more than the {most:,} they may{when}")
    return {**found, way: changes, "left": _left(answer.get("left") or [])}


def _changes(raw) -> list:
    """The changes a function gave, each numbered, with its edits."""
    if not isinstance(raw, list) or len(raw) > MOST_CHANGES or not all(isinstance(one, dict) for one in raw):
        raise BadAnswer(f"its changes are no list of at most {MOST_CHANGES}")
    changes, last = [], 0
    for at, one in enumerate(raw, start=1):
        where = f"change {at}"
        _only(one, _ONE_CHANGE, where)
        number, edits = one.get("n", last + 1), one.get("edits")
        if not _is_count(number) or number <= last:
            raise BadAnswer("its changes are not numbered in their order")
        if not isinstance(edits, list) or not edits:
            raise BadAnswer(f"{where} has no edits")
        last = number
        changes.append({
            "n": number, "title": _text(one.get("title"), MOST_CHANGE_TITLE, f"the title of {where}"),
            "label": _text(one.get("label"), MOST_LABEL, f"the label of {where}"),
            "edits": [_edit(edit, f"edit {place} of {where}") for place, edit in enumerate(edits, start=1)],
            **{name: _ids(one.get(name) or [], f"{name} of {where}") for name in ("on", "cornered")},
        })
    return changes


def _edit(raw, where) -> dict:
    """An edit of the lines a tool was handed: one it redraws, one it adds or
    some it removes, each by its id."""
    fields = _EDITS.get(raw.get("op")) if isinstance(raw, dict) and isinstance(raw.get("op"), str) else None
    if fields is None:
        raise BadAnswer(f"{where} is none of {', '.join(_EDITS)}")
    _only(raw, fields, where)
    if missing := [name for name in fields if name != "from" and raw.get(name) is None]:
        raise BadAnswer(f"{where} gives no {missing[0]}")
    if "ids" in fields and (not _ids(raw["ids"], where) or (raw["op"] == "geometry" and len(raw["ids"]) != 1)):
        raise BadAnswer(f"{where} names {len(raw['ids'])} lines")
    _ids([raw[name] for name in ("id", "from") if raw.get(name) is not None], where)
    if "geometry" in fields and not isinstance(raw["geometry"], dict):
        raise BadAnswer(f"the geometry of {where} is no GeoJSON")
    return {name: value for name, value in raw.items() if value is not None}


def _ids(raw, where) -> list:
    """*raw*, a list of lines' ids: a number or a text each."""
    from utk_curio.sandbox.util.map_layers import MAX_ID_CHARS

    if not isinstance(raw, list):
        raise BadAnswer(f"{where} gives no list of lines' ids")
    if not all(0 < len(one) <= MAX_ID_CHARS if isinstance(one, str)
               else isinstance(one, (int, float)) and not isinstance(one, bool) for one in raw):
        raise BadAnswer(f"{where} holds what is no line's id")
    return raw


def _left(raw) -> list:
    """The places a change left as they are."""
    if not isinstance(raw, list) or len(raw) > MOST_LEFT or not all(isinstance(one, dict) for one in raw):
        raise BadAnswer(f"the places it left are no list of at most {MOST_LEFT}")
    left = []
    for at, one in enumerate(raw, start=1):
        where = f"place {at} it left"
        _only(one, ("lines", "why"), where)
        lines = _ids(one.get("lines"), where)
        if not 0 < len(lines) <= MOST_LEFT_LINES:
            raise BadAnswer(f"{where} names {len(lines)} lines")
        left.append({"lines": lines, "why": _text(one.get("why"), MOST_LEFT_WHY, f"why {where}")})
    chars = len(json.dumps(left, ensure_ascii=False))
    if chars > MOST_LEFT_CHARS:
        raise BadAnswer(f"the places it left take {chars:,} characters, more than {MOST_LEFT_CHARS:,}")
    return left


def _text(value, most, what) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise BadAnswer(f"{what} is no text")
    if len(text) > most:
        raise BadAnswer(f"{what} takes {len(text):,} characters, more than {most:,}")
    return text


def _card(raw) -> dict:
    if not isinstance(raw, dict):
        raise BadAnswer("its card is no object")
    _only(raw, ("title", "rows"), "its card")
    rows = raw.get("rows") or []
    if not isinstance(rows, list) or len(rows) > MOST_CARD_ROWS or not all(isinstance(row, dict) for row in rows):
        raise BadAnswer(f"its card's rows are no list of at most {MOST_CARD_ROWS}")
    return {"title": _text(raw.get("title"), MOST_TITLE, "its card's title"),
            "rows": [_card_row(row, f"row {at} of its card") for at, row in enumerate(rows, start=1)]}


def _card_row(raw, where) -> dict:
    _only(raw, ("name", "text", "value"), where)
    row = {"name": _text(raw.get("name"), MOST_NAME, f"the name of {where}")}
    if raw.get("text") is not None:
        row["text"] = _text(raw["text"], MOST_TEXT, f"the text of {where}")
    value = raw.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise BadAnswer(f"the value of {where} is neither a number nor a text")
    row["value"] = _text(value, MOST_VALUE, f"the value of {where}") if isinstance(value, str) else value
    return row
