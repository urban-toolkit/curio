/**
 * Which brushes of a Vega-Lite chart are made in a plot that shows only
 * selected rows (`brushesInFilteredPlots`): a Data Pool sending such a brush's
 * own selection back would take the rows it has yet to reach from under the
 * pointer. Every other select marks the rows it picked in its own chart too.
 */
import { brushesInFilteredPlots, showsSelectedRows } from "../../utils/vegaSelects";

const BRUSH = { name: "brush", select: { type: "interval", encodings: ["x"] } };
const DETAIL = { name: "detail", select: "interval" };
const CLICK = { name: "click", select: { type: "point", fields: ["k"] } };
const ONLY_SELECTED = [{ filter: "datum.interacted === '1'" }];
/** 1 on a selected row, and whether any row is. */
const LIT = { calculate: "datum.interacted === '1' ? 1 : 0", as: "lit" };
const ANY_LIT = { op: "max", field: "lit", as: "any_lit" };
const plot = (more: object = {}) => ({ mark: "point", encoding: { x: { field: "v" } }, ...more });
const filtered = (more: object = {}) => plot({ transform: ONLY_SELECTED, ...more });

test.each<[string, object, string[]]>([
  ["one that filters by the flag", filtered({ params: [BRUSH] }), ["brush"]],
  ["one that is clicked too, whose click is none", filtered({ params: [CLICK, BRUSH] }), ["brush"]],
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
  ["one below the filter", { transform: ONLY_SELECTED, layer: [plot({ params: [DETAIL] }), plot()] }, ["detail"]],
  ["one that filters an input it names", { vconcat: [filtered({ data: { name: "input_1" }, params: [BRUSH] })] }, ["brush"]],
  ["a repeated one", { repeat: { column: ["v", "w"] }, spec: filtered({ params: [BRUSH] }) }, ["brush"]],
  ["the detail alone, beside an overview of every row", { hconcat: [plot({ params: [BRUSH] }), filtered({ params: [DETAIL] })] }, ["detail"]],
])("a brush is made in a filtered plot: %s", (_, spec, brushes) => {
  expect([...brushesInFilteredPlots(spec)]).toEqual(brushes);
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
  ["two plots, one of every row, below the brush", { params: [BRUSH], hconcat: [filtered(), plot()] }],
  ["one that names an input, below a filter of another's rows", { transform: ONLY_SELECTED, hconcat: [plot({ data: { name: "input_1" }, params: [BRUSH] })] }],
  ["one that filters by its own brush", plot({ params: [BRUSH], transform: [{ filter: { param: "brush" } }] })],
])("a brush is not: %s", (_, spec) => {
  expect([...brushesInFilteredPlots(spec)]).toEqual([]);
});

test.each<[string, object, boolean]>([
  ["those of one that shows the selected ones alone", filtered(), true],
  [
    "those of one with a plot that does, by a column made from the flag above it",
    { transform: [LIT], vconcat: [plot(), { facet: { row: { field: "k" } }, spec: plot({ transform: [{ filter: "datum.lit" }] }) }] },
    true,
  ],
  [
    "not those of one that colors them by the flag",
    plot({ encoding: { color: { condition: { test: "datum.interacted === '1'", value: "red" }, value: "grey" } } }),
    false,
  ],
  ["nor of one that filters them by another column", plot({ transform: [LIT, { filter: "datum.v > 1" }] }), false],
])("a selection changes the rows a chart draws: %s", (_, spec, changes) => {
  expect(showsSelectedRows(spec)).toBe(changes);
});

// Linked straight to another view, a chart gets its own selections back but
// these (`selectsForOthers`): a click in a filtered plot would leave the
// clicked row alone, with no other to click, and a zoom would light every row
// in view.
const ZOOM = { name: "zoom", select: "interval", bind: "scales" };
const HOVER = { name: "hover", select: { type: "point", on: "pointerover", clear: "pointerout" } };

test.each<[string, object, string[]]>([
  ["each made in a filtered plot, a click and a hover too", filtered({ params: [CLICK, BRUSH, HOVER] }), ["brush", "click", "hover"]],
  ["a zoom, in any plot", plot({ params: [CLICK, ZOOM, BRUSH] }), ["zoom"]],
  [
    "a zoom above the plots, and a click in the filtered one of them",
    { params: [ZOOM], hconcat: [plot({ params: [BRUSH] }), filtered({ params: [CLICK] })] },
    ["click", "zoom"],
  ],
  ["none of a chart that draws every row, one bound to its legend among them", plot({ params: [BRUSH, { ...CLICK, bind: "legend" }] }), []],
])("the selects a chart leaves to the views linked to it: %s", (_, spec, selects) => {
  const { selectsForOthers } = require("../../utils/vegaSelects");
  expect([...selectsForOthers(spec)].sort()).toEqual(selects);
});
