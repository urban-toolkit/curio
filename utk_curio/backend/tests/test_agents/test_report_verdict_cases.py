"""A later turn reads a report's verdict as its card shows it.

``reports.verdict_words`` says the verdict as ``verdictWords`` in
``AgentReportCard.tsx`` does: the verdict word the model's verdict starts
with ("Right", "Mostly right" or "Not right"), else its own words less the
counts they end with, then the problems and gaps its findings hold. Both
sides run the cases in ``reportVerdicts.cases.json`` beside the card
(``src/tests/content/AgentReportCard.test.tsx`` is the other half), and the
line a later turn reads of the report (``reports.said``) holds that verdict.

``reports`` is imported inside the test, so a checkout without it fails each
case on its own instead of failing the whole collection.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

CASES_FILE = (
    Path(__file__).resolve().parents[3]
    / "frontend" / "urban-workflows" / "src" / "components" / "agents" / "content" / "reportVerdicts.cases.json"
)


def _cases():
    if not CASES_FILE.is_file():
        return [pytest.param(None, id="cases-file-missing")]
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    return [pytest.param(case, id=case["name"]) for case in cases]


def _findings(case: dict) -> list:
    return ([{"kind": "problem", "title": f"Problem {n + 1}"} for n in range(case["problems"])]
            + [{"kind": "gap", "title": f"Gap {n + 1}"} for n in range(case["gaps"])])


@pytest.mark.parametrize("case", _cases())
def test_a_later_turn_reads_the_verdict_the_card_shows(case):
    assert case is not None, f"{CASES_FILE} is missing"
    from utk_curio.backend.app.agents.domain import reports

    findings = _findings(case)
    assert reports.verdict_words(case["verdict"], findings) == case["shown"]
    line = reports.said({"type": reports.TYPE, "verdict": case["verdict"], "findings": findings})
    assert json.loads(line[line.index("{"):line.rindex("}") + 1])["verdict"] == case["shown"]
