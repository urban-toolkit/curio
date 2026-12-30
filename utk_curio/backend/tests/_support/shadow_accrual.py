"""Example 47, the shade of seven towers on Central Park: its Python nodes run as
the sandbox runs them, and what the towers take from the park worked out by
exact rays, apart from the pictures that Measure Shade takes of the city.

The numbers below are the walkthrough's. ``test_shadow_accrual_example.py`` finds
the walkthrough's words for them and works the park's out again by exact rays,
and ``test_frontend/test_shadow_accrual_e2e.py`` holds a graphics card to them.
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
EXAMPLE = REPO / "docs" / "examples" / "47-central-park-tower-shadows.json"
FLOW = json.loads(EXAMPLE.read_text(encoding="utf-8"))["dataflow"]
NODES = {node["id"]: node for node in FLOW["nodes"]}
#: The module each package of its Python nodes gives their code.
MODULES = {"curio.shade": "sun_steps", "curio.openstreetmap": "openstreetmap_buildings", "curio.building-proposals": "building_proposals"}

PARK, STREETS = "Central Park south of 79th Street", "The rest of the ground"
#: The node that hands on each scenario's buildings, in the order of the circles.
SCENARIOS = {"Without the towers": "without-proposal", "As built": "city-layers", "Half as tall": "half-tower"}
#: The hectares that the towers put in shade for more than 30 and more than 60 minutes a day longer than without them,
#: by the first of the two months, where, and the scenario. A graphics card has to come within NEAR of each.
GAINED = {
    ("2026-11-01", PARK, "As built"): (23.7, 5.9), ("2026-11-01", PARK, "Half as tall"): (4.9, 1.4),
    ("2026-06-01", STREETS, "As built"): (4.8, 2.0), ("2026-06-01", STREETS, "Half as tall"): (3.9, 2.4),
}
NEAR = 0.3
#: Another city: the blocks around Praça da República, one of São Paulo's densest parts, 660 by 660 m of it as OpenStreetMap
#: had them on 2026-12-30 (© OpenStreetMap contributors, ODbL), without the points that stand alone.
SAO_PAULO = Path(__file__).with_name("sao-paulo-republica.osm.pbf")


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


#: Where the nodes of a test write their files, kept as long as the tests run.
_WRITTEN = tempfile.TemporaryDirectory(prefix="shadow-accrual-")


def run(node_id: str, *inputs, **values):
    """What a Python node returns for *inputs*, its widgets set to *values*."""
    from utk_curio.backend.app.execution.workflow_spec import resolve_code_references
    from utk_curio.sandbox.util.feature_edits import edit_features
    from utk_curio.sandbox.util.input_layers import curio_layer
    from utk_curio.sandbox.util.input_names import call_as_node

    node = NODES[node_id]
    widgets = [{**widget, "value": values[widget["name"]]} if widget["name"] in values else dict(widget) for widget in node["metadata"].get("widgets", [])]
    slots = list(range(len(inputs)))
    code = resolve_code_references(node["content"], widgets, "python", slots)
    folder = tempfile.mkdtemp(prefix=f"{node_id}-", dir=_WRITTEN.name)
    names = {"curio_layer": curio_layer, "curio_edit_features": edit_features, "curio_output_file": lambda name: os.path.join(folder, name)}
    value = None if not inputs else inputs[0] if len(inputs) == 1 else list(inputs)
    with _as_the_sandbox(node["type"]):
        return call_as_node(textwrap.indent(code, "    "), names, value, slots)


@lru_cache(maxsize=None)
def made(node_id: str, **values):
    """What a node returns in the dataflow, from what the nodes before it return."""
    return run(node_id, *(made(source) for source in feeds(node_id)), **values)


# ---------------------------------------------------------------------------
# Exact rays
# ---------------------------------------------------------------------------

def added_by_rays(scenario: str, first_day: str, every: int = 10, days: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """The minutes of shade a day that *scenario* adds to the city without the
    towers, over the two months from *first_day*, on the study area's open
    ground: the places asked, x and y, and the minutes at each. They are the
    middles of every *every*-th cell of 4 m each way, on every *days*-th day."""
    import geopandas as gpd
    import shapely

    from utk_curio.backend.tests._support.lunchtime_sun import city_of, minutes_in_the_sun

    (area,) = [layer for layer in made("study-area")["data"] if layer.get("layerName") == "study_area"]
    ground = made("the-area")
    park = gpd.GeoDataFrame.from_features(area["data"]["features"], crs=area["data"]["crs"]["properties"]["name"]).to_crs(ground.crs).union_all()
    west, south, east, north = ground.total_bounds
    side = 4 * every
    xs, ys = np.meshgrid(np.arange(west + 2 + side // 2, east, side), np.arange(south + 2 + side // 2, north, side))
    places = np.stack([xs.ravel(), ys.ravel()], axis=1)
    places = places[shapely.contains_xy(park, *places.T)]
    buildings = {name: made(node) for name, node in SCENARIOS.items() if name in ("Without the towers", scenario)}
    for table in buildings.values():
        standing = table[~(table["min_height"] > 0)].to_crs(ground.crs)
        places = places[~shapely.contains_xy(standing.union_all(), *places.T)]
    steps = made("days-and-hours", first_day=first_day)
    asked = sorted(steps["day"].unique())[::days]
    suns = steps[steps["day"].isin(asked)].drop(columns="geometry").to_dict("records")

    # What the towers add is what they shade and nothing else does. So the rest of the city is asked at each step for the
    # places that a tower shades then, and for no other: a ray under a low sun crosses all of it.
    before = buildings["Without the towers"]
    towers = buildings[scenario][~buildings[scenario]["building_id"].isin(set(before["building_id"]))]
    by_towers = minutes_in_the_sun(places, suns, city_of(towers, ground)) == 0
    rest, added = city_of(before, ground), np.zeros(len(places))
    for step in np.flatnonzero(by_towers.any(axis=0)):
        shaded = np.flatnonzero(by_towers[:, step])
        added[shaded] += minutes_in_the_sun(places[shaded], [suns[step]], rest)[:, 0] / len(asked)
    return places, added


def gained_by_rays(scenario: str, first_day: str, every: int = 10, days: int = 4) -> tuple[float, float]:
    """The hectares there that get more than 30 and more than 60 minutes a day
    of added shade, each place asked standing for the cells around it."""
    _places, added = added_by_rays(scenario, first_day, every, days)
    hectares = (4 * every)**2 / 10_000
    return float((added > 30).sum() * hectares), float((added > 60).sum() * hectares)
