/**
 * Step 5.16 of the agent chat plan: once a Solve of the whole plan ends on
 * nodes the upstream rule held back, each one's row says its wait once.
 *
 * The Solve leaves such a node pending and keeps why on the plan's ledger
 * (`nodeReasons`), "upstream node X waits for its source", which every tab
 * reads after it; and the row, which reads the rule on the canvas itself
 * (`upstreamWaitOf`), says "after X", with the same words on its tooltip. A
 * row that says after which node it waits says no other notice of that wait:
 * on main it said both, the kept reason under its "after X".
 */
import React from "react";
import { render, within } from "@testing-library/react";
import "@testing-library/jest-dom";

import { planNodeStateFor, type PlanLive } from "../../components/agents/attach/chat/chatPanelDerived";
import { AgentChangeCard } from "../../components/agents/content/AgentChangeCard";
import type { AgentAttachment, AgentChangePart } from "../../services/agents";

/** Plan P of the 11-30 dev check: a loader, a count of what it loads, and a
 *  chart of the count, placed as `n-<ref>`. */
const NODES: Array<[ref: string, title: string]> = [
  ["stables", "Chicago unicorn stables"],
  ["count", "Stables per operator"],
  ["chart", "Stables by operator"],
];
const IDS = Object.fromEntries(NODES.map(([ref]) => [ref, `n-${ref}`]));
const CARD = {
  type: "change",
  changeId: "c-plan",
  tool: "dataflow.plan.write",
  kind: "plan",
  planId: "pp1",
  summary: "Plan · 3 nodes",
  status: "applied",
  lines: [],
  plan: {
    goal: "count Chicago's unicorn stables by operator",
    nodes: NODES.map(([ref, title]) => ({ ref, nodeType: "t", title, intent: `make ${title}` })),
    edgeCount: 2,
    edges: [
      { from: "stables", to: "count", fromLabel: "Chicago unicorn stables", toLabel: "Stables per operator" },
      { from: "count", to: "chart", fromLabel: "Stables per operator", toLabel: "Stables by operator" },
    ],
  },
} as unknown as AgentChangePart;

/** What the Solve kept on the plan's ledger of the two nodes it held back. */
const COUNT_WAITS = "upstream node Chicago unicorn stables waits for its source";
const CHART_WAITS = "upstream node Stables per operator has no code yet: solve or fill it first";

/** The Dataflow Builder once its Solve ended: every node pending, the loader
 *  waiting for another search, and the Solve's word on each held node. */
const AFTER_THE_SOLVE = {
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
  waitsForSearch: ["n-stables"],
  planProposal: {
    proposalId: "pp1",
    tool: "dataflow.plan.write",
    nodeId: "",
    summary: "Plan · 3 nodes",
    status: "applied",
    appliedRefs: NODES.map(([ref]) => ref),
    nodeIds: IDS,
  },
  builderSession: {
    phase: "applied",
    planProposalId: "pp1",
    appliedPlanId: "pp1",
    nodeStates: { stables: "awaiting-search", count: "created", chart: "created" },
    nodeIds: IDS,
    nodeRuns: { "n-stables": "pending", "n-count": "pending", "n-chart": "pending" },
    nodeReasons: { "n-count": COUNT_WAITS, "n-chart": CHART_WAITS },
  },
} as unknown as AgentAttachment;

/** The canvas the dock hands the chat: no node holds code, and the loader's
 *  source waits. The chart runs no code. */
const ON_CANVAS = {
  upstream: {
    nodes: NODES.map(([ref, name]) => ({ id: `n-${ref}`, name, runsCode: ref !== "chart", hasCode: false })),
    edges: [
      { id: "e1", source: "n-stables", target: "n-count", sourceHandle: "out", targetHandle: "in" },
      { id: "e2", source: "n-count", target: "n-chart", sourceHandle: "out", targetHandle: "in" },
    ],
    waitingForSource: ["n-stables"],
  },
} as unknown as PlanLive;

const row = (ref: string) => document.querySelector<HTMLElement>(`[data-curio-plan-row="${ref}"]`)!;

describe("a row the upstream rule holds back says its wait once", () => {
  it.each([
    ["count", "after Chicago unicorn stables", COUNT_WAITS],
    ["chart", "after Stables per operator", CHART_WAITS],
  ])("%s says %s, and not the reason the Solve kept of it", (ref, after, kept) => {
    render(<AgentChangeCard part={CARD} planNodeState={planNodeStateFor(AFTER_THE_SOLVE, CARD, false, ON_CANVAS)} />);
    expect(row(ref)).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row(ref)).getByText(after)).toBeInTheDocument();
    expect(row(ref)).not.toHaveTextContent(kept);
  });
});
