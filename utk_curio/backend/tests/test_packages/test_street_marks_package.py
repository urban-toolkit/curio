"""``curio.street-marks@1``: ten nodes that cut streets, count what lies along them, and draw it, as they ship.

Each is an Autark node whose document its widgets fill in, so a person cuts
streets and draws on them without writing any of it. Here the ten documents are
held to the check that agents' documents go through: with every choice of every
menu, with every field empty, and with a number and a column in every field
that takes one. And the nodes are held to what a run, a dashboard, the README
and the skill say of them.

What the three that make tables give is ``test_street_marks_tables.py``'s. What
the seven maps draw is held in Jest, on Autark's own map without a graphics
card (``adapters/node/streetMarksPackage.test.tsx``), and in a browser
(``test_frontend/test_street_marks_e2e.py``).
"""

from __future__ import annotations

import functools
import itertools
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.street-marks@1"
MANIFEST = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
TEMPLATES = {template["id"]: template for template in MANIFEST["templates"]}
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
SKILL = (PACKAGE / "skills" / "street-marks" / "SKILL.md").read_text(encoding="utf-8")
CUT, NEAR, CORNERS, RINGS = "cut-streets", "add-nearby", "street-corners", "corner-rings"
TABLES = [CUT, NEAR, CORNERS]
MAPS = ["street-lines", "street-bristles", "street-bars", "street-patterns", "street-grid", "street-charts", RINGS]
#: What the owner agreed to on boards: each node's name, icon and sentence.
AGREED = {
    CUT: ("Cut Streets", "scissors", "Cuts streets where they meet, then into pieces as long as you ask, or shorter where a column is higher."),
    NEAR: ("Add Nearby", "bullseye", "Gives each piece the sum, the mean, the least or the greatest of what lies within so many meters of it."),
    CORNERS: ("Street Corners", "circle-nodes", "Makes a point for each corner, with the mean of the streets that meet there."),
    "street-lines": ("Street Lines", "grip-lines-vertical", "A line in the middle of the street, at its left and at its right, each as wide as a column of yours."),
    "street-bristles": ("Street Bristles", "bars-staggered", "A short stroke on each piece, longer where a column is higher. Cut finer, they stand closer together."),
    "street-bars": ("Street Bars", "chart-simple", "Bars at one side, in the color of a second column. Bristles at the other side if you want them."),
    "street-patterns": ("Street Patterns", "wave-square", "Dashes that are longer, or waves that are denser, where a column is higher. Good for how sure a number is."),
    "street-grid": ("Street Grid", "table-cells", "Each block as a band of cells, one cell for each column you pick."),
    "street-charts": ("Street Charts", "chart-line", "A small chart on each block: a line for each series, such as the months of five years."),
    RINGS: ("Corner Rings", "circle-notch", "A ring at each corner, with a part for each column. Or a circle, as wide as one."),
}
#: The layers of a city, by their kind, in the order a map draws them under its marks.
KINDS = ["surface", "parks", "water", "roads", "buildings"]
CITY = [f"town_{kind}" for kind in KINDS]
#: The widgets on every map.
SHARED = ["link_by", "tilt", "buildings_as"]


def _document(template_id: str) -> str:
    """The document a new node opens with, its chips as they are written."""
    return (PACKAGE / TEMPLATES[template_id]["source"]).read_text(encoding="utf-8")


def _widgets(template_id: str, **values) -> list[dict]:
    """The node's widgets at *values*, else at their defaults."""
    widgets = TEMPLATES[template_id]["widgets"]
    assert set(values) <= {widget["name"] for widget in widgets}, values
    return [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]


@functools.cache
def _may_stay_empty(template_id: str) -> tuple[int, ...]:
    """The circles of the node that may stay empty, as Curio reads them off its manifest."""
    from utk_curio.backend.app.packages.application.templates import circles_that_may_stay_empty
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    (template,) = [one for one in load_package_manifest(PACKAGE).templates if one.template_id == template_id]
    return tuple(circles_that_may_stay_empty(template))


def _filled(template_id: str, city: bool = False, **values) -> str:
    """The document as a run sends it, its widgets at *values*, else at their
    defaults, with something on its second circle when *city*."""
    from utk_curio.backend.app.execution.code_references import resolve_references

    inputs = [{"slot": slot, "dataType": "geodataframe"} for slot in range(2 if city or template_id == NEAR else 1)]
    text, problems = resolve_references(
        _document(template_id), _widgets(template_id, **values), "json", inputs=inputs, grammar="autk-grammar", may_stay_empty=_may_stay_empty(template_id))
    assert problems == [], problems
    return text


def _checked(template_id: str, text: str, *tables: str) -> dict:
    """What the check of an agent's document says of *text* in such a node,
    which *tables* reach when they are known."""
    from utk_curio.backend.app.agents.domain import document_validation
    from utk_curio.backend.app.execution import autk_spec_kind

    named = {(None, name) for name in tables}
    return document_validation.validate(
        f"curio.street-marks/{template_id}", text, grammar_id="autk-grammar", content_kind="grammar", inputs=["input_0", "input_1"],
        arriving=autk_spec_kind.Arriving(autk_spec_kind.in_order(named), named) if tables else None,
    )


def _drawn(text: str, *city: str) -> list[dict]:
    """The layers that a map's document draws over a city of the layers
    *city*, as its run finds them."""
    from utk_curio.backend.app.agents.domain import contracts

    layers = [[], [{"name": name, "rows": True} for name in city]]
    found = contracts.with_layers_found(json.loads(text), lambda position, _workspace: layers[position])
    assert found["missing"] is None and found["unread"] == [], found
    return found["document"]["map"]["layerRefs"]


def _marks(text: str) -> list[dict]:
    """The layers of marks of a map's document."""
    return [layer for layer in json.loads(text)["map"]["layerRefs"] if "mark" in layer]


#: What a field can hold beside its default, by the type of its widget: nothing, a number and a column, and a list of
#: columns with and without a star.
HELD = {"text": ["", "12.5", "reports"], "text-list": [[], ["reports", "noise"], ["2020_*"]]}
#: What the fields that do not take all of these can hold: a color, as a text or for each name of another list, and a series of columns.
ONLY = {
    **{name: ["", "#005f73", "reports"] for name in ("color", "middle_color", "left_color", "right_color", "bristles_color", "circle_color")},
    "colors": [[]], "lines": [[], ["2020_*", "2021_*"]], "column": ["", "reports"],
}


def _settings(template_id: str):
    """Each choice of each menu, each end of a number and of a slider, and each
    thing that each field takes. Add Nearby has one column to add up beside
    what is tried."""
    beside = {"sum": ["crimes"]} if template_id == NEAR else {}
    for widget in TEMPLATES[template_id]["widgets"]:
        name, options = widget["name"], widget.get("options", {})
        tried = options.get("choices") or ONLY.get(name) or HELD.get(widget["type"]) or [options[end] for end in ("min", "max") if end in options]
        yield from ({**beside, name: value} for value in tried if not (beside and name == "sum" and value == []))


def _named(values: dict) -> str:
    return "-".join(f"{name}={json.dumps(value)}" for name, value in values.items()).replace(" ", "") or "as-it-comes"


# ---------------------------------------------------------------------------
# The documents
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("template_id", "values"), [(template_id, values) for template_id in TEMPLATES for values in [*([{}] if template_id != NEAR else []), *_settings(template_id)]],
    ids=lambda held: held if isinstance(held, str) else _named(held),
)
def test_every_choice_and_every_field_makes_a_document_the_check_accepts(template_id, values):
    from utk_curio.backend.app.agents.domain import document_validation

    text = _filled(template_id, **values)
    assert _checked(template_id, text) == {"status": document_validation.STATUS_VALID}
    # What a person set is in the document as it was given: a word as it is, or within a title too.
    assert all((json.dumps(value) if not isinstance(value, str) else value) in text for value in values.values())


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_with_all_its_fields_empty_a_document_asks_for_nothing_and_add_nearby_for_a_column(template_id):
    from utk_curio.backend.app.agents.domain import document_validation

    empty = {widget["name"]: [] if widget["type"] == "text-list" else "" for widget in TEMPLATES[template_id]["widgets"] if widget["type"] in HELD}
    checked = _checked(template_id, _filled(template_id, **empty))
    asks = {"status": document_validation.STATUS_INVALID, "detail": "Name a column to take from the points: sum, mean, min and max are all empty."}
    assert checked == (asks if template_id == NEAR else {"status": document_validation.STATUS_VALID})


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_with_nothing_connected_a_node_says_once_which_circle_waits(template_id):
    from utk_curio.backend.app.execution.code_references import CodeReferenceError
    from utk_curio.backend.app.execution.workflow_spec import parse_workflow_dict

    roster = {f"curio.street-marks/{template_id}": {"contentKind": "grammar", "grammar": "autk-grammar", "hasWidgets": True, "mayStayEmpty": list(_may_stay_empty(template_id))}}
    spec = parse_workflow_dict({"dataflow": {"nodes": [_node(template_id)], "edges": []}}, templates=roster)
    with pytest.raises(CodeReferenceError) as told:
        spec.node_code(spec.nodes[0], "json")
    assert str(told.value).splitlines() == [
        f"[!! input_{circle} !!]: input_{circle} has no edge. Connect one to that circle, or drag one of this node's input chips here."
        for circle in range(2 if template_id == NEAR else 1)
    ]


@pytest.mark.parametrize("template_id", MAPS)
def test_a_map_takes_a_city_by_the_kind_of_its_layers_and_leaves_out_what_it_lacks(template_id):
    from utk_curio.backend.app.agents.domain import document_validation

    def under(*city):
        text = _filled(template_id, bool(city))
        # Before its inputs are read, and with what they bring.
        assert _checked(template_id, text) == _checked(template_id, text, "input_0", *city) == {"status": document_validation.STATUS_VALID}, city
        return [layer["dataRef"] for layer in _drawn(text, *city) if "mark" not in layer]

    assert _may_stay_empty(template_id) == (1,)
    assert under(*CITY) == CITY
    assert under("table_osm_surface", "table_osm_roads") == ["table_osm_surface", "table_osm_roads"]
    # An OpenStreetMap download's layers are called by their kind alone.
    assert under("roads", "surface") == ["surface", "roads"]
    assert under() == []


@pytest.mark.parametrize(("template_id", "values", "pairs"), [
    ("street-bristles", {"length": "reports", "color": "kind", "kinds": ["broken", "blocked"], "colors": ["#0072b2", "#d55e00"]}, True),
    ("street-bars", {"color": "kind", "kinds": ["broken", "blocked"], "colors": ["#0072b2", "#d55e00"]}, True),
    ("street-bars", {"color": "kind", "kinds": ["broken", "blocked"]}, True),
    ("street-charts", {"lines": ["2020_*", "2021_*"], "colors": ["#0072b2", "#d55e00"]}, True),
    (RINGS, {"parts": ["broken", "blocked"], "colors": ["#0072b2", "#d55e00"]}, True),
    # Colors with no kinds to go with, and one that is none.
    ("street-bars", {"color": "kind", "colors": ["#0072b2"]}, False),
    (RINGS, {"parts": ["broken"], "colors": ["blue"]}, False),
])
def test_a_list_of_colors_goes_with_the_list_of_what_it_colors(template_id, values, pairs):
    from utk_curio.backend.app.agents.domain import document_validation

    checked = _checked(template_id, _filled(template_id, **values))
    assert checked["status"] == (document_validation.STATUS_VALID if pairs else document_validation.STATUS_INVALID), checked


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_each_chip_has_its_widget_and_each_widget_its_chip(template_id):
    chips = re.findall(r"\[!! ([^!]+?) !!\]", _document(template_id))
    widgets = TEMPLATES[template_id]["widgets"]
    city = [f"input_1:*{kind}" for kind in KINDS] if template_id in MAPS else []
    circles = ["input_0", *(["input_1"] if template_id == NEAR else city)]
    assert set(chips) == {*circles, *(widget["name"] for widget in widgets)}
    assert [chip for chip in chips if chip.startswith("input_1:")] == city
    # A label is one line of small type over its control, cut where the panel ends.
    assert max(len(widget["label"]) for widget in widgets) <= 30
    assert len({widget["label"] for widget in widgets}) == len(widgets)


def test_each_setting_of_the_three_tables_lands_where_the_grammar_reads_it():
    assert json.loads(_filled(CUT, density="lanes", middle=0.6, at="bends")) == {"data": [
        {"type": "streets", "dataRef": "input_0", "outputTableName": "pieces", "at": "bends", "density": "lanes", "middle": 0.6}]}
    assert json.loads(_filled(NEAR, take="nearest", amount=3, around="middle", sum=["reports"], min=["noise"])) == {"data": [
        {"type": "nearby", "dataRef": "input_0", "joinDataRef": "input_1", "nearest": 3, "around": "middle", "sum": ["reports"], "mean": [], "min": ["noise"], "max": []}]}
    assert json.loads(_filled(CORNERS, mean=["2020_*"])) == {"data": [{"type": "corners", "dataRef": "input_0", "outputTableName": "corners", "mean": ["2020_*"]}]}


def test_each_setting_of_a_map_lands_where_the_grammar_reads_it():
    text = _filled(
        "street-bars", True, height="reports", highest=40, full=12, side="left", stand="upright", color="kind", kinds=["broken"], colors=["#0072b2"],
        bristles="noise", bristles_side="right", bristles_color="#005f73", link_by=["piece_id"], tilt=45, buildings_as="polygons",
    )
    bars, layers = json.loads(text)["map"], _drawn(text, *CITY)
    assert bars["basemap"] == {"source": "osmLight"} and bars["camera"] == {"pitch": 45}
    assert layers[4] == {"dataRef": "town_buildings", "layerType": "polygons"}
    size = {"domain": [0, 12], "range": [0, 40]}
    picks = {"dataRef": "input_0", "isPick": True, "selectFields": ["piece_id"]}
    assert layers[5:] == [
        {**picks, "title": "Bristles: length noise, color #005f73", "color": "#005f73",
         "mark": {"orientation": "upright", "alignment": "right", "height": {"column": "noise", **size}}},
        {**picks, "title": "Bars: height reports, color kind", "color": "kind", "colorMapDomain": ["broken"], "colorMapCategoryColors": ["#0072b2"],
         "mark": {"method": "rect", "orientation": "upright", "alignment": "left", "height": {"column": "reports", **size}}},
    ]


@pytest.mark.parametrize("template_id", MAPS)
def test_each_mark_has_a_title_of_its_own_whatever_the_fields_hold_and_takes_clicks(template_id):
    texts = [widget["name"] for widget in TEMPLATES[template_id]["widgets"] if widget["type"] == "text"]
    for held in ("", "4", "reports", "Basemap", *CITY):
        marks = _marks(_filled(template_id, True, link_by=["street_id"], **dict.fromkeys(texts, held)))
        titles = [layer["title"] for layer in marks]
        assert len(titles) == len(set(titles)) and not {*titles} & {"Basemap", "input_0", *CITY}, titles
        # Any of them can be the last one drawn, and that one takes the clicks.
        assert all(layer["isPick"] is True and layer["selectFields"] == ["street_id"] for layer in marks)
    # A legend shows a title over the colors, so it says which column they stand for.
    assert all("[!! " + layer["color"][4:-4] + " !!]" in layer["title"] for layer in _marks_as_written(template_id) if layer.get("color", "").startswith("[!! "))


def _marks_as_written(template_id: str) -> list[dict]:
    """The layers of marks of the document as it is written, each chip outside quotes held by a text."""
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    return _marks(with_chip_placeholders(_document(template_id)))


# ---------------------------------------------------------------------------
# The nodes
# ---------------------------------------------------------------------------

#: What makes a template the Autark node to the canvas, a run and the agents.
AUTARK_FIELDS = ("behavior", "engine", "editor", "grammarId", "badge", "hasCode", "hasGrammar", "hasWidgets")


def _template_of(package: str, template_id: str) -> dict:
    (template,) = [one for one in json.loads((REPO / "packages" / package / "manifest.json").read_text(encoding="utf-8"))["templates"] if one["id"] == template_id]
    return template


def test_the_ten_nodes_are_those_agreed_on():
    assert MANIFEST["name"] == "Street Marks"
    assert MANIFEST["description"].startswith("Ten nodes that cut streets, count what lies along them, and draw it on Autark's map.")
    assert list(TEMPLATES) == [*TABLES, *MAPS] == list(AGREED)
    assert [template["paletteOrder"] for template in TEMPLATES.values()] == list(range(10))
    for template_id, (label, icon, sentence) in AGREED.items():
        template = TEMPLATES[template_id]
        assert (template["label"], template["iconRef"]) == (label, f"fa-solid:{icon}")
        assert template["description"].startswith(sentence), template["description"]


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_each_is_an_autark_node_set_by_widgets(template_id):
    template = TEMPLATES[template_id]
    autark = _template_of("curio.builtin@1", "autk-grammar")
    assert {name: template.get(name) for name in AUTARK_FIELDS} == {name: autark.get(name) for name in AUTARK_FIELDS}
    # Its document is its whole content, set by its widgets, so a plan starts it whole.
    assert template["starterIsContent"] is True
    takes = _template_of("curio.shade@1", "measure-shade")["inputPorts"][0]["types"]
    if template_id in TABLES:
        assert template["inputPorts"] == [{"cardinality": "1", "types": takes}] * (2 if template_id == NEAR else 1)
        assert template["category"] == "computation" and template["opensOnControls"] is True and len(template["summary"]) <= 50
        assert "view" not in template and "bidirectional" not in template, "it draws nothing a person could pick in"
    else:
        # The second circle, for a city, can stay empty.
        assert template["inputPorts"] == [{"cardinality": "1", "types": takes}, {"cardinality": "[0,1]", "types": takes}]
        mosaic = _template_of("curio.media@1", "mosaic-map")
        assert {name: template.get(name) for name in ("category", "bidirectional", "view")} == {name: mosaic[name] for name in ("category", "bidirectional", "view")}
        assert "summary" not in template and "opensOnControls" not in template
        assert [widget["name"] for widget in template["widgets"]][-3:] == SHARED


def test_a_new_node_opens_with_its_document(tmp_curio):
    from utk_curio.backend.app.packages.application.starters import generate_package_starters
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory

    install_package_from_directory("guest", PACKAGE)
    starters = {starter["type"]: starter["code"] for starter in generate_package_starters("guest")}
    assert {template_id: starters.get(f"curio.street-marks/{template_id}@1") for template_id in TEMPLATES} == {template_id: _document(template_id) for template_id in TEMPLATES}


def _node(template_id: str, **more) -> dict:
    return {"id": "marks", "type": f"curio.street-marks/{template_id}@1", "content": _document(template_id), "metadata": {"widgets": TEMPLATES[template_id]["widgets"]}, **more}


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_the_server_runs_the_three_tables_and_hands_the_input_of_a_map_on(template_id):
    """A map draws in the browser of whoever looks at it, and what it hands on
    is its input, which the server knows without drawing it."""
    from utk_curio.backend.app.execution.run_plan import node_role
    from utk_curio.backend.app.projects.dashboard_payload import passes_through

    assert node_role(_node(template_id)) == ("run" if template_id in TABLES else "forward")
    assert passes_through(_node(template_id)) is (template_id in MAPS)


def test_a_dashboard_takes_the_maps_and_says_why_it_does_not_take_a_table():
    from utk_curio.backend.app.projects.dashboard_payload import DashboardCannotBeStandaloneError, build_dashboard_payload
    from utk_curio.common import shared_constants

    def page(template_id):
        return build_dashboard_payload(spec={"dataflow": {"nodes": [_node(template_id, dashboardPinned=True)], "edges": []}}, output_refs=[], fetch_envelope=pytest.fail)

    for template_id in MAPS:
        assert page(template_id).outputs == {}
    for template_id in TABLES:
        with pytest.raises(DashboardCannotBeStandaloneError):
            page(template_id)
    # A visitor tilts any of the maps, and changes its numbers and its menus.
    read_only = shared_constants.read("dashboardRuns")["readOnlyWidgetKinds"]
    for template_id in MAPS:
        kinds = {widget["name"]: widget["type"] for widget in TEMPLATES[template_id]["widgets"]}
        assert kinds["tilt"] == "slider" and {name for name, kind in kinds.items() if kind in read_only} == {name for name, kind in kinds.items() if kind in HELD}


# ---------------------------------------------------------------------------
# What is written of them
# ---------------------------------------------------------------------------


def _rows(text: str) -> list[list[str]]:
    """The cells of the rows of the tables in *text*."""
    return [[cell.strip() for cell in line.strip("| ").split(" | ")] for line in text.splitlines() if line.startswith("| ")]


def _section(template_id: str) -> str:
    return re.split(r"\n##+ ", re.split(rf"\n##+ {TEMPLATES[template_id]['label']}\n", README)[1])[0]


def _default(widget: dict) -> str:
    """A widget's default as the README writes it."""
    value, units = widget["default"], widget.get("options", {}).get("units")
    if value in ("", []):
        return "empty"
    return f"`{value}`" if isinstance(value, str) else f"{value} {units}" if units else str(value)


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_the_readme_says_what_each_widget_holds(template_id):
    template = TEMPLATES[template_id]
    assert [f"`curio.street-marks/{template_id}`", template["label"], AGREED[template_id][2]] in _rows(README)
    shared = README.split("\n## The seven maps\n")[1].split("\n### ")[0]
    for widget in template["widgets"]:
        held = shared if template_id in MAPS and widget["name"] in SHARED else _section(template_id)
        ((label, default, says),) = [row for row in _rows(held) if row[0].endswith(f"(`{widget['name']}`)")]
        assert label == f"{widget['label']} (`{widget['name']}`)"
        assert default == _default(widget), widget["name"]
        assert all(f"`{choice}`" in says for choice in widget.get("options", {}).get("choices", [])), widget["name"]


def test_the_documents_the_readme_writes_for_two_tables_are_ones_the_check_accepts():
    from utk_curio.backend.app.agents.domain import document_validation
    from utk_curio.backend.app.execution.code_references import resolve_references

    documents = re.findall(r"```json\n(.*?)```", README, re.S)
    assert len(documents) == 2
    for document in documents:
        text, problems = resolve_references(document, [], "json", inputs=[{"slot": 0}, {"slot": 1}], grammar="autk-grammar")
        assert problems == []
        assert document_validation.validate("curio.builtin/autk-grammar", text, inputs=["input_0", "input_1"]) == {"status": document_validation.STATUS_VALID}


def test_the_readme_credits_streetweave_and_autk_streets():
    for said in (
        "StreetWeave: A Declarative Grammar for Street-Overlaid Visualization of Multivariate Data", "Sanjana Srabanti, G. Elisabeta Marai, Fabio Miranda",
        "IEEE Transactions on Visualization and Computer Graphics", "https://doi.org/10.1109/TVCG.2025.3634647", "https://github.com/urban-toolkit/autk-streets",
    ):
        assert said in README, said


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_the_skill_names_each_widget_with_its_default_and_its_choices(template_id):
    template = TEMPLATES[template_id]
    told = _rows(SKILL.split("\n### The widgets\n")[1].split("\n### ")[0])
    (row,) = [row for row in told if row[0] == template["label"]]
    (shared,) = [row for row in told if row[0] == "all seven maps"]
    for widget in template["widgets"]:
        held = shared[1] if widget["name"] in SHARED and template_id in MAPS else row[1]
        assert f"`{widget['name']}`" in held, (template_id, widget["name"])
        default = widget["default"]
        # A color's default and the two ways to lie are told once, for every map.
        if widget["type"] != "text" or not str(default).startswith("#"):
            written = json.dumps(default) if isinstance(default, (str, list)) and widget["type"] != "choice" else str(default)
            assert f"`{written}`" in held or f" {written}" in held or widget["name"] == "stand", (template_id, widget["name"], written)
    assert f"`{template_id}`" in SKILL.split("\n### ")[0]


def test_the_package_names_no_city_but_in_its_readme():
    """The streets and the city come in through the circles, so another city
    changes the nodes that load it alone."""
    from zoneinfo import available_timezones

    files = [path for path in sorted(PACKAGE.rglob("*")) if path.is_file() and path.name not in ("README.md", "integrity.json")]
    assert len(files) == 15 and {"manifest.json", "SKILL.md", "evals.json", "street-bars.json"} <= {path.name for path in files}
    zones = {zone for zone in available_timezones() if "/" in zone and not zone.startswith("Etc/")}
    cities = {zone.rsplit("/", 1)[1].replace("_", " ") for zone in zones if zone.split("/")[0] not in ("Brazil", "Canada", "Chile", "Mexico", "US")}
    assert {"New York", "Chicago"} <= cities
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not [city for city in cities if re.search(rf"\b{re.escape(city)}\b", text)], path.name


def test_the_menus_show_the_grammars_own_words_and_any_two_go_together():
    from utk_curio.backend.app.agents.domain import document_validation

    said = {(template_id, widget["name"]): widget["options"]["choices"] for template_id in TEMPLATES for widget in TEMPLATES[template_id]["widgets"] if widget["type"] == "choice"}
    assert said[("street-bars", "stand")] == ["perpendicular", "upright"] and said[("street-lines", "buildings_as")] == ["buildings", "polygons"]
    for template_id in TEMPLATES:
        menus = [(name, choices) for (held, name), choices in said.items() if held == template_id]
        for (one, ones), (other, others) in itertools.combinations(menus, 2):
            for values in ({one: a, other: b} for a in ones for b in others):
                checked = _checked(template_id, _filled(template_id, **({"sum": ["reports"]} if template_id == NEAR else {}), **values))
                assert checked == {"status": document_validation.STATUS_VALID}, (template_id, values)
