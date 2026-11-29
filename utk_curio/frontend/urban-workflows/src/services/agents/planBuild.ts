import type { AgentAttachment, AgentSessionTurn, AgentSourcePickPart } from "./types";
import { incomingSourceIds } from "../../utils/nodeEmptyState";

/**
 * Whether a Build & validate runs on a landed plan, or a plan row's Solve on
 * one of its nodes, one rule for the plan line, the plan card's rows and Solve
 * this node: while either runs, no other run of the same nodes starts. A build
 * is a stream over the plan, not an agent job, so a Solve started meanwhile
 * would build the same node beside it. The server says whether one runs (the
 * listing's `buildRunning` and `validating`): the browser's clock is never
 * held against the server's. A Solve of the whole plan holds the plan's nodes
 * the same way (`batchRunningOn`): no row's Solve or Run, and no Solve this
 * node of one of them, starts beside it.
 *
 * And whether a node's upstream is ready (`upstreamWaitOf`), one rule for the
 * plan card's rows, their Run and Solve this node.
 */

/** Why no Solve is offered while a build of the plan runs. */
export const BUILD_RUNNING_HINT = "The plan is being built: Stop the build to Solve";

/** Why no plan row's Run starts while a build of the plan runs: the build
 * runs the plan's nodes itself, as Solve's hint says of a Solve. */
export const BUILD_RUNNING_RUN_HINT = "The plan is being built: Stop the build to Run";

/** Why no plan row's Run starts while a Solve of the whole plan runs on it,
 * which writes and runs its nodes, as the build's hint says of a build. */
export const SOLVE_RUNNING_RUN_HINT = "The plan is being solved: Stop its Solve to Run";

/** Why Solve this node does not start on a node of a plan a Solve of the
 * whole plan runs on, which would solve the node beside it. */
export const SOLVE_RUNNING_HINT = "The plan is being solved: Stop its Solve to Solve this node";

/** Why no build, Step or other row's Solve starts while a row's Solve of the
 * plan runs, nor another row's Run. */
export const ROW_SOLVE_RUNNING_HINT = "A node of this plan is being solved: wait for its Solve to end";

/** A node of the canvas as the upstream rule reads it: its name as its
 *  header shows it, whether it runs code (an executable kind, as the server's
 *  roster says it: Python, JavaScript, a loader), and whether it holds any. */
export interface UpstreamNode {
  id: string;
  name: string;
  runsCode: boolean;
  hasCode: boolean;
}

/** What the upstream rule reads: the canvas's nodes and its connections as
 *  React Flow holds them (an interaction link among them, which the rule
 *  passes over), and the nodes whose source waits, as the plans' ledgers and
 *  the running Solves say it. The dock reads it once, off React Flow's store
 *  and the agents' list, and hands the same reading to Solve this node and to
 *  the chat's plan cards. */
export interface UpstreamGraph {
  nodes: UpstreamNode[];
  edges: Array<{
    id?: unknown;
    source?: unknown;
    target?: unknown;
    sourceHandle?: string | null;
    targetHandle?: string | null;
    type?: unknown;
  }>;
  waitingForSource: string[];
}

/** A node upstream of another that holds it back, by its name, and why: it
 *  has no code yet, or it waits for its source. */
export interface UpstreamWait {
  nodeId: string;
  name: string;
  why: "no-code" | "source";
}

/**
 * THE rule for whether a node may run now: it waits while any node upstream
 * of it has no code yet or waits for a source, and this is the nearest such
 * node, or null when none is. Upstream is over data connections only, as a
 * node's run reads it (`run_plan.ancestors`; `incomingSourceIds` passes over
 * an interaction link, `isInteractionEdge`), through every node on the
 * canvas, one a plan placed or not. "No code yet" is the server's strict
 * upstream check, which a validation refuses on (`runner.py`): a node that
 * runs code and holds none. A node that runs no code (a chart's spec, a pool)
 * passes the data on. So a node filled by hand holds nothing back, and a node
 * taken off the canvas, or never placed, is upstream of nothing. Nearest
 * first: a node's own inputs in the canvas's order, then theirs. *alsoWaiting*:
 * more nodes whose source waits, a plan card's own ledger's among them.
 */
export function upstreamWaitOf(
  nodeId: string,
  graph: UpstreamGraph,
  alsoWaiting: Iterable<string> = [],
): UpstreamWait | null {
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  const waiting = new Set([...graph.waitingForSource, ...alsoWaiting]);
  const seen = new Set([nodeId]);
  let level = [nodeId];
  while (level.length > 0) {
    const above: string[] = [];
    for (const at of level) {
      for (const source of incomingSourceIds(graph.edges, at)) {
        const node = byId.get(source);
        if (!node || seen.has(source)) continue;
        seen.add(source);
        if (waiting.has(source)) return { nodeId: source, name: node.name, why: "source" };
        if (node.runsCode && !node.hasCode) return { nodeId: source, name: node.name, why: "no-code" };
        above.push(source);
      }
    }
    level = above;
  }
  return null;
}

/** Whether a node of *among* is upstream of the node *nodeId*, directly or
 *  not, over data connections through the nodes on *graph*'s canvas, as
 *  `upstreamWaitOf` walks them. */
export function upstreamOfAny(nodeId: string, graph: UpstreamGraph, among: ReadonlySet<string>): boolean {
  const onCanvas = new Set(graph.nodes.map((node) => node.id));
  const seen = new Set([nodeId]);
  let level = [nodeId];
  while (level.length > 0) {
    const above: string[] = [];
    for (const at of level) {
      for (const source of incomingSourceIds(graph.edges, at)) {
        if (!onCanvas.has(source) || seen.has(source)) continue;
        seen.add(source);
        if (among.has(source)) return true;
        above.push(source);
      }
    }
    level = above;
  }
  return false;
}

/** What a row, and Solve this node, say of a wait: "after X". */
export function upstreamWaitWords(wait: UpstreamWait): string {
  return `after ${wait.name}`;
}

/** Their tooltip: what X lacks, in the server's words for a node with none. */
export function upstreamWaitHint(wait: UpstreamWait): string {
  return wait.why === "source"
    ? `Upstream node ${wait.name} waits for its source`
    : `Upstream node ${wait.name} has no code yet: solve or fill it first`;
}

/** Why Solve this node waits while the node's plan row Solves it. */
export const NODE_ROW_SOLVE_HINT = "This node is being solved by its plan's row: wait for its Solve to end";

/** A build's mode: one action, or every action until a pause. */
export type BuildMode = "step" | "auto";

/** A plan node's runs that are over and built it: solved, a run that ran
 * (`verified`), a document its grammar validated (`valid`), or a kind with no
 * code to run (`written`). */
export const BUILT_RUNS = new Set(["solved", "verified", "valid", "written"]);
/** A plan node's ledger states once its code landed. */
export const BUILT_STATES = new Set(["validated", "approved"]);

/** Whether a plan node is built, one rule for the plan line, its menu and the
 * plan card's rows: its ledger state says its code landed, or its run (the
 * live batch's over the record's) says a Solve built it, whatever built it. */
export function isBuiltNode(state: string | null | undefined, run: string | null | undefined): boolean {
  return BUILT_STATES.has(state ?? "") || BUILT_RUNS.has(run ?? "");
}

/** The nodes of a plan its ledger built (`isBuiltNode`), by id: by its state
 * (*nodeStates*, by ref) or by its run (*runs*, by id), each placed as
 * *nodeIds* says. A node built is never a source wait, whatever the last
 * whole-plan Solve said it waited for: one rule for the dock's reading and the
 * plan card's rows. */
export function builtNodeIds(
  nodeStates: Record<string, string>,
  nodeIds: Record<string, string>,
  runs: Record<string, string> = {},
): Set<string> {
  const built = new Set<string>();
  for (const [ref, nodeId] of Object.entries(nodeIds)) {
    if (nodeId && isBuiltNode(nodeStates[ref], runs[nodeId])) built.add(nodeId);
  }
  return built;
}

/** Whether a Solve of the whole plan runs on *attachment*'s plan: its ledger
 * says it solves, or the listing names its running batch job. One rule for the
 * plan card's rows, their Run and Solve this node. */
export function batchRunningOn(attachment: AgentAttachment): boolean {
  return (
    attachment.builderSession?.phase === "solving" ||
    (attachment.liveJob?.status === "running" && attachment.liveJob.kind === "solve-batch")
  );
}

/** The build running on *attachment*'s plan: the one this tab runs for it
 * (*simulating*), else the one the server says runs (`buildRunning`, another
 * tab's among them); null when none runs. */
export function buildRunningOn(
  attachment: AgentAttachment,
  simulating: BuildMode | null | undefined = null,
): BuildMode | null {
  return simulating ?? attachment.buildRunning ?? null;
}

/** Whether a build runs on a plan that holds the node *nodeId*: a plan of one
 * of *attachments*, whose builds this tab runs are *simulating*, by
 * attachment. */
export function buildRunningOver(
  nodeId: string,
  attachments: AgentAttachment[],
  simulating: Record<string, BuildMode | undefined>,
): boolean {
  return attachments.some(
    (a) =>
      Object.values(a.builderSession?.nodeIds ?? {}).includes(nodeId) &&
      buildRunningOn(a, simulating[a.attachmentId] ?? null) !== null,
  );
}

/** What holds Solve this node back on the node *nodeId* now: its tooltip
 * (*hint*), and, for a node upstream that is not ready, the words its line
 * says, as the plan card's row says them (*words*). A build that runs on a
 * plan that holds it comes first, then a Solve of the whole plan
 * (`batchRunningOn`), then a plan row's Solve of it (the listing's
 * `validating`), as a plan row's Run says them, then the upstream rule over
 * *upstream* (`upstreamWaitOf`); null when nothing holds it. */
export function solveNodeHoldFor(
  nodeId: string,
  attachments: AgentAttachment[],
  simulating: Record<string, BuildMode | undefined>,
  upstream?: UpstreamGraph | null,
): { hint: string; words: string | null } | null {
  if (buildRunningOver(nodeId, attachments, simulating)) return { hint: BUILD_RUNNING_HINT, words: null };
  const onItsPlan = (a: AgentAttachment) => Object.values(a.builderSession?.nodeIds ?? {}).includes(nodeId);
  if (attachments.some((a) => onItsPlan(a) && batchRunningOn(a))) return { hint: SOLVE_RUNNING_HINT, words: null };
  if (attachments.some((a) => a.validating?.nodeId === nodeId)) return { hint: NODE_ROW_SOLVE_HINT, words: null };
  const wait = upstream ? upstreamWaitOf(nodeId, upstream) : null;
  return wait ? { hint: upstreamWaitHint(wait), words: upstreamWaitWords(wait) } : null;
}

/** Why the plan line's Solve of the whole plan of *attachment*, its builds
 * and its Resume may not start now: a node of the plan is being solved on its
 * own, by its row's Solve (the listing's `validating`), or by Solve this
 * node, from an agent on it whose job the listing names (`solve-node`) or
 * this tab runs (*solvingNodes*, by attachment, the narration of its Solve).
 * The server refuses the same Solve and build then. Null when nothing holds
 * them. */
export function planSolveHoldFor(
  attachment: AgentAttachment,
  attachments: AgentAttachment[],
  solvingNodes: Record<string, unknown> = {},
): string | null {
  if (attachment.validating) return ROW_SOLVE_RUNNING_HINT;
  const planNodes = new Set(Object.values(attachment.builderSession?.nodeIds ?? {}));
  const solving = attachments.some(
    (a) =>
      a.target.kind === "node" &&
      Boolean(a.target.targetId && planNodes.has(a.target.targetId)) &&
      ((a.liveJob?.status === "running" && a.liveJob.kind === "solve-node") || Boolean(solvingNodes[a.attachmentId])),
  );
  return solving ? ROW_SOLVE_RUNNING_HINT : null;
}

/** Why Solve this node may not start on the node *nodeId* now
 * (`solveNodeHoldFor`'s hint); null when nothing holds it. */
export function solveNodeBlockerFor(
  nodeId: string,
  attachments: AgentAttachment[],
  simulating: Record<string, BuildMode | undefined>,
  upstream?: UpstreamGraph | null,
): string | null {
  return solveNodeHoldFor(nodeId, attachments, simulating, upstream)?.hint ?? null;
}

/** Whether a chat's *turns* hold the card of the node *nodeId*'s candidates:
 * the card the chat that asked for them holds (a `sourcePick` part), or, in
 * the chat of the node's own Dataset Finder (*findsFor* is its node), the
 * Finder's own card. */
export function holdsSourceCardFor(turns: AgentSessionTurn[], nodeId: string, findsFor?: string | null): boolean {
  return turns.some((turn) =>
    (turn.content ?? []).some(
      (part) =>
        (part.type === "sourcePick" && (part as AgentSourcePickPart).nodeId === nodeId) ||
        (part.type === "datasetCandidates" && findsFor === nodeId),
    ),
  );
}
