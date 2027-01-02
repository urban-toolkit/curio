/**
 * What an Autark map draws when Map Editor nodes feed it (#662,
 * `utils/editFeatures/mapEditsPreview`): each circle a Map Editor node feeds
 * is drawn from that node's input with the edits its code holds, as the
 * node's run hands it on, under the names the map reads the run's output by;
 * every other circle draws as it came. A map fed by two Map Editor nodes
 * takes each one's edits on the circle it feeds.
 */
import { autkSourcesFrom, byTheirCircles } from "../../utils/autkInput";
import type { GrammarFrame, GrammarInput } from "../../utils/grammarInput";
import { editFeaturesCode } from "../../utils/editFeatures/editFeatures";
import { drawnInput, editedMapView, editedOutput, editFeedsOf, fedByInteraction, feedsVersion, mapTableName, newLayerTables, type EditFeed } from "../../utils/editFeatures/mapEditsPreview";
import { clearPackageNodes } from "../../registry/nodeRegistry";
import { registerSavedNode } from "../_support/savedNode";

const square = (x: number) => ({ type: "Polygon", coordinates: [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]] });
const fc = (ids: number[], key = "building_id") => ({
  type: "FeatureCollection",
  features: ids.map((id, i) => ({ type: "Feature", geometry: square(i), properties: { [key]: id, height: 10 * id } })),
});

/** A frame as the map's input reader makes it. */
function frame(payload: any, place: Partial<GrammarFrame> = {}): GrammarFrame {
  return { name: null, dataType: "geodataframe", payload, schema: null, geometryName: null, crsName: null, fromBundle: false, index: 0, circle: 0, ...place };
}

const BUILDINGS_IN = { path: "art-buildings", dataType: "geodataframe" };
const TREES_IN = { path: "art-trees", dataType: "geodataframe" };
const readOf = (map: Map<unknown, GrammarInput>) => async (input: unknown) => map.get(input) ?? { frames: [] };

/** A map fed on three circles: a Map Editor node on buildings, a loader, a Map Editor node on trees. */
function canvas(codeA: string, codeB: string) {
  const nodes = [
    { id: "a", type: "curio.builtin/edit-features", data: { input: BUILDINGS_IN, code: codeA } },
    { id: "loader", type: "curio.builtin/data-loading", data: {} },
    { id: "b", type: "curio.builtin/edit-features", data: { input: TREES_IN, code: codeB } },
    { id: "map", type: "curio.builtin/autk-grammar", data: {} },
  ];
  const edges = [
    { source: "a", target: "map", sourceHandle: "out", targetHandle: "in" },
    { source: "loader", target: "map", sourceHandle: "out", targetHandle: "in_1" },
    { source: "b", target: "map", sourceHandle: "out", targetHandle: "in_2" },
    { source: "a", target: "map", sourceHandle: "in/out", targetHandle: "in/out", type: "BIDIRECTIONAL_EDGE" },
  ];
  return { nodes, edges };
}

const REMOVE_1 = editFeaturesCode({ key: "building_id", layer: "input_0", edits: [{ op: "remove", ids: [1] }] });
const REMOVE_7 = editFeaturesCode({ key: "tree_id", layer: "input_0", edits: [{ op: "remove", ids: [7] }] });

test("the circles Map Editor nodes feed, each with the edits its code holds; a node whose code it cannot read draws as it came", () => {
  const { nodes, edges } = canvas(REMOVE_1, REMOVE_7);
  expect(fedByInteraction("map", nodes, edges)).toBe(true);
  expect(fedByInteraction("loader", nodes, edges)).toBe(false);
  const feeds = editFeedsOf("map", nodes, edges);
  expect(feeds.map((feed) => [feed.nodeId, feed.position, feed.several, feed.among, feed.circles])).toEqual([["a", 0, true, 3, 1], ["b", 2, true, 3, 1]]);
  expect(feeds[0].settings?.edits).toEqual([{ op: "remove", ids: [1] }]);
  // Code of another shape: still fed by a Map Editor node, but drawn as fed.
  const hand = canvas("return input_0\n", REMOVE_7);
  expect(fedByInteraction("map", hand.nodes, hand.edges)).toBe(true);
  expect(editFeedsOf("map", hand.nodes, hand.edges).map((feed) => feed.nodeId)).toEqual(["b"]);
  // An edit is a new version of what the map draws.
  const edited = canvas(editFeaturesCode({ key: "building_id", layer: "input_0", edits: [{ op: "remove", ids: [2] }] }), REMOVE_7);
  expect(feedsVersion(editFeedsOf("map", edited.nodes, edited.edges))).not.toBe(feedsVersion(feeds));
});

test("a Map Editor saved as a package's node feeds and edits a map as the built-in one", () => {
  const { nodes, edges } = canvas(REMOVE_1, REMOVE_7);
  // Linked to one view of the map, which is the one it is edited in.
  const inView = edges.map((edge) => (edge.type ? { ...edge, targetHandle: "in/out@heights" } : edge));
  const read = (type: string) => {
    const these = nodes.map((node) => (node.id === "a" ? { ...node, type } : node));
    return [fedByInteraction("map", these.filter((node) => node.id !== "b"), edges), editFeedsOf("map", these, edges), editedMapView("map", these, inView)];
  };
  try {
    const saved = read(registerSavedNode("towers", { behavior: "edit-features" }));
    expect(saved[0]).toBe(true);
    expect(saved).toEqual(read("curio.builtin/edit-features"));
  } finally {
    clearPackageNodes();
  }
});

test("a map fed by two Map Editor nodes takes each one's edits on the circle it feeds, the loader's as it came", async () => {
  const { nodes, edges } = canvas(REMOVE_1, REMOVE_7);
  const feeds = editFeedsOf("map", nodes, edges);
  // The map's own input: the outputs the two nodes' last runs made, and the loader's.
  const own: GrammarInput = {
    frames: [
      frame(fc([1, 2]), { fromBundle: true, index: 0, circle: 0 }),
      frame(fc([5]), { fromBundle: true, index: 1, circle: 1 }),
      frame(fc([7, 8], "tree_id"), { fromBundle: true, index: 2, circle: 2 }),
    ],
  };
  const reads = new Map<unknown, GrammarInput>([
    [BUILDINGS_IN, { frames: [frame(fc([1, 2, 3]))] }],
    [TREES_IN, { frames: [frame(fc([7, 8, 9], "tree_id"))] }],
  ]);
  const drawn = await drawnInput(own, feeds, readOf(reads));
  const sources = autkSourcesFrom(drawn, { map: { layerRefs: [] } }).sources;
  const ids = Object.fromEntries(sources.map((s) => [s.outputTableName, s.geojsonObject.features.map((f: any) => f.properties.building_id ?? f.properties.tree_id)]));
  // Each circle under the name the map reads the run's output by.
  expect(ids).toEqual({ input_0: [2, 3], input_1: [5], input_2: [8, 9] });
  expect(mapTableName("input_0", false, feeds[1])).toBe("input_2");
});

/** What a node on a map's second circle reads, what the map's document names, and the name the tools find each of its layers by there. */
const TOOLS: { what: string; frames: GrammarFrame[]; circles?: number; refs: string[]; found: Record<string, string> }[] = [
  { what: "the one layer it reads, by the name it has", frames: [frame(fc([1]), { name: "roads" })], refs: ["roads"], found: { roads: "roads" } },
  { what: "that layer, by its input's name", frames: [frame(fc([1]), { name: "roads" })], refs: ["input_1"], found: { roads: "input_1" } },
  { what: "a table after one with no shapes, in a list", frames: [frame(fc([1]), { fromBundle: true, index: 1 })], refs: ["input_1"], found: { input_1: "input_1" } },
  {
    what: "a layer that came through a Map Editor before it, by the name that one's map shows",
    frames: [frame(fc([1]), { mapEditor: { name: "roads" } })], refs: ["roads"], found: { input_0: "roads" },
  },
  {
    what: "two tables", refs: ["input_1", "input_1_1"], found: { input_0: "input_1", input_1: "input_1_1" },
    frames: [frame(fc([1]), { fromBundle: true }), frame(fc([2]), { fromBundle: true, index: 1 })],
  },
  {
    what: "the tables of its own two inputs", circles: 2, refs: ["input_0", "input_1"], found: { input_0: "input_0", input_1: "input_1" },
    frames: [frame(fc([1]), { fromBundle: true }), frame(fc([2]), { fromBundle: true, index: 1, circle: 1 })],
  },
];

test.each(TOOLS.map((one) => [one.what, one] as const))("the tools find what the map draws of a node's layers: %s", async (_what, { frames, circles = 1, refs, found }) => {
  const feed: EditFeed = { nodeId: "a", position: 1, several: true, input: BUILDINGS_IN, settings: undefined, circles };
  const drawn = await drawnInput({ frames: [] }, [feed], async () => ({ frames }));
  const { tables } = autkSourcesFrom(drawn, { map: { layerRefs: refs.map((dataRef) => ({ dataRef })) } });
  expect(tables).toEqual(expect.arrayContaining(refs));

  const draws = (table: string) => refs.includes(table);
  const named = (table: string) => mapTableName(table, frames.some(({ name }) => name === table), feed, frames, draws);
  expect(Object.fromEntries(Object.keys(found).map((table) => [table, named(table)]))).toEqual(found);
});

test.each<[string, number, number, string[]]>([
  ["the first of two", 0, 2, ["input_0", "input_0_input_1", "roads"]],
  ["the second of two", 1, 2, ["input_1_input_0", "input_1", "roads"]],
  ["the third of three", 2, 3, ["input_2_input_0", "input_2_input_1", "roads"]],
])("the tools find the layers a Map Editor of two circles hands on by its own numbers, on %s circles of a map", async (_where, position, among, names) => {
  const own = [
    frame(fc([1]), { fromBundle: true }), frame(fc([2]), { fromBundle: true, index: 1, circle: 1 }),
    frame(fc([3]), { name: "roads", fromBundle: true, index: 1, circle: 1 }),
  ];
  const feed: EditFeed = { nodeId: "a", position, several: true, among, input: BUILDINGS_IN, settings: undefined, circles: 2 };
  const others = [0, 1, 2].slice(0, among).filter((circle) => circle !== position);
  const beside = { frames: others.map((circle) => frame(fc([10 + circle]), { fromBundle: true, index: circle, circle })) };
  const drawn = byTheirCircles(await drawnInput(beside, [feed], async () => ({ frames: own })), among);
  const numbers = others.map((circle) => `input_${circle}`);
  const { sources } = autkSourcesFrom(drawn, { map: { layerRefs: [...names, ...numbers].map((dataRef) => ({ dataRef })) } });
  const draws = (table: string) => sources.find((source) => source.outputTableName === table)?.geojsonObject.features[0].properties?.building_id;

  expect(["input_0", "input_1", "roads"].map((table) => mapTableName(table, table === "roads", feed, own))).toEqual(names);
  expect(names.map(draws)).toEqual([1, 2, 3]);
  // The number of each other circle is its own table all the same.
  expect(numbers.map(draws)).toEqual(others.map((circle) => 10 + circle));
});

test("the one layer an input brings keeps its input's name through a second Map Editor, beside what was drawn in the first", async () => {
  const first: EditFeed = {
    nodeId: "a", position: 0, several: false, input: BUILDINGS_IN, circles: 1,
    settings: { key: "building_id", newLayers: [{ name: "notes", geometry: "Point" }], edits: [] },
  };
  const second: EditFeed = {
    nodeId: "b", position: 1, several: true, input: TREES_IN, circles: 1,
    settings: { key: "building_id", layer: "heights", edits: [{ op: "remove", ids: [1] }] },
  };
  const between = await drawnInput({ frames: [] }, [first], async () => ({ frames: [frame(fc([1, 2]), { name: "heights" })] }));
  const drawn = await drawnInput({ frames: [] }, [second], async () => between);

  const { sources } = autkSourcesFrom(drawn, { map: { layerRefs: [{ dataRef: "input_1" }] } });
  const ids = Object.fromEntries(sources.map((s) => [s.outputTableName, s.geojsonObject.features.map((f: any) => f.properties.building_id)]));
  expect(ids).toEqual({ input_1: [2], heights: [2], notes: [] });
});

test("a node's run hands on its input as it came with no edits, one unnamed table edited, every layer named by circle, and its new layers after", () => {
  const read: GrammarInput = { frames: [frame(fc([1, 2]))] };
  expect(editedOutput(read, { settings: undefined, circles: 1 })).toBeNull();
  // One table: edited, still unnamed, as a table comes back.
  expect(editedOutput(read, { settings: { key: "building_id", edits: [{ op: "remove", ids: [1] }] }, circles: 1 })).toMatchObject({
    dataType: "geodataframe",
    data: { features: [{ properties: { building_id: 2 } }] },
  });
  expect((editedOutput(read, { settings: { key: "building_id", edits: [{ op: "remove", ids: [1] }] }, circles: 1 }) as any).layerName).toBeUndefined();
  // Several circles: every layer named after its circle, edited or not.
  const two: GrammarInput = {
    frames: [frame(fc([1, 2]), { fromBundle: true, index: 0, circle: 0 }), frame(fc([7], "tree_id"), { fromBundle: true, index: 1, circle: 1 })],
  };
  const byInput = editedOutput(two, { settings: { keys: { input_0: "building_id" }, edits: [{ op: "remove", layer: "input_0", ids: [2] }] }, circles: 2 }) as any;
  expect(byInput.dataType).toBe("outputs");
  expect(byInput.data.map((item: any) => item.layerName)).toEqual(["input_0", "input_1"]);
  expect(byInput.data[0].data.features.map((f: any) => f.properties.building_id)).toEqual([1]);
  // A new layer, its drawn point in the CRS the node drew in, an entry switched off skipped.
  const made = editedOutput(read, {
    settings: {
      key: "building_id",
      layer: "input_0",
      crs: "EPSG:4326",
      newLayers: [{ name: "cooling_centers", geometry: "Point" }],
      edits: [
        { op: "add", layer: "cooling_centers", id: "c1", geometry: { type: "Point", coordinates: [-87.63, 41.88] }, values: { name: "Library" } },
        { op: "remove", ids: [1], enabled: false },
      ],
    },
    circles: 1,
  }) as any;
  expect(made.data.map((item: any) => item.layerName)).toEqual([undefined, "cooling_centers"]);
  expect(made.data[0].data.features).toHaveLength(2);
  expect(made.data[1]).toMatchObject({
    layerType: "points",
    data: {
      crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::4326" } },
      features: [{ type: "Feature", geometry: { type: "Point", coordinates: [-87.63, 41.88] }, properties: { name: "Library", id: "c1" } }],
    },
  });
  expect(newLayerTables([{ nodeId: "a", position: 0, several: false, input: null, circles: 1, settings: { newLayers: [{ name: "cooling_centers", geometry: "Point" }] } }])).toEqual(["cooling_centers"]);
});

test("a map still reads its trips from a table with no shapes beside the layer edited", async () => {
  const own: GrammarInput = { frames: [
    frame(fc([1, 2]), { name: "roads", fromBundle: true }),
    frame({ ox: [0], oy: [0], dx: [1], dy: [1] }, { name: "rides", dataType: "dataframe", fromBundle: true, index: 1, circle: 1 }),
  ] };
  const settings = { key: "building_id", layer: "roads", edits: [{ op: "remove" as const, ids: [1] }] };

  const drawn = await drawnInput(own, [{ nodeId: "a", position: 0, several: false, input: BUILDINGS_IN, circles: 1, settings }], async () => own);

  const flowData = { dataRef: "rides", origin: ["ox", "oy"], destination: ["dx", "dy"] };
  const { sources, trips } = autkSourcesFrom(drawn, { map: { flowData, layerRefs: [{ dataRef: "roads" }] } });
  expect(sources.map((source) => source.geojsonObject.features.length)).toEqual([1]);
  expect(trips?.get("rides")?.slice()).toEqual([{ ox: 0, oy: 0, dx: 1, dy: 1 }]);
});

test("a node not fed yet, or whose input cannot be read, leaves its circle as the map was fed", async () => {
  const { nodes, edges } = canvas(REMOVE_1, REMOVE_7);
  const unfed = nodes.map((n) => (n.id === "a" ? { ...n, data: { ...n.data, input: "" } } : n));
  expect(editFeedsOf("map", unfed, edges).map((feed) => feed.nodeId)).toEqual(["b"]);
  const own: GrammarInput = { frames: [frame(fc([1, 2]), { fromBundle: true, index: 0, circle: 0 })] };
  const feeds = editFeedsOf("map", nodes, edges).slice(0, 1);
  const refused = await drawnInput(own, feeds, async () => ({ frames: [], emptyReason: "input-type-rejected", detail: "no" }));
  expect(refused).toBe(own);
});
