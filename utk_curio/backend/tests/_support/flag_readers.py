"""The readers of a flag of the environment in Curio's Python, found by a
search of its source rather than kept in a list, so that a new reader that
reads a flag by a rule of its own is found as it is written
(``test_scripts/test_launcher_env.py``).

A flag is read by one rule, ``env_flags.flag``. The search finds where the
code reads one otherwise:

- a comparison of a variable's value with a flag's words (``env_flags.YES``
  and ``env_flags.NO``, whatever their case), ``== "1"`` or
  ``in ("1", "true")`` for one, outside an ``assert``: the value read from
  the environment (``os.environ.get``, ``os.getenv``, ``os.environ[...]``,
  the ``get`` of a mapping named ``env``, ``environ`` or ``environment``,
  or ending so), through ``strip``, ``lower`` and the like, ``str`` or
  ``or ""``, or through a name it was given in the same function or
  module; the words written out, or a collection of them the module names,
  ``YES`` and ``NO`` among them. A variable that one comparison or another
  also compares with a word of no flag holds a value, not a flag
  (:func:`own_rules`).
- a test of the truth of a flag's value (``if``, ``while``, ``not``,
  ``bool``, ``and``, ``or``), or of whether the environment holds it
  (``"NAME" in os.environ``), which takes ``0`` for on: a flag here is a
  variable a call of the rule reads somewhere in the code (``flag``,
  ``env_flag``, ``_env_flag``) or one compared with a flag's words alone.
  A variable that only such a test reads looks like a value whose presence
  is asked, so the search cannot tell it is a flag.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from utk_curio.common import env_flags

#: The words of a flag, whatever their case.
FLAG_WORDS = env_flags.YES | env_flags.NO

#: The calls that read a flag by the rule, by the name they are called by.
RULE_CALLS = frozenset({"flag", "env_flag", "_env_flag"})

#: The methods of a text a reader may call on a value before it compares it.
_TEXT_METHODS = frozenset({"strip", "lstrip", "rstrip", "lower", "upper", "casefold"})

#: How the name of a mapping of the environment ends.
_ENVIRONMENT_NAMES = ("env", "environ", "environment")

#: The collections a module may name its words in.
_COLLECTION_CALLS = frozenset({"frozenset", "set", "tuple", "list"})


@dataclass(frozen=True, order=True)
class Reading:
    """A read of a variable of the environment that is compared with words,
    or tested for its truth (no words): the file, its line, the function it
    is in (``<module>`` outside any), the variable (its name, or ``?`` and
    the code that names it, where the code names it by a value it is given)
    and the words."""

    path: str
    line: int
    scope: str
    variable: str
    words: tuple[str, ...]


def curio_sources(root: Path) -> Iterator[tuple[str, str]]:
    """Each Python file of Curio's code in the checkout *root*: every one
    under ``utk_curio/`` but those of a ``node_modules`` folder, and
    ``curio.py``; as its path from *root* and its text."""
    for path in sorted((root / "utk_curio").rglob("*.py")):
        if "node_modules" in path.parts:
            continue
        yield path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")
    launcher = root / "curio.py"
    if launcher.is_file():
        yield "curio.py", launcher.read_text(encoding="utf-8")


def scan(sources: Iterable[tuple[str, str]]) -> tuple[list[Reading], set[str]]:
    """Every :class:`Reading` in *sources*, pairs of a file's path and its
    text, and the variables a call of the rule reads (:data:`RULE_CALLS`). A
    file that does not parse runs no code, so it reads nothing."""
    readings: list[Reading] = []
    rule_reads: set[str] = set()
    for path, text in sources:
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        search = _Search(path, tree)
        search.visit(tree)
        readings += search.readings.values()
        rule_reads |= search.rule_reads
    return sorted(readings), rule_reads


def own_rules(sources: Iterable[tuple[str, str]]) -> tuple[list[Reading], list[Reading]]:
    """The readers of a flag by a rule of their own in *sources*, and the
    readers of a value that takes a flag's word among others.

    The comparisons of one variable, or, for a variable the code names by a
    value it is given, those of one function, are taken together. Where all
    the words they hold, the empty one left out, are a flag's, each is a
    reader of a flag by a rule of its own; where some are a flag's and some
    are not, the variable holds a value, and each comparison that holds a
    flag's word reads a value that takes one. A test of a flag's truth is a
    reader by a rule of its own too."""
    readings, flags = scan(sources)
    groups: dict[object, list[Reading]] = defaultdict(list)
    for reading in readings:
        if reading.words:
            key = reading.variable if not reading.variable.startswith("?") else (
                reading.path, reading.scope, reading.variable)
            groups[key].append(reading)
    own: list[Reading] = []
    values: list[Reading] = []
    for key, group in groups.items():
        words = {word.strip().lower() for reading in group for word in reading.words} - {""}
        if not words & FLAG_WORDS:
            continue
        if words <= FLAG_WORDS:
            own += group
            if isinstance(key, str):
                flags.add(key)
        else:
            values += [reading for reading in group
                       if {word.strip().lower() for word in reading.words} & FLAG_WORDS]
    own += [reading for reading in readings if not reading.words and reading.variable in flags]
    return sorted(own), sorted(values)


def _is_environment(node: ast.AST) -> bool:
    """Whether *node* names a mapping of the environment."""
    if isinstance(node, ast.Name):
        return node.id.lower().endswith(_ENVIRONMENT_NAMES)
    if isinstance(node, ast.Attribute):
        return node.attr.lower().endswith(_ENVIRONMENT_NAMES)
    return False


def _module_constants(tree: ast.Module) -> tuple[dict[str, str], dict[str, frozenset[str]]]:
    """The texts and the collections of texts *tree*'s module names at its
    top level."""
    texts: dict[str, str] = {}
    collections: dict[str, frozenset[str]] = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            target, value = statement.target, statement.value
        else:
            continue
        if not isinstance(target, ast.Name):
            continue
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            texts[target.id] = value.value
        else:
            words = _literal_words(value)
            if words is not None:
                collections[target.id] = words
    return texts, collections


def _literal_words(node: ast.AST) -> frozenset[str] | None:
    """The texts a literal collection of texts holds, written out or passed
    to ``frozenset``, ``set``, ``tuple`` or ``list``; None for anything else."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _COLLECTION_CALLS \
            and len(node.args) == 1 and not node.keywords:
        node = node.args[0]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts and all(
            isinstance(item, ast.Constant) and isinstance(item.value, str) for item in node.elts):
        return frozenset(item.value for item in node.elts)
    return None


def _bound_in(body: list[ast.stmt]) -> Iterator[ast.Assign | ast.AnnAssign]:
    """The assignments of *body*, outside the functions and classes it
    defines."""
    for statement in body:
        for node in _walk_outside_definitions(statement):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                yield node


def _walk_outside_definitions(node: ast.AST) -> Iterator[ast.AST]:
    yield node
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield from _walk_outside_definitions(child)


class _Search(ast.NodeVisitor):
    """The readings of one module (:func:`scan`)."""

    def __init__(self, path: str, tree: ast.Module):
        self.path = path
        self.texts, self.collections = _module_constants(tree)
        self.readings: dict[tuple[int, int, bool], Reading] = {}
        self.rule_reads: set[str] = set()
        self._scopes: list[tuple[str, dict[str, str]]] = [("<module>", {})]
        self._scopes[0][1].update(self._bindings(tree.body))
        self._in_assert = 0

    # -- what a node reads -------------------------------------------------

    def _name_of(self, node: ast.AST) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name) and node.id in self.texts:
            return self.texts[node.id]
        return "?" + ast.unparse(node)

    def _read(self, node: ast.AST) -> str | None:
        """The variable *node* reads from the environment, else None."""
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get" and _is_environment(func.value) and node.args:
                return self._name_of(node.args[0])
            getenv = (isinstance(func, ast.Attribute) and func.attr == "getenv") or (
                isinstance(func, ast.Name) and func.id == "getenv")
            if getenv and node.args:
                return self._name_of(node.args[0])
        if isinstance(node, ast.Subscript) and _is_environment(node.value):
            return self._name_of(node.slice)
        return None

    def _variable(self, node: ast.AST, *, truth: bool = False) -> str | None:
        """The variable whose value *node* is, read here or bound to a name
        before, through the calls a reader makes on it; None for another
        value. For a test of truth, ``int`` is such a call too."""
        while True:
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in _TEXT_METHODS:
                node = node.func.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args and (
                    node.func.id == "str" or (truth and node.func.id == "int")):
                node = node.args[0]
            elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                node = node.values[0]
            else:
                break
        if isinstance(node, ast.Name):
            for _, bound in reversed(self._scopes):
                if node.id in bound:
                    return bound[node.id]
            return None
        return self._read(node)

    def _words(self, node: ast.AST) -> frozenset[str] | None:
        """The words *node* holds: a text, a literal collection of texts, a
        collection the module names, or ``YES`` and ``NO``."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return frozenset({node.value})
        literal = _literal_words(node)
        if literal is not None:
            return literal
        if isinstance(node, ast.Name) and node.id in self.collections:
            return self.collections[node.id]
        named = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        return {"YES": env_flags.YES, "NO": env_flags.NO}.get(named)

    def _bindings(self, body: list[ast.stmt]) -> dict[str, str]:
        bound: dict[str, str] = {}
        for assignment in _bound_in(body):
            targets = assignment.targets if isinstance(assignment, ast.Assign) else [assignment.target]
            if len(targets) != 1 or not isinstance(targets[0], ast.Name) or assignment.value is None:
                continue
            variable = self._variable(assignment.value)
            if variable is not None:
                bound[targets[0].id] = variable
        return bound

    def _keep(self, node: ast.AST, variable: str, words: frozenset[str]) -> None:
        key = (node.lineno, node.col_offset, bool(words))
        self.readings.setdefault(key, Reading(
            self.path, node.lineno, self._scopes[-1][0], variable, tuple(sorted(words))))

    def _truth(self, node: ast.AST) -> None:
        """Keep the reads of the environment *node* tests the truth of."""
        if self._in_assert:
            return
        if isinstance(node, ast.BoolOp):
            for value in node.values:
                self._truth(value)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            self._truth(node.operand)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "bool" \
                and len(node.args) == 1:
            self._truth(node.args[0])
        else:
            variable = self._variable(node, truth=True)
            if variable is not None:
                self._keep(node, variable, frozenset())

    # -- the visit ---------------------------------------------------------

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._scopes.append((node.name, {}))
        self._scopes[-1][1].update(self._bindings(node.body))
        self.generic_visit(node)
        self._scopes.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_Assert(self, node: ast.Assert) -> None:
        self._in_assert += 1
        self.generic_visit(node)
        self._in_assert -= 1

    def visit_Compare(self, node: ast.Compare) -> None:
        if not self._in_assert and all(isinstance(op, (ast.Eq, ast.NotEq, ast.In, ast.NotIn)) for op in node.ops):
            operands = [node.left, *node.comparators]
            if len(operands) == 2 and isinstance(node.ops[0], (ast.In, ast.NotIn)) and _is_environment(operands[1]):
                self._keep(node, self._name_of(operands[0]), frozenset())
            else:
                self._compared(operands)
        self.generic_visit(node)

    def _compared(self, operands: list[ast.expr]) -> None:
        for at, operand in enumerate(operands):
            variable = self._variable(operand)
            if variable is None:
                continue
            words: set[str] = set()
            for other in operands[:at] + operands[at + 1:]:
                words |= self._words(other) or set()
            if words:
                self._keep(operand, variable, frozenset(words))
            return

    def visit_If(self, node: ast.If) -> None:
        self._truth(node.test)
        self.generic_visit(node)

    visit_While = visit_If

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self._truth(node.test)
        self.generic_visit(node)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> None:
        if isinstance(node.op, ast.Not):
            self._truth(node.operand)
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        for condition in node.ifs:
            self._truth(condition)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        if name == "bool" and len(node.args) == 1:
            self._truth(node.args[0])
        if name in RULE_CALLS and node.args:
            variable = self._name_of(node.args[0])
            if not variable.startswith("?"):
                self.rule_reads.add(variable)
        self.generic_visit(node)
