/**
 * Where an interaction edge carries a selection (providers/flow/interactionRoutes):
 * each edge carries selections both ways, so it is two routes, each out of the
 * node at one end and into the node at the other. The handle at each end says
 * how much: a node's own handle (`in/out`) sends every view's selects and
 * delivers to the whole node; a view's (`in/out@<id>`) sends that view's
 * selection alone and delivers to that view alone. From the nodes it reaches
 * over an edge, a selection goes on along a chain of views. The module is
 * loaded in each test, so a checkout without it fails each test on its own.
 */
import { NodeType, VisInteractionType } from "../../constants";
import { AGENT_CHANGE } from "../../utils/references/agentSelections";
import { DRAWN_AGAIN } from "../../utils/references/selectionTags";

type Route = { from: string; fromView: string | null; to: string; toView: string | null };

const routes = () =>
  require("../../providers/flow/interactionRoutes") as {
    routesOfEdge: (edge: unknown) => [Route, Route];
    interactionRoutes: (edges: readonly unknown[]) => Map<string, Route>;
    routeKey: (route: Route) => string;
    deliveriesOver: (sender: string, details: unknown, over: readonly Route[]) => any[];
    deliveriesAlong: (
      sender: string, details: unknown, over: readonly Route[],
      isView: (node: string) => boolean, passesOn: (node: string) => boolean,
    ) => Map<string, any[]>;
    sameDelivery: (a: unknown, b: unknown) => boolean;
    isToldAgain: (details: unknown, before: unknown) => boolean;
    carryPick: (deliveries: readonly any[], details: unknown) => boolean;
  };

/** An interaction edge as a saved dataflow holds it, a node's own handle at an end with no view. */
const edge = (id: string, source: string, sourceView: string | null, target: string, targetView: string | null) => ({
  id,
  source,
  target,
  sourceHandle: sourceView === null ? "in/out" : `in/out@${sourceView}`,
  targetHandle: targetView === null ? "in/out" : `in/out@${targetView}`,
  type: "Interaction",
});

const autk = (data: number[], priority: number, layerRef = "input_0") => ({
  type: VisInteractionType.POINT, data, priority, source: NodeType.AUTK_GRAMMAR, layerRef,
});

/** What a node of a map `city` and a plot `heights` sends after a brush on the plot, a pick on the map before it. */
const VIEWS = { "autk_selection@city": autk([2], 0), "autk_selection@heights": autk([0, 1], 1) };
/** A Vega-Lite chart's click. */
const PICK = { pick: { type: VisInteractionType.POINT, data: [1], priority: 1, source: NodeType.VIS_VEGA } };

describe("an interaction edge is two routes", () => {
  test("between two nodes' own handles, each way, of no view", () => {
    expect(routes().routesOfEdge(edge("e", "a", null, "b", null))).toEqual([
      { from: "a", fromView: null, to: "b", toView: null },
      { from: "b", fromView: null, to: "a", toView: null },
    ]);
  });

  test("a view's handle at one end: out of that view one way, into it the other", () => {
    expect(routes().routesOfEdge(edge("e", "views", "heights", "chart", null))).toEqual([
      { from: "views", fromView: "heights", to: "chart", toView: null },
      { from: "chart", fromView: null, to: "views", toView: "heights" },
    ]);
  });

  test("the routes of a dataflow's edges: each once, and none of a data edge", () => {
    const found = routes().interactionRoutes([
      edge("own", "a", null, "b", null),
      edge("again", "a", null, "b", null),
      edge("view", "a", "city", "b", null),
      { id: "data", source: "a", target: "b", sourceHandle: "out", targetHandle: "in" },
    ]);
    expect([...found.values()]).toEqual([
      { from: "a", fromView: null, to: "b", toView: null },
      { from: "b", fromView: null, to: "a", toView: null },
      { from: "a", fromView: "city", to: "b", toView: null },
      { from: "b", fromView: null, to: "a", toView: "city" },
    ]);
    expect([...found.keys()]).toEqual([...found.values()].map(routes().routeKey));
  });
});

describe("what a route delivers", () => {
  const route = (fromView: string | null, toView: string | null): Route => ({ from: "views", fromView, to: "chart", toView });

  test("out of a node's own handle into another's: every select as it was sent, as before", () => {
    expect(routes().deliveriesOver("views", VIEWS, [route(null, null)])).toEqual([
      { nodeId: "views", details: VIEWS, priority: 1 },
    ]);
    expect(routes().deliveriesOver("chart", PICK, [{ from: "chart", fromView: null, to: "views", toView: null }])).toEqual([
      { nodeId: "chart", details: PICK, priority: 1 },
    ]);
  });

  test("out of a view: that view's select alone, at priority 1 though another view's is newer", () => {
    expect(routes().deliveriesOver("views", VIEWS, [route("city", null)])).toEqual([
      { nodeId: "views", details: { "autk_selection@city": { ...VIEWS["autk_selection@city"], priority: 1 } }, priority: 1, fromView: "city" },
    ]);
  });

  test("into a view: to that view alone, which the delivery names", () => {
    expect(routes().deliveriesOver("chart", PICK, [{ from: "chart", fromView: null, to: "views", toView: "heights" }])).toEqual([
      { nodeId: "chart", details: PICK, priority: 1, toView: "heights" },
    ]);
  });

  test("nothing out of a view that holds no select of its own, nor out of a view of a node that has none", () => {
    expect(routes().deliveriesOver("views", VIEWS, [route("parks", null)])).toEqual([]);
    expect(routes().deliveriesOver("chart", PICK, [{ from: "chart", fromView: "heights", to: "views", toView: null }])).toEqual([]);
  });

  test("out of any view of a node of one view: its one select", () => {
    const one = { autk_selection: autk([1], 1) };
    expect(routes().deliveriesOver("views", one, [route("city", null)])).toEqual([
      { nodeId: "views", details: one, priority: 1, fromView: "city" },
    ]);
  });

  test("two routes that deliver the same selects to the same view deliver them once; to two views, twice", () => {
    const heights = { "autk_selection@heights": autk([0, 1], 1) };
    expect(routes().deliveriesOver("views", heights, [route(null, null), route("heights", null)])).toEqual([
      { nodeId: "views", details: heights, priority: 1 },
    ]);
    expect(routes().deliveriesOver("chart", PICK, [
      { from: "chart", fromView: null, to: "views", toView: "city" },
      { from: "chart", fromView: null, to: "views", toView: "heights" },
    ])).toEqual([
      { nodeId: "chart", details: PICK, priority: 1, toView: "city" },
      { nodeId: "chart", details: PICK, priority: 1, toView: "heights" },
    ]);
  });

  test("a delivery is the same as another from the same node, of the same selects, to the same view", () => {
    const one = { nodeId: "views", details: VIEWS, priority: 1 };
    expect(routes().sameDelivery(one, { ...one, details: JSON.parse(JSON.stringify(VIEWS)) })).toBe(true);
    expect(routes().sameDelivery(one, { ...one, fromView: "city" })).toBe(true);
    expect(routes().sameDelivery(one, { ...one, toView: "city" })).toBe(false);
    expect(routes().sameDelivery(one, { ...one, nodeId: "other" })).toBe(false);
    expect(routes().sameDelivery(one, { ...one, details: PICK })).toBe(false);
  });
});

/**
 * Issue #1329, case 4: from the nodes an edge of the sender's brings its
 * selection to, the selection goes on over those nodes' own edges, from view
 * to view, still the sender's. `deliveriesAlong` gives what the views further
 * along get, never what the nodes linked straight to the sender get
 * (`deliveriesOver`).
 */
describe("a selection goes on along a chain of views", () => {
  /** An end of an edge: a node's own handle, `M`, or a view's, `M@city`. */
  const end = (name: string): [string, string | null] => {
    const [node, view = null] = name.split("@");
    return [node, view];
  };
  /**
   * What the selection *details* of *sender* gives the views further along the
   * interaction edges *links*, by view. The nodes named in *pools* are no
   * views, and those in *last* pass nothing on.
   */
  const along = (sender: string, details: unknown, links: string[][], pools: string[] = [], last: string[] = pools) => [
    ...routes().deliveriesAlong(
      sender,
      details,
      [...routes().interactionRoutes(links.map(([a, b]) => edge(`${a} ${b}`, ...end(a), ...end(b)))).values()],
      (node) => !pools.includes(node),
      (node) => !last.includes(node),
    ),
  ];
  /** The chart A's click, delivered to a whole node. */
  const FROM_A = { nodeId: "A", details: PICK, priority: 1 };

  test("with A, B and C in a row, C gets A's selection, as A's, and neither A nor B, linked straight to it, gets one along the chain", () => {
    expect(along("A", PICK, [["A", "B"], ["B", "C"]])).toEqual([["C", [FROM_A]]]);
  });

  test("a view that passes nothing on takes the selection, and it goes no further", () => {
    expect(along("A", PICK, [["A", "S"], ["S", "C"]], [], ["S"])).toEqual([]);
    expect(along("A", PICK, [["A", "B"], ["B", "S"], ["S", "C"]], [], ["S"])).toEqual([["S", [FROM_A]]]);
  });

  test("it goes into no node that is no view, and a chain starts at none", () => {
    expect(along("A", PICK, [["A", "B"], ["B", "pool"]], ["pool"])).toEqual([]);
    expect(along("pool", PICK, [["pool", "B"], ["B", "C"]], ["pool"])).toEqual([]);
  });

  test("around a square of four views it ends, and each view gets it once", () => {
    expect(along("A", PICK, [["A", "B"], ["B", "C"], ["C", "D"], ["D", "A"]])).toEqual([["C", [FROM_A]]]);
  });

  test("into one view of a node of several, it goes on out of that view's handle and the node's own, not another view's", () => {
    const out = [["M@city", "X"], ["M", "Y"], ["M@heights", "Z"]];
    expect(along("A", PICK, [["A", "M@city"], ...out])).toEqual([["X", [FROM_A]], ["Y", [FROM_A]]]);
    // Into the whole node, it goes on out of every handle.
    expect(along("A", PICK, [["A", "M"], ...out])).toEqual([["X", [FROM_A]], ["Y", [FROM_A]], ["Z", [FROM_A]]]);
  });

  test("a delivery further along names the view its own edge goes to, and the view the selection came from", () => {
    const from = (view: "city" | "heights", data: number[]) => ({
      nodeId: "views", details: { [`autk_selection@${view}`]: autk(data, 1) }, priority: 1, fromView: view, toView: "parks",
    });
    expect(along("views", VIEWS, [["views@city", "chart"], ["views@heights", "chart"], ["chart", "M@parks"]])).toEqual([
      ["M", [from("city", [2]), from("heights", [0, 1])]],
    ]);
  });

  test("a view whose edge to the sender carries nothing of this selection gets it along the chain", () => {
    const heights = { "autk_selection@heights": autk([0, 1], 1) };
    expect(along("views", heights, [["views@heights", "chart"], ["chart", "other"], ["views@parks", "other"]])).toEqual([
      ["other", [{ nodeId: "views", details: heights, priority: 1, fromView: "heights" }]],
    ]);
  });
});

/**
 * Vega tells a chart's brush again when the chart is resized, gets new rows,
 * or draws only the rows it receives: no new selection of a person's.
 */
describe("whether a report tells a brush again", () => {
  const brush = (data: Record<string, unknown>) => ({
    brush: { type: VisInteractionType.INTERVAL, data, priority: 1, source: NodeType.VIS_VEGA },
  });
  const BRUSH = brush({ height: [10, 30] });

  test("it does for the same interval, and for one whose end moved by the rounding of a scale", () => {
    expect(routes().isToldAgain(brush({ height: [10, 30] }), BRUSH)).toBe(true);
    expect(routes().isToldAgain(brush({ height: [10 - 1e-12, 30 + 1e-12] }), BRUSH)).toBe(true);
  });

  test("it does for the same interval beside the same categories", () => {
    const both = () => brush({ height: [10, 30], use: ["park", "school"] });
    expect(routes().isToldAgain(both(), both())).toBe(true);
  });

  test.each<[string, unknown, unknown]>([
    ["a brush whose end moved", brush({ height: [10, 31] }), BRUSH],
    ["the same ends on another column", brush({ width: [10, 30] }), BRUSH],
    ["the same interval with a second column", brush({ height: [10, 30], width: [0, 5] }), BRUSH],
    ["a cleared brush", brush({}), BRUSH],
    ["a brush cleared again", brush({}), brush({})],
    ["the same point", PICK, PICK],
    ["the first report", BRUSH, undefined],
    // On an axis of categories Vega clears a brush whose scale moves: told again, it is a person's.
    ["the same list of categories alone", brush({ use: ["park", "school"] }), brush({ use: ["park", "school"] })],
  ])("it does not for %s", (_what, details, before) => {
    expect(routes().isToldAgain(details, before)).toBe(false);
  });
});

/** The selection a person just made, which replaces what a view further along a chain holds. */
describe("whether deliveries carry the pick just made", () => {
  const whole = (details: unknown) => [{ nodeId: "A", details, priority: 1 }];

  test("a pick does", () => {
    expect(routes().carryPick(whole(PICK), PICK)).toBe(true);
  });

  test.each([
    ["an empty select", { pick: { ...PICK.pick, data: [] } }],
    ["a pick of an agent's", { pick: { ...PICK.pick, [AGENT_CHANGE]: "change-1" } }],
    ["a pick put back after a run", { pick: { ...PICK.pick, [DRAWN_AGAIN]: true } }],
  ])("%s does not", (_what, details) => {
    expect(routes().carryPick(whole(details), details)).toBe(false);
  });

  // The pick is on the plot `heights`, the one on the map `city` was made before it.
  test("out of one view, a select does only when it is the one just made", () => {
    const outOf = (view: string) => routes().deliveriesOver("views", VIEWS, [{ from: "views", fromView: view, to: "chart", toView: null }]);
    expect(routes().carryPick(outOf("heights"), VIEWS)).toBe(true);
    expect(routes().carryPick(outOf("city"), VIEWS)).toBe(false);
  });
});
