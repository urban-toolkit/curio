/**
 * Where an interaction edge carries a selection (providers/flow/interactionRoutes):
 * each edge carries selections both ways, so it is two routes, each out of the
 * node at one end and into the node at the other. The handle at each end says
 * how much: a node's own handle (`in/out`) sends every view's selects and
 * delivers to the whole node; a view's (`in/out@<id>`) sends that view's
 * selection alone and delivers to that view alone. The module is loaded in each
 * test, so a checkout without it fails each test on its own.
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
    staysNewest: (held: unknown, given: unknown) => boolean;
    received: (held: any[], given: any[], receiver: string) => any[];
    receivedByMap: (held: any[], given: any[], receiver: string) => any[];
    byNewestHeld: (held: readonly any[]) => (a: any, b: any) => number;
    ownRoutes: (edges: readonly unknown[], isPool: (id: string) => boolean, takesItsOwn: (id: string) => boolean) => Map<string, Route>;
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

/**
 * A chart or a Simple View linked straight to another gets its own selection
 * back too, as if one more view told it (#1329). Not one fed by a Data Pool
 * that takes selections: its rows come with the pool's marks.
 */
describe("the views that get their own selection back", () => {
  const link = (source: string, target: string) => edge(`${source}-${target}`, source, null, target, null);
  const feed = (source: string, target: string) => ({ id: `${source}>${target}`, source, target, sourceHandle: "out", targetHandle: "in" });
  const isPool = (id: string) => ["P", "Q"].includes(id);
  /** The ids of the views that do, in a dataflow whose Data Pools are P and Q and whose Autark map is M. */
  const own = (...edges: unknown[]) =>
    [...routes().ownRoutes(edges, isPool, (id) => id !== "M" && !isPool(id)).values()].map(({ from }) => from).sort();

  test("each view of an interaction edge between two views, once, from it whole to it whole", () => {
    const { ownRoutes, routeKey } = routes();
    const found = ownRoutes(
      [edge("a", "A", null, "M", "city"), edge("b", "A", null, "M", "heights"), link("A", "B")], () => false, () => true,
    );
    expect([...found.values()]).toEqual(["A", "M", "B"].map((id) => ({ from: id, fromView: null, to: id, toView: null })));
    expect([...found.keys()]).toEqual([...found.values()].map(routeKey));
  });

  test("not a node that lights its own by itself, one linked to a Data Pool alone, a pool, nor one with no link", () => {
    expect(own(link("A", "M"))).toEqual(["A"]);
    expect(own(feed("S", "P"), feed("P", "C"), link("A", "P"), link("P", "Q"), feed("A", "B"))).toEqual([]);
  });

  test.each([
    ["linked to it", [link("A", "P")], ["B"]],
    ["that another view is linked to", [link("C", "P")], ["B"]],
    ["that another pool is linked to", [link("Q", "P")], ["B"]],
    ["that no interaction edge reaches", [], ["A", "B"]],
  ])("a view fed by a Data Pool %s", (_, links, expected) => {
    expect(own(feed("S", "P"), feed("P", "A"), feed("S", "B"), link("A", "B"), ...links)).toEqual(expected);
  });

  test("a view linked to a Data Pool that does not feed it, and to another view, does", () => {
    expect(own(feed("S", "P"), feed("P", "C"), feed("S", "A"), feed("S", "B"), link("A", "P"), link("A", "B"))).toEqual(["A", "B"]);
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

  test.each([
    ["the view brushed last", ["heights", "city"], ["city", "heights"]],
    ["the view brushed last, its route the last already", ["city", "heights"], ["city", "heights"]],
    ["the whole node, beside a view's older select", [null, "city"], ["city", null]],
  ])("of several deliveries, the one that holds the select made last goes last: %s", (_, over, order) => {
    const given = routes().deliveriesOver("views", VIEWS, over.map((view) => route(view, null)));
    expect(given.map(({ fromView }) => fromView ?? null)).toEqual(order);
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

describe("what a view tells by itself, and the selection a node holds", () => {
  const CLEARED = { pick: { ...PICK.pick, data: [] } };
  const clicked = { nodeId: "chart", details: PICK, priority: 1 };
  const cleared = { nodeId: "chart", details: CLEARED, priority: 1 };
  /** The same as a chart's draw tells it: `byItself`. */
  const drawn = (delivery: object, nodeId = "map") => ({ ...delivery, nodeId, byItself: true });

  test("another view's selection stays the newest, a person's clear too", () => {
    const { staysNewest } = routes();
    expect(staysNewest(clicked, drawn(clicked))).toBe(true);
    expect(staysNewest(clicked, drawn(cleared))).toBe(true);
    expect(staysNewest(cleared, drawn(clicked))).toBe(true);
    // Told by itself as well, and it selects something.
    expect(staysNewest(drawn(clicked, "chart"), drawn(clicked))).toBe(true);
  });

  test("what a person does takes its place, and so does the view's own next report", () => {
    const { staysNewest } = routes();
    expect(staysNewest(clicked, { ...cleared, nodeId: "map" })).toBe(false);
    expect(staysNewest(clicked, drawn(cleared, "chart"))).toBe(false);
  });

  test("nothing held, or another view's draw that selects nothing, gives way", () => {
    const { staysNewest } = routes();
    expect(staysNewest(undefined, drawn(clicked))).toBe(false);
    expect(staysNewest(drawn(cleared, "chart"), drawn(clicked))).toBe(false);
  });

  test("a view holds one view's deliveries: the ones that reach it, or still those it held", () => {
    const { received } = routes();
    const held = [clicked];
    expect(received(held, [drawn(cleared)], "other")).toBe(held);
    const given = [drawn(cleared, "chart")];
    expect(received(held, given, "other")).toBe(given);
    // Of a node's two views over two edges, one brushed and one told again: a person's, so both.
    const both = [drawn(cleared), { ...clicked, nodeId: "map" }];
    expect(received(held, both, "other")).toBe(both);
    expect(received([], [drawn(cleared)], "other")).toEqual([drawn(cleared)]);
  });

  // The view "chart" gets its own back: whose selection it shows, and who tells what.
  test.each([
    ["its own selection takes the place of another view's", "map", clicked, "given"],
    ["another view's selection takes the place of its own", "chart", { ...clicked, nodeId: "map" }, "given"],
    ["its own selection cleared leaves another view's", "map", cleared, "held"],
    ["another view's selection cleared leaves its own", "chart", { ...cleared, nodeId: "map" }, "held"],
    ["its own selection cleared takes its own off", "chart", cleared, "given"],
    ["another view's selection cleared takes that view's off", "map", { ...cleared, nodeId: "map" }, "given"],
    ["another view's selection cleared takes a third view's off, as in a view that gets none of its own", "plot", { ...cleared, nodeId: "map" }, "given"],
  ])("a view that gets its own back: %s", (_, shown, told, expected) => {
    const lists = { held: [{ ...clicked, nodeId: shown }], given: [told] };
    expect(routes().received(lists.held, lists.given, "chart")).toBe(lists[expected as "held" | "given"]);
  });

  test("a view with nothing lit holds none of its own that selects nothing, so its rows keep no mark", () => {
    const nothing: any[] = [];
    expect(routes().received(nothing, [cleared], "chart")).toBe(nothing);
    expect(routes().received(nothing, [drawn(cleared, "chart")], "chart")).toBe(nothing);
  });

  test("a hover that names no row takes no other view's selection off, though the view's click still holds one", () => {
    const hovered = { nodeId: "chart", details: { hover: { ...CLEARED.pick }, pick: { ...PICK.pick, priority: 0 } }, priority: 1 };
    const held = [{ ...clicked, nodeId: "map" }];
    expect(routes().received(held, [hovered], "chart")).toBe(held);
  });

  test("of a node of two views, the one selected in last is judged: its clear leaves the view's own", () => {
    const held = [clicked];
    const both = [drawn(clicked), { ...cleared, nodeId: "map" }];
    expect(routes().received(held, both, "chart")).toBe(held);
  });

  // A chart leaves its zoom to the others (`forOthers`), and tells with it what its pick holds by then.
  const REPICKED = { pick: { ...PICK.pick, data: [2] } };
  test.each([
    ["the pick it shows stays with it", "chart", PICK, null],
    ["the pick it shows goes when it is emptied with it, as by a double click", "chart", CLEARED, CLEARED],
    ["the pick it shows changes with it", "chart", REPICKED, REPICKED],
    ["another view's stays", "map", CLEARED, null],
  ])("a view that zooms: %s", (_, shown, { pick }, expected) => {
    const grid = { type: VisInteractionType.INTERVAL, data: { v: [1, 3] }, priority: 1, source: NodeType.VIS_VEGA, forOthers: true };
    const held = [{ ...clicked, nodeId: shown }];
    const told = { nodeId: "chart", details: { grid, pick: { ...pick, priority: 0 } }, priority: 1 };
    expect(routes().received(held, [told], "chart")).toEqual(expected ? [{ ...told, details: expected }] : held);
  });

  test("of deliveries in one moment, what the views of the selections held told by themselves goes first, the newest's before", () => {
    const by = (nodeId: string) => ({ ...clicked, nodeId });
    const order = routes().byNewestHeld([by("older"), by("newest")]);
    const given = [by("clicked"), drawn(clicked, "unheld"), drawn(clicked, "older"), drawn(cleared, "newest")];
    expect(given.sort(order).map(({ nodeId }) => nodeId)).toEqual(["newest", "older", "clicked", "unheld"]);
    // A person's keeps its place, the newest's own too.
    expect([drawn(clicked, "older"), by("newest")].sort(order).map(({ nodeId }) => nodeId)).toEqual(["older", "newest"]);
  });
});

// A Map Editor node's pick is on one table of the map it edits, and takes the place of what another view selected there alone.
describe("what an Autark node holds beside a Map Editor node's pick", () => {
  const edited = (layer: string, ids: number[], more: object = {}) => ({
    nodeId: "editor", priority: 1, ...more,
    details: { autk_selection: { ...autk([], 1, layer), data: ids.map((id) => ({ id })), source: NodeType.EDIT_FEATURES } },
  });
  const clicked = { nodeId: "chart", details: PICK, priority: 1 };
  const again = { nodeId: "chart", details: { pick: { ...PICK.pick, data: [] } }, priority: 1, byItself: true };
  /** What the map "map" holds once each of *told*, one view's deliveries, reached it in order. */
  const after = (...told: any[]) => told.reduce((held: any[], given: any) => routes().receivedByMap(held, [given], "map"), []);

  test("what a chart selected goes before the pick, with the tables such picks were on since, and stays as they end", () => {
    const [first, next, ended] = [edited("walks", [4]), edited("findings", [9]), edited("findings", [], { byItself: true })];
    expect(after(clicked, first)).toEqual([{ ...clicked, exceptOn: ["walks"] }, first]);
    expect(after(clicked, first, edited("walks", [5]))).toEqual([{ ...clicked, exceptOn: ["walks"] }, edited("walks", [5])]);
    expect(after(clicked, first, next)).toEqual([{ ...clicked, exceptOn: ["walks", "findings"] }, next]);
    expect(after(clicked, first, next, ended)).toEqual([{ ...clicked, exceptOn: ["walks", "findings"] }, ended]);
  });

  test("a click on nothing with a tool is on no table", () => {
    const none = edited("walks", []);
    expect(after(clicked, none)).toEqual([{ ...clicked, exceptOn: [] }, none]);
  });

  test("it is what the chart selects now: what the chart tells by itself as it is drawn again takes the place of what it told", () => {
    const picked = edited("walks", [4]);
    expect(after(clicked, picked, again)).toEqual([{ ...again, exceptOn: ["walks"] }, picked]);
    const back = { ...clicked, byItself: true };
    expect(after(clicked, picked, again, back)).toEqual([{ ...back, exceptOn: ["walks"] }, picked]);
    // Of a view that had selected nothing before the pick, it is held as before: not at all.
    const held = after(clicked, picked);
    expect(routes().receivedByMap(held, [{ ...back, nodeId: "another" }], "map")).toBe(held);
  });

  test("a person's next selection in any view is held alone, one that clears it too", () => {
    const picked = edited("walks", [4]);
    const cleared = { ...again, byItself: undefined };
    expect(after(clicked, picked, cleared)).toEqual([cleared]);
    expect(after(clicked, picked, { ...clicked, nodeId: "another" })).toEqual([{ ...clicked, nodeId: "another" }]);
  });

  test("guard: with nothing before it, a pick is held alone, and so is a second Map Editor node's", () => {
    expect(after(edited("walks", [4]))).toEqual([edited("walks", [4])]);
    const second = { ...edited("walks", [5]), nodeId: "second" };
    expect(after(edited("walks", [4]), second)).toEqual([second]);
  });
});
