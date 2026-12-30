/**
 * The Map Editor node's Edit view (#662, `LayerWorkbench`), linked to an
 * Autark map: the layers it finds on its input, by geometry; the tools it lends
 * two maps that draw in two systems; a new layer and its properties; a
 * property added to a layer; an edit on a layer other than the node's,
 * which names that layer and its id column; the Edit form's words on how to
 * pick a feature, with the article its noun takes; a feature picked on a
 * layer other than the one the node starts on, which stays picked across the
 * node's first edit (#1111); the log's head, which counts the edits of every
 * layer; a pick, and what the node lights up, under the
 * name the map reads the layer by; and the tools for a network of lines: Snap ends
 * to corners in Add, on by default, At a point and In a box in Remove's Pick
 * by, whose pick Click keeps, and Split, a shape mode of a line picked in
 * Edit, with the edits it writes: the rest of the line keeps its values, under
 * an id that follows an agent's adds too.
 */
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { NodeBehaviorData, UseNodeStateReturn } from "../../../registry/types";
import { getByTooltip } from "../../_support/tooltips";

const mockFlowContext = React.createContext<Record<string, any>>({});
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => require("react").useContext(mockFlowContext),
}));
let mockSources: any[] = [];
/** The rasters the node reads beside them, by their names: they are no layer of its list. */
let mockRasters: string[] = [];
jest.mock("../../../utils/autkInput", () => ({
  ...jest.requireActual("../../../utils/autkInput"),
  readAutkInput: jest.fn(() => Promise.resolve({
    frames: [...mockSources.map((s: any) => ({ name: s.named ? s.outputTableName : null, ...s.frame })), ...mockRasters.map((name) => ({ name }))],
  })),
  autkSourcesFrom: jest.fn(() => ({ sources: mockSources })),
}));
jest.mock("../../../adapters/node/autkGrammarBehavior", () => ({
  useAutkGrammarBehavior: () => ({ applyGrammar: jest.fn().mockResolvedValue(undefined), contentComponent: <div data-testid="autark-map" /> }),
}));

import { useEditFeaturesBehavior } from "../../../adapters/node/editFeaturesBehavior";
import { NodeType } from "../../../constants";
import { editFeaturesCode, readEditFeaturesCode, type EditFeaturesSettings } from "../../../utils/editFeatures/editFeatures";
import { mapSession, registerEditMap } from "../../../utils/editFeatures/mapEditBus";
import { editSelection } from "../../../utils/editFeatures/mapEditSelection";

const NODE = "edit-1";
const INPUT = { path: "art_layers", dataType: "dict" };
const square = { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] };
const BUILDINGS = {
  outputTableName: "table_osm_buildings",
  named: true,
  layerType: "buildings",
  geojsonObject: {
    type: "FeatureCollection",
    features: [
      { type: "Feature", geometry: square, properties: { building_id: 119, height: 240 } },
      { type: "Feature", geometry: square, properties: { building_id: 136, height: 60 } },
    ],
  },
};
const ROADS = {
  outputTableName: "table_osm_roads",
  named: true,
  layerType: "roads",
  geojsonObject: {
    type: "FeatureCollection",
    features: [
      { type: "Feature", geometry: { type: "LineString", coordinates: [[0, 2], [4, 2]] }, properties: { osm_id: 7, highway: "primary" } },
      { type: "Feature", geometry: { type: "LineString", coordinates: [[0, 3], [4, 3]] }, properties: { osm_id: 8, highway: "primary" } },
    ],
  },
};

function nodeState(): UseNodeStateReturn {
  return { output: { code: "", content: "" }, setOutput: jest.fn(), code: "", setCode: jest.fn() } as unknown as UseNodeStateReturn;
}

/**
 * The node only edits on an Autark map it feeds and is linked to (an
 * interaction edge between them): every test mounts it so.
 */
const LINKED = {
  nodes: [
    { id: "map", type: "curio.builtin/autk-grammar", data: { title: "Downtown Chicago layers" } },
  ],
  edges: [
    { source: NODE, target: "map", sourceHandle: "out", targetHandle: "in" },
    { source: "map", target: NODE, sourceHandle: "in/out", targetHandle: "in/out", type: "BIDIRECTIONAL_EDGE" },
  ],
};

/** The node on a canvas that keeps what it writes, its code holding *before*, or no edits yet. */
function mountLive(canvas: { nodes?: any[]; edges?: any[] } = LINKED, before?: EditFeaturesSettings) {
  const updateDataNode = jest.fn();
  // What the node selects, as the interaction edges take it to the map.
  const sent = jest.fn();
  const first = { nodeId: NODE, input: INPUT, defaultCode: editFeaturesCode(undefined), code: editFeaturesCode(before), interactionsCallback: sent };
  const held: { setLive?: React.Dispatch<React.SetStateAction<any>> } = {};
  function Canvas({ children }: { children: React.ReactNode }) {
    const [live, setLive] = React.useState<any>(first);
    held.setLive = setLive;
    const flow = {
      nodes: [{ id: NODE, type: "curio.builtin/edit-features", data: live }, ...(canvas.nodes ?? [])],
      edges: canvas.edges ?? [],
      markNodeStale: jest.fn(),
      updateDataNode: (id: string, data: any) => {
        updateDataNode(id, data);
        setLive(data);
      },
    };
    return <mockFlowContext.Provider value={flow}>{children}</mockFlowContext.Provider>;
  }
  const state = nodeState();
  function Host() {
    const live = React.useContext(mockFlowContext).nodes[0].data;
    const behavior = useEditFeaturesBehavior(live as unknown as NodeBehaviorData, state);
    return <>{behavior.contentComponent}</>;
  }
  render(
    <Canvas>
      <Host />
    </Canvas>,
  );
  // The edits the node's code holds now, as the node reads them.
  const settings = () => {
    const read = readEditFeaturesCode(updateDataNode.mock.calls[updateDataNode.mock.calls.length - 1]?.[1]?.code);
    return "problem" in read ? undefined : read.settings;
  };
  // A pick on the linked map, as the interaction edge brings it to the node
  // (useInteractions): the map's selection, in the node's `data.interactions`.
  const pickOnMap = (details: Record<string, any>) =>
    act(() => {
      held.setLive?.((data: any) => ({ ...data, interactions: [{ nodeId: "map", details, priority: 1 }] }));
    });
  return { updateDataNode, settings, state, sent, pickOnMap };
}

beforeEach(() => {
  mockSources = [ROADS, BUILDINGS];
  mockRasters = [];
});

test("the Edit view lists the input's layers by the geometry of their features", async () => {
  mountLive();
  const list = await screen.findByTestId("interaction-layers");
  expect(list).toHaveTextContent("Found 2 layers in 2 geometry types. Pick a layer to work on:");
  expect(within(list).getByText("Lines · LineString")).toBeInTheDocument();
  expect(within(list).getByText("Areas · Polygon")).toBeInTheDocument();
  expect(screen.getByTestId("interaction-layer-table_osm_roads")).toHaveTextContent("table_osm_roads · 2 lines");
  expect(screen.getByTestId("interaction-layer-table_osm_roads")).toHaveTextContent("properties: highway");
  expect(screen.getByTestId("interaction-layer-table_osm_buildings")).toHaveTextContent("table_osm_buildings · 2 areas");
  fireEvent.click(screen.getByTestId("interaction-layer-table_osm_roads"));
  const active = screen.getByTestId("interaction-active-layer");
  expect(active).toHaveAttribute("data-kind", "lines");
  expect(active).toHaveTextContent("What do you want to do?");
  expect(screen.getByTestId("interaction-action-add")).toHaveTextContent("+ Add lines");
  expect(screen.getByTestId("interaction-action-remove")).toHaveTextContent("Remove lines");
  // The drawing is on the linked map: the node has no map of its own.
  fireEvent.click(screen.getByTestId("interaction-action-add"));
  expect(screen.queryByTestId("interaction-edit-map")).toBeNull();
});

test("fed by two data nodes, feeding an Autark map and linked to it, the node edits on the map and hands on both circles", async () => {
  // The data nodes feed the node, the node feeds the map, and an interaction
  // edge links the node and the map, as two Autark views are linked.
  mockSources = [{ ...ROADS, outputTableName: "input_0", named: false }, { ...BUILDINGS, outputTableName: "input_1", named: false }];
  const { state } = mountLive({
    nodes: [
      { id: "roads", type: "curio.builtin/data-loading", data: { title: "Roads" } },
      { id: "buildings", type: "curio.builtin/data-loading", data: { title: "Buildings" } },
      { id: "map", type: "curio.builtin/autk-grammar", data: { title: "Downtown Chicago layers" } },
    ],
    edges: [
      { source: "roads", target: NODE, sourceHandle: "out", targetHandle: "in_0" },
      { source: "buildings", target: NODE, sourceHandle: "out", targetHandle: "in_1" },
      { source: NODE, target: "map", sourceHandle: "out", targetHandle: "in" },
      { source: NODE, target: "map", sourceHandle: "in/out", targetHandle: "in/out", type: "BIDIRECTIONAL_EDGE" },
    ],
  });
  expect(await screen.findByTestId("interaction-connected")).toHaveTextContent("Linked to Downtown Chicago layers");
  // Each circle's layer goes by the node that feeds it.
  expect(await screen.findByTestId("interaction-layer-input_0")).toHaveTextContent("Roads");
  expect(screen.getByTestId("interaction-layer-input_1")).toHaveTextContent("Buildings");
  // The code hands the step both circles, and names their layers input_0, input_1.
  await waitFor(() => expect((state.setCode as jest.Mock).mock.calls.at(-1)?.[0]).toContain("curio_edit_features([input_0, input_1], [], by_input=True)"));
  // The drawing happens on the linked map, not on an edit map of the node's own.
  fireEvent.click(screen.getByTestId("interaction-layer-input_0"));
  fireEvent.click(screen.getByTestId("interaction-action-add"));
  expect(screen.queryByTestId("interaction-edit-map")).toBeNull();
});

test("linked to two maps, the node lends each tools that place the layer in the system that map draws in, and one in a system the server cannot place gets none, which the form says", async () => {
  const originalFetch = global.fetch;
  global.fetch = (async () => ({ ok: false, status: 404, json: async () => ({ error: "no such system" }) })) as unknown as typeof fetch;
  const maps = ["downtown", "lakefront"];
  /** *mapId* drawn, its document setting *system*, or none, which is EPSG:3395. */
  const drawIn = (mapId: string, system?: string) => act(() => registerEditMap(mapId, {}, undefined, undefined, system));
  /** Where the tools lent *mapId* have the east end of road 7. */
  const roadOn = (mapId: string) => mapSession(mapId)?.active?.coordinates.toMap([4, 2]);
  // Where pyproj has it in EPSG:3395 and in EPSG:3857.
  const [inWorldMercator, inWebMercator] = [221194.077, 222684.209].map((y) => [expect.closeTo(445277.963, 2), expect.closeTo(y, 2)]);
  try {
    drawIn("downtown");
    drawIn("lakefront", "EPSG:3857");
    mountLive({
      nodes: maps.map((id) => ({ id, type: "curio.builtin/autk-grammar", data: { title: id } })),
      edges: maps.flatMap((id) => [
        { source: NODE, target: id, sourceHandle: "out", targetHandle: "in" },
        { source: id, target: NODE, sourceHandle: "in/out", targetHandle: "in/out", type: "BIDIRECTIONAL_EDGE" },
      ]),
    });
    fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
    fireEvent.click(screen.getByTestId("interaction-action-add"));
    await waitFor(() => expect(roadOn("downtown")).toEqual(inWorldMercator));
    expect(roadOn("lakefront")).toEqual(inWebMercator);
    expect(screen.queryByTestId("interaction-tools-problem")).toBeNull();

    // The second map drawn again in a system the server does not know: the first map keeps its tools.
    drawIn("lakefront", "EPSG:9998");
    expect(await screen.findByTestId("interaction-tools-problem")).toHaveTextContent("Curio cannot place the map's coordinate system, EPSG:9998.");
    expect(roadOn("lakefront")).toBeUndefined();
    expect(roadOn("downtown")).toEqual(inWorldMercator);
    fireEvent.click(screen.getByTestId("interaction-back"));
    expect(screen.getByTestId("interaction-action-add")).toBeEnabled();
  } finally {
    act(() => maps.forEach((id) => registerEditMap(id, null)));
    global.fetch = originalFetch;
  }
});

test("a new layer is made with its geometry and properties, and the node's code makes it", async () => {
  const { settings, state } = mountLive();
  fireEvent.click(await screen.findByTestId("interaction-new-layer-open"));
  fireEvent.change(screen.getByTestId("interaction-new-layer-name"), { target: { value: "cooling_centers" } });
  fireEvent.click(screen.getByTestId("interaction-new-layer-Point"));
  fireEvent.click(screen.getByTestId("interaction-new-layer-create"));
  expect(settings()?.newLayers).toEqual([{ name: "cooling_centers", geometry: "Point", properties: [{ name: "name", type: "text", required: true }] }]);
  expect((state.setCode as jest.Mock).mock.calls.at(-1)[0]).toContain('new_layers=[{"name": "cooling_centers", "geometry": "Point"');
  // It is picked, ready to draw into.
  await waitFor(() => expect(screen.getByTestId("interaction-active-layer")).toHaveAttribute("data-layer", "cooling_centers"));
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByText("← All layers"));
  expect(screen.getByTestId("interaction-layer-cooling_centers")).toHaveTextContent("new layer · 0 points");
});

test("a property added to a layer is an add_column edit, and a second layer's edit names it and its id column", async () => {
  const { settings } = mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_buildings"));
  fireEvent.click(screen.getByTestId("interaction-action-property"));
  fireEvent.change(screen.getByTestId("interaction-property-name"), { target: { value: "kind" } });
  fireEvent.change(screen.getByTestId("interaction-property-value"), { target: { value: "office" } });
  fireEvent.click(screen.getByTestId("interaction-property-add"));
  expect(settings()).toEqual({
    layer: "table_osm_buildings",
    key: "building_id",
    edits: [{ op: "add_column", column: "kind", value: "office" }],
  });
  fireEvent.click(screen.getByText("← All layers"));
  // The property added is one of the layer's properties now.
  expect(screen.getByTestId("interaction-layer-table_osm_buildings")).toHaveTextContent("kind");
  fireEvent.click(screen.getByTestId("interaction-layer-table_osm_roads"));
  fireEvent.click(screen.getByTestId("interaction-action-property"));
  fireEvent.change(screen.getByTestId("interaction-property-name"), { target: { value: "surface" } });
  fireEvent.click(screen.getByTestId("interaction-property-add"));
  expect(settings()?.keys).toEqual({ table_osm_roads: "osm_id" });
  expect(settings()?.edits?.[1]).toEqual({ op: "add_column", layer: "table_osm_roads", column: "surface", value: null });
});

test("nothing picked yet, the Edit form says how to pick a feature, with the article its noun takes: a line, an area", async () => {
  mountLive();
  // The sentence under the form's title, whole.
  const lead = () => within(screen.getByTestId("interaction-active-layer")).getByText(/to select it\. Shift-click adds one\.$/).textContent;
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
  expect(screen.getByTestId("interaction-action-edit")).toHaveTextContent("Change a line's shape or its values.");
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  expect(lead()).toBe("Click a line on the map to select it. Shift-click adds one.");
  // The buildings are areas.
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByText("← All layers"));
  fireEvent.click(screen.getByTestId("interaction-layer-table_osm_buildings"));
  expect(screen.getByTestId("interaction-action-edit")).toHaveTextContent("Change an area's shape or its values.");
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  expect(lead()).toBe("Click an area on the map to select it. Shift-click adds one.");
});

test("a building picked on the second layer stays picked across the node's first edit, which writes that layer and its key into its code (#1111)", async () => {
  // No edits yet, the node starts on the roads, the first layer with an id
  // column: an edit on the buildings is the one that first writes their
  // layer and its key into the node's code.
  const { updateDataNode, settings, sent, pickOnMap } = mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_buildings"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  // Building 119 picked on the linked map: its form opens, with its height.
  pickOnMap(editSelection([119], "building_id", "table_osm_buildings"));
  expect(screen.getByTestId("interaction-active-layer")).toHaveTextContent("Area · 119");
  const height = screen.getByTestId("interaction-field-height") as HTMLInputElement;
  expect(height.value).toBe("240");
  // Nothing written yet: Apply is the node's first edit.
  expect(updateDataNode).not.toHaveBeenCalled();
  fireEvent.change(height, { target: { value: "300" } });
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  // The edit is written, and with it the layer and its key.
  expect(settings()).toEqual({
    layer: "table_osm_buildings",
    key: "building_id",
    edits: [{ op: "set", ids: [119], column: "height", value: 300 }],
  });
  // The building is still picked: its form stays open for it.
  const form = screen.getByTestId("interaction-active-layer");
  const dropped =
    within(form).queryByTestId("interaction-selection") === null
      ? "the node's first edit, which wrote the layer table_osm_buildings and its key building_id into the node's code, "
        + `dropped the pick: the Edit form no longer shows building 119, and reads "${form.textContent}"`
      : null;
  expect(dropped).toBeNull();
  expect(form).toHaveTextContent("Area · 119");
  // Its field shows the height just written, with nothing left to apply.
  expect((screen.getByTestId("interaction-field-height") as HTMLInputElement).value).toBe("300");
  expect(screen.getByTestId("interaction-form-submit")).toBeDisabled();
  // What the node selects still names it, for the map to light up.
  expect(sent).toHaveBeenLastCalledWith(editSelection([119], "building_id", "table_osm_buildings", NodeType.EDIT_FEATURES), NODE);
});

/** Picks building 119 on the map, which draws the node's layer *layer* as *table*: its form opens, and what the node lights up names that table. */
async function pickedAs(layer: string, table: string, { sent, pickOnMap }: ReturnType<typeof mountLive>) {
  fireEvent.click(await screen.findByTestId(`interaction-layer-${layer}`));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  pickOnMap(editSelection([119], "building_id", table));
  expect(screen.getByTestId("interaction-active-layer")).toHaveTextContent("Area · 119");
  expect(sent).toHaveBeenLastCalledWith(editSelection([119], "building_id", table, NodeType.EDIT_FEATURES), NODE);
}

test("on a map's second circle, the table after one with no shapes is picked and lit by the circle's name, as the map draws it", async () => {
  mockSources = [{ ...BUILDINGS, outputTableName: "input_1", named: false, frame: { fromBundle: true, index: 1, circle: 0 } }];
  await pickedAs("input_1", "input_1", mountLive({
    nodes: [...LINKED.nodes, { id: "roads", type: "curio.builtin/data-loading", data: { title: "Roads" } }],
    edges: [
      { source: "roads", target: "map", sourceHandle: "out", targetHandle: "in" },
      { ...LINKED.edges[0], targetHandle: "in_1" },
      LINKED.edges[1],
    ],
  }));
});

/** The linked map, drawn: its one layer draws the table *table*. */
const mapDraws = (table: string) => act(() => registerEditMap("map", {
  layerManager: { searchByLayerId: (id: string) => (id === table ? { layerInfo: { id } } : undefined) },
}));

test("a layer with a name, which the map's document reads by its input's name, is picked and lit by that one", async () => {
  mockSources = [{ ...BUILDINGS, frame: { circle: 0 } }];
  mapDraws("input_0");
  try {
    await pickedAs("table_osm_buildings", "input_0", mountLive());
  } finally {
    act(() => registerEditMap("map", null));
  }
});

test("a layer whose tools are open before the map draws is worked on by the name the map then draws it under", async () => {
  mockSources = [{ ...BUILDINGS, frame: { circle: 0 } }];
  mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_buildings"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  expect(mapSession("map")?.active?.table).toBe("table_osm_buildings");
  mapDraws("input_0");
  try {
    expect(mapSession("map")?.active?.table).toBe("input_0");
  } finally {
    act(() => registerEditMap("map", null));
  }
});

test("a new layer cannot take the name of a raster the node reads, which its list does not show", async () => {
  mockRasters = ["dem"];
  mountLive();
  fireEvent.click(await screen.findByTestId("interaction-new-layer-open"));
  expect(screen.queryByTestId("interaction-layer-dem")).toBeNull();
  fireEvent.change(screen.getByTestId("interaction-new-layer-name"), { target: { value: "dem" } });
  expect(screen.getByTestId("interaction-new-layer")).toHaveTextContent("The map already has a layer with that name");
  expect(screen.getByTestId("interaction-new-layer-create")).toBeDisabled();
});

test("Add on a layer of lines offers Snap ends to corners, on by default, which the map's drawing takes; a layer of areas offers none", async () => {
  mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
  fireEvent.click(screen.getByTestId("interaction-action-add"));
  const snap = screen.getByTestId("interaction-snap");
  expect(snap).toHaveAttribute("role", "switch");
  expect(snap).toBeChecked();
  expect(getByTooltip(document.body, "An end within 10 px of a corner joins it")).toHaveTextContent("Snap ends to corners");
  await waitFor(() => expect(mapSession("map")?.active).toMatchObject({ table: "table_osm_roads", mode: "draw", snap: true }));
  // Switched off, a line drawn ends where it was clicked.
  fireEvent.click(snap);
  expect(screen.getByTestId("interaction-snap")).not.toBeChecked();
  await waitFor(() => expect(mapSession("map")?.active?.snap).toBeUndefined());
  expect(mapSession("map")?.active?.mode).toBe("draw");
  // The buildings are areas: their Add has nothing to snap.
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByText("← All layers"));
  fireEvent.click(screen.getByTestId("interaction-layer-table_osm_buildings"));
  fireEvent.click(screen.getByTestId("interaction-action-add"));
  await waitFor(() => expect(mapSession("map")?.active).toMatchObject({ table: "table_osm_buildings", mode: "draw" }));
  expect(screen.queryByTestId("interaction-snap")).toBeNull();
  expect(mapSession("map")?.active?.snap).toBeUndefined();
});

test("Remove on a layer of lines picks by a click, a rule, At a point or In a box, each saying on hover what it picks; Edit, and Remove on a layer of areas, pick by a click or a rule", async () => {
  const { settings, pickOnMap } = mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
  fireEvent.click(screen.getByTestId("interaction-action-remove"));
  const form = screen.getByTestId("interaction-active-layer");
  expect(screen.getByTestId("interaction-remove-at-a-point")).toHaveAttribute("data-tooltip", "Pick every line that meets at a corner");
  expect(screen.getByTestId("interaction-remove-in-a-box")).toHaveAttribute("data-tooltip", "Pick the lines in a box you drag with Shift held");

  // In a box: the map picks the lines in a box dragged with Shift held.
  fireEvent.click(screen.getByTestId("interaction-remove-in-a-box"));
  expect(screen.getByTestId("interaction-remove-in-a-box")).toHaveAttribute("aria-checked", "true");
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe("box"));
  expect(form).toHaveTextContent("Hold Shift and drag a box on the map. Every line with a corner in it is picked.");
  pickOnMap(editSelection([8], "osm_id", "table_osm_roads"));
  expect(form).toHaveTextContent("1 line in the box.");
  expect(screen.getByTestId("interaction-remove-picked")).toHaveTextContent("Remove 1 line");

  // At a point: the map picks every line that meets at a corner clicked,
  // a pick of its own.
  fireEvent.click(screen.getByTestId("interaction-remove-at-a-point"));
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe("corner"));
  expect(form).toHaveTextContent("Click a corner on the map to pick every line that meets there. Shift-click adds another.");
  expect(screen.getByTestId("interaction-remove-picked")).toBeDisabled();
  pickOnMap(editSelection([7, 8], "osm_id", "table_osm_roads"));
  expect(form).toHaveTextContent("2 lines picked.");
  // Remove 2 lines: one removal of both, as a click's pick is removed.
  fireEvent.click(screen.getByTestId("interaction-remove-picked"));
  expect(settings()?.edits).toEqual([{ op: "remove", ids: [7, 8] }]);

  // Click: the map picks by a click again.
  fireEvent.click(within(screen.getByRole("radiogroup", { name: "Pick by" })).getByRole("radio", { name: "Click" }));
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe("select"));

  // Edit picks by a click or a rule alone.
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  expect(screen.queryByTestId("interaction-remove-at-a-point")).toBeNull();
  expect(screen.queryByTestId("interaction-remove-in-a-box")).toBeNull();
  // So does Remove on the buildings, which are areas.
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByText("← All layers"));
  fireEvent.click(screen.getByTestId("interaction-layer-table_osm_buildings"));
  fireEvent.click(screen.getByTestId("interaction-action-remove"));
  expect(screen.getByTestId("interaction-remove-by-rule")).toBeInTheDocument();
  expect(screen.queryByTestId("interaction-remove-at-a-point")).toBeNull();
  expect(screen.queryByTestId("interaction-remove-in-a-box")).toBeNull();
});

test("the log's head counts the edits of every layer, a new one's among them, and none that is switched off", async () => {
  mountLive(LINKED, {
    layer: "table_osm_buildings",
    key: "building_id",
    keys: { table_osm_roads: "osm_id" },
    newLayers: [{ name: "findings", geometry: "Polygon" }],
    edits: [
      { op: "remove", ids: [119] },
      { op: "remove", ids: [7], layer: "table_osm_roads" },
      { op: "set", ids: [8], column: "highway", value: "footway", layer: "table_osm_roads" },
      { op: "add", id: "new-1", geometry: square, layer: "findings" },
      { op: "add", id: "new-2", geometry: square, layer: "findings", enabled: false },
    ],
  });
  await waitFor(() => expect(screen.getByTestId("interaction-counts")).toHaveTextContent(/^2 removed, 1 changed, 1 added$/));
});

test("Split, a shape mode of a line picked in Edit, writes the line redrawn up to the point and the rest as a new line with its values, both labelled Split and its id, which the log's head counts", async () => {
  const { updateDataNode, settings, pickOnMap } = mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  pickOnMap(editSelection([7], "osm_id", "table_osm_roads"));
  const form = screen.getByTestId("interaction-active-layer");
  expect(form).toHaveTextContent("Line · 7");
  const split = screen.getByTestId("interaction-split");
  expect(split).toHaveAttribute("data-tooltip", "Split the line where you click");
  fireEvent.click(split);
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe("split"));
  expect(form).toHaveTextContent("Click the line on the map where it should split. Both parts keep its values; the part after the click gets the next osm_id.");

  // The map's click lands on line 7: at its end it does not split, and the
  // words that say why come back; nothing is written.
  const session = mapSession("map")!;
  const line = session.active!.features.find((feature) => feature.id === 7)!;
  let refused: string | null | undefined;
  act(() => {
    refused = session.onSplit?.(line, { piece: 0, segment: 0, t: 0 });
  });
  expect(refused).toBe("That is an end of the line, so it was not split.");
  expect(updateDataNode).not.toHaveBeenCalled();

  // A quarter of the way along, it splits there: line 7 up to the point, and
  // the rest as line 9, the layer's next osm_id, with line 7's highway.
  act(() => {
    refused = session.onSplit?.(line, { piece: 0, segment: 0, t: 0.25 });
  });
  expect(refused).toBeNull();
  expect(settings()?.edits).toMatchObject([
    { op: "geometry", ids: [7], geometry: { type: "LineString", coordinates: [[0, 2], [1, 2]] }, label: "Split 7" },
    { op: "add", id: 9, geometry: { type: "LineString", coordinates: [[1, 2], [4, 2]] }, values: { highway: "primary" }, label: "Split 7" },
  ]);
  await waitFor(() => expect(screen.getByTestId("interaction-counts")).toHaveTextContent("0 removed, 0 changed, 1 redrawn, 1 added"));

  // The buildings are areas: their shapes do not split.
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByText("← All layers"));
  fireEvent.click(screen.getByTestId("interaction-layer-table_osm_buildings"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  pickOnMap(editSelection([119], "building_id", "table_osm_buildings"));
  expect(screen.getByTestId("interaction-active-layer")).toHaveTextContent("Area · 119");
  expect(screen.getByTestId("interaction-move")).toBeInTheDocument();
  expect(screen.queryByTestId("interaction-split")).toBeNull();
});

test("a building that a script stored in a zone of UTM is picked and reshaped where the layer, in degrees, has it", async () => {
  // Beside Wall Street: the call names the zone, as example 47's does, and the edit does not.
  const lot = [[-74.0142, 40.709], [-74.0138, 40.709], [-74.0138, 40.7093], [-74.0142, 40.709]];
  const geojsonObject = {
    type: "FeatureCollection",
    crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::4326" } },
    features: [{ type: "Feature", geometry: { type: "Polygon", coordinates: [lot] }, properties: { building_id: 119, height: 240 } }],
  };
  mockSources = [{ ...BUILDINGS, geojsonObject }];
  const site = [[583300, 4507000], [583340, 4507000], [583340, 4507030], [583300, 4507000]];
  mountLive(LINKED, {
    layer: "table_osm_buildings", key: "building_id", crs: "EPSG:32618",
    edits: [{ op: "add", id: 2000, geometry: { type: "Polygon", coordinates: [site] }, values: { height: 60 } }],
  });
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_buildings"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  await waitFor(() => expect(mapSession("map")?.active?.features.map((feature) => feature.id)).toEqual([119, 2000]));
  const [before, added] = mapSession("map")!.active!.features;
  expect(before.geometry!.coordinates).toEqual([lot]);
  const [corners] = added.geometry!.coordinates;
  expect(corners[0]).toEqual([expect.closeTo(-74.01385189, 7), expect.closeTo(40.70970538, 7)]);
  expect(corners).toHaveLength(site.length);
});

/** Line *id* of the roads picked in Edit, with Split on, split at *t* along its one segment, as the map's click splits it. */
async function splitRoad(pickOnMap: (details: Record<string, any>) => void, id: number, t: number) {
  pickOnMap(editSelection([id], "osm_id", "table_osm_roads"));
  fireEvent.click(await screen.findByTestId("interaction-split"));
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe("split"));
  const session = mapSession("map")!;
  const line = session.active!.features.find((feature) => feature.id === id)!;
  act(() => {
    expect(session.onSplit?.(line, { piece: 0, segment: 0, t })).toBeNull();
  });
}

test("the rest of a line split, and a line drawn in Add, take an id after an agent's add, which names the layer", async () => {
  // Road 9, an agent's: its add names the roads, the node's own layer.
  const agents = {
    op: "add" as const,
    layer: "table_osm_roads",
    id: 9,
    geometry: { type: "LineString", coordinates: [[0, 4], [4, 4]] },
    values: { highway: "service" },
  };
  const { settings, pickOnMap } = mountLive(LINKED, { layer: "table_osm_roads", key: "osm_id", edits: [agents] });
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  await splitRoad(pickOnMap, 7, 0.25);
  // The rest is road 10. Under 9 too, the map and the run would skip it, and
  // three quarters of road 7 would be gone.
  expect(settings()?.edits).toMatchObject([agents, { op: "geometry", ids: [7] }, { op: "add", id: 10, label: "Split 7" }]);
  await waitFor(() => expect(mapSession("map")?.active?.features.map((feature) => feature.id)).toEqual([7, 8, 9, 10]));

  // The line drawn next is road 11.
  fireEvent.click(screen.getByTestId("interaction-back"));
  fireEvent.click(screen.getByTestId("interaction-action-add"));
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe("draw"));
  act(() => {
    mapSession("map")!.onDrawn({ type: "LineString", coordinates: [[0, 5], [4, 5]] });
  });
  fireEvent.click(within(await screen.findByTestId("interaction-field-highway")).getByLabelText("primary"));
  fireEvent.click(screen.getByTestId("interaction-form-submit"));
  expect(settings()?.edits?.[3]).toMatchObject({ op: "add", id: 11, values: { highway: "primary" } });
});

test("the rest of a line split keeps every value the line holds, those no line before the 200th holds among them, but a list or an object, which an edit cannot hold", async () => {
  // 250 ways, each with its own tags alone, as OpenStreetMap has them.
  const own: Record<string, unknown> = { kerb: "lowered", tactile_paving: true, width: 1.8, tags: ["a", "b"], source: { year: 2024 }, surface: null };
  const features = Array.from({ length: 250 }, (_, i) => ({
    type: "Feature",
    geometry: { type: "LineString", coordinates: [[0, i / 10], [4, i / 10]] },
    properties: { osm_id: i + 1, highway: "footway", ...(i + 1 === 230 ? own : {}) },
  }));
  mockSources = [{ ...ROADS, geojsonObject: { type: "FeatureCollection", features } }];
  const { settings, pickOnMap } = mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
  fireEvent.click(screen.getByTestId("interaction-action-edit"));
  await splitRoad(pickOnMap, 230, 0.5);
  const [redraw, rest] = settings()?.edits ?? [];
  expect(redraw).toMatchObject({ op: "geometry", ids: [230], label: "Split 230" });
  expect(rest).toMatchObject({ op: "add", id: 251, label: "Split 230" });
  expect(rest.values).toEqual({ highway: "footway", kerb: "lowered", tactile_paving: true, width: 1.8 });
});

test.each([
  ["At a point", "interaction-remove-at-a-point", "corner"],
  ["In a box", "interaction-remove-in-a-box", "box"],
])("Click takes Remove's %s back to picking by a click, with the lines it picked still picked", async (_name, control, mode) => {
  const { settings, pickOnMap } = mountLive();
  fireEvent.click(await screen.findByTestId("interaction-layer-table_osm_roads"));
  fireEvent.click(screen.getByTestId("interaction-action-remove"));
  fireEvent.click(screen.getByTestId(control));
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe(mode));
  pickOnMap(editSelection([7, 8], "osm_id", "table_osm_roads"));
  const byClick = within(screen.getByRole("radiogroup", { name: "Pick by" })).getByRole("radio", { name: "Click" });
  expect(byClick).toHaveAttribute("aria-checked", "false");
  fireEvent.click(byClick);
  await waitFor(() => expect(mapSession("map")?.active?.mode).toBe("select"));
  expect(screen.getByTestId(control)).toHaveAttribute("aria-checked", "false");
  expect(byClick).toHaveAttribute("aria-checked", "true");
  fireEvent.click(screen.getByTestId("interaction-remove-picked"));
  expect(settings()?.edits).toEqual([{ op: "remove", ids: [7, 8] }]);
});
