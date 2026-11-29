import React from "react";
import { render, screen } from "@testing-library/react";

import { AgentDatasetCandidatesCard } from "../../components/agents/content/AgentDatasetCandidatesCard";
import type { AgentDatasetCandidatesPart } from "../../services/agents";

/**
 * Step 5.6 of the agent chat plan: a row's reason too long for its bound,
 * and whose first word alone passes it, is left empty by the server, which
 * cuts no word in the middle. The card showed "Fit 97/100: " with nothing
 * after its colon. The card of board S04 says why a row fits in its reason's
 * words, never its score (step 7.1): a row whose reason is empty says nothing
 * of its fit, and no colon is left with nothing after it.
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
  it("says nothing of its fit when its reason is empty: no score, and no colon with nothing after it", () => {
    const { container } = render(<AgentDatasetCandidatesCard part={part("")} />);
    expect(screen.getByText("Storm peaks")).toBeTruthy();
    expect(screen.queryByText(/Fit|97\/100/)).toBeNull();
    // No line of the row ends on a colon.
    const lines = Array.from(container.querySelectorAll("li span")).map((span) => (span.textContent ?? "").trim());
    expect(lines.filter((line) => line.endsWith(":"))).toEqual([]);
  });

  it("shows its reason in its own words, with no score", () => {
    render(<AgentDatasetCandidatesCard part={part("the storms' peaks")} />);
    expect(screen.getByText("the storms' peaks")).toBeTruthy();
    expect(screen.queryByText(/97\/100/)).toBeNull();
  });
});
