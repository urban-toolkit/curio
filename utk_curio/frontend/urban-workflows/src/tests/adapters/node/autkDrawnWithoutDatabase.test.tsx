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
/** The node holding *spec*, fed *input*, and its run. */
function mount(input: unknown, spec: object) {
    const node = mountAutkNode("map", undefined, { input, code: JSON.stringify(spec), data: { outputCallback: handedOn } });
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
