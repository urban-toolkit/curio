"""What pip runs as, and whether it is allowed to build (#309 residual 2).

Gating decides *who* may trigger an install. It says nothing about what the
install then executes. ``pip install --target`` is a plain subprocess of the
backend process, so an sdist's ``setup.py`` runs as the backend user with the
backend's privileges and no limits, whatever ``CURIO_ISOLATION`` says. Node code
is confined; the install that precedes it was not.

Two mitigations, cheapest first:

* **Prefer wheels.** A wheel is unpacked, not executed, so ``setup.py`` never
  runs. This removes the exposure for the common case rather than containing it,
  and costs one flag. The fallback stays, because a dependency with no wheel for
  the platform must still install.
* **Drop privileges for the build that remains.** When an execution user is
  configured and the backend can switch accounts, the sdist build runs under
  resource limits as another account than the backend's: where node code runs
  confined, the system account of the account it is for, or for none the one a
  build no account asked for runs as; anywhere else, the execution account.

No seccomp: pip legitimately needs network and fork. This is a uid and rlimit
boundary, not a syscall one, and it is worth being precise about that.
"""
from __future__ import annotations

import os
import sys

import pytest

from utk_curio.backend.app.packages.infrastructure import bounded_exec, pip_runner
from utk_curio.common import llm_endpoint, node_code_environment


class _Result:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


@pytest.fixture
def runs(monkeypatch):
    """Every subprocess.run pip_runner makes: (cmd, kwargs)."""
    calls: list[tuple[list[str], dict]] = []

    def _run(cmd, **kwargs):
        calls.append((list(cmd), kwargs))
        return _Result(returncode=0)

    monkeypatch.setattr(pip_runner.subprocess, "run", _run)
    return calls


class TestWheelsArePreferred:
    def test_the_first_attempt_forbids_sdists(self, runs, tmp_path):
        pip_runner.install_python_deps_to_target({"humanize": ""}, str(tmp_path))
        assert runs, "pip was never invoked"
        assert "--only-binary=:all:" in runs[0][0]

    def test_a_wheel_only_failure_retries_allowing_a_build(self, monkeypatch, tmp_path):
        calls: list[list[str]] = []

        def _run(cmd, **kwargs):
            calls.append(list(cmd))
            if "--only-binary=:all:" in cmd:
                return _Result(
                    returncode=1,
                    stdout="ERROR: Could not find a version that satisfies "
                           "the requirement obscure-lib (from versions: none)",
                )
            return _Result(returncode=0)

        monkeypatch.setattr(pip_runner.subprocess, "run", _run)
        pip_runner.install_python_deps_to_target({"obscure-lib": ""}, str(tmp_path))

        assert len(calls) == 2, "expected a wheel-only attempt then a fallback"
        assert "--only-binary=:all:" in calls[0]
        assert "--only-binary=:all:" not in calls[1]

    def test_a_real_failure_is_not_retried_forever(self, monkeypatch, tmp_path):
        calls: list[list[str]] = []

        def _run(cmd, **kwargs):
            calls.append(list(cmd))
            return _Result(returncode=1, stdout="ERROR: invalid requirement")

        monkeypatch.setattr(pip_runner.subprocess, "run", _run)
        with pytest.raises(pip_runner.PipInstallError):
            pip_runner.install_python_deps_to_target({"bad": ""}, str(tmp_path))
        assert len(calls) <= 2


class TestTheBuildDropsPrivileges:
    @pytest.fixture(autouse=True)
    def runs_on_posix(self):
        """Each test here runs on POSIX, where a build can switch accounts:
        anywhere else it fails, never skips."""
        if sys.platform == "win32":
            pytest.fail("POSIX privilege model")

    def test_it_runs_as_the_execution_user_when_one_is_configured(
        self, runs, tmp_path, monkeypatch,
    ):
        monkeypatch.setenv("CURIO_EXEC_USER", "curio-exec")
        monkeypatch.setattr(pip_runner, "_resolve_exec_uid", lambda user: 4242)
        monkeypatch.setattr(pip_runner, "_resolve_exec_gid", lambda user: 4242)

        pip_runner.install_python_deps_to_target({"humanize": ""}, str(tmp_path))

        cmd, kwargs = runs[0]
        # Dropped after exec, not in a preexec_fn (see bounded_exec).
        assert "preexec_fn" not in kwargs
        assert bounded_exec.bounds_of(cmd)["drop"] == [4242, 4242]
        assert bounded_exec.command_of(cmd)[1:3] == ["-m", "pip"]

    def test_a_local_run_drops_nothing(self, runs, tmp_path, monkeypatch):
        # No execution user is the local case. There is no lesser account to
        # drop to, and refusing to install because of that would break every
        # local run; the preexec still applies limits.
        monkeypatch.delenv("CURIO_EXEC_USER", raising=False)

        pip_runner.install_python_deps_to_target({"humanize": ""}, str(tmp_path))

        cmd, kwargs = runs[0]
        assert "preexec_fn" not in kwargs
        bounds = bounded_exec.bounds_of(cmd)
        assert bounds is not None and "drop" not in bounds
        assert bounds["rlimits"], "the limits still apply to a local run"


def _confined_holding_the_backends_own(monkeypatch, node_code_runs_as) -> tuple[str, ...]:
    """From then on, node code runs confined with the execution account
    4242, each account's as a system account of its own, and this process
    holds every variable node code's environment leaves out, whose names it
    returns."""
    monkeypatch.setenv("CURIO_EXEC_USER", "curio-exec")
    monkeypatch.setattr(pip_runner, "_resolve_exec_uid", lambda user: 4242)
    monkeypatch.setattr(pip_runner, "_resolve_exec_gid", lambda user: 4242)
    withheld = (*llm_endpoint.BACKEND_ONLY_VARIABLES, *node_code_environment.NOT_FOR_NODE_CODE)
    for name in withheld:
        monkeypatch.setenv(name, "the-backends-own")
    node_code_runs_as(4242)
    return withheld


class TestTheImportCheckRunsAsNodeCode:
    """The check, after pip installs into a tree, that the tree's libraries
    import."""

    INTERPRETER = "/opt/node-code/bin/python"

    def test_where_node_code_runs_confined_it_runs_as_node_code_does(
        self, runs, tmp_path, monkeypatch, node_code_runs_as,
    ):
        """Started as pip is, as the system account of the account it is
        for, with node code's environment, as node code starts."""
        withheld = _confined_holding_the_backends_own(monkeypatch, node_code_runs_as)

        with pip_runner.for_account("41"):
            pip_runner.import_failures_in(["humanize"], str(tmp_path), self.INTERPRETER)

        assert runs, "the check never ran"
        for cmd, kwargs in runs:
            bounds = bounded_exec.bounds_of(cmd)
            assert bounds is not None and bounds.get("drop") == [2_000_041, 2_000_041], cmd[:2]
            assert bounded_exec.command_of(cmd)[:2] == [self.INTERPRETER, "-c"]
            env = kwargs["env"]
            assert [name for name in withheld if name in env] == []
            assert {name: env.get(name) for name in node_code_environment.NODE_CODE_ENVIRONMENT} \
                == node_code_environment.NODE_CODE_ENVIRONMENT
            assert env["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path)

    def test_with_no_execution_account_it_runs_as_before(self, runs, tmp_path, node_code_runs_as):
        node_code_runs_as(None)

        pip_runner.import_failures_in(["humanize"], str(tmp_path), self.INTERPRETER)

        cmd, kwargs = runs[0]
        assert bounded_exec.bounds_of(cmd) is None
        assert cmd[:2] == [self.INTERPRETER, "-c"]
        assert kwargs["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path)


#: What pip says of a library with no wheel for this platform.
_NO_WHEEL = ("ERROR: Could not find a version that satisfies the requirement "
             "obscure-lib (from versions: none)")


def _runs_of_pip(monkeypatch) -> list[dict]:
    """From then on, the keywords of each run of pip, in the list it
    returns: a dry run finds nothing to install, and an install with wheels
    only finds no wheel, so its build follows."""
    calls: list[dict] = []

    def _run(cmd, **kwargs):
        calls.append(kwargs)
        if "--dry-run" in cmd:
            return _Result(stdout='{"install": []}')
        if "--only-binary=:all:" in cmd:
            return _Result(returncode=1, stdout=_NO_WHEEL)
        return _Result()

    monkeypatch.setattr(pip_runner.subprocess, "run", _run)
    return calls


class TestPipRunsAsNodeCode:
    """pip's runs into a tree: its dry run, its install and the build the
    install falls back to."""

    def test_where_node_code_runs_confined_each_starts_with_node_codes_environment(
        self, tmp_path, monkeypatch, node_code_runs_as,
    ):
        """With node code's environment, as node code starts; the dry run
        with the tree in front."""
        withheld = _confined_holding_the_backends_own(monkeypatch, node_code_runs_as)
        calls = _runs_of_pip(monkeypatch)

        pip_runner._resolved_in_front({"obscure-lib": ""}, str(tmp_path))
        pip_runner._install_to_target({"obscure-lib": ""}, str(tmp_path), None)

        assert len(calls) == 3, "a dry run, an install and its build"
        for kwargs in calls:
            env = kwargs.get("env")
            assert env is not None, "it started with this process's own environment"
            assert [name for name in withheld if name in env] == []
            assert {name: env.get(name) for name in node_code_environment.NODE_CODE_ENVIRONMENT} \
                == node_code_environment.NODE_CODE_ENVIRONMENT
        assert calls[0]["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path)

    def test_where_node_code_runs_confined_a_streamed_install_starts_with_node_codes_environment(
        self, tmp_path, monkeypatch, node_code_runs_as,
    ):
        """The install that streams its lines, and its build, likewise."""
        withheld = _confined_holding_the_backends_own(monkeypatch, node_code_runs_as)
        started: list[dict] = []

        class _Streamed:
            def __init__(self, cmd, **kwargs):
                started.append(kwargs)
                self.returncode = 1 if "--only-binary=:all:" in cmd else 0
                self.stdout = iter([_NO_WHEEL + "\n"] if self.returncode else ["done\n"])

            def wait(self, timeout=None):
                return self.returncode

        monkeypatch.setattr(pip_runner.subprocess, "Popen", _Streamed)

        pip_runner._install_to_target({"obscure-lib": ""}, str(tmp_path), lambda line: None)

        assert len(started) == 2, "an install and its build"
        for kwargs in started:
            env = kwargs.get("env")
            assert env is not None, "it started with this process's own environment"
            assert [name for name in withheld if name in env] == []
            assert {name: env.get(name) for name in node_code_environment.NODE_CODE_ENVIRONMENT} \
                == node_code_environment.NODE_CODE_ENVIRONMENT

    def test_with_no_execution_account_each_starts_as_before(self, tmp_path, monkeypatch, node_code_runs_as):
        node_code_runs_as(None)
        calls = _runs_of_pip(monkeypatch)

        pip_runner._resolved_in_front({"obscure-lib": ""}, str(tmp_path))
        pip_runner._install_to_target({"obscure-lib": ""}, str(tmp_path), None)

        assert len(calls) == 3, "a dry run, an install and its build"
        dry_run, install, build = calls
        assert dry_run["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path)
        assert {k: v for k, v in dry_run["env"].items() if k != "PYTHONPATH"} \
            == {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        assert install.get("env") is None and build.get("env") is None


class TestTheRunsKeepToTheAccountsProcesses:
    """Where node code runs confined, pip's dry run, its install, the build
    the install falls back to and the import check after them each start
    under the limit on the processes of the account they run as, the one
    that account's runs share (``CURIO_EXEC_NPROC``), as an isolated child
    of the account and its Node start under it. A setup.py or a library's
    import-time code then starts no more processes than the account's runs
    may."""

    INTERPRETER = "/opt/node-code/bin/python"

    def test_where_node_code_runs_confined_each_run_starts_under_the_accounts_process_limit(
        self, tmp_path, monkeypatch, node_code_runs_as,
    ):
        import resource

        monkeypatch.setenv("CURIO_EXEC_NPROC", "1234")
        _confined_holding_the_backends_own(monkeypatch, node_code_runs_as)
        commands: list[list[str]] = []

        def _run(cmd, **kwargs):
            commands.append(list(cmd))
            if "--dry-run" in cmd:
                return _Result(stdout='{"install": []}')
            if "--only-binary=:all:" in cmd:
                return _Result(returncode=1, stdout=_NO_WHEEL)
            return _Result()

        monkeypatch.setattr(pip_runner.subprocess, "run", _run)

        pip_runner._resolved_in_front({"obscure-lib": ""}, str(tmp_path))
        pip_runner._install_to_target({"obscure-lib": ""}, str(tmp_path), None)
        pip_runner.import_failures_in(["humanize"], str(tmp_path), self.INTERPRETER)

        kinds = sorted({
            "check" if bounded_exec.command_of(cmd)[:2] == [self.INTERPRETER, "-c"]
            else "dry run" if "--dry-run" in cmd
            else "install" if "--only-binary=:all:" in cmd
            else "build"
            for cmd in commands
        })
        assert kinds == ["build", "check", "dry run", "install"], kinds
        for cmd in commands:
            bounds = bounded_exec.bounds_of(cmd)
            assert bounds is not None, f"started with no bounds: {cmd[:3]}"
            assert [resource.RLIMIT_NPROC, 1234] in bounds["rlimits"], (
                f"{bounded_exec.command_of(cmd)[:3]} starts without the limit on its account's processes: {bounds}"
            )

    def test_with_no_execution_account_no_process_limit_is_set(self, runs, tmp_path, node_code_runs_as):
        """A launch on a person's own computer: the limit would count every
        process of that person, so pip starts under none."""
        import resource

        node_code_runs_as(None)

        pip_runner.install_python_deps_to_target({"humanize": ""}, str(tmp_path))

        bounds = bounded_exec.bounds_of(runs[0][0])
        assert bounds is not None and bounds["rlimits"], bounds
        assert [pair for pair in bounds["rlimits"] if pair[0] == resource.RLIMIT_NPROC] == [], bounds
