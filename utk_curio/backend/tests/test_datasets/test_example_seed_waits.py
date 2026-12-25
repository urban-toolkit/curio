"""Putting Curio's dataflows in place waits for the database instead of failing.

Each example was seeded in its own SAVEPOINT. With the driver's legacy
transaction control the SAVEPOINT opened the transaction, and the reads in it
fixed the connection's snapshot before its ``INSERT``. SQLite refuses such a
write at once, without calling the busy handler, while another connection
holds the write lock or has committed since that snapshot. ``ROLLBACK TO
SAVEPOINT`` kept the snapshot, so every later example failed too ("Failed to
seed example").

Curio's own account has the one set of them (``projects/seed.py``), which a
start puts in place, where each account was given its own at sign-up and in a
listing. The interleavings are forced with events, every connection's busy
timeout is squeezed to 2 s, and the database is a file, as on a server
(``file_db_app``).
"""
from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
import time
from collections import Counter

import pytest
from sqlalchemy import event

from utk_curio.backend.app.projects import seed, storage
from utk_curio.backend.extensions import db
from utk_curio.backend.tests._support.curio_account import curio_account
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_save_lock_order import (  # noqa: F401
    HOLD_SECONDS,
    STEP_SECONDS,
    _assert_finished_in_time,
    _release_and_join,
    _start,
    squeezed_busy_timeout,
)

TOKEN = "seed-waits-token"
SEED_LOGGER = "utk_curio.backend.app.projects.seed"
# How long the second caller waits on the database before the held one goes on.
WAIT_SECONDS = 0.2
# What asks SQLite for its write lock: a ``BEGIN IMMEDIATE``, or a project row's
# ``INSERT`` in a transaction that has not taken the lock yet.
_ASKS_FOR_THE_WRITE_LOCK = re.compile(
    r"\s*(?:BEGIN\s+IMMEDIATE\b|INSERT\s+INTO\s+project\b)", re.IGNORECASE,
)


@pytest.fixture(autouse=True)
def examples_enabled(monkeypatch):
    """Seeding is on, as on a stack started with ``--with-examples``."""
    monkeypatch.setenv("CURIO_SEED_EXAMPLES", "1")


@pytest.fixture()
def curios_id(file_db_app):
    """Curio's account, with no dataflows yet."""
    return curio_account().id


@pytest.fixture()
def erin(file_db_app):
    """Erin, an account, and her session token."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username="erin", name="Erin", email="erin@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKEN))
    db.session.commit()
    return user.id


def _spec() -> dict:
    return {"dataflow": {"name": "Seed waits", "nodes": [
        {"id": "a", "type": "curio.builtin/python-computation", "content": "return 1"},
    ], "edges": []}}


def _create_project(application) -> str:
    response = application.test_client().post(
        "/api/projects",
        data=json.dumps({"name": "Seed waits", "spec": _spec(), "outputs": []}),
        headers=auth_headers(TOKEN),
    )
    assert response.status_code == 201, response.get_data(as_text=True)
    return response.get_json()["id"]


def _save(application, project_id: str):
    """The canvas's save of Erin's own project."""
    return application.test_client().put(
        f"/api/projects/{project_id}",
        data=json.dumps({"spec": _spec(), "outputs": []}),
        headers=auth_headers(TOKEN),
    )


def _example_ids() -> list:
    """The ids of every example Curio's account should have, sorted."""
    ids = sorted(seed._example_id(entry.key) for entry in seed.shipped_dataflows())
    assert ids, "no shipped dataflows to seed"
    return ids


def _seed_and_list(application, curios_id: int) -> tuple:
    """Put Curio's dataflows in place, then list them as Curio's gallery does.
    Returns how many it wrote and the example ids it lists."""
    from utk_curio.backend.app.projects import services
    from utk_curio.backend.app.users.models import User

    with application.app_context():
        curio = db.session.get(User, curios_id)
        seeded = seed.seed_example_projects(curio)
        listed = sorted(s.id for s in services.list_projects(curio) if s.owner == "curio")
        return seeded, listed


def _hold_at_first_spec_write(monkeypatch, thread_name: str):
    """Hold *thread_name* at its first spec write. A seeder and a save each
    write the project's row just before it, so the held thread holds SQLite's
    write lock. Returns the (reached, release) events."""
    reached, release = threading.Event(), threading.Event()
    real = storage.write_spec

    def held(user_key, project_id, spec):
        if threading.current_thread().name == thread_name and not reached.is_set():
            reached.set()
            release.wait(timeout=HOLD_SECONDS)
        return real(user_key, project_id, spec)

    monkeypatch.setattr(storage, "write_spec", held)
    return reached, release


@contextlib.contextmanager
def _signal_at_write_lock(signal: threading.Event, thread_name: str):
    """Set *signal* when *thread_name* asks SQLite for its write lock."""
    def observe(_conn, _cursor, statement, _parameters, _context, _executemany):
        if (threading.current_thread().name == thread_name
                and _ASKS_FOR_THE_WRITE_LOCK.match(statement)):
            signal.set()

    engine = db.engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", observe)


def _seed_errors(caplog) -> list:
    return [
        f"{record.getMessage()}: {record.exc_info[1] if record.exc_info else ''}"
        for record in caplog.records
        if record.name == SEED_LOGGER and record.levelno >= logging.WARNING
    ]


def _not_seeded_once(curios_id: int, example_ids: list) -> dict:
    """Each example whose row count or spec write count is not 1, with both."""
    from utk_curio.backend.app.projects.models import Project

    rows = Counter(row.id for row in Project.query.filter_by(user_id=curios_id).all())
    counts = {
        project_id: (rows[project_id], storage.spec_revision(str(curios_id), project_id))
        for project_id in example_ids
    }
    return {project_id: count for project_id, count in counts.items() if count != (1, 1)}


def _without_the_default_agents(curios_id: int, example_ids: list) -> dict:
    """Each example whose agents are not the ones every account has by
    default, with the agents it has."""
    from utk_curio.backend.app.agents.repositories import project_agents
    from utk_curio.backend.app.agents.service import default_agent_coords

    wanted = sorted(default_agent_coords())
    held = {
        project_id: project_agents.project_agents(storage.read_spec(str(curios_id), project_id))
        for project_id in example_ids
    }
    return {project_id: agents for project_id, agents in held.items() if agents != wanted}


def test_two_walks_at_once_write_the_examples_once(
    file_db_app, curios_id, squeezed_busy_timeout, monkeypatch, caplog,
):
    """Two walks put Curio's dataflows in place at once. The first is held
    while it writes its first example. The second must wait for it, then find
    every example in place and list it, rather than fail every write at once
    and list none."""
    caplog.set_level(logging.WARNING, logger=SEED_LOGGER)
    examples = _example_ids()
    reached, release = _hold_at_first_spec_write(monkeypatch, "first walk")
    in_position = threading.Event()

    threads: list = []
    with _signal_at_write_lock(in_position, "second walk"):
        try:
            first = _start(threads, "first walk", lambda: _seed_and_list(file_db_app, curios_id))
            assert reached.wait(STEP_SECONDS), "the first walk never wrote its first example"
            second = _start(threads, "second walk", lambda: _seed_and_list(file_db_app, curios_id))
            assert in_position.wait(STEP_SECONDS), "the second walk never asked for the write lock"
            time.sleep(WAIT_SECONDS)
        finally:
            released_at = _release_and_join(threads, release)

    errors = _seed_errors(caplog)
    assert not errors, f"{len(errors)} seeding errors, the first: {errors[:3]}"
    _assert_finished_in_time({"first walk": first, "second walk": second}, released_at)
    for name, outcome in (("first walk", first), ("second walk", second)):
        listed = outcome["value"][1]
        assert listed == examples, f"the {name} listed {len(listed)} of {len(examples)} examples"
    assert sorted([first["value"][0], second["value"][0]]) == [0, len(examples)]
    assert second["done_at"] > released_at, "the second walk did not wait for the first"
    assert _not_seeded_once(curios_id, examples) == {}
    assert _without_the_default_agents(curios_id, examples) == {}


def test_a_walk_during_a_save_waits_for_the_database(
    file_db_app, curios_id, erin, squeezed_busy_timeout, monkeypatch, caplog,
):
    """Curio's dataflows are put in place while a save of an account's project
    holds SQLite's write lock. The walk must wait for the save rather than
    fail every example at once: no account's gallery would list any until the
    next start."""
    caplog.set_level(logging.WARNING, logger=SEED_LOGGER)
    examples = _example_ids()
    project_id = _create_project(file_db_app)
    reached, release = _hold_at_first_spec_write(monkeypatch, "save")
    asked = threading.Event()

    threads: list = []
    with _signal_at_write_lock(asked, "walk"):
        try:
            save = _start(threads, "save", lambda: _save(file_db_app, project_id))
            assert reached.wait(STEP_SECONDS), "the save never wrote its project's row"
            walk = _start(threads, "walk", lambda: _seed_and_list(file_db_app, curios_id))
            assert asked.wait(STEP_SECONDS), "the walk never asked for the write lock"
            time.sleep(WAIT_SECONDS)
        finally:
            released_at = _release_and_join(threads, release)

    errors = _seed_errors(caplog)
    assert not errors, f"{len(errors)} seeding errors, the first: {errors[:3]}"
    _assert_finished_in_time({"save": save, "walk": walk}, released_at)
    assert save["value"].status_code == 200, save["value"].get_data(as_text=True)
    assert walk["value"] == (len(examples), examples)
    # A later walk writes nothing more and still shows every example.
    assert _seed_and_list(file_db_app, curios_id) == (0, examples)
    assert _not_seeded_once(curios_id, examples) == {}
    assert _without_the_default_agents(curios_id, examples) == {}
