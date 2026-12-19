"""Propose overlapping conditions from local, pre-review observations.

The discrepancy detector supplies signals, never ground truth. Matching happens
without looking at signals. The screen has no authority to confirm a type.
"""

from collections import defaultdict
from hashlib import sha256
from itertools import combinations
from pathlib import Path
import argparse
import json
import random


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


def parse(data, measurements):
    if (
        set(data) != {"runId", "observations", "bandCuts", "detector"}
        or data["runId"] != measurements["baselineRunId"]
    ):
        raise ValueError("Provide only pre-review evidence on the same baseline.")
    low, high = data["bandCuts"]
    if (
        not 0 <= low < high < 65536
        or not isinstance(data["detector"], str)
        or not data["detector"].strip()
    ):
        raise ValueError("Identify the detector and freeze two confidence-count cuts.")
    measures = {r["caseId"]: r for r in measurements["cases"]}
    if (
        len(measures) != len(measurements["cases"])
        or measurements["method"]["confidenceMaximumByteExclusive"] != 200
    ):
        raise ValueError("Expected distinct cases and confidence counts below 200.")
    rows = []
    for item in data["observations"]:
        if set(item) != {
            "id",
            "tileId",
            "block",
            "sector",
            "quality",
            "relations",
            "signals",
        }:
            raise ValueError(
                "Do not include judgments, registry labels or reference fields."
            )
        for k in ("id", "tileId", "block", "sector", "quality"):
            if not isinstance(item[k], str) or not item[k].strip():
                raise ValueError("Missing observation identity or matching field.")
        m = measures.pop(item["id"], None)
        if (
            not m
            or item["tileId"] != m["tileId"]
            or m["confidenceValidPixels"] != 65536
        ):
            raise ValueError("Use each measured, fully covered tile exactly once.")
        count = m["uncertainPixels"]
        if type(count) is not int or not 0 <= count <= 65536:
            raise ValueError("Invalid confidence count.")
        for key in ["relations", "signals"]:
            terms = item[key]
            if terms is None and key == "signals":
                continue
            if (
                not isinstance(terms, list)
                or len(terms) > 24
                or not all(
                    isinstance(t, str) and 0 < len(t.strip()) <= 80 and t.strip() == t
                    for t in terms
                )
                or len(set(terms)) != len(terms)
            ):
                raise ValueError("Use distinct, concise evidence terms.")
        rows.append(
            dict(
                item,
                band="easy" if count <= low else "medium" if count <= high else "hard",
            )
        )
    if measures or len({row["tileId"] for row in rows}) != len(rows):
        raise ValueError(
            "Every tile needs one observation or an explicit unresolved result."
        )
    return rows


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


def screen(data, measurements, *, seed, audit, explore, min_blocks=3):
    """Use disjoint blocks for a small usability audit and a matched discovery screen."""
    rows = parse(data, measurements)
    if min_blocks < 2 or min(audit, explore) < 1:
        raise ValueError("Set positive budgets and require recurrence across blocks.")
    rng = random.Random(seed)
    representatives = {}
    for row in balanced(rows, rng):
        representatives.setdefault(row["block"], row)
    units = list(representatives.values())
    if len(units) <= audit:
        raise ValueError("Too few disjoint blocks to reserve this audit.")
    checks = list(balanced(units, rng))[:audit]
    held = {r["block"] for r in checks}
    discovery = list(balanced([r for r in units if r["block"] not in held], rng))[
        :explore
    ]
    assessed = [r for r in discovery if r["signals"] is not None]
    patterns = mine(assessed, min_blocks)
    # Freeze identities before matching the full packet. Neither held-out
    # detector signals nor later judgments can influence the definitions.
    snapshot = {
        "runId": data["runId"],
        "detector": data["detector"],
        "seed": seed,
        "bandCuts": data["bandCuts"],
        "minBlocks": min_blocks,
        "discovery": discovery,
        "patterns": patterns,
        "auditIds": [r["id"] for r in checks],
    }
    frozen = digest(snapshot)
    candidates = []
    for idx, pattern in enumerate(patterns, 1):
        relations = set(pattern["relations"])
        supported = [r for r in rows if relations.issubset(r["relations"])]
        total = len(pattern["matchedPairs"])
        label = " + ".join(pattern["relations"])
        title = f"P{idx:02} · {label[:25]}" + ("…" if len(label) > 25 else "")
        candidates.append(
            {
                "id": pattern["id"],
                "title": title,
                "condition": label,
                "discrepancy": pattern["discrepancy"],
                "blocks": len({r["block"] for r in supported}),
                "caseIds": sorted(r["id"] for r in supported),
                "comparison": {
                    "with": pattern["signalsWith"],
                    "without": pattern["signalsWithout"],
                    "pairs": total,
                },
            }
        )
    status = (
        f"Exploratory screen · {len(assessed)} assessed blocks · {len(discovery) - len(assessed)} unresolved · "
        f"{audit} spot checks · saturation unestablished"
    )
    return {
        "runId": data["runId"],
        "candidates": candidates,
        "auditIds": snapshot["auditIds"],
        "status": status,
        "snapshot": frozen,
    }, snapshot


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("packet", type=Path)
    p.add_argument("observations", type=Path)
    for key in ["seed", "audit", "explore"]:
        p.add_argument("--" + key, required=True, type=int)
    p.add_argument("--min-blocks", default=3, type=int)
    args = p.parse_args()
    metrics = args.packet / "morphology-metrics.json"
    if not metrics.exists():
        metrics = args.packet / "baseline-metrics.json"
    report, snapshot = screen(
        json.loads(args.observations.read_text()),
        json.loads(metrics.read_text()),
        seed=args.seed,
        audit=args.audit,
        explore=args.explore,
        min_blocks=args.min_blocks,
    )
    output = args.packet / "agent-report.json"
    if output.exists():
        p.error("Use a fresh packet directory to preserve the earlier report.")
    for name, record in [
        ("screen-snapshot.json", snapshot),
        ("agent-report.json", report),
    ]:
        with (args.packet / name).open("x") as dest:
            dest.write(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
