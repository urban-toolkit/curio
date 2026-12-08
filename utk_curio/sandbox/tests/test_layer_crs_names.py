"""A layer's coordinate system is read from the authority code its
FeatureCollection names (``crs.properties.name``), with any white space around
it: ``AUTH:CODE``, such as ``EPSG:4326``, or a compound one, such as
``EPSG:4326+5703``; its OGC urn, such as ``urn:ogc:def:crs:EPSG::3395`` as
Autark writes it, or ``urn:x-ogc:def:crs:EPSG:6.6:4326``; or its OGC URI,
such as ``http://www.opengis.net/def/crs/EPSG/0/4326``. A layer that names it
any other way is read with no coordinate system, as one that names an unknown
system already is. An Autark raster's grid is read in the coordinate system of
its EPSG code.
"""
from __future__ import annotations

import copy
import json

import pytest

#: Names a layer's coordinate system is read from, without the white space
#: around them.
CODES = [
    "EPSG:4326",
    "urn:ogc:def:crs:EPSG::3395",
    "urn:ogc:def:crs:EPSG:6.6:4326",
    "urn:ogc:def:crs:EPSG:4326",
    "OGC:CRS84",
    "urn:ogc:def:crs:OGC:1.3:CRS84",
    "ESRI:102003",
    "urn:x-ogc:def:crs:EPSG:6.6:4326",
    "urn:x-ogc:def:crs:EPSG::4326",
    "urn:x-ogc:def:crs:EPSG:4326",
    "http://www.opengis.net/def/crs/EPSG/0/4326",
    "http://www.opengis.net/def/crs/OGC/1.3/CRS84",
    "https://www.opengis.net/def/crs/EPSG/0/3395",
    "EPSG:4326+5703",
    "EPSG:4326+EPSG:5703",
    "EPSG:4326 ",
    " EPSG:4326",
    "EPSG:4326\n",
    "\turn:ogc:def:crs:EPSG::3395\n",
    " http://www.opengis.net/def/crs/EPSG/0/4326 ",
]

PROJ_STRING = "+proj=longlat +datum=WGS84 +no_defs"
WKT_4326 = (
    'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
    'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]'
)

#: Names a layer is read with no coordinate system for.
OTHERS = [
    PROJ_STRING,
    WKT_4326,
    "EPSG:4326 +over",
    "EPSG:4326+",
    "EPSG:4326+5703+5714",
    "http://www.opengis.net/def/crs/EPSG/4326",
    "",
]

URN_3395 = "urn:ogc:def:crs:EPSG::3395"
#: An authority code pyproj does not know.
UNKNOWN = "NOSUCHAUTH:1234"


def _collection(name):
    """A FeatureCollection of one point that names its coordinate system *name*."""
    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": name}},
        "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [1.0, 2.0]},
                      "properties": {"a": 1}}],
    }


def _named_by_its_collection(name):
    from utk_curio.sandbox.util.input_layers import _crs_named_by

    return _crs_named_by(_collection(name))


def _named_by_its_envelope(name):
    from utk_curio.sandbox.util.scenario_stack import _declared_crs

    return _declared_crs({"dataType": "geodataframe", "data": _collection(name)})


#: What :func:`_epsg` reads a coordinate system that has no EPSG code as.
NO_EPSG_CODE = "a coordinate system with no EPSG code"


def _epsg(crs):
    """The EPSG code of *crs*: None for no coordinate system, and
    :data:`NO_EPSG_CODE` for one that has no EPSG code."""
    if crs is None:
        return None
    return crs.to_epsg() or NO_EPSG_CODE


@pytest.mark.parametrize("named_by", [_named_by_its_collection, _named_by_its_envelope], ids=["collection", "envelope"])
def test_a_layer_takes_its_coordinate_system_from_an_authority_code(named_by):
    read = {name: named_by(name) for name in CODES + OTHERS}

    assert read == {**{name: name.strip() for name in CODES}, **{name: None for name in OTHERS}}


def test_rows_kept_from_a_page_take_their_coordinate_system_from_an_authority_code(workspace):
    """Rows a page keeps for a run's session, and for a kept run's."""
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.app import app
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    read = {}
    for route, session_id in (("/artifacts/store", "a-page-session"), ("/artifact-sessions/store", new_session_id())):
        for name in (URN_3395, PROJ_STRING):
            response = app.test_client().post(route, json={
                "sessionId": session_id, "value": {"dataType": "geodataframe", "data": _collection(name)},
            })
            try:
                assert response.status_code == 200, response.get_data(as_text=True)
                path = response.get_json()["output"]["path"]
            finally:
                response.close()
            read[route, name] = _epsg(load_from_duckdb(path, session_id=session_id).crs)

    assert read == {
        ("/artifacts/store", URN_3395): 3395,
        ("/artifacts/store", PROJ_STRING): None,
        ("/artifact-sessions/store", URN_3395): 3395,
        ("/artifact-sessions/store", PROJ_STRING): None,
    }


def test_rows_kept_from_a_page_whose_coordinate_system_pyproj_does_not_know_are_read_with_none(workspace):
    """Rows a page keeps for a run's session, and for a kept run's, whose
    FeatureCollection names an authority code pyproj does not know: kept, and
    read with no coordinate system, as an input layer's rows are."""
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.app import app
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    read = {}
    for route, session_id in (("/artifacts/store", "a-page-session"), ("/artifact-sessions/store", new_session_id())):
        response = app.test_client().post(route, json={
            "sessionId": session_id, "value": {"dataType": "geodataframe", "data": _collection(UNKNOWN)},
        })
        try:
            stored = response.status_code, response.get_data(as_text=True)
        finally:
            response.close()
        assert stored[0] == 200, stored
        path = json.loads(stored[1])["output"]["path"]
        read[route] = _epsg(load_from_duckdb(path, session_id=session_id).crs)

    assert read == {"/artifacts/store": None, "/artifact-sessions/store": None}


def test_an_inline_layer_takes_its_coordinate_system_from_an_authority_code():
    from utk_curio.sandbox.util.stored_inputs import read_element

    read = {
        name: _epsg(read_element({"dataType": "geodataframe", "data": _collection(name)}).crs)
        for name in (URN_3395, PROJ_STRING)
    }

    assert read == {URN_3395: 3395, PROJ_STRING: None}


def test_an_autark_rasters_grid_takes_its_coordinate_system_from_its_epsg_code(tmp_path):
    from utk_curio.sandbox.util.rasters import raster_from_envelope

    from .test_rasters import cases

    read = {}
    for name in ("EPSG:32616", PROJ_STRING):
        envelope = copy.deepcopy(cases()[0]["envelope"])
        envelope["data"]["grid"]["crs"] = name
        dataset = raster_from_envelope(envelope, tmp_path)
        try:
            read[name] = _epsg(dataset.crs)
        finally:
            dataset.close()

    assert read == {"EPSG:32616": 32616, PROJ_STRING: None}
