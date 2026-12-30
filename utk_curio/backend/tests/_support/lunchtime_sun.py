"""Example 54, where it is sunny at lunchtime: its Python nodes run as the
sandbox runs them, and the minutes of sun at its benches and along its streets
worked out by exact rays, apart from the pictures that Measure Shade takes.

A place is in shade when a building stands on its way to the sun. The way rises
by the tangent of the sun's elevation, so it is between a piece's base and its
top only between two distances from the place, and the piece is in the way when
its footprint reaches that stretch.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import textwrap
from functools import lru_cache
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[4]
EXAMPLE = REPO / "docs" / "examples" / "54-lunchtime-sun.json"
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
NODES = {node["id"]: node for node in FLOW["nodes"]}
#: The module each package of its Python nodes gives their code.
MODULES = {"curio.shade": "sun_steps", "curio.openstreetmap": "openstreetmap_buildings"}


def told() -> dict[str, dict]:
    """The table that the walkthrough opens with, by day: how many benches are
    in the sun all three hours and at least half of them, the sunniest street
    with its minutes, and the building that shades the park most with its part."""
    lines = EXAMPLE.with_suffix(".md").read_text(encoding="utf-8").splitlines()
    top = next(at for at, line in enumerate(lines) if line.startswith("| 11 AM to 2 PM |"))
    days, always, half, street, building = ([cell.strip() for cell in lines[at].strip("|").split("|")][1:] for at in (top, *range(top + 2, top + 6)))
    out = {}
    for at, day in enumerate(days):
        sunniest, minutes = street[at].rsplit(", ", 1)
        most, part = building[at].rsplit(", ", 1)
        out[day] = {"always": int(always[at].split()[0]), "half": int(half[at]), "street": sunniest, "minutes": int(minutes),
                    "building": most, "part": int(part.rstrip("%")) / 100}
    return out


TOLD = told()


def feeds(node_id: str) -> list[str]:
    """What each circle of a node brings, from the top."""
    return [edge["source"] for edge in FLOW["edges"] if edge["target"] == node_id and edge.get("type") != "Interaction"]


@contextlib.contextmanager
def _as_the_sandbox(node_type: str):
    """While open, the relative paths of node code read the shipped files, and
    its package's module can be imported, staged as for a run."""
    from utk_curio.sandbox.util.package_modules import importable
    from utk_curio.sandbox.util.staging import stage_package_modules

    before = os.getcwd()
    os.chdir(REPO)
    try:
        package = node_type.partition("/")[0]
        if package not in MODULES:
            yield
            return
        with tempfile.TemporaryDirectory() as run_folder:
            staged = stage_package_modules({"root": str(REPO / "packages" / f"{package}@1" / "sources"), "names": [MODULES[package]]}, run_folder)
            with importable(str(Path(run_folder) / staged["root"]), staged["names"]):
                yield
    finally:
        os.chdir(before)


def run(node_id: str, *inputs, **values):
    """What a Python node returns for *inputs*, its widgets set to *values*."""
    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.input_names import call_as_node

    node = NODES[node_id]
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else dict(widget) for widget in node["metadata"].get("widgets", [])]
    slots = list(range(len(inputs)))
    code = resolve_code_references(node["content"], widgets, "python", slots)
    value = None if not inputs else inputs[0] if len(inputs) == 1 else list(inputs)
    with _as_the_sandbox(node["type"]):
        return call_as_node(textwrap.indent(code, "    "), {}, value, slots)


@lru_cache(maxsize=None)
def made(node_id: str, **values):
    """What a node returns in the dataflow, from what the nodes before it return."""
    return run(node_id, *(made(source) for source in feeds(node_id)), **values)


# ---------------------------------------------------------------------------
# Exact rays
# ---------------------------------------------------------------------------

def city_of(buildings, place) -> tuple:
    """*buildings* in the meters of *place*'s zone: their footprints, bases and
    tops, and how far the zone's north is turned from the true one there. A
    piece with no height stands 6 m above its base, as on an Autark map."""
    import shapely
    from pyproj import Proj

    zone, middle = place.estimate_utm_crs(), place.to_crs(4326).union_all().centroid
    shapes = buildings.to_crs(zone).geometry.values
    base = np.nan_to_num(buildings["min_height"].to_numpy(float))
    top = buildings["height"].to_numpy(float)
    top = np.where(np.isnan(top), base + 6, top)
    return zone, Proj(zone).get_factors(middle.x, middle.y).meridian_convergence, shapely.STRtree(shapes), np.asarray(shapes), base, top


@lru_cache(maxsize=None)
def _city():
    return city_of(made("city-buildings"), made("the-park"))


def minutes_in_the_sun(places: np.ndarray, suns: list[dict], city: tuple | None = None) -> np.ndarray:
    """The minutes of each step that each of *places*, x and y on the ground,
    is in the sun: a row for each place and a column for each step. *city* is
    :func:`city_of`'s, this example's unless given."""
    import shapely

    _zone, turned, footprints, shapes, base, top = city or _city()
    out = np.zeros((len(places), len(suns)))
    for column, sun in enumerate(suns):
        way = np.radians(sun["azimuth"] - turned)
        toward, across = np.array([np.sin(way), np.cos(way)]), 1 / np.tan(np.radians(sun["elevation"]))
        # Every piece the way could meet below the tallest roof, then the stretch where the way is between its base and its top.
        ways = shapely.linestrings(np.stack([places, places + top.max() * across * toward], axis=1))
        place, piece = footprints.query(ways, predicate="intersects")
        stretch = [places[place] + (edge[piece] * across)[:, None] * toward for edge in (base, top)]
        hit = shapely.intersects(shapely.linestrings(np.stack(stretch, axis=1)), shapes[piece])
        out[:, column] = sun["minutes"]
        out[np.unique(place[hit]), column] = 0
    return out


def steps(period: str) -> list[dict]:
    """The sun's steps on *period*, a choice of **Days**."""
    return made("day-and-hours", period=period).drop(columns="geometry").to_dict("records")


def benches_by_hand(period: str) -> dict[str, list[float]]:
    """Each bench's minutes in the sun at each step."""
    benches = made("park-benches").to_crs(_city()[0])
    places = np.stack([benches.geometry.x, benches.geometry.y], axis=1)
    return dict(zip(benches["bench"], minutes_in_the_sun(places, steps(period)).tolist()))


def streets_by_hand(period: str, spacing: float = 4) -> dict[str, float]:
    """Each street's minutes in the sun, on average along its lines, asked at
    the middle of equal pieces of each, none longer than *spacing* meters."""
    import shapely

    streets = made("nearby-streets").to_crs(_city()[0])
    out = {}
    for street, shape in zip(streets["street"], streets.geometry):
        places, lengths = [], []
        for line in shapely.get_parts(shape):
            pieces = int(np.ceil(line.length / spacing))
            places += [line.interpolate((at + 0.5) / pieces, normalized=True).coords[0] for at in range(pieces)]
            lengths += [line.length / pieces] * pieces
        minutes = minutes_in_the_sun(np.array(places), steps(period)).sum(axis=1)
        out[street] = float(np.average(minutes, weights=lengths))
    return out
