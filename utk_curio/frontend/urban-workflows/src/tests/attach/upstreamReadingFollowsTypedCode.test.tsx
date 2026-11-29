/**
 * The dock's reading of the canvas, which a plan's rows, their Run and Solve
 * this node wait on, follows code typed into a node: the row below the node
 * offers its Solve as soon as the node holds code, and waits again once it is
 * cleared, with no other change on the canvas. A node's editor writes its
 * code into the node's data by itself, with no change of React Flow's store,
 * and says so only through `noteCodeEdit` (`useNodeState`): an agent's write
 * on a canvas its doc binds lands the same way. A reading taken off the store
 * alone kept the old code until a pan or a click.
 *
 * And the reading is built again only when what it reads changed: a pan, a
 * zoom or a drag builds nothing, which the reads of the kind's `hasCode` and
 * `label` count (only a build of the reading asks them, the names the dock
 * gives each node among it). A kind registered after the dock first read the
 * canvas, before it listened, still counts.
 *
 * Step 7.4 of the agent chat plan, the review of #1664's round 2 (finding 1)
 * and of its final round (findings 5 and 7).
 * React Flow's store, the dock, the chat panel and its plan card are real;
 * the flow, the agents' context, the dock's tiles and the packages API are
 * doubles.
 */
import React from "react";
import { act, render, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";
import { ReactFlowProvider, useStoreApi } from "reactflow";
import { faCircle } from "@fortawesome/free-solid-svg-icons";

jest.mock("../../components/agents/attach/AgentDock", () => ({ AgentDock: () => null }));
jest.mock("../../components/agents/attach/useAgentCanvasMutations", () => ({
  useAgentCanvasMutations: () => undefined,
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    projectId: "p1",
    workflowGoal: "",
    setWorkflowGoal: () => undefined,
    workflowNameRef: { current: "wf" },
    playAllNodes: () => undefined,
    projectDirty: false,
  }),
}));
const mockCtx = jest.fn();
jest.mock("../../providers/agents/AgentAttachmentsProvider", () => ({
  useAgentAttachmentsContext: () => mockCtx(),
}));

import { AgentDockOverlay } from "../../components/agents/attach/AgentDockOverlay";
import { registerNode } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";
import type { AgentAttachment, AgentSessionTurn } from "../../services/agents";
import { noteCodeEdit } from "../../utils/references/codeEdits";

/** Two node kinds: a Python node runs code, a chart's spec runs none. The
 *  Python kind counts each read of its `hasCode` and of its `label`. And a
 *  third Python kind, which one case registers late. */
const PYTHON = "test.typed-code/python@1";
const CHART = "test.typed-code/chart@1";
const LATE = "test.typed-code/late-python@1";
let kindReads = 0;
const kind = (id: string, label: string, hasCode: boolean) =>
  ({
    id,
    category: "computation",
    label,
    icon: faCircle,
    inputPorts: [],
    outputPorts: [],
    editor: hasCode ? "code" : "grammar",
    inPalette: true,
    description: "",
    hasCode,
    hasWidgets: false,
    hasGrammar: !hasCode,
    adapter: { handles: [], editor: null, container: {}, useNodeBehavior: () => ({}) },
  }) as unknown as NodeDescriptor;
beforeAll(() => {
  registerNode(
    new Proxy(kind(PYTHON, "Python", true), {
      get(target, key) {
        if (key === "hasCode" || key === "label") kindReads += 1;
        return Reflect.get(target, key);
      },
    }),
  );
  registerNode(kind(CHART, "Chart", false));
});

/** Plan A of the leaner chat's dev check, by ref and title, and its
 *  connections with the input each feeds. */
const PLAN_A: Array<[ref: string, title: string]> = [
  ["branches", "CPL branch locations"],
  ["zips", "Chicago ZIP boundaries"],
  ["points", "Branches as points"],
  ["join", "Branch in ZIP"],
  ["perZip", "Branches per ZIP"],
  ["chart", "Branch count by ZIP"],
];
const LINKS: Array<[string, string, string]> = [
  ["branches", "points", "in"],
  ["points", "join", "in"],
  ["zips", "join", "in_1"],
  ["join", "perZip", "in"],
  ["perZip", "chart", "in"],
];
const IDS = Object.fromEntries(PLAN_A.map(([ref]) => [ref, `n-${ref}`]));

/** The nodes as the canvas holds them: every node above Branches per ZIP
 *  holds code but Branches as points, which has none yet. */
function canvasNodes() {
  const code: Record<string, string> = { branches: "load()", zips: "load_zips()", join: "join()" };
  return PLAN_A.map(([ref, title], i) => ({
    id: `n-${ref}`,
    position: { x: i * 600, y: 0 },
    data: { nodeId: `n-${ref}`, nodeType: ref === "chart" ? CHART : PYTHON, title, code: code[ref] ?? "" },
  }));
}
const EDGES = LINKS.map(([from, to, slot]) => ({
  id: `${from}-${to}`,
  source: `n-${from}`,
  target: `n-${to}`,
  sourceHandle: "out",
  targetHandle: slot,
}));

/** React Flow's store, once seeded. */
let flowStore: ReturnType<typeof useStoreApi> | null = null;

/** Puts the nodes and connections in React Flow's store, as a drawn canvas
 *  would, and keeps the store for the case. */
function Seed({ nodes }: { nodes: ReturnType<typeof canvasNodes> }) {
  const store = useStoreApi();
  flowStore = store;
  React.useLayoutEffect(() => {
    store.getState().setNodes(nodes as any);
    store.getState().setEdges(EDGES as any);
  }, [store, nodes]);
  return null;
}

/** The Dataflow Builder, its plan landed and its ledger as it landed: no
 *  node built but the join. */
const BUILDER = {
  attachmentId: "dfb",
  coord: "agent.curio.dataflow-builder@1",
  target: { kind: "canvas" },
  sessionId: "s1",
  revision: 1,
  name: "Dataflow Builder",
  category: "canvas",
  hooks: ["canvas"],
  intent: null,
  intentEdited: false,
  title: null,
  titleEdited: false,
  planProposal: {
    proposalId: "pp1",
    tool: "dataflow.plan.write",
    nodeId: "",
    summary: "Plan · 6 nodes",
    status: "applied",
    appliedRefs: PLAN_A.map(([ref]) => ref),
    nodeIds: IDS,
  },
  builderSession: {
    phase: "applied",
    planProposalId: "pp1",
    appliedPlanId: "pp1",
    nodeStates: { branches: "created", zips: "created", points: "created", join: "approved", perZip: "created", chart: "created" },
    nodeIds: IDS,
  },
} as unknown as AgentAttachment;

/** The plan's card, in the Dataflow Builder's chat. */
const CARD: AgentSessionTurn = {
  role: "agent",
  text: "I planned it.",
  content: [
    {
      type: "change",
      changeId: "c-plan",
      tool: "dataflow.plan.write",
      kind: "plan",
      planId: "pp1",
      summary: "Plan · 6 nodes",
      status: "applied",
      lines: [],
      plan: {
        goal: "count the branches per ZIP",
        nodes: PLAN_A.map(([ref, title]) => ({ ref, nodeType: ref === "chart" ? CHART : PYTHON, title, intent: title })),
        edgeCount: LINKS.length,
        edges: LINKS.map(([from, to]) => ({
          from,
          to,
          fromLabel: PLAN_A.find(([r]) => r === from)![1],
          toLabel: PLAN_A.find(([r]) => r === to)![1],
        })),
      },
    },
  ],
} as unknown as AgentSessionTurn;

/** The agents' context the dock reads, the Dataflow Builder's chat open. */
function ctx() {
  return {
    attachments: [BUILDER],
    selectedId: "dfb",
    openChat: jest.fn(),
    closeChat: jest.fn(),
    detach: jest.fn(),
    transcripts: { dfb: [CARD] },
    toolActivity: {},
    runStatus: {},
    waitingAsks: {},
    hydrateErrors: {},
    hydratingId: null,
    hydrateSession: jest.fn(),
    solveProgress: {},
    solveErrors: {},
    solveRemedies: {},
    solveWaiting: {},
    solveEndedBy: {},
    solvePass: {},
    solveWave: {},
    solveNotices: {},
    solveNodeActivity: {},
    simulationActivity: {},
    simulating: {},
    solveNode: jest.fn(),
    validateNode: jest.fn(),
    runNode: jest.fn(),
    recordDatasetSelection: jest.fn(),
  };
}

/** The frames the chat slides in over (`useSlideDrawerPresentation`): until
 *  it is presented it is hidden from the page's roles, its buttons with it. */
async function settleFrames() {
  await act(async () => {
    await new Promise((r) => requestAnimationFrame(() => r(null)));
    await new Promise((r) => requestAnimationFrame(() => r(null)));
    await new Promise((r) => setTimeout(r, 0));
  });
}

/** The dock on the seeded canvas, the plan's card in its chat, once the chat
 *  slid in. */
async function mount() {
  const nodes = canvasNodes();
  mockCtx.mockReturnValue(ctx());
  render(
    <ReactFlowProvider>
      <Seed nodes={nodes} />
      <AgentDockOverlay />
    </ReactFlowProvider>,
    { wrapper: MemoryRouter },
  );
  await settleFrames();
  return nodes;
}

/** Types *code* into the node *ref* as its editor does: into the node's own
 *  data, with no change of React Flow's store, saying so (`noteCodeEdit`). */
function typeInto(nodes: ReturnType<typeof canvasNodes>, ref: string, code: string) {
  act(() => {
    nodes.find((node) => node.id === `n-${ref}`)!.data.code = code;
    noteCodeEdit();
  });
}

const row = (ref: string) => document.querySelector<HTMLElement>(`[data-curio-plan-row="${ref}"]`)!;

beforeEach(() => {
  jest.clearAllMocks();
  flowStore = null;
});

describe("The dock's reading of the canvas follows code typed into a node", () => {
  it("the row below a node offers its Solve once the node holds code, and waits again once it is cleared", async () => {
    const nodes = await mount();
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Branches as points")).toBeInTheDocument();

    typeInto(nodes, "points", "points()");
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "solve");
    expect(within(row("perZip")).getByRole("button", { name: "Solve node Branches per ZIP" })).toBeEnabled();
    expect(within(row("join")).getByRole("button", { name: "Run through node Branch in ZIP" })).toBeEnabled();

    typeInto(nodes, "points", "   ");
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Branches as points")).toBeInTheDocument();
    expect(within(row("join")).getByRole("button", { name: "Run through node Branch in ZIP" })).toBeDisabled();
  });

  it("builds nothing on a pan, a zoom or a drag, and builds again when a node's code comes or goes", async () => {
    const nodes = await mount();
    const afterMount = kindReads;
    act(() => {
      flowStore!.setState({ transform: [120, -40, 1.5] });
    });
    expect(kindReads - afterMount).toBe(0);
    act(() => {
      flowStore!.getState().setNodes(
        nodes.map((node) => ({ ...node, position: { x: node.position.x + 40, y: node.position.y + 25 } })) as any,
      );
    });
    expect(kindReads - afterMount).toBe(0);
    // A key typed into a node already holding code changes nothing it reads.
    typeInto(nodes, "branches", "load() ");
    expect(kindReads - afterMount).toBe(0);
    // Code that comes into an empty node is read.
    typeInto(nodes, "points", "points()");
    expect(kindReads - afterMount).toBeGreaterThan(0);
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "solve");
  });

  // Branches as points is of a kind no package had registered when the dock
  // first read the canvas, so the reading took it for a node that runs no
  // code. The kind lands after that read and before the dock listens for
  // the registry: the reading still counts it, and the node, which holds no
  // code, holds the row below back. Review of #1664's final round, finding 5.
  it("a kind registered after the dock read the canvas, before it listened, still counts", async () => {
    const nodes = canvasNodes().map((node) =>
      node.id === "n-points" ? { ...node, data: { ...node.data, nodeType: LATE } } : node,
    );
    mockCtx.mockReturnValue(ctx());
    // Registers the late kind in the commit that draws the dock, before the
    // dock's effects subscribe.
    const RegistersTheLateKind: React.FC = () => {
      React.useLayoutEffect(() => {
        registerNode(kind(LATE, "Late Python", true));
      }, []);
      return null;
    };
    const view = (withTheDock: boolean) => (
      <ReactFlowProvider>
        <Seed nodes={nodes} />
        {withTheDock ? (
          <>
            <AgentDockOverlay />
            <RegistersTheLateKind />
          </>
        ) : null}
      </ReactFlowProvider>
    );
    // The canvas is on the store before the dock first reads it.
    const { rerender } = render(view(false), { wrapper: MemoryRouter });
    rerender(view(true));
    await settleFrames();
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Branches as points")).toBeInTheDocument();
  });
});
