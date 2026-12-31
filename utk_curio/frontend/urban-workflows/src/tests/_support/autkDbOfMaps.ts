/**
 * What a suite that draws with the grammar and the maps the app bundles
 * (_support/autkMapWithoutGpu) stands autk-db in with: jsdom has no DuckDB. It
 * holds each GeoJSON table a run loads in the workspace's CRS, as autk-db does,
 * and answers what a map's run asks: that CRS, the point there of a camera's
 * `center`, and each layer's features and their extent.
 *
 *     jest.mock("@urban-toolkit/autk-db", () => require("<this file>").autkDbOfMaps, { virtual: true });
 *
 * It projects with autk-core's CommonJS build (_support/autkComputeStandIns
 * `autkCoreBuild`).
 */
import { autkCoreBuild } from "./autkComputeStandIns";

const WORKSPACE_CRS = "EPSG:3395";

/** The point of the workspace's CRS at *longitude* and *latitude*. */
export const inWorkspace = (longitude: number, latitude: number): [number, number] =>
    autkCoreBuild().lonLatToCrs(WORKSPACE_CRS, longitude, latitude);

/** The positions of a geometry's *coordinates*, however deep its type nests them, each as *place* gives it. */
const placed = (coordinates: any, place: (position: number[]) => unknown): any =>
    (typeof coordinates[0] === "number" ? place(coordinates) : coordinates.map((inner: any) => placed(inner, place)));

const TYPES: Record<string, string> = { Point: "points", LineString: "polylines", Polygon: "polygons" };

class AutkDb {
    private tables = new Map<string, { type: string; collection: any }>();

    async init(): Promise<void> {}

    async destroy(): Promise<void> {}

    getCurrentWorkspace(): string {
        return "autk";
    }

    async setWorkspace(): Promise<void> {}

    getWorkspaceConfiguration() {
        return { crs: WORKSPACE_CRS, precisionGrid: 0.01 };
    }

    /** The points autk-grammar's one query moves out of degrees: a list of their longitudes and one of their latitudes, each answered by its place. */
    async rawQuery({ query }: { query: string }) {
        const [longitudes, latitudes] = [...query.matchAll(/unnest\(\[([^\]]*)\]::DOUBLE\[\]\)/g)].map(([, numbers]) => numbers.split(", ").map(Number));
        return longitudes.map((longitude, i) => {
            const [x, y] = inWorkspace(longitude, latitudes[i]);
            return { i, x, y };
        });
    }

    async loadGeojson({ outputTableName, geojsonObject, coordinateFormat, layerType }: any): Promise<void> {
        const features = coordinateFormat === WORKSPACE_CRS ? geojsonObject.features : geojsonObject.features.map((feature: any) => ({
            ...feature,
            geometry: {
                ...feature.geometry,
                coordinates: placed(feature.geometry.coordinates, ([longitude, latitude]) => inWorkspace(longitude, latitude)),
            },
        }));
        const type = layerType ?? TYPES[features[0]?.geometry.type] ?? "polygons";
        this.tables.set(outputTableName, { type, collection: { type: "FeatureCollection", features } });
    }

    getTablesMetadata() {
        return [...this.tables].map(([name, { type }]) => ({ name, type, source: "geojson", columns: [] }));
    }

    getLayersMetadata() {
        return this.getTablesMetadata();
    }

    async getLayer(name: string) {
        const table = this.tables.get(name);
        if (!table) throw new Error(`Table ${name} not found.`);
        return table.collection;
    }

    async getBoundingBoxFromLayer(name: string) {
        const [xs, ys]: number[][] = [[], []];
        for (const { geometry } of (await this.getLayer(name)).features) {
            placed(geometry.coordinates, ([x, y]) => {
                xs.push(x);
                ys.push(y);
            });
        }
        return { minLon: Math.min(...xs), minLat: Math.min(...ys), maxLon: Math.max(...xs), maxLat: Math.max(...ys) };
    }
}

/** autk-db, as the stand-in. A table that autk-db draws has a type, as each of these has. */
export const autkDbOfMaps = {
    AutkDb, DEFAULT_WORKSPACE_CRS: WORKSPACE_CRS, DEFAULT_WORKSPACE_NAME: "autk",
    isRenderableTable: (table: { type?: string }) => table.type !== undefined,
};
