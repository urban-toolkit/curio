/**
 * The Data Catalog's previews of a saved output read a duration column in
 * words, as a node's table does (utils/durationText): the preview names each
 * column's pandas dtype (`dtypes`), and a trip time's counts of its unit,
 * `timedelta64[us]`, read `25 min 30 s`, each cell's tooltip the count and its
 * unit. An int64 column of the same numbers stays numbers.
 *
 * - The details' Table Preview (DatasetTablePreview), and a bundle's part in
 *   it (DatasetBundlePreview).
 * - The catalog drawer's preview of the first rows (DataCatalogGeoPreview).
 * - The details' Schema tab (DatasetSchemaPanel), which names the column's
 *   type with its unit, `duration[us]`, as the preview infers it.
 */
const mockPreview = jest.fn();
jest.mock("../../services/datasetCatalog", () => ({
  datasetCatalogApi: { preview: (...args: unknown[]) => mockPreview(...args) },
  DATASET_FORMAT_LABEL: { parquet: "Parquet" },
}));

import React from "react";
import { render, screen } from "@testing-library/react";
import { DatasetTablePreview } from "../../components/datasets/catalog/DatasetTablePreview";
import { DatasetBundlePreview } from "../../components/datasets/catalog/DatasetBundlePreview";
import { DataCatalogGeoPreview } from "../../pages/dataCatalog/DataCatalogGeoPreview";
import { DatasetSchemaPanel } from "../../components/datasets/catalog/DatasetSchemaPanel";
import { getByTooltip } from "../_support/tooltips";

/** A saved output's trip table, as the preview sends its page. */
const ROWS = [
  { trip: 1, trip_time: 1530000000, counted: 1530000000 },
  { trip: 2, trip_time: 3660000000, counted: 3660000000 },
  { trip: 3, trip_time: null, counted: null },
];
const DTYPES = { trip: "int64", trip_time: "timedelta64[us]", counted: "int64" };
const PAGE = {
  schema: { fields: [] },
  rows: ROWS,
  dtypes: DTYPES,
  rowLimit: 6,
  offset: 0,
  totalRows: 3,
  truncated: false,
};

/** The saved output, as the catalog lists it. */
const DATASET = {
  id: "computed.flow.trips@1",
  title: "Trips",
  format: "parquet",
  origin: "computed",
  rowCount: 3,
} as any;

/** Each body row's cells, as [text, tooltip]. */
const cellsOf = (container: HTMLElement) =>
  Array.from(container.querySelectorAll("tbody tr")).map((tr) =>
    Array.from(tr.querySelectorAll("td")).map((td) => [td.textContent, td.getAttribute("data-tooltip")]),
  );

const TRIP_CELLS = [
  [["1", null], ["25 min 30 s", "1530000000 microseconds"], ["1530000000", null]],
  [["2", null], ["1 h 1 min", "3660000000 microseconds"], ["3660000000", null]],
  [["3", null], ["null", null], ["null", null]],
];

beforeEach(() => {
  mockPreview.mockReset();
  mockPreview.mockResolvedValue(PAGE);
});

test("the details' Table Preview: a timedelta64[us] column reads in words with its count in the tooltip, an int64 column stays a number", async () => {
  const { container } = render(<DatasetTablePreview dataset={DATASET} />);
  await screen.findByText("25 min 30 s");
  expect(cellsOf(container)).toEqual(TRIP_CELLS);
});

test("a bundle's part reads its duration column in words too", () => {
  const preview = {
    ...PAGE,
    rows: [],
    bundle: true,
    parts: [{ label: "Trips", format: "parquet", ...PAGE }],
  } as any;
  const { container } = render(<DatasetBundlePreview preview={preview} datasetId={DATASET.id} />);
  expect(cellsOf(container)).toEqual(TRIP_CELLS);
});

test("the drawer's preview: the words in the cell, the count in its tooltip", async () => {
  const { container } = render(<DataCatalogGeoPreview dataset={DATASET} />);
  await screen.findByText("25 min 30 s");
  const rows = cellsOf(container);
  // trip, trip_time, counted: a cell that is no duration says its own text on hover.
  expect(rows[0]).toEqual([["1", "1"], ["25 min 30 s", "1530000000 microseconds"], ["1530000000", "1530000000"]]);
  expect(rows[1]).toEqual([["2", "2"], ["1 h 1 min", "3660000000 microseconds"], ["3660000000", "3660000000"]]);
  const [, missing] = rows[2];
  expect(missing[1]).toBe(missing[0]);
});

test("the drawer's preview: a cell that shows only the start of a text says it whole in its tooltip", async () => {
  const observation = "The north sidewalk has no line for about 60 m from the corner, where street trees cover it.";
  mockPreview.mockResolvedValue({ ...PAGE, rows: [{ observation }], dtypes: {} });
  const { container } = render(<DataCatalogGeoPreview dataset={DATASET} />);
  await screen.findByText("The north sidewal…");
  expect(cellsOf(container)).toEqual([[["The north sidewal…", observation]]]);
});

test("the Schema tab names a duration column's type with its unit as written, and marks it a number", () => {
  const { container } = render(
    <DatasetSchemaPanel
      schema={{
        fields: [
          { name: "trip", type: "integer", nullable: false, sample: 1 },
          { name: "trip_time", type: "duration[us]", nullable: true, sample: 1530000000 },
        ],
        fetching: false,
        unsupportedMessage: null,
      }}
    />,
  );
  /** A field's row: its icon and its type, as the tab shows them. */
  const typeOf = (name: string) => {
    const row = getByTooltip(container, name).closest(".fieldRow") as HTMLElement;
    return [row.querySelector(".typeIcon")?.textContent, row.querySelector(".typeCell")?.textContent];
  };
  expect(typeOf("trip")).toEqual(["#", "INTEGER"]);
  // The unit in its own case: `US` would read as another word.
  expect(typeOf("trip_time")).toEqual(["#", "DURATION[us]"]);
});
