"""Assertions on what a node drew: a Vega canvas and the colors it holds, an
Autark map or plot and its legend, an empty state.
"""

import contextlib
import json
import math
import time
from collections.abc import Sequence
from io import BytesIO

import allure
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from utk_curio.common.tile_grid import Tile

from .canvas_authoring import node_locator
from .photos import MapView


# Shared by the wait_for_function poll and the final evaluate in
# ``assert_vega_canvas_rendered``; returns {width, height, nonBlank} or null.
VEGA_CANVAS_PROBE_JS = """(containerId) => {
    const el = document.getElementById(containerId);
    if (!el) return null;
    const canvas = el.querySelector('canvas');
    if (!canvas) return null;
    const w = canvas.width, h = canvas.height;
    if (!w || !h) return { width: w, height: h, nonBlank: false };
    let nonBlank = false;
    try {
        const ctx = canvas.getContext('2d');
        const { data } = ctx.getImageData(0, 0, w, h);
        for (let i = 0; i < data.length; i += 4) {
            const r = data[i], g = data[i + 1],
                  b = data[i + 2], a = data[i + 3];
            // any opaque, non-white pixel means a mark was drawn
            if (a !== 0 && !(r === 255 && g === 255 && b === 255)) {
                nonBlank = true;
                break;
            }
        }
    } catch (e) {
        // getImageData throws on a tainted canvas —
        // treat as drawn rather than failing.
        nonBlank = true;
    }
    return { width: w, height: h, nonBlank };
}"""


def assert_vega_canvas_rendered(
    page, node_id: str, *, timeout: float = 30000, expect_blank: bool = False
) -> None:
    """Assert a VIS_VEGA node actually drew marks from its upstream data.

    Vega-Lite renders to a ``<canvas>`` (the renderer switched from SVG in
    3a2a14a), so there is no DOM structure to diff - what can be checked is that
    the canvas exists, has a non-zero backing size, and is not blank. The
    container id is ``"vega" + nodeId``, a convention owned by ``useVega.ts``.

    Vega paints asynchronously after the canvas becomes visible, so on a slow
    runner the element can be attached and sized before any mark is drawn; a
    single pixel sample would race the paint. Poll until the probe reports drawn
    content, then take one final sample so a timeout still produces the detailed
    assertion message below rather than a bare Playwright timeout.

    ``expect_blank`` is for the handful of views that legitimately draw nothing:
    an empty frame, or a geometry column that is null in every row. There the
    canvas still has to exist and be sized, but demanding marks would assert the
    opposite of what the view is demonstrating.
    """
    container_id = f"vega{node_id}"
    node_el = node_locator(page, node_id)
    canvas = node_el.locator(f"#{container_id} canvas")
    canvas.first.wait_for(state="visible", timeout=15000)
    assert canvas.count() >= 1, (
        f"Vega node {node_id} is missing its rendered canvas inside "
        f"#{container_id}"
    )

    if not expect_blank:
        with contextlib.suppress(PlaywrightTimeoutError):
            page.wait_for_function(
                "(containerId) => {"
                f" const probe = {VEGA_CANVAS_PROBE_JS};"
                "  const info = probe(containerId);"
                "  return !!(info && info.width > 0"
                "        && info.height > 0 && info.nonBlank);"
                "}",
                arg=container_id,
                timeout=timeout,
                polling=500,
            )

    info = page.evaluate(VEGA_CANVAS_PROBE_JS, container_id)
    assert info is not None, (
        f"Vega node {node_id}: could not find a canvas inside #{container_id}"
    )
    assert info["width"] > 0 and info["height"] > 0, (
        f"Vega node {node_id}: canvas has zero backing size "
        f"({info['width']}x{info['height']})"
    )
    if not expect_blank:
        assert info["nonBlank"], (
            f"Vega node {node_id}: canvas rendered blank, no chart marks drawn "
            f"from the upstream data"
        )


def autark_view_element(node_id: str, view: int = 0) -> str:
    """What follows ``autk-grammar-map-`` or ``autk-grammar-plot-`` in the id of
    the element an Autark node's map or plot number *view* draws on: the node's
    id for its first, ``<node>-<view>`` for another (autkViews' viewElementId)."""
    return node_id if not view else f"{node_id}-{view}"


# The panes of an Autark node of several views, in the order it lays them out
# (autkViews' layOutPanes): `map-0`, ..., `plot-0`, ...; none for a node of one
# view, which draws in its body.
_AUTK_PANES_JS = """(id) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    if (!node) return [];
    return [...node.querySelectorAll('[data-curio-autk-pane]')].map((pane) => pane.getAttribute('data-curio-autk-pane'));
}"""


def autark_panes(page, node_id: str) -> list[str]:
    """The panes of an Autark node of several views, `map-0` and on, then
    `plot-0` and on; empty for a node of one view."""
    return page.evaluate(_AUTK_PANES_JS, node_id) or []


#: What an Autark node showed before a Map Editor node's edit, on the page until
#: the map that draws the edit takes its place (autkViews' ``holdInPlace``).
HELD_DRAWING = "[data-curio-autk-held]"


def _view_label(node_id: str, kind: str, view: int) -> str:
    """How a check names an Autark node, or its map or plot number *view*."""
    return f"Autark node {node_id}" if not view else f"Autark node {node_id}'s {kind} {view}"


# What lies over an Autark map's canvas that Autark did not make, each by its tag,
# test id, class, text and box. What Autark draws into is the nearest element
# around the canvas that React made (React keeps a key of its own on each element
# it makes, `__reactFiber$...`). Inside it, an element React made is Curio's: a
# portal into a map's pane puts one there. Outside it, so is any element of the
# node that can be seen and meets the canvas by more than a pixel each way, in
# what the boxes that cut it leave of it: an empty one too, and one that takes no
# pointer event, which elementsFromPoint passes over. Left out are the elements
# the canvas is in and the node's resize corner.
_OVER_AUTK_MAP_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    const node = canvas && canvas.closest('.react-flow__node');
    if (!node) return null;
    const madeByReact = (el) => Object.keys(el).some((key) => key.startsWith('__reactFiber$'));
    let drawnInto = canvas.parentElement;
    while (drawnInto !== node && !madeByReact(drawnInto)) drawnInto = drawnInto.parentElement;
    const shownBox = (el) => {
        let { left, top, right, bottom } = el.getBoundingClientRect();
        let { position } = getComputedStyle(el);
        for (let box = el.parentElement; box !== node.parentElement; box = box.parentElement) {
            const style = getComputedStyle(box);
            // One placed out of the flow is cut only from the box it is placed in on.
            const placedIn = style.transform !== 'none' || (position === 'absolute' && style.position !== 'static');
            if ((position === 'absolute' || position === 'fixed') && !placedIn) continue;
            position = style.position;
            const cut = box.getBoundingClientRect();
            if (style.overflowX !== 'visible') [left, right] = [Math.max(left, cut.left), Math.min(right, cut.right)];
            if (style.overflowY !== 'visible') [top, bottom] = [Math.max(top, cut.top), Math.min(bottom, cut.bottom)];
        }
        return { left, top, right, bottom };
    };
    const map = shownBox(canvas);
    const meetsMap = (box) => Math.min(box.right, map.right) - Math.max(box.left, map.left) > 1
        && Math.min(box.bottom, map.bottom) - Math.max(box.top, map.top) > 1;
    const over = [...node.querySelectorAll('*')].filter((el) => {
        if (el.contains(canvas)) return false;
        if (drawnInto.contains(el)) return madeByReact(el);
        return !el.closest('.resizer') && meetsMap(el.getBoundingClientRect()) && meetsMap(shownBox(el))
            && el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    });
    return over.map((el) => {
        const box = el.getBoundingClientRect();
        const [testId, name] = [el.getAttribute('data-testid'), el.getAttribute('class')];
        const text = el.textContent.trim().replace(/\\s+/g, ' ').slice(0, 120);
        return el.tagName.toLowerCase() + (testId ? ` [data-testid="${testId}"]` : '') + (name ? ` of class "${name}"` : '')
            + (text ? `, which says "${text}",` : '')
            + ` ${Math.round(box.width)} by ${Math.round(box.height)} at ${Math.round(box.left)}, ${Math.round(box.top)}`;
    });
}"""


def assert_nothing_over_autark_map(page, node_id: str, *, view: int = 0) -> None:
    """Assert nothing of Curio's lies over an Autark map: Autark alone handles it.

    Read in the page: no element React made is inside what Autark draws into,
    and no other element of the node that can be seen meets the map's canvas,
    but the node's resize corner. The failure names each one found. A part of
    the node that has just changed its size can meet the canvas for a frame,
    so what is found is looked for again for 2 s. *view* is the map's place
    among the node's maps.
    """
    who = _view_label(node_id, "map", view)
    deadline = time.monotonic() + 2
    while over := page.evaluate(_OVER_AUTK_MAP_JS, autark_view_element(node_id, view)):
        if time.monotonic() >= deadline:
            break
        page.wait_for_timeout(100)
    assert over is not None, f"{who} has no map canvas in a node of the page"
    assert not over, f"{who}: {len(over)} found over its map that Autark did not make: " + "; ".join(over[:20])


# An Autark map's canvas as it last drew, read after two animation frames. The
# id is autkGrammarBehavior's ``'autk-grammar-map-' + nodeId``.
_AUTK_MAP_PIXELS_JS = """async (id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    if (!canvas) return null;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return canvas.toDataURL('image/png');
}"""

# An Autark map's canvas read in the frame that renders it, as the captures read
# it (``_support/map_canvases.py``): through the page's own function for that,
# renderMapsForReading in adapters/node/autkMapDrawing.ts. A page without it has
# no Autark map.
_AUTK_MAP_PIXELS_IN_FRAME_JS = """async (id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    if (!canvas) return null;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    if (window.__curio_renderMapsForReading) await window.__curio_renderMapsForReading();
    return canvas.toDataURL('image/png');
}"""

# How the map canvas sits in the page: its box, the styles that could hide it,
# and what the page reports on top at its centre.
_AUTK_MAP_PLACEMENT_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    if (!canvas) return null;
    const box = canvas.getBoundingClientRect();
    const style = getComputedStyle(canvas);
    const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    const describe = (el) => el ? `${el.tagName.toLowerCase()}#${el.id}.${String(el.className).slice(0, 60)}` : null;
    return {
        box: [box.left, box.top, box.width, box.height],
        backing: [canvas.width, canvas.height],
        style: {display: style.display, visibility: style.visibility, opacity: style.opacity,
                position: style.position, zIndex: style.zIndex},
        topElement: describe(top),
        topIsCanvas: top === canvas,
    };
}"""

# What is drawn in SVG over an Autark map: each svg beside its canvas that holds
# an element, by its class and what it holds. autk-map lays none there; the
# icons of its buttons are deeper in the page.
_AUTK_MAP_SVG_OVER_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    if (!canvas) return [];
    return [...canvas.parentElement.children]
        .filter((el) => el.tagName.toLowerCase() === 'svg' && el.childElementCount > 0)
        .map((svg) => ({ svg: svg.getAttribute('class') || 'of no class', holds: svg.innerHTML.slice(0, 300) }));
}"""


def assert_autark_map_drawn(
    page, node_id: str, *, view: int = 0, timeout: float = 30000, attach_as: str = ""
) -> None:
    """Assert an Autark map node's canvas holds a drawn, opaque map, with nothing
    of Curio's over it (``assert_nothing_over_autark_map``).

    Read in the page, not from a screenshot. A drawn map is mostly opaque and
    holds more than 8 colours; a cleared canvas is transparent, and a
    background-only one holds one or two. With ``attach_as``, the Allure report
    gets the canvas pixels, the canvas as an element, viewport and full-page
    screenshot, and how the canvas is placed, so a map that drew but does not
    show can be told apart from one that did not draw. *view* is the map's
    place among the node's maps. Nothing may be drawn in SVG over the map: an
    svg beside its canvas that holds an element fails, named with what it holds.
    """
    import base64

    from PIL import Image

    element = autark_view_element(node_id, view)
    who = _view_label(node_id, "map", view)
    deadline = time.monotonic() + timeout / 1000
    png, colours, opaque = None, 0, 0.0
    while True:
        url = page.evaluate(_AUTK_MAP_PIXELS_JS, element)
        if url:
            png = base64.b64decode(url.split(",", 1)[1])
            pixels = list(Image.open(BytesIO(png)).convert("RGBA").get_flattened_data())
            solid = [p[:3] for p in pixels if p[3] >= 250]
            opaque = len(solid) / max(1, len(pixels))
            colours = len(set(solid))
            if (colours > 8 and opaque > 0.5) or time.monotonic() >= deadline:
                break
        elif time.monotonic() >= deadline:
            break
        page.wait_for_timeout(500)
    if attach_as:
        if png:
            allure.attach(png, name=f"{attach_as}: canvas pixels", attachment_type=allure.attachment_type.PNG)
        canvas = page.locator(f"#autk-grammar-map-{element}")
        if canvas.count():
            allure.attach(canvas.first.screenshot(), name=f"{attach_as}: canvas screenshot",
                          attachment_type=allure.attachment_type.PNG)
        # The same moment as a viewport capture and as the full-page capture the
        # baselines use, which re-renders the page into a larger surface.
        page.evaluate("window.scrollTo(0, 0)")
        allure.attach(page.screenshot(), name=f"{attach_as}: viewport screenshot",
                      attachment_type=allure.attachment_type.PNG)
        allure.attach(page.screenshot(full_page=True), name=f"{attach_as}: full-page screenshot",
                      attachment_type=allure.attachment_type.PNG)
        placement = page.evaluate(_AUTK_MAP_PLACEMENT_JS, element)
        allure.attach(json.dumps({"opaqueShare": opaque, "opaqueColours": colours, "placement": placement}, indent=1),
                      name=f"{attach_as}: canvas placement", attachment_type=allure.attachment_type.JSON)
    assert png, f"{who} has no map canvas"
    assert_nothing_over_autark_map(page, node_id, view=view)
    assert colours > 8 and opaque > 0.5, (
        f"{who}: the map canvas is {opaque:.0%} opaque with {colours} opaque "
        f"colours, so no map was drawn"
    )
    over = page.evaluate(_AUTK_MAP_SVG_OVER_JS, element)
    assert not over, (
        f"{who}: drawn in SVG over its map, not by the map itself: "
        + "; ".join(f"the svg {drawn['svg']} holds {drawn['holds']}" for drawn in over)
    )


# The marks an Autark plot drew in its node's pane, and how many of them take up
# room. The id is autkGrammarBehavior's ``'autk-grammar-plot-' + nodeId``.
# autk-plot draws a bar, a point or a table row as ``.autkMark`` and a line as
# ``.autk-line``.
_AUTK_PLOT_MARKS_JS = """(id) => {
    const pane = document.getElementById('autk-grammar-plot-' + id);
    if (!pane) return null;
    const marks = [...pane.querySelectorAll('.autkMark, .autk-line')];
    const sized = marks.filter((mark) => {
        const box = mark.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
    });
    return { marks: marks.length, sized: sized.length };
}"""


def assert_autark_plot_drawn(page, node_id: str, *, view: int = 0, timeout: float = 30000) -> None:
    """Assert an Autark node's plot pane holds a drawn plot: marks that take up room.

    Read in the page. autk-grammar draws a plot only into the pane the node
    hands it, so a plot the node gave no pane is not drawn anywhere, and the
    node has no pane to show. *view* is the plot's place among the node's plots.
    """
    element = autark_view_element(node_id, view)
    who = _view_label(node_id, "plot", view)
    deadline = time.monotonic() + timeout / 1000
    while True:
        found = page.evaluate(_AUTK_PLOT_MARKS_JS, element)
        if (found and found["sized"] > 0) or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(500)
    assert found is not None, (
        f"{who} has no plot pane, so the plot its document names was not drawn"
    )
    assert found["sized"] > 0, (
        f"{who}: its plot pane holds {found['marks']} marks and none that "
        f"takes up room, so no plot was drawn"
    )


#: A framed map's drawing spans at least this share of its canvas along one
#: axis. The camera fits the layers' extent with 8% to spare, about 93% of the
#: canvas along the side that limits it; autk-map's own view, 10,000 world
#: units up, left example 24's Loop at 5% to 9% of it.
AUTK_MAP_MIN_FRAMED_SPAN = 0.75


#: A map its camera turned stands where the camera says when its points agree
#: with that view to this share of the eye's distance from the point it looks
#: at, its up vector to this, and its angles to this many degrees: autk-map
#: keeps its camera in 32-bit floats.
TURNED_SAME_VIEW = 1e-4
TURNED_SAME_UP = 1e-5
TURNED_SAME_ANGLE = 0.01

# The view of each map an Autark node drew (adapters/node/autkMapView's
# mapViews), and the hook that shows the maps a camera turns at their framed
# views (true) or turns them back (false).
_AUTK_MAP_VIEWS_JS = """(id) => typeof window.__curio_mapViews === 'function' ? window.__curio_mapViews(id) : null"""
_AUTK_SHOW_FRAMED_JS = """([id, framed]) => typeof window.__curio_showMapsFramed === 'function'
    && window.__curio_showMapsFramed(id, framed)"""
# The width and the height the page lays a map's canvas out at.
_AUTK_MAP_SIZE_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    return canvas && [canvas.clientWidth, canvas.clientHeight];
}"""


def autark_map_framing(page, node_id: str, *, view: int = 0, min_span: float = AUTK_MAP_MIN_FRAMED_SPAN,
                       timeout: float = 5000, photo_tiles: Sequence[Tile] = ()) -> str | None:
    """Why an Autark map is not framed on what it draws, or None when it is (#773).

    The drawing is the box of the canvas pixels that differ from its top-left
    corner, which a framed map leaves to the map's background. A framed map's
    drawing spans at least *min_span* of the canvas along one axis and leaves
    the background showing at both ends of that axis: neither a speck in the
    middle nor a crop that runs past the canvas's edges. Read in the page, in
    the frame that renders the map, as the captures read it: the framing is the
    camera the map has now.

    An aerial photo under a map's layers fills the canvas at any view. Of a map
    over one, the box of *photo_tiles*, the tiles of the photo that the dataflow
    reads, is held to the same rule in the drawing's place.

    A map whose document writes a ``camera`` opens framed, then turned by it,
    which can tilt its drawing past the canvas's edges. Its drawing is read at
    the view the node framed it at, before the turn (``__curio_showMapsFramed``),
    and then its turn (``__curio_mapViews``): the view it is turned back to
    looks at the point the framed view looks at, from as far as the framed eye
    is high, or as the camera's ``zoom`` says, ``pitch`` degrees from straight
    down, facing ``bearing`` degrees clockwise from north, its up direction
    across its line of sight toward the far side of the view (``true_up``).

    A camera that writes a ``center`` opens its map there, wherever its layers
    are: such a map is read as it opens, and so is one over a photo, and then its
    view must look at that center. One that stands at a row of a table
    (``standAt``) puts the eye there whatever the framed view was: its map is
    read at that framed view alone, and where it stands is its own test's
    (test_autark_view_impact_e2e.py). *view* is the map's place among the node's
    maps.
    """
    element = autark_view_element(node_id, view)
    who = _view_label(node_id, "map", view)

    def seen() -> list:
        return (page.evaluate(_AUTK_MAP_VIEWS_JS, node_id) or [])[view:view + 1]

    def unframed() -> str | None:
        if photo_tiles:
            return _tiles_framing(who, seen(), page.evaluate(_AUTK_MAP_SIZE_JS, element), photo_tiles, min_span=min_span)
        return _drawing_framing(page, element, who, min_span=min_span, timeout=timeout)

    [opened] = seen() or [None]
    if not (opened and opened.get("camera")):
        return unframed()
    as_it_opens = bool(photo_tiles or opened.get("center"))
    if as_it_opens and (problem := unframed()):
        return problem
    if not page.evaluate(_AUTK_SHOW_FRAMED_JS, [node_id, True]):
        return f"Autark node {node_id}: its maps cannot be shown at the view they were framed at"
    try:
        framed = seen()
        problem = None if as_it_opens else unframed()
    finally:
        page.evaluate(_AUTK_SHOW_FRAMED_JS, [node_id, False])
    if problem:
        return f"{problem}, at the view it was framed at before its camera turned it"
    if opened.get("stand"):
        return None
    return _turn_problem(node_id, framed, seen(), first=view, canvas_height=autark_canvas_height(page, node_id, view))


def autark_canvas_height(page, node_id: str, view: int = 0) -> int | None:
    """How many CSS pixels high the page lays out the canvas of an Autark
    node's map number *view*, which a camera's ``zoom`` is turned at; None when
    the node has no such canvas."""
    return page.evaluate(
        "(id) => document.getElementById('autk-grammar-map-' + id)?.clientHeight ?? null",
        autark_view_element(node_id, view),
    )


def _view_angles(view: dict) -> tuple[float, float, float]:
    """How far *view*'s eye is from the point it looks at, and its pitch from
    straight down and its bearing clockwise from north, in degrees."""
    eye, look = view["eye"], view["lookAt"]
    dx, dy, dz = look[0] - eye[0], look[1] - eye[1], look[2] - eye[2]
    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    pitch = math.degrees(math.acos(max(-1.0, min(1.0, -dz / distance)))) if distance else 0.0
    bearing = math.degrees(math.atan2(dx, dy)) % 360
    return distance, pitch, bearing


def true_up(pitch: float, bearing: float) -> list[float]:
    """The up direction autk-grammar's ``applyCamera`` gives a view *pitch*
    degrees from straight down, facing *bearing* degrees clockwise from north:
    across its line of sight, toward the far side of the view,
    ``(cos p sin b, cos p cos b, sin p)``."""
    p, b = math.radians(pitch), math.radians(bearing)
    return [math.cos(p) * math.sin(b), math.cos(p) * math.cos(b), math.sin(p)]


#: The width of the world a web map shows at zoom 0 in one tile of 256 pixels,
#: in the units of a workspace's CRS: 2 pi times the earth's radius of
#: 6,378,137 m in the Mercator CRSs, 360 degrees in longitude and latitude.
ZOOM_WORLD_WIDTHS = {"EPSG:3395": 2 * math.pi * 6378137, "EPSG:3857": 2 * math.pi * 6378137, "EPSG:4326": 360.0}


def crs_scale(crs: str, x: float, y: float) -> float:
    """How far a step to the east goes in *crs* at (*x*, *y*), its own
    coordinates, for each meter the same step goes in Web Mercator: autk-core's
    ``crsScaleAt``, the scale the grammar gives the world of any CRS but
    ``ZOOM_WORLD_WIDTHS``'. In a zone of UTM it is about the cosine of the
    latitude."""
    from pyproj import Transformer

    step = 1e-3
    lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(x, y)
    (x0, x1), (y0, y1) = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform([lon, lon + step], [lat, lat])
    return math.hypot(x1 - x0, y1 - y0) / (6378137 * math.radians(step))


def zoom_distance(zoom: float, scale: dict, at: Sequence[float] | None = None) -> float | None:
    """How far autk-grammar's ``applyCamera`` puts the eye from the point it
    looks at for a camera's *zoom*: the world's width a web map shows at that
    zoom in 2^zoom tiles of 256 pixels, over those pixels, times the pixels of
    the canvas's height that the view's field of view spans. *scale* is what
    the zoom was turned at, as a map's view hands it on (``zoomScale``): the
    canvas's height in CSS pixels, the camera's vertical field of view in
    radians and the workspace's CRS. In a CRS of no ``ZOOM_WORLD_WIDTHS``, such
    as a zone of UTM, the world is as wide as in Web Mercator times the CRS's
    scale at the point looked at, *at*, x and y in that CRS; None without it."""
    world = ZOOM_WORLD_WIDTHS.get(scale["crs"])
    if world is None:
        if at is None:
            return None
        world = ZOOM_WORLD_WIDTHS["EPSG:3857"] * crs_scale(scale["crs"], *at)
    return world / (256 * 2 ** zoom) * scale["height"] / (2 * math.tan(scale["fovy"] / 2))


def _at_center(seen: dict, height: float) -> list[float]:
    """Where the ``center`` a map's camera writes lies, a longitude and a
    latitude, at *height*, in the places the map's view *seen* tells: in the
    workspace's CRS, from the map's origin."""
    from pyproj import Transformer

    crs = (seen.get("zoomScale") or {}).get("crs", "EPSG:3395")
    place = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(*json.loads(seen["center"]))
    return [at - start for at, start in zip(place, seen["origin"])] + [height]


def _turn_problem(node_id: str, framed: list, turned: list, *, first: int = 0,
                  canvas_height: int | None = None) -> str | None:
    """Why a map its camera turns does not stand where the camera puts its
    framed view (*framed*, each map's view before the turn; *turned*, after),
    or None when each does. *first* is the place of the first of them among
    the node's maps. A zoom puts the eye as far as ``zoom_distance`` says at
    the scale it was turned at, which the view hands on (``zoomScale``), and
    whose height is the one the page lays the map's canvas out at
    (*canvas_height*, ``autark_canvas_height``). A ``center`` is what the view
    looks at, whatever the framed one does."""
    problems = []
    for index, (before, after) in enumerate(zip(framed, turned), start=first):
        if not before or not after or not after.get("camera"):
            continue
        zoom, pitch, bearing = json.loads(after["camera"])
        pitch, bearing = pitch or 0, (bearing or 0) % 360
        high = before["eye"][2] - before["lookAt"][2]
        scale = after.get("zoomScale")
        if zoom is not None and not scale:
            problems.append(f"map {index}'s view hands on no scale its zoom {zoom} was turned at (zoomScale)")
            continue
        if zoom is not None and scale["height"] != canvas_height:
            problems.append(f"map {index}'s zoom {zoom} was turned at a canvas {scale['height']} pixels high, which "
                            f"the page lays out {canvas_height} high")
            continue
        # The place looked at, in the workspace's CRS: a view counts its places from the map's origin.
        at = [look + start for look, start in zip(after["lookAt"][:2], after["origin"])] if after.get("origin") else None
        far = zoom_distance(zoom, scale, at) if zoom is not None else high
        if far is None:
            problems.append(f"map {index}'s workspace is in {scale['crs']} and its view hands on no origin, so this "
                            f"check does not know how far zoom {zoom} puts the eye")
            continue
        distance, at_pitch, at_bearing = _view_angles(after)
        apart = lambda a, b: max(abs(x - y) for x, y in zip(a, b))  # noqa: E731
        center = after.get("center")
        looks_at = _at_center(after, before["lookAt"][2]) if center else before["lookAt"]
        if apart(after["lookAt"], looks_at) > TURNED_SAME_VIEW * far:
            problems.append(f"map {index} looks at {after['lookAt']}, "
                            + (f"not at its center {center}, {looks_at}" if center else f"framed at {looks_at}"))
        if abs(distance - far) > TURNED_SAME_VIEW * far:
            problems.append(f"map {index}'s eye is {distance} from where it looks, not {far}")
        bearing_off = abs((at_bearing - bearing + 180) % 360 - 180)
        if abs(at_pitch - pitch) > TURNED_SAME_ANGLE or (pitch > TURNED_SAME_ANGLE and bearing_off > TURNED_SAME_ANGLE):
            problems.append(f"map {index} stands {at_pitch} degrees from straight down facing {at_bearing}, "
                            f"not {pitch} facing {bearing}")
        if apart(after["up"], true_up(pitch, bearing)) > TURNED_SAME_UP:
            problems.append(f"map {index}'s up is {after['up']}, not {true_up(pitch, bearing)}, across its line of "
                            f"sight toward the far side of the view, facing {bearing} degrees east of north")
    if not problems:
        return None
    return f"Autark node {node_id}: its camera did not turn the view it was framed at: " + "; ".join(problems)


def _unframed(who: str, what: str, box: tuple, width: int, height: int, *, min_span: float) -> str | None:
    """Why *box*, that of *what* on a map's canvas of *width* by *height*
    pixels, is not framed there, or None when it is (``autark_map_framing``)."""
    left, top, right, bottom = box
    axes = {
        "across": ((right - left) / width, left > 0 and right < width),
        "down": ((bottom - top) / height, top > 0 and bottom < height),
    }
    if any(span >= min_span and clear for span, clear in axes.values()):
        return None
    spans = max(span for span, _ in axes.values())
    why = (f"a speck under {min_span:.0%} of it" if spans < min_span
           else "cut by the canvas's edges on every side it fills")
    return (
        f"{who}: {what} spans "
        f"{axes['across'][0]:.0%} of the canvas across and {axes['down'][0]:.0%} down "
        f"(box {box} in {width}x{height}), {why}, so the map did not open "
        f"framed on its layers"
    )


def _tiles_framing(who: str, seen: list, size: list[int] | None, tiles: Sequence[Tile], *, min_span: float) -> str | None:
    """Why the box of *tiles*, of the photo a map is drawn over, is not framed
    on the map's canvas of *size*, a width and a height, at the view it has now
    (*seen*, a list of that view alone), or None when it is."""
    if not (seen and seen[0] and size):
        return f"{who}: the page tells no view of its map"
    width, height = size
    shown, edges = MapView.standing(seen[0], width, height), [tile.metres for tile in tiles]
    left, top = shown.pixel(min(edge[0] for edge in edges), max(edge[3] for edge in edges))
    right, bottom = shown.pixel(max(edge[2] for edge in edges), min(edge[1] for edge in edges))
    box = tuple(round(min(max(place, 0), most)) for place, most in
                ((left, width), (top, height), (right, width), (bottom, height)))
    return _unframed(who, "the box of its photo's tiles that the dataflow reads", box, width, height, min_span=min_span)


def _drawing_framing(page, element: str, who: str | None = None, *, min_span: float, timeout: float) -> str | None:
    """Why the drawing of an Autark map, at the view it has now, is not framed
    on what it draws, or None when it is (``autark_map_framing``). *element*
    follows ``autk-grammar-map-`` in its canvas's id, and *who* names the map
    (the node, by default)."""
    import base64

    from PIL import Image, ImageChops

    who = who or f"Autark node {element}"
    deadline = time.monotonic() + timeout / 1000
    while True:
        problem = None
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, element)
        if not url:
            problem = f"{who} has no map canvas"
        else:
            image = Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")
            width, height = image.size
            # A pixel is drawn when one of its channels is more than 8 off the corner's.
            channels = ImageChops.difference(image, Image.new("RGB", image.size, image.getpixel((0, 0)))).split()
            moved = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
            box = moved.point(lambda v: 255 if v > 8 else 0).getbbox()
            if not box:
                problem = (f"{who}: its {width}x{height} map canvas is one colour, "
                           f"so it drew nothing to frame")
            else:
                problem = _unframed(who, "its map's drawing", box, width, height, min_span=min_span)
        if problem is None or time.monotonic() >= deadline:
            return problem
        page.wait_for_timeout(500)


def _luminance(colour) -> float:
    red, green, blue = colour
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _raster_cell_colours(png: bytes, rows: int, columns: int):
    """``(colours, box)``: the colour an Autark map draws at the center of each
    cell of a raster that fills its drawing, north row first, and the
    drawing's box; or ``(None, why)``. The drawing is the box of the pixels
    that differ from the canvas's top-left corner, as ``autark_map_framing``
    finds it, split into *rows* by *columns* cells; a cell's colour is the
    median of each channel over 5 by 5 pixels at its center."""
    from PIL import Image, ImageChops

    image = Image.open(BytesIO(png)).convert("RGB")
    channels = ImageChops.difference(image, Image.new("RGB", image.size, image.getpixel((0, 0)))).split()
    moved = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    box = moved.point(lambda v: 255 if v > 8 else 0).getbbox()
    if not box:
        return None, f"its {image.size[0]}x{image.size[1]} map canvas is one colour"
    left, top, right, bottom = box
    width, height = (right - left) / columns, (bottom - top) / rows
    if min(width, height) < 10:
        return None, f"its drawing, box {box}, is too small to hold {rows} by {columns} cells"
    colours = []
    for row in range(rows):
        line = []
        for column in range(columns):
            x, y = int(left + (column + 0.5) * width), int(top + (row + 0.5) * height)
            patch = [image.getpixel((x + dx, y + dy)) for dx in range(-2, 3) for dy in range(-2, 3)]
            line.append(tuple(sorted(pixel[channel] for pixel in patch)[12] for channel in range(3)))
        colours.append(line)
    return colours, box


def assert_raster_cells_follow_their_values(
    page, node_id: str, values, *, timeout: float = 30000, attach_as: str = "",
) -> None:
    """Assert an Autark map draws a raster's cells in colours that follow
    their values on a sequential scheme that darkens as values grow (such as
    ``interpolateReds``), the raster filling the map's drawing.

    *values* holds the cells, north row first. Cells with one value share a
    colour (each channel within 6), cells with different values do not, and a
    cell with a higher value is darker (lower luminance). So a raster drawn as
    one flat colour, or with its cells in another order, fails. Read in the
    frame that renders the map, as captures read it.
    """
    import base64

    rows, columns = len(values), len(values[0])
    cells = [(values[row][column], (row, column)) for row in range(rows) for column in range(columns)]
    deadline = time.monotonic() + timeout / 1000
    png, problem = None, None
    while True:
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, node_id)
        if not url:
            problem = "it has no map canvas"
        else:
            png = base64.b64decode(url.split(",", 1)[1])
            colours, box = _raster_cell_colours(png, rows, columns)
            problem = box if colours is None else None
            if colours is not None:
                colour = {place: colours[place[0]][place[1]] for _value, place in cells}
                for value, place in cells:
                    for other, other_place in cells:
                        apart = max(abs(a - b) for a, b in zip(colour[place], colour[other_place]))
                        if value == other and apart > 6:
                            problem = f"cells {place} and {other_place} hold {value} but are drawn {colour[place]} and {colour[other_place]}"
                        elif value < other and _luminance(colour[place]) <= _luminance(colour[other_place]):
                            problem = (f"cell {place} holds {value}, less than {other} at {other_place}, but is drawn "
                                       f"{colour[place]}, no lighter than {colour[other_place]}")
                if problem:
                    problem += f" (every cell, north row first: {colours}, drawing box {box})"
        if problem is None or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(500)
    if problem and attach_as and png:
        allure.attach(png, name=f"{attach_as}: canvas pixels", attachment_type=allure.attachment_type.PNG)
    assert problem is None, f"Autark node {node_id}: {problem}, so the raster's cells are not drawn by their values {values}"


def _darkest_raster_cells(png: bytes, rows: int, columns: int):
    """``(cells, box)``: the cells, ``(row, column)`` with the north row and
    the west column 0, that hold the darkest pixels of an Autark map whose
    drawing a raster of *rows* by *columns* fills, and the drawing's box; or
    ``(None, why)``. The drawing is the box of the pixels that differ from the
    canvas's top-left corner, as ``_raster_cell_colours`` finds it, and a
    pixel's darkness is its luminance (``_luminance``)."""
    import numpy as np
    from PIL import Image, ImageChops

    image = Image.open(BytesIO(png)).convert("RGB")
    channels = ImageChops.difference(image, Image.new("RGB", image.size, image.getpixel((0, 0)))).split()
    moved = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    box = moved.point(lambda v: 255 if v > 8 else 0).getbbox()
    if not box:
        return None, f"its {image.size[0]}x{image.size[1]} map canvas is one colour"
    luminance = np.asarray(image.crop(box), dtype=float) @ np.array([0.2126, 0.7152, 0.0722])
    height, width = luminance.shape
    darkest = zip(*np.nonzero(luminance == luminance.min()))
    return {(int(y) * rows // height, int(x) * columns // width) for y, x in darkest}, box


def assert_raster_darkest_in(
    page, node_id: str, rows: int, columns: int, cells, *, timeout: float = 30000, attach_as: str = "",
) -> None:
    """Assert the darkest pixels an Autark map draws lie in *cells*,
    ``(row, column)`` pairs with the north row and the west column 0, of a
    raster of *rows* by *columns* that fills the map's drawing, on a
    sequential scheme that darkens as values grow (such as
    ``interpolateReds``): *cells* are the cells that hold its greatest value.

    autk-map samples a raster linearly, so the darkest of its pixels is at the
    center of a greatest cell; a layer drawn over the raster in a lighter
    colour than the scheme's darkest, such as roads, leaves it so. A raster
    drawn by another band, on another grid or upside down puts it elsewhere.
    Read in the frame that renders the map, as captures read it.
    """
    import base64

    wanted = {tuple(cell) for cell in cells}
    deadline = time.monotonic() + timeout / 1000
    png, problem = None, None
    while True:
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, node_id)
        if not url:
            problem = "it has no map canvas"
        else:
            png = base64.b64decode(url.split(",", 1)[1])
            found, box = _darkest_raster_cells(png, rows, columns)
            if found is None:
                problem = box
            elif not found <= wanted:
                problem = (f"its darkest pixels lie in the cells {sorted(found)}, not only in {sorted(wanted)} "
                           f"(drawing box {box}, {rows} rows by {columns} columns)")
            else:
                problem = None
        if problem is None or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(500)
    if problem and attach_as and png:
        allure.attach(png, name=f"{attach_as}: canvas pixels", attachment_type=allure.attachment_type.PNG)
    assert problem is None, f"Autark node {node_id}: {problem}, so the raster's greatest cells are not drawn darkest"


# An Autark node's drawing (its map canvas or plot div) and the content mount it
# is shown in, in layout pixels, which the canvas zoom does not scale; then the
# drawing's and the port markers' horizontal extents on screen.
_AUTK_DRAWING_FIT_JS = """(id) => {
    const map = document.getElementById('autk-grammar-map-' + id);
    const first = map || document.getElementById('autk-grammar-plot-' + id);
    if (!first) return null;
    // A node of several views draws them in a grid of panes, which fills the
    // body as one view does, each view filling its own pane.
    const grid = first.closest('[data-curio-autk-views]');
    const drawing = grid || first;
    const panes = grid ? [...grid.querySelectorAll('[data-curio-autk-pane]')].map((pane) => {
        const view = pane.firstElementChild;
        return {
            pane: pane.dataset.curioAutkPane,
            size: [pane.clientWidth, pane.clientHeight],
            drawing: view ? [view.offsetWidth, view.offsetHeight] : null,
        };
    }) : [];
    const mount = drawing.closest('.curio-content-mount');
    const node = drawing.closest('.react-flow__node');
    const box = drawing.getBoundingClientRect();
    const markers = node ? [...node.querySelectorAll('[data-curio-port-marker]')].map((m) => {
        const r = m.getBoundingClientRect();
        return {side: m.dataset.curioPortMarker, x: [r.left, r.right]};
    }) : [];
    return {
        kind: grid ? 'views' : map ? 'map' : 'plot',
        drawing: [drawing.offsetWidth, drawing.offsetHeight],
        body: mount ? [mount.clientWidth, mount.clientHeight] : null,
        x: [box.left, box.right],
        markers,
        panes,
    };
}"""


def assert_autark_drawing_fits(page, node_id: str, *, timeout: float = 5000) -> None:
    """Assert an Autark node's map or plot fills its node body, clear of the markers.

    The body is the content mount, which fills the editor pane; the node body
    keeps that pane clear of the port markers (#631, #668), which once covered
    a map's edge or a plot's axis. A drawing taller than the body runs on under the
    node's footer, where it cannot be seen or picked, and a map is then centred
    below the middle of what shows (#534). A node with no drawing is left to
    the checks that expect one. A node of several views is held to the same
    rule twice: its grid of panes fills the body, and each view fills its pane.
    """
    deadline = time.monotonic() + timeout / 1000
    while True:
        fit = page.evaluate(_AUTK_DRAWING_FIT_JS, node_id)
        if fit is None:
            return
        assert fit["body"] is not None, (
            f"Autark node {node_id}: its {fit['kind']} is not in a content mount, so "
            f"nothing keeps it clear of the port markers"
        )
        shown = min(fit["body"]) > 0
        fits = shown and all(abs(d - b) <= 1 for d, b in zip(fit["drawing"], fit["body"]))
        if fits or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(250)
    (dw, dh), (bw, bh) = fit["drawing"], fit["body"]
    assert shown, f"Autark node {node_id}: its {fit['kind']} is in an output tab that is not shown"
    assert fits, (
        f"Autark node {node_id}: its {fit['kind']} is {dw}x{dh} px in a {bw}x{bh} px "
        f"node body, so it does not fill the body"
        + (f" and {dh - bh} px of it are hidden" if dh > bh else "")
    )
    unfilled = [pane for pane in fit.get("panes") or []
                if not pane["drawing"] or not all(abs(d - s) <= 1 for d, s in zip(pane["drawing"], pane["size"]))]
    assert not unfilled, (
        f"Autark node {node_id}: views that do not fill their panes: "
        + "; ".join(f"{pane['pane']} is {pane['drawing']} px in a {pane['size']} px pane" for pane in unfilled)
    )
    assert fit["markers"], (
        f"Autark node {node_id}: no port markers found, so nothing shows they clear its {fit['kind']}"
    )
    left, right = fit["x"]
    covered = {
        m["side"]: round(min(right, m["x"][1]) - max(left, m["x"][0]), 1)
        for m in fit["markers"]
        if min(right, m["x"][1]) - max(left, m["x"][0]) > 0
    }
    assert not covered, (
        f"Autark node {node_id}: the port markers cover its {fit['kind']} "
        f"(screen px per marker: {covered})"
    )


# Every Vega-Lite chart on the canvas: the pane its node shows it in (the output
# mount, which scrolls), what the pane holds (the chart, and any controls bound
# under it), and the chart's canvas, in layout pixels, which the canvas zoom does
# not scale.
_VEGA_PANES_JS = """() => [...document.querySelectorAll('.react-flow__node .curio-vega-mount')].map((pane) => {
    const canvas = pane.querySelector('canvas');
    return {
        node: pane.id.replace(/^vega/, ''),
        pane: [pane.clientWidth, pane.clientHeight],
        content: [pane.scrollWidth, pane.scrollHeight],
        canvas: canvas ? [canvas.offsetWidth, canvas.offsetHeight] : null,
    };
})"""


def _past_the_pane(pane: dict) -> str:
    (pw, ph), (cw, ch) = pane["pane"], pane["content"]
    edges = [f"{cw - pw} px past the right edge" if cw > pw else "",
             f"{ch - ph} px past the bottom" if ch > ph else ""]
    return (
        f"node {pane['node']}: {cw}x{ch} px of chart (canvas {pane['canvas']}) in a {pw}x{ph} px pane, "
        + " and ".join(e for e in edges if e)
    )


def assert_vega_charts_fit(page, where: str, node_ids, *, every: bool = True, timeout: float = 5000) -> None:
    """Assert every Vega-Lite chart on the canvas shows whole in its node: the
    pane it is drawn in scrolls neither way, so nothing runs past the node's
    right or bottom edge.

    A chart whose spec sets its own size keeps it, with its axes, title and
    legend around it (#1097), so its node must be big enough for all of them.
    *node_ids* are the dataflow's Vega-Lite nodes: each must have a pane that is
    shown, so a chart that never showed cannot pass. With ``every=False`` only
    they are checked, for a test that adds charts of its own beside a shipped
    dataflow's. *where* names the dataflow in the message, which names each
    chart that runs past its node and by how much.
    """
    deadline = time.monotonic() + timeout / 1000
    while True:
        panes = {pane["node"]: pane for pane in page.evaluate(_VEGA_PANES_JS)
                 if every or pane["node"] in node_ids}
        past = [pane for pane in panes.values()
                if pane["content"][0] > pane["pane"][0] or pane["content"][1] > pane["pane"][1]]
        if not past or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(250)
    missing = [node for node in node_ids if node not in panes]
    hidden = [node for node in node_ids if node in panes and min(panes[node]["pane"]) <= 0]
    problems = [_past_the_pane(pane) for pane in past]
    if missing:
        problems.append(f"no chart pane for the Vega-Lite nodes {missing}")
    if hidden:
        problems.append(f"the chart pane of {hidden} is not shown")
    assert not problems, (
        f"{where}: {len(past)} of {len(panes)} Vega-Lite charts run past their node. " + "; ".join(problems)
    )


# An init script, for a page before it loads: keeps every Vega view by the
# element it draws in, as ``window.__curioVegaViews["vega" + node id]``, from
# the moment useVega.ts sets the charts' Vega module on the window. The checks
# below read a chart through its view. A page that already traps the module
# keeps its own trap.
KEEP_VEGA_VIEWS_INIT = """(() => {
    if (Object.getOwnPropertyDescriptor(window, "__curio_vega")) return;
    let vega;
    const keep = (module) => {
        if (!module || !module.View || module.View.prototype.__curioKeepsViews) return;
        const initialize = module.View.prototype.initialize;
        module.View.prototype.initialize = function (element, ...rest) {
            const id = typeof element === "string" ? element.replace(/^#/, "") : element && element.id;
            if (id) (window.__curioVegaViews = window.__curioVegaViews || {})[id] = this;
            return initialize.call(this, element, ...rest);
        };
        module.View.prototype.__curioKeepsViews = true;
    };
    Object.defineProperty(window, "__curio_vega", {
        configurable: true,
        get() { return vega; },
        set(module) { vega = module; keep(module); },
    });
})();"""

_NO_KEPT_VIEW = "add KEEP_VEGA_VIEWS_INIT to the page before it loads"

# A chart's plot as its view lays it out now: the view's width and height
# signals, which size the plot, its root group's box, which Vega draws them as,
# and the size of the mount it draws in. With *settle*, the view runs twice
# first: with resize: true each run lays the chart out again, as a hover does.
_VEGA_PLOT_JS = """async ([id, settle]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    const mount = document.getElementById("vega" + id);
    if (!view || !mount) return null;
    if (settle) {
        await view.runAsync();
        await view.runAsync();
    }
    const root = view.scenegraph().root;
    const group = (root && root.items && root.items[0]) || {};
    return {
        plot: [view.width(), view.height()],
        group: [group.width ?? null, group.height ?? null],
        mount: [mount.clientWidth, mount.clientHeight],
    };
}"""


def vega_plot(page, node_id: str, *, settle: bool = False) -> dict:
    """Chart *node_id*'s plot, its group's box and its mount, as its view lays
    it out now; with *settle*, once the view has run twice more."""
    plot = page.evaluate(_VEGA_PLOT_JS, [node_id, settle])
    assert plot, f"chart {node_id} has no kept view: {_NO_KEPT_VIEW}"
    return plot


def _plot_and_group(plot: dict) -> tuple:
    return tuple(plot["plot"]), tuple(plot["group"])


def settled_vega_plot(page, node_id: str, *, reads: int = 5, timeout_s: float = 30) -> dict:
    """Chart *node_id*'s plot once it holds still: the same plot and group box
    in *reads* reads in a row, 200 ms apart, read without running the view."""
    seen: list[dict] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        seen.append(vega_plot(page, node_id))
        last = seen[-reads:]
        if len(last) == reads and all(_plot_and_group(p) == _plot_and_group(seen[-1]) for p in last):
            return seen[-1]
        page.wait_for_timeout(200)
    raise AssertionError(
        f"chart {node_id}'s plot never held still for {reads} reads in {timeout_s:.0f} s: "
        + "; ".join(f"{p['plot'][0]}x{p['plot'][1]}" for p in seen[-reads:])
    )


# Where the pointer goes over a chart, in window coordinates: *rows* rows of
# *perRow* points across its canvas, each row the other way from the one
# before, the way a hand waves the pointer over a chart, then the middles of up
# to *marks* of its marks of type *marktype*, spread across them, from the
# view's scene graph as it is now (an item's bounds are in its group's
# coordinates, and the canvas draws the root group at the view's origin plus
# its padding, scaled as the canvas is: the canvas zooms with the dataflow).
# Only points the canvas shows, inside the window and not under another
# element, so every move lands on the chart.
_VEGA_POINTER_PATH_JS = """([id, rows, perRow, marktype, marks]) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    const canvas = document.querySelector(`#vega${id} canvas`);
    if (!view || !canvas || !canvas.offsetWidth || !canvas.offsetHeight) return null;
    const box = canvas.getBoundingClientRect();
    const shown = ([x, y]) => x >= 0 && y >= 0 && x < window.innerWidth && y < window.innerHeight
        && document.elementFromPoint(x, y) === canvas;
    const sweep = [];
    for (let r = 0; r < rows; r += 1) {
        const y = box.top + box.height * (r + 0.5) / rows;
        for (let c = 0; c < perRow; c += 1) {
            const k = r % 2 === 0 ? c : perRow - 1 - c;
            sweep.push([box.left + box.width * (k + 0.5) / perRow, y]);
        }
    }
    const sx = box.width / canvas.offsetWidth, sy = box.height / canvas.offsetHeight;
    const pad = view.padding(), origin = view.origin();
    const middles = [];
    const visit = (mark, dx, dy) => {
        if (!mark) return;
        if (mark.marktype === marktype && mark.role === "mark") {
            for (const item of mark.items || []) {
                const b = item.bounds;
                if (!b || !(b.x2 >= b.x1) || !(b.y2 >= b.y1)) continue;
                middles.push([box.left + (pad.left + origin[0] + dx + (b.x1 + b.x2) / 2) * sx,
                              box.top + (pad.top + origin[1] + dy + (b.y1 + b.y2) / 2) * sy]);
            }
            return;
        }
        if (mark.marktype === "group") {
            for (const group of mark.items || []) {
                for (const child of group.items || []) visit(child, dx + (group.x || 0), dy + (group.y || 0));
            }
        }
    };
    visit(view.scenegraph().root, 0, 0);
    middles.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const step = Math.max(1, Math.floor(middles.length / Math.max(1, marks)));
    const onMarks = middles.filter((_, k) => k % step === 0).slice(0, marks);
    return { sweep: sweep.filter(shown), marks: onMarks.filter(shown), drawn: middles.length };
}"""

# A point in the window beside the chart's canvas, off the chart.
_BESIDE_VEGA_CHART_JS = """(id) => {
    const canvas = document.querySelector(`#vega${id} canvas`);
    if (!canvas) return null;
    const box = canvas.getBoundingClientRect();
    const middle = [box.left + box.width / 2, box.top + box.height / 2];
    for (const [x, y] of [[box.left - 24, middle[1]], [box.right + 24, middle[1]],
                          [middle[0], box.bottom + 24], [middle[0], box.top - 24]]) {
        if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight) continue;
        const el = document.elementFromPoint(x, y);
        if (el && el !== canvas) return [x, y];
    }
    return null;
}"""


def move_pointer_over_vega_chart(page, node_id: str, *, rows: int = 5, per_row: int = 10,
                                 marktype: str = "symbol", marks: int = 10) -> dict:
    """Move the pointer over chart *node_id* as a person does: across its canvas
    in a zigzag, *rows* rows of *per_row* points over its marks and the space
    between them, then onto *marks* of its marks of type *marktype* one after
    another, then off the chart. Returns how many points it moved through, of
    each kind, and how many such marks the chart draws. The chart must be on
    screen."""
    path = page.evaluate(_VEGA_POINTER_PATH_JS, [node_id, rows, per_row, marktype, marks])
    assert path, f"chart {node_id} has no kept view or no canvas: {_NO_KEPT_VIEW}"
    assert path["sweep"], f"no point of chart {node_id}'s canvas is in the window and uncovered"
    for x, y in path["sweep"]:
        page.mouse.move(x, y, steps=3)
    for x, y in path["marks"]:
        page.mouse.move(x, y, steps=3)
        page.wait_for_timeout(50)
    beside = page.evaluate(_BESIDE_VEGA_CHART_JS, node_id)
    assert beside, f"no point beside chart {node_id}'s canvas is in the window"
    page.mouse.move(*beside, steps=3)
    return {"sweep": len(path["sweep"]), "marks": len(path["marks"]), "drawn": path["drawn"]}


def assert_vega_plot_holds_under_the_pointer(page, node_id: str, where: str, *, passes: int = 2) -> dict:
    """Assert chart *node_id* keeps its plot while the pointer moves over it.

    A fitted chart is laid out again on every update, and a hover is one, so a
    layout that does not hold shrinks the chart under the pointer. Once the
    chart holds still, after each of *passes* passes of the pointer over it
    (move_pointer_over_vega_chart) its plot and group box must equal that first
    read, and that plot must fill at least half its mount each way, so a chart
    that shrank before the pointer came cannot pass. The chart must be on
    screen. Returns the reads.
    """
    before = settled_vega_plot(page, node_id)
    (width, height), (mount_w, mount_h) = before["plot"], before["mount"]
    afters = []
    for k in range(passes):
        moved = move_pointer_over_vega_chart(page, node_id)
        after = vega_plot(page, node_id, settle=True)
        afters.append({**after, "pass": k + 1, **moved})
    changed = [a for a in afters if _plot_and_group(a) != _plot_and_group(before)]
    assert not changed, (
        f"{where}: chart {node_id}'s plot changed size under the pointer. Before: plot "
        f"{width}x{height}, group {before['group'][0]}x{before['group'][1]}, mount {mount_w}x{mount_h}. "
        + "; ".join(f"after pass {a['pass']} ({a['sweep']} points across it, {a['marks']} of its "
                    f"{a['drawn']} marks): plot {a['plot'][0]}x{a['plot'][1]}, "
                    f"group {a['group'][0]}x{a['group'][1]}" for a in afters)
    )
    assert width >= mount_w / 2 and height >= mount_h / 2, (
        f"{where}: chart {node_id}'s plot is {width}x{height} in a {mount_w}x{mount_h} mount: less than half of "
        f"it each way, so it shrank before the pointer came"
    )
    return {"before": before, "after": afters}


# The lines of a chart's title, subtitle and axis titles as its view draws
# them: each line's text, how wide Vega measures it whole in its font (with
# vega.textMetrics, as Vega measures it when it cuts a text; the limit set to 0,
# or Vega would measure the line already cut), and the limit Vega cuts it at, 0
# for none. Vega cuts a line as wide as its limit or wider.
_VEGA_TITLES_JS = """(id) => {
    const view = (window.__curioVegaViews || {})["vega" + id];
    const vega = window.__curio_vega;
    if (!view || !vega || !vega.textMetrics) return null;
    const roles = {"axis-title": "axis title", "title-text": "title", "title-subtitle": "subtitle"};
    const lines = [];
    const visit = (mark) => {
        if (!mark) return;
        if (mark.marktype === "text" && roles[mark.role]) {
            for (const item of mark.items || []) {
                for (const line of Array.isArray(item.text) ? item.text : [item.text]) {
                    const text = line == null ? "" : String(line).trim();
                    if (!text) continue;
                    lines.push({
                        what: roles[mark.role],
                        text,
                        width: vega.textMetrics.width({...item, limit: 0}, text),
                        limit: +item.limit || 0,
                    });
                }
            }
            return;
        }
        for (const group of mark.items || []) for (const child of group.items || []) visit(child);
    };
    visit(view.scenegraph().root);
    return lines;
}"""


def assert_vega_titles_whole(page, where: str, node_ids, *, timeout: float = 5000) -> None:
    """Assert no Vega-Lite chart of *node_ids* cuts its title, subtitle or an
    axis title short: Vega measures each line narrower than the limit it cuts
    it at.

    A fitted chart's titles are limited to its plot's length
    (``vegaSpecSizing.ts``), so a node too small for a title shows it cut with
    an ellipsis, and an example gives its node the room. A node that drew no
    chart (no canvas) has no title to cut. Reads the charts' kept views
    (KEEP_VEGA_VIEWS_INIT). *where* names the dataflow in the message.
    """
    deadline = time.monotonic() + timeout / 1000
    while True:
        problems = []
        for node_id in node_ids:
            lines = page.evaluate(_VEGA_TITLES_JS, node_id)
            if lines is None:
                if page.locator(f"#vega{node_id} canvas").count():
                    problems.append(f"chart {node_id} has no kept view: {_NO_KEPT_VIEW}")
                continue
            problems += [
                f"chart {node_id}'s {line['what']} {line['text']!r} is {line['width']:.0f} px wide, "
                f"cut at {line['limit']:.0f} px"
                for line in lines if line["limit"] > 0 and line["width"] >= line["limit"]
            ]
        if not problems or time.monotonic() >= deadline:
            break
        page.wait_for_timeout(250)
    assert not problems, f"{where}: a Vega-Lite chart cuts a title short. " + "; ".join(problems)


# Each shown node's editor panes (NodeEditor's Tab.Content, the first one in the
# node; an output can hold its own) and its port markers, on screen.
_EDITOR_PANES_JS = """() => [...document.querySelectorAll('.react-flow__node')].map((node) => {
    const rect = (el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 ? [r.left, r.top, r.right, r.bottom] : null;
    };
    const panes = node.querySelector('.tab-content');
    return {
        id: node.dataset.id,
        panes: panes ? rect(panes) : null,
        markers: [...node.querySelectorAll('[data-curio-port-marker]')]
            .map((m) => ({side: m.dataset.curioPortMarker, box: rect(m)}))
            .filter((m) => m.box),
    };
})"""


def assert_editor_panes_clear_of_markers(page, *, expect_some: bool = True) -> None:
    """Assert no port marker covers any part of a node's editor panes.

    The panes (code, grammar, widgets, provenance, output) sit in the node
    body, which is inset from the node's edges further than the markers reach
    (#668). ``expect_some`` asserts at least one node with a marker was
    measured, so a dataflow whose editors never showed cannot pass.
    """
    nodes = page.evaluate(_EDITOR_PANES_JS)
    measured = [n for n in nodes if n["panes"] and n["markers"]]
    covered = {}
    for n in measured:
        left, top, right, bottom = n["panes"]
        for m in n["markers"]:
            m_left, m_top, m_right, m_bottom = m["box"]
            width = min(right, m_right) - max(left, m_left)
            height = min(bottom, m_bottom) - max(top, m_top)
            if width > 0 and height > 0:
                covered[f"{n['id']} {m['side']}"] = round(width, 1)
    assert not expect_some or measured, (
        "No node shows both editor panes and a port marker, so nothing shows the markers clear them"
    )
    assert not covered, (
        f"The port markers cover the editor panes (screen px across, per node and marker: {covered})"
    )


def assert_vega_node_empty_state(page, node_id: str, reason: str, *, timeout: float = 30000) -> None:
    """Assert a VIS_VEGA node explains why it has nothing to draw.

    The counterpart to ``assert_vega_canvas_rendered``: some specs cannot be
    drawn at all, and the node is supposed to say so in its body rather than
    leave a blank rectangle behind (#224). ``useVega`` marks the container with
    ``data-curio-node-empty="<reason>"``, so the assertion is on the reason
    rather than merely on the presence of some text.
    """
    marker = page.locator(f'#vega{node_id}[data-curio-node-empty="{reason}"]')
    marker.wait_for(state="attached", timeout=timeout)
    assert marker.count() == 1, (
        f"Vega node {node_id}: expected the node body to report "
        f"{reason!r}, found nothing"
    )
    text = page.locator(f"#vega{node_id}").inner_text().strip()
    assert text, (
        f"Vega node {node_id}: reported {reason!r} but rendered no message for "
        f"the user to read"
    )


# How many opaque pixels of a Vega-Lite chart's canvas are each of *colors*,
# give or take.
_COLOR_PIXELS_JS = """([id, colors]) => {
    const canvas = document.querySelector(`#vega${id} canvas`);
    if (!canvas || !canvas.width || !canvas.height) return null;
    const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
    const targets = colors.map((hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)));
    const counts = targets.map(() => 0);
    for (let p = 0; p < data.length; p += 4) {
        if (data[p + 3] < 200) continue;
        targets.forEach((t, k) => {
            if (Math.abs(data[p] - t[0]) <= 12 && Math.abs(data[p + 1] - t[1]) <= 12
                && Math.abs(data[p + 2] - t[2]) <= 12) counts[k] += 1;
        });
    }
    return counts;
}"""


# The legend of a node's map, put first in a page script's body: autk-map puts
# a map's legend in its canvas's parent, under an id of that map's own,
# `autkMapLegend-<n>`. `mapLegend(id)` is the one legend beside the map's
# canvas, or null while there is none or more than one.
_MAP_LEGEND_JS = """const mapLegend = (id) => {
        const canvas = document.getElementById('autk-grammar-map-' + id);
        const legends = canvas && canvas.parentElement
            ? canvas.parentElement.querySelectorAll(':scope > [id^="autkMapLegend-"]') : [];
        return legends.length === 1 ? legends[0] : null;
    };"""

# The title of a node's map legend, which autk-map writes as the legend's
# first child.
_LEGEND_TITLE_JS = """(id) => {
    """ + _MAP_LEGEND_JS + """
    const heading = mapLegend(id)?.firstElementChild;
    return heading ? heading.textContent : null;
}"""


def _assert_legend_title(page, node_id: str, title: str) -> None:
    """The node's map legend is titled *title*, the layerRef's title,
    not the table the layer is read as."""
    deadline = time.time() + 15
    shown = None
    while time.time() < deadline:
        shown = page.evaluate(_LEGEND_TITLE_JS, node_id)
        if shown == title:
            return
        page.wait_for_timeout(250)
    assert shown == title, f"the map's legend reads {shown!r}, not {title!r}"


#: The minus sign d3's number format writes, U+2212.
MINUS_SIGN = chr(0x2212)

# The labels under a node's map legend, which autk-map writes as the texts of
# the legend's color bar, in order: a sequential scale's ends, and a diverging
# scale's ends and middle.
_LEGEND_LABELS_JS = """(id) => {
    """ + _MAP_LEGEND_JS + """
    const legend = mapLegend(id);
    return legend ? Array.from(legend.querySelectorAll("svg text"), (label) => label.textContent) : null;
}"""


def _legend_numbers(labels) -> list | None:
    """*labels* as numbers. autk-core formats them with d3, which writes a
    minus as U+2212 and groups thousands with commas."""
    try:
        return [float(label.replace(MINUS_SIGN, "-").replace(",", "")) for label in labels]
    except (AttributeError, TypeError, ValueError):
        return None


def _assert_legend_reads(page, node_id: str, numbers) -> None:
    """The node's map legend labels its color scale with *numbers*, in order:
    the ends of the layer's ``colorMapRange``, and its middle on a diverging
    scheme."""
    expected = [float(number) for number in numbers]
    deadline = time.time() + 15
    shown = None
    while time.time() < deadline:
        shown = page.evaluate(_LEGEND_LABELS_JS, node_id)
        if shown and _legend_numbers(shown) == expected:
            return
        page.wait_for_timeout(250)
    raise AssertionError(f"the map's legend reads {shown!r}, not {list(numbers)!r}")


# What a node's first map, or the map `view` of `[id, view]`, draws of its
# document's keys (autkMapState `mapDrawingOf`), among them the layer autk-map
# keeps the color scale of for its legend (`legend`, by its id, the layerRef's
# title) and that scale's labels (`scale`, the texts the legend writes under its
# color bar), which autk-map computes whether its legend shows or not.
_MAP_DRAWING_JS = "(named) => typeof window.__curio_mapDrawing === 'function' ? window.__curio_mapDrawing(...[named].flat()) : null"


def assert_map_scale(page, node_id: str, title: str, numbers=None, *, view: int = 0) -> None:
    """The node's map colors a layer by value on the scale autk-map keeps for
    its legend, shown or not: the layer titled *title*, the layerRef's title,
    not the table the layer is read as, and the labels autk-map computes for
    that scale (``scale``, which ``mapDrawingOf`` gives only for a layer
    colored by value), *numbers* in order when given (the ends of the layer's
    ``colorMapRange``, and its middle on a diverging scheme). Read from
    autk-map's own objects (``window.__curio_mapDrawing``), as a map whose
    ``showUi`` hides its legend draws no labels. *view* is the map's number in
    a node of several."""
    expected = None if numbers is None else [float(number) for number in numbers]
    deadline = time.time() + 15
    drawn = None
    while time.time() < deadline:
        drawn = page.evaluate(_MAP_DRAWING_JS, [node_id, view] if view else node_id)
        scale = drawn.get("scale") if drawn else None
        if drawn and drawn.get("legend") == title and isinstance(scale, list) and scale and (
                expected is None or _legend_numbers(scale) == expected):
            return
        page.wait_for_timeout(250)
    shown = {key: (drawn or {}).get(key) for key in ("legend", "scale")}
    raise AssertionError(
        f"the map's color scale is {shown!r}, not the labeled scale of a layer colored by value titled {title!r}"
        + ("" if numbers is None else f" over {list(numbers)!r}")
    )


# Whether autk-map shows its layer menu (`autkMapUi-<n>`) and its legend
# (`autkMapLegend-<n>`) beside a node's map: an element with that id in the
# canvas's parent, laid out and not hidden. Null while there is no canvas.
_MAP_CONTROLS_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    if (!canvas || !canvas.parentElement) return null;
    const shown = (prefix) => Array.from(canvas.parentElement.querySelectorAll(':scope > [id^="' + prefix + '"]'))
        .some((element) => {
            const style = getComputedStyle(element);
            const box = element.getBoundingClientRect();
            return style.display !== 'none' && style.visibility !== 'hidden' && box.width > 0 && box.height > 0;
        });
    return { menu: shown('autkMapUi-'), legend: shown('autkMapLegend-') };
}"""


def assert_map_legend(page, node_id: str, title: str, numbers=None, *, view: int = 0) -> None:
    """The node's map colors a layer by value on a scale titled *title*
    (``assert_map_scale``), and shows autk-map's layer menu and its legend,
    as a map that hides neither with ``showUi`` does: the legend titled
    *title*, the layerRef's title, and labelled with *numbers* in order when
    given. *view* is the map's number in a node of several."""
    assert_map_scale(page, node_id, title, numbers, view=view)
    element = autark_view_element(node_id, view)
    deadline = time.time() + 15
    shown = page.evaluate(_MAP_CONTROLS_JS, element)
    while shown != {"menu": True, "legend": True} and time.time() < deadline:
        page.wait_for_timeout(250)
        shown = page.evaluate(_MAP_CONTROLS_JS, element)
    assert shown == {"menu": True, "legend": True}, f"the map shows {shown!r}, not its layer menu and its legend"
    _assert_legend_title(page, element, title)
    if numbers is not None:
        _assert_legend_reads(page, element, numbers)
