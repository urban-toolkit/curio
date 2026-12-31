/**
 * Which way the run of an Autark document goes, through autk-db or on its
 * layers in memory (autkLayersInMemory), and what it says of a layer that is
 * too large for the way it goes.
 *
 * autk-db, the database in the browser, takes about a second to start, and
 * 100 MB of GeoJSON a layer, about 280,000 street lines. A document that only
 * draws its node's input asks it for its layers back and for nothing else, so
 * its run goes without it, and draws the same map. autk-db stays for what it
 * does to a layer: a document that loads, joins or computes, a raster, a
 * coordinate system only it knows, and a layer it cuts to the first one.
 * `whyDatabase` is the one rule for it.
 */
import { listOf } from '../../contracts/autkGrammar';
import { lensPlacesAlone, rowsAsGiven, tableKeyOf } from '../../utils/autkInput';
import { autkTableKey, autkWorkspaceOf } from './autkDataCompile';
import { anyCorner, hasCorner } from './autkLayersInMemory';
import { mapEntries, mapLayerRefs } from './autkViews';

type Core = typeof import('@urban-toolkit/autk-core');

/** The types of layer that come out of memory as they come out of autk-db. */
const LINES = ['polylines', 'roads'];
const AREAS = ['polygons', 'surface', 'parks', 'water', 'buildings'];
const FROM_MEMORY: ReadonlySet<string> = new Set([...LINES, 'points', ...AREAS]);

const featuresOf = (source: any): any[] => source.geojsonObject.features;

/** The type autk-db gives the table of *source*, a GeoJSON source with rows: its own, else its first feature's. */
const typeOf = (source: any, core: Core): string => source.layerType ?? core.mapGeometryTypeToLayerType(featuresOf(source)[0]?.geometry?.type);

/** How many corners the shapes of *features* have. */
function cornersOf(features: any[]): number {
    let corners = 0;
    for (const { geometry } of features) anyCorner(geometry, () => { corners += 1; return false; });
    return corners;
}

/**
 * The most comparisons the rule makes of a layer with the boxes and corners of
 * a first one of areas, half a second at most. autk-db, which has an index for
 * it, takes a document past them.
 */
const MOST_COMPARISONS = 10_000_000;

/**
 * Which of *later*, the sources loaded after *first*, autk-db cuts to it, or
 * undefined when it keeps every row of each whole and in its place. It drops a
 * row that touches nothing of the first table: of its areas, when it is of
 * areas, else of the box around it. And it cuts lines and areas to the outline
 * of a first table of areas, and stores them in another order. So a row with a
 * corner in the first table stays as it is, but a line or an area over areas.
 */
function cutToFirst(first: any, later: any[], core: Core): any {
    const overAreas = AREAS.includes(typeOf(first, core));
    const recut = later.find((source) => overAreas && !['points', 'buildings'].includes(typeOf(source, core)));
    if (recut) return recut;
    const { features } = core.reprojectFeatureCollection(first.geojsonObject, first.coordinateFormat, core.DEFAULT_WORKSPACE_CRS);
    const around = (held: any[]) => core.computeBoundingBox({ type: 'FeatureCollection', features: held })!;
    // The first table's areas, each with the box around it, else the one box around it all.
    const places = overAreas
        ? features.filter(hasCorner).map((area) => ({ area: area.geometry!, box: around([area]), corners: cornersOf([area]) }))
        : [{ area: null, box: around(features), corners: 0 }];
    let left = MOST_COMPARISONS;
    return later.find((source) => {
        const placeOf = core.createCoordinateTransform(source.coordinateFormat, core.DEFAULT_WORKSPACE_CRS);
        const inFirst = (corner: number[]): boolean => {
            left -= places.length;
            if (left < 0) return true;
            const [x, y] = placeOf(corner);
            return places.some(({ area, box, corners }) => {
                if (x < box.minLon || x > box.maxLon || y < box.minLat || y > box.maxLat) return false;
                left -= corners;
                return !area || core.pointInGeometry([x, y], area);
            });
        };
        return featuresOf(source).some((row) => hasCorner(row) && !anyCorner(row.geometry, inFirst)) || left < 0;
    });
}

/**
 * Why the run of *spec* goes through autk-db ("it"), in words that follow
 * "since", or null when it goes on its layers in memory. *spec* is the document
 * as the grammar runs it, its `data` the sources the node hands it in the order
 * they load, and *onlyDraws* whether the document as written only draws its
 * input (utils/autkSpecKind `autkOnlyDrawsItsInput`).
 */
export function whyDatabase(spec: any, onlyDraws: boolean, core: Core): string | null {
    if (!onlyDraws) return 'this node also loads or computes data';
    const sources = listOf<any>(spec.data);
    if (listOf(spec.workspaces).length > 0 || sources.some(autkWorkspaceOf)) return 'the tables are in workspaces of their own';
    if (rowsAsGiven(spec).size > 0) return 'a map draws windows, or stands at a row of a table';
    if (mapEntries(spec).some((map) => map?.flowData)) return 'a map draws trips';
    const raster = sources.find((source) => source.type !== 'geojson');
    if (raster) return `${tableKeyOf(raster)} is a raster`;
    const other = sources.find((source) => !FROM_MEMORY.has(typeOf(source, core)));
    if (other) return `${tableKeyOf(other)} is a layer of ${typeOf(other, core)}`;
    const unknown = sources.find((source) => !core.isSupportedCrs(source.coordinateFormat));
    if (unknown) return `only it knows ${unknown.coordinateFormat}, the system of ${tableKeyOf(unknown)}, where a map knows EPSG:4326`;
    const bare = sources.find((source) => !featuresOf(source).some(hasCorner));
    if (bare) return `no row of ${tableKeyOf(bare)} has a shape`;
    // Where a lens starts is read from its table's rows as given, so a cut there changes nothing.
    const lensPlaces = lensPlacesAlone(spec);
    const [first, ...later] = sources.filter((source) => !lensPlaces.has(tableKeyOf(source)));
    if (later.length === 0) return null;
    try {
        const cut = cutToFirst(first, later, core);
        return cut ? `it cuts ${tableKeyOf(cut)} to ${tableKeyOf(first)}, the first layer it loads` : null;
    } catch {
        // Such as a pole, which no map has a place for: autk-db says which layer it cannot load.
        return 'a corner of its layers has no place on a map';
    }
}

/** The most bytes a buffer of a map holds: WebGPU's default, since autk-map asks its graphics card for no more. */
const BUFFER_BYTES = 256 * 2 ** 20;

/**
 * The bytes a corner takes in the largest buffer of its layer, by the type a
 * map draws it as: of a line, five vertices of 16 bytes (autk-map's
 * `PipelinePolyline`), and of a building up to six of 12, for its walls, roof
 * and floor, with room for a roof that has a shape. A point, or a corner of an
 * area, is one vertex of 12.
 */
const cornerBytes = (type: string): number => (LINES.includes(type) || type === 'buildings' ? 80 : 12);

const counted = (count: number): string => count.toLocaleString('en-US');

/** Why a map cannot draw *features*, the rows of table *key*, as a layer of *type*, in words, or null: more corners than a buffer of it holds. */
function pastTheMap(key: string, type: string, features: any[]): string | null {
    const most = Math.floor(BUFFER_BYTES / cornerBytes(type));
    const corners = cornersOf(features);
    return corners > most
        ? `${key} has ${counted(corners)} corners, and a map draws at most ${counted(most)} in such a layer. Filter its rows in a node above this one.`
        : null;
}

/** The most autk-db reads of a layer (its `GEOJSON_MAXIMUM_OBJECT_SIZE`), in MB of 2^20 bytes. */
const DATABASE_LAYER_MB = 100;

/** The GeoJSON of *source* as autk-db reads it, each feature with the id autk-grammar gives it, in MB: Infinity past the longest text there is. */
function megabytesOf(source: any): number {
    try {
        const features = featuresOf(source).map((feature, at) => (feature.id == null ? { ...feature, id: `autk-feature-${at}` } : feature));
        return new Blob([JSON.stringify({ ...source.geojsonObject, features })]).size / 2 ** 20;
    } catch {
        return Infinity;
    }
}

/**
 * *adapter*, the grammar's data adapter as the run of *spec* is handed it,
 * saying in words that a layer is too large: for the map that draws it, whose
 * graphics card refuses it without a word to the person, or for autk-db, which
 * says itself only that its transaction was aborted. *why* is why the run goes
 * through autk-db (`whyDatabase`), which may cut a layer to what a map draws,
 * so a layer of such a run is counted again once it is loaded.
 */
export function sayingWhatIsTooLarge<A extends { resolveSource(context: any, source: any): Promise<any> }>(adapter: A, spec: any, why: string | null, core: Core): A {
    // The type each table a map draws is drawn as: the layer's own, else its table's.
    const drawnAs = new Map<string, string | undefined>(mapLayerRefs(spec).map(({ entry, ref }) => [autkTableKey(autkWorkspaceOf(entry), ref?.dataRef), ref?.layerType]));
    return {
        ...adapter,
        resolveSource: async (context: any, source: any) => {
            const held = source?.type === 'geojson' && source.geojsonObject;
            const key = tableKeyOf(source);
            const past = (features: any[]) => (drawnAs.has(key) ? pastTheMap(key, drawnAs.get(key) ?? typeOf(source, core), features) : null);
            const tooMany = held ? past(featuresOf(source)) : null;
            if (tooMany && why === null) throw new Error(tooMany);
            let loaded: any;
            try {
                loaded = await adapter.resolveSource(context, source);
            } catch (error) {
                const size = held && why !== null ? megabytesOf(source) : 0;
                if (size <= DATABASE_LAYER_MB) throw error;
                throw new Error(
                    `${key} is too large for this map: its ${counted(featuresOf(source).length)} rows are `
                    + `${size === Infinity ? 'over 500' : counted(Math.ceil(size))} MB of GeoJSON, and Autark's database takes ${DATABASE_LAYER_MB} MB a layer. `
                    + `The map needs that database, since ${why}. Filter its rows in a node above this one, keep fewer of its columns, `
                    + 'or draw it in a map of its own.',
                );
            }
            const still = tooMany && past((await loaded.getLayer(source.outputTableName)).features);
            if (still) throw new Error(still);
            return loaded;
        },
    };
}
