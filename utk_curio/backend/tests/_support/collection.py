"""Collect the real suite in pytest processes, several at a time.

``test_suite_parts.py`` and ``test_e2e_runner_split.py`` check how CI splits
the suites. They collect each suite whole and once per part, every time in a
new pytest process whose environment names the part, so the hooks CI relies on
pick it. Such a process imports every test module of its suite, about 20 s for
the backend one, so one after another the collections took two to three
minutes. Here up to ``COLLECTORS`` of them run at once, each still its own
pytest process with the same arguments and the same part.

Each process gets a folder of its own for the test state. A pytest process
that owns the test database (a run without ``CURIO_E2E_USE_EXISTING``) deletes
it when ``tests/conftest.py`` loads and builds its schema again, so processes
that shared it could delete it under one another. ``CURIO_STATE_DIR`` moves
that folder, and the database and DuckDB paths a process would otherwise
inherit from this one are left out of its environment, so ``tests/conftest.py``
puts them in its own folder. The app built for that schema logs to the
process's own output (``LOG_TO_STDOUT``), not to a ``logs/backend.log`` in the
working folder they share. No test module reads any of these at import, so a
collection finds the same tests as before.

CI's ``PYTEST_ADDOPTS`` is left out too: its ``--junitxml`` names the unit
job's own JUnit, and a collection would write its record of what it
deselected (places.py) over the job's own.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

#: How many collections run at once: four, or one per core on a smaller machine.
COLLECTORS = max(1, min(4, os.cpu_count() or 1))

#: Set in this process by ``tests/conftest.py``. Left out of a collection's
#: environment, they follow its own ``CURIO_STATE_DIR``.
STATE_PATHS = ("DATABASE_URL_TEST", "DATABASE_URL", "CURIO_SHARED_DATA")

#: This job's own options, which a collection does not take.
JOB_OPTIONS = ("PYTEST_ADDOPTS",)


def _inherited() -> dict[str, str]:
    """This process's environment, less what a collection keeps of its own."""
    return {key: value for key, value in os.environ.items() if key not in STATE_PATHS + JOB_OPTIONS}


def collect(argv: list[str], cwd: Path, env: dict[str, str]) -> list[str]:
    """The test ids a ``pytest --collect-only -q`` process prints.

    *argv* runs in *cwd*, with *env* added to this process's environment and a
    state folder of its own. Fails with the end of the process's output when it
    collected nothing.
    """
    with tempfile.TemporaryDirectory(prefix="curio-collect-") as state:
        environ = _inherited()
        environ.update(CURIO_STATE_DIR=state, LOG_TO_STDOUT="1")
        environ.update(env)
        run = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, env=environ)
    ids = [line for line in run.stdout.splitlines() if "::" in line]
    if not ids:
        raise AssertionError(f"collection found nothing:\n{run.stdout[-2000:]}\n{run.stderr[-2000:]}")
    return ids


def list_parts(argv: list[str], cwd: Path, env: dict[str, str]) -> dict[str, list[str]]:
    """What *argv* lists with ``CURIO_LIST_PARTS`` (tests/parts.py): each CI job's test keys.

    The same process as :func:`collect`, with a listing file of its own. Fails
    with the end of the process's output when it wrote none.
    """
    with tempfile.TemporaryDirectory(prefix="curio-list-") as folder:
        listing = Path(folder) / "parts.json"
        environ = _inherited()
        environ.update(CURIO_STATE_DIR=str(Path(folder) / "state"), LOG_TO_STDOUT="1")
        environ.update(env)
        environ["CURIO_LIST_PARTS"] = str(listing)
        run = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, env=environ)
        if not listing.exists():
            raise AssertionError(f"the listing wrote no file:\n{run.stdout[-2000:]}\n{run.stderr[-2000:]}")
        return json.loads(listing.read_text(encoding="utf-8"))


def collect_each(calls, cwd: Path, listings=()) -> list[list[str]]:
    """:func:`collect` for each ``(argv, env)`` in *calls*, in their order.

    Then :func:`list_parts` for each ``(argv, env)`` in *listings*, whose
    results follow. At most ``COLLECTORS`` run at once.
    """
    with ThreadPoolExecutor(max_workers=COLLECTORS) as pool:
        futures = [pool.submit(collect, argv, cwd, env) for argv, env in calls]
        futures += [pool.submit(list_parts, argv, cwd, env) for argv, env in listings]
        return [future.result() for future in futures]
