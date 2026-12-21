"""Step 5.44 of the agent chat plan: the cases #1705's review left of a pick
made while work runs on its loader.

#1705 builds a pick made while a Solve of the whole plan runs once that Solve
ends, and a build refused a place among the user's background jobs then waits
for one. Its review left these cases, each named by its item:

1. a job that ends between the build's refused start and its look at the
   user's jobs, or as the build lists them, leaves a place free, and the
   build starts; a build refused again and again while a place is free says,
   in the end, that it could not start;
2. a Solve that ends before the pick told the card what comes of it leaves
   the card saying the builder writes the loader;
3. a build that starts again and meets a newer Solve says nothing after it
   waits for that Solve (a guard, green on main: its mutant takes the return
   out);
4. a build that waited for a place and meets a newer Solve says it waits for
   that Solve;
5. a second pick while the Solve runs is the one its card follows;
7. a hosted guest's build that waits for the bound every guest's jobs count
   in says so, not that it waits for "your" jobs;
8. a Solve whose plan does not hold the loader does not hold its pick back;
9. Solve this node running on the loader holds the pick back until it ends;
10. a Solve builds no inputs for a node that its verified rounds do not take;

and the review's nit: the builds of two dataflows' loaders of one id each
wait for a place (a guard, green on main: its mutant leaves the dataflow out of
the key a build waits by).

The review of #1707 added: a job that ends as the build sets its wait for its
end leaves the build a place (a guard, green on main: its mutant looks for a
place before the waits are set), and a build whose look for a place fails
says it could not start.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import threading
import uuid

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_a_loader_loads_every_pick import (
    _a_job_until,
    _a_pick_of,
    _offered,
    _picks,
    _reads_each,
)
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import DFB, _Harness, _the_loader_holds

#: What the card of the loader's Finder says comes of a pick (``next``): the
#: builder writes the loader, its build waits for the running Solve, or for
#: one of the user's Solves and tries in the background.
WRITING = "Its Node Builder is writing the loader from this source."
ONCE_THE_SOLVE_ENDS = "The loader is built from this source once the running Solve ends."
ONCE_A_JOB_ENDS = "The loader is built from this source once one of your Solves and tries in the background ends."
#: A refusal of a place among the user's Solves and tries in the background,
#: in the registry's words.
AT_THE_CAP = (f"at most {agent_jobs.MAX_ACTIVE_JOBS_PER_USER} of your Solves and tries in the background may run "
              "at once; wait for one to end")


def _ready(client, user_and_token, monkeypatch):
    """The harness's dataflow, solved once, so its loader waited for a pick;
    the first of two datasets picked, with no build, and the loader's code
    loading it. The datasets, in the order offered."""
    user, token = user_and_token
    picked, offer = _offered(user, 2)
    h = _Harness(client, user, token, monkeypatch, discover_replies=[offer], dl_replies=[_reads_each(picked)])
    h.solve()
    _picks(h, picked[:1], monkeypatch)
    _the_loader_holds(h, content=_reads_each(picked[:1]))
    return h, picked


def _a_job_of(h, request, attachment_id: str, kind: str):
    """A job of the user's of *kind* on the agent *attachment_id* of the
    dataflow, which runs until the event it answers with is set, at the
    test's end at the latest: ``(job, event)``. On the plan's agent
    (``h.att``), whose plan holds the loader, a ``solve-batch`` job is a
    Solve of the whole plan."""
    free = threading.Event()
    request.addfinalizer(free.set)
    job = agent_jobs.start_job(
        user_key=h.ukey, project_id=h.pid, attachment_id=attachment_id, kind=kind,
        job_id=uuid.uuid4().hex, events=_a_job_until(free),
    )
    return job, free


def _ends(job, free: threading.Event) -> None:
    """*job* ends, and this returns once whoever follows it heard its end,
    which comes after what waited for its end ran."""
    followed = agent_jobs.subscribe(job)
    next(followed)
    free.set()
    list(followed)


def _said(h) -> str | None:
    """What the card of the loader's Finder says comes of its pick (``next``)."""
    return (dr.source_record(h.spec(), h.load) or {}).get("next")


def _built(h):
    """The latest job of the loader's Node Builder, followed to its end, or
    None when none started."""
    job = agent_jobs.latest_job(h.ukey, h.pid, h.node_builder_attachment_id())
    if job is not None:
        list(agent_jobs.subscribe(job))
    return job


def _delegated(answer: dict) -> str | None:
    """What a pick's answer says came of its build (``delegated``'s status)."""
    return ((answer.get("body") or {}).get("delegated") or {}).get("status")


def _a_plan_of(h, attachment_id: str, node_ids: dict) -> None:
    """The agent *attachment_id* holds a plan of its own, whose ledger names
    *node_ids* (``{ref: node id}``, ``builderSession.nodeIds``), as a plan
    it made and landed would, written under the dataflow's spec lock."""
    with projects_storage.spec_write_lock(h.ukey, h.pid):
        spec = dataflow_docs.live(h.ukey, h.pid)
        record = attachments.get_attachment(spec, attachment_id)
        record["builderSession"] = {**dict(record.get("builderSession") or {}), "nodeIds": dict(node_ids)}
        dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.person(h.ukey, "edit"))


class TestAPickWhileWorkRunsOnItsLoader:
    """A pick made while a Solve runs on its loader is built once that Solve
    ends, as a pick outside a Solve is built at once."""

    def test_a_job_that_ends_as_the_build_is_refused_leaves_it_a_place(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 1: once the Solve ends, the loader's build is refused a place,
        held by another job of the user's, which ends right after the
        refusal, before the build looks for the user's jobs to wait for. A
        place is free then, and the build starts. Main found no job of the
        user's to wait for, and said the build could not start."""
        h, picked = _ready(client, user_and_token, monkeypatch)
        builder = h.node_builder_attachment_id()
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        other, other_free = _a_job_of(h, request, "another-job-of-theirs", "solve-node")
        check = agent_jobs.check_can_start
        refused: list = []

        def _refused_as_the_other_ends(user_key, project_id, attachment_id):
            if attachment_id == builder and not refused:
                refused.append(attachment_id)
                _ends(other, other_free)
                raise agent_jobs.JobRefused(AT_THE_CAP, 429)
            check(user_key, project_id, attachment_id)

        monkeypatch.setattr(agent_jobs, "check_can_start", _refused_as_the_other_ends)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        _ends(solve, solve_free)
        assert refused, "the build was never refused a place"
        job = _built(h)
        assert job is not None, f"nothing built the loader though a place was free: {_said(h)!r}"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_job_that_ends_as_the_build_is_refused_leaves_it_a_place_beside_another(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 1, with two other jobs of the user's holding every place the
        Solve leaves (the cap is three here): the first of them ends right
        after the build's refusal. The build starts at once, while the second
        runs on. Main waited for the second, as though no place were free."""
        h, picked = _ready(client, user_and_token, monkeypatch)
        builder = h.node_builder_attachment_id()
        monkeypatch.setattr(agent_jobs._REGISTRY, "max_active_per_user", 3)
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        first, first_free = _a_job_of(h, request, "a-job-that-ends-first", "solve-node")
        second = _a_job_of(h, request, "a-job-that-runs-on", "solve-node")[0]
        check = agent_jobs.check_can_start
        refused: list = []

        def _refused_as_the_first_ends(user_key, project_id, attachment_id):
            if attachment_id == builder and not refused:
                refused.append(attachment_id)
                _ends(first, first_free)
                raise agent_jobs.JobRefused(
                    "at most 3 of your Solves and tries in the background may run at once; wait for one to end", 429,
                )
            check(user_key, project_id, attachment_id)

        monkeypatch.setattr(agent_jobs, "check_can_start", _refused_as_the_first_ends)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        _ends(solve, solve_free)
        assert refused, "the build was never refused a place"
        job = _built(h)
        assert job is not None, f"the build waited though a place was free: {_said(h)!r}"
        assert second.live, "the second job ended before the build started"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)

    def test_a_job_that_ends_as_the_build_lists_the_jobs_to_wait_for_leaves_it_a_place(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 1, the review of step 5.44: once the Solve ends, every place is
        held while another job of the user's runs, so the loader's build is
        refused one. That job ends as the build lists the jobs to wait for,
        before it waits for its end, which is over by then. The build looks for
        a place once its waits are set, finds one, and starts. With no look
        then, it waited for an end that had come and gone, and nothing built
        the loader."""
        h, picked = _ready(client, user_and_token, monkeypatch)
        builder = h.node_builder_attachment_id()
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        other, other_free = _a_job_of(h, request, "another-job-of-theirs", "solve-node")
        check = agent_jobs.check_can_start
        holding = agent_jobs.live_jobs_holding
        listed: list = []

        def _no_place_while_the_other_runs(user_key, project_id, attachment_id):
            if attachment_id == builder and other.live:
                raise agent_jobs.JobRefused(AT_THE_CAP, 429)
            check(user_key, project_id, attachment_id)

        def _listed_as_the_other_ends(*args, **kwargs):
            jobs = holding(*args, **kwargs)
            if not listed:
                listed.append(list(jobs))
                _ends(other, other_free)
            return jobs

        monkeypatch.setattr(agent_jobs, "check_can_start", _no_place_while_the_other_runs)
        monkeypatch.setattr(agent_jobs, "live_jobs_holding", _listed_as_the_other_ends)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        _ends(solve, solve_free)
        assert listed and other in listed[0], f"the build never listed the job that held the place: {listed}"
        job = _built(h)
        assert job is not None, f"nothing built the loader though a place was free: {_said(h)!r}"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_job_that_ends_as_the_build_waits_for_its_end_leaves_it_a_place(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """The review of #1707, a guard, green on main: once the Solve ends,
        every place is held while another job of the user's runs, so the
        loader's build is refused one. That job ends as the build sets its
        wait for its end, which then keeps nothing. The build's look for a
        place comes once its waits are set, finds one, and starts. Its mutant
        looks before the waits are set, finds no place, and nothing builds
        the loader."""
        h, picked = _ready(client, user_and_token, monkeypatch)
        builder = h.node_builder_attachment_id()
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        other, other_free = _a_job_of(h, request, "another-job-of-theirs", "solve-node")
        check = agent_jobs.check_can_start
        wait = agent_jobs.after_its_end
        waited: list = []

        def _no_place_while_the_other_runs(user_key, project_id, attachment_id):
            if attachment_id == builder and other.live:
                raise agent_jobs.JobRefused(AT_THE_CAP, 429)
            check(user_key, project_id, attachment_id)

        def _it_ends_as_its_wait_is_set(job, key, then):
            if job is other and not waited:
                waited.append(key)
                _ends(other, other_free)
            return wait(job, key, then)

        monkeypatch.setattr(agent_jobs, "check_can_start", _no_place_while_the_other_runs)
        monkeypatch.setattr(agent_jobs, "after_its_end", _it_ends_as_its_wait_is_set)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        _ends(solve, solve_free)
        assert waited, "the build never waited for the job that held the place"
        job = _built(h)
        assert job is not None, f"nothing built the loader though a place was free: {_said(h)!r}"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_build_refused_again_and_again_while_a_place_is_free_says_it_could_not_start(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 1's bound: once the Solve ends, a place among the user's
        background jobs is free each time the loader's build looks, and its
        start is refused one each time, as a start in another backend process
        can take the place first. It starts again a few times, then says it
        could not start, and why. Main started it once."""
        from utk_curio.backend.app.agents.application.errors import AgentServiceError
        from utk_curio.backend.app.agents.application.solve import node_solve

        h, picked = _ready(client, user_and_token, monkeypatch)
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        starts: list = []

        def _refused_a_place(*args, **kwargs):
            starts.append(kwargs.get("node_id"))
            raise AgentServiceError(AT_THE_CAP, 429)

        monkeypatch.setattr(node_solve, "solve_node_stream", _refused_a_place)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        _ends(solve, solve_free)
        assert 1 < len(starts) <= 10, f"the build started {len(starts)} time(s) while a place was free"
        assert _said(h) == f"The loader's build could not start: {AT_THE_CAP}.", _said(h)

    def test_a_build_whose_look_for_a_place_fails_says_it_could_not_start(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """The review of #1707: once the Solve ends, the loader's build is
        refused a place, and its look for one fails, as reading the places'
        file can in a start of several backend processes, on a full disk or
        with no file left to open. The card says the build could not start,
        and why. Main ended the build there, and the card still said the
        loader is built once the running Solve ends."""
        from utk_curio.backend.app.agents.application.errors import AgentServiceError
        from utk_curio.backend.app.agents.application.solve import node_solve

        h, picked = _ready(client, user_and_token, monkeypatch)
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        assert _said(h) == ONCE_THE_SOLVE_ENDS, _said(h)
        starts: list = []

        def _refused_a_place(*args, **kwargs):
            starts.append(kwargs.get("node_id"))
            raise AgentServiceError(AT_THE_CAP, 429)

        def _the_look_fails(*args, **kwargs):
            raise OSError(24, "Too many open files")

        monkeypatch.setattr(node_solve, "solve_node_stream", _refused_a_place)
        monkeypatch.setattr(agent_jobs, "check_can_start", _the_look_fails)
        _ends(solve, solve_free)
        assert starts, "the build never started once the Solve ended"
        assert _said(h) == f"The loader's build could not start: {AT_THE_CAP}.", _said(h)

    def test_a_solve_that_ends_as_the_pick_is_decided_leaves_the_card_saying_the_loader_is_written(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 2: the pick finds a Solve running on its loader, which ends
        before the card is told what comes of the pick. The loader is built,
        and the card says its builder writes it. Main's pick had the build
        wait for the Solve's end before it told the card, so the build wrote
        the card first, and the pick then told it the loader is built once the
        running Solve ends, while the builder wrote it."""
        from utk_curio.backend.app.agents.application import dataset_selection

        h, picked = _ready(client, user_and_token, monkeypatch)
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        decide = dataset_selection._what_comes_next

        def _the_solve_ends_as_it_is_decided(user_key, rows, state, delegated, waiting_plan):
            if (delegated or {}).get("status") == "session-running" and solve.live:
                _ends(solve, solve_free)
            return decide(user_key, rows, state, delegated, waiting_plan)

        monkeypatch.setattr(dataset_selection, "_what_comes_next", _the_solve_ends_as_it_is_decided)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        assert not solve.live, "the Solve never ended"
        job = _built(h)
        assert job is not None, "nothing built the loader once the Solve ended"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_build_that_meets_a_newer_solve_says_nothing_once_it_waits_for_it(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 3, a guard, green on main, whose mutant takes the early return
        out: the Solve ends, and a newer one has started on the plan by the
        time the loader's build starts, so the build waits for that one too.
        The newer Solve ends, and the build that waited for it writes the
        card, before the build that met it returns. The card says the builder
        writes the loader; with no return the build that met the newer Solve
        said after it that the loader is built once the running Solve ends."""
        h, picked = _ready(client, user_and_token, monkeypatch)
        first, first_free = _a_job_of(h, request, h.att, "solve-batch")
        newer: dict = {}

        def _a_newer_solve_starts():
            newer["job"], newer["free"] = _a_job_of(h, request, h.att, "solve-batch")

        kept = agent_jobs.after_its_end(first, "a newer Solve starts", _a_newer_solve_starts)
        assert kept is True, "the first Solve ended before the test began"
        wait = agent_jobs.after_its_end

        def _it_ends_once_the_build_waits_for_it(job, key, then):
            kept = wait(job, key, then)
            if job is newer.get("job") and job.live:
                _ends(job, newer["free"])
            return kept

        monkeypatch.setattr(agent_jobs, "after_its_end", _it_ends_once_the_build_waits_for_it)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        _ends(first, first_free)
        assert "job" in newer, "the newer Solve never started"
        assert not newer["job"].live, "the build never waited for the newer Solve"
        job = _built(h)
        assert job is not None, "nothing built the loader once the newer Solve ended"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_build_that_waited_for_a_place_and_meets_a_newer_solve_says_it_waits_for_the_solve(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 4: once the Solve ends, another job of the user's holds every
        place, so the loader's build waits for it, as the card says; a newer
        Solve starts meanwhile. The job ends, and the build, starting again,
        waits for the newer Solve, as the card then says; once that Solve
        ends, the loader is built. Main's card still said the build waits for
        one of the user's background jobs."""
        h, picked = _ready(client, user_and_token, monkeypatch)
        builder = h.node_builder_attachment_id()
        first, first_free = _a_job_of(h, request, h.att, "solve-batch")
        other, other_free = _a_job_of(h, request, "another-job-of-theirs", "solve-node")
        check = agent_jobs.check_can_start

        def _every_place_held(user_key, project_id, attachment_id):
            if attachment_id == builder and other.live:
                raise agent_jobs.JobRefused(AT_THE_CAP, 429)
            check(user_key, project_id, attachment_id)

        monkeypatch.setattr(agent_jobs, "check_can_start", _every_place_held)
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        _ends(first, first_free)
        assert _said(h) == ONCE_A_JOB_ENDS, _said(h)
        newer, newer_free = _a_job_of(h, request, h.att, "solve-batch")
        _ends(other, other_free)
        assert agent_jobs.latest_job(h.ukey, h.pid, builder) is None, "the build started beside the newer Solve"
        assert _said(h) == ONCE_THE_SOLVE_ENDS, _said(h)
        _ends(newer, newer_free)
        job = _built(h)
        assert job is not None, "nothing built the loader once the newer Solve ended"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_second_pick_while_the_solve_runs_is_the_one_its_card_follows(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 5: two picks while the Solve runs, recorded in one second, so
        at one time: the first of one dataset, the second of both. The Solve
        ends as the second is recorded. The build of the first, which waited
        for that end, finds the Finder's record holds another pick and builds
        nothing; the second builds the loader, and its card says so. Main's
        build of the first found the record's time unchanged and started, so
        the second could not start beside it, and its card said the build
        could not start while the builder wrote the loader."""
        from utk_curio.backend.app.agents.application.proposals import acquire

        h, picked = _ready(client, user_and_token, monkeypatch)
        monkeypatch.setattr(dr, "_now", lambda: "2026-12-02T08:00:00+00:00")
        solve, solve_free = _a_job_of(h, request, h.att, "solve-batch")
        first = _a_pick_of(h, picked[:1])()
        assert _delegated(first) == "session-running", first
        follow = acquire._follow_the_downloads

        def _the_solve_ends_as_the_second_pick_is_recorded(user_key, project_id, acquisitions):
            if solve.live:
                _ends(solve, solve_free)
            return follow(user_key, project_id, acquisitions)

        monkeypatch.setattr(acquire, "_follow_the_downloads", _the_solve_ends_as_the_second_pick_is_recorded)
        second = _a_pick_of(h, picked)()
        assert not solve.live, "the Solve never ended"
        assert _delegated(second) == "delegating", second
        job = _built(h)
        assert job is not None, "nothing built the loader"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_solve_whose_plan_does_not_hold_the_loader_does_not_hold_its_pick_back(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 8: a Solve of another plan runs on the dataflow, one that does
        not hold the loader but holds the node it feeds, as the user picks.
        The pick builds the loader at once, as a pick outside a Solve does.
        Main held every pick back while any Solve ran. The review of step
        5.44: the other agent holds a plan, so its Solve is one the rule
        reads, whose plan names no loader."""
        from utk_curio.backend.app.agents.application.solve import node_work

        h, picked = _ready(client, user_and_token, monkeypatch)
        r = h.client.post(
            f"/api/agents/projects/{h.pid}/attachments",
            json={"coord": DFB, "target": {"kind": "canvas"}}, headers=_auth(h.token),
        )
        assert r.status_code in (200, 201), r.get_data(as_text=True)
        another_plan = r.get_json()["attachmentId"]
        _a_plan_of(h, another_plan, {"stats": h.stats})
        _a_job_of(h, request, another_plan, "solve-batch")
        assert node_work.batch_over(h.ukey, h.pid, h.spec(), h.stats), "the other plan's Solve runs on no node of it"
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "delegating", answer
        job = _built(h)
        assert job is not None, "nothing built the loader"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)

    def test_a_pick_while_solve_this_node_runs_on_the_loader_is_built_once_it_ends(
        self, client, user_and_token, tmp_curio, monkeypatch, request
    ):
        """Item 9: Solve this node runs on the loader as the user picks. The
        pick's build waits for it to end, as for a Solve of the whole plan,
        and the card says so; once it ends, the loader is built from the
        pick. Main started the build at once, which the running Solve's job
        refused, and the card said the build could not start."""
        h, picked = _ready(client, user_and_token, monkeypatch)
        builder = h.node_builder_attachment_id()
        running, running_free = _a_job_of(h, request, builder, "solve-node")
        answer = _a_pick_of(h, picked)()
        assert _delegated(answer) == "session-running", answer
        assert _said(h) == ONCE_THE_SOLVE_ENDS, _said(h)
        _ends(running, running_free)
        job = _built(h)
        assert job is not None and job is not running, "nothing built the loader once Solve this node ended"
        assert h.node_content(h.load) == _reads_each(picked), h.node_content(h.load)
        assert _said(h) == WRITING, _said(h)


def test_a_solve_builds_no_inputs_its_verified_rounds_do_not_take(client, user_and_token, tmp_curio, monkeypatch):
    """Item 10: a Solve builds each node's code through the node's verified
    rounds, which compose its builder's inputs themselves. It builds no other
    inputs for the node, whose grounding can read the Data Catalog listing
    again for nothing. Main built them for every node and dropped them."""
    from utk_curio.backend.app.agents.application.solve import batch

    user, token = user_and_token
    h = _Harness(client, user, token, monkeypatch)
    built: list = []
    inputs = batch.SolveBatch._worker_inputs

    def _counted(self, node_id, *args, **kwargs):
        built.append(node_id)
        return inputs(self, node_id, *args, **kwargs)

    monkeypatch.setattr(batch.SolveBatch, "_worker_inputs", _counted)
    results = h.solve()["results"]
    assert h.load in results and h.stats in results, results
    assert built == [], f"the Solve built inputs no round took, for {built}"


def test_the_builds_of_two_dataflows_loaders_of_one_id_both_wait_for_a_place(tmp_curio):
    """The review's nit, a guard, green on main, whose mutant leaves the
    dataflow out of the key a build waits by (``_the_build_of``): the builds
    of two dataflows' loaders of one node id are refused a place while the
    user's jobs hold every one, and both start once one of those jobs ends.
    With no dataflow in the key, the second build's wait took the first's
    place."""
    from utk_curio.backend.app.agents.application import dataset_selection

    jobs = [
        agent_jobs.register_job(user_key="u", project_id="p", attachment_id=f"a{n}", kind="solve-node",
                                job_id=f"held-{n}")
        for n in range(agent_jobs.MAX_ACTIVE_JOBS_PER_USER)
    ]
    ran: list = []
    both = threading.Event()

    def _the_build_of(dataflow):
        def _run():
            ran.append(dataflow)
            if len(ran) == 2:
                both.set()
        return _run

    said: list = []
    waits = [dataset_selection._waits_for_a_place("u", dataflow, "the-loader", _the_build_of(dataflow), said.append)
             for dataflow in ("dataflow-a", "dataflow-b")]
    assert waits == [True, True], (waits, said)
    agent_jobs.release_job(jobs[0])
    started = both.wait(10)
    assert started, f"only {ran} started once a place was free"
    assert sorted(ran) == ["dataflow-a", "dataflow-b"], ran


def test_a_look_for_a_place_that_fails_once_the_waits_are_set_leaves_them_to_start_the_build(
        tmp_curio, monkeypatch, caplog):
    """Step 5.48, a guard, green on main: the loader's build is refused a
    place while the user's jobs hold every one, and its look for a place
    once its waits are set fails, as reading the places' file can on a full
    disk. The failure is logged, the build waits all the same, and it starts
    once one of those jobs ends."""
    import logging

    from utk_curio.backend.app.agents.application import dataset_selection

    jobs = [
        agent_jobs.register_job(user_key="u", project_id="p", attachment_id=f"a{n}", kind="solve-node",
                                job_id=f"held-{n}")
        for n in range(agent_jobs.MAX_ACTIVE_JOBS_PER_USER)
    ]
    looks: list = []
    no_place = dataset_selection._no_place

    def _the_second_look_fails(user_key, project_id, room):
        looks.append(room)
        if len(looks) == 2:
            raise OSError(28, "No space left on device")
        return no_place(user_key, project_id, room)

    monkeypatch.setattr(dataset_selection, "_no_place", _the_second_look_fails)
    caplog.set_level(logging.WARNING)
    started = threading.Event()
    said: list = []
    waits = dataset_selection._waits_for_a_place("u", "p", "the-loader", started.set, said.append)
    assert waits is True, (waits, said)
    assert len(looks) == 2, looks
    assert "its waits stand" in caplog.text, caplog.text
    assert not started.is_set(), "the build started though no place was free"
    agent_jobs.release_job(jobs[0])
    assert started.wait(10), "the build never started once a place was free"


def test_a_hosted_guests_build_that_waits_for_the_guests_bound_says_so(tmp_curio, monkeypatch):
    """Item 7: hosted guests share one account. A hosted guest's build of a
    loader is refused a place while other visitors' jobs fill the bound every
    guest's jobs count in together (``agent_jobs.MAX_ACTIVE_GUEST_JOBS``,
    two here), none of them the guest's own. It waits for one of those jobs,
    and says so in words that do not call them the guest's; once one ends,
    it starts. Main counted every guest's jobs as the account's, and said
    the build waits for one of "your" background jobs."""
    from utk_curio.backend import config
    from utk_curio.backend.app.agents.application import dataset_selection
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.projects import visitor_copies

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    monkeypatch.setattr(agent_jobs, "MAX_ACTIVE_GUEST_JOBS", 2, raising=False)
    others = []
    for visitor in ("sign-in-of-b", "sign-in-of-c"):
        with visitor_copies.serving(visitor):
            others.append(agent_jobs.register_job(
                user_key=GUEST_KEY, project_id=f"copy-of-{visitor}", attachment_id=f"builder-of-{visitor}",
                kind="solve-node", job_id=f"job-of-{visitor}",
            ))
    ran, said = threading.Event(), []
    with visitor_copies.serving("sign-in-of-a"):
        waits = dataset_selection._waits_for_a_place(GUEST_KEY, "copy-of-a", "the-loader", ran.set, said.append)
    assert waits is True, said
    assert len(said) == 1 and "your" not in said[0] and "guests" in said[0], said
    assert said == [
        "The loader is built from this source once one of the guests' Solves and tries in the background ends.",
    ], said
    agent_jobs.release_job(others[0])
    started = ran.wait(10)
    assert started, "the build never started once a guest's job ended"
