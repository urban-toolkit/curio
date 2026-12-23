"""Shared fixtures for the Discovery Catalog tests.

Mirrors ``test_datasets/conftest.py``: the common app/client/db/user fixtures,
plus a temp ``CURIO_DISCOVERY_ROOT`` so a test can mint sources without touching
the committed catalog, and a ``shipped_root`` for the tests that must read the
real one.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from utk_curio.backend.app import create_app
from utk_curio.backend.extensions import db as _db
from utk_curio.backend.tests._unit_fixtures import (  # noqa: F401
    TestConfig,
    client,
    db,
    user_and_token,
)
from utk_curio.backend.app.discovery.infrastructure import storage

#: The committed catalog, found the way the code finds it rather than by
#: walking up from this file, so a move of either breaks loudly here.
SHIPPED_ROOT = Path(__file__).resolve().parents[4] / "discovery"


@pytest.fixture()
def discovery_dir(tmp_path, monkeypatch):
    """An empty catalog root this test owns."""
    root = tmp_path / "discovery"
    root.mkdir()
    monkeypatch.setenv(storage.ENV_ROOT, str(root))
    return root


@pytest.fixture()
def failing_source(discovery_dir):
    """A direct-URL source whose resource ids are the recorded failure URLs.

    Lets the refusal branches - oversized, archive, unreachable - be exercised
    deterministically. They are the hardest cases to provoke against a live
    portal and the easiest to get wrong.
    """
    write_source(discovery_dir, "source.test.fail@1", a_manifest(
        id="source.test.fail", name="Failure Cases",
        provider={"type": "direct", "baseUrl": ""},
        capabilities={"search": False, "formats": ["csv", "geojson", "json", "geotiff"]}))
    return discovery_dir


@pytest.fixture()
def shipped_root(monkeypatch):
    """The real committed catalog, pinned explicitly.

    Set rather than relied upon: without it these tests would pass or fail
    depending on how far the repo sits from ``storage.py``, which is exactly
    the kind of thing that works locally and not in a wheel.
    """
    monkeypatch.setenv(storage.ENV_ROOT, str(SHIPPED_ROOT))
    return SHIPPED_ROOT


FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture()
def fixture_corpus(monkeypatch):
    """Point the backend at the recorded corpus, as the e2e harness does.

    Double-gated: CURIO_TESTING must also be set, which conftest already
    exports for the whole suite.
    """
    from utk_curio.backend.app.discovery.infrastructure import transport

    monkeypatch.setenv(transport.ENV_FIXTURES, str(FIXTURES))
    monkeypatch.setenv("CURIO_TESTING", "1")
    return FIXTURES


@pytest.fixture(autouse=True)
def _reset_discovery_process_state():
    """The rate limiter, the WFS capabilities cache, the running caches and what
    is known of map tiles are module-level by design (each bounds a PROCESS), so
    they leak between tests unless cleared."""
    from utk_curio.backend.app.discovery.application import cache_collection, source_tiles
    from utk_curio.backend.app.discovery.infrastructure import ratelimit
    from utk_curio.backend.app.discovery.providers import wfs

    ratelimit.limiter.reset()
    ratelimit.download_slots.reset()
    wfs.WfsProvider.clear_cache()
    cache_collection.reset_running()
    source_tiles.forget()
    yield
    ratelimit.limiter.reset()
    ratelimit.download_slots.reset()
    wfs.WfsProvider.clear_cache()
    cache_collection.reset_running()
    source_tiles.forget()


def workers_finish_first(monkeypatch) -> None:
    """From here on, a request that starts a download job goes on only once
    the job's worker has ended.

    A fast worker can end before the request that started it reads the job;
    this makes that order certain, so a test can pin what such a request
    answers. The worker still runs on its own thread, as it does in the app.
    """
    from utk_curio.backend.app.discovery.application import jobs

    def _to_the_end(target):
        worker = threading.Thread(target=target, daemon=True)
        worker.start()
        worker.join(timeout=60)
        assert not worker.is_alive(), "a download job's worker did not end within a minute"
        return worker

    monkeypatch.setattr(jobs, "run_in_background", _to_the_end)


def _end_the_tests_downloads(monkeypatch):
    """Record the download jobs a test creates and the workers it starts.

    Returns what the ``app`` fixture calls before it drops the database: it
    cancels the jobs still running and waits for every worker to end. A
    worker that outlives its test keeps querying the database the teardown
    drops, and the in-memory database hands every thread one connection, so
    a query it has open when ``drop_all`` runs makes SQLite refuse the DROP
    ("database table is locked", #971).
    """
    from utk_curio.backend.app.discovery.application import jobs

    created: list = []
    workers: list[threading.Thread] = []
    create, start = jobs.jobs.create, jobs.run_in_background

    def _create(*args, **kwargs):
        job = create(*args, **kwargs)
        created.append(job)
        return job

    def _start(target):
        worker = start(target)
        workers.append(worker)
        return worker

    monkeypatch.setattr(jobs.jobs, "create", _create)
    monkeypatch.setattr(jobs, "run_in_background", _start)

    def _end_them() -> None:
        for job in created:
            jobs.jobs.cancel(job.user_key, job.job_id)
        for worker in workers:
            worker.join(timeout=60)
        alive = [worker.name for worker in workers if worker.is_alive()]
        assert not alive, f"download job workers still running a minute after their test: {alive}"

    return _end_them


@pytest.fixture()
def app(tmp_path, monkeypatch):
    from utk_curio.sandbox.util.db import release_connection

    release_connection()
    shared_data = tmp_path / ".curio" / "data"
    shared_data.mkdir(parents=True)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(shared_data))
    end_the_downloads = _end_the_tests_downloads(monkeypatch)

    application = create_app(TestConfig)
    with application.app_context():
        _db.create_all()
        yield application
        end_the_downloads()
        _db.session.remove()
        _db.drop_all()

    release_connection()


def write_source(root: Path, dir_name: str, manifest: dict, *, icon: bytes | None = None) -> Path:
    """Mint a source directory. Returns its path."""
    path = root / dir_name
    path.mkdir(parents=True, exist_ok=True)
    (path / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if icon is not None:
        (path / "icon.png").write_bytes(icon)
    return path


def a_manifest(**overrides) -> dict:
    """A minimal valid manifest, overridable field by field."""
    base = {
        "id": "source.example.portal",
        "name": "Example Portal",
        "version": "1.0.0",
        "compatibility": {"major": 1},
        "description": "An example.",
        "publisher": "Example",
        "tags": ["example"],
        "provider": {"type": "ckan", "baseUrl": "https://portal.example", "options": {}},
        "auth": {"mode": "public"},
        "capabilities": {"search": True, "describe": True, "download": True,
                         "formats": ["csv"], "maxDownloadBytes": 1024},
        "limits": {"requestsPerMinute": 10},
    }
    base.update(overrides)
    return base


#: The smallest valid PNG: an 1x1 image. Real magic bytes, so the shipped-icon
#: assertions are testing what they claim to test.
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000a49444154789c6300010000050001"
    "0d0a2db40000000049454e44ae426082"
)


def a_storage_manifest(root, resources, **overrides) -> dict:
    """A minimal valid folder manifest over *root*."""
    base = {
        "id": "source.example.folder",
        "name": "Example Folder",
        "version": "1.0.0",
        "compatibility": {"major": 1},
        "description": "A folder.",
        "publisher": "Example",
        "provider": {"type": "folder", "root": str(root)},
        "auth": {"mode": "public"},
        "resources": resources,
    }
    base.update(overrides)
    return base


def write_files(root: Path, files: dict[str, bytes | str]) -> Path:
    """Write ``{relpath: content}`` under *root*. Returns *root*."""
    for relpath, content in files.items():
        path = root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_bytes(content)
    return root


@pytest.fixture()
def storage_folder(tmp_path):
    """A folder of sensor CSVs by subfolder, plus a stations table and litter."""
    root = tmp_path / "sensing"
    header = "timestamp,pm25\n"
    files = {
        "stations.csv": "sensor,name\nA,Clark\nB,State\n",
        ".DS_Store": b"\x00",
        "notes.txt": "not declared",
    }
    for sensor in ("A", "B"):
        for day in ("2024-01-01", "2024-01-02"):
            files[f"aq/sensor_{sensor}/{day}.csv"] = header + f"{day}T00:00,{len(sensor)}\n"
    return write_files(root, files)


STORAGE_RESOURCES = [
    {"id": "readings", "name": "Readings", "kind": "table", "format": "csv",
     "path": "aq/{sensor}/{day:date}.csv"},
    {"id": "by-sensor", "name": "Readings", "kind": "table", "format": "csv",
     "path": "aq/{sensor}/{day:date}.csv", "datasets": "per:sensor"},
    {"id": "each", "name": "Each file", "kind": "table", "format": "csv",
     "path": "aq/{sensor}/{day:date}.csv", "datasets": "per-file"},
    {"id": "stations", "name": "Stations", "kind": "table", "format": "csv",
     "path": "stations.csv"},
]


@pytest.fixture()
def storage_source(discovery_dir, storage_folder):
    """``source.example.folder@1`` over :func:`storage_folder`."""
    from utk_curio.backend.app.discovery.application import scan

    scan.listings.reset()
    write_source(discovery_dir, "source.example.folder@1",
                 a_storage_manifest(storage_folder, STORAGE_RESOURCES))
    yield "source.example.folder@1"
    scan.listings.reset()
