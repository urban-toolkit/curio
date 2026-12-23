/**
 * The node a canvas renders when nothing provides its type (#233).
 *
 * Reported as "Street-level computer vision nodes remain stuck on 'Loading
 * node…'", with a second symptom that turned out to be the same defect:
 * "connections involving these nodes also fail to render". Both are covered
 * here, because the placeholder is the cause of each - it said the wrong thing,
 * and it rendered no handles for React Flow to attach edges to.
 *
 * In the notebook view the placeholder is a cell like any other: the page's
 * cell width, and its dots on its right edge where every cell has them, so its
 * connections run in the bar.
 *
 * A type its installed package no longer has, such as a saved Compare
 * Scenarios or Merge Flow node of Builtin, is a third case (#1048): there is
 * nothing to install, so the card says the package no longer has it, then what
 * the package's manifest says to use instead (its `removed`).
 */
import fs from "fs";
import path from "path";
import React from "react";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { faCircle } from "@fortawesome/free-solid-svg-icons";

const mockOpenDrawer = jest.fn();
jest.mock("../../providers/packages/NodeCatalogDrawerProvider", () => ({
  useNodeCatalogDrawer: () => ({
    openNodeCatalogDrawer: mockOpenDrawer,
    closeNodeCatalogDrawer: jest.fn(),
    isNodeCatalogDrawerOpen: false,
  }),
}));

let mockEdges: any[] = [];
let mockNodes: any[] = [];
jest.mock("reactflow", () => ({
  __esModule: true,
  useEdges: () => mockEdges,
  useNodes: () => mockNodes,
  Position: { Left: "left", Right: "right", Top: "top", Bottom: "bottom" },
  // Render a stand-in carrying the same data attributes the real Handle puts
  // in the DOM, which is all React Flow measures ports from, with the side and
  // the place it is given.
  Handle: ({ id, type, position, style, "data-tooltip": tooltip, children }: any) => (
    <div
      className="react-flow__handle"
      data-handleid={id}
      data-handletype={type}
      data-position={position}
      data-top={style?.top === undefined ? "" : String(style.top)}
      data-bottom={style?.bottom === undefined ? "" : String(style.bottom)}
      data-tooltip={tooltip}
    >
      {children}
    </div>
  ),
}));

import {
  UnresolvedNode,
  packageDisplayName,
  packageIdFromNodeType,
} from "../../components/UnresolvedNode";
import { NotebookViewContext } from "../../providers/flow/notebookViewContext";
import { clearPackageNodes, registerNode } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";
import { notebookCellMinHeight, notebookHandlePlaces } from "../../utils/notebookLayout";

// Example 10's Image Segmentation: DDRNet23-Slim's model package's node.
const SEGMENTATION = "model.curio.ddrnet23-slim/image-segmentation";
// A Merge Flow node, as a dataflow saved before Merge Flow left Builtin names it.
const MERGE_FLOW = "curio.builtin/merge-flow";
// A Parameter node, as a dataflow saved before the Parameter node left Builtin names it.
const PARAMETER = "curio.builtin/parameter@1";

/** A node of *packageId* at *major*, as the registry holds each installed package's. */
function packageNode(id: string, packageId: string, major: number): NodeDescriptor {
  return {
    id,
    category: "data",
    label: id,
    icon: faCircle,
    inputPorts: [],
    outputPorts: [],
    editor: "code",
    inPalette: true,
    description: "",
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    adapter: {
      handles: [],
      editor: { code: true, grammar: false, widgets: false },
      container: {},
      useNodeBehavior: () => ({}),
    },
    source: "package",
    package: { packageId, major, version: `${major}.0.0` },
  };
}

// Builtin is installed everywhere, so the registry always holds its nodes.
beforeAll(() => {
  registerNode(packageNode("curio.builtin/data-loading@1", "curio.builtin", 1));
});

beforeEach(() => {
  mockEdges = [];
  mockNodes = [];
  mockOpenDrawer.mockClear();
});

// Builtin's nodes stay, as they do in the app; every other package's go.
afterEach(() => clearPackageNodes());

const handleIds = (container: HTMLElement, type: "source" | "target") =>
  Array.from(container.querySelectorAll(`[data-handletype="${type}"]`)).map((el) =>
    el.getAttribute("data-handleid"),
  );

describe("packageIdFromNodeType", () => {
  it("reads the package coordinate out of a canonical type", () => {
    // No lockfile needed: the package id is right there in the node type,
    // which is what lets the card name it even when nothing resolved.
    expect(packageIdFromNodeType(SEGMENTATION)).toBe("model.curio.ddrnet23-slim");
    expect(packageIdFromNodeType("curio.builtin/vis-vega@1")).toBe("curio.builtin");
  });

  it("returns null for anything it cannot read", () => {
    // A legacy plain-string type has no package to offer, so the card must not
    // invent one.
    expect(packageIdFromNodeType("DATA_LOADING")).toBeNull();
    expect(packageIdFromNodeType("nopackage/thing")).toBeNull();
    expect(packageIdFromNodeType(undefined)).toBeNull();
  });
});

describe("packageDisplayName", () => {
  it("turns a package id into something readable", () => {
    expect(packageDisplayName("model.curio.ddrnet23-slim")).toBe("Ddrnet23 Slim");
    expect(packageDisplayName("ai.utk.uhvi")).toBe("Uhvi");
    expect(packageDisplayName("test.ui-node")).toBe("Ui Node");
  });
});

describe("UnresolvedNode", () => {
  it("keeps saying 'Loading' while the registry might still deliver", () => {
    // The wait is correct here: a node from a saved dataflow routinely mounts
    // before its package's descriptor has registered.
    render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady={false} />,
    );
    expect(screen.getByText("Loading node…")).toBeInTheDocument();
    expect(screen.queryByTestId("unresolved-node")).toBeNull();
  });

  it("says the package is missing once the registry has settled", () => {
    // This is the bug: after the registry settles the wait is over, and
    // "Loading node…" becomes a permanent lie with no way to see past it.
    render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady />,
    );
    expect(screen.queryByText("Loading node…")).toBeNull();
    expect(screen.getByText("Missing node package")).toBeInTheDocument();
    expect(screen.getByText("Ddrnet23 Slim")).toBeInTheDocument();
  });

  it("says so when the type names no package to blame (#349)", () => {
    // This used to keep saying "Loading node…" for ever. The registry has
    // settled and a legacy plain-string type names no package, so waiting can
    // never resolve it - the same dead end #233 fixed for installable
    // packages, on a node-type shape that fix did not recognise.
    render(<UnresolvedNode nodeId="n1" nodeType="DATA_LOADING" registryReady />);
    expect(screen.queryByText("Loading node…")).toBeNull();
    expect(screen.getByText("Unrecognized node type")).toBeInTheDocument();
    expect(screen.getByText("DATA_LOADING")).toBeInTheDocument();
  });

  it("offers no install button for a type nothing can provide", () => {
    // Amber + Install means "one click fixes this". Here the type itself is
    // the problem, so an install button would send the user looking for a
    // package that does not exist.
    render(<UnresolvedNode nodeId="n1" nodeType="DATA_LOADING" registryReady />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText("Missing node package")).toBeNull();
  });

  it.each([
    ["an empty type", ""],
    ["a type with no package prefix", "python-computation"],
    ["a prefix that is not a dotted package id", "curio/thing"],
    ["a leading slash", "/thing"],
  ])("is terminal for %s", (_label, nodeType) => {
    // Every way packageIdFromNodeType returns null, since they are all equally
    // unresolvable once the registry is ready.
    render(<UnresolvedNode nodeId="n1" nodeType={nodeType} registryReady />);
    expect(screen.queryByText("Loading node…")).toBeNull();
    expect(screen.getByText("Unrecognized node type")).toBeInTheDocument();
  });

  it("keeps waiting on an unknown type while the registry is still loading", () => {
    // The state the old guard conflated with the one above: not ready yet, so
    // the registry may still deliver. Waiting is right here.
    render(<UnresolvedNode nodeId="n1" nodeType="DATA_LOADING" registryReady={false} />);
    expect(screen.getByText("Loading node…")).toBeInTheDocument();
    expect(screen.queryByText("Unrecognized node type")).toBeNull();
  });

  it("renders handles on the unrecognized-type card too", () => {
    // React Flow reads port bounds from `.react-flow__handle` children; a card
    // without them drops every incident edge with error008. Every branch of
    // this component has to carry them - that is the #233 half people forget.
    mockEdges = [
      { id: "e1", source: "up", target: "n1", targetHandle: "in" },
      { id: "e2", source: "n1", target: "join", sourceHandle: "out" },
    ];
    const { container } = render(
      <UnresolvedNode nodeId="n1" nodeType="DATA_LOADING" registryReady />,
    );
    expect(handleIds(container, "target")).toEqual(["in"]);
    expect(handleIds(container, "source")).toEqual(["out"]);
  });

  it("opens the catalog drawer on the package it needs", () => {
    // Install stays the user's click - a package can pull large dependencies,
    // so this hands them the decision rather than making it.
    render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady />,
    );
    return userEvent.click(screen.getByRole("button")).then(() => {
      expect(mockOpenDrawer).toHaveBeenCalledWith({
        search: "model.curio.ddrnet23-slim",
      });
    });
  });

  it("renders a handle for every port its edges reference", () => {
    // The missing-connections half of #233. React Flow reads port bounds from
    // `.react-flow__handle` children; with none, EdgeRenderer logs error008
    // and returns null for the edge. The edges were in state all along.
    mockEdges = [
      { id: "e1", source: "up", target: "n1", targetHandle: "in" },
      { id: "e2", source: "n1", target: "join", sourceHandle: "out" },
      { id: "e3", source: "n1", target: "sj", sourceHandle: "out_points" },
    ];
    const { container } = render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady />,
    );
    expect(handleIds(container, "target")).toEqual(["in"]);
    expect(handleIds(container, "source").sort()).toEqual(["out", "out_points"]);
  });

  it("renders handles while still loading, too", () => {
    // Otherwise every edge would vanish for the duration of the load and pop
    // back, which is its own kind of wrong.
    mockEdges = [{ id: "e1", source: "up", target: "n1", targetHandle: "in" }];
    const { container } = render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady={false} />,
    );
    expect(container.querySelectorAll(".react-flow__handle").length).toBeGreaterThan(0);
  });

  it("offers a default port pair when nothing is connected", () => {
    const { container } = render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady />,
    );
    expect(handleIds(container, "target")).toEqual(["in"]);
    expect(handleIds(container, "source")).toEqual(["out"]);
  });

  it("falls back to the default handle id when an edge carries none", () => {
    // `loadTrill` writes edges whose handle ids can be absent; the reader
    // infers them elsewhere, so the placeholder must not drop the edge.
    mockEdges = [{ id: "e1", source: "up", target: "n1" }];
    const { container } = render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady />,
    );
    expect(handleIds(container, "target")).toEqual(["in"]);
  });

  it("keeps its inputs on its left edge and its outputs on its right on the canvas", () => {
    mockEdges = [
      { id: "e1", source: "up", target: "n1", targetHandle: "in" },
      { id: "e2", source: "n1", target: "join", sourceHandle: "out" },
    ];
    const { container } = render(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady />,
    );
    expect(container.querySelector('[data-handleid="in"]')).toHaveAttribute("data-position", "left");
    expect(container.querySelector('[data-handleid="out"]')).toHaveAttribute("data-position", "right");
    expect((container.firstElementChild as HTMLElement).style.width).toBe("");
  });
});

describe("UnresolvedNode for a type its installed package no longer has (#1048)", () => {
  it("says the package no longer has it, and offers no install", () => {
    // The report: a saved Compare Scenarios node opened as "Missing node
    // package ... Install Builtin…", though Builtin is installed. The button
    // searched the Node Catalog for a package with nothing to install.
    render(<UnresolvedNode nodeId="n1" nodeType={MERGE_FLOW} registryReady />);
    const card = screen.getByTestId("removed-node-type");
    expect(card).toHaveTextContent("Removed node type");
    expect(card).toHaveTextContent(
      `This dataflow asks for ${MERGE_FLOW}, which Builtin no longer has. ` +
        "It may come from an older version of Builtin.",
    );
    expect(card).toHaveAttribute("data-tooltip", `No installed package provides ${MERGE_FLOW}`);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText("Missing node package")).toBeNull();
    expect(screen.queryByTestId("unresolved-node")).toBeNull();
  });

  it("gives a saved Parameter node, which Builtin no longer has, the same card", () => {
    render(<UnresolvedNode nodeId="n1" nodeType={PARAMETER} registryReady />);
    const card = screen.getByTestId("removed-node-type");
    expect(card).toHaveTextContent("Removed node type");
    expect(card).toHaveTextContent(`This dataflow asks for ${PARAMETER}, which Builtin no longer has.`);
    expect(card).toHaveAttribute("data-tooltip", `No installed package provides ${PARAMETER}`);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([
    "curio.media/mosaic-rasters@1",
    "curio.media/mosaic-rasters",
  ])("ends with what the package's manifest says to use instead: a saved %s, by Media's own", (nodeType) => {
    const manifest = path.resolve(__dirname, "../../../../../../packages/curio.media@1/manifest.json");
    const { removed } = JSON.parse(fs.readFileSync(manifest, "utf8"));
    const kept = packageNode("curio.media/video-frames@1", "curio.media", 1);
    registerNode({ ...kept, package: { ...kept.package!, removed } });

    render(<UnresolvedNode nodeId="n1" nodeType={nodeType} registryReady />);
    const card = screen.getByTestId("removed-node-type");
    const [{ message }] = removed;
    expect(card).toHaveTextContent(`This dataflow asks for ${nodeType}, which Media no longer has.`);
    expect(screen.getByText(message)).toBe(card.lastElementChild);
    expect(card).toHaveAttribute("data-tooltip", `No installed package provides ${nodeType}. ${message}`);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says so for a versioned type whose major the account has", () => {
    registerNode(packageNode("zz.test.dropped/kept@1", "zz.test.dropped", 1));
    render(<UnresolvedNode nodeId="n1" nodeType="zz.test.dropped/gone@1" registryReady />);
    expect(screen.getByTestId("removed-node-type")).toHaveTextContent(
      "This dataflow asks for zz.test.dropped/gone@1, which Dropped no longer has.",
    );
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("keeps the install for a major the account does not have", () => {
    // An exact versioned type gets no fallback to another major, so with only
    // @1 installed the @2 package really is missing.
    registerNode(packageNode("zz.test.dropped/kept@1", "zz.test.dropped", 1));
    render(<UnresolvedNode nodeId="n1" nodeType="zz.test.dropped/kept@2" registryReady />);
    expect(screen.getByTestId("unresolved-node")).toHaveTextContent("Missing node package");
    expect(screen.getByRole("button")).toHaveTextContent("Install Dropped…");
    expect(screen.queryByTestId("removed-node-type")).toBeNull();
  });

  it("keeps the install for a package the account does not have", () => {
    render(<UnresolvedNode nodeId="n1" nodeType="curio.nowhere/thing" registryReady />);
    expect(screen.getByTestId("unresolved-node")).toHaveTextContent("Missing node package");
    expect(screen.getByRole("button")).toHaveTextContent("Install Nowhere…");
    expect(screen.queryByTestId("removed-node-type")).toBeNull();
  });

  it("keeps saying 'Loading' while the registry might still deliver", () => {
    render(<UnresolvedNode nodeId="n1" nodeType={MERGE_FLOW} registryReady={false} />);
    expect(screen.getByText("Loading node…")).toBeInTheDocument();
    expect(screen.queryByTestId("removed-node-type")).toBeNull();
  });

  it("follows the registry: the package's nodes arriving turn the card", () => {
    // A package installed while the dataflow is open: its nodes register
    // after the card first drew, and the card must not keep offering it.
    render(<UnresolvedNode nodeId="n1" nodeType="zz.test.late/gone@1" registryReady />);
    expect(screen.getByTestId("unresolved-node")).toBeInTheDocument();
    act(() => registerNode(packageNode("zz.test.late/kept@1", "zz.test.late", 1)));
    expect(screen.getByTestId("removed-node-type")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("renders handles too, so its edges still draw", () => {
    mockEdges = [
      { id: "e1", source: "up", target: "n1", targetHandle: "in" },
      { id: "e2", source: "n1", target: "join", sourceHandle: "out_points" },
    ];
    const { container } = render(
      <UnresolvedNode nodeId="n1" nodeType={MERGE_FLOW} registryReady />,
    );
    expect(handleIds(container, "target")).toEqual(["in"]);
    expect(handleIds(container, "source").sort()).toEqual(["out", "out_points"]);
  });
});

/** The page's cell width the view hands its cells. */
const CELL_WIDTH = 1065;

function renderInNotebook(ui: React.ReactElement) {
  return render(
    <NotebookViewContext.Provider value={{ on: true, laneX: new Map(), cellWidth: CELL_WIDTH, reveal: () => true }}>
      {ui}
    </NotebookViewContext.Provider>,
  );
}

describe("UnresolvedNode in the notebook view", () => {
  // Fed by a package node, feeding another node: one input dot, one output dot.
  const handles = [
    { id: "in", type: "target" as const },
    { id: "out", type: "source" as const },
  ];

  beforeEach(() => {
    mockEdges = [
      { id: "e1", source: "load", target: "n1", targetHandle: "in" },
      { id: "e2", source: "n1", target: "join", sourceHandle: "out" },
    ];
    // A package node's own label: how resolveNodeDisplayLabel names a node
    // without consulting the registry (a numeric type id).
    mockNodes = [{ id: "load", data: { nodeId: "load", nodeType: "1024", title: "Load roads" } }];
  });

  it.each([
    ["missing its package", SEGMENTATION, true],
    ["of an unrecognized type", "DATA_LOADING", true],
    ["of a type its package no longer has", MERGE_FLOW, true],
    ["still loading", SEGMENTATION, false],
  ])("is a cell like any other when %s: the page's width, its dots on its right edge where every cell's are", (
    _label, nodeType, registryReady,
  ) => {
    const { container } = renderInNotebook(
      <UnresolvedNode nodeId="n1" nodeType={nodeType as string} registryReady={registryReady as boolean} />,
    );
    const places = notebookHandlePlaces(handles);
    for (const { id } of handles) {
      const dot = container.querySelector(`[data-handleid="${id}"]`);
      const place = places.get(id) as { top: number | string; bottom?: number };
      expect(dot).toHaveAttribute("data-position", "right");
      expect(dot).toHaveAttribute("data-top", String(place.top));
      expect(dot).toHaveAttribute("data-bottom", place.bottom === undefined ? "" : String(place.bottom));
    }
    const card = container.firstElementChild as HTMLElement;
    expect(card.style.width).toBe(`${CELL_WIDTH}px`);
    expect(card.style.minHeight).toBe(`${notebookCellMinHeight(handles)}px`);
  });

  it("numbers its input dot and names what feeds it, as every cell's dots do", () => {
    const { container } = renderInNotebook(
      <UnresolvedNode nodeId="n1" nodeType={SEGMENTATION} registryReady />,
    );
    expect(container.querySelector('[data-handleid="in"]')).toHaveTextContent("0");
    expect(container.querySelector('[data-handleid="in"]')).toHaveAttribute("data-tooltip", "input_0 · Load roads");
    expect(container.querySelector('[data-handleid="out"]')).toHaveAttribute("data-tooltip", "output");
  });
});
