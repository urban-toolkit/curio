/**
 * GeoJSON layers in memory, standing in for an autk-db database in a run of
 * autk-grammar that only draws them.
 *
 * autk-grammar's run reads all it draws from a database: its data adapter
 * loads each source there, and its maps and plots read each layer back.
 * autk-db is DuckDB with its spatial extension, in a worker of its own. A
 * document that only draws its layers asks it for each layer as it was handed,
 * in the workspace's system, World Mercator, and for the point of a camera's
 * `center` there. So this holds the layers and answers those calls, and any
 * other call fails, saying what was asked.
 *
 * A layer comes back as autk-db exports it, but for two things. autk-db puts
 * each position on a grid of 1 cm, up to 0.71 cm from where it lies here:
 * corners closer than that are one corner there, and a line shorter than that
 * fails its whole layer. And autk-db cuts each layer to the first one it
 * loaded, which this does not do: it is for layers nothing would cut.
 *
 * It knows autk-grammar's calls and autk-core's geometry, and nothing of the
 * page that runs it.
 */
import type { BoundingBox, LayerType } from '@urban-toolkit/autk-core';
import type { Feature, FeatureCollection, Geometry } from 'geojson';

type Core = typeof import('@urban-toolkit/autk-core');

/** The one workspace there is here, as autk-db names its default one, and the grid it says it has. */
const WORKSPACE = 'autk';
const PRECISION_GRID = 0.01;

/** The system a GeoJSON source is in when it names none. */
const SOURCE_CRS = 'EPSG:4326';

/**
 * autk-grammar's question for the places of points in another system
 * (`movePoints`, which finds a camera's `center`): the two systems, then the
 * points' first coordinates and their second ones.
 */
const POINTS_MOVED = new RegExp(
    "^SELECT i, ST_X\\(p\\) AS x, ST_Y\\(p\\) AS y FROM \\(SELECT i, ST_Transform\\(ST_Point\\(x, y\\), '([^']+)', '([^']+)', always_xy := true\\) AS p "
    + 'FROM \\(SELECT unnest\\(range\\(\\d+\\)\\) AS i, unnest\\(\\[([^\\]]*)\\]::DOUBLE\\[\\]\\) AS x, unnest\\(\\[([^\\]]*)\\]::DOUBLE\\[\\]\\) AS y\\)\\)$',
);

/** Whether *asked* says yes to a corner of *shape*, each asked in turn until one does. */
export function anyCorner(shape: any, asked: (corner: number[]) => boolean): boolean {
    if (shape?.type === 'GeometryCollection') return shape.geometries.some((part: any) => anyCorner(part, asked));
    const within = (held: any): boolean => (typeof held?.[0] === 'number' ? asked(held) : Array.isArray(held) && held.some(within));
    return within(shape?.coordinates);
}

/** Whether *feature* has a shape with a corner. */
export const hasCorner = ({ geometry }: { geometry: unknown }): boolean => anyCorner(geometry, () => true);

/** The shape of a feature with none, which a map draws as nothing. */
const NO_SHAPE: Geometry = { type: 'GeometryCollection', geometries: [] };

/** *feature* without the mark of its layer's type, which autk-db's export leaves out of its properties. */
function withoutLayerMark<F extends Feature<Geometry | null>>(feature: F): F {
    if (!feature.properties || !('__autk_layer' in feature.properties)) return feature;
    const { __autk_layer: _type, ...properties } = feature.properties;
    return { ...feature, properties };
}

export class LayersInMemory {
    private readonly core: Core;
    private readonly layers = new Map<string, { type: LayerType; collection: FeatureCollection }>();
    // The box of the first layer that has one, which every layer comes back with, as from autk-db.
    private extent: BoundingBox | null = null;

    constructor(core: Core) {
        this.core = core;
    }

    getCurrentWorkspace(): string {
        return WORKSPACE;
    }

    async setWorkspace(name: string): Promise<void> {
        if (name !== WORKSPACE) throw new Error(`Layers in memory have no workspace "${name}".`);
    }

    getWorkspaceConfiguration(): { crs: string; precisionGrid: number } {
        return { crs: this.core.DEFAULT_WORKSPACE_CRS, precisionGrid: PRECISION_GRID };
    }

    getTablesMetadata() {
        return [...this.layers].map(([name, { type }]) => ({ source: 'geojson' as const, name, type, columns: [] }));
    }

    getLayersMetadata() {
        return this.getTablesMetadata();
    }

    /**
     * Keep the features of a source in the workspace's system. As from autk-db,
     * a layer of no type of its own has its first feature's, a building comes
     * back as the collection of its parts, and the features with no corner come
     * first in the first layer, and in no later one.
     */
    async loadGeojson({ geojsonObject, outputTableName, sourceCrs = SOURCE_CRS, layerType }: {
        geojsonObject: FeatureCollection; outputTableName: string; sourceCrs?: string; layerType?: LayerType;
    }): Promise<void> {
        const { computeBoundingBox, mapGeometryTypeToLayerType, normalizeBuildingFeature } = this.core;
        const type = layerType ?? mapGeometryTypeToLayerType(geojsonObject.features[0].geometry.type);
        const placed = this.placed(geojsonObject, sourceCrs).map(withoutLayerMark);
        const shapes: Array<Feature<Geometry | null>> = type === 'buildings' ? placed.map(normalizeBuildingFeature) : placed;
        const drawn = shapes.filter(hasCorner);
        // Autark's own shape of nothing: one of its builders fails on an empty polygon.
        const bare = this.extent ? [] : shapes.filter((feature) => !hasCorner(feature)).map((feature) => ({ ...feature, geometry: NO_SHAPE }));
        const collection = { type: 'FeatureCollection', features: [...bare, ...drawn] } as FeatureCollection;
        this.extent ??= computeBoundingBox(collection);
        if (this.extent) collection.bbox = [this.extent.minLon, this.extent.minLat, this.extent.maxLon, this.extent.maxLat];
        this.layers.set(outputTableName, { type, collection });
    }

    /** The features of *collection* in the workspace's system. */
    private placed(collection: FeatureCollection, sourceCrs: string): Array<Feature<Geometry | null>> {
        try {
            return this.core.reprojectFeatureCollection(collection, sourceCrs, this.core.DEFAULT_WORKSPACE_CRS).features;
        } catch (error) {
            throw new Error(`a corner of it has no place on a map, as a pole has none (${(error as Error).message})`);
        }
    }

    async getLayer(name: string): Promise<FeatureCollection> {
        const layer = this.layers.get(name);
        if (!layer) throw new Error(`Table ${name} not found.`);
        return layer.collection;
    }

    async getBoundingBoxFromLayer(name: string): Promise<BoundingBox> {
        const box = this.core.computeBoundingBox(await this.getLayer(name));
        if (!box) throw new Error(`Table ${name} has no corner.`);
        return box;
    }

    /** The one question a run that only draws layers asks in SQL (`POINTS_MOVED`). A point with no place in the other system gets no row. */
    async rawQuery({ query }: { query: string }): Promise<Array<{ i: number; x: number; y: number }>> {
        const asked = POINTS_MOVED.exec(query);
        if (!asked) throw new Error(`Layers in memory have no answer to this query: ${query}`);
        const [, from, to, first, second] = asked;
        const seconds = second.split(',').map(Number);
        return first.split(',').map(Number).flatMap((at, i) => {
            try {
                const [x, y] = this.core.reprojectPosition([at, seconds[i]], from, to);
                return [{ i, x, y }];
            } catch {
                return [];
            }
        });
    }
}
