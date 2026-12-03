"""The guide's scenes: for each, a setup off camera, the steps the camera
sees (through driver.Driver, each a real X event) and the named checks their
waits read, off camera.

* canvas (1280x752 CSS pixels): + New Dataflow; down the Tools panel, each
  button named by its tooltip; the Built-in palette, resting on each tile;
  the Agents palette, with the account's four agents already there; the
  File, View and Share menus, opened and closed with clicks.
* autark (1280x752): example 11 opened and run off camera, its load cut; the
  lowest bars of its height histogram brushed with a real pointer drag, and
  the map lighting those buildings.
* shadows (stills only, 1920x1200): example 24 opened and run off camera;
  each of its three maps (SCOUT's 3D buildings, the height mosaic and the
  summer shadow) framed by the app's own animated fit and taken as a 2x
  still with the box of its node.

What main's scenes did to open each example is kept (test_feature_tour_video.py:
the account's copy found through /api/projects, the dataflow's page opened,
Run All); every on-camera action goes through the driver.
"""

from __future__ import annotations

import time
from io import BytesIO

from .driver import BARE, HOLD_OPENED, HOLD_RESULT
from .driver import target as T

SCREEN_CSS = (1280, 752)
STILL_CSS = (1920, 1200)

NEW_DATAFLOW = 'button:has-text("+ New Dataflow")'
TRIGGER = '#{}-palette button[aria-haspopup="true"]'
MENU = 'button[aria-label="{} menu"]'
PROJECT_CARDS = '[data-curio-projects-scroll="true"] [data-project-id]'

#: ``() => [{id, label}]``: the Built-in palette's tiles a pointer can reach,
#: in the palette's order.
TILES_JS = r"""() => [...document.querySelectorAll('#builtin-palette [id^="tile-"]')].filter((el) => {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return false;
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return !!hit && (hit === el || el.contains(hit));
}).map((el) => ({id: el.id, label: el.getAttribute('aria-label') || el.id}))"""

#: ``() => [{coord, name}]``: the Agents palette's rows, in its order.
AGENTS_JS = r"""() => [...document.querySelectorAll('#agents-palette [data-agent-coord]')].map((row) => {
    const meta = row.querySelector('button');
    const first = meta ? (meta.innerText || '').split('\n')[0].trim() : '';
    return {coord: row.getAttribute('data-agent-coord'), name: first || row.getAttribute('data-agent-coord')};
})"""

#: ``() => {...}``: what the canvas has once a new dataflow is up.
CANVAS_JS = r"""() => {
    const count = (sel) => {
        const el = document.querySelector(sel);
        return el ? parseInt(((el.textContent || '').match(/\d+/) || ['-1'])[0], 10) : -1;
    };
    return {path: location.pathname, rail: !!document.querySelector('#tools-menu'), flow: !!window.__curio_reactFlow,
            builtin: count('#builtin-palette button[aria-haspopup="true"]'),
            agents: count('#agents-palette button[aria-haspopup="true"]')};
}"""

#: ``(region) => {tiles, agents} | null``: the open palette named *region*.
PALETTE_JS = r"""(region) => {
    const panel = [...document.querySelectorAll('[role="region"]')].find((el) => el.getAttribute('aria-label') === region);
    if (!panel || !panel.getClientRects().length) return null;
    return {tiles: panel.querySelectorAll('[id^="tile-"]').length, agents: panel.querySelectorAll('[data-agent-coord]').length};
}"""

#: ``(label) => bool``: the top bar's menu *label* is open, its panel shown.
MENU_JS = r"""(label) => {
    const button = document.querySelector(`button[aria-label="${label} menu"]`);
    if (!button || button.getAttribute('aria-expanded') !== 'true') return false;
    const panel = document.getElementById(button.getAttribute('aria-controls') || '');
    return !!panel && panel.getClientRects().length > 0;
}"""

#: ``() => [labels]``: the top bar's menus that are open.
OPEN_MENUS_JS = r"""() => [...document.querySelectorAll('button[aria-expanded="true"]')]
    .map((b) => b.getAttribute('aria-label') || '').filter((label) => label.endsWith(' menu'))"""

#: ``({ids, box, maxZoom}) => {zoom} | {error}``: the canvas panned and
#: zoomed at once, off camera, so *ids* fill *box* (left, top, right, bottom
#: in CSS pixels), zoomed no further than *maxZoom*.
FRAME_JS = r"""({ids, box, maxZoom}) => {
    const rf = window.__curio_reactFlow;
    if (!rf) return {error: 'no canvas'};
    const nodes = rf.getNodes().filter((n) => ids.includes(n.id));
    if (nodes.length !== ids.length) return {error: 'missing nodes', found: nodes.map((n) => n.id)};
    const w = (n) => n.width || (n.measured && n.measured.width) || 525;
    const h = (n) => n.height || (n.measured && n.measured.height) || 350;
    const x0 = Math.min(...nodes.map((n) => n.position.x)), y0 = Math.min(...nodes.map((n) => n.position.y));
    const x1 = Math.max(...nodes.map((n) => n.position.x + w(n))), y1 = Math.max(...nodes.map((n) => n.position.y + h(n)));
    const [left, top, right, bottom] = box;
    const zoom = Math.min((right - left) / (x1 - x0), (bottom - top) / (y1 - y0), maxZoom ?? Infinity);
    const pane = document.querySelector('.react-flow').getBoundingClientRect();
    rf.setViewport({
        x: left - pane.left + ((right - left) - (x1 - x0) * zoom) / 2 - x0 * zoom,
        y: top - pane.top + ((bottom - top) - (y1 - y0) * zoom) / 2 - y0 * zoom,
        zoom,
    }, {duration: 0});
    return {zoom};
}"""


def node_box(node_id: str) -> str:
    return f'.react-flow__node[data-id="{node_id}"]'


def sign_in(page, ctx, *, name: str = "Ada Urbanist") -> None:
    """A fresh account, signed in through the harness's stub login."""
    from ..utils import stub_db_login

    login = stub_db_login(page, ctx.frontend, ctx.backend, username=ctx.username, name=name)
    ctx.token = login["token"]
    ctx.notes["user"] = (login.get("user") or {}).get("username")


def listing(ctx, *, need: str | None = None, limit: float = 180.0) -> list:
    """The account's dataflows once two listings 3 s apart agree (and name
    *need*): the first listing seeds the example copies, which come in over
    the next ones."""
    from ..utils import api_json

    deadline = time.monotonic() + limit
    previous = None
    while True:
        listed = api_json(f"{ctx.backend}/api/projects", ctx.token, timeout=120)
        names = sorted(p.get("name") or "" for p in listed)
        if names == previous and (need is None or need in names):
            return listed
        if time.monotonic() > deadline:
            raise AssertionError(f"the account's dataflows did not settle within {limit:.0f} s"
                                 + (f" with {need!r}" if need else "") + f": {names}")
        previous = names
        time.sleep(3)


def project_id(ctx, name: str) -> str:
    found = [p["id"] for p in listing(ctx, need=name) if p.get("name") == name]
    ctx.notes["project"] = found[0]
    return found[0]


def open_dataflow(page, ctx, project: str, node_ids) -> None:
    """The dataflow's page, its nodes there and its dataflow open."""
    from ..utils import node_locator
    from ..utils.capture_waits import _wait_for_webfont, wait_for_dataflow_open

    page.goto(f"{ctx.frontend}/dataflow/{project}", wait_until="load")
    page.locator("#tools-menu").wait_for(state="visible", timeout=60000)
    page.wait_for_function("() => !!window.__curio_reactFlow", timeout=60000)
    for node_id in node_ids:
        node_locator(page, node_id).wait_for(state="attached", timeout=60000)
    wait_for_dataflow_open(page)
    _wait_for_webfont(page)


def run_all(page, settle, *, timeout_ms: int) -> None:
    """Run All, off camera, and each of *settle* ((node, type)) done."""
    from ..utils import run_all_and_wait, wait_for_node_done

    run_all_and_wait(page, timeout_ms=timeout_ms)
    for node_id, node_type in settle:
        wait_for_node_done(page, node_id, node_type=node_type, timeout_ms=timeout_ms)


def steady_count(page, selector: str, *, seconds: float = 1.5, limit: float = 30.0) -> int:
    """How many elements *selector* finds, once that has held *seconds*."""
    deadline = time.monotonic() + limit
    count, since = page.locator(selector).count(), time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.25)
        now = page.locator(selector).count()
        if now != count:
            count, since = now, time.monotonic()
        elif time.monotonic() - since >= seconds:
            break
    return count


class Scene:
    """One scene. A fresh instance serves each take, so what its checks keep
    (``self.state``) is that take's."""

    name = ""
    css = SCREEN_CSS
    video = True
    #: The least time a take needs, setup and scores included: a take is not
    #: begun with less left of the run's time.
    take_seconds = 300.0
    start = BARE

    def __init__(self):
        self.state: dict = {}
        self.notes: dict = {}

    def setup(self, page, ctx) -> None:
        raise NotImplementedError

    def record(self, d) -> None:
        raise NotImplementedError

    def check(self, name: str, page, args: dict):
        fn = getattr(self, f"check_{name}", None)
        if fn is None:
            raise KeyError(f"the {self.name} scene has no check {name!r}")
        return fn(page, args or {})


class Canvas(Scene):
    name = "canvas"
    take_seconds = 420.0
    #: The Tools panel, top to bottom.
    RAIL = ((TRIGGER.format("builtin"), "Built-in palette"),
            (TRIGGER.format("packages"), "Node package palette"),
            (TRIGGER.format("datasets"), "Dataset palette"),
            (TRIGGER.format("agents"), "Agent palette"),
            (TRIGGER.format("models"), "Model palette"),
            ('#tools-menu button[aria-label="Run all nodes"]', "Run all"))

    def setup(self, page, ctx) -> None:
        from ..utils import api_json, wait_for_projects_page
        from ..utils.capture_waits import _wait_for_webfont

        sign_in(page, ctx)
        ctx.notes["dataflows"] = len(listing(ctx))
        agents = (api_json(f"{ctx.backend}/api/agents/imports", ctx.token) or {}).get("agents") or []
        ctx.notes["agents"] = [a.get("dirName") for a in agents]
        assert len(agents) >= 4, f"the account has {len(agents)} agents, not the four every account starts with"
        page.goto(f"{ctx.frontend}/projects", wait_until="load")
        wait_for_projects_page(page, timeout=60000)
        _wait_for_webfont(page)
        page.locator(NEW_DATAFLOW).wait_for(state="visible", timeout=30000)
        ctx.notes["cards"] = steady_count(page, PROJECT_CARDS)

    def record(self, d) -> None:
        d.click(T(NEW_DATAFLOW, "+ New Dataflow"), name="+ New Dataflow", wait="canvas_ready", hold=HOLD_OPENED)
        for selector, name in self.RAIL:
            d.move(T(selector, name), name=f"{name}, named by its tooltip", tooltip=True, hold=HOLD_RESULT)
        # On its icon: the pointer comes up the rail from Run all, and the
        # Node package button's tooltip, which sits above that button, covers
        # the lower half of this one and takes the pointer.
        d.click(T(TRIGGER.format("builtin"), "Built-in palette"), name="open the Built-in palette", at=(0.5, 0.3),
                wait=("palette_open", {"region": "Built-in palette", "tiles": 1}), hold=HOLD_OPENED)
        tiles = d.page.evaluate(TILES_JS)
        self.notes["tiles"] = [tile["id"] for tile in tiles]
        for tile in tiles:
            d.move(T(f"#{tile['id']}", tile["label"]), name=f"rest on {tile['label']}", tooltip=True,
                   hold=HOLD_RESULT)
        d.click(T(TRIGGER.format("agents"), "Agent palette"), name="open the Agents palette",
                wait=("palette_open", {"region": "Agent palette", "agents": 4}), hold=HOLD_OPENED)
        agents = d.page.evaluate(AGENTS_JS)
        self.notes["agents"] = [agent["coord"] for agent in agents]
        for agent in agents:
            d.move(T(f'[data-agent-coord="{agent["coord"]}"] > button:first-of-type', agent["name"]),
                   name=f"rest on {agent['name']}", tooltip=True, hold=HOLD_RESULT)
        d.click(T(TRIGGER.format("agents"), "Agent palette"), name="close the Agents palette",
                wait=("palette_closed", {"region": "Agent palette"}), hold=HOLD_RESULT)
        for label in ("File", "View", "Share"):
            d.click(T(MENU.format(label), f"{label} menu"), name=f"open the {label} menu",
                    wait=("menu_open", {"label": label}), hold=HOLD_OPENED)
        d.click(T(MENU.format("Share"), "Share menu"), name="close the Share menu", wait="menus_closed",
                hold=HOLD_RESULT)
        d.move(BARE, name="rest on the canvas", hold=0.0)

    def check_canvas_ready(self, page, args):
        got = page.evaluate(CANVAS_JS)
        ready = (got["path"].startswith("/dataflow/") and got["rail"] and got["flow"] and got["builtin"] > 0
                 and got["agents"] >= 4)
        return got if ready else None

    def check_palette_open(self, page, args):
        got = page.evaluate(PALETTE_JS, args["region"])
        if got and got["tiles"] >= args.get("tiles", 0) and got["agents"] >= args.get("agents", 0):
            return got
        return None

    def check_palette_closed(self, page, args):
        return page.evaluate(PALETTE_JS, args["region"]) is None

    def check_menu_open(self, page, args):
        return page.evaluate(MENU_JS, args["label"]) and page.evaluate(OPEN_MENUS_JS) == [f"{args['label']} menu"]

    def check_menus_closed(self, page, args):
        return page.evaluate(OPEN_MENUS_JS) == []


class Autark(Scene):
    name = "autark"
    take_seconds = 540.0
    EXAMPLE = "Autark PBF loading"
    LOAD, PLOT, MAP = "pbf-load", "pbf-plot", "pbf-map"
    PLOT_VIEW = "#autk-grammar-plot-pbf-plot"
    MAP_VIEW = "#autk-grammar-map-pbf-map"
    #: Where the three nodes go, in CSS pixels: clear of the rail and the
    #: dataflow's title, zoomed no further than 1, where a map is not stretched.
    FRAME = (180, 110, 1265, 735)

    def setup(self, page, ctx) -> None:
        from ..utils import brush_area, dismiss_toasts, settled_viewport

        sign_in(page, ctx)
        project = project_id(ctx, self.EXAMPLE)
        nodes = [self.LOAD, self.PLOT, self.MAP]
        open_dataflow(page, ctx, project, nodes)
        run_all(page, [(n, "autk-grammar") for n in nodes], timeout_ms=300000)
        assert brush_area(page, self.PLOT_VIEW), "the histogram drew no brush area"
        deadline = time.monotonic() + 60
        while not self.map_drawn(page):
            assert time.monotonic() < deadline, "the map shows nothing drawn in its middle within 60 s"
            time.sleep(0.5)
        framed = page.evaluate(FRAME_JS, {"ids": nodes, "box": list(self.FRAME), "maxZoom": 1.0})
        assert not framed.get("error"), f"the nodes could not be framed: {framed}"
        ctx.notes["zoom"] = framed.get("zoom")
        settled_viewport(page)
        dismiss_toasts(page)
        self.state["map_before"] = self.map_picture(page)

    def record(self, d) -> None:
        area = T(f"{self.PLOT_VIEW} rect.overlay", "the height histogram's brush area")
        # The span the interaction test brushes on this example: the lowest
        # bars, where most of the buildings are.
        d.drag(area, area, name="brush the lowest bars of the height histogram", at=(0.02, 0.5),
               drop_at=(0.3, 0.5), how="pointer", wait="brushed_and_lit", hold=HOLD_RESULT)
        # Off the plot, which shows its header's buttons while hovered.
        d.move(BARE, name="leave the plot for the empty canvas", hold=HOLD_RESULT)

    def map_picture(self, page):
        from PIL import Image

        box = page.locator(self.MAP_VIEW).bounding_box()
        assert box, "the map shows no box"
        return Image.open(BytesIO(page.screenshot(clip=box, scale="css", caret="initial"))).convert("RGB")

    def map_drawn(self, page) -> bool:
        """Whether the map shows drawn, read off the screen as Chrome captures
        it. A read of the WebGPU canvas's own pixels (assert_autark_map_drawn)
        comes back empty in headed Chrome on arcade's GPUs while the map shows.
        The middle of the map's box, clear of its legend and its menu, is one
        or two colours of background until the buildings are drawn there."""
        picture = self.map_picture(page)
        width, height = picture.size
        middle = picture.crop((int(width * 0.3), int(height * 0.25), int(width * 0.7), int(height * 0.6)))
        colours = middle.getcolors(maxcolors=4096)
        return colours is None or len(colours) > 24

    def check_brushed_and_lit(self, page, args):
        from ..utils import brush_mismatches, changed_pixels, lit_marks
        from ..utils.interactions import INTERACTION_MIN_CHANGED_PIXELS

        wrong = brush_mismatches(page, self.PLOT_VIEW, timeout_ms=0)
        if wrong is None or wrong:
            return None
        lit = lit_marks(page, self.PLOT_VIEW, at_least=0.01, timeout_ms=0)
        if not (lit and lit["total"] and lit["lit"] and lit["lit"] >= 0.01 * lit["total"]):
            return None
        changed = changed_pixels(self.state["map_before"], self.map_picture(page))
        if changed <= INTERACTION_MIN_CHANGED_PIXELS:
            return None
        return {"bars": lit, "map_pixels_changed": changed}


class Shadows(Scene):
    name = "shadows"
    css = STILL_CSS
    video = False
    take_seconds = 900.0
    EXAMPLE = "SCOUT shadow model on Chicago Loop buildings"
    #: Each still's name (the guide's scout/<name>) and its map node.
    MAPS = (("buildings-3d", "e1b607c4-51b5-5b82-bf4a-0227284def51"),
            ("height-mosaic", "ebac4811-abcc-50fe-a61a-cc9c9ac8c011"),
            ("summer-shadow", "6cef8611-e3ec-52d4-9caf-aa5d6cff3d6a"))
    STATS = "8a914e39-4cb1-535d-9a8b-19b45f6be288"

    def setup(self, page, ctx) -> None:
        from ..utils import dismiss_toasts

        sign_in(page, ctx)
        project = project_id(ctx, self.EXAMPLE)
        maps = [node for _, node in self.MAPS]
        open_dataflow(page, ctx, project, maps)
        run_all(page, [(node, "autk-grammar") for node in maps] + [(self.STATS, "raster-calculator")],
                timeout_ms=600000)
        dismiss_toasts(page)

    def record(self, d) -> None:
        for still, node in self.MAPS:
            d.fit({"center": node, "zoom": 1.0}, name=f"frame the {still} map", hold=0.8)
            # Without a press, a pointer over a map does not pan it.
            d.move(BARE, name=f"rest off the {still} map", hold=1.5)
            d.still(still, {"node": node_box(node)}, name=f"still of the {still} map")


SCENES = {scene.name: scene for scene in (Canvas, Autark, Shadows)}
