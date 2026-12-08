"""Every read the backend asks the sandbox for names the account it is made
for (``X-Curio-Account``), so that the sandbox makes it as that account's
system account, or names none where a table here says why.

The sandbox's read routes are the routes of ``sandbox/app/api.py`` whose
handler reads the account a request names (``_read_for``), itself or through
the module's own functions: :data:`READ_ROUTES`. The scan reads every module
of ``utk_curio/backend/app`` and finds what a read goes through:

- a call of ``sandbox_request`` or ``_sandbox_call`` whose path is one of
  those routes, as a constant string (:data:`CLIENTS`);
- ``reads.read``, the backend's (``backend/app/reads.py``), and each function
  :data:`BY_URL` lists with an ``account`` parameter;
- a relay: a function that hands its own parameter, or that of a function
  around it, on as the account of a call of any of these, as
  ``_dashboard_envelope_reader`` hands on its ``account``.

Each call of one of them passes ``account=``, or a ``**`` dict that holds an
``"account"`` key: one its function assigns, or the one a function of its
module returns. A literal ``account=None`` names no account; only the
functions :data:`NAMES_NONE` lists pass it, each with why. A function
:data:`REQUEST_SERVED` lists may call ``reads.read`` with no account: only a
request calls it, and its read is made for the account signed in to that
request (``reads._made_for``). A client's call whose path is no constant is
made only in a function :data:`OTHER_PATHS` lists, and a read route is read
by its URL only in a function :data:`BY_URL` lists.

A function is found by its name: through an import of it or of its module,
with ``as`` or not, at the module's top or in a function, or as the module's
own; a method of a class is found by its name alone. The scan does not
follow ``getattr``, ``importlib`` or a function handed on as a value.
"""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2]

#: The sandbox's routes that read for the account a request names.
READ_ROUTES = frozenset({"/get", "/raster", "/read"})

#: The backend's clients of the sandbox, by name.
CLIENTS = frozenset({"sandbox_request", "_sandbox_call"})

#: The backend's read (``backend/app/reads.py``).
READS = "utk_curio.backend.app.reads.read"

#: The functions that read a read route by its URL, with how each names its
#: account.
BY_URL = {
    "utk_curio.backend.app.execution.runner.load_artifact_preview":
        "names its account parameter in the header it sends",
    "utk_curio.backend.app.execution.runner.load_artifact_as_dict":
        "names none: no code of the backend calls it, only the runner's tests",
}

#: The functions that call ``reads.read`` with no account, each served by a
#: request alone, with the request.
REQUEST_SERVED = {
    "utk_curio.backend.app.datasets.application.bundle_export._zip_target":
        "the Data Catalog's Export of a bundle, a layer group or a live output",
    "utk_curio.backend.app.datasets.application.export._geojson_of":
        "the Data Catalog's Export of a GeoParquet file as GeoJSON",
    "utk_curio.backend.app.datasets.application.extent.dataset_extent":
        "the Data Catalog's extent of a dataset",
    "utk_curio.backend.app.datasets.application.preview._geo_page":
        "the Data Catalog's preview of a GeoParquet file, and an agent's, under its request",
}

#: The functions that pass ``account=None``, with why the read is no
#: account's.
NAMES_NONE = {
    "utk_curio.backend.app.discovery.infrastructure.parquet_area.area_in":
        "opens no file: it builds a box in the coordinate system a remote file's footer names",
}

#: The functions whose call of a client names its path by a value, with
#: what the path is.
OTHER_PATHS = {
    "utk_curio.backend.app.api.routes._sandbox_call": "its own caller's path, which the scan checks there",
    "utk_curio.backend.app.execution.node_exec._execute": "/exec or /execJs, a node's run",
    "utk_curio.backend.app.runs.kept._sandbox_sessions": "/artifact-sessions/<what>, a kept run's outputs",
}

#: What a call without an account (or with a ``**`` that holds none) is.
MISSING = object()


def _module_of(path: Path, top: Path) -> str:
    parts = list(path.relative_to(top).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _own_nodes(node):
    """The nodes in *node*, but those of a function or a class in it."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        yield child
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(child))


def _imports(nodes, module: str, is_package: bool) -> dict:
    """What each name the imports among *nodes* bind stands for."""
    bound = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                package = module.split(".") if is_package else module.split(".")[:-1]
                package = package[:len(package) - (node.level - 1)]
                base = ".".join(package + ([node.module] if node.module else []))
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{base}.{alias.name}"
    return bound


class _Function:
    """A function of a module the scan reads: its qualified name, its
    parameters, the imports its body makes and the functions around it."""

    def __init__(self, node, qualified, around, imports):
        self.node = node
        self.qualified = qualified
        self.around = around
        self.imports = imports
        arguments = node.args
        self.params = {a.arg for a in arguments.posonlyargs + arguments.args + arguments.kwonlyargs}

    def scopes(self):
        function = self
        while function is not None:
            yield function
            function = function.around


class _Module:
    def __init__(self, name: str, tree: ast.Module, is_package: bool):
        self.name = name
        self.tree = tree
        self.imports = _imports(_own_nodes(tree), name, is_package)
        self.defs = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.functions = []
        self._collect(tree, name, None, is_package)

    def _collect(self, node, prefix, around, is_package):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function = _Function(child, f"{prefix}.{child.name}", around,
                                     _imports(_own_nodes(child), self.name, is_package))
                self.functions.append(function)
                self._collect(child, function.qualified, function, is_package)
            elif isinstance(child, ast.ClassDef):
                self._collect(child, f"{prefix}.{child.name}", around, is_package)
            else:
                self._collect(child, prefix, around, is_package)

    def resolve(self, func, function: _Function | None) -> str | None:
        """The qualified name of what *func*, a call's function, names."""
        scopes = [scope.imports for scope in (function.scopes() if function else ())] + [self.imports]
        if isinstance(func, ast.Name):
            for scope in scopes:
                if func.id in scope:
                    return scope[func.id]
            return f"{self.name}.{func.id}" if func.id in self.defs else None
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            for scope in scopes:
                if func.value.id in scope:
                    return f"{scope[func.value.id]}.{func.attr}"
        return None

    def account_of(self, call: ast.Call, function: _Function | None):
        """What *call* passes as its account: the expression, or
        :data:`MISSING`."""
        for keyword in call.keywords:
            if keyword.arg == "account":
                return keyword.value
        for keyword in call.keywords:
            if keyword.arg is not None:
                continue
            for held in self._dicts_of(keyword.value, function):
                for key, value in zip(held.keys, held.values):
                    if isinstance(key, ast.Constant) and key.value == "account":
                        return value
        return MISSING

    def _dicts_of(self, value, function):
        """The dict literals a ``**`` of *value* may be: those its function
        assigns to the name, or those a function of the module returns."""
        if isinstance(value, ast.Name) and function is not None:
            for node in _own_nodes(function.node):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict) and any(
                    isinstance(target, ast.Name) and target.id == value.id for target in node.targets
                ):
                    yield node.value
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in self.defs:
            for node in _own_nodes(self.defs[value.func.id]):
                if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
                    yield node.value

    def calls(self):
        """``(function, call)`` of each call in the module, *function* the
        one it is made in, None at the module's top."""
        for node in _own_nodes(self.tree):
            if isinstance(node, ast.Call):
                yield None, node
        for function in self.functions:
            for node in _own_nodes(function.node):
                if isinstance(node, ast.Call):
                    yield function, node


def _name_of(func) -> str | None:
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None


def _is_client(module, function, call) -> bool:
    """Whether *call* calls a client of the sandbox, by its name or by an
    alias an import gave it."""
    resolved = module.resolve(call.func, function)
    return _name_of(call.func) in CLIENTS or (resolved is not None and resolved.rsplit(".", 1)[-1] in CLIENTS)


def _path_of(call: ast.Call):
    """The path a client's call names: a constant string, else its node."""
    path = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "path"), None)
    return path.value if isinstance(path, ast.Constant) and isinstance(path.value, str) else path


def _reads_by_url(call: ast.Call) -> bool:
    """Whether *call*'s first argument is a URL that ends in a read route."""
    first = call.args[0] if call.args else None
    if isinstance(first, ast.JoinedStr) and first.values and isinstance(first.values[-1], ast.Constant):
        text = str(first.values[-1].value)
    elif isinstance(first, ast.Constant) and isinstance(first.value, str) and "://" in first.value:
        text = first.value
    else:
        return False
    return any(text.endswith(route) or f"{route}?" in text for route in READ_ROUTES)


def scan(modules: list) -> tuple[list, set]:
    """``(findings, relays)`` of *modules*: each call that breaks a rule of
    this module's, in words, and the functions found to hand an account on."""
    targets = {READS} | {name for name in BY_URL if name.endswith("load_artifact_preview")}
    relays: set = set()
    findings: list = []

    def checked(module, function, call):
        """Whether *call* is a read the rules check."""
        if _is_client(module, function, call):
            return _path_of(call) in READ_ROUTES
        return module.resolve(call.func, function) in targets

    while True:
        found = set()
        for module in modules:
            for function, call in module.calls():
                if function is None or not checked(module, function, call):
                    continue
                account = module.account_of(call, function)
                if isinstance(account, ast.Name):
                    owner = next((scope for scope in function.scopes() if account.id in scope.params), None)
                    if owner is not None and owner.qualified not in targets:
                        found.add(owner.qualified)
        if not found:
            break
        targets |= found
        relays |= found

    for module in modules:
        for function, call in module.calls():
            where = function.qualified if function else module.name
            name = _name_of(call.func)
            client = _is_client(module, function, call)
            if client and function is not None and not isinstance(_path_of(call), str) and where not in OTHER_PATHS:
                findings.append(f"{where} calls {name} with a path that is no constant string")
            if _reads_by_url(call) and where not in BY_URL:
                findings.append(f"{where} reads a read route by its URL")
            if module.resolve(call.func, function) == "utk_curio.backend.app.execution.runner.load_artifact_as_dict":
                findings.append(f"{where} calls load_artifact_as_dict, which names no account")
            if not checked(module, function, call):
                continue
            account = module.account_of(call, function)
            is_reads = not client and module.resolve(call.func, function) == READS
            if account is MISSING and not (is_reads and where in REQUEST_SERVED):
                findings.append(f"{where} reads ({name}) and names no account")
            elif isinstance(account, ast.Constant) and account.value is None and where not in NAMES_NONE:
                findings.append(f"{where} reads ({name}) for no account, which NAMES_NONE does not list")
    return findings, relays


def _the_backend() -> list:
    modules = []
    for path in sorted((PACKAGE / "backend" / "app").rglob("*.py")):
        modules.append(_Module(_module_of(path, PACKAGE.parent), ast.parse(path.read_text(encoding="utf-8")),
                               path.name == "__init__.py"))
    return modules


def _of(sources: dict) -> list:
    return [_Module(name, ast.parse(text), False) for name, text in sources.items()]


def _routes_that_read_for_an_account() -> set:
    """The routes of ``sandbox/app/api.py`` whose handler reaches
    ``_read_for`` through the module's own functions."""
    tree = ast.parse((PACKAGE / "sandbox" / "app" / "api.py").read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    calls = {
        name: {node.func.id for node in ast.walk(body) if isinstance(node, ast.Call)
               and isinstance(node.func, ast.Name) and node.func.id in functions}
        for name, body in functions.items()
    }

    def reaches(name, seen):
        if name == "_read_for":
            return True
        seen.add(name)
        return any(reaches(callee, seen) for callee in calls.get(name, ()) if callee not in seen)

    routes = set()
    for name, node in functions.items():
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and _name_of(decorator.func) == "route" and decorator.args \
                    and isinstance(decorator.args[0], ast.Constant) and reaches(name, set()):
                routes.add(decorator.args[0].value)
    return routes


def test_the_read_routes_are_those_that_read_for_the_account_a_request_names():
    assert _routes_that_read_for_an_account() == READ_ROUTES


def test_every_read_the_backend_makes_names_the_account_it_is_made_for():
    findings, _relays = scan(_the_backend())

    assert findings == []


def test_each_listed_function_is_still_there():
    """A function a table lists that no module defines fails the scan."""
    defined = {function.qualified for module in _the_backend() for function in module.functions}

    gone = [name for table in (BY_URL, REQUEST_SERVED, NAMES_NONE, OTHER_PATHS) for name in table if name not in defined]

    assert gone == []


def test_the_scan_finds_the_relays_a_read_goes_through():
    """Positive control: the functions that hand an account on to a read
    are found, and every caller of one is checked."""
    _findings, relays = scan(_the_backend())

    assert {
        "utk_curio.backend.app.reads.converted_layers",
        "utk_curio.backend.app.reads._read_by_the_sandbox",
        "utk_curio.backend.app.execution.node_exec.read_artifact_value",
        "utk_curio.backend.app.execution.runner._picked_values",
        "utk_curio.backend.app.projects.services._dashboard_envelope_reader",
        "utk_curio.backend.app.projects.services._dashboard_raster_reader",
        "utk_curio.backend.app.api.routes.relay_artifact",
        "utk_curio.backend.app.datasets.install.gpkg.convert_gpkg_layers",
        "utk_curio.backend.app.discovery.application.combine_tables.combine",
        "utk_curio.backend.app.agents.application.solve.session._artifact_summary_fn",
    } <= relays


CLIENT = "utk_curio.backend.app.execution.sandbox_client"


def test_the_scan_finds_a_read_that_names_no_account_in_each_form():
    findings, _relays = scan(_of({
        "app.direct": f"from {CLIENT} import sandbox_request as ask\n"
                      "def peek(name):\n    return ask('get', '/get', label='x', timeout=1, params={{'fileName': name}})\n",
        "app.attribute": "from utk_curio.backend.app.execution import sandbox_client\n"
                         "def peek(name):\n    return sandbox_client.sandbox_request('get', '/raster', label='x', timeout=1)\n",
        "app.reads": "from utk_curio.backend.app import reads as backend_reads\n"
                     "def extent(path):\n    return backend_reads.read('dataset.extent', [path])\n",
        "app.relay": f"from {CLIENT} import sandbox_request\n"
                     "def reader(*, account):\n"
                     "    def read(name):\n"
                     "        return sandbox_request('get', '/get', label='x', timeout=1, account=account)\n"
                     "    return read\n"
                     "def page():\n    return reader()('a')\n",
        "app.splat": f"from {CLIENT} import sandbox_request\n"
                     "def peek(name):\n    asked = {'params': {}}\n"
                     "    return sandbox_request('get', '/get', label='x', timeout=1, **asked)\n",
        "app.none": f"from {CLIENT} import sandbox_request\n"
                    "def peek(name):\n    return sandbox_request('get', '/get', label='x', timeout=1, account=None)\n",
        "app.url": "import requests\ndef peek(base):\n    return requests.get(f'{base}/get')\n",
    }))

    assert sorted(findings) == sorted([
        "app.direct.peek reads (ask) and names no account",
        "app.attribute.peek reads (sandbox_request) and names no account",
        "app.reads.extent reads (read) and names no account",
        "app.relay.page reads (reader) and names no account",
        "app.splat.peek reads (sandbox_request) and names no account",
        "app.none.peek reads (sandbox_request) for no account, which NAMES_NONE does not list",
        "app.url.peek reads a read route by its URL",
    ])


def test_the_scan_takes_an_account_in_each_form():
    findings, _relays = scan(_of({
        "app.named": f"from {CLIENT} import sandbox_request\n"
                     "def peek(name, key):\n    return sandbox_request('get', '/get', label='x', timeout=1, account=key)\n",
        "app.splat": f"from {CLIENT} import sandbox_request\n"
                     "def whom():\n    return {'account': '41', 'owners': []}\n"
                     "def peek(name):\n    asked = {'account': '41'}\n"
                     "    sandbox_request('get', '/get', label='x', timeout=1, **asked)\n"
                     "    return sandbox_request('get', '/raster', label='x', timeout=1, **whom())\n",
        "app.relay": f"from {CLIENT} import sandbox_request\n"
                     "def reader(*, account):\n"
                     "    return lambda name: sandbox_request('get', '/get', label='x', timeout=1, account=account)\n"
                     "def page(key):\n    return reader(account=key)('a')\n",
        "app.other": f"from {CLIENT} import sandbox_request\n"
                     "def ping():\n    return sandbox_request('get', '/version', label='x', timeout=1)\n",
    }))

    assert findings == []
