/**
 * A dataflow someone shares opens read-only, and File > Save dataflow saves a
 * copy of it to the visitor's projects (`handleSaveCopy`). The copy names the
 * dataflow it copies, so it gets that dataflow's saved outputs. A shared view
 * holds no project id (`loadSharedProject`), so the id is the one in the
 * route. The toast says the copy is saved, and, when the copy's answer says
 * the files of its outputs could not be copied, says why, as a warning. The
 * page does not load the copy, so it does for the packages that came with it
 * what a load does. A copy the server refuses says why in an error toast.
 *
 * The bar's children that need providers of their own are stubbed; what is
 * left is UpMenu's own code and its menus.
 */
import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

let mockFlow: any = {};
const mockShowToast = jest.fn();

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => mockFlow,
  useNodeActionsContext: () => ({
    workflowName: "Chicago trips",
    setWorkflowName: jest.fn(),
    setAllMinimized: jest.fn(),
    allMinimized: 0,
    expandStatus: "expanded",
    setExpandStatus: jest.fn(),
  }),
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
jest.mock("../../hook/useSharedView", () => ({ useSharedView: () => true }));
jest.mock("../../components/layout/GlobalPageHeader", () => ({
  GlobalPageHeader: ({ children }: any) => <header>{children}</header>,
}));
jest.mock("../../components/menus", () => ({
  LibraryManagerWindow: () => null,
}));
jest.mock("../../components/menus/top/CatalogButtons", () => ({ CatalogButtons: () => null }));
jest.mock("../../components/menus/top/CanvasViewSwitch", () => ({ CanvasViewSwitch: () => null }));
jest.mock("../../components/menus/top/ShareMenu", () => ({ __esModule: true, default: () => null }));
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

const SHARED = "3f2b8c1e-5d4a-4c3b-9a2e-1f0e9d8c7b6a";
/** The copy's dataflow, which uses a package the account lacked. */
const COPIED = { dataflow: { nodes: [], edges: [], packages: ["ai.urbanlab.uhvi@1"] } };

function sharedView() {
  return {
    workflowNameRef: { current: "Chicago trips" },
    projectId: null,
    projectName: "Chicago trips",
    projectDirty: false,
    projectSavedAt: null,
    viewerMode: "shared",
    cleanCanvas: jest.fn(),
    renameDataflow: jest.fn(() => true),
    workflowCategories: {},
    serverCategories: {},
    scenarios: [],
    updateDataflowCategories: jest.fn(),
    saveAsNewProject: jest.fn().mockResolvedValue({ id: "copy-1", spec: COPIED }),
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
  };
}

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}

let errorSpy: jest.SpyInstance;

beforeEach(() => {
  jest.clearAllMocks();
  mockRefreshPackageRegistry.mockResolvedValue(undefined);
  mockFlow = sharedView();
  errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  errorSpy.mockRestore();
});

async function saveTheSharedDataflow() {
  render(
    <MemoryRouter initialEntries={[`/dataflow/${SHARED}`]}>
      <Routes>
        <Route path="/dataflow/:id?" element={<><UpMenu /><Where /></>} />
      </Routes>
    </MemoryRouter>,
  );

  fireEvent.click(screen.getByTestId("file-menu-btn"));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Save dataflow" }));
  });
}

test("saving a shared dataflow names it, by the id in its link, as the dataflow the copy copies", async () => {
  await saveTheSharedDataflow();

  expect(mockFlow.saveAsNewProject).toHaveBeenCalledTimes(1);
  expect(mockFlow.saveAsNewProject).toHaveBeenCalledWith("Chicago trips (copy)", SHARED);
  // A copy, never a save of the dataflow it copies.
  expect(mockFlow.saveDataflow).not.toHaveBeenCalled();
  expect(screen.getByTestId("where").textContent).toBe("/dataflow/copy-1");
  expect(mockShowToast).toHaveBeenCalledTimes(1);
  expect(mockShowToast).toHaveBeenCalledWith("Saved a copy to your workspace", "info");
});

test("a copy whose outputs' files could not be copied says so in the toast, as a warning", async () => {
  const notCopied = "The files of Chicago trips could not be copied: No space left on device.";
  mockFlow.saveAsNewProject = jest.fn().mockResolvedValue({ id: "copy-1", files_not_copied: notCopied });

  await saveTheSharedDataflow();

  expect(mockShowToast).toHaveBeenCalledTimes(1);
  expect(mockShowToast).toHaveBeenCalledWith(`Saved a copy to your workspace. ${notCopied}`, "warning");
  expect(screen.getByTestId("where").textContent).toBe("/dataflow/copy-1");
});

test("the canvas, now the copy's, reads the packages that came with it and has their libraries installed", async () => {
  await saveTheSharedDataflow();

  expect(mockEnsureWorkflowDeps.mock.calls).toEqual([[COPIED]]);
  expect(mockRefreshPackageRegistry).toHaveBeenCalledTimes(1);
});

test("a copy the server refuses says why in an error toast, and the page stays where it was", async () => {
  const refused = "This dataflow could not be copied.";
  mockFlow.saveAsNewProject = jest.fn().mockRejectedValue(new Error(refused));

  await saveTheSharedDataflow();

  expect(mockEnsureWorkflowDeps).not.toHaveBeenCalled();
  expect(mockRefreshPackageRegistry).not.toHaveBeenCalled();
  expect(mockShowToast).toHaveBeenCalledTimes(1);
  expect(mockShowToast).toHaveBeenCalledWith(refused, "error");
  expect(screen.getByTestId("where").textContent).toBe(`/dataflow/${SHARED}`);
});
