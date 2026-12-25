"""What a take-back leaves, recorded and taken back later.

A take-back that cannot take its lock, or whose uninstall fails, writes what
it leaves into one record (``repositories/left_behind.py``), and the next
take-back at the same place, or the next start
(``libraries.take_back_what_was_left``), takes it back:

- An install over a copy, an applied build once its nodes are made and the
  seeder's refresh take back the replaced copy's libraries after the copy is
  replaced. When the lock of where node code imports from cannot be taken,
  the libraries stay, in the record.
- An add's take-back of a copy it made leaves the copy's dependency overlay
  when its lock cannot be taken: the overlay stays, in the record, a
  handler's call does not import from it, and the next start takes it back.
- A failed add's take-back of the copies it made takes back the libraries
  their installs put where node code imports from, as a removal does: when
  the lock there cannot be taken, they stay, in the record.
- When the prune's hold cannot be taken, the candidates with libraries stay
  whole, and those with none are pruned.
- A start's take-off of a guest package whose hold cannot be taken keeps
  the copy and its defaults entry.
- Under isolation, a removal for an account with no tree of its own takes
  no lock of that tree, and leaves no lock's file in pip's folder.
- A take-back that finds a library in the account's tree with a RECORD it
  cannot read leaves the library as it was, and its entry in the record:
  the next take-back there takes it out once its RECORD reads. A give-way
  to the image leaves such a copy too, and names it as left. A copy with no
  RECORD loses its metadata alone, and a give-way does not name it as taken
  out.
- A take-back that cannot tell what nothing asks for, since a package of
  the account's or its own list does not read, or, without isolation, the
  record of what Curio's pip installed does not, takes nothing back: the
  entries it read stay, and the removal's own libraries go into the record.
"""
from __future__ import annotations

import ast
import errno
import hashlib
import json
import os
import stat
import textwrap
from pathlib import Path

import pytest

from utk_curio.backend.app.packages.application import libraries, provisioning
from utk_curio.backend.app.packages.infrastructure import backend_runtime as rt
from utk_curio.backend.app.packages.repositories import left_behind
from utk_curio.backend.tests.test_packages import test_user_node_envs as envs
from utk_curio.backend.tests.test_packages.test_pip_runner import _dist, _record_cannot_be_read

#: A library only the packages here declare, and the package declaring it.
LIBRARY = "curio-left-probe"
PROBE = "ai.test.left-probe"


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setenv("CURIO_ISOLATION", "fork")


@pytest.fixture
def in_process(monkeypatch):
    monkeypatch.setenv("CURIO_ISOLATION", "off")


@pytest.fixture
def launch_tree(monkeypatch, tmp_path):
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", "./.curio/data/")
    return tmp_path


@pytest.fixture
def uninstall_calls(monkeypatch):
    """Which uninstaller each take-back reached, without removing anything;
    and pip is never run into a tree here."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner
    from utk_curio.backend.app.packages.infrastructure.pip_runner import UninstallReport

    calls: list[tuple[str, list[str], str | None]] = []

    def _from_target(names, target_dir):
        calls.append(("target", list(names), str(target_dir)))
        return UninstallReport(removed=list(names), kept=[])

    def _from_host(names):
        calls.append(("host", list(names), None))
        return UninstallReport(removed=list(names), kept=[])

    def _no_pip_into_a_tree(deps, target_dir, **kw):
        raise AssertionError(f"pip ran into {target_dir} for {sorted(deps)}")

    monkeypatch.setattr(pip_runner, "uninstall_python_deps_from_target", _from_target)
    monkeypatch.setattr(pip_runner, "uninstall_python_deps", _from_host)
    monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _no_pip_into_a_tree)
    return calls


def _left_for_the_next_start(user_key: str, lock: Path, uninstall_calls, *, in_tree: bool) -> None:
    """The take-back could not take its lock: it uninstalled nothing, and
    the record names the library at its place. Once the lock can be taken,
    the next start's take-back uninstalls it from there, and leaves no
    record."""
    assert uninstall_calls == []
    assert set(left_behind.libraries_left(user_key, in_tree=in_tree)) == {(user_key, LIBRARY)}, (
        f"the take-back could not take its lock, and the record does not name {LIBRARY}, which it left")
    lock.rmdir()

    libraries.take_back_what_was_left()

    where = (("target", [LIBRARY], str(rt.user_node_overlay_dir(user_key))) if in_tree
             else ("host", [LIBRARY], None))
    assert uninstall_calls == [where], (
        f"the next start did not take back {LIBRARY}, which the record names: {uninstall_calls}")
    assert not (left_behind.folder() / left_behind._RECORD).exists()


class TestTheRecord:
    """One file, written whole, whose entries a take-back forgets only as it
    read them."""

    def test_reading_it_with_nothing_left_makes_nothing(self, tmp_curio):
        assert left_behind.libraries_left("7", in_tree=True) == {}
        assert left_behind.accounts_with_libraries_left(in_tree=False) == []
        assert left_behind.overlays_left() == {}
        assert not left_behind.folder().exists()

    def test_its_folder_is_curios_alone_and_a_take_back_that_forgets_all_leaves_no_file(self, tmp_curio):
        left_behind.note_libraries("7", [LIBRARY], in_tree=True)

        assert stat.S_IMODE(left_behind.folder().stat().st_mode) == 0o700
        left = left_behind.libraries_left("7", in_tree=True)
        assert set(left) == {("7", LIBRARY)}
        assert left_behind.accounts_with_libraries_left(in_tree=True) == ["7"]
        assert left_behind.libraries_left("7", in_tree=False) == {}, "a tree's entry read as the interpreter's"

        left_behind.forget_libraries(left, in_tree=True)

        assert not (left_behind.folder() / left_behind._RECORD).exists()

    def test_a_note_written_after_a_take_back_read_it_stays(self, tmp_curio):
        """Another take-back left the library again while this one worked:
        its note stays for the next."""
        left_behind.note_libraries("7", [LIBRARY], in_tree=False)
        read = left_behind.libraries_left("8", in_tree=False)
        left_behind.note_libraries("7", [LIBRARY], in_tree=False)

        left_behind.forget_libraries(read, in_tree=False)

        assert set(left_behind.libraries_left("8", in_tree=False)) == {("7", LIBRARY)}

    def test_a_write_that_fails_leaves_the_record_as_it_was(self, tmp_curio, monkeypatch):
        left_behind.note_overlay("7", f"{PROBE}@1")
        record = left_behind.folder() / left_behind._RECORD
        before = record.read_bytes()

        def _no_room(source, target):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(left_behind.os, "replace", _no_room)
        with pytest.raises(OSError, match="No space left"):
            left_behind.note_overlay("8", "ai.test.other@1")

        assert record.read_bytes() == before
        assert sorted(path.name for path in left_behind.folder().iterdir()) == sorted(
            [left_behind._LOCK, left_behind._RECORD]), "the failed write left a file of its own"

    def test_an_entry_that_names_no_accounts_folder_or_no_library_or_package_is_left_out(self, tmp_curio):
        left_behind.folder().mkdir(mode=0o700, parents=True)
        (left_behind.folder() / left_behind._RECORD).write_text(json.dumps({
            "version": 1, "next": 9,
            "trees": {"alice": {LIBRARY: 1}, "7": {"../../x": 2, LIBRARY: 3}},
            "interpreter": {"7": {"-e .": 4}},
            "overlays": {"7": {"../../x": 5, f"{PROBE}@1": 6}, "../8": {f"{PROBE}@1": 7}},
        }), encoding="utf-8")

        assert left_behind.libraries_left("7", in_tree=True) == {("7", LIBRARY): 3}
        assert left_behind.accounts_with_libraries_left(in_tree=False) == []
        assert left_behind.overlays_left() == {("7", f"{PROBE}@1"): 6}

    def test_a_record_that_does_not_parse_reads_as_empty(self, tmp_curio):
        left_behind.folder().mkdir(mode=0o700, parents=True)
        (left_behind.folder() / left_behind._RECORD).write_text("{", encoding="utf-8")

        assert left_behind.overlays_left() == {}
        left_behind.note_overlay("7", f"{PROBE}@1")
        assert set(left_behind.overlays_left()) == {("7", f"{PROBE}@1")}

    def test_a_record_that_is_not_utf8_reads_as_one_that_does_not_parse(self, tmp_curio, launch_tree):
        """A handler's call reads it (``backend_runtime.built_overlay``), as
        every take-back does: it reads as empty, and the next note writes
        the record anew."""
        overlay = rt.overlay_dir_for("7", f"{PROBE}@1")
        overlay.mkdir(parents=True)
        left_behind.folder().mkdir(mode=0o700, parents=True)
        (left_behind.folder() / left_behind._RECORD).write_bytes(b'{"overlays": {"7": {"\xff": 1}}}')

        assert rt.built_overlay("7", f"{PROBE}@1") == overlay
        assert left_behind.overlays_left() == {}
        left_behind.note_overlay("7", f"{PROBE}@1")
        assert set(left_behind.overlays_left()) == {("7", f"{PROBE}@1")}


#: The holds a take-back takes, by the name of the call that takes each.
_HOLDS = frozenset({
    "_holding_where_nodes_import", "holding_tree", "holding_the_interpreter", "_one_run_into",
    "holding_the_tree", "holding_the_overlay", "holding_for_a_take_back",
})
#: What writes the record of what a take-back left.
_WRITERS = frozenset({"note_libraries", "note_overlay"})
#: Each ``try`` of the feature that takes such a hold, itself or through a
#: function of the feature that takes one (:func:`_holders`), and has a
#: handler that goes on, by module, function and the holds it takes, with
#: why that leaves nothing behind for good.
_LISTED = {
    ("application/guest_packages.py", "add_guest_packages", frozenset({"_give"})):
        "an add of a guest package, whose libraries are the launcher's: a failed add takes back the copies it "
        "made before it raises (store_install._copy_from_catalog), and while one package cannot be given the "
        "start takes nothing off",
    ("application/guest_packages.py", "_take_off", frozenset({"holding_for_a_take_back", "take_back_copy"})):
        "a removal that takes its holds before it changes anything: when one cannot be taken, the copy, its "
        "libraries and its defaults entry stay for the next start's take-off",
    ("application/libraries.py", "give_way_after_a_removal", frozenset({"give_way_to_the_image"})):
        "a give-way after a removal: what it could not take out stays in front of the image's copies, and the "
        "next start gives way",
    ("application/model_downloads.py", "upgrade_downloaded_models", frozenset({"bring_needed_packages"})):
        "an add of the packages a model's node needs: a failed add takes back the copies it made before it "
        "raises, and the model stays as it was downloaded",
    ("application/provisioning.py", "provision_declared_deps", frozenset({"provision_python_deps"})):
        "an install of a package's libraries, reported rather than raised: the package stays in the store, and "
        "its removal takes back what the install put in place",
    ("application/prune.py", "prune_unreferenced_packages", frozenset({"holding_for_a_take_back"})):
        "a removal that takes its hold before it changes anything: the candidates with libraries stay whole "
        "for a later removal, and those with none have nothing to take back",
    ("application/prune.py", "prune_unreferenced_packages", frozenset({"holding_the_overlay"})):
        "a removal that takes its hold before it changes anything: the candidate stays whole for a later removal",
    ("application/store_install.py", "hold_the_overlay_for_its_new_copy", frozenset({"holding_tree"})):
        "a hold taken for a new copy before its swap: the copy goes in place without it, and the take-back after "
        "the swap meets the same lock and records the overlay (backend_runtime.take_back_overlay)",
    ("application/store_install.py", "install_what_it_needs", frozenset({"bring_needed_packages"})):
        "an add of the packages an imported package or a downloaded model needs: a failed add takes back the "
        "copies it made before it raises (_copy_from_catalog), each with its libraries or their entry in the "
        "record, and the failure is reported",
    ("application/workflow_deps.py", "add_shared_packages", frozenset({"_ensure_user_store_install"})):
        "an add of a package the account lacks, its files alone, with no library put in place: a failed add takes "
        "back the copies it made before it raises (_copy_from_catalog)",
}
#: The take-backs the record names as its reach, and the writer each calls.
_THE_REACH = {
    ("application/libraries.py", "take_back_after_a_removal"): "note_libraries",
    ("infrastructure/backend_runtime.py", "take_back_overlay"): "note_overlay",
}


def _own(statements):
    """Every node of *statements*, not those of a function, lambda or class
    defined in them."""
    found, stack = [], list(statements)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        found.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _named(call: ast.Call) -> str | None:
    """The name *call* calls, by its last part; None for a call of anything
    but a name or an attribute."""
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _calls(statements) -> set[str]:
    """The names *statements* call, by their last part."""
    return {_named(node) for node in _own(statements) if isinstance(node, ast.Call)} - {None}


def _raises(statements) -> bool:
    """Whether *statements*, a handler's, always end in a raise: the last is
    a ``raise``, or an ``if`` each of whose branches always ends in one. A
    raise under a condition lets the handler go on."""
    if not statements:
        return False
    last = statements[-1]
    if isinstance(last, ast.If):
        return _raises(last.body) and _raises(last.orelse)
    return isinstance(last, ast.Raise)


def _leaving(statements) -> set[str]:
    """The names *statements* call where a failure of the call leaves them:
    outside each ``try``, but in the body of one each of whose handlers
    raises (:func:`_raises`)."""
    found, stack = set(), list(statements)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.Try) and not all(_raises(handler.body) for handler in node.handlers):
            stack.extend([*(each for handler in node.handlers for each in handler.body), *node.orelse,
                          *node.finalbody])
            continue
        if isinstance(node, ast.Call):
            found.add(_named(node))
        stack.extend(ast.iter_child_nodes(node))
    return found - {None}


def _holders(functions) -> set[str]:
    """The names that take a hold of :data:`_HOLDS`: those, each function of
    *functions* that calls one where its failure leaves the function
    (:func:`_leaving`), each that calls such a function so, and so on."""
    holders = set(_HOLDS)
    while True:
        more = {function.name for _module, function in functions
                if function.name not in holders and _leaving(function.body) & holders}
        if not more:
            return holders
        holders |= more


def _scan(sources: dict[str, str]):
    """The ``try`` statements of the modules *sources* holds, by module, that
    take a hold, themselves or through a function there that takes one
    (:func:`_holders`). Answers the lines of their handlers that go on,
    neither always raising (:func:`_raises`) nor writing the record of what
    a take-back left, by module, function and the holds their ``try`` takes;
    and the writers of that record such handlers call, by module and
    function."""
    functions = [
        (module, node)
        for module, source in sorted(sources.items())
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    holders = _holders(functions)
    goes_on: dict[tuple[str, str, frozenset], list[int]] = {}
    written: dict[tuple[str, str], set[str]] = {}
    for module, function in functions:
        for node in _own(function.body):
            if not isinstance(node, ast.Try):
                continue
            holds = frozenset(_calls(node.body) & holders)
            if not holds:
                continue
            for handler in node.handlers:
                writes = _calls(handler.body) & _WRITERS
                written.setdefault((module, function.name), set()).update(writes)
                if not (_raises(handler.body) or writes):
                    goes_on.setdefault((module, function.name, holds), []).append(handler.lineno)
    return goes_on, written


def _feature_sources() -> dict[str, str]:
    """The source of each module of the packages feature, by its path in the
    feature."""
    from utk_curio.backend.app import packages

    feature = Path(packages.__file__).parent
    return {path.relative_to(feature).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(feature.rglob("*.py"))}


#: The module the scan's forms are checked in: helpers, then ``f``, whose
#: body is the form.
_FORM_SOURCE = (
    "def _takes_it(key):\n"
    "    with holding_tree(key):\n"
    "        pass\n"
    "\n"
    "def _takes_it_through_another(key):\n"
    "    return _takes_it(key)\n"
    "\n"
    "def _raises_again(key):\n"
    "    try:\n"
    "        with holding_tree(key):\n"
    "            pass\n"
    "    except OSError:\n"
    "        log.warning('could not lock %s', key)\n"
    "        raise\n"
    "\n"
    "def _records_it(key):\n"
    "    try:\n"
    "        with holding_tree(key):\n"
    "            pass\n"
    "    except OSError:\n"
    "        left_behind.note_overlay(key, 'ai.test.form@1')\n"
    "\n"
    "def f(key, held, why):\n"
)

#: A ``try`` of ``f`` that takes the hold itself, before its handlers.
_TAKES = "try:\n    with holding_tree(key):\n        pass\n"

#: Each way a handler of a ``try`` that takes a hold goes on, as the body
#: of ``f``, with the holds the scan finds that ``try`` takes.
_GOES_ON = {
    "it-logs": (_TAKES + "except OSError:\n    log.warning('could not lock %s', key)\n", {"holding_tree"}),
    "it-raises-under-a-condition": (
        _TAKES + "except OSError:\n    if why:\n        raise\n    log.warning('could not lock %s', key)\n",
        {"holding_tree"}),
    "it-ends-in-a-raise-under-a-condition": (
        _TAKES + "except OSError:\n    log.warning('could not lock %s', key)\n    if why:\n        raise\n",
        {"holding_tree"}),
    "one-handler-of-two": (
        _TAKES + "except ValueError:\n    raise\nexcept OSError:\n    log.warning('could not lock %s', key)\n",
        {"holding_tree"}),
    "the-hold-called-on-a-module": (
        "try:\n    held.enter_context(pip_runner.holding_tree(key))\n"
        "except OSError:\n    log.warning('could not lock %s', key)\n",
        {"holding_tree"}),
    "a-helper-takes-it": (
        "try:\n    _takes_it(key)\nexcept OSError:\n    log.warning('could not lock %s', key)\n",
        {"_takes_it"}),
    "a-helper-of-a-helper-takes-it": (
        "try:\n    _takes_it_through_another(key)\nexcept OSError:\n    log.warning('could not lock %s', key)\n",
        {"_takes_it_through_another"}),
    "a-helper-takes-it-and-raises-again": (
        "try:\n    _raises_again(key)\nexcept OSError:\n    log.warning('could not lock %s', key)\n",
        {"_raises_again"}),
}

#: Each way through, in which the scan finds nothing, as the body of ``f``.
_THROUGH = {
    "it-raises": _TAKES + "except OSError:\n    log.warning('could not lock %s', key)\n    raise\n",
    "it-raises-another-error": _TAKES + "except OSError as exc:\n    raise RuntimeError('could not lock') from exc\n",
    "each-branch-raises": (
        _TAKES + "except OSError:\n    if why:\n        raise\n"
        "    else:\n        raise RuntimeError('could not lock')\n"),
    "it-records-what-it-leaves": (
        _TAKES + "except OSError:\n    left_behind.note_libraries(key, ['lib'], in_tree=True)\n"),
    "a-helper-records-what-it-leaves": (
        "try:\n    _records_it(key)\nexcept OSError:\n    log.warning('could not record %s', key)\n"),
    "the-hold-outside-the-try": (
        "with holding_tree(key):\n    try:\n        pass\n"
        "    except OSError:\n        log.warning('could not write')\n"),
}


def _form(form: str) -> set[tuple[str, frozenset]]:
    """What the scan finds of *form*, the body of ``f`` in
    :data:`_FORM_SOURCE`: each function, with the holds of its ``try``, a
    handler of which goes on."""
    goes_on, _written = _scan({"form.py": _FORM_SOURCE + textwrap.indent(form, "    ")})
    return {(function, holds) for (_module, function, holds) in goes_on}


class TestEveryHoldATakeBackCannotTake:
    """The guard: in the packages feature, each ``try`` that takes a hold a
    take-back takes, itself or through a function of the feature that takes
    one where its failure leaves it (:func:`_holders`), either raises from
    each handler, a raise under a condition counting as none, or writes the
    record of what a take-back left (``note_libraries``, ``note_overlay``),
    or is one listed with why it leaves nothing behind (:data:`_LISTED`). A
    handler that logs a lock it could not take and goes on leaves what it
    would take back behind for good. The scan's own tests check it on each
    way a handler goes on and each way through."""

    def test_no_handler_logs_and_goes_on(self):
        goes_on, written = _scan(_feature_sources())

        unlisted = sorted(f"{module}:{lines} {function} ({sorted(holds)})"
                          for (module, function, holds), lines in goes_on.items()
                          if (module, function, holds) not in _LISTED)
        assert not unlisted, (
            "these handlers catch a hold a take-back could not take and go on without writing what it left "
            f"into the record (left_behind.note_libraries, note_overlay): {unlisted}")
        stale = sorted(f"{module} {function} ({sorted(holds)})"
                       for module, function, holds in set(_LISTED) - set(goes_on))
        assert not stale, f"listed, and no longer found: {stale}"
        for (module, name), writer in _THE_REACH.items():
            assert writer in written.get((module, name), set()), (
                f"{module}'s {name}, a take-back the record names as its reach, no longer writes it ({writer})")

    @pytest.mark.parametrize("form", list(_GOES_ON))
    def test_the_scan_finds_each_way_a_handler_goes_on(self, form):
        source, holds = _GOES_ON[form]

        assert _form(source) == {("f", frozenset(holds))}

    @pytest.mark.parametrize("form", list(_THROUGH))
    def test_the_scan_finds_nothing_where_each_handler_raises_or_records_what_it_leaves(self, form):
        assert _form(_THROUGH[form]) == set()

    def test_the_reach_is_the_one_the_record_names(self):
        for module, name in _THE_REACH:
            short = module.rsplit("/", 1)[-1].removesuffix(".py")
            assert f"``{short}.{name}``" in left_behind.__doc__, (
                f"left_behind.py's docstring does not name {short}.{name}, whose lock failures it records")


class TestATakeBackWhoseLockCannotBeTaken:
    """An install over a copy, an applied build once its nodes are made and
    the seeder's refresh take back what the replaced copy's install put
    where node code imports from, once the copy is replaced. When that
    lock cannot be taken, the libraries stay, and the record names them for
    the next take-back there or the next start."""

    def test_an_install_over_a_copy(
        self, isolated, launch_tree, install_package, manifest_dict, make_archive, uninstall_calls,
    ):
        """Import package with replace, an Update, the wizard's Save and
        install: version 1.1.0, declaring no library, in place of 1.0.0."""
        from utk_curio.backend.app.packages.application import store_install

        user_key = "7"
        install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""}))
        lock = envs._no_lock_can_be_taken_on_an_accounts_libraries(user_key)

        result = store_install.install_package_from_archive(
            user_key, make_archive(manifest=manifest_dict(PROBE, version="1.1.0")), replace=True)

        assert result.replaced_libraries == {LIBRARY}
        _left_for_the_next_start(user_key, lock, uninstall_calls, in_tree=True)

    def test_an_applied_build_once_its_nodes_are_made(
        self, isolated, launch_tree, install_package, manifest_dict, uninstall_calls,
    ):
        from utk_curio.backend.app.packages.builder.extension import installed_package_digest
        from utk_curio.backend.app.packages.builder.promotion import (
            confirm_nodes_created, confirm_registry_ready, promote,
        )
        from utk_curio.backend.tests.test_packages.test_take_back_and_give_way import PACKAGE, _a_staged_build

        user_key = "7"
        install_package(user_key, manifest_dict(PACKAGE, python_deps={LIBRARY: ""}))
        base = installed_package_digest(user_key, f"{PACKAGE}@1")
        digest = _a_staged_build(manifest_dict, user_key, {})
        promote(user_key, target=f"{PACKAGE}@1", artifact_digest=digest, base_digest=base)
        confirm_registry_ready(user_key, digest)
        lock = envs._no_lock_can_be_taken_on_an_accounts_libraries(user_key)

        journal = confirm_nodes_created(user_key, digest)

        assert journal["status"] == "completed", journal
        _left_for_the_next_start(user_key, lock, uninstall_calls, in_tree=True)

    def test_the_seeders_refresh_of_a_copy_nobody_changed(
        self, isolated, launch_tree, tmp_curio, manifest_dict, make_archive, tmp_path, monkeypatch, uninstall_calls,
    ):
        from utk_curio.backend.app.packages.application import seeding, store_install
        from utk_curio.backend.tests.test_packages.test_take_back_and_give_way import PACKAGE, _a_catalog_of

        user_key = "7"
        envs._no_import_probe(monkeypatch)
        added = _a_catalog_of(tmp_path / "catalog-1.0.0", monkeypatch, make_archive, manifest_dict(
            PACKAGE, version="1.0.0", python_deps={LIBRARY: ""}))
        store_install.install_package_from_directory(user_key, added)
        _a_catalog_of(tmp_path / "catalog-1.1.0", monkeypatch, make_archive, manifest_dict(PACKAGE, version="1.1.0"))
        lock = envs._no_lock_can_be_taken_on_an_accounts_libraries(user_key)

        refreshed = seeding.seed_dev_packages(user_key=user_key)

        assert f"{PACKAGE}@1" in refreshed, f"the seeder did not refresh account {user_key}'s copy: {refreshed}"
        _left_for_the_next_start(user_key, lock, uninstall_calls, in_tree=True)

    def test_without_isolation_the_next_removal_of_any_account_takes_it_back(
        self, in_process, launch_tree, install_package, manifest_dict, make_archive, pip_that_installs,
        uninstall_calls,
    ):
        """This interpreter is one place, which every account's nodes import
        from: account 8's Remove from account of a package with no library
        takes back what account 7's install over a copy left there."""
        from utk_curio.backend.app.packages.application import store_install

        manifest = install_package("7", manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        provisioning.provision_python_deps("7", manifest.dir_name, manifest)
        assert LIBRARY in pip_that_installs, "the install never ran pip"
        other = install_package("8", manifest_dict("ai.test.no-library")).manifest
        lock = envs._no_lock_can_be_taken_on_this_interpreters_libraries()

        store_install.install_package_from_archive(
            "7", make_archive(manifest=manifest_dict(PROBE, version="1.1.0")), replace=True)

        assert uninstall_calls == []
        assert set(left_behind.libraries_left("8", in_tree=False)) == {("7", LIBRARY)}
        lock.rmdir()

        store_install.remove_package("8", other.dir_name)

        assert uninstall_calls == [("host", [LIBRARY], None)], (
            f"the next removal here did not take back {LIBRARY}, which the record names: {uninstall_calls}")
        assert left_behind.libraries_left("8", in_tree=False) == {}


class TestWhatTheRecordNamesAtTheNextTakeBack:
    """A take-back whose uninstall fails leaves its libraries where they
    are, in the record. The next take-back there decides on what the record
    names with its own: a library nothing asks for goes, one a package asks
    for by then stays, and either way its entry leaves the record."""

    def test_a_take_back_whose_uninstall_fails_leaves_its_libraries_for_the_next_start(
        self, isolated, launch_tree, install_package, manifest_dict, uninstall_calls, monkeypatch,
    ):
        """Remove from account, whose take-back cannot remove a file of the
        library from the account's tree."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user_key = "7"
        manifest = install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        rt.make_user_node_overlay_dir(user_key)
        tree = rt.user_node_overlay_dir(user_key)
        uninstalls = pip_runner.uninstall_python_deps_from_target

        def _cannot_remove(names, target_dir):
            raise PermissionError(13, "Permission denied", str(Path(target_dir, f"{LIBRARY}.py")))

        monkeypatch.setattr(pip_runner, "uninstall_python_deps_from_target", _cannot_remove)
        store_install.remove_package(user_key, manifest.dir_name)

        assert not package_dir(user_key, manifest.dir_name).exists()
        assert set(left_behind.libraries_left(user_key, in_tree=True)) == {(user_key, LIBRARY)}, (
            f"the take-back's uninstall failed, and the record does not name {LIBRARY}, which it left")
        monkeypatch.setattr(pip_runner, "uninstall_python_deps_from_target", uninstalls)

        libraries.take_back_what_was_left()

        assert uninstall_calls == [("target", [LIBRARY], str(tree))], (
            f"the next start did not take back {LIBRARY}, which the record names: {uninstall_calls}")
        assert not (left_behind.folder() / left_behind._RECORD).exists()

    def test_a_library_a_package_asks_for_by_then_stays_and_its_entry_leaves_the_record(
        self, isolated, launch_tree, install_package, manifest_dict, uninstall_calls,
    ):
        user_key = "7"
        rt.make_user_node_overlay_dir(user_key)
        left_behind.note_libraries(user_key, [LIBRARY], in_tree=True)
        install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""}))

        libraries.take_back_what_was_left()

        assert uninstall_calls == [], f"the start took back {LIBRARY}, which a package of the account declares"
        assert not (left_behind.folder() / left_behind._RECORD).exists()


class TestATakeBackThatCannotTell:
    """A take-back that cannot tell which libraries nothing asks for
    (``libraries.Undecided``) takes nothing back: the entries it read stay
    in the record, and the removal's own libraries are written into it. The
    next take-back there decides on them once what it reads reads."""

    def test_a_start_keeps_the_entry_while_a_package_of_the_account_does_not_read(
        self, isolated, launch_tree, install_package, manifest_dict, uninstall_calls,
    ):
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user_key = "7"
        rt.make_user_node_overlay_dir(user_key)
        left_behind.note_libraries(user_key, [LIBRARY], in_tree=True)
        other = install_package(user_key, manifest_dict("ai.test.no-library")).manifest
        written = package_dir(user_key, other.dir_name) / "manifest.json"
        manifest = written.read_bytes()
        written.write_text("{", encoding="utf-8")

        libraries.take_back_what_was_left()

        assert uninstall_calls == [], f"the start took back {LIBRARY} with a package of the account unread"
        assert set(left_behind.libraries_left(user_key, in_tree=True)) == {(user_key, LIBRARY)}, (
            "the start could not read a package of the account, and took the entry out of the record")
        written.write_bytes(manifest)

        libraries.take_back_what_was_left()

        assert uninstall_calls == [("target", [LIBRARY], str(rt.user_node_overlay_dir(user_key)))], (
            f"the next start did not take back {LIBRARY}, which the record names: {uninstall_calls}")
        assert not (left_behind.folder() / left_behind._RECORD).exists()

    def test_a_removal_keeps_its_library_while_the_accounts_own_list_does_not_read(
        self, isolated, launch_tree, install_package, manifest_dict, uninstall_calls,
    ):
        """Remove from account of a package declaring the library, which the
        account's own list in Installed libraries names too, while that list
        does not parse. Once it reads, the next start keeps the library, the
        list's, and its entry leaves the record."""
        from utk_curio.backend.app.packages.application import store_install

        user_key = "7"
        rt.make_user_node_overlay_dir(user_key)
        manifest = install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        libraries.add_library(user_key, "python", LIBRARY)
        own_list = libraries._path(user_key)
        listed = own_list.read_bytes()
        own_list.write_bytes(listed[: len(listed) // 2])

        store_install.remove_package(user_key, manifest.dir_name)

        assert uninstall_calls == [], f"the removal took back {LIBRARY}, which the account's own list names"
        assert set(left_behind.libraries_left(user_key, in_tree=True)) == {(user_key, LIBRARY)}, (
            f"the removal could not read the account's own list, and the record does not name {LIBRARY}")
        own_list.write_bytes(listed)

        libraries.take_back_what_was_left()

        assert uninstall_calls == [], f"the start took back {LIBRARY}, which the account's own list names"
        assert not (left_behind.folder() / left_behind._RECORD).exists()

    def test_without_isolation_a_removal_keeps_its_library_while_pips_record_does_not_read(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
    ):
        """The record of what Curio's pip installed
        (``pip_runner.installed_here``) cannot be read: Remove from account
        takes nothing back, and the record of what take-backs left names its
        library. Once pip's record reads, the next start takes it back."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        manifest = install_package("7", manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        provisioning.provision_python_deps("7", manifest.dir_name, manifest)
        assert LIBRARY in pip_that_installs, "the install never ran pip"
        noted = pip_runner._pip_state() / pip_runner._INSTALLED_HERE
        assert noted.is_file(), "the install did not note what Curio's pip installed"
        aside = noted.with_name("installed-here.aside")
        noted.rename(aside)
        noted.mkdir()

        store_install.remove_package("7", manifest.dir_name)

        assert uninstall_calls == []
        assert set(left_behind.libraries_left("7", in_tree=False)) == {("7", LIBRARY)}, (
            f"the removal could not read pip's record, and the record does not name {LIBRARY}")
        noted.rmdir()
        aside.rename(noted)

        libraries.take_back_what_was_left()

        assert uninstall_calls == [("host", [LIBRARY], None)], (
            f"the next start did not take back {LIBRARY}, which the record names: {uninstall_calls}")
        assert not (left_behind.folder() / left_behind._RECORD).exists()


def _a_copy_in_the_tree_of(user_key: str) -> Path:
    """:data:`LIBRARY` in *user_key*'s own tree, as pip puts it there: its
    dist-info."""
    rt.make_user_node_overlay_dir(user_key)
    return _dist(rt.user_node_overlay_dir(user_key), "curio_left_probe", "1.0", {"curio_left_probe.py": "X = 1\n"})


def _it_stays_until_its_record_reads(user_key: str, dist_info: Path, unreadable: set) -> None:
    """The library is in the account's tree as it was. Once its RECORD
    reads, the next start takes it out, and leaves no record."""
    tree = rt.user_node_overlay_dir(user_key)
    assert dist_info.is_dir() and (tree / "curio_left_probe.py").exists(), (
        f"the take-back could not read {LIBRARY}'s RECORD, and did not leave it as it was")
    unreadable.clear()

    libraries.take_back_what_was_left()

    assert not dist_info.exists() and not (tree / "curio_left_probe.py").exists(), (
        f"the next start did not take out {LIBRARY}, whose RECORD reads by then")
    assert not (left_behind.folder() / left_behind._RECORD).exists()


def _the_image_holds(monkeypatch, library: str, version: str) -> None:
    """This interpreter, the image's, holds *library* at *version*, as the
    give-way asks it (``pip_runner.interpreter_version``)."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    real = pip_runner.interpreter_version
    monkeypatch.setattr(pip_runner, "interpreter_version",
                        lambda name: version if pip_runner._canonical_dist_name(name) == library else real(name))


class TestALibraryWhoseRecordCannotBeRead:
    """A take-back that finds a library in the account's tree with a RECORD
    it cannot read leaves the library as it was
    (``pip_runner.uninstall_python_deps_from_target``), and its entry stays
    in the record: the next take-back there takes it out once its RECORD
    reads, and its entry leaves the record. A give-way that finds such a
    copy leaves it too, names it as left rather than taken out, and the next
    give-way takes it out."""

    def test_remove_from_account_writes_it_into_the_record(
        self, isolated, launch_tree, install_package, manifest_dict, monkeypatch,
    ):
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user_key = "7"
        manifest = install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        dist_info = _a_copy_in_the_tree_of(user_key)
        unreadable = _record_cannot_be_read(monkeypatch, dist_info)

        store_install.remove_package(user_key, manifest.dir_name)

        assert not package_dir(user_key, manifest.dir_name).exists()
        assert set(left_behind.libraries_left(user_key, in_tree=True)) == {(user_key, LIBRARY)}, (
            f"the take-back could not read {LIBRARY}'s RECORD, and the record does not name it")
        _it_stays_until_its_record_reads(user_key, dist_info, unreadable)

    def test_the_next_start_keeps_its_entry(self, isolated, tmp_curio, launch_tree, monkeypatch):
        user_key = "7"
        dist_info = _a_copy_in_the_tree_of(user_key)
        left_behind.note_libraries(user_key, [LIBRARY], in_tree=True)
        unreadable = _record_cannot_be_read(monkeypatch, dist_info)

        libraries.take_back_what_was_left()

        assert set(left_behind.libraries_left(user_key, in_tree=True)) == {(user_key, LIBRARY)}, (
            f"the start could not read {LIBRARY}'s RECORD, and took its entry out of the record")
        _it_stays_until_its_record_reads(user_key, dist_info, unreadable)

    def test_a_give_way_leaves_a_copy_whose_record_does_not_read_and_says_so(
        self, isolated, launch_tree, install_package, manifest_dict, monkeypatch, caplog,
    ):
        """A package of the account declares the library, and the image's
        copy meets its range, so the account's tree gives way to the image
        (``libraries.give_way_to_the_image``, which a removal and a start
        run): the tree's copy, whose RECORD does not read, stays whole, it is
        not among the names taken out, and a warning names it. Once its
        RECORD reads, the next give-way takes it out."""
        user_key = "7"
        install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ">=1.0"}))
        dist_info = _a_copy_in_the_tree_of(user_key)
        tree = rt.user_node_overlay_dir(user_key)
        unreadable = _record_cannot_be_read(monkeypatch, dist_info)
        _the_image_holds(monkeypatch, LIBRARY, "2.0")

        with caplog.at_level("WARNING"):
            taken_out = libraries.give_way_to_the_image(user_key)

        assert taken_out == [], f"the give-way names {taken_out} as taken out, and the copy is still in the tree"
        assert dist_info.is_dir() and (tree / "curio_left_probe.py").exists()
        assert f"Left ['{LIBRARY}'] in account {user_key}'s node libraries" in caplog.text, caplog.text
        assert not (left_behind.folder() / left_behind._RECORD).exists()
        unreadable.clear()

        assert libraries.give_way_to_the_image(user_key) == [LIBRARY]
        assert not dist_info.exists() and not (tree / "curio_left_probe.py").exists(), (
            f"the next give-way did not take out {LIBRARY}, whose RECORD reads by then")


class TestACopyWithNoRecord:
    """A copy in the account's tree with no RECORD, as pip leaves one it was
    stopped in the middle of, loses its metadata alone when it is taken out,
    as ``pip uninstall`` would refuse it
    (``pip_runner._remove_one_distribution``): its files stay."""

    def test_a_give_way_names_a_copy_with_no_record_as_not_taken_out(
        self, isolated, launch_tree, install_package, manifest_dict, monkeypatch, caplog,
    ):
        """Its files stay in front of the image's copy, so the give-way
        does not name it among the copies taken out, and a warning says
        so."""
        user_key = "7"
        install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ">=1.0"}))
        dist_info = _a_copy_in_the_tree_of(user_key)
        (dist_info / "RECORD").unlink()
        tree = rt.user_node_overlay_dir(user_key)
        _the_image_holds(monkeypatch, LIBRARY, "2.0")

        with caplog.at_level("WARNING"):
            taken_out = libraries.give_way_to_the_image(user_key)

        assert taken_out == [], f"the give-way names {taken_out} as taken out, and its files are in the tree"
        assert (tree / "curio_left_probe.py").exists()
        assert f"Left the files of ['{LIBRARY}'] in account {user_key}'s node libraries" in caplog.text, caplog.text


class TestAGiveWayWhileTheOwnListDoesNotRead:
    """A give-way (``libraries.give_way_to_the_image``, which a removal and a
    start run) keeps a copy the account's own list in Installed libraries
    names. It read that list as the dialog does: a list that did not parse
    read as empty, and the give-way took out a copy the list names. While
    the list does not read, it now takes nothing out, and a warning says
    so."""

    def test_a_copy_the_list_names_stays_until_the_list_reads(
        self, isolated, launch_tree, install_package, manifest_dict, monkeypatch, caplog,
    ):
        """A package of the account declares the library, the image's copy
        meets its range, and the account's own list names it too. Once the
        list reads, the copy stays as the list's; once the list no longer
        names it, the give-way takes it out, as it did while the list did
        not read."""
        user_key = "7"
        install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ">=1.0"}))
        dist_info = _a_copy_in_the_tree_of(user_key)
        tree = rt.user_node_overlay_dir(user_key)
        _the_image_holds(monkeypatch, LIBRARY, "2.0")
        libraries.add_library(user_key, "python", LIBRARY)
        own_list = libraries._path(user_key)
        listed = own_list.read_bytes()
        own_list.write_bytes(listed[: len(listed) // 2])

        with caplog.at_level("WARNING"):
            taken_out = libraries.give_way_to_the_image(user_key)

        assert taken_out == [], (
            f"the give-way took {taken_out} out of account {user_key}'s tree while its own list, which names "
            f"{LIBRARY}, did not read")
        assert dist_info.is_dir() and (tree / "curio_left_probe.py").exists()
        assert (f"Left account {user_key}'s node libraries as they are: its own list of libraries does not read"
                in caplog.text), caplog.text
        own_list.write_bytes(listed)

        assert libraries.give_way_to_the_image(user_key) == []
        assert dist_info.is_dir(), f"the give-way took out {LIBRARY}, which the account's own list names"
        libraries.remove_library(user_key, "python", LIBRARY)

        assert libraries.give_way_to_the_image(user_key) == [LIBRARY]
        assert not dist_info.exists() and not (tree / "curio_left_probe.py").exists()


class TestAnOverlayATakeBackLeft:
    """A package's dependency overlay whose removal cannot take its lock
    stays, in the record: the next start takes it back, and until then a
    handler's call does not import from it (``test_backend_runtime.py``'s
    ``test_an_overlay_a_take_back_left_is_not_imported``)."""

    def test_the_next_start_takes_back_the_overlay_an_adds_take_back_left(
        self, in_process, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """No retry of the add came: the next start takes the overlay back."""
        first, _added, overlay, _fails = envs.TestAnOverlayAnAddsTakeBackLeft._an_add_whose_take_back_leaves_an_overlay(
            tmp_path, monkeypatch, make_archive, manifest_dict)
        assert set(left_behind.overlays_left()) == {("7", first)}
        assert rt.built_overlay("7", first) is None, "a handler's call would import from an overlay no copy has"

        libraries.take_back_what_was_left()

        assert not overlay.exists(), "the next start left the overlay a take-back could not take back"
        assert left_behind.overlays_left() == {}

    def test_a_start_of_the_backend_takes_it_back(self, in_process, tmp_curio, launch_tree):
        """The home process's startup work runs the take-back
        (``create_app``)."""
        from utk_curio.backend.app import create_app
        from utk_curio.backend.tests._unit_fixtures import TestConfig

        overlay = rt.overlay_dir_for("7", f"{PROBE}@1")
        overlay.mkdir(parents=True)
        (overlay / "humanize.py").write_text("", encoding="utf-8")
        left_behind.note_overlay("7", f"{PROBE}@1")

        create_app(TestConfig, startup_work=True)

        assert not overlay.exists(), "the start left the overlay the record names"
        assert left_behind.overlays_left() == {}


def _the_record_does_not_read(monkeypatch) -> set:
    """From now on the record of what take-backs left is there but does not
    read: its ``Path.read_text`` raises ``PermissionError``, while the set
    this returns holds its path. Emptied, it reads again."""
    refused = {os.path.realpath(left_behind.folder() / left_behind._RECORD)}
    original = Path.read_text

    def read_text(self, *args, **kwargs):
        if os.path.realpath(self) in refused:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    return refused


class TestARecordThatDoesNotRead:
    """The record names a package's dependency overlay a take-back left, and
    it is there but does not read. A build of the overlay fails, saying why;
    a handler's call reads it as naming none, and so does a take-back of the
    overlay, whose entry the next start takes out."""

    def test_a_build_of_the_overlay_fails_before_it_empties_the_folder(
        self, in_process, tmp_curio, launch_tree, monkeypatch,
    ):
        """As a build whose record cannot be written does: a build that went
        on would leave the entry, and the record would keep the handlers off
        the overlay it built. Once the record reads, the next build takes the
        entry out, and the handlers import from what it built."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        dir_name = f"{PROBE}@1"
        overlay = rt.overlay_dir_for("7", dir_name)
        overlay.mkdir(parents=True)
        (overlay / "left-by-a-take-back.py").write_text("", encoding="utf-8")
        left_behind.note_overlay("7", dir_name)
        refused = _the_record_does_not_read(monkeypatch)
        built: list = []

        def _to_target(deps, target_dir, **kw):
            built.append(sorted(deps))
            for name in deps:
                Path(target_dir, f"{name}.py").write_text("", encoding="utf-8")
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _to_target)

        with pytest.raises(pip_runner.PipInstallError, match="^the record of what take-backs left could not be read: "):
            rt.build_overlay("7", dir_name, {"humanize": ""})

        assert built == [], "the build ran pip though the record did not read"
        assert (overlay / "left-by-a-take-back.py").is_file(), "the build emptied the folder though it failed"
        refused.clear()
        assert set(left_behind.overlays_left()) == {("7", dir_name)}

        rt.build_overlay("7", dir_name, {"humanize": ""})

        assert rt.built_overlay("7", dir_name) == overlay, "a handler's call does not import from what the build made"
        assert (overlay / "humanize.py").is_file() and not (overlay / "left-by-a-take-back.py").exists()
        assert left_behind.overlays_left() == {}

    def test_a_handler_imports_from_the_overlay_there_and_a_take_back_removes_it(
        self, in_process, tmp_curio, launch_tree, monkeypatch,
    ):
        """``backend_runtime.built_overlay`` and ``take_back_overlay`` read
        the record as naming no entry while it does not read: the overlay
        there is the one a handler's call imports from, and a take-back
        removes it, its entry staying until the next start takes it out."""
        dir_name = f"{PROBE}@1"
        overlay = rt.overlay_dir_for("7", dir_name)
        overlay.mkdir(parents=True)
        left_behind.note_overlay("7", dir_name)
        refused = _the_record_does_not_read(monkeypatch)

        assert rt.built_overlay("7", dir_name) == overlay
        assert rt.take_back_overlay("7", dir_name) is True
        assert not overlay.exists()
        refused.clear()
        assert set(left_behind.overlays_left()) == {("7", dir_name)}, (
            "the take-back could not read the record, and took an entry out of it")

        libraries.take_back_what_was_left()

        assert left_behind.overlays_left() == {}, "the start left the entry of an overlay that is gone"


#: The library of the package an add of :class:`TestAnAddsTakeBackOfItsCopies` adds, which fails in pip.
FAILS = "curio-needs-the-probe"


class TestAnAddsTakeBackOfItsCopies:
    """An add from the catalog copies first the packages its package needs,
    with the libraries each declares. When a later copy's library fails, the
    add takes back each copy it made (``store_install._take_back``), and
    with it what its install put where node code imports from, as a removal
    does: a library nothing asks for now leaves, and when the lock of where
    it is cannot be taken it stays, in the record, for the next start."""

    @staticmethod
    def _an_add_whose_second_library_fails(tmp_path, monkeypatch, make_archive, manifest_dict, *, then=None):
        """Account 7's add of ``ai.test.needs-the-probe`` from the catalog,
        which needs :data:`PROBE`: the add copies :data:`PROBE` and installs
        :data:`LIBRARY` into the account's tree, then copies the added
        package, whose own library, :data:`FAILS`, fails in pip once *then*
        has run. The add fails, and neither copy stays. Returns the
        account's tree."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.app.packages.repositories.store import package_dir

        first = envs._a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest_dict(
            PROBE, python_deps={LIBRARY: ""}))
        added = envs._a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest_dict(
            "ai.test.needs-the-probe", python_deps={FAILS: ""}, package_deps={first: "*"}))

        def _to_target(deps, target_dir, **kw):
            if FAILS in deps:
                if then is not None:
                    then()
                raise pip_runner.PipInstallError(f"no wheel for {FAILS}")
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _to_target)
        # Not in the tree yet, so the add hands each library to pip.
        monkeypatch.setattr(pip_runner, "import_failures_in",
                            lambda deps, path, interpreter=None: dict.fromkeys(deps, "not in the tree"))

        with pytest.raises(PackageServiceError, match=f"its dependencies failed: no wheel for {FAILS}"):
            store_install.install_to_store("7", added)

        assert not package_dir("7", first).exists(), "the add left the copy it made of the package it needs"
        assert not package_dir("7", added).exists()
        return rt.user_node_overlay_dir("7")

    def test_each_copys_libraries_leave_with_it(
        self, isolated, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict, uninstall_calls,
    ):
        """Nothing else asks for them: the added package's take-back takes
        :data:`FAILS` out of the account's tree, and the take-back of the
        copy of :data:`PROBE` then takes :data:`LIBRARY`, which its install
        put there."""
        tree = self._an_add_whose_second_library_fails(tmp_path, monkeypatch, make_archive, manifest_dict)

        assert uninstall_calls == [("target", [FAILS], str(tree)), ("target", [LIBRARY], str(tree))], (
            f"the add took back the copy it made of {PROBE}, and left {LIBRARY}, which its install put in the "
            f"account's tree: {uninstall_calls}")
        assert not (left_behind.folder() / left_behind._RECORD).exists()

    def test_when_the_lock_cannot_be_taken_they_stay_for_the_next_start(
        self, isolated, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict, uninstall_calls,
    ):
        """The lock of the account's tree, which the add's pip runs took,
        cannot be taken by the time the add takes its copies back: the
        libraries stay, the record names them, and once the lock can be
        taken the next start takes them back."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        tree = rt.make_user_node_overlay_dir("7")
        lock = pip_runner._pip_state() / f"{pip_runner._tree_lock_name(tree)}.lock"

        def _no_lock_from_now_on():
            # The add's pip run holds the lock: its open file stays its own.
            lock.unlink()
            lock.mkdir()

        self._an_add_whose_second_library_fails(
            tmp_path, monkeypatch, make_archive, manifest_dict, then=_no_lock_from_now_on)

        assert uninstall_calls == []
        assert set(left_behind.libraries_left("7", in_tree=True)) == {("7", LIBRARY), ("7", FAILS)}, (
            f"the add's take-back could not take the lock, and the record does not name {LIBRARY}, which it left")
        lock.rmdir()

        libraries.take_back_what_was_left()

        assert uninstall_calls == [("target", sorted([LIBRARY, FAILS]), str(tree))], (
            f"the next start did not take back what the record names: {uninstall_calls}")
        assert not (left_behind.folder() / left_behind._RECORD).exists()


class TestAPruneWhoseHoldCannotBeTaken:
    """Remove from project prunes the packages no dataflow uses any more,
    holding where node code imports their libraries from before the first
    one changes. When that lock cannot be taken, a package with libraries
    there stays whole for a later removal, and one with none, which that
    hold does not guard, is pruned all the same."""

    def test_a_package_with_no_libraries_is_pruned_and_one_with_libraries_stays_whole(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        from utk_curio.backend.app.packages.application import prune
        from utk_curio.backend.app.packages.repositories import defaults as defaults_io
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user_key, _token = envs._the_account_of(user_and_token)
        with_library = install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        provisioning.provision_python_deps(user_key, with_library.dir_name, with_library)
        assert LIBRARY in pip_that_installs, "the install never ran pip"
        without = install_package(user_key, manifest_dict("ai.test.no-library")).manifest
        for dir_name in (with_library.dir_name, without.dir_name):
            defaults_io.add_to_defaults(user_key, dir_name)
        lock = envs._no_lock_can_be_taken_on_this_interpreters_libraries()

        result = prune.prune_unreferenced_packages(user_key, [with_library.dir_name, without.dir_name])

        assert result == {"pruned": {without.dir_name}, "removedFromDefaults": {without.dir_name}}, result
        assert not package_dir(user_key, without.dir_name).exists()
        assert package_dir(user_key, with_library.dir_name).is_dir(), "the prune took a package it could not hold"
        assert set(defaults_io.load_defaults(user_key)) & {with_library.dir_name, without.dir_name} == {
            with_library.dir_name}
        assert uninstall_calls == []
        lock.rmdir()

    def test_one_with_no_libraries_stays_while_the_one_that_stays_needs_it(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        """Main pruned it, and the nodes of the package that stayed lost the
        modules they import."""
        from utk_curio.backend.app.packages.application import prune

        user_key, _token = envs._the_account_of(user_and_token)
        needed = install_package(user_key, manifest_dict("ai.test.no-library")).manifest.dir_name
        needer = install_package(user_key, manifest_dict(
            PROBE, python_deps={LIBRARY: ""}, package_deps={needed: "*"},
        )).manifest
        provisioning.provision_python_deps(user_key, needer.dir_name, needer)
        assert LIBRARY in pip_that_installs, "the install never ran pip"
        lock = envs._no_lock_can_be_taken_on_this_interpreters_libraries()

        result = prune.prune_unreferenced_packages(user_key, [needer.dir_name, needed])
        lock.rmdir()
        assert result["pruned"] == set(), result

        result = prune.prune_unreferenced_packages(user_key, [needer.dir_name, needed])
        assert result["pruned"] == {needer.dir_name, needed}, result
        assert uninstall_calls == [("host", [LIBRARY], None)], uninstall_calls


class TestAPruneOfAPackageWhoseLibrariesDoNotRead:
    """A candidate of the prune whose manifest does not read may have any
    libraries where node code imports from, so it is not pruned as one with
    none: it stays whole, with its defaults entry, for a later removal."""

    def test_it_stays_whole_until_its_manifest_reads(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        from utk_curio.backend.app.packages.application import prune
        from utk_curio.backend.app.packages.repositories import defaults as defaults_io
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user_key, _token = envs._the_account_of(user_and_token)
        manifest = install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert LIBRARY in pip_that_installs, "the install never ran pip"
        defaults_io.add_to_defaults(user_key, manifest.dir_name)
        written = package_dir(user_key, manifest.dir_name) / "manifest.json"
        readable = written.read_bytes()
        written.write_text("{", encoding="utf-8")

        result = prune.prune_unreferenced_packages(user_key, [manifest.dir_name])

        assert result == {"pruned": set(), "removedFromDefaults": set()}, result
        assert package_dir(user_key, manifest.dir_name).is_dir(), "the prune took a package it could not read"
        assert manifest.dir_name in defaults_io.load_defaults(user_key)
        assert uninstall_calls == []
        written.write_bytes(readable)

        result = prune.prune_unreferenced_packages(user_key, [manifest.dir_name])

        assert result == {"pruned": {manifest.dir_name}, "removedFromDefaults": {manifest.dir_name}}, result
        assert uninstall_calls == [("host", [LIBRARY], None)], (
            f"the prune did not take back {LIBRARY}, which only the pruned package asked for: {uninstall_calls}")


class TestAGuestPackagesTakeOff:
    """A start takes off the shared guest's account what ``--guest-packages``
    gave it and no longer names: the store copy, then the defaults entry.
    When the hold of where node code imports from cannot be taken, the copy
    stays for a later start, and so does its defaults entry."""

    def test_a_take_off_whose_hold_cannot_be_taken_keeps_the_copy_with_its_defaults_entry(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
    ):
        from utk_curio.backend.app.packages.application import guest_packages
        from utk_curio.backend.app.packages.repositories import defaults as defaults_io, guest_record
        from utk_curio.backend.app.packages.repositories.store import package_dir

        manifest = install_package("guest", manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        provisioning.provision_python_deps("guest", manifest.dir_name, manifest)
        assert LIBRARY in pip_that_installs, "the install never ran pip"
        defaults_io.add_to_defaults("guest", manifest.dir_name)
        lock = envs._no_lock_can_be_taken_on_this_interpreters_libraries()
        gone = {manifest.dir_name: guest_record.GivenPackage(store=True, defaults=True)}

        left = guest_packages._take_off("guest", gone)

        assert left == gone
        assert package_dir("guest", manifest.dir_name).is_dir(), "the take-off took the package's copy"
        assert manifest.dir_name in defaults_io.load_defaults("guest"), (
            "the take-off kept the copy for a later start, and dropped its defaults entry")
        assert uninstall_calls == []

        lock.rmdir()
        left = guest_packages._take_off("guest", gone)

        assert left == {}
        assert not package_dir("guest", manifest.dir_name).exists()
        assert manifest.dir_name not in defaults_io.load_defaults("guest")
        assert uninstall_calls == [("host", [LIBRARY], None)]


class TestARemovalForAnAccountWithNoTree:
    """Under isolation an account's libraries are a tree of its own, made by
    its first add of one. A removal for an account with no tree has nothing
    to take back there: it takes no lock of that tree, and leaves no lock's
    file in pip's folder (``libraries._no_libraries_there``)."""

    def test_remove_from_account_takes_no_lock_of_a_tree_that_is_not_there(
        self, isolated, launch_tree, install_package, manifest_dict, uninstall_calls, client, user_and_token,
    ):
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.app.packages.repositories.store import package_dir

        user_key, sign_in = envs._the_account_of(user_and_token)
        manifest = install_package(user_key, manifest_dict(PROBE, python_deps={LIBRARY: ""})).manifest
        tree = rt.user_node_overlay_dir(user_key)
        assert not tree.exists()

        removed = envs.TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor._remove_from_account(
            client, sign_in, manifest.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        assert not package_dir(user_key, manifest.dir_name).exists()
        assert uninstall_calls == []
        name = hashlib.sha256(str(tree.resolve()).encode("utf-8")).hexdigest()[:32]
        assert not (pip_runner._pip_state(create=False) / f"{name}.lock").exists(), (
            f"the removal for account {user_key}, which has no tree, left that tree's lock's file in pip's folder")
        assert not tree.exists()
