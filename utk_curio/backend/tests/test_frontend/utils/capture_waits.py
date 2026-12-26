"""What a capture waits for first: the dataflow a canvas page opens, the
viewport fit, toasts swept away, the webfont, no node running, the server
holding the tab's last change, each code editor loaded, each Data Pool's preview
read, and each Autark map's map tiles come. Also a viewport that has landed after
a move.
"""

import contextlib
import time

import allure
from playwright.sync_api import (
    Page,
    TimeoutError as PlaywrightTimeoutError,
    expect,
)


#: The canvas title's heading, and what it reads while the dataflow the route
#: names is opening (``projectLoadState.ts``'s ``OPENING_TITLE``).
CANVAS_TITLE_HEADING = "[data-curio-canvas-title] h1"
OPENING_TITLE = "Opening dataflow…"

#: How long a dataflow may take to open. Its load is one request, answered when
#: the server can: arcade answered one in 24 s during a host stall (#1391's run
#: 42342733844) and one in 16 s during another (run 42455722251), and the suite
#: gives a load 60 s elsewhere.
DATAFLOW_OPEN_TIMEOUT_MS = 60000


def wait_for_dataflow_open(page, *, timeout: float = DATAFLOW_OPEN_TIMEOUT_MS) -> None:
    """Wait while the canvas title says the dataflow its route names is still
    opening.

    The canvas's nodes come with the load, and a drop made meanwhile is kept
    and made only once the load is in (``useDropsWhileOpening``, #1253), so
    both come as late as the server answers the load. A helper that waits for
    such a node waits for this first, then gives the node its own time: the
    drop helpers do, and so does a capture (:func:`_wait_for_the_canvas_dataflow`).
    On another account's dataflow the canvas also waits for the room to name
    the tab's role (up to 15 s), and on one that has nodes for their first fit
    (#1392): those waits are the node's.
    """
    try:
        expect(page.locator(CANVAS_TITLE_HEADING)).not_to_have_text(OPENING_TITLE, timeout=timeout)
    except AssertionError:
        raise AssertionError(
            f"the dataflow never opened within {timeout / 1000:.0f} s: the canvas title still "
            f"read {OPENING_TITLE!r}, so nothing its load brings is on the canvas: not its "
            f"nodes, nor a node dropped while it opened"
        ) from None


#: Whether the page shows the canvas title.
_HAS_CANVAS_TITLE_JS = "(selector) => document.querySelector(selector) !== null"


def _wait_for_the_canvas_dataflow(page: Page) -> None:
    """Wait for the dataflow a canvas page opens (:func:`wait_for_dataflow_open`).

    A page without the canvas title, a dashboard or a catalog, has none to read
    and passes at once: a dashboard's tiles are its nodes, which the viewport
    wait waits for.
    """
    if page.evaluate(_HAS_CANVAS_TITLE_JS, CANVAS_TITLE_HEADING):
        wait_for_dataflow_open(page)


#: How often the viewport wait reads the viewport, in ms. On a timer, never per
#: animation frame: a browser on a loaded GPU runner can go tens of seconds
#: without drawing one.
VIEWPORT_READ_MS = 100

#: How many reads the viewport wait makes before it gives up: what 10 s allowed
#: at one read every ``VIEWPORT_READ_MS``. The page counts them, so a long task
#: on its main thread (decoding a large raster, #932) delays the reads without
#: using them up.
VIEWPORT_MAX_READS = 100

#: The most the viewport wait takes in wall-clock time, for a page that stops
#: answering.
VIEWPORT_WALL_CAP_MS = 120_000

# One read of the viewport wait. It fits the canvas through the hook
# MainCanvas.tsx (and the dashboard) expose, which measures the nodes React Flow
# has not measured yet, sets the viewport at once and returns it, or null while
# a node it frames has no size. It fits again
# whenever React Flow's viewport is no longer the one the fit set (the
# canvas's own load fit lands later, say), and passes once that viewport, as
# the page draws it, has held for *reads* reads in a row. It counts its reads,
# and returns false while it waits, then 'held', or 'out of reads' once it has
# made *maxReads*. Its record on window.__curio_fitWait says how the wait went.
#
# It also scrolls the canvas's wrapper back to its origin first. React Flow's
# `.react-flow` hides its overflow and pans by its viewport's transform, but a
# scroll into view of a node past the pane's edge (Playwright's, before it
# plays or clicks one) scrolls it, and every node is then drawn that far off
# where a fit sets it. Example 31's map close-up came out 368 px to the left,
# under the palette dock, after its test played the swimlane past the pane's
# edge. The canvas turns such a scroll into the same pan when the browser fires
# it, at its next frame (#1539); a wait on a runner that draws no frame for a
# while can read the wrapper before then.
_FIT_AND_HOLD_JS = """({ options, reads, maxReads }) => {
    const wait = window.__curio_fitWait = window.__curio_fitWait || {
        target: null, shown: null, held: 0,
        reads: 0, fits: 0, mostHeld: 0, lastReadAt: null, longestGapMs: 0, unscrolled: 0,
    };
    const now = performance.now();
    if (wait.lastReadAt !== null) wait.longestGapMs = Math.max(wait.longestGapMs, now - wait.lastReadAt);
    wait.lastReadAt = now;
    wait.reads += 1;
    const holds = (() => {
        const fit = window.__curio_fitViewWithMenuOffset;
        const flow = window.__curio_reactFlow;
        if (typeof fit !== 'function' || !flow) return false;
        const wrapper = document.querySelector('.react-flow');
        if (wrapper && (wrapper.scrollLeft !== 0 || wrapper.scrollTop !== 0)) {
            wrapper.scrollLeft = 0;
            wrapper.scrollTop = 0;
            wait.unscrolled += 1;
            wait.shown = null;
            wait.held = 0;
            return false;
        }
        const at = flow.getViewport();
        const target = wait.target;
        if (!target || at.x !== target.x || at.y !== target.y || at.zoom !== target.zoom) {
            const set = fit(options);
            wait.fits += 1;
            wait.target = set ? { x: set.x, y: set.y, zoom: set.zoom } : null;
            wait.shown = null;
            wait.held = 0;
            return false;
        }
        const viewport = document.querySelector('.react-flow__viewport');
        const shown = viewport ? viewport.style.transform : '';
        if (!shown || shown !== wait.shown) {
            wait.shown = shown;
            wait.held = 1;
            return false;
        }
        wait.held += 1;
        return wait.held >= reads;
    })();
    wait.mostHeld = Math.max(wait.mostHeld, wait.held);
    if (holds) return 'held';
    return wait.reads >= maxReads ? 'out of reads' : false;
}"""

_FIT_WAIT_STATE_JS = """() => {
    const wait = window.__curio_fitWait || {};
    const wrapper = document.querySelector('.react-flow');
    return {
        hook: typeof window.__curio_fitViewWithMenuOffset,
        fitSet: wait.target || null,
        viewport: window.__curio_reactFlow ? window.__curio_reactFlow.getViewport() : null,
        drawn: [...document.querySelectorAll('.react-flow__viewport')].map((v) => v.style.transform),
        scrolled: wrapper ? { left: wrapper.scrollLeft, top: wrapper.scrollTop } : null,
        unscrolled: wait.unscrolled || 0,
        unmeasured: window.__curio_reactFlow
            ? window.__curio_reactFlow.getNodes()
                .filter((n) => !(n.width > 0 && n.height > 0) && !(n.style && n.style.display === 'none'))
                .map((n) => n.id)
            : null,
        reads: wait.reads || 0,
        fits: wait.fits || 0,
        held: wait.held || 0,
        mostHeld: wait.mostHeld || 0,
        longestGapMs: Math.round(wait.longestGapMs || 0),
    };
}"""


def _did_not_hold(page: Page, options: dict, stable_reads: int, limit: str, took_s: float) -> str:
    """Why the viewport wait gave up, from its record in the page."""
    state = page.evaluate(_FIT_WAIT_STATE_JS)
    reads, fits = state.pop("reads"), state.pop("fits")
    held, most_held = state.pop("held"), state.pop("mostHeld")
    gap_ms = state.pop("longestGapMs")
    return (
        f"the canvas viewport did not hold where the fit set it within {limit} (fit {options}): "
        f"{reads} reads in {took_s:.1f} s, {max(fits - 1, 0)} re-fits, held for {held} of the "
        f"{stable_reads} reads it needs at the end ({most_held} at most), longest gap between "
        f"reads {gap_ms} ms: {state}"
    )


def _wait_for_reactflow_ready(
    page: Page,
    *,
    padding: float = 0.2,
    stable_reads: int = 3,
    timeout_ms: int = 10000,
    node_ids: list[str] | None = None,
    max_zoom: float | None = None,
) -> None:
    """Fit the canvas, and wait until its viewport holds where the fit set it.

    With *node_ids* the fit frames only those nodes, at most *max_zoom*.

    Without this, ``save_workflow_test_screenshot`` races the app-side
    ``fitView`` call in ``useWorkflowOperations`` (which runs on a
    ``setTimeout`` after the workflow is uploaded). The screenshot can
    fire before the transform has been applied, producing a pre-fit
    canvas where nodes overflow the viewport.

    It needs no animation frame, which a browser on a loaded GPU runner can go
    tens of seconds without. The fit goes through
    ``window.__curio_fitViewWithMenuOffset`` (``MainCanvas.tsx``), which sets a
    fit without a duration at once and returns the viewport it set; React
    Flow's ``setViewport`` would land it a frame or two later, through a d3
    transition. The viewport is then read every ``VIEWPORT_READ_MS``, not once
    a frame, until React Flow's viewport is the one the fit set and the page
    has drawn the same transform for *stable_reads* reads in a row
    (``test_frame_nodes_e2e.py`` holds the frames back). The hook also measures
    the nodes React Flow has not measured yet: React Flow measures a node only
    when the page draws a frame, and a freshly launched Chrome on a GPU runner
    that four test jobs shared drew none for more than 10 s (#1012).

    It gives up after ``VIEWPORT_MAX_READS`` reads rather than after a time.
    The reads run on the page's main thread, and one long task there (decoding
    a large raster, #932) used to leave the wait fewer reads than a pass needs
    inside its 10 s, with the viewport long settled. A page that stops
    answering still fails after ``VIEWPORT_WALL_CAP_MS``.

    On a canvas the nodes come with the dataflow's load, which a stalled arcade
    answered 16 s after it was sent, while the capture of the Agent Catalog
    drawer gave its first node 10 s (run 42455722251). So it first waits for
    the dataflow to open, up to ``DATAFLOW_OPEN_TIMEOUT_MS``, as the drop
    helpers do (:func:`_wait_for_the_canvas_dataflow`). *timeout_ms* then
    bounds the wait for a first node.

    The fit lands where it means to only on an unscrolled canvas: React Flow's
    wrapper hides its overflow, and a scroll into view of a node past the
    pane's edge, which Playwright makes before it plays or clicks one,
    scrolls it, so every node is drawn that far off where the fit sets it. The
    canvas turns that scroll into a pan at the browser's next frame
    (``useFlowInSight``, #1539); the wait scrolls back a wrapper it finds
    scrolled before then, before the viewport can hold
    (``test_frame_nodes_e2e.py``).
    """
    _wait_for_the_canvas_dataflow(page)
    page.wait_for_function(
        "() => document.querySelectorAll('.react-flow__node').length > 0",
        polling=VIEWPORT_READ_MS,
        timeout=timeout_ms,
    )

    options: dict = {"padding": padding, "duration": 0, "includeHiddenNodes": True}
    if node_ids:
        options["nodes"] = [{"id": node_id} for node_id in node_ids]
    if max_zoom is not None:
        options["maxZoom"] = max_zoom
    page.evaluate("() => { delete window.__curio_fitWait; }")
    started = time.monotonic()
    try:
        outcome = page.wait_for_function(
            _FIT_AND_HOLD_JS,
            arg={"options": options, "reads": stable_reads, "maxReads": VIEWPORT_MAX_READS},
            polling=VIEWPORT_READ_MS,
            timeout=VIEWPORT_WALL_CAP_MS,
        ).json_value()
    except PlaywrightTimeoutError:
        outcome = None
    if outcome != "held":
        limit = f"{VIEWPORT_MAX_READS} reads" if outcome else f"{VIEWPORT_WALL_CAP_MS} ms"
        raise AssertionError(
            _did_not_hold(page, options, stable_reads, limit, time.monotonic() - started)
        )
    page.evaluate("() => { delete window.__curio_fitWait; }")


#: React Flow's viewport, and whether a move of it has yet to land. React Flow
#: moves the view through a d3 transition on the element it zooms, the
#: canvas's `.react-flow__renderer`, and d3 keeps the transitions scheduled or
#: running on an element in its `__transition` until they end.
_VIEWPORT_MOVE_JS = """() => {
    const canvas = document.querySelector('.react-flow');
    const pane = canvas && canvas.querySelector('.react-flow__renderer');
    return {viewport: window.__curio_reactFlow.getViewport(), moving: !!(pane && pane.__transition)};
}"""


def settled_viewport(page: Page, *, timeout_ms: int = 30000) -> dict:
    """React Flow's viewport once its moves have landed: no d3 transition is
    left on the canvas, and two reads 250 ms apart agree.

    A move set through React Flow's ``setViewport`` (a fit, a zoom onto a
    node, a put-back) is a d3 transition, which moves only when the browser
    draws a frame. A loaded runner can draw none for longer than 250 ms, so
    two equal reads alone can catch a zoom halfway (the node card zoom test,
    10-20 and 10-27). Every read is on a timer, so the wait itself needs no
    frame."""
    last = None
    waited = 0
    while True:
        now = page.evaluate(_VIEWPORT_MOVE_JS)
        if not now["moving"] and now["viewport"] == last:
            return last
        last = None if now["moving"] else now["viewport"]
        if waited >= timeout_ms:
            break
        page.wait_for_timeout(250)
        waited += 250
    raise AssertionError(
        f"the canvas viewport did not land in {timeout_ms} ms: last read {now['viewport']}, "
        f"{'a move still under way' if now['moving'] else 'still moving'}"
    )


def dismiss_toasts(
    page: Page,
    *,
    timeout: float = 3000,
    quiet_ms: float = 2500,
    max_rounds: int = 8,
) -> int:
    """Close visible toasts and wait for the toast region to go quiet.

    Worth doing before any visual baseline. Toasts are transient, bottom-right,
    and up to 360px wide, so whether one is on screen at capture time depends on
    timing rather than on the behaviour under test - and they sit exactly where
    canvas content usually is. Leaving them in makes the comparison flaky and
    obscures what the baseline is for.

    The *quiet* wait is the part that matters. A node reaching "Done" does not
    mean its follow-up work has finished: the dataset install-save is debounced
    500 ms past it and answers seconds later, so the toasts it raises (a save,
    an install) arrive well after the status flips. A single sweep dismisses
    nothing (there is nothing there yet) and the toast then lands in the
    capture. So sweep, wait ``quiet_ms`` for a late arrival, and sweep again
    until a full window passes with none.

    Never call this before an ASSERTION about a toast - it erases the evidence.
    A "couldn't be generated" warning in particular is a bug rather than routine
    noise (#180); ``test_computed_json_output_e2e.py`` records toasts through a
    MutationObserver and fails on that one.

    Safe to call when there are none. Bounded by *max_rounds*, so a toast that
    genuinely re-fires forever costs a few seconds rather than hanging - it just
    ends up in the screenshot, which is the honest outcome.

    Closes the stack from the bottom up; see the comment on the click for why
    the top of it may be unreachable.
    """
    container = page.locator('[aria-label="Notifications"]')
    dismissed = 0

    for _ in range(max_rounds):
        # Each close click re-renders the list, so re-resolve rather than
        # iterating a stale handle set.
        for _ in range(12):
            buttons = container.locator("button.btn-close")
            if buttons.count() == 0:
                break
            # From the BOTTOM of the stack, not the top. The region is anchored
            # to the bottom of the viewport and grows upward, so once enough
            # toasts are up the oldest is clipped off the TOP of the screen -
            # and a position:fixed element off-screen cannot be scrolled into
            # view, so clicking `first` times out and the sweep returns having
            # closed nothing. `run-all-survives-a-failed-node` ends with five
            # error toasts and lost 26.87% of its frame to exactly that. The
            # last toast is always on screen, and closing it brings the rest
            # down one slot.
            try:
                buttons.last.click(timeout=1000)
                dismissed += 1
            except PlaywrightTimeoutError:
                # Still unreachable - covered, or mid-transition. Close it the
                # way its own button would, so one stuck toast cannot wedge the
                # sweep for every toast behind it.
                try:
                    buttons.last.evaluate("el => el.click()")
                    dismissed += 1
                except Exception:
                    break

        # Did another arrive during the quiet window? wait_for_function resolving
        # means one showed up, so loop and clear it; a timeout means quiet.
        try:
            page.wait_for_function(
                "() => !!document.querySelector('[aria-label=\"Notifications\"] .toast')",
                timeout=quiet_ms,
            )
        except PlaywrightTimeoutError:
            break

    # A close click leaves the pointer where the toast was, often over a card
    # or button whose hover style would then sit in the capture.
    if dismissed:
        page.mouse.move(0, 400)
    return dismissed

#: The fonts Curio ships (src/styles/fonts.css), which every page starts
#: loading as it opens: Rubik for words and Source Code Pro for code.
#: Everything after them in their stacks is a system fallback, so whether they
#: load decides the TYPEFACE, not just the antialiasing: a baseline minted
#: before one loaded is rendered in a fallback and then disagrees with every
#: later run forever, for a reason no diff percentage explains.
WEBFONT_FAMILY = "Rubik"
CODE_WEBFONT_FAMILY = "Source Code Pro"
WEBFONT_FAMILIES = (WEBFONT_FAMILY, CODE_WEBFONT_FAMILY)
WEBFONT_TIMEOUT_MS = 15000


def _wait_for_webfont(page) -> bool:
    """Wait for the app's webfonts to finish loading. Returns whether both did.

    Never raises. On a comparison run a missing font will show up as a diff,
    which is the honest outcome; it is the MINT path that must refuse (see
    :func:`_assert_mintable`). Waiting here rather than only when minting means
    both sides of a comparison are quiesced the same way.
    """
    try:
        page.wait_for_function(
            "document.fonts && document.fonts.status === 'loaded'",
            timeout=WEBFONT_TIMEOUT_MS,
        )
    except Exception:  # noqa: BLE001 - a font wait must never fail a test
        pass
    # NOT document.fonts.check(): it answers "would this render?", and with the
    # stylesheet missing there is no @font-face for the family at all, so it
    # resolves straight to a system fallback and check() reports true. Verified
    # by blackholing fonts.googleapis.com, where Rubik came from then: check()
    # said true while the capture came out in a different typeface, 9% off the
    # real baseline.
    #
    # The honest signal is whether a FontFace for each family is actually
    # loaded, which is empty when the stylesheet never arrived.
    try:
        return bool(page.evaluate(
            "(families) => !!document.fonts && families.every((family) => "
            "[...document.fonts].some(f => "
            "  (f.family || '').replace(/[\"\']/g, '').includes(family) "
            "  && f.status === 'loaded'))",
            list(WEBFONT_FAMILIES),
        ))
    except Exception:  # noqa: BLE001
        return False

#: How long a capture waits for the server to hold the tab's last change.
CHANGES_KEPT_TIMEOUT_MS = 15000

# True once the top bar has nothing on its way to show: no save status, a
# canvas bound to no doc (whose Unsaved stays), or no change of the tab's
# waiting for the server (`data-curio-changes-pending`, set at once, before
# the bar reads Saving... a moment later).
_CHANGES_SETTLED_JS = """() => {
    const el = document.querySelector('[data-curio-save-state]');
    return !el || el.getAttribute('data-curio-save-state') === 'unsaved'
        || el.getAttribute('data-curio-changes-pending') !== 'true';
}"""


def _wait_for_changes_kept(page) -> bool:
    """Wait until the server holds the tab's last change, so the top bar reads
    Saved and not Saving..., which a change shows while its answer takes long
    on a busy runner. Returns whether it did.

    Never raises: a change the server never keeps shows up as a diff, or in
    the test that made it.
    """
    try:
        page.wait_for_function(_CHANGES_SETTLED_JS, timeout=CHANGES_KEPT_TIMEOUT_MS)
        return True
    except Exception:  # noqa: BLE001 - a settle wait must never fail a test
        return False


#: How long a capture waits for the page's code editors to have loaded.
EDITORS_LOADED_TIMEOUT_MS = 15000

# True once no code or spec editor on the page still waits for Monaco, which
# loads on demand (``data-curio-editor`` on what ``Editor.tsx`` shows until then).
_EDITORS_LOADED_JS = """() => !document.querySelector('[data-curio-editor="loading"]')"""


def _wait_for_editors_loaded(page) -> bool:
    """Wait until every code and spec editor on the page has loaded, so a frame
    shows the code, not "Loading...", and a notebook cell has its code's height.
    Returns whether it did.

    Never raises: an editor that never loads shows up as a diff.
    """
    try:
        page.wait_for_function(_EDITORS_LOADED_JS, timeout=EDITORS_LOADED_TIMEOUT_MS)
        return True
    except Exception:  # noqa: BLE001 - a settle wait must never fail a test
        return False


#: How long a capture waits for the code editors' headers to have read what
#: their code can call.
FUNCTIONS_READ_TIMEOUT_MS = 15000

# True once no code editor's header is still reading its Functions
# (``data-curio-functions`` on CodeEditor's root): the category shows once
# its list has come back.
_FUNCTIONS_READ_JS = """() => !document.querySelector('[data-curio-functions="loading"]')"""


def _wait_for_functions_read(page) -> bool:
    """Wait until every code editor's header has read the functions its node's
    code can call, so a frame shows its Functions, not a row that gains one a
    moment later. Returns whether it did.

    Never raises: a read that never ends shows up as a diff.
    """
    try:
        page.wait_for_function(_FUNCTIONS_READ_JS, timeout=FUNCTIONS_READ_TIMEOUT_MS)
        return True
    except Exception:  # noqa: BLE001 - a settle wait must never fail a test
        return False


#: How long a capture waits for the Data Pools and Simple Views on the page to
#: have read the server's preview of their input.
PREVIEWS_READ_TIMEOUT_MS = 15000

# True once no table of a Data Pool or a Simple View is still reading the
# server's preview of its input (``data-curio-preview`` on TabTable's body, in
# TabBodies): until it has, a pool shows its own table, with its ``interacted``
# column, and a view the rows it holds, under "Loading preview...".
_PREVIEWS_READ_JS = """() => !document.querySelector('[data-curio-preview="loading"]')"""


def _wait_for_previews_read(page) -> bool:
    """Wait until every Data Pool and Simple View on the page has read the
    server's preview of its input, so a frame shows the preview, not the
    node's own table a moment before it. Returns whether it did.

    Never raises: a preview that never comes shows up as a diff.
    """
    try:
        page.wait_for_function(_PREVIEWS_READ_JS, timeout=PREVIEWS_READ_TIMEOUT_MS)
        return True
    except Exception:  # noqa: BLE001 - a settle wait must never fail a test
        return False


#: How long a capture waits for the map tiles of the Autark maps on the page.
MAP_TILES_TIMEOUT_MS = 60000

# False while a map on the page still waits for a map tile its view needs, then
# 'drawn' once every one of them draws its own image, or 'refused' when one
# never will (autkMapState's ``drawnTilesOf``). A map with no tiles, or whose
# tiles are hidden in its layer menu, has none to wait for. A map that draws a
# Map Editor node's edit is waited for too: until it shows, the page has the
# one before it (autkViews' ``holdInPlace``).
_MAP_TILES_JS = """() => {
    if (document.querySelector('[data-curio-autk-held]')) return false;
    const tiles = [...document.querySelectorAll('.react-flow__node')].flatMap((node) => {
        const id = node.getAttribute('data-id');
        return (window.__curio_mapViews?.(id) ?? []).map((_, map) => window.__curio_mapDrawing(id, map)?.tiles);
    }).filter((drawn) => drawn?.shown);
    if (!tiles.every((drawn) => drawn.settled)) return false;
    return tiles.every((drawn) => drawn.ready === drawn.selected && drawn.missing === 0) ? 'drawn' : 'refused';
}"""


def _wait_for_map_tiles(page) -> bool:
    """Wait until every Autark map on the page has the map tiles its view needs,
    which come after its node says Done, so a frame shows its whole image, not
    the part that came first, and until the edits made in a Map Editor node are
    on it. Returns whether each tile came.

    Never raises: a tile that never comes shows up as a diff, and the shipped
    dataflows' test asks for the answer (``test_node_execution``).
    """
    try:
        # On a timer: one look reads every layer of every map.
        came = page.wait_for_function(_MAP_TILES_JS, polling=250, timeout=MAP_TILES_TIMEOUT_MS)
        return came.json_value() == "drawn"
    except Exception:  # noqa: BLE001 - a settle wait must never fail a test
        return False


#: How long a capture waits for the nodes on the canvas to stop running.
NODE_SETTLE_TIMEOUT_MS = 180_000

_NO_NODE_RUNNING_JS = """(need) => {
    const running = document.querySelectorAll(
        '.react-flow__node [data-curio-node-status="running"]').length;
    window.__curioIdleSamples = running ? 0 : (window.__curioIdleSamples || 0) + 1;
    return window.__curioIdleSamples >= need;
}"""

_RUNNING_NODE_IDS_JS = """() => [...document.querySelectorAll('.react-flow__node')]
    .filter((n) => n.querySelector('[data-curio-node-status="running"]'))
    .map((n) => n.getAttribute('data-id'))"""


def _wait_for_no_node_running(page: Page, *, timeout_ms: int = NODE_SETTLE_TIMEOUT_MS,
                              report_as: str | None = None) -> None:
    """Block until no node on the canvas is running, over three samples in a row.

    A view below a node that just ran draws on its own once the new input
    reaches it, which is after that node reports Done. A capture taken in that
    gap records the view mid-draw: a spinner and an empty body. The draw starts
    a few browser tasks after the upstream node settles, so one idle sample is
    not enough.

    With *report_as*, the nodes found running when the wait begins are noted in
    the test output and the Allure report under that name, so a run the caller
    did not start stays visible even when it ends in time.

    While a canvas's dataflow is still opening no node is there to run, and the
    nodes its load brings then draw their results, so it waits for the dataflow
    to open first (:func:`_wait_for_the_canvas_dataflow`).
    """
    _wait_for_the_canvas_dataflow(page)
    if report_as:
        running = page.evaluate(_RUNNING_NODE_IDS_JS)
        if running:
            note = f"{report_as}: still running when the wait began: {running}"
            print(note)
            with contextlib.suppress(Exception):
                allure.attach(note, name=report_as, attachment_type=allure.attachment_type.TEXT)
    page.evaluate("() => { window.__curioIdleSamples = 0; }")
    try:
        page.wait_for_function(_NO_NODE_RUNNING_JS, arg=3, polling=150, timeout=timeout_ms)
    except PlaywrightTimeoutError:
        running = page.evaluate(_RUNNING_NODE_IDS_JS)
        raise AssertionError(
            f"nodes still running after {timeout_ms} ms, so the capture would "
            f"show them mid-run: {running}. Pass allow_running=True only when a "
            "run in progress is what the baseline shows."
        ) from None
