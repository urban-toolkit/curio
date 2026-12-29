/**
 * Each Autark map opens framed on the layers it draws (#773), then turned by
 * the `camera` its document writes for it.
 *
 * autk-map's flat camera starts 10,000 world units straight above the map's
 * origin whatever its layers hold (`FlatMapRenderPath.resetCamera`): about
 * 8 km of ground across the map's height. A few blocks were a speck in the
 * middle of the map, and a city ran past every edge.
 *
 * `frameMaps` frames each flat map of a grammar on what its layers drew with
 * autk-map's own `fitBounds`: the camera looks straight down on the middle of
 * their extent, from as high as fits it on the map's canvas with 8% to spare,
 * and its far plane reaches past the ground however high that is. The extent
 * is that of the geometry each layer drew, which autk-map keeps relative to
 * the map's origin and `fitBounds` takes in the world's coordinates.
 * A map its run selects map tiles on again, those the node's tags hold, is
 * framed on them too (`showsTilesIn`): from a whole city each is a speck. So is
 * one that draws an input as map tiles on that image, whose extent its run
 * gives it (`drawsImageryIn`), but where a tile service holds the image and
 * the map's layers drew something or tiles are selected on it: such an image
 * can cover a whole country, so the map opens on those alone.
 * Buildings lift the camera by the tallest one (`fitBounds`' `height`), so
 * their roofs fit as flat ground would. The map's R key frames it the same
 * way, and `fitBounds` asks the map for a frame, since it draws on demand
 * (`autkMapDrawing`). Every map the grammar drew is framed (`grammarMaps`).
 *
 * `fitBounds` fits the size the map's renderer draws at, which autk-map sets
 * to its canvas only as the map starts and on a window resize, and a node
 * sends that resize only once its size has settled (autkGrammarBehavior). A
 * map whose node was just dragged, or beside which a pane just opened, can
 * draw at another size until then: a run sizes each map it made to its canvas
 * as it ends, before it sets the map's view (`sizeMapsToCanvas`), and a map
 * framed later, on its R key or once first shown, flat or in terrain mode, is
 * sized first too, each with autk-map's own resize (`sizeToCanvas`), so it is
 * framed at the size it is shown at.
 *
 * A framed map is then turned by the `camera` of its own `map` entry, as
 * autk-grammar turns the maps it draws by itself, through the grammar's own
 * `applyCamera`, which the node takes from the grammar it runs and gives each
 * map with its entry's camera (`attachSpecCameras`), so the map keeps it for
 * its R key and for the moment it is first shown. `applyCamera` moves the eye
 * round the point the map looks at, the camera's `center` (which the grammar's
 * run keeps for the map) or else the middle of the view, as far from it as the
 * eye is high, so it only ever turns a view that looks straight down: the
 * framed one, or autk-map's own for a map with nothing to frame. A camera's
 * `fitBounds` is Curio's framing there: the grammar's run fits the map with
 * autk-map's plain `fitBounds`, on the ground of the first layer it loaded
 * alone, and Curio frames it again on every layer, with the buildings to
 * their tops (`withoutFitBounds`). A camera's
 * `motion` is a tour, which the grammar's run starts from its own view, before
 * Curio frames the map, and which would set the camera at every frame: once
 * Curio framed and turned a map, it plays the tour again with the grammar's
 * `playCameraMotion`, from the turned view, which stops the run's. A camera's
 * `route` is a drive along a path that the grammar's run plays from views of
 * its own, setting the camera at every frame until it ends: it plays on over
 * Curio's framing, as the run started it.
 *
 * A camera's `standAt` puts the eye at a row of a table, looking the row's way
 * through a lens of its own, whatever the view was: the grammar's run finds
 * the place among the rows as their source gave them and keeps it with the map
 * it draws, and `applyCamera` stands there again on the R key. A new pick is a
 * new document, and a draw of it a new run of the grammar, which finds the new
 * place itself. A redraw that keeps the view keeps its lens too.
 *
 * A map in terrain mode (`terrain`) keeps the view its terrain fits, turned by
 * its camera, as the grammar's run left it, with the run's own tour: Curio
 * does not frame it on its layers. autk-map fits a terrain at the size the
 * map's renderer draws at, so a map whose fit may be for another size than
 * the one it is shown at is fit again, as its R key fits it: one its run
 * sized to its canvas as it ended, every one when a window resize while its
 * run loaded sized one of them after its fit, and one drawn while hidden once
 * it is first shown. Its R key sizes it to its canvas and fits the terrain
 * again, then turns it by its camera and plays its tour, as the R key of a
 * flat map does with Curio's framing.
 *
 * A node whose map is drawn again after each edit (Map Editor) keeps the view
 * instead: `mapViews` takes each map's camera before the redraw, and
 * `keepMapViews` puts it back on the new maps, flat or in terrain mode, and
 * stops the tour the run started on the new map. A map whose entry now writes
 * another camera than the one it was drawn with, its center, its tour or its
 * route included, shows that camera's view and plays its tour, and the drive
 * the run started along its route plays on. Given the panes of the documents
 * the two draws ran, each view goes back to the map of its key
 * (`autkViews.mapKey`: a map's `id`, else its index), so a map with an id
 * keeps its view wherever the document now lists it; without them, by the
 * maps' order.
 */
import type { CameraSpec } from '@urban-toolkit/autk-grammar';
import { grammarMaps } from './autkMapDrawing';
import { mapKey, type ViewPanes } from './autkViews';

/** autk-grammar's `applyCamera`: turns a map's camera as a `camera` of the document says. */
export type ApplyCamera = (map: any, camera: CameraSpec) => void;

/** autk-grammar's `playCameraMotion`: plays a camera tour on a map from the view it has, stopping the one it played. */
export type PlayCameraMotion = (map: any, motion: NonNullable<CameraSpec['motion']>) => { done: Promise<void>; stop(): void };

/**
 * Set on a map: the `camera` of its own `map` entry, with the `applyCamera`
 * that turns the map by it and the `playCameraMotion` that plays its tour.
 */
const SPEC_CAMERA = Symbol.for('curio.autk.specCamera');
type SpecCamera = { camera: CameraSpec; applyCamera: ApplyCamera; playCameraMotion?: PlayCameraMotion };

/**
 * Give each map *grammar* drew the `camera` its own entry of *spec*'s `map`
 * writes, with autk-grammar's *applyCamera*, which turns the map by it each
 * time Curio frames it, and *playCameraMotion*, which plays its tour after
 * that turn. *spec* is the document the grammar ran; its maps are in the order
 * of its entries (`grammarMaps`), a `map` that is one object being the first.
 */
export function attachSpecCameras(
    grammar: unknown, spec: any, applyCamera: ApplyCamera, playCameraMotion?: PlayCameraMotion,
): void {
    const entries: any[] = spec?.map ? (Array.isArray(spec.map) ? spec.map : [spec.map]) : [];
    grammarMaps(grammar).forEach((map, index) => {
        const camera = entries[index]?.camera;
        if (!map || camera === null || typeof camera !== 'object' || Array.isArray(camera)) return;
        const turn: SpecCamera = { camera, applyCamera, ...(playCameraMotion ? { playCameraMotion } : {}) };
        map[SPEC_CAMERA] = turn;
    });
}

/**
 * The camera *map*'s entry writes, as a key that is the same for the same
 * camera, however its fields are ordered: its zoom, pitch and bearing, which
 * the e2e framing check reads; none when it writes no camera.
 */
function cameraKey(map: any): string | undefined {
    const camera = (map?.[SPEC_CAMERA] as SpecCamera | undefined)?.camera;
    return camera ? JSON.stringify([camera.zoom ?? null, camera.pitch ?? null, camera.bearing ?? null]) : undefined;
}

/** The `center` *map*'s camera writes, as a key; none when it writes none. */
function centerKey(map: any): string | undefined {
    const center = (map?.[SPEC_CAMERA] as SpecCamera | undefined)?.camera?.center;
    return Array.isArray(center) ? JSON.stringify(center) : undefined;
}

/** The tour *map*'s camera writes (`motion`), as a key the same however each step's fields are ordered; none when it writes none. */
function tourKey(map: any): string | undefined {
    const motion = (map?.[SPEC_CAMERA] as SpecCamera | undefined)?.camera?.motion;
    if (!Array.isArray(motion)) return undefined;
    return JSON.stringify(motion.map((step: any) => [step?.type ?? null, step?.amount ?? null, step?.seconds ?? null, step?.pan ?? null]));
}

/** The drive *map*'s camera writes (`route`), as a key the same however its fields are ordered; none when it writes none. */
function routeKey(map: any): string | undefined {
    const route = (map?.[SPEC_CAMERA] as SpecCamera | undefined)?.camera?.route;
    if (!route || typeof route !== 'object') return undefined;
    const { path, bbox, driveSeconds, turnSeconds, riseSeconds, eyeHeight, lookAhead } = route;
    return JSON.stringify([path, bbox, driveSeconds, turnSeconds, riseSeconds, eyeHeight, lookAhead]);
}

/** The place *map*'s camera stands at (`standAt`: its table, the row picked, its direction and its lens), as a key; none when it stands at none. */
function standKey(map: any): string | undefined {
    const stand = (map?.[SPEC_CAMERA] as SpecCamera | undefined)?.camera?.standAt as any;
    if (!stand || typeof stand !== 'object') return undefined;
    const { dataRef, key, picked, direction, fov } = stand;
    return JSON.stringify([dataRef, key, picked, direction?.bearing, direction?.pitch, direction?.vector, fov]);
}

/** The system *map*'s workspace is kept in, as a key; none for autk-db's own, World Mercator. */
function systemKey(map: any): string | undefined {
    const crs = map?.workspaceCrs;
    return typeof crs === 'string' && crs !== 'EPSG:3395' ? crs : undefined;
}

/**
 * Whether *view* was taken under the camera *map*'s entry writes now: its
 * zoom, pitch and bearing, its center, its tour, its route and the place it
 * stands at. A view of another system is no view of this map: its numbers are
 * of another place here.
 */
const sameCamera = (view: MapView, map: any): boolean =>
    view.camera === cameraKey(map) && view.center === centerKey(map) && view.tour === tourKey(map) && view.route === routeKey(map)
    && view.stand === standKey(map) && view.crs === systemKey(map);

/**
 * What tells the person that something failed on a map once its run has
 * ended: its node's toast. autk-map 5 throws where autk-map 4 logged, and the
 * map's R key, the window resize that frames a map drawn while hidden and a
 * camera tour have no run to fail.
 */
export type MapProblem = (message: string) => void;

/** Set on a map: the `MapProblem` of the node that drew it. */
const PROBLEM = Symbol.for('curio.autk.mapProblem');

/** Give each of *maps* the node's *report*, when the node gives one. */
function reportOn(maps: any[], report: MapProblem | undefined): void {
    if (!report) return;
    for (const map of maps) if (map) map[PROBLEM] = report;
}

/**
 * Tell the person that *what* failed on *map*, in the words autk-map or the
 * grammar threw: through its node's report, else on the console.
 */
function reportProblem(map: any, what: string, error: unknown): void {
    const message = `${what}: ${error instanceof Error ? error.message : String(error)}`;
    const report = map?.[PROBLEM] as MapProblem | undefined;
    if (report) report(message);
    else console.warn('[autk-map]', message);
}

/**
 * Play the tour of *map*'s camera, its `motion`, from the view the map has
 * now, with the grammar's player, which stops the tour the map was playing,
 * the run's own among them. Nothing for a camera with no tour.
 */
function playTour(map: any): void {
    const turn = map?.[SPEC_CAMERA] as SpecCamera | undefined;
    const motion = turn?.camera?.motion;
    if (!turn?.playCameraMotion || !Array.isArray(motion) || motion.length === 0) return;
    try {
        turn.playCameraMotion(map, motion);
    } catch (error) {
        // The run took this tour from the same tilt; a map that cannot play it keeps its view.
        reportProblem(map, "The map's camera tour could not play", error);
    }
}

/**
 * Stop the tour the grammar's run started on its map *index*, from the view
 * it drew the map at, which would set the camera at every frame (autk-grammar's
 * `tours`): the view put back on that map stays.
 */
function stopRunTour(grammar: unknown, index: number): void {
    const tours = (grammar as { tours?: ReadonlyArray<{ stop?: () => void } | undefined> } | null | undefined)?.tours;
    try {
        tours?.[index]?.stop?.();
    } catch (error) {
        console.warn('[autk-map] stopping the camera tour failed:', error);
    }
}

/**
 * Turn *map* by the `camera` of its own entry, from a view that looks straight
 * down: autk-grammar's `applyCamera` puts the eye `pitch` degrees from straight
 * down, facing `bearing`, as far from the point the map looks at as the eye is
 * high, or as `zoom` says. False when the entry writes no camera.
 */
function turnBySpecCamera(map: any): boolean {
    const turn = map?.[SPEC_CAMERA] as SpecCamera | undefined;
    if (!turn) return false;
    turn.applyCamera(map, withoutFitBounds(turn.camera));
    keepZoomScale(map, turn.camera);
    return true;
}

/**
 * What gave a camera's `zoom` its distance when Curio last turned a map by
 * it, as autk-grammar's `applyCamera` reads it: the height of the map's
 * canvas in CSS pixels, the camera's vertical field of view in radians, and
 * the CRS of the map's workspace, whose world's width a zoom level shows in
 * 2^zoom tiles of 256 pixels. The e2e framing check reads it with the map's
 * view (`mapViews`) to know how far the zoom put the eye.
 */
export type ZoomScale = { height: number; fovy: number; crs: string };

/** Set on a map Curio turned by a camera with a `zoom`: that zoom's `ZoomScale`. */
const ZOOM_SCALE = Symbol.for('curio.autk.zoomScale');

/**
 * Keep on *map* the scale its camera's `zoom` was just turned at; none when
 * the camera writes no zoom, or the canvas has no height, where `applyCamera`
 * skips the zoom and keeps the eye's distance.
 */
function keepZoomScale(map: any, camera: CameraSpec): void {
    const height = map.canvas?.clientHeight;
    const fovy = typeof map.camera?.getFovyRadians === 'function' ? map.camera.getFovyRadians() : NaN;
    if (typeof camera.zoom === 'number' && height > 0 && Number.isFinite(fovy)) {
        const scale: ZoomScale = { height, fovy, crs: String(map.workspaceCrs ?? '') };
        map[ZOOM_SCALE] = scale;
    } else {
        delete map[ZOOM_SCALE];
    }
}

/**
 * *camera* without its `fitBounds`, which asks the grammar's `applyCamera` to
 * fit the map with autk-map's plain `fitBounds`, on the ground of the first
 * layer it loaded alone: the view Curio turns stands in for that fit, framed
 * on every layer with the buildings to their tops (`frameMap`), or autk-map's
 * own for a map with nothing to frame.
 */
function withoutFitBounds(camera: CameraSpec): CameraSpec {
    if (!('fitBounds' in camera)) return camera;
    const { fitBounds: _fit, ...turn } = camera;
    return turn;
}

/**
 * Build *map*'s matrices for the camera it was just given, at the size its
 * canvas draws at, and ask it for a frame: a map that draws on demand draws
 * the camera it was given.
 */
function drawGivenCamera(map: any): void {
    const { pixelWidth, pixelHeight } = map.renderer ?? {};
    if (pixelWidth > 0 && pixelHeight > 0) map.camera.resize(pixelWidth, pixelHeight);
    map.requestRender?.();
}

/** What a map's layers drew, in its world units, and the tallest height. */
export type MapExtent = { minX: number; minY: number; maxX: number; maxY: number; top: number };

/** Each vertex a layer drew, as autk-map keeps it: x, y (and z) runs. */
function drawnVertices(layer: any): { values: ArrayLike<number>; stride: number } | null {
    // A points layer keeps one x, y pair a point; every other layer its mesh,
    // and a buildings layer's mesh has a height for each vertex.
    if (ArrayBuffer.isView(layer?.pointInstances)) return { values: layer.pointInstances, stride: 2 };
    if (ArrayBuffer.isView(layer?.position)) return { values: layer.position, stride: layer._dimension === 3 ? 3 : 2 };
    return null;
}

/** The extent of what *layers* drew, or null when they drew nothing. */
export function drawnExtent(layers: any[]): MapExtent | null {
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity, top = 0;
    for (const layer of layers) {
        const drawn = drawnVertices(layer);
        if (!drawn) continue;
        const { values, stride } = drawn;
        for (let i = 0; i + 1 < values.length; i += stride) {
            const x = values[i], y = values[i + 1];
            if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
            if (stride === 3 && values[i + 2] > top) top = values[i + 2];
        }
    }
    return Number.isFinite(minX) ? { minX, minY, maxX, maxY, top } : null;
}

/** Set on a map that draws an input as map tiles: the extent of that image, in the world's coordinates, and whether a tile service holds it. */
const IMAGERY = Symbol.for('curio.autk.imagery');
type Imagery = { extent: number[]; fromService: boolean };

/**
 * Keep on *map* that the image it draws as map tiles lies in *extent*, west,
 * south, east and north in the map's CRS, and whether a tile service holds it
 * (*fromService*): autk-map asks for the tiles of its view and knows no extent
 * of theirs.
 */
export function drawsImageryIn(map: any, extent: readonly number[], fromService = false): void {
    if (extent.length !== 4 || !extent.every(Number.isFinite)) return;
    const imagery: Imagery = { extent: [...extent], fromService };
    map[IMAGERY] = imagery;
}

/** Set on a map its run selects map tiles on again: their extent, in the world's coordinates. */
const SELECTED_TILES = Symbol.for('curio.autk.selectedTiles');

/**
 * Keep on *map* that the map tiles its run selects on it again lie in *extent*,
 * west, south, east and north in the map's CRS.
 */
export function showsTilesIn(map: any, extent: readonly number[]): void {
    if (extent.length !== 4 || !extent.every(Number.isFinite)) return;
    map[SELECTED_TILES] = [...extent];
}

/**
 * The extent *map* is framed on, in the world's coordinates, or null when it
 * draws nothing: all it draws, its layers, the tiles its run selected on it
 * again and the image under them, or its layers and those tiles alone, when it
 * has any, over an image a tile service holds.
 */
function shownExtent(map: any): MapExtent | null {
    const origin = originOf(map);
    if (!origin) return null;
    const [x, y] = origin;
    const layers = drawnExtent(map.layerManager?.layers ?? []);
    const tiles = map[SELECTED_TILES] as number[] | undefined;
    const imagery = map[IMAGERY] as Imagery | undefined;
    const extents = [
        ...(layers ? [[layers.minX + x, layers.minY + y, layers.maxX + x, layers.maxY + y]] : []),
        ...(tiles ? [tiles] : []),
        ...(imagery && !((layers || tiles) && imagery.fromService) ? [imagery.extent] : []),
    ];
    if (extents.length === 0) return null;
    return {
        minX: Math.min(...extents.map((extent) => extent[0])),
        minY: Math.min(...extents.map((extent) => extent[1])),
        maxX: Math.max(...extents.map((extent) => extent[2])),
        maxY: Math.max(...extents.map((extent) => extent[3])),
        top: layers?.top ?? 0,
    };
}

/** The canvas a map draws into, when it is laid out. */
function shownCanvas(map: any): HTMLCanvasElement | null {
    const canvas = map?.canvas;
    return canvas && canvas.offsetWidth > 0 && canvas.offsetHeight > 0 ? canvas : null;
}

/**
 * Whether *map* draws at another size than its canvas is laid out at. autk-map
 * sizes a map's renderer to its canvas only as the map starts and on a window
 * resize, and a node sends that resize only once its size has settled
 * (autkGrammarBehavior): a map made, or sized by another node's resize, while
 * its node was at a size it has left since draws at that size until the next
 * one. False for a map that is destroyed or whose canvas is not laid out.
 */
export function sizedOffCanvas(map: any): boolean {
    const canvas = shownCanvas(map);
    const renderer = map?.renderer;
    if (!canvas || map._isDestroyed || typeof renderer?.cssWidth !== 'number' || typeof renderer?.cssHeight !== 'number') {
        return false;
    }
    return renderer.cssWidth !== canvas.offsetWidth || renderer.cssHeight !== canvas.offsetHeight;
}

/**
 * Size *map* to its canvas when it draws at another size (`sizedOffCanvas`),
 * with autk-map's own resize, the one a window resize runs
 * (`ResizeEvents.resize`): its camera and its renderer to the canvas's size,
 * the renderer at the window's device pixel ratio, then its controls.
 * autk-map's types keep the map's `_resizeEvents` protected, as they keep its
 * `_isDestroyed`, and its `_terrainRenderPath` private; Curio reads both of
 * those too. The renderer builds its GPU targets again, so a map that draws
 * at its canvas's size is left as it is. True when it sized the map.
 */
export function sizeToCanvas(map: any): boolean {
    if (!sizedOffCanvas(map) || typeof map._resizeEvents?.resize !== 'function') return false;
    map._resizeEvents.resize();
    return true;
}

/**
 * Set on a map in terrain mode whose run may have fit it to its terrain at
 * another size than the one it is shown at: `frameMaps` fits it again.
 */
const FIT_AGAIN = Symbol.for('curio.autk.fitAgain');

/**
 * Size each map of *grammar* to its canvas (`sizeToCanvas`) as its run ends,
 * before its view is set: a resize of its node that came while the run
 * loaded found only the maps of the run before, and was dropped when none of
 * them drew at another size than its canvas. The run fit each map in terrain
 * mode to its terrain at the size its renderer drew at then (autk-map's
 * `resetCamera`), so one is marked to be fit again (`FIT_AGAIN`) when it is
 * sized now, and every one when a window resize while the run loaded sized
 * one of them after its fit (*resizedWhileLoading*): autk-map's own listener
 * sizes a map that draws at another size than its canvas, and a resize that
 * leaves a map at its size leaves its fit as it was.
 */
export function sizeMapsToCanvas(grammar: unknown, resizedWhileLoading = false): void {
    for (const map of grammarMaps(grammar)) {
        const sized = sizeToCanvas(map);
        if (map?._terrainRenderPath && (sized || resizedWhileLoading)) map[FIT_AGAIN] = true;
    }
}

/**
 * Frame *map* on what it draws (`shownExtent`) with autk-map's `fitBounds`,
 * then turn it by its camera; false when it drew nothing to frame or is not
 * shown.
 */
function frameMap(map: any): boolean {
    const camera = map?.camera;
    if (!shownCanvas(map) || typeof map.fitBounds !== 'function' || typeof camera?.getEye !== 'function') return false;
    const extent = shownExtent(map);
    // One point has no extent to fit: autk-map's own view stays.
    if (!extent || (extent.maxX <= extent.minX && extent.maxY <= extent.minY)) return false;
    // fitBounds fits the size the renderer draws at, which can still be the
    // node's size before its last resize was sent: `reframe` sized the map
    // already, `showFramedViews` has not.
    sizeToCanvas(map);
    map.fitBounds([extent.minX, extent.minY, extent.maxX, extent.maxY], { height: extent.top });
    const framed: FramedView = { eye: [...camera.getEye()], lookAt: [...camera.getLookAt()], up: [...camera.getUp()] };
    map[FRAMED_VIEW] = framed;
    // fitBounds built the camera's matrices and asked for a frame: a turn needs both again.
    if (turnBySpecCamera(map)) drawGivenCamera(map);
    map[VIEWED] = true;
    return true;
}

const FRAMED = Symbol.for('curio.autk.framedMap');
/** Set on a map Curio frames: autk-map's own `resetCamera`, which its R key ran before. */
const OWN_RESET = Symbol.for('curio.autk.ownReset');
/** Set on a map whose camera Curio framed or put back: a view worth keeping. */
const VIEWED = Symbol.for('curio.autk.viewedMap');
/**
 * Set on a map Curio framed: the view it framed it at, straight down, before
 * its camera turned it; a map whose view was put back keeps the one it had.
 */
const FRAMED_VIEW = Symbol.for('curio.autk.framedView');
type FramedView = { eye: number[]; lookAt: number[]; up: number[] };

/** Whether *map* is a flat map, whose camera Curio frames; terrain mode fits its own. */
const isFlat = (map: any): boolean => !!map && !map._terrainRenderPath && typeof map.resetCamera === 'function';

/** Whether *map* has a camera Curio keeps across a redraw and puts back on its R key: a flat map or one in terrain mode. */
const keepsAView = (map: any): boolean => !!map && typeof map.resetCamera === 'function';

/**
 * Frame *map* on its layers and turn it by its camera, then play its tour. A
 * map in terrain mode fits its own camera to its terrain, and a map with
 * nothing to frame takes autk-map's own view: either is then turned by its
 * camera, as autk-grammar turns its own maps. The map is sized to its canvas
 * first (`sizeToCanvas`): each fit is for the size its renderer draws at,
 * which, when its R key is pressed before its node's resize goes out, is still
 * the node's size before it. Throws what autk-map or the grammar throws: a run
 * fails with it.
 */
function reframe(map: any): void {
    sizeToCanvas(map);
    if (map._terrainRenderPath || !frameMap(map)) {
        map[OWN_RESET]();
        if (turnBySpecCamera(map)) drawGivenCamera(map);
    }
    playTour(map);
}

/**
 * The map's R key sizes it to its canvas, frames it on its layers and turns
 * it by its camera, then plays its tour (`reframe`). It runs outside any run,
 * so what fails is told to the person (`reportProblem`), and the map shows the
 * view it got to.
 */
function frameOnReset(map: any): void {
    if (map[FRAMED]) return;
    map[OWN_RESET] = map.resetCamera.bind(map);
    map.resetCamera = () => {
        try {
            reframe(map);
        } catch (error) {
            reportProblem(map, 'The map could not be framed and turned by its camera', error);
        }
    };
    map[FRAMED] = true;
}

/**
 * Frame each flat map of *grammar* on its layers, turn it by its camera and
 * play its tour, now or, for a map drawn while hidden (a collapsed scenario's
 * member), when it is first shown: Curio resizes a map that is shown with a
 * window resize, which autk-map handles before this listener, added later,
 * runs. Either way the map is framed at the size its canvas is laid out at:
 * one that still draws at another size, as a map made while its node's
 * resize waits for the node to settle does, is sized to its canvas first
 * (`sizeToCanvas`). A map in terrain mode keeps the view its run gave it,
 * fit to its terrain and turned by its camera, unless that fit may be for
 * another size than the one it is shown at: one its run's end marked so
 * (`sizeMapsToCanvas`) is fit again now, and one drawn while hidden once it
 * is first shown, each then turned by its camera, with its tour played from
 * there, as its R key does. What fails now fails the run; what fails later,
 * on the R key or once a hidden map is shown, goes to *report*, the node's.
 */
export function frameMaps(grammar: any, report?: MapProblem): void {
    for (const map of grammarMaps(grammar)) {
        if (!keepsAView(map)) continue;
        reportOn([map], report);
        frameOnReset(map);
        const fitAgain = map[FIT_AGAIN] === true;
        delete map[FIT_AGAIN];
        if (shownCanvas(map)) {
            if (isFlat(map) || fitAgain) reframe(map);
            continue;
        }
        const onShown = () => {
            if (map._isDestroyed) window.removeEventListener('resize', onShown);
            else if (shownCanvas(map)) {
                window.removeEventListener('resize', onShown);
                // The guarded R key: no run is under way to fail.
                map.resetCamera();
            }
        };
        window.addEventListener('resize', onShown);
    }
}

/**
 * Where a map's camera stands, the origin of the world it stands in, the
 * camera its entry wrote when it was drawn, when it wrote one (`cameraKey`:
 * its zoom, pitch and bearing; `centerKey`, `tourKey`, `routeKey` and
 * `standKey`: its center, its tour, its route and the place it stands at, when
 * it wrote them), the angle of its lens over the map's height, in radians, for
 * a camera that stands at a place, the system of its workspace, when that is
 * not autk-db's own, the view Curio framed
 * it at before that camera turned it, when it did, the scale that camera's
 * zoom was turned at, when it writes a zoom (`ZoomScale`), and the map's key
 * in the document it was drawn from, when that was given.
 */
export type MapView = {
    eye: number[]; lookAt: number[]; up: number[]; origin: number[] | null; camera?: string;
    center?: string; tour?: string; route?: string; stand?: string; fovy?: number; crs?: string; framed?: FramedView;
    zoomScale?: ZoomScale; key?: string | number;
};

/**
 * The origin autk-map draws *map*'s layers relative to: the middle of the
 * first layer it loaded (its LayerManager's), or null before it has one.
 */
function originOf(map: any): number[] | null {
    try {
        const manager = map?.layerManager;
        if (!manager || manager.hasOrigin === false) return null;
        return Array.isArray(manager.origin) ? [...manager.origin] : null;
    } catch {
        return null;
    }
}

/**
 * The view of each map *grammar* drew, in its order: null for one with no view
 * to keep. A map drawn while hidden and never shown since has autk-map's own
 * camera, which no one framed or moved: the next draw frames its map instead.
 * Given *panes*, those of the document the grammar ran, each view holds its
 * map's key.
 */
export function mapViews(grammar: any, panes?: ViewPanes | null): Array<MapView | null> {
    return grammarMaps(grammar).map((map, index) => {
        const camera = map?.camera;
        if (!keepsAView(map) || typeof camera?.getEye !== 'function') return null;
        if (!map[VIEWED] && !shownCanvas(map)) return null;
        try {
            const view: MapView = {
                eye: [...camera.getEye()],
                lookAt: [...camera.getLookAt()],
                up: [...camera.getUp()],
                origin: originOf(map),
            };
            const written = cameraKey(map);
            if (written !== undefined) view.camera = written;
            const center = centerKey(map);
            if (center !== undefined) view.center = center;
            const tour = tourKey(map);
            if (tour !== undefined) view.tour = tour;
            const route = routeKey(map);
            if (route !== undefined) view.route = route;
            const stand = standKey(map);
            if (stand !== undefined) {
                view.stand = stand;
                view.fovy = camera.getFovyRadians();
            }
            const crs = systemKey(map);
            if (crs !== undefined) view.crs = crs;
            const framed = map[FRAMED_VIEW] as FramedView | undefined;
            if (framed) view.framed = { eye: [...framed.eye], lookAt: [...framed.lookAt], up: [...framed.up] };
            const scale = map[ZOOM_SCALE] as ZoomScale | undefined;
            if (scale) view.zoomScale = { ...scale };
            if (panes) view.key = mapKey(panes, index);
            return view;
        } catch {
            return null;
        }
    });
}

/**
 * Put *map*'s camera at *view*, moved by however far the map's origin moved,
 * so the same ground stays in view, and keep the view it was framed at, moved
 * the same way; false when the map has no camera to set.
 */
function putBackView(map: any, view: MapView): boolean {
    const camera = map?.camera;
    if (typeof camera?.resetCamera !== 'function' || !map.renderer) return false;
    const origin = originOf(map);
    const shift = (i: number) => (
        view.origin && origin && Number.isFinite(view.origin[i]) && Number.isFinite(origin[i])
            ? view.origin[i] - origin[i]
            : 0
    );
    const moved = (point: number[]) => point.map((value, i) => value + shift(i));
    camera.resetCamera([...view.up], moved(view.lookAt), moved(view.eye));
    // resetCamera sets autk-map's own lens, of 45 degrees: a map that stands
    // at a place keeps its own, as the grammar's applyCamera sets it.
    if (view.fovy !== undefined) camera.restoreState({ ...camera.saveState(), fovyRadians: view.fovy });
    if (view.framed) {
        const framed: FramedView = { eye: moved(view.framed.eye), lookAt: moved(view.framed.lookAt), up: [...view.framed.up] };
        map[FRAMED_VIEW] = framed;
    }
    if (view.zoomScale) map[ZOOM_SCALE] = { ...view.zoomScale };
    drawGivenCamera(map);
    map[VIEWED] = true;
    return true;
}

/**
 * Show each flat map of *grammar* that its entry's `camera` turns at the view
 * Curio framed it at, straight down on its layers, before the turn: the very
 * view it was given then (`FRAMED_VIEW`), whatever size its canvas is laid out
 * at now, or, for a map it holds none of, a framing made now. Return what puts
 * the turned views back. The e2e framing check (#773) reads such a map framed,
 * as it reads a map with no camera, then reads its turn
 * (`window.__curio_showMapsFramed`, `window.__curio_mapViews`).
 */
export function showFramedViews(grammar: any): () => void {
    const views = mapViews(grammar);
    const turned = grammarMaps(grammar).flatMap((map, index) => (
        isFlat(map) && map[SPEC_CAMERA] ? [{ map, view: views[index] }] : []
    ));
    for (const { map } of turned) {
        const framed = map[FRAMED_VIEW] as FramedView | undefined;
        if (framed && typeof map.camera?.resetCamera === 'function' && map.renderer) {
            map.camera.resetCamera([...framed.up], [...framed.lookAt], [...framed.eye]);
            drawGivenCamera(map);
            continue;
        }
        const turn = map[SPEC_CAMERA];
        delete map[SPEC_CAMERA];
        try {
            frameMap(map);
        } finally {
            map[SPEC_CAMERA] = turn;
        }
    }
    return () => keepMapViews({ maps: turned.map(({ map }) => map) }, turned.map(({ view }) => view));
}

/**
 * Put each map of *grammar*, flat or in terrain mode, back on the view
 * *views* holds for it, as `mapViews` took it from the maps the last draw
 * made, so a draw after an edit keeps the view the person zoomed and panned
 * to, or the one its camera turned it to: the view is put back as it was,
 * never turned again, and the tour the run started on the map is stopped. A
 * view that holds its map's key goes back to the map of that key among
 * *panes*, those of the document the grammar ran; any other to the map at its
 * place. autk-map draws a map's layers relative to the middle of the first
 * layer it loads, which a removed feature at its edge moves; the camera moves
 * with it. A map with no view to keep, or whose entry writes another camera
 * than the one its view was taken under, is framed and turned by its camera
 * and plays its tour, as `frameMaps` does it, and every map's R key frames
 * and turns it, telling *report* what fails then.
 */
export function keepMapViews(
    grammar: any, views: ReadonlyArray<MapView | null>, panes?: ViewPanes | null, report?: MapProblem,
): void {
    const byKey = !!panes && views.some((view) => view?.key !== undefined);
    grammarMaps(grammar).forEach((map, index) => {
        const taken = byKey
            ? views.find((view) => view?.key === mapKey(panes, index)) ?? null
            : views[index];
        const view = taken && sameCamera(taken, map) ? taken : null;
        reportOn([map], report);
        if (!view || !keepsAView(map) || !putBackView(map, view)) {
            frameMaps({ maps: [map] });
            return;
        }
        stopRunTour(grammar, index);
        frameOnReset(map);
    });
}
