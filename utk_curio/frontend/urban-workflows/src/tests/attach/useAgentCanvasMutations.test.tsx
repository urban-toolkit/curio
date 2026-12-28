import React from "react";
import { render, act, waitFor } from "@testing-library/react";

const mockCreateCodeNode = jest.fn();
jest.mock("../../hook/useCode", () => ({
  useCode: () => ({ createCodeNode: mockCreateCodeNode }),
}));

const mockApplyNodeContent = jest.fn();
const mockApplyNodeSettings = jest.fn();
const mockOnEdgesChange = jest.fn();
const mockHandOverAlongEdges = jest.fn();
const mockApplyReviewedRemovals = jest.fn();
// The canvas's own node changes, a node an applied plan moves among them.
const mockOnNodesChange = jest.fn();
// #662: the canvas's scenarios, which an applied plan's join.
const mockSetScenarios = jest.fn();
const mockScenarios = {
  current: [] as Array<{ id: string; name: string; color: string; nodes: string[]; outcomes?: string[] }>,
};
// Whether the dataflow's doc binds the canvas.
const mockBound = { current: false };
// The dashboard's tiles: the pin in a node's header, a node's data, the
// canvas's edit, and the record of the outputs the tiles read.
const mockSetPinForDashboard = jest.fn();
const mockUpdateDataNode = jest.fn();
const mockMarkDirty = jest.fn();
const mockRecordOutputsSoon = jest.fn();
// The tags of a view an agent selected in, which the tab that asked writes.
const mockWriteAgentSelectionTags = jest.fn();
// The automatic run a widget value set in this tab asks for (useAutoRun).
const mockRequestAutoRun = jest.fn();
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    applyNodeContent: mockApplyNodeContent,
    applyNodeSettings: mockApplyNodeSettings,
    onEdgesChange: mockOnEdgesChange,
    handOverAlongEdges: mockHandOverAlongEdges,
    applyReviewedRemovals: mockApplyReviewedRemovals,
    onNodesChange: mockOnNodesChange,
    scenarios: mockScenarios.current,
    setScenarios: mockSetScenarios,
    dataflowDoc: { bound: () => mockBound.current },
    setPinForDashboard: mockSetPinForDashboard,
    updateDataNode: mockUpdateDataNode,
    markDirty: mockMarkDirty,
    recordOutputsSoon: mockRecordOutputsSoon,
    writeAgentSelectionTags: mockWriteAgentSelectionTags,
    requestAutoRun: mockRequestAutoRun,
  }),
}));

const mockFitViewWithMenuOffset = jest.fn();
jest.mock("../../utils/fitViewWithMenuOffset", () => ({
  fitViewWithMenuOffset: (...a: unknown[]) => mockFitViewWithMenuOffset(...a),
}));

const mockGetNodes = jest.fn(() => [] as Array<{ id: string; data?: Record<string, unknown> }>);
const mockGetEdges = jest.fn(() => [] as Array<{ id: string }>);
const mockSetCenter = jest.fn();
const mockGetZoom = jest.fn(() => 0.8);
jest.mock("reactflow", () => ({
  useReactFlow: () => ({
    getNodes: mockGetNodes,
    getEdges: mockGetEdges,
    setCenter: mockSetCenter,
    getZoom: mockGetZoom,
  }),
}));

// Declares the rest parameter the mock below spreads into it.
const mockRefreshPackageRegistry = jest.fn((..._a: unknown[]) => Promise.resolve());
jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: (...a: unknown[]) => mockRefreshPackageRegistry(...a),
}));

const mockGetCurrentProjectPackages = jest.fn((): ReadonlySet<string> | null => new Set(["curio.builtin@1"]));
const mockSetCurrentProjectPackages = jest.fn();
jest.mock("../../registry/projectPackagesStore", () => ({
  getCurrentProjectPackages: () => mockGetCurrentProjectPackages(),
  setCurrentProjectPackages: (p: Iterable<string>) => mockSetCurrentProjectPackages(p),
  // The node registry subscribes when it loads: the notebook view's layout
  // asks it which nodes are Vega-Lite charts (registry/vegaLiteNodes).
  subscribe: jest.fn(() => jest.fn()),
}));

import { useAgentCanvasMutations } from "../../components/agents/attach/useAgentCanvasMutations";
import {
  type AgentCanvasMutation,
  notifyAgentCanvasMutation,
  notifyAgentChangesLanded,
  subscribeAgentCanvasMutations,
} from "../../services/agents";
import { NODE as NODE_OF_THE_NETWORK, SAVE_ON, SAVE_UNDONE } from "../_support/networkChanges";

const Host: React.FC = () => {
  useAgentCanvasMutations();
  return null;
};

const NODE = {
  id: "server-minted-id",
  type: "curio.builtin/python-computation",
  content: "print('new')",
  goal: "sum it",
  x: 500,
  y: 60,
};

beforeEach(() => {
  jest.clearAllMocks();
  mockGetNodes.mockReturnValue([]);
  mockGetEdges.mockReturnValue([]);
  mockScenarios.current = [];
  mockBound.current = false;
});

describe("agentCanvasEvents", () => {
  it("notify reaches subscribers and unsubscribe stops delivery", () => {
    const seen: unknown[] = [];
    const off = subscribeAgentCanvasMutations((m) => seen.push(m));
    notifyAgentCanvasMutation({ kind: "node-content-applied", nodeId: "n1", content: "c" });
    off();
    notifyAgentCanvasMutation({ kind: "node-content-applied", nodeId: "n2", content: "c" });
    expect(seen).toEqual([{ kind: "node-content-applied", nodeId: "n1", content: "c" }]);
  });

  it("a landed change's mutations, one or a list, each reach subscribers marked landed; anything else is skipped", () => {
    const seen: unknown[] = [];
    const off = subscribeAgentCanvasMutations((m) => seen.push(m));
    const content = { kind: "node-content-applied", nodeId: "n1", content: "c" };
    const settings = { kind: "node-settings-applied", nodeId: "n2", settings: { widgets: { k: 2 } } };
    expect(notifyAgentChangesLanded(content)).toBe(1);
    expect(notifyAgentChangesLanded([settings, { kind: "no-such-kind" }, null, "text"])).toBe(1);
    expect(notifyAgentChangesLanded(undefined)).toBe(0);
    off();
    expect(seen).toEqual([{ ...content, landed: true }, { ...settings, landed: true }]);
  });

  it("a landed change this tab asked for, or whose Undo it pressed, says so", () => {
    const seen: unknown[] = [];
    const off = subscribeAgentCanvasMutations((m) => seen.push(m));
    const tiles = { kind: "dashboard-pins-applied", tiles: [{ id: "chart", dashboardPinned: true }] };
    expect(notifyAgentChangesLanded(tiles, true)).toBe(1);
    expect(notifyAgentChangesLanded(tiles)).toBe(1);
    expect(notifyAgentChangesLanded(tiles, true, true)).toBe(1);
    off();
    expect(seen).toEqual([
      { ...tiles, landed: true, byThisTab: true },
      { ...tiles, landed: true },
      { ...tiles, landed: true, byThisTab: true, undone: true },
    ]);
  });
});

describe("node-selection-applied (the View Analyst's view.select, and its Undo)", () => {
  const SELECTED = { kind: "node-selection-applied" as const, nodeId: "chart", view: "*", changeId: "change-1" };

  it.each([true, false])("only the tab that asked writes the view's tags, once (a canvas the doc binds: %s)", (bound) => {
    mockBound.current = bound;
    render(<Host />);
    act(() => {
      // Another member's ask, then this tab's.
      notifyAgentChangesLanded(SELECTED);
      notifyAgentChangesLanded(SELECTED, true);
    });
    expect(mockWriteAgentSelectionTags.mock.calls).toEqual([["chart", "*", "change-1", false]]);
    // The views take the entry from the doc: nothing is written on the canvas.
    expect(mockUpdateDataNode).not.toHaveBeenCalled();
    expect(mockApplyNodeSettings).not.toHaveBeenCalled();
    expect(mockMarkDirty).not.toHaveBeenCalled();
  });

  it("the Undo this tab pressed writes the tags as an Undo's, of the view it names", () => {
    mockBound.current = true;
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded({ ...SELECTED, view: "city" }, true, true);
    });
    expect(mockWriteAgentSelectionTags.mock.calls).toEqual([["chart", "city", "change-1", true]]);
  });
});

describe("a landed change: the doc brings it to a canvas it binds; a canvas no doc binds takes it here", () => {
  const PLAN = {
    kind: "graph-created" as const,
    planId: "landed-plan",
    nodes: [{ id: "ga", type: "curio.builtin/python-computation", content: "", goal: "Load", x: 500, y: 60 }],
    edges: [{ id: "e1", source: "ga", target: "old" }],
    removedNodeIds: ["victim"],
    removedEdgeIds: ["e0"],
  };

  it("on a canvas the doc binds, nothing is written again: no node, no settings, no removal, no connection", () => {
    mockBound.current = true;
    mockGetNodes.mockReturnValue([{ id: "victim" }, { id: "old" }]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded([
        { kind: "node-created", node: NODE },
        { kind: "node-settings-applied", nodeId: "pool", settings: { widgets: { k: 1 } } },
        { kind: "plan-removals", planId: "undo:c1", removedNodeIds: ["victim"], removedEdgeIds: [] },
        PLAN,
      ]);
    });
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
    expect(mockApplyNodeSettings).not.toHaveBeenCalled();
    expect(mockApplyReviewedRemovals).not.toHaveBeenCalled();
    expect(mockOnEdgesChange).not.toHaveBeenCalled();
    // The doc's new connections reach the canvas through onConnect, which
    // hands over what their sources hold: nothing is handed over here too.
    expect(mockHandOverAlongEdges).not.toHaveBeenCalled();
    expect(mockSetScenarios).not.toHaveBeenCalled();
  });

  it("on a canvas the doc binds, a landed plan still frames the view, and code still files its entry", () => {
    jest.useFakeTimers();
    try {
      mockBound.current = true;
      render(<Host />);
      act(() => {
        notifyAgentChangesLanded(PLAN);
        notifyAgentChangesLanded({ kind: "node-content-applied", nodeId: "n1", content: "x = 1", agent: "Node Builder" });
      });
      act(() => {
        jest.runAllTimers();
      });
      expect(mockFitViewWithMenuOffset).toHaveBeenCalledTimes(1);
      // applyNodeContent's own bound branch files only the node's entry.
      expect(mockApplyNodeContent).toHaveBeenCalledWith("n1", "x = 1", "Node Builder");
    } finally {
      jest.useRealTimers();
    }
  });

  it("on a canvas the doc binds, the tab whose chat asked runs what the agent's widget values change, as a value set here runs it; another tab runs nothing", () => {
    mockBound.current = true;
    mockGetNodes.mockReturnValue([{ id: "chart", data: { nodeType: "curio.builtin/python-computation" } }]);
    render(<Host />);
    const values = { kind: "node-settings-applied" as const, nodeId: "chart", settings: { widgets: { factor: 7 } } };
    act(() => {
      // Another tab's: the doc brings the values and leaves the node out of date.
      notifyAgentChangesLanded(values);
      // The asking tab's, of a setting that is no widget's value: nothing to run.
      notifyAgentChangesLanded(
        { kind: "node-settings-applied", nodeId: "chart", settings: { dataPool: { insideChart: "and" } } },
        true,
      );
    });
    expect(mockRequestAutoRun).not.toHaveBeenCalled();
    act(() => {
      notifyAgentChangesLanded(values, true);
    });
    expect(mockRequestAutoRun).toHaveBeenCalledTimes(1);
    expect(mockRequestAutoRun).toHaveBeenCalledWith(["chart"]);
    // The values came through the doc: nothing is written again here.
    expect(mockApplyNodeSettings).not.toHaveBeenCalled();
  });

  it("on a canvas no doc binds (a hosted guest's), a landed change is taken as any bridge event is", () => {
    mockGetNodes.mockReturnValue([{ id: "victim" }, { id: "old" }]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded({ kind: "node-created", node: NODE });
      notifyAgentChangesLanded({ kind: "node-settings-applied", nodeId: "pool", settings: { widgets: { k: 1 } } });
      notifyAgentChangesLanded(PLAN);
    });
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.builtin/python-computation", expect.objectContaining({ nodeId: "server-minted-id" }),
    );
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.builtin/python-computation", expect.objectContaining({ nodeId: "ga" }),
    );
    expect(mockApplyNodeSettings).toHaveBeenCalledWith("pool", { widgets: { k: 1 } });
    expect(mockApplyReviewedRemovals).toHaveBeenCalledWith(["victim"], ["e0"]);
    expect(mockOnEdgesChange.mock.calls[0][0][0].item).toMatchObject({ id: "e1", source: "ga", target: "old" });
    // Its connection hands over what its source holds, as a drawn one does.
    expect(mockHandOverAlongEdges.mock.calls[0][0]).toEqual(
      mockOnEdgesChange.mock.calls[0][0].map((change: any) => change.item),
    );
  });

  it("a bridge event that is no landed change is taken even on a canvas the doc binds (an applied install)", () => {
    mockBound.current = true;
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(1);
  });
});

describe("useAgentCanvasMutations (the apply→canvas bridge, dev/48 §3.3 + dev/51)", () => {
  it("node-created inserts through the existing factory with the SERVER id", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    expect(mockCreateCodeNode).toHaveBeenCalledWith("curio.builtin/python-computation", {
      nodeId: "server-minted-id",
      code: "print('new')",
      goal: "sum it",
      position: { x: 500, y: 60 },
    });
    // No registry writes for an existing template.
    expect(mockRefreshPackageRegistry).not.toHaveBeenCalled();
    expect(mockSetCurrentProjectPackages).not.toHaveBeenCalled();
  });

  it("centers the viewport on the created node at the current zoom (dev/51 defect 1)", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    expect(mockSetCenter).toHaveBeenCalledWith(675, 160, { zoom: 0.8, duration: 400 });
  });

  it("a node that arrives connected brings its connections, as a plan's nodes do, and is centered", () => {
    mockGetNodes.mockReturnValue([{ id: "parks" }, { id: "trees" }]);
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "node-created",
        node: NODE,
        edges: [
          { id: "e-parks", source: "parks", target: "server-minted-id", sourceHandle: "out", targetHandle: "in" },
          { id: "e-trees", source: "trees", target: "server-minted-id", sourceHandle: "out", targetHandle: "in_1" },
        ],
      }),
    );
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(1);
    const added = mockOnEdgesChange.mock.calls[0][0].map((change: any) => change.item);
    expect(added).toMatchObject([
      { id: "e-parks", source: "parks", target: "server-minted-id", sourceHandle: "out", targetHandle: "in", data: {} },
      { id: "e-trees", source: "trees", target: "server-minted-id", sourceHandle: "out", targetHandle: "in_1", data: {} },
    ]);
    // Each hands over what its source holds, as a drawn connection does.
    expect(mockHandOverAlongEdges).toHaveBeenCalledTimes(1);
    expect(mockHandOverAlongEdges.mock.calls[0][0]).toEqual(added);
    expect(mockSetCenter).toHaveBeenCalledTimes(1);
  });

  it("a node nothing feeds draws no connection", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    expect(mockOnEdgesChange).not.toHaveBeenCalled();
    expect(mockHandOverAlongEdges).not.toHaveBeenCalled();
  });

  it("a double event is a no-op when the node already exists live", () => {
    mockGetNodes.mockReturnValue([{ id: "server-minted-id" }]);
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
  });

  it("a re-fired event before the store syncs is a no-op (dev/51 defect 3)", () => {
    // The store never reports the node (sync lag) — the processed-ids ref
    // must still stop the second insert.
    mockGetNodes.mockReturnValue([]);
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(1);
  });

  // dev/105 A4: a package.install apply that carries no notes enlists a
  // package and places nothing: the bridge event carries NO nodes. The
  // handler must still add the store entry and pulse the registry (so a later
  // node of the package paints as itself) and do nothing else.
  it("package-nodes-created with no nodes updates store + registry, inserts and centers nothing", async () => {
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "package-nodes-created",
        artifactDigest: "p-install",
        packageDir: "curio.notes@1",
        nodes: [],
      }),
    );
    await waitFor(() => expect(mockRefreshPackageRegistry).toHaveBeenCalledTimes(1));
    const stored = mockSetCurrentProjectPackages.mock.calls[0][0] as string[];
    expect(Array.from(stored)).toEqual(["curio.builtin@1", "curio.notes@1"]);
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
    expect(mockSetCenter).not.toHaveBeenCalled();
  });

  it("node-content-applied routes through FlowProvider.applyNodeContent (dev/51 defect 2)", () => {
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "node-content-applied",
        nodeId: "n1",
        content: "print(2)",
      }),
    );
    expect(mockApplyNodeContent).toHaveBeenCalledWith("n1", "print(2)");
  });

  it("node-content-applied hands on the name of the agent that wrote the content, which the node's entry is named after", () => {
    render(<Host />);
    const applied = { kind: "node-content-applied" as const, nodeId: "n1", content: "print(2)", agent: "Node Builder" };
    act(() => notifyAgentCanvasMutation(applied));
    expect(mockApplyNodeContent).toHaveBeenCalledWith("n1", "print(2)", "Node Builder");
  });

  it("node-settings-applied routes through FlowProvider.applyNodeSettings, which hands each to the node's own setter", () => {
    render(<Host />);
    const settings = { dataPool: { betweenCharts: "MERGE_AND" }, widgets: { combine: "max" } };
    act(() => notifyAgentCanvasMutation({ kind: "node-settings-applied", nodeId: "pool", settings }));
    expect(mockApplyNodeSettings).toHaveBeenCalledTimes(1);
    expect(mockApplyNodeSettings).toHaveBeenCalledWith("pool", settings);
    // A settings change is no content change, and inserts no node.
    expect(mockApplyNodeContent).not.toHaveBeenCalled();
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
  });
});

describe("graph-created (dev/52 — a whole applied plan)", () => {
  const GRAPH = {
    kind: "graph-created" as const,
    planId: "plan-1",
    nodes: [
      { id: "ga", type: "curio.builtin/python-computation", content: "", goal: "Load — l", x: 500, y: 60 },
      { id: "gb", type: "curio.builtin/python-computation", content: "", goal: "Analyze — a", x: 920, y: 60 },
    ],
    edges: [{ id: "e1", source: "ga", target: "gb" }],
  };

  it("bulk-inserts nodes and edges through the provider paths, then fits", async () => {
    jest.useFakeTimers();
    try {
      render(<Host />);
      act(() => notifyAgentCanvasMutation(GRAPH));
      expect(mockCreateCodeNode).toHaveBeenCalledTimes(2);
      expect(mockCreateCodeNode).toHaveBeenCalledWith(
        "curio.builtin/python-computation",
        expect.objectContaining({ nodeId: "ga", position: { x: 500, y: 60 } }),
      );
      const changes = mockOnEdgesChange.mock.calls[0][0];
      expect(changes).toHaveLength(1);
      expect(changes[0].type).toBe("add");
      expect(changes[0].item).toMatchObject({ id: "e1", source: "ga", target: "gb" });
      // dev/58: the edge components read display flags off `data` — the
      // bridge must always provide it (loadTrill parity), or the first
      // render of the inserted edge crashes the canvas.
      expect(changes[0].item.data).toEqual({});
      // The edges inserted are the ones whose sources hand over what they
      // hold, as along a drawn connection.
      expect(mockHandOverAlongEdges).toHaveBeenCalledTimes(1);
      expect(mockHandOverAlongEdges.mock.calls[0][0]).toEqual(changes.map((change: any) => change.item));
      act(() => {
        jest.runAllTimers();
      });
      expect(mockFitViewWithMenuOffset).toHaveBeenCalled();
      // No single-node centering for a graph — it gets a fit instead.
      expect(mockSetCenter).not.toHaveBeenCalled();
    } finally {
      jest.useRealTimers();
    }
  });

  it("is idempotent per plan id", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation(GRAPH));
    act(() => notifyAgentCanvasMutation(GRAPH));
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(2); // not 4
  });

  // A canvas holds part of the plan already, as one that took a replay does.
  it("adds no node or connection the canvas holds already", () => {
    mockGetNodes.mockReturnValue([{ id: "ga" }, { id: "gb" }]);
    mockGetEdges.mockReturnValue([{ id: "e1" }]);
    render(<Host />);
    act(() => notifyAgentCanvasMutation({
      ...GRAPH,
      planId: "plan-partly-there",
      edges: [...GRAPH.edges, { id: "e2", source: "gb", target: "ga" }],
    }));
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
    const changes = mockOnEdgesChange.mock.calls[0][0];
    expect(changes.map((change: any) => change.item.id)).toEqual(["e2"]);
    // Only the connection added hands over; the one held already did.
    expect(mockHandOverAlongEdges.mock.calls[0][0]).toEqual(changes.map((change: any) => change.item));
  });

  it("passes the apply's explicit handles through (input circles, dev/67-3)", () => {
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        ...GRAPH,
        planId: "plan-handles",
        edges: [
          { id: "e-m", source: "ga", target: "gm", sourceHandle: "out", targetHandle: "in_1" },
          { id: "e-plain", source: "ga", target: "gb" },
        ],
      }),
    );
    const changes = mockOnEdgesChange.mock.calls[0][0];
    // The input circle survives; handle-less edges keep loadTrill defaults.
    expect(changes[0].item).toMatchObject({ id: "e-m", targetHandle: "in_1", sourceHandle: "out" });
    expect(changes[1].item).toMatchObject({ id: "e-plain", targetHandle: "in", sourceHandle: "out" });
  });

  it("materializes an Interaction edge as bidirectional on in/out handles (dev/112)", () => {
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "graph-created",
        planId: "plan-ix",
        nodes: [],
        edges: [
          { id: "ix", source: "gv", target: "gp", sourceHandle: "in/out", targetHandle: "in/out", type: "Interaction" },
          { id: "dx", source: "ga", target: "gb" },
        ],
      }),
    );
    const changes = mockOnEdgesChange.mock.calls[0][0];
    expect(changes[0].item).toMatchObject({
      id: "ix", sourceHandle: "in/out", targetHandle: "in/out",
      type: "BIDIRECTIONAL_EDGE", markerStart: { type: "arrow" }, markerEnd: { type: "arrow" },
    });
    expect(changes[1].item).toMatchObject({ id: "dx", type: "UNIDIRECTIONAL_EDGE", sourceHandle: "out", targetHandle: "in" });
    expect(changes[1].item.markerStart).toBeUndefined();
  });

  it("keeps the interaction handles an applied Interaction edge names, a view's among them, as a load does", () => {
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "graph-created",
        planId: "plan-views",
        nodes: [],
        edges: [
          { id: "vx", source: "gm", target: "gp", sourceHandle: "in/out@heights", targetHandle: "in/out", type: "Interaction" },
          { id: "bx", source: "gm", target: "gq", type: "Interaction" },
        ],
      }),
    );
    const changes = mockOnEdgesChange.mock.calls[0][0];
    expect(changes[0].item).toMatchObject({
      id: "vx", sourceHandle: "in/out@heights", targetHandle: "in/out", type: "BIDIRECTIONAL_EDGE",
    });
    // An edge that names no handle gets a node's own at each end.
    expect(changes[1].item).toMatchObject({ id: "bx", sourceHandle: "in/out", targetHandle: "in/out", type: "BIDIRECTIONAL_EDGE" });
  });

  it("skips nodes already live (partial replays)", () => {
    mockGetNodes.mockReturnValue([{ id: "ga" }]);
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ ...GRAPH, planId: "plan-2" }));
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(1);
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.builtin/python-computation",
      expect.objectContaining({ nodeId: "gb" }),
    );
  });
});

describe("#662: a plan's widgets, copies and scenarios reach the live canvas", () => {
  const COPY = {
    id: "copy-id",
    type: "curio.builtin/python-computation",
    content: "",
    goal: "Shadows: shadow lengths",
    x: 500,
    y: 460,
    metadata: {
      widgets: [{ name: "height_factor", type: "number", default: 1, value: 2 }],
      copiedFrom: ["original-id"],
    },
  };
  const SAVED = [
    { id: "s-real", name: "Real heights", color: "#3567c7", nodes: ["original-id"] },
    { id: "s-tall", name: "Twice as tall", color: "#e86a3c", nodes: ["copy-id"] },
  ];

  it("a created node carries its widgets and a copy its lineage into the factory, as a load reads them", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: COPY }));
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.builtin/python-computation",
      expect.objectContaining({
        nodeId: "copy-id",
        widgets: [{ name: "height_factor", type: "number", default: 1, value: 2 }],
        copiedFrom: ["original-id"],
      }),
    );
  });

  it("a node without them gets neither (regression)", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    const options = mockCreateCodeNode.mock.calls[0][1];
    expect("widgets" in options).toBe(false);
    expect("copiedFrom" in options).toBe(false);
  });

  it("a created Spatial Join carries its code and its operation and output, its widgets, into the factory", () => {
    const code = "from spatial_join import spatial_join\n\n"
      + "return spatial_join(input_0, input_1, operation=[!! operation !!], output=[!! output !!])\n";
    const widgets = [
      {
        name: "operation", type: "choice", label: "Operation", default: "intersects", value: "within",
        options: {
          choices: ["intersects", "within", "contains", "touches", "overlaps", "crosses", "nearest"], display: "dropdown",
        },
      },
      {
        name: "output", type: "choice", label: "Output", default: "pairs", value: "counts",
        options: { choices: ["pairs", "counts"], display: "dropdown" },
      },
    ];
    const join = {
      id: "join-id", type: "curio.builtin/spatial-join", content: code, goal: "Labels per neighborhood",
      x: 500, y: 60, metadata: { widgets },
    };
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: join }));
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.builtin/spatial-join",
      expect.objectContaining({ nodeId: "join-id", code, widgets }),
    );
    expect("spatialJoin" in mockCreateCodeNode.mock.calls[0][1]).toBe(false);
    // A node that still carries the join's old setting hands the factory none of it.
    const old = { ...join, id: "old-join-id", metadata: { spatialJoin: { predicate: "within", output: "counts" } } };
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: old as never }));
    expect(mockCreateCodeNode.mock.calls[1][1].nodeId).toBe("old-join-id");
    expect("spatialJoin" in mockCreateCodeNode.mock.calls[1][1]).toBe(false);
  });

  // A created Data Pool and Simple View. A member that names no mode is
  // dropped, as loadTrill drops it (dataPoolFromSpec).
  const POOL = {
    id: "pool-id", type: "curio.builtin/data-pool", content: "", goal: "Picked photos", x: 500, y: 60,
    metadata: { dataPool: { insideChart: "MERGE_(AND)", betweenCharts: "MERGE_AND" } },
  };
  const VIEW = {
    id: "view-id", type: "curio.builtin/vis-simple", content: "", goal: "Overlays", x: 920, y: 60,
    metadata: { simpleVis: { imageColumn: "overlay_url" } },
  };

  function expectPoolAndViewSettings() {
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.builtin/data-pool",
      expect.objectContaining({ nodeId: "pool-id", dataPool: { betweenCharts: "MERGE_AND" } }),
    );
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.builtin/vis-simple",
      expect.objectContaining({ nodeId: "view-id", simpleVis: { imageColumn: "overlay_url" } }),
    );
  }

  it("a created Data Pool carries its modes, and a Simple View its image column, into the factory as a load reads them", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: POOL as never }));
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: VIEW as never }));
    expectPoolAndViewSettings();
    // A node that sets neither gets neither: the pool starts at Overwrite and
    // the view shows every image column.
    act(() => notifyAgentCanvasMutation({ kind: "node-created", node: NODE }));
    const options = mockCreateCodeNode.mock.calls[2][1];
    expect("dataPool" in options).toBe(false);
    expect("simpleVis" in options).toBe(false);
  });

  it("a whole applied plan's Data Pool and Simple View carry them too", () => {
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "graph-created", planId: "plan-settings", nodes: [POOL, VIEW] as never, edges: [],
      }),
    );
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(2);
    expectPoolAndViewSettings();
  });

  it("graph-created joins the plan's saved scenarios after the canvas's own", () => {
    const own = { id: "s-own", name: "Baseline", color: "#2f8f4a", nodes: ["n0"] };
    mockScenarios.current = [own];
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "graph-created", planId: "plan-scn", nodes: [COPY], edges: [], scenarios: SAVED,
      }),
    );
    expect(mockSetScenarios).toHaveBeenCalledWith([own, ...SAVED]);
  });

  it("graph-created joins them once: one already on the canvas is not added twice", () => {
    mockScenarios.current = [SAVED[0]];
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({ kind: "graph-created", planId: "plan-once", nodes: [], edges: [], scenarios: SAVED }),
    );
    expect(mockSetScenarios).toHaveBeenCalledWith(SAVED);
  });

  it("a plan that saves no scenario leaves the canvas's alone (regression)", () => {
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "graph-created", planId: "plan-none", nodes: [], edges: [] }));
    expect(mockSetScenarios).not.toHaveBeenCalled();
  });

  it("a plan that saves no scenario and takes none away lands on a canvas whose context holds no scenarios", () => {
    // A canvas whose operations are stood in for, as the bridge's integration
    // suite stands them in, holds no scenarios list.
    mockScenarios.current = undefined as never;
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "graph-created", planId: "plan-bare", nodes: [COPY], edges: [] }));
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(1);
    expect(mockSetScenarios).not.toHaveBeenCalled();
  });
});

describe("graph-created removals (dev/59)", () => {
  const REVISION = {
    kind: "graph-created" as const,
    planId: "rev-1",
    nodes: [
      { id: "new-a", type: "curio.builtin/python-computation", content: "", goal: "New — n", x: 500, y: 60 },
    ],
    edges: [{ id: "e-new", source: "new-a", target: "cleaner" }],
    removedNodeIds: ["old-loader"],
    removedEdgeIds: ["edge-1"],
  };

  it("applies removals through the REVIEWED path (nodes + edges in one call) BEFORE inserts", () => {
    // dev/62: victims and their cascade leave together — never through the
    // guarded manual path, which would refuse every connected victim.
    const order: string[] = [];
    mockGetNodes.mockReturnValue([{ id: "old-loader" }, { id: "cleaner" }]);
    mockApplyReviewedRemovals.mockImplementation(() => order.push("remove"));
    mockCreateCodeNode.mockImplementation(() => order.push("insert"));
    render(<Host />);
    act(() => notifyAgentCanvasMutation(REVISION));
    expect(mockApplyReviewedRemovals).toHaveBeenCalledWith(["old-loader"], ["edge-1"]);
    expect(order.indexOf("remove")).toBeLessThan(order.indexOf("insert"));
  });

  it("already-absent victims are filtered from the call (user deleted them live)", () => {
    mockGetNodes.mockReturnValue([{ id: "cleaner" }]); // victim already gone
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ ...REVISION, planId: "rev-2" }));
    // The edge cascade still routes through the reviewed path (it no-ops on
    // absent edges internally); the gone victim never reappears in the call.
    expect(mockApplyReviewedRemovals).toHaveBeenCalledWith([], ["edge-1"]);
    expect(mockCreateCodeNode).toHaveBeenCalledTimes(1);
  });

  it("additive payloads never touch the removal machinery (regression)", () => {
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "graph-created",
        planId: "rev-3",
        nodes: REVISION.nodes,
        edges: [],
      }),
    );
    expect(mockApplyReviewedRemovals).not.toHaveBeenCalled();
  });
});

describe("plan-removals (a node an agent added, undone)", () => {
  const removals = (planId: string): AgentCanvasMutation => ({
    kind: "plan-removals",
    planId,
    removedNodeIds: ["old-loader"],
    removedEdgeIds: ["edge-1"],
  });

  it("removes the node and its connections through the reviewed path, as graph-created does", () => {
    mockGetNodes.mockReturnValue([{ id: "old-loader" }, { id: "cleaner" }]);
    render(<Host />);
    act(() => notifyAgentCanvasMutation(removals("undo:c1")));
    expect(mockApplyReviewedRemovals).toHaveBeenCalledWith(["old-loader"], ["edge-1"]);
    // Nothing is inserted.
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
  });

  it("leaves out a node already gone, and removes once per Undo", () => {
    mockGetNodes.mockReturnValue([{ id: "cleaner" }]); // the user deleted it live
    render(<Host />);
    act(() => notifyAgentCanvasMutation(removals("undo:c2")));
    act(() => notifyAgentCanvasMutation(removals("undo:c2")));
    expect(mockApplyReviewedRemovals).toHaveBeenCalledTimes(1);
    expect(mockApplyReviewedRemovals).toHaveBeenCalledWith([], ["edge-1"]);
  });

  it("an Undo of a scenario's copy takes the copy's scenario off the canvas with its nodes, and leaves the others", () => {
    const kept = { id: "s-own", name: "Baseline", color: "#2f8f4a", nodes: ["n0"] };
    const copied = { id: "s-copy", name: "Scenario 1", color: "#3567c7", nodes: ["old-loader"] };
    mockScenarios.current = [kept, copied];
    mockGetNodes.mockReturnValue([{ id: "old-loader" }, { id: "n0" }]);
    render(<Host />);
    act(() =>
      notifyAgentCanvasMutation({
        kind: "plan-removals", planId: "undo:c3", removedNodeIds: ["old-loader"], removedEdgeIds: ["edge-1"],
        removedScenarioIds: ["s-copy"],
      }),
    );
    expect(mockApplyReviewedRemovals).toHaveBeenCalledWith(["old-loader"], ["edge-1"]);
    expect(mockSetScenarios).toHaveBeenCalledTimes(1);
    expect(mockSetScenarios).toHaveBeenCalledWith([kept]);
  });

  it("an Undo that takes no scenario away leaves the canvas's scenarios alone", () => {
    mockScenarios.current = [{ id: "s-own", name: "Baseline", color: "#2f8f4a", nodes: ["n0"] }];
    render(<Host />);
    act(() => notifyAgentCanvasMutation(removals("undo:c4")));
    expect(mockSetScenarios).not.toHaveBeenCalled();
  });
});

describe("the Undo of a plan that only filled a scenario's outcomes, on a canvas no doc binds", () => {
  // The plan's connection to "plot" filled the copy's empty outcomes; its
  // Undo takes the connection away and hands back the copy's outcomes alone.
  const own = { id: "s-own", name: "Baseline", color: "#2f8f4a", nodes: ["n0"], outcomes: ["plot"] };
  const copied = { id: "s-copy", name: "Scenario 1", color: "#3567c7", nodes: ["n1"], outcomes: ["plot"] };
  const undo = (planId: string): AgentCanvasMutation => ({
    kind: "graph-created",
    planId,
    nodes: [],
    edges: [],
    removedNodeIds: [],
    removedEdgeIds: ["e-plot"],
    scenarioOutcomes: { "s-copy": [] },
  });

  it("empties the copy's outcomes and keeps another scenario renamed after the plan", () => {
    const renamed = { ...own, name: "Baseline at noon" };
    mockScenarios.current = [renamed, copied];
    render(<Host />);
    act(() => notifyAgentCanvasMutation(undo("undo:c5")));
    expect(mockApplyReviewedRemovals).toHaveBeenCalledWith([], ["e-plot"]);
    expect(mockSetScenarios).toHaveBeenCalledTimes(1);
    expect(mockSetScenarios).toHaveBeenCalledWith([renamed, { ...copied, outcomes: [] }]);
  });

  it("empties the copy's outcomes and keeps the copy's own name, given after the plan", () => {
    const renamed = { ...copied, name: "Taller tower" };
    mockScenarios.current = [own, renamed];
    render(<Host />);
    act(() => notifyAgentCanvasMutation(undo("undo:c6")));
    expect(mockSetScenarios).toHaveBeenCalledTimes(1);
    expect(mockSetScenarios).toHaveBeenCalledWith([own, { ...renamed, outcomes: [] }]);
  });
});

describe("a plan that only fills a scenario's outcomes, landing on a canvas no doc binds", () => {
  // The plan's step connects the copy to "plot", which fills the copy's
  // empty outcomes: the step hands that list alone, by the copy's id.
  const own = { id: "s-own", name: "Baseline", color: "#2f8f4a", nodes: ["n0"], outcomes: ["plot"] };
  const copied = { id: "s-copy", name: "Scenario 1", color: "#3567c7", nodes: ["n1"], outcomes: [] as string[] };

  it("fills the copy's outcomes and keeps the name given to the copy here, which no save wrote yet", () => {
    const renamed = { ...copied, name: "Taller tower" };
    mockScenarios.current = [own, renamed];
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded({
        kind: "graph-created",
        planId: "plan-fill",
        step: 0,
        nodes: [],
        edges: [{ id: "e-plot", source: "n1", target: "plot" }],
        scenarioOutcomes: { "s-copy": ["plot"] },
      });
    });
    expect(mockOnEdgesChange.mock.calls[0][0][0].item).toMatchObject({ id: "e-plot", source: "n1", target: "plot" });
    expect(mockSetScenarios).toHaveBeenCalledTimes(1);
    expect(mockSetScenarios).toHaveBeenCalledWith([own, { ...renamed, outcomes: ["plot"] }]);
  });
});

describe("a plan that takes nodes on the canvas into a scenario's box, on a canvas no doc binds", () => {
  // The plan's last step puts "height", a node on the canvas already, in the
  // copy's box and moves it below the box's nodes; its Undo moves it back.
  const moving = (planId: string, step?: number): AgentCanvasMutation => ({
    kind: "graph-created",
    planId,
    ...(typeof step === "number" ? { step } : {}),
    nodes: [],
    edges: [],
    movedNodes: [
      { id: "height", x: 1290, y: 2680 },
      { id: "gone", x: 0, y: 0 },
    ],
  });

  it("moves each node it took to its place in the box, through the canvas's own node changes; the doc moves it on a canvas it binds", () => {
    mockGetNodes.mockReturnValue([{ id: "height" }, { id: "n1" }]);
    render(<Host />);
    // On a canvas the doc binds, the doc brings the move: nothing moves here.
    mockBound.current = true;
    act(() => {
      notifyAgentChangesLanded(moving("plan-bound", 0));
    });
    expect(mockOnNodesChange).not.toHaveBeenCalled();
    mockBound.current = false;
    act(() => {
      notifyAgentChangesLanded(moving("plan-take", 0));
    });
    // A node no longer on the canvas is not moved.
    expect(mockOnNodesChange).toHaveBeenCalledTimes(1);
    expect(mockOnNodesChange).toHaveBeenCalledWith([
      { type: "position", id: "height", position: { x: 1290, y: 2680 } },
    ]);
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
  });

  it("the plan's Undo moves each back to where it was, and a plan that takes no node moves none", () => {
    mockGetNodes.mockReturnValue([{ id: "height" }]);
    render(<Host />);
    act(() => notifyAgentCanvasMutation({ kind: "graph-created", planId: "plan-still", nodes: [], edges: [] }));
    expect(mockOnNodesChange).not.toHaveBeenCalled();
    act(() =>
      notifyAgentCanvasMutation({
        kind: "graph-created",
        planId: "undo:c7",
        nodes: [],
        edges: [],
        removedNodeIds: [],
        removedEdgeIds: [],
        movedNodes: [{ id: "height", x: 6020, y: 900 }],
      }),
    );
    expect(mockOnNodesChange).toHaveBeenCalledTimes(1);
    expect(mockOnNodesChange).toHaveBeenCalledWith([
      { type: "position", id: "height", position: { x: 6020, y: 900 } },
    ]);
  });
});

describe("package-nodes-created (dev/90 A11 — the live Apply crash)", () => {
  const PKG_NODE = {
    id: "note-1",
    type: "curio.postits/note@1",
    content: "# Findings",
    x: 10,
    y: 20,
    title: "Note",
    metadata: { appearance: { backgroundColor: "#fef3c0" } },
  };

  it("registry-before-canvas with a Set-backed store (`.has`, never `.includes`)", async () => {
    mockGetCurrentProjectPackages.mockReturnValue(new Set(["curio.builtin@1"]));
    render(<Host />);
    act(() => {
      notifyAgentCanvasMutation({
        kind: "package-nodes-created",
        artifactDigest: "digest-1",
        packageDir: "curio.postits@1",
        nodes: [PKG_NODE],
      });
    });
    await waitFor(() => expect(mockCreateCodeNode).toHaveBeenCalled());
    // The store gained the dir — spread over the SET (the live crash was
    // `.includes` on this exact value).
    expect(mockSetCurrentProjectPackages).toHaveBeenCalledWith(
      ["curio.builtin@1", "curio.postits@1"]);
    // Registry pulse strictly BEFORE the insert.
    expect(mockRefreshPackageRegistry.mock.invocationCallOrder[0])
      .toBeLessThan(mockCreateCodeNode.mock.invocationCallOrder[0]);
    // Appearance + title rode the typed round-trip into the factory.
    expect(mockCreateCodeNode).toHaveBeenCalledWith(
      "curio.postits/note@1",
      expect.objectContaining({
        appearance: { backgroundColor: "#fef3c0" },
        title: "Note",
      }),
    );
  });

  it("idempotent per artifact digest and deduped store writes", async () => {
    mockGetCurrentProjectPackages.mockReturnValue(new Set(["curio.postits@1"]));
    render(<Host />);
    act(() => {
      notifyAgentCanvasMutation({
        kind: "package-nodes-created",
        artifactDigest: "digest-2",
        packageDir: "curio.postits@1",
        nodes: [],
      });
    });
    await waitFor(() => expect(mockRefreshPackageRegistry).toHaveBeenCalledTimes(1));
    // Already-present dir: no store write at all.
    expect(mockSetCurrentProjectPackages).not.toHaveBeenCalled();
    // Re-fired event with the same digest: fully ignored.
    act(() => {
      notifyAgentCanvasMutation({
        kind: "package-nodes-created",
        artifactDigest: "digest-2",
        packageDir: "curio.postits@1",
        nodes: [],
      });
    });
    expect(mockRefreshPackageRegistry).toHaveBeenCalledTimes(1);
  });
});

describe("dashboard-pins-applied (the View Analyst's dashboard.write, and its Undo)", () => {
  /** The live nodes, each with its data, as React Flow holds them. */
  const liveNodes = (nodes: Array<{ id: string; data: Record<string, unknown> }>) => {
    mockGetNodes.mockReturnValue(nodes);
  };
  /** A pin of the chart, placed and sized, and an unpin of the map. */
  const TILES = {
    kind: "dashboard-pins-applied" as const,
    tiles: [
      { id: "chart", dashboardPinned: true, dashboardX: 0, dashboardY: 0, dashboardWidth: 640, dashboardHeight: 420 },
      { id: "map", dashboardPinned: false },
    ],
  };

  it("on a canvas no doc binds, each tile takes its place and size, then its pin as the pin in its header takes it", () => {
    liveNodes([
      { id: "chart", data: { nodeId: "chart", dashboardX: 5, dashboardY: 5 } },
      { id: "map", data: { nodeId: "map", dashboardPinned: true } },
    ]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded(TILES);
    });
    expect(mockUpdateDataNode.mock.calls).toEqual([
      ["chart", { nodeId: "chart", dashboardX: 0, dashboardY: 0, dashboardWidth: 640, dashboardHeight: 420 }],
    ]);
    // The pin's own setter records the outputs the tiles read, on the owner's canvas alone.
    expect(mockSetPinForDashboard.mock.calls).toEqual([["chart", true], ["map", false]]);
    expect(mockMarkDirty).toHaveBeenCalledTimes(1);
    expect(mockRecordOutputsSoon).not.toHaveBeenCalled();
  });

  it("on a canvas no doc binds, an Undo's null takes the field out of the node again", () => {
    liveNodes([{ id: "chart", data: { nodeId: "chart", dashboardPinned: true, dashboardX: 0, dashboardY: 0 } }]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded(
        { kind: "dashboard-pins-applied", tiles: [{ id: "chart", dashboardPinned: null, dashboardX: null, dashboardY: null }] },
        true,
      );
    });
    expect(mockUpdateDataNode.mock.calls).toEqual([["chart", { nodeId: "chart", dashboardPinned: true }]]);
    expect(mockSetPinForDashboard.mock.calls).toEqual([["chart", false]]);
  });

  it("on a canvas the doc binds, nothing is written again, and only the tab that asked records, once its nodes show the pins", () => {
    jest.useFakeTimers();
    try {
      mockBound.current = true;
      // The doc has not brought the pins yet.
      liveNodes([{ id: "chart", data: {} }, { id: "map", data: { dashboardPinned: true } }]);
      render(<Host />);
      // Another member's ask, then this tab's.
      act(() => {
        notifyAgentChangesLanded(TILES);
        notifyAgentChangesLanded(TILES, true);
      });
      act(() => {
        jest.advanceTimersByTime(300);
      });
      expect(mockRecordOutputsSoon).not.toHaveBeenCalled();
      liveNodes([{ id: "chart", data: { dashboardPinned: true } }, { id: "map", data: { dashboardPinned: false } }]);
      act(() => {
        jest.advanceTimersByTime(100);
      });
      expect(mockRecordOutputsSoon).toHaveBeenCalledTimes(1);
      act(() => {
        jest.runAllTimers();
      });
      expect(mockRecordOutputsSoon).toHaveBeenCalledTimes(1);
      expect(mockUpdateDataNode).not.toHaveBeenCalled();
      expect(mockSetPinForDashboard).not.toHaveBeenCalled();
      expect(mockMarkDirty).not.toHaveBeenCalled();
    } finally {
      jest.useRealTimers();
    }
  });

  it("on a canvas the doc binds, the tab that asked records all the same once its looks for the pins run out", () => {
    jest.useFakeTimers();
    try {
      mockBound.current = true;
      liveNodes([{ id: "chart", data: {} }, { id: "map", data: { dashboardPinned: true } }]);
      render(<Host />);
      act(() => {
        notifyAgentChangesLanded(TILES, true);
      });
      act(() => {
        jest.advanceTimersByTime(4800);
      });
      expect(mockRecordOutputsSoon).not.toHaveBeenCalled();
      act(() => {
        jest.advanceTimersByTime(100);
      });
      expect(mockRecordOutputsSoon).toHaveBeenCalledTimes(1);
    } finally {
      jest.useRealTimers();
    }
  });

  it("a change of places and sizes alone records nothing", () => {
    jest.useFakeTimers();
    try {
      mockBound.current = true;
      liveNodes([{ id: "chart", data: { dashboardPinned: true } }]);
      render(<Host />);
      act(() => {
        notifyAgentChangesLanded({ kind: "dashboard-pins-applied", tiles: [{ id: "chart", dashboardX: 10, dashboardY: 20 }] }, true);
      });
      act(() => {
        jest.runAllTimers();
      });
      expect(mockRecordOutputsSoon).not.toHaveBeenCalled();
    } finally {
      jest.useRealTimers();
    }
  });
});

describe("node-save-output-applied (the Network Fixer's save, and its Undo)", () => {
  /** The Map Editor the save is of, with what its data held before. */
  const editor = { id: NODE_OF_THE_NETWORK.id, data: { nodeId: NODE_OF_THE_NETWORK.id, title: NODE_OF_THE_NETWORK.name } };

  it("on a canvas no doc binds, the node's Save output turns on, and off again at the Undo, an edit each", () => {
    mockGetNodes.mockReturnValue([{ id: "other", data: {} }, editor]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded(SAVE_ON, true);
    });
    expect(mockUpdateDataNode.mock.calls).toEqual([[editor.id, { ...editor.data, saveOutputDataset: true }]]);
    expect(mockMarkDirty).toHaveBeenCalledTimes(1);

    mockGetNodes.mockReturnValue([{ ...editor, data: { ...editor.data, saveOutputDataset: true } }]);
    act(() => {
      notifyAgentChangesLanded(SAVE_UNDONE.canvas, true, true);
    });
    expect(mockUpdateDataNode).toHaveBeenLastCalledWith(editor.id, { ...editor.data, saveOutputDataset: false });
    expect(mockMarkDirty).toHaveBeenCalledTimes(2);
  });

  it("records nothing of the output the node holds, which was made before the change: its next run keeps one", () => {
    mockGetNodes.mockReturnValue([editor]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded(SAVE_ON, true);
    });
    expect(mockUpdateDataNode).toHaveBeenCalledTimes(1);
    expect(mockRecordOutputsSoon).not.toHaveBeenCalled();
  });

  it("on a canvas the doc binds, nothing is written again, in the tab that asked as in the others: the doc brings it", () => {
    mockBound.current = true;
    mockGetNodes.mockReturnValue([editor]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded(SAVE_ON);
      notifyAgentChangesLanded(SAVE_ON, true);
      notifyAgentChangesLanded(SAVE_UNDONE.canvas, true, true);
    });
    expect(mockUpdateDataNode).not.toHaveBeenCalled();
    expect(mockMarkDirty).not.toHaveBeenCalled();
    expect(mockRecordOutputsSoon).not.toHaveBeenCalled();
  });

  it("a node no longer on the canvas is no edit, and inserts none", () => {
    mockGetNodes.mockReturnValue([{ id: "other", data: {} }]);
    render(<Host />);
    act(() => {
      notifyAgentChangesLanded(SAVE_ON, true);
    });
    expect(mockUpdateDataNode).not.toHaveBeenCalled();
    expect(mockMarkDirty).not.toHaveBeenCalled();
    expect(mockCreateCodeNode).not.toHaveBeenCalled();
  });
});
