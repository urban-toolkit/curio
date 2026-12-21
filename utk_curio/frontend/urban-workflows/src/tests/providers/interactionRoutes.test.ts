/**
 * Where an interaction edge carries a selection (providers/flow/interactionRoutes):
 * each edge carries selections both ways, so it is two routes, each out of the
 * node at one end and into the node at the other. The handle at each end says
 * how much: a node's own handle (`in/out`) sends every view's selects and
 * delivers to the whole node; a view's (`in/out@<id>`) sends that view's
 * selection alone and delivers to that view alone. A selection goes on along
 * a chain of nodes that pass it on and are no Data Pools (`chainedDeliveries`).
 * The module is loaded in each test, so a checkout without it fails each test
 * on its own.
 */
import { NodeType, VisInteractionType } from "../../constants";

type Route = { from: string; fromView: string | null; to: string; toView: string | null };

const routes = () =>
  require("../../providers/flow/interactionRoutes") as {
    routesOfEdge: (edge: unknown) => [Route, Route];
    interactionRoutes: (edges: readonly unknown[]) => Map<string, Route>;
    routeKey: (route: Route) => string;
    deliveriesOver: (sender: string, details: unknown, over: readonly Route[]) => any[];
    sameDelivery: (a: unknown, b: unknown) => boolean;
    chainedDeliveries: (
      sender: string, details: unknown, over: Iterable<Route>,
      isPool: (node: string) => boolean, passesOn: (node: string) => boolean,
    ) => Map<string, any[]>;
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
 * Issue #1329, case 4: what a node receives over a route goes on over its own
 * routes, into nodes that are no pools, still the selection of the node it
 * was made in. Each node gets each delivery once, and the node that selected
 * never gets its own. A node that passes nothing on, as a Simple View, which
 * shows no selection it receives, takes what reaches it and sends it no
 * further.
 */
describe("a selection goes on along a chain of nodes", () => {
  /** The routes of the interaction edges *edges*. */
  const linked = (...edges: unknown[]) => [...routes().interactionRoutes(edges).values()];
  const noPool = () => false;
  const allPassOn = () => true;
  /** Every node passes a selection on but S. */
  const allButSPassOn = (node: string) => node !== "S";
  /** The chart A's click, delivered to a whole node. */
  const FROM_A = { nodeId: "A", details: PICK, priority: 1 };

  test("over A to B to C, C gets A's selection, as A's", () => {
    const given = routes().chainedDeliveries("A", PICK, linked(
      edge("ab", "A", null, "B", null),
      edge("bc", "B", null, "C", null),
    ), noPool, allPassOn);

    expect([...given]).toEqual([["B", [FROM_A]], ["C", [FROM_A]]]);
  });

  test("around a cycle A to B to C to A, B and C get it once each, and A never", () => {
    const given = routes().chainedDeliveries("A", PICK, linked(
      edge("ab", "A", null, "B", null),
      edge("bc", "B", null, "C", null),
      edge("ca", "C", null, "A", null),
    ), noPool, allPassOn);

    expect([...given]).toEqual([["B", [FROM_A]], ["C", [FROM_A]]]);
  });

  test("a pool is never passed through: in A to pool to C, C gets nothing, and in A to B to pool, the pool gets nothing", () => {
    const isPool = (node: string) => node === "pool";

    expect([...routes().chainedDeliveries("A", PICK, linked(
      edge("in", "A", null, "pool", null),
      edge("out", "pool", null, "C", null),
    ), isPool, allPassOn)]).toEqual([["pool", [FROM_A]]]);
    expect([...routes().chainedDeliveries("A", PICK, linked(
      edge("ab", "A", null, "B", null),
      edge("in", "B", null, "pool", null),
    ), isPool, allPassOn)]).toEqual([["B", [FROM_A]]]);
    // A pool sends nothing, to a view or to another pool.
    expect(routes().chainedDeliveries("pool", PICK, linked(
      edge("out", "pool", null, "C", null),
      edge("pools", "pool", null, "other", null),
    ), (node) => node === "pool" || node === "other", allPassOn).size).toBe(0);
  });

  test("a node that passes nothing on takes the selection, and it goes no further: in A to S to C, S gets A's selection, and C nothing", () => {
    const given = routes().chainedDeliveries("A", PICK, linked(
      edge("as", "A", null, "S", null),
      edge("sc", "S", null, "C", null),
    ), noPool, allButSPassOn);

    expect([...given]).toEqual([["S", [FROM_A]]]);
  });

  test("further along a chain too: in A to B to S to C, B and S get it, and C does not", () => {
    const given = routes().chainedDeliveries("A", PICK, linked(
      edge("ab", "A", null, "B", null),
      edge("bs", "B", null, "S", null),
      edge("sc", "S", null, "C", null),
    ), noPool, allButSPassOn);

    expect([...given]).toEqual([["B", [FROM_A]], ["S", [FROM_A]]]);
  });

  test("guard: a node that passes nothing on sends its own selection over each of its routes, and on from the nodes it reaches", () => {
    const FROM_S = { ...FROM_A, nodeId: "S" };
    const given = routes().chainedDeliveries("S", PICK, linked(
      edge("sm", "S", null, "M", null),
      edge("sw", "S", null, "W", null),
      edge("mx", "M", null, "X", null),
    ), noPool, allButSPassOn);

    expect([...given]).toEqual([["M", [FROM_S]], ["W", [FROM_S]], ["X", [FROM_S]]]);
  });

  // M's own handle links it to Y too, so the edge back from Y would reach
  // all of M: the selection never goes straight back over the edge it came by.
  test("into view u of a node of several views, it goes on out of u's handle and the node's own, not out of view v's", () => {
    const given = routes().chainedDeliveries("A", PICK, linked(
      edge("in", "A", null, "M", "u"),
      edge("u", "M", "u", "X", null),
      edge("own", "M", null, "Y", null),
      edge("v", "M", "v", "Z", null),
    ), noPool, allPassOn);

    expect([...given]).toEqual([
      ["M", [{ ...FROM_A, toView: "u" }]],
      ["X", [FROM_A]],
      ["Y", [FROM_A]],
    ]);
  });

  test("into the whole node, it goes on out of every handle", () => {
    const given = routes().chainedDeliveries("A", PICK, linked(
      edge("in", "A", null, "M", null),
      edge("u", "M", "u", "X", null),
      edge("own", "M", null, "Y", null),
      edge("v", "M", "v", "Z", null),
    ), noPool, allPassOn);

    expect([...given]).toEqual([["M", [FROM_A]], ["X", [FROM_A]], ["Y", [FROM_A]], ["Z", [FROM_A]]]);
  });

  test("it goes on with the selects and the view its first route gave, each delivery naming the view its own route reaches", () => {
    const city = { "autk_selection@city": { ...VIEWS["autk_selection@city"], priority: 1 } };
    const heights = { "autk_selection@heights": VIEWS["autk_selection@heights"] };
    const given = routes().chainedDeliveries("views", VIEWS, linked(
      edge("city", "views", "city", "chart", null),
      edge("heights", "views", "heights", "chart", null),
      edge("on", "chart", null, "M", "parks"),
    ), noPool, allPassOn);

    expect([...given]).toEqual([
      ["chart", [
        { nodeId: "views", details: city, priority: 1, fromView: "city" },
        { nodeId: "views", details: heights, priority: 1, fromView: "heights" },
      ]],
      ["M", [
        { nodeId: "views", details: city, priority: 1, fromView: "city", toView: "parks" },
        { nodeId: "views", details: heights, priority: 1, fromView: "heights", toView: "parks" },
      ]],
    ]);
  });
});
