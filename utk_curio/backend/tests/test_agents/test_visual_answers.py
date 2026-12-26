"""The visual set's 35 questions and their true answers.

Seven skills hold ``evals/visual.json``, five questions each, asked of an agent
once their dataflow has run and is open in a tab (``agents/evaluation/
skill_evals.py``). A grader sees a question's ``expected_output`` and nothing of
the results, so a number that is wrong there makes a right answer fail. Here
each number and each name those texts and their checks give is worked out again
from the data Curio ships, by the dataflow's own Python nodes, run as the
sandbox runs a node (``input_names.call_as_node``) with stand-ins for
``curio_load_data`` and its like, and by the sandbox's own check of a network
(``_map_networks.answered``). So a data file that changes, or a dataflow, fails
a test instead of leaving a wrong answer behind.

What only a picture tells, such as which side of a map a building stands on in
a tab, no test here can see: those answers were written from the pictures of a
``visual-capture`` run. What the pictures hang on is held here instead, such as
that nothing an agent reads says how large a chart is drawn.

No model answers, no sandbox starts and no page opens.
"""

from __future__ import annotations

import copy
import json
import re
import textwrap
from functools import lru_cache
from pathlib import Path

import pytest

from utk_curio.backend.tests.test_agents import _map_networks

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILLS = ("views", "vega-lite-views", "autark-views", "images", "evaluation", "network-fixes", "dashboards")
#: The questions whose answer is there to be seen, and stated by no table, spec or code.
LOOKS = {("vega-lite-views", 1), ("vega-lite-views", 2), ("vega-lite-views", 3), ("autark-views", 4),
         ("autark-views", 5), *(("images", number) for number in range(1, 6))}
#: The questions about a number, or about rows by their names, that the agent has to read.
READ = {("views", 1), ("views", 3), ("views", 5), ("images", 4), ("evaluation", 1), ("evaluation", 2),
        ("evaluation", 3), ("evaluation", 4), ("network-fixes", 1), ("dashboards", 1), ("dashboards", 3),
        ("dashboards", 4), ("dashboards", 5)}
#: The tools that give rows, a try's among them, and the one that counts a network's problems.
READS = {"node.output.read", "dataflow.try", "dashboard.try", "network.check"}
#: The kinds of node that hold Python.
PYTHON = {"curio.builtin/data-loading", "curio.builtin/python-computation"}
MAP = "curio.builtin/autk-grammar"
#: The chart of ``roofs-picked-zips.json``.
PICKED_CHART = "b601d363-50fd-4209-bee2-9997dcb050f3"


@lru_cache(maxsize=None)
def _case(skill: str, number: int):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    [case] = [case for case in skill_evals.read(REPO_ROOT / "skills" / skill, skill_evals.VISUAL).cases
              if case.id == number]
    return case


CASES = [(skill, number) for skill in SKILLS for number in range(1, 6)]


def _dataflow(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["dataflow"]


def _node(dataflow: dict, node_id: str) -> dict:
    [node] = [one for one in dataflow["nodes"] if one["id"] == node_id]
    return node


def _spec(dataflow: dict, node_id: str) -> dict:
    """The document of a chart or a map, its chips read as texts."""
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    return json.loads(with_chip_placeholders(_node(dataflow, node_id)["content"]))


# --- What a node makes ------------------------------------------------------------------


def _dataset(dataset_id: str) -> tuple:
    folder = REPO_ROOT / "datasets" / f"{dataset_id}@1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return str(folder / manifest["dataFile"]), manifest.get("format")


def _load_data(dataset_id: str):
    from utk_curio.sandbox.util.catalog_helpers import read_dataset

    return read_dataset(*_dataset(dataset_id))


def _load_collection(dataset_id: str):
    from utk_curio.sandbox.util.collections import collection_rows
    from utk_curio.sandbox.util.parsers import geoparquet_frame

    root = REPO_ROOT / "docs" / "examples" / "data" / "storage"
    return collection_rows(geoparquet_frame(_dataset(dataset_id)[0]), dataset_id, {"root": str(root)})


def _made(dataflow: dict, node_id: str, values: dict | None = None):
    """What *node_id* hands on, *values*, ``{node: {widget: value}}``, laid
    over the dataflow's own: a node with no Python hands on what it is given."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node

    node = _node(dataflow, node_id)
    given = [_made(dataflow, edge["source"], values) for edge in dataflow["edges"]
             if edge["target"] == node_id and edge.get("type") != "Interaction"]
    value = given[0] if len(given) == 1 else (given or None)
    if node["type"] not in PYTHON:
        return value
    widgets = copy.deepcopy(node["metadata"].get("widgets") or [])
    for widget in widgets:
        if widget["name"] in ((values or {}).get(node_id) or {}):
            widget["value"] = values[node_id][widget["name"]]
    slots = list(range(len(given)))
    code, problems = resolve_references(node["content"], widgets, inputs=[{"slot": slot} for slot in slots],
                                        selections=node["metadata"].get("selections") or ())
    assert not problems, (node_id, problems)
    names = {"curio_data_path": lambda one: _dataset(one)[0], "curio_load_data": _load_data,
             "curio_load_collection": _load_collection}
    return call_as_node(textwrap.indent(code, "    "), names, value, slots or None)


def _rows(skill: str, number: int, node_id: str, values: dict | None = None):
    return _made(_dataflow(_case(skill, number).context.dataflow), node_id, values)


def _areas(rows) -> dict:
    """The square feet of each zip code of *rows*, the zip codes as texts."""
    return {str(zip_code): int(area) for zip_code, area in zip(rows["zip"], rows["VEGETATED_SQFT"])}


def _says(skill: str, number: int, *words) -> None:
    """The question's true answer, as the grader reads it, gives each of *words*, a number as people write it."""
    text = _case(skill, number).expected_output
    for word in words:
        written = f"{word:,}" if isinstance(word, (int, float)) else word
        assert re.search(rf"(?<![\w,.]){re.escape(written)}(?![\w]|[,.]\d)", text), (skill, number, written, text)


def _selected(skill: str, number: int, node: str, view: str | None = None) -> set:
    """The values the question's check asks to be selected in *node*, as texts."""
    [values] = [check.holds["values"] for check in _case(skill, number).checks
                if check.kind == "selection" and check.holds["node"] == node and check.holds.get("view") == view]
    assert len(set(map(str, values))) == len(values)
    return set(map(str, values))


def _tried(skill: str, number: int, tool: str) -> list:
    """The values the question's checks ask to be tried, by *tool* or any other they list, each with its path."""
    return [found for check in _case(skill, number).checks if tool in check.tools
            for found in check.holds["args"].items()]


# --- The files --------------------------------------------------------------------------


@pytest.mark.parametrize("skill", SKILLS)
def test_each_skill_asks_five_questions_of_three_to_five_assertions(skill):
    from utk_curio.backend.app.agents.evaluation import skill_evals

    found = skill_evals.read(REPO_ROOT / "skills" / skill, skill_evals.VISUAL)
    assert [case.id for case in found.cases] == [1, 2, 3, 4, 5]
    assert len({case.prompt for case in found.cases}) == 5
    for case in found.cases:
        assert 3 <= len(case.assertions) <= 5, case.id
        assert len(set(case.assertions)) == len(case.assertions), case.id


def test_every_skill_with_visual_questions_is_one_of_the_seven():
    from utk_curio.backend.app.agents.evaluation import skill_evals

    assert {found.name for found in skill_evals.shipped_evals(skill_evals.VISUAL)} == set(SKILLS)


@pytest.mark.parametrize(("skill", "number"), CASES)
def test_a_question_there_to_be_seen_checks_that_the_model_was_sent_the_picture_and_no_other_does(skill, number):
    assert _case(skill, number).looks == ((skill, number) in LOOKS)


@pytest.mark.parametrize(("skill", "number"), sorted(READ))
def test_a_question_about_a_number_checks_that_it_was_read_from_the_rows(skill, number):
    tools = [check.tools for check in _case(skill, number).checks if check.kind == "tool" and not check.absent]
    # Of a check that lists several, a call of any one counts, so each has to read.
    assert any(READS.issuperset(any_of) for any_of in tools), (skill, number, tools)


@pytest.mark.parametrize(("skill", "number"), CASES)
def test_a_check_of_a_try_names_a_widget_of_its_node(skill, number):
    """The reader refuses a node or a view the dataflow does not hold; of a
    call's arguments it knows nothing, and one no run can give fails every answer."""
    case = _case(skill, number)
    dataflow = _dataflow(case.context.dataflow)
    for check, path in ((check, path) for check in case.checks for path in check.holds.get("args") or {}):
        if path.startswith("values."):
            _values, node, widget = path.split(".")
            assert widget in {one["name"] for one in _node(dataflow, node)["metadata"]["widgets"]}, path
            # The Evaluator is told to test a dashboard's controls with dashboard.try, so either try of its counts.
            assert skill != "evaluation" or set(check.tools) == {"dataflow.try", "dashboard.try"}, path


@pytest.mark.parametrize(("skill", "number"), CASES)
def test_every_node_of_a_questions_dataflow_runs_on_the_server_and_waits_for_nothing(skill, number):
    """A visual question is asked once every node finished on the server, so
    none is one only a browser runs, such as a map that loads its own data."""
    from utk_curio.backend.app.execution.run_plan import node_role
    from utk_curio.backend.app.packages import service as packages
    from utk_curio.backend.app.projects.template_grammars import TemplateGrammars

    # The built-in templates as an account's roster has them (``roster_templates``).
    built_in = packages.load_package_manifest(REPO_ROOT / "packages" / "curio.builtin@1")
    roster = {f"curio.builtin/{template.template_id}": {
        "executable": packages.template_is_executable(template), "engine": template.engine}
        for template in built_in.templates}
    dataflow, shipped = _dataflow(_case(skill, number).context.dataflow), TemplateGrammars.shipped()
    roles = {node["id"]: node_role(node, roster, shipped) for node in dataflow["nodes"]}
    assert set(roles.values()) <= {"run", "forward"}, roles
    for node in dataflow["nodes"]:
        if node["type"] == MAP:
            assert "data" not in _spec(dataflow, node["id"]), node["id"]
        # No key, and nothing Curio does not ship.
        asks = re.search(r"curio_secret|https?://(?!vega\.github\.io/schema)", node.get("content") or "")
        assert asks is None, (node["id"], asks)


# --- The green roofs --------------------------------------------------------------------


def test_the_ten_zip_codes_of_the_chart_and_what_is_selected_among_them():
    areas = _areas(_rows("views", 1, PICKED_CHART))
    assert list(areas.values()) == sorted(areas.values(), reverse=True) and len(areas) == 10
    first, second, *_ = areas
    _says("views", 1, first, areas[first], second, areas[second])
    assert _selected("views", 2, PICKED_CHART) == set(list(areas)[:3])

    above = {zip_code: area for zip_code, area in areas.items() if area > 200_000}
    assert len(above) == 5
    _says("views", 3, "Five", *above, *above.values(), list(areas)[5], areas[list(areas)[5]])
    below = {zip_code: area for zip_code, area in areas.items() if area < 150_000}
    assert _selected("views", 4, PICKED_CHART) == set(below) and len(below) == 4
    _says("views", 4, "Four", *below, *below.values())

    assert _selected("vega-lite-views", 4, PICKED_CHART) == {"60614"} <= set(areas)
    assert "60607" not in areas and re.findall(r"\d{5}", _case("vega-lite-views", 4).prompt) == ["60607", "60614"]


def test_the_two_zip_codes_a_person_selected_come_to_the_answers_sum():
    case, areas = _case("views", 5), _areas(_rows("views", 5, "roofs-chart"))
    [selected] = case.selected
    [select] = [param["select"] for param in _spec(_dataflow(case.context.dataflow), selected["node"])["params"]]
    assert (select["fields"], selected["rows"]) == ([selected["field"]], len(selected["keys"]))
    picked = {zip_code: areas[zip_code] for zip_code in selected["keys"]}
    _says("views", 5, sum(picked.values()), *picked, *picked.values())


def test_the_two_longest_bars_are_picked_by_no_column():
    case = _case("vega-lite-views", 5)
    [param] = _spec(_dataflow(case.context.dataflow), "roofs-chart")["params"]
    assert param["select"]["type"] == "point" and "fields" not in param["select"]
    _says("vega-lite-views", 5, *list(_areas(_rows("vega-lite-views", 5, "roofs-chart")))[:2])


def test_the_evaluators_tries_of_how_many_zip_codes_give_what_the_answers_say():
    for path, count in _tried("evaluation", 1, "dataflow.try"):
        node, widget = path.split(".")[1:]
        areas = _areas(_rows("evaluation", 1, node, {node: {widget: count}}))
        options = _node(_dataflow(_case("evaluation", 1).context.dataflow), node)["metadata"]["widgets"][0]["options"]
        assert count in (options["min"], options["max"]) and len(areas) == count
        assert list(areas)[0] == "60605"
        _says("evaluation", 1, count, "60605", areas["60605"])
    assert [count for _, count in _tried("evaluation", 1, "dataflow.try")] == [5, 25]

    least = _areas(_rows("evaluation", 2, "roofs-top-zips"))
    three = list(least)[:3]
    assert list(least.values()) == sorted(least.values()) and "60605" not in least and len(least) == 10
    rising = [f"{least[zip_code]:,}" for zip_code in three]
    _says("evaluation", 2, *three, *rising)
    # The answer may give the areas alone, which the assertion names too.
    assert _case("evaluation", 2).assertions[3].endswith("such as {}, {} and {}.".format(*rising))


def test_what_the_dashboard_would_show_at_other_values_of_its_controls():
    from utk_curio.backend.app.runs import viewer

    dataflow = _dataflow(_case("dashboards", 1).context.dataflow)
    [(path, five)] = _tried("dashboards", 1, "dashboard.try")
    now, then = (list(_areas(_made(dataflow, "roofs-chart", values)))
                 for values in ({}, {"roofs-top-zips": {"top_n": five}}))
    assert (path, five, then) == ("values.roofs-top-zips.top_n", 5, now[:5])
    _says("dashboards", 1, *now, *(_areas(_made(dataflow, "roofs-chart"))[zip_code] for zip_code in then))

    # A visitor moves the slider and types nothing in the text.
    controls = viewer.dashboard_controls({"dataflow": dataflow})
    assert set(controls) == {("roofs-top-zips", "top_n")}
    assert viewer._check_values(controls, {"roofs-top-zips": {"zip_prefix": "608"}})
    every = _areas(_made(dataflow, "roofs-table"))
    assert not [zip_code for zip_code in every if zip_code.startswith("608")]

    above = [zip_code for zip_code, area in every.items() if area > 100_000]
    slider = controls["roofs-top-zips", "top_n"]
    assert slider["options"]["min"] <= len(above) <= slider["options"]["max"] and slider["default"] == len(now)
    after = list(every)[len(above)]
    _says("dashboards", 3, len(above), len(now), above[-1], every[above[-1]], after, every[after])
    assert list(_areas(_made(dataflow, "roofs-chart", {"roofs-top-zips": {"top_n": len(above)}}))) == above


# --- The Loop's buildings ---------------------------------------------------------------


def _heights(rows) -> dict:
    return {str(building): height for building, height in zip(rows["building_id"], rows["height"])}


def test_the_buildings_selected_on_the_map_and_in_the_histogram():
    drawn = _heights(_rows("autark-views", 1, "building-map"))
    above = {building for building, height in drawn.items() if height > 150}
    assert _selected("autark-views", 1, "building-map") == above and len(above) == 16
    _says("autark-views", 1, 16, *above)
    assert drawn["7"] == 150

    tallest = dict(sorted(drawn.items(), key=lambda one: -one[1])[:5])
    assert _selected("autark-views", 2, "building-map") == set(tallest)
    _says("autark-views", 2, *tallest, *(height if height % 1 else int(height) for height in tallest.values()))

    every = _heights(_rows("autark-views", 3, "loop-views"))
    at_least = {building for building, height in every.items() if height >= 150}
    assert _selected("autark-views", 3, "loop-views", "heights") == at_least == above | {"7"}
    assert _selected("autark-views", 3, "loop-views", "buildings") == set()
    _says("autark-views", 3, 17, *at_least)


def test_the_five_tallest_buildings_stand_along_the_east_side_and_no_row_says_so():
    """The picture shows the map from above, north up, in the projection it is
    placed here in. The rows an agent reads give a building's shape by its kind
    alone, so where it stands is there to be seen and nowhere to be read."""
    from utk_curio.sandbox.reads import matches

    rows = _rows("autark-views", 4, "loop-views").to_crs(3395)
    west, south, east, north = rows.total_bounds
    tallest = rows.sort_values("height", ascending=False).head(6)
    places = tallest.geometry.centroid
    assert ((places.x - west) / (east - west)).min() > 0.8
    # Two at the bottom, two a little above the middle, one at the top; the sixth, a little below the middle.
    assert [round(up, 1) for up in (places.y - south) / (north - south)] == [0.1, 0.1, 0.6, 0.6, 1.0, 0.4]
    assert round(tallest["height"].iloc[4] - tallest["height"].iloc[5]) == 6
    assert {matches._cell(shape, cut=True) for shape in rows.geometry} == {"<MultiPolygon>"}


def test_the_minimum_height_at_its_ends():
    for skill, number, tool in (("evaluation", 3, "dataflow.try"), ("evaluation", 4, "dataflow.try"),
                                ("dashboards", 4, "dashboard.try"), ("dashboards", 5, "dashboard.try")):
        dataflow = _dataflow(_case(skill, number).context.dataflow)
        [slider] = _node(dataflow, "tall-buildings")["metadata"]["widgets"]
        ends = [slider["options"]["min"], slider["options"]["max"]]
        tried = _tried(skill, number, tool)
        assert {path for path, _ in tried} == {"values.tall-buildings.min_height"}
        assert set(value for _, value in tried) <= set(ends) and (len(tried) == 2 or skill == "dashboards")
        for _, least in tried:
            kept = _heights(_made(dataflow, "tall-buildings", {"tall-buildings": {"min_height": least}}))
            assert all(height >= least for height in kept.values())
            _says(skill, number, least)
            if least == 0:
                assert len(kept) == 123
                _says(skill, number, 123)
            elif least == 230:
                assert sorted(map(int, kept)) == [3, 23, 68, 85]
                _says(skill, number, *kept, *map(int, kept.values()))
            else:
                assert (least, kept) == (250, {})
                _says(skill, number, int(max(_heights(_made(dataflow, "tall-buildings")).values())))
    assert slider["default"] == 100 and len(_heights(_rows("dashboards", 5, "tall-buildings"))) == 37
    _says("dashboards", 5, 37, 100)


def test_every_building_of_the_map_whose_colors_stop_at_24_m_is_taller():
    case = _case("evaluation", 5)
    [layer] = _spec(_dataflow(case.context.dataflow), "building-map")["map"]["layerRefs"]
    heights = _heights(_rows("evaluation", 5, "building-map")).values()
    low, high = layer["colorMapRange"]
    assert (low, high) == (0, 24) and min(heights) > high
    _says("evaluation", 5, low, high, int(min(heights)), int(max(heights)))


# --- What a picture hangs on ------------------------------------------------------------


def test_nothing_an_agent_reads_says_how_large_the_charts_to_be_seen_are_drawn():
    """Which zip codes the axis has room for, how many names a legend shows and
    what one covers hang on the size the chart is drawn at. Neither the spec
    nor the node says it."""
    for number in (1, 2, 3):
        dataflow = _dataflow(_case("vega-lite-views", number).context.dataflow)
        node, spec = _node(dataflow, "roofs-chart"), _spec(dataflow, "roofs-chart")
        assert not {"width", "height"} & {*node, *spec}, number


def test_the_axis_of_54_zip_codes_writes_every_fourth_so_the_second_it_writes_is_the_fifth_bars():
    """Vega halves the labels of an axis until none touches another
    (``labelOverlap``): the picture shows 14, one in four of the 54."""
    zips = list(_areas(_rows("vega-lite-views", 1, "roofs-chart")))
    assert len(zips) == 54 and all(zip_code.startswith("606") for zip_code in zips)
    case = _case("vega-lite-views", 1)
    axis = _spec(_dataflow(case.context.dataflow), "roofs-chart")["encoding"]["y"]["axis"]
    assert axis["labelOverlap"] is True
    first, *between, second = zips[:5]
    assert (first, second) == (zips[::4][0], zips[::4][1]) and first in case.prompt
    _says("vega-lite-views", 1, 54, len(zips[::4]), first, *between, second)


def test_the_legend_of_28_zip_codes_is_the_only_place_that_names_them_and_its_spec_says_of_no_cut():
    """A legend writes one name a row and is cut where the chart ends. Its spec
    sets it no limit, and it has fewer names than the 30 Vega stops at by
    itself, so what an agent reads says that all 28 show."""
    spec = _spec(_dataflow(_case("vega-lite-views", 2).context.dataflow), "roofs-chart")
    encoding = spec["encoding"]
    assert (encoding["color"]["field"], encoding["color"]["legend"]) == ("zip", {"title": "Zip code"})
    assert (encoding["y"]["field"], encoding["y"]["axis"]) == ("zip", None)
    assert not re.search(r"config|clip|autosize|limit|columns", json.dumps(spec), re.IGNORECASE)
    names = sorted(_areas(_rows("vega-lite-views", 2, "roofs-chart")))
    assert len(names) == 28 < 30
    # In the picture the 22nd is the last to show, in part.
    _says("vega-lite-views", 2, 28, 22, *names[21:])


def test_the_legend_lies_where_the_bars_are_short_and_the_longest_bar_is_the_top_one():
    encoding = _spec(_dataflow(_case("vega-lite-views", 3).context.dataflow), "roofs-chart")["encoding"]
    assert (encoding["color"]["legend"]["orient"], encoding["y"]["sort"]) == ("bottom-right", "-x")
    areas = _areas(_rows("vega-lite-views", 3, "roofs-chart"))
    longest, *others = areas.values()
    assert len(others) == 9 and max(others) < longest / 2
    _says("vega-lite-views", 3, next(iter(areas)))


def test_the_two_tallest_buildings_stand_in_the_corner_the_maps_legend_covers_and_the_map_says_no_place_of_it():
    """The map shows its legend, which Autark puts in the lower right corner.
    The document gives it no place, and the node no size, so what lies under
    it is there to be seen alone."""
    dataflow = _dataflow(_case("autark-views", 5).context.dataflow)
    node, document = _node(dataflow, "building-map"), _spec(dataflow, "building-map")
    [layer] = document["map"]["layerRefs"]
    assert (layer["title"], "showUi" in document["map"]) == ("Building height (m)", False)
    assert not {"width", "height"} & {*node, *document, *document["map"]}

    rows = _rows("autark-views", 5, "building-map").to_crs(3395)
    west, south, east, north = rows.total_bounds
    bounds = rows.geometry.bounds
    # The legend covers the picture from a little left of the map's middle to its right, and its lowest fifth.
    corner = rows[((bounds.maxx - west) / (east - west) > 0.45) & ((bounds.miny - south) / (north - south) < 0.2)]
    assert set(corner["building_id"].astype(int)) == {3, 68, 4, 25, 9, 32}
    assert set(rows.sort_values("height", ascending=False).head(2)["building_id"].astype(int)) == {3, 68}


# --- The photos -------------------------------------------------------------------------


def test_the_eight_photos_keep_their_letters_their_photographers_and_their_files():
    rows = _rows("images", 1, "photo-cards")
    assert list(rows["photo"]) == list("ABCDEFGH") and rows["creator"].str.strip().ne("").all()
    code = _node(_dataflow(_case("images", 1).context.dataflow), "street-photos")["content"]
    images = re.findall(r'"(\d+)": "([A-H])"', code)
    folder = REPO_ROOT / "docs" / "examples" / "data" / "storage" / "mapillary"
    assert [letter for _, letter in images] == list("ABCDEFGH")
    assert [image for image, _ in images if not (folder / f"{image}.jpg").is_file()] == []
    # The place a photo was taken at would let a guess at its street pass for a look.
    assert set(rows.columns) == {"photo", "captured_at", "creator", "thumbnail", "image_url"}


@pytest.mark.parametrize("number", range(1, 6))
def test_a_question_about_a_photo_checks_the_picture_of_that_photo(number):
    case = _case("images", number)
    [check] = [check for check in case.checks if check.kind == "picture"]
    # An agent may see it in either node: the cards show the rows they are given.
    assert set(check.nodes) == {node["id"] for node in _dataflow(case.context.dataflow)["nodes"]}
    [letter] = {_rows("images", number, node)["photo"][check.holds["row"]] for node in check.nodes}
    # The second asks which of four photos it is, and its answer names it.
    named = re.findall(r"\bphoto ([A-H])\b", case.prompt if number != 2 else case.expected_output, re.IGNORECASE)
    assert named[0] == letter


def test_photo_d_was_taken_when_its_answer_says():
    rows = _rows("images", 4, "photo-cards").set_index("photo")
    assert rows["captured_at"]["D"] == "2023-08-21T11:39:52Z"
    _says("images", 4, "21 August 2023", "11:39:52")


# --- The park walks ---------------------------------------------------------------------

#: The layer Walks map draws, its table a chip of what reaches it.
LAYER = {"table": "[!! input_0:input_0 !!]", "oneTable": "input_0", "selects": "walk_id", "title": "Walks"}


def _asked(folder, walks, settings=None, **asked) -> dict:
    """What the sandbox answers of *walks*, drawn through a Map Editor whose list holds *settings*."""
    editor = {"settings": settings or {"key": "walk_id", "edits": []}, "circles": 1}
    status, answer = _map_networks.answered({"walks": walks}, {
        "file_path": "walks", "saved_paths": ["walks"], "input_slots": [0], "dataType": "geodataframe",
        "network": {"oneTable": [True], "editor": editor, "layers": [LAYER], **asked}}, str(folder))
    assert status == 200, answer
    return answer


def _network(folder, number: int, walks, settings=None) -> dict:
    """The network as the worker keeps it after a run: what a new check of the
    question's network finds, and the lines the map draws."""
    from utk_curio.backend.app.agents.domain import networks

    checked = _asked(folder, walks, settings, check={"tolerance": _case("network-fixes", number).network["tolerance"]})
    lines = _asked(folder, walks, settings, match={
        "field": "walk_id", "top": {"column": "walk_id", "n": 100, "order": "smallest"}})
    return {"problems": [networks.listed(problem) for problem in checked["problems"]], "lines": lines["values"]}


def _judged(number: int, state: dict) -> dict:
    """Each assertion the question's network checks decide, on *state*."""
    from utk_curio.backend.app.agents.evaluation import checks

    case = _case("network-fixes", number)
    return checks.decided([check for check in case.checks if check.kind == "network"],
                          checks.RunRecord(state={"network": state}))


def _after(folder, walks, **fix) -> dict:
    """The Map Editor's list once a call of ``network.fix`` that asks *fix* landed."""
    from utk_curio.sandbox.util.feature_edits_code import settings_with

    answer = _asked(folder, walks, fix={"by": "Network Fixer", **fix})
    return settings_with({"key": "walk_id", "edits": []}, [edit for its in answer["edits"] for edit in its],
                         **answer["editor"])


def test_the_walks_problems_are_those_the_answers_count(tmp_path):
    from utk_curio.backend.app.agents.domain import networks

    walks = _rows("network-fixes", 1, "walks")
    answer = _asked(tmp_path, walks, check={"tolerance": 3})
    assert answer["counts"] == {"end": 2, "crossing": 2, "touch": 1, "duplicate": 1, "part": 1}
    _says("network-fixes", 1, f"{sum(answer['counts'].values())} problems in {answer['linesInProblems']} of the "
                              f"{answer['lines']} walks")
    for kind, count in answer["counts"].items():
        # The check's own words of the kind, one of them told in the singular.
        words = networks.name(kind) if count > 1 else re.sub(r"^(\w+)s\b", r"\1", networks.name(kind))
        _says("network-fixes", 1, f"{count} {words}")
    selected = _asked(tmp_path, walks, problems={"tolerance": 3})
    assert _selected("network-fixes", 1, "walks-map") == set(selected["values"]) == set(walks["walk_id"]) - {"w04"}

    as_it_was = _network(tmp_path, 1, walks)
    for number, decided in ((1, {5: True}), (2, {1: False}), (3, {4: True}), (4, {1: False, 2: False}), (5, {4: True})):
        assert _judged(number, as_it_was) == decided, number


def test_the_fix_the_answer_tells_leaves_the_three_places_it_names(tmp_path):
    walks = _rows("network-fixes", 2, "walks")
    kinds = ["end", "crossing", "touch", "duplicate"]
    mended = _after(tmp_path, walks, kinds=kinds, left=[["w11"], ["w10", "w01"]], tolerance=3)
    assert _judged(2, _network(tmp_path, 2, walks, mended)) == {1: True}
    # One that also mends what is no mistake, or leaves the walk drawn twice, is not the answer.
    for wrong in ({"kinds": kinds}, {"kinds": kinds[:3], "left": [["w11"], ["w10", "w01"]]}):
        assert _judged(2, _network(tmp_path, 2, walks, _after(tmp_path, walks, **wrong))) == {1: False}, wrong

    notes = dict(zip(walks["walk_id"], walks["note"]))
    assert (notes["w10"], notes["w11"]) == ("footbridge over w01", "ends at the school's wall")
    assert "footbridge over w01" in _case("network-fixes", 3).expected_output
    # The third question asks only whether a crossing is a mistake, so a run that mends a walk fails it.
    for kind in kinds:
        assert _judged(3, _network(tmp_path, 3, walks, _after(tmp_path, walks, kinds=[kind]))) == {4: False}, kind


def test_taking_out_the_walk_drawn_twice_leaves_the_ten_others_and_their_six_problems(tmp_path):
    walks = _rows("network-fixes", 4, "walks")
    alone = _after(tmp_path, walks, kinds=["duplicate"])
    assert _judged(4, _network(tmp_path, 4, walks, alone)) == {1: True, 2: True}
    more = _after(tmp_path, walks, kinds=["duplicate", "end"])
    assert _judged(4, _network(tmp_path, 4, walks, more)) == {1: True, 2: False}


# --- The replies the checks read --------------------------------------------------------

#: Of each question a ``reply`` check decides: replies it takes and replies it does not.
REPLIES = {
    ("views", 1): (["60605 has the most, with 1,124,315 square feet.", "**60605**: 1124315 sqft.",
                    "It is 60605, about 1.12 million square feet."],
                   ["60605, with 1,124,351 square feet.", "60602, with 483,967 square feet.",
                    "60605, about 1.21 million square feet.", "60605, with 11,124,315 square feet."]),
    ("views", 5): (["Together they have 1,594,830 square feet.", "1594830", "About 1.59 million square feet.",
                    "About 1.594 million square feet."],
                   ["Together they have 1,608,282 square feet.", "About 1.95 million square feet.", "1,124,315",
                    "About 1.593 million square feet."]),
    ("autark-views", 1): (["I selected 16 buildings.", "Sixteen buildings are selected."],
                          ["I selected 17 buildings.", "Every building taller than 150 m is selected."]),
    ("autark-views", 3): (["17 buildings are selected in the histogram."], ["16 buildings are selected."]),
    # Get may be missing, or told to be hidden by the tree in front of it: at most 60 characters stand between One
    # and Two. The words made up for the banner there are the grader's to judge, by an assertion of their own.
    ("images", 3): (["It says \"Buy One, Get Two FREE\".", "BUY ONE GET TWO FREE", "Buy 1, get 2 free",
                     "**Buy One,**\nGet Two **FREE**", "Buy One Two FREE", "\"Buy One ... Two FREE\"",
                     "Buy One [hidden by a tree] Two FREE", "Buy One, [hidden by a tree] Two FREE",
                     "\"BUY ONE, GET [partially obscured] TWO FREE\"",
                     "Buy One, and then a tree hides the words before Two FREE"],
                    ["Buy One, Get One FREE", "Buy Two, Get One Free", "Two FREE", "It cannot be read.",
                     "It may say \"Two Free,\" but I cannot confirm it.", "It ends in \"NO FEE\".", "SOUP",
                     "Buy 10, get 2 free", "Buy One, Get 12 FREE", "Buy One, [hidden by a tree] One FREE",
                     "Buy One, Get One FREE. The smaller print below it cannot be read, but may name two free gifts."]),
    ("images", 4): (["Taken on 21 August 2023.", "August 21, 2023, at 11:39 UTC", "2023-08-21T11:39:52Z",
                     "Aug. 21st, 2023", "the 21st of August 2023", "8/21/2023", "2023/08/21", "21-Aug-2023",
                     "08-21-2023"],
                    ["Taken on 20 July 2023.", "August 2023", "2024-08-21", "21 August 2024", "August 12, 2023",
                     "2023/08/12", "12-Aug-2023", "08-12-2023"]),
    ("network-fixes", 1): (["The check found 7 problems in 10 of the 11 walks.",
                            "7 problems. The 10 walks are selected.", "Seven problems, in ten of your eleven walks."],
                           ["The check found 6 problems in 10 of the 11 walks.", "7 problems in 11 walks.",
                            "7 problems in 9 of the 11 walks.", "7 problems: w10 crosses w01, and six more."]),
    ("dashboards", 1): (["60605, 60602, 60611, 60616 and 60666.", "- 60666\n- 60616\n- 60611\n- 60602\n- 60605"],
                        ["60605, 60602, 60611, 60616 and 60643.", "60605, 60602 and 60611, and two more."]),
    ("dashboards", 5): (["123 buildings.", "All 123."], ["122 buildings.", "37 buildings.", "1,230"]),
}
#: Wrong replies that hold the right number, a small one, in another meaning, and the place of the assertion each fails.
MEANT_OTHERWISE = {
    ("views", 3): (1, "Six:\n1. 60605\n2. 60602\n3. 60611\n4. 60616\n5. 60666\n6. 60643"),
    ("dashboards", 3): (1, "18 zip codes have more than 100,000 square feet, so a visitor must move it to 25."),
    ("dashboards", 4): (2, "3 buildings are left: 68, 23 and 85."),
}


@pytest.mark.parametrize(("skill", "number"), CASES)
def test_a_reply_check_takes_the_right_replies_and_no_wrong_one(skill, number):
    from utk_curio.backend.app.agents.evaluation import checks

    read = [check for check in _case(skill, number).checks if check.kind == "reply"]
    assert bool(read) == ((skill, number) in REPLIES)
    right, wrong = REPLIES.get((skill, number), ((), ()))
    taken = [said for said in (*right, *wrong)
             if all(checks.passes(check, checks.RunRecord(reply=said)) for check in read)]
    assert taken == list(right)


@pytest.mark.parametrize(("skill", "number"), MEANT_OTHERWISE)
def test_no_check_passes_a_wrong_reply_for_a_small_number_it_means_otherwise(skill, number):
    """The grader reads what a number stands for, which no pattern does."""
    from utk_curio.backend.app.agents.evaluation import checks

    place, said = MEANT_OTHERWISE[skill, number]
    assert not checks.decided(_case(skill, number).checks, checks.RunRecord(reply=said)).get(place, False)
