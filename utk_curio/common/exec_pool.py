"""How many node runs the sandbox runs at once: isolated children, and
JavaScript nodes' Node processes; and how many reads of stored files it makes
at once, each in a process of its own.

The sandbox sizes its pool of isolated children with this
(``sandbox/isolation/runner.py``), and the backend reads the same number to
keep a dashboard viewer's runs to part of that pool (``runs/viewer.py``). The
sandbox's Node slots are :func:`js_parallelism` (``app/worker.py``), its read
slots :func:`read_parallelism` (``sandbox/reads``), the places beside them that
large rasters are made ready for map tiles in :func:`map_tile_builds`
(``runner.MapTilePlaces``), those the tools of node packages run in
:func:`tool_places` (``runner.execute_tool``), and the thread budget an
account's processes share counts the five
(``runner.IsolationConfig.from_environment``).
"""

from __future__ import annotations

import os


def default_exec_parallelism() -> int:
    """How many isolated nodes may run at once when nobody says otherwise.

    Two was a single-user default and it is what a multi-user instance queues
    behind: at fifty simultaneous users the stress tiers measured a p95 of
    161s for a node that takes under a second on an idle stack, almost all of
    it spent waiting for a slot. Sizing to the host instead means a machine
    with cores to spare uses them.

    Capped at 8 because the real ceiling is memory, not CPU: peak usage is
    roughly this times ``CURIO_EXEC_MEMORY_MB`` (4096 by default), so an
    uncapped count on a 64-core box would promise far more memory than it has.
    An operator who knows their workload raises it with --exec-parallelism.
    """
    cores = os.cpu_count() or 2
    return max(2, min(cores // 2, 8))


def exec_parallelism(env=None) -> int:
    """The pool's size: ``CURIO_EXEC_PARALLELISM`` (``--exec-parallelism``),
    else :func:`default_exec_parallelism`."""
    env = os.environ if env is None else env
    try:
        return max(1, int(env.get("CURIO_EXEC_PARALLELISM", default_exec_parallelism())))
    except (TypeError, ValueError):
        return default_exec_parallelism()


def default_js_parallelism() -> int:
    """How many Node subprocesses may run at once when nobody says otherwise.

    Not a lock: JS nodes are meant to run in parallel, and this leaves them
    doing so. It is a ceiling on how many at once, which the route had none of
    -- one Node process per request, each loading autk-db and its own DuckDB.
    A hundred simultaneous Autark loads peaked the CI container at 51 GB and
    1313 processes, which is how a machine dies rather than queues.

    Half the cores, floor 2, cap 16: an Autark PBF load is CPU- and
    memory-heavy, and the work the child does is what costs, not the pipe.
    """
    cores = os.cpu_count() or 2
    return max(2, min(cores // 2, 16))


def js_parallelism(env=None) -> int:
    """The Node slots: ``CURIO_JS_PARALLELISM`` (``--js-parallelism``) when it
    is a positive number, else :func:`default_js_parallelism`."""
    env = os.environ if env is None else env
    try:
        configured = int(env.get("CURIO_JS_PARALLELISM", ""))
    except (TypeError, ValueError):
        configured = 0
    return configured if configured > 0 else default_js_parallelism()


def usable_cpus() -> int:
    """How many CPUs this process may run on: its affinity mask, else the
    host's count. A node run's CPU allowance counts them too
    (``runner.IsolationConfig``)."""
    affinity = getattr(os, "sched_getaffinity", None)
    if affinity is not None:
        try:
            return max(1, len(affinity(0)))
        except OSError:
            pass
    return os.cpu_count() or 1


def default_read_parallelism() -> int:
    """How many reads of stored files may run at once when nobody says
    otherwise: one per usable CPU, at least 2 and at most 8. A read waits for
    its file and then for the CPU, so fewer slots than CPUs leaves CPUs idle
    while reads queue; eight matches the node runs' ceiling, whose memory
    each read's budget is beside."""
    return max(2, min(usable_cpus(), 8))


def read_parallelism(env=None) -> int:
    """The read slots: ``CURIO_READ_PARALLELISM`` (``--read-parallelism``)
    when it is a positive number, else :func:`default_read_parallelism`."""
    env = os.environ if env is None else env
    try:
        configured = int(env.get("CURIO_READ_PARALLELISM", ""))
    except (TypeError, ValueError):
        configured = 0
    return configured if configured > 0 else default_read_parallelism()


def map_tile_builds(read_slots: int) -> tuple:
    """``(accounts', visitors')``: how many large rasters a sandbox of
    *read_slots* read slots makes ready for map tiles at once, each in a
    process of its own beside those slots: one for accounts, two with eight
    slots or more, and one that dashboards' visitors and hosted guests
    share."""
    return (2 if read_slots >= 8 else 1), 1


def tool_places(read_slots: int) -> tuple:
    """``(accounts', hosted guests')``: how many calls of the tools node
    packages define a sandbox of *read_slots* read slots runs at once, each in
    a process of its own beside those slots and the node runs': two for
    accounts, each of which holds one at a time, so that one long call holds
    up no other account's, and one that hosted guests share, and twice as many
    of each with eight slots or more."""
    return (4, 2) if read_slots >= 8 else (2, 1)
