"""A run's place in the sandbox, the reply that keeps its connection busy until
the run has one (#889), and the stop that ends a run.

The sandbox runs only so many nodes at once: one Python node without isolation
(``app/worker.py`` ``_exec_lock``), ``CURIO_EXEC_PARALLELISM`` isolated
children (``isolation/runner.py`` ``IsolationConfig.slot()``) and
``CURIO_JS_PARALLELISM`` Node processes (``worker._js_slot()``). A run that
finds its place taken waits for it in the sandbox. The backend reads a reply
with a read timeout on every gap between its bytes, the wait for the first one
included, so a reply that said nothing until the run ended counted the wait
against the node's timeout (#863, #889).

So ``/exec`` and ``/execJs`` answer at once and run the node on a thread of its
own (:func:`reply_when_run`). While the run waits for its place, the reply
sends a space every :data:`KEEPALIVE_SECONDS`. When the run takes its place
(:func:`took_place`, called where each queue lets a run through), it sends one
more, then nothing until the run ends, when the JSON follows. A JSON reader
skips the spaces, and the read timeout counts the run alone.

A run whose request names a key can be stopped by it (:func:`stop`, which
``/stop`` calls), whichever stage it is at:

- before its place, its reply ends at once, and its thread leaves when its
  turn comes, its code never run;
- while an isolated child runs for it, the zygote is told that its caller has
  hung up, and kills the child with every process it started
  (:func:`attached`);
- while Node runs for it, the thread that waits for Node sees the stop
  (:func:`raise_if_stopped`) and kills it with every process it started.

Its thread then raises :class:`RunStopped`, and the reply says ``stopped``. A
Python node that already runs in the sandbox's own process, with isolation
off, has no process to end: it runs to its end and answers as it would.

Only the standard library at import: the isolation runner imports this, and
must not build the sandbox's Flask app.
"""

import collections
import contextlib
import socket
import sys
import threading
import time
import traceback

#: How often a waiting run's reply sends a space. Well within the shortest read
#: timeout the backend gives a run (300 s, Solve's validation runs).
KEEPALIVE_SECONDS = 5

#: The key that marks the reply to a run the sandbox refused before any of the
#: node's code ran, its value why (``runner-unavailable``: the isolated runner
#: could not start, or the platform cannot isolate). Such a run is no outcome
#: of the node's, and the backend reads it as the sandbox's, never the node's.
REFUSED = "refused"

#: The key that marks the reply to a run that was stopped (:func:`stop`), its
#: value true. Such a run is no outcome of the node's either.
STOPPED = "stopped"

#: How long a stopped key is remembered, in seconds, and how many of them at
#: most, the oldest dropped first. A stop comes on a connection of its own, so
#: it can overtake the request of the run it names: a run that comes under a
#: remembered key is stopped as it comes.
STOPPED_KEY_SECONDS = 600
STOPPED_KEYS_KEPT = 4096

_this_run = threading.local()

#: Held for each change of a run (:class:`_Run`) and of the two tables below,
#: and while nothing slow runs.
_lock = threading.Lock()

#: The runs going on now whose requests named a key, by that key: the steps of
#: one level of a dataflow run at once, under one key.
_runs = {}

#: When each stopped key was last stopped (``time.monotonic``), the oldest
#: first.
_stopped_keys = collections.OrderedDict()


class RunStopped(BaseException):
    """The run on this thread was stopped (:func:`stop`).

    No ``Exception``, so it passes through every handler that makes a node's
    failure of one, while each ``finally`` on its way runs: the run gives its
    place back, clears its scratch folder and keeps nothing.
    :func:`reply_when_run` alone catches it, and answers that the run was
    stopped."""


class _Run:
    """One run of :func:`reply_when_run`, from its request to its end. Every
    field changes under :data:`_lock` alone."""

    def __init__(self, key, stopped_body):
        self.key = key
        #: The reply of a stopped run, made ahead: a stop makes nothing.
        self.stopped_body = stopped_body
        #: The run has its place, or needs none any more.
        self.placed = threading.Event()
        self.placed_at = None
        #: The reply's body is there.
        self.ended = threading.Event()
        self.body = None
        self.stopped = threading.Event()
        #: The connection to the zygote of the child that runs for it now.
        self.connection = None

    def stop(self):
        """Stop the run, under :data:`_lock`: whether this call did."""
        if self.stopped.is_set():
            return False
        self.stopped.set()
        if not self.placed.is_set():
            # It waits for its place: its reply ends now, and its thread when
            # its turn comes. ``ended`` first, so the reply sends no space for
            # a place the run never takes.
            self.body = self.stopped_body
            self.ended.set()
            self.placed.set()
        if self.connection is not None:
            _hang_up(self.connection)
        return True


def _hang_up(connection):
    """Say on *connection* that its caller waits no more, under :data:`_lock`.

    ``shutdown``, not ``close``: it acts on the socket itself, whatever else
    holds a descriptor of it, and leaves the side that reads the zygote's
    last report open."""
    with contextlib.suppress(OSError):
        connection.shutdown(socket.SHUT_WR)


def _the_run():
    return getattr(_this_run, "run", None)


def took_place():
    """Say that the run on this thread has its place in the sandbox.

    Called where each queue lets a run through. Only a run's first call
    counts: a run that queues again later (the retry after a Node crash) is
    already running. Any call raises :class:`RunStopped` for a run that was
    stopped, so one stopped while it waited never runs its code. Outside a
    reply, as in a direct call to the executors, it does nothing.
    """
    run = _the_run()
    if run is None:
        return
    with _lock:
        if run.stopped.is_set():
            raise RunStopped
        if not run.placed.is_set():
            run.placed_at = time.perf_counter()
            run.placed.set()


def raise_if_stopped():
    """Raise :class:`RunStopped` when the run on this thread was stopped.
    Outside a reply, as in a read the backend asks for, it does nothing."""
    run = _the_run()
    if run is not None and run.stopped.is_set():
        raise RunStopped


@contextlib.contextmanager
def attached(connection):
    """While the block runs, *connection* is the one to the zygote that the
    run on this thread waits on: a stop of the run hangs it up, and so does
    the start of the block when the run was stopped already.

    However the block ends, once the run was stopped it ends in
    :class:`RunStopped`. The run lets go of *connection* first, so the caller
    can close it: no stop reaches a descriptor that is another's by then.
    Outside a reply, it does nothing."""
    run = _the_run()
    if run is None:
        yield
        return
    with _lock:
        run.connection = connection
        if run.stopped.is_set():
            _hang_up(connection)
    try:
        yield
    finally:
        with _lock:
            run.connection = None
            raise_if_stopped()


def stop(key):
    """Stop every run whose request named *key*, and return how many this
    call stopped: none for a run stopped already, nor for one that has ended.

    The key is remembered (:data:`STOPPED_KEY_SECONDS`), for a stop that
    comes ahead of its run's request."""
    with _lock:
        _remember(key)
        return sum([run.stop() for run in list(_runs.get(key, ()))])


def _remember(key):
    """Remember that *key* was stopped now, and forget the keys stopped too
    long ago or past the most kept, under :data:`_lock`."""
    now = time.monotonic()
    _stopped_keys.pop(key, None)
    _stopped_keys[key] = now
    while (len(_stopped_keys) > STOPPED_KEYS_KEPT
           or now - next(iter(_stopped_keys.values())) > STOPPED_KEY_SECONDS):
        _stopped_keys.popitem(last=False)


def _take_on(run):
    """Put *run* among those of its key, stopped at once when that key is
    remembered as stopped."""
    with _lock:
        _runs.setdefault(run.key, set()).add(run)
        stopped_at = _stopped_keys.get(run.key)
        if stopped_at is not None and time.monotonic() - stopped_at <= STOPPED_KEY_SECONDS:
            run.stop()


def _take_off(run):
    """Take *run* off those of its key, under :data:`_lock`."""
    runs = _runs.get(run.key)
    if runs is not None:
        runs.discard(run)
        if not runs:
            del _runs[run.key]


def reply_when_run(run, serialize, *, route, node_type, key=None):
    """Start *run* on a thread of its own and return its reply, as bytes.

    *run* returns the route's result; *serialize* turns a result into the JSON
    bytes the route has always sent. The reply is a space at once, a space
    every :data:`KEEPALIVE_SECONDS` while the run waits for its place, one more
    when it takes it, then the JSON when the run ends.

    The run holds the shared DuckDB connection until it ends, as
    ``holds_duckdb`` does for a view (``util/db.connection_in_use``): the route
    returns before the run ends. An error the run raises comes back in the
    body, since the status went out with the first space. A reply nobody reads
    any more (the backend gave up on it) does not stop the run: only
    :func:`stop` does, for a run whose request named a key, *key*.
    """
    this = _Run(key, None if key is None else serialize(stopped_reply()))
    started = time.perf_counter()

    def work():
        from utk_curio.sandbox.util.db import connection_in_use

        _this_run.run = this
        body = None
        try:
            how = "finished"
            try:
                raise_if_stopped()
                with connection_in_use():
                    body = serialize(run())
            except RunStopped:
                how = "stopped"
                body = this.stopped_body
            except BaseException as exc:  # noqa: BLE001 - the status has gone out
                print(f"[sandbox {route}] failed  node={node_type}\n{traceback.format_exc()}",
                      file=sys.__stderr__, flush=True)
                body = serialize(_failed(exc))
            finished = time.perf_counter()
            if this.body is not None:
                # Stopped before it had its place, and answered so then.
                how = "stopped"
            waited = (this.placed_at or finished) - started
            print(f"[sandbox {route}] {how}  total={finished - started:.3f}s"
                  f"  waited={waited:.3f}s  node={node_type}", file=sys.__stderr__, flush=True)
        finally:
            with _lock:
                if this.body is None:
                    this.body = body
                this.placed.set()
                this.ended.set()
                _take_off(this)

    if key is not None:
        _take_on(this)
    try:
        threading.Thread(target=work, name=f"run {route}", daemon=True).start()
    except BaseException:
        with _lock:
            _take_off(this)
        raise
    return _reply(this)


def _reply(run):
    yield b" "  # at once: the status and headers go out with it
    while not run.placed.wait(KEEPALIVE_SECONDS):
        yield b" "
    if not run.ended.is_set():
        yield b" "  # the run starts now: the read timeout counts from here
    run.ended.wait()
    if run.body:
        yield run.body


def _failed(exc):
    """The reply to a run the sandbox itself failed. ``error`` names the
    failure for the backend; the node's usual fields say the same to any
    other reader."""
    name = type(exc).__name__
    return {
        "error": name,
        "message": str(exc),
        "stdout": [],
        "stderr": f"Sandbox error: {name}: {exc}",
        "output": {"path": "", "dataType": "str"},
    }


def stopped_reply():
    """The reply to a run that was stopped: no output of the node's. The
    backend answers a step it never sent, or whose reply came after its Stop,
    with the same (``execution/node_exec.py``)."""
    return {
        STOPPED: True,
        "stdout": [],
        "stderr": "This run was stopped.",
        "output": {"path": "", "dataType": "str"},
    }
