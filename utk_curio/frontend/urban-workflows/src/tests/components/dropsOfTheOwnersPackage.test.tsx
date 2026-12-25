/**
 * A node of a package only the dataflow's owner has, dropped on the canvas of
 * an editor she invited.
 *
 * Ana's dataflow uses a package and a model of hers that Bob's account lacks:
 * his canvas lists them from her copies (`ownersCopy`). She can save either
 * again at any time, so each drop reads her copy as it is now, its listing and
 * its starters, then makes the node with that code and those widgets: from a
 * tile, and from a package's card, a model's among them. When her copy cannot
 * be read, the node is made with neither. A node of Bob's own package is made
 * at once, and its editor brings the code.
 *
 * MainCanvas is drawn with React Flow itself and the real node registry, its
 * providers, menus and panels stubbed as in mainCanvasShiftDrag. The test holds
 * Ana's store: the registry's refresh lists it, and the request for the
 * starters is answered from it.
 */
import React from "react";
import { act, createEvent, fireEvent, render } from "@testing-library/react";
import { ReactFlowProvider } from "reactflow";

let mockFlow: any = null;
const mockCollab = { role: "editor" };
const mockMotionHint = { onMoveStart: jest.fn(), onMove: jest.fn(), onMoveEnd: jest.fn() };
/** The starters of Bob's account, which hold none of Ana's. */
const mockOwnStarters = () => [];
const mockCreateCodeNode = jest.fn((_type: string, options?: any) => ({ id: options?.nodeId ?? "made" }));
const mockAskForPackage = jest.fn(async (_pkg: unknown, _how?: unknown) => true);

jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow }));
jest.mock("../../providers/CollaborationProvider", () => ({ useCollab: () => mockCollab }));
jest.mock("../../providers/packages/PackagePaletteContext", () => ({
  usePackagePalette: () => ({ setActivePackageKey: jest.fn() }),
}));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../providers/StarterProvider", () => ({
  useStarterContext: () => ({ getStarters: mockOwnStarters }),
}));
jest.mock("../../providers/modelCatalog", () => ({
  useModelCatalogDrawer: () => ({ openModelCatalogDrawer: jest.fn() }),
}));
jest.mock("../../providers/agents", () => ({
  AgentAttachmentsProvider: ({ children }: any) => <>{children}</>,
  useAgentsDataflowId: () => null,
}));
jest.mock("../../registry/packageRegistryBootstrap", () => ({ refreshPackageRegistry: () => mockRefresh() }));
jest.mock("../../components/packages/useAskForPackage", () => ({ useAskForPackage: () => mockAskForPackage }));
jest.mock("../../components/datasets/catalog/datasetDetailsContext", () => ({
  useDatasetDetails: () => ({ openDatasetDetails: jest.fn() }),
  viewDatasetDetailsToast: jest.fn(),
}));
jest.mock("../../hook/useGraphEditGates", () => ({
  useGraphEditGates: () => ({ connect: true, drop: true, delete: true }),
}));
jest.mock("../../hook/usePosition", () => ({ usePosition: () => ({ getPosition: () => ({ x: 0, y: 0 }) }) }));
jest.mock("../../hook/useRunSelectedNodeShortcut", () => ({ useRunSelectedNodeShortcut: () => undefined }));
jest.mock("../../hook/useViewportMotionHint", () => ({ useViewportMotionHint: () => mockMotionHint }));
jest.mock("../../hook/useCode", () => ({ useCode: () => ({ createCodeNode: mockCreateCodeNode }) }));
jest.mock("../../hook/useSharedView", () => ({ useSharedView: () => false }));
jest.mock("../../components/UniversalNode", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/BiDirectionalEdge", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/UniDirectionalEdge", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/VersionBadge", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/menus", () => ({ ToolsMenu: () => null, UpMenu: () => null }));
jest.mock("../../components/notebook/NotebookRunAll", () => ({ NotebookRunAll: () => null }));
jest.mock("../../components/agents/attach/AgentDockOverlay", () => ({ AgentDockOverlay: () => null }));
jest.mock("../../components/agents/attach/AgentDock", () => ({ AgentDock: () => null }));
jest.mock("../../components/scenarios/useScenarioDrop", () => ({ useScenarioDrop: () => jest.fn() }));
jest.mock("../../components/scenarios/ScenarioLayers", () => ({
  BOX_WIDTH: 0,
  boxLayout: () => ({ height: 0 }),
  scenarioLayersExtent: () => [],
}));
jest.mock("../../components/scenarios/CanvasScenarioLayers", () => ({ CanvasScenarioLayers: () => null }));
jest.mock("../../services/datasetCatalog", () => ({
  buildDatasetLoaderNodeOptions: jest.fn(),
  hasDatasetDrag: () => false,
  readDatasetDragPayload: () => null,
}));
jest.mock("../../services/scenarioCatalog/scenarioDrag", () => ({
  endScenarioDrag: jest.fn(),
  hasScenarioDrag: () => false,
  readScenarioDragPayload: () => null,
}));
jest.mock("../../services/agents", () => ({
  agentsApi: {},
  agentsOnCanvas: (role: string) => ({ drives: role !== "watcher", installsWaitForOwner: role === "editor" }),
  readAgentDragCoord: () => null,
  notifyAgentDockRefresh: jest.fn(),
  resolveAgentDropTarget: jest.fn(),
  hasAgentDrag: () => false,
}));
jest.mock("../../utils/flowNodeCanonicalType", () => ({ getFlowNodeCanonicalType: () => "" }));
jest.mock("../../utils/agentDropHover", () => ({ clearAgentDropHover: jest.fn(), setAgentDropHoverEdgeId: jest.fn() }));
jest.mock("../../utils/agentDropAttach", () => ({ attachAgentOnDrop: jest.fn() }));
jest.mock("../../utils/focusDatasetNodes", () => ({ frameNodesInView: jest.fn(), revealRectInView: jest.fn() }));
jest.mock("../../utils/scenarios/scenarioCanvasView", () => ({
  scenarioCanvasView: (nodes: unknown, edges: unknown) => ({ nodes, edges, boxes: [] }),
}));
jest.mock("../../utils/canvasExtent", () => ({
  computeTranslateExtent: () => [[-100000, -100000], [100000, 100000]],
}));
jest.mock("../../utils/notebookLayout", () => ({ notebookFlowProps: () => ({}) }));
jest.mock("../../utils/fitViewWithMenuOffset", () => ({
  CANVAS_TITLE_ATTR: "data-curio-canvas-title",
  fitViewWithMenuOffset: jest.fn(),
  fitViewWithMenuOffsetNow: jest.fn(),
  setDrawnBeside: jest.fn(),
  topOverlayBottom: () => null,
  // What MainCanvas's useFlowInSight calls on a scroll or a keyboard's focus.
  paneInSight: () => null,
  setViewportNow: jest.fn(() => false),
}));

import { MainCanvas } from "../../components/MainCanvas";
import { clearPackageNodes, registerNode } from "../../registry/nodeRegistry";
import { clearCurrentProject, markOpenedFromLink, setCurrentProject } from "../../registry/projectPackagesStore";
import type { NodeDescriptor } from "../../registry/types";
import { PACKAGE_CARD_DRAG_MIME } from "../../services/packages/packageCardDrag";

// jsdom polyfills React Flow needs (as in mainCanvasShiftDrag).
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
  (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

const DATAFLOW = "anas-dataflow";
const DEPTH = "ai.test.flood-tools/depth@1";
const RELIEF = "ai.test.local-relief/relief@1";
const RELIEF_MODEL = { id: "ai.test.local-relief", name: "Local relief" };
/** The node of Bob's own package. */
const HEIGHT = "ai.test.bobs-tools/height@1";
const PACKAGES = ["ai.test.flood-tools@1", "ai.test.local-relief@1", "ai.test.bobs-tools@1"];

/** Ana's two saves of her packages, each by the default it gives their widget. */
const FIRST = 2;
const AGAIN = 7;
/** What her store holds now. */
let hers = FIRST;
let listingFails = false;
let startersFail = false;
/** The dataflow each request for the starters named, and what its answer waits for. */
let asked: (string | null)[] = [];
let answer: Promise<void> = Promise.resolve();

/** The code a node of Ana's *nodeType* starts with, in her save *save*. */
const codeOf = (nodeType: string, save: number) =>
  nodeType === RELIEF
    ? `return curio_load_model("${RELIEF_MODEL.id}").run(input_0, [!! limit !!] * ${save})`
    : `return [!! limit !!] * ${save}`;

/** The registry as a read of the packages leaves it: Ana's from her copies, and Bob's own. */
function listPackages() {
  clearPackageNodes();
  const list = (id: string, pkg: object) => registerNode({
    id,
    source: "package",
    editor: "code",
    label: "Flood depth",
    inPalette: true,
    widgets: [{ name: "limit", type: "number", label: "Limit", default: hers }],
    package: { packageId: id.split("/")[0], major: 1, version: "1.0.0", ...pkg },
  } as unknown as NodeDescriptor);
  list(DEPTH, { ownersCopy: true, source: "sources/depth.py" });
  list(RELIEF, { ownersCopy: true, kind: "model", defaultCellStarter: "run" });
  list(HEIGHT, { source: "sources/height.py" });
}

const mockRefresh = jest.fn(async () => {
  if (!listingFails) listPackages();
});

/** A node's tile, dragged from the palette. */
const tile = (nodeType: string) => ({
  types: ["application/reactflow"],
  files: [],
  getData: (type: string) => (type === "application/reactflow" ? nodeType : ""),
});

/** The card of the package of *nodeType*, its one node, or of the model *model* it runs. */
function card(nodeType: string, model?: { id: string; name: string }) {
  const packageId = nodeType.split("/")[0];
  const payload = JSON.stringify({
    dirName: `${packageId}@1`, name: packageId, kind: model ? "model" : "node",
    nodes: [{ nodeType, label: "Flood depth", model }],
  });
  return {
    types: [PACKAGE_CARD_DRAG_MIME],
    files: [],
    getData: (type: string) => (type === PACKAGE_CARD_DRAG_MIME ? payload : ""),
  };
}

/** Each way to drop a node of Ana's packages, with the node it makes. */
const DROPS: [string, object, string][] = [
  ["a tile", tile(DEPTH), DEPTH],
  ["a package's card", card(DEPTH), DEPTH],
  ["a model's card", card(RELIEF, RELIEF_MODEL), RELIEF],
];

/** Bob's canvas of Ana's dataflow, and what takes its drops. */
function drawCanvas(): HTMLElement {
  const view = render(
    <ReactFlowProvider>
      <MainCanvas />
    </ReactFlowProvider>,
  );
  return view.container.querySelector(".curio-canvas-drop-target") as HTMLElement;
}

/** A drop at (300, 200) of the window, set on the event as in dropsWhileTheDataflowOpens. */
function drop(target: HTMLElement, dataTransfer: object) {
  const event = createEvent.drop(target, { dataTransfer });
  Object.defineProperty(event, "clientX", { value: 300 });
  Object.defineProperty(event, "clientY", { value: 200 });
  fireEvent(target, event);
}

/** Let every answer already sent reach the page. */
const settle = () => act(async () => {
  await new Promise((resolve) => setTimeout(resolve, 0));
});

/** The nodes made so far: each one's type, its code, and its widgets with their defaults. */
const made = () => mockCreateCodeNode.mock.calls.map(([nodeType, options]) => [
  nodeType,
  options?.code,
  options?.widgets?.map((widget: any) => [widget.name, widget.default]),
]);

const originalFetch = global.fetch;
let consoleError: jest.SpyInstance;

beforeEach(() => {
  jest.clearAllMocks();
  hers = FIRST;
  listingFails = false;
  startersFail = false;
  asked = [];
  answer = Promise.resolve();
  mockFlow = {
    nodes: [],
    edges: [],
    loading: false,
    projectId: null,
    viewerMode: "shared",
    packages: PACKAGES,
    onNodesChange: jest.fn(),
    onEdgesChange: jest.fn(),
    onConnect: jest.fn(),
    isValidConnection: () => true,
    onEdgesDelete: jest.fn(),
    onNodesDelete: jest.fn(),
    markDirty: jest.fn(),
    requestAutoRun: jest.fn(),
    ensureProjectId: jest.fn(),
    whenChangesKept: jest.fn(),
    notebookOn: false,
    notebookContentHeight: 0,
    setNotebookPane: jest.fn(),
    registerNotebookScroller: jest.fn(),
    revealNodes: jest.fn(),
    scenarios: [],
  };
  global.fetch = jest.fn(async (url: string) => {
    const named = new URL(String(url), "http://curio.test").searchParams.get("dataflowId");
    asked.push(named);
    await answer;
    const starters = [[DEPTH, "depth"], [RELIEF, "run"]].map(([type, name]) => ({ type, name, code: codeOf(type, hers) }));
    return { ok: !startersFail, status: startersFail ? 500 : 200, json: async () => (named === DATAFLOW ? starters : []) };
  }) as unknown as typeof fetch;
  setCurrentProject(DATAFLOW, PACKAGES);
  markOpenedFromLink(DATAFLOW);
  listPackages();
  consoleError = jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  consoleError.mockRestore();
  global.fetch = originalFetch;
  clearPackageNodes();
  clearCurrentProject();
});

test.each(DROPS)("%s makes its node with the code and the widget the owner's package has now", async (_what, drag, nodeType) => {
  const target = drawCanvas();
  // After Bob's canvas listed her packages.
  hers = AGAIN;
  drop(target, drag);
  await settle();
  expect({ made: made(), asked }).toEqual({
    made: [[nodeType, codeOf(nodeType, AGAIN), [["limit", AGAIN]]]],
    asked: [DATAFLOW],
  });
});

test.each<[string, () => void]>([
  ["starters", () => { startersFail = true; }],
  ["listing", () => { listingFails = true; }],
])("with no answer for the %s of the owner's packages, each drop makes its node with no code and no widget", async (_what, fail) => {
  const target = drawCanvas();
  hers = AGAIN;
  fail();
  for (const [, drag] of DROPS) drop(target, drag);
  await settle();
  expect(made()).toEqual(DROPS.map(([, , nodeType]) => [nodeType, undefined, undefined]));
});

test("a node of the account's own package is made as it is dropped, with nothing asked", async () => {
  const target = drawCanvas();
  drop(target, tile(HEIGHT));
  drop(target, card(HEIGHT));
  const atOnce = made();
  await settle();
  expect({ atOnce, asked, listed: mockRefresh.mock.calls.length }).toEqual({
    atOnce: [[HEIGHT, undefined, undefined], [HEIGHT, undefined, undefined]],
    asked: [],
    listed: 0,
  });
});

test("a drop makes nothing until the owner's copy is read, and nothing at all once another dataflow is open", async () => {
  const target = drawCanvas();
  let land!: () => void;
  answer = new Promise((resolve) => { land = resolve; });
  for (const [, drag] of DROPS) drop(target, drag);
  await settle();
  const meanwhile = made();
  setCurrentProject("bobs-dataflow", []);
  land();
  await settle();
  expect({ meanwhile, opened: made() }).toEqual({ meanwhile: [], opened: [] });
});

test("the ask for a model of the owner's that her dataflow does not list names the node its card makes", async () => {
  // One she dropped on a node of hers is used with no row in the dataflow's packages.
  mockFlow.packages = [];
  const target = drawCanvas();
  drop(target, card(RELIEF, RELIEF_MODEL));
  await settle();
  const ids = mockCreateCodeNode.mock.results.map((result) => result.value.id);
  expect(ids).toHaveLength(1);
  expect(mockAskForPackage.mock.calls).toEqual([
    [{ dirName: "ai.test.local-relief@1", name: "ai.test.local-relief" }, { nodeId: ids[0] }],
  ]);
});
