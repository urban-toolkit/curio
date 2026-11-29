import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";

const mockPlayAllNodes = jest.fn();
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ playAllNodes: mockPlayAllNodes }),
}));

import { AgentBuilderStrip } from "../../components/agents/attach/AgentBuilderStrip";
import { planNodeStateFor } from "../../components/agents/attach/chat/chatPanelDerived";
import { AgentChangeCard } from "../../components/agents/content/AgentChangeCard";
import type { AgentAttachment, AgentChangePart } from "../../services/agents";

/**
 * Step 5.9 of the agent chat plan, the review of #1660: a loader whose
 * Dataset Finder found no usable source waits for the person's ask for
 * another search, in that Finder's chat, with no card to pick from. The plan's
 * ledger keeps it `awaiting-search`. The plan line says what is true, that it
 * needs a source and that its Finder is to be asked for another search; its
 * one action opens that Finder's chat, its tooltip saying so; its row on the
 * plan card says the same and goes there too. Nothing says that chat holds
 * its sources: it holds none yet. On the head the review read, the line and
 * the row took the wait for a pick, or for nothing.
 */

/** The line's words, while nothing runs. */
const words = () => document.querySelector<HTMLElement>("[data-curio-plan-words]");

/** The Dataflow Builder's attachment, its plan landed (refs a and b placed
 *  as nodes na and nb), its build paused on the loaders that wait, *waiting*
 *  (none: no pause). */
const pausedOn = (nodeStates: Record<string, string>, waiting: string[]): AgentAttachment =>
  ({
    attachmentId: "a1",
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
    builderSession: {
      phase: "applied",
      appliedPlanId: "pp1",
      planProposalId: "pp1",
      nodeRuns: { na: "pending", nb: "pending" },
      nodeStates,
      nodeIds: { a: "na", b: "nb" },
      ...(waiting.length
        ? {
            pauseReason: {
              kind: "awaiting-source",
              message: "the server's words",
              nodes: waiting.map((ref) => ({ ref, nodeId: `n${ref}`, attachmentId: `finder-${ref}` })),
            },
          }
        : {}),
    },
    planProposal: {
      proposalId: "pp1",
      tool: "dataflow.plan.write",
      nodeId: "",
      summary: "Plan · 2 nodes, 0 edges",
      status: "applied",
      appliedRefs: ["a", "b"],
      nodeIds: { a: "na", b: "nb" },
    },
  }) as unknown as AgentAttachment;

/** The plan's card: two loaders, neither reading from the other. */
const PLAN_CARD = {
  type: "change", changeId: "c-plan", tool: "dataflow.plan.write", kind: "plan", planId: "pp1",
  summary: "Plan · 2 nodes, 0 edges", status: "applied", lines: [],
  plan: {
    goal: "g",
    nodes: [
      { ref: "a", nodeType: "t", title: "Load a", intent: "load it" },
      { ref: "b", nodeType: "t", title: "Load b", intent: "load it" },
    ],
    edgeCount: 0,
    edges: [],
  },
} as unknown as AgentChangePart;

const row = (ref: string) => document.querySelector<HTMLElement>(`[data-curio-plan-row="${ref}"]`)!;

/** Where the chat says a node's way on goes, by what the node waits for. */
const hintOf = (nodeId: string, wait?: string) =>
  wait === "search" ? `ask the Finder of ${nodeId} for another search` : `the sources of ${nodeId}`;

beforeEach(() => jest.clearAllMocks());

describe("The plan line of a loader that waits for another search", () => {
  it("says to ask its Dataset Finder, and its one action opens that Finder's chat", () => {
    const onShowSources = jest.fn();
    const onSimulate = jest.fn();
    render(
      <AgentBuilderStrip
        attachment={pausedOn({ a: "awaiting-search", b: "approved" }, ["a"])}
        onSolve={jest.fn()}
        onSimulate={onSimulate}
        onShowSources={onShowSources}
        sourcesHintOf={hintOf}
      />,
    );
    expect(words()).toHaveTextContent(/^Paused · na needs a source: ask its Dataset Finder for another search$/);
    // No card to show, and Resume would build nothing until the search.
    expect(screen.queryByRole("button", { name: "Show its sources" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    const open = screen.getByRole("button", { name: "Open its Dataset Finder" });
    expect(open).toHaveAttribute("data-tooltip", "ask the Finder of na for another search");
    fireEvent.click(open);
    expect(onShowSources).toHaveBeenCalledWith("na", "search");
    expect(onSimulate).not.toHaveBeenCalled();
  });

  it("says where its action goes on its own, never that the Finder's chat holds sources", () => {
    render(
      <AgentBuilderStrip
        attachment={pausedOn({ a: "awaiting-search", b: "approved" }, ["a"])}
        onSolve={jest.fn()}
        onSimulate={jest.fn()}
        onShowSources={jest.fn()}
      />,
    );
    const open = screen.getByRole("button", { name: "Open its Dataset Finder" });
    expect(open).toHaveAttribute(
      "data-tooltip",
      "Opens the chat of its Dataset Finder, which found no usable source: ask it there for another search, then " +
        "pick a source on its card. Your pick builds it, and the plan goes on.",
    );
    expect(open.getAttribute("data-tooltip")).not.toMatch(/holds its sources/);
  });

  it("with two loaders waiting for a search, counts them and goes to the first, which it names", () => {
    const onShowSources = jest.fn();
    render(
      <AgentBuilderStrip
        attachment={pausedOn({ a: "awaiting-search", b: "awaiting-search" }, ["a", "b"])}
        onSolve={jest.fn()}
        onSimulate={jest.fn()}
        onShowSources={onShowSources}
        sourcesHintOf={hintOf}
      />,
    );
    expect(words()).toHaveTextContent(/^Paused · 2 nodes need a source: ask each one's Dataset Finder for another search$/);
    const open = screen.getByRole("button", { name: "Open its Dataset Finder" });
    expect(open).toHaveAttribute("data-tooltip", "na: ask the Finder of na for another search");
    fireEvent.click(open);
    expect(onShowSources).toHaveBeenCalledWith("na", "search");
  });

  it("beside a loader that waits for a pick, goes to the pick's sources and names the search after it", () => {
    const onShowSources = jest.fn();
    render(
      <AgentBuilderStrip
        attachment={pausedOn({ a: "awaiting-source", b: "awaiting-search" }, ["a", "b"])}
        onSolve={jest.fn()}
        onSimulate={jest.fn()}
        onShowSources={onShowSources}
        sourcesHintOf={hintOf}
      />,
    );
    expect(words()).toHaveTextContent(
      /^Paused · na needs a source · nb needs a source: ask its Dataset Finder for another search$/,
    );
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Open its Dataset Finder" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show its sources" }));
    expect(onShowSources).toHaveBeenCalledWith("na");
  });
});

describe("The plan card's row of a loader that waits for another search", () => {
  it("says it needs a source and goes to its Finder's chat to ask, with no Solve", () => {
    const agent = pausedOn({ a: "awaiting-search", b: "approved" }, ["a"]);
    const shown: Array<[string, string | undefined]> = [];
    render(
      <AgentChangeCard
        part={PLAN_CARD}
        planNodeState={planNodeStateFor(agent, PLAN_CARD)}
        onSolvePlanNode={jest.fn()}
        sourcesOf={(nodeId: string, wait?: string) => ({ show: () => shown.push([nodeId, wait]), hint: hintOf(nodeId, wait) })}
      />,
    );
    expect(row("a")).toHaveAttribute("data-curio-row-view", "search");
    const ask = within(row("a")).getByRole("button", { name: "Needs a source: ask the Dataset Finder of Load a for another search" });
    expect(ask).toHaveTextContent(/^Needs a source$/);
    expect(ask).toHaveAttribute("data-tooltip", "ask the Finder of na for another search");
    fireEvent.click(ask);
    expect(shown).toEqual([["na", "search"]]);
    // The search's card goes on by itself once it is picked, as a pick does.
    expect(within(row("a")).queryByRole("button", { name: /^Solve node/ })).toBeNull();
  });

  it("while a Solve says the loader waits for another search, the row says so, not that a pick waits", () => {
    const agent = pausedOn({ a: "created", b: "approved" }, []);
    const waiting = [
      {
        nodeId: "na",
        kind: "dataset-selection",
        sourceWait: "search",
        reason: "awaiting a source: its Dataset Finder found no usable source",
        attachmentId: "finder-a",
      },
    ];
    const state = planNodeStateFor(agent, PLAN_CARD, false, { solveWaiting: waiting })!;
    expect(state.waitsForPick).toEqual([]);
    render(
      <AgentChangeCard
        part={PLAN_CARD}
        planNodeState={state}
        onSolvePlanNode={jest.fn()}
        sourcesOf={(nodeId: string, wait?: string) => ({ show: jest.fn(), hint: hintOf(nodeId, wait) })}
      />,
    );
    expect(row("a")).toHaveAttribute("data-curio-row-view", "search");
  });
});
