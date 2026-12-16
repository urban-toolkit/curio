"""``install_manifest_dependencies`` routes deps; it does not union them.

``dep_destinations`` (backend_runtime, dev/97) is the one rule deciding where a
package's python deps belong. A backend-bearing package whose handlers read a
private overlay routes to ``"overlay"``: promoting it deliberately leaves the
shared interpreter alone.

The boot walk used to union every manifest it found under ``.curio/users/`` and
host-install the lot, which silently undid that boundary on the next restart —
including an unattended one after a host reboot. Worse, a version pin in one
user's manifest could then move a library every other user's nodes import;
``merge_python_deps`` only logs a conflict warning and pip has the last word.

These tests pin the routing, not the pip call: ``install_python_deps`` is
stubbed so nothing reaches the network.
"""
from __future__ import annotations

import errno
import json
import os

import pytest

from utk_curio.cli import dependencies as launcher
from utk_curio.backend.app.common.user_storage import GUEST_KEY, users_base

BASE_TEMPLATE = {
    "id": "demo-node",
    "label": "Demo",
    "category": "computation",
    "editor": "code",
    "engine": "python",
    "hasCode": True,
    "inputPorts": [],
    "outputPorts": [],
}


def _write_package(store: "object", dir_name: str, *, deps: dict,
                   backend: bool, python_template: bool, needs: dict | None = None) -> None:
    """A minimal installed package under ``<user>/packages/<dir_name>/``, or
    under a catalog's folder; *needs* is its ``dependencies.packages``.

    ``templates`` is always non-empty - the loader refuses an empty list, and a
    refused manifest is skipped by the walk, which would make these tests pass
    whatever the routing does. ``python_template=False`` therefore ships a
    *javascript* template: that is what makes ``has_warm_python`` false and
    routes a backend-bearing package to "overlay".
    """
    pkg = store / dir_name
    pkg.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": dir_name.split("@")[0],
        "version": "1.0.0",
        "name": dir_name,
        "publisher": "Test",
        "description": "fixture",
        "license": "MIT",
        # ``compatibility.major`` is required by the loader and is what the
        # ``<id>@<major>`` directory name encodes.
        "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
        "templates": [
            dict(BASE_TEMPLATE) if python_template
            else {**BASE_TEMPLATE, "id": "demo-js", "engine": "javascript"}
        ],
        "dependencies": {"js": {}, "packages": dict(needs or {}), "python": deps},
    }
    if backend:
        # The loader is strict about this shape: entry must be a .py under
        # backend/, and handlers a non-empty list of {"name": ...} objects. A
        # malformed one raises ManifestError and the walk skips the package
        # entirely — which would make these tests pass for the wrong reason.
        manifest["backend"] = {
            "entry": "backend/handler.py",
            "handlers": [{"name": "run"}],
        }
        # A backend-bearing package must declare this, or the loader refuses:
        # the install review surfaces server-side code before Apply.
        manifest["permissions"] = ["server-code"]
        (pkg / "backend").mkdir(parents=True, exist_ok=True)
        (pkg / "backend" / "handler.py").write_text(
            "def run(payload):" + chr(10) + "    return {}" + chr(10),
            encoding="utf-8",
        )
    (pkg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


@pytest.fixture
def launch_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    return tmp_path


@pytest.fixture
def installed(monkeypatch):
    """Capture what the launcher would have pip-installed."""
    calls: list[dict] = []
    monkeypatch.setattr(
        launcher, "install_manifest_dependencies",
        launcher.install_manifest_dependencies,
    )
    from utk_curio.backend.app.packages import service as packages_service
    from utk_curio.backend.app.packages.infrastructure import pip_runner
    # The launcher reads the facade (memo dev/143 B5: app code imports public
    # names from ``packages.service``), so that is the attribute to intercept.
    monkeypatch.setattr(
        packages_service, "install_python_deps",
        lambda merged, on_line=None: calls.append(dict(merged)),
    )
    # The post-install importability check spawns a real interpreter, so stub it
    # to "everything imports" here. The tests that care about it override this.
    monkeypatch.setattr(pip_runner, "import_failures", lambda deps: {})
    return calls


def _user_store(launch_cwd, user: str = "1"):
    """The store the boot walk will actually read, created.

    ``users_base()`` rather than a literal: under ``CURIO_TESTING`` — which the
    root conftest sets for this suite — the tree is ``.curio/test/users/``. A
    literal ``.curio/users`` here builds packages the walk never sees, and the
    negative tests in this file then pass against an empty store while proving
    nothing about the routing they claim to pin.
    """
    base = users_base()
    assert base.is_relative_to(launch_cwd.resolve()), (
        f"store root {base} escaped the tmp workspace {launch_cwd}"
    )
    store = base / user / "packages"
    store.mkdir(parents=True, exist_ok=True)
    return store


def test_overlay_routed_package_is_not_host_installed(launch_cwd, installed):
    """A backend-only package keeps its deps out of the shared interpreter."""
    _write_package(
        _user_store(launch_cwd), "acme.handlers@1",
        deps={"tabulate": ">=0.9"}, backend=True, python_template=False,
    )
    launcher.install_manifest_dependencies()
    merged = {k: v for call in installed for k, v in call.items()}
    assert "tabulate" not in merged, (
        "an overlay-routed package's deps were host-installed at boot, undoing "
        "the boundary its promotion established"
    )


def test_host_routed_package_is_still_installed(launch_cwd, installed):
    """A package with no backend surface serves the warm sandbox — still host."""
    _write_package(
        _user_store(launch_cwd), "acme.nodes@1",
        deps={"inflection": ">=0.5"}, backend=False, python_template=True,
    )
    launcher.install_manifest_dependencies()
    merged = {k: v for call in installed for k, v in call.items()}
    assert "inflection" in merged


def test_both_routed_package_is_installed(launch_cwd, installed):
    """Backend handlers plus a python node template: the sandbox needs it too."""
    _write_package(
        _user_store(launch_cwd), "acme.mixed@1",
        deps={"inflection": ">=0.5"}, backend=True, python_template=True,
    )
    launcher.install_manifest_dependencies()
    merged = {k: v for call in installed for k, v in call.items()}
    assert "inflection" in merged


def test_manifests_nested_inside_a_package_payload_are_ignored(
    launch_cwd, installed,
):
    """Only ``<user>/packages/<dir>/manifest.json`` is an installed package.

    The old ``rglob`` also matched manifests shipped *inside* a package's own
    files, which are payload, not installations.
    """
    store = _user_store(launch_cwd)
    _write_package(store, "acme.nodes@1", deps={}, backend=False,
                   python_template=True)
    nested = store / "acme.nodes@1" / "files" / "fixtures" / "acme.vendored@1"
    nested.mkdir(parents=True, exist_ok=True)
    (nested / "manifest.json").write_text(
        json.dumps({
            "id": "acme.vendored", "version": "1.0.0", "name": "vendored",
            "publisher": "Test", "description": "fixture", "license": "MIT",
            "compatibility": {"curioRuntime": ">=0.5.0", "major": 1},
            "templates": [dict(BASE_TEMPLATE)],
            "dependencies": {"js": {}, "packages": {},
                             "python": {"cowsay": ">=6"}},
        }),
        encoding="utf-8",
    )
    launcher.install_manifest_dependencies()
    merged = {k: v for call in installed for k, v in call.items()}
    assert "cowsay" not in merged


def test_what_the_launcher_installs_is_not_noted_for_a_removal_to_take_back(launch_cwd, installed, monkeypatch):
    """The record of what Curio's pip installed into this interpreter, the
    only libraries a removal takes back from it, is a file a restart keeps
    (``pip_runner.installed_here``). The launcher's install at a start, of
    what the installed manifests declare, the shipped catalog's libraries
    among it, stays out of it (``pip_runner.not_noted``): those are the
    start's, which a removal leaves where they are. The stand-in for pip
    notes what it is handed as the real installer notes what it installs
    fresh."""
    from utk_curio.backend.app.packages import service as packages_service
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    record = pip_runner._pip_state(create=False) / pip_runner._INSTALLED_HERE
    noted: list[dict] = []

    def _installs_fresh(merged, on_line=None):
        noted.append(dict(merged))
        pip_runner._note_installed_here(list(merged))

    monkeypatch.setattr(packages_service, "install_python_deps", _installs_fresh)
    _write_package(
        _user_store(launch_cwd), "acme.nodes@1",
        deps={"inflection": ">=0.5"}, backend=False, python_template=True,
    )

    launcher.install_manifest_dependencies()

    assert any("inflection" in call for call in noted), noted
    assert not record.exists(), record.read_text(encoding="utf-8")
    pip_runner._note_installed_here(["inflection"])
    assert record.is_file(), "the stand-in's note writes no record, so this test shows nothing"


class TestBrokenInstallIsReported:
    """pip exiting 0 is not the same as the library working.

    A wheel whose native extension cannot load - a rasterio built against a
    different GDAL is the everyday case on Windows - records a perfectly good
    version. pip then reports "already satisfied" on every subsequent start and
    changes nothing, so setup looked clean and the first sign of trouble was a
    raw ImportError from whichever node happened to run first.
    """

    @staticmethod
    def _package(launch_cwd):
        _write_package(
            _user_store(launch_cwd), "acme.geo@1",
            deps={"rasterio": ">=1.3"}, backend=False, python_template=True,
        )

    def test_a_dep_that_installs_but_cannot_import_is_warned_about(
        self, launch_cwd, installed, monkeypatch, capsys
    ):
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        self._package(launch_cwd)
        monkeypatch.setattr(
            pip_runner, "import_failures",
            lambda deps: {"rasterio": "ImportError: DLL load failed"},
        )

        launcher.install_manifest_dependencies(block_on_verify=True)

        err = capsys.readouterr().err
        assert "rasterio" in err
        assert "cannot be imported" in err
        # The reason matters as much as the name: "it is broken" sends the
        # operator to pip, "DLL load failed" sends them to their GDAL.
        assert "DLL load failed" in err

    def test_a_working_dep_says_nothing(
        self, launch_cwd, installed, monkeypatch, capsys
    ):
        self._package(launch_cwd)
        launcher.install_manifest_dependencies(block_on_verify=True)
        assert "cannot be imported" not in capsys.readouterr().err

    def test_a_broken_dep_does_not_stop_the_boot(
        self, launch_cwd, installed, monkeypatch
    ):
        """Warn, do not exit: the nodes that avoid the library still work, and
        the fix is usually outside pip."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        self._package(launch_cwd)
        monkeypatch.setattr(
            pip_runner, "import_failures",
            lambda deps: {"rasterio": "ImportError: DLL load failed"},
        )

        launcher.install_manifest_dependencies(block_on_verify=True)  # no SystemExit

    def test_a_probe_that_cannot_run_is_itself_reported(
        self, launch_cwd, installed, monkeypatch, capsys
    ):
        """A failed check must not masquerade as a clean bill of health."""
        from utk_curio.backend.app.packages.infrastructure import pip_runner
        self._package(launch_cwd)

        def _boom(deps):
            raise OSError("no interpreter")

        monkeypatch.setattr(pip_runner, "import_failures", _boom)

        launcher.install_manifest_dependencies(block_on_verify=True)

        assert "Could not verify" in capsys.readouterr().err

    def test_start_does_not_wait_for_the_probe(
        self, launch_cwd, installed, monkeypatch
    ):
        """The default path must not add the probe's cost to every boot.

        Importing the twelve builtin data-ops libraries in one subprocess takes
        about 19 seconds here, so the check runs on a daemon thread and the
        warning lands while the servers come up. A regression to a blocking
        call would be invisible except as a slower start, which is exactly the
        kind of thing nobody attributes to the right commit.
        """
        import threading
        from utk_curio.backend.app.packages.infrastructure import pip_runner

        self._package(launch_cwd)
        entered = threading.Event()
        release = threading.Event()

        def _slow(deps):
            entered.set()
            release.wait(5)
            return {}

        monkeypatch.setattr(pip_runner, "import_failures", _slow)

        launcher.install_manifest_dependencies()  # returns while _slow blocks

        assert entered.wait(5), "the probe never ran"
        release.set()


# ── #332: under isolation the walk installs per user, not once for everyone ──


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setenv("CURIO_ISOLATION", "fork")


@pytest.fixture
def in_process(monkeypatch):
    monkeypatch.setenv("CURIO_ISOLATION", "off")


@pytest.fixture
def installed_per_user(monkeypatch):
    """Capture what the launcher would install, and into whose tree."""
    calls: list[tuple[dict, str]] = []
    from utk_curio.backend.app.packages.infrastructure import pip_runner
    monkeypatch.setattr(
        pip_runner, "install_python_deps_to_target",
        lambda merged, target, on_line=None, in_front=False: calls.append((dict(merged), str(target))),
    )
    return calls


def test_the_existing_routing_is_what_happens_without_isolation(
    launch_cwd, installed, installed_per_user, in_process,
):
    """The three tests above run in this world; this states it outright."""
    _write_package(
        _user_store(launch_cwd), "acme.nodes@1",
        deps={"inflection": ">=0.5"}, backend=False, python_template=True,
    )
    launcher.install_manifest_dependencies()

    merged = {k: v for call in installed for k, v in call.items()}
    assert "inflection" in merged
    assert installed_per_user == [], "nothing should reach a per-user tree"


def test_with_isolation_a_users_deps_go_to_their_own_tree(
    launch_cwd, installed, installed_per_user, isolated,
):
    _write_package(
        _user_store(launch_cwd, "7"), "acme.nodes@1",
        deps={"inflection": ">=0.5"}, backend=False, python_template=True,
    )
    launcher.install_manifest_dependencies()

    assert len(installed_per_user) == 1
    deps, target = installed_per_user[0]
    assert "inflection" in deps
    assert target.endswith(os.path.join("users", "7"))
    host = {k: v for call in installed for k, v in call.items()}
    assert "inflection" not in host


def test_two_users_needing_the_same_library_each_get_it(
    launch_cwd, installed, installed_per_user, isolated,
):
    """The dedupe that made the merged host walk cheap is wrong here: the
    library has to land in both trees, not in whichever the glob reached
    first."""
    for user in ("7", "8"):
        _write_package(
            _user_store(launch_cwd, user), "acme.nodes@1",
            deps={"inflection": ">=0.5"}, backend=False, python_template=True,
        )
    launcher.install_manifest_dependencies()

    targets = sorted(t for _deps, t in installed_per_user)
    assert len(targets) == 2 and targets[0] != targets[1]
    assert all("inflection" in deps for deps, _t in installed_per_user)


def test_one_users_broken_manifest_does_not_stop_the_boot(
    launch_cwd, installed, isolated, monkeypatch,
):
    """Best-effort per user. The failure belongs to whoever installed that
    package; everyone else's instance still comes up."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    done: list[str] = []

    def _maybe_fail(merged, target, on_line=None, in_front=False):
        if os.path.basename(target) == "7":
            raise pip_runner.PipInstallError("no such distribution")
        done.append(os.path.basename(target))

    monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _maybe_fail)
    for user in ("7", "8"):
        _write_package(
            _user_store(launch_cwd, user), "acme.nodes@1",
            deps={"inflection": ">=0.5"}, backend=False, python_template=True,
        )
    launcher.install_manifest_dependencies()

    assert done == ["8"]


def test_one_account_whose_tree_cannot_be_made_does_not_stop_the_boot(
    launch_cwd, installed, installed_per_user, isolated, monkeypatch,
):
    """Best-effort per user too where an account's tree cannot be made, as
    where a link stands in place of a folder made for it
    (``make_user_node_overlay_dir``): that account's libraries are left out
    of the start, whose log names the account and the error, and every other
    account's still install."""
    from utk_curio.backend.app.packages.infrastructure import backend_runtime

    real = backend_runtime.make_user_node_overlay_dir

    def _made(user_key):
        if user_key == "7":
            tree = backend_runtime.user_node_overlay_dir(user_key)
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(tree))
        return real(user_key)

    monkeypatch.setattr(backend_runtime, "make_user_node_overlay_dir", _made)
    logged: list[str] = []
    monkeypatch.setattr(launcher, "log_error", logged.append)
    for user in ("7", "8"):
        _write_package(
            _user_store(launch_cwd, user), "acme.nodes@1",
            deps={"inflection": ">=0.5"}, backend=False, python_template=True,
        )
    launcher.install_manifest_dependencies()

    assert [os.path.basename(target) for _deps, target in installed_per_user] == ["8"]
    about_7 = [line for line in logged if "user 7" in line]
    assert len(about_7) == 1 and os.strerror(errno.ENOTDIR) in about_7[0], logged


@pytest.mark.parametrize("step", [
    pytest.param("pip", id="its-pip-run"),
    pytest.param("look-over", id="its-look-over"),
])
def test_one_accounts_error_of_another_kind_does_not_stop_the_boot(
    launch_cwd, installed, installed_per_user, isolated, monkeypatch, step,
):
    """Best-effort per user for any error of one account's install, not only
    pip's failing: an error of its pip run, as too many open files, or of the
    look-over before it, as a range that cannot be read, leaves that
    account's libraries out of the start, with the line of a failed install
    in the start's log, and every other account's still install."""
    from utk_curio.backend.app.packages import service as packages_service
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    error: Exception
    if step == "pip":
        error = OSError(errno.EMFILE, os.strerror(errno.EMFILE))
        record = pip_runner.install_python_deps_to_target

        def _install(merged, target, on_line=None, in_front=False):
            if os.path.basename(target) == "7":
                raise error
            return record(merged, target, on_line=on_line, in_front=in_front)

        monkeypatch.setattr(pip_runner, "install_python_deps_to_target", _install)
    else:
        error = ValueError("Invalid specifier: '>=0.5.*'")
        real = packages_service.give_way_to_the_image

        def _look_over(user_key):
            if user_key == "7":
                raise error
            return real(user_key)

        monkeypatch.setattr(packages_service, "give_way_to_the_image", _look_over)
    logged: list[str] = []
    monkeypatch.setattr(launcher, "log_error", logged.append)
    for user in ("7", "8"):
        _write_package(
            _user_store(launch_cwd, user), "acme.nodes@1",
            deps={"inflection": ">=0.5"}, backend=False, python_template=True,
        )
    launcher.install_manifest_dependencies()

    assert [os.path.basename(target) for _deps, target in installed_per_user] == ["8"]
    assert [line for line in logged if "user 7" in line] == [
        f"[Setup] Node dep install failed for user 7: {error}"
    ]


def test_an_overlay_routed_package_stays_out_of_the_user_tree_too(
    launch_cwd, installed, installed_per_user, isolated,
):
    """Handler deps are per-package state either way. Isolation moved where
    NODE code's environment is; a backend-only package has none."""
    _write_package(
        _user_store(launch_cwd, "7"), "acme.handlers@1",
        deps={"tabulate": ">=0.9"}, backend=True, python_template=False,
    )
    launcher.install_manifest_dependencies()

    assert installed_per_user == []


# ── manifest_requirements: the same walk's list, for CI's image build ──


@pytest.mark.parametrize("examples", ["0", "1"])
def test_the_list_is_what_the_walk_hands_pip(
    launch_cwd, installed, in_process, monkeypatch, examples,
):
    """CI's image installs ``manifest_requirements()`` in a layer of its own,
    then runs setup, which must find nothing left to install. So the list is
    what ``install_manifest_dependencies`` hands pip, one requirement per
    library as pip reads it, from the same walk: the catalog's packages (with
    CURIO_SEED_EXAMPLES=1 the examples' too) and a user's host-routed one."""
    from utk_curio.backend.app.packages.infrastructure.pip_runner import pip_requirement

    monkeypatch.setenv("CURIO_SEED_EXAMPLES", examples)
    _write_package(
        _user_store(launch_cwd), "acme.nodes@1",
        deps={"inflection": "^0.5"}, backend=False, python_template=True,
    )
    launcher.install_manifest_dependencies()
    merged = {k: v for call in installed for k, v in call.items()}

    listed = launcher.manifest_requirements()

    assert listed == sorted(pip_requirement(name, spec) for name, spec in merged.items())
    assert [req for req in listed if req.startswith("inflection")], "the user's library is missing"
    assert not [req for req in listed if "^" in req], "a caret pip cannot read is left in the list"
    assert len(listed) > 1, "the catalog's own libraries are missing"


def test_listing_installs_nothing(launch_cwd, installed, installed_per_user, isolated):
    """The list walks a user's store too, and installs nothing, on the host or
    in a user's tree. Under isolation a user's libraries belong in that user's
    tree, not in this interpreter, so they are not in the list."""
    _write_package(
        _user_store(launch_cwd, "7"), "acme.nodes@1",
        deps={"inflection": ">=0.5"}, backend=False, python_template=True,
    )

    listed = launcher.manifest_requirements()

    assert installed == [] and installed_per_user == []
    assert not [req for req in listed if req.startswith("inflection")]


# ── --guest-packages: their libraries install at launch, for every account ──


@pytest.fixture
def guest_catalog(tmp_path, monkeypatch):
    """A shared catalog of this module's own, the one ``--packages-root``
    names, which the backend copies a guest package from."""
    root = tmp_path / "catalog"
    root.mkdir()
    monkeypatch.setenv("CURIO_PACKAGES_ROOT", str(root))
    monkeypatch.delenv("CURIO_GUEST_PACKAGES", raising=False)
    return root


def test_a_guest_packages_libraries_install_at_launch_with_those_of_the_packages_it_needs(
    launch_cwd, installed, in_process, guest_catalog, monkeypatch,
):
    """With the examples' libraries, into the interpreter every account's
    nodes import from, so no hosted guest installs any; without the flag,
    not."""
    _write_package(guest_catalog, "acme.base@1", deps={"tabulate": ">=0.9"}, backend=False, python_template=True)
    _write_package(
        guest_catalog, "acme.tracker@1", deps={"inflection": ">=0.5"}, backend=False, python_template=True,
        needs={"acme.base@1": "*"},
    )

    launcher.install_manifest_dependencies()
    without = {name for call in installed for name in call}
    installed.clear()
    monkeypatch.setenv("CURIO_GUEST_PACKAGES", "acme.tracker@1")
    launcher.install_manifest_dependencies()
    named = {name for call in installed for name in call}

    assert not {"inflection", "tabulate"} & without
    assert {"inflection", "tabulate"} <= named


def test_with_isolation_a_store_copy_of_a_package_the_launch_installs_for_everyone_adds_nothing_to_its_tree(
    launch_cwd, installed, installed_per_user, isolated, guest_catalog, monkeypatch,
):
    """Under isolation an account's nodes import its own tree, then the
    interpreter the launch installs the examples' and the guest packages'
    libraries into. A store's copy of such a package, with the same
    libraries, adds nothing to its account's tree: ``pip --target`` ignores
    what the interpreter holds, so every start downloaded them again, into
    each account's tree, the shared guest's among them. A copy whose
    libraries differ still goes to its account's tree."""
    deps = {"inflection": ">=0.5"}
    _write_package(guest_catalog, "acme.tracker@1", deps=deps, backend=False, python_template=True)
    for user in (GUEST_KEY, "7"):
        _write_package(_user_store(launch_cwd, user), "acme.tracker@1", deps=deps, backend=False, python_template=True)
    _write_package(
        _user_store(launch_cwd, "8"), "acme.tracker@1", deps={**deps, "tabulate": ">=0.9"},
        backend=False, python_template=True,
    )
    monkeypatch.setenv("CURIO_GUEST_PACKAGES", "acme.tracker@1")

    launcher.install_manifest_dependencies()

    assert "inflection" in {name for call in installed for name in call}
    trees = {os.path.basename(target): set(tree_deps) for tree_deps, target in installed_per_user}
    assert trees == {"8": {"inflection", "tabulate"}}, trees


# ── An account's tree in front of the image's libraries: the image's win ──


def _account_tree(launch_cwd, monkeypatch, user: str):
    """*user*'s own node libraries, in this test's workspace: the suite's
    conftest names one shared data folder for every test, and with it one
    tree per account for the whole session."""
    from utk_curio.backend.app.packages.infrastructure import backend_runtime

    monkeypatch.setenv("CURIO_SHARED_DATA", str(launch_cwd / ".curio" / "data"))
    tree = backend_runtime.user_node_overlay_dir(user)
    assert tree.is_relative_to(launch_cwd.resolve()), f"account {user}'s tree {tree} is outside {launch_cwd}"
    return tree


def test_a_start_puts_no_torch_of_its_own_in_an_accounts_tree_whose_range_the_images_meets(
    launch_cwd, installed, isolated, tmp_path, monkeypatch,
):
    """Under isolation each start installs every account's package libraries
    into the account's own tree, which its nodes import in front of the
    image's. ``pip --target`` ignores what the image holds, so a package
    declaring ``torch>=2.6``, as the Discovery Catalog's Hugging Face models
    do, or a library that requires it, got a torch of its own at every start,
    for that account's nodes in front of the image's CUDA torch. Here the
    package declares both, with the real pip offline: the image's torch meets
    the range, and the start puts into the tree only the library the image
    lacks."""
    from utk_curio.backend.tests._support.front_of_the_image import (
        NEEDS_TORCH, held, offline_pip, the_images_torch,
    )

    image_torch = the_images_torch()
    offline_pip(monkeypatch, tmp_path / "wheelhouse")
    account_tree = _account_tree(launch_cwd, monkeypatch, "7")
    _write_package(
        _user_store(launch_cwd, "7"), "acme.model@1",
        deps={"torch": ">=2.6", NEEDS_TORCH.dist: f"=={NEEDS_TORCH.version}"}, backend=False, python_template=True,
    )

    launcher.install_manifest_dependencies()

    tree = held(account_tree)
    assert "torch" not in tree, (
        f"the start put torch {tree.get('torch')} into account 7's tree, in front of the image's {image_torch}")
    assert tree == {NEEDS_TORCH.dist: NEEDS_TORCH.version}, tree


def test_a_start_takes_out_a_torch_an_earlier_start_put_in_front_of_the_images(
    launch_cwd, installed, isolated, tmp_path, monkeypatch,
):
    """A tree an earlier start filled keeps its torch: not installing it again
    leaves it in front of the image's. A start takes out of an account's tree
    the copy of a library its packages declare where the image's meets every
    range they declare it at."""
    from utk_curio.backend.tests._support.front_of_the_image import (
        OTHER_TORCH, held, offline_pip, the_images_torch,
    )
    from utk_curio.backend.tests._support.offline_wheels import unpack_wheel

    image_torch = the_images_torch()
    offline_pip(monkeypatch, tmp_path / "wheelhouse")
    _write_package(
        _user_store(launch_cwd, "7"), "acme.model@1", deps={"torch": ">=2.6"}, backend=False, python_template=True,
    )
    tree = _account_tree(launch_cwd, monkeypatch, "7")
    unpack_wheel(OTHER_TORCH, tree)
    assert held(tree) == {"torch": OTHER_TORCH.version}

    launcher.install_manifest_dependencies()

    left = held(tree)
    assert "torch" not in left, (
        f"account 7's tree still holds torch {left.get('torch')} in front of the image's {image_torch}")


def test_a_start_keeps_a_torch_the_accounts_own_list_names(
    launch_cwd, installed, isolated, tmp_path, monkeypatch,
):
    """A library the account installed itself, in Installed libraries, is its
    own choice: a start leaves its copy in the tree, though a package of the
    account's declares it at a range the image's meets."""
    from utk_curio.backend.app.packages.application import libraries
    from utk_curio.backend.tests._support.front_of_the_image import OTHER_TORCH, held, offline_pip
    from utk_curio.backend.tests._support.offline_wheels import unpack_wheel

    offline_pip(monkeypatch, tmp_path / "wheelhouse")
    _write_package(
        _user_store(launch_cwd, "7"), "acme.model@1", deps={"torch": ">=2.6"}, backend=False, python_template=True,
    )
    libraries.add_library("7", "python", f"torch=={OTHER_TORCH.version}")
    tree = _account_tree(launch_cwd, monkeypatch, "7")
    unpack_wheel(OTHER_TORCH, tree)

    launcher.install_manifest_dependencies()

    assert held(tree) == {"torch": OTHER_TORCH.version}
