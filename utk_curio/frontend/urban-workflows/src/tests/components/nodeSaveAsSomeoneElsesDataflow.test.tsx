import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";

/**
 * Save as package node on someone else's dataflow.
 *
 * The package goes to the account of the person who saves, and the node stays
 * as it is: it is the owner's, whose account lacks that package and could not
 * draw a node of it. So it is for an editor the owner invited, whose canvas is
 * everyone's, and for someone who only has the dataflow's link. Neither can
 * save the dataflow or add a package to it, so the save asks for neither, and
 * its message says where the package is. A save the server refuses because only
 * the owner has what the copy needs is refused in the dialog.
 *
 * The harness is nodeSaveAsProjectScope.test.tsx's.
 */
const NODE_ID = "n1";
const DEPTH = "ai.test.flood-tools/depth@1";
const mockNode = { id: NODE_ID, type: DEPTH, data: { nodeType: DEPTH, title: "Depth", code: "return [1]" } };
const mockRoom: { role: "editor" | "watcher" } = { role: "watcher" };
const mockDataflow: { viewerMode: "owner" | "shared" } = { viewerMode: "shared" };
const mockPalette: { types: unknown[] } = { types: [] };
const mockEnsureProjectId = jest.fn();
const mockUpdateDataNode = jest.fn();
const mockShowToast = jest.fn();
const mockInstallToProject = jest.fn();
const mockFactoryInstall = jest.fn();
const mockListInstalled = jest.fn();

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
    viewerMode: mockDataflow.viewerMode,
    ensureProjectId: mockEnsureProjectId,
    updateDataNode: mockUpdateDataNode,
  }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ ...mockRoom }),
}));
jest.mock("../../registry", () => ({
  getPaletteNodeTypes: () => mockPalette.types,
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
    listInstalled: (...args: unknown[]) => mockListInstalled(...args),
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
import { listedPackage } from "../_support/shippedPackages";

/** The person's package as their store lists it: its one kind has the node's title. */
const MY_TOOLS = listedPackage({
  id: "my.tools", version: "1.0.0", name: "My tools", publisher: "Bob", compatibility: { major: 1 },
  templates: [{
    id: "depth", label: "Depth", category: "computation", engine: "python", editor: "code", hasCode: true,
    behavior: "code", source: "sources/depth.py",
    inputPorts: [], outputPorts: [{ types: ["JSON"], cardinality: "1" }],
  }],
});
/** What the save answers. */
const SAVED = { package: MY_TOOLS };
/** The package among the palette's, whose packages the dialog offers to save into. */
const IN_THE_PALETTE = {
  id: "my.tools/depth@1", label: "Depth", source: "package", category: "computation",
  package: { packageId: "my.tools", major: 1, name: "My tools", version: "1.0.0", readOnly: false },
};

beforeEach(() => {
  jest.clearAllMocks();
  mockDataflow.viewerMode = "shared";
  mockPalette.types = [];
  // The dataflow is another account's: the page saves nothing of it.
  mockEnsureProjectId.mockResolvedValue(null);
  mockInstallToProject.mockResolvedValue({ packages: ["my.tools@1"] });
  mockFactoryInstall.mockResolvedValue(SAVED);
  mockListInstalled.mockResolvedValue({ packages: [MY_TOOLS] });
});

type Settings = React.ComponentProps<typeof NodeSaveAsModal>["settings"];

const saveButton = () => screen.getByRole("button", { name: /^(Save|Replace)$/ });
const nameField = () => screen.getByLabelText("New package name");
const destination = () => screen.getByLabelText("Destination package");

/** The dialog on the node, with what Node settings was given, if anything. */
function openDialog(settings?: Settings) {
  const onClose = jest.fn();
  const dialog = (show: boolean) => (
    <NodeSaveAsModal show={show} nodeId={NODE_ID} settings={settings} onClose={onClose} />
  );
  const { rerender } = render(dialog(true));
  return {
    onClose,
    openAgain() {
      rerender(dialog(false));
      rerender(dialog(true));
    },
  };
}

/** Save the node, until the dialog closes. */
async function save(settings?: Settings) {
  const { onClose } = openDialog(settings);
  fireEvent.click(saveButton());
  await waitFor(() => expect(onClose).toHaveBeenCalled());
}

test.each([
  ["an editor the owner invited", "editor"],
  ["someone who only has the link", "watcher"],
] as const)("the package of %s is saved, and the owner's node and dataflow stay as they are", async (_who, role) => {
  mockRoom.role = role;
  await save();

  expect({
    packagesSaved: mockFactoryInstall.mock.calls.length,
    nodeChanges: mockUpdateDataNode.mock.calls,
    dataflowSaves: mockEnsureProjectId.mock.calls.length,
    packagesAddedToTheDataflow: mockInstallToProject.mock.calls,
  }).toEqual({ packagesSaved: 1, nodeChanges: [], dataflowSaves: 0, packagesAddedToTheDataflow: [] });
});

/** What Node settings was given. */
const DEPTH_IN_FEET: Settings = {
  title: "Depth in feet",
  packageTemplateConfig: {
    label: "Depth in feet", category: "computation", engine: "python", editor: "code",
    description: "How deep the water is.",
    hasCode: true, hasWidgets: false, hasGrammar: false, hasProvenance: true,
    inputPorts: [], outputPorts: [], sourceFilename: "depth.py", sourceCode: "return [1]",
  },
};

test("the saved node takes what Node settings was given, and the owner's node none of it", async () => {
  await save(DEPTH_IN_FEET);

  const [envelope] = mockFactoryInstall.mock.calls[0];
  expect(envelope.manifest.templates).toEqual([
    expect.objectContaining({ label: "Depth in feet", description: "How deep the water is." }),
  ]);
  expect(mockUpdateDataNode).not.toHaveBeenCalled();
});

test("once File > Save a copy made the canvas one's own, the saved node is the node as it is there", async () => {
  // The canvas stays as it was, and so does what Node settings was given on
  // the owner's dataflow.
  mockDataflow.viewerMode = "owner";
  mockEnsureProjectId.mockResolvedValue("my-copy");
  await save(DEPTH_IN_FEET);

  const [envelope] = mockFactoryInstall.mock.calls[0];
  expect(envelope.manifest.templates).toEqual([expect.objectContaining({ label: "Depth" })]);
});

describe("the message of a save", () => {
  test.each([
    ["an editor the owner invited", "editor"],
    ["someone who only has the link", "watcher"],
  ] as const)("tells %s where the package is, and that the node stays", async (_who, role) => {
    mockRoom.role = role;
    await save();
    expect(mockShowToast.mock.calls).toEqual([
      ['Saved "Depth" to My tools, in your account. The node on this dataflow stays as it is.', "success"],
    ]);
  });

  test("names the package that came to the account with it", async () => {
    mockFactoryInstall.mockResolvedValue({
      ...SAVED, broughtPackages: [{ dirName: "ai.test.flood-tools@1", name: "Flood tools" }],
    });
    await save();
    expect(mockShowToast.mock.calls).toEqual([[
      'Saved "Depth" to My tools, in your account, with Flood tools, which it needs. '
        + "The node on this dataflow stays as it is.",
      "success",
    ]]);
  });

  test.each<[string, unknown[], string]>([
    ["adds a node to a new package", [], 'Added "Depth" as a new kind in the package.'],
    ["replaces the node of its name", [IN_THE_PALETTE], 'Replaced "Depth" in the package.'],
  ])("on one's own dataflow says that it %s, and the node becomes that one", async (_what, palette, message) => {
    mockDataflow.viewerMode = "owner";
    mockEnsureProjectId.mockResolvedValue("my-dataflow");
    mockPalette.types = palette;
    await save();

    expect(mockEnsureProjectId).toHaveBeenCalledTimes(1);
    expect(mockInstallToProject.mock.calls).toEqual([["my-dataflow", "my.tools@1"]]);
    expect(mockUpdateDataNode.mock.calls).toEqual([
      [NODE_ID, expect.objectContaining({ nodeType: "my.tools/depth@1", code: "return [1]" })],
    ]);
    expect(mockShowToast.mock.calls).toEqual([[message, "success"]]);
  });
});

describe("a save refused for what only the dataflow's owner has", () => {
  /** What the server says, cut at each name it holds. */
  const ASKS_FOR_THE_PACKAGE = [
    "This node calls functions of ", "Flood tools",
    ", which only this dataflow's owner has, so a copy would not run. "
      + "Ask them to export the package for you, import it on the Node Catalog page, then save again.",
  ];
  const ASKS_FOR_BOTH = [
    "This node needs ", "Flood tools", " and ", "Street trees",
    ", which only this dataflow's owner has, so a copy would not run. "
      + "Ask them to export the package and the model for you, import both, then save again.",
  ];

  /** The dialog after its save into a new package was refused with *why*. */
  async function refused(why = ASKS_FOR_THE_PACKAGE) {
    const error = why.join("");
    mockFactoryInstall.mockRejectedValueOnce(
      Object.assign(new Error(error), { status: 409, body: { error, errorParts: why } }),
    );
    const dialog = openDialog();
    fireEvent.change(destination(), { target: { value: "__save_as_new__" } });
    fireEvent.change(nameField(), { target: { value: "My flood tools" } });
    fireEvent.click(saveButton());
    const box = await within(screen.getByRole("dialog")).findByRole("alert");
    return { ...dialog, box };
  }

  test.each<[string, string[], string[]]>([
    ["the package", ASKS_FOR_THE_PACKAGE, ["Flood tools"]],
    ["the package and the model", ASKS_FOR_BOTH, ["Flood tools", "Street trees"]],
  ])("says to ask for %s over the dialog's buttons, each name in bold, and the dialog stays with what was typed", async (_what, why, names) => {
    const { box, onClose } = await refused(why);

    expect(box.textContent).toBe(why.join(""));
    expect(Array.from(box.querySelectorAll("strong"), (name) => name.textContent)).toEqual(names);
    expect(box.compareDocumentPosition(saveButton()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(nameField()).toHaveValue("My flood tools");
    expect(onClose).not.toHaveBeenCalled();
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  test.each<[string, (dialog: { openAgain: () => void }) => unknown]>([
    ["another name is typed", () => fireEvent.change(nameField(), { target: { value: "Mine" } })],
    ["another package is chosen", () => fireEvent.change(destination(), { target: { value: "my.tools@1" } })],
    ["it is opened again", (dialog) => dialog.openAgain()],
  ])("the dialog no longer says so once %s", async (_what, change) => {
    mockPalette.types = [IN_THE_PALETTE];
    const dialog = await refused();
    change(dialog);
    // Another alert of the dialog says when a save replaces a node.
    expect(screen.queryByText("Flood tools")).toBeNull();
  });

  test("the dialog no longer says so while the node is saved again, and closes once it is", async () => {
    const { onClose } = await refused();
    let answer!: (saved: unknown) => void;
    mockFactoryInstall.mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }));
    fireEvent.click(saveButton());

    await waitFor(() => expect(mockFactoryInstall).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(onClose).not.toHaveBeenCalled();

    await act(async () => answer(SAVED));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});

test("a save that fails for any other reason says so in a toast, and the dialog stays", async () => {
  const error = "Could not write the package.";
  mockFactoryInstall.mockRejectedValueOnce(Object.assign(new Error(error), { status: 500, body: { error } }));
  const { onClose } = openDialog();
  fireEvent.click(saveButton());

  await waitFor(() => expect(mockShowToast.mock.calls).toEqual([[error, "error"]]));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(onClose).not.toHaveBeenCalled();
});
