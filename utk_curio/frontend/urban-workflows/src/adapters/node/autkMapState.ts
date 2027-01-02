/**
 * What a person set on an Autark map, kept across a redraw (#662).
 *
 * An edit made in the Map Editor node linked to the map draws the map
 * again (a new grammar, a new map). The camera is kept already; this keeps
 * what was set on each layer through the map's own menu: hidden or shown,
 * its opacity, colors and color map, borders, point and line sizes. A layer
 * is matched by its id, the table it draws, so a new layer starts as the
 * document draws it, and a layer gone is forgotten. The drawing tools a Map
 * Editor node puts on the map as layers (`mapEditLayers`) are none of the
 * document's: never kept, hidden or picked on.
 */
import { grammarMaps } from './autkMapDrawing';
import { autkTableKey, autkWorkspaceOf } from './autkDataCompile';
import { mapEntries, mapIndexOf, mapLayerRefs, pickLayerOf, type MapLayerRef, type ViewPanes } from './autkViews';
import { inputTableName } from '../../contracts/autkGrammar';
import { INPUT_ROW, drawnFeatures, drawnRows, tablePositions } from '../../utils/autkInput';
import { TOP_KEYS } from '../../utils/buildingHeight';
import { idKey } from '../../utils/editFeatures/applyEdits';
import { isMapEditToolLayer } from '../../utils/editFeatures/mapEditLayers';

/** The render settings of a layer a person can change, by layer id. */
export type MapLayerState = Record<string, Record<string, unknown>>;

const KEPT = ['isSkip', 'opacity', 'showBorders', 'isColorMap', 'color', 'strokeColor', 'pointSize', 'polylinesWidth'] as const;

/** The layers of *map*, as autk-map keeps them. */
export function layersOf(map: any): any[] {
    const layers = map?.layerManager?.layers;
    return Array.isArray(layers) ? layers : [];
}

const idOf = (layer: any): string | undefined => {
    const id = layer?.layerInfo?.id;
    return typeof id === 'string' && id ? id : undefined;
};

/**
 * The id the map gives the layer that draws *table*: autk-grammar 4.2 names a
 * layer by its `title` when it has one, else by its `dataRef`. A lookup by
 * table name alone misses every titled layer, and showing one layer alone then
 * hid them all. *spec* is the document drawn; its `dataRef` may still be the
 * code's `[!! input_k !!]` form.
 */
export function layerIdFor(spec: any, table: string): string {
    for (const ref of layerRefsOf(spec)) {
        if (bareRef(ref?.dataRef) !== table) continue;
        return typeof ref?.title === 'string' && ref.title.trim() !== '' ? ref.title : table;
    }
    return table;
}

/** The layers *spec*'s maps draw, in its order. */
function layerRefsOf(spec: any): any[] {
    const maps = spec?.map ? (Array.isArray(spec.map) ? spec.map : [spec.map]) : [];
    return maps.flatMap((map: any) => (Array.isArray(map?.layerRefs) ? map.layerRefs : []));
}

/** A layer's table, from its `dataRef` as written or as a `[!! input_k !!]` chip. */
const bareRef = (ref: unknown) => String(ref ?? '').replace(/^\[!!\s*(.*?)\s*!!\]$/, '$1');

/**
 * The autk-map layer that draws *table* on a map of *grammar*, as the
 * grammar's `mapLayer` finds it, or null: on the map *mapId* names (its index,
 * or its `id`), else the last one when several maps draw it.
 */
export function mapLayerOf(grammar: any, table: string, mapId?: string | number): any | null {
    const found = typeof grammar?.mapLayer === 'function' ? grammar.mapLayer(table, mapId) : undefined;
    if (!found) return null;
    return layersOf(found.map).find((layer) => idOf(layer) === found.layerId) ?? null;
}

/** The id a layer of a document has in its map, as autk-grammar names it: its `title`, else its table. */
const layerIdOfRef = (ref: any): string =>
    typeof ref?.title === 'string' && ref.title !== '' ? ref.title : bareRef(ref?.dataRef);

/** The layers the map *entry* of a document draws. */
const refsOf = (entry: any): any[] => (Array.isArray(entry?.layerRefs) ? entry.layerRefs : []);

/** A layer a run drew of a table, as autk-grammar's `mapLayers` lists it: its map, its id there, and the collection the run handed autk-map for it. */
type LayerOfARun = { map?: any; layerId?: unknown; collection?: { features?: unknown } };

/** The layers the maps of *grammar* drew of *table*, the last on top: those of the map *mapIndex*, or of every map. */
function layersDrawnOf(grammar: unknown, table: string, mapIndex?: number): LayerOfARun[] {
    const lookup = (grammar as { mapLayers?: (dataRef: string, mapId?: number) => unknown } | null | undefined)?.mapLayers;
    if (typeof lookup !== 'function') return [];
    try {
        const layers = lookup.call(grammar, table, mapIndex);
        return Array.isArray(layers) ? layers : [];
    } catch {
        // A layer the grammar cannot find is none it drew.
        return [];
    }
}

/**
 * A layer of marks a run drew (a layer's `mark`): the index of its map, the
 * key of its table, its id on the map, its entry of the document, and the
 * input row of each mark, in the order the map numbers them. A row can have
 * several marks, or none, so each such layer numbers its own.
 */
export type MarkLayer = { index: number; key: string; id: string; ref: any; rows: number[] };

/** The layers of marks the maps of *spec* ask for, in its order. */
export const markRefsOf = (spec: any): MapLayerRef[] =>
    mapLayerRefs(spec).filter(({ ref }) => ref?.mark !== undefined && typeof ref.dataRef === 'string');

/**
 * Those of the layers of marks *spec* asks for (`markRefsOf`) that the run of
 * *grammar* on it drew. autk-grammar leaves one out of its map that has no
 * mark to draw: its `mark` names no column or no size, or no row has a value
 * there.
 */
export function markLayersOf(grammar: unknown, spec: any): MarkLayer[] {
    const marks: MarkLayer[] = [];
    for (const { index, entry, ref } of markRefsOf(spec)) {
        const id = layerIdOfRef(ref);
        const layer = layersDrawnOf(grammar, ref.dataRef, index).find((each) => each.layerId === id);
        if (!layer || marks.some((each) => each.index === index && each.id === id)) continue;
        const features = layer.collection?.features;
        marks.push({
            index, key: autkTableKey(autkWorkspaceOf(entry), ref.dataRef), id, ref,
            rows: (Array.isArray(features) ? drawnRows(features) : null) ?? [],
        });
    }
    return marks;
}

/**
 * What a node says of each map of *spec* that asks for marks and drew none of
 * them, of those the run drew (*marks*): in a document of several maps, by its
 * place.
 */
export function mapsWithoutMarks(spec: any, marks: readonly MarkLayer[]): string[] {
    const asking = [...new Set(markRefsOf(spec).map(({ index }) => index))];
    const named = (index: number) => (mapEntries(spec).length > 1 ? `Map ${index + 1}` : 'The map');
    return asking.filter((index) => !marks.some((layer) => layer.index === index))
        .map((index) => `${named(index)} draws no mark: a column or a size is missing, or every value of the column is 0.`);
}

/**
 * What a node says of *input*, which has something connected and which its map
 * draws nothing of (contracts/autkGrammar `withLayersFound`): what the map
 * asked of it, and the layers it has.
 */
export function nothingDrawnOf({ input, asked, layers }: { input: number; asked: readonly string[]; layers: readonly string[] }): string {
    const has = layers.length > 0 ? `Its layers are ${layers.join(', ')}.` : 'It has no layer with a row.';
    return `The map draws nothing of ${inputTableName(input)}, which has no ${asked.join(', ')}. ${has}`;
}

/**
 * The layer of map *index* of *grammar* whose positions its `highlightOnMap`
 * takes for *table*, by its id: the one that picks, else the last that draws
 * the table.
 */
export function highlightedLayerOf(grammar: unknown, table: string, index: number): unknown {
    const layers = layersDrawnOf(grammar, table, index);
    const picking = idOf(layers[0]?.map?.activeClickLayer);
    return (layers.find(({ layerId }) => layerId === picking) ?? layers[layers.length - 1])?.layerId;
}

/** The layer of the map *entry* that a pick on *table* is on: the one of id *layerId*, else the first that draws the table. */
export function pickedRef(entry: any, table: string | undefined, layerId: string | undefined): any {
    const drawing = refsOf(entry).filter((ref) => table !== undefined && ref?.dataRef === table);
    return drawing.find((ref) => layerIdOfRef(ref) === layerId) ?? drawing[0];
}

/** The table that the layer of id *layerId* draws, among the layers *refs* of a map; null when none of them has that id. */
function tableOfLayer(refs: readonly any[], layerId: string): string | null {
    for (const ref of refs) {
        const named = bareRef(ref?.dataRef);
        if (named && layerIdOfRef(ref) === layerId) return named;
    }
    return null;
}

/**
 * The map of *grammar* a pick was made on, and the layers of *spec* it draws:
 * the map *mapId* names among *panes*, those of *spec* (its index, or its
 * `id`), as autk-grammar's `map:picking` names it; without one, the map that
 * draws *table*, else the first. A map the grammar does not list as one of its
 * maps reads every layer of *spec*.
 */
function pickedMap(
    grammar: any, spec: any, table: string | undefined, mapId: string | number | undefined, panes?: ViewPanes | null,
) {
    const maps = grammarMaps(grammar);
    if (mapId !== undefined) {
        const index = mapIndexOf(panes, mapId);
        return { index, map: index < 0 ? undefined : maps[index], refs: index < 0 ? [] : refsOf(mapEntries(spec)[index]) };
    }
    const map = (table ? grammar?.mapLayer?.(table)?.map : undefined) ?? maps[0];
    const index = maps.indexOf(map);
    return { index: Math.max(index, 0), map, refs: index < 0 ? layerRefsOf(spec) : refsOf(mapEntries(spec)[index]) };
}

/**
 * The table of the layer that picks on a map of *grammar*: autk-map has one,
 * the last a document marks `isPick`, or the one picked in its layer menu or
 * shown alone by a Map Editor node. The map is the one *mapId* names among
 * *panes*, those of *spec* (its index, or its `id`), as autk-grammar's
 * `map:picking` names the map picked on; without one, the map that draws
 * *table*, else the first. Only that
 * map's layers are read, so two maps whose layers share a title stay apart.
 * Null when the map has none or it draws a table its entry of *spec* does not
 * name.
 */
export function pickingTableOf(
    grammar: any, spec: any, table: string | undefined, mapId?: string | number, panes?: ViewPanes | null,
): string | null {
    const { map, refs } = pickedMap(grammar, spec, table, mapId, panes);
    const picking = idOf(map?.activeClickLayer);
    return picking ? tableOfLayer(refs, picking) : null;
}

/**
 * The map a pick was made on, with its entry of *spec* and the table picked.
 * autk-grammar's `map:picking` names the map (*mapId*) and the layer the pick
 * is on (*layerId*). The table is that layer's, even when another one picks by
 * then: the map's menu can move picking from one layer to another, and what
 * was picked on the first is then reported empty. Null for a layer that *spec*
 * does not list on that map, whose numbers are no rows: a basemap's map tiles
 * (`tilesPickedOn`), or a layer autk-grammar adds itself (the circles of a
 * `flowData`). Null too for a *mapId* that names no map among *panes*, those
 * of *spec*.
 *
 * A pick that names no map is on the map that draws *layerId*, else the first.
 * When either name is missing, the table is that of the layer that picks now,
 * else of the entry's own picking layer.
 */
export function pickOn(
    grammar: any,
    spec: any,
    mapId: string | number | undefined,
    layerId?: string,
    panes?: ViewPanes | null,
): { index: number; entry: any; table: string | undefined } | null {
    const { index, refs } = pickedMap(grammar, spec, layerId, mapId, panes);
    if (index < 0) return null;
    const entry = mapEntries(spec)[index];
    // An empty id names a layer too: a basemap whose title is ''.
    if (mapId !== undefined && layerId !== undefined) {
        const table = tableOfLayer(refs, layerId);
        return table === null ? null : { index, entry, table };
    }
    return { index, entry, table: pickingTableOf(grammar, spec, layerId, mapId, panes) ?? pickLayerOf(entry) };
}

/** The layer of *map* that draws its basemap's map tiles, or null when it draws none. */
export function tileLayerOf(map: any): any | null {
    return layersOf(map).find((layer) => layer?.layerInfo?.typeLayer === 'tiles') ?? null;
}

/**
 * The map whose basemap a pick was made on, with its entry of *spec* and the
 * zoom of the map tiles picked, as the map drew them (`pickZoom`): the pick's
 * numbers are tiles of that zoom (utils/references/tileSelections). *mapId*
 * and *layerId* are those of autk-grammar's `map:picking`, as `pickOn` reads
 * them, whichever layer picks by then. Null for a pick on any other layer, one
 * *spec* lists on that map under the basemap's title among them.
 */
export function tilesPickedOn(
    grammar: any,
    spec: any,
    mapId: string | number | undefined,
    layerId: string | undefined,
    panes?: ViewPanes | null,
): { index: number; entry: any; zoom: number } | null {
    if (mapId === undefined || layerId === undefined) return null;
    const { index, map, refs } = pickedMap(grammar, spec, layerId, mapId, panes);
    const tiles = tileLayerOf(map);
    if (tiles?.layerInfo?.id !== layerId || tableOfLayer(refs, layerId) !== null) return null;
    return { index, entry: mapEntries(spec)[index], zoom: tiles.pickZoom };
}

/** The features a map draws of each table, and the input row each of its positions stands for, read back once a draw. */
export type DrawnTables = {
    features: (table: string) => Promise<any[] | null> | null;
    rows: (table: string) => Promise<number[] | null> | null;
};

/** What a map shows of one table its document draws, as autk-map holds it. */
export type MapTableState = {
    /** Whether the table's layer is the one a click selects on. A layer lights whichever is. */
    pick: boolean;
    /** The properties of the features the layer lights, as autk-db exported them. */
    lit: Array<Record<string, unknown>>;
    /** The positions the layer lights. */
    positions: number[];
    /** How many features the layer draws: autk-map's components. */
    drawn: number;
    /** How many positions name an input row, read back from what autk-db exported; null when none could be. */
    rows: number | null;
    /** For a layer of points, the farthest a point drawn lies from the feature exported for it, in metres; else null. */
    pointDrift: number | null;
};

/** The feature *layer* draws at *position*: autk-map names the one it was handed (`featureIndex`). */
function featureAt(layer: any, features: readonly any[], position: number): any {
    const index = layer?.components?.[position]?.featureIndex;
    return features[Number.isInteger(index) ? index : position];
}

/** A feature's properties as its document has them: without the input row Curio tags it with. */
function ownProperties(feature: any): Record<string, unknown> {
    const { [INPUT_ROW]: _row, ...properties } = feature?.properties ?? {};
    return properties;
}

/**
 * For a layer of points on *map*, the farthest a point autk-map draws lies
 * from the feature of *features* it was drawn for: what tells that the
 * features read back are the ones the map was handed, in its order. autk-map
 * holds each point less the map's origin. Null for other layers.
 */
function pointDrift(map: any, layer: any, features: readonly any[]): number | null {
    const points = layer?.pointInstances;
    const components: any[] = Array.isArray(layer?.components) ? layer.components : [];
    let origin: unknown;
    try {
        origin = map?.layerManager?.origin;
    } catch {
        return null;
    }
    if (!(points instanceof Float32Array) || !Array.isArray(origin) || components.length === 0) return null;
    let drift = 0;
    components.forEach((_component, position) => {
        const start = position > 0 ? components[position - 1].nPoints : 0;
        const geometry = featureAt(layer, features, position)?.geometry;
        const at = geometry?.type === 'MultiPoint' ? geometry.coordinates?.[0] : geometry?.coordinates;
        const dx = Number(at?.[0]) - origin[0] - points[2 * start];
        const dy = Number(at?.[1]) - origin[1] - points[2 * start + 1];
        drift = Math.max(drift, Number.isFinite(dx) && Number.isFinite(dy) ? Math.hypot(dx, dy) : Infinity);
    });
    return drift;
}

/**
 * What the map of *grammar* shows of each table *spec* draws: whether its
 * layer picks, and the features it lights, read from autk-map's own layer
 * (the positions it lights, and the feature it was handed for each) and from
 * the features autk-db exported for it (*drawn*), not through the input's
 * rows; beside how many of its positions name an input row (*drawn*), as a
 * pick and a highlight read them. With *mapIndex*, the layers of that map of
 * the grammar's maps; without it, the last map that draws each table. A layer
 * of marks is under its own id, since a map can draw several of one table,
 * with the marks it lights, each with the columns of its row. The
 * e2e tests read it (`window.__curio_mapState`).
 */
export async function mapStateOf(
    grammar: any, spec: any, drawn: DrawnTables, mapIndex?: number,
): Promise<Record<string, MapTableState> | null> {
    if (grammarMaps(grammar).length === 0) return null;
    const out: Record<string, MapTableState> = {};
    for (const ref of layerRefsOf(spec)) {
        const table = bareRef(ref?.dataRef);
        if (ref?.mark !== undefined) {
            const id = layerIdOfRef(ref);
            const { map, collection } = layersDrawnOf(grammar, table, mapIndex).filter(({ layerId }) => layerId === id).pop() ?? {};
            const layer = layersOf(map).find((each) => idOf(each) === id);
            if (!layer) continue;
            const marks: any[] = Array.isArray(collection?.features) ? collection.features : [];
            const positions: number[] = Array.isArray(layer.highlightedIds) ? layer.highlightedIds : [];
            out[id] = {
                pick: layer.layerRenderInfo?.isClick === true,
                lit: positions.map((position) => ownProperties(marks[position])),
                positions,
                drawn: Array.isArray(layer.components) ? layer.components.length : 0,
                rows: drawnRows(marks)?.length ?? null,
                pointDrift: null,
            };
            continue;
        }
        const layer = table ? mapLayerOf(grammar, table, mapIndex) : null;
        if (!layer) continue;
        const features = (await drawn.features(table)) ?? [];
        const rows = await drawn.rows(table);
        const positions: number[] = Array.isArray(layer.highlightedIds) ? layer.highlightedIds : [];
        out[table] = {
            pick: layer.layerRenderInfo?.isClick === true,
            lit: positions.map((position) => ownProperties(featureAt(layer, features, position))),
            positions,
            drawn: Array.isArray(layer.components) ? layer.components.length : 0,
            rows: rows ? rows.length : null,
            pointDrift: pointDrift(grammar.mapLayer(table, mapIndex)?.map, layer, features),
        };
    }
    return out;
}

/**
 * Where a map draws the rows of *features*, a table it draws, whose column
 * *key* holds *id*: their positions in the table's layer, through the input
 * row each position stands for (*order*: the rows read back from what autk-db
 * exported, `drawnRows`), as a highlight names them.
 */
export function featurePositions(
    features: readonly any[],
    order: number[] | null | undefined,
    key: string,
    id: unknown,
): number[] {
    const wanted = idKey(id);
    if (wanted === null) return [];
    const rows = features.flatMap((feature, row) => (idKey(feature?.properties?.[key]) === wanted ? [row] : []));
    return tablePositions(rows, order);
}

/**
 * The properties of the feature the map of *grammar* draws at *position* of
 * *table*'s layer, counted from the end when negative, from the features
 * autk-db exported for it (*features*); null when there is none. With
 * *mapIndex*, that map's layer; without it, the last map's that draws it. The
 * e2e tests read it (`window.__curio_mapFeatureAt`).
 */
export function drawnFeatureAt(
    grammar: any,
    table: string,
    features: readonly any[] | null,
    position: number,
    mapIndex?: number,
): Record<string, unknown> | null {
    const layer = mapLayerOf(grammar, table, mapIndex);
    const count = Array.isArray(layer?.components) ? layer.components.length : 0;
    const at = position < 0 ? count + position : position;
    if (!layer || !features || at < 0 || at >= count) return null;
    const feature = featureAt(layer, features, at);
    return feature ? ownProperties(feature) : null;
}

/**
 * The settings of each layer map *index* of *grammar* draws (the first by
 * default; a Map Editor node's, the map it edits), before a layer is shown
 * alone: with which one a click selects (`isClick`), which a redraw does not
 * keep, since an edit's own pick sets it.
 */
export function snapshotBeforeSolo(grammar: unknown, index = 0): MapLayerState | null {
    const state = snapshotMapLayers(grammar, index);
    const picking = idOf(grammarMaps(grammar)[index]?.activeClickLayer);
    if (state && picking && state[picking]) state[picking] = { ...state[picking], isClick: true };
    return state;
}

/**
 * The layer each snapshot's legend showed (the map UI's `activeLayer`), by
 * the layer's id: the document's `legend` layer, or the one picked in the
 * map's menu.
 */
const legendOf = new WeakMap<MapLayerState, string>();

/** The settings of each layer map *index* of *grammar* draws, the first by default, and the layer its legend shows. */
export function snapshotMapLayers(grammar: unknown, index = 0): MapLayerState | null {
    const map = grammarMaps(grammar)[index];
    if (!map) return null;
    const out: MapLayerState = {};
    for (const layer of layersOf(map)) {
        const id = idOf(layer);
        const info = layer?.layerRenderInfo;
        if (!id || !info || isMapEditToolLayer(id)) continue;
        const kept: Record<string, unknown> = {};
        for (const key of KEPT) if (info[key] !== undefined) kept[key] = info[key];
        // The color map as configured; its domain comes from the new data.
        if (info.colormap?.config) kept.colormap = { ...info.colormap.config };
        out[id] = kept;
    }
    const legend = idOf(map.ui?.activeLayer);
    if (legend) legendOf.set(out, legend);
    return out;
}

/**
 * Put *state* back on the layers of *map* that have the same id, then show in
 * the legend the layer it showed when *state* was taken: autk-map moves the
 * legend to each layer whose colors are set, the last one put back here. It
 * sets the legend's layer alone, through the map UI's `activeLayer`, as
 * autk-grammar's `legend` does: autk-map's `changeActiveLayer` would also make
 * that layer the one that picks.
 */
export function restoreMapLayers(map: any, state: MapLayerState | null): void {
    if (!map || !state) return;
    for (const layer of layersOf(map)) {
        const id = idOf(layer);
        const kept = id ? state[id] : undefined;
        if (!id || !kept || isMapEditToolLayer(id)) continue;
        const { colormap, ...renderInfo } = kept;
        try {
            if (Object.keys(renderInfo).length > 0) map.updateRenderInfo(id, renderInfo);
            if (colormap && typeof map.updateColorMap === 'function') map.updateColorMap(id, { colorMap: colormap });
        } catch (error) {
            // A setting the new layer cannot take is left as the document draws it.
            console.warn('[autk-map] keeping a layer setting across a redraw failed:', id, error);
        }
    }
    const legend = layersOf(map).find((layer) => idOf(layer) === legendOf.get(state));
    if (legend && map.ui && idOf(map.ui.activeLayer) !== idOf(legend)) {
        try {
            map.ui.activeLayer = legend;
            map.ui.refreshLegend?.(null);
        } catch (error) {
            console.warn('[autk-map] keeping the legend\'s layer across a redraw failed:', error);
        }
    }
    map.requestRender?.();
}

/**
 * Give the layer *id* of *map* the click, which autk-map takes off the layer
 * that has it. What that one lights stays lit: a layer lights whichever has the
 * click (autk-map's `setSelection`), and autk-map lets go of its selection
 * unless it is asked to keep it.
 */
function giveClickTo(map: any, id: string): void {
    try {
        map.updateRenderInfo(id, { isClick: true }, { keepSelection: true });
    } catch {
        // A layer that cannot pick stays as it is.
    }
}

/**
 * Show *table* alone on *map*, as the map's own menu would: the only layer
 * shown, the only one in its color map (when it has one, *colorMapped*) and
 * the one a click selects. With null, each layer gets back what it had in
 * *state*, or is shown with no color map.
 */
export function soloMapLayer(
    map: any,
    table: string | null,
    state: MapLayerState | null = null,
    colorMapped = false,
): void {
    if (!map) return;
    const set = (id: string, info: Record<string, unknown>) => {
        try {
            map.updateRenderInfo(id, info);
        } catch {
            // A layer that cannot take it stays as it is.
        }
    };
    let picking: string | null = null;
    for (const layer of layersOf(map)) {
        const id = idOf(layer);
        if (!id || isMapEditToolLayer(id)) continue;
        const own = state?.[id];
        if (own?.isClick === true) picking = id;
        // A basemap's tiles (autk-grammar 5.7.0's `basemap`) are no table:
        // they stay under the layer shown alone, as the person left them. Only
        // picking goes back to them, when they had it.
        if (layer?.layerInfo?.typeLayer === 'tiles') continue;
        if (table !== null) {
            set(id, { isSkip: id !== table, isColorMap: id === table && colorMapped });
            continue;
        }
        // Back to what the person had, or shown.
        set(id, { isSkip: own?.isSkip === true, ...(own && 'isColorMap' in own ? { isColorMap: own.isColorMap === true } : {}) });
    }
    const clicked = table ?? picking;
    if (clicked !== null) giveClickTo(map, clicked);
    map.requestRender?.();
}

/** What a map draws of a document's keys on its layers, read from autk-map's own layer. */
export type DrawnLayer = {
    /** The layer's id in its map: its `title`, else its table. */
    id: string;
    /** The type autk-map draws it as (`layerType`). */
    type: string | null;
    /** The features it lights, by their positions among those it draws. */
    highlighted: number[];
    /** The features it hides (`skippedComps`), by their positions among those it draws. */
    skipped: number[];
    /** Each line's width (`widthBy`), or null when the layer gives its lines none of their own. */
    widths: number[] | null;
    /** Each building's top, in the order the layer draws them, null for one drawn with no point (`buildingsZeroHeight`). */
    tops: Array<number | null> | null;
    /** Each building's points in the layer's mesh, from its first to past its last, in the same order. */
    spans: Array<[number, number]> | null;
    /** The size autk-map draws its points at, in the map's planar units (`pointSize`, `pointSizeUnits`), or null. */
    pointSize: number | null;
    /** How many points a layer of points draws, one x, y pair each; null for another layer. */
    points: number | null;
    /** What a raster layer draws (`DrawnRaster`), or null for a layer of features. */
    raster: DrawnRaster | null;
};

/**
 * What a raster layer draws: its cells as a true color image of three bands
 * (`rgb`, `rgbBands`) or as values a color scale colors (`scalar`), whether
 * that scale is one of categories, its cells across and down, and, for a
 * raster of at most `RASTER_CELLS_READ` cells, the red, green, blue and
 * alpha it draws each cell in, from 0 to 255, and each cell's value, each
 * from the south row up, west to east, as autk-map keeps them.
 */
export type DrawnRaster = {
    mode: string | null;
    categorical: boolean;
    width: number;
    height: number;
    rgba: number[] | null;
    values: number[] | null;
};

/** The map tiles a map draws under its layers (`basemap`), as autk-map has them now. */
export type DrawnTiles = {
    /** The basemap's title, the id of its layer. */
    title: string;
    /** False once the person hid them in the map's layer menu. */
    shown: boolean;
    opacity: number;
    /** The zoom of the tiles the map's view needs, or null while it needs none. */
    zoom: number | null;
    /** The tiles the map's view needs, how many of them draw their own image, and how many draw none, not even a coarser one. */
    selected: number;
    ready: number;
    missing: number;
    /** Whether each tile the view needs came and was drawn, or was refused. */
    settled: boolean;
};

/** The map tiles *map* draws, of an input or of a tile service, or null when it draws none. */
export function drawnTilesOf(map: any): DrawnTiles | null {
    const layer = tileLayerOf(map);
    const title = idOf(layer);
    if (!title) return null;
    // The map finds the tiles its view needs as it draws a frame: it has none before its first.
    const stats = typeof map.getTileStats === 'function' ? map.getTileStats(title) : null;
    const selected = Number(stats?.selectedTiles ?? 0);
    return {
        title,
        shown: layer.layerRenderInfo?.isSkip !== true,
        opacity: Number(layer.layerRenderInfo?.opacity ?? 1),
        zoom: stats?.zoom ?? null,
        selected,
        ready: Number(stats?.readyTiles ?? 0),
        missing: Number(stats?.missingTiles ?? 0),
        settled: selected > 0 && stats.idle === true,
    };
}

/** The most cells of a raster `mapDrawingOf` reads each cell of. */
export const RASTER_CELLS_READ = 4096;

/** What a map draws of a document's keys on the map: its layers, its legend, its controls and its terrain. */
export type MapDrawing = {
    layers: DrawnLayer[];
    /** The layer the legend shows (`legend`), by its id. */
    legend: string | null;
    /**
     * The labels of that layer's color scale, which the legend writes under
     * its color bar, as autk-map computes them whether the legend shows or not
     * (`showUi`): null while the layer is not colored by value.
     */
    scale: string[] | null;
    /** Whether autk-map's menu and legend are on the page (`showUi`). */
    controls: boolean;
    /** The heights the ground rises to (`terrain`), or null on a flat map. */
    terrain: { minHeight: number; maxHeight: number; width: number; height: number } | null;
    /**
     * The colors the map draws picked features and values it cannot color in
     * (`highlightColor`, `invalidValueColor`), as autk-map's style holds them.
     */
    highlightColor: unknown;
    invalidValueColor: unknown;
    /** The map's named selections, one for each of its `regions`: its name and color, and how many regions it holds. */
    namedSelections: Array<{ name: string; color: string; regions: number }>;
    /** The rows of `flowData` whose trips the named selections hold, before its `limit`; null with none to hold them. */
    flowRows: number[] | null;
    /** What the map's `buildingAnalysis` measured, as the grammar gives it; null for a map without one, or nothing yet. */
    buildingAnalysis: unknown;
    /** How the terrain tiles the map streams have loaded (`terrain.tileSource`), or null for a map without them. */
    terrainTiles: { readyTiles: number; failedTiles: number; complete: boolean } | null;
    /** The map tiles under its layers and how they have loaded (`basemap`), or null for a map without them. */
    tiles: DrawnTiles | null;
    /** The map's lens and the layers in it (`lens`, `isLens`), or null for a map that shows none. */
    lens: DrawnLens | null;
};

/** A map's lens as it is drawn. */
export type DrawnLens = {
    /** West, south, east and north, in the units of the map's workspace. */
    bounds: number[];
    /** Where its south-west and its north-east corner are on the canvas: how far from the left and from the top, each from 0 to 1. */
    corners: [southWest: [number, number], northEast: [number, number]];
    /** The layers drawn inside it alone, by their ids. */
    layers: string[];
};

/**
 * Where each building a buildings layer draws lies in its mesh: its points,
 * from its first to past its last. autk-map keeps on each component of a layer
 * the points of it and of every component before it (`nPoints`, a running
 * count, its `loadComponent`'s), as `pointDrift` reads a layer of points.
 */
function buildingSpans(layer: any): Array<[number, number]> | null {
    const components = layer?.components;
    if (layer?._dimension !== 3 || !ArrayBuffer.isView(layer?.position) || !Array.isArray(components)) return null;
    let start = 0;
    return components.map((component: any) => {
        const end = Math.max(start, Number(component?.nPoints) || 0);
        const span: [number, number] = [start, end];
        start = end;
        return span;
    });
}

/** The top of each building a buildings layer draws (*spans*): the highest of its points, null when it drew none. */
function buildingTops(layer: any, spans: Array<[number, number]> | null): Array<number | null> | null {
    if (!spans) return null;
    const values = layer.position as ArrayLike<number>;
    return spans.map(([start, end]) => {
        let top: number | null = null;
        for (let point = start; point < end; point += 1) {
            const z = values[point * 3 + 2];
            if (Number.isFinite(z) && (top === null || z > top)) top = z;
        }
        return top;
    });
}

/** What a raster *layer* of autk-map draws (`DrawnRaster`), or null for a layer of features. */
function drawnRaster(layer: any, numbers: (values: unknown) => number[]): DrawnRaster | null {
    const width = Number(layer?.rasterResX), height = Number(layer?.rasterResY);
    if (!ArrayBuffer.isView(layer?.rasterData) || !(width > 0) || !(height > 0)) return null;
    const read = width * height <= RASTER_CELLS_READ;
    return {
        mode: typeof layer.rasterMode === 'string' ? layer.rasterMode : null,
        categorical: layer.isCategoricalRaster === true,
        width,
        height,
        rgba: read ? numbers(layer.rasterData).map((value) => Math.round(value)) : null,
        values: read && ArrayBuffer.isView(layer.rasterValues) && layer.rasterValues.length > 0
            ? numbers(layer.rasterValues)
            : null,
    };
}

/** The grammar's answer to *ask* for map *index*, as plain data: null when it has none or cannot answer. */
function grammarAnswer(grammar: unknown, ask: 'getFlowRows' | 'getBuildingAnalysis', index: number): unknown {
    const read = (grammar as Record<string, unknown> | null | undefined)?.[ask];
    if (typeof read !== 'function') return null;
    try {
        const answer = read.call(grammar, index);
        return answer === undefined ? null : JSON.parse(JSON.stringify(answer));
    } catch {
        return null;
    }
}

/** Where *map* draws its lens, on the ground and on its canvas, from its camera (`DrawnLens`), or null when it shows none. */
function drawnLens(map: any): DrawnLens | null {
    if (!map.lens || typeof map.camera?.getViewProjectionMatrix !== 'function') return null;
    const bounds: number[] = Array.from(map.lens as ArrayLike<number>, Number);
    const [west, south, east, north] = bounds;
    const [originX, originY] = map.layerManager.origin as number[];
    const m = map.camera.getViewProjectionMatrix() as ArrayLike<number>;
    const onCanvas = (groundX: number, groundY: number): [number, number] => {
        const [x, y] = [groundX - originX, groundY - originY];
        const w = m[3] * x + m[7] * y + m[15];
        return [((m[0] * x + m[4] * y + m[12]) / w + 1) / 2, (1 - (m[1] * x + m[5] * y + m[13]) / w) / 2];
    };
    return {
        bounds,
        corners: [onCanvas(west, south), onCanvas(east, north)],
        layers: layersOf(map).flatMap((layer) => (layer?.layerRenderInfo?.isLens ? [String(idOf(layer))] : [])),
    };
}

/**
 * What map *index* of *grammar* draws of the keys a document writes on a map
 * and its layers, read from autk-map's own objects: each layer's type, the
 * features it lights and hides, each line's width, each building's top and
 * its points, the size of its points and what a raster draws, the layer its
 * legend shows and the labels of its color scale, whether its menu and
 * legend are on the page, the heights of its terrain and how its terrain
 * tiles loaded, the map tiles under its layers and how they loaded, where its
 * lens is and the layers in it, its named
 * selections, and what the grammar read of its trips
 * and measured of its buildings. The drawing tools a Map Editor node puts on
 * the map are left out. The e2e tests read it (`window.__curio_mapDrawing`).
 */
export function mapDrawingOf(grammar: unknown, index = 0): MapDrawing | null {
    const map = grammarMaps(grammar)[index];
    if (!map) return null;
    const numbers = (values: unknown): number[] => (
        values && typeof (values as any)[Symbol.iterator] === 'function' ? Array.from(values as Iterable<number>, Number) : []
    );
    const layers = layersOf(map).flatMap((layer): DrawnLayer[] => {
        const id = idOf(layer);
        if (!id || isMapEditToolLayer(id)) return [];
        const widths = layer?.layerRenderInfo?.polylinesWidthByComponent;
        const spans = buildingSpans(layer);
        return [{
            id,
            type: layer?.layerInfo?.typeLayer ?? null,
            highlighted: numbers(layer?.highlightedIds),
            // A points layer keeps the features it hides in a set of its own.
            skipped: numbers(layer?.skippedIds ?? layer?._skippedIds).sort((a, b) => a - b),
            widths: ArrayBuffer.isView(widths) ? numbers(widths) : null,
            tops: buildingTops(layer, spans),
            spans,
            pointSize: Number.isFinite(layer?.layerRenderInfo?.pointSize) ? Number(layer.layerRenderInfo.pointSize) : null,
            points: ArrayBuffer.isView(layer?.pointInstances) ? Math.floor(layer.pointInstances.length / 2) : null,
            raster: drawnRaster(layer, numbers),
        }];
    });
    const ui = map.ui;
    const shown = (element: any) => !!element?.isConnected;
    const colored = ui?.activeLayer?.layerRenderInfo;
    const labels = colored?.isColorMap ? colored.colormap?.computedLabels : null;
    // The terrain's heights, as autk-map's terrain path samples them: its
    // height source, whose finest level is the grid of a terrain raster.
    const heights = map._terrainRenderPath?.heightSource;
    const finest = heights?.levels?.[0];
    const tiles = typeof map.getTerrainTileStats === 'function' ? map.getTerrainTileStats() : null;
    const selections: any[] = Array.isArray(map.namedSelections) ? map.namedSelections : [];
    const flowRows = grammarAnswer(grammar, 'getFlowRows', index);
    return {
        layers,
        legend: idOf(ui?.activeLayer) ?? null,
        scale: Array.isArray(labels) ? labels.map(String) : null,
        controls: shown(ui?._menuIcon) || shown(ui?._subMenu) || shown(ui?._legend),
        terrain: heights && finest
            ? { minHeight: heights.minHeight, maxHeight: heights.maxHeight, width: finest.width, height: finest.height }
            : null,
        highlightColor: map.style?.getHighlightColor?.() ?? null,
        invalidValueColor: map.style?.getInvalidValueColor?.() ?? null,
        namedSelections: selections.map((selection) => ({
            name: String(selection?.name ?? ''),
            color: String(selection?.color ?? ''),
            regions: (selection?.places ?? []).filter((place: any) => place?.kind === 'region').length,
        })),
        flowRows: Array.isArray(flowRows) ? flowRows.map(Number) : null,
        buildingAnalysis: grammarAnswer(grammar, 'getBuildingAnalysis', index),
        terrainTiles: tiles
            ? { readyTiles: Number(tiles.readyTiles), failedTiles: Number(tiles.failedTiles), complete: tiles.complete === true }
            : null,
        tiles: drawnTilesOf(map),
        lens: drawnLens(map),
    };
}

/** A feature a grammar handed autk-map: its input row, and the keys autk-map reads a building's top from that it holds. */
export type HandedFeature = { row: number | null; tops: Record<string, unknown> };

/**
 * The features the map of *grammar*'s last run at *mapIndex* (its index among
 * the document's maps) was handed for the table *table*, in the order its
 * layer draws them: the collection the run handed autk-map for the layer
 * (autk-grammar's `mapLayer`, whose `collection` 5.7.0 gives), each feature
 * with a geometry. Null when no layer of that map draws the table. The e2e
 * tests read it (`window.__curio_mapHanded`).
 */
export function handedFeaturesOf(grammar: unknown, table: string, mapIndex: number): HandedFeature[] | null {
    type Layer = { collection?: { features?: unknown } };
    const lookup = (grammar as { mapLayer?: (dataRef: string, mapId?: number) => Layer | undefined } | null | undefined)?.mapLayer;
    const handed: any = typeof lookup === 'function' ? lookup.call(grammar, table, mapIndex)?.collection : undefined;
    if (!Array.isArray(handed?.features)) return null;
    return handed.features.filter((feature: any) => feature?.geometry != null).map((feature: any) => {
        const properties = feature?.properties ?? {};
        const row = properties[INPUT_ROW];
        return {
            row: Number.isInteger(row) ? row : null,
            tops: Object.fromEntries(TOP_KEYS.filter((top) => top in properties).map((top) => [top, properties[top]])),
        };
    });
}

/**
 * The features the maps of *grammar*'s last run, which drew *spec*, were
 * handed for each table they draw, by key (autkDataCompile `autkTableKey`, in
 * the workspace of the map that draws it): the collection the run handed
 * autk-map for the table's layer (autk-grammar's `mapLayers`, whose
 * `collection` 5.7.0 gives), each feature with a geometry, in the order
 * autk-db exported them (utils/autkInput `drawnFeatures`). Read as the run
 * ends, so that a pick or a highlight reads them once the run's database has
 * ended. A table no layer drew, and a raster, have none, and nor has a table
 * that marks alone are drawn of, which hold its rows their own way
 * (`markLayersOf`).
 */
export function drawnTablesOf(grammar: unknown, spec: any): Map<string, any[]> {
    const tables = new Map<string, any[]>();
    for (const { index, entry, ref } of mapLayerRefs(spec)) {
        if (typeof ref?.dataRef !== 'string' || ref.mark !== undefined) continue;
        const key = autkTableKey(autkWorkspaceOf(entry), ref.dataRef);
        if (tables.has(key)) continue;
        const marks = new Set<unknown>(refsOf(entry).filter((each) => each?.mark !== undefined).map(layerIdOfRef));
        const handed = layersDrawnOf(grammar, ref.dataRef, index)
            .filter((layer) => !marks.has(layer?.layerId))
            .map((layer) => layer?.collection)
            .find((collection) => Array.isArray(collection?.features));
        if (handed) tables.set(key, drawnFeatures(handed as { features: any[] }));
    }
    return tables;
}

/** What a Map Editor node feeding a map asks of it: the layer shown alone, and the layer an action works on. */
export type EditsView = { solo: string | null; picking: string | null };

/** Whether the layer *id* of *map* lights anything. */
const lights = (map: any, id: string): boolean => {
    const layer = layersOf(map).find((each) => idOf(each) === id);
    return Array.isArray(layer?.highlightedIds) && layer.highlightedIds.length > 0;
};

/**
 * *map* as the Map Editor node feeding it asks now (*now*), after what it asked
 * before (*was*): its *solo* layer shown alone, and its *picking* layer, the
 * one an action works on, the layer that picks. When the layer shown alone is
 * shown with the others again, each layer gets back what it had in *before*;
 * when an action ends with none shown alone, only the layer that picked before
 * picks again, and what was set on the layers meanwhile through the map's menu
 * stays. Layers go by their ids.
 *
 * What the other layers light, such as the tiles or the rows a linked chart
 * selects, stays lit (`giveClickTo`). What an action's tools picked goes with
 * them: the layer an action leaves is cleared once another has the click, true
 * when it lit anything.
 */
export function showForEdits(
    map: any,
    was: EditsView | null,
    now: EditsView,
    before: MapLayerState | null,
    colorMapped = false,
): boolean {
    if (!map) return false;
    showLayersForEdits(map, was, now, before, colorMapped);
    const left = was?.picking ?? null;
    if (left === null || left === now.picking || idOf(map.activeClickLayer) === left || !lights(map, left)) return false;
    map.setSelection?.(left, []);
    return true;
}

/** Show the layers of *map*, and give one the click, as `showForEdits` says. */
function showLayersForEdits(
    map: any,
    was: EditsView | null,
    now: EditsView,
    before: MapLayerState | null,
    colorMapped: boolean,
): void {
    const pick = (id: string) => {
        giveClickTo(map, id);
        map.requestRender?.();
    };
    if (now.solo !== null) soloMapLayer(map, now.solo, null, colorMapped);
    else if (was?.solo) soloMapLayer(map, null, before);
    else if (now.picking === null) {
        const picked = Object.keys(before ?? {}).find((id) => before?.[id]?.isClick === true);
        if (picked) pick(picked);
        return;
    }
    if (now.picking !== null && now.picking !== now.solo) pick(now.picking);
}
