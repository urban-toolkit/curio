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
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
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
DEFAULT_FIXTURE_BUDGET_S = 900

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
    """The run must not start: not opted in, or no provider configured."""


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

    def request(self, path: str, *, method: str = "GET", payload: Mapping | None = None):
        url = f"{self.base_url.rstrip('/')}{path}"
        data = None
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
                return response.status, (json.loads(body) if body else {})
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = {"error": body[:500]}
            return error.code, parsed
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
            raise LiveEvalRefused(f"{method} {path} -> {status}: {body}")
        return body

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
            raise LiveEvalRefused(f"GET {path} -> {status}: {body}")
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
            self._look(record, project_id, example)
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
            turn = self.client.json(
                f"/api/agents/projects/{project_id}/attachments/{attachment_id}/run",
                method="POST",
                payload={"message": fixture.prompt, **(
                    {"context": fixture.context} if fixture.context else {}
                )},
            )
            record.transcript = self._transcript(project_id, attachment_id)
            usage = turn.get("usage") or {}
            record.usage = {
                "inputTokens": int(usage.get("inputTokens") or 0),
                "outputTokens": int(usage.get("outputTokens") or 0),
                # Part of inputTokens, when the provider reports them.
                **{key: int(usage[key]) for key in ("cacheReadTokens", "cacheWriteTokens")
                   if isinstance(usage.get(key), int)},
            }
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
            solve_results: dict = {}
            timed_out = False
            if any(part.get("tool") == "dataflow.plan.write" for part in changes):
                solve_results, timed_out = self._solve(project_id, attachment_id)
            spec = self.client.json(f"/api/projects/{project_id}")["spec"]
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
            self._look(record, project_id, example)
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

    def _look(self, record: AttemptRecord, project_id: str, example: Mapping) -> None:
        """Run the whole dataflow on the server, then have :attr:`look` open it
        and press its Run all, and say on *record* how each node ended and what
        keeps it from working (``builds.problems``)."""
        spec = self.client.json(f"/api/projects/{project_id}")["spec"]
        run, shown = self._run_dataflow(project_id), None
        record.ran = True
        if self.look is not None and builds.nodes_of(spec):
            steps = {step["nodeId"]: step for step in run.get("steps") or []}
            names = {node["id"]: builds.name_of(node, steps) for node in builds.nodes_of(spec)}
            seen = self.look(record, project_id, self.client.token, names, lambda: self._last_run(project_id))
            shown, record.fault, record.page_said = seen.get("shown"), seen.get("fault"), list(seen.get("said") or [])
            if shown is not None and seen["run"]["id"] == run.get("id"):
                shown, record.fault = None, "the page's Run all started no run"
            run = seen.get("run") or run
        record.looked = self.look is not None and not record.fault
        record.nodes = builds.states_of(spec, run=run, shown=shown)
        record.problems = builds.problems(spec, example=example, templates=self.templates, run=run, shown=shown)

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

    def _solve(self, project_id: str, attachment_id: str) -> tuple:
        """Solve every pending node once, bounded by the fixture budget.

        The route runs the batch as a detached job; this waits on the response
        and, if the wait is cut short, reports a timeout rather than a failure.
        """
        base = f"/api/agents/projects/{project_id}/attachments/{attachment_id}"
        deadline = time.monotonic() + fixture_budget_s()
        status, body = self.client.request(
            f"{base}/solve", method="POST", payload={"verify": True}
        )
        if status >= 400:
            self.notes.append(f"solve returned {status}: {str(body)[:200]}")
            return {}, False
        results = dict(body.get("results") or {})
        return results, time.monotonic() > deadline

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
