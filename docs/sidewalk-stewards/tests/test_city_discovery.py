"""Deterministic, synthetic tests of the private all-tile screen."""

from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np
import pytest
import rasterio
import shapely

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]):
    from discovery import city_discovery as city
    from discovery import city_signals as signals


def frame(size):
    return {
        (x, y): {
            "tileId": f"{x}_{y}",
            "id": f"T{x}_{y}",
            "sector": str(x // 12),
            "uncertainPixels": x * size + y,
            "point": (45, 80),
            "reason": None,
        }
        for x in range(1, size + 1)
        for y in range(1, size + 1)
    }


def test_frame_excludes_entire_context_and_balances_bands():
    rows = frame(78)
    rows[4, 5]["uncertainPixels"] = -1
    plan, checks, explore, stream = city.partition(rows, (1, 1), ["7_8"], 709)
    assert len(checks) == 6 and len(explore) == 108 and len(stream) >= 252
    assert plan["explorationBands"] == {"easy": 36, "medium": 36, "hard": 36}
    assert plan["formalCapacity"]
    assert [
        len(plan["order"][k]) for k in ("development", "audit", "confirmation")
    ] == [36, 96, 36]
    covered = {"7_8", "4_5"}
    for part in plan["order"].values():
        for tile in part:
            x, y = map(int, tile.split("_"))
            context = {f"{i}_{j}" for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1)}
            assert not context & covered
            covered |= context
    # Signal values do not affect the eligibility, block order or check sample.
    for row in rows.values():
        row["signals"] = ["hidden"]
    assert city.partition(dict(reversed(rows.items())), (1, 1), ["7_8"], 709)[0] == plan


def test_capacity_uses_best_lattice_and_keeps_seven_blocks():
    rows = frame(10)
    for (x, y), row in rows.items():
        if x % 3 != 0 or y % 3 != 2 or x == 3 and y in (2, 5):
            row["reason"] = "no interior sidewalk mask"
    plan, checks, explore, stream = city.partition(rows, (1, 1), [], 709)
    lattice = plan["lattice"]
    assert lattice["offset"] == [1, 0] and len(lattice["capacity"]) == 9
    assert lattice["capacity"]["1,0"] == plan["frameBlocks"] == 7
    assert len(checks) == 6 and len(explore) == 1 and not stream
    assert not plan["formalCapacity"]
    with pytest.raises(ValueError, match="six fresh"):
        city.partition(rows, (1, 1), ["3_8"], 709)
    with pytest.raises(ValueError, match="array"):
        city.partition(rows, (1, 1), {"7_8": "manual answer"}, 709)
    plan = city.partition(frame(11), (1, 1), [], 709)[0]
    assert len(set(plan["lattice"]["capacity"].values())) == 1
    assert plan["lattice"]["offset"] == [0, 0]


def example(i, exposed=False, flagged=False, pending=False):
    return {
        "id": f"T{i}",
        "tileId": f"100_{i + 1}",
        "sector": "north",
        "quality": "normal",
        "block": str(i),
        "band": "hard",
        "point": (61, 95),
        "signals": None if pending else [signals.SIGNAL] if flagged else [],
        "relations": ["Fork"] if exposed else [],
        "reason": "unresolved" if pending else None,
        "uncertainPixels": 1000,
        "sidewalkPixels": 1200,
    }


def passthrough(row):
    return row


def test_seq_reset_and_undisclosed_cases():
    initial = [example(i, i < 2, i < 2) for i in range(108)]
    stream = [example(108, pending=True), example(109), example(110, True, True)]
    stream += [example(i) for i in range(111, 300)]
    visited = []

    def measure(row):
        visited.append(row["id"])
        return row

    snapshot = city.discover(initial, stream, measure)
    assert len(visited) == 111 + 107
    assert snapshot["stopReason"] == "screening boundary reached"
    assert snapshot["saturation"] == "unestablished"
    a, b = snapshot["attempts"]
    assert (a["boundary"], a["zeros"], a["unresolved"]) == (86, 1, 1)
    assert b["catalogue"] == a["new"] and len(a["new"]) == 1
    assert (b["boundary"], b["zeros"]) == (107, 107)
    assert snapshot["assessed"] == 217
    frozen = deepcopy(snapshot)
    rows = [
        example(310, True, True),
        example(311, True),
        example(312),
        example(313, True, True, True),
    ]
    report, table, plan = city.project(
        "run", "packet", snapshot, rows, rows[:1], passthrough
    )
    assert report["auditIds"] == ["T310"] and plan["cases"][0]["anchorPixel"] == [
        189,
        223,
    ]
    (candidate,) = report["candidates"]
    assert candidate["comparison"] == {"with": 3, "without": 0, "pairs": 3}
    assert candidate["caseIds"] == ["T310", "T311"]
    assert [r["flaggedCandidateIds"] for r in table["tiles"]] == [
        [candidate["id"]],
        [],
        [],
        [],
    ]
    assert [r["assessable"] for r in table["tiles"]] == [True, True, True, False]
    assert not table["tiles"][-1]["candidateIds"] and snapshot == frozen


def test_reversed_matching_guard_and_budget():
    assessed = [example(i, i < 3, i < 3 or i >= 6) for i in range(9)]
    assert city.mine(assessed, 3) and not city.proposals(assessed)
    small = city.discover(assessed, [], passthrough)
    assert small["stopReason"] == "insufficient exploration blocks"
    initial = [example(i) for i in range(108)]
    stream = [example(i, pending=True) for i in range(108, 400)]
    result = city.discover(initial, stream, passthrough)
    assert result["stopReason"] == "budget exhausted"
    assert len(result["discovery"]) == 360 and not result["patterns"]
    assert result["attempts"][0]["zeros"] == 0


def test_mask_arms_and_line_signal(tmp_path):
    shape = (256, 256)
    codes = np.full(shape, 3, dtype=np.uint8)
    codes[125:132, :] = 0
    rgb = np.full((3, *shape), 128, dtype=np.uint8)
    rgb[1, :125] = 200
    row = dict(tileId="100_200", scale=0.25, point=(128, 128), reason=None)
    spec = dict(
        driver="GTiff",
        dtype="uint8",
        width=256,
        height=256,
        transform=rasterio.transform.from_origin(0, 64, 0.25, 0.25),
    )
    with (
        rasterio.open(tmp_path / "rgb.tif", "w+", count=3, **spec) as image,
        rasterio.open(tmp_path / "codes.tif", "w+", count=1, **spec) as classes,
    ):
        classes.write(codes, 1)
        image.write(rgb)
        lines = shapely.STRtree([shapely.LineString([(0, 32), (64, 32)])])
        close = signals.observe(row, image, classes, [1, 2, 3], lines, (100, 200))
        far = signals.observe(
            row, image, classes, [1, 2, 3], shapely.STRtree([]), (100, 200)
        )
        assert "Green" in close["relations"] and close["relations"] == far["relations"]
        assert close["unsupportedPixels"] == 0 and not close["signals"]
        assert far["unsupportedPixels"] == far["stripPixels"] and far["signals"] == [
            signals.SIGNAL
        ]
        codes[:132, 125:132] = 0
        classes.write(codes, 1)
        fork = signals.observe(row, image, classes, [1, 2, 3], lines, (100, 200))
        assert "Fork" in fork["relations"]
        codes.fill(3)
        codes[128, 128] = 0
        classes.write(codes, 1)
        assert (
            signals.observe(row, image, classes, [1, 2, 3], lines, (100, 200))[
                "signals"
            ]
            is None
        )
