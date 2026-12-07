"""A zygote that exited after it started is started again by the next
isolated run (``api._restart_the_zygote_if_it_died``). Runs that wait while
that restart fails do not each start it once more: a burst of runs after the
zygote exited tries one restart, as a burst before its first start tries one
start. No zygote is spawned here: the spawn is stood in for.
"""

import subprocess
import threading
import time
from types import SimpleNamespace

#: The longest one wait may take before the test fails, rather than hangs.
WAIT = 60


class _CountedLock:
    """``lifecycle._lock``'s stand-in, which says how many threads wait for
    it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._count = threading.Lock()
        self.waiting = 0

    def __enter__(self):
        if not self._lock.acquire(False):
            with self._count:
                self.waiting += 1
            self._lock.acquire()
            with self._count:
                self.waiting -= 1
        return self

    def __exit__(self, *_exc):
        self._lock.release()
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
