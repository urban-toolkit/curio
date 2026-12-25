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
 * Catalog. The message says where the node is, and what is left to do: on one
 * of Curio's dataflows, copy it to use the node on it.
 *
 * The harness is nodeFromFunctionModal.test.tsx's.
 */
const mockRoom: { role: "editor" | "watcher" | null } = { role: "watcher" };
const mockDataflow: { viewerMode: "owner" | "shared"; ownedByCurio: boolean } = { viewerMode: "shared", ownedByCurio: false };
const mockPalette: { types: unknown[] } = { types: [] };
const mockListFunctions = jest.fn();
const mockFunctionTemplate = jest.fn();
const mockListInstalled = jest.fn();
const mockFactoryInstall = jest.fn();
const mockInstallToProject = jest.fn();
const mockEnsureProjectId = jest.fn();
const mockShowToast = jest.fn();

jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: {
    listFunctions: (...args: unknown[]) => mockListFunctions(...args),
    functionTemplate: (...args: unknown[]) => mockFunctionTemplate(...args),
    listInstalled: (...args: unknown[]) => mockListInstalled(...args),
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
  getPaletteNodeTypes: () => mockPalette.types,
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
  useFlowContext: () => ({ ...mockDataflow, ensureProjectId: mockEnsureProjectId }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ ...mockRoom }),
}));

import { NodeFromFunctionModal } from "../../components/packages/editing/NodeFromFunctionModal";
import { listedPackage } from "../_support/shippedPackages";

const SOURCE_DIR = "ai.test.fnsrc@1";

beforeEach(() => {
  jest.clearAllMocks();
  mockDataflow.viewerMode = "shared";
  mockDataflow.ownedByCurio = false;
  mockPalette.types = [];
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

/** Make a node of the function in a new package, or in the package
 *  *destination*, until the dialog closes. */
async function createNode(destination?: string) {
  const onClose = jest.fn();
  render(<NodeFromFunctionModal show onClose={onClose} />);
  const choice = await screen.findByLabelText("Function");
  await within(choice).findByRole("option", { name: "fn_scale.ops.depth()" });
  fireEvent.change(choice, { target: { value: `${SOURCE_DIR}|fn_scale.ops|depth` } });
  if (destination) {
    fireEvent.change(screen.getByLabelText("Destination package"), { target: { value: destination } });
  }
  fireEvent.click(screen.getByRole("button", { name: "Create node" }));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
}

test.each([
  ["an editor the owner invited", "editor"],
  ["someone who only has the link", "watcher"],
] as const)("the node of %s goes into their package, and the owner's dataflow stays as it is", async (_who, role) => {
  mockRoom.role = role;
  await createNode();

  expect({
    packagesSaved: mockFactoryInstall.mock.calls.length,
    dataflowSaves: mockEnsureProjectId.mock.calls.length,
    packagesAddedToTheDataflow: mockInstallToProject.mock.calls,
  }).toEqual({ packagesSaved: 1, dataflowSaves: 0, packagesAddedToTheDataflow: [] });
});

test.each([
  [
    "an editor the owner invited how to use it on this dataflow", "editor",
    'Added "Depth" to My tools, in your account. To use it on this dataflow, press Add to project in the Node Catalog, which asks the owner.',
  ],
  [
    "someone who only has the link that this dataflow lacks its package", "watcher",
    'Added "Depth" to My tools, in your account. This dataflow does not have My tools.',
  ],
] as const)("the message of a node made tells %s", async (_what, role, message) => {
  mockRoom.role = role;
  await createNode();
  expect(mockShowToast.mock.calls).toEqual([[message, "success"]]);
});

test("on one of Curio's dataflows the message goes on to how to use the node there: in a copy", async () => {
  // An account joins no room of Curio's, so the page names it no role.
  mockDataflow.ownedByCurio = true;
  mockRoom.role = null;
  await createNode();

  expect(mockShowToast.mock.calls).toEqual([[
    'Added "Depth" to My tools, in your account. This dataflow does not have My tools.'
      + " Copy the dataflow to your account to use the node on it.",
    "success",
  ]]);
  // Curio's dataflow stays as it is.
  expect(mockEnsureProjectId).not.toHaveBeenCalled();
  expect(mockInstallToProject).not.toHaveBeenCalled();
});

test("the message of a node made in a package the dataflow has says only where it is", async () => {
  mockRoom.role = "editor";
  mockPalette.types = [{
    id: "my.tools/slope@1", label: "Slope", source: "package", category: "computation",
    package: { packageId: "my.tools", major: 1, name: "My tools", version: "1.0.0", readOnly: false },
  }];
  mockListInstalled.mockResolvedValue({
    packages: [listedPackage({
      id: "my.tools", version: "1.0.0", name: "My tools", publisher: "Bob", compatibility: { major: 1 },
      templates: [{ id: "slope", label: "Slope", category: "computation", engine: "python", editor: "code", inputPorts: [], outputPorts: [] }],
    })],
  });
  await createNode("my.tools@1");
  expect(mockShowToast.mock.calls).toEqual([['Added "Depth" to My tools, in your account.', "success"]]);
});

test("on one's own dataflow the package joins it, and the message is as it was", async () => {
  mockDataflow.viewerMode = "owner";
  mockEnsureProjectId.mockResolvedValue("my-dataflow");
  await createNode();

  expect(mockInstallToProject.mock.calls).toEqual([["my-dataflow", "my.tools@1"]]);
  expect(mockShowToast.mock.calls).toEqual([
    ['Added "Depth" to My tools. Drag it from the Node Catalog in the Tools panel.', "success"],
  ]);
});
