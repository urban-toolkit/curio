"""Autark maps in a screenshot of Chrome.

The e2e suite's captures (``test_frontend/utils/images.py``), its picture of a
failed test (``test_frontend/diagnostics.py``) and the Chrome tab of an
evaluation (``utk_curio/tools/skill_eval_tab.py``) are all taken inside
:func:`map_canvases_painted`. Nothing here imports Playwright.
"""

from contextlib import contextmanager


# Each Autark map canvas gets its own pixels as a CSS background for the length
# of one capture. On the GPU runner no Chrome screenshot includes a hardware
# WebGPU canvas (#427): the maps draw, and every frame showed them blank. A CSS
# background is painted by the page's own compositor, which the screenshot does
# capture, and it sits under the canvas and the map's overlays. Where the
# screenshot does include the canvas (a Mac), the opaque map covers it, so the
# frame is unchanged. Maps draw on demand, and Chrome can read back an idle
# WebGPU canvas as transparent, so each canvas is read in the frame that renders
# it, through the page's own function for that (renderMapsForReading in
# adapters/node/autkMapDrawing.ts); a page without it has no Autark map.
PAINT_MAP_CANVASES_JS = """async () => {
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    if (window.__curio_renderMapsForReading) await window.__curio_renderMapsForReading();
    let painted = 0;
    for (const c of document.querySelectorAll('canvas[id^="autk-grammar-map-"]')) {
        let url;
        try { url = c.toDataURL('image/png'); } catch (e) { continue; }
        c.dataset.curioCaptureBackground = JSON.stringify(
            [c.style.backgroundImage, c.style.backgroundSize, c.style.backgroundRepeat]);
        c.style.backgroundImage = `url("${url}")`;
        c.style.backgroundSize = '100% 100%';
        c.style.backgroundRepeat = 'no-repeat';
        painted += 1;
    }
    if (painted) await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    return painted;
}"""

UNPAINT_MAP_CANVASES_JS = """() => {
    for (const c of document.querySelectorAll('canvas[data-curio-capture-background]')) {
        const [image, size, repeat] = JSON.parse(c.dataset.curioCaptureBackground);
        c.style.backgroundImage = image;
        c.style.backgroundSize = size;
        c.style.backgroundRepeat = repeat;
        delete c.dataset.curioCaptureBackground;
    }
}"""


@contextmanager
def map_canvases_painted(page):
    """Autark map canvases carry their own pixels as a background while inside."""
    painted = page.evaluate(PAINT_MAP_CANVASES_JS)
    try:
        yield painted
    finally:
        if painted:
            page.evaluate(UNPAINT_MAP_CANVASES_JS)
