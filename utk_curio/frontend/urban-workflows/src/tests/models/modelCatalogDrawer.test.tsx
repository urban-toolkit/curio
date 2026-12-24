/**
 * The canvas Model Catalog drawer: the Node Catalog drawer's code, listing the
 * model packages (kind `model`) through the same services, with the same tabs,
 * Add, Remove, Import and restart notice. The Node Catalog drawer lists none of
 * them. A package the dataflow lists and the account does not have, as after an
 * install that failed, offers Install beside Remove, in either catalog. And a
 * model dropped from a card onto a node.
 *
 * The drop itself is handled in `NodeContainer` (components/styles.tsx), which
 * needs the whole provider stack to render (see nodeContainerBorder.test.tsx).
 * So the two halves are checked where each lives: the drag a card starts, then
 * the same payload read back off the same DataTransfer and applied to a node's
 * data exactly as the drop handler applies it; and, from the source, that the
 * handler is wired that way.
 *
 * Code main lacks is reached through `require`, so main fails test by test.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";

import { ModelCatalogDrawer } from "../../components/models/catalog/ModelCatalogDrawer";
import { NodeCatalogDrawer } from "../../components/packages/publishing/NodeCatalogDrawer";
import { ModelCatalogDrawerProvider, useModelCatalogDrawer } from "../../providers/modelCatalog";
import { clearPackageNodes, registerNode } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";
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
let mockLockfile: string[] = [];
let mockNodes: Array<{ id: string; data: Record<string, unknown> }> = [];
let mockViewerMode: "owner" | "shared" = "owner";
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    projectId: "p1",
    viewerMode: mockViewerMode,
    projectName: "Street photos",
    packages: mockLockfile,
    nodes: mockNodes,
    ensureProjectId: jest.fn().mockResolvedValue("p1"),
    projectDirty: false,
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

// eslint-disable-next-line @typescript-eslint/no-var-requires
const packages = require("../../services/packages");

const SRC = path.resolve(__dirname, "../..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf8");

/** A minimal DataTransfer: jsdom has none. */
function fakeDataTransfer() {
  const store = new Map<string, string>();
  return {
    effectAllowed: "",
    dropEffect: "",
    get types() {
      return Array.from(store.keys());
    },
    setData: (type: string, value: string) => void store.set(type, value),
    getData: (type: string) => store.get(type) ?? "",
  } as unknown as DataTransfer;
}

const MODEL_DRAWER = '[data-curio-model-catalog-drawer="true"]';
const NODE_DRAWER = '[data-curio-node-catalog-drawer="true"]';

function renderModelDrawer() {
  return render(
    <MemoryRouter>
      <ModelCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />
    </MemoryRouter>,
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

/** #1352: pinned, a drawer stays open while the canvas, the palette and the
 *  top bar keep working. Its root carries data-pinned, on which the shell's
 *  stylesheet takes the pointer off the root and the scrim, and its panel is
 *  not a modal dialog. Unpinned, it is one, over a scrim. Pins the drawer at
 *  *root*, whose dialog is *name*, and unpins it. */
async function expectThePinToLetThePageWork(root: string, name: string) {
  const dialog = await screen.findByRole("dialog", { name });
  const drawer = document.querySelector(root);
  expect(drawer).not.toHaveAttribute("data-pinned");
  expect(dialog).toHaveAttribute("aria-modal", "true");

  fireEvent.click(within(dialog).getByRole("button", { name: "Pin drawer open" }));
  expect(drawer).toHaveAttribute("data-pinned", "true");
  expect(dialog).not.toHaveAttribute("aria-modal");

  fireEvent.click(within(dialog).getByRole("button", { name: "Unpin drawer" }));
  expect(drawer).not.toHaveAttribute("data-pinned");
  expect(dialog).toHaveAttribute("aria-modal", "true");
}

beforeEach(() => {
  jest.clearAllMocks();
  mockLockfile = ["curio.rasterization@1", "model.curio.ddrnet23-slim@1"];
  mockNodes = [];
  mockViewerMode = "owner";
  // The shared catalog: two model packages and two node packages.
  mockApi.catalog.mockResolvedValue({
    packages: [ddrnetPackage(), deepUmbraPackage(), builtinPackage(), rasterizationPackage()],
    families: [],
    catalogCollisions: [],
  });
  // The account's store: copies of what the dataflow uses, and a model
  // downloaded from the Discovery Catalog that is in the store only.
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
  mockApi.weightsLicense.mockResolvedValue("MIT License\n\nCityscapes terms.");
  mockApi.usage.mockResolvedValue([]);
});

afterEach(() => packages.endModelDrag?.());

describe("the canvas Model Catalog drawer", () => {
  test("is its own dialog, with the Node Catalog drawer's tabs", async () => {
    renderModelDrawer();
    expect(await screen.findByRole("dialog", { name: "Model Catalog" })).toBeInTheDocument();
    expect(tab("Browse all")).toBeInTheDocument();
    expect(tab("In project")).toBeInTheDocument();
  });

  test("Browse all lists the model packages, the catalog's and the account's own, and no node package", async () => {
    renderModelDrawer();
    await modelCard("model.curio.ddrnet23-slim@1");
    expect(card(MODEL_DRAWER, "model.scout.deep-umbra@1")).not.toBeNull();
    // Downloaded from the Discovery Catalog: in the store, not the catalog.
    expect(card(MODEL_DRAWER, "imported.xabc123def456@1")).not.toBeNull();
    expect(card(MODEL_DRAWER, "curio.builtin@1")).toBeNull();
    expect(card(MODEL_DRAWER, "curio.rasterization@1")).toBeNull();
    // Through the packages service, filtered to kind model: never /api/models.
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { apiFetch } = require("../../utils/authApi");
    expect(apiFetch).not.toHaveBeenCalled();
  });

  test("a card shows the model's runtime, labels, size and its weights' license", async () => {
    renderModelDrawer();
    const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
    expect(ddrnet).toHaveTextContent("ONNX");
    expect(ddrnet).toHaveTextContent("19 labels");
    expect(ddrnet).toHaveTextContent("22.0 MB");
    expect(ddrnet).toHaveTextContent("MIT; trained on Cityscapes");
    const deepUmbra = card(MODEL_DRAWER, "model.scout.deep-umbra@1")!;
    expect(deepUmbra).toHaveTextContent("Image to image");
    expect(deepUmbra).toHaveTextContent("Used with the permission of SCOUT's authors");
  });

  test("In project lists the dataflow's model packages and counts only them", async () => {
    renderModelDrawer();
    await modelCard("model.curio.ddrnet23-slim@1");
    // The lockfile names DDRNet and a node package; only DDRNet counts here.
    expect(tab("In project")).toHaveTextContent(/^In project1$/);
    fireEvent.click(tab("In project"));
    await waitFor(() => expect(card(MODEL_DRAWER, "model.scout.deep-umbra@1")).toBeNull());
    expect(card(MODEL_DRAWER, "model.curio.ddrnet23-slim@1")).not.toBeNull();
    expect(card(MODEL_DRAWER, "curio.rasterization@1")).toBeNull();
    expect(card(MODEL_DRAWER, "imported.xabc123def456@1")).toBeNull();
  });

  test("Add reviews the model against the whole store, then adds it to the dataflow", async () => {
    renderModelDrawer();
    const deepUmbra = await modelCard("model.scout.deep-umbra@1");
    fireEvent.click(within(deepUmbra).getByRole("button", { name: "Add to project" }));
    // The review resolves every package in the store, node packages included.
    await waitFor(() => expect(mockApi.resolve).toHaveBeenCalled());
    expect([...mockApi.resolve.mock.calls[0][0]].sort()).toEqual([
      "curio.builtin@1",
      "curio.rasterization@1",
      "imported.xabc123def456@1",
      "model.curio.ddrnet23-slim@1",
      "model.scout.deep-umbra@1",
    ]);
    const review = await screen.findByRole("dialog", { name: "" });
    expect(review).toHaveTextContent('Add "Deep Umbra (accumulated shadows)"');
    await act(async () => {
      fireEvent.click(within(review).getByRole("button", { name: "Add to project" }));
    });
    await waitFor(() =>
      expect(mockApi.installToProject).toHaveBeenCalledWith("p1", "model.scout.deep-umbra@1"),
    );
    expect(mockShowToast).toHaveBeenCalledWith(
      "Added Deep Umbra (accumulated shadows) to this project.",
      "success",
    );
  });

  test("an add that installs libraries shows the restart notice", async () => {
    mockApi.installToProject.mockResolvedValue({
      packages: [...mockLockfile, "model.scout.deep-umbra@1"],
      restartRecommended: { libs: ["onnxruntime"], reason: "native extension" },
    });
    renderModelDrawer();
    const deepUmbra = await modelCard("model.scout.deep-umbra@1");
    fireEvent.click(within(deepUmbra).getByRole("button", { name: "Add to project" }));
    const review = await screen.findByRole("dialog", { name: "" });
    await act(async () => {
      fireEvent.click(within(review).getByRole("button", { name: "Add to project" }));
    });
    const notice = await screen.findByRole("status");
    expect(notice).toHaveTextContent("onnxruntime");
  });

  test("Remove asks first, then takes the model out of the dataflow", async () => {
    renderModelDrawer();
    await modelCard("model.curio.ddrnet23-slim@1");
    fireEvent.click(tab("In project"));
    const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
    fireEvent.click(within(ddrnet).getByRole("button", { name: "Remove from project" }));
    const confirm = await screen.findByRole("dialog", { name: "Remove DDRNet23-Slim (street scenes)?" });
    expect(mockApi.uninstallFromProject).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(within(confirm).getByRole("button", { name: "Remove" }));
    });
    await waitFor(() =>
      expect(mockApi.uninstallFromProject).toHaveBeenCalledWith("p1", "model.curio.ddrnet23-slim@1"),
    );
  });

  test("Remove names every dataflow whose nodes load the model in code alone, this one from its canvas", async () => {
    // On the canvas: a node that names DDRNet in its code, with no binding.
    mockNodes = [{
      id: "n1",
      data: {
        nodeType: "curio.builtin/python-computation@1",
        code: 'model = curio_load_model("model.curio.ddrnet23-slim")\nreturn 1',
      },
    }];
    // The account's dataflows, as the usage read answers.
    mockApi.usage.mockResolvedValue([
      // This dataflow as last saved: its canvas answers for it.
      { dataflowId: "p1", dataflowName: "Street photos, as saved", nodeCount: 1, codeOnly: true },
      { dataflowId: "p2", dataflowName: "Crosswalks", nodeCount: 1, codeOnly: true },
      { dataflowId: "p3", dataflowName: "Keeps the model", nodeCount: 1, codeOnly: false },
    ]);
    renderModelDrawer();
    await modelCard("model.curio.ddrnet23-slim@1");
    fireEvent.click(tab("In project"));
    const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
    fireEvent.click(within(ddrnet).getByRole("button", { name: "Remove from project" }));
    const confirm = await screen.findByRole("dialog", { name: "Remove DDRNet23-Slim (street scenes)?" });
    expect(mockApi.usage).toHaveBeenCalledWith("model.curio.ddrnet23-slim@1");
    expect(confirm).toHaveTextContent(
      "Nodes in Crosswalks, Street photos load this model in code. " +
        "That code is left as it is, and fails once the model leaves your account.",
    );
    expect(confirm).not.toHaveTextContent("as saved");
    expect(confirm).not.toHaveTextContent("Keeps the model");
  });

  /** A card of the open drawer dropped on the canvas, of a model the dataflow
   *  lacks: the canvas asks the open drawer for its Add (`usePackageCardDrop`).
   *  The drawer looks the model up in its listings, which a card dragged from
   *  it has, so the drop comes once they are in. */
  async function dropDeepUmbrasCard(onAdded: () => void) {
    renderModelDrawer();
    await modelCard("model.scout.deep-umbra@1");
    let taken = false;
    act(() => {
      taken = packages.requestPackageAdd({ dirName: "model.scout.deep-umbra@1", kind: "model", onAdded });
    });
    expect(taken).toBe(true);
  }

  test("a card dropped on the canvas, of a model the dataflow lacks, runs the drawer's Add", async () => {
    const onAdded = jest.fn();
    await dropDeepUmbrasCard(onAdded);
    const review = await screen.findByRole("dialog", { name: "" });
    expect(review).toHaveTextContent('Add "Deep Umbra (accumulated shadows)"');
    expect(onAdded).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(within(review).getByRole("button", { name: "Add to project" }));
    });
    await waitFor(() =>
      expect(mockApi.installToProject).toHaveBeenCalledWith("p1", "model.scout.deep-umbra@1"),
    );
    await waitFor(() => expect(onAdded).toHaveBeenCalledTimes(1));
  });

  test("a drop's Add whose review is cancelled adds nothing and makes no node", async () => {
    const onAdded = jest.fn();
    await dropDeepUmbrasCard(onAdded);
    const review = await screen.findByRole("dialog", { name: "" });
    await act(async () => {
      fireEvent.click(within(review).getByRole("button", { name: "Cancel" }));
    });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "" })).toBeNull());
    expect(mockApi.installToProject).not.toHaveBeenCalled();
    expect(onAdded).not.toHaveBeenCalled();
  });

  test("the footer imports a package archive into the dataflow", async () => {
    renderModelDrawer();
    await modelCard("model.curio.ddrnet23-slim@1");
    const drawer = document.querySelector(MODEL_DRAWER) as HTMLElement;
    expect(within(drawer).getByRole("button", { name: "Import package" })).toBeInTheDocument();
    // Node-only: a model is not written from a Python function.
    expect(within(drawer).queryByRole("button", { name: /New node from a Python function/ })).toBeNull();
    const input = drawer.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(["zip"], "segformer.curio.zip");
    await act(async () => {
      fireEvent.change(input, { target: { files: [file] } });
    });
    await waitFor(() => expect(mockApi.uploadArchive).toHaveBeenCalled());
    await waitFor(() =>
      expect(mockApi.installToProject).toHaveBeenCalledWith("p1", "imported.xabc123def456@1"),
    );
  });

  test("View details opens the details modal with the model's fields", async () => {
    renderModelDrawer();
    const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
    fireEvent.click(within(ddrnet).getByRole("button", { name: "View DDRNet23-Slim (street scenes) details" }));
    const modal = await screen.findByRole("dialog", { name: "Model details" });
    expect(modal).toHaveTextContent("Weights license");
    expect(modal).toHaveTextContent("MIT; trained on Cityscapes");
    expect(modal).toHaveTextContent("Code license");
    expect(modal).toHaveTextContent("Image Segmentation");
  });

  test("a card dropped on a node that runs a model sets that node's model", async () => {
    renderModelDrawer();
    const segformer = await modelCard("imported.xabc123def456@1");
    // The card is the drag source, with the model's id on it for the canvas.
    expect(segformer).toHaveAttribute("data-model-id", "imported.xabc123def456");
    expect(segformer).toHaveAttribute("draggable", "true");
    const dataTransfer = fakeDataTransfer();
    fireEvent.dragStart(segformer, { dataTransfer });
    expect(dataTransfer.effectAllowed).toBe("copy");

    // What the node's drop handler does with that same DataTransfer.
    const node = {
      nodeId: "seg-1",
      code: 'folder = curio_load_model("model.curio.ddrnet23-slim")\nreturn segment(folder, input_1)',
    };
    const model = packages.readModelDragPayload(dataTransfer);
    expect(model?.modelId).toBe("imported.xabc123def456");
    expect(packages.canApplyModelToNode(node)).toBe(true);
    const applied = packages.applyModelToNodeData(node, model!);
    expect(applied.code).toBe(
      'folder = curio_load_model("imported.xabc123def456")\nreturn segment(folder, input_1)',
    );
    expect(applied.modelRefs).toEqual([
      { id: "imported.xabc123def456", name: "SegFormer B0 (ADE20K)" },
    ]);
  });

  test("while a card is dragged, the drawer lets the drag through to the canvas", async () => {
    renderModelDrawer();
    const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
    const root = document.querySelector(MODEL_DRAWER) as HTMLElement;
    expect(root).not.toHaveAttribute("data-dragging");
    // Text dragged out of the search box is not a card: the scrim stays.
    fireEvent.dragStart(screen.getByPlaceholderText("Search models, publishers, tags…"));
    expect(root).not.toHaveAttribute("data-dragging");

    fireEvent.dragStart(ddrnet, { dataTransfer: fakeDataTransfer() });
    expect(root).toHaveAttribute("data-dragging", "true");
    fireEvent.dragEnd(ddrnet);
    expect(root).not.toHaveAttribute("data-dragging");
  });

  test("pinned, the drawer lets the page work and is not modal; unpinned, it is modal", async () => {
    renderModelDrawer();
    await modelCard("model.curio.ddrnet23-slim@1");
    await expectThePinToLetThePageWork(MODEL_DRAWER, "Model Catalog");
  });

  test("opened on a model, as the card of a node that lacks it opens the drawer, it lists that model alone", async () => {
    const InstallDeepUmbra = () => {
      const { openModelCatalogDrawer } = useModelCatalogDrawer();
      return (
        <button type="button" onClick={() => openModelCatalogDrawer({ search: "model.scout.deep-umbra" })}>
          Install Deep Umbra…
        </button>
      );
    };
    render(
      <MemoryRouter>
        <ModelCatalogDrawerProvider>
          <InstallDeepUmbra />
        </ModelCatalogDrawerProvider>
      </MemoryRouter>,
    );
    expect(document.querySelector(MODEL_DRAWER)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Install Deep Umbra…" }));
    await modelCard("model.scout.deep-umbra@1");
    expect(card(MODEL_DRAWER, "model.curio.ddrnet23-slim@1")).toBeNull();
    expect(card(MODEL_DRAWER, "imported.xabc123def456@1")).toBeNull();
    expect(screen.getByPlaceholderText("Search models, publishers, tags…")).toHaveValue("model.scout.deep-umbra");
  });

  test("a node that does not run a model is refused", async () => {
    renderModelDrawer();
    const ddrnet = await modelCard("model.curio.ddrnet23-slim@1");
    const dataTransfer = fakeDataTransfer();
    fireEvent.dragStart(ddrnet, { dataTransfer });
    const loader = { nodeId: "load-1", code: 'return curio_data_path("data.x")' };
    expect(packages.canApplyModelToNode(loader)).toBe(false);
    expect(packages.applyModelToNodeData(loader, packages.readModelDragPayload(dataTransfer)!)).toBe(loader);
  });
});

describe("the canvas Node Catalog drawer", () => {
  test("lists no model package, in either tab, and counts none in the project", async () => {
    render(
      <MemoryRouter>
        <NodeCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />
      </MemoryRouter>,
    );
    await waitFor(() => expect(card(NODE_DRAWER, "curio.rasterization@1")).not.toBeNull());
    expect(card(NODE_DRAWER, "curio.builtin@1")).not.toBeNull();
    for (const dirName of [
      "model.curio.ddrnet23-slim@1",
      "model.scout.deep-umbra@1",
      "imported.xabc123def456@1",
    ]) {
      expect(card(NODE_DRAWER, dirName)).toBeNull();
    }
    // The lockfile's node package and the builtin, never the model package.
    expect(tab("In project")).toHaveTextContent(/^In project2$/);
    fireEvent.click(tab("In project"));
    await waitFor(() => expect(card(NODE_DRAWER, "model.curio.ddrnet23-slim@1")).toBeNull());
    expect(card(NODE_DRAWER, "curio.rasterization@1")).not.toBeNull();
  });

  test("pinned, the drawer lets the page work and is not modal; unpinned, it is modal", async () => {
    render(
      <MemoryRouter>
        <NodeCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />
      </MemoryRouter>,
    );
    await waitFor(() => expect(card(NODE_DRAWER, "curio.rasterization@1")).not.toBeNull());
    await expectThePinToLetThePageWork(NODE_DRAWER, "Node Catalog");
  });
});

describe("a package the dataflow lists and the account does not have", () => {
  // The dataflow lists Deep Umbra, which the catalog has and the account lacks:
  // its install failed when the dataflow opened. The drawer said only that the
  // dataflow had it, and offered nothing but Remove.
  const DEEP_UMBRA = "model.scout.deep-umbra@1";
  const DDRNET = "model.curio.ddrnet23-slim@1";
  const accountHas = (...rows: unknown[]) => ({ packages: [ddrnetPackage(), builtinPackage(), ...rows] });
  beforeEach(() => {
    mockLockfile = [DDRNET, DEEP_UMBRA];
    mockApi.getProjectPackages.mockResolvedValue({ packages: mockLockfile });
    mockApi.listInstalled.mockResolvedValue(accountHas());
  });

  const button = (row: HTMLElement, name: string) => within(row).queryByRole("button", { name });

  /** The registry holds Deep Umbra's node, as once the account has the package. */
  const registerDeepUmbra = () =>
    registerNode({
      id: "model.scout.deep-umbra/accumulated-shadow@1",
      source: "package",
      package: { packageId: "model.scout.deep-umbra", major: 1, version: "1.0.0" },
    } as unknown as NodeDescriptor);
  afterEach(() => { act(() => clearPackageNodes()); });

  test.each(["Browse all", "In project"] as const)("%s offers Install beside Remove, on that one alone", async (name) => {
    renderModelDrawer();
    await modelCard(DDRNET);
    expect(tab("In project")).toHaveTextContent(/^In project2$/);
    fireEvent.click(tab(name));

    const deepUmbra = await modelCard(DEEP_UMBRA);
    expect(button(deepUmbra, "Install")).toBeEnabled();
    expect(button(deepUmbra, "Remove from project")).toBeEnabled();
    expect(button(deepUmbra, "Add to project")).toBeNull();

    const ddrnet = await modelCard(DDRNET);
    expect(button(ddrnet, "Install")).toBeNull();
    expect(button(ddrnet, "Remove from project")).toBeEnabled();
  });

  test("the Node Catalog offers it on a node package", async () => {
    mockLockfile = ["curio.rasterization@1"];
    render(
      <MemoryRouter>
        <NodeCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />
      </MemoryRouter>,
    );
    await waitFor(() => expect(card(NODE_DRAWER, "curio.rasterization@1")).not.toBeNull());
    expect(button(card(NODE_DRAWER, "curio.rasterization@1")!, "Install")).toBeEnabled();
    expect(button(card(NODE_DRAWER, "curio.builtin@1")!, "Install")).toBeNull();
  });

  test("Install reviews the package, installs it, and leaves Remove alone on its card", async () => {
    let installed!: (result: unknown) => void;
    mockApi.installToProject.mockReturnValue(new Promise((resolve) => { installed = resolve; }));
    renderModelDrawer();
    fireEvent.click(button(await modelCard(DEEP_UMBRA), "Install")!);
    const review = await screen.findByRole("dialog", { name: "" });
    expect(review).toHaveTextContent('Add "Deep Umbra (accumulated shadows)"');
    await act(async () => {
      fireEvent.click(within(review).getByRole("button", { name: "Install" }));
    });
    expect(mockApi.installToProject).toHaveBeenCalledWith("p1", DEEP_UMBRA);
    expect(within(review).getByRole("button", { name: "Installing…" })).toBeDisabled();

    // The registry has the package before the drawer has listed the account
    // again, and the review is open until then: its button keeps its words.
    let listed!: (rows: unknown) => void;
    mockApi.listInstalled.mockReturnValue(new Promise((resolve) => { listed = resolve; }));
    await act(async () => installed({ packages: mockLockfile }));
    act(() => registerDeepUmbra());
    expect(within(review).getByRole("button", { name: "Installing…" })).toBeDisabled();

    await act(async () => listed(accountHas(deepUmbraPackage())));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "" })).toBeNull());
    const deepUmbra = await modelCard(DEEP_UMBRA);
    expect(button(deepUmbra, "Install")).toBeNull();
    expect(button(deepUmbra, "Remove from project")).toBeEnabled();
  });

  test("Curio installing it by itself is no time for Install, which is there once that has failed", async () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const { startInstalling } = require("../../registry/installingPackages");
    const done = startInstalling([DEEP_UMBRA]);
    renderModelDrawer();
    const deepUmbra = await modelCard(DEEP_UMBRA);
    expect(button(deepUmbra, "Install")).toBeNull();
    expect(button(deepUmbra, "Remove from project")).toBeEnabled();
    act(() => done());
    expect(button(deepUmbra, "Install")).toBeEnabled();
  });

  test("a package that reached the account while the drawer is open offers no Install", async () => {
    // An agent, a dropped scenario and a node saved as a package each add one
    // without a word to an open drawer, whose listing is then behind.
    renderModelDrawer();
    const deepUmbra = await modelCard(DEEP_UMBRA);
    expect(button(deepUmbra, "Install")).toBeEnabled();
    act(() => registerDeepUmbra());
    expect(button(deepUmbra, "Install")).toBeNull();
  });

  test("someone else's dataflow offers none: its owner's copy is what its nodes run", async () => {
    mockViewerMode = "shared";
    renderModelDrawer();
    expect(button(await modelCard(DEEP_UMBRA), "Install")).toBeNull();
  });

  test("a package whose copy in the account is an older one keeps Update", async () => {
    mockApi.listInstalled.mockResolvedValue(accountHas(deepUmbraPackage({ version: "0.9.0" })));
    renderModelDrawer();
    const deepUmbra = await modelCard(DEEP_UMBRA);
    expect(button(deepUmbra, "Update")).toBeEnabled();
    expect(button(deepUmbra, "Install")).toBeNull();
  });
});

describe("the node's drop handler", () => {
  const styles = read("components/styles.tsx");

  test("reads a model drag and applies it, or says why it cannot", () => {
    expect(styles).toContain("readModelDragPayload(e.dataTransfer)");
    expect(styles).toContain("canApplyModelToNode(live)");
    expect(styles).toContain("applyModelToNodeData(live, model)");
    expect(styles).toContain("showToast(`Model set to ${model.name}`, \"success\")");
    expect(styles).toContain('showToast("This node does not run a model", "warning")');
  });

  test("applies the editor's live text, not a stale copy", () => {
    expect(styles).toContain("code: code ?? data.code ?? data.defaultCode");
  });

  test("listens in the capture phase, ahead of Monaco, and accepts every model dragover", () => {
    // A refused dragover cancels the drop, and then the refusal toast could
    // never fire; a bubble-phase listener loses the event to Monaco.
    expect(styles).toContain('el.addEventListener("dragover", handleDragOver, true)');
    expect(styles).toContain('el.addEventListener("drop", handleDrop, true)');
    const over = styles.slice(styles.indexOf("const handleDragOver = (e: DragEvent) => {"));
    const modelBranch = over.slice(0, over.indexOf("if (!hasDatasetDrag(e.dataTransfer)) return;"));
    expect(modelBranch).toContain("hasModelDrag(e.dataTransfer)");
    expect(modelBranch).toContain("e.preventDefault()");
    expect(modelBranch).not.toContain("canApply");
  });

  test("takes the model drag from the packages service", () => {
    expect(styles).toMatch(/from "\.\.\/services\/packages(\/modelApplication)?"/);
    expect(styles).not.toContain("services/modelCatalog");
  });
});
