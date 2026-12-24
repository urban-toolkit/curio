"""The six-hour sweep also empties the sandbox's store of what is past its days.

Every run's output is kept ``kept.KEPT_DAYS`` in the shared data directory,
saved or not, then goes (``kept.sweep_store``, the sandbox's
``/artifacts/sweep``), but each node's last result. A saved output is the Data
Catalog's file, which keeps it. The sandbox's half is pinned in
``sandbox/tests/test_store_sweep.py``.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
from utk_curio.backend.tests.test_datasets.computed_test_helpers import create_project
from utk_curio.common.kept_sessions import new_session_id


class _Answer:
    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


def test_the_store_is_asked_to_forget_what_it_made_before_the_kept_days(app, monkeypatch):
    sent = []

    def sandbox_request(method, path, **kwargs):
        sent.append((method, path, json.loads(kwargs["data"])))
        return _Answer({"forgotten": 4})

    monkeypatch.setattr(kept, "sandbox_request", sandbox_request)

    forgotten = kept.sweep_store(now=datetime(2026, 10, 25, 12, 0))

    week_before = datetime(2026, 10, 18, 12, 0, tzinfo=timezone.utc)
    assert sent == [("post", "/artifacts/sweep", {"madeBefore": int(week_before.timestamp() * 1000), "keep": []})]
    assert kept.KEPT_DAYS == 7
    assert forgotten == 4


def test_a_nodes_last_result_still_reads_after_the_sweeps_and_the_ones_before_it_are_gone(
    client, db, user_and_token, monkeypatch,
):
    """The backend's sweeps, answered by the sandbox's own routes over its
    own store: a tuple made 20 days ago, its node's last result, reads whole;
    the one made before it is gone."""
    import pandas as pd

    from utk_curio.sandbox.app import app as sandbox_app
    from utk_curio.sandbox.util import parsers

    monkeypatch.delenv("CURIO_SANDBOX_TOKEN", raising=False)
    monkeypatch.setattr(kept, "sandbox_request", lambda method, path, *, label, timeout, **sent: _Answer(
        sandbox_app.test_client().open(path, method=method.upper(), **sent).get_json()))
    _user, token = user_and_token
    project_id = create_project(client, token, name="Last results")
    names, sessions = [], []
    for days in (30, 20):
        made = naive_utc_now() - timedelta(days=days)
        stamp = int(made.replace(tzinfo=timezone.utc).timestamp() * 1000)
        ids = iter([f"{stamp + n:013d}_{days:08x}" for n in range(9)])
        monkeypatch.setattr(parsers, "_make_id", lambda: next(ids))
        sessions.append(new_session_id())
        names.append(parsers.save_to_duckdb(tuple(pd.DataFrame({"n": [days, n]}) for n in (1, 2)),
                                            session_id=sessions[-1]))
        db.session.add(KeptStepOutput(
            project_id=project_id, node_id="a", step_key=f"key-{days}", session_id=sessions[-1],
            output=json.dumps({"path": names[-1], "dataType": "outputs"}), output_path=names[-1],
            made_by=kept.MADE_BY_OWNER, created_at=made, used_at=made,
        ))
        db.session.commit()

    assert kept.prune() == 1
    kept.sweep_store()

    read = parsers.load_from_duckdb(names[1], session_id=sessions[1])
    assert [part["n"].tolist() for part in read] == [[20, 1], [20, 2]]
    with pytest.raises(KeyError, match=names[0]):
        parsers.load_from_duckdb(names[0], session_id=sessions[0])


def test_the_six_hour_sweep_sweeps_the_store_after_the_kept_outputs(app, monkeypatch):
    from utk_curio.backend.app.datasets.install import media_grants

    done = []
    timers = []

    class Timer:
        def __init__(self, seconds, function):
            timers.append((seconds, function))
            self.daemon = False

        def start(self):
            pass

    monkeypatch.setattr(kept, "prune_quietly", lambda: done.append("kept outputs"))
    monkeypatch.setattr(kept, "forget_gone_nodes_quietly", lambda: done.append("nodes that are gone"))
    monkeypatch.setattr(kept, "sweep_store_quietly", lambda: done.append("store"))
    monkeypatch.setattr(kept, "sweep_kept_media_quietly", lambda: done.append("runs' folders"))
    monkeypatch.setattr(kept, "sweep_tiles_quietly", lambda: done.append("map tiles"))
    monkeypatch.setattr(media_grants, "open_saved_outputs_quietly", lambda: done.append("saved outputs"))
    monkeypatch.setattr(kept, "_prune_timer", None)
    monkeypatch.setattr(kept.threading, "Timer", Timer)

    # The scheduler starts only outside the test rig. The flag also picks the
    # state folder (``curio_root``), so it is off only while the scheduler
    # starts.
    with monkeypatch.context() as starting:
        starting.setattr("utk_curio.backend.config._is_testing", lambda: False)
        kept.start_prune_scheduler(app)
    first_after, sweep = timers[0]
    sweep()

    assert first_after == 60
    assert done == [
        "kept outputs", "nodes that are gone", "store", "runs' folders", "map tiles", "saved outputs",
    ]
    assert timers[1][0] == kept.PRUNE_INTERVAL_HOURS * 3600


def test_a_sweep_the_sandbox_cannot_take_is_logged_and_left_to_the_next(app, monkeypatch, caplog):
    def unreachable(*_args, **_kwargs):
        raise ConnectionError("the sandbox is down")

    monkeypatch.setattr(kept, "sandbox_request", unreachable)

    with caplog.at_level("ERROR", logger=kept.log.name):
        kept.sweep_store_quietly()

    assert "could not sweep the store's artifacts" in caplog.text


def test_a_sweep_of_the_map_tiles_that_fails_is_logged_and_left_to_the_next(monkeypatch, caplog):
    from utk_curio.backend.app.discovery.infrastructure import tile_store

    def unreadable():
        raise OSError("the disk is gone")

    monkeypatch.setattr(tile_store, "sweep", unreadable)

    with caplog.at_level("ERROR", logger=kept.log.name):
        kept.sweep_tiles_quietly()

    assert "could not sweep the map tiles" in caplog.text
