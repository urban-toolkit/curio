"""The kind of stack an e2e run is against, and the tests it runs.

A test that needs something of its stack says so with a marker, registered by
:func:`register`:

* ``accounts``: sign-in and accounts (``CURIO_NO_AUTH=0``), which test-gpu's
  and e2e-desktop's stacks have;
* ``no_accounts``: a stack without accounts (``CURIO_NO_AUTH=1``), which
  test-isolated's is;
* ``no_project``: a stack started with ``--no-project``, which no CI job starts;
* ``needs_parallel``: the sibling backends of ``--parallel``, which only
  test-gpu's stack has (runner_split.py);
* ``stress``, ``tour`` and ``gallery``: the opt-in recordings, tiers and
  screenshots, which run only when ``CURIO_STRESS``, ``CURIO_TOUR`` or
  ``CURIO_UI_GALLERY`` is 1.

A test with none of them runs on every stack but a --no-project one.

``CURIO_E2E_STACK`` names the kind of stack a run is against (``KINDS``).
Unset, it is a stack with accounts and the projects page: test-gpu's,
e2e-desktop's, test-gpu-stress's and a local run's. ``isolated`` is a stack
without accounts: test-isolated's. ``no-project`` is a stack started with
``--no-project``, which runs the tests marked ``no_project`` and no others.

Each kind leaves out a fixed set of markers (``LEFT_OUT``), and every kind
leaves out an opt-in marker unless its variable is 1. That rule is added to
pytest's ``-m`` (composed with any ``-m`` the caller gives), so a test its
stack cannot run is deselected there, never skipped. What still fails loudly:

* once per session, when the servers are up and before the first test, the
  stack's ``/api/config/public`` must say what ``CURIO_E2E_STACK`` declares:
  accounts on or off, the projects page on or off, and with accounts, guest
  sign-in on (:func:`stack_problem`); otherwise every test fails, naming what
  to set;
* a test that the rule leaves out but that runs anyway (a plugin that changed
  ``-m`` after this one), and a ``needs_parallel`` test in a run of one shard,
  fail at their setup (:func:`why_not_here`);
* the collection refuses a test marked both ``accounts`` and ``no_accounts``,
  an e2e test with a marker no plugin registered (a misspelled marker would
  run the test on every stack), and a ``picked`` variable that names no test
  the run collected (a misspelled pick would run nothing).

``picked(variable, name)`` marks one of an opt-in suite's recordings, which
runs when *variable* is unset or lists *name*; the others are deselected.

A run that writes JUnit (``--junitxml``) writes beside it, as
``<stem>.deselected.json``, every e2e test it deselected and why, so
scripts/ci_never_run.py can tell a test that runs in another job from one
that runs nowhere. A listing (``CURIO_LIST_PARTS``, tests/parts.py) adds the
tests that only test-isolated runs, under ``test-isolated``. The list is drawn
from the tests as collected, before pytest applies its ``-k`` and ``-m`` (the
stack's ``-m`` rule drops these very tests), so it cannot follow a ``-k``:
under a ``-k``, as a filtered re-mint's, which starts no test-isolated, it is
empty.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import pytest

from utk_curio.backend.tests import parts, shards

from . import runner_split

#: The variable that names the kind of stack a run is against.
STACK = "CURIO_E2E_STACK"

#: The kinds of stack, by the value of ``CURIO_E2E_STACK`` ("" when unset).
KINDS = ("", "isolated", "no-project")

#: Each opt-in marker, and the variable that must be 1 for its tests to run.
OPT_IN = {"stress": "CURIO_STRESS", "tour": "CURIO_TOUR", "gallery": "CURIO_UI_GALLERY"}

#: The markers each kind of stack cannot run: its tests are deselected there.
LEFT_OUT = {
    "": ("no_accounts", "no_project"),
    "isolated": ("accounts", "needs_parallel", "no_project"),
    "no-project": ("accounts", "no_accounts", "needs_parallel"),
}

#: A kind of stack that runs only the tests that carry one marker.
ONLY = {"no-project": "no_project"}

#: The markers this module registers, with the help ``pytest --markers`` shows.
#: ``needs_parallel`` is runner_split.py's, registered in conftest.py.
MARKERS = {
    "accounts": "needs sign-in and accounts (CURIO_NO_AUTH=0); a stack without "
                "them (CURIO_E2E_STACK=isolated) leaves it out (stacks.py)",
    "no_accounts": "needs a stack without accounts (CURIO_NO_AUTH=1), as "
                   "test-isolated's; every other stack leaves it out (stacks.py)",
    "no_project": "needs a stack started with --no-project "
                  "(CURIO_E2E_STACK=no-project), which no CI job starts (stacks.py)",
    "stress": "an opt-in stress recording or tier: runs only with CURIO_STRESS=1 (stacks.py)",
    "tour": "the opt-in feature tour: runs only with CURIO_TOUR=1 (stacks.py)",
    "gallery": "the opt-in screenshot gallery: runs only with CURIO_UI_GALLERY=1 (stacks.py)",
    "picked(variable, name)": "one of an opt-in suite's recordings: when <variable> is "
                              "set, only the names it lists (comma-separated) run (stacks.py)",
}

#: The root conftest's opt-in marks (tests/conftest.py), by the option that
#: selects them: a test they leave out is outside every CI job by design.
ROOT_OPT_IN = (("video", "videos"), ("examples", "examples"), ("live_eval", "live_eval"))

#: Deselection reasons that put a test outside the never-run check: the root
#: opt-in marks, a workflow a test_workflows test does not name, and a pick.
NOT_APPLICABLE = ("video", "examples", "live_eval", "only_workflows", "picked")

_E2E_DIR = Path(__file__).resolve().parent


def kind(environ=os.environ) -> str:
    """The kind of stack ``CURIO_E2E_STACK`` declares; refuses an unknown one."""
    value = (environ.get(STACK) or "").strip()
    if value not in KINDS:
        raise pytest.UsageError(
            f"{STACK}={value!r} is no kind of stack: leave it unset for a stack with "
            "accounts, or set it to isolated (no accounts) or no-project (--no-project)")
    return value


def opted_in(marker: str, environ=os.environ) -> bool:
    return (environ.get(OPT_IN[marker]) or "").strip() == "1"


def left_out(stack: str, environ=os.environ) -> tuple[str, ...]:
    """The markers a run of this kind of stack leaves out, the opt-in ones included."""
    return LEFT_OUT[stack] + tuple(m for m in OPT_IN if not opted_in(m, environ))


def rule(stack: str, environ=os.environ) -> str:
    """The ``-m`` expression a run of this kind of stack adds to the caller's."""
    terms = [f"not {marker}" for marker in left_out(stack, environ)]
    if stack in ONLY:
        terms.insert(0, ONLY[stack])
    return " and ".join(terms)


def compose(existing: str, stack: str, environ=os.environ) -> str:
    """The caller's ``-m``, if any, and this kind of stack's rule."""
    return " and ".join(([f"({existing})"] if existing else []) + [rule(stack, environ)])


def marker_names(item) -> set[str]:
    return {mark.name for mark in item.iter_markers()}


def left_out_by(markers: set[str], stack: str, environ=os.environ) -> list[str]:
    """Why the rule of this kind of stack leaves out a test that carries *markers*."""
    found = [f"marker {marker}" for marker in left_out(stack, environ) if marker in markers]
    if stack in ONLY and ONLY[stack] not in markers:
        found.append(f"marker not {ONLY[stack]}")
    return found


def why_not_here(markers: set[str], stack: str, environ=os.environ) -> str | None:
    """Why a test that carries *markers* cannot run in this run, or None.

    The rule deselects such a test; one that runs anyway fails rather than
    skips.
    """
    for marker in markers & set(OPT_IN):
        if not opted_in(marker, environ):
            return f"it is marked {marker}, which runs only with {OPT_IN[marker]}=1"
    named = f"{STACK}={stack}" if stack else f"{STACK} unset"
    for marker in LEFT_OUT[stack]:
        if marker in markers:
            return f"it is marked {marker}, which a stack of this kind ({named}) cannot run"
    if stack in ONLY and ONLY[stack] not in markers:
        return f"a stack of this kind ({named}) runs only the tests marked {ONLY[stack]}"
    if "needs_parallel" in markers and shards.shard_count(environ) < 2:
        return ("it is marked needs_parallel: it needs the sibling backends of "
                "--parallel 2 or more, and this run has one shard")
    return None


def public_config(backend_url: str, timeout: float = 10.0, attempts: int = 3) -> dict | None:
    """The backend's ``/api/config/public``, or None when it does not answer.

    Asked up to *attempts* times, 2 s apart: one dropped request would fail
    the whole session. Only a JSON object is an answer: a body that is no
    JSON, or is JSON of another kind (a proxy's ``[]`` or ``"ok"``), is tried
    again, and ends as None.
    """
    for attempt in range(attempts):
        if attempt:
            time.sleep(2)
        try:
            with urlopen(Request(f"{backend_url}/api/config/public", method="GET"), timeout=timeout) as resp:
                if resp.getcode() == 200:
                    config = json.loads(resp.read().decode("utf-8"))
                    if isinstance(config, dict):
                        return config
        except (URLError, OSError, ValueError):
            # a dropped or unreadable answer: ask again, and end as None
            pass
    return None


def stack_problem(config: dict | None, stack: str, backend_url: str = "the backend") -> str | None:
    """What is wrong with a stack whose public config is *config*, for this kind, or None."""
    if config is None:
        return f"{backend_url} did not answer /api/config/public, so the stack cannot be checked"
    accounts = not config.get("curio_no_auth")
    projects = not (config.get("curio_no_project") or config.get("skip_project_page"))
    guests = bool(config.get("allow_guest_login"))
    named = f"{STACK}={stack}" if stack else f"{STACK} is unset, which declares a stack with accounts"
    problems = []
    if stack == "no-project":
        if projects:
            problems.append(f"{named}, but this stack shows the projects page: start it with "
                            f"--no-project, or unset {STACK}")
    elif not projects:
        problems.append(f"{named}, but this stack was started with --no-project: set "
                        f"{STACK}=no-project, which runs the tests marked no_project")
    elif stack == "" and not accounts:
        problems.append(f"{named}, but this stack has no accounts (CURIO_NO_AUTH=1): set "
                        f"{STACK}=isolated, which leaves out the tests marked accounts")
    elif stack == "isolated" and accounts:
        problems.append(f"{named}, but this stack has accounts (CURIO_NO_AUTH=0): unset "
                        f"{STACK}, which runs the tests marked accounts")
    # Without accounts every visitor is the shared guest, signed in or not.
    if stack == "" and accounts and not guests:
        problems.append("this stack has guest sign-in off: start it with ALLOW_GUEST_LOGIN=1, "
                        "which the share-link and visitor tests need")
    return "; ".join(problems) or None


def is_e2e(item) -> bool:
    return Path(str(item.path)).resolve().is_relative_to(_E2E_DIR)


def registered_markers(config) -> set[str]:
    """Every marker some plugin or conftest registered (``pytest --markers``)."""
    return {line.split(":", 1)[0].split("(", 1)[0].strip() for line in config.getini("markers")}


def not_picked(item, environ=os.environ) -> bool:
    """Whether a ``picked`` test is one its variable leaves out."""
    mark = item.get_closest_marker("picked")
    if mark is None:
        return False
    variable, name = mark.args
    wanted = {n.strip() for n in (environ.get(variable) or "").split(",") if n.strip()}
    return bool(wanted) and name not in wanted


def register(config, not_applicable=None) -> None:
    """Register the markers, add the stack's rule to ``-m``, and install the plugin.

    *not_applicable* names other plugins' deselections that are outside every
    CI job by design, each a predicate of an item (conftest.py's
    ``only_workflows``), for the record of what a run deselected.
    """
    for name, help_text in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {help_text}")
    stack = kind()
    existing = getattr(config.option, "markexpr", "") or ""
    config.option.markexpr = compose(existing, stack)
    config.pluginmanager.register(Selection(stack, not_applicable or {}), "curio-e2e-stacks")


class Selection:
    """The checks above, the picks, and the record of every deselected test."""

    def __init__(self, stack: str, not_applicable: dict, environ=os.environ):
        self.stack = stack
        self.not_applicable = dict(not_applicable)
        self._environ = environ
        self._isolated_only: list[str] | None = None

    # -- collection -------------------------------------------------------

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, session, config, items):
        e2e = [item for item in items if is_e2e(item)]
        self._refuse(config, e2e)
        everything = list(e2e)
        picked_out = [item for item in e2e if not_picked(item, self._environ)]
        if picked_out:
            gone = {id(item) for item in picked_out}
            config.hook.pytest_deselected(items=picked_out)
            items[:] = [item for item in items if id(item) not in gone]
        result = yield
        kept = {id(item) for item in items}
        dropped = [item for item in everything if id(item) not in kept]
        listing = (self._environ.get(parts.LIST_PARTS) or "").strip()
        if listing:
            # Only a listing of both runners' jobs, as build-image's: test-gpu
            # lists its own share alone.
            if runner_split.from_environment(self._environ)[0] is None:
                # The list is drawn from everything, the tests as collected,
                # before pytest applies its -k and -m (by now the stack's -m
                # rule has dropped these very tests from items), so it cannot
                # follow a -k: it could name a test the filter never selected,
                # and the report would fail it. A run with a -k is a filtered
                # re-mint, which starts no test-isolated, so under a -k the
                # list is empty, and a filter that selects only a test that
                # only test-isolated runs ends with "selects no test"
                # (scripts/ci_selected_tests.py). The key stays, so a listing
                # has the same keys with or without a -k.
                keyword = (getattr(config.option, "keyword", "") or "").strip()
                self._isolated_only = [] if keyword else [
                    parts.item_key(item) for item in everything if self._only_isolated_runs(config, item)]
        elif everything:
            self._write(config, {parts.item_key(item): self.reasons(config, item) for item in dropped})
        return result

    def _refuse(self, config, e2e) -> None:
        known = registered_markers(config)
        picks: dict[str, set[str]] = {}
        for item in e2e:
            names = marker_names(item)
            if {"accounts", "no_accounts"} <= names:
                raise pytest.UsageError(
                    f"{item.nodeid} is marked both accounts and no_accounts: no stack can run it")
            unknown = sorted(names - known)
            if unknown:
                raise pytest.UsageError(
                    f"{item.nodeid} carries {', '.join(unknown)}, which no plugin registers: "
                    "a misspelled marker would run the test on every stack (stacks.py)")
            mark = item.get_closest_marker("picked")
            if mark is not None:
                variable, name = mark.args
                picks.setdefault(variable, set()).add(name)
        # A misspelled pick would deselect its test without a word.
        for variable, offered in sorted(picks.items()):
            wanted = {n.strip() for n in (self._environ.get(variable) or "").split(",") if n.strip()}
            unknown = sorted(wanted - offered)
            if unknown:
                raise pytest.UsageError(
                    f"{variable} names {', '.join(unknown)}, which no test this run collected is "
                    f"picked as; it collected {', '.join(sorted(offered))} (stacks.py)")

    def reasons(self, config, item) -> list[str]:
        """Every reason this run leaves *item* out, each found on its own."""
        found = [mark for mark, option in ROOT_OPT_IN
                 if item.get_closest_marker(mark) is not None and not getattr(config.option, option, False)]
        found += [name for name, drops in self.not_applicable.items() if drops(item)]
        if not_picked(item, self._environ):
            found.append("picked")
        found += left_out_by(marker_names(item), self.stack, self._environ)
        runner, part = runner_split.from_environment(self._environ)
        if runner and (runner == "utk") != runner_split.item_needs_webgpu(item):
            found.append(f"runner {'utk' if runner == 'desktop' else 'desktop'}")
        if not found:
            found.append("part" if part else "other")
        return found

    def _only_isolated_runs(self, config, item) -> bool:
        """Whether only test-isolated's stack runs *item* in a CI run."""
        markers = marker_names(item)
        if any(item.get_closest_marker(mark) is not None and not getattr(config.option, option, False)
               for mark, option in ROOT_OPT_IN):
            return False
        return bool(left_out_by(markers, "", self._environ)) \
            and not left_out_by(markers, "isolated", self._environ)

    def _write(self, config, deselected: dict) -> None:
        """``<junit stem>.deselected.json`` beside the run's JUnit, from one process."""
        junit = getattr(config.option, "xmlpath", None)
        if not junit or (self._environ.get("PYTEST_XDIST_WORKER") or "gw0") != "gw0":
            return
        runner, part = runner_split.from_environment(self._environ)
        path = Path(junit)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.with_name(f"{path.stem}.deselected.json").write_text(json.dumps(
            {"stack": self.stack, "runner": runner, "part": part,
             "deselected": dict(sorted(deselected.items()))},
            indent=1) + "\n", encoding="utf-8")

    def pytest_collection_finish(self, session):
        if self._isolated_only is None or session.testsfailed:
            return
        parts.write_listing(self._environ[parts.LIST_PARTS].strip(),
                            {"test-isolated": sorted(self._isolated_only)})

    # -- each test --------------------------------------------------------

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        if not is_e2e(item):
            return
        problem = why_not_here(marker_names(item), self.stack, self._environ)
        if problem:
            pytest.fail(f"This run cannot run {item.nodeid}: {problem}.", pytrace=False)
