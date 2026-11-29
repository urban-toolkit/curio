/**
 * The dock's one reading of what the upstream rule reads (`upstreamWaitOf`,
 * services/agents/planBuild.ts): the canvas off React Flow's store, and the
 * nodes whose source waits off the agents' list. The dock reads it once and
 * hands the same reading to Solve this node and to the chat's plan cards.
 */
import type { AgentAttachment } from "../../../services/agents";
import type { UpstreamGraph, UpstreamNode } from "../../../services/agents/planBuild";
import { resolveNodeDisplayLabel } from "../../../utils/palettePackageFactoryDraft";
import { ROW_WAIT_WORDS, nodeRunsCode } from "../content/reviewCard/reviewCardText";

/** The name a node's header shows, from the store's node; null when it is not
 *  on the canvas. */
export function nodeNameIn(state: any, nodeId: string): string | null {
  const node = state.nodeInternals?.get(nodeId);
  if (!node?.data) return null;
  try {
    return resolveNodeDisplayLabel(node.data) || null;
  } catch {
    // An unregistered node type is not worth blanking a name over.
    return null;
  }
}

/**
 * The canvas as the upstream rule reads it, off React Flow's store, as one
 * string: each node's name, whether it runs code and whether it holds any,
 * and the connections with their handles, which tell an interaction link.
 * Never a node's code itself, so typing in a node draws nothing again until
 * the node goes from empty to holding code, or back.
 */
export function canvasReading(state: any): string {
  const nodes: UpstreamNode[] = [];
  for (const node of (state.nodeInternals?.values?.() ?? []) as Iterable<any>) {
    if (!node?.id) continue;
    const type = node.data?.nodeType ?? node.type ?? "";
    const code = node.data?.code;
    nodes.push({
      id: node.id,
      name: nodeNameIn(state, node.id) ?? node.id,
      runsCode: typeof type === "string" && nodeRunsCode(type),
      hasCode: typeof code === "string" && code.trim() !== "",
    });
  }
  const edges = ((state.edges ?? []) as any[]).map((edge) => ({
    source: edge?.source,
    target: edge?.target,
    sourceHandle: edge?.sourceHandle ?? null,
    targetHandle: edge?.targetHandle ?? null,
    type: edge?.type,
  }));
  return JSON.stringify({ nodes, edges });
}

/**
 * The nodes whose source waits: those each plan's ledger keeps waiting for
 * one (the states a row says a wait in, `ROW_WAIT_WORDS`), those whose card
 * waits on the person (`waitsForYou`), and those a running Solve says wait for
 * the person's pick or search (`dataset-selection`).
 */
export function nodesWaitingForSource(
  attachments: AgentAttachment[],
  solveWaiting: Record<string, Array<{ nodeId: string; kind: string }> | undefined> = {},
): string[] {
  const waiting = new Set<string>();
  for (const attachment of attachments) {
    const session = attachment.builderSession;
    for (const [ref, state] of Object.entries(session?.nodeStates ?? {})) {
      const nodeId = session?.nodeIds?.[ref] ?? attachment.planProposal?.nodeIds?.[ref];
      if (nodeId && ROW_WAIT_WORDS[state] !== undefined) waiting.add(nodeId);
    }
    for (const nodeId of attachment.waitsForYou ?? []) waiting.add(nodeId);
    for (const wait of solveWaiting[attachment.attachmentId] ?? []) {
      if (wait.kind === "dataset-selection") waiting.add(wait.nodeId);
    }
  }
  return Array.from(waiting);
}

/** The reading the rule reads: the canvas (`canvasReading`'s string) and the
 *  nodes whose source waits. */
export function upstreamGraphOf(
  canvas: string,
  attachments: AgentAttachment[],
  solveWaiting?: Record<string, Array<{ nodeId: string; kind: string }> | undefined>,
): UpstreamGraph {
  const { nodes, edges } = JSON.parse(canvas) as Pick<UpstreamGraph, "nodes" | "edges">;
  return { nodes, edges, waitingForSource: nodesWaitingForSource(attachments, solveWaiting) };
}
