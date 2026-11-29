/**
 * A landed plan's rows, on plan A of the leaner chat's dev check on dev
 * 0.17.445 (side finding 5, step 7.4 of the agent chat plan): six nodes, five
 * connections. CPL branch locations into Branches as points; it and Chicago
 * ZIP boundaries into Branch in ZIP, a Spatial Join, which landed built; then
 * Branches per ZIP, and its chart.
 *
 * One rule says when a node waits, for the plan card's rows here as for Solve
 * this node (solveThisNodeWaitsForItsUpstream.test.tsx), and it is the
 * server's: a node waits while any node upstream of it, over data connections,
 * has no code yet or waits for a source. The server's validation refuses the
 * first (`runner.py`'s strict upstream check), and a loader whose source waits
 * builds nothing. The rule reads the canvas the chat hands the card: a node
 * filled by hand holds nothing back, a node taken off the canvas is upstream of
 * nothing, and a node placed by hand between two of the plan's is upstream as
 * any other. The plan's ledger still decides each row's own state. The row
 * names the nearest such node, "after X", on every row it holds back, a failed
 * one among them.
 *
 * No row's Run starts while it would run over unready nodes or beside a run on
 * the plan: while a build runs, a Solve of the whole plan, or a row's Solve of
 * another node, its Run stays drawn, disabled, and its tooltip says why, as
 * Solve this node's does. The server's plain Run runs what is there (`runner.py`
 * keeps Play's semantics), so the wait for the nodes upstream is the card's.
 */
import React from "react";
import { fireEvent, render, within } from "@testing-library/react";
import "@testing-library/jest-dom";

import { planNodeStateFor, type PlanLive } from "../../components/agents/attach/chat/chatPanelDerived";
import { AgentChangeCard } from "../../components/agents/content/AgentChangeCard";
import { INTERACTION_HANDLE } from "../../contracts/interactionEdges";
import type { AgentAttachment, AgentChangePart } from "../../services/agents";

type Link = [from: string, to: string, kind?: "interaction"];

/** A node of the canvas as the waiting rule reads it: its name as its header
 *  shows it, whether it runs code, and whether it holds any. */
type CanvasNode = { id: string; name: string; runsCode: boolean; hasCode: boolean };

/** The canvas the chat hands its plan cards: its nodes, its connections as
 *  React Flow holds them, and the nodes whose source waits. */
type Canvas = {
  nodes: CanvasNode[];
  edges: Array<{ id: string; source: string; target: string; sourceHandle: string; targetHandle: string }>;
  waitingForSource: string[];
};

/** What the chat hands a plan card beside what runs on it: the canvas. */
const onCanvas = (canvas: Canvas) => ({ upstream: canvas }) as unknown as PlanLive;

/** A connection on the canvas: data from one node's output into another's
 *  input (*slot*), or an interaction link between their interaction handles. */
function connection([from, to, kind]: Link, slot = "in"): Canvas["edges"][number] {
  return kind === "interaction"
    ? { id: `${from}-${to}`, source: `n-${from}`, target: `n-${to}`, sourceHandle: INTERACTION_HANDLE, targetHandle: INTERACTION_HANDLE }
    : { id: `${from}-${to}`, source: `n-${from}`, target: `n-${to}`, sourceHandle: "out", targetHandle: slot };
}

/** A plan the Dataflow Builder landed, its nodes placed as `n-<ref>`: its
 *  card, and the builder's attachment with each node's ledger state, the check
 *  its code passed, and what else the listing says of it (*more*). */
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
  const builder = (
    nodeStates: Record<string, string>,
    nodeChecks: Record<string, string> = {},
    more: { phase?: string; validating?: { ref: string; nodeId: string }; appliedRefs?: string[] } = {},
  ) =>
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
        appliedRefs: more.appliedRefs ?? nodes.map(([ref]) => ref),
        nodeIds: ids,
      },
      builderSession: {
        phase: more.phase ?? "applied",
        planProposalId: "pp1",
        appliedPlanId: "pp1",
        nodeStates,
        nodeChecks,
        nodeIds: ids,
      },
      ...(more.validating ? { validating: more.validating } : {}),
    }) as unknown as AgentAttachment;
  return { card, builder, title };
}

/** Plan A, its connections in the plan's order. */
const PLAN_A_NODES: Array<[string, string]> = [
  ["branches", "CPL branch locations"],
  ["zips", "Chicago ZIP boundaries"],
  ["points", "Branches as points"],
  ["join", "Branch in ZIP"],
  ["perZip", "Branches per ZIP"],
  ["chart", "Branch count by ZIP"],
];
const PLAN_A_LINKS: Link[] = [
  ["branches", "points"],
  ["points", "join"],
  ["zips", "join"],
  ["join", "perZip"],
  ["perZip", "chart"],
];
const PLAN_A = landed(PLAN_A_NODES, PLAN_A_LINKS);

/** Plan A on the canvas: each node, whether it holds code (*withCode*), the
 *  plan's connections (the ZIP boundaries into the join's second input), and
 *  the nodes whose source waits. The chart's spec runs no code. */
function planAOnCanvas(withCode: string[], waitingForSource: string[] = []): Canvas {
  return {
    nodes: PLAN_A_NODES.map(([ref, name]) => ({
      id: `n-${ref}`,
      name,
      runsCode: ref !== "chart",
      hasCode: withCode.includes(ref),
    })),
    edges: PLAN_A_LINKS.map((link) => connection(link, link[0] === "zips" ? "in_1" : "in")),
    waitingForSource: waitingForSource.map((ref) => `n-${ref}`),
  };
}

/** As it landed: the Spatial Join built with no check (its row reads Not
 *  checked), its starter its code; every other node to build, with none. */
const AS_IT_LANDED = {
  branches: "created",
  zips: "created",
  points: "created",
  join: "approved",
  perZip: "created",
  chart: "created",
};
const AS_IT_LANDED_ON_CANVAS = planAOnCanvas(["join"]);

/** At the pause: the branches loaded and made points, both checked in the
 *  sandbox; Chicago ZIP boundaries waits for the person's pick, with no code. */
const AT_THE_PAUSE = { ...AS_IT_LANDED, branches: "validated", zips: "awaiting-source", points: "validated" };
const CHECKED = { branches: "ran", points: "ran" };
const AT_THE_PAUSE_ON_CANVAS = planAOnCanvas(["branches", "points", "join"], ["zips"]);

/** Every node above Branches per ZIP holds its code. */
const ALL_ABOVE_BUILT = { ...AT_THE_PAUSE, zips: "validated" };
const ALL_ABOVE_ON_CANVAS = planAOnCanvas(["branches", "zips", "points", "join"]);

/** *plan*'s card, its rows as the chat draws them for the builder's ledger
 *  (*nodeStates*, *nodeChecks*) on *canvas*, a build running on it or not. */
function draw(
  plan: ReturnType<typeof landed>,
  nodeStates: Record<string, string>,
  canvas: Canvas,
  {
    nodeChecks = {},
    buildRunning = false,
    more = {},
  }: {
    nodeChecks?: Record<string, string>;
    buildRunning?: boolean;
    more?: Parameters<ReturnType<typeof landed>["builder"]>[2];
  } = {},
) {
  const onSolvePlanNode = jest.fn().mockResolvedValue(undefined);
  const onRunPlanNode = jest.fn().mockResolvedValue(undefined);
  render(
    <AgentChangeCard
      part={plan.card}
      planNodeState={planNodeStateFor(plan.builder(nodeStates, nodeChecks, more), plan.card, buildRunning, onCanvas(canvas))}
      onSolvePlanNode={onSolvePlanNode}
      onRunPlanNode={onRunPlanNode}
    />,
  );
  return { onSolvePlanNode, onRunPlanNode };
}

const row = (ref: string) => document.querySelector<HTMLElement>(`[data-curio-plan-row="${ref}"]`)!;
const solveOf = (ref: string) => within(row(ref)).queryByRole("button", { name: /^Solve node / });
const runOf = (ref: string) => within(row(ref)).queryByRole("button", { name: /^Run through node / });

/** What a row's "after X", and its Run held by X, say on their tooltip. */
const NO_CODE_YET = (name: string) => `Upstream node ${name} has no code yet: solve or fill it first`;
const WAITS_FOR_ITS_SOURCE = (name: string) => `Upstream node ${name} waits for its source`;

describe("A plan row waits while any node upstream of it has no code or waits for a source", () => {
  it("at the pause, Branches per ZIP waits for Chicago ZIP boundaries, upstream of its built input, with no Solve", () => {
    draw(PLAN_A, AT_THE_PAUSE, AT_THE_PAUSE_ON_CANVAS, { nodeChecks: CHECKED });
    // Its one input, the Spatial Join, landed built; the loader upstream of
    // that waits for a source.
    expect(row("join")).toHaveAttribute("data-curio-row-view", "done");
    expect(row("zips")).toHaveAttribute("data-curio-row-view", "pick");
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    const after = within(row("perZip")).getByText("after Chicago ZIP boundaries");
    expect(after).toHaveAttribute("data-tooltip", WAITS_FOR_ITS_SOURCE("Chicago ZIP boundaries"));
    expect(solveOf("perZip")).toBeNull();
    // An input with no code yet holds its row back, as it did.
    expect(row("chart")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("chart")).getByText("after Branches per ZIP")).toHaveAttribute(
      "data-tooltip",
      NO_CODE_YET("Branches per ZIP"),
    );
    expect(solveOf("chart")).toBeNull();
  });

  it("as the plan lands, it names the nearest node upstream not ready: its input's first input", () => {
    draw(PLAN_A, AS_IT_LANDED, AS_IT_LANDED_ON_CANVAS);
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Branches as points")).toBeInTheDocument();
    expect(solveOf("perZip")).toBeNull();
    expect(within(row("points")).getByText("after CPL branch locations")).toBeInTheDocument();
    // The loaders, with nothing upstream, offer theirs.
    expect(solveOf("branches")).toBeEnabled();
    expect(solveOf("zips")).toBeEnabled();
  });

  it("offers its Solve once every node upstream of it holds its code", () => {
    draw(PLAN_A, ALL_ABOVE_BUILT, ALL_ABOVE_ON_CANVAS, { nodeChecks: { ...CHECKED, zips: "ran" } });
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "solve");
    expect(solveOf("perZip")).toBeEnabled();
    expect(row("chart")).toHaveAttribute("data-curio-row-view", "after");
  });

  it("a failed row waits too, while a node upstream of it is not ready, with no Solve", () => {
    draw(PLAN_A, { ...AT_THE_PAUSE, perZip: "failed" }, AT_THE_PAUSE_ON_CANVAS, { nodeChecks: CHECKED });
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Chicago ZIP boundaries")).toBeInTheDocument();
    expect(within(row("perZip")).queryByText("Failed")).toBeNull();
    expect(solveOf("perZip")).toBeNull();
  });

  it("a node filled by hand holds nothing back: the ledger alone does not make a row wait", () => {
    // The plan as it landed, its ledger untouched; the loaders and Branches as
    // points were filled by hand on the canvas.
    draw(PLAN_A, AS_IT_LANDED, planAOnCanvas(["branches", "zips", "points", "join"]));
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "solve");
    expect(solveOf("perZip")).toBeEnabled();
    expect(solveOf("points")).toBeEnabled();
    expect(runOf("join")).toBeEnabled();
  });

  it.each([
    ["taken off the canvas", ["branches", "zips", "points", "join", "perZip", "chart"]],
    ["never placed", ["branches", "points", "join", "perZip", "chart"]],
  ])("a loader %s is upstream of nothing: Branches per ZIP waits for it no more", (_how, appliedRefs) => {
    // At the pause, the loader that waits for its source is not on the canvas.
    const canvas = AT_THE_PAUSE_ON_CANVAS;
    const withoutIt: Canvas = {
      nodes: canvas.nodes.filter((n) => n.id !== "n-zips"),
      edges: canvas.edges.filter((e) => e.source !== "n-zips"),
      waitingForSource: [],
    };
    draw(PLAN_A, AT_THE_PAUSE, withoutIt, { nodeChecks: CHECKED, more: { appliedRefs } });
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "solve");
    expect(solveOf("perZip")).toBeEnabled();
  });

  it("the walk goes through nodes not in the plan: an empty one placed by hand between two of its nodes holds the rows below back", () => {
    // Every node of the plan above Branches per ZIP holds its code, and a
    // Python node placed by hand, Tidy points, with none yet, now sits between
    // Branches as points and the join.
    const canvas: Canvas = {
      ...ALL_ABOVE_ON_CANVAS,
      nodes: [...ALL_ABOVE_ON_CANVAS.nodes, { id: "n-tidy", name: "Tidy points", runsCode: true, hasCode: false }],
      edges: [
        ...ALL_ABOVE_ON_CANVAS.edges.filter((e) => e.source !== "n-points"),
        { id: "points-tidy", source: "n-points", target: "n-tidy", sourceHandle: "out", targetHandle: "in" },
        { id: "tidy-join", source: "n-tidy", target: "n-join", sourceHandle: "out", targetHandle: "in" },
      ],
    };
    draw(PLAN_A, ALL_ABOVE_BUILT, canvas, { nodeChecks: { ...CHECKED, zips: "ran" } });
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "after");
    expect(within(row("perZip")).getByText("after Tidy points")).toHaveAttribute("data-tooltip", NO_CODE_YET("Tidy points"));
    expect(solveOf("perZip")).toBeNull();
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
    const canvas: Canvas = {
      nodes: [
        { id: "n-load", name: "Street trees", runsCode: true, hasCode: true },
        { id: "n-map", name: "Tree map", runsCode: true, hasCode: false },
        { id: "n-counts", name: "Trees per block", runsCode: true, hasCode: false },
        { id: "n-chart", name: "Trees per block chart", runsCode: false, hasCode: false },
      ],
      edges: [
        connection(["load", "map"]),
        connection(["map", "counts"]),
        connection(["counts", "chart"]),
        connection(["chart", "map", "interaction"]),
      ],
      waitingForSource: [],
    };
    draw(linked, { load: "validated", map: "created", counts: "created", chart: "created" }, canvas, {
      nodeChecks: { load: "ran" },
    });
    expect(row("map")).toHaveAttribute("data-curio-row-view", "solve");
    expect(solveOf("map")).toBeEnabled();
    expect(within(row("counts")).getByText("after Tree map")).toBeInTheDocument();
    expect(within(row("chart")).getByText("after Trees per block")).toBeInTheDocument();
  });
});

describe("A built row's Run waits while it would run over unready nodes, or beside a run on the plan", () => {
  it("the built Spatial Join's Run waits while the plan is built, its tooltip saying why", () => {
    const { onRunPlanNode } = draw(PLAN_A, AS_IT_LANDED, AS_IT_LANDED_ON_CANVAS, { buildRunning: true });
    const run = runOf("join")!;
    expect(run).toBeInTheDocument();
    expect(run).toBeDisabled();
    expect(run).toHaveAttribute("data-tooltip", "The plan is being built: Stop the build to Run");
    fireEvent.click(run);
    expect(onRunPlanNode).not.toHaveBeenCalled();
  });

  it("with no build running, its Run waits for the nodes upstream of it, saying after which", () => {
    const { onRunPlanNode } = draw(PLAN_A, AS_IT_LANDED, AS_IT_LANDED_ON_CANVAS);
    const run = runOf("join")!;
    expect(run).toBeDisabled();
    expect(run).toHaveAttribute("data-tooltip", NO_CODE_YET("Branches as points"));
    // Its word says what for, in the place of Not checked, which comes back
    // once the nodes upstream are ready.
    expect(within(row("join")).getByText("after Branches as points")).toHaveAttribute(
      "data-tooltip",
      NO_CODE_YET("Branches as points"),
    );
    expect(within(row("join")).queryByText("Not checked")).toBeNull();
    fireEvent.click(run);
    expect(onRunPlanNode).not.toHaveBeenCalled();
  });

  it("runs once every node upstream of it holds its code, with no tooltip of a wait", () => {
    draw(PLAN_A, ALL_ABOVE_BUILT, ALL_ABOVE_ON_CANVAS, { nodeChecks: { ...CHECKED, zips: "ran" } });
    const run = runOf("join")!;
    expect(run).toBeEnabled();
    expect(run).not.toHaveAttribute("data-tooltip");
    expect(within(row("join")).getByText("Not checked")).toBeInTheDocument();
  });

  it("waits while a Solve of the whole plan runs, its tooltip saying so", () => {
    draw(PLAN_A, ALL_ABOVE_BUILT, ALL_ABOVE_ON_CANVAS, { nodeChecks: { ...CHECKED, zips: "ran" }, more: { phase: "solving" } });
    const run = runOf("join")!;
    expect(run).toBeDisabled();
    expect(run).toHaveAttribute("data-tooltip", "The plan is being solved: Stop its Solve to Run");
  });

  it("waits while a row's Solve of another node of the plan runs, its tooltip saying so", () => {
    draw(PLAN_A, ALL_ABOVE_BUILT, ALL_ABOVE_ON_CANVAS, {
      nodeChecks: { ...CHECKED, zips: "ran" },
      more: { validating: { ref: "perZip", nodeId: "n-perZip" } },
    });
    expect(row("perZip")).toHaveAttribute("data-curio-row-view", "building");
    const run = runOf("join")!;
    expect(run).toBeDisabled();
    expect(run).toHaveAttribute("data-tooltip", "A node of this plan is being solved: wait for its Solve to end");
  });
});
