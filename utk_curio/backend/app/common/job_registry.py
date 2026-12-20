"""Detached, re-attachable background jobs in this process.

A job runs an event generator on a daemon thread. Every event is appended to
the job's bounded log and fanned out to live subscribers; an HTTP handler only
subscribes, replaying what already happened and tailing what follows, so a
client that disconnects only unsubscribes and the job keeps running.

One :class:`JobRegistry` per kind of work: agent jobs key on an attachment
of a dataflow, dataflow runs on a dataflow. Each registry allows one job
holding each key, caps a user's jobs that hold places (a registry may set no
cap, or bounds of its own, each a :class:`Bound` over the jobs of a group),
and keeps finished jobs for a while so a reconnecting client can still
replay them. What follows a job's end
(``on_finish``, such as the next chat turn waiting for its attachment) runs once
the job is no longer live. Jobs do not survive a restart: the registry is the
source of truth for liveness and the event log only, and whatever owns the work
persists its own record. A job can be registered before it runs
(:meth:`JobRegistry.register`, then :meth:`JobRegistry.run`), so a record its
caller writes in between already names a live job.

A key's jobs are its dataflow's, which one backend process owns, so this
process alone keeps one job holding each key. A user's jobs can run in
several, so a registry made *shared* counts its bounds in every backend
process of a start that runs several (``shared_budgets.Places``), each job
holding a place in each bound it counts in there until it lets go
(:meth:`JobRegistry.let_go`) or ends.

A job whose work is over lets go of its key and its places before its thread
ends it, when its caller says so (:meth:`JobRegistry.let_go`): a dataflow's
run does before its record says it ended, so whoever reads that end starts
the next run unrefused.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import traceback
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator

from utk_curio.backend.app.common import shared_budgets, sink_keys

log = logging.getLogger(__name__)

_SENTINEL = None


class JobRefused(ValueError):
    """A job could not start: one already holds its key, or a bound it
    counts in is full, the user's cap among them (*group*, the full bound's,
    :class:`Bound`). Carries the HTTP status routes use."""

    def __init__(self, message: str, status: int = 409, job_id: str | None = None, group: str | None = None):
        super().__init__(message)
        self.status = status
        self.job_id = job_id
        self.group = group


@dataclass(frozen=True)
class Bound:
    """At most *limit* live jobs of the group *group* at once, a start past it
    refused in *message*'s words: a user's cap, or a bound over the jobs of
    several users together."""

    group: str
    limit: int
    message: str


class _HeldPlaces:
    """The places one job holds across processes, one in each bound it counts
    in, given back as one: each of them, even past one that fails, whose
    failure is raised once all were tried."""

    def __init__(self, places: list) -> None:
        self._places = places

    def release(self) -> None:
        failure = None
        for place in self._places:
            try:
                place.release()
            except Exception as exc:  # the others go back all the same, then it is raised
                failure = failure or exc
        if failure is not None:
            raise failure


#: How much of a failure's text a job's ``error`` event keeps, and so does a
#: dataflow run's record (``runs/service.py``).
FAILURE_TEXT_CHARS = 300


def failure_text(text: object, redact_values: dict | None) -> str:
    """*text*, what a failure says, as a job's ``error`` event keeps it: at
    most :data:`FAILURE_TEXT_CHARS` characters, cut by the one rule for a
    kept text, holding none of *redact_values* in a form the redactor
    reads, each taken out before the cut, so no part of one outlives it,
    and none of the saved keys of the scope it is made in, whole, taken out
    before the cut too (``sink_keys``); never empty for a text that says
    something (``redaction.kept_line``). Every text of a failure a job's
    work keeps goes through it: the events of :meth:`JobRegistry.fail` and
    of a generator that raised, and a dataflow run's error
    (``runs/service.py``)."""
    from utk_curio.common.redaction import kept_line

    whole = "" if text is None else str(text)
    return kept_line(sink_keys.keys(also=redact_values)(whole), redact_values, FAILURE_TEXT_CHARS)


def logged_text(text: str, redact_values: dict | None) -> str:
    """*text*, a traceback the registry logs of a job, with each of
    *redact_values* taken out by the one redactor's rule for a kept text
    (``redaction.redact_text``): replaced whole when it still holds one once
    its escapes are read. Every traceback the registry logs goes through
    it: a job that raised, and what follows a job's end."""
    from utk_curio.common.redaction import redact_text

    return redact_text(text, redact_values) or ""


def app_context_at_hand() -> Callable | None:
    """The ``app_context`` of the app the calling thread runs in, for work it
    hands to a thread of its own: Flask keeps the app's context in a context
    variable, which a new thread does not inherit. None outside an app (unit
    tests, tools), where that work runs bare."""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return current_app._get_current_object().app_context
    except Exception:  # noqa: BLE001 - not under Flask
        pass
    return None


def in_app_context(fn: Callable) -> Callable:
    """*fn*, run in a context of the app the calling thread runs in, pushed
    for each call and popped when it returns, for a pool's thread to run: the
    database and the app's config answer there as on the calling thread, and
    the keys no text it sends may hold are the calling thread's
    (``sink_keys.carrying``). Outside an app, in those keys alone."""
    fn = sink_keys.carrying(fn)
    app_context = app_context_at_hand()
    if app_context is None:
        return fn

    def in_context(*args, **kwargs):
        with app_context():
            return fn(*args, **kwargs)

    return in_context


@dataclass
class Job:
    job_id: str
    kind: str
    user_key: str
    project_id: str
    key: str
    max_events: int = 2000
    status: str = "running"  # running | done | error
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    heartbeat_at: float = field(default_factory=time.time)
    events: deque = field(default=None)
    subscribers: list = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    thread: threading.Thread | None = None
    # Secret values taken out of a failure before it is published or logged.
    redact_values: dict = field(default_factory=dict, repr=False)
    #: Its places in the bounds it counts in across processes, until it lets
    #: go or ends (``shared_budgets.Place``), when the registry counts them there.
    place: Any = field(default=None, repr=False, compare=False)
    #: The groups of the bounds it counts in (:class:`Bound`), its user's
    #: among them, read as it started.
    groups: tuple = field(default=(), repr=False, compare=False)
    #: What runs once it ends, by key (:meth:`JobRegistry.after_its_end`).
    waiting: dict = field(default_factory=dict, repr=False, compare=False)
    #: The thread that runs what waited for its end, once it ended with
    #: something waiting (:meth:`JobRegistry._end`).
    after_the_end: threading.Thread | None = field(default=None, repr=False, compare=False)
    #: Its work is over (:meth:`JobRegistry.let_go`): it holds its key and its
    #: places no more, though it is live until its thread ends it.
    over: bool = field(default=False, repr=False, compare=False)

    def __post_init__(self):
        if self.events is None:
            self.events = deque(maxlen=self.max_events)

    @property
    def live(self) -> bool:
        return self.status == "running"

    @property
    def holding(self) -> bool:
        """Whether it holds its key and its places: live, its work not over
        (:meth:`JobRegistry.let_go`)."""
        return self.live and not self.over

    def to_payload(self) -> dict[str, Any]:
        """The liveness projection, without event bodies."""
        return {
            "executionId": self.job_id,
            "kind": self.kind,
            "status": self.status,
            "startedAt": self.started_at,
            "heartbeatAt": self.heartbeat_at,
            "finishedAt": self.finished_at,
            "events": len(self.events),
        }


class JobRegistry:
    """Live jobs of one kind of work, under one lock.

    *busy_message* is the refusal when a job holds the key,
    *cap_message* the one when a user is at *max_active_per_user*, which is
    None for a registry that caps no user. *bounds*, when given, names the
    bounds a job of a user counts in instead (:meth:`bounds_of`). A *shared*
    registry counts them in every backend process of a start that runs
    several. *failure_words* begin what a job whose events raise ends with,
    before what it raised.
    """

    def __init__(
        self,
        *,
        name: str,
        kinds: Iterable[str],
        max_active_per_user: int | None,
        finished_ttl_seconds: float,
        max_events: int,
        busy_message: str,
        cap_message: str,
        shared: bool = False,
        bounds: Callable[[str], Iterable[Bound]] | None = None,
        failure_words: str = "job failed",
    ):
        self.name = name
        self.kinds = tuple(kinds)
        self.max_active_per_user = max_active_per_user
        self.finished_ttl_seconds = finished_ttl_seconds
        self.max_events = max_events
        self.busy_message = busy_message
        self.cap_message = cap_message
        self.failure_words = failure_words
        self._bounds = bounds
        counts = max_active_per_user is not None or bounds is not None
        self._places = shared_budgets.Places(f"{name}-jobs") if shared and counts else None
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._by_key: dict[tuple[str, str], str] = {}

    def reset(self) -> None:
        """Test seam: drop every job (threads already running finish
        unobserved), and give back the places they held."""
        with self._lock:
            dropped = list(self._jobs.values())
            self._jobs.clear()
            self._by_key.clear()
        for job in dropped:
            if job.place is not None:
                job.place.release()

    def _capped_across_processes(self) -> bool:
        """Whether the bounds count every backend process's jobs: a shared
        registry's, in a start of several."""
        return self._places is not None and shared_budgets.across_processes()

    def bounds_of(self, user_key: str) -> tuple[Bound, ...]:
        """The bounds a job of *user_key* counts in, read as it starts: the
        registry's own (*bounds*), else its user's cap, at most
        *max_active_per_user* of their jobs refused in *cap_message*'s words,
        and none for a registry that caps no user."""
        if self._bounds is not None:
            return tuple(self._bounds(user_key))
        if self.max_active_per_user is None:
            return ()
        return (Bound(user_key, self.max_active_per_user, self.cap_message),)

    def is_live(self, job_id: object) -> bool:
        """True iff this process has a running job with that id, one that
        let go of its key included."""
        if not isinstance(job_id, str) or not job_id:
            return False
        with self._lock:
            job = self._jobs.get(job_id)
        return job is not None and job.live

    def live_job(self, user_key: str, key: str) -> Job | None:
        """The key's job that holds it: live, its work not over (:meth:`let_go`)."""
        with self._lock:
            job_id = self._by_key.get((user_key, key))
            job = self._jobs.get(job_id) if job_id else None
        return job if job is not None and job.holding else None

    def latest_job(self, user_key: str, key: str) -> Job | None:
        """The key's latest job: running, or finished within the replay
        window."""
        self.sweep_finished()
        with self._lock:
            job_id = self._by_key.get((user_key, key))
            return self._jobs.get(job_id) if job_id else None

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def live_jobs(self) -> list[Job]:
        """Every job still running, whoever started it."""
        with self._lock:
            return [job for job in self._jobs.values() if job.live]

    def live_jobs_in(self, group: str) -> list[Job]:
        """Every job still running that counts in the bound of *group*
        (:class:`Bound`), whoever started it: one whose work is over
        (:meth:`let_go`) counts no more."""
        with self._lock:
            return [job for job in self._jobs.values() if job.holding and group in job.groups]

    def _active_count(self, group: str) -> int:
        return sum(1 for job in self._jobs.values() if job.holding and group in job.groups)

    def _refusal(self, user_key: str, key: str, *, across: bool, bounds: tuple[Bound, ...]) -> JobRefused | None:
        """Why a job of *key* may not start now, or None: a job holds the key
        (:attr:`Job.holding`), or, when this process counts the bounds (not
        *across* processes), one of *bounds* is full. The caller holds the
        registry's lock."""
        current = self._by_key.get((user_key, key))
        if current and (job := self._jobs.get(current)) is not None and job.holding:
            return JobRefused(self.busy_message, 409, job_id=job.job_id)
        if not across:
            for bound in bounds:
                if self._active_count(bound.group) >= bound.limit:
                    return JobRefused(bound.message, 429, group=bound.group)
        return None

    def check_can_start(self, user_key: str, key: str) -> None:
        """Raise :class:`JobRefused` when a job may not start. Called before the
        caller persists anything, so a refusal leaves nothing behind."""
        self.sweep_finished()
        across = self._capped_across_processes()
        bounds = self.bounds_of(user_key)
        with self._lock:
            refusal = self._refusal(user_key, key, across=across, bounds=bounds)
        if refusal is not None:
            raise refusal
        if across:
            for bound in bounds:
                if self._places.count(bound.group) >= bound.limit:
                    raise JobRefused(bound.message, 429, group=bound.group)

    def _take(self, bounds: tuple[Bound, ...]):
        """A place in each of *bounds*, in every backend process of the start
        (``shared_budgets.Places``), held as one: the check and the hold in
        one step. Refused (:class:`JobRefused`) at the first that is full,
        the places taken before it given back."""
        taken: list = []
        for bound in bounds:
            place = self._places.take(bound.group, bound.limit)
            if place is None:
                _HeldPlaces(taken).release()
                raise JobRefused(bound.message, 429, group=bound.group)
            taken.append(place)
        return taken[0] if len(taken) == 1 else _HeldPlaces(taken)

    def start(
        self,
        *,
        user_key: str,
        project_id: str,
        key: str,
        kind: str,
        job_id: str,
        events: Iterator[tuple[str, Any]],
        app_context: Callable | None = None,
        redact_values: dict | None = None,
        on_finish: Callable[[Job], None] | None = None,
    ) -> Job:
        """Register *job_id* and drive *events* (a ``(kind, payload)`` generator)
        on a daemon thread. An exception in the generator becomes a terminal
        ``error`` event, never a lost job, with *redact_values* taken out of its
        text. *on_finish* is called with the job on its thread once it is no
        longer live and its subscribers have its end, so it may start the next
        job of the same key."""
        job = self.register(
            user_key=user_key, project_id=project_id, key=key, kind=kind,
            job_id=job_id, redact_values=redact_values,
        )
        return self.run(job, events, app_context=app_context, on_finish=on_finish)

    def register(
        self,
        *,
        user_key: str,
        project_id: str,
        key: str,
        kind: str,
        job_id: str,
        redact_values: dict | None = None,
    ) -> Job:
        """Register *job_id* as the key's live job before anything runs it, so
        the record its caller writes next names a job this process holds.
        :meth:`run` then drives its events, and :meth:`fail` ends it when the
        caller fails before that. The key's check and its hold are one step
        under the registry's lock, so of two registers of one key at once one
        is refused (:class:`JobRefused`), whichever holds the key first, and
        the places it took in its bounds are given back."""
        if kind not in self.kinds:
            raise ValueError(f"unknown job kind {kind!r}")
        self.check_can_start(user_key, key)
        across = self._capped_across_processes()
        bounds = self.bounds_of(user_key)
        place = self._take(bounds) if across else None
        job = Job(
            job_id=job_id, kind=kind, user_key=user_key, project_id=project_id,
            key=key, max_events=self.max_events, redact_values=dict(redact_values or {}),
            place=place, groups=tuple(bound.group for bound in bounds),
        )
        with self._lock:
            refusal = self._refusal(user_key, key, across=across, bounds=bounds)
            if refusal is None:
                self._jobs[job_id] = job
                self._by_key[(user_key, key)] = job_id
        if refusal is not None:
            if place is not None:
                place.release()
            raise refusal
        return job

    def fail(self, job: Job, message: str) -> None:
        """End a registered *job* that never ran, its caller having failed
        before :meth:`run`: a terminal ``error`` event, as a failed generator
        ends with, and the key may start a job again."""
        self.publish(job, ("error", failure_text(message, job.redact_values)))
        self._end(job, "error")

    def release(self, job: Job) -> None:
        """Take back a registered *job* nothing ran, its caller having
        refused to run it before :meth:`run`: no reader finds it again, the
        key's latest finished job, when one is still kept, is its latest
        again, and its place in its user's cap is given back."""
        with self._lock:
            self._jobs.pop(job.job_id, None)
            key = (job.user_key, job.key)
            if self._by_key.get(key) == job.job_id:
                earlier = max(
                    (other for other in self._jobs.values() if (other.user_key, other.key) == key),
                    key=lambda other: other.started_at, default=None,
                )
                if earlier is None:
                    self._by_key.pop(key, None)
                else:
                    self._by_key[key] = earlier.job_id
        self._end(job, "error")

    def let_go(self, job_id: object) -> None:
        """Let the live job *job_id* go of its key and its places, its work
        being over though its thread has yet to end it (:meth:`_end`): from
        now on a job of its key may start, and its places count no more,
        while it is still live, its followers hearing its last events and
        then its end. A dataflow's run lets go before its record says it
        ended (``runs/service.py``), so whoever reads that end is not refused
        for it. A job this registry does not hold, or one that let go or
        ended already, is left as it is. A place that cannot be given back is
        logged and the job goes on: its lock goes back all the same
        (``shared_budgets.Place.release``), so it counts no more."""
        with self._lock:
            job = self._jobs.get(job_id) if isinstance(job_id, str) else None
            if job is None or not job.holding:
                return
            job.over = True
        # Under the job's lock, as its end gives its places back (:meth:`_end`).
        with job.lock:
            place, job.place = job.place, None
            if place is None:
                return
            try:
                place.release()
            except Exception:  # its lock went back all the same: it counts no more
                log.error("%s job %s (%s): its places could not be given back:\n%s", self.name,
                          job.job_id, job.kind, logged_text(traceback.format_exc(), job.redact_values))

    def run(
        self,
        job: Job,
        events: Iterator[tuple[str, Any]],
        app_context: Callable | None = None,
        on_finish: Callable[[Job], None] | None = None,
    ) -> Job:
        """Drive a registered *job*'s *events* on a daemon thread, as
        :meth:`start` does."""
        if app_context is None:
            # The generator runs outside the request; give it the app context
            # the request had (config, extensions) when one is available.
            app_context = app_context_at_hand()
        thread = threading.Thread(
            target=self._run, args=(job, events, app_context, on_finish), daemon=True,
            name=f"{self.name}-job-{job.kind}-{job.job_id[:8]}",
        )
        job.thread = thread
        thread.start()
        return job

    def _run(self, job: Job, events: Iterator[tuple[str, Any]], app_context=None, on_finish=None) -> None:
        """Drive *job*'s *events* in the scope of its dataflow's keys
        (``sink_keys.scope``), whose members are asked in its app's context:
        a text it sends without naming its dataflow, a model's request or a
        log line, holds none of them."""
        with sink_keys.scope(dataflow=job.project_id, accounts=(job.user_key,), also=job.redact_values,
                             app_context=app_context):
            self._drive(job, events, app_context, on_finish)

    def _drive(self, job: Job, events: Iterator[tuple[str, Any]], app_context=None, on_finish=None) -> None:
        status = "done"
        try:
            if app_context is not None:
                with app_context():
                    for item in events:
                        self.publish(job, item)
            else:
                for item in events:
                    self.publish(job, item)
        except Exception as exc:  # the generator's failure is an event, not a lost job
            log.error("%s job %s (%s) failed:\n%s", self.name, job.job_id, job.kind,
                      logged_text(traceback.format_exc(), job.redact_values))
            self.publish(job, ("error", f"{self.failure_words}: {failure_text(exc, job.redact_values)}"))
            status = "error"
        finally:
            try:
                self._end(job, status)
            except Exception:  # ended all the same: what follows its end still starts
                log.error("%s job %s (%s): its places could not be given back:\n%s", self.name,
                          job.job_id, job.kind, logged_text(traceback.format_exc(), job.redact_values))
            if on_finish is not None:
                try:
                    on_finish(job)
                except Exception:  # what follows a job never takes its thread down unlogged
                    log.error("%s job %s (%s): what follows its end failed:\n%s", self.name,
                              job.job_id, job.kind, logged_text(traceback.format_exc(), job.redact_values))

    @staticmethod
    def after_its_end(job: Job, key: str, then: Callable[[], None]) -> bool:
        """Run *then* once the live *job* ends (:meth:`_end`), the latest
        *then* of one *key* in place of an earlier one. False, keeping
        nothing, when *job* is live no more."""
        with job.lock:
            if not job.live:
                return False
            job.waiting[key] = then
        return True

    @staticmethod
    def forget_what_waits(job: Job) -> None:
        """Drop what waits for *job*'s end (:meth:`after_its_end`): none of it
        runs when it ends."""
        with job.lock:
            job.waiting.clear()

    @staticmethod
    def _end(job: Job, status: str) -> None:
        """End *job*. Under the job's lock, which :meth:`after_its_end`,
        :meth:`publish` and :meth:`subscribe` take, its places are given back,
        those it did not let go of already (:meth:`let_go`), and then it is
        live no more: whoever finds it ended finds its places free, a reader
        that takes no lock of it (``live_jobs``) too. Then what
        waits for its end runs, on a thread of its own, since whoever ends a
        job, a refused start among them, may hold a lock that work takes
        (:meth:`_after_the_end`), and then whoever follows the job hears that
        it ended. A place that cannot be given back, its file not written,
        ends the job all the same: what waits runs, its followers hear its
        end, and then the failure is raised to whoever ended it."""
        failure = None
        # The job's lock is held while the places' file's lock is taken to
        # give its places back, so no reader finds it ended with a place
        # still held. No code takes a job's lock while it holds the places'
        # file's, so the two cannot wait for each other.
        with job.lock:
            try:
                if job.place is not None:
                    job.place.release()
            except Exception as exc:  # the job ends all the same; raised once its end is told
                failure = exc
            # Tried once: a reset of the registry tries it no more.
            job.place = None
            job.status = status
            job.finished_at = time.time()
            job.heartbeat_at = job.finished_at
            waiting = list(job.waiting.values())
            job.waiting.clear()
        JobRegistry._run_what_waits(job, waiting)
        if failure is not None:
            raise failure

    @staticmethod
    def _run_what_waits(job: Job, waiting: list[Callable[[], None]]) -> None:
        """Run *waiting*, what waited for the end of *job*, on a thread of its
        own (:meth:`_after_the_end`), which the job keeps (``after_the_end``),
        then tell whoever follows *job* that it ended; at once with nothing
        waiting."""
        if not waiting:
            JobRegistry._tell_its_end(job)
            return
        thread = threading.Thread(
            target=JobRegistry._after_the_end, args=(job, waiting), daemon=True,
            name=f"job-{job.kind}-{job.job_id[:8]}-after-its-end",
        )
        job.after_the_end = thread
        thread.start()

    @staticmethod
    def _after_the_end(job: Job, waiting: list[Callable[[], None]]) -> None:
        """Run what waited for *job*'s end, each on its own, then tell whoever
        follows *job* that it ended."""
        try:
            for then in waiting:
                try:
                    then()
                except Exception:  # what waits for a job never keeps its end from its followers
                    log.error("job %s (%s): what waited for its end failed:\n%s", job.job_id, job.kind,
                              logged_text(traceback.format_exc(), job.redact_values))
        finally:
            JobRegistry._tell_its_end(job)

    @staticmethod
    def _tell_its_end(job: Job) -> None:
        """Tell whoever follows *job* that it ended."""
        with job.lock:
            for q in job.subscribers:
                q.put(_SENTINEL)
            job.subscribers.clear()

    @staticmethod
    def publish(job: Job, item: tuple[str, Any]) -> None:
        """Keep *item* in the job's log and tell its followers, with every
        key of its dataflow's members, its user's and its own taken out."""
        item = sink_keys.scrub(item, dataflow=job.project_id, accounts=(job.user_key,), also=job.redact_values)
        with job.lock:
            job.events.append(item)
            job.heartbeat_at = time.time()
            for q in job.subscribers:
                q.put(item)

    @staticmethod
    def heartbeat(job: Job) -> None:
        """Touch the job's liveness clock without an event (a long sandbox run)."""
        with job.lock:
            job.heartbeat_at = time.time()

    @staticmethod
    def subscribe(job: Job) -> Iterator[tuple[str, Any]]:
        """Replay the job's log, then tail live events until the job finishes.
        A finished job replays and ends. Leaving the generator early (a client
        disconnect) only unsubscribes: the job keeps running."""
        q: queue.Queue = queue.Queue()
        with job.lock:
            snapshot = list(job.events)
            finished = not job.live
            if not finished:
                job.subscribers.append(q)
        try:
            for item in snapshot:
                yield item
            if finished:
                return
            while True:
                item = q.get()
                if item is _SENTINEL:
                    return
                yield item
        finally:
            with job.lock:
                if q in job.subscribers:
                    job.subscribers.remove(q)

    def sweep_finished(self, now: float | None = None) -> int:
        """Drop finished jobs older than the replay window. Returns how many."""
        now = time.time() if now is None else now
        dropped = 0
        with self._lock:
            for job_id in [
                jid for jid, job in self._jobs.items()
                if not job.live and job.finished_at is not None
                and now - job.finished_at > self.finished_ttl_seconds
            ]:
                job = self._jobs.pop(job_id)
                key = (job.user_key, job.key)
                if self._by_key.get(key) == job_id:
                    self._by_key.pop(key, None)
                dropped += 1
        return dropped
