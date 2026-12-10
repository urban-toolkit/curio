"""What a run leaves out, and the record of it: the code stacks.py and places.py share.

A test that needs what only some runs have says so with a marker. A run adds
to pytest's ``-m`` a rule that leaves out the markers it cannot run
(:func:`rule`, after any ``-m`` of the caller's: :func:`compose`), so such a
test is deselected there, never skipped, and one that runs anyway fails at its
setup. A run that writes JUnit (``--junitxml``) writes beside it, as
``<stem>.deselected.json``, every test it deselected and why
(:func:`write_record`), so scripts/ci_never_run.py can tell a test that runs in
another job from one that runs nowhere.

``test_frontend/stacks.py`` does this for the e2e suite, by the kind of stack a
run is against, and ``places.py`` for every other test, by where a run is.
Standard library and pytest only: the sandbox suite's conftest loads
places.py on the test-exec-user job's host, which has only pytest.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

#: The end of a run's record, beside its JUnit: e2e.xml's is e2e.deselected.json.
RECORD = ".deselected.json"

#: The root conftest's opt-in marks (tests/conftest.py), by the option that
#: selects them: a test they leave out is outside every CI job by design.
ROOT_OPT_IN = (("video", "videos"), ("examples", "examples"), ("live_eval", "live_eval"))

#: Deselection reasons that put a test outside the never-run check: the root
#: opt-in marks, a workflow a test_workflows test does not name, and a pick.
NOT_APPLICABLE = ("video", "examples", "live_eval", "only_workflows", "picked")

#: What a session already wrote into its record, which a second write adds to.
_WRITTEN = pytest.StashKey[dict]()

#: The e2e suite's folder: test_frontend/stacks.py judges the tests under it,
#: places.py every other.
E2E_DIR = Path(__file__).resolve().parent / "test_frontend"


def is_e2e(item) -> bool:
    """Whether *item* is a test of the e2e suite, under ``test_frontend/``."""
    return Path(str(item.path)).resolve().is_relative_to(E2E_DIR)


def marker_names(item) -> set[str]:
    return {mark.name for mark in item.iter_markers()}


def registered_markers(config) -> set[str]:
    """Every marker some plugin or conftest registered (``pytest --markers``)."""
    return {line.split(":", 1)[0].split("(", 1)[0].strip() for line in config.getini("markers")}


def rule(left_out, only: str | None = None) -> str:
    """The ``-m`` expression that leaves out each marker of *left_out*, and,
    with *only*, every test that does not carry that marker."""
    terms = [f"not {marker}" for marker in left_out]
    if only:
        terms.insert(0, only)
    return " and ".join(terms)


def compose(existing: str, added: str) -> str:
    """The caller's ``-m``, if any, and a run's rule *added*."""
    if not added:
        return existing
    return f"({existing}) and {added}" if existing else added


def left_out_by(markers: set[str], left_out, only: str | None = None) -> list[str]:
    """Why :func:`rule` leaves out a test that carries *markers*, one reason each."""
    found = [f"marker {marker}" for marker in left_out if marker in markers]
    if only and only not in markers:
        found.append(f"marker not {only}")
    return found


def root_opt_outs(config, item) -> list[str]:
    """The root conftest's opt-in marks that leave *item* out of this run."""
    return [mark for mark, option in ROOT_OPT_IN
            if item.get_closest_marker(mark) is not None and not getattr(config.option, option, False)]


def write_record(config, fields: dict, deselected: dict, environ) -> None:
    """``<junit stem>.deselected.json`` beside the run's JUnit, from one process.

    *fields* say what kind of run it is, and *deselected* maps each test's key
    (parts.item_key) to the reasons it was left out. A session that collects
    both the e2e suite and other tests writes twice: the second write adds its
    tests and fields to the first's. Nothing is written without a JUnit, nor by
    an xdist worker but the first.
    """
    junit = getattr(config.option, "xmlpath", None)
    if not junit or (environ.get("PYTEST_XDIST_WORKER") or "gw0") != "gw0":
        return
    stash = getattr(config, "stash", None)
    earlier = (stash.get(_WRITTEN, None) if stash is not None else None) or {}
    record = {**earlier, **fields}
    record["deselected"] = dict(sorted({**(earlier.get("deselected") or {}), **deselected}.items()))
    path = Path(junit)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_name(f"{path.stem}{RECORD}").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    if stash is not None:
        stash[_WRITTEN] = record
