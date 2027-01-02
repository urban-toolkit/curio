/**
 * What is seen from places: what a node's run gives autk-db so that a pass
 * measures, and a map shows, the whole city around a place, in its true
 * proportions.
 *
 * An `impact` pass, and a render pass whose viewpoints look their own way
 * (`direction`) or that counts by class, measure what each place sees, and a
 * `shade` pass whether a building stands between each place and the sun
 * (contracts/autkGrammar `seesFromPlaces`). A map stands at a place (its camera's
 * `standAt`) or draws the windows people look out of (`layerType: "windows"`).
 *
 * **Every table whole.** autk-db makes the first table it loads the extent of
 * its workspace, and its outline when it holds polygons, and cuts every later
 * table to both: buildings loaded first cut the ground to their own
 * footprints, and drop a tower on an empty lot. So in the workspace of such a
 * pass or map a line around all the tables the node hands autk-db there loads
 * before them (`areaLines`): a line gives an extent and no outline. And each
 * table such a pass reads or such a map draws is counted once it is loaded
 * (`countedLoads`): one that lost a row fails the run, named. The document's
 * own data section loads before that, on a database of its own, where each
 * table of a file goes in a workspace of its own (`loadedAlone`). A map that
 * draws marks has its line too: a piece of street cut in two has no one mark.
 *
 * **True proportions.** autk-db's own system, World Mercator, stretches the
 * ground and leaves heights as they are: by a third at New York, so a street
 * looks too wide there and its buildings too low. So in each workspace the
 * document's `workspaces` do not name, a run keeps the tables of such a pass,
 * or of a map that stands at a place, in the system the table of its places
 * came in, when that is one in metres that Autark draws a map in, and in the
 * zone of UTM they lie in when they are in degrees (`workspacesForPlaces`). A
 * map that stands at a place then shows what a compute step, which reads its
 * tables as they come, measured there. A shade pass measures in true metres
 * whatever its tables are in, so its workspace is kept in the zone it measures
 * in, where a map draws its raster in place. So is a map of a raster that comes
 * in a zone of UTM: laid over World Mercator, whose north is another, its cells
 * would lie some metres off.
 */
import type { Feature, FeatureCollection } from 'geojson';
import { listOf, seesFromPlaces, sunTable, writesRaster } from '../../contracts/autkGrammar';
import { documentTableRefs, passKind, passSource, rowsAsGiven, tableKeyOf, writtenTables } from '../../utils/autkInput';
import { firstCoordinate, isUtmZone, mercatorDegrees, unitOf, utmZoneAt } from '../../utils/geoCrs';
import { GRID_DEGREES, GRID_METERS } from '../../utils/geoPrecision';
import { autkTableKey, autkWorkspaceOf, sectionChangedTables, sectionInputTables, tablesReadBy } from './autkDataCompile';

/** A source a node hands its run: one of type `geojson` is a table, whose shapes are in its `coordinateFormat`. */
type Source = {
    type?: unknown; geojsonObject?: any; outputTableName?: unknown; coordinateFormat?: unknown; workspace?: unknown;
    /** The grid of a raster's cells, which its source has in place of shapes. */
    grid?: { crs?: unknown };
};

/** A `workspaces` entry of autk-grammar. */
type Workspace = { name?: string; coordinateFormat: string; precisionGrid: number };

/** The table of the line around the others of a workspace, which no document names. */
export const AREA_TABLE = '__curio_area';

/** The system autk-db keeps a workspace in when nothing says another. */
const OWN_SYSTEM = 'EPSG:3395';

const isTable = (source: Source): boolean => source?.type === 'geojson' && source.geojsonObject != null;

const featuresOf = (source: Source): any[] => (Array.isArray(source.geojsonObject?.features) ? source.geojsonObject.features : []);

const isShade = (pass: any): boolean => passKind(pass) === 'shade';

const standsAt = (map: any): boolean => map?.camera?.standAt !== undefined;

const drawsWindows = (map: any): boolean => listOf(map?.layerRefs).some((ref) => ref?.layerType === 'windows');

const drawsMarks = (map: any): boolean => listOf(map?.layerRefs).some((ref) => ref?.mark !== undefined);

/** The workspaces where a pass of *spec* measures what is seen from places, or a map stands at one or draws windows. */
const workspacesSeen = (spec: any): Set<string | undefined> => new Set([
    ...listOf(spec?.compute).filter(seesFromPlaces),
    ...listOf(spec?.map).filter((map) => standsAt(map) || drawsWindows(map)),
].map(autkWorkspaceOf));

/**
 * The place among *features* that says which zone of UTM they are seen in, in
 * longitude and latitude: for a map, the one its `standAt` (*stand*) stands
 * at, the row of its first `picked`, else the first one with a place; for a
 * pass, the middle one by its distance from longitude 0, so that a stray row
 * at 0, 0 decides nothing. Null when no feature has a place.
 */
function placeAmong(features: readonly any[], stand: any): number[] | null {
    const placeOf = (feature: any) => firstCoordinate(feature?.geometry);
    if (stand === undefined) {
        const places = features.flatMap((feature) => {
            const at = placeOf(feature);
            return at ? [at] : [];
        }).sort(([one], [other]) => Math.abs(one) - Math.abs(other));
        return places[places.length >> 1] ?? null;
    }
    const [picked] = listOf(stand?.picked);
    const row = picked === undefined ? undefined
        : features.find((feature) => String(feature?.properties?.[stand.key]) === String(picked));
    return placeOf([row, ...features].find((feature) => placeOf(feature) !== null));
}

/**
 * The system in metres what is seen from the places of *source* is kept in:
 * its own, or the zone of UTM of one of them (`placeAmong`, for *stand*) when
 * it is in degrees. Throws, in words, for any other, which Autark cannot tell
 * the unit of. The words name a zone of UTM for *workspace*, and never the
 * table's own system, which may be in feet: autk-grammar refuses a workspace
 * that is not in metres.
 */
function systemOfPlaces(source: Source, stand: any, workspace: string | undefined): string {
    const format = String(source.coordinateFormat ?? '').toUpperCase();
    const unit = unitOf(format, featuresOf(source));
    if (unit === 'metres') return format;
    const at = unit === 'degrees' ? placeAmong(featuresOf(source), stand) : null;
    if (at !== null) return utmZoneAt(at);
    throw new Error(
        `${tableKeyOf(source)} is in ${format}, and Autark does not know that system to be in metres, which what is seen from a `
        + 'place needs. Bring the table into the zone of UTM it lies in, with to_crs in the Python node that makes it, or have the '
        + `node work in that zone: "workspaces": [{${workspace === undefined ? '' : `"name": "${workspace}", `}`
        + `"coordinateFormat": "EPSG:326NN", "precisionGrid": ${GRID_METERS}}], where NN is the zone, and 327NN is one south of the equator.`,
    );
}

/**
 * The zone of UTM a shade pass over the places of *source* measures in: their
 * own, or the one of the middle place when they are in degrees or in a
 * Mercator. None for any other system, which the pass moves with autk-db's
 * own transform.
 */
function zoneOfPlaces(source: Source): string | undefined {
    const format = String(source.coordinateFormat ?? '').toUpperCase();
    if (isUtmZone(format)) return format;
    const at = placeAmong(featuresOf(source), undefined);
    if (at === null) return undefined;
    const degrees = unitOf(format, featuresOf(source)) === 'degrees' ? at : mercatorDegrees(format, at);
    return degrees && utmZoneAt(degrees);
}

/** The zone of UTM that the first raster *map* draws, or raises its ground to, comes in, of *sources*, where one does. */
function zoneOfRasters(map: any, sources: readonly Source[]): string | undefined {
    const rasters = sources.filter((source) => source.grid !== undefined && autkWorkspaceOf(source) === autkWorkspaceOf(map));
    return [...listOf(map?.layerRefs), map?.terrain]
        .map((ref: any) => String(rasters.find(({ outputTableName }) => outputTableName === ref?.dataRef)?.grid?.crs ?? '').toUpperCase())
        .find(isUtmZone);
}

/**
 * The `workspaces` the run of *spec* sets up over *sources*, the tables it
 * loads: the document's own entries, then one for each workspace they do not
 * name, where one of these is, the first of them saying which system it is
 * kept in, and none where that is autk-db's own:
 *
 * 1. a shade pass, the zone of UTM of its places (`zoneOfPlaces`);
 * 2. a map that stands at a place, then a pass that measures what is seen from
 *    places, the system of those places (`systemOfPlaces`);
 * 3. a map of a raster that comes in a zone of UTM, that zone, where no other
 *    pass computes: the numbers of one that reads coordinates would change.
 *
 * Undefined when there are none.
 */
export function workspacesForPlaces(spec: any, sources: readonly Source[]): Workspace[] | undefined {
    const written: Workspace[] = Array.isArray(spec?.workspaces) ? spec.workspaces : [];
    const named = new Set(written.map((entry) => autkWorkspaceOf({ workspace: entry?.name })));
    const tables = new Map(sources.filter(isTable).map((source) => [tableKeyOf(source), source]));
    const madeFrom = new Map(writtenTables(spec).map(({ name, from, workspace }) => [autkTableKey(workspace, name), autkTableKey(workspace, from)]));
    // The table a table is computed from, through the passes that write one from another.
    const loaded = (key: string | undefined, passes = madeFrom.size): Source | undefined => (
        key === undefined ? undefined : tables.get(key) ?? (passes > 0 ? loaded(madeFrom.get(key), passes - 1) : undefined)
    );
    const places = [
        ...listOf(spec?.map).filter(standsAt).map((map) => ({ entry: map, table: map.camera.standAt?.dataRef, stand: map.camera.standAt })),
        ...listOf(spec?.compute).filter((pass) => seesFromPlaces(pass) && !isShade(pass))
            .map((pass) => ({ entry: pass, table: passSource(pass), stand: undefined })),
    ];
    const systems = new Map<string | undefined, string>();
    // The system *systemIn* says the workspace of *entry* is kept in, where nothing before it said one.
    const settle = (entry: unknown, systemIn: (workspace: string | undefined) => string | undefined) => {
        const workspace = autkWorkspaceOf(entry);
        const system = named.has(workspace) || systems.has(workspace) ? undefined : systemIn(workspace);
        if (system !== undefined) systems.set(workspace, system);
    };
    const over = (table: unknown, systemOf: (source: Source, workspace: string | undefined) => string | undefined) => (workspace: string | undefined) => {
        const source = typeof table === 'string' ? loaded(autkTableKey(workspace, table)) : undefined;
        return source && systemOf(source, workspace);
    };
    for (const pass of listOf(spec?.compute).filter(isShade)) settle(pass, over(passSource(pass), zoneOfPlaces));
    for (const { entry, table, stand } of places) settle(entry, over(table, (source, workspace) => systemOfPlaces(source, stand, workspace)));
    const passesIn = (workspace: string | undefined): any[] => listOf(spec?.compute).filter((pass) => autkWorkspaceOf(pass) === workspace);
    for (const map of listOf(spec?.map)) {
        settle(map, (workspace) => (passesIn(workspace).every(isShade) ? zoneOfRasters(map, sources) : undefined));
    }
    const added = [...systems].filter(([, system]) => system !== OWN_SYSTEM)
        .map(([name, coordinateFormat]) => ({ ...(name ? { name } : {}), coordinateFormat, precisionGrid: GRID_METERS }));
    return written.length + added.length > 0 ? [...written, ...added] : undefined;
}

type Box = [west: number, south: number, east: number, north: number];

/** The box around the shapes of *source*, or null for a table with none. */
function boxOf(source: Source): Box | null {
    const box: Box = [Infinity, Infinity, -Infinity, -Infinity];
    const reach = (held: any): void => {
        if (!Array.isArray(held)) return;
        if (typeof held[0] !== 'number') {
            for (const inside of held) reach(inside);
            return;
        }
        const [x, y] = held;
        if (!Number.isFinite(x) || !Number.isFinite(y)) return;
        box[0] = Math.min(box[0], x);
        box[1] = Math.min(box[1], y);
        box[2] = Math.max(box[2], x);
        box[3] = Math.max(box[3], y);
    };
    const reachShape = (geometry: any): void => {
        if (geometry?.type === 'GeometryCollection') listOf(geometry.geometries).forEach(reachShape);
        else reach(geometry?.coordinates);
    };
    for (const feature of featuresOf(source)) reachShape(feature?.geometry);
    return box[0] <= box[2] ? box : null;
}

/** How many pieces each side of the line is made of, so it bends with the ground in another system. */
const PIECES_A_SIDE = 16;

/** A closed line around *boxes*, a hundredth of their size away, in the units of *unit*. */
function lineAround(boxes: readonly Box[], unit: 'degrees' | 'metres' | null): Feature {
    const [west, south] = [0, 1].map((side) => Math.min(...boxes.map((box) => box[side])));
    const [east, north] = [2, 3].map((side) => Math.max(...boxes.map((box) => box[side])));
    const away = Math.max((east - west) / 100, (north - south) / 100, unit === 'degrees' ? 1e-4 : 10);
    const within = (value: number, most: number) => (unit === 'degrees' ? Math.min(most, Math.max(-most, value)) : value);
    const [left, right] = [west - away, east + away].map((x) => within(x, 180));
    const [bottom, top] = [south - away, north + away].map((y) => within(y, 89.9));
    const corners = [[left, bottom], [right, bottom], [right, top], [left, top]];
    const line = corners.flatMap(([x, y], at) => {
        const [toX, toY] = corners[(at + 1) % corners.length];
        return Array.from({ length: PIECES_A_SIDE }, (_, piece) => [
            x + ((toX - x) * piece) / PIECES_A_SIDE, y + ((toY - y) * piece) / PIECES_A_SIDE,
        ]);
    });
    return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [...line, line[0]] } };
}

/**
 * The sources a run loads before *sources*, the tables it hands autk-db: for
 * each workspace where a pass of *spec* measures what is seen from places, or
 * a map stands at one, or draws windows or marks, a line around all its
 * tables, so that autk-db cuts none of them to another. None for a workspace of one table,
 * which nothing cuts. Throws, in words, for tables in systems that cannot be
 * laid over one another here: neither the page nor the server knows one of them
 * (utils/editFeatures/layerCoordinates `proj4Has`).
 */
export async function areaLines(spec: any, sources: readonly Source[]): Promise<Source[]> {
    const lines: Source[] = [];
    for (const workspace of new Set([...workspacesSeen(spec), ...listOf(spec?.map).filter(drawsMarks).map(autkWorkspaceOf)])) {
        const placed = sources.filter((source) => isTable(source) && autkWorkspaceOf(source) === workspace)
            .flatMap((source) => {
                const box = boxOf(source);
                return box ? [{ source, box, format: String(source.coordinateFormat ?? '').toUpperCase() }] : [];
            });
        if (placed.length < 2) continue;
        const [{ source: first, format }] = placed;
        let boxes = placed.map(({ box }) => box);
        if (placed.some((table) => table.format !== format)) {
            const { reprojectBounds } = await import('@urban-toolkit/autk-core');
            const { proj4Has } = await import('../../utils/editFeatures/layerCoordinates');
            const known = await Promise.all(placed.map((table) => proj4Has(table.format)));
            const unknown = placed[known.indexOf(false)];
            if (unknown) {
                throw new Error(
                    `${tableKeyOf(unknown.source)} is in ${unknown.format}, which the page cannot lay over the other tables this node `
                    + `loads: ${placed.map((table) => `${tableKeyOf(table.source)} in ${table.format}`).join(', ')}. `
                    + 'Bring them into one system, in metres, with to_crs in the Python node that makes a table.',
                );
            }
            boxes = placed.map((table) => (table.format === format ? table.box : reprojectBounds(table.box, table.format, format) as Box));
        }
        lines.push({
            type: 'geojson',
            geojsonObject: { type: 'FeatureCollection', features: [lineAround(boxes, unitOf(format, featuresOf(first)))] } as FeatureCollection,
            outputTableName: AREA_TABLE,
            layerType: 'polylines',
            coordinateFormat: format,
            ...(workspace ? { workspace } : {}),
        } as Source);
    }
    return lines;
}

/** The start of the names of the workspaces `loadedAlone` gives one table each, which no document writes. */
const ALONE = '__curio_alone_';

/** Whether *source*, of a data section, makes a table of shapes from a file or from rows it holds, which autk-db cuts. */
const bringsShapes = (source: any): boolean => source?.type === 'geojson'
    || ((source?.type === 'csv' || source?.type === 'json') && source.geometryColumns != null);

/** Whether the table *source* makes, loaded first in a workspace, is what autk-db cuts the later ones to. */
const setsExtent = (source: any): boolean => bringsShapes(source) || ['osm', 'geotiff', 'sql'].includes(source?.type);

/**
 * The system the table of *source*, a file, comes back in when the document
 * writes none for its workspace: its own, when that is one in metres Autark
 * draws a map in, else longitude and latitude. autk-db's own would stretch it.
 */
function systemOfFile(source: any): Workspace {
    const format = String(source.coordinateFormat ?? source.geometryColumns?.coordinateFormat ?? '').toUpperCase();
    return unitOf(format, []) === 'metres' ? { coordinateFormat: format, precisionGrid: GRID_METERS }
        : { coordinateFormat: 'EPSG:4326', precisionGrid: GRID_DEGREES };
}

/** How a run loads a document's data section (`loadedAlone`). */
type SectionLoad = {
    sources: any[];
    workspaces: any[] | undefined;
    /** *layers*, the tables the load gave, each in the workspace its source is written in. */
    broughtBack<L extends { workspace?: string }>(layers: L[]): L[];
    /** *text*, what the load said, with each table named as it is written. */
    said(text: string): string;
};

/**
 * How a run of *spec* loads *sources*, its own data section, with its
 * *workspaces*: on a database of its own, before the run's, where autk-db cuts
 * each table to the first one too. So where the document sees from places, a
 * table of a file (`bringsShapes`) loads in a workspace of its own, with
 * nothing to cut it to, and comes back in the one it is written in
 * (`broughtBack`), in the system the document writes for that one, else as its
 * file has it (`systemOfFile`), as a table of the node's input comes. One that
 * another source of the section joins onto, updates or queries is read there,
 * and stays: where the document reads it and another table is loaded before it,
 * the load fails, in words, since it may be cut. Any other document's section
 * loads as it is written.
 */
export function loadedAlone(spec: any, sources: any[], workspaces: any[] | undefined): SectionLoad {
    // A shade pass's sun is read where the pass says, in a workspace of its own when it names one: cut there, it would lack steps.
    const seen = new Set([...workspacesSeen(spec), ...listOf(spec?.compute).filter(isShade).map((pass) => autkWorkspaceOf(sunTable(pass)))]);
    const keyOf = (source: any) => autkTableKey(autkWorkspaceOf(source), String(source?.outputTableName));
    // What the section's own sources read there. A SQL query is read word by word, and may name a table in any case.
    const readThere = new Set(sources.flatMap((source) => tablesReadBy(source).map((table) => autkTableKey(autkWorkspaceOf(source), table))));
    const words = new Set(sources.flatMap((source) => (source?.type === 'sql' ? String(source.query).toLowerCase().split(/\W+/) : [])));
    const queried = (source: any) => words.has(String(source.outputTableName).toLowerCase());
    // The workspace each table that loads alone comes back to, and the workspaces the load sets up for them.
    const homes = new Map<string, string | undefined>();
    const alone: Workspace[] = [];
    const load = sources.map((source, at) => {
        const home = autkWorkspaceOf(source);
        if (!seen.has(home) || !bringsShapes(source) || readThere.has(keyOf(source)) || queried(source)) return source;
        const name = `${ALONE}${at}`;
        homes.set(name, home);
        alone.push({ ...(workspaces?.find((entry) => autkWorkspaceOf({ workspace: entry?.name }) === home) ?? systemOfFile(source)), name });
        return { ...source, workspace: name };
    });

    // The tables that share a workspace there, in the order they load: those that stay, and each of the node's input just
    // before the source that reads it. One the document sees, or that input's once the section changes it, may be cut.
    const read = new Set(documentTableRefs({ map: spec?.map, compute: spec?.compute }));
    const changed = sectionChangedTables(sources);
    const carried = sectionInputTables(sources).map(({ before, name, workspace }) => ({ before, key: autkTableKey(workspace, name), home: workspace }));
    const shared = load.flatMap((source, at) => [
        ...carried.filter(({ before }) => before === at).map(({ key, home }) => ({ key, home, seen: changed.includes(key) && read.has(key) })),
        ...(setsExtent(source) ? [{
            key: keyOf(source), home: autkWorkspaceOf(source), seen: bringsShapes(source) && (read.has(keyOf(source)) || queried(source)),
        }] : []),
    ]).filter(({ home }) => seen.has(home));
    shared.forEach(({ key, home, seen: isSeen }, at) => {
        const first = isSeen && shared.slice(0, at).find((other) => other.home === home);
        if (!first) return;
        throw new Error(
            `${key}: another source of this node's data section reads it, in a database where ${first.key} is loaded before it, and `
            + 'Autark cuts it to that table there. What is seen from a place could then lack some of it. Join, change or query it in a '
            + 'node before this one, and bring in what that gives.',
        );
    });

    return {
        sources: load,
        workspaces: alone.length > 0 ? [...(workspaces ?? []), ...alone] : workspaces,
        broughtBack: (layers) => layers.map((layer) => {
            const { workspace, ...rest } = layer;
            if (workspace === undefined || !homes.has(workspace)) return layer;
            const home = homes.get(workspace);
            return (home === undefined ? rest : { ...rest, workspace: home }) as typeof layer;
        }),
        said: (text) => [...homes].reduce((words, [name, home]) => words.split(`${name}/`).join(home === undefined ? '' : `${home}/`), text),
    };
}

/**
 * The tables, by key, *spec*'s passes that measure what is seen from places
 * read, but a shade pass's sun, whose rows it reads as they were given, and
 * those its maps that stand at one draw.
 */
function tablesSeen(spec: any): Set<string> {
    const asGiven = rowsAsGiven(spec);
    const maps = listOf(spec?.map).filter(standsAt).map(({ workspace, layerRefs }) => ({ workspace, layerRefs }));
    return new Set([
        ...documentTableRefs({ map: maps }).filter((key) => !asGiven.has(key)),
        ...documentTableRefs({ compute: listOf(spec?.compute).filter(seesFromPlaces) }, { suns: false }),
    ]);
}

/**
 * *adapter*, which loads a run's sources into its database, with each table
 * *spec* sees from places counted once it is loaded (`tablesSeen`): one that
 * holds fewer rows with a shape than its source gave fails the run, named, with
 * how many it lost. The same adapter for a document that sees none so.
 */
export function countedLoads<A extends { resolveSource(context: any, source: any): Promise<any> }>(adapter: A, spec: any): A {
    const seen = tablesSeen(spec);
    if (seen.size === 0) return adapter;
    return {
        ...adapter,
        resolveSource: async (context: any, source: any) => {
            const db = await adapter.resolveSource(context, source);
            if (!isTable(source) || !seen.has(tableKeyOf(source))) return db;
            const given = featuresOf(source).filter((feature) => firstCoordinate(feature?.geometry) !== null).length;
            const rows = await db.rawQuery({
                query: `SELECT CAST(count(*) AS INTEGER) AS kept FROM "${String(source.outputTableName).replace(/"/g, '""')}" `
                    + 'WHERE geometry IS NOT NULL AND NOT ST_IsEmpty(geometry)',
                output: { type: 'RETURN_OBJECT' },
            });
            const lost = given - (Number(rows?.[0]?.kept) || 0);
            if (lost > 0) {
                throw new Error(
                    `${tableKeyOf(source)}: Autark's database dropped ${lost} of its ${given} rows as it loaded them, so what is seen `
                    + 'from a place would lack them. Bring the tables this node reads into one coordinate system, in metres.',
                );
            }
            return db;
        },
    };
}

/**
 * What a node says of each table a shade pass of *spec* measured by a column
 * of the sun's (`by`) that a map of *spec* lists as a layer: its rows have no
 * shape once the column has several values, and the map draws none of them.
 * *made* gives what each pass wrote, by its key.
 */
export async function rowsNoMapDraws(spec: any, made: any): Promise<string[]> {
    const layers = new Set(listOf(spec?.map).flatMap((map) => listOf(map?.layerRefs).map((ref) => autkTableKey(autkWorkspaceOf(map), ref?.dataRef))));
    const said: string[] = [];
    for (const pass of listOf(spec?.compute)) {
        const key = autkTableKey(autkWorkspaceOf(pass), pass?.outputTableName);
        if (!isShade(pass) || pass.by === undefined || writesRaster(pass) || !layers.has(key)) continue;
        if (((await made?.[key])?.features ?? []).some((row: any) => row?.geometry != null)) continue;
        said.push(
            `${key} has a row for each value of ${pass.by}, and those rows have no shape, so the map draws none of them. `
            + "Draw them in this node's plot or in a chart, or measure without by.",
        );
    }
    return said;
}
