import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { NodeSolveRow } from "../../components/agents/attach/NodeSolveRow";

/**
 * A Solve of the node ends `infrastructure` when the sandbox could not run
 * its code: it could not be reached, or it refused the run, as a hosted
 * Curio whose isolated runner cannot start does. Nothing ran and nothing was
 * changed, and the row says so in the words every surface uses for it.
 */

it("a Solve the sandbox could not run code for says so, and that nothing was changed", async () => {
  render(
    <NodeSolveRow
      onSolveNode={jest.fn().mockResolvedValue({ verdict: "infrastructure", rounds: 1, stoppedBy: "infrastructure" })}
    />,
  );
  const row = screen.getByRole("group", { name: "Solve this node" });
  fireEvent.click(within(row).getByRole("button", { name: "Solve this node" }));
  const status = await within(row).findByRole("status");
  expect(status).toHaveTextContent("Not verified: the sandbox could not run code; nothing was changed.");
});
