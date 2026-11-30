/**
 * The dock's one reading of what the upstream rule reads (`upstreamWaitOf`,
 * services/agents/planBuild.ts): the canvas, off React Flow's store and the
 * code typed into its nodes, and the nodes whose source waits, off the agents'
 * list. The dock reads it once and hands the same reading to Solve this node
 * and to the chat's plan cards.
 */
import { useCallback, useRef, useSyncExternalStore } from "react";
import { useStoreApi } from "reactflow";

import type { AgentAttachment } from "../../../services/agents";
import { builtNodeIds, type UpstreamGraph, type UpstreamNode } from "../../../services/agents/planBuild";
import { registryRevision, subscribeToRegistry } from "../../../registry/nodeRegistry";
import { resolveNodeDisplayLabel } from "../../../utils/palettePackageFactoryDraft";
import { codeEditRevision, subscribeToCodeEdits } from "../../../utils/references/codeEdits";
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

/** Whether a node's code holds anything but spaces. */
function holdsCode(code: unknown): boolean {
  return typeof code === "string" && /\S/.test(code);
}

/** The connections as the rule reads them: their ends, and their handles,
 *  which tell an interaction link. */
function edgesOf(state: any) {
  return ((state.edges ?? []) as any[]).map((edge) => ({
    source: edge?.source,
    target: edge?.target,
    sourceHandle: edge?.sourceHandle ?? null,
    targetHandle: edge?.targetHandle ?? null,
    type: edge?.type,
  }));
}

/** A node as the reading holds it: what the upstream rule reads of it, and
 *  the name its header shows (*label*), null when it has none to show. */
type ReadNode = UpstreamNode & { label: string | null };

/**
 * The canvas as the upstream rule reads it, off React Flow's store, as one
 * string: each node's name, whether it runs code and whether it holds any,
 * and the connections with their handles, which tell an interaction link.
 * Never a node's code itself: the dock reads it again as code is typed
 * (`useCanvasReading`), and it changes only when a node goes from empty to
 * holding code, or back. Each node's header name rides along, which the dock
 * names nodes by (`canvasNodesOf`).
 */
export function canvasReading(state: any): string {
  const nodes: ReadNode[] = [];
  for (const node of (state.nodeInternals?.values?.() ?? []) as Iterable<any>) {
    if (!node?.id) continue;
    const type = node.data?.nodeType ?? node.type ?? "";
    const label = nodeNameIn(state, node.id);
    nodes.push({
      id: node.id,
      name: label ?? node.id,
      runsCode: typeof type === "string" && nodeRunsCode(type),
      hasCode: holdsCode(node.data?.code),
      label,
    });
  }
  return JSON.stringify({ nodes, edges: edgesOf(state) });
}

/** The nodes of a reading (`canvasReading`'s string): their ids, and each
 *  by the name its header shows, as React Flow's store holds them when the
 *  reading was taken, so a rename renames a node at once and a pan or a drag
 *  does no work. */
export function canvasNodesOf(reading: string): { ids: Set<string>; names: Record<string, string> } {
  const { nodes } = JSON.parse(reading) as { nodes: ReadNode[] };
  const names: Record<string, string> = {};
  for (const node of nodes) if (node.label) names[node.id] = node.label;
  return { ids: new Set(nodes.map((node) => node.id)), names };
}

/** A reading of the canvas (*reading*), and what it was taken from: React
 *  Flow's nodes and connections, the code edits and the node kinds' changes
 *  as they were then, and the facts of each node and connection it reads. */
interface KeptReading {
  nodeInternals: unknown;
  edges: unknown;
  codeEdits: number;
  kinds: number;
  nodeFacts: string[];
  edgeFacts: string;
  reading: string;
}

/** Each node's facts a reading reads, but what its kind says: its id, its
 *  kind, its title and whether it holds code. No kind is asked. */
function nodeFactsOf(state: any): string[] {
  const facts: string[] = [];
  for (const node of (state.nodeInternals?.values?.() ?? []) as Iterable<any>) {
    if (!node?.id) continue;
    facts.push(JSON.stringify([node.id, node.data?.nodeType ?? node.type ?? "", node.data?.title ?? null, holdsCode(node.data?.code)]));
  }
  return facts;
}

const sameFacts = (a: string[], b: string[]) => a.length === b.length && a.every((fact, i) => fact === b[i]);

/**
 * The reading of the canvas React Flow's store holds now (*state*), with the
 * code edits (*codeEdits*, `codeEditRevision`) and the node kinds' changes
 * (*kinds*) seen: *kept*, the reading taken last, unless what it reads
 * changed. A pan or a zoom changes none of the store's nodes and connections
 * and no code, and is answered at once. A drag gives nodes new places and a
 * key typed into a node that holds code leaves it holding some: their facts
 * say nothing changed, with no kind asked. Only a change of what it reads, or
 * of a kind, builds it again (`canvasReading`).
 */
function readingOf(state: any, codeEdits: number, kinds: number, kept: KeptReading | null): KeptReading {
  if (
    kept &&
    kept.nodeInternals === state.nodeInternals &&
    kept.edges === state.edges &&
    kept.codeEdits === codeEdits &&
    kept.kinds === kinds
  ) {
    return kept;
  }
  const nodeFacts = nodeFactsOf(state);
  const edgeFacts = kept && kept.edges === state.edges ? kept.edgeFacts : JSON.stringify(edgesOf(state));
  const unchanged = kept && kept.kinds === kinds && kept.edgeFacts === edgeFacts && sameFacts(kept.nodeFacts, nodeFacts);
  return {
    nodeInternals: state.nodeInternals,
    edges: state.edges,
    codeEdits,
    kinds,
    nodeFacts,
    edgeFacts,
    reading: unchanged ? kept.reading : canvasReading(state),
  };
}

/**
 * The canvas as the upstream rule reads it (`canvasReading`), as a store of
 * its own over React Flow's, the code typed into nodes and the node kinds. A
 * node's editor writes its code into the node's data with no change of React
 * Flow's store, and says so only through `noteCodeEdit` (`useNodeState`), as
 * an agent's write on a canvas its doc binds does: a reading taken off React
 * Flow's store alone kept a node's old code until a pan or a click. A kind
 * registered later names its nodes and says whether they run code: the
 * snapshot reads the registry's revision (`registryRevision`), as it reads
 * the code edits', so a kind registered after the first read and before the
 * store listens still counts. The reading is built again only when what it
 * reads changed (`readingOf`).
 */
export function useCanvasReading(): string {
  const store = useStoreApi();
  const kept = useRef<KeptReading | null>(null);
  const subscribe = useCallback(
    (changed: () => void) => {
      const offStore = store.subscribe(changed);
      const offCode = subscribeToCodeEdits(changed);
      const offKinds = subscribeToRegistry(changed);
      return () => {
        offStore();
        offCode();
        offKinds();
      };
    },
    [store],
  );
  const read = useCallback(() => {
    kept.current = readingOf(store.getState(), codeEditRevision(), registryRevision(), kept.current);
    return kept.current.reading;
  }, [store]);
  return useSyncExternalStore(subscribe, read, read);
}

/**
 * The nodes whose source waits: those each plan's ledger keeps waiting for
 * one (the states a row says a wait in, `ROW_WAIT_WORDS`), those whose card
 * waits on the person (`waitsForYou`) or that wait for the person's ask for
 * another search (`waitsForSearch`), as the listing says them, and those a
 * running Solve says wait for the person's pick or search
 * (`dataset-selection`). A node a plan's ledger built is none of them,
 * whatever the last whole-plan Solve said (`builtNodeIds`).
 */
export function nodesWaitingForSource(
  attachments: AgentAttachment[],
  solveWaiting: Record<string, Array<{ nodeId: string; kind: string }> | undefined> = {},
): string[] {
  const waiting = new Set<string>();
  const built = new Set<string>();
  for (const attachment of attachments) {
    const session = attachment.builderSession;
    const nodeIds = { ...(attachment.planProposal?.nodeIds ?? {}), ...(session?.nodeIds ?? {}) };
    for (const nodeId of builtNodeIds(session?.nodeStates ?? {}, nodeIds, session?.nodeRuns ?? {})) built.add(nodeId);
    for (const [ref, state] of Object.entries(session?.nodeStates ?? {})) {
      const nodeId = nodeIds[ref];
      if (nodeId && ROW_WAIT_WORDS[state] !== undefined) waiting.add(nodeId);
    }
    for (const nodeId of attachment.waitsForYou ?? []) waiting.add(nodeId);
    for (const nodeId of attachment.waitsForSearch ?? []) waiting.add(nodeId);
    for (const wait of solveWaiting[attachment.attachmentId] ?? []) {
      if (wait.kind === "dataset-selection") waiting.add(wait.nodeId);
    }
  }
  return Array.from(waiting).filter((nodeId) => !built.has(nodeId));
}

/** The reading the rule reads: the canvas (`canvasReading`'s string, each
 *  node as the rule reads it) and the nodes whose source waits. */
export function upstreamGraphOf(
  canvas: string,
  attachments: AgentAttachment[],
  solveWaiting?: Record<string, Array<{ nodeId: string; kind: string }> | undefined>,
): UpstreamGraph {
  const { nodes, edges } = JSON.parse(canvas) as { nodes: Array<UpstreamNode & { label?: unknown }>; edges: UpstreamGraph["edges"] };
  return {
    nodes: nodes.map(({ id, name, runsCode, hasCode }) => ({ id, name, runsCode, hasCode })),
    edges,
    waitingForSource: nodesWaitingForSource(attachments, solveWaiting),
  };
}
