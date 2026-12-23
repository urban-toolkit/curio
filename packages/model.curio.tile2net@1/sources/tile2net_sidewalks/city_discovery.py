"""Screen a city's Tile2Net extraction, freeze exploratory rules, then project every tile."""

from collections import Counter
import json
from pathlib import Path
import random
import re

import geopandas as gpd

from . import city_signals as signals
from .screen import balanced, digest, mine
from .sidewalk_stats import attempt_boundary
from .tiles import opened

__all__ = []

BANDS = ("easy", "medium", "hard")
EXPLORATION = 108
BUDGET = 360
MIN_BLOCKS = 3


def stratify(units, seed):
    """Interleave bands and sectors with equal values kept in the same band."""
    counts = sorted(r["uncertainPixels"] for r in units)
    if len(counts) < 7:
        raise ValueError(
            "Screen Tiles needs at least 7 whole blocks of 3 by 3 tiles with sidewalks, "
            f"and this area has {len(counts)}. Run it and Extract Sidewalks on a larger area."
        )
    low, high = (counts[(len(counts) * i - 1) // 3] for i in (1, 2))
    for row in units:
        n = row["uncertainPixels"]
        row["band"] = BANDS[int(n > low) + int(n > high)]
    rng = random.Random(seed)
    groups = [
        list(balanced([r for r in units if r["band"] == band], rng)) for band in BANDS
    ]
    order = []
    for i in range(max(map(len, groups))):
        order.extend(group[i] for group in groups if i < len(group))
    return [low, high], order


def partition(rows, origin, excluded, seed):
    """Lock disjoint 3×3 footprints before any discrepancy signal is read."""
    if not isinstance(excluded, list) or any(
        not isinstance(t, str) or not re.fullmatch(r"[0-9]+_[0-9]+", t)
        for t in excluded
    ):
        raise ValueError("Use a JSON array of excluded z19 x_y strings.")
    avoid = set(excluded)
    # Each prospective center belongs to exactly one lattice. Rank the nine
    # alternatives by frame capacity alone, without any network measurements.
    offsets = [(i, j) for i in range(3) for j in range(3)]
    eligible = {key: [] for key in offsets}
    exclusions = {key: Counter() for key in offsets}
    for (x, y), row in sorted(rows.items()):
        key = (x - origin[0] - 1) % 3, (y - origin[1] - 1) % 3
        neighbors = [
            rows.get((x + dx, y + dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
        ]
        if any(not r or r["uncertainPixels"] < 0 for r in neighbors):
            exclusions[key]["missing context"] += 1
        elif any(r["tileId"] in avoid for r in neighbors):
            exclusions[key]["prior use or reservation"] += 1
        elif row["reason"]:
            exclusions[key][row["reason"]] += 1
        else:
            eligible[key].append(row.copy())
    offset = max(offsets, key=lambda k: len(eligible[k]))
    units = eligible[offset]
    cuts, order = stratify(units, seed)
    # This is a small usability check, disjoint even from any formal reserves.
    checks, available = order[:6], order[6:]
    for i, r in enumerate(checks, 1):
        r["id"] = f"A{i:02}"
    # Seal extra partitions only if there is room for the full protocol. A
    # smaller frame still runs the pilot and records the capacity shortfall.
    large = len(available) >= BUDGET + 36 + 96 + 36
    development = available[:36] if large else []
    available = available[len(development) :]
    explore = available[:EXPLORATION]
    remaining = available[len(explore) :]
    random.Random(f"{seed}:formal").shuffle(remaining)
    audit = remaining[:96] if large else []
    confirm = remaining[96:132] if large else []
    stream = remaining[len(audit) + len(confirm) :]
    plan = {
        "seed": seed,
        "bandCuts": cuts,
        "frameBlocks": len(units),
        "excludedTiles": sorted(avoid),
        "excludedBlocks": dict(exclusions[offset]),
        "lattice": {
            "offset": list(offset),
            "origin": [origin[i] + offset[i] for i in range(2)],
            "capacity": {f"{i},{j}": len(eligible[i, j]) for i, j in offsets},
        },
        "formalCapacity": large,
        "explorationTarget": EXPLORATION,
        "screeningCap": BUDGET,
        "minBlocks": MIN_BLOCKS,
        "explorationBands": dict(Counter(r["band"] for r in explore)),
        "order": {
            k: [r["tileId"] for r in values]
            for k, values in (
                ("checks", checks),
                ("development", development),
                ("exploration", explore),
                ("discovery", stream),
                ("audit", audit),
                ("confirmation", confirm),
            )
        },
    }
    return plan, checks, explore, stream


def proposals(assessed):
    """Require replication under reversed pairing and prefer simpler definitions."""
    # Both pairing orders are locked and independent of signal values. This is
    # a stability check only. It is not a human verification of a new type.
    replay = {p["id"] for p in mine(assessed[::-1], MIN_BLOCKS)}
    accepted = {}
    for p in mine(assessed, MIN_BLOCKS):
        if p["id"] not in replay:
            continue
        if any(
            set(other["relations"]) < set(p["relations"]) for other in accepted.values()
        ):
            continue
        accepted[p["id"]] = p
    return accepted


def discover(explore, stream, measure):
    """Replay the stopping boundaries with an automated, provisional novelty call."""
    seen = [measure(row) for row in explore]
    assessed = [row for row in seen if row["signals"] is not None]
    known = proposals(assessed)
    attempts = []
    reason = "frame exhausted"
    if len(explore) == EXPLORATION:
        zeros = 0
        boundary = attempt_boundary(1)
        for row in stream:
            if len(seen) >= BUDGET:
                break
            if not attempts or attempts[-1]["new"]:
                zeros = 0
                boundary = attempt_boundary(len(attempts) + 1)
                attempts.append(
                    {
                        "attempt": len(attempts) + 1,
                        "boundary": boundary,
                        "catalogue": sorted(known),
                        "unresolved": 0,
                        "zeros": 0,
                        "new": [],
                    }
                )
            attempt = attempts[-1]
            current = measure(row)
            seen.append(current)
            if current["signals"] is None:
                attempt["unresolved"] += 1
                continue
            assessed.append(current)
            candidates = proposals(assessed)
            new = sorted(candidates.keys() - known.keys())
            if new:
                attempt["new"] = new
                known.update((key, candidates[key]) for key in new)
            else:
                zeros += 1
                attempt["zeros"] = zeros
                if zeros >= boundary:
                    reason = "screening boundary reached"
                    break
        if len(seen) >= BUDGET and reason == "frame exhausted":
            reason = "budget exhausted"
    else:
        reason = "insufficient exploration blocks"
    # Keep all nominations for replay. Display only definitions that still
    # pass both orders at close, with their current matched denominators.
    survivors = proposals(assessed)
    return {
        "discovery": seen,
        "assessed": len(assessed),
        "attempts": attempts,
        "nominationsAtFirstSupport": list(known.values()),
        "coverage": {
            key: dict(Counter(r[key] for r in seen)) for key in ("sector", "band")
        },
        "unresolved": {
            key: dict(Counter(r[key] for r in seen if r["signals"] is None))
            for key in ("sector", "band", "reason")
        },
        "patterns": list(survivors.values()),
        "stopReason": reason,
        "saturation": "unestablished",
        "limitations": [
            "geometric screen only",
            "spatial cells are not verified independent corridors",
            "no calibrated novelty adjudication",
            "no formal human audit",
        ],
    }


def project(run_id, packet, snapshot, rows, checks, measure):
    """Apply frozen conditions to all available tiles, keeping unknowns explicit."""
    frozen = digest(snapshot)
    candidates = {}
    for p in snapshot["patterns"]:
        terms = p["relations"]
        candidates[p["id"]] = {
            "id": p["id"],
            "title": " + ".join(terms),
            "condition": " + ".join(signals.DESCRIPTORS[t] for t in terms),
            "discrepancy": p["discrepancy"],
            "blocks": p["blocks"],
            "caseIds": [],
            "comparison": {
                "with": p["signalsWith"],
                "without": p["signalsWithout"],
                "pairs": len(p["matchedPairs"]),
            },
        }
    tiles = []
    reasons = Counter()
    audit_ids = {r["tileId"]: r["id"] for r in checks}
    for row in rows:
        obs = measure(row)
        case_id = audit_ids.get(obs["tileId"], obs["id"])
        matches, flags = [], []
        if obs["signals"] is None:
            reasons[obs["reason"]] += 1
        else:
            for p in snapshot["patterns"]:
                if set(p["relations"]).issubset(obs["relations"]):
                    candidates[p["id"]]["caseIds"].append(case_id)
                    matches.append(p["id"])
                    if p["discrepancy"] in obs["signals"]:
                        flags.append(p["id"])
        tiles.append(
            {
                "caseId": case_id,
                "tileId": obs["tileId"],
                "sidewalkPixels": obs["sidewalkPixels"],
                "uncertainPixels": obs["uncertainPixels"],
                "assessable": obs["signals"] is not None,
                "candidateIds": matches,
                "flaggedCandidateIds": flags,
                "unresolved": obs["reason"],
                "anchorPixel": [v + 128 for v in obs["point"]]
                if obs["point"]
                else None,
                "stripPixels": obs.get("stripPixels"),
                "unsupportedPixels": obs.get("unsupportedPixels"),
                "relations": obs["relations"],
            }
        )
    plan = {
        "packet": packet,
        "cases": [
            {
                "id": r["id"],
                "tileId": r["tileId"],
                "anchorPixel": [n + 128 for n in r["point"]],
            }
            for r in checks
        ],
    }
    report = {
        "runId": run_id,
        "snapshot": frozen,
        "auditIds": [r["id"] for r in checks],
        "candidates": list(candidates.values()),
        "status": f"Pilot · {snapshot['assessed']} assessed blocks · {len(checks)} spot checks · "
        f"{snapshot['stopReason']} · saturation unestablished",
    }
    table = {
        "packet": packet,
        "runId": run_id,
        "snapshot": frozen,
        "tiles": tiles,
        "unresolved": dict(reasons),
    }
    return report, table, plan


def screen_tiles(orthophoto, extraction, *, seed=709, excluded=()):
    """Screen every map tile of a Tile2Net extraction for places where its
    sidewalk mask and its lines disagree, and name the looks those tiles share.

    *orthophoto* is the photo Extract Sidewalks read, its RGB GeoTIFF or the
    same map tiles of ``curio_load_tiles``, and *extraction* the dict it
    returned. Each tile is measured at one seeded point on its sidewalk mask:
    what the photo shows around it (green, dark, light, mixed or gray pixels,
    the road or a crosswalk near it, a bend or a fork) and whether more than a
    fifth of the mask within 5 m of it lies over 2 m from a sidewalk line, a
    disagreement. Looks that come with that disagreement more often than
    without it, in at least three of its blocks of 3 by 3 tiles, become
    candidates. *excluded* are tiles kept out of the screen with their
    neighbors, each by its ``tile_id`` (``"19/x/y"``) or as ``"x_y"`` at zoom
    19, and *seed* fixes every draw. It needs seven full 3 by 3 blocks of
    tiles at least.

    Returns a dict: ``tiles``, one row per tile the photo covers (``tile_id``,
    ``case_id``, ``sidewalk_pixels``, ``uncertain_pixels``, ``unresolved`` 1
    or 0 with its ``reason``, ``strip_pixels``, ``unsupported_pixels``,
    ``flagged``, 1 when the tile shows a candidate's look and that
    disagreement, and one column per candidate, named by its title: 1 when the
    tile shows its look, 0 when not, -1 when the tile could not be measured),
    its tile's square in EPSG:3395; ``candidates``, one row per candidate;
    and ``screen``, the run's status.
    """
    with opened(orthophoto) as (photo, tiles):
        return _screen(photo, tiles, extraction, seed, excluded)


def _screen(orthophoto, tiles, extraction, seed, excluded):
    """:func:`screen_tiles` of an open raster, and of its map tiles or None."""
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    provenance = extraction["provenance"].iloc[0]
    run_id, recipe = str(provenance["run_id"]), json.loads(provenance["recipe"])
    classes, confidence = extraction["classes"], extraction["confidence"]
    signals.verify(orthophoto, classes, confidence, recipe, tiles)
    bounds = recipe["grid"]["tile_bounds"]
    rows = signals.inventory(classes, confidence, extraction["coverage"], bounds, seed)
    plan, checks, explore, stream = partition(rows, bounds[:2], [_grid_name(tile) for tile in excluded], seed)
    lines = signals.signal_index(extraction["pedestrian_network_map"])
    # The photo is read on the extraction's grid, pixel for pixel with its classes.
    with WarpedVRT(
        orthophoto, crs=classes.crs, transform=classes.transform,
        width=classes.width, height=classes.height, resampling=Resampling.bilinear,
    ) as image:
        cache = {}

        def measure(row):
            if row["id"] not in cache:
                cache[row["id"]] = signals.observe(
                    row,
                    image,
                    classes,
                    recipe["imagery"]["rgb_bands"],
                    lines,
                    bounds[:2],
                )
            return cache[row["id"]]

        snapshot = discover(explore, stream, measure)
        snapshot.update(
            runId=run_id,
            plan=plan,
            detector="local-mask-line-v1",
            code=digest(
                [
                    (Path(__file__).parent / file).read_text(encoding="utf-8")
                    for file in (
                        "city_discovery.py",
                        "city_signals.py",
                        "screen.py",
                        "sidewalk_stats.py",
                    )
                ]
            ),
        )
        packet = f"city-{run_id[:12]}-{digest(snapshot)[:12]}"
        report, table, _plan = project(
            run_id, packet, snapshot, rows.values(), checks, measure
        )
    return _outputs(report, table, extraction["coverage"])


def _grid_name(tile):
    """A tile as the screen's plan names it, ``"x_y"`` at zoom 19: from its
    ``tile_id``, ``"19/x/y"``, or as it is written."""
    found = re.fullmatch(r"19/([0-9]+)/([0-9]+)", tile) if isinstance(tile, str) else None
    return f"{found.group(1)}_{found.group(2)}" if found else tile


#: The tile table's own columns, which a candidate's title never takes.
_TILE_COLUMNS = (
    "tile_id", "case_id", "sidewalk_pixels", "uncertain_pixels", "unresolved", "reason",
    "strip_pixels", "unsupported_pixels", "flagged", "geometry",
)


def _outputs(report, table, coverage):
    """The screen's tables: a tile's row for each tile, a row for each candidate."""
    import pandas as pd

    titles = {}
    for candidate in report["candidates"]:
        title = candidate["title"]
        for suffix in range(2, len(report["candidates"]) + len(_TILE_COLUMNS) + 2):
            if title not in _TILE_COLUMNS and title not in titles.values():
                break
            title = f"{candidate['title']} ({suffix})"
        titles[candidate["id"]] = title
    squares = dict(zip(coverage["tile_id"], coverage.geometry))
    rows = []
    for tile in table["tiles"]:
        tile_id = "19/" + tile["tileId"].replace("_", "/")
        unresolved = not tile["assessable"]
        rows.append({
            "tile_id": tile_id,
            "case_id": tile["caseId"],
            "sidewalk_pixels": tile["sidewalkPixels"],
            "uncertain_pixels": tile["uncertainPixels"],
            "unresolved": int(unresolved),
            "reason": tile["unresolved"],
            "strip_pixels": tile["stripPixels"],
            "unsupported_pixels": tile["unsupportedPixels"],
            "flagged": int(bool(tile["flaggedCandidateIds"])),
            **{title: -1 if unresolved else int(key in tile["candidateIds"]) for key, title in titles.items()},
            "geometry": squares[tile_id],
        })
    tiles = gpd.GeoDataFrame(
        rows, columns=[*_TILE_COLUMNS[:-1], *titles.values(), "geometry"], geometry="geometry", crs=coverage.crs,
    ).to_crs("EPSG:3395")
    candidates = pd.DataFrame(
        [
            {
                "candidate_id": candidate["id"],
                "title": titles[candidate["id"]],
                "condition": candidate["condition"],
                "discrepancy": candidate["discrepancy"],
                "blocks": candidate["blocks"],
                "tiles": len(candidate["caseIds"]),
                "with_signal": candidate["comparison"]["with"],
                "without_signal": candidate["comparison"]["without"],
                "pairs": candidate["comparison"]["pairs"],
            }
            for candidate in report["candidates"]
        ],
        columns=[
            "candidate_id", "title", "condition", "discrepancy", "blocks", "tiles",
            "with_signal", "without_signal", "pairs",
        ],
    )
    screen = pd.DataFrame([{
        "run_id": report["runId"],
        "snapshot": report["snapshot"],
        "status": report["status"],
        "audit_ids": ", ".join(report["auditIds"]),
        "unresolved": json.dumps(table["unresolved"], sort_keys=True),
    }])
    return {"tiles": tiles, "candidates": candidates, "screen": screen}
