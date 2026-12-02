"""Download jobs: what is running, how far along, and who may see it.

A download is a job rather than a request because a large file from a
municipal portal can outlast any comfortable request timeout, and because the
page wants a progress bar rather than a spinner.

Three things it holds to:

- **records are keyed by (user, job)**, and ``get`` returns nothing for a
  foreign job, so guessing an id reaches nothing;
- **cancellation**, checked between chunks, so a user who started a download of
  something enormous is not stuck watching it;
- **a TTL sweep**, so finished records do not accumulate for the life of the
  process.

Honest about what it is not: process-local, and lost on restart. A job in
flight when the backend stops is simply gone, and the page reports that rather
than waiting forever. Surviving a restart means a table and a worker, which is
a bigger change than this bound is worth today. :data:`START` names this
process's store, so whoever keeps a job's id can tell a job of an earlier
start, which is gone with the process that ran it.

Whoever asks is told when a job ends (:meth:`JobStore.when_finished`), once:
the agents settle a pick whose download outlasted its confirmation's wait so.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from utk_curio.backend.app.common import sink_keys

log = logging.getLogger(__name__)

#: Terminal states. Anything else is still moving.
TERMINAL = frozenset({"completed", "failed", "refused", "cancelled"})

#: This process's job store, one per start of the process: a job recorded
#: under another is gone with the process that ran it.
START = uuid.uuid4().hex

#: How long a finished record stays readable. Long enough for a page that was
#: backgrounded to come back and collect its result.
TTL_SECONDS = 15 * 60


@dataclass
class DownloadJob:
    job_id: str
    user_key: str
    source_dir: str
    resource_id: str
    status: str = "queued"
    bytes_read: int = 0
    #: From ``Content-Length`` when the portal sends one. A hint: it is the
    #: portal's claim, not a bound, and the cap is enforced against bytes
    #: actually written.
    total_bytes: int | None = None
    #: Files handled so far, for work over many files (a combined table, a
    #: collection's index): "Indexed 3,400 of 12,034 files".
    items_done: int = 0
    items_total: int | None = None
    stage_message: str = "Queued"
    error: str | None = None
    dataset_id: str | None = None
    dataset: dict[str, Any] | None = None
    #: A model source's add lands in the Model Catalog: the model, not a dataset.
    model: dict[str, Any] | None = None
    #: What installing a model's runtime libraries reported: ``importErrors``,
    #: and ``dependencyError`` when pip failed.
    dependencies: dict[str, Any] | None = None
    already_present: bool = False
    unchanged: bool = False
    #: What a completed job adds to its message: how many images could not be
    #: fetched, or how many lines of a JSON Lines table were skipped.
    note: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    #: Who asked to be told of its end (:meth:`JobStore.when_finished`).
    _told_at_the_end: list = field(default_factory=list, repr=False)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def to_row(self) -> dict[str, Any]:
        """The job as its account reads it, with every key the account saved,
        and this Curio's own, taken out of each text (``sink_keys``)."""
        return sink_keys.scrub({
            "jobId": self.job_id,
            "status": self.status,
            "bytesRead": self.bytes_read,
            "totalBytes": self.total_bytes,
            "itemsDone": self.items_done,
            "itemsTotal": self.items_total,
            "stageMessage": self.stage_message,
            "error": self.error,
            "datasetId": self.dataset_id,
            "dataset": self.dataset,
            "model": self.model,
            "dependencies": self.dependencies,
            "alreadyPresent": self.already_present,
            "unchanged": self.unchanged,
            "note": self.note,
            "sourceId": self.source_dir,
            "resourceId": self.resource_id,
        }, accounts=(self.user_key,))


class JobStore:
    def __init__(self, ttl_seconds: int = TTL_SECONDS) -> None:
        self._jobs: dict[tuple[str, str], DownloadJob] = {}
        self._lock = threading.Lock()
        self.ttl_seconds = ttl_seconds

    def create(self, user_key: str, source_dir: str, resource_id: str) -> DownloadJob:
        job = DownloadJob(
            job_id=uuid.uuid4().hex,
            user_key=user_key,
            source_dir=source_dir,
            resource_id=resource_id,
        )
        with self._lock:
            self._sweep_locked()
            self._jobs[(user_key, job.job_id)] = job
        return job

    def get(self, user_key: str, job_id: str) -> DownloadJob | None:
        """This user's job, or None.

        Keyed by the pair, so asking for someone else's id is indistinguishable
        from asking for one that does not exist - which is the right answer to
        both.
        """
        with self._lock:
            self._sweep_locked()
            return self._jobs.get((user_key, job_id))

    def cancel(self, user_key: str, job_id: str) -> bool:
        job = self.get(user_key, job_id)
        if job is None:
            return False
        if job.status in TERMINAL:
            return False
        job._cancel.set()
        job.stage_message = "Cancelling…"
        return True

    def when_finished(self, user_key: str, job_id: str, told: Callable[[dict[str, Any]], None]) -> bool:
        """Tell *told* the row of this user's job *job_id* once the job ends:
        at its end, or at once when it ended already. False when this store
        holds no such job of this user: another's, one swept, or one an
        earlier start ran (:data:`START`)."""
        with self._lock:
            self._sweep_locked()
            job = self._jobs.get((user_key, job_id))
            if job is None:
                return False
            if job.status not in TERMINAL:
                job._told_at_the_end.append(told)
                return True
        _tell(told, job)
        return True

    def finish(self, job: DownloadJob, status: str, **fields: Any) -> None:
        """End *job* with *status* and *fields*, and tell whoever asked
        (:meth:`when_finished`), once. Every key its account saved is taken
        out of the fields' texts first (``sink_keys``)."""
        fields = sink_keys.scrub(fields, accounts=(job.user_key,))
        for key, value in fields.items():
            setattr(job, key, value)
        with self._lock:
            job.status = status
            job.finished_at = time.monotonic()
            waiting, job._told_at_the_end = job._told_at_the_end, []
        for told in waiting:
            _tell(told, job)

    def _sweep_locked(self) -> None:
        now = time.monotonic()
        stale = [
            key
            for key, job in self._jobs.items()
            if job.finished_at is not None and now - job.finished_at > self.ttl_seconds
        ]
        for key in stale:
            self._jobs.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._jobs.clear()


def _tell(told: Callable[[dict[str, Any]], None], job: DownloadJob) -> None:
    """Tell *told* the row of *job*, which ended; what it raises is logged,
    and keeps no one else from being told."""
    try:
        told(job.to_row())
    except Exception:  # noqa: BLE001 - one listener's failure is not the job's
        log.warning("Could not tell of the end of download job %s", job.job_id, exc_info=True)


#: Process-wide, like the store it is modelled on. The docstring says why.
jobs = JobStore()


def run_in_background(target: Callable[[], None]) -> threading.Thread:
    """Start a job worker.

    A daemon thread so a download in flight never holds up a shutdown: the job
    is lost either way, and blocking the process to finish one would just make
    the restart slower without saving it.
    """
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread
