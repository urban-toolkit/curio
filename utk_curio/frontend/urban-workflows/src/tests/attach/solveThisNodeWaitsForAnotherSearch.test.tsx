import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { NodeSolveRow } from "../../components/agents/attach/NodeSolveRow";

/**
 * Step 5.9 of the agent chat plan: a loader whose Dataset Finder found no
 * usable source, and to which nothing is tied, waits for another search with
 * no card (the done payload's `sourceWait` is `search`). Solve this node says
 * so, and its button that opens the Finder's chat says what to do there. On
 * main every wait but a download or an install read as a pick, so the row
 * said the Finder had candidates for you to pick.
 */

const REMEDY = { kind: "dataset-selection", attachmentId: "finder-1", nodeId: "n1" };

it("a Solve that ended waiting for another search says the Finder found no usable source, and how to go on", async () => {
  const onOpenChat = jest.fn();
  render(
    <NodeSolveRow
      onSolveNode={jest.fn().mockResolvedValue({
        verdict: "awaiting-source", rounds: 0, sourceWait: "search", remedy: REMEDY,
      })}
      onOpenChat={onOpenChat}
      agentNameOf={(id) => (id === "finder-1" ? "Dataset Finder" : null)}
    />,
  );
  const row = screen.getByRole("group", { name: "Solve this node" });
  fireEvent.click(within(row).getByRole("button", { name: "Solve this node" }));
  expect(await within(row).findByRole("status")).toHaveTextContent(
    "Awaiting a source: this node's Dataset Finder found no usable source. Ask it in its chat for another " +
      "search, then pick a source on its card. Nothing was generated or written.",
  );
  expect(within(row).queryByText(/candidates for you to pick/)).toBeNull();
  const open = within(row).getByRole("button", { name: /^Open Dataset Finder/ });
  expect(open).toHaveAttribute(
    "data-tooltip",
    "Opens this node's Dataset Finder chat: ask it there for another search, then pick a source on its card " +
      "with Use this source.",
  );
  fireEvent.click(open);
  expect(onOpenChat).toHaveBeenCalledWith("finder-1");
});

it("a Solve whose few rounds failed before it waited says both, and that nothing was written", async () => {
  // The answer to the second review of #1660: a loader whose Finder found no
  // usable source got three rounds from another source the check accepts, and
  // they failed, so it waits for another search. Its rounds were generated.
  render(
    <NodeSolveRow
      onSolveNode={jest.fn().mockResolvedValue({
        verdict: "awaiting-source", rounds: 3, sourceWait: "search", remedy: REMEDY,
      })}
      onOpenChat={jest.fn()}
      agentNameOf={(id) => (id === "finder-1" ? "Dataset Finder" : null)}
    />,
  );
  const row = screen.getByRole("group", { name: "Solve this node" });
  fireEvent.click(within(row).getByRole("button", { name: "Solve this node" }));
  const status = await within(row).findByRole("status");
  expect(status).toHaveTextContent(
    "Awaiting a source: this node's Dataset Finder found no usable source, and its 3 rounds built from the other " +
      "sources at hand failed. Ask it in its chat for another search, then pick a source on its card, or add a " +
      "dataset to the dataflow. Nothing was written.",
  );
  expect(status).not.toHaveTextContent(/generated/);
  expect(within(row).getByRole("button", { name: /^Open Dataset Finder/ })).toBeInTheDocument();
});

it("with no name for the Finder, the button that asks for another search opens the Dataset Finder, not candidates", async () => {
  // Review of #1660: a nameless Finder read "Open the candidates", which the
  // search has none of yet.
  render(
    <NodeSolveRow
      onSolveNode={jest.fn().mockResolvedValue({
        verdict: "awaiting-source", rounds: 0, sourceWait: "search", remedy: REMEDY,
      })}
      onOpenChat={jest.fn()}
      agentNameOf={() => null}
    />,
  );
  const row = screen.getByRole("group", { name: "Solve this node" });
  fireEvent.click(within(row).getByRole("button", { name: "Solve this node" }));
  await within(row).findByRole("status");
  const open = within(row).getByRole("button", { name: /^Open the Dataset Finder/ });
  expect(open).toHaveTextContent(/^Open the Dataset Finder$/);
  expect(within(row).queryByText(/the candidates/)).toBeNull();
});

it("a Solve that ended waiting for a pick still points at the candidates to pick", async () => {
  render(
    <NodeSolveRow
      onSolveNode={jest.fn().mockResolvedValue({
        verdict: "awaiting-source", rounds: 0, sourceWait: "pick", remedy: REMEDY,
      })}
      onOpenChat={jest.fn()}
      agentNameOf={() => "Dataset Finder"}
    />,
  );
  const row = screen.getByRole("group", { name: "Solve this node" });
  fireEvent.click(within(row).getByRole("button", { name: "Solve this node" }));
  expect(await within(row).findByRole("status")).toHaveTextContent(
    "Awaiting a source: this node's Dataset Finder has candidates for you to pick with Use this source.",
  );
  expect(within(row).getByRole("button", { name: /^Open Dataset Finder/ })).toHaveAttribute(
    "data-tooltip",
    "Opens this node's Dataset Finder chat, where its candidates wait for you: pick one with Use this source.",
  );
});
