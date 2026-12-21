"""Propose overlapping conditions from local, pre-review observations.

The discrepancy detector supplies signals, never ground truth. Matching happens
without looking at signals. The screen has no authority to confirm a type.
"""

from collections import defaultdict
from hashlib import sha256
from itertools import combinations
import json

__all__ = []


def digest(value):
    return sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def balanced(rows, rng):
    """Shuffle within sector and confidence band, then alternate cells."""
    cells = defaultdict(list)
    for row in sorted(rows, key=lambda r: r["id"]):
        cells[row["sector"], row["band"]].append(row)
    queues = list(cells.values())
    for group in queues:
        rng.shuffle(group)
    rng.shuffle(queues)
    while queues:
        for group in queues:
            yield group.pop()
        queues = [group for group in queues if group]


def mine(assessed, min_blocks):
    """Pair exposed and unexposed observations in their supplied order."""
    # Enumerate single relations and their intersections. Use one representative
    # per independent block, and pair within each stratum without replacement.
    strata = defaultdict(list)
    conditions = set()
    for row in assessed:
        strata[row["sector"], row["band"], row["quality"]].append(row)
        for k in (1, 2):
            conditions.update(combinations(sorted(row["relations"]), k))
    patterns, seen = [], set()
    for condition in sorted(conditions, key=lambda t: (len(t), t)):

        def matches(row):
            return set(condition).issubset(row["relations"])

        pairs = []
        for group in strata.values():
            exposed = [r for r in group if matches(r)]
            other = [r for r in group if not matches(r)]
            pairs.extend(zip(exposed, other))
        if len(pairs) < min_blocks:
            continue
        for signal in sorted({s for a, _ in pairs for s in a["signals"]}):
            hits = [a["id"] for a, _ in pairs if signal in a["signals"]]
            comparison = [b["id"] for _, b in pairs if signal in b["signals"]]
            if len(hits) < min_blocks or len(hits) <= len(comparison):
                continue
            identity = signal, tuple(sorted(r["id"] for r in assessed if matches(r)))
            if identity in seen:
                continue
            seen.add(identity)
            patterns.append(
                {
                    "id": "p-" + digest([condition, signal])[:12],
                    "relations": list(condition),
                    "discrepancy": signal,
                    "blocks": len(hits),
                    "matchedPairs": [[a["id"], b["id"]] for a, b in pairs],
                    "signalsWith": len(hits),
                    "signalsWithout": len(comparison),
                }
            )
    return patterns
