/**
 * An Autark node on whose maps people select map tiles, by their basemaps
 * (`isPick`), mounted and run as the canvas runs it
 * (adapters/node/autkGrammarBehavior): what a pick tells the nodes linked to
 * it, the tiles each map lights, those a draw puts back from the selection tags
 * on the node and what it tells of them, an agent's selection of tiles, a Map
 * Editor node that takes the map's click, and where a map opens.
 *
 * The grammar and its maps are the builds the app bundles
 * (_support/autkMapWithoutGpu), so each map read here is the one autk-map made
 * of the document the node ran, with the tiles autk-map holds selected on it.
 * The rules alone are autkTileSelection.test.ts.
 */
jest.mock("../../../providers/FlowProvider", () => require("../../_support/autkNodeMocks").flowProviderModule);
jest.mock("../../../providers/ToastProvider", () => require("../../_support/autkNodeMocks").toastProviderModule);
jest.mock("../../../services/api", () => require("../../_support/autkNodeMocks").apiModule);
jest.mock("../../../JavaScriptInterpreter", () => ({ JavaScriptInterpreter: class {} }));
// Links are held for a sign-in: each test has its own.
let mockSignIn = "";
jest.mock("../../../utils/authApi", () => ({ getToken: () => mockSignIn }));
jest.mock("@urban-toolkit/autk-grammar", () => require("../../_support/autkComputeStandIns").grammarBuild(), { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => require("../../_support/autkComputeStandIns").autkComputeModule, { virtual: true });
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });
jest.mock("@urban-toolkit/autk-map", () => require("../../_support/autkMapWithoutGpu").autkMapWithoutGpu(), { virtual: true });
jest.mock("@urban-toolkit/autk-plot", () => ({
    ...require("../../_support/autkComputeStandIns").autkPlotModule,
    AutkPlot: class {
        events = { on: () => undefined, off: () => undefined };
        setSelection() { }
        destroy() { }
    },
}), { virtual: true });
jest.mock("@urban-toolkit/autk-db", () => require("../../_support/autkDbOfMaps").autkDbOfMaps, { virtual: true });

import { act, waitFor } from "@testing-library/react";
import { MapEvent } from "@urban-toolkit/autk-map";
import { NodeType, VisInteractionType } from "../../../constants";
import { receivedByMap } from "../../../providers/flow/interactionRoutes";
import { editFeaturesCode, type FeatureEdit } from "../../../utils/editFeatures/editFeatures";
import { MAP_METRES } from "../../../utils/editFeatures/layerCoordinates";
import { editMap, publishMapSession, type MapEditSession } from "../../../utils/editFeatures/mapEditBus";
import { editSelection } from "../../../utils/editFeatures/mapEditSelection";
import {
    NODE_VIEW, agentSelectionStatus, awaitAgentSelection, resetAgentSelections, showAgentSelection,
} from "../../../utils/references/agentSelections";
import { SELECTION_ID_CAP } from "../../../utils/references/selectionTags";
import { matchSelections, objectRows } from "../../../utils/selectionMatch";
import { inWorkspace } from "../../_support/autkDbOfMaps";
import { layOutCanvases, mapsMade } from "../../_support/autkMapWithoutGpu";
import {
    apiModule, flowEdges, flowNodes, inputsByPath, mapTilesLink, resetAutkNodeMocks, tileServiceLink,
} from "../../_support/autkNodeMocks";
import { mountAutkNode, stubWebGpu, unstubWebGpu } from "../../_support/autkNode";

/** The zoom of the tiles a click selects, unless a test says otherwise, and four of them in a square. */
const ZOOM = 12;
const [NW, NE, SW, SE] = ["12/1050/1522", "12/1051/1522", "12/1050/1523", "12/1051/1523"];
/** The tile one zoom up that the four make. */
const ALL_FOUR = "11/525/761";

/** The number autk-map knows the tile *id* by, among those of its zoom. */
const numberOf = (id: string): number => {
    const [zoom, column, row] = id.split("/").map(Number);
    return row * 2 ** zoom + column;
};

/** The tiles of a tile service, which people select. */
const TILES = {
    title: "Photo",
    source: { urlTemplate: "https://tile.example.org/{z}/{x}/{y}.png", attribution: "A county", maxZoom: 16 },
    isPick: true,
    pickZoom: ZOOM,
};
/** Where a map with no layer lies. */
const HERE = { camera: { center: [-87.65, 41.85], zoom: 12 } };
const ON_TILES = { map: { basemap: TILES, ...HERE } };
/** The tiles under the rows of the node's input. */
const UNDER_WALKS = { map: { basemap: TILES, layerRefs: [{ dataRef: "input_0" }] } };
/** Two maps of the tiles, by their ids. */
const TWO_MAPS = { map: [{ id: "city", ...ON_TILES.map }, { id: "port", ...ON_TILES.map }] };
/** A map of the tiles beside a plot of the node's input. */
const MAP_AND_PLOT = { map: { id: "photo", ...ON_TILES.map }, plot: { dataRef: "input_0", mark: "bar", axis: ["id"] } };

/** An input's image, its tiles selected at *pickZoom*, or at the finest zoom it has. */
const image = (pickZoom?: number) =>
    ({ title: "Photo", source: { urlTemplate: "input_0", attribution: "" }, isPick: true, ...(pickZoom === undefined ? {} : { pickZoom }) });
const ON_IMAGE = { map: { basemap: image(ZOOM) } };
/** The image under the rows of the input after it. */
const IMAGE_UNDER_WALKS = { map: { ...ON_IMAGE.map, layerRefs: [{ dataRef: "input_1" }] } };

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
const WALKS = { dataType: "geodataframe", data: { type: "FeatureCollection", features: [across(0, 41.83), across(1, 41.87)] } };
/** The node's inputs as the canvas names them: an image Curio's server draws, two sidewalks, and the row of an image a tile service holds. */
const PHOTO = { path: "photo", dataType: "raster" };
const FROM_WALKS = { path: "walks", dataType: "geodataframe" };
const FROM_COUNTY = { path: "county", dataType: "geodataframe" };
const PHOTO_AND_WALKS = { dataType: "outputs", data: [PHOTO, FROM_WALKS] };

const mint = apiModule.mintMapTiles;
/** What the node is told a draw does of the tags on it: what those that stay read it by, and the report of what it shows. */
const kept = jest.fn();
const handedOn = jest.fn();
let sessions = 0;

/**
 * The node holding *spec*, fed *input*, with *data* more of its own data, and
 * its run, of the tags on it by then. What reaches it from the views linked to
 * it, one view's at a time, it holds as the flow has it (`receivedByMap`),
 * which takes back what a view told as its edge goes (`unlink`).
 */
function mount(spec: object, input: unknown = "", data: Record<string, unknown> = {}) {
    data.outputCallback = handedOn;
    const node = mountAutkNode("map", undefined, { input, code: JSON.stringify(spec), data, options: { onTagsKept: kept } });
    let held: any[] = [];
    const holds = (now: any[]) => node.receive(held = now);
    return {
        ...node,
        receive: (given: any[]) => holds(receivedByMap(held, given, "map")),
        unlink: (view: string) => holds(held.filter(({ nodeId }) => nodeId !== view)),
        play: async (next: object = spec) => {
            node.rerender();
            await node.run(next);
        },
    };
}
type Node = ReturnType<typeof mount>;

/** Let the node read what changed. */
const settled = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
const wait = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });
/** A map drawn again for a Map Editor node's edit shows up to 2 seconds later: it waits for its tiles, which these maps never ask for. */
const WHILE_IT_DRAWS = { timeout: 5_000 };

/** The maps on the page, in the document's order: autk-map takes its layers off one that is let go. */
const onPage = (): any[] => mapsMade.filter((map) => map.layerManager.layers.length > 0);
/** What autk-map does of a click that leaves *selection* selected on the layer *layerId* of the map at *place*. */
const select = (layerId: string, selection: number[], place = 0) => act(() => {
    const map = onPage()[place];
    map.setSelection(layerId, selection);
    map.events.emit(MapEvent.CLICK, { layerId, selection });
});
/** Click until the tiles *ids* are those selected on the map at *place*. */
const pick = async (ids: string[], place = 0) => {
    select("Photo", ids.map(numberOf), place);
    await settled();
};
/** Give Click to the layer *layerId* in the map's menu, or take it off: the layer that loses its selection so is told empty last. */
const menu = async (layerId: string, isClick = true) => {
    const [map] = onPage();
    const clicked = map.activeClickLayer;
    const held = clicked !== null && clicked.highlightedIds.length > 0;
    act(() => {
        map.updateRenderInfo(layerId, { isClick });
        if (held && clicked.highlightedIds.length === 0) map.events.emit(MapEvent.CLICK, { layerId: clicked.layerInfo.id, selection: [] });
    });
    await settled();
};

/** The tiles, of zoom *zoom*, that the page reads as selected on the node's map at *place*, row by row from the north. */
const lit = (place = 0, zoom = ZOOM): string[] => {
    const { layers } = (window as any).__curio_mapDrawing("map", place);
    const { highlighted } = layers.find(({ type }: { type: string }) => type === "tiles");
    return [...highlighted].sort((a: number, b: number) => a - b)
        .map((number: number) => `${zoom}/${number % 2 ** zoom}/${Math.floor(number / 2 ** zoom)}`);
};

/** Each report of its selections the node told, in order, and the last. */
const told = (node: Node): any[] => node.interactions.mock.calls.map(([report]) => report);
const lastTold = (node: Node): any => told(node)[node.interactions.mock.calls.length - 1];
/** Forget what the node told so far. */
const forget = (node: Node) => {
    node.interactions.mockClear();
    kept.mockClear();
    handedOn.mockClear();
};
/** The select a map tells of the tiles *ids*, with what *more* it says. */
const ofTiles = (ids: string[], more: object = {}) => ({
    type: ids.length > 0 ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED,
    data: ids.map((tile_id) => ({ tile_id })), tileZoom: ZOOM, priority: 1, source: NodeType.AUTK_GRAMMAR, ...more,
});

/** The canvas, where another node's code reads the map's selections by *tags*. */
const tagged = (...tags: object[]) => { flowNodes.current = [{ id: "reader", data: { selections: tags } }]; };
/** A tag on the tiles *ids* of the node, or of the view that *more* names. */
const tag = (ids: string[], more: object = {}) => ({ name: "picked", node: "map", column: "tile_id", ids, ...more });
/** A tag on the rows of the map's input, and one that only counts the tiles it held. */
const ON_ROWS = { name: "walks", node: "map", column: "id", ids: [1] };
const A_COUNT = { name: "many", node: "map", column: "tile_id", count: SELECTION_ID_CAP + 1 };
/** What `tag` reads the node by. */
const READ = { view: undefined, column: "tile_id" };

/** The View Analyst's selection of the tiles *values*, as the dataflow holds it for the node's one view. */
const asked = (values: string[], changeId = "change-1") =>
    ({ [NODE_VIEW]: { field: "tile_id", values, agent: "View Analyst", changeId } });

/** What reaches the node from a chart linked to it whose marks *points* are selected. */
const chart = (points: object[], more: object = {}) => [{
    nodeId: "chart", priority: 1, ...more,
    details: { click: { type: points.length > 0 ? VisInteractionType.POINT : VisInteractionType.UNDETERMINED, data: points, priority: 1 } },
}];

/** A canvas where a Map Editor node hands the map the walks, with *edits* of them. */
const editedBy = (...edits: FeatureEdit[]) => {
    flowNodes.current = [
        { id: "photo", type: "curio.builtin/data-loading", data: {} },
        {
            id: "edits", type: "curio.builtin/edit-features",
            data: { input: FROM_WALKS, code: editFeaturesCode({ key: "id", layer: "input_0", edits }) },
        },
        { id: "map", type: "curio.builtin/autk-grammar", data: {} },
    ];
    flowEdges.current = [
        { source: "photo", target: "map", sourceHandle: "out", targetHandle: "in" },
        { source: "edits", target: "map", sourceHandle: "out", targetHandle: "in_1" },
    ];
};

beforeEach(() => {
    resetAutkNodeMocks();
    resetAgentSelections();
    kept.mockClear();
    handedOn.mockClear();
    inputsByPath.current = { walks: WALKS };
    mapsMade.length = 0;
    sessions += 1;
    mockSignIn = `ana-${sessions}`;
    layOutCanvases();
    stubWebGpu();
});

afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
    unstubWebGpu();
    // A Map Editor node's session outlives the page it was made on.
    publishMapSession("map", "edits", null);
});

describe("a pick of map tiles", () => {
    test("tells their ids, row by row from the north, and no table", async () => {
        const node = mount(ON_TILES);
        await node.play();
        expect(node.lastOutput()).toEqual({ code: "success", content: "" });
        await pick([SW, NE, NW]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW, NE, SW]) }]);
        expect(lastTold(node).autk_selection).not.toHaveProperty("layerRef");
        expect(lit()).toEqual([NW, NE, SW]);
    });

    test.each([
        ["the one its basemap names", { ...TILES, pickZoom: 16 }, "", "16/16811/24365"],
        ["its source's finest, with none named", { ...TILES, pickZoom: undefined }, "", "16/16811/24365"],
        ["the finest Curio's server draws an image at", image(), PHOTO, "15/8405/12182"],
        ["the finest a tile service holds an image at", image(), FROM_COUNTY, "21/537977/779686"],
    ])("names tiles of the zoom the map selects at: %s", async (_which, basemap, input, id) => {
        if (input === FROM_COUNTY) mint.mockResolvedValue(tileServiceLink());
        const node = mount({ map: { basemap, ...HERE } }, input);
        await node.play();
        await pick([id]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([id], { tileZoom: Number(id.split("/")[0]) }) }]);
    });

    test("is of tiles where the person gave the basemap Click in the map's menu, and is gone once it is drawn again", async () => {
        const node = mount({ map: { basemap: { ...TILES, isPick: false }, ...HERE } });
        await node.play();
        await menu("Photo");
        await pick([NW]);
        tagged(tag([NW]));
        await node.play();
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW]) }, { autk_selection: ofTiles([], { drawnAgain: true }) }]);
        expect(kept).toHaveBeenLastCalledWith([], lastTold(node));
        expect(lit()).toEqual([]);
    });

    test("ends when the map's menu switches Click off", async () => {
        const node = mount(ON_TILES);
        await node.play();
        await pick([NW]);
        await menu("Photo", false);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW]) }, { autk_selection: ofTiles([]) }]);
    });

    test("ends when the menu gives Click to a layer, which has it by then, and a layer's pick ends so too", async () => {
        const node = mount(UNDER_WALKS, FROM_WALKS);
        await node.play();
        await pick([NW]);
        await menu("input_0");
        expect(onPage()[0].activeClickLayer.layerInfo.id).toBe("input_0");
        select("input_0", [1]);
        await settled();
        await menu("Photo");
        const ofRows = (rows: number[]) => expect.objectContaining({ layerRef: "input_0", data: rows });
        expect(told(node).map(({ autk_selection }) => autk_selection)).toEqual([ofTiles([NW]), ofTiles([]), ofRows([1]), ofRows([])]);
        expect(told(node).slice(2).some(({ autk_selection }) => "tileZoom" in autk_selection)).toBe(false);
    });

    test("of more tiles than a tag takes tells how many they are, and they stay lit until others are", async () => {
        const node = mount(ON_TILES);
        await node.play();
        const many = Array.from({ length: SELECTION_ID_CAP + 1 }, (_, number) => number);
        select("Photo", many);
        await settled();
        expect(told(node)).toEqual([{ autk_selection: ofTiles([], { type: VisInteractionType.POINT, count: many.length }) }]);
        // A chart of another table names no tile, and the node cannot name these.
        await node.receive(chart([{ tract: 4 }]));
        expect(lit()).toHaveLength(many.length);
        await node.receive(chart([{ tile_id: SE }]));
        expect(lit()).toEqual([SE]);
        await node.receive(chart([]));
        expect(lit()).toEqual([]);
        tagged(A_COUNT);
        await node.play();
        expect(lastTold(node)).toEqual({ autk_selection: ofTiles([], { drawnAgain: true }) });
        expect(kept).toHaveBeenLastCalledWith([], lastTold(node));
    });

    test.each([
        ["by their ids", TWO_MAPS, "autk_selection@city", "autk_selection@port"],
        ["by their places, without ids", { map: [ON_TILES.map, ON_TILES.map] }, "autk_selection#0", "autk_selection#1"],
    ])("on one of two maps is that map's, %s", async (_how, spec, first, second) => {
        const node = mount(spec);
        await node.play();
        await pick([NW], 0);
        await pick([SE], 1);
        expect(told(node)).toEqual([
            { [first]: ofTiles([NW]) },
            { [first]: ofTiles([NW], { priority: 0 }), [second]: ofTiles([SE]) },
        ]);
    });
});

describe("the tiles a map lights", () => {
    test("are those a linked chart names, whatever their zoom, on a node with no input", async () => {
        const node = mount(ON_TILES);
        await node.play();
        await node.receive(chart([{ tile_id: ALL_FOUR }]));
        expect(lit()).toEqual([NW, NE, SW, SE]);
        await node.receive(chart([{ tile_id: "13/2101/3045" }, { tile_id: SE }]));
        expect(lit()).toEqual([NW, SE]);
        // Lit by a chart, they are no selection of the map's.
        expect(node.interactions).not.toHaveBeenCalled();
    });

    test("are its own while a chart of another table is brushed, and again once a chart lets go of its tiles", async () => {
        const node = mount(UNDER_WALKS, FROM_WALKS);
        await node.play();
        await pick([NW]);
        await node.receive(chart([{ tract: 4 }]));
        expect(lit()).toEqual([NW]);
        await node.receive(chart([{ tile_id: SE }]));
        expect(lit()).toEqual([SE]);
        await node.receive(chart([]));
        expect(lit()).toEqual([NW]);
        expect(told(node)).toHaveLength(1);
    });

    test("are those its document picks until a person selects, and those it tells nobody", async () => {
        const node = mount({ map: { basemap: { ...TILES, pickedComps: [numberOf(NE)] }, ...HERE } });
        await node.play();
        expect(lit()).toEqual([NE]);
        await node.receive(chart([{ tract: 4 }]));
        expect(lit()).toEqual([NE]);
        await node.receive(chart([{ tile_id: SE }]));
        await node.receive(chart([]));
        expect(lit()).toEqual([NE]);
        expect(node.interactions).not.toHaveBeenCalled();
        await pick([]);
        await node.receive(chart([{ tract: 5 }]));
        expect(lit()).toEqual([]);
    });

    test("are none where a layer has the map's click", async () => {
        const node = mount(UNDER_WALKS, FROM_WALKS);
        await node.play();
        await menu("input_0");
        await node.receive(chart([{ tile_id: SE }]));
        expect(lit()).toEqual([]);
    });

    test("are those of a chart linked to its own dot, on that map alone", async () => {
        const node = mount(TWO_MAPS);
        await node.play();
        await node.receive(chart([{ tile_id: SE }], { toView: "port" }));
        expect([lit(0), lit(1)]).toEqual([[], [SE]]);
        await node.receive(chart([{ tile_id: SE }]));
        expect([lit(0), lit(1)]).toEqual([[SE], [SE]]);
    });

    test("light, picked, the rows of a chart of tiles as any point selection over a field does", async () => {
        const node = mount(ON_TILES);
        await node.play();
        await pick([NW, SE]);
        const screened = [SE, "12/7/7", NW].map((tile_id) => ({ tile_id, kind: "walk" }));
        expect(matchSelections([{ details: lastTold(node), priority: 1 }], objectRows(screened))).toEqual([0, 2]);
    });
});

describe("a map drawn again", () => {
    test("selects the tiles its tag holds again, in one report, and that tag stays while the others are let go", async () => {
        const node = mount(ON_IMAGE, PHOTO);
        await node.play();
        await pick([NW, NE]);
        forget(node);
        tagged(ON_ROWS, tag([NW, NE]), A_COUNT);
        await node.play();
        expect(lit()).toEqual([NW, NE]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW, NE], { drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
        // Before the node after the map is handed anything: it reads the tag then.
        const [atHandOn] = handedOn.mock.invocationCallOrder;
        expect(Math.max(...kept.mock.invocationCallOrder, ...node.interactions.mock.invocationCallOrder)).toBeLessThan(atHandOn);
    });

    test("shows a person who only watches the tiles another's tab tagged, from its first draw", async () => {
        tagged(tag([SW], { tab: 7 }));
        const node = mount(ON_TILES);
        await node.play();
        expect(lit()).toEqual([SW]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([SW], { drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
    });

    test("selects every tile a coarser one stands for, though they are more than a tag takes, and tells how many", async () => {
        tagged(tag(["5/8/11"]));
        const node = mount(ON_TILES);
        await node.play();
        expect(lit()).toHaveLength(4 ** 7);
        expect(lit()).toEqual(expect.arrayContaining([NW, SE]));
        expect(told(node)).toEqual([{ autk_selection: ofTiles([], { type: VisInteractionType.POINT, count: 4 ** 7, drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
    });

    test("tells nothing with no tag and nothing selected", async () => {
        const node = mount(ON_TILES);
        await node.play();
        await node.play();
        expect(node.interactions).not.toHaveBeenCalled();
        expect(kept.mock.calls).toEqual([[[], undefined], [[], undefined]]);
    });

    test.each([
        ["selects no tiles any more", { map: { basemap: { ...TILES, isPick: false }, layerRefs: [{ dataRef: "input_0" }] } }],
        ["has a layer take the map's picks", { map: { basemap: TILES, layerRefs: [{ dataRef: "input_0", isPick: true }] } }],
        ["draws no tiles", { map: { layerRefs: [{ dataRef: "input_0" }] } }],
    ])("whose document %s lets its tags go, as nobody could drop the tiles there", async (_how, next) => {
        const node = mount(UNDER_WALKS, FROM_WALKS);
        await node.play();
        await pick([NW]);
        forget(node);
        tagged(tag([NW]));
        await node.play(next);
        expect(node.lastOutput()).toEqual({ code: "success", content: "" });
        expect(told(node)).toEqual([{ autk_selection: ofTiles([], { drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[], lastTold(node)]]);
        const tiles = onPage()[0].layerManager.searchByLayerId("Photo");
        expect(tiles?.highlightedIds ?? []).toEqual([]);
    });

    test("gives each of its maps the tiles of its own tag, and those of a tag on the node to the map that held them", async () => {
        const node = mount(TWO_MAPS);
        await node.play();
        await pick([NW], 0);
        await pick([SE], 1);
        forget(node);
        tagged(tag([NW], { name: "in_city", view: "city" }), tag([SE]));
        await node.play();
        expect([lit(0), lit(1)]).toEqual([[NW], [SE]]);
        expect(told(node)).toEqual([{
            "autk_selection@city": ofTiles([NW], { priority: 0, drawnAgain: true }),
            "autk_selection@port": ofTiles([SE], { drawnAgain: true }),
        }]);
        expect(kept.mock.calls).toEqual([[[{ view: "city", column: "tile_id" }, READ], lastTold(node)]]);
    });

    test("without ids, gives the map that held them the tiles of a tag on the node, and the other is told empty before it", async () => {
        const node = mount({ map: [ON_TILES.map, ON_TILES.map] });
        await node.play();
        await pick([NW], 0);
        await pick([SE], 1);
        forget(node);
        tagged(tag([SE]));
        await node.play();
        expect([lit(0), lit(1)]).toEqual([[], [SE]]);
        expect(told(node)).toEqual([{
            "autk_selection#0": ofTiles([], { priority: 0, drawnAgain: true }),
            "autk_selection#1": ofTiles([SE], { drawnAgain: true }),
        }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
    });

    test("tells the tiles that are back and the rows that are not in one report, and only the tag on rows goes", async () => {
        const node = mount({ map: [{ id: "photo", ...ON_TILES.map }, { id: "walks", layerRefs: [{ dataRef: "input_0", isPick: true }] }] }, FROM_WALKS);
        await node.play();
        await pick([NW]);
        select("input_0", [1], 1);
        await settled();
        expect(lastTold(node)["autk_selection@walks"]).toMatchObject({ layerRef: "input_0", data: [1], priority: 1 });
        forget(node);
        tagged(tag([NW], { view: "photo" }), { ...ON_ROWS, view: "walks" });
        await node.play();
        expect(told(node)).toEqual([{
            "autk_selection@photo": ofTiles([NW], { drawnAgain: true }),
            "autk_selection@walks": {
                type: VisInteractionType.UNDETERMINED, data: [], priority: 0, source: NodeType.AUTK_GRAMMAR, layerRef: "input_0", drawnAgain: true,
            },
        }]);
        expect(kept.mock.calls).toEqual([[[{ view: "photo", column: "tile_id" }], lastTold(node)]]);
    });

    test.each([
        ["added to its tile", [NW, SE]],
        ["dropped its tile for another", [SE]],
        ["dropped its tile", []],
    ])("shows a person's pick that %s, not the older selection of a linked chart", async (_what, ids) => {
        const node = mount(ON_TILES);
        await node.play();
        await node.receive(chart([{ tile_id: NW }]));
        await pick(ids);
        tagged(tag(ids));
        await node.play();
        expect(lit()).toEqual(ids);
        expect(lastTold(node).autk_selection.data).toEqual(ids.map((tile_id) => ({ tile_id })));
    });

    test("shows a linked chart's selection again where no tag holds the pick that took its place", async () => {
        const node = mount(ON_TILES);
        await node.play();
        await node.receive(chart([{ tile_id: NW }]));
        await pick([NW, SE]);
        await node.play();
        expect(lit()).toEqual([NW]);
    });

    test("shows the tiles its tag holds, not those a linked chart told by itself, until a person selects in the chart", async () => {
        tagged(tag([NW]));
        const node = mount(ON_TILES);
        await node.play();
        await node.receive(chart([{ tile_id: SE }], { byItself: true }));
        expect(lit()).toEqual([NW]);
        await node.receive(chart([{ tile_id: SE }]));
        expect(lit()).toEqual([SE]);
        await node.play();
        expect(lit()).toEqual([SE]);
    });

    test("for a Map Editor node's edit keeps the tiles picked on it, and tells nobody of it", async () => {
        editedBy();
        const node = mount(IMAGE_UNDER_WALKS, PHOTO_AND_WALKS);
        await node.play();
        await pick([NW]);
        forget(node);
        const drawn = mapsMade.length;
        editedBy({ op: "remove", ids: [1] });
        node.rerender();
        await waitFor(() => expect(mapsMade.length).toBeGreaterThan(drawn));
        await waitFor(() => expect(lit()).toEqual([NW]), WHILE_IT_DRAWS);
        await settled();
        expect(node.interactions).not.toHaveBeenCalled();
        expect(kept).not.toHaveBeenCalled();
    }, 15_000);
});

describe("a run that draws no map", () => {
    /** The node of *spec*, drawn, with NW selected on it and in a tag. */
    async function drawn(spec: object = ON_TILES, input: unknown = "") {
        const node = mount(spec, input);
        await node.play();
        await pick([NW]);
        tagged(ON_ROWS, tag([NW]));
        return node;
    }

    test("since it fails keeps the tags on tiles, which the next draw selects again", async () => {
        const node = await drawn();
        forget(node);
        // The map has no place in the world, which the grammar finds as it draws.
        await node.play({ map: { basemap: TILES } });
        expect(node.lastOutput()).toMatchObject({ code: "error" });
        expect(kept.mock.calls).toEqual([[[READ], undefined]]);
        await node.play();
        expect(lit()).toEqual([NW]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW], { drawnAgain: true }) }]);
    });

    test("since its document is refused leaves the last map, its tiles and what the node told of them", async () => {
        const node = await drawn();
        const last = lastTold(node);
        forget(node);
        await node.play({ map: [{ id: "city", ...ON_TILES.map }, { id: "city", ...ON_TILES.map }] });
        expect(node.lastOutput()).toMatchObject({ code: "error" });
        expect(lit()).toEqual([NW]);
        expect(node.interactions).not.toHaveBeenCalled();
        expect(kept.mock.calls).toEqual([[[READ], last]]);
    });

    test("since the browser has no WebGPU keeps the tiles others tagged", async () => {
        unstubWebGpu();
        tagged(ON_ROWS, tag([NW], { tab: 7 }));
        await mount(ON_TILES).play();
        expect(mapsMade).toEqual([]);
        expect(kept.mock.calls).toEqual([[[READ], undefined]]);
    });

    test("since it was stopped while the server prepared its image keeps the tags on tiles", async () => {
        mint.mockImplementation((_fileName: string, { signal }: { signal: AbortSignal }) => new Promise((resolve) => {
            signal.addEventListener("abort", () => resolve({ state: "refused", status: 0, code: null, message: null }));
        }));
        tagged(ON_ROWS, tag([NW]));
        const node = mount(ON_IMAGE, PHOTO);
        const { ended } = await node.start(ON_IMAGE);
        await waitFor(() => expect(mint).toHaveBeenCalledTimes(1));
        await node.show({ code: "error", content: "Stopped before this node finished, so its result was not kept." });
        await act(async () => { await ended; });
        expect(kept.mock.calls).toEqual([[[READ], undefined]]);
    });

    test("since its document has none lets every tag go", async () => {
        const node = await drawn(UNDER_WALKS, FROM_WALKS);
        forget(node);
        await node.play({ compute: [] });
        expect(node.lastOutput()).toMatchObject({ code: "success" });
        expect(kept.mock.calls).toEqual([[[], undefined]]);
    });

    test("since another took its place leaves the tags to that one's draw", async () => {
        mint.mockImplementation((_fileName: string, { signal }: { signal: AbortSignal }) => new Promise((resolve) => {
            signal.addEventListener("abort", () => resolve({ state: "refused", status: 0, code: null, message: null }));
        }));
        tagged(tag([NW]));
        const node = mount(ON_IMAGE, PHOTO);
        const { ended } = await node.start(ON_IMAGE);
        await waitFor(() => expect(mint).toHaveBeenCalledTimes(1));
        mint.mockImplementation(async (fileName: string) => mapTilesLink(fileName));
        await node.queueInOneTick(ON_IMAGE);
        await act(async () => { await ended; });
        expect(lit()).toEqual([NW]);
        // Null as the run is asked for, then what its own draw says: the one it replaced said nothing.
        expect(kept.mock.calls).toEqual([[null], [[READ], lastTold(node)]]);
    });
});

describe("an agent's selection of map tiles", () => {
    /** The dataflow brings the node *selections* in place of those it holds in *data*. */
    const bring = async (node: Node, data: Record<string, unknown>, selections: object) => {
        data.sharedSelections = selections;
        node.rerender();
        await settled();
    };
    const status = () => agentSelectionStatus("map", NODE_VIEW);

    test("lights the tiles it stands for and is told as a pick of them, marked as the agent's", async () => {
        const node = mount(ON_TILES, "", { sharedSelections: asked([ALL_FOUR, "north"]) });
        await node.play();
        expect(lit()).toEqual([NW, NE, SW, SE]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW, NE, SW, SE], { agentChange: "change-1" }) }]);
        expect(status()).toEqual({ changeId: "change-1", state: "shown", here: 4, count: 4, kind: "map" });
    });

    test("is counted at the map's own zoom, and none of it is here when it is more than a map selects", async () => {
        const data: Record<string, unknown> = { sharedSelections: asked(["17/33632/48716"]) };
        const node = mount({ map: { basemap: { ...TILES, source: { ...TILES.source, maxZoom: 19 }, pickZoom: 19 }, ...HERE } }, "", data);
        await node.play();
        expect(lit(0, 19)).toHaveLength(16);
        expect(status()).toEqual({ changeId: "change-1", state: "shown", here: 16, count: 16, kind: "map" });
        await bring(node, data, asked(["8/65/95"], "change-2"));
        expect(lit(0, 19)).toEqual([]);
        expect(status()).toEqual({ changeId: "change-2", state: "shown", here: 0, count: 4 ** 11, kind: "map" });
    });

    test("replaced shows the other's tiles, and taken off gives the map the person's pick back", async () => {
        const data: Record<string, unknown> = {};
        const node = mount(ON_TILES, "", data);
        await node.play();
        await pick([NW]);
        await bring(node, data, asked([NE]));
        await bring(node, data, asked([SE], "change-2"));
        expect(lit()).toEqual([SE]);
        expect(lastTold(node)).toEqual({ autk_selection: ofTiles([SE], { agentChange: "change-2" }) });
        await bring(node, data, {});
        expect(lit()).toEqual([NW]);
        expect(lastTold(node)).toEqual({ autk_selection: ofTiles([NW], { agentChange: null }) });
        expect(status()).toBeUndefined();
    });

    test("taken off gives the map the person's pick back, not the older selection of a linked chart", async () => {
        const data: Record<string, unknown> = {};
        const node = mount(ON_TILES, "", data);
        await node.play();
        await node.receive(chart([{ tile_id: NW }]));
        await pick([NW, SE]);
        await bring(node, data, asked([NE]));
        await bring(node, data, {});
        expect(lit()).toEqual([NW, SE]);
    });

    test("taken off a map with no other selection leaves it none of tiles, and its document's own are lit", async () => {
        const data: Record<string, unknown> = { sharedSelections: asked([NW]) };
        const node = mount({ map: { basemap: { ...TILES, pickedComps: [numberOf(SE)] }, ...HERE } }, "", data);
        await node.play();
        expect(lit()).toEqual([NW]);
        await bring(node, data, {});
        expect(lastTold(node)).toEqual({ autk_selection: ofTiles([], { agentChange: null }) });
        expect(lit()).toEqual([SE]);
    });

    test("gives way to a person's pick in this tab, and Show lights it again", async () => {
        const node = mount(ON_TILES, "", { sharedSelections: asked([NW]) });
        await node.play();
        await pick([NW, SE]);
        expect(lastTold(node)).toEqual({ autk_selection: ofTiles([NW, SE]) });
        expect(status()).toEqual({ changeId: "change-1", state: "dismissed", here: 1, count: 1, kind: "map" });
        act(() => showAgentSelection("map", NODE_VIEW));
        await settled();
        expect(lit()).toEqual([NW]);
        expect(status()).toMatchObject({ state: "shown" });
    });

    test("drawn again where it wrote the tags leaves them, and no pick for its Undo to go back to", async () => {
        const data: Record<string, unknown> = { sharedSelections: asked([ALL_FOUR]) };
        const node = mount(ON_TILES, "", data);
        await node.play();
        forget(node);
        tagged(ON_ROWS, tag([NW, NE, SW, SE]));
        await node.play();
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW, NE, SW, SE], { agentChange: "change-1", drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
        await bring(node, data, {});
        expect(lastTold(node)).toEqual({ autk_selection: ofTiles([], { agentChange: null }) });
        expect(lit()).toEqual([]);
    });

    test("drawn again over the tiles a person's tag holds wins, and its Undo gives those back", async () => {
        const data: Record<string, unknown> = { sharedSelections: asked([SE]) };
        const node = mount(ON_TILES, "", data);
        await node.play();
        forget(node);
        tagged(tag([NW]));
        await node.play();
        expect(lit()).toEqual([SE]);
        expect(told(node)).toEqual([
            { autk_selection: ofTiles([NW], { drawnAgain: true }) },
            { autk_selection: ofTiles([SE], { agentChange: "change-1", drawnAgain: true }) },
        ]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
        await bring(node, data, {});
        expect(lit()).toEqual([NW]);
        expect(lastTold(node)).toEqual({ autk_selection: ofTiles([NW], { agentChange: null }) });
    });

    test("stays out of the map drawn again once a person's own pick took its place, as its tag says, until Show", async () => {
        const node = mount(ON_TILES, "", { sharedSelections: asked([ALL_FOUR]) });
        await node.play();
        const dismissed = { changeId: "change-1", state: "dismissed", here: 4, count: 4, kind: "map" };
        // One of its tiles dropped.
        await pick([NW, NE, SW]);
        forget(node);
        tagged(tag([NW, NE, SW]));
        await node.play();
        expect(lit()).toEqual([NW, NE, SW]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW, NE, SW], { drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
        expect(status()).toEqual(dismissed);
        // All of them let go.
        await pick([]);
        forget(node);
        tagged(tag([]));
        await node.play();
        expect(lit()).toEqual([]);
        expect(node.interactions).not.toHaveBeenCalled();
        expect(status()).toEqual(dismissed);
        act(() => showAgentSelection("map", NODE_VIEW));
        await settled();
        expect(lit()).toEqual([NW, NE, SW, SE]);
        expect(status()).toMatchObject({ state: "shown" });
    });

    test("that a person changed since gives way, as the page is opened again, to the tiles the tag holds, until Show", async () => {
        // One of its four tiles dropped, in a tab since closed.
        tagged(tag([NW, NE, SW]));
        const node = mount(ON_TILES, "", { sharedSelections: asked([ALL_FOUR]) });
        await node.play();
        expect(lit()).toEqual([NW, NE, SW]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW, NE, SW], { drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
        expect(status()).toEqual({ changeId: "change-1", state: "dismissed", here: 4, count: 4, kind: "map" });
        act(() => showAgentSelection("map", NODE_VIEW));
        await settled();
        expect(lit()).toEqual([NW, NE, SW, SE]);
        // This tab shows it now, so the map drawn again does too.
        await node.play();
        expect(lit()).toEqual([NW, NE, SW, SE]);
        expect(status()).toMatchObject({ state: "shown" });
    });

    test.each([
        ["holds just its tiles", [NW, NE, SW, SE]],
        ["holds none", []],
    ])("shows as the page is opened again where the tag %s", async (_what, ids) => {
        tagged(tag(ids));
        const node = mount(ON_TILES, "", { sharedSelections: asked([ALL_FOUR]) });
        await node.play();
        expect(lit()).toEqual([NW, NE, SW, SE]);
        expect(status()).toMatchObject({ state: "shown" });
    });

    test("gives way on the map whose own tag holds others, and shows on the map beside it", async () => {
        const [entry] = Object.values(asked([ALL_FOUR]));
        tagged(tag([NW], { view: "city" }));
        const node = mount(TWO_MAPS, "", { sharedSelections: { city: entry, port: { ...entry, changeId: "change-2" } } });
        await node.play();
        expect([lit(0), lit(1)]).toEqual([[NW], [NW, NE, SW, SE]]);
        expect(agentSelectionStatus("map", "city")).toMatchObject({ changeId: "change-1", state: "dismissed" });
        expect(agentSelectionStatus("map", "port")).toMatchObject({ changeId: "change-2", state: "shown" });
    });

    test("on the map beside a plot gives way to the tiles that a tag on the node holds, and a further pick adds to those", async () => {
        const [photo] = Object.values(asked([SE]));
        tagged(tag([NW]));
        const node = mount(MAP_AND_PLOT, FROM_WALKS, { sharedSelections: { photo } });
        await node.play();
        expect(lit()).toEqual([NW]);
        expect(agentSelectionStatus("map", "photo")).toEqual({ changeId: "change-1", state: "dismissed", here: 1, count: 1, kind: "map" });
        await pick([...lit(), NE]);
        expect(lastTold(node)).toEqual({ "autk_selection@photo": ofTiles([NW, NE]) });
    });

    test("on the first of two maps stays there, and the tiles that a tag on the node holds are on the second", async () => {
        const [city] = Object.values(asked([ALL_FOUR]));
        tagged(tag([SE]));
        const node = mount(TWO_MAPS, "", { sharedSelections: { city } });
        await node.play();
        expect([lit(0), lit(1)]).toEqual([[NW, NE, SW, SE], [SE]]);
        expect(agentSelectionStatus("map", "city")).toMatchObject({ changeId: "change-1", state: "shown" });
    });

    test("that this tab asked for shows over the older tiles of a tag it has yet to write", async () => {
        tagged(tag([NW]));
        const waitIsOver = awaitAgentSelection("map", NODE_VIEW, "change-1");
        const node = mount(ON_TILES, "", { sharedSelections: asked([SE]) });
        await node.play();
        waitIsOver();
        expect(lit()).toEqual([SE]);
        expect(status()).toMatchObject({ state: "shown" });
    });

    test("is gone on a map where a layer takes the picks", async () => {
        const node = mount({ map: { basemap: TILES, layerRefs: [{ dataRef: "input_0", isPick: true }] } }, FROM_WALKS, { sharedSelections: asked([NW]) });
        await node.play();
        expect(lit()).toEqual([]);
        expect(status()).toEqual({ changeId: "change-1", state: "gone", here: null, kind: "map" });
        expect(node.interactions).not.toHaveBeenCalled();
    });
});

describe("the tiles picked on a map stay selected", () => {
    /** A Map Editor node that shows the walks alone on the map, and one with an action open on them. */
    const ALONE: MapEditSession = { interactionId: "edits", solo: "input_1", active: null, onDrawn: () => null, onReshape: () => null };
    const ACTION: MapEditSession = {
        ...ALONE, solo: null,
        active: { table: "input_1", label: "Walks", kind: "areas", noun: "walk", mode: "draw", features: [], coordinates: MAP_METRES },
    };
    /** The canvas of `editedBy`, with a chart and the Map Editor node linked to the map. */
    const linkedAndEditedBy = (...made: FeatureEdit[]) => {
        editedBy(...made);
        const links = ["chart", "edits"].map((source) => ({ source, target: "map", sourceHandle: "in/out", targetHandle: "in/out" }));
        flowEdges.current = [...flowEdges.current, ...links];
    };
    /** The photo under the walks on that canvas, played. */
    const linkedToAChart = async (): Promise<Node> => {
        linkedAndEditedBy();
        const node = mount(IMAGE_UNDER_WALKS, PHOTO_AND_WALKS);
        await node.play();
        return node;
    };
    /** What reaches the map as the Map Editor node picks on the walks: those it names, or none as it lets its pick go. */
    const edits = (picked: Array<string | number>, key = "id") => [{
        nodeId: "edits", priority: 1, details: editSelection(picked, key, "input_1", NodeType.EDIT_FEATURES),
        ...(picked.length > 0 ? {} : { byItself: true }),
    }];
    /** The walks the map lights, by their places among those it draws. */
    const walksLit = (): number[] =>
        (window as any).__curio_mapDrawing("map", 0).layers.find(({ id }: { id: string }) => id === "input_1").highlighted;
    /** The numbers of the tiles that *map* itself lights. */
    const tilesOn = (map: any): number[] => map.layerManager.searchByLayerId("Photo").highlightedIds;
    /** Each time the photo of the map on the page is told which tiles to light, from now on. */
    const relit = (): jest.SpyInstance => jest.spyOn(onPage()[0].layerManager.searchByLayerId("Photo"), "setSelection");

    test("and lit, as a Map Editor node takes the map's click, and gives it back", async () => {
        editedBy();
        const node = mount(IMAGE_UNDER_WALKS, PHOTO_AND_WALKS);
        await node.play();
        await pick([NW]);
        const photo = relit();
        act(() => publishMapSession("map", "edits", ALONE));
        expect(onPage()[0].activeClickLayer.layerInfo.id).toBe("input_1");
        expect(lit()).toEqual([NW]);
        act(() => publishMapSession("map", "edits", null));
        expect(onPage()[0].activeClickLayer.layerInfo.id).toBe("Photo");
        expect(lit()).toEqual([NW]);
        // They never went out, not even while the click changed layers.
        expect(photo).not.toHaveBeenCalledWith([]);
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW]) }]);
    });

    test("and lit, as do those a linked chart lights before a Map Editor node has an action open and while it has", async () => {
        editedBy();
        const node = mount(IMAGE_UNDER_WALKS, PHOTO_AND_WALKS);
        await node.play();
        await node.receive(chart([{ tile_id: SE }]));
        expect(lit()).toEqual([SE]);
        const photo = relit();
        act(() => publishMapSession("map", "edits", ACTION));
        expect(lit()).toEqual([SE]);
        expect(photo).not.toHaveBeenCalled();
        await node.receive(chart([{ tile_id: NW }, { tile_id: NE }]));
        expect(lit()).toEqual([NW, NE]);
        act(() => publishMapSession("map", "edits", null));
        expect(lit()).toEqual([NW, NE]);
        await node.receive(chart([]));
        expect(lit()).toEqual([]);
    });

    test("and lit, as a Map Editor node picks on a layer, whose picks light beside them, and lets its pick go", async () => {
        const node = await linkedToAChart();
        await node.receive(chart([{ tile_id: SE }]));
        act(() => publishMapSession("map", "edits", ACTION));
        await node.receive(edits([1]));
        await waitFor(() => expect([lit(), walksLit()]).toEqual([[SE], [1]]));
        await node.receive(edits([0]));
        await waitFor(() => expect([lit(), walksLit()]).toEqual([[SE], [0]]));
        await node.receive(edits([]));
        await waitFor(() => expect([lit(), walksLit()]).toEqual([[SE], []]));
        act(() => publishMapSession("map", "edits", null));
        expect(lit()).toEqual([SE]);
        // What the chart says next counts, its brush taken off too.
        await node.receive(chart([]));
        expect(lit()).toEqual([]);
    });

    test("until a Map Editor node picks a tile itself, and light again once it lets it go", async () => {
        const node = await linkedToAChart();
        await node.receive(chart([{ tile_id: SW }, { tile_id: SE }]));
        await node.receive(edits([NE], "tile_id"));
        expect(lit()).toEqual([NE]);
        await node.receive(edits([], "tile_id"));
        expect(lit()).toEqual([SW, SE]);
    });

    test("no longer than the chart that lit them selects them, or is linked to the map, though a Map Editor node picked since", async () => {
        const node = await linkedToAChart();
        await node.receive(chart([{ tile_id: SE }]));
        await node.receive(edits([1]));
        expect(lit()).toEqual([SE]);
        // Drawn again, the chart lost its brush, and puts one back from a tag.
        await node.receive(chart([], { byItself: true }));
        expect(lit()).toEqual([]);
        await node.receive(chart([{ tile_id: SW }], { byItself: true }));
        expect(lit()).toEqual([SW]);
        await waitFor(() => expect(walksLit()).toEqual([1]));
        await node.unlink("chart");
        expect(lit()).toEqual([]);
    });

    test("not again once a person picked a tile on the map itself, which no chart drawn again puts out", async () => {
        const node = await linkedToAChart();
        await node.receive(chart([{ tile_id: SE }]));
        await node.receive(edits([1]));
        await node.receive(edits([]));
        await pick([NE]);
        expect(lit()).toEqual([NE]);
        await node.receive(chart([{ tile_id: SW }], { byItself: true }));
        expect(lit()).toEqual([NE]);
        // Taken off with a click on nothing, it leaves none, whatever a Map Editor node picks next.
        await pick([]);
        await node.receive(edits([0]));
        expect(lit()).toEqual([]);
    });

    test("on the one map whose dot the chart is linked to, as a Map Editor node picks", async () => {
        const node = mount(TWO_MAPS);
        await node.play();
        await node.receive(chart([{ tile_id: SE }], { toView: "port" }));
        await node.receive(edits([1]));
        expect([lit(0), lit(1)]).toEqual([[], [SE]]);
        await node.receive(edits([]));
        expect([lit(0), lit(1)]).toEqual([[], [SE]]);
    });

    test("and so do a layer's rows that a chart lit, as an action on another layer, and one on theirs, opens and ends", async () => {
        const node = await linkedToAChart();
        await node.receive(chart([{ id: 1 }]));
        await waitFor(() => expect(walksLit()).toEqual([1]));
        // On the walks themselves: autk-map clears them as the action's click goes.
        for (const session of [ACTION, null, ALONE, null]) {
            act(() => publishMapSession("map", "edits", session));
            await settled();
            await waitFor(() => expect(walksLit()).toEqual([1]));
        }
        // What the action picks on them takes their place, for good.
        await node.receive(edits([0]));
        await waitFor(() => expect(walksLit()).toEqual([0]));
        await node.receive(edits([]));
        await waitFor(() => expect(walksLit()).toEqual([]));
    });

    test("on the map before an edit until the one that draws it shows, and on that one from then", async () => {
        const node = await linkedToAChart();
        await node.receive(chart([{ tile_id: SE }]));
        act(() => publishMapSession("map", "edits", ACTION));
        const [before] = onPage();
        linkedAndEditedBy({ op: "remove", ids: [1] });
        node.rerender();
        await waitFor(() => expect(onPage()).toHaveLength(2), WHILE_IT_DRAWS);
        const after = onPage()[1];
        expect(tilesOn(before)).toEqual([numberOf(SE)]);
        expect(before.canvas).toBeVisible();
        expect(after.canvas).not.toBeVisible();
        // Nothing reads the map from the start of the draw until it shows, and
        // the Map Editor node's tools draw on the one the page shows.
        expect((window as any).__curio_mapDrawing("map", 0)).toBeNull();
        expect(editMap("map") === before).toBe(true);

        await waitFor(() => expect(onPage()).toHaveLength(1), WHILE_IT_DRAWS);
        expect(onPage()[0] === after).toBe(true);
        expect(editMap("map") === after).toBe(true);
        expect(after.canvas).toBeVisible();
        expect(before.canvas.isConnected).toBe(false);
        expect(lit()).toEqual([SE]);
        expect(after.activeClickLayer.layerInfo.id).toBe("input_1");
    }, 15_000);

    test.each([
        ["shows a layer alone", ALONE],
        ["has an action open", ACTION],
    ])("and lit, as the map is run again while a Map Editor node %s, and once the node gives the click back", async (_what, session) => {
        editedBy();
        const node = mount(IMAGE_UNDER_WALKS, PHOTO_AND_WALKS);
        await node.play();
        await pick([NW]);
        flowNodes.current = [...flowNodes.current, { id: "reader", data: { selections: [tag([NW])] } }];
        act(() => publishMapSession("map", "edits", session));
        forget(node);
        await node.play();
        expect(told(node)).toEqual([{ autk_selection: ofTiles([NW], { drawnAgain: true }) }]);
        expect(kept.mock.calls).toEqual([[[READ], lastTold(node)]]);
        expect(onPage()[0].activeClickLayer.layerInfo.id).toBe("input_1");
        expect(lit()).toEqual([NW]);
        act(() => publishMapSession("map", "edits", null));
        expect(onPage()[0].activeClickLayer.layerInfo.id).toBe("Photo");
        expect(lit()).toEqual([NW]);
    });

    test("as the link to its image is renewed, which tells nobody", async () => {
        jest.useFakeTimers({ doNotFake: ["queueMicrotask", "nextTick"] });
        const node = mount(ON_IMAGE, PHOTO);
        const { ended } = await node.start(ON_IMAGE);
        await wait(1_000);
        await act(async () => { await ended; });
        select("Photo", [numberOf(NW)]);
        forget(node);
        mint.mockClear();
        const [map] = onPage();
        const before = map.layerManager.searchByLayerId("Photo");
        await wait(8 * 3_600_000);
        expect(mint).toHaveBeenCalledTimes(1);
        expect(map.layerManager.searchByLayerId("Photo")).not.toBe(before);
        expect(lit()).toEqual([NW]);
        expect(map.activeClickLayer.layerInfo.id).toBe("Photo");
        expect(node.interactions).not.toHaveBeenCalled();
        expect(kept).not.toHaveBeenCalled();
    });
});

describe("where a map of a tile service's image opens", () => {
    /** A tile a tenth of the image across. */
    const TILE = "15/8405/12182";

    /** Where a point lies on the canvas of the map on the page, from -1 to 1 each way: the corner of the tile *id*, or of the one *east* and *south* of it. */
    const onCanvas = (id: string, east = 0, south = 0) => {
        const [zoom, column, row] = id.split("/").map(Number);
        const latitude = (Math.atan(Math.sinh(Math.PI * (1 - (2 * (row + south)) / 2 ** zoom))) * 180) / Math.PI;
        const [{ layerManager, camera }] = onPage();
        const matrix = camera.getViewProjectionMatrix();
        const [x, y] = inWorkspace(((column + east) / 2 ** zoom) * 360 - 180, latitude).map((value, axis) => value - layerManager.origin[axis]);
        const [right, up, depth] = [0, 1, 3].map((line) => matrix[line] * x + matrix[line + 4] * y + matrix[line + 12]);
        return [right / depth, up / depth];
    };

    /** How much of the canvas's height, of 2, the tile *id* takes. */
    const heightOf = (id: string) => onCanvas(id)[1] - onCanvas(id, 0, 1)[1];
    /** The map shows all of the tile *id*, as large as it fits. */
    const opensOn = (id: string) => {
        expect(heightOf(id)).toBeGreaterThan(1.6);
        const [west, north] = onCanvas(id);
        const [east, south] = onCanvas(id, 1, 1);
        expect(Math.max(-west, east, -south, north)).toBeLessThan(1);
    };

    beforeEach(() => { mint.mockResolvedValue(tileServiceLink()); });

    test("is on the tiles selected on it again, and on the whole image with none", async () => {
        const node = mount({ map: { basemap: image(15) } }, FROM_COUNTY);
        await node.play();
        expect(heightOf(TILE)).toBeLessThan(0.3);
        tagged(tag([TILE]));
        await node.play();
        expect(lit(0, 15)).toEqual([TILE]);
        opensOn(TILE);
    });

    test("is on the tiles of an agent's selection it shows, and on a person's own that took its place", async () => {
        const OWN = "15/8402/12182";
        const node = mount({ map: { basemap: image(15) } }, FROM_COUNTY, { sharedSelections: asked([TILE]) });
        await node.play();
        opensOn(TILE);
        await pick([OWN]);
        tagged(tag([OWN]));
        await node.play();
        expect(lit(0, 15)).toEqual([OWN]);
        opensOn(OWN);
    });

    test("is where its document's camera says, tiles selected on it or not", async () => {
        const node = mount({ map: { basemap: image(15), camera: { center: [-87.65, 41.85], zoom: 13 } } }, FROM_COUNTY);
        await node.play();
        // All of the map's view but `framed`, the one it would have with no camera.
        const shown = () => {
            const [{ framed: _framed, ...view }] = (window as any).__curio_mapViews("map");
            return view;
        };
        const before = shown();
        tagged(tag([TILE]));
        await node.play();
        expect(lit(0, 15)).toEqual([TILE]);
        expect(shown()).toEqual(before);
    });
});
