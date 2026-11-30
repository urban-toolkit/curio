/**
 * Solve this node, in the chat of a node's own agent, waits by the rule the
 * plan card's rows wait by (planRowsWaitForUpstreamAndForTheBuild.test.tsx),
 * with the same words and tooltip: while any node upstream of it, over data
 * connections, has no code yet or waits for a source. The dock reads the
 * canvas off React Flow's store and the plans' ledgers, once, and hands the
 * same reading to both: to Solve this node's line, and to the chat, whose plan
 * cards read it. A build or a Solve of the whole plan running over the node's
 * plan still says so first. A loader its plan's ledger built waits for no
 * source, whatever the last whole-plan Solve said it waited for.
 *
 * Step 7.4 of the agent chat plan, the reviews of #1664. The dock's tiles,
 * React Flow's store, the flow and the agents' context are doubles; the chat
 * panel is a probe for the dock's cases and the real one for its own.
 */
import React from "react";
import { render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";
import { faCircle } from "@fortawesome/free-solid-svg-icons";

// ── the panel, as a probe that records the props the dock hands it ──────────
const panelProps: any[] = [];
jest.mock("../../components/agents/attach/AgentChatPanel", () => ({
  AgentChatPanel: (props: any) => {
    panelProps.push(props);
    return <div data-testid="chat-probe" />;
  },
}));
jest.mock("../../components/agents/attach/AgentDock", () => ({ AgentDock: () => null }));
jest.mock("../../components/agents/attach/useAgentCanvasMutations", () => ({
  useAgentCanvasMutations: () => undefined,
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));
// The canvas as React Flow's store holds it, set by each case, read through
// a selector or the store itself.
const mockFlowState: { nodeInternals: Map<string, unknown>; edges: unknown[] } = { nodeInternals: new Map(), edges: [] };
const mockFlowStore = { getState: () => mockFlowState, subscribe: () => () => undefined };
jest.mock("reactflow", () => ({
  ...jest.requireActual("reactflow"),
  useReactFlow: () => ({ getNodes: () => [], getEdges: () => [] }),
  useStore: (selector: (state: unknown) => unknown) => selector(mockFlowState),
  useStoreApi: () => mockFlowStore,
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

/** The real chat panel, for the cases of its own. */
const RealChatPanel: React.FC<any> = jest.requireActual("../../components/agents/attach/AgentChatPanel").AgentChatPanel;

/** Two node kinds: a Python node runs code; a chart's spec runs none. */
const PYTHON = "test.solve-waits/python@1";
const CHART = "test.solve-waits/chart@1";
beforeAll(() => {
  for (const [id, label, hasCode] of [
    [PYTHON, "Python", true],
    [CHART, "Chart", false],
  ] as const) {
    registerNode({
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
    } as unknown as NodeDescriptor);
  }
});

beforeEach(() => {
  panelProps.length = 0;
  jest.clearAllMocks();
});

/** Plan A of the leaner chat's dev check, by ref and title. */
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

/** Plan A on React Flow's store, each node's code as *code* has it, and the
 *  connections in *links*. */
function onTheStore(code: Record<string, string>, links = LINKS) {
  mockFlowState.nodeInternals = new Map(
    PLAN_A.map(([ref, title]) => [
      `n-${ref}`,
      { id: `n-${ref}`, data: { nodeType: ref === "chart" ? CHART : PYTHON, title, code: code[ref] ?? "" } },
    ]),
  );
  mockFlowState.edges = links.map(([from, to, slot]) => ({
    id: `${from}-${to}`,
    source: `n-${from}`,
    target: `n-${to}`,
    sourceHandle: "out",
    targetHandle: slot,
  }));
}

/** The Dataflow Builder, its plan landed, its ledger at *nodeStates*, what
 *  else the listing says of it (*more*) and of its session (*session*). */
const builder = (
  nodeStates: Record<string, string>,
  more: Record<string, unknown> = {},
  session: Record<string, unknown> = {},
): AgentAttachment =>
  ({
    ...more,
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
    builderSession: { phase: "applied", planProposalId: "pp1", appliedPlanId: "pp1", nodeStates, nodeIds: IDS, ...session },
  }) as unknown as AgentAttachment;

/** The Node Builder on Branches per ZIP, which the server lets Solve it. */
const NODE_BUILDER = {
  attachmentId: "nb-perZip",
  coord: "agent.curio.node-builder@1",
  target: { kind: "node", targetId: "n-perZip" },
  sessionId: "s2",
  revision: 1,
  name: "Node Builder",
  category: "node",
  hooks: ["node"],
  intent: null,
  intentEdited: false,
  title: null,
  titleEdited: false,
  solvesNodes: true,
} as unknown as AgentAttachment;

/** The agents' context the dock reads, its chat open on *selectedId*, and the
 *  waits the last whole-plan Solve named (*solveWaiting*). */
function ctx(
  attachments: AgentAttachment[],
  selectedId: string,
  simulating: Record<string, string> = {},
  solveWaiting: Record<string, Array<{ nodeId: string; kind: string }>> = {},
) {
  return {
    attachments,
    selectedId,
    openChat: jest.fn(),
    closeChat: jest.fn(),
    detach: jest.fn(),
    transcripts: {},
    toolActivity: {},
    runStatus: {},
    waitingAsks: {},
    hydrateErrors: {},
    hydratingId: null,
    hydrateSession: jest.fn(),
    solveProgress: {},
    solveErrors: {},
    solveRemedies: {},
    solveWaiting,
    solveEndedBy: {},
    solvePass: {},
    solveWave: {},
    solveNotices: {},
    solveNodeActivity: {},
    simulationActivity: {},
    simulating,
    solveNode: jest.fn(),
    validateNode: jest.fn(),
    runNode: jest.fn(),
    recordDatasetSelection: jest.fn(),
  };
}

/** At the pause: the branches loaded and made points, the join landed with
 *  its starter; Chicago ZIP boundaries waits for the person's pick. */
const AT_THE_PAUSE = {
  branches: "validated",
  zips: "awaiting-source",
  points: "validated",
  join: "approved",
  perZip: "created",
  chart: "created",
};
const AT_THE_PAUSE_CODE = { branches: "load()", points: "points()", join: "join()" };

const latest = () => panelProps[panelProps.length - 1];

/** Plan A's card, in the Dataflow Builder's chat. */
const PLAN_CARD: AgentSessionTurn = {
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

/** The dock's reading of plan A's canvas, as it hands it to the chat: the
 *  nodes of *withCode* hold code, and none waits for a source. */
const canvasWith = (withCode: string[]) => ({
  nodes: PLAN_A.map(([ref, title]) => ({
    id: `n-${ref}`,
    name: title,
    runsCode: ref !== "chart",
    hasCode: withCode.includes(ref),
  })),
  edges: LINKS.map(([from, to, slot]) => ({ id: `${from}-${to}`, source: `n-${from}`, target: `n-${to}`, sourceHandle: "out", targetHandle: slot })),
  waitingForSource: [],
});

/** A row of a plan card, by its node's ref. */
const row = (ref: string) => document.querySelector<HTMLElement>(`[data-curio-plan-row="${ref}"]`)!;

describe("Solve this node waits by the plan card's rule, and the dock hands the chat the same reading", () => {
  it("waits for a loader upstream that waits for its source, with the row's words and tooltip", () => {
    onTheStore(AT_THE_PAUSE_CODE);
    mockCtx.mockReturnValue(ctx([builder(AT_THE_PAUSE), NODE_BUILDER], "nb-perZip"));
    render(<AgentDockOverlay />);
    expect(latest().solveNodeBlocker).toBe("Upstream node Chicago ZIP boundaries waits for its source");
    expect(latest().solveNodeWaitsFor).toBe("after Chicago ZIP boundaries");
  });

  it("waits for a node with no code yet, through a node no plan placed, as the server's validation would refuse", () => {
    // Every node above it holds code, but a Python node placed by hand, Tidy
    // points, with none yet, sits between Branches as points and the join.
    onTheStore({ ...AT_THE_PAUSE_CODE, zips: "load_zips()" }, [
      ["branches", "points", "in"],
      ["points", "tidy", "in"],
      ["tidy", "join", "in"],
      ["zips", "join", "in_1"],
      ["join", "perZip", "in"],
      ["perZip", "chart", "in"],
    ]);
    mockFlowState.nodeInternals.set("n-tidy", { id: "n-tidy", data: { nodeType: PYTHON, title: "Tidy points", code: "  \n" } });
    mockCtx.mockReturnValue(ctx([builder({ ...AT_THE_PAUSE, zips: "validated" }), NODE_BUILDER], "nb-perZip"));
    render(<AgentDockOverlay />);
    expect(latest().solveNodeBlocker).toBe("Upstream node Tidy points has no code yet: solve or fill it first");
    expect(latest().solveNodeWaitsFor).toBe("after Tidy points");
  });

  it("starts once every node upstream holds code, a node filled by hand among them, whatever the ledger says", () => {
    // The ledger as the plan landed: nothing built but the join. Every node
    // above Branches per ZIP was filled by hand.
    onTheStore({ branches: "load()", zips: "load_zips()", points: "points()", join: "join()" });
    mockCtx.mockReturnValue(
      ctx(
        [builder({ branches: "created", zips: "created", points: "created", join: "approved", perZip: "created", chart: "created" }), NODE_BUILDER],
        "nb-perZip",
      ),
    );
    render(<AgentDockOverlay />);
    expect(latest().solveNodeBlocker).toBeNull();
    expect(latest().solveNodeWaitsFor).toBeNull();
  });

  it("says the build first while one runs over the node's plan", () => {
    onTheStore(AT_THE_PAUSE_CODE);
    mockCtx.mockReturnValue(ctx([builder(AT_THE_PAUSE), NODE_BUILDER], "nb-perZip", { dfb: "auto" }));
    render(<AgentDockOverlay />);
    expect(latest().solveNodeBlocker).toBe("The plan is being built: Stop the build to Solve");
    expect(latest().solveNodeWaitsFor).toBeNull();
  });

  // A Solve of the whole plan writes and runs the plan's nodes, as a build
  // does: Solve this node of one of them would solve it beside the batch.
  // Review of #1664's round 2, finding 3.
  it.each([
    ["its job, as the listing names it", { liveJob: { executionId: "e1", status: "running", kind: "solve-batch" } }, {}],
    ["its ledger, which says it solves", {}, { phase: "solving" }],
  ])("says the whole plan's Solve first while one runs over the node's plan, read off %s", (_how, more, session) => {
    // Every node above Branches per ZIP holds code and is built: only the
    // Solve holds it back.
    onTheStore({ branches: "load()", zips: "load_zips()", points: "points()", join: "join()" });
    mockCtx.mockReturnValue(ctx([builder({ ...AT_THE_PAUSE, zips: "validated" }, more, session), NODE_BUILDER], "nb-perZip"));
    render(<AgentDockOverlay />);
    expect(latest().solveNodeBlocker).toBe("The plan is being solved: Stop its Solve to Solve this node");
    expect(latest().solveNodeWaitsFor).toBeNull();
  });

  // The other way round: no Solve of the whole plan starts while a node of
  // it is solved on its own, by Solve this node (its job, as the listing or
  // this tab says it) or by its row's Solve (the listing's `validating`). The
  // dock hands the plan's chat the hold of its line's Solve. Review of
  // #1664's final round, finding 6.
  it.each([
    ["Solve this node on Branches per ZIP, its job as the listing names it", "listing"],
    ["Solve this node on Branches per ZIP, as this tab runs it", "this tab"],
    ["the row's Solve of Branches per ZIP", "row"],
  ])("holds the plan line's Solve while a node of the plan is solved on its own: %s", (_what, how) => {
    onTheStore({ branches: "load()", zips: "load_zips()", points: "points()", join: "join()" });
    const plan = how === "row" ? builder(AT_THE_PAUSE, { validating: { ref: "perZip", nodeId: "n-perZip" } }) : builder(AT_THE_PAUSE);
    const nodeBuilder =
      how === "listing" ? { ...NODE_BUILDER, liveJob: { executionId: "e2", status: "running", kind: "solve-node" } } : NODE_BUILDER;
    mockCtx.mockReturnValue({
      ...ctx([plan, nodeBuilder as AgentAttachment], "dfb"),
      solveNodeActivity: how === "this tab" ? { "nb-perZip": "Round 1: running the current code…" } : {},
    });
    render(<AgentDockOverlay />);
    expect(latest().planSolveHold).toBe("A node of this plan is being solved: wait for its Solve to end");
  });

  it("holds nothing of the plan line's Solve while no node of the plan is solved on its own", () => {
    onTheStore({ branches: "load()", zips: "load_zips()", points: "points()", join: "join()" });
    mockCtx.mockReturnValue(ctx([builder(AT_THE_PAUSE), NODE_BUILDER], "dfb"));
    render(<AgentDockOverlay />);
    expect(latest().planSolveHold ?? null).toBeNull();
  });

  // The last whole-plan Solve said Chicago ZIP boundaries waited for the
  // person's pick; the person picked and the loader's row's Solve built it
  // since. Review of #1664's round 2, finding 2.
  it.each([
    ["its state", { zips: "validated" }, {}],
    ["its run", { zips: "created" }, { nodeRuns: { "n-zips": "verified" } }],
  ])("holds nothing back for a loader its plan's ledger built, by %s, whatever the last whole-plan Solve said it waited for", (_how, states, session) => {
    onTheStore({ ...AT_THE_PAUSE_CODE, zips: "load_zips()" });
    mockCtx.mockReturnValue(
      ctx([builder({ ...AT_THE_PAUSE, ...states }, {}, session), NODE_BUILDER], "nb-perZip", {}, {
        dfb: [{ nodeId: "n-zips", kind: "dataset-selection" }],
      }),
    );
    render(<AgentDockOverlay />);
    expect(latest().solveNodeBlocker).toBeNull();
    expect(latest().solveNodeWaitsFor).toBeNull();
    expect(latest().upstream?.waitingForSource).toEqual([]);
  });

  it("hands the chat the same reading for its plan cards: the canvas's nodes and connections, and what waits for a source", () => {
    onTheStore(AT_THE_PAUSE_CODE);
    mockCtx.mockReturnValue(ctx([builder(AT_THE_PAUSE), NODE_BUILDER], "dfb"));
    render(<AgentDockOverlay />);
    const upstream = latest().upstream;
    expect(upstream?.waitingForSource).toEqual(["n-zips"]);
    expect(upstream?.nodes).toEqual(
      expect.arrayContaining([
        { id: "n-zips", name: "Chicago ZIP boundaries", runsCode: true, hasCode: false },
        { id: "n-points", name: "Branches as points", runsCode: true, hasCode: true },
        { id: "n-chart", name: "Branch count by ZIP", runsCode: false, hasCode: false },
      ]),
    );
    expect((upstream?.edges ?? []).map((e: { source: string; target: string }) => `${e.source}>${e.target}`)).toEqual(
      LINKS.map(([from, to]) => `n-${from}>n-${to}`),
    );
  });
});

describe("The chat shows the dock's reading", () => {
  /** The real chat panel, its props as the dock hands them. */
  const renderChat = (props: Record<string, unknown>) =>
    render(<RealChatPanel turns={[]} onSend={jest.fn()} onClose={jest.fn()} {...props} />, { wrapper: MemoryRouter });

  it("Solve this node's line says after which node it waits, its button held, both with the row's tooltip", () => {
    renderChat({
      attachment: NODE_BUILDER,
      onSolveNode: jest.fn(),
      solveNodeBlocker: "Upstream node Chicago ZIP boundaries waits for its source",
      solveNodeWaitsFor: "after Chicago ZIP boundaries",
    });
    const line = screen.getByRole("group", { name: "Solve this node" });
    const solve = within(line).getByRole("button", { name: "Solve this node" });
    expect(solve).toBeDisabled();
    expect(solve).toHaveAttribute("data-tooltip", "Upstream node Chicago ZIP boundaries waits for its source");
    expect(within(line).getByText("after Chicago ZIP boundaries")).toHaveAttribute(
      "data-tooltip",
      "Upstream node Chicago ZIP boundaries waits for its source",
    );
  });

  it("its plan card's rows read the canvas the dock hands it: a node filled by hand holds no row back", () => {
    // The ledger as the plan landed; every node above Branches per ZIP filled
    // by hand on the canvas.
    renderChat({
      attachment: builder({ branches: "created", zips: "created", points: "created", join: "approved", perZip: "created", chart: "created" }),
      turns: [PLAN_CARD],
      onSolvePlanNode: jest.fn(),
      upstream: canvasWith(["branches", "zips", "points", "join"]),
    });
    const perZip = row("perZip");
    expect(perZip).toHaveAttribute("data-curio-row-view", "solve");
    expect(within(perZip).getByRole("button", { name: "Solve node Branches per ZIP" })).toBeEnabled();
  });

  // The last whole-plan Solve said Chicago ZIP boundaries waited for the
  // person's pick (*solveWaiting*, which the chat hands its cards); the
  // person picked and the loader's row's Solve built it since. Review of
  // #1664's round 2, finding 2.
  it("its plan card's rows hold nothing back for a loader the ledger built, whatever the last whole-plan Solve said it waited for", () => {
    renderChat({
      attachment: builder({ ...AT_THE_PAUSE, zips: "validated" }),
      turns: [PLAN_CARD],
      onSolvePlanNode: jest.fn(),
      onRunPlanNode: jest.fn(),
      solveWaiting: [{ nodeId: "n-zips", kind: "dataset-selection" }],
      upstream: canvasWith(["branches", "zips", "points", "join"]),
    });
    expect(row("zips")).toHaveAttribute("data-curio-row-view", "done");
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "solve");
    expect(within(row("perZip")).getByRole("button", { name: "Solve node Branches per ZIP" })).toBeEnabled();
    expect(within(row("join")).queryByText("after Chicago ZIP boundaries")).toBeNull();
    expect(within(row("join")).getByRole("button", { name: "Run through node Branch in ZIP" })).toBeEnabled();
  });
});
