/**
 * What a Vega-Lite chart tells the flow of its brush while nobody brushes
 * (#1329, hook/useVega). Resized, or drawn again with its selections kept, it
 * says nothing, and the brush stays on its data. What the chart tells by itself
 * is marked as the draw's (`drawnAgain`): the brush its spec starts with, the
 * one it holds over new rows, and one an axis took off because it shows none of
 * its categories. So a view linked to it keeps the selection another view's
 * person made since (providers/flow/interactionRoutes `staysNewest`).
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

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ workflowNameRef: { current: "wf" }, dashboardOn: false, nodes: [], clearSelectionTagsOf: () => {} }),
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import { useVega } from "../../hook/useVega";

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

/** The chart *spec* drawn over the six rows. */
async function drawn(spec: object) {
  const interactionsCallback = jest.fn();
  const data = { nodeId: "chart", interactionsCallback, outputCallback: jest.fn() };
  const hook = renderHook(
    ({ input }: { input: unknown }) => useVega({ data: { ...data, input }, code: JSON.stringify(spec) }),
    { initialProps: { input: frame(ROWS) as unknown } },
  );
  const draw = async (next: object, how?: Parameters<typeof hook.result.current.handleCompileGrammar>[1]) => {
    await act(async () => {
      await hook.result.current.handleCompileGrammar(JSON.stringify(next), how);
    });
    await settle();
  };
  await draw(spec);
  const view = () => views[views.length - 1];
  return {
    draw,
    /** What the chart told the flow since it was last asked. */
    news: (): any[] => interactionsCallback.mock.calls.splice(0).map(([details]) => details),
    /** A drag over the pixels *from* to *to* of the x axis. */
    drag: async (from: number, to: number) => {
      await act(async () => {
        await view().signal("brush_x", [from, to]).runAsync();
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
    feed: async (rows: Row[]) => {
      hook.rerender({ input: frame(rows) });
      await settle();
    },
    /** What is under the brush on the chart as it stands, numbers rounded. */
    under: () => view().scale("x").invertRange(view().signal("brush_x"))
      .map((value: unknown) => (typeof value === "number" ? Math.round(value * 1000) / 1000 : value)),
  };
}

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

test("the brush a spec starts with is told once the chart drew it, as the draw's", async () => {
  const chart = await drawn({ ...NUMBERS, params: [{ ...BRUSH, value: { x: [1, 3] } }] });

  expect(chart.news().filter((details) => details.brush?.priority === 1)).toEqual([brushed({ v: [1, 3] }, true)]);
  // A drag after it is a person's.
  await chart.drag(80, 200);
  expect(chart.news()).toEqual([brushed({ v: expect.any(Array) })]);
});

test("a chart drawn again from a spec that selects nothing any more tells the flow that it holds nothing", async () => {
  const chart = await drawn(NUMBERS);
  await chart.drag(80, 200);
  chart.news();

  await chart.draw({ ...NUMBERS, params: [] });

  expect(chart.news()).toEqual([{}]);
});
