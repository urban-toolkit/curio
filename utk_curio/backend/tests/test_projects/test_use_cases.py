"""Which shipped dataflows are use cases: the index beside them says.

``docs/examples/use-cases.json`` names, by key, the numbered dataflows the
Projects page files under Use cases. Every other numbered dataflow is an
example, and every dataflow in ``dataflows/`` a test. A dataflow's source comes
from its key through the index (``projects/shipped.py``) and is never stored
in its file, so a copy of a use case under another name is not one. The
modules under test are imported inside each test, so a checkout without a name
fails each test on its own.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
EXAMPLES = REPO / "docs" / "examples"
USE_CASE = "09-heterogeneous-data-linked-views"
#: Every use case, in the index's order: the first, then the ported papers and
#: projects (docs/PORTING.md).
USE_CASES = [
    USE_CASE,
    "24-scout-shadow-model-chicago-loop",
    "31-sideseeing-objects-along-a-walk",
    "32-sage-idot-rail-crossings",
    "33-sideseeing-frames-segments-blocks",
    "41-tile2net-south-loop-sidewalks",
    "42-west-loop-sidewalk-review",
    "43-view-field-lower-manhattan",
    "44-views-a-tower-takes",
    "46-manhattan-new-towers",
    "47-central-park-tower-shadows",
    "48-urban-pulse-city-rhythms",
    "49-x-weather-heavy-rain",
    "51-taxivis-new-york-trips",
    "52-downtown-brooklyn-lots",
]


def _spec(key: str) -> dict:
    return json.loads((EXAMPLES / f"{key}.json").read_text(encoding="utf-8"))


def test_the_index_beside_the_shipped_dataflows_names_the_use_cases():
    raw = json.loads((EXAMPLES / "use-cases.json").read_text(encoding="utf-8"))
    assert raw["useCases"] == USE_CASES
    for key in raw["useCases"]:
        assert (EXAMPLES / f"{key}.json").is_file(), f"{key} is not a numbered dataflow that ships"


def test_the_index_is_no_dataflow_and_gives_each_shipped_one_its_source():
    from utk_curio.backend.app.projects.shipped import (
        SOURCE_EXAMPLE,
        SOURCE_TEST,
        SOURCE_USE_CASE,
        shipped_dataflows,
    )

    shipped = {entry.key: entry for entry in shipped_dataflows()}
    assert "use-cases" not in shipped
    assert all(entry.path.name != "use-cases.json" for entry in shipped.values())
    by_source: dict[str, list[str]] = {}
    for entry in shipped.values():
        by_source.setdefault(entry.source, []).append(entry.key)
    assert by_source[SOURCE_USE_CASE] == USE_CASES
    assert all(not key.startswith("dataflows/") for key in by_source[SOURCE_EXAMPLE])
    assert all(key.startswith("dataflows/") for key in by_source[SOURCE_TEST])


def test_a_dataflows_source_comes_from_its_key_through_the_index(tmp_path):
    from utk_curio.backend.app.projects.shipped import (
        SOURCE_EXAMPLE,
        SOURCE_TEST,
        SOURCE_USE_CASE,
        shipped_dataflows,
    )

    text = json.dumps(_spec(USE_CASE))
    (tmp_path / "01-first.json").write_text(text, encoding="utf-8")
    (tmp_path / "02-copy-of-first.json").write_text(text, encoding="utf-8")
    (tmp_path / "dataflows").mkdir()
    (tmp_path / "dataflows" / "probe.json").write_text(text, encoding="utf-8")
    (tmp_path / "use-cases.json").write_text(json.dumps({"useCases": ["01-first"]}), encoding="utf-8")

    def sources() -> dict[str, str]:
        return {entry.key: entry.source for entry in shipped_dataflows(tmp_path)}

    assert sources() == {
        "01-first": SOURCE_USE_CASE,
        "02-copy-of-first": SOURCE_EXAMPLE,
        "dataflows/probe": SOURCE_TEST,
    }

    (tmp_path / "use-cases.json").unlink()
    assert sources() == {
        "01-first": SOURCE_EXAMPLE,
        "02-copy-of-first": SOURCE_EXAMPLE,
        "dataflows/probe": SOURCE_TEST,
    }


@pytest.mark.parametrize("key", USE_CASES)
def test_the_use_case_keeps_its_source_out_of_its_file(key):
    spec = _spec(key)
    assert "source" not in spec["dataflow"].get("categories", {})
    assert "use_case" not in json.dumps(spec)
