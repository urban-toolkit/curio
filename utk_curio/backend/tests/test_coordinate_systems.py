"""``GET /api/coordinate-systems/<code>``: what the page places a layer in a
system on the map by, for the Map Editor's tools, when its own list of
systems lacks the code, EPSG's or another authority's
(``geo_open.authority_crs_on_the_map``): the system's definition, and places
all over the area it is for, as PROJ puts them on the map.

The tools' own tests (Jest, ``layerCoordinates.ts``) work by the answer
``layerCoordinates.cases.json`` holds, which the route's is compared with
here.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import pytest
from pyproj import CRS

from utk_curio.backend.tests._unit_fixtures import (  # noqa: F401 - fixtures
    app,
    client,
    db,
    tmp_curio,
    user_and_token,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES = REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/editFeatures/layerCoordinates.cases.json"


@pytest.fixture()
def ask(client, user_and_token):  # noqa: F811
    """Asks for a code as the page does, escaped and signed in: the reply's
    status and its JSON."""
    _, token = user_and_token

    def _ask(code):
        reply = client.get(
            f"/api/coordinate-systems/{quote(code, safe='')}", headers={"Authorization": f"Bearer {token}"},
        )
        return reply.status_code, reply.get_json()

    return _ask


@pytest.mark.parametrize("isolation", ["off", "fork"], ids=["in_process", "isolated"])
def test_a_code_answers_with_its_definition_and_places_on_the_map(ask, monkeypatch, isolation):
    """Chicago's State Plane system, in feet. The backend builds it in its own
    process, on a stack whose node code runs isolated too: it reads no file."""
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    held = json.loads(CASES.read_text(encoding="utf-8"))["EPSG:3435"]

    status, system = ask("EPSG:3435")

    assert status == 200, system
    assert set(system) == set(held) == {"definition", "places"}
    assert system["definition"]["name"] == "NAD83 / Illinois East (ftUS)"
    assert CRS.from_json_dict(system["definition"]) == CRS.from_json_dict(held["definition"]) == CRS.from_epsg(3435)
    # A thousandth of a foot, and of a metre on the map.
    assert [pytest.approx(place, abs=1e-3) for place in held["places"]] == system["places"]


def test_a_code_of_another_authority_answers_as_epsgs_does(ask):
    """The contiguous states' Albers, which EPSG has no code for, and
    Chicago's State Plane system by ESRI's code, which PROJ puts where it
    puts EPSG's."""
    status, system = ask("ESRI:102003")
    assert status == 200, system
    assert CRS.from_json_dict(system["definition"]) == CRS.from_authority("ESRI", 102003)
    assert len(system["places"]) == 49

    status, system = ask("ESRI:102671")
    assert status == 200, system
    _, by_epsg = ask("EPSG:3435")
    assert system["definition"]["name"] == "NAD_1983_StatePlane_Illinois_East_FIPS_1201_Feet"
    assert [pytest.approx(place, abs=1e-3) for place in by_epsg["places"]] == system["places"]


@pytest.mark.parametrize("code, unit", [
    ("EPSG:25832", "metre"), ("EPSG:2154", "metre"), ("EPSG:2263", "US survey foot"),
])
def test_a_definition_says_what_its_axes_measure_in(ask, code, unit):
    """Germany's and France's own grids and New York's State Plane system. A
    compute step whose pass measures what is seen from places runs over tables
    in a system the page does not know where each axis says ``metre``
    (``autkComputeBlocks.ts``, ``serverSaysMetres``)."""
    status, system = ask(code)

    assert status == 200, system
    said = [axis["unit"] for axis in system["definition"]["coordinate_system"]["axis"]]
    assert [held if isinstance(held, str) else held["name"] for held in said] == [unit, unit]


def test_the_places_are_all_over_the_systems_area_across_the_180th_meridian_too(ask):
    """New Zealand's longitude and latitude (EPSG:4167), whose area goes from
    160.6 east to 171.2 west, and from 55.9 to 25.9 south."""
    status, system = ask("EPSG:4167")

    assert status == 200, system
    lon, lat = ([round(place[axis], 1) for place in system["places"]] for axis in (0, 1))
    assert set(lon) == {162.6, 166.6, 170.7, 174.7, 178.7, -177.2, -173.2}
    assert set(lat) == {-53.8, -49.5, -45.2, -40.9, -36.6, -32.3, -28.0}
    assert len(set(zip(lon, lat))) == 49


@pytest.mark.parametrize(
    "code",
    ["EPSG:999999", "EPSG:34a5", "EPSG:1234567", "ESRI:999999", "NOBODY:3435", "EPSG:5703", "EPSG:4978", "EPSG:4979"],
    ids=[
        "no_such_code", "no_number", "a_long_number", "no_such_code_of_esris", "no_such_authority",
        "heights_alone", "from_the_centre_of_the_earth", "with_heights",
    ],
)
def test_a_code_no_layer_of_the_map_can_be_in_is_not_found(ask, code):
    status, answer = ask(code)

    assert status == 404
    assert answer == {"error": f"{code} names no coordinate system that Curio can place on the map."}


@pytest.mark.parametrize(
    "text",
    [
        "3435", "EPSG:", "EPSG:3435 ", "EPSG:3435\n", "epsg:3435", "EPSG:4326+5703", "ESRI:102003'", "OGC:CRS84",
        "urn:ogc:def:crs:EPSG::3435", "+proj=utm +zone=16 +datum=NAD83", 'GEOGCS["WGS 84"]', "NAD83 UTM zone 16N",
    ],
)
def test_text_that_is_no_code_is_refused_and_builds_nothing(ask, monkeypatch, text):
    """PROJ builds a system from many a text, its own words and WKT among
    them; the route hands it a code alone."""
    from utk_curio.sandbox.reads import geo_open

    built = []
    monkeypatch.setattr(geo_open, "authority_crs_on_the_map", built.append)

    status, answer = ask(text)

    assert (status, built) == (400, [])
    assert answer == {"error": "Name a coordinate system by its authority's code, as EPSG:3435 or ESRI:102003."}


def test_text_with_a_slash_is_another_address_and_builds_nothing(ask, monkeypatch):
    """A slash ends the code in the address, escaped or not, and no route
    answers the address it makes: a system's own name, as PROJ writes it,
    holds one."""
    from utk_curio.sandbox.reads import geo_open

    built = []
    monkeypatch.setattr(geo_open, "authority_crs_on_the_map", built.append)

    status, _ = ask("NAD83 / UTM zone 16N")

    assert (status, built) == (404, [])


def test_only_a_signed_in_person_is_answered(client):  # noqa: F811
    assert client.get("/api/coordinate-systems/EPSG:3435").status_code == 401
