/**
 * What a select of a chart of several inputs picks, input by input
 * (`utils/references/chartPicks.picksByInput`), over the datasets the chart
 * draws (utils/vegaInput). A select reads what its own plots draw: one input's
 * rows, or every input's stacked, each row of which says whose it is.
 */
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import { VisInteractionType } from "../../constants";
import { picksByInput } from "../../utils/references/chartPicks";
import { injectInputs, prepareVegaInputs } from "../../utils/vegaInput";

const BASE = { scenario: "s-base", name: "Today", color: "#2a9d8f" };
const TALL = { scenario: "s-tall", name: "With the tower", color: "#e76f51" };
const frame = (columns: Record<string, unknown[]>) => ({ dataType: "dataframe", data: columns });
/** Building 10 is taller in the second input, which alone holds building 11. */
const BOTH = {
  dataType: "outputs",
  data: [frame({ building_id: [9, 10], height: [150, 40] }), frame({ building_id: [9, 10, 11], height: [150, 310, 20] })],
};

const pick = { name: "pick", select: { type: "point", fields: ["building_id"] } };
const encoding = { x: { field: "building_id", type: "nominal" }, y: { field: "height", type: "quantitative" } };
/** Every input's rows stacked, a bar each. */
const STACKED = { data: { name: "inputs" }, mark: "bar", params: [pick], encoding };
/** The first input's bars, and the second's points over them. */
const LAYERED = {
  layer: [{ mark: "bar", params: [pick], encoding }, { data: { name: "input_1" }, mark: "point", encoding }],
};
/** A chart of each input, side by side, the second with the select. */
const BESIDE = { hconcat: [{ mark: "bar", encoding }, { data: { name: "input_1" }, mark: "bar", params: [pick], encoding }] };

const point = (...data: unknown[]) => ({ type: VisInteractionType.POINT, data, priority: 1 });

/** Each input *select* picks rows of in a chart of *spec*, with the positions picked. */
async function picked(spec: object, select: { type: string; data: unknown; priority: number }) {
  const drawn = JSON.parse(JSON.stringify(spec));
  const { datasets } = await prepareVegaInputs(BOTH, drawn, [BASE, TALL]);
  injectInputs(drawn, datasets);
  return picksByInput(drawn, datasets, "pick", select)?.map(({ input, picked: rows }) => [input, rows]) ?? null;
}

test.each([
  ["a value two inputs hold", STACKED, point({ building_id: 10 }), [[0, [1]], [1, [1]]]],
  ["a value one input holds", STACKED, point({ building_id: 11 }), [[1, [2]]]],
  ["a value and its scenario's name", STACKED, point({ scenario_name: "With the tower", building_id: 10 }), [[1, [1]]]],
  ["a scenario's name alone", STACKED, point({ scenario_name: "With the tower" }), [[1, [0, 1, 2]]]],
  ["a brush", STACKED, { type: VisInteractionType.INTERVAL, data: { height: [100, 400] }, priority: 1 }, [[0, [0]], [1, [0, 1]]]],
  ["positions, which are the first input's", STACKED, point(1), [[0, [1]]]],
  ["a value in a plot that layers both inputs", LAYERED, point({ building_id: 10 }), [[0, [1]], [1, [1]]]],
  ["a value in the view of the second input", BESIDE, point({ building_id: 10 }), [[1, [1]]]],
  ["a value no row of its input holds", BESIDE, point({ building_id: 99 }), [[1, []]]],
])("%s", async (_name, spec, select, found) => {
  expect(await picked(spec, select)).toEqual(found);
});

test("beside another input, a Data Pool of two tabs is refused, so the chart draws none and no click is told of an input", async () => {
  const pool = { ...BOTH, gathered: ["today", "tall"].map((path) => ({ path, dataType: "dataframe" })) };
  const { datasets, detail } = await prepareVegaInputs({ dataType: "outputs", data: [pool, BOTH.data[1]] }, STACKED, [BASE, TALL]);
  expect(detail).toBe("outputs at position 0 is not a valid input for the 2D Plot (Vega-Lite).");
  expect(picksByInput(STACKED, datasets, "pick", point({ building_id: 10 }))).toBeNull();
});

test("a spec that names no dataset draws the first input, and one with rows of its own none", async () => {
  expect(await picked({ mark: "bar", params: [pick], encoding }, point({ building_id: 10 }))).toEqual([[0, [1]]]);
  const own = { hconcat: [{ mark: "bar", encoding }, { data: { values: [{ building_id: 10 }] }, mark: "bar", params: [pick], encoding }] };
  expect(await picked(own, point({ building_id: 10 }))).toBeNull();
});
