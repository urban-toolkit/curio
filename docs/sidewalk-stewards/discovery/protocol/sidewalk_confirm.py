"""Confirmation, registry lookup and publication of the Sequential Discovery
of Sidewalk Error Types protocol.

``recurrence_gate`` applies a frozen type on separate confirmation blocks:
six jointly positive features across at least three independent blocks,
with positive agreement of at least 0.80 between two independent raters.
``error_susceptibility`` compares mask and network error rates between
opportunities with and without each condition, block-clustered, with Holm's
correction across the prespecified family.

``Registry`` opens only after the stopping decision and a successful freeze
and hash check; each lookup is recorded as reuse, local variant, new proposal
or unresolved, and any change to a tested definition afterwards needs a new
review version. ``publish`` needs the type confirmed, the researcher's
approval and an explicit confirmation.
"""

from __future__ import annotations

import time
from typing import Callable

from sidewalk_catalogue import Catalogue
from sidewalk_stats import clustered_rate_difference, holm_adjust, positive_agreement

#: What node code calls (its classes are imported by name).
__all__ = [
    "recurrence_gate",
    "error_susceptibility",
    "LOOKUP_OUTCOMES",
]

LOOKUP_OUTCOMES = ("reuse", "local_variant", "new_proposal", "unresolved")


class RegistryError(RuntimeError):
    """A registry or publication step the protocol does not allow now."""


def recurrence_gate(judgments: list[dict], *, min_features: int = 6, min_blocks: int = 3,
                    min_agreement: float = 0.80) -> dict:
    """Whether a type recurs on confirmation blocks.

    Each judgment is a dict with ``feature_id``, ``block_id``, ``rater_a``,
    ``rater_b`` (the two raters' names, who must differ) and ``a`` and ``b``
    (each rater's yes/no that the type is present). Features judged more than
    once count once (the first judgment).
    """
    seen: set[str] = set()
    pairs = []
    positive_blocks: set[str] = set()
    positives = 0
    for j in judgments:
        if j["rater_a"] == j["rater_b"]:
            raise ValueError("paired judgments must come from two independent raters")
        if j["feature_id"] in seen:
            continue
        seen.add(j["feature_id"])
        pairs.append((bool(j["a"]), bool(j["b"])))
        if j["a"] and j["b"]:
            positives += 1
            positive_blocks.add(str(j["block_id"]))
    agreement = positive_agreement(pairs)
    passed = (positives >= min_features and len(positive_blocks) >= min_blocks
              and agreement == agreement and agreement >= min_agreement)
    return {"jointly_positive": positives, "blocks": len(positive_blocks),
            "positive_agreement": agreement, "features": len(pairs), "passed": passed}


def error_susceptibility(opportunities: list[dict], conditions: list[str], *, alpha: float = 0.05) -> dict:
    """Mask and network error-rate differences for each condition, with
    Holm's correction across the family of conditions × two outcomes.

    Each opportunity has ``block_id``, ``mask_error`` and ``network_error``
    (0/1, correctly mapped ones included) and a 0/1 column per condition.
    """
    tests = {}
    for cond in conditions:
        for outcome in ("mask_error", "network_error"):
            tests[f"{cond}|{outcome}"] = clustered_rate_difference(opportunities, outcome=outcome, exposure=cond)
    holm = holm_adjust({k: v["p_value"] for k, v in tests.items()}, alpha=alpha)
    for k, v in tests.items():
        v.update({"holm_adjusted": holm[k]["adjusted"], "significant": holm[k]["rejected"],
                  "provisional": not v["supported"]})
    return tests


class Registry:
    """The gate on registry lookup and publication for one frozen catalogue."""

    def __init__(self, catalogue: Catalogue, stop_decision: dict | None, *,
                 clock: Callable[[], float] = time.time) -> None:
        self.catalogue = catalogue
        self.stop_decision = stop_decision
        self.clock = clock
        self.lookups: dict[str, dict] = {}
        self.confirmed: dict[str, dict] = {}
        self.approvals: dict[str, dict] = {}
        self.published: list[dict] = []
        self.log: list[dict] = []
        self.snapshot_hash: str | None = None

    def open(self) -> str:
        """Open lookup: needs the stopping decision to be a freeze and the
        catalogue's hash to match it. Returns the frozen snapshot's hash."""
        if not self.stop_decision or self.stop_decision.get("decision") != "frozen":
            raise RegistryError("registry lookup opens only after the stopping decision freezes the catalogue")
        if not self.catalogue.verify_hash(self.stop_decision["catalogue_hash"]):
            raise RegistryError("the catalogue no longer matches the frozen hash")
        self.snapshot_hash = self.stop_decision["catalogue_hash"]
        self.log.append({"at": self.clock(), "decision": "registry_opened", "hash": self.snapshot_hash})
        return self.snapshot_hash

    def record_lookup(self, type_id: str, outcome: str, registry_term: str = "", note: str = "") -> dict:
        if self.snapshot_hash is None:
            raise RegistryError("open the registry first")
        if outcome not in LOOKUP_OUTCOMES:
            raise RegistryError(f"outcome must be one of {LOOKUP_OUTCOMES}")
        if type_id not in self.catalogue.types:
            raise RegistryError(f"unknown type {type_id}")
        entry = {"type_id": type_id, "outcome": outcome, "registry_term": registry_term, "note": note,
                 "snapshot_hash": self.snapshot_hash, "at": self.clock()}
        self.lookups[type_id] = entry
        return entry

    def tested_definition_changed(self) -> bool:
        """Whether a definition changed after lookup (needs a new review version)."""
        return self.snapshot_hash is not None and self.catalogue.hash() != self.snapshot_hash

    def record_confirmation(self, type_id: str, gate: dict, susceptibility: dict | None = None) -> None:
        if not gate.get("passed"):
            raise RegistryError(f"{type_id} did not pass the recurrence gate")
        self.confirmed[type_id] = {"gate": gate, "susceptibility": susceptibility, "at": self.clock()}

    def approve(self, type_id: str, researcher: str) -> None:
        if not researcher:
            raise RegistryError("approval needs the researcher's name")
        self.approvals[type_id] = {"by": researcher, "at": self.clock()}

    def publish(self, type_id: str, *, confirm: bool = False) -> dict:
        """Publish a confirmed, approved type, with an explicit confirmation."""
        if self.tested_definition_changed():
            raise RegistryError("a tested definition changed after lookup; it needs a new review version")
        if type_id not in self.confirmed:
            raise RegistryError(f"{type_id} is not confirmed")
        if type_id not in self.approvals:
            raise RegistryError(f"{type_id} lacks the researcher's approval")
        if not confirm:
            raise RegistryError("publication needs an explicit confirmation")
        entry = {"type_id": type_id, "definition": self.catalogue.types[type_id].definition(),
                 "lookup": self.lookups.get(type_id), "approved_by": self.approvals[type_id]["by"],
                 "snapshot_hash": self.snapshot_hash, "at": self.clock()}
        self.published.append(entry)
        self.log.append({"at": entry["at"], "decision": "published", "type_id": type_id})
        return entry
