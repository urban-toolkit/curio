/**
 * A Play's run of an Autark map ends when the drawing that Play asked for
 * hands on what it drew, on the canvas's own path: the node hands its rows on
 * through `outputCallback`, which the canvas wires to `applyNewOutput`
 * (providers/flow/useDataflowDoc's `runtime`), and that ends the node's part
 * of the run (`signalNodeExecDone`, providers/flow/usePlayAll), which reports
 * it to the run on the server (useServerRun's `finishInBrowser`) and takes the
 * run's guard down once it is the last.
 *
 * Running a loader hands the map its rows, and once that run ends the map
 * draws them on its own. A Play of the map is a second run, which can reach
 * the map while that drawing is under way: the Play's own drawing then waits
 * behind it, or starts once it has ended. The drawing under way gives the node
 * no outcome (#1662), and its hand-on ends nothing: the run, and what the
 * server keeps of the map's step, wait for the Play's own drawing to hand on.
 * A Play whose document reaches the map while that drawing is under way, a
 * document that will draw in its place, no longer wants it: the drawing ends
 * its database at once, draws nothing more and hands nothing on
 * (adapters/node/autkDbClose). A Play that ends before its document reaches
 * the map, refused by the widgets pass or stopped while its document waits
 * there, leaves the drawing under way to draw to its end, as one that ends no
 * run: its maps stay, and it hands on its rows as rows that end no run. A Play
 * with no drawing under way ends on its own hand-on, as it always did.
 *
 * Dev 0.17.448 showed the run ending on the hand-on of the drawing it
 * overtook, about 2 s before the Play's own drawing ended
 * (ci-reports/merges-dev-1129, check 4). #1662's repro,
 * universalNodeMapPlayEndsOnItsDrawing, hands the map a stand-in
 * `outputCallback`, so no hand-on reached the run there.
 *
 * The node is UniversalNode with the Autark node's behavior as the canvas
 * registers it, drawing with the stand-in grammar of _support/autkNodeMocks,
 * which holds the map's own drawing under way, as in #1662's repro; the reads
 * of the rows a run hands the map, and the sandbox's keep of the rows a map
 * that computes hands on, are held until a test lets them answer, and the
 * editor stands in for NodeEditor's part in a play. Around the node, the
 * canvas's part, as FlowProvider wires it: the real usePlayAll and
 * useApplyOutput over the canvas's nodes, and the node's `outputCallback`
 * built as useDataflowDoc's `runtime` builds it. The Play's browser part
 * starts with usePlayAll's `playNodes`, as `finishInBrowser` starts it, with
 * the hook that reports each node to the run on the server, which builds the
 * report as `finishInBrowser` does. The rows the map hands on are recorded
 * where `propagateDownstreamInputs` takes them to the nodes it feeds, and as
 * the canvas is handed them, with whether they end no run.
 */
import React from "react";
import { act, render, waitFor } from "@testing-library/react";
import type { ReactFlowInstance } from "reactflow";

/**
 * What happens, in order: each document the editor hands the grammar, each
 * hand-on of rows, each outcome the map shows, each report to the run on the
 * server, and the run's end.
 */
const mockEvents: string[] = [];
/**
 * NodeEditor's widgets pass, which a test can hold: the sends it holds wait.
 * With *refuses*, it refuses the document as NodeEditor's `resolveError` does
 * (an input it cannot resolve): the node shows that error, set from outside,
 * and nothing reaches the grammar.
 */
const mockWidgetsPass: { held: boolean; waiting: Array<() => void>; refuses: string | null } = {
  held: false,
  waiting: [],
  refuses: null,
};
/** What each document the editor handed the grammar returned, in order. */
const mockApplies: Array<Promise<void>> = [];
/** The reads of rows a test holds, by artifact, each until the test lets it answer. */
const mockHeldReads = new Map<string, Promise<void>>();
const mockMarkNodeErrored = jest.fn();
/** What the canvas does with the selection tags on a node a run drew (autkViewBehavior). */
const mockClearSelectionTagsOf = jest.fn();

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
    default: ({ setSendCodeCallback, applyGrammar, output, contentComponent, setOutputCallback }: any) => {
      const [sent, setSent] = React.useState(null);
      React.useEffect(() => {
        // The play entry point, registered on mount as the real editor does.
        setSendCodeCallback((code: string) => {
          const pass = () => {
            if (mockWidgetsPass.refuses !== null) {
              mockEvents.push("the widgets pass refuses the document");
              setOutputCallback?.({ code: "error", content: mockWidgetsPass.refuses });
              return;
            }
            setSent((last: any) => ({ code, sends: (last?.sends ?? 0) + 1 }));
          };
          if (mockWidgetsPass.held) mockWidgetsPass.waiting.push(pass);
          else pass();
        });
        return () => setSendCodeCallback(undefined);
      }, []);
      React.useEffect(() => {
        // GrammarEditor: the resolved document goes to the grammar while the
        // node shows it runs.
        if (!sent || output?.code !== "exec") return;
        mockEvents.push("document to the grammar");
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
  // The Autark node with the behavior the canvas registers for it
  // (registry/builtinBehaviors).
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
// The flow the nodes read, as FlowProvider gives it: a context, so a change
// of the run's state draws the node again, as on the canvas.
jest.mock("../../providers/FlowProvider", () => {
  const React = require("react");
  const FlowContext = React.createContext(null);
  return { useFlowContext: () => React.useContext(FlowContext), MockFlowContext: FlowContext };
});
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ lockedNodes: {} }),
}));
// The node's own state reads the starters and the user.
jest.mock("../../providers/StarterProvider", () => ({ useStarterContext: () => ({ editUserStarter: () => {} }) }));
jest.mock("../../providers/UserProvider", () => ({ useUserContext: () => ({ user: null }) }));
// The map's toasts, its input's artifacts and its grammar.
jest.mock("../../providers/ToastProvider", () => require("../_support/autkNodeMocks").toastProviderModule);
jest.mock("../../services/api", () => {
  const { apiModule } = require("../_support/autkNodeMocks");
  return {
    ...apiModule,
    fetchData: async (path: string, ...rest: unknown[]) => {
      const held = mockHeldReads.get(path);
      if (held) await held;
      return apiModule.fetchData(path, ...rest);
    },
  };
});
jest.mock("../../JavaScriptInterpreter", () => ({ JavaScriptInterpreter: class {} }));
jest.mock("@urban-toolkit/autk-grammar", () => require("../_support/autkNodeMocks").autkGrammarModule, { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
jest.mock(
  "@urban-toolkit/autk-db",
  () => ({ AutkDb: class { async init() { throw new Error("no autk-db in this test"); } } }),
  { virtual: true },
);

import UniversalNode from "../../components/UniversalNode";
import ProvenanceProvider, { useProvenanceContext, type NodeExecRecord } from "../../providers/ProvenanceProvider";
import { formatDate, mapTypes } from "../../utils/formatters";
import { usePlayAll } from "../../providers/flow/usePlayAll";
import type { PlayAllState } from "../../providers/flow/usePlayAll";
import { useApplyOutput } from "../../providers/flow/useApplyOutput";
import type { IOutput, NodeExecOutcome } from "../../providers/flow/flowTypes";
import { grammarRuns, heldDraws, inputsByPath, ONE_ROW, resetAutkNodeMocks, showToast } from "../_support/autkNodeMocks";
import { stubWebGpu, unstubWebGpu } from "../_support/autkNode";
import { viewElementId } from "../../adapters/node/autkViews";

const { MockFlowContext } = jest.requireMock("../../providers/FlowProvider") as {
  MockFlowContext: React.Context<unknown>;
};

/** The map's document: its input's one layer. */
const MAP = JSON.stringify({ map: { layerRefs: [{ dataRef: "input_0" }] } });
/** The rows the loader's run handed the map: a point it draws. */
const LOADED = { path: "art-loaded", dataType: "geodataframe" };
/** The rows the Play's run hands it: points it draws too. */
const PLAYED_POINTS = { path: "art-played-points", dataType: "geodataframe" };
/** Rows the Play's run hands it that it refuses: a frame with no geometry column. */
const PLAYED_FRAME = { path: "art-played-frame", dataType: "dataframe" };
/** The words of that refusal. */
const PLAYED_REFUSAL = "input_0 has no geometry column";
/** Rows that reach the map later, with no run: points it draws on its own. */
const REDRAWN = { path: "art-redrawn", dataType: "geodataframe" };
/** What the widgets pass says when it refuses a Play's document. */
const WIDGETS_REFUSAL = "input_0 has no column named stables";
/**
 * The map's document when it computes a column of its input's rows too: once
 * it drew its maps, it hands on what it computed, which the sandbox keeps
 * first (adapters/node/autkHandOn `handOnOutput`).
 */
const COMPUTED_MAP = JSON.stringify({
  compute: [{ dataRef: "input_0", attributes: { v: "pop" }, wgslFunction: "return v * 2.0;", outputColumnName: "twice" }],
  map: { layerRefs: [{ dataRef: "input_0" }] },
});
/** The rows the sandbox keeps what that map computed as. */
const KEPT = { path: "art-kept", dataType: "outputs" };

/** Each hand-on of the map as the canvas is handed it: the rows, and whether they end no run (`endsNoRun`). */
const handOns: Array<{ rows: string; endsNoRun: boolean }> = [];
/** The sandbox's answers to the map's keeps of what it computed, each held until a test gives it. */
let keeps: Array<() => void> = [];
/** The sandbox the map keeps what it computed in (the node's `jsInterpreter`), which holds each answer. */
const keepInSandbox = jest.fn(
  (_unresolved: string, _code: string, _input: string, _types: unknown[], answer: (json: unknown) => void) => {
    keeps.push(() => answer({ stdout: [], stderr: "", output: KEPT }));
  },
);

/** The flow's edges and run states, the same objects on every read, as the canvas keeps them. */
const EDGES = [{ id: "loader-map", source: "loader", target: "map" }];
const EXEC_STATUS = { loader: "executed" };
const WORKFLOW_NAME = { current: "Map play" };

/** The events of one drawing's hand-on, by the rows it hands on. */
const handsOn = (input: { path: string }) => `rows of ${input.path} handed on`;
const RUN_ENDS = "the run ends: its guard comes down";

/** What the run on the server is told of each node, as useServerRun's `finishInBrowser` reports it. */
const reports: Array<{ status: "ok" | "error"; message?: string }> = [];

/** The canvas around the map, set as it renders: what a test drives it with and reads it by. */
const canvas: {
  applyNewOutput: (output: IOutput) => void;
  playNodes: (nodeIds: string[], hooks: Pick<PlayAllState, "onNodeDone" | "onFinish">, mustRun: readonly string[]) => boolean;
  cancelRun: () => void;
  setServerRunActive: (active: boolean) => void;
  setNodes: React.Dispatch<React.SetStateAction<any[]>>;
  nodes: () => any[];
} = {
  applyNewOutput: () => {},
  playNodes: () => false,
  cancelRun: () => {},
  setServerRunActive: () => {},
  setNodes: () => {},
  nodes: () => [],
};

/** The map's data as the canvas holds it now. */
const mapData = () => canvas.nodes().find((node) => node.id === "map")?.data;

/**
 * The map's history, as the Provenance drawer lists its runs: the entries the
 * canvas's ProvenanceProvider filed for it, read where the provider keeps
 * them (a canvas bound to no dataflow's doc keeps them in the browser).
 */
const history: { entries: () => NodeExecRecord[] } = { entries: () => [] };

function HistoryProbe() {
  const { provenanceGraphNodesRef } = useProvenanceContext();
  history.entries = () => provenanceGraphNodesRef.current["map"] ?? [];
  return null;
}

/**
 * Where `propagateDownstreamInputs` takes a node's rows to the nodes it feeds
 * (providers/flow/useGraphEdits): each hand-on, by the rows handed on.
 */
const handedDownstream = ((_nodeId: string, output: unknown) => {
  mockEvents.push(handsOn(output as { path: string }));
}) as unknown as Parameters<typeof useApplyOutput>[0]["propagateDownstreamInputs"];

/**
 * The canvas as FlowProvider wires it around a node: the run in the browser
 * (usePlayAll), what a node's output does (useApplyOutput), and the flow the
 * node reads.
 */
function Canvas({ data }: { data: any }) {
  const [nodes, setNodes] = React.useState<any[]>(() => [{ id: "map", position: { x: 0, y: 0 }, data }]);
  // React Flow's store, which `reactFlow` reads: the nodes the canvas drew last.
  const nodesRef = React.useRef(nodes);
  nodesRef.current = nodes;
  const [isRunActive, setIsRunActiveState] = React.useState(false);
  const [serverRunActive, setServerRunActive] = React.useState(false);
  const [, setOutputs] = React.useState<IOutput[]>([]);
  const outputsRef = React.useRef<IOutput[]>([]);
  const playAllStateRef = React.useRef<PlayAllState | null>(null);
  const flushInstallSyncRef = React.useRef(() => {});
  const markNodeErroredRef = React.useRef((nodeId: string) => { mockMarkNodeErrored(nodeId); });
  const markNodeExecutedRef = React.useRef((_nodeId: string) => {});
  const scheduleInstallSyncRef = React.useRef((_nodeId: string) => {});
  const emittedForInputRef = React.useRef(new Map<string, unknown>());
  const reactFlow = React.useMemo(() => ({
    getNodes: () => nodesRef.current,
    getEdges: () => EDGES,
    getNode: (id: string) => nodesRef.current.find((node) => node.id === id),
  }) as unknown as ReactFlowInstance, []);
  // The run's guard (`isRunActive`), which the Run All button shows as
  // `data-run-active` and the e2e helpers wait on.
  const setIsRunActive = React.useCallback((active: React.SetStateAction<boolean>) => {
    if (active === false) mockEvents.push(RUN_ENDS);
    setIsRunActiveState(active);
  }, []);
  const { signalNodeExecDone, playNodes, cancelRun } = usePlayAll({
    playAllStateRef, setIsRunActive, flushInstallSyncRef, showToast: showToast as any, reactFlow,
    markNodeErroredRef, setNodes, emittedForInputRef,
  });
  const { applyNewOutput } = useApplyOutput({
    propagateDownstreamInputs: handedDownstream, emittedForInputRef, reactFlow, outputsRef, setOutputs,
    markNodeExecutedRef, scheduleInstallSyncRef, signalNodeExecDone,
  });
  canvas.applyNewOutput = applyNewOutput;
  canvas.playNodes = playNodes;
  canvas.cancelRun = cancelRun;
  canvas.setServerRunActive = setServerRunActive;
  canvas.setNodes = setNodes;
  canvas.nodes = () => nodesRef.current;
  // Each outcome the map shows, told to the run (UniversalNode's output effect).
  const signal = React.useCallback((nodeId: string, outcome?: NodeExecOutcome) => {
    if (outcome) mockEvents.push(outcome.failed ? "the map shows an error" : "the map shows success");
    signalNodeExecDone(nodeId, outcome);
  }, [signalNodeExecDone]);
  const flow = React.useMemo(() => ({
    signalNodeExecDone: signal,
    isRunActive,
    serverRunActive,
    dashboardOn: false,
    dashboardStopped: null,
    edges: EDGES,
    nodes: [],
    nodeExecStatus: EXEC_STATUS,
    markNodeErrored: mockMarkNodeErrored,
    clearSelectionTagsOf: mockClearSelectionTagsOf,
    workflowNameRef: WORKFLOW_NAME,
    scenarios: [],
  }), [signal, isRunActive, serverRunActive]);
  const map = nodes.find((node) => node.id === "map");
  return (
    <MockFlowContext.Provider value={flow}>
      <ProvenanceProvider>
        <HistoryProbe />
        <UniversalNode data={map.data} isConnectable />
      </ProvenanceProvider>
    </MockFlowContext.Provider>
  );
}

let releaseOwnDrawing: () => void = () => {};
let releasesOfReads: Array<() => void> = [];

/** Hold the read of the artifact *path* until the function this returns lets it answer. */
function holdRead(path: string): () => void {
  let release: () => void = () => {};
  mockHeldReads.set(path, new Promise<void>((resolve) => {
    release = resolve;
  }));
  releasesOfReads.push(release);
  return release;
}

beforeEach(() => {
  resetAutkNodeMocks();
  inputsByPath.current = {
    "art-loaded": { dataType: "geodataframe", data: ONE_ROW },
    "art-played-points": { dataType: "geodataframe", data: ONE_ROW },
    "art-played-frame": { dataType: "dataframe", data: { zone: ["n", "s"], pop: [1, 2] } },
    "art-redrawn": { dataType: "geodataframe", data: ONE_ROW },
  };
  mockEvents.length = 0;
  mockApplies.length = 0;
  mockHeldReads.clear();
  releasesOfReads = [];
  reports.length = 0;
  handOns.length = 0;
  keeps = [];
  keepInSandbox.mockClear();
  mockWidgetsPass.held = false;
  mockWidgetsPass.waiting = [];
  mockWidgetsPass.refuses = null;
  mockMarkNodeErrored.mockClear();
  stubWebGpu();
  // The map's own drawing is held in the grammar's run until a test lets it end.
  heldDraws.until = new Promise<void>((resolve) => {
    releaseOwnDrawing = resolve;
  });
});

afterEach(async () => {
  // A run a case left going ends, and its stall watchdog with it.
  await act(async () => {
    canvas.cancelRun();
  });
  releaseOwnDrawing();
  releasesOfReads.forEach((release) => release());
  keeps.splice(0).forEach((keep) => keep());
  unstubWebGpu();
});

/**
 * The map as the canvas holds it, fed the loader's rows, which it has not
 * drawn yet: its document is *code* (MAP when none is given), and
 * *jsInterpreter* is the sandbox it keeps what it computes in.
 */
async function openTheMap({ code = MAP, jsInterpreter }: { code?: string; jsInterpreter?: unknown } = {}) {
  const data = {
    nodeId: "map",
    nodeType: "curio.builtin/autk-grammar",
    code,
    defaultCode: code,
    input: LOADED,
    triggerExec: 0,
    ...(jsInterpreter ? { jsInterpreter } : {}),
    // As the canvas builds it (useDataflowDoc's `runtime`): what the node
    // hands on goes to applyNewOutput.
    outputCallback: (nodeId: string, output: unknown, options?: { endsNoRun?: boolean }) => {
      handOns.push({ rows: (output as { path: string }).path, endsNoRun: options?.endsNoRun === true });
      canvas.applyNewOutput({ nodeId, output, ...options } as IOutput);
    },
    interactionsCallback: jest.fn(),
  };
  await act(async () => {
    render(<Canvas data={data} />);
  });
}

/** The map handed new data, as the canvas hands a node a copy of its data with *changes*. */
function handTheMap(changes: Record<string, unknown>) {
  canvas.setNodes((nodes) => nodes.map((node) => (
    node.id === "map" ? { ...node, data: { ...node.data, ...changes } } : node
  )));
}

/**
 * The map draws the loader's rows on its own, and that drawing is under way:
 * the grammar runs it, and the node shows it runs.
 */
async function drawingOnItsOwn() {
  await openTheMap();
  await waitFor(() => expect(grammarRuns).toHaveLength(1));
  expect(mockEvents).toEqual(["document to the grammar"]);
  expect(mapData().output?.code).toBe("exec");
}

/** The Play is clicked: the map shows it runs, and the run's part on the server hands it *input*, new rows. */
async function playsServerPart(input: unknown) {
  await act(async () => {
    canvas.setServerRunActive(true);
    handTheMap({ serverOutput: { seq: 1, output: { code: "exec", content: "" } }, input });
  });
}

/**
 * The run's part on the server ends, and its browser part runs the map, as
 * useServerRun's `finish` starts it: `finishInBrowser`, then the server's
 * flag down, in one tick. The hook reports each node to the run on the server
 * as `finishInBrowser`'s does.
 */
async function playsBrowserPart() {
  await act(async () => {
    canvas.playNodes(["map"], {
      onNodeDone: (nodeId, outcome) => {
        const shown = canvas.nodes().find((node) => node.id === nodeId)?.data?.output?.content;
        const report = outcome.failed
          ? { status: "error" as const, message: outcome.skipReason ?? outcome.message ?? String(shown ?? "") }
          : { status: "ok" as const };
        reports.push(report);
        mockEvents.push(`reported ${report.status}`);
      },
    }, ["map"]);
    canvas.setServerRunActive(false);
  });
}

/** The map's own drawing ends: it hands on what it drew, and a drawing that waited behind it reads its rows. */
async function ownDrawingEnds() {
  await act(async () => {
    heldDraws.until = null;
    releaseOwnDrawing();
  });
}

/** The rows the Play handed the map arrive (*release* lets their read answer), and every drawing ends. */
async function playedRowsArrive(release: () => void) {
  await act(async () => {
    release();
    await Promise.all(mockApplies);
  });
}

/**
 * The map draws the loader's rows on its own with a document that computes
 * too, and that drawing is under way past its maps: it drew them, the node
 * holds them, and it waits for the sandbox to keep what it computed.
 */
async function drawingOnItsOwnPastItsMaps() {
  heldDraws.until = null;
  await openTheMap({ code: COMPUTED_MAP, jsInterpreter: { interpretCode: keepInSandbox } });
  await waitFor(() => expect(keepInSandbox).toHaveBeenCalledTimes(1));
  expect(grammarRuns).toHaveLength(1);
  expect(mockEvents).toEqual(["document to the grammar"]);
  expect(mapData().output?.code).toBe("exec");
}

/** The sandbox keeps what the map's own drawing computed: that drawing hands it on, and ends. */
async function sandboxKeepsIt() {
  await act(async () => {
    keeps.splice(0).forEach((keep) => keep());
  });
}

/**
 * The Play is stopped while its document waits in the widgets pass: the node
 * is given back what it showed before, from outside (useServerRun's
 * `showOnNode`), and the run ends.
 */
async function stopsThePlay() {
  await act(async () => {
    handTheMap({ serverOutput: { seq: 2, output: { code: "", content: "" } } });
  });
  expect(mapData().output?.code).toBe("");
  await act(async () => {
    canvas.cancelRun();
  });
}

test("repro: a Play whose drawing waits behind the map's own drawing ends once its own drawing hands on, not on the one under way", async () => {
  const releasePlayedPoints = holdRead("art-played-points");
  await drawingOnItsOwn();
  await playsServerPart(PLAYED_POINTS);
  await playsBrowserPart();
  // The Play's document reached the grammar while the map's own drawing was
  // still under way, and waits behind it.
  expect(grammarRuns).toHaveLength(1);
  expect(mockEvents).toEqual(["document to the grammar", "document to the grammar"]);

  await ownDrawingEnds();
  await playedRowsArrive(releasePlayedPoints);

  // The drawing under way hands nothing on, as the Play no longer wants it:
  // the run's guard stays up until the Play's own drawing hands on.
  expect(mockEvents).toEqual([
    "document to the grammar",
    "document to the grammar",
    handsOn(PLAYED_POINTS),
    "reported ok",
    RUN_ENDS,
    "the map shows success",
  ]);
  expect(grammarRuns).toHaveLength(2);
  expect(reports).toEqual([{ status: "ok" }]);
});

test("repro: a Play whose document is still in the widgets pass when the map's own drawing hands on ends once its own drawing hands on", async () => {
  const releasePlayedPoints = holdRead("art-played-points");
  await drawingOnItsOwn();
  await playsServerPart(PLAYED_POINTS);
  mockWidgetsPass.held = true;
  await playsBrowserPart();
  // The Play's document is in the widgets pass, and the map's own drawing is
  // still under way.
  expect(mockWidgetsPass.waiting).toHaveLength(1);
  expect(mockEvents).toEqual(["document to the grammar"]);

  await ownDrawingEnds();
  mockWidgetsPass.held = false;
  await act(async () => {
    mockWidgetsPass.waiting.splice(0).forEach((pass) => pass());
  });
  await playedRowsArrive(releasePlayedPoints);

  // The map's own drawing ended before the Play's document reached the map:
  // nothing replaced it, so it drew to its end and handed on its rows, which
  // end no run. The run's guard stays up until the Play's own drawing hands on.
  expect(mockEvents).toEqual([
    "document to the grammar",
    handsOn(LOADED),
    "document to the grammar",
    handsOn(PLAYED_POINTS),
    "reported ok",
    RUN_ENDS,
    "the map shows success",
  ]);
  expect(handOns).toEqual([
    { rows: LOADED.path, endsNoRun: true },
    { rows: PLAYED_POINTS.path, endsNoRun: false },
  ]);
  expect(grammarRuns).toHaveLength(2);
  expect(reports).toEqual([{ status: "ok" }]);
});

test("repro: a Play whose own drawing refuses its rows reports that refusal to the run, not the hand-on of the drawing under way", async () => {
  const releasePlayedFrame = holdRead("art-played-frame");
  await drawingOnItsOwn();
  await playsServerPart(PLAYED_FRAME);
  await playsBrowserPart();
  expect(mockEvents).toEqual(["document to the grammar", "document to the grammar"]);

  await ownDrawingEnds();
  await playedRowsArrive(releasePlayedFrame);

  expect(mockEvents).toEqual([
    "document to the grammar",
    "document to the grammar",
    "the map shows an error",
    "reported error",
    RUN_ENDS,
  ]);
  expect(reports).toEqual([{ status: "error", message: expect.stringContaining(PLAYED_REFUSAL) }]);
});

test("guard: a Play with no drawing under way ends on its own drawing's hand-on", async () => {
  const releasePlayedPoints = holdRead("art-played-points");
  await drawingOnItsOwn();
  // The map's own drawing ends before anything is played: no run waits for it.
  await ownDrawingEnds();
  expect(mockEvents).toEqual(["document to the grammar", handsOn(LOADED), "the map shows success"]);

  await playsServerPart(PLAYED_POINTS);
  await playsBrowserPart();
  await playedRowsArrive(releasePlayedPoints);

  expect(mockEvents).toEqual([
    "document to the grammar",
    handsOn(LOADED),
    "the map shows success",
    "document to the grammar",
    handsOn(PLAYED_POINTS),
    "reported ok",
    RUN_ENDS,
    "the map shows success",
  ]);
  expect(reports).toEqual([{ status: "ok" }]);
});

/**
 * The Play's entry in the map's history (step 5.12 of the agent chat plan).
 * Dev 0.17.450 listed each Play that overtook a drawing once, but from the
 * overtaken drawing's hand-on, about 2 s after the Play reached the map
 * (ci-reports/font-and-hand-on-dev-1129, side finding 2), while a Play with
 * no drawing under way is listed from when it reached the map. The entry is
 * the Play's own drawing's, its kinds and its document the Play's; that
 * drawing starts once the one it waited behind has ended, and its run was
 * dated from there.
 *
 * The clock the entries are dated by is the test's: `Date` alone is stopped,
 * at the second each phase sets, and every timer, the microtask queue and the
 * animation frames run as they do on the canvas.
 */
describe("the map's history lists a Play once, from when it reached the map", () => {
  /** Every clock but `Date` stays the page's own. */
  const REAL = [
    "hrtime", "nextTick", "performance", "queueMicrotask", "requestAnimationFrame", "cancelAnimationFrame",
    "requestIdleCallback", "cancelIdleCallback", "setImmediate", "clearImmediate", "setInterval",
    "clearInterval", "setTimeout", "clearTimeout",
  ] as const;
  /** The moment *second* of one minute, as the canvas's clock reads it. */
  const second = (s: number) => new Date(2026, 10, 29, 10, 9, s);
  /** Stop the clock at *s*. */
  const at = (s: number) => jest.setSystemTime(second(s));
  /** A run's time as its entry keeps it. */
  const stamp = (s: number) => formatDate(second(s));
  /** Each entry's start and end, in order. */
  const times = () => history.entries().map((entry) => [entry.startTime, entry.endTime]);

  beforeEach(() => {
    jest.useFakeTimers({ doNotFake: [...REAL] });
    at(0);
  });
  afterEach(() => {
    jest.useRealTimers();
  });

  test("repro: a Play whose drawing waited behind the map's own drawing is listed from when it reached the map", async () => {
    const releasePlayedPoints = holdRead("art-played-points");
    await drawingOnItsOwn();
    at(1);
    await playsServerPart(PLAYED_POINTS);
    await playsBrowserPart();
    at(3);
    await ownDrawingEnds();
    at(5);
    await playedRowsArrive(releasePlayedPoints);

    expect(mockEvents).toContain(RUN_ENDS);
    expect(times()).toEqual([[stamp(1), stamp(5)]]);
  });

  test("repro: a Play whose document was still in the widgets pass when the map's own drawing ended is listed from when it reached the map", async () => {
    const releasePlayedPoints = holdRead("art-played-points");
    await drawingOnItsOwn();
    at(1);
    await playsServerPart(PLAYED_POINTS);
    mockWidgetsPass.held = true;
    await playsBrowserPart();
    at(3);
    await ownDrawingEnds();
    at(4);
    mockWidgetsPass.held = false;
    await act(async () => {
      mockWidgetsPass.waiting.splice(0).forEach((pass) => pass());
    });
    at(5);
    await playedRowsArrive(releasePlayedPoints);

    expect(mockEvents).toContain(RUN_ENDS);
    expect(times()).toEqual([[stamp(1), stamp(5)]]);
  });

  test("the drawing a Play overtook hands nothing on and files no entry, and the Play's entry is its own drawing's", async () => {
    const releasePlayedPoints = holdRead("art-played-points");
    await drawingOnItsOwn();
    at(1);
    await playsServerPart(PLAYED_POINTS);
    await playsBrowserPart();
    at(3);
    await ownDrawingEnds();
    at(5);
    await playedRowsArrive(releasePlayedPoints);

    // One entry: the overtaken drawing handed nothing on, and filed none. It
    // ends when the Play's own drawing ended, after its own hand-on, and
    // holds the kinds the Play handed the map and the document it drew.
    const [entry, ...more] = history.entries();
    expect(more).toEqual([]);
    expect(entry).toMatchObject({
      endTime: stamp(5),
      inputs: mapTypes([PLAYED_POINTS.dataType]),
      outputs: mapTypes([PLAYED_POINTS.dataType]),
      code: MAP,
    });
    expect(mockEvents).not.toContain(handsOn(LOADED));
    expect(mockEvents).toContain(handsOn(PLAYED_POINTS));
  });

  test("guard: a Play with no drawing under way is listed from when it reached the map, after the drawing before it", async () => {
    const releasePlayedPoints = holdRead("art-played-points");
    await drawingOnItsOwn();
    at(1);
    await ownDrawingEnds();
    at(2);
    await playsServerPart(PLAYED_POINTS);
    await playsBrowserPart();
    at(4);
    await playedRowsArrive(releasePlayedPoints);

    expect(times()).toEqual([[stamp(0), stamp(1)], [stamp(2), stamp(4)]]);
  });

  test("repro: a Play the widgets pass refused leaves its moment to no later drawing", async () => {
    // A Play overtakes the map's own drawing, and the widgets pass refuses its
    // document (review of #1666, round 2): the run ends in that error, set on
    // the node from outside, and nothing reaches the grammar.
    await drawingOnItsOwn();
    at(1);
    await playsServerPart(PLAYED_POINTS);
    mockWidgetsPass.refuses = WIDGETS_REFUSAL;
    await playsBrowserPart();
    expect(reports).toEqual([{ status: "error", message: expect.stringContaining(WIDGETS_REFUSAL) }]);
    expect(mockEvents).toContain(RUN_ENDS);
    at(3);
    await ownDrawingEnds();
    // Later, new rows reach the map, and it draws them on its own: no run asked for that drawing.
    mockWidgetsPass.refuses = null;
    at(5);
    await act(async () => {
      handTheMap({ input: REDRAWN });
    });
    await waitFor(() => expect(history.entries()).toHaveLength(1));

    // It is listed from its own start, not from when the refused Play reached the map.
    expect(times()).toEqual([[stamp(5), stamp(5)]]);
    expect(mockEvents).toContain(handsOn(REDRAWN));
  });

  test("repro: a Play whose run ends on any outside output, while its document waits, leaves its moment to no later drawing", async () => {
    // A Play overtakes the map's own drawing while its document waits in the
    // widgets pass. Its run ends there: the node is given back what it showed
    // before, from outside (useServerRun's `showOnNode`, `played.before`), an
    // output that is neither a success nor an error. Its document then finds
    // the node no longer running, and draws nothing (review of #1666, round 3).
    await drawingOnItsOwn();
    at(1);
    await playsServerPart(PLAYED_POINTS);
    mockWidgetsPass.held = true;
    await playsBrowserPart();
    expect(mockWidgetsPass.waiting).toHaveLength(1);
    await act(async () => {
      handTheMap({ serverOutput: { seq: 2, output: { code: "", content: "" } } });
    });
    expect(mapData().output?.code).toBe("");
    await act(async () => {
      canvas.cancelRun();
    });
    at(3);
    await ownDrawingEnds();
    mockWidgetsPass.held = false;
    await act(async () => {
      mockWidgetsPass.waiting.splice(0).forEach((pass) => pass());
    });
    // Later, new rows reach the map, and it draws them on its own: no run asked for that drawing.
    at(5);
    await act(async () => {
      handTheMap({ input: REDRAWN });
    });
    await waitFor(() => expect(history.entries()).toHaveLength(1));

    // It is listed from its own start, not from when the ended Play reached the map.
    expect(times()).toEqual([[stamp(5), stamp(5)]]);
    expect(mockEvents).toContain(handsOn(REDRAWN));
  });
});

test("guard: a drawing that ends during the run's part on the server keeps its outcome, and the Play ends on its own drawing's hand-on", async () => {
  const releasePlayedPoints = holdRead("art-played-points");
  await drawingOnItsOwn();
  await playsServerPart(PLAYED_POINTS);
  // The map's own drawing ends while the run's part on the server goes: the
  // node shows its outcome, which no run waits for.
  await ownDrawingEnds();
  expect(mapData().output?.code).toBe("success");
  expect(mockEvents).toEqual(["document to the grammar", handsOn(LOADED), "the map shows success"]);

  await playsBrowserPart();
  await playedRowsArrive(releasePlayedPoints);

  expect(mockEvents).toEqual([
    "document to the grammar",
    handsOn(LOADED),
    "the map shows success",
    "document to the grammar",
    handsOn(PLAYED_POINTS),
    "reported ok",
    RUN_ENDS,
    "the map shows success",
  ]);
  expect(reports).toEqual([{ status: "ok" }]);
});

/**
 * A Play that reaches the map while it draws on its own, and ends before its
 * document reaches the map: the widgets pass refuses that document, or the
 * Play is stopped while the document waits there. No document replaced the
 * drawing under way, before it drew its maps or once it had: it draws to its
 * end, its maps stay, and it hands on what it drew as rows that end no run,
 * which the node gives the run nothing for. The node keeps what the Play left
 * on it.
 */
describe("a Play that ends before its document reaches the map leaves the drawing under way to draw to its end", () => {
  test("repro: refused by the widgets pass before the drawing under way drew its maps", async () => {
    await drawingOnItsOwn();
    await playsServerPart(PLAYED_POINTS);
    mockWidgetsPass.refuses = WIDGETS_REFUSAL;
    await playsBrowserPart();
    expect(reports).toEqual([{ status: "error", message: expect.stringContaining(WIDGETS_REFUSAL) }]);

    await ownDrawingEnds();

    expect(handOns).toEqual([{ rows: LOADED.path, endsNoRun: true }]);
    expect(mockEvents).toContain(handsOn(LOADED));
    // Its maps stay: its grammar was not let go.
    expect(grammarRuns).toHaveLength(1);
    expect(grammarRuns[0].destroy).not.toHaveBeenCalled();
    expect(document.getElementById(viewElementId("map", "map", 0))).not.toBeNull();
    expect(mapData().output?.code).toBe("error");
    expect(mapData().output?.content).toBe(WIDGETS_REFUSAL);
    expect(reports).toHaveLength(1);
  });

  test("repro: stopped while its document waits in the widgets pass, before the drawing under way drew its maps", async () => {
    await drawingOnItsOwn();
    await playsServerPart(PLAYED_POINTS);
    mockWidgetsPass.held = true;
    await playsBrowserPart();
    expect(mockWidgetsPass.waiting).toHaveLength(1);
    await stopsThePlay();

    await ownDrawingEnds();
    // The document that waited finds the node no longer running, and draws nothing.
    mockWidgetsPass.held = false;
    await act(async () => {
      mockWidgetsPass.waiting.splice(0).forEach((pass) => pass());
    });

    expect(handOns).toEqual([{ rows: LOADED.path, endsNoRun: true }]);
    expect(mockEvents).toContain(handsOn(LOADED));
    expect(grammarRuns).toHaveLength(1);
    expect(grammarRuns[0].destroy).not.toHaveBeenCalled();
    expect(document.getElementById(viewElementId("map", "map", 0))).not.toBeNull();
    expect(mapData().output?.code).toBe("");
    expect(mockEvents.filter((event) => event === "document to the grammar")).toHaveLength(1);
  });

  test("repro: refused by the widgets pass once the drawing under way drew its maps", async () => {
    await drawingOnItsOwnPastItsMaps();
    const drawn = document.getElementById(viewElementId("map", "map", 0));
    expect(drawn).not.toBeNull();
    await playsServerPart(PLAYED_POINTS);
    mockWidgetsPass.refuses = WIDGETS_REFUSAL;
    await playsBrowserPart();
    expect(reports).toEqual([{ status: "error", message: expect.stringContaining(WIDGETS_REFUSAL) }]);

    await sandboxKeepsIt();

    expect(handOns).toEqual([{ rows: KEPT.path, endsNoRun: true }]);
    expect(mockEvents).toContain(handsOn(KEPT));
    expect(grammarRuns).toHaveLength(1);
    expect(grammarRuns[0].destroy).not.toHaveBeenCalled();
    expect(drawn!.isConnected).toBe(true);
    expect(mapData().output?.code).toBe("error");
    expect(mapData().output?.content).toBe(WIDGETS_REFUSAL);
    expect(reports).toHaveLength(1);
  });

  test("repro: stopped while its document waits in the widgets pass, once the drawing under way drew its maps", async () => {
    await drawingOnItsOwnPastItsMaps();
    const drawn = document.getElementById(viewElementId("map", "map", 0));
    expect(drawn).not.toBeNull();
    await playsServerPart(PLAYED_POINTS);
    mockWidgetsPass.held = true;
    await playsBrowserPart();
    expect(mockWidgetsPass.waiting).toHaveLength(1);
    await stopsThePlay();

    await sandboxKeepsIt();
    mockWidgetsPass.held = false;
    await act(async () => {
      mockWidgetsPass.waiting.splice(0).forEach((pass) => pass());
    });

    expect(handOns).toEqual([{ rows: KEPT.path, endsNoRun: true }]);
    expect(mockEvents).toContain(handsOn(KEPT));
    expect(grammarRuns).toHaveLength(1);
    expect(grammarRuns[0].destroy).not.toHaveBeenCalled();
    expect(drawn!.isConnected).toBe(true);
    expect(mapData().output?.code).toBe("");
    expect(mockEvents.filter((event) => event === "document to the grammar")).toHaveLength(1);
  });
});
