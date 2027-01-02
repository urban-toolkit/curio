"""``curio start`` flags to environment variables.

``set_environment_variables`` is the only translation layer between the
launcher's argparse flags and the env vars every server reads. Nothing else in
the suite imports ``utk_curio.cli.environment``, so this mapping has been unverified: the
backend tests set the env vars directly and never exercise the code that
derives them.

The mapping is also load-bearing in a non-obvious way. It writes these vars on
*every* start, so a value placed in a ``.env`` is overwritten (documented for
``--allow-publish`` in NODE-CATALOG.md); the flag is the only way to change them
when launching through ``curio.py``.
"""
from __future__ import annotations

import ast
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

import utk_curio
from utk_curio.cli.environment import set_environment_variables
from utk_curio.common.llm_endpoint import RETIRED_VARIABLES


def _launcher_source() -> str:
    """The launcher's whole text: utk_curio/main.py and every utk_curio/cli module."""
    import utk_curio.cli as cli
    import utk_curio.main as launcher

    files = [Path(launcher.__file__)] + sorted(Path(cli.__file__).parent.glob("*.py"))
    return "\n".join(f.read_text(encoding="utf-8") for f in files)


BASE = dict(
    backend_host="127.0.0.1",
    backend_port=5002,
    sandbox_host="127.0.0.1",
    sandbox_port=2000,
)


@pytest.fixture(autouse=True)
def _environment_put_back():
    """The environment as it was, once a test ends: set_environment_variables
    mutates os.environ in place, and monkeypatch puts back only what it changed
    itself. What the launcher wrote would stay for every test that runs after
    these in the same process."""
    with mock.patch.dict(os.environ):
        yield


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path):
    for key in (
        "CURIO_CATALOG_ROOT",
        "CURIO_DEFAULT_SAVE_NODE_OUTPUT",
        "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH",
        "CURIO_SEED_EXAMPLES",
        "CURIO_RESEED_PACKAGES",
        "CURIO_NO_AUTH",
        "CURIO_NO_PROJECT",
        "BACKEND_URL",
        "CURIO_ISOLATION",
        "CURIO_EXEC_USER",
        "CURIO_EXEC_MEMORY_MB",
        "CURIO_DISCOVERY_ROOT",
        "CURIO_MODELS_ROOT",
        "CURIO_SOLVE_MAX_ATTEMPTS",
        "CURIO_SOLVE_NODE_BUDGET",
        "CURIO_SOLVE_SESSION_DEADLINE",
        "CURIO_SOLVE_BATCH_DEADLINE",
        "CURIO_VALIDATION_EXEC_TIMEOUT",
        "CURIO_VALIDATION_NODE_LIMIT",
        "CURIO_DISCOVERY_MAX_DOWNLOAD_MB",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))


@pytest.fixture
def linux_host(monkeypatch):
    """Make the launcher resolve isolation as a complete Linux host would.

    ``resolve_mode`` is exercised for real; only the capability probe is
    replaced, so these tests answer "what does the launcher decide", not "what
    can this laptop do". Without it the whole fork half of the table is
    unreachable from macOS and Windows, which is where Curio is developed.
    """
    from utk_curio.sandbox.isolation import mode as isolation_mode

    monkeypatch.setattr(isolation_mode, "capabilities", lambda: {
        "platform": "linux", "fork": True, "rlimit": True,
        "seccomp": True, "linux": True,
    })


# ── Isolation is resolved by the launcher, not passed through ───────────────


def test_auto_is_exported_as_the_decision_it_resolves_to(linux_host):
    """'auto' is a request. Every reader downstream needs the answer.

    It used to be exported verbatim and decided later inside the sandbox, so
    the backend and the launcher's own runtime-install default were both
    holding a value that did not say what would actually happen.
    """
    set_environment_variables(**BASE)

    assert os.environ["CURIO_ISOLATION"] == "off"


def test_a_preset_isolation_is_a_request_and_is_honoured(linux_host, monkeypatch):
    """The CLI flag is gone; CURIO_ISOLATION is how a test stack still asks."""
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_EXEC_USER", "somebody")
    set_environment_variables(**BASE)

    assert os.environ["CURIO_ISOLATION"] == "fork"


def test_fork_that_the_platform_cannot_give_is_exported_as_off(monkeypatch):
    """A local launch degrades rather than breaking the developer's laptop,
    and the exported value says so, instead of claiming an isolation that is
    not happening."""
    from utk_curio.sandbox.isolation import mode as isolation_mode

    monkeypatch.setattr(isolation_mode, "capabilities", lambda: {
        "platform": "win32", "fork": False, "rlimit": False,
        "seccomp": False, "linux": False,
    })
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    set_environment_variables(**BASE)

    assert os.environ["CURIO_ISOLATION"] == "off"


def test_a_hosted_instance_that_cannot_isolate_refuses_at_launch(monkeypatch):
    """Fail-closed, and now one process earlier: the launcher raises instead of
    the sandbox refusing to start after everything else is already up.

    Only for an explicit request. With none set, or `auto`, a --deploy start
    that cannot isolate refuses earlier, in `_refuse_unisolated_deploy`, unless
    it runs under `--testing`.
    """
    from utk_curio.sandbox.isolation import mode as isolation_mode

    monkeypatch.setattr(isolation_mode, "capabilities", lambda: {
        "platform": "win32", "fork": False, "rlimit": False,
        "seccomp": False, "linux": False,
    })
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    with pytest.raises(isolation_mode.IsolationUnavailable):
        set_environment_variables(**BASE, deploy=True)


# ── A deployment isolates by default, where it can ──────────────────────────


@pytest.fixture
def has_exec_account(monkeypatch):
    """A root launch on a host carrying the conventional execution account."""
    from utk_curio.cli.environment import DEFAULT_EXEC_USER

    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr("utk_curio.cli.environment._discover_exec_user", lambda: DEFAULT_EXEC_USER)


def test_a_deployment_that_can_isolate_does(linux_host, has_exec_account):
    """The point of the change, and the configuration the image ships."""
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "fork"
    assert os.environ["CURIO_EXEC_USER"] == "curio-exec"


def test_a_start_where_each_account_runs_as_its_own_names_system_entries_in_their_range(
    linux_host, has_exec_account, monkeypatch,
):
    """Where each account's node code runs as a system account of its own
    (``sandbox/isolation/accounts.py``), the launcher's log names each system
    account and group whose uid or gid is one of that range, by its name and
    number, read through ``pwd`` and ``grp``, and the start goes on."""
    import grp
    import pwd

    from utk_curio.cli import environment

    said = []
    monkeypatch.setattr(environment, "log_warning", said.append)
    monkeypatch.setattr(pwd, "getpwall", lambda: [
        SimpleNamespace(pw_name="curio-exec", pw_uid=999, pw_gid=999),
        SimpleNamespace(pw_name="range-uid", pw_uid=2_000_041, pw_gid=100),
        SimpleNamespace(pw_name="range-gid", pw_uid=1001, pw_gid=35_554_431),
    ])
    monkeypatch.setattr(grp, "getgrall", lambda: [
        SimpleNamespace(gr_name="staff", gr_gid=50),
        SimpleNamespace(gr_name="range-group", gr_gid=18_777_216),
    ])

    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "fork"
    named = [line for line in said if line.startswith("The system ")]
    for name, number in (("range-uid", "2000041"), ("range-gid", "35554431"), ("range-group", "18777216")):
        assert [line for line in named if name in line and number in line], said
    assert len(named) == 3, named


def test_a_local_launch_does_not_isolate_even_where_it_could(
    linux_host, has_exec_account,
):
    """Isolation separates users from each other; locally there is one."""
    set_environment_variables(**BASE)

    assert os.environ["CURIO_ISOLATION"] == "off"


def test_a_deployment_not_running_as_root_still_boots(linux_host, monkeypatch):
    """setuid is how the boundary is applied, so an unprivileged launch has
    nothing to drop to and the default must decline rather than hand the
    sandbox a mode it will refuse to serve."""
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "off"
    assert os.environ["CURIO_EXEC_USER"] == ""


def test_a_deployment_without_the_account_still_boots(linux_host, monkeypatch):
    """Same decline, the other way to get there: root, but no such account.

    BOTH halves are forced, because the answer otherwise depends on the host
    this suite runs on. CI runs as root inside an image that HAS curio-exec,
    a developer laptop is neither, and a test that reads the real environment
    passes in one and fails in the other.
    """
    import pwd

    def _no_such_account(name):
        raise KeyError(name)

    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(pwd, "getpwnam", _no_such_account)
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "off"
    assert os.environ["CURIO_EXEC_USER"] == ""


def test_a_deployment_on_a_platform_that_cannot_isolate_still_boots(
    monkeypatch, has_exec_account,
):
    """--deploy has to work on Windows. A DEFAULT never refuses to boot."""
    from utk_curio.sandbox.isolation import mode as isolation_mode

    monkeypatch.setattr(isolation_mode, "capabilities", lambda: {
        "platform": "win32", "fork": False, "rlimit": False,
        "seccomp": False, "linux": False,
    })
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "off"


def test_an_empty_exec_user_forces_none_even_as_root(linux_host, monkeypatch):
    """How a test stack asks for the no-execution-user shape on a host that
    has the account: docker-compose.ci-isolated.yml runs as root in an image
    containing curio-exec and exists to exercise exactly that."""
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setenv("CURIO_EXEC_USER", "")
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "off"
    assert os.environ["CURIO_EXEC_USER"] == ""


def test_a_preset_exec_user_beats_discovery(linux_host, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setenv("CURIO_EXEC_USER", "someone-else")
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_EXEC_USER"] == "someone-else"


def test_isolation_off_beats_the_deploy_default(linux_host, has_exec_account,
                                                monkeypatch):
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "off"


def test_auth_and_examples_together_is_the_combination_200_needed():
    """`--deploy --with-examples` must turn both on at once.

    This pair is the reported configuration for #200: a signed-in account with
    the examples seeded. The e2e harness booted multi-user but never
    ``--with-examples``, which is why nothing caught the empty gallery.
    """
    set_environment_variables(**BASE, deploy=True, with_examples=True)

    assert os.environ["CURIO_NO_AUTH"] == "0"
    assert os.environ["CURIO_SEED_EXAMPLES"] == "1"


def test_examples_are_off_unless_asked_for():
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_SEED_EXAMPLES"] == "0"


def test_deploy_alone_does_not_seed_examples():
    """It used to, and that is now the harness's configuration.

    The e2e stack boots --deploy because that is the only way to get a login
    page, and two suites exist to cover multi-user WITHOUT examples. Seeding
    has to be asked for; docker-compose.deploy.yml asks.
    """
    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_NO_AUTH"] == "0"
    assert os.environ["CURIO_SEED_EXAMPLES"] == "0"


def test_deploy_is_the_only_way_to_turn_auth_on():
    set_environment_variables(**BASE)
    assert os.environ["CURIO_NO_AUTH"] == "1"

    set_environment_variables(**BASE, deploy=True)
    assert os.environ["CURIO_NO_AUTH"] == "0"


def test_no_project_still_skips_both_pages():
    set_environment_variables(**BASE, no_project=True)

    assert os.environ["CURIO_NO_AUTH"] == "1"
    assert os.environ["CURIO_NO_PROJECT"] == "1"


def test_save_node_outputs_defaults_off_and_honours_the_env_var(monkeypatch):
    # Opt-in per node (#180): a dataflow should not accumulate a Computed
    # dataset for every node the user happens to run. There is no curio.py flag
    # for this - it only seeds a toggle every user can flip in the UI - so the
    # env var is the whole interface and must survive a launch through curio.py.
    set_environment_variables(**BASE)
    assert os.environ["CURIO_DEFAULT_SAVE_NODE_OUTPUT"] == "0"

    monkeypatch.setenv("CURIO_DEFAULT_SAVE_NODE_OUTPUT", "1")
    set_environment_variables(**BASE)
    assert os.environ["CURIO_DEFAULT_SAVE_NODE_OUTPUT"] == "1"


def test_allow_publish_defaults_on_and_can_be_locked_down():
    set_environment_variables(**BASE)
    assert os.environ["CURIO_ALLOW_FACTORY_CATALOG_PUBLISH"] == "1"

    set_environment_variables(**BASE, allow_publish=False)
    assert os.environ["CURIO_ALLOW_FACTORY_CATALOG_PUBLISH"] == "0"


def test_catalog_root_is_expanded_and_resolved(tmp_path):
    nested = tmp_path / "a" / ".." / "catalog"
    set_environment_variables(**BASE, catalog_root=str(nested))
    got = os.environ["CURIO_CATALOG_ROOT"]
    assert Path(got).is_absolute()
    assert ".." not in got, "the path must be resolved, not passed through"
    assert Path(got) == (tmp_path / "catalog").resolve()


def test_catalog_root_expands_a_user_home_prefix():
    set_environment_variables(**BASE, catalog_root="~/curio-catalog")
    got = Path(os.environ["CURIO_CATALOG_ROOT"])
    assert "~" not in str(got)
    assert got == (Path.home() / "curio-catalog").resolve()


def test_no_catalog_root_leaves_the_var_unset():
    # The guard matters: writing an empty CURIO_CATALOG_ROOT would override the
    # default <repo_root>/datasets with the process CWD.
    set_environment_variables(**BASE)
    assert "CURIO_CATALOG_ROOT" not in os.environ

    set_environment_variables(**BASE, catalog_root="")
    assert "CURIO_CATALOG_ROOT" not in os.environ


# ── Settings that used to be environment-only are curio.py arguments ───────


def _shipped_discovery_root():
    from utk_curio.backend.app.discovery.infrastructure import storage

    return storage.discovery_root()


def _shared_packages_root():
    from utk_curio.backend.app.packages.repositories import catalog_dir

    return catalog_dir.catalog_root()


@pytest.mark.parametrize("arg, env_name, reader", [
    ("discovery_root", "CURIO_DISCOVERY_ROOT", _shipped_discovery_root),
    ("packages_root", "CURIO_PACKAGES_ROOT", _shared_packages_root),
])
def test_a_shipped_root_flag_is_resolved_and_read_by_the_backend(tmp_path, arg, env_name, reader):
    nested = tmp_path / "a" / ".." / "shipped"
    set_environment_variables(**BASE, **{arg: str(nested)})
    assert Path(os.environ[env_name]) == (tmp_path / "shipped").resolve()
    assert Path(reader()).resolve() == (tmp_path / "shipped").resolve()


def test_the_packages_root_flag_moves_the_shipped_models_too(tmp_path):
    """Models ship as model packages, in the catalog ``--packages-root``
    names: an added model's copy holds no weights, and they are read where
    that flag points."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.service import resolve_model_dirs

    repo = Path(__file__).resolve().parents[4]
    shipped = tmp_path / "shipped" / "model.curio.ddrnet23-slim@1"
    (shipped / "models").mkdir(parents=True)
    (shipped / "manifest.json").write_bytes(
        (repo / "packages" / "model.curio.ddrnet23-slim@1" / "manifest.json").read_bytes()
    )
    (shipped / "models" / "ddrnet23_slim.onnx").write_bytes(b"graph")
    set_environment_variables(**BASE, packages_root=str(tmp_path / "a" / ".." / "shipped"))
    install_package_from_directory("guest", shipped)
    assert resolve_model_dirs("guest", ["model.curio.ddrnet23-slim"]) == {
        "model.curio.ddrnet23-slim": str(shipped.resolve()),
    }


def test_the_models_root_flag_is_gone_with_no_alias(tmp_path):
    """There is no ``--models-root`` (nor ``CURIO_MODELS_ROOT``): no models
    folder is read any more."""
    import inspect

    import utk_curio.main as launcher

    assert "--models-root" not in inspect.getsource(launcher)
    assert "models_root" not in inspect.signature(set_environment_variables).parameters
    with pytest.raises(TypeError):
        set_environment_variables(**BASE, models_root=str(tmp_path))
    assert "CURIO_MODELS_ROOT" not in os.environ


def test_the_collab_flag_is_gone_with_no_alias(monkeypatch):
    """There is no ``--collab`` (nor ``ENABLE_COLLAB``): every backend serves
    collaboration. Its two settings stay, and ``--collab`` is no shorthand
    for either of them, which argparse would take a unique prefix as."""
    import inspect

    import utk_curio.main as launcher

    assert "--collab" not in _parser_flags()
    assert {"--collab-origins", "--collab-namespace"} <= _parser_flags()
    assert "ENABLE_COLLAB" not in inspect.getsource(launcher)
    assert "collab" not in inspect.signature(set_environment_variables).parameters
    with pytest.raises(TypeError):
        set_environment_variables(**BASE, collab=True)
    # A start writes no such variable, whatever the shell held.
    monkeypatch.delenv("ENABLE_COLLAB", raising=False)
    set_environment_variables(**BASE)
    assert "ENABLE_COLLAB" not in os.environ

    monkeypatch.setattr("sys.argv", ["curio.py", "start", "--collab"])
    # The launcher's shutdown handlers stay out of the test process.
    monkeypatch.setattr(signal, "signal", lambda *args, **kwargs: None)
    with pytest.raises(SystemExit) as exited:
        launcher.main()
    assert exited.value.code == 2, "curio.py start --collab did not stop at its arguments"


@pytest.mark.parametrize("env_name", ["CURIO_DISCOVERY_ROOT", "CURIO_PACKAGES_ROOT"])
def test_no_shipped_root_flag_leaves_its_var_unset(env_name):
    set_environment_variables(**BASE)
    assert env_name not in os.environ


def _budget(name):
    from utk_curio.backend.app.agents.application.solve import budgets

    return getattr(budgets, name)()


def _validation_timeout():
    from utk_curio.backend.app.execution import runner

    return runner.exec_timeout_s()


def _validation_node_limit():
    from utk_curio.backend.app.execution import runner

    return runner.validation_node_limit()


@pytest.mark.parametrize("arg, env_name, value, reader", [
    ("solve_max_attempts", "CURIO_SOLVE_MAX_ATTEMPTS", 12, lambda: _budget("solve_max_attempts")),
    ("solve_node_budget", "CURIO_SOLVE_NODE_BUDGET", 300, lambda: _budget("solve_node_budget_s")),
    ("solve_session_deadline", "CURIO_SOLVE_SESSION_DEADLINE", 600, lambda: _budget("solve_session_deadline_s")),
    ("solve_batch_deadline", "CURIO_SOLVE_BATCH_DEADLINE", 1800, lambda: _budget("solve_batch_deadline_s")),
    ("validation_exec_timeout", "CURIO_VALIDATION_EXEC_TIMEOUT", 120, _validation_timeout),
    ("validation_node_limit", "CURIO_VALIDATION_NODE_LIMIT", 40, _validation_node_limit),
])
def test_a_solve_flag_reaches_the_setting_the_backend_reads(arg, env_name, value, reader):
    set_environment_variables(**BASE, **{arg: value})
    assert os.environ[env_name] == str(value)
    assert reader() == value


def test_the_discovery_download_ceiling_flag_reaches_the_setting_the_backend_reads():
    from utk_curio.backend.app.discovery.domain import limits

    set_environment_variables(**BASE, discovery_max_download_mb=2048)
    assert os.environ["CURIO_DISCOVERY_MAX_DOWNLOAD_MB"] == "2048"
    assert limits.max_download_bytes() == 2048 * 1024 * 1024


def test_without_the_discovery_download_ceiling_flag_it_is_one_gibibyte():
    from utk_curio.backend.app.discovery.domain import limits

    set_environment_variables(**BASE)
    assert "CURIO_DISCOVERY_MAX_DOWNLOAD_MB" not in os.environ
    assert limits.max_download_bytes() == 1024 * 1024 * 1024


def test_a_discovery_download_ceiling_of_zero_is_refused_at_launch():
    with pytest.raises(ValueError, match="--discovery-max-download-mb"):
        set_environment_variables(**BASE, discovery_max_download_mb=0)


def test_save_node_outputs_flag_sets_the_toggles_default():
    set_environment_variables(**BASE, save_node_outputs=True)
    assert os.environ["CURIO_DEFAULT_SAVE_NODE_OUTPUT"] == "1"
    set_environment_variables(**BASE, save_node_outputs=False)
    assert os.environ["CURIO_DEFAULT_SAVE_NODE_OUTPUT"] == "0"


def test_without_the_save_node_outputs_flag_the_toggle_starts_off():
    set_environment_variables(**BASE)
    assert os.environ["CURIO_DEFAULT_SAVE_NODE_OUTPUT"] == "0"


def test_deploy_forces_auth_and_projects_on():
    set_environment_variables(**BASE, deploy=True)
    assert os.environ["CURIO_NO_AUTH"] == "0"
    assert os.environ["CURIO_NO_PROJECT"] == "0"


def test_a_plain_start_skips_auth():
    # This is what the Docker image's default command does, and why the deploy
    # compose overlay is mandatory (see DEPLOYMENT.md).
    set_environment_variables(**BASE)
    assert os.environ["CURIO_NO_AUTH"] == "1"


def test_auth_flag_requires_login_without_deploy():
    set_environment_variables(**BASE, deploy=True)
    assert os.environ["CURIO_NO_AUTH"] == "0"
    assert os.environ["CURIO_NO_PROJECT"] == "0"


def test_no_project_implies_no_auth():
    set_environment_variables(**BASE, no_project=True)
    assert os.environ["CURIO_NO_PROJECT"] == "1"
    assert os.environ["CURIO_NO_AUTH"] == "1"


def test_only_with_examples_seeds_examples():
    set_environment_variables(**BASE)
    assert os.environ["CURIO_SEED_EXAMPLES"] == "0"

    set_environment_variables(**BASE, with_examples=True)
    assert os.environ["CURIO_SEED_EXAMPLES"] == "1"

    # --deploy used to imply this. It cannot any more: the e2e harness boots
    # --deploy for the login page and must not seed.
    set_environment_variables(**BASE, deploy=True)
    assert os.environ["CURIO_SEED_EXAMPLES"] == "0"


# --------------------------------------------------------------------------- #
# The agent catalog and package-build knobs
# --------------------------------------------------------------------------- #
#
# Both features arrived configured entirely through the environment. Curio's
# convention is a documented flag whose help names the variable it sets, so
# these are the argparse side of that. The three kinds that stay env-only are
# asserted below too, so a later change has to be deliberate about it.

AGENT_AND_BUILD_KEYS = (
    "CURIO_DEFAULT_LLM_ENDPOINT_FILE",
    "CURIO_RUN_SERVERS_FILE",
    "CURIO_SEARCH_URL",
    # The LLM settings the endpoint file replaced: a start refuses them.
    *RETIRED_VARIABLES,
)

#: Variables an operator may set, that deliberately have NO launcher flag.
#: Each is asserted flagless in TestVariablesThatStayEnvOnly below.
NO_FLAG_KEYS = (
    # The package-build subsystem, which is not part of the agent catalog.
    "CURIO_BUILD_ESBUILD",
    "CURIO_BUILD_PREVIEW_RUNNER",
    "CURIO_BUILD_PREVIEW_POLICY",
    "CURIO_BACKEND_SANDBOX_PYTHON",
)


@pytest.fixture(autouse=True)
def _isolate_agent_env():
    """Clear these before AND after.

    ``set_environment_variables`` mutates ``os.environ`` in place, so a value
    written here outlives the test. Clearing only on the way in left
    CURIO_BUILD_ESBUILD and friends set for every suite that ran afterwards -
    which surfaced as six unrelated failures in test_agents, but only when the
    two directories were collected together.
    """
    saved = {k: os.environ.pop(k, None) for k in AGENT_AND_BUILD_KEYS + NO_FLAG_KEYS}
    try:
        yield
    finally:
        for key, value in saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value


class TestAgentAndBuildFlags:
    def test_every_flag_reaches_its_variable(self):
        set_environment_variables(
            **BASE,
            agent_search_url="https://search.test/?q={query}",
        )
        assert os.environ["CURIO_SEARCH_URL"] == "https://search.test/?q={query}"

    def test_omitted_flags_leave_the_environment_alone(self):
        """Unlike the boolean knobs above, these are absent rather than "0".

        An operator who configured a provider through the environment (or a
        .env) must not have it cleared by a start that simply did not repeat
        the flag.
        """
        set_environment_variables(**BASE)
        for key in AGENT_AND_BUILD_KEYS:
            assert key not in os.environ, key

    def test_the_flag_set_is_exactly_these(self):
        """A guard on the guard: a new flag must be a decision, not a drift.

        The launcher grew thirteen of these at once, eight of which were
        either not ours to set (a run cap), unsafe as an argument (an API
        key), or belonged to a different subsystem entirely. Adding one back
        should require editing this list.
        """
        source = _launcher_source()
        # Read from source rather than by building the parser: the parser is
        # constructed inside main(), and TestVariablesThatStayEnvOnly below
        # already reads the file the same way.
        flags = set(
            re.findall(
                r'"(--(?:llm|guest-llm|agent|build|js|package)-[a-z-]+)"', source
            )
        )
        assert flags == {
            # This Curio's LLM endpoints, in a file only the backend reads: the
            # one LLM flag there is.
            "--llm-endpoint-file",
            "--agent-search-url",
            # #615: package builds and node workers.
            "--js-registry-url",
            "--js-block-unpinned",
            "--js-parallelism",
            "--package-workers",
        }, sorted(flags)


class TestVariablesThatStayEnvOnly:
    """The three kinds that deliberately have no flag.

    Recorded as a test so removing one is a decision rather than an accident.
    """

    def test_parent_to_child_plumbing_has_no_flag(self):
        # Written by backend_runtime when it spawns a package backend, and by
        # install_preview_runner into the wrapper it generates. A user setting
        # these by hand would be configuring one subprocess invocation.
        source = _launcher_source()
        for key in ("CURIO_PKG_ENTRY", "CURIO_PKG_NET_ALLOWED", "CURIO_PREVIEW_REACTFLOW_UMD"):
            assert key not in source, key

    def test_test_only_switches_have_no_flag(self):
        # CURIO_TESTING_LLM_SCRIPT is read only when CURIO_TESTING is set;
        # exposing it on the launcher would advertise a test seam as an
        # operator feature.
        source = _launcher_source()
        assert "CURIO_TESTING_LLM_SCRIPT" not in source


# ── This Curio's own LLM endpoints: the file, and only the file ─────────────
#
# Fake names, hosts and keys only.

FAKE_URL = "https://llm.example.test/v1"
FAKE_HOST = "llm.example.test"
FAKE_KEY = "fake-endpoint-key-0001"
ENDPOINT_FILE = "CURIO_DEFAULT_LLM_ENDPOINT_FILE"
ENDPOINTS = f"""\
[Lab gateway]
base_url={FAKE_URL}
api_key={FAKE_KEY}
models=model-a,model-b

[Hosted]
provider=anthropic
api_key=fake-hosted-key-0002
models=model-c
"""

#: The LLM flags the endpoint file replaced.
REMOVED_LLM_FLAGS = (
    "--llm-provider", "--llm-base-url", "--llm-model", "--llm-models",
    "--guest-llm-api-key", "--guest-llm-provider", "--guest-llm-base-url", "--guest-llm-model",
)


def _endpoint_file(tmp_path, text=ENDPOINTS, mode=0o600):
    path = tmp_path / "llm-endpoints"
    path.write_text(text, encoding="utf-8")
    os.chmod(path, mode)
    return path


class TestTheOldLlmSettingsAreGone:
    @pytest.mark.parametrize("flag", REMOVED_LLM_FLAGS)
    def test_the_parser_refuses_each_old_flag(self, flag, monkeypatch, capsys):
        import utk_curio.main as launcher

        assert flag not in _parser_flags()
        # One token, so the value is not read as the start command's server.
        monkeypatch.setattr("sys.argv", ["curio.py", "start", f"{flag}=value"])
        # The launcher's shutdown handlers stay out of the test process.
        monkeypatch.setattr(signal, "signal", lambda *args, **kwargs: None)
        with pytest.raises(SystemExit) as exited:
            launcher.main()
        assert exited.value.code == 2, f"curio.py start {flag} did not stop at its arguments"
        assert f"unrecognized arguments: {flag}=value" in capsys.readouterr().err

    @pytest.mark.parametrize("keyword", [
        "llm_provider", "llm_base_url", "llm_model", "llm_models",
        "guest_llm_api_key", "guest_llm_provider", "guest_llm_base_url", "guest_llm_model",
    ])
    def test_the_launcher_takes_none_of_them(self, keyword):
        import inspect

        assert keyword not in inspect.signature(set_environment_variables).parameters
        with pytest.raises(TypeError):
            set_environment_variables(**BASE, **{keyword: "value"})

    @pytest.mark.parametrize("name", RETIRED_VARIABLES)
    def test_each_old_variable_stops_the_start(self, name, tmp_path):
        os.environ[name] = "old-fake-value-0003"

        for files in ({}, {"llm_endpoint_file": str(_endpoint_file(tmp_path))}):
            with pytest.raises(SystemExit) as stopped:
                set_environment_variables(**BASE, **files)
            message = str(stopped.value)
            assert name in message and "--llm-endpoint-file" in message, message
            assert "old-fake-value-0003" not in message
            assert ENDPOINT_FILE not in os.environ

    def test_an_empty_old_variable_stops_it_too(self):
        os.environ["GUEST_LLM_MODEL"] = ""

        with pytest.raises(SystemExit, match="GUEST_LLM_MODEL is set"):
            set_environment_variables(**BASE)

    def test_several_are_named_in_one_sentence(self):
        os.environ["CURIO_DEFAULT_LLM_API_KEY"] = "old-fake-value-0003"
        os.environ["GUEST_LLM_MODEL"] = "old-model"

        with pytest.raises(SystemExit) as stopped:
            set_environment_variables(**BASE)
        assert "CURIO_DEFAULT_LLM_API_KEY, GUEST_LLM_MODEL are set" in str(stopped.value)

    def test_the_backend_reads_none_of_them(self):
        """A variable left in ``utk_curio/backend/.env`` reaches the backend
        without the launcher seeing it: it is not read."""
        for name in RETIRED_VARIABLES:
            os.environ[name] = "https://old.example.test/v1" if name.endswith("_URL") else "old-fake-value-0003"
        assert _fresh("utk_curio.backend.config", "list(m.DEFAULT_LLM_ENDPOINTS)") == []
        assert _fresh("utk_curio.backend.config", "[n for n in ('DEFAULT_LLM_API_TYPE', 'DEFAULT_LLM_BASE_URL', "
                      "'DEFAULT_LLM_API_KEY', 'DEFAULT_LLM_MODEL', 'DEFAULT_LLM_MODELS', 'GUEST_LLM_API_TYPE', "
                      "'GUEST_LLM_BASE_URL', 'GUEST_LLM_API_KEY', 'GUEST_LLM_MODEL') if hasattr(m, n)]") == []


class TestTheEndpointFile:
    def test_only_its_path_is_in_the_environment_and_the_backend_reads_it(self, tmp_path):
        path = _endpoint_file(tmp_path)

        set_environment_variables(**BASE, llm_endpoint_file=str(path))

        assert os.environ[ENDPOINT_FILE] == str(path.resolve())
        environment = json.dumps(dict(os.environ))
        for value in (FAKE_KEY, FAKE_HOST, "fake-hosted-key-0002", "model-a"):
            assert value not in environment, value
        read = "[[e.name, e.api_type, e.base_url, e.api_key, list(e.models)] for e in m.DEFAULT_LLM_ENDPOINTS]"
        assert _fresh("utk_curio.backend.config", read) == [
            ["Lab gateway", "openai_compatible", FAKE_URL, FAKE_KEY, ["model-a", "model-b"]],
            ["Hosted", "anthropic", "", "fake-hosted-key-0002", ["model-c"]],
        ]

    def test_without_it_curio_offers_no_endpoint(self):
        set_environment_variables(**BASE)

        assert ENDPOINT_FILE not in os.environ
        assert _fresh("utk_curio.backend.config", "list(m.DEFAULT_LLM_ENDPOINTS)") == []

    @pytest.mark.parametrize("make, fragment", [
        pytest.param(lambda tmp: tmp / "no-such-file", "does not exist", id="missing"),
        # A directory cannot be read as a file, even by root, which CI runs as.
        pytest.param(lambda tmp: tmp, "cannot be read", id="unreadable"),
        pytest.param(lambda tmp: _endpoint_file(tmp, f"[E]\nbase_url={FAKE_URL}\nmodels=m\n"), "has no api_key",
                     id="no-key"),
        pytest.param(lambda tmp: _endpoint_file(tmp, f"[E]\napi_key={FAKE_KEY}\n"), "has no models",
                     id="no-models"),
        pytest.param(lambda tmp: _endpoint_file(tmp, f"[E]\nprovider=nobody\napi_key={FAKE_KEY}\nmodels=m\n"),
                     "names the provider 'nobody'", id="unknown-provider"),
        pytest.param(lambda tmp: _endpoint_file(tmp, f"[E]\napi_key={FAKE_KEY}\nmodels=m\nmodel=m\n"),
                     "has 'model', which is not one of", id="unknown-key"),
        pytest.param(lambda tmp: _endpoint_file(tmp, f"api_key={FAKE_KEY}\n"), "comes before any [section]",
                     id="no-section"),
        pytest.param(lambda tmp: _endpoint_file(tmp, ""), "names no endpoint", id="empty"),
    ])
    def test_a_file_it_cannot_use_stops_the_start(self, tmp_path, make, fragment):
        with pytest.raises(SystemExit) as stopped:
            set_environment_variables(**BASE, llm_endpoint_file=str(make(tmp_path)))

        message = str(stopped.value)
        assert fragment in message, message
        assert FAKE_KEY not in message and FAKE_HOST not in message, message
        assert ENDPOINT_FILE not in os.environ

    def test_the_first_endpoints_first_model_is_the_default_and_the_guests(self, tmp_path):
        set_environment_variables(**BASE, deploy=False, llm_endpoint_file=str(_endpoint_file(tmp_path)))

        default = ("from utk_curio.backend.app.agents.infrastructure import provider_config as pc; "
                   "c = pc.deployment_config('7')")
        code = (f"import json; {default}; g = pc.deployment_config('guest', guest=True); "
                "print(json.dumps([c.model, c.api_key, g.model, g.api_key]))")
        done = subprocess.run(
            [sys.executable, "-c", code], cwd=Path(utk_curio.__file__).resolve().parent.parent,
            env=dict(os.environ), capture_output=True, text=True,
        )
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout.strip().splitlines()[-1]) == ["model-a", FAKE_KEY, "model-a", FAKE_KEY]


def _exec_account(monkeypatch, path):
    """``pwd.getpwnam`` answering for an execution account that neither owns
    *path* nor is in its group."""
    import pwd

    owner = os.stat(path)
    account = SimpleNamespace(pw_uid=owner.st_uid + 4242, pw_gid=owner.st_gid + 4242)
    monkeypatch.setattr(pwd, "getpwnam", lambda name: account)


def _owned_by_the_account_41(monkeypatch, path):
    """``os.stat`` answering for *path* as a file the system account of the
    account whose user id is 41 owns, with its group (``accounts.uid_of``):
    a uid of the range Curio runs its accounts' node code with. Returns that
    uid."""
    from utk_curio.sandbox.isolation import accounts

    uid = accounts.uid_of("41")
    target = str(path.resolve())
    real_stat = os.stat

    def stat(where, *args, **kwargs):
        status = real_stat(where, *args, **kwargs)
        if os.fspath(where) != target:
            return status
        fields = list(status)
        fields[4] = fields[5] = uid
        return os.stat_result(fields)

    monkeypatch.setattr(os, "stat", stat)
    return uid


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX accounts and modes")
class TestTheEndpointFileUnderDeploy:
    def test_a_file_the_execution_user_can_read_stops_the_start(
        self, tmp_path, linux_host, has_exec_account, monkeypatch,
    ):
        path = _endpoint_file(tmp_path, mode=0o644)
        _exec_account(monkeypatch, path)

        with pytest.raises(SystemExit) as stopped:
            set_environment_variables(**BASE, deploy=True, llm_endpoint_file=str(path))

        message = str(stopped.value)
        assert "the execution user can read" in message and str(path.resolve()) in message, message
        assert FAKE_KEY not in message
        assert ENDPOINT_FILE not in os.environ

    def test_an_owner_only_file_starts(self, tmp_path, linux_host, has_exec_account, monkeypatch):
        path = _endpoint_file(tmp_path, mode=0o600)
        _exec_account(monkeypatch, path)

        set_environment_variables(**BASE, deploy=True, llm_endpoint_file=str(path))

        assert os.environ[ENDPOINT_FILE] == str(path.resolve())

    def test_a_file_the_system_account_of_one_of_the_accounts_owns_stops_the_start(
        self, tmp_path, linux_host, has_exec_account, monkeypatch,
    ):
        """Where each account's node code runs as a system account of its own,
        a run of the account whose system account owns the file could read
        it, owner only as it is."""
        path = _endpoint_file(tmp_path, mode=0o600)
        _exec_account(monkeypatch, path)
        uid = _owned_by_the_account_41(monkeypatch, path)

        with pytest.raises(SystemExit) as stopped:
            set_environment_variables(**BASE, deploy=True, llm_endpoint_file=str(path))

        assert os.environ["CURIO_ISOLATION"] == "fork"
        message = str(stopped.value)
        assert f"is owned by uid {uid}" in message and str(path.resolve()) in message, message
        assert "outside the range of ids Curio runs its accounts' node code with" in message, message
        assert FAKE_KEY not in message
        assert ENDPOINT_FILE not in os.environ


# ── The servers this Curio may ask for runs: handled as the endpoint file is ──

SERVERS_FILE = "CURIO_RUN_SERVERS_FILE"


@pytest.fixture(scope="module")
def run_server():
    """A server of runs, which listens nowhere: its key and its certificate."""
    from utk_curio.backend.tests._support.run_server import RunServer

    return RunServer("runs.example.test")


def _servers_file(tmp_path, text, mode=0o600):
    path = tmp_path / "run-servers"
    path.write_text(text, encoding="utf-8")
    os.chmod(path, mode)
    return path


class TestTheServersFile:
    def test_only_its_path_is_in_the_environment_and_the_backend_reads_it(self, tmp_path, run_server):
        path = _servers_file(tmp_path, run_server.section)

        set_environment_variables(**BASE, run_servers_file=str(path))

        assert os.environ[SERVERS_FILE] == str(path.resolve())
        environment = json.dumps(dict(os.environ))
        assert run_server.key not in environment and "runs.example.test" not in environment
        read = "[[name, s.name, s.port, s.key, s.certificate.hex()] for name, s in m.RUN_SERVERS.items()]"
        assert _fresh("utk_curio.backend.config", read) == [
            ["runs.example.test", "runs.example.test", 443, run_server.key, run_server.certificate.hex()],
        ]

    def test_without_it_curio_asks_no_server(self):
        set_environment_variables(**BASE)

        assert SERVERS_FILE not in os.environ
        assert _fresh("utk_curio.backend.config", "m.RUN_SERVERS") == {}

    def test_a_file_it_cannot_use_stops_the_start(self, tmp_path, run_server):
        for make, fragment in (
            (lambda: tmp_path / "no-such-file", "does not exist"),
            (lambda: tmp_path, "cannot be read"),
            (lambda: _servers_file(tmp_path, run_server.section.replace("port=443", "port=443a")), "has a port"),
        ):
            with pytest.raises(SystemExit) as stopped:
                set_environment_variables(**BASE, run_servers_file=str(make()))

            message = str(stopped.value)
            assert message.startswith("Refusing to start: ") and fragment in message, message
            assert run_server.key not in message and SERVERS_FILE not in os.environ

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX accounts and modes")
    def test_under_deploy_only_its_owner_may_read_it(
        self, tmp_path, run_server, linux_host, has_exec_account, monkeypatch,
    ):
        """Not the execution user, nor the system account of one of Curio's
        accounts, which one that owns the file would be."""
        path = _servers_file(tmp_path, run_server.section)
        _exec_account(monkeypatch, path)
        set_environment_variables(**BASE, deploy=True, run_servers_file=str(path))
        assert os.environ.pop(SERVERS_FILE) == str(path.resolve())

        path.chmod(0o644)
        with pytest.raises(SystemExit, match="the execution user can read"):
            set_environment_variables(**BASE, deploy=True, run_servers_file=str(path))
        path.chmod(0o600)
        uid = _owned_by_the_account_41(monkeypatch, path)
        with pytest.raises(SystemExit, match=f"is owned by uid {uid}"):
            set_environment_variables(**BASE, deploy=True, run_servers_file=str(path))
        assert SERVERS_FILE not in os.environ


class _Started:
    """A child the launcher believes it started and still running."""

    def __init__(self):
        import io

        self.stdout = io.StringIO("")
        self.stderr = None
        self.returncode = None

    def poll(self):
        return None


class _NoThread:
    """The thread that would stream a child's output, never started."""

    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass


def _child_environments(monkeypatch):
    """The environment each server would start with, no process started."""
    import utk_curio.cli.services as services

    started = {}

    def popen(args, **kwargs):
        started.setdefault("calls", []).append(kwargs.get("env"))
        return _Started()

    monkeypatch.setattr(services, "subprocess", SimpleNamespace(
        Popen=popen, PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT,
        run=subprocess.run, CalledProcessError=subprocess.CalledProcessError,
        TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(services, "threading", SimpleNamespace(Thread=_NoThread))
    monkeypatch.setattr(services, "_kill_port", lambda port: None)
    monkeypatch.setattr(services, "_skip_dep_install", lambda: True)
    monkeypatch.setattr(services, "prepare_backend_database", lambda: None)
    monkeypatch.setattr(services, "_frontend_must_build", lambda force_rebuild: False)
    monkeypatch.setattr(services, "_frontend_is_built", lambda: True)

    def one(start):
        started.pop("calls", None)
        cwd = os.getcwd()
        try:
            start()
        finally:
            os.chdir(cwd)
        (env,) = started["calls"]
        return env

    monkeypatch.setenv("CURIO_DEV", "0")
    environments = {
        "backend": one(lambda: services.start_backend("127.0.0.1", 2998)),
        "sandbox": one(lambda: services.start_sandbox("127.0.0.1", 2999)),
        "frontend": one(lambda: services.start_frontend("127.0.0.1", 2997)),
    }
    monkeypatch.setenv("CURIO_DEV", "1")
    environments["frontend (--dev)"] = one(lambda: services.start_frontend("127.0.0.1", 2997))
    return environments


BACKEND_ONLY = (
    "CURIO_DEFAULT_LLM_API_KEY", "CURIO_DEFAULT_LLM_BASE_URL",
    "GUEST_LLM_API_KEY", "GUEST_LLM_BASE_URL", ENDPOINT_FILE, SERVERS_FILE,
)


# These write os.environ directly: the isolation fixtures put each of these
# variables back, and a monkeypatch undo after them would delete it.


def test_only_the_backend_starts_with_the_endpoint_and_its_files(tmp_path, monkeypatch, run_server):
    set_environment_variables(
        **BASE, llm_endpoint_file=str(_endpoint_file(tmp_path)),
        run_servers_file=str(_servers_file(tmp_path, run_server.section)),
    )
    for name in ("GUEST_LLM_API_KEY", "GUEST_LLM_BASE_URL"):
        os.environ[name] = "guest-fake-value-0003"

    environments = _child_environments(monkeypatch)

    assert environments["backend"][ENDPOINT_FILE] == os.environ[ENDPOINT_FILE]
    assert environments["backend"][SERVERS_FILE] == os.environ[SERVERS_FILE]
    assert environments["backend"]["GUEST_LLM_API_KEY"] == "guest-fake-value-0003"
    for child in ("sandbox", "frontend", "frontend (--dev)"):
        held = [name for name in BACKEND_ONLY if name in environments[child]]
        assert held == [], f"the {child} starts with {held}"
        assert "guest-fake-value-0003" not in json.dumps(environments[child]), child


def test_a_key_that_reached_the_environment_stays_with_the_backend_too(monkeypatch):
    """The start refuses these names, and the children are started without
    them all the same: a value set after the check, or by a process that
    started the servers without it, never reaches node code."""
    set_environment_variables(**BASE)
    os.environ["CURIO_DEFAULT_LLM_API_KEY"] = FAKE_KEY
    os.environ["CURIO_DEFAULT_LLM_BASE_URL"] = FAKE_URL

    environments = _child_environments(monkeypatch)

    assert environments["backend"]["CURIO_DEFAULT_LLM_API_KEY"] == FAKE_KEY
    assert environments["backend"]["CURIO_DEFAULT_LLM_BASE_URL"] == FAKE_URL
    for child in ("sandbox", "frontend", "frontend (--dev)"):
        text = json.dumps(environments[child])
        assert FAKE_KEY not in text and FAKE_HOST not in text, child


# ── The address the frontend bundle is built against ────────────────────────


def test_backend_url_follows_the_backend_port():
    """The page must name the backend this launch actually starts.

    ``--backend-port`` alone moves the server; without this the UI's idea of
    where it is stayed behind, and the UI then called whatever Curio owned the
    old port.
    """
    set_environment_variables(**{**BASE, "backend_port": 5102})

    assert os.environ["BACKEND_URL"] == "http://localhost:5102"


def test_a_loopback_backend_is_addressed_as_localhost():
    """127.0.0.1 and localhost are different ORIGINS to the browser.

    The backend binds 127.0.0.1 by default, but the page is served from
    localhost, so baking the literal bind address in would make every request
    cross-origin.
    """
    set_environment_variables(**{**BASE, "backend_host": "127.0.0.1"})
    assert os.environ["BACKEND_URL"].startswith("http://localhost:")

    set_environment_variables(**{**BASE, "backend_host": "0.0.0.0"})
    assert os.environ["BACKEND_URL"].startswith("http://localhost:")


def test_a_real_host_is_kept():
    """A deployment behind a hostname must not be rewritten to localhost."""
    set_environment_variables(**{**BASE, "backend_host": "curio.example.org"})
    assert os.environ["BACKEND_URL"] == "http://curio.example.org:5002"


def test_backend_url_argument_wins():
    """An operator terminating TLS or proxying needs the last word (--backend-url)."""
    set_environment_variables(**{**BASE, "backend_port": 5102, "backend_url": "https://curio.example.org/app/api"})
    assert os.environ["BACKEND_URL"] == "https://curio.example.org/app/api"


def test_an_inherited_backend_url_is_not_an_input(monkeypatch):
    """The address is curio.py's to decide: from --backend-url, or derived."""
    monkeypatch.setenv("BACKEND_URL", "https://someone-else.example.org")
    set_environment_variables(**{**BASE, "backend_port": 5102})
    assert os.environ["BACKEND_URL"] == "http://localhost:5102"


class TestExecMemoryFloor:
    """``--exec-memory-mb`` is clamped, not just passed through (#334).

    The number is spent by code that never sees the flag: ``codec`` sizes
    DuckDB's ``memory_limit`` against it, and that write happens inside the
    child's RLIMIT_AS cap. While the writer's limit was a fixed 256MB, an
    operator lowering the budget - which USAGE.md invites, since it sells the
    host ceiling as budget x parallelism - handed the child less headroom than
    DuckDB had been told it could spend. Deriving the writer's limit fixes the
    drift; this floor is the other half, enforced where the value enters.
    """

    def _floor(self):
        from utk_curio.sandbox.isolation.supervisor import MIN_EXEC_MEMORY_MB

        return MIN_EXEC_MEMORY_MB

    def test_a_workable_budget_is_passed_through_untouched(self):
        set_environment_variables(**BASE, exec_memory_mb=1024)
        assert os.environ["CURIO_EXEC_MEMORY_MB"] == "1024"

    def test_the_floor_itself_is_not_clamped(self):
        """An off-by-one here would move the documented floor."""
        set_environment_variables(**BASE, exec_memory_mb=self._floor())
        assert os.environ["CURIO_EXEC_MEMORY_MB"] == str(self._floor())

    def test_a_budget_below_the_floor_is_raised_to_it(self):
        set_environment_variables(**BASE, exec_memory_mb=16)
        assert os.environ["CURIO_EXEC_MEMORY_MB"] == str(self._floor())

    def test_a_nonsense_budget_is_raised_too(self):
        """Nothing else rejects this: argparse takes any int.

        A negative budget reached ``child._apply_rlimits`` as a cap below the
        interpreter's own footprint, which fails every allocation the child
        makes - and, as the module docstring records, once made a
        runaway-allocation test pass for the wrong reason.
        """
        for value in (-1, 0):
            set_environment_variables(**BASE, exec_memory_mb=value)
            assert os.environ["CURIO_EXEC_MEMORY_MB"] == str(self._floor()), value

    def test_the_clamp_says_so_rather_than_silently_moving_the_number(self, capsys):
        """An operator who asked for 16 and got 64 has to find out here.

        Silently honouring a different limit than the one asked for is how a
        host ends up over-committed: the ceiling USAGE.md quotes is budget x
        parallelism, and both factors have to be the real ones.
        """
        set_environment_variables(**BASE, exec_memory_mb=16)
        warning = capsys.readouterr().err
        assert "--exec-memory-mb" in warning
        assert "16" in warning and str(self._floor()) in warning
        # And points at the knob that actually solves the problem they had.
        assert "--exec-parallelism" in warning

    def test_an_omitted_flag_leaves_the_variable_unset(self):
        """The clamp must not start exporting a default nobody asked for.

        ``runner.IsolationConfig.from_environment`` supplies
        ``DEFAULT_LIMITS["memory_mb"]`` when the variable is absent, so writing
        one here would duplicate that default in a second place.
        """
        set_environment_variables(**BASE)
        assert "CURIO_EXEC_MEMORY_MB" not in os.environ


# ── --deploy requires isolation, or it does not start ───────────────────────


def _cannot_isolate(monkeypatch):
    """A host with no fork isolation to be had: macOS, Windows, a bare Linux."""
    from utk_curio.sandbox.isolation import mode as isolation_mode

    monkeypatch.setattr(isolation_mode, "capabilities", lambda: {
        "platform": "darwin", "fork": False, "rlimit": False,
        "seccomp": False, "linux": False,
    })


def test_deploy_refuses_to_start_where_it_cannot_isolate(monkeypatch):
    """Two shapes, not three.

    A deployment has accounts AND isolates; a local run has neither. The third
    shape -- accounts sharing one interpreter -- used to boot with a warning,
    which meant one user's ``pip install`` could change what another user's
    nodes import and the only protection was a gate on installs that nobody
    could see from the command they typed. Refusing is the honest answer: the
    operator asked for something this host cannot give.
    """
    _cannot_isolate(monkeypatch)
    # The suite runs under CURIO_TESTING, which is the exemption itself: clear
    # it to stand in for an operator's shell.
    monkeypatch.delenv("CURIO_TESTING", raising=False)

    with pytest.raises(SystemExit) as exit_info:
        set_environment_variables(**BASE, deploy=True)

    message = str(exit_info.value)
    assert "--deploy needs isolated node execution" in message
    # It has to say what to do next, not just what it refused.
    assert "drop --deploy" in message


def test_auto_on_a_deployment_that_cannot_isolate_refuses_to_start(monkeypatch):
    """``CURIO_ISOLATION=auto`` asks for no mode in particular, so ``--deploy``
    decides as it does with none set: where the host cannot isolate, it does
    not start."""
    _cannot_isolate(monkeypatch)
    monkeypatch.setenv("CURIO_ISOLATION", "auto")
    monkeypatch.delenv("CURIO_TESTING", raising=False)

    with pytest.raises(SystemExit) as exit_info:
        set_environment_variables(**BASE, deploy=True)

    assert "--deploy needs isolated node execution" in str(exit_info.value)


def test_a_test_rig_may_still_run_accounts_without_isolation(monkeypatch):
    """One of two exemptions; an explicit ``CURIO_ISOLATION=off`` is the other.

    The e2e and stress harnesses boot ``--deploy`` to get the login page, on
    whatever machine the developer has, and create every account themselves.
    """
    _cannot_isolate(monkeypatch)
    monkeypatch.setenv("CURIO_TESTING", "1")

    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_NO_AUTH"] == "0"
    assert os.environ["CURIO_ISOLATION"] == "off"


def test_a_local_run_on_the_same_host_is_untouched(monkeypatch):
    """No --deploy, no refusal: this is the everyday developer path."""
    _cannot_isolate(monkeypatch)
    monkeypatch.delenv("CURIO_TESTING", raising=False)

    set_environment_variables(**BASE)

    assert os.environ["CURIO_NO_AUTH"] == "1"
    assert os.environ["CURIO_ISOLATION"] == "off"


def test_deploy_that_can_isolate_starts_and_isolates(linux_host, monkeypatch):
    """The supported deployment shape still resolves to fork."""
    monkeypatch.setattr("utk_curio.cli.environment._discover_exec_user", lambda: "curio-exec")
    monkeypatch.delenv("CURIO_TESTING", raising=False)

    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_NO_AUTH"] == "0"
    assert os.environ["CURIO_ISOLATION"] == "fork"


def test_auto_on_a_deployment_that_can_isolate_isolates(linux_host, has_exec_account, monkeypatch):
    """``CURIO_ISOLATION=auto`` on ``--deploy`` is decided as no mode set is:
    fork, where the host can isolate and has an execution account."""
    monkeypatch.setenv("CURIO_ISOLATION", "auto")

    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_ISOLATION"] == "fork"


def test_the_testing_flag_declares_the_rig(monkeypatch):
    """``--testing`` is the flag form of what was an env var only.

    It has to be set before anything reads it: the database URL, the
    /api/testing routes and the isolation exemption all key off the same
    value, and two of those are decided while this function runs.
    """
    _cannot_isolate(monkeypatch)
    monkeypatch.delenv("CURIO_TESTING", raising=False)

    set_environment_variables(**BASE, deploy=True, testing=True)

    assert os.environ["CURIO_TESTING"] == "1"
    assert os.environ["CURIO_NO_AUTH"] == "0"
    assert os.environ["CURIO_ISOLATION"] == "off"


def test_a_preset_testing_env_var_still_counts(monkeypatch):
    """The pytest rig imports the app in-process and has no command line."""
    _cannot_isolate(monkeypatch)
    monkeypatch.setenv("CURIO_TESTING", "1")

    set_environment_variables(**BASE, deploy=True)

    assert os.environ["CURIO_NO_AUTH"] == "0"


#: Words ``CURIO_TESTING`` may hold, and whether each declares a test rig.
TESTING_WORDS = [
    ("1", True), ("true", True), ("yes", True), ("on", True), ("ON", True), (" 1 ", True), ("Yes", True),
    ("0", False), ("off", False), ("no", False), ("", False), ("maybe", False),
]


@pytest.mark.parametrize("word, rig", TESTING_WORDS)
def test_the_launcher_the_backend_and_the_sandboxs_reads_read_the_testing_flag_by_one_rule(
    tmp_path, monkeypatch, word, rig,
):
    """``CURIO_TESTING`` declares a test rig, or none, alike to the
    launcher's start, the backend's settings and the folders the sandbox's
    reads take a file from: a word that turns a flag of the backend's
    settings on declares one, ``on`` among them, whatever its case and the
    spaces around it, and every other word declares none
    (``env_flags.testing``).
    The sandbox's reads take a file from the test rig's state folder on a
    test rig alone."""
    from utk_curio.backend import config
    from utk_curio.cli import environment
    from utk_curio.sandbox import reads

    monkeypatch.setenv("CURIO_TESTING", word)
    # Put back after the test by _isolate_operator_env, as the state dir's own test does.
    os.environ["CURIO_STATE_DIR"] = str(tmp_path / "state")

    rigs_own = os.path.realpath(tmp_path / "state" / "test" / "users") in reads.read_folders()

    assert (environment._is_testing(), config._is_testing(), rigs_own) == (rig, rig, rig), word


#: Words a flag of the environment may hold, and what each turns it to: on,
#: off, or None for the reader's default, as a word of neither kind and a
#: variable that is not set (the word None) leave it.
FLAG_WORDS = [
    ("1", True), ("true", True), ("yes", True), ("on", True), ("ON", True), (" 1 ", True), ("Yes", True),
    ("TRUE", True), ("0", False), ("false", False), ("no", False), ("off", False), ("OFF", False),
    (" No ", False), ("", None), ("maybe", None), (None, None),
]


@pytest.mark.parametrize("word, turned", FLAG_WORDS)
def test_each_reader_of_a_flag_reads_it_by_the_backends_rule(monkeypatch, word, turned):
    """The launcher's skip of the dependency install, the sandbox's check of
    a hosted launch, in its auth and in its isolation mode, and the e2e
    helpers' flags, the video runner's cursor and the tour's on-by-default
    switches among them, read a flag by the rule the backend's settings
    read theirs by (``env_flags.flag``), which takes for off every word
    each took for off before it: a word that turns one on, whatever its
    case and the spaces around it, turns each on, one that turns one off
    turns each off, and another word, or none, leaves each at its default,
    off but for the tour's switches and ``CURIO_NO_AUTH`` in the sandbox,
    on, so a sandbox started with no launcher is no hosted one. So does the
    e2e helpers' guest login where they ask the environment, as the
    backend's settings read it: another word, the empty one among them, or
    none leaves it at its default, on but in production (``CURIO_ENV``).
    The readers that keep their own words are :data:`OWN_WORD_READERS`."""
    from utk_curio.backend.tests.test_frontend import tour
    from utk_curio.backend.tests.test_frontend import test_walkthrough_videos as videos
    from utk_curio.backend.tests.test_frontend.utils import environment as e2e_environment
    from utk_curio.cli import dependencies
    from utk_curio.sandbox.app import auth
    from utk_curio.sandbox.isolation import mode

    names = ("CURIO_SKIP_DEP_INSTALL", "CURIO_NO_AUTH", "CURIO_E2E_SOME_FLAG",
             "CURIO_WALKTHROUGH_CURSOR", "CURIO_TOUR_MP4", "ALLOW_GUEST_LOGIN")
    for name in names:
        if word is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, word)
    # The tour's transcode asks for an ffmpeg only where its switch is on.
    monkeypatch.setattr(tour.shutil, "which", lambda program: f"/found/{program}")
    # The guest login helper asks the running backend first; none answers here.
    monkeypatch.setattr(e2e_environment, "_fetch_public_config", lambda: None)
    on = turned is True
    no_auth = True if turned is None else turned

    assert dependencies._skip_dep_install() is on, word
    assert e2e_environment.env_flag("CURIO_E2E_SOME_FLAG") is on, word
    assert e2e_environment.env_flag("CURIO_E2E_SOME_FLAG", True) is (turned is not False), word
    assert videos._cursor_on() is on, word
    assert tour._switch("CURIO_E2E_SOME_FLAG") is (turned is not False), word
    assert (tour._h264_ffmpeg() is not None) is (turned is not False), word
    assert auth.hosted_mode() is (not no_auth), word
    assert mode.mode_from_environment()[1] is (not no_auth), word
    given = {} if word is None else {"CURIO_NO_AUTH": word}
    assert mode.mode_from_environment(given)[1] is (not no_auth), word
    for where in (None, "dev", "prod"):
        if where is None:
            monkeypatch.delenv("CURIO_ENV", raising=False)
        else:
            monkeypatch.setenv("CURIO_ENV", where)
        guests = where != "prod" if turned is None else turned
        assert e2e_environment.allow_guest_login_env() is guests, (word, where)


#: The readers of a flag that keep the words they took for on before the
#: backend's rule (``env_flags.flag``), by their file, their function and
#: the variable, with those words as the flag search finds them (an empty
#: tuple for a test of whether the variable is set): a word the rule takes
#: for on that one of them took for off, ``yes`` for an opt-in that takes
#: ``1`` alone, ``TRUE`` for one that takes ``true`` as written, stays off.
#: ``CURIO_DEV`` is ``1`` as ``--dev`` writes it; the launcher's examples
#: are ``1`` as ``--with-examples`` writes it; a package build's policy, the
#: skills' evaluations and the test rigs' recording and requiring switches
#: take the ``1`` their guides give; a live evaluation's opt-in takes ``1``,
#: ``true`` and ``yes``; and the e2e stack's opt-ins take ``1``, its sign-in
#: and project switches ``1``, ``true``, ``yes`` and ``on`` as written.
OWN_WORD_READERS = {
    ("utk_curio/backend/app/agents/application/turns/examples.py", "used_examples", "CURIO_DEV"): ("1",),
    ("utk_curio/backend/app/agents/domain/agent_text.py", "page_file", "CURIO_DEV"): ("1",),
    ("utk_curio/backend/app/agents/domain/agent_text.py", "skill_text", "CURIO_DEV"): ("1",),
    ("utk_curio/backend/app/agents/domain/agent_text.py", "read", "CURIO_DEV"): ("1",),
    ("utk_curio/cli/frontend_build.py", "_frontend_must_build", "CURIO_DEV"): ("1",),
    ("utk_curio/cli/services.py", "start_frontend", "CURIO_DEV"): ("1",),
    ("utk_curio/main.py", "main", "CURIO_DEV"): ("1",),
    ("utk_curio/cli/dependencies.py", "_seeds_examples", "CURIO_SEED_EXAMPLES"): ("1",),
    ("utk_curio/backend/app/packages/builder/deps.py", "policy_from_env", "CURIO_JS_BLOCK_UNPINNED"): ("1",),
    ("utk_curio/tools/skill_eval_worker.py", "main", "CURIO_EVAL_FULL_TRIGGER_RUNS"): ("1",),
    ("utk_curio/tools/skill_eval_worker.py", "main", "CURIO_EVAL_HAND"): ("1",),
    ("utk_curio/backend/app/agents/evaluation/live.py", "require_opt_in", "CURIO_EVAL_LIVE"): ("1", "true", "yes"),
    ("utk_curio/backend/tests/test_frontend/stacks.py", "opted_in", "CURIO_STRESS"): ("1",),
    ("utk_curio/backend/tests/test_frontend/stacks.py", "opted_in", "CURIO_TOUR"): ("1",),
    ("utk_curio/backend/tests/test_frontend/stacks.py", "opted_in", "CURIO_UI_GALLERY"): ("1",),
    ("utk_curio/backend/tests/test_frontend/fixtures.py", "_sign_in_and_project_args", "CURIO_NO_AUTH"):
        ("1", "on", "true", "yes"),
    ("utk_curio/backend/tests/test_frontend/fixtures.py", "_sign_in_and_project_args", "CURIO_NO_PROJECT"):
        ("1", "on", "true", "yes"),
    ("utk_curio/backend/tests/_support/route_table.py", "assert_route_table_unchanged", "CURIO_ROUTE_TABLE_RECORD"):
        ("1",),
    ("utk_curio/backend/tests/test_agents/test_stream_characterization.py", "<module>", "CURIO_CHARACTERIZE"): ("1",),
    ("utk_curio/backend/tests/test_packages/test_build_characterization.py", "<module>", "CURIO_CHARACTERIZE"): ("1",),
    ("utk_curio/backend/tests/test_frontend/test_workflows.py", "_assert_hardware_webgpu",
     "CURIO_REQUIRE_HARDWARE_WEBGPU"): ("1",),
    ("utk_curio/backend/tests/test_frontend/utils/webgpu.py", "require_webgpu", "CURIO_REQUIRE_HARDWARE_WEBGPU"): ("1",),
    ("utk_curio/backend/tests/test_frontend/test_workflows.py", "test_node_execution", "CURIO_E2E_REQUIRE_CUDA"): ("1",),
}


@pytest.mark.parametrize("word, turned", FLAG_WORDS)
def test_each_reader_that_keeps_its_own_words_takes_no_other_word_for_on(monkeypatch, word, turned):
    """The readers of :data:`OWN_WORD_READERS` a test can call, which read
    their flags as they did before the backend's rule, take only their own
    words for on, as written: the e2e stack's opt-ins ``1`` with the spaces
    around it, so ``CURIO_TOUR=yes`` leaves the tour out; a live
    evaluation's opt-in ``1``, ``true`` and ``yes``, so ``on`` and ``TRUE``
    refuse it; a package build's policy ``1`` alone. Every other word is
    off, one the backend's rule takes for on among them, and so is a
    variable that is not set."""
    from utk_curio.backend.app.agents.evaluation import live
    from utk_curio.backend.app.packages.builder import deps
    from utk_curio.backend.tests.test_frontend import stacks

    for name in ("CURIO_JS_BLOCK_UNPINNED", live.LIVE_ENV_FLAG):
        if word is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, word)
    try:
        live.require_opt_in()
        opted_in = True
    except live.LiveEvalRefused:
        opted_in = False
    opt_ins = {} if word is None else {variable: word for variable in stacks.OPT_IN.values()}

    assert [stacks.opted_in(marker, opt_ins) for marker in stacks.OPT_IN] == [word in ("1", " 1 ")] * 3, word
    assert stacks.rule("", opt_ins) == (
        "not no_accounts and not no_project" if word in ("1", " 1 ")
        else "not no_accounts and not no_project and not stress and not tour and not gallery"), word
    assert opted_in is (word in ("1", "true", "yes", " 1 ")), word
    assert deps.policy_from_env().block_unpinned_js is (word == "1"), word


@pytest.mark.parametrize("word, _turned", FLAG_WORDS)
def test_the_launchers_examples_and_the_e2e_stacks_sign_in_keep_their_own_words(monkeypatch, word, _turned):
    """The launcher's install of the examples' libraries takes ``1`` alone
    for ``CURIO_SEED_EXAMPLES``, as ``--with-examples`` writes it, and the
    e2e stack's sign-in and project switches take ``1``, ``true``, ``yes``
    and ``on`` as written: ``TRUE``, ``Yes``, ``ON`` and ``1`` with spaces
    around it, which the backend's rule takes for on, leave the stack with
    accounts and projects, as every other word and no word do."""
    from utk_curio.backend.tests.test_frontend import fixtures
    from utk_curio.cli import dependencies

    if word is None:
        monkeypatch.delenv("CURIO_SEED_EXAMPLES", raising=False)
    else:
        monkeypatch.setenv("CURIO_SEED_EXAMPLES", word)
    stack_env = {} if word is None else {"CURIO_NO_AUTH": word, "CURIO_NO_PROJECT": word}

    assert dependencies._seeds_examples() is (word == "1"), word
    assert fixtures._sign_in_and_project_args(stack_env, "") == (
        ["--no-project"] if word in ("1", "true", "yes", "on") else ["--deploy", "--testing"]), word


#: The readers of a flag of another program's, which read it by that
#: program's word: Werkzeug's reloader sets ``WERKZEUG_RUN_MAIN`` to ``true``
#: in the process it runs, and GitHub sets ``GITHUB_ACTIONS`` to ``true`` on
#: its runners.
OTHER_PROGRAMS_FLAGS = {"WERKZEUG_RUN_MAIN", "GITHUB_ACTIONS"}

#: A reader with no Curio to import: the package backend's worker runs this
#: file alone, with the standard library and the contract file it is handed,
#: and it reads the ``1`` or ``0`` its runtime writes; anything but ``1``
#: keeps its network guard (``backend_runtime``).
SELF_CONTAINED_READERS = {
    ("utk_curio/backend/app/packages/infrastructure/backend_harness.py", "CURIO_PKG_NET_ALLOWED"),
}

#: The one reader of a value that takes a flag's word among others: the e2e
#: suite's trace, ``1`` or ``full`` (``test_frontend/diagnostics.py``).
VALUE_READERS = {("utk_curio/backend/tests/test_frontend/diagnostics.py", "CURIO_E2E_TRACE")}

#: The functions that ask only whether a variable is set, for a variable that
#: is no flag, by their file, their name and the variable as the search names
#: it, ``?`` and the code that names it, each naming it by a value it is
#: handed or a loop gives: the checks of the variables Curio no longer reads,
#: which a start warns of or refuses whatever they hold (the old LLM
#: settings, ``llm_endpoint.RETIRED_VARIABLES``, among them), and a test's
#: look at the Socket.IO server's environments of its connections, by a
#: connection's id, which are not the process's. A flag such a function
#: reads by a rule of its own is still found.
PRESENCE_READERS = {
    ("utk_curio/backend/app/upgrade_notices.py", "_warn_legacy_env", "?name"),
    ("utk_curio/backend/app/upgrade_notices.py", "check_upgrade_notices", "?name"),
    ("utk_curio/cli/environment.py", "_refuse_the_old_llm_variables", "?name"),
    ("utk_curio/backend/tests/test_collaboration/test_overdue_ping.py", "_left", "?tab.eio_sid"),
}


def test_no_reader_of_a_flag_reads_it_by_a_rule_of_its_own():
    """Every reader of a flag of the environment in the repository's Python,
    in every Python file of it (Curio's code and its tests, the e2e tests
    among them, the scripts, the packages' node code, the docs' examples,
    ``curio.py`` and ``setup.py``), reads it by the backend's
    rule (``env_flags.flag``), as a search of the code finds them, not a
    list: none compares a variable's value with a flag's words, as
    ``== "1"`` or ``in ("1", "true")`` do, and none tests a flag's truth or
    presence, as ``if os.environ.get(...)`` does, which takes ``0`` for on,
    a flag being a variable a call of the rule reads anywhere, even through
    a name a function hands it or a dict holds, one compared with a flag's
    words alone, or one only such tests read, whose value no code reads
    (``_support/flag_readers.py``). Left out: the flags of other programs,
    read by their word, a reader with no Curio to import, the one value
    that takes a flag's word among others, which the search finds too, the
    functions that ask only whether a variable that is no flag is set, and
    the readers that keep the words they took for on before the rule,
    found with exactly those words (:data:`OWN_WORD_READERS`). The Python
    the repository's shell scripts and workflows run inline is searched on
    a checkout, which alone holds the workflows (a test below). The lines of
    a shell script or a step, and JavaScript, are not Python, and the
    search reads none."""
    from utk_curio.backend.tests._support import flag_readers

    checkout = Path(utk_curio.__file__).resolve().parent.parent
    sources = list(flag_readers.curio_sources(checkout))
    own, values = flag_readers.own_rules(sources)
    presence = {reading for reading in own if (reading.path, reading.scope, reading.variable) in PRESENCE_READERS}
    kept = {reading for reading in own
            if OWN_WORD_READERS.get((reading.path, reading.scope, reading.variable)) == reading.words}
    left = [reading for reading in own if reading.variable not in OTHER_PROGRAMS_FLAGS
            and (reading.path, reading.variable) not in SELF_CONTAINED_READERS
            and reading not in presence and reading not in kept]

    # The image has no docker/, whose Python a checkout alone holds.
    searched = {path.split("/")[0] for path, _ in sources} - {"docker"}
    assert searched == {"utk_curio", "scripts", "packages", "docs", "curio.py", "setup.py"}, searched
    assert left == [], "\n".join(
        f"{r.path}:{r.line} reads {r.variable} by a rule of its own: read it with env_flags.flag"
        for r in left)
    assert {(reading.path, reading.scope, reading.variable): reading.words for reading in kept} == OWN_WORD_READERS
    assert {(reading.path, reading.variable) for reading in values} == VALUE_READERS
    assert {reading.variable for reading in own if reading not in presence and reading not in kept} \
        == OTHER_PROGRAMS_FLAGS | {variable for _, variable in SELF_CONTAINED_READERS}
    assert {(reading.path, reading.scope, reading.variable) for reading in presence} == PRESENCE_READERS


#: A module whose functions read flags by rules of their own, each in a way
#: a new reader may be written in, beside reads the search leaves alone.
FLAG_READERS_OF_THEIR_OWN = '''
import os
from utk_curio.common import env_flags

_TRUTHY = ("1", "true")

def compared():
    return os.environ.get("CURIO_A") == "1"

def stripped_and_lowered():
    return os.environ.get("CURIO_B", "").strip().lower() in ("1", "true", "yes", "on")

def through_a_name(env):
    value = env.get("CURIO_C", "1")
    return value not in ("0", "false")

def by_a_collection_of_its_own():
    return os.getenv("CURIO_D", "") in _TRUTHY

def by_the_rules_words_alone():
    return os.environ.get("CURIO_E", "").lower() in env_flags.YES

def by_its_truth():
    if os.environ.get("CURIO_F"):
        return True
    return env_flags.flag("CURIO_F")

def by_its_presence():
    return "CURIO_F" in os.environ

def checked():
    assert os.environ["CURIO_H"] == "1"

def by_the_rule():
    return env_flags.flag("CURIO_I") and not env_flags.flag("CURIO_J", True)

def a_mode():
    value = os.environ.get("CURIO_MODE", "")
    return value == "off" or value == "fork"

def a_value():
    url = os.environ.get("CURIO_URL")
    return url if url and os.environ.get("CURIO_ENV") != "prod" else None

def a_number():
    raw = os.environ.get("CURIO_N")
    if raw is None or not raw.strip():
        return 0
    count = int(raw.strip())
    return count

def by_its_truth_alone():
    if os.environ.get("CURIO_G", "").strip():
        return "on"
    return "off"

def by_whether_it_is_set():
    return os.getenv("CURIO_O") is not None

OPT_IN = {"stress": "CURIO_K", "tour": "CURIO_L"}

def opted_in(marker):
    return env_flags.flag(OPT_IN[marker])

def tour_by_its_truth():
    return not os.environ.get("CURIO_L")

def _switch(name):
    return env_flags.flag(name, True)

def captions():
    return _switch("CURIO_M")

def captions_by_its_presence():
    return "CURIO_M" in os.environ

def by_a_loop():
    return [name for name in ("CURIO_P", "CURIO_Q") if os.environ.get(name)]
'''


def test_the_search_for_readers_of_a_flag_finds_each_rule_of_its_own():
    """The search finds a reader of a flag by a rule of its own however it
    is written: compared with a flag's words, written out, named in a
    collection of the module's or the rule's own, after ``strip`` and
    ``lower`` or a name the value was given, and a test of the truth or the
    presence of a flag the rule reads elsewhere, the rule's call naming it
    through a dict the module names or a function's parameter, or of a
    variable only such tests read, whose value nothing reads, named outright
    or through a loop. It leaves alone a check in an ``assert``, a read by
    the rule, a value compared with words of no flag, and a value or a
    number tested for its presence whose value the code reads, and names a
    value that takes a flag's word among others as one."""
    from utk_curio.backend.tests._support import flag_readers

    own, values = flag_readers.own_rules([("readers.py", FLAG_READERS_OF_THEIR_OWN)])

    assert [(reading.scope, reading.variable) for reading in own] == [
        ("compared", "CURIO_A"), ("stripped_and_lowered", "CURIO_B"), ("through_a_name", "CURIO_C"),
        ("by_a_collection_of_its_own", "CURIO_D"), ("by_the_rules_words_alone", "CURIO_E"),
        ("by_its_truth", "CURIO_F"), ("by_its_presence", "CURIO_F"),
        ("by_its_truth_alone", "CURIO_G"), ("by_whether_it_is_set", "CURIO_O"),
        ("tour_by_its_truth", "CURIO_L"), ("captions_by_its_presence", "CURIO_M"),
        ("by_a_loop", "CURIO_P"), ("by_a_loop", "CURIO_Q"),
    ]
    assert [(reading.scope, reading.variable, reading.words) for reading in values] == [
        ("a_mode", "CURIO_MODE", ("off",))]


def test_the_search_reads_every_python_folder_of_the_repository_and_no_javascript_or_shell(tmp_path):
    """The search reads every Python file at the repository's top and in the
    folders that hold its Python, ``utk_curio/``, ``scripts/``,
    ``packages/``, ``docs/`` and ``docker/``, but a ``node_modules`` folder's
    and a model package's weights', so a reader of a flag by a rule of its own
    in a script, a package's node code, an example of the docs or the server
    for weather runs is found as one in Curio's own code is. It reads no other
    folder (a test on a checkout
    fails on a Python file the repository tracks there), and a JavaScript
    or shell file is not Python, and it reads none."""
    from utk_curio.backend.tests._support import flag_readers

    reader = 'import os\nON = os.environ.get("CURIO_R") == "1"\n'
    for path in ("utk_curio/a.py", "scripts/b.py", "scripts/ci/c.py", "curio.py", "setup.py",
                 "packages/p@1/sources/d.py", "docs/e/f.py", "scripts/node_modules/g.py",
                 "packages/m@1/models/w/h.py", "other/i.py", "scripts/j.sh", "scripts/k.js",
                 "docker/s/l.py"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(reader, encoding="utf-8")

    sources = list(flag_readers.curio_sources(tmp_path))
    own, _values = flag_readers.own_rules(sources)

    read = ["curio.py", "setup.py", "utk_curio/a.py", "scripts/b.py", "scripts/ci/c.py",
            "packages/p@1/sources/d.py", "docs/e/f.py", "docker/s/l.py"]
    assert [path for path, _ in sources] == read
    assert [reading.path for reading in own] == sorted(read)


def _parses(program: str) -> bool:
    """Whether *program* is Python that parses."""
    try:
        ast.parse(program)
    except SyntaxError:
        return False
    return True


#: A workflow whose steps run Python inline, each in a way a step may: a
#: heredoc after a line of shell, a ``-c`` in single quotes over lines, one
#: in double quotes with the shell's expansion and backslashes, and a step whose
#: shell is Python, with an expression of GitHub Actions; beside a step that
#: runs no Python.
INLINE_WORKFLOW = '''\
on: push
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: |
          echo start
          BUMP="${{ env.BUMP }}" python3 - > out.txt <<'PY'
          import os
          ON = os.environ.get("CURIO_S") == "1"
          PY
      - run: |
          python3 -c '
          import os
          if os.environ.get("CURIO_T"):
              print("on")
          ' input.xml
      - run: port=5; "$PYTHON" -c "import os; print(os.environ.get(\\"CURIO_U\\", \\"\\") in (\\"1\\", \\"yes\\"), $port)"
      - shell: python
        run: |
          import os
          print(os.environ["CURIO_V"] == "true", "${{ inputs.mode }}")
      - run: npm test
'''

#: A shell script that runs Python inline: a ``-c`` in a command's
#: substitution, a heredoc whose tag is not quoted, which the shell expands,
#: and a heredoc a module reads, which is no program.
INLINE_SCRIPT = '''\
#!/usr/bin/env bash
cores=$("$PYTHON" -c 'import os; print(os.cpu_count())')
PYTHONPATH="$REPO" "$PYTHON" - "$@" <<PY
import os, sys
print(os.environ.get("CURIO_W", "") == "on", "$HOME", sys.argv)
PY
python3 -m pytest tests/ <<'EOF'
not a program
EOF
'''


def test_the_search_finds_a_reader_in_the_python_a_workflow_or_a_shell_script_runs_inline(tmp_path):
    """The search reads the Python a workflow's steps and a shell script
    hand Python inline (``flag_readers.inline_sources``), each program by
    the line its text starts on and as Python is handed it: a heredoc's
    body after ``python3 -`` or ``"$PYTHON" -``, a ``-c``'s program in single
    or double quotes, and the whole of a step whose shell is Python, each
    expression of GitHub Actions, and each expansion of the shell where it
    expands, read as a name, the backslashes the shell takes off gone; not a
    heredoc a module reads, nor a step that runs no Python. A reader of a
    flag by a rule of its own in any of them is found."""
    from utk_curio.backend.tests._support import flag_readers

    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "check.yml").write_text(INLINE_WORKFLOW, encoding="utf-8")
    (tmp_path / "run.sh").write_text(INLINE_SCRIPT, encoding="utf-8")

    programs = dict(flag_readers.inline_sources(tmp_path, [".github/workflows/check.yml", "run.sh"]))
    own, _values = flag_readers.own_rules(programs.items())

    workflow = ".github/workflows/check.yml"
    assert list(programs) == [
        f"{workflow}:9", f"{workflow}:13", f"{workflow}:18", f"{workflow}:21", "run.sh:2", "run.sh:4"]
    assert [where for where, program in programs.items() if not _parses(program)] == []
    assert programs[f"{workflow}:18"] == 'import os; print(os.environ.get("CURIO_U", "") in ("1", "yes"), _expanded)'
    assert programs[f"{workflow}:21"] == 'import os\nprint(os.environ["CURIO_V"] == "true", "_expanded")\n'
    assert programs["run.sh:4"] == 'import os, sys\nprint(os.environ.get("CURIO_W", "") == "on", "_expanded", sys.argv)'
    assert {(reading.path, reading.variable) for reading in own} == {
        (f"{workflow}:9", "CURIO_S"), (f"{workflow}:13", "CURIO_T"), (f"{workflow}:18", "CURIO_U"),
        (f"{workflow}:21", "CURIO_V"), ("run.sh:4", "CURIO_W")}


@pytest.mark.checkout
def test_the_search_reads_every_python_file_the_repository_tracks_and_what_it_runs_inline():
    """On a checkout: every Python file the repository tracks is one the
    search reads (``flag_readers.curio_sources``), so Python in a folder it
    does not read fails here, and the Python the repository's shell
    scripts, workflows and actions run inline (``flag_readers.inline_sources``),
    the CI workflows' and ``scripts/test.sh``'s among it, parses and reads
    no flag by a rule of its own. The CI image ships neither ``.github/`` nor
    git's list of the files the repository tracks, so a run there leaves
    this out, and the preview-runner job runs it on the checkout
    (``places.py``)."""
    from utk_curio.backend.tests._support import flag_readers

    checkout = Path(utk_curio.__file__).resolve().parent.parent
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py", "*.sh", ".github/*.yml", ".github/*.yaml"],
        cwd=checkout, capture_output=True, check=True,
    ).stdout.decode("utf-8").split("\0")
    tracked = [path for path in listed if path and "node_modules" not in path.split("/")]
    read = {path for path, _ in flag_readers.curio_sources(checkout)}
    programs = list(flag_readers.inline_sources(checkout, [path for path in tracked if not path.endswith(".py")]))
    own, values = flag_readers.own_rules(programs)

    assert [path for path in tracked if path.endswith(".py") and path not in read] == []
    assert {where.rsplit(":", 1)[0] for where, _ in programs} >= {
        ".github/workflows/bump-version.yml", ".github/workflows/deploy.yml",
        ".github/workflows/docker-compose.yml", "scripts/test.sh"}
    assert [where for where, program in programs if not _parses(program)] == []
    assert own == [], "\n".join(
        f"{r.path} (its line {r.line}) reads {r.variable} by a rule of its own: read it with env_flags.flag"
        for r in own)
    assert values == []


def test_the_flag_rule_loads_nothing_of_the_backend_the_sandbox_or_flask():
    """The launcher reads its flags by the rule before it starts a server:
    importing ``env_flags`` loads no module of the backend's, the sandbox's,
    Flask's or Werkzeug's."""
    code = ("import json, sys; import utk_curio.common.env_flags; print(json.dumps(sorted("
            "m for m in sys.modules if m.split('.')[0] in ('utk_curio', 'flask', 'werkzeug'))))")
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(utk_curio.__file__).resolve().parent.parent,
        capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip().splitlines()[-1]) == [
        "utk_curio", "utk_curio.common", "utk_curio.common.env_flags"]


# ── Operator settings that were environment-only (#615) ─────────────────────
#
# Each is a curio.py argument now, written the way #614's are: only when the
# flag is passed, so a value already in the environment is still read.

#: Every variable these flags write: #615's table but the guest configuration's,
#: CURIO_PACKAGES_ROOT, CURIO_PROXY_HOPS, CURIO_MODEL_WEIGHTS_DIR,
#: CURIO_MONITOR_DIR, CURIO_MEDIA_CACHE_MAX_FILE_GB, CURIO_MAP_TILES_MAX_GB and
#: the bucket mount service's two. And CURIO_STATE_DIR, which no flag writes:
#: the e2e shards set it, and a start must leave it as they set it.
OPERATOR_KEYS = (
    "CURIO_MEDIA_CACHE_MAX_GB",
    "CURIO_MEDIA_CACHE_MAX_FILE_GB",
    "CURIO_MAP_TILES_MAX_GB",
    "CURIO_DB_POOL_SIZE",
    "CURIO_DB_POOL_OVERFLOW",
    "CURIO_DB_POOL_TIMEOUT",
    "CURIO_PROXY_HOPS",
    "CURIO_PACKAGE_WORKERS",
    "CURIO_JS_PARALLELISM",
    "CURIO_JS_REGISTRY_URL",
    "CURIO_JS_BLOCK_UNPINNED",
    "CURIO_STATE_DIR",
    "CURIO_SHARED_GUEST_NAME",
    "CURIO_SHARED_GUEST_USERNAME",
    "COLLAB_CORS_ORIGINS",
    "COLLAB_NAMESPACE",
    "LOG_TO_STDOUT",
    "CURIO_PACKAGES_ROOT",
    "CURIO_MODEL_WEIGHTS_DIR",
    "CURIO_MONITOR_DIR",
    "CURIO_BUCKET_MOUNTS_DIR",
    "CURIO_BUCKET_MOUNT_SOCKET",
)

#: The flags that write them.
OPERATOR_FLAG_NAMES = (
    "--media-cache-max-gb",
    "--media-cache-max-file-gb",
    "--map-tiles-max-gb",
    "--db-pool-size",
    "--db-pool-overflow",
    "--db-pool-timeout",
    "--proxy-hops",
    "--package-workers",
    "--js-parallelism",
    "--js-registry-url",
    "--js-block-unpinned",
    "--shared-guest-name",
    "--shared-guest-username",
    "--collab-origins",
    "--collab-namespace",
    "--log-to-stdout",
    "--packages-root",
    "--model-weights-dir",
    "--monitor-dir",
    "--bucket-mounts-dir",
    "--bucket-mount-socket",
)


@pytest.fixture(autouse=True)
def _isolate_operator_env():
    """Clear these before AND after, for the reason _isolate_agent_env gives."""
    saved = {k: os.environ.pop(k, None) for k in OPERATOR_KEYS}
    try:
        yield
    finally:
        for key, value in saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value


def _fresh(module, expression):
    """*expression* as a server process started now reads it.

    The backend's and the sandbox's configs read these settings once, at
    import, so the reader is a new interpreter that inherits this environment,
    as the launcher's children do.
    """
    code = f"import json, {module} as m; print(json.dumps({expression}))"
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(utk_curio.__file__).resolve().parent.parent,
        env=dict(os.environ),
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def _backend(expression):
    return lambda: _fresh("utk_curio.backend.config", expression)


def _sandbox(expression):
    return lambda: _fresh("utk_curio.sandbox.config", expression)


def _media_cache_bytes():
    from utk_curio.backend.app.discovery.application import cache_collection

    return cache_collection.cap_bytes()


def _media_cache_file_bytes():
    from utk_curio.backend.app.discovery.application import cache_collection

    return cache_collection.file_cap_bytes()


def _map_tiles_bytes():
    from utk_curio.sandbox.util import map_tile_store

    return map_tile_store.most_bytes()


def _package_workers():
    from utk_curio.backend.app.packages.infrastructure import backend_runtime

    return backend_runtime._default_worker_slots()


def _js_parallelism():
    from utk_curio.common.exec_pool import js_parallelism

    return js_parallelism()


def _js_policy(field):
    def read():
        from utk_curio.backend.app.packages.builder import deps

        return getattr(deps.policy_from_env(), field)

    return read


_POOL = "m.Config.SQLALCHEMY_ENGINE_OPTIONS"

#: (keyword, value passed, variable, value written, reader, what the reader returns)
OPERATOR_FLAGS = [
    pytest.param("media_cache_max_gb", 2.5, "CURIO_MEDIA_CACHE_MAX_GB", "2.5",
                 _media_cache_bytes, int(2.5 * 1024**3), id="media-cache-max-gb"),
    pytest.param("media_cache_max_file_gb", 8, "CURIO_MEDIA_CACHE_MAX_FILE_GB", "8",
                 _media_cache_file_bytes, 8 * 1024**3, id="media-cache-max-file-gb"),
    pytest.param("map_tiles_max_gb", 2.5, "CURIO_MAP_TILES_MAX_GB", "2.5",
                 _map_tiles_bytes, int(2.5 * 1024**3), id="map-tiles-max-gb"),
    pytest.param("db_pool_size", 16, "CURIO_DB_POOL_SIZE", "16",
                 _backend(f"{_POOL}['pool_size']"), 16, id="db-pool-size"),
    pytest.param("db_pool_overflow", 0, "CURIO_DB_POOL_OVERFLOW", "0",
                 _backend(f"{_POOL}['max_overflow']"), 0, id="db-pool-overflow"),
    pytest.param("db_pool_timeout", 5, "CURIO_DB_POOL_TIMEOUT", "5",
                 _backend(f"{_POOL}['pool_timeout']"), 5, id="db-pool-timeout"),
    pytest.param("proxy_hops", 1, "CURIO_PROXY_HOPS", "1",
                 _backend("m.CURIO_PROXY_HOPS"), 1, id="proxy-hops"),
    pytest.param("package_workers", 3, "CURIO_PACKAGE_WORKERS", "3",
                 _package_workers, 3, id="package-workers"),
    pytest.param("js_parallelism", 5, "CURIO_JS_PARALLELISM", "5",
                 _js_parallelism, 5, id="js-parallelism"),
    pytest.param("js_registry_url", "https://registry.example.test/", "CURIO_JS_REGISTRY_URL",
                 "https://registry.example.test/", _js_policy("js_registry_url"),
                 "https://registry.example.test/", id="js-registry-url"),
    pytest.param("js_block_unpinned", True, "CURIO_JS_BLOCK_UNPINNED", "1",
                 _js_policy("block_unpinned_js"), True, id="js-block-unpinned"),
    pytest.param("js_block_unpinned", False, "CURIO_JS_BLOCK_UNPINNED", "0",
                 _js_policy("block_unpinned_js"), False, id="no-js-block-unpinned"),
    pytest.param("shared_guest_name", "Lab Guest", "CURIO_SHARED_GUEST_NAME", "Lab Guest",
                 _backend("m.CURIO_SHARED_GUEST_NAME"), "Lab Guest", id="shared-guest-name"),
    pytest.param("shared_guest_username", "lab_guest", "CURIO_SHARED_GUEST_USERNAME", "lab_guest",
                 _backend("m.CURIO_SHARED_GUEST_USERNAME"), "lab_guest", id="shared-guest-username"),
    pytest.param("collab_origins", "http://192.168.1.5:8080,http://192.168.1.6:8080",
                 "COLLAB_CORS_ORIGINS", "http://192.168.1.5:8080,http://192.168.1.6:8080",
                 _backend("m.COLLAB_CORS_ORIGINS"),
                 "http://192.168.1.5:8080,http://192.168.1.6:8080", id="collab-origins"),
    pytest.param("collab_namespace", "/team", "COLLAB_NAMESPACE", "/team",
                 _backend("m.COLLAB_NAMESPACE"), "/team", id="collab-namespace"),
    pytest.param("log_to_stdout", True, "LOG_TO_STDOUT", "1",
                 _backend("bool(m.Config.LOG_TO_STDOUT)"), True, id="log-to-stdout"),
    # Off is what the flag is for: .flaskenv turns an unset variable on.
    pytest.param("log_to_stdout", False, "LOG_TO_STDOUT", "",
                 _backend("bool(m.Config.LOG_TO_STDOUT)"), False, id="no-log-to-stdout-backend"),
    pytest.param("log_to_stdout", False, "LOG_TO_STDOUT", "",
                 _sandbox("bool(m.Config.LOG_TO_STDOUT)"), False, id="no-log-to-stdout-sandbox"),
]


@pytest.mark.parametrize("keyword, value, env_name, written, reader, read", OPERATOR_FLAGS)
def test_an_operator_flag_reaches_the_setting_its_server_reads(
    keyword, value, env_name, written, reader, read,
):
    set_environment_variables(**BASE, **{keyword: value})

    assert os.environ[env_name] == written
    assert reader() == read


# The tests below write os.environ directly: the isolation fixtures put each of
# these variables back, and a monkeypatch undo after them would delete it.


def test_omitted_operator_flags_leave_the_environment_alone():
    set_environment_variables(**BASE)
    for key in OPERATOR_KEYS:
        assert key not in os.environ, key

    for key in OPERATOR_KEYS:
        os.environ[key] = "from-the-environment"
    set_environment_variables(**BASE)
    for key in OPERATOR_KEYS:
        assert os.environ[key] == "from-the-environment", key


def _model_weights_dir():
    from utk_curio.backend.app.packages.repositories import catalog_dir

    return catalog_dir.model_weights_dir()


def test_the_model_weights_dir_flag_is_resolved_and_read_by_the_backend(tmp_path):
    """Where a model package's fetched weights are read in place
    (``--model-weights-dir``); without the flag a test rig, as the suite is,
    has none, and each package's own folder is read."""
    (tmp_path / "weights").mkdir()

    set_environment_variables(**BASE)
    assert "CURIO_MODEL_WEIGHTS_DIR" not in os.environ and _model_weights_dir() is None

    set_environment_variables(**BASE, model_weights_dir=str(tmp_path / "a" / ".." / "weights"))
    assert Path(os.environ["CURIO_MODEL_WEIGHTS_DIR"]) == (tmp_path / "weights").resolve()
    assert _model_weights_dir() == (tmp_path / "weights").resolve()


def test_a_weights_folder_that_is_not_there_is_warned_of_but_on_a_start_that_fills_it(tmp_path, caplog):
    """So a mistyped ``--model-weights-dir`` shows. A start with the examples
    downloads their models into it, and says into which folder."""
    folder = tmp_path / "weights"

    set_environment_variables(**BASE, model_weights_dir=str(folder), with_examples=True)
    assert "--model-weights-dir" not in caplog.text

    set_environment_variables(**BASE, model_weights_dir=str(folder))
    assert f"--model-weights-dir {folder.resolve()} is not a directory yet" in caplog.text


@pytest.fixture
def home(monkeypatch, tmp_path):
    """An empty home folder, for the start of a person rather than of a test
    rig."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    monkeypatch.delenv("CURIO_TESTING", raising=False)
    return folder


def test_a_persons_start_keeps_the_weights_in_one_folder_of_their_home_folder(home, tmp_path, monkeypatch, caplog):
    """The same one from every folder they start Curio in, so a second clone
    or install downloads no model again. The start makes no folder and warns
    of none: the first download makes it."""
    for launch_folder in ("a-clone", "another-clone"):
        os.environ.pop("CURIO_MODEL_WEIGHTS_DIR", None)
        monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path / launch_folder))
        set_environment_variables(**BASE)
        assert _model_weights_dir() == (home / ".curio" / "model-weights").resolve()

    assert list(home.iterdir()) == []
    assert "--model-weights-dir" not in caplog.text


def test_the_flag_and_the_environment_name_another_folder_than_the_home_folders(home, tmp_path):
    set_environment_variables(**BASE, model_weights_dir=str(tmp_path / "named"))
    assert _model_weights_dir() == (tmp_path / "named").resolve()

    os.environ["CURIO_MODEL_WEIGHTS_DIR"] = str(tmp_path / "set")
    set_environment_variables(**BASE)
    assert _model_weights_dir() == (tmp_path / "set").resolve()


def _no_home_folder(_path):
    raise RuntimeError("Could not determine home directory.")


@pytest.mark.parametrize("kind", ["a test rig", "isolated", "a home folder it cannot write", "no home folder"])
def test_a_start_the_home_folder_does_not_serve_leaves_the_weights_in_the_packages_folders(
    home, linux_host, monkeypatch, kind,
):
    """A test rig, whose tests plant weights there; an isolated start, whose
    node code runs as an account a home folder may be closed to; and an
    account that has none, or cannot write it."""
    if kind == "a test rig":
        monkeypatch.setenv("CURIO_TESTING", "1")
    elif kind == "isolated":
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        monkeypatch.setenv("CURIO_EXEC_USER", "somebody")
    elif kind == "a home folder it cannot write":
        (home / ".curio").write_text("not a folder", encoding="utf-8")
    else:
        monkeypatch.setattr(Path, "expanduser", _no_home_folder)

    set_environment_variables(**BASE)

    assert os.environ["CURIO_ISOLATION"] == ("fork" if kind == "isolated" else "off")
    assert "CURIO_MODEL_WEIGHTS_DIR" not in os.environ and _model_weights_dir() is None


def _monitor_folder():
    from utk_curio.backend.app.monitor import history

    return history._folder()


def test_the_monitor_dir_flag_is_resolved_and_read_by_the_backend(tmp_path):
    """Where the monitor keeps its histories (``--monitor-dir``); without the
    flag none is named, and the backend keeps them in ``.curio/monitor``.
    That every backend process of a start of several inherits it is
    ``test_backend_group.py``'s."""
    from utk_curio.backend.app.common import user_storage

    set_environment_variables(**BASE)
    assert "CURIO_MONITOR_DIR" not in os.environ
    assert _monitor_folder() == user_storage.curio_root() / "monitor"

    set_environment_variables(**BASE, monitor_dir=str(tmp_path / "a" / ".." / "monitor"))
    assert Path(os.environ["CURIO_MONITOR_DIR"]) == (tmp_path / "monitor").resolve()
    assert _monitor_folder() == (tmp_path / "monitor").resolve()


def _bucket_mounts():
    from utk_curio.backend.app.discovery.infrastructure import bucket_mounts

    return bucket_mounts.configured()


def test_the_bucket_mount_flags_are_resolved_and_read_by_the_backend(tmp_path):
    """Where the bucket mount service's mounts appear, and its control socket
    (``--bucket-mounts-dir``, ``--bucket-mount-socket``); without the flags,
    no service."""
    (tmp_path / "mounts").mkdir()
    (tmp_path / "control").mkdir()

    set_environment_variables(**BASE)
    assert "CURIO_BUCKET_MOUNTS_DIR" not in os.environ and _bucket_mounts() is None

    set_environment_variables(
        **BASE,
        bucket_mounts_dir=str(tmp_path / "a" / ".." / "mounts"),
        bucket_mount_socket=str(tmp_path / "control" / "rc.sock"),
    )
    mounts, socket_file = (tmp_path / "mounts").resolve(), (tmp_path / "control").resolve() / "rc.sock"
    assert Path(os.environ["CURIO_BUCKET_MOUNTS_DIR"]) == mounts
    assert Path(os.environ["CURIO_BUCKET_MOUNT_SOCKET"]) == socket_file
    assert _bucket_mounts() == (mounts, socket_file)


@pytest.mark.parametrize("given, missing", [
    ("bucket_mounts_dir", "--bucket-mount-socket"),
    ("bucket_mount_socket", "--bucket-mounts-dir"),
], ids=["dir-alone", "socket-alone"])
def test_one_bucket_mount_flag_alone_is_refused(tmp_path, given, missing):
    with pytest.raises(SystemExit) as refused:
        set_environment_variables(**BASE, **{given: str(tmp_path / "x")})

    message = str(refused.value)
    assert message.startswith("Refusing to start: ")
    assert f"needs {missing} too" in message
    assert "CURIO_BUCKET_MOUNTS_DIR" not in os.environ
    assert "CURIO_BUCKET_MOUNT_SOCKET" not in os.environ


def test_under_deploy_the_socket_folder_is_made_its_owners_alone(tmp_path, linux_host, has_exec_account):
    """Only root may reach the service's socket: --deploy makes its folder
    0700, as the service does; a local start leaves it as it is."""
    (tmp_path / "mounts").mkdir()
    control = tmp_path / "control"
    control.mkdir()
    control.chmod(0o755)
    flags = dict(bucket_mounts_dir=str(tmp_path / "mounts"), bucket_mount_socket=str(control / "rc.sock"))

    set_environment_variables(**BASE, **flags)
    assert control.stat().st_mode & 0o777 == 0o755

    set_environment_variables(**BASE, deploy=True, **flags)
    assert control.stat().st_mode & 0o777 == 0o700


def test_the_state_dir_variable_is_read_by_the_backend(tmp_path):
    """The e2e shards give each stack its own state folder through this
    variable, which the backend reads."""
    from utk_curio.backend.app.common import user_storage
    from utk_curio.backend.config import _is_testing

    state = (tmp_path / "state").resolve()
    os.environ["CURIO_STATE_DIR"] = str(state)

    assert user_storage.curio_root() == (state / "test" if _is_testing() else state)


def test_a_start_refuses_state_dir(monkeypatch, tmp_path):
    """A start keeps its state in .curio of the folder it starts from, the one
    layout the sandbox locks under an execution account. So --state-dir is no
    argument: argparse refuses it before the launcher opens its log."""
    import utk_curio.main as launcher

    class _LogOpened(Exception):
        pass

    def setup_logging(server):
        raise _LogOpened(server)

    monkeypatch.setenv("CURIO_DEV", "0")
    monkeypatch.setattr("sys.argv", ["curio.py", "start", "--state-dir", str(tmp_path / "state")])
    monkeypatch.setattr(launcher, "signal", SimpleNamespace(
        SIGINT=signal.SIGINT, SIGTERM=signal.SIGTERM, signal=lambda *args: None,
    ))
    monkeypatch.setattr(launcher, "setup_logging", setup_logging)

    with pytest.raises(SystemExit) as refused:
        launcher.main()

    assert refused.value.code == 2


def _parser_flags():
    """Every flag main()'s parser declares, as its source spells them."""
    import utk_curio.main as launcher

    source = Path(launcher.__file__).read_text(encoding="utf-8")
    return set(re.findall(r'add_argument\(\s*"(--[a-z0-9-]+)"', source))


# That the guides in docs/ name these flags, and every other curio.py flag, is
# src/tests/launcherFlagsInGuides.test.ts in the frontend suite: it runs on the
# checkout, and the image this suite runs in ships no guides.
@pytest.mark.parametrize("flag", OPERATOR_FLAG_NAMES)
def test_each_operator_flag_is_a_curio_py_argument(flag):
    assert flag in _parser_flags()


# ── --guest-packages: the catalog packages every hosted guest has ───────────
#
# Written on every start, empty without the flag, so only the flag names them;
# what the start then does with them is test_packages/test_guest_packages.py.


@pytest.fixture(autouse=True)
def _isolate_guest_packages_env():
    """Clear CURIO_GUEST_PACKAGES before AND after, for the reason
    _isolate_agent_env gives: every start writes it."""
    saved = os.environ.pop("CURIO_GUEST_PACKAGES", None)
    try:
        yield
    finally:
        os.environ.pop("CURIO_GUEST_PACKAGES", None)
        if saved is not None:
            os.environ["CURIO_GUEST_PACKAGES"] = saved


def _catalog_of(tmp_path, *dir_names):
    """A shared catalog holding a package at each folder named."""
    root = tmp_path / "catalog"
    root.mkdir()
    for dir_name in dir_names:
        package_id, major = dir_name.split("@")
        (root / dir_name).mkdir()
        (root / dir_name / "manifest.json").write_text(json.dumps({
            "id": package_id, "version": "1.0.0", "name": package_id, "publisher": "Test",
            "description": "Test package", "license": "MIT",
            "compatibility": {"curioRuntime": ">=0.5.0", "major": int(major)},
            "permissions": [], "dependencies": {"packages": {}, "python": {}, "js": {}},
            "templates": [{
                "id": "demo", "label": "Demo", "category": "computation", "editor": "code",
                "engine": "python", "hasCode": True, "inputPorts": [], "outputPorts": [],
            }],
        }), encoding="utf-8")
    return root


def test_the_guest_packages_flag_reaches_the_setting_the_backend_reads(tmp_path):
    """Each named by its folder in the catalog --packages-root names, which is
    applied first, and read by a backend started now."""
    root = _catalog_of(tmp_path, "ai.test.first@1", "ai.test.second@1")

    set_environment_variables(**BASE, packages_root=str(root), guest_packages="ai.test.first@1, ai.test.second@1")

    read = _backend("list(m.CURIO_GUEST_PACKAGES)")()
    assert os.environ["CURIO_GUEST_PACKAGES"] == "ai.test.first@1,ai.test.second@1"
    assert read == ["ai.test.first@1", "ai.test.second@1"]


def test_without_the_guest_packages_flag_guests_have_none_whatever_the_environment_held():
    os.environ["CURIO_GUEST_PACKAGES"] = "ai.test.first@1"

    set_environment_variables(**BASE)

    read = _backend("list(m.CURIO_GUEST_PACKAGES)")()
    assert os.environ["CURIO_GUEST_PACKAGES"] == ""
    assert read == []


@pytest.mark.parametrize("name", [
    pytest.param("ai.test.nowhere@1", id="not-in-the-catalog"),
    pytest.param("ai.test.first", id="no-major"),
    pytest.param("../ai.test.first@1", id="not-a-folder-name"),
    pytest.param("ai.test.broken@1", id="a-manifest-that-does-not-read"),
])
def test_a_guest_package_that_is_no_package_of_the_catalog_refuses_the_start(tmp_path, name):
    root = _catalog_of(tmp_path, "ai.test.first@1")
    (root / "ai.test.broken@1").mkdir()
    (root / "ai.test.broken@1" / "manifest.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(SystemExit) as refused:
        set_environment_variables(**BASE, packages_root=str(root), guest_packages=f"ai.test.first@1,{name}")

    message = str(refused.value)
    assert message.startswith(f"Refusing to start: --guest-packages names '{name}', "), message
    assert str(root.resolve()) in message, message
    assert "CURIO_GUEST_PACKAGES" not in os.environ


def test_the_guest_packages_flag_is_a_curio_py_argument():
    flags = _parser_flags()
    assert "--guest-packages" in flags


def test_curio_py_start_hands_its_guest_packages_to_the_launcher(monkeypatch):
    """The flag's value, one token with commas, reaches set_environment_variables."""
    import utk_curio.main as launcher

    class _Handed(Exception):
        pass

    def handed(**kwargs):
        raise _Handed(kwargs.get("guest_packages"))

    monkeypatch.setenv("CURIO_DEV", "0")
    monkeypatch.setattr(
        "sys.argv", ["curio.py", "start", "--guest-packages", "ai.test.first@1,ai.test.second@1"],
    )
    monkeypatch.setattr(launcher, "signal", SimpleNamespace(
        SIGINT=signal.SIGINT, SIGTERM=signal.SIGTERM, signal=lambda *args: None,
    ))
    monkeypatch.setattr(launcher, "setup_logging", lambda server: None)
    monkeypatch.setattr(launcher, "set_environment_variables", handed)

    with pytest.raises(_Handed) as caught:
        launcher.main()

    assert caught.value.args[0] == "ai.test.first@1,ai.test.second@1"
