import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { AgentDatasetCandidatesCard, rowWarning } from "../../components/agents/content/AgentDatasetCandidatesCard";
import type { AgentDatasetCandidateRow, AgentDatasetCandidatesPart } from "../../services/agents";

/**
 * Step 5.10 of the agent chat plan, item 2: a row must not claim it can be
 * downloaded once its download failed. On dev (ci-reports/lean-chat-dev-1128,
 * side finding 1) the pick of a Hub row downloaded nothing (hub.arcgis.com
 * answered 404), and its card went on offering its Download. The server now
 * serves such a row as its pick recorded it: why its download failed
 * (`acquireError`), and no longer one Curio downloads. Its link is a portal's
 * web page, so the row reads as what it is: a download by hand, with How to
 * get it, and its one warning says why Curio's download failed, not that its
 * dataset id is unconfirmed: its portal confirmed it.
 */

// The dev check's Hub row as the card serves it once its download failed.
const FAILED = {
  name: "Chicago zip code boundary",
  sourceType: "discovery",
  url: "https://hub.arcgis.com/datasets/855a63a958ec4eb9b39b89c11edb1b8a_0/about",
  provider: "AAGOMOH_depaul_edu (ArcGIS Hub Open Data)",
  format: "GeoJSON",
  fit: { score: 93, rationale: "Chicago-specific ZIP boundary polygons: the exact layer the join needs." },
  access: "manual-download",
  accessWhy: "the data URL answered with a web page",
  sourceId: "source.esri.hub-opendata@1",
  resourceId: "855a63a958ec4eb9b39b89c11edb1b8a_0",
  acquireError: "hub.arcgis.com answered 404",
  verification: { status: "verified", httpStatus: 200, contentType: "text/html", webPage: true },
} as AgentDatasetCandidateRow;

// A row of the same card whose download nobody tried: Curio downloads it.
const DOWNLOADS = {
  name: "USA Zip Code Boundaries",
  sourceType: "discovery",
  url: "https://hub.arcgis.com/datasets/8d2012a2016e484dafaac0451f9aea24_0/about",
  provider: "aschwach (ArcGIS Hub Open Data)",
  format: "GeoJSON",
  fit: { score: 58, rationale: "Covers Chicago's ZIP codes, nationwide." },
  access: "manual-download",
  accessWhy: "the data URL answered with a web page",
  sourceId: "source.esri.hub-opendata@1",
  resourceId: "8d2012a2016e484dafaac0451f9aea24_0",
  acquirable: true,
  verification: { status: "verified", httpStatus: 200, contentType: "text/html", webPage: true },
} as AgentDatasetCandidateRow;

const PART = {
  type: "datasetCandidates",
  lanes: { external: [FAILED, DOWNLOADS], catalog: [] },
  laneOrder: ["external"],
  rowOrder: [["external", 0], ["external", 1]],
} as unknown as AgentDatasetCandidatesPart;

/** The row of the card that names *name*. */
const rowOf = (name: string): HTMLElement =>
  screen.getByRole("checkbox", { name: `Select ${name}` }).closest("li") as HTMLElement;

describe("a row whose download failed claims no download", () => {
  it("says why its download failed, as its one warning", () => {
    expect(rowWarning("external", FAILED)).toBe("Download failed: hub.arcgis.com answered 404.");
  });

  it("offers no Download, and How to get it with Import dataset, as a portal download does", () => {
    render(
      <AgentDatasetCandidatesCard
        part={PART}
        nodeLabel="Chicago ZIP boundaries"
        onRecordSelection={jest.fn()}
        onImportDataset={jest.fn()}
      />,
    );
    const row = rowOf(FAILED.name);
    expect(within(row).getByText("Download failed: hub.arcgis.com answered 404.")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Download" })).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "How to get it" }));
    expect(within(row).getByText("Import dataset")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "Portal ↗" })).toHaveAttribute("href", FAILED.url);
    // The row whose download nobody tried keeps its Download, and no warning.
    const downloads = rowOf(DOWNLOADS.name);
    expect(within(downloads).getByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(downloads.querySelectorAll(".warning")).toHaveLength(0);
  });
});
