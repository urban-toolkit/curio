/**
 * The maps of an Autark node that draw an input as map tiles: a large
 * orthophoto, or the images of a raster collection's table, streamed under the
 * map's layers as the camera moves.
 *
 * A map names the input as its basemap, `"basemap": {"source": {"urlTemplate":
 * "input_0", "attribution": "Cook County"}}` (contracts/autkGrammar
 * `autkMapTiles`). autk-map takes a tile service's address there, so the
 * grammar runs a copy of the document with the address of the input's tiles
 * filled in (`runWithTiles`, adapters/node/autkMapTileLinks): a signed link to
 * this Curio, or the address of the tile service that holds the image, as the
 * service takes it. The document itself never holds either: the saved one, the
 * shared one and what an agent reads all name the input. What the node says
 * never holds a signed link.
 *
 * The rest is what autk-map does with any basemap: it asks for the tiles its
 * view needs, draws them under every layer, lists them in its layer menu by the
 * basemap's `title`, and shows their credit.
 */
import { autkMapTilesInput } from '../../contracts/autkGrammar';
import type { RenderCounts } from '../../utils/renderOutcome';
import { grammarMaps } from './autkMapDrawing';
import { drawnTilesOf, tileLayerOf } from './autkMapState';
import { mayPass, pause, tilesLink, tilesRefusal, type RunTiles, type TilesLink } from './autkMapTileLinks';
import { drawsImageryIn } from './autkMapView';
import { mapEntries } from './autkViews';

/** The credit of an image that neither the document nor the image names one for: autk-map takes no tile source without one. */
const NO_CREDIT = 'Imagery from this dataflow';

/**
 * The tile source of the map *entry*, with *link*'s address: the document's
 * own, with the zooms and the size of the image's tiles. Its `maxZoom` stands
 * when it is lower than the image's, and so does its credit, unless blank.
 */
function sourceWith(entry: any, link: TilesLink): any {
    const written = entry.basemap.source;
    const credit = typeof written.attribution === 'string' ? written.attribution.trim() : written.attribution;
    const lower = Number.isInteger(written.maxZoom) && written.maxZoom >= link.minZoom && written.maxZoom < link.maxZoom;
    return {
        ...written,
        urlTemplate: link.urlTemplate,
        minZoom: link.minZoom,
        maxZoom: lower ? written.maxZoom : link.maxZoom,
        tileSize: link.tileSize,
        attribution: credit || link.attribution?.trim() || NO_CREDIT,
    };
}

/** The view that shows all of *bounds*: their middle, at the zoom that gives their longer side 512 CSS pixels. */
function viewOf([west, south, east, north]: TilesLink['bounds']): { center: [number, number]; zoom: number } {
    const latitude = (south + north) / 2;
    const span = Math.max(east - west, (north - south) / Math.cos((latitude * Math.PI) / 180));
    return { center: [(west + east) / 2, latitude], zoom: Math.min(30, Math.max(0, Math.log2((2 * 360) / span))) };
}

/**
 * The camera the grammar's run gives the map *entry* of the image of *bounds*.
 * A map whose layers draw nothing takes its place in the world from the
 * camera's `center` and `zoom` alone, so each that the document leaves out is
 * the image's. Only that run reads them: Curio then frames the map itself, on
 * what it draws, and turns it by the document's own camera (autkMapView). A
 * `fitBounds`, which that framing stands in for, takes no center beside it. A
 * map on terrain keeps the view of its ground, unless it has nothing else to
 * take one from, and a `route` is a view of its own.
 */
function cameraWith({ camera, terrain, layerRefs }: any, bounds: TilesLink['bounds']): any {
    const onItsGround = terrain && (terrain.tileSource === undefined || layerRefs?.length > 0);
    if (onItsGround || camera?.route) return camera;
    const { fitBounds: _framed, ...own } = camera ?? {};
    return { ...viewOf(bounds), ...own };
}

/**
 * The document the grammar runs for *spec*: each map that draws an input as map
 * tiles gets their address, and a view of them where it writes none, and one
 * whose image is not at hand goes without its basemap. *spec* is left as it
 * is, and is the one that runs when no map changes.
 */
export function documentWithTiles(spec: any, { links }: Pick<RunTiles, 'links'>): any {
    const written = mapEntries(spec);
    const maps = written.map((entry) => {
        if (!entry?.basemap) return entry;
        const { basemap, ...rest } = entry;
        const input = autkMapTilesInput(entry);
        const link = input === null ? undefined : links.get(input);
        if (input !== null && !link) return rest;
        // The grammar reads the layer list of a map with a basemap, which a map of a basemap alone can leave out.
        const listed = { ...entry, layerRefs: entry.layerRefs ?? [] };
        if (!link) return entry.layerRefs ? entry : listed;
        const camera = cameraWith(entry, link.bounds);
        return { ...listed, basemap: { ...basemap, source: sourceWith(entry, link) }, ...(camera ? { camera } : {}) };
    });
    if (maps.every((entry, index) => entry === written[index])) return spec;
    return { ...spec, map: Array.isArray(spec.map) ? maps : maps[0] };
}

/** What the maps of a document draw by their basemaps, beside their layers (`basemapsDrawn`). */
export type BasemapsDrawn = {
    /** Whether each map, by its place in the document, draws with no layer. */
    draws: boolean[];
    /** The inputs asked for as map tiles, one for each map, but one the maps go without (`RunTiles.unread`). */
    images: string[];
    /** Those of them whose image is at hand. */
    atHand: string[];
    /** The maps that ask for a tile service's tiles and for no layer, which draw. */
    services: number;
};

/**
 * What the maps of *spec* draw by their basemaps, given what a run has of the
 * inputs they name (*tiles*): the image of an input at hand, whether or not the
 * map has a layer to draw, and a tile service's tiles where the document writes
 * no layer. Beside layers, a service's tiles are no reason to keep a map whose
 * layers all went.
 */
export function basemapsDrawn(spec: any, { links, unread }: Pick<RunTiles, 'links' | 'unread'>): BasemapsDrawn {
    const maps = mapEntries(spec).map((entry) => {
        const input = autkMapTilesInput(entry);
        const service = input === null && Boolean(entry?.basemap)
            && !(Array.isArray(entry.layerRefs) && entry.layerRefs.length > 0);
        return { input, service, draws: service || (input !== null && links.has(input)) };
    });
    const images = maps.flatMap(({ input }) => (input === null || unread.has(input) ? [] : [input]));
    return {
        draws: maps.map((map) => map.draws),
        images,
        atHand: images.filter((input) => links.has(input)),
        services: maps.filter((map) => map.service).length,
    };
}

/**
 * *counts*, what a document's layers ask for and draw (utils/renderOutcome),
 * with its basemaps: each is a layer asked for, and one that draws a layer
 * drawn. A basemap that draws needs no rows, so none are claimed then. An image
 * asked for while nothing is at hand is a known zero, as a table is.
 */
export function countedWithBasemaps(counts: RenderCounts, { images, atHand, services }: BasemapsDrawn): RenderCounts {
    if (images.length + services === 0) return counts;
    const { layersRequested = 0, layersResolved = 0, layersDrawn = 0, requestedRefs = [], availableRefs = [] } = counts;
    const drawn = atHand.length + services;
    return {
        ...counts,
        layersRequested: layersRequested + images.length + services,
        layersResolved: layersResolved + drawn,
        layersDrawn: layersDrawn + drawn,
        requestedRefs: [...images, ...requestedRefs],
        availableRefs: [...new Set([...atHand, ...availableRefs])],
        rowsIn: drawn > 0 ? undefined : availableRefs.length === 0 ? 0 : counts.rowsIn,
        sourceRows: drawn > 0 ? undefined : counts.sourceRows,
    };
}

/** The address of a map tile of Curio's own, or of all of an image's, wherever a text holds one. A tile service's is public, and stays. */
const TILE_ADDRESS = /(?:https?:\/\/[^\s"'<>()]{1,200}?)?\/api\/(?:projects\/[^\s"'<>()/]+\/)?map-tiles\/[^\s"'<>()]+/g;

const withoutAddress = (text: string): string => text.replace(TILE_ADDRESS, '(map tiles)');

/**
 * *error* as it was thrown, or, when its words hold an address of Curio's own map
 * tiles, one that says the same without it: the node shows them, and the console
 * keeps them.
 */
function withoutAddresses(error: unknown): unknown {
    const { name, message, stack = '' } = error instanceof Error ? error : new Error(String(error));
    if (withoutAddress(message) === message && withoutAddress(stack) === stack) return error;
    return Object.assign(new Error(withoutAddress(message)), { name, stack: withoutAddress(stack) });
}

/**
 * Run *spec* in *grammar* with the addresses of its map tiles (`documentWithTiles`),
 * then give each map its image's extent, in the CRS the map draws in, for the
 * map to be framed on (autkMapView). What it throws holds no signed link.
 */
export async function runWithTiles(grammar: { run(spec: any): Promise<unknown> }, spec: any, tiles: RunTiles): Promise<void> {
    const core = tiles.links.size > 0 ? await import('@urban-toolkit/autk-core') : null;
    try {
        await grammar.run(documentWithTiles(spec, tiles));
    } catch (error) {
        throw withoutAddresses(error);
    }
    mapEntries(spec).forEach((entry, index) => {
        const map = grammarMaps(grammar)[index];
        const link = tiles.links.get(autkMapTilesInput(entry) ?? '');
        if (!core || !map || !link) return;
        drawsImageryIn(map, core.reprojectBounds(link.bounds, 'EPSG:4326', map.workspaceCrs), link.fromService);
    });
}

/**
 * Load the image of the map *entry* on *map* again from *link*'s address, as
 * the person has it now: its opacity, hidden or not, whether a click selects
 * its tiles and the pointer lights the one it is on, and the tiles selected on
 * it, of the zoom they were picked at. autk-map tells none of it, so the
 * node's selection stays as it is. autk-map draws tiles under every other
 * layer, whenever they are loaded. A map that was destroyed has no layer left,
 * and gets none.
 */
function reload(map: any, entry: any, link: TilesLink): void {
    const drawn = drawnTilesOf(map);
    if (!drawn) return;
    // Read before the layer goes, which takes them with it.
    const { pickZoom, highlightedIds: selected = [], layerRenderInfo = {} } = tileLayerOf(map);
    const given = {
        ...(drawn.shown ? {} : { isSkip: true }),
        ...(layerRenderInfo.isClick ? { isClick: true } : {}),
        ...(layerRenderInfo.isHover ? { isHover: true } : {}),
    };
    map.removeLayer(drawn.title);
    map.loadTiles(drawn.title, { source: sourceWith(entry, link), opacity: drawn.opacity, pickZoom });
    if (Object.keys(given).length > 0) map.updateRenderInfo(drawn.title, given);
    if (selected.length > 0) map.setSelection(drawn.title, selected);
}

/** How often a node looks whether a link of its maps is due for renewal. */
const LOOK_EVERY_MS = 60_000;

/**
 * Keep the images of the maps *grammar* drew of *spec* open past the hours a
 * link lasts, until what this returns is called: a few minutes before a link
 * lapses, or as the tab is shown again after it did, another is asked for and
 * the image alone is loaded again. A computer that sleeps stops a timer, so the
 * time is looked at every minute. What is drawn stays when no link comes, and
 * *report* tells the person why, once: the server is asked again each minute
 * while the reason may pass. A tile service's address never lapses, so nothing
 * is asked for its image.
 */
export function keepTilesOpen(grammar: unknown, spec: any, tiles: RunTiles, report: (message: string) => void): () => void {
    const images = [...tiles.links]
        .filter(([, link]) => link.renewAt < Infinity)
        .map(([name, link]) => ({ name, link, dueAt: link.renewAt, told: false }));
    if (images.length === 0) return () => undefined;
    const stopped = new AbortController();
    const renew = async (image: typeof images[number]): Promise<void> => {
        // One ask at a time.
        image.dueAt = Infinity;
        const link = await tilesLink(tiles.outputs.get(image.name)!, { held: true, signal: stopped.signal });
        if (link === null) return;
        if (link.state === 'refused') {
            if (!image.told) report(tilesRefusal(image.name, link));
            image.told = true;
            image.dueAt = mayPass(link) ? 0 : Infinity;
            return;
        }
        const another = link.urlTemplate !== image.link.urlTemplate;
        Object.assign(image, { link, dueAt: link.renewAt, told: false });
        if (!another) return;
        try {
            mapEntries(spec).forEach((entry, index) => {
                if (autkMapTilesInput(entry) === image.name) reload(grammarMaps(grammar)[index], entry, link);
            });
        } catch (error) {
            const why = withoutAddress(error instanceof Error ? error.message : String(error));
            report(`The imagery of ${image.name} could not be loaded again: ${why}`);
        }
    };
    const look = () => {
        for (const image of images) if (Date.now() >= image.dueAt) void renew(image);
    };
    const timer = setInterval(look, LOOK_EVERY_MS);
    document.addEventListener('visibilitychange', look);
    return () => {
        stopped.abort();
        clearInterval(timer);
        document.removeEventListener('visibilitychange', look);
    };
}

/**
 * How long a picture of a map waits for the tiles its view needs, and how often
 * it looks. The tab has time left to read the map after it
 * (providers/agents/pictureAnswers `DRAW_WITHIN_MS`).
 */
export const SETTLE_WITHIN_MS = 10_000;
const SETTLE_LOOK_MS = 100;

/**
 * Ends once *map* has drawn every tile its view needs, or was refused it, and
 * after *within* milliseconds at the latest, 10 seconds when not said: an
 * image's or a tile service's. A map with no tiles, as one that was destroyed,
 * or whose person hid them, is not waited for, nor is one on a hidden page,
 * which draws nothing until it is shown, nor any once *signal* is aborted.
 */
export async function tilesSettled(map: any, within = SETTLE_WITHIN_MS, signal?: AbortSignal): Promise<void> {
    const latest = Date.now() + within;
    while (Date.now() < latest && document.visibilityState !== 'hidden' && !signal?.aborted) {
        const drawn = drawnTilesOf(map);
        if (!drawn?.shown || drawn.settled) return;
        await pause(SETTLE_LOOK_MS);
    }
}
