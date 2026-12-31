/**
 * A chart's old views leave the page (hook/useVega). A Vega view listens on the
 * window, for the drag of its brush, and a chart that fits its node also watches
 * the node's size: whatever listens there stays in memory, with every row it
 * draws. So a view is told that it is over as the next one takes its place, and
 * as the node leaves the page, whichever comes first.
 *
 * useVega runs here on the vega and vega-lite the app bundles, which are what
 * listens.
 */
import { act, renderHook } from "@testing-library/react";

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
  useFlowContext: () => ({ workflowNameRef: { current: "wf" }, dashboardOn: false, nodes: [], clearSelectionTagsOf: jest.fn() }),
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import { useVega } from "../../hook/useVega";

/** What listens on the window now, by the event, and what watches the size of an element. */
const listening: Array<{ type: string; handler: unknown }> = [];
const watching = new Set<object>();

const plain = {
  add: window.addEventListener, remove: window.removeEventListener, getContext: HTMLCanvasElement.prototype.getContext,
};
beforeAll(() => {
  window.addEventListener = function add(this: Window, type: string, handler: any, ...how: any[]) {
    listening.push({ type, handler });
    return (plain.add as any).call(window, type, handler, ...how);
  } as typeof window.addEventListener;
  window.removeEventListener = function remove(this: Window, type: string, handler: any, ...how: any[]) {
    const at = listening.findIndex((one) => one.type === type && one.handler === handler);
    if (at >= 0) listening.splice(at, 1);
    return (plain.remove as any).call(window, type, handler, ...how);
  } as typeof window.removeEventListener;
  (globalThis as any).ResizeObserver = class {
    observe() { watching.add(this); }
    disconnect() { watching.delete(this); }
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
        return this.id === "vegachart" ? 300 : 0;
      },
    });
  }
});

afterAll(() => {
  window.addEventListener = plain.add;
  window.removeEventListener = plain.remove;
  HTMLCanvasElement.prototype.getContext = plain.getContext;
});

beforeEach(() => {
  document.body.innerHTML = '<div><div id="vegachart"></div></div>';
  listening.length = 0;
  watching.clear();
});

const INPUT = { dataType: "dataframe", data: { v: [0, 1, 2, 3], w: [2, 0, 3, 1] } };
const POINTS = {
  mark: "point",
  encoding: { x: { field: "v", type: "quantitative" }, y: { field: "w", type: "quantitative" } },
};
const BRUSH = { params: [{ name: "brush", select: { type: "interval", encodings: ["x"] } }] };

/** How many listeners and watchers there are, by what a view takes: a drag's, and the window's or the mount's size. */
const held = () => ({
  drag: listening.filter(({ type }) => type === "pointermove").length,
  size: listening.filter(({ type }) => type === "resize").length + watching.size,
});

/** The node of a chart, on the page, with nothing drawn yet. */
function onThePage(spec: object) {
  const data = { nodeId: "chart", input: INPUT, interactionsCallback: jest.fn(), outputCallback: jest.fn() };
  const hook = renderHook(() => useVega({ data, code: JSON.stringify(spec) }));
  return { hook, begin: () => hook.result.current.handleCompileGrammar(JSON.stringify(spec)) };
}

/** Until vega and the hook's own timers have nothing left to do. */
const settle = () => act(async () => {
  await new Promise((resolve) => setTimeout(resolve, 20));
});

const draws = async (begin: () => Promise<unknown>) => {
  await act(async () => {
    await begin();
  });
  await settle();
};

describe.each<[string, object, "drag" | "size"]>([
  ["with a brush, of a size of its own", { ...POINTS, ...BRUSH, width: 200, height: 100 }, "drag"],
  ["that fits its node", POINTS, "size"],
  ["that fits its node, with a brush", { ...POINTS, ...BRUSH }, "drag"],
])("a chart %s", (_, spec, takes) => {
  test("holds as much of the page after four draws as after one", async () => {
    const { hook, begin } = onThePage(spec);
    const before = held();
    await draws(begin);
    const after = held();
    // The view does listen, so what is counted here is what an old one would leave.
    expect(after[takes]).toBeGreaterThan(before[takes]);

    for (let draw = 0; draw < 3; draw++) await draws(begin);

    expect(held()).toEqual(after);
    hook.unmount();
  });

  test("holds nothing of it once its node is gone", async () => {
    const { hook, begin } = onThePage(spec);
    await draws(begin);

    hook.unmount();

    expect(held()).toEqual({ drag: 0, size: 0 });
  });

  test("nor does a draw that ends after the node is gone", async () => {
    const { hook, begin } = onThePage(spec);
    let drawing: Promise<unknown> = Promise.resolve();
    act(() => {
      drawing = begin();
    });
    hook.unmount();
    await act(async () => {
      await drawing;
    });
    await settle();

    expect(held()).toEqual({ drag: 0, size: 0 });
  });
});
