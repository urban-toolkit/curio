"""``--dev`` picks the frontend server; without it the built bundle is served.

The default used to be the other way round: ``curio.py`` set ``CURIO_DEV=1``
itself, so every launch from a checkout got webpack-dev-server and its
development bundle -- 30 MB of unminified JavaScript the browser parses on every
load, against 9 MB for the built one. Now ``--dev`` is opt-in.

``CURIO_DEV`` stays the underlying switch because three other launchers set it
directly and must keep working: the Dockerfile pins 0, ``scripts/test.sh`` and
the e2e fixtures pin 1 so the suite tests the in-tree frontend rather than a
stale ``dist/``. So an inherited value has to survive a launch without the flag.
"""
from __future__ import annotations

import json
import os
import signal
from types import SimpleNamespace

import pytest

import utk_curio.main as main
from utk_curio.cli import frontend_build, logs
from utk_curio.cli.frontend_build import NODE_MAJOR


def _resolve(dev_flag: bool, inherited: str | None, monkeypatch):
    """Run main()'s CURIO_DEV resolution in isolation."""
    monkeypatch.delenv("CURIO_DEV", raising=False)
    if inherited is not None:
        monkeypatch.setenv("CURIO_DEV", inherited)
    # Mirrors the block right after parse_args().
    if dev_flag:
        os.environ["CURIO_DEV"] = "1"
    else:
        os.environ.setdefault("CURIO_DEV", "0")
    return os.environ["CURIO_DEV"]


def test_default_is_the_built_bundle(monkeypatch):
    assert _resolve(dev_flag=False, inherited=None, monkeypatch=monkeypatch) == "0"


def test_flag_turns_the_dev_server_on(monkeypatch):
    assert _resolve(dev_flag=True, inherited=None, monkeypatch=monkeypatch) == "1"


def test_inherited_value_survives_without_the_flag(monkeypatch):
    # scripts/test.sh and the e2e fixtures rely on exactly this.
    assert _resolve(dev_flag=False, inherited="1", monkeypatch=monkeypatch) == "1"


def test_flag_beats_an_inherited_zero(monkeypatch):
    assert _resolve(dev_flag=True, inherited="0", monkeypatch=monkeypatch) == "1"


@pytest.mark.parametrize("flag", ["--dev", "--force-rebuild", "--force-db-init"])
def test_flags_exist_regardless_of_dev_mode(flag, monkeypatch, capsys):
    """--force-rebuild used to be registered only when CURIO_DEV=1.

    That was circular once --dev became opt-in: the flag that rebuilds the
    bundle the default mode serves would have needed --dev to exist at all.
    """
    monkeypatch.setenv("CURIO_DEV", "0")
    monkeypatch.setattr("sys.argv", ["curio.py", "--help"])
    with pytest.raises(SystemExit):
        main.main()
    assert flag in capsys.readouterr().out


def _keep_main_to_itself(monkeypatch):
    """What main() changes outside itself, put back after the test: its
    signal handlers, CURIO_DEV, the verbosity, the launcher's log and the
    environment it hands the servers."""
    monkeypatch.setattr(main, "signal", SimpleNamespace(
        SIGINT=signal.SIGINT, SIGTERM=signal.SIGTERM, signal=lambda *args: None,
    ))
    monkeypatch.setenv("CURIO_DEV", "0")
    monkeypatch.setattr(logs, "verbosity", logs.verbosity)
    monkeypatch.setattr(main, "setup_logging", lambda server: None)
    monkeypatch.setattr(main, "set_environment_variables", lambda **kwargs: None)


def _help_lines(flag, monkeypatch, capsys):
    """The lines of ``curio.py --help`` that name *flag*, the usage's left
    out: its own help and its line among the examples."""
    _keep_main_to_itself(monkeypatch)
    monkeypatch.setattr("sys.argv", ["curio.py", "--help"])
    with pytest.raises(SystemExit):
        main.main()
    lines = [
        line for line in capsys.readouterr().out.splitlines()
        if flag in line and f"[{flag}]" not in line
    ]
    assert len(lines) == 2, lines
    return lines


def test_force_db_init_says_it_applies_the_migrations(monkeypatch, capsys):
    """With no command, --force-db-init applies the migrations the database
    lacks and exits (``start_backend(no_server=True)``). It deletes nothing,
    so neither its help nor its example calls it a re-initialization."""
    for line in _help_lines("--force-db-init", monkeypatch, capsys):
        assert "migrations" in line, line
        assert "re-initializ" not in line.lower(), line


@pytest.mark.parametrize("flag", ["--force-rebuild", "--force-db-init"])
def test_no_force_flag_asks_for_dev_mode(flag, monkeypatch, capsys):
    """Neither force flag depends on --dev (the comment above main()'s branch
    with no command), so no line of --help ties one to dev mode."""
    for line in _help_lines(flag, monkeypatch, capsys):
        assert "dev mode" not in line.lower(), line


def test_force_db_init_logs_that_it_applies_the_migrations(monkeypatch):
    logged, started = [], []
    _keep_main_to_itself(monkeypatch)
    monkeypatch.setattr("sys.argv", ["curio.py", "--force-db-init"])
    monkeypatch.setattr(main, "log_info", lambda message, *args, **kwargs: logged.append(message))
    monkeypatch.setattr(main, "start_backend", lambda *args, **kwargs: started.append(kwargs))

    with pytest.raises(SystemExit) as exited:
        main.main()

    assert exited.value.code == 0
    assert started == [{"no_server": True}]
    assert any("migrations" in message for message in logged), logged
    assert not any("re-initializ" in message.lower() for message in logged), logged


@pytest.fixture
def checkout(monkeypatch, tmp_path):
    """A frontend tree at tmp_path, with the build script this repo ships."""
    monkeypatch.setattr(frontend_build, "_frontend_dir", lambda: str(tmp_path))
    monkeypatch.delenv("BACKEND_URL", raising=False)
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"build": "webpack --mode production && npm run x"}}),
        encoding="utf-8",
    )
    return tmp_path


#: The Autark data compiler a build writes beside the page
#: (``common/autk_data_compiler.COMPILER_NAME``).
COMPILER_NAME = "autk-data-compile.cjs"


def _build(root, stamp: str | None, *, compiler: bool = True):
    (root / "dist").mkdir(exist_ok=True)
    (root / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    if compiler:
        (root / "dist" / COMPILER_NAME).write_text("the Autark data compiler", encoding="utf-8")
    if stamp is not None:
        (root / "dist" / frontend_build.BUILD_STAMP).write_text(stamp, encoding="utf-8")


def test_no_source_means_no_build(monkeypatch, tmp_path):
    """The container ships dist/ and no package.json; it must never run npm."""
    monkeypatch.setattr(frontend_build, "_frontend_dir", lambda: str(tmp_path))
    assert frontend_build._frontend_needs_build() is False


class _PastTheArguments(Exception):
    """main() went on past its checks of the arguments, to set up its log."""


def _until_the_log(monkeypatch, tmp_path, *argv):
    """main() on *argv* where a pip install has its frontend, the built page
    without its source, stopped where it sets up its log, after every check
    of its arguments."""
    _keep_main_to_itself(monkeypatch)
    monkeypatch.setattr(frontend_build, "_frontend_dir", lambda: str(tmp_path))
    _build(tmp_path, "production\n")

    def past(server):
        raise _PastTheArguments

    monkeypatch.setattr(main, "setup_logging", past)
    monkeypatch.setattr("sys.argv", ["curio.py", *argv])
    main.main()


@pytest.mark.parametrize("argv", [
    ("--force-rebuild",),
    ("start", "--dev"),
    ("start", "--force-rebuild"),
    ("start", "frontend", "--dev"),
])
def test_a_pip_install_refuses_to_build_its_page_before_anything_starts(argv, monkeypatch, tmp_path, capsys):
    """With no source to build from, a start or a rebuild that would build the
    page stops at its arguments, before it sets anything up or starts a server."""
    with pytest.raises(SystemExit) as exited:
        _until_the_log(monkeypatch, tmp_path, *argv)

    assert exited.value.code == 2
    error = capsys.readouterr().err
    assert frontend_build.NO_SOURCE_TO_BUILD in error, error


@pytest.mark.parametrize("argv", [
    ("start",),
    ("start", "backend", "--dev"),
    ("start", "sandbox", "--force-rebuild"),
    ("setup", "--force-rebuild"),
    ("--force-db-init",),
])
def test_a_pip_install_starts_what_builds_no_page(argv, monkeypatch, tmp_path):
    """A start serves the page the package carries as built, and a server
    other than the frontend's, setup and --force-db-init build no page, so
    none of them stops."""
    with pytest.raises(_PastTheArguments):
        _until_the_log(monkeypatch, tmp_path, *argv)


def test_fresh_checkout_builds(checkout):
    assert frontend_build._frontend_needs_build() is True
    assert "not found" in frontend_build._build_stamp_reason()


def test_current_build_is_reused(checkout):
    _build(checkout, "production\n")
    assert frontend_build._build_stamp_reason() is None
    assert frontend_build._frontend_needs_build() is False


def test_a_build_without_the_autark_data_compiler_rebuilds(checkout):
    """A run on the server compiles an Autark data node with the compiler the
    build writes beside the page, so a build made before it was part of the
    build is not reused."""
    from utk_curio.common.autk_data_compiler import COMPILER_NAME as written

    assert written == COMPILER_NAME
    _build(checkout, "production\n", compiler=False)
    assert frontend_build._build_stamp_reason() == "the Autark data compiler is not built"
    assert frontend_build._frontend_needs_build() is True

    _build(checkout, "production\n")
    assert frontend_build._build_stamp_reason() is None


def test_unrecorded_mode_rebuilds(checkout):
    """A build with no mode on record may be a 28 MB development bundle.

    Nothing else about it looks out of date, so it would otherwise be served
    forever.
    """
    _build(checkout, "")
    assert "mode" in frontend_build._build_stamp_reason()
    assert frontend_build._frontend_needs_build() is True


def test_development_bundle_rebuilds(checkout):
    _build(checkout, "development\n")
    assert frontend_build._build_stamp_reason() == "built in development mode, need production"


def test_a_new_backend_address_reuses_the_build(checkout, monkeypatch):
    """The frontend server writes the backend address into the page, so a build
    serves any address and --backend-port or --backend-url need no rebuild."""
    _build(checkout, "production\n")
    monkeypatch.setenv("BACKEND_URL", "http://127.0.0.1:5002")
    assert frontend_build._build_stamp_reason() is None

    monkeypatch.setenv("BACKEND_URL", "https://curio.example.org/app/api")
    assert frontend_build._build_stamp_reason() is None
    assert frontend_build._frontend_needs_build() is False


def test_mode_is_read_from_the_build_script(checkout):
    assert frontend_build._frontend_build_mode() == "production"
    (checkout / "package.json").write_text(
        json.dumps({"scripts": {"build": "webpack --mode development"}}),
        encoding="utf-8",
    )
    assert frontend_build._frontend_build_mode() == "development"


def test_written_stamp_reads_back_as_current(checkout):
    _build(checkout, None)
    frontend_build._write_build_stamp()
    assert frontend_build._build_stamp_reason() is None


def test_stale_tree_is_reinstalled_and_the_bundle_survives(checkout, monkeypatch):
    """A Node major change invalidates the install, not the emitted bundle.

    check_install_build is the one place that repairs the tree, so an unbuilt
    start routes through it too (``_frontend_tree_is_stale`` in the gate). It
    must reinstall without dropping a current dist/: which Node ran webpack
    does not change the JavaScript it emitted, and rebuilding costs minutes.
    """
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(frontend_build, "_read_node_version", lambda: (f"v{NODE_MAJOR}.0.0", NODE_MAJOR))
    ran = []
    monkeypatch.setattr(frontend_build.subprocess, "run", lambda cmd, **kw: ran.append(cmd))
    _build(checkout, "production\n\n")
    (checkout / "dist" / "bundle.js").write_text("the bundle", encoding="utf-8")
    (checkout / "node_modules").mkdir()
    (checkout / "node_modules" / frontend_build.NODE_STAMP).write_text("24", encoding="utf-8")
    (checkout / "node_modules" / "marker").write_text("x", encoding="utf-8")

    assert frontend_build._frontend_tree_is_stale() is True
    cwd = os.getcwd()
    try:
        frontend_build.check_install_build(str(checkout))
    finally:
        os.chdir(cwd)

    assert not (checkout / "node_modules" / "marker").exists()   # tree reinstalled
    assert ["npm", "install"] in ran
    assert ["npm", "run", "build"] not in ran                    # bundle kept
    assert (checkout / "dist" / "bundle.js").read_text() == "the bundle"
    assert (checkout / "node_modules" / frontend_build.NODE_STAMP).read_text() == str(NODE_MAJOR)


def test_force_rebuild_still_drops_the_bundle(checkout, monkeypatch):
    """--force-rebuild is an explicit ask to redo everything, bundle included."""
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(frontend_build, "_read_node_version", lambda: (f"v{NODE_MAJOR}.0.0", NODE_MAJOR))
    ran = []
    monkeypatch.setattr(frontend_build.subprocess, "run", lambda cmd, **kw: ran.append(cmd))
    _build(checkout, "production\n\n")

    cwd = os.getcwd()
    try:
        frontend_build.check_install_build(str(checkout), force_rebuild=True)
    finally:
        os.chdir(cwd)

    assert ["npm", "run", "build"] in ran
    assert not (checkout / "dist" / "index.html").exists() or ran.count(["npm", "install"]) == 1


def test_matching_tree_is_not_stale(checkout, monkeypatch):
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(frontend_build, "_read_node_version", lambda: (f"v{NODE_MAJOR}.0.0", NODE_MAJOR))
    (checkout / "node_modules").mkdir()
    (checkout / "node_modules" / frontend_build.NODE_STAMP).write_text(str(NODE_MAJOR), encoding="utf-8")
    assert frontend_build._frontend_tree_is_stale() is False


def test_missing_tree_is_not_stale(checkout, monkeypatch):
    """Absent is deliberate: obvious when it bites, and 1.6 GB to undo.

    It is also what the container and pip look like, and neither may run npm.
    """
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(frontend_build, "_read_node_version", lambda: (f"v{NODE_MAJOR}.0.0", NODE_MAJOR))
    assert frontend_build._frontend_tree_is_stale() is False


def test_without_node_nothing_is_stale(checkout, monkeypatch):
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: None)
    (checkout / "node_modules").mkdir()
    (checkout / "node_modules" / frontend_build.NODE_STAMP).write_text("24", encoding="utf-8")
    assert frontend_build._frontend_tree_is_stale() is False


def test_old_node_refuses_to_start(monkeypatch, capsys):
    """An out-of-date Node is a broken install, not a degraded one.

    The sandbox runs autk-db in it (Autark data nodes die mid-download on 24)
    and every npm script fails against it, so nothing starts.
    """
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(frontend_build, "_read_node_version", lambda: ("v24.9.0", 24))

    with pytest.raises(SystemExit) as exit_info:
        frontend_build._require_supported_node()

    # Non-zero: clean_shutdown's 0 would tell a script the stack came up.
    assert exit_info.value.code == 1
    assert f"requires Node.js {NODE_MAJOR} or newer" in capsys.readouterr().err


def test_supported_node_starts(monkeypatch):
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(frontend_build, "_read_node_version", lambda: (f"v{NODE_MAJOR}.0.0", NODE_MAJOR))
    frontend_build._require_supported_node()


def test_no_node_at_all_starts(monkeypatch):
    """A Python-only session is fine; there is no wrong version to object to."""
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: None)
    frontend_build._require_supported_node()
