"""Where a test run is, and the tests it runs: every test but the e2e suite's.

A test that needs what only some CI jobs have says so with a marker, registered
by :func:`register`:

* ``checkout``: files of the source checkout that the CI image does not ship
  around ``utk_curio/`` (``docker/``, ``.nvmrc``); CI's preview-runner job runs
  these tests on its checkout;
* ``preview_runner``: the reference preview runner's Chromium, React's UMD
  build and esbuild (``utk_curio/tools/preview_runner.py``), which only the
  preview-runner job installs;
* ``exec_user_stack``: the exec-user stack, over HTTP, which only
  test-exec-user starts and names in ``CURIO_LIVE_SANDBOX_URL``;
* ``cuda``: a GPU through CUDA, which only test-gpu's container has, where its
  CUDA step runs these tests with ``-m cuda``.

``CURIO_TEST_PLACE`` names where a run is (``KINDS``). Unset, it is a source
checkout: a local run's, or the preview-runner job's. ``image`` is the CI image,
which ships ``utk_curio/`` without the checkout around it: the unit job's
runs, build-image's listing of the unit parts, and test-gpu's CUDA step.

Each place leaves out a fixed set of markers (``LEFT_OUT``); every place leaves
out ``exec_user_stack`` unless ``CURIO_LIVE_SANDBOX_URL`` is set (``OPT_IN``),
and ``cuda`` unless the caller's ``-m`` names it (``NAMED_ONLY``). That rule
is added to pytest's ``-m`` (composed with any ``-m`` the caller gives), so a
test a run cannot run is deselected there, never skipped, and one that runs
anyway fails at its setup (:func:`why_not_here`). A run that writes JUnit
(``--junitxml``) writes beside it, as ``<stem>.deselected.json``, every such
test it deselected and why, so scripts/ci_never_run.py can tell a test that
runs in another job from one that runs nowhere.

This is the e2e suite's design (test_frontend/stacks.py) for every other test,
with the same composer, reasons and record (selection.py). The unit job's
parts are split after this deselection (parts.py), so build-image's listing
declares the place the unit job runs in.

Standard library and pytest only: the sandbox suite's conftest registers it
too, on the test-exec-user job's host, which has only pytest.
"""

from __future__ import annotations

import os
import re

import pytest

from utk_curio.backend.tests import parts, selection
from utk_curio.backend.tests.selection import is_e2e, marker_names

#: The variable that names where a run is.
PLACE = "CURIO_TEST_PLACE"

#: The places a run can be, by the value of ``CURIO_TEST_PLACE`` ("" when unset).
KINDS = ("", "image")

#: The markers each place cannot run: its tests are deselected there.
LEFT_OUT = {
    "": (),
    "image": ("checkout", "preview_runner"),
}

#: Each marker a run leaves out unless a variable is set, by that variable.
OPT_IN = {"exec_user_stack": "CURIO_LIVE_SANDBOX_URL"}

#: The markers a run leaves out unless the caller's ``-m`` names them.
NAMED_ONLY = ("cuda",)

#: The markers this module registers, with the help ``pytest --markers`` shows.
MARKERS = {
    "checkout": "reads files of the source checkout that the CI image does not ship "
                "(docker/, .nvmrc); a run in the image (CURIO_TEST_PLACE=image) leaves it "
                "out, and the preview-runner job runs it (places.py)",
    "preview_runner": "needs the reference preview runner's Chromium, React's UMD build and "
                      "esbuild; a run in the image (CURIO_TEST_PLACE=image) leaves it out, and "
                      "the preview-runner job runs it (places.py)",
    "exec_user_stack": "needs the exec-user stack over HTTP: runs only with "
                       "CURIO_LIVE_SANDBOX_URL set, as test-exec-user sets it (places.py)",
    "cuda": "runs on the GPU through CUDA: runs only when -m names cuda, as "
            "test-gpu's CUDA step does (places.py)",
}

#: The variable that names the unit job's part of the backend suite (conftest.py).
UNIT_PART = "CURIO_UNIT_PART"

#: The name the plugin is registered under, once a session.
NAME = "curio-test-places"


def kind(environ=os.environ) -> str:
    """Where ``CURIO_TEST_PLACE`` says a run is; refuses an unknown place."""
    value = (environ.get(PLACE) or "").strip()
    if value not in KINDS:
        raise pytest.UsageError(
            f"{PLACE}={value!r} is no place: leave it unset for a source checkout, or "
            "set it to image (the CI image, which ships no checkout around utk_curio/)")
    return value


def opted_in(marker: str, environ=os.environ) -> bool:
    return bool((environ.get(OPT_IN[marker]) or "").strip())


def named(marker: str, existing: str) -> bool:
    """Whether the caller's ``-m`` *existing* names *marker*."""
    return re.search(rf"(?<![\w.]){re.escape(marker)}(?![\w.])", existing or "") is not None


def left_out(place: str, existing: str = "", environ=os.environ) -> tuple[str, ...]:
    """The markers a run at *place* leaves out: its own, the opt-in ones not
    opted into, and those the caller's ``-m`` does not name."""
    return (LEFT_OUT[place]
            + tuple(marker for marker in OPT_IN if not opted_in(marker, environ))
            + tuple(marker for marker in NAMED_ONLY if not named(marker, existing)))


def rule(place: str, existing: str = "", environ=os.environ) -> str:
    """The ``-m`` expression a run at *place* adds to the caller's *existing*."""
    return selection.rule(left_out(place, existing, environ))


def compose(existing: str, place: str, environ=os.environ) -> str:
    """The caller's ``-m``, if any, and the rule of this place."""
    return selection.compose(existing, rule(place, existing, environ))


def left_out_by(markers: set[str], place: str, existing: str = "", environ=os.environ) -> list[str]:
    """Why the rule of this place leaves out a test that carries *markers*."""
    return selection.left_out_by(markers, left_out(place, existing, environ))


def why_not_here(markers: set[str], place: str, existing: str = "", environ=os.environ) -> str | None:
    """Why a test that carries *markers* cannot run in this run, or None.

    The rule deselects such a test; one that runs anyway fails rather than
    skips.
    """
    where = f"{PLACE}={place}" if place else f"{PLACE} unset"
    for marker in LEFT_OUT[place]:
        if marker in markers:
            return f"it is marked {marker}, which a run here ({where}) cannot run"
    for marker, variable in OPT_IN.items():
        if marker in markers and not opted_in(marker, environ):
            return f"it is marked {marker}, which runs only with {variable} set"
    for marker in NAMED_ONLY:
        if marker in markers and not named(marker, existing):
            return f"it is marked {marker}, which runs only when -m names {marker}"
    return None


def register(config) -> None:
    """Register the markers, add the place's rule to ``-m``, and install the plugin.

    Once a session: the backend suite's root conftest and the sandbox suite's
    conftest both call it, and a session that collects both suites loads both.
    """
    if config.pluginmanager.has_plugin(NAME):
        return
    for name, help_text in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {help_text}")
    place = kind()
    existing = getattr(config.option, "markexpr", "") or ""
    config.option.markexpr = compose(existing, place)
    config.pluginmanager.register(Selection(place, existing), NAME)


class Selection:
    """The record of every test this run deselected, and the check at each test's setup."""

    def __init__(self, place: str, existing: str = "", environ=os.environ):
        self.place = place
        self.existing = existing
        self._environ = environ

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, session, config, items):
        covered = [item for item in items if not is_e2e(item)]
        result = yield
        # A listing (parts.py) deselects every test, and runs none.
        if covered and not (self._environ.get(parts.LIST_PARTS) or "").strip():
            kept = {id(item) for item in items}
            unit_part = (self._environ.get(UNIT_PART) or "").strip() or None
            selection.write_record(
                config, {"place": self.place, "unit_part": unit_part},
                {parts.item_key(item): self.reasons(config, item)
                 for item in covered if id(item) not in kept},
                self._environ)
        return result

    def reasons(self, config, item) -> list[str]:
        """Every reason this run leaves *item* out, each found on its own."""
        found = selection.root_opt_outs(config, item)
        found += left_out_by(marker_names(item), self.place, self.existing, self._environ)
        if not found:
            found.append("part" if (self._environ.get(UNIT_PART) or "").strip() else "other")
        return found

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        if is_e2e(item):
            return
        problem = why_not_here(marker_names(item), self.place, self.existing, self._environ)
        if problem:
            pytest.fail(f"This run cannot run {item.nodeid}: {problem}.", pytrace=False)
