"""Readers of an account's package store share its lock; a writer holds it alone.

Every read of a package store took ``package_seed_lock``, a per-account lock
that let one thread in at a time. A dataflow's agents read its owner's store
many times per turn: the templates, the modules, the models, the skills of its
packages. So in a room of ten people, each asking an agent, the ten turns read
the owner's store one at a time. With 100 agent turns at once
(``tests/stress``, run 42528241074 of the stage with agents), turn threads
spent 14.3% of their samples waiting for or holding that lock.

So readers take it shared: any number of them at once, never with a writer.
A writer (the seeder's swap, an install, an uninstall, a metadata edit) still
takes it alone, and once it waits, a reader that comes after it waits behind
it, so a stream of reads cannot keep the seeder out. Across processes,
readers take the lock file shared and writers exclusive, both through the
lock's turnstile, so there too a reader that comes after a waiting writer
waits behind it (issue #1646).

New names are read inside each test, so this module imports on a checkout
without them and each test fails on its own.
"""
from __future__ import annotations

import threading
import time

import pytest

ACCOUNT = "guest"
#: The account of the tests across processes: a store, thread lock and count
#: of readers of their own, so that one which fails leaving a thread stuck in
#: the lock keeps no other test of the run out of the guest's store.
OWN_ACCOUNT = "1646"


def _until(predicate, timeout: float = 10.0) -> bool:
    """Whether *predicate* comes true within *timeout* seconds."""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            return False
        threading.Event().wait(0.01)
    return True


def test_two_readers_of_one_store_read_it_at_once(tmp_curio, monkeypatch):
    """Two reads of the store's index meet inside the lock: each waits there
    for the other, which only a shared lock lets in."""
    from utk_curio.backend.app.packages.application import store_reads

    both_inside = threading.Barrier(2, timeout=10)
    real = store_reads._store_index

    def _meet_the_other_reader(user_key):
        both_inside.wait()
        return real(user_key)

    monkeypatch.setattr(store_reads, "_store_index", _meet_the_other_reader)
    read: list = []
    errors: list = []

    def _read():
        try:
            read.append(store_reads._locked_store_index(ACCOUNT))
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    readers = [threading.Thread(target=_read) for _ in range(2)]
    for reader in readers:
        reader.start()
    for reader in readers:
        reader.join(30)

    assert not errors, f"two readers of one store waited for each other: {errors!r}"
    assert read == [{}, {}]


def test_a_writer_waits_for_the_reader_inside_and_keeps_the_next_reader_out(tmp_curio):
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.packages.infrastructure.locks import SEED_LOCK_NAMESPACE, package_seed_lock

    order: list[str] = []
    reading, release = threading.Event(), threading.Event()

    def _first_reader():
        with package_seed_lock(ACCOUNT, shared=True):
            order.append("first reader in")
            reading.set()
            release.wait(10)
            order.append("first reader out")

    def _writer():
        with package_seed_lock(ACCOUNT):
            order.append("writer")

    def _next_reader():
        with package_seed_lock(ACCOUNT, shared=True):
            order.append("next reader")

    first = threading.Thread(target=_first_reader)
    first.start()
    assert reading.wait(5), "the first reader never got in"
    writer = threading.Thread(target=_writer)
    writer.start()
    # The writer holds the store's thread lock while it waits for the reader.
    assert _until(file_locks.keyed_thread_lock(SEED_LOCK_NAMESPACE, ACCOUNT).locked), "the writer never came"
    following = threading.Thread(target=_next_reader)
    following.start()
    following.join(0.3)
    writer.join(0.3)

    assert order == ["first reader in"], f"the writer or the next reader got in beside the first reader: {order}"
    release.set()
    for thread in (first, writer, following):
        thread.join(10)
    assert order == ["first reader in", "first reader out", "writer", "next reader"], order


def test_readers_share_the_lock_file_and_a_writer_waits_for_them(tmp_path):
    """The cross-process layer: two readers' descriptors hold the file shared
    at once, and a writer's cannot take it until both let go."""
    import fcntl

    from utk_curio.backend.app.common import file_locks

    path = tmp_path / ".seed.lock"
    with file_locks.interprocess_lock(path, shared=True):
        with file_locks.interprocess_lock(path, shared=True):
            with open(path, "a") as writer:
                with pytest.raises(BlockingIOError):
                    fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(path, "a") as writer:
        fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(writer, fcntl.LOCK_UN)


def test_a_reader_waits_while_a_writer_changes_the_store(tmp_curio):
    from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock

    writing, release = threading.Event(), threading.Event()
    read = threading.Event()

    def _write():
        with package_seed_lock(ACCOUNT):
            writing.set()
            release.wait(10)

    def _read():
        with package_seed_lock(ACCOUNT, shared=True):
            read.set()

    writer = threading.Thread(target=_write)
    writer.start()
    assert writing.wait(5)
    reader = threading.Thread(target=_read)
    reader.start()
    reader.join(0.3)
    assert not read.is_set(), "a reader read the store inside a writer's hold"
    release.set()
    writer.join(10)
    reader.join(10)
    assert read.is_set()


def test_a_reader_of_another_process_waits_behind_a_writer_that_waits(tmp_curio, monkeypatch):
    """dhruv's order (issue #1646): a reader of another process holds the
    store, a writer here waits for it, and then a reader of a third process
    asks to read. That reader gets in only after the writer has written:
    flock alone hands a shared lock to every reader that asks while other
    readers hold the file, so readers of other processes, one after another,
    could keep the writer waiting for seconds."""
    from utk_curio.backend.app.packages.infrastructure.locks import SEED_LOCK_FILENAME, package_seed_lock
    from utk_curio.backend.app.packages.repositories.store import user_packages_dir
    from utk_curio.backend.tests._support.two_processes import read_after_a_waiting_write

    store = user_packages_dir(OWN_ACCOUNT)
    store.mkdir(parents=True, exist_ok=True)
    written = tmp_curio / "written by the writer"

    def _write():
        with package_seed_lock(OWN_ACCOUNT):
            written.write_text("the writer's change", encoding="utf-8")

    def _read():
        with package_seed_lock(OWN_ACCOUNT, shared=True):
            assert written.is_file(), "the reader of another process read before the writer that waited wrote"

    error = read_after_a_waiting_write(store / SEED_LOCK_FILENAME, _write, _read, monkeypatch)

    assert error == "", error


def test_a_writer_lets_the_readers_of_its_own_process_out_before_it_queues_for_the_file(tmp_curio, monkeypatch):
    """A writer waits for the readers its own process counted in before it
    takes its place at the store's file lock, where it keeps out readers of
    every process. One that took that place first would keep out a reader of
    its own process that counted itself in before the writer came, and then
    wait for that reader to leave: the two would wait for each other for good.
    The reader here stops after it counts itself in, at its first file lock,
    until the writer either waits for the readers or holds a file lock."""
    import fcntl

    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.packages.infrastructure.locks import SEED_LOCK_NAMESPACE, package_seed_lock
    from utk_curio.backend.tests._support.two_processes import PATIENCE_S

    settled = threading.Event()
    counted = file_locks._readers_of(SEED_LOCK_NAMESPACE, OWN_ACCOUNT)

    class _WriterWaits(threading.Condition):
        def wait(self, timeout=None):
            settled.set()
            return super().wait(timeout)

    counted.left = _WriterWaits(threading.Lock())

    class _Fcntl:
        LOCK_SH, LOCK_EX, LOCK_UN, LOCK_NB = fcntl.LOCK_SH, fcntl.LOCK_EX, fcntl.LOCK_UN, fcntl.LOCK_NB

        @staticmethod
        def flock(handle, operation):
            taking = operation in (fcntl.LOCK_SH, fcntl.LOCK_EX)
            who = threading.current_thread().name
            if taking and who == "store reader":
                settled.wait(PATIENCE_S)
            fcntl.flock(handle, operation)
            if taking and who == "store writer":
                settled.set()

    monkeypatch.setattr(file_locks, "fcntl", _Fcntl)
    order: list[str] = []

    def _read():
        with package_seed_lock(OWN_ACCOUNT, shared=True):
            order.append("reader")

    def _write():
        with package_seed_lock(OWN_ACCOUNT):
            order.append("writer")

    reader = threading.Thread(target=_read, name="store reader", daemon=True)
    reader.start()
    assert _until(lambda: counted.count == 1), "the reader never counted itself in"
    writer = threading.Thread(target=_write, name="store writer", daemon=True)
    writer.start()
    reader.join(PATIENCE_S)
    writer.join(PATIENCE_S)

    assert not reader.is_alive() and not writer.is_alive(), (
        "the writer and a reader of its own process waited for each other")
    assert order == ["reader", "writer"], order
