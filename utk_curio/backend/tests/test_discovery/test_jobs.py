"""The download job store.

Jobs are per user, they can be cancelled, and finished ones are swept. The
isolation one matters most: guessing another user's job id gets nothing.
"""

from __future__ import annotations

import threading
import time

import pytest

from utk_curio.backend.app.discovery.application import jobs as J


@pytest.fixture()
def store():
    return J.JobStore(ttl_seconds=1000)


class TestIsolation:
    def test_a_job_is_readable_by_its_owner(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        assert store.get("alice", job.job_id) is job

    def test_another_user_cannot_read_it_even_with_the_id(self, store):
        """The gap in the store this is modelled on. Keyed by the pair, so
        asking for someone else's id is indistinguishable from asking for one
        that does not exist - which is the right answer to both."""
        job = store.create("alice", "source.a.b@1", "r1")
        assert store.get("bob", job.job_id) is None

    def test_another_user_cannot_cancel_it(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        assert store.cancel("bob", job.job_id) is False
        assert job.cancelled is False

    def test_two_users_can_hold_jobs_at_once(self, store):
        a = store.create("alice", "source.a.b@1", "r1")
        b = store.create("bob", "source.a.b@1", "r1")
        assert a.job_id != b.job_id
        assert store.get("alice", a.job_id) and store.get("bob", b.job_id)


class TestLifecycle:
    def test_a_new_job_is_queued(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        assert job.status == "queued"
        assert job.to_row()["status"] == "queued"

    def test_finishing_sets_the_status_and_the_fields(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        store.finish(job, "completed", dataset_id="imported.x1", stage_message="Done")
        assert job.status == "completed"
        assert job.to_row()["datasetId"] == "imported.x1"

    def test_cancelling_flags_it_rather_than_killing_it(self, store):
        """Checked between chunks, so it takes effect on the next one. There is
        no safe way to interrupt a write mid-chunk."""
        job = store.create("alice", "source.a.b@1", "r1")
        assert store.cancel("alice", job.job_id) is True
        assert job.cancelled is True
        assert job.status != "cancelled", "the worker sets the terminal state"

    @pytest.mark.parametrize("terminal", sorted(J.TERMINAL))
    def test_a_finished_job_cannot_be_cancelled(self, store, terminal):
        job = store.create("alice", "source.a.b@1", "r1")
        store.finish(job, terminal)
        assert store.cancel("alice", job.job_id) is False

    def test_the_row_carries_what_a_progress_bar_needs(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        job.bytes_read, job.total_bytes = 512, 2048
        row = job.to_row()
        assert row["bytesRead"] == 512 and row["totalBytes"] == 2048
        assert set(row) >= {"jobId", "status", "stageMessage", "error", "sourceId"}

    def test_total_bytes_may_be_unknown(self, store):
        """A portal need not send Content-Length, and the bar is indeterminate
        when it does not."""
        job = store.create("alice", "source.a.b@1", "r1")
        assert job.to_row()["totalBytes"] is None


class TestWhoAskedIsToldOfTheEnd:
    """A job tells whoever asked when it ends, once, whether they asked
    before its end or after: what settles a pick whose download outlasted the
    confirmation's wait (the agents' ``proposals/acquire.py``, step 5.20 of
    the agent chat plan). Nobody is told of another user's job."""

    def test_who_asked_before_the_end_is_told_at_the_end(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        told: list[dict] = []
        assert store.when_finished("alice", job.job_id, told.append) is True
        assert told == []
        store.finish(job, "failed", error="hub.arcgis.com answered 404")
        assert [(row["status"], row["error"]) for row in told] == [("failed", "hub.arcgis.com answered 404")]
        store.finish(job, "failed", error="again")
        assert len(told) == 1, "told twice"

    def test_who_asks_after_the_end_is_told_at_once(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        store.finish(job, "completed", dataset_id="imported.x1")
        told: list[dict] = []
        assert store.when_finished("alice", job.job_id, told.append) is True
        assert [row["datasetId"] for row in told] == ["imported.x1"]

    def test_nobody_is_told_of_another_users_job(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        told: list[dict] = []
        assert store.when_finished("bob", job.job_id, told.append) is False
        store.finish(job, "failed")
        assert told == []

    def test_one_teller_that_fails_keeps_no_other_from_being_told(self, store):
        job = store.create("alice", "source.a.b@1", "r1")
        told: list[dict] = []

        def _fails(_row):
            raise RuntimeError("the settle could not be written")

        store.when_finished("alice", job.job_id, _fails)
        store.when_finished("alice", job.job_id, told.append)
        store.finish(job, "failed")
        assert job.status == "failed"
        assert [row["status"] for row in told] == ["failed"]


class TestTheSweep:
    def test_a_finished_job_is_dropped_after_its_ttl(self, monkeypatch):
        store = J.JobStore(ttl_seconds=10)
        job = store.create("alice", "source.a.b@1", "r1")
        store.finish(job, "completed")
        assert store.get("alice", job.job_id) is not None
        monkeypatch.setattr(J.time, "monotonic", lambda: job.finished_at + 11)
        assert store.get("alice", job.job_id) is None

    def test_an_unfinished_job_is_never_swept(self, monkeypatch):
        """However long it takes. A slow portal is not a reason to forget a
        download that is still running."""
        store = J.JobStore(ttl_seconds=1)
        job = store.create("alice", "source.a.b@1", "r1")
        monkeypatch.setattr(J.time, "monotonic", lambda: 10 ** 9)
        assert store.get("alice", job.job_id) is job


class TestConcurrencyCap:
    def test_a_user_may_hold_only_so_many_at_once(self):
        from utk_curio.backend.app.discovery.domain.errors import RateLimited
        from utk_curio.backend.app.discovery.infrastructure.ratelimit import DownloadSlots

        slots = DownloadSlots(limit=2)
        slots.acquire("alice")
        slots.acquire("alice")
        with pytest.raises(RateLimited, match="already have"):
            slots.acquire("alice")

    def test_finishing_one_frees_a_slot(self):
        from utk_curio.backend.app.discovery.infrastructure.ratelimit import DownloadSlots

        slots = DownloadSlots(limit=1)
        slots.acquire("alice")
        slots.release("alice")
        slots.acquire("alice")  # no raise

    def test_one_users_downloads_do_not_block_another(self):
        from utk_curio.backend.app.discovery.infrastructure.ratelimit import DownloadSlots

        slots = DownloadSlots(limit=1)
        slots.acquire("alice")
        slots.acquire("bob")  # no raise


class TestTheWorkerDoesNotShareTheRequestsSession:
    """A ``User`` row belongs to the session that loaded it.

    Handing the request's instance to the download thread puts two threads on
    one session and one connection, and reading any attribute off it there can
    emit a query. The loser of that race gets a decode failure from SQLAlchemy
    ("tuple index out of range"), which surfaces as a 500 on whatever request
    was in flight - in CI, on the job poll's auth check, with a traceback
    naming ``get_current_user`` and nothing pointing at the download.

    It needs the poll and the worker to overlap, so it is intermittent: it
    passed locally and in one CI run before failing in the next, on a commit
    that touched none of this.
    """

    def test_the_worker_loads_its_own_user(
        self, app, user_and_token, shipped_root, fixture_corpus, monkeypatch
    ):
        from utk_curio.backend.app.discovery import service as service_mod

        seen: dict = {}
        real = service_mod.DiscoveryAcquire.acquire

        def _spy(self, *a, **k):
            seen["worker_user"] = self.user
            return real(self, *a, **k)

        monkeypatch.setattr(service_mod.DiscoveryAcquire, "acquire", _spy)

        user, _token = user_and_token
        with app.app_context():
            from utk_curio.backend.app.users import repositories as user_repo

            request_user = user_repo.user_by_id(user.id)
            svc = service_mod.DiscoveryService(str(user.id), user=request_user)
            try:
                svc.start_acquire(
                    "source.cityofchicago.data-portal@1", "ijzp-q8t2", fmt="csv"
                )
            except Exception:  # noqa: BLE001 - the download itself is not the point
                pass
            deadline = time.time() + 5
            while "worker_user" not in seen and time.time() < deadline:
                time.sleep(0.01)

        assert "worker_user" in seen, "the worker never ran"
        assert seen["worker_user"] is not None
        assert seen["worker_user"] is not request_user, (
            "the worker is using the request thread's User instance - two "
            "threads, one session, one connection"
        )


class TestATestsDownloadsEndBeforeItsDatabase:
    """The ``app`` fixture drops the database only once the test's download
    workers have ended (#971).

    The worker test above passed and then errored at teardown with "database
    table is locked": its spy lets the real download go on, so the worker was
    still querying when ``drop_all`` ran. The in-memory database hands every
    thread one connection, and SQLite refuses a DROP while another statement
    on that connection is unfinished.

    Here a worker holds such a statement when its test ends, so what this pins
    happens at teardown: the fixture must cancel the job and wait for the
    worker before it drops the database, or the teardown errors as it did.
    """

    def test_a_worker_reading_when_its_test_ends_is_stopped_first(self, app, user_and_token):
        from utk_curio.backend.extensions import db

        user, _token = user_and_token
        job = J.jobs.create(str(user.id), "source.a.b@1", "r1")
        holding = threading.Event()

        def _worker() -> None:
            with app.app_context():
                job.status = "running"
                cursor = db.session.connection().connection.dbapi_connection.cursor()
                try:
                    # Three rows, one read: the statement stays unfinished.
                    cursor.execute(
                        "SELECT id FROM user, (SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3)"
                    )
                    cursor.fetchone()
                    holding.set()
                    job._cancel.wait(timeout=60)
                finally:
                    cursor.close()
                    J.jobs.finish(job, "cancelled" if job.cancelled else "failed")

        J.run_in_background(_worker)
        assert holding.wait(timeout=30), "the worker never started reading"
