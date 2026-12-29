"""``curio.shade@1``: Sun Steps, run the way the canvas runs it.

Sun Steps lists where the sun stands over a place, step by step through the
hours that count. Its node holds its settings and one call of ``sun_steps``,
from the package's module of the same name.

Four things hold its rows to what they should be:

- **Crown Heights.** ``fixtures/shade/crown_heights_*.txt`` hold the code of the
  two nodes that listed the sun's steps there when Sun Steps was written. It
  gives the same times, minutes and suns, step by step, on the example's four
  days and on every day of its year.
- **Autark's page.** ``fixtures/shade/page_suns.json`` holds where the sun
  stands by the page of Shadow Accrual Maps, in New York and in Sydney, for
  2,144 steps of 2024 and early 2025, recorded from its own code
  (``record.mjs``). Each step has the same time, and the sun stands within
  0.02 degrees of its place there from half a degree above the horizon up, and
  over the same point of the compass below that.
- **Published tables.** The US Naval Observatory's equinoxes and solstices of
  13 years, and its sunrises and sunsets where they fall on another day.
- **The clock, worked out by hand.** The hour that daylight saving skips and
  the one that comes twice, north and south of the equator, hours that pass
  midnight, and a whole year of 366 days.

The libraries are imported inside the tests, so a checkout without one fails
its tests alone.
"""

from __future__ import annotations

import ast
import contextlib
import datetime as dt
import hashlib
import inspect
import json
import math
import re
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
PACKAGE_ID = "curio.shade"
PACKAGE = REPO / "packages" / f"{PACKAGE_ID}@1"
MODULE = "sun_steps"
RECORDED = Path(__file__).parent / "fixtures" / "shade"

#: The places the tests take the sun over, each its latitude, its longitude
#: and its time zone. New York's and Sydney's are the page's.
PLACES = {
    "New York": (40.7831, -73.9712, "America/New_York"),
    "Crown Heights": (40.6696, -73.9558, "America/New_York"),
    "Los Angeles": (34.05, -118.25, "America/Los_Angeles"),
    "Reykjavik": (64.15, -21.94, "Atlantic/Reykjavik"),
    "Tromso": (69.65, 18.96, "Europe/Oslo"),
    "Sydney": (-33.87, 151.21, "Australia/Sydney"),
    "Apia": (-13.83, -171.76, "Pacific/Apia"),
    "Kiritimati": (1.87, -157.4, "Pacific/Kiritimati"),
}
COLUMNS = [
    "day", "month", "period", "time", "clock", "minutes", "azimuth", "elevation", "counted_from", "counted_to", "geometry",
]
MINUTE = dt.timedelta(minutes=1)


def _manifest() -> dict:
    return json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))


def _template() -> dict:
    (template,) = [template for template in _manifest()["templates"] if template["id"] == "sun-steps"]
    return template


def _source() -> str:
    return (PACKAGE / _template()["source"]).read_text(encoding="utf-8")


def _recorded(name: str) -> dict:
    return json.loads((RECORDED / name).read_text(encoding="utf-8"))


@contextlib.contextmanager
def _staged(run: Path):
    """While open, the package's module imports by name, staged into the
    folder *run* as the sandbox stages it (``staging.stage_package_modules``)."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    staged = stage_package_modules({"root": str(PACKAGE / "sources"), "names": [MODULE]}, str(run))
    with importable(str(run / staged["root"]), staged["names"]):
        yield


def _run(code: str, widgets: list[dict], value=None):
    """What a Python node whose code is *code* returns for *value* on its
    first circle, its widgets' values written in, run as the sandbox runs it."""
    from utk_curio.backend.app.execution.code_references import resolve_references
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    slots = None if value is None else [0]
    resolved, problems = resolve_references(code, widgets, "python", inputs=[{"slot": 0}])
    assert problems == [], problems
    return call_as_node(textwrap.indent(resolved, "    "), {"curio_layer": curio_layer}, value, slots)


def run_node(layer, code=None, **values):
    """Sun Steps' output for *layer*, its widgets at *values*, as a person
    sets them, else at their defaults. The module must be staged."""
    widgets = _template()["widgets"]
    unknown = sorted(set(values) - {widget["name"] for widget in widgets})
    assert not unknown, f"Sun Steps has no widget {', '.join(unknown)}"
    at = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else widget for widget in widgets]
    return _run(code or _source(), at, layer)


@pytest.fixture(scope="module")
def node(tmp_path_factory):
    """Sun Steps, called with a layer and its widgets' values, as a run of the node runs its code."""
    with _staged(tmp_path_factory.mktemp("run-shade")):
        yield run_node


def _layer(shapes, crs=4326, **columns):
    import geopandas as gpd

    return gpd.GeoDataFrame(columns, geometry=list(shapes), crs=crs)


def _at(place: str, crs=4326, **columns):
    """A layer of one point at *place*, with its time zone, in the system *crs*."""
    from shapely.geometry import Point

    latitude, longitude, zone = PLACES[place]
    return _layer([Point(longitude, latitude)], **{"time_zone": [zone], **columns}).to_crs(crs)


def _box(west, south, east, north, crs=4326, **columns):
    from shapely.geometry import box

    return _layer([box(west, south, east, north)], crs, **columns)


def _observer(place: str):
    from astral import Observer

    return Observer(*PLACES[place][:2])


def _apart(azimuth, elevation, other_azimuth, other_elevation):
    """The angle between two directions, in degrees, for each step."""
    import numpy as np

    def toward(azimuth, elevation):
        around, up = np.radians(np.asarray(azimuth, float)), np.radians(np.asarray(elevation, float))
        return np.stack([np.sin(around) * np.cos(up), np.cos(around) * np.cos(up), np.sin(up)], axis=-1)

    one, other = toward(azimuth, elevation), toward(other_azimuth, other_elevation)
    return np.degrees(np.arctan2(np.linalg.norm(np.cross(one, other), axis=-1), (one * other).sum(axis=-1)))


def _moments(out) -> list[dt.datetime]:
    """The place's clock at the middle of each step."""
    assert all(time.endswith("Z") for time in out["time"])
    return [dt.datetime.fromisoformat(time[:-1]) for time in out["time"]]


# ---------------------------------------------------------------------------
# The package
# ---------------------------------------------------------------------------

def test_the_package_holds_the_node_and_the_module_its_code_calls():
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
    from utk_curio.backend.app.packages.repositories.python_modules import module_names

    manifest = load_package_manifest(PACKAGE)
    assert (manifest.package_id, manifest.major, manifest.name, manifest.publisher, manifest.license) == (
        PACKAGE_ID, 1, "Shade", "Curio", "MIT",
    )
    assert manifest.read_only is True and manifest.kind == "node"
    assert ("sun-steps", "Sun Steps") in [(t.template_id, t.label) for t in manifest.templates]
    assert MODULE in module_names(PACKAGE, manifest)
    # Its settings are its whole content, so it opens on them and a plan starts it whole.
    assert _template()["starterIsContent"] is True and _template()["opensOnControls"] is True


def test_its_integrity_map_holds_each_file_as_it_is():
    recorded = json.loads((PACKAGE / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    files = {
        path.relative_to(PACKAGE).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in PACKAGE.rglob("*") if path.is_file() and path.name != "integrity.json"
    }
    assert recorded == files


def test_a_run_of_the_node_is_handed_the_module(tmp_curio):
    from utk_curio.backend.app.packages.application.python_modules import modules_for_node
    from utk_curio.backend.app.packages.application.store_install import install_package_from_directory
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_directory("guest", PACKAGE)
    assert modules_for_node("guest", f"{PACKAGE_ID}/sun-steps") == {
        "root": str(package_dir("guest", PACKAGE.name) / "sources"), "names": [MODULE],
    }


def test_the_nodes_code_reads_each_widget_once_in_its_one_call(node):
    """Each setting of the function is a widget of its own name, with the
    function's own default, choices and limits."""
    import importlib

    module = importlib.import_module(MODULE)
    widgets = {widget["name"]: widget for widget in _template()["widgets"]}
    assert re.findall(r"\[!! (\w+) !!\]", _source()) == list(widgets)
    called = re.sub(r"\[!! (\w+) !!\]", r"\1", _source().split("return ")[1])
    call = ast.parse(textwrap.dedent(called)).body[0].value
    assert [keyword.arg for keyword in call.keywords] == list(widgets)

    parameters = inspect.signature(module.sun_steps).parameters
    assert list(parameters) == ["layer", *widgets]
    assert {name: widget["default"] for name, widget in widgets.items()} == {
        name: parameters[name].default for name in widgets
    }
    for name, choices in (("period", module.PERIODS), ("hours", module.HOURS)):
        assert widgets[name]["options"]["choices"] == list(choices)
    limits = {name: (widget["options"]["min"], widget["options"]["max"]) for name, widget in widgets.items() if widget["type"] == "number"}
    assert limits == {name: held[:2] for name, held in module.LIMITS.items()}
    # A label is one line of small type over its control, cut where the panel ends.
    assert max(len(widget["label"]) for widget in widgets.values()) <= 30


def test_its_code_names_no_city_and_no_time_zone():
    """The place and its clock come with the layer, so another city changes the node that loads it alone."""
    from zoneinfo import available_timezones

    code = (PACKAGE / "sources" / f"{MODULE}.py").read_text(encoding="utf-8") + _source() + json.dumps(_template()["widgets"])
    zones = {zone for zone in available_timezones() if "/" in zone and not zone.startswith("Etc/")}
    assert len(zones) > 300
    assert not {zone for zone in zones if zone in code}
    cities = {zone.rsplit("/", 1)[1].replace("_", " ") for zone in zones if zone.split("/")[0] not in ("Brazil", "Canada", "Chile", "Mexico", "US")}
    assert {"New York", "Sydney"} <= cities
    assert not {city for city in cities if re.search(rf"\b{re.escape(city)}\b", code)}


def test_the_readme_names_each_widget_and_column_as_they_are():
    text = (PACKAGE / "README.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith("| ")]
    for widget in _template()["widgets"]:
        (row,) = [row for row in rows if f"(`{widget['name']}`)" in row]
        _, label, default, _says = row.split("|", 3)
        assert label.strip() == f"{widget['label']} (`{widget['name']}`)", row
        assert str(widget["default"]) in default, row
    said = " ".join(row.split("|")[1] for row in rows)
    assert all(f"`{column}`" in said for column in COLUMNS if column != "geometry")


# ---------------------------------------------------------------------------
# Crown Heights, as its own nodes list its steps
# ---------------------------------------------------------------------------

#: The example's names of its four days, with the choice that gives each, the
#: day it is and how many steps it has.
FOUR_DAYS = {
    "Spring equinox": ("March equinox", "2027-03-20", 55),
    "Summer solstice": ("June solstice", "2027-06-21", 73),
    "Fall equinox": ("September equinox", "2027-09-23", 55),
    "Winter solstice": ("December solstice", "2027-12-21", 38),
}
#: What the two nodes count: 1.5 hours after sunrise to 1.5 before sunset, in steps of 10 minutes.
CROWN_HEIGHTS = {"hours": "Sunrise to sunset", "margin": 1.5, "step": 10}


def _crown_heights(name: str, **values):
    """What the node of Crown Heights whose code is in *name* gives, as a run of it runs it."""
    widgets = [{"name": key, "type": "text", "value": value} for key, value in values.items()]
    return _run((RECORDED / name).read_text(encoding="utf-8"), widgets)


def _the_same_suns(out, east, north, cot, minutes):
    """*out*'s steps are those of Crown Heights: as long, with the sun where
    it is there. Its nodes turn the azimuth from true north to the grid's, by
    one angle for all, and give the sun's height as a cotangent."""
    import numpy as np
    from pyproj import Proj

    assert out["minutes"].tolist() == list(minutes)
    turn = (np.degrees(np.arctan2(east, north)) - out["azimuth"].to_numpy() + 180) % 360 - 180
    latitude, longitude, _zone = PLACES["Crown Heights"]
    grid = Proj("EPSG:32618").get_factors(longitude, latitude).meridian_convergence
    assert np.ptp(turn) < 1e-9 and turn[0] == pytest.approx(-grid, abs=1e-3) and grid > 0.6
    assert 1 / np.tan(np.radians(out["elevation"].to_numpy())) == pytest.approx(np.asarray(cot), rel=1e-9)


@pytest.mark.parametrize("name", list(FOUR_DAYS))
def test_the_steps_of_a_day_in_crown_heights_are_as_they_were(node, name):
    period, day, count = FOUR_DAYS[name]
    theirs = _crown_heights("crown_heights_day.txt", day=name)
    out = node(_at("Crown Heights"), period=period, **CROWN_HEIGHTS)
    assert len(out) == len(theirs) == count
    assert set(out["day"]) == {day} and set(out["period"]) == {period}
    for column, there in (("time", "time"), ("clock", "clock"), ("counted_from", "window_from"), ("counted_to", "window_to")):
        assert out[column].tolist() == theirs[there].tolist(), column
    assert out.geometry.geom_equals(theirs.geometry).all() and out.crs == theirs.crs
    _the_same_suns(out, theirs["east"], theirs["north"], theirs["cot"], theirs["minutes"])


def test_the_steps_of_a_year_in_crown_heights_are_as_they_were(node):
    import numpy as np

    theirs = _crown_heights("crown_heights_year.txt")
    out = node(_at("Crown Heights"), period="Whole year", **CROWN_HEIGHTS)
    assert len(out) == 20_332
    days = out.groupby("day", sort=False)
    assert list(days.groups) == theirs["date"].tolist() and len(days) == 365
    assert days.size().tolist() == theirs["step_count"].tolist()
    assert days["counted_from"].agg(["first", "nunique"]).values.tolist() == [[began, 1] for began in theirs["window_from"]]
    assert days["counted_to"].agg(["first", "nunique"]).values.tolist() == [[ended, 1] for ended in theirs["window_to"]]
    assert days["minutes"].sum().tolist() == pytest.approx(theirs["window_min"].tolist())
    _the_same_suns(out, *np.asarray(theirs["steps"].iloc[0]).T)


# ---------------------------------------------------------------------------
# Autark's page
# ---------------------------------------------------------------------------

def test_the_recording_is_of_the_pages_own_code():
    source = _recorded("SOURCE.json")
    script = (RECORDED / "record.mjs").read_text(encoding="utf-8")
    page = source["page_suns.json"]
    commit = page["commit"][:11]
    assert f"const COMMIT = '{commit}';" in script and f"const SUNCALC = '{page['suncalc']}';" in script
    assert "/Users/" not in script and list(page["files"]) == [re.search(r"const SOLAR = '(.+)';", script)[1]]
    assert commit in (PACKAGE / "sources" / f"{MODULE}.py").read_text(encoding="utf-8").replace("\n", " ")
    assert set(source) == {path.name for path in RECORDED.iterdir()} - {"SOURCE.json", "record.mjs"}
    held = _recorded("page_suns.json")
    assert sum(len(azimuths) for period in held["periods"] for _first, azimuths, _up in period["suns"]) == 2_144
    assert {name: tuple(place.values()) for name, place in held["places"].items()} == {
        name: PLACES[name] for name in ("New York", "Sydney")
    }


@pytest.mark.parametrize(
    "recorded", _recorded("page_suns.json")["periods"],
    ids=lambda period: f"{period['place'].replace(' ', '-')}-{period['first_day']}-{period['length']}h",
)
def test_each_step_has_the_pages_time_and_its_sun_within_a_fiftieth_of_a_degree(node, recorded):
    """The two libraries bend the light of a sun below the horizon
    differently, by up to half a degree, so its height is held to a fiftieth
    from half a degree up, where the sun itself is above it, and its azimuth
    always."""
    import numpy as np
    from zoneinfo import ZoneInfo

    settings = {key: recorded[key] for key in ("first_day", "days", "start", "length", "step")}
    out = node(_at(recorded["place"]), period="From the first day", **settings)

    zone, step = ZoneInfo(PLACES[recorded["place"]][2]), recorded["step"] * MINUTE
    instants = [
        dt.datetime.fromisoformat(first) + place * step
        for first, azimuths, _elevations in recorded["suns"] for place in range(len(azimuths))
    ]
    assert out["time"].tolist() == [f"{at.astimezone(zone).replace(tzinfo=None).isoformat()}Z" for at in instants]
    assert set(out["minutes"]) == {recorded["step"]} and out["day"].nunique() == recorded["days"] == len(recorded["suns"])

    azimuth, elevation = (np.concatenate([day[k] for day in recorded["suns"]]) for k in (1, 2))
    assert _apart(out["azimuth"], elevation, azimuth, elevation).max() < 0.02
    risen = elevation > 0.5
    assert risen.sum() >= 9
    assert _apart(out["azimuth"], out["elevation"], azimuth, elevation)[risen].max() < 0.02
    assert np.abs(out["elevation"] - elevation).max() < 0.5
    set_down = elevation < -0.1
    assert (out["elevation"][set_down] < 0).all()


# ---------------------------------------------------------------------------
# The clock
# ---------------------------------------------------------------------------

#: A time that daylight saving skips and one that comes twice, in both halves
#: of the Earth: the place, the day and the time, the moment it is, in UTC,
#: and what the clock then shows. Autark's page reads Sydney's skipped time as
#: 1:30 AM, against its own notes.
CLOCK_CHANGES = {
    "skipped in New York": ("New York", "2024-03-10", "02:30", "2024-03-10T07:30+00:00", "3:30 AM EDT"),
    "twice in New York": ("New York", "2024-11-03", "01:30", "2024-11-03T05:30+00:00", "1:30 AM EDT"),
    "skipped in Sydney": ("Sydney", "2024-10-06", "02:30", "2024-10-05T16:30+00:00", "3:30 AM AEDT"),
    "twice in Sydney": ("Sydney", "2024-04-07", "02:30", "2024-04-06T15:30+00:00", "2:30 AM AEDT"),
}


@pytest.mark.parametrize("change", list(CLOCK_CHANGES))
def test_a_time_that_is_skipped_is_an_hour_on_and_one_that_comes_twice_is_the_first(node, change):
    from astral.sun import azimuth, elevation

    place, day, start, instant, shows = CLOCK_CHANGES[change]
    out = node(_at(place), period="From the first day", first_day=day, start=start, length=0)
    assert (out["day"].tolist(), out["clock"].tolist()) == ([day], [shows])
    # Night on both sides of the Earth: where the sun is tells the moment.
    at, observer = dt.datetime.fromisoformat(instant), _observer(place)
    assert out["azimuth"].tolist() == pytest.approx([azimuth(observer, at)])
    assert out["elevation"].tolist() == pytest.approx([elevation(observer, at)]) and out["elevation"].iloc[0] < 0


def test_a_day_whose_clocks_change_counts_real_hours(node):
    """24 hours from midnight end at 11 PM on the day of 25 hours and at 1 AM
    after the day of 23. The two steps of the hour that comes twice have one
    time, and the letters of the clock tell them apart."""
    whole = {"period": "From the first day", "start": "00:00", "length": 24, "step": 60}
    longer = node(_at("New York"), first_day="2024-11-03", **whole)
    assert longer["clock"].tolist()[:4] == ["12:30 AM EDT", "1:30 AM EDT", "1:30 AM EST", "2:30 AM EST"]
    assert longer["time"].iloc[1] == longer["time"].iloc[2] == "2024-11-03T01:30:00Z"
    assert set(longer["counted_from"]) == {"12:00 AM EDT"} and set(longer["counted_to"]) == {"11:00 PM EST"}
    shorter = node(_at("New York"), first_day="2024-03-10", **whole)
    assert shorter["clock"].tolist()[:3] == ["12:30 AM EST", "1:30 AM EST", "3:30 AM EDT"]
    assert set(shorter["counted_to"]) == {"1:00 AM EDT"}
    assert len(longer) == len(shorter) == 24


def test_hours_past_midnight_stay_with_the_day_they_began_on(node):
    out = node(_at("New York"), period="From the first day", first_day="2027-01-31", days=2, start="20:00", length=8, step=60)
    assert out["day"].tolist() == ["2027-01-31"] * 8 + ["2027-02-01"] * 8
    assert out["month"].tolist() == [1] * 8 + [2] * 8
    assert out["time"].tolist()[3:5] == ["2027-01-31T23:30:00Z", "2027-02-01T00:30:00Z"]


def test_a_zone_with_no_letters_of_its_own_shows_its_offset(node):
    from shapely.geometry import Point

    out = node(_layer([Point(-46.63, -23.55)], time_zone=["America/Sao_Paulo"]), length=0)
    assert out["clock"].tolist() == ["8:00 AM UTC-03"]


#: Sunrise and sunset by the US Naval Observatory (aa.usno.navy.mil, read on
#: 2026-12-28), as the clock of each place shows them, where they fall on
#: another day: a sunset on the next day in UTC, a sunrise on the day before,
#: two islands across the date line, whose clock is a day ahead of the sun's
#: own date, a sunset after midnight, and one place nearer a pole.
PUBLISHED = {
    "Los Angeles": ("2027-06-21T05:42", "2027-06-21T20:08"),
    "Sydney": ("2027-06-21T07:00", "2027-06-21T16:54"),
    "Apia": ("2027-06-21T06:49", "2027-06-21T18:08"),
    "Kiritimati": ("2027-12-21T06:27", "2027-12-21T18:28"),
    "Reykjavik": ("2027-06-21T02:55", "2027-06-22T00:04"),
    "Tromso": ("2027-03-20T05:45", "2027-03-20T18:01"),
}


@pytest.mark.parametrize("place", list(PUBLISHED))
def test_a_day_runs_from_its_own_sunrise_to_its_own_sunset(node, place):
    rise, down = (dt.datetime.fromisoformat(moment) for moment in PUBLISHED[place])
    out = node(_at(place), period="From the first day", first_day=str(rise.date()), hours="Sunrise to sunset", margin=0, step=60)
    minutes, moments = out["minutes"].tolist(), _moments(out)
    assert set(out["day"]) == {str(rise.date())}
    began, ended = moments[0] - minutes[0] / 2 * MINUTE, moments[-1] + minutes[-1] / 2 * MINUTE
    assert abs(began - rise) < 2 * MINUTE and abs(ended - down) < 2 * MINUTE, (began, ended)
    # The last step is cut short by the sunset, and the steps cover the day.
    assert set(minutes[:-1]) == {60} and 0 < minutes[-1] < 60
    assert sum(minutes) == pytest.approx((ended - began) / MINUTE)
    assert (out["elevation"].iloc[1:-1] > 0).all()


def test_a_start_by_the_clock_is_not_read_from_sunrise_to_sunset(node):
    day = {"hours": "Sunrise to sunset", "margin": 1, "step": 60}
    assert node(_at("Sydney"), start="at dawn", **day).equals(node(_at("Sydney"), **day))


# ---------------------------------------------------------------------------
# The hours of a day
# ---------------------------------------------------------------------------

def test_the_hours_by_the_clock_are_cut_into_steps_and_the_last_one_may_be_shorter(node):
    out = node(_at("New York"), start="7:45", length=2.5, step=60)
    assert out["minutes"].tolist() == [60, 60, 30]
    assert out["time"].tolist() == ["2027-06-21T08:15:00Z", "2027-06-21T09:15:00Z", "2027-06-21T10:00:00Z"]
    assert out["clock"].tolist() == ["8:15 AM EDT", "9:15 AM EDT", "10:00 AM EDT"]
    assert set(out["counted_from"]) == {"7:45 AM EDT"} and set(out["counted_to"]) == {"10:15 AM EDT"}


def test_at_night_the_sun_is_below_the_horizon_and_the_steps_stay(node):
    """On an equinox the sun is up for about half of the day's 24 hours: from
    7:00 AM to 7:08 PM in New York, where the clock is an hour ahead."""
    out = node(_at("New York"), period="March equinox", start="00:00", length=24, step=60)
    assert len(out) == 24 and out["minutes"].sum() == 24 * 60
    assert (out["elevation"] > 0).tolist() == [False] * 7 + [True] * 12 + [False] * 5
    # It is lowest around midnight, about as far below the horizon as it was above it.
    assert out["elevation"].min() == pytest.approx(-out["elevation"].max(), abs=1)


def test_a_length_of_0_is_one_moment_a_day(node):
    out = node(_at("New York"), period="90 days from the December solstice", start="12:00", length=0)
    assert len(out) == out["day"].nunique() == 90 and set(out["minutes"]) == {1}
    assert out["time"].tolist() == [f"{day}T12:00:00Z" for day in out["day"]]
    # The clocks go on an hour on March 12, 2028, a week before the last of these days.
    assert out["clock"].tolist() == ["12:00 PM EST" if day < "2028-03-12" else "12:00 PM EDT" for day in out["day"]]
    assert set(out["clock"]) == {"12:00 PM EST", "12:00 PM EDT"}
    assert out["counted_from"].tolist() == out["counted_to"].tolist() == out["clock"].tolist()


def test_with_no_time_zone_hours_are_counted_by_the_sun_and_it_says_so(node, capsys):
    """12:00 is then the moment the sun is highest, to the minute, each day:
    due south in New York and due north in Sydney."""
    import geopandas as gpd

    for place, toward in (("New York", 180), ("Sydney", 0)):
        layer = _at(place).drop(columns="time_zone")
        before, out, after = (node(layer, period="Whole year", start=start, length=0) for start in ("11:59", "12:00", "12:01"))
        assert isinstance(out, gpd.GeoDataFrame) and len(out) == 365
        assert (out["elevation"] > before["elevation"]).all() and (out["elevation"] > after["elevation"]).all()
        assert max(abs((azimuth - toward + 180) % 360 - 180) for azimuth in out["azimuth"]) < 0.2
        assert set(out["clock"]) == {"12:00 PM by the sun"}
        told = capsys.readouterr().out
        assert "No row names its time zone in a column time_zone, so hours are counted by the sun, which is highest at 12:00" in told
        assert "add that column in the node that makes the layer" in told
    # A column that says nothing is as good as none, and the sun is as high so long before 12:00 as after it.
    out = node(_at("New York", time_zone=[None]), start="08:00", length=8, step=60)
    assert out["elevation"].tolist() == pytest.approx(out["elevation"].tolist()[::-1], abs=0.1)


# ---------------------------------------------------------------------------
# The days
# ---------------------------------------------------------------------------

#: The equinoxes and solstices of some years, in universal time, by the US
#: Naval Observatory (aa.usno.navy.mil, read on 2026-12-28).
TURNS = {
    1990: ("1990-03-20T21:19", "1990-06-21T15:33", "1990-09-23T06:56", "1990-12-22T03:07"),
    2000: ("2000-03-20T07:35", "2000-06-21T01:48", "2000-09-22T17:28", "2000-12-21T13:37"),
    2010: ("2010-03-20T17:32", "2010-06-21T11:28", "2010-09-23T03:09", "2010-12-21T23:38"),
    2020: ("2020-03-20T03:50", "2020-06-20T21:44", "2020-09-22T13:31", "2020-12-21T10:02"),
    2023: ("2023-03-20T21:24", "2023-06-21T14:58", "2023-09-23T06:50", "2023-12-22T03:27"),
    2024: ("2024-03-20T03:06", "2024-06-20T20:51", "2024-09-22T12:44", "2024-12-21T09:20"),
    2025: ("2025-03-20T09:01", "2025-06-21T02:42", "2025-09-22T18:19", "2025-12-21T15:03"),
    2026: ("2026-03-20T14:46", "2026-06-21T08:24", "2026-09-23T00:05", "2026-12-21T20:50"),
    2027: ("2027-03-20T20:25", "2027-06-21T14:11", "2027-09-23T06:02", "2027-12-22T02:42"),
    2028: ("2028-03-20T02:17", "2028-06-20T20:02", "2028-09-22T11:45", "2028-12-21T08:19"),
    2030: ("2030-03-20T13:52", "2030-06-21T07:31", "2030-09-22T23:27", "2030-12-21T20:09"),
    2040: ("2040-03-20T00:11", "2040-06-20T17:46", "2040-09-22T09:45", "2040-12-21T06:33"),
    2050: ("2050-03-20T10:19", "2050-06-21T03:33", "2050-09-22T19:28", "2050-12-21T16:38"),
}
TURN_NAMES = ("March equinox", "June solstice", "September equinox", "December solstice")


@pytest.mark.parametrize("year", list(TURNS))
def test_an_equinox_or_a_solstice_is_the_day_it_falls_on_by_the_places_clock(node, year):
    """Any day of a year stands for it. New York and Sydney often have it on two days."""
    from zoneinfo import ZoneInfo

    for place in ("New York", "Sydney"):
        found = [node(_at(place), period=turn, first_day=f"{year}-08-05", length=0)["day"].tolist() for turn in TURN_NAMES]
        there = ZoneInfo(PLACES[place][2])
        moments = [dt.datetime.fromisoformat(f"{moment}+00:00").astimezone(there) for moment in TURNS[year]]
        assert found == [[str(moment.date())] for moment in moments], place


def test_a_season_is_the_90_days_from_a_turn_of_the_year(node):
    """From December 21, 2027: 11 days, 31, the 29 of a leap year, and 19."""
    out = node(_at("New York"), period="90 days from the December solstice", first_day="2027-07-01", length=0)
    assert out["day"].iloc[[0, -1]].tolist() == ["2027-12-21", "2028-03-19"]
    assert out.groupby("month", sort=False).size().to_dict() == {12: 11, 1: 31, 2: 29, 3: 19}
    assert set(out["period"]) == {"90 days from the December solstice"}


@pytest.mark.parametrize(("settings", "first", "last", "count", "called"), [
    ({"period": "Whole year", "first_day": "2027-06-21"}, "2027-01-01", "2027-12-31", 365, "Whole year"),
    ({"period": "Whole year", "first_day": "2028-06-21"}, "2028-01-01", "2028-12-31", 366, "Whole year"),
    ({"period": "From the first day", "first_day": "2027-03-01", "days": 366}, "2027-03-01", "2028-02-29", 366, "366 days from 2027-03-01"),
    ({"period": "From the first day", "first_day": "2026-11-01", "days": 61}, "2026-11-01", "2026-12-31", 61, "61 days from 2026-11-01"),
    ({"period": "From the first day", "first_day": "2026-11-01"}, "2026-11-01", "2026-11-01", 1, "2026-11-01"),
], ids=["a-year", "a-leap-year", "366-days", "two-months", "one-day"])
def test_each_day_of_a_period_is_there_once_in_order(node, settings, first, last, count, called):
    out = node(_at("Sydney"), length=2, step=60, **settings)
    days = [str(dt.date.fromisoformat(first) + n * dt.timedelta(days=1)) for n in range(count)]
    assert days[-1] == last
    assert out["day"].tolist() == [day for day in days for _step in range(2)]
    assert out["month"].tolist() == [int(day[5:7]) for day in out["day"]]
    assert out["time"].is_monotonic_increasing and set(out["period"]) == {called}


# ---------------------------------------------------------------------------
# The place, from whatever layer it is given
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("crs", ["EPSG:3395", "EPSG:3857", "EPSG:32618", "EPSG:2263", "EPSG:4269", "OGC:CRS84"])
def test_the_place_is_the_same_from_a_layer_in_any_system(node, crs):
    """In a web map's units, in meters, in feet and in degrees."""
    ours, theirs = node(_at("New York"), step=60), node(_at("New York", crs), step=60)
    assert _apart(ours["azimuth"], ours["elevation"], theirs["azimuth"], theirs["elevation"]).max() < 1e-4
    assert theirs.crs == "EPSG:4326" and theirs["time"].tolist() == ours["time"].tolist()
    assert theirs.geometry.x.tolist() == pytest.approx(ours.geometry.x.tolist(), abs=1e-4)


def test_a_national_system_with_a_meridian_of_its_own_gives_the_same_place(node):
    """France's old maps count from Paris, in grads: 90 degrees are 100 there."""
    from shapely.geometry import Point

    paris = _layer([Point(2.3365, 48.8504)], time_zone=["Europe/Paris"])
    ours, theirs = node(paris, length=0), node(paris.to_crs("EPSG:27572"), length=0)
    assert _apart(ours["azimuth"], ours["elevation"], theirs["azimuth"], theirs["elevation"]).max() < 1e-3


def test_the_place_is_the_middle_of_the_layers_box(node, capsys):
    out = node(_box(-74.0, 40.7, -73.9, 40.8, time_zone=["America/New_York"]))
    assert {(round(point.x, 9), round(point.y, 9)) for point in out.geometry} == {(-73.95, 40.75)}
    assert capsys.readouterr().out == (
        "32 steps on 1 day, 2027-06-21, 32 with the sun up over 40.7500 N, 73.9500 W, the middle of the layer.\n"
        "Hours are those of the clock of America/New_York.\n"
    )


@pytest.mark.parametrize(("east", "middle"), [(-179.9, 179.95), (-179.6, -179.9)])
def test_a_layer_across_the_180th_meridian_has_its_middle_there(node, east, middle):
    """Two halves of an island, one at each end of the scale of longitudes."""
    import pandas as pd

    halves = [_box(179.8, -17, 180, -16.8), _box(-180, -17, east, -16.8)]
    out = node(pd.concat(halves, ignore_index=True).assign(time_zone="Pacific/Fiji"), length=0)
    assert (round(out.geometry.x.iloc[0], 9), round(out.geometry.y.iloc[0], 9)) == (middle, -16.9)
    assert 0 < out["azimuth"].iloc[0] < 90, "a morning, with the sun in the northeast"


#: What autk-db 5.0.0 gives back for an area of Chicago and a point that names
#: its clock, loaded in one Autark node, as the node hands them on: records of
#: a name, a type and GeoJSON, in World Mercator.
def _autark_layers():
    crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::3395"}}
    ring = [[-9756040.17, 5115978.43], [-9753813.78, 5115978.43], [-9753813.78, 5112999.29], [-9756040.17, 5112999.29], [-9756040.17, 5115978.43]]

    def layer(name, kind, geometry, properties):
        feature = {"type": "Feature", "id": "autk-feature-0", "geometry": geometry, "properties": properties}
        return {"name": name, "type": kind, "geojson": {"type": "FeatureCollection", "features": [feature], "crs": crs}}

    return [
        layer("area", "polygons", {"type": "Polygon", "coordinates": [ring]}, {"name": "the Loop"}),
        layer("place", "points", {"type": "Point", "coordinates": [-9754926.98, 5114488.74]}, {"time_zone": "America/Chicago"}),
    ]


def _through_a_compute_step(layers):
    """*layers* as an Autark node that computes hands them on, read as a run reads its input."""
    from utk_curio.sandbox.util.stored_inputs import read_stored

    return read_stored({"dataType": "outputs", "data": [
        {"dataType": "geodataframe", "data": layer["geojson"], "layerName": layer["name"], "layerType": layer["type"],
         **({"workspace": layer["workspace"]} if "workspace" in layer else {})} for layer in layers
    ]})


def _clocks_of(*cities):
    """The table ``place`` of each of *cities*, a place and the workspace it is
    in, None for the default one, as an Autark node hands them on."""
    return [
        {"name": "place", "type": "points", "geojson": json.loads(_at(city, "EPSG:3395").to_json()),
         **({"workspace": workspace} if workspace else {})} for city, workspace in cities
    ]


def _with_tables_among_them(layers):
    """Beside *layers*, a table with no shapes as an Autark node hands one on, and a Python node's."""
    import pandas as pd

    rows = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": None, "properties": {"year": 2027}}]}
    return [{"name": "years", "geojson": rows}, pd.DataFrame({"a": [1]}), *layers]


FORMS = {
    "an Autark node's records": lambda: _autark_layers(),
    "an Autark node's layers after a compute step": lambda: _through_a_compute_step(_autark_layers()),
    "the same with tables among them": lambda: _with_tables_among_them(_autark_layers()),
    "a Python node's dict": lambda: dict(zip(("area", "place"), _through_a_compute_step(_autark_layers()))),
    "a Data Pool's inputs": lambda: [_autark_layers()[:1], [_autark_layers()[1:]]],
    "GeoJSON that names no system": lambda: [{"name": "place", "geojson": {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-87.63, 41.88]}, "properties": {"time_zone": "America/Chicago"}},
    ]}}],
}


@pytest.mark.parametrize("form", list(FORMS))
def test_of_several_layers_the_one_that_names_its_clock_is_read(node, form, capsys):
    out = node(FORMS[form](), step=60)
    assert "over 41.8800 N, 87.6300 W, the middle of place.\nHours are those of the clock of America/Chicago.\n" in capsys.readouterr().out
    assert out["clock"].iloc[0] == "8:30 AM CDT"
    assert out.geometry.x.tolist() == pytest.approx([-87.63] * 8, abs=1e-6)


#: New York and then Sydney, each with its clock, in one input, and what the
#: node's code names each by. A table's name is enough where one alone has it.
#: Two of one name go by their workspaces, ``autk`` the default one, and what no
#: chip tells apart by its place in the input.
SEVERAL = {
    "a Python node's dict": (
        lambda: {"home": _at("New York"), "harbour": _at("Sydney")}, "home, harbour"),
    "two workspaces": (
        lambda: _clocks_of(("New York", "east"), ("Sydney", "south")), "east/place, south/place"),
    "two workspaces after a compute step": (
        lambda: _through_a_compute_step(_clocks_of(("New York", "east"), ("Sydney", "south"))), "east/place, south/place"),
    "the default workspace and another": (
        lambda: _clocks_of(("New York", None), ("Sydney", "south")), "autk/place, south/place"),
    "two names in two workspaces": (
        lambda: [{**_clocks_of(("New York", "east"))[0], "name": "home"}, *_clocks_of(("Sydney", "south"))], "home, place"),
    "two Autark nodes on a Data Pool": (
        lambda: [_clocks_of(("New York", None)), _clocks_of(("Sydney", None))], None),
    "a Python node's tuple": (
        lambda: (_at("New York"), _at("Sydney")), None),
}


@pytest.mark.parametrize("several", list(SEVERAL))
def test_several_places_are_refused_with_how_to_name_one_and_that_reads_it(node, several):
    made, names = SEVERAL[several]
    written = [f"[!! input_0:{name} !!]" for name in names.split(", ")] if names else ["input_0[0]", "input_0[1]"]
    with pytest.raises(ValueError) as refused:
        node(made())
    assert str(refused.value) == (
        f"The input has 2 layers with a column time_zone{f': {names}' if names else ''}. Sun Steps takes one place: in the node's "
        f"code, write its {'chip' if names else 'place in it'}, such as {written[0]}, in place of input_0."
    )
    for one, morning in zip(written, ("8:00 AM EDT", "8:00 AM AEST")):
        out = node(made(), _source().replace("    input_0,", f"    {one},"), length=0)
        assert out["clock"].tolist() == [morning], one


def test_where_no_layer_names_a_clock_the_first_with_a_shape_is_the_place(node, capsys):
    layers = _with_tables_among_them(_autark_layers()[:1])
    out = node(layers, start="12:00", length=0)
    assert out["clock"].tolist() == ["12:00 PM by the sun"]
    assert "the middle of area.\nNo row names its time zone" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# What it stops at
# ---------------------------------------------------------------------------

#: What Sun Steps stops at, but for several places (``SEVERAL``): the input and
#: the settings it is given, then the words that say what is wrong and those
#: that say what to do.
REFUSALS = {
    "no layer": (
        lambda: 5, {}, "The input is no layer", "Connect a node that gives a layer of the place"),
    "a table with no shapes": (
        lambda: _with_tables_among_them([])[1], {}, "The input is no layer", "as a GeoDataFrame, or an Autark node that loads one"),
    "a layer of no rows": (
        lambda: _at("New York").iloc[:0], {}, "The layer has no shape, so nothing says where it is", "Connect a layer that has one"),
    "a layer whose shapes are missing": (
        lambda: _layer([None], time_zone=["America/New_York"]), {}, "The layer has no shape", "Connect a layer that has one, a point or an area"),
    "a clock with no shape": (
        lambda: [_autark_layers()[0], {"name": "clock", "geojson": {"features": [{"type": "Feature", "geometry": None, "properties": {"time_zone": "America/Chicago"}}]}}],
        {}, "clock has no shape", "Connect a layer that has one"),
    "no coordinate system": (
        lambda: _at("New York").set_crs(None, allow_override=True), {},
        "The layer names no coordinate system", "Set it in the node that makes the layer, with set_crs"),
    "meters said to be degrees": (
        lambda: _at("New York", "EPSG:32618").set_crs(4326, allow_override=True), {},
        "is at latitude 4,515,188.7 and longitude 586,807.4, which is nowhere on Earth", "Set the right one in the node that makes the layer"),
    "two time zones in one layer": (
        lambda: _layer([*_at("New York").geometry, *_at("Los Angeles").geometry], time_zone=["America/New_York", "America/Los_Angeles"]), {},
        "The rows of the layer are in 2 time zones: America/Los_Angeles, America/New_York", "keep the rows of one time zone in the node above"),
    "a time zone that does not exist": (
        lambda: _at("New York", time_zone=["Nowhere/New York"]), {},
        "There is no time zone 'Nowhere/New York'", "write in time_zone the name the tz database has for it, in the form Area/City"),
    "a time zone that is a number": (
        lambda: _at("New York", time_zone=[-5]), {}, "There is no time zone '-5'", "write in time_zone the name the tz database has for it"),
    # Of a year's days, the first of the shortest: suntime gives December 20 to 23 the same 4 hours and 6 minutes.
    "a margin that leaves nothing": (
        lambda: _at("Reykjavik"), {"period": "Whole year", "hours": "Sunrise to sunset", "margin": 3},
        "On 2027-12-20 the sun is up for 4.1 hours at 64.1500 N, 21.9400 W, and 3 hours left out at each end leave nothing",
        "Leave out less than half of that, or count hours by the clock"),
    "a day the sun never sets": (
        lambda: _at("Tromso"), {"hours": "Sunrise to sunset"},
        "On 2027-06-21 the sun never sets at 69.6500 N, 18.9600 E", "Count hours by the clock, or take days on which it rises and sets"),
    "a year with days it never rises": (
        lambda: _at("Tromso"), {"period": "Whole year", "hours": "Sunrise to sunset"},
        "On 2027-01-01 the sun never rises at 69.6500 N", "Count hours by the clock"),
    "a start in words": (
        lambda: _at("New York"), {"start": "8am"}, "The start, '8am', is no time", "Write its hour and minutes, 00:00 to 23:59, such as 08:00"),
    "a start at 24:00": (
        lambda: _at("New York"), {"start": "24:00"}, "The start, '24:00', is no time", "00:00 to 23:59"),
    "a first day the month does not have": (
        lambda: _at("New York"), {"first_day": "2027-02-30"}, "The first day, '2027-02-30', is no date", "such as 2027-06-21"),
    "a period of another name": (
        lambda: _at("New York"), {"period": "Summer"}, "period is 'Summer'", "Choose one of these: March equinox, June solstice"),
    "hours of another name": (
        lambda: _at("New York"), {"hours": "All day"}, "hours is 'All day'", "Choose one of these: By the clock, Sunrise to sunset"),
    "more days than a year has": (
        lambda: _at("New York"), {"days": 367}, "days is 367", "Give it from 1 to 366 days"),
    "more hours than a day has": (
        lambda: _at("New York"), {"length": 25}, "length is 25", "Give it from 0 to 24 hours"),
    "a margin under 0": (
        lambda: _at("New York"), {"margin": -1}, "margin is -1", "Give it from 0 to 12 hours"),
    "a step of 0 minutes": (
        lambda: _at("New York"), {"step": 0}, "step is 0", "Give it from 1 to 1440 minutes"),
}


@pytest.mark.parametrize("what", list(REFUSALS))
def test_it_stops_with_what_is_wrong_and_what_to_do(node, what):
    layer, settings, wrong, to_do = REFUSALS[what]
    with pytest.raises(ValueError) as refused:
        node(layer(), **settings)
    assert wrong in str(refused.value) and to_do in str(refused.value), str(refused.value)


# ---------------------------------------------------------------------------
# What the next node reads
# ---------------------------------------------------------------------------

def _stored(value):
    """*value* as the next node reads it: stored as a run stores an output, and read back."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

    return load_from_duckdb(save_to_duckdb(value, node_id="sun-steps-test"))


def test_a_new_node_lists_the_eight_hours_of_a_june_solstice_and_the_next_node_reads_them(node):
    """The node as it comes from the palette, on the page's own place: 32
    steps of 15 minutes. It is highest around 1 PM, and the sun goes from the
    east to the west by the south."""
    out = _stored(node(_at("New York")))
    assert list(out.columns) == COLUMNS and len(out) == 32
    assert out.crs == "EPSG:4326" and out.__dict__["metadata"]["layerType"] == "points"
    assert set(out["day"]) == {"2027-06-21"} and set(out["month"]) == {6} and set(out["period"]) == {"June solstice"}
    assert set(out["minutes"]) == {15} and out["minutes"].sum() == 8 * 60
    assert out["time"].iloc[[0, -1]].tolist() == ["2027-06-21T08:07:30Z", "2027-06-21T15:52:30Z"]
    assert out["clock"].iloc[[0, -1]].tolist() == ["8:08 AM EDT", "3:53 PM EDT"]
    assert set(out["counted_from"]) == {"8:00 AM EDT"} and set(out["counted_to"]) == {"4:00 PM EDT"}
    assert out["azimuth"].is_monotonic_increasing and out["azimuth"].iloc[0] < 90 < 180 < out["azimuth"].iloc[-1] < 270
    assert out["clock"].iloc[out["elevation"].argmax()] == "12:53 PM EDT"
    # The highest the sun gets there: 90 degrees less the latitude, more the tilt of the Earth.
    assert out["elevation"].max() == pytest.approx(90 - PLACES["New York"][0] + 23.44, abs=0.05)
    assert not any(math.isnan(value) for value in out["elevation"])
