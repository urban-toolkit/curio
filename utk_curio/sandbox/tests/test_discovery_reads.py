"""The reads of a Discovery job (``runner.DISCOVERY_READS``): each has a node
run's memory budget, and together with the other reads adds make they take
at most every read slot but one, so a view's read is served while they run.

The first test needs no zygote; the others take a sandbox whose isolation is
on (``read_children`` in conftest.py).
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

#: Every kind of read a Discovery job asks the sandbox for.
DISCOVERY_KINDS = (
    "discovery.area", "discovery.combine", "discovery.gtfs", "discovery.json_lines", "discovery.metadata",
    "discovery.osm_layer", "discovery.parquet_footer", "discovery.parquet_rows",
)


def test_every_discovery_read_has_a_node_runs_budget():
    """Each kind of read a Discovery job makes, every kind named
    ``discovery.``, runs with a node run's limits, its memory budget
    ``--exec-memory-mb``, as ``json.wrapper`` does, while a view's read keeps
    the budget of a read (``runner.READ_MEMORY_MB``)."""
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.reads.kinds import KINDS

    config = SimpleNamespace(limits={"memory_mb": 8192, "cpu_seconds": 600, "nproc": 256})

    assert sorted(kind for kind in KINDS if kind.startswith("discovery.")) == list(DISCOVERY_KINDS)
    assert {kind: runner.read_limits(config, kind) for kind in DISCOVERY_KINDS} == {
        kind: config.limits for kind in DISCOVERY_KINDS
    }
    assert runner.read_limits(config, "geo.preview") == {**config.limits, "memory_mb": runner.READ_MEMORY_MB}


def test_a_views_read_is_served_while_discovery_reads_hold_the_slots_they_may_take(read_children, monkeypatch):
    """With two read slots, a Discovery job's reads take at most one of them
    however many there are: a raster's ``/raster`` is served while two reads
    of an area's box (``discovery.area``), each held before its child
    starts, wait."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner, supervisor
    from utk_curio.sandbox.tests.test_confined_reads import _cells_tif, _raster, _stored

    config = read_children.config
    two_slots = runner.IsolationConfig(
        socket_path=config.socket_path, limits=config.limits, wall_timeout=config.wall_timeout,
        exec_uid=config.exec_uid, parallelism=config.parallelism, read_parallelism=2,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, two_slots))
    art_id = _stored(_cells_tif(read_children.folder / "cells.tif"))
    entered, release = threading.Semaphore(0), threading.Event()
    real_run = supervisor.ZygoteClient.run

    def run(self, request, *args, **kwargs):
        if (request.get("read") or {}).get("kind") == "discovery.area":
            entered.release()
            release.wait(60)
        return real_run(self, request, *args, **kwargs)

    monkeypatch.setattr(supervisor.ZygoteClient, "run", run)
    answers = {}

    def area(index):
        response = api.app.test_client().post("/read", json={
            "kind": "discovery.area", "files": [],
            "options": {"crs": "EPSG:3857", "area": [-87.64, 41.87, -87.62, 41.89]},
        })
        try:
            answers[f"area {index}"] = response.status_code
        finally:
            response.close()

    def view():
        answers["view"] = _raster(art_id)[0]

    areas = [threading.Thread(target=area, args=(index,), daemon=True) for index in range(2)]
    viewing = threading.Thread(target=view, daemon=True)
    try:
        for thread in areas:
            thread.start()
        assert entered.acquire(timeout=60), "no read of a Discovery job reached its child"
        # The second, where the slots let it start.
        second_started = entered.acquire(timeout=2)
        viewing.start()
        viewing.join(timeout=30)
        served_while_held = answers.get("view")
    finally:
        release.set()
        for thread in (*areas, viewing):
            if thread.ident is not None:
                thread.join(timeout=60)

    assert served_while_held == 200, f"the view was not served while the Discovery reads waited: {answers}"
    assert not second_started, "both reads of a Discovery job took one of the two read slots"
    assert (answers.get("area 0"), answers.get("area 1")) == (200, 200), answers
