/**
 * Which selects of a Vega-Lite chart are made in a plot that shows only
 * selected rows (`selectsInFilteredPlots`): a Data Pool sending such a select's
 * own selection back would take the rows it did not pick from under the
 * pointer. In every other form the chart goes on marking the rows it picked.
 */
import { selectsInFilteredPlots } from "../../utils/vegaSelects";

const BRUSH = { name: "brush", select: { type: "interval", encodings: ["x"] } };
const HOVER = { name: "hover", select: { type: "point", on: "pointerover" } };
const ONLY_SELECTED = [{ filter: "datum.interacted === '1'" }];
/** 1 on a selected row, and whether any row is. */
const LIT = { calculate: "datum.interacted === '1' ? 1 : 0", as: "lit" };
const ANY_LIT = { op: "max", field: "lit", as: "any_lit" };
const plot = (more: object = {}) => ({ mark: "point", encoding: { x: { field: "v" } }, ...more });
const filtered = (more: object = {}) => plot({ transform: ONLY_SELECTED, ...more });

test.each<[string, object, string[]]>([
  ["one that filters by the flag", filtered({ params: [BRUSH] }), ["brush"]],
  [
    "one that filters by columns made from it",
    plot({ params: [BRUSH], transform: [LIT, { joinaggregate: [ANY_LIT] }, { filter: "datum.any_lit === 0 || datum['lit'] === 1" }] }),
    ["brush"],
  ],
  [
    "one that filters by a predicate over it",
    plot({ params: [BRUSH], transform: [{ filter: { and: [{ field: "v", gt: 1 }, { not: { field: "interacted", equal: "0" } }] } }] }),
    ["brush"],
  ],
  [
    "one whose every layer is filtered, beside a layer with rows of its own",
    { layer: [filtered({ params: [BRUSH] }), filtered(), plot({ data: { values: [{ v: 1 }] } })] },
    ["brush"],
  ],
  ["one below the filter", { transform: ONLY_SELECTED, layer: [plot({ params: [HOVER] }), plot()] }, ["hover"]],
  ["one that filters an input it names", { vconcat: [filtered({ data: { name: "input_1" }, params: [BRUSH] })] }, ["brush"]],
  ["a repeated one", { repeat: { column: ["v", "w"] }, spec: filtered({ params: [BRUSH] }) }, ["brush"]],
  ["the detail alone, beside an overview of every row", { hconcat: [plot({ params: [BRUSH] }), filtered({ params: [HOVER] })] }, ["hover"]],
])("a select is made in a filtered plot: %s", (_, spec, selects) => {
  expect([...selectsInFilteredPlots(spec)]).toEqual(selects);
});

test.each<[string, object]>([
  [
    "one that colors its rows by the flag",
    plot({ params: [BRUSH], encoding: { color: { condition: { test: "datum.interacted === '1'", value: "red" }, value: "grey" } } }),
  ],
  ["one that draws every row under a filtered layer", { layer: [plot({ params: [BRUSH] }), filtered()] }],
  [
    "one that stacks its rows by whether they are selected",
    plot({ params: [BRUSH], transform: [LIT, { aggregate: [{ op: "count", as: "rows" }], groupby: ["k", "lit"] }] }),
  ],
  ["one beside a filtered plot", { hconcat: [plot({ params: [BRUSH] }), filtered()] }],
  [
    "one that filters by a column not made from the flag",
    plot({
      params: [BRUSH],
      transform: [LIT, { joinaggregate: [ANY_LIT, { op: "mean", field: "v", as: "mean_v" }] }, { filter: "datum.v > datum.mean_v" }],
    }),
  ],
  ["two plots, one of every row, below the select", { params: [BRUSH], hconcat: [filtered(), plot()] }],
  ["one that names an input, below a filter of another's rows", { transform: ONLY_SELECTED, hconcat: [plot({ data: { name: "input_1" }, params: [BRUSH] })] }],
  ["one that filters by its own select", plot({ params: [BRUSH], transform: [{ filter: { param: "brush" } }] })],
])("a select is not: %s", (_, spec) => {
  expect([...selectsInFilteredPlots(spec)]).toEqual([]);
});
