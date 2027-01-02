/**
 * An Autark node whose document only draws its input draws it without autk-db
 * (adapters/node/autkDrawnDirectly), mounted and run as the canvas runs it: it
 * makes no database and waits for no place of the page's, and what people do
 * with its map is as it was. A pick names its row, a linked chart lights it,
 * the map opens where its camera looks, a Map Editor node's edit is drawn, and
 * the node hands its input on as it came. A document autk-db changes a layer
 * of has its database, and a layer too large for that is said to be.
 *
 * The grammar and its maps are the builds the app bundles
 * (_support/autkMapWithoutGpu), so each map read here is the one autk-map made
 * of the layers the run handed it. The rule alone is autkDrawnDirectly.test.ts.
 */
jest.mock("../../../providers/FlowProvider", () => require("../../_support/autkNodeMocks").flowProviderModule);
jest.mock("../../../providers/ToastProvider", () => require("../../_support/autkNodeMocks").toastProviderModule);
jest.mock("../../../services/api", () => require("../../_support/autkNodeMocks").apiModule);
jest.mock("../../../JavaScriptInterpreter", () => ({ JavaScriptInterpreter: class {} }));
jest.mock("@urban-toolkit/autk-grammar", () => require("../../_support/autkComputeStandIns").grammarBuild(), { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => require("../../_support/autkComputeStandIns").autkComputeModule, { virtual: true });
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });
jest.mock("@urban-toolkit/autk-map", () => require("../../_support/autkMapWithoutGpu").autkMapWithoutGpu(), { virtual: true });
// The rows each plot of a document drew, by their ids.
const mockPlotted: unknown[][] = [];
jest.mock("@urban-toolkit/autk-plot", () => ({
    ...require("../../_support/autkComputeStandIns").autkPlotModule,
    AutkPlot: class {
        events = { on: () => undefined, off: () => undefined };
        constructor(_element: HTMLElement, { collection }: any) { mockPlotted.push(collection.features.map((feature: any) => feature.properties.id)); }
        setSelection() { }
        destroy() { }
    },
}), { virtual: true });
// Each database the page made, by the tables loaded into it, and what every load fails with, when a test says so.
const mockMade: string[][] = [];
const mockLoads: { failWith: string | null } = { failWith: null };
jest.mock("@urban-toolkit/autk-db", () => {
    const { autkDbOfMaps } = require("../../_support/autkDbOfMaps");
    class AutkDb extends autkDbOfMaps.AutkDb {
        private loaded: string[] = [];
        constructor() {
            super();
            mockMade.push(this.loaded);
        }
        async loadGeojson(source: any): Promise<void> {
            if (mockLoads.failWith) throw new Error(mockLoads.failWith);
            this.loaded.push(source.outputTableName);
            await super.loadGeojson(source);
        }
    }
    return { ...autkDbOfMaps, AutkDb };
}, { virtual: true });

import { act, waitFor } from "@testing-library/react";
import { MapEvent } from "@urban-toolkit/autk-map";
import { closeAutkDb, newAutkDb } from "../../../adapters/node/autkDbClose";
import { editFeaturesCode, type FeatureEdit } from "../../../utils/editFeatures/editFeatures";
import { nodeInputFromSlots } from "../../../utils/inputSlots";
import { inWorkspace } from "../../_support/autkDbOfMaps";
import { layersOf, layOutCanvases, mapsMade } from "../../_support/autkMapWithoutGpu";
import { flowEdges, flowNodes, inputsByPath, resetAutkNodeMocks, showToast } from "../../_support/autkNodeMocks";
import { mountAutkNode, stubWebGpu, unstubWebGpu } from "../../_support/autkNode";

const line = (id: number) => ({ type: "LineString", coordinates: [[-87.66, 41.84 + id / 1000], [-87.64, 41.84 + id / 1000]] });
const area = (id: number) => {
    const [south, north] = [41.84 + id / 100, 41.845 + id / 100];
    return { type: "Polygon", coordinates: [[[-87.67, south], [-87.63, south], [-87.63, north], [-87.67, north], [-87.67, south]]] };
};
const row = (id: number, geometry: object | null) => ({ type: "Feature", geometry, properties: { id, name: `street ${id}` } });
const collection = (...features: object[]) => ({ type: "FeatureCollection", features });
const table = (data: object) => ({ dataType: "geodataframe", data });
/** Five streets, two of them with no shape: a map draws rows 1, 2 and 4, in that order. */
const STREETS = [row(0, null), row(1, line(1)), row(2, line(2)), row(3, null), row(4, line(4))];
/** Rows in Illinois's plane system, which autk-core does not know. */
const IN_ILLINOIS = { ...collection(row(0, line(0)), row(1, line(1))), crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::26971" } } };

const FROM_STREETS = { path: "streets", dataType: "geodataframe" };
const FROM_LOTS = { path: "lots", dataType: "geodataframe" };
const FROM_STATE = { path: "state", dataType: "geodataframe" };
const LOTS_AND_LINES = { dataType: "outputs", data: [FROM_LOTS, { path: "lines", dataType: "geodataframe" }] };
const layers = (...tables: string[]) => ({ layerRefs: tables.map((dataRef) => ({ dataRef })) });
const PICKED = { map: { layerRefs: [{ dataRef: "input_0", isPick: true }] } };
/** What the node says once it drew all its document asks for. */
const DREW = { code: "success", content: "" };

const handedOn = jest.fn();
/** The node holding *spec*, fed *input*, with *data* beside them, and its run. */
function mount(input: unknown, spec: object, data: object = {}) {
    const node = mountAutkNode("map", undefined, { input, code: JSON.stringify(spec), data: { outputCallback: handedOn, ...data } });
    return { ...node, play: () => node.run(spec) };
}
/** What the page reads of the node's map: the rows it lights, by their table. */
const mapState = () => (window as any).__curio_mapState("map");
const settled = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
/** Say, as autk-map does after a pick, that the drawn rows at *selection* are now picked on the node's first map. */
const pick = async (selection: number[]) => {
    act(() => { mapsMade[0].events.emit(MapEvent.CLICK, { layerId: "input_0", selection }); });
    await settled();
};

beforeEach(() => {
    resetAutkNodeMocks();
    handedOn.mockClear();
    inputsByPath.current = {
        streets: table(collection(...STREETS)),
        lots: table(collection(row(0, area(0)), row(1, area(1)))),
        lines: table(collection(row(0, line(0)), row(1, line(1)))),
        state: table(IN_ILLINOIS),
    };
    mapsMade.length = 0;
    mockPlotted.length = 0;
    mockMade.length = 0;
    mockLoads.failWith = null;
    layOutCanvases();
    stubWebGpu();
});

afterEach(unstubWebGpu);

describe("a document that only draws its input", () => {
    const point = (id: number) => ({ type: "Point", coordinates: [-87.65, 41.84 + id / 1000] });
    test.each([
        ["polylines", line], ["roads", line],
        ["points", point],
        ["polygons", area], ["parks", area],
        ["buildings", area],
    ])("draws its %s, and makes no database", async (type, shape) => {
        const features = [0, 1].map((id) => ({ ...row(id, shape(id)), properties: { id, height: 12 } }));
        inputsByPath.current.tables = { dataType: "list", data: [{ name: "layer", type, geojson: collection(...features) }] };
        const node = mount({ path: "tables", dataType: "list" }, { map: layers("layer") });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade.map(layersOf)).toEqual([["layer"]]);
        const [{ layerInfo, components }] = mapsMade[0].layerManager.layers;
        expect([layerInfo.typeLayer, components.length]).toEqual([type, 2]);
        expect(mockMade).toEqual([]);
    });

    test("draws while every place for a database is taken", async () => {
        const four = await Promise.all([0, 1, 2, 3].map(() => newAutkDb()));
        try {
            const node = mount(FROM_STREETS, PICKED);
            await node.play();
            expect(node.lastOutput()).toEqual(DREW);
            expect(mockMade).toHaveLength(4);
        } finally {
            four.forEach((db) => closeAutkDb(db));
        }
    });

    test("shows that it runs before it draws an input it has read again", async () => {
        const node = mount(FROM_STREETS, PICKED);
        await node.play();
        const { ended } = await node.start(PICKED);
        expect([node.lastOutput().code, mapsMade.length]).toEqual(["exec", 1]);
        await act(async () => { await ended; });
        expect([node.lastOutput(), mapsMade.length]).toEqual([DREW, 2]);
    });

    test("makes no map, and says nothing, once its node has left the page", async () => {
        const node = mount(FROM_STREETS, PICKED);
        await node.play();
        const { ended } = await node.start(PICKED);
        node.unmount();
        await act(async () => { await ended; });
        expect([node.lastOutput().code, mapsMade.length]).toEqual(["exec", 1]);
        expect(showToast).not.toHaveBeenCalled();
    });

    test("tells the nodes linked to it the rows picked on its map, by a column where the layer names one", async () => {
        /** The table and the rows of each select a node of *spec* sends as the rows at *selections* are picked, one after the other. */
        const sent = async (spec: object, ...selections: number[][]) => {
            mapsMade.length = 0;
            const node = mount(FROM_STREETS, spec);
            await node.play();
            for (const selection of selections) await pick(selection);
            const told = node.interactions.mock.calls.map(([{ autk_selection: select }]) => [select.layerRef, select.data]);
            node.unmount();
            return told;
        };
        expect(await sent(PICKED, [1], [])).toEqual([["input_0", [2]], ["input_0", []]]);
        const byName = { map: { layerRefs: [{ dataRef: "input_0", isPick: true, selectFields: ["name"] }] } };
        expect(await sent(byName, [1, 2])).toEqual([["input_0", [{ name: "street 2" }, { name: "street 4" }]]]);
        expect(mockMade).toEqual([]);
    });

    test("lights on its map the rows a linked chart selects, and lets them go", async () => {
        const node = mount(FROM_STREETS, PICKED);
        await node.play();
        const chart = (data: number[]) => [{ nodeId: "chart", details: { pick: { type: "POINT", data, priority: 1 } }, priority: 1 }];
        await node.receive(chart([1, 4]));
        expect(await mapState()).toMatchObject({ input_0: { lit: [{ id: 1 }, { id: 4 }], positions: [0, 2] } });
        await node.receive([]);
        expect(await mapState()).toMatchObject({ input_0: { lit: [] } });
    });

    test("opens its map where the camera's center is", async () => {
        const node = mount(FROM_STREETS, { map: { ...PICKED.map, camera: { center: [-87.65, 41.842], zoom: 15 } } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        const { layerManager, camera } = mapsMade[0];
        const looksAt = camera.getLookAt().slice(0, 2).map((value: number, axis: number) => value + layerManager.origin[axis]);
        expect(looksAt).toEqual(inWorkspace(-87.65, 41.842).map((value) => expect.closeTo(value, 0)));
        expect(mockMade).toEqual([]);
    });

    test("opens its map's lens at a box in degrees, and at the extent of a table", async () => {
        const inLens = { map: { layerRefs: [{ dataRef: "input_0", isLens: true }] } };
        const at = (lens: object) => ({ map: { ...inLens.map, lens } });
        // The box around the three streets with a shape.
        const [west, south, east, north] = [-87.66, 41.841, -87.64, 41.844];
        const node = mount(FROM_STREETS, at({ bbox: [west, south, east, north] }));
        await node.play();
        await node.run(at({ dataRef: "input_0" }));
        expect(node.lastOutput()).toEqual(DREW);
        const box = [...inWorkspace(west, south), ...inWorkspace(east, north)].map((edge) => expect.closeTo(edge, 1));
        expect(mapsMade.map(({ lens }) => lens)).toEqual([box, box]);
        expect(mapsMade[1].layerManager.layers[0].layerRenderInfo.isLens).toBe(true);
        expect(mockMade).toEqual([]);
    });

    test("draws all of its layers with a lens that starts at a region wired before them, and larger than they are", async () => {
        const [west, south, east, north] = [-87.7, 41.83, -87.6, 41.848];
        const region = { type: "Polygon", coordinates: [[[west, south], [east, south], [east, north], [west, north], [west, south]]] };
        inputsByPath.current.region = table(collection(row(0, region)));
        const node = mount({ dataType: "outputs", data: [{ path: "region", dataType: "geodataframe" }, FROM_LOTS] },
            { map: { lens: { dataRef: "input_0" }, layerRefs: [{ dataRef: "input_1" }, { dataRef: "input_1", title: "in the lens", isLens: true }] } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mapsMade[0].layerManager.layers.map(({ components }: any) => components.length)).toEqual([2, 2]);
        expect(mapsMade[0].lens).toEqual([...inWorkspace(west, south), ...inWorkspace(east, north)].map((edge) => expect.closeTo(edge, 1)));
        expect(mockMade).toEqual([]);
    });

    test("plots its rows in their order", async () => {
        const node = mount(FROM_LOTS, {
            plot: { dataRef: "input_0", mark: "bar", axis: ["id", "@transform"], transform: { preset: "binning-1d", options: { bins: 2 } } },
        });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mockPlotted).toEqual([[0, 1]]);
        expect(mockMade).toEqual([]);
    });

    test("draws again as a Map Editor node above it edits its input", async () => {
        const canvas = (edits: FeatureEdit[]) => [
            { id: "edits", type: "curio.builtin/edit-features", data: { input: FROM_STREETS, code: editFeaturesCode({ key: "id", layer: "input_0", edits }) } },
            { id: "map", type: "curio.builtin/autk-grammar", data: {} },
        ];
        flowNodes.current = canvas([]);
        flowEdges.current = [{ source: "edits", target: "map", sourceHandle: "out", targetHandle: "in" }];
        const node = mount(FROM_STREETS, PICKED);
        await node.play();
        flowNodes.current = canvas([{ op: "remove", ids: [2] }]);
        node.rerender();
        await waitFor(() => expect(mapsMade).toHaveLength(2));
        await waitFor(() => expect(mapsMade[1].layerManager.layers).toHaveLength(1));
        // The rest of the drawing: it is no run, so nothing says when it ends.
        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
        expect(mapsMade[1].layerManager.layers[0].components).toHaveLength(2);
        expect(mockMade).toEqual([]);
    });

    test("hands its input on as it came", async () => {
        await mount(FROM_STREETS, PICKED).play();
        expect(handedOn.mock.calls).toEqual([["map", FROM_STREETS]]);
    });
});

describe("a map that draws marks of its streets", () => {
    const piece = (id: number, loud: number, quiet: number) => ({ type: "Feature", geometry: line(id), properties: { id, name: `street ${id}`, loud, quiet } });
    const FROM_PIECES = { path: "pieces", dataType: "geodataframe" };
    const across = (title: string, alignment: string, height: string, more: object = {}) =>
        ({ title, dataRef: "input_0", isPick: true, mark: { orientation: "perpendicular", alignment, height }, ...more });
    /** A bristle at each side of a street. Street 0 has nothing quiet, and street 2 nothing loud, so each layer draws two of the three. */
    const [LOUD, QUIET] = [across("Loud", "left", "loud"), across("Quiet", "right", "quiet", { selectFields: ["name"] })];
    const marksDrawn = () => mapsMade[mapsMade.length - 1].layerManager.layers.map((layer: any) => [layer.layerInfo.id, layer.components.length]);
    /** Say, as autk-map does after a click, that the marks at *selection* of the layer *layerId* are now picked on the node's last map. */
    const click = async (layerId: string, selection: number[]) => {
        act(() => { mapsMade[mapsMade.length - 1].events.emit(MapEvent.CLICK, { layerId, selection }); });
        await settled();
    };
    const told = (node: ReturnType<typeof mount>) =>
        node.interactions.mock.calls.map(([{ autk_selection: select }]) => [select.layerRef, select.data]);
    const chart = (data: number[]) => [{ nodeId: "chart", details: { pick: { type: "POINT", data, priority: 1 } }, priority: 1 }];

    beforeEach(() => {
        inputsByPath.current.pieces = table(collection(piece(0, 4, 0), piece(1, 2, 3), piece(2, 0, 5)));
    });

    test("draws them with no database, and a click on one tells the linked nodes the key columns of its row", async () => {
        const node = mount(FROM_PIECES, { map: { layerRefs: [LOUD, QUIET] } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(marksDrawn()).toEqual([["Loud", 2], ["Quiet", 2]]);
        expect(mockMade).toEqual([]);
        // Its second mark is street 2's, the third row.
        await click("Quiet", [1]);
        expect(told(node)).toEqual([["input_0", [{ name: "street 2" }]]]);
    });

    test("draws every kind of mark there is", async () => {
        // fixtures/autk-every-key.json holds the map, which writes every key of a mark between its layers.
        const { views } = require("../../fixtures/autk-every-key.json") as { views: Array<{ name: string; document: any }> };
        const { document } = views.find(({ name }) => name.startsWith("a map of marks along streets"))!;
        const { workspace: _east, basemap: _tiles, ...map } = document.map;
        const street = (x: number, rank: number, kind: string) =>
            ({ type: "Feature", geometry: { type: "LineString", coordinates: [[x, 41.88], [x + 0.001, 41.881]] }, properties: { x, rank, kind } });
        const corner = (x: number, calls: number, labels: number) =>
            ({ type: "Feature", geometry: { type: "Point", coordinates: [x, 41.88] }, properties: { corner_id: `c${calls}`, calls, labels } });
        inputsByPath.current.tables = { dataType: "list", data: [
            { name: "lines", type: "polylines", geojson: collection(street(-87.5, 0, "a"), street(-87.49, 1, "b"), street(-87.48, 2, "a")) },
            { name: "corners", type: "points", geojson: collection(corner(-87.5, 3, 1), corner(-87.49, 0, 4)) },
        ] };
        const node = mount({ path: "tables", dataType: "list" }, { map });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        // A row whose value is 0 has no line, bristle or bar. A ring has a part for each column above 0, and a dot is drawn for each value.
        expect(Object.fromEntries(marksDrawn())).toEqual({
            Streets: 3, "Lines at a side": 2, Bristles: 2, Bars: 2, Dashes: 3, Waves: 3, Grid: 3, "Lines of values": 3, "Dots of values": 6, Circles: 2, Rings: 3,
        });
        expect(mockMade).toEqual([]);
    });

    test("lights the marks of a selected row in every layer of them, where the one that takes the clicks has none of it too", async () => {
        const node = mount(FROM_PIECES, { map: { layerRefs: [LOUD, QUIET] } });
        await node.play();
        await node.receive(chart([0]));
        expect(await mapState()).toMatchObject({ Loud: { lit: [{ id: 0 }], pick: false }, Quiet: { lit: [], pick: true } });
        await node.receive(chart([1, 2]));
        expect(await mapState()).toMatchObject({ Loud: { lit: [{ id: 1 }] }, Quiet: { lit: [{ id: 1 }, { id: 2 }] } });
        await node.receive([]);
        expect(await mapState()).toMatchObject({ Loud: { lit: [] }, Quiet: { lit: [] } });
    });

    test("tells a row once for two marks of it, and lights both", async () => {
        const corner = (id: number, loud: number, quiet: number) => ({ ...piece(id, loud, quiet), geometry: { type: "Point", coordinates: [-87.65 + id / 1000, 41.84] } });
        inputsByPath.current.pieces = table(collection(corner(0, 0, 3), corner(1, 2, 4)));
        // A ring has a part for each column of a row: one at the first corner, two at the second.
        const ring = { title: "Rings", dataRef: "input_0", isPick: true, mark: { chart: { type: "ring", columns: ["loud", "quiet"] } } };
        const node = mount(FROM_PIECES, { map: { layerRefs: [ring] } });
        await node.play();
        expect(marksDrawn()).toEqual([["Rings", 3]]);
        await click("Rings", [1, 2]);
        expect(told(node)).toEqual([["input_0", [1]]]);
        await node.receive(chart([1]));
        expect(await mapState()).toMatchObject({ Rings: { positions: [1, 2], lit: [{ id: 1, column: "loud" }, { id: 1, column: "quiet" }] } });
    });

    test("counts no layer whose mark names no column, and says so of a map that draws no mark", async () => {
        const unnamed = [across("Unnamed", "left", ""), across("A column of its own", "right", "", { mark: { width: { column: "", range: [0, 4] } } })];
        const node = mount(FROM_PIECES, { map: { layerRefs: [...unnamed, QUIET] } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(marksDrawn()).toEqual([["Quiet", 2]]);
        await node.run({ map: { layerRefs: unnamed } });
        const said = "The map draws no mark: a column or a size is missing, or every value of the column is 0.";
        expect(node.lastOutput()).toEqual({ code: "success", content: said });
    });

    test("lists the columns of its rows when a mark names none of them, and not the row Curio tags them with", async () => {
        const node = mount(FROM_PIECES, { map: { layerRefs: [across("Loud", "left", "lowd")] } });
        await node.play();
        const said = 'Layer "Loud": No row has a number in "lowd". The first row has: id, name, loud, quiet.';
        expect(node.lastOutput()).toMatchObject({ code: "error", content: said });
    });

    test("draws marks of a table the document loads itself, and a click on one tells the row of that table", async () => {
        inputsByPath.current.own = { dataType: "list", data: [{ name: "pieces", type: "polylines", geojson: (inputsByPath.current.pieces as any).data }] };
        const interpretCode = jest.fn((_written, _code, _input, _types, cb) => cb({ stdout: [], stderr: "", output: { path: "own", dataType: "list" } }));
        const spec = {
            data: [{ type: "geojson", outputTableName: "pieces", geojsonFileUrl: "pieces.geojson" }],
            map: { layerRefs: [{ ...LOUD, dataRef: "pieces" }, { ...QUIET, dataRef: "pieces", selectFields: [] }] },
        };
        const node = mount(undefined, spec, { jsInterpreter: { interpretCode } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(marksDrawn()).toEqual([["Loud", 2], ["Quiet", 2]]);
        await click("Quiet", [1]);
        expect(told(node)).toEqual([["pieces", [2]]]);
    });

    test("draws every piece of street whole beside a city smaller than the streets, and with no database", async () => {
        const [west, south, east, north] = [-87.652, 41.8405, -87.648, 41.8415];
        const surface = { type: "Polygon", coordinates: [[[west, south], [east, south], [east, north], [west, north], [west, south]]] };
        const road = { type: "LineString", coordinates: [[west, 41.841], [east, 41.841]] };
        inputsByPath.current.town = { dataType: "list", data: [
            { name: "town_surface", type: "surface", geojson: collection(row(0, surface)) },
            { name: "town_roads", type: "roads", geojson: collection(row(0, road)) },
        ] };
        const node = mount({ dataType: "outputs", data: [FROM_PIECES, { path: "town", dataType: "list" }] },
            { map: { layerRefs: [{ dataRef: "town_surface" }, { dataRef: "town_roads" }, LOUD, QUIET] } });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(marksDrawn()).toEqual([["town_surface", 1], ["town_roads", 1], ["Loud", 2], ["Quiet", 2]]);
        expect(mockMade).toEqual([]);
    });
});

describe("a map that asks an input for a city's layers", () => {
    const FROM_CITY = { path: "city", dataType: "list" };
    const SURFACE = area(0);
    const PARK = { type: "Polygon", coordinates: [[[-87.66, 41.841], [-87.65, 41.841], [-87.65, 41.842], [-87.66, 41.842], [-87.66, 41.841]]] };
    /** A city of layers, each of one row, or of none. */
    const cityOf = (...tables: Array<[name: string, type: string, geometry: object | null]>) => ({
        dataType: "list", data: tables.map(([name, type, geometry]) => ({ name, type, geojson: collection(...(geometry ? [row(0, geometry)] : [])) })),
    });
    const asks = (input: string, ...kinds: string[]) => kinds.map((kind) => ({ dataRef: `${input}:*${kind}` }));
    /** The streets over the layers of a city that may not be there, as the chips of such a document write it. */
    const over = (layerRefs: object[]) => ({ map: { layerRefs: [...layerRefs, { dataRef: "input_0", title: "Streets", mark: { width: 4 } }] } });
    const ASKS = over(asks("input_1?", "surface", "parks", "water", "roads"));
    const drawnOf = async (input: unknown, spec: object) => {
        const node = mount(input, spec);
        await node.play();
        return { said: node.lastOutput(), layers: mapsMade.length > 0 ? layersOf(mapsMade[0]) : null };
    };
    const both = { dataType: "outputs", data: [FROM_STREETS, FROM_CITY] };

    test.each([
        ["whatever the city is called, and not the water it lacks", "town_", ["surface", "parks", "roads"]],
        ["of a load nobody named", "table_osm_", ["surface", "parks", "water", "roads"]],
        ["by the plain names of a download", "", ["surface", "roads"]],
    ])("draws them %s", async (_name, prefix, kinds) => {
        const shapes: Record<string, object> = { surface: SURFACE, parks: PARK, water: PARK, roads: line(0) };
        inputsByPath.current.city = cityOf(...kinds.map((kind): [string, string, object] => [`${prefix}${kind}`, kind, shapes[kind]]));
        expect(await drawnOf(both, ASKS)).toEqual({ said: DREW, layers: [...kinds.map((kind) => `${prefix}${kind}`), "Streets"] });
        expect(mockMade).toEqual([]);
    });

    test("draws them of a city a Data Pool hands on a tab at a time, on its only circle and on one of two", async () => {
        const tab = (kind: string, geometry: object) => ({ ...table(collection(row(0, geometry))), layerName: `town_${kind}`, layerType: kind });
        const pool = { dataType: "outputs", data: [tab("surface", SURFACE), tab("parks", PARK), tab("roads", line(0))] };
        const alone = nodeInputFromSlots([pool], [0]);
        expect(await drawnOf(alone, { map: { layerRefs: asks("input_0", "surface", "roads") } })).toEqual({ said: DREW, layers: ["town_surface", "town_roads"] });
        mapsMade.length = 0;
        expect(await drawnOf(nodeInputFromSlots([FROM_STREETS, pool], [0, 1]), ASKS)).toEqual({
            said: DREW, layers: ["town_surface", "town_parks", "town_roads", "Streets"],
        });
    });

    test("leaves out one with no row, as one that is not there", async () => {
        inputsByPath.current.city = cityOf(["town_surface", "surface", SURFACE], ["town_water", "water", null]);
        expect(await drawnOf(both, ASKS)).toEqual({ said: DREW, layers: ["town_surface", "Streets"] });
    });

    test("draws the streets alone with no city connected, and says nothing of it", async () => {
        expect(await drawnOf(FROM_STREETS, over(asks("input_?", "surface", "parks", "water", "roads")))).toEqual({ said: DREW, layers: ["Streets"] });
    });

    test("says so when it draws nothing of what is connected, with the layers that are there", async () => {
        inputsByPath.current.city = cityOf(["lots", "polygons", PARK], ["trees", "points", { type: "Point", coordinates: [-87.655, 41.8415] }], ["town_roads", "roads", null]);
        expect(await drawnOf(both, ASKS)).toEqual({
            said: { code: "success", content: "The map draws nothing of input_1, which has no surface, parks, water, roads. Its layers are lots, trees." },
            layers: ["Streets"],
        });
    });

    test("fails when an input that may not lack a layer has none, in the words of a layer asked for by its name", async () => {
        inputsByPath.current.city = cityOf(["town_surface", "surface", SURFACE], ["town_parks", "parks", PARK]);
        const { said, layers } = await drawnOf(both, over(asks("input_1", "surface", "roads")));
        const why = "[!! input_1:*roads !!]: input_1 has no layer *roads. Its layers are town_surface, town_parks.";
        expect(said).toMatchObject({ code: "error", content: why });
        expect(showToast).toHaveBeenCalledWith(why, "error");
        expect(layers).toBeNull();
    });
});

describe("a document autk-db is needed for", () => {
    test.each([
        ["lines over areas, which it cuts to them", LOTS_AND_LINES, layers("input_0", "input_1"), ["input_0", "input_1"]],
        ["a layer in a system only it knows", FROM_STATE, layers("input_0"), ["input_0"]],
    ])("draws on it: %s", async (_name, input, map, loaded) => {
        const node = mount(input, { map });
        await node.play();
        expect(node.lastOutput()).toEqual(DREW);
        expect(mockMade).toEqual([loaded]);
    });

    test("says in words that a layer is too large for it, where it says that its transaction was aborted", async () => {
        const [first, second] = IN_ILLINOIS.features;
        const long = { ...first, properties: { id: 0, note: "x".repeat(101 * 2 ** 20) } };
        inputsByPath.current.state = table({ ...IN_ILLINOIS, features: [long, second] });
        mockLoads.failWith = "TransactionContext Error: Current transaction is aborted (please ROLLBACK)";
        const node = mount(FROM_STATE, { map: layers("input_0") });
        await node.play();
        const said = "input_0 is too large for this map: its 2 rows are 102 MB of GeoJSON, and Autark's database takes 100 MB a layer. "
            + "The map needs that database, since only it knows EPSG:26971, the system of input_0, where a map knows EPSG:4326. "
            + "Filter its rows in a node above this one, keep fewer of its columns, or draw it in a map of its own.";
        expect(node.lastOutput()).toMatchObject({ code: "error", content: said });
        expect(showToast).toHaveBeenCalledWith(said, "error");
    });
});
