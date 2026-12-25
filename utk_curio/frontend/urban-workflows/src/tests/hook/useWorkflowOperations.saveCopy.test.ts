/**
 * Save a copy names the dataflow it copies (`copy_of`), so the new dataflow
 * gets that dataflow's saved outputs from its owner's Data Catalog, whichever
 * account owns it, rather than from the store, which keeps them only so long
 * and lets no other account read them.
 *
 * And the canvas, the copy's from then on, is titled with the copy's name: it
 * kept the name of the dataflow it copied, so the copy read as the original
 * until a save renamed it.
 *
 * It names each result the page shows as up to date too (`results`), whatever
 * its node saves, so the copy gets what the page computed for itself.
 */
import { renderHook, act } from "@testing-library/react";

let mockNodes: any[] = [];
let mockEdges: any[] = [];
jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNodes: () => mockNodes, getEdges: () => mockEdges }),
  useNodesInitialized: () => false,
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ getAllNodeProvenance: () => ({}) }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => ({
    user: { id: 2, username: "ada", name: "Ada", email: null, profile_image: null, type: null, is_guest: false },
    enableUserAuth: true,
  }),
}));
jest.mock("../../api/projectsApi", () => ({
  projectsApi: { create: jest.fn(), update: jest.fn(), get: jest.fn() },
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
  ...jest.requireActual("../../registry/projectPackagesStore"),
  getCurrentProjectPackagesList: jest.fn(() => []),
  setCurrentProject: jest.fn(),
  setCurrentProjectPackages: jest.fn(),
  subscribe: jest.fn(() => jest.fn()),
}));

import { useWorkflowOperations } from "../../hook/useWorkflowOperations";
import { projectsApi } from "../../api/projectsApi";
import { TrillGenerator } from "../../TrillGenerator";
import { runKeyOf } from "../../utils/references/runKeys";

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

const SOURCE = "3f2b8c1e-5d4a-4c3b-9a2e-1f0e9d8c7b6a";

beforeEach(() => {
  jest.clearAllMocks();
  mockNodes = [];
  mockEdges = [];
  (TrillGenerator.generateTrill as jest.Mock).mockReturnValue({ dataflow: { datasets: [] } });
  (projectsApi.create as jest.Mock).mockResolvedValue({
    id: "proj-copy",
    name: "wf (copy)",
    spec: { dataflow: { datasets: [], packages: [] } },
    spec_revision: 1,
  });
});

it("names the dataflow it copies", async () => {
  const { result } = renderHook(() => useWorkflowOperations(makeDeps()));

  await act(async () => {
    await result.current.saveAsNewProject("wf (copy)", SOURCE);
  });

  expect(projectsApi.create).toHaveBeenCalledTimes(1);
  expect(projectsApi.create).toHaveBeenCalledWith(expect.objectContaining({ name: "wf (copy)", copy_of: SOURCE }));
  expect(result.current.projectId).toBe("proj-copy");
});

it("names none when it copies no dataflow", async () => {
  const { result } = renderHook(() => useWorkflowOperations(makeDeps()));

  await act(async () => {
    await result.current.saveAsNewProject("wf (copy)");
  });

  expect(projectsApi.create).toHaveBeenCalledTimes(1);
  expect((projectsApi.create as jest.Mock).mock.calls[0][0]).not.toHaveProperty("copy_of");
});

/** A node that ran: *executedCode* is what its result was made with, and *code* what it holds now. */
const ran = (id: string, executedCode: string, code = executedCode) => ({
  id,
  type: "curio.builtin/computation-analysis",
  data: {
    nodeId: id, nodeType: "curio.builtin/computation-analysis", code, saveOutputDataset: false,
    output: { code: "success" }, executedCode: runKeyOf(executedCode, undefined),
  },
});

it.each([
  ["nothing changed since", "return 2", ["draw", "load", "read"]],
  ["draw's code changed since, so neither its result nor the one below it", "return 3", ["load"]],
])("names the results it shows as up to date, whatever their nodes save: %s", async (_when, code, named) => {
  mockNodes = [ran("load", "return 1"), ran("draw", "return 2", code), ran("read", "return input_0"), { id: "new", data: {} }];
  mockEdges = [
    { id: "e1", source: "load", target: "draw", sourceHandle: "out", targetHandle: "in" },
    { id: "e2", source: "draw", target: "read", sourceHandle: "out", targetHandle: "in" },
  ];
  const deps = makeDeps();
  deps.outputsRef.current = ["load", "draw", "read"].map((nodeId) => (
    { nodeId, output: { path: `${nodeId}_1`, dataType: "int" } }
  ));
  const { result } = renderHook(() => useWorkflowOperations(deps));

  await act(async () => {
    await result.current.saveAsNewProject("wf (copy)", SOURCE);
  });

  const sent = (projectsApi.create as jest.Mock).mock.calls[0][0];
  expect(sent.outputs).toEqual([]);
  expect(sent.results.map((ref: any) => ref.node_id).sort()).toEqual(named);
  expect(sent.results[0]).toEqual({ node_id: "load", filename: "load_1", data_type: "int" });
});

it("titles the canvas with the copy's own name, not the name of the dataflow it copied", async () => {
  // The server names the copy's dataflow as its row (save_project).
  (projectsApi.create as jest.Mock).mockResolvedValue({
    id: "proj-copy",
    name: "wf (copy)",
    spec: { dataflow: { name: "wf (copy)", datasets: [], packages: [] } },
    spec_revision: 1,
  });
  const deps = makeDeps();
  const { result } = renderHook(() => useWorkflowOperations(deps));

  await act(async () => {
    await result.current.saveAsNewProject("wf (copy)", SOURCE);
  });

  // The copy was made from the canvas titled "wf".
  expect((TrillGenerator.generateTrill as jest.Mock).mock.calls[0][2]).toBe("wf");
  expect(deps.setWorkflowName).toHaveBeenLastCalledWith("wf (copy)");
  expect(result.current.projectName).toBe("wf (copy)");
});
