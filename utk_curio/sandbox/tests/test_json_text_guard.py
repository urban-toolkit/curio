"""Every JSON text the backend, the sandbox and ``utk_curio/common/`` parse or
write goes through ``utk_curio/common/json_text.py``, but the uses
:data:`LISTED` names, each with its reason.

The scan reads each module of ``utk_curio/backend``, ``utk_curio/sandbox``
and ``utk_curio/common``, their tests left out. It finds each use of
``json``'s ``load``, ``loads``, ``dump`` and ``dumps``, called or handed on,
through ``import json``, ``import json as other`` and ``from json import
loads``, ``as`` a name of its own or not; each use of its ``JSONDecoder``
and ``JSONEncoder``; and each call of a ``json()`` method with no positional
argument, an HTTP reply's own parse (:data:`FORMS`). A JSON text in a
string, which another process runs, is no use here, nor is a ``json()``
method given a path (:data:`NOT_FOUND`).

The scan fails on a use no entry lists, and on an entry that finds no use:
each is listed by its module, its function and its form, with how many such
uses the function holds. ``json_text.py`` itself holds one use of each form
it is the one place for.
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import NamedTuple

import pytest

#: The ``utk_curio`` package: each module is named by its path in it.
PACKAGE = Path(__file__).resolve().parents[2]

#: The folders the scan reads.
FOLDERS = ("backend", "sandbox", "common")

#: The one module that calls ``json`` for the rest.
CHOKE = "common/json_text.py"

#: ``json``'s names the scan finds a use of.
JSON_NAMES = ("load", "loads", "dump", "dumps", "JSONDecoder", "JSONEncoder")

#: The form of a call of a ``json()`` method with no positional argument.
REPLY = "reply.json()"

#: Why a module of the packages' domain keeps its own ``json``.
_DOMAIN = "the packages' domain imports nothing outside it (test_packages/test_layering.py)"


class Listed(NamedTuple):
    """The uses of one form one function holds, and why they do not go
    through ``json_text``."""

    count: int
    reason: str


#: Each use that does not go through ``json_text``, by ``(module, function,
#: form)``, a form being ``json.<name>`` or :data:`REPLY`.
LISTED = {
    ("backend/app/discovery/infrastructure/bucket_mounts.py", "_answer", "json.loads"): Listed(
        1, "the rc answer of Curio's own bucket mount service, whose socket only it and the backend share; "
           "the module imports nothing from Curio (the bucket-mounts job loads it by its path)",
    ),
    ("backend/app/discovery/infrastructure/bucket_mounts.py", "_rc", "json.dumps"): Listed(
        1, "the parameters of a request to Curio's own bucket mount service, a few levels deep; the module "
           "imports nothing from Curio (the bucket-mounts job loads it by its path)",
    ),
    ("backend/app/packages/domain/backend_contract.py", "parse_reply", "json.loads"): Listed(
        1, "rides into a package backend's worker, which imports no Curio module; it answers a reply nested "
           "past the parser in json_text's words itself",
    ),
    ("backend/app/packages/domain/backend_contract.py", "build_request", "json.dumps"): Listed(
        1, "rides into a package backend's worker, which imports no Curio module; it answers a payload nested "
           "past the encoder in json_text's words itself",
    ),
    ("backend/app/packages/domain/backend_contract.py", "_payload_size", "json.dumps"): Listed(
        1, "rides into a package backend's worker, which imports no Curio module; build_request measures "
           "the payload's depth before it",
    ),
    ("backend/app/packages/infrastructure/backend_harness.py", "main", "json.load"): Listed(
        1, "runs in a package backend's worker, which imports no Curio module; it reads the request "
           "build_request wrote, nested 34 levels at most",
    ),
    ("backend/app/packages/infrastructure/backend_harness.py", "_write_reply", "json.dumps"): Listed(
        1, "runs in a package backend's worker, which imports no Curio module; main answers a result nested "
           "past the encoder as a handler error in words",
    ),
    ("backend/app/packages/domain/default_cells.py", "_dataset_lines", "json.dumps"): Listed(
        1, f"a name, a text; {_DOMAIN}",
    ),
    ("backend/app/packages/domain/function_nodes.py", "_jsonable", "json.dumps"): Listed(
        1, f"a literal default of a package's function, which Python's parser nests 200 levels at most; {_DOMAIN}",
    ),
    ("backend/app/packages/domain/model_block.py", "_model_line", "json.dumps"): Listed(
        1, f"a model's id, a text; {_DOMAIN}",
    ),
    ("sandbox/util/js_values.py", "stringify", "json.dumps"): Listed(
        1, "a text, which nests nothing; make_compare_fixtures.py loads the module by its path into a tree "
           "that holds no json_text",
    ),
    ("backend/app/agents/infrastructure/testing_provider.py", "_scripted_call", "json.JSONDecoder"): Listed(
        1, "the scripted model of a test rig, whose replies a test writes",
    ),
}


def _modules() -> dict[str, str]:
    """Each module the scan reads, by its path in the package, with its text."""
    found = {}
    for folder in FOLDERS:
        for path in sorted((PACKAGE / folder).rglob("*.py")):
            relative = path.relative_to(PACKAGE)
            if {"tests", "node_modules"} & set(relative.parts):
                continue
            found[relative.as_posix()] = path.read_text(encoding="utf-8")
    return found


def _bindings(tree) -> tuple[set[str], dict[str, str]]:
    """The names *tree* binds to the ``json`` module, and the names it binds
    to one of :data:`JSON_NAMES`, with the name each is."""
    modules: set[str] = set()
    names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.asname or alias.name for alias in node.names if alias.name == "json")
        elif isinstance(node, ast.ImportFrom) and node.module == "json" and not node.level:
            names.update((alias.asname or alias.name, alias.name) for alias in node.names if alias.name in JSON_NAMES)
    return modules, names


class _Scan(ast.NodeVisitor):
    """The uses a module holds, as ``(function, form)``."""

    def __init__(self, modules: set[str], names: dict[str, str]):
        self.modules, self.names = modules, names
        self.scope: list[str] = []
        self.found: list[tuple[str, str]] = []

    def _within(self, node) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _within

    def _use(self, form: str) -> None:
        self.found.append((".".join(self.scope) or "<module>", form))

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.value, ast.Name) and node.value.id in self.modules and node.attr in JSON_NAMES:
            self._use(f"json.{node.attr}")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in self.names and isinstance(node.ctx, ast.Load):
            self._use(f"json.{self.names[node.id]}")

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Attribute) and node.func.attr == "json" and not node.args:
            self._use(REPLY)
        self.generic_visit(node)


def _uses(sources: dict[str, str]) -> dict[tuple[str, str, str], int]:
    """How many uses of each form each function of *sources* holds."""
    counted: dict[tuple[str, str, str], int] = {}
    for path, text in sources.items():
        tree = ast.parse(text)
        scan = _Scan(*_bindings(tree))
        scan.visit(tree)
        for function, form in scan.found:
            counted[path, function, form] = counted.get((path, function, form), 0) + 1
    return counted


#: Each form the scan finds, in a function ``f``.
FORMS = {
    "load": "import json\n\ndef f(handle):\n    return json.load(handle)\n",
    "loads": "import json\n\ndef f(text):\n    return json.loads(text)\n",
    "dump": "import json\n\ndef f(value, handle):\n    json.dump(value, handle)\n",
    "dumps": "import json\n\ndef f(value):\n    return json.dumps(value)\n",
    "dumps-indented": "import json\n\ndef f(value):\n    return json.dumps(value, indent=2)\n",
    "handed-on": "import json\n\ndef f(values):\n    return sorted(values, key=json.dumps)\n",
    "module-as": "import json as j\n\ndef f(text):\n    return j.loads(text)\n",
    "from-import": "from json import loads\n\ndef f(text):\n    return loads(text)\n",
    "from-import-as": "from json import dump as write\n\ndef f(value, handle):\n    write(value, handle)\n",
    "imported-in-the-function": "def f(text):\n    import json\n    return json.loads(text)\n",
    "decoder": "import json\n\ndef f(text):\n    return json.JSONDecoder().raw_decode(text)\n",
    "encoder": "import json\n\ndef f(value):\n    return json.JSONEncoder(sort_keys=True).encode(value)\n",
    "a-replys-json": "def f(response):\n    return response.json()\n",
    "a-replys-json-with-keywords": "def f(response, number):\n    return response.json(parse_float=number)\n",
}

#: Each form the scan does not find, in a function ``f``.
NOT_FOUND = {
    "through-json-text": (
        "from utk_curio.common import json_text\n\ndef f(text):\n    return json_text.loads(text)\n"
    ),
    "a-reply-through-json-text": (
        "from utk_curio.common import json_text\n\ndef f(response):\n    return json_text.reply(response)\n"
    ),
    "in-a-string": "CODE = 'import json\\nprint(json.loads(input()))'\n\ndef f():\n    return CODE\n",
    "a-name-json-does-not-bind": "def f(json):\n    return json.loads('[]')\n",
    "a-json-method-given-a-path": "def f(client):\n    return client.json('/api/projects')\n",
    "jsons-error": "import json\n\ndef f(text, parse):\n    try:\n        return parse(text)\n"
                   "    except json.JSONDecodeError:\n        return None\n",
}


@pytest.mark.parametrize("form", list(FORMS))
def test_the_scan_finds_each_form(form):
    found = _uses({"backend/app/form.py": FORMS[form]})

    assert list(found.values()) == [1]
    assert [(path, function) for path, function, _form in found] == [("backend/app/form.py", "f")]


@pytest.mark.parametrize("form", list(NOT_FOUND))
def test_the_scan_leaves_out_what_does_not_use_json(form):
    assert _uses({"backend/app/form.py": NOT_FOUND[form]}) == {}


def test_the_scan_reads_the_backend_the_sandbox_and_common_and_no_tests():
    modules = _modules()

    assert {path.split("/", 1)[0] for path in modules} == set(FOLDERS)
    assert CHOKE in modules and "sandbox/app/worker.py" in modules
    assert not [path for path in modules if "/tests/" in f"/{path}"]


def test_every_json_use_goes_through_json_text_or_is_listed():
    sources = _modules()
    choke = sources.pop(CHOKE)
    found = _uses(sources)
    listed = {key: entry.count for key, entry in LISTED.items()}

    assert sorted(f"{path}::{function} {form} x{count}" for (path, function, form), count in found.items()
                  if listed.get((path, function, form)) != count) == []
    assert sorted(f"{path}::{function} {form}" for path, function, form in listed if (path, function, form)
                  not in found) == []
    # The one place: a use of each form it holds for the rest, and no other.
    assert sorted(form for _path, _function, form in _uses({CHOKE: choke})) == [
        "json.dumps", "json.loads", REPLY,
    ]
