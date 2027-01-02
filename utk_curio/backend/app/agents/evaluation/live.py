"""The live-model evaluation driver (memo dev/121, ``DEC-077``).

Talks to a RUNNING Curio over HTTP, as a browser does: create a project,
install and attach the Dataflow Builder, send one fixture prompt, apply what
the fixed user policy allows, Solve, read the persisted dataflow, score it with
the same library every other tier uses, and write a report. Then it runs the
whole dataflow, has a browser open it when it is given one, and says whether it
works (``builds.py``). With ``shipped`` it asks no model: it loads the dataflow
Curio ships for each fixture, and runs and opens that.

Three rules this module exists to hold.

*It is never a gate.* The output is a report. Nothing in Curio passes or fails
because of it, and ``report.json`` says so in a field.

*It is opt-in.* Nothing runs without ``CURIO_EVAL_LIVE=1`` in the environment,
the same visible-opt-in posture as the browser matrix's ``CURIO_E2E_EXTERNAL``.

*It never reads a key.* Provider and model are whatever the evaluation account
already saved in API Settings. This module records the provider type, the base
URL's HOST and the model name -- never a credential -- and every transcript
byte it writes goes through :func:`report.scrub` first.

The transport is deliberately dumb (``urllib``): a harness that needs a
dependency to talk to the product would be one more thing to keep working.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Iterator, Mapping

from utk_curio.backend.app.agents.evaluation import attempt as attempt_mod
from utk_curio.backend.app.agents.evaluation import authorization as auth_mod
from utk_curio.backend.app.agents.evaluation import builds
from utk_curio.backend.app.agents.evaluation import policy as policy_mod
from utk_curio.backend.app.agents.evaluation.compare import Universe
from utk_curio.backend.app.agents.evaluation.dependencies import listed_dataset_ids
from utk_curio.backend.app.agents.evaluation.report import (
    AttemptRecord,
    Digests,
    ProviderRecord,
    RunReport,
    digest_of,
)

LIVE_ENV_FLAG = "CURIO_EVAL_LIVE"
EXTERNAL_ENV_FLAG = "CURIO_EVAL_EXTERNAL"
BUDGET_ENV = "CURIO_EVAL_FIXTURE_BUDGET_S"
#: How long the agents may take to build one fixture, in seconds, before they
#: are stopped.
DEFAULT_FIXTURE_BUDGET_S = 1800
#: How long a stream may say nothing before it is followed again, how long an
#: agent's work may take to end once it was stopped, and how long a Solve may
#: wait for something outside it, in seconds.
SILENCE_S, STOPS_S, WAITS_S = 30.0, 600, 60

DFB_COORD = "agent.curio.dataflow-builder@1"

#: What a project an evaluation makes is called: its agents read the name, so
#: it says nothing of the dataflow they are asked for.
PROJECT_NAME = "My dataflow"
#: How long the server may take to run a whole dataflow, in seconds.
RUN_S = 1200
#: How often what goes on at the server is asked about, and the longest it may
#: answer nothing, or an error of its own, before that is taken for its end.
POLL_S, SILENT_S = 1.0, 120
#: The statuses of a run that goes on, and of a start refused only for now.
GOING, BUSY = ("queued", "running"), (409, 429)


class LiveEvalRefused(Exception):
    """The run must not start: not opted in, or no provider configured. Or
    Curio refused a request, whose HTTP *status* it then holds."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def require_opt_in(env: Mapping | None = None) -> None:
    """Refuse to run unless the operator asked for it, by name."""
    environ = env if env is not None else os.environ
    if str(environ.get(LIVE_ENV_FLAG) or "").strip() not in ("1", "true", "yes"):
        raise LiveEvalRefused(
            f"live evaluation is opt-in: export {LIVE_ENV_FLAG}=1 to run it. It "
            "calls the account's configured model once per fixture and produces "
            "an evaluation report, never a pass/fail gate."
        )


def fixture_budget_s(env: Mapping | None = None) -> int:
    environ = env if env is not None else os.environ
    try:
        value = int(str(environ.get(BUDGET_ENV) or DEFAULT_FIXTURE_BUDGET_S))
    except ValueError:
        return DEFAULT_FIXTURE_BUDGET_S
    return max(30, value)


@dataclass
class HttpClient:
    """The smallest client that can drive the product's own routes."""

    base_url: str
    token: str
    timeout: float = 120.0

    def _opened(self, path: str, method: str, payload: Mapping | None, timeout: float):
        """The answer to one request, open."""
        data = None
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        url = f"{self.base_url.rstrip('/')}{path}"
        return urllib.request.urlopen(
            urllib.request.Request(url, data=data, headers=headers, method=method), timeout=timeout)

    @staticmethod
    def _said(error: urllib.error.HTTPError) -> dict:
        """What a refusal says."""
        body = error.read().decode("utf-8", "replace")
        try:
            return json.loads(body)
        except ValueError:
            return {"error": body[:500]}

    def request(self, path: str, *, method: str = "GET", payload: Mapping | None = None):
        try:
            with self._opened(path, method, payload, self.timeout) as response:
                body = response.read().decode("utf-8")
                return response.status, (json.loads(body) if body else {})
        except urllib.error.HTTPError as error:
            return error.code, self._said(error)
        except urllib.error.URLError as error:
            # An unreachable backend is an answer too: the caller turns it into
            # a refusal naming the address, not a traceback out of urllib.
            raise LiveEvalRefused(
                f"could not reach {self.base_url} ({error.reason}); is the stack "
                "running, and is --backend-url right?"
            ) from None
        except TimeoutError:
            raise LiveEvalRefused(
                f"{method} {path} timed out after {self.timeout:.0f}s"
            ) from None

    def json(self, path: str, *, method: str = "GET", payload: Mapping | None = None):
        status, body = self.request(path, method=method, payload=payload)
        if status >= 400:
            raise LiveEvalRefused(f"{method} {path} -> {status}: {body}", status)
        return body

    def events(self, path: str, *, method: str = "GET", payload: Mapping | None = None) -> Iterator[tuple[str, dict]]:
        """The Server-Sent Events *path* answers with, each its name and its
        data, as they come. TimeoutError for a stream that was lost, or that
        said nothing for :data:`SILENCE_S`."""
        try:
            with self._opened(path, method, payload, SILENCE_S) as response:
                name = ""
                for line in response:
                    field_, _, value = line.decode("utf-8").rstrip("\r\n").partition(": ")
                    if field_ == "event":
                        name = value
                    elif field_ == "data":
                        yield name, json.loads(value)
        except urllib.error.HTTPError as error:
            raise LiveEvalRefused(f"{method} {path} -> {error.code}: {self._said(error)}", error.code) from None
        except (OSError, http.client.HTTPException) as error:  # a TimeoutError is one
            raise TimeoutError(f"{method} {path}: {error}") from error

    def told(self, path: str):
        """What a GET of *path* answers, asked again while the server answers
        nothing or an error of its own, for up to :data:`SILENT_S`: what it is
        asked about goes on meanwhile."""
        until = time.monotonic() + SILENT_S
        while True:
            try:
                status, body = self.request(path)
                if status < 500:
                    break
            except LiveEvalRefused:
                if time.monotonic() > until:
                    raise
            if time.monotonic() > until:
                break
            time.sleep(POLL_S)
        if status >= 400:
            raise LiveEvalRefused(f"GET {path} -> {status}: {body}", status)
        return body


def new_account(base_url: str) -> HttpClient:
    """A client signed in as a new account of the Curio at *base_url*."""
    made = HttpClient(base_url=base_url, token="").json("/api/auth/signup", method="POST", payload={
        "name": "Ada", "username": f"ada_{secrets.token_hex(8)}", "password": secrets.token_urlsafe(24)})
    return HttpClient(base_url=base_url, token=made["token"])


@dataclass
class LiveRun:
    """One live evaluation run over a set of fixtures."""

    client: HttpClient
    templates: Mapping
    report: RunReport
    attempts_per_fixture: int = 1
    include_external: bool = False
    tiers: tuple = ("T0", "T1", "T2", "T3")
    notes: list = field(default_factory=list)
    #: How many fixtures are built at once.
    jobs: int = 1
    #: Whether the dataflows Curio ships are run in place of a model's.
    shipped: bool = False
    #: The model every agent of a build must answer with; "" for whichever
    #: the account chose.
    model: str = ""
    #: Signs each fixture's own account in; None for *client*'s, for them all.
    account: Callable[[], HttpClient] | None = None
    #: Opens a dataflow in a browser and presses its Run all. It is given the
    #: record, the project's id, a sign-in, the name of each node by its id and
    #: what reads the page's run once it ended, which it asks before it closes
    #: the page. It answers each node's state (``shown``) and that run
    #: (``run``), or the ``fault`` of a browser that did not come to that, and
    #: what the page ``said``. None to open none.
    look: Callable[[AttemptRecord, str, str, Mapping, Callable[[], dict]], Mapping] | None = None
    #: Told of each fixture as it ends, so a run cut short keeps what it has.
    kept: Callable[[AttemptRecord], None] | None = None

    # ── provider identity, never the key ───────────────────────────────────
    def provider_record(self) -> ProviderRecord:
        # What the attached Dataflow Builder answers with, as the account's LLM
        # configurations resolve it (``GET /api/agents/llm``): its choice, else
        # the default. Never a key, only the host it goes to.
        listing = self.client.json("/api/agents/llm")
        builder = next(
            (row for row in listing.get("agents") or [] if row.get("id") == "agent.curio.dataflow-builder"),
            None,
        )
        active = (builder or {}).get("answers") or listing.get("active") or {}
        if not active.get("source"):
            raise LiveEvalRefused(
                "no LLM configuration answers a run on the evaluation account ("
                f"{active.get('error') or 'none is configured'}); add one in API "
                "Settings first. Nothing is guessed and no key is read by this tool."
            )
        return ProviderRecord(
            api_type=str(active.get("apiType") or ""),
            base_url_host=str(active.get("baseUrlHost") or ""),
            model=str(active.get("model") or ""),
        )

    # ── one attempt ────────────────────────────────────────────────────────
    def skip_reasons(self, fixture) -> list:
        active = set(fixture.needs)
        if not self.include_external:
            active.add(f"!{EXTERNAL_ENV_FLAG}")
        return fixture.skips_for(scope="execution", active=active)

    @contextlib.contextmanager
    def _attempted(self, fixture, attempt: int) -> Iterator[AttemptRecord]:
        """The record of one attempt at *fixture*, which the block fills: its
        time, and the error of one that could not go on."""
        record = AttemptRecord(
            fixture_id=fixture.fixture_id,
            attempt=attempt,
            tier=fixture.tier,
            needs=fixture.needs,
            review_status=fixture.review_status,
            skipped=self.skip_reasons(fixture),
            request=fixture.prompt,
        )
        started = time.monotonic()
        try:
            yield record
        except LiveEvalRefused as refusal:
            record.error = str(refusal)
        except Exception as error:  # a harness fault is a harness fault
            record.error = f"{type(error).__name__}: {error}"
        record.latency_ms = int((time.monotonic() - started) * 1000)

    def show_fixture(self, fixture, *, example: Mapping, attempt: int = 1) -> AttemptRecord:
        """The dataflow Curio ships for *fixture*, loaded, run and opened as a
        build is, with no agent and so no model."""
        with self._attempted(fixture, attempt) as record:
            project_id = self._create_project(example)
            self._provision(project_id, fixture)
            self._look(record, project_id, fixture, example)
        return record

    def run_fixture(self, fixture, *, example: Mapping, attempt: int = 1) -> AttemptRecord:
        with self._attempted(fixture, attempt) as record:
            # Marked as this run's: the marker's fixture id keeps the example under
            # test out of the worked examples every run in the project is given.
            project_id = self._create_project(auth_mod.mark_spec(
                {"dataflow": {"nodes": [], "edges": [], "packages": []}},
                auth_mod.new_marker(self.report.run_id, fixture.fixture_id),
            ))
            attachment_id = self._install_and_attach(project_id)
            self._provision(project_id, fixture)
            asked = time.monotonic()
            deadline = asked + fixture_budget_s()
            solve_results: dict = {}
            try:
                turn = self._ask(project_id, attachment_id, fixture, deadline)
                proposals = [
                    part for part in (turn.get("content") or [])
                    if isinstance(part, Mapping) and part.get("type") == "proposal"
                ]
                # A plan lands with the reply, as the agent's change; an install
                # is a proposal the policy applies or leaves pending.
                changes = [
                    part for part in (turn.get("content") or [])
                    if isinstance(part, Mapping) and part.get("type") == "change"
                ]
                record.proposals = [dict(p) for p in proposals]
                self._apply_under_policy(project_id, attachment_id, proposals, fixture)
                if any(part.get("tool") == "dataflow.plan.write" for part in changes) and time.monotonic() < deadline:
                    solve_results, record.tries = self._solve(project_id, attachment_id, deadline)
                    record.tried = {node: result["attempts"] for node, result in solve_results.items()
                                    if result.get("attempts")}
                timed_out = time.monotonic() > deadline
            finally:
                # Whatever came of it, it was spent.
                record.agents_ms = int((time.monotonic() - asked) * 1000)
                record.transcript = self._transcript(project_id, attachment_id)
                record.runs = self._agent_runs(project_id)
                record.usage = builds.spent(record.runs)
            # A run that ended before it had a model names none, and none answered it.
            others = {run["model"] for run in record.runs if run["model"]} - {self.model}
            if self.model and others:
                raise LiveEvalRefused(f"{self.model} was asked, and {', '.join(sorted(others))} answered too")
            spec = self.client.told(f"/api/projects/{project_id}")["spec"]
            record.generated_spec = spec
            record.digests = Digests(
                fixture_sha256=fixture.fixture_sha256(),
                prompt_sha256=fixture.prompt_sha256(),
                agent_instruction_sha256=self._instruction_digest(),
                roster_digest=digest_of(self._roster_ids(project_id)),
            )
            scored = attempt_mod.score_attempt(
                fixture,
                actual_spec=spec,
                templates=self.templates,
                example=example,
                universe=self._universe(project_id, fixture),
                solve_results=solve_results,
                refused=not proposals and not changes,
                timed_out=timed_out,
            )
            record.score = scored.score
            record.comparison = scored.as_dict()
            self._look(record, project_id, fixture, example, solve_results)
            if timed_out:
                record.problems.insert(0, {
                    "part": builds.BUILT, "error": f"its agents were stopped after {fixture_budget_s() // 60} minutes"})
        return record

    def run(self, fixtures: Iterable, *, examples: Mapping) -> RunReport:
        """Every fixture of :attr:`tiers` that needs nothing this run has not
        (:meth:`skip_reasons`), :attr:`jobs` at once; the report names the
        others as not covered."""
        if not self.shipped and self.account is None:
            self.report.provider = self.provider_record()
        asked = []
        for fixture in fixtures:
            if fixture.tier not in self.tiers:
                continue
            reasons = [] if self.include_external else self.skip_reasons(fixture)
            if reasons:
                self.notes.append(f"{fixture.fixture_id}: not covered. {reasons[0]['reason']}")
                continue
            asked += [(fixture, attempt) for attempt in range(1, self.attempts_per_fixture + 1)]
        with ThreadPoolExecutor(max_workers=max(1, self.jobs)) as pool:
            # Read to the end, so an attempt that raises past its record is not lost.
            list(pool.map(lambda one: self._attempt(*one, examples), asked))
        for note in self.notes:
            self.report.notes.append(note)
        return self.report

    def _attempt(self, fixture, attempt: int, examples: Mapping) -> None:
        mine = self
        if self.account is not None:
            mine = replace(self, client=self.account())
            if not self.shipped:
                self.report.provider = mine.provider_record()
        make = mine.show_fixture if self.shipped else mine.run_fixture
        record = make(fixture, example=examples[fixture.fixture_id], attempt=attempt)
        self.report.add(record)
        if self.kept is not None:
            self.kept(record)

    # ── the steps ──────────────────────────────────────────────────────────
    def _create_project(self, spec: Mapping) -> str:
        body = {"name": PROJECT_NAME, "spec": spec, "outputs": []}
        return self.client.json("/api/projects", method="POST", payload=body)["id"]

    def _look(self, record: AttemptRecord, project_id: str, fixture, example: Mapping,
              solved: Mapping | None = None) -> None:
        """Run the whole dataflow on the server, then have :attr:`look` open it
        and press its Run all, and say on *record* how each node ended and what
        keeps it from working (``builds.problems``). *solved* is what the
        agents' Solve came to, which says why a node holds nothing."""
        spec = self.client.told(f"/api/projects/{project_id}")["spec"]
        nodes, run, shown = builds.nodes_of(spec), self._run_dataflow(project_id), None
        record.ran = bool(nodes)
        # One that still ran at its time's end would go on as long in the page.
        if self.look is not None and nodes and run.get("status") not in GOING:
            steps = {step["nodeId"]: step for step in run.get("steps") or []}
            names = {node["id"]: builds.name_of(node, steps) for node in nodes}
            before = run.get("id") or self._last_run(project_id)["id"]
            seen = self.look(record, project_id, self.client.token, names, lambda: self._last_run(project_id))
            shown, record.fault, record.page_said = seen.get("shown"), seen.get("fault"), list(seen.get("said") or [])
            last = seen.get("run") or {}
            if last.get("id") not in (None, before):
                run = last
            elif shown is not None and run.get("id"):  # where the server's run did not start either, it says why
                shown, record.fault = None, "the page's Run all started no run"
        record.looked = shown is not None
        meant = builds.meant_to_draw_nothing(
            spec, templates=self.templates, shown=shown, declared=fixture.draws_nothing)
        record.nodes = builds.states_of(spec, run=run, shown=shown, tries=record.tries, meant=meant)
        record.problems = builds.problems(
            spec, example=example, templates=self.templates, run=run, shown=shown, solved=solved, meant=meant)

    def _run_dataflow(self, project_id: str) -> dict:
        """Run the whole dataflow on the server, every node computed again, and
        wait for its end: the run with its steps, or the ``error`` of one that
        did not start. One past :data:`RUN_S` is cancelled."""
        until = time.monotonic() + RUN_S
        while True:
            status, run = self.client.request(
                f"/api/projects/{project_id}/runs", method="POST", payload={"fresh": True})
            if status not in BUSY or time.monotonic() > until:
                break
            time.sleep(POLL_S)
        if status >= 400:
            return {"error": f"it did not start ({status}): {run.get('error')}"}
        while run["status"] in GOING:
            if time.monotonic() > until:
                self.client.request(f"/api/runs/{run['id']}/cancel", method="POST", payload={})
                return {**run, "error": f"it still ran after {RUN_S // 60} minutes"}
            time.sleep(POLL_S)
            run = self.client.told(f"/api/runs/{run['id']}")
        return run

    def _last_run(self, project_id: str) -> dict:
        """The last run of the whole dataflow, with its steps, once no page has
        any of them left to tell of: what a page ran reaches the server a moment
        after the page shows it."""
        until = time.monotonic() + SILENT_S
        while True:
            runs = self.client.told(f"/api/projects/{project_id}/runs?limit=1&mine=1&kind=all")["runs"]
            run = self.client.told(f"/api/runs/{runs[0]['id']}") if runs else {"id": None}
            left = [step for step in run.get("steps") or [] if step["status"] in ("browser", "waiting")]
            if (not left and run.get("status") not in GOING) or time.monotonic() > until:
                return run
            time.sleep(POLL_S)

    def _install_and_attach(self, project_id: str) -> str:
        base = f"/api/agents/projects/{project_id}"
        self.client.json(f"{base}/install", method="POST", payload={"coord": DFB_COORD})
        attached = self.client.json(
            f"{base}/attachments", method="POST",
            payload={"coord": DFB_COORD, "target": {"kind": "canvas"}},
        )
        return attached["attachmentId"]

    def _provision(self, project_id: str, fixture) -> None:
        for dataset_id in fixture.required["datasets"]:
            status, body = self.client.request(
                f"/api/dataflows/{project_id}/datasets/install",
                method="POST", payload={"datasetId": dataset_id},
            )
            if status >= 400:
                self.notes.append(
                    f"{fixture.fixture_id}: could not install {dataset_id} ({status})"
                )
        for dir_name in fixture.required["packages"]:
            status, body = self.client.request(
                f"/api/packages/projects/{project_id}/install",
                method="POST", payload={"dirName": dir_name},
            )
            if status >= 400:
                self.notes.append(
                    f"{fixture.fixture_id}: could not enlist {dir_name} ({status})"
                )

    def _apply_under_policy(
        self, project_id: str, attachment_id: str, proposals: Iterable, fixture
    ) -> list:
        """Apply what the shared policy allows, over HTTP.

        The DECISION lives in ``evaluation/policy.py`` (memo dev/123) — the one
        copy, shared with the deterministic test driver, because two callers
        deciding separately would measure two things and report one number.
        This method is the transport for that decision and nothing else.
        """
        policy = policy_mod.UserPolicy.for_fixture(fixture)
        base = f"/api/agents/projects/{project_id}/attachments/{attachment_id}"
        applied: list = []
        for proposal in proposals:
            decision = policy.decide(proposal)
            if decision.pending:
                self.notes.append(
                    f"{fixture.fixture_id}: left a {decision.tool} pending"
                    + (f" — {decision.reason}" if decision.reason else "")
                )
                continue
            status, body = self.client.request(
                f"{base}/proposals/{proposal.get('proposalId')}/apply",
                method="POST", payload={},
            )
            applied.append((decision.tool, status))
            if status >= 400:
                self.notes.append(
                    f"{fixture.fixture_id}: applying {decision.tool} failed ({status})"
                )
        return applied

    def _follow(
        self, start: tuple, again: str, stop: Callable[[], object], deadline: float
    ) -> Iterator[tuple[str, dict]]:
        """The events of work the server goes on with by itself, an agent's
        turn or a Solve: those of *start* (a method, a path and a body), then,
        each time that stream is lost or silent, those of *again*, which tells
        them all from the first. An ``attached`` comes before each. Past
        *deadline* it calls *stop*, once, and goes on to the end of the work,
        which may take :data:`STOPS_S`."""
        (method, path, payload), stopped = start, False
        while True:
            yield "attached", {}
            with contextlib.suppress(TimeoutError):
                for event in self.client.events(path, method=method, payload=payload):
                    yield event
                    if not stopped and time.monotonic() > deadline:
                        stopped = True
                        stop()
            if time.monotonic() > deadline + STOPS_S:
                raise LiveEvalRefused(f"it went on for {STOPS_S // 60} minutes after it was stopped")
            if not stopped and time.monotonic() > deadline:
                stopped = True
                stop()
            method, path, payload = "GET", again, None
            time.sleep(POLL_S)

    def _ask(self, project_id: str, attachment_id: str, fixture, deadline: float) -> dict:
        """Send the agent the fixture's prompt and wait for its turn to end:
        what it ended with. One past *deadline* is stopped, and ends with what
        it had done. Refused for a turn that failed."""
        base = f"/api/agents/projects/{project_id}/attachments/{attachment_id}/turns"
        asked = self.client.json(base, method="POST", payload={
            "message": fixture.prompt, **({"context": fixture.context} if fixture.context else {})})
        turn = f"{base}/{asked['askId']}"

        def stop():
            self.client.request(f"{turn}/stop", method="POST", payload={})

        for _, envelope in self._follow(("GET", f"{turn}/stream", None), f"{turn}/stream", stop, deadline):
            # Each stream opens with the turn as it stands, every event of it so far among it.
            snapshot = envelope.get("event") == "snapshot"
            for event in envelope["data"]["events"] if snapshot else [envelope]:
                if event.get("event") == "done":
                    return event["data"]
                if event.get("event") in ("error", "withdrawn"):
                    raise LiveEvalRefused(f"the agent's turn failed: {(event.get('data') or {}).get('error')}")
        raise AssertionError("a stream that is followed never ends by itself")

    def _solve(self, project_id: str, attachment_id: str, deadline: float) -> tuple[dict, dict]:
        """Solve the plan's nodes: what came of each, and how often each was
        tried, by its id.

        A Solve makes pass after pass over the nodes it has not solved, and
        each pass may try a node as often as Curio was started to let it. Here
        a node is tried ``builds.TRIES`` times in all: a pass that would try
        one again is cancelled as it starts, and the nodes with tries left are
        solved on. So are those of a Solve that spent the time Curio gives one
        (``endedBy`` ``budget``), as long as it tried any. One past *deadline*
        is cancelled, and so is one that went on waiting for :data:`WAITS_S`:
        a download it waits for has come by then, and nobody is there to pick
        or confirm anything.
        """
        base = f"/api/agents/projects/{project_id}/attachments/{attachment_id}"
        results, tries, left = {}, Counter(), None
        while True:
            stopped: list = []
            counted, waited, ended = Counter(), 0, None

            def cancel(why: str = "time") -> None:
                if not stopped:
                    stopped.append(why)
                    self.client.request(f"{base}/solve/cancel", method="POST", payload={})

            start = ("POST", f"{base}/solve/stream", {"verify": True, **({"nodeIds": left} if left else {})})
            try:
                for kind, data in self._follow(start, f"{base}/jobs/stream", cancel, deadline):
                    if kind == "attached":
                        counted, waited = Counter(), 0  # every event is told again
                    elif kind == "node_round":
                        counted[data["nodeId"]] += 1
                    elif kind == "solve_pass":
                        waited = 0
                        if any(tries[node] + counted[node] >= builds.TRIES for node in data["targets"]):
                            cancel("tries")
                    elif kind == "solve_waiting":
                        waited += data.get("seconds", 0)
                        if waited >= WAITS_S:
                            cancel("person")
                    elif kind == "error":
                        raise LiveEvalRefused(f"the Solve failed: {data.get('error')}")
                    elif kind == "done":
                        results.update(data.get("results") or {})
                        ended = data.get("endedBy")
                        break
            except LiveEvalRefused as refusal:
                if refusal.status != 409:
                    raise
                self.notes.append(f"nothing was solved: {refusal}")
            tries += counted
            left = [node for node, result in results.items()
                    if result.get("status") in ("pending", "failed") and tries[node] < builds.TRIES]
            goes_on = stopped == ["tries"] or (not stopped and ended == "budget" and counted)
            if not goes_on or not left or time.monotonic() > deadline:
                return results, dict(tries)

    def _agent_runs(self, project_id: str) -> list:
        """Every run of an agent on the dataflow, from each agent's chat
        (``builds.agent_runs``): who ran, on which model, and its tokens."""
        base, found = f"/api/agents/projects/{project_id}/attachments", {}
        for attached in self.client.told(base)["attachments"]:
            turns = self.client.told(f"{base}/{attached['attachmentId']}/session").get("turns")
            found.update({run["executionId"]: run for run in builds.agent_runs(turns)})
        return list(found.values())

    def _transcript(self, project_id: str, attachment_id: str) -> list:
        status, body = self.client.request(
            f"/api/agents/projects/{project_id}/attachments/{attachment_id}/session"
        )
        if status >= 400:
            return []
        return list(body.get("turns") or [])

    def _roster_ids(self, project_id: str) -> list:
        status, body = self.client.request(f"/api/packages/projects/{project_id}")
        if status >= 400:
            return []
        rows = body.get("templates") or body.get("packages") or []
        out: list = []
        for row in rows:
            if isinstance(row, Mapping) and row.get("id"):
                out.append(str(row["id"]))
        return out

    def _universe(self, project_id: str, fixture) -> Universe:
        status, body = self.client.request(
            f"/api/datasets/catalog?dataflowId={urllib.parse.quote(project_id)}"
        )
        items = (body.get("items") or []) if status < 400 else []
        roster = set(self._roster_ids(project_id)) or set(self.templates)
        return Universe(
            templates=frozenset(roster),
            dataset_ids=listed_dataset_ids(items),
            package_dir_names=frozenset(),
            allowed_paths=frozenset(fixture.required.get("paths") or ()),
        )

    def _instruction_digest(self) -> str:
        """The Dataflow Builder's own instruction bytes, by digest.

        The same prompt against a changed instruction is a different run, and
        dev/95 already pins these bytes -- so a report that omitted this could
        not be compared with the next one.
        """
        try:
            from utk_curio.backend.app.agents.domain import builtin

            text = builtin.read_instruction_text(DFB_COORD) or ""
        except Exception:
            return ""
        return digest_of([text])
