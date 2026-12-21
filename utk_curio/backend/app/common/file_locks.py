"""Locks for the on-disk stores: one implementation, two layers.

Neither layer alone is sufficient in this app:

* An in-process :class:`threading.Lock`, keyed per resource. Flask serves
  requests on threads and ``flock`` is held per *file descriptor*, so two
  threads in one process can each open the lock file and each "hold" the
  same advisory lock.
* A cross-process file lock — POSIX ``fcntl.flock``, Windows
  ``msvcrt.locking``. Werkzeug's reloader runs two processes, and
  ``curio start`` may run more.

A resource is held by one writer (:func:`exclusive_lock`) or by any number of
readers at once (:func:`shared_lock`), never both, and a writer that waits
keeps out the readers that come after it: those of its own process always,
and on POSIX those of every process, where the writer passes *readers* and
the resource's turnstile can be opened. There a stream of reads never keeps
a writer out. In one process, a reader passes through the
resource's thread lock to count itself in, so it waits out a writer that
holds it; a writer takes the thread lock, which keeps new readers out, then
waits for the readers already in to leave. Across processes, readers take
the file lock shared and writers exclusive. ``flock`` grants a shared lock
to a reader that asks while other readers hold the file, even with a writer
waiting (issue #1646), so readers and the writers of a resource readers take
(:func:`exclusive_lock`'s *readers*) take the file lock through a turnstile,
a second lock file beside it: a reader holds it only while it takes the file
lock, and a writer while it waits for the file lock. ``msvcrt`` has no shared
lock, so there a reader takes the file lock whole, readers in different
processes or threads take turns, and there is no turnstile; nor is there a
queue, so there readers that keep taking the lock can keep a writer waiting.

Extracted from :mod:`utk_curio.backend.app.projects.storage`, whose spec
lock was the first consumer, when the package seeder (memo dev/93) needed
the same guarantee for its atomic swap. Keeping one implementation means a
platform quirk gets fixed once rather than per store.
"""
from __future__ import annotations

import threading
import weakref
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path

try:  # POSIX advisory file locking; unavailable on Windows.
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None

try:  # Windows mandatory file locking; unavailable on POSIX.
    import msvcrt
except ImportError:  # pragma: no cover - non-Windows fallback
    msvcrt = None


#: Each resource's thread lock while anything references it. A lock nothing
#: references is held and waited on by no one (a holder keeps it to release
#: it, a waiter to acquire it), so it goes with its last reference. Kept for
#: good, as they were, a backend held a lock for every dataflow it ever
#: touched and one more for its history: 191,370 locks after the stress
#: job's 1,395 signups, which seed 61 dataflows each.
_thread_locks: weakref.WeakValueDictionary[tuple[str, str], threading.Lock] = weakref.WeakValueDictionary()
_thread_locks_guard = threading.Lock()


def keyed_thread_lock(namespace: str, key: str) -> threading.Lock:
    """The process-wide lock for one ``(namespace, key)`` resource: the same
    lock for every caller while any of them holds a reference to it, a new
    one once none does.

    ``namespace`` separates unrelated consumers (``"spec"``,
    ``"package-seed"``, …) so two stores cannot collide on a shared key.
    Keep the lock while you hold it or wait for it, as ``with`` does.
    """
    with _thread_locks_guard:
        return _thread_locks.setdefault((namespace, key), threading.Lock())


class _Readers:
    """The readers holding one resource in this process: how many, and the
    condition a writer waits on for them to leave."""

    def __init__(self) -> None:
        self.count = 0
        self.left = threading.Condition(threading.Lock())


#: The readers of each ``(namespace, key)`` resource while a reader or a
#: writer waiting for them references them: every reader keeps its resource's
#: until it has left, so one that goes has no reader left in it.
_readers: weakref.WeakValueDictionary[tuple[str, str], _Readers] = weakref.WeakValueDictionary()


def _readers_of(namespace: str, key: str) -> _Readers:
    with _thread_locks_guard:
        return _readers.setdefault((namespace, key), _Readers())


@contextmanager
def interprocess_lock(lock_path: Path, *, shared: bool = False):
    """Best-effort cross-process lock on *lock_path*: exclusive, or shared
    with other shared holders when *shared*.

    POSIX uses ``fcntl.flock``; Windows uses ``msvcrt.locking``, which has no
    shared lock, so there *shared* takes it whole. On the rare platform with
    neither, this is a no-op and the caller's in-process lock is the only
    guard.
    """
    if fcntl is not None:
        with open(lock_path, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
    elif msvcrt is not None:  # pragma: no cover - exercised only on Windows
        # Lock a 1-byte region at offset 0 to get a cross-process mutex like
        # flock(LOCK_EX). Unlike flock, ``LK_LOCK`` only retries internally for
        # ~10s and then raises OSError; under sustained contention (e.g. a
        # Play-All install racing a save) that uncaught OSError would propagate
        # out to an HTTP 500. Re-issue the blocking lock until it is acquired so
        # the waiter blocks indefinitely like the POSIX path instead of failing
        # the save (#144).
        with open(lock_path, "a+") as handle:
            while True:
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    # The ~10s window elapsed without the region freeing; the
                    # call already blocked, so loop straight back into another
                    # blocking attempt (no busy-spin).
                    continue
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:  # pragma: no cover - neither POSIX nor Windows locking available
        yield


def is_held(lock_path: Path) -> bool:
    """Whether a hold has *lock_path*'s cross-process lock now: one in another
    process, or one in this process through another open of the file. Asks
    without waiting, and creates nothing: a lock file that is not there is held
    by no one.

    A process's file locks go when it ends, so what a process that died held
    reads as free. Where this platform has no file locks no holder can be
    seen, and every lock reads as held.
    """
    if fcntl is not None:
        try:
            handle = open(lock_path, "rb")
        except FileNotFoundError:
            return False
        with handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(handle, fcntl.LOCK_UN)
        return False
    if msvcrt is not None:  # pragma: no cover - exercised only on Windows
        try:
            handle = open(lock_path, "r+b")
        except FileNotFoundError:
            return False
        with handle:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    return True  # pragma: no cover - neither POSIX nor Windows locking available


def _turnstile_of(lock_path: Path) -> Path:
    """The turnstile of the resource *lock_path* locks, a second lock file
    beside it: ``.seed.turnstile.lock`` for ``.seed.lock``."""
    return lock_path.with_name(f"{lock_path.stem}.turnstile.lock")


@contextmanager
def _turnstile(lock_path: Path):
    """Hold the turnstile of *lock_path*'s resource, made where it is
    missing, while the caller takes the file lock. A writer that waits for
    the file lock waits holding it, so a reader of any process that asks
    after it waits behind it, where ``flock`` alone would let the reader in
    beside the readers already there.

    Where the turnstile cannot be opened (no room to make it, or no right to
    make it in the lock's folder), the file lock alone still keeps readers
    and writers apart, as it did before there was a turnstile; a waiting
    writer only loses its place ahead of readers of other processes. Where
    there is no ``fcntl`` there is no turnstile: ``msvcrt`` has no shared
    lock, so readers there already take turns with a writer.
    """
    if fcntl is None:
        yield
        return
    try:
        handle = open(_turnstile_of(lock_path), "ab")
    except OSError:
        handle = None  # no turnstile, as the docstring says
    if handle is None:
        yield
        return
    with handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


@contextmanager
def exclusive_lock(lock_path: Path, *, namespace: str, key: str, readers: bool = False):
    """Both layers at once: thread lock, then cross-process lock. A writer's
    hold: once it has the thread lock, it waits for the resource's readers in
    this process (:func:`shared_lock`) to leave, and no new reader of this
    process comes in.

    *readers* says that readers take this resource too. The writer then takes
    the file lock through the resource's turnstile, so that readers of every
    process that ask after it wait behind it. It goes to the turnstile only
    once the readers of its own process have left: a reader of this process
    that counted itself in may be waiting there, and the writer waits for it.

    The lock file's parent directory must already exist.
    """
    thread_lock = keyed_thread_lock(namespace, key)
    thread_lock.acquire()
    try:
        counted = _readers.get((namespace, key))
        if counted is not None:
            with counted.left:
                while counted.count:
                    counted.left.wait()
        with ExitStack() as held:
            with _turnstile(lock_path) if readers else nullcontext():
                held.enter_context(interprocess_lock(lock_path))
            yield
    finally:
        thread_lock.release()


@contextmanager
def exclusive_lock_if_free(lock_path: Path, *, namespace: str, key: str):
    """:func:`exclusive_lock`'s hold, taken only where the resource is free
    now: yields True while it holds both layers, or False, holding nothing,
    where another hold has the thread lock or the cross-process lock, or a
    reader (:func:`shared_lock`) holds the resource. It never waits.

    The lock file's parent directory must already exist.
    """
    thread_lock = keyed_thread_lock(namespace, key)
    if not thread_lock.acquire(blocking=False):
        yield False
        return
    try:
        readers = _readers.get((namespace, key))
        read_now = False
        if readers is not None:
            with readers.left:
                read_now = readers.count > 0
        if read_now:
            yield False
        else:
            with _interprocess_lock_if_free(lock_path) as held:
                yield held
    finally:
        thread_lock.release()


@contextmanager
def _interprocess_lock_if_free(lock_path: Path):
    """:func:`interprocess_lock`'s exclusive hold, taken only where no other
    hold has it now: yields True while it holds it, False where another does.
    It never waits. Where this platform has no file locks it yields True, as
    :func:`interprocess_lock` holds nothing there."""
    if fcntl is not None:
        with open(lock_path, "w") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held = False
            else:
                held = True
            try:
                yield held
            finally:
                if held:
                    fcntl.flock(handle, fcntl.LOCK_UN)
    elif msvcrt is not None:  # pragma: no cover - exercised only on Windows
        with open(lock_path, "a+") as handle:
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                held = False
            else:
                held = True
            try:
                yield held
            finally:
                if held:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:  # pragma: no cover - neither POSIX nor Windows locking available
        yield True


@contextmanager
def shared_lock(lock_path: Path, *, namespace: str, key: str):
    """A reader's hold of one resource: any number of readers hold it at
    once, never with a writer (:func:`exclusive_lock`). The reader passes
    through the resource's thread lock to count itself in, so it waits out a
    writer of its process that holds it, then through the resource's
    turnstile to take the cross-process lock shared, so it waits out a writer
    of any process that waits for it. A writer of a resource readers take
    passes :func:`exclusive_lock` *readers*.

    Not reentrant: a thread that takes it again while a writer of any
    process waits for it to leave deadlocks, as a writer's second hold does,
    and so do two readers that take it and another lock in opposite orders.

    The lock file's parent directory must already exist.
    """
    readers = _readers_of(namespace, key)
    with keyed_thread_lock(namespace, key):
        with readers.left:
            readers.count += 1
    try:
        with ExitStack() as held:
            with _turnstile(lock_path):
                held.enter_context(interprocess_lock(lock_path, shared=True))
            yield
    finally:
        with readers.left:
            readers.count -= 1
            if not readers.count:
                readers.left.notify_all()
