"""Every write beside a dataset file of an account's store is made under the
install lock of the file's folder, or is listed with why it needs none.

A write beside a dataset file, its counts sidecar (``file_meta.meta_path``),
its decode sidecar (``installer._decode_sidecar_path``) or its record of the
runs' folders its rows name (``media_records.record_path``), that lands as a
delete of the dataset or a start's drop removes the folder, which hold the
folder's install lock while they do, makes the folder again, and the folder
then waits for the next start. So each is made under that lock
(``installer.output_install_lock``, ``output_install_lock_if_free``,
``install_locks``, or ``install_lock_held`` where a caller holds it), and
only where the folder still holds the file, as the counts a listing keeps
are (``file_meta.keep_counts``; ``test_delete_takes_the_install_lock.py``).

The scan reads every module of the backend (:data:`APP`) and finds each
write beside a dataset file in it: a reference to a function of
:data:`WRITERS`, which write one for the functions that call them, and a
write, a removal or an open for writing of a path that one of
:data:`SIDECAR_PATHS` makes or that names one of :data:`SUFFIXES`. Each must
sit in one of :data:`WRITERS`; or inside a ``with`` of the folder's install
lock (:data:`LOCKS`) in the function that holds it, and for the lock taken
only where it is free (:data:`LOCK_IF_FREE`) inside the ``if`` of what it
yields; or in a function :data:`ELSEWHERE` lists, with why it needs no lock
there. A write anywhere else fails the scan, and so does a listed function
that holds none: a new write beside a dataset file takes the folder's
install lock, or comes into :data:`ELSEWHERE` with its reason.

The scan reads the code and runs none of it
(:func:`test_the_scan_finds_each_form`). It follows no call into another
function but those of :data:`WRITERS`, by their names, each defined once in
:data:`APP`; a function defined inside another is a function of its own,
whose body runs when it is called, under no lock its maker held, but a
lambda is read as part of the function it is in. It reads a path as a
sidecar's where the function makes it with one of :data:`SIDECAR_PATHS` or
by adding, formatting or naming one of :data:`SUFFIXES` (or the names that
hold them), or names a value bound so in it.
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import NamedTuple

#: The backend's code, which the scan reads.
APP = Path(__file__).resolve().parents[2] / "app"

#: The functions that write beside a dataset file for the functions that
#: refer to them, by their names, with the module each is defined in and
#: what it writes.
WRITERS = {
    "write_file_meta": ("datasets/infrastructure/file_meta.py", "a file's counts, in its counts sidecar"),
    "mark_count_owed": ("datasets/infrastructure/file_meta.py", "that a file's count is owed, in its counts sidecar"),
    "count_once": ("datasets/infrastructure/file_meta.py", "the counts sidecar of a file of Workspace data"),
    "_kept_under_the_lock": (
        "datasets/infrastructure/file_meta.py",
        "a file's counts, or that its count is owed, for keep_counts, which holds the folder's install lock",
    ),
    "write_decode_sidecar": ("datasets/install/installer.py", "a file's decode sidecar"),
    "_taken_back_if_it_fails": (
        "datasets/install/installer.py",
        "the removal of what an install that failed wrote beside its data file, which the folder did not hold",
    ),
    "copy_decode_sidecar": ("datasets/install/installer.py", "a copy of a file's decode sidecar, beside its copy"),
    "_write_frame_sidecar": ("datasets/install/bundle.py", "a frame part's decode sidecar"),
    "write_record": ("datasets/install/media_records.py", "a file's record of the runs' folders its rows name"),
}

#: The functions that make the path of a file beside a dataset file.
SIDECAR_PATHS = frozenset({"meta_path", "record_path", "_decode_sidecar_path"})

#: The suffixes of the files beside a dataset file, and the names that hold them.
SUFFIXES = (".meta.json", ".decode.json", ".media.json")
SUFFIX_NAMES = frozenset({
    "META_SIDECAR_SUFFIX", "PARQUET_DECODE_SIDECAR_SUFFIX", "DECODE_SIDECAR_SUFFIX", "_DECODE_SIDECAR_SUFFIX",
    "MEDIA_SIDECAR_SUFFIX", "_MEDIA_SIDECAR_SUFFIX",
})

#: The folder's install lock, held for the body of a ``with`` of it: taken
#: there, or held by a caller, which ``install_lock_held`` checks before its
#: body runs.
LOCKS = frozenset({"output_install_lock", "install_locks", "install_lock_held"})
#: The lock taken only where it is free, held inside the ``if`` of what it yields.
LOCK_IF_FREE = "output_install_lock_if_free"

#: A path's methods that write, remove or rename it.
PATH_WRITES = frozenset({
    "write_text", "write_bytes", "unlink", "touch", "rename", "replace", "hardlink_to", "symlink_to",
})
#: The functions that write, remove or rename a path among their arguments.
CALL_WRITES = frozenset({
    "write_whole", "copy", "copy2", "copyfile", "move", "link", "symlink", "remove", "unlink", "replace", "rename",
})
#: The flags of ``os.open`` that open a file for writing.
WRITE_FLAGS = frozenset({"O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"})


class Elsewhere(NamedTuple):
    """A function that writes beside a dataset file outside a ``with`` of
    the folder's install lock: what it writes, and why it needs no lock
    there."""

    holds: tuple[str, ...]
    why: str


#: Each function that writes beside a dataset file outside the folder's
#: install lock, by its module and its name.
ELSEWHERE = {
    ("datasets/repositories/local.py", "LocalDatasetRepository.list_items"): Elsewhere(
        ("count_once",),
        "a file of Workspace data or of Curio's sample data: a folder of the launch folder or of Curio's own, which "
        "no install, delete or drop of an account's store makes or removes, and which has no install lock",
    ),
    ("datasets/application/mutations.py", "_publish_data"): Elsewhere(
        ("copy_decode_sidecar", "write_decode_sidecar"),
        "a published entry of the shared catalog, written while it is set aside (_set_aside): no folder of an "
        "account's store",
    ),
    ("datasets/install/carry.py", "publish"): Elsewhere(
        ("write_record",), "a published entry of the shared catalog: no folder of an account's store",
    ),
}


def _called(node: ast.AST) -> str | None:
    """The name a call's function goes by: a name's, or an attribute's."""
    func = node.func if isinstance(node, ast.Call) else node
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


class _Writes(ast.NodeVisitor):
    """The writes beside a dataset file in one module, outside a ``with``
    of the folder's install lock and outside :data:`WRITERS`, by the
    function that holds them."""

    def __init__(self):
        self.found: dict[str, list[str]] = {}
        self.defined: dict[str, list[str]] = {}
        self._scope: list[str] = []
        self._locked: list[bool] = [False]
        self._free: list[frozenset] = [frozenset()]
        self._bound: list[set] = [set()]

    # -- where a write is ------------------------------------------------

    def _where(self) -> str:
        return ".".join(self._scope) or "<module>"

    def _in_a_writer(self) -> bool:
        return bool(self._scope) and self._scope[-1] in WRITERS

    def _record(self, what: str) -> None:
        if self._locked[-1] or self._in_a_writer():
            return
        self.found.setdefault(self._where(), []).append(what)

    # -- what a path is ----------------------------------------------------

    def _names_a_suffix(self, node: ast.AST) -> bool:
        for part in ast.walk(node):
            if isinstance(part, ast.Name) and part.id in SUFFIX_NAMES:
                return True
            if isinstance(part, ast.Attribute) and part.attr in SUFFIX_NAMES:
                return True
            if isinstance(part, ast.Constant) and isinstance(part.value, str) and part.value.endswith(SUFFIXES):
                return True
        return False

    def _sidecar(self, node: ast.AST | None) -> bool:
        """Whether *node* is the path of a file beside a dataset file."""
        if node is None:
            return False
        if isinstance(node, ast.Name):
            return node.id in self._bound[-1]
        if isinstance(node, ast.Call):
            if _called(node) in SIDECAR_PATHS:
                return True
            if _called(node) in {"with_name", "with_suffix", "Path", "str", "fspath", "PurePath"}:
                return any(self._sidecar(arg) or self._names_a_suffix(arg) for arg in node.args)
            return False
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div, ast.Mod)):
            return self._names_a_suffix(node) or self._sidecar(node.left) or self._sidecar(node.right)
        if isinstance(node, ast.JoinedStr):
            return self._names_a_suffix(node)
        return False

    # -- scopes ------------------------------------------------------------

    def _enter(self, name: str, body: list[ast.stmt]) -> None:
        self._scope.append(name)
        self.defined.setdefault(name, []).append(".".join(self._scope))
        self._locked.append(False)
        self._free.append(frozenset())
        self._bound.append(set())
        for statement in body:
            self.visit(statement)
        self._bound.pop()
        self._free.pop()
        self._locked.pop()
        self._scope.pop()

    def visit_FunctionDef(self, node) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        for default in [*node.args.defaults, *node.args.kw_defaults]:
            if default is not None:
                self.visit(default)
        self._enter(node.name, node.body)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._scope.append(node.name)
        self._bound.append(set())
        for statement in node.body:
            self.visit(statement)
        self._bound.pop()
        self._scope.pop()

    def visit_Import(self, node) -> None:
        return

    visit_ImportFrom = visit_Import

    # -- locks -------------------------------------------------------------

    def visit_With(self, node) -> None:
        locked = self._locked[-1]
        free = set(self._free[-1])
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self.visit(item.optional_vars)
            if isinstance(item.context_expr, ast.Call):
                taken = _called(item.context_expr)
                if taken in LOCKS:
                    locked = True
                elif taken == LOCK_IF_FREE and isinstance(item.optional_vars, ast.Name):
                    free.add(item.optional_vars.id)
        self._locked.append(locked)
        self._free.append(frozenset(free))
        for statement in node.body:
            self.visit(statement)
        self._free.pop()
        self._locked.pop()

    visit_AsyncWith = visit_With

    def visit_If(self, node) -> None:
        self.visit(node.test)
        held = isinstance(node.test, ast.Name) and node.test.id in self._free[-1]
        self._locked.append(self._locked[-1] or held)
        for statement in node.body:
            self.visit(statement)
        self._locked.pop()
        for statement in node.orelse:
            self.visit(statement)

    # -- values ------------------------------------------------------------

    def visit_Assign(self, node) -> None:
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)
            if isinstance(target, ast.Name) and self._sidecar(node.value):
                self._bound[-1].add(target.id)

    def visit_AnnAssign(self, node) -> None:
        if node.value is not None:
            self.visit(node.value)
            if isinstance(node.target, ast.Name) and self._sidecar(node.value):
                self._bound[-1].add(node.target.id)

    def visit_NamedExpr(self, node) -> None:
        self.visit(node.value)
        if self._sidecar(node.value):
            self._bound[-1].add(node.target.id)

    def visit_Name(self, node) -> None:
        if isinstance(node.ctx, ast.Load) and node.id in WRITERS:
            self._record(node.id)

    def visit_Attribute(self, node) -> None:
        if isinstance(node.ctx, ast.Load) and node.attr in WRITERS:
            self._record(node.attr)
        self.visit(node.value)

    def visit_Call(self, node) -> None:
        called = _called(node)
        receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
        arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
        if receiver is not None and self._sidecar(receiver) and called in PATH_WRITES | {"open"}:
            if called != "open" or self._opens_to_write(node.args[:1], node.keywords):
                self._record(f"a write of a sidecar's path ({called})")
        elif called == "open" and node.args and self._sidecar(node.args[0]):
            if isinstance(receiver, ast.Name) and receiver.id == "os":
                if self._flags_write(node.args[1:2]):
                    self._record("a write of a sidecar's path (os.open)")
            elif self._opens_to_write(node.args[1:2], node.keywords):
                self._record("a write of a sidecar's path (open)")
        elif called in CALL_WRITES and any(self._sidecar(argument) for argument in arguments):
            self._record(f"a write of a sidecar's path ({called})")
        self.generic_visit(node)

    @staticmethod
    def _opens_to_write(mode: list, keywords: list) -> bool:
        given = mode[0] if mode else next((keyword.value for keyword in keywords if keyword.arg == "mode"), None)
        if given is None:
            return False
        if isinstance(given, ast.Constant) and isinstance(given.value, str):
            return any(letter in given.value for letter in "wax+")
        return True

    @staticmethod
    def _flags_write(flags: list) -> bool:
        return any(
            (isinstance(part, ast.Name) and part.id in WRITE_FLAGS)
            or (isinstance(part, ast.Attribute) and part.attr in WRITE_FLAGS)
            for flag in flags for part in ast.walk(flag)
        )


def scan(source: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The writes beside a dataset file in the module *source*, outside a
    ``with`` of the folder's install lock and outside :data:`WRITERS`, by
    the function that holds them, each sorted; and where each function of
    the module is defined, by its name."""
    writes = _Writes()
    writes.visit(ast.parse(source))
    return {where: sorted(what) for where, what in writes.found.items()}, writes.defined


def _modules() -> list[Path]:
    return sorted(path for path in APP.rglob("*.py") if "__pycache__" not in path.parts)


def test_each_write_beside_a_dataset_file_is_under_its_folders_install_lock_or_listed():
    """Each write beside a dataset file the scan finds in the backend is in
    one of :data:`WRITERS`, under the folder's install lock, or in a function
    :data:`ELSEWHERE` lists, with what it writes there."""
    found = {}
    for path in _modules():
        writes, _defined = scan(path.read_text(encoding="utf-8"))
        module = path.relative_to(APP).as_posix()
        found.update({(module, where): tuple(what) for where, what in writes.items()})

    listed = {where: tuple(sorted(entry.holds)) for where, entry in ELSEWHERE.items()}
    assert {where: what for where, what in found.items() if where not in listed} == {}, (
        "a write beside a dataset file outside the folder's install lock that ELSEWHERE does not list"
    )
    assert {where: found.get(where) for where in listed} == listed


def test_each_writer_is_defined_once_in_the_backend_where_it_is_named():
    """Each of :data:`WRITERS` is one function of the backend, in the module
    that names it, so a reference to it by its name is a reference to it."""
    where = {}
    for path in _modules():
        _writes, defined = scan(path.read_text(encoding="utf-8"))
        for name in WRITERS:
            where.setdefault(name, []).extend(path.relative_to(APP).as_posix() for _ in defined.get(name, []))
    assert where == {name: [module] for name, (module, _what) in WRITERS.items()}


#: A module that writes beside a dataset file in each form the scan reads:
#: each function's name says whether the scan finds its write.
FORMS = '''
from pathlib import Path

from x import installer, write_record, write_file_meta
from x.file_meta import META_SIDECAR_SUFFIX, meta_path


def found_a_writers_call(data_path):
    write_file_meta(data_path, 1, None)


def found_a_writers_call_through_its_module(data_path):
    installer.write_decode_sidecar(data_path, "{}")


def found_a_writer_handed_on(data_path, run):
    run(write_record, data_path)


def under_the_lock(folder, data_path):
    with installer.output_install_lock(folder):
        write_file_meta(data_path, 1, None)


def under_the_locks(folder, data_path):
    with install_locks({folder: "Rows"}) as held:
        write_record(data_path, account=None)


def under_the_lock_its_caller_holds(folder, data_path, held):
    with installer.install_lock_held(folder, held):
        write_file_meta(data_path, 1, None)


def found_after_the_lock_its_caller_holds(folder, data_path, held):
    with installer.install_lock_held(folder, held):
        pass
    write_file_meta(data_path, 1, None)


def under_the_lock_where_it_is_free(folder, data_path):
    with installer.output_install_lock_if_free(folder) as held:
        if held:
            write_file_meta(data_path, 1, None)


def found_beside_the_if_of_a_lock_where_it_is_free(folder, data_path):
    with installer.output_install_lock_if_free(folder) as held:
        if held:
            pass
        write_file_meta(data_path, 1, None)


def found_in_a_function_made_under_the_lock(folder, data_path):
    with installer.output_install_lock(folder):
        def later():
            write_file_meta(data_path, 1, None)
    return later


def found_a_path_written(data_path):
    meta_path(data_path).write_text("{}")


def found_a_path_bound_then_removed(data_path):
    sidecar = data_path.with_name(data_path.name + META_SIDECAR_SUFFIX)
    sidecar.unlink(missing_ok=True)


def found_a_path_opened_to_write(data_path):
    with open(record_path(data_path), "w") as handle:
        handle.write("{}")


def found_a_path_formatted_then_moved_over(data_path, partial):
    os.replace(partial, f"{data_path}.media.json")


def found_a_path_written_whole(data_path):
    write_whole(_decode_sidecar_path(data_path), lambda partial: partial.write_text("{}"))


def a_path_read(data_path):
    with open(meta_path(data_path), "rb") as handle:
        return handle.read()


def a_suffix_named_in_no_path(name):
    return name.replace(META_SIDECAR_SUFFIX, "")


def write_file_meta(data_path, row_count, feature_count):
    meta_path(data_path).write_text("{}")
'''


def test_the_scan_finds_each_form():
    """The scan finds, outside the folder's install lock, a call of a writer
    by its name or through its module, a writer handed on as a value, a
    write beside the ``if`` of a lock taken only where it is free, a write
    after the ``with`` of a lock its caller holds, a write in a function
    made under the lock, and a sidecar's path written, removed once bound to
    a name, opened to write, moved over, formatted or written whole; it
    finds none under the lock, taken or held by its caller, none in a
    writer, no read and no suffix that names no path."""
    found, defined = scan(FORMS)
    functions = sorted(where.split(".")[0] for where in found)

    assert functions == sorted(name for name in defined if name.startswith("found"))
    assert found["found_in_a_function_made_under_the_lock.later"] == ["write_file_meta"]
