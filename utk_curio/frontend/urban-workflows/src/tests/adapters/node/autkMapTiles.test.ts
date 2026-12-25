/**
 * The maps of an Autark node that draw an input as map tiles
 * (adapters/node/autkMapTiles): the grammar runs a copy of the document with
 * the address of the image's tiles, Curio's own or that of the tile service
 * that holds them, and a view of them, while the document keeps the input's
 * name; what that run throws holds no signed link; an image is loaded again
 * before its link lapses, alone and as the person left it, the tiles selected on
 * it lit; and a picture waits for the tiles its map needs.
 *
 * The grammar and its maps are the builds the app bundles
 * (_support/autkMapWithoutGpu), so a source autk-map refuses, or a document the
 * grammar does, fails its test here.
 */
const mockMint = jest.fn();
jest.mock("../../../services/api", () => ({
    mintMapTiles: (...args: unknown[]) => mockMint(...args),
    mapTilesRoute: () => "/api/projects/flow/map-tiles",
}));
let mockSignIn = "";
jest.mock("../../../utils/authApi", () => ({ getToken: () => mockSignIn }));
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });
jest.mock("@urban-toolkit/autk-map", () => require("../../_support/autkMapWithoutGpu").autkMapWithoutGpu(), { virtual: true });
jest.mock("@urban-toolkit/autk-plot", () => require("../../_support/autkComputeStandIns").autkPlotModule, { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => ({}), { virtual: true });
jest.mock("@urban-toolkit/autk-db", () => require("../../_support/autkDbOfMaps").autkDbOfMaps, { virtual: true });

import { MapEvent, TILE_SOURCES } from "@urban-toolkit/autk-map";
import {
    basemapsDrawn, countedWithBasemaps, documentWithTiles, keepTilesOpen, runWithTiles, tilesSettled,
} from "../../../adapters/node/autkMapTiles";
import { drawnTilesOf } from "../../../adapters/node/autkMapState";
import { tilesForRun, type RunTiles, type TilesLink } from "../../../adapters/node/autkMapTileLinks";
import { frameMaps } from "../../../adapters/node/autkMapView";
import { partialRenderNote, renderOutcome, type RenderCounts } from "../../../utils/renderOutcome";
import { grammarBuild } from "../../_support/autkComputeStandIns";
import { inWorkspace } from "../../_support/autkDbOfMaps";
import { layersOf, mapCanvas, mapThatRunsFrames } from "../../_support/autkMapWithoutGpu";

const MINUTE = 60_000;
const HOURS_8 = 8 * 60 * MINUTE;
/** West, south, east and north of the image: a tenth of a degree each way, near Chicago. */
const BOUNDS: TilesLink["bounds"] = [-87.7, 41.8, -87.6, 41.9];
const address = (signed = "1.first") => `/api/projects/flow/map-tiles/{z}/{x}/{y}?t=photo-for-ana.${signed}`;
const given = (over: object = {}) => ({
    urlTemplate: address(), bounds: BOUNDS, minZoom: 0, maxZoom: 15, tileSize: 256, attribution: "Cook County, 2023", ...over,
});
/** What a run has of the inputs *links* names: each link as the page holds it. */
const tilesOf = (links: Record<string, object>): RunTiles => ({
    outputs: new Map(Object.keys(links).map((name) => [name, { fileName: name, part: null }])),
    links: new Map(Object.entries(links).map(([name, over]) => [
        name, { state: "ready", ...given(over), renewAt: Infinity, lapsesAt: Infinity } as TilesLink,
    ])),
    unread: new Map(),
    problem: null,
    gone: [],
});
const PHOTO = tilesOf({ input_0: {} });
/** Two addresses of a tile service: one names a tile by its place, with rows counted from the south, one by its edges. */
const BY_PLACE = "https://photos.example.test/2025/{z}/{x}/{reverseY}.v1.png?format=image%2Fpng&key=a+b";
const BY_EDGES = "https://photos.example.test/export?bbox={bbox-epsg-3857}&size=256,256&format=image%2Fpng&v=1.2.3";
/** What the server answers for an image that service holds: its own address, with no end. */
const fromService = (urlTemplate = BY_EDGES) => ({
    urlTemplate, fromService: true, minZoom: 14, maxZoom: 21, attribution: "A county, 2025",
});

const basemap = (input: string, over: object = {}) => ({ source: { urlTemplate: input, attribution: "" }, ...over });
const STREETS = { source: { urlTemplate: "https://tile.example.org/{z}/{x}/{y}.png", attribution: "Streets" } };
const WALKS = { layerRefs: [{ dataRef: "walks" }] };

/** *value*, and all it holds, that no code may change. */
function frozen<T>(value: T): T {
    if (value && typeof value === "object") Object.values(Object.freeze(value)).forEach(frozen);
    return value;
}

const { AutkGrammar } = grammarBuild();
/** A street south of the image. */
const STREET = {
    type: "geojson", outputTableName: "walks", coordinateFormat: "EPSG:4326",
    geojsonObject: {
        type: "FeatureCollection",
        features: [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[-87.66, 41.7], [-87.64, 41.7]] } }],
    },
};

/** Run *spec* with *tiles* as the node does: the grammar, whose maps are autk-map's own. */
async function run(spec: any, tiles: RunTiles = PHOTO): Promise<any> {
    const targets = [spec.map].flat().map((_: unknown, index: number) => mapCanvas(`map-${index}`).id);
    const grammar = new AutkGrammar({ map: targets });
    await runWithTiles(grammar, { data: [STREET], ...spec }, tiles);
    return grammar;
}

/** Whether *waited* has ended by now, with fake timers. */
async function ended(waited: Promise<void>): Promise<boolean> {
    let done = false;
    void waited.then(() => { done = true; });
    await jest.advanceTimersByTimeAsync(0);
    return done;
}

afterEach(() => {
    document.body.replaceChildren();
    jest.restoreAllMocks();
});

describe("the document the grammar runs", () => {
    test("has the address of the image's tiles, which the document never does", async () => {
        const spec = frozen({ map: { basemap: basemap("input_0", { title: "Photo", opacity: 0.8 }), ...WALKS } });
        const [map] = (await run(spec)).maps;
        const photo = map.layerManager.searchByLayerId("Photo");
        expect(photo.source).toEqual({
            urlTemplate: address(), minZoom: 0, maxZoom: 15, tileSize: 256, subdomains: [],
            attribution: [expect.objectContaining({ text: "Cook County, 2023" })],
        });
        expect(photo.layerRenderInfo.opacity).toBe(0.8);
        expect(layersOf(map)).toEqual(["Photo", "walks"]);
        expect(spec.map.basemap.source.urlTemplate).toBe("input_0");
    });

    test("names each input as the document does, a chip or a name, on each of its maps", async () => {
        const spec = frozen({
            map: [
                { basemap: basemap("[!! input_1 !!]"), ...WALKS },
                { ...WALKS },
                { basemap: basemap("input_0"), ...WALKS },
                { basemap: STREETS, ...WALKS },
            ],
        });
        const { maps } = await run(spec, tilesOf({ input_0: {}, input_1: { urlTemplate: address("2.other") } }));
        const templates = maps.map((map: any) => map.layerManager.searchByLayerId("Basemap")?.source.urlTemplate);
        expect(templates).toEqual([address("2.other"), undefined, address(), STREETS.source.urlTemplate]);
    });

    test.each([["by its place", BY_PLACE], ["by its edges", BY_EDGES]])(
        "has a tile service's own address as the service takes it, one that names a tile %s",
        async (_how, urlTemplate) => {
            const spec = frozen({ map: { basemap: basemap("input_0", { title: "Photo" }), ...WALKS } });
            const [map] = (await run(spec, tilesOf({ input_0: fromService(urlTemplate) }))).maps;
            expect(map.layerManager.searchByLayerId("Photo").source).toEqual({
                urlTemplate, minZoom: 14, maxZoom: 21, tileSize: 256, subdomains: [],
                attribution: [expect.objectContaining({ text: "A county, 2025" })],
            });
            expect(layersOf(map)).toEqual(["Photo", "walks"]);
        },
    );

    test.each([
        ["a ready-made basemap", "esriWorldImagery", TILE_SOURCES.esriWorldImagery.urlTemplate],
        ["an address typed by hand that names a tile by its place", { urlTemplate: BY_PLACE, attribution: "Typed" }, BY_PLACE],
        ["an address typed by hand that names a tile by its edges", { urlTemplate: BY_EDGES, attribution: "Typed" }, BY_EDGES],
    ])("leaves %s as it is, beside a map of an input", async (_which, source, reaches) => {
        const spec = frozen({ map: [{ basemap: { source }, ...WALKS }, { basemap: basemap("input_0"), ...WALKS }] });
        expect(documentWithTiles(spec, PHOTO).map[0]).toBe(spec.map[0]);
        const { maps } = await run(spec);
        const templates = maps.map((map: any) => map.layerManager.searchByLayerId("Basemap").source.urlTemplate);
        expect(templates).toEqual([reaches, address()]);
    });

    test("is the document itself when no map draws an input so", () => {
        for (const spec of [{ map: { ...WALKS, basemap: STREETS } }, { map: [WALKS] }, { plot: { mark: "point" } }]) {
            expect(documentWithTiles(spec, tilesOf({}))).toBe(spec);
        }
    });

    test("draws the other layers of a map whose image it has no link to", async () => {
        const spec = frozen({ map: [{ basemap: basemap("input_1"), ...WALKS }, { basemap: basemap("input_0"), ...WALKS }] });
        const { maps } = await run(spec);
        expect(maps.map(layersOf)).toEqual([["walks"], ["Basemap", "walks"]]);
    });

    test("keeps a maximum zoom the document sets lower, and none past the image's", () => {
        const zooms = (written: object) => {
            const spec = { map: { basemap: { source: { urlTemplate: "input_0", attribution: "", ...written } }, ...WALKS } };
            const { minZoom, maxZoom, tileSize } = documentWithTiles(spec, PHOTO).map.basemap.source;
            return [minZoom, maxZoom, tileSize];
        };
        expect(zooms({ maxZoom: 12 })).toEqual([0, 12, 256]);
        expect(zooms({ maxZoom: 19, minZoom: 3, tileSize: 512 })).toEqual([0, 15, 256]);
        expect(zooms({ maxZoom: 12.5 })).toEqual([0, 15, 256]);
    });
});

describe("the credit a map shows", () => {
    const creditOf = async (written: unknown, linked: string | null) => {
        const spec = { map: { basemap: { source: { urlTemplate: "input_0", attribution: written } }, ...WALKS } };
        const [map] = (await run(spec, tilesOf({ input_0: { attribution: linked } }))).maps;
        return map.layerManager.searchByLayerId("Basemap").attribution.map(({ text }: { text: string }) => text);
    };

    test("is the document's, else the image's, else says whose imagery it is, never none", async () => {
        expect(await creditOf("Cook County", "A file's own credit")).toEqual(["Cook County"]);
        expect(await creditOf(" ", "A file's own credit")).toEqual(["A file's own credit"]);
        expect(await creditOf("", " ")).toEqual(["Imagery from this dataflow"]);
        expect(await creditOf(undefined, null)).toEqual(["Imagery from this dataflow"]);
    });

    test("is a text, whatever it holds", async () => {
        const markup = '<img src=x onerror="alert(1)">';
        expect(await creditOf("", markup)).toEqual([markup]);
    });
});

describe("a map of the image alone", () => {
    /** The camera the grammar's run gives a map of *entry*, with its image. */
    const cameraOf = (entry: object) =>
        documentWithTiles({ map: { basemap: basemap("input_0"), ...entry } }, PHOTO).map.camera;
    /** The middle of the image, and the zoom at which its longer side, its height on the map, is 512 CSS pixels. */
    const MIDDLE = [expect.closeTo(-87.65, 9), expect.closeTo(41.85, 9)];
    const ZOOM = expect.closeTo(Math.log2(720 / (0.1 / Math.cos((41.85 * Math.PI) / 180))), 6);

    test("is run looking at the image, though the document lists no layer and gives no view", async () => {
        const entry = frozen({ basemap: basemap("input_0") });
        const [map] = (await run({ map: entry })).maps;
        expect(layersOf(map)).toEqual(["Basemap"]);
        const [x, y] = map.layerManager.origin;
        const [lookX, lookY] = map.camera.getLookAt();
        const middle = inWorkspace(-87.65, 41.85);
        expect([x + lookX, y + lookY]).toEqual([expect.closeTo(middle[0], 0), expect.closeTo(middle[1], 0)]);
        expect(entry).toEqual({ basemap: basemap("input_0") });
    });

    test("is framed on the image, in the CRS its map draws in", async () => {
        const grammar = await run({ map: { basemap: basemap("input_0"), layerRefs: [] } });
        const [map] = grammar.maps;
        const fit = jest.spyOn(map, "fitBounds");
        frameMaps(grammar);
        const [southWest, northEast] = [inWorkspace(-87.7, 41.8), inWorkspace(-87.6, 41.9)];
        expect(fit).toHaveBeenCalledTimes(1);
        const [bounds, options] = fit.mock.calls[0] as [number[], { height: number }];
        expect(bounds).toEqual([...southWest, ...northEast].map((value) => expect.closeTo(value, 0)));
        expect(options).toEqual({ height: 0 });
    });

    test("is framed with its layers when it has some", async () => {
        const grammar = await run({ map: { basemap: basemap("input_0"), ...WALKS } });
        const fit = jest.spyOn(grammar.maps[0], "fitBounds");
        frameMaps(grammar);
        const [, south] = inWorkspace(-87.66, 41.7);
        const [, north] = inWorkspace(-87.6, 41.9);
        const [bounds] = fit.mock.calls[0] as [number[]];
        expect([bounds[1], bounds[3]]).toEqual([expect.closeTo(south, 0), expect.closeTo(north, 0)]);
    });

    test("is framed on its layers alone when a tile service holds the image, and on that image when it has none", async () => {
        /** South and north of what a map of *entry* is framed on, in the CRS it draws in. */
        const framedOn = async (entry: object) => {
            const spec = { map: { basemap: basemap("input_0"), ...entry } };
            const grammar = await run(spec, tilesOf({ input_0: fromService() }));
            const fit = jest.spyOn(grammar.maps[0], "fitBounds");
            frameMaps(grammar);
            const [[, south, , north]] = fit.mock.calls[0] as [number[]];
            return [south, north];
        };
        const at = (latitude: number) => expect.closeTo(inWorkspace(-87.65, latitude)[1], 0);
        // The street lies along one latitude, south of the image.
        expect(await framedOn(WALKS)).toEqual([at(41.7), at(41.7)]);
        expect(await framedOn({})).toEqual([at(41.8), at(41.9)]);
    });

    test("keeps what the document writes of its camera, and takes the rest from the image", () => {
        expect(cameraOf({})).toEqual({ center: MIDDLE, zoom: ZOOM });
        expect(cameraOf({ camera: { pitch: 40, zoom: 9 } })).toEqual({ center: MIDDLE, zoom: 9, pitch: 40 });
        expect(cameraOf({ camera: { center: [-87.6, 41.8] } })).toEqual({ center: [-87.6, 41.8], zoom: ZOOM });
        // The grammar takes no center beside a fitBounds, which the node's own framing stands in for.
        expect(cameraOf({ camera: { fitBounds: true, bearing: 10 } })).toEqual({ center: MIDDLE, zoom: ZOOM, bearing: 10 });
    });

    test("gets a view under its layers too, since layers with no geometry give it none", () => {
        expect(cameraOf(WALKS)).toEqual({ center: MIDDLE, zoom: ZOOM });
    });

    test("keeps its own view on a terrain that gives one, and along a route", () => {
        const route = { route: { dataRef: "walks" } };
        expect(cameraOf({ camera: route })).toEqual(route);
        expect(cameraOf({ terrain: { dataRef: "heights" } })).toBeUndefined();
        expect(cameraOf({ terrain: { tileSource: "awsTerrarium" }, ...WALKS })).toBeUndefined();
        expect(cameraOf({ terrain: { tileSource: "awsTerrarium" }, layerRefs: [] })).toEqual({ center: MIDDLE, zoom: ZOOM });
    });

    test("of an image with no extent, a point, has a zoom the grammar takes", () => {
        const spec = { map: { basemap: basemap("input_0") } };
        const { camera } = documentWithTiles(spec, tilesOf({ input_0: { bounds: [-87.65, 41.85, -87.65, 41.85] } })).map;
        expect(camera).toEqual({ center: [-87.65, 41.85], zoom: 30 });
    });
});

describe("what a map's basemap is to what the node says it drew", () => {
    const NONE = tilesOf({});
    /** Counts of a document whose maps list no layer, with nothing at hand. */
    const NO_LAYERS: RenderCounts = {
        layersRequested: 0, layersResolved: 0, layersDrawn: 0, requestedRefs: [], availableRefs: [], emptyRefs: [],
    };
    /** Counts of one whose one layer draws a table with no rows, which its data section loaded. */
    const EMPTY_WALKS: RenderCounts = {
        layersRequested: 1, layersResolved: 1, layersDrawn: 0, requestedRefs: ["walks"], availableRefs: ["walks"],
        emptyRefs: ["walks"], rowsIn: 0, sourceRows: 0,
    };
    /** What the node says of *spec*, whose layers count as *counts*. */
    const saidOf = (spec: object, tiles: RunTiles, counts: RenderCounts) => {
        const counted = countedWithBasemaps(counts, basemapsDrawn(spec, tiles));
        return renderOutcome(counted).message || partialRenderNote(counted);
    };
    const IMAGE = { basemap: basemap("input_0") };

    test("a map draws with an image at hand, and with a tile service's tiles where it lists no layer", () => {
        const spec = {
            map: [
                { ...IMAGE, ...WALKS }, { basemap: basemap("input_1") }, { basemap: basemap("input_2") },
                { basemap: STREETS }, { basemap: STREETS, layerRefs: [] }, { basemap: STREETS, ...WALKS }, WALKS,
            ],
        };
        const tiles = { ...PHOTO, unread: new Map([["input_1", "its files are private"]]) };
        expect(basemapsDrawn(spec, tiles)).toEqual({
            draws: [true, false, false, true, true, false, false], images: ["input_0", "input_2"], atHand: ["input_0"], services: 2,
        });
    });

    test("one that draws is a layer drawn, which needs no rows", () => {
        expect(saidOf({ map: IMAGE }, PHOTO, NO_LAYERS)).toBe("");
        expect(saidOf({ map: { basemap: STREETS } }, NONE, NO_LAYERS)).toBe("");
        expect(saidOf({ map: { ...IMAGE, ...WALKS } }, PHOTO, EMPTY_WALKS)).toBe("drew 1 of 2 layers: walks has no rows.");
        expect(saidOf({ map: [{ basemap: STREETS }, WALKS] }, NONE, EMPTY_WALKS)).toBe("drew 1 of 2 layers: walks has no rows.");
        expect(saidOf({ map: { ...IMAGE, layerRefs: [{ dataRef: "gone" }] } }, PHOTO, {
            ...NO_LAYERS, layersRequested: 1, requestedRefs: ["gone"], availableRefs: ["walks"],
        })).toBe("drew 1 of 2 layers: the rest name data the dataflow does not produce (asked for: input_0, gone; available: input_0, walks).");
    });

    test("an image that did not come is one asked for: nothing arrived, or the document names what it does not have", () => {
        expect(saidOf({ map: IMAGE }, NONE, NO_LAYERS)).toMatch(/^rendered nothing: 0 rows arrived at this node/);
        expect(saidOf({ map: IMAGE }, NONE, { ...NO_LAYERS, availableRefs: ["walks"] }))
            .toContain("names data the dataflow does not produce (asked for: input_0; available: walks)");
    });

    test("nothing changes for maps with no basemap that draws, or whose image is not for this reader", () => {
        const unread = { ...NONE, unread: new Map([["input_0", "its files are private"]]) };
        for (const [spec, tiles] of [[{ map: WALKS }, NONE], [{ map: { basemap: STREETS, ...WALKS } }, NONE], [{ map: { ...IMAGE, ...WALKS } }, unread]] as const) {
            expect(countedWithBasemaps(EMPTY_WALKS, basemapsDrawn(spec, tiles))).toBe(EMPTY_WALKS);
        }
    });
});

describe("what a run throws", () => {
    const spec = { map: { basemap: basemap("input_0", { title: "walks" }), ...WALKS } };
    const failing = (error: unknown) => ({ run: async () => { throw error; } });

    test("is the grammar's own words, with the document's names", async () => {
        await expect(run(spec)).rejects.toThrow(
            'Map 0: the basemap\'s title "walks" is also a layer\'s. Give the basemap a title of its own.',
        );
    });

    test("never holds a signed link to a tile, in its words or in where it was thrown", async () => {
        const tile = "http://localhost:5002/api/projects/flow/map-tiles/12/1050/1522?t=photo-for-ana.1.first";
        const error = Object.assign(new TypeError(`Failed to load ${tile} of "${address()}".`), { stack: `TypeError at ${address()}:1:2` });
        const thrown = await runWithTiles(failing(error), spec, PHOTO).catch((caught) => caught);
        expect(thrown).toBeInstanceOf(Error);
        expect(thrown.name).toBe("TypeError");
        expect(thrown.message).toBe('Failed to load (map tiles) of "(map tiles)".');
        expect(thrown.stack).toBe("TypeError at (map tiles)");
        await expect(runWithTiles(failing(`no ${address()} here`), spec, PHOTO)).rejects.toThrow("no (map tiles) here");
    });

    test("keeps a tile service's address, which is public, in the grammar's words and in autk-map's", async () => {
        const tile = BY_EDGES.replace("{bbox-epsg-3857}", "-9762000.5,5103000.25,-9761000,5104000");
        for (const words of [`Failed to load ${tile}.`, `no "${BY_PLACE}" here`]) {
            const error = new Error(words);
            await expect(runWithTiles(failing(error), spec, tilesOf({ input_0: fromService() }))).rejects.toBe(error);
        }
        // Beside a signed link, which goes.
        await expect(runWithTiles(failing(`${tile} and ${address()}`), spec, PHOTO)).rejects.toThrow(`${tile} and (map tiles)`);
    });

    test("is the very error when it holds none", async () => {
        const stopped = Object.assign(new Error("stopped"), { stopped: true });
        await expect(runWithTiles(failing(stopped), spec, PHOTO)).rejects.toBe(stopped);
    });
});

describe("an image whose link lapses", () => {
    const input = { dataType: "outputs", data: ["photo", "files"].map((path) => ({ path, dataType: "raster" })) };
    const said: string[] = [];
    const report = (message: string) => { said.push(message); };
    const answered = (signed: string) => ({ state: "ready", ...given({ urlTemplate: address(signed) }), expiresIn: HOURS_8 / 1000 });
    const refused = (status: number, message: string | null = null) => ({ state: "refused", status, code: null, message });
    let sessions = 0;
    let stop: () => void = () => undefined;

    /** Draw *spec* as the node does, with a link asked for now, and keep its images open. */
    async function drawn(spec: any) {
        const tiles = (await tilesForRun(input, spec, { read: jest.fn() }))!;
        const grammar = await run(spec, tiles);
        stop = keepTilesOpen(grammar, spec, tiles, report);
        mockMint.mockClear();
        return grammar;
    }

    const photoOf = (map: any) => map.layerManager.searchByLayerId("Photo");
    const addressOf = (map: any) => photoOf(map).source.urlTemplate;
    const spec = { map: { basemap: basemap("input_0", { title: "Photo", opacity: 0.8 }), ...WALKS } };
    /** Two tiles side by side under the image, 12/1050/1522 and 12/1051/1522, by the numbers Autark gives them. */
    const TILES_OF_12 = [1522 * 2 ** 12 + 1050, 1522 * 2 ** 12 + 1051];

    beforeEach(() => {
        jest.useFakeTimers();
        said.length = 0;
        sessions += 1;
        mockSignIn = `ana-${sessions}`;
        mockMint.mockReset();
        mockMint.mockResolvedValue(answered("1.first"));
    });

    afterEach(() => {
        stop();
        jest.useRealTimers();
    });

    test("is loaded again from another, alone, in its place and as the person left it", async () => {
        const [map] = (await drawn(spec)).maps;
        const [photo, walks] = map.layerManager.layers;
        map.updateRenderInfo("Photo", { opacity: 0.4 });
        mockMint.mockResolvedValue(answered("2.second"));
        await jest.advanceTimersByTimeAsync(HOURS_8 - 6 * MINUTE);
        expect(mockMint).not.toHaveBeenCalled();
        await jest.advanceTimersByTimeAsync(MINUTE);
        expect(mockMint).toHaveBeenCalledTimes(1);
        expect(addressOf(map)).toBe(address("2.second"));
        expect(photoOf(map)).not.toBe(photo);
        expect(photoOf(map).layerRenderInfo).toMatchObject({ opacity: 0.4, isSkip: false });
        expect(photoOf(map).attribution).toEqual(photo.attribution);
        expect(map.layerManager.layers).toEqual([photoOf(map), walks]);
        expect(map.layerManager.layers[1]).toBe(walks);

        // The next one, eight hours on, when the person has hidden the image.
        map.updateRenderInfo("Photo", { isSkip: true });
        mockMint.mockResolvedValue(answered("3.third"));
        await jest.advanceTimersByTimeAsync(HOURS_8);
        expect(addressOf(map)).toBe(address("3.third"));
        expect(layersOf(map)).toEqual(["Photo (hidden)", "walks"]);
        expect(said).toEqual([]);
    });

    test.each([
        ["its document has a click select them", { isPick: true, pickZoom: 12 }, {}],
        ["the person had a click select them, in the map's menu", { pickZoom: 12 }, { isClick: true }],
    ])("keeps the tiles selected on it, their zoom and the pointer's light, and tells none of it, when %s", async (_where, keys, chosen) => {
        const [map] = (await drawn({ map: { basemap: basemap("input_0", { title: "Photo", ...keys }), ...WALKS } })).maps;
        const photo = photoOf(map);
        map.updateRenderInfo("Photo", { ...chosen, isHover: true });
        map.setSelection("Photo", TILES_OF_12);
        const told = jest.fn();
        map.events.on(MapEvent.CLICK, told);
        mockMint.mockResolvedValue(answered("2.second"));
        await jest.advanceTimersByTimeAsync(HOURS_8 - 5 * MINUTE);
        const again = photoOf(map);
        expect(again).not.toBe(photo);
        expect(addressOf(map)).toBe(address("2.second"));
        expect([again.pickZoom, again.highlightedIds]).toEqual([12, TILES_OF_12]);
        expect(map.activeClickLayer).toBe(again);
        expect(map.activeHoverLayer).toBe(again);
        expect(told).not.toHaveBeenCalled();
    });

    test("takes the click and the pointer from no layer that has them, and lights no tile when none was selected", async () => {
        const [map] = (await drawn(spec)).maps;
        const walks = map.layerManager.searchByLayerId("walks");
        map.updateRenderInfo("walks", { isClick: true, isHover: true });
        map.setSelection("walks", [0]);
        mockMint.mockResolvedValue(answered("2.second"));
        await jest.advanceTimersByTimeAsync(HOURS_8 - 5 * MINUTE);
        expect(addressOf(map)).toBe(address("2.second"));
        expect(map.activeClickLayer).toBe(walks);
        expect(map.activeHoverLayer).toBe(walks);
        expect(walks.highlightedIds).toEqual([0]);
        expect(photoOf(map).highlightedIds).toEqual([]);
    });

    test("is loaded again as the tab is shown after a sleep, which stops a timer", async () => {
        const [map] = (await drawn(spec)).maps;
        mockMint.mockResolvedValue(answered("2.second"));
        document.dispatchEvent(new Event("visibilitychange"));
        await jest.advanceTimersByTimeAsync(0);
        expect(mockMint).not.toHaveBeenCalled();
        jest.setSystemTime(Date.now() + 2 * HOURS_8);
        document.dispatchEvent(new Event("visibilitychange"));
        await jest.advanceTimersByTimeAsync(0);
        expect(addressOf(map)).toBe(address("2.second"));
    });

    test("is asked for once, whichever maps draw it", async () => {
        const map = spec.map;
        const { maps } = await drawn({ map: [map, { ...map, basemap: basemap("input_1", { title: "Photo" }) }, map] });
        mockMint.mockImplementation(async (fileName: string) => answered(fileName === "photo" ? "2.photo" : "2.files"));
        await jest.advanceTimersByTimeAsync(HOURS_8 - 5 * MINUTE);
        expect(mockMint.mock.calls.map(([fileName]) => fileName)).toEqual(["photo", "files"]);
        expect(maps.map(addressOf)).toEqual([address("2.photo"), address("2.files"), address("2.photo")]);
    });

    test("stays drawn when no link comes, and the person is told why, once", async () => {
        const [map] = (await drawn(spec)).maps;
        const { layers } = map.layerManager;
        mockMint.mockResolvedValue(refused(503));
        // Until the link lapses it opens the image still, and nothing is said.
        await jest.advanceTimersByTimeAsync(HOURS_8 - MINUTE);
        expect(mockMint).toHaveBeenCalledTimes(5);
        expect(said).toEqual([]);
        await jest.advanceTimersByTimeAsync(3 * MINUTE);
        expect(mockMint).toHaveBeenCalledTimes(8);
        expect(said).toEqual(["input_0 cannot be drawn: the server failed to open it (HTTP 503); try again in a moment."]);
        expect(map.layerManager.layers).toEqual(layers);
        // Asked again each minute, it is loaded once one comes.
        mockMint.mockResolvedValue(answered("2.second"));
        await jest.advanceTimersByTimeAsync(MINUTE);
        expect(addressOf(map)).toBe(address("2.second"));
        expect(said).toHaveLength(1);
    });

    test("is not asked for again once the server refuses the image", async () => {
        await drawn(spec);
        mockMint.mockResolvedValue(refused(404, "its output is not on the server"));
        await jest.advanceTimersByTimeAsync(HOURS_8 + HOURS_8);
        expect(mockMint).toHaveBeenCalledTimes(1);
        expect(said).toEqual(["input_0 cannot be drawn: its output is not on the server."]);
    });

    test("that autk-map does not load again is told, with no address", async () => {
        const [map] = (await drawn(spec)).maps;
        jest.spyOn(map, "loadTiles").mockImplementation((_id, { source }: any) => { throw new Error(`no ${source.urlTemplate}`); });
        mockMint.mockResolvedValue(answered("2.second"));
        await jest.advanceTimersByTimeAsync(HOURS_8);
        expect(said).toEqual(["The imagery of input_0 could not be loaded again: no (map tiles)"]);
    });

    test("is left alone once the node drew again, was stopped or left the page", async () => {
        const listening = jest.spyOn(document, "addEventListener");
        const [map] = (await drawn(spec)).maps;
        const [look] = listening.mock.calls.filter(([event]) => event === "visibilitychange");
        let answer: (value: unknown) => void = () => undefined;
        mockMint.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
        // One ask at a time, however long its answer takes.
        await jest.advanceTimersByTimeAsync(HOURS_8 - 2 * MINUTE);
        expect(mockMint).toHaveBeenCalledTimes(1);
        const ending = jest.spyOn(document, "removeEventListener");
        stop();
        expect(ending).toHaveBeenCalledWith(...look);
        expect(jest.getTimerCount()).toBe(0);
        answer(answered("2.second"));
        await jest.advanceTimersByTimeAsync(HOURS_8);
        expect(mockMint).toHaveBeenCalledTimes(1);
        expect(addressOf(map)).toBe(address("1.first"));
    });

    test("is not loaded on a map that was destroyed, nor does a picture wait for it", async () => {
        const [map] = (await drawn(spec)).maps;
        const load = jest.spyOn(map, "loadTiles");
        map.destroy();
        expect(await ended(tilesSettled(map))).toBe(true);
        mockMint.mockResolvedValue(answered("2.second"));
        await jest.advanceTimersByTimeAsync(HOURS_8);
        expect(load).not.toHaveBeenCalled();
        expect(said).toEqual([]);
    });

    test("asks for nothing when no map draws an input so", () => {
        const before = jest.getTimerCount();
        keepTilesOpen({ maps: [] }, { map: WALKS }, tilesOf({}), report)();
        keepTilesOpen({ maps: [] }, { map: WALKS }, tilesOf({}), report);
        expect(jest.getTimerCount()).toBe(before);
    });

    test("is asked for alone beside one a tile service holds, whose address has no end", async () => {
        const answers = { photo: { state: "ready", ...given(fromService()) }, files: answered("1.first") };
        mockMint.mockImplementation(async (fileName: "photo" | "files") => answers[fileName]);
        const files = { ...spec.map, basemap: basemap("input_1", { title: "Photo" }) };
        const { maps } = await drawn({ map: [spec.map, files] });
        expect(maps.map(addressOf)).toEqual([BY_EDGES, address("1.first")]);
        mockMint.mockResolvedValue(answered("2.second"));
        await jest.advanceTimersByTimeAsync(HOURS_8 - 5 * MINUTE);
        expect(mockMint.mock.calls.map(([fileName]) => fileName)).toEqual(["files"]);
        expect(maps.map(addressOf)).toEqual([BY_EDGES, address("2.second")]);
    });

    test("is not one a tile service holds: nothing looks at the time for it, nor asks for it again", async () => {
        mockMint.mockResolvedValue({ state: "ready", ...given(fromService()) });
        const tiles = (await tilesForRun(input, spec, { read: jest.fn() }))!;
        const before = jest.getTimerCount();
        const listening = jest.spyOn(document, "addEventListener");
        stop = keepTilesOpen({ maps: [] }, spec, tiles, report);
        expect(jest.getTimerCount()).toBe(before);
        expect(listening).not.toHaveBeenCalled();
        jest.setSystemTime(Date.now() + 100 * HOURS_8);
        document.dispatchEvent(new Event("visibilitychange"));
        await jest.advanceTimersByTimeAsync(HOURS_8);
        expect(mockMint).toHaveBeenCalledTimes(1);
    });
});

describe("a picture waits for the tiles its map needs", () => {
    let stats: Record<string, unknown>;
    const layer = { layerInfo: { id: "Photo", typeLayer: "tiles" }, layerRenderInfo: { isSkip: false, opacity: 1 } };
    const map = () => ({ layerManager: { layers: [layer] }, getTileStats: () => stats }) as any;

    beforeEach(() => {
        jest.useFakeTimers();
        layer.layerRenderInfo.isSkip = false;
        // Before its first frame a map has chosen no tile.
        stats = { selectedTiles: 0, readyTiles: 0, missingTiles: 0, idle: true };
    });

    afterEach(() => {
        jest.useRealTimers();
    });

    test("until each has come or was refused", async () => {
        const waited = tilesSettled(map());
        await jest.advanceTimersByTimeAsync(1_000);
        expect(await ended(waited)).toBe(false);
        stats = { selectedTiles: 6, readyTiles: 4, missingTiles: 2, idle: false };
        await jest.advanceTimersByTimeAsync(1_000);
        expect(await ended(waited)).toBe(false);
        stats = { selectedTiles: 6, readyTiles: 5, missingTiles: 1, idle: true };
        await jest.advanceTimersByTimeAsync(100);
        expect(await ended(waited)).toBe(true);
    });

    test("until the map has drawn the last to come, at its next frame", async () => {
        const { map: photo, tilesCome } = await mapThatRunsFrames("photo");
        photo.setView({ center: { latitude: 41.85, longitude: -87.65 }, zoom: 13 });
        photo.loadTiles("Photo", { source: { urlTemplate: address(), attribution: "Cook County, 2023", maxZoom: 15 } });
        // Its first frame asks for the tiles, eight at once, and its second draws those.
        await jest.advanceTimersByTimeAsync(16);
        expect(await tilesCome()).toBe(8);
        await jest.advanceTimersByTimeAsync(16);
        // The last two come. Nothing more is asked for, and two of the six in view still draw a coarser one.
        expect(await tilesCome()).toBe(2);
        expect(photo.getTileStats("Photo")).toMatchObject({ selectedTiles: 6, readyTiles: 4, fallbackTiles: 2, idle: false });
        expect(drawnTilesOf(photo)).toMatchObject({ selected: 6, ready: 4, settled: false });
        const waited = tilesSettled(photo);
        expect(await ended(waited)).toBe(false);
        await jest.advanceTimersByTimeAsync(100);
        expect(await ended(waited)).toBe(true);
        expect(drawnTilesOf(photo)).toMatchObject({ selected: 6, ready: 6, missing: 0, settled: true });
        photo.destroy();
    });

    test("for ten seconds at most", async () => {
        const waited = tilesSettled(map());
        await jest.advanceTimersByTimeAsync(9_900);
        expect(await ended(waited)).toBe(false);
        await jest.advanceTimersByTimeAsync(100);
        expect(await ended(waited)).toBe(true);
        expect(jest.getTimerCount()).toBe(0);
    });

    test("no longer than asked, nor than its signal says", async () => {
        const overtaken = new AbortController();
        const [waited, dropped] = [tilesSettled(map(), 2_000), tilesSettled(map(), 2_000, overtaken.signal)];
        await jest.advanceTimersByTimeAsync(500);
        overtaken.abort();
        await jest.advanceTimersByTimeAsync(100);
        expect([await ended(waited), await ended(dropped)]).toEqual([false, true]);
        await jest.advanceTimersByTimeAsync(1_400);
        expect(await ended(waited)).toBe(true);
        expect(jest.getTimerCount()).toBe(0);
    });

    test("and not at all for a map that draws none: with no tiles, with hidden ones, or on a hidden page", async () => {
        expect(await ended(tilesSettled({ layerManager: { layers: [] } }))).toBe(true);
        expect(await ended(tilesSettled(undefined))).toBe(true);
        layer.layerRenderInfo.isSkip = true;
        expect(await ended(tilesSettled(map()))).toBe(true);
        layer.layerRenderInfo.isSkip = false;
        const hidden = jest.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
        expect(await ended(tilesSettled(map()))).toBe(true);
        hidden.mockRestore();
    });
});
