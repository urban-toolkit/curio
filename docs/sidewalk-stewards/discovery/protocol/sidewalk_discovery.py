"""The package-owned coordinator of the Sequential Discovery of Sidewalk Error
Types protocol (``DiscoveryRun``): it hands out windows in the locked order,
records the disposition of each before it updates the counter, pauses for the
protocol lead's check of a proposed novelty, starts a new attempt after a
verified novelty or a material change, freezes the catalogue at an attempt's
boundary, and reports saturation unestablished with the provisional
catalogue when the screening ceiling or the frame runs out.

Every decision is in ``log`` with its actor, reason and time, and the whole
run serializes (``to_dict``) for the run record.

Stages: ``exploration`` (the per-cell exploration wave that builds the first
catalogue), ``formal`` (the sequential test), then ``frozen`` or
``saturation_unestablished``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from sidewalk_catalogue import Catalogue, ErrorType
from sidewalk_config import CityConfig, canonical_hash, config_hash
from sidewalk_frame import FramePartition

#: What node code calls (its classes are imported by name).
__all__ = [
    "DISPOSITIONS",
    "VERIFICATION_OUTCOMES",
]

#: What the coordinator records for a formal window.
DISPOSITIONS = ("assessable", "proposed_novelty", "unresolved", "duplicate")
#: What the protocol lead's check of a proposal can find.
VERIFICATION_OUTCOMES = ("verified", "rejected_supported", "inconclusive")


class ProtocolError(RuntimeError):
    """An action the protocol does not allow in the run's current state."""


@dataclass
class RunPlan:
    """What the run plan fixes before discovery: the named protocol lead, the
    model and its settings, the prompt's hash, and the frame's hash."""

    protocol_lead: str
    model: dict
    prompt_hash: str
    frame_hash: str
    config_hash: str
    seed: int

    def to_dict(self) -> dict:
        return dict(self.__dict__)


class DiscoveryRun:
    def __init__(
        self,
        config: CityConfig,
        partition: FramePartition,
        plan: RunPlan,
        catalogue: Catalogue | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if plan.frame_hash != partition.frame_hash:
            raise ProtocolError("the run plan names another frame than the partition's")
        if plan.config_hash != config_hash(config):
            raise ProtocolError("the run plan names other city settings than the ones given")
        if plan.seed != partition.seed:
            raise ProtocolError("the run plan seed does not match the locked draw")
        if not plan.protocol_lead:
            raise ProtocolError("the run plan must name the protocol lead")
        self.config = config
        self.partition = partition
        self.plan = plan
        self.catalogue = catalogue or Catalogue()
        self.clock = clock

        self.stage = "exploration"
        self.screened = 0  # every screened window, exploration and formal, unresolved included
        self.cursor = {"exploration": 0, "discovery": 0}
        self.attempt = 0
        self.zero_count = 0
        self.assessable = 0  # formal assessable windows, all attempts
        self.pending: dict | None = None
        self.frame_defect: dict | None = None
        self.records: list[dict] = []
        self.log: list[dict] = []
        self.exploration_proposals: list[dict] = []
        self.seen_features: dict[str, str] = {}
        self.attempts: list[dict] = []
        self.stop_decision: dict | None = None
        self.type_discoveries: list[dict] = []
        self._log("system", "run_opened", "run plan recorded", plan=plan.to_dict())

    # -- helpers -----------------------------------------------------------
    def _log(self, actor: str, decision: str, reason: str, **details) -> dict:
        entry = {"at": self.clock(), "actor": actor, "decision": decision, "reason": reason, **details}
        self.log.append(entry)
        return entry

    def _require_lead(self, actor: str) -> None:
        if actor != self.plan.protocol_lead:
            raise ProtocolError(f"only the protocol lead ({self.plan.protocol_lead}) may make this decision")

    def boundary(self, attempt: int | None = None) -> int:
        return self.config.boundary(attempt or self.attempt)

    @property
    def remaining_budget(self) -> int:
        return self.config.discovery_cap - self.screened

    def _stream(self) -> str:
        return "exploration" if self.stage == "exploration" else "discovery"

    def _check_can_draw(self) -> None:
        if self.stage in ("frozen", "saturation_unestablished"):
            raise ProtocolError(f"discovery is closed ({self.stage})")
        if self.pending is not None:
            raise ProtocolError("a proposed novelty awaits the protocol lead's check; the count is paused")
        if self.frame_defect is not None:
            raise ProtocolError("a sampling-frame defect must be resolved before continuing")
        if self.remaining_budget <= 0:
            raise ProtocolError("the screening ceiling is spent")

    def next_window(self) -> str:
        """The next block id in the locked order of the current stream."""
        self._check_can_draw()
        stream = self._stream()
        order = self.partition.order[stream]
        if self.cursor[stream] >= len(order):
            if stream == "exploration":
                raise ProtocolError("the exploration wave is complete; open the formal stream")
            self._close_unestablished("frame_exhausted")
            raise ProtocolError("the discovery frame is exhausted")
        return order[self.cursor[stream]]

    def _take(self, block_id: str) -> dict:
        expected = self.next_window()
        if block_id != expected:
            raise ProtocolError(f"windows follow the locked order: expected {expected}, got {block_id}")
        stream = self._stream()
        self.cursor[stream] += 1
        self.screened += 1
        block = self.partition.blocks[block_id]
        duplicate_of = self.seen_features.get(block.feature_id)
        if duplicate_of is None:
            self.seen_features[block.feature_id] = block_id
        return {
            "seq": self.screened,
            "block_id": block_id,
            "feature_id": block.feature_id,
            "sector": block.sector,
            "band": block.band,  # kept for reporting; never shown when coding
            "stage": self.stage,
            "attempt": self.attempt,
            "catalogue_version": self.catalogue.version,
            "duplicate_of": duplicate_of,
            "at": self.clock(),
        }

    # -- exploration -------------------------------------------------------
    def record_exploration(self, block_id: str, result: dict) -> dict:
        """Record one exploration window. *result* is the agent's
        disposition (``agent_disposition``); its proposals go to the lead for
        the first catalogue."""
        if self.stage != "exploration":
            raise ProtocolError("the exploration wave is closed")
        rec = self._take(block_id)
        rec["disposition"] = "duplicate" if rec["duplicate_of"] else result["disposition"]
        rec["reason"] = result.get("reason")
        self.records.append(rec)
        for prop in result.get("proposals") or []:
            self.exploration_proposals.append({"block_id": block_id, **prop})
        self._after_record()
        return rec

    def open_formal_stream(self, actor: str, reason: str = "exploration complete") -> dict:
        """Freeze the first catalogue and open attempt 1 of the formal stream.
        Needs the whole exploration wave screened and the lead's sign-off."""
        self._require_lead(actor)
        if self.stage != "exploration":
            raise ProtocolError("the formal stream is already open")
        if self.cursor["exploration"] < len(self.partition.order["exploration"]):
            raise ProtocolError(
                f"screen all {len(self.partition.order['exploration'])} exploration windows first "
                f"({self.cursor['exploration']} screened)"
            )
        catalogue_hash = self.catalogue.freeze()
        self.stage = "formal"
        self._start_attempt(actor, reason, catalogue_hash)
        return self.status()

    def _start_attempt(self, actor: str, reason: str, catalogue_hash: str) -> None:
        if self.attempts:
            self.attempts[-1]["closed_at_assessable"] = self.assessable
            self.attempts[-1]["closed_reason"] = reason
        self.attempt += 1
        self.zero_count = 0
        self.attempts.append({
            "attempt": self.attempt,
            "boundary": self.boundary(),
            "catalogue_version": self.catalogue.version,
            "catalogue_hash": catalogue_hash,
            "model": dict(self.plan.model),
            "prompt_hash": self.plan.prompt_hash,
            "opened_at_assessable": self.assessable,
            "opened_at_screened": self.screened,
        })
        self._log(actor, "attempt_opened", reason, attempt=self.attempt, boundary=self.boundary(),
                  catalogue_version=self.catalogue.version, catalogue_hash=catalogue_hash)

    # -- formal stream -----------------------------------------------------
    def record_window(self, block_id: str, result: dict) -> dict:
        """Record the disposition of one formal window, then update the count.

        *result* is the agent's disposition: ``assessable``,
        ``proposed_novelty`` (with ``proposals``) or ``unresolved`` (with
        ``reason``). A window whose feature was already reviewed is recorded
        as ``duplicate`` whatever the agent said, and blocks the stream until
        the frame defect is resolved.
        """
        if self.stage != "formal":
            raise ProtocolError(f"the formal stream is not open ({self.stage})")
        if not self.catalogue.verify_hash(self.attempts[-1]["catalogue_hash"]):
            raise ProtocolError("the catalogue changed during a locked attempt")
        disposition = result.get("disposition")
        if disposition not in DISPOSITIONS:
            raise ProtocolError(f"unknown disposition {disposition!r}")
        rec = self._take(block_id)
        if rec["duplicate_of"]:
            disposition = "duplicate"
        rec["disposition"] = disposition
        rec["reason"] = result.get("reason")
        rec["counted_zero"] = False
        self.records.append(rec)

        if disposition == "assessable":
            self.assessable += 1
            self.zero_count += 1
            rec["counted_zero"] = True
            rec["zero_count"] = self.zero_count
            self._maybe_freeze()
        elif disposition == "proposed_novelty":
            self.assessable += 1
            rec["proposals"] = result.get("proposals") or []
            self.pending = rec
            self._log("coordinator", "count_paused", "proposed novelty awaits the protocol lead",
                      block_id=block_id, seq=rec["seq"])
        elif disposition == "unresolved":
            self._log("coordinator", "unresolved_logged", rec["reason"] or "unresolved",
                      block_id=block_id, sector=rec["sector"], band=rec["band"])
        elif disposition == "duplicate":
            self.frame_defect = {"block_id": block_id, "duplicate_of": rec["duplicate_of"]}
            self._log("coordinator", "duplicate_recorded",
                      "previously reviewed feature; excluded from independent support",
                      block_id=block_id, duplicate_of=rec["duplicate_of"])
        self._after_record()
        return rec

    def verify_proposal(self, actor: str, outcome: str, reason: str, new_type: ErrorType | None = None) -> dict:
        """The protocol lead's check of the pending proposal against the
        frozen definitions.

        ``verified`` needs the new type: it opens the next catalogue version
        with it and starts a new attempt whose count starts at zero.
        ``rejected_supported`` records the window as zero novelty (the
        evidence supports that judgment). ``inconclusive`` records it as
        unresolved.
        """
        self._require_lead(actor)
        if self.pending is None:
            raise ProtocolError("no proposal awaits a check")
        if outcome not in VERIFICATION_OUTCOMES:
            raise ProtocolError(f"outcome must be one of {VERIFICATION_OUTCOMES}")
        if outcome == "verified":
            if new_type is None:
                raise ProtocolError("a verified novelty needs its new type")
            if new_type.type_id in self.catalogue.types:
                raise ProtocolError("a verified novelty needs a distinct type ID")
        rec = self.pending
        self.pending = None
        rec["verification"] = {"outcome": outcome, "reason": reason, "by": actor, "at": self.clock()}
        if outcome == "verified":
            new_type.origin = {"block_id": rec["block_id"], "seq": rec["seq"], "attempt": self.attempt,
                               "catalogue_version": self.catalogue.version}
            new_type.supporting_blocks = [rec["block_id"]]
            self.catalogue.next_version()
            self.catalogue.add(new_type)
            catalogue_hash = self.catalogue.freeze()
            rec["disposition_final"] = "verified_novelty"
            self.type_discoveries.append({
                "type_id": new_type.type_id, "seq": rec["seq"], "assessable": self.assessable,
                "block_id": rec["block_id"],
            })
            self._log(actor, "novelty_verified", reason, block_id=rec["block_id"], type_id=new_type.type_id)
            if self.stage == "formal":
                self._start_attempt(actor, f"verified novelty {new_type.type_id}", catalogue_hash)
        elif outcome == "rejected_supported":
            rec["disposition_final"] = "zero_novelty"
            rec["counted_zero"] = True
            self.zero_count += 1
            rec["zero_count"] = self.zero_count
            self._log(actor, "proposal_rejected", reason, block_id=rec["block_id"])
            self._maybe_freeze()
        else:
            rec["disposition_final"] = "unresolved"
            self.assessable -= 1  # an inconclusive check is not an assessable window
            self._log(actor, "proposal_inconclusive", reason, block_id=rec["block_id"])
        self._after_record()
        return rec

    def material_change(self, actor: str, reason: str, *, revise: Callable[[Catalogue], None] | None = None,
                        model: dict | None = None, prompt_hash: str | None = None) -> dict:
        """A material protocol change signed off by the lead: broadening or
        splitting a type, new evidence or verification rules, new eligibility
        or coverage limits, or a new model, prompt or inference settings. It
        closes the attempt and opens the next one on fresh windows."""
        self._require_lead(actor)
        if self.stage != "formal":
            raise ProtocolError("material changes during discovery apply to the formal stream")
        if self.pending is not None:
            raise ProtocolError("check the pending proposal first")
        self.catalogue.next_version()
        if revise is not None:
            revise(self.catalogue)
        if model is not None:
            self.plan.model = dict(model)
        if prompt_hash is not None:
            self.plan.prompt_hash = prompt_hash
        catalogue_hash = self.catalogue.freeze()
        self._log(actor, "material_change", reason, catalogue_version=self.catalogue.version,
                  model=self.plan.model, prompt_hash=self.plan.prompt_hash)
        self._start_attempt(actor, f"material change: {reason}", catalogue_hash)
        return self.status()

    def resolve_frame_defect(self, actor: str, reason: str) -> None:
        """The lead's record that the duplicate's frame defect is resolved."""
        self._require_lead(actor)
        if self.frame_defect is None:
            raise ProtocolError("no frame defect is open")
        self._log(actor, "frame_defect_resolved", reason, **self.frame_defect)
        self.frame_defect = None

    # -- stopping ----------------------------------------------------------
    def _maybe_freeze(self) -> None:
        if self.stage == "formal" and self.zero_count >= self.boundary():
            self.stage = "frozen"
            catalogue_hash = self.catalogue.freeze()
            self.attempts[-1]["closed_at_assessable"] = self.assessable
            self.attempts[-1]["closed_reason"] = "boundary reached"
            self.stop_decision = {
                "decision": "frozen",
                "attempt": self.attempt,
                "boundary": self.boundary(),
                "assessable_window": self.assessable,
                "screened": self.screened,
                "catalogue_version": self.catalogue.version,
                "catalogue_hash": catalogue_hash,
                "at": self.clock(),
            }
            self._log("coordinator", "catalogue_frozen",
                      f"attempt {self.attempt} reached {self.boundary()} zero-novelty windows",
                      stop_decision=dict(self.stop_decision))

    def _close_unestablished(self, why: str) -> None:
        if self.stage in ("frozen", "saturation_unestablished"):
            return
        self.stage = "saturation_unestablished"
        boundary = self.boundary() if self.attempt else self.boundary(1)
        self.stop_decision = {
            "decision": "saturation_unestablished",
            "why": why,
            "attempt": self.attempt,
            "boundary": boundary,
            "zero_count": self.zero_count,
            "remaining_evidence": boundary - self.zero_count,
            "screened": self.screened,
            "catalogue_version": self.catalogue.version,
            "catalogue_hash": self.catalogue.freeze(),
            "catalogue_status": "provisional",
            "at": self.clock(),
        }
        self._log("coordinator", "saturation_unestablished",
                  f"{why}: attempt {self.attempt} needs {self.stop_decision['remaining_evidence']} more "
                  "fresh zero-novelty windows; the provisional catalogue is retained",
                  stop_decision=dict(self.stop_decision))

    def _after_record(self) -> None:
        if self.stage == "frozen" or self.pending is not None:
            return
        if self.remaining_budget <= 0:
            self._close_unestablished("budget_exhausted")

    # -- reports -----------------------------------------------------------
    def status(self) -> dict:
        return {
            "stage": self.stage,
            "attempt": self.attempt,
            "boundary": self.boundary() if self.attempt else self.boundary(1),
            "zero_count": self.zero_count,
            "assessable": self.assessable,
            "screened": self.screened,
            "remaining_budget": self.remaining_budget,
            "paused": self.pending is not None,
            "frame_defect": self.frame_defect,
            "catalogue_version": self.catalogue.version,
            "catalogue_hash": self.catalogue.hash(),
            "stop_decision": self.stop_decision,
        }

    def coverage_report(self) -> dict:
        """Screened and unresolved windows by sector and by band, with the
        unresolved reasons, checked against the calibrated limits when the
        city has them. ``whole_frame_claim`` is withheld when any limit is
        passed or no limits were calibrated."""
        formal = [r for r in self.records if r["stage"] == "formal"]
        out: dict = {"by_sector": {}, "by_band": {}, "reasons": {}}
        for r in formal:
            unresolved = (r.get("disposition_final") or r["disposition"]) == "unresolved"
            for key, table in ((r["sector"], out["by_sector"]), (r["band"], out["by_band"])):
                cell = table.setdefault(key, {"screened": 0, "unresolved": 0})
                cell["screened"] += 1
                cell["unresolved"] += int(unresolved)
            if unresolved:
                reason = r.get("reason") or (r.get("verification") or {}).get("reason") or "unspecified"
                out["reasons"][reason] = out["reasons"].get(reason, 0) + 1
        limits = self.config.unresolved_limits
        breaches = []
        if limits:
            for dim in ("band", "sector"):
                cap = (limits.get(f"max_share_by_{dim}") or {})
                minimum = int(limits.get("min_reporting_count", 0))
                for key, cell in out[f"by_{dim}"].items():
                    share = cell["unresolved"] / cell["screened"] if cell["screened"] else 0.0
                    limit = cap.get(key, cap.get("*"))
                    if limit is not None and share > float(limit):
                        breaches.append(f"{dim} {key}: unresolved share {share:.2f} over {limit}")
                    if cell["screened"] - cell["unresolved"] < minimum:
                        breaches.append(f"{dim} {key}: fewer than {minimum} assessable windows")
        out["breaches"] = breaches
        out["limits_calibrated"] = bool(limits)
        out["whole_frame_claim"] = bool(limits) and not breaches
        return out

    def discovery_curve(self) -> list[dict]:
        """Cumulative verified types against usable review effort, with the
        distinct blocks supporting each type so far."""
        curve = []
        for i, d in enumerate(self.type_discoveries, start=1):
            t = self.catalogue.types.get(d["type_id"])
            curve.append({"types": i, "assessable": d["assessable"], "screened": d["seq"],
                          "type_id": d["type_id"],
                          "supporting_blocks": len(set(t.supporting_blocks)) if t else 1})
        return curve

    def run_record(self) -> dict:
        """The run record the protocol asks to keep."""
        return {
            "plan": self.plan.to_dict(),
            "frame_hash": self.partition.frame_hash,
            "seed": self.partition.seed,
            "ordered_windows": {k: v for k, v in self.partition.order.items() if k in ("exploration", "discovery")},
            "holdouts": {k: v for k, v in self.partition.order.items() if k in ("development", "audit", "confirmation")},
            "excluded": self.partition.excluded,
            "catalogue": self.catalogue.to_dict(),
            "attempts": self.attempts,
            "records": self.records,
            "log": self.log,
            "status": self.status(),
            "coverage": self.coverage_report(),
            "discovery_curve": self.discovery_curve(),
            "record_hash": canonical_hash({"records": self.records, "log": self.log}),
        }
