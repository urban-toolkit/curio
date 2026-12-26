/**
 * A run that reaches a chart or a map nobody has written while the node is
 * choosing the document it starts with.
 *
 * The node chooses that document from the rows on its input, which takes a
 * read of them (hook/useStarterSpec). Run All on a dataflow just wired hands
 * the node its rows and reaches it at once, so the run used to send what the
 * editor held, an empty document: a chart ended with an error and a map said
 * it was done with nothing drawn. A node opened from a saved dataflow, whose
 * editor is empty text, did not end at all when its rows gave no starter, and
 * the run stood until its watchdog gave it up.
 *
 * The run waits for the starter instead (NodeEditor) and draws it, whichever
 * moment of its landing it comes in. When none comes it runs what the editor
 * holds, so it always ends.
 *
 * The node, its state, its editor (NodeEditor, WidgetsEditor and
 * GrammarEditor) and both behaviors are real here. Vega and the Autark grammar
 * are stand-ins that draw what they are handed, Monaco is a stand-in that says
 * what changes in it, as Monaco does, and the test answers the read of the
 * rows. React runs on its mock scheduler, so a run can come between any two of
 * its steps (`oneStepAtATime`).
 */
import React from "react";
import { act, cleanup, render } from "@testing-library/react";

// React's own test scheduler: work React schedules outside act waits until the
// test runs it.
jest.mock("scheduler", () => require("scheduler/unstable_mock"));

// What useVega calls on the library: a view that draws one mark.
jest.mock("vega", () => {
  const changeset = () => {
    const cs: any = { remove: () => cs, insert: () => cs, modify: () => cs };
    return cs;
  };
  class View {
    logLevel() { return this; }
    renderer() { return this; }
    initialize() { return this; }
    tooltip() { return this; }
    hover() { return this; }
    addEventListener() { return this; }
    width() { return this; }
    height() { return this; }
    resize() { return this; }
    change() { return this; }
    runAsync() { return Promise.resolve(this); }
    scenegraph() {
      return { root: { marktype: "rect", items: [{ datum: { _vgsid_: 1, __row_index__: 0 } }] } };
    }
    getState() { return { signals: {}, data: {} }; }
    addSignalListener() {}
    finalize() {}
  }
  return { changeset, View, parse: (spec: any) => spec, Warn: 2 };
}, { virtual: true });
jest.mock("vega-lite", () => ({ compile: (spec: any) => ({ spec }) }), { virtual: true });
jest.mock("@urban-toolkit/autk-grammar", () => require("../_support/autkNodeMocks").autkGrammarModule, { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => ({ ComputeGpgpu: jest.fn() }), { virtual: true });
jest.mock(
  "@urban-toolkit/autk-db",
  () => ({ AutkDb: class { async init() { throw new Error("no autk-db in this test"); } } }),
  { virtual: true },
);

// Monaco: a model its editor owns, which tells of every change of it, one it is
// handed from outside too.
jest.mock("@monaco-editor/react", () => {
  const React: typeof import("react") = require("react");
  const editors: any[] = [];
  const makeEditor = (initial: string) => {
    let value = initial;
    const model = { getFullModelRange: () => ({}), validatePosition: (position: any) => position };
    const editor: any = {
      getModel: () => model,
      getValue: () => value,
      setValue: (text: string) => editor.__type(text),
      getPosition: (): any => null,
      executeEdits: (_source: string, edits: any[]) => {
        editor.__type(edits[0].text);
        return true;
      },
      pushUndoStop: () => undefined,
      __type(text: string) {
        value = text;
        editor.props?.onChange?.(text, {});
      },
    };
    return editor;
  };
  const Editor = (props: any) => {
    const held = React.useRef<any>(null);
    if (!held.current) {
      held.current = makeEditor(props.defaultValue ?? "");
      editors.push(held.current);
    }
    held.current.props = props;
    React.useEffect(() => {
      props.onMount?.(held.current, { languages: { json: { jsonDefaults: { setDiagnosticsOptions: () => undefined } } } });
    }, []);
    return null;
  };
  return { __esModule: true, default: Editor, __editors: editors };
});

// The reads of the rows for a starter, each answered by the test; a run reads
// its rows at once.
const mockReads: Array<{ answer: (rows: unknown) => void; fail: () => void }> = [];
jest.mock("../../services/api", () => ({
  ...require("../_support/autkNodeMocks").apiModule,
  fetchPreviewData: () => new Promise((resolve, reject) => {
    mockReads.push({ answer: resolve, fail: () => reject(new Error("the rows are gone")) });
  }),
}));

// The flow around the node, set per test and read on every render.
let mockFlow: Record<string, unknown> = {};
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow }));
jest.mock("../../providers/ProvenanceProvider", () => ({ useProvenanceContext: () => ({ nodeExecProv: () => undefined }) }));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: () => undefined }) }));
jest.mock("../../providers/StarterProvider", () => ({ useStarterContext: () => ({ editUserStarter: () => undefined }) }));
jest.mock("../../providers/UserProvider", () => ({ useUserContext: () => ({ user: null }) }));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({
    connected: false,
    participantId: null,
    role: null,
    users: [],
    lockedNodes: {},
    activity: [],
    lockNode: () => undefined,
    unlockNode: () => undefined,
    onRemote: () => () => undefined,
  }),
}));
jest.mock("../../JavaScriptInterpreter", () => ({ JavaScriptInterpreter: class {} }));
jest.mock("reactflow", () => ({
  Handle: () => null,
  Position: { Left: "left", Right: "right", Top: "top", Bottom: "bottom" },
  useEdges: () => [],
  useUpdateNodeInternals: () => () => undefined,
}));
jest.mock("../../components/styles", () => ({
  NodeContainer: ({ children }: any) => <div>{children}</div>,
}));
jest.mock("../../components/DescriptionModal", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/OutputIcon", () => ({ OutputIcon: () => null }));
jest.mock("../../components/edges/InputIcon", () => ({ InputIcon: () => null }));
jest.mock("../../components/UnresolvedNode", () => ({ UnresolvedNode: () => null }));
jest.mock("../../components/agents/attach/NodeAgentBadges", () => ({ NodeAgentBadges: () => null }));
jest.mock("../../components/nodes/NodeOutcomeStrip", () => ({ NodeOutcomeStrip: () => null }));
jest.mock("../../registry/registryReadiness", () => ({
  isRegistryReady: () => true,
  subscribeToRegistryReady: () => () => undefined,
}));
/** Each document the node's editor handed its behavior to draw, in order, and the drawing of each. */
const mockHanded: string[] = [];
const mockDrawings: Array<Promise<void>> = [];
jest.mock("../../registry/nodeRegistry", () => {
  // The two nodes, each with the behavior the canvas registers for it
  // (registry/builtinBehaviors): the same hook on every render.
  const node = (id: string, useBehavior: (data: any, nodeState: any) => any) => ({
    id,
    hasCode: false,
    hasGrammar: true,
    hasWidgets: true,
    adapter: {
      handles: [],
      editor: {},
      container: {},
      useNodeBehavior: (data: any, nodeState: any) => {
        const result = useBehavior(data, nodeState);
        return {
          ...result,
          applyGrammar: (text: string, redraw: unknown) => {
            mockHanded.push(text);
            const drawing = result.applyGrammar(text, redraw);
            mockDrawings.push(drawing);
            return drawing;
          },
        };
      },
    },
  });
  const nodes = [
    node("curio.builtin/vis-vega", (data, nodeState) =>
      require("../../adapters/node/vegaBehavior").useVegaBehavior(data, nodeState)),
    node("curio.builtin/autk-grammar", (data, nodeState) =>
      require("../../adapters/node/autkViewBehavior").useAutkViewBehavior(data, nodeState)),
  ];
  const byType = (type: string) => nodes.find(({ id }) => id === type);
  return {
    getNodeDescriptor: byType,
    tryGetNodeDescriptor: byType,
    subscribeToRegistry: () => () => undefined,
  };
});

import UniversalNode from "../../components/UniversalNode";
import { loadEditor } from "../../components/editing/Editor";
import { inputsByPath, ONE_ROW, resetAutkNodeMocks } from "../_support/autkNodeMocks";
import { stubWebGpu, unstubWebGpu } from "../_support/autkNode";

// The editor loads on demand (components/editing/Editor): here, before the first case.
beforeAll(loadEditor);

type MockScheduler = {
  unstable_flushUntilNextPaint: () => void;
  unstable_flushAllWithoutAsserting: () => boolean;
  unstable_getFirstCallbackNode: () => unknown;
};
const Scheduler = jest.requireMock("scheduler") as MockScheduler;
const editors = (): any[] => (jest.requireMock("@monaco-editor/react") as { __editors: any[] }).__editors;

const NODE = "drawn";
const ROWS = "art-rows";
/** The words a chart with no spec ends its run with. */
const NO_SPEC = "No spec yet: Write a spec, or connect an input to generate one.";
/** Rows from which no ladder chooses a starter. */
const NO_COLUMNS = { dataType: "dataframe", data: {}, schema: {} };

type Kind = {
  type: string;
  rows: { dataType: string; data: unknown; schema?: unknown };
  /** The starter chosen from those rows. */
  starter: unknown;
  /** A document of somebody's, and one with a reference that names nothing. */
  written: string;
  unresolved: string;
  /** How a run of the empty document ends for this kind. */
  empty: Record<string, unknown>;
};
const CHART: Kind = {
  type: "curio.builtin/vis-vega",
  rows: { dataType: "dataframe", data: { zone: ["north", "south"], pop: [1, 2] }, schema: { zone: "str", pop: "int64" } },
  starter: expect.objectContaining({ mark: "bar" }),
  written: '{"mark": "line"}',
  unresolved: '{"mark": "[!! nobody !!]"}',
  empty: { code: "error", content: NO_SPEC },
};
const MAP: Kind = {
  type: "curio.builtin/autk-grammar",
  rows: { dataType: "geodataframe", data: ONE_ROW },
  starter: expect.objectContaining({
    map: expect.objectContaining({ layerRefs: [expect.objectContaining({ dataRef: "input_0" })] }),
  }),
  written: '{"map": {"layerRefs": [{"dataRef": "input_0", "title": "Mine"}]}}',
  unresolved: '{"map": {"layerRefs": [{"dataRef": "input_0", "title": "[!! nobody !!]"}]}}',
  // It hands its input on, or says that nothing reached it.
  empty: {},
};

/** What a node nobody has written holds. */
const HELD: Array<[string, Record<string, unknown>]> = [
  ["just dropped", {}],
  ["opened from a saved dataflow", { code: "", defaultCode: "" }],
];

/** The documents the behavior was handed to draw. */
const handed = () => mockHanded.map((text) => JSON.parse(text));
const mockSignal = jest.fn();
/** How the run was told that the node ended, each time it was. */
const ends = () => mockSignal.mock.calls.filter(([nodeId]) => nodeId === NODE).map(([, outcome]) => outcome);
/** The node's data, as the canvas last handed it. */
let held: any;
let hand: (changes: Record<string, unknown>) => void = () => undefined;
const outcome = () => held.output;

/** The canvas around the node, its data set from outside as the flow sets it. */
function Canvas({ initial }: { initial: Record<string, unknown> }) {
  const [data, setData] = React.useState(initial);
  held = data;
  hand = (changes) => setData((last) => ({ ...last, ...changes }));
  return <UniversalNode data={data} isConnectable />;
}

const nextTask = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

/** Do *what* and let everything that follows from it run, each drawing to its end. */
async function settle(what: () => void = () => undefined) {
  await act(async () => what());
  // A map draws once the page has drawn two frames, which takes longer than the rounds here.
  for (let awaited = -1; awaited !== mockDrawings.length;) {
    awaited = mockDrawings.length;
    await act(async () => {
      await Promise.all(mockDrawings);
    });
    for (let round = 0; round < 8; round++) await act(async () => nextTask());
  }
}

/** The id suffix of the tab pane the node shows, e.g. "grammar" or "output". */
function shownTab(): string | undefined {
  return document.querySelector(".tab-pane.active")?.id.match(/tabpane-(.+)$/)?.[1];
}

/** A node of *kind* on the canvas, wired to a node that has not run. */
async function open(kind: Kind, content: Record<string, unknown>) {
  inputsByPath.current = { [ROWS]: kind.rows };
  await settle(() => {
    render(
      <Canvas
        initial={{
          nodeId: NODE,
          nodeType: kind.type,
          input: "",
          triggerExec: 0,
          outputCallback: () => undefined,
          interactionsCallback: () => undefined,
          propagationCallback: () => undefined,
          ...content,
        }}
      />,
    );
  });
}

const rowsOf = (kind: Kind) => ({ path: ROWS, dataType: kind.rows.dataType });

/** The run reaches the node, with *changes*, as useRunAll triggers it. */
function runComes(changes: Record<string, unknown> = {}) {
  mockFlow = { ...mockFlow, isRunActive: true };
  hand({ ...changes, triggerExec: 1 });
}

/** The run is over: what landed while it went is drawn now, unless it was. */
async function runIsOver() {
  mockFlow = { ...mockFlow, isRunActive: false };
  await settle(() => hand({}));
}

/**
 * Do *what* outside act, then run what React scheduled one step at a time, a
 * commit or its effects, with *before* called ahead of each, as a browser runs
 * other work between React's tasks. Returns how many steps it took.
 */
async function oneStepAtATime(what: () => void, before: (step: number) => void = () => undefined): Promise<number> {
  const env = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
  const actEnvironment = env.IS_REACT_ACT_ENVIRONMENT;
  env.IS_REACT_ACT_ENVIRONMENT = false;
  let steps = 0;
  try {
    what();
    for (let idle = 0; idle < 20;) {
      await nextTask();
      if (Scheduler.unstable_getFirstCallbackNode() === null) {
        idle += 1;
        continue;
      }
      if (steps > 300) throw new Error("the page was still busy after 300 steps");
      idle = 0;
      before(steps);
      Scheduler.unstable_flushUntilNextPaint();
      steps += 1;
    }
    return steps;
  } finally {
    Scheduler.unstable_flushAllWithoutAsserting();
    env.IS_REACT_ACT_ENVIRONMENT = actEnvironment;
  }
}

beforeAll(() => {
  (globalThis as any).ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});

beforeEach(() => {
  resetAutkNodeMocks();
  stubWebGpu();
  startAgain();
});

afterEach(() => unstubWebGpu());

/** Forget what the last node did. */
function startAgain() {
  mockReads.length = 0;
  mockHanded.length = 0;
  mockDrawings.length = 0;
  mockSignal.mockClear();
  mockFlow = {
    nodes: [
      { id: "maker", type: "__curioUniversalNode", data: { nodeId: "maker", nodeType: "curio.builtin/python-computation" } },
    ],
    edges: [{ id: "maker->drawn", source: "maker", target: NODE, sourceHandle: "out", targetHandle: "in" }],
    scenarios: [],
    nodeExecStatus: {},
    dashboardOn: false,
    dashboardStopped: null,
    isRunActive: false,
    serverRunActive: false,
    workflowNameRef: { current: "wf" },
    signalNodeExecDone: mockSignal,
    playNodesUpTo: () => undefined,
    markDirty: () => undefined,
    markNodeStale: () => undefined,
    markNodeErrored: () => undefined,
    requestAutoRun: () => undefined,
    clearSelectionTagsOf: () => undefined,
  };
}

describe.each([["chart", CHART], ["map", MAP]])("a %s nobody has written", (_name, kind) => {
  describe.each(HELD)("%s, reached by a run as its rows land", (_how, content) => {
    beforeEach(() => open(kind, content));

    test("waits for its starter, on its output, and draws it once", async () => {
      await settle(() => runComes({ input: rowsOf(kind) }));
      expect(outcome().code).toBe("exec");
      expect({ handed: handed(), ends: ends(), tab: shownTab() }).toEqual({ handed: [], ends: [], tab: "output" });

      await settle(() => mockReads[0].answer(kind.rows));
      expect({ handed: handed(), ends: ends(), tab: shownTab() })
        .toEqual({ handed: [kind.starter], ends: [{ failed: false }], tab: "output" });

      await runIsOver();
      expect(mockHanded).toHaveLength(1);
    });

    // With no starter to come the run runs the empty document, once.
    test.each<[string, () => Promise<void>]>([
      ["its rows give no starter", async () => {
        await settle(() => runComes({ input: rowsOf(kind) }));
        await settle(() => mockReads[0].answer(NO_COLUMNS));
      }],
      ["its rows cannot be read", async () => {
        await settle(() => runComes({ input: rowsOf(kind) }));
        await settle(() => mockReads[0].fail());
      }],
      ["its rows go", async () => {
        await settle(() => runComes({ input: rowsOf(kind) }));
        await settle(() => hand({ input: "" }));
      }],
      ["it has no rows", () => settle(() => runComes())],
    ])("ends when %s", async (_why, happens) => {
      await happens();

      expect(mockHanded).toEqual(["{}"]);
      expect(ends()).toHaveLength(1);
      expect(outcome()).toMatchObject(kind.empty);
    });

    test("runs the document somebody writes into it meanwhile, once", async () => {
      await settle(() => runComes({ input: rowsOf(kind) }));
      await settle(() => hand({ defaultCode: kind.written }));
      await settle(() => mockReads[0].answer(kind.rows));

      expect(mockHanded).toEqual([kind.written]);
      expect(ends()).toEqual([{ failed: false }]);
    });

    test("ends, saying so, when a reference of that document names nothing", async () => {
      await settle(() => runComes({ input: rowsOf(kind) }));
      await settle(() => hand({ defaultCode: kind.unresolved }));

      expect(mockHanded).toEqual([]);
      expect(ends()).toEqual([{ failed: true }]);
      expect(outcome().content).toContain("nobody");
    });

    test("runs what somebody types into it meanwhile", async () => {
      await settle(() => runComes({ input: rowsOf(kind) }));
      await settle(() => editors()[editors().length - 1].__type(kind.written));
      await settle(() => mockReads[0].answer(kind.rows));

      expect(mockHanded).toEqual([kind.written]);
      expect(ends()).toEqual([{ failed: false }]);
    });

    test("draws nothing once the run was stopped", async () => {
      const stopped = { code: "error", content: "Stopped" };
      await settle(() => runComes({ input: rowsOf(kind) }));
      await settle(() => hand({ serverOutput: { seq: 1, output: stopped } }));
      await settle(() => mockReads[0].answer(kind.rows));
      await runIsOver();

      expect(mockHanded).toEqual([]);
      expect(outcome()).toEqual(stopped);
    });
  });

  test("draws its starter once, whichever step of its landing the run comes in", async () => {
    const landsWith = async (runAt: number) => {
      await open(kind, {});
      await settle(() => hand({ input: rowsOf(kind) }));
      const steps = await oneStepAtATime(
        () => mockReads[0].answer(kind.rows),
        (step) => {
          if (step === runAt) runComes();
        },
      );
      await settle();
      const drawn = { runAt, handed: handed(), ends: ends(), tab: shownTab() };
      cleanup();
      startAgain();
      return { steps, drawn };
    };
    // It lands with no run, and stays on its editor.
    const alone = await landsWith(-1);
    expect(alone.drawn).toEqual({ runAt: -1, handed: [], ends: [], tab: "grammar" });
    expect(alone.steps).toBeGreaterThan(3);

    const seen = [];
    for (let runAt = 0; runAt < alone.steps; runAt++) seen.push((await landsWith(runAt)).drawn);

    expect(seen).toEqual(seen.map(({ runAt }) => ({
      runAt,
      handed: [kind.starter],
      ends: [{ failed: false }],
      tab: "output",
    })));
  });
});
