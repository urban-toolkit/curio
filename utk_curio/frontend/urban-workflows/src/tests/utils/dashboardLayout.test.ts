/**
 * The two decisions the dashboard page makes before it renders anything.
 *
 * `prepareDashboardNodes` turns a loaded dataflow into tiles. Three properties
 * matter and none of them are visible from the page itself:
 *
 *  - the canvas coordinates survive, because `TrillGenerator` saves
 *    `data.workflowPosition` in preference to `position`, so a save made from
 *    the dashboard must not write tile positions over the authored layout;
 *  - an unpinned node stays MOUNTED. React Flow's own `hidden` unmounts the
 *    component, and an unpinned Data Pool is exactly what re-derives a
 *    tile's data from the restored outputs, so unmounting it empties the tile it
 *    was feeding;
 *  - it is pure and idempotent, because a load can run it more than once.
 *
 * `dashboardSourceNodeIds` decides whose outputs the page holds, and
 * `pinnedSourceNodeIds` whose get saved to the Data Catalog, which is the whole
 * reason a dashboard can draw without a run. Getting either wrong is quiet in
 * both directions: too narrow and the tile is empty, too wide and the page and
 * the user's catalog fill with data nothing reads. They differ in the inputs of
 * a code node pinned for its controls, which
 * `backend/tests/test_projects/test_dashboard_payload.py` tests by the same
 * cases, `utils/dashboardSources.cases.json`.
 */
import fs from "fs";
import path from "path";

import {
  DASHBOARD_TILE_DEFAULT_HEIGHT,
  DASHBOARD_TILE_DEFAULT_WIDTH,
  DASHBOARD_TILE_DRAG_HANDLE,
  dashboardSourceNodeIds,
  pinnedSourceNodeIds,
  prepareDashboardNodes,
} from "../../utils/dashboardLayout";
import { NodeType } from "../../constants";
import { VEGA_LITE_TEMPLATE, clearVegaLiteTemplate, registerVegaLiteTemplate } from "../_support/vegaLiteTemplate";

function node(id: string, nodeType: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    type: "__curioUniversalNode",
    position: { x: 10, y: 20 },
    data: { nodeId: id, nodeType, ...extra },
  } as any;
}

function edge(source: string, target: string, targetHandle?: string) {
  return { id: `${source}-${target}`, source, target, ...(targetHandle ? { targetHandle } : {}) } as any;
}

const RENDER_SPEC = JSON.stringify({ map: { layerRefs: [] } });
const COMPUTE_SPEC = JSON.stringify({ compute: [{ shader: "x" }] });
const DATA_SPEC = JSON.stringify({ data: [{ type: "osm" }] });

describe("the automatic layout leaves room for the tiles it places", () => {
  // A tile is drawn at `dashboardWidth`, or at the dashboard's own default when
  // nobody has resized it. The layout used to advance columns by a single fixed
  // pitch that was narrower than either, so two pinned tiles in adjacent columns
  // were laid down on top of each other and the owner had to drag them apart
  // before the dashboard could be read at all.
  test("two columns are at least a tile apart", () => {
    const nodes = [
      node("src", NodeType.PYTHON_COMPUTATION, { dashboardPinned: true }),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];
    const edges = [edge("src", "chart")];

    const prepared = prepareDashboardNodes(nodes, edges, { src: true, chart: true });
    const src = prepared.nodes.find((n) => n.id === "src")!;
    const chart = prepared.nodes.find((n) => n.id === "chart")!;

    expect(Math.abs(chart.position.x - src.position.x)).toBeGreaterThanOrEqual(
      DASHBOARD_TILE_DEFAULT_WIDTH,
    );
  });

  test("a column is as wide as its widest tile, not as the default", () => {
    const wide = 1400;
    const nodes = [
      node("src", NodeType.PYTHON_COMPUTATION, { dashboardPinned: true, dashboardWidth: wide }),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];
    const edges = [edge("src", "chart")];

    const prepared = prepareDashboardNodes(nodes, edges, { src: true, chart: true });
    const src = prepared.nodes.find((n) => n.id === "src")!;
    const chart = prepared.nodes.find((n) => n.id === "chart")!;

    expect(chart.position.x - src.position.x).toBeGreaterThanOrEqual(wide);
  });

  test("tiles stacked in one column clear each other vertically", () => {
    const nodes = [
      node("a", NodeType.VIS_VEGA, { dashboardPinned: true }),
      node("b", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const prepared = prepareDashboardNodes(nodes, [], { a: true, b: true });
    const ys = prepared.nodes
      .filter((n) => n.id === "a" || n.id === "b")
      .map((n) => n.position.y)
      .sort((x, y) => x - y);

    expect(ys[1] - ys[0]).toBeGreaterThanOrEqual(DASHBOARD_TILE_DEFAULT_HEIGHT);
  });

  test("a saved tile position still wins over the automatic one", () => {
    const nodes = [
      node("a", NodeType.VIS_VEGA, { dashboardPinned: true, dashboardX: 400, dashboardY: 120 }),
    ];

    const prepared = prepareDashboardNodes(nodes, [], { a: true });

    expect(prepared.nodes[0].position).toEqual({ x: 400, y: 120 });
  });
});

describe("prepareDashboardNodes", () => {
  test("it stamps the canvas position, so a save cannot overwrite it", () => {
    const nodes = [node("a", NodeType.VIS_VEGA, { dashboardPinned: true })];

    const prepared = prepareDashboardNodes(nodes, [], { a: true });

    expect(prepared.nodes[0].data.workflowPosition).toEqual({ x: 10, y: 20 });
  });

  test("a position already stamped is left alone", () => {
    const nodes = [node("a", NodeType.VIS_VEGA, {
      dashboardPinned: true,
      workflowPosition: { x: 1, y: 2 },
    })];

    const prepared = prepareDashboardNodes(nodes, [], { a: true });

    expect(prepared.nodes[0].data.workflowPosition).toEqual({ x: 1, y: 2 });
  });

  test("a pinned tile takes its saved slot and can be dragged by its title", () => {
    const nodes = [node("a", NodeType.VIS_VEGA, {
      dashboardPinned: true, dashboardX: 400, dashboardY: 120,
    })];

    const [tile] = prepareDashboardNodes(nodes, [], { a: true }).nodes;

    expect(tile.position).toEqual({ x: 400, y: 120 });
    expect(tile.style).toBeUndefined();
    expect(tile.dragHandle).toBe(DASHBOARD_TILE_DRAG_HANDLE);
  });

  test("a tile leaves the page's lock in charge of whether it moves", () => {
    // React Flow prefers a node's own flag over the canvas-wide one, so a tile
    // marked draggable would be movable while the layout is locked - which is
    // the state every viewer of a shared dashboard is in.
    const nodes = [node("a", NodeType.VIS_VEGA, { dashboardPinned: true })];

    const [tile] = prepareDashboardNodes(nodes, [], { a: true }).nodes as any[];

    expect(tile.draggable).toBeUndefined();
    expect(tile.selectable).toBeUndefined();
  });

  test("a pinned tile with no saved slot is laid out automatically", () => {
    const nodes = [
      node("a", NodeType.PYTHON_COMPUTATION, { dashboardPinned: true }),
      node("b", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];
    nodes[1].position = { x: 10, y: 400 };

    const prepared = prepareDashboardNodes(nodes, [edge("a", "b")], { a: true, b: true });

    const positions = prepared.nodes.map((n: any) => n.position);
    expect(positions).not.toContainEqual({ x: 10, y: 400 });
    // Laid out left to right along the graph, so a chain reads as a chain.
    const byId = new Map(prepared.nodes.map((n: any) => [n.id, n.position]));
    expect((byId.get("b") as any).x).toBeGreaterThan((byId.get("a") as any).x);
  });

  test("an unpinned node is hidden with display:none, never unmounted", () => {
    const nodes = [
      node("pool", NodeType.DATA_POOL),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const prepared = prepareDashboardNodes(nodes, [edge("pool", "chart")], { chart: true });

    const pool = prepared.nodes.find((n: any) => n.id === "pool") as any;
    // `hidden: true` would take the component out of the tree with it, and the
    // pool is what hands the chart its rows.
    expect(pool.hidden).toBeUndefined();
    expect(pool.style.display).toBe("none");
    expect(pool.draggable).toBe(false);
    expect(pool.selectable).toBe(false);
    // Its canvas position is untouched: hidden, not moved.
    expect(pool.position).toEqual({ x: 10, y: 20 });
  });

  test("every edge is hidden", () => {
    const prepared = prepareDashboardNodes(
      [node("a", NodeType.PYTHON_COMPUTATION), node("b", NodeType.VIS_VEGA, { dashboardPinned: true })],
      [edge("a", "b")],
      { b: true },
    );

    expect(prepared.edges.every((e: any) => e.hidden)).toBe(true);
  });

  test("with nothing pinned, nothing is shown", () => {
    const nodes = [node("a", NodeType.VIS_VEGA), node("b", NodeType.DATA_POOL)];

    const prepared = prepareDashboardNodes(nodes, [], {});

    expect(prepared.nodes.every((n: any) => n.style.display === "none")).toBe(true);
  });

  test("it does not mutate what it is given", () => {
    const nodes = [node("a", NodeType.VIS_VEGA, { dashboardPinned: true })];
    const edges = [edge("a", "a")];
    const snapshot = JSON.parse(JSON.stringify({ nodes, edges }));

    prepareDashboardNodes(nodes, edges, { a: true });

    expect(JSON.parse(JSON.stringify({ nodes, edges }))).toEqual(snapshot);
  });

  test("running it twice changes nothing more", () => {
    const nodes = [
      node("a", NodeType.PYTHON_COMPUTATION),
      node("b", NodeType.VIS_VEGA, { dashboardPinned: true, dashboardX: 5, dashboardY: 6 }),
    ];
    const edges = [edge("a", "b")];

    const once = prepareDashboardNodes(nodes, edges, { b: true });
    const twice = prepareDashboardNodes(once.nodes, once.edges, { b: true });

    expect(twice.nodes.map((n: any) => n.position)).toEqual(once.nodes.map((n: any) => n.position));
    expect(twice.nodes.map((n: any) => n.data.workflowPosition))
      .toEqual(once.nodes.map((n: any) => n.data.workflowPosition));
  });
});

interface SourcesCase {
  name: string;
  nodes: { id: string; type: string; dashboardPinned?: boolean; metadata?: { widgets?: unknown[] } }[];
  edges: { source: string; target: string; targetHandle: string }[];
  page: string[];
  saved: string[];
}

const SOURCES: SourcesCase[] = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../utils/dashboardSources.cases.json"), "utf8"),
).cases;

describe("what the page holds for its tiles, and what a pin saves", () => {
  test.each(SOURCES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const nodes = c.nodes.map(({ id, type, dashboardPinned, metadata }) =>
      node(id, type, { dashboardPinned, widgets: metadata?.widgets }));
    const edges = c.edges.map(({ source, target, targetHandle }) => edge(source, target, targetHandle));

    expect([...dashboardSourceNodeIds(nodes, edges)].sort()).toEqual([...c.page].sort());
    expect([...pinnedSourceNodeIds(nodes, edges)].sort()).toEqual([...c.saved].sort());
  });

  test("a brush linked to a code node's controls brings the page nothing of the chart it is drawn on", () => {
    const nodes = [
      node("lots", NodeType.PYTHON_COMPUTATION),
      node("chart", NodeType.VIS_VEGA),
      node("pick", NodeType.PYTHON_COMPUTATION, {
        dashboardPinned: true, widgets: [{ name: "zone", type: "choice", default: "All", options: { choicesFrom: "input_0" } }],
      }),
    ];
    const linked = { ...edge("chart", "pick", "in/out"), sourceHandle: "in/out", type: "Interaction" };

    expect([...dashboardSourceNodeIds(nodes, [edge("lots", "chart", "in"), linked])]).toEqual([]);
  });
});

describe("dashboardSourceNodeIds", () => {
  test("the producer behind a pinned chart", () => {
    const nodes = [
      node("py", NodeType.PYTHON_COMPUTATION),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    expect([...dashboardSourceNodeIds(nodes, [edge("py", "chart")])]).toEqual(["py"]);
  });

  test("a Data Pool is walked through, not saved", () => {
    // The pool re-derives its table from its input on every load, so saving its
    // passthrough would duplicate the producer's dataset under another name.
    const nodes = [
      node("py", NodeType.PYTHON_COMPUTATION),
      node("pool", NodeType.DATA_POOL),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [edge("py", "pool"), edge("pool", "chart")]);

    expect([...sources]).toEqual(["py"]);
  });

  test("both inputs of a Data Pool fed through two circles, two pass-throughs up", () => {
    const nodes = [
      node("x", NodeType.DATA_LOADING),
      node("y", NodeType.DATA_LOADING),
      node("fan", NodeType.DATA_POOL),
      node("pool", NodeType.DATA_POOL),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [
      edge("x", "fan", "in"), edge("y", "fan", "in_1"), edge("fan", "pool"), edge("pool", "chart"),
    ]);

    expect([...sources].sort()).toEqual(["x", "y"]);
  });

  test("the walk stops at the first producer, not the top of the chain", () => {
    // `b` is what the chart reads; `a` is already consumed and saving it would
    // record a dataset nothing on the dashboard asks for.
    const nodes = [
      node("a", NodeType.PYTHON_COMPUTATION),
      node("b", NodeType.PYTHON_COMPUTATION),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [edge("a", "b"), edge("b", "chart")]);

    expect([...sources]).toEqual(["b"]);
  });

  test("an Autark map tile reads its compute node, which is a source", () => {
    const nodes = [
      node("load", NodeType.AUTK_GRAMMAR, { code: DATA_SPEC }),
      node("compute", NodeType.AUTK_GRAMMAR, { code: COMPUTE_SPEC }),
      node("pool", NodeType.DATA_POOL),
      node("map", NodeType.AUTK_GRAMMAR, { code: RENDER_SPEC, dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [
      edge("load", "compute"), edge("compute", "pool"), edge("pool", "map"),
    ]);

    // Not `load`: the compute node's layers are what the map draws, and its
    // dataset is what a reload restores.
    expect([...sources]).toEqual(["compute"]);
  });

  test("an Autark node that draws and also runs a pass or loads data is a source, as a compute node is", () => {
    // It hands on what it computes and loads, which is what a reload restores.
    const drawsAndComputes = JSON.stringify({
      compute: [{ dataRef: "input_0", outputTableName: "sky", shader: "x" }],
      map: { layerRefs: [{ dataRef: "sky" }] },
    });
    const drawsAndLoads = JSON.stringify({ data: [{ type: "osm" }], map: { layerRefs: [{ dataRef: "table_osm_roads" }] } });
    const nodes = [
      node("load", NodeType.AUTK_GRAMMAR, { code: DATA_SPEC }),
      node("sky", NodeType.AUTK_GRAMMAR, { code: drawsAndComputes }),
      node("walk", NodeType.AUTK_GRAMMAR, { code: drawsAndLoads }),
      node("map", NodeType.AUTK_GRAMMAR, { code: RENDER_SPEC, dashboardPinned: true }),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [edge("load", "sky"), edge("sky", "map"), edge("walk", "chart")]);

    expect([...sources].sort()).toEqual(["sky", "walk"]);
  });

  test("an Autark node that draws is walked through like any other view", () => {
    const nodes = [
      node("load", NodeType.AUTK_GRAMMAR, { code: DATA_SPEC }),
      node("map1", NodeType.AUTK_GRAMMAR, { code: RENDER_SPEC }),
      node("map2", NodeType.AUTK_GRAMMAR, { code: RENDER_SPEC, dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [edge("load", "map1"), edge("map1", "map2")]);

    expect([...sources]).toEqual(["load"]);
  });

  test("an Autark node that draws is walked through with a chip standing on its own in its document", () => {
    // A layer in its box's color through a chip written bare: no JSON until the
    // chip is resolved, and still a map, which passes its input through.
    const chipRender = '{"map": {"layerRefs": [{"dataRef": "[!! input_0 !!]", "color": [!! scenario input_0 !!]}]}}';
    const nodes = [
      node("load", NodeType.AUTK_GRAMMAR, { code: DATA_SPEC }),
      node("map1", NodeType.AUTK_GRAMMAR, { code: chipRender }),
      node("map2", NodeType.AUTK_GRAMMAR, { code: chipRender, dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [edge("load", "map1"), edge("map1", "map2")]);

    expect([...sources]).toEqual(["load"]);
  });

  test("a map nobody has written is walked through, as the one Curio starts it with is", () => {
    // Its editor shows a map chosen from its input, which is not its document
    // until someone edits it: the save holds none.
    const nodes = [
      node("py", NodeType.PYTHON_COMPUTATION),
      node("map1", NodeType.AUTK_GRAMMAR, { code: "", defaultCode: "" }),
      node("map2", NodeType.AUTK_GRAMMAR, { code: "{}" }),
      node("map3", NodeType.AUTK_GRAMMAR),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [
      edge("py", "map1"), edge("map1", "map2"), edge("map2", "map3"), edge("map3", "chart"),
    ]);

    expect([...sources]).toEqual(["py"]);
  });

  test("a node whose editor has not taken its document yet is what that document makes it", () => {
    // The editor mounts on `{}` and takes the saved document a moment later (#711).
    const nodes = [
      node("load", NodeType.AUTK_GRAMMAR, { code: "{}", defaultCode: DATA_SPEC }),
      node("compute", NodeType.AUTK_GRAMMAR, { code: "{}", defaultCode: COMPUTE_SPEC }),
      node("map1", NodeType.AUTK_GRAMMAR, { code: "{}", defaultCode: RENDER_SPEC }),
      node("map2", NodeType.AUTK_GRAMMAR, { code: "{}", defaultCode: RENDER_SPEC, dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [
      edge("load", "compute"), edge("compute", "map1"), edge("map1", "map2"),
    ]);

    expect([...sources]).toEqual(["compute"]);
  });

  test("a versioned node type is recognised", () => {
    // Palette-dragged nodes carry `@1`; comparing the raw string silently
    // matches nothing (#169).
    const nodes = [
      node("py", "curio.builtin/python-computation@1"),
      node("pool", "curio.builtin/data-pool@1"),
      node("chart", "curio.builtin/vis-vega@1", { dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [edge("py", "pool"), edge("pool", "chart")]);

    expect([...sources]).toEqual(["py"]);
  });

  test("a pinned node's own output is not in the set", () => {
    // What a tile draws comes from its input. A node rendering its own run
    // output (a code node's stdout) has nothing a dataset could restore.
    const nodes = [node("py", NodeType.PYTHON_COMPUTATION, { dashboardPinned: true })];

    expect([...dashboardSourceNodeIds(nodes, [])]).toEqual([]);
  });

  test("nothing pinned means nothing to save", () => {
    const nodes = [node("py", NodeType.PYTHON_COMPUTATION), node("chart", NodeType.VIS_VEGA)];

    expect(dashboardSourceNodeIds(nodes, [edge("py", "chart")]).size).toBe(0);
  });

  test("a cycle terminates", () => {
    const nodes = [
      node("pool1", NodeType.DATA_POOL),
      node("pool2", NodeType.DATA_POOL),
      node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
    ];

    const sources = dashboardSourceNodeIds(nodes, [
      edge("pool1", "pool2"), edge("pool2", "pool1"), edge("pool2", "chart"),
    ]);

    expect([...sources]).toEqual([]);
  });

  test("an edge to a node that is not in the graph is ignored", () => {
    const nodes = [node("chart", NodeType.VIS_VEGA, { dashboardPinned: true })];

    expect(dashboardSourceNodeIds(nodes, [edge("ghost", "chart")]).size).toBe(0);
  });

  describe("a package chart that draws with Vega-Lite", () => {
    // The Vega-Lite package's charts draw with the Vega-Lite node's behavior, which
    // hands the chart's input on: a tile after one reads what is above it.
    beforeEach(() => registerVegaLiteTemplate());
    afterEach(() => clearVegaLiteTemplate());

    test("is walked through as the Vega-Lite node is, versioned or not", () => {
      for (const type of [VEGA_LITE_TEMPLATE, "curio.vega-lite/donuts"]) {
        const nodes = [
          node("py", NodeType.PYTHON_COMPUTATION),
          node("donuts", type),
          node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
        ];

        const sources = dashboardSourceNodeIds(nodes, [edge("py", "donuts"), edge("donuts", "chart")]);

        expect([...sources]).toEqual(["py"]);
      }
    });

    test("a package node that draws with no grammar is a producer", () => {
      const nodes = [
        node("py", NodeType.PYTHON_COMPUTATION),
        node("heatmap", "acme.tools/heatmap@1"),
        node("chart", NodeType.VIS_VEGA, { dashboardPinned: true }),
      ];

      const sources = dashboardSourceNodeIds(nodes, [edge("py", "heatmap"), edge("heatmap", "chart")]);

      expect([...sources]).toEqual(["heatmap"]);
    });
  });
});
