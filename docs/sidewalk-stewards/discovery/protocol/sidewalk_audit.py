"""The independent human audit of the Sequential Discovery of Sidewalk Error
Types protocol (``AuditSession``): fresh held-out blocks, drawn in the
prespecified audit order after the catalogue freezes, reviewed blind.

A card (``AuditSession.card``) shows the aerial image with each available
saved layer, the Tile2Net mask and the derived network, separately; it shows
no agent finding, no uncertainty band, no other sidewalk prediction and no
reference trace. The reviewer records **Looks right**, **Mark an error** or
**Unclear** per layer, with an optional location click or note and, when the
error could affect classification, the urban condition and discrepancy. Only
after the reviewer locks the verdict does the session reveal the agent's
assessment and compare the finding with the frozen catalogue.

The criterion passes when 72 assessable windows (at the protocol's settings)
hold zero verified uncatalogued pairs; one verified uncatalogued pair leaves
it unmet.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from sidewalk_catalogue import Catalogue
from sidewalk_frame import FramePartition

#: What node code calls (its classes are imported by name).
__all__ = [
    "VERDICTS",
]

#: What a reviewer records for each layer.
VERDICTS = ("looks_right", "mark_error", "unclear")
#: How a locked finding compares with the frozen catalogue.
COMPARISONS = ("uncatalogued", "missed_known", "agrees", "unresolved")


class AuditError(RuntimeError):
    """An audit action the protocol does not allow now."""


@dataclass
class AuditVerdict:
    """One layer's verdict on one audit window."""

    layer: str
    verdict: str
    location: tuple[float, float] | None = None
    note: str = ""
    condition: str = ""
    discrepancy: str = ""
    known_type: str = ""

    def __post_init__(self) -> None:
        if self.layer not in ("mask", "network"):
            raise ValueError("layer must be mask or network")
        if self.verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {VERDICTS}")


@dataclass
class _Window:
    block_id: str
    layers_available: dict
    verdicts: dict = field(default_factory=dict)
    unavailable: list = field(default_factory=list)
    locked: bool = False
    locked_at: float | None = None
    reviewer: str = ""
    comparison: dict | None = None


class AuditSession:
    """One prespecified audit over the frozen catalogue.

    *agent_findings* maps a block id to the agent's assessment of it, held
    sealed until that window's verdict is locked. *lead_verify* is the
    protocol lead's check of a reviewer's uncatalogued finding: it gets the
    window record and returns True when the pair is verified as outside the
    frozen definitions.
    """

    def __init__(
        self,
        partition: FramePartition,
        catalogue: Catalogue,
        frozen_hash: str,
        *,
        assessable_target: int = 72,
        agent_findings: dict | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not catalogue.verify_hash(frozen_hash):
            raise AuditError("the audit needs the frozen catalogue, and its hash must match the stopping decision")
        self.partition = partition
        self.catalogue = catalogue
        self.frozen_hash = frozen_hash
        self.target = assessable_target
        self._sealed = dict(agent_findings or {})
        self.clock = clock
        self.order = list(partition.order["audit"])
        self.cursor = 0
        self.windows: list[_Window] = []
        self.log: list[dict] = []

    # -- drawing and cards -------------------------------------------------
    @property
    def current(self) -> _Window | None:
        return self.windows[-1] if self.windows and not self.windows[-1].locked else None

    def next_window(self) -> str:
        if self.current is not None:
            raise AuditError("lock the open window's verdict before drawing the next")
        if self.finished():
            raise AuditError("the audit is finished")
        if self.cursor >= len(self.order):
            raise AuditError("the audit partition is exhausted")
        block_id = self.order[self.cursor]
        self.cursor += 1
        block = self.partition.blocks[block_id]
        layers = {"mask": bool(block.mask_path), "network": bool(block.network_path)}
        self.windows.append(_Window(block_id=block_id, layers_available=layers))
        return block_id

    def card(self) -> dict:
        """What the reviewer sees for the open window: the aerial image and
        each available saved layer, nothing else."""
        win = self.current
        if win is None:
            raise AuditError("no audit window is open")
        block = self.partition.blocks[win.block_id]
        return {
            "block_id": win.block_id,
            "feature_id": block.feature_id,
            "aerial": block.imagery_path,
            "context": list(block.context_tiles),
            "layers": {name: (getattr(block, f"{name}_path") if ok else None)
                       for name, ok in win.layers_available.items()},
            "choices": ["Looks right", "Mark an error", "Unclear"],
        }

    def agent_finding(self, block_id: str) -> dict:
        """The agent's assessment of a window, only once its verdict is locked."""
        win = next((w for w in self.windows if w.block_id == block_id), None)
        if win is None or not win.locked:
            raise AuditError("agent findings stay concealed until the reviewer locks the verdict")
        return self._sealed.get(block_id, {})

    # -- verdicts ----------------------------------------------------------
    def record(self, verdict: AuditVerdict) -> None:
        win = self.current
        if win is None:
            raise AuditError("no audit window is open")
        if not win.layers_available.get(verdict.layer):
            raise AuditError(f"the {verdict.layer} layer is unavailable for this window")
        win.verdicts[verdict.layer] = verdict

    def lock(self, reviewer: str) -> dict:
        """Lock the open window's evidence and verdict. Every available layer
        needs a verdict; unavailable layers are recorded separately."""
        win = self.current
        if win is None:
            raise AuditError("no audit window is open")
        missing = [layer for layer, ok in win.layers_available.items() if ok and layer not in win.verdicts]
        if missing:
            raise AuditError(f"record a verdict for {missing} before locking")
        if not any(win.layers_available.values()):
            win.unavailable = ["mask", "network"]
        win.unavailable = [layer for layer, ok in win.layers_available.items() if not ok]
        win.locked = True
        win.locked_at = self.clock()
        win.reviewer = reviewer
        self.log.append({"at": win.locked_at, "actor": reviewer, "decision": "verdict_locked",
                         "block_id": win.block_id})
        return self._compare(win)

    @staticmethod
    def _assessable(win: _Window) -> bool:
        available = [layer for layer, ok in win.layers_available.items() if ok]
        return bool(available) and all(win.verdicts[layer].verdict != "unclear" for layer in available)

    def _compare(self, win: _Window) -> dict:
        """After the lock: each flagged layer against the frozen catalogue and
        the agent's assessment."""
        agent = self._sealed.get(win.block_id, {})
        agent_types = {k.get("type_id") for k in agent.get("known_types") or []}
        findings = []
        for layer, v in win.verdicts.items():
            if v.verdict == "unclear":
                kind = "unresolved"
            elif v.verdict == "looks_right":
                kind = "agrees"
            elif v.known_type and v.known_type in self.catalogue.types:
                kind = "missed_known" if v.known_type not in agent_types else "agrees"
            elif v.condition and v.discrepancy:
                kind = "uncatalogued"
            else:
                kind = "unresolved"  # an error without the condition and discrepancy cannot be classified
            findings.append({"layer": layer, "kind": kind, "verdict": v.verdict, "known_type": v.known_type,
                             "condition": v.condition, "discrepancy": v.discrepancy})
        win.comparison = {
            "block_id": win.block_id,
            "assessable": self._assessable(win),
            "unavailable_layers": win.unavailable,
            "findings": findings,
            "agent_status": agent.get("review_status"),
            "agent_known_types": sorted(t for t in agent_types if t),
            "agent_proposals": agent.get("proposed_novelties") or [],
            "verified_uncatalogued": None,
        }
        return win.comparison

    def verify_uncatalogued(self, actor: str, block_id: str, verified: bool, reason: str) -> None:
        """The protocol lead's check of an uncatalogued finding."""
        win = next((w for w in self.windows if w.block_id == block_id and w.locked), None)
        if win is None or not any(f["kind"] == "uncatalogued" for f in win.comparison["findings"]):
            raise AuditError("no locked uncatalogued finding for that window")
        win.comparison["verified_uncatalogued"] = verified
        self.log.append({"at": self.clock(), "actor": actor, "decision": "uncatalogued_checked",
                         "block_id": block_id, "verified": verified, "reason": reason})

    # -- result ------------------------------------------------------------
    def assessable_count(self) -> int:
        return sum(1 for w in self.windows if w.locked and w.comparison["assessable"])

    def verified_uncatalogued(self) -> int:
        return sum(1 for w in self.windows if w.locked and w.comparison["verified_uncatalogued"])

    def pending_checks(self) -> list[str]:
        return [w.block_id for w in self.windows if w.locked
                and any(f["kind"] == "uncatalogued" for f in w.comparison["findings"])
                and w.comparison["verified_uncatalogued"] is None]

    def finished(self) -> bool:
        return self.verified_uncatalogued() > 0 or self.assessable_count() >= self.target

    def result(self) -> dict:
        """``passed`` (zero verified uncatalogued pairs in the target number of
        assessable windows), ``unmet`` (a verified uncatalogued pair) or
        ``incomplete``, with the counts behind it."""
        if self.verified_uncatalogued() > 0:
            outcome = "unmet"
        elif self.assessable_count() >= self.target and not self.pending_checks():
            outcome = "passed"
        else:
            outcome = "incomplete"
        kinds: dict[str, int] = {}
        for w in self.windows:
            if w.locked:
                for f in w.comparison["findings"]:
                    kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
        return {
            "outcome": outcome,
            "assessable": self.assessable_count(),
            "target": self.target,
            "drawn": len(self.windows),
            "verified_uncatalogued": self.verified_uncatalogued(),
            "pending_checks": self.pending_checks(),
            "findings": kinds,
            "catalogue_hash": self.frozen_hash,
        }
