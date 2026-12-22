"""What names a geo table's coordinate system, from the node that made it to the
page, which draws the table on an Autark map by that name alone.

The name is taken once, as the table is stored (``codec.crs_name``): its EPSG
code, whatever text the node gave the system as, else its code of another
authority, else, for a projected system no authority names, what the system
calls itself. The Arrow route sends it in ``X-Curio-Crs``, and the JSON route
and a JavaScript node's input as the FeatureCollection's ``crs``.
"""
from __future__ import annotations

import json

import geopandas as gpd
import pyarrow as pa
import pytest

from utk_curio.sandbox.app import app
from utk_curio.sandbox.app.api import ARROW_IPC_MIME
from utk_curio.sandbox.util import parsers

from .test_isolation_staging import _run_and_persist

# ``workspace`` and ``scratch`` are the suite's fixtures (conftest.py).

#: Illinois State Plane, East, as a shapefile's .prj writes it.
ESRI_WKT = (
    'PROJCS["NAD_1983_StatePlane_Illinois_East_FIPS_1201_Feet",GEOGCS["GCS_North_American_1983",'
    'DATUM["D_North_American_1983",SPHEROID["GRS_1980",6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],'
    'UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",984250.0],'
    'PARAMETER["False_Northing",0.0],PARAMETER["Central_Meridian",-88.33333333333333],'
    'PARAMETER["Scale_Factor",0.999975],PARAMETER["Latitude_Of_Origin",36.66666666666666],'
    'UNIT["Foot_US",0.3048006096012192]]'
)

#: The heights a .prj holds beside a system when its shapes have them.
ESRI_HEIGHTS = (
    'VERTCS["NAVD_1988",VDATUM["North_American_Vertical_Datum_1988"],PARAMETER["Vertical_Shift",0.0],'
    'PARAMETER["Direction",1.0],UNIT["Meter",1.0]]'
)

#: A city's own grid, State Plane moved to another meridian, which no
#: authority has a code for.
CITY_GRID = ESRI_WKT.replace("NAD_1983_StatePlane_Illinois_East_FIPS_1201_Feet", "City grid").replace(
    "-88.33333333333333", "-87.65",
)

#: Each system as node code gives it to ``to_crs``, with the name it is stored under.
SYSTEMS = {
    "degrees": ("EPSG:4326", "EPSG:4326"),
    "degrees-by-ogcs-name": ("OGC:CRS84", "OGC:CRS84"),
    "utm-by-its-code": ("EPSG:26916", "EPSG:26916"),
    "utm-as-a-proj-text": ("+proj=utm +zone=16 +datum=WGS84 +units=m", "EPSG:32616"),
    "utm-in-nad83-as-a-proj-text": ("+proj=utm +zone=16 +datum=NAD83 +units=m", "EPSG:26916"),
    "state-plane-as-esris-wkt": (ESRI_WKT, "EPSG:3435"),
    "us-albers-by-esris-code": ("ESRI:102003", "ESRI:102003"),
    "a-weather-models-sphere": (
        "+proj=lcc +lat_1=38.5 +lat_2=38.5 +lat_0=38.5 +lon_0=-97.5 +a=6371229 +b=6371229 +units=m", "unknown",
    ),
    "a-citys-own-grid": (CITY_GRID, "City grid"),
    "utm-in-3d": ("+proj=utm +zone=16 +datum=NAD83 +units=m +vunits=m", "EPSG:26916"),
    "utm-with-heights-beside": ("EPSG:26916+5703", "EPSG:26916"),
    "world-mercator-with-heights-beside": ("EPSG:3395+5773", "EPSG:3395"),
    "esris-wkt-with-heights-beside": (f"{ESRI_WKT},{ESRI_HEIGHTS}", "EPSG:3435"),
    "a-datum-shift-of-zeros": ("+proj=utm +zone=16 +ellps=WGS84 +towgs84=0,0,0,0,0,0,0 +units=m", "EPSG:32616"),
    "another-datum-shift": ("+proj=utm +zone=16 +ellps=clrk66 +towgs84=-8,160,176 +units=m", "unknown"),
    "a-datum-shift-by-a-grid": ("+proj=utm +zone=16 +ellps=clrk66 +nadgrids=@null +units=m", "unknown"),
    "a-sphere-in-degrees": ("+proj=longlat +a=6371229 +b=6371229", None),
    "none": (None, None),
}


def _stops(system):
    """A table of one stop, in *system*."""
    stops = gpd.GeoDataFrame({"n": [1]}, geometry=gpd.points_from_xy([-87.6], [41.8]), crs="EPSG:4326")
    return stops.to_crs(system) if system else stops.set_crs(None, allow_override=True)


def _geojson_crs(name):
    """The ``crs`` member a FeatureCollection names the system stored as *name* by."""
    if name is None:
        return None
    authority, _, code = name.partition(":")
    properties = {"name": f"urn:ogc:def:crs:{authority}::{code}"} if code else {"name": name, "projected": True}
    return {"type": "name", "properties": properties}


def _over_arrow(art_id):
    """The Arrow route's answer for the stored table *art_id*, and the name
    of a coordinate system in its header."""
    arrow = app.test_client().get("/get", query_string={"fileName": art_id}, headers={
        "Accept": ARROW_IPC_MIME, "X-Curio-Accept-Geometry": "wkb",
    })
    assert arrow.status_code == 200, arrow.get_data(as_text=True)
    return arrow, json.loads(arrow.headers.get("X-Curio-Crs", "null"))


def _sent(art_id):
    """What names the coordinate system of the stored table *art_id* in each
    route's answer: the Arrow route's header, and the JSON route's ``crs``."""
    _, named = _over_arrow(art_id)
    page = app.test_client().get("/get", query_string={"fileName": art_id})
    assert page.status_code == 200, page.get_data(as_text=True)
    return named, page.get_json()["data"].get("crs")


@pytest.mark.parametrize("isolated", [False, True], ids=["in-place", "isolated"])
@pytest.mark.parametrize("system, name", list(SYSTEMS.values()), ids=list(SYSTEMS))
def test_a_table_is_stored_with_its_systems_name_and_both_routes_send_it(workspace, scratch, system, name, isolated):
    if isolated:
        art_id = _run_and_persist(
            "    stops = gpd.GeoDataFrame({'n': [1]}, geometry=gpd.points_from_xy([-87.6], [41.8]), crs='EPSG:4326')\n"
            f"    system = {system!r}\n"
            "    return stops.to_crs(system) if system else stops.set_crs(None, allow_override=True)\n",
            scratch,
        )
    else:
        art_id = parsers.save_to_duckdb(_stops(system))

    assert _sent(art_id) == (name, _geojson_crs(name))


@pytest.mark.parametrize("system, name", list(SYSTEMS.values()), ids=list(SYSTEMS))
def test_a_javascript_node_gets_the_same_name(system, name):
    """But for degrees, EPSG:4326, which a FeatureCollection with no ``crs`` is in."""
    from utk_curio.sandbox.util.js_inputs import to_js_value

    named = None if name == "EPSG:4326" else _geojson_crs(name)
    assert to_js_value(_stops(system)).get("crs", "none written") == (named or "none written")


@pytest.mark.parametrize("system, name", list(SYSTEMS.values()), ids=list(SYSTEMS))
def test_a_table_saved_into_the_shared_data_folder_keeps_the_same_name(workspace, system, name):
    from utk_curio.sandbox.util import codec

    saved = parsers._shared_data_dir() / parsers.save_dataset_parquet(_stops(system), "geodataframe")

    sidecar = saved.with_name(saved.name + codec.PARQUET_DECODE_SIDECAR_SUFFIX)
    kept = sidecar.read_text(encoding="utf-8") if sidecar.is_file() else None
    assert codec.stored_crs_name(kept) == name


def test_a_hundred_tables_in_two_systems_are_stored_with_one_search_for_each(workspace, monkeypatch):
    """PROJ can search its database for seconds for a system's code. Both
    systems here call themselves "unknown", and no other check stores one."""
    from pyproj import CRS

    a_grid = "+proj=tmerc +lat_0=41.5 +lon_0=-87.7 +x_0=1000 +ellps=GRS80 +units=m"
    utm = "+proj=utm +zone=15 +datum=NAD83 +units=m"
    tables = [_stops(system) for system in (a_grid, utm) * 50]
    searches = []

    def counted(search):
        real = getattr(CRS, search)

        def asked(crs, *args, **kwargs):
            searches.append(search)
            return real(crs, *args, **kwargs)

        return asked

    for search in ("to_epsg", "to_authority"):
        monkeypatch.setattr(CRS, search, counted(search))

    art_id = parsers.save_to_duckdb(tables)

    # The grid has no code, so it is looked for among every authority's too.
    assert searches == ["to_epsg", "to_authority", "to_epsg"]
    page = app.test_client().get("/get", query_string={"fileName": art_id}).get_json()
    named = [table["data"]["crs"] for table in page["data"]]
    assert named == [_geojson_crs("unknown"), _geojson_crs("EPSG:26915")] * 50


#: What node code returns of two geo tables, ``roads`` and ``parks``, with no
#: shapes in its geometry column or no such column, and the columns it holds.
WITHOUT_SHAPES = {
    "a-merge-of-two-geo-tables": (
        "roads.merge(parks, on='id')", ["id", "lanes", "geometry_x", "trees", "geometry_y"],
    ),
    "geometry-made-text": ("roads.assign(geometry=roads.geometry.to_wkt())", ["id", "lanes", "geometry"]),
    "a-renamed-geometry-column": ("roads.rename(columns={'geometry': 'shape'})", ["id", "lanes", "shape"]),
    "a-column-named-crs-beside": (
        "roads.assign(geometry=roads.geometry.to_wkt(), crs='local')", ["id", "lanes", "geometry", "crs"],
    ),
}


@pytest.mark.parametrize("isolated", [False, True], ids=["in-place", "isolated"])
@pytest.mark.parametrize("returned, columns", list(WITHOUT_SHAPES.values()), ids=list(WITHOUT_SHAPES))
def test_a_table_whose_geometry_is_gone_or_holds_no_shapes_is_stored_with_no_name(
    workspace, scratch, returned, columns, isolated,
):
    """geopandas raises when asked for the system of such a table. Its node
    ends as any other does, and the Arrow route sends its rows."""
    from utk_curio.sandbox.app.worker import execute_code

    code = (
        "    import geopandas as gpd\n"
        "    points = gpd.points_from_xy([447000, 448000], [4636000, 4637000])\n"
        "    roads = gpd.GeoDataFrame({'id': [1, 2], 'lanes': [2, 4]}, geometry=points, crs='EPSG:26916')\n"
        "    parks = gpd.GeoDataFrame({'id': [1, 2], 'trees': [5, 6]}, geometry=points, crs='EPSG:26916')\n"
        f"    return {returned}\n"
    )
    if isolated:
        art_id = _run_and_persist(code, scratch)
    else:
        result = execute_code(code, "", "PYTHON_COMPUTATION", "", save_dataset=False)
        art_id = result["output"]["path"]
        assert art_id, result["stderr"]

    arrow, named = _over_arrow(art_id)
    rows = pa.ipc.open_stream(arrow.get_data()).read_all()
    assert (named, rows.column_names, rows.column("lanes").to_pylist()) == (None, columns, [2, 4])


def test_a_table_whose_geometry_column_is_gone_is_saved_into_the_shared_data_folder(workspace):
    saved = parsers.save_dataset_parquet(_stops("EPSG:26916").rename(columns={"geometry": "shape"}), "geodataframe")

    assert saved and (parsers._shared_data_dir() / saved).is_file()


def test_a_crs_in_the_tables_own_metadata_names_nothing(workspace):
    """A table's own metadata can hold a ``crs``: it stays the user's, beside
    the name the table is stored with, and so does that of a table stored
    before tables kept a name, whose row holds its metadata alone."""
    from utk_curio.sandbox.util.db import get_connection

    table = _stops("EPSG:26916")
    table.__dict__["metadata"] = {"name": "stops", "crs": "EPSG:3857"}
    art_id = parsers.save_to_duckdb(table)

    assert _sent(art_id)[0] == "EPSG:26916"
    assert parsers.load_from_duckdb(art_id).__dict__["metadata"] == {"name": "stops", "crs": "EPSG:3857"}

    older = json.dumps({"name": "stops", "crs": "EPSG:3857"})
    get_connection().execute("UPDATE artifacts SET value_json = ? WHERE id = ?", [older, art_id])

    assert _sent(art_id) == (None, _geojson_crs("EPSG:26916"))
    assert parsers.load_from_duckdb(art_id).__dict__["metadata"] == {"name": "stops", "crs": "EPSG:3857"}


@pytest.mark.parametrize("said, kept", [
    ("Loop" * 60, "Loop" * 30),
    ("  EPSG:26916\n", "EPSG:26916"),
    (["EPSG:26916"], None),
    ("", None),
], ids=["a-long-name", "spaces", "a-list", "no-text"])
def test_the_name_a_runs_record_says_is_kept_as_short_text(workspace, scratch, said, kept):
    """An isolated run says its table's name in its record, which the store
    takes as text of at most 120 characters, and as nothing when it is no text."""
    from utk_curio.sandbox.util import staging

    _stops("EPSG:26916").to_parquet(scratch / "out.parquet")
    art_id = staging.persist_output({
        "kind": "geodataframe", "file": "out.parquet", "path": str(scratch / "out.parquet"),
        "meta": {"encoded_object_columns": [], "crs": said},
    })

    assert _sent(art_id)[0] == kept
