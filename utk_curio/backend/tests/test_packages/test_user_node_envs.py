"""#332: under isolation, a library one user installs is theirs alone.

``pip_runner.install_python_deps`` runs ``sys.executable -m pip install``, and
the backend and the sandbox are launched from one interpreter - which is what
makes an install work at all, and what makes it global. #309 gated the
libraries route on that basis; this scopes the install instead, so the
question stops being instance-wide.

Only reachable under fork isolation (``CURIO_ISOLATION=fork``, which ``--deploy``
turns on): a forked child can be handed its own
``sys.path``, the warm in-process worker cannot. Every test here therefore says
which world it is in, because "unchanged without isolation" is half the
contract.
"""
from __future__ import annotations

import os
import stat
import subprocess
import threading

import pytest

from utk_curio.backend.app.packages.infrastructure import backend_runtime as rt
from utk_curio.backend.app.packages.application import libraries
from utk_curio.backend.app.packages.application import provisioning


class _Manifest:
    """The two attributes ``provision_python_deps`` reads."""

    def __init__(self, deps, backend=None, templates=()):
        self.python_deps = dict(deps)
        self.backend = backend
        self.templates = list(templates)


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setenv("CURIO_ISOLATION", "fork")


@pytest.fixture
def in_process(monkeypatch):
    monkeypatch.setenv("CURIO_ISOLATION", "off")


@pytest.fixture
def pip_calls(monkeypatch):
    """Record where pip was asked to install, without running it.

    ``conftest``'s autouse stub covers the host installer only - the --target
    ones are deliberately left real there so the overlay end-to-end test can
    use them - so this fixture stubs the target installer for the tests that
    would otherwise reach the network.
    """
    from utk_curio.backend.app.packages.infrastructure import pip_runner
    from utk_curio.backend.app.packages.infrastructure.pip_runner import InstallReport

    calls: list[tuple[str, dict, str | None]] = []

    def _to_target(deps, target_dir, **kw):
        calls.append(("target", dict(deps), str(target_dir)))
        # Materialise something so the tree exists, as a real pip run would.
        import pathlib
        for name in deps:
            pathlib.Path(target_dir, f"{name}.py").write_text("", encoding="utf-8")
        return InstallReport(installed=sorted(deps), skipped=[])

    def _to_host(deps):
        calls.append(("host", dict(deps), None))
        return InstallReport(installed=sorted(deps), skipped=[])

    monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _to_target)
    monkeypatch.setattr(pip_runner, "install_python_deps", _to_host)
    return calls


@pytest.fixture
def probe_says_missing(monkeypatch):
    """Every dep reads as absent, so the installer is always asked to work."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    monkeypatch.setattr(
        pip_runner, "import_failures_in",
        lambda deps, path, interpreter=None: {d: "not installed" for d in deps},
    )


@pytest.fixture
def launch_tree(monkeypatch, tmp_path):
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", "./.curio/data/")
    return tmp_path


#: How a library writes to its stdout as it imports: a banner it prints, or
#: a native part's printf, which writes to the descriptor itself.
_WRITING_AS_IT_IMPORTS = [
    pytest.param("print('a banner of the library')", id="it-prints"),
    pytest.param("import os; os.write(1, b'a banner of its native part')", id="it-writes-to-its-descriptor"),
]


def _a_library_in_the_tree(user_key: str, name: str, code: str) -> None:
    """The library *name* 1.0 in the account *user_key*'s tree, as pip puts
    one there, its module *code*."""
    _a_library_in(rt.make_user_node_overlay_dir(user_key), name, code)


def _a_library_in(tree, name: str, code: str) -> None:
    """The same in the folder *tree*."""
    info = tree / f"{name}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n", encoding="utf-8")
    (info / "top_level.txt").write_text(f"{name}\n", encoding="utf-8")
    (tree / f"{name}.py").write_text(f"{code}\n", encoding="utf-8")


class TestWhereTheDepsLand:

    def test_without_isolation_they_go_to_the_shared_interpreter(
        self, in_process, pip_calls, launch_tree,
    ):
        """The existing behaviour, unchanged - this is the local single-user
        case the feature was built for, and every Windows launch."""
        provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"humanize": ""}))

        assert [c[0] for c in pip_calls] == ["host"]

    def test_with_isolation_they_go_to_the_callers_own_tree(
        self, isolated, pip_calls, probe_says_missing, launch_tree,
    ):
        provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"humanize": ""}))

        assert [c[0] for c in pip_calls] == ["target"]
        assert str(rt.user_node_overlay_dir("7")) == pip_calls[0][2]

    def test_an_accounts_library_folder_is_made_0755_whatever_the_creation_mask(
        self, isolated, pip_calls, probe_says_missing, launch_tree,
    ):
        """The folder of an account's node libraries, and the folders that
        hold every account's, are made 0755 whatever the creation mask: every
        account's runs read them, and only the server writes them."""
        tree = rt.user_node_overlay_dir("7")
        assert not rt.node_overlays_dir().exists()

        previous = os.umask(0)
        try:
            provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"humanize": ""}))
        finally:
            os.umask(previous)

        modes = {
            str(folder.relative_to(launch_tree)): oct(stat.S_IMODE(folder.stat().st_mode))
            for folder in (tree.parent.parent, tree.parent, tree)
        }
        assert set(modes.values()) == {oct(0o755)}, modes

    def test_a_link_put_in_place_of_a_folder_it_made_before_its_mode_is_set_is_not_followed(
        self, launch_tree, tmp_path, monkeypatch,
    ):
        """A link put in place of the account's library folder once it is
        made, before its mode is set, is not followed: what the link leads to
        keeps its mode, and the folder is not handed back."""
        tree = rt.user_node_overlay_dir("7")
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        os.chmod(elsewhere, 0o700)
        real_mkdir = os.mkdir

        def made_then_swapped(path, mode=0o777, *, dir_fd=None):
            real_mkdir(path, mode, dir_fd=dir_fd)
            if os.fspath(path) == os.fspath(tree):
                os.rmdir(path)
                os.symlink(elsewhere, path)

        refused = None
        with monkeypatch.context() as patched:
            patched.setattr(os, "mkdir", made_then_swapped)
            try:
                rt.make_user_node_overlay_dir("7")
            except OSError as error:
                refused = error

        assert oct(stat.S_IMODE(elsewhere.stat().st_mode)) == oct(0o700), "the mode was set through the link"
        assert refused is not None, "a link in place of the folder it made was handed back as the folder"

    def test_two_users_get_two_trees(
        self, isolated, pip_calls, probe_says_missing, launch_tree,
    ):
        """The property the whole change exists for: what user 7 installed is
        not importable by user 8's nodes, and the reverse."""
        provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"humanize": ""}))
        provisioning.provision_python_deps("8", "ai.test.demo@1", _Manifest({"titlecase": ""}))

        seven, eight = rt.user_node_overlay_dir("7"), rt.user_node_overlay_dir("8")
        assert seven != eight
        assert (seven / "humanize.py").exists()
        assert not (seven / "titlecase.py").exists()
        assert (eight / "titlecase.py").exists()
        assert not (eight / "humanize.py").exists()

    def test_a_handler_only_package_is_untouched_by_isolation(
        self, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        """Handler deps are per-package state either way. Isolation moves where
        NODE code's environment is, and a backend-only package has none."""
        monkeypatch.setattr(
            rt, "build_overlay", lambda *a, **kw: {"libs": [], "bytes": 0},
        )
        monkeypatch.setattr(
            provisioning, "_overlay_import_failures", lambda *a, **kw: {},
        )
        manifest = _Manifest({"humanize": ""}, backend={"entry": "h.py"})

        provisioning.provision_python_deps("7", "ai.test.demo@1", manifest)

        assert pip_calls == []

    def test_where_node_code_runs_confined_no_handler_libraries_are_installed_or_checked(
        self, isolated, pip_calls, launch_tree, monkeypatch, node_code_runs_as,
    ):
        """Where node code runs confined, each account's as a system account
        of its own, a package's handlers never run, so the libraries only
        they import are neither installed nor checked."""
        built = []
        monkeypatch.setattr(
            rt, "build_overlay", lambda *a, **kw: built.append(a) or {"libs": [], "bytes": 0},
        )
        manifest = _Manifest({"humanize": ""}, backend={"entry": "h.py"})
        node_code_runs_as(4242)

        provisioning.provision_python_deps("7", "ai.test.demo@1", manifest)

        assert built == []
        assert pip_calls == []
        assert provisioning._declared_import_failures("7", "ai.test.demo@1", manifest) == {}


class TestIncremental:

    def test_adding_a_library_does_not_reinstall_the_others(
        self, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        """The user tree is the sum of everything they have installed, not
        derived state. Wiping it to add one library would re-run pip over their
        whole environment - and leave them with nothing if that run failed."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "import_failures_in",
            lambda deps, path, interpreter=None: (
                {d: "not installed" for d in deps if d == "titlecase"}
            ),
        )
        provisioning.provision_python_deps(
            "7", "ai.test.demo@1", _Manifest({"humanize": "", "titlecase": ""}),
        )

        assert [c[0] for c in pip_calls] == ["target"]
        assert sorted(pip_calls[0][1]) == ["titlecase"], "humanize was already there"

    def test_nothing_missing_means_no_pip_at_all(
        self, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "import_failures_in",
            lambda deps, path, interpreter=None: {},
        )
        provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"humanize": ""}))

        assert pip_calls == []

    def test_a_check_that_cannot_run_hands_pip_every_library(
        self, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        """The check before the install cannot run, as when the way to its
        folder is refused: pip is handed every library, and leaves out itself
        what the tree or the image holds. Read as no failure, the install
        installed nothing and reported nothing."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        def _refused(deps, path, interpreter=None):
            raise pip_runner.PipInstallError(
                "pip's own folder could not be made: the folder .curio can be written by every account",
            )

        monkeypatch.setattr(pip_runner, "import_failures_in", _refused)
        outcome = provisioning.provision_python_deps(
            "7", "ai.test.demo@1", _Manifest({"humanize": "", "titlecase": ""}),
        )

        assert [c[0] for c in pip_calls] == ["target"]
        assert sorted(pip_calls[0][1]) == ["humanize", "titlecase"]
        assert outcome.installed == ["humanize", "titlecase"]

    @pytest.mark.parametrize("failure", [
        pytest.param(OSError("the check's interpreter could not be started"), id="it-cannot-start"),
        pytest.param(subprocess.TimeoutExpired(["python", "-c"], 60), id="it-does-not-end-in-time"),
        pytest.param(subprocess.CompletedProcess(
            ["python", "-c"], 126, "",
            "Curio did not start the command: it could not set its limit RLIMIT_NPROC to 1024 "
            "(Operation not permitted)\n",
        ), id="it-is-refused-before-it-runs"),
    ])
    def test_a_check_whose_probe_cannot_start_hands_pip_every_library(
        self, isolated, pip_calls, launch_tree, monkeypatch, failure,
    ):
        """The probe of the check before the install cannot start, does not
        end in its time, or is refused before it runs and so gives no
        answer, as where the helper that starts it as the account cannot set
        its limits (exit 126, one line on stderr): pip is handed every
        library, as when the check raises. Read as no failure, the install
        installed nothing."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        def _cannot_run(*args, **kwargs):
            if isinstance(failure, BaseException):
                raise failure
            return failure

        monkeypatch.setattr(pip_runner.subprocess, "run", _cannot_run)
        outcome = provisioning.provision_python_deps(
            "7", "ai.test.demo@1", _Manifest({"humanize": "", "titlecase": ""}),
        )

        assert [c[0] for c in pip_calls] == ["target"]
        assert sorted(pip_calls[0][1]) == ["humanize", "titlecase"]
        assert outcome.installed == ["humanize", "titlecase"]

    def test_a_check_whose_probe_answers_that_every_library_imports_runs_no_pip(
        self, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        """The probe of the check before an install, where the check must
        answer (``pip_runner.checks_must_answer``), runs to its end and
        answers ``{}``: every library imports from the tree or the image, so
        pip is never asked, and the check after it names nothing."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner.subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, 0, "{}", ""),
        )
        outcome = provisioning.provision_python_deps(
            "7", "ai.test.demo@1", _Manifest({"humanize": "", "titlecase": ""}),
        )

        assert pip_calls == [], f"libraries that import were handed to pip: {pip_calls}"
        assert outcome.import_errors == {}

    @pytest.mark.parametrize("writes", _WRITING_AS_IT_IMPORTS)
    def test_a_library_that_writes_as_it_imports_and_imports_is_not_handed_to_pip(
        self, isolated, pip_calls, launch_tree, writes,
    ):
        """A library in the account's tree that writes to its stdout as it
        imports, and imports: the real probe of the check before an install
        answers that nothing is missing, so pip is never asked, and the check
        after it names nothing. Read as no answer, it was handed to pip."""
        _a_library_in_the_tree("7", "printlib", writes)

        outcome = provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"printlib": ""}))

        assert pip_calls == [], f"a library that imports was handed to pip: {pip_calls}"
        assert outcome.import_errors == {}

    @pytest.mark.parametrize("writes", _WRITING_AS_IT_IMPORTS)
    def test_a_library_that_writes_as_it_imports_then_fails_is_named_after_an_install(
        self, isolated, launch_tree, monkeypatch, writes,
    ):
        """A library in the account's tree that writes to its stdout as it
        imports, then fails to import: the real probe of the check after the
        install names its import error. pip, which installs nothing here,
        leaves the tree's copy as pip does where its metadata meets the
        range. Read as no answer, the install read as fine."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.app.packages.infrastructure.pip_runner import InstallReport

        monkeypatch.setattr(
            pip_runner, "install_python_deps_to_target",
            lambda deps, target_dir, **kwargs: InstallReport(installed=[], skipped=sorted(deps)),
        )
        _a_library_in_the_tree("7", "brokenprint", f"{writes}; raise ImportError('its native part did not load')")

        outcome = provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"brokenprint": ""}))

        assert outcome.import_errors == {"brokenprint": "ImportError: its native part did not load"}, (
            f"the install read as fine for a library that does not import: {outcome.import_errors}")


class TestTheImagesLibrariesWinInAnAccountsTree:
    """The account's tree is in front of the image's libraries, which win
    wherever they meet a package's range: an add puts into the tree only what
    neither holds at a version the package, and what it needs, accept. Real
    pip, offline (``_support/front_of_the_image.py``)."""

    def test_an_add_puts_no_torch_in_the_tree_for_a_library_needing_one_the_images_meets(
        self, isolated, launch_tree, tmp_path, monkeypatch,
    ):
        """``pip --target`` ignores what the image holds, so a library the
        image lacks brought every library it needs into the account's tree:
        one that needs ``torch>=2.6`` gave the account a torch of its own,
        in front of the image's CUDA torch."""
        from utk_curio.backend.tests._support.front_of_the_image import (
            NEEDS_TORCH, held, offline_pip, the_images_torch,
        )

        image_torch = the_images_torch()
        offline_pip(monkeypatch, tmp_path / "wheelhouse")

        provisioning.provision_python_deps(
            "7", "ai.test.needs-torch@1", _Manifest({NEEDS_TORCH.dist: f"=={NEEDS_TORCH.version}"}),
        )

        tree = held(rt.user_node_overlay_dir("7"))
        assert "torch" not in tree, (
            f"the add put torch {tree.get('torch')} into account 7's tree, in front of the image's {image_torch}")
        assert tree == {NEEDS_TORCH.dist: NEEDS_TORCH.version}, tree

    def test_an_add_puts_the_packages_torch_in_the_tree_where_the_images_is_outside_its_range(
        self, isolated, launch_tree, tmp_path, monkeypatch,
    ):
        """The import probe only asks whether a library imports, so an add
        left out a library the image holds at a version the package does not
        accept, and its nodes then ran the image's."""
        from utk_curio.backend.tests._support.front_of_the_image import (
            OTHER_TORCH, held, offline_pip, the_images_torch,
        )

        image_torch = the_images_torch()
        offline_pip(monkeypatch, tmp_path / "wheelhouse")

        provisioning.provision_python_deps(
            "7", "ai.test.next-torch@1", _Manifest({"torch": f">={OTHER_TORCH.version}"}),
        )

        tree = held(rt.user_node_overlay_dir("7"))
        assert tree.get("torch") == OTHER_TORCH.version, (
            f"the add left torch>={OTHER_TORCH.version} out of account 7's tree, which holds {tree}: "
            f"its nodes import the image's {image_torch}, which the package does not accept")

    def test_an_add_takes_out_a_torch_of_the_tree_its_range_misses_where_the_images_meets_it(
        self, isolated, launch_tree, tmp_path, monkeypatch,
    ):
        """An earlier add can have put into the tree a torch a new package's
        range does not accept, in front of the image's, which it does: the
        add takes the tree's copy out, and its nodes import the image's."""
        from utk_curio.backend.tests._support.front_of_the_image import held, offline_pip, the_images_torch
        from utk_curio.backend.tests._support.offline_wheels import WheelLibrary, unpack_wheel

        image_torch = the_images_torch()
        offline_pip(monkeypatch, tmp_path / "wheelhouse")
        tree = rt.user_node_overlay_dir("7")
        unpack_wheel(WheelLibrary(dist="torch", version="2.0.0", module="curio_old_torch", message="old"), tree)
        assert held(tree) == {"torch": "2.0.0"}

        provisioning.provision_python_deps("7", "ai.test.torch@1", _Manifest({"torch": ">=2.6"}))

        left = held(tree)
        assert "torch" not in left, (
            f"account 7's tree still holds torch {left.get('torch')}, which torch>=2.6 does not accept, "
            f"in front of the image's {image_torch}, which it does")


class TestTheProbeAsksTheRightInterpreter:

    def test_a_node_overlay_is_not_probed_through_the_handler_pin(
        self, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        """``CURIO_BACKEND_SANDBOX_PYTHON`` pins the interpreter package-backend
        WORKERS run under. The sandbox that imports a node overlay is started
        with the backend's own interpreter, so following that pin here would
        answer for one that never imports this tree."""
        import sys

        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setenv("CURIO_BACKEND_SANDBOX_PYTHON", "/nonexistent/python")
        seen: list[str | None] = []

        def _probe(deps, path, interpreter=None):
            seen.append(interpreter)
            return {d: "not installed" for d in deps}

        monkeypatch.setattr(pip_runner, "import_failures_in", _probe)
        provisioning.provision_python_deps("7", "ai.test.demo@1", _Manifest({"humanize": ""}))

        assert seen and all(i == sys.executable for i in seen)
        assert rt.sandbox_interpreter() == "/nonexistent/python", "the pin is real"


class TestTheLibrariesDialog:
    """``POST /api/packages/libraries`` is how a user actually installs one, and
    it does not go through ``provision_python_deps`` - it reaches pip itself. So
    it needs the same routing, proved separately."""

    def _auth(self, token):
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def test_without_isolation_it_installs_into_the_shared_interpreter(
        self, client, user_and_token, in_process, pip_calls, launch_tree,
    ):
        _, token = user_and_token
        resp = client.post(
            "/api/packages/libraries",
            json={"kind": "python", "spec": "humanize"},
            headers=self._auth(token),
        )

        assert resp.status_code == 201, resp.get_data(as_text=True)
        assert [c[0] for c in pip_calls] == ["host"]

    def test_with_isolation_it_installs_into_the_callers_own_tree(
        self, client, user_and_token, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "import_failures_in",
            lambda deps, path, interpreter=None: {},
        )
        user, token = user_and_token
        resp = client.post(
            "/api/packages/libraries",
            json={"kind": "python", "spec": "humanize"},
            headers=self._auth(token),
        )

        assert resp.status_code == 201, resp.get_data(as_text=True)
        assert [c[0] for c in pip_calls] == ["target"]
        assert str(user.id) in pip_calls[0][2]

    def test_without_isolation_removing_a_library_curio_did_not_install_uninstalls_nothing(
        self, client, user_and_token, in_process, uninstall_calls, launch_tree,
    ):
        """One interpreter, the server's, which every account's nodes import
        from: the image's torch is in it from the start. Adding torch in
        Installed libraries finds it already installed, and its Remove ran
        ``pip uninstall torch`` on the server's interpreter, taking the
        image's torch from every account. It now uninstalls only what this
        server's pip installed, as a package's removal does."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        assert pip_runner.is_satisfied("torch", ""), "the image's torch is not in this interpreter"
        assert pip_runner.installed_here(["torch"]) == [], "this server's pip installed torch"
        _, token = user_and_token
        added = client.post("/api/packages/libraries", json={"kind": "python", "spec": "torch"},
                            headers=self._auth(token))
        assert added.status_code == 201, added.get_data(as_text=True)

        removed = client.delete("/api/packages/libraries/python/torch", headers=self._auth(token))

        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert removed.get_json()["standalone"]["python"] == []
        assert uninstall_calls == [], f"the dialog uninstalled what Curio never installed: {uninstall_calls}"

    def test_without_isolation_removing_a_library_this_server_installed_for_it_uninstalls_it(
        self, client, user_and_token, in_process, pip_that_installs, uninstall_calls, launch_tree,
    ):
        """A library the dialog's own pip run brought into the interpreter,
        which nothing else asks for, leaves with its Remove."""
        _, token = user_and_token
        added = client.post("/api/packages/libraries", json={"kind": "python", "spec": "curio-dialog-probe"},
                            headers=self._auth(token))
        assert added.status_code == 201, added.get_data(as_text=True)
        assert "curio-dialog-probe" in pip_that_installs, "the add never ran pip"

        removed = client.delete("/api/packages/libraries/python/curio-dialog-probe", headers=self._auth(token))

        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert uninstall_calls == [("host", ["curio-dialog-probe"], None)]

    def test_the_import_probe_asks_the_environment_it_installed_into(
        self, client, user_and_token, isolated, pip_calls, launch_tree, monkeypatch,
    ):
        """Asking the host about a library that went into the user's tree would
        report a perfectly good install as broken."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        monkeypatch.setattr(
            pip_runner, "import_failures",
            lambda deps: {d: "No module named it" for d in deps},
        )
        monkeypatch.setattr(
            pip_runner, "import_failures_in",
            lambda deps, path, interpreter=None: {},
        )
        _, token = user_and_token
        resp = client.post(
            "/api/packages/libraries",
            json={"kind": "python", "spec": "humanize"},
            headers=self._auth(token),
        )

        assert resp.get_json()["importError"] is None


def _no_folder_can_be_made_for_an_accounts_libraries() -> None:
    """A file where the folder that holds every account's library folder
    belongs (``exec-overlays/users``): no account's library folder can be
    made (``backend_runtime.make_user_node_overlay_dir``)."""
    rt.node_overlays_dir().mkdir(parents=True, exist_ok=True)
    (rt.node_overlays_dir() / "users").write_text("not a folder", encoding="utf-8")


class TestALibraryFolderThatCannotBeMade:
    """Under isolation, an account's library folder that cannot be made fails
    the install as pip failing does, ``PipInstallError``, and each caller
    here answers as it does for a failed pip run: the catalog's add and a
    build's apply take back what they did, the libraries dialog answers 502,
    and an upload keeps the package's files and reports it as
    ``dependencyError`` (``provisioning.provision_declared_deps``)."""

    def test_a_store_install_takes_back_its_copy(
        self, isolated, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """A package from the catalog whose libraries go to the account's
        folder: its add fails as one whose dependencies failed, and its copy
        in the store is taken back."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories.store import package_dir

        dir_name = _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest_dict(
            "ai.test.no-library-folder", python_deps={"humanize": ""}))
        _no_folder_can_be_made_for_an_accounts_libraries()

        with pytest.raises(PackageServiceError, match="its dependencies failed"):
            store_install.install_to_store("7", dir_name)

        assert not package_dir("7", dir_name).exists(), "the package's copy stayed in the store"
        assert pip_calls == []

    def test_the_libraries_dialog_answers_as_for_a_failed_install(
        self, client, user_and_token, isolated, pip_calls, launch_tree,
    ):
        """``POST /api/packages/libraries``: 502 naming pip, as for a failed
        install, with nothing installed and the library not on the account's
        list."""
        user_key, token = _the_account_of(user_and_token)
        _no_folder_can_be_made_for_an_accounts_libraries()

        resp = client.post(
            "/api/packages/libraries",
            json={"kind": "python", "spec": "humanize"},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )

        assert resp.status_code == 502, resp.get_data(as_text=True)
        assert resp.get_json()["error"].startswith("pip install failed: "), resp.get_json()
        assert pip_calls == []
        assert libraries.list_standalone(user_key)["python"] == []

    def test_a_builds_apply_takes_back_its_install(
        self, isolated, pip_calls, tmp_curio, launch_tree, manifest_dict,
    ):
        """An Apply of a build whose libraries go to the account's folder:
        502, the prior state restored (``promotion._compensate``), and the
        build's package out of the store."""
        from utk_curio.backend.app.packages.builder.promotion import load_journal
        from utk_curio.backend.app.packages.repositories.store import package_dir

        _no_folder_can_be_made_for_an_accounts_libraries()

        refused, digest = _a_failed_apply(manifest_dict)

        assert refused.status == 502, refused
        assert "restored: the folder of this account's libraries could not be made: " in str(refused), refused
        assert load_journal("guest", digest)["status"] == "rolled-back"
        assert not package_dir("guest", "ai.test.demo@1").exists(), "the applied build stayed in the store"
        assert pip_calls == []

    def test_an_upload_keeps_the_package_and_reports_it(
        self, client, user_and_token, isolated, pip_calls, launch_tree, monkeypatch, make_archive, manifest_dict,
    ):
        """``POST /api/packages/upload`` of a package whose libraries go to
        the account's folder: 201, the package's files kept in the store, and
        the failure reported as ``dependencyError``."""
        import io

        from utk_curio.backend.app.packages.repositories.store import package_dir

        _no_import_probe(monkeypatch)
        user_key, token = _the_account_of(user_and_token)
        archive = make_archive(manifest=manifest_dict("ai.test.no-library-folder", python_deps={"humanize": ""}))
        _no_folder_can_be_made_for_an_accounts_libraries()

        resp = client.post(
            "/api/packages/upload",
            data={"file": (io.BytesIO(archive), "ai.test.no-library-folder.curio.zip")},
            headers={"Authorization": f"Bearer {token}"},
            content_type="multipart/form-data",
        )

        assert resp.status_code == 201, resp.get_data(as_text=True)
        assert resp.get_json()["dependencyError"].startswith(
            "the folder of this account's libraries could not be made: "), resp.get_json()
        assert package_dir(user_key, "ai.test.no-library-folder@1").is_dir(), "the upload took its package's files back"
        assert pip_calls == []


def _a_failed_apply(manifest_dict):
    """A build of ``ai.test.demo@1`` that declares humanize, staged and
    applied for the guest: the ``PromotionError`` its Apply raises, and the
    build's digest."""
    from utk_curio.backend.app.packages.builder.promotion import PromotionError, promote
    from utk_curio.backend.tests.test_packages.test_build_promotion import _stage_build

    digest = _stage_build(manifest_dict, python_deps={"humanize": "*"})
    with pytest.raises(PromotionError) as refused:
        promote("guest", target="ai.test.demo@1", artifact_digest=digest)
    return refused.value, digest


def _no_lock_can_be_taken_on_an_accounts_libraries(user_key: str):
    """A folder where the lock's file of the account *user_key*'s library
    folder belongs, in pip's own folder (``pip_runner._pip_state``): its
    lock's open (``file_locks.interprocess_lock``) meets EISDIR, so the lock
    pip's runs into that folder take (``pip_runner.holding_tree``) cannot be
    taken. The locks of pip's other folders are taken as before. Returns
    that folder: once it is removed, the lock is taken again."""
    import hashlib

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    tree = rt.make_user_node_overlay_dir(user_key)
    name = hashlib.sha256(str(tree.resolve()).encode("utf-8")).hexdigest()[:32]
    folder = pip_runner._pip_state() / f"{name}.lock"
    folder.mkdir()
    return folder


def _no_lock_can_be_taken_on_this_interpreters_libraries():
    """A folder where the lock's file of this interpreter belongs, in pip's
    own folder (``pip_runner._pip_state``), in place of the file a pip run
    into it left there: its lock's open (``file_locks.interprocess_lock``)
    meets EISDIR, so the lock pip's runs into this interpreter take
    (``pip_runner.holding_the_interpreter``) cannot be taken. Returns that
    folder: once it is removed, the lock is taken again."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    folder = pip_runner._pip_state() / "interpreter.lock"
    folder.unlink(missing_ok=True)
    folder.mkdir()
    return folder


class TestALibraryFolderWhoseLockCannotBeTaken:
    """Under isolation, an account's library folder whose lock cannot be
    taken fails the install as pip failing does, ``PipInstallError``
    (``provisioning.holding_the_tree``): the catalog's add takes back its
    copy, a repair of a package the store holds answers 502, a build's apply
    takes back what it did, and the libraries dialog answers 502."""

    def test_a_store_install_takes_back_the_copy_it_made(
        self, isolated, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """A package from the catalog whose libraries go to the account's
        folder: its add fails as one whose dependencies failed, and its copy
        in the store is taken back."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories.store import package_dir

        dir_name = _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest_dict(
            "ai.test.no-library-lock", python_deps={"humanize": ""}))
        _no_lock_can_be_taken_on_an_accounts_libraries("7")

        with pytest.raises(PackageServiceError, match="its dependencies failed: the folder of this account's "
                                                      "libraries could not be locked: "):
            store_install.install_to_store("7", dir_name)

        assert not package_dir("7", dir_name).exists(), "the package's copy stayed in the store"
        assert pip_calls == []

    def test_a_repair_of_a_package_the_store_holds_answers_502(
        self, isolated, pip_calls, tmp_curio, launch_tree, install_package, manifest_dict,
    ):
        """``store_install.install_to_store`` of a package the store holds
        already installs its libraries again: 502 naming pip, and the package
        stays in the store."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories.store import package_dir

        dir_name = install_package("7", manifest_dict(
            "ai.test.no-library-lock", python_deps={"humanize": ""})).manifest.dir_name
        _no_lock_can_be_taken_on_an_accounts_libraries("7")

        with pytest.raises(PackageServiceError, match="pip install failed: the folder of this account's "
                                                      "libraries could not be locked: ") as refused:
            store_install.install_to_store("7", dir_name)

        assert refused.value.status == 502
        assert package_dir("7", dir_name).is_dir(), "the repair took the package out of the store"
        assert pip_calls == []

    def test_a_builds_apply_takes_back_the_install_it_made(
        self, isolated, pip_calls, tmp_curio, launch_tree, manifest_dict,
    ):
        """An Apply of a build whose libraries go to the account's folder:
        502, the prior state restored (``promotion._compensate``), and the
        build's package out of the store."""
        from utk_curio.backend.app.packages.builder.promotion import load_journal
        from utk_curio.backend.app.packages.repositories.store import package_dir

        _no_lock_can_be_taken_on_an_accounts_libraries("guest")

        refused, digest = _a_failed_apply(manifest_dict)

        assert refused.status == 502, refused
        assert "restored: the folder of this account's libraries could not be locked: " in str(refused), refused
        assert load_journal("guest", digest)["status"] == "rolled-back"
        assert not package_dir("guest", "ai.test.demo@1").exists(), "the applied build stayed in the store"
        assert pip_calls == []

    def test_the_libraries_dialog_answers_502(
        self, client, user_and_token, isolated, launch_tree, monkeypatch,
    ):
        """``POST /api/packages/libraries``: 502 naming pip, as for a failed
        install; pip installs no library, and the library is not on the
        account's list. pip's own install into the folder is the real one,
        which takes the folder's lock too; only what it would install is
        stood in for."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        installs: list = []
        monkeypatch.setattr(
            pip_runner, "_install_in_front",
            lambda deps, target_dir, on_line=None: installs.append(dict(deps)) or pip_runner.InstallReport(
                installed=sorted(deps), skipped=[]),
        )
        user_key, token = _the_account_of(user_and_token)
        _no_lock_can_be_taken_on_an_accounts_libraries(user_key)

        resp = client.post(
            "/api/packages/libraries",
            json={"kind": "python", "spec": "humanize"},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )

        assert resp.status_code == 502, resp.get_data(as_text=True)
        assert resp.get_json()["error"].startswith(
            "pip install failed: the folder of this account's libraries could not be locked: "), resp.get_json()
        assert installs == []
        assert libraries.list_standalone(user_key)["python"] == []


def _no_lock_can_be_taken_on_a_packages_overlay(user_key: str, dir_name: str):
    """A folder where the lock's file of the dependency overlay of the
    account *user_key*'s package *dir_name* belongs, in pip's own folder
    (``pip_runner._pip_state``): its lock's open
    (``file_locks.interprocess_lock``) meets EISDIR, so the lock a build of
    the overlay takes (``backend_runtime.build_overlay``) cannot be taken.
    The locks of pip's other folders are taken as before. A lock's file an
    earlier build left there goes first. Returns that folder: once it is
    removed, the lock is taken again."""
    import hashlib

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    overlay = rt.overlay_dir_for(user_key, dir_name)
    name = hashlib.sha256(str(overlay.resolve()).encode("utf-8")).hexdigest()[:32]
    folder = pip_runner._pip_state() / f"{name}.lock"
    folder.unlink(missing_ok=True)
    folder.mkdir()
    return folder


class TestAnOverlayWhoseLockCannotBeTaken:
    """A package's dependency overlay whose lock cannot be taken fails its
    build as pip failing does, ``PipInstallError``
    (``backend_runtime.build_overlay``): the catalog's add of a package with
    a backend part takes back its copy, with the pin of its entry and its
    seed record. A removal of a package takes that lock before it changes
    the package (``backend_runtime.holding_the_overlay``): Remove from
    account answers 503, a prune leaves the package out, and the take-off of
    a guest package answers it as not taken off, each with the package and
    its library as they were, for a later removal to take."""

    def test_a_store_install_takes_back_the_copy_it_made(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """A package from the catalog with a backend part, whose handlers'
        libraries go to its overlay: its add fails as one whose dependencies
        failed, its copy in the store is taken back, and pip installs
        nothing."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories.store import package_dir

        manifest = manifest_dict("ai.test.no-overlay-lock", python_deps={"humanize": ""})
        manifest["permissions"] = ["server-code"]
        manifest["backend"] = {"entry": "backend/handler.py",
                               "handlers": [{"name": "word-count", "timeoutClass": "quick"}]}
        dir_name = _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest, extra_files={
            "backend/handler.py": b"def _count(payload):\n    return {}\nHANDLERS = {'word-count': _count}\n",
        })
        _no_lock_can_be_taken_on_a_packages_overlay("7", dir_name)

        with pytest.raises(PackageServiceError, match="its dependencies failed: the folder of this package's "
                                                      "dependency overlay could not be locked: "):
            store_install.install_to_store("7", dir_name)

        assert not package_dir("7", dir_name).exists(), "the package's copy stayed in the store"
        assert pip_calls == []

    def test_a_store_installs_take_back_takes_the_pin_and_the_seed_record_too(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """The same add, with a data folder of the package's handlers there
        from before: its take-back also takes that folder, the pin of the
        package's entry and its seed record, which its install recorded,
        though the overlay's lock still cannot be taken
        (``backend_runtime.remove_backend_residue``)."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories import seed_state

        manifest = manifest_dict("ai.test.no-overlay-lock", python_deps={"humanize": ""})
        manifest["permissions"] = ["server-code"]
        manifest["backend"] = {"entry": "backend/handler.py",
                               "handlers": [{"name": "word-count", "timeoutClass": "quick"}]}
        dir_name = _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest, extra_files={
            "backend/handler.py": b"def _count(payload):\n    return {}\nHANDLERS = {'word-count': _count}\n",
        })
        data = rt._data_dir("7", dir_name)
        data.mkdir(parents=True)
        (data / "kept.json").write_text("{}\n", encoding="utf-8")
        _no_lock_can_be_taken_on_a_packages_overlay("7", dir_name)

        with pytest.raises(PackageServiceError, match="its dependencies failed: "):
            store_install.install_to_store("7", dir_name)

        assert rt.pinned_entry_digest("7", dir_name) is None, "the take-back left the pin of the package's entry"
        assert not data.exists(), "the take-back left the package's data folder"
        assert dir_name not in seed_state.load("7"), "the take-back left the package's seed record"

    def test_remove_from_account_answers_503_and_its_retry_takes_the_package_and_its_library(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        """Without isolation, a package whose library Curio's pip installed
        for it alone: Remove from account answers 503, saying why, and the
        package and its library stay. Once the lock can be taken, Remove from
        account answers 204, and the library leaves with the package, as on a
        removal that takes the lock at once
        (``TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor``)."""
        from utk_curio.backend.app.packages.repositories.store import package_dir

        remove_from_account = TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor._remove_from_account
        user_key, bearer = _the_account_of(user_and_token)
        manifest = install_package(user_key, manifest_dict(
            "ai.test.tidy", python_deps={"curio-prune-probe": ">=1.0"})).manifest
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"
        lock = _no_lock_can_be_taken_on_a_packages_overlay(user_key, manifest.dir_name)

        refused = remove_from_account(client, bearer, manifest.dir_name)

        assert refused.status_code == 503, refused.get_data(as_text=True)
        assert refused.get_json()["error"].startswith(
            f"{manifest.dir_name} was not removed: the folder of its dependency overlay could not be locked: "
        ), refused.get_json()
        assert package_dir(user_key, manifest.dir_name).is_dir(), "the refused removal took the package's copy"
        assert uninstall_calls == []

        lock.rmdir()
        removed = remove_from_account(client, bearer, manifest.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        assert not package_dir(user_key, manifest.dir_name).exists()
        assert uninstall_calls == [("host", ["curio-prune-probe"], None)], (
            f"Remove from account took {manifest.dir_name} out on its retry and left the library Curio's pip "
            f"installed for it alone: {uninstall_calls}")

    def test_a_prune_leaves_the_package_whole_for_a_later_removal(
        self, in_process, launch_tree, a_dataflow_using, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        """Without isolation, Remove from project of the last dataflow of a
        package the account's defaults also name: the prune leaves the
        package out, and its copy, its defaults entry and its library stay;
        Remove from account then takes the three."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.app.packages.repositories import defaults as defaults_io
        from utk_curio.backend.app.packages.repositories.store import package_dir

        remove_from_account = TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor._remove_from_account
        user_key, project_id, manifest = a_dataflow_using("ai.test.tidy", {"curio-prune-probe": ">=1.0"})
        defaults_io.add_to_defaults(user_key, manifest.dir_name)
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"
        lock = _no_lock_can_be_taken_on_a_packages_overlay(user_key, manifest.dir_name)

        result = packages_service.uninstall_from_project(user_key, project_id, manifest.dir_name)

        assert result["pruned"] == [], result
        assert result["removedFromDefaults"] == [], result
        assert package_dir(user_key, manifest.dir_name).is_dir(), "the prune took the package's copy"
        assert manifest.dir_name in defaults_io.load_defaults(user_key)
        assert uninstall_calls == []

        lock.rmdir()
        _, bearer = _the_account_of(user_and_token)
        removed = remove_from_account(client, bearer, manifest.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        assert not package_dir(user_key, manifest.dir_name).exists()
        assert manifest.dir_name not in defaults_io.load_defaults(user_key)
        assert uninstall_calls == [("host", ["curio-prune-probe"], None)]

    def test_a_guest_packages_take_off_keeps_it_for_a_later_start(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
    ):
        """Without isolation, a package ``--guest-packages`` no longer names,
        whose library Curio's pip installed for it alone: the start's
        take-off keeps its copy and its library, and answers it as not taken
        off (``guest_packages._take_off``), which ``add_guest_packages`` keeps
        in the record for a later start. That start's take-off takes both."""
        from utk_curio.backend.app.packages.application import guest_packages
        from utk_curio.backend.app.packages.repositories import guest_record
        from utk_curio.backend.app.packages.repositories.store import package_dir

        manifest = install_package("guest", manifest_dict(
            "ai.test.guest-tidy", python_deps={"curio-prune-probe": ">=1.0"})).manifest
        provisioning.provision_python_deps("guest", manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"
        lock = _no_lock_can_be_taken_on_a_packages_overlay("guest", manifest.dir_name)
        gone = {manifest.dir_name: guest_record.GivenPackage(store=True)}

        left = guest_packages._take_off("guest", gone)

        assert left == gone
        assert package_dir("guest", manifest.dir_name).is_dir(), "the take-off took the package's copy"
        assert uninstall_calls == []

        lock.rmdir()
        left = guest_packages._take_off("guest", gone)

        assert left == {}
        assert not package_dir("guest", manifest.dir_name).exists()
        assert uninstall_calls == [("host", ["curio-prune-probe"], None)]


class TestAnOverlayFolderThatCannotBeMade:
    """A file where a package's dependency overlay belongs fails the
    overlay's build as pip failing does, ``PipInstallError``
    (``backend_runtime.build_overlay``): the catalog's add of a package with
    a backend part takes back its copy."""

    def test_a_store_install_takes_back_the_copy_it_made(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """Its add fails as one whose dependencies failed, saying why, its
        copy in the store is taken back, and pip is not run."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories.store import package_dir

        manifest = manifest_dict("ai.test.no-overlay-folder", python_deps={"humanize": ""})
        manifest["permissions"] = ["server-code"]
        manifest["backend"] = {"entry": "backend/handler.py",
                               "handlers": [{"name": "word-count", "timeoutClass": "quick"}]}
        dir_name = _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest, extra_files={
            "backend/handler.py": b"def _count(payload):\n    return {}\nHANDLERS = {'word-count': _count}\n",
        })
        overlay = rt.overlay_dir_for("7", dir_name)
        overlay.parent.mkdir(parents=True)
        overlay.write_text("not a folder\n", encoding="utf-8")

        with pytest.raises(PackageServiceError, match="its dependencies failed: the folder of this package's "
                                                      "dependency overlay could not be made: "):
            store_install.install_to_store("7", dir_name)

        assert not package_dir("7", dir_name).exists(), "the package's copy stayed in the store"
        assert pip_calls == []


class TestARemovalWhoseLibrariesCannotBeLocked:
    """A removal holds where node code imports the libraries it takes back
    from, this interpreter or the account's own folder, from before the
    package or the library leaves (``libraries.holding_for_a_take_back``).
    When that lock cannot be taken, Remove from account and a library's
    Remove in Installed libraries answer 503, a prune leaves the package
    out, and the take-off of a guest package answers it as not taken off,
    each with the package or the library where it was, for a later removal,
    which takes back the library."""

    def test_without_isolation_remove_from_account_answers_503_and_its_retry_takes_the_package_and_its_library(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        """A package whose library Curio's pip installed for it alone, with a
        folder where the lock's file of this interpreter belongs: Remove from
        account answers 503, saying why, and the package and its library
        stay. Once the lock can be taken, Remove from account answers 204,
        and the library leaves with the package."""
        from utk_curio.backend.app.packages.repositories.store import package_dir

        remove_from_account = TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor._remove_from_account
        user_key, bearer = _the_account_of(user_and_token)
        manifest = install_package(user_key, manifest_dict(
            "ai.test.tidy", python_deps={"curio-prune-probe": ">=1.0"})).manifest
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"
        lock = _no_lock_can_be_taken_on_this_interpreters_libraries()

        refused = remove_from_account(client, bearer, manifest.dir_name)

        assert refused.status_code == 503, refused.get_data(as_text=True)
        assert refused.get_json()["error"].startswith(
            f"{manifest.dir_name} was not removed: this interpreter's libraries could not be locked: "
        ), refused.get_json()
        assert package_dir(user_key, manifest.dir_name).is_dir(), "the refused removal took the package's copy"
        assert uninstall_calls == []

        lock.rmdir()
        removed = remove_from_account(client, bearer, manifest.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        assert not package_dir(user_key, manifest.dir_name).exists()
        assert uninstall_calls == [("host", ["curio-prune-probe"], None)], (
            f"Remove from account took {manifest.dir_name} out on its retry and left the library Curio's pip "
            f"installed for it alone: {uninstall_calls}")

    def test_under_isolation_remove_from_account_answers_503_and_its_retry_takes_the_package_and_its_library(
        self, isolated, launch_tree, install_package, manifest_dict, uninstall_calls, client, user_and_token,
    ):
        """A package whose library goes to the account's own folder, with a
        folder where the lock's file of that folder belongs: Remove from
        account answers 503, saying why, and the package stays. Once the lock
        can be taken, Remove from account answers 204, and the library leaves
        the account's folder with the package."""
        from utk_curio.backend.app.packages.repositories.store import package_dir

        remove_from_account = TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor._remove_from_account
        user_key, bearer = _the_account_of(user_and_token)
        manifest = install_package(user_key, manifest_dict("ai.test.tidy", python_deps={"humanize": ""})).manifest
        lock = _no_lock_can_be_taken_on_an_accounts_libraries(user_key)

        refused = remove_from_account(client, bearer, manifest.dir_name)

        assert refused.status_code == 503, refused.get_data(as_text=True)
        assert refused.get_json()["error"].startswith(
            f"{manifest.dir_name} was not removed: the folder of this account's libraries could not be locked: "
        ), refused.get_json()
        assert package_dir(user_key, manifest.dir_name).is_dir(), "the refused removal took the package's copy"
        assert uninstall_calls == []

        lock.rmdir()
        removed = remove_from_account(client, bearer, manifest.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        assert not package_dir(user_key, manifest.dir_name).exists()
        assert uninstall_calls == [("target", ["humanize"], str(rt.user_node_overlay_dir(user_key)))], (
            f"Remove from account took {manifest.dir_name} out on its retry and left its library in the "
            f"account's own folder: {uninstall_calls}")

    def test_installed_libraries_remove_answers_503_and_its_retry_takes_the_library_back(
        self, in_process, launch_tree, pip_that_installs, uninstall_calls, client, user_and_token,
    ):
        """Without isolation, a library the dialog's own pip run brought into
        this interpreter, with a folder where the lock's file of this
        interpreter belongs: its Remove answers 503, saying why, and the
        library stays on the account's list. Once the lock can be taken, its
        Remove answers 200, and the library leaves the list and this
        interpreter."""
        user_key, bearer = _the_account_of(user_and_token)
        auth = {"Authorization": f"Bearer {bearer}"}
        added = client.post("/api/packages/libraries", json={"kind": "python", "spec": "curio-dialog-probe"},
                            headers=auth)
        assert added.status_code == 201, added.get_data(as_text=True)
        assert "curio-dialog-probe" in pip_that_installs, "the add never ran pip"
        lock = _no_lock_can_be_taken_on_this_interpreters_libraries()

        refused = client.delete("/api/packages/libraries/python/curio-dialog-probe", headers=auth)

        assert refused.status_code == 503, refused.get_data(as_text=True)
        assert refused.get_json()["error"].startswith(
            "curio-dialog-probe was not removed: this interpreter's libraries could not be locked: "
        ), refused.get_json()
        assert libraries.list_standalone(user_key)["python"] == ["curio-dialog-probe"]
        assert uninstall_calls == []

        lock.rmdir()
        removed = client.delete("/api/packages/libraries/python/curio-dialog-probe", headers=auth)

        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert removed.get_json()["standalone"]["python"] == []
        assert uninstall_calls == [("host", ["curio-dialog-probe"], None)]

    def test_a_prune_leaves_the_package_and_its_library_for_a_later_removal(
        self, in_process, launch_tree, a_dataflow_using, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        """Without isolation, Remove from project of the last dataflow of a
        package the account's defaults also name, with a folder where the
        lock's file of this interpreter belongs: the prune leaves the package
        out, and its copy, its defaults entry and its library stay; once the
        lock can be taken, Remove from account takes the three."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.app.packages.repositories import defaults as defaults_io
        from utk_curio.backend.app.packages.repositories.store import package_dir

        remove_from_account = TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor._remove_from_account
        user_key, project_id, manifest = a_dataflow_using("ai.test.tidy", {"curio-prune-probe": ">=1.0"})
        defaults_io.add_to_defaults(user_key, manifest.dir_name)
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"
        lock = _no_lock_can_be_taken_on_this_interpreters_libraries()

        result = packages_service.uninstall_from_project(user_key, project_id, manifest.dir_name)

        assert result["pruned"] == [], result
        assert result["removedFromDefaults"] == [], result
        assert package_dir(user_key, manifest.dir_name).is_dir(), "the prune took the package's copy"
        assert manifest.dir_name in defaults_io.load_defaults(user_key)
        assert uninstall_calls == []

        lock.rmdir()
        _, bearer = _the_account_of(user_and_token)
        removed = remove_from_account(client, bearer, manifest.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        assert not package_dir(user_key, manifest.dir_name).exists()
        assert manifest.dir_name not in defaults_io.load_defaults(user_key)
        assert uninstall_calls == [("host", ["curio-prune-probe"], None)]

    def test_a_guest_packages_take_off_keeps_it_and_its_library_for_a_later_start(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
    ):
        """Without isolation, a package ``--guest-packages`` no longer names,
        whose library Curio's pip installed for it alone, with a folder where
        the lock's file of this interpreter belongs: the start's take-off
        keeps its copy and its library, and answers it as not taken off
        (``guest_packages._take_off``), which ``add_guest_packages`` keeps in
        the record for a later start. That start's take-off takes both."""
        from utk_curio.backend.app.packages.application import guest_packages
        from utk_curio.backend.app.packages.repositories import guest_record
        from utk_curio.backend.app.packages.repositories.store import package_dir

        manifest = install_package("guest", manifest_dict(
            "ai.test.guest-tidy", python_deps={"curio-prune-probe": ">=1.0"})).manifest
        provisioning.provision_python_deps("guest", manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"
        lock = _no_lock_can_be_taken_on_this_interpreters_libraries()
        gone = {manifest.dir_name: guest_record.GivenPackage(store=True)}

        left = guest_packages._take_off("guest", gone)

        assert left == gone
        assert package_dir("guest", manifest.dir_name).is_dir(), "the take-off took the package's copy"
        assert uninstall_calls == []

        lock.rmdir()
        left = guest_packages._take_off("guest", gone)

        assert left == {}
        assert not package_dir("guest", manifest.dir_name).exists()
        assert uninstall_calls == [("host", ["curio-prune-probe"], None)]


class TestRemovingAPackageTheStoreDoesNotHold:
    """``store_install.remove_package``, which Remove from account runs, of a
    package the store does not hold answers 404 before it takes the lock of
    the package's dependency overlay (``backend_runtime.holding_the_overlay``),
    so it leaves no lock's file in pip's own folder for a package that is not
    there."""

    def test_it_answers_404_and_leaves_no_lock_file_of_its_overlay(self, in_process, tmp_curio, launch_tree):
        import hashlib

        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        dir_name = "ai.test.not-added@1"

        with pytest.raises(PackageServiceError, match="package not installed") as refused:
            store_install.remove_package("7", dir_name)

        assert refused.value.status == 404
        overlay = rt.overlay_dir_for("7", dir_name)
        name = hashlib.sha256(str(overlay.resolve()).encode("utf-8")).hexdigest()[:32]
        assert not (pip_runner._pip_state() / f"{name}.lock").exists(), (
            f"the 404 for {dir_name}, which the store does not hold, left a lock's file of its overlay")


def _the_lock_file_of_the_overlay_of(user_key: str, dir_name: str):
    """Where the lock's file of the dependency overlay of the account
    *user_key*'s package *dir_name* belongs, in pip's own folder
    (``pip_runner._pip_state``), which this makes no more than the file."""
    import hashlib

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    overlay = rt.overlay_dir_for(user_key, dir_name)
    name = hashlib.sha256(str(overlay.resolve()).encode("utf-8")).hexdigest()[:32]
    return pip_runner._pip_state(create=False) / f"{name}.lock"


class TestARemovalOfAPackageWithNoOverlay:
    """A package with no backend part has no dependency overlay, and no
    build of one ever took its lock. Its removal took that lock all the same
    (``backend_runtime.holding_the_overlay``, ``take_back_overlay``), so each
    package removed left a lock's file in pip's own folder for an overlay
    that never was. It now holds nothing there
    (``backend_runtime._no_overlay_to_hold``)."""

    def test_remove_from_account_leaves_no_lock_file_of_its_overlay(
        self, in_process, launch_tree, install_package, manifest_dict,
    ):
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.repositories.store import package_dir

        manifest = install_package("7", manifest_dict("ai.test.no-overlay")).manifest

        store_install.remove_package("7", manifest.dir_name)

        assert not package_dir("7", manifest.dir_name).exists()
        assert not os.path.lexists(_the_lock_file_of_the_overlay_of("7", manifest.dir_name)), (
            f"Remove from account of {manifest.dir_name}, which has no overlay, left a lock's file of one")

    def test_a_prune_leaves_no_lock_file_of_its_overlay(
        self, in_process, launch_tree, install_package, manifest_dict, client, user_and_token,
    ):
        from utk_curio.backend.app.packages.application import prune

        user_key, _token = _the_account_of(user_and_token)
        manifest = install_package(user_key, manifest_dict("ai.test.no-overlay")).manifest

        result = prune.prune_unreferenced_packages(user_key, [manifest.dir_name])

        assert result["pruned"] == {manifest.dir_name}, result
        assert not os.path.lexists(_the_lock_file_of_the_overlay_of(user_key, manifest.dir_name)), (
            f"the prune of {manifest.dir_name}, which has no overlay, left a lock's file of one")

    def test_a_guest_packages_take_off_leaves_no_lock_file_of_its_overlay(
        self, in_process, launch_tree, install_package, manifest_dict,
    ):
        from utk_curio.backend.app.packages.application import guest_packages
        from utk_curio.backend.app.packages.repositories import guest_record
        from utk_curio.backend.app.packages.repositories.store import package_dir

        manifest = install_package("guest", manifest_dict("ai.test.no-overlay")).manifest

        left = guest_packages._take_off("guest", {manifest.dir_name: guest_record.GivenPackage(store=True)})

        assert left == {}
        assert not package_dir("guest", manifest.dir_name).exists()
        assert not os.path.lexists(_the_lock_file_of_the_overlay_of("guest", manifest.dir_name)), (
            f"the take-off of {manifest.dir_name}, which has no overlay, left a lock's file of one")

    def test_the_next_start_takes_the_entry_of_an_overlay_that_is_gone_out_of_the_record(
        self, in_process, tmp_curio, launch_tree,
    ):
        """The record names an overlay that is no longer there, and no lock's
        file of it is: the start's take-back takes its entry out, and takes
        no lock (``libraries.take_back_what_was_left``)."""
        from utk_curio.backend.app.packages.repositories import left_behind

        dir_name = "ai.test.no-overlay@1"
        left_behind.note_overlay("7", dir_name)

        libraries.take_back_what_was_left()

        assert left_behind.overlays_left() == {}, "the start kept the entry of an overlay that is gone"
        assert not os.path.lexists(_the_lock_file_of_the_overlay_of("7", dir_name)), (
            f"the start's take-back of the overlay of {dir_name}, which is not there, left a lock's file of it")


class TestAnOverlayAnAddsTakeBackLeft:
    """An add from the catalog copies first the packages its package needs.
    When a later copy's library fails, the add takes back each copy it made
    (``store_install._take_back``), and where the lock of a copy's
    dependency overlay, which the add built, cannot be taken then, that
    overlay stays after the copy goes, in the record of what take-backs left
    (``backend_runtime.take_back_overlay``). A retry of the add, once the
    lock can be taken, takes it back when it fails again, and builds it
    again for the package's new copy when it lands; either way it leaves the
    record. With no retry, the next start takes it back
    (``test_left_behind.py``'s ``TestAnOverlayATakeBackLeft``)."""

    @staticmethod
    def _an_add_whose_take_back_leaves_an_overlay(tmp_path, monkeypatch, make_archive, manifest_dict):
        """Account 7's add of ``ai.test.needs-overlay-first`` from the
        catalog, which needs ``ai.test.overlay-first``, a package with a
        backend part whose overlay the add builds first; then the added
        package's own library fails in pip, and the lock of that overlay
        cannot be taken for the take-back. Returns the needed package's
        dirName, the added one's, the overlay, and a list whose one flag
        says whether the added package's library fails in pip; the lock can
        be taken again."""
        from pathlib import Path

        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.app.packages.repositories.store import package_dir

        needed = manifest_dict("ai.test.overlay-first", python_deps={"humanize": ""})
        needed["permissions"] = ["server-code"]
        needed["backend"] = {"entry": "backend/handler.py",
                             "handlers": [{"name": "word-count", "timeoutClass": "quick"}]}
        first = _a_catalog_holding(tmp_path, monkeypatch, make_archive, needed, extra_files={
            "backend/handler.py": b"def _count(payload):\n    return {}\nHANDLERS = {'word-count': _count}\n",
        })
        added = _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest_dict(
            "ai.test.needs-overlay-first", python_deps={"curio-needs-first": ""}, package_deps={first: "*"}))
        overlay = rt.overlay_dir_for("7", first)
        locks: list = []
        fails = [True]

        def _to_target(deps, target_dir, **kw):
            for name in deps:
                Path(target_dir, f"{name}.py").write_text("", encoding="utf-8")
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        def _to_host(deps):
            if "curio-needs-first" in deps:
                if not locks:
                    # The needed package's overlay is built by now, and its lock is free.
                    locks.append(_no_lock_can_be_taken_on_a_packages_overlay("7", first))
                if fails[0]:
                    raise pip_runner.PipInstallError("no wheel for curio-needs-first")
            return pip_runner.InstallReport(installed=sorted(deps), skipped=[])

        monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _to_target)
        monkeypatch.setattr(pip_runner, "install_python_deps", _to_host)
        _no_import_probe(monkeypatch)

        with pytest.raises(PackageServiceError, match="its dependencies failed: no wheel for curio-needs-first"):
            store_install.install_to_store("7", added)

        assert not package_dir("7", first).exists(), "the add left the copy it made of the package it needs"
        assert (overlay / "humanize.py").is_file(), "the take-back took the overlay though its lock could not be taken"
        locks[0].rmdir()
        return first, added, overlay, fails

    def test_a_retry_that_fails_again_takes_the_overlay_back(
        self, in_process, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.domain.errors import PackageServiceError
        from utk_curio.backend.app.packages.repositories import left_behind
        from utk_curio.backend.app.packages.repositories.store import package_dir

        first, added, overlay, _ = self._an_add_whose_take_back_leaves_an_overlay(
            tmp_path, monkeypatch, make_archive, manifest_dict)

        with pytest.raises(PackageServiceError, match="its dependencies failed: no wheel for curio-needs-first"):
            store_install.install_to_store("7", added)

        assert not package_dir("7", first).exists(), "the retry left the copy it made of the package it needs"
        assert not overlay.exists(), "the retry took back the copy it made, and left the overlay the add built"
        assert left_behind.overlays_left() == {}, "the overlay is gone, and the record still names it"

    def test_a_retry_that_lands_builds_the_overlay_again_for_the_packages_new_copy(
        self, in_process, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """The overlay the record names is no copy's: the retry's provision
        of the package it needs reads it as not built, and builds it again
        (``provisioning._overlay_import_failures``)."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.repositories import left_behind
        from utk_curio.backend.app.packages.repositories.store import package_dir

        first, added, overlay, fails = self._an_add_whose_take_back_leaves_an_overlay(
            tmp_path, monkeypatch, make_archive, manifest_dict)
        assert set(left_behind.overlays_left()) == {("7", first)}
        (overlay / "left-by-the-take-back.py").write_text("", encoding="utf-8")
        fails[0] = False

        store_install.install_to_store("7", added)

        assert package_dir("7", added).is_dir() and package_dir("7", first).is_dir()
        assert (overlay / "humanize.py").is_file(), "the retry's copy of the package it needs has no overlay"
        assert not (overlay / "left-by-the-take-back.py").exists(), (
            "the retry's copy imports from the overlay the take-back left, which no build made for it")
        assert left_behind.overlays_left() == {}, "the retry built the overlay, and the record still names it"


@pytest.fixture
def uninstall_calls(monkeypatch):
    """Record which uninstaller was reached, without removing anything."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner
    from utk_curio.backend.app.packages.infrastructure.pip_runner import UninstallReport

    calls: list[tuple[str, list[str], str | None]] = []

    def _from_target(names, target_dir):
        calls.append(("target", list(names), str(target_dir)))
        return UninstallReport(removed=list(names), kept=[])

    def _from_host(names):
        calls.append(("host", list(names), None))
        return UninstallReport(removed=list(names), kept=[])

    monkeypatch.setattr(
        pip_runner, "uninstall_python_deps_from_target", _from_target)
    monkeypatch.setattr(pip_runner, "uninstall_python_deps", _from_host)
    return calls


class TestWhereTheUninstallLands:
    """Remove has to follow install. Under isolation the library lives in the
    caller's overlay, so uninstalling from the shared interpreter would both
    miss their copy and risk taking a host-level package with it."""

    def test_without_isolation_it_uses_the_shared_interpreter(
        self, in_process, uninstall_calls, launch_tree,
    ):
        libraries.uninstall_user_library("alice", "humanize")

        assert uninstall_calls == [("host", ["humanize"], None)]

    def test_under_isolation_it_uses_the_callers_own_tree(
        self, isolated, uninstall_calls, launch_tree,
    ):
        overlay = rt.user_node_overlay_dir("alice")
        overlay.mkdir(parents=True, exist_ok=True)

        libraries.uninstall_user_library("alice", "humanize")

        assert uninstall_calls == [("target", ["humanize"], str(overlay))]

    def test_under_isolation_it_never_reaches_the_shared_interpreter(
        self, isolated, uninstall_calls, launch_tree,
    ):
        rt.user_node_overlay_dir("alice").mkdir(parents=True)

        libraries.uninstall_user_library("alice", "humanize")

        assert [kind for kind, _, _ in uninstall_calls] == ["target"]

    def test_one_users_removal_leaves_another_users_copy_alone(
        self, isolated, uninstall_calls, launch_tree,
    ):
        for who in ("alice", "bob"):
            rt.user_node_overlay_dir(who).mkdir(parents=True)

        libraries.uninstall_user_library("alice", "humanize")

        target = uninstall_calls[0][2]
        assert target == str(rt.user_node_overlay_dir("alice"))
        assert str(rt.user_node_overlay_dir("bob")) != target

    def test_a_user_with_no_tree_is_a_clean_no_op(
        self, isolated, uninstall_calls, launch_tree,
    ):
        report = libraries.uninstall_user_library("nobody", "humanize")

        assert uninstall_calls == []
        assert report.removed == []
        assert report.kept == ["humanize"]


def _transformers_libraries() -> dict[str, str]:
    """What a model the Discovery Catalog's Hugging Face source adds declares:
    the libraries a Transformers checkpoint runs on, torch among them."""
    from utk_curio.backend.app.discovery.application.model_acquire import RUNTIME_DEPS

    return dict(RUNTIME_DEPS["transformers"])


def _new_dataflow(client, token) -> str:
    """A new, empty dataflow of the account *token* signs in; its id."""
    resp = client.post(
        "/api/projects",
        json={
            "name": "uses-a-package",
            "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}},
            "outputs": [],
        },
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


@pytest.fixture
def a_dataflow_using(client, user_and_token, install_package, manifest_dict, monkeypatch):
    """Factory: a new dataflow of the signed-in account that uses a package
    of the account's own declaring *python_deps*. Returns ``(user_key,
    project_id, manifest)``.

    Adding a package the store holds asks whether its libraries import, so the
    probes are stubbed: nothing here imports a library for real.
    """
    from utk_curio.backend.app.packages import service as packages_service
    from utk_curio.backend.app.packages.infrastructure import pip_runner
    from utk_curio.backend.app.projects import services as projects_services

    monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {})
    monkeypatch.setattr(
        pip_runner, "import_failures_in", lambda deps, path, interpreter=None: {})
    user, token = user_and_token
    user_key = projects_services._user_dir_key(user)

    def _make(package_id: str, python_deps: dict[str, str]):
        manifest = install_package(
            user_key, manifest_dict(package_id, python_deps=python_deps)).manifest
        project_id = _new_dataflow(client, token)
        packages_service.install_to_project(user_key, project_id, manifest.dir_name)
        return user_key, project_id, manifest

    return _make


class TestAddingAPackageTheStoreHolds:
    """Add to project answers whether a package the account already holds
    still works (``store_install._ensure_user_store_install``), by probing the
    libraries it declares. The probe has to ask where they were installed."""

    def test_under_isolation_its_libraries_are_probed_in_the_accounts_own_tree(
        self, isolated, launch_tree, client, user_and_token, install_package,
        manifest_dict, monkeypatch,
    ):
        """Under isolation the libraries are in the account's own tree, and the
        shared interpreter has never heard of them: asking it reported every
        one as not installed, on a package that works."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.app.projects import services as projects_services

        user, token = user_and_token
        user_key = projects_services._user_dir_key(user)
        rt.user_node_overlay_dir(user_key).mkdir(parents=True)
        monkeypatch.setattr(
            pip_runner, "import_failures",
            lambda deps: {d: f"{d} is not installed" for d in deps},
        )
        monkeypatch.setattr(
            pip_runner, "import_failures_in", lambda deps, path, interpreter=None: {})
        manifest = install_package(user_key, manifest_dict(
            "ai.test.own", python_deps={"curio-own-library": ">=1.0"})).manifest

        result = packages_service.install_to_project(
            user_key, _new_dataflow(client, token), manifest.dir_name)

        assert result["importErrors"] == {}


class TestRemovingAPackageFromItsLastDataflow:
    """Remove from project prunes a package no dataflow of the account uses
    any more (``prune.prune_unreferenced_packages``), with the libraries only
    it asked for. They leave from where its install put them, as the
    libraries dialog's do (above): under isolation the account's own tree,
    never the one interpreter the image and every other account run on."""

    def test_under_isolation_a_models_libraries_leave_only_the_accounts_own_tree(
        self, isolated, launch_tree, a_dataflow_using, uninstall_calls,
    ):
        """Removing a Hugging Face model from a dataflow ran ``pip uninstall
        -y safetensors torch transformers`` on the server's own interpreter.
        That took the image's torch from every account, examples 27 to 30
        and SAM 3's Track Objects among them, until the container was made
        again."""
        from utk_curio.backend.app.packages import service as packages_service

        user_key, project_id, manifest = a_dataflow_using(
            "ai.test.hf-model", _transformers_libraries())
        own_tree = rt.user_node_overlay_dir(user_key)
        own_tree.mkdir(parents=True, exist_ok=True)
        other_tree = rt.user_node_overlay_dir("9999")
        other_tree.mkdir(parents=True)

        result = packages_service.uninstall_from_project(user_key, project_id, manifest.dir_name)

        assert result["pruned"] == [manifest.dir_name]
        assert uninstall_calls == [
            ("target", sorted(_transformers_libraries()), str(own_tree)),
        ], f"the removal reached beyond the account's own tree: {uninstall_calls}"

    def test_under_isolation_a_library_on_the_accounts_own_list_stays(
        self, isolated, launch_tree, a_dataflow_using, uninstall_calls,
    ):
        """A library the account installed itself, in Installed libraries, is
        its own choice: a package that declared it too does not take it."""
        from utk_curio.backend.app.packages import service as packages_service

        user_key, project_id, manifest = a_dataflow_using(
            "ai.test.hf-model", _transformers_libraries())
        libraries.add_library(user_key, "python", "torch")
        own_tree = rt.user_node_overlay_dir(user_key)
        own_tree.mkdir(parents=True, exist_ok=True)

        packages_service.uninstall_from_project(user_key, project_id, manifest.dir_name)

        assert uninstall_calls == [
            ("target", sorted(set(_transformers_libraries()) - {"torch"}), str(own_tree)),
        ]

    def test_without_isolation_a_library_the_interpreter_already_held_stays(
        self, in_process, launch_tree, a_dataflow_using, uninstall_calls,
    ):
        """One interpreter, the server's: Curio runs on it, and on an image
        torch is in it from the start. This server's pip installed none of the
        model's libraries, so none of them is uninstalled."""
        from utk_curio.backend.app.packages import service as packages_service

        user_key, project_id, manifest = a_dataflow_using(
            "ai.test.hf-model", _transformers_libraries())

        result = packages_service.uninstall_from_project(user_key, project_id, manifest.dir_name)

        assert result["pruned"] == [manifest.dir_name]
        assert uninstall_calls == [], (
            f"the removal uninstalled libraries this server never installed: {uninstall_calls}"
        )

    def test_without_isolation_a_library_this_server_installed_for_it_goes(
        self, in_process, launch_tree, a_dataflow_using, pip_that_installs, uninstall_calls,
    ):
        """A local Curio keeps its interpreter tidy: a library its own pip
        brought in for the package, which nothing else asks for, leaves with
        the package."""
        from utk_curio.backend.app.packages import service as packages_service

        user_key, project_id, manifest = a_dataflow_using(
            "ai.test.tidy", {"curio-prune-probe": ">=1.0"})
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"

        packages_service.uninstall_from_project(user_key, project_id, manifest.dir_name)

        assert uninstall_calls == [("host", ["curio-prune-probe"], None)]

    def test_without_isolation_a_library_another_account_asks_for_stays(
        self, in_process, launch_tree, a_dataflow_using, pip_that_installs,
        install_package, manifest_dict, uninstall_calls,
    ):
        """Every account's nodes import from the one interpreter, so a library
        stays while any account's package declares it."""
        from utk_curio.backend.app.packages import service as packages_service

        user_key, project_id, manifest = a_dataflow_using(
            "ai.test.mine", {"curio-prune-shared": ">=1.0"})
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert "curio-prune-shared" in pip_that_installs, "the install never ran pip"
        install_package("9999", manifest_dict(
            "ai.test.theirs", python_deps={"curio-prune-shared": ">=1.0"}))

        packages_service.uninstall_from_project(user_key, project_id, manifest.dir_name)

        assert uninstall_calls == [], (
            f"the removal uninstalled a library another account's package declares: {uninstall_calls}"
        )


def _the_other_torch_in(user_key: str):
    """*user_key*'s own node libraries holding a torch that is not the
    image's, 2.99.0, as the add of a package declaring ``torch>=2.99.0`` left
    them; the tree."""
    from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held
    from utk_curio.backend.tests._support.offline_wheels import unpack_wheel

    tree = rt.user_node_overlay_dir(user_key)
    unpack_wheel(OTHER_TORCH, tree)
    assert held(tree) == {"torch": OTHER_TORCH.version}
    return tree


class TestARemovalGivesWayToTheImage:
    """Under isolation each start takes out of an account's tree a copy that
    hides the image's where the image's meets every range the account's
    packages declare (``libraries.give_way_to_the_image``). A removal keeps a
    library another package of the account's still asks for, and its copy
    stayed in front of the image's until the next start, though the image's
    met every range left.

    Here one package declares ``torch>=2.99.0``, a torch the image's is below,
    so its add put that torch into the account's tree, and another declares
    ``torch>=2.6``, which the image's torch meets."""

    def test_removing_a_package_from_its_last_dataflow_takes_out_a_copy_only_it_needed(
        self, isolated, launch_tree, a_dataflow_using,
    ):
        """Remove from project, on the package's last dataflow."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held, the_images_torch

        image_torch = the_images_torch()
        user_key, _, _ = a_dataflow_using("ai.test.torch", {"torch": ">=2.6"})
        _, project_id, removed = a_dataflow_using("ai.test.next-torch", {"torch": f">={OTHER_TORCH.version}"})
        tree = _the_other_torch_in(user_key)

        result = packages_service.uninstall_from_project(user_key, project_id, removed.dir_name)

        assert result["pruned"] == [removed.dir_name]
        left = held(tree)
        assert "torch" not in left, (
            f"account {user_key}'s tree still holds torch {left.get('torch')} in front of the image's "
            f"{image_torch}, which meets torch>=2.6, the one range of torch its packages declare now")

    def test_removing_a_package_from_the_account_takes_out_a_copy_only_it_needed(
        self, isolated, launch_tree, a_dataflow_using, install_package, manifest_dict, client, user_and_token,
    ):
        """Remove from account, on the catalog pages, for a package no
        dataflow uses."""
        from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held, the_images_torch

        image_torch = the_images_torch()
        user_key, _, _ = a_dataflow_using("ai.test.torch", {"torch": ">=2.6"})
        unused = install_package(user_key, manifest_dict(
            "ai.test.next-torch", python_deps={"torch": f">={OTHER_TORCH.version}"})).manifest
        tree = _the_other_torch_in(user_key)
        _, token = user_and_token

        removed = client.delete(
            f"/api/packages/{unused.dir_name}?unusedOnly=true", headers={"Authorization": f"Bearer {token}"},
        )

        assert removed.status_code == 204, removed.get_data(as_text=True)
        left = held(tree)
        assert "torch" not in left, (
            f"account {user_key}'s tree still holds torch {left.get('torch')} in front of the image's "
            f"{image_torch}, which meets torch>=2.6, the one range of torch its packages declare now")

    def test_removing_a_library_in_installed_libraries_takes_out_its_copy_a_packages_range_accepts(
        self, isolated, launch_tree, a_dataflow_using, client, user_and_token,
    ):
        """The account installed torch 2.99.0 itself, in Installed libraries,
        which put it into the tree, and a package of its own declares
        ``torch>=2.6``. The Remove keeps torch, which the package asks for."""
        from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held, the_images_torch

        image_torch = the_images_torch()
        user_key, _, _ = a_dataflow_using("ai.test.torch", {"torch": ">=2.6"})
        spec = f"torch=={OTHER_TORCH.version}"
        libraries.add_library(user_key, "python", spec)
        tree = _the_other_torch_in(user_key)
        _, token = user_and_token

        removed = client.delete(
            f"/api/packages/libraries/python/{spec}", headers={"Authorization": f"Bearer {token}"},
        )

        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert removed.get_json()["standalone"]["python"] == []
        left = held(tree)
        assert "torch" not in left, (
            f"account {user_key}'s tree still holds torch {left.get('torch')} in front of the image's "
            f"{image_torch}, which meets torch>=2.6, the one range of torch its packages declare")

    def test_a_removal_keeps_a_copy_a_package_left_needs_where_the_images_is_outside_its_range(
        self, isolated, launch_tree, a_dataflow_using,
    ):
        """The mirror case: the package removed declared ``torch>=2.6``, and
        the one left declares ``torch>=2.99.0``, which the image's torch is
        below, so the tree's copy is the one its nodes run on."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held, the_images_torch

        image_torch = the_images_torch()
        user_key, project_id, removed = a_dataflow_using("ai.test.torch", {"torch": ">=2.6"})
        a_dataflow_using("ai.test.next-torch", {"torch": f">={OTHER_TORCH.version}"})
        tree = _the_other_torch_in(user_key)

        result = packages_service.uninstall_from_project(user_key, project_id, removed.dir_name)

        assert result["pruned"] == [removed.dir_name]
        assert held(tree) == {"torch": OTHER_TORCH.version}, (
            f"the removal took torch {OTHER_TORCH.version} out of account {user_key}'s tree, where a package "
            f"of its own declares torch>={OTHER_TORCH.version}, which the image's {image_torch} is below")


class TestEachTestHasTreesOfItsOwn:
    """The suite's root conftest names one data folder for the whole session,
    an absolute ``CURIO_SHARED_DATA`` that neither ``tmp_path`` nor
    ``tmp_curio`` moves, and each account's node libraries sit beside it
    (``backend_runtime.user_node_overlay_dir``). So every package test of a
    worker shared account 7's tree, and the sandbox's store, with the tests
    before it."""

    def test_an_accounts_node_libraries_and_the_store_are_in_the_tests_own_folder(self, tmp_path):
        from pathlib import Path

        from utk_curio.sandbox.util.db import get_db_path

        own = tmp_path.resolve()
        tree = rt.user_node_overlay_dir("7")
        store = Path(get_db_path()).resolve()
        assert tree.is_relative_to(own) and store.is_relative_to(own), (
            f"account 7's node libraries {tree} and the sandbox's store {store} are outside this test's "
            f"own folder {own}: every package test of the worker shares them")


def _no_import_probe(monkeypatch) -> None:
    """Every library reads as importable: nothing here imports one for real."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {})
    monkeypatch.setattr(pip_runner, "import_failures_in", lambda deps, path, interpreter=None: {})


def _the_account_of(user_and_token) -> tuple[str, str]:
    """The store key and the token of the signed-in account."""
    from utk_curio.backend.app.projects import services as projects_services

    user, token = user_and_token
    return projects_services._user_dir_key(user), token


class TestRemoveFromAccountTakesBackTheLibrariesOnlyItAskedFor:
    """Remove from account, on the catalog pages, took the package's store
    copy and its defaults entry, and none of its libraries, which Remove from
    project takes back on the package's last dataflow (above). Under
    isolation a copy only the package asked for then stayed in the account's
    tree for good, in front of the image's: each start gives way only for a
    library some package of the account declares."""

    @staticmethod
    def _remove_from_account(client, token, dir_name):
        return client.delete(f"/api/packages/{dir_name}?unusedOnly=true", headers={"Authorization": f"Bearer {token}"})

    def test_under_isolation_a_library_only_it_asked_for_leaves_the_accounts_own_tree(
        self, isolated, launch_tree, install_package, manifest_dict, client, user_and_token,
    ):
        """A torch 2.99 that only the package declared, which its add put in
        front of the image's."""
        from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held, the_images_torch

        image_torch = the_images_torch()
        user_key, token = _the_account_of(user_and_token)
        unused = install_package(user_key, manifest_dict(
            "ai.test.next-torch", python_deps={"torch": f">={OTHER_TORCH.version}"})).manifest
        tree = _the_other_torch_in(user_key)

        removed = self._remove_from_account(client, token, unused.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        left = held(tree)
        assert "torch" not in left, (
            f"Remove from account took {unused.dir_name} out, and account {user_key}'s tree still holds its torch "
            f"{left.get('torch')} in front of the image's {image_torch}, though no package of the account asks for "
            "torch")

    def test_without_isolation_a_library_this_server_installed_for_it_goes(
        self, in_process, launch_tree, install_package, manifest_dict, pip_that_installs, uninstall_calls,
        client, user_and_token,
    ):
        """One interpreter, as on the package's last dataflow: a library
        Curio's own pip brought in for the package, which nothing else asks
        for, leaves with it."""
        user_key, token = _the_account_of(user_and_token)
        manifest = install_package(user_key, manifest_dict(
            "ai.test.tidy", python_deps={"curio-prune-probe": ">=1.0"})).manifest
        provisioning.provision_python_deps(user_key, manifest.dir_name, manifest)
        assert "curio-prune-probe" in pip_that_installs, "the install never ran pip"

        removed = self._remove_from_account(client, token, manifest.dir_name)

        assert removed.status_code == 204, removed.get_data(as_text=True)
        assert uninstall_calls == [("host", ["curio-prune-probe"], None)], (
            f"Remove from account took {manifest.dir_name} out and left the library Curio's pip installed "
            f"for it alone: {uninstall_calls}")


def _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest: dict,
                       extra_files: dict[str, bytes] | None = None, folder: str = "catalog") -> str:
    """A shared catalog of the test's own (``CURIO_PACKAGES_ROOT``), the
    test's folder *folder*, holding the package *manifest* describes, with
    *extra_files* when given, as its archive unpacks; its dirName."""
    import io
    import zipfile

    dir_name = f"{manifest['id']}@{manifest['compatibility']['major']}"
    root = tmp_path / folder
    with zipfile.ZipFile(io.BytesIO(make_archive(manifest=manifest, extra_files=extra_files))) as archive:
        archive.extractall(root / dir_name)
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(root))
    return dir_name


class TestAnUpdateGivesWayToTheImage:
    """The Node and Model Catalogs' Update puts the shared catalog's version
    of a package in place of the account's copy
    (``store_install.install_from_catalog``, with ``replace``). Under
    isolation the version it replaced may have put a copy into the account's
    tree, in front of the image's, that the new version no longer needs. The
    Update kept it: until the next start where the new range lets the image's
    copy win, and for good where the new version declares the library no
    more.

    Here the account holds version 1.0.0, declaring ``torch>=2.99.0``, whose
    add put a torch 2.99 into the tree, and the catalog holds 1.1.0."""

    @staticmethod
    def _update_to(tmp_path, monkeypatch, make_archive, manifest_dict, client, token, python_deps):
        dir_name = _a_catalog_holding(tmp_path, monkeypatch, make_archive, manifest_dict(
            "ai.test.next-torch", version="1.1.0", python_deps=python_deps))
        return client.post(
            "/api/packages/catalog/install", json={"dirName": dir_name, "replace": True},
            headers={"Authorization": f"Bearer {token}"},
        )

    @staticmethod
    def _version_1_0_0_in(user_key, install_package, manifest_dict, tmp_path, monkeypatch):
        """The account's copy, version 1.0.0, with its torch in the tree; the tree."""
        from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, offline_pip

        offline_pip(monkeypatch, tmp_path / "wheelhouse")
        _no_import_probe(monkeypatch)
        install_package(user_key, manifest_dict(
            "ai.test.next-torch", version="1.0.0", python_deps={"torch": f">={OTHER_TORCH.version}"}))
        return _the_other_torch_in(user_key)

    def test_an_update_to_a_range_the_images_torch_meets_takes_out_the_trees_copy(
        self, isolated, launch_tree, install_package, manifest_dict, make_archive, client, user_and_token,
        tmp_path, monkeypatch,
    ):
        """Version 1.1.0 declares ``torch>=2.6``, which the image's torch meets."""
        from utk_curio.backend.tests._support.front_of_the_image import held, the_images_torch

        image_torch = the_images_torch()
        user_key, token = _the_account_of(user_and_token)
        tree = self._version_1_0_0_in(user_key, install_package, manifest_dict, tmp_path, monkeypatch)

        updated = self._update_to(
            tmp_path, monkeypatch, make_archive, manifest_dict, client, token, {"torch": ">=2.6"})

        assert updated.status_code == 201, updated.get_data(as_text=True)
        left = held(tree)
        assert "torch" not in left, (
            f"after the Update to 1.1.0, account {user_key}'s tree still holds torch {left.get('torch')} in front "
            f"of the image's {image_torch}, which meets torch>=2.6, the one range of torch its packages declare now")

    def test_an_update_to_a_version_that_declares_no_torch_takes_the_trees_copy_back(
        self, isolated, launch_tree, install_package, manifest_dict, make_archive, client, user_and_token,
        tmp_path, monkeypatch,
    ):
        """Version 1.1.0 declares no torch, and no other package of the
        account does, so no start would give way for it."""
        from utk_curio.backend.tests._support.front_of_the_image import held, the_images_torch

        image_torch = the_images_torch()
        user_key, token = _the_account_of(user_and_token)
        tree = self._version_1_0_0_in(user_key, install_package, manifest_dict, tmp_path, monkeypatch)

        updated = self._update_to(tmp_path, monkeypatch, make_archive, manifest_dict, client, token, {})

        assert updated.status_code == 201, updated.get_data(as_text=True)
        left = held(tree)
        assert "torch" not in left, (
            f"after the Update to 1.1.0, which declares no torch, account {user_key}'s tree still holds torch "
            f"{left.get('torch')} in front of the image's {image_torch}, and no package of the account asks for it")

    def test_an_update_keeps_a_copy_its_new_range_needs(
        self, isolated, launch_tree, install_package, manifest_dict, make_archive, client, user_and_token,
        tmp_path, monkeypatch,
    ):
        """The mirror case: version 1.1.0 still declares ``torch>=2.99.0``,
        which the image's torch is below."""
        from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held, the_images_torch

        image_torch = the_images_torch()
        user_key, token = _the_account_of(user_and_token)
        tree = self._version_1_0_0_in(user_key, install_package, manifest_dict, tmp_path, monkeypatch)

        updated = self._update_to(
            tmp_path, monkeypatch, make_archive, manifest_dict, client, token,
            {"torch": f">={OTHER_TORCH.version}"})

        assert updated.status_code == 201, updated.get_data(as_text=True)
        assert held(tree) == {"torch": OTHER_TORCH.version}, (
            f"the Update to 1.1.0 took torch {OTHER_TORCH.version} out of account {user_key}'s tree, though 1.1.0 "
            f"declares torch>={OTHER_TORCH.version}, which the image's {image_torch} is below")


def _a_backend_package(manifest_dict, version: str, python_deps: dict[str, str]) -> dict:
    """The manifest of ``ai.test.overlay-update`` at *version*: one handler,
    ``word-count``, whose libraries *python_deps* go to the package's own
    dependency overlay, and one node that runs no code of its own."""
    manifest = manifest_dict("ai.test.overlay-update", version=version, python_deps=python_deps, kinds=[{
        "id": "counter-kind", "label": "Counter", "category": "computation",
        "engine": "python", "editor": "none", "hasCode": False,
        "hasWidgets": False, "hasGrammar": False,
        "inputPorts": [], "outputPorts": [{"types": ["JSON"], "cardinality": "1"}],
        "backendHandler": "word-count",
    }])
    manifest["permissions"] = ["server-code"]
    manifest["backend"] = {"entry": "backend/handler.py",
                           "handlers": [{"name": "word-count", "timeoutClass": "quick"}]}
    return manifest


class TestAnInstallOverACopyTakesBackItsOverlay:
    """A package's handlers import their libraries from its dependency
    overlay, which its provision builds, and it builds none for a version
    whose handlers declare no library (``provisioning.provision_python_deps``).
    An install over a copy kept the overlay the replaced version's install
    built, and the new version's handlers imported from it. Each install
    over a copy now takes that overlay back as the copy goes
    (``store_install.take_back_the_overlay_it_replaced``), and so does the
    seeder's refresh.

    Here the account's copy is version 1.0.0, whose handler takes
    ``ovl_dep`` from its overlay, and the catalog's is 1.1.0, whose handler
    declares no library and answers whether it finds ``ovl_dep``."""

    _FINDS = ("def handle(payload):\n"
              "    try:\n"
              "        import ovl_dep\n"
              "    except ImportError:\n"
              "        return {'finds_ovl_dep': False}\n"
              "    return {'finds_ovl_dep': True}\n")

    @staticmethod
    def _version_1_0_0_with_its_overlay(user_key, tmp_path, monkeypatch, make_archive, manifest_dict):
        """The catalog's version 1.0.0, added to *user_key*'s store, whose add
        built its overlay; its dirName and the overlay."""
        from utk_curio.backend.app.packages.application import store_install

        _no_import_probe(monkeypatch)
        dir_name = _a_catalog_holding(
            tmp_path, monkeypatch, make_archive, _a_backend_package(manifest_dict, "1.0.0", {"ovl_dep": ""}),
            extra_files={"backend/handler.py": b"def handle(payload):\n    import ovl_dep\n    return {}\n"},
            folder="catalog-1.0.0")
        store_install.install_to_store(user_key, dir_name)
        overlay = rt.overlay_dir_for(user_key, dir_name)
        assert (overlay / "ovl_dep.py").is_file(), "the add of 1.0.0 built no overlay"
        return dir_name, overlay

    @classmethod
    def _the_catalog_moves_to_1_1_0(cls, tmp_path, monkeypatch, make_archive, manifest_dict) -> str:
        return _a_catalog_holding(
            tmp_path, monkeypatch, make_archive, _a_backend_package(manifest_dict, "1.1.0", {}),
            extra_files={"backend/handler.py": cls._FINDS.encode()}, folder="catalog-1.1.0")

    @classmethod
    def _update_to_1_1_0(cls, tmp_path, monkeypatch, make_archive, manifest_dict, client, token):
        dir_name = cls._the_catalog_moves_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict)
        return client.post(
            "/api/packages/catalog/install", json={"dirName": dir_name, "replace": True},
            headers={"Authorization": f"Bearer {token}"},
        )

    def test_an_update_to_a_version_whose_handler_declares_no_library_leaves_it_no_overlay(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
        client, user_and_token,
    ):
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler

        user_key, token = _the_account_of(user_and_token)
        dir_name, overlay = self._version_1_0_0_with_its_overlay(
            user_key, tmp_path, monkeypatch, make_archive, manifest_dict)

        updated = self._update_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict, client, token)

        assert updated.status_code == 201, updated.get_data(as_text=True)
        called = invoke_backend_handler(user_key, dir_name, "word-count", {})
        assert called["reply"]["result"] == {"finds_ovl_dep": False}, (
            "after the Update to 1.1.0, whose handler declares no library, the handler imported from the overlay "
            f"the add of 1.0.0 built: {called}")
        assert not overlay.exists(), "the Update left the overlay of the version it replaced"

    def test_an_overlay_the_update_cannot_lock_stays_off_the_handler_until_the_next_start_takes_it_back(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
        client, user_and_token,
    ):
        """The overlay's lock cannot be taken as the Update replaces the
        copy: the overlay stays, in the record of what take-backs left
        (``backend_runtime.take_back_overlay``)."""
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler
        from utk_curio.backend.app.packages.repositories import left_behind

        user_key, token = _the_account_of(user_and_token)
        dir_name, overlay = self._version_1_0_0_with_its_overlay(
            user_key, tmp_path, monkeypatch, make_archive, manifest_dict)
        lock = _no_lock_can_be_taken_on_a_packages_overlay(user_key, dir_name)

        updated = self._update_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict, client, token)

        assert updated.status_code == 201, updated.get_data(as_text=True)
        assert set(left_behind.overlays_left()) == {(user_key, dir_name)}, (
            "the Update could not lock the overlay of the version it replaced, and the record does not name it")
        called = invoke_backend_handler(user_key, dir_name, "word-count", {})
        assert called["reply"]["result"] == {"finds_ovl_dep": False}, (
            f"the handler imported from the overlay the record names, which no copy's install built: {called}")
        lock.rmdir()

        libraries.take_back_what_was_left()

        assert not overlay.exists(), "the next start left the overlay the Update could not take back"
        assert left_behind.overlays_left() == {}

    def test_the_seeders_refresh_takes_back_the_overlay_of_the_copy_it_replaced(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """The catalog moves on from 1.0.0, a copy of it nobody changed, and
        the seeder's refresh puts 1.1.0 in its place
        (``seeding.seed_dev_packages``)."""
        from utk_curio.backend.app.packages.application import seeding
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler

        dir_name, overlay = self._version_1_0_0_with_its_overlay(
            "7", tmp_path, monkeypatch, make_archive, manifest_dict)
        self._the_catalog_moves_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict)

        refreshed = seeding.seed_dev_packages(user_key="7")

        assert dir_name in refreshed, f"the seeder did not refresh account 7's copy: {refreshed}"
        called = invoke_backend_handler("7", dir_name, "word-count", {})
        assert called["reply"]["result"] == {"finds_ovl_dep": False}, (
            f"after the refresh to 1.1.0 the handler imported from the overlay the add of 1.0.0 built: {called}")
        assert not overlay.exists(), "the seeder's refresh left the overlay of the copy it replaced"


class TestAnOverlayAProvisionOfTheNewCopyBuilds:
    """An install over a copy and the seeder's refresh took back the
    replaced copy's dependency overlay once the store's lock was let go
    (``store_install.take_back_the_overlay_it_replaced``). A provision of the
    new copy from another request, once that copy was in place and before
    the take-back, built the new copy's overlay, and the take-back removed
    it: the new version's handler had no overlay until the next provision.
    Where the new copy's provision builds an overlay, the install and the
    refresh now hold it from before the swap until the take-back
    (``store_install.hold_the_overlay_for_its_new_copy``), and that build
    waits for them.

    Here the account's copy is version 1.0.0, whose handler takes ``ovl_dep``
    from its overlay, and the catalog's is 1.1.0, whose handler takes
    ``ovl_dep_two`` from its own and answers which of the two it finds. As
    1.1.0's backend entry is pinned, once its copy is in place, another
    thread builds 1.1.0's overlay, as a provision of it does
    (``provisioning.provision_python_deps``, through
    ``backend_runtime.build_overlay``). The install is the catalog's
    (``store_install.install_from_catalog``), without the provision the
    Update's route runs after it, which would build the overlay again.

    A provision also checked the overlay outside that hold: one in between
    that found 1.0.0's overlay, holding the library 1.1.0 declares, built
    none, and the take-back left 1.1.0 with no overlay. A provision now
    holds the overlay from its check through its build
    (``provisioning.provision_python_deps``)."""

    _FINDS = ("def handle(payload):\n"
              "    found = []\n"
              "    for name in ('ovl_dep', 'ovl_dep_two'):\n"
              "        try:\n"
              "            __import__(name)\n"
              "        except ImportError:\n"
              "            continue\n"
              "        found.append(name)\n"
              "    return {'finds': found}\n")

    @classmethod
    def _the_catalog_moves_to_1_1_0(cls, tmp_path, monkeypatch, make_archive, manifest_dict) -> None:
        _a_catalog_holding(
            tmp_path, monkeypatch, make_archive, _a_backend_package(manifest_dict, "1.1.0", {"ovl_dep_two": ""}),
            extra_files={"backend/handler.py": cls._FINDS.encode()}, folder="catalog-1.1.0")

    @staticmethod
    def _a_provision_as_the_new_copy_lands(monkeypatch, user_key: str, dir_name: str):
        """As the copy's backend entry is pinned
        (``backend_runtime.record_entry_pin``), a thread starts building
        1.1.0's overlay, as a provision from another request does. Where
        nothing holds the overlay then, the pin waits for that build to end,
        so it ends before the take-back; where the install holds it, the
        build waits for that hold. Answers the thread, and a list of what
        its build raised."""
        from utk_curio.backend.app.common import file_locks

        lock = _the_lock_file_of_the_overlay_of(user_key, dir_name)
        raised: list[Exception] = []

        def _build() -> None:
            try:
                rt.build_overlay(user_key, dir_name, {"ovl_dep_two": ""})
            except Exception as exc:  # the test reads it
                raised.append(exc)

        provision = threading.Thread(target=_build, daemon=True)
        pin = rt.record_entry_pin

        def _pinned_then_provisioned(key: str, name: str):
            pinned = pin(key, name)
            if (key, name) == (user_key, dir_name) and provision.ident is None:
                held = file_locks.is_held(lock)
                provision.start()
                if not held:
                    provision.join(timeout=60)
            return pinned

        monkeypatch.setattr(rt, "record_entry_pin", _pinned_then_provisioned)
        return provision, raised

    @staticmethod
    def _its_overlay_stays(provision, overlay, user_key: str, dir_name: str) -> None:
        """The build of 1.1.0's overlay ended, and once the install or the
        refresh is done that overlay is there, with nothing of 1.0.0's, and
        1.1.0's handler imports from it."""
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler

        thread, raised = provision
        assert thread.ident is not None, "1.1.0's backend entry was never pinned"
        thread.join(timeout=60)
        assert not thread.is_alive(), "the build of 1.1.0's overlay did not end"
        assert raised == [], f"the build of 1.1.0's overlay failed: {raised}"
        assert (overlay / "ovl_dep_two.py").is_file(), (
            "1.1.0 has no overlay: the take-back of 1.0.0's removed the one a provision of 1.1.0 built, or found "
            "meeting 1.1.0, once 1.1.0 was in place")
        assert not (overlay / "ovl_dep.py").exists(), "1.0.0's overlay is still there"
        called = invoke_backend_handler(user_key, dir_name, "word-count", {})
        assert called["reply"]["result"] == {"finds": ["ovl_dep_two"]}, called

    def test_an_update_keeps_the_overlay_a_provision_of_the_new_version_builds_as_it_lands(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        from utk_curio.backend.app.packages.application import store_install

        dir_name, overlay = TestAnInstallOverACopyTakesBackItsOverlay._version_1_0_0_with_its_overlay(
            "7", tmp_path, monkeypatch, make_archive, manifest_dict)
        self._the_catalog_moves_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict)
        provision = self._a_provision_as_the_new_copy_lands(monkeypatch, "7", dir_name)

        store_install.install_from_catalog("7", dir_name, replace=True)

        self._its_overlay_stays(provision, overlay, "7", dir_name)

    def test_the_seeders_refresh_keeps_the_overlay_a_provision_of_the_new_version_builds_as_it_lands(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        from utk_curio.backend.app.packages.application import seeding

        dir_name, overlay = TestAnInstallOverACopyTakesBackItsOverlay._version_1_0_0_with_its_overlay(
            "7", tmp_path, monkeypatch, make_archive, manifest_dict)
        self._the_catalog_moves_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict)
        provision = self._a_provision_as_the_new_copy_lands(monkeypatch, "7", dir_name)

        refreshed = seeding.seed_dev_packages(user_key="7")

        assert dir_name in refreshed, f"the seeder did not refresh account 7's copy: {refreshed}"
        self._its_overlay_stays(provision, overlay, "7", dir_name)

    @staticmethod
    def _a_provision_finding_1_0_0s_overlay_as_1_1_0_lands(monkeypatch, user_key: str, dir_name: str):
        """1.0.0's overlay holds ``ovl_dep_two`` too, the library 1.1.0
        declares, as pip may bring one library with another, and the import
        probe answers by what an overlay holds. As 1.1.0's backend entry is
        pinned (``backend_runtime.record_entry_pin``), a thread runs another
        request's provision of it (``store_install.install_to_store``, which
        the install of a dataflow's declared packages runs for each), and the
        pin waits until that provision ends or asks for the overlay's lock
        (``pip_runner.holding_tree``), which the install holds until its
        take-back. Answers the thread, and a list of what the provision
        raised."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        overlay = rt.overlay_dir_for(user_key, dir_name)
        (overlay / "ovl_dep_two.py").write_text("", encoding="utf-8")
        monkeypatch.setattr(pip_runner, "import_failures_in", lambda deps, path, interpreter=None: {
            name: "not installed" for name in deps if not os.path.isfile(os.path.join(path, f"{name}.py"))})
        raised: list[Exception] = []
        asked = threading.Event()

        def _provision() -> None:
            try:
                store_install.install_to_store(user_key, dir_name)
            except Exception as exc:  # the test reads it
                raised.append(exc)
            finally:
                asked.set()

        provision = threading.Thread(target=_provision, daemon=True)
        holding_tree = pip_runner.holding_tree

        def _asked_for(target_dir):
            if threading.current_thread() is provision and str(target_dir) == str(overlay):
                asked.set()
            return holding_tree(target_dir)

        monkeypatch.setattr(pip_runner, "holding_tree", _asked_for)
        pin = rt.record_entry_pin

        def _pinned_then_provisioned(key: str, name: str):
            pinned = pin(key, name)
            if (key, name) == (user_key, dir_name) and provision.ident is None:
                provision.start()
                asked.wait(timeout=60)
            return pinned

        monkeypatch.setattr(rt, "record_entry_pin", _pinned_then_provisioned)
        return provision, raised

    def test_a_provision_as_the_new_version_lands_checks_after_the_take_back_and_builds_its_overlay(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """1.0.0's overlay holds the library 1.1.0 declares: a provision that
        checked it in between, outside the install's hold, found it met 1.1.0
        and built none, and the take-back then removed it."""
        from utk_curio.backend.app.packages.application import store_install

        dir_name, overlay = TestAnInstallOverACopyTakesBackItsOverlay._version_1_0_0_with_its_overlay(
            "7", tmp_path, monkeypatch, make_archive, manifest_dict)
        self._the_catalog_moves_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict)
        provision = self._a_provision_finding_1_0_0s_overlay_as_1_1_0_lands(monkeypatch, "7", dir_name)

        store_install.install_from_catalog("7", dir_name, replace=True)

        self._its_overlay_stays(provision, overlay, "7", dir_name)

    def test_an_update_whose_hold_cannot_be_taken_lands_and_leaves_the_old_overlay_in_the_record(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """The overlay's lock cannot be taken, and the hold logs it: 1.1.0
        goes in place all the same, and the take-back after the swap, which
        meets the same lock, leaves 1.0.0's overlay in the record of what
        take-backs left, off the handler, for the next start."""
        from utk_curio.backend.app.packages.application import store_install
        from utk_curio.backend.app.packages.application.backend_invoke import invoke_backend_handler
        from utk_curio.backend.app.packages.repositories import left_behind

        dir_name, overlay = TestAnInstallOverACopyTakesBackItsOverlay._version_1_0_0_with_its_overlay(
            "7", tmp_path, monkeypatch, make_archive, manifest_dict)
        self._the_catalog_moves_to_1_1_0(tmp_path, monkeypatch, make_archive, manifest_dict)
        lock = _no_lock_can_be_taken_on_a_packages_overlay("7", dir_name)

        result, _brought = store_install.install_from_catalog("7", dir_name, replace=True)

        assert result.manifest.version == "1.1.0", result.manifest
        assert set(left_behind.overlays_left()) == {("7", dir_name)}, (
            "the take-back could not lock 1.0.0's overlay, and the record does not name it")
        called = invoke_backend_handler("7", dir_name, "word-count", {})
        assert called["reply"]["result"] == {"finds": []}, called
        lock.rmdir()

        libraries.take_back_what_was_left()

        assert not overlay.exists(), "the next start left the overlay the Update could not take back"
        assert left_behind.overlays_left() == {}


class TestOpeningADataflowLooksWhereItsLibrariesAre:
    """Opening a dataflow asks which of the packages it names are not ready
    (``workflow_deps.check_workflow_deps``), and the page says so and installs
    those. The check looked for every library in the shared interpreter, so a
    package whose library its add had put into the account's own tree, or into
    its handlers' overlay, read as not installed on every open, and was
    installed again each time."""

    OWN = "curio_own_library"

    def _a_package_asking_for_it(self, install_package, manifest_dict, user_key: str) -> str:
        """The dirName of a package in *user_key*'s store that declares the
        library, at 1.0 or later."""
        return install_package(
            user_key, manifest_dict("ai.test.own", python_deps={self.OWN: ">=1.0"})).manifest.dir_name

    @staticmethod
    def _opened(user_key: str, dir_name: str) -> dict:
        from utk_curio.backend.app.packages.application import workflow_deps

        return workflow_deps.check_workflow_deps(user_key, [dir_name])

    def test_a_library_in_the_accounts_own_tree_is_there(
        self, isolated, launch_tree, install_package, manifest_dict,
    ):
        name = self._a_package_asking_for_it(install_package, manifest_dict, "7")
        _a_library_in_the_tree("7", self.OWN, "")

        assert self._opened("7", name) == {"packages": [], "broken": []}

    def test_a_library_only_another_accounts_tree_holds_is_not(
        self, isolated, launch_tree, install_package, manifest_dict,
    ):
        name = self._a_package_asking_for_it(install_package, manifest_dict, "8")
        _a_library_in_the_tree("7", self.OWN, "")

        assert self._opened("8", name) == {"packages": [name], "broken": []}

    def test_without_isolation_a_tree_is_not_looked_in(
        self, in_process, launch_tree, install_package, manifest_dict,
    ):
        """Node code then runs in the shared interpreter, which imports from
        no account's tree."""
        name = self._a_package_asking_for_it(install_package, manifest_dict, "7")
        _a_library_in_the_tree("7", self.OWN, "")

        assert self._opened("7", name) == {"packages": [name], "broken": []}

    def test_a_copy_of_the_tree_outside_the_range_is_not_ready_though_the_images_is_in_it(
        self, isolated, launch_tree, install_package, manifest_dict,
    ):
        """The tree is in front of the image's libraries, so node code
        imports its copy: a flask 1.0, for a package that asks for 2 or
        later, which the image's is."""
        name = install_package("7", manifest_dict("ai.test.own", python_deps={"flask": ">=2"})).manifest.dir_name
        assert self._opened("7", name) == {"packages": [], "broken": []}, "the image's flask is not in the range"
        _a_library_in_the_tree("7", "flask", "")

        assert self._opened("7", name) == {"packages": [name], "broken": []}

    def test_a_library_of_the_tree_that_does_not_import_is_said_to_be_broken(
        self, isolated, launch_tree, install_package, manifest_dict,
    ):
        name = self._a_package_asking_for_it(install_package, manifest_dict, "7")
        _a_library_in_the_tree("7", self.OWN, "raise ImportError('its native part is missing')")

        assert self._opened("7", name) == {"packages": [], "broken": [
            {"package": name, "dep": self.OWN, "error": "ImportError: its native part is missing"}]}

    def test_a_handlers_library_is_looked_for_in_its_overlay(
        self, in_process, pip_calls, tmp_curio, launch_tree, tmp_path, monkeypatch, make_archive, manifest_dict,
    ):
        """Only the package's handlers import it, so the shared interpreter
        does not hold it, and is not asked whether it imports. The package
        is not ready while its overlay does not hold the library, as after
        an install that was cut short, nor once the overlay is gone."""
        import shutil

        from utk_curio.backend.app.packages.infrastructure import pip_runner

        name, overlay = TestAnInstallOverACopyTakesBackItsOverlay._version_1_0_0_with_its_overlay(
            "7", tmp_path, monkeypatch, make_archive, manifest_dict)
        monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {d: f"{d} is not installed" for d in deps})

        assert not list(overlay.glob("*.dist-info")), "the overlay already records its library"
        assert self._opened("7", name) == {"packages": [name], "broken": []}

        _a_library_in(overlay, "ovl_dep", "")
        assert self._opened("7", name) == {"packages": [], "broken": []}

        shutil.rmtree(overlay)
        assert self._opened("7", name) == {"packages": [name], "broken": []}

    def test_the_installed_libraries_window_says_the_same(
        self, isolated, launch_tree, install_package, manifest_dict,
    ):
        """It marks a package's library that is not there."""
        for account in ("7", "8"):
            self._a_package_asking_for_it(install_package, manifest_dict, account)
        _a_library_in_the_tree("7", self.OWN, "")

        there = {account: [entry.installed for entry in libraries.package_derived(account)] for account in ("7", "8")}

        assert there == {"7": [True], "8": [False]}


class TestAnAddDecidesUnderTheTreesLock:
    """An add of a package decided what to install into the account's tree
    (``provisioning.provision_user_node_deps``) before it took the tree's
    lock, and with nothing to install it never took the lock at all. A
    removal holding the tree in another backend process could then take out
    a copy the add had just found there, and the added package's nodes were
    left with the image's."""

    def test_an_add_racing_a_removal_in_another_process_installs_what_the_removal_took_out(
        self, isolated, launch_tree, install_package, manifest_dict, tmp_path, monkeypatch,
    ):
        """The account holds ``ai.test.torch``, declaring ``torch>=2.6``, and
        ``ai.test.next-torch``, declaring ``torch>=2.99.0``, whose add put a
        torch 2.99 into the tree. Another process removes
        ``ai.test.next-torch`` from the account: its give-way holds the tree,
        finds the image's torch meets every range left, and stops before it
        takes the copy out. The add of ``ai.test.also-next-torch``, declaring
        ``torch>=2.99.0`` too, comes then, after that walk of the store."""
        from utk_curio.backend.app.packages import service as packages_service
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        from utk_curio.backend.tests._support.front_of_the_image import (
            OTHER_TORCH, held, offline_pip, the_images_torch,
        )
        from utk_curio.backend.tests._support.two_processes import Window, race

        image_torch = the_images_torch()
        offline_pip(monkeypatch, tmp_path / "wheelhouse")
        _no_import_probe(monkeypatch)
        user_key = "7"
        install_package(user_key, manifest_dict("ai.test.torch", python_deps={"torch": ">=2.6"}))
        removed = install_package(user_key, manifest_dict(
            "ai.test.next-torch", python_deps={"torch": f">={OTHER_TORCH.version}"})).manifest
        tree = _the_other_torch_in(user_key)
        window = Window()
        meets = pip_runner.copies_this_interpreter_meets

        def _decides_then_stops(declared, target_dir, *, keep=()):
            # The give-way's decision, made holding the tree, before it acts.
            names = meets(declared, target_dir, keep=keep)
            window.stop_here()
            return names

        monkeypatch.setattr(pip_runner, "copies_this_interpreter_meets", _decides_then_stops)

        def _the_add():
            added = install_package(user_key, manifest_dict(
                "ai.test.also-next-torch", python_deps={"torch": f">={OTHER_TORCH.version}"})).manifest
            return provisioning.provision_python_deps(user_key, added.dir_name, added)

        raced = race(
            window, lambda: packages_service.remove_package(user_key, removed.dir_name), _the_add, monkeypatch,
        )

        assert raced.child_exit == 0, raced.child_error
        left = held(tree)
        assert left.get("torch") == OTHER_TORCH.version, (
            f"the add of ai.test.also-next-torch, declaring torch>={OTHER_TORCH.version}, decided on account "
            f"{user_key}'s tree before a removal in another process took its torch out, and installed nothing: "
            f"the tree holds {left}, so its nodes import the image's torch {image_torch}, which it does not accept")
