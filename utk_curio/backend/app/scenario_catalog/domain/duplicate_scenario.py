"""Duplicate scenario (#662), on the saved shape of a dataflow.

The twin of ``src/utils/scenarios/duplicateScenario.ts``, which the In project
card's Duplicate scenario runs. The Dataflow Builder's ``scenario.duplicate``
runs this one, so both put a scenario's copy and make its scenario alike:

* the copy goes straight down, below the nodes it copies, with a gap;
* the scenario is named ``Scenario N`` unless a name is given, wears the next
  color, and is in the same set with the same shared context; it has no
  outcomes, as the copy feeds nothing until it is connected;
* a collapsed scenario's copy is collapsed too, its box just below the
  original's.

Both read one table of cases, ``duplicateScenario.cases.json`` beside the
TypeScript module. The nodes themselves are copied by ``duplicate.py``.
"""
from __future__ import annotations

import math
from typing import Iterable, Mapping

from utk_curio.backend.app.projects.scenarios import next_scenario_color, next_scenario_name

#: Room left between a selection and its duplicate, below it.
DUPLICATE_GAP = 80
#: A collapsed scenario's box: its header, then a card per node.
SCENARIO_BOX_HEADER = 58
CARD_HEIGHT = 58
CARD_GAP = 8
BOX_PAD = 10

#: The box the canvas starts a node with (``src/utils/nodeBoxSize.ts``):
#: its saved height, or the default below the least; a minimized node's chip.
DEFAULT_NODE_HEIGHT = 350
MIN_NODE_HEIGHT = 150
MINIMIZED_NODE_HEIGHT = 40
MINIMIZED_NODE_MIN_HEIGHT = 40


def _is_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or not math.isnan(value)


def cards_height(count: int, header: float) -> float:
    """How tall a collapsed box of *count* cards under a header *header* tall is."""
    return header + count * (CARD_HEIGHT + CARD_GAP) - (CARD_GAP if count else 0) + BOX_PAD


def scenario_box_height(node_ids: Iterable[str]) -> float:
    """How tall a collapsed scenario's box of *node_ids* is."""
    return cards_height(len(list(node_ids)), SCENARIO_BOX_HEADER)


def duplicate_offset(placed: Iterable[Mapping]) -> dict:
    """How far a copy of the nodes *placed* (``{y, height}``) moves: straight
    down, to below them."""
    rows = list(placed)
    top = min(n["y"] for n in rows)
    bottom = max(n["y"] + n["height"] for n in rows)
    return {"x": 0, "y": bottom - top + DUPLICATE_GAP}


def scenario_copy(
    scenarios: Iterable[Mapping],
    scenario: Mapping,
    *,
    scenario_id: str,
    ids: Mapping[str, str],
    placed: Iterable[Mapping],
    name: str | None = None,
) -> dict:
    """The scenario a copy of *scenario*'s nodes makes, among *scenarios*.
    *ids* is each original node's copy, *placed* where the dataflow's nodes
    are (``{id, x, y}``), which puts a collapsed scenario's box when it has
    none of its own."""
    others = list(scenarios)
    box = None
    if scenario.get("collapsed"):
        at = scenario.get("box")
        if at is None:
            members = [n for n in placed if n.get("id") in scenario["nodes"]]
            at = {"x": min(n["x"] for n in members), "y": min(n["y"] for n in members)}
        box = {"x": at["x"], "y": at["y"] + scenario_box_height(scenario["nodes"]) + DUPLICATE_GAP}
    twin: dict = {
        "id": scenario_id,
        "name": name if name is not None else next_scenario_name(s.get("name") for s in others),
        "color": next_scenario_color(s.get("color") for s in others),
        "nodes": [ids[n] for n in scenario["nodes"] if ids.get(n)],
    }
    if scenario.get("set"):
        twin["set"] = scenario["set"]
    if isinstance(scenario.get("context"), list):
        twin["context"] = list(scenario["context"])
    twin["outcomes"] = []
    if box is not None:
        twin["collapsed"] = True
        twin["box"] = box
    return twin


def saved_height(node: Mapping) -> float:
    """The height the canvas starts a saved node at, which the server puts a
    copy by where the canvas measures the node as drawn: a minimized node's
    chip (``minimizedChipBox``), else its saved height, or the default when it
    has none or less than the least (``clampNodeBox``)."""
    if node.get("minimized") is True:
        chip = node.get("minimizedHeight")
        return max(MINIMIZED_NODE_MIN_HEIGHT, chip) if _is_number(chip) else MINIMIZED_NODE_HEIGHT
    height = node.get("height")
    return height if _is_number(height) and height >= MIN_NODE_HEIGHT else DEFAULT_NODE_HEIGHT


def placed_nodes(nodes: Iterable[Mapping]) -> list[dict]:
    """Where the saved *nodes* are, as the rule reads them: ``{id, x, y,
    height}``, a coordinate the node does not have read as 0."""
    return [
        {
            "id": n.get("id"),
            "x": n["x"] if _is_number(n.get("x")) else 0,
            "y": n["y"] if _is_number(n.get("y")) else 0,
            "height": saved_height(n),
        }
        for n in nodes
        if isinstance(n, Mapping)
    ]
