/**
 * A Play's run of an Autark map ends on the drawing that Play asked for, and
 * what the run reports for the map, which the server keeps as the run's step,
 * is that drawing's outcome.
 *
 * Running a loader hands the map its rows, and once that run ends the map
 * draws them on its own (UniversalNode's drawing from an input that lands,
 * with no Play). A Play of the map is a second run. Its browser part can reach
 * the map while that drawing is still under way:
 *
 *  - The Play's document reaches the grammar while the drawing is under way,
 *    and waits behind it (autkGrammarBehavior's `drawGrammar`). The drawing
 *    under way used to end the run with its own outcome, which the run
 *    reported, and the Play's drawing then ran after the run had ended.
 *  - Or the drawing under way ends while the Play's document is still in the
 *    editor's widgets pass. Its outcome used to end the run, and the node no
 *    longer showed it ran, so the editor never handed the Play's document to
 *    the grammar: the rows the Play handed the map were never drawn.
 *
 * The drawing under way gives the node nothing: no outcome, no error mark for
 * the nodes it feeds, no entry among its runs. Nor does one under way when a
 * run does not run the map because a node feeding it failed: the map keeps
 * saying why. A drawing that ends before the Play's browser part reaches the
 * map keeps its outcome, as #1658's held e2e case reads it, and so does one
 * when the run's trigger sends the map no document.
 *
 * The node is UniversalNode with the Autark node's behavior as the canvas
 * registers it (registry/builtinBehaviors: autkViewBehavior, around
 * autkGrammarBehavior) and its own state (hook/useNodeState), drawing with the
 * stand-in grammar of _support/autkNodeMocks, which holds the map's own
 * drawing under way, and filing its runs with the provenance provider. The
 * rows a run hands the map are read from the server, which takes a while: a
 * read is held until the test lets it answer. The editor stands in for
 * NodeEditor's part in a play: the document a send hands it reaches the
 * grammar a commit later, through the widgets pass, and GrammarEditor hands it
 * to the grammar while the node shows it runs. A test can hold that pass, or
 * take the editor's play entry point away. The run is the map's level of a
 * run as usePlayAll holds it: the first signal that the map is done ends it,
 * with what the node shows then, which is what useServerRun reports to the
 * server.
 */
import React from "react";
import { act, render, waitFor } from "@testing-library/react";

/**
 * What happens, in order: each document the editor hands the grammar, and
 * each outcome the node shows, with whether it ended the run.
 */
const mockEvents: string[] = [];
/** The map's level of the run: the map while the run waits for it, and how the run ended. */
const mockRun: { pending: Set<string>; ended: null | { failed: boolean; shown: string } } = {
  pending: new Set(),
  ended: null,
};
/** The map's data as the canvas last handed it. */
const mockNode: { data: any } = { data: null };
let mockIsRunActive = false;
let mockServerRunActive = false;
/** NodeEditor's widgets pass, which a test can hold: the sends it holds wait. */
const mockWidgetsPass: { held: boolean; waiting: Array<() => void> } = { held: false, waiting: [] };
/** The stand-in editor's play entry point, which a test can take away, as an editor that goes does. */
const mockEditorEntry: { unregister: () => void } = { unregister: () => {} };
/** What each document the editor handed the grammar returned, in order. */
const mockApplies: Array<Promise<void>> = [];
/** The reads of rows a test holds, by artifact, each until the test lets it answer; and each read asked for. */
const mockHeldReads = new Map<string, Promise<void>>();
const mockReadsAsked: string[] = [];
const mockMarkNodeErrored = jest.fn();
/** What the canvas does with the selection tags on a node a run drew (autkViewBehavior). */
const mockClearSelectionTagsOf = jest.fn();
/** The flow's edges and run states, the same objects on every read, as the canvas keeps them. */
const mockEdges = [{ id: "loader-map", source: "loader", target: "map" }];
const mockExecStatus = { loader: "executed" };
const mockWorkflowName = { current: "Map play" };

/** usePlayAll's signal: the one that completes the map ends its level, and a later one is ignored. */
const mockSignalNodeExecDone = jest.fn((nodeId: string, outcome?: { failed?: boolean }) => {
  const failed = !!outcome?.failed;
  const what = failed ? "error" : "success";
  if (mockRun.pending.delete(nodeId)) {
    // What useServerRun reports for the map: its outcome, with what it shows.
    mockRun.ended = { failed, shown: String(mockNode.data?.output?.content ?? "") };
    mockEvents.push(`${what}, which ends the run`);
  } else {
    mockEvents.push(mockRun.ended ? `${what}, after the run ended` : what);
  }
});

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
        setSendCodeCallback((code: string) => {
          const pass = () => setSent((last: any) => ({ code, sends: (last?.sends ?? 0) + 1 }));
          if (mockWidgetsPass.held) mockWidgetsPass.waiting.push(pass);
          else pass();
        });
        mockEditorEntry.unregister = () => setSendCodeCallback(undefined);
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
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    signalNodeExecDone: mockSignalNodeExecDone,
    isRunActive: mockIsRunActive,
    serverRunActive: mockServerRunActive,
    dashboardOn: false,
    dashboardStopped: null,
    edges: mockEdges,
    nodes: [],
    nodeExecStatus: mockExecStatus,
    markNodeErrored: mockMarkNodeErrored,
    clearSelectionTagsOf: mockClearSelectionTagsOf,
    workflowNameRef: mockWorkflowName,
    scenarios: [],
  }),
}));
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
      mockReadsAsked.push(path);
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
import ProvenanceProvider, { useProvenanceContext } from "../../providers/ProvenanceProvider";
import { mapTypes } from "../../utils/formatters";
import { grammarRuns, heldDraws, inputsByPath, ONE_ROW, resetAutkNodeMocks } from "../_support/autkNodeMocks";
import { stubWebGpu, unstubWebGpu } from "../_support/autkNode";

/** The map's document: its input's one layer. */
const MAP = JSON.stringify({ map: { layerRefs: [{ dataRef: "input_0" }] } });
/** The rows the loader's run handed the map: a point it draws. */
const LOADED = { path: "art-loaded", dataType: "geodataframe" };
/** The rows the Play's run hands it: a frame with no geometry column, which it refuses. */
const PLAYED = { path: "art-played", dataType: "dataframe" };
/** The words of that refusal. */
const PLAYED_REFUSAL = "input_0 has no geometry column";
/** Rows a run handed the map before the Play that it refuses, and rows the Play's run hands it that it draws. */
const LOADED_FRAME = { path: "art-loaded-frame", dataType: "dataframe" };
const PLAYED_POINTS = { path: "art-played-points", dataType: "geodataframe" };
/** Why a run does not run the map: a node feeding it failed. */
const SKIPPED = "The loader failed, so this node did not run.";

/** What the whole run looks like when it ends on the drawing the Play asked for. */
const ENDS_ON_THE_PLAYS_DRAWING = [
  // The map draws the loader's rows on its own.
  "document to the grammar",
  // The Play's document reaches the grammar.
  "document to the grammar",
  // Its drawing refuses the rows the Play handed the map, which ends the run.
  "error, which ends the run",
];

/** The provenance provider the node files its runs with. */
const provenance: { current: ReturnType<typeof useProvenanceContext> | null } = { current: null };
function ProvenanceProbe() {
  provenance.current = useProvenanceContext();
  return null;
}
/** The map's runs, as the provenance drawer lists them. */
const runsOfTheMap = () => provenance.current?.getAllNodeProvenance()["map"] ?? [];

let releaseOwnDrawing: () => void = () => {};
let releasePlayedRead: () => void = () => {};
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
    "art-played": { dataType: "dataframe", data: { zone: ["n", "s"], pop: [1, 2] } },
    "art-loaded-frame": { dataType: "dataframe", data: { zone: ["n", "s"], pop: [1, 2] } },
    "art-played-points": { dataType: "geodataframe", data: ONE_ROW },
  };
  mockEvents.length = 0;
  mockApplies.length = 0;
  mockReadsAsked.length = 0;
  mockHeldReads.clear();
  releasesOfReads = [];
  mockRun.pending = new Set();
  mockRun.ended = null;
  mockNode.data = null;
  mockIsRunActive = false;
  mockServerRunActive = false;
  mockWidgetsPass.held = false;
  mockWidgetsPass.waiting = [];
  mockEditorEntry.unregister = () => {};
  provenance.current = null;
  mockSignalNodeExecDone.mockClear();
  mockMarkNodeErrored.mockClear();
  stubWebGpu();
  // The map's own drawing is held in the grammar's run until a test lets it end.
  heldDraws.until = new Promise<void>((resolve) => {
    releaseOwnDrawing = resolve;
  });
  releasePlayedRead = holdRead("art-played");
});

afterEach(() => {
  releaseOwnDrawing();
  releasesOfReads.forEach((release) => release());
  unstubWebGpu();
});

/** The canvas around the map: the node, filing its runs with the provenance provider. */
function canvas(data: any) {
  return (
    <ProvenanceProvider>
      <ProvenanceProbe />
      <UniversalNode data={data} isConnectable />
    </ProvenanceProvider>
  );
}

/** The map as the canvas holds it, fed *input*, the loader's rows, which it has not drawn yet. */
async function openTheMap(input: unknown = LOADED) {
  mockNode.data = {
    nodeId: "map",
    nodeType: "curio.builtin/autk-grammar",
    code: MAP,
    defaultCode: MAP,
    input,
    triggerExec: 0,
    outputCallback: jest.fn(),
    interactionsCallback: jest.fn(),
  };
  let view!: ReturnType<typeof render>;
  await act(async () => {
    view = render(canvas(mockNode.data));
  });
  return view;
}

/** The map handed new data, as the canvas hands a node a copy of its data with *changes*. */
async function hand(view: ReturnType<typeof render>, changes: Record<string, unknown>) {
  mockNode.data = { ...mockNode.data, ...changes };
  await act(async () => {
    view.rerender(canvas(mockNode.data));
  });
}

/**
 * The map draws the loader's rows on its own, and that drawing is under way:
 * the grammar runs it, and the node shows it runs.
 */
async function drawingOnItsOwn() {
  const view = await openTheMap();
  await waitFor(() => expect(grammarRuns).toHaveLength(1));
  expect(mockEvents).toEqual(["document to the grammar"]);
  expect(mockNode.data.output?.code).toBe("exec");
  return view;
}

/** The Play is clicked: the map shows it runs, and the run's part on the server hands it *input*, new rows. */
async function playsServerPart(view: ReturnType<typeof render>, input: unknown = PLAYED) {
  mockServerRunActive = true;
  await hand(view, { serverOutput: { seq: 1, output: { code: "exec", content: "" } }, input });
}

/** The run's part on the server ends, and its browser part reaches the map, as usePlayAll triggers it. */
async function playsBrowserPart(view: ReturnType<typeof render>) {
  mockServerRunActive = false;
  mockIsRunActive = true;
  mockRun.pending = new Set(["map"]);
  await hand(view, { triggerExec: 1 });
}

/** The map's own drawing ends: the node takes its outcome, and a drawing that waited behind it reads its rows. */
async function ownDrawingEnds() {
  await act(async () => {
    heldDraws.until = null;
    releaseOwnDrawing();
  });
}

/** The rows the Play handed the map arrive, and every drawing ends. */
async function playedRowsArrive() {
  await act(async () => {
    releasePlayedRead();
    await Promise.all(mockApplies);
  });
}

test("repro: a Play whose document waits behind the map's own drawing ends on its own drawing, which the run reports", async () => {
  const view = await drawingOnItsOwn();
  await playsServerPart(view);
  await playsBrowserPart(view);
  // The Play's document reached the grammar while the map's own drawing was
  // still under way, and nothing had ended.
  expect(grammarRuns).toHaveLength(1);
  expect(mockEvents).toEqual(["document to the grammar", "document to the grammar"]);

  await ownDrawingEnds();
  await playedRowsArrive();

  expect(mockEvents).toEqual(ENDS_ON_THE_PLAYS_DRAWING);
  expect(mockRun.ended).toEqual({ failed: true, shown: expect.stringContaining(PLAYED_REFUSAL) });
});

test("repro: a Play whose document is still in the widgets pass when the map's own drawing ends still draws, and ends on that drawing", async () => {
  const view = await drawingOnItsOwn();
  await playsServerPart(view);
  mockWidgetsPass.held = true;
  await playsBrowserPart(view);
  // The Play's document is in the widgets pass, and the map's own drawing is
  // still under way.
  expect(mockWidgetsPass.waiting).toHaveLength(1);
  expect(grammarRuns).toHaveLength(1);
  expect(mockEvents).toEqual(["document to the grammar"]);

  await ownDrawingEnds();
  mockWidgetsPass.held = false;
  await act(async () => {
    mockWidgetsPass.waiting.splice(0).forEach((pass) => pass());
  });
  await playedRowsArrive();

  expect(mockEvents).toEqual(ENDS_ON_THE_PLAYS_DRAWING);
  expect(mockRun.ended).toEqual({ failed: true, shown: expect.stringContaining(PLAYED_REFUSAL) });
});

test("repro: a map whose own drawing refuses while its Play comes ends the run on the Play's drawing, with no error mark and no failed run listed", async () => {
  // The map's own drawing waits for its rows here, not in the grammar's run.
  heldDraws.until = null;
  const releaseLoadedFrame = holdRead("art-loaded-frame");
  const releasePlayedPoints = holdRead("art-played-points");
  const view = await openTheMap(LOADED_FRAME);
  await waitFor(() => expect(mockReadsAsked).toContain("art-loaded-frame"));
  expect(mockEvents).toEqual(["document to the grammar"]);
  expect(mockNode.data.output?.code).toBe("exec");
  await playsServerPart(view, PLAYED_POINTS);
  await playsBrowserPart(view);
  expect(mockEvents).toEqual(["document to the grammar", "document to the grammar"]);

  // The map's own drawing reads its rows, a frame with no geometry column,
  // and refuses them.
  await act(async () => {
    releaseLoadedFrame();
  });
  // The Play's drawing reads the rows its run handed the map, and draws them.
  await act(async () => {
    releasePlayedPoints();
    await Promise.all(mockApplies);
  });

  expect(mockEvents).toEqual([
    "document to the grammar",
    "document to the grammar",
    "success, which ends the run",
  ]);
  expect(mockRun.ended?.failed).toBe(false);
  // Nothing tells the nodes the map feeds that it failed, and its runs list
  // the Play's drawing alone, which returned what it drew.
  expect(mockMarkNodeErrored).not.toHaveBeenCalled();
  expect(runsOfTheMap().map((run) => run.outputs)).toEqual([mapTypes(["geodataframe"])]);
});

test("repro: a run that does not run the map, as a node feeding it failed, still says why once the map's own drawing ends", async () => {
  const view = await drawingOnItsOwn();
  // The run stops above the map (usePlayAll's triggerLevel), and the map
  // shows why (UniversalNode).
  mockIsRunActive = true;
  await hand(view, { skipExec: 1, skipReason: SKIPPED });
  expect(mockNode.data.output).toEqual({ code: "error", content: SKIPPED });

  await ownDrawingEnds();
  await act(async () => {
    await Promise.all(mockApplies);
  });

  expect(mockNode.data.output).toEqual({ code: "error", content: SKIPPED });
  expect(mockEvents).toEqual(["document to the grammar", "error"]);
});

test("guard: a drawing that ends before the Play's browser part reaches the map keeps its outcome, and the Play's drawing ends the run", async () => {
  const view = await drawingOnItsOwn();
  await playsServerPart(view);

  // The map's own drawing ends while the run's part on the server goes: the
  // node shows its outcome, which no run waits for.
  await ownDrawingEnds();
  expect(mockNode.data.output?.code).toBe("success");
  expect(mockEvents).toEqual(["document to the grammar", "success"]);

  await playsBrowserPart(view);
  await playedRowsArrive();

  expect(mockEvents).toEqual([
    "document to the grammar",
    "success",
    "document to the grammar",
    "error, which ends the run",
  ]);
  expect(mockRun.ended).toEqual({ failed: true, shown: expect.stringContaining(PLAYED_REFUSAL) });
});

test("guard: a run's trigger that sends the map no document takes no drawing's outcome away", async () => {
  const view = await drawingOnItsOwn();
  // The editor's play entry point is gone, as when the node's boundary
  // replaced an editor that threw: the run's trigger sends nothing, and the
  // run counts the map done at once (UniversalNode).
  await act(async () => {
    mockEditorEntry.unregister();
  });
  await playsBrowserPart(view);
  expect(mockEvents).toEqual(["document to the grammar", "success, which ends the run"]);
  // Later, the map shows it runs again, as a step of a run on the server can.
  await hand(view, { serverOutput: { seq: 1, output: { code: "exec", content: "" } } });

  await ownDrawingEnds();
  await act(async () => {
    await Promise.all(mockApplies);
  });

  // No drawing of the run's comes, so the drawing under way gives the node its outcome.
  expect(mockNode.data.output?.code).toBe("success");
  expect(mockEvents).toEqual([
    "document to the grammar",
    "success, which ends the run",
    "success, after the run ended",
  ]);
});
