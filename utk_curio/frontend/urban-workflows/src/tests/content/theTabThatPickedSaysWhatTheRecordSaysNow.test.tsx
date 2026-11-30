import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";

import { AgentDatasetCandidatesCard } from "../../components/agents/content/AgentDatasetCandidatesCard";
import type {
  AgentDatasetCandidateRow,
  AgentDatasetCandidatesPart,
  AgentDatasetSelection,
  AgentDatasetSourceRecord,
} from "../../services/agents";

/**
 * Step 5.20 of the agent chat plan, item 1: a pick whose download outlasts
 * the confirmation's wait waits for it, and when that download then fails,
 * the server settles the pick as it settles one that failed within the wait
 * (#1670): the record waits for another pick and says why (its `next`), which
 * every tab's card says. The tab that made the pick still held the pick's
 * answer, which said the row was downloading, and its card went on saying so
 * under a row that said its download failed.
 */

const ROW = {
  name: "Chicago zip code boundary",
  sourceType: "discovery",
  url: "https://hub.arcgis.com/datasets/855a63a958ec4eb9b39b89c11edb1b8a_0/about",
  provider: "AAGOMOH_depaul_edu (ArcGIS Hub Open Data)",
  format: "GeoJSON",
  access: "manual-download",
  accessWhy: "the data URL answered with a web page",
  sourceId: "source.esri.hub-opendata@1",
  resourceId: "855a63a958ec4eb9b39b89c11edb1b8a_0",
  acquirable: true,
  verification: { status: "verified", httpStatus: 200, contentType: "text/html", webPage: true },
} as AgentDatasetCandidateRow;

const FAILED_ROW = { ...ROW, acquirable: undefined, acquireError: "hub.arcgis.com answered 404" } as AgentDatasetCandidateRow;

const partOf = (row: AgentDatasetCandidateRow): AgentDatasetCandidatesPart =>
  ({
    type: "datasetCandidates",
    discoveryId: "card-1",
    lanes: { external: [row], catalog: [] },
    laneOrder: ["external"],
    rowOrder: [["external", 0]],
  }) as unknown as AgentDatasetCandidatesPart;

const PICKED_AT = "2026-11-30T15:00:00Z";
const DOWNLOADING =
  "Chicago zip code boundary is downloading into your Data Catalog; once it lands, press Resume in the Dataflow " +
  "Builder's chat, or Build & validate plan when the plan's line holds no Resume, to build the loader";
const FAILED_NEXT = "The download of Chicago zip code boundary failed: hub.arcgis.com answered 404. Pick another row.";

// The pick's answer: the row is downloading, recorded at PICKED_AT.
const ANSWER = {
  attachmentId: "finder-1",
  nodeId: "node-1",
  status: "awaiting-install",
  recordedAt: PICKED_AT,
  picks: [{ name: ROW.name, sourceType: "catalog", installed: false, provider: ROW.provider } as AgentDatasetCandidateRow],
  delegated: { status: "acquiring", reason: DOWNLOADING },
} as AgentDatasetSelection;

const card = (record: AgentDatasetSourceRecord, waitsForPick: boolean, row: AgentDatasetCandidateRow, onRecord: jest.Mock) => (
  <AgentDatasetCandidatesCard
    part={partOf(row)}
    discoveryId="card-1"
    nodeLabel="Chicago ZIP boundaries"
    record={record}
    waitsForPick={waitsForPick}
    onRecordSelection={onRecord}
    onImportDataset={jest.fn()}
  />
);

describe("the tab that picked says what the record says now", () => {
  it("says why the download failed once the server recorded it, not that the row is downloading", async () => {
    const onRecord = jest.fn().mockResolvedValue(ANSWER);
    const offered = {
      status: "candidates-pending",
      candidates: 1,
      discoveryId: "card-1",
      recordedAt: "2026-11-30T14:59:00Z",
    } as AgentDatasetSourceRecord;
    const view = render(card(offered, true, ROW, onRecord));
    fireEvent.click(screen.getByRole("checkbox", { name: `Select ${ROW.name}` }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Use this source" }));
    });
    // Until its record says so, the tab says what the pick answered.
    expect(screen.getByText(`Source recorded for Chicago ZIP boundaries. ${DOWNLOADING}.`)).toBeInTheDocument();
    // Every tab: the pick's record, the row downloading.
    const downloading = {
      status: "awaiting-install",
      discoveryId: "card-1",
      pickedFrom: "card-1",
      recordedAt: PICKED_AT,
      picks: ANSWER.picks,
      next: "It is downloading into the Data Catalog.",
    } as AgentDatasetSourceRecord;
    view.rerender(card(downloading, false, ROW, onRecord));
    // The download failed after the confirmation's wait, and the server
    // settled the pick: the node waits for another pick, and says why.
    const failed = {
      status: "candidates-pending",
      discoveryId: "card-1",
      pickedFrom: "card-1",
      recordedAt: "2026-11-30T15:00:41Z",
      picks: [FAILED_ROW],
      next: FAILED_NEXT,
    } as AgentDatasetSourceRecord;
    view.rerender(card(failed, true, FAILED_ROW, onRecord));
    expect(screen.getByText(FAILED_NEXT)).toBeInTheDocument();
    expect(screen.queryByText(/is downloading into your Data Catalog/)).toBeNull();
    expect(screen.getByRole("button", { name: "Use this source" })).toBeInTheDocument();
  });
});
