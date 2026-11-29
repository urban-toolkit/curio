import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { NodeSolveRow } from "../../components/agents/attach/NodeSolveRow";

/**
 * Step 5.7 of the agent chat plan: while a dataflow has editors, a build's run
 * reads only the datasets the owner listed herself and those Curio ships. A
 * Solve whose run would read another stops before anything runs, and its done
 * payload says why (`notRun`). The row says that nothing ran, not that every
 * attempt is listed with the code it ran: no attempt ran.
 */

it("a Solve whose run would read a dataset the dataflow does not list says nothing ran", async () => {
  render(
    <NodeSolveRow
      onSolveNode={jest.fn().mockResolvedValue({
        verdict: "fail", rounds: 1, stoppedBy: "source",
        notRun: "its run reads imported.x1, which this dataflow does not list",
      })}
    />,
  );
  const row = screen.getByRole("group", { name: "Solve this node" });
  fireEvent.click(within(row).getByRole("button", { name: "Solve this node" }));
  const status = await within(row).findByRole("status");
  expect(status).toHaveTextContent(
    "Not run: its run reads imported.x1, which this dataflow does not list. Nothing was written.",
  );
  expect(status).not.toHaveTextContent(/every attempt/);
});
