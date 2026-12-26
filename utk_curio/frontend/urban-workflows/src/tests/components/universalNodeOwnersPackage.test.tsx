/**
 * The canvas of another account's dataflow, opened from its link, draws the
 * nodes of the packages that dataflow uses which this account does not hold.
 *
 * alice's dataflow uses her package `ai.test.flood-tools@1`, which bob, an
 * editor she invited, and erin, who watches, do not hold. Their canvases drew
 * its node as "No installed package provides ...": the registry was built
 * from their own stores alone. A canvas opened from the dataflow's link now
 * also lists the packages the dataflow uses from her store, read-only
 * (`GET /api/packages/dataflows/<id>`), and draws their nodes, each with its
 * Play. bob's runs use her copy. erin's read none of her packages: a chart, a
 * map, a Simple View or a Data Pool alice saved as her package's needs nothing
 * of it, and draws from its input in erin's page as the built-in one does, and
 * for a node with code to run her page asks the server, which answers with its
 * stored result or with what it needs (`watcherPackageNodes.test.tsx`). A
 * package the account holds stays its own copy, and alice's canvas of her own
 * dataflow asks for nothing more. The registry also keeps the packages that
 * listing gave, one with no node among them, for the catalog drawer.
 *
 * Drives the real registry through `refreshPackageRegistry`, as ProjectLoader
 * calls it once a dataflow opened from its link has loaded
 * (`projectLoaderTrustedDeps.test.tsx`), and the node as the canvas renders
 * it. The node's header draws Play with `NodeRunControls`, as NodeContainer
 * does; the backend is a fake behind `apiFetch`.
 */
import React from "react";
import { act, cleanup, render } from "@testing-library/react";

// vega ships ESM Jest's default transform skips; nothing here draws a chart.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

// The backend: what each package listing answers (`backendHolds`).
const mockApiFetch = jest.fn();
jest.mock("../../utils/authApi", () => ({
  ...jest.requireActual("../../utils/authApi"),
  getToken: () => "a-session-token",
  apiFetch: (...args: unknown[]) => mockApiFetch(...args),
}));

// The parts of React Flow that need its store; the rest stays real.
jest.mock("reactflow", () => ({
  ...jest.requireActual("reactflow"),
  Handle: () => null,
  useEdges: () => [],
  useUpdateNodeInternals: () => () => undefined,
}));
// The node's header: Play, drawn by NodeRunControls as NodeContainer draws it.
jest.mock("../../components/styles", () => {
  const { NodeRunControls } = jest.requireActual("../../components/nodes/NodeRunControls");
  return {
    NodeContainer: ({ children, disablePlay }: any) => (
      <div>
        <NodeRunControls
          nodeId="n1"
          part="play"
          disablePlay={!!disablePlay}
          isLoading={false}
          showSaveToggle={false}
          saveOutput={false}
          onSaveOutputChange={() => undefined}
          onPlay={() => undefined}
        />
        {children}
      </div>
    ),
  };
});
jest.mock("../../components/editing/NodeEditor", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/DescriptionModal", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/OutputIcon", () => ({ OutputIcon: () => null }));
jest.mock("../../components/edges/InputIcon", () => ({ InputIcon: () => null }));
jest.mock("../../components/UnresolvedNode", () => ({
  UnresolvedNode: ({ nodeType }: any) => <div data-testid="unresolved-node">{nodeType}</div>,
  unresolvedNodeMessage: (nodeType: string) => `No installed package provides ${nodeType}`,
}));
jest.mock("../../components/agents/attach/NodeAgentBadges", () => ({ NodeAgentBadges: () => null }));
jest.mock("../../components/nodes/NodeOutcomeStrip", () => ({ NodeOutcomeStrip: () => null }));
// What a node's Play, or its own draw, runs, the outcome it shows, and its word
// that it is done.
const mockSendCode = jest.fn();
const mockSetOutput = jest.fn();
const mockDone = jest.fn();
jest.mock("../../hook/useNodeState", () => ({
  useNodeState: (data: any) => ({
    output: { code: "", content: "" },
    setOutput: mockSetOutput,
    code: data.code ?? "",
    setCode: () => {},
    sendCode: mockSendCode,
    setSendCodeCallback: () => {},
    templateData: {},
    user: null,
    promptDescription: () => {},
    closeDescription: () => {},
    showDescriptionModal: false,
  }),
}));

// Whose canvas it is. alice's opens her own dataflow; bob's and erin's open it
// from its link (`viewerMode` "shared"), with their role in its room.
const mockCanvas: { viewerMode: "owner" | "shared"; role: string | null; ownedByCurio: boolean } = {
  viewerMode: "owner", role: "owner", ownedByCurio: false,
};
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    signalNodeExecDone: mockDone,
    dashboardOn: false,
    edges: [],
    nodes: [],
    isRunActive: false,
    projectId: "flood-check",
    viewerMode: mockCanvas.viewerMode,
    ownedByCurio: mockCanvas.ownedByCurio,
  }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ lockedNodes: {}, role: mockCanvas.role }),
}));

// What the nodes with a behavior of Curio's show, which their own suites check.
jest.mock("../../adapters/node/vegaBehavior", () => ({ useVegaBehavior: () => ({}) }));
jest.mock("../../adapters/node/autkViewBehavior", () => ({ useAutkViewBehavior: () => ({}) }));
jest.mock("../../adapters/node/simpleVisBehavior", () => ({ useSimpleVisBehavior: () => ({}) }));
jest.mock("../../adapters/node/dataPoolBehavior", () => ({ useDataPoolBehavior: () => ({}) }));
jest.mock("../../adapters/node/editFeaturesBehavior", () => ({ useEditFeaturesBehavior: () => ({}) }));
jest.mock("../../adapters/node/dataSummaryBehavior", () => ({ useDataSummaryBehavior: () => ({}) }));

// The behavior and icon registries are filled before packagesClient pulls in
// the adapters, in the order packagesClient.test.ts uses.
import "../../registry/builtinBehaviors";
import "../../registry/iconRegistry";
import "../../registry/packagesClient";
import { refreshPackageRegistry } from "../../registry/packageRegistryBootstrap";
import { clearCurrentProject, setCurrentProject } from "../../registry/projectPackagesStore";
import { clearPackageNodes, registeredPackage, tryGetNodeDescriptor } from "../../registry/nodeRegistry";
import UniversalNode from "../../components/UniversalNode";

/** alice's dataflow. */
const PID = "flood-check";
const TOOLS = "ai.test.flood-tools";
const TOOLS_DIR = `${TOOLS}@1`;
/** The type of its node of her package. */
const DEPTH = `${TOOLS}/depth@1`;

/** Its first node as the package listings give it: it draws its own interface
 *  with a behavior that has not loaded, so the generic package hook draws it. */
const DEPTH_ROW = {
  id: DEPTH,
  templateId: "depth",
  label: "Depth",
  category: "computation",
  engine: "python",
  description: "",
  icon: null,
  iconRef: null,
  behavior: "ai-test-flood-depth",
  paletteOrder: null,
  editor: "none",
  hasCode: false,
  hasWidgets: false,
  hasGrammar: false,
  grammarId: null,
  badge: null,
  inputPorts: [{ types: ["DATAFRAME"], cardinality: "1" }],
  outputPorts: [{ types: ["DATAFRAME"], cardinality: "1" }],
  source: null,
  bidirectional: false,
  containerStyle: null,
  hasProvenance: null,
};

/** The nodes she saved as her package's, by the behavior each kept. */
const SAVED = {
  chart: { behavior: "vega", editor: "grammar", hasGrammar: true, grammarId: "vega-lite" },
  map: { behavior: "autk-grammar", editor: "grammar", hasGrammar: true, grammarId: "autk-grammar" },
  table: { behavior: "simple-vis", editor: "widgets" },
  pool: { behavior: "data-pool", editor: "none" },
  retouch: { behavior: "edit-features", editor: "code", hasCode: true },
  counts: { behavior: "data-summary", editor: "code", hasCode: true },
  steps: { behavior: "code", editor: "code", hasCode: true },
};

/** The type of the node she saved as *name*. */
const savedAs = (name: keyof typeof SAVED) => `${TOOLS}/${name}@1`;

/** A node whose spec her package's own behavior reads. */
const SPEC = `${TOOLS}/spec@1`;
const SPEC_ROW = {
  ...DEPTH_ROW, id: SPEC, templateId: "spec", label: "spec", editor: "grammar", hasGrammar: true, grammarId: "flood",
};

/** alice's package as the package listings give it. */
const FLOOD_TOOLS = {
  packageId: TOOLS,
  major: 1,
  version: "1.0.0",
  name: "Flood tools",
  publisher: "Test",
  description: "",
  license: "MIT",
  permissions: [],
  lineage: null,
  dirName: TOOLS_DIR,
  templates: [
    DEPTH_ROW,
    SPEC_ROW,
    ...Object.entries(SAVED).map(([templateId, kept]) => ({
      ...DEPTH_ROW, ...kept, id: `${TOOLS}/${templateId}@1`, templateId, label: templateId,
    })),
  ],
};

/** What the listing of her dataflow's packages answers: hers, read-only. */
const hersAlone = (): unknown[] => [{ ...FLOOD_TOOLS, readOnly: true }];

/** The backend: *own* are the packages of the signed-in account's store, and
 *  her dataflow uses her package, or what *hers* lists. */
function backendHolds(own: unknown[], hers = hersAlone): void {
  mockApiFetch.mockImplementation(async (path: string) => {
    if (path === "/api/packages") return { packages: own };
    if (path === `/api/packages/dataflows/${PID}`) return { packages: hers() };
    throw Object.assign(new Error(`not found: ${path}`), { status: 404 });
  });
}

/** The canvas opens alice's dataflow: pinned, loaded, then the registry is
 *  refreshed, with the dataflow's id when it was opened from its link. */
async function open(
  own: unknown[],
  { fromItsLink, hers }: { fromItsLink: boolean; hers?: () => unknown[] },
): Promise<void> {
  backendHolds(own, hers);
  setCurrentProject(PID, [TOOLS_DIR]);
  await act(async () => {
    await (fromItsLink ? refreshPackageRegistry({ openedFromLink: PID }) : refreshPackageRegistry());
  });
}

/** Her node, on the canvas of *viewerMode* with *role* in the room; *data* is
 *  what it holds. */
async function draw(
  viewerMode: "owner" | "shared", role: string | null, data: Record<string, unknown> = {}, ownedByCurio = false,
) {
  Object.assign(mockCanvas, { viewerMode, role, ownedByCurio });
  let utils!: ReturnType<typeof render>;
  await act(async () => {
    utils = render(<UniversalNode data={{ nodeId: "n1", nodeType: DEPTH, input: "", ...data }} isConnectable />);
  });
  return utils;
}

const play = (container: HTMLElement) => container.querySelector("svg.fa-circle-play");

afterEach(() => {
  // Unmounted first, so clearing the registry re-renders nothing.
  cleanup();
  clearPackageNodes();
  clearCurrentProject();
  mockApiFetch.mockReset();
  mockSendCode.mockReset();
  mockSetOutput.mockReset();
  mockDone.mockReset();
});

describe("alice's dataflow, opened from its link by an account that does not hold her package", () => {
  test("lists the packages her dataflow uses from her store, and registers her copy's nodes", async () => {
    await open([], { fromItsLink: true });

    expect(mockApiFetch).toHaveBeenCalledWith(`/api/packages/dataflows/${PID}`);
    expect(tryGetNodeDescriptor(DEPTH)?.package).toMatchObject({ packageId: TOOLS, ownersCopy: true });
  });

  test("an editor's canvas draws her package's node, with its Play", async () => {
    await open([], { fromItsLink: true });
    const { container, queryByTestId } = await draw("shared", "editor");

    expect(queryByTestId("unresolved-node")).toBeNull();
    expect(play(container)).not.toBeNull();
  });

  test("a watcher's canvas draws it too, with its Play", async () => {
    await open([], { fromItsLink: true });
    const { container, queryByTestId } = await draw("shared", "watcher");

    expect(queryByTestId("unresolved-node")).toBeNull();
    expect(play(container)).not.toBeNull();
  });
});

describe("her packages as the catalog drawer reads them from the registry", () => {
  /** A package of hers that is modules alone. */
  const MODULES = {
    ...FLOOD_TOOLS, packageId: "ai.test.flood-modules", dirName: "ai.test.flood-modules@1", templates: [],
  };
  // Read through `require`: main lacks it, so main fails test by test.
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const ownersCopies = () => require("../../registry/nodeRegistry").getOwnersCopies();

  test("one that defines no node is among them, which no node of the registry names", async () => {
    await open([], { fromItsLink: true, hers: () => [...hersAlone(), MODULES] });
    expect(ownersCopies()).toEqual([
      expect.objectContaining({ dirName: TOOLS_DIR }),
      expect.objectContaining({ dirName: MODULES.dirName }),
    ]);
    expect(registeredPackage(TOOLS)).toMatchObject({ ownersCopy: true });
    expect(registeredPackage(MODULES.packageId)).toBeUndefined();
  });

  test("a listing that fails leaves them unread, until one answers", async () => {
    const warnings = jest.spyOn(console, "warn").mockImplementation(() => {});
    await open([], { fromItsLink: true, hers: () => { throw new Error("HTTP 500"); } });
    expect(ownersCopies()).toBeNull();

    await open([], { fromItsLink: true, hers: () => [] });
    expect(ownersCopies()).toEqual([]);
    warnings.mockRestore();
  });

  test("a dataflow of the account's own has none", async () => {
    await open([], { fromItsLink: true });
    expect(ownersCopies()).toHaveLength(1);

    clearCurrentProject();
    await open([FLOOD_TOOLS], { fromItsLink: false });
    expect(ownersCopies()).toBeNull();
  });
});

describe("a node alice saved as her package's, on a watcher's canvas", () => {
  test.each([
    "chart",
    "map",
    "table",
    "pool",
    // Its code may call what her package adds, which a watcher's runs do not
    // read: its Play shows its stored result, or what it needs.
    "retouch",
    "counts",
    "steps",
  ] as const)("%s: has its Play", async (name) => {
    await open([], { fromItsLink: true });
    const { container, queryByTestId } = await draw("shared", "watcher", { nodeType: savedAs(name) });

    expect(tryGetNodeDescriptor(savedAs(name))?.package?.ownersCopy).toBe(true);
    expect(queryByTestId("unresolved-node")).toBeNull();
    expect(play(container)).not.toBeNull();
  });

  test("a chart draws from the rows that reach it", async () => {
    const spec = JSON.stringify({ mark: "bar", encoding: {} });
    await open([], { fromItsLink: true });
    await draw("shared", "watcher", {
      nodeType: savedAs("chart"), code: spec, defaultCode: spec, input: { path: "rows-1", dataType: "dataframe" },
    });
    expect(mockSendCode).toHaveBeenCalledWith(spec);
  });

  test("a Data Pool in the middle of a run hands its rows on, rather than counting as done with none", async () => {
    await open([], { fromItsLink: true });
    const pool = { nodeId: "n1", nodeType: savedAs("pool"), input: "" };
    const { rerender } = await draw("shared", "watcher", pool);
    await act(async () => {
      rerender(<UniversalNode data={{ ...pool, triggerExec: 1 }} isConnectable />);
    });
    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockDone).not.toHaveBeenCalled();
  });

  test("a run asks for a node with code to run, rather than counting it as done", async () => {
    await open([], { fromItsLink: true });
    const steps = { nodeId: "n1", nodeType: savedAs("steps"), input: "" };
    const { rerender } = await draw("shared", "watcher", steps);
    await act(async () => {
      rerender(<UniversalNode data={{ ...steps, triggerExec: 1 }} isConnectable />);
    });
    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockDone).not.toHaveBeenCalled();
  });

  test("one with an interface of its own has its Play once the tab is known to watch, on Curio's with no room to say so", async () => {
    await open([], { fromItsLink: true });
    const shown: boolean[] = [];
    for (const [role, ownedByCurio] of [[null, false], ["watcher", false], [null, true]] as const) {
      const { container } = await draw("shared", role, {}, ownedByCurio);
      shown.push(play(container) !== null);
      cleanup();
    }
    expect(shown).toEqual([false, true, true]);
  });

  test("a run says which package a node with an interface of its own needs, when it has no result", async () => {
    await open([], { fromItsLink: true });
    const depth = { nodeId: "n1", nodeType: DEPTH, input: "" };
    const { rerender } = await draw("shared", "watcher", depth);
    await act(async () => {
      rerender(<UniversalNode data={{ ...depth, triggerExec: 1 }} isConnectable />);
    });
    expect(mockSetOutput).toHaveBeenCalledWith(expect.objectContaining({
      code: "needs-package",
      missingModule: expect.objectContaining({
        package: { id: TOOLS, kind: "node", name: "Flood tools" }, why: "no-result", from: "owner",
      }),
    }));
    expect(mockSendCode).not.toHaveBeenCalled();
    expect(mockDone).not.toHaveBeenCalled();
  });

  test("guard: a spec that only her package's behavior reads has no Play, and a run goes past it", async () => {
    await open([], { fromItsLink: true });
    const spec = { nodeId: "n1", nodeType: SPEC, input: "" };
    const { container, rerender } = await draw("shared", "watcher", spec);
    expect(play(container)).toBeNull();
    await act(async () => {
      rerender(<UniversalNode data={{ ...spec, triggerExec: 1 }} isConnectable />);
    });
    expect(mockSendCode).not.toHaveBeenCalled();
    expect(mockDone).toHaveBeenCalledWith("n1");
  });

  test("an invited editor's canvas gives each of them its Play", async () => {
    await open([], { fromItsLink: true });
    for (const name of Object.keys(SAVED) as Array<keyof typeof SAVED>) {
      const { container } = await draw("shared", "editor", { nodeType: savedAs(name) });
      expect([name, play(container) !== null]).toEqual([name, true]);
      cleanup();
    }
  });
});

describe("what stays as it was", () => {
  test("a package the account holds is drawn from its own copy, with its Play on a watcher's canvas too", async () => {
    await open([FLOOD_TOOLS], { fromItsLink: true });
    expect(tryGetNodeDescriptor(DEPTH)?.package?.ownersCopy).toBeUndefined();

    const { container } = await draw("shared", "watcher");
    expect(play(container)).not.toBeNull();
  });

  test("alice's canvas of her own dataflow asks for nothing more", async () => {
    await open([FLOOD_TOOLS], { fromItsLink: false });
    expect(mockApiFetch).not.toHaveBeenCalledWith(`/api/packages/dataflows/${PID}`);
    expect(tryGetNodeDescriptor(DEPTH)?.package?.ownersCopy).toBeUndefined();

    const { container } = await draw("owner", "owner");
    expect(play(container)).not.toBeNull();
  });
});
