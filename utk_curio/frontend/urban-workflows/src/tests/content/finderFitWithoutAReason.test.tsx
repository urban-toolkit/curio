import React from "react";
import { render, screen } from "@testing-library/react";

import { AgentDatasetCandidatesCard } from "../../components/agents/content/AgentDatasetCandidatesCard";
import type { AgentDatasetCandidatesPart } from "../../services/agents";

/**
 * Step 5.6 of the agent chat plan: a row's reason too long for its bound,
 * and whose first word alone passes it, is left empty by the server, which
 * cuts no word in the middle. The card showed "Fit 97/100: " with nothing
 * after its colon.
 */

const part = (rationale: string) =>
  ({
    type: "datasetCandidates",
    lanes: {
      external: [],
      catalog: [
        {
          name: "Storm peaks",
          sourceType: "catalog",
          datasetId: "imported.peaks@1",
          installed: true,
          fit: { score: 97, rationale },
        },
      ],
    },
  }) as unknown as AgentDatasetCandidatesPart;

describe("a row's fit", () => {
  it("shows its score alone, with no colon, when its reason is empty", () => {
    render(<AgentDatasetCandidatesCard part={part("")} />);
    expect(screen.getByText("Fit 97/100")).toBeTruthy();
    expect(screen.queryByText(/Fit 97\/100:/)).toBeNull();
  });

  it("shows its reason after a colon", () => {
    render(<AgentDatasetCandidatesCard part={part("the storms' peaks")} />);
    expect(screen.getByText("Fit 97/100: the storms' peaks")).toBeTruthy();
  });
});
