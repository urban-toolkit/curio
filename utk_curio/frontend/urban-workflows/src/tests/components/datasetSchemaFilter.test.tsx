/**
 * The Schema tab's box finds a field by the words typed in it, as every search
 * the page answers itself does (contracts/textMatch.ts): "zip code" finds
 * `zip_code`, which the whole of it as one phrase did not.
 */
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";

import { DatasetSchemaPanel } from "../../components/datasets/catalog/DatasetSchemaPanel";

const FIELDS = ["zip_code", "code_violations", "geometry"];

/** The fields the tab lists once *typed* is in its box. */
function listed(typed: string): string[] {
  fireEvent.change(screen.getByPlaceholderText("Filter fields..."), { target: { value: typed } });
  return FIELDS.filter((name) => screen.queryByText(name) !== null);
}

beforeEach(() => {
  render(
    <DatasetSchemaPanel
      schema={{
        fields: FIELDS.map((name) => ({ name, type: "string" })),
        fetching: false,
        unsupportedMessage: null,
      }}
    />,
  );
});

test("a field is found by its words, in any order", () => {
  expect(listed("zip code")).toEqual(["zip_code"]);
  expect(listed("code ZIP")).toEqual(["zip_code"]);
});

test("one word finds every field that says it, and no words every field", () => {
  expect(listed("code")).toEqual(["zip_code", "code_violations"]);
  expect(listed("  ")).toEqual(FIELDS);
});

test("a word no field says finds none, and the tab says so", () => {
  expect(listed("zip crime")).toEqual([]);
  expect(screen.getByText("No fields match the current filter.")).toBeInTheDocument();
});
