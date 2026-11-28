/**
 * After an owner's Apply of an invited editor's pick, the plan's
 * awaiting-source pause stands, and its entry of each loader the Apply placed
 * back is marked `added` (step 5.6, #1655). The plan line holds no Resume
 * while a source pick waits (step 7.1), so it reads those entries: once
 * every wait the pause names is a source that was added, it says so, in the
 * boards' words, and holds Resume, which builds the loader; while another
 * loader still waits for a pick, Resume stays off, the line goes to that
 * pick, and it says the added loader's row's Solve builds it.
 */
import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const PYTHON = "curio.builtin/python-computation@1";

/** The canvas's nodes: two loaders and a node that reads them. */
const mockNodes = [
  { id: "n1", position: { x: 0, y: 0 }, data: { nodeId: "n1", nodeType: PYTHON, title: "Load boundaries" } },
  { id: "n2", position: { x: 0, y: 0 }, data: { nodeId: "n2", nodeType: PYTHON, title: "Load parks" } },
  { id: "n3", position: { x: 0, y: 0 }, data: { nodeId: "n3", nodeType: PYTHON, title: "Parks per area" } },
];
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ playAllNodes: jest.fn(), nodes: mockNodes }),
}));

import { AgentBuilderStrip } from "../../components/agents/attach/AgentBuilderStrip";
import type { AgentAttachment } from "../../services/agents";

/** The Dataflow Builder as the listing gives it: its plan's loaders in
 *  *states*, and the pause standing over *paused* (a ref and whether its
 *  source was added). */
const builder = (states: Record<string, string>, paused: Array<[string, boolean]>, message: string): AgentAttachment =>
  ({
    attachmentId: "dfb",
    coord: "agent.curio.dataflow-builder@1",
    target: { kind: "canvas" },
    sessionId: "s1",
    revision: 1,
    name: "Dataflow Builder",
    category: "canvas",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
    capabilities: ["dataflow.orchestrate"],
    builderSession: {
      phase: "applied",
      appliedPlanId: "pp1",
      planProposalId: "pp1",
      nodeStates: states,
      nodeIds: { load: "n1", parks: "n2", area: "n3" },
      pauseReason: {
        kind: "awaiting-source",
        message,
        nodes: paused.map(([ref, added]) => ({
          ref, nodeId: { load: "n1", parks: "n2", area: "n3" }[ref], attachmentId: `att-df-${ref}`,
          ...(added ? { added: true } : {}),
        })),
      },
    },
    planProposal: {
      proposalId: "pp1",
      tool: "dataflow.plan.write",
      nodeId: "",
      summary: "Plan · 3 nodes, 2 edges",
      status: "applied",
      appliedRefs: ["load", "parks", "area"],
      nodeIds: { load: "n1", parks: "n2", area: "n3" },
    },
  }) as unknown as AgentAttachment;

/** The line's words, while nothing runs. */
const words = () => document.querySelector<HTMLElement>("[data-curio-plan-words]");

describe("the plan line reads a pause's added sources", () => {
  it("says the source was added, and holds Resume, which goes on with Build & validate", async () => {
    const onSimulate = jest.fn().mockResolvedValue({ status: "completed" });
    render(
      <AgentBuilderStrip
        attachment={builder(
          { load: "created", parks: "created", area: "created" },
          [["load", true]],
          "the source of Load boundaries was added: press Resume to build it",
        )}
        onSolve={jest.fn()}
        onSimulate={onSimulate}
        onShowSources={jest.fn()}
      />,
    );
    expect(words()).toHaveTextContent(/^Paused · the source of Load boundaries was added$/);
    expect(screen.queryByRole("button", { name: "Show its sources" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(onSimulate).toHaveBeenCalledWith("auto"));
    expect(onSimulate).toHaveBeenCalledTimes(1);
  });

  it("names every loader whose source was added", () => {
    render(
      <AgentBuilderStrip
        attachment={builder(
          { load: "created", parks: "created", area: "created" },
          [["load", true], ["parks", true]],
          "the sources of Load boundaries and Load parks were added: press Resume to build them",
        )}
        onSolve={jest.fn()}
        onSimulate={jest.fn()}
        onShowSources={jest.fn()}
      />,
    );
    expect(words()).toHaveTextContent(/^Paused · the sources of Load boundaries and Load parks were added$/);
    expect(screen.getByRole("button", { name: "Resume" })).toBeInTheDocument();
  });

  it("holds no Resume while another loader still waits for a pick, and says the added loader's row's Solve builds it", () => {
    render(
      <AgentBuilderStrip
        attachment={builder(
          { load: "created", parks: "awaiting-source", area: "created" },
          [["load", true], ["parks", false]],
          "the source of Load boundaries was added: its row's Solve builds it now; Load parks needs a source: pick one on its card in this chat, and the plan goes on with both",
        )}
        onSolve={jest.fn()}
        onSimulate={jest.fn()}
        onShowSources={jest.fn()}
      />,
    );
    expect(words()).toHaveTextContent(
      /^Paused · Load parks needs a source · the source of Load boundaries was added: its row's Solve builds it$/,
    );
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    expect(screen.getByRole("button", { name: "Show its sources" })).toBeInTheDocument();
  });
});
