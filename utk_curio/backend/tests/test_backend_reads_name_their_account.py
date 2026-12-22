"""Every read the backend asks of the sandbox's read routes names the
account it is made for (``X-Curio-Account``), so that the sandbox makes it
as that account's system account, or names none where a table here says
why. The reads the sandbox makes of its own, for which no read route is
asked, name no account, and the scan does not see them (see below).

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
:data:`REQUEST_SERVED` lists may call ``reads.read`` with no account, and
name the request's account, ``reads.FOR_THE_REQUEST``, as one it hands on:
only a request calls it, and its read is made for the account signed in to
that request (``reads._made_for``). The scan finds no other function that
names that account but the two of ``reads`` that keep it
(:data:`NAMES_THE_REQUEST`, :func:`request_named`). A client's call whose
path is no constant is made only in a function :data:`OTHER_PATHS` lists,
and a read route is read by a URL the call writes out
(:func:`_reads_by_url`) only in a function :data:`BY_URL` lists.

A function is found by its name: through an import of it or of its module,
with ``as`` or not, or through its module's dotted name after
``import a.b``, at the module's top or in a function, or as the module's
own; never through a star import or a module held in a name. A read made
by a call of a method through ``self`` or another object is not checked:
the scan finds a method that hands its account on to a read, but checks no
such call of it, so the scan finds no function but ``reads.read`` that
takes the request's account by default (:func:`request_defaults`), and
none but ``reads``' own two and those :data:`REQUEST_SERVED` lists that
names it (:func:`request_named`). The scan does not follow ``getattr``,
``importlib`` or a function handed on as a value.

The sandbox makes three reads of its own that name no account, each made
as a read no account asked for (the sandbox's ``runner.read_identity``):
the read ``json.wrapper`` of a stored ``outputs`` wrapper of more than
1 MiB, which the backend's ask of ``/artifacts/wraps``
(``datasets/infrastructure/sandbox_artifacts.py``) and the staging of a
node's input make (``sandbox/util/staging.py``), and a JavaScript run's
reads ``js.result``, of a result line of more than 1 MiB in another layout
than its wrapper writes, and ``js.dataset``, of the table its list or dict
saves (``sandbox/app/worker.py``).

Which account each read names is decided by one rule, :data:`RULE`
(``exec_collections.read_account``), which names the hosted guests' own
account for a read of what a hosted guest's run made, as their runs run as it
(:func:`off_the_rule`). The account each read passes comes from a call of the
rule; from a call of a function, or of a method through ``self``, found by
its name alone, whose every return (the first item of a tuple it returns)
does, or hands back a parameter of its own, which is followed to what its
caller passes; from a name assigned only from one of these; from a parameter
of a function that hands it on to a read, whose callers are checked in turn;
or is none.
"""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2]

#: The sandbox's routes that read for the account a request names.
READ_ROUTES = frozenset(
    {"/get", "/raster", "/raster-picture", "/map-tiles/open", "/output-match",
     "/network", "/read"}
)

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

#: The functions a request alone calls, each with the request: each may call
#: ``reads.read`` with no account, and name the request's account
#: (``reads.FOR_THE_REQUEST``) as one it hands on, and its reads are made for
#: the account signed in to that request.
REQUEST_SERVED = {
    "utk_curio.backend.app.datasets.application.bundle_export._zip_target":
        "the Data Catalog's Export of a bundle, a layer group or a live output",
    "utk_curio.backend.app.datasets.application.export._export_of":
        "the Data Catalog's Export of a Parquet file as GeoJSON or CSV",
    "utk_curio.backend.app.datasets.application.extent.dataset_extent":
        "the Data Catalog's extent of a dataset",
    "utk_curio.backend.app.datasets.application.preview.DatasetPreviewService.preview":
        "the Data Catalog's preview of a dataset",
}

#: The functions that pass ``account=None``, with why the read is no
#: account's.
NAMES_NONE = {
    "utk_curio.backend.app.discovery.infrastructure.parquet_area.area_in":
        "opens no file: it builds a box in the coordinate system a remote file's footer names",
    "utk_curio.backend.app.datasets.repositories.local.LocalDatasetRepository.list_items":
        "counts a file of Workspace data or of Curio's sample data (common/data_roots.py), folders no account "
        "owns, and keeps the count in the file's sidecar",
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

#: The one rule that decides the account a read is made for: the hosted
#: guests' own for a hosted guest's, else the account its caller names.
RULE = "utk_curio.backend.app.discovery.application.exec_collections.read_account"

#: The account a read is made for when its caller names none: the request's.
FOR_THE_REQUEST = "utk_curio.backend.app.reads.FOR_THE_REQUEST"

#: The one function whose account is the request's by default: ``reads.read``,
#: each of whose calls :func:`scan` checks.
REQUEST_BY_DEFAULT = READS

#: The functions of ``reads`` that name the request's account, each with why:
#: the scan finds no other function that names it but those
#: :data:`REQUEST_SERVED` lists (:func:`request_named`).
NAMES_THE_REQUEST = {
    REQUEST_BY_DEFAULT: "takes it as its account by default",
    "utk_curio.backend.app.reads._made_for": "tells it from an account its caller names",
}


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
        """The qualified name of what *func*, a call's function, names: a
        name, or the attributes read from a name an import binds, as many
        as there are, a module's dotted name after ``import a.b`` among
        them."""
        scopes = [scope.imports for scope in (function.scopes() if function else ())] + [self.imports]
        if isinstance(func, ast.Name):
            for scope in scopes:
                if func.id in scope:
                    return scope[func.id]
            return f"{self.name}.{func.id}" if func.id in self.defs else None
        attributes = []
        while isinstance(func, ast.Attribute):
            attributes.insert(0, func.attr)
            func = func.value
        if attributes and isinstance(func, ast.Name):
            for scope in scopes:
                if func.id in scope:
                    return ".".join([scope[func.id], *attributes])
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
    """Whether *call*'s first argument is a URL that ends in a read route,
    written out in the call: an f-string whose last part is a constant, or a
    constant string that names its scheme. A URL that a helper builds, such
    as ``sandbox_artifacts._sandbox_url("/get")``, or that a name holds, is
    not seen."""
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


def _returns(function: _Function):
    """What *function* returns, each return's value or the first item of
    the tuple it is."""
    for node in _own_nodes(function.node):
        if isinstance(node, ast.Return) and node.value is not None:
            value = node.value
            yield value.elts[0] if isinstance(value, ast.Tuple) and value.elts else value


def _assignments(function: _Function, name: str):
    """``(scope, value)`` of each assignment of *name* in the innermost of
    *function*'s scopes that binds it, the first item when it is unpacked
    from a tuple; ``(scope, None)`` when that scope takes it as a parameter.
    Nothing when no scope binds it."""
    for scope in function.scopes():
        if name in scope.params:
            yield scope, None
            return
        found = False
        for node in _own_nodes(scope.node):
            targets = node.targets if isinstance(node, ast.Assign) else \
                [node.target] if isinstance(node, ast.AnnAssign) and node.value is not None else []
            for target in targets:
                if isinstance(target, ast.Name) and target.id == name:
                    found = True
                    yield scope, node.value
                elif isinstance(target, ast.Tuple) and target.elts and isinstance(target.elts[0], ast.Name) \
                        and target.elts[0].id == name:
                    found = True
                    value = node.value
                    yield scope, value.elts[0] if isinstance(value, ast.Tuple) and value.elts else value
        if found:
            return


def _passed(function: _Function, call: ast.Call, param: str):
    """What *call*, a call of *function*, passes as its parameter *param*,
    or None when it passes none; a method's call through ``self`` passes
    its first parameter itself."""
    for keyword in call.keywords:
        if keyword.arg == param:
            return keyword.value
    arguments = function.node.args
    positional = [a.arg for a in arguments.posonlyargs + arguments.args]
    if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) \
            and call.func.value.id == "self" and positional[:1] == ["self"]:
        positional = positional[1:]
    if param in positional and positional.index(param) < len(call.args):
        return call.args[positional.index(param)]
    return None


def off_the_rule(modules: list) -> list:
    """Each read of *modules* that :func:`scan` checks whose account
    :data:`RULE` does not decide, in words (see the module's docstring). A
    read that names no account is :func:`scan`'s to judge."""
    _findings, relays = scan(modules)
    targets = {READS} | {name for name in BY_URL if name.endswith("load_artifact_preview")} | relays
    defined = {function.qualified: function for module in modules for function in module.functions}
    by_module = {function.qualified: module for module in modules for function in module.functions}

    def called(module, function, call) -> list:
        """The functions *call* may call: the one its name resolves to, or
        for ``self.<name>(...)`` the methods of that name, its module's when
        it has one."""
        resolved = module.resolve(call.func, function)
        if resolved in defined:
            return [defined[resolved]]
        func = call.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "self":
            same = [f for f in module.functions if f.qualified.rsplit(".", 1)[-1] == func.attr and f.around is None]
            return same or [f for f in defined.values() if f.qualified.rsplit(".", 1)[-1] == func.attr]
        return []

    def decided(module, function, value, seen) -> bool:
        if isinstance(value, ast.Constant) and value.value is None:
            return True
        if isinstance(value, ast.IfExp):
            return decided(module, function, value.body, seen) and decided(module, function, value.orelse, seen)
        if isinstance(value, ast.Name):
            bound = list(_assignments(function, value.id))
            return bool(bound) and all(
                scope.qualified in targets if assigned is None else decided(module, scope, assigned, seen)
                for scope, assigned in bound
            )
        if not isinstance(value, ast.Call):
            return False
        if module.resolve(value.func, function) == RULE:
            return True
        callees = called(module, function, value)
        return bool(callees) and all(returns_decided(callee, value, module, function, seen) for callee in callees)

    def returns_decided(callee, call, module, function, seen) -> bool:
        if callee.qualified in seen:
            return True
        seen = seen | {callee.qualified}
        for value in _returns(callee):
            if isinstance(value, ast.Name) and value.id in callee.params:
                passed = _passed(callee, call, value.id)
                if passed is None or not decided(module, function, passed, seen):
                    return False
            elif not decided(by_module[callee.qualified], callee, value, seen):
                return False
        return True

    findings = []
    for module in modules:
        for function, call in module.calls():
            if function is None:
                continue
            if _is_client(module, function, call):
                if _path_of(call) not in READ_ROUTES:
                    continue
            elif module.resolve(call.func, function) not in targets:
                continue
            account = module.account_of(call, function)
            if account is MISSING:
                continue
            # A ``**`` of a dict another function of the module returns
            # holds an account that function's names decide.
            scope = next((f for f in module.functions if any(n is account for n in _own_nodes(f.node))), function)
            if decided(module, scope, account, frozenset()):
                continue
            findings.append(
                f"{function.qualified} reads ({_name_of(call.func)}) for {ast.unparse(account)}, "
                "which read_account does not decide"
            )
    return findings


def _names_the_request(module, scope, value) -> bool:
    """Whether *value*, read in the function *scope* (None at the module's
    top), is ``reads.FOR_THE_REQUEST``: named through an import of it or of
    its module, or in its own module."""
    own = isinstance(value, ast.Name) and f"{module.name}.{value.id}" == FOR_THE_REQUEST
    return own or module.resolve(value, scope) == FOR_THE_REQUEST


def request_defaults(modules: list) -> list:
    """Each function of *modules* but :data:`REQUEST_BY_DEFAULT` with a
    parameter whose default is the request's account
    (``reads.FOR_THE_REQUEST``), by its qualified name: called on a thread
    that serves no request, a pool's, a job's or a timer's, it would make
    its read for no account."""
    found = []
    for module in modules:
        for function in module.functions:
            arguments = function.node.args
            defaults = [*arguments.defaults, *(value for value in arguments.kw_defaults if value is not None)]
            if function.qualified != REQUEST_BY_DEFAULT and any(
                # A default is read where its function is defined.
                _names_the_request(module, function.around, value) for value in defaults
            ):
                found.append(function.qualified)
    return found


def _with_its_classes(node) -> list:
    """The nodes of *node*'s own (:func:`_own_nodes`), with those of each
    class among them, and of each class in those: all that runs where
    *node* runs, but a function's."""
    found = list(_own_nodes(node))
    classes = [child for child in found if isinstance(child, ast.ClassDef)]
    while classes:
        body = list(_own_nodes(classes.pop()))
        found += body
        classes += [child for child in body if isinstance(child, ast.ClassDef)]
    return found


def request_named(modules: list) -> list:
    """Each function of *modules* that names the request's account
    (``reads.FOR_THE_REQUEST``), as :func:`_names_the_request` finds it, by
    its qualified name, a module's top by the module's name, the body of a
    class counted where the class is, but those :data:`NAMES_THE_REQUEST`
    lists. A function that names it hands it on, to a method through
    ``self`` among others, whose call :func:`scan` does not check: called
    on a thread that serves no request, it would make its read for no
    account, so only one :data:`REQUEST_SERVED` lists may."""
    found = []
    for module in modules:
        scopes = [(None, _with_its_classes(module.tree))]
        scopes += [(function, _with_its_classes(function.node)) for function in module.functions]
        for function, nodes in scopes:
            where = function.qualified if function else module.name
            if where not in NAMES_THE_REQUEST and any(
                isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load)
                and _names_the_request(module, function, node) for node in nodes
            ):
                found.append(where)
    return found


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

    gone = [
        name for table in (BY_URL, REQUEST_SERVED, NAMES_NONE, OTHER_PATHS, NAMES_THE_REQUEST) for name in table
        if name not in defined
    ]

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
        "utk_curio.backend.app.discovery.application.media._draw",
        "utk_curio.backend.app.discovery.application.media._render",
        "utk_curio.backend.app.discovery.application.index_collection.described",
        "utk_curio.backend.app.discovery.application.index_collection._probed",
        "utk_curio.backend.app.discovery.application.index_collection.build_rows",
        "utk_curio.backend.app.datasets.application.preview._json_page",
        "utk_curio.backend.app.datasets.application.preview._geo_page",
        "utk_curio.backend.app.datasets.application.preview._first_rows_page",
        "utk_curio.backend.app.datasets.application.preview.DatasetPreviewService._preview_json",
        "utk_curio.backend.app.datasets.application.preview.DatasetPreviewService._preview_parquet",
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
        "app.dotted": "import utk_curio.backend.app.reads\n"
                      "def extent(path):\n    return utk_curio.backend.app.reads.read('dataset.extent', [path])\n",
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
        "app.dotted.extent reads (read) and names no account",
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


def test_every_read_names_its_account_by_the_rule_for_hosted_guests():
    """A hosted guest's reads are made for the hosted guests' own account,
    whose runs made what they read, and every other account's for its own:
    no read of the backend names an account the rule does not decide."""
    assert off_the_rule(_the_backend()) == []


def test_only_reads_read_takes_the_requests_account_by_default():
    """A function that hands an account on to a read takes it from its
    caller, with no default: a Discovery job, a pool of an add or of a
    Solve and a timer serve no request, where the request's account is
    none. Only ``reads.read`` keeps the request's by default, and the scan
    checks each of its calls (:data:`REQUEST_SERVED`)."""
    assert request_defaults(_the_backend()) == []


def test_the_default_check_finds_the_requests_account_in_each_form():
    """Positive control: a default of the request's account, through the
    module or the name, of a function or a method, is found; a parameter
    with no default, and ``reads.read``'s own, are not."""
    found = request_defaults(_of({
        "app.module": "from utk_curio.backend.app import reads\n"
                      "def convert(blob, *, account=reads.FOR_THE_REQUEST):\n"
                      "    return reads.read('import.gpkg', [blob], account=account)\n",
        "app.name": "from utk_curio.backend.app.reads import FOR_THE_REQUEST, read\n"
                    "class Reader:\n"
                    "    def page(self, path, account=FOR_THE_REQUEST):\n"
                    "        return read('json.preview', [path], account=account)\n",
        "app.named": "from utk_curio.backend.app import reads\n"
                     "def convert(blob, *, account):\n"
                     "    return reads.read('import.gpkg', [blob], account=account)\n",
        "utk_curio.backend.app.reads": "FOR_THE_REQUEST = object()\n"
                                       "def read(kind, files, *, account=FOR_THE_REQUEST):\n    return kind\n"
                                       "def converted_layers(kind, blob, *, account=FOR_THE_REQUEST):\n"
                                       "    return read(kind, [blob], account=account)\n",
    }))

    assert sorted(found) == [
        "app.module.convert", "app.name.Reader.page", "utk_curio.backend.app.reads.converted_layers",
    ]


#: The Data Catalog's preview, which hands the request's account on to its
#: own ``_dispatch``, a method it calls through ``self``.
PREVIEW = "utk_curio.backend.app.datasets.application.preview.DatasetPreviewService.preview"


def test_only_a_function_a_request_alone_calls_names_the_requests_account():
    """A function that names the request's account hands it on, to a method
    through ``self`` among others, whose call the scan does not check: only
    one a request alone calls names it (:data:`REQUEST_SERVED`), the Data
    Catalog's preview among them, which the check finds."""
    named = request_named(_the_backend())

    assert [name for name in named if name not in REQUEST_SERVED] == []
    assert PREVIEW in named, named


def test_the_request_check_finds_the_requests_account_named_in_each_form():
    """Positive control: the request's account named in a function, handed
    to a method through ``self`` by a function that imports its module, as
    the Data Catalog's preview does, imported by its name with ``as`` and
    handed on in a ``**`` dict, handed on by place, assigned to a name, or
    read through its module's dotted name after ``import a.b``, or named at
    a module's top, in a class's body there, or in the body of a class a
    function holds, counted as the function's, is found;
    ``reads``' own, which :data:`NAMES_THE_REQUEST` lists, and an account
    handed on by its parameter's name, are not."""
    found = request_named(_of({
        "app.method": "class Pages:\n"
                      "    def _page(self, path, *, account):\n"
                      "        from utk_curio.backend.app import reads\n"
                      "        return reads.read('json.preview', [path], account=account)\n"
                      "    def page(self, path):\n"
                      "        from utk_curio.backend.app import reads\n"
                      "        return self._page(path, account=reads.FOR_THE_REQUEST)\n",
        "app.name": "from utk_curio.backend.app.reads import FOR_THE_REQUEST as WHOM\n"
                    "def page(reader, path):\n    return reader.page(path, **{'account': WHOM})\n",
        "app.place": "from utk_curio.backend.app import reads\n"
                     "def page(reader, path):\n    return reader.page(path, reads.FOR_THE_REQUEST)\n",
        "app.assigned": "from utk_curio.backend.app import reads\n"
                        "def page(reader, path):\n    whom = reads.FOR_THE_REQUEST\n"
                        "    return reader.page(path, account=whom)\n",
        "app.dotted": "import utk_curio.backend.app.reads\n"
                      "def page(reader, path):\n"
                      "    return reader.page(path, account=utk_curio.backend.app.reads.FOR_THE_REQUEST)\n",
        "app.top": "from utk_curio.backend.app import reads\nWHOM = reads.FOR_THE_REQUEST\n",
        "app.body": "from utk_curio.backend.app import reads\nclass Pages:\n    whom = reads.FOR_THE_REQUEST\n",
        "app.nested": "def pages():\n"
                      "    from utk_curio.backend.app import reads\n"
                      "    class Pages:\n"
                      "        whom = reads.FOR_THE_REQUEST\n"
                      "    return Pages\n",
        "app.handed": "def page(reader, path, *, account):\n    return reader.page(path, account=account)\n",
        "utk_curio.backend.app.reads": "FOR_THE_REQUEST = object()\n"
                                       "def read(kind, files, *, account=FOR_THE_REQUEST):\n"
                                       "    return _made_for(kind, account)\n"
                                       "def _made_for(kind, account):\n"
                                       "    return None if account is FOR_THE_REQUEST else account\n",
    }))

    assert sorted(found) == [
        "app.assigned.page", "app.body", "app.dotted.page", "app.method.Pages.page", "app.name.page",
        "app.nested.pages", "app.place.page", "app.top",
    ]


#: Where the rule and the key of an account's storage are imported from.
RULES = "utk_curio.backend.app.discovery.application.exec_collections"
KEYS = "utk_curio.backend.app.execution.node_exec"


def test_the_rule_check_finds_an_account_the_rule_does_not_decide_in_each_form():
    """Positive control: each way a read can be handed an account that does
    not come from the rule is found."""
    findings = off_the_rule(_of({
        "app.direct": f"from {CLIENT} import sandbox_request\nfrom {KEYS} import exec_user_key\n"
                      "def peek(user):\n"
                      "    return sandbox_request('get', '/get', label='x', timeout=1, account=exec_user_key(user))\n",
        "app.assigned": f"from {CLIENT} import sandbox_request\nfrom {KEYS} import exec_user_key\n"
                        "def peek(user):\n    key = exec_user_key(user)\n"
                        "    return sandbox_request('get', '/raster', label='x', timeout=1, account=key)\n",
        "app.unpacked": f"from {CLIENT} import sandbox_request\nfrom {KEYS} import exec_user_key\n"
                        "def whom(user):\n    return exec_user_key(user), []\n"
                        "def peek(user):\n    key, owners = whom(user)\n"
                        "    return sandbox_request('get', '/get', label='x', timeout=1, account=key)\n",
        "app.method": "from utk_curio.backend.app import reads\n"
                      "class Importer:\n"
                      "    def _whose(self):\n        return self.user.key\n"
                      "    def take(self, path):\n"
                      "        return reads.read('import.gpkg', [path], account=self._whose())\n",
        "app.relay": f"from {CLIENT} import sandbox_request\nfrom {KEYS} import exec_user_key\n"
                     "def reader(*, account):\n"
                     "    return lambda name: sandbox_request('get', '/get', label='x', timeout=1, account=account)\n"
                     "def page(user):\n    return reader(account=exec_user_key(user))('a')\n",
        "app.handed": f"from {CLIENT} import sandbox_request\nfrom {KEYS} import exec_user_key\n"
                      "def made_for(account):\n    return account\n"
                      "def peek(user):\n"
                      "    return sandbox_request('get', '/get', label='x', timeout=1, account=made_for(exec_user_key(user)))\n",
        "app.splat": f"from {CLIENT} import sandbox_request\n"
                     "def whom(user):\n"
                     f"    from {KEYS} import exec_user_key\n"
                     "    return {'account': exec_user_key(user), 'owners': []}\n"
                     "def peek(user):\n    return sandbox_request('get', '/get', label='x', timeout=1, **whom(user))\n",
    }))

    assert sorted(findings) == sorted([
        "app.splat.peek reads (sandbox_request) for exec_user_key(user), which read_account does not decide",
        "app.direct.peek reads (sandbox_request) for exec_user_key(user), which read_account does not decide",
        "app.assigned.peek reads (sandbox_request) for key, which read_account does not decide",
        "app.unpacked.peek reads (sandbox_request) for key, which read_account does not decide",
        "app.method.Importer.take reads (read) for self._whose(), which read_account does not decide",
        "app.relay.page reads (reader) for exec_user_key(user), which read_account does not decide",
        "app.handed.peek reads (sandbox_request) for made_for(exec_user_key(user)), which read_account does not decide",
    ])


def test_the_rule_check_takes_an_account_the_rule_decides_in_each_form():
    """Negative control: an account from the rule, in each of those ways,
    a relay's own parameter, and none, pass."""
    findings = off_the_rule(_of({
        "app.direct": f"from {CLIENT} import sandbox_request\nfrom {RULES} import read_account\n"
                      "def peek(key):\n"
                      "    return sandbox_request('get', '/get', label='x', timeout=1, account=read_account(key))\n",
        "app.assigned": f"from {CLIENT} import sandbox_request\nfrom {RULES} import read_account\n"
                        "def peek(user):\n    key = read_account(user.key)\n"
                        "    return sandbox_request('get', '/raster', label='x', timeout=1, account=key)\n",
        "app.unpacked": f"from {CLIENT} import sandbox_request\nfrom {RULES} import read_account\n"
                        "def whom(user):\n    if user is None:\n        return None, []\n"
                        "    return read_account(user.key), []\n"
                        "def peek(user):\n    key, owners = whom(user)\n"
                        "    return sandbox_request('get', '/get', label='x', timeout=1, account=key)\n",
        "app.method": "from utk_curio.backend.app import reads\n"
                      f"from {RULES} import read_account\n"
                      "class Importer:\n"
                      "    def _whose(self):\n        return read_account(self.user.key)\n"
                      "    def take(self, path):\n"
                      "        return reads.read('import.gpkg', [path], account=self._whose())\n",
        "app.relay": f"from {CLIENT} import sandbox_request\nfrom {RULES} import read_account\n"
                     "def reader(*, account):\n"
                     "    return lambda name: sandbox_request('get', '/get', label='x', timeout=1, account=account)\n"
                     "def page(user):\n    return reader(account=read_account(user.key))('a')\n",
        "app.handed": f"from {CLIENT} import sandbox_request\nfrom {RULES} import read_account\n"
                      "def made_for(account):\n    return account\n"
                      "def peek(user):\n"
                      "    return sandbox_request('get', '/get', label='x', timeout=1, account=made_for(read_account(user.key)))\n",
        "app.splat": f"from {CLIENT} import sandbox_request\n"
                     "def whom(user):\n"
                     f"    from {RULES} import read_account\n"
                     "    return {'account': read_account(user.key), 'owners': []}\n"
                     "def peek(user):\n    return sandbox_request('get', '/get', label='x', timeout=1, **whom(user))\n",
        "app.none": f"from {CLIENT} import sandbox_request\n"
                    "def peek(name):\n    return sandbox_request('get', '/get', label='x', timeout=1, account=None)\n",
    }))

    assert findings == []
