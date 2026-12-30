"""Playwright E2E: what a graphics card measures in examples 07, 35 and 38, beside exact geometry.

- Example 07 gives each road of the Chicago Loop its minutes of sun with the
  Shade package's nodes. On average they are the minutes that straight lines to
  the sun give, worked out on the CPU from the example's own layers
  (``_support/road_sun.py``, ``test_road_sun.py``). A brush on its histogram
  lights the roads it covers on the map, and no other.
- Example 38 measures Back Bay and the Loop the same way, each in a workspace of
  its own, and draws both in one node. Each area's mean, and the 25 minutes that
  Back Bay leads by, are those of exact geometry. Both maps draw a table of one
  name, and still a pick or a brush in one area lights nothing in the other: a
  picked road lights its own bar, and a brushed bar its own roads.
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

import base64
import json
import time
from io import BytesIO
from typing import TYPE_CHECKING

import numpy as np
import pytest

from utk_curio.backend.tests._support import road_sun as by

from .test_autark_views_e2e import _drawn_sun, _open_example, _open_spec
from .test_workflows import _ON_TOP_JS
from .utils import (
    INTERACTION_VIEWPORT,
    assert_autark_map_drawn,
    assert_autark_plot_drawn,
    assert_in_view,
    autark_view_element,
    bar_boxes,
    brush_area,
    brush_mismatches,
    drawing_selector,
    frame_nodes,
    wait_for_bars_lit,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS
from .walkthroughs import load_example_spec

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

LOOP_MAP, LOOP_PLOT = "sh-map", "sh-plot"
#: The node that draws example 38, and its two areas by the ids of their maps, in the order it draws them.
AREAS_NODE, AREAS = "two-cities-sun", ("back_bay", "loop")
SKY_LOAD, SKY_MEASURE, SKY_MAP = "sky-data", "sky-measure", "sky-map"

#: The minutes of sun of the roads that map *view* of node *id* lights, or null before it draws them.
_LIT_JS = """async ([id, view]) => {
    const state = window.__curio_mapState && await window.__curio_mapState(id, view);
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
    lit = _lit(page, LOOP_MAP, 0, sunny)
    assert lit == sunny, (
        f"the brush over the {len(sunny)} roads with 720 minutes of sun or more lights {len(lit or [])} roads on the map, "
        f"with {min(lit or [0]):.0f} to {max(lit or [0]):.0f} minutes"
    )


def _lit(page, node_id: str, view, wanted: list | int) -> list[float] | None:
    """The minutes of sun of the roads that map *view* of *node_id* lights, least
    first, asked until they are *wanted*, or that many, for up to half a minute."""
    deadline = time.monotonic() + 30
    while True:
        lit = page.evaluate(_LIT_JS, [node_id, view])
        lit = None if lit is None else sorted(lit)
        there = lit is not None and (len(lit) == wanted if isinstance(wanted, int) else lit == wanted)
        if there or time.monotonic() >= deadline:
            return lit
        page.wait_for_timeout(250)


def _on_a_road(page, view: int) -> tuple[float, float]:
    """A point of the page where map *view* of example 38 draws a road: in the
    middle of the widest red it shows, the color of its roads alone, with nothing
    of the map's own controls over it."""
    from PIL import Image

    element = autark_view_element(AREAS_NODE, view)
    url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, element)
    red, green, blue = np.moveaxis(np.asarray(Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")).astype(int), -1, 0)
    shows = (red > 60) & (red > 2 * green) & (red > 2 * blue)
    layers = [shows]
    while layers[-1].any():  # Each layer is the one before without its rim.
        inner = np.zeros_like(shows)
        held = layers[-1]
        inner[1:-1, 1:-1] = held[1:-1, 1:-1] & held[:-2, 1:-1] & held[2:, 1:-1] & held[1:-1, :-2] & held[1:-1, 2:]
        layers.append(inner)
    box, (height, width) = page.locator(f"#autk-grammar-map-{element}").bounding_box(), shows.shape
    for layer in reversed(layers):
        for row, column in np.argwhere(layer)[:200]:
            x, y = box["x"] + (column + 0.5) / width * box["width"], box["y"] + (row + 0.5) / height * box["height"]
            if page.evaluate(_ON_TOP_JS, [f"#autk-grammar-map-{element}", x, y]):
                return assert_in_view(page, x, y, f"a road of {AREAS[view]}")
    raise AssertionError(f"the map of {AREAS[view]} shows no road a click reaches: {int(shows.sum())} red pixels of {shows.size}")


def test_example_38_gives_back_bays_roads_25_minutes_more_and_links_each_area_to_its_own_map(
    app_frontend: "FrontendPage", current_server: str, page, record_property,
):
    # A window where each of the node's four panes is large: one road of a bar of 200 is a pixel high in a small one.
    page.set_viewport_size(INTERACTION_VIEWPORT)
    _open_example(page, app_frontend, current_server, by.TWO_AREAS, "Back Bay or the Loop")
    frame_nodes(page, [AREAS_NODE])
    drawn, means = {}, {}
    for view, area in enumerate(AREAS):
        assert_autark_map_drawn(page, AREAS_NODE, view=view, timeout=120000, attach_as=f"{area}'s roads by their minutes of sun")
        assert_autark_plot_drawn(page, AREAS_NODE, view=view, timeout=120000)
        drawn[area] = _drawn_sun(page, AREAS_NODE, "shade", area, f"example 38's map {area}", column="sun_minutes")
        means[area] = sum(drawn[area]) / len(drawn[area])
        record_property(f"{area}_roads", len(drawn[area]))
        record_property(f"{area}_mean_sun_minutes", round(means[area], 2))
        assert abs(means[area] - by.AREAS_SUN[area]) <= by.NEAR_MINUTES, (
            f"{area}'s roads get {means[area]:.2f} minutes of sun on average, where exact geometry gives {by.AREAS_SUN[area]}"
        )
        in_shade = sum(value <= 720.01 for value in drawn[area]) / len(drawn[area])
        assert abs(in_shade - by.AREAS_IN_SHADE[area]) <= 0.01, f"{in_shade:.1%} of {area}'s roads spend an hour or more in shade"
    lead = means["back_bay"] - means["loop"]
    record_property("back_bay_leads_by_minutes", round(lead, 2))
    assert abs(lead - by.BACK_BAY_LEADS_BY) <= by.NEAR_MINUTES, (
        f"Back Bay's roads get {lead:.2f} minutes more than the Loop's, where exact geometry gives {by.BACK_BAY_LEADS_BY}"
    )

    # The two histograms count by the hour. Back Bay's has a bar more, for its road that is a single point and has no minutes.
    plots = [f"#autk-grammar-plot-{autark_view_element(AREAS_NODE, view)}" for view in range(2)]
    bars = [bar_boxes(page, plot) for plot in plots]
    assert [len(its) for its in bars] == [14, 13]
    dark = [[False] * len(its) for its in bars]
    for view, area in enumerate(AREAS):
        other = 1 - view
        spot = _on_a_road(page, view)
        page.mouse.dblclick(*spot)
        lit = _lit(page, AREAS_NODE, area, 1)
        assert lit is not None and len(lit) == 1, f"a double-click on a road of {area} lights the roads with {lit} minutes on its map"
        wanted = [hour == min(int(lit[0] // 60), 12) for hour in range(len(bars[view]))]
        got, read = wait_for_bars_lit(page, plots[view], wanted)
        assert got == wanted, f"a road of {area} with {lit[0]:.1f} minutes, picked on its map, lights the bars {got}:\n{read}"
        assert _lit(page, AREAS_NODE, AREAS[other], []) == [], f"a road picked in {area} lights roads of the other area"
        got, read = wait_for_bars_lit(page, plots[other], dark[other])
        assert got == dark[other], f"a road picked in {area} lights the other area's bars {got}:\n{read}"
        # The same pick again takes it back.
        page.mouse.dblclick(*spot)
        assert _lit(page, AREAS_NODE, area, []) == [], f"the road picked in {area} stays lit once the pick is taken back"

    # The 13th bar holds the roads with 720 to 780 minutes. The first brush stays while the second is made.
    sunny = {area: sorted(value for value in drawn[area] if value >= 720) for area in AREAS}
    expected = {area: [] for area in AREAS}
    for view, area in enumerate(AREAS):
        region, bar = brush_area(page, plots[view]), bars[view][12]
        y = region["y"] + region["height"] / 2
        page.mouse.move(bar["left"] + 1, y)
        page.mouse.down()
        page.mouse.move(bar["right"] - 1, y, steps=12)
        page.mouse.up()
        assert brush_mismatches(page, plots[view]) == [], f"the brush does not light {area}'s 13th bar, alone"
        expected[area] = sunny[area]
        for each in AREAS:
            lit = _lit(page, AREAS_NODE, each, expected[each])
            assert lit == expected[each], (
                f"a brush on {area}'s last hour lights {len(lit or [])} roads on the map of {each}, not {len(expected[each])}"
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
