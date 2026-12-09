"""Duplicate scenario (#662) read from one table of cases,
``duplicateScenario.cases.json``, which Jest reads too
(``src/tests/utils/duplicateScenario.cases.test.ts``) through the canvas's
``duplicateScenario.ts``: the Dataflow Builder's ``scenario.duplicate`` puts a
copy and makes its scenario as the In project card's Duplicate scenario does.

The module is imported inside each test, so a before-run fails here and not
the whole collection.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
CASES = (
    REPO_ROOT / "utk_curio" / "frontend" / "urban-workflows" / "src" / "utils" / "scenarios"
    / "duplicateScenario.cases.json"
)


def _cases() -> list[dict]:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    assert cases
    return cases


def test_the_tool_duplicates_a_scenario_as_the_canvas_does():
    from utk_curio.backend.app.scenario_catalog.domain.duplicate_scenario import duplicate_offset, scenario_copy

    mismatches = []
    for case in _cases():
        scenario = next(s for s in case["scenarios"] if s["id"] == case["scenario"])
        members = [n for n in case["placed"] if n["id"] in scenario["nodes"]]
        offset = duplicate_offset(members)
        if offset != case["expected"]["offset"]:
            mismatches.append(f"{case['name']}: offset {offset!r}, the table says {case['expected']['offset']!r}")
        before = copy.deepcopy(case["scenarios"])
        twin = scenario_copy(
            case["scenarios"], scenario,
            scenario_id=case["id"], ids=dict(case["ids"]), placed=case["placed"], name=case.get("given"),
        )
        if twin != case["expected"]["scenario"]:
            mismatches.append(f"{case['name']}: scenario {twin!r}, the table says {case['expected']['scenario']!r}")
        if case["scenarios"] != before:
            mismatches.append(f"{case['name']}: the scenarios it read were changed")
    assert not mismatches, "\n".join(mismatches)
    # A case for every rule the module docstring names, so a rule dropped
    # from the twin fails a case and not only a read of the code.
    cases = _cases()
    made = [c["expected"]["scenario"] for c in cases]
    assert any(c.get("given") for c in cases), "a name the call gives"
    assert any(s["name"] == "Scenario 3" for s in made), "the smallest free number"
    assert any("box" in s for s in made) and any(
        "box" in s for c in cases for s in c["scenarios"] if s.get("collapsed")
    ), "a collapsed scenario with a box"
    assert any(
        s.get("collapsed") and "box" not in s for c in cases for s in c["scenarios"] if s["id"] == c["scenario"]
    ), "a collapsed scenario with no box of its own"
    assert all(s["outcomes"] == [] for s in made), "no outcomes"
    assert any("set" not in s for s in made), "a scenario in no set"


def test_the_copys_shared_context_is_a_list_of_its_own():
    from utk_curio.backend.app.scenario_catalog.domain.duplicate_scenario import scenario_copy

    case = _cases()[0]
    scenario = next(s for s in case["scenarios"] if s["id"] == case["scenario"])
    twin = scenario_copy(
        case["scenarios"], scenario, scenario_id=case["id"], ids=dict(case["ids"]), placed=case["placed"],
    )
    assert twin["context"] == scenario["context"]
    assert twin["context"] is not scenario["context"]


def test_a_saved_node_is_placed_by_the_box_the_canvas_starts_it_with():
    """The server has no drawn node to measure: it reads a saved node's
    height as ``clampNodeBox`` and ``minimizedChipBox`` start its box."""
    from utk_curio.backend.app.scenario_catalog.domain.duplicate_scenario import placed_nodes

    placed = placed_nodes([
        {"id": "unsized", "x": 10, "y": 20},
        {"id": "tall", "x": 0, "y": 0, "height": 700},
        {"id": "too-short", "x": 0, "y": 0, "height": 120},
        {"id": "chip", "x": 0, "y": 0, "height": 700, "minimized": True},
        {"id": "resized-chip", "x": 0, "y": 0, "minimized": True, "minimizedHeight": 64},
        {"id": "unplaced"},
    ])
    assert placed == [
        {"id": "unsized", "x": 10, "y": 20, "height": 350},
        {"id": "tall", "x": 0, "y": 0, "height": 700},
        {"id": "too-short", "x": 0, "y": 0, "height": 350},
        {"id": "chip", "x": 0, "y": 0, "height": 40},
        {"id": "resized-chip", "x": 0, "y": 0, "height": 64},
        {"id": "unplaced", "x": 0, "y": 0, "height": 350},
    ]
