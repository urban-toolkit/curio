"""``curio.shade@1``: Measure Shade and Shade Casters, as they ship.

Each is an Autark node whose document holds one ``shade`` pass over its three
circles and drops them once it has run, so it hands on its new table alone. Its
widgets write the pass, so a person measures shade without writing any of it.

Here the two documents are held to the check that agents' documents go through,
with every choice of every widget, and the two nodes to what a run, a dashboard
and the README say of them. What they measure is held in Jest, on a block worked
out by hand (``adapters/node/shadePackage.test.tsx``), and in a browser
(``test_frontend/test_shade_nodes_e2e.py``).
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.shade@1"
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
MEASURE, CASTERS = "measure-shade", "shade-casters"
NODES = [MEASURE, CASTERS]
#: What a document reads its three circles by: the buildings, the sun and the places.
CIRCLES = ["input_0", "input_1", "input_2"]
DROPS = [{"type": "drop", "dataRef": circle, "after": "compute"} for circle in CIRCLES]


def _template(template_id: str, package: Path = PACKAGE) -> dict:
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    (template,) = [template for template in manifest["templates"] if template["id"] == template_id]
    return template


def _document(template_id: str) -> str:
    """The document a new node opens with, its chips as they are written."""
    return (PACKAGE / _template(template_id)["source"]).read_text(encoding="utf-8")


def _filled(template_id: str, document: str | None = None, layers: dict | None = None, **values) -> str:
    """The document as a run sends it, its widgets at *values*, else at their
    defaults. *layers* are the names of the layers a circle brings, by circle."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    widgets = _template(template_id)["widgets"]
    assert set(values) <= {widget["name"] for widget in widgets}
    at = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]
    inputs = [
        {"slot": circle, "dataType": "geodataframe", **({"layers": [{"name": name} for name in layers[circle]]} if circle in (layers or {}) else {})}
        for circle in range(3)
    ]
    text, problems = resolve_references(document or _document(template_id), at, "json", inputs=inputs, grammar="autk-grammar")
    assert problems == [], problems
    return text


def _checked(template_id: str, text: str) -> dict:
    """What the check of an agent's document says of *text* in such a node."""
    from utk_curio.backend.app.agents.domain import document_validation

    return document_validation.validate(
        f"curio.shade/{template_id}", text, grammar_id="autk-grammar", content_kind="grammar", inputs=CIRCLES,
    )


def _settings(template_id: str):
    """Each choice of each widget, each end of a number, each mix of the
    measures, and each thing to measure on with each column to measure by."""
    widgets = {widget["name"]: (widget["type"], widget.get("options", {})) for widget in _template(template_id)["widgets"]}
    for name, (kind, options) in widgets.items():
        choices = options.get("choices", [])
        if kind == "checkbox-group":
            yield from ({name: list(some)} for size in range(1, len(choices) + 1) for some in itertools.combinations(choices, size))
        else:
            ends = [options[end] for end in ("min", "max") if end in options]
            yield from ({name: value} for value in choices or ends or ["BIN"])
    if template_id == MEASURE:
        yield from (
            {"measure_on": on, "by": by} for on in widgets["measure_on"][1]["choices"] for by in widgets["by"][1]["choices"]
        )


# ---------------------------------------------------------------------------
# The documents
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("template_id", "values"), [(template_id, values) for template_id in NODES for values in [{}, *_settings(template_id)]],
    ids=lambda held: held if isinstance(held, str) else "-".join(str(value).replace(" ", "") for value in held.values()) or "as-it-comes",
)
def test_every_choice_of_every_widget_makes_a_document_the_agents_check_takes(template_id, values):
    from utk_curio.backend.app.agents.domain import document_validation

    text = _filled(template_id, **values)
    assert _checked(template_id, text) == {"status": document_validation.STATUS_VALID}
    # A person's setting is in the pass as it was given.
    written = json.dumps(json.loads(text)["compute"])
    assert all(json.dumps(value) in written for value in values.values())


def test_each_setting_lands_where_the_pass_reads_it_and_the_new_table_goes_on_alone():
    measured = _filled(
        MEASURE, measure_on="surfaces", spacing=2, by="month", measures=["sun_minutes", "shade_share"], as_one=0, height_factor=1.5, id_column="BIN",
    )
    assert json.loads(measured) == {
        "compute": [{
            "type": "shade", "outputTableName": "shade",
            "layers": [{"id": "buildings", "dataRef": "input_0", "type": "buildings", "objectIdProperty": "BIN", "heightScale": 1.5}],
            "sun": {"dataRef": "input_1", "tolerance": 0},
            "receivers": {"dataRef": "input_2", "objectIdProperty": "BIN", "strategy": {"type": "surfaces", "spacing": 2}},
            "by": "month", "measures": ["sun_minutes", "shade_share"],
        }],
        "data": DROPS,
    }
    assert json.loads(_filled(CASTERS, credit="nearest", points=500, spacing=8, as_one=5, id_column="BIN")) == {
        "compute": [{
            "type": "shade", "outputTableName": "casters",
            "layers": [{"id": "buildings", "dataRef": "input_0", "type": "buildings", "objectIdProperty": "BIN"}],
            "sun": {"dataRef": "input_1", "tolerance": 5},
            "receivers": {"dataRef": "input_2", "strategy": {"type": "inside", "spacing": 8}},
            "aggregation": {"type": "casters", "rule": "nearest", "points": 500},
        }],
        "data": DROPS,
    }


@pytest.mark.parametrize("template_id", NODES)
def test_each_chip_has_its_widget_and_each_widget_its_chip(template_id):
    chips = re.findall(r"\[!! ([^!]+?) !!\]", _document(template_id))
    widgets = _template(template_id)["widgets"]
    assert set(chips) == {*CIRCLES, *(widget["name"] for widget in widgets)}
    # A circle is named by its chip in the pass, where a layer's takes its place, and by its name in its drop.
    assert [chips.count(circle) for circle in CIRCLES] == [1, 1, 1]
    # A label is one line of small type over its control, cut where the panel ends.
    assert max(len(widget["label"]) for widget in widgets) <= 30


@pytest.mark.parametrize("template_id", NODES)
def test_a_layer_of_a_circle_that_brings_several_is_named_in_the_pass_alone(template_id):
    from utk_curio.backend.app.agents.domain import document_validation

    layers = {0: ["buildings", "parks", "roads"], 2: ["blocks", "area"]}
    document = _document(template_id).replace('"[!! input_0 !!]"', '"[!! input_0:buildings !!]"').replace('"[!! input_2 !!]"', '"[!! input_2:area !!]"')
    text = _filled(template_id, document, layers)
    (measured,) = json.loads(text)["compute"]
    assert (measured["layers"][0]["dataRef"], measured["receivers"]["dataRef"]) == ("buildings", "area")
    assert json.loads(text)["data"] == DROPS
    assert _checked(template_id, text) == {"status": document_validation.STATUS_VALID}


def test_an_id_column_left_empty_is_none_and_only_what_needs_ids_refuses_it():
    """Each row is then a building of its own (``contracts.without_empty_ids``),
    which the walls and roofs of a building, and the building that casts a
    shade, cannot go by."""
    from utk_curio.backend.app.agents.domain import document_validation

    for on in ("cells", "inside", "along", "points"):
        assert _checked(MEASURE, _filled(MEASURE, measure_on=on, id_column="")) == {"status": document_validation.STATUS_VALID}
    for template_id, values in ((MEASURE, {"measure_on": "surfaces"}), (CASTERS, {})):
        refused = _checked(template_id, _filled(template_id, id_column="", **values))
        assert refused["status"] == document_validation.STATUS_INVALID and "objectIdProperty" in refused["detail"], refused


def test_a_document_with_no_measure_ticked_is_refused():
    from utk_curio.backend.app.agents.domain import document_validation

    refused = _checked(MEASURE, _filled(MEASURE, measures=[]))
    assert refused["status"] == document_validation.STATUS_INVALID
    assert refused["detail"].startswith("compute[0].measures: [] should be non-empty"), refused


# ---------------------------------------------------------------------------
# The nodes
# ---------------------------------------------------------------------------

#: What makes a template the Autark node to the canvas, a run and the agents.
AUTARK_FIELDS = ("behavior", "engine", "editor", "grammarId", "badge", "hasCode", "hasGrammar", "hasWidgets")


@pytest.mark.parametrize(("template_id", "gives"), [(MEASURE, ["GEODATAFRAME", "RASTER"]), (CASTERS, ["GEODATAFRAME"])])
def test_each_is_an_autark_node_of_three_circles_that_draws_nothing(template_id, gives):
    template = _template(template_id)
    autark = _template("autk-grammar", REPO / "packages" / "curio.builtin@1")
    assert {name: template.get(name) for name in AUTARK_FIELDS} == {name: autark.get(name) for name in AUTARK_FIELDS}
    assert "view" not in template and "bidirectional" not in template, "it draws nothing a person could pick in"
    places = {"cardinality": "1", "types": ["GEODATAFRAME", "LIST", "JSON"]}
    # The sun's steps need no shape, so a plain table will do.
    sun = {"cardinality": "1", "types": ["GEODATAFRAME", "DATAFRAME", "LIST", "JSON"]}
    assert template["inputPorts"] == [places, sun, places]
    assert template["outputPorts"] == [{"cardinality": "1", "types": gives}]
    # Its document is its whole content, set by its widgets, so it opens on them and a plan starts it whole.
    assert template["starterIsContent"] is True and template["opensOnControls"] is True


def test_a_new_node_opens_with_its_document(tmp_curio):
    from utk_curio.backend.app.packages.application.starters import generate_package_starters
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    install_package_from_directory("guest", PACKAGE)
    starters = {starter["type"]: starter["code"] for starter in generate_package_starters("guest")}
    assert {template_id: starters.get(f"curio.shade/{template_id}@1") for template_id in NODES} == {
        template_id: _document(template_id) for template_id in NODES
    }


@pytest.mark.parametrize("template_id", NODES)
def test_a_run_on_the_server_leaves_it_to_a_browser_and_a_dashboard_carries_it(template_id):
    """The server has no graphics card. A pinned one loads nothing by itself,
    so the page needs no server to open, and shows what was saved."""
    from utk_curio.backend.app.execution.run_plan import node_role
    from utk_curio.backend.app.projects.dashboard_payload import build_dashboard_payload, passes_through

    node = {
        "id": "shade", "type": f"curio.shade/{template_id}@1", "content": _document(template_id),
        "metadata": {"widgets": _template(template_id)["widgets"]}, "dashboardPinned": True,
    }
    assert node_role(node) == "browser" and not passes_through(node)
    page = build_dashboard_payload(spec={"dataflow": {"nodes": [node], "edges": []}}, output_refs=[], fetch_envelope=lambda name: pytest.fail(name))
    assert page.outputs == {}


# ---------------------------------------------------------------------------
# What is written of them
# ---------------------------------------------------------------------------

#: The columns each node's rows have beside those that came.
COLUMNS = {
    MEASURE: ["shade_minutes", "longest_shade_minutes", "sun_minutes", "shade_share", "open_ground", "faces", "sun_tolerance"],
    CASTERS: ["shade_area", "shade_minutes", "share", "rank", "sun_tolerance"],
}


@pytest.mark.parametrize("template_id", NODES)
def test_the_readme_says_what_each_widget_choice_and_column_is(template_id):
    from utk_curio.common import shared_constants

    template = _template(template_id)
    section = README.split(f"\n## {template['label']}\n")[1].split("\n## ")[0]
    rows = [[cell.strip() for cell in line.strip("| ").split(" | ")] for line in section.splitlines() if line.startswith("| ")]
    for widget in template["widgets"]:
        ((label, default, _says),) = [row for row in rows if row[0].endswith(f"(`{widget['name']}`)")]
        assert label == f"{widget['label']} (`{widget['name']}`)"
        held = widget["default"] if isinstance(widget["default"], list) else [widget["default"]]
        units = widget.get("options", {}).get("units")
        assert default == ", ".join(f"`{value}`" if isinstance(value, str) else f"{value} {units}" if units else str(value) for value in held)
        assert all(f"`{choice}`" in section for choice in widget.get("options", {}).get("choices", [])), widget["name"]
    told = {row[0] for row in rows}
    assert {f"`{column}`" for column in COLUMNS[template_id]} <= told
    # What a visitor of a dashboard can only read is the one text, as the README says.
    read_only = shared_constants.read("dashboardRuns")["readOnlyWidgetKinds"]
    assert [widget["name"] for widget in template["widgets"] if widget["type"] in read_only] == ["id_column"]


def test_the_package_names_no_city_and_no_time_zone_but_in_its_readme():
    """The place and its clock come with the layers, so another city changes
    the nodes that load it alone."""
    from zoneinfo import available_timezones

    files = [path for path in sorted(PACKAGE.rglob("*")) if path.is_file() and path.name not in ("README.md", "integrity.json")]
    assert {"manifest.json", "measure-shade.json", "shade-casters.json", "sun_steps.py"} <= {path.name for path in files}
    zones = {zone for zone in available_timezones() if "/" in zone and not zone.startswith("Etc/")}
    cities = {zone.rsplit("/", 1)[1].replace("_", " ") for zone in zones if zone.split("/")[0] not in ("Brazil", "Canada", "Chile", "Mexico", "US")}
    assert len(zones) > 300 and {"New York", "Sydney"} <= cities
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not [zone for zone in zones if zone in text], path.name
        assert not [city for city in cities if re.search(rf"\b{re.escape(city)}\b", text)], path.name
