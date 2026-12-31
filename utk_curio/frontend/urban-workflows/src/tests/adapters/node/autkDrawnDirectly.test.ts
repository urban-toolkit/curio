/**
 * Which way the run of an Autark document goes, through autk-db or on its
 * layers in memory, and what it says of a layer too large for the way it goes
 * (adapters/node/autkDrawnDirectly). The geometry is autk-core's own build.
 *
 * What a map then draws and does is autkDrawnWithoutDatabase.test.tsx, and how
 * its layers compare with autk-db's own the sandbox's
 * test_autk_layers_in_memory.py.
 */
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

import * as core from "@urban-toolkit/autk-core";
import { sayingWhatIsTooLarge, whyDatabase } from "../../../adapters/node/autkDrawnDirectly";

const point = (...at: number[]) => ({ type: "Point", coordinates: at });
const line = (...corners: number[][]) => ({ type: "LineString", coordinates: corners });
/** An area from *west*, *south* to *east*, *north*, in degrees. */
const box = (west: number, south: number, east: number, north: number) =>
    ({ type: "Polygon", coordinates: [[[west, south], [east, south], [east, north], [west, north], [west, south]]] });
const EMPTY = { type: "GeometryCollection", geometries: [] };

type Shape = { type: string };
const feature = (geometry: Shape, properties: object = {}) => ({ type: "Feature", geometry, properties });
/** A table of the node's input as its run is handed it: rows of *shapes*. */
const table = (outputTableName: string, shapes: Shape[], more: object = {}) => ({
    type: "geojson", outputTableName, coordinateFormat: "EPSG:4326",
    geojsonObject: { type: "FeatureCollection", features: shapes.map((shape) => feature(shape)) }, ...more,
});
const refs = (...names: string[]) => ({ layerRefs: names.map((dataRef) => ({ dataRef })) });
/** A document that draws *tables*, in the order they load, on one map. */
const drawing = (...tables: any[]) => ({ map: refs(...tables.map((each) => each.outputTableName)), data: tables });

const STREETS = table("streets", [line([0, 0], [1, 1]), line([1, 0], [2, 2])]);
const CITY = table("city", [box(0, 0, 2, 2)]);
/** Two areas side by side with a gap between them: the box around both holds what lies in the gap. */
const BANKS = table("banks", [box(0, 0, 1, 2), box(3, 0, 4, 2)]);

const why = (spec: any, onlyDraws = true) => whyDatabase(spec, onlyDraws, core);

describe("a document goes without autk-db", () => {
    test.each([
        ["polylines", line([0, 0], [1, 1])], ["roads", line([0, 0], [1, 1])],
        ["points", point(0, 0)],
        ["polygons", box(0, 0, 1, 1)], ["surface", box(0, 0, 1, 1)], ["parks", box(0, 0, 1, 1)], ["water", box(0, 0, 1, 1)],
        ["buildings", box(0, 0, 1, 1)],
    ])("that draws a layer of %s", (layerType, shape) => {
        expect(why(drawing(table("layer", [shape], { layerType })))).toBeNull();
        expect(why({ plot: { dataRef: "layer" }, data: [table("layer", [shape], { layerType })] })).toBeNull();
    });

    test.each([
        ["of a layer whose type is its first row's", drawing(STREETS)],
        ["of tiles alone", { map: { basemap: {} }, data: [] }],
        ["of rows with no shape beside others", drawing(table("rows", [EMPTY, point(1, 1)]))],
        ["in another system a map knows", drawing(table("layer", [point(449000, 4636000)], { coordinateFormat: "EPSG:32616" }))],
        ["of a second layer within the box around the first", drawing(STREETS, table("stops", [point(0.5, 1.5), point(2, 0)]))],
        ["of a second layer whose rows reach out of the box around the first", drawing(STREETS, table("roads", [line([1, 1], [9, 9])]))],
        ["of a second layer in another system", drawing(STREETS, table("stops", [point(111319, 111325)], { coordinateFormat: "EPSG:3857" }))],
        ["of a second layer with a row of no shape", drawing(STREETS, table("stops", [EMPTY, point(1, 1)]))],
        ["of points on the areas under them", drawing(BANKS, table("stops", [point(0.5, 0.5), point(3.5, 1)]))],
        ["of buildings that touch the areas under them", drawing(BANKS, table("houses", [box(0.9, 0, 1.5, 1)], { layerType: "buildings" }))],
        ["of areas, with a region off them where its lens starts, which is read as it was given",
            { map: { ...refs("city"), lens: { dataRef: "region" } }, data: [CITY, table("region", [box(5, 5, 6, 6)])] }],
    ])("%s", (_name, spec) => {
        expect(why(spec)).toBeNull();
    });
});

describe("a document goes through autk-db", () => {
    test("that loads or computes data of its own", () => {
        expect(why(drawing(STREETS), false)).toBe("this node also loads or computes data");
    });

    const RASTER = { type: "curio-raster", outputTableName: "heat" };
    const TRIPS = { dataRef: "streets", origin: ["a", "b"], destination: ["c", "d"] };
    test.each([
        ["with workspaces of its own", { ...drawing(STREETS), workspaces: [{ coordinateFormat: "EPSG:3857" }] }, "the tables are in workspaces of their own"],
        ["of a table in a workspace", drawing({ ...STREETS, workspace: "east" }), "the tables are in workspaces of their own"],
        ["of windows", { ...drawing(STREETS), map: { layerRefs: [{ dataRef: "streets", layerType: "windows" }] } }, "a map draws windows, or stands at a row of a table"],
        ["whose camera stands at a row", { ...drawing(STREETS), map: { ...refs("streets"), camera: { standAt: { dataRef: "streets", row: 0 } } } }, "a map draws windows, or stands at a row of a table"],
        ["of trips", { ...drawing(STREETS), map: { ...refs("streets"), flowData: TRIPS } }, "a map draws trips"],
        ["of a raster over a layer", drawing(STREETS, RASTER), "heat is a raster"],
        ["of a table typed as windows", drawing(table("panes", [point(0, 0)], { layerType: "windows" })), "panes is a layer of windows"],
        ["in a system only autk-db knows", drawing(STREETS, table("lots", [box(0, 0, 1, 1)], { coordinateFormat: "EPSG:26971" })),
            "only it knows EPSG:26971, the system of lots, where a map knows EPSG:4326"],
        ["of a layer no row of which has a shape", drawing(STREETS, table("rows", [EMPTY, EMPTY])), "no row of rows has a shape"],
        ["of a second layer with a row out of the box around the first", drawing(STREETS, table("stops", [point(1, 1), point(5, 5)])),
            "it cuts stops to streets, the first layer it loads"],
        ["of a point in the gap between the areas under it", drawing(BANKS, table("stops", [point(0.5, 0.5), point(2, 1)])),
            "it cuts stops to banks, the first layer it loads"],
        ["of a building off the areas under it", drawing(CITY, table("houses", [box(5, 5, 6, 6)], { layerType: "buildings" })),
            "it cuts houses to city, the first layer it loads"],
        ["of lines on areas, which it stores in another order", drawing(CITY, STREETS), "it cuts streets to city, the first layer it loads"],
        ["of areas on areas", drawing(CITY, table("stops", [point(1, 1)]), table("parks", [box(0, 0, 1, 1)], { layerType: "parks" })),
            "it cuts parks to city, the first layer it loads"],
        ["of areas on areas, one of which its lens starts at", { ...drawing(CITY, table("region", [box(0, 0, 1, 1)])), map: { ...refs("city", "region"), lens: { dataRef: "region" } } },
            "it cuts region to city, the first layer it loads"],
        ["of a second layer with a corner at a pole", drawing(STREETS, table("ice", [box(-180, -90, 180, -60)])), "a corner of its layers has no place on a map"],
    ])("%s", (_name, spec, said) => {
        expect(why(spec)).toBe(said);
    });

    test("of so many points on so many areas that looking at each would hold the page up", () => {
        const blocks = Array.from({ length: 1000 }, (_, i) => box(i / 1000, 0, (i + 1) / 1000, 1));
        const stops = (count: number) => table("stops", Array.from({ length: count }, (_, i) => point(((i % 1000) + 0.5) / 1000, 0.5)));
        expect(why(drawing(table("blocks", blocks), stops(100)))).toBeNull();
        expect(why(drawing(table("blocks", blocks), stops(20_000)))).toBe("it cuts stops to blocks, the first layer it loads");
    });
});

describe("a layer too large", () => {
    const MILLION: number[][] = new Array(1_000_000).fill([0, 0]);
    /** Lines, or shapes of *type*, of *corners* in all. */
    const large = (corners: number, type = "LineString"): Shape[] => {
        const shape = (held: number[][]) => ({ type, coordinates: type === "Polygon" ? [held] : held });
        return [...new Array(Math.floor(corners / MILLION.length)).fill(shape(MILLION)), shape(MILLION.slice(0, corners % MILLION.length))];
    };
    /** The most corners a buffer of a map holds: of a line or a building, and of an area or a point. */
    const [OF_LINES, OF_AREAS] = [3_355_443, 22_369_621];
    const NEEDED = "it cuts streets to city, the first layer it loads";

    /** Load *source* as the run of *spec* does, for the reason *reason*, into a database that answers *load*, and then holds *kept*. */
    const loaded = (source: any, { spec = drawing(source), reason = null as string | null, load = jest.fn(), kept = source.geojsonObject } = {}) => {
        const database = { getLayer: jest.fn(async () => kept) };
        const adapter = {
            resolveSource: async (_context: unknown, _source: unknown) => { await load(); return database; },
            resolveWorkspaces: "the adapter's own",
        };
        const said = sayingWhatIsTooLarge(adapter, spec, reason, core);
        expect(said.resolveWorkspaces).toBe("the adapter's own");
        return said.resolveSource(undefined, source).then((held) => ({ held: held === database, reads: database.getLayer.mock.calls.length }));
    };

    test("for the map says how many corners it has and what to do, before anything loads it", async () => {
        const load = jest.fn();
        await expect(loaded(table("streets", large(OF_LINES + 2)), { load })).rejects.toThrow(
            "streets has 3,355,445 corners, and a map draws at most 3,355,443 in such a layer. Filter its rows in a node above this one.",
        );
        expect(load).not.toHaveBeenCalled();
    });

    test("is one past the buffer of the type a map draws it as", async () => {
        const lines = table("streets", large(OF_LINES + 1));
        const areas = table("lots", large(OF_LINES + 1, "Polygon"));
        const drawnAs = (layerType: string) => ({ map: { layerRefs: [{ dataRef: "lots", layerType }] } });
        await expect(loaded(table("streets", large(OF_LINES)))).resolves.toEqual({ held: true, reads: 0 });
        await expect(loaded(areas)).resolves.toEqual({ held: true, reads: 0 });
        await expect(loaded(areas, { spec: drawnAs("buildings") as any })).rejects.toThrow("lots has 3,355,444 corners");
        await expect(loaded(table("lots", large(OF_AREAS + 1, "Polygon")))).rejects.toThrow(
            "lots has 22,369,622 corners, and a map draws at most 22,369,621 in such a layer.",
        );
        // A plot has no such buffer.
        await expect(loaded(lines, { spec: { plot: { dataRef: "streets" }, data: [lines] } as any })).resolves.toEqual({ held: true, reads: 0 });
    });

    test("for the map draws once autk-db cut it to what a map draws, and is said to be large by what is left", async () => {
        const streets = table("streets", large(OF_LINES + 10));
        const left = (corners: number) => table("streets", large(corners)).geojsonObject;
        await expect(loaded(streets, { reason: NEEDED, kept: left(100) })).resolves.toEqual({ held: true, reads: 1 });
        await expect(loaded(streets, { reason: NEEDED, kept: left(OF_LINES + 1) })).rejects.toThrow("streets has 3,355,444 corners");
    });

    describe("for autk-db", () => {
        const ABORTED = 'Failed to load GeoJSON layer "streets": TransactionContext Error: Current transaction is aborted (please ROLLBACK)';
        const aborted = () => jest.fn(async () => { throw new Error(ABORTED); });
        /** Two streets with *text* in a column. */
        const with_ = (text: unknown) => {
            const streets = table("streets", [line([0, 0], [1, 1]), line([1, 0], [2, 2])]);
            streets.geojsonObject.features[0].properties = { text };
            return streets;
        };

        test("says so when the load fails: its rows, its size, why the map needs that database, and what to do", async () => {
            await expect(loaded(with_("x".repeat(101 * 2 ** 20)), { reason: NEEDED, load: aborted() })).rejects.toThrow(
                "streets is too large for this map: its 2 rows are 102 MB of GeoJSON, and Autark's database takes 100 MB a layer. "
                + "The map needs that database, since it cuts streets to city, the first layer it loads. "
                + "Filter its rows in a node above this one, keep fewer of its columns, or draw it in a map of its own.",
            );
        });

        test("says it is over 500 MB when that is longer than any text", async () => {
            const endless = { toJSON: () => { throw new RangeError("Invalid string length"); } };
            await expect(loaded(with_(endless), { reason: NEEDED, load: aborted() })).rejects.toThrow("its 2 rows are over 500 MB of GeoJSON");
        });

        test("is no reason of a smaller layer's failure, nor of one that never goes there: each keeps its own words", async () => {
            await expect(loaded(with_("short"), { reason: NEEDED, load: aborted() })).rejects.toThrow(ABORTED);
            await expect(loaded(with_("x".repeat(101 * 2 ** 20)), { load: aborted() })).rejects.toThrow(ABORTED);
        });
    });
});
