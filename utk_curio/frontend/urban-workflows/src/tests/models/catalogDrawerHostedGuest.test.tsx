/**
 * The Node and Model Catalog drawers on a dataflow a hosted guest never saved
 * (`isHostedGuest`: a guest on a Curio started with --deploy). Add, Remove and
 * Import write the dataflow's lockfile, so they save a dataflow that has no id
 * first, and such a guest cannot save one: each tells it to sign in, naming
 * what it was doing, and nothing is saved or sent. The local shared guest and
 * a signed-in account keep today's behavior: the save creates the dataflow and
 * the action goes on. An Add's review shows at once and waits for that save,
 * or for a dataflow still opening, with its confirm off until the id comes.
 * In project has a row with Remove of each package the dataflow lists, for all
 * three: of one the account lacks, and of one the catalog lacks too.
 *
 * The harness is modelCatalogDrawer.test.tsx's, with a dataflow that has no id.
 */
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";

import { ModelCatalogDrawer } from "../../components/models/catalog/ModelCatalogDrawer";
import { NodeCatalogDrawer } from "../../components/packages/publishing/NodeCatalogDrawer";
import { UserContext } from "../../providers/userContext";
import { registryLoadSettled, registryLoadStarted } from "../../registry/registryReadiness";
import type { UserData } from "../../utils/authApi";
import {
  builtinPackage,
  ddrnetPackage,
  deepUmbraPackage,
  importedModelPackage,
  rasterizationPackage,
} from "../_support/modelPackages";

// The drawer reaches the node registry, whose built-in behaviors load Vega's
// ESM build: mocked virtually, as testing-gotchas prescribes.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

const mockApi = {
  catalog: jest.fn(),
  listInstalled: jest.fn(),
  factoryCapabilities: jest.fn(),
  getProjectPackages: jest.fn(),
  getDefaults: jest.fn(),
  resolve: jest.fn(),
  installToProject: jest.fn(),
  uninstallFromProject: jest.fn(),
  uploadArchive: jest.fn(),
  weightsLicense: jest.fn(),
  usage: jest.fn(),
};
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: new Proxy({}, { get: (_target, name: string) => (mockApi as any)[name] }),
}));
jest.mock("../../utils/authApi", () => ({
  apiFetch: jest.fn().mockResolvedValue({ items: [] }),
  getToken: jest.fn(() => "token"),
}));
const mockShowToast = jest.fn();
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
const LISTED = ["curio.rasterization@1", "model.curio.ddrnet23-slim@1"];
let mockLockfile = LISTED;
// What every Add, Remove and Import asks first on a dataflow with no id: the
// dataflow made, as its first save would make it, and its id.
const mockEnsureProjectId = jest.fn();
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    // Never saved.
    projectId: null,
    projectName: null,
    packages: mockLockfile,
    nodes: [],
    ensureProjectId: mockEnsureProjectId,
    projectDirty: true,
  }),
}));
jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: jest.fn().mockResolvedValue(undefined),
}));
jest.mock("../../registry/projectPackagesStore", () => ({
  // The node registry subscribes to the store at import.
  ...jest.requireActual("../../registry/projectPackagesStore"),
  applyProjectLockfile: jest.fn(() => false),
  getPackagesRevision: jest.fn(() => 0),
  setCurrentProjectPackages: jest.fn(),
}));

type UserContextValue = React.ContextType<typeof UserContext>;

function userContext(user: UserData, enableUserAuth: boolean): UserContextValue {
  return {
    user,
    loading: false,
    isAuthenticated: true,
    enableUserAuth,
    skipProjectPage: false,
    allowGuest: true,
    sharedGuestUsername: "guest_shared",
    isSharedGuest: user.is_guest && user.username === "guest_shared",
    signup: async () => null,
    signin: async () => null,
    signinGuest: async () => null,
    signout: async () => {},
    updateProfile: async () => {},
    updateTokens: async () => {},
    saveUserType: async () => {},
    logout: () => {},
  };
}

const GUEST: UserData = {
  id: 1,
  username: "guest_shared",
  name: "Guest",
  email: null,
  profile_image: null,
  type: null,
  is_guest: true,
};
const SIGNED_IN: UserData = { ...GUEST, id: 2, username: "ada", name: "Ada", is_guest: false };

const HOSTED_GUEST = userContext(GUEST, true);
const LOCAL_GUEST = userContext(GUEST, false);
const SIGNED_IN_USER = userContext(SIGNED_IN, true);

const MODEL_DRAWER = '[data-curio-model-catalog-drawer="true"]';
const NODE_DRAWER = '[data-curio-node-catalog-drawer="true"]';
const ADD_REVIEW = '[data-curio-add-review="true"]';

function renderModelDrawerAs(value: UserContextValue) {
  return render(
    <UserContext.Provider value={value}>
      <MemoryRouter>
        <ModelCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />
      </MemoryRouter>
    </UserContext.Provider>,
  );
}

function renderNodeDrawerAs(value: UserContextValue) {
  return render(
    <UserContext.Provider value={value}>
      <MemoryRouter>
        <NodeCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />
      </MemoryRouter>
    </UserContext.Provider>,
  );
}

function card(root: string, dirName: string): HTMLElement | null {
  return document.querySelector(`${root} article[data-pkg-dir="${dirName}"]`);
}

async function modelCard(dirName: string): Promise<HTMLElement> {
  await waitFor(() => expect(card(MODEL_DRAWER, dirName)).not.toBeNull());
  return card(MODEL_DRAWER, dirName)!;
}

function tab(name: "Browse all" | "In project"): HTMLElement {
  return screen.getByRole("button", { name: new RegExp(`^${name}`) });
}

/** Add on Deep Umbra, a model the dataflow does not have. */
async function addDeepUmbra() {
  const deepUmbra = await modelCard("model.scout.deep-umbra@1");
  const add = within(deepUmbra).getByRole("button", { name: "Add to project" });
  await act(async () => {
    fireEvent.click(add);
  });
}

/** Remove on DDRNet, a model in the dataflow's lockfile, through its confirmation. */
async function removeDdrnet() {
  await modelCard("model.curio.ddrnet23-slim@1");
  fireEvent.click(tab("In project"));
  const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
  fireEvent.click(within(ddrnet).getByRole("button", { name: "Remove from project" }));
  const confirm = await screen.findByRole("dialog", { name: "Remove DDRNet23-Slim (street scenes)?" });
  await act(async () => {
    fireEvent.click(within(confirm).getByRole("button", { name: "Remove" }));
  });
}

/** The footer's Import package, with an archive picked. */
async function importArchive(root: string) {
  const drawer = document.querySelector(root) as HTMLElement;
  expect(within(drawer).getByRole("button", { name: "Import package" })).toBeInTheDocument();
  const input = drawer.querySelector('input[type="file"]') as HTMLInputElement;
  expect(input).not.toBeNull();
  await act(async () => {
    fireEvent.change(input, { target: { files: [new File(["zip"], "segformer.curio.zip")] } });
  });
}

/** The Node Catalog drawer's In project tab on a dataflow that lists a package
 *  the account lacks and the catalog has, and one that nobody has. */
async function openInProjectAs(value: UserContextValue) {
  mockLockfile = ["curio.rasterization@1", "citylab.noise-map@1"];
  mockApi.listInstalled.mockResolvedValue({ packages: [builtinPackage()] });
  registryLoadStarted();
  registryLoadSettled();
  renderNodeDrawerAs(value);
  await waitFor(() => expect(card(NODE_DRAWER, "curio.rasterization@1")).not.toBeNull());
  fireEvent.click(tab("In project"));
}

/** What the card of *dirName* offers to do. */
function actionsOf(dirName: string): Array<string | null> {
  const offered = within(card(NODE_DRAWER, dirName)!).getAllByRole("button", { name: /^(Add|Install|Update|Remove)/ });
  return offered.map((button) => button.textContent);
}

/** Let the handlers' awaited calls settle. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

function signInToasts(): string[] {
  return mockShowToast.mock.calls
    .map((call: unknown[]) => String(call[0]))
    .filter((message) => message.startsWith("Sign in"));
}

beforeEach(() => {
  jest.clearAllMocks();
  mockLockfile = LISTED;
  mockApi.catalog.mockResolvedValue({
    packages: [ddrnetPackage(), deepUmbraPackage(), builtinPackage(), rasterizationPackage()],
    families: [],
    catalogCollisions: [],
  });
  mockApi.listInstalled.mockResolvedValue({
    packages: [ddrnetPackage(), builtinPackage(), rasterizationPackage(), importedModelPackage()],
  });
  mockApi.factoryCapabilities.mockResolvedValue({ catalogPublish: true });
  mockApi.getProjectPackages.mockResolvedValue({ packages: mockLockfile });
  mockApi.getDefaults.mockResolvedValue({ packages: [] });
  mockApi.resolve.mockResolvedValue({ lockfile: [], conflicts: [] });
  mockApi.installToProject.mockResolvedValue({ packages: [...mockLockfile, "model.scout.deep-umbra@1"] });
  mockApi.uninstallFromProject.mockResolvedValue({ packages: ["curio.rasterization@1"] });
  mockApi.uploadArchive.mockResolvedValue({ package: importedModelPackage() });
  mockApi.weightsLicense.mockResolvedValue("MIT License");
  mockApi.usage.mockResolvedValue([]);
  // How it answers anyone but a hosted guest: the create made the dataflow.
  mockEnsureProjectId.mockResolvedValue("p-new");
});

describe("a hosted guest, on a dataflow it never saved", () => {
  beforeEach(() => {
    // How it answers a hosted guest: no dataflow, and no toast of its own.
    mockEnsureProjectId.mockResolvedValue(null);
  });

  test("is told to sign in when it adds a model, and nothing is saved or reviewed", async () => {
    renderModelDrawerAs(HOSTED_GUEST);

    await addDeepUmbra();
    await settle();

    expect(mockShowToast).toHaveBeenCalledWith("Sign in to add models.", "warning");
    expect(mockEnsureProjectId).not.toHaveBeenCalled();
    expect(mockApi.resolve).not.toHaveBeenCalled();
    expect(document.querySelector(ADD_REVIEW)).toBeNull();
  });

  test("is told to sign in when it removes a model, and nothing is saved or removed", async () => {
    renderModelDrawerAs(HOSTED_GUEST);

    await removeDdrnet();
    await settle();

    expect(mockShowToast).toHaveBeenCalledWith("Sign in to remove models.", "warning");
    expect(mockEnsureProjectId).not.toHaveBeenCalled();
    expect(mockApi.uninstallFromProject).not.toHaveBeenCalled();
  });

  test("is told to sign in when it imports a model package, and nothing is saved or uploaded", async () => {
    renderModelDrawerAs(HOSTED_GUEST);
    await modelCard("model.curio.ddrnet23-slim@1");

    await importArchive(MODEL_DRAWER);
    await settle();

    expect(mockShowToast).toHaveBeenCalledWith("Sign in to import models.", "warning");
    expect(mockEnsureProjectId).not.toHaveBeenCalled();
    expect(mockApi.uploadArchive).not.toHaveBeenCalled();
  });

  test("is told in the Node Catalog's words when it imports a node package", async () => {
    renderNodeDrawerAs(HOSTED_GUEST);
    await waitFor(() => expect(card(NODE_DRAWER, "curio.rasterization@1")).not.toBeNull());

    await importArchive(NODE_DRAWER);
    await settle();

    expect(mockShowToast).toHaveBeenCalledWith("Sign in to import packages.", "warning");
    expect(mockEnsureProjectId).not.toHaveBeenCalled();
    expect(mockApi.uploadArchive).not.toHaveBeenCalled();
  });

  test("is offered no Install of a model the dataflow lists and its account lacks, as an account of its own is", async () => {
    // The account every guest shares takes no package from one.
    mockApi.listInstalled.mockResolvedValue({ packages: [builtinPackage(), rasterizationPackage()] });
    const offered = async (value: UserContextValue) => {
      const drawer = renderModelDrawerAs(value);
      const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
      const names = within(ddrnet).getAllByRole("button").map((button) => button.textContent);
      drawer.unmount();
      return names.filter((name) => name === "Install" || name === "Remove from project");
    };
    expect(await offered(HOSTED_GUEST)).toEqual(["Remove from project"]);
    expect(await offered(SIGNED_IN_USER)).toEqual(["Install", "Remove from project"]);
  });

  test("has a row of each package its dataflow lists, with Remove alone where its account has no copy", async () => {
    await openInProjectAs(HOSTED_GUEST);
    expect(tab("In project")).toHaveTextContent(/^In project3$/);
    expect(card(NODE_DRAWER, "curio.builtin@1")).not.toBeNull();
    expect(actionsOf("curio.rasterization@1")).toEqual(["Remove from project"]);
    expect(actionsOf("citylab.noise-map@1")).toEqual(["Remove from project"]);
    expect(card(NODE_DRAWER, "citylab.noise-map@1")).toHaveTextContent(
      "Neither your account nor the catalog has this package.",
    );
  });
});

describe.each([
  ["the local shared guest", LOCAL_GUEST],
  ["a signed-in account", SIGNED_IN_USER],
])("%s, on a dataflow never saved", (_who, value) => {
  test("adds a model once the save has created the dataflow", async () => {
    renderModelDrawerAs(value);

    await addDeepUmbra();

    await waitFor(() => expect(mockApi.resolve).toHaveBeenCalled());
    expect(mockEnsureProjectId).toHaveBeenCalledTimes(1);
    expect(signInToasts()).toEqual([]);
  });

  test("shows the Add's review at once, waiting for the dataflow, and lets it be confirmed once the id comes", async () => {
    // The dataflow's id, held until the test gives it, as an open or a save
    // still under way holds it.
    let giveTheId: (id: string) => void = () => undefined;
    mockEnsureProjectId.mockImplementation(() => new Promise<string>((resolve) => {
      giveTheId = resolve;
    }));
    renderModelDrawerAs(value);

    await addDeepUmbra();

    const review = document.querySelector(ADD_REVIEW) as HTMLElement;
    expect(review).not.toBeNull();
    expect(review).toHaveTextContent('Add "Deep Umbra (accumulated shadows)"');
    expect(review).toHaveTextContent("Waiting for this dataflow to open.");
    expect(within(review).getByRole("button", { name: "Add to project" })).toBeDisabled();
    expect(within(review).getByRole("button", { name: "Cancel" })).toBeEnabled();
    expect(mockApi.resolve).not.toHaveBeenCalled();

    await act(async () => {
      giveTheId("p-new");
    });
    await waitFor(() => expect(mockApi.resolve).toHaveBeenCalled());
    expect(review).not.toHaveTextContent("Waiting for this dataflow to open.");
    const confirm = within(review).getByRole("button", { name: "Add to project" });
    expect(confirm).toBeEnabled();
    await act(async () => {
      fireEvent.click(confirm);
    });
    await waitFor(() =>
      expect(mockApi.installToProject).toHaveBeenCalledWith("p-new", "model.scout.deep-umbra@1"),
    );
  });

  test("removes a model from the dataflow the save created", async () => {
    renderModelDrawerAs(value);

    await removeDdrnet();

    await waitFor(() =>
      expect(mockApi.uninstallFromProject).toHaveBeenCalledWith("p-new", "model.curio.ddrnet23-slim@1"),
    );
    expect(mockEnsureProjectId).toHaveBeenCalledTimes(1);
    expect(signInToasts()).toEqual([]);
  });

  test("removes a package nobody has the same way, which its button says first", async () => {
    await openInProjectAs(value);
    expect(actionsOf("curio.rasterization@1")).toEqual(["Install", "Remove from project"]);
    const noiseMap = card(NODE_DRAWER, "citylab.noise-map@1")!;
    expect(noiseMap).toHaveTextContent("Neither your account nor the catalog has this package.");
    const remove = within(noiseMap).getByRole("button", { name: "Remove from project" });
    expect(remove).toHaveAttribute("data-tooltip", "Remove Noise Map; this saves the dataflow first");

    fireEvent.click(remove);
    const confirm = await screen.findByRole("dialog", { name: "Remove Noise Map?" });
    await act(async () => {
      fireEvent.click(within(confirm).getByRole("button", { name: "Remove" }));
    });
    await waitFor(() =>
      expect(mockApi.uninstallFromProject).toHaveBeenCalledWith("p-new", "citylab.noise-map@1"),
    );
    expect(mockEnsureProjectId).toHaveBeenCalledTimes(1);
  });

  test("imports a package archive into the dataflow the save created", async () => {
    renderModelDrawerAs(value);
    await modelCard("model.curio.ddrnet23-slim@1");

    await importArchive(MODEL_DRAWER);

    await waitFor(() =>
      expect(mockApi.installToProject).toHaveBeenCalledWith("p-new", "imported.xabc123def456@1"),
    );
    expect(mockEnsureProjectId).toHaveBeenCalledTimes(1);
    expect(signInToasts()).toEqual([]);
  });
});
