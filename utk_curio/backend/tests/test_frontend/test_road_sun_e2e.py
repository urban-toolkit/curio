"""Playwright E2E: what a graphics card measures in examples 07 and 35, beside exact geometry.

- Example 07 gives each road of the Chicago Loop its minutes of sun with the
  Shade package's nodes. On average they are the minutes that straight lines to
  the sun give, worked out on the CPU from the example's own layers
  (``_support/road_sun.py``, ``test_road_sun.py``). A brush on its histogram
  lights the roads it covers on the map, and no other.
- Example 35 gives each street around Wall Street its share of sky, and on
  average it is what lines of sight give. Then its own three nodes run on a
  made-up block, whose answer is known: a wall 100 m high and 100 m away hides
  the sky up to 45 degrees. A block measured in World Mercator, whose unit is
  shorter than a meter on the ground there, would have the wall farther away
  than it is high, and show more sky.

Example 06 is held to exact geometry by ``test_example06_scenarios_e2e.py``. The
maps and the measuring need WebGPU, so these tests run on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_road_sun_e2e.py -v
"""
from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

import numpy as np
import pytest

from utk_curio.backend.tests._support import road_sun as by

from .test_autark_views_e2e import _drawn_sun, _open_example, _open_spec
from .utils import (
    assert_autark_map_drawn,
    assert_autark_plot_drawn,
    bar_boxes,
    brush_area,
    brush_mismatches,
    drawing_selector,
    frame_nodes,
)
from .walkthroughs import load_example_spec

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

LOOP_MAP, LOOP_PLOT = "sh-map", "sh-plot"
SKY_LOAD, SKY_MEASURE, SKY_MAP = "sky-data", "sky-measure", "sky-map"

#: The minutes of sun of the roads that map *id* lights, or null before it draws them.
_LIT_JS = """async (id) => {
    const state = window.__curio_mapState && await window.__curio_mapState(id);
    return state && state.shade ? state.shade.lit.map((road) => road.sun_minutes) : null;
}"""
#: The share of sky of each street that map *id* draws.
_SKY_JS = """async (id) => {
    const state = await window.__curio_mapState(id);
    const shares = [];
    for (let at = 0; at < ((state && state.street_sky && state.street_sky.drawn) || 0); at++) {
        const street = await window.__curio_mapFeatureAt(id, 'street_sky', at);
        shares.push(((street && street.compute) || street || {}).render?.classes?.sky ?? null);
    }
    return shares;
}"""


def test_example_07_gives_the_loops_roads_the_sun_exact_geometry_gives_and_links_its_views(
    app_frontend: "FrontendPage", current_server: str, page, record_property,
):
    _open_example(page, app_frontend, current_server, by.LOOP, "Sun on the Loop's roads")
    frame_nodes(page, [LOOP_MAP, LOOP_PLOT])
    assert_autark_map_drawn(page, LOOP_MAP, timeout=120000, attach_as="the Loop's roads by their minutes of sun")
    assert_autark_plot_drawn(page, LOOP_PLOT, timeout=120000)
    minutes = _drawn_sun(page, LOOP_MAP, "shade", 0, "example 07's map", column="sun_minutes")
    mean = sum(minutes) / len(minutes)
    record_property("loop_roads", len(minutes))
    record_property("loop_mean_sun_minutes", round(mean, 2))
    assert abs(mean - by.LOOP_SUN) <= by.NEAR_MINUTES, (
        f"the Loop's roads get {mean:.2f} minutes of sun on average, where exact geometry gives {by.LOOP_SUN}"
    )

    # The last bar holds the roads with 720 to 780 minutes.
    plot = drawing_selector(page, LOOP_PLOT)
    area, bars = brush_area(page, plot), bar_boxes(page, plot)
    assert area and len(bars) == 13, f"the histogram has {len(bars)} bars, not 13"
    y = area["y"] + area["height"] / 2
    page.mouse.move(bars[-1]["left"] + 1, y)
    page.mouse.down()
    page.mouse.move(area["x"] + area["width"] - 2, y, steps=12)
    page.mouse.up()
    assert brush_mismatches(page, plot) == [], "the brush does not light the bar it covers, alone"
    sunny = sorted(value for value in minutes if value >= 720)
    assert len(sunny) > 20, f"{len(sunny)} roads get 12 hours of sun"
    deadline, lit = time.monotonic() + 30, None
    while time.monotonic() < deadline:
        lit = page.evaluate(_LIT_JS, LOOP_MAP)
        if lit is not None and sorted(lit) == sunny:
            break
        page.wait_for_timeout(250)
    assert lit is not None and sorted(lit) == sunny, (
        f"the brush over the {len(sunny)} roads with 720 minutes of sun or more lights {len(lit or [])} roads on the map, "
        f"with {min(lit or [0]):.0f} to {max(lit or [0]):.0f} minutes"
    )


def _drawn_sky(page) -> list[float]:
    assert_autark_map_drawn(page, SKY_MAP, timeout=120000, attach_as="the streets by the share of sky they see")
    shares = page.evaluate(_SKY_JS, SKY_MAP)
    assert shares and all(isinstance(share, (int, float)) for share in shares), f"the map's streets hold the shares {shares[:10]}"
    return shares


def test_example_35_gives_the_streets_the_sky_exact_geometry_gives(
    app_frontend: "FrontendPage", current_server: str, page, record_property,
):
    _open_example(page, app_frontend, current_server, by.WALL_STREET, "Sky around Wall Street")
    frame_nodes(page, [SKY_MAP])
    shares = _drawn_sky(page)
    mean = sum(shares) / len(shares)
    record_property("wall_street_streets", len(shares))
    record_property("wall_street_mean_sky", round(mean, 4))
    assert abs(mean - by.WALL_STREET_SKY) <= by.NEAR_SKY, (
        f"the streets around Wall Street see {mean:.4f} of the sky on average, where exact geometry gives {by.WALL_STREET_SKY}"
    )


#: A corner near Wall Street, in the meters of its zone of UTM, and the wall north of it.
X, Y = 583500.0, 4506300.0
HIGH, AWAY, LONG = 100.0, 100.0, 300.0


def _box(west: float, south: float, east: float, north: float, **properties) -> dict:
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {"type": "Feature", "properties": properties, "geometry": {"type": "Polygon", "coordinates": [ring]}}


def _on_a_made_up_block() -> dict:
    """Example 35 as it ships, but for what its loader loads: in the place of
    the extract, a street 4 m long and a wall north of its middle, under the
    names the extract's tables have."""
    spec = load_example_spec(by.WALL_STREET)
    (loader,) = [node for node in spec["dataflow"]["nodes"] if node["id"] == SKY_LOAD]
    document = json.loads(loader["content"])
    (extract,) = document["data"]
    (workspace,) = document["workspaces"]

    def source(layer: str, *features: dict) -> dict:
        return {"type": "geojson", "outputTableName": f"{extract['outputTableName']}_{layer}", "layerType": layer,
                "coordinateFormat": workspace["coordinateFormat"],
                "geojsonObject": {"type": "FeatureCollection", "features": list(features)}}

    street = {"type": "Feature", "properties": {"name": "street"},
              "geometry": {"type": "LineString", "coordinates": [[X - 2, Y], [X + 2, Y]]}}
    document["data"] = [
        source("surface", _box(X - 400, Y - 200, X + 400, Y + 400, name="ground")),
        source("roads", street),
        source("buildings", _box(X - LONG / 2, Y + AWAY, X + LONG / 2, Y + AWAY + 20, name="wall", height=HIGH, building_id=1)),
    ]
    loader["content"] = json.dumps(document, indent=2)
    return spec


def _sky_by_geometry(unit: float = 1.0, directions: int = 4) -> float:
    """The share of sky the pass's frames hold of the block, its ground laid out
    in a unit of *unit* meters, as a map's own system is, and its heights in meters."""
    import shapely

    (sky,) = json.loads(by.node_of(by.WALL_STREET, SKY_MEASURE)["content"])["compute"]
    looks = sky["viewpoints"]["sampling"]
    ground = np.array([-LONG / 2, AWAY, LONG / 2, AWAY + 20]) / unit
    wall = np.array([shapely.box(*ground)]), np.array([0.0]), np.array([HIGH])
    (share,) = by.sky_shares(np.array([[0.0, 0.0]]), wall, sky["tileSize"], directions=min(directions, looks["directions"]), pitch=looks["pitchDeg"])
    return float(share)


def test_a_wall_100_m_high_and_100_m_away_hides_the_sky_up_to_45_degrees(
    app_frontend: "FrontendPage", current_server: str, page, record_property,
):
    """Example 35's own nodes on a made-up block. The frame that faces the wall
    looks 45 degrees up, so a wall that hides the sky up to there covers its
    lower half, and what the frames to its sides see of the wall is worked out
    by lines of sight."""
    assert _sky_by_geometry(directions=1) == 0.5
    exact = _sky_by_geometry()
    # In World Mercator, whose unit is 0.76 of a meter there, the block shows more sky, by far more than is allowed below.
    assert _sky_by_geometry(unit=0.76) - exact > 5 * by.NEAR_SKY

    _open_spec(page, app_frontend, current_server, _on_a_made_up_block(), "A wall north of the street")
    frame_nodes(page, [SKY_MAP])
    (share,) = _drawn_sky(page)
    record_property("sky_beside_the_wall", round(share, 4))
    assert abs(share - exact) <= by.NEAR_SKY, (
        f"the street sees {share:.4f} of the sky beside a wall {HIGH:.0f} m high and {AWAY:.0f} m away, where lines of sight give {exact:.4f}"
    )
