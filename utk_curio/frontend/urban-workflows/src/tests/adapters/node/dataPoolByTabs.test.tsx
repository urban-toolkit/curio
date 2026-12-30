/**
 * What is sent of a Data Pool for a node that goes by the tables, layers or
 * tabs its input holds: a Map Editor, whose edits call a layer by its place on
 * the map, a Data Export, whose Part list holds the tabs, a Data Summary,
 * which summarizes the one table there, an Autark node whose data section
 * reads tables of its input, and a node whose dataset widget the input picks.
 * Played in the page, each is sent the pool's inputs under the type by which
 * the server gives it the pool's tabs of them, where a Python or JavaScript
 * node is sent the inputs, each whole. The owner's Run this node (`reuseFor`)
 * says what the pool holds, and the server gives each node its own.
 *
 * And what a map below the pool, or below a view, calls each layer: an edit
 * names the layer so, and the server must count the layers as the page does.
 * Once a connection above goes, the texts below follow their tables
 * (`utils/references/followedNames.cases.json`).
 *
 * The pool and the nodes are the canvas's own (registry/builtinBehaviors, the
 * shipped templates); the server is a fake behind `fetch`. The cases are the
 * `byTabs`, `views`, `nested`, `circles` and `told` of `hook/dataPoolHandOn.cases.json`, whose other
 * half, `test_execution/test_data_pool_hand_on.py`, reads what was sent and
 * makes the edits. What an Autark node's data section posts is in
 * autkWatchedLoad.test.tsx.
 */
import React from "react";
import { act, render, renderHook, waitFor } from "@testing-library/react";
import type { NodeBehaviorData, UseNodeStateReturn } from "../../../registry/types";

// The built-in behaviors pull in vega and vega-lite, whose ESM Jest's default
// transform skips; this suite never compiles a chart.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });
jest.mock("reactflow", () => ({ ...jest.requireActual("reactflow"), useEdges: (): unknown[] => [] }));
jest.mock("@monaco-editor/react", () => ({
  __esModule: true,
  default: ({ value }: any) => <textarea data-testid="monaco" value={value ?? ""} readOnly />,
}));
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    nodeExecStatus: {}, edges: [], nodes: [], workflowNameRef: { current: "wf" }, updateDataNode: jest.fn(),
    markNodeExecuted: jest.fn(), markNodeStale: jest.fn(), markNodeErrored: jest.fn(), signalNodeExecDone: jest.fn(),
    playNodesUpTo: jest.fn(), isDashboardSource: () => false, projectId: null, viewerMode: "owner",
  }),
}));
jest.mock("../../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ connected: false, users: [], lockedNodes: {}, onRemote: () => () => undefined }),
}));
jest.mock("../../../services/nodeRuntimeReport", () => ({ reportNodeRuntime: jest.fn() }));
const mockFetchData = jest.fn();
jest.mock("../../../services/api", () => ({ fetchData: (...a: any[]) => mockFetchData(...a) }));

// First, as in declaredNodesCases.test.ts: the behaviors before what reads them.
import "../../../registry/builtinBehaviors";
import { CURIO_UNIVERSAL_NODE_TYPE } from "../../../constants";
import { registerPackageTemplates } from "../../../registry/packagesClient";
import { clearPackageNodes } from "../../../registry/nodeRegistry";
import { useDataPoolBehavior } from "../../../adapters/node/dataPoolBehavior";
import CodeEditor from "../../../components/editing/CodeEditor";
import { loadEditor } from "../../../components/editing/Editor";
import { reuseFor } from "../../../providers/flow/serverRunSteps";
import { JavaScriptInterpreter } from "../../../JavaScriptInterpreter";
import { PythonInterpreter } from "../../../PythonInterpreter";
import { autkSourcesFrom, namedFrames, readAutkInput } from "../../../utils/autkInput";
import { exportParts } from "../../../utils/dataExportParts";
import { withEveryTab } from "../../../utils/poolNumbers";
import { editFeaturesCode, readEditFeaturesCode, type EditFeaturesSettings } from "../../../utils/editFeatures/editFeatures";
import { drawnInput } from "../../../utils/editFeatures/mapEditsPreview";
import type { GrammarInput } from "../../../utils/grammarInput";
import { executionInputRef, normalizeFlowInput } from "../../../utils/flowOutputRef";
import { compactedHandles, inputSlotOf } from "../../../utils/inputSlots";
import { inputsOf, readInputTabs } from "../../../utils/inputTabs";
import { tablesHeldBy } from "../../../utils/tablesHeld";
import { prepareVegaInputs, rowsDrawn } from "../../../utils/vegaInput";
import { followedOnCanvas } from "../../../providers/flow/followedOnCanvas";
import cases from "../../../hook/dataPoolHandOn.cases.json";
import followed from "../../../utils/references/followedNames.cases.json";
import { listedPackage, shippedManifest } from "../../_support/shippedPackages";

const realFetch = global.fetch;

beforeAll(async () => {
  registerPackageTemplates([listedPackage(shippedManifest("curio.builtin@1"))]);
  // The editor loads on demand (components/editing/Editor): here, before the first case.
  await loadEditor();
});
afterAll(() => {
  clearPackageNodes();
  global.fetch = realFetch;
});

/** A layer a Python node returned. */
const layer = (...features: Array<[string, number[]]>) => ({
  dataType: "geodataframe",
  data: {
    type: "FeatureCollection",
    features: features.map(([name, coordinates]) => ({ type: "Feature", geometry: { type: "Point", coordinates }, properties: { name } })),
  },
});
const LOOP = layer(["Loop", [-87.62, 41.88]]);
const PARKS = layer(["Grant Park", [-87.62, 41.87]], ["Maggie Daley Park", [-87.61, 41.88]]);
const NUMBER = { dataType: "int", data: 5 };
/** A layer's record in an Autark data node's list, as `/get` answers a dict of a list. */
const record = (name: string, { data }: { data: unknown }) => ({ dataType: "dict", data: { name, type: "points", geojson: data } });
/** What `/get` answers for each output of the cases: a table's columns are lists. */
const READ: Record<string, any> = {
  "art-bare": layer(),
  "art-loop": LOOP,
  "art-parks": PARKS,
  "art-pair": { dataType: "outputs", data: [LOOP, PARKS] },
  "art-three": { dataType: "outputs", data: [layer(), LOOP, PARKS] },
  "art-half": { dataType: "outputs", data: [layer(), PARKS] },
  "art-hollow": { dataType: "outputs", data: [layer(), layer()] },
  "art-counted": { dataType: "list", data: [NUMBER, LOOP, PARKS] },
  "art-noted": { dataType: "outputs", data: [NUMBER, LOOP] },
  "art-none": { dataType: "list", data: [] },
  "art-places": { dataType: "dict", data: { bare: layer(), center: LOOP, lakefront: PARKS } },
  "art-osm": { dataType: "list", data: [record("roads", layer()), record("parks", PARKS)] },
  "art-park": { dataType: "list", data: [record("parks", PARKS)] },
  "art-river": layer(["Chicago River", [-87.63, 41.89]]),
  "art-scan": {
    dataType: "dict",
    data: {
      dataType: "outputs",
      data: [
        { ...LOOP, layerName: "input_0" },
        { dataType: "raster", data: ".curio/data/artifacts/depth.tif", artifact: "art-tuple", part: 1, layerName: "input_1" },
      ],
    },
  },
  "art-south": { dataType: "dataframe", data: { station: ["Garfield", "Pullman"] } },
  "art-empty": { dataType: "dataframe", data: { station: [] } },
  "art-text": { dataType: "str", data: "a note" },
};

beforeEach(() => {
  mockFetchData.mockReset();
  mockFetchData.mockImplementation(async (id: string) => ({ ...JSON.parse(JSON.stringify(READ[id])), filename: id }));
  global.fetch = jest.fn(async () => ({
    ok: true, status: 200, json: async () => ({ stdout: [], stderr: "", output: { path: "art-made", dataType: "dataframe" } }),
  })) as any;
});

/** What a pool of the inputs *handedOn* hands on, as the canvas holds it. */
async function pooled(handedOn: unknown): Promise<any> {
  const outputCallback = jest.fn();
  const data = {
    nodeId: "pool", nodeType: "curio.builtin/data-pool@1", input: normalizeFlowInput(handedOn), outputCallback,
    propagationCallback: jest.fn(), interactionsCallback: jest.fn(),
  } as unknown as NodeBehaviorData;
  const state = { output: { code: "", content: "" }, setOutput: jest.fn() } as unknown as UseNodeStateReturn;
  renderHook(() => useDataPoolBehavior(data, state));
  await waitFor(() => expect(outputCallback).toHaveBeenCalled());
  return outputCallback.mock.calls[0][1];
}

/** The input a play in the page of a node of *nodeType* sends the server, the node holding *input*. */
async function played(nodeType: string, input: unknown): Promise<unknown> {
  const data: any = {
    nodeId: "reader", nodeType, input, inputTypes: [], outputCallback: jest.fn(),
    pythonInterpreter: new PythonInterpreter(), jsInterpreter: new JavaScriptInterpreter(),
  };
  const props = (dirty: number) => ({
    setOutputCallback: jest.fn(), data, output: { code: "exec", content: "" }, nodeType: nodeType as any,
    replacedCode: "return input_0", sendCodeToWidgets: jest.fn(), replacedCodeDirty: dirty,
    readOnly: false, defaultValue: "return input_0", floatCode: jest.fn(),
  });
  const view = render(<CodeEditor {...props(0)} />);
  await act(async () => { view.rerender(<CodeEditor {...props(1)} />); });
  view.unmount();
  const route = nodeType === JAVASCRIPT.type ? "/processJavaScriptCode" : "/processPythonCode";
  const posted = (global.fetch as jest.Mock).mock.calls.filter(([url]) => String(url).endsWith(route));
  expect(posted).toHaveLength(1);
  return JSON.parse(posted[0][1].body).input;
}

type Reader = { type: string; code?: string; widgets?: unknown[]; circle?: string };
const PYTHON: Reader = { type: "curio.builtin/python-computation@1", code: "return input_0" };
const JAVASCRIPT: Reader = { type: "curio.builtin/js-computation@1", code: "return input_0" };
const MAP_EDITOR: Reader = { type: "curio.builtin/edit-features@1", code: "return curio_edit_features(input_0, [])" };
const DATA_EXPORT: Reader = { type: "curio.builtin/data-export@1", code: "return curio_export(input_0)" };
const DATA_SUMMARY: Reader = { type: "curio.builtin/data-summary@1", code: "return input_0.describe()" };
const HEATMAP = { type: "heatmap", joinDataRef: "input_1", outputTableName: "density", near: { distance: 200 }, grid: { rows: 2, columns: 2 } };
const AUTARK_LOAD: Reader = { type: "curio.builtin/autk-grammar@1", code: JSON.stringify({ data: [HEATMAP] }) };
const PASS = { type: "gpgpu", dataRef: "input_0", wgslBody: "return 1.0;", resultField: "seen", attributes: {} };
const AUTARK_PASS: Reader = { type: "curio.builtin/autk-grammar@1", code: JSON.stringify({ compute: [PASS] }) };
const CHART: Reader = { type: "curio.builtin/vis-vega@1", code: "{}" };
/** A loader whose dataset the value on its first circle picks. */
const PICKED: Reader = {
  type: "curio.builtin/data-loading@1", code: "return curio_load_data([!! data !!])",
  widgets: [{ name: "data", type: "dataset", label: "Data", default: "", options: { pickedBy: "input_0", choices: { "a note": "imported.notes" } } }],
};

const wire = (source: string, target: string, targetHandle = "in") => (
  { id: `${source}-${target}`, source, target, sourceHandle: "out", targetHandle }
);

/**
 * What the owner's Run this node of *reader* gives the server of the pool it
 * is fed by, which handed on *held* and is up to date. With *other*, a node
 * with no result yet that the run runs first: a chart between the two, or a
 * node the pool feeds too, which feeds the reader's next circle.
 */
function given(held: unknown, reader: Reader, other?: Reader): unknown {
  const node = (id: string, { type, ...data }: Reader) => ({ id, type, position: { x: 0, y: 0 }, data: { nodeType: type, ...data } });
  const nodes = [
    node("pool", { type: "curio.builtin/data-pool@1", output: { code: "success", content: "" } } as Reader),
    node("reader", reader), ...(other ? [node("other", other)] : []),
  ];
  const edges = other === CHART
    ? [wire("pool", "other"), wire("other", "reader")]
    : [wire("pool", "reader", reader.circle), ...(other ? [wire("pool", "other"), wire("other", "reader", "in_1")] : [])];
  return reuseFor("reader", nodes, edges, new Map(), [{ nodeId: "pool", output: held }] as any).pool;
}

const ONE = cases.byTabs.map((c) => [c.name, c] as const);

const BY_TABS: Array<[string, Reader]> = [["a Map Editor", MAP_EDITOR], ["a Data Export", DATA_EXPORT], ["a Data Summary", DATA_SUMMARY]];

/** What a Data Summary is sent of the pool of *sent*: its inputs, for the one tab it shows. */
function ofOneTab({ held, pool, tabs }: any): unknown {
  if (!held && !pool) return tabs;
  return { dataType: "tab", data: held ? [held] : pool.data };
}

describe.each(ONE)("below a Data Pool of %s", (_name, c) => {
  test.each(BY_TABS)("%s played in the page is sent the tabs", async (_node, { type }) => {
    const sent = type === DATA_SUMMARY.type ? ofOneTab(c.sent) : c.sent.tabs;

    expect(await played(type, normalizeFlowInput(await pooled(c.handedOn)))).toEqual(sent);
  });

  // What the pool holds, of which the server gives the node the tabs.
  test.each([...BY_TABS, ["an Autark node that loads data", AUTARK_LOAD] as [string, Reader]])(
    "%s run by the owner's Run this node is given what the pool holds", async (_node, reader) => {
      expect(given(await pooled(c.handedOn), reader)).toEqual(c.sent.held ?? c.sent.pool ?? c.sent.tabs);
    },
  );

  test.each<[string, Reader]>([["a Python node", PYTHON], ["a JavaScript node", JAVASCRIPT]])("%s is sent what the case says, by both", async (_node, reader) => {
    const held = await pooled(c.handedOn);
    const sent = c.sent.pool ?? c.sent.tabs;

    expect(await played(reader.type, normalizeFlowInput(held))).toEqual(sent);
    expect(given(held, reader)).toEqual(c.sent.held ?? sent);
  });

  test("the map calls each layer that has features as the case says, by which an edit names it", async () => {
    expect(calls(await readAutkInput(normalizeFlowInput(await pooled(c.handedOn))))).toEqual(c.calls);
  });

  test.each(Object.entries(c.calls) as Array<[string, string[]]>)(
    "an edit of %s, before any run, marks that layer alone and moves no name", async (layerName, ids) => {
      const held = normalizeFlowInput(await pooled(c.handedOn));
      const settings = { key: "name", layer: layerName, edits: [{ op: "set" as const, column: "seen", value: "yes", ids }] };
      const feed = { nodeId: "editor", position: 0, several: false, input: held, circles: 1, settings };
      const drawn = await drawnInput(await readAutkInput(held), [feed], readAutkInput);

      expect(calls(drawn, true)).toEqual({ [layerName]: ids });
      expect(calls(drawn)).toEqual(c.calls);
    },
  );

  test("a second pool counts as this one does, alone and before another input", async () => {
    const first = normalizeFlowInput(await pooled(c.handedOn));
    const river = { path: "art-river", dataType: "geodataframe" };
    const both = await pooled({ dataType: "outputs", data: [first, river] });

    expect(calls(await readAutkInput(normalizeFlowInput(await pooled(first))))).toEqual(c.calls);
    expect(calls(await readAutkInput(normalizeFlowInput(both)))).toEqual({ ...c.calls, [`input_${c.receives.length}`]: ["Chicago River"] });
  });

  const tables = (c.receives as any[]).every((tab) => !Array.isArray(tab));

  // The rows an agent reads of a chart (test_an_agent_reads_for_a_chart_the_rows_of_the_first_tab).
  test("a chart that names none draws the first tab, one with no rows too, or nothing once a tab is no table", async () => {
    const { datasets } = await prepareVegaInputs(normalizeFlowInput(await pooled(c.handedOn)), { mark: "point" });

    expect(datasets[0]?.values.map(({ name }) => name)).toEqual(tables ? (c.receives[0] as any).name ?? [] : undefined);
  });

  test("a chart that names a tab draws its rows, and none of another's for one with none", async () => {
    const held = normalizeFlowInput(await pooled(c.handedOn));
    for (const [number, tab] of (tables ? c.receives as any[] : []).entries()) {
      const spec = { data: { name: `input_${number}` }, mark: "point" };
      const { rows, counts } = rowsDrawn(await prepareVegaInputs(held, spec), spec);

      expect(rows.map(({ name }) => name)).toEqual(tab.name ?? []);
      expect(counts.emptyRefs ?? []).toEqual(rows.length === 0 ? [`input_${number}`] : []);
    }
  });
});

/** What a map whose input is *read* calls each layer that has features, with the names of those, and the ones an edit marked. */
function calls(read: GrammarInput, marked = false): Record<string, string[]> {
  const features = (payload: any) => payload.features.filter((f: any) => !marked || f.properties.seen).map((f: any) => f.properties.name);
  return Object.fromEntries(namedFrames(read.frames).flatMap(({ frame: { dataType, payload }, name }) => (
    dataType === "geodataframe" && features(payload).length > 0 ? [[name, features(payload)]] : []
  )));
}

describe.each(cases.views.map((c) => [c.name, c] as const))("below a Simple View of %s", (_name, c) => {
  const names: Array<[string, string[]]> = Object.entries(c.calls);

  test("the map calls each layer that has features as the case says", async () => {
    expect(calls(await readAutkInput(c.handedOn))).toEqual(c.calls);
  });

  test.each(names)("an edit of %s, before any run, marks that layer alone and moves no name", async (layerName, ids) => {
    const own = await readAutkInput(c.handedOn);
    const settings = { key: "name", layer: layerName, edits: [{ op: "set" as const, column: "seen", value: "yes", ids }] };
    const drawn = await drawnInput(own, [{ nodeId: "editor", position: 0, several: false, input: c.handedOn, circles: 1, settings }], readAutkInput);

    expect(calls(drawn, true)).toEqual({ [layerName]: ids });
    expect(calls(drawn)).toEqual(c.calls);
  });
});

describe("on one circle of an Autark node of several", () => {
  const river = { path: "art-river", dataType: "geodataframe" };
  const both = (first: unknown, second: unknown) => ({ dataType: "outputs", data: [first, second] });
  /** Each table the node reads of *input*: its name, its layer type, its circle, and the names of its features. */
  const tables = async (input: unknown) => namedFrames((await readAutkInput(input)).frames).map(({ frame: { layerType, circle, payload }, name }) => (
    { name, layerType, circle, features: payload.features.map((f: any) => f.properties.name) }
  ));

  // Example 06's shadow studies and maps: the city's layers come through a pool, beside another node's table.
  test.each([
    ["a tuple of two layers", "art-pair", "outputs"],
    ["a tuple of a layer with no features and two more", "art-three", "outputs"],
    ["a list of a number and two layers", "art-counted", "list"],
    ["a dict of a layer with no features and two more", "art-places", "dict"],
    ["the layers an Autark node loaded, one of them with no features", "art-osm", "list"],
  ])("a Data Pool of %s brings the tables that output brings by itself, under the same names", async (_what, path, dataType) => {
    const output = { path, dataType };
    const held = normalizeFlowInput(await pooled(output));

    expect(await tables(both(held, river))).toEqual(await tables(both(output, river)));
    expect(await tables(both(river, held))).toEqual(await tables(both(river, output)));
  });

  test("a view of two inputs brings both, under its circle's name", async () => {
    const view = both({ path: "art-loop", dataType: "geodataframe" }, { path: "art-parks", dataType: "geodataframe" });

    expect(await tables(both(view, river))).toEqual([
      { name: "input_0", circle: 0, features: ["Loop"] },
      { name: "input_0_1", circle: 0, features: ["Grant Park", "Maggie Daley Park"] },
      { name: "input_1", circle: 1, features: ["Chicago River"] },
    ]);
  });
});

/** What a node of a `nested` case hands on, as the canvas holds it: a Data Pool or a view of what feeds it, or an output. */
async function handedOnBy(node: any): Promise<any> {
  const fed = node.pool ?? node.view;
  if (!fed) return normalizeFlowInput(node);
  const inputs: any[] = [];
  for (const each of fed) inputs.push(await handedOnBy(each));
  const input = inputs.length === 1 ? inputs[0] : { dataType: "outputs", data: inputs };
  return normalizeFlowInput(node.pool ? await pooled(input) : input);
}

describe.each(cases.nested.map((c) => [c.name, c] as const))("below a second Data Pool, of %s", (_name, c) => {
  test("the map counts every table the pools and views above hold, as each run does of what it is sent", async () => {
    const held = await handedOnBy(c.below);

    expect(calls(await readAutkInput(held))).toEqual(c.calls);
    expect(executionInputRef(held)).toEqual(c.sent.pool);
    expect(given(held, MAP_EDITOR)).toEqual(c.sent.pool);
    expect(await played(MAP_EDITOR.type, held)).toEqual({ ...c.sent.pool, dataType: "tabs" });
  });
});

test.each(cases.circles.map((c) => [c.name, c] as const))("on circles of its own, a map calls each layer by the circle that brings it: %s", async (_name, c) => {
  const inputs: any[] = [];
  for (const each of c.circles) inputs.push(await handedOnBy(each));

  expect(calls(await readAutkInput({ dataType: "outputs", data: inputs }))).toEqual(c.calls);
});

describe("what the owner's Run this node gives of the pool, by which nodes the run runs", () => {
  test.each(cases.told.map((c) => [c.name, c] as const))("a pool of %s gives its tables with no rows beside its tabs", async (_name, c) => {
    const held = normalizeFlowInput(await pooled(c.handedOn));

    expect(given(held, MAP_EDITOR, c.picks ? PICKED : undefined)).toEqual(c.held);
    expect(calls(await readAutkInput(held))).toEqual(c.calls);
  });

  const [bare] = cases.byTabs;

  test.each<[string, Reader, Reader]>([
    ["a Map Editor below a chart that nobody drew yet", MAP_EDITOR, CHART],
    ["a Python node below one", PYTHON, CHART],
    ["a Python node it runs beside a Map Editor", PYTHON, MAP_EDITOR],
    // An Autark pass runs in the tab, on what its node holds there.
    ["a Python node it runs beside an Autark pass", PYTHON, AUTARK_PASS],
  ])("%s is given the inputs, whatever else reads the pool: the server gives each node its own", async (_node, reader, other) => {
    expect(given(await pooled(bare.handedOn), reader, other)).toEqual(bare.sent.pool);
  });

  const [text] = cases.several.filter((c) => c.name === "a table with no rows and a text");

  test("a node whose dataset the pool picks is given the tabs, the first of which picks it", async () => {
    expect(given(await pooled(text.handedOn), PICKED)).toEqual({
      path: "art-text", dataType: "str", noRows: [{ at: 0, tab: { ...READ["art-empty"], filename: "art-empty" } }],
    });
  });

  test("a pool of one tuple that picks a dataset is given by its output, which holds its table with no rows", async () => {
    const [half] = cases.byTabs.filter((c) => c.name === "one tuple of a layer with no features and one more");

    expect(given(await pooled(half.handedOn), MAP_EDITOR, PICKED)).toMatchObject({ filename: "art-half", dataType: "geodataframe" });
    expect(given(await pooled(half.handedOn), MAP_EDITOR, PICKED)).not.toHaveProperty("noRows");
  });

  test("a node whose dataset another circle picks is given the inputs", async () => {
    expect(given(await pooled(text.handedOn), { ...PICKED, circle: "in_1" })).toEqual(text.sent.pool);
  });
});

test("a second pool names the inputs of the first, by whose tabs its own are told", async () => {
  const [, pair] = cases.byTabs;
  const first = normalizeFlowInput(await pooled(pair.handedOn));
  const second = normalizeFlowInput(await pooled({ dataType: "outputs", data: [first, { path: "art-text", dataType: "str" }] }));
  const inputs = [pair.sent.pool, { path: "art-text", dataType: "str" }];

  expect(await played(DATA_EXPORT.type, second)).toEqual({ dataType: "tabs", data: inputs });
  expect(executionInputRef(second)).toEqual({ dataType: "outputs", data: inputs });
  expect(calls(await readAutkInput(second))).toEqual({ input_0: ["Loop"], input_1: ["Grant Park", "Maggie Daley Park"], input_2: ["Chicago River"] });
});

test.each(ONE.filter(([, c]) => "pool" in c.sent))(
  "a second pool names what a pool of %s holds as a run on the server does, before another input", async (_name, { handedOn, sent }) => {
    const first = normalizeFlowInput(await pooled(handedOn));
    const river = { path: "art-river", dataType: "geodataframe" };
    const both = normalizeFlowInput(await pooled({ dataType: "outputs", data: [first, river] }));
    // A pool of one output by that output's type, not by that of the one table it shows.
    const inputs = [sent.held ?? sent.pool, river];

    expect(await played(MAP_EDITOR.type, both)).toEqual({ dataType: "tabs", data: inputs });
    expect(executionInputRef(both)).toEqual({ dataType: "outputs", data: inputs });
  },
);

test("a table keeps its number when a filter empties another, and a map, a chart and an export read no other in its place", async () => {
  const pool = (...names: string[]) => ({ dataType: "outputs", data: names.map((name) => ({ path: `art-${name}`, dataType: "geodataframe" })) });
  const parks = ["Grant Park", "Maggie Daley Park"];
  for (const [filtered, left] of [[["loop", "parks", "river"], ["bare", "parks", "river"]], [["loop", "parks"], ["bare", "parks"]]]) {
    for (const names of [filtered, left]) {
      const held = normalizeFlowInput(await pooled(pool(...names)));
      expect(calls(await readAutkInput(held)).input_1).toEqual(parks);
      const spec = { data: { name: "input_1" }, mark: "point" };
      expect(rowsDrawn(await prepareVegaInputs(held, spec), spec).rows.map(({ name }) => name)).toEqual(parks);
      // Named as the zip a run writes names its parts, which holds the empty one.
      expect(exportParts(withEveryTab(held))?.map(({ label }) => label)).toEqual(names.map((_name, at) => `Geo table · part ${at + 1}`));
    }
    // What named the table that is empty now reads none, and says so.
    const read = await readAutkInput(normalizeFlowInput(await pooled(pool(...left))));
    const { sources } = autkSourcesFrom(read, {}, { noRows: true });
    expect(sources.map(({ outputTableName, geojsonObject }) => [outputTableName, (geojsonObject as any).features.length])).toEqual(
      left.map((name, at) => [`input_${at}`, { bare: 0, parks: 2, river: 1 }[name]]),
    );
  }
});

test("a number beside a table counts as the pool counts it, once a chart that stacks its inputs read them too", async () => {
  const noted = normalizeFlowInput({ path: "art-noted", dataType: "outputs" });
  await pooled(noted);
  expect(tablesHeldBy(noted)).toEqual([true, null]);

  await prepareVegaInputs(noted, { data: { name: "inputs" }, mark: "point" });
  expect(tablesHeldBy(noted)).toEqual([true, null]);
});

/** The tree *below* of a followed case without the connection its *way* leads to. */
function without(below: any, [first, ...way]: number[]): any {
  const [[kind, fed]] = Object.entries<any[]>(below);
  return { [kind]: way.length > 0 ? fed.map((one, at) => (at === first ? without(one, way) : one)) : fed.filter((_one, at) => at !== first) };
}

/** What *below* hands on, as the canvas holds it once its pools and views read what they are given; none when no input is left. */
async function handedOnOnceRead(below: any): Promise<any> {
  const fed: any[] = below.pool ?? below.view;
  if (!fed) return normalizeFlowInput(below);
  const inputs: any[] = [];
  for (const each of fed) inputs.push(await handedOnOnceRead(each));
  if (inputs.length === 0) return null;
  const input = inputs.length === 1 ? inputs[0] : { dataType: "outputs", data: inputs };
  if (below.view) await readInputTabs(inputsOf(input), { asCarried: true });
  return normalizeFlowInput(below.pool ? await pooled(input) : input);
}

/** The canvas of *below*, whose readers, by their ids, hold the texts given, and the connection its *way* leads to. */
async function canvasOf(below: any, way: number[], readers: Record<string, any>) {
  const nodes: any[] = [];
  const edges: any[] = [];
  const put = (id: string, data: any) => nodes.push({ id, type: CURIO_UNIVERSAL_NODE_TYPE, position: { x: 0, y: 0 }, data });
  const add = async (one: any): Promise<string> => {
    const id = `node-${nodes.length}`;
    const nodeType = one.pool ? "curio.builtin/data-pool@1" : one.view ? "curio.builtin/vis-simple@1" : PYTHON.type;
    const inputSlots: any[] = [];
    put(id, { nodeType, code: "", inputSlots });
    for (const [at, each] of (one.pool ?? one.view ?? []).entries()) {
      inputSlots.push(await handedOnOnceRead(each));
      edges.push({ ...wire(await add(each), id, at === 0 ? "in" : `in_${at}`), id: `${id}-${at}` });
    }
    return id;
  };
  const top = await add(below);
  for (const [id, data] of Object.entries(readers)) {
    put(id, data);
    edges.push(wire(top, id));
  }
  const gone = way.slice(0, -1).reduce((id, at) => edges.find((edge) => edge.id === `${id}-${at}`).source, top);
  return { nodes, edges, gone: edges.find((edge) => edge.id === `${gone}-${way[way.length - 1]}`) };
}

/** The connections *edges* once *gone* went and those below it moved up a circle, as the canvas closes them up. */
function closedUp(edges: any[], gone: any): any[] {
  const left = edges.filter((edge) => edge !== gone);
  const moved = compactedHandles(left, gone.target, inputSlotOf(gone.targetHandle));
  return left.map((edge) => (moved.has(edge.id) ? { ...edge, targetHandle: moved.get(edge.id) } : edge));
}

describe.each(followed.cases.map((c) => [c.name, c as any] as const))("once a connection above went: %s", (_name, c) => {
  const said = (name: string) => (/^(?:\[!! )?input_\?(?: !!\])?$/.test(name) ? null : name);

  test("the map calls each layer that is still there as the case says", async () => {
    const before = calls(await readAutkInput(await handedOnOnceRead(c.below)));
    const then = await handedOnOnceRead(without(c.below, c.goes));

    expect(then === null ? {} : calls(await readAutkInput(then))).toEqual(c.calls);
    for (const [name, to] of Object.entries<string | null>(c.names)) if (to && c.calls[to]) expect([name, before[name]]).toEqual([name, c.calls[to]]);
  });

  test("a map, the edits and the part of an export follow their tables, and one whose table went says so", async () => {
    const [names, layers, parts] = [c.names, { ...c.names, ...c.edits }, c.parts].map((one) => Object.keys(one));
    const { nodes, edges, gone } = await canvasOf(c.below, c.goes, {
      map: { nodeType: AUTARK_LOAD.type, code: JSON.stringify({ map: { layerRefs: names.map((dataRef) => ({ dataRef })) } }) },
      editor: { nodeType: MAP_EDITOR.type, code: editFeaturesCode({ key: "name", edits: layers.map((name) => ({ op: "remove", ids: ["x"], layer: name })) }) },
      export: { nodeType: DATA_EXPORT.type, code: DATA_EXPORT.code, widgets: parts.map((value) => ({ name: "part", type: "text", value })) },
    });
    const { step, texts } = followedOnCanvas(nodes, edges);
    step(edges, closedUp(edges, gone));

    const text = (id: string): any => ({ ...nodes.find((node) => node.id === id).data, ...texts.get(id) });
    const read = readEditFeaturesCode(text("editor").code) as { settings: EditFeaturesSettings };
    const pairs = (keys: string[], to: Array<string | null>) => Object.fromEntries(keys.map((key, at) => [key, to[at]]));
    expect(pairs(names, JSON.parse(text("map").code).map.layerRefs.map(({ dataRef }: any) => said(dataRef)))).toEqual(c.names);
    expect(pairs(layers, read.settings.edits!.map(({ layer: on }) => said(on!)))).toEqual({ ...c.names, ...c.edits });
    expect(pairs(parts, text("export").widgets.map(({ value }: any) => value))).toEqual(c.parts);
  });
});

test("a second pool of one tuple names it as the first does, and so does a node on two circles", async () => {
  const [tuple] = cases.byTabs.filter((c) => c.name.startsWith("one tuple"));
  const second = normalizeFlowInput(await pooled(normalizeFlowInput(await pooled(tuple.handedOn))));
  const text = { path: "art-text", dataType: "str" };

  expect(await played(MAP_EDITOR.type, second)).toEqual(tuple.sent.tabs);
  (global.fetch as jest.Mock).mockClear();
  expect(await played(MAP_EDITOR.type, { dataType: "outputs", data: [second, text] })).toEqual({ dataType: "outputs", data: [tuple.sent.tabs, text] });
});
