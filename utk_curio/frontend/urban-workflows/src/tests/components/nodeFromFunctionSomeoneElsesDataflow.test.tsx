import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";

/**
 * New node from a Python function on someone else's dataflow.
 *
 * The node goes into a package of the person who makes it, in that person's
 * account. The dataflow is another account's, for an editor its owner invited
 * as for someone who only has its link, so the dialog neither saves it nor
 * adds the package to it: an editor asks the owner for that in the Node
 * Catalog.
 *
 * The harness is nodeFromFunctionModal.test.tsx's.
 */
const mockRoom: { role: "editor" | "watcher" } = { role: "watcher" };
const mockListFunctions = jest.fn();
const mockFunctionTemplate = jest.fn();
const mockFactoryInstall = jest.fn();
const mockInstallToProject = jest.fn();
const mockEnsureProjectId = jest.fn();
const mockShowToast = jest.fn();

jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: {
    listFunctions: (...args: unknown[]) => mockListFunctions(...args),
    functionTemplate: (...args: unknown[]) => mockFunctionTemplate(...args),
    factoryInstall: (...args: unknown[]) => mockFactoryInstall(...args),
    installToProject: (...args: unknown[]) => mockInstallToProject(...args),
  },
}));
jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: jest.fn(),
}));
jest.mock("../../registry/projectPackagesStore", () => ({
  setCurrentProjectPackages: jest.fn(),
}));
jest.mock("../../registry", () => ({
  getPaletteNodeTypes: () => [],
  subscribeToRegistry: () => () => {},
}));
jest.mock("../../registry/nodeRegistry", () => ({
  tryGetNodeDescriptor: () => undefined,
}));
jest.mock("../../providers/StarterProvider", () => ({
  useStarterContext: () => ({ getStarters: () => [] }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ viewerMode: "shared", ensureProjectId: mockEnsureProjectId }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ ...mockRoom }),
}));

import { NodeFromFunctionModal } from "../../components/packages/editing/NodeFromFunctionModal";

const SOURCE_DIR = "ai.test.fnsrc@1";

beforeEach(() => {
  jest.clearAllMocks();
  mockListFunctions.mockResolvedValue({
    packages: [{
      dirName: SOURCE_DIR, packageId: "ai.test.fnsrc", major: 1, name: "Function source", readOnly: true,
      modules: [{ module: "fn_scale.ops", problem: null, functions: [{ name: "depth", doc: "", problem: null, parameters: [] }] }],
    }],
  });
  mockFunctionTemplate.mockResolvedValue({
    template: {
      id: "depth", label: "Depth", category: "computation", engine: "python", editor: "code", behavior: "code",
      iconRef: "fa-brands:python", description: "", hasCode: true, hasWidgets: false, hasGrammar: false,
      inputPorts: [], outputPorts: [{ types: ["VALUE"], cardinality: "[1,n]" }], source: "sources/depth.py", widgets: [],
    },
    source: { filename: "depth.py", code: "from fn_scale.ops import depth\n\nreturn depth()\n" },
    package: { dirName: SOURCE_DIR, packageId: "ai.test.fnsrc", major: 1, readOnly: true },
    dependency: { [SOURCE_DIR]: "*" },
  });
  mockFactoryInstall.mockResolvedValue({ package: { dirName: "my.tools@1", name: "My tools", templates: [] } });
  mockInstallToProject.mockResolvedValue({ packages: ["my.tools@1"] });
  // The dataflow is another account's: the page saves nothing of it.
  mockEnsureProjectId.mockResolvedValue(null);
});

test.each([
  ["an editor the owner invited", "editor"],
  ["someone who only has the link", "watcher"],
] as const)("the node of %s goes into their package, and the owner's dataflow stays as it is", async (_who, role) => {
  mockRoom.role = role;
  const onClose = jest.fn();
  render(<NodeFromFunctionModal show onClose={onClose} />);
  const choice = await screen.findByLabelText("Function");
  await within(choice).findByRole("option", { name: "fn_scale.ops.depth()" });
  fireEvent.change(choice, { target: { value: `${SOURCE_DIR}|fn_scale.ops|depth` } });
  fireEvent.click(screen.getByRole("button", { name: "Create node" }));

  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect({
    packagesSaved: mockFactoryInstall.mock.calls.length,
    dataflowSaves: mockEnsureProjectId.mock.calls.length,
    packagesAddedToTheDataflow: mockInstallToProject.mock.calls,
  }).toEqual({ packagesSaved: 1, dataflowSaves: 0, packagesAddedToTheDataflow: [] });
});
