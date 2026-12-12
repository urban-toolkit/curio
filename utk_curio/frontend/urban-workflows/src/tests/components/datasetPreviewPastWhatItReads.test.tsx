/**
 * A page of the details' Table Preview past what the preview reads of a
 * dataset's file (a CSV file's first 64 MiB) comes with no rows, marked
 * `unsupported`, in the words of why. It shows those words, and the pages
 * under it stay, so Previous goes back to the pages that show rows. A first
 * page the preview cannot show says why with no pages under it. A page that
 * shows no rows, the first while it loads among them, names no range of
 * them: "Showing no rows of 12" above it, "Showing 0 of 12" by its pages.
 */
const mockPreview = jest.fn();
jest.mock("../../services/datasetCatalog", () => ({
  datasetCatalogApi: { preview: (...args: unknown[]) => mockPreview(...args) },
  DATASET_FORMAT_LABEL: { csv: "CSV" },
}));
jest.mock("../../utils/parsing", () => ({ shortenString: (s: string) => s }));

import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { DatasetTablePreview } from "../../components/datasets/catalog/DatasetTablePreview";

const PAST = "This page lies past the first 64 MiB of the file, as far as a preview reads.";

/** The page the preview answers at *offset*: six rows first, and past them
 *  a page past what the preview reads, as the backend sends one. */
const pageAt = (offset: number) =>
  offset === 0
    ? {
        schema: { fields: [] },
        rows: Array.from({ length: 6 }, (_, index) => ({ city: `City ${index + 1}` })),
        rowLimit: 6,
        offset,
        totalRows: 12,
        truncated: true,
      }
    : {
        schema: { fields: [] },
        rows: [],
        rowLimit: 6,
        offset,
        totalRows: 12,
        truncated: false,
        unsupported: true,
        message: PAST,
      };

/** A CSV dataset whose import counted its 12 rows. */
const DATASET = { id: "cities@1", title: "Cities", format: "csv", origin: "imported", rowCount: 12 } as any;

const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;

beforeEach(() => {
  mockPreview.mockReset();
  mockPreview.mockImplementation((_id: string, options: { offset: number }) => Promise.resolve(pageAt(options.offset)));
});

test("a page past what the preview reads says so, and Previous goes back to the rows", async () => {
  render(<DatasetTablePreview dataset={DATASET} />);
  await screen.findByText("City 1");

  await waitFor(() => expect(button("Page 2").disabled).toBe(false));
  fireEvent.click(button("Page 2"));
  await screen.findByText(PAST);
  expect(screen.queryByText("City 1")).toBeNull();

  await waitFor(() => expect(button("Previous page").disabled).toBe(false));
  fireEvent.click(button("Previous page"));

  await screen.findByText("City 1");
  expect(screen.queryByText(PAST)).toBeNull();
});

test("a page that shows no rows names no range of them", async () => {
  render(<DatasetTablePreview dataset={DATASET} />);
  expect(screen.getByText("Showing no rows of 12")).toBeTruthy();
  await screen.findByText("City 1");
  expect(screen.getByText("Showing rows 1-6 of 12")).toBeTruthy();
  expect(screen.getByText("Showing 1-6 of 12")).toBeTruthy();

  await waitFor(() => expect(button("Page 2").disabled).toBe(false));
  fireEvent.click(button("Page 2"));
  await screen.findByText(PAST);

  expect(screen.getByText("Showing no rows of 12")).toBeTruthy();
  expect(screen.getByText("Showing 0 of 12")).toBeTruthy();
  expect(screen.queryByText(/7-6/)).toBeNull();
});

test("a first page the preview cannot show says why, with no pages under it", async () => {
  const words = "Could not read CSV preview: field larger than field limit (131072)";
  mockPreview.mockResolvedValue({ ...pageAt(6), offset: 0, message: words });

  render(<DatasetTablePreview dataset={DATASET} />);
  await screen.findByText(words);

  expect(screen.queryByRole("button", { name: "Previous page" })).toBeNull();
});
