"""Steps the scenes share: opening an example, finding a node in it, menus,
the provenance drawer, and counting what the canvas holds.
"""
from __future__ import annotations

import contextlib
import json
import os
import re

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ..utils import REPO_ROOT, frame_node, wait_for_drawer_closed, zoom_in_on
from .framework import Ctx, Walkthrough


EXAMPLES_DIR = os.path.join(REPO_ROOT, "docs", "examples")


# ---------------------------------------------------------------------------
# Shared steps
# ---------------------------------------------------------------------------

def load_example_spec(name: str) -> dict:
    """One of the curated example dataflows, as a project spec."""
    with open(os.path.join(EXAMPLES_DIR, name), encoding="utf-8") as fh:
        return json.load(fh)


def opening_spec(walk: Walkthrough) -> dict | None:
    """The spec *walk* opens on: its example, cut back by its ``start`` when it
    has one, or ``None`` for an empty dataflow."""
    if not walk.example:
        return None
    spec = load_example_spec(walk.example)
    return walk.start(spec) if walk.start else spec


def opens_on_nodes(spec: dict | None) -> bool:
    """Whether a journey opening on *spec* has nodes on its canvas to wait for."""
    return bool(spec and (spec.get("dataflow") or {}).get("nodes"))


def first_node_of_type(example: str, node_type: str, *, containing: str = "") -> str:
    """The id of the first node of *node_type* in an example dataflow.

    Nodes are addressed in the DOM by React Flow's ``data-id``; their Curio type
    is not on the element, so a scene that needs "the Autark node" resolves its
    id from the spec it was opened on rather than guessing from display text.

    ``containing`` narrows further by a substring of the node's authored spec
    (its ``content``). Type alone is often too coarse: autark-grammar-wgsl-pass has
    four ``autk-grammar`` nodes and only one of them declares a ``map``, so the
    WebGPU guard - which fires only for map/plot/compute specs - would never be
    reached on the first match.
    """
    spec = load_example_spec(example)
    for node in spec.get("dataflow", {}).get("nodes", []):
        if node_type not in str(node.get("type") or node.get("nodeType") or ""):
            continue
        if containing and containing not in str(node.get("content") or ""):
            continue
        return str(node["id"])
    raise AssertionError(
        f"{example} contains no {node_type} node"
        + (f" whose spec contains {containing!r}" if containing else "")
        + ", so this walkthrough is pointed at the wrong example"
    )


_ON_TOP_JS = """(el) => {
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return !!hit && (hit === el || el.contains(hit));
}"""


def frame_until_on_top(page, node_id: str, target, *, attempts: int = 6) -> None:
    """Frame *node_id* until *target*, a control in it, is what a click would hit.

    Example 01's top chart sits under the menu bar at fit zoom (#493). One
    framing is not enough after a load: the canvas fits itself again once its
    nodes are measured, which can land after the framing and undo it.
    """
    zoom_in_on(page, node_id)
    target.wait_for(state="visible", timeout=15000)
    for _ in range(attempts):
        frame_node(page, node_id)
        if target.evaluate(_ON_TOP_JS):
            return
    raise AssertionError(
        f"{target} stayed covered after {attempts} framings of node {node_id}"
    )


#: The provenance drawer, over the dataflow canvas on the right.
PROVENANCE_DRAWER = '[data-curio-provenance-drawer="true"]'
#: Its panel, which a capture of the drawer clips to.
PROVENANCE_PANEL = f'{PROVENANCE_DRAWER} [role="dialog"]'
#: A version in the drawer: one row of its list.
PROVENANCE_ITEM = f"{PROVENANCE_DRAWER} [data-provenance-item]"


def open_provenance(ctx: Ctx):
    """Open the provenance drawer from the View menu and return its panel.

    Returns once the drawer rests against the right edge with its history
    listed.
    """
    page = ctx.page
    ctx.click(page.get_by_role("button", name="View menu", exact=True))
    # Found by its test id: a node's menu also has Provenance.
    ctx.click(page.get_by_test_id("provenance-menu-item"))
    panel = page.locator(PROVENANCE_PANEL)
    panel.wait_for(state="visible", timeout=20000)
    await_drawer_at_rest(page)
    await_provenance_history(page)
    ctx.beat(900)
    return panel


_DRAWER_AT_REST_JS = """(sel) => {
    const root = document.querySelector(sel);
    const panel = root && root.querySelector('[role="dialog"]');
    if (!panel || root.getAttribute('aria-hidden') !== 'false') return false;
    const box = panel.getBoundingClientRect();
    return box.width > 0 && Math.abs(box.right - window.innerWidth) < 1;
}"""


def await_drawer_at_rest(page, *, timeout: float = 20000) -> None:
    """Wait until the provenance drawer has slid all the way in from the right,
    so a capture never records it part way."""
    page.wait_for_function(_DRAWER_AT_REST_JS, arg=PROVENANCE_DRAWER, timeout=timeout)


def park_pointer_off_drawer(page) -> None:
    """Move the pointer to the left edge, over the drawer's scrim, so the row
    the last click opened shows no hover shade in a capture."""
    viewport = page.viewport_size or {"width": 1280, "height": 720}
    page.mouse.move(10, viewport["height"] / 2)


def provenance_counts(page) -> dict:
    """``{items}``: how many versions the provenance drawer lists now, those on
    folded branches left out."""
    return {"items": page.locator(PROVENANCE_ITEM).count()}


def listed_versions(page) -> list[str]:
    """The ids of the versions the drawer lists, top to bottom, those on
    folded branches left out."""
    return page.locator(PROVENANCE_ITEM).evaluate_all("els => els.map((el) => el.dataset.provenanceItem)")


# Every version the drawer holds: those it lists, and those each folded branch
# it shows says it holds ("4 versions on another branch"), its own folded
# branches among them.
_PROVENANCE_TOTAL_JS = """(sel) => {
    const root = document.querySelector(sel);
    if (!root) return null;
    let total = root.querySelectorAll('[data-provenance-item]').length;
    for (const fold of root.querySelectorAll('[data-provenance-fold][aria-expanded="false"]')) {
        const size = /^(\\d+) /.exec(fold.textContent.trim());
        if (size) total += Number(size[1]);
    }
    return total;
}"""


def provenance_total(page) -> int | None:
    """How many versions the provenance drawer holds, folded ones included."""
    return page.evaluate(_PROVENANCE_TOTAL_JS, PROVENANCE_DRAWER)


def await_provenance_total(page, want: int, *, timeout: float = 20000) -> None:
    """Wait until the drawer holds *want* versions: the server's history reaches
    the drawer once its change is in, and again on every change after."""
    try:
        page.wait_for_function(
            f"(want) => ({_PROVENANCE_TOTAL_JS})({json.dumps(PROVENANCE_DRAWER)}) === want",
            arg=want, timeout=timeout,
        )
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the provenance drawer holds {provenance_total(page)} versions, not {want}"
        ) from None


def unfold_through(page, firsts: list[str]) -> None:
    """Open each folded branch that starts at one of the versions *firsts*, in
    that order: a branch folded under another shows once that one is open."""
    for first in firsts:
        fold = page.locator(f'{PROVENANCE_DRAWER} [data-provenance-fold="{first}"]').first
        if fold.count() and fold.get_attribute("aria-expanded") == "false":
            fold.click()
            page.wait_for_function(
                "(el) => el.getAttribute('aria-expanded') === 'true'", arg=fold.element_handle(), timeout=10000,
            )


# Whether the canvas shows *want*'s nodes and connections, every one drawn.
_CANVAS_IS_JS = """
(want) => {
    const outside = (el) => !el.closest('[data-curio-modal-shell="true"]');
    const nodes = Array.from(document.querySelectorAll('.react-flow__node')).filter(outside);
    if (nodes.length !== want.nodes || nodes.some((el) => el.style.visibility === 'hidden')) return false;
    const drawn = Array.from(document.querySelectorAll('.react-flow__edge')).filter(outside).length;
    const flow = window.__curio_reactFlow;
    if (!flow) return false;
    return drawn === want.edges && flow.getEdges().filter((edge) => !edge.hidden).length === want.edges;
}
"""


def await_canvas_graph(page, want: dict, *, timeout: float = 20000) -> None:
    """Wait for the canvas to show *want* (``{nodes, edges}``), every node and
    connection drawn: a version the server puts back reaches the canvas through
    the dataflow's doc, a round trip after the click. Swallowing the timeout is
    deliberate, as in :func:`await_canvas_nodes`: the assertion that follows
    reports the counts."""
    with contextlib.suppress(PlaywrightTimeoutError):
        page.wait_for_function(_CANVAS_IS_JS, arg=want, polling=100, timeout=timeout)


def await_provenance_history(page, *, timeout: float = 20000) -> dict:
    """Wait until the provenance drawer lists its history, and return
    :func:`provenance_counts`."""
    try:
        page.locator(PROVENANCE_ITEM).first.wait_for(state="visible", timeout=timeout)
    except PlaywrightTimeoutError:
        raise AssertionError(
            f"the provenance drawer listed no version within {timeout / 1000:.0f} s"
        ) from None
    return provenance_counts(page)


_OPENED = re.compile(r"^(Put this version on the canvas|On the canvas now)$")


def open_version(page, version, *, click=None) -> None:
    """Open *version* in the drawer, as a click on it does, and wait for its
    details. *click* is the scene's own click (``ctx.click``), if any."""
    head = version.locator("button").first
    if head.get_attribute("aria-expanded") != "true":
        (click or (lambda target: target.click()))(head)
    version.get_by_text(_OPENED).wait_for(state="visible", timeout=10000)


def put_version_on_canvas(ctx: Ctx, version) -> None:
    """Press an opened version's own button, the only thing that restores it."""
    ctx.click(version.get_by_role("button", name="Put this version on the canvas", exact=True), hold=520)


def close_provenance(ctx: Ctx) -> None:
    """Close the provenance drawer with its close button and wait until it is gone."""
    page = ctx.page
    ctx.click(page.get_by_role("button", name="Close Dataflow provenance", exact=True))
    wait_for_drawer_closed(page, PROVENANCE_DRAWER)


# A dialog over the canvas (a ModalShell) can render a React Flow of its own
# in a portal on document.body, so a bare `.react-flow__node` count would mix
# it in with the dataflow behind it. Everything below counts only what is
# OUTSIDE one - i.e. the canvas. The provenance drawer draws no React Flow.
_CANVAS_COUNT_JS = """
(sel) => Array.from(document.querySelectorAll(sel))
    .filter((el) => !el.closest('[data-curio-modal-shell="true"]')).length
"""

# Whether the canvas shows *want* nodes and every connection React Flow holds.
# React Flow keeps a node it has not measured hidden, and draws no connection
# to it, so the nodes must all show and the drawn connections match the held.
_CANVAS_DRAWN_JS = """
(want) => {
    const outside = (el) => !el.closest('[data-curio-modal-shell="true"]');
    const nodes = Array.from(document.querySelectorAll('.react-flow__node')).filter(outside);
    if (nodes.length !== want || nodes.some((el) => el.style.visibility === 'hidden')) {
        return false;
    }
    const flow = window.__curio_reactFlow;
    if (!flow) return false;
    const held = flow.getEdges().filter((edge) => !edge.hidden).length;
    return Array.from(document.querySelectorAll('.react-flow__edge')).filter(outside).length === held;
}
"""


def canvas_graph(page) -> dict:
    """``{nodes, edges}`` currently on the dataflow canvas."""
    return {
        "nodes": page.evaluate(_CANVAS_COUNT_JS, ".react-flow__node"),
        "edges": page.evaluate(_CANVAS_COUNT_JS, ".react-flow__edge"),
    }


def await_canvas_nodes(page, want: int, *, timeout: float = 15000) -> None:
    """Wait for the canvas to show *want* nodes and the connections between them.

    A revert hands React Flow new node objects, without the sizes it measured,
    so React Flow hides those nodes and draws none of their connections until
    it measures them again, in a ResizeObserver callback that runs only when
    the browser draws a frame. A revert between two versions of 6 nodes keeps 6
    on the canvas throughout, so a wait on the node count alone returned at
    once, and the read after it found no connection on a runner that had drawn
    no frame yet (#1168). So this waits until every node shows and the canvas
    draws as many connections as React Flow holds: the graph as drawn, whatever
    the caller expects, which the assertion that follows checks.

    Polled on a timer, since what it waits for comes with a frame. Swallowing
    the timeout is deliberate: the assertion that follows reports the actual
    counts, which says far more than ``TimeoutError`` would.
    """
    with contextlib.suppress(PlaywrightTimeoutError):
        page.wait_for_function(_CANVAS_DRAWN_JS, arg=want, polling=100, timeout=timeout)


def version_graph(version) -> dict:
    """``{nodes, edges}`` a version's thumbnail says it holds.

    DataflowThumbnail draws a background rect, two rects per node, and one line
    per edge whose endpoints it can resolve - so the drawing is a faithful
    read-out of the snapshot, which is what makes it usable as the expectation
    for what reverting to that version should put on the canvas.
    """
    marks = version.evaluate(
        "el => { const svg = el.querySelector('svg');"
        " return svg ? { lines: svg.querySelectorAll('line').length,"
        " rects: svg.querySelectorAll('rect').length } : null; }"
    ) or {"lines": 0, "rects": 0}
    return {"nodes": max(0, (marks["rects"] - 1) // 2), "edges": marks["lines"]}
