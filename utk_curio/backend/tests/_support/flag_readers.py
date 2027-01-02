"""The readers of a flag of the environment in the repository's Python,
found by a search of its source rather than kept in a list, so that a new
reader that reads a flag by a rule of its own is found as it is written
(``test_scripts/test_launcher_env.py``). The search reads every Python file
of the repository: those at its top, ``curio.py`` and ``setup.py``, and
those of the folders that hold its Python, Curio's code and its tests, the
e2e tests among them, the scripts, the packages' node code, the docs'
examples and the server for weather runs (:func:`curio_sources`,
:data:`PYTHON_FOLDERS`); and the Python
the repository's shell scripts, workflows and actions run inline, a
heredoc's, a ``-c``'s or a step's whose shell is Python
(:func:`inline_sources`). A test on a checkout fails on a Python file the
repository tracks that the search does not read. The lines of a shell
script or a step, and JavaScript, are not Python, and the search reads
none.

A flag is read by one rule, ``env_flags.flag``. A variable of the
environment is a flag where the code reads it as one anywhere:

- by a call of the rule, or of a function that hands the rule a name it is
  given, as ``tour._switch`` does, found by the search from
  :data:`RULE_CALLS`; the name written out, a text the module names, or one
  another module names (``parts.LIST_PARTS``), any value of a dict or a
  collection of texts the module names (``stacks.OPT_IN[marker]``), or a
  loop's name over texts;
- by a comparison with a flag's words alone;
- by a test of its truth or presence alone, where no code reads its value
  and no comparison compares it with a word of no flag: a switch, which
  ``if os.environ.get("CURIO_X"):`` reads when nothing else reads it.

The search finds where the code reads a flag otherwise:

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
  ``bool``, ``and``, ``or``, ``is None``, ``== ""``), or of whether the
  environment holds it (``"NAME" in os.environ``), which takes ``0`` for
  on.

A variable whose value the code reads elsewhere than in such a test or
comparison, passing it to a call, returning, keeping or formatting it, as
``int(raw)`` does, holds a value, whose presence a test may ask. A variable
the code names through a value it cannot follow (a function's parameter, a
loop's name over what is not texts) is judged in its function alone.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from utk_curio.common import env_flags

#: The words of a flag, whatever their case.
FLAG_WORDS = env_flags.YES | env_flags.NO

#: The calls that read a flag by the rule, by the name they are called by;
#: the functions that hand one of them a name they are given are found
#: (:func:`scan`).
RULE_CALLS = frozenset({"flag", "env_flag", "_env_flag"})

#: The methods of a text a reader may call on a value before it compares it.
_TEXT_METHODS = frozenset({"strip", "lstrip", "rstrip", "lower", "upper", "casefold"})

#: How the name of a mapping of the environment ends.
_ENVIRONMENT_NAMES = ("env", "environ", "environment")

#: The collections a module may name its words in.
_COLLECTION_CALLS = frozenset({"frozenset", "set", "tuple", "list"})

#: How the name of a variable of the environment is written.
_VARIABLE_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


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


@dataclass(frozen=True)
class _Given:
    """A parameter of a function, by its place among the arguments a call
    passes it."""

    function: str
    index: int


@dataclass
class Found:
    """What :func:`scan` finds: each :class:`Reading`; the variables a call
    of the rule reads; and the variables whose value the code reads, each a
    name, or, for one named through a value, its file, function and code
    (:func:`_key`)."""

    readings: list[Reading] = field(default_factory=list)
    rule_reads: set[str] = field(default_factory=set)
    value_reads: set[object] = field(default_factory=set)


#: The folders of the repository that hold its Python, beside the files at
#: its top: Curio's code and its tests, the e2e tests among them, the
#: developer and CI scripts, the packages' node code, the docs' examples (a
#: model package to import) and the server for weather runs. The image ships
#: the Python of each but the last.
PYTHON_FOLDERS = ("utk_curio", "scripts", "packages", "docs", "docker")


def curio_sources(checkout: Path) -> Iterator[tuple[str, str]]:
    """Each Python file of the repository in the checkout whose folder is
    *checkout*: each at its top, then every one under :data:`PYTHON_FOLDERS`
    but those of a ``node_modules`` folder and of a model package's weights
    (``packages/<id>/models/``); as its path from *checkout* and its text."""
    for path in sorted(checkout.glob("*.py")):
        yield path.name, path.read_text(encoding="utf-8")
    for folder in PYTHON_FOLDERS:
        for path in sorted((checkout / folder).rglob("*.py")):
            parts = path.relative_to(checkout).parts
            if "node_modules" in parts or (parts[0] == "packages" and parts[2:3] == ("models",)):
                continue
            yield "/".join(parts), path.read_text(encoding="utf-8")


#: A shell word that runs Python: ``python`` or ``python3``, whatever its
#: case, named by a path or a variable too (``"$PYTHON"``,
#: ``"$venv/bin/python"``), after a space, an operator or ``(``.
_PYTHON = r"""(?:(?<=[\s;|&(`])|^)["']?[\w./${}-]*?(?i:python)3?["'}]?"""

#: Python's own options before its program (``-I``, ``-u``), ``-c`` left out.
_OPTIONS = r"""(?:[ \t]+-[A-Za-bd-z]\w*)*"""

#: A heredoc whose body Python reads as its program: ``python3 - <<'PY'``,
#: with its arguments and redirections, or ``python3 <<'PY'``; ``<<-`` takes
#: the tabs off its lines.
_HEREDOC = re.compile(
    _PYTHON + _OPTIONS
    + r"""(?:[ \t]+-(?=[ \t])[^\n]*?|[ \t]*)<<(?P<tabs>-?)[ \t]*(?P<quote>["']?)(?P<tag>\w+)(?P=quote)[^\n]*\n"""
    + r"""(?P<body>.*?)\n\t*(?P=tag)$""",
    re.M | re.S)

#: The program of a ``-c``, in single or in double quotes.
_INLINE = re.compile(
    _PYTHON + _OPTIONS + r"""[ \t]+-c[ \t]+(?:'(?P<single>[^']*)'|"(?P<double>(?:[^"\\]|\\.)*)")""",
    re.M | re.S)

#: An expression GitHub Actions puts its value in place of before a step's
#: shell reads it (``${{ ... }}``).
_ACTIONS_EXPRESSION = re.compile(r"\$\{\{.*?\}\}", re.S)

#: What the shell does to a text in double quotes or in a heredoc whose tag
#: is not quoted: a backslash it takes off the character after it, or an
#: expansion it puts a value in place of (a variable, ``${...}``,
#: ``$(...)``, a command in backquotes).
_SHELL_TEXT = re.compile(r"""\\(?P<backslashed>[$`"\\\n])|\$(?:\{[^}]*\}|\([^)]*\)|\w+|[@*#?$!-])|`[^`]*`""")

#: The name an expansion is read as: Python is handed the value it stands for.
_EXPANDED = "_expanded"


def _as_handed(text: str, *, expands: bool, quotes: bool = False) -> str:
    """*text* as Python is handed it: each expression of GitHub Actions,
    and, where the shell *expands* it, each expansion, read as one name
    (:data:`_EXPANDED`), and each backslash the shell takes off gone, the
    one before ``"`` only in double quotes (*quotes*)."""
    text = _ACTIONS_EXPRESSION.sub(_EXPANDED, text)
    if not expands:
        return text

    def handed(match: re.Match) -> str:
        backslashed = match.group("backslashed")
        if backslashed is None:
            return _EXPANDED
        if backslashed == '"' and not quotes:
            return match.group(0)
        return "" if backslashed == "\n" else backslashed

    return _SHELL_TEXT.sub(handed, text)


def inline_programs(path: str, text: str, first_line: int = 1) -> Iterator[tuple[str, str]]:
    """Each Python program the shell text *text* hands Python inline, *text*
    the file at *path* or a step of it that starts on its line *first_line*:
    a heredoc's body Python reads as its program, and the program of a
    ``-c`` in quotes; as ``<path>:<line>``, the line its text starts on, and
    its text as Python is handed it (:func:`_as_handed`)."""
    found = []
    for match in _HEREDOC.finditer(text):
        body = match.group("body")
        if match.group("tabs"):
            body = "\n".join(line.lstrip("\t") for line in body.split("\n"))
        found.append((match.start("body"), _as_handed(body, expands=not match.group("quote"))))
    for match in _INLINE.finditer(text):
        if match.group("single") is not None:
            found.append((match.start("single"), _as_handed(match.group("single"), expands=False)))
        else:
            found.append((match.start("double"), _as_handed(match.group("double"), expands=True, quotes=True)))
    for start, program in sorted(found):
        yield f"{path}:{first_line + text.count(chr(10), 0, start)}", program


def _steps_run(text: str) -> list[tuple[int, str, bool]]:
    """Each ``run`` of the workflow's or the action's text *text*, as GitHub
    Actions hands it to its step's shell: the line its text starts on, the
    text, and whether that shell is Python (``shell: python``)."""
    import yaml

    runs = []
    nodes = [yaml.compose(text, Loader=yaml.SafeLoader)]
    while nodes:
        node = nodes.pop()
        if isinstance(node, yaml.MappingNode):
            values = {key.value: value for key, value in node.value if isinstance(key, yaml.ScalarNode)}
            run, shell = values.get("run"), values.get("shell")
            if isinstance(run, yaml.ScalarNode):
                python = isinstance(shell, yaml.ScalarNode) and shell.value.strip().startswith("python")
                runs.append((run.start_mark.line + (2 if run.style in ("|", ">") else 1), run.value, python))
            nodes += [value for _key, value in node.value]
        elif isinstance(node, yaml.SequenceNode):
            nodes += node.value
    return sorted(runs)


def inline_sources(checkout: Path, paths: Iterable[str]) -> Iterator[tuple[str, str]]:
    """Each Python program the files at *paths* in the checkout run inline,
    as ``<path>:<line>`` and its text: a workflow's or an action's
    (``.yml``, ``.yaml``), each step's ``run`` read as GitHub Actions hands
    it to its shell (:func:`inline_programs`), or as one program where that
    shell is Python, and a shell script's, read as it is written."""
    for path in paths:
        text = (checkout / path).read_text(encoding="utf-8")
        if not path.endswith((".yml", ".yaml")):
            yield from inline_programs(path, text)
            continue
        for line, run, python in _steps_run(text):
            if python:
                yield f"{path}:{line}", _as_handed(run, expands=False)
            else:
                yield from inline_programs(path, run, line)


def _last_name(variable: str) -> str:
    """The last name of the code a variable named through a value is named
    by (``LIST_PARTS`` of ``?parts.LIST_PARTS``); the variable's own name
    for one named outright."""
    return variable.lstrip("?").rsplit(".", 1)[-1]


def _key(reading: Reading) -> object:
    """A variable as :func:`own_rules` takes its reads together: its name, or,
    for one named through a value, its file, function and code."""
    if reading.variable.startswith("?"):
        return reading.path, reading.scope, reading.variable
    return reading.variable


def scan(sources: Iterable[tuple[str, str]]) -> Found:
    """What *sources*, pairs of a file's path and its text, read of the
    environment (:class:`Found`). A file that does not parse runs no code,
    so it reads nothing.

    The calls of the rule are those of :data:`RULE_CALLS` and of each
    function that hands one of them a name it is given, at that name's
    place, found until no other is. A name a module gives through a text
    another module names (``parts.LIST_PARTS``, or a text imported by its
    name) is followed where one text of the sources has that name."""
    found = Found()
    texts: dict[str, set[str]] = defaultdict(set)
    calls: list[tuple[str, int, object]] = []
    for path, text in sources:
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        search = _Search(path, tree)
        search.visit(tree)
        found.readings += search.readings.values()
        found.value_reads |= search.value_reads
        calls += search.calls
        for name, value in search.texts.items():
            texts[name].add(value)
    named = {name: next(iter(values)) for name, values in texts.items()
             if len(values) == 1 and _VARIABLE_NAME.fullmatch(name)}

    def followed(variable: str) -> str:
        return named.get(_last_name(variable), variable) if variable.startswith("?") else variable

    found.readings = sorted(
        Reading(r.path, r.line, r.scope, followed(r.variable), r.words) for r in found.readings)
    found.value_reads = {
        followed(key[2]) if isinstance(key, tuple) and not followed(key[2]).startswith("?") else key
        for key in found.value_reads}
    places = {(name, 0) for name in RULE_CALLS}
    grown = True
    while grown:
        grown = False
        for callee, index, argument in calls:
            if (callee, index) not in places:
                continue
            if isinstance(argument, _Given):
                if (argument.function, argument.index) not in places:
                    places.add((argument.function, argument.index))
                    grown = True
            else:
                found.rule_reads |= {followed(name) for name in argument}
    found.rule_reads = {name for name in found.rule_reads if not name.startswith("?")}
    return found


def own_rules(sources: Iterable[tuple[str, str]]) -> tuple[list[Reading], list[Reading]]:
    """The readers of a flag by a rule of their own in *sources*, and the
    readers of a value that takes a flag's word among others.

    The reads of one variable, or, for a variable the code names by a value
    it is given, those of one function, are taken together (:func:`_key`).
    Where all the words its comparisons hold, the empty one left out, are a
    flag's, each is a reader of a flag by a rule of its own; where some are
    a flag's and some are not, the variable holds a value, and each
    comparison that holds a flag's word reads a value that takes one. A
    test of a flag's truth or presence is a reader by a rule of its own too:
    of a variable a call of the rule reads, one compared with a flag's words
    alone, and one only tested, whose value no code reads (a switch)."""
    found = scan(sources)
    flags: set[object] = set(found.rule_reads)
    values: set[object] = set(found.value_reads)
    groups: dict[object, list[Reading]] = defaultdict(list)
    tests: list[Reading] = []
    for reading in found.readings:
        if _compared_words(reading) is None:
            tests.append(reading)
        else:
            groups[_key(reading)].append(reading)
    own: list[Reading] = []
    value_readers: list[Reading] = []
    for key, group in groups.items():
        words = set().union(*(_compared_words(reading) for reading in group))
        if words <= FLAG_WORDS:
            own += group
            flags.add(key)
        else:
            values.add(key)
            value_readers += [reading for reading in group if _compared_words(reading) & FLAG_WORDS]
    flags |= {_key(reading) for reading in tests} - values
    own += [reading for reading in tests if _key(reading) in flags]
    return sorted(own), sorted(value_readers)


def _compared_words(reading: Reading) -> set[str] | None:
    """The words *reading* compares its variable with, the empty one left
    out, whatever their case; None for a test of its truth or presence, a
    comparison with the empty word alone among them."""
    words = {word.strip().lower() for word in reading.words} - {""}
    return words or None


def _is_environment(node: ast.AST) -> bool:
    """Whether *node* names a mapping of the environment."""
    if isinstance(node, ast.Name):
        return node.id.lower().endswith(_ENVIRONMENT_NAMES)
    if isinstance(node, ast.Attribute):
        return node.attr.lower().endswith(_ENVIRONMENT_NAMES)
    return False


def _module_constants(
    tree: ast.Module,
) -> tuple[dict[str, str], dict[str, frozenset[str]], dict[str, frozenset[str]]]:
    """The texts, the collections of texts and the dicts of texts *tree*'s
    module names at its top level: each dict as the texts it holds as
    values."""
    texts: dict[str, str] = {}
    collections: dict[str, frozenset[str]] = {}
    mappings: dict[str, frozenset[str]] = {}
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
        elif isinstance(value, ast.Dict) and value.values and all(
                isinstance(item, ast.Constant) and isinstance(item.value, str) for item in value.values):
            mappings[target.id] = frozenset(item.value for item in value.values)
        else:
            words = _literal_words(value)
            if words is not None:
                collections[target.id] = words
    return texts, collections, mappings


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
    """*node* and what it holds, but a function or class it is or defines,
    whose names are its own."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _walk_outside_definitions(child)


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, ...]:
    """The parameters of the function *node* a call passes by their place,
    a method's ``self`` or ``cls`` left out."""
    names = [argument.arg for argument in (*node.args.posonlyargs, *node.args.args)]
    if names and names[0] in ("self", "cls"):
        names = names[1:]
    return tuple(names)


@dataclass
class _Scope:
    """A function, or the module, as the search reads it: its name, the
    names it gives a read's value (:meth:`_Search._bindings`), its
    parameters (:func:`_parameters`), and the names that name one of some
    texts in it: a loop's over a collection of texts, or a collection of
    texts it gives a name (:meth:`_Search._naming`)."""

    name: str
    parameters: tuple[str, ...] = ()
    bound: dict[str, tuple[str, ...]] = field(default_factory=dict)
    naming: dict[str, frozenset[str]] = field(default_factory=dict)


class _Search(ast.NodeVisitor):
    """What one module reads of the environment (:func:`scan`)."""

    def __init__(self, path: str, tree: ast.Module):
        self.path = path
        self.texts, self.collections, self.mappings = _module_constants(tree)
        self.readings: dict[tuple, Reading] = {}
        self.value_reads: set[object] = set()
        #: Each call that passes a name of a variable, or a parameter of the
        #: function it is in: the name it calls, the place, and the names or
        #: the parameter.
        self.calls: list[tuple[str, int, object]] = []
        self._tree = tree
        self._parents: dict[ast.AST, ast.AST] | None = None
        self._scopes: list[_Scope] = []
        self._enter(_Scope("<module>"), tree.body)
        self._in_assert = 0

    def _enter(self, scope: _Scope, body: list[ast.stmt]) -> None:
        self._scopes.append(scope)
        scope.naming.update(self._naming(body))
        scope.bound.update(self._bindings(body))

    # -- what a node reads -------------------------------------------------

    def _names_of(self, node: ast.AST) -> tuple[str, ...]:
        """The variables *node* names: a text, one the module names, the
        texts a name names in its function (a loop's over them), or the
        texts a dict or a collection the module names holds, as the module
        indexes it; else ``?`` and its code."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return (node.value,)
        if isinstance(node, ast.Name):
            if node.id in self.texts:
                return (self.texts[node.id],)
            named = self._named(node.id)
            if named:
                return tuple(sorted(named))
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            held = self.mappings.get(node.value.id) or self.collections.get(node.value.id)
            if held:
                return tuple(sorted(held))
        return ("?" + ast.unparse(node),)

    def _named(self, name: str) -> frozenset[str] | None:
        """The texts the name *name* names one of where it is read
        (:attr:`_Scope.naming`)."""
        for scope in reversed(self._scopes):
            if name in scope.naming:
                return scope.naming[name]
        return None

    def _texts_of(self, node: ast.AST, naming: dict[str, frozenset[str]]) -> frozenset[str] | None:
        """The texts *node* is one of, or holds: a text, one the module
        names, a collection of them written out or passed to ``frozenset``
        and the like, a name of *naming*, a collection the module names, or
        the values of a dict it names (``.values()``); None for anything
        else."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return frozenset({node.value})
        if isinstance(node, ast.Name):
            if node.id in self.texts:
                return frozenset({self.texts[node.id]})
            return naming.get(node.id) or self._named(node.id) or self.collections.get(node.id)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "values" \
                and isinstance(node.func.value, ast.Name) and not node.args:
            return self.mappings.get(node.func.value.id)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _COLLECTION_CALLS \
                and len(node.args) == 1 and not node.keywords:
            return self._texts_of(node.args[0], naming)
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts:
            held = [self._texts_of(item, naming) for item in node.elts]
            if all(held):
                return frozenset().union(*held)
        return None

    def _naming(self, body: list[ast.stmt]) -> dict[str, frozenset[str]]:
        """The names *body* gives one of some texts, outside the functions
        and classes it defines: a loop's name over a collection of texts (the
        first of each tuple, for a loop over tuples), and a name given such a
        collection; each given only such texts, all of them."""
        naming: dict[str, frozenset[str]] = {}
        given_else: set[str] = set()
        for statement in body:
            for node in _walk_outside_definitions(statement):
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    texts = self._texts_of(node.value, naming) if node.value is not None else None
                    given = [(target, texts) for target in targets]
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                    target, held = node.target, node.iter
                    if isinstance(target, ast.Tuple) and target.elts and isinstance(held, (ast.Tuple, ast.List)) \
                            and all(isinstance(item, ast.Tuple) and item.elts for item in held.elts):
                        given = [(target.elts[0], self._texts_of(
                            ast.Tuple(elts=[item.elts[0] for item in held.elts]), naming))]
                        given += [(rest, None) for rest in target.elts[1:]]
                    else:
                        given = [(target, self._texts_of(held, naming))]
                else:
                    continue
                for target, texts in given:
                    for name in (item.id for item in ast.walk(target)
                                 if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)):
                        if texts and isinstance(target, ast.Name):
                            naming[name] = naming.get(name, frozenset()) | texts
                        else:
                            given_else.add(name)
        return {name: texts for name, texts in naming.items() if name not in given_else}

    def _read(self, node: ast.AST) -> tuple[str, ...] | None:
        """The variables *node* reads from the environment, else None."""
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get" and _is_environment(func.value) and node.args:
                return self._names_of(node.args[0])
            getenv = (isinstance(func, ast.Attribute) and func.attr == "getenv") or (
                isinstance(func, ast.Name) and func.id == "getenv")
            if getenv and node.args:
                return self._names_of(node.args[0])
        if isinstance(node, ast.Subscript) and _is_environment(node.value):
            return self._names_of(node.slice)
        return None

    def _variable(self, node: ast.AST, *, truth: bool = False) -> tuple[str, ...] | None:
        """The variables whose value *node* is, read here or bound to a name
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
            return self._bound(node.id)
        return self._read(node)

    def _bound(self, name: str) -> tuple[str, ...] | None:
        """The variables the name *name* was given, in the function or module
        it is read in."""
        for scope in reversed(self._scopes):
            if name in scope.bound:
                return scope.bound[name]
        return None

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

    def _bindings(self, body: list[ast.stmt]) -> dict[str, tuple[str, ...]]:
        bound: dict[str, tuple[str, ...]] = {}
        for assignment in _bound_in(body):
            targets = assignment.targets if isinstance(assignment, ast.Assign) else [assignment.target]
            if len(targets) != 1 or not isinstance(targets[0], ast.Name) or assignment.value is None:
                continue
            variables = self._variable(assignment.value)
            if variables is not None:
                bound[targets[0].id] = variables
        return bound

    def _keep(self, node: ast.AST, variables: tuple[str, ...], words: frozenset[str]) -> None:
        for variable in variables:
            key = (node.lineno, node.col_offset, bool(words), variable)
            self.readings.setdefault(key, Reading(
                self.path, node.lineno, self._scopes[-1].name, variable, tuple(sorted(words))))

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
            variables = self._variable(node, truth=True)
            if variables is not None:
                self._keep(node, variables, frozenset())

    # -- where a read's value goes -----------------------------------------

    def _value_read(self, node: ast.AST, variables: tuple[str, ...]) -> None:
        """Keep *variables*, which *node* reads, as variables whose value the
        code reads, where it goes elsewhere than into a test of its truth or
        presence, a comparison, or a name it is given (whose reads are
        followed where they are)."""
        if self._goes_to_a_test(node):
            return
        for variable in variables:
            self.value_reads.add(
                (self.path, self._scopes[-1].name, variable) if variable.startswith("?") else variable)

    def _goes_to_a_test(self, node: ast.AST) -> bool:
        if self._parents is None:  # made once a module reads the environment
            self._parents = {
                child: parent for parent in ast.walk(self._tree) for child in ast.iter_child_nodes(parent)}
        while True:
            parent = self._parents.get(node)
            if isinstance(parent, ast.Attribute) and parent.attr in _TEXT_METHODS:
                call = self._parents.get(parent)
                if not (isinstance(call, ast.Call) and call.func is parent):
                    return False
                node = call
            elif isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) \
                    and parent.func.id in ("str", "int") and node in parent.args:
                node = parent
            elif isinstance(parent, (ast.BoolOp, ast.NamedExpr)) or (
                    isinstance(parent, ast.IfExp) and node is not parent.test):
                node = parent
            elif isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) and parent.func.id == "bool":
                return True
            elif isinstance(parent, (ast.If, ast.While, ast.IfExp, ast.Assert)):
                return node is parent.test
            elif isinstance(parent, ast.comprehension):
                return node in parent.ifs
            elif isinstance(parent, ast.UnaryOp):
                return isinstance(parent.op, ast.Not)
            elif isinstance(parent, ast.Compare):
                return all(self._words(other) is not None or (
                    isinstance(other, ast.Constant) and other.value is None)
                    for other in (parent.left, *parent.comparators) if other is not node)
            elif isinstance(parent, (ast.Assign, ast.AnnAssign)):
                # A name given the read itself, whose reads are followed; a
                # name given a value made of it, ``int(raw)`` for one, is not.
                targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
                return node is parent.value and len(targets) == 1 and isinstance(targets[0], ast.Name) \
                    and self._variable(node) is not None
            else:
                return False

    # -- the visit ---------------------------------------------------------

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._enter(_Scope(node.name, _parameters(node)), node.body)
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
                self._keep(node, self._names_of(operands[0]), frozenset())
            else:
                self._compared(operands)
        elif not self._in_assert and all(isinstance(op, (ast.Is, ast.IsNot)) for op in node.ops) \
                and len(node.comparators) == 1:
            for operand, other in ((node.left, node.comparators[0]), (node.comparators[0], node.left)):
                if isinstance(other, ast.Constant) and other.value is None:
                    variables = self._variable(operand)
                    if variables is not None:
                        self._keep(operand, variables, frozenset())
        self.generic_visit(node)

    def _compared(self, operands: list[ast.expr]) -> None:
        for at, operand in enumerate(operands):
            variables = self._variable(operand)
            if variables is None:
                continue
            words: set[str] = set()
            for other in operands[:at] + operands[at + 1:]:
                words |= self._words(other) or set()
            if words:
                self._keep(operand, variables, frozenset(words))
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

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            variables = self._bound(node.id)
            if variables is not None:
                self._value_read(node, variables)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        variables = self._read(node)
        if variables is not None and isinstance(node.ctx, ast.Load):
            self._value_read(node, variables)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        if name == "bool" and len(node.args) == 1:
            self._truth(node.args[0])
        variables = self._read(node)
        if variables is not None:
            self._value_read(node, variables)
        if name is not None:
            self._passed(name, node.args)
        self.generic_visit(node)

    def _passed(self, name: str, arguments: list[ast.expr]) -> None:
        """Keep each argument of a call of *name* that names a variable of
        the environment, or that is a parameter of the function the call is
        in, with its place (:func:`scan` finds the calls of the rule)."""
        scope = self._scopes[-1]
        for index, argument in enumerate(arguments):
            if isinstance(argument, ast.Starred):
                return
            if isinstance(argument, ast.Name) and argument.id in scope.parameters:
                self.calls.append((name, index, _Given(scope.name, scope.parameters.index(argument.id))))
                continue
            if isinstance(argument, ast.Name) and argument.id not in self.texts and not self._named(argument.id):
                named = _VARIABLE_NAME.fullmatch(argument.id)
            elif isinstance(argument, ast.Attribute):
                named = _VARIABLE_NAME.fullmatch(argument.attr)
            else:
                named = isinstance(argument, (ast.Name, ast.Constant)) or (
                    isinstance(argument, ast.Subscript) and isinstance(argument.value, ast.Name))
            if not named:
                continue
            names = tuple(
                variable for variable in self._names_of(argument) if _VARIABLE_NAME.fullmatch(_last_name(variable)))
            if names:
                self.calls.append((name, index, names))
