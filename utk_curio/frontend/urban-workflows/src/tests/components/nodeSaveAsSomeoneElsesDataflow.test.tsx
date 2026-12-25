import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom";

/**
 * Save as package node on someone else's dataflow.
 *
 * The package goes to the account of the person who saves, and the node stays
 * as it is: it is the owner's, whose account lacks that package and could not
 * draw a node of it. So it is for an editor the owner invited, whose canvas is
 * everyone's, and for someone who only has the dataflow's link. Neither can
 * save the dataflow or add a package to it, so the save asks for neither.
 *
 * The harness is nodeSaveAsProjectScope.test.tsx's.
 */
const NODE_ID = "n1";
const DEPTH = "ai.test.flood-tools/depth@1";
const mockNode = { id: NODE_ID, type: DEPTH, data: { nodeType: DEPTH, title: "Depth", code: "return [1]" } };
const mockRoom: { role: "editor" | "watcher" } = { role: "watcher" };
const mockEnsureProjectId = jest.fn();
const mockUpdateDataNode = jest.fn();
const mockShowToast = jest.fn();
const mockInstallToProject = jest.fn();
const mockFactoryInstall = jest.fn();

jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNode: () => mockNode, getNodes: () => [mockNode], setNodes: jest.fn() }),
  useStore: (selector: (s: unknown) => unknown) => selector({ nodeInternals: new Map([[mockNode.id, mockNode]]) }),
}));
jest.mock("../../providers/StarterProvider", () => ({
  useStarterContext: () => ({ getStarters: () => [] }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    viewerMode: "shared",
    ensureProjectId: mockEnsureProjectId,
    updateDataNode: mockUpdateDataNode,
  }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ ...mockRoom }),
}));
jest.mock("../../registry", () => ({
  getPaletteNodeTypes: () => [],
  subscribeToRegistry: () => () => {},
}));
jest.mock("../../registry/nodeRegistry", () => ({
  tryGetNodeDescriptor: () => ({
    id: "ai.test.flood-tools/depth@1",
    label: "Depth",
    category: "computation",
    engine: "python",
    editor: "code",
    description: "",
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    inputPorts: [{ types: ["JSON"], cardinality: "1" }],
    outputPorts: [{ types: ["JSON"], cardinality: "1" }],
    package: { packageId: "ai.test.flood-tools", major: 1, name: "Flood tools", source: "sources/depth.py" },
  }),
}));
jest.mock("../../utils/flowNodeCanonicalType", () => ({
  getFlowNodeCanonicalType: () => "ai.test.flood-tools/depth@1",
}));
jest.mock("../../registry/projectPackagesStore", () => ({
  setCurrentProjectPackages: jest.fn(),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: {
    factoryInstall: (...args: unknown[]) => mockFactoryInstall(...args),
    installToProject: (...args: unknown[]) => mockInstallToProject(...args),
  },
}));
jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: jest.fn(),
}));
jest.mock("../../services/packages/packagesBlobTransport", () => ({
  ...jest.requireActual("../../services/packages/packagesBlobTransport"),
  triggerBlobDownload: jest.fn(),
}));

import { NodeSaveAsModal } from "../../components/packages/editing/NodeSaveAsModal";

beforeEach(() => {
  jest.clearAllMocks();
  // The dataflow is another account's: the page saves nothing of it.
  mockEnsureProjectId.mockResolvedValue(null);
  mockInstallToProject.mockResolvedValue({ packages: ["my.tools@1"] });
  // The package the save makes: its one kind has the node's title.
  mockFactoryInstall.mockResolvedValue({
    package: {
      dirName: "my.tools@1",
      packageId: "my.tools",
      name: "My tools",
      templates: [{ id: "my.tools/depth@1", label: "Depth" }],
    },
  });
});

test.each([
  ["an editor the owner invited", "editor"],
  ["someone who only has the link", "watcher"],
] as const)("the package of %s is saved, and the owner's node and dataflow stay as they are", async (_who, role) => {
  mockRoom.role = role;
  const onClose = jest.fn();
  render(<NodeSaveAsModal show nodeId={NODE_ID} onClose={onClose} />);
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect({
    packagesSaved: mockFactoryInstall.mock.calls.length,
    nodeChanges: mockUpdateDataNode.mock.calls,
    dataflowSaves: mockEnsureProjectId.mock.calls.length,
    packagesAddedToTheDataflow: mockInstallToProject.mock.calls,
  }).toEqual({ packagesSaved: 1, nodeChanges: [], dataflowSaves: 0, packagesAddedToTheDataflow: [] });
});
