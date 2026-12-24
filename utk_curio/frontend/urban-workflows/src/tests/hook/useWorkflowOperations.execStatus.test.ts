import { renderHook, act } from "@testing-library/react";

// ── Mock the hook's heavy collaborators (same set as installSync.test) ────────
jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNodes: () => [], getEdges: () => [] }),
  useNodesInitialized: () => false,
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ getAllNodeProvenance: () => ({}) }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => ({ user: null, enableUserAuth: false }),
}));
jest.mock("../../api/projectsApi", () => ({
  projectsApi: { create: jest.fn(), update: jest.fn(), get: jest.fn(), getShared: jest.fn() },
}));
jest.mock("../../TrillGenerator", () => ({
  TrillGenerator: {
    generateTrill: jest.fn(() => ({ dataflow: { datasets: [] } })),
    getSerializableDataflowProvenance: jest.fn(() => ({})),
    reset: jest.fn(),
  },
}));
jest.mock("../../utils/saveOutputDataset", () => ({
  buildSaveableLiveOutputs: jest.fn(() => []),
}));
jest.mock("../../registry/projectPackagesStore", () => ({
  getCurrentProjectPackagesList: jest.fn(() => []),
  // No routed dataflow and nothing loading: saves take their id from the
  // hook's own state, as they do once a load has landed.
  getCurrentProjectId: jest.fn(() => undefined),
  whenProjectSettled: jest.fn(async () => {}),
  setCurrentProject: jest.fn(),
  setCurrentProjectPackages: jest.fn(),
  subscribe: jest.fn(() => jest.fn()),
}));

import { projectsApi } from "../../api/projectsApi";
import { useWorkflowOperations } from "../../hook/useWorkflowOperations";

const makeDeps = () =>
  ({
    nodes: [],
    edges: [],
    setNodes: jest.fn(),
    setEdges: jest.fn(),
    setOutputs: jest.fn(),
    outputsRef: { current: [] },
    setInteractions: jest.fn(),
    setDashboardPins: jest.fn(),
    setWorkflowName: jest.fn(),
    workflowNameRef: { current: "wf" },
    setWorkflowDescription: jest.fn(),
    workflowDescriptionRef: { current: "" },
    onEdgesDelete: jest.fn(),
    onNodesDelete: jest.fn(),
    onNodesChange: jest.fn(),
    onConnect: jest.fn(),
    addNode: jest.fn(),
    defaultSaveOutputDataset: false,
  }) as any;

// dev/70: CodeEditor calls markNodeStale on EVERY keystroke. The marks must be
// idempotent — returning the same state object when the node is already in the
// target status — or each keystroke changes the FlowContext value and re-renders
// every consumer on the canvas.
describe("nodeExecStatus marks", () => {
  it("markNodeStale keeps the same state object when the node is already stale", () => {
    const { result } = renderHook(() => useWorkflowOperations(makeDeps()));

    act(() => result.current.markNodeStale("n1"));
    const afterFirst = result.current.nodeExecStatus;
    expect(afterFirst).toEqual({ n1: "stale" });

    act(() => result.current.markNodeStale("n1"));
    expect(result.current.nodeExecStatus).toBe(afterFirst);
  });

  it("markNodeExecuted keeps the same state object when already executed", () => {
    const { result } = renderHook(() => useWorkflowOperations(makeDeps()));

    act(() => result.current.markNodeExecuted("n1"));
    const afterFirst = result.current.nodeExecStatus;
    expect(afterFirst).toEqual({ n1: "executed" });

    act(() => result.current.markNodeExecuted("n1"));
    expect(result.current.nodeExecStatus).toBe(afterFirst);
  });

  it("still transitions between stale and executed", () => {
    const { result } = renderHook(() => useWorkflowOperations(makeDeps()));

    act(() => result.current.markNodeStale("n1"));
    act(() => result.current.markNodeExecuted("n1"));
    expect(result.current.nodeExecStatus).toEqual({ n1: "executed" });

    act(() => result.current.markNodeStale("n1"));
    expect(result.current.nodeExecStatus).toEqual({ n1: "stale" });
  });

  it.each([
    ["loadProject", "get"],
    ["loadSharedProject", "getShared"],
  ] as const)("%s marks a node stale when its restored output is out of date", async (load, read) => {
    (projectsApi[read] as jest.Mock).mockResolvedValue({
      project: { id: "p1", name: "Trees" },
      spec: {},
      outputs: [{ node_id: "n1", filename: "a" }, { node_id: "n2", filename: "b", stale: true }],
    });
    const { result } = renderHook(() => useWorkflowOperations(makeDeps()));

    await act(async () => {
      await result.current[load]("p1");
    });

    expect(result.current.nodeExecStatus).toEqual({ n1: "executed", n2: "stale" });
  });
});
