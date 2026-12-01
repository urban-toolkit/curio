"""How a scenario's name is read, run on the cases in
``src/contracts/scenarioNames.cases.json`` through the agents' rule
(``labels.scenario_key``) and the check a plan's scenario names meet
(``proposals/plan_scenarios.name_taken``). The canvas runs the same file
(``src/tests/contracts/scenarioNamesCases.test.ts``) through its own rule
(``contracts/scenarioNames.ts``) and its check of a set's names
(``scenarioNameProblem``), so the canvas and the agents read two names alike,
or apart, by one rule.

The canvas reads white space and folds case by ``scenarioNames.json``, Python's
own rule written out: what ``str.split()`` splits on, and each fold
``str.casefold()`` makes beyond ``str.lower()``, which JavaScript's
``toLowerCase()`` matches. The last test holds that file to Python's rule.
"""
from __future__ import annotations

import json
import sys

import pytest

from utk_curio.common import shared_constants

CASES = json.loads((shared_constants.CONTRACTS_DIR / "scenarioNames.cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["keys"], ids=[case["name"] for case in CASES["keys"]])
def test_each_name_reads_as_its_case_says(case):
    from utk_curio.backend.app.agents.domain import labels

    assert (labels.scenario_key(case["given"]) or "") == case["key"]


@pytest.mark.parametrize("case", CASES["alike"], ids=[case["name"] for case in CASES["alike"]])
def test_a_name_that_reads_as_a_scenarios_is_taken(case):
    from utk_curio.backend.app.agents.application.proposals.plan_scenarios import name_taken

    held, typed = case["names"]
    assert name_taken(typed, [{"name": held}]) == held
    assert name_taken(held, [{"name": typed}]) == typed


@pytest.mark.parametrize("case", CASES["apart"], ids=[case["name"] for case in CASES["apart"]])
def test_a_name_that_reads_apart_is_not_taken(case):
    from utk_curio.backend.app.agents.application.proposals.plan_scenarios import name_taken

    held, typed = case["names"]
    assert name_taken(typed, [{"name": held}]) is None
    assert name_taken(held, [{"name": typed}]) is None


def test_the_rule_the_canvas_reads_by_is_pythons_written_out():
    """``scenarioNames.json``: its white space is every character
    ``str.split()`` splits on, and its folds each fold ``str.casefold()``
    makes of a character ``str.lower()`` leaves as it is."""
    rule = shared_constants.read("scenarioNames")
    every = [chr(code) for code in range(sys.maxunicode + 1) if not 0xD800 <= code <= 0xDFFF]

    assert sorted(rule["spaces"]) == [char for char in every if char.isspace()]
    assert rule["folds"] == {char: char.casefold() for char in every
                             if char.lower() == char and char.casefold() != char}
