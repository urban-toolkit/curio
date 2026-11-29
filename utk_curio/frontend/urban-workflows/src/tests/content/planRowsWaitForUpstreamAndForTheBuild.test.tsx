/**
 * A landed plan's rows, on plan A of the leaner chat's dev check on dev
 * 0.17.445 (side finding 5, step 7.4 of the agent chat plan): six nodes, five
 * connections. CPL branch locations into Branches as points; it and Chicago
 * ZIP boundaries into Branch in ZIP, a Spatial Join, which landed built; then
 * Branches per ZIP, and its chart.
 *
 * - A row waits, saying "after X", while any plan node upstream of it, direct
 *   or not, is not built, and names the nearest: its inputs first, in the
 *   plan's order, then theirs. At the pause Branches per ZIP offered Solve
 *   though Chicago ZIP boundaries, upstream of its input, still waited for a
 *   source: the row read only its inputs, and its one input, the Spatial Join,
 *   was built. Only data connections count, as the node's Solve runs its
 *   upstream through them: an interaction link carries a selection, often
 *   from a view below back up the dataflow, and runs nothing.
 * - No row's Run starts while a build runs on the plan: while the plan was
 *   built, the Spatial Join's row kept an enabled Run. It stays drawn,
 *   disabled, and its tooltip says the plan is being built, as Solve this
 *   node's does.
 */
import React from "react";
import { fireEvent, render, within } from "@testing-library/react";
import "@testing-library/jest-dom";

import { planNodeStateFor } from "../../components/agents/attach/chat/chatPanelDerived";
import { AgentChangeCard } from "../../components/agents/content/AgentChangeCard";
import type { AgentAttachment, AgentChangePart } from "../../services/agents";

type Link = [from: string, to: string, kind?: "interaction"];

/** A plan the Dataflow Builder landed, its nodes placed as `n-<ref>`: its
 *  card, and the builder's attachment with each node's ledger state and the
 *  check its code passed. */
function landed(nodes: Array<[ref: string, title: string]>, links: Link[]) {
  const title = (ref: string) => nodes.find(([r]) => r === ref)![1];
  const ids = Object.fromEntries(nodes.map(([ref]) => [ref, `n-${ref}`]));
  const card = {
    type: "change",
    changeId: "c-plan",
    tool: "dataflow.plan.write",
    kind: "plan",
    planId: "pp1",
    summary: `Plan · ${nodes.length} nodes`,
    status: "applied",
    lines: [],
    plan: {
      goal: "count the library branches in each ZIP code",
      nodes: nodes.map(([ref, name]) => ({ ref, nodeType: "t", title: name, intent: `make ${name}` })),
      edgeCount: links.length,
      edges: links.map(([from, to, kind]) => ({
        from,
        to,
        fromLabel: title(from),
        toLabel: title(to),
        ...(kind ? { kind } : {}),
      })),
    },
  } as unknown as AgentChangePart;
  const builder = (nodeStates: Record<string, string>, nodeChecks: Record<string, string> = {}) =>
    ({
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
        summary: `Plan · ${nodes.length} nodes`,
        status: "applied",
        appliedRefs: nodes.map(([ref]) => ref),
        nodeIds: ids,
      },
      builderSession: { phase: "applied", planProposalId: "pp1", appliedPlanId: "pp1", nodeStates, nodeChecks, nodeIds: ids },
    }) as unknown as AgentAttachment;
  return { card, builder };
}

/** Plan A, its connections in the plan's order. */
const PLAN_A = landed(
  [
    ["branches", "CPL branch locations"],
    ["zips", "Chicago ZIP boundaries"],
    ["points", "Branches as points"],
    ["join", "Branch in ZIP"],
    ["perZip", "Branches per ZIP"],
    ["chart", "Branch count by ZIP"],
  ],
  [
    ["branches", "points"],
    ["points", "join"],
    ["zips", "join"],
    ["join", "perZip"],
    ["perZip", "chart"],
  ],
);

/** As it landed: the Spatial Join built with no check (its row reads Not
 *  checked), every other node to build. */
const AS_IT_LANDED = {
  branches: "created",
  zips: "created",
  points: "created",
  join: "approved",
  perZip: "created",
  chart: "created",
};

/** At the pause: the branches loaded and made points, both checked in the
 *  sandbox; Chicago ZIP boundaries waits for the person's pick. */
const AT_THE_PAUSE = { ...AS_IT_LANDED, branches: "validated", zips: "awaiting-source", points: "validated" };
const CHECKED = { branches: "ran", points: "ran" };

/** *plan*'s card, its rows as the chat draws them for the builder's ledger
 *  (*nodeStates*, *nodeChecks*), a build running on it or not. */
function draw(
  plan: ReturnType<typeof landed>,
  nodeStates: Record<string, string>,
  { nodeChecks = {}, buildRunning = false }: { nodeChecks?: Record<string, string>; buildRunning?: boolean } = {},
) {
  const onSolvePlanNode = jest.fn().mockResolvedValue(undefined);
  const onRunPlanNode = jest.fn().mockResolvedValue(undefined);
  render(
    <AgentChangeCard
      part={plan.card}
      planNodeState={planNodeStateFor(plan.builder(nodeStates, nodeChecks), plan.card, buildRunning)}
      onSolvePlanNode={onSolvePlanNode}
      onRunPlanNode={onRunPlanNode}
    />,
  );
  return { onSolvePlanNode, onRunPlanNode };
}

const row = (ref: string) => document.querySelector<HTMLElement>(`[data-curio-plan-row="${ref}"]`)!;
const solveOf = (ref: string) => within(row(ref)).queryByRole("button", { name: /^Solve node / });
const runOf = (ref: string) => within(row(ref)).queryByRole("button", { name: /^Run through node / });

describe("A plan row waits for every node upstream of it, not only its inputs", () => {
  it("at the pause, Branches per ZIP waits for Chicago ZIP boundaries, upstream of its built input, with no Solve", () => {
    draw(PLAN_A, AT_THE_PAUSE, { nodeChecks: CHECKED });
    // Its one input, the Spatial Join, landed built; the loader upstream of
    // that waits for a source.
    expect(row("join")).toHaveAttribute("data-curio-row-view", "done");
    expect(row("zips")).toHaveAttribute("data-curio-row-view", "pick");
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Chicago ZIP boundaries")).toBeInTheDocument();
    expect(solveOf("perZip")).toBeNull();
    // An input not built holds its row back, as it did.
    expect(row("chart")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("chart")).getByText("after Branches per ZIP")).toBeInTheDocument();
    expect(solveOf("chart")).toBeNull();
  });

  it("as the plan lands, it names the nearest node upstream not built: its input's first input", () => {
    draw(PLAN_A, AS_IT_LANDED);
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Branches as points")).toBeInTheDocument();
    expect(solveOf("perZip")).toBeNull();
    expect(within(row("points")).getByText("after CPL branch locations")).toBeInTheDocument();
    // The loaders, with nothing upstream, offer theirs.
    expect(solveOf("branches")).toBeEnabled();
    expect(solveOf("zips")).toBeEnabled();
  });

  it("offers its Solve once every node upstream of it is built", () => {
    draw(PLAN_A, { ...AT_THE_PAUSE, zips: "validated" }, { nodeChecks: { ...CHECKED, zips: "ran" } });
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "solve");
    expect(solveOf("perZip")).toBeEnabled();
    expect(row("chart")).toHaveAttribute("data-curio-row-view", "after");
  });

  it("an interaction link holds no row back: a map its chart below selects on offers its Solve once its data is built", () => {
    // The chart's selection goes back up to the map: had the link counted,
    // the map would wait for the chart, which waits for the map.
    const linked = landed(
      [
        ["load", "Street trees"],
        ["map", "Tree map"],
        ["counts", "Trees per block"],
        ["chart", "Trees per block chart"],
      ],
      [
        ["load", "map"],
        ["map", "counts"],
        ["counts", "chart"],
        ["chart", "map", "interaction"],
      ],
    );
    draw(linked, { load: "validated", map: "created", counts: "created", chart: "created" }, { nodeChecks: { load: "ran" } });
    expect(row("map")).toHaveAttribute("data-curio-row-view", "solve");
    expect(solveOf("map")).toBeEnabled();
    expect(within(row("counts")).getByText("after Tree map")).toBeInTheDocument();
    expect(within(row("chart")).getByText("after Trees per block")).toBeInTheDocument();
  });
});

describe("No plan row's Run starts while a build runs on the plan", () => {
  it("the built Spatial Join's Run waits while the plan is built, its tooltip saying why", () => {
    const { onRunPlanNode } = draw(PLAN_A, AS_IT_LANDED, { buildRunning: true });
    const run = runOf("join")!;
    expect(run).toBeInTheDocument();
    expect(run).toBeDisabled();
    expect(run).toHaveAttribute("data-tooltip", "The plan is being built: Stop the build to Run");
    fireEvent.click(run);
    expect(onRunPlanNode).not.toHaveBeenCalled();
  });

  it("with no build running, its Run runs, with no tooltip of a wait", () => {
    draw(PLAN_A, AS_IT_LANDED);
    const run = runOf("join")!;
    expect(run).toBeEnabled();
    expect(run).not.toHaveAttribute("data-tooltip");
  });
});
