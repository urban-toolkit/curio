/**
 * Step 5.16 of the agent chat plan, from the 11-30 dev check of #1664
 * (ci-reports/plan-rows-titles-dev-1130/SUMMARY.md, side finding 2): a start
 * the server refuses over a hold on the plan says why on the plan line, and
 * those words outlived the hold. Tab 2's Solve got 409 "the plan is being
 * built: Stop the build to Solve"; after the build paused, and later while a
 * Solve ran, tab 2 still said so, until its own next Solve, build or review.
 *
 * The words of a refusal (409) stay while the hold that refused it lasts, as
 * the session tells this tab, whether the refusal came before the tab heard
 * of the hold or after, and go once that hold ends: the build it named, the
 * Solve of the whole plan, or a node of the plan solved on its own. Any other
 * error stays until the line's next action, as before.
 */
import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ playAllNodes: jest.fn(), isRunActive: false }),
}));

import { AgentBuilderStrip, PLAN_ACTIONS } from "../../components/agents/attach/AgentBuilderStrip";
import type { AgentAttachment } from "../../services/agents";

/** The server's refusal of a start, as the stream's client throws it. */
function refusal(words: string): Error {
  return Object.assign(new Error(words), { status: 409, body: { error: words } });
}

/** A Dataflow Builder whose landed plan has its two nodes left to build:
 *  the line offers Solve, and its menu the builds. *more* is what the
 *  listing says of it besides. */
function planAgent(more: Partial<AgentAttachment> = {}, session: Record<string, unknown> = {}): AgentAttachment {
  return {
    attachmentId: "dfb",
    coord: "agent.curio.dataflow-builder@1",
    target: { kind: "canvas" },
    sessionId: "s1",
    revision: 1,
    name: "Dataflow Builder",
    category: "canvas",
    hooks: ["canvas"],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
    planProposal: {
      proposalId: "pp1",
      tool: "dataflow.plan.write",
      nodeId: "",
      summary: "Plan · 2 nodes, 1 edges",
      status: "applied",
      appliedRefs: ["a", "b"],
      nodeIds: { a: "na", b: "nb" },
    },
    builderSession: {
      phase: "applied",
      appliedPlanId: "pp1",
      planProposalId: "pp1",
      nodeRuns: { na: "pending", nb: "pending" },
      nodeStates: { a: "created", b: "created" },
      nodeIds: { a: "na", b: "nb" },
      ...session,
    },
    ...more,
  } as unknown as AgentAttachment;
}

/** The line's own words, under it. */
const said = (words: string) => within(screen.getByRole("group", { name: "Dataflow Builder" })).queryByText(words);

const BUILT_OVER = "the plan is being built: Stop the build to Solve";
const SOLVED_OVER = "the plan is being solved: Stop its Solve to build it";
const ROW_SOLVE_OVER = "a node of this plan is being solved: wait for its Solve to end";

describe("a refused start's words last as long as the hold that refused it", () => {
  it("a Solve refused over another tab's build says so while the build runs, and no more once it paused", async () => {
    const onSolve = jest.fn().mockRejectedValue(refusal(BUILT_OVER));
    const { rerender } = render(<AgentBuilderStrip attachment={planAgent()} onSolve={onSolve} />);
    fireEvent.click(screen.getByRole("button", { name: "Solve" }));
    // The refusal came 13 ms after the build began, before this tab heard of it.
    await waitFor(() => expect(said(BUILT_OVER)).not.toBeNull());
    rerender(<AgentBuilderStrip attachment={planAgent()} onSolve={onSolve} />);
    expect(said(BUILT_OVER)).not.toBeNull();
    // The listing says the build runs: the words hold true.
    rerender(<AgentBuilderStrip attachment={planAgent({ buildRunning: "auto" })} onSolve={onSolve} />);
    expect(said(BUILT_OVER)).not.toBeNull();
    // The build paused on the loader: nothing holds the plan, and the line
    // says so without the refusal's words.
    const paused = planAgent({}, {
      nodeStates: { a: "awaiting-search", b: "created" },
      pauseReason: { kind: "awaiting-source", message: "a needs a source", nodes: [{ ref: "a", nodeId: "na" }] },
    });
    rerender(<AgentBuilderStrip attachment={paused} onSolve={onSolve} />);
    await waitFor(() => expect(said(BUILT_OVER)).toBeNull());
  });

  it("a build refused over a Solve of the whole plan says so while that Solve runs, and no more once it ended", async () => {
    const onSimulate = jest.fn().mockRejectedValue(refusal(SOLVED_OVER));
    const props = { onSolve: jest.fn(), onSimulate };
    const { rerender } = render(<AgentBuilderStrip attachment={planAgent()} {...props} />);
    fireEvent.click(screen.getByRole("button", { name: PLAN_ACTIONS }));
    fireEvent.click(within(screen.getByRole("menu", { name: PLAN_ACTIONS })).getByRole("menuitem", { name: /^Build & validate plan/ }));
    await waitFor(() => expect(said(SOLVED_OVER)).not.toBeNull());
    const solving = planAgent(
      { liveJob: { executionId: "e1", kind: "solve-batch", status: "running", startedAt: 1 } },
      { phase: "solving", solvingSince: 1 },
    );
    rerender(<AgentBuilderStrip attachment={solving} {...props} />);
    expect(said(SOLVED_OVER)).not.toBeNull();
    rerender(<AgentBuilderStrip attachment={planAgent({}, { nodeRuns: { na: "solved", nb: "pending" } })} {...props} />);
    await waitFor(() => expect(said(SOLVED_OVER)).toBeNull());
  });

  it("a Solve refused over a row's Solve this tab knew of says so until that Solve ends", async () => {
    const onSolve = jest.fn().mockRejectedValue(refusal(ROW_SOLVE_OVER));
    const rowSolving = planAgent({ validating: { ref: "a", nodeId: "na" } } as Partial<AgentAttachment>);
    const { rerender } = render(<AgentBuilderStrip attachment={rowSolving} onSolve={onSolve} />);
    fireEvent.click(screen.getByRole("button", { name: "Solve" }));
    await waitFor(() => expect(said(ROW_SOLVE_OVER)).not.toBeNull());
    rerender(<AgentBuilderStrip attachment={rowSolving} onSolve={onSolve} />);
    expect(said(ROW_SOLVE_OVER)).not.toBeNull();
    rerender(<AgentBuilderStrip attachment={planAgent()} onSolve={onSolve} />);
    await waitFor(() => expect(said(ROW_SOLVE_OVER)).toBeNull());
  });

  it("an error no hold caused stays until the line's next action, a build that ran meanwhile or not", async () => {
    // A guard: what is not a refusal over a hold keeps today's behavior.
    const onSolve = jest.fn().mockRejectedValueOnce(new Error("Failed to fetch")).mockResolvedValue({});
    const { rerender } = render(<AgentBuilderStrip attachment={planAgent()} onSolve={onSolve} />);
    fireEvent.click(screen.getByRole("button", { name: "Solve" }));
    await waitFor(() => expect(said("Failed to fetch")).not.toBeNull());
    rerender(<AgentBuilderStrip attachment={planAgent({ buildRunning: "auto" })} onSolve={onSolve} />);
    rerender(<AgentBuilderStrip attachment={planAgent()} onSolve={onSolve} />);
    expect(said("Failed to fetch")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Solve" }));
    await waitFor(() => expect(said("Failed to fetch")).toBeNull());
  });
});
