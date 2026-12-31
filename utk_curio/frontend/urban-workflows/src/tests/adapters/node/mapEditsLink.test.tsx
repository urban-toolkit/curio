/**
 * The Map Editor node (`curio.builtin/edit-features`) and the Autark map it
 * feeds, joined by an interaction edge, with the flow's own routing of
 * selections (providers/flow/useInteractions): a pick on the map is the map's
 * selection, which the edge carries to the node, as a selection crosses
 * between two views, and what the node picks, or a rule matches, goes back
 * the same way and lights up on the map. A map the node feeds but is not
 * linked to draws the edits, and a click there selects nothing in the node.
 * What a plot linked to the map lit stays lit until the node, or a click on
 * the map, selects: choosing a layer, or an action that ends, takes off no more
 * than the node's own pick.
 * A layer the node makes is drawn on top once it has features. The map keeps
 * its view when an edit draws it again, and after Commit edits. A click on the
 * map picks the feature under it, and a shift-click adds or drops one, while
 * the map draws an edit again too. The map lights a pick, every part of a
 * building, on the layer an action works on, and nothing is drawn over it; a
 * play of the map drops the pick. The drawing tools, the shape being drawn,
 * a shape's corners and midpoints, are layers of the map itself, and a
 * building being reshaped is drawn by them instead of its own layer. A
 * building of several parts, each with an osm_id of its own, is reshaped,
 * moved and added to part by part, each edit naming the part it changes; one
 * whose parts no column tells apart keeps its shape. A corner dragged, or an
 * area drawn, that would make an outline cross itself is refused: nothing is
 * written, and the node says why, in place of its hint. While a line or an area
 * is drawn, the node counts its points, beside Finish. A corner dragged keeps
 * its height, and one added at a midpoint gets the height halfway between its
 * neighbors'.
 *
 * Each node is the behavior the canvas registers for its type, with the
 * node's own state (hook/useNodeState) for the Map Editor node; the map draws
 * with the stand-in grammar of _support/autkNodeMocks, whose pick is a pick
 * on the map, as autk-grammar reports one.
 *
 * The form of a building of several parts is for all of them: a property
 * they differ in is empty, or its menu on no choice, with their values
 * listed under its field, osm_id cannot be changed, and a value typed or
 * chosen goes to every part; its parts menu chooses one part instead, whose
 * values the form shows and whose own value Apply sets. A building whose
 * parts no column tells apart gets the form for all of them only.
 *
 * On a network of lines, the map shows what a click would do and does it:
 * Remove's At a point picks every line that meets at a corner, In a box every
 * line with a corner in a box dragged with Shift held, lit while it is
 * dragged and none out of view, and Click goes back to picking by a click; a
 * line drawn in Add ends on the corners near its ends while Snap ends to
 * corners is on, each told as it is clicked, whatever the zoom after; and
 * Split splits the picked line where it is clicked, but near its ends.
 *
 * On a layer in another system than the map's, such as a UTM zone's, the
 * tools work where the map draws it: what they add or move is written in the
 * layer's own coordinates, and every corner they do not move as it holds it.
 * In a system the page does not know, such as a State Plane one, they wait for
 * the server to say how it is placed; where it cannot say, the workbench says
 * why no tool works there, and a rule still edits the layer. On a map whose
 * document sets another system than EPSG:3395 they work where that map draws
 * the layer: one in the map's own system by its own numbers, with nothing asked.
 */
import React from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { NodeBehaviorData, UseNodeStateReturn } from "../../../registry/types";

// The flow, as a canvas that keeps what its nodes write and routes their selections.
const mockFlowContext = React.createContext<Record<string, any>>({});
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => require("react").useContext(mockFlowContext),
}));
// The map's toasts, its input's artifacts and its grammar.
jest.mock("../../../providers/ToastProvider", () => require("../../_support/autkNodeMocks").toastProviderModule);
jest.mock("../../../services/api", () => require("../../_support/autkNodeMocks").apiModule);
jest.mock("../../../JavaScriptInterpreter", () => ({ JavaScriptInterpreter: class {} }));
jest.mock("@urban-toolkit/autk-grammar", () => require("../../_support/autkNodeMocks").autkGrammarModule, { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
jest.mock(
  "@urban-toolkit/autk-db",
  () => ({ AutkDb: class { async init() { throw new Error("no autk-db in this test"); } } }),
  { virtual: true },
);
// The node's own state reads the starters and the user.
jest.mock("../../../providers/StarterProvider", () => ({ useStarterContext: () => ({ editUserStarter: () => {} }) }));
jest.mock("../../../providers/UserProvider", () => ({ useUserContext: () => ({ user: null }) }));

import { useEditFeaturesBehavior } from "../../../adapters/node/editFeaturesBehavior";
import { useAutkViewBehavior } from "../../../adapters/node/autkViewBehavior";
import { useNodeState } from "../../../hook/useNodeState";
import { useInteractions } from "../../../providers/flow/useInteractions";
import ProvenanceProvider, { useProvenanceContext } from "../../../providers/ProvenanceProvider";
import { NodeType, VisInteractionType } from "../../../constants";
import { editFeaturesCode, readEditFeaturesCode, type EditFeaturesSettings } from "../../../utils/editFeatures/editFeatures";
import { editSelection } from "../../../utils/editFeatures/mapEditSelection";
import { mapSession, toMercator } from "../../../utils/editFeatures/mapEditBus";
import systems from "../../../utils/editFeatures/layerCoordinates.cases.json";
import {
  drawnExports, drawnMaps, failedDraws, grammarRuns, heldDraws, inputsByPath, nodeInput, resetAutkNodeMocks, showToast,
} from "../../_support/autkNodeMocks";
import { stubWebGpu, unstubWebGpu } from "../../_support/autkNode";
import { withFitBounds } from "../../_support/autkMapFit";

const LOADER = "buildings";
const NODE = "interaction";
const MAP = "map";
const EDIT_FEATURES = "curio.builtin/edit-features";

/** What the loader handed on: the node's input. */
const LOADED = { path: "art-buildings", dataType: "geodataframe" };
/** What the node handed the map at its last run. */
const COMMITTED = { path: "art-interaction", dataType: "outputs" };
/** The map's document: the node's layer, which it picks on. */
const MAP_SPEC = JSON.stringify({ map: { layerRefs: [{ dataRef: "input_0", isPick: true }] } });

/** Buildings 119, 136 and 200, 10, 20 and 30 m tall. */
const BUILDINGS = {
  type: "FeatureCollection",
  features: [119, 136, 200].map((id, i) => ({
    type: "Feature",
    geometry: { type: "Polygon", coordinates: [[[i, 0], [i + 1, 0], [i + 1, 1], [i, 1], [i, 0]]] },
    properties: { building_id: id, height: 10 * (i + 1) },
  })),
};

/** The node's layer and the column that identifies its features, before any edit. */
const KEYED: EditFeaturesSettings = { layer: "input_0", key: "building_id" };

const LINK = { id: "link", source: NODE, target: MAP, sourceHandle: "in/out", targetHandle: "in/out", type: "BIDIRECTIONAL_EDGE" };

const PLOT = "plot";

/**
 * The node fed by the loader, feeding the map, and, with *link*, joined to
 * it by an interaction edge; its code holds *settings*. With *plot*, a plot of
 * the buildings is joined to the map too.
 */
function mountCanvas({ settings = KEYED, link = true, plot = false }: { settings?: EditFeaturesSettings; link?: boolean; plot?: boolean } = {}) {
  const code = editFeaturesCode(settings, 1);
  const firstEdges: any[] = [
    { id: "data-in", source: LOADER, target: NODE, sourceHandle: "out", targetHandle: "in" },
    { id: "data-out", source: NODE, target: MAP, sourceHandle: "out", targetHandle: "in" },
    ...(link ? [LINK] : []),
    ...(plot ? [{ ...LINK, id: "plot-link", source: PLOT }] : []),
  ];
  const outputCallback = jest.fn();
  const seed: any[] = [
    { id: LOADER, type: "curio.builtin/data-loading", data: { nodeId: LOADER, title: "Buildings" } },
    { id: NODE, type: EDIT_FEATURES, data: { nodeId: NODE, input: LOADED, code, defaultCode: code } },
    { id: MAP, type: "curio.builtin/autk-grammar", data: { nodeId: MAP, title: "Downtown map", input: COMMITTED, code: MAP_SPEC, defaultCode: MAP_SPEC, outputCallback } },
    ...(plot ? [{ id: PLOT, type: NodeType.VIS_VEGA, data: { nodeId: PLOT, title: "Heights" } }] : []),
  ];
  const latest: {
    nodes: any[];
    interactions: any[];
    setNodes: (update: (nodes: any[]) => any[]) => void;
    setEdges: (edges: any[]) => void;
    drawAgain: () => void;
  } = { nodes: seed, interactions: [], setNodes: () => {}, setEdges: () => {}, drawAgain: () => {} };
  const play: { current: (spec: string) => Promise<void> } = { current: async () => {} };
  const provenance: { current: ReturnType<typeof useProvenanceContext> | null } = { current: null };

  function Canvas({ children }: { children: React.ReactNode }) {
    const [nodes, setNodes] = React.useState<any[]>(seed);
    const [edges, setEdges] = React.useState<any[]>(firstEdges);
    const [interactions, setInteractions] = React.useState<any[]>([]);
    const [, setDraws] = React.useState(0);
    const nodesRef = React.useRef(nodes);
    nodesRef.current = nodes;
    latest.nodes = nodes;
    latest.interactions = interactions;
    latest.setNodes = setNodes;
    latest.setEdges = setEdges;
    latest.drawAgain = () => setDraws((draws) => draws + 1);
    const reactFlow = React.useMemo(() => ({ getNode: (id: string) => nodesRef.current.find((n) => n.id === id) }), []);
    const { interactionsCallback } = useInteractions({ interactions, setInteractions, nodes, edges, reactFlow: reactFlow as any, setNodes });
    // Every node records its selections through the one callback, as useCode gives it.
    for (const node of nodes) if (!node.data.interactionsCallback) node.data.interactionsCallback = interactionsCallback;
    const flow = {
      nodes,
      edges,
      nodeExecStatus: {},
      dashboardOn: false,
      scenarios: [],
      workflowNameRef: { current: "Downtown edits" },
      updateDataNode: (id: string, next: any) => setNodes((prev) => prev.map((n) => (n.id === id ? { ...n, data: { ...next } } : n))),
      markDirty: jest.fn(),
      markNodeStale: jest.fn(),
      markNodeErrored: jest.fn(),
      clearSelectionTagsOf: jest.fn(),
      runDownstream: jest.fn(),
      requestAutoRun: jest.fn(),
      interactionsCallback,
    };
    return <mockFlowContext.Provider value={flow}>{children}</mockFlowContext.Provider>;
  }
  function InteractionNode() {
    const data = React.useContext(mockFlowContext).nodes.find((n: any) => n.id === NODE).data;
    const nodeState = useNodeState(data, EDIT_FEATURES);
    const behavior = useEditFeaturesBehavior(data as NodeBehaviorData, nodeState as UseNodeStateReturn);
    return <div data-testid="interaction-node">{behavior.contentComponent}</div>;
  }
  function MapNode() {
    const data = React.useContext(mockFlowContext).nodes.find((n: any) => n.id === MAP).data;
    const state = React.useRef({ output: { code: "", content: "" }, setOutput: jest.fn(), code: MAP_SPEC, setCode: jest.fn(), templateData: {} }).current;
    const behavior = useAutkViewBehavior(data as NodeBehaviorData, state as unknown as UseNodeStateReturn);
    play.current = behavior.applyGrammar as (spec: string) => Promise<void>;
    return <div data-testid="map-node">{behavior.contentComponent}</div>;
  }
  function Probe() {
    provenance.current = useProvenanceContext();
    return null;
  }

  render(
    <ProvenanceProvider>
      <Probe />
      <Canvas>
        <InteractionNode />
        <MapNode />
      </Canvas>
    </ProvenanceProvider>,
  );
  const dataOf = (nodeId: string) => latest.nodes.find((n) => n.id === nodeId).data;
  return {
    outputCallback,
    /** The edits the node's code holds now. */
    settings: (): EditFeaturesSettings | undefined => {
      const read = readEditFeaturesCode(dataOf(NODE).code);
      return "problem" in read ? undefined : read.settings;
    },
    /** What the interaction edges brought *nodeId* last. */
    interactionsOf: (nodeId: string) => dataOf(nodeId).interactions,
    /** Every node's latest selection, as the flow keeps them. */
    selections: () => latest.interactions,
    /** What the node's work on the map sends for a click: the map's selection, through the map's node. */
    sendAsMap: (details: Record<string, any>) =>
      act(() => {
        dataOf(MAP).interactionsCallback(details, MAP);
      }),
    /** A person's brush of the plot, over the buildings *ids*. */
    brush: (ids: number[]) =>
      act(() => {
        const data = ids.map((building_id) => ({ building_id }));
        dataOf(PLOT).interactionsCallback({ brush: { type: VisInteractionType.POINT, data, priority: 1, source: NodeType.VIS_VEGA } }, PLOT);
      }),
    /** The map's play: its document run, to the end of the run. */
    playMap: async () => {
      await act(async () => {
        await play.current(MAP_SPEC);
      });
    },
    /** The map played with *spec*, its document as written then: the run asked for, and left to go. */
    playMapWith: (spec: string) => play.current(spec),
    /** The map fed a new output, as the node's run hands one on. */
    feedMap: (input: unknown) =>
      act(() => {
        latest.setNodes((prev) => prev.map((n) => (n.id === MAP ? { ...n, data: { ...n.data, input } } : n)));
      }),
    /** The interaction edge taken off the canvas. */
    unlink: () =>
      act(() => {
        latest.setEdges(firstEdges.filter((edge) => edge.id !== LINK.id));
      }),
    /** The canvas drawn again with nothing changed, as anything around the
     *  node can draw it: a lock taken in the dataflow's room, a toast. */
    drawAgain: () =>
      act(() => {
        latest.drawAgain();
      }),
    runsOf: (nodeId: string) => provenance.current?.getAllNodeProvenance()[nodeId] ?? [],
  };
}

/** A pick on the map, as autk-grammar reports one: the drawn positions it names. */
function pickOnMap(positions: number[]) {
  act(() => {
    grammarRuns[grammarRuns.length - 1].pick(positions);
  });
}

/** The building ids the map drew at its last draw. */
const drawnIds = () => (grammarRuns[grammarRuns.length - 1]?.spec?.data ?? [])
  .flatMap((source: any) => source?.geojsonObject?.features ?? [])
  .map((feature: any) => feature?.properties?.building_id);

/** What the map lit up last on the layer *table*: its positions. */
const litUp = (table = "input_0") => {
  const lit = grammarRuns[grammarRuns.length - 1]?.highlights.filter(([name]) => name === table) ?? [];
  return lit.length > 0 ? lit[lit.length - 1][1] : [];
};

const body = () => document.querySelector("[data-edit-body]") as HTMLElement;

async function openAction(action: "remove" | "edit" | "add") {
  fireEvent.click(await screen.findByTestId("interaction-layer-input_0"));
  fireEvent.click(screen.getByTestId(`interaction-action-${action}`));
}

beforeEach(() => {
  jest.clearAllMocks();
  resetAutkNodeMocks();
  nodeInput.current = BUILDINGS;
  stubWebGpu();
});

afterEach(() => {
  unstubWebGpu();
});

test("a pick on the linked map selects that feature in the Map Editor node, and Remove removes it", async () => {
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("remove");
  expect(screen.getByTestId("interaction-remove-picked")).toBeDisabled();

  // The map's selection, which the interaction edge carries to the node.
  pickOnMap([2]);
  expect(canvas.interactionsOf(NODE)).toEqual([expect.objectContaining({ nodeId: MAP })]);
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  fireEvent.click(screen.getByTestId("interaction-remove-picked"));
  expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [200] }]);
  // The map draws the removal at once, and that draw is no run of the map.
  await waitFor(() => expect(drawnIds()).toEqual([119, 136]));
  expect(canvas.runsOf(MAP)).toHaveLength(1);
  expect(canvas.outputCallback).toHaveBeenCalledTimes(1);
});

test("a node's first edit, which gives its code the layer's id column, names that column in its Provenance entry", async () => {
  // A node with no edits yet: its code names no layer and no id column.
  const canvas = mountCanvas({ settings: {} });
  await canvas.playMap();
  await openAction("remove");
  pickOnMap([2]);
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  fireEvent.click(screen.getByTestId("interaction-remove-picked"));
  expect(canvas.settings()).toMatchObject({ layer: "input_0", key: "building_id", edits: [{ op: "remove", ids: [200] }] });
  expect(canvas.runsOf(NODE)).toEqual([expect.objectContaining({ kind: "edit", label: "Remove building_id 200" })]);
});

test("the selection a click on the map sends names features by the layer's id column, each pick replacing the one before", async () => {
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("remove");
  canvas.sendAsMap(editSelection([136], "building_id", "input_0"));
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  // A shift-click on 119: the map sends both.
  canvas.sendAsMap(editSelection([136, 119], "building_id", "input_0"));
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 2 areas"));
  // A selection of another layer of the map picks nothing here.
  canvas.sendAsMap(editSelection([200], "building_id", "table_osm_roads"));
  await waitFor(() => expect(canvas.interactionsOf(NODE)?.[0]?.details?.autk_selection?.layerRef).toBe("table_osm_roads"));
  expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 2 areas");
  fireEvent.click(screen.getByTestId("interaction-remove-picked"));
  expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [119, 136] }]);
});

test("what the Map Editor node picks, or a rule matches, lights up on the map, by the selection it sends back", async () => {
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("remove");
  pickOnMap([1]);
  // The node's pick, back on the map: building 136, drawn second.
  await waitFor(() => expect(litUp()).toEqual([1]));
  expect(canvas.interactionsOf(MAP)).toEqual([expect.objectContaining({ nodeId: NODE })]);

  // A rule: what it matches lights up as it is written.
  fireEvent.click(screen.getByTestId("interaction-remove-by-rule"));
  fireEvent.change(screen.getByLabelText("Test"), { target: { value: ">" } });
  fireEvent.change(screen.getByTestId("interaction-rule-value-0"), { target: { value: "15" } });
  expect(screen.getByTestId("interaction-matching")).toHaveTextContent("Matches 2 areas of 3");
  await waitFor(() => expect(litUp()).toEqual([1, 2]));

  // Back on the list of layers, nothing is lit up.
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByText("← All layers"));
  await waitFor(() => expect(litUp()).toEqual([]));
});

test("what a linked plot lit on the map stays lit as a layer is chosen in the node, and as an action opens and ends with nothing picked", async () => {
  const canvas = mountCanvas({ plot: true });
  await canvas.playMap();
  canvas.brush([136]);
  await waitFor(() => expect(litUp()).toEqual([1]));
  await openAction("remove");
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByText("← All layers"));
  // The node selected nothing, and the map heard nothing of it.
  expect(canvas.interactionsOf(MAP)).toEqual([expect.objectContaining({ nodeId: PLOT })]);
  expect(litUp()).toEqual([1]);
});

test("what a linked plot lights after the node's own pick stays lit as the action ends and the node lets its pick go", async () => {
  const canvas = mountCanvas({ plot: true });
  await canvas.playMap();
  await openAction("remove");
  pickOnMap([0]);
  await waitFor(() => expect(litUp()).toEqual([0]));
  canvas.brush([136]);
  await waitFor(() => expect(litUp()).toEqual([1]));
  fireEvent.click(screen.getByTestId("interaction-back"));
  expect(canvas.interactionsOf(MAP)).toEqual([expect.objectContaining({ nodeId: PLOT })]);
  expect(litUp()).toEqual([1]);
});

test("the node's own pick takes the place of what a linked plot lit, and once it is gone, by Escape or a click on nothing, nothing is lit", async () => {
  const canvas = mountCanvas({ plot: true });
  await canvas.playMap();
  canvas.brush([136]);
  await openAction("remove");
  pickOnMap([0]);
  await waitFor(() => expect(litUp()).toEqual([0]));
  fireEvent.keyDown(body(), { key: "Escape" });
  await waitFor(() => expect(litUp()).toEqual([]));

  // A click on nothing takes off what the plot lit after the pick too.
  pickOnMap([0]);
  await waitFor(() => expect(litUp()).toEqual([0]));
  canvas.brush([200]);
  await waitFor(() => expect(litUp()).toEqual([2]));
  pickOnMap([]);
  await waitFor(() => expect(litUp()).toEqual([]));
});

test("a click on nothing with an action open takes off a pick made on the map before the layer was chosen", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    // autk-map lights its own pick: the node asks the map to light nothing.
    pickOnMap([1]);
    const { highlights } = grammarRuns[grammarRuns.length - 1];
    highlights.length = 0;
    await openAction("remove");
    clickMap([3.5, 0.5]);
    await waitFor(() => expect(highlights).toContainEqual(["input_0", []]));
  } finally {
    putBack();
  }
});

test("on a map the node feeds but is not linked to, the edits show and a click selects nothing", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: { ...KEYED, edits: [{ op: "remove", ids: [119] }] }, link: false });
    await canvas.playMap();
    expect(drawnIds()).toEqual([136, 200]);
    expect(screen.getByTestId("interaction-unlinked")).toHaveTextContent("Not linked to a map");
    // No tools on the map, so a click there is the map's own pick, which no
    // interaction edge carries to the node.
    expect(document.querySelector("[data-edit-mode]")).toBeNull();
    pickOnMap([1]);
    expect(canvas.selections()).toEqual([expect.objectContaining({ nodeId: MAP })]);
    expect(canvas.interactionsOf(NODE)).toBeUndefined();
  } finally {
    putBack();
  }
});

test("a layer the node makes is drawn on top of the map once it has features, and under the layers in the map's lens", async () => {
  const centers = { name: "cooling_centers", geometry: "Point" as const };
  const tables = () => (grammarRuns[grammarRuns.length - 1]?.spec?.map?.layerRefs ?? []).map((ref: any) => ref.dataRef);
  await mountCanvas({ settings: { ...KEYED, newLayers: [centers] } }).playMap();
  expect(tables()).toEqual(["input_0"]);
  cleanup();
  const library = { op: "add" as const, layer: "cooling_centers", id: "c1", geometry: { type: "Point", coordinates: [0.5, 0.5] }, values: {} };
  const canvas = mountCanvas({ settings: { ...KEYED, newLayers: [centers], edits: [library] } });
  await canvas.playMap();
  expect(tables()).toEqual(["input_0", "cooling_centers"]);
  // A lens that starts at the layer drawn would open under it, and show nothing.
  const inLens = { dataRef: "input_0", title: "in the lens", isLens: true };
  const spec = { map: { lens: { dataRef: "cooling_centers" }, layerRefs: [{ dataRef: "input_0", isPick: true }, inLens, { dataRef: "input_0", title: "outlines" }] } };
  await act(async () => { await canvas.playMapWith(JSON.stringify(spec)); });
  expect(tables()).toEqual(["input_0", "cooling_centers", "input_0", "input_0"]);
});

test("Delete removes the picked features and Escape clears the pick, while the body, not a field, has the keys", async () => {
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("remove");
  pickOnMap([0]);
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  // Escape clears the pick, and the map lights up nothing.
  fireEvent.keyDown(body(), { key: "Escape" });
  expect(screen.getByTestId("interaction-remove-picked")).toBeDisabled();
  await waitFor(() => expect(litUp()).toEqual([]));
  // Picked again, Delete removes it; handled here, the canvas neither deletes the node nor moves it.
  pickOnMap([0]);
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  expect(fireEvent.keyDown(body(), { key: "Delete" })).toBe(false);
  expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [119] }]);
  // Nothing picked: the node leaves Delete alone.
  expect(fireEvent.keyDown(body(), { key: "Delete" })).toBe(true);
});

test("a feature picked on the map shows its values as the log leaves them, and takes a value typed into its field, a number in a column of numbers", async () => {
  const raised = { op: "offset" as const, ids: [136], column: "height", value: 3 };
  const canvas = mountCanvas({ settings: { ...KEYED, edits: [raised] } });
  await canvas.playMap();
  await openAction("edit");
  pickOnMap([1]);
  const field = (await screen.findByTestId("interaction-field-height")) as HTMLInputElement;
  // 20 m as loaded, and 3 m more by the edit before.
  expect(field.value).toBe("23");
  // Text in a column of numbers is no value.
  fireEvent.change(field, { target: { value: "tall" } });
  expect(screen.getByTestId("interaction-form-submit")).toBeDisabled();
  fireEvent.change(field, { target: { value: "30" } });
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(canvas.settings()?.edits).toEqual([raised, { op: "set", ids: [136], column: "height", value: 30 }]);
});

test("a value typed into a field stays when the node draws again before its first edit, and Apply sets it", async () => {
  // The form kept its typed values only while nothing drew the node again:
  // with no edits yet, each draw handed the workbench a new empty list, and
  // its form started over on the loaded values. Focusing a field takes a lock
  // in the dataflow's room, which draws the node again at once.
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");
  pickOnMap([1]);
  const field = (await screen.findByTestId("interaction-field-height")) as HTMLInputElement;
  expect(field.value).toBe("20");
  fireEvent.change(field, { target: { value: "30" } });

  canvas.drawAgain();

  expect((screen.getByTestId("interaction-field-height") as HTMLInputElement).value).toBe("30");
  expect(screen.getByTestId("interaction-form-submit")).toBeEnabled();
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(canvas.settings()?.edits).toEqual([{ op: "set", ids: [136], column: "height", value: 30 }]);
});

test("the link taken off, the node drops the picks that came from the map, and says to link one", async () => {
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("remove");
  pickOnMap([2]);
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  canvas.unlink();
  expect(await screen.findByTestId("interaction-unlinked")).toHaveTextContent("Not linked to a map");
  expect(screen.queryByTestId("interaction-remove-picked")).toBeNull();
});

/**
 * A map as autk-map draws it, its camera where a run leaves it, its layers
 * drawn relative to *origin*, and its `fitBounds` (_support/autkMapFit).
 */
function fakeMap(origin: number[] = [1000, 2000]) {
  const camera: any = {
    eye: [0, 0, 10000],
    lookAt: [0, 0, 0],
    up: [0, 1, 0],
    getEye: () => [...camera.eye],
    getLookAt: () => [...camera.lookAt],
    getUp: () => [...camera.up],
    getFovyRadians: () => Math.PI / 4,
    getFar: () => 1e7,
    resize: jest.fn(),
  };
  camera.resetCamera = jest.fn((up: number[], lookAt: number[], eye: number[]) => {
    camera.up = [...up];
    camera.lookAt = [...lookAt];
    camera.eye = [...eye];
  });
  // autk-map's own reset, which puts the camera 10,000 units above the origin.
  const ownReset = jest.fn();
  return withFitBounds({
    camera,
    ownReset,
    renderer: { pixelWidth: 960, pixelHeight: 600 },
    canvas: { offsetWidth: 960, offsetHeight: 600 },
    // What its layers drew: 100 by 50 world units from the origin.
    layerManager: { layers: [{ position: new Float32Array([0, 0, 100, 50]), _dimension: 2 }], hasOrigin: true, origin },
    resetCamera: ownReset,
    requestRender: jest.fn(),
    updateRenderInfo: jest.fn(),
    destroy: jest.fn(),
  });
}

test("the map keeps the view it was zoomed to when an edit draws it again, a Remove at the layer's edge included, and after Commit edits", async () => {
  // Each draw makes a new map. A Remove at the layer's edge moves the middle
  // of the layer autk-map draws relative to: from the second map on, the
  // origin is 10 units east of the first's, and the camera moves with it.
  const origins = [[1000, 2000], [1010, 2000], [1010, 2000]];
  let made = 0;
  drawnMaps.make = () => fakeMap(origins[Math.min(made++, origins.length - 1)]);
  const canvas = mountCanvas();
  await canvas.playMap();
  // The first draw frames the layers.
  const first = grammarRuns[0].maps[0];
  expect(first.camera.resetCamera).toHaveBeenCalledTimes(1);
  expect(first.camera.resetCamera.mock.calls[0][1]).toEqual([50, 25, 0]);
  // The person zooms in.
  first.camera.lookAt = [120, -40, 0];
  first.camera.eye = [120, -40, 300];

  await openAction("remove");
  pickOnMap([1]);
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  fireEvent.click(screen.getByTestId("interaction-remove-picked"));
  await waitFor(() => expect(grammarRuns).toHaveLength(2));
  await waitFor(() => expect(grammarRuns[1].maps[0].camera.resetCamera).toHaveBeenCalled());
  const second = grammarRuns[1].maps[0];
  // Put back on the same ground, moved with the origin, not framed again.
  expect(second.camera.resetCamera).toHaveBeenCalledTimes(1);
  expect(second.camera.resetCamera).toHaveBeenCalledWith([0, 1, 0], [110, -40, 0], [110, -40, 300]);
  expect(second.ownReset).not.toHaveBeenCalled();

  // Commit edits: the node's run hands the map a new output, and the map's
  // own run draws it, where it was.
  canvas.feedMap({ path: "art-interaction-2", dataType: "outputs" });
  await canvas.playMap();
  await waitFor(() => expect(grammarRuns).toHaveLength(3));
  const third = grammarRuns[2].maps[0];
  expect(third.camera.resetCamera).toHaveBeenLastCalledWith([0, 1, 0], [110, -40, 0], [110, -40, 300]);
  expect(third.camera.getLookAt()).toEqual([110, -40, 0]);
  expect(third.ownReset).not.toHaveBeenCalled();
});

test("guard: a play after an edit's draw that failed draws the map at the view it was zoomed to before that edit", async () => {
  drawnMaps.make = () => fakeMap();
  const canvas = mountCanvas();
  await canvas.playMap();
  const first = grammarRuns[0].maps[0];
  first.camera.lookAt = [120, -40, 0];
  first.camera.eye = [120, -40, 300];
  await openAction("remove");
  pickOnMap([1]);
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  try {
    failedDraws.error = new Error("the layer could not be drawn");
    fireEvent.click(screen.getByTestId("interaction-remove-picked"));
    await waitFor(() => expect(showToast).toHaveBeenCalledWith(expect.stringContaining("the layer could not be drawn"), "error"));
  } finally {
    failedDraws.error = null;
  }
  await canvas.playMap();
  const last = grammarRuns[grammarRuns.length - 1].maps[0];
  expect(last).not.toBe(first);
  expect(last.camera.resetCamera).toHaveBeenLastCalledWith([0, 1, 0], [120, -40, 0], [120, -40, 300]);
  expect(last.ownReset).not.toHaveBeenCalled();
});

/** How many pixels wide and tall each map canvas is while it is on the page. */
const SIZE = 400;

/**
 * jsdom lays nothing out: each map canvas measures SIZE pixels square, at the
 * page's top left corner, while it is on the page, and nothing once it left
 * it, as a browser measures one. Returns what puts jsdom's measures back.
 */
function layOutCanvases(): () => void {
  const canvases = HTMLCanvasElement.prototype as any;
  const side = (canvas: HTMLCanvasElement) => (canvas.isConnected ? SIZE : 0);
  Object.defineProperty(canvases, "offsetWidth", { configurable: true, get() { return side(this); } });
  Object.defineProperty(canvases, "offsetHeight", { configurable: true, get() { return side(this); } });
  canvases.getBoundingClientRect = function (this: HTMLCanvasElement) {
    const s = side(this);
    return { x: 0, y: 0, left: 0, top: 0, right: s, bottom: s, width: s, height: s, toJSON: () => ({}) };
  };
  return () => {
    delete canvases.offsetWidth;
    delete canvases.offsetHeight;
    delete canvases.getBoundingClientRect;
  };
}

/** The square of the ground a map's canvas shows, in World Mercator metres: its side, and its bottom left corner. */
type Ground = { span: number; left: number; bottom: number };

/** What a map shows as it is drawn: a kilometre to a pixel. */
const WIDE: Ground = { span: SIZE * 1000, left: 0, bottom: 0 };

/**
 * A map as autk-map draws it, on the canvas its run made, looking straight
 * down on World Mercator metres: its origin at the canvas's bottom left
 * corner, a kilometre to a pixel, until `zoomTo` shows another square of the
 * ground, as the wheel does. Destroyed, it keeps its camera, and its
 * renderer the canvas's size as it was laid out, while its layer manager
 * lets its layers and its origin go, and reading the origin then throws, as
 * autk-map 5's map does.
 *
 * A layer loaded from a collection is added last to its layers, with its id,
 * type and features, and a layer removed leaves them; the positions skipped
 * in each layer are kept by its id, which the layer's `setSkipped` replaces,
 * as autk-map 5's vector layers do. The layer manager finds a document's
 * layer by its id (`searchByLayerId`), and the map's own `setSkipped` reaches
 * that layer's, as autk-map 5's does. Neither adds to a layer's set or
 * toggles a position in it. The map frames itself with autk-map 5's
 * `fitBounds` (_support/autkMapFit).
 */
function projectingMap() {
  const { span } = WIDE;
  const ground: Ground = { ...WIDE };
  let layers: any[] = [{ position: new Float32Array([0, 0, 100, 50]), _dimension: 2 }];
  let origin: number[] | undefined = [0, 0];
  let destroyed = false;
  const skipped: Record<string, number[]> = {};
  // The document's layers, each as autk-map 5's vector layer hides features, made as they are first found.
  const documentLayers = new Map<string, any>();
  const searchByLayerId = (id: string) => destroyed ? undefined : layers.find((layer) => layer.layerInfo?.id === id) ?? (
    documentLayers.get(id) ?? documentLayers.set(id, {
      layerInfo: { id },
      get skippedIds() {
        return [...(skipped[id] ?? [])];
      },
      setSkipped: jest.fn((positions: number[]) => {
        skipped[id] = [...new Set(positions)].sort((a, b) => a - b);
      }),
    }).get(id)
  );
  const camera: any = {
    eye: [span / 2, span / 2, 10000],
    lookAt: [span / 2, span / 2, 0],
    up: [0, 1, 0],
    getEye: () => [...camera.eye],
    getLookAt: () => [...camera.lookAt],
    getUp: () => [...camera.up],
    getFovyRadians: () => Math.PI / 4,
    getFar: () => 1e7,
    resize: jest.fn(),
    // Clip space, column by column: the ground shown across, from -1 to 1, both ways.
    getViewProjectionMatrix: () => [
      2 / ground.span, 0, 0, 0,
      0, 2 / ground.span, 0, 0,
      0, 0, 1, 0,
      -1 - (2 * ground.left) / ground.span, -1 - (2 * ground.bottom) / ground.span, 0, 1,
    ],
    // From the eye to the ground under a point of the canvas, at x and y from 0 to 1 from its bottom left.
    getWorldRayDirection: (x: number, y: number) => [
      ground.left + x * ground.span - camera.eye[0], ground.bottom + y * ground.span - camera.eye[1], -camera.eye[2],
    ],
  };
  camera.resetCamera = jest.fn((up: number[], lookAt: number[], eye: number[]) => {
    camera.up = [...up];
    camera.lookAt = [...lookAt];
    camera.eye = [...eye];
  });
  return withFitBounds({
    camera,
    /** Show *next* of the ground from now on. */
    zoomTo: (next: Ground) => {
      Object.assign(ground, next);
    },
    canvas: document.getElementById(`autk-grammar-map-${MAP}`),
    renderer: { pixelWidth: SIZE, pixelHeight: SIZE, cssWidth: SIZE, cssHeight: SIZE },
    layerManager: {
      get layers() {
        return layers;
      },
      get hasOrigin() {
        return origin !== undefined;
      },
      get origin() {
        if (!origin) throw new Error("Layer origin has not been initialized");
        return origin;
      },
      searchByLayerId,
    },
    // autk-map's highlight, #5dade2.
    style: { getHighlightColor: () => ({ r: 93, g: 173, b: 226 }) },
    loadCollection: jest.fn((id: string, { collection, type }: { collection: { features: any[] }; type?: string }) => {
      layers.push({ layerInfo: { id, typeLayer: type }, layerRenderInfo: {}, features: collection.features });
    }),
    removeLayer: jest.fn((id: string) => {
      const at = layers.findIndex((layer) => layer.layerInfo?.id === id);
      if (at >= 0) layers.splice(at, 1);
    }),
    setSkipped: jest.fn((id: string, positions: number[]) => searchByLayerId(id)?.setSkipped?.(positions)),
    skipped,
    resetCamera: jest.fn(),
    requestRender: jest.fn(),
    updateRenderInfo: jest.fn(),
    // autk-map 5's destroy: the layer manager's clear, a new empty list of
    // layers and no origin.
    destroy: jest.fn(() => {
      destroyed = true;
      layers = [];
      origin = undefined;
    }),
  });
}

/**
 * The layers loaded into *map* besides its document's: each with its id, type
 * and features. A map a later draw destroyed holds none, as autk-map 5's
 * does, which would say nothing of the tools: reading one fails.
 */
const loadedLayers = (map: any): any[] => {
  if (map.destroy?.mock?.calls?.length) throw new Error("a later draw destroyed this map: read the map it drew (lastMap())");
  return map.layerManager.layers.filter((layer: any) => layer.layerInfo);
};

/** The positions of the points *map*'s loaded points layers draw. */
const pointsOn = (map: any): number[][] =>
  loadedLayers(map)
    .filter((layer) => layer.layerInfo.typeLayer === "points")
    .flatMap((layer) => layer.features.map((feature: any) => feature.geometry.coordinates));

/** The lines *map*'s loaded line and area layers draw: each line's points, and each area's outer ring. */
const linesOn = (map: any): number[][][] =>
  loadedLayers(map)
    .filter((layer) => layer.layerInfo.typeLayer === "polylines" || layer.layerInfo.typeLayer === "polygons")
    .flatMap((layer) => layer.features.map((feature: any) => (feature.geometry.type === "Polygon" ? feature.geometry.coordinates[0] : feature.geometry.coordinates)));

/** A position in World Mercator metres, in whole kilometres: the map's own pixels here (a -0 read as 0). */
const km = (xy: readonly number[]) => xy.map((v) => Math.round(v / 1000) || 0);

/** Positions in the order of their x, then their y. */
const byPlace = (a: number[], b: number[]) => a[0] - b[0] || a[1] - b[1];

/** The map the stand-in grammar drew last. */
const lastMap = () => grammarRuns[grammarRuns.length - 1].maps[0];

/**
 * The map's element a Map Editor node works on, where the node hears the
 * pointer: its attributes say the mode, and the corners a drag moves.
 */
const editedMap = (): HTMLElement => {
  const element = screen.getByTestId("map-node").querySelector<HTMLElement>("[data-edit-mode]");
  if (!element) throw new Error("no Map Editor node works on the map");
  return element;
};

/** What lies over the map: every element of its node but its canvas and those that hold the canvas. Nothing, since the map draws the tools. */
const overTheMap = () => {
  const canvas = document.getElementById(`autk-grammar-map-${MAP}`) as HTMLElement;
  return Array.from(screen.getByTestId("map-node").querySelectorAll("*")).filter((element) => !element.contains(canvas));
};

/** The middles of buildings 136 and 200, in degrees. */
const MIDDLE_136: [number, number] = [1.5, 0.5];
const MIDDLE_200: [number, number] = [2.5, 0.5];

/**
 * A click on the map where it draws *lonLat*, with *shift* a shift-click: a
 * press and a release in place on the map's canvas, as a person makes one,
 * which a linked Map Editor node hears.
 */
function clickMap(lonLat: [number, number], shift = false) {
  const canvas = document.getElementById(`autk-grammar-map-${MAP}`) as HTMLCanvasElement;
  const [x, y] = toMercator(lonLat);
  const at = { bubbles: true, cancelable: true, button: 0, shiftKey: shift, clientX: Math.round(x / 1000), clientY: Math.round(SIZE - y / 1000) };
  act(() => {
    canvas.dispatchEvent(new MouseEvent("pointerdown", { ...at, buttons: 1 }));
    canvas.dispatchEvent(new MouseEvent("pointerup", { ...at, buttons: 0 }));
  });
}

/**
 * One step of a drag on the map: a press, a move or a release on the map's
 * canvas at *xy*, in the map's own pixels, the main button held while *held*,
 * shift with *shift* and alt with *alt*. Past the map's edge, it is on the
 * page around the map.
 */
function pointerOnMap(type: "pointerdown" | "pointermove" | "pointerup", [x, y]: [number, number], held: boolean, shift = false, alt = false) {
  const canvas = document.getElementById(`autk-grammar-map-${MAP}`) as HTMLCanvasElement;
  const under = x < 0 || y < 0 || x > SIZE || y > SIZE ? document.body : canvas;
  act(() => {
    under.dispatchEvent(
      new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, buttons: held ? 1 : 0, shiftKey: shift, altKey: alt, clientX: x, clientY: y }),
    );
  });
}

test("a building picked in Edit, clicked again in Remove while the map draws the Apply, is picked again, and a shift-click adds one and drops it", async () => {
  const putBack = layOutCanvases();
  let release = () => {};
  try {
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    const remove = () => screen.getByTestId("interaction-remove-picked");

    // Edit: a click on building 136 picks it, before any edit.
    await openAction("edit");
    const drawnFirst = document.getElementById(`autk-grammar-map-${MAP}`);
    clickMap(MIDDLE_136);
    const height = (await screen.findByTestId("interaction-field-height")) as HTMLInputElement;
    expect(height.value).toBe("20");

    // An Apply: the map draws the edit again, on a canvas of its own, and the
    // first one stays on the page meanwhile. The test holds that draw under way.
    heldDraws.until = new Promise<void>((resolve) => {
      release = () => resolve();
    });
    fireEvent.change(height, { target: { value: "99" } });
    fireEvent.click(screen.getByTestId("interaction-form-submit"));
    await waitFor(() => expect(grammarRuns).toHaveLength(2));
    expect(drawnFirst?.isConnected).toBe(true);

    // Back, then Remove: the new action starts with nothing picked, and a
    // click on the same building, while the map still draws, picks it again,
    // as the map's selection over the interaction edge.
    fireEvent.click(screen.getByTestId("interaction-back"));
    fireEvent.click(screen.getByTestId("interaction-action-remove"));
    expect(remove()).toBeDisabled();
    clickMap(MIDDLE_136);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 1 area"));
    const [selection] = canvas.interactionsOf(NODE);
    expect(selection.nodeId).toBe(MAP);
    expect(selection.details.autk_selection.data).toEqual([{ building_id: 136 }]);

    // The draw ends: the pick stays, and the new map lights it up.
    await act(async () => {
      release();
    });
    await waitFor(() => expect(litUp()).toEqual([1]));
    expect(remove()).toHaveTextContent("Remove 1 area");
    await waitFor(() => expect(drawnFirst?.isConnected).toBe(false));

    // A shift-click on building 200 adds it, and another drops it.
    clickMap(MIDDLE_200, true);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 2 areas"));
    clickMap(MIDDLE_200, true);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 1 area"));
    fireEvent.click(remove());
    expect(canvas.settings()?.edits).toEqual([
      { op: "set", ids: [136], column: "height", value: 99 },
      { op: "remove", ids: [136] },
    ]);
  } finally {
    release();
    putBack();
  }
});

/** The canvases in the map's node, in the page's order. */
const canvasesOnPage = () => Array.from(screen.getByTestId("map-node").querySelectorAll("canvas"));
/** Whether the page shows *canvas*: one a draw made is unseen until that draw is done. */
const isShown = (canvas: Element) => canvas.closest('[style*="visibility"]') === null;

/**
 * Follow the map's node from now on: the fewest canvases it showed at any
 * moment, as the page has them whenever a change of it is done.
 */
function fewestShown(): () => number {
  const node = screen.getByTestId("map-node");
  let fewest = Infinity;
  const look = () => {
    fewest = Math.min(fewest, Array.from(node.querySelectorAll("canvas")).filter(isShown).length);
  };
  look();
  new MutationObserver(look).observe(node, { childList: true, subtree: true, attributes: true });
  return () => fewest;
}

/** Remove building *id*, picked on the map, and wait until the map would draw that edit. */
async function removeBuilding(canvas: ReturnType<typeof mountCanvas>, id: number) {
  canvas.sendAsMap(editSelection([id], "building_id", "input_0"));
  await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
  fireEvent.click(screen.getByTestId("interaction-remove-picked"));
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 400));
  });
}

describe("while the map draws an edit", () => {
  let putBack = () => {};
  const held: Array<() => void> = [];
  /** Hold the draw that starts next under way, until the function returned is called. */
  const holdTheNextDraw = () => {
    heldDraws.until = new Promise<void>((resolve) => held.push(resolve));
    const release = held[held.length - 1];
    return () => act(async () => release());
  };
  beforeEach(() => {
    putBack = layOutCanvases();
    drawnMaps.make = projectingMap;
  });
  afterEach(() => {
    heldDraws.until = null;
    held.splice(0).forEach((release) => release());
    putBack();
  });

  /** The map played, with Remove open on its layer, and what was drawn first. */
  const played = async () => {
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("remove");
    return { canvas, first: canvasesOnPage()[0], before: lastMap() };
  };
  /** Which of *canvases* are on the page, by their places among them, in the page's order. */
  const onPage = (...canvases: Element[]) => canvasesOnPage().map((canvas) => canvases.indexOf(canvas));

  test("the map before it stays on the page, alive and out of reach, until the new one shows in its place, so no moment is without a map", async () => {
    const { canvas, first, before } = await played();
    const fewest = fewestShown();
    const letItEnd = holdTheNextDraw();
    await removeBuilding(canvas, 136);
    expect(grammarRuns).toHaveLength(2);

    // The draw under way: the first map as it was, which no pointer, key or
    // lookup of the map's element reaches, and the new one unseen over it.
    const second = document.getElementById(`autk-grammar-map-${MAP}`) as HTMLCanvasElement;
    expect(onPage(first, second)).toEqual([0, 1]);
    expect([first, second].map(isShown)).toEqual([true, false]);
    for (const one of [first, second]) expect(one.closest("[inert]")).not.toBeNull();
    expect(first.id).toBe(`autk-grammar-map-${MAP}--held`);
    expect(before.destroy).not.toHaveBeenCalled();

    // The draw done: the new map alone, and the first gone with its grammar.
    await letItEnd();
    await waitFor(() => expect(onPage(first, second)).toEqual([1]));
    expect(isShown(second)).toBe(true);
    expect(second.closest("[inert]")).toBeNull();
    expect(before.destroy).toHaveBeenCalledTimes(1);
    expect(grammarRuns.map(({ destroy }) => destroy.mock.calls.length)).toEqual([1, 0]);
    // Nothing of Curio's over it, then or before.
    expect(overTheMap()).toEqual([]);
    expect(fewest()).toBe(1);
  });

  test("and of the edits after it, the same map stays until the last of them shows, and each map drawn meanwhile goes unseen", async () => {
    const { canvas, first, before } = await played();
    const fewest = fewestShown();
    const letTheFirstEnd = holdTheNextDraw();
    await removeBuilding(canvas, 136);
    const letTheLastEnd = holdTheNextDraw();
    await removeBuilding(canvas, 200);
    expect(grammarRuns).toHaveLength(2);
    const unseen = grammarRuns[1];
    await letTheFirstEnd();
    await waitFor(() => expect(grammarRuns).toHaveLength(3));
    // Its grammar let go, which destroys the map it made.
    expect(unseen.destroy).toHaveBeenCalled();
    const last = document.getElementById(`autk-grammar-map-${MAP}`) as HTMLCanvasElement;
    expect(onPage(first, last)).toEqual([0, 1]);
    expect([first, last].map(isShown)).toEqual([true, false]);
    expect(before.destroy).not.toHaveBeenCalled();

    await letTheLastEnd();
    await waitFor(() => expect(onPage(first, last)).toEqual([1]));
    expect(isShown(last)).toBe(true);
    expect(before.destroy).toHaveBeenCalledTimes(1);
    expect(drawnIds()).toEqual([119]);
    expect(fewest()).toBe(1);
  });

  test("and that draw fails, the map before it goes too, and a play draws the edits", async () => {
    const { canvas, first, before } = await played();
    failedDraws.error = new Error("the layer could not be drawn");
    await removeBuilding(canvas, 136);
    await waitFor(() => expect(showToast).toHaveBeenCalledWith(expect.stringContaining("the layer could not be drawn"), "error"));
    await waitFor(() => expect(canvasesOnPage()).toEqual([]));
    expect(before.destroy).toHaveBeenCalledTimes(1);

    failedDraws.error = null;
    await canvas.playMap();
    expect(canvasesOnPage()).toHaveLength(1);
    expect(onPage(first)).toEqual([-1]);
    expect(isShown(canvasesOnPage()[0])).toBe(true);
    expect(drawnIds()).toEqual([119, 200]);
  });

  test("a play lets both maps go as it starts, and draws its own", async () => {
    const { canvas, first, before } = await played();
    const letTheEditEnd = holdTheNextDraw();
    await removeBuilding(canvas, 136);
    const unseen = grammarRuns[1];
    const letThePlayEnd = holdTheNextDraw();
    act(() => {
      void canvas.playMapWith(MAP_SPEC);
    });
    await letTheEditEnd();
    await waitFor(() => expect(grammarRuns).toHaveLength(3));
    expect(onPage(first)).toEqual([-1]);
    expect(isShown(canvasesOnPage()[0])).toBe(true);
    expect(before.destroy).toHaveBeenCalledTimes(1);
    expect(unseen.maps[0].destroy).toHaveBeenCalled();
    await letThePlayEnd();
    await waitFor(() => expect(canvas.runsOf(MAP)).toHaveLength(2));
    expect(canvasesOnPage()).toHaveLength(1);
    expect(drawnIds()).toEqual([119, 200]);
  });

  test("a node that leaves the page takes the map before it and the new one along", async () => {
    const { canvas, before } = await played();
    const letItEnd = holdTheNextDraw();
    await removeBuilding(canvas, 136);
    cleanup();
    expect(before.destroy).toHaveBeenCalledTimes(1);
    await letItEnd();
    await waitFor(() => expect(grammarRuns[1].destroy).toHaveBeenCalled());
  });

  test("a line just added stays as its tools drew it, until the map whose layer has it shows", async () => {
    nodeInput.current = NETWORK;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    const before = lastMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    // Away from every corner, so neither end snaps to one.
    const line: [number, number][] = [[0.5, 2.5], [1, 3]];
    for (const end of line) clickMap(end);
    fireEvent.keyDown(document.body, { key: "Enter" });
    fireEvent.click(within(await screen.findByTestId("interaction-field-f_type")).getByLabelText("sidewalk"));
    const letItEnd = holdTheNextDraw();
    fireEvent.click(screen.getByTestId("interaction-form-submit"));
    expect(canvas.settings()?.edits).toEqual([expect.objectContaining({ op: "add", id: 5 })]);
    await waitFor(() => expect(grammarRuns).toHaveLength(2));
    const drawnByTheTools = (map: any) => linesOn(map).map((one) => one.map(km));
    await waitFor(() => expect(drawnByTheTools(before)).toContainEqual(inKm(line)));

    await letItEnd();
    await waitFor(() => expect(before.destroy).toHaveBeenCalled());
    // The layer has it now, a fifth line, and the tools draw nothing of it.
    expect(drawnIds()).toHaveLength(5);
    expect(drawnByTheTools(lastMap())).not.toContainEqual(inKm(line));
  });
});

/**
 * Building 119 in one part, building 136 in two side by side, as an OSM
 * building of several parts is, both its rows holding its id, then building
 * 200: positions 0, 1 and 2, and 3.
 */
const PARTED = {
  type: "FeatureCollection",
  features: [
    [119, 0, 1],
    [136, 1, 1.5],
    [136, 1.5, 2],
    [200, 2, 3],
  ].map(([id, west, east], i) => ({
    type: "Feature",
    geometry: { type: "Polygon", coordinates: [[[west, 0], [east, 0], [east, 1], [west, 1], [west, 0]]] },
    properties: { building_id: id, height: 10 * (i + 1) },
  })),
};

/** The middles of building 119, of building 136's first part, and of building 200, in degrees. */
const MIDDLE_ONE_PART: [number, number] = [0.5, 0.5];
const MIDDLE_FIRST_PART: [number, number] = [1.25, 0.5];
const MIDDLE_LAST: [number, number] = [2.5, 0.5];

test("picks of a building in two parts and of others are lit by the map alone, and a plain click replaces the pick", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    const remove = () => screen.getByTestId("interaction-remove-picked");
    await openAction("remove");

    // A click on building 136 picks it: the map lights both its parts.
    clickMap(MIDDLE_FIRST_PART);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 1 area"));
    await waitFor(() => expect(litUp()).toEqual([1, 2]));
    // With Autark's own highlight: nothing lies over the map for a pick.
    expect(overTheMap()).toEqual([]);

    // A shift-click adds building 119, listed before it.
    clickMap(MIDDLE_ONE_PART, true);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 2 areas"));
    await waitFor(() => expect(litUp()).toEqual([0, 1, 2]));
    expect(overTheMap()).toEqual([]);

    // A plain click on building 200 replaces the pick.
    clickMap(MIDDLE_LAST);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 1 area"));
    await waitFor(() => expect(litUp()).toEqual([3]));
    expect(canvas.interactionsOf(NODE)[0].details.autk_selection.data).toEqual([{ building_id: 200 }]);
    expect(overTheMap()).toEqual([]);
  } finally {
    putBack();
  }
});

test("a play of the map drops the pick made on it, and after an Apply lights nothing just edited", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    const remove = () => screen.getByTestId("interaction-remove-picked");

    // Remove: a click picks building 136, which the map lights.
    await openAction("remove");
    clickMap(MIDDLE_FIRST_PART);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 1 area"));
    await waitFor(() => expect(litUp()).toEqual([1, 2]));

    // Played, the map draws anew without the pick it made, and the node
    // picks nothing either.
    await canvas.playMap();
    await waitFor(() => expect(remove()).toBeDisabled());
    await waitFor(() => expect(litUp()).toEqual([]));

    // Edit: a click picks building 136 again and a height is applied, which
    // the map draws as a preview, keeping the pick to edit again.
    fireEvent.click(screen.getByTestId("interaction-back"));
    fireEvent.click(screen.getByTestId("interaction-action-edit"));
    clickMap(MIDDLE_FIRST_PART);
    const height = (await screen.findByTestId("interaction-field-height")) as HTMLInputElement;
    const drawn = grammarRuns.length;
    fireEvent.change(height, { target: { value: "99" } });
    fireEvent.click(screen.getByTestId("interaction-form-submit"));
    await waitFor(() => expect(canvas.settings()?.edits).toEqual([{ op: "set", ids: [136], column: "height", value: 99 }]));
    await waitFor(() => expect(grammarRuns).toHaveLength(drawn + 1));
    await waitFor(() => expect(litUp()).toEqual([1, 2]));

    // Played again: nothing is picked, and what was just edited is not lit.
    await canvas.playMap();
    await waitFor(() => expect(litUp()).toEqual([]));
    await waitFor(() => expect(screen.queryByTestId("interaction-field-height")).toBeNull());
  } finally {
    putBack();
  }
});

test("an action makes the layer it works on the layer the map picks on, with Show only this layer off", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    const map = grammarRuns[grammarRuns.length - 1].maps[0];

    await openAction("remove");
    await waitFor(() => expect(map.updateRenderInfo).toHaveBeenCalledWith("input_0", { isClick: true }, { keepSelection: true }));
  } finally {
    putBack();
  }
});

test("Add on a layer of areas draws the shape being drawn and its corners as layers of the Autark map, and Escape takes them off", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    await mountCanvas().playMap();
    const map = lastMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));

    // Three clicks: the map draws the line so far through them, and their corners.
    const clicked: [number, number][] = [[0.5, 1.5], [1.5, 1.5], [1.5, 2.5]];
    for (const corner of clicked) clickMap(corner);
    const corners = clicked.map((corner) => km(toMercator(corner)));
    await waitFor(() => expect(pointsOn(map).map(km).sort(byPlace)).toEqual([...corners].sort(byPlace)));
    expect(linesOn(map).map((line) => line.map(km))).toContainEqual(corners);
    expect(overTheMap()).toEqual([]);

    // Escape gives the shape up: the map draws none of the tools.
    fireEvent.keyDown(document.body, { key: "Escape" });
    await waitFor(() => expect(loadedLayers(map)).toEqual([]));
  } finally {
    putBack();
  }
});

test("Move points draws a building's corners, midpoints and shape as layers of the map, skipped in its own layer, and a drag from a corner reshapes it", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    clickMap(MIDDLE_136);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    const map = lastMap();
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "reshape"));

    // Building 136's corners and midpoints are points the map draws, in its
    // highlight, and its outline a line, while its own layer skips it: drawn
    // second, at position 1.
    const corners: [number, number][] = [[1, 0], [2, 0], [2, 1], [1, 1]];
    const midpoints: [number, number][] = [[1.5, 0], [2, 0.5], [1.5, 1], [1, 0.5]];
    const handles = [...corners, ...midpoints].map((xy) => km(toMercator(xy))).sort(byPlace);
    await waitFor(() => expect(pointsOn(map).map(km).sort(byPlace)).toEqual(handles));
    const ring = [...corners, corners[0]].map((xy) => km(toMercator(xy)));
    expect(linesOn(map).map((line) => line.map(km))).toContainEqual(ring);
    // Where the layer draws it comes once the map has read back the rows it drew.
    await waitFor(() => expect(map.skipped.input_0).toEqual([1]));
    expect(map.updateRenderInfo).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ color: { r: 93, g: 173, b: 226 } }));
    expect(overTheMap()).toEqual([]);

    // Its element lists the corners where the map shows them, in the map's own pixels.
    expect(editedMap()).toHaveAttribute("data-map-width", String(SIZE));
    expect(editedMap()).toHaveAttribute("data-map-height", String(SIZE));
    const listed = JSON.parse(editedMap().getAttribute("data-corners") ?? "[]");
    expect(listed.map((c: any) => [c.ring, c.index])).toEqual([[0, 0], [0, 1], [0, 2], [0, 3]]);
    const [cx, cy] = toMercator([2, 1]);
    expect(listed[2].x).toBeCloseTo(cx / 1000, 0);
    expect(listed[2].y).toBeCloseTo(SIZE - cy / 1000, 0);

    // A drag from that corner: while it lasts, the map draws the building
    // with the corner moved, and its layer still skips it.
    const from: [number, number] = [Math.round(listed[2].x), Math.round(listed[2].y)];
    const to: [number, number] = [from[0] + 20, from[1] - 15];
    const moved = [...ring];
    moved[2] = [to[0], SIZE - to[1]];
    pointerOnMap("pointerdown", from, true);
    pointerOnMap("pointermove", to, true);
    await waitFor(() => expect(linesOn(map).map((line) => line.map(km))).toContainEqual(moved));
    expect(map.skipped.input_0).toEqual([1]);
    expect(canvas.settings()?.edits ?? []).toEqual([]);

    // Let go: the reshape is an edit, and the map drawn with it skips the
    // building in its layer again while Move points is on.
    const drawn = grammarRuns.length;
    pointerOnMap("pointerup", to, false);
    const edits = canvas.settings()?.edits ?? [];
    expect(edits).toEqual([expect.objectContaining({ op: "geometry", ids: [136] })]);
    expect((edits[0] as any).geometry.coordinates[0].map((xy: [number, number]) => km(toMercator(xy)))).toEqual(moved);
    await waitFor(() => expect(grammarRuns).toHaveLength(drawn + 1));
    const next = lastMap();
    await waitFor(() => expect(pointsOn(next).map(km)).toContainEqual(moved[2]));
    await waitFor(() => expect(next.skipped.input_0).toEqual([1]));

    // Pan: the tools leave the map, and the building is drawn by its layer again.
    fireEvent.click(screen.getByTestId("interaction-pan"));
    await waitFor(() => expect(loadedLayers(next)).toEqual([]));
    expect(next.skipped.input_0).toEqual([]);
    expect(editedMap()).toHaveAttribute("data-corners", "[]");
  } finally {
    putBack();
  }
});

/**
 * Building 119 in one part, building 136 in two with a gap between them,
 * then building 200: positions 0, 1 and 2, and 3. Each part holds its
 * building's building_id and an osm_id of its own, as OSM's building parts
 * do, the first part its building's own.
 */
const OSM_PARTED = {
  type: "FeatureCollection",
  features: [
    [119, 119, 0, 1],
    [136, 136, 1, 1.4],
    [136, 1361, 1.6, 2],
    [200, 200, 2, 3],
  ].map(([id, osm, west, east], i) => ({
    type: "Feature",
    geometry: { type: "Polygon", coordinates: [[[west, 0], [east, 0], [east, 1], [west, 1], [west, 0]]] },
    properties: { building_id: id, osm_id: osm, height: 10 * (i + 1) },
  })),
};

/** The corners of building 136's two parts, in degrees, and the middle of each. */
const PART_ONE: [number, number][] = [[1, 0], [1.4, 0], [1.4, 1], [1, 1]];
const PART_TWO: [number, number][] = [[1.6, 0], [2, 0], [2, 1], [1.6, 1]];
const MIDDLE_PART_ONE: [number, number] = [1.2, 0.5];
const MIDDLE_PART_TWO: [number, number] = [1.8, 0.5];

/** A ring of corners closed, its first corner again at its end. */
const closedRing = (ring: [number, number][]) => [...ring, ring[0]];

/** The midpoint of each side of a closed ring of corners. */
const midpointsOf = (ring: [number, number][]): [number, number][] =>
  ring.map(([x, y], k) => {
    const [nx, ny] = ring[(k + 1) % ring.length];
    return [(x + nx) / 2, (y + ny) / 2];
  });

/** Positions in degrees, in whole kilometres of the map. */
const inKm = (points: readonly number[][]) => points.map((xy) => km(toMercator(xy as [number, number])));

/** Where the map shows a position in degrees, in its own pixels. */
const onScreen = (lonLat: [number, number]): [number, number] => {
  const [x, y] = toMercator(lonLat);
  return [Math.round(x / 1000), Math.round(SIZE - y / 1000)];
};

/** The shape of each row of building *id* the map drew last, by the row's osm_id. */
const drawnPartsOf = (id: number): Record<string, any> =>
  Object.fromEntries(
    (grammarRuns[grammarRuns.length - 1]?.spec?.data ?? [])
      .flatMap((source: any) => source?.geojsonObject?.features ?? [])
      .filter((feature: any) => feature?.properties?.building_id === id)
      .map((feature: any) => [String(feature.properties.osm_id), feature.geometry]),
  );

test("Move points on a building of two parts, each with its own osm_id, draws the corners of both, and a drag of the second part's corner redraws that part alone, named by its osm_id", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = OSM_PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    clickMap(MIDDLE_PART_ONE);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    const map = lastMap();
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "reshape"));

    // The corners and midpoints of both parts are points the map draws, and
    // each part's outline a line, while the building's layer skips both its
    // rows, drawn second and third.
    const handles = inKm([...PART_ONE, ...midpointsOf(PART_ONE), ...PART_TWO, ...midpointsOf(PART_TWO)]).sort(byPlace);
    await waitFor(() => expect(pointsOn(map).map(km).sort(byPlace)).toEqual(handles));
    const outlines = (on = map) => linesOn(on).map((line) => line.map(km));
    expect(outlines()).toContainEqual(inKm(closedRing(PART_ONE)));
    expect(outlines()).toContainEqual(inKm(closedRing(PART_TWO)));
    await waitFor(() => expect(map.skipped.input_0).toEqual([1, 2]));
    expect(overTheMap()).toEqual([]);

    // Its element lists each corner with its part, the building's rows in
    // the layer's order, and its ring and index in that part.
    const listed = JSON.parse(editedMap().getAttribute("data-corners") ?? "[]");
    expect(listed.map((c: any) => [c.part, c.ring, c.index])).toEqual([
      [0, 0, 0], [0, 0, 1], [0, 0, 2], [0, 0, 3],
      [1, 0, 0], [1, 0, 1], [1, 0, 2], [1, 0, 3],
    ]);

    // A drag from the second part's corner at (2, 1): while it lasts, the map
    // draws that part with the corner moved and the first part as it was.
    const corner = listed[6];
    const from: [number, number] = [Math.round(corner.x), Math.round(corner.y)];
    const to: [number, number] = [from[0] + 20, from[1] - 15];
    const moved = inKm(closedRing(PART_TWO));
    moved[2] = [to[0], SIZE - to[1]];
    pointerOnMap("pointerdown", from, true);
    pointerOnMap("pointermove", to, true);
    await waitFor(() => expect(outlines()).toContainEqual(moved));
    expect(outlines()).toContainEqual(inKm(closedRing(PART_ONE)));
    expect(canvas.settings()?.edits ?? []).toEqual([]);

    // Let go: one edit, of the second part alone, named by the building's id
    // and the part's own osm_id, in the list as such.
    const drawn = grammarRuns.length;
    pointerOnMap("pointerup", to, false);
    const edits = canvas.settings()?.edits ?? [];
    expect(edits).toEqual([expect.objectContaining({ op: "geometry", where: "building_id == 136 and osm_id == 1361" })]);
    expect(edits[0]).not.toHaveProperty("ids");
    expect(inKm((edits[0] as any).geometry.coordinates[0])).toEqual(moved);
    expect(document.querySelector('[data-edit-op="geometry"]')).toHaveTextContent("Redraw where building_id == 136 and osm_id == 1361");

    // The map draws the edit: the first part keeps its shape, the second is reshaped.
    await waitFor(() => expect(grammarRuns).toHaveLength(drawn + 1));
    const parts = drawnPartsOf(136);
    expect(parts["136"]).toEqual({ type: "Polygon", coordinates: [closedRing(PART_ONE)] });
    expect(inKm(parts["1361"].coordinates[0])).toEqual(moved);
  } finally {
    putBack();
  }
});

test("Move whole area on a building of two parts moves both by the same offset, each keeping its shape, as one edit per part in one change", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = OSM_PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    clickMap(MIDDLE_PART_ONE);
    fireEvent.click(await screen.findByTestId("interaction-move"));
    const map = lastMap();
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "move"));

    // A shift-drag from inside the first part, 20 pixels east and 15 north:
    // while it lasts, the map draws both parts moved.
    const from = onScreen(MIDDLE_PART_ONE);
    const to: [number, number] = [from[0] + 20, from[1] - 15];
    const shiftedRing = (ring: [number, number][]) => inKm(closedRing(ring)).map(([x, y]) => [x + 20, y + 15]);
    const outlines = () => linesOn(map).map((line) => line.map(km));
    pointerOnMap("pointerdown", from, true, true);
    pointerOnMap("pointermove", to, true, true);
    await waitFor(() => expect(outlines()).toContainEqual(shiftedRing(PART_ONE)));
    expect(outlines()).toContainEqual(shiftedRing(PART_TWO));
    expect(canvas.settings()?.edits ?? []).toEqual([]);

    // Let go: an edit for each part, named by its own osm_id, each part
    // moved by the same offset and keeping its shape.
    pointerOnMap("pointerup", to, false, true);
    const edits = (canvas.settings()?.edits ?? []) as any[];
    expect(edits).toEqual([
      expect.objectContaining({ op: "geometry", where: "building_id == 136 and osm_id == 136" }),
      expect.objectContaining({ op: "geometry", where: "building_id == 136 and osm_id == 1361" }),
    ]);
    expect(edits.map((edit) => inKm(edit.geometry.coordinates[0]))).toEqual([shiftedRing(PART_ONE), shiftedRing(PART_TWO)]);
    const offsets = edits.flatMap((edit, k) => {
      const before = closedRing([PART_ONE, PART_TWO][k]);
      return edit.geometry.coordinates[0].map(([x, y]: number[], i: number) => [x - before[i][0], y - before[i][1]]);
    });
    for (const [dx, dy] of offsets) {
      expect(dx).toBeCloseTo(offsets[0][0], 9);
      expect(dy).toBeCloseTo(offsets[0][1], 9);
    }
    // One change: one entry in the node's Provenance drawer.
    expect(canvas.runsOf(NODE)).toEqual([
      expect.objectContaining({
        kind: "edit",
        label: "Redraw where building_id == 136 and osm_id == 136; Redraw where building_id == 136 and osm_id == 1361",
      }),
    ]);
  } finally {
    putBack();
  }
});

test("Add a part on a building of two parts joins the part the building was picked by, and the other part keeps its shape", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = OSM_PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    // Building 136 picked by a click on its second part.
    clickMap(MIDDLE_PART_TWO);
    fireEvent.click(await screen.findByTestId("interaction-add-part"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));

    // A triangle drawn north of it, ended with Enter.
    const triangle: [number, number][] = [[1.65, 1.3], [1.95, 1.3], [1.8, 1.7]];
    for (const corner of triangle) clickMap(corner);
    const drawn = grammarRuns.length;
    fireEvent.keyDown(document.body, { key: "Enter" });

    // One edit, of the second part alone: it and the triangle.
    const edits = (canvas.settings()?.edits ?? []) as any[];
    expect(edits).toEqual([expect.objectContaining({ op: "geometry", where: "building_id == 136 and osm_id == 1361" })]);
    expect(edits[0]).not.toHaveProperty("ids");
    expect(edits[0].geometry.type).toBe("MultiPolygon");
    expect(edits[0].geometry.coordinates[0]).toEqual([closedRing(PART_TWO)]);
    expect(inKm(edits[0].geometry.coordinates[1][0])).toEqual(inKm(closedRing(triangle)));

    // The map draws the edit: the first part as it was.
    await waitFor(() => expect(grammarRuns).toHaveLength(drawn + 1));
    expect(drawnPartsOf(136)["136"]).toEqual({ type: "Polygon", coordinates: [closedRing(PART_ONE)] });

    // The second part is two shapes now, the first still one: Move points' hint says how to take one away.
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    checkFor("the hint does not say that an alt-click takes a part away", () =>
      expect(screen.getByText(/^Drag its points on the map\./)).toHaveTextContent("alt-click a point to delete it, or inside a part to remove that part."),
    );
  } finally {
    putBack();
  }
});

/**
 * Fails with *message* unless *ok*: a plain sentence of what is wrong, where
 * an expect would show only the values it compared.
 */
function must(ok: unknown, message: string): asserts ok {
  if (!ok) throw new Error(message);
}

/** The words of each option of the menu *select*, in its order. */
const optionTexts = (select: HTMLSelectElement) => Array.from(select.options).map((option) => option.textContent);

/** Picks the option of the menu *select* that reads *label*, as a person picks one. */
function choose(select: HTMLSelectElement, label: string) {
  const option = Array.from(select.options).find((o) => o.textContent === label);
  must(option, `The menu offers no option that reads ${JSON.stringify(label)}: it offers ${JSON.stringify(optionTexts(select))}.`);
  fireEvent.change(select, { target: { value: option.value } });
}

/** The form's parts menu, or null when it has none. */
const partsMenu = () => screen.queryByTestId("interaction-parts-menu") as HTMLSelectElement | null;

/** The form's field of the property *name*. */
const fieldOf = (name: string) => screen.getByTestId(`interaction-field-${name}`) as HTMLInputElement;

/** The form's cell of the property *name*: its field's row in the value column. */
function cellOf(name: string): HTMLElement {
  const cell = fieldOf(name).closest<HTMLElement>("[data-field]");
  must(cell, `The field of ${name} sits in no cell of the form.`);
  return cell;
}

/** The properties of each row of building *id* the map drew last, in the layer's order. */
const drawnRowsOf = (id: number): Record<string, unknown>[] =>
  (grammarRuns[grammarRuns.length - 1]?.spec?.data ?? [])
    .flatMap((source: any) => source?.geojsonObject?.features ?? [])
    .filter((feature: any) => feature?.properties?.building_id === id)
    .map((feature: any) => feature.properties);

test("a building of two parts, each with its own osm_id, opens on all its parts: a property they differ in is empty and lists their values, osm_id cannot be changed, and a value typed goes to both parts", async () => {
  nodeInput.current = OSM_PARTED;
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");

  // Building 136 picked on the map: its parts are 20 and 30 m tall, so its
  // height is empty, and a note beside it lists both.
  pickOnMap([1]);
  const height = (await screen.findByTestId("interaction-field-height")) as HTMLInputElement;
  must(
    height.value === "",
    `The form shows the height of building 136's first part, ${JSON.stringify(height.value)}, as the building's: its two parts are 20 and 30 m tall.`,
  );
  const listed = screen.queryByTestId("interaction-mixed-height");
  must(
    listed?.textContent === "2 values: 20, 30",
    `No note beside the empty height lists the two parts' heights as "2 values: 20, 30": the note reads ${JSON.stringify(listed?.textContent ?? null)}.`,
  );

  // The parts menu, on all of them; then each part, named by its osm_id and
  // the values it differs in.
  const menu = partsMenu();
  must(menu, "There is no parts menu: the form of building 136, of two parts, works on its first part alone.");
  expect(menu).toHaveAccessibleName("Parts");
  expect(optionTexts(menu)).toEqual(["All 2 parts", "osm_id 136, height 20", "osm_id 1361, height 30"]);
  expect(menu.selectedOptions[0]?.textContent).toBe("All 2 parts");

  // osm_id, which tells the parts apart, is shown, and nothing takes a value for it.
  must(
    screen.queryByTestId("interaction-field-osm_id") === null,
    "osm_id, which tells building 136's parts apart, is a field a value can be typed into, showing its first part's.",
  );
  expect(screen.getByTestId("interaction-fixed-osm_id")).toHaveTextContent(/^2 values, cannot be changed$/);

  // Nothing typed: no property is asked for, Apply is off, and a click on it
  // writes nothing.
  expect(screen.queryByText(/is required/)).toBeNull();
  expect(screen.getByTestId("interaction-form-submit")).toBeDisabled();
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(canvas.settings()?.edits ?? []).toEqual([]);

  // A height typed goes to both parts: one edit, by the building's id.
  fireEvent.change(height, { target: { value: "25" } });
  expect(screen.queryByText(/is required/)).toBeNull();
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(canvas.settings()?.edits).toEqual([{ op: "set", ids: [136], column: "height", value: 25 }]);
  await waitFor(() => expect(drawnRowsOf(136).map((row) => [row.osm_id, row.height])).toEqual([[136, 25], [1361, 25]]));

  // The parts are as tall now: the field shows their height, no note lists
  // it, and the menu names each part by its osm_id alone.
  await waitFor(() => expect(fieldOf("height").value).toBe("25"));
  expect(screen.queryByTestId("interaction-mixed-height")).toBeNull();
  const after = partsMenu();
  must(after, "The parts menu left the form after an Apply on all the parts of building 136.");
  expect(optionTexts(after)).toEqual(["All 2 parts", "osm_id 136", "osm_id 1361"]);
});

/** OSM_PARTED with building 136's first part holding no height, as OpenStreetMap leaves a part. */
const OSM_PARTED_NO_HEIGHT = {
  ...OSM_PARTED,
  features: OSM_PARTED.features.map((feature) => (feature.properties.osm_id === 136
    ? { ...feature, properties: { building_id: 136, osm_id: 136 } }
    : feature)),
};

test("a part of a buildings layer with no height shows the height the map draws it at, 6 m, marked as the default, and keeps none", async () => {
  // Handed on as buildings, to the node and to its map.
  const buildings = { dataType: "geodataframe", data: OSM_PARTED_NO_HEIGHT, layerType: "buildings" };
  inputsByPath.current = { [LOADED.path]: buildings, [COMMITTED.path]: buildings };
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");

  // Building 136 picked: its parts are 6 m by default and 30 m tall, so its
  // height is empty, and the note lists the default, marked.
  pickOnMap([1]);
  const height = (await screen.findByTestId("interaction-field-height")) as HTMLInputElement;
  must(height.value === "", `The form shows the height ${JSON.stringify(height.value)} for building 136's two parts.`);
  const listed = screen.queryByTestId("interaction-mixed-height");
  must(
    listed?.textContent === "2 values: 6 (default), 30",
    `No note lists building 136's heights as "2 values: 6 (default), 30": the note reads ${JSON.stringify(listed?.textContent ?? null)}.`,
  );
  const menu = partsMenu();
  must(menu, "There is no parts menu: the form of building 136, of two parts, works on its first part alone.");
  expect(optionTexts(menu)).toEqual(["All 2 parts", "osm_id 136, height 6 (default)", "osm_id 1361, height 30"]);

  // The part with no height chosen: its field holds none, and shows the
  // default, marked, in its place.
  choose(menu, "osm_id 136, height 6 (default)");
  await waitFor(() => expect(fieldOf("height").placeholder).toBe("6 (default)"));
  expect(fieldOf("height").value).toBe("");
  // Nothing typed: Apply is off, and nothing is written.
  expect(screen.getByTestId("interaction-form-submit")).toBeDisabled();
  expect(canvas.settings()?.edits ?? []).toEqual([]);

  // The part with a height chosen: its own, and no default.
  choose(menu, "osm_id 1361, height 30");
  await waitFor(() => expect(fieldOf("height").value).toBe("30"));
  expect(fieldOf("height").placeholder).toBe("");
});

/**
 * OSM_PARTED with building 136's second part holding no height, only
 * building:levels: 4, which a map draws 13.6 m tall.
 */
const OSM_PARTED_BY_LEVELS = {
  ...OSM_PARTED,
  features: OSM_PARTED.features.map((feature) => (feature.properties.osm_id === 1361
    ? { ...feature, properties: { building_id: 136, osm_id: 1361, "building:levels": 4 } }
    : feature)),
};

test("edits apply to a buildings layer as the data holds it, as the node's run applies them: a part with only building:levels keeps no height a scale doubles, and is drawn, counted and shown at its levels' 13.6 m", async () => {
  // Handed on as buildings, to the node and to its map.
  const buildings = { dataType: "geodataframe", data: OSM_PARTED_BY_LEVELS, layerType: "buildings" };
  inputsByPath.current = { [LOADED.path]: buildings, [COMMITTED.path]: buildings };
  // Every building's height doubled, as the node's code holds it.
  const canvas = mountCanvas({ settings: { ...KEYED, edits: [{ op: "scale", ids: [119, 136, 200], column: "height", value: 2 }] } });
  await canvas.playMap();

  // The map draws building 136 as the run hands it on: its first part
  // doubled, its second as tall as its levels make it, 4 at 3.4 m.
  await waitFor(() => expect(drawnRowsOf(136).map((row) => [row.osm_id, row.height])).toEqual([[136, 40], [1361, 4 * 3.4]]));
  // The node counts the rows the run changes: three, not the part with only its levels.
  expect(screen.getByTestId("interaction-counts")).toHaveTextContent("0 removed, 3 changed");

  // Building 136 picked: the form shows its parts as the map draws them.
  await openAction("edit");
  pickOnMap([1]);
  await screen.findByTestId("interaction-field-height");
  const listed = screen.queryByTestId("interaction-mixed-height");
  must(
    listed?.textContent === "2 values: 40, 13.6",
    `No note lists building 136's heights as "2 values: 40, 13.6": the note reads ${JSON.stringify(listed?.textContent ?? null)}.`,
  );
});

/** OSM_PARTED with each row's levels too: 2, then 3 and 4 for building 136's parts, then 5. */
const OSM_PARTED_LEVELS = {
  ...OSM_PARTED,
  features: OSM_PARTED.features.map((feature, i) => ({ ...feature, properties: { ...feature.properties, levels: i + 2 } })),
};

test("a value typed in the form of all the parts of a building goes to its own property alone: another they differ in stays empty, asks for nothing, and keeps each part's value", async () => {
  nodeInput.current = OSM_PARTED_LEVELS;
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");

  // Building 136 picked on the map: its parts differ in height, 20 and 30,
  // and in levels, 3 and 4, which every row fills.
  pickOnMap([1]);
  await screen.findByTestId("interaction-field-height");
  const levels = fieldOf("levels");
  must(
    levels.value === "",
    `The form shows the levels of building 136's first part, ${JSON.stringify(levels.value)}, as the building's: its two parts have 3 and 4 levels.`,
  );
  expect(screen.getByTestId("interaction-mixed-levels")).toHaveTextContent(/^2 values: 3, 4$/);
  expect(fieldOf("height").value).toBe("");
  expect(screen.getByTestId("interaction-mixed-height")).toHaveTextContent(/^2 values: 20, 30$/);
  const menu = partsMenu();
  must(menu, "There is no parts menu: the form of building 136, of two parts, works on its first part alone.");
  expect(optionTexts(menu)).toEqual(["All 2 parts", "osm_id 136, height 20, levels 3", "osm_id 1361, height 30, levels 4"]);

  // Only a height typed: levels, left empty, asks for nothing and is not
  // written, so each part keeps its own.
  fireEvent.change(fieldOf("height"), { target: { value: "25" } });
  expect(screen.queryByText(/is required/)).toBeNull();
  expect(screen.getByTestId("interaction-form-submit")).toBeEnabled();
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(canvas.settings()?.edits).toEqual([{ op: "set", ids: [136], column: "height", value: 25 }]);
  await waitFor(() => expect(drawnRowsOf(136).map((row) => [row.height, row.levels])).toEqual([[25, 3], [25, 4]]));

  // The parts differ in levels still: that field stays empty with both listed.
  await waitFor(() => expect(fieldOf("height").value).toBe("25"));
  expect(fieldOf("levels").value).toBe("");
  expect(screen.getByTestId("interaction-mixed-levels")).toHaveTextContent(/^2 values: 3, 4$/);
  const after = partsMenu();
  must(after, "The parts menu left the form after an Apply on all the parts of building 136.");
  expect(optionTexts(after)).toEqual(["All 2 parts", "osm_id 136, levels 3", "osm_id 1361, levels 4"]);
});

/**
 * OSM_PARTED with each row's name and kind: building 136's parts are named
 * apart, a tower and a podium, and kinds repeat, so the form offers them in a
 * menu.
 */
const OSM_PARTED_KINDS = {
  ...OSM_PARTED,
  features: OSM_PARTED.features.map((feature, i) => ({
    ...feature,
    properties: {
      ...feature.properties,
      name: ["Garden Court", "Presidential Towers T1", "Presidential Towers T4", "Union Station"][i],
      kind: ["house", "tower", "podium", "house"][i],
    },
  })),
};

test("on all the parts of a building, a menu they differ in shows no choice, each note sits under its field, which keeps a field's whole width, and a choice goes to every part", async () => {
  nodeInput.current = OSM_PARTED_KINDS;
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");
  pickOnMap([1]);
  await screen.findByTestId("interaction-field-height");

  // kind, a menu: building 136's parts are a tower and a podium, so it shows
  // no choice, and "(empty)" stays the choice of no kind.
  const kind = screen.getByTestId("interaction-field-kind") as HTMLSelectElement;
  must(
    kind.selectedOptions[0]?.textContent === "",
    `The kind menu of building 136, whose parts are a tower and a podium, shows ${JSON.stringify(kind.selectedOptions[0]?.textContent ?? null)} as if that were its kind: it should show no choice.`,
  );
  expect(optionTexts(kind)).toEqual(["", "(empty)", "house", "tower", "podium"]);
  expect(screen.getByTestId("interaction-mixed-kind")).toHaveTextContent(/^2 values: tower, podium$/);
  expect(screen.getByTestId("interaction-mixed-name")).toHaveTextContent(/^2 values: Presidential Towers T1, Presidential Towers T4$/);

  // Each note sits under its field, a long one too: the field's cell holds
  // the field alone, as wide as a field with no note.
  for (const name of ["height", "name", "kind"]) {
    const note = screen.getByTestId(`interaction-mixed-${name}`);
    must(
      !cellOf(name).contains(note),
      `The note of ${name}, "${note.textContent}", sits beside its field, which a long note squeezes to nothing: it belongs under it.`,
    );
    expect(cellOf(name).nextElementSibling).toBe(note);
    expect(note).toHaveClass("fieldNote");
  }

  // "(empty)" is a choice: kind, which every row fills, then asks for one.
  // No choice again asks for nothing, and Apply has nothing to write.
  choose(kind, "(empty)");
  expect(screen.getByText(/kind is required/)).toBeInTheDocument();
  expect(screen.getByTestId("interaction-form-submit")).toBeDisabled();
  choose(kind, "");
  expect(screen.queryByText(/is required/)).toBeNull();
  expect(screen.getByTestId("interaction-form-submit")).toBeDisabled();

  // A kind chosen goes to both parts, and nothing else is written.
  choose(kind, "house");
  expect(kind.selectedOptions[0]?.textContent).toBe("house");
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(canvas.settings()?.edits).toEqual([{ op: "set", ids: [136], column: "kind", value: "house" }]);
  await waitFor(() =>
    expect(drawnRowsOf(136).map((row) => [row.kind, row.name])).toEqual([
      ["house", "Presidential Towers T1"],
      ["house", "Presidential Towers T4"],
    ]),
  );
});

test("the parts menu chooses one part of a building of two: the form shows that part's values, the map still lights the whole building, and Apply sets the value typed on that part alone, named by its osm_id", async () => {
  nodeInput.current = OSM_PARTED;
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");
  pickOnMap([1]);
  await screen.findByTestId("interaction-field-height");
  const menu = partsMenu();
  must(
    menu,
    "There is no parts menu: the form of building 136, of two parts, works on its first part alone, and a value typed in it goes to both parts.",
  );
  await waitFor(() => expect(litUp()).toEqual([1, 2]));

  // Its second part chosen: its height, and its osm_id, which cannot be changed.
  choose(menu, "osm_id 1361, height 30");
  const height = fieldOf("height");
  must(height.value === "30", `With part 1361 chosen in the parts menu, the height field shows ${JSON.stringify(height.value)}, not that part's 30.`);
  expect(screen.queryByTestId("interaction-mixed-height")).toBeNull();
  expect(screen.queryByTestId("interaction-field-osm_id")).toBeNull();
  expect(screen.getByTestId("interaction-fixed-osm_id")).toHaveTextContent(/^1361, cannot be changed$/);
  // The map lights the whole building still.
  await waitFor(() => expect(litUp()).toEqual([1, 2]));

  // A height typed: what it was shows under the field, which keeps its whole
  // width. Apply writes one edit, of that part alone, named by the
  // building's id and the part's own osm_id, in the list as such.
  fireEvent.change(height, { target: { value: "45" } });
  const was = screen.getByText("was 30");
  expect(was).toHaveClass("fieldNote");
  expect(cellOf("height")).not.toContainElement(was);
  expect(cellOf("height").nextElementSibling).toBe(was);
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  const edits = canvas.settings()?.edits ?? [];
  must(
    !edits.some((edit) => "ids" in edit),
    `Apply on part 1361 wrote ${JSON.stringify(edits)}: an edit by building_id 136 gives both its parts the height typed for one of them.`,
  );
  expect(edits).toEqual([{ op: "set", where: "building_id == 136 and osm_id == 1361", column: "height", value: 45 }]);
  expect(document.querySelector('[data-edit-op="set"]')).toHaveTextContent("Set height to 45 where building_id == 136 and osm_id == 1361");
  // The map draws it: the first part keeps its 20 m, and the building is lit whole.
  await waitFor(() => expect(drawnRowsOf(136).map((row) => [row.osm_id, row.height])).toEqual([[136, 20], [1361, 45]]));
  await waitFor(() => expect(litUp()).toEqual([1, 2]));

  // Building 119, of one part, picked: no parts menu, and its osm_id is a
  // field like any other.
  pickOnMap([0]);
  await waitFor(() => expect(fieldOf("height").value).toBe("10"));
  expect(partsMenu()).toBeNull();
  expect(fieldOf("osm_id").value).toBe("119");
  expect(screen.queryByTestId("interaction-fixed-osm_id")).toBeNull();
  expect(screen.queryByTestId("interaction-mixed-height")).toBeNull();
});

test("a building of two parts that no column tells apart gets one form for both: no parts menu, a property they differ in empty with their values listed, and a value typed goes to both parts", async () => {
  nodeInput.current = PARTED;
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");

  // Building 136 picked on the map: its two parts hold its building_id and
  // no osm_id of their own, and are 20 and 30 m tall.
  pickOnMap([1]);
  const height = (await screen.findByTestId("interaction-field-height")) as HTMLInputElement;
  must(
    height.value === "",
    `The form shows the height of building 136's first part, ${JSON.stringify(height.value)}, as the building's: its two parts are 20 and 30 m tall.`,
  );
  const listed = screen.queryByTestId("interaction-mixed-height");
  must(
    listed?.textContent === "2 values: 20, 30",
    `No note beside the empty height lists the two parts' heights as "2 values: 20, 30": the note reads ${JSON.stringify(listed?.textContent ?? null)}.`,
  );

  // One form for both parts: no menu, since nothing tells them apart, as the
  // tip of its shape tools says.
  expect(partsMenu()).toBeNull();
  expect(screen.getByTestId("interaction-parts-all")).toHaveTextContent(/^All 2 parts$/);
  expect(screen.getByTestId("interaction-parts-untold")).toHaveTextContent("Its 2 parts have no osm_id of their own to tell them apart");

  // Nothing typed: no property is asked for, and Apply is off.
  expect(screen.queryByText(/is required/)).toBeNull();
  expect(screen.getByTestId("interaction-form-submit")).toBeDisabled();

  // A height typed goes to both parts: one edit, by the building's id.
  fireEvent.change(height, { target: { value: "25" } });
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(canvas.settings()?.edits).toEqual([{ op: "set", ids: [136], column: "height", value: 25 }]);
  await waitFor(() => expect(drawnRowsOf(136).map((row) => row.height)).toEqual([25, 25]));
});

test("a building whose parts no column tells apart keeps its shape: Move points, Move whole area and Add a part are off for it, a tip says why, and nothing is written", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");

    // Building 119, of one part: Move points shows its corners.
    clickMap(MIDDLE_ONE_PART);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "reshape"));
    expect(JSON.parse(editedMap().getAttribute("data-corners") ?? "[]")).toHaveLength(4);

    // A click on building 136, whose two parts hold its building_id and no
    // osm_id of their own: it is picked, its shape tools are off, a tip says
    // why, and the map shows none of its corners.
    clickMap(MIDDLE_FIRST_PART);
    const tip = await screen.findByTestId("interaction-parts-untold");
    expect(tip).toHaveTextContent("2 parts");
    expect(tip).toHaveTextContent("osm_id");
    const tools = ["interaction-reshape", "interaction-move", "interaction-add-part"];
    for (const tool of tools) expect(screen.getByTestId(tool)).toBeDisabled();
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "select"));
    expect(editedMap()).toHaveAttribute("data-corners", "[]");
    await waitFor(() => expect(loadedLayers(lastMap())).toEqual([]));

    // Clicks on the tools, and a drag from one of its corners, write nothing.
    for (const tool of tools) fireEvent.click(screen.getByTestId(tool));
    const from = onScreen([1.5, 1]);
    const to: [number, number] = [from[0] + 20, from[1] - 15];
    pointerOnMap("pointerdown", from, true);
    pointerOnMap("pointermove", to, true);
    pointerOnMap("pointerup", to, false);
    expect(canvas.settings()?.edits ?? []).toEqual([]);
    expect(editedMap()).toHaveAttribute("data-edit-mode", "select");
    expect(screen.getByTestId("interaction-parts-untold")).toBeInTheDocument();
  } finally {
    putBack();
  }
});

/**
 * What the node says when a drag would make an outline cross itself, and
 * when an area drawn has an outline that does: autk-db refuses such a shape,
 * and with it the whole layer (#1112).
 */
const CROSSED_DRAG = "That would make the outline cross itself, so the corner went back.";
const CROSSED_AREA = "That outline crosses itself, so the area was not added.";

/** Runs *check*, an expectation; when it fails, its failure says *bug* first: what went wrong on the map. */
function checkFor(bug: string, check: () => void): void {
  try {
    check();
  } catch (error) {
    throw new Error(`${bug}\n\n${error instanceof Error ? error.message : String(error)}`);
  }
}

test("a building's corner dragged across its far side, which would make its outline cross itself, writes no edit, the node says why, and the corner goes back", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    clickMap(MIDDLE_136);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    const map = lastMap();
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "reshape"));

    // Building 136's outline, which the map's tools draw, and its corners
    // where the map shows them.
    const outlines = () => linesOn(map).map((line) => line.map(km));
    const ring = inKm(closedRing([[1, 0], [2, 0], [2, 1], [1, 1]]));
    await waitFor(() => expect(outlines()).toContainEqual(ring));
    const corners = editedMap().getAttribute("data-corners");
    const listed = JSON.parse(corners ?? "[]");

    // Its corner at (2, 1) dragged west across its far side, x = 1, to
    // (0.5, 0.5): the side from (2, 0) to it crosses that side at (1, 1/3).
    // While the drag lasts, the map draws the outline crossed.
    const from: [number, number] = [Math.round(listed[2].x), Math.round(listed[2].y)];
    const to = onScreen([0.5, 0.5]);
    const crossed = [...ring];
    crossed[2] = [to[0], SIZE - to[1]];
    pointerOnMap("pointerdown", from, true);
    pointerOnMap("pointermove", to, true);
    await waitFor(() => expect(outlines()).toContainEqual(crossed));

    // Let go: nothing is written, the node says why, and the corner and the
    // outline are back where they were.
    pointerOnMap("pointerup", to, false);
    checkFor("the self-crossing reshape was written as an edit", () => expect(canvas.settings()?.edits ?? []).toEqual([]));
    checkFor("the node does not say why the reshape was refused", () =>
      expect(screen.getByTestId("interaction-refusal")).toHaveTextContent(CROSSED_DRAG),
    );
    checkFor("the dragged corner did not go back where it was", () => expect(editedMap()).toHaveAttribute("data-corners", corners));
    await waitFor(() => checkFor("the map does not draw the building's outline as it was", () => expect(outlines()).toContainEqual(ring)));
    checkFor("the map still draws the crossed outline", () => expect(outlines()).not.toContainEqual(crossed));
  } finally {
    putBack();
  }
});

test("an area drawn as a bow tie, its outline crossing itself, is not taken to be added when finished: no properties are asked for, nothing is written, and the node says why", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    const map = lastMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));

    // Four corners whose first and third sides cross, at (1, 2): a bow tie.
    // The map draws the four.
    const bowTie: [number, number][] = [[0.5, 1.5], [1.5, 2.5], [1.5, 1.5], [0.5, 2.5]];
    for (const corner of bowTie) clickMap(corner);
    await waitFor(() => expect(pointsOn(map).map(km).sort(byPlace)).toEqual(inKm(bowTie).sort(byPlace)));

    // Finish, in the node: the area is refused. The node asks for none of its
    // properties, and the map stays in its drawing mode.
    fireEvent.click(screen.getByTestId("interaction-finish"));
    checkFor("the self-crossing area was taken to be added", () => expect(screen.queryByTestId("interaction-property-form")).toBeNull());
    checkFor("the self-crossing area waits on the map to be added", () => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    checkFor("the node does not say why the area was refused", () =>
      expect(screen.getByTestId("interaction-refusal")).toHaveTextContent(CROSSED_AREA),
    );
    checkFor("the self-crossing area was written as an edit", () => expect(canvas.settings()?.edits ?? []).toEqual([]));
  } finally {
    putBack();
  }
});

test("a building's midpoint dragged across its far side, which would make its outline cross itself, writes no edit, the node says why, and the outline is as it was", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    clickMap(MIDDLE_136);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    const map = lastMap();
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "reshape"));
    const outlines = () => linesOn(map).map((line) => line.map(km));
    const ring = inKm(closedRing([[1, 0], [2, 0], [2, 1], [1, 1]]));
    await waitFor(() => expect(outlines()).toContainEqual(ring));
    const corners = editedMap().getAttribute("data-corners");

    // The midpoint of its east side, at (2, 0.5), dragged west across its far
    // side, x = 1, to (0.5, 0.5): the new corner's sides cross that side.
    const to = onScreen([0.5, 0.5]);
    const crossed = [...ring.slice(0, 2), [to[0], SIZE - to[1]], ...ring.slice(2)];
    pointerOnMap("pointerdown", onScreen([2, 0.5]), true);
    pointerOnMap("pointermove", to, true);
    await waitFor(() => expect(outlines()).toContainEqual(crossed));

    pointerOnMap("pointerup", to, false);
    checkFor("the self-crossing reshape was written as an edit", () => expect(canvas.settings()?.edits ?? []).toEqual([]));
    checkFor("the node does not say why the reshape was refused", () =>
      expect(screen.getByTestId("interaction-refusal")).toHaveTextContent(CROSSED_DRAG),
    );
    checkFor("the midpoint's new corner stayed", () => expect(editedMap()).toHaveAttribute("data-corners", corners));
    await waitFor(() => checkFor("the map does not draw the building's outline as it was", () => expect(outlines()).toContainEqual(ring)));
  } finally {
    putBack();
  }
});

/** Building 136 as a triangle with a corner on its base, at (1.5, 0): without its top corner it has no area. */
const BASE_CORNER = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      geometry: { type: "Polygon", coordinates: [[[1, 0], [1.5, 0], [2, 0], [1.5, 1], [1, 0]]] },
      properties: { building_id: 136, height: 20 },
    },
  ],
};

test("an alt-click on the top corner of a building whose other corners lie on one line, which would leave it no area, writes no edit, the node says why, and the corner stays", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = BASE_CORNER;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    clickMap([1.5, 0.3]);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    await waitFor(() => expect(JSON.parse(editedMap().getAttribute("data-corners") ?? "[]")).toHaveLength(4));
    const corners = editedMap().getAttribute("data-corners");

    const top = onScreen([1.5, 1]);
    pointerOnMap("pointerdown", top, true, false, true);
    pointerOnMap("pointerup", top, false, false, true);
    checkFor("the corner whose loss leaves no area was deleted in an edit", () => expect(canvas.settings()?.edits ?? []).toEqual([]));
    checkFor("the node does not say why the corner stayed", () =>
      expect(screen.getByTestId("interaction-refusal")).toHaveTextContent("That would leave the outline with no area, so the corner stayed."),
    );
    checkFor("the corner was taken off the map", () => expect(editedMap()).toHaveAttribute("data-corners", corners));
  } finally {
    putBack();
  }
});

test("Add a part drawn inside the part it joins, which would make two of its parts overlap, writes no edit, the node says why, and the part can be drawn again", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = OSM_PARTED;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    // Building 136 picked by a click on its second part.
    clickMap(MIDDLE_PART_TWO);
    fireEvent.click(await screen.findByTestId("interaction-add-part"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));

    // A triangle inside that part, ended with Enter.
    for (const corner of [[1.7, 0.2], [1.9, 0.2], [1.8, 0.8]] as [number, number][]) clickMap(corner);
    fireEvent.keyDown(document.body, { key: "Enter" });
    checkFor("the overlapping part was written as an edit", () => expect(canvas.settings()?.edits ?? []).toEqual([]));
    checkFor("the node does not say why the part was refused", () =>
      expect(screen.getByTestId("interaction-refusal")).toHaveTextContent("It overlaps another part, so the part was not added."),
    );
    checkFor("the map stopped drawing the part", () => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    expect(screen.getByTestId("interaction-cancel-part")).toBeInTheDocument();

    // Finish refuses it too, and keeps the focus: Delete there leaves the building it is drawn for.
    fireEvent.click(finish());
    checkFor("Finish wrote the overlapping part as an edit", () => expect(canvas.settings()?.edits ?? []).toEqual([]));
    fireEvent.keyDown(finish(), { key: "Delete" });
    checkFor("Delete removed the building a part is drawn for", () => expect(canvas.settings()?.edits ?? []).toEqual([]));
    checkFor("the map stopped drawing the part after Delete", () => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
  } finally {
    putBack();
  }
});

/**
 * Building 136 already shaped as a bow tie, as a layer autk-db does not check
 * can hold one: its sides cross at (1.5, 0.5).
 */
const BOW_TIE = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      geometry: { type: "Polygon", coordinates: [[[1, 0], [2, 1], [2, 0], [1, 1], [1, 0]]] },
      properties: { building_id: 136, height: 20 },
    },
  ],
};

test("a shape whose outline already crossed itself as its layer holds it still takes a reshape: only a problem a gesture makes is refused", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = BOW_TIE;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    // A click inside its west lobe picks it.
    clickMap([1.2, 0.5]);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    await waitFor(() => expect(JSON.parse(editedMap().getAttribute("data-corners") ?? "[]")).toHaveLength(4));

    // Its corner at (2, 1) dragged a little: the outline still crosses itself, as before.
    const listed = JSON.parse(editedMap().getAttribute("data-corners") ?? "[]");
    const from: [number, number] = [Math.round(listed[1].x), Math.round(listed[1].y)];
    const to: [number, number] = [from[0] + 20, from[1] - 15];
    pointerOnMap("pointerdown", from, true);
    pointerOnMap("pointermove", to, true);
    pointerOnMap("pointerup", to, false);
    expect(canvas.settings()?.edits ?? []).toEqual([expect.objectContaining({ op: "geometry", ids: [136] })]);
    // The node refuses nothing: Move points' hint is in its place.
    expect(screen.queryByTestId("interaction-refusal")).toBeNull();
    expect(screen.getByText(/^Drag its points on the map\./)).toBeInTheDocument();
  } finally {
    putBack();
  }
});

// autk-db can keep a layer's rows in an order of its own; the map names them
// by the rows read back from what autk-db exported.
test("on a layer autk-db keeps in another order, a pick lights the building where the map drew it, and Move points skips it there", async () => {
  const putBack = layOutCanvases();
  try {
    // autk-db exports buildings 136, 200 and 119, in that order.
    drawnExports.of = (_table, handed) => [handed[1], handed[2], handed[0]];
    drawnMaps.make = projectingMap;
    await mountCanvas().playMap();
    await openAction("edit");
    clickMap(MIDDLE_136);
    await waitFor(() => expect(litUp()).toEqual([0]));
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    await waitFor(() => expect(lastMap().skipped.input_0).toEqual([0]));
  } finally {
    putBack();
  }
});

test("nothing lies over the map in any mode: picking, drawing, reshaping and moving", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    await mountCanvas().playMap();
    const inMode = async (mode: string) => {
      await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", mode));
      expect(overTheMap()).toEqual([]);
    };

    // Remove: building 136 picked.
    await openAction("remove");
    clickMap(MIDDLE_136);
    await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
    await inMode("select");

    // Add: an area being drawn.
    fireEvent.click(screen.getByTestId("interaction-back"));
    fireEvent.click(screen.getByTestId("interaction-action-add"));
    clickMap([0.5, 1.5]);
    clickMap([1.5, 1.5]);
    await inMode("draw");
    fireEvent.keyDown(document.body, { key: "Escape" });

    // Edit: building 136 picked, then reshaped and moved.
    fireEvent.click(screen.getByTestId("interaction-back"));
    fireEvent.click(screen.getByTestId("interaction-action-edit"));
    clickMap(MIDDLE_136);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    await inMode("reshape");
    fireEvent.click(screen.getByTestId("interaction-move"));
    await inMode("move");
  } finally {
    putBack();
  }
});

test("repro: an edit made while the map's Play waits behind the draw of an earlier edit leaves the Play its document, which then draws both edits", async () => {
  // The map's document as written for the Play: its layer half as opaque.
  const PLAYED_SPEC = JSON.stringify({ map: { layerRefs: [{ dataRef: "input_0", isPick: true, opacity: 0.5 }] } });
  let release = () => {};
  try {
    const canvas = mountCanvas();
    await canvas.playMap();

    // An edit, Remove 200: the map draws it again, and that draw is held under way.
    heldDraws.until = new Promise<void>((resolve) => {
      release = () => resolve();
    });
    await openAction("remove");
    pickOnMap([2]);
    await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
    fireEvent.click(screen.getByTestId("interaction-remove-picked"));
    await waitFor(() => expect(grammarRuns).toHaveLength(2));

    // The map is played with its document as written now: that run waits
    // behind the draw under way.
    act(() => {
      void canvas.playMapWith(PLAYED_SPEC);
    });

    // Another edit, Remove 136, while the draw is still under way: the map
    // asks to draw again once the edits stop coming.
    canvas.sendAsMap(editSelection([136], "building_id", "input_0"));
    await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
    fireEvent.click(screen.getByTestId("interaction-remove-picked"));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 400));
    });
    expect(grammarRuns).toHaveLength(2);

    // The draw under way ends, and the Play's run draws: its document, with
    // both edits.
    await act(async () => {
      release();
    });
    await waitFor(() => expect(grammarRuns).toHaveLength(3));
    expect(JSON.stringify(grammarRuns[2].spec.map)).toContain('"opacity":0.5');
    expect(drawnIds()).toEqual([119]);
  } finally {
    release();
  }
});

// A draw of an edit that a draw of a later edit replaces ends before it drew,
// and the edits that come while that later draw is under way draw too.
test("guard: an edit made while the map draws an edit whose draw replaced an earlier one draws too, once the edits stop coming", async () => {
  // Buildings 119, 136, 200 and 233.
  nodeInput.current = {
    ...BUILDINGS,
    features: [...BUILDINGS.features, {
      type: "Feature",
      geometry: { type: "Polygon", coordinates: [[[3, 0], [4, 0], [4, 1], [3, 1], [3, 0]]] },
      properties: { building_id: 233, height: 40 },
    }],
  };
  // Each draw from now on is held under way until the test lets it end.
  const holds: Array<() => void> = [];
  const holdTheNextDraw = () => {
    heldDraws.until = new Promise<void>((resolve) => {
      holds.push(() => resolve());
    });
  };
  try {
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("remove");
    /** Remove *id*, picked on the map, and wait until the map would draw the edits again. */
    const removeOnMap = async (id: number) => {
      canvas.sendAsMap(editSelection([id], "building_id", "input_0"));
      await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
      fireEvent.click(screen.getByTestId("interaction-remove-picked"));
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 400));
      });
    };

    // Remove 233: the map draws it, and that draw is held under way.
    holdTheNextDraw();
    await removeOnMap(233);
    expect(grammarRuns).toHaveLength(2);
    // Remove 200 while it draws: the draw of both replaces it, and is held under way too.
    holdTheNextDraw();
    await removeOnMap(200);
    await act(async () => {
      holds[0]();
    });
    await waitFor(() => expect(grammarRuns).toHaveLength(3));

    // Remove 136 while that draw is under way: the map draws all three edits.
    await removeOnMap(136);
    heldDraws.until = null;
    await act(async () => {
      holds[1]();
    });
    await waitFor(() => expect(grammarRuns).toHaveLength(4));
    expect(drawnIds()).toEqual([119]);
  } finally {
    holds.forEach((release) => release());
  }
});

// autk-grammar 5's destroy() empties the list of the maps it made, so the
// grammar of a map a draw let go lists none: the draw of a later edit, which
// replaced the draw of an earlier one, puts back the view the map had before
// both.
test("guard: the draw of an edit that replaced the draw of an earlier one keeps the view the map was zoomed to", async () => {
  drawnMaps.make = () => fakeMap();
  let release = () => {};
  try {
    const canvas = mountCanvas();
    await canvas.playMap();
    // The played map's grammar, which lists no map once it lets them go.
    const played = grammarRuns[0];
    const letGo = played.destroy.getMockImplementation();
    played.destroy.mockImplementation(() => {
      letGo?.();
      played.maps.length = 0;
    });
    // The person zooms in.
    const first = played.maps[0];
    first.camera.lookAt = [120, -40, 0];
    first.camera.eye = [120, -40, 300];
    await openAction("remove");
    /** Remove *id*, picked on the map, and wait until the map would draw the edits again. */
    const removeOnMap = async (id: number) => {
      canvas.sendAsMap(editSelection([id], "building_id", "input_0"));
      await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 area"));
      fireEvent.click(screen.getByTestId("interaction-remove-picked"));
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 400));
      });
    };

    // Remove 200: the map draws it, and that draw is held under way.
    heldDraws.until = new Promise<void>((resolve) => {
      release = () => resolve();
    });
    await removeOnMap(200);
    expect(grammarRuns).toHaveLength(2);
    // Remove 136 while it draws: the draw of both replaces it, and is not held.
    heldDraws.until = null;
    await removeOnMap(136);
    await act(async () => {
      release();
    });
    await waitFor(() => expect(grammarRuns).toHaveLength(3));
    await waitFor(() => expect(grammarRuns[2].maps[0].camera.resetCamera).toHaveBeenCalled());

    // Put back where the person zoomed it, not framed again.
    const last = grammarRuns[2].maps[0];
    expect(last.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(last.camera.resetCamera).toHaveBeenCalledWith([0, 1, 0], [120, -40, 0], [120, -40, 300]);
    expect(last.ownReset).not.toHaveBeenCalled();
    expect(drawnIds()).toEqual([119]);
  } finally {
    release();
  }
});

/**
 * A network of sidewalks, each line named by its segment_id: 1, 2 and 3 meet
 * at the corner MEETING, and 4 lies apart, north east of them. In degrees.
 */
const MEETING: [number, number] = [1.5, 1];
const WEST_END: [number, number] = [0.5, 1];
const NORTH_END: [number, number] = [1.5, 2];
const sidewalk = (id: number, coordinates: [number, number][]) => ({
  type: "Feature",
  geometry: { type: "LineString", coordinates },
  properties: { segment_id: id, f_type: "sidewalk" },
});
const NETWORK = {
  type: "FeatureCollection",
  features: [
    sidewalk(1, [WEST_END, MEETING]),
    sidewalk(2, [MEETING, [2.5, 1]]),
    sidewalk(3, [MEETING, NORTH_END]),
    sidewalk(4, [[2.5, 2], [3, 2.5]]),
  ],
};
const NETWORK_KEYED: EditFeaturesSettings = { layer: "input_0", key: "segment_id" };

/** A click on the map at *xy*, in its own pixels, shift-click with *shift*. */
function clickAt(xy: [number, number], shift = false) {
  pointerOnMap("pointerdown", xy, true, shift);
  pointerOnMap("pointerup", xy, false, shift);
}

/** Click, among Remove's ways to pick: a click on the map picks one line. */
const byClick = () => within(screen.getByRole("radiogroup", { name: "Pick by" })).getByRole("radio", { name: "Click" });

test("on a network of lines, Remove's At a point shows the corner under the pointer and the lines that meet there, and a click picks them all for one removal", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("remove");
    fireEvent.click(screen.getByTestId("interaction-remove-at-a-point"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "corner"));
    expect(screen.getByText("Click a corner on the map to pick every line that meets there. Shift-click adds another.")).toBeInTheDocument();
    const map = lastMap();

    // The pointer 3 px east of the corner where lines 1, 2 and 3 meet: the
    // map draws the corner, and the three lines lit.
    const [cx, cy] = onScreen(MEETING);
    pointerOnMap("pointermove", [cx + 3, cy], false);
    await waitFor(() => expect(pointsOn(map).map(km)).toEqual([km(toMercator(MEETING))]));
    const meeting = [[WEST_END, MEETING], [MEETING, [2.5, 1]], [MEETING, NORTH_END]].map((line) => inKm(line));
    expect(linesOn(map).map((line) => line.map(km))).toEqual(meeting);
    expect(overTheMap()).toEqual([]);

    // Away from every corner, nothing shows.
    pointerOnMap("pointermove", [cx + 40, cy - 40], false);
    await waitFor(() => expect(loadedLayers(map)).toEqual([]));

    // A click 3 px off the corner picks the three lines: one removal.
    clickAt([cx + 3, cy]);
    await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 3 lines"));
    expect(screen.getByTestId("interaction-active-layer")).toHaveTextContent("3 lines picked.");
    const [selection] = canvas.interactionsOf(NODE);
    expect(selection.details.autk_selection.data).toEqual([{ segment_id: 1 }, { segment_id: 2 }, { segment_id: 3 }]);
    fireEvent.click(screen.getByTestId("interaction-remove-picked"));
    expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [1, 2, 3] }]);
  } finally {
    putBack();
  }
});

test("on a network of lines, a shift-click At a point adds the lines of another corner, each once, and Click goes back to picking by a click with them still picked", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("remove");
    fireEvent.click(screen.getByTestId("interaction-remove-at-a-point"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "corner"));
    const remove = () => screen.getByTestId("interaction-remove-picked");

    // Line 3's north end, then with shift the corner where it meets 1 and 2,
    // then line 4's west end: line 3 is picked once.
    clickAt(onScreen(NORTH_END));
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 1 line"));
    clickAt(onScreen(MEETING), true);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 3 lines"));
    clickAt(onScreen([2.5, 2]), true);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 4 lines"));

    // Click, in the node: a click picks one line again, and the four stay picked until it does.
    expect(byClick()).not.toBeChecked();
    fireEvent.click(byClick());
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "select"));
    expect(byClick()).toBeChecked();
    expect(remove()).toHaveTextContent("Remove 4 lines");
    clickMap([1, 1]);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 1 line"));
    fireEvent.click(remove());
    expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [1] }]);
  } finally {
    putBack();
  }
});

test("on a network of lines, Remove's In a box draws the box a drag with Shift held makes, and picks every line with a corner in it, whole; a plain drag picks nothing", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("remove");
    fireEvent.click(screen.getByTestId("interaction-remove-in-a-box"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "box"));
    expect(screen.getByText("Hold Shift and drag a box on the map. Every line with a corner in it is picked.")).toBeInTheDocument();
    const remove = () => screen.getByTestId("interaction-remove-picked");
    const map = lastMap();

    // A box from x 270 to 290 and y 170 to 300 holds line 2's east end and
    // line 4's west end, and no corner of lines 1 and 3.
    const from: [number, number] = [270, 170];
    const to: [number, number] = [290, 300];

    // Without Shift, the drag is the map's: no box, and nothing picked.
    pointerOnMap("pointerdown", from, true);
    pointerOnMap("pointermove", to, true);
    pointerOnMap("pointerup", to, false);
    expect(loadedLayers(map)).toEqual([]);
    expect(remove()).toBeDisabled();

    // With Shift held, the map draws the box while the drag lasts.
    pointerOnMap("pointerdown", from, true, true);
    pointerOnMap("pointermove", to, true, true);
    const ring = [[270, 230], [290, 230], [290, 100], [270, 100], [270, 230]];
    await waitFor(() => expect(linesOn(map).map((line) => line.map(km))).toContainEqual(ring));
    expect(overTheMap()).toEqual([]);

    // Let go: lines 2 and 4 are picked, line 4 whole though one of its
    // corners is outside the box, and the box leaves the map.
    pointerOnMap("pointerup", to, false, true);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 2 lines"));
    expect(screen.getByTestId("interaction-active-layer")).toHaveTextContent("2 lines in the box.");
    await waitFor(() => expect(loadedLayers(map)).toEqual([]));
    fireEvent.click(remove());
    expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [2, 4] }]);
  } finally {
    putBack();
  }
});

/** The lines *map* lights in its tools' own layer: those a pick would take now, each its points in kilometres. */
const linesLit = (map: any): number[][][] =>
  loadedLayers(map)
    .filter((layer) => layer.layerInfo.id === "Map Editor: lines")
    .flatMap((layer) => layer.features.map((feature: any) => feature.geometry.coordinates.map(km)));

test("on a network of lines, the map lights the lines in a box while it is dragged, and a box dragged past the map's edge stops there, so no line out of view is picked", async () => {
  const putBack = layOutCanvases();
  try {
    // Line 5 lies past the map's east edge, level with line 2: 412 to 445 px from its west one.
    nodeInput.current = { ...NETWORK, features: [...NETWORK.features, sidewalk(5, [[3.7, 1], [4, 1]])] };
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("remove");
    fireEvent.click(screen.getByTestId("interaction-remove-in-a-box"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "box"));
    const remove = () => screen.getByTestId("interaction-remove-picked");
    const map = lastMap();
    const [second, fourth] = [inKm([MEETING, [2.5, 1]]), inKm([[2.5, 2], [3, 2.5]])];

    // Down to y 200 the box holds line 4's west end alone; down to 300, line
    // 2's east end too; back up, line 4's alone again. Each is lit whole, and
    // none is picked yet.
    pointerOnMap("pointerdown", [270, 170], true, true);
    pointerOnMap("pointermove", [290, 200], true, true);
    await waitFor(() => expect(linesLit(map)).toEqual([fourth]));
    pointerOnMap("pointermove", [290, 300], true, true);
    await waitFor(() => expect(linesLit(map)).toEqual([second, fourth]));
    pointerOnMap("pointermove", [290, 200], true, true);
    await waitFor(() => expect(linesLit(map)).toEqual([fourth]));
    expect(remove()).toBeDisabled();

    // On past the map's edge, 70 px east of it, over line 5: the box ends at the edge.
    pointerOnMap("pointermove", [470, 300], true, true);
    const ring = [[270, 230], [400, 230], [400, 100], [270, 100], [270, 230]];
    await waitFor(() => expect(linesOn(map).map((line) => line.map(km))).toContainEqual(ring));
    expect(linesLit(map)).toEqual([second, fourth]);
    pointerOnMap("pointerup", [470, 300], false, true);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 2 lines"));
    await waitFor(() => expect(loadedLayers(map)).toEqual([]));

    // Click, in the node: a click picks again, and the two stay picked.
    fireEvent.click(byClick());
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "select"));
    fireEvent.click(remove());
    expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [2, 4] }]);
  } finally {
    putBack();
  }
});

test("on a network of lines, a line drawn in Add ends on the corners within 10 px of its ends while Snap ends to corners is on, as the map shows while it is drawn, and where it was clicked once Snap is off", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    // The node says how to draw one, that an end within 10 px of a corner
    // joins it, on the switch, and how to give up.
    const howToDraw = "Click on the map to add points along the line, then double-click or press Enter to finish.";
    expect(screen.getByText(howToDraw)).toBeInTheDocument();
    expect(screen.getByTestId("interaction-snap")).toBeChecked();
    expect(screen.getByTestId("interaction-snap").closest("[data-tooltip]")).toHaveAttribute("data-tooltip", "An end within 10 px of a corner joins it");
    expect(screen.getByText(/press Esc to give up\.$/)).toBeInTheDocument();
    const map = lastMap();

    // A click 3 px east of line 1's west end, then the pointer 3 px south of
    // line 3's north end: the line drawn so far runs between the two corners.
    const [ax, ay] = onScreen(WEST_END);
    const [bx, by] = onScreen(NORTH_END);
    clickAt([ax + 3, ay]);
    pointerOnMap("pointermove", [bx, by + 3], false);
    const snapped = inKm([WEST_END, NORTH_END]);
    await waitFor(() => expect(linesOn(map).map((line) => line.map(km))).toContainEqual(snapped));
    expect(pointsOn(map).map(km).sort(byPlace)).toEqual([...snapped].sort(byPlace));

    // A click there and Enter: the line added, a sidewalk as every line of
    // the layer is, ends on the two corners, exactly.
    clickAt([bx, by + 3]);
    fireEvent.keyDown(document.body, { key: "Enter" });
    const drawn = grammarRuns.length;
    fireEvent.click(within(await screen.findByTestId("interaction-field-f_type")).getByLabelText("sidewalk"));
    fireEvent.click(screen.getByTestId("interaction-form-submit"));
    expect(canvas.settings()?.edits).toEqual([
      expect.objectContaining({ op: "add", id: 5, geometry: { type: "LineString", coordinates: [WEST_END, NORTH_END] }, values: { f_type: "sidewalk" } }),
    ]);
    await waitFor(() => expect(grammarRuns).toHaveLength(drawn + 1));

    // Snap off: the next line ends where it was clicked, 3 px off each corner.
    fireEvent.click(await screen.findByTestId("interaction-snap"));
    expect(screen.getByTestId("interaction-snap")).not.toBeChecked();
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-map-width", String(SIZE)));
    // The node says how to draw one, and its switch no longer that an end snaps.
    expect(screen.getByText(howToDraw)).toBeInTheDocument();
    expect(screen.getByTestId("interaction-snap")).not.toBeChecked();
    clickAt([ax + 3, ay]);
    clickAt([bx, by + 3]);
    fireEvent.keyDown(document.body, { key: "Enter" });
    fireEvent.click(within(await screen.findByTestId("interaction-field-f_type")).getByLabelText("sidewalk"));
    fireEvent.click(screen.getByTestId("interaction-form-submit"));
    const edits = (canvas.settings()?.edits ?? []) as any[];
    expect(edits).toHaveLength(2);
    expect(edits[1]).toMatchObject({ op: "add", id: 6 });
    expect(inKm(edits[1].geometry.coordinates)).toEqual([[ax + 3, SIZE - ay], [bx, SIZE - by - 3]]);
  } finally {
    putBack();
  }
});

/** The 40 km of ground around WEST_END, ten times closer than WIDE: 100 m to a pixel. */
const CLOSE: Ground = { span: 40000, left: 40000, bottom: 95000 };

test("on a network of lines, an end of a line drawn in Add snaps, or does not, as it is clicked, and a zoom before the line is finished moves neither", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    /** *map* zoomed to *ground*, once the tools draw a corner 6 px wide there. */
    const zoom = async (map: any, ground: Ground) => {
      map.zoomTo(ground);
      const corner = expect.objectContaining({ pointSize: expect.closeTo((6 * ground.span) / SIZE, 3) });
      await waitFor(() => expect(map.updateRenderInfo).toHaveBeenLastCalledWith("Map Editor: corners", corner));
    };
    /** The line drawn so far finished with Enter and added, a sidewalk: its points, in degrees. */
    const addLine = async (): Promise<number[][]> => {
      const draws = grammarRuns.length;
      fireEvent.keyDown(document.body, { key: "Enter" });
      fireEvent.click(within(await screen.findByTestId("interaction-field-f_type")).getByLabelText("sidewalk"));
      fireEvent.click(screen.getByTestId("interaction-form-submit"));
      await waitFor(() => expect(grammarRuns).toHaveLength(draws + 1));
      return ((canvas.settings()?.edits ?? []) as any[]).at(-1).geometry.coordinates;
    };

    // The first end clicked 7 px off line 1's west end, which it snaps to,
    // then the map zoomed in, where that click would be 73 px off: the end
    // stays on the corner, on the map and in the line added.
    const first = lastMap();
    const [ax, ay] = onScreen(WEST_END);
    clickAt([ax + 7, ay]);
    await waitFor(() => expect(pointsOn(first).map(km)).toEqual(inKm([WEST_END])));
    await zoom(first, CLOSE);
    expect(pointsOn(first).map(km)).toEqual(inKm([WEST_END]));
    clickAt([300, 60]);
    const joined = await addLine();
    expect(joined[0]).toEqual(WEST_END);
    expect(inKm([joined[1]])).toEqual([[70, 129]]);

    // The next map zoomed in, where it shows that corner at (157, 244): the
    // pointer there snaps to it, and an end clicked 40 px east of it does not.
    const second = lastMap();
    second.zoomTo(CLOSE);
    // The tools look at the camera once a frame. A person's zoom in and back
    // out has frames between; with none here, the zoom out below would show
    // them the camera they saw last, and their corners would keep this size.
    await act(async () => {
      await new Promise((r) => requestAnimationFrame(() => r(null)));
    });
    pointerOnMap("pointermove", [157, 244], false);
    await waitFor(() => expect(pointsOn(second).map(km)).toEqual(inKm([WEST_END])));
    clickAt([197, 244]);
    pointerOnMap("pointermove", [197, 244], false);
    await waitFor(() => expect(pointsOn(second).map(km)).toEqual([[60, 111]]));
    // Zoomed out, that click is 4 px off the corner: the end stays where it
    // was clicked, and the line's other end snaps as it is clicked.
    await zoom(second, WIDE);
    const [bx, by] = onScreen(NORTH_END);
    clickAt([bx, by + 3]);
    pointerOnMap("pointermove", [bx, by - 60], false);
    await waitFor(() => expect(pointsOn(second).map(km).sort(byPlace)).toEqual([[60, 111], ...inKm([NORTH_END])]));
    const clear = await addLine();
    expect(inKm([clear[0]])).toEqual([[60, 111]]);
    expect(clear[1]).toEqual(NORTH_END);
  } finally {
    putBack();
  }
});

test("on a network of lines, Split shows the picked line, its ends and the point a click splits it at under the pointer, and a click there writes the line up to that point and the rest as a new line", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("edit");
    // Line 3 picked by a click halfway along it.
    clickMap([1.5, 1.5]);
    fireEvent.click(await screen.findByTestId("interaction-split"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "split"));
    expect(
      screen.getByText("Click the line on the map where it should split. Both parts keep its values; the part after the click gets the next segment_id."),
    ).toBeInTheDocument();
    const map = lastMap();

    // The pointer 2 px east of line 3: the map draws the line, its two ends,
    // and the point on it level with the pointer.
    const [sx, sy] = onScreen([1.5, 1.6]);
    const point = [km(toMercator(MEETING))[0], SIZE - sy];
    pointerOnMap("pointermove", [sx + 2, sy], false);
    await waitFor(() => expect(pointsOn(map).map(km).sort(byPlace)).toEqual([...inKm([MEETING, NORTH_END]), point].sort(byPlace)));
    expect(linesOn(map).map((line) => line.map(km))).toContainEqual(inKm([MEETING, NORTH_END]));
    expect(overTheMap()).toEqual([]);

    // A click there: line 3 up to the point, and the rest as line 5, the
    // layer's next segment_id, with line 3's values, both labelled "Split 3".
    clickAt([sx + 2, sy]);
    const edits = (canvas.settings()?.edits ?? []) as any[];
    expect(edits).toMatchObject([
      { op: "geometry", ids: [3], label: "Split 3" },
      { op: "add", id: 5, values: { f_type: "sidewalk" }, label: "Split 3" },
    ]);
    expect(inKm(edits[0].geometry.coordinates)).toEqual([inKm([MEETING])[0], point]);
    expect(inKm(edits[1].geometry.coordinates)).toEqual([point, inKm([NORTH_END])[0]]);
    expect(edits[1].geometry.coordinates[0]).toEqual(edits[0].geometry.coordinates[1]);
    await waitFor(() => expect(screen.getByTestId("interaction-counts")).toHaveTextContent("0 removed, 0 changed, 1 redrawn, 1 added"));

    // The second click of a double-click, 2 px below the first: line 3 ends
    // there now, so it splits nothing more, where it would cut off a line 2 px
    // long, and the node says why.
    clickAt([sx + 2, sy + 2]);
    expect(screen.getByTestId("interaction-refusal")).toHaveTextContent("That is an end of the line, so it was not split.");
    expect(canvas.settings()?.edits).toHaveLength(2);

    // Pan: a click picks again.
    fireEvent.click(screen.getByTestId("interaction-pan"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "select"));
  } finally {
    putBack();
  }
});

test("on a network of lines, Split's hint names the columns whose values the new line does not get, a list or an object, which an edit cannot hold", async () => {
  const putBack = layOutCanvases();
  try {
    // Line 3 alone holds tags, a list, and source, an object; line 4 holds five such columns.
    const [one, two, three, four] = NETWORK.features;
    const tagged = { ...three, properties: { ...three.properties, tags: ["school route"], source: { year: 2024 }, width_m: 1.5 } };
    const lists = { tags: ["school route"], source: { year: 2024 }, photos: ["a.jpg"], surveys: [{ year: 2024 }], notes: { width: "narrow" } };
    nodeInput.current = { ...NETWORK, features: [one, two, tagged, { ...four, properties: { ...four.properties, ...lists } }] };
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("edit");
    /** Split's hint, whole: the same words, with *left* after the next id. */
    const hintSays = (left: string) =>
      waitFor(() =>
        expect(
          screen.getByText(`Click the line on the map where it should split. Both parts keep its values; the part after the click gets the next segment_id${left}.`),
        ).toBeInTheDocument(),
      );
    // Line 2, which holds neither.
    clickMap([2, 1]);
    fireEvent.click(await screen.findByTestId("interaction-split"));
    await hintSays("");
    // A click on line 4 picks it instead, still in Split: three of its columns are named, and the others counted.
    clickMap([2.75, 2.25]);
    await hintSays(", but no tags, source, photos or 2 more columns: a list or an object is not copied");
    // Then line 3.
    clickMap([1.5, 1.6]);
    await hintSays(", but no tags or source: a list or an object is not copied");
    clickMap([1.5, 1.6]);
    const edits = (canvas.settings()?.edits ?? []) as any[];
    expect(edits[1]).toMatchObject({ op: "add", id: 5, label: "Split 3" });
    expect(edits[1].values).toEqual({ f_type: "sidewalk", width_m: 1.5 });
  } finally {
    putBack();
  }
});

/** The node's row for the shape being drawn on the map: what it counts, or null while nothing is drawn, and its Finish. */
const pointsDrawn = () => screen.queryByTestId("interaction-drawn")?.textContent ?? null;
const drawnRow = () => screen.getByTestId("interaction-drawn").parentElement as HTMLElement;
const finish = () => screen.getByTestId("interaction-finish") as HTMLButtonElement;

/** What the node says of a gesture refused, or null. */
const refusal = () => screen.queryByTestId("interaction-refusal")?.textContent ?? null;

/**
 * A layer of lines and one of areas, with shapes to draw on it that touch
 * none of its features, each of the fewest points it takes: one to add, a
 * second part of it, and a part of the feature a click at *pick* picks.
 */
const TO_DRAW: [string, { layer: unknown; settings: EditFeaturesSettings; added: [number, number][]; second: [number, number][]; pick: [number, number]; joins: [number, number][]; several: string }][] = [
  ["line", {
    layer: NETWORK, settings: NETWORK_KEYED,
    added: [[0.5, 2.5], [1, 3]], second: [[2, 3], [2.5, 3.2]],
    pick: [2, 1], joins: [[3, 0.5], [3.3, 0.8]], several: "MultiLineString",
  }],
  ["area", {
    layer: BUILDINGS, settings: KEYED,
    added: [[0.5, 1.5], [1.5, 1.5], [1.5, 2.5]], second: [[2, 1.5], [3, 1.5], [3, 2.5]],
    pick: MIDDLE_136, joins: [[0.5, 1.5], [1.5, 1.5], [1.5, 2.5]], several: "MultiPolygon",
  }],
];

test.each(TO_DRAW)("while a new %s is drawn, the node counts its points from the first on, beside Finish, which ends it once it has enough: in Add, for one more part of it, and for a part of a picked one", async (one, { layer, settings, added, second, pick, joins, several }) => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = layer;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings });
    await canvas.playMap();
    /** Click each of *points*: the row counts them, and Finish is off before the last. */
    const draw = async (points: [number, number][]) => {
      await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
      expect(pointsDrawn()).toBeNull();
      const lent = mapSession(MAP);
      points.forEach((point, k) => {
        clickMap(point);
        expect(pointsDrawn()).toBe(k === 0 ? `New ${one} · 1 point` : `New ${one} · ${k + 1} points`);
        expect(finish().disabled).toBe(k + 1 < points.length);
      });
      // The node lends the map nothing anew at a point: its layer is not read again.
      expect(mapSession(MAP)).toBe(lent);
      expect(overTheMap()).toEqual([]);
    };

    // Add: before the hint, and on a layer of lines after Snap ends to corners.
    await openAction("add");
    await draw(added);
    expect(drawnRow().nextElementSibling).toHaveTextContent(/^Its properties are asked for next\./);
    expect(drawnRow().previousElementSibling?.contains(screen.queryByTestId("interaction-snap"))).toBe(one === "line");
    fireEvent.click(finish());
    expect(await screen.findByTestId("interaction-property-form")).toBeInTheDocument();
    expect(pointsDrawn()).toBeNull();

    // One more part: before Cancel this part.
    fireEvent.click(screen.getByTestId("interaction-add-part"));
    await draw(second);
    expect(drawnRow().nextElementSibling).toContainElement(screen.getByTestId("interaction-cancel-part"));
    fireEvent.click(finish());
    expect(await screen.findByTestId("interaction-part-count")).toHaveTextContent("2 parts");
    expect(pointsDrawn()).toBeNull();

    // Edit's + Add a part: between its button and the hint.
    fireEvent.click(screen.getByTestId("interaction-back"));
    fireEvent.click(screen.getByTestId("interaction-action-edit"));
    clickMap(pick);
    fireEvent.click(await screen.findByTestId("interaction-add-part"));
    await draw(joins);
    expect(drawnRow().previousElementSibling).toContainElement(screen.getByTestId("interaction-cancel-part"));
    expect(drawnRow().nextElementSibling).toHaveTextContent(/^Draw the new part on the map/);
    fireEvent.click(finish());
    expect(canvas.settings()?.edits).toEqual([expect.objectContaining({ op: "geometry", geometry: expect.objectContaining({ type: several }) })]);
    expect(pointsDrawn()).toBeNull();
  } finally {
    putBack();
  }
});

/** Four corners of an area whose first and third sides cross, in degrees. */
const CROSSED: [number, number][] = [[0.5, 1.5], [1.5, 2.5], [1.5, 1.5], [0.5, 2.5]];

test.each([
  ["the next press on the map", () => pointerOnMap("pointerdown", onScreen([2.5, 2.5]), true), "New area · 4 points"],
  ["Backspace, which takes back a point", () => fireEvent.keyDown(document.body, { key: "Backspace" }), "New area · 3 points"],
  ["Esc, which gives the area up", () => fireEvent.keyDown(document.body, { key: "Escape" }), null],
] as [string, () => void, string | null][])("the node says why a shape drawn was refused in place of its hint, until %s", async (_ending, end, points) => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    await mountCanvas().playMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    const hint = () => screen.queryByText("Its properties are asked for next. Drag to move the map, or press Esc to give up.");
    for (const corner of CROSSED) clickMap(corner);
    expect(hint()).toBeInTheDocument();

    fireEvent.click(finish());
    expect(refusal()).toBe(CROSSED_AREA);
    expect(hint()).toBeNull();
    expect(pointsDrawn()).toBe("New area · 4 points");
    expect(overTheMap()).toEqual([]);

    end();
    expect(refusal()).toBeNull();
    expect(hint()).toBeInTheDocument();
    expect(pointsDrawn()).toBe(points);
  } finally {
    putBack();
  }
});

test("the node says why a reshape was refused in place of Move points' hint, until another way of changing the shape is picked", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    await mountCanvas().playMap();
    await openAction("edit");
    clickMap(MIDDLE_136);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    await waitFor(() => expect(JSON.parse(editedMap().getAttribute("data-corners") ?? "[]")).toHaveLength(4));
    const hint = () => screen.queryByText(/^Drag its points on the map\./);
    expect(hint()).toBeInTheDocument();

    // Its corner at (2, 1) dragged across its far side.
    pointerOnMap("pointerdown", onScreen([2, 1]), true);
    pointerOnMap("pointermove", onScreen([0.5, 0.5]), true);
    pointerOnMap("pointerup", onScreen([0.5, 0.5]), false);
    expect(refusal()).toBe(CROSSED_DRAG);
    expect(hint()).toBeNull();
    expect(overTheMap()).toEqual([]);

    fireEvent.click(screen.getByTestId("interaction-move"));
    expect(refusal()).toBeNull();
    expect(screen.getByText("Hold shift and drag the area on the map to move it. A drag without shift pans the map.")).toBeInTheDocument();
  } finally {
    putBack();
  }
});

test("why one more part of a shape being added was refused shows under its form's lead, and the part keeps its points", async () => {
  const putBack = layOutCanvases();
  try {
    drawnMaps.make = projectingMap;
    await mountCanvas().playMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    for (const corner of [[0.5, 1.5], [2.5, 1.5], [2.5, 3.2]] as [number, number][]) clickMap(corner);
    fireEvent.click(finish());
    fireEvent.click(await screen.findByTestId("interaction-add-part"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));

    // A triangle inside the first.
    for (const corner of [[1.8, 1.7], [2.3, 1.7], [2.3, 2.2]] as [number, number][]) clickMap(corner);
    fireEvent.click(finish());
    expect(refusal()).toBe("It overlaps another part, so the part was not added.");
    expect(screen.getByTestId("interaction-refusal").previousElementSibling).toHaveTextContent(/^Click on the map to add points along the next area/);
    expect(pointsDrawn()).toBe("New area · 3 points");
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(refusal()).toBeNull();
    expect(pointsDrawn()).toBeNull();
  } finally {
    putBack();
  }
});

/**
 * Edit's Move points, on the layer of the one shape *geometry*, picked at
 * *at*, in degrees. `drag` drags the map from one place to another, and
 * `edited` gives the shape the last edit holds, once the map drew that edit
 * and shows its *corners* to drag.
 */
async function movePointsOf(geometry: { type: string; coordinates: unknown }, at: [number, number]) {
  nodeInput.current = { type: "FeatureCollection", features: [{ type: "Feature", geometry, properties: { building_id: 136 } }] };
  drawnMaps.make = projectingMap;
  const canvas = mountCanvas();
  await canvas.playMap();
  await openAction("edit");
  clickMap(at);
  fireEvent.click(await screen.findByTestId("interaction-reshape"));
  await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "reshape"));
  let runs = grammarRuns.length;
  return {
    drag: (from: [number, number], to: [number, number]) => {
      pointerOnMap("pointerdown", onScreen(from), true);
      pointerOnMap("pointermove", onScreen(to), true);
      pointerOnMap("pointerup", onScreen(to), false);
    },
    edited: async (corners: number) => {
      runs += 1;
      await waitFor(() => expect(grammarRuns).toHaveLength(runs));
      await waitFor(() => expect(pointsOn(lastMap())).not.toEqual([]));
      expect(JSON.parse(editedMap().getAttribute("data-corners") ?? "[]")).toHaveLength(corners);
      return (canvas.settings()?.edits?.at(-1) as any).geometry;
    },
  };
}

/** A corner about *x* and *y*, in degrees, where a drag let it go, a pixel being near 0.01 of one, at the height *z*. */
const near = (x: number, y: number, z: number) => [expect.closeTo(x, 1), expect.closeTo(y, 1), z];

test("on an area with heights, a corner added at a midpoint, by a click or by a drag, gets the height halfway between its neighbors', and a corner dragged keeps its own", async () => {
  const putBack = layOutCanvases();
  try {
    const [a, b, c, d] = [[1, 0, 10], [2, 0, 20], [2, 1, 40], [1, 1, 30]];
    const { drag, edited } = await movePointsOf({ type: "Polygon", coordinates: [[a, b, c, d, a]] }, MIDDLE_136);

    // A click on the midpoint of its north side, between 40 and 30.
    clickMap([1.5, 1]);
    const added = [1.5, 1, 35];
    expect(await edited(5)).toEqual({ type: "Polygon", coordinates: [[a, b, c, added, d, a]] });

    // The corner c dragged, and every other corner as it was.
    drag([2, 1], [2.3, 1.2]);
    expect(await edited(5)).toEqual({ type: "Polygon", coordinates: [[a, b, near(2.3, 1.2, 40), added, d, a]] });

    // The midpoint of its west side dragged, between its last corner's 30 and its first one's 10.
    drag([1, 0.5], [0.7, 0.5]);
    expect(await edited(6)).toEqual({ type: "Polygon", coordinates: [[a, b, near(2.3, 1.2, 40), added, d, near(0.7, 0.5, 20), a]] });
  } finally {
    putBack();
  }
});

test("on a line with heights, a corner added at a midpoint, by a click or by a drag, gets the height halfway between its neighbors', and a corner dragged keeps its own", async () => {
  const putBack = layOutCanvases();
  try {
    const [a, b, c] = [[0.5, 1, 10], [1.5, 1, 20], [1.5, 2, 50]];
    const { drag, edited } = await movePointsOf({ type: "LineString", coordinates: [a, b, c] }, [1, 1]);

    // A click on the midpoint of its second part, between 20 and 50.
    clickMap([1.5, 1.5]);
    const added = [1.5, 1.5, 35];
    expect(await edited(4)).toEqual({ type: "LineString", coordinates: [a, b, added, c] });

    // The corner b dragged, then the midpoint before it, between 10 and 20.
    drag([1.5, 1], [1.7, 1.2]);
    expect(await edited(4)).toEqual({ type: "LineString", coordinates: [a, near(1.7, 1.2, 20), added, c] });
    drag([1.1, 1.1], [1.1, 0.6]);
    expect(await edited(5)).toEqual({ type: "LineString", coordinates: [a, near(1.1, 0.6, 15), near(1.7, 1.2, 20), added, c] });
  } finally {
    putBack();
  }
});

test("a point with a height keeps it as it is dragged", async () => {
  const putBack = layOutCanvases();
  try {
    const { drag, edited } = await movePointsOf({ type: "Point", coordinates: [1.5, 1, 12] }, [1.5, 1]);
    drag([1.5, 1], [1.9, 1.4]);
    expect(await edited(1)).toEqual({ type: "Point", coordinates: near(1.9, 1.4, 12) });
  } finally {
    putBack();
  }
});

/** A layer of *features* whose coordinates are in the EPSG system *code*, which it names as geopandas does. */
const inSystem = (code: number, features: any[]) => ({
  type: "FeatureCollection",
  crs: { type: "name", properties: { name: `urn:ogc:def:crs:EPSG::${code}` } },
  features,
});

/**
 * The network's corners and building 136's in UTM zone 31N (EPSG:32631), the
 * zone this ground is in, in metres: the numbers pyproj gives, every digit.
 * The map shows MEETING at (167, 289) of its own pixels, and line 3's corner
 * 2 at (167, 245) and corner 3 at (167, 212).
 */
const UTM_WEST_END: [number, number] = [221765.83654015878, 110636.14838248596];
const UTM_MEETING: [number, number] = [333093.6230430495, 110568.29544570793];
const UTM_EAST_END: [number, number] = [444370.2252399811, 110534.39511881903];
const UTM_LINE_3: [number, number][] = [
  UTM_MEETING, [333117.87729483796, 154795.7547008424], [333141.37253711076, 187966.4395009316], [333169.4138747364, 221137.22062251947],
];
const UTM_NETWORK = inSystem(32631, [
  sidewalk(1, [UTM_WEST_END, UTM_MEETING]),
  sidewalk(2, [UTM_MEETING, UTM_EAST_END]),
  sidewalk(3, UTM_LINE_3),
]);
const UTM_136: [number, number][] = [
  [277404.5603243201, 0], [388719.34910859977, 0], [388736.18772109575, 110547.10570044894], [277438.26352113695, 110597.97252381318],
];

test("a point added to a layer in UTM is an edit in UTM coordinates, at the place clicked on the map", async () => {
  const putBack = layOutCanvases();
  try {
    const stop = (id: number, coordinates: [number, number]) => ({ type: "Feature", geometry: { type: "Point", coordinates }, properties: { stop_id: id } });
    nodeInput.current = inSystem(32631, [stop(1, UTM_MEETING), stop(2, UTM_WEST_END)]);
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: { layer: "input_0", key: "stop_id" } });
    await canvas.playMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));

    // 200 km east and 150 km north of the map's corner, which pyproj has at these UTM coordinates.
    clickAt([200, 250]);
    await waitFor(() => expect(pointsOn(lastMap()).map(km)).toEqual([[200, 150]]));
    fireEvent.click(await screen.findByTestId("interaction-form-submit"));
    expect(canvas.settings()?.edits).toEqual([
      expect.objectContaining({
        op: "add", id: 3, crs: "EPSG:32631",
        geometry: { type: "Point", coordinates: [expect.closeTo(366122.4843, 2), expect.closeTo(149959.3711, 2)] },
      }),
    ]);
  } finally {
    putBack();
  }
});

test("on a network in UTM, At a point picks the lines that meet at the corner under the pointer, as on one in degrees", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = UTM_NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("remove");
    fireEvent.click(screen.getByTestId("interaction-remove-at-a-point"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "corner"));

    // 3 px east of the corner, which the map then draws where it is, with the lines that meet there.
    pointerOnMap("pointermove", [170, 289], false);
    const map = lastMap();
    await waitFor(() => expect(pointsOn(map).map(km)).toEqual([[167, 111]]));
    expect(linesOn(map).map((line) => line.map(km))).toEqual([
      [[56, 111], [167, 111]], [[167, 111], [278, 111]], [[167, 111], [167, 155], [167, 188], [167, 221]],
    ]);
    clickAt([170, 289]);
    await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 3 lines"));
    fireEvent.click(screen.getByTestId("interaction-remove-picked"));
    expect(canvas.settings()?.edits).toEqual([{ op: "remove", ids: [1, 2, 3] }]);
  } finally {
    putBack();
  }
});

test("on a network in UTM, Split writes the line's corners as the layer holds them, to the last digit, and the one it adds in UTM", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = UTM_NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("edit");
    // Line 3 picked by a click between its corners 2 and 3, and split there by
    // another, 2 px east of the point the map shows on it.
    clickAt([167, 230]);
    fireEvent.click(await screen.findByTestId("interaction-split"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "split"));
    pointerOnMap("pointermove", [169, 230], false);
    await waitFor(() => expect(pointsOn(lastMap()).map(km)).toContainEqual([167, 170]));
    clickAt([169, 230]);
    const [redraw, rest] = (canvas.settings()?.edits ?? []) as any[];
    expect(redraw).toMatchObject({ op: "geometry", ids: [3], crs: "EPSG:32631", label: "Split 3" });
    expect(rest).toMatchObject({ op: "add", id: 4, crs: "EPSG:32631", label: "Split 3" });
    const [before, after] = [redraw.geometry.coordinates, rest.geometry.coordinates];
    expect(before.slice(0, -1)).toEqual(UTM_LINE_3.slice(0, 2));
    expect(after.slice(1)).toEqual(UTM_LINE_3.slice(2));
    // Both go through the one point added, 170 km north of the equator by the zone's own northing.
    expect(after[0]).toEqual(before.at(-1));
    expect(km(after[0])).toEqual([333, 170]);
  } finally {
    putBack();
  }
});

test("Move points on an area in UTM writes the corner dragged where it was let go, in UTM, and every other corner as the layer holds it", async () => {
  const putBack = layOutCanvases();
  try {
    const area = { type: "Polygon", coordinates: [closedRing(UTM_136)] };
    nodeInput.current = inSystem(32631, [{ type: "Feature", geometry: area, properties: { building_id: 136, height: 20 } }]);
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas();
    await canvas.playMap();
    await openAction("edit");
    clickMap(MIDDLE_136);
    fireEvent.click(await screen.findByTestId("interaction-reshape"));
    // The map draws its corners where its layer has them.
    await waitFor(() => expect(pointsOn(lastMap()).map(km)).toEqual(expect.arrayContaining([[111, 0], [223, 0], [223, 111], [111, 111]])));

    // The third, which the map shows at (223, 289), dragged 20 px east and 15 px up.
    pointerOnMap("pointerdown", [223, 289], true);
    pointerOnMap("pointermove", [243, 274], true);
    pointerOnMap("pointerup", [243, 274], false);
    const moved = [expect.closeTo(409092.6695, 2), expect.closeTo(125954.2441, 2)];
    expect(canvas.settings()?.edits).toEqual([
      expect.objectContaining({
        op: "geometry", ids: [136], crs: "EPSG:32631",
        geometry: { type: "Polygon", coordinates: [[UTM_136[0], UTM_136[1], moved, UTM_136[3], UTM_136[0]]] },
      }),
    ]);
  } finally {
    putBack();
  }
});

test("a click where the layer's system has no coordinates adds nothing, and the node says why", async () => {
  const putBack = layOutCanvases();
  try {
    nodeInput.current = UTM_NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("add");
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));

    // The map moved to the equator at 93 E, a quarter of the world from the zone's meridian.
    const map = lastMap();
    const [x, y] = toMercator([93, 0]);
    map.zoomTo({ span: WIDE.span, left: x - WIDE.span / 2, bottom: y - WIDE.span / 2 });
    clickAt([SIZE / 2, SIZE / 2]);
    expect(screen.getByTestId("interaction-refusal")).toHaveTextContent("The layer's coordinate system does not reach that place, so nothing was added.");
    expect(loadedLayers(map)).toEqual([]);
    expect(canvas.settings()?.edits ?? []).toEqual([]);
  } finally {
    putBack();
  }
});

/**
 * A network of three sidewalks in Chicago, in Illinois East feet (EPSG:3435),
 * a system the page has to ask the server for: the numbers pyproj gives, every
 * digit. On the map `chicagoMap` draws, 10 m to a pixel, lines 1, 2 and 3 meet
 * at (200, 200) of its own pixels.
 */
const FEET_MEETING: [number, number] = [1178041.5870744614, 1900916.1560031937];
const FEET_LINES = [
  sidewalk(1, [[1175106.1383752443, 1900891.9973496213], FEET_MEETING]),
  sidewalk(2, [FEET_MEETING, [1180977.03653219, 1900940.6834342286]]),
  sidewalk(3, [FEET_MEETING, [1178017.2436535757, 1903851.420689062]]),
];
const chicagoMap = () => {
  const map = projectingMap();
  map.zoomTo({ span: SIZE * 10, left: -9756000, bottom: 5113000 });
  return map;
};

/**
 * The server, for the coordinate systems the page asks it for: *answer* gives
 * each reply, and no other request gets one. Returns the codes it was asked
 * for, and what puts the page's own fetch back.
 */
function standInForTheServer(answer: () => Promise<{ status: number; body: unknown }>) {
  const originalFetch = global.fetch;
  const asked: string[] = [];
  global.fetch = (async (url: string) => {
    const code = String(url).split("/api/coordinate-systems/")[1];
    if (code === undefined) throw new TypeError("Failed to fetch");
    asked.push(decodeURIComponent(code));
    const { status, body } = await answer();
    return { ok: status === 200, status, json: async () => body };
  }) as unknown as typeof fetch;
  return {
    asked,
    leave: () => {
      global.fetch = originalFetch;
    },
  };
}

test("on a network in State Plane feet the tools wait until the server says how it is placed, then pick at a corner, and a line added is written in feet", async () => {
  const putBack = layOutCanvases();
  let answer = () => {};
  const server = standInForTheServer(() => new Promise((resolve) => {
    answer = () => resolve({ status: 200, body: systems["EPSG:3435"] });
  }));
  try {
    nodeInput.current = inSystem(3435, FEET_LINES);
    drawnMaps.make = chicagoMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();
    await openAction("remove");
    fireEvent.click(screen.getByTestId("interaction-remove-at-a-point"));
    const remove = () => screen.getByTestId("interaction-remove-picked");

    // Until the answer comes the map has no tools, as while it draws, and
    // nothing says that anything is wrong.
    expect(document.querySelector("[data-edit-mode]")).toBeNull();
    clickAt([200, 200]);
    expect(remove()).toBeDisabled();
    expect(screen.queryByTestId("interaction-tools-problem")).toBeNull();

    // It comes: a click 3 px off the corner picks the three lines.
    await act(async () => answer());
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "corner"));
    clickAt([203, 200]);
    await waitFor(() => expect(remove()).toHaveTextContent("Remove 3 lines"));

    // Add: a line from that corner, which its end snaps to, to a place 600 m
    // east and 600 m north of it on the map, which pyproj has at these feet.
    fireEvent.click(screen.getByTestId("interaction-back"));
    fireEvent.click(screen.getByTestId("interaction-action-add"));
    await waitFor(() => expect(editedMap()).toHaveAttribute("data-edit-mode", "draw"));
    clickAt([203, 200]);
    clickAt([260, 140]);
    fireEvent.keyDown(document.body, { key: "Enter" });
    fireEvent.click(within(await screen.findByTestId("interaction-field-f_type")).getByLabelText("sidewalk"));
    fireEvent.click(screen.getByTestId("interaction-form-submit"));
    expect(canvas.settings()?.edits).toEqual([
      expect.objectContaining({
        op: "add", id: 4, crs: "EPSG:3435",
        geometry: { type: "LineString", coordinates: [FEET_MEETING, [expect.closeTo(1179497.0479, 2), expect.closeTo(1902396.0523, 2)]] },
      }),
    ]);
    // Asked once, as the layer was opened.
    expect(server.asked).toEqual(["EPSG:3435"]);
  } finally {
    server.leave();
    putBack();
  }
});

test("a layer in a system the server cannot place either gets no tools on the map, and the workbench says why and what to do; a rule still edits it", async () => {
  const putBack = layOutCanvases();
  const server = standInForTheServer(async () => ({ status: 404, body: { error: "no such system" } }));
  try {
    nodeInput.current = inSystem(9999, FEET_LINES);
    drawnMaps.make = chicagoMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await canvas.playMap();

    // On the layer's page: nothing can be drawn into it.
    fireEvent.click(await screen.findByTestId("interaction-layer-input_0"));
    const why = "The map's tools cannot work on this layer: Curio cannot place its coordinate system, EPSG:9999, on the map. Change it to EPSG:4326 upstream.";
    expect(await screen.findByTestId("interaction-tools-problem")).toHaveTextContent(why);
    expect(screen.getByTestId("interaction-action-add")).toBeDisabled();

    // In Remove, where a click would pick, and nowhere on the map.
    fireEvent.click(screen.getByTestId("interaction-action-remove"));
    expect(screen.getByTestId("interaction-tools-problem")).toHaveTextContent(why);
    expect(document.querySelector("[data-edit-mode]")).toBeNull();
    clickAt([200, 200]);
    expect(screen.getByTestId("interaction-remove-picked")).toBeDisabled();

    // A rule needs no map, and says nothing of it.
    fireEvent.click(screen.getByTestId("interaction-remove-by-rule"));
    expect(screen.queryByTestId("interaction-tools-problem")).toBeNull();
    fireEvent.change(screen.getByTestId("interaction-rule-value-0"), { target: { value: "sidewalk" } });
    fireEvent.click(screen.getByTestId("interaction-remove-picked"));
    expect(canvas.settings()?.edits).toEqual([{ op: "remove", where: 'f_type == "sidewalk"' }]);
  } finally {
    server.leave();
    putBack();
  }
});

/** The map's document with its workspace set to *system*, which the map then draws every layer in. */
const documentIn = (system: string) =>
  JSON.stringify({ workspaces: [{ coordinateFormat: system, precisionGrid: 0.01 }], ...JSON.parse(MAP_SPEC) });

/**
 * Networks of three sidewalks on a map whose document sets another system than
 * EPSG:3395, *map*, which draws the corner they meet at, *meeting*, at *at* in
 * its own numbers. The layer is in the system *code*: *ends* are the lines'
 * other ends, 3000 of the map's units west, east and north of that corner, and
 * *clicked* the place 600 east and 600 north of it. The degrees are pyproj's.
 */
const ON_ITS_OWN: Record<string, { map: string; at: [number, number]; code: number; meeting: [number, number]; ends: [number, number][]; clicked: [number, number] }> = {
  "a layer in the map's own system": {
    map: "EPSG:3857", at: [-9754000, 5143500], code: 3857,
    meeting: [-9754000, 5143500], ends: [[-9757000, 5143500], [-9751000, 5143500], [-9754000, 5146500]], clicked: [-9753400, 5144100],
  },
  "a layer in degrees": {
    map: "EPSG:3857", at: [-9754000, 5143500], code: 4326,
    meeting: [-87.62167281301812, 41.88320404003357],
    ends: [[-87.6486222715417, 41.88320404003357], [-87.59472335449453, 41.88320404003357], [-87.62167281301812, 41.90326495794641]],
    clicked: [-87.6162829213134, 41.8872167276681],
  },
  // Long Island in feet.
  "a layer in the map's own system, one the page does not know": {
    map: "EPSG:2263", at: [987000, 212000], code: 2263,
    meeting: [987000, 212000], ends: [[984000, 212000], [990000, 212000], [987000, 215000]], clicked: [987600, 212600],
  },
};

test.each(Object.keys(ON_ITS_OWN))("on a map whose document sets its system, the tools find a corner of %s where the map draws it and write a line where it is clicked, with nothing asked of the server", async (name) => {
  const { map, at, code, meeting, ends: [west, east, north], clicked } = ON_ITS_OWN[name];
  const putBack = layOutCanvases();
  const server = standInForTheServer(async () => ({ status: 404, body: { error: "no such system" } }));
  try {
    nodeInput.current = inSystem(code, [sidewalk(1, [west, meeting]), sidewalk(2, [meeting, east]), sidewalk(3, [meeting, north])]);
    // The corner in the middle of the map, 10 of its units to a pixel.
    drawnMaps.make = () => {
      const drawn = projectingMap();
      drawn.zoomTo({ span: SIZE * 10, left: at[0] - SIZE * 5, bottom: at[1] - SIZE * 5 });
      return drawn;
    };
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await act(async () => {
      await canvas.playMapWith(documentIn(map));
    });
    await openAction("remove");
    fireEvent.click(screen.getByTestId("interaction-remove-at-a-point"));
    await waitFor(() => expect(mapSession(MAP)?.active?.mode).toBe("corner"));

    // 3 px east of the corner, which the map then draws where its layer has it: a click picks the three lines.
    pointerOnMap("pointermove", [203, 200], false);
    await waitFor(() => expect(pointsOn(lastMap())).toEqual([at.map((v) => expect.closeTo(v, 3))]));
    clickAt([203, 200]);
    await waitFor(() => expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 3 lines"));

    // A line from the corner, which its end snaps to, to a place 60 px east and 60 px north of it.
    fireEvent.click(screen.getByTestId("interaction-back"));
    fireEvent.click(screen.getByTestId("interaction-action-add"));
    await waitFor(() => expect(mapSession(MAP)?.active?.mode).toBe("draw"));
    clickAt([203, 200]);
    clickAt([260, 140]);
    fireEvent.keyDown(document.body, { key: "Enter" });
    fireEvent.click(within(await screen.findByTestId("interaction-field-f_type")).getByLabelText("sidewalk"));
    fireEvent.click(screen.getByTestId("interaction-form-submit"));
    expect(canvas.settings()?.edits).toEqual([
      expect.objectContaining({
        op: "add", id: 4, crs: `EPSG:${code}`,
        geometry: { type: "LineString", coordinates: [meeting, clicked.map((v) => expect.closeTo(v, 6))] },
      }),
    ]);
    expect(server.asked).toEqual([]);
  } finally {
    server.leave();
    putBack();
  }
});

test("on a map in a system the server cannot place, a layer in another gets no tools, and the workbench names the map's system and says what to do", async () => {
  const putBack = layOutCanvases();
  const server = standInForTheServer(async () => ({ status: 404, body: { error: "no such system" } }));
  try {
    nodeInput.current = NETWORK;
    drawnMaps.make = projectingMap;
    const canvas = mountCanvas({ settings: NETWORK_KEYED });
    await act(async () => {
      await canvas.playMapWith(documentIn("EPSG:9998"));
    });
    fireEvent.click(await screen.findByTestId("interaction-layer-input_0"));
    expect(await screen.findByTestId("interaction-tools-problem")).toHaveTextContent(
      "The map's tools cannot work on this layer: Curio cannot place the map's coordinate system, EPSG:9998. Set coordinateFormat to EPSG:3395 in the map's document.",
    );
    expect(screen.getByTestId("interaction-action-add")).toBeDisabled();
    fireEvent.click(screen.getByTestId("interaction-action-remove"));
    expect(mapSession(MAP)?.active ?? null).toBeNull();
    // The layer's own system is known: only the map's is asked for.
    expect(server.asked).toEqual(["EPSG:9998"]);
  } finally {
    server.leave();
    putBack();
  }
});
