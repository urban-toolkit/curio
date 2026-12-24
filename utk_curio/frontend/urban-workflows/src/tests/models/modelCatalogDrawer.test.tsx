/**
 * The canvas Model Catalog drawer: the Node Catalog drawer's code, listing the
 * model packages (kind `model`) through the same services, with the same tabs,
 * Add, Remove, Import and restart notice. The Node Catalog drawer lists none of
 * them. A package the dataflow lists and the account does not have, as after an
 * install that failed, offers Install beside Remove, in either catalog. One the
 * catalog lacks too has a row that says so. Someone else's dataflow offers no
 * Remove. Until its listings are read, either drawer says that it is loading.
 * And a model dropped from a card onto a node.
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
import { startInstalling } from "../../registry/installingPackages";
import { clearPackageNodes, registerNode } from "../../registry/nodeRegistry";
import { setCurrentProjectPackages } from "../../registry/projectPackagesStore";
import { registryLoadSettled, registryLoadStarted } from "../../registry/registryReadiness";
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
// eslint-disable-next-line @typescript-eslint/no-var-requires
const nodeRegistry = require("../../registry/nodeRegistry");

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

const nodeDrawer = () => (
  <MemoryRouter>
    <NodeCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />
  </MemoryRouter>
);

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

describe("a drawer whose listings have not arrived", () => {
  // It said that nothing matched the filters, as it does of a search.
  const DRAWERS: Array<[string, string, () => unknown]> = [
    ["Node Catalog", "packages", () => render(nodeDrawer())],
    ["Model Catalog", "models", renderModelDrawer],
  ];
  const TABS = ["Browse all", "In project"] as const;
  /** What the open tab says in place of cards. */
  const says = () => screen.queryByText(/^(Loading|No) (packages|models)/);

  test.each(DRAWERS)("the %s says it is loading, in either tab", async (_name, items, open) => {
    const answer = await mockApi.listInstalled();
    let read!: (answer: unknown) => void;
    mockApi.listInstalled.mockReturnValue(new Promise((resolve) => { read = resolve; }));
    open();
    for (const name of TABS) {
      fireEvent.click(tab(name));
      expect(says()).toHaveTextContent(`Loading ${items}…`);
      expect(says()).toHaveAttribute("aria-busy", "true");
    }

    await act(async () => read(answer));
    for (const name of TABS) {
      fireEvent.click(tab(name));
      expect(says()).toBeNull();
    }
  });

  test.each(DRAWERS)("the %s says only that they could not be read, when they could not", async (_name, _items, open) => {
    const warnings = jest.spyOn(console, "warn").mockImplementation(() => {});
    mockApi.catalog.mockRejectedValue(new Error("no network"));
    open();
    expect(await screen.findByText("Couldn't load catalog: no network")).toBeInTheDocument();
    for (const name of TABS) {
      fireEvent.click(tab(name));
      expect(says()).toBeNull();
    }
    warnings.mockRestore();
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
    const done = startInstalling([DEEP_UMBRA]);
    renderModelDrawer();
    const deepUmbra = await modelCard(DEEP_UMBRA);
    expect(button(deepUmbra, "Install")).toBeNull();
    expect(button(deepUmbra, "Remove from project")).toBeEnabled();
    act(() => done());
    expect(button(deepUmbra, "Install")).toBeEnabled();
  });

  test.each(["Browse all", "In project"] as const)("%s says Installing… meanwhile, on that one alone", async (name) => {
    const done = startInstalling([DEEP_UMBRA]);
    renderModelDrawer();
    await modelCard(DDRNET);
    fireEvent.click(tab(name));
    const deepUmbra = await modelCard(DEEP_UMBRA);
    const said = within(deepUmbra).getAllByRole("button").map((each) => each.textContent);
    expect(said.slice(-2)).toEqual(["Installing…", "Remove from project"]);
    expect(button(deepUmbra, "Installing…")).toBeDisabled();
    expect(button(await modelCard(DDRNET), "Installing…")).toBeNull();
    act(() => done());
    expect(button(deepUmbra, "Installing…")).toBeNull();
  });

  test("Remove says that nothing else changes, unless Curio is installing it meanwhile", async () => {
    const done = startInstalling([DEEP_UMBRA]);
    renderModelDrawer();
    const deepUmbra = await modelCard(DEEP_UMBRA);
    const question = async () => {
      fireEvent.click(button(deepUmbra, "Remove from project")!);
      return screen.findByRole("dialog", { name: "Remove Deep Umbra (accumulated shadows)?" });
    };
    const meanwhile = await question();
    expect(meanwhile).toHaveTextContent("it is also deleted from your account");
    fireEvent.click(within(meanwhile).getByRole("button", { name: "Cancel" }));

    act(() => done());
    mockApi.usage.mockClear();
    const asked = await question();
    expect(asked).toHaveTextContent("Your account has no copy of it, so nothing else changes.");
    expect(asked).not.toHaveTextContent("deleted from your account");
    // No code stops working with a copy that is not there.
    expect(mockApi.usage).not.toHaveBeenCalled();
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

  test.each(["Browse all", "In project"] as const)(
    "%s of someone else's dataflow lists it with the others, and only its owner takes any of them off",
    async (name) => {
      mockViewerMode = "shared";
      renderModelDrawer();
      await modelCard(DDRNET);
      expect(tab("In project")).toHaveTextContent(/^In project2$/);
      fireEvent.click(tab(name));
      expect(button(await modelCard(DEEP_UMBRA), "View details")).toBeEnabled();
      expect(card(MODEL_DRAWER, DDRNET)).not.toBeNull();
      expect(screen.queryByRole("button", { name: "Remove from project" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Install" })).toBeNull();
    },
  );

  test("a package whose copy in the account is an older one keeps Update", async () => {
    mockApi.listInstalled.mockResolvedValue(accountHas(deepUmbraPackage({ version: "0.9.0" })));
    renderModelDrawer();
    const deepUmbra = await modelCard(DEEP_UMBRA);
    expect(button(deepUmbra, "Update")).toBeEnabled();
    expect(button(deepUmbra, "Install")).toBeNull();
  });
});

describe("a package the dataflow lists and neither the account nor the catalog has", () => {
  // As in a dataflow someone shared whose package they never did. The In
  // project tab counted it and had no row for it.
  const NOISE_MAP = "citylab.noise-map@1";
  const RASTERIZATION = "curio.rasterization@1";
  const BUILTIN = "curio.builtin@1";
  const NOT_THE_ACCOUNT = "Neither your account nor the catalog has this package.";
  const NOT_THE_OWNER = "Neither the dataflow's owner nor the catalog has this package.";

  let warnings: jest.SpyInstance;
  beforeEach(() => {
    mockLockfile = [RASTERIZATION, NOISE_MAP];
    // The registry has read the account's packages, as on a canvas that is open.
    registryLoadStarted();
    registryLoadSettled();
    warnings = jest.spyOn(console, "warn").mockImplementation(() => {});
  });
  afterEach(() => {
    act(() => {
      clearPackageNodes();
      nodeRegistry.setOwnersCopies?.(null);
    });
    warnings.mockRestore();
  });

  /** The Node Catalog drawer on its In project tab, once its listings are read. */
  async function openInProject() {
    const drawer = render(nodeDrawer());
    await waitFor(() => expect(card(NODE_DRAWER, BUILTIN)).not.toBeNull());
    fireEvent.click(tab("In project"));
    return drawer;
  }

  /** The packages of the open tab's cards, in their order. */
  const rows = () =>
    Array.from(document.querySelectorAll(`${NODE_DRAWER} article`), (each) => each.getAttribute("data-pkg-dir"));
  const row = () => card(NODE_DRAWER, NOISE_MAP)!;
  const buttons = (each: HTMLElement) =>
    within(each).queryAllByRole("button").map((one) => one.getAttribute("aria-label") ?? one.textContent);

  /** The registry holds a node of the package: the account's copy, or its owner's. */
  const registerNoiseMap = (says: { ownersCopy?: boolean } = {}) =>
    registerNode({
      id: "citylab.noise-map/levels@1",
      label: "Noise levels",
      category: "computation",
      source: "package",
      package: {
        packageId: "citylab.noise-map", major: 1, version: "1.4.0", name: "City noise", publisher: "City Lab", ...says,
      },
    } as unknown as NodeDescriptor);
  /** The registry has read what someone else's dataflow uses of its owner's packages: *rows*. */
  const ownerHas = (...rows: unknown[]) => nodeRegistry.setOwnersCopies?.(rows);

  /** The question its row's Remove asks. */
  const askToRemove = () => {
    fireEvent.click(within(row()).getByRole("button", { name: "Remove from project" }));
    return screen.findByRole("dialog", { name: "Remove Noise Map?" });
  };
  const confirm = (question: HTMLElement) =>
    act(async () => {
      fireEvent.click(within(question).getByRole("button", { name: "Remove" }));
    });

  test("has a row that says so, with Remove alone, as the tab counts it", async () => {
    await openInProject();
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    expect(tab("In project")).toHaveTextContent(/^In project3$/);
    expect(within(row()).getByRole("heading", { name: "Noise Map" })).toBeInTheDocument();
    expect(within(row()).getByText("citylab.noise-map · v1")).toBeInTheDocument();
    expect(within(row()).getByText(NOT_THE_ACCOUNT)).toBeInTheDocument();
    expect(buttons(row())).toEqual(["Remove from project"]);
    expect(within(row()).getByRole("button")).toBeEnabled();
    expect(row()).not.toHaveAttribute("draggable");
    expect(document.querySelectorAll(`[data-pkg-dir="${NOISE_MAP}"]`)).toHaveLength(1);
  });

  test("the Model Catalog neither counts nor lists it: that is the Node Catalog's to say", async () => {
    mockLockfile = ["model.curio.ddrnet23-slim@1", NOISE_MAP];
    renderModelDrawer();
    await modelCard("model.curio.ddrnet23-slim@1");
    expect(tab("In project")).toHaveTextContent(/^In project1$/);
    fireEvent.click(tab("In project"));
    expect(card(MODEL_DRAWER, "model.curio.ddrnet23-slim@1")).not.toBeNull();
    expect(card(MODEL_DRAWER, NOISE_MAP)).toBeNull();
  });

  test("on someone else's dataflow the row says it of the owner, and no card of either tab has Remove", async () => {
    // Rasterization is in the catalog and not in this account.
    mockViewerMode = "shared";
    mockApi.listInstalled.mockResolvedValue({ packages: [builtinPackage()] });
    ownerHas();
    await openInProject();
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    expect(tab("In project")).toHaveTextContent(/^In project3$/);
    expect(row()).toHaveTextContent(NOT_THE_OWNER);
    expect(buttons(row())).toEqual([]);
    expect(buttons(card(NODE_DRAWER, RASTERIZATION)!)).toEqual(["View Rasterization details", "View details"]);

    fireEvent.click(tab("Browse all"));
    expect(rows()).toContain(RASTERIZATION);
    expect(screen.queryByRole("button", { name: "Remove from project" })).toBeNull();
  });

  test("on someone else's dataflow one its owner has is an ordinary card, once the registry has it", async () => {
    mockViewerMode = "shared";
    registryLoadStarted();
    await openInProject();
    expect(rows()).toEqual([BUILTIN, RASTERIZATION]);

    act(() => {
      registerNoiseMap({ ownersCopy: true });
      registryLoadSettled();
    });
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    expect(within(row()).getByRole("heading", { name: "City noise" })).toBeInTheDocument();
    expect(within(row()).getByText("City Lab · v1.4.0 · computation · 1 node")).toBeInTheDocument();
    expect(row()).not.toHaveTextContent("Neither");
    // No listing says more of it, so it has no details to open.
    expect(buttons(row())).toEqual(["View City noise details"]);
    expect(within(row()).getByRole("button")).toBeDisabled();
  });

  test("on someone else's dataflow one of its owner's that defines no node is an ordinary card too", async () => {
    // A package of modules alone: no node of the registry names it.
    mockViewerMode = "shared";
    ownerHas(rasterizationPackage({
      packageId: "citylab.noise-map", dirName: NOISE_MAP, name: "City noise", publisher: "City Lab", version: "1.4.0",
      templates: [],
    }));
    await openInProject();
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    expect(within(row()).getByText("City Lab · v1.4.0 · package · 0 nodes")).toBeInTheDocument();
    expect(row()).not.toHaveTextContent("Neither");
  });

  test("on someone else's dataflow no row says so while its owner's packages have not been read", async () => {
    // As after a read of them that failed.
    mockViewerMode = "shared";
    await openInProject();
    expect(rows()).toEqual([BUILTIN, RASTERIZATION]);
    act(() => ownerHas());
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    expect(row()).toHaveTextContent(NOT_THE_OWNER);
    act(() => nodeRegistry.setOwnersCopies(null));
    expect(rows()).toEqual([BUILTIN, RASTERIZATION]);
  });

  test("one that has reached the account since the listing is an ordinary card", async () => {
    await openInProject();
    // The owner's copy of a dataflow that was left is none of the account's.
    act(() => registerNoiseMap({ ownersCopy: true }));
    expect(row()).toHaveTextContent(NOT_THE_ACCOUNT);

    act(() => registerNoiseMap());
    expect(row()).toHaveTextContent("City Lab · v1.4.0");
    expect(row()).not.toHaveTextContent(NOT_THE_ACCOUNT);
    expect(buttons(row())).toEqual(["View City noise details", "Remove from project"]);
  });

  test("a search finds the row by its name and by its id, and leaves it out otherwise", async () => {
    await openInProject();
    const search = (text: string) => {
      fireEvent.change(screen.getByPlaceholderText("Search packages, publishers, tags…"), { target: { value: text } });
      return rows();
    };
    expect(search("noise m")).toEqual([NOISE_MAP]);
    expect(search("citylab")).toEqual([NOISE_MAP]);
    expect(search("raster")).toEqual([RASTERIZATION]);
    expect(search("nothing of the kind")).toEqual([]);
    expect(screen.getByText("No packages match the current filters.")).toBeInTheDocument();
    expect(tab("In project")).toHaveTextContent(/^In project3$/);
  });

  test.each(["catalog", "listInstalled"] as const)("no row says so while %s is still to be read", async (listing) => {
    const answer = await mockApi[listing]();
    let read!: (answer: unknown) => void;
    mockApi[listing].mockReturnValue(new Promise((resolve) => { read = resolve; }));
    render(nodeDrawer());
    await act(async () => { fireEvent.click(tab("In project")); });
    expect(rows()).toEqual([]);

    await act(async () => read(answer));
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
  });

  test("no row says so when the listings cannot be read: the drawer says that", async () => {
    const answer = await mockApi.catalog();
    const failed = () => screen.queryByText("Couldn't load catalog: no network");
    mockApi.catalog.mockRejectedValue(new Error("no network"));
    render(nodeDrawer());
    fireEvent.click(tab("In project"));
    await waitFor(() => expect(failed()).toBeInTheDocument());
    expect(rows()).toEqual([]);

    mockApi.catalog.mockResolvedValue(answer);
    await act(async () => packages.notifyPackageCatalogRefresh());
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);

    fireEvent.click(screen.getByRole("button", { name: "Dismiss error" }));
    mockApi.catalog.mockRejectedValue(new Error("no network"));
    await act(async () => packages.notifyPackageCatalogRefresh());
    expect(failed()).toBeInTheDocument();
    expect(rows()).toEqual([BUILTIN, RASTERIZATION]);
  });

  test("one just listed waits for the registry, and a row that is there stays as it reads again", async () => {
    // An agent's install and a node saved as a package put the package on the
    // list as the registry starts to read the account.
    mockLockfile = [RASTERIZATION];
    await openInProject();
    mockLockfile = [RASTERIZATION, NOISE_MAP];
    act(() => registryLoadStarted());
    expect(tab("In project")).toHaveTextContent(/^In project3$/);
    expect(rows()).toEqual([BUILTIN, RASTERIZATION]);

    act(() => registryLoadSettled());
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    act(() => registryLoadStarted());
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    act(() => registryLoadSettled());
  });

  test("one being imported is never said to be missing before the account is listed again", async () => {
    const imported = rasterizationPackage({ packageId: "citylab.noise-map", dirName: NOISE_MAP, name: "City noise" });
    mockLockfile = [RASTERIZATION];
    mockApi.uploadArchive.mockResolvedValue({ package: imported });
    mockApi.installToProject.mockResolvedValue({ packages: [RASTERIZATION, NOISE_MAP] });
    (setCurrentProjectPackages as jest.Mock).mockImplementationOnce((dirNames: string[]) => {
      mockLockfile = dirNames;
    });
    const drawer = await openInProject();
    let listed!: (rows: unknown) => void;
    mockApi.listInstalled.mockReturnValue(new Promise((resolve) => { listed = resolve; }));

    const input = document.querySelector(`${NODE_DRAWER} input[type="file"]`) as HTMLInputElement;
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(["zip"], "noise-map.curio.zip")] } });
    });
    await waitFor(() => expect(mockApi.listInstalled).toHaveBeenCalledTimes(2));
    drawer.rerender(nodeDrawer());
    expect(tab("In project")).toHaveTextContent(/^In project3$/);
    expect(rows()).toEqual([BUILTIN, RASTERIZATION]);

    await act(async () => listed({ packages: [builtinPackage(), rasterizationPackage(), imported] }));
    expect(rows()).toEqual([BUILTIN, RASTERIZATION, NOISE_MAP]);
    expect(row()).toHaveTextContent("City noise");
    expect(row()).not.toHaveTextContent("Neither");
  });

  test("while Curio looks for it, as the dataflow opens, the row is the same", async () => {
    // Curio installs from the catalog alone: there is no install to wait for.
    const done = startInstalling([NOISE_MAP]);
    await openInProject();
    const meanwhile = row().textContent;
    act(() => done());
    expect(meanwhile).toContain(NOT_THE_ACCOUNT);
    expect(meanwhile).toBe(row().textContent);
  });

  test("Remove says that nothing else changes, and takes it off the dataflow's list", async () => {
    let removed!: (result: unknown) => void;
    mockApi.uninstallFromProject.mockReturnValue(new Promise((resolve) => { removed = resolve; }));
    await openInProject();
    const question = await askToRemove();
    expect(question).toHaveTextContent("Remove Noise Map (citylab.noise-map@1) from this project?");
    expect(question).toHaveTextContent("Your account has no copy of it, so nothing else changes.");
    expect(question).not.toHaveTextContent("deleted from your account");
    expect(mockApi.uninstallFromProject).not.toHaveBeenCalled();

    await confirm(question);
    await waitFor(() => expect(mockApi.uninstallFromProject).toHaveBeenCalledWith("p1", NOISE_MAP));
    expect(within(row()).getByRole("button", { name: "Remove from project" })).toBeDisabled();
    await act(async () => removed({ packages: [RASTERIZATION] }));
    expect(mockShowToast).toHaveBeenCalledWith("Removed Noise Map from this project.", "success");
  });

  test("Remove of a package the account has says what may go with it", async () => {
    await openInProject();
    fireEvent.click(within(card(NODE_DRAWER, RASTERIZATION)!).getByRole("button", { name: "Remove from project" }));
    const question = await screen.findByRole("dialog", { name: "Remove Rasterization?" });
    expect(question).toHaveTextContent(
      "If no other dataflow uses it and no other package needs it, it is also deleted from your account",
    );
    expect(question).not.toHaveTextContent("Your account has no copy of it");
  });

  test("a Remove refused while a node uses it says why, and leaves the row", async () => {
    const why = "1 node on this canvas uses citylab.noise-map@1. Delete it first.";
    mockApi.uninstallFromProject.mockRejectedValue(Object.assign(new Error("HTTP 409"), { body: { error: why } }));
    await openInProject();
    await confirm(await askToRemove());
    expect(await screen.findByText(`Couldn't remove Noise Map: ${why}`)).toBeInTheDocument();
    expect(within(row()).getByRole("button", { name: "Remove from project" })).toBeEnabled();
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
