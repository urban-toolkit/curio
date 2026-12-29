/**
 * What a Vega-Lite chart tells the flow of its brush while nobody brushes
 * (#1329, hook/useVega). Resized, or drawn again with its selections kept, it
 * says nothing, and the brush stays on its data. What the chart tells by itself
 * is marked as the draw's (`drawnAgain`): the selection its spec starts with,
 * the brush it holds over new rows, and one an axis took off because it shows
 * none of its categories. So a view linked to it keeps the selection another
 * view's person made since (providers/flow/interactionRoutes `staysNewest`).
 * Nothing it says before its first run has ended is a person's.
 *
 * And what the chart does with its own brush when a Data Pool sends it back: a
 * chart that filters its rows by the selection keeps them until the press ends.
 * Linked straight to another view, the chart gets its own selection back from
 * the flow, but one it tells as left to the others (`forOthers`).
 *
 * And which of several selects holds its selection: once one is empty again, as
 * a highlight is when the pointer leaves it, the newest of the others that no
 * newer selection of another view took the place of.
 *
 * And how tall a chart of several views is once the rows it draws change in
 * place: as tall as a first draw of them.
 *
 * useVega runs here on the vega and vega-lite the app bundles, so the brush is
 * theirs, and a drag sets the signal the pointer sets. utils/vegaBrushes.test.ts
 * tries every kind of axis.
 */
import { act, renderHook } from "@testing-library/react";
import { NodeType, VisInteractionType } from "../../constants";

// The packages' entries are ES modules, which Jest does not load: their UMD
// builds are the same code as CommonJS. vega-lite's reads structuredClone,
// which jsdom's window does not have, to copy parts of a spec, plain JSON.
jest.mock("vega", () => require(require("path").resolve(__dirname, "../../../node_modules/vega/build/vega.js")), {
  virtual: true,
});
jest.mock("vega-lite", () => {
  (globalThis as any).structuredClone ??= (value: unknown) => JSON.parse(JSON.stringify(value));
  return require(require("path").resolve(__dirname, "../../../node_modules/vega-lite/build/vega-lite.min.js"));
}, { virtual: true });

// The flow the chart reads the tags on it from, and empties them through; the nodes are set per test.
const mockClearTags = jest.fn();
let mockNodes: any[] = [];
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    workflowNameRef: { current: "wf" }, dashboardOn: false, nodes: mockNodes, clearSelectionTagsOf: mockClearTags,
  }),
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import { useVega } from "../../hook/useVega";
import { NODE_VIEW } from "../../utils/references/agentSelections";
import { markSelectionEcho } from "../../utils/selectionEcho";
import { objectRows, selectIndices } from "../../utils/selectionMatch";

const vega = require("vega");

/** Every view the hook drew, in order. */
const views: any[] = [];
/** The size of the chart's mount, and what hears it change. */
const mount = { clientWidth: 400, clientHeight: 300 };
const resized: Array<() => void> = [];

const plain = { initialize: vega.View.prototype.initialize, getContext: HTMLCanvasElement.prototype.getContext };
beforeAll(() => {
  vega.View.prototype.initialize = function initialize(...args: unknown[]) {
    views.push(this);
    return plain.initialize.apply(this, args);
  };
  // jsdom draws no canvas: a 2D context that draws nothing, and gives every letter 6 pixels.
  (HTMLCanvasElement.prototype as any).getContext = () => new Proxy({} as Record<string, unknown>, {
    get: (kept, key: string) =>
      key in kept ? kept[key] : key === "measureText" ? (text: unknown) => ({ width: String(text).length * 6 }) : () => undefined,
    set: (kept, key: string, value) => {
      kept[key] = value;
      return true;
    },
  });
  // Nor does it lay anything out.
  for (const side of ["clientWidth", "clientHeight"] as const) {
    Object.defineProperty(HTMLElement.prototype, side, {
      configurable: true,
      get(this: HTMLElement) {
        return this.id === "vegachart" ? mount[side] : 0;
      },
    });
  }
  (globalThis as any).ResizeObserver = class {
    constructor(heard: () => void) { resized.push(heard); }
    observe() {}
    disconnect() {}
  };
});

afterAll(() => {
  vega.View.prototype.initialize = plain.initialize;
  HTMLCanvasElement.prototype.getContext = plain.getContext;
});

beforeEach(() => {
  document.body.innerHTML = '<div><div id="vegachart"></div></div>';
  views.length = 0;
  resized.length = 0;
  mount.clientWidth = 400;
  mockNodes = [];
  mockClearTags.mockClear();
});

type Row = { v: number; w: number; k: string };
/** Six rows, each with a number and a category of its own. */
const ROWS: Row[] = [0, 1, 2, 3, 4, 5].map((v) => ({ v, w: (v * 5) % 6, k: "abcdef"[v] }));
/** *rows* as a node hands a dataframe on. */
const frame = (rows: Row[]) => ({
  dataType: "dataframe",
  data: { v: rows.map((row) => row.v), w: rows.map((row) => row.w), k: rows.map((row) => row.k) },
});

const BRUSH = { name: "brush", select: { type: "interval", encodings: ["x"] } };
const PICK = { name: "pick", select: { type: "point", fields: ["k"] } };
const W = { field: "w", type: "quantitative" };
const NUMBERS = { params: [BRUSH], mark: "point", encoding: { x: { field: "v", type: "quantitative" }, y: W } };
const BARS = { params: [BRUSH], mark: "bar", encoding: { x: { field: "k", type: "nominal" }, y: W } };

/** A brush over *data* as the chart tells it, by a person or, marked, as its draw. */
const brushed = (data: Record<string, unknown>, drawnAgain = false) => ({
  brush: {
    type: VisInteractionType.INTERVAL, data, priority: 1, source: NodeType.VIS_VEGA, ...(drawnAgain ? { drawnAgain: true } : {}),
  },
});

/** Until vega and the hook's own timers have nothing left to do. */
const settle = () => act(async () => {
  await new Promise((resolve) => setTimeout(resolve, 20));
});

/** What the flow hands the chart: its input, the selections of the views linked to it, and an agent's in it. */
type Given = { input: unknown; interactions?: unknown; sharedSelections?: unknown };

/** The chart *spec* drawn over the six rows, which is handed *meanwhile* before that draw has ended. */
async function drawn(spec: object, meanwhile?: { given: Given; endDraw: () => void }) {
  const interactionsCallback = jest.fn();
  const data = { nodeId: "chart", interactionsCallback, outputCallback: jest.fn() };
  let given: Given = { input: frame(ROWS) };
  const hook = renderHook(
    (props: Given) => useVega({ data: { ...data, ...props }, code: JSON.stringify(spec) }),
    { initialProps: given },
  );
  const receive = async (next: Partial<Given>) => {
    given = { ...given, ...next };
    hook.rerender(given);
    await settle();
  };
  const draw = async (next: object, how?: Parameters<typeof hook.result.current.handleCompileGrammar>[1]) => {
    await act(async () => {
      await hook.result.current.handleCompileGrammar(JSON.stringify(next), how);
    });
    await settle();
  };
  if (meanwhile) {
    let drawing: Promise<unknown> = Promise.resolve();
    await act(async () => {
      drawing = hook.result.current.handleCompileGrammar(JSON.stringify(spec));
    });
    await settle();
    await receive(meanwhile.given);
    meanwhile.endDraw();
    await act(async () => {
      await drawing;
    });
    await settle();
  } else {
    await draw(spec);
  }
  const view = () => views[views.length - 1];
  /** The rows the chart's marks of one type draw, in the scene's order. */
  const rowsOf = (marktype: string) => {
    const rows: any[] = [];
    const walk = (node: any) => (node.items ?? []).forEach((item: any) => {
      if (item.mark?.marktype === marktype) rows.push(item.datum);
      walk(item);
    });
    walk(view().scenegraph().root);
    return rows;
  };
  /** What the pointer gives the point select *select*: the *tuple* of a mark, or none. */
  const point = async (select: string, tuple: object | null) => {
    await act(async () => {
      await view().signal(`${select}_tuple`, tuple && { unit: "", ...tuple }).runAsync();
    });
    await settle();
  };
  const ofCategory = (k: string) => ({ fields: [{ type: "E", field: "k" }], values: [k] });
  return {
    draw,
    /** What the flow hands the chart next. */
    receive,
    /** The rows the chart draws a point for, by their `v`. */
    points: (): number[] => rowsOf("symbol").map(({ v }) => v).sort((a, b) => a - b),
    /** The pointer goes down in the chart. */
    press: () => document.getElementById("vegachart")!.dispatchEvent(new Event("pointerdown")),
    /** The press ends, by *end*. */
    release: async (end = "pointerup") => {
      window.dispatchEvent(new Event(end));
      await settle();
    },
    /** What the chart told the flow since it was last asked. */
    news: (): any[] => interactionsCallback.mock.calls.splice(0).map(([details]) => details),
    /** A drag over the pixels *from* to *to* of the x axis. */
    drag: async (from: number, to: number) => {
      await act(async () => {
        await view().signal("brush_x", [from, to]).runAsync();
      });
      await settle();
    },
    /** A pick of the row of category *k* by the point select `pick`. */
    pick: (k: string) => point("pick", ofCategory(k)),
    /** The pointer reaches the mark of category *k*, which the highlight `hover` holds, or, with none, leaves the marks. */
    hover: (k: string | null) => point("hover", k === null ? null : ofCategory(k)),
    /** The pointer reaches the bar at *at*, which a highlight by row holds by the bar's own id. */
    hoverBar: (at: number) => point("hover", { _vgsid_: rowsOf("rect")[at]._vgsid_ }),
    /** A pan of the view of a repeated chart that draws *column*, to *domain*, or, to null, a double click, which puts it back. */
    zoom: async (column: string, domain: [number, number] | null) => {
      await act(async () => {
        await view().signal(`grid_${column}`, domain).runAsync();
      });
      await settle();
    },
    resize: async (width: number) => {
      mount.clientWidth = width;
      await act(async () => {
        resized.forEach((heard) => heard());
      });
      await settle();
    },
    feed: (rows: Row[]) => receive({ input: frame(rows) }),
    /** What is under the brush on the chart as it stands, numbers rounded. */
    under: () => view().scale("x").invertRange(view().signal("brush_x"))
      .map((value: unknown) => (typeof value === "number" ? Math.round(value * 1000) / 1000 : value)),
  };
}

type Chart = Awaited<ReturnType<typeof drawn>>;

/** The data of the one brush *news* tells. */
const dataOf = (news: any[]) => Object.values(news[0].brush.data)[0] as unknown[];
const rounded = (data: unknown[]) => data.map((value) => (typeof value === "number" ? Math.round(value * 1000) / 1000 : value));

describe.each([
  ["on a number axis", NUMBERS, "v"],
  ["over bars by category", BARS, "k"],
])("a brush %s", (_, spec, field) => {
  test("stays on its data when the chart is resized, and the chart tells nothing", async () => {
    const chart = await drawn(spec);
    chart.news();
    await chart.drag(80, 200);
    const news = chart.news();
    expect(news).toEqual([brushed({ [field]: expect.any(Array) })]);
    expect(chart.under()).toEqual(rounded(dataOf(news)));

    await chart.resize(700);

    expect(chart.news()).toEqual([]);
    expect(chart.under()).toEqual(rounded(dataOf(news)));
  });

  test("goes back over its data in a view drawn again that keeps the chart's selections, with no word", async () => {
    const chart = await drawn(spec);
    await chart.drag(80, 200);
    const data = dataOf(chart.news().slice(-1));
    // The mount grew since the view before was drawn: its pixels are no longer the brush's.
    mount.clientWidth = 700;

    await chart.draw(spec, { recordsProvenance: false, forwardsInput: false, keepsSelection: true });

    expect(views).toHaveLength(2);
    expect(chart.news()).toEqual([]);
    expect(chart.under()).toEqual(rounded(data));
    // And stays there.
    await chart.resize(500);
    expect(chart.news()).toEqual([]);
    expect(chart.under()).toEqual(rounded(data));
  });

  test("is told again over new rows, as the draw's", async () => {
    const chart = await drawn(spec);
    await chart.drag(80, 200);
    const data = dataOf(chart.news().slice(-1));

    await chart.feed(ROWS.map((row) => ({ ...row, v: row.v * 2 })));

    expect(chart.news()).toEqual([brushed({ [field]: data }, true)]);
    expect(chart.under()).toEqual(rounded(data));
  });
});

test("a brush its axis takes off, showing none of its categories, is told gone as the draw's", async () => {
  const chart = await drawn(BARS);
  await chart.drag(80, 200);
  chart.news();

  await chart.feed(ROWS.map((row) => ({ ...row, k: row.k.toUpperCase() })));

  expect(chart.news()).toEqual([brushed({}, true)]);
});

test("so is one put back in a view whose axis shows none of them, and a drag brushes again", async () => {
  const chart = await drawn(BARS);
  await chart.drag(80, 200);
  chart.news();

  // As a chart over scenario names is drawn again once the box under its brush is renamed.
  const renamed = { ...BARS, transform: [{ calculate: "upper(datum.k)", as: "k" }] };
  await chart.draw(renamed, { recordsProvenance: false, forwardsInput: false, keepsSelection: true });

  expect(chart.news()).toEqual([brushed({}, true)]);
  expect(views[1].signal("brush")).toEqual({});
  await chart.drag(80, 200);
  expect(chart.news()).toEqual([brushed({ k: chart.under() })]);
});

const STARTS_BRUSHED = { ...NUMBERS, params: [{ ...BRUSH, value: { x: [1, 3] } }] };
/** What *news* tells as a selection made, by a person or by the draw. */
const made = (news: any[]) => news.filter((details) => Object.values<any>(details).some((select) => select.priority === 1));

test("the brush a spec starts with is told once the chart drew it, as the draw's", async () => {
  const chart = await drawn(STARTS_BRUSHED);

  expect(made(chart.news())).toEqual([brushed({ v: [1, 3] }, true)]);
  // A drag after it is a person's.
  await chart.drag(80, 200);
  expect(chart.news()).toEqual([brushed({ v: expect.any(Array) })]);
});

test("so is the pick a spec starts with", async () => {
  const chart = await drawn({
    ...NUMBERS, params: [{ name: "pick", select: { type: "point", fields: ["k"] }, value: [{ k: "b" }] }],
  });

  expect(made(chart.news())).toEqual([{
    pick: { type: VisInteractionType.POINT, data: [{ k: "b" }], priority: 1, source: NodeType.VIS_VEGA, drawnAgain: true },
  }]);
});

// A layer the chart loads from a file of its own ends the first run later, once the chart listens to its selects.
test.each([
  ["no selection made when it starts with none", NUMBERS, []],
  ["the brush it starts with as the draw's", STARTS_BRUSHED, [brushed({ v: [1, 3] }, true)]],
])("a chart that loads a file tells %s", async (_, points, told) => {
  const load = jest.spyOn(vega.View.prototype, "request").mockImplementation(async () => ({ data: [{ v: 2 }], status: 0 }));
  try {
    const line = { data: { url: "marks.json" }, mark: "rule", encoding: { x: { field: "v", type: "quantitative" } } };
    const chart = await drawn({ layer: [points, line] });
    expect(load).toHaveBeenCalledTimes(1);
    expect(made(chart.news())).toEqual(told);
    // And hears its person from then on.
    await chart.drag(80, 200);
    expect(chart.news()).toEqual([brushed({ v: expect.any(Array) })]);
  } finally {
    load.mockRestore();
  }
});

/** The six rows as a Data Pool sends them back, those at *lit* flagged: the selection of the chart *source*, or one a draw told. */
const pooled = (lit: number[], source?: string) => {
  const { dataType, data } = frame(ROWS);
  return markSelectionEcho(
    { dataType, data: { ...data, interacted: ROWS.map((_, row) => (lit.includes(row) ? "1" : "0")) } }, source,
  );
};

// The rows of a view still at its first run are to go in with it: flags set before that took their place.
test.each<[string, Given]>([
  ["back through a Data Pool", { input: pooled([1, 4]) }],
  ["along a direct link", {
    input: frame(ROWS),
    interactions: [{ details: { pick: { type: VisInteractionType.POINT, data: [1, 4], priority: 1 } }, priority: 1 }],
  }],
])("a selection that comes %s while a chart loads a file lights its rows once they are drawn", async (_, given) => {
  let endDraw: () => void = () => undefined;
  const load = jest.spyOn(vega.View.prototype, "request").mockImplementation(() => new Promise((resolve) => {
    endDraw = () => resolve({ data: [{ v: 2 }], status: 0 });
  }));
  try {
    const line = { data: { url: "marks.json" }, mark: "rule", encoding: { x: { field: "v", type: "quantitative" } } };
    await drawn({ layer: [NUMBERS, line] }, { given, endDraw: () => endDraw() });
    expect(load).toHaveBeenCalledTimes(1);
    expect(views).toHaveLength(1);
    expect(views[0].data("input_0").map((row: any) => row.interacted)).toEqual(["0", "1", "0", "0", "1", "0"]);
  } finally {
    load.mockRestore();
  }
});

/** NUMBERS, drawing the rows a selection picked alone, or all of them while nothing is selected. */
const FILTERED = {
  ...NUMBERS,
  transform: [
    { calculate: "datum.interacted === '1' ? 1 : 0", as: "lit" },
    { joinaggregate: [{ op: "max", field: "lit", as: "any_lit" }] },
    { filter: "datum.any_lit === 0 || datum.lit === 1" },
  ],
};

describe("behind a Data Pool, a chart that filters its rows by the selection", () => {
  /** The rows the pool sends back for the chart's own selection, which picks *lit*. */
  const own = (...lit: number[]) => ({ input: pooled(lit, "chart") });
  /** The chart, brushed over rows 1 to 3, which it draws alone. */
  async function brushed() {
    const chart = await drawn(FILTERED);
    await chart.drag(80, 200);
    await chart.receive(own(1, 2, 3));
    expect(chart.points()).toEqual([1, 2, 3]);
    return chart;
  }

  test.each(["pointerup", "pointercancel"])("keeps its rows while it is brushed, and draws the brushed ones once the press ends, by %s", async (end) => {
    const chart = await drawn(FILTERED);
    chart.press();
    await chart.drag(80, 120);
    await chart.receive(own(2));
    await chart.drag(80, 240);
    await chart.receive(own(2, 3));
    expect(chart.points()).toEqual([0, 1, 2, 3, 4, 5]);

    await chart.release(end);
    expect(chart.points()).toEqual([2, 3]);
  });

  test("keeps them while a press takes that brush off and makes another", async () => {
    const chart = await brushed();
    chart.press();
    await chart.drag(80, 80);
    await chart.receive(own());
    expect(chart.points()).toEqual([1, 2, 3]);
    await chart.drag(80, 160);
    await chart.receive(own(2));
    expect(chart.points()).toEqual([1, 2, 3]);

    await chart.release();
    expect(chart.points()).toEqual([2]);
  });

  test("draws every row again once the press that takes its brush off ends", async () => {
    const chart = await brushed();
    chart.press();
    await chart.drag(80, 80);
    await chart.receive(own());
    expect(chart.points()).toEqual([1, 2, 3]);

    await chart.release();
    expect(chart.points()).toEqual([0, 1, 2, 3, 4, 5]);
  });

  test("guard: draws every row again at once when a double click, over by then, takes its brush off", async () => {
    const chart = await brushed();
    await chart.drag(80, 80);
    await chart.receive(own());
    expect(chart.points()).toEqual([0, 1, 2, 3, 4, 5]);
  });

  test("guard: draws at once what another chart or a draw selects while it is brushed", async () => {
    const chart = await drawn(FILTERED);
    chart.press();
    await chart.drag(80, 200);
    await chart.receive({ input: pooled([3, 5], "other") });
    expect(chart.points()).toEqual([3, 5]);
    await chart.receive({ input: pooled([4]) });
    expect(chart.points()).toEqual([4]);
  });

  test("guard: draws the row picked in it at once, before the press ends", async () => {
    const chart = await drawn({ ...FILTERED, params: [{ name: "pick", select: { type: "point", fields: ["k"], on: "pointerdown" } }] });
    chart.news();
    chart.press();
    await chart.pick("c");
    expect(chart.news()).toEqual([{ pick: expect.objectContaining({ data: [{ k: "c" }], priority: 1 }) }]);
    await chart.receive(own(2));
    expect(chart.points()).toEqual([2]);
  });
});

test("guard: behind a Data Pool, a chart that draws every row marks the rows of its brush as it is made", async () => {
  const chart = await drawn(NUMBERS);
  chart.press();
  await chart.drag(80, 200);
  await chart.receive({ input: pooled([2], "chart") });
  expect(chart.points()).toEqual([0, 1, 2, 3, 4, 5]);
  expect(views[0].data("input_0").map((row: any) => row.interacted)).toEqual(["0", "0", "1", "0", "0", "0"]);
});

describe("linked straight to another view, a chart", () => {
  const brush = (chart: Chart) => chart.drag(80, 240);
  const click = (chart: Chart) => chart.pick("c");

  test("guard: marks the rows of its own brush once the flow hands it back, and none once it is cleared", async () => {
    const chart = await drawn(NUMBERS);
    const flags = () => views[0].data("input_0").map((row: any) => row.interacted);
    /** A drag to the pixel *to*, which the chart tells, and gets back. */
    const brushBack = async (to: number) => {
      chart.news();
      await chart.drag(80, to);
      const [details] = chart.news();
      await chart.receive({ interactions: [{ nodeId: "chart", details, priority: 1 }] });
    };
    await brushBack(240);
    expect(flags()).toEqual(["0", "0", "1", "1", "0", "0"]);

    await brushBack(80);
    expect(flags()).toEqual(["0", "0", "0", "0", "0", "0"]);
    // What it gets back it tells nobody again.
    expect(chart.news()).toEqual([]);
  });

  test.each<[string, object, (chart: Chart) => Promise<void>, true | undefined]>([
    ["leaves to the others a brush where it draws the selected rows alone", FILTERED, brush, true],
    ["leaves to the others a click there", { ...FILTERED, params: [PICK] }, click, true],
    ["guard: does not leave them a brush among all its rows", NUMBERS, brush, undefined],
    ["guard: nor a click among them", { ...NUMBERS, params: [PICK] }, click, undefined],
  ])("%s", async (_, spec, select, left) => {
    const chart = await drawn(spec);
    chart.news();
    await select(chart);
    const [details] = chart.news();
    expect(Object.values<any>(details).map(({ priority, forOthers }) => [priority, forOthers])).toEqual([[1, left]]);
  });
});

describe("a chart with a click and another select", () => {
  const POINTER = { on: "pointerover", clear: "pointerout" };
  const HOVER = { name: "hover", select: { type: "point", fields: ["k"], ...POINTER } };
  const HIGHLIGHTS = { ...NUMBERS, params: [PICK, HOVER] };
  /** What a select holds, as the chart tells it: at priority 1 the one that holds its selection. */
  const told = (type: VisInteractionType, data: unknown, priority: number, more: object = {}) =>
    ({ type, data, priority, source: NodeType.VIS_VEGA, ...more });
  const points = (categories: string[], priority: number, more?: object) =>
    told(VisInteractionType.POINT, categories.map((k) => ({ k })), priority, more);
  /** The chart *spec* once the row of category c is clicked. */
  const clicked = async (spec: object = HIGHLIGHTS) => {
    const chart = await drawn(spec);
    await chart.pick("c");
    chart.news();
    return chart;
  };

  test("holds the click again once the pointer leaves a highlight", async () => {
    const chart = await clicked();
    await chart.hover("e");
    await chart.hover(null);
    expect(chart.news()).toEqual([
      { pick: points(["c"], 0), hover: points(["e"], 1) },
      { pick: points(["c"], 1), hover: points([], 0) },
    ]);
  });

  /** The selection of the view *nodeId*, as a direct link brings it. */
  const linked = (nodeId: string, categories: string[]): Partial<Given> =>
    ({ interactions: [{ nodeId, details: { pick: points(categories, 1) }, priority: 1 }] });

  test.each<[string, Partial<Given>, number]>([
    ["its own click comes back along a direct link", linked("chart", ["c"]), 1],
    ["its own click comes back through a Data Pool", { input: pooled([2], "chart") }, 1],
    ["another view clears its selection, linked directly", linked("other", []), 1],
    ["another view clears its selection, behind a Data Pool", { input: pooled([], "other") }, 1],
    ["guard: but not once another view selects, linked directly", linked("other", ["b"]), 0],
    ["guard: but not once another view selects, behind a Data Pool", { input: pooled([1], "other") }, 0],
  ])("and does so when %s", async (_, given, priority) => {
    const chart = await clicked();
    await chart.receive(given);
    await chart.hover("e");
    await chart.hover(null);
    expect(chart.news().pop()).toEqual({ pick: points(["c"], priority), hover: points([], 1 - priority) });
  });

  test("tells nothing of a highlight that names no row, as one by row over a bar that counts rows", async () => {
    const chart = await clicked({
      ...BARS,
      params: [PICK, { name: "hover", select: { type: "point", ...POINTER } }],
      encoding: { ...BARS.encoding, y: { aggregate: "count" } },
    });
    await chart.hoverBar(4);
    await chart.hover(null);
    expect(chart.news()).toEqual([]);
  });

  test("tells the click as the draw's when an axis takes its brush off", async () => {
    const chart = await drawn({ ...BARS, params: [BRUSH, PICK] });
    await chart.drag(80, 200);
    await chart.pick("e");
    chart.news();

    await chart.feed(ROWS.map((row) => ({ ...row, k: row.k.toUpperCase() })));

    expect(chart.news()).toEqual([
      { brush: told(VisInteractionType.INTERVAL, {}, 0), pick: points(["e"], 1, { drawnAgain: true }) },
    ]);
  });

  /** The select *chart* told last as holding its selection, by name. */
  const newest = (chart: Chart) =>
    Object.fromEntries(Object.entries<any>(chart.news().pop()).filter(([, select]) => select.priority === 1));

  test("holds a click made before a zoom again, never the zoom, once the pointer leaves a highlight", async () => {
    const chart = await drawn({
      ...HIGHLIGHTS, params: [...HIGHLIGHTS.params, { name: "grid", select: { type: "interval", encodings: ["x"] }, bind: "scales" }],
    });
    const zoomed = (priority: number, more?: object) => told(VisInteractionType.INTERVAL, { v: [1, 4] }, priority, more);
    await chart.zoom("v", [1, 4]);
    await chart.hover("e");
    await chart.hover(null);
    expect(newest(chart)).toEqual({ hover: points([], 1) });

    await chart.zoom("v", null);
    await chart.pick("c");
    await chart.zoom("v", [1, 4]);
    expect(newest(chart)).toEqual({ grid: zoomed(1, { forOthers: true }) });
    await chart.hover("e");
    await chart.hover(null);
    expect(chart.news().pop()).toEqual({ pick: points(["c"], 1), hover: points([], 0), grid: zoomed(0) });
  });

  test("guard: does not hold again what its spec starts with", async () => {
    const chart = await drawn({ ...NUMBERS, params: [{ ...BRUSH, value: { x: [1, 3] } }, HOVER] });
    await chart.hover("e");
    await chart.hover(null);
    expect(newest(chart)).toEqual({ hover: points([], 1) });
  });

  test("guard: holds what its selection tag puts back, though another select starts with a selection", async () => {
    mockNodes = [{ id: "counter", data: { selections: [{ name: "picked", node: "chart", column: "k", ids: ["e"] }] } }];
    const chart = await drawn({ ...NUMBERS, params: [{ ...PICK, value: [{ k: "a" }] }, { ...HOVER, value: [{ k: "b" }] }] });
    expect(newest(chart)).toEqual({ pick: points(["e"], 1, { drawnAgain: true }) });
  });

  test("guard: a brush told again over new rows is no newer than another view's selection for it", async () => {
    const chart = await drawn({ ...NUMBERS, params: [BRUSH, HOVER] });
    await chart.drag(80, 240);
    await chart.receive(linked("other", ["b"]));
    await chart.feed(ROWS.map((row) => ({ ...row, v: row.v * 2 })));
    expect(newest(chart)).toEqual(brushed({ v: expect.any(Array) }, true));

    await chart.hover("e");
    await chart.hover(null);
    expect(newest(chart)).toEqual({ hover: points([], 1) });
  });

  /** The dataflow with an agent's selection of the row of category c in the chart, and without it. */
  const AGENTS = { sharedSelections: { [NODE_VIEW]: { field: "k", values: ["c"], changeId: "change-1" } } };
  const NO_AGENTS = { sharedSelections: undefined };

  test("guard: an agent's selection is told as that, put in or taken off, and no brush made before it comes back", async () => {
    const chart = await drawn({ ...NUMBERS, params: [BRUSH, PICK, HOVER] });
    await chart.drag(80, 240);
    await chart.receive(AGENTS);
    expect(newest(chart)).toEqual({ pick: points(["c"], 1, { agentChange: "change-1" }) });

    await chart.hover("e");
    await chart.hover(null);
    expect(newest(chart)).toEqual({ hover: points([], 1) });

    await chart.receive(NO_AGENTS);
    expect(newest(chart)).toEqual({ pick: points([], 1, { agentChange: null }) });
  });

  test("still holds a brush made since an agent's selection once that is taken off, told as the agent's change", async () => {
    const chart = await drawn({ ...NUMBERS, params: [BRUSH, PICK] });
    await chart.receive(AGENTS);
    await chart.drag(80, 240);
    const { brush } = newest(chart);

    await chart.receive(NO_AGENTS);
    expect(newest(chart)).toEqual({ brush: { ...brush, agentChange: null } });
  });
});

describe("a chart with a view of its own for each category", () => {
  const FACETS = {
    facet: { row: { field: "k", type: "nominal" } },
    spec: { width: 100, height: 20, mark: "point", encoding: { x: { field: "v", type: "quantitative" } } },
  };
  const PICKED_ALONE = { ...FACETS, transform: FILTERED.transform };
  const TWELVE = [...ROWS, ...ROWS.map(({ v, w, k }) => ({ v: v + 6, w, k: k.toUpperCase() }))];
  /** The selection of another view, along a direct link. */
  const linked = (...k: string[]): Partial<Given> => ({
    interactions: [{
      nodeId: "other", details: { pick: { type: VisInteractionType.POINT, data: k.map((one) => ({ k: one })), priority: 1 } }, priority: 1,
    }],
  });
  const tall = () => document.querySelector<HTMLCanvasElement>("#vegachart canvas")!.height;

  test.each<[string, object, Partial<Given>, Partial<Given>]>([
    ["new rows", FACETS, {}, { input: frame(TWELVE) }],
    ["the rows picked in a linked view, when it shows those alone", PICKED_ALONE, linked("b"), linked("b", "c", "d", "e")],
    [
      "the rows picked behind a Data Pool, when it shows those alone",
      PICKED_ALONE, { input: pooled([1], "other") }, { input: pooled([1, 2, 3, 4], "other") },
    ],
  ])("is as tall for %s as a first draw of them", async (_, spec, few, more) => {
    const chart = await drawn(spec);
    await chart.receive(few);
    const before = tall();
    await chart.receive(more);
    const inPlace = tall();
    expect(views).toHaveLength(1);
    expect(inPlace).toBeGreaterThan(before);

    await chart.draw(spec);
    expect(inPlace).toBe(tall());
  });

  test("guard: keeps its size while a selection only lights its rows, whatever room the lit ones take", async () => {
    const size = { condition: { test: "datum.interacted === '1'", value: 900 }, value: 30 };
    const chart = await drawn({ ...FACETS, spec: { ...FACETS.spec, encoding: { ...FACETS.spec.encoding, size } } });
    const before = tall();
    await chart.receive({ input: pooled([0, 5], "other") });
    expect(tall()).toBe(before);
  });
});

test("a drag that goes on in a view the chart has replaced is not told", async () => {
  const chart = await drawn(NUMBERS);
  await chart.drag(80, 200);
  // As new rows on one of several inputs draw it again, with the pointer still down.
  await chart.draw(NUMBERS);
  chart.news();

  await act(async () => {
    await views[0].signal("brush_x", [80, 240]).runAsync();
  });
  await settle();

  expect(views).toHaveLength(2);
  expect(chart.news()).toEqual([]);
});

test.each([
  ["a brush the spec starts with keeps the tags on the chart", STARTS_BRUSHED, 0],
  ["guard: a brush made by hand, gone from the new view, empties them", NUMBERS, 1],
])("drawn again, %s", async (_, spec, emptied) => {
  mockNodes = [{ id: "counter", data: { selections: [{ name: "picked", node: "chart", column: "k", ids: ["b", "c", "d"] }] } }];

  await drawn(spec);

  expect(mockClearTags).toHaveBeenCalledTimes(emptied);
});

test("a zoom of a chart of several views is told by the columns somebody moved, and as none before that", async () => {
  const chart = await drawn({
    repeat: { column: ["v", "w"] },
    spec: {
      width: 100, height: 100, params: [{ name: "grid", select: "interval", bind: "scales" }],
      mark: "point", encoding: { x: { field: { repeat: "column" }, type: "quantitative" }, y: W },
    },
  });
  // The select names every column it can zoom from the start, with no value.
  expect(Object.keys(views[0].signal("grid"))).toEqual(["v", "w"]);
  expect(made(chart.news())).toEqual([]);

  await chart.zoom("v", [1, 3]);
  const [{ grid }] = chart.news();
  expect(Object.entries(grid.data)).toEqual([["v", [1, 3]]]);
  // It is for the views linked to the chart, whose own rows keep the marks they have.
  expect(grid.forOthers).toBe(true);
  // So whoever reads it finds the rows in view.
  expect(selectIndices(grid, objectRows(ROWS))).toEqual([1, 2, 3]);

  await chart.zoom("v", null);
  expect(selectIndices(chart.news()[0].grid, objectRows(ROWS))).toEqual([]);
});

// Over a map, Vega-Lite names the marks under a brush, and no range of a column.
test("a brush over a map is told as the rows under it", async () => {
  const chart = await drawn({
    params: [{ name: "brush", select: "interval" }], projection: { type: "mercator" },
    mark: "point", encoding: { longitude: { field: "v", type: "quantitative" }, latitude: W },
  });
  chart.news();
  const [view] = views;

  // Over the left half of the plot, with room around the points at its top and bottom.
  await act(async () => {
    await view.signal("brush_longitude", [0, view.width() / 2]).signal("brush_latitude", [-9, view.height() + 9]).runAsync();
  });
  await settle();

  const [{ brush }] = chart.news();
  expect(brush.type).toBe(VisInteractionType.POINT);
  expect(brush.data).toEqual([0, 1, 2]);
});

test("a chart drawn again from a spec that selects nothing any more tells the flow that it holds nothing", async () => {
  const chart = await drawn(NUMBERS);
  await chart.drag(80, 200);
  chart.news();

  await chart.draw({ ...NUMBERS, params: [] });

  expect(chart.news()).toEqual([{}]);
});
