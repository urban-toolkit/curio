/**
 * What the canvas knows of a dataflow Curio ships, which Curio's own account
 * owns: the load's answer says so (`owner`), and the message at its top reads
 * it (`ownedByCurio`).
 *
 * An account opens one from its link, as someone else's, and joins no room of
 * it: everyone has it open, and nobody edits it with others. A hosted guest
 * opens one as its own, on its own copy, whose room it joins as before.
 *
 * `saveCopy` makes a copy of the dataflow as this tab holds it, and leaves the
 * canvas on the dataflow it copied: Copy to my account then opens the copy by
 * loading it. `saveAsNewProject` makes the same copy, and the canvas is the
 * copy's from then on.
 */
import { renderHook, act } from "@testing-library/react";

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
  useUserContext: () => ({
    user: { id: 2, username: "ada", name: "Ada", email: null, profile_image: null, type: null, is_guest: false },
    enableUserAuth: true,
  }),
}));
const mockGet = jest.fn();
const mockGetShared = jest.fn();
const mockCreate = jest.fn();
jest.mock("../../api/projectsApi", () => ({
  projectsApi: {
    create: (...args: unknown[]) => mockCreate(...args),
    update: jest.fn(),
    get: (...args: unknown[]) => mockGet(...args),
    getShared: (...args: unknown[]) => mockGetShared(...args),
  },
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
const mockSetCurrentProject = jest.fn();
jest.mock("../../registry/projectPackagesStore", () => ({
  ...jest.requireActual("../../registry/projectPackagesStore"),
  getCurrentProjectPackagesList: jest.fn(() => []),
  setCurrentProject: (...args: unknown[]) => mockSetCurrentProject(...args),
  setCurrentProjectPackages: jest.fn(),
  subscribe: jest.fn(() => jest.fn()),
}));

import { useWorkflowOperations } from "../../hook/useWorkflowOperations";

const CURIOS = "a1b2c3d4-0000-5000-8000-00000000c0de";
const ANAS = "11111111-2222-4333-8444-555555555555";
/** A hosted guest's own copy of Curio's. */
const GUESTS_COPY = "99999999-8888-5777-a666-555555555555";

/** The room's rule, loaded when a test asks for it, so a checkout without it fails each test on its own. */
const joins = (id: string): boolean => require("../../utils/requestHeaders").joinsRoom(id);

const answer = (id: string, over: Record<string, unknown> = {}) => ({
  project: { id, name: "Loop heights", updated_at: null, categories: {} },
  spec: { dataflow: { nodes: [], edges: [] } },
  outputs: [],
  ...over,
});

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

function operations() {
  const deps = makeDeps();
  const { result } = renderHook(() => useWorkflowOperations(deps));
  return { deps, result };
}

beforeEach(() => {
  jest.clearAllMocks();
  mockGet.mockReset();
  mockGetShared.mockReset();
  mockCreate.mockReset();
  mockCreate.mockResolvedValue({
    id: "copy-1", name: "wf (copy)", spec: { dataflow: { name: "wf (copy)", datasets: [], packages: [] } }, spec_revision: 1,
  });
});

afterEach(() => require("../../utils/requestHeaders").resetDataflowNames());

describe("whose the dataflow is", () => {
  test("Curio's, opened by an account from its link, with no room to join", async () => {
    mockGetShared.mockResolvedValue(answer(CURIOS, { owner: "curio" }));
    const { result } = operations();
    expect(result.current.ownedByCurio).toBe(false);

    await act(async () => { await result.current.loadSharedProject(CURIOS); });

    expect(result.current.ownedByCurio).toBe(true);
    expect(result.current.viewerMode).toBe("shared");
    expect(joins(CURIOS)).toBe(false);
  });

  test("Curio's, opened by a hosted guest as its own, whose copy's room it joins", async () => {
    mockGet.mockResolvedValue(answer(CURIOS, { owner: "curio", copy_id: GUESTS_COPY }));
    const { result } = operations();

    await act(async () => { await result.current.loadProject(CURIOS); });

    expect(result.current.ownedByCurio).toBe(true);
    expect(result.current.viewerMode).toBe("owner");
    expect(joins(CURIOS)).toBe(true);
  });

  test("another account's, from its link, and the account's own: neither, and each has its room", async () => {
    mockGetShared.mockResolvedValue(answer(ANAS));
    mockGet.mockResolvedValue(answer(ANAS, { copy_id: null }));
    const { result } = operations();

    await act(async () => { await result.current.loadSharedProject(ANAS); });
    expect(result.current.ownedByCurio).toBe(false);
    expect(joins(ANAS)).toBe(true);
    await act(async () => { await result.current.loadProject(ANAS); });
    expect(result.current.ownedByCurio).toBe(false);
    expect(joins(ANAS)).toBe(true);
  });

  test("follows the dataflow the canvas holds: the next load says, and a canvas left holds none", async () => {
    mockGetShared.mockResolvedValue(answer(CURIOS, { owner: "curio" }));
    mockGet.mockResolvedValue(answer(ANAS));
    const { result } = operations();

    await act(async () => { await result.current.loadSharedProject(CURIOS); });
    await act(async () => { await result.current.loadProject(ANAS); });
    expect(result.current.ownedByCurio).toBe(false);

    await act(async () => { await result.current.loadSharedProject(CURIOS); });
    act(() => result.current.discardProject());
    expect(result.current.ownedByCurio).toBe(false);
  });

  test("the room follows the last load: a guest who has an account now joins none", async () => {
    // The guest's canvas and the account's are in one page: signing up loads no other.
    mockGet.mockResolvedValue(answer(CURIOS, { owner: "curio", copy_id: GUESTS_COPY }));
    mockGetShared.mockResolvedValue(answer(CURIOS, { owner: "curio" }));
    const { result } = operations();

    await act(async () => { await result.current.loadProject(CURIOS); });
    expect(joins(CURIOS)).toBe(true);
    await act(async () => { await result.current.loadSharedProject(CURIOS); });
    expect(joins(CURIOS)).toBe(false);
  });
});

describe("a copy the canvas does not turn into", () => {
  test("is the one Save dataflow makes, and leaves the canvas on the dataflow it copied", async () => {
    mockGetShared.mockResolvedValue(answer(CURIOS, { owner: "curio" }));
    const { deps, result } = operations();
    await act(async () => { await result.current.loadSharedProject(CURIOS); });

    let made: any;
    await act(async () => { made = await result.current.saveCopy("wf (copy)", CURIOS); });

    expect(made.id).toBe("copy-1");
    expect(mockCreate).toHaveBeenCalledTimes(1);
    expect(mockCreate.mock.calls[0][0]).toMatchObject({ name: "wf (copy)", copy_of: CURIOS, outputs: [], results: [] });
    // Nothing on the page is the copy's before the copy is loaded.
    expect(result.current.projectId).toBeNull();
    expect(result.current.viewerMode).toBe("shared");
    expect(result.current.ownedByCurio).toBe(true);
    expect(deps.setWorkflowName).not.toHaveBeenCalled();
    expect(mockSetCurrentProject).not.toHaveBeenCalled();

    // Save a copy sends the same, and the canvas is the copy's.
    await act(async () => { await result.current.saveAsNewProject("wf (copy)", CURIOS); });
    expect(mockCreate.mock.calls[1]).toEqual(mockCreate.mock.calls[0]);
    expect(result.current.projectId).toBe("copy-1");
    expect(result.current.viewerMode).toBe("owner");
    expect(result.current.ownedByCurio).toBe(false);
  });
});
