/**
 * Autark maps draw on demand, and a map nobody will see again is destroyed.
 *
 * autk-grammar starts each map it makes with autk-map's `draw()`, which draws
 * one frame, then only when the map's picture changes, and every map of the
 * page draws with the same GPU device. autk-map asks for that frame itself
 * after every change it can observe (its camera, its layers, its style, a
 * pick, a window resize). Curio asks a map for a frame with its
 * `requestRender()` after it changes the map itself, as `frameMaps` does after
 * it moves the camera. A map that nothing changes draws nothing, whether it
 * shows, sits out of view or is hidden in a collapsed scenario.
 *
 * The node keeps the maps its grammar made (`trackMaps`) and destroys them
 * (autk-map's `destroy()`: the GPU textures, the window listeners and the
 * map's controls) when its next run replaces them, once a redraw for a Map
 * Editor node's edit has drawn the maps in their place (`mapsShown`), and when
 * it leaves the page, a deleted node or a closed dataflow
 * (`autkGrammarBehavior`). Then it lets the grammar go, with autk-grammar's
 * own `destroy()`: each plot of width `'auto'` stops following its element's
 * width, and the handlers that link its plots to its maps are taken off.
 *
 * Every reader of the maps a grammar made takes them from `grammarMaps`.
 *
 * The e2e captures and the map framing check read a map's pixels in the
 * animation frame that renders the map (`renderMapsForReading`): Chrome can
 * read back an idle WebGPU canvas, long after its last frame, as transparent.
 * An agent's picture of a map is read in that frame too (`mapPicture`), with
 * the canvas's own `toBlob`, as the captures read it with `toDataURL`. Chrome
 * reads a WebGPU canvas that a 2D canvas draws (`drawImage`) through a copy it
 * makes only while the page composites on the GPU, and draws it transparent
 * where the page composites in software, as headless Chrome on CI's GPU
 * runners does; `toBlob` and `toDataURL` copy the frame's own texture. The
 * legend autk-map shows over the map, an element of the page and not of the
 * canvas, is read from the page's layout in that frame too and drawn into the
 * picture as plain SVG where the tab shows it (utils/viewPictures
 * `overlayOf`). An agent's picture of a plot is drawn from the SVG autk-plot
 * drew (`plotPicture`).
 */
import type { AutkMap } from '@urban-toolkit/autk-map';
import {
    drawFailed, drawsSomething, loadImage, overlayOf, PICTURE_WARNING, pictureWithinBounds, pngOf, scaledCopy,
    scaleWithin, svgPicture, type ImageLoader, type Overlay, type ViewPicture,
} from '../../utils/viewPictures';
import { RunCancelled } from './autkDbClose';

type KeptMap = Pick<AutkMap, 'requestRender' | 'destroy'>;

/** The maps the nodes keep, until they are destroyed. */
const keptMaps = new Set<KeptMap>();

/**
 * The maps *grammar*'s last run drew, one for each `map` entry of its
 * document, in the document's order (autk-grammar's `maps`).
 */
export function grammarMaps(grammar: unknown): any[] {
    const maps = (grammar as { maps?: unknown } | null | undefined)?.maps;
    return Array.isArray(maps) ? Array.from(maps) : [];
}

/** Destroy *map*: its GPU textures, window listeners and controls. */
function destroy(map: KeptMap): void {
    keptMaps.delete(map);
    try {
        map.destroy();
    } catch (error) {
        // A map that cannot be torn down must not fail the run that replaces it.
        console.warn('[autk-map] destroying a map failed:', error);
    }
}

/**
 * autk-grammar's own `destroy()` of *grammar*, which the warning names as
 * *what* when it throws: a grammar that cannot be torn down must not fail the
 * node that lets it go.
 */
function destroyGrammar(grammar: unknown, what: string): void {
    const destroyIt = (grammar as { destroy?: () => void } | null | undefined)?.destroy;
    if (typeof destroyIt !== 'function') return;
    try {
        destroyIt.call(grammar);
    } catch (error) {
        console.warn(`[autk-grammar] ${what} failed:`, error);
    }
}

/**
 * Destroy the maps a failed run of *grammar* made, which no node keeps:
 * autk-grammar's own `destroy()`, once the node has ended the run's database,
 * its own (autkDbClose `runDatabase`). A grammar that cannot be torn down
 * must not hide the failure that drops it.
 */
export function destroyFailedGrammar(grammar: unknown): void {
    destroyGrammar(grammar, 'destroying a failed run');
}

/**
 * Stop the camera tour each map of *grammar* plays (autk-grammar's `tours`:
 * the run's, or the one Curio played since), which would go on turning the
 * camera of a map that is gone.
 */
function stopTours(grammar: unknown): void {
    const tours = (grammar as { tours?: unknown } | null | undefined)?.tours;
    if (!Array.isArray(tours)) return;
    for (const tour of tours) {
        try {
            tour?.stop?.();
        } catch (error) {
            console.warn('[autk-map] stopping a camera tour failed:', error);
        }
    }
}

/**
 * Keep each map *grammar* made, for `renderMapsForReading`, until the node
 * drops it. Returns what destroys the maps, their tours stopped first, then
 * lets *grammar* go, for the node that drops them.
 *
 * autk-grammar's `destroy()` stops each plot of width `'auto'` the run drew
 * following its element, which would draw the run's rows in it again at each
 * new width the element gets. Each run lays out elements of its own (autkViews
 * `layOutPanes`), so the next run's plots never draw in the last run's. The
 * grammar's `destroy()` also destroys the run's maps, the same maps as these,
 * destroyed by then: autk-map's `destroy()` of a destroyed map does nothing.
 * And since each run's maps draw on canvases of their own, letting them go
 * unconfigures the WebGPU context of no canvas a later run's map draws on.
 */
export function trackMaps(grammar: unknown): () => void {
    const maps: KeptMap[] = grammarMaps(grammar).filter((map) => typeof map?.destroy === 'function');
    for (const map of maps) keptMaps.add(map);
    return () => {
        stopTours(grammar);
        maps.forEach(destroy);
        destroyGrammar(grammar, 'letting a run go');
    };
}

/**
 * Ask every map the nodes keep for a frame, and resolve inside the animation
 * frame that renders them. Code that goes on from the returned promise, before
 * it awaits anything else, reads each map canvas with the picture just
 * rendered into it. A page that is hidden runs no frames, so there it resolves
 * at once. A map that cannot be asked keeps its last frame, and the others
 * are still asked.
 */
export function renderMapsForReading(): Promise<void> {
    return renderForReading(keptMaps);
}

/** Ask each of *maps* for a frame, and resolve inside the animation frame
 * that renders them, as `renderMapsForReading` does for every map kept. */
function renderForReading(maps: Iterable<Pick<AutkMap, 'requestRender'>>): Promise<void> {
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return Promise.resolve();
    for (const map of maps) {
        try {
            map.requestRender();
        } catch (error) {
            console.warn('[autk-map] asking a map for a frame to read failed:', error);
        }
    }
    // Asked after the maps' own frames, so it runs after them in the same frame.
    return new Promise((resolve) => requestAnimationFrame(() => resolve()));
}

/**
 * Ask each map of *grammar* for a frame, and resolve in the frame after the
 * one that renders them, once the page shows what they drew: at once on a
 * hidden page, which runs no frames.
 */
export async function mapsShown(grammar: unknown): Promise<void> {
    await renderForReading(grammarMaps(grammar));
    await renderForReading([]);
}

/**
 * How long a run waits for the page to show it (`runShown`), in milliseconds:
 * a hidden page draws no frames, and a loaded graphics card can hold one back.
 */
const RUN_SHOWN_WITHIN_MS = 100;

/**
 * Wait until the page has shown that the node runs: a task of its own, once
 * the page's next frame is drawn, or RUN_SHOWN_WITHIN_MS later. A run on its
 * layers in memory (autkLayersInMemory) can go from its start to its end in
 * one task, in which the page draws nothing and nothing else reads it. The
 * node then keeps the Done of its last run until it has drawn again, seconds
 * later for a large layer. Fails only with `RunCancelled`, when *signal*, its
 * run's, aborts first.
 */
export async function runShown(signal?: AbortSignal): Promise<void> {
    await new Promise<void>((resolve) => {
        const late = setTimeout(resolve, RUN_SHOWN_WITHIN_MS);
        requestAnimationFrame(() => {
            clearTimeout(late);
            setTimeout(resolve, 0);
        });
    });
    if (signal?.aborted) throw new RunCancelled();
}

/**
 * How many times an agent's picture of a map reads the map, each time in a
 * frame that renders it, before it is given up, and how long the tab waits
 * between two reads: all of it well within the tab's draw time
 * (providers/agents/pictureAnswers `DRAW_WITHIN_MS`).
 */
export const MAP_READS = 5;
export const MAP_READ_PAUSE_MS = 250;

/** The frames *map* has rendered, as autk-map counts them (`renderStats`);
 * null when it does not say. */
function framesRendered(map: unknown): number | null {
    try {
        const count = (map as { renderStats?: { frameCount?: unknown } }).renderStats?.frameCount;
        return typeof count === 'number' ? count : null;
    } catch {
        return null;
    }
}

/** The picture *png* holds, decoded for a 2D canvas to draw; null when it
 * cannot be decoded. */
async function decoded(png: Blob): Promise<ImageBitmap | null> {
    try {
        return await createImageBitmap(png);
    } catch {
        return null;
    }
}

/** The legend autk-map shows over *map*'s canvas (its UI's own, an element
 * of the canvas's parent); null when the map has none. */
function legendOf(map: unknown): Element | null {
    try {
        const legend = (map as { ui?: { _legend?: unknown } } | null | undefined)?.ui?._legend;
        return legend instanceof Element ? legend : null;
    } catch {
        return null;
    }
}

/** A read of a map: its canvas copied at *scale*, and the legend the tab
 * showed over it in the same frame, null when it showed none. */
type MapRead = { copy: HTMLCanvasElement; legend: Overlay | null; scale: number };

/**
 * One read of *canvas*, which the maps *asked* draw on: in the frame that
 * renders them, the canvas's own PNG and *legend*, the legend the tab shows
 * over it, both taken before anything else is awaited; then the PNG decoded
 * and copied at the scale that brings it within the picture's bounds.
 * 'unread' when the canvas gave no PNG or it could not be decoded; null when
 * the page gives no 2D canvas to copy it onto.
 */
async function readInFrame(
    canvas: HTMLCanvasElement,
    asked: Array<Pick<AutkMap, 'requestRender'>>,
    legend: Element | null,
): Promise<MapRead | 'unread' | null> {
    await renderForReading(asked);
    // toBlob takes its picture as it is called, in this frame, while the
    // canvas holds the one just rendered into it; only the encoding comes later.
    const reading = pngOf(canvas);
    const shown = legend ? overlayOf(legend, canvas) : null;
    const png = await reading;
    const image = png ? await decoded(png) : null;
    if (!image) return 'unread';
    try {
        const scale = scaleWithin(image.width, image.height);
        const copy = scaledCopy(image, image.width, image.height, scale);
        return copy ? { copy, legend: shown, scale } : null;
    } finally {
        image.close();
    }
}

/** Draw *legend* over *copy*, a map's canvas copied at *scale*, where the tab
 * showed it, its markup loaded as an image by *load*. A legend that does not
 * load leaves the map's picture as it is, and the console says so. */
async function drawLegend(copy: HTMLCanvasElement, legend: Overlay, scale: number, load: ImageLoader): Promise<void> {
    try {
        const image = await load(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(legend.markup)}`);
        copy.getContext('2d')?.drawImage(
            image, legend.x * scale, legend.y * scale, legend.width * scale, legend.height * scale,
        );
    } catch (error) {
        console.warn(`${PICTURE_WARNING} the map's legend could not be drawn into its picture:`, error);
    }
}

/**
 * An agent's picture of *map*, one of the maps a grammar drew, as the tab
 * shows it now (utils/viewPictures): its canvas read in the frame that
 * renders it, with the legend autk-map shows over it drawn in where the tab
 * shows it (`overlayOf`, its markup loaded by *load*), at the scale that
 * brings it within the picture's bounds. The map's buttons and panels are
 * not in it. A read that gives nothing to see, a canvas that reads back blank
 * or gives no PNG, is made again in a later frame, `MAP_READS` times in all,
 * `MAP_READ_PAUSE_MS` apart. A map whose canvas has no size has drawn
 * nothing, and neither has one that was destroyed, as its node draws again;
 * one that no read shows could not be drawn, and the console says how each
 * read went and how many frames the map rendered for them.
 */
export async function mapPicture(map: unknown, load: ImageLoader = loadImage): Promise<ViewPicture> {
    const { canvas, _isDestroyed: gone } = (map ?? {}) as { canvas?: unknown; _isDestroyed?: unknown };
    if (gone || !(canvas instanceof HTMLCanvasElement) || !canvas.width || !canvas.height) return { declined: 'not-drawn' };
    // The map itself is asked for each frame, kept by a node or not.
    const asked = typeof (map as { requestRender?: unknown }).requestRender === 'function'
        ? [map as Pick<AutkMap, 'requestRender'>]
        : [];
    const legend = legendOf(map);
    const framesBefore = framesRendered(map);
    let blank = 0;
    let unread = 0;
    for (let read = 0; read < MAP_READS; read++) {
        if (read > 0) await new Promise((resolve) => setTimeout(resolve, MAP_READ_PAUSE_MS));
        const got = await readInFrame(canvas, asked, legend);
        if (got === null) return drawFailed('the page gave no 2D canvas to copy the map onto');
        if (got === 'unread') unread += 1;
        else if (drawsSomething(got.copy)) {
            if (got.legend) await drawLegend(got.copy, got.legend, got.scale, load);
            return pictureWithinBounds(got.copy);
        } else blank += 1;
    }
    const framesAfter = framesRendered(map);
    const frames = framesBefore === null || framesAfter === null
        ? ''
        : `; the map rendered ${framesAfter - framesBefore} frames for them`;
    return drawFailed(
        `no read of the map showed it: of ${MAP_READS} reads, ${blank} read back blank and ${unread} could not be read${frames}`,
    );
}

/**
 * An agent's picture of a plot a grammar drew in *element*, the plot's own
 * (autkViews `viewElementId`): the SVG autk-plot drew there, as it shows now
 * (utils/viewPictures `svgPicture`, its image loaded by *load*). A plot
 * autk-plot drew as HTML alone, such as a table, has no picture; an element
 * that is gone, or holds nothing yet, has drawn nothing.
 */
export async function plotPicture(element: Element | null, load?: ImageLoader): Promise<ViewPicture> {
    if (!element) return { declined: 'not-drawn' };
    const svg = Array.from(element.children).find((child) => child.localName === 'svg');
    if (svg) return svgPicture(svg as SVGSVGElement, load);
    return { declined: element.children.length > 0 ? 'no-picture' : 'not-drawn' };
}

// The e2e captures and the map framing check read map canvases through it
// (tests/_support/map_canvases.py, test_frontend/utils/node_drawings.py).
if (typeof window !== 'undefined') (window as any).__curio_renderMapsForReading = renderMapsForReading;
