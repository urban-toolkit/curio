"""Author a canvas by hand: drag a node in, connect it, give it code, run it."""

import contextlib
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlparse

from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
    expect,
)

from .capture_waits import (
    CANVAS_TITLE_HEADING,
    DATAFLOW_OPEN_TIMEOUT_MS,
    OPENING_TITLE,
    settled_viewport,
    wait_for_dataflow_open,
)
from .db_stubs import SESSION_COOKIE_NAME, api_json
from .palettes import close_tools_palette, open_tools_palette, tools_palette_is_open
from .run_all import backend_url_of, wait_for_run_guard_released
from .screenshots import park_pointer


# ---------------------------------------------------------------------------
# Canvas authoring helpers (drag a node in, connect it, give it code, run it)
# ---------------------------------------------------------------------------
#
# Everything above builds a canvas by *loading* a dataflow (a Trill JSON through
# the File menu, or a spec seeded into the DB). These helpers cover the other
# half: what a user does by hand. They are deliberately DOM/event driven rather
# than store driven, because the two are not equivalent:
# ``window.__curio_reactFlow.setNodes`` replaces the canvas's whole node list
# with what its updater makes of React Flow's own copy, which can be a commit
# behind the canvas, so a node the canvas has just taken from the dataflow's doc
# is dropped, and its removal written into the doc (``test_frontend/README.md``).

CANVAS_DROP_TARGET = ".curio-canvas-drop-target"

#: The dataflow a canvas route names, by its id.
_DATAFLOW_ROUTE = re.compile(
    r"/dataflow/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:/|$)"
)

#: Whether some node on the canvas has an id outside *ids*.
_A_NODE_OUTSIDE_JS = "(ids) => window.__curio_reactFlow.getNodes().some((node) => !ids.includes(node.id))"


def _dataflow_opening(page) -> bool:
    """Whether the canvas title says the dataflow is still opening."""
    title = page.locator(CANVAS_TITLE_HEADING)
    return title.count() > 0 and title.first.inner_text() == OPENING_TITLE


def _dataflow_node_ids(page) -> set:
    """The ids of the nodes the server holds for the dataflow the page's route
    names, read with the page's own sign-in the two ways its load reads them:
    as the account's own dataflow, then by its link. Empty for a route that
    names no saved dataflow, or one the account can read neither way, whose
    load then fails and lets every kept drop go."""
    match = _DATAFLOW_ROUTE.search(urlparse(page.url).path)
    if match is None:
        return set()
    token = next(
        (cookie["value"] for cookie in page.context.cookies() if cookie["name"] == SESSION_COOKIE_NAME),
        "",
    )
    backend = backend_url_of(page)
    for path in (f"/api/projects/{match.group(1)}", f"/api/projects/{match.group(1)}/shared"):
        try:
            answer = api_json(f"{backend}{path}", token, timeout=DATAFLOW_OPEN_TIMEOUT_MS / 1000)
        except HTTPError as exc:
            if exc.code in (401, 403, 404):
                continue
            raise
        dataflow = (answer.get("spec") or {}).get("dataflow") or {}
        return {
            str(node["id"]) for node in dataflow.get("nodes") or []
            if isinstance(node, dict) and node.get("id")
        }
    return set()


def _not_the_drops(page) -> set:
    """The ids of the nodes a drop made now cannot make: those on the canvas,
    and, while the dataflow is still opening, those its load will put there,
    as the server holds them. A drop made then is kept and made once the load
    is in, so the load's nodes reach the canvas first: they are not the
    drop's, whatever the moment the canvas is read."""
    ids = {node["id"] for node in canvas_nodes(page)}
    if _dataflow_opening(page):
        ids |= _dataflow_node_ids(page)
    return ids

# One HTML5 drag, start to finish, on the elements the app actually listens to.
#
# ``dragstart`` has to be fired on the SOURCE, not just the drop constructed by
# hand: the built-in tiles and the package palette rows put their payload on
# ``dataTransfer`` inside their own ``onDragStart``, and dataset rows go further
# and stash the payload in a module singleton via ``beginDatasetDrag`` (the
# canvas reads that singleton in preference to ``getData``, because custom MIME
# types do not round-trip reliably). Skipping ``dragstart`` therefore drops an
# empty payload, which ``handleDrop`` ignores without a word.
_DRAG_TO_CANVAS_JS = r"""({ source, targetSelector, clientX, clientY }) => {
    const target = document.querySelector(targetSelector);
    if (!target) return `no drop target matching ${targetSelector}`;
    // A built-in tile, a row of a list and a card are themselves draggable. A
    // locator can also name an element around one, and dispatching there would
    // fire nothing (events bubble up, never down), so that resolves to the
    // draggable element inside it.
    const dragSource = source.hasAttribute("draggable")
        ? source
        : source.querySelector("[draggable]");
    if (!dragSource) return "source has no draggable element";
    const dataTransfer = new DataTransfer();
    const fire = (el, type, coords) => {
        el.dispatchEvent(new DragEvent(type, {
            bubbles: true,
            cancelable: true,
            dataTransfer,
            ...(coords || {}),
        }));
    };
    const coords = { clientX, clientY };
    fire(dragSource, "dragstart", coords);
    // dragover before drop: handleDragOver is where the canvas sets dropEffect,
    // and a dataset drag ("copy") is refused outright by a browser that saw
    // effectAllowed "move".
    fire(target, "dragover", coords);
    fire(target, "drop", coords);
    fire(dragSource, "dragend", coords);
    return "ok";
}"""


def edge_client_point(page, *, on_miss=None) -> tuple[float, float] | None:
    """A point that ``pickEdgeAtPoint`` will actually resolve to an edge.

    React Flow draws a wide invisible ``.react-flow__edge-interaction`` path
    under every edge precisely so a pointer can land on a curve, and
    ``pickEdgeAtPoint`` hit-tests it with ``elementFromPoint``
    (``agentCatalogEvents.ts``). Two things make the obvious "take the midpoint"
    version wrong:

    * a bezier's bounding-box centre is usually empty space, so the point has to
      come from ``getPointAtLength`` on the path itself; and
    * the open agent palette is a ~545px strip floating *over* the left of the
      canvas, so a point that is geometrically on the edge can still be occluded
      - and ``elementFromPoint`` would return the palette, which resolves to no
      edge and silently attaches to the canvas instead.

    So this samples along the curve and returns the first point that
    ``elementFromPoint`` resolves to an edge, which is the same question the drop
    handler asks. ``None`` means no such point exists right now, and the caller
    skips the beat rather than recording a mislabelled one.

    "The same question" is meant literally, and it has to be kept that way: an
    edge that already carries agent badges resolves through them as well as
    through its own group (``EDGE_AGENT_BADGES_ATTR``, #296), because the badges
    sit on React Flow's label layer and cover the midpoint this walk starts
    from. Before that branch was mirrored here, every caller on a canvas with a
    connection agent attached simply found nothing and skipped.
    """
    point = page.evaluate(
        """() => {
            const path = document.querySelector(
                '.react-flow__edge .react-flow__edge-interaction'
            ) || document.querySelector('.react-flow__edge path');
            if (!path || !path.getPointAtLength) return null;
            const total = path.getTotalLength();
            if (!total) return null;
            const svg = path.ownerSVGElement;
            const ctm = path.getScreenCTM();
            const rf = window.__curio_reactFlow;
            if (!svg || !ctm || !rf) return null;

            const toFlow = (x, y) => (
                rf.screenToFlowPosition
                    ? rf.screenToFlowPosition({ x, y })
                    : rf.project({ x, y })
            );
            // handleDrop's precedence, restated: pickNodeAtPoint runs first and
            // a hit there wins, so a point that is visually on the curve still
            // attaches to a NODE if it falls inside that node's box. React
            // Flow's boxes are generous - a node is 525x350 - and the bezier
            // dips back over them near its ends.
            const nodes = rf.getNodes();
            const insideANode = (flow) => nodes.some((n) => {
                const o = n.positionAbsolute ?? n.position;
                if (!o) return false;
                const w = n.width ?? 0;
                const h = n.height ?? 0;
                return flow.x >= o.x && flow.x <= o.x + w
                    && flow.y >= o.y && flow.y <= o.y + h;
            });

            // Walk outwards from the midpoint, which is the part of the curve
            // furthest from both node bodies.
            const fractions = [
                0.5, 0.48, 0.52, 0.45, 0.55, 0.42, 0.58, 0.4, 0.6, 0.35, 0.65,
                0.3, 0.7, 0.25, 0.75, 0.2, 0.8,
            ];
            for (const f of fractions) {
                const at = path.getPointAtLength(total * f);
                const pt = svg.createSVGPoint();
                pt.x = at.x;
                pt.y = at.y;
                const screen = pt.matrixTransform(ctm);
                const hit = document.elementFromPoint(screen.x, screen.y);
                if (!hit || !hit.closest) continue;
                // Occluded (the palette strip floats over the pane), so
                // pickEdgeAtPoint would miss it. An edge's own agent badges are
                // NOT occlusion: pickEdgeAtPoint resolves them back to their
                // edge, so a point on them is a real drop target for it.
                if (!hit.closest('.react-flow__edge')
                    && !hit.closest('[data-curio-edge-badges]')) continue;
                // Inside a node's box, so pickNodeAtPoint would claim it first.
                if (insideANode(toFlow(screen.x, screen.y))) continue;
                return { point: [screen.x, screen.y] };
            }
            // Nothing qualified. Hand back what was measured so the caller can
            // say why rather than just skipping the beat.
            const mid = path.getPointAtLength(total / 2);
            const mpt = svg.createSVGPoint();
            mpt.x = mid.x;
            mpt.y = mid.y;
            const mscreen = mpt.matrixTransform(ctm);
            const hit = document.elementFromPoint(mscreen.x, mscreen.y);
            return { why: {
                midScreen: [Math.round(mscreen.x), Math.round(mscreen.y)],
                midFlow: toFlow(mscreen.x, mscreen.y),
                topmost: hit ? (hit.className && hit.className.baseVal !== undefined
                    ? hit.className.baseVal : String(hit.className || hit.tagName)) : null,
                nodes: nodes.map((n) => {
                    const o = n.positionAbsolute ?? n.position;
                    return { id: n.id, x: o && o.x, y: o && o.y,
                             w: n.width, h: n.height };
                }),
            } };
        }"""
    )
    if not point:
        return None
    if point.get("point"):
        found = point["point"]
        return (found[0], found[1])
    if on_miss is not None:
        on_miss(point.get("why"))
    return None


def canvas_nodes(page) -> list[dict]:
    """Every node on the canvas as ``{"id", "nodeType"}``.

    Projected, not returned raw: ``node.data`` holds a ``PythonInterpreter``
    instance and the ``outputCallback`` / ``propagationCallback`` closures, and
    Playwright cannot serialize either, so handing back the real nodes fails
    with an unhelpful "Unexpected value" from inside evaluate().
    """
    page.wait_for_function("() => !!window.__curio_reactFlow", timeout=30000)
    return page.evaluate(
        """() => window.__curio_reactFlow.getNodes().map((n) => ({
            id: n.id,
            nodeType: (n.data && n.data.nodeType) || null,
        }))"""
    )


def canvas_node_type(page, node_id: str) -> str | None:
    """The ``data.nodeType`` of one canvas node.

    Every node renders as the single React Flow type ``__curioUniversalNode``,
    so the DOM cannot tell a loader from a transformation; the real kind only
    exists in node data.
    """
    for node in canvas_nodes(page):
        if node["id"] == node_id:
            return node["nodeType"]
    return None


def node_locator(page, node_id: str):
    """Return a Playwright ``Locator`` for a ReactFlow node element."""
    return page.locator(f'.react-flow__node[data-id="{node_id}"]')


#: The mark a node's header has while the node is on the dashboard.
NODE_PINNED = '[data-tooltip="Pinned to the dashboard"]'


def node_menu(page):
    """The node menu that is open: on the page, and one at a time."""
    return page.get_by_role("menu", name="Node menu", exact=True)


def open_node_menu(page, node_id: str):
    """Open *node_id*'s menu from "..." in its header, and return it.

    What its header holds as buttons is there in words too, and the rest only
    there: Rename, Node settings, About, Show in Node Catalog, Provenance, Save
    output and Pin to dashboard. A folded node has no header: its menu opens by
    a right-click on its chip."""
    node = node_locator(page, node_id)
    chip = node.locator(".curio-node-chip")
    opener = node.get_by_role("button", name="Node menu", exact=True)
    if chip.count() and not opener.count():
        chip.click(button="right")
    else:
        zoom_in_on(page, node_id)
        activate_header_icon(opener.first)
    menu = node_menu(page)
    expect(menu).to_be_visible(timeout=15000)
    return menu


def choose_in_node_menu(page, node_id: str, row: str) -> None:
    """Open *node_id*'s menu and choose *row*, by its words."""
    menu = open_node_menu(page, node_id)
    menu.get_by_role("menuitem", name=row, exact=True).click()
    expect(menu).to_have_count(0)


def close_node_menu(page) -> None:
    """Close the node menu that is open, and choose nothing in it."""
    page.keyboard.press("Escape")
    expect(node_menu(page)).to_have_count(0)


def wait_for_tab_offered(page, node_id: str, tab: str, *, timeout: float = 10000) -> None:
    """Wait until a person can go to *node_id*'s *tab* ("output"): a button of
    its header, or a row of its menu where the header is too narrow for its
    tabs. Every node is left at rest."""
    node = node_locator(page, node_id)
    if node.locator(".curio-node-tabs[hidden]").count():
        row = open_node_menu(page, node_id).get_by_role("menuitem", name=f"Show {tab}", exact=True)
        expect(row).to_be_visible(timeout=timeout)
        close_node_menu(page)
        leave_every_node(page)
    else:
        node.locator(f'.nav-link[data-rr-ui-event-key="{tab}"]').first.wait_for(state="visible", timeout=timeout)


def node_menu_setting(page, node_id: str, row: str) -> bool | None:
    """Whether *row* ("Save output", "Pin to dashboard") is on in *node_id*'s
    menu; None when the menu has no such row."""
    setting = open_node_menu(page, node_id).get_by_role("menuitemcheckbox", name=row, exact=True)
    state = setting.get_attribute("aria-checked") if setting.count() else None
    close_node_menu(page)
    return None if state is None else state == "true"


def expect_in_node_menu(page, node_id: str, row: str, on: bool, *, timeout: float = 15000) -> None:
    """Wait until *node_id*'s menu says *row* is on, or off."""
    setting = open_node_menu(page, node_id).get_by_role("menuitemcheckbox", name=row, exact=True)
    expect(setting).to_have_attribute("aria-checked", "true" if on else "false", timeout=timeout)
    close_node_menu(page)


def set_in_node_menu(page, node_id: str, row: str, on: bool = True) -> None:
    """Turn *row* ("Save output", "Pin to dashboard") on or off in *node_id*'s
    menu, unless it is so already, and check that the menu says so."""
    if node_menu_setting(page, node_id, row) is not on:
        open_node_menu(page, node_id).get_by_role("menuitemcheckbox", name=row, exact=True).click()
        expect(node_menu(page)).to_have_count(0)
    expect_in_node_menu(page, node_id, row, on)


def pin_node(page, node_id: str, on: bool = True) -> None:
    """Pin *node_id* to the dashboard, or unpin it, as its header then shows."""
    set_in_node_menu(page, node_id, "Pin to dashboard", on)
    expect(node_locator(page, node_id).locator(NODE_PINNED)).to_have_count(1 if on else 0, timeout=10000)


def enable_save_output(page, node_id: str) -> None:
    """Turn on one node's Save output, so running it leaves a dataset.

    It is in the node's menu, and **off by default**
    (``CURIO_DEFAULT_SAVE_NODE_OUTPUT``, documented in
    ``docs/DATA-CATALOG.md``). With it off a run's output stays in the store
    under ``.curio/data/artifacts/`` and goes no further: ``node_exec.py`` gates
    the auto-install on ``save_output_dataset``, so no
    ``computed.<dataflow>.<node>@1`` is ever installed into the account store.

    A test that runs a producing node and then looks for its dataset in a
    catalog therefore has to turn it on first. Three catalog tests did not, and
    passed anyway for years because the per-user store outlived ``reset-db`` and
    held 37 ``computed.*`` rows from earlier runs - a ``computed.``-prefixed
    card was always there to find, just never this test's.
    """
    set_in_node_menu(page, node_id, "Save output")


def _api_path(response) -> str:
    return urlparse(response.url).path.rstrip("/")


def dataflow_save_answered(response) -> bool:
    """The answer that ends a save, from File > Save or the status icon.

    A dataflow never saved is made by its create (``POST /api/projects``). A
    saved one is never sent: its doc holds every change already, so its save
    records the outputs the canvas holds, waits for the server to keep every
    change, and ends with the version named Saved
    (``POST /api/projects/<id>/history/saved``).
    """
    if response.request.method != "POST" or not response.ok:
        return False
    path = _api_path(response)
    return path.endswith("/api/projects") or (
        "/api/projects/" in path and path.endswith("/history/saved")
    )


def _outputs_recorded(response) -> bool:
    """A record of the outputs a canvas holds (``POST /api/projects/<id>/outputs``)."""
    path = _api_path(response)
    return (
        response.request.method == "POST" and response.ok
        and "/api/projects/" in path and path.endswith("/outputs")
    )


def save_answer(page, click, *, timeout: float = 30000) -> dict:
    """Run *click*, which saves the open dataflow, and wait for the save.

    Returns, for a dataflow never saved, the dataflow its create made, as the
    server answered it. For a saved one: its ``id``, the ``categories`` the
    version named Saved answered with, and the ``outputs`` the dataflow
    records, as the save's record of them answered.
    """
    recorded: list = []

    def note(response) -> None:
        if _outputs_recorded(response):
            recorded.append(response)

    page.on("response", note)
    try:
        with page.expect_response(dataflow_save_answered, timeout=timeout) as saved:
            click()
    finally:
        page.remove_listener("response", note)
    answer = saved.value
    body = answer.json()
    path = _api_path(answer)
    if path.endswith("/api/projects"):
        return body
    outputs = recorded[-1].json().get("outputs") if recorded else None
    return {
        "id": path.split("/")[-3],
        "categories": body.get("categories") or {},
        "outputs": outputs or [],
    }


def save_dataflow(page, *, timeout: float = 30000) -> dict:
    """Save the open dataflow through the File menu, and wait for the save.

    Gates on the save's last answer rather than on the File menu closing: the
    menu can close before the save is answered, and a test that then reads the
    server sees what it held before. Returns what ``save_answer`` returns.
    """
    file_btn = page.get_by_role("button", name="File menu", exact=True)
    file_btn.wait_for(state="visible", timeout=15000)
    file_btn.click(force=True)
    save_btn = page.get_by_role("button", name="Save dataflow", exact=True)
    save_btn.wait_for(state="visible", timeout=10000)
    detail = save_answer(page, save_btn.click, timeout=timeout)
    save_btn.wait_for(state="hidden", timeout=timeout)
    return detail


# True once the canvas header shows what a save leaves on it: the save icon
# reads saved, the Data Catalog button is no longer fetching its count, and,
# when the save gave the dataflow automatic categories, their chips are drawn.
# From the click on Save until the response is handled the icon reads saving,
# and the render that handles it both sets saved and starts the catalog
# refetch, which marks the button busy until the new count is in. So "saved
# and not busy" holds only once this save's count has landed, even when the
# header already showed an earlier save.
_HEADER_SHOWS_SAVE_JS = """(wantAutoChips) => {
    const save = document.querySelector('[data-curio-save-state]');
    const catalog = document.querySelector('#datasets-palette button[aria-busy]');
    if (!save || save.getAttribute('data-curio-save-state') !== 'saved') return false;
    if (!catalog || catalog.getAttribute('aria-busy') !== 'false') return false;
    if (!wantAutoChips) return true;
    return !!document.querySelector(
        '[data-curio-canvas-title] [data-curio-category-chip="auto"]');
}"""


def save_dataflow_and_settle_header(page, *, timeout: float = 30000) -> dict:
    """Save the open dataflow, then wait until the header shows the save.

    Three things in the canvas header change when a save lands: the save icon
    (``data-curio-save-state``), the automatic category chips (the save's
    answer's ``categories``) and the Data Catalog count (refetched once the
    save's record of the outputs is answered). A frame captured without a save
    shows whichever of them the last change had reached, so the same frame
    came out one way on one run and another on the next (issue #584).

    Leaves the pointer parked: the File menu's Save row sits over the title and
    its category chips, and a chip under the pointer is drawn hovered.
    Returns the saved project as the server answered it.
    """
    detail = save_dataflow(page, timeout=timeout)
    park_pointer(page)
    settle_header_after_save(page, detail, timeout=timeout)
    return detail


def settle_header_after_save(page, saved_project: dict, *, timeout: float = 30000) -> None:
    """Wait until the canvas header shows the save that answered *saved_project*.

    For a save made any way (File menu, status icon): the save icon, the Data
    Catalog count and, when the save gave the dataflow automatic categories,
    their chips.
    """
    categories = saved_project.get("categories") or {}
    auto = categories.get("auto") or {}
    want_auto_chips = bool(
        categories.get("source") or auto.get("tags") or auto.get("data_type")
    )
    try:
        page.wait_for_function(_HEADER_SHOWS_SAVE_JS, arg=want_auto_chips, timeout=timeout)
    except PlaywrightTimeoutError:
        seen = page.evaluate(_HEADER_STATE_JS)
        raise AssertionError(
            f"the header never showed the save within {timeout / 1000:.0f} s: {seen} "
            f"(automatic category chips expected: {want_auto_chips})"
        ) from None


_HEADER_STATE_JS = """() => ({
    saveState: document.querySelector('[data-curio-save-state]')
        ?.getAttribute('data-curio-save-state') ?? null,
    changesPending: document.querySelector('[data-curio-save-state]')
        ?.getAttribute('data-curio-changes-pending') ?? null,
    catalogBusy: document.querySelector('#datasets-palette button[aria-busy]')
        ?.getAttribute('aria-busy') ?? null,
    autoChips: document.querySelectorAll(
        '[data-curio-canvas-title] [data-curio-category-chip="auto"]').length,
})"""


# True once the server has every change this tab made to the dataflow its
# canvas is bound to: no change of the tab's waits, and the status reads Saved.
_CHANGES_KEPT_JS = """() => {
    const el = document.querySelector('[data-curio-save-state]');
    return !!el && el.getAttribute('data-curio-changes-pending') === 'false'
        && el.getAttribute('data-curio-save-state') === 'saved';
}"""


def wait_for_changes_kept(page, *, timeout: float = 30000) -> None:
    """Wait until the server has every change this tab made to its dataflow.

    A canvas bound to its dataflow's doc saves nothing itself: the doc keeps
    each change as it is made, and the save status says whether one still
    waits (``data-curio-changes-pending``) before the bar shows Saving....
    Call it once the change shows on the canvas.
    """
    try:
        page.wait_for_function(_CHANGES_KEPT_JS, timeout=timeout)
    except PlaywrightTimeoutError:
        seen = page.evaluate(_HEADER_STATE_JS)
        raise AssertionError(
            f"the server did not have this tab's changes within {timeout / 1000:.0f} s: {seen}"
        ) from None


def assert_header_shows_save(page) -> None:
    """Fail unless the canvas header shows a landed save right now.

    No wait, on purpose: a frame taken without a save shows whatever the last
    change left, and only a check made at the moment of the capture tells the
    two apart.
    """
    seen = page.evaluate(_HEADER_STATE_JS)
    assert seen["saveState"] == "saved" and seen["catalogBusy"] == "false", (
        f"the header does not show a landed save at capture time: {seen}"
    )


# Node *nodeId*'s element on the canvas, leaving out any dialog's own flow.
_CANVAS_NODE_JS = """(nodeId) => Array.from(document.querySelectorAll('.react-flow__node'))
    .filter((el) => !el.closest('[data-curio-modal-shell="true"]'))
    .find((el) => el.getAttribute('data-id') === nodeId)"""

# The centre of node *nodeId* in flow units, or null when React Flow does not
# hold the node: its position in React Flow's store plus half its box as the
# page lays it out, ``offsetWidth`` and ``offsetHeight``, which is how React
# Flow measures a node. While the canvas draws no box for it, the size React
# Flow holds, then the default box, stand in.
_NODE_CENTRE_JS = """(nodeId) => {
    const rf = window.__curio_reactFlow;
    const node = rf ? rf.getNodes().find((n) => n.id === nodeId) : null;
    if (!node) return null;
    const box = (""" + _CANVAS_NODE_JS + """)(nodeId);
    const laidOut = !!box && box.offsetWidth > 0 && box.offsetHeight > 0;
    const w = laidOut ? box.offsetWidth : (node.width || node.measured?.width || 525);
    const h = laidOut ? box.offsetHeight : (node.height || node.measured?.height || 350);
    return { x: node.position.x + w / 2, y: node.position.y + h / 2 };
}"""

# A pan of *duration* ms that centres the canvas on flow point (*x*, *y*).
_PAN_TO_JS = """({ x, y, zoom, duration }) => {
    const rf = window.__curio_reactFlow;
    if (rf) rf.setCenter(x, y, { zoom, duration });
}"""

# The same view set again with no duration, unless React Flow already holds it.
# ``setCenter`` puts the point in the middle of the pane it measured, the flow's
# ``.react-flow__renderer``.
_LAND_THE_PAN_JS = """({ nodeId, x, y, zoom }) => {
    const rf = window.__curio_reactFlow;
    if (!rf) return;
    const box = (""" + _CANVAS_NODE_JS + """)(nodeId);
    const flow = box ? box.closest('.react-flow') : null;
    const pane = flow ? flow.querySelector('.react-flow__renderer') : null;
    if (pane) {
        const at = rf.getViewport();
        const there = Math.abs(at.zoom - zoom) < 1e-6
            && Math.abs(at.x - (pane.offsetWidth / 2 - x * zoom)) < 0.5
            && Math.abs(at.y - (pane.offsetHeight / 2 - y * zoom)) < 0.5;
        if (there) return;
    }
    rf.setCenter(x, y, { zoom, duration: 0 });
}"""


def frame_node(page, node_id: str, *, zoom: float = 0.9,
               settle_ms: float = 1000) -> None:
    """Pan and zoom the canvas so one node fills the frame.

    For scenes whose subject is *inside* a node. The baseline harness fits the
    viewport to the whole dataflow, which is right for a scene about the graph
    and wrong for one about a chart: at fit zoom a 525x350 node is a ~90x60
    thumbnail, and a screenshot of it cannot show what the scene claims. The
    `05-vega-lite-multi-view-drilldown` example has 28 nodes, so its captures
    were two near-identical canvas wallpapers.

    Keeps the full 1280x720 frame rather than clipping to the node, so the
    surrounding canvas still reads as context.

    ``window.__curio_reactFlow`` is the instance ``MainCanvas.tsx`` exposes for
    exactly this; ``setCenter`` takes flow coordinates, hence the node's own
    position plus half its size.

    The size is the node's box as the page lays it out, which is what React
    Flow measures. React Flow's store holds the size it measured last, and it
    measures a node again only in its ResizeObserver callback, which the
    browser runs only when it draws a frame. The stacked-views scene narrows
    its chart node and then frames it; on CI the store still held the old size
    more than 15 s later (#1167), and a centre on that size puts the node above
    the view.

    The pan is a d3 transition, which moves only on animation frames, and d3
    stops its clock while no frame comes, so the first frame after a stretch
    without any can draw the pan partway. So once the pan has had its time, a
    view React Flow does not hold yet is set again with no duration, which
    lands whole on the next frame the page draws.
    """
    centre = page.evaluate(_NODE_CENTRE_JS, node_id)
    if centre is None:
        return
    view = {"nodeId": node_id, "x": centre["x"], "y": centre["y"], "zoom": zoom}
    page.evaluate(_PAN_TO_JS, {**view, "duration": 700})
    page.wait_for_timeout(settle_ms)
    page.evaluate(_LAND_THE_PAN_JS, view)


#: React Flow's element while the canvas is zoomed out under 50%: each node then
#: shows its summary, and its header, its editor and its controls are hidden
#: under it (``providers/flow/canvasLevel.ts``).
ZOOMED_OUT = "[data-curio-far]"


def zoom_in_on(page, node_id: str) -> None:
    """Frame *node_id* when the canvas is zoomed out, or its header is out of the
    window, as a person does before working in a node. A node that is whole and
    in sight stays where it is. The canvas fits the dataflow it opens once its
    nodes are there, which can land after a first look."""
    node_locator(page, node_id).wait_for(state="attached", timeout=45000)
    if page.locator(CANVAS_TITLE_HEADING).count():
        wait_for_dataflow_open(page)
    for _ in range(3):
        settled_viewport(page)
        if not page.locator(ZOOMED_OUT).count() and page.evaluate(_HEADER_IN_SIGHT_JS, node_id):
            return
        frame_node(page, node_id)


# Whether node *id*'s top edge, where its header is, lies in the canvas's pane.
_HEADER_IN_SIGHT_JS = """(id) => {
    const pane = document.querySelector('.react-flow').getBoundingClientRect();
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`).getBoundingClientRect();
    const middle = (node.left + node.right) / 2;
    return node.top >= pane.top && node.top + 30 <= pane.bottom && middle > pane.left && middle < pane.right;
}"""


def drag_to_canvas(page, source, *, at: tuple[float, float] | None = None,
                   timeout: float = 15000) -> str:
    """Drag *source* onto the canvas and return the id of the node it created.

    *source* is a locator for anything draggable that the canvas accepts: a
    built-in palette tile (``#tile-python-computation``), a package palette row
    (``[data-pkg-template-id="..."]``), or a dataset row/card
    (``[data-dataset-id="..."]``), in a palette that is open.
    ``drag_builtin_to_canvas`` opens the Built-in palette around a tile's drag.
    *at* is an offset from the pane's top-left corner; the pane centre is used
    when omitted.

    Mind the geometry when dropping more than one node: a node renders 525x350
    at zoom 1, so offsets less than ~600px apart horizontally overlap, and the
    later node's body then covers the earlier one's connection handle. In a
    1280x720 viewport, ``(150, 150)`` and ``(760, 150)`` is a pair that leaves
    both facing handles exposed.

    Ids are ``uuid4`` and assigned inside ``createCodeNode``, so the only way to
    learn the new one is to diff the canvas before and after.

    A drop made while the dataflow opens is kept and made once it is in, so
    this waits for it to open (``wait_for_dataflow_open``), then gives the
    node *timeout*. The nodes the load brings reach the canvas before it, and
    are told apart by the dataflow the server holds (``_not_the_drops``).
    """
    before = _not_the_drops(page)

    # Wait for the drag SOURCE too, not just the drop target. A tile that is
    # attached but not yet interactive produces an empty dataTransfer payload,
    # and the drop then silently creates nothing - which surfaces much later as
    # the "Drop produced no node" assertion below, blaming the canvas.
    source.wait_for(state="visible", timeout=timeout)

    pane = page.locator(CANVAS_DROP_TARGET)
    pane.wait_for(state="visible", timeout=timeout)
    box = pane.bounding_box()
    assert box, f"{CANVAS_DROP_TARGET} has no layout box"
    if at is None:
        client_x = box["x"] + box["width"] / 2
        client_y = box["y"] + box["height"] / 2
    else:
        client_x = box["x"] + at[0]
        client_y = box["y"] + at[1]

    source.wait_for(state="visible", timeout=timeout)
    source.scroll_into_view_if_needed()
    result = page.evaluate(
        _DRAG_TO_CANVAS_JS,
        {
            "source": source.element_handle(),
            "targetSelector": CANVAS_DROP_TARGET,
            "clientX": client_x,
            "clientY": client_y,
        },
    )
    assert result == "ok", f"drag to canvas failed: {result}"

    # A drop made while the dataflow opens makes its node once the load is in.
    wait_for_dataflow_open(page)
    try:
        page.wait_for_function(_A_NODE_OUTSIDE_JS, arg=sorted(before), timeout=timeout)
    except PlaywrightTimeoutError:
        raise AssertionError(
            "Drop produced no node. Either the drag payload was empty (the "
            "source's own onDragStart did not run) or the canvas is refusing "
            "drops (a shared read-only view)."
        ) from None

    created = [n for n in canvas_nodes(page) if n["id"] not in before]
    assert len(created) == 1, (
        f"expected exactly one new node, got {created}"
    )
    node_id = created[0]["id"]
    node_locator(page, node_id).wait_for(state="visible", timeout=timeout)
    return node_id


def drag_builtin_to_canvas(page, tile, *, at: tuple[float, float] | None = None,
                           timeout: float = 15000) -> str:
    """Drag a built-in node's tile onto the canvas and return the new node's id.

    The tiles are in the rail's Built-in palette, which starts closed, so this
    opens it, drags the tile with ``drag_to_canvas``, and closes it again
    unless it was open already. Left open, its panel covers the strip of canvas
    beside the rail, where a later ``connect_nodes`` or click would land on the
    panel and a frame would show it.

    *tile* is the tile's selector, ``#tile-<template>`` (``#tile-data-loading``
    for ``curio.builtin/data-loading@1``), or a locator for the tile. *at* and
    *timeout* are ``drag_to_canvas``'s.
    """
    was_open = tools_palette_is_open(page, "builtin")
    open_tools_palette(page, "builtin")
    source = page.locator(tile) if isinstance(tile, str) else tile
    node_id = drag_to_canvas(page, source, at=at, timeout=timeout)
    if not was_open:
        close_tools_palette(page, "builtin")
    return node_id


def drag_onto_node(page, source, node_id: str, *, timeout: float = 15000) -> None:
    """Drag *source*, a dataset's or a model's row in an open palette, onto a node.

    ``drag_to_canvas``'s drag, dropped on the middle of the node's
    ``<id>resizable`` box, where its drop listeners sit: an event aimed at an
    ancestor, such as React Flow's node wrapper, never reaches them. What the
    node makes of the drop is the caller's to wait for.
    """
    source.wait_for(state="visible", timeout=timeout)
    source.scroll_into_view_if_needed()
    selector = f'[id="{node_id}resizable"]'
    box = page.locator(selector).bounding_box(timeout=timeout)
    assert box, f"node {node_id} has no layout box"
    result = page.evaluate(
        _DRAG_TO_CANVAS_JS,
        {
            "source": source.element_handle(),
            "targetSelector": selector,
            "clientX": box["x"] + box["width"] / 2,
            "clientY": box["y"] + box["height"] / 2,
        },
    )
    assert result == "ok", f"drag onto node {node_id} failed: {result}"


# An element, named for a failure message: its tag, then its aria-label or its
# first class.
_NAME_ELEMENT_JS = r"""(el) => {
    if (!el || !el.tagName) return null;
    const label = el.getAttribute("aria-label");
    const cls = typeof el.className === "string" ? el.className.split(" ")[0] : "";
    return el.tagName.toLowerCase() + (label ? `[aria-label="${label}"]` : cls ? `.${cls}` : "");
}"""

# What a mouse drag did, recorded on the window in the capture phase so that
# nothing the app does can hide it: whether it started, which element took the
# drop (none when no element accepted it), and the drop effect it ended with.
_WATCH_MOUSE_DRAG_JS = r"""() => {
    const name = """ + _NAME_ELEMENT_JS + r""";
    const seen = { started: false, droppedOn: null, onCanvas: false, dropEffect: null, ended: false };
    const onStart = () => { seen.started = true; };
    const onDrop = (event) => {
        seen.droppedOn = name(event.target);
        seen.onCanvas = !!(event.target.closest && event.target.closest(".curio-canvas-drop-target"));
    };
    const onEnd = (event) => {
        seen.ended = true;
        seen.dropEffect = event.dataTransfer ? event.dataTransfer.dropEffect : null;
        window.removeEventListener("dragstart", onStart, true);
        window.removeEventListener("drop", onDrop, true);
        window.removeEventListener("dragend", onEnd, true);
    };
    window.addEventListener("dragstart", onStart, true);
    window.addEventListener("drop", onDrop, true);
    window.addEventListener("dragend", onEnd, true);
    window.__curioMouseDrag = seen;
}"""

# The element a pointer at a client point reaches, named.
_ELEMENT_AT_JS = (
    "([x, y]) => (" + _NAME_ELEMENT_JS + ')(document.elementFromPoint(x, y)) || "nothing"'
)

# True when a press at the point lands on the grip's draggable element, and not
# on a control inside it (a button there takes the press as a click).
_PRESSES_ON_DRAGGABLE_JS = r"""(grip, [x, y]) => {
    const draggable = grip.closest('[draggable="true"]') || grip.querySelector('[draggable="true"]');
    const hit = document.elementFromPoint(x, y);
    return !!draggable && !!hit && draggable.contains(hit)
        && !hit.closest("button, a, input, select, textarea");
}"""


def drag_with_the_mouse_onto_canvas(page, grip, *, at: tuple[float, float],
                                    timeout: float = 15000) -> dict:
    """Press on *grip*, move onto the canvas and release, as a person does, and
    answer what the drop did.

    Waits for no node: a card whose package the dataflow has not added opens
    the Add review first, and a refused drop makes none.
    ``drag_to_canvas_with_the_mouse`` is this drag and the node it made.

    The answer: ``started`` and ``ended`` (the drag began and ended),
    ``droppedOn`` (the element that took the drop, None when none did),
    ``onCanvas`` (that element is the canvas), ``dropEffect`` (what the drag
    ended with), ``target`` (the drop point) and ``reached`` (what a pointer
    there reached before the drag).
    """
    grip.wait_for(state="visible", timeout=timeout)
    grip.scroll_into_view_if_needed()
    box = grip.bounding_box()
    pane = page.locator(CANVAS_DROP_TARGET)
    pane.wait_for(state="visible", timeout=timeout)
    pane_box = pane.bounding_box()
    assert box and pane_box, "the grip or the canvas has no layout box"
    start = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    target = (pane_box["x"] + at[0], pane_box["y"] + at[1])
    width, height = page.evaluate("() => [window.innerWidth, window.innerHeight]")
    for point, what in ((start, "the press"), (target, "the drop")):
        assert 0 <= point[0] < width and 0 <= point[1] < height, (
            f"{what} at ({point[0]:.0f}, {point[1]:.0f}) is outside the {width}x{height} window"
        )
    assert grip.evaluate(_PRESSES_ON_DRAGGABLE_JS, list(start)), (
        f"a press at ({start[0]:.0f}, {start[1]:.0f}) does not land on the grip's draggable "
        f"element but on {page.evaluate(_ELEMENT_AT_JS, list(start))}"
    )
    # What a pointer at the drop point reaches before the drag: the canvas, or
    # whatever lies over it there.
    over_the_target = page.evaluate(_ELEMENT_AT_JS, list(target))

    page.evaluate(_WATCH_MOUSE_DRAG_JS)
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] - 40, start[1] + 10, steps=6)
    try:
        page.wait_for_function("() => window.__curioMouseDrag.started", timeout=5000)
    except PlaywrightTimeoutError:
        page.mouse.up()
        raise AssertionError(
            f"pressing at ({start[0]:.0f}, {start[1]:.0f}) and moving started no drag"
        ) from None
    page.mouse.move(*target, steps=12)
    page.mouse.up()
    # dragend ends every drag, taken or not, and records the drop effect.
    try:
        page.wait_for_function("() => window.__curioMouseDrag.ended", timeout=5000)
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the drag to ({target[0]:.0f}, {target[1]:.0f}) never ended: "
            f"{page.evaluate('() => window.__curioMouseDrag')}"
        ) from None
    seen = page.evaluate("() => window.__curioMouseDrag")
    return {**seen, "target": list(target), "reached": over_the_target}


def drag_to_canvas_with_the_mouse(page, grip, *, at: tuple[float, float],
                                  timeout: float = 15000) -> str:
    """Drag with the mouse, as a person does, from *grip* onto the canvas, and
    return the id of the node the drop created.

    ``drag_to_canvas`` fires its drop on the pane itself, so nothing that lies
    over the canvas can stop it. A catalog drawer's scrim covers the whole
    window while the drawer is open, so only a real drag shows whether a card
    dragged out of the drawer reaches the canvas beneath it. This one presses,
    moves in steps and releases, and the browser decides where each event goes.

    *grip* is where the press lands: an element of the draggable card or row
    that is not a control, such as a card's title or a palette row's name.
    *at* is an offset from the pane's top-left corner, as for
    ``drag_to_canvas``. Fails with where the drop went when no node arrives.
    """
    before = _not_the_drops(page)
    drop = drag_with_the_mouse_onto_canvas(page, grip, at=at, timeout=timeout)
    target = drop["target"]

    # A drop made while the dataflow opens makes its node once the load is in.
    wait_for_dataflow_open(page)
    try:
        page.wait_for_function(_A_NODE_OUTSIDE_JS, arg=sorted(before), timeout=timeout)
    except PlaywrightTimeoutError:
        seen = page.evaluate("() => window.__curioMouseDrag")
        dropped = f"landed on {seen['droppedOn']}" if seen["droppedOn"] else "was taken by no element"
        raise AssertionError(
            f"the drag to ({target[0]:.0f}, {target[1]:.0f}) made no node: its drop {dropped} "
            f"(drop effect {seen['dropEffect']!r}), and before the drag a pointer there "
            f"reached {drop['reached']}"
        ) from None

    created = [n for n in canvas_nodes(page) if n["id"] not in before]
    seen = page.evaluate("() => window.__curioMouseDrag")
    assert (len(created), seen["onCanvas"]) == (1, True), (
        f"expected one new node from a drop on the canvas, got {created} from a drop on "
        f"{seen['droppedOn']}"
    )
    node_id = created[0]["id"]
    node_locator(page, node_id).wait_for(state="attached", timeout=timeout)
    return node_id


# Monaco is on ``window`` once an editor has loaded it (monacoSetup.ts), so the
# editor instance is reachable; it is found by DOM containment because a canvas
# holds one editor per code node and ``getEditors()`` returns all of them.
_SET_NODE_CODE_JS = r"""({ nodeId, code }) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    if (!nodeEl) return "node is not on the canvas";
    const editorEl = nodeEl.querySelector(".monaco-editor");
    if (!editorEl) return "node has no code editor";
    const editors = (window.monaco && window.monaco.editor
        && window.monaco.editor.getEditors && window.monaco.editor.getEditors()) || [];
    const match = editors.find((e) => editorEl.contains(e.getDomNode()));
    if (!match) return "no monaco instance owns this node's editor";
    match.setValue(code);
    return "ok";
}"""

_NODE_CODE_IS_JS = r"""({ nodeId, code }) => {
    const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    const editorEl = nodeEl && nodeEl.querySelector(".monaco-editor");
    if (!editorEl) return false;
    const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
    const match = editors.find((e) => editorEl.contains(e.getDomNode()));
    return !!match && match.getValue() === code;
}"""


def set_node_code(page, node_id: str, code: str, *, timeout: float = 15000) -> None:
    """Replace a code node's source with *code*.

    Goes through Monaco's ``setValue``, which fires
    ``onDidChangeModelContent`` -> ``handleCodeChange`` -> ``setCode`` ->
    ``floatCode`` -> ``data.code``. That last hop is the only thing that
    publishes editor text to the node, so this is the same path a keystroke
    takes rather than a back door around it.

    Do not reach for ``page.keyboard.type`` instead: the editor runs with
    ``autoClosingBrackets: "always"`` and ``formatOnType: true``, so typed
    Python comes back with extra brackets and re-indentation and never
    round-trips.
    """
    zoom_in_on(page, node_id)
    node_el = node_locator(page, node_id)
    node_el.scroll_into_view_if_needed()
    # The pane stays mounted when inactive, so the editor exists either way,
    # but activating the tab keeps a failure legible in --headed runs.
    code_tab = node_el.locator('.nav-link[data-rr-ui-event-key="code"]').first
    with contextlib.suppress(PlaywrightTimeoutError):
        code_tab.wait_for(state="visible", timeout=2000)
        if "active" not in (code_tab.get_attribute("class") or ""):
            code_tab.dispatch_event("click")
    node_el.locator(".monaco-editor").first.wait_for(state="visible", timeout=timeout)

    deadline = time.time() + timeout / 1000
    result = None
    while True:
        result = page.evaluate(_SET_NODE_CODE_JS, {"nodeId": node_id, "code": code})
        if result == "ok" or time.time() >= deadline:
            break
        page.wait_for_timeout(250)
    assert result == "ok", f"could not set code on node {node_id}: {result}"

    # setValue is synchronous but the React round-trip to data.code is not, so
    # confirm the editor is actually holding the new text before running it.
    page.wait_for_function(
        _NODE_CODE_IS_JS, arg={"nodeId": node_id, "code": code}, timeout=timeout
    )


def read_node_code(page, node_id: str, *, timeout: float = 15000) -> str:
    """Return the Python/JS source a code node currently holds.

    Reads Monaco rather than ``data.code`` because the editor is what the run
    actually sends, and because node data cannot be serialized out of the page
    (see ``canvas_nodes``).
    """
    node_el = node_locator(page, node_id)
    node_el.locator(".monaco-editor").first.wait_for(state="attached", timeout=timeout)
    code = page.evaluate(
        """(nodeId) => {
            const nodeEl = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
            const editorEl = nodeEl && nodeEl.querySelector(".monaco-editor");
            if (!editorEl) return null;
            const editors = (window.monaco && window.monaco.editor.getEditors()) || [];
            const match = editors.find((e) => editorEl.contains(e.getDomNode()));
            return match ? match.getValue() : null;
        }""",
        node_id,
    )
    assert code is not None, f"could not read code from node {node_id}"
    return code


def wait_for_node_code(page, node_id: str, code: str, *, timeout: float = 30000) -> None:
    """Wait until *node_id*'s editor holds *code*. What a template or a drop
    writes may reach the editor a moment after the node: a fresh node takes
    its starter from the starters the canvas loaded."""
    try:
        page.wait_for_function(_NODE_CODE_IS_JS, arg={"nodeId": node_id, "code": code}, timeout=timeout)
    except PlaywrightTimeoutError as exc:
        raise AssertionError(
            f"node {node_id} holds {read_node_code(page, node_id)!r}, not {code!r}"
        ) from exc


_DATASET_WIDGET_JS = r"""({ nodeId, name }) => {
    const node = window.__curio_reactFlow.getNodes().find((n) => n.id === nodeId);
    if (!node) return null;
    const widget = (node.data.widgets || []).find((w) => w && w.name === name);
    const refs = node.data.datasetRefs;
    return {
        value: widget ? (widget.value ?? widget.default ?? null) : null,
        datasetRefs: Array.isArray(refs) ? refs.map(String) : [],
    };
}"""


def dataset_widget_state(page, node_id: str, name: str = "data") -> dict:
    """What *node_id*'s dataset widget *name* holds (``value``, a Data Catalog
    id), and the datasets the node is bound to (``datasetRefs``, which a save
    keeps and the Data Catalog counts)."""
    state = page.evaluate(_DATASET_WIDGET_JS, {"nodeId": node_id, "name": name})
    assert state is not None, f"node {node_id} is not on the canvas"
    return state


def assert_shows_only_controls(page, node_id: str) -> None:
    """*node_id* shows its Widgets tab, and the tab holds only its controls,
    the rows a dashboard tile shows (``[data-widget-controls]``): no tag,
    Edit, Delete, Add widget or selections. Data Loading and Data Export
    (``opensOnControls``)."""
    node = node_locator(page, node_id)
    expect(node.locator('.nav-link[data-rr-ui-event-key="widgets"]')).to_have_class(re.compile(r"\bactive\b"))
    pane = node.locator(".tab-pane.active")
    expect(pane.locator("[data-widget-controls]")).to_have_count(1)
    for part in ("[data-widget-tag]", "[data-widgets-panel]", "[data-selections-panel]"):
        expect(pane.locator(part)).to_have_count(0)
    for name in ("Add widget", "Add selection"):
        expect(pane.get_by_role("button", name=name, exact=True)).to_have_count(0)
    expect(pane.get_by_role("button", name=re.compile(r"^(Edit|Delete) widget "))).to_have_count(0)


#: The categories of chips a node's header lists, and of the functions its code
#: can call, in its row's order (``ReferenceStrip`` in WidgetTag.tsx).
STRIP_CATEGORIES = ("inputs", "functions", "scenarios", "widgets", "selections")


def open_strip_category(page, node_id: str, category: str, *, timeout: float = 15000):
    """Open *category* in the header above *node_id*'s code or spec, unless it
    is open, and return the locator of its chips.

    The header lists the chips a node can use in one row of categories, all
    closed until one is clicked, so a test that drags a tag opens its category
    first; opening one closes the one open in that header, so the locator of
    an earlier category's chips finds nothing after it. The click is
    dispatched, as the editor's tabs are, so the node's
    place on the canvas does not matter. Fails when the header has no such
    category.
    """
    assert category in STRIP_CATEGORIES, f"{category!r} is not one of {STRIP_CATEGORIES}"
    zoom_in_on(page, node_id)
    strip = node_locator(page, node_id).locator("[data-widget-strip]:visible").first
    button = strip.locator(f'[data-strip-category="{category}"]')
    try:
        button.wait_for(state="visible", timeout=timeout)
    except PlaywrightTimeoutError:
        row = node_locator(page, node_id).locator("[data-widget-strip] [data-strip-category]").all_inner_texts()
        raise AssertionError(
            f"the header above {node_id}'s editor has no {category} category; its row reads {row}"
        ) from None
    if button.get_attribute("aria-expanded") != "true":
        button.dispatch_event("click")
    chips = strip.locator(f'[data-strip-chips="{category}"]')
    chips.wait_for(state="visible", timeout=timeout)
    return chips


def _handle_locator(page, node_id: str, handle_id: str):
    return page.locator(
        f'.react-flow__node[data-id="{node_id}"] '
        f'.react-flow__handle[data-handleid="{handle_id}"]'
    )


def connect_nodes(page, source_id: str, target_id: str, *,
                  source_handle: str = "out", target_handle: str = "in",
                  timeout: float = 15000) -> str:
    """Drag an edge from *source_id*'s output handle to *target_id*'s input.

    Returns the edge id, which React Flow derives deterministically as
    ``reactflow__edge-<source><sourceHandle>-<target><targetHandle>``.

    Uses real pointer moves rather than a synthetic event pair, because React
    Flow tracks a connection through pointermove on the pane and never sees a
    lone pointerup on the target handle. The intermediate moves matter for the
    same reason. Coordinates come from ``bounding_box()`` so the viewport's CSS
    transform is already baked in.
    """
    src = _handle_locator(page, source_id, source_handle)
    tgt = _handle_locator(page, target_id, target_handle)
    for locator, node_id, handle_id in (
        (src, source_id, source_handle), (tgt, target_id, target_handle)
    ):
        try:
            locator.wait_for(state="visible", timeout=timeout)
        except PlaywrightTimeoutError:
            raise AssertionError(
                f"node {node_id} has no {handle_id!r} handle - check the "
                f"node type's manifest ports (a template with no input port, "
                f"such as a Note, has no 'in', and a bidirectional node uses 'in/out')"
            ) from None
    src.scroll_into_view_if_needed()
    src_box, tgt_box = src.bounding_box(), tgt.bounding_box()
    assert src_box and tgt_box, "connection handles have no layout box"

    # React Flow starts and ends a connection by hit-testing whatever sits under
    # the pointer, so a handle that is merely *present* is not enough: if another
    # node's body overlaps it, mousedown lands on that instead and the whole drag
    # is a silent no-op. Check it up front, because the symptom otherwise is an
    # unexplained "no edge" 15 seconds later.
    for locator, node_id, handle_id in (
        (src, source_id, source_handle), (tgt, target_id, target_handle)
    ):
        covering = locator.evaluate(
            """(el) => {
                const r = el.getBoundingClientRect();
                const top = document.elementFromPoint(
                    r.x + r.width / 2, r.y + r.height / 2
                );
                if (!top) return "nothing (the handle is outside the viewport)";
                if (top === el || el.contains(top)) return null;
                return `<${top.tagName.toLowerCase()} class="${top.className}">`;
            }"""
        )
        if covering:
            raise AssertionError(
                f"node {node_id}'s {handle_id!r} handle is not the topmost "
                f"element at its own centre; {covering} is. Space the nodes "
                f"further apart when dropping them (a node is 525x350 at "
                f"zoom 1) or scroll the handle into view."
            )

    src_x = src_box["x"] + src_box["width"] / 2
    src_y = src_box["y"] + src_box["height"] / 2
    tgt_x = tgt_box["x"] + tgt_box["width"] / 2
    tgt_y = tgt_box["y"] + tgt_box["height"] / 2

    page.mouse.move(src_x, src_y)
    page.mouse.down()
    page.mouse.move(tgt_x, tgt_y, steps=16)
    # A second move on the spot: React Flow only marks a handle "connectable"
    # from a pointermove it receives while already over it.
    page.mouse.move(tgt_x, tgt_y)
    page.mouse.up()

    edge_id = (
        f"reactflow__edge-{source_id}{source_handle}-{target_id}{target_handle}"
    )
    try:
        page.wait_for_function(
            """({ source, target }) => (window.__curio_reactFlow.getEdges() || [])
                .some((e) => e.source === source && e.target === target)""",
            arg={"source": source_id, "target": target_id},
            timeout=timeout,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"no edge from {source_id} to {target_id} after the drag. A "
            f"rejected connection toasts instead of throwing (cycle, or "
            f"incompatible ports), so check the canvas for a toast."
        ) from None
    page.locator(f'[data-testid="rf__edge-{edge_id}"]').wait_for(
        state="attached", timeout=timeout
    )
    return edge_id


#: How long to wait for a browser download of an archive the server builds
#: on click (#334).
#:
#: Exporting a package or a dataset is not "save a file the browser already
#: has": the click makes the backend assemble a zip, and only then does
#: Chromium fire ``download``. On a shared runner under other jobs that took
#: longer than the 60 s these waits used to allow, so
#: ``test_save_export_import_and_run_package_nodes`` failed with
#: ``TimeoutError: ... waiting for event "download"`` on a branch that touched
#: neither export nor packaging.
#:
#: Raising the ceiling costs nothing when the machine is idle - the wait ends
#: when the event arrives, which is ~2 s locally - and it is the difference
#: between a red build and a slow one when it is not. A hang still fails,
#: two minutes later.
EXPORT_DOWNLOAD_TIMEOUT_MS = 120000

_HEAVY_NODE_TYPES = {
    "AUTK_GRAMMAR",
    "DATA_LOADING",
    "PYTHON_COMPUTATION",
    # A model over every image of a collection: example 10's 40 photos.
    "IMAGE_SEGMENTATION",
}


def node_execution_timeout_ms(node_type: str) -> int:
    """Return a generous timeout for nodes that execute heavy data ops.

    AUTK_GRAMMAR shares the data-node budget: a node with a `data` section
    runs it in the backend sandbox - autk-db parses a local OSM PBF
    (multi-MB) via DuckDB-WASM in Node and round-trips the layers back over
    HTTP. This is deterministic and fast now that the data is local: a
    1.6 MB PBF (171k features) parses in ~12 s including cold-start WASM
    init, and the largest bundled PBF is ~6 MB, so 2 min is ~2.5x the
    worst case. The old 5-min budget dated from the Overpass era (a remote,
    throttled OSM endpoint), which has since been removed - a node that now
    runs past this budget is hung, not slow, so fail it.

    Accepts either the legacy uppercase name a ``NodeSpec`` carries
    (``DATA_LOADING``) or the namespaced id the frontend uses on the wire
    (``curio.builtin/data-loading``).
    """
    canonical = (node_type or "").rsplit("/", 1)[-1].split("@", 1)[0]
    canonical = canonical.replace("-", "_").upper()
    return 120000 if canonical in _HEAVY_NODE_TYPES else 30000


def read_node_error_text(node_el) -> str | None:
    """Return a failed node's error message, or ``None`` if it cannot be read.

    Two sources, in order:

    ``data-curio-node-error`` carries the message for EVERY node type, because
    it is rendered from the same output the status attribute reads. It is the
    only source for an AUTK_GRAMMAR node: the grammar editor has no output box,
    so an Autark failure used to reach this helper as ``None`` and an assertion
    read "execution failed with Error" with nothing after it (#318).

    Otherwise the inline output area, where CodeEditor renders any output
    (success or error) into the box carrying the ``[N]:`` counter — the
    sandbox's stderr/traceback for PYTHON_COMPUTATION / DATA_LOADING.
    We switch to the code tab so that area is in the
    layout, then read it.
    """
    with contextlib.suppress(Exception):
        attr = node_el.locator("[data-curio-node-error]").first
        if attr.count():
            text = attr.get_attribute("data-curio-node-error")
            if text and text.strip():
                return text
    try:
        code_tab = node_el.locator(
            '.nav-link[data-rr-ui-event-key="code"]'
        ).first
        try:
            code_tab.wait_for(state="visible", timeout=2000)
            if "active" not in (code_tab.get_attribute("class") or ""):
                code_tab.click(force=True)
        except Exception:
            # Some autk nodes may not expose a code tab depending on
            # NodeEditor config; fall through and read whatever is
            # currently visible.
            pass
        output_area = node_el.locator("[data-curio-node-output]").first
        output_area.wait_for(state="visible", timeout=2000)
        return output_area.text_content()
    except Exception:
        return None


def read_node_output_text(page, node_id: str, *, timeout: float = 10000) -> str:
    """Return the text of a code node's inline output box.

    Reads ``[data-curio-node-output]`` rather than ``.nowheel.nodrag``: that
    class sits on the editor wrapper too, and the wrapper's ``textContent``
    starts with every line of code Monaco has rendered.

    The text is the Jupyter-style counter followed by the result, e.g.
    ``"[1]:Saved to file: xyz"`` or ``"[ ]:No output yet"``.

    The box is under the code, on the Code tab, and is read whichever tab
    the node shows: a node that opens on its controls (Data Loading) stays
    there when it runs.
    """
    box = node_locator(page, node_id).locator("[data-curio-node-output]").first
    box.wait_for(state="attached", timeout=timeout)
    return box.text_content() or ""


#: The artifact a node's run saved its output to, from its outcome's "Saved to
#: file:" line, or null before a run saved one.
_OUTPUT_ARTIFACT_JS = """(id) => {
    const node = window.__curio_reactFlow.getNodes().find((n) => n.id === id);
    const content = node && node.data && node.data.output && node.data.output.content;
    const match = typeof content === "string" ? content.match(/Saved to file: (\\S+)/) : null;
    return match ? match[1] : null;
}"""


def activate_header_icon(locator) -> None:
    """Press one of a node header's buttons (the pencil, Minimize, the bin).

    Two reasons a normal click does not work here. The buttons activate on
    ``pointerdown`` + ``pointerup`` and take no press while hidden, which a
    click checks before it moves the pointer that shows them; and app chrome
    overlaps the header band at the top of the canvas, which means a real click
    at the button's centre is delivered to the overlay instead. Dispatching the
    two pointer events skips hit-testing entirely, the same way the play
    button's ``dispatch_event("click")`` does.

    The drag threshold is satisfied for free: a dispatched event carries
    ``clientX``/``clientY`` of 0, so down and up read as the same point.
    """
    locator.wait_for(state="attached", timeout=15000)
    locator.dispatch_event("pointerdown")
    locator.dispatch_event("pointerup")


#: How long one try of :func:`select_node` gives its click, and then the
#: selection, before it reads the header again.
_SELECT_TRY_MS = 5000

# An element as a test's message names it: its tag and classes.
_ELEMENT_NAME_JS = """(el) => el.tagName.toLowerCase() + (typeof el.className === 'string'
    ? el.className.split(' ').filter(Boolean).map((c) => '.' + c).join('') : '')"""

# Where a press on node *id* selects it: the start of its name, which the tools
# never cover as they show. Read from the header as the page draws it now, at
# whatever zoom: the point on the page, its offset from the name's corner, or why
# there is none.
_NAME_POINT_JS = """(id) => {
    const name = """ + _ELEMENT_NAME_JS + """;
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    if (!node) return {why: 'it is not on the canvas'};
    const title = [...node.querySelectorAll('[data-curio-node-title]')].find((el) => el.getClientRects().length > 0);
    if (!title) return {why: 'it shows no name'};
    const box = title.getBoundingClientRect();
    const x = box.left + Math.min(4, box.width / 2);
    const y = box.top + box.height / 2;
    if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight) {
        return {why: `its name is outside the window, at (${Math.round(box.left)}, ${Math.round(box.top)})`};
    }
    const hit = document.elementFromPoint(x, y);
    if (!hit || !title.contains(hit)) return {why: `its name is under ${hit ? name(hit) : 'nothing on the page'}`};
    return {point: [x, y], offset: {x: x - box.left, y: y - box.top}};
}"""

# Arms a check of every press of the mouse until it is disarmed: a press reaches
# the page only where it lands on node *id*'s name, and anywhere else it is
# stopped before the page sees it. Playwright's own check of a click takes any
# point of the node, the `role="button"` element it checks the click against, so
# a view that moves between the read of the point and the press (the canvas's
# own fit, landing late) could otherwise turn the click into a press on a tool,
# which acts, or in the editor. With the check that costs a try. Disarming
# returns where the last press landed, or null when none did.
_ARM_NAME_PRESS_JS = """(id) => {
    const name = """ + _ELEMENT_NAME_JS + """;
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const types = ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'];
    let press = null;
    const check = (event) => {
        if (!event.isTrusted) return;
        if (event.type === 'pointerdown' || press === null) {
            press = {onName: !!node && node.contains(event.target)
                && !!event.target.closest('[data-curio-node-title]'), landed: name(event.target)};
        }
        if (!press.onName) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    };
    if (window.__curioTestDisarmNamePress) window.__curioTestDisarmNamePress();
    types.forEach((type) => window.addEventListener(type, check, true));
    window.__curioTestDisarmNamePress = () => {
        types.forEach((type) => window.removeEventListener(type, check, true));
        delete window.__curioTestDisarmNamePress;
        return press;
    };
}"""

_DISARM_NAME_PRESS_JS = (
    "() => window.__curioTestDisarmNamePress ? window.__curioTestDisarmNamePress() : null"
)

#: Whether node *id* is selected.
_NODE_SELECTED_JS = "(id) => !!document.querySelector(`.react-flow__node[data-id=\"${id}\"].selected`)"


def point_at_node(page, node_id: str) -> None:
    """Rest the mouse on *node_id*'s name: its tools show, and none is under
    the pointer."""
    zoom_in_on(page, node_id)
    settled_viewport(page)
    spot = page.evaluate(_NAME_POINT_JS, node_id)
    assert "point" in spot, f"the pointer cannot rest on node {node_id}: {spot['why']}"
    page.mouse.move(*spot["point"])


def leave_every_node(page) -> None:
    """Click the empty canvas, as a person does once done with a node.

    None is then selected, focused or under the pointer, so every header is at
    rest: it says how its node's last run went, where its buttons show otherwise.
    Call it before reading that word, or before a picture of a node that a later
    one is compared with: a click that selects another node changes the header.
    """
    page.mouse.click(*park_pointer(page, bare=True))
    page.wait_for_function(
        "() => !document.querySelector('.curio-node-card:is(:hover, :focus-within, .is-selected, .has-menu)')",
        timeout=10000,
    )


def press_header_button(page, node_id: str, name: str) -> None:
    """Press *name* ("Delete node", "Minimize"), a button of *node_id*'s header,
    as a person does: with the mouse, which shows it first."""
    point_at_node(page, node_id)
    node_locator(page, node_id).get_by_role("button", name=name, exact=True).click()


def _what_the_click_met(error: Exception) -> str:
    """The last obstacle a timed-out click's call log names, else its first line."""
    lines = [line.strip(" -") for line in str(error).splitlines() if line.strip(" -")]
    met = [line for line in lines if "intercepts pointer events" in line or line.startswith("element is not")]
    return met[-1] if met else lines[0] if lines else "no call log"


def _click_the_name(page, node_id: str, offset: dict) -> str | None:
    """One try of :func:`select_node`: None once a press on the name selected
    the node, else what the try met."""
    name = node_locator(page, node_id).locator("[data-curio-node-title]:visible").first
    page.evaluate(_ARM_NAME_PRESS_JS, node_id)
    try:
        name.click(position=offset, timeout=_SELECT_TRY_MS)
        met = None
    except PlaywrightTimeoutError as error:
        met = f"a click timed out: {_what_the_click_met(error)}"
    finally:
        press = page.evaluate(_DISARM_NAME_PRESS_JS)
    if met is not None:
        return met
    if press is None:
        return "a click pressed nothing on the page"
    if not press["onName"]:
        return f"a press landed on {press['landed']}, not on the name, and was stopped"
    try:
        page.wait_for_function(_NODE_SELECTED_JS, arg=node_id, polling=100, timeout=_SELECT_TRY_MS)
    except PlaywrightTimeoutError:
        return "a press on its name left it unselected"
    return None


def select_node(page, node_id: str, *, timeout: float = 30000) -> None:
    """Select *node_id* as a person does: a click on its name, which does
    nothing else.

    Each try waits for the view to land (``settled_viewport``) and reads where
    the name starts from the header as the page draws it then
    (``_NAME_POINT_JS``). A point at a fixed offset from the node's corner,
    chosen at 100% zoom, falls off the node once a fit zooms the canvas out, and
    the canvas's own fit of a dataflow it opens can land after a test framed a
    node: on a loaded CI runner it framed the whole dataflow after
    ``frame_nodes`` had framed a loader, and a click 300 px into the loader,
    then drawn about 250 px wide, met the pane for 30 s (run 50692426653). A
    press that lands anywhere but on the name, the view having moved since the
    read, is stopped before the page sees it (``_ARM_NAME_PRESS_JS``), and the
    next try reads the point anew. Fails, naming what each try met, when no
    press selects the node within *timeout* ms.
    """
    deadline = time.monotonic() + timeout / 1000
    met: list[str] = []
    while True:
        zoom_in_on(page, node_id)
        settled_viewport(page)
        spot = page.evaluate(_NAME_POINT_JS, node_id)
        missed = _click_the_name(page, node_id, spot["offset"]) if "offset" in spot else spot["why"]
        if missed is None:
            return
        met.append(missed)
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"no click on node {node_id}'s name selected it within {timeout / 1000:.0f} s: "
                + "; ".join(dict.fromkeys(met))
            )
        page.wait_for_timeout(250)


# Any of these proves the play click was honoured: a spinner goes around the
# header's play SVG, the status attribute leaves "idle", or the inline counter flips
# from "[ ]:" to "[*]:".
_PLAY_ACKNOWLEDGED_JS = r"""(nodeId) => {
    const el = document.querySelector(`.react-flow__node[data-id="${nodeId}"]`);
    if (!el) return false;
    if (el.querySelector('.spinner-border')) return true;
    const status = el.querySelector('[data-curio-node-status]');
    if (status && status.getAttribute('data-curio-node-status') !== 'idle') return true;
    const texts = [...el.querySelectorAll('[data-curio-node-output], span')]
        .map(e => e.textContent);
    return texts.some(
        t => /\[(\d+|\*)\]:/.test(t) || /^(Running|Done|Error)$/.test(t.trim())
    );
}"""


def play_node(page, node_id: str, *, again: bool = False, max_attempts: int = 3) -> None:
    """Click *play* on one node and confirm execution actually started.

    Note this runs the node's not-yet-successful ancestors too
    (``playNodesUpTo``), so playing the tail of a chain is enough to run it.

    A node nothing changed in uses its stored result, and its output panel
    says so in place of what its code prints. With *again* the click holds
    Shift, which runs the node's code whatever is stored.

    We don't use ``play_btn.click(force=True)`` - ``force=True`` skips
    actionability checks so React Flow's transformed viewport, pointer
    events, or an overlay can swallow the click. And the button is an
    ``<svg>`` (FontAwesomeIcon), so ``SVGElement`` has no native ``click()``
    and calling it through evaluate raises ``TypeError``.
    ``dispatch_event("click")`` sends a bubbling synthetic ``MouseEvent``
    that React's onClick picks up regardless of where the element actually
    sits on screen.

    It first waits for any run already going to end. A click during one is
    refused with a toast, and a node that already reads Done would then pass
    the acknowledgement below on its previous run's output. A run on the server
    ends a moment after its last node shows its result.
    """
    wait_for_run_guard_released(page, timeout_ms=300000)
    node_el = node_locator(page, node_id)
    node_el.scroll_into_view_if_needed()
    # Zoomed out, a node's summary has a Play of its own, and a chart or a map,
    # which shows its output alone, has none: it is run from near.
    play_btn = node_el.locator("svg.fa-circle-play:visible").first
    if page.locator(ZOOMED_OUT).count() and not play_btn.count():
        zoom_in_on(page, node_id)

    last_error, pressed = None, False
    for _ in range(max_attempts):
        try:
            play_btn.wait_for(state="visible", timeout=10000)
            play_btn.dispatch_event("click", {"shiftKey": again})
            pressed = True
            try:
                page.wait_for_function(
                    _PLAY_ACKNOWLEDGED_JS, arg=node_id, timeout=20000, polling=100
                )
                return
            except PlaywrightTimeoutError:
                last_error = TimeoutError("No spinner or counter-flip within 20s")
        except PlaywrightTimeoutError as e:
            last_error = e
        # A page on a loaded runner can show nothing for tens of seconds and take
        # the click all the same. Zoomed out, a chart or a map that has drawn since
        # has no Play to press again.
        if pressed and page.evaluate(_PLAY_ACKNOWLEDGED_JS, node_id):
            return
    raise AssertionError(
        f"Node {node_id} never acknowledged Play after {max_attempts} "
        f"attempts; click is being silently dropped (React handler likely "
        f"not bound). Last error: {last_error}"
    )


def wait_for_node_settled(page, node_id: str, *, node_type: str = "",
                          timeout_ms: int | None = None) -> str:
    """Block until a node finishes and return ``"done"`` or ``"error"``.

    Use this when a *failure* is the expected outcome (a node that needs a
    library nobody installed yet, say). Prefer ``wait_for_node_done`` otherwise:
    it fails with the node's own error text instead of handing back a status
    string the caller has to remember to check.
    """
    budget = timeout_ms or node_execution_timeout_ms(node_type)
    node_el = node_locator(page, node_id)
    try:
        page.wait_for_function(
            """(nodeId) => {
                const el = document.querySelector(
                    `.react-flow__node[data-id="${nodeId}"] [data-curio-node-status]`
                );
                if (!el) return false;
                const status = el.getAttribute('data-curio-node-status');
                return status === 'done' || status === 'error';
            }""",
            arg=node_id,
            timeout=budget,
        )
    except PlaywrightTimeoutError:
        raise PlaywrightTimeoutError(
            f"Node {node_id} ({node_type or 'unknown type'}) timed out after "
            f"{budget} ms"
        ) from None
    return node_el.locator("[data-curio-node-status]").first.get_attribute(
        "data-curio-node-status"
    ) or "idle"


# Record whether a node goes "running", so a wait can tell the run a click
# started from the result the node showed before it (#892). A map that drew when
# the page opened still reads "done" after the click, until the click's run
# reaches it, and ``wait_for_node_settled`` returns on that old "done".
#
# Observed on the body, with child lists as well as the attribute, because a
# re-render can replace the node's status element with one born "running".
_WATCH_NODE_RUN_JS = """(nodeId) => {
    const watches = window.__curioNodeRunWatch || (window.__curioNodeRunWatch = {});
    if (watches[nodeId]) watches[nodeId].observer.disconnect();
    const watch = { started: false };
    const selector = `.react-flow__node[data-id="${nodeId}"] [data-curio-node-status]`;
    watch.observer = new MutationObserver(() => {
        const el = document.querySelector(selector);
        if (el && el.getAttribute('data-curio-node-status') === 'running') watch.started = true;
    });
    watch.observer.observe(document.body, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: ['data-curio-node-status'],
    });
    watches[nodeId] = watch;
}"""

# The status, once the watched node has started a run and settled. It is
# returned by the same check that saw it settle, never read a second time.
_NODE_RUN_ENDED_JS = """(nodeId) => {
    const watch = (window.__curioNodeRunWatch || {})[nodeId];
    if (!watch || !watch.started) return false;
    const el = document.querySelector(
        `.react-flow__node[data-id="${nodeId}"] [data-curio-node-status]`
    );
    const status = el && el.getAttribute('data-curio-node-status');
    return status === 'done' || status === 'error' ? status : false;
}"""


def watch_node_run(page, node_id: str) -> None:
    """Start recording whether a node runs. Call BEFORE the click that runs it."""
    page.evaluate(_WATCH_NODE_RUN_JS, node_id)


def wait_for_node_run_to_end(page, node_id: str, *, node_type: str = "",
                             timeout_ms: int | None = None) -> str:
    """Wait for the run :func:`watch_node_run` saw start, and return ``"done"`` or ``"error"``.

    Use it where the node already shows a result from before the click. Polls on
    a timer, not on animation frames, which a loaded GPU runner can withhold.
    """
    budget = timeout_ms or node_execution_timeout_ms(node_type)
    try:
        handle = page.wait_for_function(_NODE_RUN_ENDED_JS, arg=node_id, timeout=budget, polling=100)
    except PlaywrightTimeoutError:
        started = page.evaluate(
            "(nodeId) => !!((window.__curioNodeRunWatch || {})[nodeId] || {}).started", node_id
        )
        raise AssertionError(
            f"Node {node_id} ({node_type or 'unknown type'}) "
            + ("started a run that did not end" if started else "never started a run")
            + f" within {budget} ms of watch_node_run"
        ) from None
    return handle.json_value()


def wait_for_node_done(page, node_id: str, *, node_type: str = "",
                       timeout_ms: int | None = None) -> None:
    """Block until a node reports success, and fail loudly if it errors.

    Keys off ``data-curio-node-status`` rather than the header's "Done" /
    "Error" text, so the wait does not depend on that copy. A node that never
    settles is a hard timeout failure: there is no tolerance and no retry, since
    all data is local and deterministic.
    """
    status = wait_for_node_settled(
        page, node_id, node_type=node_type, timeout_ms=timeout_ms
    )
    if status == "error":
        detail = read_node_error_text(node_locator(page, node_id))
        raise AssertionError(
            f"Node {node_id} ({node_type or 'unknown type'}) execution failed "
            f"with Error"
            + (f"\n--- node error output ---\n{detail}" if detail else "")
        )


def run_node_and_wait(page, node_id: str, *, node_type: str = "",
                      timeout_ms: int | None = None) -> str:
    """``play_node`` + ``wait_for_node_done``, returning the output text."""
    play_node(page, node_id)
    wait_for_node_done(page, node_id, node_type=node_type, timeout_ms=timeout_ms)
    return read_node_output_text(page, node_id)


def run_node_and_wait_for_the_maps_it_feeds(page, node_id: str, map_ids, *, node_type: str = "",
                                            timeout_ms: int | None = None) -> dict[str, str]:
    """``run_node_and_wait`` for a node that feeds Autark maps, then wait for
    each of *map_ids* to draw what it handed them. Returns how each drawing
    ended, ``"done"`` or ``"error"``.

    A map draws an input that lands on its own once no run is going
    (UniversalNode), so the node's run ends by setting off a run of each map
    outside it. A Play of the map then is a second run, and ``play_node`` with
    ``wait_for_node_settled`` can read either: the first one's result, or the
    second one running (run 46179807052). Each map is watched before the node
    runs (``watch_node_run``); play it next with
    :func:`play_node_and_wait_for_its_run`.
    """
    for map_id in map_ids:
        watch_node_run(page, map_id)
    run_node_and_wait(page, node_id, node_type=node_type, timeout_ms=timeout_ms)
    return {
        map_id: wait_for_node_run_to_end(page, map_id, node_type="AUTK_GRAMMAR", timeout_ms=timeout_ms)
        for map_id in map_ids
    }


def play_node_and_wait_for_its_run(page, node_id: str, *, node_type: str = "",
                                   timeout_ms: int | None = None) -> str:
    """Play a node that shows a result already, and return how the run the
    click started ended, ``"done"`` or ``"error"``.

    ``play_node`` takes the click as acknowledged on any status but idle, the
    result from before the click too, and ``wait_for_node_settled`` returns
    on that result. This waits for the node to go running after the click
    and settle (``watch_node_run``), and returns the status the check that saw
    it settle read.
    """
    watch_node_run(page, node_id)
    play_node(page, node_id)
    return wait_for_node_run_to_end(page, node_id, node_type=node_type, timeout_ms=timeout_ms)


#: How often ``set_canvas_zoom`` reads the viewport back, in ms: on a timer,
#: never per animation frame.
_ZOOM_READ_MS = 100

# One read of set_canvas_zoom's wait. True once React Flow's viewport is the
# one asked for and the canvas draws it, for *reads* reads in a row. A view
# that got there and was then moved off is set again.
_ZOOM_HELD_JS = """({ zoom, reads }) => {
    const flow = window.__curio_reactFlow;
    const viewport = document.querySelector(".curio-canvas-drop-target .react-flow__viewport");
    if (!flow || !viewport) return false;
    const wait = window.__curio_zoomWait = window.__curio_zoomWait || { held: 0 };
    const at = flow.getViewport();
    const drawn = new DOMMatrixReadOnly(getComputedStyle(viewport).transform);
    const near = (a, b) => Math.abs(a - b) < 1e-4;
    const there = near(at.x, 0) && near(at.y, 0) && near(at.zoom, zoom)
        && near(drawn.e, 0) && near(drawn.f, 0) && near(drawn.a, zoom) && near(drawn.d, zoom);
    if (there) {
        wait.held += 1;
        return wait.held >= reads;
    }
    if (wait.held > 0) flow.setViewport({ x: 0, y: 0, zoom });
    wait.held = 0;
    return false;
}"""

_ZOOM_STATE_JS = """() => {
    const flow = window.__curio_reactFlow;
    const viewport = document.querySelector(".curio-canvas-drop-target .react-flow__viewport");
    return {
        viewport: flow ? flow.getViewport() : null,
        drawn: viewport ? getComputedStyle(viewport).transform : null,
    };
}"""


def set_canvas_zoom(page, zoom: float, *, timeout: float = 15000) -> None:
    """Pin the ReactFlow viewport so several nodes fit before dropping them.

    A node is 525x350 flow units, so at zoom 1 a 1280x720 viewport has room for
    two side by side and no more (see ``drag_to_canvas``). Zooming out first is
    what makes a three-node chain authorable by drag: the drop coordinates stay
    viewport-relative, but each node paints ``525 * zoom`` px wide, so the
    spacing needed to keep facing handles exposed shrinks with it.

    Returns once the canvas shows *zoom* at the origin. React Flow 11's
    ``setViewport`` moves through a d3 transition even with no duration, and a
    transition only advances on animation frames, so the view changes a frame
    or two after the call, or later on a runner short of frames, and a point
    read before then is read on the old view (``test_set_canvas_zoom_e2e.py``).
    So the viewport is read back every ``_ZOOM_READ_MS``, on a timer, until
    React Flow reports it and the page draws it for 3 reads in a row.

    Purely a camera change - node positions in flow space are unaffected, and
    ``save_workflow_test_screenshot`` re-pins its own fitView before capturing,
    so this does not influence a baseline.
    """
    page.wait_for_function(
        "() => !!window.__curio_reactFlow", polling=_ZOOM_READ_MS, timeout=timeout
    )
    page.evaluate("() => { delete window.__curio_zoomWait; }")
    page.evaluate(
        "(zoom) => window.__curio_reactFlow.setViewport({ x: 0, y: 0, zoom })",
        zoom,
    )
    try:
        page.wait_for_function(
            _ZOOM_HELD_JS,
            arg={"zoom": zoom, "reads": 3},
            polling=_ZOOM_READ_MS,
            timeout=timeout,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the canvas did not show zoom {zoom} at the origin within {timeout:.0f} ms: "
            f"{page.evaluate(_ZOOM_STATE_JS)}"
        ) from None
    page.evaluate("() => { delete window.__curio_zoomWait; }")
