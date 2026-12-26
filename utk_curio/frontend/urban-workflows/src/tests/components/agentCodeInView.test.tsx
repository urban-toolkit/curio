/**
 * A node shows what an agent writes into it while the agent writes it, in
 * every tab: its code or spec, or its Widgets tab for a widget's value, with
 * the changed lines or widgets marked for a moment as they land. A setting
 * turns no tab. When the agent is done, the node shows the tab it had, its
 * Widgets tab when it opens on its controls; a tab a person picked before, or
 * while the agent wrote, stays. The notebook view's cells turn the same way.
 * The node's lock chip shows the agent's glyph in its tint, and says on hover
 * who is editing and who asked; a person's holds the initials of their chip in
 * the dock, and a tab of the shared guest account's names it by its number. An
 * agent selecting in a view holds no lock, and the same chip says it is
 * selecting, in every tab; one pinning a node holds it and says it is pinning.
 * Each of the agent's messages shows as the page handles it:
 * the chip shows while the node shows the agent's code even when a busy page
 * handles the agent's lock, its states and its unlock back to back.
 *
 * The room is the real CollaborationProvider on a fake socket, as
 * collabRoles.test.tsx has it, and the agent reaches this tab as the server
 * sends it (step 14.2):
 * - its awareness state, on the doc's `yjs` messages: its `user` names it
 *   (`agent`), `editing` is the node it is writing and `writes` what it writes
 *   there, whether it holds the node's lock or writes under its asker's;
 * - its lock, the room's soft lock named after it, with `agent` and `writes`,
 *   by `node_locked` and `node_unlocked`.
 *
 * Each node is UniversalNode with its real NodeEditor. The lines are marked
 * where y-monaco takes a change into the editor (`useYMonacoBinding`), with
 * y-monaco stubbed as in yMonacoUndoPerEditor.test.tsx.
 *
 * A canvas no doc binds (a hosted guest's example) has no awareness: there a
 * run's `change` events say what the agent wrote, as its state in the room
 * said it (`writing`), and reach the node through the same bridge every run's
 * stream calls (`bridgeLandedChangeEvent`).
 */
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as Y from "yjs";
import * as encoding from "lib0/encoding";
import * as awarenessProtocol from "y-protocols/awareness";

// vega ships ESM Jest's default transform skips; nothing here draws a chart.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

const mockIo = jest.fn();
jest.mock("socket.io-client", () => ({
  io: (...args: unknown[]) => mockIo(...args),
}));
jest.mock("../../utils/backendUrl", () => ({
  backendUrl: () => "http://localhost:5002",
}));
jest.mock("../../utils/authApi", () => {
  const actual = jest.requireActual("../../utils/authApi");
  return {
    ...actual,
    getToken: () => "tok",
    authApi: { ...actual.authApi, getPublicConfig: () => Promise.resolve({ collab_namespace: "/collab" }) },
  };
});
jest.mock("../../registry/projectPackagesStore", () => ({
  ...jest.requireActual("../../registry/projectPackagesStore"),
  getCurrentProjectId: () => "project-1",
  subscribe: () => () => undefined,
}));

// The parts of React Flow that need its store; the rest stays real.
jest.mock("reactflow", () => ({
  ...jest.requireActual("reactflow"),
  Handle: () => null,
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

// Three templates as the shipped manifest declares their tabs: Data Loading
// opens on its controls, a Python node on its code, and a Vega-Lite chart on
// its spec, with an Output tab.
jest.mock("../../registry/nodeRegistry", () => {
  const adapter = (outputId?: (nodeId: string) => string) => ({
    handles: [],
    editor: outputId ? { outputId } : {},
    container: { nodeWidth: 525, nodeHeight: 350 },
    useNodeBehavior: () => ({}),
  });
  const descriptors: Record<string, unknown> = {
    "curio.builtin/data-loading": {
      id: "curio.builtin/data-loading", hasCode: true, hasGrammar: false, hasWidgets: true,
      opensOnControls: true, adapter: adapter(),
    },
    "curio.builtin/python-computation": {
      id: "curio.builtin/python-computation", hasCode: true, hasGrammar: false, hasWidgets: true,
      adapter: adapter(),
    },
    "curio.builtin/vis-vega": {
      id: "curio.builtin/vis-vega", hasCode: false, hasGrammar: true, hasWidgets: true,
      adapter: adapter((nodeId) => `vega-${nodeId}`),
    },
  };
  return {
    ...jest.requireActual("../../registry/nodeRegistry"),
    getNodeDescriptor: (nodeType: string) => descriptors[nodeType],
    tryGetNodeDescriptor: (nodeType: string) => descriptors[nodeType],
    subscribeToRegistry: () => () => undefined,
  };
});
jest.mock("../../registry/registryReadiness", () => ({
  isRegistryReady: () => true,
  subscribeToRegistryReady: () => () => undefined,
}));
jest.mock("../../hook/useNodeState", () => ({
  useNodeState: (data: any) => ({
    output: { code: "", content: "" },
    setOutput: () => undefined,
    code: data.defaultCode ?? "",
    setCode: () => undefined,
    sendCode: undefined,
    setSendCodeCallback: () => undefined,
    templateData: {},
    user: null,
    promptDescription: () => undefined,
    closeDescription: () => undefined,
    showDescriptionModal: false,
  }),
}));
jest.mock("../../hook/useSelectionViews", () => ({
  ...jest.requireActual("../../hook/useSelectionViews"),
  useSelectionViews: () => [],
}));
const mockFlow = {
  dashboardOn: false,
  nodes: [] as unknown[],
  edges: [] as unknown[],
  signalNodeExecDone: () => undefined,
  isRunActive: false,
  serverRunActive: false,
  markDirty: () => undefined,
  markNodeStale: () => undefined,
  requestAutoRun: () => undefined,
  workflowNameRef: { current: "Agents in the room" },
  isDashboardSource: () => false,
  markNodeExecuted: () => undefined,
  markNodeErrored: () => undefined,
  playNodesUpTo: () => undefined,
};
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => mockFlow,
}));
jest.mock("@monaco-editor/react", () => ({
  __esModule: true,
  default: () => <textarea data-testid="monaco" readOnly />,
}));
const mockBindings: Array<{ ytext: unknown }> = [];
jest.mock("y-monaco", () => ({
  MonacoBinding: class {
    ytext: unknown;
    constructor(ytext: unknown) {
      this.ytext = ytext;
      mockBindings.push(this);
    }
    destroy() {}
  },
}));

import { CollaborationProvider } from "../../providers/CollaborationProvider";
import UniversalNode from "../../components/UniversalNode";
import { loadEditor } from "../../components/editing/Editor";
import { NotebookViewContext } from "../../providers/flow/notebookViewContext";
import { DataflowDocContext } from "../../providers/collab/docContext";
import { DataflowDocProvider } from "../../providers/collab/docProvider";
import { DOC_EVENT, dataflowToDoc, replaceText } from "../../providers/collab/docMapping";
import { peopleOf } from "../../providers/collab/people";
import { useYMonacoBinding } from "../../components/editing/useYMonacoBinding";
import { TooltipLayer } from "../../components/tooltip/TooltipLayer";
import { setTooltipTimings } from "../../components/tooltip/tooltipStore";
import { bridgeLandedChangeEvent } from "../../services/agents/agentEvents";
import type { WidgetDef } from "../../utils/widgets/widgetModel";

// The editor loads on demand (components/editing/Editor): here, before the first case.
beforeAll(loadEditor);

type Handler = (payload?: any) => void;
interface FakeSocket {
  handlers: Record<string, Handler[]>;
  emits: Array<{ event: string; payload: any; ack?: (answer: any) => void }>;
}
let sockets: FakeSocket[] = [];

function fakeSocket(): FakeSocket & Record<string, unknown> {
  const fake: any = {
    handlers: {},
    emits: [],
    connected: true,
    on(event: string, handler: Handler) {
      fake.handlers[event] = fake.handlers[event] || [];
      fake.handlers[event].push(handler);
    },
    off(event: string, handler: Handler) {
      fake.handlers[event] = (fake.handlers[event] || []).filter((h: Handler) => h !== handler);
    },
    emit(event: string, payload: any, ack?: (answer: any) => void) {
      fake.emits.push({ event, payload, ack });
    },
    removeAllListeners: jest.fn(),
    disconnect: jest.fn(),
  };
  return fake;
}

function fire(socket: FakeSocket, event: string, payload?: any) {
  act(() => {
    for (const handler of socket.handlers[event] ?? []) handler(payload);
  });
}

/** *messages* reach this tab one after another, as a busy page handles the
 *  server's messages: each in a task of its own, back to back, with only
 *  microtasks between, never the task React draws a change of default
 *  priority in (CI run 41954734007). Outside act(), as the page has it; what
 *  React put off is drawn at the end. */
async function handledBackToBack(socket: FakeSocket, messages: Array<[string, any]>) {
  const scope = globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT?: boolean };
  const actEnvironment = scope.IS_REACT_ACT_ENVIRONMENT;
  scope.IS_REACT_ACT_ENVIRONMENT = false;
  try {
    for (const [event, payload] of messages) {
      for (const handler of socket.handlers[event] ?? []) handler(payload);
      // The microtasks the message leaves: React's sync renders, and the
      // records of what changed on the page.
      for (let turn = 0; turn < 5; turn += 1) await Promise.resolve();
    }
  } finally {
    scope.IS_REACT_ACT_ENVIRONMENT = actEnvironment;
  }
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

// This tab is Ben's, an editor. Ana owns the dataflow and asked the agent.
const ANA = { user_id: 7, username: "ana", name: "Ana", participant_id: "p-ana", role: "owner" };
const BEN = { user_id: 9, username: "ben", name: "Ben", participant_id: "p-ben", role: "editor" };
const ANAS_LOCK = { user_id: 7, username: "ana", name: "Ana", participant_id: "p-ana", since: 1 };

/** The Node Builder as the server names it, in its lock and in its awareness
 *  state's `user`. */
const NODE_BUILDER = {
  user_id: null,
  username: null,
  name: "Node Builder",
  participant_id: "agent-7f3a",
  agent: {
    attachmentId: "att-node-builder",
    coord: "agent.curio.node-builder@1",
    category: "node",
    askedBy: { account: "ana", name: "Ana" },
  },
};

/** The View Analyst as the server names it, asked by Ana. */
const VIEW_ANALYST = {
  user_id: null,
  username: null,
  name: "View Analyst",
  participant_id: "agent-5c1e",
  agent: {
    attachmentId: "att-view-analyst",
    coord: "agent.curio.view-analyst@1",
    category: "view",
    askedBy: { account: "ana", name: "Ana" },
  },
};

type Writes = "code" | "spec" | "widgets" | "settings" | "pins" | "selection";
type AgentUser = typeof NODE_BUILDER;

/** The Node Builder's lock, or *user*'s: the room's soft lock, named after
 *  it, with `agent` and what it `writes`. */
function agentLock(writes: Writes, user: AgentUser = NODE_BUILDER) {
  return { ...user, since: 1, writes };
}

/** The Node Builder's peer in the dataflow's doc, as the server runs it. */
let agentPeer: awarenessProtocol.Awareness | null = null;

/** The doc's message that carries the Node Builder's awareness state, or
 *  *user*'s: it is writing *editing*, a node or the nodes one action writes
 *  at once, *writes* there, or nothing (null). */
function agentState(editing: string | string[] | null, writes: Writes | null = null, user: AgentUser = NODE_BUILDER) {
  agentPeer = agentPeer ?? new awarenessProtocol.Awareness(new Y.Doc());
  agentPeer.setLocalState({ user, skills: ["node-functions"], editing, writes });
  const encoder = encoding.createEncoder();
  encoding.writeVarUint(encoder, 1);
  encoding.writeVarUint8Array(encoder, awarenessProtocol.encodeAwarenessUpdate(agentPeer, [agentPeer.clientID]));
  return { projectId: "project-1", message: encoding.toUint8Array(encoder) };
}

/** The server sends the Node Builder's awareness state, or *user*'s (`agentState`). */
function agentWrites(
  socket: FakeSocket, editing: string | string[] | null, writes: Writes | null = null, user: AgentUser = NODE_BUILDER,
) {
  fire(socket, DOC_EVENT, agentState(editing, writes, user));
}

const DATA: WidgetDef = { name: "data", type: "dataset", label: "Data", default: "" };
const ROWS: WidgetDef = {
  name: "rows", type: "choice", label: "Rows", default: "three",
  options: { choices: ["three", "five"], display: "radio" },
};
const LIMIT: WidgetDef = { name: "limit", type: "number", label: "Limit", default: 10 };

const LOADER = {
  nodeId: "loader", nodeType: "curio.builtin/data-loading",
  defaultCode: "data = curio_load_data([!! data !!])\nreturn data", widgets: [DATA],
};
const PYTHON = {
  nodeId: "rows", nodeType: "curio.builtin/python-computation",
  defaultCode: "n = [!! rows !!]\nreturn input_0[:n]", widgets: [ROWS, LIMIT],
};
const CHART = {
  nodeId: "chart", nodeType: "curio.builtin/vis-vega",
  defaultCode: '{"mark": "bar"}', widgets: [ROWS],
};

function Node({ data }: { data: Record<string, unknown> }) {
  return (
    <div data-testid={`node-${data.nodeId}`} style={{ position: "relative" }}>
      <UniversalNode data={data} isConnectable />
    </div>
  );
}

/** *children* in the room, joined as Ben's tab; *locks* are the room's at the
 *  join, and *notebook* draws them as notebook cells. */
async function inTheRoom(
  children: React.ReactNode,
  options: { locks?: Record<string, unknown>; notebook?: boolean } = {},
) {
  const tree = (inner: React.ReactNode) => (
    <CollaborationProvider>
      {options.notebook ? (
        <NotebookViewContext.Provider value={{ on: true, laneX: new Map(), cellWidth: 1065, reveal: () => true }}>
          {inner}
        </NotebookViewContext.Provider>
      ) : inner}
    </CollaborationProvider>
  );
  const view = render(tree(children));
  await waitFor(() => expect(sockets).toHaveLength(1));
  const socket = sockets[0];
  fire(socket, "connect");
  const join = socket.emits.find((e) => e.event === "join_session");
  expect(join).toBeDefined();
  act(() => join!.ack!({
    ok: true,
    participant_id: "p-ben",
    role: "editor",
    snapshot: { users: [ANA, BEN], locks: options.locks ?? {}, activity: [] },
  }));
  return { socket, again: (next: React.ReactNode) => view.rerender(tree(next)) };
}

const nodeBox = (nodeId: string) => screen.getByTestId(`node-${nodeId}`);
/** The tab the node shows, by its key, as its active pill says. */
const tabShown = (nodeId: string) =>
  nodeBox(nodeId).querySelector(".nav-link.active")?.getAttribute("data-rr-ui-event-key") ?? null;
/** The pane the node shows. */
function paneShown(nodeId: string): HTMLElement {
  const pane = nodeBox(nodeId).querySelector<HTMLElement>(".tab-pane.active");
  if (!pane) throw new Error(`${nodeId} shows no pane`);
  return pane;
}
/** A person's click on one of the node's tabs. */
function pick(nodeId: string, key: string) {
  const tab = nodeBox(nodeId).querySelector<HTMLElement>(`.nav-link[data-rr-ui-event-key="${key}"]`);
  if (!tab) throw new Error(`${nodeId} has no ${key} tab`);
  fireEvent.click(tab);
}
const lockChip = (nodeId: string) => nodeBox(nodeId).querySelector<HTMLElement>(".collab-lock-chip");
/** The letters *user*'s chip in the dock shows: the dock's own reading
 *  (`peopleOf`) of their state in the room, as it reaches Ben's tab. */
function dockLetters(user: Record<string, unknown>): string {
  const theirs = new awarenessProtocol.Awareness(new Y.Doc());
  const bens = new awarenessProtocol.Awareness(new Y.Doc());
  try {
    theirs.setLocalState({ user });
    awarenessProtocol.applyAwarenessUpdate(bens, awarenessProtocol.encodeAwarenessUpdate(theirs, [theirs.clientID]), "server");
    return peopleOf(bens, { participantId: "p-ben", userId: 9 }).map((person) => person.initials).join(" ");
  } finally {
    theirs.destroy();
    bens.destroy();
  }
}
/** The widgets whose rows are marked as an agent's change. */
const markedWidgets = (nodeId: string) =>
  Array.from(nodeBox(nodeId).querySelectorAll<HTMLElement>("[data-widget-row][data-agent-change]"))
    .map((row) => row.getAttribute("data-widget-row"));

beforeEach(() => {
  sockets = [];
  mockBindings.length = 0;
  mockIo.mockReset();
  mockIo.mockImplementation(() => {
    const socket = fakeSocket();
    sockets.push(socket);
    return socket;
  });
});

afterEach(() => {
  jest.useRealTimers();
  agentPeer?.destroy();
  agentPeer = null;
});

describe("while an agent writes a node", () => {
  test("a node that opens on its controls shows its code while the agent writes it, then its Widgets tab again", async () => {
    const { socket } = await inTheRoom(<Node data={LOADER} />);
    expect(tabShown("loader")).toBe("widgets");
    expect(paneShown("loader").querySelector("[data-widget-controls]")).not.toBeNull();

    agentWrites(socket, "loader", "code");
    expect(tabShown("loader")).toBe("code");
    expect(within(paneShown("loader")).queryByTestId("monaco")).not.toBeNull();

    agentWrites(socket, null);
    expect(tabShown("loader")).toBe("widgets");
    expect(paneShown("loader").querySelector("[data-widget-controls]")).not.toBeNull();
  });

  test("the view follows the agent's awareness when it writes under its asker's lock, with no lock of its own", async () => {
    // Ana has the node open, so the node keeps her lock while her agent writes it.
    const { socket } = await inTheRoom(<Node data={LOADER} />, { locks: { loader: ANAS_LOCK } });
    expect(tabShown("loader")).toBe("widgets");

    agentWrites(socket, "loader", "code");
    expect(tabShown("loader")).toBe("code");
    // The chip is still the lock's: Ana's.
    expect(lockChip("loader")?.getAttribute("data-tooltip")).toBe("Editing: Ana");

    agentWrites(socket, null);
    expect(tabShown("loader")).toBe("widgets");
  });

  test("an action that writes two nodes at once turns both, and both go back after", async () => {
    const SECOND_LOADER = { ...LOADER, nodeId: "loader-2" };
    const { socket } = await inTheRoom(<><Node data={LOADER} /><Node data={SECOND_LOADER} /></>);
    expect([tabShown("loader"), tabShown("loader-2")]).toEqual(["widgets", "widgets"]);

    // A batch Solve's wave names every node it writes.
    agentWrites(socket, ["loader", "loader-2"], "code");
    expect([tabShown("loader"), tabShown("loader-2")]).toEqual(["code", "code"]);

    agentWrites(socket, null);
    expect([tabShown("loader"), tabShown("loader-2")]).toEqual(["widgets", "widgets"]);
  });

  test("a tab a person picked before the agent wrote is the one the node goes back to", async () => {
    const { socket } = await inTheRoom(<><Node data={LOADER} /><Node data={PYTHON} /></>);
    // Ben picked the loader's code, and the Python node's Widgets tab.
    pick("loader", "code");
    pick("rows", "widgets");

    agentWrites(socket, "loader", "code");
    expect(tabShown("loader")).toBe("code");
    agentWrites(socket, "rows", "code");
    expect(tabShown("rows")).toBe("code");
    agentWrites(socket, null);

    // Each is back on Ben's pick, not on the tab it opens on.
    expect(tabShown("loader")).toBe("code");
    expect(tabShown("rows")).toBe("widgets");
  });

  test("a tab a person picks while the agent writes the node shows at once, and stays", async () => {
    const { socket } = await inTheRoom(<Node data={CHART} />);
    pick("chart", "output");

    agentWrites(socket, "chart", "spec");
    expect(tabShown("chart")).toBe("grammar");
    expect(within(paneShown("chart")).queryByTestId("monaco")).not.toBeNull();

    pick("chart", "widgets");
    expect(tabShown("chart")).toBe("widgets");

    agentWrites(socket, null);
    // Ben's pick, not the Output tab the node had before the agent wrote.
    expect(tabShown("chart")).toBe("widgets");
  });

  test("a notebook cell turns to what the agent writes, and back, the same way", async () => {
    const { socket } = await inTheRoom(<Node data={CHART} />, { notebook: true });
    expect(tabShown("chart")).toBe("grammar");

    agentWrites(socket, "chart", "widgets");
    expect(tabShown("chart")).toBe("widgets");

    agentWrites(socket, null);
    expect(tabShown("chart")).toBe("grammar");
  });
});

describe("what the agent changed, marked as it lands", () => {
  test("an agent's widget values show on the Widgets tab, the changed widget marked in the agent's tint", async () => {
    const { socket, again } = await inTheRoom(<><Node data={PYTHON} /><Node data={LOADER} /></>);
    expect(tabShown("rows")).toBe("code");

    agentWrites(socket, "rows", "widgets");
    expect(tabShown("rows")).toBe("widgets");
    expect(markedWidgets("rows")).toEqual([]);

    // The value lands through the dataflow's doc: the node's data holds new widgets.
    const rowsSet = { ...PYTHON, widgets: [{ ...ROWS, value: "five" }, LIMIT] };
    again(<><Node data={rowsSet} /><Node data={LOADER} /></>);
    expect(markedWidgets("rows")).toEqual(["rows"]);
    const row = nodeBox("rows").querySelector<HTMLElement>('[data-widget-row="rows"]');
    expect(row?.className).toContain("curio-agent-change curio-agent-change--node");

    // A node that shows only its controls marks its control's row the same way.
    agentWrites(socket, "loader", "widgets");
    expect(tabShown("loader")).toBe("widgets");
    again(<><Node data={rowsSet} /><Node data={{ ...LOADER, widgets: [{ ...DATA, value: "imported.trees" }] }} /></>);
    expect(markedWidgets("loader")).toEqual(["data"]);
    expect(paneShown("loader").querySelector('[data-widget-controls] [data-widget-row="data"][data-agent-change]'))
      .not.toBeNull();
  });

  test("the marks go after a moment", async () => {
    const { socket, again } = await inTheRoom(<Node data={PYTHON} />);
    agentWrites(socket, "rows", "widgets");
    jest.useFakeTimers();

    again(<Node data={{ ...PYTHON, widgets: [{ ...ROWS, value: "five" }, LIMIT] }} />);
    expect(markedWidgets("rows")).toEqual(["rows"]);

    // A second and a half (AGENT_MARK_MS).
    act(() => {
      jest.advanceTimersByTime(1000);
    });
    expect(markedWidgets("rows")).toEqual(["rows"]);
    act(() => {
      jest.advanceTimersByTime(1000);
    });
    expect(markedWidgets("rows")).toEqual([]);
    jest.useRealTimers();
  });

  test("an agent's code lands with its lines marked for a moment, as decorations with a class and no hover that never reach the doc", async () => {
    const CODE = "n = 3\nrows = input_0[:n]\nreturn rows\n";
    const AGENTS = "n = 3\nrows = input_0.head(n)\nreturn rows\n";
    const BASELINE = { current: CODE };
    const MONACO = { KeyMod: { CtrlCmd: 2048, Shift: 1024 }, KeyCode: { KeyZ: 56, KeyY: 55 } };
    const decorations = { set: jest.fn(), clear: jest.fn() };
    const model = { getValue: () => CODE, onDidChangeContent: () => ({ dispose() {} }) };
    const editor = {
      getModel: () => model,
      addAction: () => ({ dispose() {} }),
      onDidFocusEditorText: () => ({ dispose() {} }),
      onDidBlurEditorText: () => ({ dispose() {} }),
      hasTextFocus: () => false,
      trigger: jest.fn(),
      createDecorationsCollection: jest.fn(() => decorations),
    };
    const Bound = () => {
      useYMonacoBinding(editor, MONACO, "rows", { canWrite: true, baselineRef: BASELINE });
      return null;
    };
    const provider = new DataflowDocProvider("project-1", { canWrite: true });
    dataflowToDoc({
      name: "",
      nodes: [{ id: "rows", type: "curio.builtin/python-computation", x: 0, y: 0, content: CODE }],
      edges: [],
    }, provider.doc, "doc-1");
    provider.synced = true;
    const text = () => (provider.doc.getMap("nodes").get("rows") as Y.Map<unknown>).get("content") as Y.Text;
    /** The server writes *code* into the node, as it writes an agent's change. */
    const serverWrites = (code: string) => {
      const server = new Y.Doc();
      Y.applyUpdate(server, Y.encodeStateAsUpdate(provider.doc));
      const updates: Uint8Array[] = [];
      server.on("update", (update: Uint8Array) => updates.push(update));
      const content = (server.getMap("nodes").get("rows") as Y.Map<unknown>).get("content") as Y.Text;
      server.transact(() => replaceText(content, code));
      for (const update of updates) Y.applyUpdate(provider.doc, update, provider);
    };

    const { socket } = await inTheRoom(
      <DataflowDocContext.Provider value={{ provider, synced: true }}>
        <Bound />
      </DataflowDocContext.Provider>,
    );
    await waitFor(() => expect(mockBindings).toHaveLength(1));
    agentWrites(socket, "rows", "code");
    jest.useFakeTimers();

    act(() => serverWrites(AGENTS));
    // The line it rewrote, in the agent's tint, and nothing a hover shows.
    expect(decorations.set).toHaveBeenCalledTimes(1);
    expect(decorations.set).toHaveBeenLastCalledWith([{
      range: { startLineNumber: 2, startColumn: 1, endLineNumber: 2, endColumn: 1 },
      options: { isWholeLine: true, className: "curio-agent-change curio-agent-change--node" },
    }]);
    // The doc holds the agent's code and nothing of the marks.
    expect(text().toString()).toBe(AGENTS);

    // Ben's own typing meanwhile is not the agent's.
    act(() => provider.doc.transact(() => text().insert(0, "# Ben\n"), mockBindings[0]));
    expect(decorations.set).toHaveBeenCalledTimes(1);

    act(() => {
      jest.advanceTimersByTime(1000);
    });
    expect(decorations.clear).not.toHaveBeenCalled();
    act(() => {
      jest.advanceTimersByTime(1000);
    });
    expect(decorations.clear).toHaveBeenCalled();
    jest.useRealTimers();

    // Once the agent is done, someone else's change is marked no more.
    agentWrites(socket, null);
    act(() => serverWrites(`${text().toString()}# Ana\n`));
    expect(decorations.set).toHaveBeenCalledTimes(1);
    provider.destroy();
  });
});

describe("what the agent changed, marked until it lets go of the node", () => {
  test("a widget it set is marked no more once the agent lets go, before the moment ends", async () => {
    const { socket, again } = await inTheRoom(<Node data={PYTHON} />);
    agentWrites(socket, "rows", "widgets");
    again(<Node data={{ ...PYTHON, widgets: [{ ...ROWS, value: "five" }, LIMIT] }} />);
    expect(markedWidgets("rows")).toEqual(["rows"]);

    // The agent's second after its write is over: what shows after its reply
    // is the node as it is.
    agentWrites(socket, null);
    expect(markedWidgets("rows")).toEqual([]);
  });

  test("lines it wrote are marked no more once the agent lets go, before the moment ends", async () => {
    const CODE = "n = 3\nrows = input_0[:n]\nreturn rows\n";
    const AGENTS = "n = 3\nrows = input_0.head(n)\nreturn rows\n";
    const MONACO = { KeyMod: { CtrlCmd: 2048, Shift: 1024 }, KeyCode: { KeyZ: 56, KeyY: 55 } };
    const decorations = { set: jest.fn(), clear: jest.fn() };
    const model = { getValue: () => CODE, onDidChangeContent: () => ({ dispose() {} }) };
    const editor = {
      getModel: () => model,
      addAction: () => ({ dispose() {} }),
      onDidFocusEditorText: () => ({ dispose() {} }),
      onDidBlurEditorText: () => ({ dispose() {} }),
      hasTextFocus: () => false,
      trigger: jest.fn(),
      createDecorationsCollection: jest.fn(() => decorations),
    };
    const Bound = () => {
      useYMonacoBinding(editor, MONACO, "rows", { canWrite: true, baselineRef: { current: CODE } });
      return null;
    };
    const provider = new DataflowDocProvider("project-1", { canWrite: true });
    dataflowToDoc({
      name: "",
      nodes: [{ id: "rows", type: "curio.builtin/python-computation", x: 0, y: 0, content: CODE }],
      edges: [],
    }, provider.doc, "doc-1");
    provider.synced = true;
    /** The server writes *code* into the node, as it writes an agent's change. */
    const serverWrites = (code: string) => {
      const server = new Y.Doc();
      Y.applyUpdate(server, Y.encodeStateAsUpdate(provider.doc));
      const updates: Uint8Array[] = [];
      server.on("update", (update: Uint8Array) => updates.push(update));
      const content = (server.getMap("nodes").get("rows") as Y.Map<unknown>).get("content") as Y.Text;
      server.transact(() => replaceText(content, code));
      for (const update of updates) Y.applyUpdate(provider.doc, update, provider);
    };

    const { socket } = await inTheRoom(
      <DataflowDocContext.Provider value={{ provider, synced: true }}>
        <Bound />
      </DataflowDocContext.Provider>,
    );
    await waitFor(() => expect(mockBindings).toHaveLength(1));
    agentWrites(socket, "rows", "code");
    act(() => serverWrites(AGENTS));
    expect(decorations.set).toHaveBeenCalledTimes(1);
    expect(decorations.clear).not.toHaveBeenCalled();

    agentWrites(socket, null);
    expect(decorations.clear).toHaveBeenCalled();
    provider.destroy();
  });
});

describe("the node's lock chip", () => {
  test("an agent's shows its glyph in its tint, turns no tab for a setting, and says on hover who is editing and who asked", async () => {
    const restore = setTooltipTimings({ show: 0 });
    try {
      const { socket } = await inTheRoom(
        <>
          <TooltipLayer />
          <Node data={PYTHON} />
          <Node data={LOADER} />
        </>,
        { locks: { loader: ANAS_LOCK } },
      );
      fire(socket, "node_locked", { nodeId: "rows", lock: agentLock("settings") });
      agentWrites(socket, "rows", "settings");

      const chip = lockChip("rows");
      expect(chip).not.toBeNull();
      expect(chip!.getAttribute("data-tooltip")).toBe("Editing: Node Builder (asked by Ana)");
      // The Node Builder's category glyph, in the node category's tint, in
      // place of the letters a person's name would give.
      expect(chip!.querySelector('svg[data-icon="circle-nodes"]')).not.toBeNull();
      expect(chip!.className).toContain("tint_node");
      expect(chip!.textContent).toBe("");
      // A setting turns no tab.
      expect(tabShown("rows")).toBe("code");

      await userEvent.hover(chip!);
      expect(await screen.findByRole("tooltip")).toHaveTextContent(/^Editing: Node Builder \(asked by Ana\)$/);

      // A person's lock keeps their chip: the initials of their chip in the
      // dock, and their name.
      const anas = lockChip("loader");
      expect(anas?.textContent).toBe("A");
      expect(anas?.getAttribute("data-tooltip")).toBe("Editing: Ana");
    } finally {
      restore();
    }
  });

  test("an agent's shows while the node shows its code, though a busy page handles its lock, states and unlock before it draws again", async () => {
    // Ana's tab in CI run 41954734007: the node turned to the agent's code
    // and back, and its chip never showed.
    const { socket } = await inTheRoom(<Node data={LOADER} />);
    // What the node shows, each time it changes: its tab and its chip's words.
    const shown: Array<[string | null, string | null]> = [];
    const record = () => {
      const now: [string | null, string | null] = [
        tabShown("loader"), lockChip("loader")?.getAttribute("data-tooltip") ?? null,
      ];
      const last = shown[shown.length - 1];
      if (!last || last[0] !== now[0] || last[1] !== now[1]) shown.push(now);
    };
    record();
    const observer = new MutationObserver(record);
    observer.observe(nodeBox("loader"), { subtree: true, childList: true, attributes: true, characterData: true });
    try {
      // One write, in the order the server sends it (`agent_peers._hold`):
      // the agent's lock, its state naming the node, its state naming none a
      // second after the write, then its unlock.
      await handledBackToBack(socket, [
        ["node_locked", { nodeId: "loader", lock: agentLock("code") }],
        [DOC_EVENT, agentState("loader", "code")],
        [DOC_EVENT, agentState(null)],
        ["node_unlocked", { nodeId: "loader" }],
      ]);
    } finally {
      observer.disconnect();
    }

    // Each message shows as it is handled, in the server's order.
    const lock = "Editing: Node Builder (asked by Ana)";
    expect(shown).toEqual([["widgets", null], ["widgets", lock], ["code", lock], ["widgets", lock], ["widgets", null]]);
  });

  test("a person's goes when they leave the room, with the locks the server released", async () => {
    const carasLock = { user_id: 11, username: "cara", name: "Cara", participant_id: "p-cara", since: 2 };
    const { socket } = await inTheRoom(
      <><Node data={PYTHON} /><Node data={LOADER} /></>,
      { locks: { rows: ANAS_LOCK, loader: ANAS_LOCK } },
    );
    expect(lockChip("rows")?.getAttribute("data-tooltip")).toBe("Editing: Ana");

    // The server released both as Ana left, and Cara took the loader before
    // the leave reached this tab.
    fire(socket, "node_locked", { nodeId: "loader", lock: carasLock });
    fire(socket, "user_left", {
      user_id: 7, username: "ana", participant_id: "p-ana", released_locks: ["rows", "loader"], users: [BEN],
    });

    expect(lockChip("rows")).toBeNull();
    expect(lockChip("loader")?.getAttribute("data-tooltip")).toBe("Editing: Cara");
  });

  test("a tab of the shared guest account's names it by its number, as its chip in the dock does", async () => {
    // Every guest signs in to the one shared guest account, so the room
    // numbers its tabs, and a lock carries the number of the tab that holds it.
    const guestsLock = {
      user_id: 3, username: "guest_shared", name: "Shared Guest", participant_id: "p-guest-2", since: 1, guest_number: 2,
    };
    await inTheRoom(<><Node data={PYTHON} /><Node data={LOADER} /></>, { locks: { rows: guestsLock, loader: ANAS_LOCK } });

    expect([lockChip("rows")?.getAttribute("data-tooltip"), lockChip("rows")?.textContent]).toEqual([
      "Editing: Shared Guest 2", "G2",
    ]);
    // An account's lock keeps its name, and the initials of its chip in the dock.
    expect([lockChip("loader")?.getAttribute("data-tooltip"), lockChip("loader")?.textContent]).toEqual([
      "Editing: Ana", "A",
    ]);
  });

  test("a person's holds the initials of their chip in the dock, not their username's first two letters", async () => {
    // Cara's username starts with CA; her name's first and last words start
    // with C and M.
    const cara = { user_id: 11, username: "cara", name: "Cara Mendes", participant_id: "p-cara", role: "editor" };
    const carasLock = { user_id: 11, username: "cara", name: "Cara Mendes", participant_id: "p-cara", since: 2 };
    await inTheRoom(<Node data={LOADER} />, { locks: { loader: carasLock } });

    expect(dockLetters(cara)).toBe("CM");
    expect([lockChip("loader")?.getAttribute("data-tooltip"), lockChip("loader")?.textContent]).toEqual([
      "Editing: Cara Mendes", "CM",
    ]);
  });

  test("an agent selecting in a view holds no lock, and its chip on the view says it is selecting, turning no tab", async () => {
    const restore = setTooltipTimings({ show: 0 });
    try {
      const { socket } = await inTheRoom(<><TooltipLayer /><Node data={CHART} /></>);
      const before = tabShown("chart");
      expect(lockChip("chart")).toBeNull();

      // Its state alone names the view's node: no node_locked comes.
      agentWrites(socket, "chart", "selection", VIEW_ANALYST);

      const chip = lockChip("chart");
      expect(chip).not.toBeNull();
      expect(chip!.getAttribute("data-tooltip")).toBe("Selecting: View Analyst (asked by Ana)");
      // The View Analyst's category glyph, in the view category's tint.
      expect(chip!.querySelector('svg[data-icon="chart-simple"]')).not.toBeNull();
      expect(chip!.className).toContain("tint_view");
      expect(chip!.textContent).toBe("");
      expect(tabShown("chart")).toBe(before);
      await userEvent.hover(chip!);
      expect(await screen.findByRole("tooltip")).toHaveTextContent(/^Selecting: View Analyst \(asked by Ana\)$/);

      agentWrites(socket, null, null, VIEW_ANALYST);
      expect(lockChip("chart")).toBeNull();
      expect(tabShown("chart")).toBe(before);
    } finally {
      restore();
    }
  });

  test("the asker's own tab shows the chip of the agent selecting for them", async () => {
    // This tab is Ben's: the View Analyst selects because he asked.
    const askedByBen = { ...VIEW_ANALYST, agent: { ...VIEW_ANALYST.agent, askedBy: { account: "ben", name: "Ben" } } };
    const { socket } = await inTheRoom(<Node data={CHART} />);

    agentWrites(socket, "chart", "selection", askedByBen);

    expect(lockChip("chart")?.getAttribute("data-tooltip")).toBe("Selecting: View Analyst (asked by Ben)");
  });

  test("an agent pinning a node holds its lock, and its chip says it is pinning, turning no tab", async () => {
    const { socket } = await inTheRoom(<Node data={CHART} />);
    const before = tabShown("chart");

    fire(socket, "node_locked", { nodeId: "chart", lock: agentLock("pins", VIEW_ANALYST) });
    agentWrites(socket, "chart", "pins", VIEW_ANALYST);

    const chip = lockChip("chart");
    expect(chip?.getAttribute("data-tooltip")).toBe("Pinning: View Analyst (asked by Ana)");
    expect(chip!.className).toContain("tint_view");
    expect(tabShown("chart")).toBe(before);

    agentWrites(socket, null, null, VIEW_ANALYST);
    fire(socket, "node_unlocked", { nodeId: "chart" });
    expect(lockChip("chart")).toBeNull();
  });

  test("a person's lock on the view keeps its chip while an agent selects there", async () => {
    // Ana has the chart open: a selection waits for nobody, and her chip stays.
    const { socket } = await inTheRoom(<Node data={CHART} />, { locks: { chart: ANAS_LOCK } });

    agentWrites(socket, "chart", "selection", VIEW_ANALYST);

    expect(lockChip("chart")?.getAttribute("data-tooltip")).toBe("Editing: Ana");
  });
});

describe("on a canvas no doc binds, from a run's change events", () => {
  // A node of its own, so a hold this suite leaves behind turns no other test's.
  const GUESTS_LOADER = { ...LOADER, nodeId: "guests-loader" };

  /** A run's `change` event for the Node Builder's code in *nodeId*, as the
   *  server streams it: its canvas mutation, and what its state in the room
   *  said while it wrote. */
  function codeChange(nodeId: string) {
    return {
      changeId: "change-1",
      attachmentId: "att-node-builder",
      tool: "node.content.write",
      canvas: { kind: "node-content-applied", nodeId, content: "data = 1\nreturn data", agent: "Node Builder" },
      writing: { user: NODE_BUILDER, editing: nodeId, writes: "code" },
    };
  }

  test("a node that opens on its controls shows its code from the moment an agent's change lands, then its Widgets tab again", async () => {
    // A hosted guest's example: the canvas is in no room, so no doc binds it.
    render(<CollaborationProvider><Node data={GUESTS_LOADER} /></CollaborationProvider>);
    await waitFor(() => expect(sockets).toHaveLength(1));
    expect(tabShown("guests-loader")).toBe("widgets");
    jest.useFakeTimers();

    act(() => {
      bridgeLandedChangeEvent("change", codeChange("guests-loader"));
    });
    expect(tabShown("guests-loader")).toBe("code");
    expect(within(paneShown("guests-loader")).queryByTestId("monaco")).not.toBeNull();

    // The second the server keeps a node after its write, as the room's tabs see it.
    act(() => {
      jest.advanceTimersByTime(999);
    });
    expect(tabShown("guests-loader")).toBe("code");
    act(() => {
      jest.advanceTimersByTime(1);
    });
    expect(tabShown("guests-loader")).toBe("widgets");
    expect(paneShown("guests-loader").querySelector("[data-widget-controls]")).not.toBeNull();
  });

  test("an agent's selection shows its chip on the view from the moment it lands, for the second the room's tabs see it", async () => {
    const GUESTS_CHART = { ...CHART, nodeId: "guests-chart" };
    render(<CollaborationProvider><Node data={GUESTS_CHART} /></CollaborationProvider>);
    await waitFor(() => expect(sockets).toHaveLength(1));
    const before = tabShown("guests-chart");
    jest.useFakeTimers();

    act(() => {
      bridgeLandedChangeEvent("change", {
        changeId: "change-2",
        attachmentId: "att-view-analyst",
        tool: "view.select",
        canvas: { kind: "node-selection-applied", nodeId: "guests-chart", view: "*", changeId: "change-2" },
        writing: { user: VIEW_ANALYST, editing: "guests-chart", writes: "selection" },
      });
    });
    expect(lockChip("guests-chart")?.getAttribute("data-tooltip")).toBe("Selecting: View Analyst (asked by Ana)");
    expect(tabShown("guests-chart")).toBe(before);

    act(() => {
      jest.advanceTimersByTime(1000);
    });
    expect(lockChip("guests-chart")).toBeNull();
  });

  test("a canvas the doc binds takes what agents write from the doc's awareness alone", async () => {
    await inTheRoom(<Node data={GUESTS_LOADER} />);
    expect(tabShown("guests-loader")).toBe("widgets");

    // The change event comes after the agent let go of the node: the
    // awareness said what it wrote while it wrote it.
    act(() => {
      bridgeLandedChangeEvent("change", codeChange("guests-loader"));
    });
    expect(tabShown("guests-loader")).toBe("widgets");
  });
});
