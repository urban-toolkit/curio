/**
 * An open of a dataflow copies into the account's store each dataset of the
 * shared catalog the dataflow names that the store lacks, and the create of a
 * dataflow adds the datasets the account adds to all its dataflows. Where the
 * files of one could not be copied, the dataflow opens, or is made, without
 * it, and the answer says why (`files_not_copied`): a warning toast gives
 * those words after the open's or the create's own, through the helper Save a
 * copy's and Duplicate's toasts use (`utils/dataflowCopies.ts`). An open or a
 * create that copied everything shows no toast, and neither does a load the
 * page left.
 */
import { renderHook, act } from "@testing-library/react";

const mockShowToast = jest.fn();

jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNodes: () => [], getEdges: () => [] }),
  useNodesInitialized: () => false,
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ getAllNodeProvenance: () => ({}) }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => ({ user: null, enableUserAuth: false }),
}));
const mockGet = jest.fn();
const mockCreate = jest.fn();
jest.mock("../../api/projectsApi", () => ({
  projectsApi: {
    create: (...args: unknown[]) => mockCreate(...args),
    update: jest.fn(),
    get: (...args: unknown[]) => mockGet(...args),
    getShared: jest.fn(),
  },
}));
jest.mock("../../utils/saveOutputDataset", () => ({
  buildSaveableLiveOutputs: jest.fn(() => []),
}));
jest.mock("../../registry/projectPackagesStore", () => ({
  getCurrentProjectPackagesList: jest.fn(() => []),
  getCurrentProjectId: jest.fn(() => undefined),
  whenProjectSettled: jest.fn(async () => {}),
  setCurrentProject: jest.fn(),
  setCurrentProjectPackages: jest.fn(),
  subscribe: jest.fn(() => jest.fn()),
}));

import { useWorkflowOperations } from "../../hook/useWorkflowOperations";

const DATAFLOW = "11111111-2222-4333-8444-555555555555";
const NOT_COPIED = "The files of Street trees could not be copied: No space left on device.";

/** The open's answer, its words of the files not copied when *words* is given. */
function opened(words?: string | null) {
  return {
    project: {
      id: DATAFLOW,
      name: "Survey",
      updated_at: null,
      categories: {},
      ...(words === undefined ? {} : { files_not_copied: words }),
    },
    spec: { dataflow: { nodes: [], edges: [] } },
    outputs: [],
  };
}

/** The create's answer, its words of the files not copied when *words* is given. */
function created(words?: string | null) {
  return {
    id: DATAFLOW,
    name: "Survey",
    spec: { dataflow: { datasets: [], packages: [] } },
    spec_revision: 1,
    categories: {},
    ...(words === undefined ? {} : { files_not_copied: words }),
  };
}

/** The toasts shown in *variant*, by their words. */
function toasts(variant: string): unknown[] {
  return mockShowToast.mock.calls.filter(([, shown]) => shown === variant).map(([words]) => words);
}

function renderOperations() {
  const deps = {
    nodes: [],
    edges: [],
    setNodes: jest.fn((u: any) => (typeof u === "function" ? u([]) : u)),
    setEdges: jest.fn(),
    setOutputs: jest.fn(),
    outputsRef: { current: [] },
    setInteractions: jest.fn(),
    setDashboardPins: jest.fn(),
    setWorkflowName: jest.fn(),
    workflowNameRef: { current: "Survey" },
    setWorkflowDescription: jest.fn(),
    workflowDescriptionRef: { current: "" },
    onEdgesDelete: jest.fn(),
    onNodesDelete: jest.fn(),
    onNodesChange: jest.fn(),
    onConnect: jest.fn(),
    addNode: jest.fn(),
    defaultSaveOutputDataset: false,
  } as any;
  return renderHook(() => useWorkflowOperations(deps));
}

beforeEach(() => {
  mockShowToast.mockReset();
  mockGet.mockReset();
  mockCreate.mockReset();
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

test("an open whose datasets' files could not be copied says why in a warning toast", async () => {
  window.history.replaceState(null, "", `/dataflow/${DATAFLOW}`);
  mockGet.mockResolvedValue(opened(NOT_COPIED));
  const { result } = renderOperations();

  await act(async () => {
    await result.current.loadProject(DATAFLOW, { lastResults: true });
  });

  expect(toasts("warning")).toEqual([`Opened "Survey". ${NOT_COPIED}`]);
  expect(toasts("error")).toEqual([]);
});

test.each([
  ["an answer that says nothing of them", undefined],
  ["an answer whose words are null", null],
])("an open that copied every dataset shows no toast: %s", async (_what, words) => {
  window.history.replaceState(null, "", `/dataflow/${DATAFLOW}`);
  mockGet.mockResolvedValue(opened(words));
  const { result } = renderOperations();

  await act(async () => {
    await result.current.loadProject(DATAFLOW);
  });

  expect(mockShowToast).not.toHaveBeenCalled();
});

test("an open the page left shows no toast", async () => {
  window.history.replaceState(null, "", `/dataflow/${DATAFLOW}`);
  const left = new AbortController();
  mockGet.mockImplementation(async () => {
    left.abort();
    return opened(NOT_COPIED);
  });
  const { result } = renderOperations();

  await act(async () => {
    await expect(result.current.loadProject(DATAFLOW, { signal: left.signal })).rejects.toThrow();
  });

  expect(mockShowToast).not.toHaveBeenCalled();
});

test("a create whose datasets' files could not be copied says why in a warning toast", async () => {
  mockCreate.mockResolvedValue(created(NOT_COPIED));
  const { result } = renderOperations();

  await act(async () => {
    await result.current.saveDataflow();
  });

  expect(mockCreate).toHaveBeenCalledTimes(1);
  expect(toasts("warning")).toEqual([`Saved "Survey". ${NOT_COPIED}`]);
  expect(toasts("error")).toEqual([]);
});

test("a create that copied every dataset shows no toast", async () => {
  mockCreate.mockResolvedValue(created());
  const { result } = renderOperations();

  await act(async () => {
    await result.current.saveDataflow();
  });

  expect(mockCreate).toHaveBeenCalledTimes(1);
  expect(mockShowToast).not.toHaveBeenCalled();
});
