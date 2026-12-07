"""A zygote that exited after it started is started again by the next
isolated run (``api._restart_the_zygote_if_it_died``). Runs that wait while
that restart fails do not each start it once more: a burst of runs after the
zygote exited tries one restart, as a burst before its first start tries one
start, and a run that waits while a restart fails is refused within seconds,
as one waiting for the first start is. A start while the zygote runs answers
the socket it was started with. No zygote is spawned here: the spawn is stood
in for.
"""

import subprocess
import threading
import time
from types import SimpleNamespace

#: The longest one wait may take before the test fails, rather than hangs.
WAIT = 60


class _CountedLock:
    """``lifecycle._lock``'s stand-in, which says how many threads wait for
    it: a thread counts while an acquire blocks it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._count = threading.Lock()
        self.waiting = 0

    def acquire(self, blocking=True, timeout=-1):
        if self._lock.acquire(False):
            return True
        if not blocking:
            return False
        with self._count:
            self.waiting += 1
        try:
            return self._lock.acquire(True, timeout)
        finally:
            with self._count:
                self.waiting -= 1

    def release(self):
        self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()
        return False


def test_runs_that_wait_while_a_restart_fails_do_not_start_the_zygote_again(tmp_path, monkeypatch):
    """Two runs find that the zygote exited. The first starts it again, and
    that start fails while the second waits for it: the second does not
    start it once more."""
    from utk_curio.sandbox import metrics
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import lifecycle

    config = SimpleNamespace(socket_path=str(tmp_path / "zygote" / "exec.sock"), limits={})
    monkeypatch.setattr(lifecycle, "_process", SimpleNamespace(poll=lambda: 1, returncode=1))
    monkeypatch.setattr(lifecycle, "_started_with", (config, None, False, None))
    lock = _CountedLock()
    monkeypatch.setattr(lifecycle, "_lock", lock)
    spawning, failing = threading.Event(), threading.Event()
    spawns = []

    def spawn(command, **_kwargs):
        """The zygote's spawn, which fails: the first one only once the test
        says, every later one at once."""
        spawns.append(command)
        if len(spawns) == 1:
            spawning.set()
            failing.wait(WAIT)
        raise OSError("the execution zygote could not be spawned")

    monkeypatch.setattr(lifecycle, "subprocess", SimpleNamespace(Popen=spawn, PIPE=subprocess.PIPE))
    metrics.reset()

    runs = [threading.Thread(target=api._restart_the_zygote_if_it_died, daemon=True)]
    runs[0].start()
    try:
        spawned = spawning.wait(WAIT)
        assert spawned, "the first run did not start the zygote again"
        runs.append(threading.Thread(target=api._restart_the_zygote_if_it_died, daemon=True))
        runs[1].start()
        deadline = time.monotonic() + WAIT
        while lock.waiting < 1:
            assert time.monotonic() < deadline, "the second run never waited for the restart"
            time.sleep(0.01)
    finally:
        # Both runs end before the test does, whatever it found.
        failing.set()
        for run in runs:
            run.join(WAIT)
        metrics.reset()

    assert not any(run.is_alive() for run in runs), "a run's restart of the zygote never ended"
    assert len(spawns) == 1, (
        f"a run that waited while the restart failed started the zygote again: {len(spawns)} spawns"
    )


def test_a_run_waiting_for_a_restart_is_refused_as_soon_as_a_restart_fails(tmp_path, monkeypatch):
    """A run finds the zygote exited while another run's restart holds the
    lock, and waits. A restart fails meanwhile: the run raises within
    seconds, while the lock is still held, rather than once it is let go,
    and starts no zygote."""
    from utk_curio.sandbox.isolation import lifecycle

    config = SimpleNamespace(socket_path=str(tmp_path / "zygote" / "exec.sock"), limits={})
    monkeypatch.setattr(lifecycle, "_process", SimpleNamespace(poll=lambda: 1, returncode=1))
    monkeypatch.setattr(lifecycle, "_started_with", (config, None, False, None))
    lock = _CountedLock()
    monkeypatch.setattr(lifecycle, "_lock", lock)
    spawns = []

    def spawn(command, **_kwargs):
        spawns.append(command)
        raise OSError("the execution zygote could not be spawned")

    monkeypatch.setattr(lifecycle, "subprocess", SimpleNamespace(Popen=spawn, PIPE=subprocess.PIPE))
    raised = []

    def restart():
        try:
            lifecycle.restart_if_exited()
        except lifecycle.ZygoteStartupError as exc:
            raised.append(exc)

    # The test holds the lock, as another run's restart does.
    lock.acquire()
    run = threading.Thread(target=restart, daemon=True)
    run.start()
    try:
        deadline = time.monotonic() + WAIT
        while lock.waiting < 1:
            assert time.monotonic() < deadline, "the run never waited for the restart"
            time.sleep(0.01)
        # A restart fails while the run waits.
        monkeypatch.setattr(lifecycle._failed_restarts, "count", lifecycle._failed_restarts.count + 1)
        run.join(5)
        raised_in_time = not run.is_alive()
    finally:
        # The run ends before the test does, whatever it found.
        lock.release()
        run.join(WAIT)

    assert raised_in_time, "a run that waited while a restart failed did not raise within 5 s"
    assert len(raised) == 1, "a run that waited while a restart failed did not raise"
    assert spawns == [], "a run that waited while a restart failed started the zygote"


def test_a_start_while_the_zygote_runs_answers_the_socket_it_was_started_with(tmp_path, monkeypatch):
    """A start asked for while the zygote runs starts none: it answers the
    socket the running zygote was started with, whatever socket the asking
    run's settings name."""
    from utk_curio.sandbox.isolation import lifecycle

    started = SimpleNamespace(socket_path=str(tmp_path / "started" / "exec.sock"), limits={})
    asking = SimpleNamespace(socket_path=str(tmp_path / "asking" / "exec.sock"), limits={})
    monkeypatch.setattr(lifecycle, "_process", None)
    monkeypatch.setattr(lifecycle, "_started_with", None)
    monkeypatch.setattr(lifecycle, "_memory", None)
    spawns = []

    def spawn(command, **_kwargs):
        spawns.append(command)
        # A zygote that runs until the test ends.
        return SimpleNamespace(poll=lambda: None, returncode=None)

    monkeypatch.setattr(lifecycle, "subprocess", SimpleNamespace(Popen=spawn, PIPE=subprocess.PIPE))
    # It is ready at once and says nothing of its nodes' memory.
    monkeypatch.setattr(lifecycle, "_wait_for_ready", lambda process, socket_path: None)

    first = lifecycle.ensure_running(started, require_seccomp=False)
    again = lifecycle.ensure_running(asking, require_seccomp=False)

    assert first == started.socket_path, first
    assert again == started.socket_path, f"a start while the zygote runs answered {again}"
    assert len(spawns) == 1, f"a start while the zygote runs spawned another: {len(spawns)} spawns"
