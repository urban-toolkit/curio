"""The catalogue of condition–error types (``Catalogue``): each type pairs an
observable urban condition with a specific mapping discrepancy on the mask or
the network (``ErrorType``). A catalogue version is frozen while an attempt
runs; a verified novelty or a material change makes the next version, and
every version keeps its SHA-256 so a run can prove which definitions it
tested.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

from sidewalk_config import canonical_hash

#: What node code calls (its classes are imported by name).
__all__ = [
    "LAYERS",
]

#: The saved outputs a discrepancy can sit on.
LAYERS = ("mask", "network")


@dataclass
class ErrorType:
    """One condition–error pair.

    ``condition`` is the observable urban condition (a path entering a paved
    plaza); ``discrepancy`` the specific mapping outcome (the network ends at
    the plaza's edge); ``layer`` mask or network. ``evidence_rule`` says what a
    reviewer must see to code it. ``origin`` names the window and version
    that proposed it; ``status`` is ``provisional`` until confirmation.
    """

    type_id: str
    condition: str
    discrepancy: str
    layer: str
    evidence_rule: str = ""
    origin: dict = field(default_factory=dict)
    status: str = "provisional"
    supporting_blocks: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.layer not in LAYERS:
            raise ValueError(f"layer must be one of {LAYERS}, got {self.layer!r}")
        if not self.condition.strip() or not self.discrepancy.strip():
            raise ValueError("a type needs both a condition and a discrepancy")

    def definition(self) -> dict:
        """The part of a type that the stopping test depends on."""
        return {k: getattr(self, k) for k in ("type_id", "condition", "discrepancy", "layer", "evidence_rule")}


class Catalogue:
    """Versioned catalogue of condition–error types.

    ``version`` starts at 0 for the empty draft. ``freeze()`` locks the
    current definitions and returns their hash; any change after that needs
    ``next_version(reason)``, which copies the definitions into an unfrozen
    version. ``versions`` keeps every frozen version's hash and definitions.
    """

    def __init__(self, types: list[ErrorType] | None = None, version: int = 0) -> None:
        self.types: dict[str, ErrorType] = {}
        self.version = version
        self.frozen = False
        self.versions: list[dict] = []
        for t in types or []:
            self.add(t)

    # -- edits ------------------------------------------------------------
    def add(self, error_type: ErrorType) -> None:
        if self.frozen:
            raise PermissionError(f"catalogue version {self.version} is frozen; open the next version first")
        if error_type.type_id in self.types:
            raise ValueError(f"type {error_type.type_id} already exists")
        self.types[error_type.type_id] = error_type

    def revise(self, type_id: str, **changes) -> None:
        """Broaden, narrow or reword a type (a material change)."""
        if self.frozen:
            raise PermissionError(f"catalogue version {self.version} is frozen; open the next version first")
        current = self.types[type_id]
        self.types[type_id] = ErrorType(**{**asdict(current), **changes})

    def remove(self, type_id: str) -> None:
        if self.frozen:
            raise PermissionError(f"catalogue version {self.version} is frozen; open the next version first")
        del self.types[type_id]

    # -- versions ---------------------------------------------------------
    def definitions(self) -> list[dict]:
        return [self.types[k].definition() for k in sorted(self.types)]

    def hash(self) -> str:
        return canonical_hash({"version": self.version, "types": self.definitions()})

    def freeze(self) -> str:
        """Lock this version and record its hash."""
        if not self.frozen:
            self.frozen = True
            self.versions.append({"version": self.version, "hash": self.hash(), "types": self.definitions()})
        return self.hash()

    def next_version(self) -> int:
        """Open the next version, its definitions copied from this one."""
        if not self.frozen:
            self.freeze()
        self.version += 1
        self.frozen = False
        return self.version

    def verify_hash(self, expected: str) -> bool:
        """Whether the frozen definitions still hash to *expected*."""
        return self.frozen and self.hash() == expected

    def matches(self, condition: str, discrepancy: str, layer: str) -> list[str]:
        """Types whose condition, discrepancy and layer all match, compared
        without case or surrounding space. The agent and the lead decide real
        matches; this only finds verbatim repeats."""
        key = (condition.strip().lower(), discrepancy.strip().lower(), layer)
        return [t.type_id for t in self.types.values()
                if (t.condition.strip().lower(), t.discrepancy.strip().lower(), t.layer) == key]

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "frozen": self.frozen,
            "hash": self.hash(),
            "types": [asdict(self.types[k]) for k in sorted(self.types)],
            "versions": copy.deepcopy(self.versions),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Catalogue":
        cat = cls([ErrorType(**t) for t in data.get("types", [])], version=int(data.get("version", 0)))
        cat.versions = copy.deepcopy(data.get("versions", []))
        cat.frozen = bool(data.get("frozen", False))
        return cat
