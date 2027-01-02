"""``curio.weather-simulations@1``: an ensemble of runs of the weather model WRF,
set up from one document by the package's one node, WRF Settings.

The proof is what ProWis's own code returned, recorded once
(``fixtures/prowis/``, see its ``ATTRIBUTION.md``):

- **Its settings files,** for the first run of its paper, each of the 20 options
  of its menus in turn and both sources of boundary data. The node writes the
  same settings but for the ones named here (:func:`_agreed`).
- **Its domains,** for the boxes that it leaves in three places, once it has moved
  the drawn ones to the model's points: the same whole numbers and the same middle.
  A box as it was drawn is covered to half a cell, which ProWis's own are not: it
  measures the width of the first along its south side.
- **The steps left to run,** in 13 cases of a run and the one it comes from: the
  same programs, and the same output taken from the other run.

The node knows no place. A made-up storm north of the equator and east of
Greenwich, whose boxes come as a layer in metres and whose hours are on a clock
two hours from GMT, is checked with pyproj and by hand.

What WRF stops at is checked by its own rules, in its own single precision where
that matters: the step of the model, the levels of air and the processes.

The node runs as a run runs it: its document made the call of its package's
function, the rules checked, the package's module staged. The script of a run
is started with stand-ins for the programs of WPS and WRF, which leave small
files. No model is here, and nothing is downloaded.
"""

from __future__ import annotations

import importlib
import json
import math
import os
import re
import shutil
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


def _left(place: str) -> list[list[float]]:
    """The boxes of a place as ProWis leaves them on its map: west, south, east, north."""
    return [[domain[name] for name in ("nw_lon", "se_lat", "se_lon", "nw_lat")] for domain in DRAWN[place]["domains"]]


def _document(**changes) -> dict:
    """The ensemble the files of ProWis are of: its paper's first run, and four that come from it."""
    return {
        "period": {"start": "2022-03-31T00:00Z", "hours": 48},
        "domains": {"cellSize": 18000, "boxes": _left("three nested, 18 km")},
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


#: What the node prints of the runs with MYNN3 that WRF 4.8.1 can crash.
NO_SNOW = ("WRF 4.8.1 can crash at random with MYNN3 and a microphysics that has no snow of its own: {}. To fix it, add the line sqs(k) = zero below "
           "sqi(k) = zero in its phys/MYNN-EDMF/WRF/module_bl_mynnedmf_driver.F90, and compile it again.")


def _rules() -> dict:
    return json.loads((PACKAGE / "grammars" / "wrf-ensemble.schema.json").read_text(encoding="utf-8"))


@pytest.fixture()
def module(tmp_path_factory):
    """While the test runs, the package's module imports by name, as in a run. It is gone after it, as after a run."""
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
    """What the node writes otherwise than ProWis: no folder of one machine, a file for each hour named after its run and
    its hour, the edges that only the first domain has written out, and the words of WRF 4.8.1."""
    return {
        "share.opt_output_from_geogrid_path": (["/runs/run_1/GEOGRID_OUT"], None),
        "geogrid.geog_data_path": (["../Build_WRF/WPS_GEOG"], ["./WPS_GEOG"]),
        "metgrid.opt_output_from_metgrid_path": (["/runs/run_1/METGRID_OUT"], None),
        "time_control.frames_per_outfile": ([1000] * 3, [1] * 3),
        "time_control.adjust_output_times": (None, [True]),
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
def test_boxes_as_prowis_leaves_them_give_its_domains(node, place):
    cell, domains = DRAWN[place]["cell"], DRAWN[place]["domains"]
    got = node(_document(domains={"cellSize": cell, "boxes": _left(place)}, runs=[{"name": "root"}]))
    said = _settings(got["files"]["root"]["namelist.wps"])
    for ours, theirs in (("e_we", "e_we"), ("e_sn", "e_sn"), ("i_parent_start", "i_parent"), ("j_parent_start", "j_parent")):
        assert said[f"geogrid.{ours}"] == [domain[theirs] for domain in domains], ours
    first = domains[0]
    assert {name: said[f"geogrid.{name}"] for name in ("ref_lat", "ref_lon", "truelat1", "stand_lon", "ref_x", "ref_y", "dx", "dy")} == {
        "ref_lat": [first["ref_lat"]], "ref_lon": [first["ref_lon"]], "truelat1": [first["ref_lat"]], "stand_lon": [first["ref_lon"]],
        "ref_x": [first["ref_x"]], "ref_y": [first["ref_y"]], "dx": [cell], "dy": [cell]}
    # The layer shows each where the model puts it, less than 2 km from where ProWis draws it.
    for outline, box in zip(got["domains"].geometry, _left(place)):
        assert max(abs(a - b) for a, b in zip(outline.bounds, box)) * 111 < 2, outline
    assert got["domains"]["resolution"].tolist() == [cell / 3 ** n for n in range(len(domains))]


def _on_the_models_map(got):
    """The point of a longitude and a latitude on the map that the settings of *got* say, in m: a sphere's Mercator, true at its middle."""
    from pyproj import Transformer

    said = _settings(got["files"]["root"]["namelist.wps"])
    lat, lon = said["geogrid.truelat1"][0], said["geogrid.stand_lon"][0]
    return Transformer.from_crs("+proj=longlat +R=6370000", f"+proj=merc +lat_ts={lat} +lon_0={lon} +R=6370000", always_xy=True).transform


@pytest.mark.parametrize(("cell", "boxes"), [
    (18000, DRAWN["three nested, 18 km"]["boxes"]),
    (27000, [[140, -45, 155, -10], [144, -40, 150, -20]]),
    (12000, [[-10, 35, 30, 70], [0, 45, 20, 62], [5, 50, 12, 58]]),
    (15000, [[95, -12, 120, 12], [100, -5, 110, 5]]),
], ids=["as-drawn-in-prowis", "a-tall-one", "far-north", "over-the-equator"])
def test_a_box_is_covered_as_it_was_drawn(node, cell, boxes):
    got = node(_document(domains={"cellSize": cell, "boxes": boxes}, runs=[{"name": "root"}]))
    to_map, around = _on_the_models_map(got), [cell, cell, cell / 3]
    for box, outline, most in zip(boxes, got["domains"].geometry, around):
        corners = [(*to_map(*one[:2]), *to_map(*one[2:])) for one in (box, outline.bounds)]
        # Each side is on the nearest point of the domain around it, and the first has the nearest whole number of cells.
        assert max(abs(a - b) for a, b in zip(*corners)) <= most / 2 + 1, (box, outline.bounds)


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


PREPARATION = ["geogrid", "ungrib", "metgrid"]


def _run_of_prowis(folder: Path, run: dict) -> dict:
    """The folder of a run of ProWis's, with the two files that say what it asks for. Gives its ``run.json``."""
    start, end = (datetime.strptime(run[name], "%Y-%m-%d_%H:%M:%S") for name in ("start", "end"))
    domains = STEPS["domains"][run["domains"]]
    said = {"start": f"{start:%Y-%m-%dT%H:%M}Z", "end": f"{end:%Y-%m-%dT%H:%M}Z", "hours": int((end - start).total_seconds() // 3600),
            "boundaryData": run["source"], "domains": [[e_we, e_sn] for _lon, _lat, e_we, e_sn, _i, _j in domains]}
    folder.mkdir()
    (folder / "run.json").write_text(json.dumps(said), encoding="utf-8")
    (folder / "namelist.wps").write_text(f"&share\n/\n\n&geogrid\n domains = {domains},\n/\n", encoding="utf-8")
    return said


def _prepare(script, folder: Path, run: dict, programs=PREPARATION) -> None:
    """What *programs* leave in the folder of a run when they have come to their end."""
    for name in programs:
        for file in script.files_of(run)[name]:
            (folder / file).write_text(name, encoding="utf-8")
    script.write_down(folder, script.asks_of(folder, run), programs)


@pytest.mark.parametrize("case", STEPS["cases"], ids=[case["case"] for case in STEPS["cases"]])
def test_a_run_runs_the_programs_that_prowis_runs_and_takes_the_rest(script, tmp_path, case):
    here, parent, takes = tmp_path / "run", tmp_path / "parent", []
    run = _run_of_prowis(here, case["run"])
    if case["parent"]:
        _prepare(script, parent, _run_of_prowis(parent, case["parent"]))
        takes = script.take(parent, here, script.asks_of(here, run), script.files_of(run), PREPARATION)
    left = script.steps_left(takes)
    assert [*left, "real", "wrf"] == case["runs"]
    assert ("ungrib" in takes and "metgrid" in left) == case["links the parent's Ungrib output"]
    # What the first program left reads is there: each is left to run, or taken.
    assert set(left) | set(takes) == set(PREPARATION)
    assert all((here / file).exists() == (name in takes) for name in PREPARATION for file in script.files_of(run)[name])


def test_a_run_prepares_what_the_other_run_has_not_finished(script, tmp_path):
    case = STEPS["cases"][0]["run"]
    here = tmp_path / "run"
    run = _run_of_prowis(here, case)
    asks, files = script.asks_of(here, run), script.files_of(run)
    for done, left in (([], PREPARATION), (["geogrid", "ungrib"], ["metgrid"]), (["metgrid"], [])):
        parent = tmp_path / f"parent-{len(done)}-{len(left)}"
        _prepare(script, parent, _run_of_prowis(parent, case), done)
        assert script.take(parent, here, asks, files, PREPARATION) == done and script.steps_left(done) == left


def test_a_taken_file_stays_and_one_made_anew_meanwhile_is_not_taken(script, tmp_path, monkeypatch):
    here, parent = tmp_path / "run", tmp_path / "parent"
    run = _run_of_prowis(here, STEPS["cases"][0]["run"])
    asks, files = script.asks_of(here, run), script.files_of(run)
    _prepare(script, parent, _run_of_prowis(parent, STEPS["cases"][0]["run"]))
    assert script.take(parent, here, asks, files, PREPARATION) == PREPARATION
    land = files["geogrid"][0]
    assert os.path.samefile(here / land, parent / land) and not (here / land).is_symlink()
    (parent / land).unlink()
    assert (here / land).read_text(encoding="utf-8") == "geogrid"

    # A disk of its own for each run: a copy. And a run that begins to make its land anew as it is taken: its weather alone.
    _prepare(script, parent, run)
    beside = os.link

    def no_second_name(*_names):
        raise OSError(18, "Invalid cross-device link")

    def begins_anew(source, name):
        beside(source, name)
        script.write_down(parent, asks, ["ungrib"])

    monkeypatch.setattr(os, "link", no_second_name)
    assert script.take(parent, here, asks, files, PREPARATION) == PREPARATION
    assert not os.path.samefile(here / land, parent / land) and (here / land).read_text(encoding="utf-8") == "geogrid"
    monkeypatch.setattr(os, "link", begins_anew)
    assert script.take(parent, here, asks, files, PREPARATION) == ["ungrib"]


def test_a_run_has_nothing_to_give_of_what_it_is_taking(script, tmp_path, monkeypatch):
    """Its files change one by one from other settings to its own, and another run may come for them, or the queue end it."""
    case = STEPS["cases"][0]["run"]
    here, parent = tmp_path / "run", tmp_path / "parent"
    before = _run_of_prowis(here, case)
    now = _run_of_prowis(parent, {**case, "start": "2022-03-31_06:00:00", "end": "2022-04-02_06:00:00"})
    _prepare(script, here, before)
    _prepare(script, parent, now)
    old, asks, files, beside, given = script.asks_of(here, before), script.asks_of(here, now), script.files_of(now), os.link, []

    def watched(source, name):
        given.append(script.ready(here, old, script.files_of(before)))
        if len(given) == 20:
            raise KeyboardInterrupt  # its time is over
        beside(source, name)

    monkeypatch.setattr(os, "link", watched)
    left = script.steps_left(script.ready(here, asks, files))
    with pytest.raises(KeyboardInterrupt):
        script.take(parent, here, asks, files, left)
    # The land is the same for both, and the rest is nobody's until all of it is there.
    assert left == PREPARATION[1:] and given == [PREPARATION[:1]] * 20
    assert script.ready(here, old, script.files_of(before)) == script.ready(here, asks, files) == PREPARATION[:1]


def test_the_model_runs_on_as_many_processes_as_its_domains_have_room_for(script, capsys):
    """WRF lays 8 as 2 by 4, and gives each 10 points of every domain at least, both ways."""
    assert [script.mesh(number) for number in (1, 2, 7, 8, 12, 16, 24, 32)] == [(1, 1), (1, 2), (1, 7), (2, 4), (3, 4), (4, 4), (4, 6), (4, 8)]
    large, small = {"domains": [[67, 66], [112, 88]]}, {"domains": [[67, 66], [31, 28]]}
    command = lambda run, *mpirun, tasks=8, settings="": script.command_of(list(mpirun), run, tasks, settings)  # noqa: E731
    assert command(large, "mpirun", "-np", "{processes}") == ["mpirun", "-np", "8"] and capsys.readouterr().out == ""
    assert command(small, "srun", "--ntasks={processes}") == ["srun", "--ntasks=4"]
    assert "processes: 4 of the job's 8, as WRF gives each one 10 points of every domain at least, both ways" in capsys.readouterr().out
    assert command({"domains": [[11, 11]]}, "{processes}") == ["1"]
    assert script.command_of("mpirun -np {processes}", small, 8, "") == ["mpirun", "-np", "4"]
    # A number of the site's own, and a mesh of the run's own, are left as they are.
    capsys.readouterr()
    assert command(small, "mpirun", "-np", "6") == command(small, "mpirun", "-np", 6) == ["mpirun", "-np", "6"]
    assert command(small, "mpirun", "{processes}", settings="&domains\n nproc_x                 = 1,\n/") == ["mpirun", "8"]
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit):
        command(small, "mpirun", "-np", "{processes}", tasks=None)
    assert "The queue does not say how many processes the job has: write a number for {processes} in site.json's mpirun" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# The lines of a document
# ---------------------------------------------------------------------------

def test_every_run_in_full(node, capsys):
    """The ensemble that the map of ProWis shows: a run has all that the one it comes from has, and its own words."""
    runs = node(_document())["runs"]
    assert capsys.readouterr().out == "5 runs set up: root, wsm6, bmj, mrf, mrf-bmj. Nothing was started.\n" + NO_SNOW.format("root, bmj") + "\n"
    shared = {"hours": 48, "start": "2022-03-31T00:00+00:00", "end": "2022-04-02T00:00+00:00", "boundaryData": "GFS", "levels": 45, "everyHours": 1,
              "surfaceLayer": "MM5", "landSurface": "Noah-MP"}
    assert list(runs.columns) == ["run", "from", "microphysics", "cumulus", "boundaryLayer", "surfaceLayer", "landSurface", "start", "end", "hours",
                                  "boundaryData", "levels", "everyHours", "namelist", "description"]
    assert [(r["run"], r["from"] if isinstance(r["from"], str) else None, r["microphysics"], r["cumulus"], r["boundaryLayer"]) for _, r in runs.iterrows()] == [
        ("root", None, "Kessler", "Kain-Fritsch", "MYNN3"), ("wsm6", "root", "WSM6", "Kain-Fritsch", "MYNN3"), ("bmj", "root", "Kessler", "BMJ", "MYNN3"),
        ("mrf", "root", "Kessler", "Kain-Fritsch", "MRF"), ("mrf-bmj", "mrf", "Kessler", "BMJ", "MRF")]
    assert all((runs[name] == value).all() for name, value in shared.items())
    assert runs["namelist"].isna().all() and runs["description"].isna().all()


#: Ten levels of a document's own, from the ground to the top.
ETA = [1, 0.99, 0.95, 0.9, 0.8, 0.65, 0.5, 0.3, 0.15, 0]


def test_a_line_changes_more_than_schemes_and_the_order_of_the_lines_does_not_matter(node):
    lines = [
        {"name": "finer", "from": "damped", "domains": {"levels": 60}, "output": {"everyHours": 3}},
        {"name": "damped", "from": "root", "namelist": {"dynamics": {"w_damping": 1, "khdif": [0, 1, 2]}}, "description": "Steadier over steep hills"},
        {"name": "steady", "from": "damped", "domains": {"levels": 10}, "namelist": {"dynamics": {"w_damping": 0}, "domains": {"time_step": 90, "eta_levels": ETA}}},
    ]
    got = node(_with(*lines))
    runs = got["runs"].set_index("run")
    assert runs.loc["finer", ["levels", "everyHours"]].tolist() == [60, 3] and runs.loc[["damped", "steady"], "levels"].tolist() == [45, 10]
    # Each has the settings of the run it comes from, its own over them.
    assert {name: json.loads(runs.loc[name, "namelist"]) for name in ("damped", "finer", "steady")} == {
        "damped": {"dynamics": {"w_damping": 1, "khdif": [0, 1, 2]}}, "finer": {"dynamics": {"w_damping": 1, "khdif": [0, 1, 2]}},
        "steady": {"dynamics": {"w_damping": 0, "khdif": [0, 1, 2]}, "domains": {"time_step": 90, "eta_levels": ETA}}}
    assert runs.loc["damped", "description"] == "Steadier over steep hills"

    root, damped, finer, steady = (_settings(got["files"][name]["namelist.input"]) for name in ("root", "damped", "finer", "steady"))
    changed = lambda run: {name: run[name] for name in {**root, **run} if run.get(name) != root.get(name)}  # noqa: E731
    named = lambda name: {"time_control.history_outname": [f"{name}_d<domain>_<date>.nc"]}  # noqa: E731
    assert changed(damped) == {**named("damped"), "dynamics.w_damping": [1], "dynamics.khdif": [0, 1, 2]}
    assert changed(finer) == {**named("finer"), "dynamics.w_damping": [1], "dynamics.khdif": [0, 1, 2], "domains.e_vert": [60] * 3,
                              "time_control.history_interval": [180] * 3}
    # A time step of its own, and a list that is no list of domains.
    assert changed(steady) == {**named("steady"), "dynamics.khdif": [0, 1, 2], "domains.time_step": [90], "domains.e_vert": [10] * 3, "domains.eta_levels": ETA}


def test_a_whole_number_written_with_a_point_is_written_whole(node):
    """The rules take 45.0 for a whole number, and WRF reads no point in one."""
    text = json.dumps(_document(runs=[{"name": "root"}], output={"everyHours": 2})).replace('"everyHours": 2', '"everyHours": 2.0')
    got = node(text.replace('"cellSize": 18000', '"cellSize": 18000.0, "levels": 50.0').replace('"hours": 48', '"hours": 48.0'))
    settings = got["files"]["root"]["namelist.input"]
    assert re.findall(r" (e_vert|history_interval|run_hours|dx) +=(.*),\n", settings) == [
        ("run_hours", " 48"), ("history_interval", " 120, 120, 120"), ("e_vert", " 50, 50, 50"), ("dx", " 18000")]
    assert json.loads(got["files"]["root"]["run.json"])["everyHours"] == 2 and ".0" not in got["files"]["root"]["run.json"]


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


def test_the_step_of_the_model_is_the_longest_that_wrf_takes(node, module):
    """6 s for each km of the coarsest cell, in whole seconds, or in hundredths below one. WRF divides them again, in
    single precision, and stops above 6 (``dyn_em/start_em.F``)."""
    import numpy as np

    said = _settings(node(_document(runs=[{"name": "root"}]))["files"]["root"]["namelist.input"])
    assert [said[f"domains.{name}"] for name in ("time_step", "time_step_fract_num", "time_step_fract_den")] == [[108], [0], [1]]
    step = importlib.import_module(f"{MODULE}.namelists")._time_step
    assert {cell: tuple(step(cell).values()) for cell in (27000, 3000, 1250, 3333, 500, 166, 100, 10)} == {
        27000: (162, 0, 1), 3000: (18, 0, 1), 1250: (7, 0, 1), 3333: (19, 0, 1), 500: (3, 0, 1), 166: (0, 99, 100), 100: (0, 59, 100), 10: (0, 5, 100)}
    single = np.float32
    for cell in [*range(10, 50_001), *(round(seconds * 1000 / 6, digits) for seconds in range(1, 300) for digits in range(1, 14))]:
        whole, parts, of = step(cell).values()
        seconds, km = single(whole) + single(parts) / single(of), single(cell) / single(1000)
        assert 0 < seconds and seconds / km <= single(6), (cell, whole, parts)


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
    """Both boxes as a layer, the smaller first as it was drawn last, in metres of a European system, where the parallels of
    their sides are curves."""
    import geopandas as gpd
    from shapely import segmentize
    from shapely.geometry import box

    areas = [segmentize(box(*ends), 0.05) for ends in (INNER, OUTER)]
    return gpd.GeoDataFrame({"resolution": [None, CELL], **columns}, geometry=areas, crs=4326, index=[0, 0]).to_crs(crs)


STARTER = (PACKAGE / "sources" / "wrf-settings.json").read_text(encoding="utf-8")


def test_the_dates_and_the_boxes_of_two_inputs_set_up_a_storm_anywhere(node):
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
        "domains": [list(points) for points in zip(said["domains.e_we"], said["domains.e_sn"])],
        "physics": runs.loc[1, ["microphysics", "cumulus", "boundaryLayer", "surfaceLayer", "landSurface"]].to_dict()}

    # On the model's own map each outline is whole cells wide and tall, and the second begins on a point of the first.
    to_map = _on_the_models_map(got)
    outlines = [[*to_map(*row.geometry.bounds[:2]), *to_map(*row.geometry.bounds[2:])] for row in domains.itertuples()]
    for (west, south, east, north), row in zip(outlines, domains.itertuples()):
        assert (east - west, north - south) == pytest.approx((row.cells_east * row.resolution, row.cells_north * row.resolution), abs=1)
    assert outlines[1][0] - outlines[0][0] == pytest.approx((domains["i_parent_start"][1] - 1) * CELL, abs=1)
    assert outlines[1][1] - outlines[0][1] == pytest.approx((domains["j_parent_start"][1] - 1) * CELL, abs=1)
    # Each lies where it was drawn, to half a cell of 9 km.
    for drawn, outline in zip((OUTER, INNER), outlines):
        assert [*to_map(*drawn[:2]), *to_map(*drawn[2:])] == pytest.approx(outline, abs=CELL / 2 + 1)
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
    # Times of a zone that puts its clock forward in between: a day is 24 hours, and its end one hour later on that clock.
    zone = lambda time: pd.Timestamp(time, tz="Europe/Warsaw")  # noqa: E731
    for last in ({"end": None, "hours": 24}, {"end": zone("2030-03-31T05:00")}):
        got = node(STARTER, _event(start=zone("2030-03-30T04:00"), **last), boxes)
        assert ends(got) == [24, "2030-03-30_03:00:00"] and got["runs"].loc[0, "end"] == "2030-03-31T04:00+01:00"
        assert _settings(got["files"]["root"]["namelist.wps"])["share.end_date"][0] == "2030-03-31_03:00:00"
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


def _across_180():
    """Two boxes around a place on the line of 180 degrees, in metres of a system that knows no such line."""
    import geopandas as gpd
    from pyproj import Transformer
    from shapely.geometry import box

    x, y = Transformer.from_crs(4326, 3832, always_xy=True).transform(179.5, -17.5)
    boxes = [box(x - wide, y - wide, x + wide, y + wide) for wide in (400_000, 200_000)]
    return gpd.GeoDataFrame({"resolution": [CELL, None]}, geometry=boxes, crs=3832)


def test_boxes_across_the_line_of_180_degrees(node):
    """In degrees each corner of them is at one end of the map or the other."""
    got = node(STARTER, _event(), _across_180())["domains"]
    # 800 and 400 km of that map, whose degrees are 111.3 km, to the nearest whole cells, and the middle is where it was.
    assert (got["east"] - got["west"]).tolist() == pytest.approx([7.19, 3.59], abs=0.1)
    assert [(lon + 180) % 360 - 180 for lon in (got["east"] + got["west"]) / 2] == pytest.approx([179.5] * 2, abs=0.05)
    assert got["resolution"].tolist() == [CELL, CELL / 3]


def test_boxes_in_degrees_across_that_line_go_on_past_it_or_are_cut_there(node):
    """Cut in two is how the standard of GeoJSON has them (RFC 7946, 3.1.9)."""
    import geopandas as gpd
    from shapely.geometry import MultiPolygon, box

    def domains(shapes, crs=4326):
        got = node(STARTER, _event(), gpd.GeoDataFrame({"resolution": [18000, None]}, geometry=shapes, crs=crs))["domains"]
        return got[["cells_east", "cells_north", "i_parent_start", "j_parent_start"]].values.tolist(), [end % 360 for end in (*got["west"], *got["east"])]

    past = [box(174, -22, 186, -13), box(176.5, -19.5, 182.5, -15.5)]
    cut = [MultiPolygon([box(west, south, 180, north), box(-180, south, east - 360, north)]) for west, south, east, north in (one.bounds for one in past)]
    points, ends = domains(past)
    assert points == [[71, 56, 1, 1], [105, 75, 16, 17]] and ends == pytest.approx([173.97, 176.52, 186.03, 182.46], abs=0.01)
    for shapes, crs in ((cut, 4326), (past, 4269), (past, 4272)):  # the last two: degrees of another datum
        assert domains(shapes, crs) == (points, pytest.approx(ends, abs=0.01)), crs


def test_the_box_around_an_area_goes_by_its_sides(node):
    """A straight side in metres is a curve in degrees, which reaches farther north than its corners do."""
    import geopandas as gpd
    from shapely.geometry import box

    areas = gpd.GeoDataFrame({"resolution": [27000, None]}, crs=5070, geometry=[
        box(-2_300_000, 200_000, 2_300_000, 3_100_000), box(-600_000, 2_000_000, 600_000, 3_000_000)])
    got = node(STARTER, _event(), areas)
    to_map = _on_the_models_map(got)
    for area, outline in zip(areas.geometry.segmentize(5_000).to_crs(4326), got["domains"].geometry):
        sides, ours = [(*to_map(*ends[:2]), *to_map(*ends[2:])) for ends in (area.bounds, outline.bounds)]
        assert max(abs(a - b) for a, b in zip(sides, ours)) <= 27_000 / 2 + 1000, outline.bounds
    assert got["domains"]["north"][0] > 50.9 > 47.6 > areas.geometry[:1].to_crs(4326).total_bounds[3]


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
    (lambda: _event(end=None, hours=math.inf), _boxes, "period.hours: inf is not a whole number"),
    (lambda: _event(end=None, hours=1e300), _boxes, "every run: period: it leaves the years 1 to 9999"),
    (lambda: _event(end="2030-01-10T06:00+02:00"), _boxes,
     "every run: period: 25 hours do not end on a time of the boundary data, which comes every 3 hours"),
    (lambda: _event(end="2030-02-09T05:00+02:00"), _boxes,
     "every run: period: 744 hours are more than the 381 that a forecast of boundary data has from 03:00 GMT on"),
    (_boxes, _boxes, "period: the table has 2 rows. It takes one, with start, and end or hours"),
    (lambda: {"title": "A storm", "start": "2030-01-09T05:00+02:00", "hours": 24}, _boxes, "period: there is no 'title' here. It takes end, hours, start"),
    (_event, _event, "domains.boxes: it takes a list of boxes, or a layer of areas, and not a DataFrame"),
    (_event, lambda: _boxes().set_crs(None, allow_override=True), "domains.boxes: the layer does not say which coordinate system it is in"),
    (_event, lambda: _boxes().iloc[[0, 1, 0, 1]], "domains.boxes: the layer has 4 areas. It takes up to 3, each inside the one before"),
    (_event, lambda: _boxes().iloc[:0], "domains.boxes: the layer has no areas. It takes up to 3, each inside the one before"),
    (_event, lambda: _boxes().set_geometry(_boxes().centroid), "domains.boxes: the layer has points or lines. Each box is an area"),
    (_event, lambda: _boxes().drop(columns="resolution"), "domains: 'cellSize' is missing, and the boxes bring none in a column resolution"),
    (_event, lambda: _across_180().to_crs(4326),
     "domains.boxes: an area of the layer is 356 degrees wide, and the most is 180. One that crosses the line of 180 degrees goes on past it, "
     "as from 174 to 186, or is cut there in two"),
    (_event, lambda: _boxes(resolution=[9, 9]), "domains.boxes: the column resolution gives a cell of 9 m, and the smallest is 10 m"),
], ids=["no-clock", "no-time", "a-number", "two-rows", "no-row", "no-start", "no-end", "half-hours", "no-end-of-hours", "ages", "25-hours", "a-month", "a-layer-for-the-dates",
        "a-dict-with-more", "no-layer", "no-system", "four-areas", "no-area", "points", "no-cell", "around-the-world", "a-cell-in-km"])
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
    (_document(period={"start": "2022-03-31T03:00Z", "hours": 384}), [
        "every run: period: 384 hours are more than the 381 that a forecast of boundary data has from 03:00 GMT on"]),
    (_document(period={"start": "9999-12-31T00:00Z", "hours": 48}), ["every run: period: it leaves the years 1 to 9999"]),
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
    (_document(domains={"cellSize": 18000, "boxes": [[-44.05, -23.05, -44, -23], [-44.03, -23.03, -44.01, -23.01]]}), [
        "domains.boxes: box 1 holds 0 by 0 cells of 18 km, and WRF needs 10 each way: draw it larger, or take smaller cells"]),
    (_document(domains={"cellSize": 18, "boxes": [[-50, -27.5, -38, -17]]}), [
        "domains.boxes: box 1 holds 68,551 by 64,929 cells of 18 m, and the most here are 5,000 each way: take larger cells"]),
    (_with({"name": "a", "from": "root", "domains": {"levels": 30}}), ["a: domains.levels: WRF cannot fill the air up to its top with 30. It takes 44 or more"]),
    (_with({"name": "a", "from": "root", "domains": {"levels": 30}, "namelist": {"dynamics": {"zdamp": "x"}, "domains": {"feedback": 1.5}}}), [
        'a: namelist: zdamp takes a number, and not "x"', "a: namelist: feedback takes a whole number, and not 1.5",
        "a: domains.levels: WRF cannot fill the air up to its top with 30. It takes 44 or more"]),
    (_document(domains={"cellSize": 18000, "boxes": [_left("three nested, 18 km")[0], [-44.3, -23.3, -43.9, -22.9], [-44.2, -23.2, -44, -23]]},
               namelist={"dynamics": {"zdamp": [5000, 5000, 4000]}}), [
        "domains.boxes: box 2 holds 9 by 9 cells of 6 km, and WRF needs 10 each way: draw it larger, or take smaller cells"]),
    (_with({"name": "a", "from": "root", "namelist": {"domains": {"dzbot": 5}}}), [
        "a: domains.levels: WRF cannot fill the air up to its top with 45. It takes 68 or more"]),
    (_with({"name": "a", "from": "root", "namelist": {"domains": {"eta_levels": [1, 0.6, 0.3, 0]}}}), [
        "a: namelist: eta_levels takes a number for each of the 45 levels, from 1 at the ground down to 0 at the top"]),
], ids=["a-pair", "a-pair-by-the-run-it-comes-from", "from-nowhere", "a-circle", "from-itself", "two-of-a-name", "between-two-times", "an-end-before",
        "no-length", "past-the-end-of-a-forecast", "past-the-last-year", "a-start-after-the-end", "a-box-that-leaves", "a-box-the-wrong-way-round",
        "a-box-at-the-pole", "a-small-box", "a-box-at-the-side", "a-box-smaller-than-a-cell", "a-cell-in-km", "30-levels", "30-levels-and-wrong-settings", "three-values-and-a-small-second-box",
        "a-thin-lowest-level", "four-levels-for-45"])
def test_what_wrf_would_refuse_stops_here(node, document, says):
    assert _refusal(node, document) == says


def test_the_levels_are_those_that_wrf_can_lay(module):
    """By a word for word port of ``levels`` in WRF 4.8.1's ``dyn_em/module_initialize_real.F``, in its single precision."""
    import numpy as np

    single, reaches = np.float32, importlib.import_module(f"{MODULE}.levels").reaches

    def stops(e_vert, ptop=5000, dzmax=1000, dzbot=50, dzstretch_s=1.3, dzstretch_u=1.1):
        nlev, (ptop, dzmax, dz, s, u) = e_vert - 1, map(single, (ptop, dzmax, dzbot, dzstretch_s, dzstretch_u))
        ztop = single(287) * single(290) / single(9.81) * np.log(single(1e5) / ptop)
        zup, isave = {1: dz}, 1
        for i in range(1, nlev):
            dz = (u + (s - u) * max((dzmax * single(0.5) - dz) / (dzmax * single(0.5)), single(0))) * dz
            if (ztop - zup[isave]) / single(nlev - isave) < dz:
                break
            isave, zup[i + 1] = i + 1, zup[i] + dz
            if i == nlev - 1:
                return True  # "not enough eta levels to reach p_top"
        return (ztop - zup[isave]) / single(nlev - isave) > single(1.5) * dzmax  # "Upper levels may be too thick"

    words = {"dzstretch_s": "dzstretch_s", "dzstretch_u": "dzstretch_u", "dzbot": "dzbot", "dzmax": "max_dz", "ptop": "p_top_requested"}
    for own in ({}, {"dzstretch_s": 1.1}, {"dzstretch_s": 1.0, "dzstretch_u": 1.02}, {"dzbot": 20}, {"dzmax": 600}, {"ptop": 1000}):
        for levels in range(10, 151):
            assert reaches(levels, {words[name]: value for name, value in own.items()}) != stops(levels, **own), (own, levels)


def test_each_setting_that_wrf_or_the_document_would_not_take_is_named(node):
    lines = {
        "dynamics": {"w_dampng": 1, "w_damping": "yes", "zdamp": [5000, 4000]},
        "physics": {"zdamp": 1, "cu_physics": 2, "bl_mynn_closure": 2.5, "swint_opt": True},
        "domains": {"e_we": 90, "feedback": [1, 1, 1], "num_metgrid_levels": 30},
        "time_control": {"frames_per_outfile": 1000, "interval_seconds": 21600, "history_interval_m": 30, "history_begin_h": 6, "nocolons": True, "end_minute": 0,
                         "adjust_output_times": False, "auxhist2_interval": "hourly", "auxhist25_interval": 60},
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
        "adjust_output_times cannot be changed: it says how the output files are written, and the nodes that read them count on a whole file for each hour",
        'auxhist2_interval takes a whole number, and not "hourly"',
        "WRF has no setting 'auxhist25_interval' in time_control. Did you mean auxhist5_interval?",
    )]


def test_a_further_stream_of_output_is_set_by_wrfs_own_names(node):
    """Those that WRF's build writes into its registry, and not a person. The README's line has some."""
    _document_, line = re.findall(r"```json\n(.*?)```", (PACKAGE / "README.md").read_text(encoding="utf-8"), re.DOTALL)
    settings = _settings(node(_with(json.loads(line)))["files"]["pressures"]["namelist.input"])
    assert {name: value for name, value in settings.items() if "auxhist" in name or name.startswith("diags.")} == {
        "diags.p_lev_diags": [1], "diags.num_press_levels": [3], "diags.press_levels": [85000, 50000, 20000], "time_control.io_form_auxhist23": [2],
        "time_control.auxhist23_interval": [180] * 3, "time_control.frames_per_auxhist23": [1] * 3, "time_control.auxhist23_outname": ["pressures_d<domain>_<date>"]}
    assert settings["domains.time_step"] == [90]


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
    (lambda d: d["domains"].update(cellSize=3), "domains.cellSize: 3 is below 10, the least it takes"),
], ids=["a-scheme", "a-length-and-an-end", "no-clock", "47-hours", "boxes-of-a-run", "a-name-with-a-space", "a-name-that-reads-as-an-option", "a-cell-in-km"])
def test_what_the_rules_say_of_a_document(node, change, says):
    document = _document()
    change(document)
    assert _refusal(node, document) == [says]


def test_boundary_data_that_no_script_prepares_is_told(node, capsys):
    node(_with({"name": "eco", "from": "root", "boundaryData": "ECMWF"}))
    assert capsys.readouterr().out.splitlines()[1] == "The script of a run prepares boundary data of GFS alone, and stops for eco."


def test_the_runs_that_wrf_can_crash_are_told(node, module, capsys):
    """WRF's registry gives each microphysics its kinds of water (``package ... mp_physics``): three of them have no snow of its own (``qs``)."""
    lines = [{"name": name, "physics": {"microphysics": scheme}} for name, scheme in zip("abcdef", module.namelists.SCHEMES["microphysics"])]
    assert [line["physics"]["microphysics"] for line in lines] == ["Kessler", "WSM3", "Eta (Ferrier)", "WSM6", "Goddard", "Thompson"]
    node(_document(runs=lines))
    assert capsys.readouterr().out.splitlines()[1:] == [NO_SNOW.format("a, b, c")]
    # Another boundary layer reads no snow.
    node(_document(runs=[{**line, "physics": {**line["physics"], "boundaryLayer": "YSU"}} for line in lines]))
    assert len(capsys.readouterr().out.splitlines()) == 1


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
    assert sum(map(len, namelists.KNOWN.values())) == 2246 and json.loads((PACKAGE / "sources" / MODULE / "settings.json").read_text(encoding="utf-8"))["wrf"] == "4.8.1"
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

    from utk_curio.sandbox.util.input_names import call_as_node

    readme = (PACKAGE / "README.md").read_text(encoding="utf-8")
    document = re.findall(r"```json\n(.*?)```", readme, re.DOTALL)[0]
    loads, exports = re.findall(r"```python\n(.*?)```", readme, re.DOTALL)
    got = node(document, call_as_node(textwrap.indent(loads, "    "), {}))
    assert got["runs"]["run"].tolist() == ["root", "wsm6", "mrf", "mrf-bmj", "damped"]
    assert got["runs"].loc[3, ["from", "cumulus", "boundaryLayer"]].tolist() == ["mrf", "BMJ", "MRF"]

    path = call_as_node(textwrap.indent(exports, "    "), {"curio_output_file": lambda name: str(tmp_path / name)}, got, [0])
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
        assert reply["stderr"] == "" and reply["stdout"] == ["2 runs set up: root, wsm6. Nothing was started.", NO_SNOW.format("root")]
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
domains = range(1, len(run["domains"]) + 1)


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
    left_out = (Path(os.environ["STAND_INS"]) / "metgrid-leaves-one-out").exists()
    for d, time in [(d, time) for d in domains for time in times(3)][1 if left_out else 0:]:
        (here / "met_em.d{{:02d}}.{{:%Y-%m-%d_%H:%M:%S}}.nc".format(d, time)).write_text("num_metgrid_levels = 41 ;")
if name in ("geogrid", "ungrib", "metgrid"):
    print("!  Successful completion of " + name + ".  !")
settings = (here / "namelist.input").read_text()
if name == "real":
    assert re.search(r"num_metgrid_levels\\s*= 41,", settings) and (here / "LANDUSE.TBL").exists()
    (here / "rsl.error.0000").write_text("d01 SUCCESS COMPLETE REAL_EM INIT")
breaks = Path(os.environ["STAND_INS"]) / "wrf-breaks-off"
if name == "wrf" and breaks.exists():
    for log, text in json.loads(breaks.read_text()).items():
        (here / log).write_text(text) if log != "wrf.out" else print(text)
    sys.exit(137)
if name == "wrf":
    (here / "namelist.output").write_text("every setting")
    pattern = re.search(r"history_outname\\s*= '(.*)'", settings).group(1)
    step, adjusts = int(re.search(r" time_step\\s*= (\\d+)", settings).group(1)), re.search(r" adjust_output_times\\s*= .true.", settings)
    for d in domains:
        for time in times(run["everyHours"])[: None if run["run"] != "short" else -1]:
            if not adjusts:  # the first step at the hour or after it, whose time the file has for a name
                time += timedelta(seconds=-(time - start).total_seconds() % step)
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
                     "WRF/run/namelist.input", "WRF/run/namelist.output", "land/GEOGRID"):
            self._write(name, "a table")
        self._write("bin/mpirun", '#!/bin/sh\nif [ "$1" = -np ]; then echo "$2" >> "$STAND_INS/processes"; shift 2; fi\nexec "$1"\n', runs=True)
        self._write("bin/ncdump", '#!/bin/sh\ncat "$2"\n', runs=True)
        self._write("place/site.json", json.dumps({"wps": str(root / "WPS"), "wrf": str(root / "WRF"), "land": str(root / "land")}))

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

    def processes(self) -> list[str]:
        """How many processes the model's programs were started on since the last look."""
        path = self.root / "processes"
        said = path.read_text(encoding="utf-8").split() if path.exists() else []
        path.unlink(missing_ok=True)
        return said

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
    # The model steps by 108 s, which ends on no hour but every third, and each file has the name of its hour.
    made = sorted(path.name for path in cluster.folder("root").glob("root_d*"))
    assert made[0] == "root_d01_2022-03-31_00:00:00.nc" and made[1] == "root_d01_2022-03-31_01:00:00.nc"
    assert made[-1] == "root_d03_2022-04-02_00:00:00.nc" and len(made) == 3 * 49
    assert cluster.processes() == ["8", "8"] and "processes:" not in said
    # What WRF writes stays in the run's folder, and its own folder as it was.
    assert (cluster.folder("root") / "LANDUSE.TBL").is_symlink() and (cluster.root / "WRF/run/namelist.output").read_text(encoding="utf-8") == "a table"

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
    # An earlier start that came to its end is no proof of this one.
    for domain in (1, 2, 3):
        (cluster.folder("short") / f"short_d0{domain}_2022-04-02_00:00:00.nc").write_text("rain of before", encoding="utf-8")
    code, _programs, said = cluster.start("short")
    assert code == 1 and "the model left out 3 of its 147 files, the first short_d01_2022-04-02_00:00:00.nc" in said


def test_a_second_start_runs_the_model_alone_and_writes_into_no_other_runs_files(cluster):
    cluster.start("root")
    cluster.start("wsm6")
    code, programs, said = cluster.start("wsm6")
    assert (code, programs) == (0, ["real", "wrf"]) and "ready from before: geogrid, ungrib, metgrid." in said and "taken from" not in said, said
    # Its settings changed by hand, so that it prepares its own land where root's was.
    settings = cluster.folder("wsm6") / "namelist.wps"
    settings.write_text(re.sub(r"(i_parent_start\s*= 1, )16", r"\g<1>17", settings.read_text(encoding="utf-8")), encoding="utf-8")
    code, programs, said = cluster.start("wsm6")
    assert (code, programs) == (0, ["geogrid", "metgrid", "real", "wrf"]) and "ready from before: ungrib." in said, said
    assert [(cluster.folder(run) / "geo_em.d01.nc").read_text(encoding="utf-8") for run in ("root", "wsm6")] == ["root", "wsm6"]


def test_a_run_takes_no_data_of_other_settings_and_none_that_is_gone(cluster, node):
    """The record beside the data says what it was made for. The settings of a run can be newer than its data."""
    def same_land(run, other):
        return os.path.samefile(cluster.folder(run) / "geo_em.d01.nc", cluster.folder(other) / "geo_em.d01.nc")

    cluster.start("root")
    cluster.start("mrf")
    assert same_land("mrf", "root")
    # The ensemble again in the same folders, with other boxes, and a run of it before the one it comes from.
    moved = _with({"name": "late", "from": "root"})
    moved["domains"]["boxes"] = [[west + 1, south, east + 1, north] for west, south, east, north in moved["domains"]["boxes"]]
    cluster.take(node(moved)["files"])
    code, programs, said = cluster.start("wsm6")
    assert (code, programs) == (0, ["geogrid", "metgrid", "real", "wrf"]) and "taken from root: ungrib\n" in said, said
    # Root makes its new land, beside the old one that mrf took, and the next run takes the new.
    assert cluster.start("root")[:2] == (0, ["geogrid", "metgrid", "real", "wrf"]) and not same_land("mrf", "root")
    assert cluster.start("bmj")[:2] == (0, ["real", "wrf"]) and same_land("bmj", "root")

    # Root's data is deleted, to make room: a run that comes later makes its own, and one that took it has it still.
    for file in [file for name in ("geo_em.d*", "FILE:*", "met_em.d*") for file in cluster.folder("root").glob(name)]:
        file.unlink()
    code, programs, said = cluster.start("late")
    assert (code, programs) == (0, ALL) and "taken from root: nothing, since its data is another or not prepared yet" in said, said
    assert cluster.start("bmj")[:2] == (0, ["real", "wrf"])


def test_a_program_that_says_it_ended_well_has_to_leave_every_file(cluster):
    (cluster.root / "metgrid-leaves-one-out").touch()
    code, programs, said = cluster.start("root")
    assert (code, programs) == (1, ALL[:3]) and "metgrid left out 1 of its 51 files, the first met_em.d01.2022-03-31_00:00:00.nc" in said, said
    # The next start runs it again, and not what came before it.
    (cluster.root / "metgrid-leaves-one-out").unlink()
    assert cluster.start("root")[:2] == (0, ALL[2:])


def test_small_domains_run_on_fewer_processes(cluster, node):
    """A box of 30 by 27 cells holds no mesh of 2 by 4 with 10 points each, which WRF asks for."""
    west, south, east, north = _left("three nested, 18 km")[0]
    small = [west + 3, south + 3, west + 3 + 30 * 0.175, south + 3 + 27 * 0.162]
    got = node(_document(domains={"cellSize": 18000, "boxes": [small]}, runs=[{"name": "small"}]))
    assert json.loads(got["files"]["small"]["run.json"])["domains"] == [[31, 28]]
    cluster.take(got["files"])
    code, programs, said = cluster.start("small")
    assert (code, programs) == (0, ALL) and "processes: 4 of the job's 8, as WRF gives each one 10 points of every domain at least, both ways" in said, said
    assert cluster.processes() == ["4", "4"]
    # A queue that does not say how many there are starts them by its own means.
    assert cluster.start("small", PBS_JOBID="7.server")[:2] == (0, ["real", "wrf"]) and cluster.processes() == []


def test_a_run_whose_parent_has_not_begun_waits_for_nobody(cluster):
    code, programs, said = cluster.start("bmj")
    assert (code, programs) == (0, ALL) and "taken from root: nothing, since its data is another or not prepared yet" in said
    shutil.rmtree(cluster.folder("root"))
    assert cluster.start("wsm6")[:2] == (0, ALL)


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
    # sbatch reads the lines of PBS and LSF too, and refuses the script at LSF's hold, unless it is told to leave them.
    assert "#SBATCH --ignore-pbs" in options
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
    (cluster.folder("root") / "metgrid.log").write_text("Successful completion of program metgrid.exe, in an earlier start", encoding="utf-8")
    code, programs, said = cluster.start("root")
    assert (code, programs) == (1, ALL[:3]) and said.rstrip().endswith(
        "metgrid: failed with code 3. The last lines of metgrid.out:\nreading the data\nFATAL: the soil has no temperature")


TIMING = "Timing for main: time 2022-03-31_01:19:12 on domain   1"
ENDED = TIMING + "\nforrtl: error (78): process killed (SIGTERM)"
GNU = TIMING + "\n\nProgram received signal SIGSEGV: Segmentation fault - invalid memory reference.\n\nBacktrace for this error:\n#0  0x7f"


@pytest.mark.parametrize("wrote, shown", [
    ({"rsl.error.0000": TIMING, "rsl.error.0001": GNU, "wrf.out": "mpirun noticed that process rank 1 exited on signal 11"}, "rsl.error.0001"),
    # Of Intel's compiler: those that were ended with it say so too, each in its own log.
    ({"rsl.error.0000": ENDED, "rsl.error.0001": TIMING + "\nforrtl: severe (174): SIGSEGV, segmentation fault occurred"}, "rsl.error.0001"),
    ({"rsl.error.0000": ENDED, "rsl.error.0001": "-------------- FATAL CALLED ---------------"}, "rsl.error.0001"),
    ({"rsl.error.0000": TIMING, "rsl.error.0001": "Fortran runtime error: End of file"}, "rsl.error.0001"),
    # The machine ended it before it could say anything: what started it knows.
    ({"rsl.error.0000": TIMING, "rsl.error.0001": TIMING, "wrf.out": "mpirun noticed that process rank 1 exited on signal 9 (Killed)."}, "wrf.out"),
    ({"rsl.error.0000": TIMING, "rsl.error.0001": TIMING, "wrf.out": "srun: error: cn01: task 1: Out Of Memory"}, "wrf.out"),
], ids=["gnu", "intel", "wrf-itself", "a-file-cut-off", "killed", "killed-under-srun"])
def test_what_is_said_of_the_model_is_of_the_process_that_broke_off(cluster, wrote, shown):
    """Each process has a log, and the first one's just ends. One that an earlier start left says nothing of this one, and one
    that somebody kept under another name stays."""
    (cluster.root / "wrf-breaks-off").write_text(json.dumps(wrote), encoding="utf-8")
    (cluster.folder("root") / "rsl.error.0002").write_text("FATAL CALLED, in an earlier start", encoding="utf-8")
    kept = cluster.folder("root") / "rsl.error.0000.first-crash"
    kept.write_text("FATAL CALLED, in the first crash", encoding="utf-8")
    code, programs, said = cluster.start("root")
    assert (code, programs) == (1, ALL), said
    assert said.rstrip().endswith(f"wrf: failed with code 137. The last lines of {shown}:\n{wrote[shown]}"), said
    assert kept.read_text(encoding="utf-8") == "FATAL CALLED, in the first crash"
