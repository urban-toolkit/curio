"""JSON text parsed, and written indented or to a file, in one place.

Every JSON text the backend, the sandbox and ``utk_curio/common/`` parse, a
request's body among them, and every one they write indented or to a file
goes through this module, but for three calls
``sandbox/tests/test_json_text_guard.py`` lists, so a value nested deeper
than Python takes, from a node, a file, a request, a model or a portal, fails
in words, as JSON that does not parse or as a value too deep to write, never
with ``RecursionError``.

- :func:`loads` and :func:`load` raise :class:`NestedTooDeep`, a
  ``json.JSONDecodeError``, for a text nested deeper than Python's parser
  reads (about 10,000 levels on Python 3.12), so each caller answers it as
  it answers any text that does not parse. The backend's and the sandbox's
  Flask apps parse a request's body with it (:func:`flask_json`).
- :func:`dumps` and :func:`dump` write compact text with the C encoder, which
  takes a level where the parser takes one, so any value the parser read is
  written. Python's own encoder writes an indented text, a frame of the stack
  a level: such a text is written only when its value nests within the
  levels the stack has left (about 1,000, less the caller's frames), measured
  before anything is written. Past them, or past the C encoder's own levels
  for a value made in Python, they raise :class:`TooDeepToWrite`, and
  :func:`dump` writes nothing.

A compact ``json.dumps`` called directly is the C encoder too. The guard
fails on any other call of json's four functions in those folders but the
three it lists with their reasons, in modules that import no Curio module.
"""

from __future__ import annotations

import json
import sys
from typing import Any

#: The words of :class:`NestedTooDeep`.
NESTED_TOO_DEEP_TO_READ = "it is nested too deep to read"

#: The words of :class:`TooDeepToWrite`.
NESTED_TOO_DEEP_TO_WRITE = "it is nested too deep to write"

#: The frames Python's encoder takes beside one a level, and a few more.
_ENCODER_FRAMES = 10

_CONTAINERS = (list, tuple, dict)


class NestedTooDeep(json.JSONDecodeError):
    """A JSON text nested deeper than Python's parser reads: a text that does
    not parse, whose words are :data:`NESTED_TOO_DEEP_TO_READ`, at no place
    of it."""

    def __init__(self) -> None:
        ValueError.__init__(self, NESTED_TOO_DEEP_TO_READ)
        self.msg, self.doc, self.pos, self.lineno, self.colno = NESTED_TOO_DEEP_TO_READ, "", 0, 1, 1

    def __reduce__(self):
        return type(self), ()


class TooDeepToWrite(ValueError):
    """A value nested deeper than its JSON is written, in the words of
    :data:`NESTED_TOO_DEEP_TO_WRITE`."""

    def __init__(self) -> None:
        super().__init__(NESTED_TOO_DEEP_TO_WRITE)

    def __reduce__(self):
        return type(self), ()


def loads(text, **kwargs) -> Any:
    """``json.loads(text, **kwargs)``, :class:`NestedTooDeep` for a text
    nested deeper than the parser reads."""
    try:
        return json.loads(text, **kwargs)
    except RecursionError:
        raise NestedTooDeep() from None


def load(handle, **kwargs) -> Any:
    """:func:`loads` of what *handle* reads, as ``json.load`` reads it."""
    return loads(handle.read(), **kwargs)


def dumps(value, *, indent=None, **kwargs) -> str:
    """``json.dumps(value, indent=indent, **kwargs)``: compact by the C
    encoder, indented only within the levels the stack has left (measured
    first, :func:`deeper_than`), else :class:`TooDeepToWrite`."""
    if indent is not None and deeper_than(value, _levels_left()):
        raise TooDeepToWrite()
    try:
        return json.dumps(value, indent=indent, **kwargs)
    except RecursionError:
        raise TooDeepToWrite() from None


def dump(value, handle, **kwargs) -> None:
    """Write :func:`dumps` of *value* to *handle* once it is whole: nothing
    of a value it refuses."""
    handle.write(dumps(value, **kwargs))


def reply(response, **kwargs) -> Any:
    """The JSON an HTTP reply holds, as its own ``json()`` parses it,
    :class:`NestedTooDeep` for one nested deeper than the parser reads."""
    try:
        return response.json(**kwargs)
    except RecursionError:
        raise NestedTooDeep() from None


def flask_json(app):
    """*app*'s JSON, Flask's own but parsed by :func:`loads` and written by
    :func:`dumps`: a request's body nested deeper than the parser reads is
    one that does not parse, which ``request.get_json`` answers with 400, or
    None where it is silent, and a response's value too deep to write raises
    :class:`TooDeepToWrite`."""
    from flask.json.provider import DefaultJSONProvider

    class Provider(DefaultJSONProvider):
        def dumps(self, obj, **kwargs):
            kwargs.setdefault("default", self.default)
            kwargs.setdefault("ensure_ascii", self.ensure_ascii)
            kwargs.setdefault("sort_keys", self.sort_keys)
            return dumps(obj, **kwargs)

        def loads(self, s, **kwargs):
            return loads(s, **kwargs)

    return Provider(app)


def deeper_than(value, levels: int) -> bool:
    """Whether *value* nests lists, tuples and dicts more than *levels*
    deep, a list of numbers being one level, walked with no recursion."""
    return any(level > levels for level in _levels_of(value))


def depth(value) -> int:
    """How deep *value* nests lists, tuples and dicts, as :func:`deeper_than`
    counts: 0 for a number or a string. *value* holds none of them inside
    itself, as a parsed value never does."""
    return max(_levels_of(value), default=0)


def _levels_of(value):
    """The level of each list, tuple and dict of *value*, itself 1, walked
    with no recursion."""
    stack = [(value, 1)] if isinstance(value, _CONTAINERS) else []
    while stack:
        item, level = stack.pop()
        yield level
        children = item.values() if isinstance(item, dict) else item
        stack.extend((child, level + 1) for child in children if isinstance(child, _CONTAINERS))


def _levels_left() -> int:
    """The levels Python's encoder can still take here: the recursion limit
    less the frames on this thread's stack and :data:`_ENCODER_FRAMES`."""
    frames, frame = 0, sys._getframe()
    while frame is not None:
        frames, frame = frames + 1, frame.f_back
    return sys.getrecursionlimit() - frames - _ENCODER_FRAMES
