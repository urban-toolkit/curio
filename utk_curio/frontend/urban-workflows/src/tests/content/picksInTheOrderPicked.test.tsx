/**
 * Step 5.28 of the agent chat plan, item 3: a pick of several rows on a
 * candidates card goes to the server in the order the rows were picked.
 *
 * The server names the picks on the loader in that order: with as many picks
 * as Data widgets that held what sent the loader to its card, the first pick
 * goes to the first of them, the second to the second
 * (`dataset_resolution.name_the_pick`). The card sent its catalog rows first,
 * then its external ones, each lane in the card's order, whatever order the
 * person ticked them in, so which widget took which dataset was the card's
 * choice and not the person's. The message a tick writes into the chat names
 * the rows in that order too (step 5.30).
 */
import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";

import { AgentDatasetCandidatesCard } from "../../components/agents/content/AgentDatasetCandidatesCard";
import type { AgentDatasetCandidatesPart } from "../../services/agents";

const PART: AgentDatasetCandidatesPart = {
  type: "datasetCandidates",
  lanes: {
    external: [
      {
        name: "NOAA Climate Data API",
        sourceType: "api",
        url: "https://api.noaa.gov",
        fit: { score: 90, rationale: "direct match" },
      },
    ],
    catalog: [
      { name: "Cities", sourceType: "catalog", datasetId: "imported.abc@1", installed: true },
      { name: "Roads", sourceType: "catalog", datasetId: "imported.def@1", installed: true },
    ],
  },
};

const RECORDED = { attachmentId: "att-df", nodeId: "n1", status: "resolved", picks: [] };

function tick(name: string) {
  fireEvent.click(screen.getByRole("checkbox", { name: `Select ${name}` }));
}

async function useThisSource() {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: /Use this source/ }));
  });
}

describe("A pick of several rows on a candidates card", () => {
  it("sends its rows in the order the person picked them, across both lanes", async () => {
    const onRecordSelection = jest.fn().mockResolvedValue(RECORDED);
    render(<AgentDatasetCandidatesCard part={PART} onRecordSelection={onRecordSelection} />);
    tick("Roads");
    tick("NOAA Climate Data API");
    tick("Cities");
    await useThisSource();
    expect(onRecordSelection).toHaveBeenCalledWith([
      { lane: "catalog", key: "imported.def@1" },
      { lane: "external", key: "https://api.noaa.gov" },
      { lane: "catalog", key: "imported.abc@1" },
    ]);
  });

  it("puts a row unticked and ticked again after the rows picked before it", async () => {
    const onRecordSelection = jest.fn().mockResolvedValue(RECORDED);
    render(<AgentDatasetCandidatesCard part={PART} onRecordSelection={onRecordSelection} />);
    tick("Cities");
    tick("Roads");
    tick("Cities");
    tick("Cities");
    await useThisSource();
    expect(onRecordSelection).toHaveBeenCalledWith([
      { lane: "catalog", key: "imported.def@1" },
      { lane: "catalog", key: "imported.abc@1" },
    ]);
  });

  // Step 5.30, from #1687's review: the message a tick writes into the chat
  // named the rows in the card's order while the pick sends them in the order
  // they were ticked. Both read the ticks one way.
  it.each([
    ["finder", "Confirm my selection. Install from the Data Catalog: Roads (imported.def@1), Cities (imported.abc@1)."],
    ["builder", "Build the data-loading node. Load from the Data Catalog: Roads (imported.def@1), Cities (imported.abc@1)."],
  ] as const)("writes the rows into the %s chat's message in the order the person picked them", (variant, message) => {
    const onComposePrompt = jest.fn();
    const onRecordSelection = jest.fn().mockResolvedValue(RECORDED);
    render(
      <AgentDatasetCandidatesCard
        part={PART}
        onComposePrompt={onComposePrompt}
        onRecordSelection={onRecordSelection}
        variant={variant}
      />,
    );
    tick("Roads");
    tick("Cities");
    expect(onComposePrompt).toHaveBeenLastCalledWith(message);
  });
});
