"""The verified-content loop, as an object (memo dev/142, B3; re-derived on enh/agent-catalog).

This is the body of the former ``_verified_content_rounds`` (dev/115,
DEC-073 → dev/118 → dev/126 → dev/127 → dev/129 → dev/131 → dev/133 → dev/134
→ dev/136 → dev/137 → dev/138): the ONE generate → gate → execute → correct
loop every Solve path runs. Nothing about WHAT a round does changed; what
changed is that each stage has a name — :meth:`_generation_inputs`,
:meth:`_one_line_answer`, :meth:`_source_gate`, :meth:`_input_contract_gate`,
:meth:`_repeat_check`, :meth:`_map_edits_gate`, :meth:`_validate`, :meth:`_skipped_edits_check`,
:meth:`_document_check`, :meth:`_load_check`, :meth:`_absent_output_check`,
:meth:`_empty_result_check`, :meth:`_record_round` — and :meth:`run` reads
as the loop it is.

:meth:`_dashboard_gate`, after :meth:`_input_contract_gate`, ends the loop on a
pinned tile's spec that loads its own data. :meth:`_widgets_gate`, after
it, judges the widgets a reply declares beside its code, which the round's
run reads and the code that passes lands with. :meth:`_before_the_run`, just
before :meth:`_validate`, is the caller's last check of the code, which may
end the loop with nothing run.

Stage methods are generators (they relay ``node_executed``,
``node_download`` and ``round_verdict`` events) and return a control token: ``None`` to proceed
to the next stage, ``CONTINUE`` to start the next round, ``BREAK`` to leave
the loop, or a result dict to end the whole loop with that result.

The attempt/remedy/probe helpers stay in :mod:`rounds` and are called
through that module so a test patches them in one place.
"""

from __future__ import annotations

import json
import logging
import queue as _queue
import re
import threading
import time

from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import contracts
from utk_curio.backend.app.agents.domain import dashboards
from utk_curio.backend.app.agents.domain import document_validation
from utk_curio.backend.app.agents.domain import failure_text
from utk_curio.backend.app.agents.domain import input_contract
from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.agents.domain.labels import document_validated, verdict_words
from utk_curio.backend.app.agents.domain import map_edits
from utk_curio.backend.app.agents.domain import node_context
from utk_curio.backend.app.agents.domain import result_shape
from utk_curio.backend.app.agents.domain import upstream_schema
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.agents.infrastructure import provider_config
from utk_curio.backend.app.agents.infrastructure import providers as agents_providers
from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.application.solve import budgets as agents_budgets
from utk_curio.backend.app.agents.application.solve import fed_tables as agents_fed_tables
from utk_curio.backend.app.agents.application.solve import rounds as agents_rounds
from utk_curio.backend.app.agents.application.solve import session as agents_session
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.domain import validation as agents_validation
from utk_curio.backend.app.agents.domain import widget_grammar
from utk_curio.backend.app.execution import autk_spec_kind
from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.execution import run_plan
from utk_curio.backend.app.execution import workflow_spec
from utk_curio.backend.app.execution.code_references import node_run_code, widget_names_in
from utk_curio.backend.app.packages import service as packages_services
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.common import autk_data_compiler
from utk_curio.common import redaction

log = logging.getLogger(__name__)

CONTINUE = "continue"
BREAK = "break"
#: What :attr:`VerifiedRounds._arriving` is until its builder is told of it, or
#: a document is checked.
_NOT_ASKED = object()
#: The verdict, and the ``stoppedBy``, of rounds a Stop ended before their
#: next round (``VerifiedRounds.stopped``): nothing is written, and the node
#: is left as it was.
STOPPED = "stopped"
#: How often a model call the rounds wait for reads whether a Stop was
#: pressed, in seconds (``VerifiedRounds._calls_must_end``).
STOP_READ_S = 1.0


def _takes(fn, name: str) -> bool:
    """Whether *fn* takes the keyword *name*: a reader is handed only what it
    declares, as a test's stand-in declares less."""
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def template_widgets(user_key: str, project_id: str, entry: dict) -> list:
    """The widgets the template of *entry*, a roster row
    (``packages_services.available_templates``), declares, which a widget a
    reply declares by one of their names is set over, as the mint reads
    them; none for a row with no id."""
    template_id = (entry or {}).get("id")
    if not template_id:
        return []
    return packages_services.declared_widgets(user_key, project_id, [template_id]).get(template_id) or []


class VerifiedRounds:
    """One node's verified-content loop; :meth:`run` streams it and returns
    the outcome dict (``verdict``, ``evidence``, ``rounds``, ``candidate``,
    ``widgets``, ``delegations``, ``roundsTrace``, ``attempts``,
    ``stoppedBy``). *stopped*, when given, is asked before each round, and
    after a last round that failed: whether a Stop ended the rounds (Build & validate's,
    ``simulation.SimulationDriver._cancelled``, or a Solve's of the whole
    plan, ``batch.SolveBatch``)."""

    #: The few rounds only another source than a dataset tied to the node gave
    #: it, when its Dataset Finder found nothing usable before the first round
    #: (``budgets.FOUND_NOTHING_MAX_ATTEMPTS``); None while it has its budget.
    rounds_at_most: int | None = None

    #: The keys the previous error is kept and told without: those of the
    #: round it tells of, as that round was handed them (the last run's, for
    #: a check before the run), or, for the error a pass starts from, those
    #: its code names when the pass starts.
    previous_keys: dict | None = None

    #: The source gate's verdict on the round's code, once it passed, and
    #: whether the round's run then failed on a file that is not there, whose
    #: path only the dataflow grounded (``source_grounding.found_no_file``).
    grounded: source_grounding.GroundingVerdict | None = None
    found_no_file: bool = False

    #: The tables that reach an Autark node, once they were first asked for
    #: (:meth:`_tables_arriving`).
    _arriving: object = _NOT_ASKED

    def __init__(
        self,
        user_key: str,
        project_id: str,
        *,
        spec: dict,
        node: dict,
        resolution,
        config: ProviderConfig,
        parent_execution_id: str,
        parent_coord: str,
        attachment_id: str | None,
        exec_fn,
        grounding_loop_ctx: dict,
        grounding_base: dict | None = None,
        start_from_current: bool = False,
        extra_inputs: dict | None = None,
        delegate_runner=None,
        dataset_paths_fn=None,
        collections_fn=None,
        exec_user_key: str | None = None,
        secrets_fn=None,
        prior_outputs_fn=None,
        resolve_source=None,
        clock=time.monotonic,
        recorded_failure=None,
        node_budget_s=None,
        budget_stop="budget",
        carry_forward=None, result_summary_fn=None,
        acting_user=None, artifact_session: str | None = None,
        download_failures: dict | None = None,
        start_source: str = "current content", stopped=None, lookups=None,
    ):
        self.user_key = user_key
        self.project_id = project_id
        self.stopped = stopped
        self.spec = spec
        self.node = node
        # The configuration the Solve runs on, which says how much a failure
        # of Curio's own tells (``provider_config.redact_error``).
        self.config = config
        self.exec_fn = exec_fn
        self.start_from_current = start_from_current
        # What round 0's attempt says it ran with *start_from_current*: the
        # node's current content, or the code a failed download stopped, which
        # a plan's Solve runs again once the file is in place.
        self.start_source = start_source
        self.extra_inputs = extra_inputs
        self.dataset_paths_fn = dataset_paths_fn
        self.collections_fn = collections_fn
        # A plan's Solve's record of the downloads on first use that failed in
        # its run, which no round downloads again (``left_out_files.keeping``).
        self.download_failures = download_failures
        # A plan's Solve's lock over the database reads of its pool's threads.
        self.lookups = lookups
        self.exec_user_key = exec_user_key
        # #485: the account's User row and the asker's session, captured in the
        # request; validation runs on a thread of its own, where the request is gone.
        self.acting_user = acting_user
        self.artifact_session = artifact_session
        self.secrets_fn = secrets_fn
        self.prior_outputs_fn = prior_outputs_fn
        self.resolve_source = resolve_source
        self.clock = clock
        self.recorded_failure = recorded_failure
        self.carry_forward = carry_forward
        self.result_summary_fn = result_summary_fn
        self.before_run = None  # the caller's last check of a round's code (:meth:`_before_the_run`)
        self.grounding_base = grounding_base
        self.dataflow_block: str | None = None
        # A runner takes a round's inputs and, as ``refused``, the kind the
        # check that refused the round before recorded, which hands the run
        # the skills that answer that check (``skill_runs.answering``). The
        # run is the acting account's, whose package skills it holds.
        self.run_delegate = delegate_runner or (
            lambda inputs, refused=None: delegation.run_delegate(
                user_key, project_id, resolution.coord,
                "node.content.generate", inputs, config,
                parent_execution_id=parent_execution_id,
                parent_coord=parent_coord,
                attachment_id=attachment_id,
                dataflow_block=self._dataflow_block(),
                refused=refused,
                asker=self.acting_user,
            )
        )
        self.node_id = node.get("id")
        self.node_type = node.get("type")
        self.available, self.loop_templates = self._roster()
        # Whether the node's template loads a dataset (``loadsDataset``).
        self.is_data_loading = source_grounding.loads_dataset(self.node_type, self.available)
        self.grounding_loop_ctx = self._loop_grounding_ctx(grounding_loop_ctx)
        self.grounding_ctx = self._grounding_context(grounding_base)
        # ── loop state ──
        self.verdict_result: dict | None = None
        self.rounds_used = 0
        self.candidate = ""
        # The widgets the round's reply declares beside its code, as written
        # (``content.declared_widgets``), and as the node takes them once the
        # widgets gate judged them (:meth:`_widgets_gate`): the run reads
        # them, and the code that passes lands with them. The previous
        # round's, as written, for the next round and the repeat check.
        self.declared: object = None
        self.widgets: list = []
        self.previous_widgets: list = []
        self.delegations: list = []
        self.rounds_trace: list[str] = []
        self.attempts: list[dict] = []
        self.previous_attempt: str | None = None
        self.previous_error: str | None = None
        # The kind of the refusal the next round answers, when a check refused.
        self.refused: str | None = None
        self.url_evidence: list[dict] = []
        self.confirmed_source: dict | None = None
        # Why the node's Dataset Finder, asked before the first round, found
        # nothing to pick, when it did, and the card its record named then:
        # the loop asks it no second time unless a card came since.
        self.found_no_source: str | None = None
        self.finder_offer: str | None = None
        self.stopped_by: str | None = None  # dev/127: which bound ended the loop
        self.repeats = 0
        self.use_current = False
        self.reuse_retried = False
        self.dataset_paths = None
        self.dataset_formats = None
        # Why each dataset the round reads whose file failed to download
        # could not be had, which fails the node that reads it.
        self.dataset_problems = None
        self.collections = None
        self.media_dir = None
        self.secrets = None
        # The whole output of the round's run, which only the skipped edits
        # check reads: never part of a verdict, an attempt or an event.
        self.round_stdout: str | None = None
        # The stored output of each node the round's run ran or reused.
        self.round_outputs: dict = {}
        self._seed_from_recorded_failure()
        self._seed_from_carry_forward()
        # dev/128: what this node's inputs ARE, a fact of the graph, computed
        # once (it cannot change mid-loop), handed to the child as an input, and
        # enforced before the sandbox. The owner's report: a node fed several
        # inputs as one list treated the list as a frame.
        self.arg_contract = input_contract.arg_shape(
            spec, self.node_id, templates=node_names.template_labels(self.user_key, self.project_id),
        )
        if (extra_inputs or {}).get("upstreamOutputs"):
            self.arg_contract = input_contract.with_schemas(
                self.arg_contract, (extra_inputs or {}).get("upstreamOutputs")
            )
        self._set_bounds(node_budget_s, budget_stop)

    def _set_bounds(self, node_budget_s, budget_stop) -> None:
        """What ends the rounds besides their verdict: the cap on their
        count, the node's budget and whose time it is, and the bound of the
        model calls they wait for (:meth:`_calls_must_end`)."""
        # dev/129: the wall budget is the bound; the attempt count is a cap that
        # sits ABOVE what a quarter hour affords, so in practice the clock stops
        # the loop and `stoppedBy` says so. A deployment (or a test) that wants a
        # tighter cap sets CURIO_SOLVE_MAX_ATTEMPTS and gets it.
        self.max_rounds = min(agents_budgets.solve_max_attempts(), agents_budgets.MAX_SOLVE_ATTEMPTS)
        # dev/131: a node's repair budget is clamped by what remains of the
        # SESSION's, so the owner's fifteen minutes means the same thing at both
        # levels and one node cannot spend a session it shares.
        self.node_budget_s = (
            max(int(node_budget_s), 1) if isinstance(node_budget_s, (int, float))
            else agents_budgets.solve_node_budget_s()
        )
        # Whose time runs out when that budget is spent: the node's own, or
        # ("session") the session's, when the budget is what was left of it.
        self.budget_stop = budget_stop
        self.loop_started = None
        # The real clock's end of the model calls the rounds make, once they
        # began (:meth:`_calls_must_end`), counted from now for a session's
        # budget, which is what was left of it now; and what the last read
        # of *stopped* said, read at most every STOP_READ_S.
        self._made_at = time.monotonic()
        self._calls_end_at: float | None = None
        self._stop_seen = False
        self._stop_read_next = 0.0
        # What ended the builder's call in flight, or the Finder's after the
        # last round, when its bound did: a Stop (STOPPED) or the budget
        # ("budget").
        self._ended_by: str | None = None

    # ── setup ───────────────────────────────────────────────────────────────

    def _roster(self) -> tuple[dict | None, dict | None]:
        """The template roster: arity metadata for the type check (fails open
        when unavailable) and, dev/119 (DEC-076), the same roster classifies
        executability for the runner; dev/134: and routes the document validator."""
        try:
            available = {
                t["id"]: t for t in packages_services.available_templates(self.user_key, self.project_id)
            }
        except Exception:
            available = None  # arity metadata unavailable: type check fails open
        loop_templates = (
            {tid: {
                "executable": bool(row.get("executable")),
                "engine": row.get("engine") or "python",
                "contentKind": row.get("contentKind") or "none",
                **({"grammar": row["grammar"]} if row.get("grammar") else {}),
            } for tid, row in available.items()}
            if available else None
        )
        return available, loop_templates

    @staticmethod
    def _loop_grounding_ctx(shared: dict) -> dict:
        """ONE grounding context per loop: the same catalog/verified-URL evidence
        for every round, one probe budget. dev/116 live fix (2026-09-09): the
        budget is the LOOP's own — a failed round spends up to five calls and
        the run-wide four starved every correction of its evidence. The probe
        cache, the verified map and the paths a run found no file at
        (``GroundingContext.missing_paths``) stay shared with the caller's
        context, and so with a Solve's other nodes and its later passes."""
        loop_ctx = dict(shared)
        loop_ctx["_probe_cache"] = shared.setdefault("_probe_cache", {})
        loop_ctx["_verified_urls"] = shared.setdefault("_verified_urls", {})
        loop_ctx["_missing_paths"] = shared.setdefault("_missing_paths", set())
        loop_ctx["_egress_budget"] = egress.CallBudget(agents_budgets.LOOP_EGRESS_CALLS)
        return loop_ctx

    def _grounding_context(self, grounding_base):
        dataflow = (self.spec or {}).get("dataflow") or {}
        try:
            # The node's goal and the dataflow's mission are human-authored intent
            # (a plan goal saying "synthetic sample data" authorizes inline data).
            return agents_grounding._grounding_context(
                self.user_key, self.project_id, self.grounding_loop_ctx, node_type=self.node_type,
                base=grounding_base,
                extra_texts=(str(self.node.get("goal") or ""), str(dataflow.get("task") or "")),
                # #411: a catalog id in THIS node's goal is the dataset it loads.
                request_texts=(str(self.node.get("goal") or ""),),
                code_engine=source_grounding.code_engine(
                    (self.available or {}).get(packages_services.canonical_template_id(self.node_type))
                ),
                chips=agents_grounding._chip_context(self.spec, self.node_id),
                # The code the node holds is the user's own, which round 0 may
                # run: a call in it that makes values up is not one a round adds.
                current=str(self.node.get("content") or ""),
                # A loader's rounds load what it names, until the user picks
                # its source.
                names_of=agents_grounding._names_unless_picked(self.spec, self.node, user_key=self.user_key),
            )
        except Exception:
            log.warning("Grounding context unavailable for node %s", self.node_id, exc_info=True)
            return None

    def _seed_from_recorded_failure(self) -> None:
        recorded_failure = self.recorded_failure
        if isinstance(recorded_failure, dict) and recorded_failure.get("stderr"):
            # Its trail line and its end are kept by the one rule for a kept
            # text (``kept_text.kept``), holding none of the keys the code
            # that failed, the node's, names when the pass starts.
            self.previous_keys = self._keys_of(self.node.get("content"), touch=False)
            # dev/129: the loop is starting from code that already failed — in a
            # Play run or an earlier validation — and the traceback is on disk.
            # Round 0 re-runs it (start_from_current), so this line is the trail's
            # explanation of WHY it starts there; the correction gets the real
            # traceback from the run itself.
            said = failure_text.summary(recorded_failure["stderr"], limit=200)
            self.rounds_trace.append(
                f"starting from the code on the node, which failed at "
                f"{recorded_failure.get('origin') or 'a previous run'}"
                f"{' (' + str(recorded_failure.get('ranAt')) + ')' if recorded_failure.get('ranAt') else ''}"
                f": {kept_text.kept(said, self.previous_keys, 200, anew=True)}"
            )
            self.previous_error = kept_text.kept(
                recorded_failure["stderr"], self.previous_keys, agents_budgets.ERROR_CHARS, end=True, anew=True,
            )

    def _seed_from_carry_forward(self) -> None:
        carry_forward = self.carry_forward
        if isinstance(carry_forward, dict) and (carry_forward.get("error") or "").strip():
            # dev/131 (owner correction): a retry must not carry the SAME inputs.
            # When an earlier pass of this session already tried and failed, its
            # last candidate and the error it produced are the inputs this pass
            # starts from — so round 0 generates a CORRECTION, not another blank
            # first draft. (A node blocked on the user has no such input, which is
            # why only that case waits.)
            self.previous_attempt = (
                str(carry_forward.get("code") or "")[:6000] or self.previous_attempt
            )
            # Its end and its trail line are kept by the one rule for a kept
            # text (``kept_text.kept``), holding none of the keys the code it
            # carries names when the pass starts.
            self.previous_keys = self._keys_of(carry_forward.get("code"), touch=False)
            self.previous_error = kept_text.kept(
                carry_forward["error"], self.previous_keys, agents_budgets.ERROR_CHARS, end=True, anew=True,
            )
            self.refused = str(carry_forward.get("kind") or "") or None
            said = failure_text.summary(str(carry_forward["error"]), code=carry_forward.get("code"), limit=200)
            self.rounds_trace.append(
                "carrying forward the previous attempt's error: "
                + kept_text.kept(said, self.previous_keys, 200, anew=True)
            )

    # ── the loop ────────────────────────────────────────────────────────────

    def run(self):
        """The loop (the module docstring). A model call the rounds wait for
        ends within seconds once a Stop is pressed: a builder's, and a Dataset
        Finder's asked before the first round or after the last. A builder's,
        and the Finder's after the last round, end so once the node's budget
        is spent on the real clock too (:meth:`_calls_must_end`,
        ``providers.bounded``). Both end the rounds as they do between two of
        them: a Stop ends the rounds, nothing of the round in flight kept,
        and the budget ends them as its check before a round does. A Finder a
        bound ended after the last round found nothing: at a Stop the rounds
        end as stopped, and at the budget the node keeps its own failure
        (:meth:`_finish`)."""
        with agents_providers.bounded(self._calls_must_end):
            early = self._resolve_source_first()
        if early is not None:
            return early
        self.loop_started = self.clock()
        began = self._made_at if self.budget_stop == "session" else time.monotonic()
        self._calls_end_at = began + self.node_budget_s
        for round_index in range(self.max_rounds):
            if self.stopped is not None and self.stopped():
                # A Stop ends the rounds before the next one: the round in
                # flight finished and is recorded, as at the budget's end.
                return self._stopped()
            if round_index and (self.clock() - self.loop_started) >= self.node_budget_s:
                # dev/127: the budget is checked BEFORE a new round is dispatched,
                # so a round in flight always finishes and is recorded. dev/129:
                # this is now the NORMAL stop, which is why it is checked first.
                self._budget_spent()
                break
            self.rounds_used = round_index + 1
            yield "generation_round", {"round": self.rounds_used}
            self.use_current = bool(
                round_index == 0 and self.start_from_current and str(self.node.get("content") or "").strip()
            )
            self.declared, self.widgets = None, []
            self.grounded, self.found_no_file = None, False
            if self.use_current:
                self.candidate = str(self.node.get("content") or "")
            else:
                self._ended_by = None
                with agents_providers.bounded(self._calls_must_end):
                    status, text, child = self.run_delegate(self._generation_inputs(), refused=self.refused)
                self.delegations.append(child)
                if status != "ok":
                    self._ended_by_a_bound(text)
                    if self._ended_by == STOPPED:
                        # A Stop ended the builder's call: the rounds before
                        # it stay, as at a Stop between two rounds.
                        return self._stopped()
                    if self._ended_by == "budget":
                        # The budget ran out while the builder wrote.
                        self._budget_spent()
                    else:
                        self._generation_failed(text)
                    break
                # A chart's or a map's reply that declares widgets gives its
                # document as a value: the candidate is that document's text.
                self.candidate = content.extract_node_content(text, document=workflow_spec.content_kind(
                    self.node_type, self.loop_templates) == workflow_spec.CONTENT_KIND_GRAMMAR)
                self.declared = content.declared_widgets(text)
            token = None
            for stage in (
                self._one_line_answer,
                self._source_gate,
                self._input_contract_gate,
                self._dashboard_gate,
                self._widgets_gate,
                self._repeat_check,
                self._map_edits_gate,
                self._before_the_run,
                self._validate,
                self._skipped_edits_check,
                self._document_check,
                self._load_check,
                self._absent_output_check,
                self._empty_result_check,
                self._record_round,
            ):
                token = yield from stage()
                if token is not None:
                    break
            if isinstance(token, dict):
                return token
            if token == BREAK:
                break
        if (self.verdict_result or {}).get("verdict", "fail") == "fail" and self.stopped is not None and self.stopped():
            # A Stop during the last round, or one that ended the rounds:
            # stopped all the same. Code that passed lands as it passed.
            return self._stopped()
        self._ended_by = None
        with agents_providers.bounded(self._calls_must_end):
            outcome = self._finish()
        return self._stopped() if self._ended_by == STOPPED else outcome

    # ── stage: generation ───────────────────────────────────────────────────

    def _dataflow_block(self) -> str | None:
        """The dataflow block of this node's content-mode runs, composed on the
        first: with the datasets of the grounding base when the caller read
        them, else as the acting user reads the Data Catalog. A caller with its
        own delegate runner hands its runs the block itself."""
        if self.dataflow_block is None:
            self.dataflow_block = agents_dataflow_block.compose(
                self.user_key, self.project_id, node_type=self.node_type,
                datasets=(self.grounding_base or {}).get("dataflow_datasets"), user=self.acting_user,
                keys=agents_grounding._keys_of(self.grounding_base, self.user_key, self.acting_user),
            ) or ""
        return self.dataflow_block or None

    def _generation_inputs(self) -> dict:
        inputs = {
            "nodeType": self.node_type,
            "intent": self.node.get("goal"),
            "nodeContext": node_context.compose_node_context(
                self.user_key, self.project_id, self.spec, self.node_id, reader=self.acting_user,
            ),
        }
        if self.is_data_loading and self.grounding_ctx is not None:
            # dev/114's seventh DEC-063 application, on every caller.
            inputs["sourceGrounding"] = agents_grounding._source_grounding_inputs(self.grounding_ctx)
            confirmed = source_grounding.picks_listed(self.confirmed_source, self.grounding_ctx)
            if confirmed is not None:
                # dev/126: the source the USER confirmed on this node —
                # handed over, not inferred from what was verified once; of
                # its picks, those the Data Catalog lists.
                inputs["sourceGrounding"]["confirmedSource"] = confirmed
        if self.arg_contract.get("kind") != input_contract.KIND_NONE:
            # dev/128 (DEC-063, ninth application): the shape of the inputs, per
            # node, on the first generation and on every correction. An Autark
            # document draws them by name, as its check holds it to.
            inputs["inputContract"] = self.arg_contract
            arriving = self._tables_arriving()
            if arriving is not None and arriving.tables:
                inputs["inputContract"] = {**self.arg_contract, "tables": document_validation.tables_by_place(
                    arriving.tables, upstream_schema.TRIED_ROWS_CHARS)}
        if self.extra_inputs:
            inputs.update({k: v for k, v in self.extra_inputs.items() if k not in inputs})
        if self.previous_attempt is not None or (self.previous_error or "").strip():
            # The NCB instruction's self-correction contract: fix
            # precisely the failure, grounded in the real traceback.
            # dev/131: a carried-forward error with no code (a prose
            # decline, a refusal that named no candidate) still rides —
            # the error IS the new input. Its start, kept by the one rule for
            # a kept text (``kept_text.kept``), holding none of the keys it is
            # kept without (:meth:`_failed_keys`).
            inputs["validationError"] = kept_text.kept(
                self.previous_error, self._failed_keys(), agents_budgets.ERROR_CHARS, anew=True,
            )
            if self.previous_attempt is not None:
                inputs["previousAttempt"] = self.previous_attempt[:6000]
                # The widgets that attempt declared beside its code, no more
                # than a node holds, and none past the attempt's own bound.
                widgets = self.previous_widgets[:widget_grammar.MAX_WIDGETS]
                if widgets and len(json.dumps(widgets, ensure_ascii=False, default=str)) <= 6000:
                    inputs["previousWidgets"] = widgets
            if self.url_evidence:
                inputs["urlEvidence"] = self.url_evidence
        return inputs

    def _calls_must_end(self) -> bool:
        """Whether a model call the rounds wait for must end
        (``providers.bounded``, asked only on the thread that makes it): a
        Stop was pressed, *stopped* read at most every :data:`STOP_READ_S`, as
        Build & validate's reads the dataflow, or, once the rounds began, the
        node's budget is spent on the real clock. Notes which
        (``_ended_by``)."""
        now = time.monotonic()
        if self.stopped is not None and not self._stop_seen and now >= self._stop_read_next:
            self._stop_read_next = now + STOP_READ_S
            self._stop_seen = bool(self.stopped())
        if self._stop_seen:
            self._ended_by = STOPPED
            return True
        if self._calls_end_at is not None and now >= self._calls_end_at:
            self._ended_by = "budget"
            return True
        return False

    def _ended_by_a_bound(self, text) -> None:
        """The builder's call failed with *text*, or the Dataset Finder asked
        after the last round answered with it: when a bound ended it
        (``providers.CallEnded``, ``call.ended``'s words in the delegate's
        failure or the Finder's answer) before the rounds' own said why, as a
        Solve's batch reads its Stop more often than the rounds read theirs,
        the rounds read theirs again now (:meth:`_calls_must_end`), and else
        the time their work had ran out, the session's when the batch's
        deadline ended it. So a Stop or the clock ends the rounds as it does
        between two of them, never as a failure of the builder's or of the
        Finder's."""
        if self._ended_by is not None or agent_text.message("call.ended") not in str(text or ""):
            return
        self._stop_read_next = 0.0
        if not self._calls_must_end():
            self._ended_by = "budget"

    def _budget_spent(self) -> None:
        """The rounds end on the budget, whose stop (``budget_stop``) the
        trail names with its seconds."""
        self.stopped_by = self.budget_stop
        self.rounds_trace.append(
            f"stopped after round {self.rounds_used}: "
            f"{contracts.STOPPED_BY_PHRASES.get(self.stopped_by, self.stopped_by)} "
            f"({self.node_budget_s}s)"
        )

    def _generation_failed(self, text) -> None:
        # The builder's failure, kept by the one rule for a kept text: it
        # holds none of the keys the round's failures are kept without.
        self.verdict_result = {
            "verdict": "fail",
            "evidence": {"kind": "generation-error", "detail": kept_text.kept(text, self._failed_keys(), 300, anew=True)},
        }
        self.attempts.append({
            "round": self.rounds_used, "verdict": "fail", "kind": "generation-error",
            "detail": kept_text.kept(text, self._failed_keys(), agents_budgets.ATTEMPT_DETAIL_CHARS, anew=True),
        })
        self.stopped_by = "generation"

    # ── the shared "this round failed" record ───────────────────────────────

    def _record_failed_round(self, kind: str, refusal: str, *, trace: str | None = None,
                             trace_limit: int = 200, source: str | None = None,
                             prose: bool = False, keys=None, anew: bool = False):
        """Set the round's verdict, relay it, write the trace line and the
        attempt; the caller decides what the next round carries. Each keeps
        the refusal's start by the one rule for a kept text
        (``kept_text.kept``), holding none of *keys*, those of the run whose
        failure it tells of, or with *anew*, for a refusal that quotes a text
        kept before, those looked up since."""
        self.verdict_result = {
            "verdict": "fail",
            "evidence": {"kind": kind, "detail": kept_text.kept(refusal, keys, agents_budgets.ERROR_CHARS, anew=anew)},
        }
        yield "round_verdict", {"round": self.rounds_used, "verdict": "fail"}
        self.rounds_trace.append(
            f"round {self.rounds_used}: fail "
            f"({trace if trace is not None else kept_text.kept(refusal, keys, trace_limit, anew=anew)})"
        )
        attempt = {
            "round": self.rounds_used, "contentSha256": agents_rounds._content_sha(self.candidate),
            "verdict": "fail", "kind": kind,
            "detail": kept_text.kept(refusal, keys, agents_budgets.ATTEMPT_DETAIL_CHARS, anew=anew),
            "source": source or (self.start_source if self.use_current else "generated"),
            **agents_rounds._attempt_code_field(self.candidate, prose=prose),
        }
        self.attempts.append(attempt)
        return attempt

    def _carry(self) -> None:
        """The next round corrects the one :meth:`_record_failed_round`
        recorded: it carries the round's code, its refusal as the record
        keeps it, and the keys the refusal is kept without: the round's, the
        last run's for a check before the run."""
        evidence = (self.verdict_result or {}).get("evidence") or {}
        self.previous_attempt = self.candidate
        self.previous_widgets = self._declared_list()
        self.previous_error = str(evidence.get("detail") or "")
        self.previous_keys = self.secrets
        self.refused = evidence.get("kind")
        self.url_evidence = []

    def _declared_list(self) -> list:
        """The widgets the round's reply declares, as written: a list, or
        none."""
        return list(self.declared) if isinstance(self.declared, list) else []

    def _quotes_inputs(self) -> bool:
        """Whether the node has rows of its inputs (``upstreamOutputs``),
        kept before the round, which a refusal of what the round made quotes:
        the loop then keeps that refusal by the one rule's *anew*
        (:meth:`_record_failed_round`), so nothing in it is taken out in
        place."""
        return bool((self.extra_inputs or {}).get("upstreamOutputs"))

    # ── stages: gates before the sandbox ────────────────────────────────────

    def _one_line_answer(self):
        """The content builder may answer in one line instead of writing code,
        as its content mode and every refusal of a round offer. That line is
        read here, before any gate or the sandbox, on every node whose content
        is code: a data-loading node's answer declines, naming what its source
        needs, and any other node's says why the node cannot be done, such as
        two inputs that cannot be joined. Either ends the loop. The code on
        the node, which round 0 may run, is the user's own and never an
        answer, and a chart's or a map's document is read by
        :meth:`_document_check`."""
        if self.use_current:
            return None
        if workflow_spec.content_kind(self.node_type, self.loop_templates) != workflow_spec.CONTENT_KIND_CODE:
            return None
        answered = agents_rounds._one_line_answer(self.candidate, data_loading=self.is_data_loading)
        if answered is None:
            return None
        kind, detail = answered
        return (yield from self._stop_on_the_answer(kind, detail))

    def _stop_on_the_answer(self, kind: str, detail: str):
        """Record the builder's one-line answer as the round's attempt, in its
        words and as prose, and end the loop: the same builder asked again
        with the same inputs only repeats it. A decline names an input nobody
        in this loop can supply (a key, a path, a URL), so the user is the
        correction, and when it is about a credential and the failed attempt
        named a host, the remedy is concrete (dev/116): add a connection key
        for that host, or use the saved one."""
        attempt = yield from self._record_failed_round(kind, detail, trace_limit=160, prose=True)
        if kind == agents_rounds.ONE_LINE_ANSWER_KIND:
            self.stopped_by = "answer"
            return BREAK
        remedy = agents_rounds._decline_remedy(self.candidate, self.previous_attempt, self.grounding_ctx)
        if remedy:
            self.verdict_result["evidence"]["remedy"] = remedy
            attempt["remedy"] = remedy
        self.stopped_by = "decline"
        return BREAK

    def _source_gate(self):
        """DEC-072: the gate runs BEFORE the sandbox does — a fabricated path
        or an unverified URL never executes, and the refusal is the error
        the next round corrects."""
        if self.grounding_ctx is None:
            return None
        gate = source_grounding.check_grounding(
            self.candidate, self.grounding_ctx.code_engine or "python", self.grounding_ctx,
        )
        if gate.ok:
            self.grounded = gate
            return None
        if not self.use_current and agents_rounds._is_prose_decline(self.candidate):
            # The delegate followed its rule ("return a one-line explanation
            # of what source is missing instead of code") in a line
            # :meth:`_one_line_answer` leaves to this gate: on a node whose
            # content is no code, or a line Python reads. Record ITS words as
            # the attempt, not a gate verdict on prose (dev/115 field fix,
            # 2026-09-08).
            return (yield from self._stop_on_the_answer(
                "source-missing", agent_text.message("solve.builder-declined", decline=self.candidate.strip()),
            ))
        refusal = source_grounding.refusal_text(gate, self.grounding_ctx)
        kind = source_grounding.failure_kind(gate)
        # dev/127: what was refused, verbatim — the literal the gate named is
        # IN this text, so showing it is the point.
        yield from self._record_failed_round(kind, refusal, trace_limit=160)
        self._carry()
        return CONTINUE

    def _before_the_run(self):
        """The caller's last check of the round's code before the sandbox
        runs it (*before_run*): an outcome that ends the loop with nothing
        run, such as a loader whose dataset waits for the dataflow owner's
        answer (``loader_datasets.before_the_run``), or None."""
        yield from ()
        return self.before_run(self) if self.before_run is not None else None

    def _input_contract_gate(self):
        """dev/128: the shape gate, beside the DEC-072 source gate and before
        the sandbox. A gathered input, a list, used as a frame is provably wrong
        (a list has no such attribute), so the round fails HERE, for free,
        with the slot table as its correction instead of a library's
        AttributeError three minutes later."""
        violation = input_contract.check(self.candidate, self.arg_contract)
        if violation is None:
            return None
        refusal = input_contract.refusal_text(self.arg_contract, violation)
        yield from self._record_failed_round("input-contract", refusal)
        self._carry()
        return CONTINUE

    def _map_edits_gate(self):
        """A Map Editor node's code is held to what the node reads, and to a
        call a run takes, before the sandbox runs it: code it refuses
        (``map_edits.refusal``) fails the round, in words the correction gets,
        and sent again is a repeat (:meth:`_repeat_check`), as code whose run
        failed is. The code on the node, which round 0 may run, is the user's
        own and is never refused."""
        if self.use_current:
            return None
        refusal = map_edits.refusal(self.user_key, self.project_id, self.node_type, self.candidate)
        if refusal is None:
            return None
        yield from self._record_failed_round(map_edits.KIND, refusal)
        self._carry()
        return CONTINUE

    def _dashboard_gate(self):
        """A pinned tile's spec is held to what its dashboard publishes, before
        the sandbox runs it: a spec that loads its own data fails the round,
        and the loop ends there, since its remedy, a node upstream that loads
        the data, is one Solve cannot add. The code on the node, which round 0
        may run, is the user's own and is never refused."""
        if self.use_current:
            return None
        refusal = dashboards.refusal(self.user_key, self.project_id, self.node, self.candidate)
        if refusal is None:
            return None
        yield from self._record_failed_round(dashboards.KIND, refusal)
        self.stopped_by = "blocker"
        return BREAK

    def _template_entry(self) -> dict:
        """The roster's row of the node's template, or one that names only
        its type."""
        available = self.available or {}
        return available.get(self.node_type) or available.get(
            agents_validation._strip_type_version(str(self.node_type or ""))) or {"id": str(self.node_type or "")}

    def _held_widgets(self) -> list:
        """The widgets the node holds, as the build took it."""
        return [w for w in (self.node.get("metadata") or {}).get("widgets") or [] if isinstance(w, dict)]

    def _widgets_gate(self):
        """The widgets the round's reply declares beside its code
        (``content.declared_widgets``), judged before the sandbox as a created
        node's are (``widget_grammar.content_widgets``), and, on a node whose
        content is code, each widget the code reads that the node neither
        holds nor declares: either fails the round, whose correction is told
        to declare the widget, never to ask the user for it. Those that pass
        are the round's (:attr:`widgets`): its run reads them and its code
        lands with them. A node whose template holds no widgets, and a chart's
        or a map's spec, whose document check reads only the widgets its node
        holds, are refused any, in words of their own, and their references
        are left to the run and that check. The code on the node, which round
        0 may run, is the user's own and declares nothing."""
        if self.use_current:
            return None
        entry = self._template_entry()
        if not entry.get("hasWidgets") and self.declared is None:
            return None
        held = self._held_widgets()
        # A reply that declares none reads no template.
        widgets, problems = widget_grammar.content_widgets(
            entry, self.declared, held,
            [] if widget_grammar.declares_none(self.declared) else template_widgets(self.user_key, self.project_id, entry),
        )
        code = workflow_spec.content_kind(self.node_type, self.loop_templates) == workflow_spec.CONTENT_KIND_CODE
        alone = bool(problems) and not (entry.get("hasWidgets") and code)
        if not problems and entry.get("hasWidgets") and code:
            names = {w.get("name") for w in [*held, *widgets]}
            problems = [agent_text.message("solve.widget-undeclared", widget=name)
                        for name in widget_names_in(self.candidate) if name not in names]
        if not problems:
            self.widgets = widgets
            return None
        refusal = "\n".join(problems) if alone else agent_text.message(
            "solve.widgets-refused", problems="\n".join(problems))
        yield from self._record_failed_round("widgets", refusal)
        self._carry()
        return CONTINUE

    def _repeat_check(self):
        """A repeat is judged AFTER the gates before it in :meth:`run`: a
        candidate they refuse keeps its own kind. dev/116 live fix
        (2026-09-09): the correction changed only
        comments or spacing — running it again would fail the same way. Not
        run; the next round is told so, in plain words. A round that declares
        other widgets than the one before is no repeat."""
        if self.use_current or self.previous_attempt is None:
            return None
        if not agents_rounds._same_code(self.candidate, self.previous_attempt):
            return None
        if self._declared_list() != self.previous_widgets:
            return None
        # What it says of the failure it repeats, a failure kept before, is
        # kept by the one rule for a kept text (``kept_text.kept``), holding
        # none of the keys that failure is kept without (:meth:`_failed_keys`).
        keys = self._failed_keys()
        detail = agent_text.message(
            "solve.repeated-attempt",
            previous_error=kept_text.kept(self.previous_error, keys, 400, anew=True),
        )
        yield from self._record_failed_round(
            "repeated-attempt", detail, trace="repeated the previous attempt", source="generated", keys=keys,
            anew=True,
        )
        self.repeats += 1
        if self.repeats >= agents_budgets.MAX_REPEATED_ATTEMPTS:
            # dev/129: a repeat no longer ends the loop — the owner asked
            # for as many retries as the budget affords. It ESCALATES: the
            # next round is told how many times it has repeated itself and
            # that it must change approach, not phrasing. Only an
            # implausible run of identical candidates stops the loop, so a
            # stuck model cannot spend fifteen minutes of provider calls.
            detail = agent_text.message("solve.repeated-attempt-escalated", repeats=self.repeats, detail=detail)
            self.previous_error = detail
            self.attempts[-1]["detail"] = kept_text.kept(
                detail, keys, agents_budgets.ATTEMPT_DETAIL_CHARS, anew=True,
            )
            if self.repeats >= agents_budgets.MAX_REPEATED_ATTEMPTS_HARD:
                self.stopped_by = "repeat"
                return BREAK
        self.previous_attempt = self.candidate
        self.previous_error = detail
        return CONTINUE  # url_evidence: unchanged — same request, same answer

    # ── stage: the sandbox ──────────────────────────────────────────────────

    def _with_widgets(self, node: dict) -> dict:
        """*node* holding the widgets the round declares (:attr:`widgets`)
        after its own."""
        if not self.widgets:
            return node
        held = [w for w in (node.get("metadata") or {}).get("widgets") or [] if isinstance(w, dict)]
        return {**node, "metadata": {**(node.get("metadata") or {}), "widgets": [*held, *self.widgets]}}

    def _round_spec(self) -> dict:
        """The dataflow the round runs: :attr:`spec`, its node holding the
        widgets the round declares (:meth:`_with_widgets`)."""
        if not self.widgets:
            return self.spec
        dataflow = dict(self.spec.get("dataflow") or {})
        dataflow["nodes"] = [
            self._with_widgets(n) if isinstance(n, dict) and n.get("id") == self.node_id else n
            for n in dataflow.get("nodes") or []
        ]
        return {**self.spec, "dataflow": dataflow}

    def _round_codes(self) -> list[str]:
        """The candidate's code and that of each node of the slice the run
        goes through (:meth:`_round_nodes`): the codes whose datasets and
        collections the run is handed, and no others."""
        return [code for _node, code in self._round_nodes()]

    def _round_nodes(self) -> list[tuple[dict, str]]:
        """Each node the run goes through, with its code as the run writes
        it: the node with the candidate as its code, then each node of the
        slice, the node and every node it reads from (``run_plan.ancestors``,
        as the runner takes it), all as the build took them (:attr:`spec`). A
        dataset widget's id is in no literal call before (node_run_code). A
        node of another branch does not run, so nothing only it reads is
        looked up, nor downloaded."""
        from utk_curio.backend.app.execution.run_plan import ancestors

        dataflow = self.spec.get("dataflow") or {}
        wanted = ancestors(self.node_id, [e for e in dataflow.get("edges") or [] if isinstance(e, dict)])
        candidate = {**self._with_widgets(self.node), "content": self.candidate}
        return [(candidate, node_run_code(candidate)), *(
            (n, node_run_code(n)) for n in dataflow.get("nodes") or [] if isinstance(n, dict) and n.get("id") in wanted
        )]

    def _round_dataset_paths(self):
        """``(paths, formats, problems)`` of the datasets the candidate and
        its slice read: *dataset_paths_fn* gives the paths and fills the
        formats, such as a layer group's entry naming its layers, and, when
        it takes ``unavailable``, the problems: why each dataset whose file
        failed to download could not be had. It runs on the thread the
        attempt runs on (:meth:`_dataset_look_up`), where a download of one
        says how far it has come."""
        if self.dataset_paths_fn is None:
            return None, None, None
        try:
            formats: dict = {}
            problems: dict = {}
            reasons = {"unavailable": problems} if _takes(self.dataset_paths_fn, "unavailable") else {}
            paths = self.dataset_paths_fn(self._round_codes(), formats, **reasons) or None
            return paths, formats or None, problems or None
        except Exception:
            return None, None, None

    def _round_collections(self):
        """``(collections, media_dir)`` of the collections the candidate and
        its slice read, from *collections_fn*, on this thread, the one that
        starts the attempt: the thread that runs it (:meth:`_validate_with`)
        holds no app context and serves no sign-in, so it is handed them and
        asks no database. ``(None, None)`` without *collections_fn*: the run
        looks them up itself (``validation.validate_candidate``)."""
        if self.collections_fn is None:
            return None, None
        try:
            collections, media_dir = self.collections_fn(self._round_codes())
            return dict(collections or {}), media_dir
        except Exception:
            return {}, None

    def _round_secrets(self):
        # dev/116: the connection keys THIS candidate names, resolved per round
        # so a correction that adopts curio_secret("<name>") runs with it.
        return self._keys_of(self.candidate)

    def _keys_of(self, code, *, touch: bool = True):
        """The connection keys *code* names, as a round resolves them: those
        a run of it is handed, and a failure of it is kept without. A look-up
        only to keep a failure (*touch* false) marks no key used, when the
        reader can tell."""
        if self.secrets_fn is None:
            return None
        try:
            quiet = {} if touch or not _takes(self.secrets_fn, "touch") else {"touch": False}
            return self.secrets_fn([str(code or "")], **quiet) or None
        except Exception:
            return None

    def _failed_keys(self):
        """The keys the previous error is kept and told without
        (:attr:`previous_keys`): those of the round it tells of, as that
        round was handed them, the last run's for a check before the run,
        or, for the failure a pass starts from, those its code names when
        the pass starts."""
        return self.previous_keys

    def _round_prior_outputs(self):
        # dev/118 commit 4: the outputs recorded for ancestors that passed
        # earlier in this batch stand in for their re-run (fresh per round).
        if self.prior_outputs_fn is None:
            return None
        try:
            return self.prior_outputs_fn() or None
        except Exception:
            return None

    def _dataset_look_up(self):
        """The round's lookup of its datasets' paths (:meth:`_round_dataset_paths`),
        for the thread the attempt runs on (:meth:`_validate_with`), which
        holds no app context and serves no sign-in: the app's context and the
        visitor the round serves are taken here, on the round's thread, and
        the lookup tells ``told(fields)`` how far each download on first use
        of a dataset has come, then that they are over, in the fields a run's
        event says (``left_out_files.progress_fields``). None without
        *dataset_paths_fn*."""
        if self.dataset_paths_fn is None:
            return None
        from utk_curio.backend.app.common import job_registry
        from utk_curio.backend.app.datasets.infrastructure import left_out_files
        from utk_curio.backend.app.projects import visitor_copies

        def look_up(told):
            def report(progress) -> None:
                told(left_out_files.progress_fields(progress))

            with left_out_files.reporting(report), left_out_files.downloading():
                return self._round_dataset_paths()

        return job_registry.in_app_context(visitor_copies.carrying(look_up))

    def _round_photos(self):
        """The photos of map tiles the round's code reads, and who asked for
        the Solve, whose turn and day their downloads take
        (``run_tiles.Photos``), for the thread the attempt runs on, as
        :meth:`_dataset_look_up` is: taken here, on the round's thread, and
        each looked up under :attr:`lookups` when a plan's Solve handed it."""
        from utk_curio.backend.app.execution import run_starter, run_tiles

        started_by = run_starter.of(self.acting_user)
        return run_tiles.photos_for(self.acting_user, self.project_id, started_by).carried(self.lookups)

    def _validate_with(self, prior, candidate_text, secret_values, collections, media_dir, *, look_up=None,
                       load_data=False):
        """Run the attempt on a thread of its own, relaying what it says as
        it goes. With *look_up* (:meth:`_dataset_look_up`), the thread first
        looks up the paths of the datasets the round reads, so the round says
        how far a download of one has come while it waits, as it says a
        model's weights' and a photo's map tiles'; without it, the attempt
        runs with the paths the round looked up before. The run reads the
        widgets the round declares (:meth:`_round_spec`). With *load_data*,
        it loads the candidate document's own data (:meth:`_load_check`)."""
        progress_queue: _queue.Queue = _queue.Queue()
        spec = self._round_spec()
        photos = self._round_photos()

        def _run_validation():
            try:
                if look_up is not None:
                    self.dataset_paths, self.dataset_formats, self.dataset_problems = look_up(
                        lambda fields: progress_queue.put(("download", self.node_id, fields))
                    )
                result = agents_validation.validate_candidate(
                    self.user_key, self.project_id, spec, self.node_id, candidate_text,
                    session_id=self.artifact_session,
                    exec_fn=self.exec_fn,
                    available_templates=self.available,
                    dataset_paths=self.dataset_paths,
                    dataset_formats=self.dataset_formats,
                    dataset_problems=self.dataset_problems,
                    exec_user_key=self.exec_user_key,
                    secrets=secret_values,
                    prior_outputs=prior,
                    templates=self.loop_templates,
                    acting_user=self.acting_user,
                    keep_stdout=True,
                    collections=collections,
                    media_dir=media_dir,
                    progress=lambda nid, i, total: progress_queue.put(
                        ("progress", nid, i, total)
                    ),
                    # How far each download on first use of what a node of
                    # the slice reads has come, as a run on the server says it.
                    downloads=lambda nid, fields: progress_queue.put(("download", nid, fields)),
                    download_failures=self.download_failures,
                    photos=photos,
                    load_data=load_data,
                )
            except Exception as exc:  # the validator must never kill the stream
                agents_providers.log_failure(f"a round's run of node {self.node_id}", exc, self.config)
                said = provider_config.redact_error(exc, self.config)
                result = {
                    "verdict": "infrastructure",
                    "evidence": {"kind": "infrastructure", "detail": kept_text.kept(said, secret_values, 300)},
                }
            except BaseException as exc:
                # What no Exception handler takes, such as the refusal of a
                # test's network guard, ended this thread with nothing handed
                # over, and the stream below waited for it for ever. It goes
                # to the stream, which raises it where it waits.
                progress_queue.put(("raised", exc))
                raise
            progress_queue.put(("done", result))

        thread = threading.Thread(target=sink_keys.carrying(_run_validation))
        thread.start()
        while True:
            item = progress_queue.get()
            if item[0] == "progress":
                _, nid, index, total = item
                yield "node_executed", {"nodeId": nid, "index": index, "total": total}
                continue
            if item[0] == "download":
                _, nid, fields = item
                yield "node_download", {"nodeId": nid, **fields}
                continue
            thread.join(timeout=5)
            if item[0] == "raised":
                raise item[1]
            return item[1]

    def _validate(self):
        """The candidate runs with ITS dataset paths, collections, connection
        keys and the batch's prior outputs; a vanished reused input re-runs
        the slice whole, once, silently. The paths are looked up on the
        thread the attempt runs on, which says how far a download of a
        dataset has come (:meth:`_dataset_look_up`)."""
        self.dataset_paths = self.dataset_formats = self.dataset_problems = None
        self.collections, self.media_dir = self._round_collections()
        self.secrets = self._round_secrets()
        self.reuse_retried = False
        self.verdict_result = yield from self._attempt(look_up=self._dataset_look_up())
        return None

    def _attempt(self, **how):
        """One run of the round's candidate, *how* as :meth:`_validate_with`
        takes it, and what it printed and put out kept for the checks."""
        prior_outputs = self._round_prior_outputs()
        given = (self.candidate, self.secrets, self.collections, self.media_dir)
        result = yield from self._validate_with(prior_outputs, *given, **how)
        if prior_outputs and agents_session._looks_like_a_vanished_reused_input(result):
            # A reused artifact is gone (the sandbox store moved on): that is
            # not the candidate's fault. Once, silently, the slice runs whole,
            # with the paths the attempt looked up.
            result = yield from self._validate_with(None, *given, **{**how, "look_up": None})
            self.reuse_retried = True
        self.round_stdout = result.pop("stdout", None)
        self.round_outputs = result.pop("outputs", None) or {}
        return result

    def _skipped_edits_check(self):
        """The Map Editor step skips an edit that names ids no feature has, or
        whose area the map cannot draw, says so, and its run goes on, so a
        node an agent filled with such edits passes the sandbox. The round
        fails on the step's own lines, read from the run's whole output,
        however much comes after them. The code on the node is the user's own
        and is never refused."""
        stdout, self.round_stdout = self.round_stdout, None
        if self.use_current or not stdout or self.verdict_result.get("verdict") != "pass":
            return None
        if not map_edits.is_map_edits(self.user_key, self.project_id, self.node_type):
            return None
        refusals = []
        made_up = map_edits.made_up_ids(stdout)
        if made_up:
            refusals.append(map_edits.made_up_ids_refusal(made_up))
        refused = map_edits.refused_areas(stdout)
        if refused:
            refusals.append(map_edits.refused_areas_refusal(refused))
        if not refusals:
            return None
        refusal = "\n\n".join(refusals)
        yield from self._record_failed_round(map_edits.KIND, refusal, keys=self.secrets)
        self._carry()
        return CONTINUE

    # ── stages: verdicts the sandbox cannot give ────────────────────────────

    def _document_check(self):
        """dev/129: the sandbox cannot RUN a Vega or AUTK document, which is
        not the same as being unable to CHECK it. An invalid document is a
        failed round like any other — the validator's message is the
        correction — and a valid one is written with a stronger, still
        truthful claim than "no code to run". dev/134: routed by the roster's
        own grammarId, and checked against the columns this node's input
        actually has, the same rows the generation request was handed
        (DEC-063), and the names it reads its inputs by, where the graph and
        those rows say them (``input_contract.input_names``), and, for an
        Autark document, the tables they give it, where the documents above
        say them or the steps above ran (:meth:`_tables_arriving`), which the
        evidence says (``tablesKnown``). The roster's own
        row only: an unknown kind is not passive."""
        if self.verdict_result.get("verdict") != "not-executable" or not str(self.candidate or "").strip():
            return None
        if self.verdict_result["evidence"].get("browserInput"):
            return (yield from self._failure_of_its_last_run())
        grammar_id = workflow_spec.grammar_id_of(self.node_type, self.loop_templates)
        arriving = self._tables_arriving()
        # #662: checked as it runs, its references resolved the way the canvas
        # resolves them before it draws: widgets, input chips, and in a
        # Vega-Lite spec a column's name escaped where it reads a field,
        # by the grammar the document is checked in.
        resolved, unresolved = self._resolved_document(document_validation.grammar_of(self.node_type, grammar_id))
        if unresolved:
            yield from self._record_failed_round("document-invalid", unresolved, keys=self.secrets)
            self._carry()
            return CONTINUE
        roster_row = (self.loop_templates or {}).get(str(self.node_type).split("@", 1)[0]) or {}
        upstream = (self.extra_inputs or {}).get("upstreamOutputs")
        document = document_validation.validate(
            self.node_type, resolved,
            grammar_id=grammar_id,
            content_kind=roster_row.get("contentKind"),
            columns=upstream_schema.columns_of(upstream),
            geometry_columns=upstream_schema.geometry_columns_of(upstream),
            inputs=input_contract.input_names(self.arg_contract),
            arriving=arriving,
        )
        if document["status"] == document_validation.STATUS_INVALID:
            refusal = document_validation.refusal_text(
                self.node_type, document,
                grammar_id=grammar_id,
            )
            yield from self._record_failed_round(
                "document-invalid", refusal, keys=self.secrets, anew=self._quotes_inputs(),
            )
            self._carry()
            return CONTINUE
        evidence = self.verdict_result.setdefault("evidence", {})
        if document["status"] == document_validation.STATUS_VALID:
            token = yield from self._empty_render_check()
            if token is not None:
                return token
            evidence["documentValidated"] = document_validation.canonical_suffix(self.node_type)
            if arriving is not None:
                evidence["tablesKnown"] = True
        else:
            evidence["documentUnchecked"] = kept_text.kept(
                document.get("why"), self.secrets, 300, anew=self._quotes_inputs(),
            )
            evidence["documentPassive"] = bool(document.get("passive"))
        return None

    def _failure_of_its_last_run(self):
        """Code that reads what only a browser makes runs nowhere here, and has
        no verdict. But the node's own, which a run of the dataflow failed on,
        failed: the round says with what, and the next corrects it."""
        failed = self.use_current and (self.recorded_failure or agents_rounds.recorded_failure(
            self.user_key, self.project_id, self.node_id, self.candidate, asker=self.acting_user))
        if not failed or not failed.get("stderr"):
            return None
        said = kept_text.kept(failed["stderr"], self.secrets, agents_budgets.ERROR_CHARS, end=True, anew=True)
        yield from self._record_failed_round(
            "execution-error", said, trace=failure_text.summary(said, limit=200), keys=self.secrets)
        self._carry()
        return CONTINUE

    def _holds_autark(self, node_type) -> bool:
        return document_validation.holds_autark(
            node_type, workflow_spec.grammar_id_of(str(node_type or ""), self.loop_templates))

    def _tables_arriving(self) -> autk_spec_kind.Arriving | None:
        """The tables the input of an Autark node gives it, None where they are
        not known (``fed_tables.arriving``) and for any other node: asked once,
        since nothing above the node changes as its rounds go."""
        if self._arriving is _NOT_ASKED:
            try:
                self._arriving = agents_fed_tables.arriving(self) if self._holds_autark(self.node_type) else None
            except Exception:  # noqa: BLE001 - what cannot be read or named says nothing of a table
                log.warning("The tables above node %s were not read", self.node_id, exc_info=True)
                self._arriving = None
        return self._arriving

    def _below_a_browsers_work(self) -> bool:
        """Whether a node above this one hands on what only a browser makes: an
        Autark document that computes, or draws and loads. A run through the
        node stands that node's input in for it."""
        graph = workflow_spec.parse_workflow_dict(self.spec or {}, templates=self.loop_templates)
        above = run_plan.ancestors(self.node_id, graph.edges) - {self.node_id}
        return any(node.id in above and self._holds_autark(node.raw_type)
                   and autk_spec_kind.only_a_browser_makes(node.content) for node in graph.nodes)

    def _load_check(self):
        """A valid Autark document's own data, loaded before its node is called
        solved, once a round, as its page has the server load it
        (``runner.run_through_node``): a document whose file is not there, or
        holds nothing of the area it names, is valid and draws nothing. A load
        that fails is a failed round, with its reason. A document that only
        loads data ran, then, and what it loads is its node's output, which
        the nodes below it are run on. One that also draws or computes stays
        one only a browser runs, its data known to load. A load that reads
        what only a browser makes above it is not made, nor is any on a server
        that cannot compile one, as its page's runs then cannot."""
        evidence = self.verdict_result.get("evidence") or {}
        if not document_validated(self.verdict_result.get("verdict"), evidence) or not self._holds_autark(self.node_type):
            return None
        resolved, _unresolved = self._resolved_document()
        if not autk_spec_kind.loads_data(resolved) or not autk_data_compiler.is_here() or (
                autk_spec_kind.reads_input_tables({"content": resolved}) and self._below_a_browsers_work()):
            return None
        loaded = yield from self._attempt(load_data=True)
        if loaded["verdict"] == "pass" and autk_spec_kind.classify_autk_spec_string(resolved) != "data":
            evidence["dataLoaded"] = True
            return None
        if loaded["verdict"] == "pass":
            loaded["evidence"]["documentValidated"] = evidence["documentValidated"]
        self.verdict_result = loaded
        return None

    def _resolved_document(self, grammar: str | None = None) -> tuple[str, str | None]:
        """The candidate document, written in *grammar*, with its references
        resolved against this node in the saved spec, and why one cannot be, or
        None. A document with no references is itself. A layer chip of an input
        known to hold one table names that table, as its page does
        (:meth:`_tables_arriving`)."""
        candidate = str(self.candidate or "")
        if "[!!" not in candidate:
            return candidate, None
        # Each template's label, so an untitled input from no box is named in
        # the scenario chips as its canvas header names it.
        labels = {
            template_id: row.get("label") or ""
            for template_id, row in (self.available or {}).items() if isinstance(row, dict)
        }
        spec = workflow_spec.parse_workflow_dict(self.spec or {}, labels=labels)
        node = next((n for n in spec.nodes if n.id == self.node_id), None)
        if node is None:
            return candidate, None
        known = self._tables_arriving()
        held = {slot: {"dataType": kind} for slot, kind in zip(spec.input_slots(self.node_id), known.kinds if known else ()) if kind}
        try:
            return spec.node_code(node, "json", candidate, grammar, picked=held), None
        except workflow_spec.CodeReferenceError as exc:
            return candidate, agent_text.message("solve.document-references-unresolved", exc=exc)

    def _empty_render_check(self):
        """dev/136: a valid document is not a drawn picture. When the node's
        last RENDER drew nothing and the document on it is the one that drew
        nothing, passing here would end the loop on a chart the user is looking
        at empty — the owner's report. The recorded render failure becomes this
        round's verdict instead."""
        recorded_failure = self.recorded_failure
        render_cause = (
            result_shape.empty_render_cause((recorded_failure or {}).get("kind"))
            if self.use_current and isinstance(recorded_failure, dict) else None
        )
        if render_cause is None:
            return None
        upstream_rows = (self.extra_inputs or {}).get("upstreamOutputs")
        refusal = result_shape.empty_render_refusal(
            message=str((recorded_failure or {}).get("stderr") or ""),
            cause=render_cause,
            upstream_outputs=upstream_rows,
        )
        # The refusal quotes the render's record, kept before: what the loop
        # keeps of it holds none of the round's keys (``kept_text.kept``).
        if not result_shape.is_document_at_fault(render_cause):
            # Nothing arrived, so no document could have drawn
            # anything: dev/133's rule, applied to a picture. The
            # node WAITS on its upstream (dev/118's vocabulary) and
            # its document is left exactly as it is.
            return {
                "verdict": "fail",
                "evidence": {
                    "kind": contracts.EMPTY_RENDER_KIND,
                    "detail": kept_text.kept(refusal, self.secrets, agents_budgets.ERROR_CHARS, anew=True),
                    "upstreamEmpty": True,
                },
                "rounds": self.rounds_used,
                "candidate": self.candidate,
                "delegations": self.delegations,
                "roundsTrace": self.rounds_trace + [
                    f"round {self.rounds_used}: the document is valid and its "
                    "last render drew nothing, as its input was empty"
                ],
                "attempts": self.attempts + [{
                    "round": self.rounds_used,
                    "contentSha256": agents_rounds._content_sha(self.candidate),
                    "verdict": "fail", "kind": contracts.EMPTY_RENDER_KIND,
                    "detail": kept_text.kept(refusal, self.secrets, agents_budgets.ATTEMPT_DETAIL_CHARS, anew=True),
                    "source": "current content",
                    **agents_rounds._attempt_code_field(self.candidate),
                }],
                "stoppedBy": "blocker",
            }
        yield from self._record_failed_round(
            contracts.EMPTY_RENDER_KIND, refusal, source="current content", keys=self.secrets, anew=True,
        )
        self._carry()
        return CONTINUE

    def _absent_output_check(self):
        """dev/138: the run passed and produced NO output — `return None`
        types as "null", which read as success in three places at once. The
        journal and the consumer type check now name it too; here it becomes
        the round's own verdict, with the node's own conclusion quoted back
        and the decline path named."""
        if self.verdict_result.get("verdict") != "pass":
            return None
        from utk_curio.backend.app.execution import runtime_journal as _journal

        produced = (self.verdict_result.get("evidence") or {}).get("output") or {}
        if not _journal.is_absent_output(produced):
            return None
        refusal = result_shape.absent_output_refusal(
            code=self.candidate,
            output_data_type=str(
                (self.verdict_result.get("evidence") or {}).get("outputDataType") or ""
            ),
            upstream_outputs=(self.extra_inputs or {}).get("upstreamOutputs"),
        )
        yield from self._record_failed_round("empty-result", refusal, keys=self.secrets, anew=self._quotes_inputs())
        self._carry()
        return CONTINUE

    def _empty_result_check(self):
        """dev/133: "it ran" is not "it worked". A node that produced a
        countable result with NO rows in it, out of inputs that had rows,
        destroyed the dataflow's data — the owner's `e72c7080` joined
        community-area numbers to census-tract ids, ran clean in 45 ms, and
        left the pool and the chart empty while the chat said solved. The
        check is silent whenever it cannot attribute the emptiness."""
        if self.verdict_result.get("verdict") != "pass" or self.result_summary_fn is None:
            return None
        summary = self._summary_of((self.verdict_result.get("evidence") or {}).get("output"))
        # dev/137 (dev/133's own F1): a result can be non-empty and still
        # contain nothing. A `how="left"` join on keys that cannot match
        # keeps its rows and fills the other side with nulls — the row
        # count passes, the field check passes (the column exists), and
        # every plot below is empty. An all-null column this node CREATED
        # is the same verdict as no rows at all.
        null_created = self._columns_emptied(summary)
        if not null_created and not result_shape.is_empty(summary):
            return None
        upstream_rows = self._inputs_read()
        if null_created and result_shape.inputs_had_rows(upstream_rows) is not False:
            refusal = result_shape.null_refusal_text(
                columns=null_created,
                summary=summary,
                upstream_outputs=upstream_rows,
            )
            yield from self._record_failed_round("empty-result", refusal, keys=self.secrets, anew=bool(upstream_rows))
            self._carry()
            return CONTINUE
        if result_shape.is_empty(summary) and (
            result_shape.inputs_had_rows(upstream_rows) is not False
        ):
            refusal = result_shape.refusal_text(
                summary=summary,
                upstream_outputs=upstream_rows,
                output_data_type=str(
                    (self.verdict_result.get("evidence") or {}).get("outputDataType") or ""
                ),
            )
            yield from self._record_failed_round("empty-result", refusal, keys=self.secrets, anew=bool(upstream_rows))
            self._carry()
            return CONTINUE
        return None

    def _columns_emptied(self, summary: dict | None) -> list[str]:
        """The all-null columns of a result with rows that are the round's
        doing (``result_shape.created_null_columns``). One an input holds null
        came so, and so did one the datasets its code reads hold null in
        their own first rows: example 01's loader returns the labels' empty
        ``description`` whole. Of any other, the code answers for those it
        wrote or may have emptied. Code that reads an input the dataflow does
        not show answers for every one."""
        if result_shape.is_empty(summary) or not result_shape.null_columns(summary):
            return []
        inputs, code = self._inputs_read(), node_run_code({**self.node, "content": self.candidate})
        if not inputs and re.search(r"\binput_\d", code):
            code = None
        emptied = result_shape.created_null_columns(summary, inputs, code=code)
        return emptied and result_shape.created_null_columns(
            summary, inputs, sources=self._datasets_read(), code=code)

    def _summary_of(self, output: dict | None) -> dict | None:
        """What the stored *output* of a node holds, None when nothing says."""
        try:
            return self.result_summary_fn(output["path"]) if (output or {}).get("path") else None
        except Exception:  # noqa: BLE001 - a shape we cannot read is not a failure
            return None

    def _inputs_read(self) -> list[dict]:
        """A row of each input of the node, with its ``schema`` when something
        says it: those the loop was handed, else those of the outputs the
        round's own run made, since Solve this node and Build & validate hand
        it none, and a Solve none of a node it did not run. Both are looked
        for through the nodes that hand on what they get
        (``session._upstream_outputs_for``)."""
        handed = [row for row in (self.extra_inputs or {}).get("upstreamOutputs") or () if isinstance(row, dict)]
        if handed and all(row.get("schema") for row in handed):
            return handed
        return agents_session._upstream_outputs_for(
            self.spec, self.node_id, {nid: {"output": output} for nid, output in self.round_outputs.items()},
            schema_fn=self.result_summary_fn) or handed

    def _datasets_read(self) -> list[dict]:
        """What each dataset the round's own code reads holds in its first
        rows (``DatasetPreviewService.first_rows``), as many as a preview of
        an input reads, summarized as an input is
        (``upstream_schema.table_of_rows``), without the saved keys of
        whoever asked, as its result is read: read by the paths the round
        looked up, a layer group's by its layers', for the account the
        rounds' runs are made for and the owners they read for
        (``runner.run_account``), as their results are read, on a thread
        that serves no request. The datasets its slice reads above the node
        are its inputs', which their rows describe. None of them when the
        keys cannot be read. A dataset whose read is refused, as one that
        cannot be made now, is described by none of its rows, as an unread
        one is, and the log says why in the refusal's words."""
        from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
        from utk_curio.backend.app.datasets.domain.layer_group import ids_read
        from utk_curio.backend.app.datasets.service import DatasetPreviewService
        from utk_curio.backend.app.execution.runner import ARTIFACT_PREVIEW_MAX_ROWS, run_account
        from utk_curio.sandbox.reads import ReadRefused

        paths = self.dataset_paths or {}
        formats = self.dataset_formats or {}
        reader = DatasetPreviewService()
        summaries: list[dict] = []
        code = node_run_code({**self.node, "content": self.candidate})
        try:
            keys = agents_grounding._saved_key_values(
                agents_grounding._keys_of(self.grounding_base, self.user_key, self.acting_user),
            )
        except Exception:  # noqa: BLE001 - no keys read, no dataset described
            return []
        account, owners = run_account(self.user_key, self.project_id, self.acting_user)
        for dataset_id in ids_read(dataset_ids_in_code(code), formats):
            if not paths.get(dataset_id):
                continue
            entry = formats.get(dataset_id)
            fmt = entry.get("format") if isinstance(entry, dict) else None
            try:
                rows = reader.first_rows(
                    paths[dataset_id], fmt, limit=ARTIFACT_PREVIEW_MAX_ROWS, account=account, owners=owners,
                )
            except ReadRefused as refused:
                log.warning("The first rows of %s were not read (%s): %s", dataset_id, refused.status, refused)
                continue
            summary = upstream_schema.table_of_rows(rows, keys)
            if summary is not None:
                summaries.append(summary)
        return summaries

    # ── stage: the round's record and what the next one carries ─────────────

    def _record_round(self):
        verdict_result = self.verdict_result
        yield "round_verdict", {
            "round": self.rounds_used, "verdict": verdict_result["verdict"],
        }
        round_evidence = (verdict_result.get("evidence") or {})
        # A document its grammar validated ran nothing and failed nothing: the
        # round says so, with no runner's reason it ran nothing.
        validated = document_validated(verdict_result["verdict"], round_evidence)
        self.rounds_trace.append(
            f"round {self.rounds_used}: {verdict_words(verdict_result['verdict'], round_evidence)}"
            + (
                # dev/127: the exception line, whole — this is the line that
                # reached the owner's chat as "round 2: execution-error — de".
                " (" + failure_text.summary(
                    round_evidence.get("stderrTail") or round_evidence.get("detail") or "",
                    code=self.candidate, limit=200,
                ) + ")"
                if verdict_result["verdict"] != "pass" and not validated
                else "" if validated
                else f", output {round_evidence.get('outputDataType') or '?'}"
            )
        )
        attempt = self._round_attempt(round_evidence)
        self.attempts.append(attempt)
        if verdict_result["verdict"] != "fail":
            # Any other verdict ends the loop and is why: it passed, the
            # sandbox could not run code, or the sandbox does not run this kind.
            self.stopped_by = "passed" if verdict_result["verdict"] == "pass" else verdict_result["verdict"]
            return BREAK
        if (
            round_evidence.get("kind") == "precondition"
            or round_evidence.get("upstreamEmpty")
            or round_evidence.get("downloadFailed")
        ):
            # dev/118: the runner refused the SLICE (bound, cycle), or an
            # upstream has no content yet — no correction of THIS content can
            # change that; one round says so. So does a file a node reads that
            # could not be downloaded on its first use: a round that tried
            # again would only download it again.
            self.stopped_by = "blocker"
            return BREAK
        if self.grounded is not None and round_evidence.get("kind") == "execution-error":
            # A file that is not there, whose path only the dataflow grounded:
            # the next round that keeps it is refused for its source, and a
            # last one asks for the node's source as that refusal does (_finish).
            self.found_no_file = source_grounding.found_no_file(
                self.grounded, round_evidence.get("stderrTail") or round_evidence.get("detail"), self.grounding_ctx)
        self.previous_attempt = self.candidate
        self.previous_widgets = self._declared_list()
        self.previous_error = round_evidence.get("stderrTail") or round_evidence.get("detail") or ""
        self.previous_keys = self.secrets
        self.refused = round_evidence.get("kind")
        self.url_evidence = agents_rounds._correction_url_evidence(
            self.candidate, self.previous_error, self.grounding_ctx)
        if self.url_evidence:
            # The endpoint's real answer joins the trail the card shows, so a
            # key-gated API reads as such instead of as a JSON decode error.
            attempt["endpointEvidence"] = agents_rounds._url_evidence_summary(self.url_evidence)
        return None

    def _round_attempt(self, round_evidence: dict) -> dict:
        verdict = self.verdict_result["verdict"]
        attempt = {
            "round": self.rounds_used,
            "contentSha256": agents_rounds._content_sha(self.candidate),
            "verdict": verdict,
            "kind": round_evidence.get("kind"),
            "source": self.start_source if self.use_current else "generated",
        }
        if document_validated(verdict, round_evidence):
            # Its grammar validated its document: the round ran nothing and
            # failed nothing, and says so, never the runner's reason that the
            # sandbox runs no code of its kind.
            attempt["documentValidated"] = round_evidence["documentValidated"]
        elif round_evidence.get("detail"):
            # Its start, holding none of the keys the round was handed
            # (``kept_text.kept``).
            attempt["detail"] = kept_text.kept(
                round_evidence["detail"], self.secrets, agents_budgets.ATTEMPT_DETAIL_CHARS,
            )
        if round_evidence.get("stderrTail"):
            # Its end, holding none of the keys the round was handed (step 5.37).
            attempt["stderrTail"] = redaction.redact_tail(
                str(round_evidence["stderrTail"]), self.secrets, agents_budgets.ATTEMPT_STDERR_CHARS,
            )
        if round_evidence.get("outputDataType"):
            attempt["outputDataType"] = round_evidence["outputDataType"]
        if round_evidence.get("durationMs") is not None:
            attempt["durationMs"] = round_evidence["durationMs"]
        if round_evidence.get("reusedNodes"):
            attempt["reusedNodes"] = list(round_evidence["reusedNodes"])[:12]
        if self.reuse_retried:
            attempt["reuseRetried"] = True
        if verdict != "pass":
            # dev/127: the code that ran and failed, ON the attempt — the
            # owner could not see any of it without opening another chat.
            attempt.update(agents_rounds._attempt_code_field(self.candidate))
        return attempt

    # ── source resolution (dev/126) and the outcome ─────────────────────────

    def _awaiting_source(self, state: dict, *, rounds: int, after: str | None,
                         stopped_by: str | None) -> dict:
        """The node waits for its source: for what the resolver's *state*
        says it waits on (``wait``: the user's pick, a download into the Data
        Catalog, an install, or, when its Dataset Finder found no usable
        source and nothing is tied to it, the user's ask for another search,
        before any round or once the few another source gave it failed), which
        the evidence keeps (``sourceWait``), and so does its remedy, which
        opens the node's Finder's chat."""
        detail = str(state.get("detail") or "a source must be selected")
        wait = str(state.get("wait") or "pick")
        # Each cut of it by the one rule for a kept text (``kept_text.kept``).
        head = kept_text.kept(detail, None, 160)
        traced = {
            "download": f"awaiting its download: {head}",
            "install": f"awaiting its install: {head}",
            "search": f"awaiting another search: {head}",
        }.get(wait, f"awaiting dataset selection: {head}")
        return {
            "verdict": "awaiting-source",
            "evidence": {
                "kind": "awaiting-selection",
                "detail": kept_text.kept(detail, None, 2000),
                "sourceWait": wait,
                **({"after": after} if after is not None else {}),
                **({"remedy": {
                    "kind": "dataset-selection",
                    "attachmentId": state["attachmentId"],
                    "nodeId": self.node_id,
                    "sourceWait": wait,
                }} if state.get("attachmentId") else {}),
            },
            "rounds": rounds,
            "candidate": "",
            "delegations": self.delegations,
            "roundsTrace": [traced] if stopped_by is None else self.rounds_trace,
            "attempts": [] if stopped_by is None else self.attempts,
            **({"stoppedBy": stopped_by} if stopped_by is not None else {}),
        }

    def _resolve_source_first(self) -> dict | None:
        """dev/126: a data-loading node RESOLVES ITS SOURCE FIRST. Discovery is
        initiated by the runtime (never left to the model to think of), and a
        node whose source the user has not confirmed yet waits for them instead
        of ending in the old dead end — the content builder declining, or the
        gate refusing a filename it had to invent."""
        if not (self.is_data_loading and self.resolve_source is not None):
            return None
        try:
            source_state = self.resolve_source(self.node, self.grounding_ctx) or {}
        except Exception:  # noqa: BLE001
            log.warning("Source resolution failed for node %s", self.node_id, exc_info=True)
            source_state = {}
        if source_state.get("state") == "unresolved" and source_state.get("discovery"):
            # Discovery was initiated and produced nothing selectable: say so
            # in the trail and let the round proceed, so the node still ends
            # with ITS own evidence (a refusal naming the literal, or the
            # builder's own decline) rather than a promise of candidates.
            if source_state.get("discovery") == "no-candidates":
                # The Finder ran and found nothing to pick. One that could not
                # run ("unavailable") is asked again after the rounds. With no
                # dataset tied to the node, only another source the check
                # accepts, the rounds are few (``budgets.FOUND_NOTHING_MAX_ATTEMPTS``),
                # and once they fail it waits for another search (:meth:`_finish`).
                self.found_no_source = str(source_state.get("detail") or "")
                self.finder_offer = source_state.get("offer")
                self._tie_to_the_node()
                at_most = source_state.get("roundsAtMost")
                if isinstance(at_most, int) and not isinstance(at_most, bool) and at_most > 0:
                    self.max_rounds = min(self.max_rounds, at_most)
                    self.rounds_at_most = at_most
            elif source_state.get("roundsAtMost") == 0:
                self._no_round_in_its_place(source_state)
            self.rounds_trace.append(
                f"discovery found no source: {kept_text.kept(str(source_state.get('detail')), None, 160)}"
            )
        if source_state.get("state") == "awaiting":
            return self._awaiting_source(source_state, rounds=0, after=None, stopped_by=None)
        self.confirmed_source = source_state.get("confirmedSource")
        if self.grounding_ctx is not None:
            # #411: a catalog row the user confirmed for this node is a
            # dataset they asked for, so the gate holds the code to it, and
            # the code loads every one of them, round 0's current code too.
            picked = source_grounding.confirmed_dataset_ids(self.confirmed_source)
            self.grounding_ctx.requested_dataset_ids |= picked
            self.grounding_ctx.picked_dataset_ids = frozenset(picked)
        if self.confirmed_source is not None:
            # The user's pick is the loader's source: its rounds load a
            # dataset of the listing only when it is tied to the loader, the
            # pick's own among them, as after its Finder found nothing, and a
            # refusal of another names the pick.
            self._tie_to_the_node()
            if self.grounding_ctx is not None:
                self.grounding_ctx.picked = True
        if source_state.get("detail"):
            self.rounds_trace.append(f"source: {kept_text.kept(source_state['detail'], None, 160)}")
        return None

    def _no_round_in_its_place(self, state: dict) -> None:
        """The node names datasets none of which is tied to it, and its
        Dataset Finder could not run (the resolver's ``roundsAtMost`` 0):
        nothing else stands in for what it names
        (``grounding.nothing_stands_in_said``), so no round runs. The node ends
        as one whose rounds were refused for their source, so its Finder is
        asked again (:meth:`_finish`), and its evidence says no round ran
        (``noRound``): a Solve asks for it again only once something it reads
        changes (``SolveBatch._pass_targets``)."""
        self.max_rounds = 0
        self.stopped_by = "source"
        self.verdict_result = {"verdict": "fail", "evidence": {
            "kind": source_grounding.SOURCE_KIND,
            "detail": agents_grounding.nothing_stands_in_said(self.grounding_ctx, str(state.get("detail") or "")),
            "noRound": True,
        }}

    def _tie_to_the_node(self) -> None:
        """The node's Dataset Finder, asked before the first round, found
        nothing to pick, or the user's pick resolved the node: its rounds
        build it only from a dataset tied to it (``grounding.datasets_tied_to``:
        the dataflow's, one its goal or the dataflow's task names, one picked
        for it, its widget's or its code's), and its builder is handed only
        those. The Data Catalog listing holds every dataset Curio ships, which
        says nothing about this node. A pick of a Data Catalog dataset is a
        dataset the user asked for, whose own check holds the code to it
        (``source_grounding._not_tied``)."""
        if self.grounding_ctx is None:
            return
        task = str(((self.spec or {}).get("dataflow") or {}).get("task") or "")
        self.grounding_ctx.tied = agents_grounding.datasets_tied_to(self.node, self.grounding_ctx, texts=(task,))

    def _offered_since(self) -> bool:
        """Whether the node's Dataset Finder, which found nothing to pick
        before the first round, has a card for the user since: candidates
        another ask left waiting for the pick, or a card its own chat offered
        while the rounds ran. Read with no one asked. Then, as for a node
        whose Finder was not asked before its rounds, the node waits for that
        pick, or the Finder is asked again."""
        try:
            now = self.resolve_source(self.node, self.grounding_ctx, stage="post", ask=False) or {}
        except Exception:  # noqa: BLE001
            log.warning("The source of node %s could not be read", self.node_id, exc_info=True)
            return False
        return now.get("state") == "awaiting" or now.get("offer") != self.finder_offer

    def _search_after_its_rounds(self, verdict: str, evidence: dict) -> dict | None:
        """The node's Dataset Finder, asked before the first round, found
        nothing usable and nothing is tied to the node, so its rounds were the
        few another source the check accepts gives (:attr:`rounds_at_most`),
        and they failed: unless that Finder has a card for the user since, the
        node waits for another search, as one with no such source does before
        any round, and why says both (the resolver's ``rounds_failed``). The
        trail of its rounds stays. None otherwise, or when the wait could not
        be recorded, and the node keeps its failure. A builder that could not
        be asked failed no round."""
        if (verdict != "fail" or self.rounds_at_most is None or not self.rounds_used
                or self.stopped_by == "generation" or not _takes(self.resolve_source, "rounds_failed")
                or self._offered_since()):
            return None
        try:
            state = self.resolve_source(self.node, self.grounding_ctx, stage="post",
                                        rounds_failed=self.rounds_used) or {}
        except Exception:  # noqa: BLE001
            log.warning("The wait of node %s for another search could not be recorded", self.node_id, exc_info=True)
            return None
        if state.get("state") != "awaiting":
            return None
        self.rounds_trace.append(f"awaiting another search: {kept_text.kept(state.get('detail'), None, 160)}")
        return self._awaiting_source(state, rounds=self.rounds_used, after=self._after(evidence),
                                     stopped_by=self.stopped_by or "rounds")

    def _after(self, evidence: dict) -> str | None:
        """What a loader that waits for its source keeps of its last round's
        failure (``after``): the start of the round's *evidence*, kept by the
        one rule for a kept text (``kept_text.kept``), holding none of the
        round's keys; None when the round said nothing."""
        return kept_text.kept(evidence.get("detail"), self.secrets, agents_budgets.AFTER_CHARS, anew=True) or None

    def _stopped(self) -> dict:
        """The outcome of rounds a Stop ended, before their next round or
        after a last one that failed: the rounds that ran stay in their
        trail, and no code is a candidate, so
        nothing is written, and the node is left as it was
        (``validate._settle_node_state``). No source is asked for, and no
        wait is recorded."""
        self.stopped_by = STOPPED
        self.rounds_trace.append(f"stopped after round {self.rounds_used}: Stop was pressed")
        return {
            "verdict": STOPPED,
            "evidence": {"kind": STOPPED, "detail": "Stop was pressed"},
            "rounds": self.rounds_used,
            "candidate": "",
            "delegations": self.delegations,
            "roundsTrace": self.rounds_trace,
            "attempts": self.attempts,
            "stoppedBy": STOPPED,
        }

    def _finish(self) -> dict:
        final_evidence = (self.verdict_result or {}).get("evidence") or {}
        final_verdict = self.verdict_result["verdict"] if self.verdict_result else "fail"
        waiting = self._search_after_its_rounds(final_verdict, final_evidence)
        if waiting is not None:
            return waiting
        refused_for_its_source = (
            self.is_data_loading
            and self.resolve_source is not None
            and final_verdict == "fail"
            and (final_evidence.get("kind") in ("ungrounded-source", "source-missing") or self.found_no_file)
        )
        if refused_for_its_source and self.found_no_source is not None and not self._offered_since():
            # The node's Dataset Finder, asked before the first round, found
            # nothing, and has offered no card since: the rounds' refusal
            # tells it nothing new, so it is not asked again, and the node
            # keeps its own failure, with why.
            final_evidence = {**final_evidence, "discovery": kept_text.kept(self.found_no_source, None, 600)}
        elif refused_for_its_source:
            # dev/126: the round itself proved the source is missing: the gate
            # refused the literal the builder wrote, the run of it found no
            # file there (found_no_file), or the builder declined and named
            # what it needs. THIS is where the old dead end was: a failure
            # whose remedy text asked the user to attach the Dataset Finder by
            # hand. Discovery is initiated on that evidence, the attempt trail is
            # kept (the user sees what was tried), and the node WAITS instead of
            # failing.
            try:
                post = self.resolve_source(self.node, self.grounding_ctx, stage="post") or {}
            except Exception:  # noqa: BLE001
                log.warning("Post-failure source resolution failed for node %s",
                            self.node_id, exc_info=True)
                post = {}
            self._ended_by_a_bound(post.get("detail"))
            if self._ended_by is not None:
                # A Stop or the budget ended the Finder's call (:meth:`run`):
                # what it answered is no finding of a source.
                post = {}
            if post.get("state") == "unresolved" and post.get("detail"):
                final_evidence = {**final_evidence,
                                  "discovery": kept_text.kept(post["detail"], None, 600)}
                self.rounds_trace.append(
                    f"discovery found no source: {kept_text.kept(post['detail'], None, 160)}"
                )
            if post.get("state") == "awaiting":
                detail = str(post.get("detail") or "a source must be selected")
                self.rounds_trace.append(f"awaiting dataset selection: {kept_text.kept(detail, None, 160)}")
                return self._awaiting_source(
                    post, rounds=self.rounds_used, after=self._after(final_evidence), stopped_by="source",
                )
        if self._ended_by == "budget" and self.stopped_by != self.budget_stop:
            # The budget ran out while the Finder searched.
            self._budget_spent()
        return {
            "verdict": final_verdict,
            "evidence": final_evidence,
            "rounds": self.rounds_used,
            "candidate": self.candidate,
            # The widgets the candidate declares, which land with it.
            "widgets": list(self.widgets),
            "delegations": self.delegations,
            "roundsTrace": self.rounds_trace,
            "attempts": self.attempts,
            # dev/127: which bound ended the loop. Unset means the rounds ran out.
            "stoppedBy": self.stopped_by or "rounds",
        }
