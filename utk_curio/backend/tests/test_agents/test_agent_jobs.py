"""dev/115 (DEC-073 / DEC-021 single-process slice) — the detached agent-job
registry: replay + tail subscription, one live job per attachment, per-user
backpressure, finished-job replay window, and reconciliation of a builder
session whose execution this process does not hold."""

from __future__ import annotations

import threading
import time

import pytest

from utk_curio.backend.app.agents.infrastructure import agent_jobs


def _gen(items, gate: threading.Event | None = None, fail_after: int | None = None):
    def _events():
        for i, item in enumerate(items):
            if gate is not None and i == 1:
                gate.wait(timeout=5)
            if fail_after is not None and i == fail_after:
                raise RuntimeError("boom")
            yield item
    return _events()


def _drain(gen, limit=50):
    out = []
    for item in gen:
        out.append(item)
        if len(out) >= limit:
            break
    return out


class TestRegistry:
    def test_replay_then_tail_then_sentinel(self):
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="e1",
            events=_gen([("solve_started", {"n": 1}), ("node_result", {"n": 2}), ("done", {})], gate=gate),
        )
        time.sleep(0.05)  # the first event is published before the gate
        sub = agent_jobs.subscribe(job)
        first = next(sub)
        assert first == ("solve_started", {"n": 1})  # replayed
        gate.set()
        rest = list(sub)  # tails to the sentinel
        assert rest == [("node_result", {"n": 2}), ("done", {})]
        job.thread.join(timeout=5)
        assert job.status == "done" and job.finished_at is not None
        # A finished job replays everything and ends.
        assert list(agent_jobs.subscribe(job)) == [
            ("solve_started", {"n": 1}), ("node_result", {"n": 2}), ("done", {}),
        ]
        assert agent_jobs.is_live("e1") is False

    def test_early_exit_only_unsubscribes(self):
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="e2",
            events=_gen([("a", {}), ("b", {}), ("done", {})], gate=gate),
        )
        time.sleep(0.05)
        sub = agent_jobs.subscribe(job)
        assert next(sub) == ("a", {})
        sub.close()  # the client went away
        assert job.live and job.subscribers == []
        gate.set()
        job.thread.join(timeout=5)
        assert job.status == "done"
        assert len(job.events) == 3  # the job finished on its own

    def test_generator_failure_is_a_terminal_error_event(self):
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-node", job_id="e3",
            events=_gen([("x", {}), ("y", {})], fail_after=1),
        )
        job.thread.join(timeout=5)
        assert job.status == "error"
        events = list(agent_jobs.subscribe(job))
        assert events[0] == ("x", {})
        assert events[1][0] == "error" and "boom" in events[1][1]

    def test_one_live_job_per_attachment_and_per_user_cap(self):
        gates = [threading.Event() for _ in range(3)]
        jobs = []
        for i in range(2):
            jobs.append(agent_jobs.start_job(
                user_key="u", project_id="p", attachment_id=f"a{i}", kind="solve-batch", job_id=f"j{i}",
                events=_gen([("a", {}), ("done", {})], gate=gates[i]),
            ))
        with pytest.raises(agent_jobs.JobRefused) as same:
            agent_jobs.check_can_start("u", "p", "a0")
        assert same.value.status == 409
        with pytest.raises(agent_jobs.JobRefused) as cap:
            agent_jobs.check_can_start("u", "p", "a9")
        assert cap.value.status == 429
        # Another user is unaffected.
        agent_jobs.check_can_start("v", "p", "a0")
        for g in gates:
            g.set()
        for job in jobs:
            job.thread.join(timeout=5)
        agent_jobs.check_can_start("u", "p", "a0")  # finished jobs free the slot
        assert agent_jobs.live_job("u", "p", "a0") is None
        assert agent_jobs.latest_job("u", "p", "a0") is jobs[0]  # replayable within the TTL

    def test_live_jobs_are_the_running_ones_of_every_user(self):
        """What a test rig's reset stops: every job still running, whoever
        started it; a finished one is only replayed."""
        gates = [threading.Event(), threading.Event()]
        running = [
            agent_jobs.start_job(
                user_key=user, project_id="p", attachment_id="a", kind="solve-batch",
                job_id=f"running-{user}", events=_gen([("a", {}), ("done", {})], gate=gate),
            )
            for user, gate in zip(("u", "v"), gates)
        ]
        finished = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="b", kind="solve-node",
            job_id="finished", events=_gen([("done", {})]),
        )
        finished.thread.join(timeout=5)
        try:
            assert sorted(job.job_id for job in agent_jobs.live_jobs()) == ["running-u", "running-v"]
        finally:
            for gate in gates:
                gate.set()
            for job in running:
                job.thread.join(timeout=5)
        assert agent_jobs.live_jobs() == []

    def test_bad_kind_refused(self):
        with pytest.raises(ValueError):
            agent_jobs.start_job(user_key="u", project_id="p", attachment_id="a",
                                 kind="nope", job_id="e", events=iter(()))

    def test_sweep_drops_stale_finished_jobs(self):
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-node", job_id="e4",
            events=_gen([("done", {})]),
        )
        job.thread.join(timeout=5)
        assert agent_jobs.sweep_finished(now=time.time()) == 0
        assert agent_jobs.sweep_finished(now=time.time() + agent_jobs.FINISHED_TTL_SECONDS + 1) == 1
        assert agent_jobs.latest_job("u", "p", "a") is None


class TestWhatWaitsForAJobsEnd:
    """Step 5.41 of the agent chat plan, item 1: what waits for a job's end
    (``agent_jobs.after_its_end``), as the build of a pick made while a Solve
    runs waits for that Solve. It runs once the job is live no more and its
    attachment is free, before whoever follows the job hears that it ended,
    and never on the thread that ends it; of what waits under one key, the
    latest alone; and a job that ended keeps nothing and says so."""

    def test_it_runs_once_the_job_is_over_before_its_followers_hear_its_end(self):
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w1",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        ran: list = []

        def _then(name):
            def _run():
                agent_jobs.check_can_start("u", "p", "a")  # the job holds its attachment no more
                ran.append((name, job.live))
            return _run

        assert agent_jobs.after_its_end(job, "the loader", _then("first")) is True
        assert agent_jobs.after_its_end(job, "the loader", _then("latest")) is True
        assert agent_jobs.after_its_end(job, "another loader", _then("other")) is True
        followed = agent_jobs.subscribe(job)
        assert next(followed) == ("a", {})  # followed from before its end
        gate.set()
        assert list(followed) == [("done", {})]
        assert ran == [("latest", False), ("other", False)], ran
        job.thread.join(timeout=5)

    def test_a_job_that_ended_keeps_nothing(self):
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w2",
            events=_gen([("done", {})]),
        )
        job.thread.join(timeout=5)
        ran: list = []
        kept = agent_jobs.after_its_end(job, "the loader", lambda: ran.append("late"))
        assert kept is False
        assert ran == []

    def test_what_fails_after_a_job_neither_stops_the_rest_nor_keeps_its_followers_waiting(self, caplog):
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w3",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        ran: list = []

        def _fails():
            raise RuntimeError("the build could not start")

        agent_jobs.after_its_end(job, "first", _fails)
        agent_jobs.after_its_end(job, "second", lambda: ran.append("second"))
        followed = agent_jobs.subscribe(job)
        assert next(followed) == ("a", {})  # followed from before its end
        gate.set()
        assert list(followed) == [("done", {})]
        assert ran == ["second"], ran
        assert any("the build could not start" in record.getMessage() for record in caplog.records), caplog.text
        job.thread.join(timeout=5)

    def test_what_waits_for_a_refused_start_runs_once_the_lock_its_refusal_holds_is_let_go(self):
        """From this step's review: a Solve whose start is refused is taken
        back under the dataflow's spec lock (``node_work.claimed``), and the
        build that waits for its end takes that lock too. It runs on a thread
        of its own, once the refusal let the lock go. Run on the thread that
        took the Solve back, it waited for a lock its own thread held."""
        lock = threading.Lock()
        job = agent_jobs.register_job(user_key="u", project_id="p", attachment_id="a", kind="solve-batch",
                                      job_id="w4")
        took: list = []
        ran = threading.Event()

        def _takes_the_lock():
            took.append(lock.acquire(timeout=5))
            if took[-1]:
                lock.release()
            ran.set()

        assert agent_jobs.after_its_end(job, "the loader", _takes_the_lock) is True
        with lock:
            agent_jobs.release_job(job)
        assert ran.wait(timeout=10), "what waited for the refused start never ran"
        assert took == [True], took

    def test_a_job_is_seen_ended_only_once_its_place_is_given_back(self):
        """From this step's third review: a build refused a place that finds
        the job it would wait for ended starts again at once, that job's
        place being free. In a start of several backend processes a job's
        place is one of the start's (``shared_budgets.Place``), and a job is
        seen ended (``after_its_end`` keeps nothing) only once its place is
        given back. The review's head gave it back after the job was seen
        ended, so a start that saw it ended could still be refused."""
        job = agent_jobs.register_job(user_key="u", project_id="p", attachment_id="a", kind="solve-batch",
                                      job_id="w5")
        entered, go, given_back = threading.Event(), threading.Event(), []

        class _APlaceOfTheStart:
            def release(self):
                entered.set()
                go.wait(5)
                given_back.append(True)

        job.place = _APlaceOfTheStart()
        ending = threading.Thread(target=agent_jobs.release_job, args=(job,), daemon=True)
        ending.start()
        assert entered.wait(5), "the job's place was never given back"
        later = threading.Timer(1.0, go.set)
        later.start()
        seen = agent_jobs.after_its_end(job, "the loader", lambda: None)
        assert (seen, given_back) == (False, [True]), (seen, given_back)
        ending.join(timeout=5)
        later.join(timeout=5)

    def test_a_job_is_live_until_its_place_is_given_back(self):
        """From this step's fourth review: a job is live until its place is
        given back, to a reader that takes no lock of it too (``live_jobs``,
        ``live_job``), as a build refused a place lists the user's jobs to
        wait for, and a pick asks whether a Solve runs. In a start of several
        backend processes, a job seen ended with its place still held was
        missed by both: the build said it could not start, and the pick
        started a build that place could refuse. The fourth review's head
        marked the job ended before it gave its place back."""
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w6",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        entered, go = threading.Event(), threading.Event()

        class _APlaceOfTheStart:
            def release(self):
                entered.set()
                go.wait(5)

        job.place = _APlaceOfTheStart()
        gate.set()
        assert entered.wait(5), "the job's place was never given back"
        seen = (job.live, any(listed is job for listed in agent_jobs.live_jobs()),
                agent_jobs.live_job("u", "p", "a") is job)
        go.set()
        job.thread.join(timeout=5)
        assert seen == (True, True, True), seen
        assert not job.live

    def test_a_place_that_cannot_be_given_back_still_ends_its_job_for_what_waits_and_its_followers(self):
        """Step 5.44, item 11: giving a job's place back fails, as a full disk
        or a process out of open files fails it, and the job ends all the
        same: what waited for its end runs, whoever follows it hears that it
        ended, and the failure goes on to whoever ended it. Main ended the job
        but dropped what waited for it and never told its followers, who
        waited for ever."""
        from utk_curio.backend.app.common.job_registry import JobRegistry

        job = agent_jobs.register_job(user_key="u", project_id="p", attachment_id="a", kind="solve-batch",
                                      job_id="w7")

        class _APlaceThatCannotBeGivenBack:
            def release(self):
                raise OSError(28, "No space left on device")

        job.place = _APlaceThatCannotBeGivenBack()
        ran, heard = threading.Event(), threading.Event()
        kept = agent_jobs.after_its_end(job, "the loader", ran.set)
        JobRegistry.publish(job, ("a", {}))
        followed = agent_jobs.subscribe(job)
        first = next(followed)  # followed from before its end

        def _follow():
            for _item in followed:
                pass
            heard.set()

        threading.Thread(target=_follow, daemon=True).start()
        raised = None
        try:
            agent_jobs.release_job(job)
        except OSError as exc:
            raised = exc
        waited, told = ran.wait(10), heard.wait(10)
        assert (kept, first, job.live) == (True, ("a", {}), False), (kept, first, job.live)
        assert waited, "what waited for the job's end never ran"
        assert told, "whoever followed the job never heard that it ended"
        assert isinstance(raised, OSError), f"the failure to give the place back went nowhere: {raised!r}"

    def test_a_place_that_cannot_be_given_back_still_lets_what_follows_its_job_start(self):
        """Step 5.44, item 11: a chat turn ends, and giving its place back
        fails. What follows its end (``on_finish``), such as the next turn of
        its attachment, starts all the same. Main skipped it."""
        gate, followed = threading.Event(), threading.Event()
        job = agent_jobs.start_turn(
            user_key="u", project_id="p", attachment_id="a", job_id="t11",
            events=_gen([("a", {}), ("done", {})], gate=gate), on_finish=lambda _job: followed.set(),
        )

        class _APlaceThatCannotBeGivenBack:
            def release(self):
                raise OSError(24, "Too many open files")

        job.place = _APlaceThatCannotBeGivenBack()
        gate.set()
        job.thread.join(timeout=10)
        assert not job.live
        assert followed.is_set(), "what follows the turn's end never started"

    def test_a_reset_leaves_nothing_that_waited_for_a_job_it_stopped_running(self, app):
        """Step 5.44, the review's nit: a reset (``reset-db``) stops the agent
        jobs and waits for them; once it returns, nothing that waited for one
        of their ends runs, nor starts later, as the build of a pick waits
        for a Solve's end. Main joined the Solve's own thread alone, so the
        build that waited for its end ran on while the reset deleted."""
        from utk_curio.backend.app.testing import routes as testing_routes

        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w12",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        building, built = threading.Event(), threading.Event()

        def _a_build():
            building.set()
            time.sleep(1.0)  # a build's start, which takes a moment
            built.set()

        kept = agent_jobs.after_its_end(job, "the loader", _a_build)
        ends = threading.Timer(0.2, gate.set)  # the Solve ends while the reset waits for it
        ends.start()
        with app.app_context():
            try:
                testing_routes._closed_for_a_reset({})
            finally:
                testing_routes._opened_after_a_reset({})
        at_its_return = (building.is_set(), built.is_set())
        time.sleep(1.5)
        later = (building.is_set(), built.is_set())
        ends.join(timeout=5)
        assert kept is True
        assert at_its_return in ((False, False), (True, True)), (
            f"the reset returned while a build that waited for its Solve ran: {at_its_return}"
        )
        assert later == at_its_return, f"a build started after the reset returned: {later}"

    @staticmethod
    def _a_build(asked: threading.Event, go: threading.Event, came: list, answered: threading.Event):
        """What waits, as the build of a pick waits: once *go* is set, it
        asks to start a job, *came* keeps what came of it, the job or its
        refusal, and *answered* is set."""

        def _build():
            asked.set()
            go.wait(10)
            try:
                came.append(agent_jobs.register_job(user_key="u", project_id="p", attachment_id="b",
                                                    kind="solve-node", job_id="a-build"))
            except agent_jobs.JobRefused as exc:
                came.append(exc)
            finally:
                answered.set()

        return _build

    @staticmethod
    def _reset_that_lets_it_ask_once_it_listed_the_jobs(app, monkeypatch, go: threading.Event,
                                                        answered: threading.Event) -> None:
        """A reset (``reset-db``), during which what waits asks to start its
        job right after the reset listed the jobs to stop, and is *answered*
        before the reset waits for them."""
        from utk_curio.backend.app.testing import routes as testing_routes

        forget = agent_jobs.forget_waits

        def _it_asks_once_the_jobs_are_listed(jobs):
            forget(jobs)
            go.set()
            answered.wait(10)

        monkeypatch.setattr(agent_jobs, "forget_waits", _it_asks_once_the_jobs_are_listed)
        with app.app_context():
            try:
                testing_routes._closed_for_a_reset({})
            finally:
                testing_routes._opened_after_a_reset({})

    @staticmethod
    def _a_reset(app, monkeypatch, once_listed, at_its_return=None):
        """A reset (``reset-db``) of this process that runs *once_listed*
        once, right after it listed the jobs to stop: its part before
        anything is deleted (``reset.close``), then its door opened again
        (``reset.open``). Returns that part's answer, and what
        *at_its_return* read as it returned."""
        from utk_curio.backend.app.testing import routes as testing_routes

        forget, listed = agent_jobs.forget_waits, []

        def _then_once_listed(jobs):
            forget(jobs)
            if not listed:
                listed.append(jobs)
                once_listed()

        monkeypatch.setattr(agent_jobs, "forget_waits", _then_once_listed)
        with app.app_context():
            try:
                answer = testing_routes._closed_for_a_reset({})
                read = at_its_return() if at_its_return is not None else None
                return answer, read
            finally:
                testing_routes._opened_after_a_reset({})

    def test_a_reset_starts_no_job_from_what_waited_for_an_end_that_came_before_it(self, app, monkeypatch):
        """The review of #1707: a Solve ends just before a reset
        (``reset-db``), and what waited for its end, as the build of a pick
        waits, asks to start a job as the reset begins, once the reset listed
        the jobs to stop. That start is refused, for good, so no job runs on
        once the reset returns. Main let it start, and the reset never stopped
        it."""
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w13",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        asked, go, came, answered = threading.Event(), threading.Event(), [], threading.Event()
        assert agent_jobs.after_its_end(job, "the loader", self._a_build(asked, go, came, answered)) is True
        gate.set()
        assert asked.wait(10), "what waited for the Solve's end never ran"
        self._reset_that_lets_it_ask_once_it_listed_the_jobs(app, monkeypatch, go, answered)
        assert came, "what waited for the Solve's end never asked to start"
        assert isinstance(came[0], agent_jobs.JobRefused), (
            f"a job started once the reset listed the jobs to stop: {came[0]!r}"
        )
        assert came[0].status != 429, f"refused as if for want of a place, which a build waits out: {came[0]!r}"
        assert agent_jobs.live_jobs() == [], agent_jobs.live_jobs()

    def test_a_reset_starts_no_job_from_a_look_for_a_place_past_its_last_check(self, app, monkeypatch):
        """The review of #1707: a look for a place (``agent_jobs.after_a_place``)
        finds one just before a reset (``reset-db``), past its last check,
        and what waited for the place, as the build of a pick waits, asks to
        start a job as the reset begins, once the reset listed the jobs to
        stop. That start is refused, for good, so no job runs on once the
        reset returns. Main let it start, and the reset never stopped it."""
        monkeypatch.setattr(agent_jobs, "PLACE_LOOK_S", 0.01)
        asked, go, came, answered = threading.Event(), threading.Event(), [], threading.Event()
        agent_jobs.after_a_place("u", "p", "b", self._a_build(asked, go, came, answered),
                                 until=time.monotonic() + 60, stop=threading.Event())
        assert asked.wait(10), "the look never found a place"
        self._reset_that_lets_it_ask_once_it_listed_the_jobs(app, monkeypatch, go, answered)
        assert came, "what waited for a place never asked to start"
        assert isinstance(came[0], agent_jobs.JobRefused), (
            f"a job started once the reset listed the jobs to stop: {came[0]!r}"
        )
        assert came[0].status != 429, f"refused as if for want of a place, which a build waits out: {came[0]!r}"
        assert agent_jobs.live_jobs() == [], agent_jobs.live_jobs()

    def test_a_reset_runs_nothing_that_waited_for_an_end_that_came_as_it_began(self):
        """The review of #1707: a Solve ends as a reset (``reset-db``) begins,
        once the reset listed the jobs to stop and before it forgets what
        waits for their ends. What waited for that end, as the build of a
        pick waits, does not run, so it reads and writes nothing of the test
        before the reset. Main ran it."""
        from utk_curio.backend.app.agents import service as agents_service

        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w14",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        ran = threading.Event()
        assert agent_jobs.after_its_end(job, "the loader", ran.set) is True
        try:
            listed = [stopped.job_id for stopped in agents_service.stop_agent_jobs()]
        finally:
            gate.set()
        job.thread.join(timeout=10)
        if job.after_the_end is not None:
            job.after_the_end.join(timeout=10)
        assert listed == ["w14"], listed
        assert not ran.is_set(), "what waited for the Solve's end ran once the reset began"

    def test_a_reset_runs_no_job_a_wait_registered_before_it_listed_the_jobs(self, app, monkeypatch):
        """This PR's review: what waited for a job's end, as the build of a
        pick waits, registers its job before a reset (``reset-db``) lists the
        jobs to stop, and asks to run it once the reset listed them, as a
        build does once its holds are checked. The job ends with none of its
        events run, its start refused for good, so nothing of it runs on once
        the reset returns. The review's head ran it."""
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w15",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        registered, go, ran, answered, came = (threading.Event(), threading.Event(), threading.Event(),
                                               threading.Event(), [])

        def _its_events():
            ran.set()
            yield ("done", {})

        def _a_build():
            try:
                built = agent_jobs.register_job(user_key="u", project_id="p", attachment_id="b",
                                                kind="solve-node", job_id="a-build")
                registered.set()
                go.wait(10)
                came.append(agent_jobs.run_job(built, _its_events()))
            except agent_jobs.JobRefused as exc:
                came.append(exc)
            finally:
                answered.set()

        assert agent_jobs.after_its_end(job, "the loader", _a_build) is True
        gate.set()
        assert registered.wait(10), "what waited for the Solve's end never registered its job"
        self._reset_that_lets_it_ask_once_it_listed_the_jobs(app, monkeypatch, go, answered)
        built = agent_jobs.get_job("a-build")
        if built is not None and built.thread is not None:
            built.thread.join(10)
        assert not ran.is_set(), f"a job registered before the reset ran once the reset listed the jobs: {came!r}"
        assert came and isinstance(came[0], agent_jobs.JobRefused) and came[0].status != 429, came
        assert agent_jobs.live_jobs() == [], agent_jobs.live_jobs()

    def test_a_reset_waits_for_a_build_that_registered_its_job_before_the_list_and_names_that_job_nowhere(
            self, app, monkeypatch):
        """Step 5.48, B4: what waited for a Solve's end, as the build of a
        pick waits, registers its job before a reset (``reset-db``) lists the
        jobs to stop, and asks to run it a moment after. That job never runs,
        so the reset does not name it as still running, and it returns only
        once the build ended. Main named the job in
        ``agent_jobs_still_running``, as it had no thread to wait for, and
        returned while the build still ran."""
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w16",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        registered, go, ended, came = threading.Event(), threading.Event(), threading.Event(), []

        def _its_events():
            yield ("done", {})

        def _a_build():
            try:
                built = agent_jobs.register_job(user_key="u", project_id="p", attachment_id="b",
                                                kind="solve-node", job_id="a-build")
                registered.set()
                go.wait(10)
                time.sleep(1.0)  # its holds checked, which takes a moment
                came.append(agent_jobs.run_job(built, _its_events()))
            except agent_jobs.JobRefused as exc:
                came.append(exc)
            finally:
                ended.set()

        waits = agent_jobs.after_its_end(job, "the loader", _a_build)
        assert waits is True
        gate.set()
        assert registered.wait(10), "what waited for the Solve's end never registered its job"
        answer, ended_at_its_return = self._a_reset(app, monkeypatch, go.set, at_its_return=ended.is_set)
        ended.wait(10)
        assert "solve-node a-build" not in answer["agent_jobs_still_running"], answer
        assert ended_at_its_return, "the reset returned while a build that registered its job before it still ran"
        assert came and isinstance(came[0], agent_jobs.JobRefused) and came[0].status == 503, came
        assert agent_jobs.live_jobs() == [], agent_jobs.live_jobs()

    @pytest.mark.parametrize("attachment, on_main", [("c", 429), ("a", 409)])
    def test_a_start_a_reset_outlived_is_refused_for_the_reset_before_a_full_bound_or_a_busy_agent(
            self, app, monkeypatch, attachment, on_main):
        """Step 5.48, B5: what waited for a Solve's end, as the build of a
        pick waits, asks to start a job once a reset (``reset-db``) listed
        the jobs to stop, while the user's Solves hold every place, one of
        them on the agent it asks for. Its check and its register are
        refused for the reset (503), never for want of a place (429) or for
        a busy agent (409), which a build waits out. Main answered 429 or
        409: the registry refused before the reset's check ran."""
        gates = [threading.Event() for _ in range(3)]
        awaited = agent_jobs.start_job(
            user_key="v", project_id="p", attachment_id="w", kind="solve-batch", job_id="w17",
            events=_gen([("a", {}), ("done", {})], gate=gates[0]),
        )
        for name, gate in (("a", gates[1]), ("b", gates[2])):
            agent_jobs.start_job(user_key="u", project_id="p", attachment_id=name, kind="solve-batch",
                                 job_id=f"held-{name}", events=_gen([("a", {}), ("done", {})], gate=gate))
        asked, go, answered, came = threading.Event(), threading.Event(), threading.Event(), []

        def _a_build():
            asked.set()
            go.wait(10)
            starts = (
                lambda: agent_jobs.check_can_start("u", "p", attachment),
                lambda: agent_jobs.register_job(user_key="u", project_id="p", attachment_id=attachment,
                                                kind="solve-node", job_id="a-build"),
            )
            try:
                for start in starts:
                    try:
                        start()
                        came.append(200)
                    except agent_jobs.JobRefused as exc:
                        came.append(exc.status)
            finally:
                answered.set()

        def _once_listed():
            go.set()
            answered.wait(10)
            for gate in gates:
                gate.set()

        try:
            waits = agent_jobs.after_its_end(awaited, "the loader", _a_build)
            assert waits is True
            gates[0].set()
            assert asked.wait(10), "what waited for the Solve's end never ran"
            self._a_reset(app, monkeypatch, _once_listed)
        finally:
            for gate in gates:
                gate.set()
        assert came == [503, 503], f"a start a reset outlived answered {came}; main answered {on_main}"

    @pytest.mark.parametrize("met", ["newer-solve", "no-place"])
    def test_a_pick_build_a_reset_outlived_writes_nothing_and_sets_no_wait(self, app, monkeypatch, met):
        """Step 5.48, B5: the build of a pick that waited for a Solve's end
        runs as a reset (``reset-db``) begins, and its start meets a newer
        Solve on the loader (``SOLVE_RUNNING``) or no place among the user's
        Solves (429). It writes nothing to the Finder's record and sets no
        new wait. Main told the Finder's card that the build waits, and set
        a wait under the count of resets before, which never runs."""
        from utk_curio.backend.app.agents.application import dataset_selection

        gates = [threading.Event() for _ in range(3)]
        awaited = agent_jobs.start_job(
            user_key="v", project_id="p", attachment_id="w", kind="solve-batch", job_id="w18",
            events=_gen([("a", {}), ("done", {})], gate=gates[0]),
        )
        running = [
            agent_jobs.start_job(user_key="u", project_id="p", attachment_id=name, kind="solve-batch",
                                 job_id=f"held-{name}", events=_gen([("a", {}), ("done", {})], gate=gate))
            for name, gate in (("a", gates[1]), ("b", gates[2]))
        ]
        met_with = (
            {"status": dataset_selection.SOLVE_RUNNING, "reason": dataset_selection.BUILT_ONCE_THE_SOLVE_ENDS}
            if met == "newer-solve" else {"status": "skipped", "reason": "no place", "httpStatus": 429}
        )
        building, go, ended, wrote, kept = threading.Event(), threading.Event(), threading.Event(), [], {}

        def _its_start(*_args, **_kwargs):
            building.set()
            go.wait(10)
            return dict(met_with)

        monkeypatch.setattr(dataset_selection, "_still_picked", lambda *_args: True)
        monkeypatch.setattr(dataset_selection, "_delegate_confirmed_fetch", _its_start)
        monkeypatch.setattr(dataset_selection, "_keep_what_comes_next", lambda *args: wrote.append(args[-1]))
        monkeypatch.setattr(dataset_selection, "_the_work_on", lambda *_args: running[0])
        built = dataset_selection._built_once_it_ends("u", "p", "the-finder", "the-loader", [], {"recordedAt": 1.0},
                                                      guest=False)

        def _the_build():
            try:
                built()
            finally:
                ended.set()

        def _once_listed():
            go.set()
            ended.wait(10)
            kept.update({job.job_id: sorted(job.waiting) for job in running})
            for gate in gates:
                gate.set()

        try:
            waits = agent_jobs.after_its_end(awaited, "the loader", _the_build)
            assert waits is True
            gates[0].set()
            assert building.wait(10), "the build never ran once its Solve ended"
            self._a_reset(app, monkeypatch, _once_listed)
        finally:
            for gate in gates:
                gate.set()
        assert wrote == [], f"a build a reset outlived wrote the Finder's record: {wrote}"
        assert kept == {"held-a": [], "held-b": []}, f"a build a reset outlived set new waits: {kept}"

    def test_a_reset_runs_no_job_a_request_registered_before_it_listed_the_jobs(self, app, monkeypatch):
        """Step 5.48, B7a: a request in flight, whose thread runs no wait,
        registers its job before a reset (``reset-db``) lists the jobs to
        stop, and asks to run it once the reset listed them. While a reset
        is under way no agent job starts: the start is refused (503), and
        none of its events run. Main ran it: it refused only a start a wait
        asked for."""
        registered, go, ran, answered, came = (threading.Event(), threading.Event(), threading.Event(),
                                               threading.Event(), [])

        def _its_events():
            ran.set()
            yield ("done", {})

        def _a_request():
            try:
                job = agent_jobs.register_job(user_key="u", project_id="p", attachment_id="b",
                                              kind="solve-node", job_id="a-request")
                registered.set()
                go.wait(10)
                came.append(agent_jobs.run_job(job, _its_events()))
            except agent_jobs.JobRefused as exc:
                came.append(exc)
            finally:
                answered.set()

        asking = threading.Thread(target=_a_request, name="a-request", daemon=True)
        asking.start()
        assert registered.wait(10), "the request never registered its job"
        self._reset_that_lets_it_ask_once_it_listed_the_jobs(app, monkeypatch, go, answered)
        asking.join(10)
        started = agent_jobs.get_job("a-request")
        if started is not None and started.thread is not None:
            started.thread.join(10)
        assert came and isinstance(came[0], agent_jobs.JobRefused) and came[0].status == 503, came
        assert str(came[0]) == agent_jobs.RESET_REFUSAL, came
        assert not ran.is_set(), "a job a request registered before the reset ran once the reset listed the jobs"
        assert agent_jobs.live_jobs() == [], agent_jobs.live_jobs()

    def test_a_reset_registers_no_job_a_request_asks_for_once_it_listed_the_jobs(self, app, monkeypatch):
        """Step 5.48, B7a: a request in flight, whose thread runs no wait,
        asks to register a job once a reset (``reset-db``) listed the jobs
        to stop. While a reset is under way no agent job starts: the
        register is refused (503), and no job is left live. Main registered
        it, a job the reset neither stopped nor waited for."""
        go, answered, came = threading.Event(), threading.Event(), []

        def _a_request():
            go.wait(10)
            try:
                came.append(agent_jobs.register_job(user_key="u", project_id="p", attachment_id="b",
                                                    kind="solve-node", job_id="a-request"))
            except agent_jobs.JobRefused as exc:
                came.append(exc)
            finally:
                answered.set()

        asking = threading.Thread(target=_a_request, name="a-request", daemon=True)
        asking.start()
        self._reset_that_lets_it_ask_once_it_listed_the_jobs(app, monkeypatch, go, answered)
        asking.join(10)
        assert came and isinstance(came[0], agent_jobs.JobRefused) and came[0].status == 503, came
        assert agent_jobs.live_jobs() == [], agent_jobs.live_jobs()

    def test_a_reset_returns_once_a_pick_build_whose_solve_ended_before_it_ended(self, app, monkeypatch):
        """Step 5.48, B7b: the Solve a pick's build waited for ends before a
        reset (``reset-db``), and the build still runs as the reset lists
        the jobs to stop. The reset returns only once the build ended, and
        nothing of it runs after: it leaves the Finder's record as it was.
        Main listed no such build and waited for none: it returned while the
        build ran, which then wrote the Finder's record."""
        from utk_curio.backend.app.agents.application import dataset_selection

        gate = threading.Event()
        awaited = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w19",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        building, go, ended, wrote = threading.Event(), threading.Event(), threading.Event(), []

        def _its_start(*_args, **_kwargs):
            building.set()
            go.wait(10)
            time.sleep(1.0)  # a build's start, which takes a moment
            return {"status": "skipped", "reason": "the build could not be started"}

        monkeypatch.setattr(dataset_selection, "_still_picked", lambda *_args: True)
        monkeypatch.setattr(dataset_selection, "_delegate_confirmed_fetch", _its_start)
        monkeypatch.setattr(dataset_selection, "_keep_what_comes_next", lambda *args: wrote.append(args[-1]))
        built = dataset_selection._built_once_it_ends("u", "p", "the-finder", "the-loader", [], {"recordedAt": 1.0},
                                                      guest=False)

        def _the_build():
            try:
                built()
            finally:
                ended.set()

        waits = agent_jobs.after_its_end(awaited, "the loader", _the_build)
        assert waits is True
        gate.set()
        assert building.wait(10), "the build never ran once its Solve ended"
        answer, ended_at_its_return = self._a_reset(app, monkeypatch, go.set, at_its_return=ended.is_set)
        ended.wait(10)
        assert ended_at_its_return, "the reset returned while a build whose Solve ended before it still ran"
        assert wrote == [], f"a build wrote the Finder's record once the reset began: {wrote}"
        assert answer["agent_jobs_still_running"] == [], answer

    def test_a_build_still_running_past_the_resets_bound_is_named_by_its_thread(self, app, monkeypatch):
        """Step 5.48: what waited for a Solve's end, as the build of a pick
        waits, still runs once a reset (``reset-db``) waited its bound for
        it. The reset names it by its thread in ``agent_jobs_still_running``
        and goes ahead. Main named nothing: it never waited for such a
        build."""
        from utk_curio.backend.app.testing import routes as testing_routes

        # raising=False: the bound is part of what this pins.
        monkeypatch.setattr(testing_routes, "RESET_WAIT_SECONDS", 0.5, raising=False)
        gate, building, release = threading.Event(), threading.Event(), threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="w20",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )

        def _a_build():
            building.set()
            release.wait(10)

        waits = agent_jobs.after_its_end(job, "the loader", _a_build)
        assert waits is True
        gate.set()
        assert building.wait(10), "what waited for the Solve's end never ran"
        try:
            answer = self._a_reset(app, monkeypatch, lambda: None)[0]
        finally:
            release.set()
        assert job.after_the_end is not None
        job.after_the_end.join(10)
        assert f"wait {job.after_the_end.name}" in answer["agent_jobs_still_running"], answer


class TestEachHostedGuestsJobsCountOnTheirOwn:
    """Step 5.44, item 7: hosted guests share one account. Each one's
    background jobs count on their own, as a signed-in user's do, and every
    guest's together count in one bound of theirs
    (``agent_jobs.MAX_ACTIVE_GUEST_JOBS``), which a refusal names in words
    that do not call them the guest's. Main counted them all as the
    account's: one visitor's two Solves refused every other visitor's."""

    @pytest.fixture(autouse=True)
    def _hosted(self, monkeypatch):
        from utk_curio.backend import config

        monkeypatch.setattr(config, "CURIO_NO_AUTH", False)

    @staticmethod
    def _start(visitor: str, name: str):
        from utk_curio.backend.app.common.user_storage import GUEST_KEY
        from utk_curio.backend.app.projects import visitor_copies

        with visitor_copies.serving(visitor):
            return agent_jobs.register_job(user_key=GUEST_KEY, project_id=f"copy-of-{visitor}",
                                           attachment_id=name, kind="solve-node", job_id=name)

    @staticmethod
    def _refusal(visitor: str, name: str):
        """What a start of a job *name* refuses the guest *visitor*, or None."""
        from utk_curio.backend.app.common.user_storage import GUEST_KEY
        from utk_curio.backend.app.projects import visitor_copies

        with visitor_copies.serving(visitor):
            try:
                agent_jobs.check_can_start(GUEST_KEY, f"copy-of-{visitor}", name)
            except agent_jobs.JobRefused as exc:
                return exc
        return None

    def test_one_guests_jobs_take_no_place_of_anothers(self):
        cap = agent_jobs.MAX_ACTIVE_JOBS_PER_USER
        for n in range(cap):
            self._start("sign-in-of-a", f"a{n}")
        refused = self._refusal("sign-in-of-b", "b0")
        assert refused is None, f"one hosted guest's {cap} jobs refused another's first: {refused}"
        self._start("sign-in-of-b", "b0")
        past = self._refusal("sign-in-of-a", f"a{cap}")
        assert isinstance(past, agent_jobs.JobRefused) and past.status == 429, past

    def test_every_guests_jobs_together_count_in_the_guests_bound(self, monkeypatch):
        monkeypatch.setattr(agent_jobs, "MAX_ACTIVE_GUEST_JOBS", 2, raising=False)
        self._start("sign-in-of-a", "a0")
        self._start("sign-in-of-b", "b0")
        past = self._refusal("sign-in-of-c", "c0")
        assert isinstance(past, agent_jobs.JobRefused) and past.status == 429, past
        assert "guests" in str(past) and "your" not in str(past), str(past)
        try:
            agent_jobs.check_can_start("4242", "a-signed-in-users-dataflow", "a-signed-in-users-job")
            users = None
        except agent_jobs.JobRefused as exc:
            users = exc
        assert users is None, f"a signed-in user's job counted in the guests' bound: {users}"

    def test_a_guests_try_counts_with_its_solves_in_its_own_places_and_in_the_guests_bound(self, monkeypatch):
        """An agent's try of other values (``holding_a_try``, ``dataflow.try``)
        counts as a Solve does, for whom ``counted_as`` names: one guest's
        Solve and try fill that guest's places, and another guest's try takes
        none of them; every guest's tries and Solves together count in the
        guests' bound."""
        from utk_curio.backend.app.common.user_storage import GUEST_KEY
        from utk_curio.backend.app.projects import visitor_copies

        assert agent_jobs.MAX_ACTIVE_JOBS_PER_USER == 2
        self._start("sign-in-of-a", "a0")
        with visitor_copies.serving("sign-in-of-a"), \
                agent_jobs.holding_a_try(GUEST_KEY, "copy-of-sign-in-of-a", "evaluator-of-a"):
            a_full = self._refusal("sign-in-of-a", "a1")
            with visitor_copies.serving("sign-in-of-b"), \
                    agent_jobs.holding_a_try(GUEST_KEY, "copy-of-sign-in-of-b", "evaluator-of-b"):
                b_next = self._refusal("sign-in-of-b", "b0")
        assert isinstance(a_full, agent_jobs.JobRefused) and a_full.status == 429, a_full
        assert b_next is None, f"one hosted guest's Solve and try refused another's: {b_next}"
        assert self._refusal("sign-in-of-a", "a1") is None, "a try held its place past its end"

        # The guests hold a0 and b0 between them, the most at once.
        monkeypatch.setattr(agent_jobs, "MAX_ACTIVE_GUEST_JOBS", 2, raising=False)
        self._start("sign-in-of-b", "b0")
        with visitor_copies.serving("sign-in-of-b"):
            try:
                with agent_jobs.holding_a_try(GUEST_KEY, "copy-of-sign-in-of-b", "evaluator-of-b"):
                    ran = True
            except agent_jobs.JobRefused as exc:
                ran, past = False, exc
        assert not ran and past.status == 429 and past.group == agent_jobs.GUESTS, past


class TestALookForAPlace:
    """Step 5.44, item 6: a build that waits for a place in a start of several
    backend processes looks for one every ``PLACE_LOOK_S``
    (``agent_jobs.after_a_place``)."""

    def test_a_look_that_fails_looks_again(self, monkeypatch):
        """The review of step 5.44: a look fails once, as reading the places'
        file can on a full disk or with no file left to open; the next look
        finds a place, and what waits for it runs. The look ended at the
        failure, and what waited for a place never ran."""
        monkeypatch.setattr(agent_jobs, "PLACE_LOOK_S", 0.01)
        looks: list = []

        def _check(user_key, project_id, attachment_id):
            looks.append(attachment_id)
            if len(looks) == 1:
                raise OSError(24, "Too many open files")

        monkeypatch.setattr(agent_jobs, "check_can_start", _check)
        ran = threading.Event()
        agent_jobs.after_a_place("4242", "p", "a-builder", ran.set, until=time.monotonic() + 60,
                                 stop=threading.Event())
        assert ran.wait(10), f"what waited for a place never ran after {len(looks)} look(s)"
        assert len(looks) >= 2, looks


class TestReconcileBuilderSession:
    def test_solving_without_a_live_execution_becomes_interrupted(self):
        session = {"phase": "solving", "solveExecutionId": "dead", "solvingSince": 1.0,
                   "cancelRequested": True, "nodeRuns": {"n1": "pending", "n2": "solved"}}
        assert agent_jobs.reconcile_builder_session(session, now=42.0) is True
        assert session["phase"] == "interrupted"
        assert session["interruptedExecutionId"] == "dead"
        assert session["interruptedAt"] == 42.0
        assert "solveExecutionId" not in session and "solvingSince" not in session
        assert "cancelRequested" not in session
        assert session["nodeRuns"] == {"n1": "pending", "n2": "solved"}  # untouched: Retry targets pending

    def test_live_execution_is_left_alone(self):
        gate = threading.Event()
        job = agent_jobs.start_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="live",
            events=_gen([("a", {}), ("done", {})], gate=gate),
        )
        session = {"phase": "solving", "solveExecutionId": "live"}
        assert agent_jobs.reconcile_builder_session(session) is False
        assert session["phase"] == "solving"
        gate.set()
        job.thread.join(timeout=5)

    def test_other_phases_and_shapes_are_untouched(self):
        for session in ({"phase": "ready"}, {"phase": "applied", "solveExecutionId": "x"}, {}, None):
            assert agent_jobs.reconcile_builder_session(session) is False

    def test_an_execution_registered_before_its_job_runs_is_left_alone(self):
        # The Solve's request registers its job, writes the session, and only
        # then runs the job; a read in between finds the execution live.
        job = agent_jobs.register_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="starting",
        )
        session = {"phase": "solving", "solveExecutionId": "starting", "solvingSince": 1.0}
        assert agent_jobs.reconcile_builder_session(session) is False
        assert session == {"phase": "solving", "solveExecutionId": "starting", "solvingSince": 1.0}
        agent_jobs.run_job(job, _gen([("done", {})]))
        job.thread.join(timeout=5)
        assert job.status == "done"


class TestAJobRegisteredBeforeItRuns:
    def test_it_holds_its_attachment_from_its_registration_until_its_events_end(self):
        gate = threading.Event()
        job = agent_jobs.register_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="r1",
        )
        assert job.thread is None and agent_jobs.is_live("r1")
        assert agent_jobs.live_job("u", "p", "a") is job
        with pytest.raises(agent_jobs.JobRefused) as busy:
            agent_jobs.check_can_start("u", "p", "a")
        assert busy.value.status == 409
        assert agent_jobs.run_job(job, _gen([("a", {}), ("done", {})], gate=gate)) is job
        gate.set()
        job.thread.join(timeout=5)
        assert job.status == "done"
        assert list(agent_jobs.subscribe(job)) == [("a", {}), ("done", {})]
        agent_jobs.check_can_start("u", "p", "a")  # its end frees the slot

    def test_one_whose_caller_fails_before_it_runs_ends_with_the_error_and_frees_its_attachment(self):
        key = "sk-job-secret-0123456789"
        job = agent_jobs.register_job(
            user_key="u", project_id="p", attachment_id="a", kind="solve-batch", job_id="r2",
            redact_values={"llm-api-key": key},
        )
        agent_jobs.fail_job(job, f"the Solve did not start: 401 for key {key}")
        assert job.status == "error" and job.finished_at is not None
        assert not agent_jobs.is_live("r2") and agent_jobs.live_job("u", "p", "a") is None
        events = list(agent_jobs.subscribe(job))
        assert len(events) == 1
        kind, message = events[0]
        assert kind == "error" and message.startswith("the Solve did not start: 401 for key")
        assert key not in message
        agent_jobs.check_can_start("u", "p", "a")  # nothing holds the attachment


class TestAStartAHoldRefuses:
    """The review of #1707: a Solve's start claims its job, then finds work on
    the plan that holds it back (``node_work.claimed``), and takes its job
    back."""

    def test_it_is_refused_in_the_holds_words_when_its_jobs_place_cannot_be_given_back(self, monkeypatch):
        """Giving the job's place back fails, as a full disk fails it. The
        start is refused all the same, in the hold's words (409), and its job
        is taken back once. Main took it back a second time, and the start
        answered 500."""
        import contextlib

        from utk_curio.backend.app.agents.application.errors import AgentServiceError
        from utk_curio.backend.app.agents.application.solve import node_work

        monkeypatch.setattr(node_work, "held_back", lambda *args, **kwargs: node_work.BATCH_RUNNING)
        monkeypatch.setattr(node_work.agents_spec_reads, "_live_spec_or_404", lambda *args, **kwargs: {})
        monkeypatch.setattr(node_work.projects_storage, "spec_write_lock",
                            lambda *args, **kwargs: contextlib.nullcontext())
        release, taken_back = agent_jobs.release_job, []

        def _taken_back(job):
            taken_back.append(job.job_id)
            release(job)

        monkeypatch.setattr(agent_jobs, "release_job", _taken_back)

        class _APlaceThatCannotBeGivenBack:
            def release(self):
                raise OSError(28, "No space left on device")

        def _claim():
            job = agent_jobs.register_job(user_key="u", project_id="p", attachment_id="a", kind="solve-node",
                                          job_id="c1")
            job.place = _APlaceThatCannotBeGivenBack()
            return job

        try:
            node_work.claimed(node_work.NODE, "u", "p", "a", node_id="n1", claim=_claim)
            raised = None
        except Exception as exc:  # the test asserts on what it was
            raised = exc
        assert isinstance(raised, AgentServiceError) and raised.status == 409, (
            f"the start was not refused in the hold's words: {raised!r}"
        )
        assert str(raised) == node_work.BATCH_RUNNING, str(raised)
        assert taken_back == ["c1"], f"the job was taken back {len(taken_back)} times"
        assert not agent_jobs.is_live("c1")


class TestTheWordsOfARefusalPastABound:
    """The review of #1707: a start past a bound is refused in the words the
    guide gives what runs there, Solves and an Evaluator's tries in the
    background (AGENT-CATALOG's Solve), for a person's own and for every
    hosted guest's together. Main said background jobs."""

    def test_a_persons_own(self):
        cap = agent_jobs.MAX_ACTIVE_JOBS_PER_USER
        for n in range(cap):
            agent_jobs.register_job(user_key="u", project_id="p", attachment_id=f"a{n}", kind="solve-node",
                                    job_id=f"own-{n}")
        try:
            agent_jobs.register_job(user_key="u", project_id="p", attachment_id="past", kind="solve-node",
                                    job_id="own-past")
            refused = None
        except agent_jobs.JobRefused as exc:
            refused = exc
        assert refused is not None and refused.status == 429, refused
        assert str(refused) == (
            f"at most {cap} of your Solves and tries in the background may run at once; wait for one to end"
        ), str(refused)

    def test_every_hosted_guests_together(self, monkeypatch):
        from utk_curio.backend import config
        from utk_curio.backend.app.common.user_storage import GUEST_KEY
        from utk_curio.backend.app.projects import visitor_copies

        monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
        monkeypatch.setattr(agent_jobs, "MAX_ACTIVE_GUEST_JOBS", 2, raising=False)
        for visitor in ("sign-in-of-a", "sign-in-of-b"):
            with visitor_copies.serving(visitor):
                agent_jobs.register_job(user_key=GUEST_KEY, project_id=f"copy-of-{visitor}",
                                        attachment_id=f"agent-of-{visitor}", kind="solve-node",
                                        job_id=f"guests-{visitor}")
        try:
            with visitor_copies.serving("sign-in-of-c"):
                agent_jobs.register_job(user_key=GUEST_KEY, project_id="copy-of-sign-in-of-c",
                                        attachment_id="agent-of-sign-in-of-c", kind="solve-node",
                                        job_id="guests-past")
            refused = None
        except agent_jobs.JobRefused as exc:
            refused = exc
        assert refused is not None and refused.status == 429, refused
        assert str(refused) == (
            "this Curio's guests may run at most 2 Solves and tries in the background at once; wait for one to end"
        ), str(refused)


class TestRedaction:
    def test_a_failure_neither_publishes_nor_logs_the_key(self, caplog):
        import logging

        key = "sk-job-secret-0123456789"

        def _events():
            yield ("started", {})
            raise RuntimeError(f"401 from the provider for key {key}")

        caplog.set_level(logging.ERROR)
        job = agent_jobs.start_job(
            user_key="u-redact", project_id="p", attachment_id="a-redact", kind="solve-batch",
            job_id="e-redact", events=_events(), redact_values={"llm-api-key": key},
        )
        job.thread.join(timeout=5)
        events = list(agent_jobs.subscribe(job))
        kind, message = events[-1]
        assert kind == "error" and "401 from the provider" in message
        assert key not in repr(events)
        assert key not in caplog.text
        assert key not in repr(job)

    def test_a_failure_holds_the_key_in_no_form_the_redactor_reads(self):
        """What a failure says is kept by the one redactor's rule for a kept
        text (``redaction.redact_text``): a key a URL escaped twice, which
        none of its written forms matches, is not kept either, whether the
        job's events raised or its caller failed it."""
        from urllib.parse import quote

        from utk_curio.common import redaction

        key = "sk-job-secret+0123456789"
        twice = quote(quote(key, safe=""), safe="")

        def _events():
            yield ("started", {})
            raise RuntimeError(f"401 from the provider for next={twice}")

        raised = agent_jobs.start_job(
            user_key="u-twice", project_id="p", attachment_id="a-twice", kind="solve-batch",
            job_id="e-twice", events=_events(), redact_values={"llm-api-key": key},
        )
        raised.thread.join(timeout=5)
        failed = agent_jobs.register_job(
            user_key="u-twice", project_id="p", attachment_id="b-twice", kind="solve-batch", job_id="f-twice",
            redact_values={"llm-api-key": key},
        )
        agent_jobs.fail_job(failed, f"the Solve did not start: 401 for next={twice}")
        for job in (raised, failed):
            kind, message = list(agent_jobs.subscribe(job))[-1]
            assert kind == "error" and not redaction.holds(message, [key]), message

    def test_a_failure_cut_short_never_ends_on_a_short_key(self):
        """A failure's text is cut to its bound after its keys are taken
        out. A cut that ends a longer word right after a short key, which
        the word held only as a part of it, leaves no key standing whole at
        the end of what is kept."""
        from utk_curio.backend.app.common.job_registry import FAILURE_TEXT_CHARS, failure_text
        from utk_curio.common import redaction

        key = "k3y4"
        text = "A" * (FAILURE_TEXT_CHARS - len(key) - 1) + f" {key}zzzz"
        kept = failure_text(text, {"llm-api-key": key})
        assert len(kept) <= FAILURE_TEXT_CHARS and not redaction.holds(kept, [key]), kept[-40:]

    @pytest.mark.parametrize("form", ["whole", "escaped", "url", "long"])
    def test_a_failure_cut_short_with_no_key_to_take_out_makes_none(self, form):
        """A failure's text cut to its bound, with no key of the job to take
        out, holds no short key standing whole where it ends, in any form the
        redactor reads, and no part of a long one."""
        from utk_curio.backend.app.common.job_registry import FAILURE_TEXT_CHARS, failure_text
        from utk_curio.backend.tests._support.short_keys import LONG, PLAIN_SHORT, at_the_cut, holds_a_part
        from utk_curio.common import redaction

        kept = failure_text(at_the_cut(form, 900, FAILURE_TEXT_CHARS), None)
        assert kept and len(kept) <= FAILURE_TEXT_CHARS, kept
        assert not redaction.holds(kept, [PLAIN_SHORT]), kept[-40:]
        assert not holds_a_part(kept, LONG), kept[-40:]

    def test_a_failure_with_no_white_space_is_still_said(self):
        """A guard, which passes on main: a failure that no white space cuts
        within its bound is still said, never kept empty."""
        from utk_curio.backend.app.common.job_registry import FAILURE_TEXT_CHARS, failure_text

        kept = failure_text("x" * 900, None)
        assert kept.strip() and len(kept) <= FAILURE_TEXT_CHARS, kept

    def test_a_failures_logged_traceback_holds_the_key_in_no_form_the_redactor_reads(self, caplog):
        """The traceback the registry logs of a job that raised is kept by
        the rule a kept text is: a key a URL escaped twice, or one under 8
        characters where it stands whole, is in no form the redactor reads."""
        import logging
        from urllib.parse import quote

        from utk_curio.common import redaction

        key = "sk-job-secret+0123456789"
        short = "k3y4"
        twice = quote(quote(key, safe=""), safe="")

        def _events():
            yield ("started", {})
            raise RuntimeError(f"401 from the provider for next={twice} and token {short}")

        caplog.set_level(logging.ERROR)
        job = agent_jobs.start_job(
            user_key="u-logged", project_id="p", attachment_id="a-logged", kind="solve-batch",
            job_id="e-logged", events=_events(), redact_values={"llm-api-key": key, "token": short},
        )
        job.thread.join(timeout=5)
        logged = "\n".join(record.getMessage() for record in caplog.records)
        assert "e-logged" in logged and "failed" in logged, logged
        assert not redaction.holds(logged, [key, short]), logged[-400:]

    def test_a_failures_logged_traceback_keeps_what_holds_no_key(self, caplog):
        import logging

        def _events():
            yield ("started", {})
            raise RuntimeError("the provider answered 503")

        caplog.set_level(logging.ERROR)
        job = agent_jobs.start_job(
            user_key="u-kept", project_id="p", attachment_id="a-kept", kind="solve-batch",
            job_id="e-kept", events=_events(), redact_values={"llm-api-key": "sk-job-secret-0123456789"},
        )
        job.thread.join(timeout=5)
        logged = "\n".join(record.getMessage() for record in caplog.records)
        assert "Traceback (most recent call last)" in logged, logged
        assert "RuntimeError: the provider answered 503" in logged, logged

    def test_what_follows_a_jobs_end_is_logged_without_its_keys(self, caplog):
        """A failure of what follows a job's end, such as the start of the
        next job of its key, is logged with the job's keys taken out."""
        import logging

        from utk_curio.backend.app.common.job_registry import JobRegistry
        from utk_curio.common import redaction

        key = "sk-job-secret-0123456789"
        registry = JobRegistry(name="after", kinds=("work",), max_active_per_user=None, finished_ttl_seconds=60,
                               max_events=10, busy_message="busy", cap_message="")

        def _after(job):
            raise RuntimeError(f"the next job could not start with {key}")

        caplog.set_level(logging.ERROR)
        job = registry.start(user_key="u", project_id="p", key="k", kind="work", job_id="after-1",
                             events=iter([("done", {})]), redact_values={"llm-api-key": key}, on_finish=_after)
        job.thread.join(timeout=5)
        logged = "\n".join(record.getMessage() for record in caplog.records)
        assert "what follows its end failed" in logged, logged
        assert not redaction.holds(logged, [key]), logged[-400:]

    def test_a_failure_keeps_the_words_of_a_placeholder_key(self):
        """A run on a keyless server's placeholder key, such as ``none``:
        what its failure says keeps the word."""

        def _events():
            yield ("started", {})
            raise RuntimeError("none of the nodes could run")

        job = agent_jobs.start_job(
            user_key="u-none", project_id="p", attachment_id="a-none", kind="solve-batch",
            job_id="e-none", events=_events(), redact_values={"llm-api-key": "none"},
        )
        job.thread.join(timeout=5)
        kind, message = list(agent_jobs.subscribe(job))[-1]
        assert (kind, message) == ("error", "the Solve stopped on an error: none of the nodes could run")

    def test_a_chat_turn_that_raises_says_in_plain_words_that_it_stopped_on_an_error(self):
        """Step 5.48: a chat turn whose events raise ends with an error that
        says, in plain words, that the turn stopped on an error, then what
        it raised."""

        def _events():
            yield ("started", {})
            raise RuntimeError("the model answered nothing")

        job = agent_jobs.start_turn(
            user_key="u-turn", project_id="p", attachment_id="a-turn", job_id="t-turn", events=_events(),
        )
        job.thread.join(timeout=5)
        kind, message = list(agent_jobs.subscribe(job))[-1]
        assert (kind, message) == ("error", "the turn stopped on an error: the model answered nothing")
