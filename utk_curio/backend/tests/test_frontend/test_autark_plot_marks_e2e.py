"""autk-grammar 5.7.4's plot marks and plot keys, drawn by Autark nodes.

Each Autark node loads the same eight rides near the Chicago Loop in its own
data section, each with its zone, its kind (bus or rail), its riders, trips
and size, and its riders in each of its first three hours (``counts``), and
draws one plot of them, read back from the plot's own elements. The marks
5.7.4 adds:

- a hexbin chart of riders by trips, its hexagons 20 pixels in radius
  (``binning-hex``'s ``radius``), which hold the eight rides between them;
- a box plot of riders by kind whose whiskers reach half the interquartile
  range past each box (``box-stats``' ``whisker``), so each kind has one
  outlier, where the default reach of 1.5 has none: each box gives its count,
  its median and its outliers;
- a bubble chart of riders by trips, each circle sized by its ``size`` up to
  16 pixels, with a line at 50 riders (``annotations``);
- a density chart of each kind's riders, its curves 24 points from 10 riders
  below the fewest to 10 above the most (``density``'s ``bandwidth`` and
  ``points``), its axes titled (``axisLabels``), and the same chart with no
  titles of its own: the riders' axis takes the name of their column, not that
  of the kinds, and the other reads ``value``;
- a pie chart of each zone's riders (``binning-1d``'s ``sum``), the three
  busiest kept and the rest gathered in one slice (``topK``, ``others``);
- a donut chart of the kinds of the rides of 20 riders or more (``filter``).

And the keys 5.7.4 adds to the marks that take them:

- a bar chart of the rail zones (``filter``), its y axis up to 200
  (``scales.y``), with a line, a band and a point on each axis
  (``annotations``), each label in its mark's color;
- a scatter plot of riders by trips of each kind (``series``), its x axis up
  to 40 (``scales.x``), with the least squares line (``fit``), a band and a
  line;
- a line chart of each kind's riders in its first three hours
  (``reduce-series`` by ``series``), its axes titled, with a point on the
  rail line's third hour (a series point of ``annotations``);
- parallel coordinates whose riders axis runs to 200 (``scales.dimensions``);
- a table of the bus zones (``filter`` of ``in``), its riders written with
  one decimal (``columnFormats``).

Each plot but the untitled one is then compared with its baseline, a close-up
of its node.

The plots are drawn by Autark nodes, which need WebGPU, so this test runs on
CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_plot_marks_e2e.py -v
"""
from __future__ import annotations

import json
import math
import re
import time
from typing import TYPE_CHECKING

import pytest

from .utils import (
    assert_autark_plot_drawn,
    play_node,
    require_owner_view,
    save_node_closeup,
    stub_login_and_enter_workflow,
    wait_for_node_done,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

AUTARK_TYPE = "curio.builtin/autk-grammar"
CLOSEUP_STEM = "autark-plot-marks"

#: Each ride's zone, kind, riders, trips, size and riders in its first three hours.
RIDES = [
    ("A", "bus", 10, 3, 5, [1, 2, 3]),
    ("B", "bus", 25, 8, 12, [3, 4, 5]),
    ("C", "rail", 50, 14, 20, [5, 7, 9]),
    ("D", "rail", 100, 30, 40, [7, 9, 11]),
    ("E", "bus", 35, 11, 8, [2, 3, 4]),
    ("F", "rail", 70, 21, 30, [6, 8, 10]),
    ("G", "bus", 15, 5, 3, [2, 3, 4]),
    ("H", "rail", 85, 26, 25, [6, 8, 10]),
]
DATA = [{"type": "geojson", "outputTableName": "rides", "geojsonObject": {"type": "FeatureCollection", "features": [
    {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-87.636 + 0.002 * i, 41.878 + 0.001 * (i % 3)]},
        "properties": {"zone": zone, "kind": kind, "riders": riders, "trips": trips, "size": size, "counts": counts},
    }
    for i, (zone, kind, riders, trips, size, counts) in enumerate(RIDES)
]}}]

HEXBIN = {
    "dataRef": "rides", "mark": "hexbin", "axis": ["trips", "riders"], "title": "Rides by trips and riders",
    "axisLabels": ["Trips", "Riders"], "transform": {"preset": "binning-hex", "options": {"radius": 20}},
}
HEX_RADIUS = 20
BOXPLOT = {
    "dataRef": "rides", "mark": "boxplot", "axis": ["kind", "riders", "@transform"], "title": "Riders by kind",
    "transform": {"preset": "box-stats", "options": {"whisker": 0.5}},
}
#: Each kind's box: its rows, its median (d3's quantiles of the riders: bus
#: 10, 15, 25 and 35, rail 50, 70, 85 and 100) and its outliers, the rides
#: past half the interquartile range from its box: 35 of bus, 50 of rail.
BOXES = {"bus": (4, 20.0, 1), "rail": (4, 77.5, 1)}
BUBBLE = {
    "dataRef": "rides", "mark": "bubble", "axis": ["trips", "riders", "size"], "title": "Riders, trips and size",
    "annotations": [{"id": "fifty", "type": "line", "y": 50, "label": "Fifty riders", "color": "#9467bd"}],
}
DENSITY = {
    "dataRef": "rides", "mark": "density", "axis": ["kind", "riders", "@transform"], "title": "Riders of each kind",
    "axisLabels": ["Riders", "Density"], "transform": {"preset": "density", "options": {"bandwidth": 10, "points": 24}},
}
UNTITLED_DENSITY = {key: value for key, value in DENSITY.items() if key != "axisLabels"}
#: The riders' ends, 10 and 100, a bandwidth past them.
DENSITY_FROM, DENSITY_TO = 0, 110
PIE = {
    "dataRef": "rides", "mark": "pie", "axis": ["zone", "@transform"], "title": "Riders by zone",
    "transform": {"preset": "binning-1d", "options": {"reducer": "sum", "value": "riders"}},
    "topK": {"k": 3, "others": "Rest"},
}
#: The three busiest zones, and the riders of the other five in one slice.
SLICES = {"D": 100, "H": 85, "F": 70, "Rest": 135}
DONUT = {
    "dataRef": "rides", "mark": "donut", "axis": ["kind", "@transform"], "title": "Busy rides by kind",
    "transform": {"preset": "binning-1d", "options": {"reducer": "count"}},
    "filter": [{"attribute": "riders", "op": ">=", "value": 20}],
}
#: The rides of 20 riders or more of each kind.
BUSY = {"bus": 2, "rail": 4}

BAR = {
    "dataRef": "rides", "mark": "bar", "axis": ["zone", "riders"], "title": "Riders of the rail zones",
    "filter": [{"attribute": "kind", "op": "==", "value": "rail"}],
    "scales": {"y": {"domain": [0, 200]}},
    "annotations": [
        {"id": "sixty", "type": "line", "y": 60, "label": "Sixty", "color": "#d62728"},
        {"id": "busy", "type": "band", "y": [80, 120], "label": "Busy", "color": "#2ca02c"},
        {"id": "at-d", "type": "line", "x": "D", "color": "#1f77b4"},
        {"id": "c-to-d", "type": "band", "x": ["C", "D"], "color": "#ff7f0e"},
        {"id": "peak", "type": "point", "x": "D", "y": 100, "label": "Peak", "color": "#8c564b"},
    ],
}
RAIL_BARS = {"C": 50, "D": 100, "F": 70, "H": 85}
SCATTER = {
    "dataRef": "rides", "mark": "scatter", "axis": ["trips", "riders"], "title": "Riders by trips", "series": "kind",
    "scales": {"x": {"domain": [0, 40]}},
    "annotations": [
        {"id": "trend", "type": "line", "fit": "linear", "label": "Trend", "color": "#17becf"},
        {"id": "middle", "type": "band", "x": [10, 20], "color": "#bcbd22"},
        {"id": "half", "type": "line", "y": 50, "label": "Half", "color": "#7f7f7f"},
    ],
}
LINE = {
    "dataRef": "rides", "mark": "line", "axis": ["counts", "@transform"], "title": "Riders by hour", "series": "kind",
    "axisLabels": ["Hour", "Riders"], "transform": {"preset": "reduce-series"},
    "annotations": [{"id": "rail-third", "type": "point", "x": "2", "series": "rail", "label": "Rail, third hour"}],
}
#: Each kind's average riders in each of its first three hours.
HOURS = {"bus": [2, 3, 4], "rail": [6, 8, 10]}
PARALLEL = {
    "dataRef": "rides", "mark": "parallel-coordinates", "axis": ["riders", "trips", "size"],
    "title": "Riders, trips and size of each ride", "scales": {"dimensions": {"riders": {"domain": [0, 200]}}},
}
TABLE = {
    "dataRef": "rides", "mark": "table", "axis": ["zone", "riders", "trips"], "title": "Bus zones",
    "filter": [{"attribute": "kind", "op": "in", "value": ["bus"]}], "columnFormats": {"riders": ".1f"},
}
#: The bus zones as the table writes them, sorted by zone.
BUS_ROWS = [["A", "10.0", "3"], ["B", "25.0", "8"], ["E", "35.0", "11"], ["G", "15.0", "5"]]

# What a plot of an Autark node drew, read in its own pane (autkViews'
# viewElementId): its title; each mark's element, the title it shows on hover,
# its path and its radius; the box plot's medians and outliers, the density
# curves and the pie's slice labels; the series' legend and lines; each
# annotation's mark and label; the ticks of each axis, and of each axis of
# parallel coordinates by its column; and a table's headers and cells.
_PLOT_JS = """(id) => {
    const pane = document.getElementById('autk-grammar-plot-' + id);
    if (!pane) return null;
    const all = (root, selector) => [...root.querySelectorAll(selector)];
    const text = (element) => (element ? element.textContent : '').trim();
    const hover = (element) => text([...element.children].find((child) => child.tagName.toLowerCase() === 'title'));
    const number = (element, name) => {
        const value = element.getAttribute(name);
        return value === null ? null : Number(value);
    };
    return {
        title: all(pane, '.plot-title').map(text),
        axisTitles: all(pane, '.axis-label').map(text),
        marks: all(pane, '.autkMark').map((mark) => ({
            tag: mark.tagName.toLowerCase(), title: hover(mark), d: mark.getAttribute('d'),
            r: number(mark, 'r'), cx: number(mark, 'cx'), cy: number(mark, 'cy'),
        })),
        medians: all(pane, 'line.autk-box-median').length,
        outliers: all(pane, 'circle.autk-box-outlier').length,
        curves: all(pane, 'path.autk-density-curve').length,
        sliceLabels: all(pane, 'text.autk-pie-label').map(text),
        legend: all(pane, 'g.autk-series-legend g.autk-legend').map(text),
        lines: all(pane, 'g[data-series]').map((series) => ({
            series: series.getAttribute('data-series'),
            stroke: series.querySelector('path.autk-line')?.getAttribute('stroke') ?? null,
        })),
        annotations: all(pane, 'g[data-annotation-id]').map((mark) => {
            const shape = mark.firstElementChild;
            return {
                id: mark.getAttribute('data-annotation-id'), shape: shape ? shape.tagName.toLowerCase() : null,
                cx: shape ? number(shape, 'cx') : null, cy: shape ? number(shape, 'cy') : null,
            };
        }),
        labels: all(pane, 'text[data-annotation-id]').map((label) => ({
            id: label.getAttribute('data-annotation-id'), text: text(label), fill: label.getAttribute('fill'),
        })),
        ticks: {x: all(pane, 'g.x.axis .tick text').map(text), y: all(pane, 'g.y.axis .tick text').map(text)},
        dimensions: Object.fromEntries(all(pane, 'g.autk-pcoords-axis').map((axis) => [
            axis.getAttribute('autkBrushId'), all(axis, '.tick text').map(text),
        ])),
        headers: all(pane, 'table.autk-table thead th').map(text),
        cells: all(pane, 'table.autk-table tbody tr').map((row) => all(row, 'td').map(text)),
    };
}"""


def _node(node_id: str, x: int, y: int, plot: dict) -> dict:
    """An Autark node that loads the rides and draws *plot* of them."""
    return {
        "id": node_id, "type": AUTARK_TYPE, "x": x, "y": y,
        "content": json.dumps({"data": DATA, "plot": plot}, indent=2),
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _open(page, app_frontend, current_server: str, name: str, plots: dict[str, dict]) -> list[str]:
    """Open a dataflow of one Autark node per plot of *plots*, by node id, as
    its owner; return the console's errors as they come."""
    nodes = [_node(node_id, 120 + 700 * (i % 3), 40 + 560 * (i // 3), plot)
             for i, (node_id, plot) in enumerate(plots.items())]
    spec = {"dataflow": {"name": name.replace(" ", ""), "task": "", "nodes": nodes, "edges": []}}
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name=name,
        username=name.lower().replace(" ", "_"),
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    return errors


def _plot(page, node_id: str, holds, what: str, *, timeout: float = 30000) -> dict:
    """Play *node_id*, wait for its plot, and return what it drew once *holds*
    is true of it; fails naming *what* otherwise."""
    play_node(page, node_id)
    wait_for_node_done(page, node_id, node_type=AUTARK_TYPE)
    assert_autark_plot_drawn(page, node_id, timeout=60000)
    deadline = time.monotonic() + timeout / 1000
    while True:
        drawn = page.evaluate(_PLOT_JS, node_id)
        if drawn is not None and holds(drawn):
            return drawn
        assert time.monotonic() < deadline, f"{what}: Autark node {node_id}'s plot holds {json.dumps(drawn)[:4000]}"
        page.wait_for_timeout(500)


def _titled(drawn: dict, plot: dict) -> None:
    """Assert *drawn* has *plot*'s title, and its axes' where it titles them."""
    assert drawn["title"] == [plot["title"]], f"the plot is titled {drawn['title']}, not {plot['title']!r} (title)"
    if "axisLabels" in plot:
        assert sorted(drawn["axisTitles"]) == sorted(plot["axisLabels"]), (
            f"the axes of {plot['title']!r} are titled {drawn['axisTitles']}, not {plot['axisLabels']} (axisLabels)"
        )


def _hovers(drawn: dict) -> list[str]:
    return [mark["title"] for mark in drawn["marks"]]


def _number(pattern: str, text: str) -> float | None:
    """The number *pattern*'s group finds in *text*, or None."""
    found = re.search(pattern, text or "")
    return float(found.group(1)) if found else None


def _count(pattern: str, text: str) -> int | None:
    """The whole number *pattern*'s group finds in *text*, or None."""
    found = _number(pattern, text)
    return int(found) if found is not None else None


def _points(path: str) -> list[tuple[float, float]]:
    return [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", path or "")]


def _annotated(drawn: dict, shapes: dict[str, str], labels: dict[str, tuple[str, str]], what: str) -> None:
    """Assert *drawn* holds each annotation of *shapes* as its shape, by id,
    and each label of *labels*, by id, with its text in its color."""
    held = {mark["id"]: mark["shape"] for mark in drawn["annotations"]}
    assert held == shapes, f"{what}: the plot draws the annotations {held}, not {shapes} (annotations)"
    written = {label["id"]: (label["text"], str(label["fill"]).lower()) for label in drawn["labels"]}
    assert written == labels, (
        f"{what}: the plot labels its annotations {written}, not {labels} (annotations' label and color)"
    )


def _no_node_error(errors: list[str]) -> None:
    assert not [e for e in errors if "[autk-grammar] node error" in e], errors


def _close_ups(page, plots: dict[str, dict]) -> None:
    """Compare each plot of *plots*, by node id, with its baseline."""
    for node_id in plots:
        save_node_closeup(
            page, CLOSEUP_STEM, node_id, test_name=node_id.removeprefix("rides-"), sweep_toasts=True, still=True,
        )


def test_each_mark_5_7_4_adds_draws_the_rides_as_its_transform_shapes_them(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    plots = {"rides-hexbin": HEXBIN, "rides-boxplot": BOXPLOT, "rides-bubble": BUBBLE,
             "rides-density": DENSITY, "rides-pie": PIE, "rides-donut": DONUT}
    untitled = "rides-density-untitled"
    errors = _open(page, app_frontend, current_server, "Autark Plot Marks", {**plots, untitled: UNTITLED_DENSITY})

    # Hexagons of 20 pixels, which hold the eight rides between them.
    drawn = _plot(page, "rides-hexbin", lambda d: len(d["marks"]) >= 2, "the rides in hexagons")
    _titled(drawn, HEXBIN)
    held = [_count(r"n = (\d+)", title) for title in _hovers(drawn)]
    assert all(mark["tag"] == "path" for mark in drawn["marks"]) and None not in held and sum(held) == len(RIDES), (
        f"the hexagons hold {held} rides, not the {len(RIDES)} between them"
    )
    for mark in drawn["marks"]:
        corners = _points(mark["d"])
        across = math.dist(corners[0], corners[3]) if len(corners) == 6 else None
        assert across is not None and abs(across - 2 * HEX_RADIUS) < 0.05, (
            f"a hexagon {mark['d']} is {across} pixels across its corners, not twice binning-hex's radius {HEX_RADIUS}"
        )

    # A box of each kind, whose whiskers reach half the interquartile range past it.
    drawn = _plot(page, "rides-boxplot", lambda d: len(d["marks"]) == len(BOXES), "a box of each kind")
    _titled(drawn, BOXPLOT)
    boxes = {
        title.split("\n")[0]: (
            _count(r"n = (\d+)", title), _number(r"median = ([\d.]+)", title), _count(r"outliers: (\d+)", title),
        )
        for title in _hovers(drawn)
    }
    assert boxes == BOXES, f"the boxes give {boxes} as their rides, medians and outliers, not {BOXES} (box-stats' whisker)"
    assert drawn["medians"] == len(BOXES) and drawn["outliers"] == sum(box[2] for box in BOXES.values()), (
        f"the box plot draws {drawn['medians']} medians and {drawn['outliers']} outliers"
    )

    # A circle of each ride, sized by its size, and a line at 50 riders.
    drawn = _plot(page, "rides-bubble", lambda d: len(d["marks"]) == len(RIDES), "a circle of each ride")
    _titled(drawn, BUBBLE)
    largest = max(drawn["marks"], key=lambda mark: mark["r"] or 0)
    assert abs(largest["r"] - 16) < 0.01 and "size: 40" in largest["title"], (
        f"the largest circle is {largest}, not the ride of size 40 at 16 pixels"
    )
    radii = {round(mark["r"], 2) for mark in drawn["marks"]}
    assert len(radii) >= 5 and min(radii) >= 2, f"the circles are {sorted(radii)} pixels in radius, not sized by size"
    _annotated(drawn, {"fifty": "line"}, {"fifty": ("Fifty riders", "#9467bd")}, "the bubble chart")

    # A curve of each kind, 24 points each, from 10 riders below the fewest to 10 above the most.
    drawn = _plot(page, "rides-density", lambda d: d["curves"] == 2, "a density curve of each kind")
    _titled(drawn, DENSITY)
    assert len(drawn["marks"]) == 2 * 24, f"the curves have {len(drawn['marks'])} points, not 24 each (density's points)"
    spots = [re.match(r"^(\w+) · (-?[\d.]+): ", title or "") for title in _hovers(drawn)]
    assert all(spots), f"the density's points read {_hovers(drawn)[:4]}"
    kinds, xs = {spot.group(1) for spot in spots}, [float(spot.group(2)) for spot in spots]
    assert kinds == {"bus", "rail"} and abs(min(xs) - DENSITY_FROM) < 0.01 and abs(max(xs) - DENSITY_TO) < 0.01, (
        f"the curves of {sorted(kinds)} run from {min(xs)} to {max(xs)} riders, not a bandwidth of 10 past the riders' "
        f"ends, {DENSITY_FROM} to {DENSITY_TO} (density's bandwidth)"
    )
    # With no titles of its own, its x axis is the riders', whatever column groups them, and its y axis their density.
    drawn = _plot(page, untitled, lambda d: d["curves"] == 2, "the same curves, untitled")
    _titled(drawn, UNTITLED_DENSITY)
    assert drawn["axisTitles"] == ["riders", "value"], (
        f"a density chart of groups titles its x and y axes {drawn['axisTitles']}, not riders and value"
    )

    # A slice of each of the three busiest zones, and one of the rest.
    drawn = _plot(page, "rides-pie", lambda d: len(d["marks"]) == len(SLICES), "four slices")
    _titled(drawn, PIE)
    expected = sorted(f"{zone}: {riders}" for zone, riders in SLICES.items())
    assert sorted(_hovers(drawn)) == expected, f"the slices are {_hovers(drawn)}, not {expected} (topK)"
    assert sorted(drawn["sliceLabels"]) == sorted(SLICES), f"the slices are labeled {drawn['sliceLabels']}"
    assert all(mark["d"].count("A") == 1 for mark in drawn["marks"]), "a pie's slice is a sector, one arc"

    # A slice of each kind, of its rides of 20 riders or more, around a hole.
    drawn = _plot(page, "rides-donut", lambda d: len(d["marks"]) == len(BUSY), "two slices")
    _titled(drawn, DONUT)
    expected = sorted(f"{kind}: {rides}" for kind, rides in BUSY.items())
    assert sorted(_hovers(drawn)) == expected, f"the slices are {_hovers(drawn)}, not {expected} (filter)"
    assert all(mark["d"].count("A") == 2 for mark in drawn["marks"]), (
        f"the donut's slices are {[mark['d'] for mark in drawn['marks']]}, not rings of two arcs each"
    )
    _no_node_error(errors)
    _close_ups(page, plots)


def test_annotations_series_scales_filters_and_column_formats_draw_on_the_marks_that_take_them(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    plots = {"rides-bar": BAR, "rides-scatter": SCATTER, "rides-line": LINE,
             "rides-parallel": PARALLEL, "rides-table": TABLE}
    errors = _open(page, app_frontend, current_server, "Autark Plot Keys", plots)

    # The rail zones' bars, the y axis to 200, a line, a band and a point on each axis.
    drawn = _plot(page, "rides-bar", lambda d: len(d["marks"]) == len(RAIL_BARS) and len(d["annotations"]) == 5,
                  "the rail zones' bars and their annotations")
    _titled(drawn, BAR)
    expected = sorted(f"{zone}: {riders}" for zone, riders in RAIL_BARS.items())
    assert sorted(_hovers(drawn)) == expected, f"the bars are {_hovers(drawn)}, not {expected} (filter)"
    assert drawn["ticks"]["y"] and drawn["ticks"]["y"][-1] == "200", (
        f"the y axis reads {drawn['ticks']['y']}, not up to 200 (scales.y)"
    )
    _annotated(
        drawn,
        {"sixty": "line", "busy": "rect", "at-d": "line", "c-to-d": "rect", "peak": "circle"},
        {"sixty": ("Sixty", "#d62728"), "busy": ("Busy", "#2ca02c"), "peak": ("Peak", "#8c564b")},
        "the bar chart",
    )

    # Each kind's rides, the x axis to 40, the least squares line, a band and a line.
    drawn = _plot(page, "rides-scatter", lambda d: len(d["marks"]) == len(RIDES) and len(d["annotations"]) == 3,
                  "the rides of each kind and their annotations")
    _titled(drawn, SCATTER)
    assert sorted(drawn["legend"]) == ["bus", "rail"], f"the legend shows {drawn['legend']}, not each kind (series)"
    assert drawn["ticks"]["x"] and drawn["ticks"]["x"][-1] == "40", (
        f"the x axis reads {drawn['ticks']['x']}, not up to 40 (scales.x)"
    )
    _annotated(
        drawn,
        {"trend": "line", "middle": "rect", "half": "line"},
        {"trend": ("Trend", "#17becf"), "half": ("Half", "#7f7f7f")},
        "the scatter plot",
    )

    # Each kind's line of its hours, and a point on the rail line's third hour, in its color.
    drawn = _plot(page, "rides-line", lambda d: len(d["marks"]) == 6 and len(d["annotations"]) == 1,
                  "a line of each kind and its series point")
    _titled(drawn, LINE)
    expected = sorted(f"{kind} · {hour}: {riders}" for kind, hours in HOURS.items() for hour, riders in enumerate(hours))
    assert sorted(_hovers(drawn)) == expected, f"the lines' points are {_hovers(drawn)}, not {expected} (series)"
    [point] = drawn["annotations"]
    [third] = [mark for mark in drawn["marks"] if mark["title"] == f"rail · 2: {HOURS['rail'][2]}"]
    assert point["id"] == "rail-third" and point["shape"] == "circle" and abs(point["cx"] - third["cx"]) < 0.01 \
        and abs(point["cy"] - third["cy"]) < 0.01, (
            f"the series point is {point}, not on the rail line's third hour at {third['cx']}, {third['cy']}"
        )
    rail = next((line["stroke"] for line in drawn["lines"] if line["series"] == "rail"), None)
    assert rail and drawn["labels"] == [{"id": "rail-third", "text": "Rail, third hour", "fill": rail}], (
        f"the series point is labeled {drawn['labels']}, not in the rail line's color {rail}"
    )

    # A line of each ride across its riders, trips and size, the riders' axis to 200.
    drawn = _plot(page, "rides-parallel", lambda d: len(d["marks"]) == len(RIDES) and "riders" in d["dimensions"],
                  "a line of each ride")
    _titled(drawn, PARALLEL)
    riders, trips = drawn["dimensions"]["riders"], drawn["dimensions"].get("trips") or []
    assert riders and riders[-1] == "200" and trips and "200" not in trips, (
        f"the riders' axis reads {riders} and the trips' {trips}: the riders' to 200, the trips' to its own most "
        "(scales.dimensions)"
    )

    # The bus zones, their riders with one decimal.
    drawn = _plot(page, "rides-table", lambda d: len(d["cells"]) == len(BUS_ROWS), "a row of each bus zone")
    _titled(drawn, TABLE)
    assert drawn["headers"] == TABLE["axis"] and drawn["cells"] == BUS_ROWS, (
        f"the table reads {drawn['headers']} over {drawn['cells']}, not {TABLE['axis']} over {BUS_ROWS} "
        "(filter, columnFormats)"
    )
    _no_node_error(errors)
    _close_ups(page, plots)
