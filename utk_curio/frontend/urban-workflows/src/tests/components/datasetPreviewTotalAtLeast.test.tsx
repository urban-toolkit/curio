/**
 * A CSV file that holds more than the preview reads of it (its first 64 MiB),
 * whose import recorded no row count, a bundle's CSV part among them, totals
 * the rows the preview read and comes marked `totalAtLeast`. The details'
 * Table Preview says its total is at least that many, above its rows and in
 * the pages under them; a total that is not marked reads as it is.
 */
const mockPreview = jest.fn();
jest.mock("../../services/datasetCatalog", () => ({
  datasetCatalogApi: { preview: (...args: unknown[]) => mockPreview(...args) },
  DATASET_FORMAT_LABEL: { csv: "CSV" },
}));
jest.mock("../../utils/parsing", () => ({ shortenString: (s: string) => s }));

import React from "react";
import { render, screen } from "@testing-library/react";
import { DatasetTablePreview } from "../../components/datasets/catalog/DatasetTablePreview";

/** The first page of a CSV file the preview read 812 rows of. */
const FIRST_PAGE = {
  schema: { fields: [] },
  rows: Array.from({ length: 6 }, (_, index) => ({ city: `City ${index + 1}` })),
  rowLimit: 6,
  offset: 0,
  totalRows: 812,
  truncated: true,
};

const CITIES = { id: "cities@1", title: "Cities", format: "csv", origin: "imported" } as any;

beforeEach(() => {
  mockPreview.mockReset();
});

test("a CSV dataset's total past what the preview reads says it is at least the rows read", async () => {
  mockPreview.mockResolvedValue({ ...FIRST_PAGE, totalAtLeast: true });

  render(<DatasetTablePreview dataset={CITIES} />);
  await screen.findByText("City 1");

  expect(screen.getByText("Showing rows 1-6 of at least 812")).toBeTruthy();
  expect(screen.getByText("Showing 1-6 of at least 812")).toBeTruthy();
});

test("a bundle's CSV part past what the preview reads says its total is at least the rows read", async () => {
  mockPreview.mockResolvedValue({
    schema: { fields: [] },
    rows: [],
    rowLimit: 6,
    offset: 0,
    totalRows: 1,
    truncated: false,
    bundle: true,
    parts: [{ label: "Stops", format: "csv", kind: "dataframe", ...FIRST_PAGE, totalAtLeast: true }],
  });

  render(<DatasetTablePreview dataset={{ id: "computed.stops@1", title: "Stops", format: "bundle" } as any} />);
  await screen.findByText("City 1");

  expect(screen.getByText("Showing 1-6 of at least 812")).toBeTruthy();
});

test("a total not marked as the least reads as it is", async () => {
  mockPreview.mockResolvedValue(FIRST_PAGE);

  render(<DatasetTablePreview dataset={CITIES} />);
  await screen.findByText("City 1");

  expect(screen.getByText("Showing rows 1-6 of 812")).toBeTruthy();
  expect(screen.getByText("Showing 1-6 of 812")).toBeTruthy();
});
