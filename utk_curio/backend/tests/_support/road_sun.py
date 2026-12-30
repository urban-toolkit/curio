"""The minutes of sun of examples 06, 07 and 38 and the share of sky of example 35,
worked out from the examples' own data by exact geometry, apart from the
pictures that Measure Shade and Autark's render pass take on a graphics card.

- **Sun.** A wall between a building's base and its top shades, at each step of
  the sun, the strip of ground that it covers when it is moved away from the
  sun by the run of the shadow of its base, and then of its top. A place is in
  shade when it lies in the strip of some wall, or in a footprint moved by the
  shadow of its base. That is where a straight line to the sun meets a building.
- **Sky.** From the middle of a street, a line of sight for each pixel of the
  pass's frames meets a building when it passes over its footprint between its
  base and its top.

The numbers below are what this gives. ``test_road_sun.py`` works them out again
on every run, on the CPU, and the browser tests hold the graphics card to them.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[4]
EXAMPLES = REPO / "docs" / "examples"
LOOP = "07-autark-gpu-shader.json"
BACK_BAY = "06-back-bay-road-sunlight.json"
WALL_STREET = "35-autark-sky-seen-from-the-street.json"
TWO_AREAS = "38-autark-solstice-sun-two-cities.json"

#: Minutes of sun a road, on average, between 7 AM and 8 PM on the June
#: solstice: the Loop's, and Back Bay's in each of its scenarios.
LOOP_SUN = 374.47
BACK_BAY_SUN = {"Baseline": 399.57, "Twice as tall": 318.05, "Two towers removed": 407.70}
#: What example 38, which measures both areas as they are, says of them, by the
#: ids of its maps: each one's mean, and the share of its roads that spend an
#: hour or more of the 13 in shade. Back Bay's roads get that many minutes more.
AREAS_SUN = {"back_bay": BACK_BAY_SUN["Baseline"], "loop": LOOP_SUN}
AREAS_IN_SHADE = {"back_bay": 0.880, "loop": 0.931}
BACK_BAY_LEADS_BY = 25.10
#: The share of sky a street around Wall Street sees, on average.
WALL_STREET_SKY = 0.391
#: How near a graphics card has to come: minutes a road, and shares of sky.
NEAR_MINUTES, NEAR_SKY = 1.0, 0.005

#: A level's height, and a building's above its base when OpenStreetMap gives
#: it none, in meters (the page's ``utils/buildingHeight.ts``).
LEVEL, NO_HEIGHT = 3.4, 6.0


def dataflow(example: str) -> dict:
    return json.loads((EXAMPLES / example).read_text(encoding="utf-8"))["dataflow"]


def node_of(example: str, node_id: str) -> dict:
    (node,) = [node for node in dataflow(example)["nodes"] if node["id"] == node_id]
    return node


def widgets_of(node: dict) -> dict:
    return {widget["name"]: widget.get("value", widget["default"]) for widget in node["metadata"]["widgets"]}


def layers_on_the_server(example: str, loader: str, home: Path) -> list:
    """The layers *example*'s Autark node *loader* hands on, as a run on the
    server makes them: its document compiled by the browser's own compiler
    (``compile_data_spec``) and run in the sandbox with autk-db
    (``execute_js_code``), the extract served from disk by a ``fetch`` that
    refuses every other request, at an address nothing answers at. *home* is a
    folder of the test's own."""
    import pytest

    from utk_curio.cli import dependencies
    from utk_curio.common.autk_data_compiler import compile_data_spec
    from utk_curio.sandbox.app.worker import _worker_init, execute_js_code
    from utk_curio.sandbox.tests.test_autk_server_data_load import _FETCH_FROM_DISK, AUTK_DB_VERSION
    from utk_curio.sandbox.util.db import init_db, release_connection
    from utk_curio.sandbox.util.node_runtime import node_modules_dir
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    installed = json.loads(
        (node_modules_dir() / "@urban-toolkit" / "autk-db" / "package.json").read_text(encoding="utf-8")
    )["version"]
    assert installed == AUTK_DB_VERSION, f"these layers are autk-db {AUTK_DB_VERSION}'s; the sandbox has {installed}"
    content = node_of(example, loader)["content"]
    (extract,) = [source["pbfFileUrl"] for source in json.loads(content)["data"] if source["type"] == "osm"]
    code = compile_data_spec(content)
    serve = _FETCH_FROM_DISK.replace("EXTRACT", json.dumps(extract)).replace("ROOT", json.dumps(str(REPO)))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", str(home))
        patch.setattr(Path, "home", lambda: home)
        patch.setenv("FLASK_BACKEND_HOST", "curio-backend.invalid")
        patch.setenv("FLASK_BACKEND_PORT", "1")
        patch.setenv("CURIO_LAUNCH_CWD", str(home))
        patch.setenv("CURIO_SHARED_DATA", str(home / "data"))
        release_connection()
        init_db()
        try:
            dependencies.seed_duckdb_extensions()
            _worker_init()
            result = execute_js_code(serve + code, "", "AUTK_GRAMMAR", "", launch_dir=str(REPO), session_id=None)
            assert result["output"]["path"], result["stderr"]
            assert result["output"]["dataType"] == "list", result["output"]
            assert f"[served] {extract}" in result["stdout"], result["stdout"]
            return load_from_duckdb(result["output"]["path"], session_id=None)
        finally:
            release_connection()


def frames(layers: list) -> list:
    """*layers* as a Python node below their loader reads them."""
    from utk_curio.sandbox.util.input_layers import curio_layer

    return [curio_layer(layers, layer["name"]) for layer in layers]


def run_node(example: str, node_id: str, given, module: str | None = None):
    """What a Python node of *example* returns for *given*, run as the sandbox
    runs it. *module* is the one its package gives its code to import."""
    import contextlib
    import tempfile

    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.input_names import call_as_node
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    node = node_of(example, node_id)
    code = resolve_code_references(node["content"], node["metadata"].get("widgets") or [], "python", [0])
    with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as ends:
        if module is not None:
            package = node["type"].partition("/")[0]
            staged = stage_package_modules({"root": str(REPO / "packages" / f"{package}@1" / "sources"), "names": [module]}, folder)
            ends.enter_context(importable(str(Path(folder) / staged["root"]), staged["names"]))
        return call_as_node(textwrap.indent(code, "    "), {"curio_edit_features": edit_features}, given, [0])


# ---------------------------------------------------------------------------
# Exact geometry
# ---------------------------------------------------------------------------

def _number(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if np.isfinite(number) and number > 0 else 0.0


def prisms(buildings, zone, factor: float = 1.0) -> tuple:
    """The footprints of *buildings* in *zone*'s meters, one polygon each, with
    their bases and their tops, *factor* times as tall as they are. A part's
    height is that a map draws it at: its own, else its levels', else 6 m above
    its base."""
    import shapely

    def tag(name):
        return np.array([_number(value) for value in buildings[name]]) if name in buildings else np.zeros(len(buildings))

    def first(*held):
        out = np.zeros(len(buildings))
        for values in held:
            out = np.where(out > 0, out, values)
        return out

    base = first(tag("min_height"), LEVEL * tag("min_level"), LEVEL * tag("building:min_level"))
    top = first(tag("height"), tag("building:height"), LEVEL * tag("levels"), LEVEL * tag("building:levels"))
    top = base + np.where(top > base, top - base, NO_HEIGHT) * factor
    shapes, part = shapely.get_parts(np.asarray(buildings.to_crs(zone).geometry.values), return_index=True)
    return shapes, base[part], top[part]


def minutes_in_the_sun(places: np.ndarray, city: tuple, suns: list[dict], turned: float) -> np.ndarray:
    """The minutes that each of *places*, x and y on the ground, is in the sun
    over *suns*, Sun Steps' rows. *city* is :func:`prisms`', and *turned* how
    many degrees the north of its zone is turned from the true one."""
    import shapely

    shapes, base, top = city
    rings, part = shapely.get_rings(shapes, return_index=True)
    corners, ring = shapely.get_coordinates(rings, return_index=True)
    joined = ring[1:] == ring[:-1]
    walls, of = np.stack([corners[:-1][joined], corners[1:][joined]], axis=1), part[ring[:-1][joined]]
    raised = np.flatnonzero(base > 0)
    under = shapely.STRtree(shapes[base == 0]).query(shapely.points(places), predicate="intersects")[0]
    minutes = np.zeros(len(places))
    for sun in suns:
        way, run = np.radians(sun["azimuth"] - turned), 1 / np.tan(np.radians(sun["elevation"]))
        toward = np.array([np.sin(way), np.cos(way)])
        # Turned so that the sun stands straight up the page, each strip fits its box.
        turn = np.array([[np.cos(way), -np.sin(way)], toward])
        ends = walls @ turn.T
        strips = np.concatenate([ends, ends[:, ::-1]], axis=1)
        strips[:, :2, 1] -= (base[of] * run)[:, None]
        strips[:, 2:, 1] -= (top[of] * run)[:, None]
        dark = np.zeros(len(places), bool)
        dark[under] = True
        dark[shapely.STRtree(shapely.points(places @ turn.T)).query(shapely.polygons(strips), predicate="intersects")[1]] = True
        for one in raised:
            dark |= shapely.intersects_xy(shapes[one], *(places + base[one] * run * toward).T)
        minutes += sun["minutes"] * ~dark
    return minutes


def road_minutes(roads, buildings, steps, spacing: float, factor: float = 1.0) -> np.ndarray:
    """Each road's minutes in the sun over *steps*, on average along it, asked at
    the middle of equal pieces, none longer than *spacing* meters. A road that
    is no line has none (NaN)."""
    import shapely
    from pyproj import Proj

    zone, middle = roads.estimate_utm_crs(), steps.to_crs(4326).geometry.iloc[0]
    places, owner, lengths = [], [], []
    for road, shape in enumerate(roads.to_crs(zone).geometry):
        for line in shapely.get_parts(shape):
            pieces = int(np.ceil(line.length / spacing))
            if pieces:
                places.append(shapely.get_coordinates(shapely.line_interpolate_point(line, (np.arange(pieces) + 0.5) / pieces, normalized=True)))
                owner += [road] * pieces
                lengths += [line.length / pieces] * pieces
    turned = Proj(zone).get_factors(middle.x, middle.y).meridian_convergence
    minutes = minutes_in_the_sun(np.concatenate(places), prisms(buildings, zone, factor), steps.drop(columns="geometry").to_dict("records"), turned)
    measured = np.bincount(owner, lengths, len(roads))
    return np.divide(np.bincount(owner, minutes * lengths, len(roads)), measured, out=np.full(len(roads), np.nan), where=measured > 0)


def sky_shares(places: np.ndarray, city: tuple, side: int, directions: int = 4, pitch: float = 45, fov: float = 90) -> np.ndarray:
    """The share of sky in the square frames that a render pass takes from each
    of *places*, on the ground: *directions* of them around it, from north, each
    looking *pitch* degrees up, with a view of *fov* degrees. A line of sight is
    followed for each of *side* by *side* pixels."""
    import shapely

    shapes, base, top = city
    tree, (west, south, east, north) = shapely.STRtree(shapes), shapely.total_bounds(np.append(shapes, shapely.points(places)))
    far = np.hypot(east - west, north - south)
    pixel = np.tan(np.radians(fov / 2)) * ((np.arange(side) + 0.5) / side * 2 - 1)
    right, up = (axis.ravel() for axis in np.meshgrid(pixel, pixel))
    tilt = np.radians(pitch)
    ahead, rise = np.cos(tilt) - up * np.sin(tilt), np.sin(tilt) + up * np.cos(tilt)
    covered = np.zeros(len(places))
    for turn in np.radians(np.arange(directions) * 360 / directions):
        flat = np.stack([ahead * np.sin(turn) + right * np.cos(turn), ahead * np.cos(turn) - right * np.sin(turn)], axis=1)
        length = np.hypot(*flat.T)
        toward, slope = np.tile(flat / length[:, None], (len(places), 1)), np.tile(np.maximum(rise / length, 1e-9), len(places))
        place = np.repeat(np.arange(len(places)), side * side)

        def reached(heights, of=slice(None)):
            return places[place[of]] + np.minimum(heights / slope[of], far)[:, None] * toward[of]

        sight, building = tree.query(shapely.linestrings(np.stack([places[place], reached(top.max())], axis=1)), predicate="intersects")
        stretch = np.stack([reached(base[building], sight), reached(top[building], sight)], axis=1)
        met = np.unique(sight[shapely.intersects(shapely.linestrings(stretch), shapes[building])])
        covered += np.bincount(place[met], minlength=len(places)) / side**2 / directions
    return 1 - covered
