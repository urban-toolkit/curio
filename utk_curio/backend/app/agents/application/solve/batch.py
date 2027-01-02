"""The Solve batch: one session over a graph, as an object (memo dev/142, B3; re-derived on enh/agent-catalog).

This is the body of the former ``_solve_events`` closure (dev/63 → dev/118 →
dev/131 → dev/134), with its shared state on the instance and its nested
functions as methods. Nothing about WHAT the batch does changed: passes until
stop or budget, waves in topological order, one persist per wave, honest
reasons, one idempotent finish. What changed is that each stage has a name
and a signature — :meth:`events` is the stream, :meth:`_run_passes` the
session, :meth:`_run_pass` one pass, :meth:`_drain_wave` one wave's worker
outcomes, :meth:`record_outcome` the fold, :meth:`finish` the single persist
— so a reader (or a test) can reach one stage without holding the whole loop.

Workers report through a thread-safe queue and never touch the response;
the generator drains it between yields. :meth:`finish` is reached from
normal completion, cancellation, client disconnect (``GeneratorExit``) and
unexpected errors alike.

Session-level helpers (waves, blocker signatures, the deadline check, the
waiting summary, the progress-event table) stay in :mod:`session` and are
called through that module so a test patches them in one place.

The batch is its agent's work in the dataflow's room (``in_the_room``): it
joins as the session starts and leaves once its last persist is written,
before ``done``. Each persist holds the nodes whose code it writes
(:meth:`_wave_held`): it waits for anyone else in them, takes their locks and
names them all in the agent's ``editing`` before it takes the spec lock, and
lets them go after it leaves it.
"""

from __future__ import annotations

import logging
import queue as _queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from utk_curio.backend.app.agents.application import askers as agents_askers
from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import dataflow_block as agents_dataflow_block
from utk_curio.backend.app.agents.application import dataset_resolution as agents_dataset_resolution
from utk_curio.backend.app.agents.application import delegation
from utk_curio.backend.app.agents.application import in_the_room as agents_room
from utk_curio.backend.app.agents.application import source_grounding
from utk_curio.backend.app.agents.application.errors import AgentServiceError
from utk_curio.backend.app.agents.domain import content
from utk_curio.backend.app.agents.domain import dashboards
from utk_curio.backend.app.agents.domain import failure_text
from utk_curio.backend.app.agents.domain import kept_text
from utk_curio.backend.app.agents.domain.counts import count_label
from utk_curio.backend.app.agents.domain import labels
from utk_curio.backend.app.agents.domain import map_edits
from utk_curio.backend.app.collaboration import agent_peers
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.common import job_registry, sink_keys
from utk_curio.backend.app.agents.domain import node_context
from utk_curio.backend.app.agents.domain.manifest import AgentManifest
from utk_curio.backend.app.agents.infrastructure import provider_config
from utk_curio.backend.app.agents.infrastructure import providers as agents_providers
from utk_curio.backend.app.agents.infrastructure.providers import ProviderConfig
from utk_curio.backend.app.agents.repositories import sessions
from utk_curio.backend.app.agents.application import spec_reads as agents_spec_reads
from utk_curio.backend.app.agents.application.proposals import mint as agents_mint
from utk_curio.backend.app.agents.application.solve import budgets as agents_budgets
from utk_curio.backend.app.agents.application.solve import rounds as agents_rounds
from utk_curio.backend.app.agents.application.solve import session as agents_session
from utk_curio.backend.app.agents.application.solve import validate as agents_validate
from utk_curio.backend.app.agents.application.solve import verified_loop as agents_verified_loop
from utk_curio.backend.app.agents.application.turns import delegates as agents_delegates
from utk_curio.backend.app.agents.application.turns import grounding as agents_grounding
from utk_curio.backend.app.agents.application.turns import policy as agents_policy
from utk_curio.backend.app.agents.application.turns import roster as agents_roster
from utk_curio.backend.app.agents.domain import upstream_schema as agents_upstream_schema
from utk_curio.backend.app.agents.domain import upstream_wait as agents_upstream_wait
from utk_curio.backend.app.execution import node_names
from utk_curio.backend.app.execution import run_plan
from utk_curio.backend.app.execution import run_text
from utk_curio.backend.app.execution import workflow_spec
from utk_curio.backend.app.packages import service as _pkg_services
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.app.projects import visitor_copies
from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.app.agents.domain import widget_grammar

log = logging.getLogger(__name__)

#: Why a node Solve wrote keeps its own code: it took other code, someone's
#: edit, after the wave read it (``dataflow_docs.write``'s refusal). A node
#: given widgets that took a widget of a declared name, or was removed, in
#: the instant between the persist's read and its write is refused there too,
#: and reads the same.
CHANGED_MEANWHILE = "its code changed while Solve worked on it; that code stays"
#: Why a node Solve solved is left as it was: it took a widget of a name its
#: code declares, someone's, after Solve judged the declaration
#: (``widget_grammar.taken``); that widget stays the node's own.
WIDGET_TAKEN = "it took a widget named {name} while Solve worked on it, which its code declared too; that widget stays"
#: Why a node Solve solved is left as it was: someone other than whoever asked
#: was still in it when the wait for them ended (:meth:`SolveBatch._wave_held`).
PERSON_EDITING = "{name} was editing it, so Solve wrote nothing there"
#: How a Solve ends once every node left waits after a node with no code that
#: no pass of it builds (:meth:`SolveBatch._nothing_can_move`).
ENDED_HELD = "held"

#: The verification of code a Solve wrote and could not run, as only a browser
#: makes what it reads (``browserInput``): no check of its row's.
NOT_RUN = "not-run"
#: What the sentence that ends a Solve says of the nodes it solved that only a
#: run of the dataflow shows, by their verification: one, and several.
_SEEN_IN_A_RUN = {
    "document-valid": ("holds a document only a browser runs", "hold a document only a browser runs"),
    NOT_RUN: ("reads what only a browser makes, so its code was not run",
              "read what only a browser makes, so their code was not run"),
}

#: What the plan's ledger keeps of the last Solve's word on its nodes, which
#: the plan's line and its card's rows say after a reload and in every tab, as
#: the stream says it live: why each pending, skipped or failed node is so, by
#: node id, and the Solve's own reason.
NODE_REASONS, BATCH_REASON = "nodeReasons", "batchReason"


def check_of_result(outcome: dict) -> str | None:
    """How a node this Solve solved was checked (``validate.CHECK_*``): its
    code ran in the sandbox, its document its grammar validated, or its kind
    has no code to run; None for code written that nothing ran, and for a
    node it did not solve."""
    if outcome.get("status") != "solved":
        return None
    if outcome.get("verdict") == "pass":
        return agents_validate.CHECK_RAN
    verification = (outcome.get("verification") or {}).get("status")
    if verification == "document-valid":
        return agents_validate.CHECK_VALID
    if verification in ("not-executable", "no-content"):
        return agents_validate.CHECK_WRITTEN
    return None


def reason_of_result(outcome: dict) -> str | None:
    """Why a node is pending, skipped or failed after this Solve, as its
    result says it, kept by the one rule for a kept text
    (``kept_text.kept``); None for a node solved, or with no reason."""
    status = outcome.get("status")
    reason = outcome.get("reason") if status in ("pending", "skipped") else (
        outcome.get("error") if status == "failed" else None
    )
    return kept_text.kept(reason, None, 300) if reason else None


def _waits_on_its_upstream(result: dict | None) -> bool:
    """Whether a node's last outcome is a wait on its upstream (``waitingOn``):
    the upstream rule held it back before its builder was asked
    (:meth:`SolveBatch._held_back_in`), or its run found an upstream with no
    content (``upstreamEmpty``)."""
    return (result or {}).get("waitingOn") == "upstream"


def _declares(outcome: dict) -> dict:
    """The widgets a node's solved code declares, from its *outcome*, as an
    applied content carries them: ``widgets``, only when there are some."""
    widgets = list(outcome.get("widgets") or [])
    return {"widgets": widgets} if widgets else {}


class SolveBatch:
    """One Solve session over *targets* of *spec*; :meth:`events` streams it."""

    # ── construction ────────────────────────────────────────────────────────

    def __init__(
        self,
        user_key: str,
        project_id: str,
        attachment_id: str,
        config: ProviderConfig,
        targets: list[str],
        nodes_by_id: dict,
        manifest: AgentManifest | None,
        coord: str,
        session_id,
        solve_execution_id: str,
        stop,
        *,
        spec: dict | None = None,
        verify: bool = True,
        grounding_base: dict | None = None,
        dataset_paths: dict | None = None,
        collections: dict | None = None,
        retry_of: str | None = None,
        catalog_rows: list | None = None,
        acting_user=None,
        artifact_session: str | None = None,
        room_asker: agents_room.Asker | None = None,
    ):
        self.user_key = user_key
        self.project_id = project_id
        self.attachment_id = attachment_id
        # Who asked, as the room names them (read in the request), and the
        # batch's agent at work in the room while :meth:`events` runs.
        self.room_asker = room_asker
        self.peer: agent_peers.Peer | None = None
        self.config = config
        self.targets = targets
        self.nodes_by_id = nodes_by_id
        self.manifest = manifest
        self.coord = coord
        self.session_id = session_id
        self.solve_execution_id = solve_execution_id
        self.stop = stop
        self.spec = spec
        self.verify = verify
        self.retry_of = retry_of
        self.catalog_rows = catalog_rows
        self.acting_user = acting_user
        # The asker's session, read in the request: every node's runs carry it.
        self.artifact_session = artifact_session

        self.results: dict[str, dict] = {}
        # dev/131 (owner correction): consecutive passes in which a node's every
        # failed attempt was a REPEAT — the builder handed back the code that
        # already failed. Retrying that is not persistence, it is a spin, so a
        # node is dropped from later passes once it stalls this way.
        self.weak_passes: dict[str, int] = {}
        self.applied_contents: list[dict] = []
        # dev/127: one bounded artifact preview per artifact per batch, turned into
        # the columns and dtypes its frame holds (memo dev/127 §1 D5).
        self.schema_cache: dict[str, dict | None] = {}
        self.delegations: list = []
        self.unstarted: list[str] = []
        self.started = time.monotonic()
        self.finished = False
        self.payload_out: dict = {}
        # dev/106: a batch-level reason (the missing-specialist case) and the
        # proposal parts minted for it — the Solve turn carries them.
        self.batch_reason: str | None = None
        self.extra_parts: list[dict] = []
        # dev/118 (DEC-075): waves. The spec the loop and the context composer see
        # is re-read after every wave's persist, so a downstream target executes
        # against the upstream content that actually ran.
        self.current: dict = {"spec": spec, "wave": 0}
        self.wave_outputs: dict[str, dict] = {}
        self.persisted: set[str] = set()
        # dev/118: the batch's time budget (§3.6) — a bound, never a failure.
        self.deadline_s = agents_budgets.solve_batch_deadline_s()
        # dev/131: the session's own budget — the owner's fifteen minutes. The
        # batch ceiling above stays the outer guard.
        self.session_deadline_s = agents_budgets.solve_session_deadline_s()
        self.session_wait_s = agents_budgets.solve_session_wait_s()
        self.deadline_reason = (
            f"the batch's time budget ({max(1, self.deadline_s // 60)} min) was spent; "
            "Retry continues from here"
        )
        # dev/114: ONE grounding base per batch (catalog paths, mission + plan
        # texts), built in the request thread — workers hold no request context;
        # ONE egress budget for the batch's probes. dev/115: the request thread
        # resolved these; computing them here is only the fallback for a direct caller.
        self.solve_ground = (
            grounding_base if grounding_base is not None
            else agents_grounding._solve_grounding_base(user_key, project_id, spec, nodes_by_id, targets)
        )
        self.solve_ctx: dict = {"granted": [], "manifest": manifest}
        # The paths of the datasets the batch's runs read, each looked up as
        # a round's code reads it (``grounding._session_dataset_paths``), and
        # the downloads on first use that failed in this Solve's run, of a
        # dataset or of a model's weights, which no later round downloads
        # again until the file is in place (``left_out_files.keeping``). Its
        # rounds look datasets and collections up one at a time
        # (:meth:`_dataset_paths_of`, :meth:`_collections_of`).
        self.solve_dataset_paths = dataset_paths if dataset_paths is not None else {}
        self.solve_download_failures: dict = {}
        # The whole code a failed download stopped, by node, and the code each
        # node a later pass attempts once that file is in place runs again
        # (``_downloads_here``): an attempt's trail cuts its code.
        self.download_codes: dict[str, str] = {}
        self.download_again: dict[str, str] = {}
        # Re-entrant: what its pool's threads look up of who may read a run's
        # text takes it too (``run_text.carrying``), inside another hold or not.
        self.dataset_lookups = threading.RLock()
        # A round reads the Data Catalog again when the base is still unread
        # (``grounding._grounding_catalog``; the batch reads it before a
        # node's rounds first, :meth:`_the_listing_before_the_rounds`), when
        # its code names an id, or the user picked a dataset, the base does
        # not hold (``source_grounding._read_catalog_for``), and before its
        # code is refused for leaving a pick out
        # (``source_grounding._picks_left_out``): the database one pool
        # thread at a time, as the batch's other lookups read it.
        self.solve_ground = self._read_again_one_at_a_time(self.solve_ground)
        # What those lookups found, kept for the batch's other reads of a
        # run's text, as the paths of its datasets are.
        self.text_lookups: dict = {}
        # The Data Catalog's collections: each looked up when a round's code
        # reads it, on its pool's thread (``grounding._session_collections``).
        self.solve_collections = (
            collections if collections is not None
            else (agents_grounding._solve_collections(self.solve_ground.get("catalog_ids") or {})
                  if verify else {})
        )
        self.batch_templates = agents_roster._roster_templates(user_key, project_id)  # dev/119: ONE snapshot per batch
        # The project's template labels, which name a node with no title in
        # the upstream rule's words, read once (:meth:`_template_names`).
        self.template_names: dict | None = None
        # The dataflow block each node's content-mode runs are given, composed
        # once per node (``_dataflow_block``).
        self.dataflow_blocks: dict[str, str | None] = {}
        # dev/131: session bookkeeping lives ABOVE the resolution branch, because
        # every exit — including "no specialist installed" — must still report how
        # the session ended.
        self.ended_by = "complete"
        self.pass_no = 0
        # The passes that actually ran, which the done payload reports.
        # ``pass_no`` numbers the loop's turns instead: it is bumped before the
        # stop, budget and nothing-left checks, and on a turn that only waits,
        # so it ran one ahead of the passes made whenever the session ended.
        self.passes_run = 0
        self.attempted_signature: dict[str, tuple] = {}
        self.resolution = None
        self.goals: list[str] = []
        self.outcome_queue: _queue.Queue = _queue.Queue()

    # ── small predicates and lookups ────────────────────────────────────────

    def schema_of_artifact(self, artifact_id: str) -> dict | None:
        """What this Solve reads of an artifact its runs made, alike as a
        node's result and as the rows a dependent is handed of it: its shape
        and first rows, holding none of the saved keys of whoever asked for
        the Solve (``upstream_schema.summarize``); None when either cannot
        be read. Read for the account the batch's runs are made for, and the
        owners they read for (``runner.run_account``)."""
        if artifact_id in self.schema_cache:
            return self.schema_cache[artifact_id]
        from utk_curio.backend.app.execution import runner as _runner

        summary = None
        try:
            account, owners = _runner.run_account(self.user_key, self.project_id, self.acting_user)
            preview = _runner.load_artifact_preview(artifact_id, account=account, owners=owners)
            summary = agents_upstream_schema.summarize(preview, agents_grounding._saved_key_values(
                agents_grounding._keys_of(self.solve_ground, self.user_key, self.acting_user),
            )) if preview else None
        except Exception:  # noqa: BLE001
            log.warning("Could not describe artifact %s", artifact_id, exc_info=True)
        self.schema_cache[artifact_id] = summary
        return summary

    def _flag_requested(self) -> bool:
        # The durable cancel signal, read lazily at node boundaries only.
        try:
            flag_spec = agents_spec_reads._read_spec_or_404(self.user_key, self.project_id)
            flag_record = agents_spec_reads._record_or_404(flag_spec, self.attachment_id)
            return bool((flag_record.get("builderSession") or {}).get("cancelRequested"))
        except Exception:
            return False

    def should_stop(self) -> bool:
        if self.stop.is_set():
            return True
        if self._flag_requested():
            self.stop.set()
            return True
        return False

    def _session_time_left(self) -> int:
        return max(int(self.session_deadline_s - (time.monotonic() - self.started)), 0)

    def _session_deadline_passed(self) -> bool:
        return (time.monotonic() - self.started) >= self.session_deadline_s

    def _calls_must_end(self) -> bool:
        """Whether a model call a node's worker waits for must end
        (``providers.bounded``): the Solve's Stop, the event its stop sets in
        this process, or the session's deadline. Such a call ends within
        seconds, as the session ends between two passes."""
        return self.stop.is_set() or self._session_deadline_passed()

    def _batch_deadline_spent(self) -> bool:
        return agents_session._batch_deadline_spent(self.started, self.deadline_s)

    def is_data_loading(self, node_obj: dict) -> bool:
        """Whether the node's template loads a dataset (``loadsDataset``)."""
        return source_grounding.loads_dataset((node_obj or {}).get("type"), self.batch_templates)

    def is_executable(self, node_obj: dict) -> bool:  # dev/118 (DEC-075) → dev/119 (DEC-076)
        return agents_roster._node_is_executable(node_obj, self.batch_templates)

    def content_kind(self, node_obj: dict) -> str:  # dev/134
        return workflow_spec.content_kind(
            str((node_obj or {}).get("type") or ""), self.batch_templates
        )

    def _ungrounded_error(self, refusal: str, node_id: str, verdict=None) -> str:
        # The code's own violations name what to change in it: no source is
        # missing, so the Dataset Finder's remedy is not theirs.
        if verdict is not None and source_grounding.failure_kind(verdict) == source_grounding.CODE_KIND:
            return kept_text.kept("ungrounded code: " + " ".join(verdict.violations), None, 300)
        # A source's refusal loses its head and its allowed routes, each cut
        # by the words of its message before the message's first value.
        head = agent_text.message("grounding.refused", count="\0", s="").split("\0")[0]
        allowed = agent_text.message("grounding.allowed", sources="\0").split("\0")[0].rstrip()
        return kept_text.kept(
            "ungrounded source: " + refusal.split(allowed)[0]
            .replace(head, "").strip(), None, 220,
        ) + self._ungrounded_remedy(node_id)

    def _ungrounded_remedy(self, node_id: str) -> str:
        """The remedy an ungrounded source ends with (dev/126), naming the
        agent that finds the node's datasets as its manifest names it: the
        node's own, else the one this batch's planner asks for datasets."""
        finder = agents_dataset_resolution.finder_attachment(self.spec, node_id, user_key=self.user_key)
        if finder is not None:
            return agents_grounding._ungrounded_remedy(
                finder.get("attachmentId"),
                name=agents_spec_reads._agent_name(self.user_key, str(finder.get("coord") or "")),
            )
        asked = next((
            name for capability, name in (
                delegation.visible_capability_entries(self.user_key, self.manifest)
                if self.manifest is not None else []
            )
            if capability == "dataset.discover"
        ), None)
        return agents_grounding._ungrounded_remedy(None, name=asked)

    # ── the fold: one worker outcome into the batch state ───────────────────

    def record_outcome(self, node_id: str, status: str, text, child) -> dict | None:
        # dev/131: a later pass must not ERASE an earlier pass's evidence. A
        # node that is still awaiting the user produces a fresh result with no
        # attempts (nothing was tried this pass), and overwriting the trail of
        # the pass that DID try left the user with a bare "pending". So the
        # record is merged: a result carrying attempts always wins; one without
        # them keeps the earlier trail and updates only the reason.
        held = self.results.get(node_id)
        previous = dict(held or {})
        if previous.get("status") == "solved" and status != "verified":
            # dev/131: a session NEVER un-solves a node. A later pass exists to
            # pick up work that became possible, not to downgrade a node whose
            # content already landed (a slice bound or a cancellation arriving
            # after the fact must not rewrite "solved" into "skipped").
            return None
        event = self._record_outcome_inner(node_id, status, text, child)
        fresh = self.results.get(node_id)
        # A node a Stop kept from this pass's rounds keeps the record it had.
        if isinstance(fresh, dict) and fresh is not held:
            self._merge_trail(node_id, fresh, previous, event)
        return event

    def _merge_trail(self, node_id: str, fresh: dict, previous: dict, event) -> None:
        if fresh.get("attempts") and previous.get("attempts"):
            # dev/131 (owner correction): a session keeps attempting, and the
            # owner asked for ALL attempts to be visible — so a later pass
            # APPENDS its rounds to the trail instead of replacing it. And a
            # pass that only repeated itself must not bury the concrete error
            # the earlier pass found: the sentence stays the concrete one.
            this_pass_was_weak = agents_rounds._weak_failure(fresh)
            if fresh.get("status") == "failed" and this_pass_was_weak:
                self.weak_passes[node_id] = self.weak_passes.get(node_id, 0) + 1
            else:
                self.weak_passes.pop(node_id, None)
            fresh["attempts"] = (
                list(previous["attempts"]) + list(fresh["attempts"])
            )[-agents_budgets.MAX_TRAIL_ATTEMPTS:]
            if (
                fresh.get("status") == "failed"
                and previous.get("status") == "failed"
                and previous.get("error")
                and this_pass_was_weak
                and not agents_rounds._weak_failure(previous)
            ):
                fresh["error"] = previous["error"]
            if isinstance(event, dict):
                event["attempts"] = fresh["attempts"]
                if fresh.get("error"):
                    event["error"] = fresh["error"]
        if not fresh.get("attempts") and previous.get("attempts"):
            # An emptied field counts as absent, not as an answer: the awaiting
            # path records ``attempts: []`` and ``rounds: 0``, which used to
            # win over a real trail purely because they are not None. A node
            # held after its upstream keeps the trail, and no ``stoppedBy``,
            # which said how rounds that are over ended: an earlier one-line
            # answer would keep it out of a pass once the rule lets it go.
            kept = ("attempts", "rounds", "verdict") + (() if _waits_on_its_upstream(fresh) else ("stoppedBy",))
            for key in kept:
                if previous.get(key) is not None and not fresh.get(key):
                    fresh[key] = previous[key]
            if isinstance(event, dict) and not event.get("attempts"):
                for key in kept:
                    if fresh.get(key) is not None:
                        event[key] = fresh[key]

    def _record_outcome_inner(self, node_id: str, status: str, text, child) -> dict | None:
        """Fold one worker outcome into the batch state — no yields, so it is
        safe on the disconnect drain. Returns the node_result payload, or
        None for an unstarted (cancelled-before-dispatch) target, which stays
        ``pending`` — it was never attempted, so no new status enters the
        state machine."""
        if status == "no-content":
            return self._record_no_content(node_id, text)
        if status == "deadline":
            return self._record_deadline(node_id)
        if status == "held":
            return self._record_held(node_id, text)
        if child is not None:
            self.delegations.append(child)
        if status == "verified":
            return self._record_verified(node_id, text)
        if status == "solved":
            return self._record_solved(node_id, text)
        if status == "failed":
            err = kept_text.kept(text, None, 300)
            self.results[node_id] = {"status": "failed", "error": err}
            return {"nodeId": node_id, "status": "failed", "error": err}
        if status == "skipped":
            self.results[node_id] = {"status": "skipped"}
            return {"nodeId": node_id, "status": "skipped"}
        self.unstarted.append(node_id)
        return None

    def _record_no_content(self, node_id: str, reason: str | None = None) -> dict:
        # dev/134: nothing is owed and nothing was spent. Not "skipped"
        # (that means a bound refused it) and not "pending" (that means
        # work remains): the node is resolved, and the reason says why
        # there was never anything to write: *reason*, else its kind's.
        node = self.nodes_by_id.get(node_id) or {}
        reason = reason or (
            f"{node.get('type')} is wired, not written: this kind has no "
            "content to author; it renders or forwards its input"
        )
        result = {"status": "solved",
                  "verification": {"status": "no-content", "reason": kept_text.kept(reason, None, 300)}}
        self.results[node_id] = result
        fresh = self._new_map_edits_code(node_id, node)
        if fresh is not None:
            # Persisted with the wave, and never handed to the canvas as a
            # change: no agent wrote it, and the canvas gives a node it shows
            # blank this same code.
            self.applied_contents.append({"nodeId": node_id, "content": fresh})
        return {"nodeId": node_id, "status": "solved", **result}

    def _new_map_edits_code(self, node_id: str, node: dict) -> str | None:
        """The code a blank Map Editor node gets when its goal names no edits:
        the code the node writes for itself when it is dropped, its call with
        no edits over its circles. None for a node of another kind and for one
        that holds code already, whose call stays as the user left it."""
        if str(node.get("content") or "").strip():
            return None
        if not map_edits.is_map_edits(self.user_key, self.project_id, node.get("type")):
            return None
        spec = self.current.get("spec") or self.spec or {}
        return map_edits.new_node_code(node_id, (spec.get("dataflow") or {}).get("edges"))

    def _record_held(self, node_id: str, wait: dict) -> dict:
        """A node the upstream rule held back (:meth:`_held_back_in`): its
        builder was not asked, and it waits, pending, for the node upstream of
        it that *wait* names, saying why in the rule's words, which the plan's
        ledger keeps for every tab. The session's summary reads what it waits
        on (``waitingOn``), and a later pass asks for it once the rule, read
        on that pass's dataflow, lets it go, or with a node upstream of it in
        that pass (:meth:`_pass_targets`)."""
        reason = agents_upstream_wait.wait_reason(wait)
        self.results[node_id] = {"status": "pending", "reason": reason, "waitingOn": "upstream"}
        return {"nodeId": node_id, "status": "pending", "reason": reason}

    def _record_deadline(self, node_id: str) -> dict:
        # dev/118: the budget ran out before this node was dispatched — it
        # stays pending, says why, and the batch names the reason once.
        self.results[node_id] = {"status": "pending", "reason": self.deadline_reason}
        if node_id not in self.unstarted:
            self.unstarted.append(node_id)
        self.batch_reason = self.batch_reason or self.deadline_reason
        return {"nodeId": node_id, "status": "pending", "reason": self.deadline_reason}

    def _record_verified(self, node_id: str, outcome: dict) -> dict:
        # dev/115 (DEC-073): the verified-content loop's outcome. Only
        # code that PASSED is written; exhaustion is failed with the
        # trail; a sandbox outage is pending with the reason — never a
        # content failure, never silently written.
        for c in outcome.get("delegations") or []:
            if c is not None:
                self.delegations.append(c)
        if outcome.get("verdict") == agents_verified_loop.STOPPED:
            # The Solve's Stop ended the node's rounds before their next: no
            # code of the node is written and no failure of it said, and it
            # is left as it was, pending, for the next Solve, as a node the
            # Stop kept from being dispatched is.
            if node_id not in self.unstarted:
                self.unstarted.append(node_id)
            return None
        trail = {
            "verdict": outcome.get("verdict"),
            "rounds": outcome.get("rounds"),
            "attempts": outcome.get("attempts") or [],
            # dev/127: which bound ended the loop, all the way to the UI.
            "stoppedBy": outcome.get("stoppedBy"),
        }
        if outcome.get("verdict") == "pass":
            return self._verified_pass(node_id, outcome, trail)
        evidence = outcome.get("evidence") or {}
        if outcome.get("verdict") == "not-executable" and (outcome.get("candidate") or "").strip():
            return self._verified_not_executable(node_id, outcome, evidence, trail)
        if outcome.get("verdict") == "infrastructure":
            reason = (
                "not verified (the sandbox could not run code): "
                + kept_text.kept(evidence.get("detail"), None, 160)
                + "; nothing was run or written; Retry when the sandbox is back"
            )
            self.results[node_id] = {"status": "pending", "reason": reason, **trail}
            return {"nodeId": node_id, "status": "pending", "error": reason, **trail}
        if outcome.get("verdict") == "awaiting-source":
            # dev/126: the node's source is not here yet. Nothing was
            # generated or written, so this is PENDING with the reason, never
            # a failure of content. The reason says what the source waits on,
            # as Solve this node says it (``sourceWait``): the user's pick of
            # the candidates the node's Dataset Finder proposed, a download
            # into the Data Catalog, or the install of the dataset picked.
            reason = kept_text.kept(self._awaiting_source_reason(node_id, evidence), None, 300)
            remedy = evidence.get("remedy") if isinstance(evidence.get("remedy"), dict) else None
            extra = {"remedy": remedy} if remedy else {}
            self.results[node_id] = {"status": "pending", "reason": reason, **trail, **extra}
            return {"nodeId": node_id, "status": "pending", "reason": reason,
                    **trail, **extra}
        if evidence.get("kind") == dashboards.KIND:
            # A pinned tile's spec loads its own data: the node waits for the
            # user, who loads the data upstream or unpins it.
            evidence = {**evidence, "remedy": dashboards.remedy(node_id)}
        return self._verified_failure(node_id, outcome, evidence, trail)

    def _awaiting_source_reason(self, node_id: str, evidence: dict) -> str:
        """Why a node waits for its source, by what it waits on (the loop's
        ``sourceWait``), in the words Solve this node says it with: the user's
        selection of its candidates, the source picked for it downloading into
        the Data Catalog, or that source not installed yet, which for a dataset
        an invited editor asked the dataflow's owner to add waits for her review
        (``dataset_resolution.reviewer_of``); or, when its Finder found no
        usable source, why and what to do (the evidence's detail,
        ``dataset_resolution.found_nothing_said``). A pick the user already
        made is never asked for again."""
        wait = evidence.get("sourceWait") or agents_dataset_resolution.WAITS_FOR_PICK
        if wait == agents_dataset_resolution.WAITS_FOR_SEARCH:
            return "awaiting a source: " + kept_text.kept(evidence.get("detail"), None, 240)
        if wait not in (agents_dataset_resolution.WAITS_FOR_DOWNLOAD, agents_dataset_resolution.WAITS_FOR_INSTALL):
            return "awaiting your dataset selection: " + kept_text.kept(evidence.get("detail"), None, 240)
        try:
            record = agents_dataset_resolution.source_record(
                dataflow_docs.read(self.user_key, self.project_id), node_id, user_key=self.user_key,
            ) or {}
        except Exception:  # noqa: BLE001 - the reason names the source plainly without the record
            log.warning("Could not read the source record of node %s", node_id, exc_info=True)
            record = {}
        picked = agents_dataset_resolution._picks_detail(record) or "the source picked for it"
        if wait == agents_dataset_resolution.WAITS_FOR_DOWNLOAD:
            return f"awaiting its source: {picked} is downloading into the Data Catalog; Solve again once it lands"
        reviewer = agents_dataset_resolution.reviewer_of(record)
        if reviewer is not None:
            # Only the owner applies an invited editor's request.
            return (f"awaiting its source: {picked} waits {agents_dataset_resolution.owners_review(reviewer, 'it')}; "
                    "Solve again once it is added")
        return (f"awaiting its source: {picked}, picked for it, is not installed yet; "
                "install it from the Data Catalog, then Solve again")

    def _verified_pass(self, node_id: str, outcome: dict, trail: dict) -> dict:
        candidate = outcome.get("candidate") or ""
        self.results[node_id] = {"status": "solved", **trail}
        self.applied_contents.append({"nodeId": node_id, "content": candidate, **_declares(outcome)})
        self.wave_outputs[node_id] = {
            "nodeId": node_id,
            "goal": kept_text.kept((self.nodes_by_id.get(node_id) or {}).get("goal"), None, 200),
            "outputDataType": (outcome.get("evidence") or {}).get("outputDataType") or "",
            "wave": self.current["wave"],
            # dev/118 commit 4: the artifact a dependent's validation reuses.
            "output": (outcome.get("evidence") or {}).get("output"),
        }
        return {"nodeId": node_id, "status": "solved", "content": candidate, **self._written_by(), **trail}

    def _verified_not_executable(self, node_id: str, outcome: dict, evidence: dict, trail: dict) -> dict:
        # dev/118 (DEC-075): a browser-rendered kind — SAID to be
        # unexecuted, never "verified". dev/129: and never written
        # unchecked — an authored document that nothing here can
        # validate stays OUT of the node.
        candidate = outcome.get("candidate") or ""
        if evidence.get("documentUnchecked") and not evidence.get("documentPassive"):
            reason = (
                "written nothing: " + kept_text.kept(evidence["documentUnchecked"], None, 200)
                + "; Run the dataflow to see whether it renders"
            )
            self.results[node_id] = {"status": "pending", "reason": reason, **trail}
            return {"nodeId": node_id, "status": "pending", "reason": reason, **trail}
        loaded = ", its data loaded" if evidence.get("dataLoaded") else ""
        verification = (
            {"status": "document-valid",
             "reason": f"{evidence['documentValidated']} document validated{loaded}, not executed: "
                       "only a browser runs it"}
            if evidence.get("documentValidated") else
            {"status": NOT_RUN if evidence.get("browserInput") else "not-executable",
             "reason": kept_text.kept(evidence.get("detail"), None, 300)}
        )
        self.results[node_id] = {"status": "solved", "verification": verification, **trail}
        self.applied_contents.append({"nodeId": node_id, "content": candidate, **_declares(outcome)})
        return {"nodeId": node_id, "status": "solved", "content": candidate, **self._written_by(),
                "verification": verification, **trail}

    def _verified_failure(self, node_id: str, outcome: dict, evidence: dict, trail: dict) -> dict:
        kind = evidence.get("kind") or "fail"
        raw_detail = str(evidence.get("stderrTail") or evidence.get("detail") or "")
        if kind in agents_rounds._WEAK_CARRY_KINDS:
            # dev/131 (owner correction): the loop stopped because the
            # correction repeated itself — that is HOW it stopped, not WHAT
            # is wrong. The sentence names the error it is stuck on (the
            # last attempt that actually ran and failed); ``stoppedBy``
            # still says a repeat ended it.
            stronger = next(
                (
                    a for a in reversed(trail.get("attempts") or [])
                    if isinstance(a, dict)
                    and a.get("verdict") != "pass"
                    and str(a.get("kind") or "") not in agents_rounds._WEAK_CARRY_KINDS
                    and str(a.get("stderrTail") or a.get("detail") or "").strip()
                ),
                None,
            )
            if stronger is not None:
                kind = str(stronger.get("kind") or kind)
                raw_detail = str(
                    stronger.get("stderrTail") or stronger.get("detail") or raw_detail
                )
        if evidence.get("upstreamEmpty"):
            # dev/118 live fix: the upstream has no content (it failed, or
            # is not a target) — this node waits, pending with the reason;
            # Retry runs it once the upstream is solved or filled.
            # The status says it waits: the notice and the card put it before
            # the reason, which says on what, as every pending reason does.
            reason = kept_text.kept(raw_detail, None, 240) if raw_detail else "an upstream node has no content yet"
            # The session summary reads what the node waits on from here, not
            # from the reason's wording.
            self.results[node_id] = {"status": "pending", "reason": reason, "waitingOn": "upstream", **trail}
            return {"nodeId": node_id, "status": "pending", "reason": reason, **trail}
        if kind == "precondition":
            # dev/118 (DEC-075): the runner refused the SLICE (the 25-node
            # bound, a cycle) — a bound on validation, not a failure of the
            # content: skipped, with the bound named.
            reason = kept_text.kept(raw_detail, None, 240) if raw_detail else "validation refused the slice"
            self.results[node_id] = {"status": "skipped", "reason": reason, **trail}
            return {"nodeId": node_id, "status": "skipped", "reason": reason, **trail}
        rounds = outcome.get("rounds") or 0
        remedy_payload = evidence.get("remedy") if isinstance(evidence.get("remedy"), dict) else None
        # The remedy goes after the detail, the source's as a sentence of its
        # own, appended as written: the detail is kept within what is left.
        clause = self._ungrounded_remedy(node_id) if kind == "ungrounded-source" else ""
        sentence = agents_grounding._source_missing_remedy(remedy_payload) if kind == "source-missing" else ""
        room = 200 - len(clause) - (len(sentence) + 2 if sentence else 0)
        # dev/127: a refusal's head names the literal; a traceback is read
        # for its exception line and frame, never sliced by character count
        # (the report's "execution-error: das/core/generic.py" was the tail
        # of pandas/core/generic.py, cut mid-path).
        detail = (
            failure_text.excerpt(raw_detail, limit=room, head=True)
            if kind in agents_rounds._HEAD_FIRST_KINDS
            else failure_text.summary(
                raw_detail,
                code=agents_rounds._last_attempt_code(trail),
                limit=room,
            )
        )
        detail = agents_grounding._then_sentence(detail, sentence) if sentence else detail + clause
        bound = agents_rounds._stopped_by_clause(outcome.get("stoppedBy"))
        err = kept_text.kept(
            f"not fixed after {rounds} attempt{'s' if rounds != 1 else ''}{bound}: {kind}: {detail}", None, 300,
        )
        extra = {"remedy": remedy_payload} if remedy_payload else {}
        self.results[node_id] = {"status": "failed", "error": err, **trail, **extra}
        if evidence.get("noRound"):
            # Its Dataset Finder could not run, and nothing else stands in for
            # what it names: asked again with nothing changed, the Finder
            # fails or finds nothing again (``_pass_targets``).
            self.results[node_id]["noRound"] = True
        if evidence.get("downloadFailed"):
            # What the node reads could not be downloaded, which the Solve
            # keeps for its run: a later pass attempts it again once the node
            # changes, or once the file is in place (``_pass_targets``), with
            # the code the download stopped, whole.
            self.results[node_id]["downloadFailed"] = True
            self.download_codes[node_id] = str(outcome.get("candidate") or "")
        return {"nodeId": node_id, "status": "failed", "error": err, **trail, **extra}

    def _gate_unverified(self, node_id: str, code: str) -> str | None:
        """dev/114 (DEC-072): the gate on content written without running it.
        #867: it holds the content to the datasets a verified Solve holds it
        to, the ids the node's goal names and the catalog rows the user
        confirmed for the node, and a loader to the datasets it names until
        the user picks its source (``grounding._names_unless_picked``). The
        error the node fails with, or None: an
        ungrounded source with its remedy, the code's own violations, or a
        chart's or a map's document that does not validate, as the verified
        loop names that round."""
        node = self.nodes_by_id.get(node_id) or {}
        roster_row = (self.batch_templates or {}).get(_pkg_services.canonical_template_id(node.get("type")))
        verdict, refusal = agents_grounding._gate_generated_content(
            self.user_key, self.project_id, self.solve_ctx,
            code=code, engine=source_grounding.code_engine(roster_row), node_type=node.get("type"),
            base=self.solve_ground, chips=agents_grounding._chip_context(self.current["spec"], node_id),
            request_texts=(str(node.get("goal") or ""),),
            requested_ids=source_grounding.confirmed_dataset_ids(
                agents_dataset_resolution.confirmed_source(
                    self.current["spec"], node_id, user_key=self.user_key,
                )
            ),
            node_id=node_id,
            # The code the node holds is the user's own: a call in it that
            # makes values up is not one the new content adds.
            current=str(node.get("content") or ""),
            # A loader's content loads what it names, until the user picks
            # its source.
            names_of=agents_grounding._names_unless_picked(self.current["spec"], node, user_key=self.user_key),
        )
        if refusal is None:
            return None
        if verdict.ok:  # every source is grounded: the document does not validate
            return f"document-invalid: {refusal}"
        return self._ungrounded_error(refusal, node_id, verdict)

    def _declared_by(self, node: dict, declared: object) -> tuple[list, list[str]]:
        """The widgets a reply that writes *node*'s content declares beside
        it (*declared*, ``content.declared_widgets``), or why they are
        refused, judged as a verified round's are
        (``widget_grammar.content_widgets``) against the node's template as
        the mint reads it (``resolve_template``). A reply that declares none
        (``widget_grammar.declares_none``) reads no template."""
        if widget_grammar.declares_none(declared):
            return [], []
        entry, _err = _pkg_services.resolve_template(self.user_key, self.project_id, node.get("type"))
        entry = entry or {"id": node.get("type")}
        held = [w for w in (node.get("metadata") or {}).get("widgets") or [] if isinstance(w, dict)]
        return widget_grammar.content_widgets(
            entry, declared, held, agents_verified_loop.template_widgets(self.user_key, self.project_id, entry),
        )

    def _record_solved(self, node_id: str, text) -> dict:
        # The child replies with response formatting around the code —
        # only the executable content is written (dev/57). A chart's or a
        # map's reply that declares widgets gives its document as a value.
        node = self.nodes_by_id.get(node_id) or {}
        text_out = content.extract_node_content(
            text, document=self.content_kind(node) == workflow_spec.CONTENT_KIND_GRAMMAR)
        roster_row = (self.batch_templates or {}).get(_pkg_services.canonical_template_id(node.get("type")))
        widgets, unresolved = self._declared_by(node, content.declared_widgets(text))
        # A reference the node's run would refuse, unrun too: the node fails
        # with the run's own words, as its Play would say them, a node whose
        # template has no Widgets tab told so (the roster's ``hasWidgets``). A
        # plan's node is wired by the plan's edges by now.
        chips = agents_grounding._chip_context(
            self.current["spec"], node_id,
            widgets_tab=bool(roster_row.get("hasWidgets")) if isinstance(roster_row, dict) else True,
        )
        if widgets and chips is not None:
            chips = {**chips, "widgets": [*(chips.get("widgets") or []), *widgets]}
        unresolved = unresolved or agents_grounding._reference_problems(
            text_out, str(node.get("content") or ""), source_grounding.code_engine(roster_row), chips,
            run=workflow_spec.document_run_of(node.get("type"), self.batch_templates),
        )
        if unresolved:
            error = kept_text.kept("\n".join(unresolved), None, 300)
            self.results[node_id] = {"status": "failed", "error": error}
            return {"nodeId": node_id, "status": "failed", "error": error}
        # dev/114 (DEC-072): the gate — a fabricated path or an
        # unverified URL never reaches the spec; the node fails LOUDLY
        # with the literal and the remedy named.
        err = self._gate_unverified(node_id, text_out)
        if err:
            err = kept_text.kept(err, None, 300)
            self.results[node_id] = {"status": "failed", "error": err}
            return {"nodeId": node_id, "status": "failed", "error": err}
        # A pinned tile's spec is held to what its dashboard publishes, unrun
        # too: the node ends on it and waits for the user, since Solve cannot
        # add the node upstream that its data needs.
        unpublishable = dashboards.refusal(self.user_key, self.project_id, node, text_out)
        if unpublishable:
            failed = {"status": "failed", "error": kept_text.kept(unpublishable, None, 300),
                      "remedy": dashboards.remedy(node_id)}
            self.results[node_id] = failed
            return {"nodeId": node_id, **failed}
        # A Map Editor node's code is held to what the node reads, unrun too.
        unreadable = map_edits.refusal(
            self.user_key, self.project_id, node.get("type"), text_out, current=str(node.get("content") or ""),
        )
        if unreadable:
            unreadable = kept_text.kept(unreadable, None, 300)
            self.results[node_id] = {"status": "failed", "error": unreadable}
            return {"nodeId": node_id, "status": "failed", "error": unreadable}
        err = self._unwritten_answer(node, text_out)
        if err:
            self.results[node_id] = {"status": "failed", "error": err}
            return {"nodeId": node_id, "status": "failed", "error": err}
        result: dict = {"status": "solved"}
        if not self.is_executable(node):
            # dev/118 (DEC-075): written like before, and SAID to be unexecuted.
            result["verification"] = {
                "status": "not-executable",
                "reason": f"{node.get('type')} has no code the sandbox could run; written, not executed",
            }
        self.results[node_id] = result
        self.applied_contents.append({"nodeId": node_id, "content": text_out, **_declares({"widgets": widgets})})
        return {"nodeId": node_id, "status": "solved", "content": text_out, **self._written_by(), **(
            {"verification": result["verification"]} if "verification" in result else {}
        )}

    def _unwritten_answer(self, node: dict, text_out: str) -> str | None:
        """The error a node fails with when the builder answered in one line
        instead of writing its code, or None. The verified loop reports that
        line, and so does the path that writes content without running it: it
        is never written as code."""
        if not workflow_spec.runs_what_it_holds(node.get("type"), self.batch_templates):
            return None
        answered = agents_rounds._one_line_answer(text_out, data_loading=self.is_data_loading(node))
        if answered is None:
            return None
        kind, detail = answered
        return kept_text.kept(f"{kind}: {detail}", None, 300)

    def _written_by(self) -> dict:
        """``{"agent": name}``: the agent that writes this batch's content, as
        its manifest names it, which a node's history names the change after;
        empty when no agent is resolved."""
        delegate = getattr(self.resolution, "manifest", None)
        name = getattr(delegate, "name", None) or getattr(self.resolution, "coord", None)
        return {"agent": name} if isinstance(name, str) and name else {}

    # ── persistence ─────────────────────────────────────────────────────────

    def apply_contents(self, spec_doc: dict) -> tuple:
        """Write every solved content not yet persisted into *spec_doc*,
        re-guarded against the CURRENT nodes (deleted → skipped; a user edit
        wins, and so does a widget of a name the code declares, which the
        node took meanwhile: :data:`WIDGET_TAKEN`), with the widgets it
        declares. Shared by the per-wave persist and the final one (dev/118).
        Returns the ids of the nodes given widgets, whose write lands them
        only with the code (``tied``)."""
        current_nodes = {
            n.get("id"): n
            for n in (spec_doc.get("dataflow") or {}).get("nodes") or []
            if isinstance(n, dict)
        }
        tied: list = []
        for item in self.applied_contents:
            if item["nodeId"] in self.persisted:
                continue
            self.persisted.add(item["nodeId"])
            node = current_nodes.get(item["nodeId"])
            if node is None:
                self.results[item["nodeId"]] = {"status": "skipped"}  # deleted meanwhile
                continue
            if self.holds_content(node):
                self.results[item["nodeId"]] = {"status": "skipped"}  # user edit wins
                continue
            declared = [dict(widget) for widget in item.get("widgets") or [] if isinstance(widget, dict)]
            metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
            names = widget_grammar.taken(metadata.get("widgets") or [], declared)
            if names:
                self.results[item["nodeId"]] = {"status": "skipped", "reason": WIDGET_TAKEN.format(name=names[0])}
                continue
            node["content"] = item["content"]
            if declared:
                node["metadata"] = {**metadata, "widgets": [*(metadata.get("widgets") or []), *declared]}
                tied.append(item["nodeId"])
        return tuple(tied)

    def holds_content(self, node: dict) -> bool:
        """Whether *node* holds content Solve keeps rather than writes: any
        but blank, and for a Map Editor node, any but its call with no edits,
        which the node writes for itself."""
        text = str((node or {}).get("content") or "")
        if not text.strip():
            return False
        return not (
            map_edits.is_map_edits(self.user_key, self.project_id, node.get("type"))
            and map_edits.holds_no_edits(text)
        )

    def persist_wave(self, wave_ids: list[str]) -> None:
        """dev/118 (DEC-075): the wave boundary IS the persist — and the
        heartbeat. Under the spec lock: the wave's solved contents land (the
        same guards as the final write), its nodeRuns say what happened, and
        the heartbeat (``budgets.SOLVE_HEARTBEAT``) is refreshed so the stale
        marker means "no wave completed for 15 minutes"; ``solvingSince``
        keeps the batch's start. A process that dies between waves leaves
        every persisted wave in place (DEC-021: nothing replayed; Retry
        continues). The re-read spec is what the next wave runs against. The
        nodes it writes are held by the batch's agent from before the spec
        lock until after it (:meth:`_wave_held`)."""
        with self._wave_held(), projects_storage.spec_write_lock(self.user_key, self.project_id):
            spec_doc = agents_spec_reads._live_spec_or_404(self.user_key, self.project_id)
            record = agents_spec_reads._record_or_404(spec_doc, self.attachment_id)
            session = record.get("builderSession") or {}
            tied = self.apply_contents(spec_doc)
            node_runs = session.get("nodeRuns") or {}
            for nid in wave_ids:
                outcome = self.results.get(nid)
                if outcome and nid in node_runs and outcome.get("status") in ("solved", "failed", "skipped"):
                    node_runs[nid] = outcome["status"]
            ended = self._end_source_waits(spec_doc, wave_ids)
            session["nodeRuns"] = node_runs
            self._keep_checks(session, [nid for nid in wave_ids if nid in node_runs])
            if session.get("phase") == "solving":
                # The heartbeat: when a wave last landed. ``solvingSince``
                # keeps when the batch began, which the plan line counts from.
                session[agents_budgets.SOLVE_HEARTBEAT] = time.time()
            record["builderSession"] = session
            dataflow_docs.write(
                self.user_key, self.project_id, spec_doc, self._actor(),
                on_refused=lambda node_ids: self._changed_meanwhile(node_ids, node_runs, ended=ended),
                tied=tied,
            )
        self.current["spec"] = spec_doc

    def _end_source_waits(self, spec: dict, node_ids) -> dict:
        """Each node of *node_ids* this Solve solved had a round pass: what its
        Dataset Finder's record waited for, a pick or another search, is over,
        and the record says so (``dataset_resolution.mark_built_by_its_rounds``),
        once the node's code lands. Returns, by node, the Finder's attachment
        with the record and revision it held before, which a write that keeps
        the node's own code puts back (:meth:`_changed_meanwhile`)."""
        ended: dict = {}
        for node_id in node_ids:
            if (self.results.get(node_id) or {}).get("status") != "solved":
                continue
            finder = agents_dataset_resolution.finder_attachment(spec, node_id, user_key=self.user_key) or {}
            before = (finder.get(agents_dataset_resolution.RECORD_KEY), finder.get("revision"))
            if agents_dataset_resolution.mark_built_by_its_rounds(spec, node_id, user_key=self.user_key) is not None:
                ended[node_id] = (finder, *before)
        return ended

    def _keep_checks(self, session: dict, node_ids: list[str]) -> None:
        """The plan's ledger keeps how each node of *node_ids* this Solve
        solved was checked (:func:`check_of_result`), on the code its check
        ran, which its row's tick says while the node holds it: the code this
        Solve wrote into it, else, for a node it had nothing to write into,
        the code the node held as this pass read it. Code written that nothing
        ran keeps no check. Code a person typed into a node after its wave is
        never what a check was made on. A build's pause on the failure of a
        node it solved ends. A node of an earlier plan, with no ref in the
        ledger, has no row to say it."""
        refs = {node_id: ref for ref, node_id in (session.get("nodeIds") or {}).items()}
        wrote = {item["nodeId"]: item["content"] for item in self.applied_contents}
        for node_id in node_ids:
            outcome = self.results.get(node_id) or {}
            ref = refs.get(node_id)
            if ref is None or outcome.get("status") != "solved":
                continue
            read = self.nodes_by_id.get(node_id)
            checked = wrote.get(node_id, None if read is None else str(read.get("content") or ""))
            agents_validate.keep_check(session, ref, check_of_result(outcome), checked)
            agents_validate.end_pause_on(session, ref)

    def _keep_reasons(self, session: dict, node_ids: list[str]) -> None:
        """The plan's ledger keeps this Solve's word on each of *node_ids*: why
        it is pending, skipped or failed (:data:`NODE_REASONS`), none for a
        node it solved, and the Solve's own reason (:data:`BATCH_REASON`). A
        node this Solve did not attempt keeps what an earlier Solve said."""
        reasons = dict(session.get(NODE_REASONS) or {})
        for node_id in node_ids:
            reason = reason_of_result(self.results.get(node_id) or {})
            if reason:
                reasons[node_id] = reason
            else:
                reasons.pop(node_id, None)
        if reasons:
            session[NODE_REASONS] = reasons
        else:
            session.pop(NODE_REASONS, None)
        if self.batch_reason:
            session[BATCH_REASON] = kept_text.kept(self.batch_reason, None, 300)
        else:
            session.pop(BATCH_REASON, None)

    @contextmanager
    def _wave_held(self):
        """The nodes the next persist writes, the solved contents it has not
        written yet, held for the write by the batch's agent at work in the
        room, before the spec lock is taken and until after it is left: after
        anyone else in them (not whoever asked), their locks, all of them
        named in its ``editing`` and kept a second after while a tab is bound.
        A node someone else still holds when the wait ends is left as it was,
        skipped with why (:data:`PERSON_EDITING`), and the others are held."""
        peer = self.peer
        nodes = [item["nodeId"] for item in self.applied_contents if item["nodeId"] not in self.persisted]
        if peer is None or peer.left or not nodes:
            yield
            return
        writes = self._writes_of(nodes)
        with agent_peers.holding(peer, nodes, writes) as hold:
            if hold.held_by is None:
                yield
                hold.did = self._wrote(nodes)
                return
            hold.keep = False
        held = {}
        for node_id in nodes:
            name = agent_peers.wait_for_people(self.project_id, [node_id], peer.asker_account,
                                               asker_sign_in=peer.asker_sign_in, peer=peer, within=0)
            if name:
                held[node_id] = name
        free = [node_id for node_id in nodes if node_id not in held]
        with agent_peers.holding(peer, free, writes, within=0) as hold:
            if hold.held_by is not None:
                hold.keep = False
                held.update({node_id: hold.held_by for node_id in free})
            for node_id, name in held.items():
                self.persisted.add(node_id)
                self.results[node_id] = {"status": "skipped", "reason": PERSON_EDITING.format(name=name)}
            yield
            hold.did = self._wrote(free)

    def _wrote(self, node_ids: list[str]) -> tuple:
        """What a persist did to *node_ids*, as the agent's leave counts it:
        each node whose code it wrote, which stays solved."""
        return tuple(("changed", "node", node_id) for node_id in node_ids
                     if (self.results.get(node_id) or {}).get("status") == "solved")

    def _writes_of(self, node_ids: list[str]) -> str:
        """What a persist of *node_ids*' content writes, as the agent's lock
        and state name it: ``spec`` when each is a document (a grammar
        node), else ``code``."""
        kinds = {self.content_kind(self.nodes_by_id.get(node_id) or {}) for node_id in node_ids}
        return "spec" if kinds == {workflow_spec.CONTENT_KIND_GRAMMAR} else "code"

    def _actor(self) -> dataflow_docs.Actor:
        """Who the batch's writes are by: the agent that writes its content,
        asked by the person who started the Solve (``acting_user``, taken in
        the request, since the job's thread holds none), an invited editor
        among them (``askers.account``)."""
        return dataflow_docs.by_agent(
            getattr(self.resolution, "coord", None) or self.coord,
            agents_askers.account(self.user_key, self.acting_user), "solve",
        )

    def _changed_meanwhile(self, node_ids: tuple, node_runs: dict, session: dict | None = None, *,
                           ended: dict | None = None) -> None:
        """The nodes whose code the dataflow kept (``dataflow_docs.write``):
        each took other code after this persist read it, someone's edit, which
        stays, or, for a node given widgets (``tied``), took a widget of a
        declared name or was removed in that instant, which reads the same
        (:data:`CHANGED_MEANWHILE`). Each is skipped, as a node that holds content is
        (:meth:`apply_contents`), and says why, on the plan's ledger too when
        this persist keeps the Solve's reasons (*session*). Nothing built it,
        so what its Dataset Finder's record waited for still waits: the record
        and its revision this persist ended (*ended*,
        :meth:`_end_source_waits`) are put back before the write keeps them."""
        for node_id in node_ids:
            self.results[node_id] = {"status": "skipped", "reason": CHANGED_MEANWHILE}
            if node_id in node_runs:
                node_runs[node_id] = "skipped"
            if node_id in (ended or {}):
                finder, record, revision = ended[node_id]
                finder[agents_dataset_resolution.RECORD_KEY] = record
                if revision is None:
                    finder.pop("revision", None)
                else:
                    finder["revision"] = revision
        if session is not None:
            self._keep_reasons(session, [node_id for node_id in node_ids if node_id in node_runs])

    def finish(self) -> dict:
        # One batched spec write: contents (re-guarded against the CURRENT
        # spec under the read-modify-write), statuses, and the exit phase —
        # plus the transcript card. Idempotent: exactly one persist per batch.
        # dev/118: the LAST wave's persist — earlier waves already landed.
        if self.finished:
            return self.payload_out
        self.finished = True
        cancelled = self.stop.is_set()
        session, applied = self._finish_persist()
        solved = sum(1 for r in self.results.values() if r["status"] == "solved")
        if isinstance(self.session_id, str):
            self._append_transcript_card(solved, cancelled)
        self.payload_out.update({
            "attachmentId": self.attachment_id,
            "executionId": self.solve_execution_id,
            "results": self.results,
            "appliedContents": applied,
            "builderSession": session,
            "cancelled": cancelled,
            "notAttempted": sorted(self.unstarted),
        })
        if self.batch_reason:
            self.payload_out["reason"] = self.batch_reason
        return self.payload_out

    def _finish_persist(self) -> tuple[dict, list]:
        with self._wave_held(), projects_storage.spec_write_lock(self.user_key, self.project_id):
            spec = agents_spec_reads._live_spec_or_404(self.user_key, self.project_id)
            record = agents_spec_reads._record_or_404(spec, self.attachment_id)
            session = record.get("builderSession") or {}
            node_runs = session.get("nodeRuns") or {}
            tied = self.apply_contents(spec)
            for node_id, outcome in self.results.items():
                if node_id in node_runs:
                    node_runs[node_id] = outcome["status"] if outcome["status"] != "skipped" else "skipped"
            ended = self._end_source_waits(spec, list(self.results))
            session["nodeRuns"] = node_runs
            settled = [node_id for node_id in self.results if node_id in node_runs]
            self._keep_checks(session, settled)
            self._keep_reasons(session, settled)
            session.pop("solvingSince", None)
            session.pop(agents_budgets.SOLVE_HEARTBEAT, None)
            session.pop("solveExecutionId", None)
            session.pop("cancelRequested", None)
            session["phase"] = (
                "ready"
                if all(s not in ("pending", "failed") for s in node_runs.values())
                else "applied"
            )
            record["builderSession"] = session
            dataflow_docs.write(
                self.user_key, self.project_id, spec, self._actor(),
                on_refused=lambda node_ids: self._changed_meanwhile(node_ids, node_runs, session, ended=ended),
                tied=tied,
            )
        applied = [
            i for i in self.applied_contents if self.results.get(i["nodeId"], {}).get("status") == "solved"
        ]
        return session, applied

    def _names(self) -> dict[str, str]:
        """Each node of the transcript named as its header on the canvas
        names it, told apart from one of the same name by its scenario, as
        the plan's card does, else by a short id (``labels.told_apart``)."""
        spec = self.current.get("spec") or self.spec or {}
        return labels.told_apart(
            {node_id: self.nodes_by_id.get(node_id) for node_id in self.results},
            templates=node_names.template_labels(self.user_key, self.project_id),
            scenarios=labels.scenario_names(spec.get("dataflow")),
        )

    def _transcript_lines(self, cancelled: bool) -> tuple[list[str], list]:
        lines: list[str] = []
        names = self._names()
        for node_id, outcome in list(self.results.items())[:10]:
            line = f"{names.get(node_id) or node_id} · {outcome['status']}"
            if outcome.get("verdict"):
                # dev/115: the verified loop's verdict and, on failure,
                # the attempt trail — one line per round, bounded.
                validated = (outcome.get("verification") or {}).get("status") == "document-valid"
                verdict = labels.DOCUMENT_VALIDATED if validated else outcome["verdict"]
                line += f" · {verdict} after {count_label(outcome.get('rounds') or 0, 'round')}"
            if outcome.get("reason") and outcome["status"] in ("pending", "skipped"):
                line += f": {kept_text.kept(outcome['reason'], None, 120)}"
            lines.append(line)
            if outcome.get("verdict") == "fail":
                for attempt in (outcome.get("attempts") or [])[:3]:
                    why = agents_rounds._attempt_why(attempt, limit=160)
                    lines.append(f"  round {attempt.get('round')}: {attempt.get('kind')} ({why})")
                    if attempt.get("endpointEvidence"):
                        lines.append(f"    endpoint: {kept_text.kept(attempt['endpointEvidence'], None, 200)}")
        lines = lines[:24]
        # dev/127: every attempt, in the transcript, per node that has a
        # trail — the card's lines cannot carry code, so the trail is its
        # own part. Bounded: the first MAX_ATTEMPT_PARTS nodes, then a
        # line naming the rest (each still reachable from its own chat).
        attempt_parts: list = []
        trailed = [
            (nid, outcome) for nid, outcome in self.results.items()
            if (outcome or {}).get("attempts")
            and (outcome or {}).get("status") in ("failed", "pending", "skipped")
        ]
        for nid, outcome in trailed[:agents_budgets.MAX_ATTEMPT_PARTS]:
            part = agents_rounds._solve_attempts_part(
                self.current.get("spec") or self.spec, nid,
                names.get(nid) or nid, outcome, user_key=self.user_key,
            )
            if part is not None:
                attempt_parts.append(part)
        if len(trailed) > agents_budgets.MAX_ATTEMPT_PARTS:
            lines.append(
                f"attempt trails of {count_label(len(trailed) - agents_budgets.MAX_ATTEMPT_PARTS, 'more node')}: "
                "open each node's agent to read them"
            )
        if cancelled:
            lines.append(f"cancelled: {count_label(len(self.unstarted), 'node')} not attempted")
        if self.batch_reason:
            # ONE reason line for the batch (not six identical ones).
            lines.append(f"reason: {self.batch_reason}")
        return lines, attempt_parts

    def _append_transcript_card(self, solved: int, cancelled: bool) -> None:
        lines, attempt_parts = self._transcript_lines(cancelled)
        config = self.config
        # A document only a browser runs, and code that reads what only one
        # makes, are solved as far as the server can say: the sentence that
        # counts them says so.
        statuses = [(each.get("verification") or {}).get("status") for each in self.results.values()]
        unrun = "".join(
            f" {statuses.count(status)} of them {words[statuses.count(status) > 1]}: run the dataflow to see "
            f"{'it' if statuses.count(status) == 1 else 'them'}."
            for status, words in _SEEN_IN_A_RUN.items() if status in statuses)
        sessions.append_turns(
            self.user_key, self.project_id, self.session_id, self.attachment_id,
            [
                sessions.make_turn(
                    "agent",
                    f"Solved {solved} of {len(self.targets)} plan nodes.{unrun}"
                    + (f" Cancelled: {len(self.unstarted)} not attempted." if cancelled else ""),
                    # The sentence says how the batch ended, and each node's row
                    # on the plan's card says its own: the card's lines are a
                    # run detail (``runDetails``). A failed node's attempts
                    # stay in view.
                    content=[{
                        "type": "card",
                        "kind": "result",
                        "title": f"Solve: {solved} of {count_label(len(self.targets), 'node')}",
                        "lines": lines,
                        "runDetails": True,
                    }, *attempt_parts, *self.extra_parts],
                    execution=agents_policy._execution_record(
                        self.solve_execution_id,
                        {"coord": self.coord, "provider": config.api_type,
                         "model": config.model, "tools": [], "intentEdited": False,
                         "llm": provider_config.llm_pin(config)},
                        {}, self.started, "ok", delegations=self.delegations,
                        retry_of=self.retry_of,
                    ),
                )
            ],
        )

    # ── the stream ──────────────────────────────────────────────────────────

    def events(self):
        try:
            # The batch's agent is in the room while it works: its last
            # persist is written before it leaves, and ``done`` after.
            with agents_room.at_work(self.user_key, self.project_id, self.attachment_id, coord=self.coord,
                                     manifest=self.manifest, who=self.room_asker) as self.peer:
                try:
                    payload = yield from self._session()
                finally:
                    self.finish()  # every way out writes its last persist in the room
            yield "done", payload
        finally:
            agents_session._SOLVE_CANCEL_EVENTS.pop(self.solve_execution_id, None)
            self.finish()

    def _session(self):
        """The session's events, then its done payload (returned)."""
        yield "solve_started", {"executionId": self.solve_execution_id, "targets": list(self.targets)}
        self.resolution = delegation.resolve(
            self.user_key, self.project_id, self.manifest, "node.content.generate"
        ) if self.manifest is not None else delegation.Resolution("unresolvable")
        if self.resolution.outcome != "ok":
            yield from self._blocked_by_resolution()
        else:
            self.goals = [
                str(self.nodes_by_id[t].get("goal") or "") for t in self.targets if t in self.nodes_by_id
            ]
            yield from self._run_passes()
        payload = self.finish()
        # dev/131: every session says how it ended: complete, stopped, budget,
        # blocked, or held, when nothing left could move.
        payload["endedBy"] = self.ended_by
        payload["passes"] = self.passes_run
        payload["waiting"] = agents_session._session_waiting_summary(
            self.results,
            [nid for nid, r in self.results.items() if (r or {}).get("status") in ("pending", "failed")],
        )
        return payload

    def _blocked_by_resolution(self):
        # Missing specialist: ONE reviewed install proposal (not per node),
        # every target failed — the panel explains and Retry works after
        # the user applies the install (REQ-ORCH-001).
        resolution = self.resolution
        if resolution.outcome == "not-installed":
            loop_ctx = {
                "attachment_id": self.attachment_id,
                "session_id": self.session_id,
            }
            specialist = resolution.manifest.name if resolution.manifest else resolution.coord
            status, text, part = agents_mint._mint_project_install(
                self.user_key, self.project_id, loop_ctx,
                resolution.coord,
                specialist,
                "node.content.generate",
            )
            if status == "proposed" and part is not None:
                self.extra_parts.append(part)
                reason = (
                    f"specialist not installed: {specialist} ({resolution.coord}) is not "
                    "installed in this project; an install proposal awaits review below; "
                    "Apply it, then Retry"
                )
            else:
                # dev/106: an unminted proposal is never claimed (the
                # refusal text says what to do instead).
                reason = f"specialist not installed: {text}"
        else:
            reason = "no installed agent declares node.content.generate"
        self.batch_reason = reason
        for node_id in self.targets:
            self.results[node_id] = {"status": "failed", "error": reason}
            yield "node_result", {"nodeId": node_id, "status": "failed", "error": reason}
        # dev/131: nothing a further pass could change — the missing
        # specialist is an install the USER applies, and the proposal for it
        # is already in the chat.
        self.ended_by = "blocked"

    def _run_passes(self):
        """dev/131: SOLVE IS A SESSION. dev/118's pass — waves in topological
        order, per-wave persist, honest reasons — is unchanged inside; what
        changed is that it no longer ends the run. The session keeps making
        passes while unresolved nodes remain, the session budget is unspent
        and the user has not stopped, so a blocker that clears later (a
        dataset the user confirms mid-run, an upstream a later pass fills) is
        picked up instead of stranding the dataflow (the owner's `224d23a2`:
        six solved, three left, exited in thirteen seconds)."""
        while True:
            self.pass_no += 1
            if self.pass_no > agents_budgets.SOLVE_MAX_PASSES:
                self.ended_by = "budget"
                break
            if self.should_stop():
                self.ended_by = "stopped"
                break
            if self._session_deadline_passed():
                self.ended_by = "budget"
                break
            if self.pass_no > 1 and self._batch_deadline_spent():
                # dev/118's outer ceiling: nothing would be dispatched, so
                # another pass could only re-mark the same nodes. Only from
                # the second pass on — the first pass IS dev/118's batch and
                # keeps its own boundary checks, unchanged.
                self.ended_by = "budget"
                break
            # Re-read the spec every pass: a selection confirmed, a node
            # edited or content written since the last pass all count.
            pass_spec = self._fresh_spec(fallback=self.current.get("spec") or self.spec)
            unresolved = self._unresolved(pass_spec)
            if not unresolved:
                self.ended_by = "complete"
                break
            pass_targets = self._pass_targets(pass_spec, unresolved)
            if not pass_targets:
                # Nothing can progress yet. The session STAYS ALIVE — the
                # user may confirm a source or edit a node — and says what
                # it is waiting for, checking again after a bounded,
                # stop-aware pause.
                if self.should_stop():
                    self.ended_by = "stopped"
                    break
                if self._session_deadline_passed():
                    self.ended_by = "budget"
                    break
                stuck = self._nothing_can_move(pass_spec, unresolved)
                if stuck is not None:
                    # No pass would ask a builder, and no person is asked for
                    # anything: the session ends, saying why, before its deadline.
                    self.batch_reason = stuck
                    self.ended_by = ENDED_HELD
                    break
                yield "solve_waiting", {
                    "pass": self.pass_no,
                    "seconds": self.session_wait_s,
                    "waiting": agents_session._session_waiting_summary(self.results, unresolved),
                    "secondsLeft": self._session_time_left(),
                }
                if agents_session._wait_for_stop(self.stop, self.session_wait_s):
                    self.ended_by = "stopped"
                    break
                continue
            yield from self._run_pass(pass_spec, pass_targets)

    def _fresh_spec(self, *, fallback: dict) -> dict:
        try:
            return agents_spec_reads._read_spec_or_404(self.user_key, self.project_id)
        except AgentServiceError:
            return fallback

    def _unresolved(self, pass_spec: dict) -> list[str]:
        record_now = attachments.get_attachment(pass_spec, self.attachment_id) or {}
        runs_now = (record_now.get("builderSession") or {}).get("nodeRuns") or {}
        return [
            nid for nid in self.targets
            if str(runs_now.get(nid, "pending")) in ("pending", "failed")
            # dev/131 (owner correction): what THIS session already
            # settled counts too. dev/118 persists a wave only at a
            # wave boundary, so the pass's last wave lands in
            # ``finish``; reading the disk alone made a node this
            # session had just solved look pending and re-solved it
            # every pass.
            and str((self.results.get(nid) or {}).get("status") or "pending")
            in ("pending", "failed")
        ]

    def _pass_targets(self, pass_spec: dict, unresolved: list[str]) -> list[str]:
        # dev/131: pass 1 attempts everything. A later pass attempts
        # every node that is NOT parked on the user — carrying the
        # error its last attempt produced, which is a different input
        # than the pass before had (owner correction: "it should carry
        # the currently error that is being given"). A node waiting on
        # a user action has no new input, so that one is attempted
        # again only when something that could unblock it changed. Nor
        # has a node whose file could not be downloaded: the Solve keeps
        # that failure for its run, and an attempt would only say it
        # again, until the file is in place (owner, 11-17, "3b"): saved by
        # hand where the failure says, or fetched ahead. Nor has a node whose
        # builder answered in one line instead of writing code: asked again
        # with the same inputs, it only repeats its answer (the 11-30 dev
        # check's count, asked 11 times in 33 s). Nor has a loader that ran no
        # round because its Dataset Finder could not run and nothing else
        # stands in for what it names (``noRound``): asked again, the Finder
        # fails or finds nothing again, and a pass with no round ends at once.
        # Nor has a node that waits on
        # its upstream while the upstream rule, read on this pass's dataflow,
        # still holds it back (:meth:`_still_held`), unless a node upstream of
        # it is in this pass (:meth:`_with_what_waits_behind`). Once the rule
        # lets it go, it is asked for: what it waited on was built, or its
        # source waits no more.
        here = self._downloads_here()
        held = self._still_held(pass_spec, unresolved) if self.pass_no > 1 else set()
        listed = self._listed_on(pass_spec) if self.pass_no > 1 else None
        targets = [
            nid for nid in unresolved
            if self.pass_no == 1
            or (
                not agents_rounds._awaits_user_action(self.results.get(nid))
                and not agents_rounds._answered_in_one_line(self.results.get(nid))
                and not (self.results.get(nid) or {}).get("noRound")
                and nid not in held
                and (not (self.results.get(nid) or {}).get("downloadFailed") or nid in here)
                and self.weak_passes.get(nid, 0) < agents_budgets.MAX_WEAK_PASSES
            )
            or self.attempted_signature.get(nid) != agents_session._blocker_signature(
                pass_spec, nid, user_key=self.user_key, listed=listed,
            )
        ]
        return self._with_what_waits_behind(pass_spec, unresolved, targets)

    def _listed_on(self, spec: dict) -> set[str]:
        """What the dataflow of *spec* lists (``dataset_resolution.listed_of``),
        read from the database as the batch's other reads are, one at a time
        (``dataset_lookups``)."""
        with self.dataset_lookups:
            return agents_dataset_resolution.listed_of(self.user_key, self.project_id, spec)

    def _still_held(self, spec: dict, unresolved: list[str]) -> set[str]:
        """The nodes of *unresolved* whose last outcome waits on their
        upstream (:func:`_waits_on_its_upstream`) and which the upstream rule,
        read on *spec* (:meth:`_upstream_rule_on`), still holds back. A pass's
        waves rank a node by the targets it reads directly
        (``session._solve_waves``), so a node that reads what it waits on
        through a node no Solve targets, a join holding its starter or a pool
        already solved, can share that node's wave and be held there while
        the pass builds it: the next pass reads the rule again and asks for
        it. A dataset added after a search found nothing, or a pick, lets a
        node go the same way."""
        waiting = [node_id for node_id in unresolved if _waits_on_its_upstream(self.results.get(node_id))]
        if not waiting:
            return set()
        rule = self._upstream_rule_on(spec)
        return {node_id for node_id in waiting if rule(node_id) is not None}

    def _nothing_can_move(self, spec: dict, unresolved: list[str]) -> str | None:
        """Why the session ends with *unresolved* left, when none of them can
        move: each waits on its upstream (:func:`_waits_on_its_upstream`), and
        the upstream rule, read on *spec*, holds each after a node that runs
        code and holds none, which no pass of this Solve builds: one it does
        not target, or one it holds too, as two such nodes that read each
        other are. Nothing then asks a builder or a person. None while a node
        left waits for anything else, which a person can give it: a source, a
        change after its builder answered or failed, a file to download; and
        while one waits after a node this Solve settled that holds no code,
        such as one it built and left as it was because a person was in it."""
        if not unresolved or not all(_waits_on_its_upstream(self.results.get(node_id)) for node_id in unresolved):
            return None
        rule = self._upstream_rule_on(spec)
        waits = [rule(node_id) for node_id in unresolved]
        if any(wait is None or wait.get("why") != agents_upstream_wait.NO_CODE for wait in waits):
            return None
        if any(wait["nodeId"] in self.targets and wait["nodeId"] not in unresolved for wait in waits):
            return None
        names = {node["id"]: node["name"] for node in agents_upstream_wait.canvas_of(
            spec, templates=self.batch_templates, labels=self._template_names())}
        held = [names.get(node_id, node_id) for node_id in unresolved]
        blockers = list(dict.fromkeys(str(wait["name"]) for wait in waits))
        one = len(blockers) == 1
        return kept_text.kept(
            f"nothing left can move: {', '.join(held)} {'waits' if len(held) == 1 else 'wait'} on "
            f"{', '.join(blockers)}, which {'holds' if one else 'hold'} no code and which this Solve does not "
            f"build; fill {'it' if one else 'one of them'}, then Solve again", None, 300,
        )

    def _with_what_waits_behind(self, spec: dict, unresolved: list[str], targets: list[str]) -> list[str]:
        """*targets*, with each node of *unresolved* that waits on its
        upstream behind one of them, directly or not (``run_plan.ancestors``,
        over data connections): the pass may build what it waits for in an
        earlier wave, and the node's own wave reads the upstream rule again
        (:meth:`_held_back_in`), which holds it back once more, asking its
        builder nothing, while what it waits for is not built."""
        chosen = set(targets)
        edges = (spec.get("dataflow") or {}).get("edges") or []
        for node_id in unresolved:
            if (node_id not in chosen and _waits_on_its_upstream(self.results.get(node_id))
                    and run_plan.ancestors(node_id, edges) & chosen):
                chosen.add(node_id)
        return [node_id for node_id in unresolved if node_id in chosen]

    def _downloads_here(self) -> set[str]:
        """The nodes whose download failed in this Solve's run on a file that
        is in place now, saved by hand where the failure says or fetched
        ahead (``left_out_files.appeared``), each failure forgotten, so the
        node's next round reads the file. Each such node runs the code the
        download stopped again (:attr:`download_again`): only the download
        stopped it, and that code generated again would be refused as a
        repeat."""
        from utk_curio.backend.app.datasets.infrastructure import left_out_files

        came = left_out_files.appeared(self.solve_download_failures)
        nodes = {node_id for failure in came.values() for node_id in failure.nodes}
        for node_id in nodes:
            code = self.download_codes.get(node_id) if (self.results.get(node_id) or {}).get("downloadFailed") else None
            if code:
                self.download_again[node_id] = code
        return nodes

    def _run_pass(self, pass_spec: dict, pass_targets: list[str]):
        self.passes_run += 1
        self.spec = pass_spec
        self.current["spec"] = pass_spec
        self.nodes_by_id = {
            n.get("id"): n
            for n in (pass_spec.get("dataflow") or {}).get("nodes") or []
            if isinstance(n, dict)
        }
        if self.passes_run > 1:
            self._read_the_data_catalog_again()
        waiting = agents_session._session_waiting_summary(self.results, pass_targets)
        yield "solve_pass", {
            "pass": self.pass_no,
            "targets": list(pass_targets),
            "remaining": len(pass_targets),
            "waiting": waiting,
            "secondsLeft": self._session_time_left(),
        }

        pool = ThreadPoolExecutor(max_workers=agents_budgets.SOLVE_MAX_WORKERS)
        # A pool's thread starts with no app context and serves no visitor:
        # each node is solved in a context of the job's app, for the visitor
        # the job serves, both taken here on the job's thread, so what its run
        # looks up in the database (the Data Catalog datasets its code names)
        # answers as on the job's thread.
        solve_one = self._on_a_pool_thread(self.solve_one)
        # dev/131 (owner correction): the waves are this PASS's targets
        # — a node parked on the user (or already solved) is not
        # re-dispatched, so its trail and its reason survive the pass
        # that could not touch it. Depth is recomputed over the pass's
        # own set: an upstream outside it either has content already or
        # is named as a blocker honestly, exactly as dev/118 intends.
        waves = agents_session._solve_waves(self.spec, list(pass_targets))
        try:
            for wave_no, wave in enumerate(waves, 1):
                self.current["wave"] = wave_no
                if self.should_stop():
                    # Cancelled between waves: nothing here was dispatched.
                    for nid in wave:
                        self.record_outcome(nid, "unstarted", None, None)
                    continue
                if self._batch_deadline_spent():
                    # dev/118: out of time before this wave — its targets
                    # stay pending with the reason; Retry continues.
                    for nid in wave:
                        event = self.record_outcome(nid, "deadline", None, None)
                        if event is not None:
                            yield "node_result", event
                    continue
                yield "solve_wave", {"wave": wave_no, "of": len(waves), "nodeIds": list(wave)}
                dispatched = yield from self._held_back_in(wave)
                for target in dispatched:
                    pool.submit(sink_keys.carrying(solve_one), target)
                yield from self._drain_wave(dispatched)
                if wave_no < len(waves):
                    # dev/118: the wave boundary persists and heartbeats;
                    # the next wave runs against what actually landed.
                    self.persist_wave(list(wave))
        except GeneratorExit:
            # Client gone (dev/63): stop dispatch, let in-flight children
            # end their rounds at their next one, fold their results in
            # WITHOUT yielding: the finally persist keeps everything that
            # completed.
            self.stop.set()
            pool.shutdown(wait=True)
            while not self.outcome_queue.empty():
                node_id, status, text, child = self.outcome_queue.get_nowait()
                if status != "started":
                    self.record_outcome(node_id, status, text, child)
            raise
        finally:
            pool.shutdown(wait=True)
        # dev/131 (owner correction): the pass boundary persists what
        # the pass settled — including its LAST wave, which dev/118
        # deliberately left to ``finish`` because a batch ended
        # there. A session does not end at a pass, so a pass that is
        # not the last must leave the same truth on disk.
        self.persist_wave(list(pass_targets))
        # dev/131: the signature is taken AFTER the pass, from a fresh
        # spec — a node attempted once its upstream landed in the same
        # pass has already seen that content, so the next pass must not
        # count it as a change. Taking it before the pass made every
        # pass that solved anything trigger another one.
        settled = self._fresh_spec(fallback=self.current.get("spec") or pass_spec)
        listed = self._listed_on(settled)
        for nid in pass_targets:
            self.attempted_signature[nid] = agents_session._blocker_signature(
                settled, nid, user_key=self.user_key, listed=listed,
            )

    def _read_again_one_at_a_time(self, base: dict) -> dict:
        """*base*, a grounding base (``grounding._solve_grounding_base``),
        whose reader of the Data Catalog (``read_catalog``) holds the batch's
        lock over its database reads (``dataset_lookups``) while it reads.
        While the batch's listing is unread, it reads as the batch does
        before a node's rounds (:meth:`_read_the_data_catalog_again`), so the
        first read that works, a round's own among them
        (``grounding._grounding_catalog``), is the batch's for the rest of
        its pass (``grounding.reads_kept``, as Solve this node keeps it)."""
        return agents_grounding.reads_kept(
            base, lambda: self.solve_ground,
            self._read_the_data_catalog_again if self.acting_user is not None else None, self.dataset_lookups,
        )

    def _read_the_data_catalog_again(self) -> None:
        """The batch's grounding base, read again for a pass after its first
        (``grounding._solve_grounding_base``), and before a node's rounds while
        it or the Finders' rows are unavailable
        (:meth:`_the_listing_before_the_rounds`): the Data Catalog's datasets,
        those the dataflow lists among them, and the dataflow's datasets its
        builders' dataflow block lists, as the person the Solve runs for reads
        them now, and the rows its Dataset Finders are shown while they are
        unavailable (``grounding._listing_read_again``). A dataset added to the
        dataflow while the session waited is the dataflow's then, tied to the
        loaders that read it, as a build reads it. With no such person, or a
        read of the listing that fails, the base stays. One pool thread at a
        time (``dataset_lookups``)."""
        if self.acting_user is None:
            return
        with self.dataset_lookups:
            fresh = agents_grounding._listing_read_again(
                self.user_key, self.project_id, self.solve_ground, self.catalog_rows, user=self.acting_user,
            )
            if fresh is None:
                return
            self.solve_ground, self.catalog_rows = fresh
            self.dataflow_blocks = {}

    def _the_listing_before_the_rounds(self) -> None:
        """Before a node's rounds decide anything, while the batch's listing
        is unread or the rows its Dataset Finders are shown are unavailable
        (its start could not read them, and no read since has worked): read
        it again (:meth:`_read_the_data_catalog_again`), so that the node's
        rounds, its builder's dataflow block and its Dataset Finder decide on
        a read that works, which the batch then keeps for the rest of its
        pass: a node whose rounds start after it reads it no more. Rows that
        cannot be read stay unavailable, and the next node's start reads them
        again. The check is made again holding the batch's lock, with the
        read, so two nodes' threads never both read, and a node takes no lock
        once both were read."""
        if not self._the_listing_unavailable():
            return
        with self.dataset_lookups:
            if self._the_listing_unavailable():
                self._read_the_data_catalog_again()

    def _the_listing_unavailable(self) -> bool:
        """Whether the batch's listing is unread, or the rows its Dataset
        Finders are shown are unavailable, as a read that failed gives them
        (``grounding.rows_unavailable``); a listing that holds no dataset was
        read. Rows the batch was not given (None) are read by each ask of a
        Finder itself."""
        return not self.solve_ground.get("catalog_read", True) or agents_grounding.rows_unavailable(self.catalog_rows)

    def _held_back_in(self, wave: list[str]):
        """The nodes of *wave* to dispatch (returned): each but those the
        upstream rule holds back (``domain/upstream_wait.py``, the twin of the
        dock's ``upstreamWaitOf``), read on the dataflow as the last wave's
        persist left it, before any of this wave runs. A node held back has
        a node upstream of it, over data connections, that waits for its
        source (:meth:`_waiting_for_a_source`) or runs code and holds none:
        it is recorded pending, saying after which node and why, and is not
        dispatched, so its builder is not asked and no ``node_started`` says
        it is worked on. A node this Solve writes nothing into asks no
        builder, so the rule does not hold it (:meth:`_left_as_it_is`)."""
        rule = self._upstream_rule_on(self.current.get("spec") or self.spec or {})
        dispatched: list[str] = []
        for node_id in wave:
            wait = None if self._left_as_it_is(self.nodes_by_id.get(node_id)) is not None else rule(node_id)
            if wait is None:
                dispatched.append(node_id)
                continue
            event = self.record_outcome(node_id, "held", wait, None)
            if event is not None:
                yield "node_result", event
        return dispatched

    def _upstream_rule_on(self, spec: dict):
        """The upstream rule (``domain/upstream_wait.py``) on *spec*: a
        function of a node's id that gives what holds the node back, or None,
        with the dataflow as the rule reads it, its connections and its nodes
        whose source waits (:meth:`_waiting_for_a_source`) read once."""
        canvas = agents_upstream_wait.canvas_of(spec, templates=self.batch_templates, labels=self._template_names())
        edges = (spec.get("dataflow") or {}).get("edges") or []
        waiting = self._waiting_for_a_source(spec)
        return lambda node_id: agents_upstream_wait.upstream_wait_of(node_id, canvas, edges, waiting)

    def _waiting_for_a_source(self, spec: dict) -> set[str]:
        """The nodes of *spec* whose source waits, as the dock reads them
        (``nodesWaitingForSource``, ``components/agents/attach/upstreamGraph.ts``):
        those the listing says wait for the user's pick or for another search
        (``dataset_resolution.waiting_on_user``, ``waiting_for_search``, by
        what the dataflow lists, ``listed_of``, as the listing reads it), a
        plan's nodes its ledger keeps waiting for a source
        (``validate.SOURCE_WAITS``), and those this Solve found waiting for the
        user's pick or search; none a plan counts as built
        (``dataset_resolution.built_by_a_plan``). What the dataflow lists is
        read from the database as the batch's other reads are, one at a time
        (``dataset_lookups``)."""
        waiting: set[str] = set()
        listed = self._listed_on(spec)
        for waits in (agents_dataset_resolution.waiting_on_user(spec),
                      agents_dataset_resolution.waiting_for_search(spec, listed)):
            for node_ids in waits.values():
                waiting.update(node_ids)
        for record in attachments.list_attachments(spec):
            session = record.get("builderSession")
            if isinstance(session, dict):
                states = session.get("nodeStates") or {}
                waiting.update(node_id for ref, node_id in (session.get("nodeIds") or {}).items()
                               if node_id and states.get(ref) in agents_validate.SOURCE_WAITS)
        waiting.update(node_id for node_id, result in self.results.items()
                       if ((result or {}).get("remedy") or {}).get("kind") == "dataset-selection")
        return waiting - agents_dataset_resolution.built_by_a_plan(spec)

    def _template_names(self) -> dict:
        """The project's template labels, by unversioned id, read once: what
        a node with no title is named by (``node_names.template_labels``)."""
        if self.template_names is None:
            self.template_names = node_names.template_labels(self.user_key, self.project_id)
        return self.template_names

    def _drain_wave(self, wave: list[str]):
        remaining = len(wave)
        while remaining:
            node_id, status, text, child = self.outcome_queue.get()
            if status == "started":
                yield "node_started", {"nodeId": node_id}
                continue
            if status == "progress":
                # dev/115: the verified loop's rounds, live — the strip
                # shows "verifying" and each round's verdict.
                progress = dict(text)
                kind = progress.pop("kind", "")
                event_name = agents_session.SOLVE_PROGRESS_EVENTS.get(kind)
                if event_name:
                    yield event_name, {"nodeId": node_id, **progress}
                continue
            remaining -= 1
            event = self.record_outcome(node_id, status, text, child)
            if event is not None:
                yield "node_result", event

    # ── the worker (runs on the pool) ───────────────────────────────────────

    def _on_a_pool_thread(self, work):
        """*work* as a thread of the batch's pool runs it: in a context of
        the job's app, for the visitor the job serves, both taken now, on the
        job's thread. What it looks up of who may read a run's text reads the
        database one pool thread at a time, as its other lookups do, and is
        kept for the batch's other reads (``run_text.carrying``)."""
        return job_registry.in_app_context(visitor_copies.carrying(
            run_text.carrying(work, self.dataset_lookups, self.text_lookups),
        ))

    def solve_one(self, node_id: str) -> None:
        queue = self.outcome_queue
        try:
            if self.should_stop():
                queue.put((node_id, "unstarted", None, None))
                return
            if self._batch_deadline_spent():
                queue.put((node_id, "deadline", None, None))
                return
            queue.put((node_id, "started", None, None))
            node = self.nodes_by_id.get(node_id)
            left = self._left_as_it_is(node)
            if left is not None:
                queue.put((node_id, *left, None))
                return
            self._the_listing_before_the_rounds()
            # dev/67-6: the ONE context composer — the child sees the
            # node's neighborhood (goals, runtime status, datasets),
            # not just its own intent.
            wave_spec = self.current["spec"]
            upstream_outputs = agents_session._upstream_outputs_for(
                wave_spec, node_id, self.wave_outputs, schema_fn=self.schema_of_artifact,
            )
            if self.verify and self.content_kind(node) in (
                workflow_spec.CONTENT_KIND_CODE,
                workflow_spec.CONTENT_KIND_GRAMMAR,
            ):
                # Its verified rounds compose its builder's inputs themselves.
                # Every model call they make ends at a Stop or at the
                # session's deadline, as the session does.
                with agents_providers.bounded(self._calls_must_end):
                    self._run_verified_worker(node_id, node, wave_spec, upstream_outputs)
                return
            inputs = self._worker_inputs(node_id, node, wave_spec, upstream_outputs)
            with agents_providers.bounded(self._calls_must_end):
                status, text, child, _home = agents_delegates._run_delegate_traced(
                    self.user_key, self.project_id, self.resolution.coord,
                    "node.content.generate", inputs, self.config,
                    parent_execution_id=self.solve_execution_id,
                    parent_coord=self.coord,
                    attachment_id=self.attachment_id,
                    node_id=node_id,
                    home_create=False,  # workers never write the spec
                    dataflow_block=self._dataflow_block(node_id),
                    asker=self.acting_user,
                )
            queue.put(
                (node_id, "solved" if status == "ok" else "failed", text, child)
            )
        except BaseException as exc:  # a lost item would deadlock the drain
            said = provider_config.redact_error(exc, self.config)
            queue.put((node_id, "failed", f"solve worker error: {said}", None))
            agents_providers.log_failure(f"a Solve's work on node {node_id}", exc, self.config)

    def _left_as_it_is(self, node: dict | None) -> tuple[str, str | None] | None:
        """The outcome, and its text, of a node this Solve writes nothing
        into, asking no builder; None for a node whose content it asks for.
        A node gone, or one holding content of its own, which is kept, is
        skipped. An empty Map Editor node gets edits only when its goal names
        the edits to make, as an agent never makes them up: blank, it gets its
        call with no edits (``no-content``, :meth:`_record_no_content`). And
        a kind that authors nothing, which renders or forwards its input, a
        pool or a simple view, has no content (dev/134): asking a model for it
        spends a call on something that can only be wrong, as the owner's
        ``e72c7080`` wrote the reply "not controllable" into a data pool."""
        if node is None or self.holds_content(node):
            return "skipped", None
        if (
            map_edits.is_map_edits(self.user_key, self.project_id, node.get("type"))
            and not map_edits.goal_names_edits(node.get("goal"))
        ):
            return "no-content", map_edits.no_edits_reason()
        if self.content_kind(node) == workflow_spec.CONTENT_KIND_NONE:
            return "no-content", None
        return None

    def _dataflow_block(self, node_id: str) -> str | None:
        """The dataflow block of *node_id*'s content-mode runs, composed once
        for each read of the listing the batch keeps: its template, and the
        dataflow's datasets as the batch's last read that worked gave them
        (the grounding base, :meth:`_read_the_data_catalog_again`), since a
        worker holds no request. Another node's thread may keep a read and set
        the blocks anew meanwhile, so the block is read from the blocks this
        call found."""
        blocks = self.dataflow_blocks
        if node_id not in blocks:
            node = self.nodes_by_id.get(node_id) or {}
            blocks[node_id] = agents_dataflow_block.compose(
                self.user_key, self.project_id, node_type=node.get("type"),
                datasets=self.solve_ground.get("dataflow_datasets"), user=self.acting_user,
                keys=agents_grounding._keys_of(self.solve_ground, self.user_key, self.acting_user),
            )
        return blocks[node_id]

    def _worker_inputs(self, node_id: str, node: dict, wave_spec: dict, upstream_outputs) -> dict:
        inputs = {
            "nodeType": node.get("type"),
            "intent": node.get("goal"),
            "planSiblings": self.goals[:20],
            "nodeContext": node_context.compose_node_context(
                self.user_key, self.project_id, wave_spec, node_id, reader=self.acting_user,
            ),
        }
        if upstream_outputs:
            # dev/118: what the nodes feeding this one actually
            # produced when they ran — a type to write against.
            inputs["upstreamOutputs"] = upstream_outputs
        # dev/114: the seventh DEC-063 application — a data-
        # loading child is HANDED its grounded sources.
        if self.is_data_loading(node):
            ctx = agents_grounding._grounding_context(
                self.user_key, self.project_id, self.solve_ctx,
                node_type=node.get("type"), base=self.solve_ground,
                extra_texts=(str(node.get("goal") or ""),), is_data_loading=True,
            )
            inputs["sourceGrounding"] = agents_grounding._source_grounding_inputs(ctx)
            confirmed = source_grounding.picks_listed(
                agents_dataset_resolution.confirmed_source(wave_spec, node_id, user_key=self.user_key), ctx,
            )
            if confirmed is not None:
                # The source the user picked, which the gate holds this
                # content to (:meth:`_gate_unverified`), as the verified
                # rounds hand it to theirs: of its picks, those the Data
                # Catalog lists.
                inputs["sourceGrounding"]["confirmedSource"] = confirmed
        return inputs

    def _traced_runner(self, node_id: str):
        # every round traced at the node's home (dev/72), the loop's progress
        # relayed as node_* events, the outcome folded by record_outcome.
        def _traced(delegate_inputs, refused=None, _node_id=node_id):
            st, tx, ch, _h = agents_delegates._run_delegate_traced(
                self.user_key, self.project_id, self.resolution.coord,
                "node.content.generate", delegate_inputs, self.config,
                parent_execution_id=self.solve_execution_id,
                parent_coord=self.coord,
                attachment_id=self.attachment_id,
                node_id=_node_id,
                home_create=False,  # workers never write the spec
                dataflow_block=self._dataflow_block(_node_id),
                refused=refused,
                asker=self.acting_user,
            )
            return st, tx, ch

        return _traced

    def _recorded_failure(self, node_id: str, node: dict):
        # dev/129: errors from ANY execution feed the fix. A node that still
        # holds the code a Play run raised on is repaired FROM that code —
        # round 0 re-runs it and the correction works on the real traceback —
        # instead of being regenerated as if nothing had happened.
        return agents_rounds.recorded_failure(
            self.user_key, self.project_id, node_id, node.get("content"), asker=self.acting_user)

    def _dataset_paths_of(self, codes, formats, unavailable=None, *, node_id: str | None = None) -> dict:
        """The paths of the datasets a round's *codes* read, looked up as the
        acting user (``grounding._session_dataset_paths``, which fills
        *formats* and *unavailable*), by one round at a time, the round of
        *node_id*.

        The rounds of a wave run at once, each on the thread its attempt runs
        on, and share the batch's paths and failed downloads: one at a time,
        a dataset two nodes read at once is looked up once, and a download
        that failed for one is not asked for again by the other, until its
        file is in place. A download holds the other rounds' lookups until it
        is over, as a Solve's start once held every round for all of them. In
        the unit suites' in-memory database every thread shares one SQLite
        connection, on which two lookups at once crashed the backend's tests."""
        with self.dataset_lookups:
            return agents_grounding._session_dataset_paths(
                self.project_id, self.acting_user, self.solve_dataset_paths, codes, formats, unavailable,
                failed=self.solve_download_failures, by=node_id,
            )

    def _collections_of(self, codes) -> tuple[dict, str | None]:
        """The collections a round's *codes* read, each looked up the first
        time a round reads it (``grounding._session_collections``), by one
        round at a time, as :meth:`_dataset_paths_of` looks datasets up: a
        lookup reads the database, which the unit suites' threads share. A
        round whose every id was looked up already asks the database nothing,
        so it does not wait for a lookup another round holds the turn with,
        a download among them."""
        from utk_curio.backend.app.datasets.domain.code_refs import collection_ids_in_code

        ids = collection_ids_in_code("\n".join(str(code or "") for code in codes))
        if all(dataset_id in self.solve_collections for dataset_id in ids):
            return agents_grounding._session_collections(
                self.project_id, self.user_key, self.acting_user, self.solve_collections, codes,
            )
        with self.dataset_lookups:
            return agents_grounding._session_collections(
                self.project_id, self.user_key, self.acting_user, self.solve_collections, codes,
            )

    def _run_verified_worker(self, node_id: str, node: dict, wave_spec: dict, upstream_outputs) -> None:
        """dev/115 (DEC-073) → dev/118 (DEC-075): the ONE verified-content
        loop for EVERY executable kind — and, since dev/134, for every
        GRAMMAR kind too: the runner reports "not executable" for a document
        and dev/129's validator decides, so nothing unvalidated is written on
        any path. The batch used to route a Vega or AUTK node past this
        loop, which is how an invalid document and the sentence "not
        controllable" reached two nodes in the owner's `e72c7080`."""
        recorded = self._recorded_failure(node_id, node)
        # A node whose download failed on a file that is in place now runs
        # its last attempt's code again, as its first round: only that
        # download stopped it (``_downloads_here``).
        again = self.download_again.pop(node_id, None)
        if again:
            node = {**node, "content": again}
        # dev/131 (owner correction): on a later pass the error
        # this node's last attempt produced is the input this
        # one starts from — never the same blank inputs again.
        # A recorded on-disk failure is the stronger evidence
        # (it is the code actually ON the node), so it wins, but
        # only with its text: one withheld from the person the Solve
        # is for (step 5.11) says the code failed, not why.
        told = recorded is not None and not recorded.get(run_text.WITHHELD)
        carry = (
            None if told or again
            else agents_rounds._carry_forward_error(self.results.get(node_id))
        )
        gen = agents_rounds._verified_content_rounds(
            self.user_key, self.project_id,
            spec=wave_spec, node=node, resolution=self.resolution, config=self.config,
            start_from_current=bool(recorded or again),
            start_source="the code a download stopped" if again else "current content",
            recorded_failure=recorded,
            carry_forward=carry,
            parent_execution_id=self.solve_execution_id, parent_coord=self.coord,
            attachment_id=self.attachment_id, exec_fn=None,
            grounding_loop_ctx=self.solve_ctx, grounding_base=self.solve_ground,
            extra_inputs={"planSiblings": self.goals[:20],
                          **({"upstreamOutputs": upstream_outputs} if upstream_outputs else {})},
            delegate_runner=self._traced_runner(node_id),
            # dev/132 (closes dev/131 F4): the paths the round's code
            # reads, looked up now as the acting user, a dataset the user
            # imported or installed since this session started among them,
            # and why each whose file failed to download could not be had,
            # kept for the Solve's run; one round's lookup at a time.
            dataset_paths_fn=lambda codes, formats, unavailable=None: self._dataset_paths_of(
                codes, formats, unavailable, node_id=node_id,
            ),
            # The collections the round's code reads, each looked up the
            # first time a round reads it, one round's lookup at a time, and
            # handed to the thread each attempt runs on.
            collections_fn=self._collections_of,
            # The downloads that failed in this Solve's run, a model's weights
            # among them, which no round downloads again.
            download_failures=self.solve_download_failures,
            # dev/133: the batch's memoized preview — one
            # description per artifact, reused by the emptiness
            # check and by the next node's input schema.
            result_summary_fn=self.schema_of_artifact,
            exec_user_key=self.user_key,
            acting_user=self.acting_user,
            artifact_session=self.artifact_session,
            secrets_fn=agents_grounding._exec_secrets_resolver(
                agents_grounding._keys_of(self.solve_ground, self.user_key, self.acting_user)),
            prior_outputs_fn=lambda: {
                nid: o["output"] for nid, o in self.wave_outputs.items() if o.get("output")
            },
            # dev/126: the batch resolves a data-loading node's
            # source before generating for it.
            resolve_source=agents_grounding._source_resolver(
                self.user_key, self.project_id, coord=self.coord,
                attachment_id=self.attachment_id,
                execution_id=self.solve_execution_id, config=self.config,
                manifest=self.manifest,
                extra_texts=(str((self.spec.get("dataflow") or {}).get("task") or ""),),
                # The rows as the batch holds them when the node's Finder is
                # asked: a read its rounds make keeps rows read again
                # (:meth:`_read_again_one_at_a_time`).
                catalog_rows=lambda: self.catalog_rows,
                asker=self.acting_user,
                lookups=self.dataset_lookups,
            ),
            # dev/131: this node may not outlive the session, so its budget is
            # what is left of the session's, and spending it is the session's stop.
            node_budget_s=max(
                int(self.session_deadline_s - (time.monotonic() - self.started)), 1
            ),
            budget_stop="session",
            # The datasets the loader it builds reads join its dataflow, or
            # are asked of its owner, as Build & validate's do; the asks read
            # the database one pool thread at a time.
            joins_the_dataflow=True,
            lookups=self.dataset_lookups,
            # The Solve's Stop ends the node's rounds before their next, as a
            # build's does (``SimulationDriver._validate``): the event the
            # Stop sets in this process, which a pool thread reads with no
            # read of the dataflow.
            stopped=self.stop.is_set,
        )
        try:
            while True:
                kind, data = next(gen)
                self.outcome_queue.put((node_id, "progress", {"kind": kind, **data}, None))
        except StopIteration as stop_iter:
            self.outcome_queue.put((node_id, "verified", stop_iter.value, None))
