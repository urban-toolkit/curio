/**
 * An Autark node whose maps draw an input as map tiles, mounted and run as the
 * canvas runs it (adapters/node/autkGrammarBehavior): what it loads and draws
 * of its input, one whose tiles a tile service holds among them, what it says
 * of an image it cannot draw, what it shows while the server prepares one, what
 * it hands on, what a pick on its maps tells the nodes linked to it, and that
 * the signed address of the tiles reaches the map and nothing else.
 *
 * The grammar and its maps are the builds the app bundles
 * (_support/autkMapWithoutGpu), so each map read here is the one autk-map made
 * of the document the node ran.
 */
jest.mock("../../../providers/FlowProvider", () => require("../../_support/autkNodeMocks").flowProviderModule);
jest.mock("../../../providers/ToastProvider", () => require("../../_support/autkNodeMocks").toastProviderModule);
jest.mock("../../../services/api", () => require("../../_support/autkNodeMocks").apiModule);
jest.mock("../../../JavaScriptInterpreter", () => ({ JavaScriptInterpreter: class {} }));
// What lists a node's runs in the Provenance drawer.
const mockListRun = jest.fn();
jest.mock("../../../providers/ProvenanceProvider", () => ({ useProvenanceContext: () => ({ nodeExecProv: mockListRun }) }));
// Links are held for a sign-in: each test has its own.
let mockSignIn = "";
jest.mock("../../../utils/authApi", () => ({ getToken: () => mockSignIn }));
jest.mock("@urban-toolkit/autk-grammar", () => require("../../_support/autkComputeStandIns").grammarBuild(), { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => require("../../_support/autkComputeStandIns").autkComputeModule, { virtual: true });
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });
jest.mock("@urban-toolkit/autk-map", () => require("../../_support/autkMapWithoutGpu").autkMapWithoutGpu(), { virtual: true });
// What each plot of a document drew.
const mockPlotted: string[] = [];
jest.mock("@urban-toolkit/autk-plot", () => ({
    ...require("../../_support/autkComputeStandIns").autkPlotModule,
    AutkPlot: class {
        events = { on: () => undefined, off: () => undefined };
        constructor(_element: HTMLElement, { collection }: any) { mockPlotted.push(`${collection.features.length} rows`); }
        setSelection() { }
        destroy() { }
    },
}), { virtual: true });
jest.mock("@urban-toolkit/autk-db", () => require("../../_support/autkDbOfMaps").autkDbOfMaps, { virtual: true });

import { act, waitFor } from "@testing-library/react";
import { AutkMap, MapEvent } from "@urban-toolkit/autk-map";
import { LayersInMemory } from "../../../adapters/node/autkLayersInMemory";
import { editFeaturesCode, type FeatureEdit } from "../../../utils/editFeatures/editFeatures";
import { viewRowsOf } from "../../../utils/references/viewSelections";
import { pictureOfTheMountedView } from "../../../utils/viewPictures";
import { inWorkspace } from "../../_support/autkDbOfMaps";
import { layersOf, layOutCanvases, mapsMade } from "../../_support/autkMapWithoutGpu";
import {
    apiModule, flowDashboard, flowEdges, flowNodes, inputsByPath, mapTilesLink, resetAutkNodeMocks, showToast, tileServiceLink,
} from "../../_support/autkNodeMocks";
import { mountAutkNode, stubWebGpu, unstubWebGpu } from "../../_support/autkNode";

/** A thin area across the image at *latitude*, in degrees. */
const across = (id: number, latitude: number) => ({
    type: "Feature", properties: { id },
    geometry: {
        type: "Polygon",
        coordinates: [[
            [-87.69, latitude], [-87.61, latitude], [-87.61, latitude + 0.001], [-87.69, latitude + 0.001], [-87.69, latitude],
        ]],
    },
});
const table = (...features: object[]) => ({ dataType: "geodataframe", data: { type: "FeatureCollection", features } });
/** Two sidewalks. */
const WALKS = table(across(0, 41.83), across(1, 41.87));
/** The files of a raster collection, a row each, with their outlines. */
const FILES = table({ ...across(0, 41.85), properties: { curio_file: "north.tif" } });
const several = (...data: object[]) => ({ dataType: "outputs", data });

/** The node's inputs as the canvas names them. */
const PHOTO = { path: "photo", dataType: "raster" };
const FROM_WALKS = { path: "walks", dataType: "geodataframe" };
const FROM_FILES = { path: "files", dataType: "geodataframe" };
/** The one row of an image a tile service holds. */
const FROM_COUNTY = { path: "county", dataType: "geodataframe" };

const image = (input = "input_0", title = "Photo") => ({ title, source: { urlTemplate: input, attribution: "" } });
const layers = (...tables: string[]) => ({ layerRefs: tables.map((dataRef) => ({ dataRef })) });
const ALONE = { map: { basemap: image() } };
const UNDER_WALKS = { map: { basemap: image(), ...layers("input_1") } };

/** What the node says once it drew all its document asks for. */
const DREW = { code: "success", content: "" };
const NOT_READABLE = {
    state: "refused", status: 403, code: "collection-not-readable", message: "you may not read the files of this collection",
};
const PRIVATE = "The imagery of input_0 comes from a dataset you cannot read in this dataflow. "
    + "Once the owner adds that dataset to the dataflow, everyone who opens the dataflow or its dashboard sees it.";
const HOURS_8 = 8 * 3_600_000;

/** Each load of a layer: in memory, since the documents that ask only draw their input (adapters/node/autkDrawnDirectly). */
let loads: jest.SpyInstance;
/** The name of each table the node's runs loaded, in order. */
const tablesLoaded = () => loads.mock.calls.map(([{ outputTableName }]) => outputTableName);

const handedOn = jest.fn();
const mint = apiModule.mintMapTiles;
let sessions = 0;

/** The node holding *spec*, fed *input*, its run, and another input reaching it. */
function mount(input: unknown, spec: object) {
    const data: Record<string, unknown> = { outputCallback: handedOn };
    const node = mountAutkNode("map", undefined, { input, code: JSON.stringify(spec), data });
    return {
        ...node,
        play: () => node.run(spec),
        begin: () => node.start(spec),
        feed: (next: unknown) => { data.input = next; node.rerender(); },
    };
}
/** Each output asked for as map tiles, in order, by its artifact and its place there. */
const asked = () => mint.mock.calls.map(([fileName, { part }]) => [fileName, part]);
const addressOf = (map: any): string => map.layerManager.searchByLayerId("Photo").source.urlTemplate;
/** What the node's body says in place of its maps. */
const notice = () => document.querySelector("[data-curio-node-empty]")?.textContent ?? null;
/** What a page's own read of the node's maps answers. */
const read = (what: "mapState" | "mapDrawing" | "mapViews") => (window as any)[`__curio_${what}`]("map");

/** Answers of the server that a test gives when it likes. An ask that is ended first reads as one with no answer. */
function heldAnswer(): { give: (answer: unknown) => Promise<void>; signal: () => AbortSignal } {
    let settle: (answer: unknown) => void = () => undefined;
    mint.mockImplementation((_fileName: string, { signal }: { signal: AbortSignal }) => new Promise((resolve) => {
        settle = resolve;
        signal.addEventListener("abort", () => resolve({ state: "refused", status: 0, code: null, message: null }));
    }));
    return {
        give: async (answer) => { await act(async () => { settle(answer); }); },
        signal: () => mint.mock.calls[mint.mock.calls.length - 1][1].signal,
    };
}
const until = (ended: Promise<void>) => act(async () => { await ended; });
const wait = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });

/**
 * A canvas where a Map Editor node hands the map its walks, and what writes an
 * edit of the node's, for which the map draws again: until a map is made, or
 * *shown* holds.
 */
function mapEditorFeeding(): (node: ReturnType<typeof mount>, edit: FeatureEdit, shown?: () => void) => Promise<void> {
    const canvas = (edits: FeatureEdit[] = []) => [
        { id: "photo", type: "curio.builtin/data-loading", data: {} },
        {
            id: "edits", type: "curio.builtin/edit-features",
            data: { input: FROM_WALKS, code: editFeaturesCode({ key: "id", layer: "input_0", edits }) },
        },
        { id: "map", type: "curio.builtin/autk-grammar", data: {} },
    ];
    flowNodes.current = canvas();
    flowEdges.current = [
        { source: "photo", target: "map", sourceHandle: "out", targetHandle: "in" },
        { source: "edits", target: "map", sourceHandle: "out", targetHandle: "in_1" },
    ];
    return async (node, edit, shown) => {
        const drawn = mapsMade.length;
        flowNodes.current = canvas([edit]);
        node.rerender();
        await waitFor(shown ?? (() => expect(mapsMade.length).toBeGreaterThan(drawn)));
        // The rest of the drawing: it is no run, so nothing says when it ends.
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
    };
}

beforeEach(() => {
    resetAutkNodeMocks();
    apiModule.fetchData.mockClear();
    apiModule.fetchRaster.mockClear();
    handedOn.mockClear();
    mockListRun.mockClear();
    inputsByPath.current = { walks: WALKS, files: FILES };
    mapsMade.length = 0;
    loads = jest.spyOn(LayersInMemory.prototype, "loadGeojson");
    mockPlotted.length = 0;
    sessions += 1;
    mockSignIn = `ana-${sessions}`;
    layOutCanvases();
    stubWebGpu();
});

afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
    unstubWebGpu();
});

describe("a map that draws an input as map tiles", () => {
    test.each([
        ["no list of layers", ALONE],
        ["an empty one", { map: { ...ALONE.map, layerRefs: [] } }],
    ])("is drawn with %s, from an output that is never fetched", async (_name, spec) => {
        const warned = jest.spyOn(console, "warn").mockImplementation(() => undefined);
        const node = mount(PHOTO, spec);
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["Photo"]]);
        expect(addressOf(mapsMade[0])).toMatch(/^\/api\/projects\/flow\/map-tiles\/\{z\}\/\{x\}\/\{y\}\?t=photo\./);
        expect(asked()).toEqual([["photo", null]]);
        expect(apiModule.fetchData).not.toHaveBeenCalled();
        expect(showToast).not.toHaveBeenCalled();
        // A map with no table is no document that lost its data.
        expect(warned).not.toHaveBeenCalled();
    });

    test("lies under the tables of its other inputs, which alone are fetched, once", async () => {
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["Photo", "input_1"]]);
        await node.play();
        expect(apiModule.fetchData.mock.calls).toEqual([["walks"]]);
    });

    test("takes a raster of a tuple by its place there, whatever its size, and asks for none of its cells", async () => {
        const raster = { dataType: "raster", data: "/store/photo.tif", meta: { width: 90_000, height: 90_000, count: 3 } };
        inputsByPath.current.pair = several(raster, WALKS);
        const node = mount({ path: "pair", dataType: "outputs" }, UNDER_WALKS);
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["Photo", "input_1"]]);
        expect(asked()).toEqual([["pair", 0]]);
        expect(apiModule.fetchRaster).not.toHaveBeenCalled();
    });

    test("shares one link with every map of the document that draws the same input", async () => {
        const node = mount(several(PHOTO, FROM_FILES), {
            map: [ALONE.map, { ...ALONE.map, ...layers("input_1") }, { basemap: image("input_1") }],
        });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["Photo"], ["Photo", "input_1"], ["Photo"]]);
        expect(asked()).toEqual([["photo", null], ["files", null]]);
        expect(addressOf(mapsMade[1])).toBe(addressOf(mapsMade[0]));
        expect(addressOf(mapsMade[2])).toContain("t=files.");
    });

    test("asks the tile service that holds an image for its tiles, and Curio's server for the address alone", async () => {
        mint.mockResolvedValue(tileServiceLink());
        const node = mount(FROM_COUNTY, ALONE);
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["Photo"]]);
        expect(addressOf(mapsMade[0])).toBe(tileServiceLink().urlTemplate);
        expect(asked()).toEqual([["county", null]]);
        expect(apiModule.fetchData).not.toHaveBeenCalled();
        expect(handedOn.mock.calls).toEqual([["map", FROM_COUNTY]]);
    });

    test("loads the input too when a layer draws it", async () => {
        const node = mount(FROM_FILES, { map: { basemap: image(), ...layers("input_0") } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["Photo", "input_0"]]);
        expect(tablesLoaded()).toEqual(["input_0"]);
    });

    test("loads what the node's last document only drew so, once a layer of the next one draws it", async () => {
        const node = mount(several(FROM_FILES, FROM_WALKS), UNDER_WALKS);
        await node.play();
        await node.run({ map: { basemap: image("input_1"), ...layers("input_0") } });
        expect(node.lastOutput()).toEqual(DREW);
        expect(layersOf(mapsMade[1])).toEqual(["Photo", "input_0"]);
        expect(apiModule.fetchData.mock.calls).toEqual([["walks"], ["files"]]);
    });

    test("makes no table of it: a selection that names none lands on what the map draws", async () => {
        inputsByPath.current.pair = several(FILES, WALKS);
        const node = mount({ path: "pair", dataType: "outputs" }, UNDER_WALKS);
        await node.play();
        expect(tablesLoaded()).toEqual(["input_1"]);
        await node.receive([{ nodeId: "chart", details: { pick: { type: "POINT", data: [1], priority: 1 } }, priority: 1 }]);
        expect(await read("mapState")).toMatchObject({ input_1: { lit: [{ id: 1 }] } });
        expect((await viewRowsOf("map"))?.columns).toEqual(["id"]);
    });

    test("opens on all of it, straight down, though the grammar's run needs a view of it first", async () => {
        await mount(PHOTO, ALONE).play();
        const { layerManager, camera } = mapsMade[0];
        const matrix = camera.getViewProjectionMatrix();
        /** Where a point lies on the canvas, from -1 to 1 each way. */
        const onCanvas = (longitude: number, latitude: number) => {
            const [x, y] = inWorkspace(longitude, latitude).map((value, axis) => value - layerManager.origin[axis]);
            const [right, up, depth] = [0, 1, 3].map((row) => matrix[row] * x + matrix[row + 4] * y + matrix[row + 12]);
            return [right / depth, up / depth];
        };
        const [west, south] = onCanvas(-87.7, 41.8);
        const [east, north] = onCanvas(-87.6, 41.9);
        expect(Math.max(-west, east, -south, north)).toBeLessThan(1);
        expect(north - south).toBeGreaterThan(1.6);
        expect(read("mapViews")[0].camera).toBeUndefined();
    });

    test("is turned by the camera its document writes", async () => {
        const node = mount(PHOTO, { map: { ...ALONE.map, camera: { pitch: 40 } } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        const { eye, lookAt } = read("mapViews")[0];
        const tilt = (Math.atan2(Math.hypot(eye[0] - lookAt[0], eye[1] - lookAt[1]), eye[2] - lookAt[2]) * 180) / Math.PI;
        expect(tilt).toBeCloseTo(40, 3);
    });
});

describe("a map of a tile service's tiles alone", () => {
    const service = { source: { urlTemplate: "https://tile.example.org/{z}/{x}/{y}.png", attribution: "Streets" } };

    test("is drawn where its document places it, and asks Curio's server for none", async () => {
        const node = mount("", { map: { basemap: service, camera: { center: [-87.65, 41.85], zoom: 12 } } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["Basemap"]]);
        expect(mint).not.toHaveBeenCalled();
    });

    test("is refused in the grammar's words with no place in the world", async () => {
        const node = mount("", { map: { basemap: service } });
        await node.play();
        expect(node.lastOutput()).toMatchObject({
            code: "error", content: "Map 0: a basemap needs a layer, raster terrain or a camera center and zoom.",
        });
    });
});

describe("an image that cannot be drawn", () => {
    test("whose files the reader may not see leaves the map its other layers, and says why", async () => {
        mint.mockResolvedValue(NOT_READABLE);
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        expect(mapsMade.map(layersOf)).toEqual([["input_1"]]);
        expect(node.lastOutput()).toEqual({ code: "success", content: PRIVATE });
        expect(showToast.mock.calls).toEqual([[PRIVATE, "warning"]]);
    });

    test("whose files the reader may not see is the node's error when nothing else draws", async () => {
        mint.mockResolvedValue(NOT_READABLE);
        const node = mount(PHOTO, ALONE);
        await node.play();
        expect(node.lastOutput()).toEqual({ code: "error", content: PRIVATE });
        expect(showToast.mock.calls).toEqual([[PRIVATE, "error"]]);
        expect(mapsMade).toEqual([]);
        expect(handedOn).not.toHaveBeenCalled();
    });

    test("whose files the reader may not see leaves out the map of it alone, and draws the others", async () => {
        mint.mockImplementation(async (fileName: string) => (fileName === "photo" ? NOT_READABLE : mapTilesLink(fileName)));
        const node = mount(several(PHOTO, FROM_FILES), { map: [ALONE.map, { basemap: image("input_1", "Files") }] });
        await node.play();
        expect(mapsMade.map(layersOf)).toEqual([["Files"]]);
        expect(node.lastOutput()).toEqual({ code: "success", content: PRIVATE });
    });

    test("whose files the reader may not see leaves a plot of the document drawn", async () => {
        mint.mockResolvedValue(NOT_READABLE);
        const node = mount(several(PHOTO, FROM_WALKS), { ...ALONE, plot: { dataRef: "input_1", mark: "bar", axis: ["id"] } });
        await node.play();
        expect(mockPlotted).toEqual(["2 rows"]);
        expect(mapsMade).toEqual([]);
        expect(node.lastOutput()).toEqual({ code: "success", content: PRIVATE });
    });

    test("whose files the reader may not see is said once a run, not as each edit of a Map Editor node is drawn", async () => {
        mint.mockResolvedValue(NOT_READABLE);
        const draw = mapEditorFeeding();
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        await draw(node, { op: "remove", ids: [1] });
        expect((await viewRowsOf("map"))?.rows.count).toBe(1);
        expect(showToast.mock.calls).toEqual([[PRIVATE, "warning"]]);
    });

    test("for any other reason is the node's error, layers or not", async () => {
        mint.mockResolvedValue({ state: "refused", status: 422, code: "too-large", message: "it is over 100 GB" });
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        const said = "input_0 cannot be drawn: it is over 100 GB.";
        expect(node.lastOutput()).toEqual({ code: "error", content: said });
        expect(showToast.mock.calls).toEqual([[said, "error"]]);
        expect(mapsMade).toEqual([]);
        expect(handedOn).not.toHaveBeenCalled();
    });

    test.each([
        ["for a reason of its own", { state: "refused", status: 422, code: "too-large", message: "it is over 100 GB" },
            "input_0 cannot be drawn: it is over 100 GB."],
        ["whose files the reader may not see", NOT_READABLE, PRIVATE],
    ])("%s is said in a dashboard's tile, and stays there until the map draws", async (_why, refused, said) => {
        flowDashboard.on = true;
        flowEdges.current = [{ source: "photo", target: "map", sourceHandle: "out", targetHandle: "in" }];
        mint.mockResolvedValueOnce(refused);
        const node = mount(PHOTO, ALONE);
        await node.play();
        expect(notice()).toContain(said);
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(notice()).toBeNull();
    });

    test("once its link is due for another is said in the node, as a Map Editor node's edit is drawn", async () => {
        const draw = mapEditorFeeding();
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        jest.spyOn(Date, "now").mockReturnValue(Date.now() + HOURS_8);
        mint.mockResolvedValue({ state: "refused", status: 404, code: "not-found", message: "its output is gone" });
        const said = "input_0 cannot be drawn: its output is gone.";
        await draw(node, { op: "remove", ids: [1] }, () => expect(notice()).toContain(said));
        expect(showToast.mock.calls).toEqual([[said, "error"]]);
    });

    test("since only the browser holds it is refused before the server is asked", async () => {
        const node = mount({ dataType: "raster", data: { type: "FeatureCollection", features: [], grid: {} }, layerName: "heat" }, ALONE);
        await node.play();
        expect(node.lastOutput()).toEqual({
            code: "error",
            content: "input_0 cannot be drawn: it was made in the browser, so it has no file to draw as map tiles. "
                + 'Draw it as a layer: "layerRefs": [{"dataRef": "input_0"}].',
        });
        expect(mint).not.toHaveBeenCalled();
    });

    test("since nothing is connected is an input the node asks for", async () => {
        const node = mount("", ALONE);
        await node.play();
        expect(node.lastOutput()).toMatchObject({ code: "error", content: expect.stringContaining("0 rows arrived at this node") });
        expect(mint).not.toHaveBeenCalled();
    });
});

// The page asks for it to be made again once its tiles have drawn (useDashboardRun).
describe("a Python node's raster that an Autark node handed on, once the dataflow no longer has it", () => {
    /** An Autark node's output, which names the raster *artifact* of a Python node's tuple. */
    const naming = (artifact: string) => ({
        dataType: "dict", data: { dataType: "raster", data: "/store/depth.tif", artifact, part: 0, layerName: "input_0" },
    });
    const FLOOD = { path: "flood", dataType: "dict" };
    const DEPTH = { map: layers("input_0") };
    const WHY = "this dataflow no longer has it; the node that makes it has to run again";
    const refusedAs = (code: string) => {
        mint.mockResolvedValue({ state: "refused", status: 404, code, message: WHY });
        apiModule.fetchRaster.mockResolvedValue({ ok: false, status: 404, code, message: WHY });
    };

    beforeEach(() => {
        flowDashboard.on = true;
        flowEdges.current = [{ source: "flood", target: "map", sourceHandle: "out", targetHandle: "in" }];
        inputsByPath.current.flood = naming("depth");
    });

    afterEach(() => { apiModule.fetchRaster.mockReset(); });

    test.each([
        ["as map tiles", FLOOD, ALONE],
        ["as a layer", FLOOD, DEPTH],
        ["as a layer, with an input it draws nothing of", several(FLOOD, FROM_WALKS), DEPTH],
    ])("a dashboard's map that draws it alone, %s, says so in its tile, with no toast, and which output names it", async (_name, input, spec) => {
        refusedAs("gone");
        const node = mount(input, spec);
        await node.play();
        expect(node.lastOutput()).toMatchObject({ code: "error", gone: ["flood"] });
        expect(notice()).toContain(`input_0 cannot be drawn: ${WHY}`);
        expect(showToast).not.toHaveBeenCalled();
        expect(mapsMade).toEqual([]);
    });

    test.each([
        ["as map tiles", UNDER_WALKS, `input_0 cannot be drawn: ${WHY}.`],
        ["as a layer", { map: layers("input_0", "input_1") }, `drew 1 of 2 layers: input_0 cannot be drawn: ${WHY}`],
    ])(
        "a dashboard's map that draws it %s draws its other layers without it, and says which output names it",
        async (_name, spec, content) => {
            refusedAs("gone");
            const node = mount(several(FLOOD, FROM_WALKS), spec);
            await node.play();
            expect(mapsMade.map(layersOf)).toEqual([["input_1"]]);
            expect(node.lastOutput()).toEqual({ code: "success", content, gone: ["flood"] });
            expect(notice()).toBeNull();
            expect(showToast).not.toHaveBeenCalled();
        },
    );

    test("the map draws it once it is made again, and names no output then", async () => {
        refusedAs("gone");
        const node = mount(FLOOD, ALONE);
        await node.play();
        inputsByPath.current["flood-again"] = naming("depth-again");
        mint.mockImplementation(async (fileName: string) => mapTilesLink(fileName));
        node.feed({ path: "flood-again", dataType: "dict" });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(notice()).toBeNull();
        expect(mapsMade.map(addressOf)).toEqual([expect.stringContaining("t=depth-again.")]);
    });

    test.each([
        ["a dashboard has, and its page may not read", "closed", true],
        ["a dashboard's page does not find", "not-found", true],
        ["a canvas no longer has", "gone", false],
    ])("guard: one that %s is said in a toast too, and the map names no output", async (_name, code, onADashboard) => {
        flowDashboard.on = onADashboard;
        refusedAs(code);
        for (const spec of [ALONE, DEPTH]) {
            showToast.mockClear();
            const node = mount(FLOOD, spec);
            await node.play();
            expect(node.lastOutput()).toMatchObject({ code: "error", content: expect.stringContaining(WHY) });
            expect(node.lastOutput()).not.toHaveProperty("gone");
            expect(showToast).toHaveBeenCalledTimes(1);
            node.unmount();
        }
    });
});

describe("while the server prepares an image", () => {
    test("the node runs until it can draw it, however long that takes", async () => {
        jest.useFakeTimers({ doNotFake: ["queueMicrotask", "nextTick"] });
        mint.mockResolvedValue({ state: "preparing" });
        const node = mount(PHOTO, ALONE);
        const { ended } = await node.begin();
        await wait(299_000);
        // It says that it only waits, so an input that lands now is drawn at once (UniversalNode).
        const waiting = { code: "exec", content: "", waits: true };
        expect(node.outputs()).toEqual([waiting]);
        expect(mapsMade).toEqual([]);
        mint.mockResolvedValue(mapTilesLink("photo"));
        await wait(5_000);
        await until(ended);
        expect(node.outputs()).toEqual([waiting, { code: "exec", content: "" }, DREW]);
        expect(mapsMade.map(layersOf)).toEqual([["Photo"]]);
    });

    test("a dashboard's tile says it computes, then shows the map alone", async () => {
        flowDashboard.on = true;
        const server = heldAnswer();
        const node = mount(PHOTO, ALONE);
        const { ended } = await node.begin();
        await waitFor(() => expect(mint).toHaveBeenCalledTimes(1));
        expect(notice()).toContain("Computing...");
        await server.give(mapTilesLink("photo"));
        await until(ended);
        expect(node.lastOutput()).toEqual(DREW);
        expect(notice()).toBeNull();
        expect(document.querySelectorAll("canvas").length).toBeGreaterThan(0);
    });

    test("a stop ends the node's wait, and what it says stays", async () => {
        const server = heldAnswer();
        const node = mount(PHOTO, ALONE);
        const { ended } = await node.begin();
        await waitFor(() => expect(mint).toHaveBeenCalledTimes(1));
        const stopped = { code: "error", content: "Stopped before this node finished, so its result was not kept." };
        await node.show(stopped);
        expect(server.signal().aborted).toBe(true);
        await server.give(mapTilesLink("photo"));
        await until(ended);
        expect(node.lastOutput()).toEqual(stopped);
        expect(mapsMade).toEqual([]);
        expect(handedOn).not.toHaveBeenCalled();
        // The drawer lists it as a run that failed.
        expect(mockListRun.mock.calls.map((listed) => listed[5])).toEqual([["ERROR"]]);
    });

    test("a stop once the node has the link leaves the drawing to its end, as any map's", async () => {
        let walks: (value: unknown) => void = () => undefined;
        apiModule.fetchData.mockImplementationOnce(() => new Promise((resolve) => { walks = resolve; }));
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        const { ended } = await node.begin();
        await waitFor(() => expect(apiModule.fetchData).toHaveBeenCalledTimes(1));
        await node.show({ code: "error", content: "Stopped before this node finished, so its result was not kept." });
        await act(async () => { walks(WALKS); });
        await until(ended);
        expect(mapsMade.map(layersOf)).toEqual([["Photo", "input_1"]]);
    });

    test("a node that leaves the page asks no more", async () => {
        const server = heldAnswer();
        const node = mount(PHOTO, ALONE);
        const { ended } = await node.begin();
        await waitFor(() => expect(mint).toHaveBeenCalledTimes(1));
        node.unmount();
        expect(server.signal().aborted).toBe(true);
        await server.give({ state: "preparing" });
        await until(ended);
        expect(mint).toHaveBeenCalledTimes(1);
        expect(mapsMade).toEqual([]);
    });

    test("a newer run of the node takes its place", async () => {
        const server = heldAnswer();
        const node = mount(PHOTO, ALONE);
        const { ended } = await node.begin();
        await waitFor(() => expect(mint).toHaveBeenCalledTimes(1));
        const first = server.signal();
        mint.mockImplementation(async (fileName: string) => mapTilesLink(fileName));
        await node.queueInOneTick({ map: { basemap: image("input_0", "Again") } });
        await until(ended);
        expect(first.aborted).toBe(true);
        expect(mapsMade.map(layersOf)).toEqual([["Again"]]);
        expect(node.lastOutput()).toEqual(DREW);
        // The drawer lists both, neither as a run that failed.
        expect(mockListRun.mock.calls.map((listed) => listed[5])).toEqual([["RASTER"], ["RASTER"]]);
    });

    test("a new input is drawn in its place, and the last one's image is asked for no more", async () => {
        const server = heldAnswer();
        const node = mount(PHOTO, ALONE);
        const { ended } = await node.begin();
        await waitFor(() => expect(mint).toHaveBeenCalledTimes(1));
        const last = server.signal();
        node.feed({ path: "photo-later", dataType: "raster" });
        mint.mockImplementation(async (fileName: string) => mapTilesLink(fileName));
        // What UniversalNode sends the node as the input lands.
        await node.queueInOneTick(ALONE);
        await until(ended);
        expect(last.aborted).toBe(true);
        expect(asked()).toEqual([["photo", null], ["photo-later", null]]);
        expect(mapsMade.map(addressOf)).toEqual([expect.stringContaining("photo-later")]);
        expect(node.lastOutput()).toEqual(DREW);
    });
});

describe("what the node hands on", () => {
    test.each([
        ["one input", PHOTO, ALONE],
        ["several", several(PHOTO, FROM_WALKS), UNDER_WALKS],
    ])("is its input as it came when it only draws, of %s", async (_name, input, spec) => {
        await mount(input, spec).play();
        expect(handedOn.mock.calls).toEqual([["map", input]]);
    });

    test("is what it computes and its input's tables, one it draws only as map tiles too, as without its basemap", async () => {
        const spec = {
            compute: [{ type: "clusters", dataRef: "input_1", outputColumnName: "block", outputTableName: "blocks" }],
            map: layers("blocks"),
        };
        const handed: unknown[] = [];
        const drawn: unknown[] = [];
        for (const written of [spec, { ...spec, map: { ...spec.map, basemap: image() } }]) {
            handedOn.mockClear();
            const node = mount(several(FROM_FILES, FROM_WALKS), written);
            await node.play();
            expect(node.lastOutput()).toEqual(DREW);
            handed.push([...handedOn.mock.calls]);
            drawn.push(layersOf(mapsMade[mapsMade.length - 1]));
            node.unmount();
        }
        expect(drawn).toEqual([["blocks"], ["Photo", "blocks"]]);
        expect(JSON.stringify(handed[1])).toContain("north.tif");
        expect(handed[1]).toEqual(handed[0]);
    });
});

describe("a pick on a map that draws map tiles", () => {
    /** Say, as autk-map does after a pick, that its layer of id *layerId* now has *selection* picked, and let the node read it. */
    const pick = (layerId: string, selection: number[]) => act(async () => {
        mapsMade[0].events.emit(MapEvent.CLICK, { layerId, selection });
        await new Promise((resolve) => setTimeout(resolve, 0));
    });
    /** The table and the rows of each select the node sent. */
    const sent = (node: ReturnType<typeof mount>) =>
        node.interactions.mock.calls.map(([{ autk_selection: select }]) => [select.layerRef, select.data]);

    test.each([
        ["under a layer", several(PHOTO, FROM_WALKS), UNDER_WALKS],
        ["with no layer over them", PHOTO, ALONE],
    ])("names the tiles when it is on them, %s, and no table: their numbers are no rows", async (_name, input, spec) => {
        const node = mount(input, spec);
        await node.play();
        await pick("Photo", [0, 1]);
        // The map's menu takes picking off the tiles again.
        await pick("Photo", []);
        expect(sent(node)).toEqual([[undefined, [{ tile_id: "15/0/0" }, { tile_id: "15/1/0" }]], [undefined, []]]);
    });

    test("is of its layer's table, and so is its end once the map's menu gives picking to another layer", async () => {
        const node = mount(several(PHOTO, FROM_WALKS, FROM_FILES), { map: { basemap: image(), ...layers("input_1", "input_2") } });
        await node.play();
        await pick("input_2", [0]);
        mapsMade[0].updateRenderInfo("input_1", { isClick: true });
        await pick("input_2", []);
        expect(sent(node)).toEqual([["input_2", [0]], ["input_2", []]]);
    });
});

describe("an agent's picture of the map", () => {
    /** Each read of a canvas, which gives no picture here: jsdom draws none. */
    let read: jest.SpyInstance;

    beforeEach(() => {
        read = jest.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((give) => give(null));
        jest.spyOn(console, "warn").mockImplementation(() => undefined);
    });

    test("is taken once the tiles in its view have come", async () => {
        await mount(PHOTO, ALONE).play();
        const stats = { selectedTiles: 4, readyTiles: 1, missingTiles: 0, idle: false };
        jest.spyOn(mapsMade[0], "getTileStats").mockReturnValue(stats);
        const picture = pictureOfTheMountedView("map", null);
        await new Promise((resolve) => setTimeout(resolve, 300));
        expect(read).not.toHaveBeenCalled();
        Object.assign(stats, { readyTiles: 4, idle: true });
        expect(await picture).toEqual({ declined: "draw-failed" });
        expect(read).toHaveBeenCalled();
    });

    test("is of no map the node let go to draw again, whichever of the two waits", async () => {
        const node = mount(PHOTO, ALONE);
        await node.play();
        // No tile comes in jsdom.
        const waiting = pictureOfTheMountedView("map", null);
        const server = heldAnswer();
        const { ended } = await node.begin();
        expect(await waiting).toEqual({ declined: "not-drawn" });
        expect(await pictureOfTheMountedView("map", null)).toEqual({ declined: "not-drawn" });
        await server.give(mapTilesLink("photo"));
        await until(ended);
    });
});

describe("the link to an image", () => {
    /** Every line written to the console. */
    const lines: unknown[][] = [];

    beforeEach(() => {
        lines.length = 0;
        for (const level of ["log", "info", "warn", "error", "debug"] as const) {
            jest.spyOn(console, level).mockImplementation((...line: unknown[]) => { lines.push(line); });
        }
    });

    /** All that a person, an agent and the page's own reads have of *node*. */
    const allOf = async (node: ReturnType<typeof mount>) => JSON.stringify([
        node.outputs(), node.written(), node.interactions.mock.calls, handedOn.mock.calls, showToast.mock.calls, mockListRun.mock.calls,
        lines, await viewRowsOf("map"), await read("mapState"), read("mapDrawing"), read("mapViews"), document.body.innerHTML,
    ]);

    test("is in the map and nowhere else", async () => {
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        const all = await allOf(node);
        expect(all).toContain('"title":"Photo"');
        expect(all).not.toMatch(/map-tiles|t=photo/);
        expect(addressOf(mapsMade[0])).toContain("t=photo.");
    });

    test("is in no word of a run that fails with it", async () => {
        jest.spyOn(AutkMap.prototype, "loadTiles").mockImplementation((_id: string, { source }: any) => {
            throw new Error(`No tile at ${source.urlTemplate}`);
        });
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        const said = 'Map 0: autk-map did not load the basemap "Photo": No tile at (map tiles)';
        expect(node.lastOutput()).toMatchObject({ code: "error", content: said });
        expect(lines.flat().join(" ")).toContain(said);
        expect(await allOf(node)).not.toMatch(/\/map-tiles|t=photo/);
    });

    test("is said as it is by a run that fails with it when it is a tile service's, which is public", async () => {
        const { urlTemplate } = tileServiceLink();
        mint.mockResolvedValue(tileServiceLink());
        jest.spyOn(AutkMap.prototype, "loadTiles").mockImplementation((_id: string, { source }: any) => {
            throw new Error(`No tile at ${source.urlTemplate}`);
        });
        const node = mount(FROM_COUNTY, ALONE);
        await node.play();
        expect(node.lastOutput()).toMatchObject({
            code: "error", content: `Map 0: autk-map did not load the basemap "Photo": No tile at ${urlTemplate}`,
        });
    });

    test("is renewed while the node shows the image, and no more once it is drawn again or gone", async () => {
        jest.useFakeTimers({ doNotFake: ["queueMicrotask", "nextTick"] });
        const node = mount(PHOTO, ALONE);
        for (let run = 0; run < 2; run += 1) {
            const { ended } = await node.begin();
            await wait(1_000);
            await until(ended);
        }
        expect(node.lastOutput()).toEqual(DREW);
        const [, drawn] = mapsMade;
        const before = addressOf(drawn);
        mint.mockClear();
        await wait(HOURS_8);
        expect(mint).toHaveBeenCalledTimes(1);
        expect(addressOf(drawn)).not.toBe(before);
        node.unmount();
        await wait(3 * HOURS_8);
        expect(mint).toHaveBeenCalledTimes(1);
    });

    test("is held as a Map Editor node's edits are drawn again, with what was set on the image", async () => {
        const draw = mapEditorFeeding();
        const node = mount(several(PHOTO, FROM_WALKS), UNDER_WALKS);
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        const [first] = mapsMade;
        const address = addressOf(first);
        first.updateRenderInfo("Photo", { isSkip: true });

        await draw(node, { op: "remove", ids: [1] });
        const [, again] = mapsMade;
        await waitFor(() => expect(layersOf(again)).toEqual(["Photo (hidden)", "input_1"]));
        expect(addressOf(again)).toBe(address);
        expect(asked()).toEqual([["photo", null]]);
        expect((await viewRowsOf("map"))?.rows.count).toBe(1);
    });
});
