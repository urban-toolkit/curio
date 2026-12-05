"""Playwright E2E: at any canvas zoom, an Autark map picks, zooms and pans by the pointer.

React Flow scales every node with the canvas zoom (a CSS transform), so a map
canvas shows on screen at its laid-out size times the zoom. autk-map 5 reads
the pointer in the canvas's own pixels, the scale undone
(``autk-map/src/events-mouse.ts`` ``_getPoint``), for a pick, a wheel and a
drag alike, which Curio did itself before autk-map 5.0.0-rc.2
(``autkMapZoom.ts``): with both, the scale was undone twice, and each landed
off the pointer by the zoom, away from the canvas's top-left corner when
zoomed out.

The map draws three squares side by side, west to east, each in the color of
its value, as a map draws a column (``test_autark_views_e2e.py``'s squares),
and frames them, looking straight down, so the middle of its canvas is the
middle square's middle. At a canvas zoom of 0.6:

- A double-click on the middle of the canvas, as autk-map picks, lights the
  middle square alone (``window.__curio_mapState``). With the scale undone
  twice, the double-click lands at about 83% of the canvas's width and
  height, on the east square or past it.
- A wheel at (0.65, 0.35) of the canvas zooms the map out about the point
  under the pointer: the box of what the canvas draws, read from its pixels
  before and after, shrinks about that point, within 0.04 of the canvas. With
  the scale undone twice, it shrinks about (1.08, 0.58) of the canvas.
- A drag across a share of the canvas moves the map's eye along its right and
  its up by that share of the eye's height, as autk-map pans
  (``events-mouse.ts`` ``pointerMove``, autk-core's camera ``translate``;
  ``window.__curio_mapViews``): the pan follows the pointer's move over the
  canvas, within 10%. With the scale undone twice, it pans 1/0.6, about 1.67,
  times as far.

Each check is made whatever the one before it found, and the test fails once,
naming each check that failed.

It runs an Autark map, which needs WebGPU: without an adapter it skips,
unless ``CURIO_REQUIRE_HARDWARE_WEBGPU=1`` (CI's GPU job), where it fails.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_map_zoom_pick_e2e.py -v
"""
from __future__ import annotations

import base64
import json
import math
import time
import uuid
from io import BytesIO
from typing import TYPE_CHECKING

from .utils import (
    assert_autark_map_drawn,
    dismiss_toasts,
    frame_nodes,
    require_owner_view,
    require_project_page,
    require_user_auth,
    require_webgpu,
    run_all_and_wait,
    stub_login_and_enter_workflow,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS

if TYPE_CHECKING:
    from .utils import FrontendPage

AUTK = "curio.builtin/autk-grammar"
DATA = "zoom-pick-data"
MAP = "zoom-pick-map"
#: How long a draw of the small dataflow below may take.
RUN_MS = 240000
#: The canvas zoom the pick, the wheel and the drag are made at: neither 1 nor a zoom that undoes itself.
ZOOM = 0.6
#: Where the wheel turns, in fractions of the canvas's width and height: off
#: its middle, where a zoom that left the pointer out would shrink the drawing
#: about too, and off its top-left corner, where the scale undone twice would
#: land the same.
WHEEL_AT = (0.65, 0.35)
#: The wheel's turn, in pixels. autk-map zooms out on a positive one, so the
#: drawing stays on the canvas, about 0.7 times as large.
WHEEL_DELTA = 200
#: How large the drawing may be after the turn, at least and at most, against before.
WHEEL_SHRINK = (0.5, 0.9)
#: How far, in fractions of the canvas, the point the drawing shrinks about may lie from the pointer.
CENTER_SLACK = 0.04
#: Where the drag starts, and how far it goes, in fractions of the canvas's
#: width and height: about 100 pixels or more each way on screen at ZOOM,
#: clear of the legend at the canvas's bottom-right corner and the layer
#: menu's icon at its top-left.
DRAG_FROM = (0.55, 0.75)
DRAG_BY = (-0.30, -0.45)
#: How far the pan may be from the pointer's move, as a share of it.
PAN_SLACK = 0.10

#: Three squares side by side in the Loop, west to east, each with its value.
ROWS = '''import geopandas as gpd
from shapely.geometry import box

squares = gpd.GeoDataFrame(
    {
        "name": ["west", "middle", "east"],
        "value": [1, 2, 3],
        "geometry": [
            box(-87.6360, 41.8800, -87.6340, 41.8820),
            box(-87.6340, 41.8800, -87.6320, 41.8820),
            box(-87.6320, 41.8800, -87.6300, 41.8820),
        ],
    },
    crs="EPSG:4326",
)
squares.metadata = {"layerType": "polygons"}
return squares
'''

#: The squares, pickable, each drawn in its value's color.
LAYER = {"dataRef": "input_0", "isPick": True, "getFnv": "value", "getFnvType": "quantitative"}

# What the node's map lights (window.__curio_mapState).
_STATE_JS = "(id) => (window.__curio_mapState ? window.__curio_mapState(id) : null)"
# Where the camera of each map of the node stands (window.__curio_mapViews).
_VIEWS_JS = "(id) => (window.__curio_mapViews ? window.__curio_mapViews(id) : null)"
# The canvas shown at *zoom*, the node centered: React Flow's own fit, at that
# zoom alone. React Flow 11 moves the view through a d3 transition, a frame or
# two later (canvas_authoring.set_canvas_zoom), so the caller reads it back.
_ZOOM_TO_JS = """([id, zoom]) => {
    const flow = window.__curio_reactFlow;
    if (!flow) return false;
    flow.fitView({ nodes: [{ id }], minZoom: zoom, maxZoom: zoom, padding: 0.1 });
    return true;
}"""
_VIEWPORT_ZOOM_JS = "() => (window.__curio_reactFlow ? window.__curio_reactFlow.getViewport().zoom : null)"
# The map canvas's box on screen, and the size it is laid out at.
_CANVAS_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    if (!canvas) return null;
    const box = canvas.getBoundingClientRect();
    return { x: box.left, y: box.top, width: box.width, height: box.height,
             laidOut: [canvas.offsetWidth, canvas.offsetHeight] };
}"""
# Whether the map canvas is what the page shows at a point, the element a wheel or a press there reaches.
_CANVAS_AT_JS = """([id, x, y]) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    return !!canvas && document.elementFromPoint(x, y) === canvas;
}"""


def _node(node_id: str, node_type: str, x: int, y: int, content: str) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _spec() -> dict:
    nodes = [
        _node(DATA, "curio.builtin/data-loading", 0, 120, ROWS),
        _node(MAP, AUTK, 700, 120, json.dumps({"map": {"layerRefs": [LAYER]}}, indent=2)),
    ]
    nodes[1].update({"width": 900, "height": 420})
    edges = [{"id": f"reactflow__edge-{DATA}out-{MAP}in", "source": DATA, "target": MAP,
              "sourceHandle": "out", "targetHandle": "in"}]
    return {"dataflow": {"name": "AutarkZoomPick", "task": "", "nodes": nodes, "edges": edges}}


def _lit_names(page) -> list | None:
    """The squares the map lights, or None before it has a state."""
    layer = (page.evaluate(_STATE_JS, MAP) or {}).get("input_0")
    return None if layer is None else sorted(str(feature.get("name")) for feature in layer.get("lit") or [])


def _wait_for(read, wanted, *, timeout_s: float = 30.0):
    """*read()*, asked until it returns *wanted*; the last answer."""
    deadline = time.monotonic() + timeout_s
    got = read()
    while got != wanted and time.monotonic() < deadline:
        time.sleep(0.25)
        got = read()
    return got


def _zoomed(page) -> dict | None:
    """The canvas's box once the view shows ZOOM, the canvas scaled by it: what autk-map undoes, once."""
    box = page.evaluate(_CANVAS_JS, MAP)
    zoom = page.evaluate(_VIEWPORT_ZOOM_JS)
    if not box or zoom is None or abs(zoom - ZOOM) > 1e-3:
        return None
    width, height = box["laidOut"]
    return box if abs(box["width"] - width * ZOOM) < 2 and abs(box["height"] - height * ZOOM) < 2 else None


def _held_zoom(page) -> dict | None:
    """The canvas's box at ZOOM once three reads in a row agree, as set_canvas_zoom waits; None when it never does."""
    box, held, deadline = None, 0, time.monotonic() + 15
    while held < 3 and time.monotonic() < deadline:
        now = _zoomed(page)
        held = held + 1 if now is not None and now == box else (1 if now is not None else 0)
        box = now
        page.wait_for_timeout(250)
    return box if box and held >= 3 else None


def _canvas_moved(page, box: dict) -> str | None:
    """How the canvas left *box*, its box at ZOOM before a gesture, or None when it stayed."""
    now = _zoomed(page)
    if now is not None and all(abs(now[key] - box[key]) <= 1 for key in ("x", "y", "width", "height")):
        return None
    return (f"the map canvas moved from {box} to {page.evaluate(_CANVAS_JS, MAP)} "
            f"at zoom {page.evaluate(_VIEWPORT_ZOOM_JS)}")


def _view(page) -> dict | None:
    """Where the map's camera stands: its eye, the point it looks at and its up direction."""
    views = page.evaluate(_VIEWS_JS, MAP) or []
    return views[0] if len(views) == 1 else None


def _settled_view(page, holds, *, timeout_s: float = 15.0) -> dict | None:
    """The map's view once *holds* is true of it and two reads in a row agree, or None when it is not in time."""
    deadline, last = time.monotonic() + timeout_s, None
    while time.monotonic() < deadline:
        view = _view(page)
        if view is not None and holds(view) and view == last:
            return view
        last = view
        page.wait_for_timeout(250)
    return None


def _drawing(page) -> tuple[float, float, float, float] | None:
    """The box of what the map draws, in fractions of its canvas, read in the
    frame that renders it: its pixels more than 8 off the top-left corner's,
    which the map leaves to its background, as the framing check reads them
    (``node_drawings.autark_map_framing``). None when it draws nothing."""
    from PIL import Image, ImageChops

    url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, MAP)
    if not url:
        return None
    image = Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")
    channels = ImageChops.difference(image, Image.new("RGB", image.size, image.getpixel((0, 0)))).split()
    moved = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    box = moved.point(lambda v: 255 if v > 8 else 0).getbbox()
    if not box:
        return None
    width, height = image.size
    left, top, right, bottom = box
    return left / width, top / height, right / width, bottom / height


def _inside(drawing) -> bool:
    """Whether *drawing*, a box from ``_drawing``, lies on the canvas with background on each side of it."""
    return drawing is not None and drawing[0] > 0 and drawing[1] > 0 and drawing[2] < 1 and drawing[3] < 1


def _scaled_about(before, after) -> list[tuple[float, float | None]]:
    """For each axis, across then down: how large *after* is against *before*,
    two boxes from ``_drawing``, and the point it scaled them about, in
    fractions of the canvas, the one point that stayed; None for an axis it did
    not scale."""
    out = []
    for low, high in ((0, 2), (1, 3)):
        scale = (after[high] - after[low]) / (before[high] - before[low])
        about = (after[low] - scale * before[low]) / (1 - scale) if abs(1 - scale) > 1e-6 else None
        out.append((scale, about))
    return out


def _wheel_problem(page, box: dict) -> str | None:
    """Why a wheel at WHEEL_AT of the canvas, *box* on screen, did not zoom
    the map about the point under the pointer, or None when it did."""
    x, y = box["x"] + WHEEL_AT[0] * box["width"], box["y"] + WHEEL_AT[1] * box["height"]
    at = ((x - box["x"]) / box["width"], (y - box["y"]) / box["height"])
    page.mouse.move(x, y)
    if not page.evaluate(_CANVAS_AT_JS, [MAP, x, y]):
        return f"the wheel's point {at} of the map canvas is under another element, which would take the wheel"
    before, framed = _view(page), _drawing(page)
    if before is None or not _inside(framed):
        return f"before the wheel, the map stands at {before} and draws {framed}, not all of it on its canvas"
    page.mouse.wheel(0, WHEEL_DELTA)
    if _settled_view(page, lambda view: view["eye"][2] > before["eye"][2]) is None:
        return (f"a wheel of {WHEEL_DELTA} over the map did not zoom it out: "
                f"its eye stands at {_view(page)}, from {before}")
    moved = _canvas_moved(page, box)
    if moved:
        return f"the wheel moved the canvas, not the map: {moved}"
    shrunk = _drawing(page)
    if not _inside(shrunk):
        return f"the wheel took the drawing past the canvas's edge, from {framed} to {shrunk}"
    (across, about_x), (down, about_y) = _scaled_about(framed, shrunk)
    low, high = WHEEL_SHRINK
    if not (low <= across <= high and low <= down <= high):
        return (f"a wheel of {WHEEL_DELTA} made the drawing {across:.3f} as wide and {down:.3f} as tall, "
                f"not between {low} and {high}: from {framed} to {shrunk}")
    if abs(about_x - at[0]) > CENTER_SLACK or abs(about_y - at[1]) > CENTER_SLACK:
        return (f"a wheel at ({at[0]:.3f}, {at[1]:.3f}) of the canvas zoomed the map about "
                f"({about_x:.3f}, {about_y:.3f}) of it, not the point under the pointer: "
                f"the drawing went from {framed} to {shrunk}")
    return None


def _pan_ratios(before: dict, after: dict) -> list[float]:
    """How far the map's eye moved from *before* to *after*, two views from
    ``_view``, along its right and along its up, each against how far a drag
    of DRAG_BY moves it: 1 and 1 when the pan follows the pointer's move.

    autk-map moves the eye against the pointer, each way by the share of the
    canvas the pointer moved times the eye's height: along its right against a
    move across, and along its up against a move up the screen, whose y runs
    down.
    """
    eye, look, up = before["eye"], before["lookAt"], before["up"]
    sight = [a - b for a, b in zip(look, eye)]
    # The camera's right: its line of sight crossed with its up, made one long.
    right = [
        sight[1] * up[2] - sight[2] * up[1],
        sight[2] * up[0] - sight[0] * up[2],
        sight[0] * up[1] - sight[1] * up[0],
    ]
    length = math.sqrt(sum(value * value for value in right))
    right = [value / length for value in right]
    shift = [a - b for a, b in zip(after["eye"], eye)]
    wanted = (-DRAG_BY[0] * eye[2], DRAG_BY[1] * eye[2])
    got = (sum(a * b for a, b in zip(shift, right)), sum(a * b for a, b in zip(shift, up)))
    return [g / w for g, w in zip(got, wanted)]


def _drag_problem(page, box: dict) -> str | None:
    """Why a drag of DRAG_BY from DRAG_FROM of the canvas, *box* on screen,
    did not pan the map by the pointer's move, or None when it did."""
    x, y = box["x"] + DRAG_FROM[0] * box["width"], box["y"] + DRAG_FROM[1] * box["height"]
    by_x, by_y = DRAG_BY[0] * box["width"], DRAG_BY[1] * box["height"]
    if not page.evaluate(_CANVAS_AT_JS, [MAP, x, y]):
        return f"the drag's start {DRAG_FROM} of the map canvas is under another element, which would take the press"
    before = _view(page)
    if before is None:
        return "before the drag, the map has no view to read"
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + by_x, y + by_y, steps=12)
    page.mouse.up()
    after = _settled_view(page, lambda view: view["eye"] != before["eye"])
    if after is None:
        return f"a drag across the map did not pan it: its eye stands at {_view(page)}, from {before}"
    moved = _canvas_moved(page, box)
    if moved:
        return f"the drag moved the canvas, not the map: {moved}"
    ratios = _pan_ratios(before, after)
    if any(abs(ratio - 1) > PAN_SLACK for ratio in ratios):
        return (f"a drag across {abs(DRAG_BY[0]):.0%} of the canvas's width and {abs(DRAG_BY[1]):.0%} of its height "
                f"moved the map's eye {ratios[0]:.2f} and {ratios[1]:.2f} times as far as the pointer's move, "
                f"along its right and its up: from {before} to {after}")
    return None


def test_at_a_canvas_zoom_other_than_one_a_pick_a_wheel_and_a_drag_follow_the_pointer(
    app_frontend: "FrontendPage", current_server: str, page,
):
    require_project_page()
    require_user_auth()
    spec = _spec()
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Autark Zoom Pick",
        username=f"autk_zoom_pick_{uuid.uuid4().hex[:8]}",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    dismiss_toasts(page)
    assert_autark_map_drawn(page, MAP, timeout=60000, attach_as="three squares, framed")
    frame_nodes(page, [MAP])
    assert _wait_for(lambda: _lit_names(page), []) == [], f"the map lights {_lit_names(page)} before any pick"

    assert page.evaluate(_ZOOM_TO_JS, [MAP, ZOOM]), "the page has no React Flow canvas to zoom"
    box = _held_zoom(page)
    assert box, (
        f"the canvas never held zoom {ZOOM}: the view reads {page.evaluate(_VIEWPORT_ZOOM_JS)} "
        f"and the map canvas {page.evaluate(_CANVAS_JS, MAP)}"
    )

    problems = []
    # The middle of the canvas is the middle square's middle.
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    lit = _wait_for(lambda: _lit_names(page), ["middle"])
    if lit != ["middle"]:
        problems.append(
            f"a double-click on the middle of the map at canvas zoom {ZOOM} lit {lit}, not the middle square: "
            "the pick landed off the pointer"
        )

    # The wheel and the drag go by the canvas's box as it holds after the pick,
    # which selects the node. The wheel first, while the map is framed on its
    # drawing, which the drag then moves.
    box = _held_zoom(page)
    if box is None:
        problems.append(
            f"after the pick, the canvas never held zoom {ZOOM}: the view reads {page.evaluate(_VIEWPORT_ZOOM_JS)} "
            f"and the map canvas {page.evaluate(_CANVAS_JS, MAP)}"
        )
    else:
        problems += [problem for problem in (_wheel_problem(page, box), _drag_problem(page, box)) if problem]
    assert not problems, f"at canvas zoom {ZOOM}, the map did not follow the pointer:\n- " + "\n- ".join(problems)
