/**
 * What is sent of a Data Pool of several inputs for a node that goes by the
 * tables, layers or tabs its input holds: a Map Editor, whose edits call a
 * layer by its place on the map, a Data Export, whose Part list holds the
 * tabs, a Data Summary, which summarizes the one table there, an Autark node
 * whose data section reads tables of its input, and a node whose dataset
 * widget the input picks. Each is sent the pool's tabs, played in the page or
 * by the owner's Run this node (`reuseFor`), where a Python or JavaScript node
 * is sent the pool's inputs, each whole.
 *
 * The pool and the nodes are the canvas's own (registry/builtinBehaviors, the
 * shipped templates); the server is a fake behind `fetch`. The cases are the
 * `byTabs` of `hook/dataPoolHandOn.cases.json`, whose other half
 * `test_execution/test_data_pool_hand_on.py` reads what was sent. What an
 * Autark node's data section posts is in autkWatchedLoad.test.tsx.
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
import { registerPackageTemplates } from "../../../registry/packagesClient";
import { clearPackageNodes } from "../../../registry/nodeRegistry";
import { useDataPoolBehavior } from "../../../adapters/node/dataPoolBehavior";
import CodeEditor from "../../../components/editing/CodeEditor";
import { loadEditor } from "../../../components/editing/Editor";
import { reuseFor } from "../../../providers/flow/serverRunSteps";
import { PythonInterpreter } from "../../../PythonInterpreter";
import { executionInputRef, normalizeFlowInput } from "../../../utils/flowOutputRef";
import cases from "../../../hook/dataPoolHandOn.cases.json";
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
/** What `/get` answers for each output of the cases. */
const READ: Record<string, any> = {
  "art-bare": layer(),
  "art-loop": LOOP,
  "art-parks": PARKS,
  "art-pair": { dataType: "outputs", data: [LOOP, PARKS] },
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
  "art-south": { dataType: "dataframe", data: { station: { 0: "Garfield", 1: "Pullman" } } },
  "art-empty": { dataType: "dataframe", data: { station: {} } },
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
    nodeId: "reader", nodeType, input, inputTypes: [], outputCallback: jest.fn(), pythonInterpreter: new PythonInterpreter(),
  };
  const props = (dirty: number) => ({
    setOutputCallback: jest.fn(), data, output: { code: "exec", content: "" }, nodeType: nodeType as any,
    replacedCode: "return input_0", sendCodeToWidgets: jest.fn(), replacedCodeDirty: dirty,
    readOnly: false, defaultValue: "return input_0", floatCode: jest.fn(),
  });
  const view = render(<CodeEditor {...props(0)} />);
  await act(async () => { view.rerender(<CodeEditor {...props(1)} />); });
  view.unmount();
  const posted = (global.fetch as jest.Mock).mock.calls.filter(([url]) => String(url).endsWith("/processPythonCode"));
  expect(posted).toHaveLength(1);
  return JSON.parse(posted[0][1].body).input;
}

type Reader = { type: string; code?: string; widgets?: unknown[]; circle?: string };
const PYTHON: Reader = { type: "curio.builtin/python-computation@1", code: "return input_0" };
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

describe.each(ONE)("below a Data Pool of %s", (_name, c) => {
  test.each(BY_TABS)("%s played in the page is sent the tabs", async (_node, { type }) => {
    expect(await played(type, normalizeFlowInput(await pooled(c.handedOn)))).toEqual(c.sent.tabs);
  });

  test.each([...BY_TABS, ["an Autark node that loads data", AUTARK_LOAD] as [string, Reader]])(
    "%s run by the owner's Run this node is given the tabs", async (_node, reader) => {
      expect(given(await pooled(c.handedOn), reader)).toEqual(c.sent.tabs);
    },
  );

  test("a Python node is sent what the case says, by both", async () => {
    const held = await pooled(c.handedOn);
    const sent = c.sent.pool ?? c.sent.tabs;

    expect(await played(PYTHON.type, normalizeFlowInput(held))).toEqual(sent);
    expect(given(held, PYTHON)).toEqual(sent);
  });
});

describe("what the owner's Run this node gives of the pool, by which nodes the run runs", () => {
  const [bare] = cases.byTabs;

  test("a Map Editor below a chart that nobody drew yet is given the tabs through it, and a Python node the inputs", async () => {
    const held = await pooled(bare.handedOn);

    expect(given(held, MAP_EDITOR, CHART)).toEqual(bare.sent.tabs);
    expect(given(held, PYTHON, CHART)).toEqual(bare.sent.pool);
  });

  test("a run holds one output of the pool, so a Python node it runs beside a Map Editor is given the tabs too", async () => {
    const held = await pooled(bare.handedOn);

    expect(given(held, PYTHON, MAP_EDITOR)).toEqual(bare.sent.tabs);
    // An Autark pass runs in the tab, on what its node holds there.
    expect(given(held, PYTHON, AUTARK_PASS)).toEqual(bare.sent.pool);
  });

  const [text] = cases.several.filter((c) => c.name === "a table with no rows and a text");

  test("a node whose dataset the pool picks is given the tabs, the first of which picks it", async () => {
    expect(given(await pooled(text.handedOn), PICKED)).toEqual({ path: "art-text", dataType: "str" });
  });

  test("a node whose dataset another circle picks is given the inputs", async () => {
    expect(given(await pooled(text.handedOn), { ...PICKED, circle: "in_1" })).toEqual(text.sent.pool);
  });
});

test("the tabs of a second pool are the first's alone, whose inputs the second names", async () => {
  const [, pair] = cases.byTabs;
  const first = normalizeFlowInput(await pooled(pair.handedOn));
  const second = normalizeFlowInput(await pooled({ dataType: "outputs", data: [first, { path: "art-text", dataType: "str" }] }));

  expect(await played(DATA_EXPORT.type, second)).toEqual({ dataType: "outputs", data: [...pair.sent.tabs.data, { path: "art-text", dataType: "str" }] });
  expect(executionInputRef(second)).toEqual({ dataType: "outputs", data: [pair.sent.pool, { path: "art-text", dataType: "str" }] });
});
