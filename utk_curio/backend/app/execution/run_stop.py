"""The stop of a run whose steps the sandbox ends too.

A run on the server is a chain of steps, each one node's code sent to the
sandbox (``node_exec``). The flag that cancels it is read between its steps:
none starts once it is set, and one the sandbox runs goes on to its own end.
:class:`RunStop` is such a flag with a key. Every step of its run names the key
to the sandbox (``stop_key``), and setting the flag while a step is there has
the sandbox end every run under that key (``/stop``,
``sandbox/run_place.py``), with every process its code started.

An agent's try is stopped so (``agents/application/dataflow_tries.py``, which
the builders' check runs through too, and ``runs/viewer.py``'s ``Try``). A run
with no such stop (``NodeRun.stop``) is sent as it always was.
"""

from __future__ import annotations

import contextlib
import logging
import secrets
import threading
import time
from typing import Iterator

from utk_curio.backend.app.execution import sandbox_client

log = logging.getLogger(__name__)

#: How long the sandbox may take to answer a ``/stop``, in seconds: it answers
#: at once, and waits for no run to end.
STOP_TIMEOUT_S = 10
#: How many times a ``/stop`` is sent in all while it fails, and how long
#: after a failure the next one goes, in seconds.
STOP_ATTEMPTS = 3
STOP_PAUSE_S = 1


class RunStop(threading.Event):
    """The flag that stops one run, and ends the steps of it the sandbox has.

    Whatever reads the flag of a run reads it as the ``threading.Event`` it
    is. Once set, it stays set."""

    def __init__(self) -> None:
        super().__init__()
        #: What the run's steps name to the sandbox, which ends them by it.
        self.key = secrets.token_hex(16)
        self._steps_lock = threading.Lock()
        #: How many of the run's steps the sandbox has, from before their
        #: request goes until it is over.
        self._steps = 0

    @contextlib.contextmanager
    def in_the_sandbox(self) -> Iterator[bool]:
        """The block that sends one step of the run and reads its reply:
        whether the step may go, which it may not once the flag is set.

        The step is counted under the lock :meth:`set` takes, so when both
        come at once, either the step is counted and the sandbox is told of
        the stop, or the flag is set and the step never goes."""
        with self._steps_lock:
            goes = not self.is_set()
            if goes:
                self._steps += 1
        try:
            yield goes
        finally:
            if goes:
                with self._steps_lock:
                    self._steps -= 1

    def set(self) -> None:
        """Set the flag, and tell the sandbox to end the run's steps when it
        has any. Only the first call does anything.

        It comes back at once and never raises: the sandbox is told on a
        thread of its own, which nothing waits for."""
        with self._steps_lock:
            if self.is_set():
                return
            super().set()
            steps = self._steps
        if not steps:
            return
        try:
            threading.Thread(target=self._tell_the_sandbox, name="run-stop", daemon=True).start()
        except Exception as exc:  # noqa: BLE001 - a stop never fails
            _not_told(exc)

    def _tell_the_sandbox(self) -> None:
        """Have the sandbox end every run under the key, asked again after a
        call that failed, :data:`STOP_ATTEMPTS` times in all: to end them
        twice is to end them once."""
        failure: object = None
        for attempt in range(STOP_ATTEMPTS):
            if attempt:
                time.sleep(STOP_PAUSE_S)
            try:
                answer = sandbox_client.sandbox_request(
                    "post", "/stop", label="/stop", timeout=STOP_TIMEOUT_S, json={"key": self.key},
                )
            except Exception as exc:  # noqa: BLE001 - asked again, then logged
                failure = exc
                continue
            if answer.status_code < 400:
                return
            failure = f"status {answer.status_code}"
        _not_told(failure)


def _not_told(failure: object) -> None:
    """Log that the sandbox was not told of a stop, and why: the steps it has
    of that run go on to their end. The run's key is in no line."""
    why = type(failure).__name__ if isinstance(failure, BaseException) else failure
    log.warning("the sandbox could not be told to stop a run (%s): its code runs to its end", why)
