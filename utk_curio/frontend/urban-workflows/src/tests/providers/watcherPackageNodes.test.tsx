/**
 * The page of someone who has only the link of another person's dataflow, and
 * whose account lacks the package one of its nodes is of.
 *
 * alice's dataflow holds Rainfall, whose widget says for how many hours it
 * rained; a script below it; Depth, a node of her package Flood tools, below
 * that; and nodes below and beside Depth. erin opens it from its link. Depth's
 * code never runs for her. Her page asks the server for it as for any node,
 * telling it of the runs her tab made above it (`ranHere`), and the server
 * answers with the stored result, or with the package the node needs
 * (`missingModule`, `reason` "package-needed"):
 *
 * - the stored result offers no run of the node's code, nor does Play's tooltip;
 * - a node that needs its package did not fail: its header says so in words of
 *   its own, its last result stays, out of date, and the next run asks again;
 * - the nodes below it were not run, and say why, and the others run;
 * - a node whose package has a backend of its own says what it needs too, and
 *   calls nothing. So does one that only an interface of its package's draws.
 *   The page alone says it of these: once a run that left them out is over,
 *   they go back to the result the dataflow opened with, and an invited
 *   editor's tab, which its room has yet to name, says nothing of them.
 *
 * The real FlowProvider, runner, node, editors and interpreters, on the real
 * registry; the server is a fake behind `fetch`. The node's container is a
 * stand-in: its header draws Play and the run's status with NodeRunControls,
 * with what the node hands its container.
 */
import React from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ReactFlow, ReactFlowProvider } from "reactflow";

// A case opens a whole dataflow and runs it up to three times.
jest.setTimeout(15000);

// jsdom polyfills React Flow needs.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
  (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

// vega ships ESM Jest's default transform skips; nothing here draws a chart.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });
jest.mock("../../hook/useVega", () => ({
  useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));
jest.mock("@monaco-editor/react", () => ({
  __esModule: true,
  default: () => <textarea data-testid="monaco" readOnly />,
}));

const mockGetShared = jest.fn();
jest.mock("../../api/projectsApi", () => {
  const actual = jest.requireActual("../../api/projectsApi");
  return {
    ...actual,
    projectsApi: { ...actual.projectsApi, getShared: (...args: unknown[]) => mockGetShared(...args) },
  };
});
const mockInvokeBackend = jest.fn();
jest.mock("../../services/packages/packageBackendApi", () => ({
  invokePackageBackend: (...args: unknown[]) => mockInvokeBackend(...args),
}));

const mockToasts = { showToast: jest.fn() };
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => mockToasts,
  useOptionalToastContext: () => mockToasts,
}));
// erin's tab in the dataflow's room, which names her a watcher.
const mockRoom = {
  connected: true,
  participantId: "p-erin",
  role: "watcher" as string | null,
  users: [] as unknown[],
  lockedNodes: {},
  activity: [] as unknown[],
  lockNode: () => undefined,
  unlockNode: () => undefined,
  onRemote: () => () => undefined,
};
jest.mock("../../providers/CollaborationProvider", () => ({ useCollab: () => mockRoom }));

jest.mock("../../components/styles", () => {
  const { NodeRunControls } = jest.requireActual("../../components/nodes/NodeRunControls");
  return {
    NodeContainer: ({ children, ...given }: any) => {
      const controls = {
        showSaveToggle: false,
        saveOutput: false,
        onSaveOutputChange: () => undefined,
        onPlay: () => undefined,
        ...given,
      };
      return (
        <div data-testid={`node-${given.nodeId}`}>
          <div data-testid={`header-${given.nodeId}`}>
            <NodeRunControls {...controls} part="play" />
            <NodeRunControls {...controls} part="status" />
          </div>
          {children}
        </div>
      );
    },
  };
});
jest.mock("../../components/DescriptionModal", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/OutputIcon", () => ({ OutputIcon: () => null }));
jest.mock("../../components/edges/InputIcon", () => ({ InputIcon: () => null }));
jest.mock("../../components/UnresolvedNode", () => ({
  UnresolvedNode: () => null,
  unresolvedNodeMessage: (nodeType: string) => `No installed package provides ${nodeType}`,
}));
jest.mock("../../components/agents/attach/NodeAgentBadges", () => ({ NodeAgentBadges: () => null }));

// The behavior and icon registries are filled before packagesClient pulls in
// the adapters, in the order packagesClient.test.ts uses.
import "../../registry/builtinBehaviors";
import "../../registry/iconRegistry";
import { registerPackageTemplates } from "../../registry/packagesClient";
import { clearPackageNodes } from "../../registry/nodeRegistry";
import { clearCurrentProject, setCurrentProject } from "../../registry/projectPackagesStore";
import { CURIO_UNIVERSAL_NODE_TYPE } from "../../constants";
import FlowProvider, { useFlowContext } from "../../providers/FlowProvider";
import { UserContext } from "../../providers/userContext";
import { useCode } from "../../hook/useCode";
import { restoredByNode, restoredOutputs } from "../../utils/restoredOutputs";
import UniversalNode from "../../components/UniversalNode";
import { loadEditor } from "../../components/editing/Editor";
import { listedPackage, shippedManifest } from "../_support/shippedPackages";

// The editor loads on demand (components/editing/Editor): here, before the first case.
beforeAll(loadEditor);

const ALICES = "alices-flood";
const TOOLS = "ai.test.flood-tools";
const TOOLS_DIR = `${TOOLS}@1`;

const VALUE = [{ types: ["VALUE"], cardinality: "1" }];
const codeTemplate = (id: string, more: object = {}) => ({
  id, label: id, category: "computation", engine: "python", editor: "code", behavior: "code", hasCode: true,
  inputPorts: VALUE, outputPorts: VALUE, ...more,
});
/** alice's package, as the package listings give it: Depth's template, one whose
 *  nodes run in a backend of the package's own, and two of an interface of its
 *  own, which did not come here: one it draws whole, and one whose controls
 *  only it reads, which has no Play. */
const FLOOD_TOOLS = listedPackage({
  id: TOOLS, name: "Flood tools", version: "1.0.0", publisher: "Test", compatibility: { major: 1 },
  templates: [
    codeTemplate("depth"),
    codeTemplate("gauge", { backendHandler: "read-gauge" }),
    codeTemplate("panel", { editor: "none", behavior: "ai-test-flood-panel", hasCode: false }),
    codeTemplate("levels", { editor: "widgets", behavior: "ai-test-flood-levels", hasCode: false, hasWidgets: true }),
  ],
});

const PYTHON = "curio.builtin/python-computation@1";
const node = (id: string, title: string, type = PYTHON, content = "return input_0\n", metadata: object = {}) =>
  ({ id, title, type, content, metadata });
const HOURS = { name: "hours", type: "number", label: "Hours", default: 3 };
const NODES = [
  node("rain", "Rainfall", PYTHON, "return [!! hours !!]\n", { widgets: [HOURS] }),
  node("clean", "Rounded", "curio.builtin/js-computation@1", "return input_0;\n"),
  node("depth", "Depth", `${TOOLS}/depth@1`, "from flood_helpers import depth\n\nreturn depth(input_0)\n"),
  node("below", "Depth by street"),
  node("last", "Deepest street"),
  node("street", "Wet streets"),
  node("length", "Their length"),
];
const EDGES = [
  ["rain", "clean"], ["clean", "depth"], ["depth", "below"], ["below", "last"],
  ["clean", "street"], ["street", "length"],
];

// -- The server ---------------------------------------------------------------

type Sent = Record<string, any>;
/** Every run the page asked the server for, in order, each with its language. */
let sent: Sent[] = [];
const asked = (id: string) => sent.filter((body) => body.nodeId === id);

/** The output a request gives, named for what it is made from: `clean-of-rain-3`. */
const nameOf = ({ nodeId, code, input }: Sent): string =>
  nodeId === "rain" ? `rain-${/return (\d+)/.exec(code)?.[1]}` : `${nodeId}-of-${input.path}`;

/** A result: alice's stored one, while Rainfall's widget says the 3 hours she ran it with. */
const result = (name: string) => ({
  stdout: [],
  stderr: "",
  output: { path: name, dataType: "int" },
  ...(name.endsWith("rain-3") ? { reused: { madeAt: "2026-12-24T23:09:00Z" } } : {}),
});
/** What the server answers for a node whose package only alice has. */
const PACKAGE_NEEDED = {
  stdout: [],
  stderr: "",
  output: { path: "", dataType: "" },
  missingModule: {
    module: "", distribution: null, installable: false, reason: "package-needed", detail: null,
    package: { id: TOOLS, kind: "node", name: "Flood tools" }, why: "changed", from: "owner",
  },
} as const;
const NEEDS =
  "This node has to run again, since its code or something above it changed. It needs Flood tools, which only " +
  "this dataflow's owner has. Ask them to invite you to edit the dataflow, or to export the package for you to import.";

/** What it answers for Depth, given the name of the output the request would give. */
let depthGets: (name: string) => unknown;

const realFetch = global.fetch;
beforeEach(() => {
  sent = [];
  depthGets = (name) => (name.endsWith("rain-3") ? result(name) : PACKAGE_NEEDED);
  (global as any).fetch = jest.fn(async (url: string, init?: any) => {
    const [, kind] = /\/process(Python|JavaScript)Code$/.exec(String(url)) ?? [];
    if (!kind) return { ok: false, status: 404, json: async () => ({}) };
    const body: Sent = { ...JSON.parse(init.body), language: kind.toLowerCase() };
    sent.push(body);
    const reply = body.nodeId === "depth" ? depthGets(nameOf(body)) : result(nameOf(body));
    return { ok: true, status: 200, json: async () => reply };
  });
});

afterEach(() => {
  // Unmounted first, so clearing the registry re-renders nothing.
  cleanup();
  clearPackageNodes();
  clearCurrentProject();
  jest.clearAllMocks();
  mockRoom.role = "watcher";
});
afterAll(() => {
  global.fetch = realFetch;
});

// -- The page -----------------------------------------------------------------

type UserContextValue = React.ContextType<typeof UserContext>;
const ERIN: UserContextValue = {
  user: { id: 9, username: "erin", name: "Erin", email: null, profile_image: null, type: null, is_guest: false },
  loading: false,
  isAuthenticated: true,
  enableUserAuth: true,
  skipProjectPage: false,
  allowGuest: true,
  sharedGuestUsername: "guest_shared",
  isSharedGuest: false,
  signup: async () => null,
  signin: async () => null,
  signinGuest: async () => null,
  signout: async () => {},
  updateProfile: async () => {},
  updateTokens: async () => {},
  saveUserType: async () => {},
  logout: () => {},
};

let api: ReturnType<typeof useFlowContext>;
let code: ReturnType<typeof useCode>;
const NODE_TYPES = { [CURIO_UNIVERSAL_NODE_TYPE]: UniversalNode };

const Canvas: React.FC = () => {
  api = useFlowContext();
  code = useCode();
  return (
    <div style={{ width: 800, height: 600 }}>
      <ReactFlow
        nodes={api.nodes}
        edges={api.edges}
        nodeTypes={NODE_TYPES}
        onNodesChange={api.onNodesChange}
        onEdgesChange={api.onEdgesChange}
      />
    </div>
  );
};

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/** erin opens alice's dataflow of *nodes* from its link. Her account lacks
 *  Flood tools, so the canvas draws its nodes from alice's copy, with what the
 *  dataflow's listing says of it (*listed*), unless she *has* it too. Each node
 *  of *results* opens with its result, in the file it names. */
async function open(
  nodes = NODES, edges = EDGES,
  { has = false, listed = {}, signedIn = ERIN, results = {} as Record<string, string> } = {},
) {
  registerPackageTemplates([
    listedPackage(shippedManifest("curio.builtin@1")),
    has ? FLOOD_TOOLS : { ...FLOOD_TOOLS, readOnly: true, ownersCopy: true, ...listed },
  ]);
  setCurrentProject(ALICES, [TOOLS_DIR]);
  mockGetShared.mockResolvedValue({
    project: { id: ALICES, name: "A flood", spec_revision: 1, updated_at: "2026-12-24T23:00:00Z", categories: {} },
    spec: {
      dataflow: {
        name: "A flood",
        task: "",
        packages: [TOOLS_DIR],
        nodes: nodes.map((each, index) => ({ ...each, x: 700 * index, y: 0 })),
        edges: edges.map(([source, target]) => ({
          id: `${source}->${target}`, source, target, sourceHandle: "out", targetHandle: "in",
        })),
      },
    },
    outputs: Object.entries(results).map(([node_id, filename]) => ({ node_id, filename, data_type: "int" })),
  });
  render(
    <UserContext.Provider value={signedIn}>
      <ReactFlowProvider>
        <FlowProvider>
          <Canvas />
        </FlowProvider>
      </ReactFlowProvider>
    </UserContext.Provider>,
  );
  await flush();
  await act(async () => {
    const { spec, outputs } = await api.loadSharedProject(ALICES);
    const loaded = code.loadTrill(spec, undefined, undefined, restoredByNode(outputs));
    api.hydrateRestoredOutputs(restoredOutputs(outputs), loaded.edges);
  });
  await flush();
  expect(api.viewerMode).toBe("shared");
}

/** Start a run and wait for it to end. */
async function runs(start: () => void) {
  await act(async () => start());
  await waitFor(() => expect(api.isRunActive).toBe(false), { timeout: 4000 });
  await flush();
}

/** What the canvas holds of a node. */
const dataOf = (id: string): any => api.nodes.find((each) => each.id === id)!.data;
const nodeOf = (id: string) => screen.getByTestId(`node-${id}`);
const header = (id: string) => screen.getByTestId(`header-${id}`);
const play = (id: string) => header(id).querySelector("svg.fa-circle-play");
const output = (id: string) => nodeOf(id).querySelector<HTMLElement>("[data-curio-node-output]");
const words = (id: string) => nodeOf(id).querySelector<HTMLElement>("[data-curio-missing-module]");
/** The line at the foot of a node that failed or was not run. */
const line = (id: string) => screen.queryByTestId(`node-outcome-${id}`);
const textOf = (element: Element | null) => (element?.textContent ?? "").replace(/\s+/g, " ").trim();

/** Rainfall's widget, set to *hours*. */
async function setHours(hours: number) {
  const field = nodeOf("rain").querySelector('input[aria-label="Hours"]')!;
  await act(async () => {
    fireEvent.change(field, { target: { value: String(hours) } });
  });
}

// -- The tests ----------------------------------------------------------------

describe("a node of the owner's package, for someone with only the dataflow's link", () => {
  test("shows its stored result, and offers no run of its code", async () => {
    await open();
    await runs(() => api.playNodesUpTo("depth"));

    expect(textOf(output("depth"))).toMatch(
      /Reused the result of .+: same code, inputs and datasets\. Saved to file: depth-of-clean-of-rain-3$/,
    );
    expect(textOf(header("depth"))).toBe("Done");
    // Curio's own node above it can run again for her, and says so.
    expect(textOf(output("rain"))).toContain("Shift+click Run this node to run its code again.");
  });

  test("has a Play whose tooltip is its name alone", async () => {
    await open();
    const says = (id: string, attribute: string) => play(id)?.getAttribute(attribute);

    expect(play("depth")).not.toBeNull();
    expect(says("depth", "data-tooltip")).toBe(says("depth", "aria-label"));
    expect(says("rain", "data-tooltip")).toContain("Shift+click");
  });

  describe("once the widget above it changed", () => {
    beforeEach(async () => {
      await open();
      await runs(() => api.runAllNodes());
      await setHours(6);
      await runs(() => api.runAllNodes());
    });

    test("says which package it needs, under its last result", () => {
      expect(textOf(words("depth"))).toBe(NEEDS);
      expect(textOf(output("depth"))).toContain("Saved to file: depth-of-clean-of-rain-3");
    });

    test("did not fail: its header reads Needs a package, and its result is out of date", () => {
      expect(textOf(header("depth"))).toBe("Needs a package");
      expect(line("depth")).toBeNull();
      expect(output("depth")).not.toHaveStyle({ color: "#c0392b" });
      expect(api.nodeExecStatus.depth).toBe("stale");
    });

    test("leaves the nodes below it not run, and the one it feeds says why; the others run", () => {
      expect([header("below"), header("last")].map(textOf)).toEqual(["Not run", "Not run"]);
      expect(textOf(line("below"))).toMatch(
        /^Not run ?"Depth", the node feeding this one, needs a package\. Open it to see which\./,
      );
      expect(line("below")).not.toHaveClass("error");
      expect(textOf(line("last"))).not.toMatch(/failed|Error/);
      expect([asked("below"), asked("length")].map((requests) => requests.length)).toEqual([1, 2]);
    });

    test("is named to a node further below it as a node above, not as the one feeding it", () => {
      expect(textOf(line("last"))).toMatch(
        /^Not run ?"Depth", a node above this one, needs a package\. Open it to see which\./,
      );
    });
  });

  test("is asked for again by the next run of a node below it, though its input stayed", async () => {
    await open();
    await runs(() => api.runAllNodes());
    // The server cannot tell any more whether something changed.
    depthGets = () => PACKAGE_NEEDED;
    await runs(() => api.playNodesUpTo("depth"));
    const before = sent.length;

    // Then her account has the package.
    depthGets = result;
    await runs(() => api.playNodesUpTo("below"));

    expect(sent.slice(before).map((body) => body.nodeId)).toEqual(["depth", "below"]);
    expect(textOf(header("depth"))).toBe("Done");
    expect(words("depth")).toBeNull();
  });

  test("tells the server of the tab's runs its input came from, as they were asked for", async () => {
    /** What it tells of the run that gave *name*. */
    const told = (name: string) => {
      const { language, code: ran, nodeType, nodeId, input, inputSlots } = sent.find((body) => nameOf(body) === name)!;
      return expect.objectContaining({
        output: name, language, code: ran, nodeType, nodeId, input, ...(inputSlots ? { inputSlots } : {}),
      });
    };
    const byOutput = (above: Sent[] = []) =>
      [...above].sort((a, b) => String(a.output).localeCompare(String(b.output)));

    await open();
    // Run All, then with the widget changed, then with it changed back.
    for (const hours of [3, 6, 3]) {
      await setHours(hours);
      await runs(() => api.runAllNodes());
    }

    expect(asked("depth").map(({ ranHere }) => byOutput(ranHere))).toEqual(
      [3, 6, 3].map((hours) => [told(`clean-of-rain-${hours}`), told(`rain-${hours}`)]),
    );
    expect(asked("clean").map(({ language }) => language)).toEqual(["javascript", "javascript", "javascript"]);
    expect(sent.filter((body) => body.nodeId !== "depth" && "ranHere" in body)).toEqual([]);
  });

  test("whose package has a backend of its own, says which package it needs and calls nothing", async () => {
    await open([node("gauge", "Gauge", `${TOOLS}/gauge@1`, "river 3")], []);
    await runs(() => api.playNodesUpTo("gauge"));

    expect(textOf(words("gauge"))).toMatch(/^This node has no stored result\. It needs Flood tools\b/);
    expect(textOf(header("gauge"))).toBe("Needs a package");
    expect(mockInvokeBackend).not.toHaveBeenCalled();
    expect(sent).toEqual([]);
  });

  // Of a node with a backend of its package's own the page knows these by itself.
  const GUEST: UserContextValue = { ...ERIN, user: { ...ERIN.user!, is_guest: true } };
  test.each([
    ["only alice has it", ERIN, false, "which only this dataflow's owner has. Ask them to invite you"],
    ["the shared catalog has it", ERIN, true, "which your account does not have. Add it on the Node Catalog page"],
    ["she is a guest of a hosted Curio", GUEST, true, "Adding Flood tools is not available for guest users"],
  ])("whose package has a backend of its own, says how to get it when %s", async (_when, signedIn, inCatalog, how) => {
    await open([node("gauge", "Gauge", `${TOOLS}/gauge@1`, "river 3")], [], { signedIn, listed: { inCatalog } });
    await runs(() => api.playNodesUpTo("gauge"));

    expect(textOf(words("gauge"))).toContain(how);
  });

  // One that only its package's interface draws asks the server for nothing.
  describe.each<[string, object, string]>([
    ["needed a package", PACKAGE_NEEDED, "Not run"],
    ["failed", { stdout: [], stderr: "NameError: depth", output: { path: "", dataType: "str" } }, "Error"],
  ])("that only an interface of its package's draws, left out of a run since the node above it %s", (_why, answer, says) => {
    test.each<[string, string, string, string, number]>([
      ["its result, which the dataflow opened with", "panel", "own-1", "Done", 1],
      ["which package it needs, with no result of it", "panel", "", "Needs a package", 0],
      ["its result, with no Play", "levels", "own-1", "Done", 1],
      ["nothing, as before that run, with no Play and no result of it", "levels", "", "", 1],
    ])("shows, once a run reaches it again, %s", async (_what, template, stored, then, ranBelow) => {
      const above = { rain: "rain-3", depth: "depth-of-rain-3" };
      depthGets = (name) => (name.endsWith("rain-3") ? result(name) : answer);
      await open(
        [NODES[0], NODES[2], node("own", "Own", `${TOOLS}/${template}@1`, ""), node("after", "After")],
        [["rain", "depth"], ["depth", "own"], ["own", "after"]],
        { results: stored ? { ...above, own: stored } : above },
      );
      expect(play("own") === null).toBe(template === "levels");
      await setHours(6);
      await runs(() => api.runAllNodes());
      expect(textOf(header("own"))).toBe(says);
      expect(asked("after")).toEqual([]);

      await setHours(3);
      await runs(() => api.runAllNodes());

      expect(textOf(header("own"))).toBe(then);
      expect(dataOf("own").output.content).toBe(stored ? `Saved to file: ${stored}` : "");
      // The node below is reached, and asks for its result once it has one to read.
      expect(dataOf("after").triggerExec ?? 0).toBe(ranBelow);
      expect(asked("after")).toHaveLength(stored ? 1 : 0);
    });
  });

  // An invited editor's tab is one the page cannot tell from a watcher's until
  // the room has named it.
  test.each([
    ["a backend of its package's own runs", "gauge"],
    ["only an interface of its package's draws", "panel"],
  ])("that %s has no Play until the room names the tab a watcher's, and a run goes past it", async (_what, template) => {
    mockRoom.role = null;
    await open([node("own", "Own", `${TOOLS}/${template}@1`, ""), node("after", "After")], [["own", "after"]]);
    expect(play("own")).toBeNull();

    await runs(() => api.runAllNodes());

    expect(words("own")).toBeNull();
    expect(textOf(header("own"))).toBe("");
    expect(dataOf("after").triggerExec).toBe(1);
    expect(mockInvokeBackend).not.toHaveBeenCalled();
  });
});

test("guard: for an account that has the package too, the node runs as any other", async () => {
  await open(NODES, EDGES, { has: true });
  await runs(() => api.playNodesUpTo("depth"));

  expect(textOf(output("depth"))).toContain(
    "Shift+click Run this node to run its code again. Saved to file: depth-of-clean-of-rain-3",
  );
  expect(play("depth")?.getAttribute("data-tooltip")).toContain("Shift+click");
  expect(asked("depth")).toHaveLength(1);
  expect(asked("depth")[0]).not.toHaveProperty("ranHere");
});
