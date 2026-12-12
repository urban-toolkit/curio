"""An unpublish copies the entry into the publisher's folder under the
folder's install lock, the lock each install of the dataset's output takes.

The publisher's folder of a dataset she published is where her plays install
its output, one at a time under the folder's install lock
(``installer.output_install_lock``). An unpublish that finds the folder not
whole copies the entry in its place. Taking no lock, a second unpublish of
the entry, or a play, could find that copy partway and copy over it, and each
removed what the other made: her store kept no copy, or a manifest whose
data file was gone.

- two unpublishes of one entry at once each answer 200, and her folder holds
  the entry's whole copy, with nothing else of it beside it;
- an unpublish that starts while a play installs the dataset's output waits
  for the play, answers 200, and her folder holds the play's output;
- an unpublish that cannot take the lock, its file finding no room, answers
  503 in words that say why, and the entry and her store are as they were.

The interleavings are forced with events, and every wait is bounded, so a
missing wait fails at an assertion and never hangs. The database is a file,
as on a server (``file_db_app``), and the shared catalog is the test's own,
named by ``CURIO_CATALOG_ROOT``, which the install reads at each call.
"""
from __future__ import annotations

import contextlib
import errno
import os
import shutil
import threading
from pathlib import Path

import pytest

from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest
from utk_curio.backend.app.datasets.install import installer
from utk_curio.backend.extensions import db
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

TOKEN = "unpublish-install-lock-token"
# Ample for any step here, and well under what a held thread waits for.
STEP_SECONDS = 10
HOLD_SECONDS = 30
ENTRY_BYTES = b"a,b\n1,2\n"
PLAY_BYTES = b"a,b\n3,4\n"


@pytest.fixture()
def alice(file_db_app):
    """alice, signed in, in the file database."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username="alice", name="Alice", email="alice@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKEN))
    db.session.commit()
    return user


@pytest.fixture()
def catalog(tmp_path, monkeypatch):
    """The shared catalog's folder, the test's own."""
    root = tmp_path / "shared_catalog"
    root.mkdir()
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(root))
    return root


def _published(catalog: Path, dataset_id: str, publisher: str) -> Path:
    """An entry of *dataset_id* in the shared catalog, its data file
    ``data/out.csv``, published by *publisher*."""
    entry = catalog / f"{dataset_id}@1"
    (entry / "data").mkdir(parents=True)
    (entry / "data" / "out.csv").write_bytes(ENTRY_BYTES)
    write_manifest(DatasetManifest(
        id=dataset_id, name="Street counts", version="1.0.0", format="csv", description="",
        publisher=publisher, license="MIT", tags=[], data_file="data/out.csv", major=1,
    ), entry)
    return entry


def _hers(user, dataset_id: str) -> Path:
    """The publisher's own folder of *dataset_id*, in her store."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    return dataset_dir(_user_dir_key(user), f"{dataset_id}@1")


def _left_of(user, dataset_id: str) -> list[str]:
    """What the store of *user* holds of *dataset_id*: each name in it that
    names the dataset's folder, a folder set aside or cut short among them,
    but the file of the folder's install lock, which each install of the
    dataset's output leaves beside the folder."""
    store = _hers(user, dataset_id).parent
    lock = f".{dataset_id}@1.install.lock"
    if not store.is_dir():
        return []
    return sorted(name for name in os.listdir(store) if f"{dataset_id}@1" in name and name != lock)


def _output_in(folder: Path) -> tuple:
    """The data file the manifest of *folder* names, and what that file
    holds: each None where there is none."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest

    try:
        data_file = load_dataset_manifest(folder).data_file
    except (ManifestError, OSError, ValueError):
        return None, None
    data = folder / data_file
    return data_file, data.read_bytes() if data.is_file() else None


def _unpublish(application, dataset_id: str) -> tuple:
    """alice's unpublish of *dataset_id*: its status and the words of its error."""
    resp = application.test_client().delete(f"/api/datasets/publish/{dataset_id}", headers=auth_headers(TOKEN))
    return resp.status_code, str((resp.get_json(silent=True) or {}).get("error", ""))


def _start(threads: list, name: str, work, *, ended: threading.Event | None = None) -> dict:
    """Run *work* on a thread called *name*, added to *threads*, setting
    *ended* as it ends; the dict returned gets its outcome."""
    outcome: dict = {}

    def target():
        try:
            outcome["value"] = work()
        except Exception as exc:
            outcome["error"] = exc
        finally:
            if ended is not None:
                ended.set()

    thread = threading.Thread(target=target, name=name, daemon=True)
    threads.append(thread)
    thread.start()
    return outcome


def _held_at(monkeypatch, module, name: str, thread_name: str, when=None):
    """Hold the thread *thread_name* at its first call of *module*'s *name*
    that *when* accepts, before the call runs. Returns the (reached,
    release) events; a held thread waits for the release HOLD_SECONDS at
    most."""
    reached, release = threading.Event(), threading.Event()
    real = getattr(module, name)

    def held(*args, **kwargs):
        if (threading.current_thread().name == thread_name and not reached.is_set()
                and (when is None or when(*args, **kwargs))):
            reached.set()
            release.wait(timeout=HOLD_SECONDS)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, held)
    return reached, release


class _AskOrEnd:
    """The first ask of the thread *thread_name* for a folder's install
    lock, or its end, which :meth:`run` records, whichever comes first:
    ``came`` is set as it comes there, and ``while_held`` says whether the
    first action had reached its held step, *reached* set, and *release*
    was not set yet then, so whether it still held its locks (None until it
    came)."""

    def __init__(self, monkeypatch, thread_name: str, reached: threading.Event, release: threading.Event):
        self.reached = reached
        self.release = release
        self.came = threading.Event()
        self.while_held: bool | None = None
        real = installer.output_install_lock

        @contextlib.contextmanager
        def observed(dest):
            if threading.current_thread().name == thread_name:
                self._record()
            with real(dest):
                yield

        monkeypatch.setattr(installer, "output_install_lock", observed)

    def _record(self) -> None:
        if not self.came.is_set():
            self.while_held = self.reached.is_set() and not self.release.is_set()
            self.came.set()

    def run(self, work):
        """*work*, with its end recorded."""
        def ran():
            try:
                return work()
            finally:
                self._record()
        return ran


def _release_and_join(threads: list, release: threading.Event) -> None:
    """Release the held thread and wait for *threads*."""
    release.set()
    for thread in threads:
        thread.join(timeout=HOLD_SECONDS)
    hung = [thread.name for thread in threads if thread.is_alive()]
    assert not hung, f"still running {HOLD_SECONDS} s after the release: {hung}"


def test_two_unpublishes_of_one_entry_at_once_leave_her_the_entrys_whole_copy(
    file_db_app, alice, catalog, monkeypatch,
):
    """alice unpublishes a dataset she published, of which her store holds no
    copy, twice at once: the first is held as it copies the entry's data file
    into her folder, and the second starts then. Each answers 200, and her
    folder holds the entry's whole copy, with nothing else of it beside it."""
    dataset_id = "computed.unpublished-twice"
    _published(catalog, dataset_id, str(alice))
    reached, release = _held_at(
        monkeypatch, shutil, "copyfile", "first",
        lambda _source, target, *_args, **_kwargs: Path(target).name == "out.csv",
    )
    second_step = _AskOrEnd(monkeypatch, "second", reached, release)
    threads: list = []
    try:
        first = _start(threads, "first", lambda: _unpublish(file_db_app, dataset_id))
        reached.wait(STEP_SECONDS)
        second = _start(threads, "second", second_step.run(lambda: _unpublish(file_db_app, dataset_id)))
        second_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (second_step.while_held, first.get("value"), second.get("value")) == (
        True, (200, ""), (200, ""),
    ), (first, second)
    assert (_output_in(_hers(alice, dataset_id)), _left_of(alice, dataset_id)) == (
        ("data/out.csv", ENTRY_BYTES), [f"{dataset_id}@1"],
    )


def test_an_unpublish_that_starts_while_a_play_installs_the_output_waits_and_keeps_it(
    file_db_app, alice, catalog, monkeypatch,
):
    """alice's play installs a new output of a dataset she published, into
    her folder, which holds none yet, and is held once it wrote the output's
    data file, before its manifest; her unpublish of the dataset starts then.
    The unpublish waits for the play and answers 200, and her folder holds the
    play's output, with nothing else of it beside it."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    dataset_id = installer.computed_dataset_id("count", "streets")
    _published(catalog, dataset_id, str(alice))
    user_key = _user_dir_key(alice)
    reached, release = _held_at(monkeypatch, installer, "replace_manifest", "play")
    unpublish_step = _AskOrEnd(monkeypatch, "unpublish", reached, release)

    def play():
        with file_db_app.app_context():
            return installer.install_computed_file_for_node(
                user_key, PLAY_BYTES, "play.csv", "csv", node_id="count", dataflow_id="streets",
            ).dest.name

    threads: list = []
    try:
        played = _start(threads, "play", play)
        reached.wait(STEP_SECONDS)
        unpublished = _start(threads, "unpublish", unpublish_step.run(lambda: _unpublish(file_db_app, dataset_id)))
        unpublish_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (unpublish_step.while_held, played.get("value"), unpublished.get("value")) == (
        True, f"{dataset_id}@1", (200, ""),
    ), (played, unpublished)
    assert (_output_in(_hers(alice, dataset_id)), _left_of(alice, dataset_id)) == (
        ("data/play.csv", PLAY_BYTES), [f"{dataset_id}@1"],
    )


def test_an_unpublish_that_cannot_take_the_install_lock_says_why_and_keeps_the_entry(
    file_db_app, alice, catalog, monkeypatch,
):
    """alice unpublishes a dataset she published, of which her store holds no
    copy, where the file of her folder's install lock finds no room. The
    unpublish answers 503 in words that say why, the entry is as it was, and
    her store holds nothing of the dataset."""
    from utk_curio.backend.app.common import file_locks

    dataset_id = "computed.unpublished-with-no-lock"
    entry = _published(catalog, dataset_id, str(alice))
    lock = _hers(alice, dataset_id).parent / f".{dataset_id}@1.install.lock"
    real = file_locks.interprocess_lock

    def no_room_for_the_lock(lock_path, *args, **kwargs):
        if Path(lock_path) == lock:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(lock_path))
        return real(lock_path, *args, **kwargs)

    monkeypatch.setattr(file_locks, "interprocess_lock", no_room_for_the_lock)

    unpublished = _unpublish(file_db_app, dataset_id)

    assert unpublished == (503, f"The files of Street counts could not be copied: {os.strerror(errno.ENOSPC)}.")
    assert (_output_in(entry), _left_of(alice, dataset_id)) == (("data/out.csv", ENTRY_BYTES), [])
