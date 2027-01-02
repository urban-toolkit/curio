"""``curio.weather-simulations@1``: an ensemble of runs of the weather model WRF,
set up from one document by WRF Settings, and what a server sends back of it, by
WRF Runs.

The proof of WRF Settings is what ProWis's own code returned, recorded once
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

WRF Runs reads the folder that Curio hands it of a server's answer. Here code
makes that folder, with numbers small enough to work out by hand, and the node's
own code runs on it, with a stand-in for the function of Curio's that asks. What
comes out goes on as it is to the nodes of ``curio.ensembles@1``.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import itertools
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
PACKAGE, ENSEMBLES = REPO / "packages" / "curio.weather-simulations@1", REPO / "packages" / "curio.ensembles@1"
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


def _template(name: str) -> dict:
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    return next(template for template in manifest["templates"] if template["id"] == name)


def _widgets(name: str, **values) -> list[dict]:
    """The widgets of a new node of the template *name*, those in *values* set to them, as a person sets them."""
    widgets = _template(name)["widgets"]
    assert set(values) <= {widget["name"] for widget in widgets}, values
    return [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]


@contextlib.contextmanager
def _staged(package: Path, run: Path, *names: str):
    """While the block runs, the modules *names* of *package* import by name, as in a run. They are gone after it, as after a run."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    staged = stage_package_modules({"root": str(package / "sources"), "names": list(names)}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield importlib.import_module(names[0])


@pytest.fixture()
def module(tmp_path_factory):
    """The module of WRF Settings while the test runs, with that of WRF Runs beside it: a run of either node is handed both."""
    with _staged(PACKAGE, tmp_path_factory.mktemp("run"), MODULE, "wrf_runs") as module:
        yield module


@pytest.fixture()
def node(module):
    """``node(document, *inputs, **widgets)``: what WRF Settings returns for a document, a dict or its text with chips. It
    has the widget of a new node, and those that the test names."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.backend.app.execution.document_call import as_call
    from utk_curio.sandbox.util.documents import checker
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    def run(document, *inputs, **widgets):
        call, mistake = as_call(document if isinstance(document, str) else json.dumps(document), TAKES)
        assert mistake is None, mistake
        own = {widget["name"]: widget["default"] for widget in _widgets("wrf-settings")}
        declared = [{"name": name, "type": "text", "default": value} for name, value in {**own, **widgets}.items()]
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


# ---------------------------------------------------------------------------
# A server that runs the model
# ---------------------------------------------------------------------------

#: A name that no machine has.
SERVER = "wrf.example.org"


def _same(one: dict, other: dict) -> None:
    """That two results of the node have the same runs, domains and texts."""
    from geopandas.testing import assert_geodataframe_equal
    from pandas.testing import assert_frame_equal

    assert_frame_equal(one["runs"], other["runs"])
    assert_geodataframe_equal(one["domains"], other["domains"])
    assert one["files"] == other["files"]


def test_without_a_server_the_node_gives_what_it_gave_before(node, capsys):
    """A document of before has no such line, and the field of a new node is empty."""
    older = STARTER.replace('  "server": "[!! server !!]",\n', "")
    assert older != STARTER and "server" not in older
    given = [node(document, _event(), _boxes()) for document in (older, STARTER, STARTER.replace("[!! server !!]", ""))]
    assert capsys.readouterr().out == 3 * ("2 runs set up: root, wsm6. Nothing was started.\n" + NO_SNOW.format("root") + "\n")
    for one in given:
        assert list(one) == ["runs", "domains", "files"]
        _same(one, given[0])


def test_with_a_server_it_also_gives_the_document_with_its_inputs_read_in(node, capsys):
    """A server brings its own WRF, so the line that one of 4.8.1 lacks is not spoken of."""
    got = node(STARTER, _event(), _boxes(), server=SERVER)
    assert capsys.readouterr().out == "2 runs set up: root, wsm6. Nothing was started.\n"
    assert list(got) == ["runs", "domains", "files", "server", "ensemble"] and got["server"] == SERVER
    _same(got, node(STARTER, _event(), _boxes()))

    asked, written = got["ensemble"], json.loads(STARTER)
    assert set(asked) == set(written) - {"server"}
    assert {name: asked[name] for name in ("boundaryData", "physics", "runs")} == {name: written[name] for name in ("boundaryData", "physics", "runs")}
    assert asked["period"] == {"start": "2030-01-09T05:00+02:00", "end": "2030-01-10T05:00+02:00"}
    assert asked["domains"]["cellSize"] == CELL
    for box, drawn in zip(asked["domains"]["boxes"], (OUTER, INNER)):
        assert box == pytest.approx(drawn, abs=0.01)
    # Plain JSON, and no text of a file: of five lines it is as long as they are.
    assert json.loads(json.dumps(asked)) == asked and len(json.dumps(asked)) < 1000


def _every_word(module) -> dict:
    """A document with every word that the rules have, in its first part and in a line, and a setting of each section of WRF's."""
    namelists, rules = module.namelists, _rules()
    values = {"integer": 1, "real": 1.5, "logical": True, "character": "a"}
    left = {*namelists._SAID_BY, *namelists.FIXED, *module.levels.LAID_BY}
    namelist = {section: {name: values[kind]} for section, settings in namelists.KNOWN.items()
                for name, (kind, _count) in [next((name, said) for name, said in settings.items() if name not in left)]}
    document = _document(
        server=SERVER, description="Every word", period={"start": "2030-01-09T05:00+02:00", "end": "2030-01-11T05:00+02:00"}, output={"everyHours": 2}, namelist=namelist,
        runs=[
            {"name": "root"},
            {"name": "all", "from": "root", "description": "And those of a line", "period": {"start": "2030-01-09T09:00+03:00", "hours": 12}, "boundaryData": "ECMWF",
             "physics": {"microphysics": "WSM3", "cumulus": "BMJ", "boundaryLayer": "MYJ", "surfaceLayer": "Janjic", "landSurface": "5-layer"},
             "domains": {"levels": 60}, "output": {"everyHours": 3}, "namelist": {"dynamics": {"khdif": [0, 1, 2]}}},
            {"name": "shorter", "from": "all", "period": {"end": "2030-01-09T12:00Z"}}, {"name": "later", "from": "root", "period": {"start": "2030-01-10T03:00Z"}},
        ])
    document["domains"]["levels"] = 50
    assert set(document) == set(rules["properties"]) and set(document["domains"]) == set(rules["properties"]["domains"]["properties"])
    assert set().union(*document["runs"]) == set(rules["$defs"]["run"]["properties"])
    assert set(namelist) == set(rules["$defs"]["namelist"]["properties"])
    return document


def _readme_event() -> dict:
    """What the loading node of the README gives: the dates and the boxes, each under its name."""
    from utk_curio.sandbox.util.input_names import call_as_node

    loads = re.search(r"```python\n(.*?)```", (PACKAGE / "README.md").read_text(encoding="utf-8"), re.DOTALL)[1]
    return call_as_node(textwrap.indent(loads, "    "), {})


@pytest.mark.parametrize(("document", "inputs"), [
    (lambda module: re.search(r"```json\n(.*?)```", (PACKAGE / "README.md").read_text(encoding="utf-8"), re.DOTALL)[1], lambda: [_readme_event()]),
    (lambda module: STARTER, lambda: [_event(), _boxes()]),
    (lambda module: STARTER, lambda: [_event(end=None, hours=24.0), _boxes(4326)]),
    (lambda module: STARTER, lambda: [_zoned("2030-03-30T04:00", "2030-03-31T05:00"), _across_180()]),
    (lambda module: _with({"name": "late", "from": "root", "period": "[!! input_0 !!]"}), lambda: [_event()]),
    (lambda module: _document(period={"hours": 24}, runs=[{"name": name, "period": {"start": start}} for name, start in (("a", "2030-01-09T05:30+05:30"), ("b", "2030-01-10T00:00Z"))]),
     lambda: []),
    (_every_word, lambda: []),
], ids=["the-readmes", "a-table-and-a-layer-in-metres", "a-length-in-a-table", "a-clock-put-forward-and-a-box-across-180", "dates-for-one-line", "a-start-in-each-line", "every-word"])
def test_the_document_that_goes_to_a_server_gives_the_same_runs(node, module, document, inputs):
    """With nothing connected to it, and by the rules, which a server asks too. And it gives itself again."""
    document = document(module)
    first = node({**json.loads(document if isinstance(document, str) else json.dumps(document)), "server": SERVER}, *inputs())
    asked = first["ensemble"]
    assert json.loads(json.dumps(asked)) == asked and "server" not in asked
    again = node({**asked, "server": "other.example.org"})
    _same(first, again)
    assert again["ensemble"] == asked and again["server"] == "other.example.org"
    _same(first, node(asked))


def _zoned(start: str, end: str):
    """Dates as times of a zone that puts its clock forward between them."""
    import pandas as pd

    return _event(start=pd.Timestamp(start, tz="Europe/Warsaw"), end=pd.Timestamp(end, tz="Europe/Warsaw"))


@pytest.mark.parametrize("name", ["wrf.example.org", "WRF-02.Example.org", "localhost", "10.0.0.5"])
def test_a_server_has_a_name(node, name):
    assert node(_document(server=name))["server"] == name
    # Another node can give it.
    assert node(_document(server="[!! input_0 !!]"), name)["server"] == name


@pytest.mark.parametrize("name", [
    "wrf.example.org:8443", "https://wrf.example.org", "wrf.example.org/", "wrf example", " wrf.example.org", "-wrf.example.org", "wrf..example.org", "wrf.example.org.", "ana@wrf.example.org",
])
def test_what_is_no_name_of_a_server_stops_the_node(node, name):
    """A name alone: the port and the key are the administrator's to say, and not a document's."""
    assert _refusal(node, _document(server=name)) == [
        f"server: '{name}' is not written as it has to be: The server for these runs, by its name alone, as wrf.example.org"]


def test_a_table_is_no_name_of_a_server(node):
    """The rules are asked of no table."""
    assert _refusal(node, _document(server="[!! input_0 !!]"), _event()) == ["server: it takes a server's name, which is a text, and not DataFrame"]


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


def test_the_package_names_no_machine():
    """A person types the name of a server, and an administrator says which ones there are."""
    words = re.compile(r"\b(?:utk|evl|urbantk)\b|\b[\w-]+\.(?:edu|net|io)\b", re.IGNORECASE)
    for path in sorted(PACKAGE.rglob("*")):
        if path.suffix in {".py", ".json", ".md"}:
            assert words.findall(path.read_text(encoding="utf-8")) == [], path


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

@pytest.fixture()
def store(tmp_path, monkeypatch):
    """The sandbox with an empty store of the test's own, and nodes that run in its process."""
    from utk_curio.sandbox.app import api, app
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.delenv("CURIO_SANDBOX_TOKEN", raising=False)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    release_connection()
    init_db()
    previous, api._isolation_state = api._isolation_state, False
    try:
        yield app.test_client()
    finally:
        api._isolation_state = previous
        release_connection()


@pytest.mark.parametrize("server", ["", "wrf.example.org"], ids=["with-no-server", "with-a-server"])
def test_what_it_hands_on_comes_back_from_the_store(store, server):
    """The document a new node opens with, run by the sandbox's own route below a table and a layer."""
    import geopandas as gpd
    import pandas as pd

    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.backend.app.execution.document_call import as_call
    from utk_curio.sandbox.util.parsers import load_artifact, save_to_duckdb

    inputs = [{"path": save_to_duckdb(_event()), "dataType": "dataframe"}, {"path": save_to_duckdb(_boxes()), "dataType": "geodataframe"}]
    call, _mistake = as_call(STARTER, TAKES)
    code, problems = resolve_references(call, _widgets("wrf-settings", server=server), "python", [{"slot": 0}, {"slot": 1}])
    assert problems == []
    reply = store.post("/exec", json={
        "code": textwrap.indent(code, "    "), "nodeType": NODE_TYPE, "file_path": inputs, "dataType": "outputs", "input_slots": [0, 1],
        "save_dataset": False, "document_rules": _rules(), "package_modules": {"root": str(PACKAGE / "sources"), "names": [MODULE, "wrf_runs"]}}).get_json()
    assert reply["stderr"] == "" and reply["stdout"] == ["2 runs set up: root, wsm6. Nothing was started.", *([] if server else [NO_SNOW.format("root")])]
    back = load_artifact(reply["output"]["path"])
    assert list(back) == ["runs", "domains", "files", *(["server", "ensemble"] if server else [])]
    assert isinstance(back["runs"], pd.DataFrame) and back["runs"]["run"].tolist() == ["root", "wsm6"]
    assert isinstance(back["domains"], gpd.GeoDataFrame) and back["domains"].geom_type.tolist() == ["Polygon"] * 2
    assert {run: list(texts) for run, texts in back["files"].items()} == dict.fromkeys(
        ("root", "wsm6"), ["namelist.wps", "namelist.input", "run.json", "run_wrf.py"])
    if server:  # what Curio asks it about: a text, and a dict that is kept whole
        assert back["server"] == server and back["ensemble"]["period"] == {"start": "2030-01-09T05:00+02:00", "end": "2030-01-10T05:00+02:00"}
        assert back["ensemble"]["domains"]["boxes"][0] == pytest.approx(list(OUTER), abs=0.01) and back["ensemble"]["runs"] == json.loads(STARTER)["runs"]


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


#: What Slurm tells a job of itself.
SLURM = {"SLURM_JOB_ID": "45", "SLURM_NTASKS": "8"}


def test_the_place_that_a_queue_names_is_the_one_the_script_goes_by(cluster):
    """The runs lie on a disk of their own, to which a link in that place leads, and three folders above them is another ``site.json``."""
    named = cluster.root / "named"
    named.mkdir()
    shutil.move(str(cluster.place / "site.json"), str(named / "site.json"))
    cluster._write("place/site.json", json.dumps({"wps": "/nowhere"}))
    for name in ("gfs", "runs"):
        (named / name).symlink_to(cluster.place / name)
    # Without the variable, or with an empty one, the place is three folders above the run, as ever.
    for none in ({}, {"WRF_PLACE": ""}):
        code, programs, said = cluster.start("root", **none, **SLURM)
        assert (code, programs) == (1, []) and "geogrid: " in said and "/nowhere/geogrid.exe" in said, said
    code, programs, said = cluster.start("root", WRF_PLACE=str(named), **SLURM)
    assert (code, programs) == (0, ALL), said


def test_a_link_in_the_place_of_a_runs_folder_leads_the_script_nowhere(cluster):
    """Put there while the run waited on hold. Three folders above where it leads is a ``site.json`` of its own, which can name any program."""
    site = json.loads((cluster.place / "site.json").read_text(encoding="utf-8"))
    cluster._write("theirs/site.json", json.dumps({**site, "boundaryData": {"GFS": str(cluster.place / "gfs/%Y%m%d/gfs.t%Hz.pgrb2.0p25.f{hour:03d}")}}))
    theirs = cluster.root / "theirs" / "runs" / "storm" / "root"
    shutil.copytree(cluster.folder("root"), theirs)
    shutil.rmtree(cluster.folder("root"))
    cluster.folder("root").symlink_to(theirs)
    code, programs, said = cluster.start("root", WRF_PLACE=str(cluster.place), **SLURM)
    assert (code, programs) == (1, []), said
    assert f"{theirs.resolve()} is not a run's folder: with WRF_PLACE set, one lies two folders deep in {(cluster.place / 'runs').resolve()}\n" in said
    # The trap is a real one: where the queue names no place, its programs run.
    assert cluster.start("root")[:2] == (0, ALL)


@pytest.mark.parametrize("where", ["runs/storm", "runs/storm/root/deeper", "other/storm/root", "."])
def test_a_run_lies_two_folders_deep_in_the_place_that_is_named(cluster, where):
    """That is asked before anything in the folder is read."""
    folder = cluster.place / where
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text("no JSON", encoding="utf-8")
    code, programs, said = cluster.start("root", cwd=folder, WRF_PLACE=str(cluster.place), **SLURM)
    assert (code, programs) == (1, []) and f"{folder.resolve()} is not a run's folder: with WRF_PLACE set" in said, said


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


# ---------------------------------------------------------------------------
# WRF Runs: what a server sends back
# ---------------------------------------------------------------------------

#: The variables in a server's file of one hour, with their units.
UNITS = {
    "rain": "mm", "temperature": "degC", "temperature_850": "degC", "temperature_700": "degC", "temperature_500": "degC",
    "humidity_850": "%", "humidity_700": "%", "wind_east_850": "m/s", "wind_north_850": "m/s", "wind_east_300": "m/s",
    "wind_north_300": "m/s", "upward_wind_500": "m/s",
}
#: What a server says of a run whose model broke off: its last lines.
BROKE_OFF = "wrf: failed with code 139. The last lines of rsl.error.0003:\nProgram received signal SIGSEGV\n#0  0x7f"


def _storm(*lines: dict, **changes) -> dict:
    """An ensemble of one day on a clock two hours from GMT, with two boxes, and *lines* after its own two."""
    return {
        "period": {"start": "2030-01-09T05:00+02:00", "hours": 24}, "domains": {"cellSize": CELL, "boxes": [list(OUTER), list(INNER)]}, "boundaryData": "GFS",
        "physics": {"microphysics": "Kessler", "cumulus": "Kain-Fritsch", "boundaryLayer": "MYNN3", "surfaceLayer": "MM5", "landSurface": "Noah-MP"},
        "runs": [{"name": "root"}, {"name": "wsm6", "from": "root", "physics": {"microphysics": "WSM6"}}, *lines], **changes,
    }


def _on_the_web(outline) -> tuple[float, float, float, float]:
    """A box in degrees on the map of the web (EPSG:3857), in m. Past the line of 180 degrees it goes on, as the map of a model does."""
    west, south, east, north = outline
    up = lambda lat: 6378137 * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))  # noqa: E731
    return 6378137 * math.radians(west), up(south), 6378137 * math.radians(east), up(north)


def _hour(name: str, rain: float, hour: int, domain):
    """What a made-up hour has of a variable in each cell, the row at the north first. *rain* falls in the first one and a mm more in
    each one after it. The others count the domain, the hour and the cell, and at 850 hPa a corner lies below the ground."""
    import numpy as np

    east, north = domain.cells
    row, column = np.mgrid[0:north, 0:east]
    values = {"rain": rain + hour + 0.0 * row, "upward_wind_500": 0.0 * row - 0.1234}.get(name, 20 * domain.number + hour + (row * east + column) / 1000)
    if name.endswith("_850"):
        values[:2, :3] = np.nan
    return values.astype("float32")


@pytest.fixture()
def answer(module, tmp_path):
    """``answer(document, said)``: the folder that Curio hands WRF Runs of a server's answer about *document*, made by code. *said* is what
    the server says of each run, by its name. In it ``finished`` is how many hours it has the files of, and ``rain`` what falls in the
    first. It has nothing of a run that *said* leaves out. *turns* moves the map as many whole turns around the world."""
    import rasterio
    from rasterio.transform import from_bounds

    made = itertools.count()

    def write(path: Path, rain: float, hour: int, time: datetime, domain, turns: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        (east, north), (west, south, last, top), around = domain.cells, _on_the_web(domain.outline), turns * 2 * math.pi * 6378137
        with rasterio.open(path, "w", driver="GTiff", width=east, height=north, count=len(UNITS), dtype="float32", crs="EPSG:3857", compress="deflate",
                           transform=from_bounds(west + around, south, last + around, top, east, north), nodata=math.nan) as file:
            file.update_tags(time=f"{time:%Y-%m-%dT%H:%MZ}")
            for index, (name, unit) in enumerate(UNITS.items(), start=1):
                file.write(_hour(name, rain, hour, domain), index)
                file.set_band_description(index, name)
                file.update_tags(index, unit=unit)

    def make(document: dict, said: dict, turns: int = 0) -> Path:
        ensemble, folder, runs = module.ensemble.read(document), tmp_path / f"answer-{next(made)}", []
        folder.mkdir()
        for run in ensemble.runs:
            one = {"name": run.name, "from": run.parent, "id": hashlib.sha256(run.name.encode()).hexdigest()[:16], "state": "unknown", "new": False,
                   "step": None, "hours": run.hours, "done": 0, "left_s": None, "says": None, **said.get(run.name, {})}
            rain, finished, one["files"] = one.pop("rain", 0), one.pop("finished", 0), []
            for hour, domain in itertools.product(range(finished), ensemble.domains):
                time = run.gmt[0] + timedelta(hours=hour)
                path = folder / one["id"] / f"d{domain.number:02d}" / f"{time:%Y%m%dT%H%MZ}.tif"
                write(path, rain, hour, time, domain, turns)
                one["files"].append({"name": path.relative_to(folder / one["id"]).as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                     "size": path.stat().st_size})
            runs.append(one)
        (folder / "answer.json").write_text(json.dumps({"protocol": 1, "version": "1.1.0", "server": SERVER, "runs": runs}), encoding="utf-8")
        (folder / "document.json").write_text(json.dumps(ensemble.document), encoding="utf-8")
        return folder

    return make


def _files(folder: Path, name: str) -> list[dict]:
    """The files that an answer names of a run, each by its place in the folder."""
    [one] = [one for one in json.loads((folder / "answer.json").read_text(encoding="utf-8"))["runs"] if one["name"] == name]
    return [{**file, "name": f"{one['id']}/{file['name']}"} for file in one["files"]]


@pytest.fixture()
def wrf_runs(module, tmp_path_factory):
    """``wrf_runs(folder, **widgets)``: what a WRF Runs node returns, by its own code with its widgets, run as a run runs it. The function of
    Curio's that asks the server is a stand-in, which has to be handed the node's input whole and gives *folder*."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_names import call_as_node

    def run(folder: Path, into: Path | None = None, **widgets):
        source, above = (PACKAGE / _template("wrf-runs")["source"]).read_text(encoding="utf-8"), {"server": SERVER, "ensemble": {}}
        code, problems = resolve_references(source, _widgets("wrf-runs", **widgets), "python", [{"slot": 0}])
        assert problems == [], problems
        asked, out = [], into or tmp_path_factory.mktemp("out")
        got = call_as_node(textwrap.indent(code, "    "), {
            "curio_load_runs": lambda setup: asked.append(setup) or str(folder), "curio_output_file": lambda name: str(out / name)}, above, [0])
        assert len(asked) == 1 and asked[0] is above
        return got

    return run


def _rows(table, *columns: str) -> list[list]:
    """The rows of a table, None where a cell has nothing."""
    import pandas as pd

    return [[None if pd.isna(cell) else cell for cell in row] for row in table[list(columns)].values.tolist()]


def test_the_table_says_how_far_each_run_is_and_then_gives_its_settings(node, answer, wrf_runs):
    from pandas.testing import assert_frame_equal

    kept_out = f"You have 20 runs waiting on {SERVER}. Ask its owner to start or drop some."
    document = _storm(
        {"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}},
        {"name": "held", "from": "wsm6", "period": {"hours": 12}, "description": "Half a day"},
        {"name": "broke-off", "from": "root", "namelist": {"dynamics": {"w_damping": 1}}},
        *({"name": name, "from": "root"} for name in ("ended", "kept-out", "not-sent")))
    got = wrf_runs(answer(document, {
        "root": {"state": "done", "done": 24}, "wsm6": {"state": "running", "step": "wrf", "done": 7, "left_s": 1500},
        "bmj": {"state": "waits its turn", "says": "starts after wsm6"}, "held": {"state": "on hold", "new": True},
        "broke-off": {"state": "failed", "done": 1, "says": BROKE_OFF}, "ended": {"state": "stopped", "done": 3}, "kept-out": {"says": kept_out}}))
    assert list(got) == ["runs", "fields"]
    assert _rows(got["runs"], "run", "from", "state", "hours", "says") == [
        ["root", "", "done", "24 of 24", ""], ["wsm6", "root", "running", "7 of 24", "about 25 minutes left"],
        ["bmj", "root", "waits its turn", "0 of 24", "starts after wsm6"], ["held", "wsm6", "on hold", "0 of 12", "waits for its start"],
        ["broke-off", "root", "failed", "1 of 24", BROKE_OFF], ["ended", "root", "stopped", "3 of 24", ""],
        ["kept-out", "root", "unknown", "0 of 24", kept_out], ["not-sent", "root", "unknown", "0 of 24", "the server does not have it"]]
    # Its settings are those of WRF Settings' own table, whose hours the count has.
    settings = node(document)["runs"]
    own = [name for name in settings.columns if name not in ("run", "from", "hours")]
    assert list(got["runs"].columns) == ["run", "from", "state", "hours", "says", *own]
    assert_frame_equal(got["runs"][own], settings[own])
    # None of them has a finished hour: a row about each, and nothing else.
    assert [list(one) for one in got["fields"]] == [["about"]] * 8
    assert [one["about"]["run"] for one in got["fields"]] == got["runs"]["run"].tolist()


@pytest.mark.parametrize(("said", "words"), [
    ({"left_s": 59}, "less than a minute left"), ({"left_s": 60}, "about 1 minute left"), ({"left_s": 89 * 60}, "about 89 minutes left"),
    ({"left_s": 90 * 60}, "about 2 hours left"), ({"left_s": 5.2 * 3600}, "about 5 hours left"), ({"step": "metgrid"}, "now at metgrid"), ({}, ""),
    ({"left_s": 1500, "says": "It goes on tonight."}, "It goes on tonight."), ({"state": "waits its turn"}, ""), ({"state": "done", "left_s": 0}, ""),
    ({"state": "on hold"}, "waits for its start"), ({"state": "on hold", "says": "Its day is on its way."}, "Its day is on its way."),
], ids=["30-seconds", "a-minute", "89-minutes", "90-minutes", "five-hours", "a-step", "nothing-more", "the-servers-own", "a-turn", "done", "on-hold", "on-hold-in-the-servers-words"])
def test_what_the_server_says_goes_before_what_its_state_means(answer, wrf_runs, said, words):
    got = wrf_runs(answer(_storm(), {"root": {"state": "running", **said}}))
    assert _rows(got["runs"], "says")[0] == [words]


NEW, UNSENT = {"state": "on hold", "new": True}, "Save the dataflow first. Curio sends the runs of a saved dataflow."


@pytest.mark.parametrize(("said", "printed"), [
    ([NEW, NEW, NEW], ["3 runs are new{on}, and on hold{there}: a, b, c."]),
    ([NEW], ["1 run is new{on}, and on hold{there}: a."]),
    (["done", "running", "waits its turn"], ["Nothing was restarted{on}: 1 run is done, 1 is running, 1 waits its turn."]),
    (["running"], ["Nothing was restarted{on}: 1 run is running."]),
    (["on hold", "stopped", "failed", "on hold", "waits its turn", "waits its turn", "done", "done"],
     ["Nothing was restarted{on}: 2 runs are done, 2 wait their turn, 2 are on hold, 1 failed, 1 was stopped."]),
    (["waits its turn"], ["Nothing was restarted{on}: 1 run waits its turn."]),
    (["stopped", "stopped", "failed", "failed", "running", "running"], ["Nothing was restarted{on}: 2 runs are running, 2 failed, 2 were stopped."]),
    ([NEW, "done", "running"], ["1 run is new{on}, and on hold{there}: a.", "The others were not restarted: 1 is done, 1 is running."]),
    ([NEW, "on hold", NEW], ["2 runs are new{on}, and on hold{there}: a, c.", "The other one was not restarted: it is on hold."]),
    ([{"says": UNSENT}, {"says": UNSENT}], ["2 runs are not on {the_server}. " + UNSENT]),
    (["unknown", "done"], ["Nothing was restarted{on}: 1 run is done.", "1 run is not on {the_server}."]),
    ([NEW, {"says": "One reason."}, {"says": "Another one."}], ["1 run is new{on}, and on hold{there}: a.", "2 runs are not on {the_server}."]),
], ids=["three-new", "one-new", "in-each-state", "one-running", "counted-in-order", "one-waits", "two-of-each", "some-new", "one-other", "not-sent", "one-not-sent", "not-sent-for-two-reasons"])
@pytest.mark.parametrize("server", [SERVER, None], ids=["by-name", "with-no-name"])
def test_it_says_which_runs_are_new_and_that_no_other_was_restarted(answer, wrf_runs, capsys, said, printed, server):
    """To press Run All looks as if it began everything again."""
    names = "abcdefgh"[:len(said)]
    folder = answer(_storm(runs=[{"name": name} for name in names]), {name: one if isinstance(one, dict) else {"state": one} for name, one in zip(names, said)})
    told = json.loads((folder / "answer.json").read_text(encoding="utf-8"))
    if server is None:  # a folder in which Curio did not write it, nor the server which runs are not new
        del told["server"]
        told["runs"] = [{name: value for name, value in one.items() if name != "new" or value} for one in told["runs"]]
        (folder / "answer.json").write_text(json.dumps(told), encoding="utf-8")
    wrf_runs(folder)
    words = {"on": f" on {server}", "there": " there", "the_server": server} if server else {"on": "", "there": "", "the_server": "the server"}
    assert capsys.readouterr().out == "\n".join(printed).format(**words) + "\n"


def test_a_run_has_a_raster_for_each_variable_with_a_band_for_each_finished_hour(answer, wrf_runs):
    import numpy as np
    import rasterio

    folder = answer(_storm(), {"root": {"state": "running", "done": 2, "finished": 3, "rain": 1}, "wsm6": {"state": "on hold"}})
    got = wrf_runs(folder)
    root, waits = got["fields"]
    assert list(root) == ["about", "variables", *UNITS] and list(waits) == ["about", "variables"]
    assert list(root["about"].items()) == list(zip(got["runs"].columns, _rows(got["runs"], *got["runs"].columns)[0]))
    assert _rows(root["variables"], "variable", "unit", "lowest") == [
        [name, unit, 0 if name in ("rain", "humidity_850", "humidity_700") else None] for name, unit in UNITS.items()]

    hours = [folder / file["name"] for file in _files(folder, "root") if "/d02/" in file["name"]]
    assert len(hours) == 3
    for index, (name, unit) in enumerate(UNITS.items(), start=1):
        raster = root[name]
        assert (raster.driver, set(raster.dtypes), raster.compression.name, raster.crs.to_epsg()) == ("GTiff", {"int16"}, "deflate", 3857), name
        assert set(raster.units) == {unit} and set(raster.scales) == {0.001 if name == "upward_wind_500" else 0.01}
        # The first hour is 03:00 GMT, and the clock is the document's.
        assert [raster.tags(band) for band in raster.indexes] == [{"run": "root", "time": f"2030-01-09T0{hour}:00:00+02:00"} for hour in (5, 6, 7)]
        for band, path in enumerate(hours, start=1):
            with rasterio.open(path) as theirs:
                want = theirs.read(index)
                assert raster.transform.almost_equals(theirs.transform) and raster.shape == theirs.shape
            kept = raster.read(band, masked=True).astype("float64").filled(np.nan) * raster.scales[band - 1]
            # A level below the ground has no value, and no 0. Every other cell is as near as half a step.
            assert np.isnan(want).sum() == (6 if name.endswith("_850") else 0) and (np.isnan(kept) == np.isnan(want)).all()
            assert np.nanmax(np.abs(kept - want)) <= raster.scales[band - 1] * 0.501, name


def test_an_hour_that_lacks_a_variable_has_no_value_of_it(answer, wrf_runs):
    """As one that a server wrote before it gave that variable. And a band is known by its name, wherever in the file it stands."""
    import rasterio

    folder = answer(_storm(), {"root": {"state": "running", "finished": 2}})
    first = folder / next(file["name"] for file in _files(folder, "root") if "/d02/" in file["name"])
    with rasterio.open(first) as whole:
        bands = [(name, whole.read(index), whole.tags(index)) for index, name in enumerate(whole.descriptions, start=1)][:0:-1]
        profile = {**whole.profile, "count": len(bands)}
    with rasterio.open(first, "w", **profile) as file:
        for index, (name, values, tags) in enumerate(bands, start=1):
            file.write(values, index)
            file.set_band_description(index, name)
            file.update_tags(index, **tags)
    root = wrf_runs(folder)["fields"][0]
    assert root["rain"].read(masked=True).mask.all(axis=(1, 2)).tolist() == [True, False]
    assert set(root) == {"about", "variables", *UNITS} and root["temperature"].read()[:, 0, 0].tolist() == [4000, 4100]


def test_all_bands_are_on_the_clock_of_the_documents_dates(answer, wrf_runs):
    """A chart has one clock for all its runs, whatever clock a line is written by."""
    times = lambda run: [run["rain"].tags(band)["time"] for band in run["rain"].indexes]  # noqa: E731
    done = {"state": "done", "finished": 2}
    got = wrf_runs(answer(_storm({"name": "late", "from": "root", "period": {"start": "2030-01-09T06:00Z"}}), {"root": done, "late": done}))
    assert times(got["fields"][0]) == ["2030-01-09T05:00:00+02:00", "2030-01-09T06:00:00+02:00"]
    assert times(got["fields"][2]) == ["2030-01-09T08:00:00+02:00", "2030-01-09T09:00:00+02:00"]
    assert got["runs"]["start"].tolist() == ["2030-01-09T05:00+02:00"] * 2 + ["2030-01-09T06:00+00:00"]
    # Where each line has dates of its own, it is the first one's.
    lines = [{"name": name, "period": {"start": start}} for name, start in (("a", "2030-01-09T08:30+05:30"), ("b", "2030-01-09T03:00Z"))]
    got = wrf_runs(answer(_storm(period={"hours": 24}, runs=lines), {"a": done, "b": done}))
    assert [times(one) for one in got["fields"]] == [["2030-01-09T08:30:00+05:30", "2030-01-09T09:30:00+05:30"]] * 2


def test_two_lines_with_the_same_settings_have_one_run_each_under_its_own_name(answer, wrf_runs):
    same = {"id": "0123456789abcdef", "state": "done", "finished": 2, "rain": 4}
    got = wrf_runs(answer(_storm({"name": "again", "from": "root"}), {"root": same, "again": same}))
    root, _other, again = (one.get("rain") for one in got["fields"])
    assert (root.read() == again.read()).all() and [raster.tags(1)["run"] for raster in (root, again)] == ["root", "again"]
    assert root.name != again.name


def test_a_run_that_failed_keeps_the_hours_it_finished(answer, wrf_runs):
    got = wrf_runs(answer(_storm(), {"wsm6": {"state": "failed", "done": 1, "finished": 2, "says": BROKE_OFF}}))
    wsm6 = got["fields"][1]
    assert wsm6["rain"].count == 2 and _rows(got["runs"], "says")[1] == [BROKE_OFF]
    # What is drawn of a run names it in words, for which the first line is enough.
    assert wsm6["about"]["says"] == "wrf: failed with code 139. The last lines of rsl.error.0003:"


def test_the_finest_domain_or_the_one_that_is_named(answer, wrf_runs):
    folder = answer(_storm(), {"root": {"state": "done", "finished": 1}})
    first = lambda **widgets: int(wrf_runs(folder, **widgets)["fields"][0]["temperature"].read(1)[0, 0])  # noqa: E731
    # The made-up temperature begins at 20 degrees for each domain's number.
    assert [first(), first(domain="finest"), first(domain="1"), first(domain="2")] == [4000, 4000, 2000, 4000]


@pytest.mark.parametrize("finished", [0, 1], ids=["no-hour-yet", "with-hours"])
def test_a_domain_that_the_document_does_not_have_is_told(answer, wrf_runs, finished):
    with pytest.raises(ValueError, match=r"^These runs have no domain 3\. Take 1, 2 or finest\.$"):
        wrf_runs(answer(_storm(), {"root": {"state": "running", "finished": finished}}), domain="3")


@pytest.mark.parametrize(("boxes", "turns"), [
    ([list(OUTER), list(INNER)], 0), (_left("three nested, 18 km"), 0), ([[174, -22, 186, -13], [176.5, -19.5, 182.5, -15.5]], 0),
    ([[174, -22, 186, -13], [176.5, -19.5, 182.5, -15.5]], -1), ([[-186, -22, -174, -13], [-183.5, -19.5, -177.5, -15.5]], 1),
], ids=["two", "three", "across-180", "across-180-a-turn-to-the-west", "across-180-a-turn-to-the-east"])
def test_every_domain_is_cut_to_the_innermost_one(answer, wrf_runs, module, boxes, turns):
    """To the cells whose middle lies in it, counted here by where the model begins each domain in the one around it."""
    import numpy as np

    document = _storm(domains={"cellSize": 18000, "boxes": boxes}, runs=[{"name": "root"}])
    domains, folder = module.ensemble.read(document).domains, answer(document, {"root": {"state": "done", "finished": 1}}, turns)
    for domain in domains:
        # The innermost one in cells of this one: where it begins, counted from the south and west, and its size.
        (begins, rises), cell = (0, 0), 1
        for inner in domains[domain.number:]:
            begins, rises, cell = begins + (inner.i_parent_start - 1) * cell, rises + (inner.j_parent_start - 1) * cell, cell / 3
        wide, tall = (cells * cell for cells in domains[-1].cells)
        across, up = np.arange(domain.cells[0]) + 0.5, np.arange(domain.cells[1])[::-1] + 0.5
        columns, rows = (begins < across) & (across < begins + wide), (rises < up) & (up < rises + tall)

        whole, cut = (wrf_runs(folder, domain=str(domain.number), inner_box=inner)["fields"][0]["temperature"] for inner in (False, True))
        assert whole.shape == domain.cells[::-1] and cut.shape == (rows.sum(), columns.sum())
        assert (cut.read(1) == whole.read(1)[rows][:, columns]).all()
        # Each cell stays where it was.
        assert cut.res == pytest.approx(whole.res) and cut.transform * (0, 0) == pytest.approx(whole.transform * (int(columns.argmax()), int(rows.argmax())))
    assert cut.shape == whole.shape  # the innermost one itself


def test_a_value_too_large_for_the_step_takes_a_coarser_one_in_its_band_alone(answer, wrf_runs, monkeypatch):
    """Whole numbers of 0.01 mm end at 327.67 mm, and a downpour may not turn into another number."""
    falls = _hour
    monkeypatch.setitem(globals(), "_hour", lambda name, rain, hour, domain: falls(name, [1, 399, -1][hour], hour, domain))
    rain = wrf_runs(answer(_storm(), {"root": {"state": "done", "finished": 3}}))["fields"][0]["rain"]
    assert rain.scales == pytest.approx([0.01, 0.1, 0.01]) and [int(rain.read(band).max()) for band in rain.indexes] == [100, 4000, 100]


def test_a_file_that_the_answer_names_and_the_folder_lacks_is_told(answer, wrf_runs):
    folder = answer(_storm(), {"wsm6": {"state": "done", "finished": 2}})
    [gone] = [folder / file["name"] for file in _files(folder, "wsm6") if file["name"].endswith("d02/20300109T0400Z.tif")]
    gone.unlink()
    with pytest.raises(ValueError) as stopped:
        wrf_runs(folder)
    assert str(stopped.value) == "The server's answer names d02/20300109T0400Z.tif of wsm6, and that file did not come with it. Run this node again."
    # The other domain is whole.
    assert wrf_runs(folder, domain="1")["fields"][1]["rain"].count == 2


def test_a_file_that_is_no_geotiff_hands_on_nothing_of_another_file(answer, wrf_runs, tmp_path):
    """A server can send a list of other files under the name of an hour, which GDAL reads as their picture."""
    import rasterio
    import rasterio.shutil

    folder = answer(_storm(), {"root": {"state": "done", "finished": 1, "rain": 7}})
    [sent] = [folder / file["name"] for file in _files(folder, "root") if "/d02/" in file["name"]]
    of_a_person = sent.rename(tmp_path / "of_a_person.tif")
    rasterio.shutil.copy(str(of_a_person), str(sent), driver="VRT")
    with rasterio.open(sent) as read:
        assert (read.driver, read.descriptions[0], read.read(1).max()) == ("VRT", "rain", 7)

    with pytest.raises(rasterio.errors.RasterioIOError):
        wrf_runs(folder)


# ---------------------------------------------------------------------------
# What WRF Runs hands on
# ---------------------------------------------------------------------------

@pytest.fixture()
def ensembles(tmp_path_factory):
    """The module of Ensembles' two nodes."""
    with _staged(ENSEMBLES, tmp_path_factory.mktemp("ensembles"), "ensembles") as module:
        yield module


def _half_way(answer) -> Path:
    """An answer about four runs: one is whole, one broke off, one goes on and one waits. In the first hour 1, 4 and 10 mm of rain fall."""
    return answer(_storm({"name": "bmj", "from": "root", "physics": {"cumulus": "BMJ"}}, {"name": "late", "from": "root"}), {
        "root": {"state": "done", "finished": 3, "rain": 1}, "wsm6": {"state": "failed", "finished": 2, "rain": 4, "says": BROKE_OFF},
        "bmj": {"state": "running", "finished": 1, "rain": 10}, "late": {"state": "on hold"}})


def test_both_nodes_of_ensembles_read_its_fields_as_they_are(answer, wrf_runs, ensembles, tmp_path):
    import numpy as np
    import pandas as pd

    fields, out = wrf_runs(_half_way(answer))["fields"], lambda name: str(tmp_path / name)  # noqa: E731
    made = ensembles.ensemble_map(fields, time="2030-01-09T06:00+02:00", output_file=out)
    assert list(made) == list(UNITS)
    # In the second hour root has 2 mm and wsm6 5. The others have no such hour yet.
    assert np.unique(made["rain"].read(1)).tolist() == [3.5] and np.unique(made["rain"].read(2)).tolist() == [2]
    assert made["rain"].units == ("mm", "runs") and made["rain"].descriptions[0] == "rain: mean, 2030-01-09 06:00"
    made = ensembles.ensemble_map(
        fields, group_by="microphysics", group="WSM6", time="2030-01-09T05:00+02:00", measure="share", limit=dict.fromkeys(UNITS, 4), output_file=out)
    assert np.unique(made["rain"].read(1)).tolist() == [100] and np.unique(made["rain"].read(2)).tolist() == [1]

    over = ensembles.ensemble_over_time(fields, group_by="cumulus")
    rain = over["runs"][over["runs"]["variable"] == "rain"]
    assert rain[["run", "hour", "value"]].values.tolist() == [["root", 0, 1], ["root", 1, 2], ["root", 2, 3], ["wsm6", 0, 4], ["wsm6", 1, 5], ["bmj", 0, 10]]
    assert rain["time"].iloc[0] == pd.Timestamp("2030-01-09 05:00") and set(rain["unit"]) == {"mm"}
    about = dict(zip(rain["run"], rain["about"]))
    assert "state: failed" in about["wsm6"] and "microphysics: WSM6" in about["wsm6"] and "SIGSEGV" not in about["wsm6"]
    groups = over["groups"][over["groups"]["variable"] == "rain"]
    assert _rows(groups[groups["hour"] == 0], "group", "value", "runs") == [["Kain-Fritsch", 2.5, 2], ["BMJ", 10, 1], ["All", 5, 3]]
    # In the first hour twice the spread of all is more than their mean, and a band stops where there is no less rain.
    assert groups["low"].min() == 0


def test_no_run_with_a_finished_hour_is_told_by_ensembles(answer, wrf_runs, ensembles):
    fields = wrf_runs(answer(_storm(), dict.fromkeys(("root", "wsm6"), NEW)))["fields"]
    with pytest.raises(ValueError, match=r"^The runs have no raster yet: what came is a row about each and nothing else\.$"):
        ensembles.ensemble_over_time(fields)


def test_the_line_of_the_readme_hands_on_one_variable(answer, wrf_runs, ensembles, tmp_path):
    import numpy as np

    from utk_curio.sandbox.util.input_names import call_as_node

    [line] = re.findall(r"`(return \[\{part: .*?\])`", (PACKAGE / "README.md").read_text(encoding="utf-8"))
    alone = call_as_node(f"    {line}", {}, wrf_runs(_half_way(answer)), [0])
    made = ensembles.ensemble_map(alone, time="2030-01-09T06:00+02:00", measure="share", limit=5, output_file=lambda name: str(tmp_path / name))
    assert list(made) == ["rain"] and np.unique(made["rain"].read(1)).tolist() == [50]
    assert made["rain"].descriptions[0] == "rain: share that reaches 5 mm, 2030-01-09 06:00"


def _through_an_isolated_run(value, folder: Path):
    """*value* as the node below reads it, when the node that returned it ran in a process of its own with *folder* for its files: described,
    its description checked, its files moved into the store, and loaded from there. Its own rasters are closed by then, as that process is gone."""
    from utk_curio.sandbox.isolation import child, protocol
    from utk_curio.sandbox.util.parsers import load_artifact
    from utk_curio.sandbox.util.rasters import close_datasets
    from utk_curio.sandbox.util.staging import persist_output

    described = json.dumps({"ok": True, "output": child.serialize_output(value, str(folder))})
    close_datasets(value)
    return load_artifact(persist_output(protocol.parse_child_result(described, scratch_dir=str(folder))["output"]))


def _told(raster) -> tuple:
    """All that a raster says of itself, and its numbers."""
    return (raster.read().tolist(), [raster.tags(band) for band in raster.indexes], raster.scales, raster.units, raster.nodata, raster.crs.to_epsg(), raster.transform)


def test_its_fields_keep_all_that_they_say_through_an_isolated_run(store, answer, wrf_runs, tmp_path_factory):
    folder = tmp_path_factory.mktemp("scratch")
    fields = wrf_runs(_half_way(answer), into=folder)["fields"]
    before = [{name: _told(held) if name in UNITS else held for name, held in run.items()} for run in fields]
    back = _through_an_isolated_run(fields, folder)
    assert [list(run) for run in back] == [list(run) for run in before]
    for run, was in zip(back, before):
        assert run["about"] == was["about"] and _rows(run["variables"], "variable", "unit", "lowest") == _rows(was["variables"], "variable", "unit", "lowest")
        assert {name: _told(held) for name, held in run.items() if name in UNITS} == {name: held for name, held in was.items() if name in UNITS}


def test_all_that_it_returns_goes_through_an_isolated_run(store, answer, wrf_runs, ensembles, tmp_path_factory):
    """The table and the fields, as the two parts of one output."""
    folder = tmp_path_factory.mktemp("scratch")
    got = wrf_runs(_half_way(answer), into=folder)
    back = _through_an_isolated_run(got, folder)
    assert list(back) == ["runs", "fields"] and _rows(back["runs"], *got["runs"].columns) == _rows(got["runs"], *got["runs"].columns)
    over = ensembles.ensemble_over_time(back["fields"])
    assert over["runs"]["run"].unique().tolist() == ["root", "wsm6", "bmj"]


def test_forty_runs_go_through_what_an_isolated_run_may_open_and_hand_on(store, answer, wrf_runs, ensembles, tmp_path_factory):
    """As many as Curio takes of one node, with every variable: 480 files, which the node returns open."""
    import resource

    from utk_curio.sandbox.isolation.supervisor import DEFAULT_LIMITS
    from utk_curio.sandbox.util.rasters import close_datasets

    runs, folder = [{"name": f"run-{number}"} for number in range(40)], tmp_path_factory.mktemp("scratch")
    same = {"id": "0123456789abcdef", "state": "done", "finished": 2}
    before = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (DEFAULT_LIMITS["nofile"], before[1]))
    try:
        back = _through_an_isolated_run(wrf_runs(answer(_storm(runs=runs), {run["name"]: same for run in runs}), into=folder)["fields"], folder)
        over = ensembles.ensemble_over_time(back)
        close_datasets(back)
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, before)
    assert len(back) == 40 and len(over["runs"]) == 40 * 2 * len(UNITS)


def test_a_new_node_has_the_words_that_were_agreed(module):
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    assert load_package_manifest(PACKAGE).version == "1.1.0"
    node = _template("wrf-runs")
    assert (node["label"], node["iconRef"], node["summary"]) == (
        "WRF Runs", "fa-solid:cloud-showers-heavy", "Sends weather runs to a server and brings back their hours")
    assert [(widget["label"], widget["type"], widget["default"]) for widget in node["widgets"]] == [
        ("Domain", "choice", "finest"), ("Only the area of the innermost box", "checkbox", False)]
    assert node["widgets"][0]["options"]["choices"] == ["finest", *(str(number + 1) for number in range(module.domains.MOST))]
    assert [(widget["label"], widget["type"], widget["default"]) for widget in _template("wrf-settings")["widgets"]] == [("Server", "text", "")]
    # The README has each of them, and each variable.
    readme = (PACKAGE / "README.md").read_text(encoding="utf-8")
    assert all(f"| {widget['label']} |" in readme for widget in node["widgets"]) and all(f"`{name}`" in readme for name in UNITS)
