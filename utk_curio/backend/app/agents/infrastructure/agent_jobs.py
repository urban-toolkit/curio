"""Detached, re-attachable agent jobs (memo dev/115, DEC-073) — DEC-021's
single-process slice.

A Solve batch or a per-node Solve used to run INSIDE the HTTP request: the
browser tab was the process boundary, so closing the panel ended the run
(``GeneratorExit`` → the batch finished early) and a data fetch that takes
minutes could not be trusted to complete. Here the event generator runs in a
daemon thread; the HTTP handler merely SUBSCRIBES — it replays what already
happened and tails what follows — and a disconnect only unsubscribes.

Modeled on ``packages/build_jobs.py``: an in-process registry under one lock,
one live job per attachment, per-user backpressure, terminal jobs kept for a
bounded time so a reconnecting client can still replay them. Jobs do not
survive a backend restart by design — that is what :func:`reconcile_builder_session`
is for: a builder session left ``solving`` by a process that is gone becomes
``interrupted`` (DEC-021's word for expired nonterminal work), and Retry is a
NEW execution linked to it; nothing is ever replayed automatically.

Liveness IS the lease in the documented single-process topology (OQ-009's
default posture): a job is alive iff this process holds it. A multi-instance
deployment needs a durable owner and stays gated by OQ-009 — the registry is
never the source of truth for anything but liveness and the event log; the
persisted ``builderSession`` remains the record.

The registry itself is ``common/job_registry.py``, shared with dataflow runs;
this module keys it by dataflow and attachment (:func:`_key`), so each
dataflow's agents, a copy's among them, run their own jobs. A chat turn is a job too, in a registry of its own
(:func:`start_turn`): one turn of a dataflow's attachment at a time, as one
Solve is, and none refused for the account's other turns, since the turns of
an attachment wait for each other instead (``turns/turn_jobs.py``), and asks
to different attachments run side by side.

Hosted guests share one account. Each one's jobs count on their own, as a
signed-in user's do, and every guest's together count in one bound of theirs
(:data:`MAX_ACTIVE_GUEST_JOBS`, :func:`_bounds`).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from utk_curio.backend.app.collaboration import owner_guard
from utk_curio.backend.app.common.job_registry import Bound, Job, JobRefused, JobRegistry

log = logging.getLogger(__name__)

#: The kind of an agent's try of other values (``dataflow.try``), which holds
#: a place among its asker's jobs while it runs (:func:`a_try_place`,
#: :func:`run_a_try`).
TRY = "try"
JOB_KINDS = ("solve-batch", "solve-node", TRY)

#: Backpressure: concurrent live jobs per user (each drives ≤3 sandbox runs),
#: in every backend process of a start that runs several. A hosted guest's
#: count on their own, though every guest shares one account.
MAX_ACTIVE_JOBS_PER_USER = 2
#: Every hosted guest's live jobs together, in every backend process of a
#: start that runs several: the bound that keeps the guests' jobs on a server
#: few, as the account's cap did while every guest's jobs counted in it.
MAX_ACTIVE_GUEST_JOBS = 8
#: The group of that bound (``JobRefused.group`` of its refusal).
GUESTS = "guests"
#: How often a wait for a place looks for one another backend process freed
#: (:func:`after_a_place`).
PLACE_LOOK_S = 1.0
#: A finished job stays subscribable this long so a reload can replay it.
FINISHED_TTL_SECONDS = 15 * 60
#: The bounded event log per job (a 25-node batch with rounds fits easily).
MAX_EVENTS_PER_JOB = 2000

__all__ = ["JobRefused"]


def _hosted_guest_visitor(user_key: str) -> tuple[bool, str | None]:
    """Whether a job of *user_key* is a hosted guest's, on the shared guest
    account of a Curio with sign-in, and the visitor the request or the run
    serves, as ``visitor_copies.served_visitor`` names them (a digest of
    their sign-in, never the sign-in), or None for a run that serves none."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.projects import visitor_copies

    if user_key != GUEST_KEY or config.CURIO_NO_AUTH:
        return False, None
    return True, visitor_copies.served_visitor()


def _bounds(user_key: str) -> tuple[Bound, ...]:
    """The bounds a job of *user_key* counts in, read as it starts: its
    person's own, at most ``max_active_per_user`` of their jobs at once. A
    hosted guest's own are the visitor's (:func:`_hosted_guest_visitor`),
    since every guest shares one account, and every guest's jobs together
    count in :data:`MAX_ACTIVE_GUEST_JOBS`, whose refusal names the guests."""
    counted, with_the_guests = counted_as(user_key)
    own = Bound(counted, _REGISTRY.max_active_per_user, _REGISTRY.cap_message)
    if not with_the_guests:
        return (own,)
    guests = Bound(
        GUESTS, MAX_ACTIVE_GUEST_JOBS,
        f"this Curio's guests may run at most {MAX_ACTIVE_GUEST_JOBS} Solves and tries in the background at "
        "once; wait for one to end",
    )
    return own, guests


def counted_as(user_key: str) -> tuple[str, bool]:
    """Whom a job of the account *user_key* counts for, as :func:`_bounds`
    counts it: its person, a hosted guest's visitor among them, and whether
    it also counts with every hosted guest's. An agent's try of a dashboard
    counts so (``runs/viewer.py``, ``Try``)."""
    hosted, visitor = _hosted_guest_visitor(user_key)
    if not hosted:
        return user_key, False
    return (f"{user_key}-{visitor}" if visitor else user_key), True


_REGISTRY = JobRegistry(
    name="agent",
    kinds=JOB_KINDS,
    max_active_per_user=MAX_ACTIVE_JOBS_PER_USER,
    finished_ttl_seconds=FINISHED_TTL_SECONDS,
    max_events=MAX_EVENTS_PER_JOB,
    busy_message="this agent's Solve is already running in the background; wait for it to end",
    cap_message=(
        f"at most {MAX_ACTIVE_JOBS_PER_USER} of your Solves and tries in the background may run at once; "
        "wait for one to end"
    ),
    shared=True,
    bounds=_bounds,
    failure_words="the Solve stopped on an error",
)


#: The registry of chat turns: one live turn per attachment of a dataflow, and
#: no cap on an account's turns at once.
_TURNS = JobRegistry(
    name="agent-turn",
    kinds=("turn",),
    max_active_per_user=None,
    finished_ttl_seconds=FINISHED_TTL_SECONDS,
    max_events=MAX_EVENTS_PER_JOB,
    busy_message="a turn is already running for this attachment",
    cap_message="",
    failure_words="the turn stopped on an error",
)

#: The resets of the test rig begun in this process, and ended
#: (:func:`a_reset_begins`, :func:`a_reset_ends`): a wait runs what it
#: waited for only under the count it began under (:func:`_of_its_reset`).
_RESETS = 0
#: Whether a reset of the test rig is under way in this process, from its
#: list of the jobs to stop (:func:`a_reset_begins`) to its end
#: (:func:`a_reset_ends`): no agent job starts meanwhile, whoever asks.
_UNDER_WAY = False
#: The threads that run what a wait waited for now (:func:`_of_its_reset`),
#: which a reset of the test rig waits for (:func:`waits_running`).
_RUNNING_WAITS: set = set()
#: Held across a reset's count and its list of the jobs to stop, across a
#: start's look at that count once its job is registered
#: (:func:`_refused_once_a_reset_began`), across the start of a job's
#: thread (:func:`_driven`), and across a wait's look at that count as it
#: begins to run what it waited for (:func:`_of_its_reset`), so a job runs
#: among the jobs a reset lists, or never runs, and what a wait runs is
#: among the waits the reset waits for, or never runs. Under it, the
#: reset's list takes the registry's lock, whose holders never wait for
#: this one, and a start waits only for its thread to begin.
_STARTS = threading.Lock()
#: The count of resets the wait a thread runs began under, while it runs what
#: that wait waited for (:func:`_of_its_reset`).
_WAITING = threading.local()
#: Why a start is refused (503) while a reset of the test rig is under way,
#: or once one began after the wait that asks for it began: never a want of
#: a place, which a build waits out, nor a busy agent.
RESET_REFUSAL = "a reset of the test rig stopped this start"


def _key(project_id: str, attachment_id: str) -> str:
    """What both registries key a job of the agent *attachment_id* of the
    dataflow *project_id* by: each dataflow's agents, a copy's among them,
    run their own jobs."""
    return f"{project_id}/{attachment_id}"


def _of_its_reset(then: Callable[[], None]) -> Callable[[], None]:
    """*then*, which a wait runs (:func:`after_its_end`, :func:`after_a_place`),
    run under the count of resets of the test rig the wait began under: the
    thread's own when the wait began on a thread that runs another's, as a
    build that waited and waits again does. Once a reset began since, or
    while one is under way, *then* does not begin. Once it began, its thread
    is among those a reset waits for until it returns (:func:`waits_running`),
    and no job it asks for once a reset began, as it began or while it ran,
    runs (:func:`_refused_once_a_reset_began`, :func:`_driven`)."""
    began = getattr(_WAITING, "resets", None)
    if began is None:
        began = _RESETS

    def _run() -> None:
        outer = getattr(_WAITING, "resets", None)
        thread = threading.current_thread()
        with _STARTS:
            if began != _RESETS or _UNDER_WAY:  # what the wait would start is the test's before that reset
                return
            if outer is None:
                _RUNNING_WAITS.add(thread)
        _WAITING.resets = began
        try:
            then()
        finally:
            _WAITING.resets = outer
            if outer is None:
                with _STARTS:
                    _RUNNING_WAITS.discard(thread)

    return _run


def _a_reset_outlived_its_wait() -> bool:
    """Whether a reset of the test rig began after the wait whose *then* this
    thread runs (:func:`_of_its_reset`) began; never on a thread that runs
    none, such as a request's. Read under :data:`_STARTS`."""
    began = getattr(_WAITING, "resets", None)
    return began is not None and began != _RESETS


def _held() -> bool:
    """Whether a reset of the test rig holds what this thread runs: one is
    under way in this process, or began after the wait whose *then* this
    thread runs (:func:`_a_reset_outlived_its_wait`). Read under
    :data:`_STARTS`."""
    return _UNDER_WAY or _a_reset_outlived_its_wait()


def held_by_a_reset() -> bool:
    """Whether a reset of the test rig holds what this thread runs
    (:func:`_held`): then it starts no job (:data:`RESET_REFUSAL`), sets no
    wait (:func:`after_its_end`, :func:`after_a_place`), and writes nothing
    of the test before the reset, as a pick's build leaves its Finder's
    record as it is (``dataset_selection._built_once_it_ends``)."""
    with _STARTS:
        return _held()


def _refused_while_a_reset_holds() -> None:
    """Refuse a start that a reset of the test rig holds (:func:`_held`):
    :class:`JobRefused`, 503, before any refusal of the registry's, so such
    a start is never told that its agent is busy (409) or that no place is
    free (429), which a build would wait out."""
    if held_by_a_reset():
        raise JobRefused(RESET_REFUSAL, 503)


def _refused_once_a_reset_began(job: Job) -> None:
    """Take *job* back, registered for a start, and refuse the start
    (:class:`JobRefused`, 503) when a reset of the test rig holds it
    (:func:`_held`), one that began as the job was registered among them:
    what it would start is the test's before the reset, which stops that
    test's jobs. Looked at under :data:`_STARTS` once the job is registered,
    so a start that passes is among the jobs the reset lists
    (:func:`a_reset_begins`); :func:`run_job` looks again as it starts the
    job. Final, never a want of a place, so the build that asked waits for
    none."""
    with _STARTS:
        held = _held()
    if not held:
        return
    try:
        _REGISTRY.release(job)
    except Exception:  # taken back all the same; the start is refused below
        log.error("A start a reset outlived was taken back, and its place could not be given back", exc_info=True)
    raise JobRefused(RESET_REFUSAL, 503)


def a_reset_begins() -> list[Job]:
    """A reset of the test rig begins (``testing/routes.py``): from now on
    until it ends (:func:`a_reset_ends`) no agent job starts in this
    process, whether a request in flight or a wait asks for it, and none
    that a wait begun before it asks for starts at all (:func:`_held`). The
    jobs live now, which the reset stops, are returned. Counted and listed
    under :data:`_STARTS`, under which a job's thread starts too, so a job
    runs by the time the jobs are listed, and is among them, or never runs.
    Asked again as the reset goes on, it lists the jobs live then, which a
    request in flight may have registered since and none of which runs."""
    global _RESETS, _UNDER_WAY
    with _STARTS:
        _RESETS += 1
        _UNDER_WAY = True
        return _REGISTRY.live_jobs()


def a_reset_ends() -> None:
    """The reset of the test rig under way in this process ends
    (``testing/routes.py``): agent jobs start again, and what a wait set
    while it was under way waited for never runs (:func:`_of_its_reset`)."""
    global _RESETS, _UNDER_WAY
    with _STARTS:
        if _UNDER_WAY:
            _RESETS += 1
            _UNDER_WAY = False


def waits_running() -> list[threading.Thread]:
    """The threads that run what a wait waited for now (:func:`_of_its_reset`),
    as a pick's build runs once a Solve ended: what a reset of the test rig
    waits for once it began, since from then on none of them starts a job,
    sets a wait or writes what a test reads (:func:`held_by_a_reset`)."""
    with _STARTS:
        return list(_RUNNING_WAITS)


def take_back_unstarted(jobs: list[Job]) -> list[Job]:
    """For a reset of the test rig, once it waited for the requests in
    flight and the waits running (``testing/routes.py``): each of *jobs*
    that was registered and never started, which no start may run any more
    (:func:`_driven`), taken back as if it never was (:meth:`JobRegistry.release`),
    so it holds no attachment and no place after the reset, and no one names
    it as running. Returns those taken back."""
    taken = []
    for job in jobs:
        if job.kind not in JOB_KINDS or job.thread is not None or not job.live:
            continue
        try:
            _REGISTRY.release(job)
        except Exception:  # taken back all the same; the reset goes on
            log.error("A job a reset took back could not give its place back", exc_info=True)
        taken.append(job)
    return taken


def reset_registry() -> None:
    """Test seam: drop every job (threads already running finish unobserved,
    as do the waits they run), stop every wait for a place
    (:func:`after_a_place`), and end a reset a test began and did not end
    (:func:`a_reset_ends`)."""
    a_reset_ends()
    with _STARTS:
        _RUNNING_WAITS.clear()
    forget_waits([])
    _REGISTRY.reset()
    _TURNS.reset()


def _for_the_asker(events: Iterator[tuple[str, Any]]) -> Iterator[tuple[str, Any]]:
    """*events*, run for the visitor whose request starts the job: on the
    job's thread, which holds no request, a hosted guest's own copies and
    datasets are theirs, as in their requests (``visitor_copies.carried``)."""
    from utk_curio.backend.app.projects import visitor_copies

    return visitor_copies.carried(events)


def start_turn(*, user_key: str, project_id: str, attachment_id: str, job_id: str,
               events: Iterator[tuple[str, Any]], app_context=None, redact_values: dict | None = None,
               on_finish=None) -> Job:
    """Drive one chat turn's *events* on a thread of its own, as
    :func:`start_job` drives a Solve's: the one live turn of the dataflow's
    attachment, its failure a terminal ``error`` event with *redact_values*
    taken out, and *on_finish* called once it is no longer live. Refused in a
    process that does not own the dataflow (``collaboration/owner_guard.py``)."""
    owner_guard.refuse(project_id, what="an agent's turn")
    return _TURNS.start(
        user_key=user_key, project_id=project_id, key=_key(project_id, attachment_id), kind="turn",
        job_id=job_id, events=_for_the_asker(events), app_context=app_context,
        redact_values=redact_values, on_finish=on_finish,
    )


def live_turns() -> list[Job]:
    """Every chat turn this process still runs, whoever asked it."""
    return _TURNS.live_jobs()


def is_live(job_id: object) -> bool:
    """True iff THIS process holds a running job with that id."""
    return _REGISTRY.is_live(job_id)


def live_job(user_key: str, project_id: str, attachment_id: str) -> Job | None:
    """The running job of the agent *attachment_id* of the dataflow
    *project_id*, or None."""
    return _REGISTRY.live_job(user_key, _key(project_id, attachment_id))


def latest_job(user_key: str, project_id: str, attachment_id: str) -> Job | None:
    """The running job of the agent *attachment_id* of the dataflow
    *project_id*, or its most recent finished one still within the replay
    TTL."""
    return _REGISTRY.latest_job(user_key, _key(project_id, attachment_id))


def get_job(job_id: str) -> Job | None:
    return _REGISTRY.get_job(job_id)


def live_jobs() -> list[Job]:
    """Every agent job this process still runs, whoever started it."""
    return _REGISTRY.live_jobs()


def live_jobs_holding(user_key: str, refusal: JobRefused | None = None) -> list[Job]:
    """The agent jobs this process runs that hold a place in the bound
    *refusal* names (``JobRefused.group``), else in the person *user_key*'s
    own (a hosted guest's visitor's): the jobs whose ends free a place there."""
    group = getattr(refusal, "group", None) or _bounds(user_key)[0].group
    return _REGISTRY.live_jobs_in(group)


def counted_across_processes() -> bool:
    """Whether the bounds of agent jobs count every backend process's jobs,
    in a start of several: then a place another process frees ends no job
    this one runs (:func:`after_a_place`)."""
    return _REGISTRY._capped_across_processes()


#: The waits for a place under way (:func:`after_a_place`), each by its stop.
_LOOKS: set = set()
_LOOKS_LOCK = threading.Lock()


def _a_place_for(user_key: str, project_id: str, attachment_id: str) -> bool:
    """Whether a job of the agent *attachment_id* of the dataflow
    *project_id* would find a place now: no bound it counts in refuses it
    (429, :func:`check_can_start`)."""
    try:
        check_can_start(user_key, project_id, attachment_id)
    except JobRefused as exc:
        return exc.status != 429
    return True


def after_a_place(user_key: str, project_id: str, attachment_id: str, then: Callable[[], None], *,
                  until: float, stop: threading.Event) -> None:
    """Run *then* once a job of the agent *attachment_id* of the dataflow
    *project_id* would find a place (:func:`check_can_start`), looked for
    every :data:`PLACE_LOOK_S` on a thread of its own, for the visitor the
    request or the run serves: so a place another backend process frees is
    seen, which ends no job this one runs (:func:`after_its_end`). At *until*
    (``time.monotonic``) *then* runs all the same. A look that fails, as
    reading the places' file can on a full disk or with no file left to
    open, is made again at the next, its first failure logged. Setting
    *stop* ends the look, as the start of what it waits for does, and so does
    a reset of the test rig (:func:`forget_waits`), after which *then* does
    not run, nor starts a job (:func:`_of_its_reset`). No look starts while
    a reset holds the thread that asks (:func:`_held`): what it would run
    never could. Looked at with the look kept under :data:`_STARTS`, so a
    look starts before a reset lists the jobs, and is among those it stops,
    or never."""
    from utk_curio.backend.app.projects import visitor_copies

    then = _of_its_reset(then)
    with _STARTS:
        if _held():
            return
        with _LOOKS_LOCK:
            _LOOKS.add(stop)

    def _look() -> None:
        failed = False
        try:
            while not stop.wait(PLACE_LOOK_S):
                try:
                    found = time.monotonic() >= until or _a_place_for(user_key, project_id, attachment_id)
                except Exception as exc:  # made again at the next look, until *until*
                    if not failed:
                        log.warning("A look for a place for agent job %s failed, and is made again: %s",
                                    attachment_id, exc)
                    failed = True
                    continue
                if found:
                    then()
                    return
        finally:
            with _LOOKS_LOCK:
                _LOOKS.discard(stop)

    threading.Thread(target=visitor_copies.carrying(_look), daemon=True,
                     name=f"agent-place-{attachment_id[:8]}").start()


def forget_waits(jobs: list[Job]) -> None:
    """For a test rig's reset (``testing/routes.py``), which stops *jobs* and
    deletes what they worked on: nothing that waits for the end of one of
    them runs (:func:`after_its_end`), and no wait for a place starts
    anything (:func:`after_a_place`)."""
    for job in jobs:
        JobRegistry.forget_what_waits(job)
    with _LOOKS_LOCK:
        looks = list(_LOOKS)
    for stop in looks:
        stop.set()


def check_can_start(user_key: str, project_id: str, attachment_id: str) -> None:
    """Raise :class:`JobRefused` when a job of the agent *attachment_id* of
    the dataflow *project_id* may not start; called BEFORE the caller
    persists any in-flight state, so a refusal leaves nothing behind. A
    start a reset of the test rig holds is refused for it first
    (:func:`_refused_while_a_reset_holds`)."""
    _refused_while_a_reset_holds()
    _REGISTRY.check_can_start(user_key, _key(project_id, attachment_id))


def start_job(
    *,
    user_key: str,
    project_id: str,
    attachment_id: str,
    kind: str,
    job_id: str,
    events: Iterator[tuple[str, Any]],
    app_context=None,
    redact_values: dict | None = None,
) -> Job:
    """Register *job_id* and drive *events* (a ``(kind, payload)`` generator)
    in a daemon thread. Every item is appended to the job's log and fanned
    out to live subscribers; the generator's own ``finally`` blocks (the
    Solve ``_finish`` persist) run inside the thread exactly as they did
    inside the request. An exception in the generator becomes a terminal
    ``error`` event, never a lost job, with *redact_values* taken out of its
    text. Refused in a process that does not own the dataflow
    (``collaboration/owner_guard.py``): only its owner runs its Solves; and
    while a reset of the test rig holds it (:func:`_refused_while_a_reset_holds`,
    :func:`_driven`)."""
    owner_guard.refuse(project_id, what="a Solve")
    _refused_while_a_reset_holds()
    job = _REGISTRY.register(
        user_key=user_key, project_id=project_id, key=_key(project_id, attachment_id), kind=kind,
        job_id=job_id, redact_values=redact_values,
    )
    return _driven(job, events, app_context)  # not run_job, which tests replace to keep a job unrun


def register_job(
    *,
    user_key: str,
    project_id: str,
    attachment_id: str,
    kind: str,
    job_id: str,
    redact_values: dict | None = None,
) -> Job:
    """Register *job_id* as the live job of the dataflow's attachment before
    the caller writes the builder session that names it, so a read in between
    finds it live (:func:`reconcile_builder_session`) and no other job starts
    for the attachment. :func:`run_job` then drives its events, and
    :func:`fail_job` ends it when the caller fails first. Refused in a process
    that does not own the dataflow (``collaboration/owner_guard.py``), and
    while a reset of the test rig holds it: before the registry's own
    refusals (:func:`_refused_while_a_reset_holds`), and again once the job
    is registered (:func:`_refused_once_a_reset_began`)."""
    owner_guard.refuse(project_id, what="a Solve")
    _refused_while_a_reset_holds()
    job = _REGISTRY.register(
        user_key=user_key, project_id=project_id, key=_key(project_id, attachment_id), kind=kind,
        job_id=job_id, redact_values=redact_values,
    )
    _refused_once_a_reset_began(job)
    return job


def run_job(job: Job, events: Iterator[tuple[str, Any]], app_context=None) -> Job:
    """Drive a registered *job*'s *events* in a daemon thread, as
    :func:`start_job` does (:func:`_driven`)."""
    return _driven(job, events, app_context)


def _driven(job: Job, events: Iterator[tuple[str, Any]], app_context) -> Job:
    """Drive a registered *job*'s *events* in a daemon thread, which starts
    under :data:`_STARTS`, so a job runs by the time a reset of the test rig
    lists the jobs, or never: while a reset holds its start (:func:`_held`),
    under way or begun after the wait that asks for it, the job ends with
    none of its events run (:data:`RESET_REFUSAL`), and its start is refused
    (:class:`JobRefused`, 503). So is the start of a job a reset took back
    (:func:`take_back_unstarted`), which is not ended again."""
    carried = _for_the_asker(events)
    with _STARTS:
        if job.live and not _held():
            return _REGISTRY.run(job, carried, app_context=app_context)
    try:
        fail_job(job, RESET_REFUSAL)
    except Exception:  # ended all the same; the start is refused below
        log.error("A start a reset outlived ended unrun, and its place could not be given back", exc_info=True)
    raise JobRefused(RESET_REFUSAL, 503)


def fail_job(job: Job, message: str) -> None:
    """End a registered *job* that never ran with a terminal ``error`` event,
    so its attachment may start a job again. A job that already ended, as
    one a reset of the test rig took back (:func:`take_back_unstarted`), is
    left as it is: it would tell its end twice."""
    if job.live:
        _REGISTRY.fail(job, message)


def release_job(job: Job) -> None:
    """Take back a registered *job* its caller refused to run, as if it never
    was: no listing, stream or check finds it, and the attachment's earlier
    job is its latest again."""
    _REGISTRY.release(job)


def a_try_place(user_key: str, project_id: str, attachment_id: str) -> Job:
    """A place among the background jobs of the person *user_key* for an
    agent's try of other values on the dataflow *project_id*
    (``dataflow.try``), the builders' check's run of a node among them: a try
    counts as a Solve does (:func:`_bounds`). Each try has a key of its own,
    its attachment's with its job's id, so no other job holds it back,
    another try of the same chat among them, and it holds back none: a try
    whose turn was stopped while its step runs on holds only its own place.
    Refused as a job's start is (:class:`JobRefused`): in a process that
    does not own the dataflow, while a reset of the test rig holds it, and
    when a bound it counts in is full. The try runs on a thread of its own
    (:func:`run_a_try`), or where it is asked for when its turn is stopping
    already, and gives the place back as it ends, its key with it
    (:func:`try_place_back`). A reset that takes the try back before its
    thread started (:func:`take_back_unstarted`) frees its place at once."""
    owner_guard.refuse(project_id, what="an agent's try")
    _refused_while_a_reset_holds()
    job_id = f"{TRY}-{uuid.uuid4().hex}"
    job = _REGISTRY.register(
        user_key=user_key, project_id=project_id, key=f"{_key(project_id, attachment_id)}#{job_id}",
        kind=TRY, job_id=job_id,
    )
    _refused_once_a_reset_began(job)
    return job


@contextmanager
def holding_a_try(user_key: str, project_id: str, attachment_id: str):
    """A place for a try (:func:`a_try_place`), held while the block runs
    and given back as it ends, whatever ends it; refused, the block not run."""
    job = a_try_place(user_key, project_id, attachment_id)
    try:
        yield job
    finally:
        try_place_back(job)


def run_a_try(job: Job, work: Callable[[], None]) -> threading.Thread:
    """Run *work*, a try that holds the place *job* (:func:`a_try_place`),
    on a daemon thread of its own, which starts under :data:`_STARTS` as a
    job's does (:func:`_driven`): a reset of the test rig that lists the
    jobs then waits for it (``job.thread``), and one that holds starts
    refuses it, *work* not run, its place given back (:class:`JobRefused`,
    503). *work* gives the place back as it ends (:func:`try_place_back`),
    on that thread: a try a turn stops waiting for keeps its place until its
    step ends."""
    thread = threading.Thread(target=work, name=f"curio-{job.job_id}", daemon=True)
    with _STARTS:
        if job.live and not _held():
            job.thread = thread
            try:
                thread.start()
            except BaseException:
                # No thread runs *work*: its place goes back here.
                job.thread = None
                try_place_back(job)
                raise
            return thread
    try_place_back(job)
    raise JobRefused(RESET_REFUSAL, 503)


def try_place_back(job: Job) -> None:
    """Give back the place a try holds (:func:`a_try_place`), once: a place
    a reset of the test rig took back already is not given back again."""
    if job.live:
        _REGISTRY.release(job)


def after_its_end(job: Job, key: str, then: Callable[[], None]) -> bool:
    """Run *then* once the live *job* ends, as the build of a pick made while
    a Solve runs waits for that Solve: on a thread of its own, once the job is
    live no more and its attachment and its place in its user's cap are free,
    and before whoever follows the job hears that it ended; the latest *then*
    of one *key* in place of an earlier one. False, keeping nothing, when the
    job already ended, and while a reset of the test rig holds the thread
    that asks (:func:`_held`): *then*, run now, starts nothing. *then* runs
    in no app context and no request: it takes its own. Once a reset of the
    test rig began after this wait did, *then* does not run, nor starts a
    job (:func:`_of_its_reset`)."""
    with _STARTS:
        held = _held()
    if held:
        return False
    return _REGISTRY.after_its_end(job, key, _of_its_reset(then))


def heartbeat(job: Job) -> None:
    """Touch the job's liveness clock without an event (a long sandbox run)."""
    JobRegistry.heartbeat(job)


def subscribe(job: Job) -> Iterator[tuple[str, Any]]:
    """Replay the job's log, then tail live events until the job finishes.
    A finished job replays and ends. Leaving the generator early (a client
    disconnect) only unsubscribes — the job keeps running."""
    return JobRegistry.subscribe(job)


def sweep_finished(now: float | None = None) -> int:
    """Drop finished jobs older than the replay TTL. Returns how many."""
    return _REGISTRY.sweep_finished(now)


def reconcile_builder_session(session: dict, now: float | None = None) -> bool:
    """DEC-021 reconciliation, in-process form: a builder session still
    ``solving`` whose execution this process does not hold is expired
    nonterminal work → ``interrupted``. Mutates *session* in place and returns
    True when it changed. Nothing is re-run; the persisted ``nodeRuns`` keep
    their ``pending``/``failed`` values so Retry (a new, linked execution)
    targets exactly what was not finished."""
    if not isinstance(session, dict) or session.get("phase") != "solving":
        return False
    execution_id = session.get("solveExecutionId")
    if is_live(execution_id):
        return False
    now = time.time() if now is None else now
    session["phase"] = "interrupted"
    session["interruptedAt"] = now
    if isinstance(execution_id, str) and execution_id:
        session["interruptedExecutionId"] = execution_id
    session.pop("solvingSince", None)
    # The batch's heartbeat (``budgets.SOLVE_HEARTBEAT``) goes with it.
    session.pop("solveHeartbeat", None)
    session.pop("solveExecutionId", None)
    session.pop("cancelRequested", None)
    return True
