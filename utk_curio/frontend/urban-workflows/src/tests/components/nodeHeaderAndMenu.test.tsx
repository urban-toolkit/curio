/**
 * A node's header and its menu, drawn by the real container: what a press on
 * each part does, and what it leaves alone.
 *
 * - A press on the name, the icon or the empty header is the node's, which
 *   React Flow selects: nothing is renamed, run or removed by it.
 * - The pencil, and Rename in the menu, turn the name into its field, on a
 *   folded node too, which stays folded.
 * - A right-click opens the menu where a press drags the node, never presses
 *   what is under it, and leaves an editor its own.
 * - Nothing pressed or typed in the menu reaches the node, which an arrow key
 *   would move.
 * - Each row does what it says, and is there only where it can.
 *
 * The editor is a stand-in that hands the header its tabs as NodeEditor does
 * (nodeEditorForItsMenu.test.tsx). What needs a browser's layout, such as what
 * moves as the pointer arrives, is test_node_header_e2e.py's.
 */
import React, { useLayoutEffect } from "react";
import { createPortal } from "react-dom";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import "@testing-library/jest-dom";
import { ReactFlowProvider, useStoreApi } from "reactflow";
import { faCode, faCube, faUpload } from "@fortawesome/free-solid-svg-icons";

jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });
jest.mock("../../hook/useVega", () => ({ useVega: () => ({ handleCompileGrammar: jest.fn() }) }));

const mockFlow: Record<string, any> = {};
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow }));
const mockCollab: { role: string | null } = { role: null };
jest.mock("../../providers/CollaborationProvider", () => ({ useCollab: () => mockCollab }));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
const mockProducers = new Map<string, any>();
const mockDatasets = new Map<string, any>();
jest.mock("../../providers/DatasetPaletteContext", () => ({
  useDatasetPalette: () => ({
    datasetRevealId: null,
    setDatasetRevealId: jest.fn(),
    installedComputedByProducer: mockProducers,
    datasetsById: mockDatasets,
  }),
}));
const mockRequests: { dataflowId: string; viewer: string; requests: any[] } = { dataflowId: "d1", viewer: "editor", requests: [] };
jest.mock("../../services/editorRequests", () => ({
  ...jest.requireActual("../../services/editorRequests"),
  useHeldEditorRequests: () => mockRequests,
}));
jest.mock("../../hook/useCode", () => ({ useCode: () => ({}) }));
jest.mock("../../components/datasets/useDataFileImport", () => ({
  useDataFileImport: () => jest.fn(),
  hasFileDrag: () => false,
}));
jest.mock("../../components/datasets/useAskTheOwner", () => ({ useAskTheOwner: () => null }));
jest.mock("../../components/packages/useAskForPackage", () => ({ useAskForPackage: () => null }));
jest.mock("../../components/packages/editing/NodeSaveAsModal", () => ({ NodeSaveAsModal: () => null }));
jest.mock("../../components/packages/editing/NodeTemplateConfigModal", () => ({
  NodeTemplateConfigModal: ({ show }: { show: boolean }) =>
    show ? <div role="dialog" aria-label="Node settings" /> : null,
}));

import { NodeContainer } from "../../components/styles";
import { NodeHeader } from "../../components/nodes/NodeHeader";
import { ScenarioHeadersContext } from "../../components/scenarios/scenarioHeaders";
import { CanvasLevelContext, createCanvasLevel, type FollowedLevel } from "../../providers/flow/canvasLevel";
import { useNodeHeaderSlot, useNodeHeaderTabs } from "../../components/editing/nodeHeaderSlot";
import { NotebookViewContext } from "../../providers/flow/notebookViewContext";
import { PackagePaletteProvider } from "../../providers/packages/PackagePaletteContext";
import { registerNode } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";
import type { NodeMark } from "../../utils/nodeRunStatus";

const LOADER = "curio.builtin/data-loading@1";
const NOTE = "curio.builtin/note@1";
const HEAT = "acme.maps/heat@1";
const ICON_ONLY = "acme.maps/pin@1";
const TRIPS = "acme.maps/trips@1";

function register(id: string, over: Partial<NodeDescriptor> & { label: string }) {
  const packageId = id.split("/")[0];
  registerNode({
    id,
    source: "package",
    package: { packageId, major: 1, version: "1.0.0", name: packageId === "acme.maps" ? "Maps" : "Curio" },
    category: "data",
    icon: faCube,
    inputPorts: [],
    outputPorts: [],
    editor: "code",
    inPalette: true,
    description: "What it does.",
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    adapter: { handles: [], editor: null, container: {}, useNodeBehavior: () => ({}) },
    ...over,
  } as unknown as NodeDescriptor);
}

beforeAll(() => {
  register(LOADER, {
    label: "Data Loading", icon: faUpload, loadsDataset: true, dataIconRefs: { csv: "fa-solid:cube" },
  });
  register(NOTE, { label: "Note", category: "flow" });
  register(HEAT, { label: "Heat", category: "vis_grammar" });
  register(ICON_ONLY, { label: "Pin", category: "computation" });
  register(TRIPS, { label: "Trips", category: "computation", summary: "Trips that start or end in each place" });
});

beforeEach(() => {
  mockCollab.role = null;
  mockRequests.requests = [];
  mockProducers.clear();
  for (const key of Object.keys(mockFlow)) delete mockFlow[key];
  Object.assign(mockFlow, {
    applyRemoveChanges: jest.fn(),
    setPinForDashboard: jest.fn(),
    dashboardPins: {},
    allMinimized: 0,
    setExpandStatus: jest.fn(),
    updateDataNode: jest.fn(),
    updateDefaultCode: jest.fn(),
    acceptSuggestion: jest.fn(),
    nodeExecStatus: {},
    playNodesUpTo: jest.fn(),
    dashboardOn: false,
    dashboardLocked: false,
    markDirty: jest.fn(),
    markNodeStale: jest.fn(),
    requestAutoRun: jest.fn(),
    defaultSaveOutputDataset: false,
    recordOutputsSoon: jest.fn(),
    viewerMode: "owner",
  });
});

const editor = { openProvenance: jest.fn(), showTab: jest.fn() };
/** The canvas's level, and the pane the editor says it shows. */
let level: FollowedLevel;
let showPane: (tab: string) => void;
beforeEach(() => {
  level = createCanvasLevel();
});
const zoom = (to: number) => act(() => level.moved(to, false));

/** The node's editor, as far as its header goes. */
function Editor() {
  const slot = useNodeHeaderSlot();
  const tabs = useNodeHeaderTabs();
  useLayoutEffect(() => {
    if (!tabs) return;
    tabs.editor.current = { tabs: [{ key: "code", word: "Code", icon: faCode }], ...editor };
    showPane = (tab) => act(() => tabs.shown(tab));
  });
  return (
    <>
      {slot ? createPortal(<button type="button">Code</button>, slot) : null}
      <div className="nodrag" data-testid="editor">
        return df
        <input aria-label="A field in the node" />
      </div>
    </>
  );
}

/** What reaches the node from what is drawn in it, as React Flow and the room's lock hear it. */
const heard = { onClick: jest.fn(), onKeyDown: jest.fn(), onFocus: jest.fn(), onContextMenu: jest.fn() };

/** What else stands on the canvas, its scenarios' headers among it, and its zoom. */
let canvas: { around: any[]; headers?: any[]; zoom: number } = { around: [], zoom: 1 };
beforeEach(() => {
  canvas = { around: [], zoom: 1 };
});

/** React Flow holds them and the node, as the canvas's store does. */
function Holds({ data }: { data: any }) {
  const store = useStoreApi();
  useLayoutEffect(() => {
    store.getState().setNodes([{ id: "n1", position: { x: 0, y: 1000 }, width: 525, height: 350, data }, ...canvas.around]);
    store.setState({ transform: [0, 0, canvas.zoom] });
  }, [store, data]);
  return null;
}

function draw(
  data: Record<string, unknown> = {},
  { notebook = false, ...over }: Partial<React.ComponentProps<typeof NodeContainer>> & { notebook?: boolean } = {},
) {
  const given = { nodeId: "n1", nodeType: LOADER, ...data };
  const promptDescription = jest.fn();
  const node = (given: Record<string, unknown>) => (
    <ReactFlowProvider>
      <PackagePaletteProvider>
        <NotebookViewContext.Provider value={{ on: notebook, laneX: new Map(), cellWidth: 1065, reveal: () => false }}>
        <CanvasLevelContext.Provider value={level}>
        <ScenarioHeadersContext.Provider value={() => canvas.headers ?? []}>
          <Holds data={given} />
          <div className="react-flow__node" data-id="n1" {...heard}>
            <NodeContainer
              data={given}
              nodeId="n1"
              promptDescription={promptDescription}
              setOutputCallback={jest.fn()}
              sendCodeToWidgets={jest.fn()}
              output={{ code: "", content: "" } as any}
              nodeWidth={525}
              nodeHeight={350}
              cellBox={notebook ? { width: 1065, minHeight: 100 } : undefined}
              {...over}
            >
              <Editor />
            </NodeContainer>
          </div>
        </ScenarioHeadersContext.Provider>
        </CanvasLevelContext.Provider>
        </NotebookViewContext.Provider>
      </PackagePaletteProvider>
    </ReactFlowProvider>
  );
  const drawn = render(node(given));
  Object.values(heard).forEach((mock) => mock.mockClear());
  Object.values(editor).forEach((mock) => mock.mockClear());
  return { ...drawn, promptDescription, change: (more: Record<string, unknown>) => drawn.rerender(node({ ...given, ...more })) };
}

const header = () => document.querySelector<HTMLElement>(".curio-node-header")!;
const chip = () => document.querySelector<HTMLElement>(".curio-node-chip");
const menu = () => screen.queryByRole("menu", { name: "Node menu" });
/** Each row of the menu, and what it says. */
const menuRows = () => Array.from(menu()!.querySelectorAll("button"));
const says = (row: Element) => row.querySelector("span")!.textContent;
const rows = () => menuRows().map(says);
const field = () => screen.queryByRole("textbox", { name: "Node title" });
const button = (name: string | RegExp) => within(header()).queryByRole("button", { name });

/** A mouse's whole press of *element*, its main button. */
function press(element: Element) {
  fireEvent.pointerDown(element, { button: 0, clientX: 5, clientY: 5 });
  fireEvent.pointerUp(element, { button: 0, clientX: 5, clientY: 5 });
  fireEvent.click(element, { detail: 1 });
}
function openMenu() {
  press(button("Node menu")!);
  expect(menu()).not.toBeNull();
}
function choose(label: string) {
  fireEvent.click(menuRows().find((row) => says(row) === label)!, { detail: 1 });
}

describe("a press on the header outside its buttons", () => {
  test.each([
    ["the name", () => document.querySelector("[data-curio-node-title]")!],
    ["the line under it", () => document.querySelector("[data-curio-node-type]")!],
    ["the icon", () => document.querySelector("[data-curio-node-icon]")!],
    ["the empty header", () => header()],
  ])("on %s is the node's, and does nothing else", (_part, part) => {
    draw({ title: "Open-air parks" });
    press(part());
    expect(heard.onClick).toHaveBeenCalledTimes(1);
    expect(field()).toBeNull();
    expect(menu()).toBeNull();
    for (const write of ["updateDataNode", "applyRemoveChanges", "playNodesUpTo", "setPinForDashboard"]) {
      expect(mockFlow[write]).not.toHaveBeenCalled();
    }
  });
});

describe("what the header says", () => {
  test("a renamed node's type, under its name, with its package and what it does on hover", () => {
    draw({ title: "Hot blocks", nodeType: HEAT });
    expect(document.querySelector("[data-curio-node-title]")).toHaveTextContent("Hot blocks");
    const type = document.querySelector("[data-curio-node-type]")!;
    expect(type).toHaveTextContent("Heat · Maps");
    expect(type).toHaveAttribute("data-tooltip", "Heat\nWhat it does.\nacme.maps@1, version 1.0.0");
    expect(document.querySelector("[data-curio-node-icon]")).toHaveAttribute("data-tooltip", type.getAttribute("data-tooltip"));
  });

  test("the icon its type's manifest names, on its category's tint, with a check once its result holds", () => {
    const { unmount } = draw();
    const tile = () => document.querySelector("[data-curio-node-icon]")!;
    expect(tile().querySelector("svg.fa-upload")).not.toBeNull();
    expect(tile()).toHaveClass("tile_data");
    expect(tile().querySelector('[data-tooltip="Executed"]')).toBeNull();
    unmount();
    mockFlow.nodeExecStatus = { n1: "executed" };
    draw();
    expect(tile().querySelector('[data-tooltip="Executed"]')).not.toBeNull();
  });

  test("that a result is out of date", () => {
    mockFlow.nodeExecStatus = { n1: "stale" };
    draw({}, { output: { code: "success", content: "" } as any });
    expect(header()).toHaveTextContent("Stale");
    expect(header()).not.toHaveTextContent("Done");
  });

  test("that it runs, by a spinner around Play, since its buttons take the word's place", () => {
    const running = () => within(header()).queryByRole("img", { name: "Running" });
    const { unmount } = draw({}, { output: { code: "exec", content: "" } });
    expect(running()).toBeInTheDocument();
    fireEvent.click(header().querySelector("svg.fa-circle-play")!);
    expect(mockFlow.playNodesUpTo).toHaveBeenCalledTimes(1);
    unmount();
    draw({}, { output: { code: "success", content: "" } });
    expect(running()).toBeNull();
  });

  test("the pin, before the name, which has the rest of the row; beside a pill its tools keep their room, so it never moves", () => {
    mockFlow.dashboardPins = { n1: true };
    const pinned = draw();
    expect(within(header()).getByRole("img", { name: "Pinned to the dashboard" }).nextElementSibling)
      .toHaveAttribute("data-curio-node-title-box");
    expect(header()).not.toHaveAttribute("data-curio-keeps-room");
    pinned.unmount();
    mockFlow.dashboardPins = {};
    mockProducers.set("n1", { id: "computed.n1", title: "Parks", format: "parquet", origin: "computed" });
    draw();
    expect(within(header()).getByRole("button", { name: /^Reveal output Parks/ })).toBeInTheDocument();
    expect(header()).toHaveAttribute("data-curio-keeps-room", "true");
  });
});

describe("a node's WAITING pill", () => {
  // What an invited editor asked the dataflow's owner to add: a package, or a
  // model he dropped on a node, which the request names.
  const asks = (dirName: string, nodeIds: string[] = []) => ({
    proposalId: "r1", kind: "packages", tool: "package.install", status: "pending", summary: "", preview: "",
    by: { kind: "person", account: "bob", name: "Bob Test" }, dirName, packageName: "Heat maps", nodeIds,
  });
  const pill = () => header().querySelector('[data-curio-waits-for-owner="true"]');

  test.each([
    ["its package waits for the owner", HEAT, asks("acme.maps@1"), true],
    ["a model dropped on it does", HEAT, asks("model.acme.trees@1", ["n1"]), true],
    ["another package does", HEAT, asks("acme.charts@1"), false],
    ["a model dropped on another node does", HEAT, asks("model.acme.trees@1", ["n2"]), false],
    ["it is one of Curio's own", LOADER, asks("model.acme.trees@1", ["n1"]), false],
  ])("while %s", (_why, nodeType, request, shown) => {
    mockRequests.requests = [request];
    draw({ nodeType });
    expect(!!pill()).toBe(shown);
    if (shown) expect(pill()).toHaveTextContent("WAITING");
  });

  test("is not there while nothing waits, and no other pill says a node is a package's", () => {
    draw({ nodeType: HEAT });
    expect(pill()).toBeNull();
    expect(button(/^Open package /)).toBeNull();
    expect(header()).not.toHaveTextContent("PACKAGE");
  });
});

describe("renaming", () => {
  test("the pencil turns the name into its field, selected whole, and Enter keeps the new name", async () => {
    draw({ title: "Parks" });
    press(button("Edit node title: Parks")!);
    expect(field()).toHaveFocus();
    expect((field() as HTMLInputElement).selectionEnd).toBe("Parks".length);
    await userEvent.keyboard("Open-air parks{Enter}");
    expect(mockFlow.updateDataNode).toHaveBeenCalledTimes(1);
    expect(mockFlow.updateDataNode.mock.calls[0]).toEqual(["n1", expect.objectContaining({ title: "Open-air parks" })]);
    expect(field()).toBeNull();
  });

  test("Rename in the menu does too: the field keeps the focus as the menu closes", async () => {
    draw({ title: "Parks" });
    openMenu();
    await act(async () => choose("Rename"));
    expect(menu()).toBeNull();
    expect(field()).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(field()).toBeNull();
    expect(mockFlow.updateDataNode).not.toHaveBeenCalled();
  });

  test("a folded node is renamed on its chip, and stays folded", async () => {
    draw({ title: "Parks", minimized: true });
    fireEvent.contextMenu(chip()!, { clientX: 20, clientY: 20 });
    await act(async () => choose("Rename"));
    expect(chip()).toContainElement(field());
    fireEvent.click(field()!, { detail: 1 });
    await userEvent.keyboard("Trees{Enter}");
    expect(mockFlow.updateDataNode.mock.calls).toEqual([["n1", expect.objectContaining({ title: "Trees", minimized: true })]]);
  });

  test("a press in the field that ends on the chip, as one that selects its text can, opens nothing", async () => {
    draw({ title: "Parks", minimized: true });
    fireEvent.contextMenu(chip()!, { clientX: 20, clientY: 20 });
    await act(async () => choose("Rename"));
    await userEvent.keyboard("Trees");
    fireEvent.click(chip()!, { detail: 1 });
    expect(field()).toHaveValue("Trees");
    expect(mockFlow.updateDataNode).not.toHaveBeenCalled();
  });
});

describe("a right-click", () => {
  test.each([
    ["the name", () => document.querySelector("[data-curio-node-title]")!],
    ["Play", () => header().querySelector("svg.fa-circle-play")!],
    ["Delete node", () => button("Delete node")!],
    ["Minimize", () => button("Minimize")!],
  ])("on %s opens the menu, and presses nothing", (_part, part) => {
    draw();
    fireEvent.pointerDown(part(), { button: 2, clientX: 5, clientY: 5 });
    const taken = !fireEvent.contextMenu(part(), { button: 2, clientX: 5, clientY: 5 });
    fireEvent.pointerUp(part(), { button: 2, clientX: 5, clientY: 5 });
    expect(taken).toBe(true);
    expect(menu()).not.toBeNull();
    for (const write of ["updateDataNode", "applyRemoveChanges", "playNodesUpTo"]) {
      expect(mockFlow[write]).not.toHaveBeenCalled();
    }
  });

  test("in an editor, a field or a chart is theirs", () => {
    draw({ title: "Parks" });
    expect(fireEvent.contextMenu(screen.getByTestId("editor"))).toBe(true);
    press(button(/^Edit node title/)!);
    expect(fireEvent.contextMenu(field()!)).toBe(true);
    expect(menu()).toBeNull();
  });

  test("on a dashboard's tile is the browser's", () => {
    mockFlow.dashboardOn = true;
    draw();
    expect(fireEvent.contextMenu(document.querySelector(".curio-dashboard-tile-handle")!)).toBe(true);
    expect(menu()).toBeNull();
  });
});

describe("the menu", () => {
  test("opens at its button, and the button closes it", () => {
    draw();
    openMenu();
    expect(button("Node menu")).toHaveAttribute("aria-expanded", "true");
    // Its tools stay in sight, though the pointer and the focus are in the menu.
    expect(document.querySelector(".curio-node-card")).toHaveClass("has-menu");
    press(button("Node menu")!);
    expect(menu()).toBeNull();
    expect(document.querySelector(".curio-node-card")).not.toHaveClass("has-menu");
  });

  test("opens from the keyboard, and Escape gives the focus back to its button", async () => {
    draw();
    act(() => button("Node menu")!.focus());
    await userEvent.keyboard("{Enter}");
    expect(menuRows()[0]).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(menu()).toBeNull();
    expect(button("Node menu")).toHaveFocus();
  });

  test("keeps its keys, presses and focus from the node, which an arrow would move and a focus would lock", async () => {
    draw();
    openMenu();
    Object.values(heard).forEach((mock) => mock.mockClear());
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{ArrowUp}");
    fireEvent.contextMenu(menu()!);
    choose("Provenance");
    expect(editor.openProvenance).toHaveBeenCalledTimes(1);
    for (const [what, mock] of Object.entries(heard)) expect([what, mock.mock.calls.length]).toEqual([what, 0]);
  });

  test("lets a key that comes up in it go on to the page, where React Flow waits for one that went down before", () => {
    const up = jest.fn();
    document.addEventListener("keyup", up);
    draw();
    openMenu();
    fireEvent.keyUp(menuRows()[0], { key: "Enter" });
    document.removeEventListener("keyup", up);
    expect(up).toHaveBeenCalledTimes(1);
  });

  test("lies over a drawer that stays open beside the canvas", () => {
    draw();
    openMenu();
    expect(menu()!.style.zIndex).toBe("var(--curio-z-modal)");
  });

  test("closes when someone else folds the node", () => {
    const { change } = draw();
    openMenu();
    change({ minimized: true });
    expect(chip()).not.toBeNull();
    expect(menu()).toBeNull();
  });

  test("runs, pins, saves, describes, folds and removes the node", () => {
    const { promptDescription } = draw();
    const chosen = (label: string) => {
      openMenu();
      choose(label);
      expect(menu()).toBeNull();
    };
    chosen("Run this node");
    expect(mockFlow.playNodesUpTo.mock.calls).toEqual([["n1", { fresh: false }]]);
    chosen("Pin to dashboard");
    expect(mockFlow.setPinForDashboard.mock.calls).toEqual([["n1", true]]);
    chosen("Save output");
    expect(mockFlow.updateDataNode.mock.calls).toEqual([["n1", expect.objectContaining({ saveOutputDataset: true })]]);
    expect(mockFlow.recordOutputsSoon).toHaveBeenCalledTimes(1);
    chosen("About Data Loading");
    expect(promptDescription).toHaveBeenCalledTimes(1);
    chosen("Node settings");
    expect(screen.getByRole("dialog", { name: "Node settings" })).toBeInTheDocument();
    chosen("Minimize");
    expect(mockFlow.updateDataNode).toHaveBeenLastCalledWith("n1", expect.objectContaining({ minimized: true }));
    expect(mockFlow.applyRemoveChanges).not.toHaveBeenCalled();
    chosen("Delete node");
    expect(mockFlow.applyRemoveChanges.mock.calls).toEqual([[[{ id: "n1", type: "remove" }]]]);
  });

  test("on the owner's canvas has every row the node has", () => {
    draw();
    openMenu();
    expect(rows()).toEqual([
      "Run this node", "Rename", "Node settings", "About Data Loading", "Show in Built-in nodes", "Provenance",
      "Save output", "Pin to dashboard", "Minimize", "Delete node",
    ]);
  });

  test("on a read-only canvas neither renames nor removes, and the header has no pencil or bin", () => {
    mockFlow.viewerMode = "shared";
    draw();
    expect(button(/^Edit node title/)).toBeNull();
    expect(button("Delete node")).toBeNull();
    openMenu();
    expect(rows()).not.toContain("Rename");
    expect(rows()).not.toContain("Delete node");
    expect(rows()).toContain("Node settings");
  });

  test("in a notebook cell, which keeps its size and has no palettes, neither folds nor shows the node's type there", () => {
    draw({}, { notebook: true });
    expect(button("Minimize")).toBeNull();
    openMenu();
    expect(rows()).toEqual([
      "Run this node", "Rename", "Node settings", "About Data Loading", "Provenance", "Save output", "Pin to dashboard",
    ]);
  });

  test("a folded node opens from its menu", () => {
    draw({ minimized: true });
    fireEvent.contextMenu(chip()!, { clientX: 20, clientY: 20 });
    expect(rows()).toContain("Open");
    expect(rows()).not.toContain("Minimize");
    choose("Open");
    expect(mockFlow.updateDataNode).toHaveBeenCalledWith("n1", expect.objectContaining({ minimized: undefined }));
  });

  test("a node with nothing to run has no Play and no Save output", () => {
    draw({}, { disablePlay: true });
    expect(header().querySelector("svg.fa-circle-play")).toBeNull();
    openMenu();
    expect(rows()).not.toContain("Run this node");
    expect(rows()).not.toContain("Save output");
    expect(rows()).toContain("Pin to dashboard");
  });
});

/**
 * An icon-only node (its manifest's `containerStyle.noContent`) is its chip
 * alone, on which no header is ever drawn: drop one by mistake and the only way
 * to remove it was the Delete key, which nothing on screen suggests. No
 * built-in template is one (noContentNodeDelete.test.ts); a package's can be.
 */
describe("an icon-only node", () => {
  test("has its menu on its chip: what it is, and a way to remove it", () => {
    const { promptDescription } = draw({ nodeType: ICON_ONLY }, { noContent: true, nodeWidth: 50, nodeHeight: 180 });
    expect(header()).toBeNull();
    const opener = within(chip()!).getByRole("button", { name: "Node menu" });
    press(opener);
    expect(rows()).toEqual([
      "Run this node", "Node settings", "About Pin", "Show in Node Catalog", "Provenance", "Save output",
      "Pin to dashboard", "Delete node",
    ]);
    choose("About Pin");
    expect(promptDescription).toHaveBeenCalledTimes(1);
    press(opener);
    choose("Delete node");
    expect(mockFlow.applyRemoveChanges.mock.calls).toEqual([[[{ id: "n1", type: "remove" }]]]);
  });
});

/** Zoomed out (`providers/flow/canvasLevel`), the node gives way to its summary. */
test.each([
  ["with room for the word, a header's icon marks", false, { done: "done", stale: null, error: null, package: null, running: null }],
  ["with none, it marks what the word would say, but that it runs", true, { done: "done", stale: "stale", error: "error", package: "package", running: null }],
])("%s", (_what, bare, marks) => {
  for (const [mark, shown] of Object.entries(marks)) {
    const { container, unmount } = render(
      <NodeHeader
        headerRef={() => {}}
        fit={{ pillsCompact: bare, tabIcons: bare, tabsInMenu: bare, bare }}
        descriptor={undefined}
        name="Parks"
        typeLine="Python Computation"
        typeTooltip=""
        executed={mark === "done"}
        mark={mark as NodeMark}
        renaming={false}
        onRenaming={() => {}}
        pinned={false}
        tabSlotRef={() => {}}
        menuOpen={false}
        onMenu={() => {}}
        onDelete={() => {}}
      />,
    );
    expect([mark, container.querySelector("[data-curio-node-mark]")?.getAttribute("data-curio-node-mark") ?? null]).toEqual([mark, shown]);
    unmount();
  }
});

describe("zoomed out", () => {
  const summary = () => document.querySelector<HTMLElement>("[data-curio-node-summary]:not([data-curio-caption-of])");
  const card = () => document.querySelector<HTMLElement>(".curio-node-card")!;
  const inNode = () => screen.getByRole("textbox", { name: "A field in the node" });

  test("shows a summary of what it is and how its last run went, and nothing of it before", () => {
    draw({ title: "Hot blocks", nodeType: HEAT }, { output: { code: "error", content: "boom" } });
    expect(summary()).toBeNull();
    zoom(0.3);
    expect(summary()!.querySelector("[data-curio-summary-name]")).toHaveTextContent("Hot blocks");
    expect(summary()!.querySelector("[data-curio-summary-type]")).toHaveTextContent("Heat · Maps");
    expect(summary()!.querySelector("[data-curio-summary-status]")).toHaveTextContent("Error");
    expect(summary()!.querySelector("[data-curio-summary-icon] svg")).toBeInTheDocument();
    expect(summary()!.querySelector("[data-curio-node-mark]")).toHaveAttribute("data-curio-node-mark", "error");
    zoom(0.8);
    expect(summary()).toBeNull();
  });

  test.each([
    ["never ran", {}, "Not run yet", null],
    ["runs", { code: "exec" }, "Running", "running"],
    ["needs a package", { code: "needs-package" }, "Needs a package", "package"],
  ])("a node that %s says so, in a word and on its icon", (_what, output, word, mark) => {
    draw({}, { output: { code: "", content: "", ...output } });
    zoom(0.3);
    expect(summary()!.querySelector("[data-curio-summary-status]")).toHaveTextContent(word);
    expect(summary()!.querySelector("[data-curio-node-mark]")?.getAttribute("data-curio-node-mark") ?? null).toBe(mark);
  });

  test("a node that never ran has no mark, though the canvas has yet to run it", () => {
    mockFlow.nodeExecStatus = { n1: "stale" };
    draw();
    zoom(0.3);
    expect(summary()!.querySelector("[data-curio-summary-status]")).toHaveTextContent("Not run yet");
    expect(summary()!.querySelector("[data-curio-node-mark]")).toBeNull();
  });

  const facts = () => Array.from(summary()!.querySelectorAll("[data-curio-summary-fact]"), (fact) => fact.textContent);

  test("says its first settings and what it gives", () => {
    mockFlow.outputs = [{ nodeId: "n1", output: { path: "a", dataType: "geodataframe" } }];
    draw({
      nodeType: HEAT,
      widgets: [{ name: "area", type: "number", label: "Minimum area", default: 500, options: { units: "m²" } }],
    });
    zoom(0.3);
    expect(facts()).toEqual(["Minimum area: 500 m²", "Gives a geo table"]);
  });

  test("a loader says what it loads, and its type on its icon at every zoom", () => {
    draw({ title: "Trips", code: 'return pd.read_csv("a/trips.csv")' });
    const badge = (icon: string) => document.querySelector(`[${icon}] [data-curio-data-type]`);
    expect(badge("data-curio-node-icon")).toHaveAttribute("data-curio-data-type", "csv");
    expect(badge("data-curio-node-icon")).toHaveAttribute("data-tooltip", "CSV");
    zoom(0.3);
    expect(badge("data-curio-summary-icon")).toHaveAttribute("data-curio-data-type", "csv");
    expect(summary()!.querySelector("[data-curio-summary-data-type]")).toHaveTextContent("CSV");
    expect(facts()).toEqual(["trips.csv", "File"]);
  });

  test("a loader says the format its dataset has in the catalog, and none that is a guess", () => {
    const code = 'return curio_load_data("data.x.parks")';
    const type = () => summary()!.querySelector("[data-curio-summary-data-type]")?.textContent ?? null;
    mockDatasets.set("data.x.parks", { id: "data.x.parks", title: "Chicago parks", format: "geojson" });
    const { unmount } = draw({ code });
    zoom(0.3);
    expect([type(), facts()]).toEqual(["GeoJSON", ["Chicago parks", "Data Catalog"]]);
    unmount();
    // Not on this machine, nor in the Data Catalog: the server lists it as a table.
    mockDatasets.set("data.x.parks", { id: "data.x.parks", title: "data.x.parks@1", format: "csv", formatGuessed: true });
    draw({ code });
    expect([type(), facts()]).toEqual([null, ["data.x.parks@1", "Data Catalog"]]);
    mockDatasets.clear();
  });

  test("a type its manifest names no icon for has no badge, and nor has a node that loads nothing", () => {
    const { unmount } = draw({ code: 'return pd.read_parquet("a.parquet")' });
    expect(document.querySelector("[data-curio-data-type]")).toBeNull();
    unmount();
    draw({ nodeType: HEAT, code: 'return pd.read_csv("a.csv")' });
    expect(document.querySelector("[data-curio-data-type]")).toBeNull();
  });

  test.each([
    ["says what it does, where its manifest does, in the place of its settings and of what it gives", TRIPS, undefined,
      ["Trips that start or end in each place"], []],
    ["says its settings and what it gives, where its manifest does not", ICON_ONLY, undefined, [], ["Reach: 30", "Gives a table"]],
    ["says the text Node settings gave it, over its manifest's", TRIPS, { summary: "Trips by taxi" }, ["Trips by taxi"], []],
    ["says its settings again, once Node settings emptied its text", TRIPS, { summary: "" }, [], ["Reach: 30", "Gives a table"]],
  ])("a node %s", (_what, nodeType, packageTemplateConfig, does, facts) => {
    const widgets = [{ name: "reach", type: "number", label: "Reach", default: 30 }];
    draw({ nodeType, widgets, packageTemplateConfig }, { output: { code: "success", content: "", outputType: "dataframe" } as any });
    zoom(0.3);
    const words = (kind: string) => Array.from(summary()!.querySelectorAll(`[data-curio-summary-${kind}]`), (el) => el.textContent);
    expect([words("does"), words("fact")]).toEqual([does, facts]);
    expect(words("status")).toHaveLength(1);
  });

  test("a note says its heading and its text, on its color, with nothing to press", () => {
    draw({ nodeType: NOTE, title: "Why noon", code: "- the sun is **high**" }, { disablePlay: true });
    zoom(0.3);
    expect(summary()!.querySelector("[data-curio-summary-name]")).toHaveTextContent("Why noon");
    expect(summary()!.querySelector("li")).toHaveTextContent("the sun is high");
    expect(summary()!.style.backgroundColor).not.toBe("");
    expect(summary()!.querySelector("button, .curio-node-play, svg")).toBeNull();
  });

  test("its one button runs it, and a press elsewhere on it is the node's", () => {
    draw();
    zoom(0.3);
    expect(within(summary()!).queryAllByRole("button")).toEqual([]);
    const plays = summary()!.querySelectorAll("svg.fa-circle-play");
    expect(plays).toHaveLength(1);
    fireEvent.click(plays[0]);
    expect(mockFlow.playNodesUpTo.mock.calls).toEqual([["n1", { fresh: false }]]);
    press(summary()!.querySelector("[data-curio-summary-name]")!);
    expect(heard.onClick).toHaveBeenCalled();
    expect(mockFlow.updateDataNode).not.toHaveBeenCalled();
  });

  test("a right-click opens its menu, Run this node first", () => {
    draw();
    zoom(0.3);
    fireEvent.contextMenu(summary()!, { clientX: 20, clientY: 20 });
    expect(rows()[0]).toBe("Run this node");
  });

  test("Rename opens the name's field in the summary alone, where it stays when the canvas is zoomed in", async () => {
    draw({ title: "Parks" });
    zoom(0.3);
    fireEvent.contextMenu(summary()!, { clientX: 20, clientY: 20 });
    await act(async () => choose("Rename"));
    expect(screen.getAllByRole("textbox", { name: "Node title" })).toHaveLength(1);
    expect(summary()).toContainElement(field());
    zoom(0.8);
    expect(summary()).toContainElement(field());
    await userEvent.keyboard("Trees{Enter}");
    expect(mockFlow.updateDataNode.mock.calls).toEqual([["n1", expect.objectContaining({ title: "Trees" })]]);
    expect(summary()).toBeNull();
  });

  test("a node somebody is at work in stays whole until they leave it, looking at another window included", async () => {
    draw();
    act(() => inNode().focus());
    zoom(0.3);
    expect(card()).toHaveAttribute("data-curio-held");
    expect(summary()).toBeNull();
    // Another window takes the focus from this one: the field keeps it here.
    await act(async () => {
      fireEvent.focusOut(inNode(), { relatedTarget: null });
      await new Promise((resolve) => setTimeout(resolve));
    });
    expect(document.activeElement).toBe(inNode());
    expect(card()).toHaveAttribute("data-curio-held");
    await act(async () => {
      inNode().blur();
      await new Promise((resolve) => setTimeout(resolve));
    });
    expect(card()).not.toHaveAttribute("data-curio-held");
    expect(summary()).not.toBeNull();
  });

  test("it is whole in the very render the level changes in, or its editor would lose the focus for a frame", () => {
    draw();
    act(() => inNode().focus());
    // Summaries drawn since, whatever each render was for.
    const drawn: string[] = [];
    const watch = new MutationObserver(() => {});
    watch.observe(document.body, { childList: true, subtree: true });
    zoom(0.3);
    for (const { addedNodes } of watch.takeRecords()) {
      addedNodes.forEach((node) => {
        if (node instanceof Element && node.matches("[data-curio-node-summary]")) drawn.push(node.textContent ?? "");
      });
    }
    watch.disconnect();
    expect(drawn).toEqual([]);
    expect(card()).toHaveAttribute("data-curio-held");
  });

  test("a press in it on what takes no focus, such as Play, leaves it whole; one outside does not", async () => {
    draw();
    const wrapper = document.querySelector<HTMLElement>(".react-flow__node")!;
    wrapper.tabIndex = 0;
    act(() => inNode().focus());
    zoom(0.3);
    const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve)));
    const play = header().querySelector("svg.fa-circle-play")!;
    // The browser gives the focus to the nearest element that takes it.
    fireEvent.pointerDown(play);
    act(() => wrapper.focus());
    await settle();
    expect(card()).toHaveAttribute("data-curio-held");
    fireEvent.click(play);
    expect(mockFlow.playNodesUpTo).toHaveBeenCalledTimes(1);
    fireEvent.pointerDown(document.body);
    await settle();
    expect(card()).not.toHaveAttribute("data-curio-held");
    expect(summary()).not.toBeNull();
  });

  test("a press in its own summary does not make it whole", async () => {
    draw({ title: "Parks" });
    zoom(0.3);
    fireEvent.contextMenu(summary()!, { clientX: 20, clientY: 20 });
    await act(async () => choose("Rename"));
    expect(field()).toHaveFocus();
    expect(card()).not.toHaveAttribute("data-curio-held");
  });

  test("a chart, a map or images keep their output in sight, and have a summary while another pane shows", () => {
    draw({}, { drawsPicture: true, output: { code: "success", content: "" } });
    zoom(0.3);
    showPane("grammar");
    expect(card()).not.toHaveAttribute("data-curio-picture");
    expect(summary()).not.toBeNull();
    showPane("output");
    expect(card()).toHaveAttribute("data-curio-picture");
    expect(summary()).toBeNull();
  });

  // A node to the right of this one, at *x* and *y*; this one's card ends at 525, and starts at 1000.
  const beside = (x: number, y: number, more = {}) => ({
    id: "n3", position: { x, y }, width: 525, height: 350, data: {}, ...more,
  });
  const CHART = { data: { nodeType: HEAT } };

  describe("a note", () => {
    const note = () => document.querySelector<HTMLElement>("[data-curio-node-summary]")!;
    const drawNote = () => {
      draw({ nodeType: NOTE, title: "1. A park", code: "The sun of one day." }, { disablePlay: true });
      zoom(0.3);
    };

    test.each([[0.45, "10"], [0.16, "3"]])("at %d has as many whole lines as its card holds, and keeps to it", (at, lines) => {
      canvas = { around: [], zoom: at };
      drawNote();
      expect(note().style.getPropertyValue("--curio-note-lines")).toBe(lines);
      expect(note()).not.toHaveAttribute("data-curio-caption-of");
    });

    test.each([
      ["nothing beside it", [], [], 100000],
      ["a node beside it", [beside(700, 1000)], [], 684],
      ["a chart lower down, whose name can stand beside it", [beside(700, 1400, CHART)], [], 684],
      ["a node lower down, which no name stands over", [beside(700, 1400)], [], 100000],
      ["the header of a scenario, too small to be drawn", [], [{ x: 900, y: 1100, width: 195, height: 20 }], 100000],
    ])("too small for its text, with %s, its heading goes on over the free canvas", (_what, around, headers, wide) => {
      canvas = { around, headers, zoom: 0.1 };
      drawNote();
      expect(note().style.getPropertyValue("--curio-note-lines")).toBe("1");
      expect(note()).toHaveAttribute("data-curio-caption-of", "n1");
      expect(note().style.getPropertyValue("--curio-caption-wide")).toBe(`${wide}px`);
      expect(note().querySelector("[data-curio-summary-name]")).toHaveTextContent("1. A park");
    });
  });

  describe("the name of a chart, a map or images", () => {
    const caption = () => document.querySelector<HTMLElement>("[data-curio-caption-of]");
    const name = () => caption()!.querySelector("[data-curio-summary-name]")!;
    const drawPicture = (over = {}) => {
      const drawn = draw(
        { title: "Shade by hour", nodeType: HEAT },
        { drawsPicture: true, output: { code: "success", content: "" }, ...over },
      );
      showPane("output");
      zoom(0.3);
      return drawn;
    };

    test("says what it is and how its last run went, and is part of its card, which hears its presses", () => {
      mockFlow.nodeExecStatus = { n1: "stale" };
      drawPicture();
      expect(card()).toContainElement(caption());
      expect(name()).toHaveTextContent("Shade by hour");
      expect(caption()!.querySelector("[data-curio-summary-type]")).toHaveTextContent("Heat · Maps");
      expect(caption()!.querySelector("[data-curio-node-mark]")).toHaveAttribute("data-curio-node-mark", "stale");
      expect(caption()!.querySelector("button, .curio-node-play")).toBeNull();
      press(name());
      expect(heard.onClick).toHaveBeenCalledTimes(1);
      zoom(0.8);
      expect(caption()).toBeNull();
    });

    // A node over it, *gap* px of the canvas above its card.
    const above = (gap: number, more = {}) => ({
      id: "n2", position: { x: 100, y: 650 - gap }, width: 525, height: 350, data: {}, ...more,
    });
    test.each([
      ["nothing stands over it", 0.3, [], "over"],
      ["a node far enough over it", 0.3, [above(100)], "over"],
      ["a node close over it", 0.16, [above(80)], "line"],
      ["a gap that the empty strip of its card adds to", 0.117, [above(60)], "line"],
      ["a node that overlaps it, and a strip as high as a line", 0.3, [above(-40)], "line"],
      ["no room for a line", 0.1, [above(6)], null],
      ["a node close over it but beside", 0.1, [above(6, { position: { x: 525, y: 644 } })], "over"],
      ["one that is hidden", 0.1, [above(6, { hidden: true })], "over"],
      ["one under it", 0.1, [above(-900)], "over"],
    ])("with %s, it stands where it has room", (_what, at, around, place) => {
      canvas = { around, zoom: at };
      drawPicture();
      if (place === null) {
        expect(caption()).not.toBeVisible();
        return;
      }
      expect(caption()).toHaveClass(place);
      expect(name()).toHaveTextContent("Shade by hour");
      // On a line there is room for its mark and its name.
      expect(caption()!.querySelectorAll("[data-curio-node-mark]")).toHaveLength(1);
      expect(caption()!.querySelectorAll("[data-curio-summary-icon], [data-curio-summary-type]")).toHaveLength(place === "over" ? 2 : 0);
    });

    test.each([
      ["nothing beside it", 0.3, [], 100000],
      ["a node beside it", 0.3, [beside(700, 1000)], 684],
      ["two beside it", 0.3, [beside(1500, 1000, { id: "n4" }), beside(700, 1000)], 684],
      ["one that touches its card", 0.3, [beside(530, 1000)], 525],
      ["one lower down, whose own name can stand as high", 0.3, [beside(700, 1080)], 684],
      ["one well under it", 0.3, [beside(700, 1400)], 100000],
      ["one well over it", 0.3, [beside(700, 400)], 100000],
      ["one that is hidden", 0.3, [beside(700, 1000, { hidden: true })], 100000],
      ["one beside its line", 0.16, [above(80), beside(700, 1000)], 684],
      ["one over what its line takes", 0.16, [above(80), beside(700, 500)], 100000],
    ])("with %s, a long name goes on over the free canvas, up to the next node", (_what, at, around, wide) => {
      canvas = { around, zoom: at };
      drawPicture();
      expect(caption()!.style.getPropertyValue("--curio-caption-wide")).toBe(`${wide}px`);
    });

    test.each([
      ["alone on the canvas", [], 525],
      ["with one to its right, wherever it stands", [beside(900, 5000)], 1425],
      ["with one to its left", [beside(-900, 1000)], 525],
      ["with one that is hidden", [beside(900, 1000, { hidden: true })], 525],
    ])("a node %s knows where the right-most one ends, past which no name goes far", (_what, around, edge) => {
      canvas = { around, zoom: 0.3 };
      drawPicture();
      expect(caption()!.style.getPropertyValue("--curio-caption-edge")).toBe(`${edge}px`);
      expect(caption()!.style.getPropertyValue("--curio-caption-card")).toBe("525px");
    });

    // A scenario's header, over the frame around the card, or elsewhere.
    const headerAt = (x = -18, y = 954) => ({ x, y, width: 195, height: 20 });
    test.each([
      ["its scenario's header over its corner", 0.3, [headerAt()], [], "over", 50, 100000],
      ["that header, and too little room over it", 0.3, [headerAt()], [above(120)], "line", 50, 100000],
      ["that header, too small to be drawn", 0.2, [headerAt()], [], "over", 0, 100000],
      ["the header of a frame that starts to its left", 0.3, [headerAt(-900)], [], "over", 0, 100000],
      ["a header well over it", 0.3, [headerAt(-18, 700)], [], "over", 0, 100000],
      ["the next scenario's header to its right", 0.3, [headerAt(), headerAt(900, 900)], [], "over", 50, 884],
    ])("with %s, its name stands clear of it", (_what, at, headers, around, place, lift, wide) => {
      canvas = { around, headers, zoom: at };
      drawPicture();
      expect(caption()).toHaveClass(place);
      expect(caption()!.style.getPropertyValue("--curio-caption-lift")).toBe(`${lift}px`);
      expect(caption()!.style.getPropertyValue("--curio-caption-wide")).toBe(`${wide}px`);
    });

    test("a card with no width for words, next to another, keeps its icon alone", () => {
      canvas = { around: [beside(530, 1000)], zoom: 0.08 };
      drawPicture();
      expect(caption()!.querySelector("[data-curio-summary-icon]")).not.toBeNull();
      expect(name()).toBeNull();
    });

    test.each([
      ["never drew", { code: "", content: "" }, "Not run yet"],
      ["failed to draw", { code: "error", content: "boom" }, "Error"],
    ])("one that %s has a summary, which says so", (_what, output, word) => {
      drawPicture({ output });
      expect(caption()).toBeNull();
      expect(summary()!.querySelector("[data-curio-summary-status]")).toHaveTextContent(word);
    });

    test.each([["over it", 0.3, []], ["nowhere to stand", 0.1, [above(6)]]])(
      "a right-click opens the node's menu, whose Rename opens the field there, with room %s", async (_where, at, around) => {
        canvas = { around, zoom: at };
        drawPicture();
        fireEvent.contextMenu(card(), { clientX: 20, clientY: 20 });
        expect(rows()[0]).toBe("Run this node");
        await act(async () => choose("Rename"));
        expect(caption()).toContainElement(field());
        expect(field()).toBeVisible();
        expect(field()).toHaveFocus();
        await userEvent.keyboard("Shadow{Enter}");
        expect(mockFlow.updateDataNode.mock.calls).toEqual([["n1", expect.objectContaining({ title: "Shadow" })]]);
      },
    );
  });

  test("a node whose output is no picture has a summary, whatever pane shows", () => {
    draw();
    showPane("output");
    zoom(0.3);
    expect(summary()).not.toBeNull();
  });

  test("a folded node's icon says how its last run went, at one size on screen", () => {
    draw({ minimized: true }, { output: { code: "error", content: "boom" } });
    zoom(0.3);
    expect(chip()!.querySelector("[data-curio-node-mark]")).toHaveAttribute("data-curio-node-mark", "error");
    act(() => level.drawnAt(0.3));
    expect(chip()!.querySelector("[data-curio-node-icon]")!.parentElement!.style.getPropertyValue("--curio-zoom")).toBe("0.3");
  });

  test("a folded node keeps its chip, and an icon-only one too", () => {
    const { unmount } = draw({ minimized: true });
    zoom(0.3);
    expect(summary()).toBeNull();
    expect(chip()).not.toBeNull();
    unmount();
    draw({ nodeType: ICON_ONLY }, { noContent: true, nodeWidth: 50, nodeHeight: 180 });
    expect(summary()).toBeNull();
  });
});
