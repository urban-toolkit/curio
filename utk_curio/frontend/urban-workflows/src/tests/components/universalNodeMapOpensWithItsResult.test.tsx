/**
 * A map of a dataflow that opens with results draws the result it was left
 * with by itself, and that is no run of the map.
 *
 * Only a browser runs a map that loads data of its own or runs a pass, so a
 * load had nothing to draw such a map from: an unwired one said "Not drawn
 * yet", and a wired one loaded its data on the server again at every opening.
 * The load now names the file its last result is in (`opensWith`,
 * hook/useCode), and the map's first draw takes its own tables from there. It
 * asks the sandbox for nothing, hands nothing on, leaves the tags on the map
 * as they are, and leaves the node as it opened, one that could not be drawn
 * among them, which says so on its body.
 *
 * The node is UniversalNode with the behavior the canvas registers for it
 * (registry/builtinBehaviors: autkViewBehavior, around autkGrammarBehavior)
 * and its own state (hook/useNodeState), drawing with the stand-in grammar of
 * _support/autkNodeMocks. The editor stands in for NodeEditor's part in a
 * draw: the document a send hands it reaches the grammar a commit later, while
 * the node shows it runs.
 */
import React from "react";
import { act, render, waitFor } from "@testing-library/react";

/** What each document the editor handed the grammar returned, in order. */
const mockApplies: Array<Promise<void>> = [];
const mockMarkNodeErrored = jest.fn();
/** The node telling the run it ended, which a run waits for. */
const mockSignalNodeExecDone = jest.fn();
/** What the canvas does with the selection tags on a node a run drew (autkViewBehavior). */
const mockClearSelectionTagsOf = jest.fn();
/** The flow's edges, the same list on every read, as the canvas keeps them. */
const mockEdges: { current: any[] } = { current: [] };
const mockWorkflowName = { current: "Map opens" };

jest.mock("reactflow", () => ({
  Handle: () => null,
  useEdges: () => [],
  useUpdateNodeInternals: () => () => undefined,
}));
jest.mock("../../components/styles", () => {
  const React = require("react");
  return { NodeContainer: ({ children }: any) => React.createElement("div", null, children) };
});
jest.mock("../../components/editing/NodeEditor", () => {
  const React = require("react");
  return {
    __esModule: true,
    default: ({ setSendCodeCallback, applyGrammar, output, contentComponent }: any) => {
      const [sent, setSent] = React.useState(null);
      React.useEffect(() => {
        // The play entry point, registered on mount as the real editor does.
        setSendCodeCallback((code: string) => setSent((last: any) => ({ code, sends: (last?.sends ?? 0) + 1 })));
      }, []);
      React.useEffect(() => {
        // GrammarEditor: the resolved document goes to the grammar while the
        // node shows it runs.
        if (!sent || output?.code !== "exec") return;
        mockApplies.push(applyGrammar(sent.code));
      }, [sent]);
      return React.createElement(React.Fragment, null, contentComponent);
    },
  };
});
jest.mock("../../components/DescriptionModal", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/OutputIcon", () => ({ OutputIcon: () => null }));
jest.mock("../../components/edges/InputIcon", () => ({ InputIcon: () => null }));
jest.mock("../../components/UnresolvedNode", () => ({ UnresolvedNode: () => null }));
jest.mock("../../components/agents/attach/NodeAgentBadges", () => ({ NodeAgentBadges: () => null }));
jest.mock("../../components/nodes/NodeOutcomeStrip", () => ({ NodeOutcomeStrip: () => null }));
jest.mock("../../registry/nodeRegistry", () => {
  const autark = {
    id: "curio.builtin/autk-grammar",
    hasCode: false,
    hasGrammar: true,
    hasWidgets: true,
    adapter: {
      handles: [],
      editor: {},
      container: {},
      useNodeBehavior: (data: any, nodeState: any) =>
        require("../../adapters/node/autkViewBehavior").useAutkViewBehavior(data, nodeState),
    },
  };
  const byType: Record<string, any> = { [autark.id]: autark };
  return {
    getNodeDescriptor: (type: string) => byType[type],
    tryGetNodeDescriptor: (type: string) => byType[type],
    subscribeToRegistry: () => () => {},
  };
});
jest.mock("../../registry/registryReadiness", () => ({
  isRegistryReady: () => true,
  subscribeToRegistryReady: () => () => {},
}));
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    projectId: "flow-1",
    signalNodeExecDone: mockSignalNodeExecDone,
    isRunActive: false,
    serverRunActive: false,
    dashboardOn: false,
    dashboardStopped: null,
    edges: mockEdges.current,
    nodes: [],
    nodeExecStatus: {},
    markNodeErrored: mockMarkNodeErrored,
    clearSelectionTagsOf: mockClearSelectionTagsOf,
    workflowNameRef: mockWorkflowName,
    scenarios: [],
  }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ lockedNodes: {} }),
}));
// The node's own state reads the starters and the user, and reports its outcome.
jest.mock("../../providers/StarterProvider", () => ({ useStarterContext: () => ({ editUserStarter: () => {} }) }));
jest.mock("../../providers/UserProvider", () => ({ useUserContext: () => ({ user: null }) }));
jest.mock("../../services/nodeRuntimeReport", () => ({
  reportFromNodeOutput: () => null,
  reportNodeRuntime: async () => {},
}));
// The map's toasts, the outputs it reads and its grammar.
jest.mock("../../providers/ToastProvider", () => require("../_support/autkNodeMocks").toastProviderModule);
jest.mock("../../services/api", () => require("../_support/autkNodeMocks").apiModule);
jest.mock("../../JavaScriptInterpreter", () => ({ JavaScriptInterpreter: class {} }));
jest.mock("@urban-toolkit/autk-grammar", () => require("../_support/autkNodeMocks").autkGrammarModule, { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
jest.mock(
  "@urban-toolkit/autk-db",
  () => ({ AutkDb: class { async init() { throw new Error("no autk-db in this test"); } } }),
  { virtual: true },
);

import UniversalNode from "../../components/UniversalNode";
import ProvenanceProvider, { useProvenanceContext } from "../../providers/ProvenanceProvider";
import { OUT_OF_DATE, runKeyOf } from "../../utils/references/runKeys";
import {
  apiModule, drawnExports, failedDraws, grammarRuns, heldDraws, inputsByPath, resetAutkNodeMocks, showToast,
} from "../_support/autkNodeMocks";
import { stubWebGpu, unstubWebGpu } from "../_support/autkNode";

/** The file of the result the map was left with, and what the node says of it as it opens. */
const STORED = "1700000000000_aaaa0001";
const OPENED = { code: "success", content: `Saved to file: ${STORED}` };

/** A table of one point, which holds *name*. */
const table = (name: string) => ({
  type: "FeatureCollection",
  features: [{ type: "Feature", geometry: { type: "Point", coordinates: [0, 0] }, properties: { name, value: 1 } }],
});
/** A table as a node hands it on. */
const layer = (layerName: string, name: string) =>
  ({ dataType: "geodataframe", data: table(name), layerName, layerType: "points" });

/** What the map loads itself, on the server when it runs. */
const STREETS = { type: "geojson", geojsonFileUrl: "docs/examples/data/streets.geojson", outputTableName: "streets" };
/** A pass over it, which writes a table of its own. */
const PASS = {
  dataRef: "streets", attributes: { v: "properties.value" }, wgslFunction: "return v * 2.0;",
  outputColumnName: "twice", outputTableName: "shade", layerType: "points",
};
const draws = (...tables: string[]) => ({ map: { layerRefs: tables.map((dataRef) => ({ dataRef })) } });

/** The provenance provider the node files its runs with. */
const provenance: { current: ReturnType<typeof useProvenanceContext> | null } = { current: null };
function ProvenanceProbe() {
  provenance.current = useProvenanceContext();
  return null;
}
const canvas = (data: any) => (
  <ProvenanceProvider>
    <ProvenanceProbe />
    <UniversalNode data={data} isConnectable />
  </ProvenanceProvider>
);

/** The sandbox, which answers a load of the map's data with the table a test left there. */
const interpretCode = jest.fn((...args: any[]) => {
  args[4]({ stdout: [], stderr: "", output: { path: "art-loaded", dataType: "list" } });
});

/** Until every document that reached the grammar, *count* of them, is drawn or has failed. */
async function drawn(count: number) {
  await waitFor(() => expect(mockApplies).toHaveLength(count));
  await act(async () => { await Promise.all(mockApplies); });
}

/** The map *document* in a dataflow that just opened, with the result it was left with, drawn unless a test holds that. */
async function openTheMap(document: object, more: Record<string, unknown> = {}) {
  const code = JSON.stringify(document);
  const data: any = {
    nodeId: "map",
    nodeType: "curio.builtin/autk-grammar",
    code,
    defaultCode: code,
    input: "",
    triggerExec: 0,
    output: { ...OPENED },
    executedCode: runKeyOf(code, undefined, undefined),
    opensWith: STORED,
    outputCallback: jest.fn(),
    interactionsCallback: jest.fn(),
    jsInterpreter: { interpretCode },
    ...more,
  };
  let view!: ReturnType<typeof render>;
  await act(async () => { view = render(canvas(data)); });
  if (heldDraws.until) await waitFor(() => expect(grammarRuns).toHaveLength(1));
  else await drawn(1);
  return { view, data };
}

/** The tables of the grammar's run *index*: the names their rows hold. */
const tablesDrawn = (index = 0) => Object.fromEntries(grammarRuns[index].spec.data.map((source: any) => [
  source.outputTableName, source.geojsonObject.features.map((feature: any) => feature.properties.name),
]));

/** What a run of the map would have done, and an opening does not. */
const doneOfARun = (data: any) => ({
  "asked of the sandbox": interpretCode.mock.calls.length,
  "handed on": data.outputCallback.mock.calls.length,
  "tags emptied": mockClearSelectionTagsOf.mock.calls.length,
  "marked as failed": mockMarkNodeErrored.mock.calls.length,
  toasts: showToast.mock.calls.length,
  "runs listed": (provenance.current?.getAllNodeProvenance()["map"] ?? []).length,
});
const NOTHING = {
  "asked of the sandbox": 0, "handed on": 0, "tags emptied": 0, "marked as failed": 0, toasts: 0, "runs listed": 0,
};

beforeEach(() => {
  resetAutkNodeMocks();
  drawnExports.of = (_table, handed) => handed;
  inputsByPath.current = {
    [STORED]: {
      dataType: "dict",
      data: { dataType: "outputs", data: [layer("streets", "stored streets"), layer("shade", "what the pass wrote")] },
    },
    "art-loaded": {
      dataType: "list",
      data: [{ dataType: "dict", data: { name: "streets", type: "points", geojson: table("streets loaded again") } }],
    },
  };
  apiModule.fetchData.mockClear();
  interpretCode.mockClear();
  mockApplies.length = 0;
  mockEdges.current = [];
  mockMarkNodeErrored.mockClear();
  mockSignalNodeExecDone.mockClear();
  mockClearSelectionTagsOf.mockClear();
  provenance.current = null;
  stubWebGpu();
});

afterEach(() => unstubWebGpu());

test("an unwired map draws every table of its stored result, what its passes wrote too, and runs nothing", async () => {
  const { data } = await openTheMap({ data: [STREETS], compute: [PASS], ...draws("streets", "shade") });

  expect(grammarRuns).toHaveLength(1);
  expect(tablesDrawn()).toEqual({ streets: ["stored streets"], shade: ["what the pass wrote"] });
  expect(grammarRuns[0].spec.compute).toBeUndefined();
  expect(apiModule.fetchData.mock.calls.map(([path]) => path)).toEqual([STORED]);
  expect(doneOfARun(data)).toEqual(NOTHING);
});

test("an unwired map that compares two cities seen from places draws them whole again, in the system they were seen in", async () => {
  // A row in each table, in zone 18 of UTM: the design stands on an empty lot and the eye in the street, so without the line
  // around them all autk-db cuts both, and the comparison, to the city it loads first.
  const EAST = { city: 0, city_with_design: 60, eyes: 40, view_change: 40 };
  const seen = (name: keyof typeof EAST) => ({
    ...layer(name, name),
    data: {
      type: "FeatureCollection", crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::32618" } },
      features: [{ type: "Feature", geometry: { type: "Point", coordinates: [583330 + EAST[name], 4507340] }, properties: { name } }],
    },
  });
  inputsByPath.current[STORED] = {
    dataType: "dict",
    data: { dataType: "outputs", data: [seen("city"), seen("city_with_design"), seen("eyes"), seen("view_change")] },
  };
  const file = (outputTableName: string) =>
    ({ type: "geojson", geojsonFileUrl: `docs/examples/data/${outputTableName}.geojson`, outputTableName, coordinateFormat: "EPSG:32618" });
  const impact = {
    type: "impact", outputTableName: "view_change", viewpoints: { dataRef: "eyes" }, aggregation: { type: "classes" },
    layers: [{ id: "buildings", dataRef: "city", afterRef: "city_with_design", type: "buildings" }],
  };

  const { data } = await openTheMap({
    data: [file("city"), file("city_with_design"), file("eyes")], compute: [impact], ...draws("city_with_design", "view_change"),
  });

  expect(grammarRuns).toHaveLength(1);
  const { spec } = grammarRuns[0];
  expect(spec.data.map((source: any) => source.outputTableName)).toEqual(["__curio_area", "city", "city_with_design", "eyes", "view_change"]);
  expect(spec.workspaces).toEqual([{ coordinateFormat: "EPSG:32618", precisionGrid: 0.01 }]);
  expect(spec.compute).toBeUndefined();
  expect(doneOfARun(data)).toEqual(NOTHING);
});

test.each([
  ["up to date", {}, (code: string) => runKeyOf(code, undefined, undefined)],
  ["out of date", { output: { ...OPENED, runKey: OUT_OF_DATE }, executedCode: OUT_OF_DATE }, () => OUT_OF_DATE],
])("the node is left as it opened, %s", async (_name, opened, key) => {
  const { data } = await openTheMap({ data: [STREETS], ...draws("streets") }, opened);

  expect(grammarRuns).toHaveLength(1);
  // It shows what it opened with again a moment after its drawing ends.
  await waitFor(() => expect(data.output).toEqual({ ...OPENED, runKey: key(data.code) }));
  expect(data.executedCode).toBe(key(data.code));
});

test("a wired map takes its input's tables from its input, and its own from its stored result", async () => {
  mockEdges.current = [{ id: "e", source: "up", target: "map", targetHandle: "in" }];
  inputsByPath.current["art-input"] = { dataType: "geodataframe", data: table("the input now") };
  inputsByPath.current[STORED] = {
    dataType: "dict",
    data: { dataType: "outputs", data: [layer("input_0", "the input then"), layer("streets", "stored streets")] },
  };

  const { data } = await openTheMap(
    { data: [STREETS], ...draws("input_0", "streets") },
    { input: { path: "art-input", dataType: "geodataframe" } },
  );

  expect(tablesDrawn()).toEqual({ input_0: ["the input now"], streets: ["stored streets"] });
  expect(doneOfARun(data)).toEqual(NOTHING);
});

test("a map that cannot be drawn as it opens says so on its body, and nothing else changes", async () => {
  failedDraws.error = new Error("the GPU went away");

  const { view, data } = await openTheMap({ data: [STREETS], ...draws("streets") });

  expect(grammarRuns).toHaveLength(1);
  await waitFor(() => expect(view.container.querySelector('[data-curio-node-empty="not-run"]')).not.toBeNull());
  expect(data.output).toEqual({ ...OPENED, runKey: data.executedCode });
  expect(doneOfARun(data)).toEqual(NOTHING);
});

test("guard: a run of the map after it opened loads its data", async () => {
  const { view, data } = await openTheMap({ data: [STREETS], ...draws("streets") });

  await act(async () => { view.rerender(canvas({ ...data, triggerExec: 1 })); });
  await drawn(2);

  expect(interpretCode.mock.calls[0][1]).toContain("streets.geojson");
  expect(tablesDrawn(1)).toEqual({ streets: ["streets loaded again"] });
});

test("guard: a run that reaches the map while it still draws what it opened with ends once, on its own drawing", async () => {
  let openingEnds: () => void = () => {};
  heldDraws.until = new Promise<void>((resolve) => { openingEnds = resolve; });
  const { view, data } = await openTheMap({ data: [STREETS], ...draws("streets") });
  expect(data.output.code).toBe("exec");
  expect(tablesDrawn()).toEqual({ streets: ["stored streets"], shade: ["what the pass wrote"] });
  mockSignalNodeExecDone.mockClear();

  const running: any = { ...data, triggerExec: 1 };
  await act(async () => { view.rerender(canvas(running)); });
  await waitFor(() => expect(mockApplies).toHaveLength(2));
  expect(mockSignalNodeExecDone).not.toHaveBeenCalled();
  await act(async () => {
    heldDraws.until = null;
    openingEnds();
  });
  await drawn(2);

  expect(tablesDrawn(1)).toEqual({ streets: ["streets loaded again"] });
  expect(mockSignalNodeExecDone).toHaveBeenCalledTimes(1);
  expect(running.output.code).toBe("success");
  expect(running.output.content).not.toBe(OPENED.content);
  expect(doneOfARun(running)).toMatchObject({ "handed on": 1, "tags emptied": 1, "runs listed": 1 });
});
