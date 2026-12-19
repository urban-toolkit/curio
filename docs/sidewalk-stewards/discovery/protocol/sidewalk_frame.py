"""The sampling frame of the Sequential Discovery of Sidewalk Error Types
protocol: eligible blocks, each with one prespecified focal window
(``Block``), the documented exclusions (``apply_exclusions``), whole-block
partitions into development, exploration, discovery, audit and confirmation
(``partition_frame``), the locked draw order of each partition, a capacity
check (``check_capacity``) and the frame's hash (``frame_hash``).

A block's uncertainty band is kept on the block for stratification and
reporting, and taken off every view a reviewer or the agent codes from
(``blind_view``).
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import asdict, dataclass, field
from typing import Iterable

from sidewalk_config import CityConfig, canonical_hash, uncertainty_band

#: What node code calls (its classes are imported by name).
__all__ = [
    "make_blocks",
    "apply_exclusions",
    "partition_frame",
    "check_capacity",
    "frame_hash",
    "blind_view",
    "check_spatial_separation",
    "reproduce_partition",
]

#: The partitions, in the order they are filled.
PARTITIONS = ("development", "exploration", "audit", "confirmation", "discovery")
#: Keys a coding view never shows.
CONCEALED_KEYS = ("band", "flagged_pixels", "confidence_path", "confidence_score")


@dataclass
class Block:
    """One geographic block or corridor group, and its focal window.

    ``tiles`` are the z19 tiles of the focal window, used for the overlap
    rule; ``context_tiles`` the adjoining imagery shown for continuity.
    ``feature_id`` is the stable id of the walking feature the window locks,
    so repeated views of it count once. ``group`` names a holdout group whose
    blocks always fall in one partition (a corridor, a superblock); it
    defaults to the block itself.
    """

    block_id: str
    sector: str
    neighborhood: str = ""
    flagged_pixels: int = 0
    band: str = ""
    tiles: list[str] = field(default_factory=list)
    context_tiles: list[str] = field(default_factory=list)
    feature_id: str = ""
    group: str = ""
    imagery_path: str = ""
    mask_path: str = ""
    network_path: str = ""
    confidence_path: str = ""
    reference: dict | None = None
    previously_reviewed: bool = False
    incomplete_imagery: bool = False

    def __post_init__(self) -> None:
        if not self.group:
            self.group = self.block_id
        if not self.feature_id:
            self.feature_id = f"{self.block_id}:focal"

    def to_dict(self) -> dict:
        return asdict(self)


def make_blocks(rows: Iterable[dict], config: CityConfig) -> list[Block]:
    """Blocks from table rows, each band computed from its flagged pixels by
    the city's cuts when the row gives none."""
    blocks = []
    for row in rows:
        known = {k: row[k] for k in Block.__dataclass_fields__ if k in row}
        block = Block(**known)
        if not block.band:
            block.band = uncertainty_band(int(block.flagged_pixels), config.band_cuts, config.band_names)
        blocks.append(block)
    return blocks


def _seeded_rank(seed: int, key: str) -> str:
    return hashlib.sha256(f"{seed}:{key}".encode("utf-8")).hexdigest()


def apply_exclusions(blocks: list[Block], seed: int) -> tuple[list[Block], list[dict]]:
    """The eligible blocks and the documented exclusions, each with its rule.

    In order: previous review exposure, incomplete imagery, then the overlap
    rule (two focal windows that share a z19 tile keep the block whose
    seeded hash is lower). The result does not depend on the input order.
    """
    excluded: list[dict] = []
    kept: list[Block] = []
    for block in sorted(blocks, key=lambda b: _seeded_rank(seed, b.block_id)):
        if block.previously_reviewed:
            excluded.append({"block_id": block.block_id, "rule": "previous_review_exposure"})
        elif block.incomplete_imagery:
            excluded.append({"block_id": block.block_id, "rule": "incomplete_imagery"})
        else:
            kept.append(block)
    claimed: dict[str, str] = {}
    eligible: list[Block] = []
    for block in kept:  # already in seeded-hash order
        clash = next((claimed[t] for t in block.tiles if t in claimed), None)
        if clash is not None:
            excluded.append({"block_id": block.block_id, "rule": "overlap", "overlaps": clash})
            continue
        for t in block.tiles:
            claimed[t] = block.block_id
        eligible.append(block)
    eligible.sort(key=lambda b: b.block_id)
    return eligible, excluded


@dataclass
class FramePartition:
    """Whole-block partitions and their locked draw orders.

    ``order[name]`` is the partition's block ids in the order they are drawn:
    a seeded permutation, fixed before any prediction is seen. Development
    and exploration hold their per-cell quotas; audit and confirmation are
    fresh held-out blocks; discovery is everything else, drawn uniformly
    without replacement.
    """

    seed: int
    order: dict[str, list[str]]
    blocks: dict[str, Block]
    excluded: list[dict]
    frame_hash: str

    def partition_of(self, block_id: str) -> str:
        for name, ids in self.order.items():
            if block_id in ids:
                return name
        raise KeyError(block_id)

    def counts(self) -> dict:
        """Eligible blocks per partition and, for each, per sector and band."""
        out = {}
        for name, ids in self.order.items():
            by_cell: dict[str, int] = {}
            for bid in ids:
                b = self.blocks[bid]
                key = f"{b.sector}|{b.band}"
                by_cell[key] = by_cell.get(key, 0) + 1
            out[name] = {"blocks": len(ids), "by_cell": by_cell}
        return out

    def to_dict(self) -> dict:
        return {
            "seed": self.seed,
            "order": self.order,
            "excluded": self.excluded,
            "frame_hash": self.frame_hash,
            "blocks": {k: v.to_dict() for k, v in self.blocks.items()},
        }


def frame_hash(blocks: list[Block]) -> str:
    """The SHA-256 of the eligible frame: every block, sorted by id."""
    return canonical_hash([b.to_dict() for b in sorted(blocks, key=lambda b: b.block_id)])


def partition_frame(blocks: list[Block], config: CityConfig, seed: int | None = None) -> FramePartition:
    """Reserve whole holdout groups for each partition before any screening.

    Development takes ``development_per_cell`` groups per (sector, band) cell
    and exploration ``exploration_per_cell``; audit and confirmation take
    ``audit_blocks`` and ``confirmation_blocks`` groups at random; discovery
    keeps the rest. A group's blocks fall in one partition, its cell being
    its first block's. Raises when a cell cannot fill its quota.
    """
    seed = config.seed if seed is None else seed
    if not all(block.block_id for block in blocks) or len({b.block_id for b in blocks}) != len(blocks):
        raise ValueError("block IDs must be nonempty and unique")
    eligible, excluded = apply_exclusions(blocks, seed)
    rng = random.Random(seed)
    groups: dict[str, list[Block]] = {}
    for b in eligible:
        groups.setdefault(b.group, []).append(b)
    group_ids = sorted(groups)
    rng.shuffle(group_ids)

    assigned: dict[str, list[str]] = {name: [] for name in PARTITIONS}
    taken: set[str] = set()

    def take_per_cell(name: str, per_cell: int) -> None:
        for sector, band in config.cells:
            pool = [g for g in group_ids if g not in taken
                    and groups[g][0].sector == sector and groups[g][0].band == band]
            if len(pool) < per_cell:
                raise ValueError(
                    f"{name}: cell ({sector}, {band}) has {len(pool)} eligible groups, needs {per_cell}"
                )
            for g in pool[:per_cell]:
                taken.add(g)
                assigned[name].append(g)

    take_per_cell("development", config.development_per_cell)
    take_per_cell("exploration", config.exploration_per_cell)
    for name, size in (("audit", config.audit_blocks), ("confirmation", config.confirmation_blocks)):
        pool = [g for g in group_ids if g not in taken][:size]
        if len(pool) < size:
            raise ValueError(f"{name}: needs {size} groups, only {len(pool)} remain")
        taken.update(pool)
        assigned[name] = pool
    assigned["discovery"] = [g for g in group_ids if g not in taken]

    order: dict[str, list[str]] = {}
    for name in PARTITIONS:
        ids = [b.block_id for g in assigned[name] for b in sorted(groups[g], key=lambda b: b.block_id)]
        rng_part = random.Random(f"{seed}:{name}")
        ids.sort()
        rng_part.shuffle(ids)
        order[name] = ids
    return FramePartition(
        seed=seed,
        order=order,
        blocks={b.block_id: b for b in eligible},
        excluded=excluded,
        frame_hash=frame_hash(eligible),
    )


def reproduce_partition(blocks: list[Block], config: CityConfig, recorded: FramePartition) -> bool:
    """Whether the recorded draw is reproduced from the frame and seed."""
    again = partition_frame(blocks, config, recorded.seed)
    return again.order == recorded.order and again.frame_hash == recorded.frame_hash


def check_spatial_separation(partition: FramePartition) -> list[str]:
    """Identify repeated blocks, groups, features or visible tiles across partitions."""
    problems = []
    seen_block: dict[str, str] = {}
    seen_group: dict[str, str] = {}
    seen_tile: dict[str, str] = {}
    seen_feature: dict[str, str] = {}
    for name, ids in partition.order.items():
        for bid in ids:
            b = partition.blocks[bid]
            for key, seen, label in ((bid, seen_block, "block"), (b.group, seen_group, "group"),
                                     (b.feature_id, seen_feature, "feature")):
                if key in seen and seen[key] != name:
                    problems.append(f"{label} {key} is in both {seen[key]} and {name}")
                seen[key] = name
            for t in (*b.tiles, *b.context_tiles):
                if t in seen_tile and seen_tile[t] != name:
                    problems.append(f"tile {t} is in both {seen_tile[t]} and {name}")
                seen_tile[t] = name
    return problems


def check_capacity(partition: FramePartition, config: CityConfig, max_unresolved_share: float = 0.25) -> dict:
    """Whether each partition can carry its full budget, with an allowance
    for unresolved windows: discovery the formal draws the ceiling leaves,
    the audit its assessable windows, and the per-cell partitions their
    quotas."""
    if not 0 <= max_unresolved_share < 1:
        raise ValueError("max_unresolved_share must be in [0, 1)")
    allowance = 1.0 / (1.0 - max_unresolved_share)
    counts = {name: len(ids) for name, ids in partition.order.items()}
    need = {
        "development": config.development_windows,
        "exploration": config.exploration_windows,
        "discovery": config.formal_capacity,
        "audit": int(-(-config.audit_assessable * allowance // 1)),
        "confirmation": config.confirmation_blocks,
    }
    report = {name: {"eligible": counts.get(name, 0), "needed": need[name],
                     "ok": counts.get(name, 0) >= need[name]} for name in need}
    report["ok"] = all(v["ok"] for v in report.values() if isinstance(v, dict))
    return report


def blind_view(block: Block | dict) -> dict:
    """What a reviewer or the agent codes from: the block without its
    uncertainty band, flagged-pixel score or confidence raster."""
    data = block.to_dict() if isinstance(block, Block) else dict(block)
    for key in CONCEALED_KEYS:
        data.pop(key, None)
    return data
