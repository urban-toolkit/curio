/**
 * The pages under a table's preview, in the Data Catalog's details and in each
 * part of a bundle. Previous and Next show only - and +, so hovering each says
 * the name a screen reader hears.
 */
import React from "react";
import { render, screen } from "@testing-library/react";

import { PreviewPagination } from "../../components/datasets/catalog/PreviewPagination";
import { getByTooltip } from "../_support/tooltips";

test("Previous and Next say on hover what they do, as they say it to a screen reader", () => {
  render(
    <PreviewPagination page={2} totalPages={3} totalRows={30} startRow={11} endRow={20} onPageChange={jest.fn()} />,
  );
  expect(getByTooltip(document.body, "Previous page")).toBe(screen.getByRole("button", { name: "Previous page" }));
  expect(getByTooltip(document.body, "Next page")).toBe(screen.getByRole("button", { name: "Next page" }));
});
