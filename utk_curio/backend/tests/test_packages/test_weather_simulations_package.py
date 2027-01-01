"""``curio.weather-simulations@1``: an ensemble of runs of the weather model WRF,
set up from one document by the package's one node, WRF Settings.

The proof is what ProWis's own code returned, recorded once
(``fixtures/prowis/``, see its ``ATTRIBUTION.md``):

- **Its settings files,** for the first run of its paper, each of the 20 options
  of its menus in turn and both sources of boundary data. The node writes the
  same settings but for the ones named here (:func:`_agreed`).
- **Its domains,** for boxes drawn in three places: the same whole numbers, and
  corners to the last of their four decimals.
- **The steps left to run,** in 13 cases of a run and the one it comes from: the
  same programs, and the same output taken from the other run.

The node knows no place. A made-up storm north of the equator and east of
Greenwich, whose boxes come as a layer in metres and whose hours are on a clock
two hours from GMT, is checked with pyproj and by hand.

The node runs as a run runs it: its document made the call of its package's
function, the rules checked, the package's module staged. The script of a run
is started with stand-ins for the programs of WPS and WRF, which leave small
files. No model is here, and nothing is downloaded.
"""

from __future__ import annotations

import copy
import importlib
import json
import math
import re
import stat
import subprocess
import sys
import textwrap
import types
from datetime import datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE = REPO / "packages" / "curio.weather-simulations@1"
MODULE, TAKES = "wrf_settings", "wrf_settings:set_up"
NODE_TYPE = "curio.weather-simulations/wrf-settings"
RECORDED = Path(__file__).resolve().parent / "fixtures" / "prowis"


def _read(name: str):
    return json.loads((RECORDED / name).read_text(encoding="utf-8"))


OPTIONS, DRAWN, STEPS = _read("options.json")["options"], _read("domains.json"), _read("steps.json")
#: What ProWis's menus are called in a document, and the names of theirs it has under another.
MENUS = {"mp_physics": "microphysics", "cumulus": "cumulus", "pbl": "boundaryLayer", "surface_layer": "surfaceLayer",
         "land_surface": "landSurface"}
NAMES = {"Grell Devenyi": "Grell-Devenyi", "NoahMP": "Noah-MP", "5-layer TD": "5-layer"}


def _document(**changes) -> dict:
    """The ensemble the files of ProWis are of: its paper's first run, and four that come from it."""
    place = DRAWN["three nested, 18 km"]
    return {
        "period": {"start": "2022-03-31T00:00Z", "hours": 48},
        "domains": {"cellSize": place["cell"], "boxes": copy.deepcopy(place["boxes"])},
        "boundaryData": "GFS",
        "physics": {"microphysics": "Kessler", "cumulus": "Kain-Fritsch", "boundaryLayer": "MYNN3", "surfaceLayer": "MM5", "landSurface": "Noah-MP"},
        "runs": [
            {"name": "root"},
            {"name": "wsm6", "from": "root", "physics": {"microphysics": "WSM6"}},
            {"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}},
            {"name": "mrf", "from": "root", "physics": {"boundaryLayer": "MRF"}},
            {"name": "mrf-bmj", "from": "mrf", "physics": {"cumulus": "BMJ"}},
        ],
        **changes,
    }


def _with(*lines: dict, **changes) -> dict:
    """The same ensemble with *lines* after its own."""
    document = _document(**changes)
    document["runs"] += lines
    return document


def _rules() -> dict:
    return json.loads((PACKAGE / "grammars" / "wrf-ensemble.schema.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def module(tmp_path_factory):
    """While the tests run, the package's module imports by name, as in a run."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    run = tmp_path_factory.mktemp("run")
    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield importlib.import_module(MODULE)


@pytest.fixture()
def node(module):
    """``node(document, *inputs, **widgets)``: what WRF Settings returns for a document, a dict or its text with chips."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.backend.app.execution.document_call import as_call
    from utk_curio.sandbox.util.documents import checker
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    def run(document, *inputs, **widgets):
        call, mistake = as_call(document if isinstance(document, str) else json.dumps(document), TAKES)
        assert mistake is None, mistake
        declared = [{"name": name, "type": "text", "default": value} for name, value in widgets.items()]
        code, problems = resolve_references(call, declared, "python", [{"slot": slot} for slot in range(len(inputs))])
        assert problems == [], problems
        given = inputs[0] if len(inputs) == 1 else list(inputs)
        names = {"checked": checker(_rules()), "curio_layer": curio_layer}
        return call_as_node(textwrap.indent(code, "    "), names, given, list(range(len(inputs))))

    return run


def _refusal(node, document, *inputs) -> list[str]:
    """The lines that the node stops with."""
    with pytest.raises(ValueError) as stopped:
        node(document, *inputs)
    assert type(stopped.value).__name__ in ("EnsembleRefused", "DocumentRefused"), stopped.value
    return str(stopped.value).splitlines()


# ---------------------------------------------------------------------------
# ProWis's settings files
# ---------------------------------------------------------------------------

def _value(text: str):
    text = text.strip()
    if text[:1] == "'":
        return text[1:-1]
    return text.lower().strip(".").startswith("t") if text[:1] == "." else float(text)


def _settings(text: str) -> dict[str, list]:
    """The settings of a file of WRF's, ``{"section.name": values}``."""
    found, section = {}, None
    for line in text.splitlines():
        if line.strip().startswith("&"):
            section = line.strip()[1:]
        elif setting := re.match(r"\s*(\w+)\s*=\s*(.*?),?\s*$", line):
            found[f"{section}.{setting[1]}"] = [_value(value) for value in re.findall(r"'[^']*'|[^,\s]+", setting[2])]
    return found


def _differences(theirs: str, ours: str) -> dict:
    theirs, ours = _settings(theirs), _settings(ours)
    return {name: (theirs.get(name), ours.get(name)) for name in {**theirs, **ours} if theirs.get(name) != ours.get(name)}


def _agreed(physics: dict) -> dict:
    """What the node writes otherwise than ProWis: no folder of one machine, a file for each hour named after its run,
    the edges that only the first domain has written out, and the words of WRF 4.8.1."""
    return {
        "share.opt_output_from_geogrid_path": (["/runs/run_1/GEOGRID_OUT"], None),
        "geogrid.geog_data_path": (["../Build_WRF/WPS_GEOG"], ["./WPS_GEOG"]),
        "metgrid.opt_output_from_metgrid_path": (["/runs/run_1/METGRID_OUT"], None),
        "time_control.frames_per_outfile": ([1000] * 3, [1] * 3),
        "time_control.history_outname": (None, ["root_d<domain>_<date>.nc"]),
        "bdy_control.specified": ([True], [True, False, False]),
        **({"physics.bl_pbl_physics": ([6] * 3, [5] * 3), "physics.bl_mynn_closure": (None, [3])} if physics["boundaryLayer"] == "MYNN3" else {}),
        **({"physics.fractional_seaice": ([1], [0])} if physics["landSurface"] == "5-layer" else {}),
        **({"physics.sf_sfclay_physics": ([1] * 3, [2] * 3)} if physics["boundaryLayer"] == "MYJ" else {}),
    }


@pytest.mark.parametrize("option", OPTIONS, ids=[f"{option['menu']}-{option['name']}" for option in OPTIONS])
def test_each_option_writes_the_settings_that_prowis_writes(node, option):
    recorded = {name: (RECORDED / name).read_text(encoding="utf-8") for name in ("namelist.wps", "namelist.input")}
    if option["line"]:  # the one line that the option changes, in the file of the model
        setting = option["line"].split("=")[0].strip()
        recorded["namelist.input"], changed = re.subn(rf"^{setting}\s*=.*$", option["line"], recorded["namelist.input"], flags=re.MULTILINE)
        assert changed == 1, option
    document = _document(runs=[{"name": "root"}])
    name = NAMES.get(option["name"], option["name"])
    if option["menu"] in MENUS:
        document["physics"][MENUS[option["menu"]]] = name
    else:
        document["boundaryData"] = name
    if name == "MYJ":  # which WRF stops at, with each surface layer that ProWis has
        assert _refusal(node, document) == ["root: WRF does not run MYJ with the surface layer MM5. It runs with Janjic"]
        document["physics"]["surfaceLayer"] = "Janjic"

    files = node(document)["files"]["root"]
    assert {**_differences(recorded["namelist.wps"], files["namelist.wps"]),
            **_differences(recorded["namelist.input"], files["namelist.input"])} == _agreed(document["physics"])


def test_the_menus_of_prowis_are_all_there_and_one_surface_layer_more():
    physics = _rules()["$defs"]["physics"]["properties"]
    for menu, word in MENUS.items():
        names = [NAMES.get(option["name"], option["name"]) for option in OPTIONS if option["menu"] == menu]
        assert physics[word]["enum"] == [*names, *(["Janjic"] if word == "surfaceLayer" else [])]


# ---------------------------------------------------------------------------
# ProWis's domains
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("place", DRAWN)
def test_a_drawn_box_moves_to_the_models_points_as_in_prowis(node, module, place):
    drawn = DRAWN[place]
    document = _document(domains={"cellSize": drawn["cell"], "boxes": drawn["boxes"]}, runs=[{"name": "root"}])
    got = node(document)
    said = _settings(got["files"]["root"]["namelist.wps"])
    for ours, theirs in (("e_we", "e_we"), ("e_sn", "e_sn"), ("i_parent_start", "i_parent"), ("j_parent_start", "j_parent")):
        assert said[f"geogrid.{ours}"] == [domain[theirs] for domain in drawn["domains"]], ours
    first = drawn["domains"][0]
    assert {name: said[f"geogrid.{name}"] for name in ("ref_lat", "ref_lon", "truelat1", "stand_lon", "ref_x", "ref_y", "dx", "dy")} == {
        "ref_lat": [first["ref_lat"]], "ref_lon": [first["ref_lon"]], "truelat1": [first["ref_lat"]], "stand_lon": [first["ref_lon"]],
        "ref_x": [first["ref_x"]], "ref_y": [first["ref_y"]], "dx": [drawn["cell"]], "dy": [drawn["cell"]]}
    placed = importlib.import_module(f"{MODULE}.domains").placed(drawn["boxes"], drawn["cell"])
    for ours, theirs in zip(placed, drawn["domains"]):
        corners = [theirs[name] for name in ("nw_lon", "se_lat", "se_lon", "nw_lat")]
        assert list(ours.drawn) == pytest.approx(corners, abs=1.01e-4), (place, ours.number)
        # Where the model puts it, which the layer shows, is next to it: about 1 km at most.
        assert max(abs(a - b) for a, b in zip(ours.outline, corners)) * 111 < 2, (place, ours.number)
    assert got["domains"]["resolution"].tolist() == [drawn["cell"] / 3 ** n for n in range(len(placed))]


# ---------------------------------------------------------------------------
# The steps left, by the script of a run
# ---------------------------------------------------------------------------

@pytest.fixture()
def script(node):
    """The script that the node gives for a run, as a module that has run nothing."""
    text = node(_document(runs=[{"name": "root"}]))["files"]["root"]["run_wrf.py"]
    loaded = types.ModuleType("run_wrf")
    exec(compile(text, "run_wrf.py", "exec"), loaded.__dict__)
    return loaded


@pytest.mark.parametrize("case", STEPS["cases"], ids=[case["case"] for case in STEPS["cases"]])
def test_a_run_runs_the_programs_that_prowis_runs_and_takes_the_rest(script, case):
    def settings(run):
        return run and {"land": STEPS["domains"][run["domains"]], "weather": [run["start"], run["end"], run["source"]]}

    left, takes = script.steps_left(settings(case["run"]), settings(case["parent"]), ready=["geogrid", "ungrib", "metgrid"])
    assert [*left, "real", "wrf"] == case["runs"]
    assert ("ungrib" in takes and "metgrid" in left) == case["links the parent's Ungrib output"]
    # What the first program left reads is there: each is left to run, or taken.
    assert set(left) | set(takes) == {"geogrid", "ungrib", "metgrid"}


def test_a_run_prepares_what_the_other_run_has_not_finished(script):
    same = {"land": "a box", "weather": "three days"}
    assert script.steps_left(same, same, ready=[]) == (["geogrid", "ungrib", "metgrid"], [])
    assert script.steps_left(same, same, ready=["geogrid", "ungrib"]) == (["metgrid"], ["geogrid", "ungrib"])
    assert script.steps_left(same, same, ready=["metgrid"]) == ([], ["metgrid"])


# ---------------------------------------------------------------------------
# The lines of a document
# ---------------------------------------------------------------------------

def test_every_run_in_full(node, capsys):
    """The ensemble that the map of ProWis shows: a run has all that the one it comes from has, and its own words."""
    runs = node(_document())["runs"]
    assert capsys.readouterr().out == "5 runs set up: root, wsm6, bmj, mrf, mrf-bmj. Nothing was started.\n"
    shared = {"hours": 48, "start": "2022-03-31T00:00+00:00", "end": "2022-04-02T00:00+00:00", "boundaryData": "GFS", "levels": 45, "everyHours": 1,
              "surfaceLayer": "MM5", "landSurface": "Noah-MP"}
    assert list(runs.columns) == ["run", "from", "microphysics", "cumulus", "boundaryLayer", "surfaceLayer", "landSurface", "start", "end", "hours",
                                  "boundaryData", "levels", "everyHours", "namelist", "description"]
    assert [(r["run"], r["from"] if isinstance(r["from"], str) else None, r["microphysics"], r["cumulus"], r["boundaryLayer"]) for _, r in runs.iterrows()] == [
        ("root", None, "Kessler", "Kain-Fritsch", "MYNN3"), ("wsm6", "root", "WSM6", "Kain-Fritsch", "MYNN3"), ("bmj", "root", "Kessler", "BMJ", "MYNN3"),
        ("mrf", "root", "Kessler", "Kain-Fritsch", "MRF"), ("mrf-bmj", "mrf", "Kessler", "BMJ", "MRF")]
    assert all((runs[name] == value).all() for name, value in shared.items())
    assert runs["namelist"].isna().all() and runs["description"].isna().all()


def test_a_line_changes_more_than_schemes_and_the_order_of_the_lines_does_not_matter(node):
    lines = [
        {"name": "finer", "from": "damped", "domains": {"levels": 60}, "output": {"everyHours": 3}},
        {"name": "damped", "from": "root", "namelist": {"dynamics": {"w_damping": 1, "khdif": [0, 1, 2]}}, "description": "Steadier over steep hills"},
        {"name": "steady", "from": "damped", "namelist": {"dynamics": {"w_damping": 0}, "domains": {"time_step": 90, "eta_levels": [1, 0.6, 0.3, 0]}}},
    ]
    got = node(_with(*lines))
    runs = got["runs"].set_index("run")
    assert runs.loc["finer", ["levels", "everyHours"]].tolist() == [60, 3] and runs.loc["steady", "levels"] == 45
    # Each has the settings of the run it comes from, its own over them.
    assert {name: json.loads(runs.loc[name, "namelist"]) for name in ("damped", "finer", "steady")} == {
        "damped": {"dynamics": {"w_damping": 1, "khdif": [0, 1, 2]}}, "finer": {"dynamics": {"w_damping": 1, "khdif": [0, 1, 2]}},
        "steady": {"dynamics": {"w_damping": 0, "khdif": [0, 1, 2]}, "domains": {"time_step": 90, "eta_levels": [1, 0.6, 0.3, 0]}}}
    assert runs.loc["damped", "description"] == "Steadier over steep hills"

    root, damped, finer, steady = (_settings(got["files"][name]["namelist.input"]) for name in ("root", "damped", "finer", "steady"))
    changed = lambda run: {name: run[name] for name in {**root, **run} if run.get(name) != root.get(name)}  # noqa: E731
    named = lambda name: {"time_control.history_outname": [f"{name}_d<domain>_<date>.nc"]}  # noqa: E731
    assert changed(damped) == {**named("damped"), "dynamics.w_damping": [1], "dynamics.khdif": [0, 1, 2]}
    assert changed(finer) == {**named("finer"), "dynamics.w_damping": [1], "dynamics.khdif": [0, 1, 2], "domains.e_vert": [60] * 3,
                              "time_control.history_interval": [180] * 3}
    # A time step of its own, and a list that is no list of domains.
    assert changed(steady) == {**named("steady"), "dynamics.khdif": [0, 1, 2], "domains.time_step": [90], "domains.eta_levels": [1, 0.6, 0.3, 0]}


@pytest.mark.parametrize(("period", "line", "start", "end"), [
    ({"hours": 48}, {"start": "2022-03-31T12:00Z"}, "2022-03-31T12:00+00:00", "2022-04-02T12:00+00:00"),
    ({"end": "2022-04-02T00:00Z"}, {"start": "2022-03-31T12:00Z"}, "2022-03-31T12:00+00:00", "2022-04-02T00:00+00:00"),
    ({"end": "2022-04-02T00:00Z"}, {"hours": 72}, "2022-03-31T00:00+00:00", "2022-04-03T00:00+00:00"),
    ({"hours": 48}, {"end": "2022-04-01T02:00+02:00"}, "2022-03-31T00:00+00:00", "2022-04-01T00:00+00:00"),
], ids=["a-later-start-and-the-same-length", "a-later-start-and-the-same-end", "a-length-in-place-of-an-end", "an-end-on-another-clock"])
def test_a_line_changes_a_part_of_the_dates(node, period, line, start, end):
    got = node(_with({"name": "other", "from": "mrf", "period": line}, period={"start": "2022-03-31T00:00Z", **period}))["runs"].set_index("run")
    assert got.loc["other", ["start", "end"]].tolist() == [start, end]
    assert got.loc["root", ["start", "end"]].tolist() == ["2022-03-31T00:00+00:00", "2022-04-02T00:00+00:00"]


def test_menus_choose_the_schemes_of_a_run(node):
    """As a dashboard's widgets do: each value between quotes is a menu's."""
    document = json.dumps(_with({"name": "yours", "from": "root", "physics": {"microphysics": "[!! rain !!]", "cumulus": "[!! storms !!]"}}))
    runs = node(document, rain="Eta (Ferrier)", storms="Grell-3D")["runs"].set_index("run")
    assert runs.loc["yours", ["microphysics", "cumulus"]].tolist() == ["Eta (Ferrier)", "Grell-3D"]
    with pytest.raises(ValueError, match=r"^runs\[5\]\.physics\.cumulus: 'Grell' is not one of its choices\."):
        node(document, rain="Eta (Ferrier)", storms="Grell")


def test_a_cell_of_no_whole_time_step_takes_wrfs_fraction(node):
    def steps(cell):
        boxes = [DRAWN["three nested, 18 km"]["boxes"][2]]
        said = _settings(node(_document(domains={"cellSize": cell, "boxes": boxes}, runs=[{"name": "root"}]))["files"]["root"]["namelist.input"])
        return [said[f"domains.{name}"][0] for name in ("time_step", "time_step_fract_num", "time_step_fract_den")]

    assert steps(3000) == [18, 0, 1] and steps(1250) == [7, 1, 2]


# ---------------------------------------------------------------------------
# A storm somewhere else, from two inputs
# ---------------------------------------------------------------------------

#: Two boxes in degrees, north of the equator and east of Greenwich, and the cell of the first, in m.
OUTER, INNER, CELL = (20.0, 50.0, 30.0, 56.0), (23.0, 52.0, 26.0, 54.0), 9000


def _event(**columns):
    """One row, as a loading node hands an event on, on a clock two hours from GMT."""
    import pandas as pd

    return pd.DataFrame([{"title": "A storm", "start": "2030-01-09T05:00+02:00", "end": "2030-01-10T05:00+02:00", "time": "2030-01-09T17:00+02:00", **columns}])


def _boxes(crs=3035, **columns):
    """Both boxes as a layer, the smaller first as it was drawn last, in metres of a European system."""
    import geopandas as gpd
    from shapely.geometry import box

    return gpd.GeoDataFrame({"resolution": [None, CELL], **columns}, geometry=[box(*INNER), box(*OUTER)], crs=4326, index=[0, 0]).to_crs(crs)


STARTER = (PACKAGE / "sources" / "wrf-settings.json").read_text(encoding="utf-8")


def test_the_dates_and_the_boxes_of_two_inputs_set_up_a_storm_anywhere(node):
    from pyproj import Transformer

    got = node(STARTER, _event(), _boxes(4326))
    runs, domains, files = got["runs"], got["domains"], got["files"]
    assert runs[["run", "start", "end", "hours"]].values.tolist() == [
        [run, "2030-01-09T05:00+02:00", "2030-01-10T05:00+02:00", 24] for run in ("root", "wsm6")]
    said = {**_settings(files["wsm6"]["namelist.wps"]), **_settings(files["wsm6"]["namelist.input"])}
    # The model's clock is GMT, and its second domain is three times finer.
    assert said["share.start_date"] == ["2030-01-09_03:00:00"] * 2 and said["share.end_date"] == ["2030-01-10_03:00:00"] * 2
    assert [said[f"time_control.start_{unit}"] for unit in ("year", "month", "day", "hour")] == [[2030] * 2, [1] * 2, [9] * 2, [3] * 2]
    assert said["domains.dx"] == [CELL] and said["domains.max_dom"] == [2] and said["domains.time_step"] == [54]
    assert json.loads(files["wsm6"]["run.json"]) == {
        "run": "wsm6", "from": "root", "start": "2030-01-09T03:00Z", "end": "2030-01-10T03:00Z", "hours": 24, "everyHours": 1, "boundaryData": "GFS",
        "domains": 2, "physics": runs.loc[1, ["microphysics", "cumulus", "boundaryLayer", "surfaceLayer", "landSurface"]].to_dict()}

    # On the model's own map, a sphere's Mercator that is true at the middle, each outline is whole cells wide and tall,
    # and the second begins on a point of the first.
    lat, lon = said["geogrid.ref_lat"][0], said["geogrid.ref_lon"][0]
    to_map = Transformer.from_crs("+proj=longlat +R=6370000", f"+proj=merc +lat_ts={lat} +lon_0={lon} +R=6370000", always_xy=True)
    outlines = [[*to_map.transform(*row.geometry.bounds[:2]), *to_map.transform(*row.geometry.bounds[2:])] for row in domains.itertuples()]
    for (west, south, east, north), row in zip(outlines, domains.itertuples()):
        assert (east - west, north - south) == pytest.approx((row.cells_east * row.resolution, row.cells_north * row.resolution), abs=1)
    assert outlines[1][0] - outlines[0][0] == pytest.approx((domains["i_parent_start"][1] - 1) * CELL, abs=1)
    assert outlines[1][1] - outlines[0][1] == pytest.approx((domains["j_parent_start"][1] - 1) * CELL, abs=1)
    # Each lies about where it was drawn: the first is as many cells wide as its south side is long, as in ProWis. A
    # degree is some 111 km, less toward the pole.
    for drawn, row in zip((OUTER, INNER), domains.itertuples()):
        off = [abs(a - b) for a, b in zip(drawn, row.geometry.bounds)]
        assert max(off[1], off[3]) * 111 < 20 and max(off[0], off[2]) * 111 * math.cos(math.radians(53)) < 40, (row.domain, off)
    assert domains.crs.to_epsg() == 4326 and domains["parent"].tolist() == [1, 1]


def test_an_input_brings_them_in_more_than_one_form(node):
    import pandas as pd
    from geopandas.testing import assert_geodataframe_equal

    ends = lambda got: got["runs"].loc[0, ["hours"]].tolist() + _settings(got["files"]["root"]["namelist.wps"])["share.start_date"][:1]  # noqa: E731
    boxes, want = _boxes(4326), [24, "2030-01-09_03:00:00"]
    assert ends(node(STARTER, _event(), boxes)) == want
    # Times as times, a length in place of an end, and a dict of the document's own words.
    assert ends(node(STARTER, _event(start=pd.Timestamp("2030-01-09T03:00Z"), end=pd.Timestamp("2030-01-10T05:00+02:00")), boxes)) == want
    assert ends(node(STARTER, _event(end=None, hours=24.0), boxes)) == want
    assert ends(node(STARTER, {"start": "2030-01-09T05:00+02:00", "hours": 24}, boxes)) == want
    # A table of one node's several, by its name.
    named = STARTER.replace("[!! input_0 !!]", "[!! input_0:event !!]").replace("[!! input_1 !!]", "[!! input_0:boxes !!]")
    assert ends(node(named, {"event": _event(), "boxes": boxes})) == want

    # Boxes in metres, and a list: the same domains.
    layer = node(STARTER, _event(), boxes)["domains"]
    typed = STARTER.replace('"[!! input_1 !!]"', json.dumps([OUTER, INNER])).replace('"boxes"', f'"cellSize": {CELL}, "boxes"')
    assert_geodataframe_equal(node(typed, _event())["domains"], layer)
    assert_geodataframe_equal(node(STARTER, _event(), _boxes(3035))["domains"], layer)
    # The document's own cell is the one that counts.
    coarse = node(STARTER.replace('"boxes"', '"cellSize": 27000, "boxes"'), _event(), boxes)["domains"]
    assert coarse["resolution"].tolist() == [27000, 9000]


@pytest.mark.parametrize(("event", "boxes", "says"), [
    (lambda: _event(start="2030-01-09T05:00"), _boxes,
     "period.start: 2030-01-09T05:00 does not say how far its clock is from GMT. Write it as 2030-01-31T00:00Z, or 2030-01-31T01:00+01:00"),
    (lambda: _event(start="in the morning"), _boxes, "period.start: 'in the morning' is no time. Write it as 2030-01-31T00:00Z"),
    (lambda: _event(start=5), _boxes, "period.start: 5 is no time. Write it as 2030-01-31T00:00Z"),
    (lambda: _event().iloc[[0, 0]], _boxes, "period: the table has 2 rows. It takes one, with start, and end or hours"),
    (lambda: _event().iloc[:0], _boxes, "period: the table has no rows. It takes one, with start, and end or hours"),
    (lambda: _event().drop(columns="start"), _boxes, "period: the table has no start in its row"),
    (lambda: _event(end=None), _boxes, "period: the table has no end and no hours in its row"),
    (lambda: _event(end=None, hours=7.5), _boxes, "period.hours: 7.5 is not a whole number"),
    (lambda: _event(end="2030-01-10T06:00+02:00"), _boxes,
     "every run: period: 25 hours do not end on a time of the boundary data, which comes every 3 hours"),
    (lambda: _event(end="2030-02-09T05:00+02:00"), _boxes, "every run: period: 744 hours are more than the 384 of a forecast of boundary data"),
    (_boxes, _boxes, "period: the table has 2 rows. It takes one, with start, and end or hours"),
    (lambda: {"title": "A storm", "start": "2030-01-09T05:00+02:00", "hours": 24}, _boxes, "period: there is no 'title' here. It takes end, hours, start"),
    (_event, _event, "domains.boxes: it takes a list of boxes, or a layer of areas, and not a DataFrame"),
    (_event, lambda: _boxes().set_crs(None, allow_override=True), "domains.boxes: the layer does not say which coordinate system it is in"),
    (_event, lambda: _boxes().iloc[[0, 1, 0, 1]], "domains.boxes: the layer has 4 areas. It takes up to 3, each inside the one before"),
    (_event, lambda: _boxes().iloc[:0], "domains.boxes: the layer has no areas. It takes up to 3, each inside the one before"),
    (_event, lambda: _boxes().set_geometry(_boxes().centroid), "domains.boxes: the layer has points or lines. Each box is an area"),
    (_event, lambda: _boxes().drop(columns="resolution"), "domains: 'cellSize' is missing, and the boxes bring none in a column resolution"),
    (_event, lambda: _boxes(resolution=[0, 0]), "domains.boxes: the column resolution gives a cell of 0 m"),
], ids=["no-clock", "no-time", "a-number", "two-rows", "no-row", "no-start", "no-end", "half-hours", "25-hours", "a-month", "a-layer-for-the-dates",
        "a-dict-with-more", "no-layer", "no-system", "four-areas", "no-area", "points", "no-cell", "a-cell-of-nothing"])
def test_what_an_input_cannot_bring_is_said_in_words(node, event, boxes, says):
    assert _refusal(node, STARTER, event(), boxes()) == [says]


# ---------------------------------------------------------------------------
# What WRF would refuse
# ---------------------------------------------------------------------------

def _boxed(*boxes) -> dict:
    """The document with *boxes* for its boxes, its own for each that is None."""
    document = _document()
    document["domains"]["boxes"] = [box or own for box, own in zip(boxes, document["domains"]["boxes"])]
    return document


@pytest.mark.parametrize(("document", "says"), [
    (_with({"name": "myj", "from": "root", "physics": {"boundaryLayer": "MYJ"}}), ["myj: WRF does not run MYJ with the surface layer MM5. It runs with Janjic"]),
    (_with({"name": "a", "from": "mrf", "physics": {"surfaceLayer": "Janjic"}}), ["a: WRF does not run MRF with the surface layer Janjic. It runs with MM5 or MM5 Old"]),
    (_with({"name": "a", "from": "rot"}), ["runs[5].from: there is no run 'rot'. Did you mean root?"]),
    (_with({"name": "a", "from": "b"}, {"name": "b", "from": "a"}), ["runs: a comes from b, which comes from a, and that is a circle"]),
    (_with({"name": "a", "from": "a"}), ["runs: a comes from a, and that is a circle"]),
    (_with({"name": "bmj"}, {"name": "Root"}), [
        "runs[5]: there are two runs named 'bmj'", "runs[6]: 'Root' and 'root' differ in capitals alone, and not every computer tells such folders apart"]),
    (_document(period={"start": "2022-03-31T01:00Z", "hours": 48}), [
        "every run: period: 01:00 GMT is not a time of the boundary data, which comes every 3 hours"]),
    (_document(period={"start": "2022-03-31T00:00Z", "end": "2022-03-30T00:00Z"}), ["every run: period: the end is not after the start"]),
    (_document(period={"start": "2022-03-31T00:00Z"}), ["every run: period: 'hours' or 'end' is missing"]),
    (_with({"name": "a", "from": "root", "period": {"start": "2022-04-03T00:00Z"}}, period={"start": "2022-03-31T00:00Z", "end": "2022-04-02T00:00Z"}), [
        "a: period: the end is not after the start"]),
    (_boxed(None, None, [-44.6, -23.6, -40.1, -21.9]), ["domains.boxes: box 3 leaves box 2, which has to hold it"]),
    (_boxed([-38, -27.5, -50, -17]), [
        "domains.boxes: box 1 is the wrong way round. A box is its west, south, east and north, in this order"]),
    (_boxed([-50, 60, -38, 88]), ["domains.boxes: box 1 goes beyond 85 degrees north or south, where the model's map ends"]),
    (_boxed(None, None, [-44.6, -23.6, -44.5, -21.9]), [
        "domains.boxes: box 3 holds 3 by 96 cells of 2 km, and WRF needs 10 each way: draw it larger, or take smaller cells"]),
    (_boxed(None, [-49.7, -25, -40.6, -20.3]), [
        "domains.boxes: box 2 comes too near the side of box 1: WRF reads 2 cells of 18 km around it. Draw it farther inside"]),
], ids=["a-pair", "a-pair-by-the-run-it-comes-from", "from-nowhere", "a-circle", "from-itself", "two-of-a-name", "between-two-times", "an-end-before",
        "no-length", "a-start-after-the-end", "a-box-that-leaves", "a-box-the-wrong-way-round", "a-box-at-the-pole", "a-small-box", "a-box-at-the-side"])
def test_what_wrf_would_refuse_stops_here(node, document, says):
    assert _refusal(node, document) == says


def test_each_setting_that_wrf_or_the_document_would_not_take_is_named(node):
    lines = {
        "dynamics": {"w_dampng": 1, "w_damping": "yes", "zdamp": [5000, 4000]},
        "physics": {"zdamp": 1, "cu_physics": 2, "bl_mynn_closure": 2.5, "swint_opt": True},
        "domains": {"e_we": 90, "feedback": [1, 1, 1], "num_metgrid_levels": 30},
        "time_control": {"frames_per_outfile": 1000, "interval_seconds": 21600, "history_interval_m": 30, "history_begin_h": 6, "nocolons": True, "end_minute": 0},
    }
    assert _refusal(node, _with({"name": "a", "from": "root", "namelist": lines})) == [f"a: namelist: {problem}" for problem in (
        "WRF has no setting 'w_dampng' in dynamics. Did you mean w_damping?",
        'w_damping takes a whole number, and not "yes"',
        "zdamp takes one value for all the domains, or one for each of the 3, and not 2",
        "WRF has no setting 'zdamp' in physics. It is in dynamics",
        "cu_physics is written by physics.cumulus. Say it there",
        "bl_mynn_closure is written by physics.boundaryLayer. Say it there",
        "swint_opt takes a whole number, and not true",
        "e_we is written by domains.boxes. Say it there",
        "feedback takes one value, and not a list",
        "num_metgrid_levels cannot be changed: the run's script reads it from the boundary data",
        "frames_per_outfile cannot be changed: it says how the output files are written, and the nodes that read them count on a whole file for each hour",
        "interval_seconds cannot be changed: the boundary data comes every 3 hours",
        "history_interval_m is written by output.everyHours. Say it there",
        "history_begin_h cannot be changed: it says how the output files are written, and the nodes that read them count on a whole file for each hour",
        "nocolons cannot be changed: it says how the output files are written, and the nodes that read them count on a whole file for each hour",
        "end_minute is written by period. Say it there",
    )]


@pytest.mark.parametrize(("change", "says"), [
    (lambda d: d["physics"].update(cumulus="Kain-Fritch"), "physics.cumulus: 'Kain-Fritch' is not one of its choices. Did you mean Kain-Fritsch? "
     "It takes Kain-Fritsch, BMJ, Grell-Freitas, Grell-3D, Grell-Devenyi"),
    (lambda d: d["period"].update(end="2022-04-02T00:00Z"), "period: hours and end say the same thing. Keep one of them"),
    (lambda d: d["period"].update(start="2022-03-31T00:00"),
     "period.start: '2022-03-31T00:00' is not written as it has to be: The first hour, as 2030-01-31T00:00Z, or +01:00 in place of Z"),
    (lambda d: d["period"].update(hours=47), "period.hours: 47 is no multiple of 3"),
    (lambda d: d["runs"][1].update(domains={"boxes": []}), "runs[1].domains: there is no 'boxes' here. It takes levels"),
    (lambda d: d["runs"][1].update(name="a b"), "runs[1].name: 'a b' is not written as it has to be: Letters, digits, - and _, a letter or digit first"),
    (lambda d: d["runs"][1].update(name="-x"), "runs[1].name: '-x' is not written as it has to be: Letters, digits, - and _, a letter or digit first"),
], ids=["a-scheme", "a-length-and-an-end", "no-clock", "47-hours", "boxes-of-a-run", "a-name-with-a-space", "a-name-that-reads-as-an-option"])
def test_what_the_rules_say_of_a_document(node, change, says):
    document = _document()
    change(document)
    assert _refusal(node, document) == [says]


def test_boundary_data_that_no_script_prepares_is_told(node, capsys):
    node(_with({"name": "eco", "from": "root", "boundaryData": "ECMWF"}))
    assert capsys.readouterr().out.splitlines()[1] == "The script of a run prepares boundary data of GFS alone, and stops for eco."


# ---------------------------------------------------------------------------
# The rules, the tables of the module, and what agents read
# ---------------------------------------------------------------------------

def test_the_rules_and_the_module_know_the_same_words(module):
    from utk_curio.backend.app.agents.domain.dataflow_block import MAX_RULES_CHARS

    rules, namelists = _rules(), importlib.import_module(f"{MODULE}.namelists")
    physics = rules["$defs"]["physics"]["properties"]
    assert {option: schemes["enum"] for option, schemes in physics.items()} == {option: list(schemes) for option, schemes in namelists.SCHEMES.items()}
    assert set(namelists.SURFACE_LAYERS) == set(physics["boundaryLayer"]["enum"])
    assert {layer for layers in namelists.SURFACE_LAYERS.values() for layer in layers} == set(physics["surfaceLayer"]["enum"])
    assert set(rules["$defs"]["namelist"]["properties"]) == set(namelists.KNOWN)
    # Every choice says what it is called in full, and what an agent reads of the rules is the whole of them.
    assert all("enumDescriptions" in schemes for schemes in [*physics.values(), rules["$defs"]["boundaryData"]])
    assert len(json.dumps(rules)) < MAX_RULES_CHARS


def test_what_the_node_writes_is_what_wrf_lists_for_itself(node, module):
    """Every setting of both parts of ``namelist.input`` that WRF reads by its registry is in its own list, in that section and of that kind."""
    namelists = importlib.import_module(f"{MODULE}.namelists")
    assert sum(map(len, namelists.KNOWN.values())) == 1191 and json.loads((PACKAGE / "sources" / MODULE / "settings.json").read_text(encoding="utf-8"))["wrf"] == "4.8.1"
    written = _settings(node(_document())["files"]["root"]["namelist.input"])
    # How many processes write is read by another part of WRF, which has no registry.
    unknown = {name for name in written if name.split(".")[1] not in namelists.KNOWN.get(name.split(".")[0], {})}
    assert unknown == {"namelist_quilt.nio_tasks_per_group", "namelist_quilt.nio_groups"}
    kinds = {"integer": lambda v: v == int(v), "real": lambda v: isinstance(v, float), "logical": lambda v: isinstance(v, bool), "character": lambda v: isinstance(v, str)}
    for name in set(written) - unknown:
        section, setting = name.split(".")
        kind, count = namelists.KNOWN[section][setting]
        assert all(map(kinds[kind], written[name])), name
        assert len(written[name]) == (3 if count == "domains" and setting not in ("dx", "dy") else 1), name


def test_a_text_cannot_end_its_own_quotes(node):
    document = _with({"name": "a", "from": "root", "namelist": {"time_control": {"rst_outname": "it's_d<domain>"}}})
    assert " rst_outname             = 'it''s_d<domain>',\n" in node(document)["files"]["a"]["namelist.input"]
    document["runs"][-1]["namelist"]["time_control"]["rst_outname"] = "a'\n/\n&physics"
    assert _refusal(node, document) == ["a: namelist: rst_outname takes a text, and not \"a'\\n/\\n&physics\""]


def test_the_package_names_no_place():
    """The rule for a package: loading knows the place, its data and its clock."""
    words = re.compile(r"\b(?:Rio|Janeiro|Brazil|Angra|Chicago|Milan|New York|S[aã]o Paulo)\b|-03:00|America/|Europe/", re.IGNORECASE)
    for path in sorted(PACKAGE.rglob("*")):
        if path.suffix in {".py", ".json"} and path.name != "integrity.json":
            assert words.findall(path.read_text(encoding="utf-8")) == [], path


def test_its_source_names_the_original_by_commit_and_the_readme_cites_the_paper():
    source = json.loads((PACKAGE / "sources" / MODULE / "SOURCE.json").read_text(encoding="utf-8"))
    readme = (PACKAGE / "README.md").read_text(encoding="utf-8")
    assert source["commit"] == "9f6801a132fa11fd6c1c372bb5d1d06d07d6e87d" and source["commit"][:11] in (RECORDED / "ATTRIBUTION.md").read_text(encoding="utf-8")
    assert source["paper"] in readme and source["model"]["version"] in readme


def test_the_example_of_the_readme_runs_from_its_dates_to_the_zip_of_its_runs(node, tmp_path):
    """Its loading node, its document and its Data Export node, one after the other as they stand there."""
    import zipfile

    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    readme = (PACKAGE / "README.md").read_text(encoding="utf-8")
    [document] = re.findall(r"```json\n(.*?)```", readme, re.DOTALL)
    loads, exports = re.findall(r"```python\n(.*?)```", readme, re.DOTALL)
    got = node(document, call_as_node(textwrap.indent(loads, "    "), {}))
    assert got["runs"]["run"].tolist() == ["root", "wsm6", "mrf", "mrf-bmj", "damped"]
    assert got["runs"].loc[3, ["from", "cumulus", "boundaryLayer"]].tolist() == ["mrf", "BMJ", "MRF"]

    exports = exports.replace("[!! input_0:files !!]", 'curio_layer(input_0, "files")')
    path = call_as_node(textwrap.indent(exports, "    "), {"curio_output_file": lambda name: str(tmp_path / name), "curio_layer": curio_layer}, got, [0])
    with zipfile.ZipFile(path) as folders:
        assert sorted(folders.namelist())[:4] == [f"damped/{name}" for name in ("namelist.input", "namelist.wps", "run.json", "run_wrf.py")]
        assert folders.read("mrf/namelist.input").decode() == got["files"]["mrf"]["namelist.input"] and len(folders.namelist()) == 20


def test_the_readme_gives_each_scheme_with_its_number_and_its_meaning(module):
    readme = (PACKAGE / "README.md").read_text(encoding="utf-8")
    namelists, physics = importlib.import_module(f"{MODULE}.namelists"), _rules()["$defs"]["physics"]["properties"]
    rows = [[cell.strip().strip("`") for cell in line.strip("|").split("|")] for line in readme.splitlines() if line.startswith("|")]
    rows = [row for row in rows if len(row) == 4][2:]  # the one table of four columns, without its head
    schemes = [(option, name) for option in namelists.SCHEMES for name in namelists.SCHEMES[option]]
    assert [name for _kind, name, *_rest in rows] == [name for _option, name in schemes]
    for (option, name), (_kind, _name, means, writes) in zip(schemes, rows):
        number = next(iter(namelists.SCHEMES[option][name].values()))
        assert re.search(r"\d+", writes)[0] == str(number), (name, writes)
        said = physics[option]["enumDescriptions"][physics[option]["enum"].index(name)]
        assert said.lower().startswith(means.lower()), (name, said, means)


# ---------------------------------------------------------------------------
# Through the sandbox's store
# ---------------------------------------------------------------------------

def test_what_it_hands_on_comes_back_from_the_store(tmp_path, monkeypatch):
    """The document a new node opens with, run by the sandbox's own route below a table and a layer."""
    import geopandas as gpd
    import pandas as pd

    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.backend.app.execution.document_call import as_call
    from utk_curio.sandbox.app import api, app
    from utk_curio.sandbox.util.db import init_db, release_connection
    from utk_curio.sandbox.util.parsers import load_artifact, save_to_duckdb

    monkeypatch.delenv("CURIO_SANDBOX_TOKEN", raising=False)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    release_connection()
    init_db()
    previous, api._isolation_state = api._isolation_state, False
    try:
        inputs = [{"path": save_to_duckdb(_event()), "dataType": "dataframe"}, {"path": save_to_duckdb(_boxes()), "dataType": "geodataframe"}]
        call, _mistake = as_call(STARTER, TAKES)
        code, problems = resolve_references(call, [], "python", [{"slot": 0}, {"slot": 1}])
        assert problems == []
        reply = app.test_client().post("/exec", json={
            "code": textwrap.indent(code, "    "), "nodeType": NODE_TYPE, "file_path": inputs, "dataType": "outputs", "input_slots": [0, 1],
            "save_dataset": False, "document_rules": _rules(), "package_modules": {"root": str(PACKAGE / "sources"), "names": [MODULE]}}).get_json()
        assert reply["stderr"] == "" and reply["stdout"] == ["2 runs set up: root, wsm6. Nothing was started."]
        back = load_artifact(reply["output"]["path"])
    finally:
        api._isolation_state = previous
        release_connection()
    assert isinstance(back["runs"], pd.DataFrame) and back["runs"]["run"].tolist() == ["root", "wsm6"]
    assert isinstance(back["domains"], gpd.GeoDataFrame) and back["domains"].geom_type.tolist() == ["Polygon"] * 2
    assert {run: list(texts) for run, texts in back["files"].items()} == dict.fromkeys(
        ("root", "wsm6"), ["namelist.wps", "namelist.input", "run.json", "run_wrf.py"])


# ---------------------------------------------------------------------------
# The script of a run, with stand-ins for the programs
# ---------------------------------------------------------------------------

#: A stand-in for each program of WPS and WRF: it notes that it ran, asks for the files it reads, and leaves those of its own.
PROGRAM = '''#!{python} -I
import json, os, re, sys
from datetime import datetime, timedelta
from pathlib import Path

here, name = Path.cwd(), Path(sys.argv[0]).stem
run = json.loads((here / "run.json").read_text())
start = datetime.strptime(run["start"], "%Y-%m-%dT%H:%MZ")
domains = range(1, run["domains"] + 1)


def times(every):
    return [start + timedelta(hours=hour) for hour in range(0, run["hours"] + 1, every)]


with open(os.environ["STAND_INS"] + "/ran", "a") as ran:
    ran.write(run["run"] + " " + name + "\\n")
if (Path(os.environ["STAND_INS"]) / (name + "-fails")).exists():
    print("reading the data\\nFATAL: the soil has no temperature")
    sys.exit(3)
if name == "geogrid":
    assert (here / "WPS_GEOG").is_symlink() and (here / "geogrid/GEOGRID.TBL").exists()
    for d in domains:
        (here / "geo_em.d{{:02d}}.nc".format(d)).write_text(run["run"])
if name == "ungrib":
    grib = sorted(here.glob("GRIBFILE.*"))
    assert (here / "Vtable").exists() and [path.read_text() for path in grib] == [
        "{{:%Y-%m-%d %H}}".format(time) for time in times(3)], [path.read_text() for path in grib]
    for time in times(3):
        (here / "FILE:{{:%Y-%m-%d_%H}}".format(time)).write_text(run["run"])
if name == "metgrid":
    assert len(list(here.glob("geo_em.d*"))) == len(domains) and len(list(here.glob("FILE:*"))) == len(times(3))
    for d in domains:
        for time in times(3):
            (here / "met_em.d{{:02d}}.{{:%Y-%m-%d_%H:%M:%S}}.nc".format(d, time)).write_text("num_metgrid_levels = 41 ;")
if name in ("geogrid", "ungrib", "metgrid"):
    print("!  Successful completion of " + name + ".  !")
settings = (here / "namelist.input").read_text()
if name == "real":
    assert re.search(r"num_metgrid_levels\\s*= 41,", settings) and (here / "LANDUSE.TBL").exists()
    (here / "rsl.error.0000").write_text("d01 SUCCESS COMPLETE REAL_EM INIT")
if name == "wrf":
    pattern = re.search(r"history_outname\\s*= '(.*)'", settings).group(1)
    for d in domains:
        for time in times(run["everyHours"])[: None if run["run"] != "short" else -1]:
            (here / pattern.replace("<domain>", "{{:02d}}".format(d)).replace("<date>", "{{:%Y-%m-%d_%H:%M:%S}}".format(time))).write_text("rain")
    (here / "rsl.error.0000").write_text("d01 2030-01-01 SUCCESS COMPLETE WRF")
'''


class _Cluster:
    """A cluster's disk with WPS and WRF for stand-ins, where the folders of an ensemble's runs lie."""

    def __init__(self, root: Path):
        self.root, self.place = root, root / "place"
        program = PROGRAM.format(python=sys.executable)
        for name in ("WPS/geogrid.exe", "WPS/ungrib.exe", "WPS/metgrid.exe", "WRF/main/real.exe", "WRF/main/wrf.exe"):
            self._write(name, program, runs=True)
        for name in ("WPS/geogrid/GEOGRID.TBL.ARW", "WPS/metgrid/METGRID.TBL.ARW", "WPS/ungrib/Variable_Tables/Vtable.GFS", "WRF/run/LANDUSE.TBL",
                     "WRF/run/namelist.input", "land/GEOGRID"):
            self._write(name, "a table")
        self._write("bin/mpirun", '#!/bin/sh\nexec "$1"\n', runs=True)
        self._write("bin/ncdump", '#!/bin/sh\ncat "$2"\n', runs=True)
        self._write("place/site.json", json.dumps({
            "wps": str(root / "WPS"), "wrf": str(root / "WRF"), "land": str(root / "land"), "mpirun": [str(root / "bin" / "mpirun")]}))

    def _write(self, name: str, text: str, runs: bool = False) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if runs:
            path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def forecast(self, began: datetime, hours: int) -> None:
        """A forecast of GFS, each of whose files says the time it is of."""
        for hour in range(0, hours + 1, 3):
            self._write(f"place/gfs/{began:%Y%m%d}/gfs.t{began:%H}z.pgrb2.0p25.f{hour:03d}", f"{began + timedelta(hours=hour):%Y-%m-%d %H}")

    def take(self, files: dict[str, dict[str, str]]) -> None:
        """The folder of each run, as a person brings them."""
        for run, texts in files.items():
            for name, text in texts.items():
                self._write(f"place/runs/storm/{run}/{name}", text)

    def folder(self, run: str) -> Path:
        return self.place / "runs" / "storm" / run

    def start(self, run: str, cwd: Path | None = None, **queue: str) -> tuple[int, list[str], str]:
        """Start a run's script as a queue does: its code, the programs that ran for it, and what it said."""
        ran = self.root / "ran"
        ran.write_text("", encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-I", str(self.folder(run) / "run_wrf.py")], cwd=cwd or self.folder(run), capture_output=True, text=True, timeout=120,
            env={"PATH": f"{self.root / 'bin'}:/usr/bin:/bin", "STAND_INS": str(self.root), **(queue or {"SLURM_JOB_ID": "45", "SLURM_NTASKS": "8"})})
        programs = [line.split() for line in ran.read_text(encoding="utf-8").splitlines()]
        assert {name for name, _program in programs} <= {run}, programs
        return done.returncode, [program for _name, program in programs], done.stdout + done.stderr


ALL = ["geogrid", "ungrib", "metgrid", "real", "wrf"]


@pytest.fixture()
def cluster(tmp_path, node):
    """A cluster with a forecast of three days, and the folders of an ensemble on it."""
    made = _Cluster(tmp_path)
    made.forecast(datetime(2022, 3, 31), 72)
    made.take(node(_with(
        {"name": "longer", "from": "mrf", "period": {"hours": 72}}, {"name": "sparse", "from": "root", "output": {"everyHours": 5}},
        {"name": "short", "from": "root"}, {"name": "eco", "from": "root", "boundaryData": "ECMWF"},
    ))["files"])
    return made


def test_a_run_prepares_its_data_once_and_those_that_come_from_it_take_it(cluster):
    code, programs, said = cluster.start("root")
    assert (code, programs) == (0, ALL), said
    assert "job 45: storm/root, 48 hours from 2022-03-31T00:00Z, Kessler, Kain-Fritsch, MYNN3, MM5, Noah-MP" in said
    assert "levels: the data has 41, and the settings now say so" in said and "the run is whole: 147 files" in said
    made = sorted(path.name for path in cluster.folder("root").glob("root_d*"))
    assert made[0] == "root_d01_2022-03-31_00:00:00.nc" and made[-1] == "root_d03_2022-04-02_00:00:00.nc" and len(made) == 3 * 49

    # Other schemes: the model alone. And so two steps down the line, from a run that took its own data.
    for run in ("mrf", "mrf-bmj"):
        assert cluster.start(run)[:2] == (0, ["real", "wrf"])
    # Other dates: the land alone is taken, from a run that took it too.
    code, programs, said = cluster.start("longer")
    assert (code, programs) == (0, ALL[1:]) and "taken from mrf: geogrid" in said, said
    # Fewer files of output, each counted.
    assert "the run is whole: 30 files" in cluster.start("sparse")[2]
    code, _programs, said = cluster.start("short")
    assert code == 1 and "the model left out 3 of its 147 files, the first short_d01_2022-04-02_00:00:00.nc" in said


def test_a_second_start_writes_into_no_other_runs_files(cluster):
    cluster.start("root")
    cluster.start("wsm6")
    # Its settings changed by hand, so that it prepares its own land where a link to root's was.
    settings = cluster.folder("wsm6") / "namelist.wps"
    settings.write_text(re.sub(r"(i_parent_start\s*= 1, )16", r"\g<1>17", settings.read_text(encoding="utf-8")), encoding="utf-8")
    code, programs, said = cluster.start("wsm6")
    assert (code, programs) == (0, ["geogrid", "metgrid", "real", "wrf"]), said
    lands = {run: (cluster.folder(run) / "geo_em.d01.nc") for run in ("root", "wsm6")}
    assert {run: path.read_text(encoding="utf-8") for run, path in lands.items()} == {"root": "root", "wsm6": "wsm6"}
    assert not lands["wsm6"].is_symlink()


def test_a_run_whose_parent_has_not_begun_waits_for_nobody(cluster):
    code, programs, said = cluster.start("bmj")
    assert (code, programs) == (0, ALL) and "taken from root: nothing, since its data is another or not prepared yet" in said


def test_a_start_between_two_forecasts_reads_the_one_that_began_before(cluster, node):
    """GFS begins a forecast every 6 hours, and a run can begin at 03 GMT. The stand-in checks the time each file is of."""
    cluster.take(node(_document(period={"start": "2022-03-31T03:00Z", "hours": 24}, runs=[{"name": "early"}]))["files"])
    assert cluster.start("early")[:2] == (0, ALL)


def test_a_queue_that_starts_it_elsewhere_says_where_it_was_handed_over(cluster):
    """As PBS does, in the home folder."""
    assert cluster.start("root", cwd=cluster.root, PBS_JOBID="7.server", PBS_O_WORKDIR=str(cluster.folder("root")))[:2] == (0, ALL)
    code, programs, said = cluster.start("root", cwd=cluster.root, JOB_ID="7")
    assert (code, programs) == (1, []) and "There is no run.json in" in said and "hand the script over from the run's folder" in said


def test_no_person_starts_it_and_every_queue_holds_it(cluster):
    code, programs, said = cluster.start("root", HOME="/")
    assert (code, programs) == (1, []) and "A queue starts this script, and not a person" in said
    lines = (cluster.folder("root") / "run_wrf.py").read_text(encoding="utf-8").splitlines()
    options = lines[1:lines.index('"""One run of WRF, in the run\'s own folder: its land and weather data first, then the model.')]
    assert lines[0].startswith("#!") and {"#SBATCH --hold", "#PBS -h", "#BSUB -H", "#$ -h"} <= set(options)
    assert all(line.startswith(("#SBATCH ", "#PBS ", "#BSUB ", "#$ ")) for line in options)


def test_what_stops_it_is_said_before_the_model(cluster):
    code, programs, said = cluster.start("eco")
    assert (code, programs) == (1, []) and "this script prepares boundary data of GFS alone, and the run asks for ECMWF" in said

    missing = cluster.place / "gfs" / "20220331" / "gfs.t00z.pgrb2.0p25.f009"
    missing.unlink()
    code, programs, said = cluster.start("root")
    assert (code, programs) == (1, []) and f"1 of the 17 files of boundary data are not there, the first {missing}." in said
    cluster.forecast(datetime(2022, 3, 31), 72)

    (cluster.root / "metgrid-fails").touch()
    code, programs, said = cluster.start("root")
    assert (code, programs) == (1, ALL[:3]) and said.rstrip().endswith("metgrid: failed with code 3. Its last lines:\nreading the data\nFATAL: the soil has no temperature")
