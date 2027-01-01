"""A document that runs, as the code of its node: one call of a function of its package.

A package brings a grammar with the function that takes a document of it
(``packages/domain/grammars.py``). As the node runs, the document is that
function's argument::

    from garden_plan import plan

    return plan(checked({"season": "spring", "beds": input_0}))

So the node runs, is stored, goes out of date and is copied as a node with
code is. ``checked`` is the sandbox's check by the grammar's rules
(``sandbox/util/documents.py``).

:func:`as_call` writes the call with the document's chips still in it, which
``code_references.resolve_references`` then writes as in any Python code. A
chip that is a whole value is that value, in quotes or not: ``"[!! input_1
!!]"`` is what input 1 holds, and not its name. A document is read here only to
be written as Python and to say where it is no JSON.

The headless twin of ``src/utils/references/documentCall.ts``. A stored result
is found by its node's code, so both write the same text, to the letter: one
table of cases, ``documentCall.cases.json`` beside the TypeScript module, is
read by Jest and by ``tests/test_execution/test_document_call.py``.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_left

from utk_curio.backend.app.execution.code_references import REFERENCE_RE, parse_reference

#: How deep a document may nest: Python's own parser stops at 200.
MAX_DEPTH = 100

_NUMBER_RE = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?(?![0-9A-Za-z_.])")
_WORD_RE = re.compile(r"(true|false|null)(?![0-9A-Za-z_])")
_PYTHON_WORDS = {"true": "True", "false": "False", "null": "None"}
#: What stands between a string's quotes and its chips.
_TEXT_RE = re.compile(r'(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*')
_LONE_SURROGATE_RE = re.compile("[\ud800-\udfff]")
_CLOSES = {"{": "}", "[": "]"}


class _Mistake(Exception):
    """Where the document is no JSON, and what is wrong there."""

    def __init__(self, at: int, words: str):
        super().__init__(words)
        self.at = at


def as_call(document: str, run: str, *, checked: bool = True) -> tuple[str, str | None]:
    """``(code, mistake)``: the call of *run*, ``<module>:<name>``, with
    *document* as its argument, its chips as they are written, and None; or the
    document as it is, and the line and the column where it is no JSON. An empty
    document is ``{}``. *checked* false leaves the sandbox's check out, for
    whoever runs the call elsewhere."""
    text = document if document.strip(" \t\n\r") else "{}"
    try:
        argument = _as_python(text)
    except _Mistake as mistake:
        line = text.count("\n", 0, mistake.at) + 1
        before = text[text.rfind("\n", 0, mistake.at) + 1:mistake.at]
        # Columns as the editor counts them, a character past U+FFFF as two.
        column = len(before.encode("utf-16-le", "surrogatepass")) // 2 + 1
        return document, f"Line {line}, column {column} of the document: {mistake}."
    module, _, name = run.partition(":")
    given = f"checked({argument})" if checked else argument
    return f"from {module} import {name}\n\nreturn {name}({given})", None


def _as_python(text: str) -> str:
    """*text*, JSON with chips, as a Python literal laid out as it is."""
    chips = {ref.start(): ref for ref in REFERENCE_RE.finditer(text)}
    starts = sorted(chips)
    out: list[str] = []
    #: The brackets open, each with the names its object holds so far.
    opened: list[tuple[str, set[str]]] = []
    wants, at = "value", 0

    def after_a_value() -> str:
        return "comma" if opened else "end"

    while True:
        start = at
        while at < len(text) and text[at] in " \t\n\r":
            at += 1
        out.append(text[start:at])
        if at == len(text):
            if opened:
                raise _Mistake(at, f"it ends here, and a {_CLOSES[opened[-1][0]]} is missing")
            return "".join(out)
        char = text[at]
        if wants in ("first name", "name"):
            if char == '"':
                name, written, end = _string(text, at, chips, starts, name=True)
                if name in opened[-1][1]:
                    raise _Mistake(at, f"{json.dumps(name, ensure_ascii=False)} is there twice")
                opened[-1][1].add(name)
                out.append(written)
                wants, at = "colon", end
                continue
            if char != "}":
                raise _Mistake(at, "a name in double quotes is missing before this")
            if wants == "name":
                raise _Mistake(at, "there is a comma too many before this")
        elif wants == "colon":
            if char != ":":
                raise _Mistake(at, "a colon is missing before this")
            out.append(char)
            wants, at = "value", at + 1
            continue
        elif wants == "end":
            raise _Mistake(at, "nothing can follow the document")
        elif wants == "comma":
            if char == ",":
                out.append(char)
                wants, at = ("name" if opened[-1][0] == "{" else "item"), at + 1
                continue
            if char not in "}]":
                raise _Mistake(at, "a comma is missing before this")
        elif at in chips:
            out.append(chips[at].group(0))
            wants, at = after_a_value(), chips[at].end()
            continue
        elif char == '"':
            _, written, at = _string(text, at, chips, starts, name=False)
            out.append(written)
            wants = after_a_value()
            continue
        elif char in "{[":
            if len(opened) == MAX_DEPTH:
                raise _Mistake(at, f"it is nested more than {MAX_DEPTH} deep")
            opened.append((char, set()))
            out.append(char)
            wants, at = ("first name" if char == "{" else "first item"), at + 1
            continue
        elif not (char == "]" and wants in ("first item", "item")):
            found = _WORD_RE.match(text, at) or _NUMBER_RE.match(text, at)
            if found is None:
                raise _Mistake(at, "a value is missing before this" if char in ",:]}" else
                               "this is no value: a text stands in double quotes")
            out.append(_PYTHON_WORDS.get(found.group(0), found.group(0)))
            wants, at = after_a_value(), found.end()
            continue
        elif wants == "item":
            raise _Mistake(at, "there is a comma too many before this")
        # A bracket that closes.
        if _CLOSES[opened[-1][0]] != char:
            raise _Mistake(at, f"a {_CLOSES[opened[-1][0]]} is missing before this")
        opened.pop()
        out.append(char)
        wants, at = after_a_value(), at + 1


def _string(text: str, at: int, chips: dict, starts: list[int], *, name: bool) -> tuple[str, str, int]:
    """The string that starts at *at*: ``(its text, as Python writes it, where
    it ends)``. One that is a single chip of an input or of a layer, and no
    *name*, is that chip alone."""
    said, written, inside, start = [], [], [], at + 1
    while True:
        following = bisect_left(starts, start)
        chip = starts[following] if following < len(starts) else len(text)
        found = _TEXT_RE.match(text, start, chip)
        piece = json.loads(f'"{found.group(0)}"')
        said.append(piece)
        written.append(_in_a_python_string(piece))
        start = found.end()
        if start != chip or chip == len(text):
            break
        said.append(chips[chip].group(0))
        written.append(chips[chip].group(0))
        inside.append(chips[chip])
        start = chips[chip].end()
    if start == len(text) or text[start] in "\r\n":
        raise _Mistake(at, "this text has no closing quote")
    if text[start] != '"':
        raise _Mistake(start, "a text cannot hold this: write \\\\ for a backslash and \\n for a new line")
    whole = "".join(said)
    if not name and len(inside) == 1 and whole == inside[0].group(0):
        parsed = parse_reference(inside[0].group(1))
        if parsed["kind"] == "input" and "column" not in parsed:
            return whole, whole, start + 1
    return whole, f'"{"".join(written)}"', start + 1


def _in_a_python_string(text: str) -> str:
    """*text* between the double quotes of a Python string: as JSON writes it,
    with a half of a surrogate pair, which no file can hold, as its escape, and
    a chip's brackets that were written as an escape kept from being one."""
    written = json.dumps(text, ensure_ascii=False)[1:-1]
    written = _LONE_SURROGATE_RE.sub(lambda half: f"\\u{ord(half.group(0)):04x}", written)
    return written.replace("[!!", "\\x5b!!")
