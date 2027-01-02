"""The test-only routes act on every backend process of a start.

``curio.py start --backend-processes N`` runs N backends behind nginx. A
testing route names no dataflow, so nginx sends it to the home process, while
what it changes lives in each process's memory: the record clock, Curio's LLM
endpoints, the run hold, pip's behaviour and settings, the import path, and the
door a reset closes. So the process a call reaches makes the change and sends
it to every other process of the start over 127.0.0.1, signed with the start's
secret, and the call fails, naming the process, when one did not take it. A
reset closes every process's door before it deletes anything, and opens every
one after. With one process nothing is sent.

Here this app is the home process of two. Both processes' ports are servers in
the test (``_support/backend_group_fakes.AnotherBackend``): the other process
answers each call as a backend does, and this process's own port must get
none. The last tests send such a call to this app as the other process. New
names are imported in each test, so a checkout without them fails test by test.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import event, text

from utk_curio.backend.app import create_app
from utk_curio.backend.extensions import db as _db
from utk_curio.backend.tests._support.backend_group_fakes import AnotherBackend
from utk_curio.backend.tests._support.offline_wheels import WheelLibrary, build_wheel, wheel_file_name
from utk_curio.backend.tests._unit_fixtures import TestConfig, tmp_curio  # noqa: F401
from utk_curio.backend.tests.test_collaboration._processes import as_process, as_the_one_process

#: The secret the start's backends show each other, and the header it travels in.
SECRET = "the start's own secret"
TOKEN_HEADER = "X-Curio-Backend-Token"
TOKEN = "every-process-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
#: pip's settings the wheelhouse points every process at.
PIP_KEYS = ("PIP_NO_INDEX", "PIP_FIND_LINKS", "PIP_DISABLE_PIP_VERSION_CHECK")
LIB = WheelLibrary(dist="curio-wheelhouse-forks", version="1.0.0", module="curio_wheelhouse_forks",
                   message="curio-wheelhouse-forks 1.0.0 from the test wheelhouse")
#: An endpoint file, with a key that is no one's.
ENDPOINT_FILE = "[Gateway]\napi_key = not-a-real-key\nmodels = model-a, model-b\n"
#: What a process that closed its door for a reset answers: it waited for
#: nothing and left nothing going.
CLOSED = {"waited_for": [], "waited_seconds": 0.0, "still_running": [], "agent_jobs": [],
          "agent_jobs_still_running": [], "runs": [], "runs_still_going": []}


@pytest.fixture()
def app(tmp_curio, tmp_path):  # noqa: F811
    """The app on a SQLite file, so each thread gets its own connection."""
    class FileTestConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'every-process.db'}"

    application = create_app(FileTestConfig)
    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()
        _db.engine.dispose()


@pytest.fixture()
def user_id(app):
    """Rita, with a session."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username="rita", name="Rita", email="rita@test.com")
    _db.session.add(user)
    _db.session.flush()
    _db.session.add(UserSession(user_id=user.id, token=TOKEN))
    _db.session.commit()
    return user.id


@pytest.fixture()
def start(monkeypatch):
    """This app as the home process of a start of two; ``itself`` is a server
    at this process's own port, which must get no call, and ``other`` the
    other process."""
    with AnotherBackend() as itself, AnotherBackend() as other:
        as_process(monkeypatch, 0)
        monkeypatch.setenv("CURIO_BACKEND_PORTS", f"{itself.port},{other.port}")
        monkeypatch.setenv("CURIO_BACKEND_TOKEN", SECRET)
        other.results.update({
            "run-hold": lambda arguments: {"held": bool(arguments.get("hold")), "waiting": 0},
            "reset.close": dict(CLOSED),
        })
        yield SimpleNamespace(itself=itself, other=other)


@pytest.fixture()
def as_the_other(monkeypatch):
    """This app as process 1 of 2. The home process's port is a server in the
    test, which must get no call: a change another process sent is made here
    alone."""
    with AnotherBackend() as home:
        as_process(monkeypatch, 1)
        monkeypatch.setenv("CURIO_BACKEND_PORTS", f"{home.port},{home.port + 1}")
        monkeypatch.setenv("CURIO_BACKEND_TOKEN", SECRET)
        yield home


@pytest.fixture()
def import_path_put_back(monkeypatch):
    """``sys.path`` and ``PYTHONPATH`` back as they were after the test,
    whatever it left on them."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    if "PYTHONPATH" in os.environ:
        monkeypatch.setenv("PYTHONPATH", os.environ["PYTHONPATH"])
    else:
        monkeypatch.delenv("PYTHONPATH", raising=False)


@pytest.fixture()
def tile_service(monkeypatch):
    """A map tile service in place of the request for a tile
    (``_support/tile_service.py``), and nothing known of any tile before the
    test or after it."""
    from utk_curio.backend.app.discovery.application import source_tiles, tile_home
    from utk_curio.backend.tests._support.tile_service import StandIn

    service = StandIn()
    monkeypatch.setattr(tile_home, "fetch", service)
    source_tiles.forget()
    yield service
    service.may_answer.set()
    source_tiles.forget()


def _photo(host: str):
    """A photo the service at *host* gives, of which one person may ask for 2
    tiles a day."""
    from utk_curio.backend.app.discovery.application.tile_home import Photo
    from utk_curio.backend.app.discovery.application.tile_rules import Service

    return Photo(digest=host[0] * 64, service=Service(host, at_once=4, per_minute=600, per_day=2), name="Example",
                 size=256, address=lambda tile: f"https://{host}/{tile.tile_id}")


def _post(client, route: str, body: dict | None = None):
    return client.post(f"/api/testing/{route}", data=json.dumps(body or {}), content_type="application/json")


def _sent_here(client, step: str, arguments: dict, token: str | None = SECRET):
    """A step another backend process of the start sends this one."""
    return client.post(f"/internal/testing/{step}", data=json.dumps({"arguments": arguments}),
                       content_type="application/json", headers={TOKEN_HEADER: token} if token else {})


def _signed(backend: AnotherBackend) -> None:
    assert backend.calls and {call["token"] for call in backend.calls} == {SECRET}, (
        f"a change reached another process without the start's secret: {backend.calls}"
    )


def _users() -> int:
    return _db.session.execute(text('SELECT COUNT(*) FROM "user"')).scalar()


class _UserDelete:
    """Calls *on_delete* when anything deletes the ``user`` table's rows."""

    def __init__(self, on_delete):
        self._on_delete = on_delete

    def _observe(self, _conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.strip().upper() == 'DELETE FROM "USER"':
            self._on_delete()

    def __enter__(self):
        event.listen(_db.engine, "before_cursor_execute", self._observe)
        return self

    def __exit__(self, *_exc):
        event.remove(_db.engine, "before_cursor_execute", self._observe)
        return False


# ---------------------------------------------------------------------------
# A change is made in every process
# ---------------------------------------------------------------------------

def test_the_record_clock_is_set_in_every_process_and_put_back_in_every_one(app, start, monkeypatch):
    """A catalog capture dates the records it makes on the test's own date,
    whichever process makes them. With one process nothing is sent."""
    from utk_curio.backend.app.common import record_clock

    client = app.test_client()
    moment = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)
    try:
        set_it = _post(client, "clock", {"now": moment.isoformat()})
        here = record_clock.utc_now()
        put_back = client.delete("/api/testing/clock")
        back_here = record_clock.utc_now()
        sent_by_two = start.other.steps()
        as_the_one_process(monkeypatch)
        alone = _post(client, "clock", {"now": moment.isoformat()})
    finally:
        record_clock.set_now(None)

    assert (set_it.status_code, put_back.status_code, alone.status_code) == (200, 200, 200), (
        set_it.get_data(as_text=True), put_back.get_data(as_text=True), alone.get_data(as_text=True))
    assert abs((here - moment).total_seconds()) < 60, f"this process's record clock read {here}"
    assert abs((back_here - datetime.now(timezone.utc)).total_seconds()) < 60, back_here
    assert [call["path"] for call in start.other.calls] == ["/internal/testing/clock"] * 2, start.other.calls
    _signed(start.other)
    (_, sent), (_, back) = sent_by_two
    other_reads = datetime.now(timezone.utc) + timedelta(microseconds=sent["offsetMicroseconds"])
    assert abs((other_reads - moment).total_seconds()) < 60, f"the other process's clock would read {other_reads}"
    assert back == {"offsetMicroseconds": 0}, back
    assert start.other.steps() == sent_by_two, "a start of one process sent the clock on"
    assert start.itself.calls == [], "the process that made the change sent it to itself"


def test_a_stopped_record_clock_stands_at_one_time_in_every_process(app, start):
    """A capture that shows times to the second stops the record clock: every
    process reads the one time the test gave, a node's runs stamped in any of
    them included, until the clock is put back."""
    from utk_curio.backend.app.common import record_clock

    client = app.test_client()
    moment = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)
    try:
        stop_it = _post(client, "clock", {"now": moment.isoformat(), "stopped": True})
        here, here_again = record_clock.utc_now(), record_clock.utc_now()
        put_back = client.delete("/api/testing/clock")
        back_here = record_clock.utc_now()
    finally:
        record_clock.set_now(None)

    assert (stop_it.status_code, put_back.status_code) == (200, 200), (
        stop_it.get_data(as_text=True), put_back.get_data(as_text=True))
    assert stop_it.get_json()["now"] == "2026-10-24T06:00:00Z", stop_it.get_json()
    assert here == here_again == moment, f"this process's record clock read {here}, then {here_again}"
    assert abs((back_here - datetime.now(timezone.utc)).total_seconds()) < 60, back_here
    assert start.other.steps() == [
        ("clock", {"stoppedAt": "2026-10-24T06:00:00Z"}),
        ("clock", {"offsetMicroseconds": 0}),
    ], start.other.steps()
    _signed(start.other)
    assert start.itself.calls == [], "the process that made the change sent it to itself"


def test_curios_llm_endpoints_are_set_in_every_process_and_put_back_in_every_one(app, start):
    """The stress stage's agents and a guest's page read the scripted model,
    or a test's endpoint file, in whichever process serves them."""
    from utk_curio.backend import config as settings

    client = app.test_client()
    launch = tuple(settings.DEFAULT_LLM_ENDPOINTS)
    try:
        scripted = _post(client, "llm-deployment", {"scripted": True})
        offered = [endpoint.name for endpoint in settings.DEFAULT_LLM_ENDPOINTS]
        from_a_file = _post(client, "llm-deployment", {"file": ENDPOINT_FILE})
        put_back = client.delete("/api/testing/llm-deployment")
        back = tuple(settings.DEFAULT_LLM_ENDPOINTS)
    finally:
        settings.DEFAULT_LLM_ENDPOINTS = launch

    assert [answer.status_code for answer in (scripted, from_a_file, put_back)] == [200, 200, 200], (
        scripted.get_data(as_text=True), from_a_file.get_data(as_text=True))
    assert offered == ["Scripted"], offered
    assert back == launch, "the launch's endpoints did not come back here"
    assert start.other.steps() == [
        ("llm-deployment", {"scripted": True}),
        ("llm-deployment", {"file": ENDPOINT_FILE}),
        ("llm-deployment", {"restore": True}),
    ], start.other.calls
    _signed(start.other)


def test_a_tests_server_of_runs_is_one_for_every_process_until_it_is_taken_back(app, start):
    """Started once, by the process the call reached, which says to every other
    its address, its port, its key and its certificate."""
    from utk_curio.backend import config as settings
    from utk_curio.backend.app.execution import run_servers as asking
    from utk_curio.common import run_servers

    client, launch = app.test_client(), settings.RUN_SERVERS
    document = {"hours": 2, "runs": [{"name": "root", "rain": 1}]}

    def asked(**how) -> dict:
        [run] = asking.ask(settings.RUN_SERVERS["localhost"], document, package="", version="", **how)["runs"]
        return run

    try:
        started = _post(client, "run-server", {})
        here = settings.RUN_SERVERS
        asked(asker={"name": "rita", "dataflow": "0" * 16, "node": "0" * 16})
        goes = _post(client, "run-server", {"start": True, "hours": 1})
        one_hour = asked()
        refused = _post(client, "run-server", {"hours": "2"})
        _post(client, "run-server", {"silent": True})
        with pytest.raises(asking.NoAnswer):
            asked(within=1.0)
        _post(client, "run-server", {"silent": False})
        assert asked() == one_hour
        stands = _post(client, "run-server", {"runs": {"root": {
            "state": "failed", "done": 2, "says": "It broke off.",
            "files": {"d01/a.txt": base64.b64encode(b"an hour").decode("ascii")},
        }}})
        broke_off = asked()
        taken_back = client.delete("/api/testing/run-server")
        back = settings.RUN_SERVERS
    finally:
        client.delete("/api/testing/run-server")
        asking._silent.clear()
        settings.RUN_SERVERS = launch

    assert [answer.status_code for answer in (started, goes, refused, taken_back)] == [200, 200, 400, 200]
    assert started.get_json() == {"address": "localhost", "asked": [], "runs": []} and list(here) == ["localhost"]
    assert [ask["send"] for ask in goes.get_json()["asked"]] == [True]
    assert goes.get_json()["runs"] == [{"name": "root", "state": "running"}]
    assert (one_hour["state"], one_hour["done"], len(one_hour["files"])) == ("running", 1, 1)
    assert stands.get_json()["runs"] == [{"name": "root", "state": "failed"}]
    assert broke_off == {
        **one_hour, "state": "failed", "step": None, "done": 2, "left_s": None, "says": "It broke off.",
        "files": [{"name": "d01/a.txt", "sha256": hashlib.sha256(b"an hour").hexdigest(), "size": 7}],
    }
    assert back is launch, "the launch's servers did not come back here"
    (step, sent), last, *_more = start.other.steps()
    assert step == "run-servers" and run_servers.parse_servers(sent["file"], "what the other got") == here
    assert last == ("run-servers", {})
    _signed(start.other)
    with pytest.raises(asking.NoAnswer):
        asking.ask(here["localhost"], document, package="", version="", within=5.0)


def test_a_tests_server_of_runs_outlives_a_reset_that_leaves_it_and_no_other(app, start):
    """As a real one does, which goes on with its runs while Curio is emptied."""
    from utk_curio.backend import config as settings
    from utk_curio.backend.app.execution import run_servers as asking

    client, launch = app.test_client(), settings.RUN_SERVERS
    document, asker = {"hours": 2, "runs": [{"name": "root"}]}, {"name": "rita", "dataflow": "0" * 16, "node": "0" * 16}

    def reset(**body):
        answer = _post(client, "reset-db", body)
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return settings.RUN_SERVERS, start.other.steps()[-1]

    try:
        _post(client, "run-server", {})
        here = settings.RUN_SERVERS
        asking.ask(here["localhost"], document, package="", version="", asker=asker)
        left, sent = reset(run_server=False)
        goes_on = _post(client, "run-server", {}).get_json()
        put_back, sent_last = reset()
    finally:
        client.delete("/api/testing/run-server")
        settings.RUN_SERVERS = launch

    assert left == here and sent == ("reset.open", {"restore": True, "run_server": False})
    assert goes_on["runs"] == [{"name": "root", "state": "on hold"}]
    assert put_back is launch and sent_last == ("reset.open", {"restore": True})
    with pytest.raises(asking.NoAnswer):
        asking.ask(here["localhost"], document, package="", version="", within=5.0)
    asking._silent.clear()


def test_the_scripted_endpoint_takes_a_model_name_of_a_tests_own(app, start):
    """A test that reads the monitor names the scripted model, so no other
    test's requests count on it; a name that is not a model id is refused
    before any process changes."""
    from utk_curio.backend import config as settings

    client = app.test_client()
    launch = tuple(settings.DEFAULT_LLM_ENDPOINTS)
    try:
        named = _post(client, "llm-deployment", {"scripted": True, "model": "scripted-1a2b3c4d"})
        offered = [list(endpoint.models) for endpoint in settings.DEFAULT_LLM_ENDPOINTS]
        refused = _post(client, "llm-deployment", {"scripted": True, "model": "https://llm.example.com/v1"})
        put_back = client.delete("/api/testing/llm-deployment")
    finally:
        settings.DEFAULT_LLM_ENDPOINTS = launch

    assert [answer.status_code for answer in (named, refused, put_back)] == [200, 400, 200], (
        named.get_data(as_text=True), refused.get_data(as_text=True))
    assert offered == [["scripted-1a2b3c4d"]], offered
    assert start.other.steps() == [
        ("llm-deployment", {"scripted": True, "model": "scripted-1a2b3c4d"}),
        ("llm-deployment", {"restore": True}),
    ], start.other.calls


def test_the_monitors_histories_are_written_now_in_every_process(app, start, monkeypatch, tmp_path):
    """A test reads the monitor's routes with every row its requests made,
    whichever process holds them, rather than a minute later: the call writes
    this process's and sends the step to every other. With one process
    nothing is sent."""
    from utk_curio.backend.app.monitor import llm_performance

    monkeypatch.setenv("CURIO_MONITOR_DIR", str(tmp_path / "monitor"))
    client = app.test_client()
    llm_performance.reset()
    try:
        llm_performance.record("gemma4", ms=1200, output_tokens=1)
        held = llm_performance.HISTORY.rows()
        written = _post(client, "monitor-flush")
        rows = [(row["model"], row["ms"], row["requests"]) for row in llm_performance.HISTORY.rows()]
        sent_by_two = start.other.steps()
        as_the_one_process(monkeypatch)
        alone = _post(client, "monitor-flush")
    finally:
        llm_performance.reset()

    assert (written.status_code, alone.status_code) == (200, 200), (
        written.get_data(as_text=True), alone.get_data(as_text=True))
    assert held == [], "a request's row was written before the call"
    assert "llm" in written.get_json()["written"], written.get_json()
    assert rows == [("gemma4", 1200, 1)]
    assert sent_by_two == [("monitor-flush", {})], start.other.calls
    _signed(start.other)
    assert start.other.steps() == sent_by_two, "a start of one process sent the step on"
    assert start.itself.calls == [], "the process that wrote sent the step to itself"


def test_what_every_process_asked_the_recorded_corpus_for_is_read_in_one_call(app, start, monkeypatch, tmp_path):
    """An e2e test reads that the backend asked a photo's service for nothing
    while a map drew. A map's request may reach any process, so the answer
    holds what each of them asked, and a process that does not say fails the
    call. With one process nothing is sent."""
    from utk_curio.backend.app.discovery.infrastructure import transport

    here, there = "https://photos.example.test/asked-here", "https://photos.example.test/asked-by-the-other"
    (tmp_path / "index.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv(transport.ENV_FIXTURES, str(tmp_path))
    monkeypatch.setattr(transport, "RECORDED_CALLS", [here])
    start.other.results["discovery-requests"] = {"requests": [there]}
    client = app.test_client()
    both = client.get("/api/testing/discovery-requests")
    sent_by_two = start.other.steps()
    start.other.failing["discovery-requests"] = "it lost its list"
    silent = client.get("/api/testing/discovery-requests")
    _signed(start.other)
    start.other.calls.clear()
    as_the_one_process(monkeypatch)
    alone = client.get("/api/testing/discovery-requests")

    assert (both.status_code, both.get_json()) == (200, {"requests": [here, there]}), both.get_data(as_text=True)
    assert sent_by_two == [("discovery-requests", {})]
    assert silent.status_code == 502 and "it lost its list" in silent.get_json()["error"], silent.get_data(as_text=True)
    assert (alone.status_code, alone.get_json()) == (200, {"requests": [here]}), alone.get_data(as_text=True)
    assert start.other.calls == [], "a start of one process asked another"
    assert start.itself.calls == [], "the process the call reached asked itself"


def test_runs_are_held_in_every_process_and_their_waiting_nodes_counted_together(app, start):
    """A run executes in its dataflow's process, so a hold holds every
    process, and the nodes waiting at it are those of every process."""
    from utk_curio.backend.app.runs import jobs as run_jobs

    start.other.results["run-hold"] = (
        lambda arguments: {"held": arguments["hold"], "waiting": 2} if "hold" in arguments
        else {"held": True, "waiting": 3})
    client = app.test_client()
    try:
        held = _post(client, "run-hold", {"hold": True})
        held_here = run_jobs.hold_state()["held"]
        read = client.get("/api/testing/run-hold")
        released = _post(client, "run-hold", {"hold": False})
    finally:
        run_jobs.set_hold(False)

    assert held.get_json() == {"held": True, "waiting": 2}, held.get_data(as_text=True)
    assert held_here is True, "this process did not hold its runs"
    assert read.get_json() == {"held": True, "waiting": 3}, read.get_data(as_text=True)
    assert released.get_json() == {"held": False, "waiting": 2}, released.get_data(as_text=True)
    assert start.other.steps() == [("run-hold", {"hold": True}), ("run-hold", {}), ("run-hold", {"hold": False})]
    _signed(start.other)


def test_pip_fails_on_purpose_in_every_process(app, start):
    """A package is added, and a dataflow's libraries installed, by
    whichever process the page reaches."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    names = ("install_python_deps", "import_failures", "import_failures_in")
    real = {name: getattr(pip_runner, name) for name in names}
    client = app.test_client()
    try:
        failing = _post(client, "pip-behaviour", {"mode": "install-error"})
        fails_here = pip_runner.install_python_deps is not real["install_python_deps"]
        normal = _post(client, "pip-behaviour", {"mode": "normal"})
        normal_here = pip_runner.install_python_deps is real["install_python_deps"]
    finally:
        for name, function in real.items():
            setattr(pip_runner, name, function)

    assert (failing.status_code, normal.status_code) == (200, 200), failing.get_data(as_text=True)
    assert fails_here and normal_here
    assert start.other.steps() == [("pip-behaviour", {"mode": "install-error"}),
                                   ("pip-behaviour", {"mode": "normal"})]
    _signed(start.other)


def test_the_wheelhouse_is_written_once_and_every_process_installs_from_it(app, start, monkeypatch):
    """The wheels and the uninstall touch the one disk and interpreter, so
    the process the call reached does them; every process's pip then reads
    the wheelhouse, and on restore every process's settings go back before
    the uninstall."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    for key in PIP_KEYS:
        monkeypatch.delenv(key, raising=False)
    happened: list = []
    monkeypatch.setattr(pip_runner, "uninstall_python_deps",
                        lambda dists, *args, **kwargs: happened.append(("uninstall", list(dists))))

    def other_process(arguments):
        if arguments.get("restore"):
            happened.append(("restored", None))
        else:
            happened.append(("pointed", sorted(path.name for path in Path(arguments["root"]).glob("*.whl"))))
        return {}

    start.other.results["wheelhouse"] = other_process
    wheel = {"filename": wheel_file_name(LIB), "content": base64.b64encode(build_wheel(LIB)).decode("ascii")}
    client = app.test_client()
    staged = _post(client, "wheelhouse", {"action": "stage", "wheels": [wheel]})
    settings_here = [os.environ.get(key) for key in PIP_KEYS]
    restored = _post(client, "wheelhouse", {"action": "restore"})

    assert (staged.status_code, restored.status_code) == (200, 200), staged.get_data(as_text=True)
    root = staged.get_json()["wheelhouse"]
    dist = "curio_wheelhouse_forks"
    assert settings_here == ["1", root, "1"], settings_here
    assert happened == [("uninstall", [dist]), ("pointed", [wheel_file_name(LIB)]),
                        ("restored", None), ("uninstall", [dist])], happened
    assert [key for key in PIP_KEYS if key in os.environ] == []
    assert start.other.steps() == [("wheelhouse", {"root": root}), ("wheelhouse", {"restore": True})]
    _signed(start.other)


def test_a_broken_library_is_written_once_and_put_on_every_processs_import_path(app, start, import_path_put_back):
    """pip's probe runs in a child of whichever process installs, so the fake
    is on every process's import path while it is staged."""
    client = app.test_client()
    installed = _post(client, "broken-library", {"action": "install", "name": "brokenforks"})
    path = (installed.get_json() or {}).get("path")
    on_path_here = path in sys.path
    removed = _post(client, "broken-library", {"action": "remove", "name": "brokenforks"})

    assert (installed.status_code, removed.status_code) == (200, 200), installed.get_data(as_text=True)
    assert on_path_here and path not in sys.path
    assert start.other.steps() == [("broken-library", {"path": path, "onPath": True}),
                                   ("broken-library", {"path": path, "onPath": False})]
    _signed(start.other)


def test_a_process_that_does_not_take_a_change_fails_the_call_and_is_named(app, start):
    from utk_curio.backend.app.common import record_clock

    start.other.failing["clock"] = "its clock would not move"
    client = app.test_client()
    try:
        answered = _post(client, "clock", {"now": "2026-10-24T06:00:00Z"})
    finally:
        record_clock.set_now(None)

    assert answered.status_code == 502, answered.get_data(as_text=True)
    error = answered.get_json()["error"]
    assert "backend process 1" in error and "its clock would not move" in error, error


# ---------------------------------------------------------------------------
# A reset closes every process before it deletes, and opens every one after
# ---------------------------------------------------------------------------

def test_a_reset_closes_every_process_before_it_deletes_and_opens_every_one_after(app, user_id, start):
    """Every process's requests, runs and agents are stopped and waited for
    before the rows are deleted: a request another process still served
    would write into the next test's tables."""
    order: list = []

    def closed(_arguments):
        order.append("closed")
        return {**CLOSED, "waited_for": ["GET /api/datasets"]}

    def opened(_arguments):
        order.append("opened")
        return {}

    start.other.results.update({"reset.close": closed, "reset.open": opened})
    with _UserDelete(lambda: order.append("deleted")):
        reset = app.test_client().post("/api/testing/reset-db", data="{}", content_type="application/json")

    assert reset.status_code == 200, reset.get_data(as_text=True)
    assert order == ["closed", "deleted", "opened"], order
    assert start.other.steps() == [("reset.close", {}), ("reset.open", {"restore": True})]
    assert reset.get_json()["waited_for"] == ["GET /api/datasets"], reset.get_json()
    assert _users() == 0
    _signed(start.other)


def test_a_run_still_going_in_another_process_keeps_every_row_and_opens_every_door(app, user_id, start):
    going = "run r1 of dataflow d1, running Loader (n1)"
    start.other.results["reset.close"] = {**CLOSED, "runs": ["run r1"], "runs_still_going": [going]}
    client = app.test_client()
    reset = client.post("/api/testing/reset-db", data="{}", content_type="application/json")
    late = client.get("/api/projects", headers=AUTH)

    assert reset.status_code == 409, reset.get_data(as_text=True)
    assert going in reset.get_json()["error"] and reset.get_json()["runs_still_going"] == [going]
    assert _users() == 1, "a reset deleted rows under a run another process still ran"
    assert start.other.steps() == [("reset.close", {}), ("reset.open", {"restore": False})]
    assert late.status_code == 200, f"this process's door stayed closed: {late.status_code}"


def test_a_process_that_cannot_close_for_a_reset_stops_it(app, user_id, start):
    start.other.failing["reset.close"] = "it could not stop its runs"
    client = app.test_client()
    reset = client.post("/api/testing/reset-db", data="{}", content_type="application/json")
    late = client.get("/api/projects", headers=AUTH)

    assert reset.status_code == 502, reset.get_data(as_text=True)
    error = reset.get_json()["error"]
    assert "backend process 1" in error and "it could not stop its runs" in error, error
    assert _users() == 1, "a reset deleted rows while another process still served"
    assert start.other.steps() == [("reset.close", {}), ("reset.open", {"restore": False})]
    assert late.status_code == 200, f"this process's door stayed closed: {late.status_code}"


def test_a_reset_leaves_no_map_tile_and_nothing_known_of_any(app, start, tile_service, monkeypatch):
    """The next test asks a photo's service as if nobody ever had: no tile is
    on the disk, and no run, no person's day, no pause and no 404 is
    remembered. Another process's call that waits for a tile is answered, so
    the reset does not wait it out."""
    from concurrent.futures import ThreadPoolExecutor

    from utk_curio.backend.app.common.asker import Asker
    from utk_curio.backend.app.discovery.application import source_tiles, tile_home
    from utk_curio.backend.app.discovery.application.tile_rules import ASKED, NONE, REFUSED, Answer
    from utk_curio.backend.app.discovery.infrastructure import tile_store
    from utk_curio.backend.tests._support.tile_service import load
    from utk_curio.common.tile_grid import Tile

    monkeypatch.setattr(tile_home, "ASK_S", 60)
    home, asker = source_tiles._home, Asker("account:1", False)
    photo, busy = _photo("a.example.org"), _photo("b.example.org")
    kept, gone, one, two = (Tile(18, x, 0) for x in range(4))
    tile_service.answers = {gone: Answer(NONE), one: Answer(REFUSED, status=429, words="Slow down", wait_s=600)}
    before = load(home, home.begin(photo, asker, [kept, gone])), load(home, home.begin(busy, asker, [one]))
    known = home.begin(photo, asker, [gone, one]), home.begin(busy, asker, [two])
    tile_service.answers = {}
    tile_service.may_answer.clear()
    run = home.begin(photo, Asker("account:2", False), [one, two]).run
    with ThreadPoolExecutor() as callers:
        waits = callers.submit(
            lambda: app.test_client().post("/internal/source-tiles/ask", headers={TOKEN_HEADER: SECRET},
                                           json={"run": run, "tiles": [one.tile_id, two.tile_id]}))
        deadline = time.monotonic() + 30
        while len(tile_service.asked) < 5:
            assert time.monotonic() < deadline, f"the run's tiles were not sent for: {tile_service.asked}"
            time.sleep(0.002)
        reset = app.test_client().post("/api/testing/reset-db", data="{}", content_type="application/json")
        answered = waits.result(30)
    left = [path for path in tile_store.root().rglob("*") if path.is_file()]
    tile_service.may_answer.set()
    again = home.begin(photo, asker, [kept, gone])
    not_paused = home.begin(busy, asker, [two])

    assert list(before[0].here) == [kept] and before[0].none == (gone,) and before[1].over.code == ASKED, before
    assert known[0].none == (gone,) and known[0].refused.code == "day" and known[1].refused.code == ASKED, known
    assert reset.status_code == 200, reset.get_data(as_text=True)
    assert "POST /internal/source-tiles/ask" in reset.get_json()["waited_for"], reset.get_json()
    assert reset.get_json()["still_running"] == [], reset.get_json()
    assert answered.get_json()["result"]["over"] == {"code": "ended"}, answered.get_data(as_text=True)
    assert "source-tiles" in reset.get_json()["stores_cleared"] and left == [], left
    assert again.new == (kept, gone) and again.refused is None, f"a tile, a 404 or a day was remembered: {again}"
    assert not_paused.refused is None, f"the pause was remembered: {not_paused}"


# ---------------------------------------------------------------------------
# A change another process sends is made here
# ---------------------------------------------------------------------------

def test_a_reset_another_process_sends_forgets_what_is_known_of_map_tiles_here(app, as_the_other, tile_service):
    from utk_curio.backend.app.common.asker import Asker
    from utk_curio.backend.app.discovery.application import source_tiles
    from utk_curio.backend.app.discovery.application.tile_rules import NONE, Answer
    from utk_curio.backend.tests._support.tile_service import load
    from utk_curio.common.tile_grid import Tile

    client, home, tile = app.test_client(), source_tiles._home, Tile(18, 0, 0)
    asked = _photo("a.example.org"), Asker("account:1", False), [tile]
    tile_service.answers = {tile: Answer(NONE)}
    came, known = load(home, home.begin(*asked)), home.begin(*asked)
    closed, opened = _sent_here(client, "reset.close", {}), _sent_here(client, "reset.open", {"restore": True})
    again = home.begin(*asked)

    assert (closed.status_code, opened.status_code) == (200, 200), closed.get_data(as_text=True)
    assert came.none == known.none == (tile,) and known.new == (), (came, known)
    assert again.new == (tile,), f"the 404 was remembered: {again}"


def test_a_change_another_process_sends_is_made_here_and_sent_nowhere(app, as_the_other):
    from utk_curio.backend import config as settings
    from utk_curio.backend.app.common import record_clock
    from utk_curio.backend.app.packages.infrastructure import pip_runner
    from utk_curio.backend.app.runs import jobs as run_jobs

    client = app.test_client()
    launch = tuple(settings.DEFAULT_LLM_ENDPOINTS)
    real_install = pip_runner.install_python_deps
    five_days = -5 * 24 * 3600 * 1_000_000
    try:
        clock = _sent_here(client, "clock", {"offsetMicroseconds": five_days})
        clock_here = record_clock.utc_now()
        scripted = _sent_here(client, "llm-deployment", {"scripted": True})
        offered = [endpoint.name for endpoint in settings.DEFAULT_LLM_ENDPOINTS]
        put_back = _sent_here(client, "llm-deployment", {"restore": True})
        back = tuple(settings.DEFAULT_LLM_ENDPOINTS)
        held = _sent_here(client, "run-hold", {"hold": True})
        held_here = run_jobs.hold_state()["held"]
        read = _sent_here(client, "run-hold", {})
        failing = _sent_here(client, "pip-behaviour", {"mode": "install-error"})
        fails_here = pip_runner.install_python_deps is not real_install
        normal = _sent_here(client, "pip-behaviour", {"mode": "normal"})
    finally:
        record_clock.set_now(None)
        settings.DEFAULT_LLM_ENDPOINTS = launch
        run_jobs.set_hold(False)
        pip_runner.install_python_deps = real_install

    answers = (clock, scripted, put_back, held, read, failing, normal)
    assert [answer.status_code for answer in answers] == [200] * len(answers), [
        answer.get_data(as_text=True) for answer in answers]
    assert all(answer.get_json()["ok"] is True for answer in answers), [answer.get_json() for answer in answers]
    expected = datetime.now(timezone.utc) - timedelta(days=5)
    assert abs((clock_here - expected).total_seconds()) < 60, f"this process's record clock read {clock_here}"
    assert offered == ["Scripted"] and back == launch, (offered, back)
    assert held_here is True and read.get_json()["result"]["held"] is True
    assert fails_here, "pip-behaviour was not staged here"
    assert as_the_other.calls == [], "a change another process sent was sent on again"


def test_a_stopped_clock_another_process_sends_stands_here_until_it_runs_again(app, as_the_other):
    from utk_curio.backend.app.common import record_clock

    client = app.test_client()
    moment = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)
    try:
        stopped = _sent_here(client, "clock", {"stoppedAt": "2026-10-24T06:00:00Z"})
        here, here_again = record_clock.utc_now(), record_clock.utc_now()
        running = _sent_here(client, "clock", {"offsetMicroseconds": 0})
        back_here = record_clock.utc_now()
    finally:
        record_clock.set_now(None)

    assert (stopped.status_code, running.status_code) == (200, 200), (
        stopped.get_data(as_text=True), running.get_data(as_text=True))
    assert stopped.get_json()["ok"] is True, stopped.get_json()
    assert stopped.get_json()["result"]["now"] == "2026-10-24T06:00:00Z", stopped.get_json()
    assert here == here_again == moment, f"this process's record clock read {here}, then {here_again}"
    assert abs((back_here - datetime.now(timezone.utc)).total_seconds()) < 60, back_here
    assert as_the_other.calls == [], "a change another process sent was sent on again"


def test_another_process_is_told_what_this_one_asked_the_recorded_corpus_for(app, as_the_other, monkeypatch):
    from utk_curio.backend.app.discovery.infrastructure import transport

    asked = ["https://photos.example.test/one", "https://photos.example.test/two"]
    monkeypatch.setattr(transport, "RECORDED_CALLS", list(asked))
    told = _sent_here(app.test_client(), "discovery-requests", {})
    assert (told.status_code, told.get_json()) == (200, {"ok": True, "result": {"requests": asked}})
    assert as_the_other.calls == [], "the call was sent on again"


def test_the_wheelhouse_and_a_broken_library_another_process_wrote_are_read_here(
    app, as_the_other, tmp_path, monkeypatch, import_path_put_back,
):
    for key in PIP_KEYS:
        monkeypatch.delenv(key, raising=False)
    wheels, libs = tmp_path / "wheels", tmp_path / "broken-libs"
    wheels.mkdir()
    libs.mkdir()
    client = app.test_client()
    pointed = _sent_here(client, "wheelhouse", {"root": str(wheels)})
    settings_here = [os.environ.get(key) for key in PIP_KEYS]
    restored = _sent_here(client, "wheelhouse", {"restore": True})
    settings_after = [key for key in PIP_KEYS if key in os.environ]
    on = _sent_here(client, "broken-library", {"path": str(libs), "onPath": True})
    on_here = (str(libs) in sys.path, str(libs) in os.environ.get("PYTHONPATH", "").split(os.pathsep))
    off = _sent_here(client, "broken-library", {"path": str(libs), "onPath": False})
    off_here = (str(libs) in sys.path, str(libs) in os.environ.get("PYTHONPATH", "").split(os.pathsep))

    answers = (pointed, restored, on, off)
    assert [answer.status_code for answer in answers] == [200] * 4, [answer.get_data(as_text=True) for answer in answers]
    assert settings_here == ["1", str(wheels), "1"] and settings_after == [], (settings_here, settings_after)
    assert on_here == (True, True) and off_here == (False, False), (on_here, off_here)
    assert as_the_other.calls == []


def test_a_reset_another_process_sends_closes_this_processs_door_and_opens_it(app, user_id, as_the_other):
    """The call that opens the door is not refused at the door it opens."""
    from utk_curio.backend.app.testing.in_flight import REFUSAL

    client = app.test_client()
    closed = _sent_here(client, "reset.close", {})
    refused = client.get("/api/projects", headers=AUTH)
    opened = _sent_here(client, "reset.open", {"restore": True})
    served = client.get("/api/projects", headers=AUTH)

    assert closed.status_code == 200 and closed.get_json()["ok"] is True, closed.get_data(as_text=True)
    assert set(CLOSED) <= set(closed.get_json()["result"]), closed.get_json()
    assert refused.status_code == 503 and refused.get_json()["error"] == REFUSAL, refused.get_data(as_text=True)
    assert opened.status_code == 200, f"the call that opens the door answered {opened.status_code}"
    assert served.status_code == 200, served.get_data(as_text=True)
    assert _users() == 1, "a process that only closed for a reset deleted rows"
    assert as_the_other.calls == []


def test_only_the_starts_own_backends_reach_the_internal_route(app, as_the_other, monkeypatch):
    from utk_curio.backend.app.common import record_clock

    client = app.test_client()
    try:
        unsigned = _sent_here(client, "clock", {"offsetMicroseconds": 1}, token=None)
        wrong = _sent_here(client, "clock", {"offsetMicroseconds": 1}, token="another secret")
        unknown = _sent_here(client, "no-such-step", {})
        signed = _sent_here(client, "clock", {"offsetMicroseconds": 0})
        as_the_one_process(monkeypatch)
        alone = _sent_here(client, "clock", {"offsetMicroseconds": 1})
    finally:
        record_clock.set_now(None)

    assert (unsigned.status_code, wrong.status_code) == (403, 403), (unsigned.status_code, wrong.status_code)
    assert unknown.status_code == 404, unknown.get_data(as_text=True)
    assert signed.status_code == 200, signed.get_data(as_text=True)
    assert alone.status_code == 404, "a start of one process took a call from another"


def test_the_internal_route_is_closed_outside_a_test_rig(app, as_the_other, monkeypatch):
    from utk_curio.backend import config

    client = app.test_client()
    signed = _sent_here(client, "run-hold", {})
    monkeypatch.setattr(config, "_is_testing", lambda: False)
    outside = _sent_here(client, "run-hold", {})

    assert signed.status_code == 200, signed.get_data(as_text=True)
    assert outside.status_code == 404, outside.get_data(as_text=True)
