"""A city's settings for the Sequential Discovery of Sidewalk Error Types
protocol (``CityConfig``): its novelty tolerance and risk budget, sectors and
uncertainty bands, partition sizes, screening ceiling, recurrence gate,
exclusion rules and the unresolved-case limits that calibration sets.

The ``load_city_config`` function reads JSON settings from a file. The
``config_hash`` function identifies the settings a run was made under.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sidewalk_stats import attempt_boundary, audit_size

#: What node code calls (its classes are imported by name).
__all__ = [
    "load_city_config",
    "config_hash",
    "uncertainty_band",
    "flagged_pixel_count",
    "canonical_hash",
]


def canonical_hash(value: Any) -> str:
    """The SHA-256 of *value* as canonical JSON (sorted keys, no spaces)."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class CityConfig:
    """One city's protocol settings. ``raw`` keeps the file as read."""

    city: str
    sectors: list[str]
    band_names: list[str]
    band_cuts: list[int]
    grayscale_threshold: int = 200
    delta: float = 0.05
    alpha_agent: float = 0.025
    alpha_audit: float = 0.025
    discovery_cap: int = 360
    exploration_per_cell: int = 3
    development_per_cell: int = 1
    audit_assessable: int = 72
    audit_blocks: int = 0
    confirmation_blocks: int = 0
    recurrence_min_features: int = 6
    recurrence_min_blocks: int = 3
    recurrence_min_agreement: float = 0.80
    family_alpha: float = 0.05
    unresolved_limits: dict | None = None
    exclusion_rules: dict = field(default_factory=dict)
    seed: int = 0
    raw: dict = field(default_factory=dict)

    # -- derived quantities -------------------------------------------------
    @property
    def cells(self) -> list[tuple[str, str]]:
        """Every (sector, band) cell, in the file's order."""
        return [(s, b) for s in self.sectors for b in self.band_names]

    @property
    def exploration_windows(self) -> int:
        return self.exploration_per_cell * len(self.cells)

    @property
    def development_windows(self) -> int:
        return self.development_per_cell * len(self.cells)

    @property
    def formal_capacity(self) -> int:
        """The formal draws the ceiling leaves after exploration."""
        return self.discovery_cap - self.exploration_windows

    def boundary(self, attempt: int) -> int:
        return attempt_boundary(attempt, self.delta, self.alpha_agent)

    def audit_size(self) -> int:
        return audit_size(self.delta, self.alpha_audit)

    def validate(self) -> list[str]:
        """What is wrong with the settings, as sentences; empty when none."""
        problems = []
        if len(self.band_names) != len(self.band_cuts) + 1:
            problems.append("band_names needs one more entry than band_cuts")
        if sorted(self.band_cuts) != list(self.band_cuts):
            problems.append("band_cuts must increase")
        if self.formal_capacity < self.boundary(1):
            problems.append(
                f"the ceiling of {self.discovery_cap} leaves {self.formal_capacity} formal draws, "
                f"fewer than the first boundary of {self.boundary(1)}"
            )
        if self.audit_assessable < self.audit_size():
            problems.append(
                f"audit_assessable {self.audit_assessable} is below the {self.audit_size()} "
                "zero-finding windows the audit risk requires"
            )
        if len(set(self.sectors)) != len(self.sectors):
            problems.append("sector names repeat")
        return problems

    def to_dict(self) -> dict:
        out = copy.deepcopy(self.raw) if self.raw else {}
        out.update({
            "city": self.city,
            "sectors": list(self.sectors),
            "uncertainty": {
                "grayscale_threshold": self.grayscale_threshold,
                "band_names": list(self.band_names),
                "band_cuts": list(self.band_cuts),
                **{k: v for k, v in (self.raw.get("uncertainty") or {}).items()
                   if k not in {"grayscale_threshold", "band_names", "band_cuts"}},
            },
            "novelty": {"delta": self.delta, "alpha_agent": self.alpha_agent, "alpha_audit": self.alpha_audit},
            "partitions": {
                "discovery_cap": self.discovery_cap,
                "exploration_per_cell": self.exploration_per_cell,
                "development_per_cell": self.development_per_cell,
                "audit_assessable": self.audit_assessable,
                "audit_blocks": self.audit_blocks,
                "confirmation_blocks": self.confirmation_blocks,
            },
            "confirmation": {
                "recurrence_min_features": self.recurrence_min_features,
                "recurrence_min_blocks": self.recurrence_min_blocks,
                "recurrence_min_agreement": self.recurrence_min_agreement,
                "family_alpha": self.family_alpha,
            },
            "unresolved_limits": copy.deepcopy(self.unresolved_limits),
            "exclusion_rules": copy.deepcopy(self.exclusion_rules),
            "seed": self.seed,
        })
        return out

    @classmethod
    def from_dict(cls, data: dict) -> "CityConfig":
        unc = data.get("uncertainty", {})
        nov = data.get("novelty", {})
        par = data.get("partitions", {})
        con = data.get("confirmation", {})
        cfg = cls(
            city=data["city"],
            sectors=list(data["sectors"]),
            band_names=list(unc.get("band_names", ["zero", "low", "high"])),
            band_cuts=[int(x) for x in unc.get("band_cuts", [0, 6470])],
            grayscale_threshold=int(unc.get("grayscale_threshold", 200)),
            delta=float(nov.get("delta", 0.05)),
            alpha_agent=float(nov.get("alpha_agent", 0.025)),
            alpha_audit=float(nov.get("alpha_audit", 0.025)),
            discovery_cap=int(par.get("discovery_cap", 360)),
            exploration_per_cell=int(par.get("exploration_per_cell", 3)),
            development_per_cell=int(par.get("development_per_cell", 1)),
            audit_assessable=int(par.get("audit_assessable", 72)),
            audit_blocks=int(par.get("audit_blocks", 0)),
            confirmation_blocks=int(par.get("confirmation_blocks", 0)),
            recurrence_min_features=int(con.get("recurrence_min_features", 6)),
            recurrence_min_blocks=int(con.get("recurrence_min_blocks", 3)),
            recurrence_min_agreement=float(con.get("recurrence_min_agreement", 0.80)),
            family_alpha=float(con.get("family_alpha", 0.05)),
            unresolved_limits=copy.deepcopy(data.get("unresolved_limits")),
            exclusion_rules=copy.deepcopy(data.get("exclusion_rules", {})),
            seed=int(data.get("seed", 0)),
            raw=copy.deepcopy(data),
        )
        problems = cfg.validate()
        if problems:
            raise ValueError("; ".join(problems))
        return cfg


def load_city_config(path: str | Path) -> CityConfig:
    """Read a city's settings from its JSON file and check them."""
    return CityConfig.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def config_hash(config: CityConfig) -> str:
    """The SHA-256 that names the settings a run was made under."""
    return canonical_hash(config.to_dict())


def uncertainty_band(flagged_pixels: int, cuts: list[int], names: list[str]) -> str:
    """The uncertainty band of a window whose confidence raster has
    *flagged_pixels* pixels below the grayscale threshold. With example cuts
    ``[0, 6470]``: 0 is the first band, 1 to 6,470 the second, more the
    third."""
    if flagged_pixels < 0:
        raise ValueError("a pixel count cannot be negative")
    for cut, name in zip(cuts, names):
        if flagged_pixels <= cut:
            return name
    return names[-1]


def flagged_pixel_count(confidence, threshold: int = 200) -> int:
    """The pixels of a grayscale confidence raster (an array, or nested lists
    of rows) whose value is below *threshold*."""
    try:
        import numpy as np  # noqa: PLC0415

        arr = np.asarray(confidence)
        if arr.ndim == 3:  # an RGB(A) rendering of a grayscale raster
            arr = arr[..., 0]
        return int((arr < threshold).sum())
    except ImportError:  # the count without numpy
        return sum(1 for row in confidence for v in row if v < threshold)
