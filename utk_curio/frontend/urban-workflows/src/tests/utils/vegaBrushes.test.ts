/**
 * @jest-environment node
 */
/**
 * A Vega-Lite brush stays on its data while its axis moves (utils/vegaBrushes,
 * #1329). vega-lite reads a brush's data back off its pixels at every move of
 * its axis, so a chart that was resized, or got new rows, said its selection
 * again though nobody brushed, and one over categories lost it.
 *
 * Each chart is compiled by the vega-lite the app bundles, held, and run by its
 * vega with no renderer, then brushed by the signals a drag sets. A vega-lite
 * that compiles a brush in another form fails here. It runs in Node's
 * environment, as components/tooltip/vegaNearestTooltip.test.ts does.
 */
import * as path from "path";
import { holdBrushes } from "../../utils/vegaBrushes";

// vega-lite's build asks for vega, whose package entry is an ES module, which
// Jest does not load: vega's UMD build is the same vega as CommonJS.
jest.mock("vega", () => require(require("path").resolve(__dirname, "../../../node_modules/vega/build/vega.js")), {
  virtual: true,
});

const vegaLite = require(path.resolve(__dirname, "../../../node_modules/vega-lite/build/vega-lite.min.js"));
const vega = require("vega");

type Row = { v: number; w: number; k: string; f: string; t: number; lon: number; lat: number };

/** Twelve rows: a number, a day, and one of six categories, two rows each. Made anew each time: vega numbers the rows it is handed. */
const rows = (): Row[] =>
  Array.from({ length: 12 }, (_, i) => ({
    v: i, w: (i * 7) % 12, k: "abcdef"[Math.floor(i / 2)], f: "xy"[i % 2], t: Date.UTC(2026, 0, 1 + i), lon: i, lat: i,
  }));
/** Other rows for the same chart: none of the category a, and every number and day twice as far out, so each axis moves. */
const otherRows = () =>
  rows().filter((row) => row.k !== "a").map((row) => ({ ...row, v: row.v * 2, t: Date.UTC(2026, 0, 1 + row.v * 2) }));

const BRUSH = [{ name: "brush", select: { type: "interval", encodings: ["x"] } }];
const V = { field: "v", type: "quantitative" };
const W = { field: "w", type: "quantitative" };
const K = { field: "k", type: "nominal" };
const COUNT = { aggregate: "count" };
const NUMBERS = { params: BRUSH, mark: "point", encoding: { x: V, y: W } };
const BARS = { params: BRUSH, mark: "bar", encoding: { x: K, y: COUNT } };

const compiled = (spec: object) =>
  vegaLite.compile({ data: { name: "rows", values: rows() }, width: 300, height: 200, ...spec }).spec;

/** What a brush holds of an axis, each number or date as a number, rounded. */
const rounded = (data: unknown[]) =>
  data.map((value) => (typeof value === "string" ? value : Math.round(Number(value) * 1000) / 1000));

/** The chart *spec* drawn, its brushes held on their data, or left as vega-lite compiles them. */
async function drawn(spec: object, { held = true } = {}) {
  const made = compiled(spec);
  const brushes = held ? holdBrushes(vega, made) : null;
  const view = new vega.View(vega.parse(made), { renderer: "none", logLevel: vega.Error });
  await view.runAsync();
  const said: Array<{ says: any; tookOff: boolean }> = [];
  view.addSignalListener("brush", (_name: string, value: unknown) => {
    said.push({ says: JSON.parse(JSON.stringify(value)), tookOff: brushes?.tookOff("brush") ?? false });
  });
  // The signals of the view the brush is in: the chart's own, or its first view's or facet's.
  const signals = () => {
    const found: any[] = [];
    const walk = (scope: any) => {
      if (Object.prototype.hasOwnProperty.call(scope.signals, "brush_x")) found.push(scope.signals);
      for (const inner of scope.subcontext ?? []) if (inner) walk(inner);
    };
    walk(view._runtime);
    return found[0];
  };
  return {
    view,
    /** What the chart said its selection is, since it was last asked. */
    news: () => said.splice(0),
    /** A drag over the pixels *from* to *to* of the x axis, or, from 0 to 0, a double click, which clears the brush. */
    drag: async (from: number, to: number) => {
      view.update(signals().brush_x, [from, to]);
      await view.runAsync();
    },
    /** New rows reach the chart. */
    feed: async (fresh: Row[]) => {
      await view.change("rows", vega.changeset().remove(() => true).insert(fresh)).runAsync();
    },
    /** What the brush holds of its axis. */
    held: () => Object.values(JSON.parse(JSON.stringify(view.signal("brush"))))[0] as unknown[],
    /** What is under the brush on the chart, on the axis of the scale *axis*. */
    under: (axis = "x") => view.scale(axis).invertRange(signals().brush_x.value),
  };
}

describe("a brush whose axis moves stays on its data, and the chart says nothing", () => {
  test.each([
    ["on a number axis", NUMBERS, "x"],
    ["on an axis of time", { params: BRUSH, mark: "point", encoding: { x: { field: "t", type: "temporal" }, y: W } }, "x"],
    ["in one layer of several", { layer: [NUMBERS, { mark: "line", encoding: { x: V, y: W } }] }, "x"],
    ["in one of two charts side by side", { hconcat: [NUMBERS, { mark: "point", encoding: { x: V, y: W } }] }, "concat_0_x"],
    ["in a facet", { ...NUMBERS, encoding: { x: V, y: W, column: { field: "f" } } }, "x"],
    ["over bars by category", BARS, "x"],
    ["over points by category", { params: BRUSH, mark: "point", encoding: { x: K, y: W } }, "x"],
    ["over bars by category in a facet", { ...BARS, encoding: { x: K, y: COUNT, row: { field: "f" } } }, "x"],
  ])("%s", async (_, spec, axis) => {
    const chart = await drawn(spec);
    await chart.drag(70, 190);
    expect(chart.news()).toHaveLength(1);
    const brushed = chart.held();
    expect(rounded(chart.under(axis))).toEqual(rounded(brushed));

    await chart.feed(otherRows());

    expect(chart.news()).toEqual([]);
    expect(chart.held()).toEqual(brushed);
    expect(rounded(chart.under(axis))).toEqual(rounded(brushed));
  });

  test.each([
    ["on a number axis", NUMBERS],
    ["over bars by category", BARS],
  ])("resized, %s", async (_, spec) => {
    const chart = await drawn(spec);
    await chart.drag(70, 190);
    chart.news();
    const brushed = chart.held();

    await chart.view.width(420).runAsync();
    await chart.view.width(230).runAsync();

    expect(chart.news()).toEqual([]);
    expect(chart.held()).toEqual(brushed);
    expect(rounded(chart.under())).toEqual(rounded(brushed));
  });

  test("on both axes, each on its own", async () => {
    const chart = await drawn({ ...NUMBERS, params: [{ name: "brush", select: "interval" }] });
    await chart.view.signal("brush_y", [60, 150]).signal("brush_x", [70, 190]).runAsync();
    expect(chart.news()).toHaveLength(1);
    const before = JSON.stringify(chart.view.signal("brush"));

    await chart.view.width(420).height(100).runAsync();

    expect(chart.news()).toEqual([]);
    expect(JSON.stringify(chart.view.signal("brush"))).toBe(before);
    expect(chart.view.signal("brush_x")[0]).toBeCloseTo(98);
    expect(chart.view.signal("brush_y")[1]).toBeCloseTo(75);
  });

  test("while the axis shows no rows, and once it has some again", async () => {
    const chart = await drawn(NUMBERS);
    await chart.drag(70, 190);
    chart.news();
    const brushed = chart.held();

    await chart.feed([]);
    expect(chart.held()).toEqual(brushed);
    await chart.feed(rows());

    expect(chart.news()).toEqual([]);
    expect(rounded(chart.under())).toEqual(rounded(brushed));
  });

  // What holdBrushes is for: vega-lite's own brush.
  test("guard: vega-lite's own says itself again on a number axis, and is gone from categories", async () => {
    const numbers = await drawn(NUMBERS, { held: false });
    await numbers.drag(70, 190);
    numbers.news();
    await numbers.feed(otherRows());
    expect(numbers.news()).toHaveLength(1);

    const bars = await drawn(BARS, { held: false });
    await bars.drag(70, 190);
    bars.news();
    await bars.feed(otherRows());
    expect(bars.news()).toEqual([{ says: {}, tookOff: false }]);
  });
});

describe("a brush over categories, as new rows change which the axis shows", () => {
  test("covers those of its own shown side by side, and holds them all", async () => {
    const chart = await drawn(BARS);
    await chart.drag(70, 190);
    expect(chart.news()).toEqual([{ says: { k: ["b", "c", "d"] }, tookOff: false }]);

    await chart.feed(rows().filter((row) => row.k !== "d"));
    expect(chart.under()).toEqual(["b", "c"]);

    // Another category between b and c: nowhere on the chart, and still held.
    await chart.feed(rows().map((row) => (row.k === "a" ? { ...row, k: "bb" } : row)));
    expect(chart.view.signal("brush_x")).toEqual([0, 0]);

    await chart.feed(rows());
    expect(chart.under()).toEqual(["b", "c", "d"]);
    expect(chart.held()).toEqual(["b", "c", "d"]);
    expect(chart.news()).toEqual([]);
  });

  test("is taken off by an axis that shows none of them, which is said once, as its axis' doing", async () => {
    const chart = await drawn(BARS);
    await chart.drag(70, 190);
    chart.news();

    await chart.feed(rows().map((row) => ({ ...row, k: row.k.toUpperCase() })));
    expect(chart.news()).toEqual([{ says: {}, tookOff: true }]);

    // Its categories shown again bring nothing back, and the next brush is a person's.
    await chart.feed(rows());
    expect(chart.news()).toEqual([]);
    await chart.drag(20, 90);
    expect(chart.news()).toEqual([{ says: { k: ["a", "b"] }, tookOff: false }]);
  });
});

test("a drag after its axis moved is read off its pixels, and a double click clears the brush", async () => {
  const chart = await drawn(NUMBERS);
  await chart.drag(70, 190);
  await chart.feed(otherRows());
  chart.news();

  await chart.drag(20, 90);
  const [{ says }] = chart.news();
  expect(rounded(says.v)).toEqual(rounded(chart.view.scale("x").invertRange([20, 90])));

  await chart.drag(0, 0);
  expect(chart.news()).toEqual([{ says: {}, tookOff: false }]);
});

test("a view built anew draws the brush from its data and from what puts its pixels over it", () => {
  const brushes = holdBrushes(vega, compiled({ ...NUMBERS, params: [{ name: "brush", select: "interval" }] }));
  expect([...brushes.drawnFrom].sort()).toEqual(["brush_scale_trigger", "brush_v", "brush_w"]);
  expect([...brushes.pixels].sort()).toEqual(["brush_x", "brush_y"]);
});

test.each([
  ["a select that zooms its axes", { ...NUMBERS, params: [{ name: "brush", select: "interval", bind: "scales" }] }],
  ["a click", { ...NUMBERS, params: [{ name: "brush", select: "point" }] }],
  ["a brush over a map", {
    params: [{ name: "brush", select: "interval" }],
    projection: { type: "mercator" },
    mark: "point",
    encoding: { longitude: { field: "lon", type: "quantitative" }, latitude: { field: "lat", type: "quantitative" } },
  }],
])("%s is left as vega-lite compiled it", (_, spec) => {
  const made = compiled(spec);
  const brushes = holdBrushes(vega, made);
  expect(brushes.pixels.size).toBe(0);
  expect(brushes.drawnFrom.size).toBe(0);
  expect(made).toEqual(compiled(spec));
});
