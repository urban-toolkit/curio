/**
 * The message at the top middle of one of Curio's dataflows, which says how to
 * keep a change (`CuriosMessage`).
 *
 * An account, and a local user with no sign-in, copies it to the account. The
 * button does what File > Save dataflow does there, and the copy then opens as
 * the dataflow of its own it is: the canvas is left as File > New leaves it,
 * and `ProjectLoader` loads the copy. A hosted guest saves no dataflow: its
 * button goes to sign up, once the server has its last change, with the
 * dataflow that comes along. A dataflow someone else shares keeps its message,
 * and one's own has none.
 *
 * The harness is upMenuSaveCopy.test.tsx's.
 */
import React from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";

jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

let mockFlow: any = {};
let mockLoad = "loaded";
const mockShowToast = jest.fn();

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => mockFlow,
  useNodeActionsContext: () => ({
    workflowName: "Linked views: the Loop's tallest buildings",
    setWorkflowName: jest.fn(),
    setAllMinimized: jest.fn(),
    allMinimized: 0,
    expandStatus: "expanded",
    setExpandStatus: jest.fn(),
  }),
}));
jest.mock("../../components/projectLoadState", () => ({
  ...jest.requireActual("../../components/projectLoadState"),
  useProjectLoadState: () => mockLoad,
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../providers/UserProvider", () => ({
  useUserContext: () => ({ skipProjectPage: false }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ connected: false, users: [] }),
}));
jest.mock("../../components/layout/GlobalPageHeader", () => ({
  GlobalPageHeader: ({ children }: any) => <header>{children}</header>,
}));
jest.mock("../../components/menus", () => ({
  LibraryManagerWindow: () => null,
}));
jest.mock("../../components/menus/top/CatalogButtons", () => ({ CatalogButtons: () => null }));
jest.mock("../../components/menus/top/CanvasViewSwitch", () => ({ CanvasViewSwitch: () => null }));
jest.mock("../../components/menus/top/ShareMenu", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/menus/top/SaveStatus", () => ({ SaveStatus: () => <i data-testid="save-status" /> }));
jest.mock("../../components/projects/DataflowCategoryInput", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/scenarios/useScenarioActions", () => ({
  useScenarioActions: () => ({
    saveSelectionAsScenario: jest.fn(),
    duplicate: jest.fn(),
  }),
}));
jest.mock("../../TrillGenerator", () => ({ TrillGenerator: { generateTrill: jest.fn() } }));
jest.mock("../../NotebookConvertor", () => ({ trillToNotebook: jest.fn(), serializeNotebook: jest.fn() }));
jest.mock("../../api/projectsApi", () => ({ projectsApi: { list: jest.fn().mockResolvedValue([]) } }));
jest.mock("../../registry/projectPackagesStore", () => ({ getCurrentProjectPackagesList: () => [] }));
const mockEnsureWorkflowDeps = jest.fn();
jest.mock("../../providers/packages/useEnsureWorkflowDeps", () => ({
  useEnsureWorkflowDeps: () => mockEnsureWorkflowDeps,
}));
const mockRefreshPackageRegistry = jest.fn();
jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: () => mockRefreshPackageRegistry(),
}));

import UpMenu from "../../components/menus/top/UpMenu";
import { UserContext } from "../../providers/userContext";
import type { UserData } from "../../utils/authApi";

const CURIOS = "a1b2c3d4-0000-5000-8000-00000000c0de";
const NAME = "Linked views: the Loop's tallest buildings";
const FOR_AN_ACCOUNT = "This is Curio's dataflow. Copy it to your account to keep your changes.";
const FOR_A_GUEST = "This is Curio's dataflow. Create an account and copy it to keep your changes.";
const COPY = "Copy to my account";
const CREATE = "Create an account";

const person = (over: Partial<UserData>): UserData => ({
  id: 7, username: "ana", name: "Ana Costa", email: null, profile_image: null, type: null, is_guest: false, ...over,
});
const ANA = person({});
const GUEST = person({ id: 1, username: "guest_shared", name: "Shared Guest", is_guest: true });

/** The flow of one of Curio's dataflows as an account opens it: from its link, naming no project of its own. */
function curios(over: Record<string, unknown> = {}) {
  return {
    workflowNameRef: { current: NAME },
    projectId: null,
    projectName: NAME,
    projectDirty: false,
    projectSavedAt: null,
    viewerMode: "shared",
    ownedByCurio: true,
    cleanCanvas: jest.fn(),
    renameDataflow: jest.fn(() => true),
    workflowCategories: {},
    serverCategories: {},
    scenarios: [],
    updateDataflowCategories: jest.fn(),
    saveCopy: jest.fn().mockResolvedValue({ id: "copy-1" }),
    saveAsNewProject: jest.fn(),
    discardProject: jest.fn(),
    packages: [],
    nodes: [],
    edges: [],
    canvasView: "canvas",
    setCanvasView: jest.fn(),
    autoRun: false,
    setAutoRun: jest.fn(),
    autoRunAvailable: false,
    boundDoc: null,
    whenChangesKept: jest.fn().mockResolvedValue(true),
    saveDataflow: jest.fn(),
    ...over,
  };
}

/** The same as a hosted guest opens it: as its own, on its own copy. */
const curiosForAGuest = (over: Record<string, unknown> = {}) =>
  curios({ viewerMode: "owner", projectId: CURIOS, ...over });

/** Go to another page, as a link anywhere on this one does. */
let goTo: (pathname: string) => void;

function Where() {
  const { pathname, state } = useLocation();
  goTo = useNavigate();
  return <output data-testid="where" data-state={JSON.stringify(state)}>{pathname}</output>;
}

function draw(user: UserData, enableUserAuth = true) {
  const signedIn: React.ContextType<typeof UserContext> = {
    user, loading: false, isAuthenticated: true, enableUserAuth, skipProjectPage: false,
    allowGuest: true, sharedGuestUsername: "guest_shared", isSharedGuest: user.is_guest,
    signup: async () => null, signin: async () => null, signinGuest: async () => null, signout: async () => {},
    updateProfile: async () => {}, updateTokens: async () => {}, saveUserType: async () => {}, logout: () => {},
  };
  return render(
    <UserContext.Provider value={signedIn}>
      <MemoryRouter initialEntries={[`/dataflow/${CURIOS}`]}>
        <Where />
        <Routes>
          <Route path="/dataflow/:id?" element={<UpMenu />} />
          <Route path="/auth/signup" element={null} />
        </Routes>
      </MemoryRouter>
    </UserContext.Provider>,
  );
}

const message = () => screen.queryByTestId("curios-message");
const sharedBanner = () => screen.queryByTestId("shared-view-banner");
const where = () => screen.getByTestId("where").textContent;
const press = (name: string) =>
  act(async () => { fireEvent.click(screen.getByRole("button", { name })); });

let errorSpy: jest.SpyInstance;

beforeEach(() => {
  jest.clearAllMocks();
  mockRefreshPackageRegistry.mockResolvedValue(undefined);
  mockLoad = "loaded";
  mockFlow = curios();
  errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  errorSpy.mockRestore();
});

describe("who gets a message, and which", () => {
  test("an account is told to copy it", () => {
    draw(ANA);

    expect(message()).toHaveTextContent(FOR_AN_ACCOUNT);
    expect(within(message()!).getAllByRole("button").map((b) => b.textContent)).toEqual([COPY]);
    // In place of what someone else's dataflow says.
    expect(sharedBanner()).toBeNull();
  });

  test("a local user with no sign-in, the shared guest's account, is told so too", () => {
    draw(GUEST, false);

    expect(message()).toHaveTextContent(FOR_AN_ACCOUNT);
    expect(within(message()!).getByRole("button")).toHaveTextContent(COPY);
  });

  test("a hosted guest is told to create an account, beside its own save status", () => {
    mockFlow = curiosForAGuest();
    draw(GUEST);

    expect(message()).toHaveTextContent(FOR_A_GUEST);
    expect(within(message()!).getAllByRole("button").map((b) => b.textContent)).toEqual([CREATE]);
    expect(sharedBanner()).toBeNull();
    expect(screen.getByTestId("save-status")).toBeInTheDocument();
  });

  test.each([
    ["an account", ANA],
    ["a hosted guest", GUEST],
  ])("a dataflow someone else shares keeps its message for %s", (_who, user) => {
    mockFlow = curios({ ownedByCurio: false });
    draw(user);

    expect(sharedBanner()).toHaveTextContent(
      "Viewing a shared dataflow (read-only). Use File → Save dataflow to keep a copy in your projects.",
    );
    expect(message()).toBeNull();
  });

  test.each([
    ["an account's own dataflow", ANA],
    ["a hosted guest's own new dataflow", GUEST],
  ])("%s has none", (_whose, user) => {
    mockFlow = curiosForAGuest({ ownedByCurio: false });
    draw(user);

    expect(message()).toBeNull();
    expect(sharedBanner()).toBeNull();
  });

  test.each([
    ["on the canvas", "canvas", ["workflowNameContainer", "workflowNameContainerBelowMessage"]],
    ["in the notebook view", "notebook", [
      "workflowNameContainer", "workflowNameContainerNotebook", "workflowNameContainerBelowMessage",
    ]],
  ])("the dataflow's title is below the message, %s", (_where, canvasView, classes) => {
    const title = () => document.querySelector("[data-curio-canvas-title]")!;
    mockFlow = curios({ canvasView });
    const { unmount } = draw(ANA);
    expect([...title().classList].sort()).toEqual([...classes].sort());
    unmount();

    // With no message the title is where it was.
    mockFlow = curiosForAGuest({ ownedByCurio: false, canvasView });
    draw(ANA);
    expect([...title().classList]).not.toContain("workflowNameContainerBelowMessage");
  });

  test("none while the dataflow the address names is still opening: whose it is comes with it", () => {
    mockLoad = "loading";
    draw(ANA);
    expect(message()).toBeNull();
  });
});

describe("Copy to my account", () => {
  test("copies the dataflow as this tab holds it, then leaves the canvas and opens the copy", async () => {
    draw(ANA);
    await press(COPY);

    expect(mockFlow.saveCopy.mock.calls).toEqual([[`${NAME} (copy)`, CURIOS]]);
    expect(where()).toBe("/dataflow/copy-1");
    // Left as File > New leaves a canvas, so nothing of it stays for the copy's load.
    const [copied] = mockFlow.saveCopy.mock.invocationCallOrder;
    const [discarded] = mockFlow.discardProject.mock.invocationCallOrder;
    const [cleaned] = mockFlow.cleanCanvas.mock.invocationCallOrder;
    expect(copied < discarded && discarded < cleaned).toBe(true);
    // The canvas never turns into the copy itself, so its load does what a load does.
    expect(mockFlow.saveAsNewProject).not.toHaveBeenCalled();
    expect(mockEnsureWorkflowDeps).not.toHaveBeenCalled();
    expect(mockRefreshPackageRegistry).not.toHaveBeenCalled();
    expect(mockShowToast.mock.calls).toEqual([["Saved a copy to your workspace", "info"]]);
  });

  test("File, Save dataflow does the same", async () => {
    draw(ANA);
    fireEvent.click(screen.getByTestId("file-menu-btn"));
    await press("Save dataflow");

    expect(mockFlow.saveCopy.mock.calls).toEqual([[`${NAME} (copy)`, CURIOS]]);
    expect(mockFlow.saveAsNewProject).not.toHaveBeenCalled();
    expect(mockFlow.cleanCanvas).toHaveBeenCalledTimes(1);
    expect(where()).toBe("/dataflow/copy-1");
  });

  test("makes one copy, however often it is pressed meanwhile", async () => {
    let made!: (copy: unknown) => void;
    mockFlow = curios({ saveCopy: jest.fn(() => new Promise((resolve) => { made = resolve; })) });
    draw(ANA);
    await press(COPY);

    expect(screen.getByRole("button", { name: COPY })).toBeDisabled();
    await press(COPY);
    expect(mockFlow.saveCopy).toHaveBeenCalledTimes(1);
    expect(where()).toBe(`/dataflow/${CURIOS}`);

    await act(async () => made({ id: "copy-1" }));
    expect(where()).toBe("/dataflow/copy-1");
  });

  test("a copy made once the canvas went on to another dataflow leaves that one alone", async () => {
    let made!: (copy: unknown) => void;
    mockFlow = curios({ saveCopy: jest.fn(() => new Promise((resolve) => { made = resolve; })) });
    draw(ANA);
    await press(COPY);
    await act(async () => goTo("/dataflow/new"));

    await act(async () => made({ id: "copy-1" }));
    // Nothing of the new dataflow is cleared, and the copy is among the projects.
    expect(mockShowToast.mock.calls).toEqual([["Saved a copy to your workspace", "info"]]);
    expect(mockFlow.discardProject).not.toHaveBeenCalled();
    expect(mockFlow.cleanCanvas).not.toHaveBeenCalled();
    expect(where()).toBe("/dataflow/new");
  });

  test("a copy without some of its files says so, and opens all the same", async () => {
    const why = "The files of Loop buildings could not be copied: No space left on device.";
    mockFlow = curios({ saveCopy: jest.fn().mockResolvedValue({ id: "copy-1", files_not_copied: why }) });
    draw(ANA);
    await press(COPY);

    expect(mockShowToast.mock.calls).toEqual([[`Saved a copy to your workspace. ${why}`, "warning"]]);
    expect(where()).toBe("/dataflow/copy-1");
  });

  test("refused, it says why and leaves the canvas as it was, to press again", async () => {
    mockFlow = curios({ saveCopy: jest.fn().mockRejectedValue(new Error("No space left on device.")) });
    draw(ANA);
    await press(COPY);

    expect(mockShowToast.mock.calls).toEqual([["No space left on device.", "error"]]);
    expect(mockFlow.discardProject).not.toHaveBeenCalled();
    expect(mockFlow.cleanCanvas).not.toHaveBeenCalled();
    expect(where()).toBe(`/dataflow/${CURIOS}`);
    expect(screen.getByRole("button", { name: COPY })).toBeEnabled();
  });
});

describe("Create an account", () => {
  test("waits for the server to have the guest's last change, then goes to sign up with the dataflow it is about", async () => {
    let kept!: (done: boolean) => void;
    mockFlow = curiosForAGuest({ whenChangesKept: jest.fn(() => new Promise((resolve) => { kept = resolve; })) });
    draw(GUEST);
    await press(CREATE);
    expect(where()).toBe(`/dataflow/${CURIOS}`);

    await act(async () => kept(true));
    expect(where()).toBe("/auth/signup");
    expect(JSON.parse(screen.getByTestId("where").dataset.state!)).toEqual({ guestCopy: { id: CURIOS, name: NAME } });
    // The copy is made once there is an account to make it in.
    expect(mockFlow.saveCopy).not.toHaveBeenCalled();
  });

  test("asks first when a change of the guest's could not reach the server", async () => {
    mockFlow = curiosForAGuest({ whenChangesKept: jest.fn().mockResolvedValue(false) });
    draw(GUEST);
    await press(CREATE);

    expect(where()).toBe(`/dataflow/${CURIOS}`);
    expect(screen.getByRole("heading", { name: "Discard unsaved changes?" })).toBeInTheDocument();
    await press("Discard and continue");
    expect(where()).toBe("/auth/signup");
  });
});
