"""``49-x-weather-heavy-rain.json``: x-weather on 160 runs of a weather model.

The first tests read the file. Loading alone knows the variables, the schemes,
the place and the dates: no other node names one, in its code or its settings,
and each menu opens on a choice that is right for any runs. The two maps are
one box twice, but for the scheme its menu opens on. The maps share one lens.

The others run the dataflow's Python nodes as the sandbox runs them, in the
order of its edges, on the runs Curio ships:

- against the numbers printed in the paper's Figure 5, its bars and the table
  beside its lines (the package's own tests hold it to what the paper's code
  returned, ``test_ensembles_package.py``);
- every number the walkthrough gives;
- on another ensemble, made up in another part of the world and as rough as a
  real one, put in the three loading nodes with every other node as it is.

The charts and the maps are the browser's (``test_x_weather_e2e.py``).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
EXAMPLE = REPO / "docs" / "examples" / "49-x-weather-heavy-rain.json"
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
NODES = {node["id"]: node for node in FLOW["nodes"]}
#: The nodes that load: what to load, the runs and the place.
LOADING = ("two-variables", "runs-2011", "region-and-borders")
CHARTS = [name for name, node in NODES.items() if node["type"] == "curio.builtin/vis-vega"]
MAPS = ("map-1", "map-2")
#: The modules of the packages whose nodes it has.
MODULES = {"curio.ensembles": "ensembles", "curio.rasterization": "scout_rasters"}
STORM = 51


def _wired() -> dict[str, list[str]]:
    """The nodes that feed each node, in the order of its circles."""
    found: dict[str, dict[int, str]] = {}
    for edge in FLOW["edges"]:
        if edge.get("type") != "Interaction":
            slot = 0 if edge["targetHandle"] == "in" else int(edge["targetHandle"].split("_")[1])
            found.setdefault(edge["target"], {})[slot] = edge["source"]
    return {node: [sources[slot] for slot in sorted(sources)] for node, sources in found.items()}


WIRED = _wired()


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def test_only_a_loading_node_names_a_variable_a_scheme_a_place_or_a_time():
    """The note says what the example asks, and no other node names one, in its words, its code or its settings."""
    named = re.compile(
        r"rain|k-index|\bmm\b|°|wsm6|kessler|goddard|ferrier|bmj|grell|kain|mm5|noah|dudhia|mrf|mynn|microphysics|cumulus|(surface|boundary) layer"
        r"|\brio\b|friburgo|janeiro|\b20[0-9][0-9]\b|-4[0-9]\.|x-weather|ibge|data\.[a-z]+\.", re.IGNORECASE)
    for name, node in NODES.items():
        said = json.dumps([node["content"], node["title"], node["goal"], node["metadata"]])
        assert bool(named.search(said)) == (name in LOADING or node["type"].endswith("/note")), (name, named.search(said))


def test_the_two_maps_are_one_box_twice_but_for_the_scheme_they_open_on():
    boxes = [{node.removeprefix(f"{which}-"): NODES[node] for node in scenario["nodes"]} for which, scenario in zip(MAPS, FLOW["scenarios"])]
    assert list(boxes[0]) == list(boxes[1]) == ["scheme", "runs", "lens"]
    same = ("type", "title", "goal", "content", "metadata")
    for step in ("runs", "lens"):
        assert [{key: box[step][key] for key in same} for box in boxes][0] == {key: boxes[1][step][key] for key in same}
    (first,), (second,) = [box["scheme"]["metadata"]["widgets"] for box in boxes]
    assert (first["default"], second["default"]) == ("the first", "the second") and {**first, "default": "the second"} == second
    assert boxes[0]["scheme"]["content"] == boxes[1]["scheme"]["content"]


def test_the_three_maps_share_one_lens_that_starts_at_the_region():
    """In it, and nowhere else, each shows the second variable over a plain sheet. The tick leaves it out."""
    for hidden in (True, False):
        maps = json.loads(resolved("three-maps", {("three-maps", "hidden"): hidden}, [None] * len(WIRED["three-maps"]), "json", "autk-grammar"))["map"]
        assert [(one["id"], one["lens"]) for one in maps] == [
            ("map-1", {"dataRef": "area", "isSkip": hidden}), ("map-2", "map-1"), ("map-1-less-map-2", "map-1")]
        inside = [[ref["dataRef"] for ref in one["layerRefs"] if ref.get("isLens")] for one in maps]
        assert inside == [["sheet", f"input_{slot}"] for slot in (3, 4, 5)]
        assert [WIRED["three-maps"][slot] for slot in (3, 4, 5)] == ["map-1-lens", "map-2-lens", "lens-difference"]


def test_the_nodes_of_ensembles_have_no_widget_that_does_nothing():
    """Their settings come from other nodes, so they keep none of their own."""
    for name, node in NODES.items():
        if node["type"].startswith("curio.ensembles/"):
            assert "widgets" not in node["metadata"] and "[!!" not in node["content"], name


def test_no_pinned_node_is_fed_the_runs():
    """What a tile draws or a menu lists travels with the dashboard's page, which holds at most 25 MB. The runs weigh 30."""
    pinned = [name for name, node in NODES.items() if node.get("dashboardPinned")]
    assert len(pinned) == 12 and set(CHARTS) < set(pinned)
    assert [name for name in pinned if "runs-2011" in WIRED.get(name, [])] == []


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

class Run:
    """The dataflow's Python nodes, each run once for each code and input it is given."""

    def __init__(self, folder: Path):
        from utk_curio.sandbox.util.catalog_helpers import install_catalog_helpers
        from utk_curio.sandbox.util.feature_edits import edit_features

        manifests = {name["datasetId"]: json.loads((REPO / "datasets" / name["dirName"] / "manifest.json").read_text(encoding="utf-8")) for name in FLOW["datasets"]}
        self.kept, self.held = {}, []
        self.names: dict = {"curio_edit_features": edit_features}
        install_catalog_helpers(
            self.names, data_path=lambda name: str(REPO / "datasets" / f"{name}@1" / manifests[name]["dataFile"]),
            formats={name: {"format": manifest["format"]} for name, manifest in manifests.items()},
            collections=None, media_dir=None, models=None, output_dir=str(folder),
        )

    def of(self, node_id: str, settings: dict | None = None, given: dict | None = None):
        """What *node_id* hands on. *settings* sets widgets, by ``(node, widget)``, and *given* what a node hands on in place of its own."""
        return self._made(node_id, settings or {}, given or {})[1]

    def _made(self, node_id, settings, given):
        from utk_curio.sandbox.util.input_names import call_as_node

        if node_id in given:
            self.held.append(given[node_id])  # so its id stays its own
            return f"given {node_id} {id(given[node_id])}", given[node_id]
        above = [self._made(source, settings, given) for source in WIRED.get(node_id, [])]
        values = [value for _, value in above]
        code = resolved(node_id, settings, values)
        key = hashlib.sha256(json.dumps([node_id, code, [one for one, _ in above]]).encode("utf-8")).hexdigest()
        if key not in self.kept:
            self.kept[key] = call_as_node(textwrap.indent(code, "    "), dict(self.names), values[0] if len(values) == 1 else values, list(range(len(values))))
        return key, self.kept[key]


def resolved(node_id: str, settings: dict, values: list, language: str = "python", grammar: str | None = None) -> str:
    """The code of a node as a run writes it. A menu's pick has to be in the list that the node above hands on, as in a run."""
    from utk_curio.backend.app.execution.code_references import choices_from, resolve_references

    node = NODES[node_id]
    held = node["metadata"].get("widgets", [])
    assert {name for of, name in settings if of == node_id} <= {widget["name"] for widget in held}, (node_id, settings)
    widgets = [{**widget, "value": settings.get((node_id, widget["name"]), widget["default"])} for widget in held]
    listed = {address[0] for widget in widgets if (address := choices_from(widget))}
    inputs = [{"slot": slot, **({"dataType": "dict", "value": value} if slot in listed else {})} for slot, value in enumerate(values)]
    code, problems = resolve_references(node["content"], widgets, language, inputs=inputs, grammar=grammar)
    assert not problems, (node_id, problems)
    return code


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    folder = tmp_path_factory.mktemp("x-weather")
    staged = stage_package_modules([{"root": str(REPO / "packages" / f"{package}@1" / "sources"), "names": [module]} for package, module in MODULES.items()], str(folder))
    with importable(str(folder / staged["root"]), staged["names"]):
        yield Run(folder)


@pytest.fixture(scope="module")
def walkthrough() -> str:
    """The walkthrough's words, each run of white space one space."""
    return " ".join(EXAMPLE.with_suffix(".md").read_text(encoding="utf-8").split())


def _set(**values) -> dict:
    """Widgets of *Settings*."""
    return {("measure-settings", name): value for name, value in values.items()}


def _at(table, hour=STORM, **where):
    """The rows of a table at a time, and with those values."""
    rows = table[table["hour"] == hour]
    for column, value in where.items():
        rows = rows[rows[column] == value]
    return rows


def _in_the_region(run, raster):
    """The values of a raster's first band in the cells whose middles lie in the region, where the lens opens."""
    from rasterio.features import geometry_mask

    area = run.of("drawn-region")["area"].to_crs(raster.crs)
    return raster.read(1)[geometry_mask(area.geometry, raster.shape, raster.transform, invert=True)]


def _by_scheme(run, column="value", hour=STORM, **how) -> dict:
    rows = _at(run.of("by-scheme", **how), hour)
    return dict(zip(rows["group"], rows[column]))


# ---------------------------------------------------------------------------
# Against the paper
# ---------------------------------------------------------------------------

#: The labels on the bars of Figure 5, by hours after the start, for WSM6 and for Kessler: a bar with no label has 0.0.
BARS = {
    48: ([93.8, 4.0, 1.4, 0.4, 0.2, 0.1, 0.0], [85.0, 6.8, 3.0, 1.8, 1.3, 0.8, 1.3]),
    51: ([98.9, 0.9, 0.1, 0.0, 0.0, 0.0, 0.0], [87.4, 4.9, 1.3, 0.8, 0.8, 0.8, 4.1]),
    54: ([99.7, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0], [89.5, 3.9, 1.4, 1.0, 0.9, 0.7, 2.6]),
}
#: The table beside its lines at 51 hours, over the whole grid: the 90% quantile and the lower and the upper end of its band.
LINES = {"WSM6": (0.3, 0.0, 2.8), "Kessler": (6.2, 0.0, 23.3), "Goddard": (0.1, 0.0, 0.7), "Eta (Ferrier)": (0.0, 0.0, 0.1), "All": (1.0, 0.0, 9.2)}


def test_it_opens_on_the_bars_of_figure_5(run):
    """Its 42 numbers of one decimal, 32 of them printed, in the region the example opens on."""
    intervals = run.of("by-interval")
    for hour, printed in BARS.items():
        for scheme, shares in zip(("WSM6", "Kessler"), printed):
            rows = _at(intervals, hour, group=scheme).sort_values("from", na_position="first")
            assert rows["interval"].tolist() == ["under 5", "5 to 10", "10 to 15", "15 to 20", "20 to 25", "25 to 30", "30 or more"]
            assert rows["share"].tolist() == pytest.approx(shares, abs=0.0501), (hour, scheme)


def test_the_whole_grid_gives_the_lines_of_figure_5(run):
    """With no region, as after a removal in the Map Editor. The paper prints 0.3 for a value of 0.35."""
    region = run.of("drawn-region")
    given = {"drawn-region": {**region, "area": region["area"].iloc[:0]}}
    how = {"settings": _set(shows="90% quantile"), "given": given}
    found = zip(*(_by_scheme(run, column, **how).items() for column in ("value", "low", "high")))
    assert {scheme: value for (scheme, value), _, _ in found}.keys() == LINES.keys()
    for scheme, printed in LINES.items():
        assert [_by_scheme(run, column, **how)[scheme] for column in ("value", "low", "high")] == pytest.approx(printed, abs=0.0501), scheme


# ---------------------------------------------------------------------------
# What the walkthrough says
# ---------------------------------------------------------------------------

def test_the_answer_is_the_one_the_walkthrough_gives(run, walkthrough):
    shares, reached = _by_scheme(run), _by_scheme(run, "runs_reached")
    assert {scheme: round(share, 1) for scheme, share in shares.items()} == {"WSM6": 0.2, "Kessler": 7.7, "Goddard": 0, "Eta (Ferrier)": 0, "All": 2.0}
    assert reached == {"WSM6": 4, "Kessler": 17, "Goddard": 0, "Eta (Ferrier)": 0, "All": 21}
    assert "With **Kessler**, 17 of 40 runs have 10 mm of rain in 3 hours somewhere in the region at 1:00, and 7.7% of all their cells do. With **WSM6** it is 4 runs and 0.2%." in walkthrough


def test_the_maps_show_what_the_walkthrough_says(run, walkthrough):
    import numpy as np

    clear = []
    for which in MAPS:
        raster = run.of(f"{which}-runs")
        share, runs = raster.read()
        assert (raster.width, raster.height, set(np.unique(runs))) == (96, 57, {40})
        clear.append((round(100 * float((share == 0).mean())), float(share.max())))
    assert clear == [(91, 10), (9, 30)]
    assert "91% of them for WSM6, and 9% for Kessler, where the share goes up to 30%" in walkthrough
    difference = run.of("map-difference").read(1)
    assert (difference == run.of("map-1-runs").read(1) - run.of("map-2-runs").read(1)).all()
    # The scale of maps 1 and 2 ends where the highest share does.
    (scale,) = [widget["default"] for widget in NODES["three-maps"]["metadata"]["widgets"] if widget["name"] == "scale"]
    assert scale == [0, 30] and "so the scale of maps 1 and 2 ends at 30, the highest share at 1:00" in walkthrough
    # At another hour some cells lie past it, which the scale's label says.
    later = run.of("map-1-runs", settings={("chosen-time", "time"): "2011-01-12 16:00"}).read(1)
    assert (round(100 * float((later > 30.01).mean()), 1), float(later.max())) == (3.5, 60)
    assert "At 16:00 on 12 January those are 3.5% of WSM6's cells, and the highest has 60%." in walkthrough


def test_the_schemes_are_highest_when_the_walkthrough_says(run, walkthrough):
    groups = run.of("by-scheme")
    highest = {scheme: rows.loc[rows["value"].idxmax()] for scheme, rows in groups.groupby("group")}
    said = {scheme: (f"{highest[scheme]['time']:%d %b %H:%M}", round(highest[scheme]["value"], 1)) for scheme in ("Kessler", "WSM6")}
    assert said == {"Kessler": ("11 Jan 22:00", 8.2), "WSM6": ("12 Jan 16:00", 8.6)}
    assert "highest at 22:00 on 11 January, at 8.2%, and WSM6's only at 16:00 the next day, at 8.6%" in walkthrough


def test_other_processes_find_the_schemes_the_walkthrough_names(run, walkthrough):
    layer = _by_scheme(run, "runs_reached", settings=_set(process="Planetary Boundary Layer"))
    assert layer == {"MRF": 1, "MYNN3": 20, "All": 21} and "With MYNN3, 20 of 80 runs reach 10 mm somewhere, and with MRF 1 of 80." in walkthrough
    cumulus = _by_scheme(run, settings=_set(process="Cumulus Convection"))
    assert max(cumulus, key=cumulus.get) == "BMJ" and round(cumulus["BMJ"], 1) == 8.3 and "BMJ has the most: 8.3% of the cells" in walkthrough


def test_kesslers_rain_is_one_mix_of_schemes(run, walkthrough):
    """Four of its runs hold most of its cells, and they differ in the schemes of two processes alone."""
    kessler = _at(run.of("by-run"), group="Kessler").sort_values("value", ascending=False)
    assert round(100 * kessler["value"].head(4).sum() / kessler["value"].sum()) == 85
    table = run.of("runs-2011")["runs"].set_index("run").loc[kessler["run"].head(4)]
    assert table[["Cumulus Convection", "Planetary Boundary Layer"]].drop_duplicates().values.tolist() == [["BMJ", "MYNN3"]]
    assert sorted(map(tuple, table[["Surface Layer", "Land Surface"]].values)) == [("MM5", "Dudhia"), ("MM5", "Noah MP"), ("MM5 Old", "Dudhia"), ("MM5 Old", "Noah MP")]
    assert "Four of its 40 runs hold 85% of its cells with 10 mm." in walkthrough


def test_few_runs_see_much_rain(run, walkthrough):
    much = _at(run.of("by-run", settings=_set(limit="30 mm")))
    about = much.loc[much["reached"].astype(bool), "about"]
    assert [len(about), *(int(about.str.contains(scheme).sum()) for scheme in ("Kessler", "MYNN3", "BMJ"))] == [5, 5, 5, 4]
    assert "in 5 of the 160 runs. All have Kessler and MYNN3, and four of them BMJ." in walkthrough


def test_the_lens_shows_the_k_index_the_walkthrough_gives(run, walkthrough):
    """In every cell, with no value where the ground is too high. The walkthrough's numbers are those of the region, where the lens opens."""
    import numpy as np

    swapped = {("two-variables", "first"): "K-index", ("two-variables", "second"): "Rain"}
    shares = {scheme: round(share) for scheme, share in _by_scheme(run, settings=swapped).items()}
    assert shares == {"WSM6": 29, "Kessler": 94, "Goddard": 18, "Eta (Ferrier)": 13, "All": 38}
    assert "94% of the cells of Kessler's runs, and 13 to 29% of the other schemes'" in walkthrough
    lens = run.of("map-2-lens")
    here = _in_the_region(run, lens)
    assert (lens.shape, here.size, np.isfinite(here).sum(), np.nanmax(here)) == ((57, 96), 1120, 1061, 100)
    assert np.isfinite(lens.read(1)).sum() > 4 * 1061
    # With a condition, the lens counts the runs that reach the first variable's limit, which are fewer.
    given = run.of("map-2-lens", settings={**swapped, **_set(given=True)})
    assert given.descriptions[0].startswith("Rain: share that reaches 10 mm, of the runs whose condition reaches 35") and 0 < np.nanmin(given.read(2)[given.read(2) > 0]) < 40
    both = [float(np.nanmean(_in_the_region(run, run.of(f"{which}-lens", settings={**swapped, **_set(given=True)})))) for which in MAPS]
    assert [round(mean, 1) for mean in both] == [0.1, 8.2] and "In the region it is 8% on average for Kessler, and 0.1% for WSM6." in walkthrough


# ---------------------------------------------------------------------------
# The menus and the settings
# ---------------------------------------------------------------------------

def test_every_menu_opens_on_a_text_that_is_right_for_any_runs(run):
    """The first texts of each list, and those the example opens on are among them."""
    choices = run.of("menu-choices")
    lists = {"processes": 1, "limits": 2, "lens_limits": 2, "times": 1}
    assert {name: choices[name][:many] for name, many in lists.items()} == {
        "processes": ["the first"], "limits": ["the usual one", "my own"], "lens_limits": ["the usual one", "my own"], "times": ["the storm"]}
    fixed = {text for name, many in lists.items() for text in choices[name][:many]} | set(run.of("measure-settings")["schemes"][:2])
    menus = [widget for node in FLOW["nodes"] for widget in node["metadata"].get("widgets", []) if "choicesFrom" in widget.get("options", {})]
    assert len(menus) == 6 and {menu["default"] for menu in menus} == fixed - {"my own"}
    assert [len(choices[name]) for name in lists] == [1 + 5, 2 + 4, 2 + 5, 1 + 25]


def test_a_pick_that_the_other_variable_does_not_have_stops_and_says_so(run):
    with pytest.raises(AssertionError, match="Limit: .*10 mm.* is not in the list of input_0 now. Pick another."):
        run.of("measure-settings", settings={("two-variables", "first"): "K-index", **_set(limit="10 mm")})


@pytest.mark.parametrize("settings, says, cells_say", [
    ({}, "share of the runs that reach 10 mm", "share of the cells that reach 10 mm"),
    ({"limit": "my own", "own_limit": 0}, "share of the runs that reach 0 mm", "share of the cells that reach 0 mm"),
    ({"shows": "Mean"}, "mean of the runs", "mean of the cells"),
    ({"shows": "90% quantile", "spread": True}, "spread of the runs around their 90% quantile", "90% quantile of the cells"),
    # A share has no spread, so the tick does nothing for it.
    ({"spread": True}, "share of the runs that reach 10 mm", "share of the cells that reach 10 mm"),
])
def test_the_charts_and_the_maps_say_what_they_show(run, settings, says, cells_say):
    first = run.of("measure-settings", settings=_set(**settings))["first"]
    assert (first["says"], first["cells_say"]) == (says, cells_say)
    shown = run.of("by-run", settings=_set(**settings))
    assert shown["shown"].equals(shown["spread" if first["spread"] else "value"]) and shown["shown"].notna().all()
    assert _at(run.of("map-1-scheme", settings=_set(**settings)).assign(hour=STORM))["says"].tolist() == [says]


def test_a_scheme_has_one_number_in_every_chart(run):
    """By which its color is told, whichever schemes a chart shows. All the runs together have 0."""
    numbers = [dict(zip(table["group"], table["number"])) for table in map(run.of, ("by-run", "by-scheme", "by-interval"))]
    assert numbers[0] == {"WSM6": 1, "Kessler": 2, "Goddard": 3, "Eta (Ferrier)": 4}
    assert numbers[1] == {**numbers[0], "All": 0} and numbers[2] == numbers[0]
    assert [run.of(f"{which}-scheme")["number"].tolist() for which in MAPS] == [[1], [2]]


@pytest.mark.parametrize("node, source", [("region-map", "drawn-region"), ("three-maps", "region-edge")])
def test_a_line_around_the_place_goes_before_the_borders_on_every_map(run, node, source):
    """A map cuts its tables to the outlines of the first one that holds areas, and the borders are thin areas: first, they would leave dots of the region."""
    tables = run.of(source)
    assert list(tables)[:2] == ["extent", "borders"] and set(tables["extent"].geometry.geom_type) == {"LineString"}
    maps = json.loads(resolved(node, {}, [None] * len(WIRED[node]), "json", "autk-grammar"))["map"]
    for one in maps if isinstance(maps, list) else [maps]:
        assert [ref["isSkip"] for ref in one["layerRefs"] if ref["dataRef"] == "extent"] == [True]


@pytest.mark.parametrize("chart", CHARTS)
def test_a_chart_reads_columns_its_inputs_hold_or_it_makes(run, chart):
    tables = [run.of(source) for source in WIRED[chart]]
    assert all(type(table).__name__ == "DataFrame" for table in tables), "a chart takes tables, and no dict"
    text = resolved(chart, {}, tables, "json", "vega-lite")
    named = {name for spec in _objects(json.loads(text)) for key in ("field", "key") if isinstance(name := spec.get(key), str)}
    named |= set(re.findall(r"datum\.(?!value\b)([a-z_0-9]+)", text))
    made = {name for spec in _objects(json.loads(text)) if "as" in spec for name in ([spec["as"]] if isinstance(spec["as"], str) else spec["as"])}
    assert named - made - {column for table in tables for column in table.columns} == set()


def _objects(value) -> list[dict]:
    """Every object of a document."""
    if isinstance(value, list):
        return [one for item in value for one in _objects(item)]
    return [value, *(one for item in value.values() for one in _objects(item))] if isinstance(value, dict) else []


# ---------------------------------------------------------------------------
# Another place
# ---------------------------------------------------------------------------

def _another_place(folder: Path) -> dict:
    """What the three loading nodes hand on for five runs of a model over some hills in Nepal, made up and as rough as real ones:

    - 2 rows of 3 cells of 500 m, in a zone of UTM, at four times six hours apart on a clock 5:45 from GMT;
    - what the runs differ in has whole numbers for names, and one run has none;
    - one variable has a single limit, the other a gap in one cell of one run;
    - the hour to open on lies between two of the times, and the region has a row with no shape.

    In run r, from 0, at time t, a cell of column c holds 2r + t + c of wind and 10r + c of snow.
    """
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    import rasterio
    from rasterio.transform import from_origin
    from shapely.geometry import box

    times = [f"2019-02-{day}T{hour}:45:00+05:45" for day, hour in (("10", "05"), ("10", "11"), ("10", "17"), ("10", "23"))]
    east, north = 600_000, 3_100_000

    def raster(name, value):
        path = folder / f"{name}.tif"
        with rasterio.open(path, "w", driver="GTiff", width=3, height=2, count=20, dtype="float32", nodata=-1, crs=32645, transform=from_origin(east, north, 500, 500)) as out:
            for band, (run, at) in enumerate(((run, at) for run in range(5) for at in range(4)), start=1):
                out.write(np.array([[value(run, at, column) for column in range(3)]] * 2, dtype="float32"), band)
                out.update_tags(band, run=run + 11, time=times[at])
        return rasterio.open(path)

    return {
        "two-variables": {"first": "Wind", "second": "Snow"},
        "runs-2011": {
            "first": raster("wind", lambda run, at, column: 2 * run + at + column),
            "second": raster("snow", lambda run, at, column: -1 if (run, column) == (0, 2) else 10 * run + column),
            "runs": pd.DataFrame({"run": range(11, 16), "Ice nuclei": [1, 2, 1, 2, None], "Soil": ["wet", "wet", "dry", "dry", "dry"]}),
            "variables": pd.DataFrame({
                "variable": ["Wind", "Snow"], "unit": ["m/s", "cm"], "means": "value at the time shown", "lowest": [0, None],
                "limits": [[4.0], [10.0, 20.0]], "intervals": [[4.0, 8.0], [10.0]], "range": [[0.0, 12.0], [0.0, 50.0]], "usual": [4.0, 10.0]}),
            "event": pd.DataFrame({"time": [pd.Timestamp("2019-02-10 16:10")], "title": ["The night of the wind"]}),
        },
        "region-and-borders": {
            "extent": gpd.GeoDataFrame({"name": ["all"]}, geometry=[box(east, north - 1000, east + 1500, north).boundary], crs=32645),
            "borders": gpd.GeoDataFrame({"name": [7]}, geometry=[box(east, north - 502, east + 1500, north - 498)], crs=32645),
            # The two columns of cells to the east.
            "area": gpd.GeoDataFrame({"name": ["ridge", "no shape"]}, geometry=[box(east + 500, north - 1000, east + 1500, north), None], crs=32645),
        },
    }


def test_another_ensemble_as_rough_as_a_real_one_runs_through_every_other_node(run, tmp_path):
    import numpy as np

    given = _another_place(tmp_path)
    assert set(given) == set(LOADING)
    of = lambda node, **settings: run.of(node, given=given, settings=settings)  # noqa: E731

    # The menus list its own names, and the time is the nearest to the hour to open on.
    choices, settings, time = of("menu-choices"), of("measure-settings"), of("chosen-time")
    assert choices["processes"] == ["the first", "Ice nuclei", "Soil"] and choices["limits"] == ["the usual one", "my own", "4 m/s"]
    assert choices["times"] == ["the storm", "2019-02-10 05:45", "2019-02-10 11:45", "2019-02-10 17:45", "2019-02-10 23:45"]
    assert (settings["process"], settings["counts"]) == ("Ice nuclei", {"1": 2, "2": 2})
    assert (str(time["time"].iloc[0]), time["hour"].iloc[0], time["title"].iloc[0]) == ("2019-02-10 17:45:00", 12, "The night of the wind")

    # At t = 2, run 11 has 2, 3 and 4 of wind and run 13 has 6, 7 and 8: a half of them reach 4 in two cells, and both in the third. Runs 12 and 14 reach it everywhere.
    assert of("map-1-runs").read(1).tolist() == [[50, 50, 100]] * 2 and of("map-2-runs").read(1).tolist() == [[100, 100, 100]] * 2
    assert of("map-difference").read(1).tolist() == [[-50, -50, 0]] * 2
    # The snow of run 11 is 0 and 1, then a gap, and that of run 13 is 20, 21 and 22: a half reach 10, and then the one that is there.
    share, runs = of("map-1-lens").read()
    assert share.tolist() == [[50, 50, 100]] * 2 and runs.tolist() == [[2, 2, 1]] * 2
    assert of("lens-difference").read(1).tolist() == [[-50, -50, 0]] * 2

    # Over the region, 3 of the 4 values of the first group reach the limit, all of the second's, and 9 of 10 of all five runs'.
    groups = of("by-scheme")
    now = _at(groups, 12)
    assert dict(zip(now["group"], now["value"])) == {"1": 75, "2": 100, "All": 90} and dict(zip(now["group"], now["runs_reached"])) == {"1": 2, "2": 2, "All": 5}
    assert len(of("by-run")) == 5 * 4 and set(of("by-interval")["interval"]) == {"under 4", "4 to 8", "8 or more"}
    assert [of(f"{which}-scheme")["scheme"].tolist() for which in MAPS] == [["1"], ["2"]]

    # The edge follows the region, 4 km around, as wide as the place asks: 5 m on each side for 1.5 km. A row with no shape has none.
    edge = of("region-edge")
    assert edge["edge"].geometry.area.tolist()[0] == pytest.approx(4000 * 10, rel=0.01) and edge["edge"].geometry.isna().tolist() == [False, True]
    assert edge["area"].equals(given["region-and-borders"]["area"])
    # The sheet covers the whole place.
    assert edge["sheet"].geometry.geom_type.tolist() == ["Polygon"] and edge["sheet"].geometry.area.tolist() == [1500 * 1000]

    # A process whose schemes are texts, and each table as the sandbox keeps it: a column holds one kind of value.
    soil = _at(run.of("by-scheme", given=given, settings=_set(process="Soil", shows="Mean")), 12)
    assert dict(zip(soil["group"], soil["value"])) == {"wet": pytest.approx(4.5), "dry": pytest.approx(9.5), "All": pytest.approx(7.5)}
    for source in {source for chart in CHARTS for source in WIRED[chart]}:
        of(source).to_parquet(io.BytesIO())
