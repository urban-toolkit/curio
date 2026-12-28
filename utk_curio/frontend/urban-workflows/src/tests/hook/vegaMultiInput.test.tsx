/**
 * A Vega-Lite node with several input circles (#662): each input reaches the
 * spec as the dataset `input_0`, `input_1`, ..., a spec that names none draws
 * the first, and a selection is sent on only as rows of the first input.
 */
import { act, renderHook, waitFor } from "@testing-library/react";

// Only what useVega calls on the library. A view records the spec it was built
// from, the changesets it is handed and its signal listeners; its scenegraph
// and its top-level signals are whatever the test sets. As in vega, a listener
// is added only to a top-level signal, and a change goes only to a dataset the
// view holds.
jest.mock("vega", () => {
  const { datasetsRead, unrecognizedDataset } = require("../_support/vegaViewDatasets");
  const views: any[] = [];
  const changeset = () => {
    const ops: any[] = [];
    const cs: any = {
      ops,
      remove: (test: any) => { ops.push({ op: "remove", test }); return cs; },
      insert: (values: any) => { ops.push({ op: "insert", values }); return cs; },
      modify: (test: any, field: string, value: any) => { ops.push({ op: "modify", test, field, value }); return cs; },
    };
    return cs;
  };
  class View {
    spec: any;
    changes: Array<{ name: string; ops: any[] }> = [];
    listeners: Record<string, (name: string, value: any) => void> = {};
    static scene: any = { items: [] };
    static signals: string[] = [];
    // What a run waits for, as one that loads a file does.
    static loads: Promise<unknown> = Promise.resolve();
    constructor(spec: any) { this.spec = spec; views.push(this); }
    logLevel() { return this; }
    renderer() { return this; }
    initialize() { return this; }
    tooltip() { return this; }
    hover() { return this; }
    addEventListener() { return this; }
    width() { return this; }
    height() { return this; }
    resize() { return this; }
    runAsync() { return View.loads.then(() => this); }
    scenegraph() { return { root: View.scene }; }
    getState() { return { signals: Object.fromEntries(View.signals.map((name) => [name, null])) }; }
    addSignalListener(name: string, fn: any) {
      if (!View.signals.includes(name)) throw new Error(`Unrecognized signal name: "${name}"`);
      this.listeners[name] = fn;
    }
    change(name: string, cs: any) {
      if (!datasetsRead(this.spec).has(name)) throw unrecognizedDataset(name);
      this.changes.push({ name, ops: cs.ops });
      return this;
    }
  }
  return { changeset, View, parse: (spec: any) => spec, Warn: 2, __views: views };
}, { virtual: true });
// The spec as vega-lite is handed it, so the test reads what was injected.
jest.mock("vega-lite", () => ({ compile: (spec: any) => ({ spec }) }), { virtual: true });

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ workflowNameRef: { current: "wf" } }),
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import { useVega } from "../../hook/useVega";
import { fetchData } from "../../services/api";
import { liveSelections, recordViewSelection, resetViewSelections } from "../../utils/references/viewSelections";
import type { ScenarioLabel } from "../../utils/scenarios/scenarioColors";
import { markSelectionEcho } from "../../utils/selectionEcho";
import { objectRows, selectIndices } from "../../utils/selectionMatch";

const vegaMock = () => jest.requireMock("vega") as any;

const BARS = JSON.stringify({
  mark: "bar",
  encoding: { x: { field: "label", type: "nominal" }, y: { field: "value", type: "quantitative" } },
});
const LAYERED = JSON.stringify({
  layer: [
    { mark: "bar", encoding: { x: { field: "label", type: "nominal" }, y: { field: "value", type: "quantitative" } } },
    { data: { name: "input_1" }, mark: "point", encoding: { x: { field: "label", type: "nominal" }, y: { field: "income", type: "quantitative" } } },
  ],
});

const frame = (columns: Record<string, unknown[]>) => ({ dataType: "dataframe", data: columns });
const POP = frame({ label: ["a", "b"], value: [1, 2] });
const INCOME = frame({ label: ["a", "b"], income: [10, 20] });
const both = (first: any, second: any) => ({ dataType: "outputs", data: [first, second] });

async function drawn(input: any, spec: string, inputLabels: ScenarioLabel[] = []) {
  document.body.innerHTML = '<div id="vegan1"></div>';
  const interactionsCallback = jest.fn();
  const outputCallback = jest.fn();
  const base = { nodeId: "n1", interactionsCallback, outputCallback };
  const hook = renderHook(
    ({ input: current }: { input: any }) => useVega({ data: { ...base, input: current }, code: spec, inputLabels }),
    { initialProps: { input } },
  );
  await act(async () => {
    await hook.result.current.handleCompileGrammar(spec);
  });
  const views = vegaMock().__views;
  return { hook, view: views[views.length - 1], interactionsCallback, outputCallback };
}

beforeAll(() => {
  (globalThis as any).ResizeObserver ??= class { observe() {} disconnect() {} };
});

beforeEach(() => {
  vegaMock().View.scene = { items: [] };
  vegaMock().View.signals = ["pick", "pick_modify"];
  vegaMock().View.loads = Promise.resolve();
  (fetchData as jest.Mock).mockReset();
});

/** The interactions the node reported last. */
const lastReported = (interactionsCallback: jest.Mock) =>
  interactionsCallback.mock.calls[interactionsCallback.mock.calls.length - 1][0];

/** BARS declaring *params*. */
const barsWith = (params: any[]) => JSON.stringify({ ...JSON.parse(BARS), params });

test("one input is the spec's own data, named input_0", async () => {
  const { view } = await drawn(POP, BARS);
  expect(view.spec.data.name).toBe("input_0");
  expect(view.spec.data.values.map((row: any) => row.label)).toEqual(["a", "b"]);
  expect(view.spec.datasets).toBeUndefined();
});

test("two inputs are the datasets input_0 and input_1, and the spec reads input_0 unless it names another", async () => {
  const { view } = await drawn(both(POP, INCOME), LAYERED);
  expect(Object.keys(view.spec.datasets)).toEqual(["input_0", "input_1"]);
  expect(view.spec.datasets.input_0.map((row: any) => row.value)).toEqual([1, 2]);
  expect(view.spec.datasets.input_1.map((row: any) => row.income)).toEqual([10, 20]);
  expect(view.spec.data).toEqual({ name: "input_0" });
  expect(view.spec.layer[1].data).toEqual({ name: "input_1" });
});

test("a new input to a two-input chart builds the view again", async () => {
  const { hook, view } = await drawn(both(POP, INCOME), LAYERED);
  const views = vegaMock().__views;
  const before = views.length;
  await act(async () => {
    hook.rerender({ input: both(POP, frame({ label: ["a", "b"], income: [30, 40] })) });
  });
  await waitFor(() => expect(views.length).toBe(before + 1));
  expect(view.changes).toEqual([]);
  expect(views[views.length - 1].spec.datasets.input_1.map((row: any) => row.income)).toEqual([30, 40]);
});

test("a second input arriving, then leaving, builds the view from the spec as written each time", async () => {
  const { hook } = await drawn(POP, BARS);
  const views = vegaMock().__views;

  await act(async () => {
    hook.rerender({ input: both(POP, INCOME) });
  });
  await waitFor(() => expect(views[views.length - 1].spec.datasets).toBeDefined());
  const two = views[views.length - 1].spec;
  expect(Object.keys(two.datasets)).toEqual(["input_0", "input_1"]);
  expect(two.data).toEqual({ name: "input_0" });

  const count = views.length;
  await act(async () => {
    hook.rerender({ input: POP });
  });
  await waitFor(() => expect(views.length).toBe(count + 1));
  const one = views[views.length - 1].spec;
  expect(one.datasets).toBeUndefined();
  expect(one.data.name).toBe("input_0");
  expect(one.data.values.map((row: any) => row.value)).toEqual([1, 2]);
});

test("a selection coming back on one input changes that input's flags in the view, not the view (#535)", async () => {
  const flagged = (flags: string[]) => frame({ label: ["a", "b"], value: [1, 2], interacted: flags });
  const { hook, view } = await drawn(both(flagged(["0", "0"]), INCOME), LAYERED);
  const views = vegaMock().__views;
  const count = views.length;

  await act(async () => {
    hook.rerender({ input: both(markSelectionEcho(flagged(["0", "1"])), INCOME) });
  });
  await waitFor(() => expect(view.changes.length).toBeGreaterThan(0));
  expect(views.length).toBe(count);
  const [change] = view.changes;
  expect(change.name).toBe("input_0");
  expect(change.ops.map((o: any) => o.op)).toEqual(["modify"]);
  const held = [0, 1].map((i) => ({ __row_index__: i, interacted: "0" }));
  expect(held.map(change.ops[0].value)).toEqual(["0", "1"]);
});

test.each([
  // The chart linked to two pools, each feeding one of its inputs.
  ["both inputs, from two Data Pools", (first: any, second: any) => both(markSelectionEcho(first), markSelectionEcho(second)), 1],
  // A map's pick, say, on the second layer of a pool that holds two. As one
  // input it goes on to the nodes below at a draw alone.
  ["the one input of a Data Pool that holds two tables", (first: any, second: any) => markSelectionEcho(both(first, second)), 0],
])("a selection coming back on %s changes each table's flags, not the view", async (_, echo, handedOn) => {
  const population = (flags: string[]) => frame({ label: ["a", "b"], value: [1, 2], interacted: flags });
  const income = (flags: string[]) => frame({ label: ["a", "b"], income: [10, 20], interacted: flags });
  const { hook, view, outputCallback } = await drawn(both(population(["0", "0"]), income(["0", "0"])), LAYERED);
  const views = vegaMock().__views;
  const count = views.length;
  outputCallback.mockClear();

  await act(async () => {
    hook.rerender({ input: echo(population(["0", "1"]), income(["1", "0"])) });
  });

  await waitFor(() => expect(view.changes).toHaveLength(2));
  expect(views.length).toBe(count);
  const held = [0, 1].map((i) => ({ __row_index__: i, interacted: "0" }));
  expect(view.changes.map((change: any) => [change.name, held.map(change.ops[0].value)])).toEqual([
    ["input_0", ["0", "1"]],
    ["input_1", ["1", "0"]],
  ]);
  expect(outputCallback).toHaveBeenCalledTimes(handedOn);
});

/** POP as a Data Pool sends it back, its rows flagged *flags*. */
const picked = (flags: string[]) => markSelectionEcho(frame({ label: ["a", "b"], value: [1, 2], interacted: flags }));
/** The flags *change* gives the two rows of its dataset. */
const flagsOf = (change: any) => [0, 1].map((i) => change.ops[0].value({ __row_index__: i, interacted: "0" }));

test("a selection coming back on one input reads no other, and goes on to the nodes below with nothing run", async () => {
  // The second input is a loader's: a reference, read with a fetch.
  const loaded = { path: "income", dataType: "dataframe" };
  (fetchData as jest.Mock).mockResolvedValue(INCOME);
  const { hook, view, outputCallback } = await drawn(both(picked(["0", "0"]), loaded), LAYERED);
  expect(fetchData).toHaveBeenCalledTimes(1);
  outputCallback.mockClear();

  const back = both(picked(["0", "1"]), loaded);
  await act(async () => { hook.rerender({ input: back }); });

  await waitFor(() => expect(view.changes.map(flagsOf)).toEqual([["0", "1"]]));
  expect(fetchData).toHaveBeenCalledTimes(1);
  expect(outputCallback.mock.calls).toEqual([["n1", back, { ranNothing: true }]]);
});

test("a selection that comes back while the chart draws goes in, and on to the nodes below, once it has drawn", async () => {
  const { hook, outputCallback } = await drawn(both(picked(["0", "0"]), INCOME), LAYERED);
  const views = vegaMock().__views;
  outputCallback.mockClear();
  let endDraw: (value?: unknown) => void = () => undefined;
  vegaMock().View.loads = new Promise((resolve) => { endDraw = resolve; });
  const count = views.length;

  // New rows on the second input, then a selection on the first.
  const fresh = frame({ label: ["a", "b"], income: [30, 40] });
  const next = both(picked(["0", "0"]), fresh);
  await act(async () => { hook.rerender({ input: next }); });
  await waitFor(() => expect(views.length).toBe(count + 1));
  const back = both(picked(["1", "0"]), fresh);
  await act(async () => { hook.rerender({ input: back }); });
  // Its rows are not in yet: new flags would take their place.
  expect(views[count].changes).toEqual([]);

  await act(async () => { endDraw(); });

  await waitFor(() => expect(views[count].changes.map(flagsOf)).toEqual([["1", "0"]]));
  expect(views.length).toBe(count + 1);
  expect(outputCallback.mock.calls).toEqual([["n1", next], ["n1", back, { ranNothing: true }]]);
});

test("an input taken off after a selection builds the view again, with none of its rows", async () => {
  const back = picked(["0", "1"]);
  const { hook } = await drawn(both(picked(["0", "0"]), INCOME), BARS);
  await act(async () => { hook.rerender({ input: both(back, INCOME) }); });
  const views = vegaMock().__views;
  const count = views.length;

  await act(async () => { hook.rerender({ input: back }); });

  await waitFor(() => expect(views.length).toBe(count + 1));
  expect(views[count].spec.datasets).toBeUndefined();
  expect(views[count].spec.data.values.map((row: any) => row.interacted)).toEqual(["0", "1"]);
});

test("a pick on a mark of the second input is not sent on as a row of the first", async () => {
  // Row 1 of each input is drawn; vega gave them different tuple ids.
  vegaMock().View.scene = {
    items: [
      { datum: { __row_index__: 1, __input__: 0, _vgsid_: 11 } },
      { datum: { __row_index__: 1, __input__: 1, _vgsid_: 21 } },
    ],
  };
  const { view, interactionsCallback } = await drawn(both(POP, INCOME), LAYERED);

  await act(async () => {
    view.listeners.pick("pick", { _vgsid_: [11, 21] });
  });
  const [interactions] = interactionsCallback.mock.calls[interactionsCallback.mock.calls.length - 1];
  expect(interactions.pick.data).toEqual([1]);

  await act(async () => {
    view.listeners.pick("pick", { _vgsid_: [21] });
  });
  const [after] = interactionsCallback.mock.calls[interactionsCallback.mock.calls.length - 1];
  expect(after.pick.data).toEqual([]);
});

describe("what a message to an agent says of a click in it (`liveSelections`)", () => {
  /** What the chart of *spec*, fed *input* on *wired* connections, reports of *value*, its select's, as the flow records it. */
  async function said(input: any, spec: string, value: Record<string, unknown>, wired = 2) {
    resetViewSelections();
    const labels = ["input_0", "input_1"].slice(0, wired).map((name) => ({ name, color: "#8a8f98" }));
    const { view, interactionsCallback } = await drawn(input, spec, labels);
    await act(async () => { view.listeners.pick("pick", value); });
    recordViewSelection("n1", lastReported(interactionsCallback));
    return liveSelections();
  }
  const select = (fields?: string[]) => [{ name: "pick", select: { type: "point", ...(fields ? { fields } : {}) } }];
  const stacked = (fields: string[]) => JSON.stringify({ ...JSON.parse(BARS), data: { name: "inputs" }, params: select(fields) });

  test("in a chart that stacks two inputs, the inputs whose rows hold what was clicked, and all of those rows", async () => {
    expect(await said(both(POP, INCOME), stacked(["label"]), { label: ["b"], vlPoint: { or: [{ label: "b" }] } })).toEqual([
      { node: "n1", field: "label", inputs: [0, 1], rows: 2, keys: ["b"] },
    ]);
    // Told apart by the input's name, a bar is one input's row.
    const bar = { scenario_name: "input_1", label: "b" };
    expect(await said(both(POP, INCOME), stacked(["scenario_name", "label"]), { vlPoint: { or: [bar] } })).toEqual([
      { node: "n1", field: "label", inputs: [1], rows: 1, keys: ["b"] },
    ]);
  });

  test("a Data Pool is one input, whichever of its own its one tab is of", async () => {
    const refs = ["empty", "population"].map((path) => ({ path, dataType: "dataframe" }));
    const pool = { ...POP, filename: "population", gathered: refs };
    const bars = stacked(["scenario_name", "label"]);
    for (const place of [0, 1]) {
      const bar = { scenario_name: `input_${place}`, label: "b" };
      expect(await said(both(pool, INCOME), bars, { vlPoint: { or: [bar] } })).toEqual([
        { node: "n1", field: "label", inputs: [place], rows: 1, keys: ["b"] },
      ]);
    }
  });

  test("a mark clicked by its place is the first input's row", async () => {
    vegaMock().View.scene = { items: [{ datum: { __row_index__: 1, __input__: 0, _vgsid_: 11 } }] };
    expect(await said(both(POP, INCOME), barsWith(select()), { _vgsid_: [11] })).toEqual([
      { node: "n1", field: "label", inputs: [0], rows: 1, keys: ["b"] },
    ]);
  });

  test("a chart with one connection names no input", async () => {
    const line = [{ node: "n1", field: "label", rows: 1, keys: ["b"] }];
    const click = { vlPoint: { or: [{ label: "b" }] } };
    expect(await said(POP, barsWith(select(["label"])), click, 1)).toEqual(line);
    // One output of two tables, as a tuple a node returned: the chart draws the first.
    (fetchData as jest.Mock).mockResolvedValue(both(POP, INCOME));
    expect(await said({ path: "pair", dataType: "outputs" }, barsWith(select(["label"])), click, 1)).toEqual(line);
    // The tabs of a Data Pool, which need not be one to an input the pool takes.
    expect(await said(both(POP, INCOME), barsWith(select(["label"])), click, 1)).toEqual(line);
  });
});

test("a select whose name holds an underscore is heard, and reported under its whole name (#846)", async () => {
  vegaMock().View.signals = ["zip_select", "zip_select_modify"];
  const { view, interactionsCallback } = await drawn(
    POP,
    barsWith([{ name: "zip_select", select: { type: "point", fields: ["label"] } }]),
  );
  expect(view.listeners.zip_select).toEqual(expect.any(Function));

  await act(async () => {
    view.listeners.zip_select("zip_select", { label: ["a"] });
  });
  const reported = lastReported(interactionsCallback);
  expect(Object.keys(reported)).toEqual(["zip_select"]);
  expect(reported.zip_select.priority).toBe(1);
});

test("a select inside a concatenated view is heard through its top-level signal (#846)", async () => {
  // vega keeps `brush_modify` in the concatenated view's own scope: only the
  // signal holding the selection, `brush`, is a top-level one.
  vegaMock().View.signals = ["brush"];
  const encoding = { x: { field: "label", type: "nominal" }, y: { field: "value", type: "quantitative" } };
  const spec = JSON.stringify({
    hconcat: [
      { params: [{ name: "brush", select: { type: "interval" } }], mark: "point", encoding },
      { mark: "bar", encoding },
    ],
  });
  const { view, interactionsCallback } = await drawn(POP, spec);
  expect(view.listeners.brush).toEqual(expect.any(Function));

  await act(async () => {
    view.listeners.brush("brush", { value: [1, 2] });
  });
  expect(lastReported(interactionsCallback).brush).toMatchObject({
    type: "INTERVAL",
    data: { value: [1, 2] },
    priority: 1,
  });
});

test("a point select over fields is reported as the values it picked, and matched by value (#847)", async () => {
  const { view, interactionsCallback } = await drawn(
    POP,
    barsWith([{ name: "pick", select: { type: "point", fields: ["value"] } }]),
  );

  // A select over fields reports their values, not vega's tuple ids: value 2,
  // which is not the position of its row.
  await act(async () => {
    view.listeners.pick("pick", { value: [2] });
  });
  expect(lastReported(interactionsCallback).pick).toMatchObject({ type: "POINT", data: [{ value: 2 }], priority: 1 });

  // As vega reports two points: each field's values, and each point under vlPoint.
  await act(async () => {
    view.listeners.pick("pick", { value: [1, 2], vlPoint: { or: [{ value: 1 }, { value: 2 }] } });
  });
  const picked = lastReported(interactionsCallback).pick;
  expect(picked).toMatchObject({ type: "POINT", data: [{ value: 1 }, { value: 2 }], priority: 1 });

  // Whatever table reads it finds the rows holding those values, in its own order.
  expect(selectIndices(picked, objectRows([{ value: 2 }, { value: 3 }, { value: 1 }]))).toEqual([0, 2]);
});
