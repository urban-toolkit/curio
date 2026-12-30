// A compute step's `compute` section, applied to the layers it holds. Used by
// the node behavior (autkGrammarBehavior.tsx).

import type { FeatureCollection } from 'geojson';
import { coordinateSystemsApi } from '../../api/coordinateSystemsApi';
import { autkKeyProblem, seesFromPlaces } from '../../contracts/autkGrammar';
import {
    documentTableRefs, heightUses, passKind, passLeftOut, passSource, withDefaultHeights, withHeightsAsHeld, writtenTables,
} from '../../utils/autkInput';
import { firstCoordinate, systemCode, systemOfLayer, unitOf } from '../../utils/geoCrs';
import { autkTableKey, autkWorkspaceOf } from './autkDataCompile';
import { checkedPasses } from './autkComputeScopes';
import { handOnTables, withLiftedComparison, withLiftedShade } from './autkHandOn';

/**
 * A layer a compute step holds, in the workspace it names when it is not the
 * default one; a raster of its input as it came, which no pass reads
 * (`asItCame`, autkHandOn `inputTablesOf`).
 */
type Layer = { name: string; type: string; geojson: FeatureCollection; workspace?: string; asItCame?: any };

/**
 * The CRS a compute step's database says it keeps its tables in: autk-db's
 * default, World Mercator. A pass compares it only with a data adapter's
 * cache, which a step does not hand its passes, so it reads every table from
 * its own cache as the step holds it. A shade pass measures by it, and is told
 * the one its own tables are in.
 */
const HELD_TABLES_CRS = 'EPSG:3395';

// Apply a grammar `compute` section to an array of named GeoJSON layers,
// returning the layers as its passes leave them: each pass's result, a
// FeatureCollection with what the pass computed under
// `feature.properties.compute`, is written where autk-grammar writes it. This
// is what makes a compute step useful: the grammar engine only runs compute
// when it's part of a render pipeline (map/plot), so without this helper, a
// node whose spec computes and draws nothing would pass its layers through
// unchanged.
//
// Each pass runs as the grammar's own run runs it: through autk-grammar's
// compute adapter (`createComputeAdapter`), a GPGPU, render, impact, windows
// and clusters pass alike, over its caches seeded with the
// layers by `tableKey`, each in its own workspace. A pass reads and writes the
// tables of its own workspace. The adapter keeps a pass's result under its
// `outputTableName`, leaving the table it computed over as it was, and else in
// place of that table; a table a pass names has the pass's `layerType`, else
// that table's type, or `points` for windows (`store` in its
// adapters/compute.ts). The layers come back as every Autark node hands its
// tables on (autkHandOn `handOnTables`): those the step held, as the passes
// left them, then each table a pass wrote under a new name, in the pass's
// workspace. Every pass is checked (`checkedPasses`): one the GPU refuses
// fails the step, named by the table it writes. A raster of the step's input,
// as it came, is no table a pass reads: it goes on as it came.
//
// A pass whose own table (a GPGPU, windows or clusters pass's `dataRef`, a
// render pass's viewpoints) matches no layer of its workspace does not run, and
// the step says so in its line (*afterCompute.leftOut*, utils/autkInput
// `passLeftOut`): chained compute nodes can target different layers, and a pass
// left out is far less surprising than aborting the whole pipeline. A pass that
// measures what is seen from places (`seesFromPlaces`: an impact or a shade
// pass, a render pass with a direction or a count by class), and one of a type
// autk-grammar does not know, is never left out: what it lacks is a failure. A
// section that writes a key autk-grammar 5 renamed, or one a node does not run
// yet (contracts/autkGrammar), runs no pass and is a failure, named.
//
// A pass computes over the coordinates of its tables as they come, so one that
// reads tables in more than one coordinate system, or looks out over tables
// not known to be in metres, does not run and is a failure, which names each
// table with its system (`systemsProblem`). A shade pass moves what it measures
// to metres itself, so each of its tables may be in a system of its own, in
// degrees or in feet: the step hands it copies in the one of the table whose
// rows it gives (`inOneSystem`), and its rows go on with the shapes they came
// with. One whose areas lie under the buildings, or are the buildings, gives
// blanks alone and is a failure too, which says what to do (`groundBuiltOn`).
//
// A pass reads a buildings layer as a map draws it: a building with no height
// is `DEFAULT_BUILDING_HEIGHT` m tall above its base (utils/autkInput
// `withDefaultHeights`), so a pass that reads every building's height with
// `required: true` leaves none out. The step hands its layers on as it holds
// them: a building with no height keeps none, in a layer no pass wrote and in
// one a pass wrote over it (`withHeightsAsHeld`).
//
// A step whose passes keep a result in autk-db (`writeBack`), or with sources
// that run after its passes (*afterCompute.after*, autkDataCompile
// sourcesAfterPasses), but for one that measures shade and only drops tables
// then (`dropsAlone`), runs on a database of its own, as autk-grammar's run runs
// a document, the document's workspaces (*afterCompute.workspaces*) set up first
// (autkComputeDatabase), its passes reading the heights as here. That database
// is asked for on behalf of the run *afterCompute.signal* is.
export async function applyComputeBlocks(
    layers: Layer[],
    computeBlocks: any[],
    /** Appended to for every pass that failed, named by the table it writes,
     *  so the caller can refuse to report success. A pass whose table matches
     *  no layer is a no-op, not a failure: *afterCompute.leftOut* tells it. */
    failures: string[] = [],
    afterCompute: { after?: any[]; workspaces?: unknown; signal?: AbortSignal; leftOut?: string[] } = {},
): Promise<Layer[]> {
    const after = Array.isArray(afterCompute.after) ? afterCompute.after : [];
    const passes = Array.isArray(computeBlocks) ? computeBlocks : [];
    if (passes.length === 0 && after.length === 0) return layers;
    const keyProblem = autkKeyProblem({ compute: passes });
    if (keyProblem) {
        failures.push(keyProblem);
        return layers;
    }
    const drops = passes.some((pass) => passKind(pass) === 'shade') && dropsAlone(after);
    if ((after.length > 0 && !drops) || passes.some((pass) => Boolean(pass?.writeBack))) {
        const { computeOnADatabase } = await import('./autkComputeDatabase');
        const handed = await computeOnADatabase(
            layers, passes, after, { workspaces: afterCompute.workspaces, compute: passes, data: after }, failures, afterCompute.signal,
            afterCompute.leftOut,
        );
        return handed.map((layer) => ({ ...layer, type: layer.type ?? 'polygons' }));
    }
    const { createComputeAdapter, tableKey } = await import('@urban-toolkit/autk-grammar');
    // The grammar's caches, as its own run keeps them: each table by tableKey.
    const cache = new Map<string, FeatureCollection>();
    const types = new Map<string, any>();
    // The coordinate system each table is in, by key.
    const systems = new Map<string, TableSystem | null>();
    // Each buildings layer as the step holds it, where its passes read it with
    // the default height (withDefaultHeights), by key: one typed so, or one a
    // pass that measures what is seen from places draws as buildings.
    const asHeld = new Map<string, FeatureCollection>();
    const { asBuildings } = heightUses({ compute: passes.filter(seesFromPlaces) });
    for (const layer of layers) {
        if (layer.asItCame !== undefined) continue;
        const workspace = autkWorkspaceOf(layer);
        const key = tableKey(workspace, layer.name);
        const read = layer.type === 'buildings' || asBuildings.has(key) ? withDefaultHeights(layer.geojson) : layer.geojson;
        if (read !== layer.geojson) asHeld.set(key, layer.geojson);
        cache.set(key, read);
        types.set(key, layer.type);
        systems.set(key, systemOf(layer.geojson));
    }
    // The adapter is handed no data adapter's cache: the step's tables are all
    // in its own cache, which a pass reads first.
    const adapter = checkedPasses(createComputeAdapter(cache, types));
    let crs = HELD_TABLES_CRS;
    const db = heldTables(types, () => crs);
    // The passes that ran, in order: what wrote each table handed on.
    const ran: any[] = [];
    for (const pass of passes) {
        // A GPGPU pass's type is `gpgpu` or left out. Every other type reaches
        // the grammar's adapter, which runs a render or an impact pass on the
        // GPU, a windows or a clusters pass on the CPU, and refuses any other
        // type by its name.
        const left = passLeftOut(pass, (key) => cache.has(key));
        if (left !== null) {
            afterCompute.leftOut?.push(left);
            continue;
        }
        const workspace = autkWorkspaceOf(pass);
        const source = String(passSource(pass) ?? '');
        const name = typeof pass.outputTableName === 'string' && pass.outputTableName ? pass.outputTableName : source;
        const key = tableKey(workspace, name);
        const apart = await systemsProblem(pass, systems);
        if (apart !== null) {
            failures.push(`${name}: ${apart}`);
            continue;
        }
        const before = { table: cache.get(key), type: types.get(key) };
        const shade = passKind(pass) === 'shade' ? await inOneSystem(pass, systems, cache) : null;
        crs = shade?.crs ?? HELD_TABLES_CRS;
        try {
            try {
                await adapter.resolveCompute(db, pass);
            } finally {
                // The step holds each table as it came: the copies were for this pass alone.
                shade?.moved.forEach(({ came, copy }, table) => { if (cache.get(table) === copy) cache.set(table, came); });
            }
            const builtOn = shade && groundBuiltOn(pass, cache.get(key), (dataRef) => cache.get(tableKey(workspace, dataRef))?.features ?? []);
            if (builtOn) throw new Error(`${name}: Shade pass "${name}": ${builtOn}`);
        } catch (e) {
            // A failed pass leaves the layers as they were: one the GPU
            // refused has stored what it read back. And it is recorded, not
            // just warned (#201): the caller turns a non-empty list into an
            // error, so the node never hands on, under a green "Done", layers
            // a pass did not compute.
            if (before.table === undefined) cache.delete(key);
            else cache.set(key, before.table);
            if (before.type === undefined) types.delete(key);
            else types.set(key, before.type);
            console.warn('[autk-grammar] compute pass failed', e);
            const why = (e as Error)?.message ?? 'compute failed';
            failures.push(/ holds the buildings themselves| stand on all the ground of /.test(why) ? `${why} ${GIVE_IT_AREAS}` : why);
            continue;
        }
        ran.push(pass);
        // What it wrote is in the system of the table it was computed from,
        // which a new collection, as windows are, does not say.
        systems.set(key, systems.get(shade?.rowsOf ?? tableKey(workspace, source)) ?? null);
        const result: any = cache.get(key);
        if (!result) continue;
        // The pipelines write each GPGPU output under properties.compute.<col>.
        // Also lift them to top-level properties so later passes can reference
        // the column by its bare name (e.g. `height_m`), as the nodes below do
        // (autkHandOn `withLiftedColumns`, which hands every table on so), and
        // an impact pass's comparison and a shade pass's measures with them
        // (`withLiftedComparison`, `withLiftedShade`).
        const kind = passKind(pass);
        if (kind === 'impact') cache.set(key, withLiftedComparison(result));
        if (kind === 'shade') cache.set(key, withLiftedShade(result));
        const outCols: string[] = kind === 'render' || kind === 'impact' ? []
            : (pass.outputColumns ?? (pass.outputColumnName ? [pass.outputColumnName] : []));
        if (outCols.length > 0 && Array.isArray(result.features)) {
            for (const f of result.features) {
                const p: any = f?.properties;
                const c = p?.compute;
                if (!p || !c) continue;
                for (const col of outCols) {
                    if (col in c && !(col in p)) p[col] = c[col];
                }
            }
        }
    }
    // Each table a source after compute drops is one the step holds by then, as autk-db holds one it drops.
    const present = new Set([...layers.map((layer) => autkTableKey(autkWorkspaceOf(layer), layer.name)), ...cache.keys()]);
    for (const source of after) {
        const workspace = autkWorkspaceOf(source);
        if (present.delete(autkTableKey(workspace, source.dataRef))) continue;
        const where = workspace === undefined ? 'the default workspace' : `the workspace "${workspace}"`;
        failures.push(`drop after compute: Drop of "${source.dataRef}": ${where} holds no table of that name.`);
    }
    // A table no pass wrote is handed on as the step holds it. One a pass
    // wrote is in the CRS of the table it was computed from, which it says
    // when it says none of its own (a render pass's windows are a new
    // collection), and one it wrote over a buildings layer holds each
    // building's own height.
    const handed = await handOnTables({
        held: layers,
        passes: ran,
        after,
        computed: (name, workspace) => {
            const key = tableKey(workspace, name);
            const collection = cache.get(key);
            return collection ? { collection, layerType: types.get(key) } : undefined;
        },
        crs: (collection, _workspace, from) => (collection?.crs ? undefined : (from?.geojson as any)?.crs),
        heights: (table, rows, how) => {
            const held = how === 'computed' && rows ? asHeld.get(tableKey(autkWorkspaceOf(rows), rows.name)) : undefined;
            return held ? { ...table, geojson: withHeightsAsHeld(table.geojson, held) } : table;
        },
    });
    return handed.map((layer) => ({ ...layer, type: layer.type ?? 'polygons' }) as Layer);
}

/** Whether *after*, a step's sources after compute, only drop tables, which needs no database: none of them reads or makes one. */
const dropsAlone = (after: readonly any[]): boolean => after.length > 0 && after.every((source) => source?.type === 'drop');

/**
 * The coordinate system a table is in: what tells it from another's, how a
 * failure names it, and what it measures in, null when the page does not know
 * (utils/geoCrs `unitOf`).
 */
type TableSystem = { id: string; told: string; unit: ReturnType<typeof unitOf> };

/**
 * The coordinate system of *collection*, as a map reads it (utils/geoCrs
 * `systemOfLayer`): the one its `crs` names, by its code, else by what it
 * calls itself; for one that names none, the one its numbers read as. Null for
 * a table with no shapes, which is in none.
 */
function systemOf(collection: any): TableSystem | null {
    const features: any[] = Array.isArray(collection?.features) ? collection.features : [];
    if (!features.some((feature) => firstCoordinate(feature?.geometry) !== null)) return null;
    const { format, problem } = systemOfLayer(collection, '');
    const named = collection.crs?.properties?.name;
    if (problem !== null) return { id: named, told: `${named} (a system with no code)`, unit: null };
    return {
        id: format,
        told: systemCode(named) !== null ? format : `${format} (read from its numbers, as it names no system)`,
        unit: unitOf(format, features),
    };
}

/**
 * Whether the server, which has PROJ's whole list, says that the system *code*
 * names is in metres, as many a country's own grid is: for one the page does
 * not know. False when it knows no such system, or gives no answer.
 */
async function serverSaysMetres(code: string): Promise<boolean> {
    const system = await coordinateSystemsApi.read(code).catch(() => null);
    const axes = system?.definition.coordinate_system?.axis ?? [];
    return axes.length > 0 && axes.every(({ unit }) => unit === 'metre');
}

/**
 * *pass* with only the tables whose shapes it reads: a GPGPU pass names, for
 * each value, the path it reads, and a number such as `properties.height` is
 * the same in any system. Every other type of pass reads shapes.
 */
function readingShapes(pass: any): any {
    if (pass.type !== undefined && pass.type !== 'gpgpu') return pass;
    const ofShapes = (path: unknown) => typeof path !== 'string' || path === 'geometry' || path.startsWith('geometry.');
    const kept = (group: any) => Object.fromEntries(
        Object.entries(group ?? {}).filter(([, value]) => ofShapes((value as any)?.fromFeature?.path)),
    );
    return {
        ...pass,
        dataRef: Object.values(pass.attributes ?? {}).some(ofShapes) ? pass.dataRef : undefined,
        uniforms: kept(pass.uniforms),
        uniformMatrices: kept(pass.uniformMatrices),
    };
}

/**
 * The tables whose shapes *pass* reads (utils/autkInput `documentTableRefs`),
 * by key, each with the system *systems* has it in: not one without a shape,
 * and not a shade pass's sun, whose rows it reads alone.
 */
function shapesRead(pass: any, systems: ReadonlyMap<string, TableSystem | null>): Array<TableSystem & { key: string }> {
    return documentTableRefs({ compute: [readingShapes(pass)] }, { suns: false }).flatMap((key) => {
        const system = systems.get(key);
        return system ? [{ key, ...system }] : [];
    });
}

/**
 * The tables whose shapes the shade pass *pass* reads, in one system: that of
 * the table whose rows it gives (*rowsOf*, a key: utils/autkInput
 * `writtenTables`), which stays as it came. *cache* holds a copy moved there in
 * place of each of the others, with what came in *moved*, for the pass alone.
 */
async function inOneSystem(
    pass: any, systems: ReadonlyMap<string, TableSystem | null>, cache: Map<string, FeatureCollection>,
): Promise<{ rowsOf?: string; crs?: string; moved: Map<string, { came: FeatureCollection; copy: FeatureCollection }> }> {
    const read = shapesRead(pass, systems);
    const [written] = writtenTables({ compute: [pass] });
    const rowsOf = written && autkTableKey(written.workspace, written.from);
    const crs = (read.find(({ key }) => key === rowsOf) ?? read[0])?.id;
    const moved = new Map<string, { came: FeatureCollection; copy: FeatureCollection }>();
    if (crs !== undefined && read.some(({ id }) => id !== crs)) {
        const { reprojectFeatureCollection } = await import('@urban-toolkit/autk-core');
        for (const { key, id } of read) {
            const came = cache.get(key);
            if (id === crs || came === undefined || moved.has(key)) continue;
            const copy = reprojectFeatureCollection(came, id, crs) as FeatureCollection;
            moved.set(key, { came, copy });
            cache.set(key, copy);
        }
    }
    return { rowsOf, crs, moved };
}

/** What to do about a shade pass whose areas lie under the buildings. */
const GIVE_IT_AREAS = "Give it areas with open ground. One drawn in a Map Editor is named by its layer's tag.";

/**
 * Why a shade pass on the ground of areas gave nothing to hand on (*made*), in
 * words, or null: its areas are the buildings of one of its layers themselves,
 * the same rows, which leave open a corner at most, or buildings stand on all
 * their ground. *rowsOf* gives the rows of a table.
 */
function groundBuiltOn({ receivers: { dataRef, strategy }, layers, aggregation }: any, made: any, rowsOf: (dataRef: string) => any[]): string | null {
    if (strategy.type !== 'cells' && strategy.type !== 'inside') return null;
    const areas = rowsOf(dataRef);
    const theBuildings = layers.map((layer: any) => rowsOf(layer.dataRef)).some((city: any[]) => city.length === areas.length
        && [0, areas.length - 1].every((at) => JSON.stringify(city[at].geometry) === JSON.stringify(areas[at].geometry)));
    if (theBuildings) return `"${dataRef}" holds the buildings themselves${aggregation ? '' : ', whose walls and roofs "surfaces" measures'}.`;
    const rows: any[] = made.features.map((row: any) => row.properties);
    const open = aggregation !== undefined || (strategy.type === 'inside' ? rows.some(({ compute }) => compute.open_ground > 0)
        : rows[0].bands.some(({ id }: any) => !rows[0][id].every(Number.isNaN)));
    return open ? null : `buildings stand on all the ground of "${dataRef}".`;
}

/**
 * Why *pass* cannot compute over the tables whose shapes it reads
 * (`shapesRead`), in words: they are in more than one coordinate system, or in
 * one a pass that measures what is seen from places (`seesFromPlaces`) cannot
 * measure in. The height it looks from and those of the buildings are in
 * metres, so it is one not known to be, but for a shade pass, whose tables are
 * moved to one system (`inOneSystem`) and to metres, from any that the page or
 * the server knows (utils/editFeatures/layerCoordinates `proj4Has`). Null when
 * it can.
 */
async function systemsProblem(pass: any, systems: ReadonlyMap<string, TableSystem | null>): Promise<string | null> {
    const read = shapesRead(pass, systems);
    const alike = new Set(read.map(({ id }) => id)).size <= 1;
    let why = 'different coordinate systems';
    if (passKind(pass) === 'shade') {
        if (alike && read[0]?.unit === 'metres') return null;
        const { proj4Has } = await import('../../utils/editFeatures/layerCoordinates');
        const known = await Promise.all(read.map(({ id }) => proj4Has(id)));
        if (known.every(Boolean)) return null;
        why = 'a system Curio cannot move to metres here, and shade is measured in metres';
    } else if (alike) {
        // In one system all of them, so the first says what they are in.
        const [system] = read;
        if (system === undefined || !seesFromPlaces(pass) || system.unit === 'metres') return null;
        if (system.unit === null && await serverSaysMetres(system.id)) return null;
        why = `${system.unit === null ? 'a system not known to be in metres' : 'degrees'}, and what is seen from a place is in metres`;
    }
    return `this pass reads tables in ${why}: ${read.map(({ key, told }) => `${key} in ${told}`).join(', ')}. `
        + 'Bring them into one, in metres, with to_crs in the Python node that makes a table, or with workspaces in the '
        + 'Autark node that loads it.';
}

/**
 * The database a compute step's passes read, as autk-grammar's compute
 * adapter reads one: the tables the step holds, of the types *types* gives,
 * the workspace a pass enters its own, kept in the CRS *crs* says as the pass
 * runs (autk-db's `WorkspaceConfiguration.crs`), which a GPGPU pass reads before
 * it reads a table, and a shade pass before it measures. The adapter reads a
 * table from its cache first, which holds them all, so one it asks this
 * database for is a table the step does not hold, which fails its pass as
 * autk-db fails a read of a table it does not hold.
 */
function heldTables(types: Map<string, string>, crs: () => string) {
    let workspace: string | undefined;
    return {
        getCurrentWorkspace: () => workspace,
        setWorkspace: async (name: string) => {
            workspace = name;
        },
        getWorkspaceConfiguration: () => ({ crs: crs() }),
        getTablesMetadata: () => [...types].map(([name, type]) => ({ name, type })),
        getLayer: async (name: string): Promise<FeatureCollection> => {
            throw new Error(`Table ${name} not found.`);
        },
    };
}
