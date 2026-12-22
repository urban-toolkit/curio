"""What a node's code asks ``curio_load_tiles`` for, read before the node runs.

Node code has no network, so the map tiles it reads are downloaded before it
starts, and which ones they are is read out of its text. :func:`calls_in` gives
every call of the function with what each argument holds. It runs nothing.

An argument is read when the code writes it out: a number, a text, ``None``, a
list or a tuple of numbers and texts, a minus sign before a number, a product
of whole numbers, ``int(...)`` of one of these, or a name for one of these. So
is the photo: an input of the node, ``curio_load_collection`` with a dataset's
id, or a name for one of them. A name stands for what it was given when the
whole code gives it a value once, by a plain ``name = value`` on a line above,
outside any function, loop, branch, ``try`` or ``with``. Anything else is known
only once the code runs, and the call says which argument that is
(:attr:`Call.unread`).

A value is handed over as the code has it. Whether it makes sense is for who
asks to say, once the photo is known to be one of map tiles: any other photo
passes through the function whatever its arguments hold.

The function looks its tiles up by the arguments it was really called with
(``tile_grid.call_key``), so a list the code changes after the line it was
read from finds none, and the run says so.

The code is anyone's and this runs in the backend, so what a read costs has
bounds of its own:

- code longer than ``tile_files.MOST_CODE`` characters is not parsed;
- a list holds numbers and texts, never another list, so no name can double
  the one above it, line after line;
- a whole number ends at :data:`LARGEST`, which each product is held to;
- names are worked out in the order the code gives them, each once, so a chain
  of them may have any length, and one value nests at most :data:`DEEPEST`
  operations;
- the keys of all the calls hold at most :data:`MOST_WRITTEN` characters.
"""

from __future__ import annotations

import ast
import re
import warnings
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from utk_curio.common import shared_constants, tile_files, tile_grid

#: The function whose calls are read, and its arguments in their order.
FUNCTION = "curio_load_tiles"
ARGUMENTS = ("photo", "tiles", "bounds", "zoom", "most")

#: The largest whole number that is read.
LARGEST = 10**12

#: How many operations deep a value is followed, such as the products of
#: ``2 * 3 * 4``.
DEEPEST = 30

#: The most characters the keys of all the calls write out, a list that
#: several calls name counted for each of them. The ids that fit in code of
#: the greatest length are a fifth of it.
MOST_WRITTEN = 1_000_000

#: What a number counts for among those characters.
_NUMBER_WRITTEN = 20

#: The longest text ``int(...)`` is read of.
_LONGEST_NUMBER = 40

#: An input of the node, by its circle (``sandbox/util/input_names.py``).
_INPUT_RE = re.compile(r"input_(0|[1-9][0-9]{0,2})")

#: A dataset's id, as node code names one.
_ITEM_ID_RE = re.compile(shared_constants.read("catalogCode")["itemId"])

#: What the parser calls the code. What it warns of there, such as an escape
#: that is none, is the run's to print, which compiles the code too.
_NODE_CODE = "<node code>"
warnings.filterwarnings("ignore", module=re.escape(_NODE_CODE))

#: What stands for a value that only the code can work out.
_UNREAD = object()


@dataclass(frozen=True)
class Input:
    """A photo that comes in on the node's circle *slot*: ``input_<slot>``."""

    slot: int


@dataclass(frozen=True)
class Dataset:
    """A photo the code loads itself: ``curio_load_collection("<id>")``."""

    id: str


@dataclass(frozen=True)
class Call:
    """One call of ``curio_load_tiles``.

    *photo* is None when only the code can tell which one it is. *tiles* and
    *bounds* are tuples, *zoom* and *most* whole numbers, each None when it is
    left out, and each what the code writes when that is something else. *key*
    is what a run's request holds the call's tiles under.

    *unread* is None for a call that was read whole. Any other has no *key*,
    and *unread* names the first thing in the way: one of :data:`ARGUMENTS`;
    ``*args`` or ``**kwargs``; the name of an argument the function does not
    have; ``a 6th argument``; or, for one, ``tiles, given twice``. The argument
    itself is then None.
    """

    photo: Input | Dataset | None
    tiles: Any = None
    bounds: Any = None
    zoom: Any = None
    most: Any = None
    key: str | None = None
    unread: str | None = None


def calls_in(code: str) -> tuple[Call, ...]:
    """Every call of ``curio_load_tiles`` in *code*, in its order.

    *code* is a node's as its run sends it, its lines indented as the body of a
    function or not. There is no call to read in code that does not name the
    function or that gives the name a meaning of its own, in code too long to
    read (``tile_files.MOST_CODE``), nor in code that does not parse, whose run
    then says what is wrong with it.
    """
    return Reader(code).calls


class Reader:
    """One read of a node's code: its :attr:`calls`, and :attr:`looked_at`, how
    much was looked at for them: each part of the code's tree, each value
    worked out and each character of a key."""

    def __init__(self, code: str) -> None:
        self.calls: tuple[Call, ...] = ()
        self.looked_at = 0
        self._written = 0
        #: How many places of the code give each name a value, take it away or
        #: declare it, in any scope.
        self._given: Counter[str] = Counter()
        #: The last line of the statement that gives a name, and its value.
        self._values: dict[str, tuple[int, Any]] = {}
        if not isinstance(code, str) or len(code) > tile_files.MOST_CODE or FUNCTION not in code:
            return
        parsed = _parsed(code)
        if parsed is None:
            return
        tree, body = parsed
        found = []
        for node in ast.walk(tree):
            self.looked_at += 1
            for name in _names_given(node):
                self._given[name] += 1
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == FUNCTION:
                found.append(node)
        if self._given[FUNCTION]:
            return
        self._work_out_names(body)
        # The walk goes level by level, and a code is read line by line.
        found.sort(key=lambda node: (node.lineno, node.col_offset))
        self.calls = tuple(self._call(node) for node in found)

    def _work_out_names(self, body: list[ast.stmt]) -> None:
        """What each name the code gives once stands for, when a plain ``name =
        value`` among the statements of its *body* gives it. Each is worked out
        after those above it, which it may name."""
        for statement in body:
            if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
                continue
            target = statement.targets[0]
            if isinstance(target, ast.Name) and self._given[target.id] == 1:
                value = self._value(statement.value, statement.lineno)
                self._values[target.id] = (statement.end_lineno, value)

    def _call(self, node: ast.Call) -> Call:
        """What one call asks for."""
        given: dict[str, ast.expr] = {}
        wrong = None
        for position, argument in enumerate(node.args):
            if isinstance(argument, ast.Starred):
                wrong = "*args"
                break
            if position == len(ARGUMENTS):
                wrong = "a 6th argument"
                break
            given[ARGUMENTS[position]] = argument
        for keyword in node.keywords:
            if keyword.arg is None:
                wrong = wrong or "**kwargs"
            elif keyword.arg not in ARGUMENTS:
                wrong = wrong or keyword.arg[:_LONGEST_NUMBER]
            elif keyword.arg in given:
                wrong = wrong or f"{keyword.arg}, given twice"
            else:
                given[keyword.arg] = keyword.value

        held = {name: self._value(given[name], node.lineno) if name in given else None for name in ARGUMENTS}
        photo = held.pop("photo")
        if not isinstance(photo, (Input, Dataset)):
            photo, wrong = None, wrong or "photo"
        for name in ("zoom", "most"):
            if isinstance(held[name], float) and held[name].is_integer():
                held[name] = _number(int(held[name]))
        for name, value in held.items():
            if value is _UNREAD or isinstance(value, (Input, Dataset)) or not self._may_write(value):
                held[name], wrong = None, wrong or name
        return Call(photo, **held, key=None if wrong else tile_grid.call_key(**held), unread=wrong)

    def _value(self, node: ast.expr, line: int, depth: int = 0) -> Any:
        """What *node* holds, in a statement or a call that starts on *line*: a
        number, a text, None, a tuple of numbers and texts, or a photo.
        :data:`_UNREAD` for anything else."""
        self.looked_at += 1
        if depth > DEEPEST:
            return _UNREAD
        if isinstance(node, ast.Constant):
            return node.value if node.value is None or isinstance(node.value, str) else _number(node.value)
        if isinstance(node, ast.Name):
            return self._named(node.id, line)
        if isinstance(node, (ast.List, ast.Tuple)):
            items = []
            for item in node.elts:
                value = self._value(item, line, depth + 1)
                if not isinstance(value, (int, float, str)):
                    return _UNREAD
                items.append(value)
            return tuple(items)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value = self._value(node.operand, line, depth + 1)
            return -value if isinstance(value, (int, float)) else _UNREAD
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            left = self._value(node.left, line, depth + 1)
            right = self._value(node.right, line, depth + 1)
            return _number(left * right) if isinstance(left, int) and isinstance(right, int) else _UNREAD
        if isinstance(node, ast.Call):
            return self._called(node, line, depth)
        return _UNREAD

    def _named(self, name: str, line: int) -> Any:
        """What *name* stands for on *line*."""
        if not self._given[name]:
            found = _INPUT_RE.fullmatch(name)
            return Input(int(found[1])) if found else _UNREAD
        last, value = self._values.get(name, (line, _UNREAD))
        return value if last < line else _UNREAD

    def _called(self, node: ast.Call, line: int, depth: int) -> Any:
        """What a call written as a value gives: ``int`` of a number or a text,
        or the photo ``curio_load_collection`` loads by an id written there."""
        if not isinstance(node.func, ast.Name) or self._given[node.func.id] or len(node.args) != 1 or node.keywords:
            return _UNREAD
        argument = node.args[0]
        if node.func.id == "curio_load_collection":
            named = argument.value if isinstance(argument, ast.Constant) else None
            return Dataset(named) if isinstance(named, str) and _ITEM_ID_RE.fullmatch(named) else _UNREAD
        if node.func.id != "int":
            return _UNREAD
        value = self._value(argument, line, depth + 1)
        if not isinstance(value, (int, float)) and not (isinstance(value, str) and len(value) <= _LONGEST_NUMBER):
            return _UNREAD
        try:
            return _number(int(value))
        except (ValueError, OverflowError):  # a text that is no number, or a number without end
            return _UNREAD

    def _may_write(self, value: Any) -> bool:
        """Whether the keys have room for *value* too (:data:`MOST_WRITTEN`).
        Once one value has none, no later one has."""
        if value is None:
            return True
        for item in value if isinstance(value, tuple) else (value,):
            if self._written > MOST_WRITTEN:
                break
            written = 1 + len(item) if isinstance(item, str) else _NUMBER_WRITTEN
            self._written += written
            self.looked_at += written
        return self._written <= MOST_WRITTEN


def _parsed(code: str) -> tuple[ast.Module, list[ast.stmt]] | None:
    """The tree of *code*, and the statements that stand in no other. None when
    it does not parse, as code nested too deeply for Python's parser does not."""
    indented = _is_indented(code)
    try:
        tree = ast.parse(f"def userCode():\n{code}" if indented else code, _NODE_CODE)
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return None
    return tree, tree.body[0].body if indented else tree.body


def _is_indented(code: str) -> bool:
    """Whether *code* is written as the body of a function: whether its first
    line that is no comment starts with a space or a tab."""
    for line in re.finditer(r"[^\r\n]+", code):
        said = line[0].strip()
        if said and not said.startswith("#"):
            return line[0][0] in " \t"
    return False


def _names_given(node: ast.AST) -> Iterable[str]:
    """The names that *node* by itself gives a value, takes away or declares."""
    if isinstance(node, ast.Name):
        return () if isinstance(node.ctx, ast.Load) else (node.id,)
    if isinstance(node, ast.arg):
        return (node.arg,)
    if isinstance(node, ast.alias):
        return (node.asname or node.name.partition(".")[0],)
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return node.names
    if isinstance(node, ast.MatchMapping):
        return (node.rest,) if node.rest else ()
    # A function, a class, an except, a pattern or a type parameter.
    name = getattr(node, "name", None)
    return (name,) if isinstance(name, str) else ()


def _number(value: Any) -> Any:
    """*value* when it is a number that is read, else :data:`_UNREAD`: True and
    False are none, nor is a whole number past :data:`LARGEST`."""
    if type(value) is float:
        return value
    return value if type(value) is int and abs(value) <= LARGEST else _UNREAD
